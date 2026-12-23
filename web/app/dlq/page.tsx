"use client";

import { useState } from "react";
import { Button, Card, Code, Offline, PageHead, Pre, cx } from "@/components/ui";
import { api, ago, fmtTime, shortId, usePoll, type DlqItem } from "@/lib/api";

export default function DlqPage() {
  const { data, error, reload } = usePoll<DlqItem[]>("/api/dlq", 3000);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const items = data ?? [];
  const now = Date.now() / 1000;

  const byReason = items.reduce<Record<string, number>>((acc, i) => {
    const k = i.type ?? "unknown";
    acc[k] = (acc[k] || 0) + 1;
    return acc;
  }, {});

  async function act(path: string, body: object, label: string) {
    try {
      const r = await api<Record<string, number>>(path, { method: "POST", body: JSON.stringify(body) });
      setMsg(`${label}: ${Object.values(r)[0]} message(s)`);
      setSel(new Set());
      reload();
    } catch (e) { setMsg((e as Error).message); }
  }

  function toggle(h: string) {
    const n = new Set(sel);
    if (n.has(h)) n.delete(h); else n.add(h);
    setSel(n);
  }

  return (
    <>
      <PageHead kicker="Objective 4 · isolated failure triage" title="Dead-letter queue">
        Messages land here two ways: the SQS <b className="text-white">redrive policy</b> moves a message after it was received
        maxReceiveCount times without success, and workers send <b className="text-white">permanent errors</b> here directly so they are
        never retried. Inspect the reason, fix the cause, then redrive or discard.
      </PageHead>
      <Offline error={error} />
      <div className="mx-auto mt-8 max-w-7xl px-6">
        <div className="mb-6 grid gap-3 md:grid-cols-4">
          <div className="rounded-xl border border-dead/40 bg-dead/10 p-4">
            <div className="font-mono text-3xl font-semibold text-dead">{items.length}</div>
            <div className="text-xs uppercase tracking-wider text-mist">messages in DLQ</div>
          </div>
          {Object.entries(byReason).slice(0, 3).map(([t, n]) => (
            <div key={t} className="rounded-xl border border-line bg-panel/60 p-4">
              <div className="font-mono text-3xl font-semibold">{n}</div>
              <div className="text-xs uppercase tracking-wider text-mist">{t}</div>
            </div>
          ))}
        </div>

        <Card title="Messages" right={
          <div className="flex gap-2">
            <Button kind="ghost" disabled={!sel.size} onClick={() => act("/api/dlq/redrive", { handles: [...sel] }, "Redriven")}>Redrive selected</Button>
            <Button kind="danger" disabled={!sel.size} onClick={() => act("/api/dlq/discard", { handles: [...sel] }, "Discarded")}>Discard selected</Button>
            <Button kind="warn" disabled={!items.length} onClick={() => act("/api/dlq/redrive", { all: true }, "Redriven")}>Redrive all</Button>
          </div>
        }>
          {msg && <p className="mb-3 text-sm text-tide">{msg}</p>}
          {!items.length && (
            <div className="py-10 text-center text-mist">
              The DLQ is empty. Submit a <Code>poison</Code> or <Code>invalid</Code> job from the Console, or run the
              &ldquo;Bad day upstream&rdquo; load test.
            </div>
          )}
          <ul className="divide-y divide-line/60">
            {items.map((i) => (
              <li key={i.handle} className="py-3">
                <div className="flex items-start gap-3">
                  <input type="checkbox" checked={sel.has(i.handle)} onChange={() => toggle(i.handle)} className="mt-1 accent-sky-400" aria-label="select" />
                  <button className="min-w-0 flex-1 text-left" onClick={() => setOpen(open === i.handle ? null : i.handle)}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm text-water">{shortId(i.job_id)}</span>
                      <span className="font-mono text-sm">{i.type}</span>
                      <span className={cx("rounded-full px-2 py-0.5 font-mono text-[10px] ring-1",
                        i.route.startsWith("sent") ? "bg-dead/10 text-dead ring-dead/30" : "bg-warn/10 text-warn ring-warn/30")}>{i.route}</span>
                      <span className="font-mono text-xs text-mist">received {i.receive_count}× · attempts {i.attempts ?? "–"} · {ago(i.dlq_ts, now)}</span>
                    </div>
                    <p className="mt-1 text-sm text-[#fecdd3]">{i.reason}</p>
                  </button>
                </div>
                {open === i.handle && (
                  <div className="slide-in mt-3 grid gap-4 pl-7 md:grid-cols-2">
                    <div>
                      <h4 className="mb-2 font-mono text-xs uppercase tracking-wider text-mist">Attempts</h4>
                      <ol className="space-y-1 text-xs">
                        {i.history.map((h, k) => (
                          <li key={k}><span className="font-mono text-mist">{fmtTime(h.at)}</span> {h.event}
                            {h.attempt && ` #${h.attempt}`}{h.error && <span className="text-warn"> · {h.error}</span>}</li>
                        ))}
                      </ol>
                    </div>
                    <div>
                      <h4 className="mb-2 font-mono text-xs uppercase tracking-wider text-mist">Payload</h4>
                      <Pre>{JSON.stringify(i.payload, null, 2)}</Pre>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </Card>
        <div className="mt-6 grid gap-4 md:grid-cols-3 text-sm text-mist">
          <Card title="Triage checklist">
            <ol className="list-decimal space-y-1 pl-4">
              <li>Group by job type and reason.</li>
              <li>Transient (redrive policy)? Check the upstream, then redrive.</li>
              <li>Permanent (bad payload)? Fix the producer; discard or correct.</li>
              <li>Redriven jobs keep their history and attempt count.</li>
            </ol>
          </Card>
          <Card title="Why a separate queue">
            One poison message retried forever would keep consuming workers and hide real failures in noise. Moving it aside keeps the main queue
            flowing and gives a clean list to investigate. The DLQ keeps messages for 14 days.
          </Card>
          <Card title="Alarm (AWS)">
            A CloudWatch alarm on the DLQ&apos;s <Code>ApproximateNumberOfMessagesVisible &gt; 0</Code> tells the team the moment anything is dead-lettered.
          </Card>
        </div>
      </div>
    </>
  );
}
