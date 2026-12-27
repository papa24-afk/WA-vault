import { useEffect, useRef, useState } from "react";
import { AnimatePresence, animate, motion, useMotionValue, useTransform } from "framer-motion";
import {
  Database, KeyRound, Images, LayoutPanelLeft, Check, Square, Terminal, ChevronDown, AlertTriangle, XCircle,
  RotateCcw, ChevronLeft, Copy, Minus, Smartphone,
} from "lucide-react";
import { Button, Callout } from "../../components/ui";
import { STAGE_ORDER, type RunState, type StageId } from "../../lib/engine";
import { cx, fmtDuration } from "../../lib/format";

const ICON: Record<StageId, typeof Database> = { backup: Smartphone, extract_db: Database, decrypt: KeyRound, pull_media: Images, snapshot: Copy, export: LayoutPanelLeft };

/* ------------------------------------------------------------------ ring: one arc segment per stage */
function StageRing({ run }: { run: RunState }) {
  const order = STAGE_ORDER[run.platform].filter((s) => run.stages[s.id].status !== "skipped");
  const size = 260, stroke = 10, r = (size - stroke) / 2 - 6, c = 2 * Math.PI * r, gap = order.length > 1 ? 10 : 0;
  // Arc length per stage is proportional to its weight, so the ring matches the % in the middle.
  const total = order.reduce((a, s) => a + s.weight, 0) || 1;
  const starts = order.map((_, i) => order.slice(0, i).reduce((a, s) => a + (s.weight / total) * c, 0));
  const mv = useMotionValue(0);
  const shown = useTransform(mv, (v) => Math.floor(v));
  const [label, setLabel] = useState(0);
  useEffect(() => { const a = animate(mv, run.overall, { duration: 0.6, ease: "easeOut" }); return a.stop; }, [run.overall]);
  useEffect(() => shown.on("change", setLabel), [shown]);
  const active = order.find((s) => run.stages[s.id].status === "active");
  const failed = !!run.error;

  return (
    <div className="relative grid place-items-center" style={{ width: size, height: size }}>
      <div className={cx("absolute inset-8 rounded-full blur-3xl transition-colors duration-700", failed ? "bg-danger/15" : "bg-accent/[0.13]")} />
      <svg width={size} height={size} className="relative -rotate-90">
        <defs>
          <linearGradient id="seg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#6ef0a8" /><stop offset="1" stopColor="#1fae62" /></linearGradient>
        </defs>
        {order.map((s, i) => {
          const st = run.stages[s.id];
          const frac = st.status === "done" ? 1 : st.status === "active" ? st.pct / 100 : 0;
          const len = Math.max(0, (s.weight / total) * c - gap);
          const offset = -starts[i];
          return (
            <g key={s.id}>
              <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgb(255 255 255 / 0.07)" strokeWidth={stroke} strokeLinecap="round"
                strokeDasharray={`${len} ${c - len}`} strokeDashoffset={offset} />
              <motion.circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={failed && st.status === "active" ? "#f0524f" : "url(#seg)"} strokeWidth={stroke}
                strokeLinecap="round" strokeDashoffset={offset} initial={false}
                animate={{ strokeDasharray: `${len * frac} ${c - len * frac}` }} transition={{ duration: 0.5, ease: "easeOut" }} />
            </g>
          );
        })}
      </svg>
      <div className="absolute inset-0 grid place-items-center text-center">
        <div>
          {failed ? <XCircle className="mx-auto size-12 text-danger" strokeWidth={1.6} /> : (
            <div className="text-[54px] font-semibold leading-none tracking-[-0.04em] tabular-nums">
              {label}<span className="ml-0.5 text-[24px] font-medium text-fg-3">%</span>
            </div>
          )}
          <div className="relative mt-2.5 h-5 w-44 overflow-hidden">
            <AnimatePresence mode="popLayout" initial={false}>
              <motion.div key={failed ? "failed" : run.result ? "done" : active?.id ?? "start"}
                initial={{ y: 14, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -14, opacity: 0 }} transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
                className="absolute inset-0 text-[12.5px] font-medium text-fg-2">
                {failed ? "Stopped" : run.cancelled ? "Cancelled" : run.result ? "Complete" : (active && (run.labels[active.id] ?? active.label)) || "Starting…"}
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ stage row */
function StageRow({ id, label, hint, st, index }: { id: StageId; label: string; hint: string; st: RunState["stages"][StageId]; index: number }) {
  const I = ICON[id];
  const active = st.status === "active";
  return (
    <motion.div initial={{ opacity: 0, x: 8 }} animate={{ opacity: st.status === "skipped" ? 0.4 : 1, x: 0 }} transition={{ delay: index * 0.06 }}
      className={cx("relative overflow-hidden rounded-xl px-4 py-3.5 transition-colors duration-300",
        active ? "bg-white/[0.05] shadow-[inset_0_0_0_1px_var(--color-line-strong)]" : "bg-transparent")}>
      <div className="flex items-center gap-3.5">
        <span className={cx("relative grid size-9 shrink-0 place-items-center rounded-full transition-all duration-500",
          st.status === "done" && "bg-accent text-[#04130a]",
          active && "bg-accent/12 text-accent shadow-[inset_0_0_0_1px_rgb(47_210_122/0.4)]",
          (st.status === "pending" || st.status === "skipped") && "bg-white/[0.05] text-fg-4")}>
          {active && <motion.span className="absolute inset-0 rounded-full shadow-[0_0_0_1px_rgb(47_210_122/0.5)]" animate={{ scale: [1, 1.35], opacity: [0.8, 0] }} transition={{ duration: 1.6, repeat: Infinity }} />}
          {st.status === "done" ? <Check className="size-4" strokeWidth={3} /> : st.status === "skipped" ? <Minus className="size-4" /> : <I className="size-4" strokeWidth={2} />}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <span className={cx("text-[13.5px] font-medium", st.status === "pending" ? "text-fg-3" : "text-fg")}>{label}</span>
            <span className="text-[12px] tabular-nums text-fg-3">
              {st.status === "done" ? "Done" : st.status === "skipped" ? "Skipped" : active ? `${Math.floor(st.pct)}%` : ""}
            </span>
          </div>
          <div className="mt-0.5 truncate text-[12px] text-fg-3" title={st.message}>{(active || st.status === "done") && st.message ? st.message : hint}</div>
        </div>
      </div>
      {active && (
        <div className="absolute inset-x-4 bottom-0 h-[2px] overflow-hidden rounded-full bg-white/[0.05]">
          <motion.div className="h-full bg-accent" animate={{ width: `${st.pct}%` }} transition={{ duration: 0.4 }} />
          <div className="animate-shimmer absolute inset-y-0 w-1/4 bg-gradient-to-r from-transparent via-white/50 to-transparent" />
        </div>
      )}
    </motion.div>
  );
}

/* ------------------------------------------------------------------ log */
export function LogConsole({ logs, open: initial = false }: { logs: RunState["logs"]; open?: boolean }) {
  const [open, setOpen] = useState(initial);
  const [debug, setDebug] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const shown = debug ? logs : logs.filter((l) => l.level !== "debug");
  useEffect(() => { if (open && box.current) box.current.scrollTop = box.current.scrollHeight; }, [shown.length, open]);
  const color: Record<string, string> = { info: "text-fg-2", warn: "text-warn", error: "text-[#ff8c89]", debug: "text-fg-4" };
  return (
    <div className="surface overflow-hidden rounded-xl">
      <button onClick={() => setOpen(!open)} className="flex h-10 w-full items-center gap-2.5 px-3.5 text-left hover:bg-white/[0.02] cursor-pointer">
        <Terminal className="size-3.5 text-fg-3" />
        <span className="text-[12.5px] font-medium text-fg-2">Activity</span>
        <span className="text-[11px] tabular-nums text-fg-4">{shown.length}</span>
        <ChevronDown className={cx("ml-auto size-4 text-fg-3 transition-transform duration-300", open && "rotate-180")} />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0 }} animate={{ height: "auto" }} exit={{ height: 0 }} transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }} className="overflow-hidden border-t border-line">
            <div className="flex justify-end gap-1 px-2 py-1">
              <Button size="sm" variant="ghost" onClick={() => setDebug(!debug)}>{debug ? "Hide" : "Show"} debug</Button>
              <Button size="sm" variant="ghost" icon={Copy} onClick={() => navigator.clipboard?.writeText(logs.map((l) => `[${l.level}] ${l.message}`).join("\n"))}>Copy</Button>
            </div>
            <div ref={box} className="selectable h-48 overflow-auto bg-black/30 px-3.5 py-2.5 font-mono text-[11.5px] leading-[1.7]">
              {shown.length === 0 && <div className="text-fg-4">Waiting for output…</div>}
              {shown.map((l) => (
                <div key={l.id} className={cx("whitespace-pre-wrap break-all", color[l.level] ?? color.info)}>
                  <span className="mr-2.5 text-fg-4">{new Date(l.ts).toLocaleTimeString([], { hour12: false })}</span>{l.message}
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

/* ------------------------------------------------------------------ view */
export default function Progress({ run, onCancel, onRetry, onBack }: { run: RunState; onCancel: () => void; onRetry: () => void; onBack: () => void }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!run.running) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [run.running]);
  const elapsed = run.startedAt ? (now - run.startedAt) / 1000 : 0;
  const eta = run.running && run.overall > 3 && elapsed > 5 ? (elapsed / run.overall) * (100 - run.overall) : null;
  const order = STAGE_ORDER[run.platform];

  return (
    <div>
      <div className="mb-7 flex items-end justify-between">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.022em]">
            {run.error ? "Backup stopped" : run.cancelled ? "Backup cancelled" : "Extracting your chats"}
          </h1>
          <p className="mt-1.5 text-[13.5px] text-fg-2">
            {run.error ? "Nothing was sent anywhere. Fix the issue below and try again."
              : run.cancelled ? "Files copied so far are still in the output folder."
              : run.platform === "android" ? "Keep the phone unlocked and connected. You can keep using your PC."
              : run.stages.backup.status !== "skipped" ? "Keep the iPhone connected and unlocked until the backup is done. Nothing on it changes."
              : "Reading from the backup on this PC."}
          </p>
        </div>
        {run.running && <Button variant="danger" icon={Square} onClick={onCancel}>Cancel</Button>}
      </div>

      <div className="grid grid-cols-[300px_minmax(0,1fr)] gap-8">
        <div className="flex flex-col items-center">
          <StageRing run={run} />
          <div className="mt-6 grid w-full grid-cols-2 gap-2">
            <Metric label="Elapsed" value={fmtDuration(elapsed)} />
            <Metric label="Remaining" value={run.running ? (eta != null ? `~${fmtDuration(eta)}` : "Estimating…") : "—"} />
          </div>
        </div>

        <div className="space-y-3">
          {run.error && (
            <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="rounded-xl bg-danger/[0.07] p-4 shadow-[inset_0_0_0_1px_rgb(240_82_79/0.22)]">
              <div className="flex gap-3">
                <XCircle className="mt-0.5 size-[18px] shrink-0 text-danger" />
                <div className="min-w-0 flex-1">
                  <div className="text-[13.5px] font-semibold text-[#ffd0ce]">Something went wrong</div>
                  <div className="selectable mt-1 text-[12.5px] leading-relaxed text-[#ffc2c0]/85">{run.error}</div>
                  <div className="mt-3.5 flex gap-2">
                    <Button size="sm" icon={ChevronLeft} onClick={onBack}>Change settings</Button>
                    <Button size="sm" variant="primary" icon={RotateCcw} onClick={onRetry}>Try again</Button>
                  </div>
                </div>
              </div>
            </motion.div>
          )}
          {run.cancelled && !run.error && (
            <div className="flex gap-2"><Button icon={ChevronLeft} onClick={onBack}>Back to settings</Button><Button variant="primary" icon={RotateCcw} onClick={onRetry}>Start again</Button></div>
          )}

          <div className="surface rounded-2xl p-1.5">
            {order.map((s, i) => (
              <StageRow key={s.id} id={s.id} index={i} label={run.labels[s.id] ?? s.label} hint={s.hint} st={run.stages[s.id]} />
            ))}
          </div>

          <AnimatePresence>
            {run.warnings.slice(-2).map((w) => (
              <motion.div key={w} initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }}>
                <Callout tone="warn" icon={AlertTriangle}>{w}</Callout>
              </motion.div>
            ))}
          </AnimatePresence>
          <LogConsole logs={run.logs} open={!!run.error} />
          {run.jobDir && <div className="px-1 text-[11.5px] text-fg-4">Writing to <span className="selectable font-mono text-fg-3">{run.jobDir}</span></div>}
        </div>
      </div>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-white/[0.03] px-3.5 py-2.5 shadow-[inset_0_0_0_1px_var(--color-line)]">
      <div className="text-[11px] text-fg-3">{label}</div>
      <div className="mt-0.5 text-[14px] font-medium tabular-nums">{value}</div>
    </div>
  );
}


