import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUpRight, FolderOpen, Archive as ArchiveIcon, RefreshCw, Smartphone, Apple, Plus, RotateCcw, ArrowRightLeft, Trash2 } from "lucide-react";
import Restore from "./Restore";
import Transfer from "./Transfer";
import ToAndroid from "./ToAndroid";
import { Badge, Button, PageHeader, Spinner, stagger } from "../components/ui";
import { api, isTauri, type Archive } from "../lib/engine";
import { fmtBytes, fmtDate, n } from "../lib/format";

export const DEMO: Archive[] = [
  { dir: "", index: "", folder: "2026-12-03_101500_Galaxy-S23", platform: "android", createdAt: "2026-12-03T10:15:00", engine: "builtin",
    device: { name: "Samsung Galaxy S23" }, stats: { chats: 184, messages: 96231 }, media: { files: 12408, bytes: 8.4e9 }, restorable: true,
    movable: true, plainDb: true },
  { dir: "", index: "", folder: "2026-11-20_183000_Kwames-iPhone", platform: "ios", createdAt: "2026-11-20T18:30:00", engine: "builtin",
    device: { name: "Kwame's iPhone" }, stats: { chats: 92, messages: 41870 }, media: { files: 5310, bytes: 3.1e9 }, restorable: true,
    iphoneChats: true, plainDb: true },
];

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

  return (
    <div>
      <PageHeader title="Archives" subtitle={<>Everything WA-Vault has saved in <span className="selectable font-mono text-[12.5px] text-fg-2">{outDir || "…"}</span></>}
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
            return (
              <motion.div key={a.folder} {...stagger(i, 0.04)} exit={{ opacity: 0, height: 0, transition: { duration: 0.25 } }} className="overflow-hidden">
              <div className="group flex items-center gap-4 px-4 py-3.5 hover:bg-white/[0.02]">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-white/[0.05] text-fg-2 shadow-[inset_0_0_0_1px_var(--color-line)]">
                  {ios ? <Apple className="size-[18px]" /> : <Smartphone className="size-[18px] text-android" />}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-[13.5px] font-medium">{a.device?.name || a.folder}</span>
                    {a.transfer && <Badge tone="info">{a.transfer.direction === "toAndroid" ? (a.transfer.onlyIphone ? "chats from" : "+ chats from") : "from"} {a.transfer.fromDevice || (ios ? "Android" : "iPhone")}</Badge>}
                  </div>
                  <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[12px] text-fg-3 [&>span]:whitespace-nowrap">
                    <span>{fmtDate(a.createdAt)}</span>
                    <span>{n(a.stats?.chats)} chats</span>
                    <span>{n(a.stats?.messages)} messages</span>
                    {!!a.media?.bytes && <span>{fmtBytes(a.media.bytes)} media</span>}
                  </div>
                  {(a.movable || (!ios && a.restorable) || (ios && a.iphoneChats)) && (
                    <div className="-ml-2.5 mt-1.5 flex flex-wrap gap-1 opacity-70 transition-opacity group-hover:opacity-100">
                      {a.movable && <Button size="sm" variant="ghost" icon={ArrowRightLeft} onClick={() => setMoving(a)}>Move to iPhone</Button>}
                      {!ios && a.restorable && <Button size="sm" variant="ghost" icon={Apple} onClick={() => setAdding({ archive: a })}>Add iPhone chats</Button>}
                      {ios && a.iphoneChats && <Button size="sm" variant="ghost" icon={ArrowRightLeft} onClick={() => setAdding({ fromIos: a })}>Move to Android</Button>}
                    </div>
                  )}
                </div>
                <div className="flex shrink-0 gap-1 opacity-70 transition-opacity group-hover:opacity-100">
                  <Button size="sm" variant="ghost" icon={FolderOpen} onClick={act(() => api.reveal(a.index))}>Show</Button>
                  {a.restorable && <Button size="sm" variant="ghost" icon={RotateCcw} onClick={() => setRestoring(a)}>Restore</Button>}
                  <Button size="sm" icon={ArrowUpRight} onClick={act(() => api.openArchive(a.index))}>Open</Button>
                  <button onClick={() => setConfirming(asking ? null : a.folder)} title="Delete" aria-label={`Delete ${a.device?.name || a.folder}`}
                    className="grid size-8 place-items-center rounded-lg text-fg-3 transition-colors hover:bg-danger/10 hover:text-[#ff8c89] cursor-pointer">
                    <Trash2 className="size-4" />
                  </button>
                </div>
              </div>
              <AnimatePresence initial={false}>
                {asking && (
                  <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                    <div className="mx-4 mb-3.5 flex items-center gap-3 rounded-xl bg-danger/[0.07] px-4 py-3 shadow-[inset_0_0_0_1px_rgb(240_82_79/0.22)]">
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
