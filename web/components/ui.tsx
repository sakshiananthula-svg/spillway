import type { ReactNode } from "react";
import type { Status } from "@/lib/api";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

export function Card({ children, className, title, right }: { children: ReactNode; className?: string; title?: ReactNode; right?: ReactNode }) {
  return (
    <section className={cx("rounded-2xl border border-line bg-panel/70 backdrop-blur", className)}>
      {(title || right) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
          <h3 className="font-mono text-[11px] uppercase tracking-[0.18em] text-mist">{title}</h3>
          {right}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function PageHead({ kicker, title, children }: { kicker: string; title: ReactNode; children?: ReactNode }) {
  return (
    <div className="relative overflow-hidden border-b border-line bg-grid">
      <div className="pointer-events-none absolute -right-40 -top-40 h-96 w-96 rounded-full bg-water/10 blur-3xl" />
      <div className="mx-auto max-w-7xl px-6 py-12">
        <p className="font-mono text-xs uppercase tracking-[0.2em] text-water">{kicker}</p>
        <h1 className="mt-3 text-4xl font-semibold tracking-tight md:text-5xl">{title}</h1>
        {children && <div className="mt-4 max-w-3xl text-lg leading-relaxed text-mist">{children}</div>}
      </div>
    </div>
  );
}

export function Stat({ label, value, tone = "default", hint }: { label: string; value: ReactNode; tone?: "default" | "water" | "ok" | "warn" | "dead"; hint?: ReactNode }) {
  const color = { default: "text-white", water: "text-water", ok: "text-ok", warn: "text-warn", dead: "text-dead" }[tone];
  return (
    <div className="rounded-xl border border-line bg-deep/70 px-4 py-3">
      <div className={cx("font-mono text-2xl font-semibold tabular-nums", color)}>{value}</div>
      <div className="mt-1 text-xs uppercase tracking-wider text-mist">{label}</div>
      {hint && <div className="mt-1 text-xs text-mist/80">{hint}</div>}
    </div>
  );
}

const STATUS_STYLE: Record<Status, string> = {
  QUEUED: "bg-water/10 text-water ring-water/30",
  RUNNING: "bg-tide/15 text-tide ring-tide/40",
  RETRYING: "bg-warn/10 text-warn ring-warn/30",
  SUCCEEDED: "bg-ok/10 text-ok ring-ok/30",
  DEAD_LETTERED: "bg-dead/10 text-dead ring-dead/30",
  DISCARDED: "bg-white/5 text-mist ring-white/10",
};

export function StatusPill({ status }: { status: Status }) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 font-mono text-[11px] ring-1", STATUS_STYLE[status])}>
      {status === "RUNNING" && <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-current" />}
      {status.replace("_", " ")}
    </span>
  );
}

export function Button({
  children, onClick, kind = "primary", disabled, type = "button", className,
}: { children: ReactNode; onClick?: () => void; kind?: "primary" | "ghost" | "danger" | "warn"; disabled?: boolean; type?: "button" | "submit"; className?: string }) {
  const k = {
    primary: "bg-water text-ink hover:bg-tide",
    ghost: "border border-line bg-white/5 text-white hover:bg-white/10",
    danger: "border border-dead/40 bg-dead/10 text-dead hover:bg-dead/20",
    warn: "border border-warn/40 bg-warn/10 text-warn hover:bg-warn/20",
  }[kind];
  return (
    <button type={type} disabled={disabled} onClick={onClick}
      className={cx("inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40", k, className)}>
      {children}
    </button>
  );
}

export function Code({ children }: { children: ReactNode }) {
  return <code className="rounded bg-white/5 px-1.5 py-0.5 font-mono text-[0.85em] text-tide">{children}</code>;
}

export function Pre({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <pre className={cx("overflow-x-auto rounded-xl border border-line bg-ink p-4 font-mono text-xs leading-relaxed text-[#cfe3ff]", className)}>
      {children}
    </pre>
  );
}

export function Offline({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <div className="mx-auto mt-6 max-w-7xl px-6">
      <div className="rounded-xl border border-dead/40 bg-dead/10 px-4 py-3 text-sm text-dead">
        Cannot reach the Spillway API ({error}). Start it with <Code>python3 -m spillway.api</Code>.
      </div>
    </div>
  );
}
