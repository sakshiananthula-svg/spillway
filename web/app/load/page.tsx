"use client";

import { useState } from "react";
import { LineChart } from "@/components/charts";
import { Button, Card, Offline, PageHead, Stat, cx } from "@/components/ui";
import { api, fmtMs, fmtTime, usePoll, type LoadTest } from "@/lib/api";

const PRESETS: { name: string; desc: string; count: number; rate: number; mix: Record<string, number> }[] = [
  { name: "Flash burst", desc: "300 mixed jobs at once: the classic spike", count: 300, rate: 0,
    mix: { thumbnail: 40, email: 30, report: 15, flaky: 12, poison: 3 } },
  { name: "Steady stream", desc: "400 jobs at 40 per second", count: 400, rate: 40,
    mix: { thumbnail: 45, email: 40, report: 15 } },
  { name: "Bad day upstream", desc: "200 jobs, half of them flaky", count: 200, rate: 0,
    mix: { email: 30, flaky: 60, poison: 5, invalid: 5 } },
  { name: "Big batch", desc: "1,000 quick jobs at once", count: 1000, rate: 0,
    mix: { email: 70, thumbnail: 30 } },
];

export default function LoadPage() {
  const [preset, setPreset] = useState(0);
  const [count, setCount] = useState(PRESETS[0].count);
  const [rate, setRate] = useState(PRESETS[0].rate);
  const [mix, setMix] = useState<Record<string, number>>(PRESETS[0].mix);
  const [active, setActive] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const { data: list, error } = usePoll<LoadTest[]>("/api/loadtests", 2000);
  const current = active ?? list?.[0]?.id ?? null;
  const { data: lt } = usePoll<LoadTest>(current ? `/api/loadtests/${current}` : null, 1000);

  function pick(i: number) {
    setPreset(i); setCount(PRESETS[i].count); setRate(PRESETS[i].rate); setMix(PRESETS[i].mix);
  }
  async function start() {
    setErr(null);
    try {
      const r = await api<LoadTest>("/api/loadtests", { method: "POST", body: JSON.stringify({ count, rate, mix }) });
      setActive(r.id);
    } catch (e) { setErr((e as Error).message); }
  }

  const sm = lt?.samples ?? [];
  const totalW = Object.values(mix).reduce((a, b) => a + b, 0) || 1;

  return (
    <>
      <PageHead kicker="Objective 6 · synthetic burst load" title="Throw a spike at it, watch it drain">
        The load tester submits jobs through the same submit path the API uses, tagged with a batch id (or run loadtest/burst.py to fire real HTTP requests). It samples the queue twice a second,
        then reports drain time, throughput, latency percentiles, retries and dead letters once every job has finished.
      </PageHead>
      <Offline error={error} />
      <div className="mx-auto mt-8 grid max-w-7xl gap-6 px-6 lg:grid-cols-[380px_minmax(0,1fr)]">
        <Card title="Configure">
          <div className="grid gap-2">
            {PRESETS.map((p, i) => (
              <button key={p.name} onClick={() => pick(i)}
                className={cx("rounded-xl border p-3 text-left transition", i === preset ? "border-water bg-water/10" : "border-line hover:border-water/40")}>
                <div className="text-sm font-semibold">{p.name}</div>
                <div className="text-xs text-mist">{p.desc}</div>
              </button>
            ))}
          </div>
          <div className="mt-5 grid grid-cols-2 gap-3">
            <label className="grid gap-1 text-xs text-mist">Jobs
              <input type="number" min={1} max={5000} value={count} onChange={(e) => setCount(+e.target.value)}
                className="rounded-lg border border-line bg-ink px-3 py-2 font-mono text-sm text-white" />
            </label>
            <label className="grid gap-1 text-xs text-mist">Rate / s (0 = all at once)
              <input type="number" min={0} max={1000} value={rate} onChange={(e) => setRate(+e.target.value)}
                className="rounded-lg border border-line bg-ink px-3 py-2 font-mono text-sm text-white" />
            </label>
          </div>
          <div className="mt-4 space-y-2">
            <div className="text-xs text-mist">Job mix</div>
            {Object.entries(mix).map(([t, w]) => (
              <div key={t} className="flex items-center gap-2 text-xs">
                <span className="w-20 font-mono">{t}</span>
                <input type="range" min={0} max={100} value={w} onChange={(e) => setMix({ ...mix, [t]: +e.target.value })} className="flex-1 accent-sky-400" />
                <span className="w-10 text-right font-mono text-mist">{Math.round((w / totalW) * 100)}%</span>
              </div>
            ))}
          </div>
          <Button className="mt-5 w-full" onClick={start} disabled={lt?.status === "submitting"}>Start load test</Button>
          {err && <p className="mt-2 text-sm text-dead">{err}</p>}
        </Card>

        <div className="grid gap-6">
          <Card title={lt ? `${lt.id} · ${lt.label}` : "No test yet"} right={lt && (
            <span className={cx("font-mono text-xs", lt.status === "done" ? "text-ok" : "text-warn")}>
              {lt.status === "done" ? "drained" : `${lt.status} ${lt.submitted}/${lt.count}`}
            </span>)}>
            {lt ? (
              <LineChart xs={sm.map((s) => `${Math.round(s.t)}s`)} series={[
                { key: "b", label: "backlog", color: "#38bdf8", values: sm.map((s) => s.backlog) },
                { key: "f", label: "in flight", color: "#22d3ee", values: sm.map((s) => s.in_flight) },
                { key: "w", label: "workers", color: "#e2e8f0", values: sm.map((s) => s.workers) },
                { key: "d", label: "DLQ", color: "#fb7185", values: sm.map((s) => s.dlq) },
              ]} height={260} />
            ) : <p className="text-sm text-mist">Pick a preset and press Start. The chart fills in live.</p>}
          </Card>
          {lt?.summary && (
            <Card title="Result">
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Stat label="drain time" value={`${lt.summary.drain_s} s`} tone="water" />
                <Stat label="throughput" value={`${lt.summary.throughput_per_s}/s`} />
                <Stat label="succeeded" value={lt.summary.succeeded} tone="ok" />
                <Stat label="dead-lettered" value={lt.summary.dead_lettered} tone="dead" />
                <Stat label="p50 end-to-end" value={fmtMs(lt.summary.e2e_p50_ms)} />
                <Stat label="p95 end-to-end" value={fmtMs(lt.summary.e2e_p95_ms)} />
                <Stat label="p99 end-to-end" value={fmtMs(lt.summary.e2e_p99_ms)} />
                <Stat label="p95 queue wait" value={fmtMs(lt.summary.queue_wait_p95_ms)} />
                <Stat label="retried jobs" value={lt.summary.retried} tone="warn" />
                <Stat label="duplicates skipped" value={lt.summary.duplicates_skipped} />
                <Stat label="peak backlog" value={lt.summary.peak_backlog} />
                <Stat label="peak workers" value={lt.summary.peak_workers} />
              </div>
              <p className="mt-4 text-sm text-mist">
                Submitting {lt.summary.submitted} jobs took {lt.submit_s ?? "–"} s, yet nothing waited on the workers: the queue held the
                spike while workers scaled out to {lt.summary.peak_workers}. Jobs that kept failing were isolated in the DLQ instead of blocking the rest.
              </p>
            </Card>
          )}
          <Card title="History">
            <table className="w-full text-sm">
              <thead className="text-left font-mono text-[11px] uppercase tracking-wider text-mist">
                <tr><th className="pb-2">test</th><th>started</th><th>jobs</th><th>drain</th><th>p95</th><th>ok</th><th>dlq</th></tr>
              </thead>
              <tbody>
                {(list ?? []).map((t) => (
                  <tr key={t.id} onClick={() => setActive(t.id)} className={cx("cursor-pointer border-t border-line/60 hover:bg-white/[0.03]", t.id === current && "bg-water/5")}>
                    <td className="py-2 font-mono text-xs text-water">{t.id} <span className="text-mist">{t.label}</span></td>
                    <td className="font-mono text-xs text-mist">{fmtTime(t.started_at)}</td>
                    <td className="font-mono text-xs">{t.count}</td>
                    <td className="font-mono text-xs">{t.summary ? `${t.summary.drain_s} s` : t.status}</td>
                    <td className="font-mono text-xs">{fmtMs(t.summary?.e2e_p95_ms)}</td>
                    <td className="font-mono text-xs text-ok">{t.summary?.succeeded ?? "–"}</td>
                    <td className="font-mono text-xs text-dead">{t.summary?.dead_lettered ?? "–"}</td>
                  </tr>
                ))}
                {list && !list.length && <tr><td colSpan={7} className="py-4 text-center text-mist">No load tests run yet.</td></tr>}
              </tbody>
            </table>
          </Card>
        </div>
      </div>
    </>
  );
}
