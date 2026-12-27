import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ChevronLeft, Square, AlertTriangle, XCircle, RotateCcw, FolderOpen, Download, Lock, ShieldCheck, ArrowUpRight, Smartphone,
  ArrowRightLeft, MonitorSmartphone,
} from "lucide-react";
import { Badge, Button, Callout, Group, More, PasswordField, Row, Switch } from "../components/ui";
import KeyInput from "../components/KeyInput";
import { IphoneCard, useIphoneFinder } from "../components/IphoneFinder";
import { LogConsole } from "./backup/Progress";
import { IphoneContactsNote, StageList, Step } from "./Restore";
import { api, isTauri, useTransferRun, type Archive } from "../lib/engine";
import { cleanKey, fmtDate, fmtDuration, n } from "../lib/format";

/** Android archive -> connected iPhone: back up the iPhone, add the chats, restore it. */
export default function Transfer({ archive, outDir, onBack, backLabel = "Archives" }: { archive: Archive; outDir: string; onBack: () => void; backLabel?: string }) {
  const run = useTransferRun();
  const finder = useIphoneFinder();
  const phone = finder.phone;
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [media, setMedia] = useState(true);
  const [agree, setAgree] = useState(false);
  const [err, setErr] = useState("");
  const s = run.state;
  const started = s.running || !!s.result || !!s.error || s.cancelled;
  const business = archive.device?.variant === "business";
  const app = business ? "WhatsApp Business" : "WhatsApp";
  const needKey = !archive.plainDb;
  const name = archive.device?.name || archive.folder;
  const hasApp = phone ? (business ? phone.whatsappBusiness : phone.whatsapp) : undefined;
  const backingUp = s.stages.some((x) => x.id === "backup" && x.status === "active");

  const blockers = [
    !phone && "Connect the iPhone",
    phone && hasApp === false && `Install ${app} on the iPhone`,
    phone?.findMy && "Turn off Find My",
    phone?.encrypted && !password && "Enter the iPhone backup password",
    needKey && cleanKey(key).length !== 64 && "Enter the 64-digit key",
    !agree && "Tick the box above",
  ].filter(Boolean) as string[];

  const start = () => run.start({ jobDir: archive.dir, outDir, udid: phone?.udid ?? null, password, key: cleanKey(key), includeMedia: media });
  const act = (fn: () => Promise<void>) => async () => { setErr(""); if (!isTauri) return; try { await fn(); } catch (e) { setErr(String(e)); } };
  const st = s.result?.stats;
  const skipped = Object.entries((st?.skipped ?? {}) as Record<string, number>);
  const notes = [
    !!st?.duplicates && `${n(st.duplicates)} already there`,
    ...skipped.map(([k, v]) => `${n(v)} ${k} not moved`),
    !!st?.mediaMissing && `${n(st.mediaMissing)} without their file`,
  ].filter(Boolean) as string[];

  return (
    <div className="max-w-[860px]">
      <button onClick={onBack} disabled={s.running} className="mb-5 flex items-center gap-1 text-[12.5px] text-fg-3 hover:text-fg-2 disabled:opacity-40 cursor-pointer">
        <ChevronLeft className="size-4" />{backLabel}
      </button>
      <div className="mb-7 flex items-end justify-between gap-6">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.022em]">Move to iPhone</h1>
          <p className="mt-1.5 text-[13.5px] text-fg-2">
            from <span className="text-fg">{name}</span> · saved {fmtDate(archive.createdAt)}
            {archive.stats && <> · {n(archive.stats.chats)} chats</>}
          </p>
        </div>
        {s.running && !run.locked && <Button variant="danger" icon={Square} onClick={run.cancel}>Cancel</Button>}
      </div>

      <AnimatePresence mode="wait" initial={false}>
        {!started ? (
          <motion.div key="prep" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="space-y-6">
            <div className="space-y-1.5">
              <p className="text-[13.5px] text-fg-2">These chats are added to the iPhone's {app}, next to the chats already there.</p>
              <More>
                WA-Vault makes a full backup of the iPhone, adds these chats to {app} inside it, and restores it onto the iPhone. Everything else
                on the iPhone comes back as it was when that backup was made. An untouched copy of it stays on this PC.
              </More>
            </div>

            <Group title="Before you start">
              <Step n={1} title={`${app} set up on the iPhone`} done={hasApp === true}>With the same phone number as on Android.</Step>
              <Step n={2} title="Turn off Find My" done={phone?.findMy === false}>Settings → your name → Find My. Turn it back on afterwards.</Step>
              <Step n={3} title="Connect the iPhone and tap Trust" done={!!phone} />
            </Group>

            <IphoneCard finder={finder} idle="Plug in the iPhone and unlock it."
              badges={(p) => {
                const has = business ? p.whatsappBusiness : p.whatsapp;
                return (<>
                  <Badge tone={has === false ? "danger" : has ? "accent" : "neutral"}>{has === false ? `${app} not installed` : has ? app : `${app}: unknown`}</Badge>
                  <Badge tone={p.findMy ? "danger" : p.findMy === false ? "accent" : "warn"}>{p.findMy ? "Find My is on" : p.findMy === false ? "Find My off" : "Find My: unknown"}</Badge>
                </>);
              }} />

            {phone?.encrypted && <PasswordField value={password} onChange={setPassword} />}

            {needKey && (
              <div className="space-y-2">
                <KeyInput value={key} onChange={setKey} />
                <p className="px-1 text-[11.5px] text-fg-3">Needed to read this archive's Android backup.</p>
              </div>
            )}

            <Group>
              <Row icon={Download} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Include photos, videos & files">
                <Switch checked={media} onChange={setMedia} label="Include media" />
              </Row>
            </Group>

            <label className="flex cursor-pointer items-start gap-3 rounded-xl bg-white/[0.025] p-4 shadow-[inset_0_0_0_1px_var(--color-line)]">
              <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 size-4 accent-[#2fd27a]" />
              <span className="text-[12.5px] leading-relaxed text-fg-2">
                I understand the iPhone is <b className="text-fg">restored</b> from a backup made at the start, so I won't use it until it's done.
              </span>
            </label>

            <div className="flex items-center justify-between gap-4">
              <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Cancel</Button>
              <div className="flex items-center gap-3">
                {blockers.length > 0 && <span className="text-[12px] text-fg-3">{blockers[0]}</span>}
                <Button variant="primary" size="lg" icon={ArrowRightLeft} disabled={blockers.length > 0} onClick={start} className="min-w-48">Move to iPhone</Button>
              </div>
            </div>
          </motion.div>
        ) : s.result ? (
          <motion.div key="done" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-5">
            <div className="surface flex items-center gap-4 rounded-2xl p-5">
              <span className="grid size-12 place-items-center rounded-full bg-gradient-to-b from-[#5ee39a] to-[#15994f] text-[#04130a]"><ShieldCheck className="size-6" /></span>
              <div>
                <div className="text-[16px] font-semibold">Chats moved to {s.result.iphone || "the iPhone"}</div>
                <div className="text-[12.5px] text-fg-3">
                  {n(st?.messages)} messages · {n((st?.chatsNew ?? 0) + (st?.chatsMerged ?? 0))} chats · {n(st?.mediaFiles)} files · {fmtDuration(st?.seconds)}
                </div>
              </div>
            </div>
            <Group title="On the iPhone">
              <Step n={1} title="Let it restart">Keep it on Wi-Fi while apps download.</Step>
              <Step n={2} title={`Open ${app}`}>If it offers to restore from iCloud, tap <b>Skip</b>.</Step>
              <Step n={3} title="Turn Find My back on">Settings → your name → Find My.</Step>
            </Group>
            {notes.length > 0 && <p className="px-1 text-[12px] text-fg-3">Messages: {notes.join(" · ")}.</p>}
            {s.result.contactsFile && !!st?.contacts && (
              <IphoneContactsNote contacts={{ file: String(s.result.contactsFile).split(/[\\/]/).pop()!, count: st.contacts, path: s.result.contactsFile }} />
            )}
            <div className="flex items-center gap-3 rounded-xl bg-white/[0.025] px-4 py-3 shadow-[inset_0_0_0_1px_var(--color-line)]">
              <MonitorSmartphone className="size-4 shrink-0 text-accent" />
              <div className="min-w-0 flex-1 text-[12.5px] text-fg-2">
                Saved in Archives, with the iPhone backup from before the move.
                <div className="selectable truncate font-mono text-[11.5px] text-fg-3" title={s.result.safetyDir}>{s.result.safetyDir}</div>
              </div>
              <Button size="sm" variant="ghost" icon={FolderOpen} onClick={act(() => api.reveal(s.result.safetyDir))}>Show</Button>
              <Button size="sm" icon={ArrowUpRight} onClick={act(() => api.openArchive(s.result.index))}>Open</Button>
            </div>
            {s.warnings.map((w) => <Callout key={w} tone="warn" icon={AlertTriangle}>{w}</Callout>)}
            {err && <p className="text-[12.5px] text-[#ff8c89]">{err}</p>}
            <LogConsole logs={s.logs} />
            <div className="flex justify-end"><Button onClick={onBack}>Done</Button></div>
          </motion.div>
        ) : (
          <motion.div key="run" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-4">
            {s.error && (
              <Callout tone="danger" icon={XCircle}>
                <b>Move stopped.</b> <span className="selectable">{s.error}</span>
                <div className="mt-3 flex gap-2"><Button size="sm" icon={RotateCcw} onClick={start}>Try again</Button><Button size="sm" variant="ghost" onClick={onBack}>Back</Button></div>
              </Callout>
            )}
            {s.cancelled && <Callout tone="warn" icon={AlertTriangle}>Cancelled before anything was changed on the iPhone.</Callout>}
            {run.locked && (
              <Callout tone="warn" icon={Lock}>
                <b>Restoring the iPhone.</b> Keep it connected and don't use it. It restarts when it's done.
              </Callout>
            )}
            {backingUp && <Callout tone="info" icon={Smartphone}>If the iPhone asks for its passcode, enter it there.</Callout>}
            <StageList stages={s.stages} />
            {s.warnings.slice(-2).map((w) => <Callout key={w} tone="warn" icon={AlertTriangle}>{w}</Callout>)}
            <LogConsole logs={s.logs} open={!!s.error} />
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
