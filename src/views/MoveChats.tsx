import { useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Apple, ArrowRight, Check, ChevronLeft, Clock, Plus, RefreshCw, ShieldCheck, Smartphone } from "lucide-react";
import ToAndroid from "./ToAndroid";
import Transfer from "./Transfer";
import Restore from "./Restore";
import { DEMO } from "./Archives";
import { Badge, Button, PageHeader, Spinner, stagger } from "../components/ui";
import { api, isTauri, type Archive, type Platform } from "../lib/engine";
import { cx, fmtBytes, fmtDate, n } from "../lib/format";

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

const ageDays = (a?: Archive | null) => (a?.createdAt ? (Date.now() - new Date(a.createdAt).getTime()) / 864e5 : 0);

/** A phone in the direction cards: the Apple logo, or a green Android phone. */
function DeviceTile({ icon: Icon }: { icon: typeof Apple }) {
  return (
    <span className="grid size-11 place-items-center rounded-xl bg-white/[0.05] shadow-[inset_0_0_0_1px_var(--color-line)]">
      <Icon className={cx("size-5", Icon === Apple ? "text-fg" : "text-android")} />
    </span>
  );
}

/** Which saved backup is chosen for each phone (archive folder names; "" = not chosen yet). */
export type MovePicks = { android: string; ios: string };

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

/** Asks which backup to use: one of the saved ones (newest first), or a new one made now. Nothing is picked for you. */
function BackupChoice({ items, value, onChange, onNew, newTitle, newDetail, ios }: {
  items: Archive[]; value: string; onChange: (folder: string) => void; onNew: () => void;
  newTitle: string; newDetail: string; ios?: boolean;
}) {
  const [all, setAll] = useState(false);
  const chosenIndex = items.findIndex((a) => a.folder === value);
  const shown = all || chosenIndex >= 4 ? items : items.slice(0, 4);
  const Icon = ios ? Apple : Smartphone;
  return (
    <div className="max-w-[560px] space-y-1.5" role="radiogroup" aria-label="Which backup to use">
      {shown.map((a, i) => {
        const on = a.folder === value;
        return (
          <button key={a.folder} role="radio" aria-checked={on} onClick={() => onChange(a.folder)}
            className={cx("flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-left transition-colors cursor-pointer",
              on ? "bg-accent/[0.08] shadow-[inset_0_0_0_1px_rgb(52_215_127/0.4)]" : "shadow-[inset_0_0_0_1px_var(--color-line)] hover:bg-white/[0.03]")}>
            <span className={cx("grid size-[18px] shrink-0 place-items-center rounded-full",
              on ? "bg-accent" : "shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]")}>
              {on && <span className="size-[7px] rounded-full bg-[#04130a]" />}
            </span>
            <Icon className={cx("size-4 shrink-0", ios ? "text-fg-2" : "text-android")} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-medium text-fg">{a.device?.name || a.folder}</div>
              <div className="text-[12px] text-fg-3">
                {fmtDate(a.createdAt)} · {n(a.stats?.chats)} chats{!!a.media?.bytes && <> · {fmtBytes(a.media.bytes)} media</>}
              </div>
            </div>
            {i === 0 && <Badge>Newest</Badge>}
          </button>
        );
      })}
      {!all && items.length > shown.length && (
        <button onClick={() => setAll(true)} className="px-1 py-1 text-[12px] font-medium text-fg-3 hover:text-fg-2 cursor-pointer">
          Show {items.length - shown.length} older
        </button>
      )}
      <button onClick={onNew}
        className="flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-left shadow-[inset_0_0_0_1px_var(--color-line)] transition-colors hover:bg-white/[0.03] cursor-pointer [border-style:dashed]">
        <span className="grid size-[18px] shrink-0 place-items-center rounded-full bg-white/[0.08] text-fg-2"><Plus className="size-3" strokeWidth={3} /></span>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-medium text-fg">{newTitle}</div>
          <div className="text-[12px] text-fg-3">{newDetail}</div>
        </div>
        <ArrowRight className="size-4 text-fg-3" />
      </button>
    </div>
  );
}

/** The guided way to move chats between phones: back up both phones, move the chats, restore. */
export default function MoveChats({ outDir, dir, onDir, onBackup, picks, onPick }: {
  outDir: string; dir: MoveDir | null; onDir: (d: MoveDir | null) => void; onBackup: (p: Platform) => void;
  picks: MovePicks; onPick: (p: Platform, folder: string) => void;
}) {
  const [all, setAll] = useState<Archive[] | null>(null);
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
  // Only what you picked (or the backup you just made): nothing is chosen for you.
  const android = androids.find((a) => a.folder === picks.android) ?? null;
  const iphone = iphones.find((a) => a.folder === picks.ios) ?? null;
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
          <div className="max-w-[860px]">
            <div className="grid grid-cols-2 gap-4">
              {DIRS.map((d, i) => (
                <motion.button key={d.id} {...stagger(i, 0.06)} onClick={() => onDir(d.id)}
                  className="surface group flex flex-col overflow-hidden rounded-2xl text-left transition-colors hover:bg-white/[0.025] cursor-pointer">
                  <div className="px-6 pt-6 pb-5">
                    <div className="flex items-center gap-2.5">
                      <DeviceTile icon={d.from} />
                      <ArrowRight className="size-4 text-fg-4 transition-transform group-hover:translate-x-0.5" />
                      <DeviceTile icon={d.to} />
                    </div>
                    <h2 className="mt-5 text-[18px] font-semibold tracking-[-0.015em]">{d.title}</h2>
                    <p className="mt-1 text-[13px] leading-relaxed text-pretty text-fg-3">{d.blurb}</p>
                  </div>
                  <ol className="flex-1 space-y-2.5 border-t border-line px-6 py-5">
                    {d.steps.map((s, k) => (
                      <li key={s} className="flex items-center gap-3 text-[13px] text-fg-2">
                        <span className="grid size-[22px] shrink-0 place-items-center rounded-full bg-white/[0.06] text-[11px] font-semibold tabular-nums text-fg-2">{k + 1}</span>{s}
                      </li>
                    ))}
                  </ol>
                  <div className="flex items-center justify-end border-t border-line px-6 py-3.5">
                    <span className="flex items-center gap-1.5 text-[13px] font-medium text-fg-2 transition-colors group-hover:text-accent">
                      Start<ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" />
                    </span>
                  </div>
                </motion.button>
              ))}
            </div>
            <div className="mt-4 flex items-center gap-2 px-1 text-[12.5px] text-fg-3">
              <ShieldCheck className="size-4 shrink-0 text-accent" />
              <span><span className="font-medium text-fg-2">Both phones are backed up first.</span> Nothing on either phone changes until the last step.</span>
            </div>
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
              <MoveStep n={1} title="Back up the Android phone" done={!!android} active={!android}>
                <p>{androids.length
                  ? "Use a saved backup, or make a new one."
                  : toAndroid
                    ? "No saved backup yet. WhatsApp on the phone needs the 64-digit key backup turned on. It doesn't need any chats."
                    : "No saved backup yet. You'll need the 64-digit key of its WhatsApp backup."}</p>
                <BackupChoice items={androids} value={android?.folder ?? ""} onChange={(f) => onPick("android", f)}
                  onNew={() => onBackup("android")} newTitle="Make a new backup" newDetail="Back up the Android phone now" />
                {android && ageDays(android) > 1 && (
                  <div className="flex items-center gap-1.5 text-warn"><Clock className="size-3.5" />This one is from {fmtDate(android.createdAt)}. Make a new one if the phone has newer chats.</div>
                )}
              </MoveStep>

              {/* 2. iPhone */}
              {toAndroid ? (
                <MoveStep n={2} title="Back up the iPhone" done={!!iphone} active={!!android && !iphone}>
                  <p>{iphones.length
                    ? "Use a saved backup, or make a new one."
                    : "No saved backup yet. Back it up over the cable, with its backup password ready if it uses one."}</p>
                  <BackupChoice items={iphones} value={iphone?.folder ?? ""} onChange={(f) => onPick("ios", f)} ios
                    onNew={() => onBackup("ios")} newTitle="Make a new backup" newDetail="Back up the iPhone now" />
                  {iphone && ageDays(iphone) > 1 && (
                    <div className="flex items-center gap-1.5 text-warn"><Clock className="size-3.5" />This one is from {fmtDate(iphone.createdAt)}. Make a new one for newer chats.</div>
                  )}
                </MoveStep>
              ) : (
                <MoveStep n={2} title="Back up the iPhone" active={!!android}>
                  <p>WA-Vault makes a fresh backup when the move starts, so nothing new on the iPhone gets lost. It's kept on this PC.</p>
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
