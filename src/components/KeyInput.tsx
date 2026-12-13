import { useRef, useState } from "react";
import { motion } from "framer-motion";
import { Eye, EyeOff, ClipboardPaste, Check, KeyRound } from "lucide-react";
import { Button } from "./ui";
import { cleanKey, cx } from "../lib/format";

/** 64-hex-digit key entry, shown as WhatsApp shows it: 16 groups of 4. */
export default function KeyInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [reveal, setReveal] = useState(false);
  const [focus, setFocus] = useState(false);
  const [dropped, setDropped] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const key = cleanKey(value);
  const complete = key.length === 64;
  const groups = Array.from({ length: 16 }, (_, i) => key.slice(i * 4, i * 4 + 4));
  const cursor = Math.min(15, Math.floor(key.length / 4));

  const set = (raw: string) => {
    setDropped(/[^0-9a-fA-F\s-]/.test(raw));
    onChange(cleanKey(raw));
  };
  const paste = async () => {
    try { set(await navigator.clipboard.readText()); input.current?.focus(); } catch { input.current?.focus(); }
  };

  return (
    <div className={cx("surface relative rounded-2xl p-5 transition-shadow duration-500", complete && "shadow-[0_0_0_1px_rgb(47_210_122/0.35),0_0_40px_-12px_rgb(47_210_122/0.45)]")}>
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className={cx("grid size-9 place-items-center rounded-[10px] transition-colors", complete ? "bg-accent/15 text-accent" : "bg-white/[0.06] text-fg-2")}>
            <KeyRound className="size-[17px]" strokeWidth={2} />
          </span>
          <div>
            <div className="text-[14px] font-semibold tracking-[-0.01em]">Encryption key</div>
            <div className="text-[12px] text-fg-3">64 digits · 0-9 and a-f</div>
          </div>
        </div>
        <div className="flex gap-1">
          <Button size="sm" variant="ghost" icon={reveal ? EyeOff : Eye} onClick={() => setReveal(!reveal)}>{reveal ? "Hide" : "Show"}</Button>
          <Button size="sm" icon={ClipboardPaste} onClick={paste}>Paste</Button>
        </div>
      </div>

      <label className="relative mt-4 block cursor-text">
        {/* Real input sits invisibly on top: typing, Ctrl+V, Ctrl+A, Backspace all just work. */}
        <input
          ref={input} value={key} spellCheck={false} autoComplete="off" aria-label="64-digit encryption key"
          onChange={(e) => set(e.target.value)}
          onPaste={(e) => { e.preventDefault(); set(e.clipboardData.getData("text")); }}
          onFocus={() => setFocus(true)} onBlur={() => setFocus(false)}
          className="absolute inset-0 z-10 h-full w-full cursor-text opacity-0"
        />
        <div className={cx("grid grid-cols-4 gap-1.5 rounded-xl bg-black/30 p-2 shadow-[inset_0_0_0_1px_var(--color-line)] transition-shadow",
          focus && "shadow-[inset_0_0_0_1px_rgb(47_210_122/0.45)]")}>
          {groups.map((g, i) => {
            const caret = focus && i === cursor && !complete;
            return (
              <div key={i} className={cx("relative flex h-[38px] items-center justify-center rounded-lg font-mono text-[14.5px] tracking-[0.2em] transition-colors duration-200",
                g.length === 4 ? "bg-white/[0.055] text-fg" : g.length ? "bg-white/[0.035] text-fg" : "text-fg-4",
                caret && "bg-accent/[0.08]")}>
                <span className="pl-[0.2em]">{g.length ? (reveal ? g.toUpperCase() : "•".repeat(g.length)) + "·".repeat(4 - g.length).replace(/·/g, " ") : "····"}</span>
                {caret && <motion.span className="absolute bottom-1.5 h-[2px] w-5 rounded bg-accent" animate={{ opacity: [1, 0.2, 1] }} transition={{ duration: 1.1, repeat: Infinity }} />}
              </div>
            );
          })}
        </div>
      </label>

      <div className="mt-3 flex items-center justify-between text-[12px]">
        {complete ? (
          <span className="flex items-center gap-1.5 font-medium text-accent"><Check className="size-3.5" strokeWidth={3} />Key format is valid</span>
        ) : dropped ? (
          <span className="text-warn">Characters other than 0-9 / a-f were ignored.</span>
        ) : (
          <span className="text-fg-3">Paste it with or without spaces.</span>
        )}
        <span className="font-mono tabular-nums text-fg-3"><span className={complete ? "text-accent" : "text-fg-2"}>{key.length}</span> / 64</span>
      </div>
    </div>
  );
}
