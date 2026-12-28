import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowUpRight, FolderOpen, Archive as ArchiveIcon, RefreshCw, Smartphone, Apple, Plus, RotateCcw, ArrowRightLeft, Trash2,
  MoreHorizontal, Users, type LucideIcon,
} from "lucide-react";
import AddContacts from "../components/AddContacts";
import Restore from "./Restore";
import Transfer from "./Transfer";
import ToAndroid from "./ToAndroid";
import { Badge, Button, PageHeader, Spinner, stagger } from "../components/ui";
import { api, isTauri, type Archive } from "../lib/engine";
import { cx, fmtBytes, fmtDate, n } from "../lib/format";

export const DEMO: Archive[] = [
  { dir: "", index: "", folder: "2026-12-03_101500_Galaxy-S23", platform: "android", createdAt: "2026-12-03T10:15:00", engine: "builtin",
    device: { name: "Samsung Galaxy S23" }, stats: { chats: 184, messages: 96231 }, media: { files: 12408, bytes: 8.4e9 }, restorable: true,
    movable: true, plainDb: true, contacts: { file: "Contacts.vcf", count: 212, from: "backup" } },
  { dir: "", index: "", folder: "2026-11-20_183000_Kwames-iPhone", platform: "ios", createdAt: "2026-11-20T18:30:00", engine: "builtin",
    device: { name: "Kwame's iPhone" }, stats: { chats: 92, messages: 41870 }, media: { files: 5310, bytes: 3.1e9 }, restorable: true,
    iphoneChats: true, plainDb: true },
];

type MenuItem = { label: string; icon: LucideIcon; onClick: () => void; danger?: boolean } | "divider";

/** The ⋯ button and its menu. Drawn over the page, so the list's rounded, clipped edges don't cut it off. */
function RowMenu({ items, label }: { items: MenuItem[]; label: string }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ top: 0, right: 0 });
  const btn = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open || !btn.current) return;
    const r = btn.current.getBoundingClientRect();
    const height = panel.current?.offsetHeight ?? 0;
    // Below the button, or above it when there's no room left under it.
    const top = r.bottom + 6 + height > window.innerHeight - 8 ? r.top - 6 - height : r.bottom + 6;
    setPos({ top: Math.max(8, top), right: window.innerWidth - r.right });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e.type === "mousedown" && (panel.current?.contains(e.target as Node) || btn.current?.contains(e.target as Node))) return;
      setOpen(false);
    };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    document.addEventListener("mousedown", close);
    document.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  return (
    <>
      <button ref={btn} onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open} aria-label={label} title="More"
        className={cx("grid size-8 place-items-center rounded-lg text-fg-3 transition-colors hover:bg-white/[0.06] hover:text-fg cursor-pointer",
          open && "bg-white/[0.06] text-fg")}>
        <MoreHorizontal className="size-4" />
      </button>
      {createPortal(
        <AnimatePresence>
          {open && (
            <motion.div ref={panel} role="menu" initial={{ opacity: 0, y: -4, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, transition: { duration: 0.1 } }} transition={{ duration: 0.14 }}
              style={{ position: "fixed", top: pos.top, right: pos.right }}
              className="z-50 min-w-[210px] rounded-xl bg-raised p-1 shadow-[0_12px_32px_rgb(0_0_0/0.5),inset_0_0_0_1px_var(--color-line-strong)]">
              {items.map((it, i) => it === "divider"
                ? <div key={i} className="mx-2 my-1 h-px bg-line" />
                : (
                  <button key={it.label} role="menuitem" onClick={() => { setOpen(false); it.onClick(); }}
                    className={cx("flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors cursor-pointer",
                      it.danger ? "text-[#ff8c89] hover:bg-danger/10" : "text-fg-2 hover:bg-white/[0.06] hover:text-fg")}>
                    <it.icon className="size-4 shrink-0" />{it.label}
                  </button>
                ))}
            </motion.div>
          )}
        </AnimatePresence>,
        document.body,
      )}
    </>
  );
}

export default function Archives({ outDir, onNew, onCount }: { outDir: string; onNew: () => void; onCount: (n: number) => void }) {
  const [items, setItems] = useState<Archive[] | null>(null);
  const [err, setErr] = useState("");
  const [restoring, setRestoring] = useState<Archive | null>(null);
  const [moving, setMoving] = useState<Archive | null>(null);
  // Add iPhone chats (from an Android archive) or Move to Android (from an iPhone archive): the same screen.
  const [adding, setAdding] = useState<{ archive?: Archive; fromIos?: Archive } | null>(null);
  // Delete asks first, in the row itself.
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  // Add contact names to a phone: a panel under the row.
  const [naming, setNaming] = useState<string | null>(null);

  const load = async () => {
    setItems(null);
    const list = isTauri ? await api.listArchives(outDir).catch(() => []) : DEMO;
    setItems(list);
    onCount(list.length);
  };
  useEffect(() => { if (outDir) load(); }, [outDir]);

  const act = (fn: () => Promise<void>) => async () => { setErr(""); if (!isTauri) return; try { await fn(); } catch (e) { setErr(String(e)); } };

  const remove = async (a: Archive) => {
    setErr(""); setDeleting(a.folder);
    try {
      if (isTauri) await api.deleteArchive(a.dir, outDir);
      const left = (items ?? []).filter((x) => x.folder !== a.folder);
      setItems(left); onCount(left.length);
    } catch (e) {
      const msg = String(e);
      if (!/Not deleted/.test(msg)) setErr(msg);
    } finally {
      setDeleting(null); setConfirming(null);
    }
  };

  if (restoring) return <Restore archive={restoring} onBack={() => { setRestoring(null); load(); }} />;
  if (moving) return <Transfer archive={moving} outDir={outDir} onBack={() => { setMoving(null); load(); }} />;
  if (adding) return <ToAndroid archive={adding.archive} fromIos={adding.fromIos} outDir={outDir} onBack={() => { setAdding(null); load(); }}
    onRestore={(made) => { setAdding(null); setRestoring(made); }} />;

  const menuFor = (a: Archive): MenuItem[] => {
    const ios = a.platform === "ios";
    const moves: MenuItem[] = [
      ...(a.movable ? [{ label: "Move to iPhone", icon: ArrowRightLeft, onClick: () => setMoving(a) }] : []),
      ...(!ios && a.restorable ? [{ label: "Add iPhone chats", icon: Apple, onClick: () => setAdding({ archive: a }) }] : []),
      ...(ios && a.iphoneChats ? [{ label: "Move to Android", icon: ArrowRightLeft, onClick: () => setAdding({ fromIos: a }) }] : []),
    ];
    // Saved names go into an Android phone's Contacts (an iPhone can't be sent them over the cable).
    const names: MenuItem[] = !ios && a.contacts
      ? [{ label: "Add contact names to a phone", icon: Users, onClick: () => { setConfirming(null); setNaming(a.folder); } }] : [];
    return [
      { label: "Show in folder", icon: FolderOpen, onClick: act(() => api.reveal(a.index)) },
      ...(moves.length || names.length ? ["divider" as const, ...moves, ...names] : []),
      "divider",
      { label: "Delete…", icon: Trash2, danger: true, onClick: () => { setNaming(null); setConfirming(a.folder); } },
    ];
  };

  return (
    <div>
      <PageHeader title="Archives"
        subtitle={<>Newest first. Saved in <span className="selectable text-fg-2">{outDir || "…"}</span></>}
        right={<Button size="sm" icon={RefreshCw} onClick={load}>Refresh</Button>} />
      {err && <p className="mb-3 text-[12.5px] text-[#ff8c89]">{err}</p>}

      {items === null ? (
        <div className="flex items-center gap-2 text-[13px] text-fg-3"><Spinner className="size-4" />Loading…</div>
      ) : items.length === 0 ? (
        <div className="surface flex flex-col items-center rounded-2xl px-6 py-16 text-center">
          <span className="grid size-12 place-items-center rounded-2xl bg-white/[0.05] text-fg-3"><ArchiveIcon className="size-6" /></span>
          <div className="mt-4 text-[15px] font-semibold">No archives yet</div>
          <p className="mt-1 max-w-sm text-[13px] text-fg-3">Your first backup will show up here, ready to open any time.</p>
          <Button variant="primary" className="mt-5" icon={Plus} onClick={onNew}>New backup</Button>
        </div>
      ) : (
        <div className="surface divide-y divide-line overflow-hidden rounded-2xl">
          <AnimatePresence initial={false}>
          {items.map((a, i) => {
            const ios = a.platform === "ios";
            const asking = confirming === a.folder;
            const busy = deleting === a.folder;
            const name = a.device?.name || a.folder;
            const details = [
              fmtDate(a.createdAt),
              `${n(a.stats?.chats)} chats`,
              `${n(a.stats?.messages)} messages`,
              a.media?.bytes ? `${fmtBytes(a.media.bytes)} media` : "",
            ].filter(Boolean);
            return (
              <motion.div key={a.folder} {...stagger(i, 0.04)} exit={{ opacity: 0, height: 0, transition: { duration: 0.25 } }} className="overflow-hidden">
                <div className="group flex items-center gap-4 px-5 py-4 hover:bg-white/[0.02]">
                  <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-white/[0.05] text-fg-2 shadow-[inset_0_0_0_1px_var(--color-line)]">
                    {ios ? <Apple className="size-[18px]" /> : <Smartphone className="size-[18px] text-android" />}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="truncate text-[14px] font-medium">{name}</span>
                      {a.transfer && (
                        <span className="shrink-0">
                          <Badge tone="info">{a.transfer.direction === "toAndroid" ? (a.transfer.onlyIphone ? "chats from" : "+ chats from") : "from"} {a.transfer.fromDevice || (ios ? "Android" : "iPhone")}</Badge>
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 truncate text-[12.5px] text-fg-3">{details.join("  ·  ")}</div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {a.restorable && <Button size="sm" variant="ghost" icon={RotateCcw} onClick={() => setRestoring(a)}>Restore</Button>}
                    <Button size="sm" icon={ArrowUpRight} onClick={act(() => api.openArchive(a.index))}>Open</Button>
                    <RowMenu items={menuFor(a)} label={`More for ${name}`} />
                  </div>
                </div>
                <AnimatePresence initial={false}>
                  {asking && (
                    <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                      <div className="mx-5 mb-4 flex items-center gap-3 rounded-xl bg-danger/[0.07] px-4 py-3 shadow-[inset_0_0_0_1px_rgb(240_82_79/0.22)]">
                        <Trash2 className="size-4 shrink-0 text-[#ff8c89]" />
                        <div className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-[#ffc2c0]">
                          <b className="font-semibold">Delete this archive?</b> It goes to the Recycle Bin
                          {!!a.media?.bytes && <> ({fmtBytes(a.media.bytes)})</>}, so you can still get it back from there.
                        </div>
                        <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(null)}>Cancel</Button>
                        <Button size="sm" variant="danger" icon={Trash2} loading={busy} onClick={() => remove(a)}>Delete</Button>
                      </div>
                    </motion.div>
                  )}
                  {naming === a.folder && a.contacts && (
                    <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                      <div className="mx-5 mb-4"><AddContacts jobDir={a.dir} contacts={a.contacts} onClose={() => setNaming(null)} /></div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </motion.div>
            );
          })}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}
