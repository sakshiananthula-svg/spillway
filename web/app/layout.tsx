import type { Metadata } from "next";
import "./globals.css";
import Shell from "@/components/shell";

export const metadata: Metadata = {
  title: "Spillway · Elastic async jobs & DLQ orchestrator",
  description: "Project 12: asynchronous job execution with SQS buffering, idempotent workers, retries and a dead-letter queue.",
  icons: { icon: "/favicon.svg" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
