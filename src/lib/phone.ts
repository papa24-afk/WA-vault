import { useCallback, useEffect, useState } from "react";
import { api, isTauri, type AndroidBackup, type AndroidDevice, type AndroidVariant } from "./engine";

export type VariantId = AndroidVariant["id"];
/** What stands between this phone and a backup WA-Vault can open. */
export type PhoneStatus = "no-whatsapp" | "no-backup" | "legacy" | "password" | "ready";
export type Conn = "scanning" | "waiting" | "unauthorized" | "ready" | "error";
export type Via = "usb" | "wifi";

export const usable = (b?: AndroidBackup | null) => !!b && b.crypt === 15 && b.keyType !== "password";
export const isStale = (b?: AndroidBackup | null) => (b?.ageHours ?? 0) > 24;

const bestVariant = (d?: AndroidDevice) =>
  d?.variants?.find((v) => usable(v.backup)) ?? d?.variants?.find((v) => v.backup) ?? d?.variants?.[0];

const choosePhone = (devices: AndroidDevice[], want: string | null) =>
  devices.find((d) => d.serial === want || (!!want && d.aliases?.includes(want)))
  ?? devices.find((d) => usable(bestVariant(d)?.backup)) ?? devices[0];

const statusOf = (v?: AndroidVariant): PhoneStatus =>
  !v ? "no-whatsapp" : !v.backup ? "no-backup" : v.backup.crypt !== 15 ? "legacy" : usable(v.backup) ? "ready" : "password";

/* Browser preview only: #none, #unauthorized, #empty, #legacy, #password, #stale or #two pick a situation. */
async function demoDetect(): Promise<{ devices: AndroidDevice[] }> {
  await new Promise((r) => setTimeout(r, 700));
  const at = window.location.hash.slice(1);
  if (at === "none") return { devices: [] };
  if (at === "unauthorized") return { devices: [{ serial: "R5CT30XXXXX", state: "unauthorized" }] };
  const crypt = at === "legacy" ? 14 : 15;
  const second: AndroidDevice = {
    serial: "192.168.1.24:41301", state: "device", manufacturer: "samsung", model: "Galaxy A15", android: "17", wireless: true,
    variants: [{ id: "whatsapp", root: "", backup: { name: "msgstore.db.crypt14", size: 471_000_000, crypt: 14, ageHours: 7 } }],
  };
  return {
    devices: [...(at === "two" ? [second] : []), {
      serial: "R5CT30XXXXX", state: "device", manufacturer: "samsung", model: "Galaxy S23", android: "15",
      variants: [
        { id: "whatsapp", root: "", backup: at === "empty" ? null : {
          name: `msgstore.db.crypt${crypt}`, size: 284_000_000, crypt, ageHours: at === "stale" ? 80 : 3.4,
          keyType: at === "password" ? "password" : "key" } },
        { id: "business", root: "", backup: null },
      ],
    }],
  };
}

interface Snapshot { devices: AndroidDevice[]; unauthorized: boolean; error: string; checked: boolean }
// Shared by the guide and the setup screen, so going from one to the other doesn't start over.
const memory: { snap: Snapshot; want: string | null; via: Via } = {
  snap: { devices: [], unauthorized: false, error: "", checked: false }, want: null, via: "usb",
};

/** Checks for a phone right away, then keeps checking (one check at a time) until it has a fresh backup WA-Vault can open. */
export function usePhoneWatch(enabled = true) {
  const [snap, setSnapState] = useState(memory.snap);
  const [want, setWant] = useState(memory.want);
  const [via, setViaState] = useState(memory.via);
  const [picked, setPicked] = useState<VariantId | null>(null);
  const [round, setRound] = useState(0);
  const [doneRound, setDoneRound] = useState(-1);

  const device = choosePhone(snap.devices, want);
  const variant = device?.variants?.find((v) => v.id === picked) ?? bestVariant(device);
  const backup = variant?.backup ?? null;
  const status = device ? statusOf(variant) : null;
  // The Wi-Fi form does its own searching until a phone is connected.
  const settled = status === "ready" && !isStale(backup);
  const keepGoing = enabled && !settled && !(via === "wifi" && !device);
  const due = enabled && (keepGoing || doneRound !== round);

  useEffect(() => {
    if (!due) return;
    let alive = true;
    let timer: number | undefined;
    const tick = async () => {
      let next: Snapshot;
      try {
        const res = isTauri ? await api.detect() : await demoDetect();
        next = {
          devices: res.devices.filter((d) => d.state === "device"),
          unauthorized: res.devices.some((d) => d.state === "unauthorized"), error: "", checked: true,
        };
      } catch (e) {
        next = { devices: [], unauthorized: false, error: String(e), checked: true };
      }
      if (!alive) return;
      memory.snap = next;
      setSnapState(next);
      setDoneRound(round);
      timer = window.setTimeout(tick, 3000);
    };
    tick();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [due, round]);

  const refresh = useCallback((serial?: string) => {
    if (serial) { memory.want = serial; setWant(serial); setPicked(null); }
    setRound((r) => r + 1);
  }, []);
  const select = (serial: string) => { memory.want = serial; setWant(serial); setPicked(null); };
  const setVia = (v: Via) => { memory.via = v; setViaState(v); };

  const checking = enabled && doneRound !== round;
  const conn: Conn = device ? "ready" : checking && (!snap.checked || round > 0) ? "scanning"
    : snap.error ? "error" : snap.unauthorized ? "unauthorized" : "waiting";

  return {
    conn, error: snap.error, devices: snap.devices, device, variant, backup, status, checking, watching: keepGoing,
    via, setVia, refresh, select, selectVariant: setPicked,
  };
}
export type PhoneWatch = ReturnType<typeof usePhoneWatch>;

export const phoneName = (d: AndroidDevice) => [d.manufacturer, d.model].filter(Boolean).join(" ").replace(/^./, (c) => c.toUpperCase());
