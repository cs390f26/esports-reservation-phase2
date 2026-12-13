#!/usr/bin/env bash
# Upload src/esports/static/ to the esports-site bucket. config.js is rewritten
# on the way up so DEPLOY_URL points at the API stack's load balancer. The copy
# in the repo is not changed, so local development keeps using 127.0.0.1:5000.
#
# Run this again after editing a page; the stack doesn't need redeploying.
#   SITE_STACK=esports-site API_STACK=esports-api AWS_DEFAULT_REGION=us-east-1
#   API_URL=http://<alb-dns-name>   (use this URL instead of looking up API_STACK)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
STATIC_DIR="$SCRIPT_DIR/../src/esports/static"
SITE_STACK="${SITE_STACK:-esports-site}"
API_STACK="${API_STACK:-esports-api}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"

# Print one output of a stack, or nothing if the stack or output is missing.
stack_output() {
  local value
  value="$(
    aws cloudformation describe-stacks \
      --stack-name "$1" \
      --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" \
      --output text 2>/dev/null || true
  )"
  [[ "$value" == "None" ]] || printf "%s" "$value"
}

BUCKET="$(stack_output "$SITE_STACK" BucketName)"
WEBSITE_URL="$(stack_output "$SITE_STACK" WebsiteURL)"
if [[ -z "$BUCKET" ]]; then
  echo "no bucket found in the $SITE_STACK stack; run deploy/deploy_site.sh first" >&2
  exit 1
fi

API_URL="${API_URL:-$(stack_output "$API_STACK" ApiUrl)}"
API_URL="${API_URL%/}"
if [[ -z "$API_URL" ]]; then
  echo "the $API_STACK stack has no ApiUrl output" >&2
  echo "deploy the API stack first, or run: API_URL=http://<alb-dns-name> $0" >&2
  exit 1
fi

# Work on a copy so the repo's config.js keeps its placeholder.
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
cp -R "$STATIC_DIR"/. "$TMP_DIR"/
sed "s|^const DEPLOY_URL = .*|const DEPLOY_URL = \"$API_URL\";|" \
  "$STATIC_DIR/config.js" >"$TMP_DIR/config.js"
if ! grep -qF "const DEPLOY_URL = \"$API_URL\";" "$TMP_DIR/config.js"; then
  echo "could not set DEPLOY_URL: config.js needs a line starting with 'const DEPLOY_URL ='" >&2
  exit 1
fi

# --delete removes files that no longer exist locally. no-cache makes browsers
# check for a new copy on every load, so a re-upload shows up right away.
echo "uploading to s3://$BUCKET (API: $API_URL)"
aws s3 sync "$TMP_DIR" "s3://$BUCKET" \
  --delete \
  --exclude ".DS_Store" \
  --cache-control "no-cache"

if curl -fsS --max-time 10 "$WEBSITE_URL/config.js" | grep -qF "$API_URL"; then
  echo "site is up: $WEBSITE_URL"
else
  echo "uploaded, but $WEBSITE_URL/config.js did not answer with the new API URL" >&2
  echo "check the bucket policy in the S3 console (Permissions tab)" >&2
  exit 1
fi

# The pages still load if the API is down, but they show a load error.
if ! curl -fsS --max-time 10 "$API_URL/health" >/dev/null 2>&1; then
  echo "warning: $API_URL/health did not answer yet; the pages will show a load" >&2
  echo "error until the API's instances pass their health checks" >&2
fi
