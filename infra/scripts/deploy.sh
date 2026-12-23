#!/usr/bin/env bash
# One-command deploy (run in CloudShell or with the AWS CLI configured).
#   CODE_BUCKET=my-unique-bucket ADMIN_TOKEN=some-long-secret infra/scripts/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${CODE_BUCKET:?set CODE_BUCKET}"; : "${ADMIN_TOKEN:?set ADMIN_TOKEN (12+ chars)}"
REGION="${AWS_REGION:-ap-south-1}"
MYIP="$(curl -s https://checkip.amazonaws.com || echo 0.0.0.0)"
VPC_ID="${VPC_ID:-$(aws ec2 describe-vpcs --region "$REGION" --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)}"
SUBNET_ID="${SUBNET_ID:-$(aws ec2 describe-subnets --region "$REGION" --filters Name=vpc-id,Values="$VPC_ID" Name=map-public-ip-on-launch,Values=true --query 'Subnets[0].SubnetId' --output text)}"
echo "VPC $VPC_ID  subnet $SUBNET_ID  your IP $MYIP"

aws s3api head-bucket --bucket "$CODE_BUCKET" 2>/dev/null || \
  aws s3 mb "s3://$CODE_BUCKET" --region "$REGION"
infra/scripts/package.sh "$CODE_BUCKET"

aws cloudformation deploy --region "$REGION" --stack-name spillway \
  --template-file infra/cloudformation.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides CodeBucket="$CODE_BUCKET" AdminToken="$ADMIN_TOKEN" AllowedCidr="${MYIP}/32" VpcId="$VPC_ID" SubnetId="$SUBNET_ID"

aws cloudformation describe-stacks --region "$REGION" --stack-name spillway \
  --query "Stacks[0].Outputs" --output table
