import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRightLeft } from "lucide-react";
import Stepper from "../../components/Stepper";
import DeviceSelect from "./DeviceSelect";
import Guide from "./Guide";
import AndroidSetup from "./AndroidSetup";
import IosSetup from "./IosSetup";
import Progress from "./Progress";
import Success from "./Success";
import type { BackupOptions, Platform, useEngineRun } from "../../lib/engine";
import type { Settings } from "../../lib/settings";

// 0 Device · 1 Prepare (guide) · 2 Configure · 3 Extract · 4 Done
type Step = 0 | 1 | 2 | 3 | 4;

const page = {
  initial: (dir: number) => ({ opacity: 0, x: dir * 28, filter: "blur(4px)" }),
  animate: { opacity: 1, x: 0, filter: "blur(0px)", transition: { duration: 0.5, ease: [0.16, 1, 0.3, 1] as const } },
  exit: (dir: number) => ({ opacity: 0, x: dir * -20, filter: "blur(4px)", transition: { duration: 0.2 } }),
};

export default function BackupFlow({ run, settings, onFinished, preset, onMove, onContinue }: {
  run: ReturnType<typeof useEngineRun>; settings: Settings; onFinished: () => void;
  /** Opened from Move chats: start at this phone's guide. */
  preset?: Platform | null;
  /** Open Move chats. */
  onMove?: () => void;
  /** Set when this backup is a step of Move chats: leads back there (`finished`: from the done screen). */
  onContinue?: (finished: boolean) => void;
}) {
  const [step, setStep] = useState<Step>(run.state.running ? 3 : preset ? 1 : run.state.result ? 4 : 0);
  const [dir, setDir] = useState(1);
  const [platform, setPlatform] = useState<Platform>(run.state.running ? run.state.platform : preset ?? run.state.platform);
  const last = useRef<BackupOptions | null>(null);

  const go = (s: Step) => { setDir(s > step ? 1 : -1); setStep(s); };

  useEffect(() => {
    if (run.state.result && step === 3) { go(4); onFinished(); }
  }, [run.state.result]);

  const start = (opts: BackupOptions) => { last.current = opts; go(3); run.start(opts); };

  return (
    <div>
      {onContinue && step < 4 && (
        <div className="mb-5 flex items-center gap-3 rounded-xl bg-[#a578f7]/[0.08] px-4 py-2.5 text-[12.5px] text-fg-2 shadow-[inset_0_0_0_1px_rgb(165_120_247/0.25)]">
          <ArrowRightLeft className="size-4 shrink-0 text-[#c4a5fb]" />
          <span className="flex-1">Moving chats: back up the {platform === "android" ? "Android phone" : "iPhone"} here, then you'll go back to the next step.</span>
          <button onClick={() => onContinue(false)} className="text-[12px] font-medium text-fg-3 hover:text-fg-2 cursor-pointer">Back to Move chats</button>
        </div>
      )}
      <div className="mb-8 flex items-center justify-between">
        <Stepper step={step} />
        <span className="text-[12px] text-fg-4">{step > 0 && (platform === "android" ? "Android" : "iPhone")}</span>
      </div>
      <AnimatePresence mode="wait" custom={dir} initial={false}>
        <motion.div key={step} custom={dir} variants={page} initial="initial" animate="animate" exit="exit">
          {step === 0 && <DeviceSelect onPick={(p) => { setPlatform(p); go(1); }} onMove={onMove} />}
          {step === 1 && <Guide platform={platform} onBack={() => go(0)} onDone={() => go(2)} />}
          {step === 2 && platform === "android" && <AndroidSetup settings={settings} onBack={() => go(1)} onStart={start} />}
          {step === 2 && platform === "ios" && <IosSetup settings={settings} onBack={() => go(1)} onStart={start} />}
          {step === 3 && (
            <Progress run={run.state} onCancel={run.cancel} onBack={() => go(2)}
              onRetry={() => last.current && start(last.current)} />
          )}
          {step === 4 && run.state.result && <Success run={run.state} onNew={() => go(0)} onContinue={onContinue && (() => onContinue(true))} />}
        </motion.div>
      </AnimatePresence>
    </div>
  );
}
