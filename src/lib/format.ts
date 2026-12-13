export const cleanKey = (s: string) => (s || "").replace(/[^0-9a-fA-F]/g, "").toLowerCase().slice(0, 64);

export function fmtBytes(n?: number | null) {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i === 0 ? 0 : 1)} ${u[i]}`;
}

export function fmtDuration(sec?: number | null) {
  if (sec == null || !isFinite(sec)) return "—";
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return h ? `${h}h ${m}m` : m ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
}

export function fmtAge(hours?: number | null) {
  if (hours == null) return "Unknown age";
  if (hours < 1) return "Just now";
  if (hours < 24) return `${Math.round(hours)}h ago`;
  const d = Math.round(hours / 24);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}

export function fmtDate(input?: number | string | null) {
  if (input == null) return "—";
  const d = typeof input === "number" ? new Date(input < 1e12 ? input * 1000 : input) : new Date(input);
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export const n = (x?: number | null) => (x ?? 0).toLocaleString();

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
