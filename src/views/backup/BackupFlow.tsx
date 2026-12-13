import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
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

export default function BackupFlow({ run, settings, onFinished }: {
  run: ReturnType<typeof useEngineRun>; settings: Settings; onFinished: () => void;
}) {
  const [step, setStep] = useState<Step>(run.state.running ? 3 : run.state.result ? 4 : 0);
  const [dir, setDir] = useState(1);
  const [platform, setPlatform] = useState<Platform>(run.state.platform);
  const last = useRef<BackupOptions | null>(null);

  const go = (s: Step) => { setDir(s > step ? 1 : -1); setStep(s); };

  useEffect(() => {
    if (run.state.result && step === 3) { go(4); onFinished(); }
  }, [run.state.result]);

  const start = (opts: BackupOptions) => { last.current = opts; go(3); run.start(opts); };

  return (
    <div>
      <div className="mb-8 flex items-center justify-between">
        <Stepper step={step} />
        <span className="text-[12px] text-fg-4">{step > 0 && (platform === "android" ? "Android" : "iPhone")}</span>
      </div>
      <AnimatePresence mode="wait" custom={dir} initial={false}>
        <motion.div key={step} custom={dir} variants={page} initial="initial" animate="animate" exit="exit">
          {step === 0 && <DeviceSelect onPick={(p) => { setPlatform(p); go(1); }} />}
          {step === 1 && <Guide platform={platform} onBack={() => go(0)} onDone={() => go(2)} />}
          {step === 2 && platform === "android" && <AndroidSetup settings={settings} onBack={() => go(1)} onStart={start} />}
          {step === 2 && platform === "ios" && <IosSetup settings={settings} onBack={() => go(1)} onStart={start} />}
          {step === 3 && (
            <Progress run={run.state} onCancel={run.cancel} onBack={() => go(2)}
              onRetry={() => last.current && start(last.current)} />
          )}
          {step === 4 && run.state.result && <Success run={run.state} onNew={() => go(0)} />}
        </motion.div>
      </AnimatePresence>
    </div>
  );
}
