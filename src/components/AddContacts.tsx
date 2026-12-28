import { useEffect, useState } from "react";
import { Check, RefreshCw, Smartphone, Users, X } from "lucide-react";
import { Button, Spinner } from "./ui";
import { api, isTauri, pickDevice, type AndroidDevice, type ArchiveContacts, type PhoneContactsResult } from "../lib/engine";

type Phase = "finding" | "none" | "unauthorized" | "ready" | "adding" | "done" | "error";

const whose = (from?: ArchiveContacts["from"]) => from === "iPhone" ? "from the iPhone" : from === "Android" ? "from the Android phone" : "saved from the old phone";

/** Puts an archive's saved contact names into the connected Android phone's Contacts, for a phone whose chats are
 *  already restored. WhatsApp shows names only from Contacts. */
export default function AddContacts({ jobDir, contacts, onClose }: {
  jobDir: string; contacts: Pick<ArchiveContacts, "count" | "from">; onClose?: () => void;
}) {
  const [phase, setPhase] = useState<Phase>("finding");
  const [device, setDevice] = useState<AndroidDevice | null>(null);
  const [result, setResult] = useState<PhoneContactsResult | null>(null);
  const [err, setErr] = useState("");

  const find = async () => {
    setPhase("finding"); setErr("");
    try {
      const res = isTauri ? await api.detect()
        : await new Promise<{ devices: AndroidDevice[] }>((r) => setTimeout(() => r({ devices: [{ serial: "R5CT30XXXXX", state: "device", manufacturer: "samsung", model: "Galaxy Note10+", android: "12" }] }), 700));
      const ready = pickDevice(res.devices.filter((d) => d.state === "device"));
      setDevice(ready ?? null);
      setPhase(ready ? "ready" : res.devices.some((d) => d.state === "unauthorized") ? "unauthorized" : "none");
    } catch (e) { setErr(String(e)); setPhase("error"); }
  };
  useEffect(() => { find(); }, []);

  const add = async () => {
    setPhase("adding"); setErr("");
    try {
      const res = isTauri ? await api.addContacts(jobDir, device?.serial ?? null)
        : await new Promise<PhoneContactsResult>((r) => setTimeout(() => r({ file: "Contacts from iPhone.vcf", count: contacts.count, from: "iPhone", added: Math.max(contacts.count - 2, 0), skipped: Math.min(2, contacts.count) }), 1600));
      setResult(res); setPhase("done");
    } catch (e) { setErr(String(e)); setPhase("error"); }
  };

  const names = `${contacts.count.toLocaleString()} name${contacts.count === 1 ? "" : "s"}`;
  return (
    <div className="flex items-start gap-3 rounded-xl bg-white/[0.025] px-4 py-3.5 shadow-[inset_0_0_0_1px_var(--color-line)]">
      <Users className="mt-0.5 size-4 shrink-0 text-accent" />
      <div className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-fg-3" aria-live="polite">
        {phase === "done" && result ? (
          <>
            <div className="flex items-center gap-1.5 font-medium text-fg">
              <Check className="size-3.5 text-accent" strokeWidth={3} />
              {result.added ? `${result.added.toLocaleString()} name${result.added === 1 ? "" : "s"} added to the phone's Contacts`
                : result.remote ? "Names file copied to the phone" : "The names are already on the phone"}
            </div>
            {!!result.skipped && <>{result.skipped.toLocaleString()} {result.skipped === 1 ? "was" : "were"} already there. </>}
            {result.remote ? (
              <>The phone didn't let WA-Vault add {result.added ? "the rest" : "them"} directly: open <b className="text-fg-2">My Files → Download</b>, tap <b className="text-fg-2">{result.file}</b> and open it with Contacts.</>
            ) : (
              <>Open WhatsApp: names show once it has access to contacts (Settings → Apps → WhatsApp → Permissions → Contacts → Allow). Still numbers? In WhatsApp tap the new-chat button → ⋮ → <b className="text-fg-2">Refresh</b>.</>
            )}
          </>
        ) : (
          <>
            <div className="font-medium text-fg">Add {names} {whose(contacts.from)} to this phone's Contacts</div>
            {phase === "finding" && "Looking for the Android phone…"}
            {phase === "none" && "Plug in the Android phone with USB debugging on, and unlock it."}
            {phase === "unauthorized" && "Tap Allow on the phone's USB debugging prompt, then try again."}
            {phase === "ready" && device && (
              <>
                <span className="flex items-center gap-1">
                  <Smartphone className="size-3.5 text-android" /><span className="capitalize text-fg-2">{device.manufacturer} {device.model}</span>
                </span>
                Kept on the phone only, not your Google account. Names it already has are skipped.
              </>
            )}
            {phase === "adding" && <span className="inline-flex items-center gap-1.5"><Spinner className="size-3.5" />Adding names. This takes about a second each; keep the phone connected.</span>}
            {phase === "error" && <span className="selectable text-[#ff8c89]">{err}</span>}
          </>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {phase === "ready" && <Button size="sm" variant="primary" icon={Users} onClick={add}>Add names</Button>}
        {(phase === "none" || phase === "unauthorized" || phase === "error") && <Button size="sm" icon={RefreshCw} onClick={find}>Try again</Button>}
        {onClose && phase !== "adding" && (
          <Button size="sm" variant="ghost" icon={phase === "done" ? undefined : X} onClick={onClose}>{phase === "done" ? "Done" : "Close"}</Button>
        )}
      </div>
    </div>
  );
}
