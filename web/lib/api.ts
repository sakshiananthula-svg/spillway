"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type Status = "QUEUED" | "RUNNING" | "RETRYING" | "SUCCEEDED" | "DEAD_LETTERED" | "DISCARDED";

export type HistoryEntry = {
  at: number;
  event: string;
  attempt?: number;
  worker?: string;
  error?: string;
  kind?: string;
  ms?: number;
  retry_in_s?: number;
  receive_count?: number;
};

export type Job = {
  job_id: string;
  type: string;
  status: Status;
  payload: Record<string, unknown>;
  created_at: number;
  started_at?: number;
  finished_at?: number;
  attempts: number;
  duration_ms?: number;
  total_ms?: number;
  queue_wait_ms?: number;
  last_error?: string | null;
  failure_kind?: string;
  dead_letter_reason?: string;
  result?: unknown;
  worker_id?: string;
  idempotency_key?: string | null;
  batch_id?: string | null;
  duplicates_skipped?: number;
  next_retry_at?: number;
  history?: HistoryEntry[];
};

export type Depth = { visible: number; in_flight: number; delayed: number; dlq: number };

export type Settings = {
  mode: string;
  region: string;
  table_name: string;
  queue: string;
  dlq: string;
  visibility_timeout_s: number;
  max_receive_count: number;
  backoff_base_s: number;
  backoff_max_s: number;
  workers_min: number;
  workers_max: number;
  backlog_per_worker: number;
  failure_injection: number;
  batch_size: number;
  heartbeat: number;
  long_poll_s: number;
};

export type Stats = {
  now: number;
  queue: Depth;
  jobs: Record<Status, number>;
  pool: {
    workers: number;
    busy: number;
    target: number;
    outcomes: Record<string, number>;
    per_min: number;
    scale_events: { at: number; from: number; to: number; backlog: number }[];
  } | null;
  latency_ms: Record<string, number | null>;
  settings: Settings;
};

export type Sample = Depth & { t: number; workers: number; busy: number; done: number };
export type EventItem = { seq: number; at: number; kind: string; job_id: string | null; text: string };

export type DlqItem = {
  handle: string;
  message_id: string;
  job_id: string | null;
  type: string | null;
  route: string;
  reason: string;
  last_error: string | null;
  attempts: number | null;
  receive_count: number;
  sent_ts: number;
  dlq_ts: number;
  payload: Record<string, unknown> | null;
  history: HistoryEntry[];
};

export type LoadTest = {
  id: string;
  label: string;
  count: number;
  rate: number;
  mix: Record<string, number>;
  status: "submitting" | "draining" | "done";
  submitted: number;
  started_at: number;
  submit_s?: number;
  samples?: { t: number; backlog: number; in_flight: number; dlq: number; workers: number; submitted: number }[];
  summary: null | {
    submitted: number;
    succeeded: number;
    dead_lettered: number;
    retried: number;
    unfinished: number;
    duplicates_skipped: number;
    drain_s: number;
    throughput_per_s: number;
    e2e_p50_ms: number | null;
    e2e_p95_ms: number | null;
    e2e_p99_ms: number | null;
    queue_wait_p95_ms: number | null;
    peak_backlog: number;
    peak_workers: number;
  };
};

function adminHeaders(): Record<string, string> {
  if (typeof window === "undefined") return {};
  const t = window.localStorage.getItem("spillway-admin-token");
  return t ? { "X-Admin-Token": t } : {};
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...adminHeaders(), ...(init.headers as Record<string, string>) },
    cache: "no-store",
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new Error(data?.error || `HTTP ${res.status}`);
  return data as T;
}

/** Poll an endpoint every `ms`. Pauses while the tab is hidden. */
export function usePoll<T>(path: string | null, ms = 1000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (alive.current) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      if (alive.current) setError((e as Error).message);
    }
  }, [path]);

  useEffect(() => {
    alive.current = true;
    const tick = async () => {
      if (document.visibilityState === "visible") await load();
      if (alive.current) timer.current = setTimeout(tick, ms);
    };
    tick();
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load, ms]);

  return { data, error, reload: load };
}

export const fmtMs = (ms?: number | null) =>
  ms == null ? "–" : ms < 1000 ? `${Math.round(ms)} ms` : ms < 60000 ? `${(ms / 1000).toFixed(1)} s` : `${(ms / 60000).toFixed(1)} min`;

export const fmtTime = (ts?: number) =>
  ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "–";

export const ago = (ts: number, now = Date.now() / 1000) => {
  const s = Math.max(0, Math.round(now - ts));
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`;
};

export const shortId = (id?: string | null) => (id ? id.slice(0, 8) : "–");
