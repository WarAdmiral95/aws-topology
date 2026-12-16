"""Project AWS responses onto identifiers and configured relationships only."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from services import additional_jobs
from visualize import collect


def network_rows(networks):
    rows = []

    def add(kind, name, *links):
        rows.append(dict(kind=kind, name=name,
                         links=list(dict.fromkeys(str(x) for x in links if x))))

    for v in networks:
        add('VPC', v['id'], v['name'], v['cidr'])
        for gateway in v['gateways']:
            add('Internet gateway', gateway, v['id'])
        for s in v['subnets']:
            add('Subnet', s['id'], s['name'], v['id'], s['az'], s['table'], s['target'])
            for n in s['nodes']:
                add(n['kind'], n['id'], n['name'], s['id'], n.get('ip'), n['state'])
    return rows


def ids(items, key):
    return [i.get(key) for i in items]


def service_jobs(read, global_services):
    def transit(add):
        for t in read('ec2','describe_transit_gateways','TransitGateways'):
            add('Transit gateway', t['TransitGatewayId'], t.get('State'))
        for t in read('ec2','describe_transit_gateway_attachments','TransitGatewayAttachments'):
            add('TGW attachment', t['TransitGatewayAttachmentId'], t.get('TransitGatewayId'), t.get('ResourceId'))
        for p in read('ec2','describe_vpc_peering_connections','VpcPeeringConnections'):
            add('VPC peering', p['VpcPeeringConnectionId'],
                *(p.get(k,{}).get('VpcId') for k in ['RequesterVpcInfo','AccepterVpcInfo']))

    def balancers(add):
        for b in read('elbv2','describe_load_balancers','LoadBalancers'):
            add({'application':'ALB','network':'NLB'}.get(b['Type'],'Gateway LB'),
                b['LoadBalancerName'], b['LoadBalancerArn'], b.get('VpcId'), b.get('DNSName'),
                *ids(b.get('AvailabilityZones',[]),'SubnetId'), dns=b.get('DNSName'))
        for g in read('elbv2','describe_target_groups','TargetGroups'):
            arn = g['TargetGroupArn']
            targets = read('elbv2','describe_target_health','TargetHealthDescriptions',TargetGroupArn=arn)
            add('Target group', g['TargetGroupName'], arn, g.get('VpcId'),
                *g.get('LoadBalancerArns',[]), *(t['Target']['Id'] for t in targets), targetType=g.get('TargetType'), targets=[t['Target']['Id'] for t in targets])

    def autoscaling_and_eks(add):
        asg_instances = {}
        for a in read('autoscaling','describe_auto_scaling_groups','AutoScalingGroups'):
            asg_instances[a['AutoScalingGroupName']] = a.get('Instances', [])
            add('Auto Scaling', a['AutoScalingGroupName'], *a.get('TargetGroupARNs',[]),
                *ids(a.get('Instances',[]),'InstanceId'), *a.get('VPCZoneIdentifier','').split(','))
        for name in read('eks','list_clusters','clusters'):
            clusters = read('eks', 'describe_cluster', 'cluster', name=name)
            cluster = clusters[0] if clusters else {}
            vpc = cluster.get('resourcesVpcConfig', {}).get('vpcId')
            groups = read('eks', 'list_nodegroups', 'nodegroups', clusterName=name)
            add('EKS', name, cluster.get('status'), cluster.get('version'), vpc,
                version=cluster.get('version'), status=cluster.get('status'), vpc=vpc,
                incomplete=getattr(groups, 'incomplete', False))
            for group_name in groups:
                result = read('eks', 'describe_nodegroup', 'nodegroup',
                              clusterName=name, nodegroupName=group_name)
                group = result[0] if result else {}
                asgs = ids(group.get('resources', {}).get('autoScalingGroups', []), 'name')
                observed = sorted({i['InstanceType'] for a in asgs for i in asg_instances.get(a, [])
                                   if i.get('InstanceType') and i.get('LifecycleState') == 'InService'})
                types = group.get('instanceTypes', [])
                capacity = group.get('capacityType')
                subnets = group.get('subnets', [])
                add('EKS node group', group_name, name, capacity, *types, *observed, *asgs,
                    *subnets, group.get('status'), cluster=name, status=group.get('status'),
                    types=types, observed=observed, capacity=capacity, asgs=asgs, subnets=subnets,
                    scaling=group.get('scalingConfig', {}), version=group.get('version'),
                    ami=group.get('amiType'), disk=group.get('diskSize'),
                    template=group.get('launchTemplate', {}).get('id'),
                    issues=ids(group.get('health', {}).get('issues', []), 'code'),
                    unavailable=not result)
            for p in read('eks','list_fargate_profiles','fargateProfileNames',clusterName=name):
                add('EKS Fargate profile', p, name)

    def databases(add):
        for c in read('rds','describe_db_clusters','DBClusters'):
            add('Aurora' if c.get('Engine','').startswith('aurora') else 'RDS cluster',
                c['DBClusterIdentifier'], c.get('Engine'), c.get('DBSubnetGroup'))
        for d in read('rds','describe_db_instances','DBInstances'):
            group = d.get('DBSubnetGroup',{})
            add('RDS', d['DBInstanceIdentifier'], d.get('Engine'), d.get('DBClusterIdentifier'),
                group.get('VpcId'), *ids(group.get('Subnets',[]),'SubnetIdentifier'), cluster=d.get('DBClusterIdentifier'))

    def caches(add):
        for c in read('elasticache','describe_cache_clusters','CacheClusters'):
            add('ElastiCache', c['CacheClusterId'], c.get('Engine'), c.get('CacheSubnetGroupName'))
        for c in read('elasticache','describe_serverless_caches','ServerlessCaches'):
            add('ElastiCache', c['ServerlessCacheName'], c.get('Engine'), *c.get('SubnetIds',[]))

    def containers(add):
        for arn in read('ecs','list_clusters','clusterArns'):
            add('ECS', arn.split('/')[-1], arn)
            services = read('ecs','list_services','serviceArns',cluster=arn)
            for i in range(0,len(services),10):
                for s in read('ecs','describe_services','services',cluster=arn,services=services[i:i+10]):
                    net = s.get('networkConfiguration',{}).get('awsvpcConfiguration',{})
                    add('ECS service', s['serviceName'], arn, s.get('launchType'),
                        *ids(s.get('capacityProviderStrategy',[]),'capacityProvider'),
                        *net.get('subnets',[]), *ids(s.get('loadBalancers',[]),'targetGroupArn'))
            for task in read('ecs','list_tasks','taskArns',cluster=arn,launchType='FARGATE'):
                add('Fargate task', task, arn)

    def serverless(add):
        for f in read('lambda','list_functions','Functions'):
            v = f.get('VpcConfig',{})
            add('Lambda', f['FunctionName'], v.get('VpcId'), *v.get('SubnetIds',[]))
        for a in read('apigateway','get_rest_apis','items'):
            add('API Gateway REST', a['name'], a['id'])
        for a in read('apigatewayv2','get_apis','Items'):
            add('API Gateway', a['Name'], a['ApiId'], a.get('ProtocolType'))

    def messaging(add):
        for url in read('sqs','list_queues','QueueUrls',MaxResults=1000):
            add('SQS', url.split('/')[-1], url)
        for topic in read('sns','list_topics','Topics'):
            add('SNS', topic['TopicArn'].split(':')[-1], topic['TopicArn'])
        for name in read('dynamodb','list_tables','TableNames'):
            add('DynamoDB', name)

    def account_resources(add):
        if global_services:
            for b in read('s3','list_buckets','Buckets'):
                add('S3', b['Name'], b.get('BucketRegion'))
            for d in read('cloudfront','list_distributions','DistributionList.Items'):
                add('CloudFront', d['Id'], d.get('DomainName'), *ids(d.get('Origins',{}).get('Items',[]),'DomainName'), connections=[('WAF',d.get('WebACLId'),'Web ACL')], origins=ids(d.get('Origins',{}).get('Items',[]),'DomainName'))
            for z in read('route53','list_hosted_zones','HostedZones'):
                add('Route 53', z['Name'], z['Id'])

    return [transit, balancers, autoscaling_and_eks, databases, caches, containers,
            serverless, messaging, account_resources, *additional_jobs(read, global_services)]


def run_job(job):
    rows = []

    def add(kind, name, *links, **refs):
        rows.append(dict(kind=kind, name=name, refs=refs,
                         links=list(dict.fromkeys(str(x) for x in links if x))))

    job(add)
    return rows


def inventory(read, region, global_services, progress=None, workers=8):
    jobs = service_jobs(read, global_services)
    total = len(jobs) + 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        network_reads = {op: pool.submit(read, 'ec2', op, key) for op, key in (
            ('describe_vpcs', 'Vpcs'), ('describe_internet_gateways', 'InternetGateways'),
            ('describe_route_tables', 'RouteTables'), ('describe_subnets', 'Subnets'),
            ('describe_nat_gateways', 'NatGateways'), ('describe_instances', 'Reservations'))}
        tasks = [pool.submit(run_job, job) for job in jobs]
        networks = collect(lambda service, op, key: network_reads[op].result())
        rows = network_rows(networks)
        if progress:
            progress(1, total, networks, rows.copy())
        for done, task in enumerate(as_completed(tasks), 2):
            task.result()
            if progress:
                progress(done, total, None, None)
        # Stable resource order keeps node IDs independent of request timing.
        for task in tasks:
            rows.extend(task.result())
    return networks, rows
