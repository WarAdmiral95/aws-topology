import unittest
from unittest.mock import patch, Mock
import server
from discovery import inventory


class DiscoveryTest(unittest.TestCase):
    def test_models(self):
        import boto3
        from botocore import xform_name
        session = boto3.Session(aws_access_key_id='test',aws_secret_access_key='test')
        operations = []

        def read(service, operation, path, **kwargs):
            model = session._session.get_service_model(service)
            op = model.operation_model(next(n for n in model.operation_names if xform_name(n)==operation))
            shape = op.output_shape
            for key in path.split('.'):
                shape = shape.members[key]
            self.assertEqual(shape.type_name,'structure' if operation in ('describe_cluster','describe_nodegroup') else 'list')
            if kwargs:
                self.assertTrue(set(kwargs)<=set(op.input_shape.members))
            operations.append(operation)
            return {'list_clusters':['cluster'], 'list_nodegroups':['workers'],
                    'describe_nodegroup':[{'instanceTypes':['m6i.large'],'capacityType':'SPOT'}],'list_services':['service'],
                    'describe_target_groups':[{'TargetGroupName':'app','TargetGroupArn':'arn'}],
                    'describe_target_health':[{'Target':{'Id':'i-demo'}}],
                    'describe_services':[{'serviceName':'api','launchType':'FARGATE'}],
                    'list_distributions':[{'Id':'cdn','Origins':{'Items':[{'DomainName':'example'}]}}]
                    }.get(operation,[])
        _,rows=inventory(read,'us-east-1',True)
        self.assertGreaterEqual(len(operations),30)
        for value in ['i-demo','FARGATE','example','SPOT','m6i.large']:
            self.assertTrue(any(value in r['links'] for r in rows))

    @patch('boto3.Session')
    def test_accounts(self, session):
        from collections import defaultdict
        class Client:
            def __init__(self):
                self.calls = defaultdict(lambda: Mock(return_value={}))
            def __getattr__(self, key):
                return self.calls[key]
        client = session.return_value.client.return_value = Client()
        client.get_caller_identity.return_value={'Account':'123'}
        client.can_paginate.return_value=False
        client.describe_regions.return_value={'Regions':[{'RegionName':'us-east-1'},{'RegionName':'us-west-2'}]}
        client.list_tables.return_value={'TableNames':['orders']}
        client.list_buckets.return_value={'Buckets':[{'Name':'private'}]}
        client.list_functions.side_effect=ValueError('secret')
        report=server.scan(['a','b'],'all')
        self.assertEqual(len(report['snapshots']),4)
        self.assertEqual(client.list_buckets.call_count,2)
        self.assertEqual(len(report['errors']),4)
        self.assertNotIn('secret',str(report))
        self.assertIn('orders',str(report))

    def test_providers(self):
        import boto3
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            config = Path(directory)/'config'
            config.write_text("""[profile base]
aws_access_key_id = fake
aws_secret_access_key = fake
[profile prod]
source_profile = base
role_arn = arn:aws:iam::123456789012:role/ReadOnly
[profile workforce]
sso_start_url = https://example.awsapps.com/start
sso_region = us-east-1
sso_account_id = 123456789012
sso_role_name = Viewer
""")
            with patch.dict(os.environ, dict(AWS_CONFIG_FILE=str(config),
                            AWS_ACCESS_KEY_ID='fake', AWS_SECRET_ACCESS_KEY='fake',
                            AWS_EC2_METADATA_DISABLED='true', HOME=directory),clear=True):
                for name, method in [(None,'env'),('base','config-file'),
                                     ('prod','assume-role'),('workforce','sso')]:
                    self.assertEqual(boto3.Session(profile_name=name).get_credentials().method,method)

    def test_eks_details_and_partial_access(self):
        from collections import defaultdict
        class Client:
            def __init__(self):
                self.calls = defaultdict(lambda: Mock(return_value={}))
            def __getattr__(self, key):
                return self.calls[key]
        client = Client()
        session = Mock()
        session.client.return_value = client
        client.can_paginate.return_value = False
        client.list_clusters.return_value = {'clusters':['prod','test']}
        client.describe_cluster.return_value = {'cluster':{'version':'1.34','certificateAuthority':{'data':'omit'}}}
        client.list_nodegroups.side_effect = [{'nodegroups':['a','b']},PermissionError()]
        client.describe_nodegroup.side_effect = [
            {'nodegroup':{'capacityType':'ON_DEMAND', 'scalingConfig':{'minSize':0},
                          'resources':{'autoScalingGroups':[{'name':'workers'}]},
                          'launchTemplate':{'id':'lt-1'}}}, PermissionError()]
        client.describe_auto_scaling_groups.return_value = {'AutoScalingGroups':[
            {'AutoScalingGroupName':'workers','Instances':[
                {'InstanceType':'t3.large','LifecycleState':'InService'}]}]}
        errors = []
        read = server.reader(session,'us-east-1',errors,'example')
        _, rows = inventory(read,'us-east-1',False)
        clusters = [r['refs'] for r in rows if r['kind']=='EKS']
        groups = [r['refs'] for r in rows if r['kind']=='EKS node group']
        self.assertEqual(clusters[0]['version'],'1.34')
        self.assertTrue(clusters[1]['incomplete'])
        self.assertEqual(groups[0]['observed'],['t3.large'])
        self.assertEqual(groups[0]['types'],[])
        self.assertEqual(groups[0]['scaling']['minSize'],0)
        self.assertTrue(groups[1]['unavailable'])
        self.assertEqual(len(errors),2)
        self.assertNotIn('omit',str(rows))
