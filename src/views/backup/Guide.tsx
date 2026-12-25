import { useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Check, ChevronLeft, ChevronRight, ChevronRight as Chevron, Lightbulb, ShieldCheck, WifiOff } from "lucide-react";
import { Button, Callout, PageHeader } from "../../components/ui";
import type { Platform } from "../../lib/engine";
import { cx } from "../../lib/format";

/* ------------------------------------------------------------------ content */
interface MockRow { label: string; detail?: string; hot?: boolean; toggle?: boolean; button?: boolean }
interface GuideStep {
  title: string; short: string; body: ReactNode; tip?: ReactNode;
  mock: { app: "whatsapp" | "settings" | "prompt" | "apple"; path: string[]; rows: MockRow[]; prompt?: { title: string; text: string } };
}

const ANDROID: GuideStep[] = [
  {
    title: "Turn on encrypted backup with a 64-digit key", short: "Encrypted backup",
    body: <>Open <b>WhatsApp → Settings → Chats → Chat backup → End-to-end encrypted backup</b> and tap <b>Turn on</b>. When asked, choose <b>“Use 64-digit encryption key instead”</b> and generate the key.</>,
    tip: <>Write the 64 digits down or save them in a password manager. WA-Vault needs them, and WhatsApp can't show them again. If you already use a <i>password</i> here, turn encryption off and on again with a key.</>,
    mock: { app: "whatsapp", path: ["Settings", "Chats", "Chat backup"], rows: [
      { label: "Back up to Google Account", detail: "Never" },
      { label: "End-to-end encrypted backup", detail: "Off", hot: true },
      { label: "Include videos", toggle: true },
    ] },
  },
  {
    title: "Make a fresh backup", short: "Back up now",
    body: <>Still in <b>Chat backup</b>, tap <b>Back up</b> and wait for it to finish. WA-Vault copies this backup, so anything newer won't be in your archive.</>,
    tip: <>Google Drive isn't needed. WhatsApp always keeps a copy on the phone, and that's the one WA-Vault reads.</>,
    mock: { app: "whatsapp", path: ["Settings", "Chats", "Chat backup"], rows: [
      { label: "Last backup", detail: "Today, 09:41" },
      { label: "End-to-end encrypted backup", detail: "On" },
      { label: "Back up", button: true, hot: true },
    ] },
  },
  {
    title: "Unlock Developer options", short: "Developer options",
    body: <>Open your phone's <b>Settings → About phone</b> (on Samsung: <b>About phone → Software information</b>) and tap <b>Build number</b> seven times. Enter your PIN if asked. You'll see <i>“You are now a developer”</i>.</>,
    tip: <>This only unlocks a hidden menu. It doesn't root the phone or void anything.</>,
    mock: { app: "settings", path: ["Settings", "About phone"], rows: [
      { label: "Model name", detail: "Galaxy S23" },
      { label: "Android version", detail: "15" },
      { label: "Build number", detail: "Tap 7 times", hot: true },
    ] },
  },
  {
    title: "Turn on USB debugging", short: "USB debugging",
    body: <>Go to <b>Settings → System → Developer options</b> (on Samsung it's at the bottom of Settings) and switch on <b>USB debugging</b>.</>,
    tip: <>No cable? On Android 11+ turn on <b>Wireless debugging</b> just below it instead. You can switch either off again when you're done. WA-Vault only reads files; it never installs anything on your phone.</>,
    mock: { app: "settings", path: ["Settings", "Developer options"], rows: [
      { label: "Stay awake", toggle: false },
      { label: "USB debugging", detail: "Debug mode when USB is connected", toggle: true, hot: true },
      { label: "Wireless debugging", toggle: false },
    ] },
  },
  {
    title: "Plug in and allow this computer (or use Wi-Fi)", short: "Plug in & Allow",
    body: <>Connect the phone with a <b>data</b> USB cable and unlock it. A prompt appears: tick <b>“Always allow from this computer”</b> and tap <b>Allow</b>. Using Wi-Fi? Skip this step and choose <b>Wi-Fi</b> on the next screen.</>,
    tip: <>No prompt? Try another cable (many are charge-only) or another USB port, then unplug and plug back in.</>,
    mock: { app: "prompt", path: [], rows: [], prompt: { title: "Allow USB debugging?", text: "The computer's RSA key fingerprint is: 3F:A9:…:C2" } },
  },
];

const IOS: GuideStep[] = [
  {
    title: "Install Apple Devices or iTunes", short: "Apple Devices",
    body: <>On this PC, install <b>Apple Devices</b> from the Microsoft Store (or <b>iTunes</b>). It's a one-time install; WA-Vault itself never goes online.</>,
    mock: { app: "apple", path: ["Apple Devices"], rows: [
      { label: "No device connected", detail: "Connect an iPhone with a cable" },
    ] },
  },
  {
    title: "Connect and trust this computer", short: "Trust this PC",
    body: <>Plug the iPhone in and unlock it. Tap <b>Trust</b> on the iPhone and enter your passcode.</>,
    mock: { app: "prompt", path: [], rows: [], prompt: { title: "Trust This Computer?", text: "Your settings and data will be accessible from this computer when connected." } },
  },
  {
    title: "Back up everything to this computer", short: "Back up to PC",
    body: <>In Apple Devices open <b>General → Backups</b>, choose <b>“Back up all of the data on your iPhone to this computer”</b>, then click <b>Back Up Now</b> and wait until it finishes.</>,
    tip: <>Ticking <b>Encrypt local backup</b> is optional. If you do, remember that password; WA-Vault will ask for it.</>,
    mock: { app: "apple", path: ["iPhone", "General", "Backups"], rows: [
      { label: "Back up to iCloud", toggle: false },
      { label: "Back up all data to this computer", toggle: true },
      { label: "Encrypt local backup", detail: "Optional", toggle: true },
      { label: "Back Up Now", button: true, hot: true },
    ] },
  },
  {
    title: "Wait for the backup to finish", short: "Let it finish",
    body: <>Keep the iPhone plugged in and unlocked until Apple Devices shows <b>“Last backup to this computer: Today”</b>. The first backup can take 10–30 minutes, depending on how many photos you have.</>,
    tip: <>WA-Vault only <i>reads</i> this backup. It never changes it, so you can keep using it to restore your iPhone later.</>,
    mock: { app: "apple", path: ["iPhone", "General", "Backups"], rows: [
      { label: "Backing up “iPhone”…", detail: "Step 2 of 3 · keep the device connected" },
      { label: "Last backup to this computer", detail: "Today, 14:32", hot: true },
    ] },
  },
];

/* ------------------------------------------------------------------ phone mock */
function PhoneMock({ step, platform }: { step: GuideStep; platform: Platform }) {
  const m = step.mock;
  const accent = m.app === "whatsapp" ? "#25d366" : m.app === "apple" ? "#2997ff" : "#3ddc84";
  const desktop = m.app === "apple";
  return (
    <div className={cx("relative mx-auto overflow-hidden bg-[#0b0b0d] shadow-[0_30px_60px_-20px_rgba(0,0,0,.9),inset_0_0_0_1px_rgb(255_255_255/0.12)]",
      desktop ? "h-[250px] w-[290px] rounded-xl" : "h-[380px] w-[200px] rounded-[30px] p-[7px]")}>
      {!desktop && <div className="absolute left-1/2 top-3 z-10 h-[14px] w-[46px] -translate-x-1/2 rounded-full bg-black" />}
      <div className={cx("relative flex h-full flex-col overflow-hidden", desktop ? "" : "rounded-[24px] bg-[#111214]")}>
        {desktop ? (
          <div className="flex h-8 items-center gap-1.5 border-b border-white/10 bg-[#1c1c1f] px-3">
            {["#ff5f57", "#febc2e", "#28c840"].map((c) => <span key={c} className="size-2.5 rounded-full" style={{ background: c }} />)}
            <span className="ml-2 text-[10.5px] text-fg-3">{m.path[0]}</span>
          </div>
        ) : <div className="h-8" />}

        {m.prompt ? (
          <div className="flex flex-1 items-center justify-center bg-black/60 p-3">
            <motion.div initial={{ scale: 0.9, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ delay: 0.15, type: "spring", stiffness: 300, damping: 22 }}
              className="w-full rounded-2xl bg-[#2a2a2e] p-3.5 text-left">
              <div className="text-[12px] font-semibold text-white">{m.prompt.title}</div>
              <div className="mt-1.5 text-[9.5px] leading-snug text-fg-2">{m.prompt.text}</div>
              {platform === "android" && (
                <div className="mt-2.5 flex items-center gap-1.5 text-[9.5px] text-fg-2">
                  <span className="grid size-3 place-items-center rounded-[3px]" style={{ background: accent }}><Check className="size-2.5 text-black" strokeWidth={4} /></span>
                  Always allow from this computer
                </div>
              )}
              <div className="mt-3 flex justify-end gap-3 text-[10.5px] font-semibold">
                <span className="text-fg-3">{platform === "android" ? "Cancel" : "Don't Trust"}</span>
                <span className="relative" style={{ color: accent }}>
                  {platform === "android" ? "Allow" : "Trust"}
                  <Tap color={accent} />
                </span>
              </div>
            </motion.div>
          </div>
        ) : (
          <div className="flex-1 px-3 pt-1">
            <div className="flex flex-wrap items-center gap-0.5 text-[9px] text-fg-3">
              {m.path.slice(desktop ? 1 : 0).map((p, i, a) => (
                <span key={p} className="flex items-center gap-0.5">{p}{i < a.length - 1 && <Chevron className="size-2.5" />}</span>
              ))}
            </div>
            <div className="mb-2 mt-0.5 text-[15px] font-semibold text-white">{m.path[m.path.length - 1]}</div>
            <div className="overflow-hidden rounded-xl bg-white/[0.05]">
              {m.rows.map((r, i) => (
                <motion.div key={r.label} initial={{ opacity: 0, x: 6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.08 * i + 0.1 }}
                  className={cx("relative flex items-center gap-2 border-b border-white/[0.06] px-2.5 py-2 last:border-0", r.hot && "bg-white/[0.06]")}>
                  {r.hot && <motion.span className="absolute inset-0 rounded-sm" style={{ boxShadow: `inset 0 0 0 1.5px ${accent}` }}
                    animate={{ opacity: [0.35, 1, 0.35] }} transition={{ duration: 1.8, repeat: Infinity }} />}
                  {r.button ? (
                    <span className="relative mx-auto rounded-full px-4 py-1 text-[10px] font-semibold text-black" style={{ background: accent }}>
                      {r.label}<Tap color={accent} />
                    </span>
                  ) : (
                    <>
                      <div className="min-w-0 flex-1">
                        <div className="text-[10.5px] leading-tight text-white">{r.label}</div>
                        {r.detail && <div className="truncate text-[9px] text-fg-3">{r.detail}</div>}
                      </div>
                      {r.toggle !== undefined && (
                        <span className="relative h-3.5 w-6 shrink-0 rounded-full" style={{ background: r.toggle ? accent : "#3f3f46" }}>
                          <span className={cx("absolute top-[2px] size-2.5 rounded-full bg-white", r.toggle ? "right-[2px]" : "left-[2px]")} />
                        </span>
                      )}
                      {r.hot && r.toggle === undefined && <Tap color={accent} />}
                    </>
                  )}
                </motion.div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/** A pulsing "tap here" finger dot. */
function Tap({ color }: { color: string }) {
  return (
    <span className="pointer-events-none absolute -right-4 top-1/2 -translate-y-1/2">
      <motion.span className="absolute -inset-2 rounded-full" style={{ background: color }} animate={{ scale: [0.6, 1.8], opacity: [0.5, 0] }} transition={{ duration: 1.4, repeat: Infinity }} />
      <span className="relative block size-2.5 rounded-full bg-white shadow-[0_0_0_2px_rgba(0,0,0,.4)]" />
    </span>
  );
}

/* ------------------------------------------------------------------ view */
export default function Guide({ platform, onBack, onDone }: { platform: Platform; onBack: () => void; onDone: () => void }) {
  const steps = platform === "android" ? ANDROID : IOS;
  const [i, setI] = useState(0);
  const [done, setDone] = useState<boolean[]>(() => steps.map(() => false));
  const step = steps[i];
  const last = i === steps.length - 1;
  const allDone = done.every(Boolean);

  const next = () => {
    setDone((d) => d.map((v, k) => (k === i ? true : v)));
    if (last) onDone(); else setI(i + 1);
  };

  return (
    <div>
      <PageHeader
        title={platform === "android" ? "Prepare your Android phone" : "Back up your iPhone to this PC"}
        subtitle={platform === "android"
          ? "Five one-time steps, about 3 minutes. If you've done this before, skip straight ahead."
          : "Four one-time steps. WA-Vault reads WhatsApp from the backup they create. If you already have one, skip ahead."}
        right={<Button variant="ghost" onClick={onDone}>{allDone ? "Continue" : "Skip, I'm ready"}<ChevronRight className="size-4" /></Button>}
      />

      <div className="grid grid-cols-[230px_minmax(0,1fr)] gap-6">
        {/* step list */}
        <nav className="space-y-1">
          {steps.map((s, k) => {
            const on = k === i;
            return (
              <button key={s.title} onClick={() => setI(k)}
                className={cx("relative flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-colors cursor-pointer", on ? "text-fg" : "text-fg-2 hover:bg-white/[0.03]")}>
                {on && <motion.span layoutId="guide-step" className="absolute inset-0 rounded-xl bg-white/[0.06] shadow-[inset_0_0_0_1px_var(--color-line)]" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
                <span className={cx("relative grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold tabular-nums transition-colors",
                  done[k] ? "bg-accent text-[#04130a]" : on ? "bg-fg text-canvas" : "bg-white/[0.07] text-fg-3")}>
                  {done[k] ? <Check className="size-3.5" strokeWidth={3.2} /> : k + 1}
                </span>
                <span className="relative text-[13px] font-medium">{s.short}</span>
              </button>
            );
          })}
          <div className="mt-5 space-y-2 px-3 text-[11.5px] leading-relaxed text-fg-3">
            {platform === "android" && <div className="flex items-center gap-2"><WifiOff className="size-3.5" />No internet needed</div>}
            <div className="flex items-center gap-2"><ShieldCheck className="size-3.5" />Nothing is installed on your {platform === "android" ? "phone" : "iPhone"}</div>
          </div>
        </nav>

        {/* detail */}
        <div className="surface overflow-hidden rounded-2xl">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div key={i} initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -10 }} transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
              className="grid grid-cols-[minmax(0,1fr)_auto] gap-8 p-7">
              <div className="flex flex-col">
                <div className="text-[12px] font-medium text-fg-3">Step {i + 1} of {steps.length}</div>
                <h2 className="mt-1 text-[20px] font-semibold leading-snug tracking-[-0.015em]">{step.title}</h2>
                <p className="selectable mt-3 text-[13.5px] leading-relaxed text-fg-2">{step.body}</p>
                {step.tip && <div className="mt-4"><Callout tone="info" icon={Lightbulb}>{step.tip}</Callout></div>}
                <div className="mt-auto flex items-center gap-2 pt-7">
                  <Button variant="ghost" icon={ChevronLeft} onClick={() => (i === 0 ? onBack() : setI(i - 1))}>Back</Button>
                  <Button variant="primary" onClick={next} trailing={ChevronRight}>
                    {last ? (platform === "android" ? "Done, let's connect" : "Done, find my backup") : "I've done this"}
                  </Button>
                </div>
              </div>
              <div className="grid place-items-center rounded-2xl bg-black/25 p-6 shadow-[inset_0_0_0_1px_var(--color-line)]">
                <PhoneMock step={step} platform={platform} />
              </div>
            </motion.div>
          </AnimatePresence>
          <div className="h-[3px] bg-white/[0.04]">
            <motion.div className="h-full bg-accent" animate={{ width: `${(done.filter(Boolean).length / steps.length) * 100}%` }} transition={{ duration: 0.5 }} />
          </div>
        </div>
      </div>
    </div>
  );
}
