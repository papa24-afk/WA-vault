import { useEffect, useState } from "react";
import { isTauri } from "../lib/engine";

/** Frameless window chrome: drag region + Windows 11-style caption buttons. */
export default function TitleBar({ title }: { title: string }) {
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    if (!isTauri) return;
    let off: (() => void) | undefined;
    (async () => {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      setMaximized(await win.isMaximized());
      off = await win.onResized(async () => setMaximized(await win.isMaximized()));
    })();
    return () => off?.();
  }, []);

  const act = async (what: "minimize" | "toggleMaximize" | "close") => {
    if (!isTauri) return;
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow()[what]();
  };

  return (
    <div data-tauri-drag-region className="relative z-50 flex h-9 shrink-0 items-center border-b border-line bg-sidebar/80 backdrop-blur-xl">
      <div data-tauri-drag-region className="pointer-events-none flex flex-1 items-center gap-2 pl-4 text-[12px] font-medium text-fg-3">
        <span className="text-fg-2">WA-Vault</span>
        <span className="text-fg-4">/</span>
        <span>{title}</span>
      </div>
      <div className="flex h-full">
        <Caption label="Minimize" onClick={() => act("minimize")}>
          <path d="M1 5.5h9" />
        </Caption>
        <Caption label={maximized ? "Restore" : "Maximize"} onClick={() => act("toggleMaximize")}>
          {maximized ? (<><rect x="1.5" y="3" width="6.5" height="6.5" rx="1" /><path d="M3.5 3V2.2c0-.6.4-1 1-1H9c.6 0 1 .4 1 1v4.6c0 .6-.4 1-1 1h-1" /></>) : <rect x="1" y="1" width="9" height="9" rx="1.2" />}
        </Caption>
        <Caption label="Close" danger onClick={() => act("close")}>
          <path d="M1.2 1.2l8.6 8.6M9.8 1.2l-8.6 8.6" />
        </Caption>
      </div>
    </div>
  );
}

function Caption({ label, danger, onClick, children }: { label: string; danger?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button aria-label={label} title={label} onClick={onClick}
      className={`grid h-full w-[46px] place-items-center text-fg-2 transition-colors ${danger ? "hover:bg-[#c42b1c] hover:text-white" : "hover:bg-white/[0.07] hover:text-fg"}`}>
      <svg width="11" height="11" viewBox="0 0 11 11" fill="none" stroke="currentColor" strokeWidth="1.05">{children}</svg>
    </button>
  );
}
