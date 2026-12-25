import { motion } from "framer-motion";
import { AlertTriangle, Hand, RefreshCw, Usb } from "lucide-react";
import WirelessConnect from "./WirelessConnect";
import { Button, Segmented } from "./ui";
import type { PhoneWatch } from "../lib/phone";
import { cx } from "../lib/format";

/** Shown until a phone is connected: live USB status, or the Wi-Fi form. */
export default function ConnectPhone({ phone, layoutId }: { phone: PhoneWatch; layoutId: string }) {
  const { conn, error, via, setVia, refresh } = phone;
  const picker = (
    <div className="mb-4 self-center">
      <Segmented layoutId={layoutId} value={via} onChange={setVia} options={[{ value: "usb", label: "USB cable" }, { value: "wifi", label: "Wi-Fi" }]} />
    </div>
  );
  if (via === "wifi" && conn !== "scanning") return <div className="flex flex-1 flex-col">{picker}<WirelessConnect onConnected={refresh} /></div>;

  const c = {
    ready: { title: "", text: "" },
    scanning: { title: "Looking for your phone…", text: "This takes a few seconds." },
    waiting: { title: "Waiting for your phone", text: "Plug it in with a data cable and unlock it. It shows up here by itself. Nothing? Check that USB debugging is on, or try another cable; many only charge." },
    unauthorized: { title: "Check your phone", text: "Unlock it and tap Allow on “Allow USB debugging?”. Tick “Always allow from this computer”." },
    error: { title: "Couldn't talk to ADB", text: error },
  }[conn];
  return (
    <div className="flex flex-1 flex-col">
      {picker}
      <div className="flex flex-1 flex-col items-center justify-center text-center">
        <div className="relative mb-4 grid size-14 place-items-center">
          {conn !== "error" && (
            <motion.span className={cx("absolute inset-0 rounded-full", conn === "unauthorized" ? "bg-warn/25" : "bg-accent/20")}
              animate={{ scale: [1, 1.7], opacity: [0.6, 0] }} transition={{ duration: 1.8, repeat: Infinity, ease: "easeOut" }} />
          )}
          <span className={cx("relative grid size-14 place-items-center rounded-full shadow-[inset_0_0_0_1px_var(--color-line-strong)]",
            conn === "unauthorized" ? "bg-warn/10 text-warn" : conn === "error" ? "bg-danger/10 text-danger" : "bg-raised text-fg-2")}>
            {conn === "unauthorized" ? <Hand className="size-6" /> : conn === "error" ? <AlertTriangle className="size-6" /> : <Usb className="size-6" />}
          </span>
        </div>
        <div className="text-[14px] font-semibold">{c.title}</div>
        <p className="selectable mt-1 max-w-[320px] text-[12.5px] leading-relaxed text-fg-3">{c.text}</p>
      </div>
      {conn === "error" && <Button size="lg" className="mt-4 w-full" icon={RefreshCw} onClick={() => refresh()}>Try again</Button>}
    </div>
  );
}
