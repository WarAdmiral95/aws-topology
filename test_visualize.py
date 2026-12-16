import unittest
from visualize import collect


class SnapshotTest(unittest.TestCase):
    def test_routes(self):
        replies = [
            dict(Vpcs=[dict(VpcId='v', CidrBlock='10.0.0.0/16')]),
            dict(InternetGateways=[]),
            dict(RouteTables=[
                dict(VpcId='v', RouteTableId='main', Associations=[dict(Main=True)],
                     Routes=[dict(DestinationCidrBlock='0.0.0.0/0', GatewayId='igw-1')]),
                dict(VpcId='v', RouteTableId='custom',
                     Associations=[dict(Main=False, SubnetId='b')],
                     Routes=[dict(DestinationCidrBlock='0.0.0.0/0', NatGatewayId='nat-1')])]),
            dict(Subnets=[dict(VpcId='v', SubnetId=x, CidrBlock='test', AvailabilityZone='az')
                          for x in 'ab']),
            dict(NatGateways=[dict(SubnetId='a', State='available', NatGatewayId='nat-1')]),
            dict(Reservations=[dict(Instances=[dict(SubnetId='b', InstanceId='i-1',
                InstanceType='t3.micro', State=dict(Name='running'))])])]
        a, b = collect(lambda service, op, key: replies.pop(0)[key])[0]['subnets']
        self.assertEqual(a['target'], 'igw-1')
        self.assertEqual(b['target'], a['nodes'][0]['id'])
        self.assertEqual(b['nodes'][0]['id'], 'i-1')
