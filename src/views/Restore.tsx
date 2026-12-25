import { useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ChevronLeft, Smartphone, Usb, RefreshCw, KeyRound, Phone, ShieldCheck, Check, Square, AlertTriangle,
  XCircle, RotateCcw, FolderOpen, Download, MonitorSmartphone, Link2, Minus, ArrowRight, Wifi,
} from "lucide-react";
import { Badge, Button, Callout, Group, Row, Segmented, Spinner, Switch } from "../components/ui";
import WirelessConnect from "../components/WirelessConnect";
import { LogConsole } from "./backup/Progress";
import { api, isTauri, pickDevice, useRestoreRun, type AndroidDevice, type Archive } from "../lib/engine";
import { cx, fmtBytes, fmtDate, fmtDuration } from "../lib/format";

type Conn = "idle" | "scanning" | "none" | "unauthorized" | "ready" | "error";

/* ------------------------------------------------------------------ shared bits */
function Step({ n, title, children, done }: { n: number; title: string; children: ReactNode; done?: boolean }) {
  return (
    <div className="flex gap-3.5 px-4 py-3.5">
      <span className={cx("grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold tabular-nums",
        done ? "bg-accent text-[#04130a]" : "bg-white/[0.07] text-fg-2")}>
        {done ? <Check className="size-3.5" strokeWidth={3.2} /> : n}
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-[13.5px] font-medium">{title}</div>
        <div className="mt-0.5 text-[12.5px] leading-relaxed text-fg-3">{children}</div>
      </div>
    </div>
  );
}

function StageList({ stages }: { stages: ReturnType<typeof useRestoreRun>["state"]["stages"] }) {
  return (
    <div className="surface rounded-2xl p-1.5">
      {stages.map((st) => {
        const active = st.status === "active";
        return (
          <div key={st.id} className={cx("relative overflow-hidden rounded-xl px-4 py-3.5", active && "bg-white/[0.05] shadow-[inset_0_0_0_1px_var(--color-line-strong)]")}>
            <div className="flex items-center gap-3.5">
              <span className={cx("grid size-8 place-items-center rounded-full",
                st.status === "done" ? "bg-accent text-[#04130a]" : active ? "bg-accent/12 text-accent" : "bg-white/[0.05] text-fg-4")}>
                {st.status === "done" ? <Check className="size-4" strokeWidth={3} /> : st.status === "skipped" ? <Minus className="size-4" /> : active ? <Spinner className="size-4" /> : <ArrowRight className="size-4" />}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex justify-between gap-3">
                  <span className={cx("text-[13.5px] font-medium", st.status === "pending" && "text-fg-3")}>{st.label}</span>
                  <span className="text-[12px] tabular-nums text-fg-3">{st.status === "done" ? "Done" : active ? `${Math.floor(st.pct)}%` : ""}</span>
                </div>
                {st.message && <div className="mt-0.5 truncate text-[12px] text-fg-3" title={st.message}>{st.message}</div>}
              </div>
            </div>
            {active && (
              <div className="absolute inset-x-4 bottom-0 h-[2px] overflow-hidden rounded-full bg-white/[0.05]">
                <motion.div className="h-full bg-accent" animate={{ width: `${st.pct}%` }} transition={{ duration: 0.4 }} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ view */
export default function Restore({ archive, onBack }: { archive: Archive; onBack: () => void }) {
  const ios = archive.platform === "ios";
  const run = useRestoreRun();
  const [conn, setConn] = useState<Conn>("idle");
  const [device, setDevice] = useState<AndroidDevice | null>(null);
  const [via, setVia] = useState<"usb" | "wifi">("usb");
  const [connErr, setConnErr] = useState("");
  const [agree, setAgree] = useState(false);
  const [media, setMedia] = useState(true);
  const [err, setErr] = useState("");
  const s = run.state;
  const started = s.running || !!s.result || !!s.error || s.cancelled;
  const name = archive.device?.name || archive.folder;

  const connect = async (want?: string) => {
    setConn("scanning");
    try {
      const res = isTauri ? await api.detect()
        : await new Promise<{ devices: AndroidDevice[] }>((r) => setTimeout(() => r({ devices: [{ serial: "R5CT30XXXXX", state: "device", manufacturer: "samsung", model: "Galaxy S23", android: "15" }] }), 900));
      const ready = pickDevice(res.devices.filter((d) => d.state === "device"), want);
      if (ready) { setDevice(ready); setConn("ready"); }
      else setConn(res.devices.some((d) => d.state === "unauthorized") ? "unauthorized" : "none");
      setConnErr("");
    } catch (e) { setConn("error"); setConnErr(String(e)); }
  };

  const start = () => run.start({ jobDir: archive.dir, serial: device?.serial ?? null, includeMedia: media }, ios ? "ios" : "android");
  const canStart = agree && (ios || conn === "ready");
  const act = (fn: () => Promise<void>) => async () => { setErr(""); if (!isTauri) return; try { await fn(); } catch (e) { setErr(String(e)); } };

  return (
    <div className="max-w-[860px]">
      <button onClick={onBack} disabled={s.running} className="mb-5 flex items-center gap-1 text-[12.5px] text-fg-3 hover:text-fg-2 disabled:opacity-40 cursor-pointer">
        <ChevronLeft className="size-4" />Archives
      </button>
      <div className="mb-7 flex items-end justify-between gap-6">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.022em]">{ios ? "Restore iPhone backup" : "Restore to phone"}</h1>
          <p className="mt-1.5 text-[13.5px] text-fg-2">
            <span className="text-fg">{name}</span> · saved {fmtDate(archive.createdAt)}
            {archive.stats && <> · {archive.stats.chats.toLocaleString()} chats</>}
          </p>
        </div>
        {s.running && <Button variant="danger" icon={Square} onClick={run.cancel}>Cancel</Button>}
      </div>

      <AnimatePresence mode="wait" initial={false}>
        {!started ? (
          <motion.div key="prep" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="space-y-6">
            {ios ? (
              <>
                <Callout tone="info" icon={MonitorSmartphone}>
                  WhatsApp on iPhone can only restore chats from iCloud, so this brings back the <b>whole iPhone backup</b> you saved with this archive.
                  WA-Vault puts it where Apple Devices looks; you then restore the phone with Apple's own <b>Restore Backup</b>.
                </Callout>
                <Group title="Before you start">
                  <Step n={1} title="Install Apple Devices or iTunes on this PC">The app that made the original backup.</Step>
                  <Step n={2} title="Turn off Find My on the iPhone">Settings → your name → Find My → Find My iPhone → Off. Apple requires this to restore.</Step>
                  <Step n={3} title="Know the backup password">If the backup was encrypted, Apple Devices will ask for it.</Step>
                </Group>
              </>
            ) : (
              <>
                <Group title="Before you start">
                  <Step n={1} title="Same phone number">WhatsApp only restores a backup to the number that made it.</Step>
                  <Step n={2} title="Have your 64-digit key ready">WhatsApp asks for it at the end. WA-Vault doesn't need it for this step.</Step>
                  <Step n={3} title="WhatsApp installed, but not set up yet">
                    New phone: install WhatsApp from the Play Store and <b>don't open it</b>. Already set up on this phone? Go to
                    <b> Settings → Apps → WhatsApp → Storage → Clear data</b>; chats that aren't in this backup will be gone.
                  </Step>
                  <Step n={4} title="Connect with USB or Wireless debugging on" done={conn === "ready"}>The same setup as for backing up.</Step>
                </Group>

                {conn !== "ready" && (
                  <Segmented layoutId="restore-via" value={via} onChange={setVia} options={[{ value: "usb", label: "USB cable" }, { value: "wifi", label: "Wi-Fi" }]} />
                )}
                {via === "wifi" && conn !== "ready" && conn !== "scanning" ? (
                  <div className="surface flex max-w-[460px] flex-col rounded-2xl p-5"><WirelessConnect onConnected={connect} /></div>
                ) : (
                <div className="surface flex items-center gap-4 rounded-2xl p-4">
                  <span className={cx("grid size-10 place-items-center rounded-xl", conn === "ready" ? "bg-android/10 text-android" : "bg-white/[0.05] text-fg-3")}>
                    {conn === "ready" ? <Smartphone className="size-5" /> : <Usb className="size-5" />}
                  </span>
                  <div className="min-w-0 flex-1">
                    {conn === "ready" && device ? (
                      <><div className="text-[13.5px] font-medium capitalize">{device.manufacturer} {device.model}</div>
                        <div className="text-[12px] text-fg-3">Android {device.android} · <span className="font-mono">{device.serial}</span></div></>
                    ) : (
                      <div className="text-[13px] text-fg-2">{{
                        idle: "Plug the phone in and unlock it.", scanning: "Looking for your phone…",
                        none: "No phone found. Check the cable and USB debugging.", unauthorized: "Tap Allow on the phone's USB debugging prompt, then try again.",
                        error: connErr, ready: "",
                      }[conn]}</div>
                    )}
                  </div>
                  {conn === "ready" ? <Badge tone="accent">{device?.wireless ? <Wifi className="size-3" /> : <Usb className="size-3" />}Connected</Badge>
                    : <Button variant={conn === "idle" ? "primary" : "secondary"} icon={conn === "idle" ? Usb : RefreshCw} loading={conn === "scanning"} onClick={() => connect()}>
                        {conn === "idle" ? "Connect via USB" : "Try again"}</Button>}
                </div>
                )}

                <Group>
                  <Row icon={Download} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Copy media too" detail="Photos, videos and voice notes saved in this archive">
                    <Switch checked={media} onChange={setMedia} label="Copy media" />
                  </Row>
                </Group>
              </>
            )}

            <label className="flex cursor-pointer items-start gap-3 rounded-xl bg-white/[0.025] p-4 shadow-[inset_0_0_0_1px_var(--color-line)]">
              <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 size-4 accent-[#2fd27a]" />
              <span className="text-[12.5px] leading-relaxed text-fg-2">
                {ios
                  ? <>I understand that restoring replaces <b className="text-fg">everything</b> on the iPhone with this backup. WA-Vault sets any newer backup of this iPhone aside first, so it isn't lost.</>
                  : <>I understand that WhatsApp will replace its chats with this backup when I tap Restore. WA-Vault first saves a copy of the backup already on the phone to this PC, and nothing on the phone is deleted.</>}
              </span>
            </label>

            <div className="flex items-center justify-between">
              <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Cancel</Button>
              <Button variant="primary" size="lg" icon={RotateCcw} disabled={!canStart} onClick={start} className="min-w-48">
                {ios ? "Prepare restore" : "Restore to phone"}
              </Button>
            </div>
          </motion.div>
        ) : s.result ? (
          <motion.div key="done" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-5">
            <div className="surface flex items-center gap-4 rounded-2xl p-5">
              <span className="grid size-12 place-items-center rounded-full bg-gradient-to-b from-[#5ee39a] to-[#15994f] text-[#04130a]"><ShieldCheck className="size-6" /></span>
              <div>
                <div className="text-[16px] font-semibold">{ios ? "Backup is ready for Apple Devices" : "Backup is on your phone"}</div>
                <div className="text-[12.5px] text-fg-3">
                  {ios ? `${fmtBytes(s.result.stats?.mediaBytes)} copied` : `${(s.result.stats?.mediaFiles ?? 0).toLocaleString()} media files · ${fmtBytes(s.result.stats?.mediaBytes)}`} in {fmtDuration(s.result.stats?.seconds)}
                </div>
              </div>
            </div>
            <Group title={ios ? "Now on this PC" : "Now on your phone"}>
              {ios ? (
                <>
                  <Step n={1} title="Open Apple Devices (or iTunes) and connect the iPhone">Unlock it and tap Trust if asked.</Step>
                  <Step n={2} title="General → Restore Backup">Pick <b>{name}</b>, dated {fmtDate(archive.createdAt)}.</Step>
                  <Step n={3} title="Enter the backup password if asked, and wait">The iPhone restarts when it's done. Keep it connected.</Step>
                </>
              ) : (
                <>
                  <Step n={1} title="Open WhatsApp and verify your phone number">Use the same number as before. Allow access to files and media if asked.</Step>
                  <Step n={2} title="Tap Restore when it finds the backup">WhatsApp shows the backup size and date, then asks for the key.</Step>
                  <Step n={3} title="Enter your 64-digit key"><span className="inline-flex items-center gap-1"><KeyRound className="size-3.5" />Then let it finish restoring chats and media.</span></Step>
                </>
              )}
            </Group>
            {!ios && (
              <Callout tone="info" icon={Phone}>
                WhatsApp offers <b>Google Drive</b> instead? Tap <b>Skip</b> / choose <b>local backup</b>; WhatsApp then uses the one WA-Vault just copied.
              </Callout>
            )}
            {s.result.safetyDir && (
              <div className="flex items-center gap-3 rounded-xl bg-white/[0.025] px-4 py-3 shadow-[inset_0_0_0_1px_var(--color-line)]">
                <ShieldCheck className="size-4 shrink-0 text-accent" />
                <div className="min-w-0 flex-1">
                  <div className="text-[12.5px] text-fg-2">{ios ? "The newer backup of this iPhone was set aside here:" : "The phone's previous backup was saved here first:"}</div>
                  <div className="selectable truncate font-mono text-[11.5px] text-fg-3" title={s.result.safetyDir}>{s.result.safetyDir}</div>
                </div>
                <Button size="sm" variant="ghost" icon={FolderOpen} onClick={act(() => api.reveal(s.result.safetyDir))}>Show</Button>
              </div>
            )}
            {s.warnings.map((w) => <Callout key={w} tone="warn" icon={AlertTriangle}>{w}</Callout>)}
            {err && <p className="text-[12.5px] text-[#ff8c89]">{err}</p>}
            <LogConsole logs={s.logs} />
            <div className="flex justify-end"><Button onClick={onBack}>Done</Button></div>
          </motion.div>
        ) : (
          <motion.div key="run" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-4">
            {s.error && (
              <Callout tone="danger" icon={XCircle}>
                <b>Restore stopped.</b> <span className="selectable">{s.error}</span>
                <div className="mt-3 flex gap-2"><Button size="sm" icon={RotateCcw} onClick={start}>Try again</Button><Button size="sm" variant="ghost" onClick={onBack}>Back</Button></div>
              </Callout>
            )}
            {s.cancelled && <Callout tone="warn" icon={AlertTriangle}>Restore cancelled. Anything already copied stays on the phone; the safety copy is in the archive folder.</Callout>}
            <StageList stages={s.stages} />
            {s.warnings.slice(-2).map((w) => <Callout key={w} tone="warn" icon={w.includes("disconnected") ? Link2 : AlertTriangle}>{w}</Callout>)}
            <LogConsole logs={s.logs} open={!!s.error} />
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

