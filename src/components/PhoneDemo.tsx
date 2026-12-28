import { useEffect, useMemo, useState, type ReactNode } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ArrowLeft, BatteryFull, Check, ChevronLeft, ChevronRight, FileText, RefreshCw, Search, Signal, Usb, Wifi } from "lucide-react";
import { cx } from "../lib/format";

/* A small walkthrough on a mock phone: what to do on that phone, styled like the phone itself (an Android phone
   or an iPhone). The screens are simplified drawings, not screenshots of any app. */

export type PhoneKind = "android" | "iphone";
export type PhoneRole = "from" | "to";
type Screen = { caption: string; body: ReactNode };

const STEP_MS = 3800;

/* ------------------------------------------------------------------ shared */
/** The thing to tap on this screen: a soft pulsing ring. */
function Tap({ children, className, inset }: { children: ReactNode; className?: string; inset?: boolean }) {
  return (
    <div className={cx("relative", className)}>
      {children}
      <motion.span aria-hidden className={cx("pointer-events-none absolute rounded-[inherit] ring-[1.5px] ring-accent", inset ? "inset-[2px]" : "-inset-[3px]")}
        animate={{ opacity: [1, 0.25, 1] }} transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }} />
    </div>
  );
}

function Grid({ rows = 4, tile }: { rows?: number; tile: string }) {
  return (
    <div className="grid grid-cols-4 gap-x-2.5 gap-y-3 px-3 pt-4">
      {Array.from({ length: rows * 4 }, (_, k) => (
        <span key={k} className={cx("aspect-square", tile)} style={{ background: `hsl(${(k * 47) % 360} 28% 30%)` }} />
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ Android look */
function AndroidFrame({ children, syncing }: { children: ReactNode; syncing?: boolean }) {
  return (
    <div className="rounded-[24px] bg-[#0b0b0c] p-[4px] shadow-[0_18px_40px_-18px_rgb(0_0_0/0.9),inset_0_0_0_1px_rgb(255_255_255/0.09)]">
      <div className="relative flex h-[292px] w-[140px] flex-col overflow-hidden rounded-[20px] bg-[#121212] text-[#e8eaed]">
        <div className="relative flex h-[18px] shrink-0 items-center justify-between px-3 text-[7.5px] font-medium">
          <span>12:30</span>
          <span className="absolute left-1/2 top-[5px] size-[7px] -translate-x-1/2 rounded-full bg-black shadow-[inset_0_0_0_1px_rgb(255_255_255/0.08)]" />
          <span className="flex items-center gap-[3px]">{syncing && <Usb className="size-[8px]" />}<Wifi className="size-[8px]" /><Signal className="size-[8px]" /><BatteryFull className="size-[9px]" /></span>
        </div>
        <div className="relative min-h-0 flex-1">{children}</div>
        <div className="flex h-[12px] shrink-0 items-center justify-center"><span className="h-[3px] w-12 rounded-full bg-white/55" /></div>
      </div>
    </div>
  );
}
const ABar = ({ title }: { title: string }) => (
  <div className="flex items-center gap-2 px-2.5 pb-2 pt-1.5 text-[10px] font-medium"><ArrowLeft className="size-3" />{title}</div>
);
function ARow({ title, sub, toggle, tap }: { title: string; sub?: string; toggle?: boolean; tap?: boolean }) {
  const row = (
    <div className="flex items-center gap-2 rounded-[8px] px-2.5 py-[7px]">
      <div className="min-w-0 flex-1">
        <div className="text-[8.5px] leading-tight">{title}</div>
        {sub && <div className="mt-[2px] text-[7px] leading-tight text-[#9aa0a6]">{sub}</div>}
      </div>
      {toggle !== undefined && (
        <span className={cx("flex h-[11px] w-[20px] items-center rounded-full px-[2px]", toggle ? "justify-end bg-[#3ddc84]" : "bg-white/20")}>
          <span className={cx("size-[7px] rounded-full", toggle ? "bg-[#06210f]" : "bg-white/70")} />
        </span>
      )}
    </div>
  );
  return tap ? <Tap className="mx-1 rounded-[8px]">{row}</Tap> : <div className="mx-1">{row}</div>;
}
function ABtn({ children, tap, outline }: { children: ReactNode; tap?: boolean; outline?: boolean }) {
  const b = (
    <div className={cx("whitespace-nowrap rounded-full px-2 py-[5px] text-center text-[8.5px] font-semibold",
      outline ? "text-[#3ddc84] shadow-[inset_0_0_0_1px_rgb(255_255_255/0.25)]" : "bg-[#3ddc84] text-[#06210f]")}>{children}</div>
  );
  return tap ? <Tap className="rounded-full">{b}</Tap> : b;
}
function ADialog({ title, children, actions }: { title: string; children: ReactNode; actions: ReactNode }) {
  return (
    <div className="absolute inset-0 flex items-center bg-black/55 px-2.5">
      <div className="w-full rounded-[14px] bg-[#2b2d31] p-3">
        <div className="text-[10px] font-medium">{title}</div>
        <div className="mt-1.5 text-[7.5px] leading-snug text-[#c4c7c5]">{children}</div>
        <div className="mt-2.5 flex items-center justify-end gap-3 text-[8.5px] font-semibold text-[#3ddc84]">{actions}</div>
      </div>
    </div>
  );
}
const usbDialog = (
  <>
    <Grid tile="rounded-full" />
    <ADialog title="Allow USB debugging?" actions={<><span>Cancel</span><Tap className="rounded-[6px] px-1"><span>Allow</span></Tap></>}>
      This computer's key fingerprint is shown. Only allow a computer you trust.
      <div className="mt-1.5 flex items-center gap-1.5 text-[#e8eaed]">
        <span className="grid size-[9px] place-items-center rounded-[2px] bg-[#3ddc84] text-[#06210f]"><Check className="size-[7px]" strokeWidth={4} /></span>
        Always allow from this computer
      </div>
    </ADialog>
  </>
);

// A chat list after the names were added (made-up people).
const CHATS: [string, string, string][] = [
  ["Ama Mensah", "Ok, see you at 6", "12:14"], ["Kofi Boateng", "Photo", "11:02"], ["Abena Owusu", "Thanks!", "Yesterday"],
  ["Yaw Asante", "Voice message", "Mon"], ["Efua Darko", "Sent the documents", "Sun"],
];
const AVATARS = ["#8ab4f8", "#f6aea9", "#a8dab5", "#fdd663", "#c58af9"];

function androidScreens(role: PhoneRole, other?: PhoneKind): Screen[] {
  if (role === "from") return [
    {
      caption: "In WhatsApp: Settings → Chats → Chat backup.",
      body: (<>
        <ABar title="Chat backup" />
        <div className="px-3.5 pb-1.5 text-[7px] text-[#9aa0a6]">Back up your chats to this phone and Google.</div>
        <ARow title="End-to-end encrypted backup" sub="On" tap />
        <ARow title="Back up to Google Account" sub="Only when I tap Back up" />
        <ARow title="Include videos" toggle />
        <div className="px-3.5 pt-2"><ABtn outline>Back up</ABtn></div>
      </>),
    },
    {
      caption: "Use a 64-digit key (not a password) and save it somewhere safe. WA-Vault needs it.",
      body: (<>
        <ABar title="Encrypted backup" />
        <div className="px-3.5 text-[8.5px] font-medium">Your 64-digit key</div>
        <div className="mx-3 mt-1.5 grid grid-cols-4 gap-x-1.5 gap-y-1 rounded-[8px] bg-white/[0.06] p-2 font-mono text-[7.5px] tracking-tight text-[#c4c7c5]">
          {"8f3a 21c0 d94e 07bb 5e12 a7c4 3b90 f61d 0c8e 94a2 6d1f b753 2e09 c4b8 71fa 9d36".split(" ").map((g) => <span key={g}>{g}</span>)}
        </div>
        <div className="px-3.5 pt-1.5 text-[7px] leading-snug text-[#9aa0a6]">Write it down. Without it the backup can't be opened.</div>
        <div className="px-3.5 pt-2.5"><ABtn tap>Back up</ABtn></div>
      </>),
    },
    { caption: "Plug it into this PC with a cable (or connect over Wi-Fi) and tap Allow.", body: usbDialog },
  ];
  return [
    {
      caption: "Install WhatsApp, but don't open it. Already set up? Settings → Apps → WhatsApp → Storage → Clear data.",
      body: (<>
        <ABar title="Storage" />
        <div className="flex items-center gap-2 px-3.5 pb-2">
          <span className="size-6 rounded-[7px] bg-[#3ddc84]/80" />
          <div><div className="text-[9px] font-medium">WhatsApp</div><div className="text-[7px] text-[#9aa0a6]">2.3 GB used</div></div>
        </div>
        <ARow title="App size" sub="148 MB" />
        <ARow title="User data" sub="2.1 GB" />
        <div className="space-y-1.5 px-3.5 pt-2.5"><ABtn outline tap>Clear data</ABtn><ABtn outline>Clear cache</ABtn></div>
      </>),
    },
    { caption: "Plug it into this PC and tap Allow. WA-Vault copies the backup onto it.", body: usbDialog },
    {
      caption: "Open WhatsApp, verify your number, tap Restore and enter the 64-digit key.",
      body: (<>
        <div className="flex flex-col items-center px-3.5 pt-6 text-center">
          <span className="grid size-11 place-items-center rounded-full bg-[#3ddc84]/15 text-[#3ddc84]"><RefreshCw className="size-5" /></span>
          <div className="mt-2.5 text-[10.5px] font-medium">Backup found</div>
          <div className="mt-1 text-[7.5px] leading-snug text-[#9aa0a6]">On this phone · Today<br />Restore your messages and media.</div>
        </div>
        <div className="space-y-1.5 px-5 pt-5"><ABtn tap>Restore</ABtn><div className="text-center text-[8px] font-semibold text-[#3ddc84]">Skip</div></div>
      </>),
    },
    ...(other ? [{
      caption: other === "iphone"
        ? "Chats show names, not numbers: WA-Vault adds the iPhone's contact names to Contacts for you. Allow WhatsApp to see contacts."
        : "The old phone's contact names go into Contacts too, so chats show names. Allow WhatsApp to see contacts.",
      body: (<>
        <div className="flex items-center justify-between px-3 pb-1.5 pt-1.5">
          <span className="text-[11px] font-semibold text-[#3ddc84]">WhatsApp</span><Search className="size-3 text-[#9aa0a6]" />
        </div>
        {CHATS.map(([who, last, when], i) => (
          <div key={who} className="flex items-center gap-2 px-2.5 py-[6px]">
            <span className="grid size-[22px] shrink-0 place-items-center rounded-full text-[8px] font-semibold text-[#0b0b0c]"
              style={{ background: AVATARS[i % AVATARS.length] }}>{who[0]}</span>
            <div className="min-w-0 flex-1">
              <div className="flex justify-between gap-1"><span className="truncate text-[8.5px] font-medium">{who}</span><span className="shrink-0 text-[6.5px] text-[#9aa0a6]">{when}</span></div>
              <div className="truncate text-[7px] text-[#9aa0a6]">{last}</div>
            </div>
          </div>
        ))}
      </>),
    }] : []),
  ];
}

/* ------------------------------------------------------------------ iPhone look */
function IphoneFrame({ children, syncing }: { children: ReactNode; syncing?: boolean }) {
  return (
    <div className="rounded-[28px] bg-[#2a2a2d] p-[4px] shadow-[0_18px_40px_-18px_rgb(0_0_0/0.9),inset_0_0_0_1px_rgb(255_255_255/0.14)]">
      <div className="relative flex h-[292px] w-[140px] flex-col overflow-hidden rounded-[24px] bg-black text-white">
        <div className="relative flex h-[22px] shrink-0 items-center justify-between px-4 text-[7.5px] font-semibold">
          <span>9:41</span>
          <span className="absolute left-1/2 top-[5px] h-[13px] w-[44px] -translate-x-1/2 rounded-full bg-black shadow-[inset_0_0_0_1px_rgb(255_255_255/0.07)]" />
          <span className="flex items-center gap-[3px]">{syncing && <RefreshCw className="size-[7px]" />}<Signal className="size-[8px]" /><Wifi className="size-[8px]" /><BatteryFull className="size-[9px]" /></span>
        </div>
        <div className="relative min-h-0 flex-1">{children}</div>
        <div className="flex h-[12px] shrink-0 items-center justify-center"><span className="h-[3px] w-14 rounded-full bg-white/75" /></div>
      </div>
    </div>
  );
}
const INav = ({ back, title }: { back?: string; title?: string }) => (
  <div className="relative flex h-[20px] items-center px-2 text-[8.5px]">
    {back && <span className="flex items-center text-[#0a84ff]"><ChevronLeft className="size-3" />{back}</span>}
    {title && <span className="absolute left-1/2 -translate-x-1/2 font-semibold">{title}</span>}
  </div>
);
const IGroup = ({ children }: { children: ReactNode }) => (
  <div className="mx-2.5 divide-y divide-white/[0.09] rounded-[9px] bg-[#1c1c1e]">{children}</div>
);
function IRow({ title, value, toggle, tap }: { title: string; value?: string; toggle?: boolean; tap?: boolean }) {
  const row = (
    <div className="flex items-center gap-1.5 rounded-[9px] px-2.5 py-[7px] text-[8.5px]">
      <span className="min-w-0 flex-1 truncate">{title}</span>
      {value && <span className="text-[#8e8e93]">{value}</span>}
      {toggle !== undefined ? (
        <span className={cx("flex h-[12px] w-[21px] items-center rounded-full px-[1.5px]", toggle ? "justify-end bg-[#30d158]" : "bg-[#39393d]")}>
          <span className="size-[9px] rounded-full bg-white" />
        </span>
      ) : <ChevronRight className="size-2.5 text-[#5a5a5e]" />}
    </div>
  );
  return tap ? <Tap className="rounded-[9px]">{row}</Tap> : row;
}
function IAlert({ title, children, left, right, tapLeft }: { title: string; children: ReactNode; left: string; right: string; tapLeft?: boolean }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-black/45 px-4">
      <div className="w-full overflow-hidden rounded-[12px] bg-[#2c2c2e]/95 text-center backdrop-blur">
        <div className="px-3 pb-2.5 pt-3">
          <div className="text-[9.5px] font-semibold">{title}</div>
          <div className="mt-1 text-[7.5px] leading-snug text-[#d1d1d6]">{children}</div>
        </div>
        <div className="grid grid-cols-2 divide-x divide-white/[0.12] border-t border-white/[0.12] text-[9px] text-[#0a84ff]">
          {tapLeft ? <Tap inset className="rounded-[8px]"><div className="py-1.5 font-semibold">{left}</div></Tap> : <div className="py-1.5">{left}</div>}
          <div className="py-1.5">{right}</div>
        </div>
      </div>
    </div>
  );
}
const trustAlert = (
  <>
    <Grid tile="rounded-[7px]" />
    <IAlert title="Trust This Computer?" left="Trust" right="Don't Trust" tapLeft>
      Your settings and data will be accessible from this computer when connected.
    </IAlert>
  </>
);

function iphoneScreens(role: PhoneRole, other?: PhoneKind): Screen[] {
  if (role === "from") return [
    { caption: "Plug it into this PC with the cable and tap Trust.", body: trustAlert },
    {
      caption: "Enter the iPhone's passcode so the backup can start.",
      body: (
        <div className="flex flex-col items-center pt-5">
          <div className="text-[9.5px]">Enter Passcode</div>
          <div className="mt-2 flex gap-[7px]">{Array.from({ length: 6 }, (_, k) => (
            <span key={k} className={cx("size-[6px] rounded-full", k < 4 ? "bg-white" : "shadow-[inset_0_0_0_1px_white]")} />))}</div>
          <div className="mt-4 grid grid-cols-3 gap-x-3.5 gap-y-2">
            {["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", ""].map((d, k) => (
              <span key={k} className={cx("grid size-[27px] place-items-center rounded-full text-[11px]", d && "bg-white/[0.14]")}>{d}</span>
            ))}
          </div>
        </div>
      ),
    },
    {
      caption: "Keep it unlocked and connected while WA-Vault backs it up. You can still use it.",
      body: (<><Grid rows={5} tile="rounded-[7px]" />
        <div className="absolute inset-x-3 bottom-2 rounded-[10px] bg-white/[0.12] px-2.5 py-1.5 text-center text-[7.5px] text-[#d1d1d6] backdrop-blur">Connected to this PC</div></>),
    },
  ];
  const toIphoneFromAndroid = other === "android";
  return [
    toIphoneFromAndroid ? {
      caption: "Set up WhatsApp on it with the same phone number as the Android phone.",
      body: (
        <div className="px-3 pt-4 text-center">
          <div className="text-[11px] font-semibold">Phone number</div>
          <div className="mt-1 text-[7.5px] leading-snug text-[#8e8e93]">Use the same number as your old phone.</div>
          <div className="mt-3 text-left"><IGroup><IRow title="Your country" /><div className="px-2.5 py-[7px] text-[8.5px] text-[#8e8e93]">+•• ••• ••• ••••</div></IGroup></div>
          <div className="mt-3"><Tap className="rounded-[9px]"><div className="rounded-[9px] bg-[#0a84ff] py-1.5 text-[8.5px] font-semibold">Next</div></Tap></div>
        </div>
      ),
    } : {
      caption: "Set the new iPhone up to the Home Screen, and choose not to transfer anything there.",
      body: (<>
        <div className="px-3 pb-2.5 pt-3 text-center text-[10.5px] font-semibold leading-tight">Transfer Your Apps &amp; Data</div>
        <IGroup>
          <IRow title="From iCloud Backup" /><IRow title="From Another iPhone" /><IRow title="From Mac or PC" /><IRow title="From Android" />
        </IGroup>
        <div className="mt-2"><div className="mx-2.5"><Tap className="rounded-[9px]"><div className="rounded-[9px] bg-[#1c1c1e] px-2.5 py-[7px] text-[8.5px] text-[#0a84ff]">Don't Transfer Anything</div></Tap></div></div>
      </>),
    },
    {
      caption: "Turn off Find My: Settings → your name → Find My. Turn it back on afterwards.",
      body: (<>
        <INav back="Account" />
        <div className="px-3 pb-2 pt-0.5 text-[14px] font-bold leading-tight">Find My</div>
        <IGroup><IRow title="Find My iPhone" value="Off" tap /><IRow title="Share Location" toggle={false} /></IGroup>
        <div className="px-3.5 pt-1.5 text-[7px] leading-snug text-[#8e8e93]">WA-Vault can only restore the iPhone while this is off.</div>
      </>),
    },
    { caption: "Plug it into this PC with the cable and tap Trust.", body: trustAlert },
    {
      caption: toIphoneFromAndroid ? "WA-Vault adds the chats and restores it. It restarts when it's done."
        : "WA-Vault restores the old iPhone's backup onto it. It restarts when it's done.",
      body: (
        <div className="flex h-full flex-col items-center justify-center px-6 pb-8">
          <div className="text-[9.5px] font-medium">Restore in Progress</div>
          <div className="mt-1 text-[7px] text-[#8e8e93]">Keep it connected</div>
          <div className="mt-3 h-[3px] w-full overflow-hidden rounded-full bg-white/20">
            <motion.div className="h-full bg-white" initial={{ width: "8%" }} animate={{ width: "72%" }} transition={{ duration: 3, ease: "easeOut" }} />
          </div>
        </div>
      ),
    },
    ...(toIphoneFromAndroid ? [{
      caption: "So chats show names, not numbers: email yourself Contacts from Android.vcf and open it on the iPhone.",
      body: (<>
        <INav back="Inbox" />
        <div className="px-3 pt-1.5"><div className="text-[9.5px] font-semibold">Contacts</div><div className="text-[7px] text-[#8e8e93]">To: me</div></div>
        <div className="px-3 pt-2.5">
          <Tap className="rounded-[9px]">
            <div className="flex items-center gap-2 rounded-[9px] bg-[#1c1c1e] px-2 py-1.5">
              <span className="grid size-6 place-items-center rounded-[6px] bg-[#0a84ff]/20 text-[#0a84ff]"><FileText className="size-3.5" /></span>
              <div className="min-w-0"><div className="truncate text-[7.5px]">Contacts from Android.vcf</div><div className="text-[6.5px] text-[#8e8e93]">vCard · 2 KB</div></div>
            </div>
          </Tap>
        </div>
        <div className="absolute inset-x-0 bottom-0 rounded-t-[14px] bg-[#1c1c1e] px-3 pb-3 pt-2.5 text-center">
          <div className="text-[8.5px] font-semibold">Contacts</div>
          <div className="mt-2 rounded-[9px] bg-[#2c2c2e] py-1.5 text-[8.5px] text-[#0a84ff]">Add All Contacts</div>
        </div>
      </>),
    }] : []),
  ];
}

/* ------------------------------------------------------------------ the walkthrough */
/** What to do on one phone (the one the chats come from, or the one they go to), on a phone that looks like it. */
export default function PhoneDemo({ kind, role, other }: { kind: PhoneKind; role: PhoneRole; other?: PhoneKind }) {
  const screens = useMemo(() => (kind === "android" ? androidScreens : iphoneScreens)(role, other), [kind, role, other]);
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const reduce = useReducedMotion();
  useEffect(() => setI(0), [kind, role, other]);
  useEffect(() => {
    if (paused || reduce) return;
    const t = setInterval(() => setI((x) => (x + 1) % screens.length), STEP_MS);
    return () => clearInterval(t);
  }, [paused, reduce, screens.length, i]);
  const at = Math.min(i, screens.length - 1);
  const Frame = kind === "android" ? AndroidFrame : IphoneFrame;
  const syncing = role === "from" && kind === "iphone" && at === 2;

  return (
    <div className="flex items-start gap-4" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
      <div className="shrink-0" aria-hidden>
        <Frame syncing={syncing}>
          <AnimatePresence mode="wait" initial={false}>
            <motion.div key={`${kind}-${role}-${at}`} className="absolute inset-0"
              initial={{ opacity: 0, x: reduce ? 0 : 10 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: reduce ? 0 : -10 }}
              transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}>
              {screens[at].body}
            </motion.div>
          </AnimatePresence>
        </Frame>
      </div>
      <ol className="min-w-0 flex-1 space-y-1 pt-1">
        {screens.map((s, k) => (
          <li key={k}>
            <button onClick={() => setI(k)} aria-current={k === at ? "step" : undefined}
              className={cx("relative w-full overflow-hidden rounded-lg px-2.5 py-2 text-left transition-colors cursor-pointer",
                k === at ? "bg-white/[0.05]" : "hover:bg-white/[0.025]")}>
              <div className="flex gap-2.5">
                <span className={cx("grid size-[18px] shrink-0 place-items-center rounded-full text-[10px] font-semibold tabular-nums",
                  k === at ? "bg-fg text-canvas" : "bg-white/[0.07] text-fg-3")}>{k + 1}</span>
                <span className={cx("text-[12px] leading-snug text-pretty", k === at ? "text-fg" : "text-fg-3")}>{s.caption}</span>
              </div>
              {k === at && !paused && !reduce && (
                <motion.span key={`bar-${at}`} className="absolute bottom-0 left-0 h-[2px] bg-accent/70"
                  initial={{ width: "0%" }} animate={{ width: "100%" }} transition={{ duration: STEP_MS / 1000, ease: "linear" }} />
              )}
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}
