#!/usr/bin/env bash
# Create or update the esports-site CloudFormation stack (the S3 website
# bucket), then upload the pages with upload_site.sh.
#
# Deploy the API stack first: the upload writes its ApiUrl into config.js.
# Defaults match AWS Academy Learner Lab. Override with environment variables:
#   SITE_STACK=esports-site API_STACK=esports-api AWS_DEFAULT_REGION=us-east-1
#   API_URL=http://<alb-dns-name>   (use this URL instead of looking up API_STACK)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SITE_STACK="${SITE_STACK:-esports-site}"
API_STACK="${API_STACK:-esports-api}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"

# Check for the API before creating anything, so a missing API stack doesn't
# leave behind an empty bucket.
if [[ -z "${API_URL:-}" ]]; then
  api_url="$(
    aws cloudformation describe-stacks \
      --stack-name "$API_STACK" \
      --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" \
      --output text 2>/dev/null || true
  )"
  if [[ -z "$api_url" || "$api_url" == "None" ]]; then
    echo "the $API_STACK stack has no ApiUrl output" >&2
    echo "deploy the API stack first, or run: API_URL=http://<alb-dns-name> $0" >&2
    exit 1
  fi
fi

# A stack whose first create failed is stuck in ROLLBACK_COMPLETE and can't be
# updated; it has to be deleted before deploying again.
status="$(
  aws cloudformation describe-stacks \
    --stack-name "$SITE_STACK" \
    --query "Stacks[0].StackStatus" \
    --output text 2>/dev/null || true
)"
if [[ "$status" == "ROLLBACK_COMPLETE" ]]; then
  echo "$SITE_STACK is in ROLLBACK_COMPLETE from an earlier failed deploy" >&2
  echo "run deploy/teardown_site.sh, then deploy again" >&2
  exit 1
fi

echo "deploying stack $SITE_STACK (usually under a minute)"
if ! aws cloudformation deploy \
  --stack-name "$SITE_STACK" \
  --template-file "$SCRIPT_DIR/site.yaml" \
  --no-fail-on-empty-changeset; then
  echo "stack deploy failed; the first failing event is usually the cause:" >&2
  aws cloudformation describe-stack-events \
    --stack-name "$SITE_STACK" \
    --query "StackEvents[?contains(ResourceStatus, 'FAILED')].[LogicalResourceId,ResourceStatusReason]" \
    --output text >&2 || true
  exit 1
fi

"$SCRIPT_DIR/upload_site.sh"
