import { useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight } from "lucide-react";
import { PageHeader, Mono } from "../components/ui";
import { cx } from "../lib/format";

const FAQ: { section: string; items: { q: string; a: ReactNode }[] }[] = [
  {
    section: "Moving to a new phone",
    items: [
      { q: "How do I move my chats to a new phone?", a: <>Open <b>Move chats</b> in the sidebar, pick the phone your chats are on (<b>From</b>) and the phone they're going to (<b>To</b>): iPhone or Android for each. Each phone you pick shows a short walkthrough of what you'll do on it. Press <b>Start</b> for a checklist: back up, move the chats, then restore. For each phone, pick a saved backup or <b>Make a new backup</b>; a new one is selected for you when you come back.</> },
      { q: "Do both phones need a backup first?", a: <><b>iPhone → Android:</b> back up the Android phone (WhatsApp set up with the <b>64-digit key</b> backup; it can be empty) and the iPhone. The iPhone chats go into the Android backup. <b>Android → iPhone:</b> back up the Android phone; the iPhone is backed up for you when the move starts. <b>Android → Android</b> and <b>iPhone → iPhone:</b> back up the old phone, then restore that backup onto the new one. Nothing on either phone changes until the last step.</> },
      { q: "Why do chats show numbers instead of names after moving?", a: <>WhatsApp shows names from the phone's own <b>Contacts</b> app, and moving chats doesn't move an address book. So every backup also saves the phone's contacts (names and numbers; the <b>Contacts</b> switch on the backup screen), and moving chats brings them along. <b>To Android:</b> Restore adds them straight into the phone's Contacts, kept on the phone (not your Google account); numbers it already has are skipped. Chats already restored? In <b>Archives</b>, open the moved archive's <b>⋯ → Add contact names to a phone</b>. Let WhatsApp see your contacts when it asks. If a phone doesn't allow it, the names file goes to its <b>Download</b> folder to open there instead. <b>To iPhone:</b> an iPhone doesn't let a PC add contacts over the cable, so the file (<i>Contacts from Android.vcf</i>) is in the archive folder: email it to yourself and open it on the iPhone (<b>Add All Contacts</b>), or import it at icloud.com/contacts. Only people with a phone number can be added; WhatsApp contacts shown by a hidden ID have none. <b>iPhone → iPhone</b> needs none of this: the full backup brings the contacts along.</> },
    ],
  },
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
      { q: "How do I back up my iPhone?", a: <>In <b>New Backup → iPhone</b>, keep <b>Connected iPhone</b> selected, plug the iPhone in, tap <b>Trust</b> on it and click <b>Find iPhone</b>. WA-Vault makes the full backup itself (the same one Apple Devices' Back Up Now makes) and reads WhatsApp from it; nothing on the iPhone changes. Keep it connected and unlocked; the first backup can take 10–30 minutes. Leave <b>Keep a restorable copy</b> on to be able to restore the iPhone from that archive later. Already have a backup from iTunes or Apple Devices? Choose <b>Backup on this PC</b>; WA-Vault finds them in <Mono>%USERPROFILE%\Apple\MobileSync\Backup</Mono> and <Mono>%APPDATA%\Apple Computer\MobileSync\Backup</Mono>.</> },
      { q: "Which password does it want?", a: <>The <b>backup encryption password</b> set in iTunes or Apple Devices when “Encrypt local backup” was turned on, not your Apple ID or phone passcode. If the iPhone doesn't encrypt its backups, no password is needed.</> },
      { q: "How do I restore my iPhone from an archive?", a: <>In <b>Archives</b> click <b>Restore</b> on the iPhone archive, connect the iPhone and click <b>Find iPhone</b>. Turn off <b>Find My</b> first (Apple requires it) and enter the backup password if it's encrypted; WA-Vault checks it before anything is sent. A restore replaces <b>everything</b> on the iPhone with that backup, and the iPhone must have the same or a newer iOS than the one the backup was made on. Keep it connected and WA-Vault open until it restarts; Cancel isn't offered once the iPhone is being restored. The saved backup in the archive is never changed, so you can restore from it again. Prefer Apple Devices? Use <b>Copy the backup for their Restore Backup instead</b>.</> },
      { q: "Can I move my Android chats to an iPhone?", a: <>Yes. Back up the Android phone first, then open <b>Move chats → Android → iPhone</b> (or in <b>Archives</b>, <b>⋯ → Move to iPhone</b> on the Android archive). You need WhatsApp set up on the iPhone with the <b>same number</b>, and <b>Find My</b> turned off. If Apple's iPhone driver isn't on this PC, <b>Find iPhone</b> offers to install it. WA-Vault backs up the iPhone, adds the chats to that backup and restores it; chats already on the iPhone are kept. Don't use the iPhone until it's done: anything new on it during the move isn't kept. An untouched copy of the iPhone's backup stays in the archive folder.</> },
      { q: "Move to iPhone stopped during the restore", a: <>The merged backup is already saved in <b>Archives</b> (marked “from Android”). Click <b>Restore</b> on it with the iPhone connected and WA-Vault restores it again. The backup from before the move is in that archive's <Mono>iPhoneBackup-original</Mono> folder.</> },
      { q: "Do I need Apple Devices or iTunes?", a: <>You don't need to open either: WA-Vault backs up and restores the iPhone itself. It only needs Apple's iPhone driver, which comes with them. If it's missing, <b>Find iPhone</b> shows <b>Install iPhone driver</b>: WA-Vault installs Apple Devices (Apple's free app, about 240 MB) from the Microsoft Store and starts it once to set up the driver. Windows may ask for permission. WA-Vault doesn't include Apple's driver itself because Apple doesn't allow it to be passed on.</> },
      { q: "Can I move my iPhone chats to Android?", a: <>Yes, without installing an old WhatsApp. Back up the Android phone first (with its <b>64-digit key</b>). Then open <b>Move chats → iPhone → Android</b>. Or in <b>Archives</b>, use <b>⋯ → Move to Android</b> on an iPhone archive and pick the Android archive, or <b>⋯ → Add iPhone chats</b> on the Android archive and choose the connected iPhone or an iPhone archive. WA-Vault adds the iPhone chats to that Android backup, locks it again with the same key and saves it as a new archive (“+ chats from …”); neither phone changes. Then on the Android phone clear WhatsApp's data (Settings → Apps → WhatsApp → Storage), click <b>Restore</b> on the new archive, open WhatsApp, verify your number and enter the key. Use a fresh Android archive: messages the Android phone got after it was made won't be in the restored backup.</> },
      { q: "Can the Android phone get only the iPhone chats?", a: <>Yes: turn on <b>Only the iPhone chats</b> in Move to Android. The Android backup's own person and group chats, with their messages and media, are left out of the new backup, so after the restore WhatsApp shows just the iPhone chats. WhatsApp's own setup in that backup (its key, header and layout, the contact list it keeps, channels and status updates) is kept, because that's what makes the phone accept it. The Android chats aren't lost: they stay in the original archive, where you can still open them. Restoring a backup on Android replaces what's on the phone, so with the switch off you get both sets of chats; with it on, only the iPhone ones.</> },
    ],
  },
  {
    section: "Privacy & output",
    items: [
      { q: "Does anything leave my computer?", a: <>No. Your chats, keys and passwords never leave this PC. The one time WA-Vault goes online is if you click <b>Install iPhone driver</b>: Windows then downloads Apple Devices from the Microsoft Store. If you connect over Wi-Fi, it talks directly to your phone on your own network, encrypted. Keys and passwords are passed to the engine over a private pipe, never written to disk, and never shown in the process list.</> },
      { q: "How do I delete an archive?", a: <>In <b>Archives</b> click <b>⋯</b> on its row, choose <b>Delete…</b>, then <b>Delete</b>. The folder goes to the Windows <b>Recycle Bin</b>, so you can put it back from there until the bin is emptied. If it's too big for the Recycle Bin, Windows asks before deleting it for good. Archives can't be deleted while a backup, move or restore is running.</> },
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
