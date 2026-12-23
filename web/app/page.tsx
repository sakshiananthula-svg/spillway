"use client";

import Link from "next/link";
import { Architecture, Lifecycle } from "@/components/architecture";
import { Reservoir } from "@/components/charts";
import { Card, Code } from "@/components/ui";
import { usePoll, type Stats, fmtMs } from "@/lib/api";
import { OBJECTIVES, PROJECT } from "@/lib/project";

export default function Overview() {
  const { data: s } = usePoll<Stats>("/api/stats", 1500);
  return (
    <>
      {/* Hero */}
      <section className="relative overflow-hidden border-b border-line bg-grid">
        <div className="pointer-events-none absolute -left-40 top-10 h-[30rem] w-[30rem] rounded-full bg-water/10 blur-3xl" />
        <div className="pointer-events-none absolute -right-20 -top-20 h-80 w-80 rounded-full bg-dead/10 blur-3xl" />
        <div className="mx-auto grid max-w-7xl items-center gap-10 px-6 py-16 lg:grid-cols-[1.1fr_1fr]">
          <div>
            <p className="font-mono text-xs uppercase tracking-[0.2em] text-water">Project {PROJECT.number} · {PROJECT.services.join(" · ")}</p>
            <h1 className="mt-4 text-5xl font-semibold leading-[1.05] tracking-tight md:text-6xl">
              Bursts go in the queue.<br />
              <span className="text-water">Failures go</span> <span className="text-dead">over the spillway.</span>
            </h1>
            <p className="mt-6 max-w-xl text-lg leading-relaxed text-mist">
              {PROJECT.name} is an elastic job platform: clients get an instant <b className="text-white">202 Accepted</b>,
              SQS absorbs the spike, idempotent workers drain it, and anything that keeps failing is isolated in a
              dead-letter queue for triage instead of blocking everyone else.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/console" className="rounded-lg bg-water px-5 py-2.5 text-sm font-semibold text-ink hover:bg-tide">Submit a job →</Link>
              <Link href="/load" className="rounded-lg border border-line bg-white/5 px-5 py-2.5 text-sm font-medium hover:bg-white/10">Run a burst test</Link>
            </div>
          </div>
          <Card title="Live system" right={<span className="font-mono text-[11px] text-ok">{s ? `${s.settings.mode} mode` : "…"}</span>} className="glow">
            <Reservoir visible={s?.queue.visible ?? 0} delayed={s?.queue.delayed ?? 0} inFlight={s?.queue.in_flight ?? 0}
              dlq={s?.queue.dlq ?? 0} workers={s?.pool ? s.pool.workers : null} busy={s?.pool?.busy ?? 0} />
            <div className="mt-4 grid grid-cols-3 gap-3 text-center font-mono text-xs">
              <div><div className="text-lg text-ok">{s?.jobs.SUCCEEDED ?? "–"}</div><div className="text-mist">succeeded</div></div>
              <div><div className="text-lg text-warn">{s?.jobs.RETRYING ?? "–"}</div><div className="text-mist">retrying</div></div>
              <div><div className="text-lg text-white">{fmtMs(s?.latency_ms.end_to_end_p95)}</div><div className="text-mist">p95 end-to-end</div></div>
            </div>
          </Card>
        </div>
      </section>

      {/* Problem */}
      <section className="mx-auto max-w-7xl px-6 py-16">
        <p className="font-mono text-xs uppercase tracking-[0.2em] text-water">01 · Problem statement</p>
        <div className="mt-3 grid gap-10 lg:grid-cols-2">
          <h2 className="text-3xl font-semibold tracking-tight md:text-4xl">
            Long batch jobs inside a web request time out, and they take every user down with them.
          </h2>
          <div className="space-y-4 text-mist">
            <p>When a request handler resizes images or builds reports synchronously, a burst of work exhausts request
              timeouts and ties up the threads that interactive users need. One bad job retried in a tight loop can stall a whole service.</p>
            <p>Reliable distributed execution needs three things: <b className="text-white">durable buffering</b> so bursts are never lost,
              <b className="text-white"> tuned visibility timeouts and retries</b> so slow or flaky work gets another chance without being run twice,
              and <b className="text-white">isolated failure triage</b> so poison messages are set aside instead of retried forever.</p>
          </div>
        </div>
        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {[
            ["Without a queue", "Client waits 30 s, the request times out, the user retries, the server does the work twice.", "text-dead"],
            ["With Spillway", "Client gets a job_id in ~10 ms. Work happens on workers that scale with the backlog.", "text-ok"],
            ["When it keeps failing", "After maxReceiveCount deliveries the message moves to the DLQ with its reason, ready to fix and redrive.", "text-warn"],
          ].map(([t, d, c]) => (
            <div key={t} className="rounded-2xl border border-line bg-panel/60 p-5">
              <h3 className={`font-semibold ${c}`}>{t}</h3>
              <p className="mt-2 text-sm leading-relaxed text-mist">{d}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Architecture */}
      <section className="border-y border-line bg-deep/60">
        <div className="mx-auto max-w-7xl px-6 py-16">
          <p className="font-mono text-xs uppercase tracking-[0.2em] text-water">02 · Architecture</p>
          <h2 className="mt-3 text-3xl font-semibold tracking-tight">Submit fast, buffer durably, work idempotently, isolate failures</h2>
          <div className="mt-8 rounded-2xl border border-line bg-ink/60 p-4"><Architecture /></div>
          <div className="mt-6 grid gap-4 text-sm text-mist md:grid-cols-4">
            <p><b className="text-white">API on EC2.</b> Validates, writes the job to DynamoDB, sends one SQS message, answers 202.</p>
            <p><b className="text-white">SQS standard queue.</b> At-least-once delivery, visibility timeout, long polling, redrive policy to the DLQ.</p>
            <p><b className="text-white">Lambda workers.</b> SQS event source mapping, partial batch failures, max concurrency as the elastic ceiling. An EC2 pool runs the same code.</p>
            <p><b className="text-white">DynamoDB.</b> Job lifecycle, conditional writes for idempotency, status index for the dashboard, TTL cleanup.</p>
          </div>
        </div>
      </section>

      {/* Lifecycle */}
      <section className="mx-auto max-w-7xl px-6 py-16">
        <p className="font-mono text-xs uppercase tracking-[0.2em] text-water">03 · Job lifecycle</p>
        <h2 className="mt-3 text-3xl font-semibold tracking-tight">Every job is a small state machine, guarded by conditional writes</h2>
        <div className="mt-8 rounded-2xl border border-line bg-panel/50 p-4"><Lifecycle /></div>
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          <Card title="Idempotency, twice">
            <ul className="space-y-2 text-sm text-mist">
              <li><b className="text-white">At submission:</b> the same <Code>Idempotency-Key</Code> always returns the same job_id (a put-if-absent write).</li>
              <li><b className="text-white">At execution:</b> a worker may only claim a job that is QUEUED/RETRYING, or RUNNING with an expired lease. A finished job is never run again; a duplicate delivery is just acknowledged.</li>
              <li><b className="text-white">At completion:</b> the result is written only if this worker still holds the lease, so one job records one result.</li>
            </ul>
          </Card>
          <Card title="Retry timeline (defaults)">
            <ol className="space-y-2 font-mono text-xs text-mist">
              <li><span className="text-tide">t=0</span>   delivery 1 fails → visible again after ~1 s (backoff)</li>
              <li><span className="text-tide">t≈1s</span>  delivery 2 fails → wait ~2 s</li>
              <li><span className="text-tide">t≈3s</span>  delivery 3 fails → wait ~4 s</li>
              <li><span className="text-tide">t≈7s</span>  delivery 4 fails → receive count = maxReceiveCount (4)</li>
              <li><span className="text-dead">next</span>  SQS redrive policy moves it to <b className="text-dead">spillway-jobs-dlq</b></li>
            </ol>
          </Card>
        </div>
      </section>

      {/* Objectives */}
      <section className="border-t border-line bg-deep/60">
        <div className="mx-auto max-w-7xl px-6 py-16">
          <p className="font-mono text-xs uppercase tracking-[0.2em] text-water">04 · Objectives → where to see them</p>
          <h2 className="mt-3 text-3xl font-semibold tracking-tight">Six objectives, each demonstrable live</h2>
          <div className="mt-8 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {OBJECTIVES.map((o) => (
              <Link key={o.n} href={o.where} className="group rounded-2xl border border-line bg-panel/60 p-5 transition hover:border-water/50">
                <div className="font-mono text-xs text-water">0{o.n}</div>
                <h3 className="mt-2 font-semibold">{o.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-mist">{o.text}</p>
                <p className="mt-3 font-mono text-xs text-water opacity-70 group-hover:opacity-100">open {o.where} →</p>
              </Link>
            ))}
          </div>
        </div>
      </section>
    </>
  );
}
