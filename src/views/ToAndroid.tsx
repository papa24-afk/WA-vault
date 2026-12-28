import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ChevronLeft, Square, AlertTriangle, XCircle, RotateCcw, FolderOpen, Download, ShieldCheck, ArrowUpRight, Smartphone, Apple,
  Clock, ListFilter,
} from "lucide-react";
import { Badge, Button, Callout, Group, More, PasswordField, Row, Segmented, Switch } from "../components/ui";
import KeyInput from "../components/KeyInput";
import AddContacts from "../components/AddContacts";
import { IphoneCard, useIphoneFinder } from "../components/IphoneFinder";
import { LogConsole } from "./backup/Progress";
import { StageList, Step } from "./Restore";
import { api, isTauri, useToAndroidRun, type Archive } from "../lib/engine";
import { cleanKey, fmtDate, fmtDuration, n } from "../lib/format";

type Source = "iphone" | "archive";

const DEMO_ARCHIVES: Archive[] = [
  { dir: "demo-ios", index: "", folder: "2026-11-20_183000_Kwames-iPhone", platform: "ios", createdAt: "2026-11-20T18:30:00",
    device: { name: "Kwame's iPhone" }, stats: { chats: 92, messages: 41870 }, iphoneChats: true, plainDb: true },
  { dir: "demo-android", index: "", folder: "2026-12-03_101500_Galaxy-S23", platform: "android", createdAt: "2026-12-03T10:15:00",
    device: { name: "Samsung Galaxy S23" }, stats: { chats: 184, messages: 96231 }, restorable: true },
];

const sameDir = (a: string, b: string) => a.replace(/\\/g, "/").toLowerCase() === b.replace(/\\/g, "/").toLowerCase();

/** A radio list of archives (Android or iPhone ones). */
function ArchivePick({ items, value, onChange, name, ios }: { items: Archive[]; value: string; onChange: (d: string) => void; name: string; ios?: boolean }) {
  return (
    <div className="surface divide-y divide-line overflow-hidden rounded-2xl">
      {items.map((x) => (
        <label key={x.dir} className="flex cursor-pointer items-center gap-3.5 px-4 py-3 hover:bg-white/[0.02]">
          <input type="radio" name={name} checked={value === x.dir} onChange={() => onChange(x.dir)} className="size-4 accent-[#2fd27a]" />
          {ios ? <Apple className="size-4 text-fg-3" /> : <Smartphone className="size-4 text-android" />}
          <div className="min-w-0 flex-1">
            <div className="truncate text-[13.5px] font-medium">{x.device?.name || x.folder}</div>
            <div className="text-[12px] text-fg-3">{fmtDate(x.createdAt)} · {n(x.stats?.chats)} chats · {n(x.stats?.messages)} messages</div>
          </div>
        </label>
      ))}
    </div>
  );
}

/** iPhone chats -> an Android archive's own WhatsApp backup, saved as a new archive that Restore puts on the phone.
 *  Opened from an Android archive (Add iPhone chats: `archive`) or from an iPhone archive (Move to Android: `fromIos`,
 *  then the Android archive is picked here). */
export default function ToAndroid({ archive, fromIos, outDir, onBack, onRestore, backLabel = "Archives" }:
  { archive?: Archive | null; fromIos?: Archive | null; outDir: string; onBack: () => void; onRestore: (a: Archive) => void; backLabel?: string }) {
  const run = useToAndroidRun();
  const finder = useIphoneFinder();
  const phone = finder.phone;
  const [source, setSource] = useState<Source>(fromIos ? "archive" : "iphone");
  const [iosArchives, setIosArchives] = useState<Archive[] | null>(null);
  const [pick, setPick] = useState(fromIos?.dir ?? "");
  const [androids, setAndroids] = useState<Archive[] | null>(null);
  const [targetDir, setTargetDir] = useState(archive?.dir ?? "");
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [media, setMedia] = useState(true);
  const [only, setOnly] = useState(false);
  // On the done screen: add just the contact names, for a phone that already has these chats.
  const [names, setNames] = useState(false);
  const [err, setErr] = useState("");
  const s = run.state;
  const started = s.running || !!s.result || !!s.error || s.cancelled;
  const target = archive ?? androids?.find((x) => x.dir === targetDir) ?? null;
  const business = target?.device?.variant === "business";
  const app = business ? "WhatsApp Business" : "WhatsApp";
  const hasApp = phone ? (business ? phone.whatsappBusiness : phone.whatsapp) : undefined;
  const ageDays = target?.createdAt ? (Date.now() - new Date(target.createdAt).getTime()) / 864e5 : 0;
  const chosen = fromIos ?? iosArchives?.find((x) => x.dir === pick);
  const backingUp = source === "iphone" && s.stages.some((x) => x.id === "iphone" && x.status === "active");

  useEffect(() => {
    (isTauri ? api.listArchives(outDir).catch(() => [] as Archive[]) : Promise.resolve(DEMO_ARCHIVES)).then((all) => {
      const list = all.filter((x) => x.platform === "ios" && x.iphoneChats);
      setIosArchives(list);
      if (list[0] && !fromIos) setPick(list[0].dir);
      // Any Android archive with its WhatsApp backup in it, newest first (the list comes sorted).
      const and = all.filter((x) => x.platform !== "ios" && x.restorable);
      setAndroids(and);
      if (!archive && and[0]) setTargetDir(and[0].dir);
    });
  }, [outDir]);

  // An iPhone archive that kept its WhatsApp database needs no password; one with only a full backup might.
  const needPassword = source === "iphone" ? !!phone?.encrypted : !!chosen && !chosen.plainDb;
  const blockers = [
    !target && "Choose the Android archive",
    source === "iphone" && !phone && "Connect the iPhone",
    source === "iphone" && phone && hasApp === false && `${app} isn't on the iPhone`,
    source === "archive" && !chosen && "Choose an iPhone archive",
    source === "iphone" && phone?.encrypted && !password && "Enter the iPhone backup password",
    cleanKey(key).length !== 64 && "Enter the 64-digit key",
  ].filter(Boolean) as string[];

  const start = () => run.start({
    jobDir: target!.dir, outDir, udid: source === "iphone" ? phone?.udid ?? null : null,
    iosJob: source === "archive" ? chosen?.dir ?? null : null, password: needPassword ? password : "", key: cleanKey(key), includeMedia: media,
    onlyIphone: only,
  });
  const act = (fn: () => Promise<void>) => async () => { setErr(""); if (!isTauri) return; try { await fn(); } catch (e) { setErr(String(e)); } };
  const restoreNew = act(async () => {
    const list = await api.listArchives(outDir);
    const made = list.find((x) => sameDir(x.dir, s.result.jobDir));
    if (!made) throw new Error("The new archive wasn't found in Archives; press Refresh there.");
    onRestore(made);
  });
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
          <h1 className="text-[26px] font-semibold tracking-[-0.022em]">{fromIos ? "Move to Android" : "Add iPhone chats"}</h1>
          <p className="mt-1.5 text-[13.5px] text-fg-2">
            {fromIos && archive
              ? <>from <span className="text-fg">{fromIos.device?.name || fromIos.folder}</span> to <span className="text-fg">{archive.device?.name || archive.folder}</span></>
              : fromIos
              ? <>from <span className="text-fg">{fromIos.device?.name || fromIos.folder}</span>{fromIos.stats && <> · {n(fromIos.stats.chats)} chats</>}</>
              : target && <>to <span className="text-fg">{target.device?.name || target.folder}</span>{target.stats && <> · {n(target.stats.chats)} chats</>}</>}
          </p>
        </div>
        {s.running && <Button variant="danger" icon={Square} onClick={run.cancel}>Cancel</Button>}
      </div>

      <AnimatePresence mode="wait" initial={false}>
        {!started ? (
          <motion.div key="prep" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="space-y-6">
            <div className="space-y-1.5">
              <p className="text-[13.5px] text-fg-2">
                The iPhone chats go into an Android backup, saved as a new archive. Nothing on either phone changes until you restore it.
              </p>
              <More>
                WhatsApp on Android only restores backups made on Android, so WA-Vault adds the iPhone chats to one your Android phone made and
                locks it again with that backup's 64-digit key. Messages already in it aren't doubled. Afterwards, <b>Restore</b> puts it on the
                phone like any other backup.
              </More>
            </div>

            {fromIos && !archive && (
              <div>
                <div className="mb-2 px-1 text-[12.5px] font-medium text-fg-2">Android backup to use</div>
                {androids && androids.length === 0
                  ? <Callout tone="info" icon={Smartphone}>
                      No Android archive yet. Set up WhatsApp on the Android phone with the 64-digit key backup (no chats needed), then
                      back it up in <b>New Backup → Android</b>.
                    </Callout>
                  : <ArchivePick items={androids ?? []} value={targetDir} onChange={setTargetDir} name="android-archive" />}
              </div>
            )}

            {target && ageDays > 1 && !only && (
              <Callout tone="warn" icon={Clock}>
                This Android archive is from {fmtDate(target.createdAt)}. If the phone has newer chats, back it up again first.
              </Callout>
            )}

            {!fromIos && (
              <div className="space-y-3">
                <Segmented layoutId="toandroid-src" value={source} onChange={setSource}
                  options={[{ value: "iphone", label: "Connected iPhone" }, { value: "archive", label: "iPhone archive" }]} />
                {source === "iphone" ? (
                  <IphoneCard finder={finder} idle="Plug in the iPhone and unlock it."
                    badges={(p) => {
                      const has = business ? p.whatsappBusiness : p.whatsapp;
                      return <Badge tone={has === false ? "danger" : has ? "accent" : "neutral"}>{has === false ? `${app} not installed` : has ? app : `${app}: unknown`}</Badge>;
                    }} />
                ) : iosArchives && iosArchives.length === 0 ? (
                  <Callout tone="info" icon={Apple}>No iPhone archives yet. Use the connected iPhone instead.</Callout>
                ) : (
                  <ArchivePick items={iosArchives ?? []} value={pick} onChange={setPick} name="ios-archive" ios />
                )}
              </div>
            )}

            {needPassword && (
              <PasswordField value={password} onChange={setPassword}
                hint={source === "iphone" ? undefined : "Only if that iPhone backup was encrypted. Never saved."} />
            )}

            <div className="space-y-2">
              <KeyInput value={key} onChange={setKey} />
              <p className="px-1 text-[11.5px] text-fg-3">The Android backup's key. WhatsApp asks for it when you restore.</p>
            </div>

            <Group>
              <Row icon={Download} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Include photos, videos & files">
                <Switch checked={media} onChange={setMedia} label="Include media" />
              </Row>
              <Row icon={ListFilter} tint="linear-gradient(180deg,#5aa9ff,#2f6fe0)" title="Only the iPhone chats" detail="Leave out the Android phone's own chats">
                <Switch checked={only} onChange={setOnly} label="Only the iPhone chats" />
              </Row>
            </Group>
            {only && target && (
              <Callout tone="warn" icon={AlertTriangle}>
                The {target.stats ? `${n(target.stats.chats)} Android chats` : "Android chats"} won't be on the phone after the restore. They stay in Archives.
              </Callout>
            )}

            <div className="flex items-center justify-between gap-4">
              <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Cancel</Button>
              <div className="flex items-center gap-3">
                {blockers.length > 0 && <span className="text-[12px] text-fg-3">{blockers[0]}</span>}
                <Button variant="primary" size="lg" icon={fromIos ? Smartphone : Apple} disabled={blockers.length > 0} onClick={start} className="min-w-48">
                  {fromIos ? "Move to Android" : "Add iPhone chats"}</Button>
              </div>
            </div>
          </motion.div>
        ) : s.result ? (
          <motion.div key="done" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-5">
            <div className="surface flex items-center gap-4 rounded-2xl p-5">
              <span className="grid size-12 place-items-center rounded-full bg-gradient-to-b from-[#5ee39a] to-[#15994f] text-[#04130a]"><ShieldCheck className="size-6" /></span>
              <div>
                <div className="text-[16px] font-semibold">New Android backup ready</div>
                <div className="text-[12.5px] text-fg-3">
                  {n(st?.messages)} messages · {n((st?.chatsNew ?? 0) + (st?.chatsMerged ?? 0))} chats · {n(st?.mediaFiles)} files · {fmtDuration(st?.seconds)}
                  {s.result.onlyIphone && " · only the iPhone chats"}
                </div>
              </div>
            </div>
            <Group title="Now put it on the Android phone">
              <Step n={1} title={`Clear ${app}'s data`}>Settings → Apps → {app} → Storage → Clear data. Don't open it yet.</Step>
              <Step n={2} title="Restore this archive">
                Press <b>Restore to Android phone</b> below.
                {!!st?.contacts && <> It also adds {n(st.contacts)} contact names from the iPhone to the phone's Contacts, so {app} shows names.</>}
              </Step>
              <Step n={3} title={`Open ${app} and tap Restore`}>Verify your number, then enter the same 64-digit key.</Step>
            </Group>
            {!!st?.contacts && s.result.contactsFile && (
              names ? <AddContacts jobDir={s.result.jobDir} contacts={{ count: st.contacts, from: "iPhone" }} onClose={() => setNames(false)} />
                : (
                  <p className="px-1 text-[12px] text-fg-3">
                    Chats already restored on the phone?{" "}
                    <button onClick={() => setNames(true)} className="text-fg-2 underline decoration-white/20 underline-offset-2 hover:text-fg cursor-pointer">
                      Add just the {n(st.contacts)} contact names</button>
                  </p>
                )
            )}
            {notes.length > 0 && <p className="px-1 text-[12px] text-fg-3">Messages: {notes.join(" · ")}.</p>}
            <div className="flex items-center gap-3 rounded-xl bg-white/[0.025] px-4 py-3 shadow-[inset_0_0_0_1px_var(--color-line)]">
              <ShieldCheck className="size-4 shrink-0 text-accent" />
              <div className="min-w-0 flex-1 text-[12.5px] text-fg-2">
                Saved in Archives. The original is unchanged.
                <div className="selectable truncate font-mono text-[11.5px] text-fg-3" title={s.result.jobDir}>{s.result.jobDir}</div>
              </div>
              <Button size="sm" variant="ghost" icon={FolderOpen} onClick={act(() => api.reveal(s.result.index))}>Show</Button>
              <Button size="sm" variant="ghost" icon={ArrowUpRight} onClick={act(() => api.openArchive(s.result.index))}>Open</Button>
            </div>
            {s.warnings.map((w) => <Callout key={w} tone="warn" icon={AlertTriangle}>{w}</Callout>)}
            {err && <p className="text-[12.5px] text-[#ff8c89]">{err}</p>}
            <LogConsole logs={s.logs} />
            <div className="flex justify-end gap-2">
              <Button onClick={onBack}>Done</Button>
              <Button variant="primary" icon={RotateCcw} onClick={restoreNew}>Restore to Android phone</Button>
            </div>
          </motion.div>
        ) : (
          <motion.div key="run" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-4">
            {s.error && (
              <Callout tone="danger" icon={XCircle}>
                <b>Stopped.</b> <span className="selectable">{s.error}</span> Nothing on either phone was changed.
                <div className="mt-3 flex gap-2"><Button size="sm" icon={RotateCcw} onClick={start}>Try again</Button><Button size="sm" variant="ghost" onClick={onBack}>Back</Button></div>
              </Callout>
            )}
            {s.cancelled && <Callout tone="warn" icon={AlertTriangle}>Cancelled. Nothing on either phone was changed.</Callout>}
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
