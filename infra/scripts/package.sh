#!/usr/bin/env bash
# Build the two artifacts CloudFormation needs and (optionally) upload them.
#   infra/scripts/package.sh                 -> dist/worker.zip, dist/spillway-app.tar.gz
#   infra/scripts/package.sh my-code-bucket  -> also uploads to s3://my-code-bucket/
set -euo pipefail
cd "$(dirname "$0")/../.."
rm -rf dist && mkdir -p dist/lambda

# Lambda: handler + the spillway package (boto3 is already in the Lambda runtime)
cp lambda/handler.py dist/lambda/
cp -r spillway dist/lambda/
find dist/lambda -name __pycache__ -prune -exec rm -rf {} +
(cd dist/lambda && zip -qr ../worker.zip .)

# EC2: python package, built website, service files
if [ ! -d web/out ]; then (cd web && npm ci && npm run build); fi
tar --exclude=__pycache__ -czf dist/spillway-app.tar.gz spillway web/out infra/ec2 config.json
mkdir -p dist && echo "built: $(ls -1 dist | tr '\n' ' ')"

if [ "${1:-}" != "" ]; then
  aws s3 cp dist/worker.zip "s3://$1/worker.zip"
  aws s3 cp dist/spillway-app.tar.gz "s3://$1/spillway-app.tar.gz"
  echo "uploaded to s3://$1/"
fi
