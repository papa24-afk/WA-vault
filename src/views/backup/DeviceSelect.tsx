import { useRef } from "react";
import { motion } from "framer-motion";
import { ArrowRight, ArrowRightLeft, Usb, KeyRound, LockKeyhole } from "lucide-react";
import { AndroidPhone, IPhone } from "../../components/DeviceArt";
import { PageHeader, stagger } from "../../components/ui";
import type { Platform } from "../../lib/engine";

const CARDS = [
  {
    id: "android" as Platform, title: "Android", art: AndroidPhone, glow: "rgb(61 220 132 / 0.75)", wash: "rgb(61 220 132 / 0.10)",
    blurb: "Pull the encrypted backup straight off your phone.",
    points: [{ icon: Usb, text: "USB cable or Wi-Fi" }, { icon: KeyRound, text: "Your 64-digit backup key" }],
  },
  {
    id: "ios" as Platform, title: "iPhone", art: IPhone, glow: "rgb(228 228 231 / 0.7)", wash: "rgb(160 190 255 / 0.08)",
    blurb: "Back up the iPhone over the cable, or use a backup already on this PC.",
    points: [{ icon: Usb, text: "USB cable, or a backup on this PC" }, { icon: LockKeyhole, text: "Backup password, if set" }],
  },
];

export default function DeviceSelect({ onPick, onMove }: { onPick: (p: Platform) => void; onMove?: () => void }) {
  return (
    <div>
      <PageHeader title="Which phone are we backing up?"
        subtitle="Your WhatsApp chats become a private archive you can browse in any browser, offline." />
      <div className="grid grid-cols-2 gap-5">
        {CARDS.map((c, i) => <DeviceCard key={c.id} card={c} index={i} onPick={() => onPick(c.id)} />)}
      </div>
      {onMove && (
        <button onClick={onMove}
          className="mt-5 flex w-full items-center gap-3 rounded-xl bg-white/[0.025] px-4 py-3 text-left shadow-[inset_0_0_0_1px_var(--color-line)] transition-colors hover:bg-white/[0.04] cursor-pointer">
          <ArrowRightLeft className="size-4 shrink-0 text-[#c4a5fb]" />
          <span className="flex-1 text-[13px] text-fg-2"><b className="font-medium text-fg">Moving to a new phone?</b> iPhone → Android or Android → iPhone, step by step.</span>
          <ArrowRight className="size-4 text-fg-3" />
        </button>
      )}
    </div>
  );
}

function DeviceCard({ card, index, onPick }: { card: (typeof CARDS)[number]; index: number; onPick: () => void }) {
  const ref = useRef<HTMLButtonElement>(null);
  const Art = card.art;
  const track = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    ref.current!.style.setProperty("--mx", `${e.clientX - r.left}px`);
    ref.current!.style.setProperty("--my", `${e.clientY - r.top}px`);
  };
  return (
    <motion.button
      ref={ref}
      {...stagger(index, 0.08)}
      whileHover={{ scale: 1.015, y: -2 }}
      whileTap={{ scale: 0.995 }}
      transition={{ type: "spring", stiffness: 380, damping: 30 }}
      onMouseMove={track}
      onClick={onPick}
      style={{ ["--glow" as string]: card.glow }}
      className="spotlight surface group relative flex h-[400px] flex-col overflow-hidden rounded-[20px] text-left cursor-pointer"
    >
      {/* light wash that follows the cursor */}
      <div className="pointer-events-none absolute inset-0 opacity-0 transition-opacity duration-500 group-hover:opacity-100"
        style={{ background: `radial-gradient(500px circle at var(--mx) var(--my), ${card.wash}, transparent 55%)` }} />
      <div className="relative flex flex-1 items-end justify-center overflow-hidden pt-8">
        <div className="absolute bottom-0 left-1/2 h-24 w-64 -translate-x-1/2 rounded-full blur-3xl" style={{ background: card.wash }} />
        <Art className="relative h-[230px] w-auto translate-y-10 drop-shadow-[0_30px_40px_rgba(0,0,0,0.7)] transition-transform duration-700 ease-[cubic-bezier(.16,1,.3,1)] group-hover:translate-y-6" />
      </div>
      <div className="relative h-[152px] shrink-0 border-t border-line bg-surface/90 px-6 pb-5 pt-5 backdrop-blur">
        <div className="flex items-center justify-between">
          <h2 className="text-[19px] font-semibold tracking-[-0.015em]">{card.title}</h2>
          <span className="grid size-8 place-items-center rounded-full bg-white/[0.06] text-fg-2 transition-all duration-300 group-hover:bg-fg group-hover:text-canvas">
            <ArrowRight className="size-4" strokeWidth={2.2} />
          </span>
        </div>
        <p className="mt-1 text-[13px] leading-relaxed text-fg-2">{card.blurb}</p>
        <div className="mt-3.5 flex flex-wrap gap-x-4 gap-y-1.5">
          {card.points.map(({ icon: I, text }) => (
            <span key={text} className="flex items-center gap-1.5 text-[12px] text-fg-3">
              <I className="size-3.5" strokeWidth={2} />{text}
            </span>
          ))}
        </div>
      </div>
    </motion.button>
  );
}
