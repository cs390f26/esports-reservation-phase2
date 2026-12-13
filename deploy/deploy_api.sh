  #!/usr/bin/env bash
# Create or update the esports-api CloudFormation stack: security groups, RDS
# and its secret, launch template, load balancer, Auto Scaling group, and
# scaling policy (deploy/cloudformation.yaml). Prints the load balancer address.
#
# Instances download deploy/userdata-flask.sh from GitHub main when they boot,
# so push your changes before running this.
#
# Extra template parameters can be passed as Key=Value arguments, e.g.
#   deploy/deploy_api.sh SshCidr=$(curl -s https://checkip.amazonaws.com)/32
#   deploy/deploy_api.sh TargetRequestsPerInstance=50

set -euo pipefail

STACK=esports-api
TEMPLATE="$(cd "$(dirname "$0")" && pwd)/cloudformation.yaml"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"

# The account's default VPC. Each member's Learner Lab is a separate account
# with different IDs, so look them up instead of hard-coding them.
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true \
  --query 'Vpcs[0].VpcId' --output text)
if [[ -z "$VPC" || "$VPC" == "None" ]]; then
  echo "No default VPC found in $AWS_DEFAULT_REGION." >&2
  exit 1
fi

# Its default subnets in zones a and b: RDS and the ALB each need two zones,
# and us-east-1e is avoided because t3.micro may not be offered there.
SUBNETS=$(aws ec2 describe-subnets \
  --filters Name=vpc-id,Values="$VPC" Name=default-for-az,Values=true \
    Name=availability-zone,Values="${AWS_DEFAULT_REGION}a,${AWS_DEFAULT_REGION}b" \
  --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
if [[ $(tr ',' '\n' <<<"$SUBNETS" | grep -c .) -ne 2 ]]; then
  echo "Expected 2 default subnets in ${AWS_DEFAULT_REGION}a and b, found: '$SUBNETS'" >&2
  exit 1
fi

echo "Deploying $STACK into $VPC ($SUBNETS)."
echo "A new stack takes about 10-15 minutes, mostly creating RDS."

# Create the stack, or update it if it exists. On failure, show the recent
# events so the reason is visible without opening the console.
if ! aws cloudformation deploy \
  --stack-name "$STACK" \
  --template-file "$TEMPLATE" \
  --no-fail-on-empty-changeset \
  --parameter-overrides VpcId="$VPC" SubnetIds="$SUBNETS" "$@"; then
  aws cloudformation describe-stack-events --stack-name "$STACK" --max-items 15 \
    --query 'StackEvents[?contains(ResourceStatus, `FAILED`)].[LogicalResourceId,ResourceStatusReason]' \
    --output table >&2 || true
  echo "Deploy failed. A stack in ROLLBACK_COMPLETE must be deleted (deploy/teardown_api.sh) before deploying again." >&2
  exit 1
fi

ALB=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='LoadBalancerDNS'].OutputValue" --output text)

echo
echo "Load balancer: http://$ALB"
echo "New instances need a few minutes of setup before http://$ALB/health answers."
