import { useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ChevronLeft, Smartphone, Usb, RefreshCw, KeyRound, Phone, ShieldCheck, Check, Square, AlertTriangle,
  XCircle, RotateCcw, FolderOpen, Download, Link2, Minus, ArrowRight, Wifi,
} from "lucide-react";
import { Badge, Button, Callout, Group, More, PasswordField, Row, Segmented, Spinner, Switch } from "../components/ui";
import WirelessConnect from "../components/WirelessConnect";
import { IphoneCard, useIphoneFinder } from "../components/IphoneFinder";
import { LogConsole } from "./backup/Progress";
import { api, isTauri, pickDevice, useRestoreRun, type AndroidDevice, type Archive } from "../lib/engine";
import { cx, fmtBytes, fmtDate, fmtDuration } from "../lib/format";

type Conn = "idle" | "scanning" | "none" | "unauthorized" | "ready" | "error";

const iosVer = (v?: string) => (v || "").split(/\D+/).filter(Boolean).slice(0, 3).map(Number);
/** a > b, comparing iOS versions like 18.1.1 */
const newer = (a?: string, b?: string) => {
  const x = iosVer(a), y = iosVer(b);
  for (let i = 0; i < 3; i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  return false;
};

/* ------------------------------------------------------------------ shared bits */
export function Step({ n, title, children, done }: { n: number; title: string; children?: ReactNode; done?: boolean }) {
  return (
    <div className="flex gap-3.5 px-4 py-3.5">
      <span className={cx("grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold tabular-nums",
        done ? "bg-accent text-[#04130a]" : "bg-white/[0.07] text-fg-2")}>
        {done ? <Check className="size-3.5" strokeWidth={3.2} /> : n}
      </span>
      <div className={cx("min-w-0 flex-1", !children && "self-center")}>
        <div className="text-[13.5px] font-medium">{title}</div>
        {children && <div className="mt-0.5 text-[12.5px] leading-relaxed text-fg-3">{children}</div>}
      </div>
    </div>
  );
}

export function StageList({ stages }: { stages: ReturnType<typeof useRestoreRun>["state"]["stages"] }) {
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
export default function Restore({ archive, onBack, backLabel = "Archives" }: { archive: Archive; onBack: () => void; backLabel?: string }) {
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
  // iPhone: restore the connected iPhone directly ("direct"), or copy the backup for Apple Devices ("apple").
  const [mode, setMode] = useState<"direct" | "apple">("direct");
  const finder = useIphoneFinder();
  const phone = finder.phone;
  const [encrypted, setEncrypted] = useState<boolean | undefined>(archive.device?.encrypted);
  const [password, setPassword] = useState("");
  const madeOn = archive.device?.ios;
  const tooOld = !!phone && !!madeOn && !!phone.ios && newer(madeOn, phone.ios);

  // Archives made before 1.2 don't record whether the saved backup is encrypted: ask the backup itself.
  useEffect(() => {
    const rel = archive.device?.iosBackupCopy;
    if (!ios || encrypted !== undefined || !rel || !isTauri) return;
    const path = `${archive.dir}/${rel}`;
    api.scanIos(path).then((r) => {
      const hit = r.backups.find((b) => b.path.replace(/\\/g, "/").toLowerCase().endsWith(rel.toLowerCase()));
      if (hit) setEncrypted(hit.encrypted);
    }).catch(() => {});
  }, []);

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

  const begin = (m: "direct" | "apple") => {
    setMode(m);
    const direct = ios && m === "direct";
    run.start({
      jobDir: archive.dir, serial: device?.serial ?? null, includeMedia: media,
      ...(direct ? { toIphone: true, udid: phone?.udid ?? null, password: encrypted === false ? "" : password } : {}),
    }, ios ? "ios" : "android");
  };
  const start = () => begin(mode);
  const iosBlocker = !phone ? "Find the iPhone"
    : phone.findMy ? "Turn off Find My on the iPhone"
    : tooOld ? `Update the iPhone to iOS ${madeOn} or newer`
    : encrypted && !password ? "Enter the backup password"
    : !agree ? "Tick the box above" : "";
  const canStart = ios ? !iosBlocker : agree && conn === "ready";
  const act = (fn: () => Promise<void>) => async () => { setErr(""); if (!isTauri) return; try { await fn(); } catch (e) { setErr(String(e)); } };

  return (
    <div className="max-w-[860px]">
      <button onClick={onBack} disabled={s.running} className="mb-5 flex items-center gap-1 text-[12.5px] text-fg-3 hover:text-fg-2 disabled:opacity-40 cursor-pointer">
        <ChevronLeft className="size-4" />{backLabel}
      </button>
      <div className="mb-7 flex items-end justify-between gap-6">
        <div>
          <h1 className="text-[26px] font-semibold tracking-[-0.022em]">{ios ? "Restore iPhone backup" : "Restore to phone"}</h1>
          <p className="mt-1.5 text-[13.5px] text-fg-2">
            <span className="text-fg">{name}</span> · saved {fmtDate(archive.createdAt)}
            {archive.stats && <> · {archive.stats.chats.toLocaleString()} chats</>}
          </p>
        </div>
        {s.running && !run.locked && <Button variant="danger" icon={Square} onClick={run.cancel}>Cancel</Button>}
      </div>

      <AnimatePresence mode="wait" initial={false}>
        {!started ? (
          <motion.div key="prep" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="space-y-6">
            {ios ? (
              <>
                <div className="space-y-1.5">
                  <p className="text-[13.5px] text-fg-2">Puts this whole iPhone backup back on the iPhone. Apple Devices doesn't need to be open.</p>
                  <More>
                    WhatsApp on iPhone only restores chats from iCloud, so WA-Vault restores the full iPhone backup saved with this archive, the same
                    way Apple Devices' <b>Restore Backup</b> does.
                  </More>
                </div>
                <Group title="Before you start">
                  <Step n={1} title="Connect the iPhone and tap Trust" done={!!phone} />
                  <Step n={2} title="Turn off Find My" done={phone?.findMy === false}>Settings → your name → Find My. Turn it back on afterwards.</Step>
                  {madeOn && (
                    <Step n={3} title={`iOS ${madeOn} or newer`} done={!!phone?.ios && !tooOld}>Settings → General → Software Update.</Step>
                  )}
                </Group>

                <IphoneCard finder={finder} idle="Plug in the iPhone and unlock it."
                  badges={(p) => (<>
                    <Badge tone={p.findMy ? "danger" : p.findMy === false ? "accent" : "warn"}>{p.findMy ? "Find My is on" : p.findMy === false ? "Find My off" : "Find My: unknown"}</Badge>
                    {tooOld && <Badge tone="danger">Needs iOS {madeOn}+</Badge>}
                    {archive.device?.udid && p.udid !== archive.device.udid && <Badge tone="warn">Not the iPhone this backup came from</Badge>}
                  </>)} />

                {encrypted !== false && (
                  <PasswordField value={password} onChange={setPassword}
                    hint={encrypted ? undefined : "Only if this backup was encrypted. Never saved."} />
                )}
              </>
            ) : (
              <>
                <Group title="Before you start">
                  <Step n={1} title="Same phone number">WhatsApp only restores to the number that made the backup.</Step>
                  <Step n={2} title="Your 64-digit key at hand">WhatsApp asks for it at the end.</Step>
                  <Step n={3} title="WhatsApp installed, not opened">Already set up? Settings → Apps → WhatsApp → Storage → Clear data.</Step>
                  <Step n={4} title="Connect the phone" done={conn === "ready"} />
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
                  <Row icon={Download} tint="linear-gradient(180deg,#a578f7,#7a48e0)" title="Include photos, videos & voice notes">
                    <Switch checked={media} onChange={setMedia} label="Copy media" />
                  </Row>
                </Group>
              </>
            )}

            <label className="flex cursor-pointer items-start gap-3 rounded-xl bg-white/[0.025] p-4 shadow-[inset_0_0_0_1px_var(--color-line)]">
              <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 size-4 accent-[#2fd27a]" />
              <span className="text-[12.5px] leading-relaxed text-fg-2">
                {ios
                  ? <>I understand <b className="text-fg">everything</b> on the iPhone is replaced with this backup from {fmtDate(archive.createdAt)}.</>
                  : <>I understand WhatsApp replaces its chats with this backup. (The phone's current backup is copied to this PC first.)</>}
              </span>
            </label>

            <div className="flex items-center justify-between">
              <Button variant="ghost" icon={ChevronLeft} onClick={onBack}>Cancel</Button>
              <div className="flex items-center gap-3">
                {ios && iosBlocker && <span className="text-[12px] text-fg-3">{iosBlocker}</span>}
                <Button variant="primary" size="lg" icon={RotateCcw} disabled={!canStart} onClick={() => begin("direct")} className="min-w-48">
                  {ios ? "Restore iPhone" : "Restore to phone"}
                </Button>
              </div>
            </div>
            {ios && (
              <p className="text-right text-[12px] text-fg-3">
                Prefer Apple Devices or iTunes?{" "}
                <button onClick={() => begin("apple")} className="text-fg-2 underline decoration-white/20 underline-offset-2 hover:text-fg cursor-pointer">
                  Copy the backup for them instead</button>
              </p>
            )}
          </motion.div>
        ) : s.result ? (
          <motion.div key="done" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-5">
            <div className="surface flex items-center gap-4 rounded-2xl p-5">
              <span className="grid size-12 place-items-center rounded-full bg-gradient-to-b from-[#5ee39a] to-[#15994f] text-[#04130a]"><ShieldCheck className="size-6" /></span>
              <div>
                <div className="text-[16px] font-semibold">{s.result.direct ? `${s.result.iphone || "iPhone"} restored` : ios ? "Backup is ready for Apple Devices" : "Backup is on your phone"}</div>
                <div className="text-[12.5px] text-fg-3">
                  {s.result.direct ? `${fmtBytes(s.result.stats?.mediaBytes)} restored` : ios ? `${fmtBytes(s.result.stats?.mediaBytes)} copied` : `${(s.result.stats?.mediaFiles ?? 0).toLocaleString()} media files · ${fmtBytes(s.result.stats?.mediaBytes)}`} in {fmtDuration(s.result.stats?.seconds)}
                </div>
              </div>
            </div>
            <Group title={s.result.direct ? "Now on the iPhone" : ios ? "Now on this PC" : "Now on your phone"}>
              {s.result.direct ? (
                <>
                  <Step n={1} title="Let it restart">Keep it connected until the lock screen appears, then on Wi-Fi while apps download.</Step>
                  <Step n={2} title="Open WhatsApp">Your chats are back as of {fmtDate(archive.createdAt)}.</Step>
                  <Step n={3} title="Turn Find My back on">Settings → your name → Find My.</Step>
                </>
              ) : ios ? (
                <>
                  <Step n={1} title="Open Apple Devices (or iTunes) and connect the iPhone" />
                  <Step n={2} title="General → Restore Backup">Pick <b>{name}</b>, dated {fmtDate(archive.createdAt)}.</Step>
                  <Step n={3} title="Enter the backup password if asked">Keep the iPhone connected until it restarts.</Step>
                </>
              ) : (
                <>
                  <Step n={1} title="Open WhatsApp and verify your number">Allow access to files if asked.</Step>
                  <Step n={2} title="Tap Restore when it finds the backup" />
                  <Step n={3} title="Enter your 64-digit key"><span className="inline-flex items-center gap-1"><KeyRound className="size-3.5" />Then let it finish.</span></Step>
                </>
              )}
            </Group>
            {!ios && (
              <Callout tone="info" icon={Phone}>
                Offered <b>Google Drive</b> instead? Tap <b>Skip</b> to use the backup WA-Vault just copied.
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
                {ios && mode === "direct" && s.stages.some((x) => x.id === "restore" && x.status !== "pending") && (
                  <> If the iPhone shows a restore screen, keep it connected and press Try again.</>
                )}
                <div className="mt-3 flex gap-2"><Button size="sm" icon={RotateCcw} onClick={start}>Try again</Button><Button size="sm" variant="ghost" onClick={onBack}>Back</Button></div>
              </Callout>
            )}
            {s.cancelled && (
              <Callout tone="warn" icon={AlertTriangle}>
                {ios ? "Cancelled before anything was sent to the iPhone." : "Cancelled. Files already copied stay on the phone."}
              </Callout>
            )}
            {run.locked && (
              <Callout tone="info" icon={Smartphone}>
                Keep the iPhone connected and unlocked until it's done. If it asks for its passcode, enter it there.
              </Callout>
            )}
            <StageList stages={s.stages} />
            {s.warnings.slice(-2).map((w) => <Callout key={w} tone="warn" icon={w.includes("disconnected") ? Link2 : AlertTriangle}>{w}</Callout>)}
            <LogConsole logs={s.logs} open={!!s.error} />
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

