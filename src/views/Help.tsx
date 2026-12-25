import { useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight } from "lucide-react";
import { PageHeader, Mono } from "../components/ui";
import { cx } from "../lib/format";

const FAQ: { section: string; items: { q: string; a: ReactNode }[] }[] = [
  {
    section: "Android",
    items: [
      { q: "Where do I get the 64-digit key?", a: <>In WhatsApp open <b>Settings → Chats → Chat backup → End-to-end encrypted backup</b>, turn it on and pick <b>Use 64-digit encryption key instead</b>. WhatsApp shows the key once. Save it somewhere safe, then tap <b>Back up</b>. If you chose a password instead, turn encryption off and on again with a key. Without root, a password-protected backup can't be opened offline.</> },
      { q: "How do I turn on USB debugging?", a: <>Open <b>Settings → About phone</b> and tap <b>Build number</b> seven times. Then go to <b>Settings → System → Developer options</b> and enable <b>USB debugging</b>. The setup guide shows where these are on Samsung, Xiaomi and Oppo phones; or type <b>Build number</b> in the search bar of the phone's Settings. When you plug in, accept the <i>Allow USB debugging?</i> prompt on the phone.</> },
      { q: "Can I connect without a cable?", a: <>Yes, on Android 11 or newer. Put the phone and this PC on the same Wi-Fi, open <b>Developer options → Wireless debugging</b>, turn it on and tap <b>Pair device with pairing code</b>. In WA-Vault choose <b>Wi-Fi</b> and enter the 6-digit code. You only pair once; next time use <b>Already paired</b>. A cable is still faster for copying lots of media.</> },
      { q: "Wi-Fi pairing doesn't find my phone", a: <>Type the address shown on the phone instead. The <b>pairing window</b> and the <b>Wireless debugging screen</b> show different ports, and both change over time. If it still fails: guest and public Wi-Fi often block devices from seeing each other, a VPN can get in the way, and Windows may ask you to allow <Mono>adb.exe</Mono> on private networks.</> },
      { q: "It says “Check your phone” forever", a: <>Unlock the phone and look for the authorisation prompt. If it never appears, revoke USB debugging authorisations in Developer options, unplug, and plug back in. Some cables are charge-only, so try another one.</> },
      { q: "“No backup found”", a: <>WA-Vault looks in <Mono>Android/media/com.whatsapp/WhatsApp/Databases</Mono>. Run a backup in WhatsApp first. Only <Mono>crypt15</Mono> (64-digit key) backups can be decrypted without root.</> },
    ],
  },
  {
    section: "iPhone",
    items: [
      { q: "How do I make a backup on this PC?", a: <>Install <b>Apple Devices</b> (or iTunes), connect the iPhone, choose <b>Back up all of the data on your iPhone to this computer</b> and click <b>Back Up Now</b>. Backups live in <Mono>%USERPROFILE%\Apple\MobileSync\Backup</Mono> or <Mono>%APPDATA%\Apple Computer\MobileSync\Backup</Mono>; WA-Vault finds both automatically.</> },
      { q: "Which password does it want?", a: <>The <b>backup encryption password</b> you set when you ticked “Encrypt local backup”, not your Apple ID or phone passcode. Unencrypted backups need no password.</> },
    ],
  },
  {
    section: "Privacy & output",
    items: [
      { q: "Does anything leave my computer?", a: <>No. WA-Vault never uses the internet. If you connect over Wi-Fi, it talks directly to your phone on your own network, encrypted. Keys and passwords are passed to the engine over a private pipe, never written to disk, and never shown in the process list.</> },
      { q: "What's in the output folder?", a: <><Mono>index.html</Mono> (open this), <Mono>chats/</Mono>, the media, optionally the decrypted database, and <Mono>manifest.json</Mono> with device info and SHA-256 hashes for chain of custody.</> },
      { q: "Why does decrypting happen before pulling media?", a: <>So that a mistyped key fails in seconds, instead of after copying gigabytes of photos.</> },
    ],
  },
];

export default function Help() {
  const [open, setOpen] = useState<string | null>(FAQ[0].items[0].q);
  return (
    <div className="max-w-[720px]">
      <PageHeader title="Help" subtitle="Short answers to the things that usually go wrong." />
      <div className="space-y-7">
        {FAQ.map((g) => (
          <section key={g.section}>
            <h3 className="mb-2 px-1 text-[12px] font-medium text-fg-3">{g.section}</h3>
            <div className="surface divide-y divide-line overflow-hidden rounded-xl">
              {g.items.map(({ q, a }) => {
                const on = open === q;
                return (
                  <div key={q}>
                    <button onClick={() => setOpen(on ? null : q)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-white/[0.02] cursor-pointer">
                      <ChevronRight className={cx("size-4 shrink-0 text-fg-3 transition-transform duration-300", on && "rotate-90")} />
                      <span className="text-[13.5px] font-medium">{q}</span>
                    </button>
                    <AnimatePresence initial={false}>
                      {on && (
                        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                          transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }} className="overflow-hidden">
                          <div className="selectable px-11 pb-4 text-[13px] leading-relaxed text-fg-2">{a}</div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
