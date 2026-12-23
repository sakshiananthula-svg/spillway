"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { NAV, PROJECT } from "@/lib/project";
import { usePoll, type Stats } from "@/lib/api";
import { cx } from "./ui";

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="h-8 w-8" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#0f1a2c" stroke="#38bdf8" strokeOpacity=".5" />
      <path d="M6 11h20M6 16h14M6 21h8" stroke="#38bdf8" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M22 18c0 3 4 3 4 6" stroke="#fb7185" strokeWidth="2.4" strokeLinecap="round" fill="none" />
    </svg>
  );
}

function LiveBadge() {
  const { data, error } = usePoll<Stats>("/api/stats", 2000);
  if (error) return <span className="font-mono text-[11px] text-dead">● API offline</span>;
  if (!data) return <span className="font-mono text-[11px] text-mist">● connecting</span>;
  const q = data.queue;
  return (
    <Link href="/console" className="hidden items-center gap-3 rounded-full border border-line bg-deep px-3 py-1 font-mono text-[11px] text-mist hover:border-water/50 lg:flex">
      <span className="flex items-center gap-1.5 text-ok"><span className="pulse-dot h-1.5 w-1.5 rounded-full bg-ok" />{data.settings.mode}</span>
      <span>queue <b className="text-water">{q.visible + q.delayed}</b></span>
      <span>in-flight <b className="text-tide">{q.in_flight}</b></span>
      <span>dlq <b className={q.dlq ? "text-dead" : "text-mist"}>{q.dlq}</b></span>
      <span>workers <b className="text-white">{data.pool?.workers ?? "λ"}</b></span>
    </Link>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  return (
    <>
      <header className="sticky top-0 z-40 border-b border-line bg-ink/85 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-6 px-6">
          <Link href="/" className="flex items-center gap-2.5">
            <Logo />
            <span className="font-semibold tracking-tight">{PROJECT.name}</span>
            <span className="rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-mist">PROJECT {PROJECT.number}</span>
          </Link>
          <nav className="flex flex-1 items-center gap-1 overflow-x-auto">
            {NAV.map((n) => {
              const on = n.href === "/" ? path === "/" : path?.startsWith(n.href);
              return (
                <Link key={n.href} href={n.href}
                  className={cx("whitespace-nowrap rounded-lg px-3 py-1.5 text-sm transition", on ? "bg-water/10 text-water" : "text-mist hover:text-white")}>
                  {n.label}
                </Link>
              );
            })}
          </nav>
          <LiveBadge />
        </div>
      </header>
      <main>{children}</main>
      <footer className="mt-24 border-t border-line">
        <div className="mx-auto flex max-w-7xl flex-col gap-2 px-6 py-8 text-sm text-mist md:flex-row md:justify-between">
          <p><b className="text-white">{PROJECT.name}</b> · Project {PROJECT.number}: {PROJECT.title}</p>
          <p>{PROJECT.college}</p>
        </div>
      </footer>
    </>
  );
}
