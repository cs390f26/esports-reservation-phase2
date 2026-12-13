#!/usr/bin/env bash
# Empty the website bucket and delete the esports-site stack. The API stack is
# left alone; tear it down separately.
#   SITE_STACK=esports-site AWS_DEFAULT_REGION=us-east-1

set -euo pipefail

SITE_STACK="${SITE_STACK:-esports-site}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"

if ! aws cloudformation describe-stacks --stack-name "$SITE_STACK" >/dev/null 2>&1; then
  echo "no $SITE_STACK stack to delete"
  exit 0
fi

# Look the bucket up by resource rather than by output, so this also works for a
# stack that failed partway through creating.
BUCKET="$(
  aws cloudformation describe-stack-resources \
    --stack-name "$SITE_STACK" \
    --logical-resource-id SiteBucket \
    --query "StackResources[0].PhysicalResourceId" \
    --output text 2>/dev/null || true
)"

# CloudFormation can't delete a bucket that still has files in it.
if [[ -n "$BUCKET" && "$BUCKET" != "None" ]] &&
  aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
  echo "emptying s3://$BUCKET"
  aws s3 rm "s3://$BUCKET" --recursive
fi

echo "deleting stack $SITE_STACK"
aws cloudformation delete-stack --stack-name "$SITE_STACK"
aws cloudformation wait stack-delete-complete --stack-name "$SITE_STACK"
echo "website stack deleted"
