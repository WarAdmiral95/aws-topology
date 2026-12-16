# AWS Topology

AWS Topology discovers AWS resources and shows their configuration relationships in an interactive map. Discovery uses read-only AWS calls. It does not query Cost Explorer.

For a quick preview without credentials, open [demo.html](demo.html) locally in a browser.

## Start the dashboard

Use Docker with the Compose plugin on Linux. Run the commands from the `aws-visualizer` directory. The first build downloads Python and Boto3. The host AWS CLI is optional for users who already have configured credentials.

```sh
mkdir -p "$HOME/.aws"
export LOCAL_UID=$(id -u) LOCAL_GID=$(id -g)
docker compose up --build --wait
```

Compose uses host networking during the Linux image build to avoid stalled PyPI downloads. The running container uses the normal Compose network and publishes only to loopback. If an older build is stuck, cancel it with Ctrl+C and rerun the command above.

Open [localhost:8080](http://localhost:8080). The first view is fictional data. Click **Discover AWS**, select profiles and a region, then click **Start discovery**. Use Ctrl/⌘ to select multiple profiles. Select **All enabled regions** for a sequential scan, which can take several minutes. Keep the tab open. Only one scan runs at a time. Stop with `docker compose down`.

### Compose settings

Set these in your shell before starting Compose. The AWS directory must exist and be readable by the container user.

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | Host port on 127.0.0.1 |
| `AWS_DIR` | `$HOME/.aws` | AWS configuration and credentials mounted read-only at `/tmp/.aws` |
| `LOCAL_UID`, `LOCAL_GID` | `1000` each | Container user and group. The startup commands use your host IDs. |
| `AWS_PROFILE`, `AWS_DEFAULT_REGION` | Host values if set | SDK defaults. The dashboard has a separate region selector. |

After pulling changes, repeat `docker compose up --build --wait` and reload the browser. Use `docker compose ps` to check health and `docker compose logs --tail 50 visualizer` to diagnose startup failures.

## Switch regions

Use the header region selector next to the account. Before your first scan, picking a region opens the profile dialog. After a scan, choosing a new region starts discovery using the active profile. The SDK list includes regions that may require account opt-in or additional permissions. A check mark means the snapshot is available in this tab. Use ↻ to refresh it. Reloading clears the tab cache. Offline HTML reports only list regions included in the file.

## Explore a snapshot

- **Architecture** opens on a service map. Each card counts resources of one type. The overview groups repeated relationships, keeps one incoming connection per service and leaves membership and IPv4 routes for resource details. It is a summary, so a line between services does not imply every instance is connected.
- Select a service to browse its resources or use sidebar search. A service with a single resource opens directly from the map. Select a resource to inspect its direct neighbors, six per page. Click a neighbor to follow the relationship. Choose **All services** to return.
- Solid lines represent configuration references. Orange dashed lines indicate inferred matches between CloudFront origins and DNS names, or IP targets and unique private IPs. Lines do not establish traffic flow.
- Drag cards to rearrange them, drag the background to pan and scroll to zoom. Use the minus or plus on a focused VPC or subnet to collapse or expand its children. Fit reframes the diagram. Reset layout restores the current view. Positions are temporary and reset when navigating.
- **VPC topology** shows subnet membership and IPv4 default routes. **Inventory** provides searchable resource details. Select an identifier to filter related rows.
- SVG and PNG capture the current diagram page, including cards outside the viewport. Other pages and hidden relationships are excluded. Draw.io exports editable labeled shapes and connectors. VPC topology has its own SVG export. The offline demo.html includes the same diagram controls. Icons are embedded from the [AWS Architecture Icons package](https://aws.amazon.com/architecture/icons/).

## Inspect EKS

Refresh your region and choose EKS in the service sidebar or Inventory filter. The cluster table lists managed node groups, capacity, configured instance types, scaling limits, desired count, Kubernetes version and health. Click a group name for AMI type, disk size, launch template ID, Auto Scaling groups and subnet IDs when available.

In-service types come from Auto Scaling instances, separate from the EKS configured list. Launch templates may omit the configured types from EKS. Desired size is the configured scaling target. The dashboard does not check Kubernetes node readiness. Fargate profiles appear separately. This view excludes self-managed groups, Karpenter pools and EKS Auto Mode nodes.

## Discovery performance

The web dashboard shows a partial preview of the first region while other service checks run. Up to eight requests run concurrently within a region. Profiles and regions are processed in sequence. Wait for the scan timestamp before treating results as complete, and check any discovery warnings.

## Inventory scope

The service map shows current inventory. EC2-Other can include more than the EBS volumes, owned snapshots and other networking resources shown here. Transfer, requests and historical usage do not have a one-to-one mapping to current resources. Bedrock model identifiers come from CloudWatch Invocations metric metadata, alongside Bedrock application inference profiles and provisioned throughput. These identifiers are not proof of billed model usage.

Select a resource to view details. OpenSearch includes domain node count, instance type and EBS size. Timestream includes LiveAnalytics databases, tables and retention settings, plus InfluxDB instances and clusters. CloudWatch covers metric and composite alarms and log groups. WAFv2 covers regional and CloudFront web ACLs with ALB and CloudFront references where available. Registrar covers domains registered with Route 53. Secrets Manager only lists metadata. IoT Core covers registered things and topic rules.

## Authentication

Use trusted local profiles. Only profile names and region choices go to the browser for authentication. The container can read every credential in the mounted directory. Set AWS_DIR to a dedicated AWS configuration directory to limit access. Keep the app on loopback. Anyone with local access to the web endpoint can trigger scans with the configured credentials and view results.

1. **Access keys** — Export AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in the host shell before starting Compose. Include AWS_SESSION_TOKEN for temporary keys. Choose Default credentials. Compose passes these variables to the container, where Docker administrators can inspect them. Prefer short-lived profiles. Recreate the container after changing environment variables.
2. **IAM Identity Center / SSO** — Configure on the host with `aws configure sso --profile work`, then `aws sso login --profile work`. Select work. The mount is read-only. Renew expired SSO sessions on the host and refresh the page.
3. **Named profiles** — Use existing ~/.aws/config and ~/.aws/credentials files or run `aws configure --profile dev` on the host.
4. **AssumeRole** — Add a profile like this to ~/.aws/config. The source needs sts:AssumeRole and the destination role must trust it. Select production to assume it.

```ini
[profile production]
role_arn = arn:aws:iam::123456789012:role/ArchitectureReader
source_profile = work
region = ap-south-1
```

5. **Mixed accounts** — Select Default credentials, work, dev and production together as needed. Each selection uses its own SDK session. Explicit profiles use their configured source. Interactive MFA prompts inside the container are unsupported. Authenticate on the host first.

## Docker without Compose

```sh
docker build --network host -t aws-visualizer .
docker run --rm --init --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:8080:8080 -v "$HOME/.aws:/tmp/.aws:ro" aws-visualizer
```

### Generate an offline HTML report

The following command uses named profiles from the mounted AWS directory. Replace them with your own profiles. Use `--region all` for every enabled region or omit `--profile` for default credentials. To use shell credentials with plain Docker, pass `-e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN` before the image name. Compose forwards these variables automatically.

```sh
mkdir -p output
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/output:/output" -v "$HOME/.aws:/tmp/.aws:ro" \
  aws-visualizer --region ap-south-1 --profile dev --profile production
```

Open `output/architecture.html` locally. To change the filename, append `--output my-map.html`. To generate sample data, replace the arguments after the image name with `--demo`. This file is overwritten even on partial discovery. Keep snapshots private. They include account IDs, resource identifiers, IPs and DNS names. The web app keeps results in memory until reload.

## Coverage and permissions

The following are discovery actions by IAM service prefix. Grant only the groups you need. The SDK calls STS GetCallerIdentity first. Failed API calls appear as discovery warnings. The scanner skips some services when the installed SDK lists no endpoint for the selected region. Empty results during partial scans are inconclusive.

| Prefix | Actions |
|---|---|
| ec2 | DescribeRegions, DescribeVpcs, DescribeSubnets, DescribeRouteTables, DescribeInternetGateways, DescribeNatGateways, DescribeInstances, DescribeTransitGateways, DescribeTransitGatewayAttachments, DescribeVpcPeeringConnections, DescribeVolumes, DescribeSnapshots, DescribeAddresses, DescribeVpcEndpoints |
| elasticloadbalancing | DescribeLoadBalancers, DescribeTargetGroups, DescribeTargetHealth |
| autoscaling | DescribeAutoScalingGroups |
| rds | DescribeDBInstances, DescribeDBClusters (including Aurora) |
| elasticache | DescribeCacheClusters, DescribeServerlessCaches |
| ecs | ListClusters, ListServices, DescribeServices, ListTasks (Fargate) |
| eks | ListClusters, DescribeCluster, ListNodegroups, DescribeNodegroup, ListFargateProfiles |
| lambda | ListFunctions |
| apigateway | GET on /restapis and /apis |
| dynamodb | ListTables |
| sqs | ListQueues |
| sns | ListTopics |
| s3 | ListAllMyBuckets |
| cloudfront | ListDistributions |
| route53 | ListHostedZones |
| es | ListDomainNames, DescribeDomains |
| aoss | ListCollections |
| timestream | DescribeEndpoints, ListDatabases, ListTables |
| timestream-influxdb | ListDbInstances, ListDbClusters |
| cloudwatch | DescribeAlarms, ListMetrics |
| logs | DescribeLogGroups |
| wafv2 | ListWebACLs, ListResourcesForWebACL |
| route53domains | ListDomains |
| kms | ListKeys, ListAliases |
| secretsmanager | ListSecrets |
| ecr | DescribeRepositories |
| bedrock | ListInferenceProfiles, ListProvisionedModelThroughputs |
| iot | ListThings, ListTopicRules |

The VPC diagram groups EC2 primary interfaces and subnet-associated NAT gateways by subnet. Arrows show configured IPv4 default routes. The service inventory includes ALB/NLB, target registrations, cluster and subnet memberships, and other available configuration references. Global resources (S3 bucket list, CloudFront, Route 53 hosted zones, registered domains and CloudFront web ACLs) are fetched once per profile and shown across its regional views. The inventory excludes object contents, records, Kubernetes workloads and application traffic. Shared IDs help trace configuration. Text matches alone do not establish dependencies or reachability.

## Offline tests

Build the image first. The tests use simulated AWS responses and run with container networking disabled.

```sh
docker run --rm --network none -v "$PWD:/tests:ro" -w /tests --entrypoint python aws-visualizer -m unittest
```
