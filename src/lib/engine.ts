import { useEffect, useReducer } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

export const isTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

/* ------------------------------------------------------------------ types */
export type Platform = "android" | "ios";
export type StageId = "extract_db" | "decrypt" | "pull_media" | "snapshot" | "export";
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
export interface Archive {
  dir: string; index: string; folder: string; platform?: Platform; createdAt?: string; engine?: string;
  restorable?: boolean;
  device?: { name?: string; model?: string; android?: string; ios?: string; udid?: string; iosBackupCopy?: string };
  stats?: { chats: number; messages: number };
  media?: { files: number; bytes: number };
}
export interface BackupOptions {
  platform: Platform; secret: string; outDir: string; variant: string; engine: string;
  includeMedia: boolean; includeStatuses: boolean; keepDb: boolean;
  serial?: string | null; localBackup?: string | null; localMedia?: string | null; iosBackup?: string | null;
  keepIosBackup?: boolean;
  /** Contacts exported as .vcf: names for phone numbers. */
  contactsVcf?: string | null;
}

export interface RestoreOptions { jobDir: string; serial?: string | null; includeMedia: boolean }

export const STAGE_ORDER: Record<Platform, { id: StageId; label: string; hint: string; weight: number }[]> = {
  android: [
    { id: "extract_db", label: "Extracting database", hint: "Copying msgstore.db.crypt15 from the phone", weight: 8 },
    { id: "decrypt", label: "Decrypting", hint: "AES-256-GCM with your 64-digit key", weight: 7 },
    { id: "pull_media", label: "Pulling media", hint: "Photos, videos, voice notes, documents", weight: 55 },
    { id: "export", label: "Building archive", hint: "Rendering your offline viewer", weight: 30 },
  ],
  ios: [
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
  cancel: () => invoke<boolean>("cancel_backup"),
  defaultOutDir: () => invoke<string>("default_output_dir"),
  listArchives: (outDir: string) => invoke<Archive[]>("list_archives", { outDir }),
  openArchive: (path: string) => invoke<void>("open_archive", { path }),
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
      if (!isTauri) return demo(dispatch, opts.platform);
      try { await api.start(opts); } catch (e) { dispatch({ type: "error", message: String(e) }); }
    },
    cancel: async () => {
      if (isTauri) await api.cancel().catch(() => {});
      dispatch({ type: "cancelled" });
    },
  };
}

/* ------------------------------------------------------------------ browser demo */
async function demo(dispatch: (e: Ev) => void, platform: Platform) {
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const order = STAGE_ORDER[platform];
  const plan = order.filter((s) => s.id !== "snapshot");
  dispatch({ type: "plan", stages: plan, skipped: order.filter((s) => s.id === "snapshot").map((s) => s.id) });
  let base = 0;
  for (const st of plan) {
    dispatch({ type: "stage", stage: st.id, status: "active" });
    for (let p = 0; p <= 100; p += 2.5) {
      dispatch({ type: "progress", stage: st.id, stagePercent: p, overall: base + (st.weight * p) / 100, message: `${st.hint}` });
      if (p % 25 === 0) dispatch({ type: "log", level: "info", message: `${st.label}: ${p}%` });
      await wait(45);
    }
    base += st.weight;
    dispatch({ type: "stage", stage: st.id, status: "done", message: st.hint });
  }
  dispatch({
    type: "done", index: "C:/Users/you/Documents/WA-Vault Backups/2026-12-03_Galaxy-S23/index.html",
    jobDir: "C:/Users/you/Documents/WA-Vault Backups/2026-12-03_Galaxy-S23", engine: "builtin", platform,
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

export function useRestoreRun() {
  const [state, dispatch] = useReducer(restoreReducer, undefined, freshRestore);
  useEffect(() => {
    if (!isTauri) return;
    let off: (() => void) | undefined;
    let alive = true;
    listen<Ev>("restore", (e) => dispatch(e.payload)).then((fn) => (alive ? (off = fn) : fn()));
    return () => { alive = false; off?.(); };
  }, []);
  return {
    state,
    start: async (opts: RestoreOptions, platform: Platform) => {
      dispatch({ type: "reset" });
      if (!isTauri) return demoRestore(dispatch, platform);
      try { await api.restore(opts); } catch (e) { dispatch({ type: "error", message: String(e) }); }
    },
    cancel: async () => { if (isTauri) await api.cancel().catch(() => {}); dispatch({ type: "cancelled" }); },
  };
}

async function demoRestore(dispatch: (e: Ev) => void, platform: Platform) {
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const stages = platform === "ios"
    ? [{ id: "safety", label: "Setting the current backup aside" }, { id: "push_db", label: "Putting the saved backup back" }]
    : [{ id: "safety", label: "Safety copy of the phone's backup" }, { id: "push_db", label: "Copying backup to phone" }, { id: "push_media", label: "Copying media to phone" }];
  dispatch({ type: "plan", stages, skipped: [] });
  for (const st of stages) {
    dispatch({ type: "stage", stage: st.id, status: "active" });
    for (let p = 0; p <= 100; p += 5) { dispatch({ type: "progress", stage: st.id, stagePercent: p, message: `${st.label}… ${p}%` }); await wait(40); }
    dispatch({ type: "stage", stage: st.id, status: "done", message: "Done" });
  }
  dispatch({ type: "done", restore: true, platform, target: "/sdcard/Android/media/com.whatsapp/WhatsApp/accounts/1001",
    safetyDir: "C:/Users/you/Documents/WA-Vault Backups/demo/phone-before-restore-20261203", stats: { mediaFiles: 375, mediaBytes: 1.9e8, seconds: 41 } });
}
