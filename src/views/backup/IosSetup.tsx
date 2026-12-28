import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  FolderDown, Smartphone, Lock, LockOpen, ChevronLeft, Play, Images, Database, RefreshCw, Check, AlertTriangle, RotateCcw, Contact,
} from "lucide-react";
import { Badge, Button, Callout, Group, More, PageHeader, PasswordField, Row, Segmented, Spinner, Switch, stagger } from "../../components/ui";
import { IphoneCard, useIphoneFinder } from "../../components/IphoneFinder";
import { api, isTauri, pickFolder, type BackupOptions, type IosBackupInfo } from "../../lib/engine";
import type { Settings } from "../../lib/settings";
import { cx, fmtBytes, fmtDate } from "../../lib/format";

const DEMO: IosBackupInfo[] = [
  { path: "C:\\Users\\you\\Apple\\MobileSync\\Backup\\00008110-001A2B3C4D5E", deviceName: "Kwame's iPhone", product: "iPhone15,2", iosVersion: "18.1", encrypted: true, lastBackup: Date.now() / 1000 - 7200, size: 41.2e9 },
  { path: "C:\\Users\\you\\Apple\\MobileSync\\Backup\\00008030-000F9E8D7C6B", deviceName: "Old iPhone", product: "iPhone12,1", iosVersion: "17.6", encrypted: false, lastBackup: Date.now() / 1000 - 86400 * 40 },
];

type Source = "iphone" | "pc";

export default function IosSetup({ settings, onBack, onStart }: { settings: Settings; onBack: () => void; onStart: (o: BackupOptions) => void }) {
  const [src, setSrc] = useState<Source>("iphone");
  const finder = useIphoneFinder();
  const phone = finder.phone;
  const [backups, setBackups] = useState<IosBackupInfo[]>([]);
  const [scanning, setScanning] = useState(true);
  const [selected, setSelected] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [dropError, setDropError] = useState("");
  const [password, setPassword] = useState("");
  const [media, setMedia] = useState(settings.includeMedia);
  const [keepDb, setKeepDb] = useState(settings.keepDb);
  const [keepCopy, setKeepCopy] = useState(true);
  // The iPhone's own contacts (names and numbers), so a move to a new phone brings them along.
  const [contacts, setContacts] = useState(true);

  const scan = async (extra?: string) => {
    setScanning(true);
    try {
      const found = isTauri ? (await api.scanIos(extra)).backups : await new Promise<IosBackupInfo[]>((r) => setTimeout(() => r(DEMO), 700));
      setBackups((prev) => {
        const all = [...found, ...prev.filter((p) => !found.some((f) => f.path === p.path))];
        return all.sort((a, b) => b.lastBackup - a.lastBackup);
      });
      if (extra) {
        const hit = found.find((f) => f.path.toLowerCase().startsWith(extra.toLowerCase()));
        if (hit) { setSelected(hit.path); setDropError(""); } else setDropError("That folder doesn't contain an iPhone backup (no Manifest.db).");
      } else if (found[0]) setSelected((s) => s ?? found[0].path);
    } catch (e) {
      setDropError(String(e));
    } finally {
      setScanning(false);
    }
  };

  useEffect(() => { scan(); }, []);

  // Native file drop (Tauri delivers real paths; HTML5 drop can't). Dropping a folder means "use this backup".
  useEffect(() => {
    if (!isTauri) return;
    let off: (() => void) | undefined;
    (async () => {
      const { getCurrentWebview } = await import("@tauri-apps/api/webview");
      off = await getCurrentWebview().onDragDropEvent((e) => {
        const p = e.payload;
        if (p.type === "enter" || p.type === "over") setDragging(true);
        else if (p.type === "leave") setDragging(false);
        else if (p.type === "drop") { setDragging(false); if (p.paths[0]) { setSrc("pc"); scan(p.paths[0]); } }
      });
    })();
    return () => off?.();
  }, []);

  const live = src === "iphone";
  const chosen = backups.find((b) => b.path === selected);
  const hasWa = phone?.whatsapp;
  const needsPw = live ? !!phone?.encrypted : !!chosen?.encrypted;
  const picked = live ? !!phone : !!chosen;
  const blocker = live
    ? !phone ? "Find the iPhone" : hasWa === false ? "WhatsApp isn't on this iPhone" : needsPw && !password ? "Enter the backup password" : ""
    : !chosen ? "Choose a backup" : needsPw && !password ? "Enter the backup password" : "";
  const ready = !blocker && !!settings.outDir;

  const start = () => onStart({
    platform: "ios", secret: needsPw ? password : "", outDir: settings.outDir, variant: "whatsapp", engine: settings.engine,
    includeMedia: media, includeStatuses: false, keepDb, keepIosBackup: keepCopy, includeContacts: contacts,
    ...(live ? { fromIphone: true, udid: phone!.udid, iosBackup: null } : { iosBackup: chosen!.path }),
  });

  return (
    <div>
      <PageHeader title="Set up your iPhone backup"
        subtitle={live ? "WA-Vault backs up the iPhone to this PC and reads WhatsApp from it. The iPhone isn't changed."
          : "Use a backup already on this PC, made by iTunes, Apple Devices or WA-Vault."} />

      <div className="mb-5">
        <Segmented layoutId="ios-src" value={src} onChange={setSrc}
          options={[{ value: "iphone", label: "Connected iPhone" }, { value: "pc", label: "Backup on this PC" }]} />
      </div>

      <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] gap-5">
        {live ? (
          <div className="space-y-4">
            <motion.div {...stagger(0)} className="space-y-4">
              <IphoneCard finder={finder}
                idle="Plug in the iPhone, unlock it and tap Trust."
                badges={(p) => (
                  <Badge tone={p.whatsapp === false ? "danger" : p.whatsapp ? "accent" : "neutral"}>
                    {p.whatsapp === false ? "WhatsApp not installed" : p.whatsapp ? "WhatsApp" : "WhatsApp: unknown"}
                  </Badge>
                )} />
            </motion.div>
            <motion.div {...stagger(1)} className="space-y-1.5 px-1">
              <p className="text-[12.5px] text-fg-3">Keep it connected and unlocked. The first backup can take 10–30 minutes.</p>
              <More>
                It's the same full backup Apple Devices' <b>Back Up Now</b> makes; Apple Devices doesn't need to be open. WA-Vault then reads
                WhatsApp from it. If this PC is short on space, WA-Vault warns you before it starts.
              </More>
            </motion.div>
          </div>
        ) : (
        <div className="space-y-4">
          <motion.div {...stagger(0)}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); if (!isTauri) scan(DEMO[0].path); }}
            className={cx("relative overflow-hidden rounded-2xl transition-all duration-300", dragging ? "bg-accent/[0.06]" : "bg-white/[0.015]")}>
            <svg className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden>
              <rect x="1" y="1" rx="15" fill="none" style={{ width: "calc(100% - 2px)", height: "calc(100% - 2px)" }}
                stroke={dragging ? "rgb(47 210 122 / 0.8)" : "rgb(255 255 255 / 0.14)"} strokeWidth="1.5" strokeDasharray="7 7"
                className={dragging ? "[animation:dash_0.6s_linear_infinite]" : ""} />
            </svg>
            <style>{`@keyframes dash{to{stroke-dashoffset:-14}}`}</style>
            <div className="flex flex-col items-center px-6 py-8 text-center">
              <motion.span animate={dragging ? { y: -4, scale: 1.08 } : { y: 0, scale: 1 }} transition={{ type: "spring", stiffness: 400, damping: 20 }}
                className={cx("grid size-12 place-items-center rounded-2xl shadow-[inset_0_0_0_1px_var(--color-line-strong)]", dragging ? "bg-accent/15 text-accent" : "bg-raised text-fg-2")}>
                <FolderDown className="size-[22px]" />
              </motion.span>
              <div className="mt-3 text-[14px] font-semibold">{dragging ? "Drop to use this backup" : "Drop a backup folder here"}</div>
              <p className="mt-1 text-[12.5px] text-fg-3">The folder that contains <span className="font-mono text-fg-2">Manifest.db</span></p>
              <Button size="sm" className="mt-4" onClick={async () => { const p = isTauri ? await pickFolder("Select an iPhone backup folder") : DEMO[1].path; if (p) scan(p); }}>
                Browse…
              </Button>
              {dropError && <p className="mt-3 text-[12px] text-[#ff8c89]">{dropError}</p>}
            </div>
          </motion.div>

          <motion.div {...stagger(1)}>
            <div className="mb-2 flex items-center justify-between px-1">
              <h3 className="text-[12px] font-medium text-fg-3">Found on this PC</h3>
              <button onClick={() => scan()} className="flex items-center gap-1.5 text-[12px] text-fg-3 hover:text-fg-2 cursor-pointer">
                {scanning ? <Spinner className="size-3" /> : <RefreshCw className="size-3" />}Rescan
              </button>
            </div>
            <div className="surface divide-y divide-line overflow-hidden rounded-xl">
              {backups.length === 0 && !scanning && (
                <div className="px-4 py-5 text-[12.5px] leading-relaxed text-fg-3">
                  None found. Use <b className="text-fg-2">Connected iPhone</b> above, or drop a folder.
                </div>
              )}
              {backups.length === 0 && scanning && <div className="flex items-center gap-2 px-4 py-5 text-[12.5px] text-fg-3"><Spinner className="size-3.5" />Searching…</div>}
              {backups.map((b) => {
                const on = b.path === selected;
                return (
                  <button key={b.path} onClick={() => setSelected(b.path)}
                    className={cx("flex w-full items-center gap-3 px-3.5 py-3 text-left transition-colors cursor-pointer", on ? "bg-white/[0.045]" : "hover:bg-white/[0.02]")}>
                    <span className="grid size-9 place-items-center rounded-[10px] bg-white/[0.06] text-fg-2"><Smartphone className="size-[17px]" /></span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 text-[13px] font-medium">{b.deviceName}
                        {b.encrypted ? <Lock className="size-3 text-fg-3" /> : <LockOpen className="size-3 text-fg-4" />}</div>
                      <div className="truncate text-[11.5px] text-fg-3">iOS {b.iosVersion || "?"} · {fmtDate(b.lastBackup)}</div>
                    </div>
                    <span className={cx("grid size-5 place-items-center rounded-full transition-all", on ? "bg-accent text-[#04130a]" : "shadow-[inset_0_0_0_1.5px_var(--color-line-strong)]")}>
                      {on && <Check className="size-3" strokeWidth={3.2} />}
                    </span>
                  </button>
                );
              })}
            </div>
          </motion.div>
        </div>
        )}

        <div className="space-y-4">
          <AnimatePresence initial={false}>
            {picked && needsPw && (
              <motion.div key="pw" {...stagger(2)} exit={{ opacity: 0 }}>
                <PasswordField value={password} onChange={setPassword} />
              </motion.div>
            )}
          </AnimatePresence>

          <motion.div {...stagger(3)}>
            <Group title="Include">
              <Row icon={Images} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Photos, videos & voice notes">
                <Switch checked={media} onChange={setMedia} label="Include media" />
              </Row>
              <Row icon={Contact} tint="linear-gradient(180deg,#f7b955,#d9862a)" title="Contacts" detail="Names and numbers, so a new phone gets them too">
                <Switch checked={contacts} onChange={setContacts} label="Include contacts" />
              </Row>
              <Row icon={Database} tint="linear-gradient(180deg,#8e8e96,#5c5c64)" title="Keep the WhatsApp database" detail="ChatStorage.sqlite, next to the archive">
                <Switch checked={keepDb} onChange={setKeepDb} label="Keep database" />
              </Row>
              <Row icon={RotateCcw} tint="linear-gradient(180deg,#34d77f,#16a058)" title="Keep a restorable copy"
                detail={`To restore the iPhone from it later${!live && chosen?.size ? ` (${fmtBytes(chosen.size)})` : ""}`}>
                <Switch checked={keepCopy} onChange={setKeepCopy} label="Keep restorable copy" />
              </Row>
            </Group>
          </motion.div>
          {!live && chosen && (Date.now() / 1000 - chosen.lastBackup) > 86400 * 7 && (
            <Callout tone="warn" icon={AlertTriangle}>
              This backup is from {fmtDate(chosen.lastBackup)}. Use <b>Connected iPhone</b> for recent chats.
            </Callout>
          )}
        </div>
      </div>

      <div className="mt-8 flex items-center justify-between">
        <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Setup guide</Button>
        <div className="flex items-center gap-4">
          {blocker && <span className="text-[12.5px] text-fg-3">{blocker}</span>}
          <Button variant="primary" size="lg" icon={Play} disabled={!ready} className="min-w-44" onClick={start}>
            {live ? "Back up and start" : "Start backup"}
          </Button>
        </div>
      </div>
    </div>
  );
}
