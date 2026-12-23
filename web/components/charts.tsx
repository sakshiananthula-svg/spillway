"use client";

import { useMemo } from "react";

export type Series = { key: string; label: string; color: string; values: number[] };

/** Small responsive SVG line chart. x = sample index, labels from `xs`. */
export function LineChart({ series, xs, height = 220, unit = "" }: { series: Series[]; xs: string[]; height?: number; unit?: string }) {
  const W = 800, H = height, P = { l: 40, r: 12, t: 12, b: 26 };
  const n = Math.max(1, xs.length);
  const max = useMemo(() => {
    const m = Math.max(1, ...series.flatMap((s) => s.values));
    const mag = 10 ** Math.floor(Math.log10(m));
    return Math.ceil(m / mag) * mag;
  }, [series]);
  const x = (i: number) => P.l + (n === 1 ? 0 : (i / (n - 1)) * (W - P.l - P.r));
  const y = (v: number) => P.t + (1 - v / max) * (H - P.t - P.b);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(max * f));
  const xEvery = Math.max(1, Math.ceil(n / 6));

  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="time series chart">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} stroke="#1d2b44" />
            <text x={P.l - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#8fa3bf" fontFamily="monospace">{t}{unit}</text>
          </g>
        ))}
        {xs.map((l, i) => i % xEvery === 0 && (
          <text key={i} x={x(i)} y={H - 6} textAnchor="middle" fontSize="11" fill="#8fa3bf" fontFamily="monospace">{l}</text>
        ))}
        {series.map((s) => {
          if (!s.values.length) return null;
          const d = s.values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
          const area = `${d} L${x(s.values.length - 1)},${y(0)} L${x(0)},${y(0)} Z`;
          return (
            <g key={s.key}>
              <path d={area} fill={s.color} opacity="0.08" />
              <path d={d} fill="none" stroke={s.color} strokeWidth="2.2" strokeLinejoin="round" />
            </g>
          );
        })}
      </svg>
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-mist">
        {series.map((s) => (
          <span key={s.key} className="flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm" style={{ background: s.color }} />{s.label}
            <b className="font-mono text-white">{s.values.at(-1) ?? 0}</b>
          </span>
        ))}
      </div>
    </div>
  );
}

/** The reservoir: queue backlog as water, in-flight as the turbines, DLQ as the spillway basin. */
export function Reservoir({ visible, delayed, inFlight, dlq, workers, busy, capacity = 100 }: {
  visible: number; delayed: number; inFlight: number; dlq: number; workers: number | null; busy: number; capacity?: number;
}) {
  const backlog = visible + delayed;
  const level = Math.min(1, backlog / capacity);
  const dlqLevel = Math.min(1, dlq / 20);
  const h = 150;
  const waterTop = 20 + (1 - Math.max(0.04, level)) * h;
  return (
    <svg viewBox="0 0 640 220" className="w-full" role="img" aria-label={`Queue backlog ${backlog}, in flight ${inFlight}, dead letters ${dlq}`}>
      <defs>
        <linearGradient id="water" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="#38bdf8" stopOpacity=".85" />
          <stop offset="1" stopColor="#0369a1" stopOpacity=".9" />
        </linearGradient>
        <clipPath id="tank"><rect x="20" y="20" width="250" height={h} rx="10" /></clipPath>
      </defs>
      {/* main queue tank */}
      <rect x="20" y="20" width="250" height={h} rx="10" fill="#0a1220" stroke="#1d2b44" strokeWidth="2" />
      <g clipPath="url(#tank)">
        <rect x="20" y={waterTop} width="250" height={h} fill="url(#water)" style={{ transition: "y .8s ease" }} />
        <g className="wave" style={{ transformBox: "fill-box" }}>
          <path d={`M20 ${waterTop} q 15 -6 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 t 30 0 v 8 h -510 z`}
            fill="#7dd3fc" opacity=".55" style={{ transition: "d .8s ease" }} />
        </g>
      </g>
      <text x="145" y="195" textAnchor="middle" fill="#8fa3bf" fontSize="12" fontFamily="monospace">SQS QUEUE · BACKLOG</text>
      <text x="145" y="102" textAnchor="middle" fill="#fff" fontSize="40" fontWeight="700" fontFamily="monospace">{backlog}</text>
      {delayed > 0 && <text x="145" y="128" textAnchor="middle" fill="#e0f2fe" fontSize="12" fontFamily="monospace">{delayed} waiting on backoff</text>}

      {/* pipe to workers */}
      <path d="M270 140 H330" stroke="#38bdf8" strokeWidth="8" strokeLinecap="round" opacity={inFlight ? 0.9 : 0.25} />
      <rect x="330" y="70" width="150" height="100" rx="12" fill="#0f1a2c" stroke="#22d3ee" strokeOpacity=".6" strokeWidth="2" />
      <text x="405" y="108" textAnchor="middle" fill="#22d3ee" fontSize="34" fontWeight="700" fontFamily="monospace">{inFlight}</text>
      <text x="405" y="130" textAnchor="middle" fill="#8fa3bf" fontSize="11" fontFamily="monospace">IN FLIGHT</text>
      <text x="405" y="152" textAnchor="middle" fill="#cbd5e1" fontSize="11" fontFamily="monospace">
        {workers == null ? "Lambda workers" : `${busy}/${workers} workers busy`}
      </text>
      <text x="405" y="195" textAnchor="middle" fill="#8fa3bf" fontSize="12" fontFamily="monospace">WORKERS</text>

      {/* spillway to DLQ */}
      <path d="M270 40 C 330 40, 330 40, 520 40 L 560 80" stroke="#fb7185" strokeWidth="3" fill="none" strokeDasharray="6 6" opacity={dlq ? 0.9 : 0.3} />
      <text x="395" y="32" textAnchor="middle" fill="#fb7185" fontSize="11" fontFamily="monospace" opacity=".8">maxReceiveCount exceeded / permanent error</text>
      <rect x="520" y="80" width="100" height="90" rx="10" fill="#0a1220" stroke="#fb7185" strokeOpacity=".6" strokeWidth="2" />
      <rect x="522" y={82 + (1 - dlqLevel) * 86} width="96" height={dlqLevel * 86} rx="8" fill="#fb7185" opacity=".35" />
      <text x="570" y="130" textAnchor="middle" fill="#fb7185" fontSize="30" fontWeight="700" fontFamily="monospace">{dlq}</text>
      <text x="570" y="195" textAnchor="middle" fill="#8fa3bf" fontSize="12" fontFamily="monospace">DLQ</text>
    </svg>
  );
}
