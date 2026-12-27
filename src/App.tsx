import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import TitleBar from "./components/TitleBar";
import Sidebar, { type View } from "./components/Sidebar";
import BackupFlow from "./views/backup/BackupFlow";
import Archives from "./views/Archives";
import MoveChats, { type MoveDir, type MovePicks } from "./views/MoveChats";
import Settings from "./views/Settings";
import Help from "./views/Help";
import { useEngineRun, type Platform } from "./lib/engine";
import { useSettings } from "./lib/settings";

const TITLES: Record<View, string> = { backup: "New Backup", move: "Move chats", archives: "Archives", settings: "Settings", help: "Help" };

export default function App() {
  const [view, setView] = useState<View>("backup");
  const [archiveCount, setArchiveCount] = useState(0);
  const { settings, update } = useSettings();
  const run = useEngineRun(); // lives here so a running backup survives page switches
  // Move chats: the chosen direction, and a backup started from there (which phone, and that it should lead back).
  const [moveDir, setMoveDir] = useState<MoveDir | null>(null);
  const [preset, setPreset] = useState<Platform | null>(null);
  const [backToMove, setBackToMove] = useState(false);
  // The backups chosen in Move chats; kept here so they survive going to New Backup and back.
  const [picks, setPicks] = useState<MovePicks>({ android: "", ios: "" });

  const nav = (v: View) => {
    if (v !== view) { setPreset(null); setBackToMove(false); }
    setView(v);
  };
  const backupFor = (p: Platform) => { setPreset(p); setBackToMove(true); setView("backup"); };
  // Back from New Backup to Move chats. After a finished backup, that new archive becomes the chosen one.
  const backFromBackup = (finished: boolean) => {
    const folder = run.state.result?.jobDir?.split(/[\\/]/).filter(Boolean).pop();
    if (finished && folder) setPicks((p) => ({ ...p, [run.state.platform]: folder }));
    setPreset(null); setBackToMove(false); setView("move");
  };

  return (
    <div className="flex h-full flex-col">
      <TitleBar title={TITLES[view]} />
      <div className="flex min-h-0 flex-1">
        <Sidebar view={view} onChange={nav} archiveCount={archiveCount} />
        <main className="ambient grain relative flex-1 overflow-y-auto">
          <AnimatePresence mode="wait">
            <motion.div key={view} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.35, ease: [0.16, 1, 0.3, 1] } }}
              exit={{ opacity: 0, transition: { duration: 0.12 } }} className="relative mx-auto max-w-[1040px] px-10 pb-16 pt-8">
              {view === "backup" && (
                <BackupFlow run={run} settings={settings} preset={preset} onFinished={() => setArchiveCount((c) => c + 1)}
                  onMove={() => nav("move")}
                  onContinue={backToMove ? backFromBackup : undefined} />
              )}
              {view === "move" && (
                <MoveChats outDir={settings.outDir} dir={moveDir} onDir={setMoveDir} onBackup={backupFor}
                  picks={picks} onPick={(p, folder) => setPicks((cur) => ({ ...cur, [p]: folder }))} />
              )}
              {view === "archives" && <Archives outDir={settings.outDir} onNew={() => nav("backup")} onCount={setArchiveCount} />}
              {view === "settings" && <Settings settings={settings} update={update} />}
              {view === "help" && <Help />}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
    </div>
  );
}
