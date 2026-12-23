# Deploying Spillway to AWS

Everything is created by one CloudFormation stack, so it can be removed again in one step.
Cost while running: EC2 t3.micro (free tier eligible) plus a few cents of SQS, DynamoDB and Lambda for a demo.
**Stop or delete the stack when you are done.**

Region used below: `ap-south-1` (Mumbai). Any region works; set `AWS_REGION`.

---

## Option A: one command (CloudShell)

1. Zip the project folder and upload it to **CloudShell** (Actions → Upload file), then:
   ```bash
   unzip spillway-project12.zip && cd spillway
   ```
2. Install the zip tool if needed: `sudo dnf install -y zip`
3. Deploy (pick a globally unique bucket name and a long admin token):
   ```bash
   export AWS_REGION=ap-south-1
   CODE_BUCKET=spillway-code-<yourname> ADMIN_TOKEN='choose-a-long-secret' infra/scripts/deploy.sh
   ```
   The script:
   - finds the default VPC and a public subnet,
   - builds `worker.zip` (Lambda) and `spillway-app.tar.gz` (EC2) and uploads them to the bucket,
   - deploys `infra/cloudformation.yaml`, opening port 80 **only to your current IP**,
   - prints the outputs, including `DashboardUrl`.
4. Wait ~2 minutes for the instance to finish its setup, then open `DashboardUrl`.
5. On the **Tuning** page, paste the admin token and press *Save token* (needed for load tests, DLQ actions and settings).

> CloudShell's IP is not your laptop's IP. If the page does not open from your laptop, update the stack's
> `AllowedCidr` parameter to `<your laptop IP>/32` (CloudFormation → Update → Use current template).

## Option B: the console, step by step

1. **S3**: create a bucket (`spillway-code-<yourname>`), keep *Block all public access* on.
   On your machine run `infra/scripts/package.sh` and upload `dist/worker.zip` and `dist/spillway-app.tar.gz`.
2. **CloudFormation** → Create stack → Upload `infra/cloudformation.yaml`.
   - CodeBucket: your bucket · AdminToken: a long secret · AllowedCidr: `<your IP>/32`
   - VpcId: the default VPC · SubnetId: a subnet with *auto-assign public IPv4* on
   - Acknowledge that the stack creates IAM roles with custom names.
3. When the stack is `CREATE_COMPLETE`, open the **Outputs** tab → `DashboardUrl`.

---

## Verify it (screenshots for the report)

| Check | Where |
|-------|-------|
| Queue has the redrive policy (maxReceiveCount 4 → `spillway-jobs-dlq`) | SQS → spillway-jobs → Dead-letter queue tab |
| Visibility timeout 60 s, receive wait 20 s | SQS → spillway-jobs → Details |
| Lambda trigger with *Report batch item failures* and max concurrency 10 | Lambda → spillway-worker → Configuration → Triggers |
| Lambda timeout 50 s (< 60 s visibility) | Lambda → Configuration → General |
| Table, two GSIs, TTL on `ttl` | DynamoDB → Tables → spillway-jobs → Indexes / Additional settings |
| Least-privilege policies | IAM → Roles → spillway-worker-role / spillway-api-role |
| Port 80 only, from your IP; no SSH | EC2 → Security groups |
| DLQ alarm | CloudWatch → Alarms → spillway-dlq-not-empty |

Then run the demo from the README. A load test from your laptop against AWS:

```bash
python3 loadtest/burst.py --url http://<DashboardUrl host> --jobs 500 --concurrency 40
```

Watch Lambda scale in **CloudWatch → Metrics → Lambda → ConcurrentExecutions** and the queue in
**SQS → Monitoring** (ApproximateNumberOfMessagesVisible / NotVisible).

## Tuning on AWS

The **Tuning** page calls `SetQueueAttributes`, so visibility timeout and maxReceiveCount change on the real
queue immediately. Keep visibility timeout above the Lambda timeout (50 s). If you lower visibility for an
experiment, lower the Lambda timeout first (Lambda → Configuration → General).

Worker settings such as backoff come from the Lambda's environment variables (`SPILLWAY_BACKOFF_BASE_S` etc.).

## Getting onto the instance

No SSH key and no port 22: use **EC2 → Connect → Session Manager**.

```bash
sudo systemctl status spillway-api
sudo journalctl -u spillway-api -f
```

Worker logs are in **CloudWatch Logs → /aws/lambda/spillway-worker** (one JSON line per event).

## Optional: EC2 worker pool instead of Lambda

The same worker code runs as an elastic thread pool: `infra/ec2/spillway-pool.service`
(`python3 -m spillway.pool_main`). To use it, attach the permissions from `infra/iam/worker-policy.json`
to the instance role, copy the unit to `/etc/systemd/system/`, `systemctl enable --now spillway-pool`,
and set the Lambda trigger to *disabled* so only one consumer type runs.

## Tear down

```bash
infra/scripts/teardown.sh
aws s3 rb s3://spillway-code-<yourname> --force
```

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Dashboard does not load | Wait 2-3 min after create; check `AllowedCidr` is your current IP; Session Manager → `journalctl -u spillway-api` |
| "admin token required" | Tuning page → paste the token → Save token |
| Jobs stay QUEUED | Lambda → Triggers: is the SQS trigger *Enabled*? Check the worker logs for errors |
| Same job runs twice | Expected only if a job outlives the visibility timeout; the record still shows one result. Raise visibility or keep Lambda timeout below it |
| DLQ list empties after a minute | SQS has no peek; the list holds messages for 60 s. Press refresh to load them again |
