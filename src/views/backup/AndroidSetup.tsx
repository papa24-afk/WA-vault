import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Usb, Smartphone, RefreshCw, AlertTriangle, CheckCircle2, Images, CircleDashed, Database, ChevronLeft,
  Play, FileLock2, FolderOpen, Clock, Contact, X, Wifi,
} from "lucide-react";
import KeyInput from "../../components/KeyInput";
import ConnectPhone from "../../components/ConnectPhone";
import { Badge, Button, Callout, Group, PageHeader, Row, Segmented, Spinner, Switch, stagger, Mono } from "../../components/ui";
import { isTauri, pickFile, pickFolder, type BackupOptions } from "../../lib/engine";
import { isStale, phoneName, usable, usePhoneWatch, type PhoneWatch } from "../../lib/phone";
import type { Settings } from "../../lib/settings";
import { cleanKey, cx, fmtAge, fmtBytes } from "../../lib/format";

export default function AndroidSetup({ settings, onBack, onStart }: {
  settings: Settings; onBack: () => void; onStart: (o: BackupOptions) => void;
}) {
  const [key, setKey] = useState("");
  const [source, setSource] = useState<"phone" | "files">("phone");
  const [localBackup, setLocalBackup] = useState("");
  const [localMedia, setLocalMedia] = useState("");
  const [media, setMedia] = useState(settings.includeMedia);
  const [statuses, setStatuses] = useState(settings.includeStatuses);
  const [keepDb, setKeepDb] = useState(settings.keepDb);
  const [vcf, setVcf] = useState("");
  // The phone's own contacts (names and numbers), so a move or a restore onto a new phone brings them along.
  const [contacts, setContacts] = useState(true);
  const phone = usePhoneWatch(source === "phone");
  const { device, backup } = phone;

  const plainDb = source === "files" && !!localBackup && !/\.crypt\d+$/i.test(localBackup);
  const keyOk = plainDb || cleanKey(key).length === 64;
  const sourceOk = source === "phone" ? usable(backup) : !!localBackup;
  const ready = keyOk && sourceOk && !!settings.outDir;
  const blocker = !keyOk ? "Enter all 64 digits of your key" : !sourceOk ? (source === "files" ? "Choose a backup file" : device ? "This phone needs a 64-digit-key backup" : "Connect your phone") : "";

  const start = () => onStart({
    platform: "android", secret: cleanKey(key), outDir: settings.outDir, variant: phone.variant?.id ?? "whatsapp", engine: settings.engine,
    includeMedia: source === "phone" && media, includeStatuses: statuses, keepDb,
    serial: source === "phone" ? device?.serial : null,
    localBackup: source === "files" ? localBackup : null, localMedia: source === "files" ? localMedia : null,
    contactsVcf: source === "files" ? vcf || null : null, includeContacts: source === "phone" && contacts,
  });
  const pickVcf = async () => {
    const p = isTauri ? await pickFile([{ name: "Contacts", extensions: ["vcf", "vcard"] }]) : "C:\\Users\\you\\Downloads\\contacts.vcf";
    if (p) setVcf(p);
  };

  return (
    <div>
      <PageHeader title="Set up your Android backup"
        subtitle="Enter your 64-digit key and connect the phone."
        right={<Segmented layoutId="and-src" value={source} onChange={setSource} options={[{ value: "phone", label: "From phone" }, { value: "files", label: "From PC files" }]} />} />

      <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] gap-5">
        <motion.div {...stagger(0)}><KeyInput value={key} onChange={setKey} /></motion.div>

        <motion.div {...stagger(1)} className="surface flex min-h-[262px] flex-col rounded-2xl p-5">
          <AnimatePresence mode="wait" initial={false}>
            {source === "phone" ? (
              <motion.div key="phone" className="flex flex-1 flex-col" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
                <PhonePanel phone={phone} />
              </motion.div>
            ) : (
              <motion.div key="files" className="flex flex-1 flex-col gap-3" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
                <div className="text-[14px] font-semibold">Files on this PC</div>
                <PathPick label="Backup file" icon={FileLock2} value={localBackup} placeholder="msgstore.db.crypt15"
                  onPick={async () => { const p = isTauri ? await pickFile([{ name: "WhatsApp backup", extensions: ["crypt15", "db"] }]) : "C:\\Backups\\msgstore.db.crypt15"; if (p) setLocalBackup(p); }} />
                <PathPick label="WhatsApp folder (optional)" icon={FolderOpen} value={localMedia} placeholder="The folder that contains Media/"
                  onPick={async () => { const p = isTauri ? await pickFolder("Select the WhatsApp folder") : "C:\\Backups\\WhatsApp"; if (p) setLocalMedia(p); }} />
                {plainDb && <Callout tone="info">Already decrypted, so no key is needed.</Callout>}
              </motion.div>
            )}
          </AnimatePresence>
        </motion.div>
      </div>

      <motion.div {...stagger(2)} className="mt-6 grid grid-cols-2 gap-5">
        <Group title="Include">
          <Row icon={Images} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Photos, videos & voice notes"
            detail={source === "files" ? "From the WhatsApp folder you picked" : device?.wireless ? "Over Wi-Fi; a cable is faster" : "Can take a while"}>
            <Switch checked={source === "phone" ? media : !!localMedia} disabled={source === "files"} onChange={setMedia} label="Include media" />
          </Row>
          <Row icon={CircleDashed} tint="linear-gradient(180deg,#5ec9d9,#2a95a8)" title="Saved statuses" detail="The .Statuses folder">
            <Switch checked={statuses} onChange={setStatuses} disabled={source === "files" || !media} label="Include statuses" />
          </Row>
          {source === "phone" ? (
            <Row icon={Contact} tint="linear-gradient(180deg,#f7b955,#d9862a)" title="Contacts"
              detail="Names and numbers, so a new phone gets them too">
              <Switch checked={contacts} onChange={setContacts} label="Include contacts" />
            </Row>
          ) : (
            <Row icon={Contact} tint="linear-gradient(180deg,#f7b955,#d9862a)" title="Contact names"
              detail={vcf
                ? <span className="block truncate font-mono text-[11.5px]" title={vcf}>{vcf.split(/[\\/]/).pop()}</span>
                : "Optional .vcf from your Contacts app"}>
              {vcf
                ? <button onClick={() => setVcf("")} aria-label="Remove contacts file" className="grid size-7 place-items-center rounded-lg text-fg-3 hover:bg-white/5 hover:text-fg-2 cursor-pointer"><X className="size-4" /></button>
                : <Button size="sm" onClick={pickVcf}>Add .vcf</Button>}
            </Row>
          )}
        </Group>
        <Group title="After export">
          <Row icon={Database} tint="linear-gradient(180deg,#8e8e96,#5c5c64)" title="Keep the WhatsApp database" detail="msgstore.db, next to the archive">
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
function PhonePanel({ phone }: { phone: PhoneWatch }) {
  const { device, devices, backup, variant } = phone;
  if (!device) return <ConnectPhone phone={phone} layoutId="conn-via" />;
  const stale = isStale(backup);

  return (
    <div className="flex flex-1 flex-col">
      <div className="flex items-center gap-3">
        <span className="grid size-10 place-items-center rounded-xl bg-android/10 text-android shadow-[inset_0_0_0_1px_rgb(61_220_132/0.25)]">
          <Smartphone className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[14px] font-semibold">{phoneName(device)}</div>
          <div className="truncate text-[12px] text-fg-3" title={device.serial}>Android {device.android} · <span className="font-mono">{device.serial}</span></div>
        </div>
        <Badge tone="accent">{device.wireless ? <Wifi className="size-3" /> : <Usb className="size-3" />}Connected</Badge>
      </div>

      {devices.length > 1 && (
        <select value={device.serial} onChange={(e) => phone.select(e.target.value)}
          className="mt-3 h-8 rounded-lg bg-raised px-2 text-[12.5px] shadow-[inset_0_0_0_1px_var(--color-line-strong)]">
          {devices.map((d) => <option key={d.serial} value={d.serial}>{d.model || d.serial}{d.wireless ? " (Wi-Fi)" : ""}</option>)}
        </select>
      )}

      {(device.variants?.length ?? 0) > 1 && (
        <div className="mt-4">
          <Segmented layoutId="variant" value={variant?.id ?? "whatsapp"} onChange={phone.selectVariant}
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
        ) : !variant ? (
          <Callout tone="warn" icon={AlertTriangle}>WhatsApp isn't on this phone, or it has never been opened.</Callout>
        ) : (
          <Callout tone="warn" icon={AlertTriangle}>
            No backup yet. In WhatsApp, turn on the end-to-end backup with the <b>64-digit key</b> and tap <b>Back up</b>.
          </Callout>
        )}
        {backup && stale && <div className="mt-3"><Callout tone="warn" icon={AlertTriangle}>Older than a day. Tap <b>Back up</b> in WhatsApp for recent messages.</Callout></div>}
        {backup && backup.keyType === "password" && <div className="mt-3"><Callout tone="danger" icon={AlertTriangle}>This backup uses a <b>password</b>, which only works online. In WhatsApp, switch the end-to-end backup to the <b>64-digit key</b>, then tap <b>Back up</b>.</Callout></div>}
        {backup && backup.crypt !== 15 && <div className="mt-3"><Callout tone="danger" icon={AlertTriangle}>This old <Mono>crypt{backup.crypt}</Mono> backup needs root. In WhatsApp, turn on the end-to-end backup with the <b>64-digit key</b>, then tap <b>Back up</b>.</Callout></div>}
      </div>
      {phone.watching
        ? <div className="mt-3 flex items-center gap-1.5 text-[12px] text-fg-3"><Spinner className="size-3" />Watching for a new backup</div>
        : <button onClick={() => phone.refresh()} className="mt-3 self-start text-[12px] font-medium text-fg-3 hover:text-fg-2 cursor-pointer">
            <span className="inline-flex items-center gap-1.5"><RefreshCw className="size-3" />Rescan</span>
          </button>}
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
