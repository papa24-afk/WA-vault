import { motion } from "framer-motion";
import { Check } from "lucide-react";
import { cx } from "../lib/format";

const STEPS = ["Device", "Prepare", "Configure", "Extract", "Done"];

export default function Stepper({ step }: { step: number }) {
  return (
    <div className="flex items-center gap-2">
      {STEPS.map((label, i) => {
        const done = i < step, active = i === step;
        return (
          <div key={label} className="flex items-center gap-2">
            <div className="flex items-center gap-2">
              <span className={cx("grid size-5 place-items-center rounded-full text-[10.5px] font-semibold tabular-nums transition-colors duration-300",
                done && "bg-accent text-[#04130a]", active && "bg-fg text-canvas", !done && !active && "bg-white/[0.07] text-fg-3")}>
                {done ? <Check className="size-3" strokeWidth={3.2} /> : i + 1}
              </span>
              <span className={cx("text-[12.5px] font-medium transition-colors", active ? "text-fg" : done ? "text-fg-2" : "text-fg-4")}>{label}</span>
            </div>
            {i < STEPS.length - 1 && (
              <div className="relative h-px w-8 overflow-hidden bg-white/[0.08]">
                <motion.div className="absolute inset-y-0 left-0 bg-accent" initial={false}
                  animate={{ width: done ? "100%" : "0%" }} transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
