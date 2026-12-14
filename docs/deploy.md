# Deploying to AWS

The system is deployed as two separate CloudFormation stacks:

| Stack | Created by | What's in it |
| --- | --- | --- |
| `esports-api` | `deploy/deploy_api.sh` (template `deploy/cloudformation.yaml`) | Security groups, RDS PostgreSQL and its Secrets Manager secret, launch template, Application Load Balancer, Auto Scaling group (1 to 3 instances), scaling policy |
| `esports-site` | `deploy/deploy_site.sh` (template `deploy/site.yaml`) | The S3 bucket, with static website hosting and a public-read policy, that serves the pages, `app.js`, `config.js`, and `styles.css` |

**The website bucket is separate from the API deployment.** Deleting `esports-api` never touches the website, and the other way round.

```text
browser ──HTTP──▶ S3 website: the four pages, app.js, config.js, styles.css                    [esports-site]
   └─ fetch() in app.js ──HTTP :80──▶ ALB ──:5000──▶ 1-3 × gunicorn + Flask ──:5432──▶ RDS PostgreSQL   [esports-api]
```

The browser loads the pages from S3. Each page's `app.js` then calls the API with `fetch()` at the load balancer address, which `deploy/upload_site.sh` writes into `config.js`. Flask allows cross-origin requests (flask-cors), which is what lets a page from the S3 address call the load balancer.

| Security group | Allows in | From |
| --- | --- | --- |
| ALB | 80 | anywhere |
| App (instances) | 5000 | the ALB group only |
| | 22 | the `SshCidr` parameter (closed by default) |
| DB (RDS) | 5432 | the app group only |

## Prerequisites

- AWS CLI v2 with current Learner Lab credentials in `~/.aws/credentials`. They expire with each lab session, so copy them again from **AWS Details → AWS CLI** every time you start the lab. See [Set your credentials](../README.md#set-your-credentials-every-time-you-start-the-lab). Check with `aws sts get-caller-identity`.
- Your changes pushed to `main` on GitHub. Each instance downloads `deploy/userdata-flask.sh` from `main` and clones the repo when it boots, so the repo must be public.
- For SSH only: the Learner Lab key saved as `~/.ssh/labsuser.pem` with `chmod 400`.

The scripts default to region `us-east-1`; set `AWS_DEFAULT_REGION` to change it. The template uses the key pair `vockey`, the instance profile `LabInstanceProfile`, and `t3.micro`.

## Deploy the API

```bash
deploy/deploy_api.sh
```

The script:

1. Looks up the account's default VPC and its default subnets in `us-east-1a` and `us-east-1b`. RDS and the load balancer both need two Availability Zones. Looking the IDs up means the same command works in each member's lab account.
2. Runs `aws cloudformation deploy --stack-name esports-api` with them as the `VpcId` and `SubnetIds` parameters. It creates the stack, or updates it if it already exists. A new stack takes about 10–15 minutes, mostly creating RDS.
3. Prints the load balancer address.

Extra template parameters go after the script name as `Key=Value`:

```bash
deploy/deploy_api.sh SshCidr=$(curl -s https://checkip.amazonaws.com)/32   # allow SSH from your IP
deploy/deploy_api.sh TargetRequestsPerInstance=50                          # scale out at a lower load
```

### What happens on each instance

The launch template's user data downloads `deploy/userdata-flask.sh` from GitHub and runs it once as root on first boot, passing the secret's ARN and the region. The script sets the timezone to `America/New_York`, installs Python 3.12, clones the repo and creates a virtual environment inside it, and runs `scripts/seed.py --if-empty`. That command creates the tables and loads the demo data only when the database is empty; an advisory lock stops two instances from seeding at once. Finally it starts gunicorn on port 5000 through `deploy/esports.service`. Output goes to `/var/log/cloud-init-output.log`.

## Where to read the load balancer address

- At the end of the `deploy/deploy_api.sh` output: `Load balancer: http://…`
- In the console: **CloudFormation → esports-api → Outputs → LoadBalancerDNS**
- From the CLI:

```bash
aws cloudformation describe-stacks --stack-name esports-api \
  --query "Stacks[0].Outputs[?OutputKey=='LoadBalancerDNS'].OutputValue" --output text
```

Use `http://`, not `https://`. A new instance takes a few minutes to pass its health check:

```bash
curl http://<load-balancer-address>/health     # {"status":"ok"}
```

## Website

Deploy the API first: the website upload reads the `esports-api` stack's `ApiUrl` output and writes it into `config.js`.

```bash
deploy/deploy_site.sh
```

The script:

1. Checks that `esports-api` has an `ApiUrl` output, and stops before creating anything if it doesn't.
2. Runs `aws cloudformation deploy --stack-name esports-site` with `deploy/site.yaml`. The stack is one S3 bucket named `esports-site-<account id>`, with static website hosting (`01-overview.html` is the index and error page) and a bucket policy that lets anyone read its files. Object ACLs stay blocked, so the policy is the only thing that makes files public. It takes under a minute.
3. Runs `deploy/upload_site.sh` (below), which ends by printing the site address:

```text
site is up: http://esports-site-<account id>.s3-website-us-east-1.amazonaws.com
```

Use `http://`; S3 website addresses don't serve HTTPS.

### Upload changed pages

```bash
deploy/upload_site.sh
```

It copies `src/esports/static/` to a temporary folder, sets `DEPLOY_URL` in that copy of `config.js` to the API's `ApiUrl`, and syncs the folder into the bucket. The sync deletes files that no longer exist locally and marks every file `Cache-Control: no-cache`, so the next page load shows the change. The repo's `config.js` keeps its `YOUR_DNS_NAME` placeholder, so pages opened locally still call `http://127.0.0.1:5000`. The script then checks that the site serves the new `config.js`, and warns if the API's `/health` doesn't answer yet.

Page changes don't need a push or a stack update; just run the script again. **Also run it after redeploying the API stack**: a new load balancer has a new address, and the pages keep calling the old one until `config.js` is uploaded again.

The scripts read these environment variables:

| Variable | Default | Use |
| --- | --- | --- |
| `SITE_STACK` | `esports-site` | Name of the website stack |
| `API_STACK` | `esports-api` | Stack whose `ApiUrl` output goes into `config.js` |
| `API_URL` | that `ApiUrl` output | Point the pages at another API address without looking up a stack |

### Where to read the website address

- At the end of the `deploy/deploy_site.sh` or `deploy/upload_site.sh` output: `site is up: http://…`
- In the console: **CloudFormation → esports-site → Outputs → WebsiteURL**
- From the CLI:

```bash
aws cloudformation describe-stacks --stack-name esports-site \
  --query "Stacks[0].Outputs[?OutputKey=='WebsiteURL'].OutputValue" --output text
```

### Tear down the website

```bash
deploy/teardown_site.sh
```

It empties the bucket (CloudFormation can't delete a bucket that still has files in it), deletes the `esports-site` stack, and waits until it's gone. The API stack is not affected. The bucket costs next to nothing, so it can stay up between work sessions; after the next `deploy/deploy_api.sh`, run `deploy/upload_site.sh` to point it at the new load balancer.

## Reset the demo data on RDS

The demo data's reservations are dated relative to the day they were loaded, so reset them on the morning of a demo. RDS isn't reachable from the internet, so run the seed script on an instance. Deploy with `SshCidr` set to your IP (above), then:

```bash
ASG=$(aws cloudformation describe-stack-resources --stack-name esports-api \
  --query "StackResources[?ResourceType=='AWS::AutoScaling::AutoScalingGroup'].PhysicalResourceId" --output text)
ID=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$ASG" \
  --query 'AutoScalingGroups[0].Instances[0].InstanceId' --output text)
IP=$(aws ec2 describe-instances --instance-ids "$ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
ssh -i ~/.ssh/labsuser.pem ec2-user@"$IP"
```

On the instance:

```bash
cd ~/esports-reservation-phase2
set -a; source /etc/esports.env; set +a          # the secret ARN and region
.venv/bin/python scripts/seed.py --reset         # or: --reset --dataset overwatch
```

The app reads the database on every request, and every instance shares it, so no restart is needed.

## Tear down the API

```bash
deploy/teardown_api.sh
```

It deletes the `esports-api` stack and waits until it's gone: the load balancer, the Auto Scaling group and its instances, RDS and its secret, and the security groups. Removing RDS takes about 5–10 minutes. The website stack is not affected.

Delete the stack at the end of each work session; RDS and the load balancer use lab budget while they exist.

## Updating a running deployment

User data runs only on first boot. To put new commits on the instances, push to `main` and replace them; the data stays in RDS:

```bash
ASG=$(aws cloudformation describe-stack-resources --stack-name esports-api \
  --query "StackResources[?ResourceType=='AWS::AutoScaling::AutoScalingGroup'].PhysicalResourceId" --output text)
aws autoscaling start-instance-refresh --auto-scaling-group-name "$ASG"
```

Template changes (`deploy/cloudformation.yaml`) are applied by running `deploy/deploy_api.sh` again.

Page changes (`src/esports/static/`) go up with `deploy/upload_site.sh`; the instances don't serve the pages, so they don't need replacing.

## Checking an instance

```bash
ssh -i ~/.ssh/labsuser.pem ec2-user@<instance-public-ip>
sudo tail -n 50 /var/log/cloud-init-output.log   # user data output
systemctl status esports
journalctl -u esports -n 50
curl -s http://localhost:5000/health
```

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `ExpiredToken` or `InvalidClientTokenId` | Credentials from an earlier lab session | Copy them again from **AWS Details** |
| `deploy_api.sh` says the deploy failed | A resource couldn't be created; the script prints the failed resources and reasons | Fix the cause, run `deploy/teardown_api.sh`, then deploy again |
| `503 Service Temporarily Unavailable` from the load balancer | No healthy instance yet | Wait a few minutes after a deploy; check the target health in **EC2 → Target groups** |
| Target stays unhealthy | User data failed | Check `/var/log/cloud-init-output.log` on the instance |
| `curl` or `git clone` fails in the log | The commit wasn't pushed, or the repo isn't public | Push to `main`; make the repo public |
| `AccessDenied` for Secrets Manager in the log | The instance isn't using `LabInstanceProfile` | Check the launch template's instance profile |
| No reservations show as booked | The demo data was loaded on an earlier day | [Reset the demo data](#reset-the-demo-data-on-rds) |
| `ssh` times out | SSH is closed by default | Deploy again with `SshCidr=<your-ip>/32` |
| `deploy_site.sh` says `esports-api` has no `ApiUrl` output | The API stack isn't deployed, or is still being created | Run `deploy/deploy_api.sh` and let it finish, or pass `API_URL=http://<load-balancer-address>` |
| `deploy_site.sh` fails with `AccessDenied` on `SiteBucketPolicy` | The account's Block Public Access setting rejects public bucket policies | Turn it off under **S3 → Block Public Access settings for this account**, run `deploy/teardown_site.sh`, then deploy again |
| A page says "The lounge database could not be reached." | The API has no healthy instance yet, or `config.js` still has an old load balancer address | Check `curl http://<load-balancer-address>/health`; after redeploying the API, run `deploy/upload_site.sh` |
