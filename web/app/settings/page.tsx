"use client";

import { useEffect, useState } from "react";
import { Button, Card, Code, Offline, PageHead } from "@/components/ui";
import { api, usePoll, type Settings } from "@/lib/api";

type Field = { key: keyof Settings; label: string; unit?: string; min: number; max: number; step?: number; help: string };

const QUEUE: Field[] = [
  { key: "visibility_timeout_s", label: "Visibility timeout", unit: "s", min: 1, max: 900, help:
    "How long a received message stays hidden from other workers. Too short: a slow job reappears and is delivered again while still running. Too long: a crashed worker's job waits this long before anyone retries it. Rule of thumb: about 6x the normal run time, and always longer than the Lambda timeout." },
  { key: "max_receive_count", label: "maxReceiveCount", min: 1, max: 20, help:
    "Deliveries allowed before the redrive policy moves a message to the DLQ. Higher tolerates longer upstream outages; lower isolates poison messages faster." },
  { key: "backoff_base_s", label: "Backoff base", unit: "s", min: 0, max: 60, help:
    "After a transient failure the worker sets the message's visibility to base × 2^(attempt−1) with jitter, so retries spread out instead of hammering a struggling upstream." },
  { key: "backoff_max_s", label: "Backoff cap", unit: "s", min: 0, max: 900, help: "Upper limit for a single retry delay." },
  { key: "heartbeat", label: "Visibility heartbeat", min: 0, max: 1, help:
    "1 = while a job runs, the worker keeps extending its visibility and lease. Set 0 and submit a 'slow' job to watch SQS deliver it twice and the idempotency lease stop a second result." },
];
const POOL: Field[] = [
  { key: "workers_min", label: "Workers (min)", min: 0, max: 64, help: "Always-on workers in the EC2/local pool." },
  { key: "workers_max", label: "Workers (max)", min: 1, max: 64, help: "Elastic ceiling. On Lambda this is the event source mapping's MaximumConcurrency." },
  { key: "backlog_per_worker", label: "Backlog per worker", min: 1, max: 100, help: "Target messages per worker. The autoscaler runs ceil(backlog / this) workers, within min and max." },
  { key: "batch_size", label: "Batch size", min: 1, max: 10, help: "Messages per ReceiveMessage call (SQS allows up to 10)." },
  { key: "failure_injection", label: "Failure injection", min: 0, max: 1, step: 0.05, help: "Chaos: probability that any job fails transiently, on top of its own behaviour." },
];

export default function SettingsPage() {
  const { data, error, reload } = usePoll<Settings>("/api/settings", 5000);
  const [form, setForm] = useState<Partial<Settings>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const [token, setToken] = useState("");

  useEffect(() => { if (data && !Object.keys(form).length) setForm(data); }, [data, form]);
  useEffect(() => { setToken(localStorage.getItem("spillway-admin-token") || ""); }, []);

  async function save() {
    setMsg(null);
    const changes: Record<string, number> = {};
    for (const f of [...QUEUE, ...POOL]) {
      const v = form[f.key];
      if (data && v !== data[f.key]) changes[f.key] = Number(v);
    }
    if (!Object.keys(changes).length) { setMsg("Nothing changed."); return; }
    try {
      const r = await api<{ changed: object; queue: object }>("/api/settings", { method: "PUT", body: JSON.stringify(changes) });
      setMsg("Saved. " + JSON.stringify(r.queue));
      setForm({});
      reload();
    } catch (e) { setMsg("Error: " + (e as Error).message); }
  }
  async function reset() {
    if (!confirm("Delete every job and message in the LOCAL database?")) return;
    try { await api("/api/admin/reset", { method: "POST" }); setMsg("Local data cleared."); }
    catch (e) { setMsg("Error: " + (e as Error).message); }
  }

  const row = (f: Field) => (
    <div key={f.key} className="grid gap-2 border-t border-line/60 py-4 md:grid-cols-[220px_160px_1fr] md:items-start">
      <label htmlFor={f.key} className="text-sm font-medium">{f.label}</label>
      <div className="flex items-center gap-2">
        <input id={f.key} type="number" min={f.min} max={f.max} step={f.step ?? 1} value={String(form[f.key] ?? "")}
          onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
          className="w-24 rounded-lg border border-line bg-ink px-3 py-1.5 font-mono text-sm text-white outline-none focus:border-water" />
        <span className="text-xs text-mist">{f.unit}</span>
      </div>
      <p className="text-sm leading-relaxed text-mist">{f.help}</p>
    </div>
  );

  return (
    <>
      <PageHead kicker="Objective 4 · tuning" title="Visibility, retries and the elastic pool">
        These are the knobs the project asks you to tune. Changes apply at once. In AWS mode, saving also calls
        <Code>SetQueueAttributes</Code> on the real queue (VisibilityTimeout and RedrivePolicy).
      </PageHead>
      <Offline error={error} />
      <div className="mx-auto mt-8 grid max-w-7xl gap-6 px-6">
        <Card title={`Queue · ${data?.queue ?? ""} → ${data?.dlq ?? ""}`}>{QUEUE.map(row)}</Card>
        <Card title="Worker pool (EC2 / local)">{POOL.map(row)}</Card>
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={save}>Save changes</Button>
          {data?.mode === "local" && <Button kind="danger" onClick={reset}>Reset local data</Button>}
          {msg && <span className="text-sm text-tide">{msg}</span>}
        </div>
        <Card title="Admin token">
          <p className="mb-3 text-sm text-mist">
            If the API was started with <Code>SPILLWAY_ADMIN_TOKEN</Code>, changing settings, load tests and DLQ actions need it.
            It is kept only in this browser.
          </p>
          <div className="flex gap-2">
            <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="token"
              className="w-72 rounded-lg border border-line bg-ink px-3 py-1.5 font-mono text-sm" />
            <Button kind="ghost" onClick={() => { localStorage.setItem("spillway-admin-token", token); setMsg("Token saved in this browser."); }}>Save token</Button>
          </div>
        </Card>
        <Card title="Experiments to try">
          <ol className="list-decimal space-y-2 pl-5 text-sm text-mist">
            <li>Set <b className="text-white">heartbeat = 0</b>, visibility 5 s, then submit a <Code>slow</Code> job (15 s). It is delivered again after 5 s: the console shows the duplicate, and only one result is recorded.</li>
            <li>Set <b className="text-white">maxReceiveCount = 2</b> and run &ldquo;Bad day upstream&rdquo;. Many more flaky jobs reach the DLQ. Raise it to 6 and compare.</li>
            <li>Set <b className="text-white">workers max = 2</b>, run &ldquo;Flash burst&rdquo;, then max = 12. Compare drain time and p95 on the Load test page.</li>
            <li>Set <b className="text-white">failure injection = 0.3</b> and watch retries and backoff in the event stream.</li>
          </ol>
        </Card>
      </div>
    </>
  );
}
