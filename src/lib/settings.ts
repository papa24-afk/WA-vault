import { useEffect, useState } from "react";
import { api, isTauri } from "./engine";

/** Persisted preferences. Secrets (keys, passwords) are never stored here. */
export interface Settings {
  outDir: string;
  /** Always "builtin": Chat-Exporter's templates load Tailwind from a CDN, which breaks offline viewing. */
  engine: "builtin";
  includeMedia: boolean;
  includeStatuses: boolean;
  keepDb: boolean;
}

const KEY = "wa-vault.settings.v1";
const defaults: Settings = { outDir: "", engine: "builtin", includeMedia: true, includeStatuses: false, keepDb: true };

export function useSettings() {
  const [settings, setSettings] = useState<Settings>(() => {
    try { return { ...defaults, ...JSON.parse(localStorage.getItem(KEY) || "{}"), engine: "builtin" }; } catch { return defaults; }
  });

  useEffect(() => {
    if (settings.outDir) return;
    if (isTauri) api.defaultOutDir().then((outDir) => setSettings((s) => ({ ...s, outDir }))).catch(() => {});
    else setSettings((s) => ({ ...s, outDir: "C:\\Users\\you\\Documents\\WA-Vault Backups" }));
  }, [settings.outDir]);

  useEffect(() => { localStorage.setItem(KEY, JSON.stringify(settings)); }, [settings]);

  const update = <K extends keyof Settings>(k: K, v: Settings[K]) => setSettings((s) => ({ ...s, [k]: v }));
  return { settings, update };
}
