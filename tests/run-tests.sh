#!/usr/bin/env bash
# Run every test. The AWS tests use moto (in-memory SQS/DynamoDB) and are
# skipped if moto is not installed: pip install -r requirements-dev.txt
set -euo pipefail
cd "$(dirname "$0")"
python3 -m unittest -v test_worker_local test_api test_aws_moto
