/** Architecture diagram (static SVG). */
export function Architecture() {
  const box = "#0f1a2c", line = "#1d2b44";
  const T = ({ x, y, children, c = "#e6edf7", s = 14, w = 600, a = "middle" as const }: { x: number; y: number; children: React.ReactNode; c?: string; s?: number; w?: number; a?: "middle" | "start" }) => (
    <text x={x} y={y} fill={c} fontSize={s} fontWeight={w} textAnchor={a}>{children}</text>
  );
  return (
    <svg viewBox="0 0 1100 470" className="w-full" role="img" aria-label="Spillway architecture">
      <defs>
        <marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#38bdf8" /></marker>
        <marker id="r" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#fb7185" /></marker>
        <marker id="g" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#8fa3bf" /></marker>
      </defs>
      {/* client */}
      <rect x="10" y="175" width="150" height="90" rx="14" fill={box} stroke={line} />
      <T x={85} y={212}>Clients</T>
      <T x={85} y={236} c="#8fa3bf" s={12} w={400}>apps · load tester</T>

      {/* API on EC2 */}
      <rect x="215" y="150" width="200" height="140" rx="14" fill={box} stroke="#38bdf8" strokeOpacity=".6" />
      <T x={315} y={182} c="#38bdf8" s={11} w={700}>EC2 · API</T>
      <T x={315} y={208}>Submission API</T>
      <T x={315} y={232} c="#8fa3bf" s={12} w={400}>POST /api/jobs → 202</T>
      <T x={315} y={252} c="#8fa3bf" s={12} w={400}>Idempotency-Key</T>
      <T x={315} y={272} c="#8fa3bf" s={12} w={400}>dashboard + DLQ triage</T>

      {/* SQS */}
      <rect x="480" y="160" width="190" height="120" rx="14" fill="#0a1a2c" stroke="#38bdf8" />
      <T x={575} y={190} c="#38bdf8" s={11} w={700}>AMAZON SQS</T>
      <T x={575} y={216}>spillway-jobs</T>
      <T x={575} y={240} c="#8fa3bf" s={12} w={400}>visibility timeout</T>
      <T x={575} y={260} c="#8fa3bf" s={12} w={400}>long polling · backoff</T>

      {/* workers */}
      <rect x="740" y="120" width="200" height="200" rx="14" fill={box} stroke="#22d3ee" strokeOpacity=".6" />
      <T x={840} y={150} c="#22d3ee" s={11} w={700}>LAMBDA (or EC2 POOL)</T>
      <T x={840} y={176}>Idempotent workers</T>
      {[0, 1, 2].map((i) => (
        <g key={i}>
          <rect x={770 + i * 50} y={195} width="40" height="40" rx="8" fill="#22d3ee22" stroke="#22d3ee66" />
          <text x={790 + i * 50} y={221} textAnchor="middle" fontSize="16" fill="#22d3ee">λ</text>
        </g>
      ))}
      <T x={840} y={262} c="#8fa3bf" s={12} w={400}>claim → run → record</T>
      <T x={840} y={282} c="#8fa3bf" s={12} w={400}>partial batch failures</T>
      <T x={840} y={302} c="#8fa3bf" s={12} w={400}>scales with backlog</T>

      {/* DynamoDB */}
      <rect x="740" y="370" width="200" height="85" rx="14" fill={box} stroke="#34d399" strokeOpacity=".6" />
      <T x={840} y={398} c="#34d399" s={11} w={700}>AMAZON DYNAMODB</T>
      <T x={840} y={422}>spillway-jobs table</T>
      <T x={840} y={442} c="#8fa3bf" s={12} w={400}>status GSI · TTL · conditions</T>

      {/* DLQ */}
      <rect x="480" y="20" width="190" height="90" rx="14" fill="#2a0f18" stroke="#fb7185" />
      <T x={575} y={48} c="#fb7185" s={11} w={700}>DEAD-LETTER QUEUE</T>
      <T x={575} y={72}>spillway-jobs-dlq</T>
      <T x={575} y={94} c="#fda4af" s={12} w={400}>14-day retention</T>

      {/* IAM */}
      <rect x="990" y="150" width="100" height="140" rx="14" fill="none" stroke="#fbbf24" strokeDasharray="5 5" />
      <T x={1040} y={180} c="#fbbf24" s={11} w={700}>IAM</T>
      <T x={1040} y={208} c="#fde68a" s={12} w={400}>api-role</T>
      <T x={1040} y={230} c="#fde68a" s={12} w={400}>worker-role</T>
      <T x={1040} y={252} c="#8fa3bf" s={11} w={400}>least</T>
      <T x={1040} y={268} c="#8fa3bf" s={11} w={400}>privilege</T>

      {/* arrows */}
      <path d="M160 220 H210" stroke="#38bdf8" strokeWidth="2.5" markerEnd="url(#a)" />
      <path d="M415 220 H475" stroke="#38bdf8" strokeWidth="2.5" markerEnd="url(#a)" />
      <text x={445} y={210} fill="#8fa3bf" fontSize="11" textAnchor="middle">SendMessage</text>
      <path d="M670 220 H735" stroke="#38bdf8" strokeWidth="2.5" markerEnd="url(#a)" />
      <text x={703} y={210} fill="#8fa3bf" fontSize="11" textAnchor="middle">poll</text>
      <path d="M800 320 V365" stroke="#8fa3bf" strokeWidth="2" markerEnd="url(#g)" />
      <path d="M315 290 V412 H735" stroke="#8fa3bf" strokeWidth="2" fill="none" markerEnd="url(#g)" />
      <text x={520} y={404} fill="#8fa3bf" fontSize="11" textAnchor="middle">job record (PutItem, conditional)</text>
      <path d="M575 160 V115" stroke="#fb7185" strokeWidth="2.5" markerEnd="url(#r)" />
      <text x={588} y={142} fill="#fb7185" fontSize="11">redrive policy</text>
      <path d="M840 120 V65 H675" stroke="#fb7185" strokeWidth="2" strokeDasharray="5 4" fill="none" markerEnd="url(#r)" />
      <text x={760} y={58} fill="#fb7185" fontSize="11" textAnchor="middle">permanent error</text>
      <path d="M480 65 H340 V145" stroke="#8fa3bf" strokeWidth="2" strokeDasharray="5 4" fill="none" markerEnd="url(#g)" />
      <text x={400} y={58} fill="#8fa3bf" fontSize="11" textAnchor="middle">inspect · redrive</text>
    </svg>
  );
}

/** Job lifecycle state machine. */
export function Lifecycle() {
  const node = (x: number, y: number, label: string, color: string, sub: string) => (
    <g>
      <rect x={x - 75} y={y - 27} width="150" height="54" rx="27" fill={color + "18"} stroke={color} strokeOpacity=".7" />
      <text x={x} y={y - 2} textAnchor="middle" fontSize="13" fontWeight="700" fill={color} fontFamily="monospace">{label}</text>
      <text x={x} y={y + 15} textAnchor="middle" fontSize="10" fill="#8fa3bf">{sub}</text>
    </g>
  );
  const arrow = (d: string, c: string, label: string, lx: number, ly: number, anchor: "middle" | "start" = "middle") => (
    <g>
      <path d={d} stroke={c} strokeWidth="1.8" fill="none" markerEnd={`url(#lc-${c.slice(1)})`} />
      <text x={lx} y={ly} fontSize="11.5" fill={c} textAnchor={anchor}>{label}</text>
    </g>
  );
  const colors = ["#8fa3bf", "#34d399", "#fbbf24", "#fb7185", "#38bdf8"];
  return (
    <svg viewBox="0 0 1000 320" className="w-full" role="img" aria-label="Job lifecycle">
      <defs>
        {colors.map((c) => (
          <marker key={c} id={`lc-${c.slice(1)}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0 0L10 5L0 10z" fill={c} />
          </marker>
        ))}
      </defs>
      {arrow("M185 150 H280", "#38bdf8", "conditional claim", 232, 140)}
      {arrow("M425 130 L565 75", "#34d399", "ok → delete message", 505, 120, "start")}
      {arrow("M425 170 L565 225", "#fbbf24", "transient error", 420, 232, "start")}
      {arrow("M590 262 Q 450 300 365 180", "#fbbf24", "visible again after backoff", 450, 286)}
      {arrow("M715 225 L825 170", "#fb7185", "receives ≥ maxReceiveCount", 780, 222, "start")}
      {arrow("M435 150 H820", "#fb7185", "permanent error (no retry)", 627, 142)}
      {arrow("M900 123 V70", "#8fa3bf", "discard", 912, 100, "start")}
      {arrow("M900 177 V306 H110 V180", "#38bdf8", "redrive from DLQ → QUEUED (history kept)", 720, 298)}
      {node(110, 150, "QUEUED", "#38bdf8", "202 returned")}
      {node(360, 150, "RUNNING", "#22d3ee", "lease held")}
      {node(640, 60, "SUCCEEDED", "#34d399", "one result recorded")}
      {node(640, 240, "RETRYING", "#fbbf24", "backoff delay")}
      {node(900, 150, "DEAD_LETTERED", "#fb7185", "isolated in DLQ")}
      {node(900, 42, "DISCARDED", "#8fa3bf", "triaged")}
    </svg>
  );
}
