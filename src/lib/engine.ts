import { useEffect, useReducer } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

export const isTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
/** Browser demo: the first iPhone search finds no Apple driver, so the one-click setup can be seen. */
export const demoState = { appleDriver: false };

/* ------------------------------------------------------------------ types */
export type Platform = "android" | "ios";
export type StageId = "backup" | "extract_db" | "decrypt" | "pull_media" | "snapshot" | "export";
export type StageStatus = "pending" | "active" | "done" | "skipped";

export interface AndroidBackup { path?: string; name: string; crypt: number; size: number; mtime?: number; ageHours: number | null; keyType?: "key" | "password" | null }
export interface AndroidVariant { id: "whatsapp" | "business"; root: string; backup: AndroidBackup | null }
export interface AndroidDevice {
  serial: string; state: string; model?: string; manufacturer?: string; android?: string; sdk?: string;
  variants?: AndroidVariant[];
  /** Connected over Wi-Fi. `aliases`: other connections to this same phone. */
  wireless?: boolean; aliases?: string[];
}
export interface WirelessServices { pairing: { name: string; address: string }[]; connect: { name: string; address: string }[] }
export interface IosBackupInfo {
  path: string; deviceName: string; product: string; iosVersion: string; encrypted: boolean; lastBackup: number;
  size?: number; udid?: string;
}
export interface DoneEvent {
  index: string; jobDir: string; engine: string; platform?: Platform;
  stats: { chats: number; messages: number; media: number; mediaFound: number; mediaFiles: number; mediaBytes: number; seconds: number;
    vcfContacts?: number; vcfMatched?: number };
}
export interface TransferStats {
  chatsNew: number; chatsMerged: number; messages: number; duplicates: number; mediaFiles: number; mediaMissing: number;
  skipped: Record<string, number>;
  /** "Only the iPhone chats": the Android backup's own chats that were left out. */
  chatsRemoved?: number; messagesRemoved?: number;
  /** Contact names saved as a .vcf for the new phone's Contacts. */
  contacts?: number;
}
export interface Archive {
  dir: string; index: string; folder: string; platform?: Platform; createdAt?: string; engine?: string;
  restorable?: boolean;
  /** Android archive that can be moved to an iPhone; plainDb = it kept the decrypted database (no key needed). */
  movable?: boolean; plainDb?: boolean;
  device?: { name?: string; model?: string; android?: string; ios?: string; udid?: string; iosBackupCopy?: string;
    originalBackup?: string; variant?: string;
    /** iPhone: whether the saved backup is encrypted (unknown on archives made before 1.2). */
    encrypted?: boolean };
  stats?: { chats: number; messages: number };
  media?: { files: number; bytes: number };
  /** Set on archives made by moving chats: iPhone archives from Move to iPhone, Android archives from Add iPhone chats. */
  transfer?: TransferStats & { fromDevice?: string; restored?: boolean; direction?: "toAndroid"; onlyIphone?: boolean };
  /** iPhone archive whose chats can be added to an Android archive. */
  iphoneChats?: boolean;
  /** Contact names saved next to the archive as a .vcf, for the new phone's Contacts app (WhatsApp shows names
   *  only from there). from: the phone whose names they are; "backup" = this Android phone's own contacts. */
  contacts?: ArchiveContacts;
}
export interface ArchiveContacts { file: string; count: number; from?: "iPhone" | "Android" | "backup"; path?: string }
/** Saved names put into an Android phone's Contacts. skipped: numbers the phone already had. remote: where the .vcf went
 *  on the phone when some or all couldn't be added directly (failed of them), to open there. */
export interface PhoneContactsResult {
  file: string; count: number; from?: ArchiveContacts["from"]; added: number; skipped: number; failed?: number; remote?: string;
}
/** A connected iPhone, as Apple's driver reports it. state "ready" = usable; otherwise `message` says what to do. */
export interface IphoneInfo {
  udid: string; connection: string; state: "ready" | "trust" | "locked" | "missing" | "service" | string; message?: string;
  name?: string; product?: string; ios?: string; encrypted?: boolean;
  /** null = couldn't be checked */
  findMy?: boolean | null; whatsapp?: boolean | null; whatsappBusiness?: boolean | null; usedBytes?: number | null;
}
export interface TransferOptions {
  jobDir: string; outDir: string; udid?: string | null;
  /** iPhone backup password (only if the iPhone encrypts backups). Sent over stdin. */
  password: string;
  /** Android 64-digit key, only if the archive kept no decrypted database. Sent over stdin. */
  key: string;
  includeMedia: boolean;
}
/** Apple's iPhone driver on this PC. storeApp: Apple Devices installed; service: iTunes' service installed. */
export interface AppleDriverStatus { ready: boolean; storeApp: boolean; service: boolean; winget: boolean; storeId: string }
/** iPhone chats -> an Android archive's backup, saved as a new Android archive. */
export interface ToAndroidOptions {
  jobDir: string; outDir: string;
  /** Chats from a connected iPhone (backed up now)… */
  udid?: string | null;
  /** …or from an iPhone archive. */
  iosJob?: string | null;
  /** iPhone backup password, if that backup is encrypted. Sent over stdin. */
  password: string;
  /** The Android backup's 64-digit key; the new backup is locked with it. Sent over stdin. */
  key: string;
  includeMedia: boolean;
  /** Leave the Android backup's own chats out: the new backup holds only the iPhone chats. */
  onlyIphone?: boolean;
}
export interface BackupOptions {
  platform: Platform; secret: string; outDir: string; variant: string; engine: string;
  includeMedia: boolean; includeStatuses: boolean; keepDb: boolean;
  serial?: string | null; localBackup?: string | null; localMedia?: string | null; iosBackup?: string | null;
  keepIosBackup?: boolean;
  /** iPhone: back up the connected iPhone first (instead of reading iosBackup). */
  fromIphone?: boolean; udid?: string | null;
  /** Contacts exported as .vcf: names for phone numbers. */
  contactsVcf?: string | null;
  /** Save the phone's own contacts (names and numbers) with the archive. Default on. */
  includeContacts?: boolean;
}

export interface RestoreOptions {
  jobDir: string; serial?: string | null; includeMedia: boolean;
  /** Android: add the archive's saved contact names to the phone's Contacts. Default on. */
  includeContacts?: boolean;
  /** iPhone archive: restore the connected iPhone directly (otherwise copy the backup for Apple Devices). */
  toIphone?: boolean; udid?: string | null;
  /** The saved iPhone backup's password, if it's encrypted. Sent over stdin. */
  password?: string;
}

export const STAGE_ORDER: Record<Platform, { id: StageId; label: string; hint: string; weight: number }[]> = {
  android: [
    { id: "extract_db", label: "Extracting database", hint: "Copying msgstore.db.crypt15 from the phone", weight: 8 },
    { id: "decrypt", label: "Decrypting", hint: "AES-256-GCM with your 64-digit key", weight: 7 },
    { id: "pull_media", label: "Pulling media", hint: "Photos, videos, voice notes, documents", weight: 55 },
    { id: "export", label: "Building archive", hint: "Rendering your offline viewer", weight: 30 },
  ],
  ios: [
    { id: "backup", label: "Backing up the iPhone", hint: "Over the cable, like Apple Devices' Back Up Now", weight: 45 },
    { id: "decrypt", label: "Unlocking backup", hint: "Opening the iTunes backup keybag", weight: 10 },
    { id: "extract_db", label: "Extracting database", hint: "ChatStorage.sqlite", weight: 10 },
    { id: "pull_media", label: "Extracting media", hint: "Message/Media from the backup", weight: 40 },
    { id: "snapshot", label: "Saving restorable copy", hint: "Full iPhone backup, so you can restore it later", weight: 15 },
    { id: "export", label: "Building archive", hint: "Rendering your offline viewer", weight: 25 },
  ],
};

/* ------------------------------------------------------------------ commands */
export const api = {
  detect: () => invoke<{ adb: string; devices: AndroidDevice[] }>("detect_devices"),
  wirelessScan: () => invoke<WirelessServices>("wireless_scan"),
  /** serial is null when pairing worked but the phone still has to be connected by address. */
  wirelessConnect: (opts: { pair?: string; code?: string; address?: string }) =>
    invoke<{ paired: boolean; serial: string | null }>("wireless_connect", { opts }),
  scanIos: (path?: string) => invoke<{ roots: string[]; backups: IosBackupInfo[] }>("scan_ios_backups", { path: path ?? null }),
  start: (opts: BackupOptions) => invoke<void>("start_backup", { opts }),
  restore: (opts: RestoreOptions) => invoke<void>("start_restore", { opts }),
  /** Adds an archive's saved contact names to the connected Android phone's Contacts. */
  addContacts: (jobDir: string, serial?: string | null) =>
    invoke<PhoneContactsResult>("add_contacts", { opts: { jobDir, serial: serial ?? null } }),
  detectIphones: () => invoke<{ service: boolean; devices: IphoneInfo[]; message?: string }>("detect_iphones"),
  appleDriverStatus: () => invoke<AppleDriverStatus>("apple_driver_status"),
  /** Installs Apple Devices from the Microsoft Store if needed and starts Apple's driver. Progress: "appledriver" events. */
  installAppleDriver: () => invoke<string>("install_apple_driver"),
  openAppleStore: () => invoke<void>("open_apple_store"),
  transfer: (opts: TransferOptions) => invoke<void>("start_transfer", { opts }),
  toAndroid: (opts: ToAndroidOptions) => invoke<void>("start_to_android", { opts }),
  cancel: () => invoke<boolean>("cancel_backup"),
  defaultOutDir: () => invoke<string>("default_output_dir"),
  listArchives: (outDir: string) => invoke<Archive[]>("list_archives", { outDir }),
  openArchive: (path: string) => invoke<void>("open_archive", { path }),
  /** Moves the archive folder to the Recycle Bin. */
  deleteArchive: (dir: string, outDir: string) => invoke<void>("delete_archive", { dir, outDir }),
  reveal: (path: string) => invoke<void>("reveal_path", { path }),
};

/** The phone the user just connected (by any of its serials), else the first usable one. */
export const pickDevice = (ready: AndroidDevice[], serial?: string | null): AndroidDevice | undefined =>
  ready.find((d) => d.serial === serial || (!!serial && d.aliases?.includes(serial))) ?? ready[0];

export async function pickFile(filters: { name: string; extensions: string[] }[]) {
  const { open } = await import("@tauri-apps/plugin-dialog");
  return (await open({ multiple: false, directory: false, filters })) as string | null;
}
export async function pickFolder(title: string) {
  const { open } = await import("@tauri-apps/plugin-dialog");
  return (await open({ multiple: false, directory: true, title })) as string | null;
}

/* ------------------------------------------------------------------ run state */
export interface LogLine { id: number; level: string; message: string; ts: number }
export interface StageState { status: StageStatus; pct: number; message: string }
export interface RunState {
  platform: Platform;
  running: boolean;
  startedAt: number | null;
  plan: StageId[];
  labels: Partial<Record<StageId, string>>;
  stages: Record<StageId, StageState>;
  overall: number;
  message: string;
  logs: LogLine[];
  warnings: string[];
  jobDir: string | null;
  result: DoneEvent | null;
  error: string | null;
  cancelled: boolean;
}

const blankStages = (): Record<StageId, StageState> => ({
  backup: { status: "pending", pct: 0, message: "" },
  extract_db: { status: "pending", pct: 0, message: "" },
  decrypt: { status: "pending", pct: 0, message: "" },
  pull_media: { status: "pending", pct: 0, message: "" },
  snapshot: { status: "pending", pct: 0, message: "" },
  export: { status: "pending", pct: 0, message: "" },
});

const fresh = (platform: Platform = "android"): RunState => ({
  platform, running: false, startedAt: null, plan: STAGE_ORDER[platform].map((s) => s.id), labels: {},
  stages: blankStages(), overall: 0, message: "", logs: [], warnings: [], jobDir: null, result: null, error: null, cancelled: false,
});

type Ev = { type: string; [k: string]: any };
let seq = 0;

function reducer(s: RunState, ev: Ev): RunState {
  switch (ev.type) {
    case "reset":
      return { ...fresh(ev.platform), running: true, startedAt: Date.now() };
    case "plan": {
      const stages = { ...s.stages };
      for (const id of ev.skipped as StageId[]) stages[id] = { ...stages[id], status: "skipped" };
      const labels = Object.fromEntries((ev.stages as { id: StageId; label: string }[]).map((x) => [x.id, x.label]));
      return { ...s, plan: (ev.stages as { id: StageId }[]).map((x) => x.id), labels, stages };
    }
    case "stage":
      return { ...s, stages: { ...s.stages, [ev.stage]: { ...s.stages[ev.stage as StageId], status: ev.status, message: ev.message || s.stages[ev.stage as StageId].message } } };
    case "progress": {
      const next = { ...s, overall: Math.max(s.overall, ev.overall ?? s.overall), message: ev.message || s.message };
      if (ev.stage) next.stages = { ...s.stages, [ev.stage]: { ...s.stages[ev.stage as StageId], status: "active", pct: ev.stagePercent ?? 0, message: ev.message } };
      return next;
    }
    case "log": {
      const line = { id: ++seq, level: ev.level || "info", message: String(ev.message), ts: ev.ts ? ev.ts * 1000 : Date.now() };
      return {
        ...s,
        logs: s.logs.length > 900 ? [...s.logs.slice(-700), line] : [...s.logs, line],
        warnings: line.level === "warn" ? [...s.warnings, line.message] : s.warnings,
      };
    }
    case "job":
      return { ...s, jobDir: ev.dir };
    case "done":
      return { ...s, running: false, overall: 100, result: ev as unknown as DoneEvent };
    case "error":
      return s.cancelled ? s : { ...s, running: false, error: ev.message || "Unknown error" };
    case "cancelled":
      return { ...s, running: false, cancelled: true };
    case "exit":
      return { ...s, running: false };
    default:
      return s;
  }
}

export function useEngineRun() {
  const [state, dispatch] = useReducer(reducer, undefined, () => fresh());

  useEffect(() => {
    if (!isTauri) return;
    let off: (() => void) | undefined;
    let alive = true;
    listen<Ev>("engine", (e) => dispatch(e.payload)).then((fn) => (alive ? (off = fn) : fn()));
    return () => { alive = false; off?.(); };
  }, []);

  return {
    state,
    start: async (opts: BackupOptions) => {
      dispatch({ type: "reset", platform: opts.platform });
      if (!isTauri) return demo(dispatch, opts.platform, !!opts.fromIphone);
      try { await api.start(opts); } catch (e) { dispatch({ type: "error", message: String(e) }); }
    },
    cancel: async () => {
      if (isTauri) await api.cancel().catch(() => {});
      dispatch({ type: "cancelled" });
    },
  };
}

/* ------------------------------------------------------------------ browser demo */
async function demo(dispatch: (e: Ev) => void, platform: Platform, live = false) {
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const order = STAGE_ORDER[platform];
  const off = (id: StageId) => id === "snapshot" || (id === "backup" && !live);
  const plan = order.filter((s) => !off(s.id));
  dispatch({ type: "plan", stages: order, skipped: order.filter((s) => off(s.id)).map((s) => s.id) });
  let base = 0;
  const total = plan.reduce((a, s) => a + s.weight, 0) || 1;
  for (const st of plan) {
    dispatch({ type: "stage", stage: st.id, status: "active" });
    for (let p = 0; p <= 100; p += 2.5) {
      dispatch({ type: "progress", stage: st.id, stagePercent: p, overall: ((base + (st.weight * p) / 100) / total) * 100, message: `${st.hint}` });
      if (p % 25 === 0) dispatch({ type: "log", level: "info", message: `${st.label}: ${p}%` });
      await wait(45);
    }
    base += st.weight;
    dispatch({ type: "stage", stage: st.id, status: "done", message: st.hint });
  }
  // The same folders as the demo archives, so Move chats can pick the "new" backup.
  const demoDir = `C:/Users/you/Documents/WA-Vault Backups/${platform === "ios" ? "2026-11-20_183000_Kwames-iPhone" : "2026-12-03_101500_Galaxy-S23"}`;
  dispatch({
    type: "done", index: `${demoDir}/index.html`, jobDir: demoDir, engine: "builtin", platform,
    stats: { chats: 184, messages: 96231, media: 13002, mediaFound: 12408, mediaFiles: 12408, mediaBytes: 8.4e9, seconds: 742 },
  });
}

/* ------------------------------------------------------------------ restore run */
export interface RestoreState {
  running: boolean; stages: { id: string; label: string; status: StageStatus; pct: number; message: string }[];
  overall: number; warnings: string[]; logs: LogLine[]; result: any | null; error: string | null; cancelled: boolean;
}
const freshRestore = (): RestoreState => ({ running: false, stages: [], overall: 0, warnings: [], logs: [], result: null, error: null, cancelled: false });

function restoreReducer(s: RestoreState, ev: Ev): RestoreState {
  switch (ev.type) {
    case "reset": return { ...freshRestore(), running: true };
    case "plan": return { ...s, stages: (ev.stages as { id: string; label: string }[]).filter((x) => !(ev.skipped || []).includes(x.id))
      .map((x) => ({ ...x, status: "pending" as StageStatus, pct: 0, message: "" })) };
    case "stage": return { ...s, stages: s.stages.map((x) => x.id === ev.stage ? { ...x, status: ev.status, message: ev.message || x.message, pct: ev.status === "done" ? 100 : x.pct } : x) };
    case "progress": return { ...s, overall: Math.max(s.overall, ev.overall ?? 0),
      stages: s.stages.map((x) => x.id === ev.stage ? { ...x, status: "active" as StageStatus, pct: ev.stagePercent ?? x.pct, message: ev.message || x.message } : x) };
    case "log": {
      const line = { id: ++seq, level: ev.level || "info", message: String(ev.message), ts: ev.ts ? ev.ts * 1000 : Date.now() };
      return { ...s, logs: [...s.logs.slice(-500), line], warnings: line.level === "warn" ? [...s.warnings, line.message] : s.warnings };
    }
    case "done": return { ...s, running: false, overall: 100, result: ev };
    case "error": return s.cancelled ? s : { ...s, running: false, error: ev.message || "Unknown error" };
    case "cancelled": return { ...s, running: false, cancelled: true };
    case "exit": return { ...s, running: false };
    default: return s;
  }
}

function useStagedRun(event: string) {
  const [state, dispatch] = useReducer(restoreReducer, undefined, freshRestore);
  useEffect(() => {
    if (!isTauri) return;
    let off: (() => void) | undefined;
    let alive = true;
    listen<Ev>(event, (e) => dispatch(e.payload)).then((fn) => (alive ? (off = fn) : fn()));
    return () => { alive = false; off?.(); };
  }, [event]);
  return [state, dispatch] as const;
}

/** Move to iPhone. Same stage/progress events as a restore, on the "transfer" channel. */
export function useTransferRun() {
  const [state, dispatch] = useStagedRun("transfer");
  return {
    state,
    /** The iPhone is being restored: Cancel isn't offered (and the backend refuses it). */
    locked: state.running && state.stages.some((x) => x.id === "restore" && x.status === "active"),
    start: async (opts: TransferOptions) => {
      dispatch({ type: "reset" });
      if (!isTauri) return demoTransfer(dispatch);
      try { await api.transfer(opts); } catch (e) { dispatch({ type: "error", message: String(e) }); }
    },
    cancel: async () => {
      if (isTauri && !(await api.cancel().catch(() => false))) return;
      dispatch({ type: "cancelled" });
    },
  };
}

async function demoTransfer(dispatch: (e: Ev) => void) {
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const stages = [
    { id: "read_android", label: "Reading the Android chats" }, { id: "backup", label: "Backing up the iPhone" },
    { id: "convert", label: "Adding the chats" }, { id: "media", label: "Adding photos, videos and files" },
    { id: "export", label: "Checking and saving the archive" }, { id: "restore", label: "Restoring the iPhone" },
  ];
  dispatch({ type: "plan", stages, skipped: [] });
  for (const st of stages) {
    dispatch({ type: "stage", stage: st.id, status: "active" });
    for (let p = 0; p <= 100; p += 5) { dispatch({ type: "progress", stage: st.id, stagePercent: p, message: `${st.label}… ${p}%` }); await wait(35); }
    dispatch({ type: "stage", stage: st.id, status: "done", message: "Done" });
  }
  dispatch({ type: "done", transfer: true, restored: true, platform: "ios", iphone: "Kwame's iPhone",
    jobDir: "C:/Users/you/Documents/WA-Vault Backups/2026-12-26_101500_Kwames-iPhone-from-android",
    index: "C:/Users/you/Documents/WA-Vault Backups/2026-12-26_101500_Kwames-iPhone-from-android/index.html",
    safetyDir: "C:/Users/you/Documents/WA-Vault Backups/2026-12-26_101500_Kwames-iPhone-from-android/iPhoneBackup-original/00008101-XXXX",
    contactsFile: "C:/Users/you/Documents/WA-Vault Backups/2026-12-26_101500_Kwames-iPhone-from-android/Contacts from Android.vcf",
    stats: { chatsNew: 141, chatsMerged: 43, messages: 95102, duplicates: 1129, mediaFiles: 12011, mediaMissing: 397, contacts: 164,
      skipped: { "system notices": 3204, "view-once media": 12 }, mediaBytes: 8.1e9, seconds: 2710 } });
}

/** Add iPhone chats to an Android archive. Nothing on either phone changes, so Cancel is always fine. */
export function useToAndroidRun() {
  const [state, dispatch] = useStagedRun("toandroid");
  return {
    state,
    start: async (opts: ToAndroidOptions) => {
      dispatch({ type: "reset" });
      if (!isTauri) return demoToAndroid(dispatch, !!opts.onlyIphone);
      try { await api.toAndroid(opts); } catch (e) { dispatch({ type: "error", message: String(e) }); }
    },
    cancel: async () => {
      if (isTauri && !(await api.cancel().catch(() => false))) return;
      dispatch({ type: "cancelled" });
    },
  };
}

async function demoToAndroid(dispatch: (e: Ev) => void, only = false) {
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const stages = [
    { id: "read_android", label: "Opening the Android backup" }, { id: "iphone", label: "Reading the iPhone chats" },
    { id: "convert", label: "Adding the chats" }, { id: "media", label: "Adding photos, videos and files" },
    { id: "encrypt", label: "Locking the new backup with your key" }, { id: "export", label: "Checking and saving the archive" },
  ];
  dispatch({ type: "plan", stages, skipped: [] });
  for (const st of stages) {
    dispatch({ type: "stage", stage: st.id, status: "active" });
    for (let p = 0; p <= 100; p += 5) { dispatch({ type: "progress", stage: st.id, stagePercent: p, message: `${st.label}… ${p}%` }); await wait(35); }
    dispatch({ type: "stage", stage: st.id, status: "done", message: "Done" });
  }
  const dir = `C:/Users/you/Documents/WA-Vault Backups/2026-12-26_101500_Samsung-Galaxy-S23-${only ? "iphone-chats" : "from-iphone"}`;
  dispatch({ type: "done", transfer: true, direction: "toAndroid", platform: "android", iphone: "Kwame's iPhone",
    android: "Samsung Galaxy S23", jobDir: dir, index: `${dir}/index.html`, onlyIphone: only,
    contactsFile: `${dir}/Contacts from iPhone.vcf`,
    stats: only
      ? { chatsNew: 89, chatsMerged: 0, messages: 41870, duplicates: 0, mediaFiles: 5122, mediaMissing: 188, chatsRemoved: 184,
        messagesRemoved: 96231, contacts: 87, skipped: { "system notices": 1904 }, mediaBytes: 3.0e9, seconds: 1380 }
      : { chatsNew: 38, chatsMerged: 51, messages: 41870, duplicates: 2213, mediaFiles: 5122, mediaMissing: 188, contacts: 87,
        skipped: { "system notices": 1904 }, mediaBytes: 3.0e9, seconds: 1460 } });
}

export function useRestoreRun() {
  const [state, dispatch] = useStagedRun("restore");
  return {
    state,
    /** An iPhone is being restored directly: Cancel isn't offered (and the backend refuses it). */
    locked: state.running && state.stages.some((x) => x.id === "restore" && x.status === "active"),
    start: async (opts: RestoreOptions, platform: Platform) => {
      dispatch({ type: "reset" });
      if (!isTauri) return demoRestore(dispatch, platform, !!opts.toIphone, opts.includeContacts !== false);
      try { await api.restore(opts); } catch (e) { dispatch({ type: "error", message: String(e) }); }
    },
    cancel: async () => {
      if (isTauri && !(await api.cancel().catch(() => false))) return;
      dispatch({ type: "cancelled" });
    },
  };
}

async function demoRestore(dispatch: (e: Ev) => void, platform: Platform, direct = false, contacts = true) {
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const stages = direct
    ? [{ id: "check", label: "Checking the iPhone" }, { id: "prepare", label: "Preparing the saved backup" }, { id: "restore", label: "Restoring the iPhone" }]
    : platform === "ios"
    ? [{ id: "safety", label: "Setting the current backup aside" }, { id: "push_db", label: "Putting the saved backup back" }]
    : [{ id: "safety", label: "Safety copy of the phone's backup" }, { id: "push_db", label: "Copying backup to phone" },
       ...(contacts ? [{ id: "contacts", label: "Adding contact names" }] : []), { id: "push_media", label: "Copying media to phone" }];
  dispatch({ type: "plan", stages, skipped: [] });
  for (const st of stages) {
    dispatch({ type: "stage", stage: st.id, status: "active" });
    for (let p = 0; p <= 100; p += 5) { dispatch({ type: "progress", stage: st.id, stagePercent: p, message: `${st.label}… ${p}%` }); await wait(40); }
    dispatch({ type: "stage", stage: st.id, status: "done", message: "Done" });
  }
  if (direct) {
    dispatch({ type: "done", restore: true, platform: "ios", direct: true, iphone: "Kwame's iPhone", stats: { mediaFiles: 0, mediaBytes: 3.4e9, seconds: 1210 } });
    return;
  }
  dispatch({ type: "done", restore: true, platform, target: "/sdcard/Android/media/com.whatsapp/WhatsApp/accounts/1001",
    contacts: platform === "android" && contacts
      ? { file: "Contacts from iPhone.vcf", count: 87, from: "iPhone", added: 84, skipped: 3 } : null,
    safetyDir: "C:/Users/you/Documents/WA-Vault Backups/demo/phone-before-restore-20261203", stats: { mediaFiles: 375, mediaBytes: 1.9e8, seconds: 41 } });
}
