"""Metadata for additional AWS services. Only selected fields enter snapshots."""


def additional_jobs(read, global_services):
    def bind(job):
        def run(add):
            def resource(kind, name, fields, *, connections=(), aliases=(), global_row=False):
                details = {}
                for key, value in fields.items():
                    if isinstance(value, list):
                        value = ', '.join(str(x) for x in value if x)
                    if value is not None and value != '':
                        details[key] = str(value)
                add(kind, name, *details.values(), fields=details, aliases=list(filter(None, aliases)),
                    connections=[[k, v, why] for k, v, why in connections if v], globalRow=global_row)

            job(resource)
        return run

    def storage(resource):
        for v in read('ec2', 'describe_volumes', 'Volumes'):
            instances = [a.get('InstanceId') for a in v.get('Attachments', [])]
            resource('EBS volume', v['VolumeId'], {'State':v.get('State'), 'Type':v.get('VolumeType'),
                     'Size (GiB)':v.get('Size'), 'IOPS':v.get('Iops'), 'AZ':v.get('AvailabilityZone'),
                     'Encrypted':v.get('Encrypted'), 'Instances':instances, 'Source snapshot':v.get('SnapshotId')},
                     connections=[('EC2', i, 'Attachment') for i in instances] +
                                 [('KMS',v.get('KmsKeyId'),'Encryption')])
        for s in read('ec2','describe_snapshots','Snapshots',OwnerIds=['self']):
            resource('EBS snapshot',s['SnapshotId'],{'Volume':s.get('VolumeId'),'State':s.get('State'),
                     'Source size (GiB)':s.get('VolumeSize'),'Created':s.get('StartTime')},
                     connections=[('EBS volume',s.get('VolumeId'),'Snapshot')])

    def addresses(resource):
        for a in read('ec2','describe_addresses','Addresses'):
            resource('Elastic IP',a['PublicIp'],{'Allocation':a.get('AllocationId'),
                     'Interface':a.get('NetworkInterfaceId'),'Instance':a.get('InstanceId')},
                     connections=[('EC2',a.get('InstanceId'),'Address')])
        for e in read('ec2','describe_vpc_endpoints','VpcEndpoints'):
            resource('VPC endpoint',e['VpcEndpointId'],{'Service':e.get('ServiceName'),'VPC':e.get('VpcId'),
                     'Type':e.get('VpcEndpointType'),'State':e.get('State'),'Subnets':e.get('SubnetIds')},
                     connections=[('VPC',e.get('VpcId'),'Membership')])

    def classic_elb(resource):
        for b in read('elb','describe_load_balancers','LoadBalancerDescriptions'):
            instances = [i.get('InstanceId') for i in b.get('Instances',[])]
            resource('Classic ELB',b['LoadBalancerName'],{'DNS':b.get('DNSName'),'VPC':b.get('VPCId'),
                     'Instances':instances},connections=[('EC2',i,'Registered target') for i in instances])

    def search(resource):
        domains = read('opensearch','list_domain_names','DomainNames')
        for start in range(0,len(domains),5):
            names = [d['DomainName'] for d in domains[start:start+5]]
            info = {d['DomainName']:d for d in read('opensearch','describe_domains',
                                                   'DomainStatusList',DomainNames=names)}
            for name in names:
                d = info.get(name,{})
                config, vpc = d.get('ClusterConfig',{}), d.get('VPCOptions',{})
                resource('OpenSearch',name,{'Engine':d.get('EngineVersion'),'State':d.get('DomainProcessingStatus'),
                         'Instance type':config.get('InstanceType'),'Data nodes':config.get('InstanceCount'),
                         'Dedicated masters':config.get('DedicatedMasterCount'),
                         'EBS GiB per node':d.get('EBSOptions',{}).get('VolumeSize'),
                         'VPC':vpc.get('VPCId'),'Subnets':vpc.get('SubnetIds')},
                         connections=[('VPC',vpc.get('VPCId'),'Membership')])
        for c in read('opensearchserverless','list_collections','collectionSummaries'):
            resource('OpenSearch Serverless',c['name'],{'Status':c.get('status'),'ID':c.get('id')},
                     connections=[('KMS',c.get('kmsKeyArn'),'Encryption')])

    def timestream(resource):
        for db in read('timestream-write','list_databases','Databases'):
            name = db['DatabaseName']
            resource('Timestream',name,{'Tables':db.get('TableCount'),'Created':db.get('CreationTime')},
                     connections=[('KMS',db.get('KmsKeyId'),'Encryption')])
            for t in read('timestream-write','list_tables','Tables',DatabaseName=name):
                retention = t.get('RetentionProperties',{})
                resource('Timestream table',t['TableName'],{'Database':name,'Status':t.get('TableStatus'),
                         'Memory retention (hours)':retention.get('MemoryStoreRetentionPeriodInHours'),
                         'Magnetic retention (days)':retention.get('MagneticStoreRetentionPeriodInDays')},
                         connections=[('Timestream',name,'Table')])
        for operation, kind in [('list_db_instances','Instance'),('list_db_clusters','Cluster')]:
            for db in read('timestream-influxdb',operation,'items'):
                resource('Timestream InfluxDB',db['name'],{'Resource':kind,'ID':db.get('id'),
                         'Status':db.get('status'),'Instance type':db.get('dbInstanceType'),
                         'Storage (GiB)':db.get('allocatedStorage'),'Deployment':db.get('deploymentType')})

    def alarms(resource):
        for alarm_type in ['MetricAlarm','CompositeAlarm']:
            for a in read('cloudwatch','describe_alarms',alarm_type+'s',AlarmTypes=[alarm_type]):
                dimensions = {d['Name']:d['Value'] for d in a.get('Dimensions',[])}
                resource('CloudWatch alarm',a['AlarmName'],{'Type':alarm_type,'State':a.get('StateValue'),
                         'Metric':a.get('MetricName'),'Namespace':a.get('Namespace'),
                         'Threshold':a.get('Threshold'),'Actions':a.get('AlarmActions')},
                         connections=[('EC2',dimensions.get('InstanceId'),'Alarm'),
                                      ('EBS volume',dimensions.get('VolumeId'),'Alarm')]+
                                     [('SNS',arn,'Notification') for arn in a.get('AlarmActions',[])])

    def logs(resource):
        for g in read('logs','describe_log_groups','logGroups'):
            resource('CloudWatch log group',g['logGroupName'],{'Stored bytes':g.get('storedBytes'),
                     'Retention (days)':g.get('retentionInDays','No expiry'),'Class':g.get('logGroupClass')},
                     connections=[('KMS',g.get('kmsKeyId'),'Encryption')])

    def keys(resource):
        aliases = {}
        for alias in read('kms','list_aliases','Aliases'):
            if alias.get('TargetKeyId'):
                aliases.setdefault(alias['TargetKeyId'], []).append(alias['AliasName'])
        for key in read('kms','list_keys','Keys'):
            names = aliases.get(key['KeyId'], [])
            resource('KMS',key['KeyId'],{'Aliases':names,'ARN':key.get('KeyArn')},
                     aliases=[key.get('KeyArn'),*names])

    def secrets(resource):
        for s in read('secretsmanager','list_secrets','SecretList'):
            resource('Secrets Manager',s['Name'],{'Rotation enabled':s.get('RotationEnabled'),
                     'Last rotated':s.get('LastRotatedDate'),'KMS key':s.get('KmsKeyId')},
                     connections=[('KMS',s.get('KmsKeyId'),'Encryption')])

    def repositories(resource):
        for r in read('ecr','describe_repositories','repositories'):
            encryption = r.get('encryptionConfiguration',{})
            resource('ECR',r['repositoryName'],{'URI':r.get('repositoryUri'),'Created':r.get('createdAt'),
                     'Image tags':r.get('imageTagMutability'),'Encryption':encryption.get('encryptionType')},
                     connections=[('KMS',encryption.get('kmsKey'),'Encryption')])

    def web_acls(resource):
        for scope in (['REGIONAL','CLOUDFRONT'] if global_services else ['REGIONAL']):
            for acl in read('wafv2','list_web_acls','WebACLs',Scope=scope):
                arn = acl['ARN']
                albs = read('wafv2','list_resources_for_web_acl','ResourceArns',WebACLArn=arn,
                            ResourceType='APPLICATION_LOAD_BALANCER') if scope=='REGIONAL' else []
                resource('WAF',acl['Name'],{'Scope':scope,'ARN':arn,'Load balancers':albs},
                         connections=[('ALB',lb,'Web ACL') for lb in albs],aliases=[arn],
                         global_row=scope=='CLOUDFRONT')

    def registrar(resource):
        if global_services:
            for domain in read('route53domains','list_domains','Domains'):
                resource('Registrar',domain['DomainName'],{'Expiry':domain.get('Expiry'),
                         'Auto renew':domain.get('AutoRenew'),'Transfer lock':domain.get('TransferLock')},
                         global_row=True)

    def bedrock(resource):
        for p in read('bedrock','list_inference_profiles','inferenceProfileSummaries',typeEquals='APPLICATION'):
            resource('Bedrock',p['inferenceProfileName'],{'Resource':'Application inference profile',
                     'Status':p.get('status'),'Models':[m.get('modelArn') for m in p.get('models',[])]})
        for m in read('bedrock','list_provisioned_model_throughputs','provisionedModelSummaries'):
            resource('Bedrock',m['provisionedModelName'],{'Resource':'Provisioned throughput',
                     'Status':m.get('status'),'Model':m.get('modelArn'),'Model units':m.get('modelUnits')})
        metrics = read('cloudwatch','list_metrics','Metrics',Namespace='AWS/Bedrock',MetricName='Invocations')
        for model in sorted({d['Value'] for m in metrics for d in m.get('Dimensions',[]) if d['Name']=='ModelId'}):
            resource('Bedrock model',model,{'Source':'CloudWatch · AWS/Bedrock Invocations metric'})

    def iot(resource):
        for thing in read('iot','list_things','things'):
            resource('IoT',thing['thingName'],{'Type':thing.get('thingTypeName'),'Registry version':thing.get('version')})
        for rule in read('iot','list_topic_rules','rules'):
            resource('IoT rule',rule['ruleName'],{'Disabled':rule.get('ruleDisabled'),'Created':rule.get('createdAt')})

    return [bind(job) for job in (storage, addresses, classic_elb, search, timestream,
                                  alarms, logs, keys, secrets, repositories, web_acls,
                                  registrar, bedrock, iot)]
