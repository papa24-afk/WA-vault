import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Usb, Smartphone, RefreshCw, Hand, AlertTriangle, CheckCircle2, Images, CircleDashed, Database, ChevronLeft,
  Play, FileLock2, FolderOpen, Clock, Contact, X, Wifi,
} from "lucide-react";
import KeyInput from "../../components/KeyInput";
import WirelessConnect from "../../components/WirelessConnect";
import { Badge, Button, Callout, Group, PageHeader, Row, Segmented, Switch, stagger, Mono } from "../../components/ui";
import { api, isTauri, pickDevice, pickFile, pickFolder, type AndroidDevice, type BackupOptions } from "../../lib/engine";
import type { Settings } from "../../lib/settings";
import { cleanKey, cx, fmtAge, fmtBytes } from "../../lib/format";

type Conn = "idle" | "scanning" | "waiting" | "unauthorized" | "ready" | "error";

const DEMO: { devices: AndroidDevice[] } = {
  devices: [{
    serial: "R5CT30XXXXX", state: "device", manufacturer: "samsung", model: "Galaxy S23", android: "15",
    variants: [
      { id: "whatsapp", root: "", backup: { name: "msgstore.db.crypt15", size: 284_000_000, crypt: 15, ageHours: 3.4 } },
      { id: "business", root: "", backup: null },
    ],
  }],
};

export default function AndroidSetup({ settings, onBack, onStart }: {
  settings: Settings; onBack: () => void; onStart: (o: BackupOptions) => void;
}) {
  const [key, setKey] = useState("");
  const [source, setSource] = useState<"phone" | "files">("phone");
  const [conn, setConn] = useState<Conn>("idle");
  const [error, setError] = useState("");
  const [devices, setDevices] = useState<AndroidDevice[]>([]);
  const [serial, setSerial] = useState<string | null>(null);
  const [variant, setVariant] = useState<"whatsapp" | "business">("whatsapp");
  const [localBackup, setLocalBackup] = useState("");
  const [localMedia, setLocalMedia] = useState("");
  const [media, setMedia] = useState(settings.includeMedia);
  const [statuses, setStatuses] = useState(settings.includeStatuses);
  const [keepDb, setKeepDb] = useState(settings.keepDb);
  const [vcf, setVcf] = useState("");
  const poll = useRef<number | undefined>(undefined);

  const scan = async (quiet = false, want = serial) => {
    if (!quiet) setConn("scanning");
    try {
      const res = isTauri ? await api.detect() : await new Promise<typeof DEMO>((r) => setTimeout(() => r(DEMO), 1200));
      const ready = res.devices.filter((d) => d.state === "device");
      setDevices(ready);
      if (ready.length) {
        const pick = pickDevice(ready, want)!;
        setSerial(pick.serial);
        const v = pick.variants?.find((x) => x.backup) ?? pick.variants?.[0];
        if (v) setVariant(v.id);
        setConn("ready");
      } else setConn(res.devices.some((d) => d.state === "unauthorized") ? "unauthorized" : "waiting");
      setError("");
    } catch (e) {
      setConn("error");
      setError(String(e));
    }
  };

  // While the user is busy with their phone, keep checking quietly.
  useEffect(() => {
    window.clearInterval(poll.current);
    if (conn === "waiting" || conn === "unauthorized") poll.current = window.setInterval(() => scan(true), 2500);
    return () => window.clearInterval(poll.current);
  }, [conn]);

  const device = devices.find((d) => d.serial === serial);
  const v = device?.variants?.find((x) => x.id === variant);
  const backup = v?.backup ?? null;
  const plainDb = source === "files" && !!localBackup && !/\.crypt\d+$/i.test(localBackup);
  const keyOk = plainDb || cleanKey(key).length === 64;
  const sourceOk = source === "phone" ? !!backup && backup.crypt === 15 && backup.keyType !== "password" : !!localBackup;
  const ready = keyOk && sourceOk && !!settings.outDir;
  const blocker = !keyOk ? "Enter all 64 digits of your key" : !sourceOk ? (source === "phone" ? "Connect your phone" : "Choose a backup file") : "";

  const start = () => onStart({
    platform: "android", secret: cleanKey(key), outDir: settings.outDir, variant, engine: settings.engine,
    includeMedia: source === "phone" && media, includeStatuses: statuses, keepDb,
    serial: source === "phone" ? serial : null,
    localBackup: source === "files" ? localBackup : null, localMedia: source === "files" ? localMedia : null,
    contactsVcf: vcf || null,
  });
  const pickVcf = async () => {
    const p = isTauri ? await pickFile([{ name: "Contacts", extensions: ["vcf", "vcard"] }]) : "C:\\Users\\you\\Downloads\\contacts.vcf";
    if (p) setVcf(p);
  };

  return (
    <div>
      <PageHeader title="Set up your Android backup"
        subtitle={<>WA-Vault decrypts the backup with your key <em className="not-italic text-fg">before</em> copying media, so a wrong key is caught in seconds.</>}
        right={<Segmented layoutId="and-src" value={source} onChange={setSource} options={[{ value: "phone", label: "From phone" }, { value: "files", label: "From PC files" }]} />} />

      <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] gap-5">
        <motion.div {...stagger(0)}><KeyInput value={key} onChange={setKey} /></motion.div>

        <motion.div {...stagger(1)} className="surface flex min-h-[262px] flex-col rounded-2xl p-5">
          <AnimatePresence mode="wait" initial={false}>
            {source === "phone" ? (
              <motion.div key="phone" className="flex flex-1 flex-col" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
                <PhonePanel conn={conn} error={error} device={device} devices={devices} variant={variant}
                  onVariant={setVariant} onSerial={setSerial} onScan={() => scan()} onWireless={(s) => scan(false, s)} />
              </motion.div>
            ) : (
              <motion.div key="files" className="flex flex-1 flex-col gap-3" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
                <div className="text-[14px] font-semibold">Files on this PC</div>
                <PathPick label="Backup file" icon={FileLock2} value={localBackup} placeholder="msgstore.db.crypt15"
                  onPick={async () => { const p = isTauri ? await pickFile([{ name: "WhatsApp backup", extensions: ["crypt15", "db"] }]) : "C:\\Backups\\msgstore.db.crypt15"; if (p) setLocalBackup(p); }} />
                <PathPick label="WhatsApp folder (optional)" icon={FolderOpen} value={localMedia} placeholder="The folder that contains Media/"
                  onPick={async () => { const p = isTauri ? await pickFolder("Select the WhatsApp folder") : "C:\\Backups\\WhatsApp"; if (p) setLocalMedia(p); }} />
                {plainDb && <Callout tone="info">This is an already-decrypted database, so no key is needed.</Callout>}
              </motion.div>
            )}
          </AnimatePresence>
        </motion.div>
      </div>

      <motion.div {...stagger(2)} className="mt-6 grid grid-cols-2 gap-5">
        <Group title="Include">
          <Row icon={Images} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Photos, videos & voice notes"
            detail={source === "files" ? "Uses the WhatsApp folder you picked" : device?.wireless ? "Copied over Wi-Fi; a USB cable is faster for large libraries" : "Copied over USB; can take a while"}>
            <Switch checked={source === "phone" ? media : !!localMedia} disabled={source === "files"} onChange={setMedia} label="Include media" />
          </Row>
          <Row icon={CircleDashed} tint="linear-gradient(180deg,#5ec9d9,#2a95a8)" title="Saved statuses" detail="The .Statuses folder">
            <Switch checked={statuses} onChange={setStatuses} disabled={source === "files" || !media} label="Include statuses" />
          </Row>
          <Row icon={Contact} tint="linear-gradient(180deg,#f7b955,#d9862a)" title="Contact names"
            detail={vcf
              ? <span className="block truncate font-mono text-[11.5px]" title={vcf}>{vcf.split(/[\\/]/).pop()}</span>
              : "Optional: a .vcf exported from your phone's Contacts app"}>
            {vcf
              ? <button onClick={() => setVcf("")} aria-label="Remove contacts file" className="grid size-7 place-items-center rounded-lg text-fg-3 hover:bg-white/5 hover:text-fg-2 cursor-pointer"><X className="size-4" /></button>
              : <Button size="sm" onClick={pickVcf}>Add .vcf</Button>}
          </Row>
        </Group>
        <Group title="After export">
          <Row icon={Database} tint="linear-gradient(180deg,#8e8e96,#5c5c64)" title="Keep decrypted database" detail="Saves msgstore.db next to the archive">
            <Switch checked={keepDb} onChange={setKeepDb} label="Keep database" />
          </Row>
          <Row title={<span className="text-fg-2">Saving to</span>} detail={<span className="block truncate font-mono text-[11.5px]" title={settings.outDir}>{settings.outDir || "—"}</span>} />
        </Group>
      </motion.div>

      <div className="mt-8 flex items-center justify-between">
        <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Setup guide</Button>
        <div className="flex items-center gap-4">
          {blocker && <span className="text-[12.5px] text-fg-3">{blocker}</span>}
          <Button variant="primary" size="lg" icon={Play} disabled={!ready} onClick={start} className="min-w-44">Start backup</Button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ phone panel */
function PhonePanel({ conn, error, device, devices, variant, onVariant, onSerial, onScan, onWireless }: {
  conn: Conn; error: string; device?: AndroidDevice; devices: AndroidDevice[]; variant: "whatsapp" | "business";
  onVariant: (v: "whatsapp" | "business") => void; onSerial: (s: string) => void; onScan: () => void;
  onWireless: (serial: string) => void;
}) {
  const [via, setVia] = useState<"usb" | "wifi">("usb");
  const v = device?.variants?.find((x) => x.id === variant);
  const backup = v?.backup;
  const stale = (backup?.ageHours ?? 0) > 24;

  if (conn !== "ready" || !device) {
    const copy: Record<Exclude<Conn, "ready">, { title: string; text: string }> = {
      idle: { title: "Connect your phone", text: "Plug it in with a data cable and make sure USB debugging is on." },
      scanning: { title: "Looking for your phone…", text: "Starting ADB and checking for devices." },
      waiting: { title: "No phone found yet", text: "Plug it in and unlock it. WA-Vault keeps checking automatically." },
      unauthorized: { title: "Check your phone", text: "Tap Allow on the “Allow USB debugging?” prompt. Tick “Always allow from this computer”." },
      error: { title: "Couldn't talk to ADB", text: error },
    };
    const c = copy[conn as Exclude<Conn, "ready">];
    const picker = (
      <div className="mb-4 self-center">
        <Segmented layoutId="conn-via" value={via} onChange={setVia} options={[{ value: "usb", label: "USB cable" }, { value: "wifi", label: "Wi-Fi" }]} />
      </div>
    );
    if (via === "wifi" && conn !== "scanning") {
      return <div className="flex flex-1 flex-col">{picker}<WirelessConnect onConnected={onWireless} /></div>;
    }
    return (
      <div className="flex flex-1 flex-col">
        {picker}
        <div className="flex flex-1 flex-col items-center justify-center text-center">
          <div className="relative mb-4 grid size-14 place-items-center">
            {(conn === "waiting" || conn === "unauthorized" || conn === "scanning") && (
              <motion.span className={cx("absolute inset-0 rounded-full", conn === "unauthorized" ? "bg-warn/25" : "bg-accent/20")}
                animate={{ scale: [1, 1.7], opacity: [0.6, 0] }} transition={{ duration: 1.8, repeat: Infinity, ease: "easeOut" }} />
            )}
            <span className={cx("relative grid size-14 place-items-center rounded-full shadow-[inset_0_0_0_1px_var(--color-line-strong)]",
              conn === "unauthorized" ? "bg-warn/10 text-warn" : conn === "error" ? "bg-danger/10 text-danger" : "bg-raised text-fg-2")}>
              {conn === "unauthorized" ? <Hand className="size-6" /> : conn === "error" ? <AlertTriangle className="size-6" /> : <Usb className="size-6" />}
            </span>
          </div>
          <div className="text-[14px] font-semibold">{c.title}</div>
          <p className="selectable mt-1 max-w-[290px] text-[12.5px] leading-relaxed text-fg-3">{c.text}</p>
        </div>
        <Button variant={conn === "idle" ? "primary" : "secondary"} size="lg" className="mt-4 w-full"
          icon={conn === "idle" ? Usb : RefreshCw} loading={conn === "scanning"} onClick={onScan}>
          {conn === "scanning" ? "Connecting…" : conn === "idle" ? "Connect via USB" : "Try again"}
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col">
      <div className="flex items-center gap-3">
        <span className="grid size-10 place-items-center rounded-xl bg-android/10 text-android shadow-[inset_0_0_0_1px_rgb(61_220_132/0.25)]">
          <Smartphone className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[14px] font-semibold capitalize">{[device.manufacturer, device.model].filter(Boolean).join(" ")}</div>
          <div className="truncate text-[12px] text-fg-3" title={device.serial}>Android {device.android} · <span className="font-mono">{device.serial}</span></div>
        </div>
        <Badge tone="accent">{device.wireless ? <Wifi className="size-3" /> : <Usb className="size-3" />}Connected</Badge>
      </div>

      {devices.length > 1 && (
        <select value={device.serial} onChange={(e) => onSerial(e.target.value)}
          className="mt-3 h-8 rounded-lg bg-raised px-2 text-[12.5px] shadow-[inset_0_0_0_1px_var(--color-line-strong)]">
          {devices.map((d) => <option key={d.serial} value={d.serial}>{d.model || d.serial}{d.wireless ? " (Wi-Fi)" : ""}</option>)}
        </select>
      )}

      {(device.variants?.length ?? 0) > 1 && (
        <div className="mt-4">
          <Segmented layoutId="variant" value={variant} onChange={onVariant}
            options={device.variants!.map((x) => ({ value: x.id, label: x.id === "business" ? "WhatsApp Business" : "WhatsApp" }))} />
        </div>
      )}

      <div className="mt-4 flex-1">
        {backup ? (
          <div className="rounded-xl bg-black/25 p-3.5 shadow-[inset_0_0_0_1px_var(--color-line)]">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-2 text-[12.5px] font-medium"><CheckCircle2 className="size-4 text-accent" />Backup found</span>
              <Badge tone={stale ? "warn" : "neutral"}><Clock className="size-3" />{fmtAge(backup.ageHours)}</Badge>
            </div>
            <div className="mt-2.5 grid grid-cols-[1fr_auto_auto] gap-4 text-[12px]">
              <div className="min-w-0"><div className="text-fg-4">File</div><div className="truncate font-mono text-[11.5px] text-fg-2" title={backup.name}>{backup.name}</div></div>
              <div><div className="text-fg-4">Size</div><div className="text-fg-2">{fmtBytes(backup.size)}</div></div>
              <div><div className="text-fg-4">Format</div><div className="text-fg-2">crypt{backup.crypt}</div></div>
            </div>
          </div>
        ) : (
          <Callout tone="warn" icon={AlertTriangle}>
            No backup on the phone yet. In WhatsApp: <b>Settings → Chats → Chat backup → End-to-end encrypted backup</b>, choose
            the <b>64-digit key</b>, then tap <b>Back up</b>.
          </Callout>
        )}
        {backup && stale && <div className="mt-3"><Callout tone="warn" icon={AlertTriangle}>Older than a day. Tap <b>Back up</b> in WhatsApp first to include recent messages.</Callout></div>}
        {backup && backup.keyType === "password" && <div className="mt-3"><Callout tone="danger" icon={AlertTriangle}>This backup is protected with a <b>password</b>, whose key is held on WhatsApp's servers and can't be used offline. In WhatsApp, turn end-to-end encrypted backup off and on again, choose <b>“Use 64-digit encryption key instead”</b>, then tap <b>Back up</b>.</Callout></div>}
        {backup && backup.crypt !== 15 && <div className="mt-3"><Callout tone="danger" icon={AlertTriangle}>This is a <Mono>crypt{backup.crypt}</Mono> backup, which can only be opened with root. Switch to a 64-digit-key backup.</Callout></div>}
      </div>
      <button onClick={onScan} className="mt-3 self-start text-[12px] font-medium text-fg-3 hover:text-fg-2 cursor-pointer">
        <span className="inline-flex items-center gap-1.5"><RefreshCw className="size-3" />Rescan</span>
      </button>
    </div>
  );
}

function PathPick({ label, icon: I, value, placeholder, onPick }: { label: string; icon: typeof FolderOpen; value: string; placeholder: string; onPick: () => void }) {
  return (
    <div>
      <div className="mb-1.5 text-[12px] font-medium text-fg-3">{label}</div>
      <button onClick={onPick} className="group flex h-10 w-full items-center gap-2.5 rounded-[10px] bg-black/25 px-3 text-left shadow-[inset_0_0_0_1px_var(--color-line)] transition-shadow hover:shadow-[inset_0_0_0_1px_var(--color-line-strong)] cursor-pointer">
        <I className="size-4 shrink-0 text-fg-3 group-hover:text-fg-2" />
        <span className={cx("min-w-0 flex-1 truncate", value ? "font-mono text-[11.5px] text-fg" : "text-[12.5px] text-fg-4")} title={value}>{value || placeholder}</span>
        <span className="text-[12px] font-medium text-accent">Browse</span>
      </button>
    </div>
  );
}

export { PathPick };
