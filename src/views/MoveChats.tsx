import { useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Apple, ArrowRight, Check, ChevronLeft, Clock, RefreshCw, ShieldCheck, Smartphone } from "lucide-react";
import ToAndroid from "./ToAndroid";
import Transfer from "./Transfer";
import Restore from "./Restore";
import { DEMO } from "./Archives";
import { Button, Callout, PageHeader, Spinner, stagger } from "../components/ui";
import { api, isTauri, type Archive, type Platform } from "../lib/engine";
import { cx, fmtDate, n } from "../lib/format";

export type MoveDir = "toAndroid" | "toIphone";

const DIRS: { id: MoveDir; title: string; blurb: string; steps: string[]; from: typeof Apple; to: typeof Apple }[] = [
  {
    id: "toAndroid", title: "iPhone → Android", from: Apple, to: Smartphone,
    blurb: "Your iPhone chats on an Android phone. No old WhatsApp needed.",
    steps: ["Back up the Android phone", "Back up the iPhone", "Move the chats", "Restore on the Android phone"],
  },
  {
    id: "toIphone", title: "Android → iPhone", from: Smartphone, to: Apple,
    blurb: "Your Android chats on an iPhone, next to the chats already there.",
    steps: ["Back up the Android phone", "Back up the iPhone", "Move the chats and restore the iPhone"],
  },
];

const label = (a: Archive) => `${a.device?.name || a.folder} · ${fmtDate(a.createdAt)} · ${n(a.stats?.chats)} chats`;
const ageDays = (a?: Archive | null) => (a?.createdAt ? (Date.now() - new Date(a.createdAt).getTime()) / 864e5 : 0);

/** One numbered step of the checklist. */
function MoveStep({ n: num, title, done, active, action, children }:
  { n: number; title: string; done?: boolean; active?: boolean; action?: ReactNode; children?: ReactNode }) {
  return (
    <div className={cx("flex gap-4 px-5 py-4", !done && !active && "opacity-60")}>
      <span className={cx("grid size-7 shrink-0 place-items-center rounded-full text-[12px] font-semibold tabular-nums",
        done ? "bg-accent text-[#04130a]" : active ? "bg-fg text-canvas" : "bg-white/[0.07] text-fg-3")}>
        {done ? <Check className="size-4" strokeWidth={3} /> : num}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-4">
          <div className="pt-[3px] text-[14px] font-semibold">{title}</div>
          {action}
        </div>
        {children && <div className="mt-1 space-y-2.5 text-[12.5px] leading-relaxed text-fg-3">{children}</div>}
      </div>
    </div>
  );
}

/** Choose among archives of one kind; with one, just name it. */
function Pick({ items, value, onChange }: { items: Archive[]; value: string; onChange: (d: string) => void }) {
  if (items.length === 1) return <div className="text-fg-2">{label(items[0])}</div>;
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} aria-label="Choose a backup"
      className="h-9 w-full max-w-[460px] rounded-lg bg-raised px-2.5 text-[12.5px] text-fg shadow-[inset_0_0_0_1px_var(--color-line-strong)] cursor-pointer">
      {items.map((a) => <option key={a.dir} value={a.dir}>{label(a)}</option>)}
    </select>
  );
}

/** The guided way to move chats between phones: back up both phones, move the chats, restore. */
export default function MoveChats({ outDir, dir, onDir, onBackup }:
  { outDir: string; dir: MoveDir | null; onDir: (d: MoveDir | null) => void; onBackup: (p: Platform) => void }) {
  const [all, setAll] = useState<Archive[] | null>(null);
  const [androidDir, setAndroidDir] = useState("");
  const [iosDir, setIosDir] = useState("");
  const [screen, setScreen] = useState<{ kind: "move" } | { kind: "restore"; archive: Archive } | null>(null);

  const load = async () => {
    setAll(null);
    const list = isTauri ? await api.listArchives(outDir).catch(() => [] as Archive[]) : DEMO;
    setAll(list);
  };
  useEffect(() => { if (outDir) load(); }, [outDir]);

  const toAndroid = dir === "toAndroid";
  // Newest first (the list comes sorted). Android archives need their WhatsApp backup in them.
  const androids = (all ?? []).filter((a) => a.platform !== "ios" && (toAndroid ? a.restorable : a.movable));
  const iphones = (all ?? []).filter((a) => a.platform === "ios" && a.iphoneChats);
  const android = androids.find((a) => a.dir === androidDir) ?? androids[0] ?? null;
  const iphone = iphones.find((a) => a.dir === iosDir) ?? iphones[0] ?? null;
  const ready = toAndroid ? !!android && !!iphone : !!android;
  const back = () => { setScreen(null); load(); };

  if (screen?.kind === "restore") return <Restore archive={screen.archive} onBack={back} backLabel="Move chats" />;
  if (screen?.kind === "move" && android) {
    return toAndroid
      ? <ToAndroid archive={android} fromIos={iphone} outDir={outDir} onBack={back} backLabel="Move chats"
          onRestore={(made) => setScreen({ kind: "restore", archive: made })} />
      : <Transfer archive={android} outDir={outDir} onBack={back} backLabel="Move chats" />;
  }

  return (
    <AnimatePresence mode="wait" initial={false}>
      {!dir ? (
        <motion.div key="pick" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
          <PageHeader title="Move chats to a new phone" subtitle="Pick the direction. WA-Vault walks you through it." />
          <div className="mb-5">
            <Callout tone="info" icon={ShieldCheck}>
              <b>Both phones are backed up first.</b> Nothing on either phone changes until the last step.
            </Callout>
          </div>
          <div className="grid grid-cols-2 gap-5">
            {DIRS.map((d, i) => (
              <motion.button key={d.id} {...stagger(i, 0.06)} onClick={() => onDir(d.id)}
                className="surface group flex flex-col rounded-2xl p-6 text-left transition-colors hover:bg-white/[0.03] cursor-pointer">
                <div className="flex items-center gap-2 text-fg-2">
                  <d.from className="size-5" /><ArrowRight className="size-4 text-fg-4" /><d.to className="size-5" />
                </div>
                <div className="mt-4 flex items-center justify-between">
                  <h2 className="text-[19px] font-semibold tracking-[-0.015em]">{d.title}</h2>
                  <span className="grid size-8 place-items-center rounded-full bg-white/[0.06] text-fg-2 transition-all group-hover:bg-fg group-hover:text-canvas">
                    <ArrowRight className="size-4" strokeWidth={2.2} />
                  </span>
                </div>
                <p className="mt-1 text-[13px] leading-relaxed text-fg-2">{d.blurb}</p>
                <ol className="mt-4 space-y-1.5">
                  {d.steps.map((s, k) => (
                    <li key={s} className="flex items-center gap-2.5 text-[12.5px] text-fg-3">
                      <span className="grid size-5 shrink-0 place-items-center rounded-full bg-white/[0.06] text-[10.5px] font-semibold text-fg-2">{k + 1}</span>{s}
                    </li>
                  ))}
                </ol>
              </motion.button>
            ))}
          </div>
        </motion.div>
      ) : (
        <motion.div key={dir} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="max-w-[860px]">
          <button onClick={() => onDir(null)} className="mb-5 flex items-center gap-1 text-[12.5px] text-fg-3 hover:text-fg-2 cursor-pointer">
            <ChevronLeft className="size-4" />Move chats
          </button>
          <PageHeader title={toAndroid ? "iPhone → Android" : "Android → iPhone"}
            subtitle="Back up both phones first. Nothing on either phone changes until the last step."
            right={<Button size="sm" variant="ghost" icon={RefreshCw} onClick={load}>Refresh</Button>} />

          {all === null ? (
            <div className="flex items-center gap-2 text-[13px] text-fg-3"><Spinner className="size-4" />Looking for your backups…</div>
          ) : (
            <div className="surface divide-y divide-line overflow-hidden rounded-2xl">
              {/* 1. Android */}
              <MoveStep n={1} title="Back up the Android phone" done={!!android} active={!android}
                action={android
                  ? <Button size="sm" variant="ghost" onClick={() => onBackup("android")}>Back up again</Button>
                  : <Button size="sm" variant="primary" icon={Smartphone} onClick={() => onBackup("android")}>Back up Android phone</Button>}>
                {android ? (
                  <>
                    <Pick items={androids} value={android.dir} onChange={setAndroidDir} />
                    {ageDays(android) > 1 && (
                      <div className="flex items-center gap-1.5 text-warn"><Clock className="size-3.5" />From {fmtDate(android.createdAt)}. Back up again if the phone has newer chats.</div>
                    )}
                  </>
                ) : toAndroid ? (
                  <p>WhatsApp on it needs the 64-digit key backup turned on. It doesn't need any chats.</p>
                ) : (
                  <p>Needs the 64-digit key of its WhatsApp backup.</p>
                )}
              </MoveStep>

              {/* 2. iPhone */}
              {toAndroid ? (
                <MoveStep n={2} title="Back up the iPhone" done={!!iphone} active={!!android && !iphone}
                  action={iphone
                    ? <Button size="sm" variant="ghost" onClick={() => onBackup("ios")}>Back up again</Button>
                    : <Button size="sm" variant={android ? "primary" : "secondary"} icon={Apple} onClick={() => onBackup("ios")}>Back up iPhone</Button>}>
                  {iphone ? (
                    <>
                      <Pick items={iphones} value={iphone.dir} onChange={setIosDir} />
                      {ageDays(iphone) > 1 && (
                        <div className="flex items-center gap-1.5 text-warn"><Clock className="size-3.5" />From {fmtDate(iphone.createdAt)}. Back up again for newer chats.</div>
                      )}
                    </>
                  ) : <p>Over the cable. Have its backup password ready if it uses one.</p>}
                </MoveStep>
              ) : (
                <MoveStep n={2} title="Back up the iPhone" active={!!android}>
                  <p>Done for you when the move starts. That backup is kept on this PC.</p>
                </MoveStep>
              )}

              {/* 3. Move */}
              <MoveStep n={3} title={toAndroid ? "Move the chats" : "Move the chats and restore the iPhone"} active={ready}
                action={<Button size="sm" variant="primary" trailing={ArrowRight} disabled={!ready} onClick={() => setScreen({ kind: "move" })}>Move chats</Button>}>
                <p>{toAndroid
                  ? "Adds the iPhone chats to the Android backup and saves it as a new archive."
                  : "Needs the iPhone connected, with Find My turned off."}</p>
              </MoveStep>

              {/* 4. Restore (iPhone -> Android only; the other way restores in step 3) */}
              {toAndroid && (
                <MoveStep n={4} title="Restore on the Android phone">
                  <p>Clear WhatsApp's data on the phone, then restore. WA-Vault shows you how after step 3.</p>
                </MoveStep>
              )}
            </div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
