import { useState, type ReactNode } from "react";
import { RefreshCw, Smartphone, Usb } from "lucide-react";
import AppleDriver from "./AppleDriver";
import { Badge, Button } from "./ui";
import { api, demoState, isTauri, type IphoneInfo } from "../lib/engine";
import { cx } from "../lib/format";

export type IphoneConn = "idle" | "scanning" | "noservice" | "none" | "attention" | "ready" | "error";

const DEMO_IPHONE: IphoneInfo = {
  udid: "00008101-XXXXXXXXXXXXXXXX", connection: "USB", state: "ready", name: "Kwame's iPhone", product: "iPhone13,2",
  ios: "18.2", encrypted: true, findMy: false, whatsapp: true, whatsappBusiness: false, usedBytes: 61e9,
};

/** Finding the connected iPhone through Apple's driver (read-only: nothing on the iPhone changes). */
export function useIphoneFinder() {
  const [conn, setConn] = useState<IphoneConn>("idle");
  const [phone, setPhone] = useState<IphoneInfo | null>(null);
  const [note, setNote] = useState("");
  const find = async () => {
    setConn("scanning");
    setNote("");
    try {
      const res = isTauri ? await api.detectIphones()
        : await new Promise<{ service: boolean; devices: IphoneInfo[] }>((r) => setTimeout(() => r({ service: demoState.appleDriver, devices: [DEMO_IPHONE] }), 900));
      if (!res.service) { setConn("noservice"); return; }
      const ready = res.devices.find((d) => d.state === "ready");
      if (ready) { setPhone(ready); setConn("ready"); return; }
      setPhone(null);
      if (res.devices.length) { setConn("attention"); setNote(res.devices[0].message || "Unlock the iPhone and tap Trust."); }
      else setConn("none");
    } catch (e) { setPhone(null); setConn("error"); setNote(String(e)); }
  };
  return { conn, phone: conn === "ready" ? phone : null, note, find };
}

/** The connected-iPhone card, plus Apple's driver setup when it's missing. */
export function IphoneCard({ finder, idle, badges }:
  { finder: ReturnType<typeof useIphoneFinder>; idle: string; badges?: (p: IphoneInfo) => ReactNode }) {
  const { conn, phone, note, find } = finder;
  return (
    <>
      <div className="surface flex items-center gap-4 rounded-2xl p-4">
        <span className={cx("grid size-10 shrink-0 place-items-center rounded-xl", phone ? "bg-white/[0.08] text-fg" : "bg-white/[0.05] text-fg-3")}>
          {phone ? <Smartphone className="size-5" /> : <Usb className="size-5" />}
        </span>
        <div className="min-w-0 flex-1">
          {phone ? (
            <>
              <div className="text-[13.5px] font-medium">{phone.name}</div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[12px] text-fg-3">
                <span>iOS {phone.ios}</span>
                <Badge tone={phone.encrypted ? "accent" : "neutral"}>{phone.encrypted ? "Encrypted backups" : "Backups not encrypted"}</Badge>
                {badges?.(phone)}
              </div>
            </>
          ) : (
            <div className="text-[13px] text-fg-2">{{
              idle, scanning: "Looking for the iPhone…",
              noservice: "Apple's iPhone driver isn't set up on this PC yet.",
              none: "No iPhone found. Check the cable, unlock the iPhone and tap Trust.", attention: note, error: note, ready: "",
            }[conn]}</div>
          )}
        </div>
        {phone
          ? <Button size="sm" variant="ghost" icon={RefreshCw} onClick={find}>Check again</Button>
          : <Button variant={conn === "idle" ? "primary" : "secondary"} icon={conn === "idle" ? Usb : RefreshCw} loading={conn === "scanning"} onClick={find}>
              {conn === "idle" ? "Find iPhone" : "Try again"}</Button>}
      </div>
      {conn === "noservice" && <AppleDriver onReady={find} />}
    </>
  );
}
