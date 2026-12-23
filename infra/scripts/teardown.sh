#!/usr/bin/env bash
# Delete everything the stack created (queues, table, Lambda, EC2, roles).
set -euo pipefail
REGION="${AWS_REGION:-ap-south-1}"
aws cloudformation delete-stack --region "$REGION" --stack-name spillway
aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name spillway
echo "Stack deleted. The code bucket is kept: aws s3 rb s3://\$CODE_BUCKET --force to remove it."
