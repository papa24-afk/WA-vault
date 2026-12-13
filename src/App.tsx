import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import TitleBar from "./components/TitleBar";
import Sidebar, { type View } from "./components/Sidebar";
import BackupFlow from "./views/backup/BackupFlow";
import Archives from "./views/Archives";
import Settings from "./views/Settings";
import Help from "./views/Help";
import { useEngineRun } from "./lib/engine";
import { useSettings } from "./lib/settings";

const TITLES: Record<View, string> = { backup: "New Backup", archives: "Archives", settings: "Settings", help: "Help" };

export default function App() {
  const [view, setView] = useState<View>("backup");
  const [archiveCount, setArchiveCount] = useState(0);
  const { settings, update } = useSettings();
  const run = useEngineRun(); // lives here so a running backup survives page switches

  return (
    <div className="flex h-full flex-col">
      <TitleBar title={TITLES[view]} />
      <div className="flex min-h-0 flex-1">
        <Sidebar view={view} onChange={setView} archiveCount={archiveCount} />
        <main className="ambient grain relative flex-1 overflow-y-auto">
          <AnimatePresence mode="wait">
            <motion.div key={view} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.35, ease: [0.16, 1, 0.3, 1] } }}
              exit={{ opacity: 0, transition: { duration: 0.12 } }} className="relative mx-auto max-w-[1040px] px-10 pb-16 pt-8">
              {view === "backup" && <BackupFlow run={run} settings={settings} onFinished={() => setArchiveCount((c) => c + 1)} />}
              {view === "archives" && <Archives outDir={settings.outDir} onNew={() => setView("backup")} onCount={setArchiveCount} />}
              {view === "settings" && <Settings settings={settings} update={update} />}
              {view === "help" && <Help />}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
    </div>
  );
}
