#!/usr/bin/env bash
# Delete the esports-api CloudFormation stack and everything it created: the
# load balancer, Auto Scaling group and its instances, RDS and its secret, and
# the security groups. Waits until the stack is gone.
#
# The website bucket is a separate stack (esports-site) and is not touched.

set -euo pipefail

STACK=esports-api
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"

# Nothing to do if the stack doesn't exist. Any other error (for example,
# expired Learner Lab credentials) is shown and stops the script.
if ! status=$(aws cloudformation describe-stacks --stack-name "$STACK" 2>&1); then
  if grep -q "does not exist" <<<"$status"; then
    echo "$STACK does not exist; nothing to delete."
    exit 0
  fi
  echo "$status" >&2
  exit 1
fi

echo "Deleting $STACK. Removing RDS takes about 5-10 minutes."
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK"
echo "$STACK deleted."
