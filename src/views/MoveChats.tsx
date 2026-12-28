import { useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Apple, ArrowRight, Check, ChevronLeft, Clock, Plus, RefreshCw, RotateCcw, ShieldCheck, Smartphone } from "lucide-react";
import ToAndroid from "./ToAndroid";
import Transfer from "./Transfer";
import Restore from "./Restore";
import { DEMO } from "./Archives";
import PhoneDemo, { type PhoneKind } from "../components/PhoneDemo";
import { Badge, Button, PageHeader, Spinner, stagger } from "../components/ui";
import { api, isTauri, type Archive, type Platform } from "../lib/engine";
import { cx, fmtBytes, fmtDate, n } from "../lib/format";

/** From which phone to which: iPhone → Android, Android → iPhone, or a new phone of the same kind. */
export type MoveDir = "toAndroid" | "toIphone" | "androidToAndroid" | "iphoneToIphone";

const DIRS: Record<MoveDir, { from: PhoneKind; to: PhoneKind; title: string; blurb: string; subtitle: string }> = {
  toAndroid: {
    from: "iphone", to: "android", title: "iPhone → Android",
    blurb: "Your iPhone chats on an Android phone, with the iPhone's contact names. No old WhatsApp needed.",
    subtitle: "Back up both phones first. Nothing on either phone changes until the last step.",
  },
  toIphone: {
    from: "android", to: "iphone", title: "Android → iPhone",
    blurb: "Your Android chats on an iPhone, next to the chats already there.",
    subtitle: "Back up both phones first. Nothing on either phone changes until the last step.",
  },
  androidToAndroid: {
    from: "android", to: "android", title: "Android → Android",
    blurb: "Your chats on a new Android phone from a backup on this PC. No Google Drive needed.",
    subtitle: "Back up the old phone, then restore it onto the new one. Nothing on the old phone changes.",
  },
  iphoneToIphone: {
    from: "iphone", to: "iphone", title: "iPhone → iPhone",
    blurb: "Everything from the old iPhone on the new one, WhatsApp included, from a backup on this PC.",
    subtitle: "Back up the old iPhone, then restore it onto the new one. Nothing on the old iPhone changes.",
  },
};
const dirOf = (from: PhoneKind, to: PhoneKind) =>
  (Object.keys(DIRS) as MoveDir[]).find((d) => DIRS[d].from === from && DIRS[d].to === to)!;

const ageDays = (a?: Archive | null) => (a?.createdAt ? (Date.now() - new Date(a.createdAt).getTime()) / 864e5 : 0);

/** A phone: the Apple logo, or a green Android phone. */
function DeviceTile({ kind, small }: { kind: PhoneKind; small?: boolean }) {
  const Icon = kind === "iphone" ? Apple : Smartphone;
  return (
    <span className={cx("grid place-items-center bg-white/[0.05] shadow-[inset_0_0_0_1px_var(--color-line)]", small ? "size-8 rounded-lg" : "size-11 rounded-xl")}>
      <Icon className={cx(small ? "size-4" : "size-5", kind === "iphone" ? "text-fg" : "text-android")} />
    </span>
  );
}

/** One side of the picker (the phone the chats are on, or the one they go to), with a walkthrough on a
 *  phone that looks like the one picked. */
function PhonePick({ role, value, other, onChange }: {
  role: "from" | "to"; value: PhoneKind | null; other: PhoneKind | null; onChange: (k: PhoneKind) => void;
}) {
  const label = role === "from" ? "From" : "To";
  return (
    <section className="surface flex min-w-0 flex-1 flex-col rounded-2xl">
      <div className="px-5 pb-3 pt-4">
        <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-fg-3">{label}</div>
        <div className="text-[13px] text-fg-2">{role === "from" ? "The phone your chats are on now" : "The phone they're going to"}</div>
      </div>
      <div className="grid grid-cols-2 gap-2 px-5" role="radiogroup" aria-label={`${label} which phone`}>
        {(["iphone", "android"] as const).map((k) => {
          const on = value === k;
          return (
            <button key={k} role="radio" aria-checked={on} onClick={() => onChange(k)}
              className={cx("flex items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-colors cursor-pointer",
                on ? "bg-accent/[0.08] shadow-[inset_0_0_0_1px_rgb(52_215_127/0.45)]" : "shadow-[inset_0_0_0_1px_var(--color-line)] hover:bg-white/[0.03]")}>
              <DeviceTile kind={k} small />
              <span className="flex-1 text-[14px] font-medium">{k === "iphone" ? "iPhone" : "Android"}</span>
              <span className={cx("grid size-[18px] shrink-0 place-items-center rounded-full",
                on ? "bg-accent" : "shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]")}>
                {on && <span className="size-[7px] rounded-full bg-[#04130a]" />}
              </span>
            </button>
          );
        })}
      </div>
      <div className="mt-4 min-h-[332px] flex-1 border-t border-line px-4 py-4">
        {value ? (
          <PhoneDemo kind={value} role={role} other={other ?? undefined} />
        ) : (
          <div className="flex h-full min-h-[300px] flex-col items-center justify-center gap-3 text-center">
            <span className="h-[120px] w-[62px] rounded-[16px] shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]" />
            <p className="max-w-[220px] text-[12.5px] text-fg-3">Pick a phone to see what you'll do on it.</p>
          </div>
        )}
      </div>
    </section>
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

/** The guided way to move chats between phones: pick the two phones, back up, move the chats, restore. */
export default function MoveChats({ outDir, dir, onDir, onBackup, picks, onPick }: {
  outDir: string; dir: MoveDir | null; onDir: (d: MoveDir | null) => void; onBackup: (p: Platform) => void;
  picks: MovePicks; onPick: (p: Platform, folder: string) => void;
}) {
  const [all, setAll] = useState<Archive[] | null>(null);
  const [screen, setScreen] = useState<{ kind: "move" } | { kind: "restore"; archive: Archive } | null>(null);
  // The phones picked on the first page; kept when coming back from the steps. Nothing is picked for you.
  const [from, setFrom] = useState<PhoneKind | null>(dir ? DIRS[dir].from : null);
  const [to, setTo] = useState<PhoneKind | null>(dir ? DIRS[dir].to : null);
  const picked = from && to ? DIRS[dirOf(from, to)] : null;

  const load = async () => {
    setAll(null);
    const list = isTauri ? await api.listArchives(outDir).catch(() => [] as Archive[]) : DEMO;
    setAll(list);
  };
  useEffect(() => { if (outDir) load(); }, [outDir]);

  const toAndroid = dir === "toAndroid";
  const sameKind = dir === "androidToAndroid" || dir === "iphoneToIphone";
  // Newest first (the list comes sorted). Restores need the backup inside the archive.
  const androids = (all ?? []).filter((a) => a.platform !== "ios" && (toAndroid || sameKind ? a.restorable : a.movable));
  const iphones = (all ?? []).filter((a) => a.platform === "ios" && (sameKind ? a.restorable : a.iphoneChats));
  // Only what you picked (or the backup you just made): nothing is chosen for you.
  const android = androids.find((a) => a.folder === picks.android) ?? null;
  const iphone = iphones.find((a) => a.folder === picks.ios) ?? null;
  const ready = toAndroid ? !!android && !!iphone : !!android;
  const back = () => { setScreen(null); load(); };

  if (screen?.kind === "restore") {
    return <Restore archive={screen.archive} onBack={back} backLabel="Move chats" contactsOn={dir === "androidToAndroid" ? true : undefined} />;
  }
  if (screen?.kind === "move" && android) {
    return toAndroid
      ? <ToAndroid archive={android} fromIos={iphone} outDir={outDir} onBack={back} backLabel="Move chats"
          onRestore={(made) => setScreen({ kind: "restore", archive: made })} />
      : <Transfer archive={android} outDir={outDir} onBack={back} backLabel="Move chats" />;
  }

  const old = (a: Archive | null) => a && ageDays(a) > 1 && (
    <div className="flex items-center gap-1.5 text-warn"><Clock className="size-3.5" />This one is from {fmtDate(a.createdAt)}. Make a new one if the phone has newer chats.</div>
  );

  return (
    <AnimatePresence mode="wait" initial={false}>
      {!dir ? (
        <motion.div key="pick" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
          <PageHeader title="Move chats to a new phone" subtitle="Pick the phone your chats are on and the phone they're going to." />
          <div className="max-w-[920px]">
            <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-stretch gap-3">
              <motion.div {...stagger(0, 0.06)} className="flex min-w-0"><PhonePick role="from" value={from} other={to} onChange={setFrom} /></motion.div>
              <span className="mt-[68px] grid size-8 place-items-center self-start rounded-full bg-white/[0.05] text-fg-3"><ArrowRight className="size-4" /></span>
              <motion.div {...stagger(1, 0.06)} className="flex min-w-0"><PhonePick role="to" value={to} other={from} onChange={setTo} /></motion.div>
            </div>

            <div className="surface mt-4 flex items-center gap-4 rounded-2xl px-5 py-4">
              {picked ? (
                <>
                  <span className="flex items-center gap-2"><DeviceTile kind={picked.from} small /><ArrowRight className="size-3.5 text-fg-4" /><DeviceTile kind={picked.to} small /></span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[15px] font-semibold">{picked.title}</div>
                    <div className="text-[12.5px] text-pretty text-fg-3">{picked.blurb}</div>
                  </div>
                </>
              ) : (
                <div className="flex-1 text-[13px] text-fg-3">{from || to ? `Now pick the phone ${from ? "they're going to" : "your chats are on"}.` : "Pick both phones to start."}</div>
              )}
              <Button variant="primary" trailing={ArrowRight} disabled={!picked} onClick={() => from && to && onDir(dirOf(from, to))}>Start</Button>
            </div>
            <div className="mt-4 flex items-center gap-2 px-1 text-[12.5px] text-fg-3">
              <ShieldCheck className="size-4 shrink-0 text-accent" />
              <span><span className="font-medium text-fg-2">The old phone is backed up first.</span> Nothing changes on a phone until its last step.</span>
            </div>
          </div>
        </motion.div>
      ) : (
        <motion.div key={dir} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="max-w-[860px]">
          <button onClick={() => onDir(null)} className="mb-5 flex items-center gap-1 text-[12.5px] text-fg-3 hover:text-fg-2 cursor-pointer">
            <ChevronLeft className="size-4" />Move chats
          </button>
          <PageHeader title={DIRS[dir].title} subtitle={DIRS[dir].subtitle}
            right={<Button size="sm" variant="ghost" icon={RefreshCw} onClick={load}>Refresh</Button>} />

          {all === null ? (
            <div className="flex items-center gap-2 text-[13px] text-fg-3"><Spinner className="size-4" />Looking for your backups…</div>
          ) : dir === "androidToAndroid" ? (
            <div className="surface divide-y divide-line overflow-hidden rounded-2xl">
              <MoveStep n={1} title="Back up the old Android phone" done={!!android} active={!android}>
                <p>{androids.length ? "Use a saved backup, or make a new one." : "No saved backup yet. WhatsApp on the phone needs the 64-digit key backup turned on."}</p>
                <BackupChoice items={androids} value={android?.folder ?? ""} onChange={(f) => onPick("android", f)}
                  onNew={() => onBackup("android")} newTitle="Make a new backup" newDetail="Back up the old Android phone now" />
                {old(android)}
              </MoveStep>
              <MoveStep n={2} title="Restore on the new Android phone" active={!!android}
                action={<Button size="sm" variant="primary" icon={RotateCcw} disabled={!android} onClick={() => android && setScreen({ kind: "restore", archive: android })}>Restore</Button>}>
                <p>Same phone number on the new phone. Install WhatsApp there but don't open it, then connect it.</p>
                <p>{android?.contacts
                  ? `The old phone's ${n(android.contacts.count)} contact names go into the new phone's Contacts too, so chats show names.`
                  : "Contacts usually come back with your Google account. If chats show numbers, sign in to it on the new phone."}</p>
              </MoveStep>
            </div>
          ) : dir === "iphoneToIphone" ? (
            <div className="surface divide-y divide-line overflow-hidden rounded-2xl">
              <MoveStep n={1} title="Back up the old iPhone" done={!!iphone} active={!iphone}>
                <p>{iphones.length ? "Use a saved backup, or make a new one." : "No saved backup yet. Back it up over the cable, with its backup password ready if it uses one."}</p>
                <BackupChoice items={iphones} value={iphone?.folder ?? ""} onChange={(f) => onPick("ios", f)} ios
                  onNew={() => onBackup("ios")} newTitle="Make a new backup" newDetail="Back up the old iPhone now, with Keep restorable copy on" />
                {old(iphone)}
              </MoveStep>
              <MoveStep n={2} title="Restore the new iPhone" active={!!iphone}
                action={<Button size="sm" variant="primary" icon={RotateCcw} disabled={!iphone} onClick={() => iphone && setScreen({ kind: "restore", archive: iphone })}>Restore</Button>}>
                <p>Set it up to the Home Screen, turn off Find My and connect it{iphone?.device?.ios ? `. It needs iOS ${iphone.device.ios} or newer` : ""}.</p>
                <p>Everything on the new iPhone is replaced with the old one's backup: apps' data, WhatsApp and contacts.</p>
              </MoveStep>
            </div>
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
                {old(android)}
              </MoveStep>

              {/* 2. iPhone */}
              {toAndroid ? (
                <MoveStep n={2} title="Back up the iPhone" done={!!iphone} active={!!android && !iphone}>
                  <p>{iphones.length
                    ? "Use a saved backup, or make a new one."
                    : "No saved backup yet. Back it up over the cable, with its backup password ready if it uses one."}</p>
                  <BackupChoice items={iphones} value={iphone?.folder ?? ""} onChange={(f) => onPick("ios", f)} ios
                    onNew={() => onBackup("ios")} newTitle="Make a new backup" newDetail="Back up the iPhone now" />
                  {old(iphone)}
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
                  ? "Adds the iPhone chats to the Android backup and saves the iPhone's contact names with it."
                  : "Needs the iPhone connected, with Find My turned off. The Android phone's contact names are saved for the iPhone too."}</p>
              </MoveStep>

              {/* 4. Restore (iPhone -> Android only; the other way restores in step 3) */}
              {toAndroid && (
                <MoveStep n={4} title="Restore on the Android phone">
                  <p>Clear WhatsApp's data on the phone, then restore. WA-Vault adds the iPhone's contact names to the phone's Contacts too.
                    Chats already restored there? Step 3's last screen can add just the names.</p>
                </MoveStep>
              )}
            </div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
