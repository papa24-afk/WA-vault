import { useState } from "react";
import { motion } from "framer-motion";
import { ArrowUpRight, ArrowRight, ArrowRightLeft, FolderOpen, Plus, ShieldCheck, AlertTriangle, FileCheck2 } from "lucide-react";
import { Button, Callout } from "../../components/ui";
import { LogConsole } from "./Progress";
import { api, isTauri, type RunState } from "../../lib/engine";
import { fmtBytes, fmtDuration, n } from "../../lib/format";

const ease = [0.16, 1, 0.3, 1] as const;

export default function Success({ run, onNew, onContinue }: { run: RunState; onNew: () => void; onContinue?: () => void }) {
  const r = run.result!;
  const s = r.stats;
  const [err, setErr] = useState("");
  const call = (fn: () => Promise<void>) => async () => {
    setErr("");
    if (!isTauri) return;
    try { await fn(); } catch (e) { setErr(String(e)); }
  };

  const stats = [
    { label: "Chats", value: n(s.chats), sub: s.vcfContacts != null ? `${n(s.vcfMatched ?? 0)} named from your contacts` : undefined },
    { label: "Messages", value: n(s.messages) },
    { label: "Media files", value: n(s.mediaFiles || s.mediaFound), sub: s.mediaBytes ? fmtBytes(s.mediaBytes) : "Not included" },
    { label: "Time", value: fmtDuration(s.seconds), sub: "Fully offline archive" },
  ];

  return (
    <div className="mx-auto max-w-[760px] pt-4 text-center">
      <motion.div initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ type: "spring", stiffness: 260, damping: 18 }}
        className="relative mx-auto grid size-[88px] place-items-center">
        <div className="absolute inset-0 rounded-full bg-accent/30 blur-2xl" />
        <div className="relative grid size-[88px] place-items-center rounded-full bg-gradient-to-b from-[#5ee39a] to-[#15994f] shadow-[inset_0_1px_0_rgb(255_255_255/0.4),0_20px_50px_-10px_rgb(47_210_122/0.6)]">
          <ShieldCheck className="size-11 text-[#04130a]" strokeWidth={1.9} />
        </div>
      </motion.div>

      <motion.h1 initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.12, duration: 0.6, ease }}
        className="mt-7 text-[34px] font-semibold tracking-[-0.03em]">Your chats are safe.</motion.h1>
      <motion.p initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.18, duration: 0.6, ease }}
        className="mx-auto mt-2 max-w-[460px] text-[14px] leading-relaxed text-fg-2">
        Open it in any browser, even offline. You can copy the folder anywhere.
      </motion.p>

      {onContinue && (
        <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.22, duration: 0.6, ease }}
          className="mx-auto mt-7 flex max-w-[520px] items-center gap-4 rounded-2xl bg-[#a578f7]/[0.08] px-5 py-4 text-left shadow-[inset_0_0_0_1px_rgb(165_120_247/0.3)]">
          <ArrowRightLeft className="size-5 shrink-0 text-[#c4a5fb]" />
          <div className="min-w-0 flex-1">
            <div className="text-[14px] font-semibold">This phone is backed up</div>
            <div className="text-[12.5px] text-fg-3">Go back to Move chats for the next step.</div>
          </div>
          <Button variant="primary" trailing={ArrowRight} onClick={onContinue}>Continue</Button>
        </motion.div>
      )}

      {/* Hero action */}
      <motion.div initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.26, duration: 0.7, ease }}
        className="relative mx-auto mt-9 w-fit">
        <div className="pointer-events-none absolute -inset-[3px] overflow-hidden rounded-[22px]">
          <div className="animate-spin-slow absolute left-1/2 top-1/2 aspect-square w-[160%] -translate-x-1/2 -translate-y-1/2"
            style={{ background: "conic-gradient(from 0deg, transparent 0 55%, rgb(94 227 154 / 0.95) 75%, transparent 90%)" }} />
        </div>
        <div className="pointer-events-none absolute -inset-6 rounded-[32px] bg-accent/25 blur-3xl" />
        <motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.985 }} transition={{ type: "spring", stiffness: 400, damping: 25 }}
          onClick={call(() => api.openArchive(r.index))}
          className="relative flex h-[68px] items-center gap-4 rounded-[20px] bg-gradient-to-b from-[#4fe092] to-[#1fae62] pl-7 pr-5 text-[18px] font-semibold tracking-[-0.01em] text-[#03110a] shadow-[inset_0_1px_0_rgb(255_255_255/0.45),inset_0_-2px_0_rgb(0_0_0/0.12)] cursor-pointer">
          Open Offline Archive
          <span className="grid size-10 place-items-center rounded-[13px] bg-black/15"><ArrowUpRight className="size-5" strokeWidth={2.4} /></span>
        </motion.button>
      </motion.div>

      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.4 }} className="mt-5 flex justify-center gap-2">
        <Button variant="ghost" icon={FolderOpen} onClick={call(() => api.reveal(r.index))}>Show in Explorer</Button>
        <Button variant="ghost" icon={Plus} onClick={onNew}>New backup</Button>
      </motion.div>
      {err && <p className="mt-2 text-[12.5px] text-[#ff8c89]">{err}</p>}

      <div className="mt-10 grid grid-cols-4 gap-px overflow-hidden rounded-2xl bg-line shadow-[0_0_0_1px_var(--color-line)]">
        {stats.map((x, i) => (
          <motion.div key={x.label} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.45 + i * 0.06, duration: 0.5, ease }}
            className="bg-surface px-5 py-4 text-left">
            <div className="text-[11.5px] text-fg-3">{x.label}</div>
            <div className="mt-1 text-[22px] font-semibold tracking-[-0.02em] tabular-nums">{x.value}</div>
            {x.sub && <div className="text-[11.5px] text-fg-4">{x.sub}</div>}
          </motion.div>
        ))}
      </div>

      <div className="mt-4 flex items-center gap-3 rounded-xl bg-white/[0.025] px-4 py-3 text-left shadow-[inset_0_0_0_1px_var(--color-line)]"
        title="Includes manifest.json with SHA-256 hashes of the source files">
        <FileCheck2 className="size-4 shrink-0 text-fg-3" />
        <div className="selectable min-w-0 flex-1 truncate font-mono text-[11.5px] text-fg-2">{r.jobDir}</div>
      </div>

      <div className="mt-4 space-y-2 text-left">
        {run.warnings.map((w) => <Callout key={w} tone="warn" icon={AlertTriangle}>{w}</Callout>)}
        <LogConsole logs={run.logs} />
      </div>
    </div>
  );
}
