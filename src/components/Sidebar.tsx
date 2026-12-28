import { motion } from "framer-motion";
import { Plus, Archive, SlidersHorizontal, LifeBuoy, ArrowRightLeft } from "lucide-react";
import { cx } from "../lib/format";

export type View = "backup" | "move" | "archives" | "settings" | "help";

const NAV: { id: View; label: string; icon: typeof Plus; tint: string }[] = [
  { id: "backup", label: "New Backup", icon: Plus, tint: "linear-gradient(180deg,#34d77f,#16a058)" },
  { id: "move", label: "Move chats", icon: ArrowRightLeft, tint: "linear-gradient(180deg,#a578f7,#7a48e0)" },
  { id: "archives", label: "Archives", icon: Archive, tint: "linear-gradient(180deg,#5aa9f5,#2c78d6)" },
  { id: "settings", label: "Settings", icon: SlidersHorizontal, tint: "linear-gradient(180deg,#8e8e96,#5c5c64)" },
  { id: "help", label: "Help", icon: LifeBuoy, tint: "linear-gradient(180deg,#f5a54a,#e07a1f)" },
];

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <defs>
        <linearGradient id="lg-a" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#4ee595" /><stop offset="1" stopColor="#139a52" /></linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill="#0f1a14" />
      <rect x=".5" y=".5" width="31" height="31" rx="7.5" fill="none" stroke="rgba(255,255,255,.1)" />
      <path d="M16 5.5 24.5 9v6.6c0 5-3.4 9.1-8.5 10.9-5.1-1.8-8.5-5.9-8.5-10.9V9z" fill="url(#lg-a)" />
      <rect x="12.4" y="14.6" width="7.2" height="5.6" rx="1.3" fill="#06150c" />
      <path d="M13.8 14.6v-1.4a2.2 2.2 0 0 1 4.4 0v1.4" fill="none" stroke="#06150c" strokeWidth="1.5" />
    </svg>
  );
}

export default function Sidebar({ view, onChange, archiveCount }: { view: View; onChange: (v: View) => void; archiveCount: number }) {
  return (
    <aside className="flex w-[232px] shrink-0 flex-col border-r border-line bg-sidebar px-3 pb-3 pt-5">
      <div className="flex items-center gap-2.5 px-2">
        <Logo />
        <div className="leading-tight">
          <div className="text-[14px] font-semibold tracking-[-0.01em]">WA-Vault</div>
          <div className="text-[11px] text-fg-3">Backup & Viewer</div>
        </div>
      </div>

      <nav className="mt-6 space-y-0.5">
        {NAV.map(({ id, label, icon: I, tint }) => {
          const active = view === id;
          return (
            <button key={id} onClick={() => onChange(id)}
              className={cx("relative flex h-9 w-full items-center gap-2.5 rounded-lg px-2 text-[13px] font-medium transition-colors cursor-pointer",
                active ? "text-fg" : "text-fg-2 hover:bg-white/[0.035] hover:text-fg")}>
              {active && (
                <motion.span layoutId="nav-active" transition={{ type: "spring", stiffness: 500, damping: 40 }}
                  className="absolute inset-0 rounded-lg bg-white/[0.07] shadow-[inset_0_0_0_1px_var(--color-line)]" />
              )}
              <span className="relative grid size-[22px] place-items-center rounded-[6px] text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.3),0_1px_2px_rgb(0_0_0/0.4)]" style={{ background: tint }}>
                <I className="size-[13px]" strokeWidth={2.4} />
              </span>
              <span className="relative flex-1 text-left">{label}</span>
              {id === "archives" && archiveCount > 0 && <span className="relative text-[11px] tabular-nums text-fg-3">{archiveCount}</span>}
            </button>
          );
        })}
      </nav>

      <div className="mt-auto px-2 text-[11px] text-fg-4">Version 1.3.0</div>
    </aside>
  );
}
