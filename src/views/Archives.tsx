import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { ArrowUpRight, FolderOpen, Archive as ArchiveIcon, RefreshCw, Smartphone, Apple, Plus, RotateCcw } from "lucide-react";
import Restore from "./Restore";
import { Button, PageHeader, Spinner, stagger } from "../components/ui";
import { api, isTauri, type Archive } from "../lib/engine";
import { fmtBytes, fmtDate, n } from "../lib/format";

const DEMO: Archive[] = [
  { dir: "", index: "", folder: "2026-12-03_101500_Galaxy-S23", platform: "android", createdAt: "2026-12-03T10:15:00", engine: "builtin",
    device: { name: "Samsung Galaxy S23" }, stats: { chats: 184, messages: 96231 }, media: { files: 12408, bytes: 8.4e9 }, restorable: true },
  { dir: "", index: "", folder: "2026-11-20_183000_Kwames-iPhone", platform: "ios", createdAt: "2026-11-20T18:30:00", engine: "builtin",
    device: { name: "Kwame's iPhone" }, stats: { chats: 92, messages: 41870 }, media: { files: 5310, bytes: 3.1e9 }, restorable: true },
];

export default function Archives({ outDir, onNew, onCount }: { outDir: string; onNew: () => void; onCount: (n: number) => void }) {
  const [items, setItems] = useState<Archive[] | null>(null);
  const [err, setErr] = useState("");
  const [restoring, setRestoring] = useState<Archive | null>(null);

  const load = async () => {
    setItems(null);
    const list = isTauri ? await api.listArchives(outDir).catch(() => []) : DEMO;
    setItems(list);
    onCount(list.length);
  };
  useEffect(() => { if (outDir) load(); }, [outDir]);

  const act = (fn: () => Promise<void>) => async () => { setErr(""); if (!isTauri) return; try { await fn(); } catch (e) { setErr(String(e)); } };

  if (restoring) return <Restore archive={restoring} onBack={() => { setRestoring(null); load(); }} />;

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
          {items.map((a, i) => {
            const ios = a.platform === "ios";
            return (
              <motion.div key={a.folder} {...stagger(i, 0.04)} className="group flex items-center gap-4 px-4 py-3.5 hover:bg-white/[0.02]">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-white/[0.05] text-fg-2 shadow-[inset_0_0_0_1px_var(--color-line)]">
                  {ios ? <Apple className="size-[18px]" /> : <Smartphone className="size-[18px] text-android" />}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13.5px] font-medium">{a.device?.name || a.folder}</div>
                  <div className="mt-0.5 flex gap-3 text-[12px] text-fg-3">
                    <span>{fmtDate(a.createdAt)}</span>
                    <span>{n(a.stats?.chats)} chats</span>
                    <span>{n(a.stats?.messages)} messages</span>
                    {!!a.media?.bytes && <span>{fmtBytes(a.media.bytes)} media</span>}
                  </div>
                </div>
                <div className="flex gap-1 opacity-70 transition-opacity group-hover:opacity-100">
                  <Button size="sm" variant="ghost" icon={FolderOpen} onClick={act(() => api.reveal(a.index))}>Show</Button>
                  {a.restorable && <Button size="sm" variant="ghost" icon={RotateCcw} onClick={() => setRestoring(a)}>Restore</Button>}
                  <Button size="sm" icon={ArrowUpRight} onClick={act(() => api.openArchive(a.index))}>Open</Button>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </div>
  );
}
