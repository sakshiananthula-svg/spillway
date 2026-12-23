// Project facts shown on the site. Edit TEAM with your group's names and roles.

export const PROJECT = {
  number: "12",
  name: "Spillway",
  title: "Elastic Asynchronous Task Execution & Dead-Letter Queue Orchestrator",
  college: "Geethanjali College of Engineering and Technology · Cyber Security",
  services: ["Amazon SQS", "Amazon DynamoDB", "AWS Lambda", "Amazon EC2", "AWS IAM"],
};

export const TEAM: { name: string; role: string; owns: string }[] = [
  { name: "Member 1", role: "Queue lead", owns: "SQS main queue, DLQ, redrive policy, visibility tuning" },
  { name: "Member 2", role: "Worker lead", owns: "Idempotent Lambda/EC2 workers, retry and backoff logic" },
  { name: "Member 3", role: "Data lead", owns: "DynamoDB job table, indexes, TTL, lifecycle tracking" },
  { name: "Member 4", role: "Security & test lead", owns: "IAM least privilege, burst load tests, results" },
  { name: "Member 5", role: "API & docs lead", owns: "Submission API, dashboard, report and slides" },
];

export const NAV = [
  { href: "/", label: "Overview" },
  { href: "/console", label: "Console" },
  { href: "/load", label: "Load test" },
  { href: "/dlq", label: "Dead letters" },
  { href: "/settings", label: "Tuning" },
  { href: "/blueprint", label: "Blueprint" },
];

export const OBJECTIVES = [
  {
    n: 1,
    title: "Async submission contract",
    text: "POST /api/jobs returns 202 Accepted in milliseconds with a job_id and tracking URL. An Idempotency-Key header makes retried submissions safe.",
    where: "/console",
  },
  {
    n: 2,
    title: "Durable buffering in SQS",
    text: "Bursts land in an SQS standard queue first. Producers never wait for workers; the queue absorbs the spike and workers drain it at their own pace.",
    where: "/load",
  },
  {
    n: 3,
    title: "Stateless, idempotent workers",
    text: "Lambda (or an EC2 pool) claims each job with a DynamoDB conditional write. Duplicate deliveries are skipped and only one result is ever recorded.",
    where: "/console",
  },
  {
    n: 4,
    title: "Visibility, retries and DLQ isolation",
    text: "Visibility timeout, exponential backoff and maxReceiveCount are tunable live. Poison messages are isolated in a dead-letter queue for triage and redrive.",
    where: "/settings",
  },
  {
    n: 5,
    title: "Lifecycle tracking",
    text: "Every job records status, attempts, queue wait, run time, end-to-end time, worker, and every failure reason in DynamoDB.",
    where: "/console",
  },
  {
    n: 6,
    title: "Synthetic burst load tests",
    text: "Fire hundreds of mixed jobs at once and watch the backlog rise and drain, workers scale out, and p50/p95 latency and DLQ counts come out.",
    where: "/load",
  },
];
