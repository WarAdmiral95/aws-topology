import json
import unittest
from unittest.mock import Mock
from botocore.validate import validate_parameters
import boto3

from discovery import inventory
from server import custom_pages


class ServicesTest(unittest.TestCase):
    def test_operations(self):
        session = boto3.Session(aws_access_key_id='fake',aws_secret_access_key='fake')
        calls = []
        samples = {
            'list_domain_names':[{'DomainName':'search'}],
            'describe_domains':[{'DomainName':'search','ClusterConfig':{'InstanceCount':3},'AccessPolicies':'omit'}],
            'list_databases':[{'DatabaseName':'db'}],
            'list_tables':[{'TableName':'events','RetentionProperties':{'MemoryStoreRetentionPeriodInHours':24}}],
            'list_web_acls':[{'Name':'acl','ARN':'arn:aws:wafv2:us-east-1:111111111111:regional/webacl/acl/123456789'}],
            'list_secrets':[{'Name':'db-key','KmsKeyId':'key','SecretString':'omit','Tags':['omit']}],
            'list_keys':[{'KeyId':'key'}],
            'list_metrics':[{'Dimensions':[{'Name':'ModelId','Value':'claude-sonnet-4-6'}]}],
            'list_things':[{'thingName':'device','attributes':{'deviceId':'omit'}}],
            'list_domains':[{'DomainName':'example.org','AutoRenew':False}],
            'describe_volumes':[{'VolumeId':'vol-example','Attachments':[{'InstanceId':'i-example'}]}]
        }

        def read(service,op,path,**args):
            from botocore import xform_name
            model = session._session.get_service_model(service)
            operation = model.operation_model(next(k for k in model.operation_names if xform_name(k)==op))
            if operation.input_shape:
                validate_parameters(args, operation.input_shape)
            shape = operation.output_shape
            for k in path.split('.'):
                shape = shape.members[k]
            calls.append(op)
            if service=='dynamodb':
                return []
            return samples.get(op,[])
        _,rows = inventory(read,'us-east-1',True)
        kinds = {r['kind']:r['refs'] for r in rows}
        self.assertEqual(kinds['OpenSearch']['fields']['Data nodes'],'3')
        self.assertEqual(kinds['Timestream table']['fields']['Memory retention (hours)'],'24')
        self.assertEqual(kinds['Secrets Manager']['connections'][0][1],'key')
        self.assertTrue(kinds['Registrar']['globalRow'])
        self.assertIn('Bedrock model',kinds)
        self.assertNotIn('omit',json.dumps(rows))
        self.assertNotIn('get_cost_and_usage',calls)

    def test_manual_pagination(self):
        for key in ['NextMarker','nextToken','NextToken']:
            call=Mock(side_effect=[{key:'next'},{}])
            self.assertEqual(len(list(custom_pages(call,{}))),2)
            call.assert_called_with(**{key:'next'})

    def test_preview_precedes_slow_services(self):
        from threading import Event
        preview = Event()
        progress = []

        def read(service, operation, key, **kwargs):
            if operation == 'describe_vpcs':
                return [{'VpcId':'vpc-test','CidrBlock':'10.1.0.0/16'}]
            if service == 'dynamodb':
                self.assertTrue(preview.wait(2))
                return ['orders']
            return []

        def update(done, total, networks, rows):
            progress.append((done, total))
            if done == 1:
                self.assertEqual(rows[0]['name'], 'vpc-test')
                preview.set()

        _, rows = inventory(read, 'us-east-1', True, progress=update)
        self.assertEqual([r['name'] for r in rows], ['vpc-test','orders'])
        self.assertEqual(progress[-1], (len(progress),len(progress)))
