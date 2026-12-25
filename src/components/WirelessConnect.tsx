import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Wifi } from "lucide-react";
import { Button, Callout, Segmented, Spinner } from "./ui";
import { api, isTauri, type WirelessServices } from "../lib/engine";
import { cx } from "../lib/format";

const DEMO: WirelessServices = {
  pairing: [{ name: "adb-R5CT30XXXXX-demo", address: "192.168.1.24:37099" }],
  connect: [{ name: "adb-R5CT30XXXXX-demo", address: "192.168.1.24:41301" }],
};
const looksLikeAddress = (s: string) => /^\d{1,3}(\.\d{1,3}){3}:\d{1,5}$/.test(s.trim());

/** Pair with / connect to a phone over Wi-Fi (Android 11+ Wireless debugging).
 *  Addresses are found automatically where the network allows it, so usually only the code is typed. */
export default function WirelessConnect({ onConnected }: { onConnected: (serial: string) => void }) {
  const [mode, setMode] = useState<"pair" | "paired">("pair");
  const [pairAddr, setPairAddr] = useState("");
  const [addr, setAddr] = useState("");
  const [code, setCode] = useState("");
  const [found, setFound] = useState<WirelessServices>({ pairing: [], connect: [] });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [needAddress, setNeedAddress] = useState(false);
  const typed = useRef({ pair: false, connect: false }); // never overwrite what the user typed

  // Look for phones while this panel is open. One scan at a time, and none while connecting.
  useEffect(() => {
    if (busy) return;
    let alive = true;
    let timer: number | undefined;
    const scan = async () => {
      try {
        const s = isTauri ? await api.wirelessScan() : DEMO;
        if (!alive) return;
        setFound(s);
        // The pairing address changes each time the phone opens its window, so follow it.
        if (!typed.current.pair) setPairAddr(s.pairing[0]?.address ?? "");
        if (!typed.current.connect) setAddr(s.connect[0]?.address ?? "");
      } catch { /* discovery is a convenience; typing the address always works */ }
      if (alive) timer = window.setTimeout(scan, 2500);
    };
    scan();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [busy]);

  const pairing = mode === "pair";
  const ready = pairing ? looksLikeAddress(pairAddr) && code.length === 6 : looksLikeAddress(addr);
  const isFound = (pairing ? found.pairing : found.connect).some((s) => s.address === (pairing ? pairAddr : addr).trim());

  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    try {
      const res = !isTauri ? { serial: DEMO.connect[0].address }
        : await api.wirelessConnect(pairing ? { pair: pairAddr.trim(), code } : { address: addr.trim() });
      if (res.serial) return onConnected(res.serial);
      // Paired, but the network hides the phone: only its address is missing now.
      setNeedAddress(true);
      setMode("paired");
    } catch (e) {
      setError(String(e));
    } finally {
      setCode("");
      setBusy(false);
    }
  };

  return (
    <form className="flex flex-1 flex-col" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div>
        <Segmented layoutId="wifi-mode" value={mode} onChange={(m) => { setMode(m); setError(""); }}
          options={[{ value: "pair", label: "First time" }, { value: "paired", label: "Already paired" }]} />
      </div>

      <p className="mt-3 text-[12.5px] leading-relaxed text-fg-3">
        {pairing
          ? <>On the phone, open <b className="text-fg-2">Developer options → Wireless debugging</b>, turn it on, and tap <b className="text-fg-2">Pair device with pairing code</b>. Keep that window open.</>
          : <>On the phone, open <b className="text-fg-2">Developer options → Wireless debugging</b> and use the <b className="text-fg-2">IP address &amp; Port</b> on that screen.</>}
      </p>

      <div className="mt-3 flex gap-3">
        <Field label="IP address & port" className="flex-1" hint={isFound ? <span className="inline-flex items-center gap-1 text-accent"><CheckCircle2 className="size-3" />Found</span>
          : <span className="inline-flex items-center gap-1 text-fg-4"><Spinner className="size-3" />Searching</span>}>
          <input aria-label="IP address and port" value={pairing ? pairAddr : addr} disabled={busy} spellCheck={false} placeholder="192.168.1.5:37099"
            onChange={(e) => {
              const v = e.target.value;
              if (pairing) { typed.current.pair = !!v; setPairAddr(v); } else { typed.current.connect = !!v; setAddr(v); }
            }} className={input} />
        </Field>
        {pairing && (
          <Field label="Pairing code" className="w-[104px]">
            <input aria-label="Pairing code" value={code} disabled={busy} inputMode="numeric" autoComplete="off" placeholder="6 digits"
              onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} className={input} />
          </Field>
        )}
      </div>

      {!pairing && found.connect.length > 1 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {found.connect.map((s) => (
            <button key={s.name + s.address} type="button" onClick={() => { typed.current.connect = true; setAddr(s.address); }}
              className={cx("rounded-md px-2 py-1 font-mono text-[11px] cursor-pointer", s.address === addr ? "bg-accent/15 text-accent" : "bg-white/[0.05] text-fg-3 hover:text-fg-2")}>
              {s.address}
            </button>
          ))}
        </div>
      )}

      <div className="mt-3 flex-1 space-y-2">
        {needAddress && !pairing && !error && <Callout tone="info" icon={CheckCircle2}>Paired. Now enter the address on the Wireless debugging screen to connect.</Callout>}
        {error && <Callout tone="danger" icon={AlertTriangle}><span className="selectable">{error}</span></Callout>}
      </div>

      <Button type="submit" variant="primary" size="lg" className="mt-4 w-full" icon={Wifi} loading={busy} disabled={!ready}>
        {busy ? "Connecting…" : pairing ? "Pair & connect" : "Connect"}
      </Button>
      <p className="mt-2 text-center text-[11.5px] text-fg-4">Android 11 or newer, on the same Wi-Fi as this PC</p>
    </form>
  );
}

const input = "h-10 w-full rounded-[10px] bg-black/25 px-3 font-mono text-[12.5px] text-fg outline-none placeholder:text-fg-4 shadow-[inset_0_0_0_1px_var(--color-line)] focus:shadow-[inset_0_0_0_1px_var(--color-accent)]";

function Field({ label, hint, className, children }: { label: string; hint?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <div className={cx("min-w-0", className)}>
      <div className="mb-1.5 flex items-center justify-between text-[12px] font-medium text-fg-3"><span>{label}</span><span className="text-[11px] font-normal">{hint}</span></div>
      {children}
    </div>
  );
}
