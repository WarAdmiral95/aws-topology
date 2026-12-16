"""Build or serve portable architecture snapshots."""
import argparse
from pathlib import Path


def collect(reader):
    def fetch(operation, key):
        return reader("ec2", "describe_" + operation.replace("-", "_"), key)

    def name(row, fallback):
        return next((tag['Value'] for tag in row.get('Tags', [])
                     if tag['Key'] == 'Name'), '') or fallback

    networks = {}
    for v in fetch('vpcs', 'Vpcs'):
        vid = v['VpcId']
        networks[vid] = dict(id=vid, name=name(v, vid), cidr=v['CidrBlock'],
                             gateways=[], subnets=[])
    for gateway in fetch('internet-gateways', 'InternetGateways'):
        for link in gateway['Attachments']:
            if link['VpcId'] in networks:
                networks[link['VpcId']]['gateways'].append(gateway['InternetGatewayId'])
    tables = {}
    for table in fetch('route-tables', 'RouteTables'):
        for link in table['Associations']:
            key = table['VpcId'] if link['Main'] else link.get('SubnetId')
            tables[key] = table
    subnets = {}
    for s in fetch('subnets', 'Subnets'):
        sid, vid = s['SubnetId'], s['VpcId']
        if vid not in networks:
            continue
        table = tables.get(sid, tables.get(vid, {}))
        route = next((r for r in table.get('Routes', [])
                      if r.get('DestinationCidrBlock') == '0.0.0.0/0'), None)
        target = 'Unknown' if not table else 'No default'
        if route:
            target = next((val for k, val in route.items()
                           if k.endswith('Id') and not k.startswith('Destination')), 'Other')
            if route.get('State') == 'blackhole':
                target += ' (blackhole)'
        item = dict(id=sid, name=name(s, sid), az=s['AvailabilityZone'],
                    cidr=s['CidrBlock'], table=table.get('RouteTableId', 'Unknown'),
                    target=target, nodes=[])
        networks[vid]['subnets'].append(item)
        subnets[sid] = item
    for n in fetch('nat-gateways', 'NatGateways'):
        if n.get('SubnetId') in subnets and n['State'] != 'deleted':
            subnets[n['SubnetId']]['nodes'].append(dict(kind='NAT', id=n['NatGatewayId'],
                name=name(n, n['NatGatewayId']), state=n['State'], type=n.get('ConnectivityType', '')))
    for reservation in fetch('instances', 'Reservations'):
        for i in reservation['Instances']:
            if i.get('SubnetId') in subnets and i['State']['Name'] != 'terminated':
                subnets[i['SubnetId']]['nodes'].append(dict(kind='EC2', id=i['InstanceId'],
                    name=name(i, i['InstanceId']), state=i['State']['Name'],
                    type=i['InstanceType'], ip=i.get('PrivateIpAddress', '')))
    return list(networks.values())


def main():
    import server
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--serve', action='store_true')
    mode.add_argument('--demo', action='store_true')
    mode.add_argument('--region', help='Region name or all')
    parser.add_argument('--profile', action='append')
    parser.add_argument('--output', type=Path, default=Path('architecture.html'))
    args = parser.parse_args()
    if args.serve:
        return server.serve()
    data = server.sample() if args.demo else server.scan(args.profile or [''], args.region)
    args.output.write_text(server.render(data))
    print(args.output.resolve().as_uri())
    if data['errors']:
        print('Partial discovery. See report for errors.')


if __name__ == '__main__':
    main()
