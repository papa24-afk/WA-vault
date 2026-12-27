import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { Download, ExternalLink, ShieldCheck, Usb } from "lucide-react";
import { Button, More } from "./ui";
import { api, demoState, isTauri, type AppleDriverStatus } from "../lib/engine";

/**
 * Shown when Apple's iPhone driver isn't running. One click installs Apple Devices (Apple's free app) from the
 * Microsoft Store and starts it once, which sets up the driver. WA-Vault doesn't bundle Apple's files: Apple
 * doesn't allow that.
 */
export default function AppleDriver({ onReady }: { onReady: () => void }) {
  const [status, setStatus] = useState<AppleDriverStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [line, setLine] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!isTauri) { setStatus({ ready: false, storeApp: false, service: false, winget: true, storeId: "9NP83LWLPZ9K" }); return; }
    api.appleDriverStatus().then(setStatus).catch(() => setStatus(null));
    const un = listen<{ message: string }>("appledriver", (e) => setLine(e.payload.message));
    return () => { un.then((f) => f()); };
  }, []);

  const installed = !!status && (status.storeApp || status.service);
  const noWinget = !!status && !status.winget && !installed;

  const setup = async () => {
    setBusy(true);
    setErr("");
    setLine("");
    try {
      if (isTauri) await api.installAppleDriver();
      else for (const m of ["Downloading Apple Devices from the Microsoft Store…", "  54 MB / 240 MB", " 180 MB / 240 MB", "Successfully installed", "Starting Apple's iPhone driver…"]) {
        setLine(m.trim()); await new Promise((r) => setTimeout(r, 700));
      }
      demoState.appleDriver = true;
      onReady();
    } catch (e) {
      setErr(String(e) === "nowinget" ? "This PC can't install from the Microsoft Store automatically. Install Apple Devices from its Store page, then press Try again." : String(e));
    } finally {
      setBusy(false);
      if (isTauri) api.appleDriverStatus().then(setStatus).catch(() => {});
    }
  };
  const store = async () => { setErr(""); if (isTauri) try { await api.openAppleStore(); } catch (e) { setErr(String(e)); } };

  return (
    <div className="surface rounded-2xl p-5">
      <div className="flex items-start gap-3.5">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-white/[0.06] text-fg-2"><Usb className="size-5" /></span>
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold">{installed ? "Start Apple's iPhone driver" : "Install Apple's iPhone driver"}</div>
          <p className="mt-1 text-[12.5px] leading-relaxed text-fg-2">
            {installed ? "It's installed but not running." : "WA-Vault needs it to talk to the iPhone. One click sets it up (about 240 MB)."}
            {" "}Windows may ask for permission.
          </p>
          {!installed && (
            <div className="mt-1.5">
              <More label="What gets installed">
                <b>Apple Devices</b>, Apple's free app, from the Microsoft Store. WA-Vault starts it once so the driver runs; you don't need to use
                the app. This is the only time WA-Vault goes online.
              </More>
            </div>
          )}
          {busy && line && <div className="mt-2.5 truncate font-mono text-[11.5px] text-fg-3" title={line}>{line}</div>}
          {err && <p className="selectable mt-2.5 text-[12.5px] text-[#ff8c89]">{err}</p>}
          <div className="mt-4 flex flex-wrap items-center gap-2">
            {!noWinget && (
              <Button variant="primary" icon={installed ? ShieldCheck : Download} loading={busy} onClick={setup}>
                {busy ? (installed ? "Starting…" : "Installing…") : installed ? "Start driver" : "Install iPhone driver"}
              </Button>
            )}
            {(noWinget || err) && <Button variant={noWinget ? "primary" : "secondary"} icon={ExternalLink} onClick={store} disabled={busy}>Open Microsoft Store</Button>}
            {(noWinget || err) && <Button variant="ghost" onClick={onReady} disabled={busy}>Try again</Button>}
          </div>
        </div>
      </div>
    </div>
  );
}
