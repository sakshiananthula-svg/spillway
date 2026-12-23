"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { LineChart, Reservoir } from "@/components/charts";
import { Button, Card, Code, Offline, PageHead, Pre, Stat, StatusPill, cx } from "@/components/ui";
import { api, ago, fmtMs, fmtTime, shortId, usePoll, type EventItem, type Job, type Sample, type Stats, type Status } from "@/lib/api";

const TYPES: Record<string, string> = {
  thumbnail: '{"key": "uploads/cat.jpg", "width": 4032, "height": 3024}',
  report: '{"rows": 50000}',
  email: '{"to": "customer@example.com"}',
  flaky: '{"fail_rate": 0.6}',
  slow: '{"seconds": 15}',
  poison: "{}",
  invalid: "{}",
};
const FILTERS: (Status | "")[] = ["", "QUEUED", "RUNNING", "RETRYING", "SUCCEEDED", "DEAD_LETTERED", "DISCARDED"];
const EVENT_COLOR: Record<string, string> = {
  succeeded: "text-ok", retry: "text-warn", dead_lettered: "text-dead", duplicate: "text-tide",
  lost_lease: "text-tide", scale: "text-water", error: "text-dead", started: "text-mist", queued: "text-mist",
};

function SubmitForm({ onSubmitted }: { onSubmitted: (id: string) => void }) {
  const [type, setType] = useState("thumbnail");
  const [payload, setPayload] = useState(TYPES.thumbnail);
  const [key, setKey] = useState("");
  const [count, setCount] = useState(1);
  const [reply, setReply] = useState<{ code: number; body: unknown; ms: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: types } = usePoll<Record<string, string>>("/api/job-types", 60000);

  async function submit() {
    setErr(null);
    let p: unknown;
    try { p = JSON.parse(payload || "{}"); } catch { setErr("Payload is not valid JSON"); return; }
    setBusy(true);
    try {
      let last: { code: number; body: unknown; ms: number } | null = null;
      for (let i = 0; i < count; i++) {
        const t0 = performance.now();
        const res = await fetch("/api/jobs", {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(key ? { "Idempotency-Key": key } : {}) },
          body: JSON.stringify({ type, payload: p }),
        });
        const body = await res.json();
        last = { code: res.status, body, ms: Math.round(performance.now() - t0) };
        if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
        if (count === 1) onSubmitted(body.job_id);
      }
      setReply(last);
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <Card title="Submit a job · POST /api/jobs">
      <div className="grid gap-4">
        <div className="flex flex-wrap gap-2">
          {Object.keys(TYPES).map((t) => (
            <button key={t} onClick={() => { setType(t); setPayload(TYPES[t]); }}
              className={cx("rounded-lg border px-3 py-1.5 font-mono text-xs transition",
                t === type ? "border-water bg-water/10 text-water" : "border-line text-mist hover:text-white",
                (t === "poison" || t === "invalid") && t !== type && "text-dead/80")}>{t}</button>
          ))}
        </div>
        <p className="text-sm text-mist">{types?.[type]}</p>
        <label className="grid gap-1 text-xs text-mist">payload (JSON)
          <textarea value={payload} onChange={(e) => setPayload(e.target.value)} rows={3}
            className="rounded-lg border border-line bg-ink px-3 py-2 font-mono text-sm text-white outline-none focus:border-water" />
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className="grid gap-1 text-xs text-mist">Idempotency-Key (optional)
            <input value={key} onChange={(e) => setKey(e.target.value)} placeholder="order-1042"
              className="rounded-lg border border-line bg-ink px-3 py-2 font-mono text-sm text-white outline-none focus:border-water" />
          </label>
          <label className="grid gap-1 text-xs text-mist">How many
            <input type="number" min={1} max={50} value={count} onChange={(e) => setCount(Math.max(1, Math.min(50, +e.target.value || 1)))}
              className="rounded-lg border border-line bg-ink px-3 py-2 font-mono text-sm text-white outline-none focus:border-water" />
          </label>
        </div>
        <div className="flex items-center gap-3">
          <Button onClick={submit} disabled={busy}>{busy ? "Sending…" : `Submit ${count > 1 ? count + " jobs" : "job"}`}</Button>
          {err && <span className="text-sm text-dead">{err}</span>}
        </div>
        {reply && (
          <div className="slide-in">
            <div className="mb-1 flex items-center gap-2 font-mono text-xs">
              <span className={reply.code === 202 ? "text-ok" : "text-tide"}>HTTP {reply.code} {reply.code === 202 ? "Accepted" : "OK (same key → same job)"}</span>
              <span className="text-mist">in {reply.ms} ms</span>
            </div>
            <Pre>{JSON.stringify(reply.body, null, 2)}</Pre>
          </div>
        )}
      </div>
    </Card>
  );
}

function JobDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { data: job, error } = usePoll<Job>(`/api/jobs/${id}`, 1000);
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50" onClick={onClose}>
      <aside className="slide-in h-full w-full max-w-xl overflow-y-auto border-l border-line bg-deep p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <h2 className="font-mono text-sm text-mist">job {id}</h2>
          <button onClick={onClose} className="text-mist hover:text-white" aria-label="close">✕</button>
        </div>
        {error && <p className="mt-4 text-dead">{error}</p>}
        {job && (
          <div className="mt-4 space-y-5">
            <div className="flex items-center gap-3"><span className="text-2xl font-semibold">{job.type}</span><StatusPill status={job.status} /></div>
            <div className="grid grid-cols-3 gap-3">
              <Stat label="attempts" value={job.attempts} />
              <Stat label="queue wait" value={fmtMs(job.queue_wait_ms)} />
              <Stat label="run time" value={fmtMs(job.duration_ms)} />
              <Stat label="end to end" value={fmtMs(job.total_ms)} tone="water" />
              <Stat label="duplicates" value={job.duplicates_skipped ?? 0} tone={job.duplicates_skipped ? "water" : "default"} />
              <Stat label="worker" value={<span className="text-sm">{job.worker_id ?? "–"}</span>} />
            </div>
            {job.dead_letter_reason && (
              <div className="rounded-xl border border-dead/40 bg-dead/10 p-3 text-sm text-dead">{job.dead_letter_reason}</div>
            )}
            {job.status === "RETRYING" && job.next_retry_at && (
              <div className="rounded-xl border border-warn/40 bg-warn/10 p-3 text-sm text-warn">
                Last error: {job.last_error}. Visible again at {fmtTime(job.next_retry_at)}.
              </div>
            )}
            <div>
              <h3 className="mb-2 font-mono text-xs uppercase tracking-wider text-mist">Timeline</h3>
              <ol className="relative space-y-3 border-l border-line pl-4">
                {(job.history ?? []).map((h, i) => (
                  <li key={i} className="text-sm">
                    <span className={cx("absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full",
                      h.event === "succeeded" ? "bg-ok" : h.event === "failed" ? (h.kind === "permanent" ? "bg-dead" : "bg-warn") : "bg-water")} />
                    <span className="font-mono text-xs text-mist">{fmtTime(h.at)}</span>{" "}
                    <b>{h.event}</b>
                    {h.attempt && <span className="text-mist"> · attempt {h.attempt}</span>}
                    {h.worker && <span className="text-mist"> · {h.worker}</span>}
                    {h.ms != null && <span className="text-mist"> · {fmtMs(h.ms)}</span>}
                    {h.error && <div className="mt-0.5 text-xs text-warn">{h.kind}: {h.error}{h.retry_in_s != null && ` → retry in ${h.retry_in_s}s`}</div>}
                  </li>
                ))}
              </ol>
            </div>
            <div><h3 className="mb-2 font-mono text-xs uppercase tracking-wider text-mist">Payload</h3><Pre>{JSON.stringify(job.payload, null, 2)}</Pre></div>
            {job.result != null && <div><h3 className="mb-2 font-mono text-xs uppercase tracking-wider text-mist">Result</h3><Pre>{JSON.stringify(job.result, null, 2)}</Pre></div>}
            <p className="text-xs text-mist">Poll this from any client: <Code>GET /api/jobs/{id}</Code></p>
          </div>
        )}
      </aside>
    </div>
  );
}

export default function ConsolePage() {
  const [filter, setFilter] = useState<Status | "">("");
  const [open, setOpen] = useState<string | null>(null);
  const { data: s, error } = usePoll<Stats>("/api/stats", 1000);
  const { data: jobs } = usePoll<Job[]>(`/api/jobs?limit=60${filter ? `&status=${filter}` : ""}`, 1000);
  const { data: samples } = usePoll<Sample[]>("/api/metrics?since=0", 2000);
  const [events, setEvents] = useState<EventItem[]>([]);
  const seq = useRef(0);

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("job");
    if (id) setOpen(id);
  }, []);

  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const ev = await api<EventItem[]>(`/api/events?since=${seq.current}`);
        if (ev.length && alive) {
          seq.current = ev[ev.length - 1].seq;
          setEvents((old) => [...ev.reverse(), ...old].slice(0, 80));
        }
      } catch { /* shown by the stats banner */ }
      if (alive) setTimeout(tick, 1000);
    };
    tick();
    return () => { alive = false; };
  }, []);

  const recent = useMemo(() => (samples ?? []).slice(-180), [samples]);
  const xs = recent.map((r) => new Date(r.t * 1000).toLocaleTimeString([], { minute: "2-digit", second: "2-digit" }));

  return (
    <>
      <PageHead kicker="Console · live" title="Submit, buffer, work, track">
        Send a job and you get <b className="text-white">202 Accepted</b> with a tracking id straight away. Watch it move through the queue,
        get claimed by a worker, retry with backoff, or fall into the dead-letter queue.
      </PageHead>
      <Offline error={error} />
      <div className="mx-auto mt-8 grid max-w-7xl gap-6 px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
        <SubmitForm onSubmitted={(id) => setOpen(id)} />
        <Card title="Queue right now" right={<span className="font-mono text-[11px] text-mist">{s?.settings.queue}</span>}>
          <Reservoir visible={s?.queue.visible ?? 0} delayed={s?.queue.delayed ?? 0} inFlight={s?.queue.in_flight ?? 0}
            dlq={s?.queue.dlq ?? 0} workers={s?.pool ? s.pool.workers : null} busy={s?.pool?.busy ?? 0} />
          <div className="mt-4 grid grid-cols-3 gap-3 md:grid-cols-6">
            <Stat label="queued" value={s?.jobs.QUEUED ?? "–"} tone="water" />
            <Stat label="running" value={s?.jobs.RUNNING ?? "–"} />
            <Stat label="retrying" value={s?.jobs.RETRYING ?? "–"} tone="warn" />
            <Stat label="succeeded" value={s?.jobs.SUCCEEDED ?? "–"} tone="ok" />
            <Stat label="dead-lettered" value={s?.jobs.DEAD_LETTERED ?? "–"} tone="dead" />
            <Stat label="jobs / min" value={s?.pool?.per_min ?? "–"} />
          </div>
          <div className="mt-3 grid grid-cols-3 gap-3">
            <Stat label="p50 end-to-end" value={fmtMs(s?.latency_ms.end_to_end_p50)} />
            <Stat label="p95 end-to-end" value={fmtMs(s?.latency_ms.end_to_end_p95)} />
            <Stat label="p95 queue wait" value={fmtMs(s?.latency_ms.queue_wait_p95)} />
          </div>
        </Card>
      </div>

      <div className="mx-auto mt-6 grid max-w-7xl gap-6 px-6 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Card title="Last 3 minutes · sampled every second">
          <LineChart xs={xs} series={[
            { key: "b", label: "backlog", color: "#38bdf8", values: recent.map((r) => r.visible + r.delayed) },
            { key: "f", label: "in flight", color: "#22d3ee", values: recent.map((r) => r.in_flight) },
            { key: "w", label: "workers", color: "#e2e8f0", values: recent.map((r) => r.workers) },
            { key: "d", label: "DLQ", color: "#fb7185", values: recent.map((r) => r.dlq) },
          ]} />
        </Card>
        <Card title="Event stream">
          <ul className="h-[268px] space-y-1.5 overflow-y-auto pr-1 font-mono text-xs">
            {events.length === 0 && <li className="text-mist">Waiting for activity…</li>}
            {events.map((e) => (
              <li key={e.seq} className="slide-in flex gap-2">
                <span className="shrink-0 text-mist/70">{fmtTime(e.at)}</span>
                <span className={cx("w-24 shrink-0", EVENT_COLOR[e.kind] ?? "text-white")}>{e.kind.replace("_", " ")}</span>
                <button className="min-w-0 truncate text-left text-[#cbd5e1] hover:text-white" onClick={() => e.job_id && setOpen(e.job_id)}>
                  {e.job_id && <span className="text-mist">[{shortId(e.job_id)}] </span>}{e.text}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="mx-auto mt-6 max-w-7xl px-6">
        <Card title="Jobs · DynamoDB" right={
          <div className="flex flex-wrap gap-1">
            {FILTERS.map((f) => (
              <button key={f || "all"} onClick={() => setFilter(f)}
                className={cx("rounded-md px-2 py-1 font-mono text-[11px]", filter === f ? "bg-water/15 text-water" : "text-mist hover:text-white")}>
                {f ? f.replace("_", " ").toLowerCase() : "all"}
              </button>
            ))}
          </div>
        }>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left font-mono text-[11px] uppercase tracking-wider text-mist">
                <tr><th className="pb-2">job</th><th>type</th><th>status</th><th>attempts</th><th>wait</th><th>run</th><th>total</th><th>submitted</th><th>note</th></tr>
              </thead>
              <tbody>
                {(jobs ?? []).map((j) => (
                  <tr key={j.job_id} onClick={() => setOpen(j.job_id)} className="cursor-pointer border-t border-line/60 hover:bg-white/[0.03]">
                    <td className="py-2 font-mono text-xs text-water">{shortId(j.job_id)}</td>
                    <td className="font-mono text-xs">{j.type}{j.batch_id && <span className="ml-1 text-mist">· {j.batch_id}</span>}</td>
                    <td><StatusPill status={j.status} /></td>
                    <td className="font-mono text-xs">{j.attempts}</td>
                    <td className="font-mono text-xs text-mist">{fmtMs(j.queue_wait_ms)}</td>
                    <td className="font-mono text-xs text-mist">{fmtMs(j.duration_ms)}</td>
                    <td className="font-mono text-xs">{fmtMs(j.total_ms)}</td>
                    <td className="font-mono text-xs text-mist">{ago(j.created_at, s?.now)}</td>
                    <td className="max-w-[260px] truncate text-xs text-mist">
                      {j.idempotency_key && <span className="text-tide">key:{j.idempotency_key} </span>}
                      {j.duplicates_skipped ? <span className="text-tide">{j.duplicates_skipped} dup skipped </span> : null}
                      {j.status !== "SUCCEEDED" && j.last_error}
                    </td>
                  </tr>
                ))}
                {jobs && jobs.length === 0 && <tr><td colSpan={9} className="py-6 text-center text-mist">No jobs yet. Submit one above.</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
      {open && <JobDrawer id={open} onClose={() => setOpen(null)} />}
    </>
  );
}
