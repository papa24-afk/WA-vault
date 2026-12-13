import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  FolderDown, Smartphone, Lock, LockOpen, Eye, EyeOff, ChevronLeft, Play, Images, Database, RefreshCw, Check,
  AlertTriangle, Info, RotateCcw,
} from "lucide-react";
import { Badge, Button, Callout, Group, PageHeader, Row, Spinner, Switch, stagger } from "../../components/ui";
import { api, isTauri, pickFolder, type BackupOptions, type IosBackupInfo } from "../../lib/engine";
import type { Settings } from "../../lib/settings";
import { cx, fmtBytes, fmtDate } from "../../lib/format";

const DEMO: IosBackupInfo[] = [
  { path: "C:\\Users\\you\\Apple\\MobileSync\\Backup\\00008110-001A2B3C4D5E", deviceName: "Kwame's iPhone", product: "iPhone15,2", iosVersion: "18.1", encrypted: true, lastBackup: Date.now() / 1000 - 7200, size: 41.2e9 },
  { path: "C:\\Users\\you\\Apple\\MobileSync\\Backup\\00008030-000F9E8D7C6B", deviceName: "Old iPhone", product: "iPhone12,1", iosVersion: "17.6", encrypted: false, lastBackup: Date.now() / 1000 - 86400 * 40 },
];

export default function IosSetup({ settings, onBack, onStart }: { settings: Settings; onBack: () => void; onStart: (o: BackupOptions) => void }) {
  const [backups, setBackups] = useState<IosBackupInfo[]>([]);
  const [scanning, setScanning] = useState(true);
  const [selected, setSelected] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [dropError, setDropError] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [media, setMedia] = useState(settings.includeMedia);
  const [keepDb, setKeepDb] = useState(settings.keepDb);
  const [keepCopy, setKeepCopy] = useState(true);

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

  // Native file drop (Tauri delivers real paths; HTML5 drop can't).
  useEffect(() => {
    if (!isTauri) return;
    let off: (() => void) | undefined;
    (async () => {
      const { getCurrentWebview } = await import("@tauri-apps/api/webview");
      off = await getCurrentWebview().onDragDropEvent((e) => {
        const p = e.payload;
        if (p.type === "enter" || p.type === "over") setDragging(true);
        else if (p.type === "leave") setDragging(false);
        else if (p.type === "drop") { setDragging(false); if (p.paths[0]) scan(p.paths[0]); }
      });
    })();
    return () => off?.();
  }, []);

  const chosen = backups.find((b) => b.path === selected);
  const needsPw = !!chosen?.encrypted;
  const ready = !!chosen && (!needsPw || password.length > 0) && !!settings.outDir;
  const blocker = !chosen ? "Choose a backup" : needsPw && !password ? "Enter the backup password" : "";

  return (
    <div>
      <PageHeader title="Set up your iPhone backup"
        subtitle="Back up your iPhone to this PC with iTunes or the Apple Devices app, then point WA-Vault at it. Nothing is written back to the backup." />

      <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] gap-5">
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
                  No backups in the default iTunes / Apple Devices locations. Create one with <b className="text-fg-2">Back Up Now</b>, or drop a folder above.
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

        <div className="space-y-4">
          <motion.div {...stagger(2)} className="surface rounded-2xl p-5">
            <div className="flex items-center gap-3">
              <span className={cx("grid size-9 place-items-center rounded-[10px]", needsPw ? "bg-white/[0.06] text-fg-2" : "bg-white/[0.04] text-fg-4")}><Lock className="size-[17px]" /></span>
              <div>
                <div className="text-[14px] font-semibold">Backup password</div>
                <div className="text-[12px] text-fg-3">Set in iTunes when you chose “Encrypt local backup”</div>
              </div>
            </div>
            <AnimatePresence mode="wait" initial={false}>
              {!chosen || needsPw ? (
                <motion.div key="pw" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="mt-4">
                  <div className="relative">
                    <input type={show ? "text" : "password"} value={password} onChange={(e) => setPassword(e.target.value)} disabled={!chosen}
                      placeholder={chosen ? "Enter password" : "Choose a backup first"} autoComplete="off" spellCheck={false}
                      className="h-11 w-full rounded-[10px] bg-black/30 pl-3.5 pr-11 text-[14px] text-fg outline-none placeholder:text-fg-4 shadow-[inset_0_0_0_1px_var(--color-line)] transition-shadow focus:shadow-[inset_0_0_0_1px_rgb(47_210_122/0.5)] disabled:opacity-50" />
                    <button onClick={() => setShow(!show)} className="absolute right-1.5 top-1.5 grid size-8 place-items-center rounded-lg text-fg-3 hover:bg-white/[0.06] hover:text-fg cursor-pointer" aria-label="Toggle password visibility">
                      {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                    </button>
                  </div>
                  <p className="mt-2.5 text-[11.5px] leading-relaxed text-fg-3">Used once to unlock the backup keybag and kept only in memory. It is never saved.</p>
                </motion.div>
              ) : (
                <motion.div key="nopw" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="mt-4">
                  <Callout tone="info" icon={Info}>This backup isn't encrypted, so no password is needed. Encrypted backups keep more data, such as health info and saved passwords, but WhatsApp chats are included either way.</Callout>
                </motion.div>
              )}
            </AnimatePresence>
            {chosen && (
              <div className="mt-4 flex items-center gap-2 text-[12px] text-fg-3">
                <Badge tone={chosen.encrypted ? "accent" : "neutral"}>{chosen.encrypted ? "Encrypted" : "Not encrypted"}</Badge>
                <span className="truncate font-mono text-[11px]" title={chosen.path}>{chosen.path.split(/[\\/]/).pop()}</span>
              </div>
            )}
          </motion.div>

          <motion.div {...stagger(3)}>
            <Group title="Include">
              <Row icon={Images} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Photos, videos & voice notes" detail="Extracted from the backup">
                <Switch checked={media} onChange={setMedia} label="Include media" />
              </Row>
              <Row icon={Database} tint="linear-gradient(180deg,#8e8e96,#5c5c64)" title="Keep ChatStorage.sqlite" detail="Saved next to the archive">
                <Switch checked={keepDb} onChange={setKeepDb} label="Keep database" />
              </Row>
              <Row icon={RotateCcw} tint="linear-gradient(180deg,#34d77f,#16a058)" title="Keep a restorable copy"
                detail={`Copies the whole iPhone backup${chosen?.size ? ` (${fmtBytes(chosen.size)})` : ""} so you can restore it later. Apple Devices keeps only the latest one.`}>
                <Switch checked={keepCopy} onChange={setKeepCopy} label="Keep restorable copy" />
              </Row>
            </Group>
          </motion.div>
          {chosen && (Date.now() / 1000 - chosen.lastBackup) > 86400 * 7 && (
            <Callout tone="warn" icon={AlertTriangle}>This backup is from {fmtDate(chosen.lastBackup)}. Back up again for recent chats.</Callout>
          )}
        </div>
      </div>

      <div className="mt-8 flex items-center justify-between">
        <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Setup guide</Button>
        <div className="flex items-center gap-4">
          {blocker && <span className="text-[12.5px] text-fg-3">{blocker}</span>}
          <Button variant="primary" size="lg" icon={Play} disabled={!ready} className="min-w-44"
            onClick={() => onStart({
              platform: "ios", secret: password, outDir: settings.outDir, variant: "whatsapp", engine: settings.engine,
              includeMedia: media, includeStatuses: false, keepDb, iosBackup: chosen!.path, keepIosBackup: keepCopy,
            })}>
            Start backup
          </Button>
        </div>
      </div>
    </div>
  );
}
