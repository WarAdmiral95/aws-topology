import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from discovery import inventory, network_rows

ROOT = Path(__file__).resolve().parent
lock = Lock()


def sample():
    networks = json.loads((ROOT/'demo.json').read_text())
    rows = network_rows(networks)
    rows.extend([dict(kind='ALB',name='storefront',links=['app-lb','vpc-demo0'],refs={'dns':'shop.example.org'}),
                 dict(kind='Target group',name='api',links=['tg-app','app-lb','i-demo020','i-demo030'],
                      refs={'targets':['i-demo020','i-demo030'],'targetType':'instance'}),
                 dict(kind='CloudFront',name='shop-cdn',links=['shop.example.org','media.s3.amazonaws.com'],
                      refs={'origins':['shop.example.org','media.s3.amazonaws.com']}),
                 dict(kind='S3',name='media',links=[]),
                 dict(kind='Lambda',name='resize',links=['vpc-demo0','subnet-demo02']),
                 dict(kind='Aurora',name='orders-db',links=['aurora']),
                 dict(kind='RDS',name='orders-1',links=['orders-db','vpc-demo0'],refs={'cluster':'orders-db'})])
    rows.append(dict(kind='EKS', name='store-prod', links=['ACTIVE', '1.34', 'vpc-demo0'],
                     refs=dict(version='1.34', status='ACTIVE', vpc='vpc-demo0', incomplete=False)))
    for group, capacity, types, desired in [('system', 'ON_DEMAND', ['m6i.large'], 2),
                                             ('workers', 'SPOT', ['m6a.xlarge', 'm6i.xlarge'], 4)]:
        rows.append(dict(kind='EKS node group', name=group, links=['store-prod', capacity, *types],
                         refs=dict(cluster='store-prod', status='ACTIVE', capacity=capacity,
                                   types=types, version='1.34', ami='AL2023_x86_64_STANDARD',
                                   scaling=dict(minSize=1, desiredSize=desired, maxSize=8),
                                   subnets=['subnet-demo02','subnet-demo03'], issues=[])))
    for kind,name,fields,connections in [
        ('EBS volume','vol-example',{'Type':'gp3','Size (GiB)':'80'},[['EC2','i-demo020','Attachment']]),
        ('OpenSearch','catalog',{'Data nodes':'3','Instance type':'m6g.large.search'},[]),
        ('Timestream','telemetry',{'Tables':'1'},[]),
        ('Timestream table','events',{'Memory retention (hours)':'24'},[['Timestream','telemetry','Table']]),
        ('ECR','store-api',{'Image tags':'IMMUTABLE'},[]),
        ('CloudWatch alarm','high-cpu',{'State':'OK'},[['EC2','i-demo020','Alarm']])]:
        rows.append(dict(kind=kind,name=name,links=list(fields.values()),refs=dict(fields=fields,connections=connections)))
    return dict(demo=True, errors=[], snapshots=[dict(account='Example', region='ap-south-1',
        networks=networks, rows=rows)])


def render(data):
    return (ROOT/'template.html').read_text().replace('ICONS_HERE', (ROOT/'icons.json').read_text()).replace('GRAPH_HERE', (ROOT/'graph.js').read_text()).replace('DATA_HERE', json.dumps(data).replace('<', r'\u003c'))


class Results(list):
    incomplete = False


def custom_pages(call, params):
    args = params.copy()
    seen = set()
    while True:
        page = call(**args)
        yield page
        token = next((k for k in ('NextMarker','NextToken','nextToken','NextPageToken') if page.get(k)), None)
        if not token:
            return
        if page[token] in seen:
            raise ValueError('Repeated pagination token')
        seen.add(page[token])
        args[token] = page[token]


def reader(session, region, errors, label):
    from botocore.config import Config
    clients = {}
    client_lock = Lock()

    def read(service, operation, path, **params):
        result = Results()
        try:
            endpoint = 'us-east-1' if service=='route53domains' or params.get('Scope')=='CLOUDFRONT' else region
            key = service, endpoint
            # Serialize session access, but allow clients to make requests concurrently.
            with client_lock:
                if key not in clients:
                    if service in {'opensearchserverless','timestream-write','timestream-influxdb','bedrock','iot'}:
                        supported = session.get_available_regions(service)
                        if isinstance(supported, list) and supported and endpoint not in supported:
                            return result
                    clients[key] = session.client(service, region_name=endpoint,
                        config=Config(connect_timeout=5, read_timeout=30, retries={'max_attempts':2}))
                client = clients[key]
            if client.can_paginate(operation):
                pages = client.get_paginator(operation).paginate(**params)
            else:
                pages = custom_pages(getattr(client, operation), params)
            for page in pages:
                if page.get('failures'):
                    errors.append(f'{label} {operation} returned partial results')
                if service == 'ec2' and operation == 'describe_regions':
                    page = dict(Regions=[r['RegionName'] for r in page['Regions']])
                for key in path.split('.'):
                    page = page.get(key,{})
                if isinstance(page, dict):
                    if page:
                        result.append(page)
                else:
                    result.extend(page)
        except Exception as exc:
            code = getattr(exc,'response',{}).get('Error',{}).get('Code',type(exc).__name__)
            result.incomplete = True
            context = '/'.join(params[k] for k in ('clusterName','nodegroupName','name') if k in params)
            errors.append(f'{label} {service}.{operation} {context} · {code}')
        return result
    return read


def scan(profiles, requested, progress=None):
    import boto3
    errors, snapshots = [], []
    for profile in profiles:
        try:
            session = boto3.Session(profile_name=profile or None)
            home = session.region_name or 'us-east-1'
            if requested != 'all':
                home = requested
            account = session.client('sts',region_name=home).get_caller_identity()['Account']
            label = f'{profile or "Default"} / {account}'
            regions = (reader(session,home,errors,label)('ec2','describe_regions','Regions')
                       if requested == 'all' else [requested])
            for i, region in enumerate(regions):
                def notify(done, total, networks, rows):
                    if progress:
                        event = dict(region=region, done=done, total=total, index=i+1, regions=len(regions))
                        if networks is not None and not snapshots:
                            event['preview'] = dict(account=label,profile=profile,region=region,
                                                    networks=networks,rows=rows)
                        progress(event)
                networks, rows = inventory(reader(session,region,errors,label+' '+region),
                                           region,i==0,progress=notify if progress else None)
                snapshots.append(dict(account=label,profile=profile,region=region,networks=networks,rows=rows))
        except (BrokenPipeError, ConnectionResetError):
            raise
        except Exception as exc:
            errors.append(f'{profile or "Default"} · {type(exc).__name__} · check login, region and role access')
    return dict(demo=False,errors=errors,snapshots=snapshots)


def options():
    import boto3
    session = boto3.Session()
    return dict(profiles=session.available_profiles, regions=session.get_available_regions('ec2'))


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, content, mime='text/plain'):
        body = content.encode()
        self.send_response(status)
        self.send_header('Content-Type', mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        host = self.headers.get('Host','')
        return (host.split(':')[0] in ('localhost','127.0.0.1') and
                self.headers.get('Origin','http://'+host) == 'http://'+host)

    def do_GET(self):
        if not self.allowed():
            return self.respond(403,'Local access only')
        if self.path == '/':
            return self.respond(200,render(sample()),'text/html')
        if self.path == '/options':
            return self.respond(200,json.dumps(options()),'application/json')
        self.respond(404,'Unknown path')

    def do_POST(self):
        if not self.allowed() or self.path != '/scan' or self.headers.get('Content-Type') != 'application/json':
            return self.respond(403,'Invalid request')
        try:
            size = int(self.headers['Content-Length'])
            if not 0 < size <= 16384:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            profiles, region = payload['profiles'],payload['region']
            opts = options()
            if (not isinstance(profiles,list) or not profiles or
                any(p not in ['']+opts['profiles'] for p in profiles)
                or region not in ['all']+opts['regions']):
                raise ValueError
        except (TypeError,KeyError,ValueError):
            return self.respond(400,'Check profile and region')
        if not lock.acquire(False):
            return self.respond(409,'Scan in progress')
        try:
            profiles = list(dict.fromkeys(profiles))
            if self.headers.get('Accept') != 'application/x-ndjson':
                return self.respond(200,json.dumps(scan(profiles,region)),'application/json')
            self.send_response(200)
            self.send_header('Content-Type','application/x-ndjson')
            self.send_header('Cache-Control','no-store')
            self.end_headers()

            def send(event):
                self.wfile.write((json.dumps(event)+'\n').encode())
                self.wfile.flush()

            send({'result':scan(profiles, region, send)})
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            lock.release()


def serve():
    ThreadingHTTPServer((os.getenv('ATLAS_BIND','127.0.0.1'),8080),Handler).serve_forever()
