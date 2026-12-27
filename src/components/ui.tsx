import { forwardRef, useState, type ButtonHTMLAttributes, type ReactNode, type ComponentType, type SVGProps } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight, Eye, EyeOff, Lock } from "lucide-react";
import { cx } from "../lib/format";

type Icon = ComponentType<SVGProps<SVGSVGElement> & { size?: number | string; strokeWidth?: number | string }>;

/* ------------------------------------------------------------------ Spinner */
export function Spinner({ className = "size-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={cx("animate-spin", className)} fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity=".2" strokeWidth="2.5" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  );
}

/* ------------------------------------------------------------------ Button */
type Variant = "primary" | "secondary" | "ghost" | "danger" | "plain";
interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant; size?: "sm" | "md" | "lg"; loading?: boolean; icon?: Icon; trailing?: Icon;
}
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", loading, icon: I, trailing: T, className, children, disabled, ...rest }, ref,
) {
  const sizes = { sm: "h-8 px-3 text-[12.5px] gap-1.5 rounded-lg", md: "h-9 px-4 text-[13px] gap-2 rounded-[10px]", lg: "h-11 px-5 text-[14px] gap-2 rounded-xl" };
  const variants: Record<Variant, string> = {
    primary:
      "bg-accent text-[#04130a] font-semibold hover:bg-accent-hi shadow-[inset_0_1px_0_rgb(255_255_255/0.35),0_1px_2px_rgb(0_0_0/0.5),0_8px_24px_-10px_rgb(47_210_122/0.6)]",
    secondary: "bg-raised text-fg font-medium hover:bg-hover shadow-[inset_0_0_0_1px_var(--color-line-strong),inset_0_1px_0_rgb(255_255_255/0.04)]",
    ghost: "text-fg-2 font-medium hover:text-fg hover:bg-white/[0.05]",
    danger: "text-[#ffb4b2] font-medium bg-danger/10 hover:bg-danger/[0.16] shadow-[inset_0_0_0_1px_rgb(240_82_79/0.25)]",
    plain: "text-accent font-medium hover:text-accent-hi px-0 h-auto",
  };
  return (
    <button
      ref={ref}
      disabled={disabled || loading}
      className={cx(
        "relative inline-flex select-none items-center justify-center whitespace-nowrap transition-[background,color,box-shadow,transform] duration-150",
        "active:scale-[0.98] disabled:pointer-events-none disabled:opacity-40 cursor-pointer",
        variant !== "plain" && sizes[size], variants[variant], className,
      )}
      {...rest}
    >
      {loading ? <Spinner className="size-[15px]" /> : I ? <I className="size-[15px]" strokeWidth={2} /> : null}
      {children}
      {T && !loading && <T className="size-[15px] -mr-0.5 opacity-80" strokeWidth={2} />}
    </button>
  );
});

/* ------------------------------------------------------------------ Switch */
export function Switch({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: string }) {
  return (
    <button
      type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cx("relative h-[22px] w-[38px] shrink-0 rounded-full transition-colors duration-200 cursor-pointer disabled:opacity-40",
        checked ? "bg-accent" : "bg-white/[0.12]")}
    >
      <motion.span
        layout transition={{ type: "spring", stiffness: 700, damping: 35 }}
        className={cx("absolute top-[2px] size-[18px] rounded-full bg-white shadow-[0_1px_3px_rgb(0_0_0/0.4)]", checked ? "right-[2px]" : "left-[2px]")}
      />
    </button>
  );
}

/* ------------------------------------------------------------------ Grouped list (macOS Settings style) */
export function Group({ title, footer, children, className }: { title?: string; footer?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={className}>
      {title && <h3 className="mb-2 px-1 text-[12px] font-medium text-fg-3">{title}</h3>}
      <div className="surface divide-y divide-line overflow-hidden rounded-xl">{children}</div>
      {footer && <p className="mt-2 px-1 text-[11.5px] leading-relaxed text-fg-3">{footer}</p>}
    </section>
  );
}

export function Row({ icon: I, tint, title, detail, children, onClick }: {
  icon?: Icon; tint?: string; title: ReactNode; detail?: ReactNode; children?: ReactNode; onClick?: () => void;
}) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag onClick={onClick} className={cx("flex w-full items-center gap-3 px-3.5 py-3 text-left", onClick && "hover:bg-white/[0.025] cursor-pointer")}>
      {I && (
        <span className="grid size-7 shrink-0 place-items-center rounded-[7px] text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.25)]" style={{ background: tint || "#3f3f46" }}>
          <I className="size-[15px]" strokeWidth={2.2} />
        </span>
      )}
      <div className="min-w-0 flex-1">
        <div className="text-[13px] font-medium text-fg">{title}</div>
        {detail && <div className="mt-0.5 text-[12px] leading-snug text-fg-3">{detail}</div>}
      </div>
      {children}
    </Tag>
  );
}

/* ------------------------------------------------------------------ Segmented */
export function Segmented<T extends string>({ value, onChange, options, layoutId }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; layoutId: string;
}) {
  return (
    <div className="inline-flex rounded-[9px] bg-white/[0.05] p-[3px] shadow-[inset_0_0_0_1px_var(--color-line)]">
      {options.map((o) => (
        <button key={o.value} type="button" onClick={() => onChange(o.value)}
          className={cx("relative rounded-md px-3 py-1 text-[12.5px] font-medium transition-colors cursor-pointer", value === o.value ? "text-fg" : "text-fg-3 hover:text-fg-2")}>
          {value === o.value && (
            <motion.span layoutId={layoutId} transition={{ type: "spring", stiffness: 500, damping: 38 }}
              className="absolute inset-0 rounded-md bg-[#2c2c32] shadow-[0_1px_3px_rgb(0_0_0/0.6),inset_0_1px_0_rgb(255_255_255/0.08)]" />
          )}
          <span className="relative">{o.label}</span>
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ Badge */
export function Badge({ tone = "neutral", children, dot }: { tone?: "neutral" | "accent" | "warn" | "danger" | "info"; children: ReactNode; dot?: boolean }) {
  const tones = {
    neutral: "text-fg-2 bg-white/[0.06]",
    accent: "text-accent-hi bg-accent/[0.12]",
    warn: "text-warn bg-warn/[0.12]",
    danger: "text-[#ff8c89] bg-danger/[0.12]",
    info: "text-info bg-info/[0.12]",
  };
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2 py-[3px] text-[11px] font-medium leading-none", tones[tone])}>
      {dot && <span className="size-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

/* ------------------------------------------------------------------ Callout */
export function Callout({ tone = "info", icon: I, children }: { tone?: "info" | "warn" | "danger"; icon?: Icon; children: ReactNode }) {
  const tones = {
    info: "bg-info/[0.07] text-[#b9d9fa] shadow-[inset_0_0_0_1px_rgb(90_169_245/0.18)]",
    warn: "bg-warn/[0.07] text-[#f6dcab] shadow-[inset_0_0_0_1px_rgb(245_184_74/0.2)]",
    danger: "bg-danger/[0.08] text-[#ffc2c0] shadow-[inset_0_0_0_1px_rgb(240_82_79/0.22)]",
  };
  return (
    <div className={cx("flex gap-2.5 rounded-lg px-3 py-2.5 text-[12.5px] leading-relaxed", tones[tone])}>
      {I && <I className="mt-[2px] size-[15px] shrink-0" strokeWidth={2} />}
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ More: the long explanation, folded away */
export function More({ label = "How it works", children }: { label?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="inline-flex items-center gap-1 text-[12px] font-medium text-fg-3 hover:text-fg-2 cursor-pointer">
        <ChevronRight className={cx("size-3.5 transition-transform duration-200", open && "rotate-90")} />{label}
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }} className="overflow-hidden">
            <div className="max-w-[640px] pl-[18px] pt-1.5 text-[12.5px] leading-relaxed text-fg-3">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

/* ------------------------------------------------------------------ Password (iPhone backup password) */
export function PasswordField({ value, onChange, title = "iPhone backup password", hint = "The one set in iTunes or Apple Devices. Never saved." }: {
  value: string; onChange: (v: string) => void; title?: string; hint?: ReactNode;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="surface rounded-2xl p-5">
      <div className="flex items-center gap-3">
        <span className="grid size-9 place-items-center rounded-[10px] bg-white/[0.06] text-fg-2"><Lock className="size-[17px]" /></span>
        <div>
          <div className="text-[14px] font-semibold">{title}</div>
          <div className="text-[12px] text-fg-3">{hint}</div>
        </div>
      </div>
      <div className="relative mt-4">
        <input type={show ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)}
          placeholder="Enter password" autoComplete="off" spellCheck={false} aria-label={title}
          className="h-11 w-full rounded-[10px] bg-black/30 pl-3.5 pr-11 text-[14px] text-fg outline-none placeholder:text-fg-4 shadow-[inset_0_0_0_1px_var(--color-line)] transition-shadow focus:shadow-[inset_0_0_0_1px_rgb(47_210_122/0.5)]" />
        <button type="button" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}
          className="absolute right-1.5 top-1.5 grid size-8 place-items-center rounded-lg text-fg-3 hover:bg-white/[0.06] hover:text-fg cursor-pointer">
          {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
        </button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ Page header */
export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-7 flex items-end justify-between gap-6">
      <div>
        <h1 className="text-[26px] font-semibold leading-tight tracking-[-0.022em] text-fg">{title}</h1>
        {subtitle && <p className="mt-1.5 max-w-[560px] text-[13.5px] leading-relaxed text-fg-2">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

/* ------------------------------------------------------------------ Kbd / Mono */
export const Mono = ({ children }: { children: ReactNode }) => (
  <code className="rounded-[5px] bg-white/[0.06] px-1.5 py-px font-mono text-[11.5px] text-fg-2">{children}</code>
);

/* ------------------------------------------------------------------ motion presets */
export const fadeUp = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.45, ease: [0.16, 1, 0.3, 1] as const } },
  exit: { opacity: 0, y: -8, transition: { duration: 0.18 } },
};
export const stagger = (i: number, base = 0.05) => ({
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0, transition: { delay: i * base, duration: 0.45, ease: [0.16, 1, 0.3, 1] as const } },
});
