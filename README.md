<div align="center">
  <img src="app-icon.svg" alt="WA-Vault Logo" width="110" height="110" />
  <h1>WA-Vault</h1>
  <p>
    <strong>Offline WhatsApp backup extractor &amp; viewer for Windows</strong><br />
    Android (no root) &amp; iPhone &bull; Portable <code>.exe</code> or installer &bull; 100% local &amp; private
  </p>

  <p>
    <a href="https://github.com/papa24-afk/WA-vault/releases/latest">
      <img src="https://img.shields.io/badge/release-v1.2.0-22c55e?style=for-the-badge&logo=github" alt="Release v1.2.0" />
    </a>
    <img src="https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-0ea5e9?style=for-the-badge&logo=windows" alt="Windows 10/11" />
    <img src="https://img.shields.io/badge/stack-Tauri%202%20%2B%20React%2019%20%2B%20Python-f59e0b?style=for-the-badge" alt="Tauri 2 + React 19 + Python" />
    <img src="https://img.shields.io/badge/network-100%25%20offline-10b981?style=for-the-badge" alt="100% Offline" />
  </p>

  <p>
    <a href="#-quick-start">Quick Start</a> &bull;
    <a href="#-screenshots">Screenshots</a> &bull;
    <a href="#-how-it-works">How It Works</a> &bull;
    <a href="#-build-from-source">Build from Source</a> &bull;
    <a href="#-limits">Limits</a>
  </p>
</div>

---

## ✨ Why WA-Vault?

- **Single Portable Executable (`~55 MB`)** — The React UI, Python decryption/export engine, Google's ADB, and the WebView2 loader are all packed into `WA-Vault.exe`. Nothing to install, no admin rights required.
- **100% Offline & Private** — Your chats, keys and passwords never leave the PC. The engine only talks to your phone over USB or, if you choose it, your own Wi-Fi (ADB, encrypted), to an iPhone over its cable, or reads iPhone backups on disk. The one time WA-Vault goes online is if you click **Install iPhone driver**: Windows then downloads Apple Devices from the Microsoft Store.
- **No Cable Needed** — On Android 11+, pair once with a 6-digit code and back up or restore over Wi-Fi.
- **Setup That Checks Itself** — Connect the phone and WA-Vault skips the steps you've already done, spots a missing or wrong type of WhatsApp backup, and ticks it off once it's fixed.
- **Fail-Fast Decryption** — Decryption runs **before** pulling gigabytes of media, so a wrong 64-digit key or backup password fails in seconds.
- **Self-Contained HTML Archive** — Generates a clean, browsable local HTML chat viewer with all CSS and JS inlined, plus a `manifest.json` with SHA-256 hashes.
- **Move Chats to a New Phone** — On the **Move chats** page, pick the phone your chats are on and the one they're going to (iPhone → Android, Android → iPhone, Android → Android or iPhone → iPhone). A short walkthrough on a phone that looks like the one you picked shows what to do on it, then a checklist takes you through backing up, moving the chats and restoring. Nothing on either phone changes until the last step, and contact names come along.
  - **Android → iPhone:** WA-Vault backs up the connected iPhone, adds the Android chats and media to WhatsApp inside that backup (keeping the chats already on the iPhone), and restores it. An untouched copy of the iPhone's backup is kept on the PC.
  - **iPhone → Android:** the iPhone chats are added to an Android backup, locked again with the same 64-digit key, and restored to the phone. No old WhatsApp version needed. Optionally take **only the iPhone chats**.
- **iPhone Backup & Restore Built In** — Back up and restore a connected iPhone right from WA-Vault, without opening iTunes or Apple Devices. If Apple's iPhone driver is missing, WA-Vault installs it in one click.
- **Archives in One Place** — Open, restore, move or delete saved backups. Deleted archives go to the Recycle Bin, so they can be put back.

> On first launch, `WA-Vault.exe` unpacks itself once to `%LOCALAPPDATA%\app.wavault.desktop\` and reuses that afterwards; a newer version unpacks fresh and removes the old copy.

---

## 📸 Screenshots

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/01-device-select.png" alt="Device Selection" />
      <p align="center"><sub><b>Device Selection</b> — Choose Android (USB or Wi-Fi + 64-digit key) or iPhone (cable or a backup on this PC)</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/02-android-guide.png" alt="Guided Phone Preparation" />
      <p align="center"><sub><b>Guided Setup</b> — Step-by-step phone preparation with visual instructions</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/03-android-configure.png" alt="Backup Configuration" />
      <p align="center"><sub><b>Configure &amp; Extract</b> — 64-digit key entry, media and contacts toggles</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/04-archives.png" alt="Archives Manager" />
      <p align="center"><sub><b>Archives</b> — Open, restore, move or delete saved backups</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/06-move-chats.png" alt="Move chats" />
      <p align="center"><sub><b>Move Chats</b> — iPhone → Android or Android → iPhone, step by step</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/07-move-checklist.png" alt="Move chats checklist" />
      <p align="center"><sub><b>Checklist</b> — Back up both phones, move the chats, restore</sub></p>
    </td>
  </tr>
</table>

<details>
  <summary>View Settings screen</summary>
  <br />
  <img src="docs/screenshots/05-settings.png" alt="Settings" />
</details>

---

## 🚀 Quick Start

1. From the [**Latest Release**](https://github.com/papa24-afk/WA-vault/releases/latest), download either:
   - **`WA-Vault-Setup-<version>.exe`** — installer: Start menu entry and uninstaller, for your user only, no admin rights.
   - **`WA-Vault.exe`** — portable: just double-click it, nothing to install.
2. Open WA-Vault (Windows 10/11 already includes WebView2).
3. Follow the on-screen guide for **Android** or **iPhone**. Moving to a new phone? Open **Move chats** in the sidebar.

### Connecting over Wi-Fi (Android 11+)

1. Put the phone and the PC on the same Wi-Fi.
2. On the phone: **Developer options → Wireless debugging → On → Pair device with pairing code**. Keep that window open.
3. In WA-Vault choose **Wi-Fi**. The address is usually filled in for you; type the 6-digit code and click **Pair & connect**.

Next time, choose **Already paired**; no code needed. If the phone isn't found automatically (guest networks and some routers block discovery), type the address it shows. A USB cable is still faster for large media libraries.

---

## ⚙️ How It Works

```text
Android: Extract DB (adb pull) → Decrypt (crypt15, 64-digit key) → Pull media → Build archive
iPhone : [Back up the connected iPhone] → Unlock backup (iTunes password) → Extract ChatStorage.sqlite
                → Extract media → Build archive
Restore iPhone: Check iPhone (Find My, iOS version, password) → Stage the saved backup → Restore iPhone
Move to iPhone: Read Android archive → Back up iPhone → Merge chats into ChatStorage.sqlite → Add media
                → Check backup with a second reader + save archive → Restore iPhone
iPhone chats → Android: Decrypt Android archive's crypt15 → Back up iPhone (or use an iPhone archive)
                → Merge chats into msgstore.db → Add media → Re-lock with the same key + read back → New archive
                → (Restore puts it on the Android phone)
```

### iPhone backup and restore, without opening Apple Devices

- **New Backup → iPhone → Connected iPhone** backs the iPhone up over the cable with MobileBackup2 (the same full backup as Apple Devices' Back Up Now), straight into the new archive's `iPhoneBackup/<udid>/`, then reads WhatsApp from it. With **Keep a restorable copy** on, that backup *is* the archive's restorable copy (no second copy); off, it's deleted once the chats are read. Before backing up it checks that WhatsApp is installed and that a password was given if the iPhone encrypts its backups. If reading fails afterwards (for example a mistyped password), the backup is kept so a retry with **Backup on this PC** doesn't have to back up the iPhone again.
- **Backup on this PC** still reads backups made by iTunes or Apple Devices.
- **Archives → Restore** on an iPhone archive restores the connected iPhone from the saved backup. Before anything is sent it checks Find My (must be off), the iOS version (the iPhone's must be the same or newer than the backup's), and the backup password (unlocked locally first). The restore runs from a staging folder of hard links with real copies of `Manifest.plist`, `Manifest.db`, `Info.plist` and `Status.plist`, so nothing the iPhone writes can change the saved backup; the staging folder is removed afterwards. Cancel isn't offered and the window won't close while the iPhone is being restored. **Copy the backup for their Restore Backup instead** keeps the old route through Apple Devices.
- Tests: `python sidecar/tests/test_iphone_direct.py` (simulated iPhone).

### Move chats (guided)

The **Move chats** page in the sidebar starts with two choices: **From** (the phone the chats are on) and **To** (the phone they're going to), iPhone or Android for each. Nothing is preselected. Each pick shows a walkthrough on a drawn phone that looks like the one picked (an Android phone or an iPhone), with the steps to do on it: the WhatsApp backup with a 64-digit key and *Allow USB debugging* on an Android phone, *Trust This Computer* and Find My on an iPhone, then restoring (with the contact names on an Android phone, or importing them on an iPhone). The screens are simple drawings, not screenshots. **Start** opens a checklist for that pair:

- **iPhone → Android:** 1. back up the Android phone (WhatsApp with the 64-digit key backup; no chats needed), 2. back up the iPhone, 3. move the chats (opens Move to Android with both archives chosen), 4. restore on the Android phone.
- **Android → iPhone:** 1. back up the Android phone, 2. the iPhone is backed up automatically when the move starts, 3. move the chats and restore the iPhone (opens Move to iPhone).
- **Android → Android:** 1. back up the old phone, 2. restore that backup onto the new phone (same number, WhatsApp installed but not opened). No Google Drive needed.
- **iPhone → iPhone:** 1. back up the old iPhone (with **Keep a restorable copy** on), 2. restore that backup onto the new iPhone (set up to the Home Screen, Find My off, same or newer iOS). Everything comes over, WhatsApp included.

Each backup step asks which backup to use: one of the saved archives (newest first) or **Make a new backup**, which opens New Backup with that phone already chosen. Nothing is picked for you. When the new backup is done, **Continue** leads back to the checklist with it selected. A saved backup more than a day old gets a warning. For Android → iPhone the iPhone is always backed up fresh, because the move restores the whole iPhone and an older backup would lose anything newer on it. The Archives buttons below still work as shortcuts.

### Move to iPhone

**Move chats → Android → iPhone**, or **Archives → ⋯ → Move to iPhone** on an Android archive. Needs Apple's iPhone driver (see below), WhatsApp set up on the iPhone with the same number, Find My turned off, and the iPhone backup password if it encrypts its backups.

- The iPhone is backed up first, and an untouched copy of that backup is kept in `iPhoneBackup-original/`. Nothing on the iPhone changes until the final restore step.
- Chats are matched by WhatsApp ID (phone number or LID) and messages already on the iPhone are skipped, so running it twice doesn't duplicate anything.
- Encrypted and unencrypted iPhone backups are both supported. The merged backup is read back with a second, independent library before the iPhone is touched.
- The merged backup is saved as a normal iPhone archive, so if the restore fails, **Restore** in Archives can restore it again.
- Cancel isn't offered during the restore (the app also won't close then): stopping half-way could leave the iPhone half-restored.
- Not moved: system notices, view-once media, calls, polls, status updates and channels.
- Tests: `python sidecar/tests/test_transfer.py` (synthetic backups checked with pyiosbackup and iphone_backup_decrypt; the connected-iPhone path runs against a simulated device).

### Apple's iPhone driver (one click)

A connected iPhone is reached through Apple's device service (`127.0.0.1:27015`), which comes with Apple Devices or iTunes. Apple doesn't allow its driver files to be redistributed, so WA-Vault doesn't bundle them. When **Find iPhone** finds no driver, it offers **Install iPhone driver** (`src-tauri/src/apple.rs`):

- Installs **Apple Devices** (Microsoft Store product `9NP83LWLPZ9K`, publisher Apple Inc., about 240 MB) with `winget --source msstore`, then starts it once: its first start sets up Apple's USB driver, and Windows then starts its device process at sign-in. Nobody has to use the app.
- iTunes (desktop) with its service stopped: starts `Apple Mobile Device Service` (Windows asks for admin permission).
- No winget on the PC: opens Apple Devices' Microsoft Store page instead.

### iPhone chats → Android (no WhatsApp downgrade)

**Move chats → iPhone → Android**, or in Archives **⋯ → Move to Android** on an iPhone archive (then pick the Android archive) or **⋯ → Add iPhone chats** on an Android archive. The Android archive needs its `msgstore.db.crypt15` (made with the 64-digit key; WhatsApp on that phone can be freshly set up with no chats). The chats come from a connected iPhone (backed up first, through Apple's iPhone driver) or from an iPhone archive.

- The Android archive's own backup is decrypted, the iPhone chats are added to that same database (same WhatsApp version, so no schema change), and it's encrypted again with the same key and the original header (new IV). The result is decrypted again and compared before it's saved.
- Saved as a new Android archive `<name>-from-iphone`; the old one is untouched (its media is hard-linked, new media is copied in). Neither phone is changed.
- Tested end to end on real phones: iPhone 12 → Samsung Galaxy Note 10+, restored with WhatsApp.
- Chats are matched by phone number or LID (WhatsApp's `jid_map`), messages already in the Android backup are skipped, and merged chats keep date order. A chat that lands in one of the hidden rows WhatsApp keeps per contact is un-hidden, so it shows in the list.
- **Only the iPhone chats** (switch): the Android backup's own person and group chats are deleted from the copy first, with every row that points at their messages or chats (WhatsApp's `msgstore.db` has no foreign keys or triggers, so each table is cleared by its `*message_row_id` / `chat_row_id` columns) and their group member lists. Kept: WhatsApp's setup (key, header, schema, `jid`, `jid_map`, props), the hidden per-contact rows (which hold at most WhatsApp's own notices), channels, status updates and the call list. The database is then vacuumed so the old rows don't linger in free pages, and integrity-checked. The archive is saved as `<name>-iphone-chats`, without the old Android media; the original archive keeps everything.
- Then: clear WhatsApp's data on the Android phone, **Restore** the new archive, open WhatsApp, verify the number, enter the key.
- Not moved: system notices, calls, polls, status updates and channels. Reactions, replies' quote previews and thumbnails aren't carried over.
- Tests: `python sidecar/tests/test_to_android.py`.

### Contact names on the new phone

WhatsApp shows names only from the phone's own Contacts app, and moving chats doesn't move an address book, so a moved chat would show a phone number. So **every backup saves the phone's contacts too** (switch **Contacts** on the backup screen, on by default; engine `backup --no-contacts` to skip it), and moves and restores carry them to the new phone. They're saved as a vCard 3.0 file next to the archive:

- **Android backups:** `Contacts.vcf`, everything in the phone's Contacts app, read over USB debugging with Android's `content` tool (names and numbers only), plus any names only WhatsApp had (`wa.db`). A phone that won't share them doesn't stop the backup. Backups made from files on the PC have only the `wa.db` names (or a `.vcf` you add).
- **iPhone backups:** `Contacts.vcf`, from the iPhone's own address book in the backup (`HomeDomain/Library/AddressBook/AddressBook.sqlitedb`, decrypted with the backup password when it's encrypted). The copy WA-Vault reads it from is deleted afterwards; only the `.vcf` is kept.
- **iPhone → Android:** `Contacts from iPhone.vcf`, the iPhone's contacts plus its chat and group member names (`ZPARTNERNAME`, `ZCONTACTNAME`). Contacts stored by LID get their number from the Android backup's `jid_map`. WA-Vault's own viewer of the moved archive uses these names too.
- **Android → iPhone:** `Contacts from Android.vcf`, the Android backup's saved contacts plus the Android side's WhatsApp names (`wa.db`) or, without those, the names people set on WhatsApp.
- Numbers are kept as saved: international ones as `+digits`, local ones (`024…`) as typed, since a PC can't tell their country. One card per person, with all their numbers.
- **Restore to an Android phone adds the names to its Contacts app itself** (step **Adding contact names**; switch **Add contact names to the phone**, on by default). Nothing to import. It goes over USB debugging with Android's `content` tool: adb's shell is allowed to read and write contacts, so no root and no app on the phone are needed.
  - Saved on the phone only: Samsung's **Phone** storage on Samsung phones, device contacts elsewhere. Never added to a Google account.
  - Numbers the phone already has are skipped (matched on their last 9 digits, so `+233 20…` and `020…` count as the same), so running it twice adds nothing.
  - **Chats already restored?** In **Archives**, open the moved archive's **⋯ → Add contact names to a phone**, or use the link on the move's last screen. Engine: `add-contacts --job DIR [--serial S]`.
  - If a phone won't take them (say, a future Android version blocks it), the `.vcf` goes to the phone's `Download` folder instead, and the done screen says how to open it there. If only some fail, only those go in the file.
  - WhatsApp still needs permission to read Contacts: allow it when it asks.
- **To an iPhone**, a PC can't add contacts over the cable, so the file stays in the archive folder: email it to yourself and open it on the iPhone (**Add All Contacts**), or import it at icloud.com/contacts.
- Only people whose phone number is known are included. Names that are just a number, groups and LID-only contacts are left out. When the old phone's Contacts and WhatsApp disagree on a name, the Contacts name wins.
- Tests: `test_vcard.py`, `test_to_android.py`, `test_transfer.py` and `test_restore.py`. They run against a simulated Contacts app (reading the whole book, names added, duplicates skipped, a person with two numbers, Samsung vs other phones, a phone that refuses, one name failing half-way, `--no-contacts`) and synthetic iPhone address books in plain and encrypted backups.

### Archives

**Archives** lists every backup in the output folder, newest first. Each row has **Restore** and **Open**, and a **⋯** menu with **Show in folder**, the move options and **Delete…**. Delete asks first, then the folder is moved to the Windows **Recycle Bin** (`SHFileOperation` with undo), so it can be put back. If it's too big for the Recycle Bin, Windows asks before deleting it for good. Only a WA-Vault archive folder directly inside the output folder can be deleted, and not while a backup, move or restore is running.

### Output Folder Structure

```text
Documents/WA-Vault Backups/2026-12-03_101500_Galaxy-S23/
├─ index.html          ← open this: chat list on the left, conversation on the right
├─ chats/1.html …
├─ WhatsApp/Media/…    (Android)   or   iPhone/Message/Media/… (iPhone)
├─ WhatsApp/Databases/ msgstore.db.crypt15 (+ decrypted msgstore.db if "Keep database" is on)
└─ manifest.json       device, source, SHA-256 hashes, counts

Documents/WA-Vault Backups/2026-12-26_101500_Kwames-iPhone-from-android/   (Move to iPhone)
├─ index.html, chats/, iPhone/   the merged chats, viewable like any archive
├─ iPhoneBackup/<udid>/          the merged backup that was restored to the iPhone
├─ iPhoneBackup-original/<udid>/ the iPhone's backup from before the move (hard-linked where possible)
└─ manifest.json                 includes "transfer": counts of moved, merged and skipped messages

Documents/WA-Vault Backups/2026-12-26_111500_Galaxy-S23-from-iphone/   (iPhone chats → Android;
├─ index.html, chats/            both phones' chats, viewable           "-iphone-chats" with the switch)
├─ WhatsApp/Databases/           msgstore.db.crypt15 with the iPhone chats added, locked with the same key
├─ WhatsApp/Media/               the Android media (hard-linked) + the iPhone media
└─ manifest.json                 includes "transfer": counts of moved, merged and skipped messages
```

---

## 🗂️ Project Layout

```text
wa-vault/
├─ app-icon.svg                 App logo & icon source
├─ docs/screenshots/            UI screenshots used in README
├─ src/                         React 19 + Tailwind 4 + Framer Motion UI (TypeScript)
│  ├─ App.tsx                   Shell: title bar + sidebar + views
│  ├─ components/               TitleBar, Sidebar, Stepper, KeyInput, DeviceArt, ConnectPhone, WirelessConnect,
│  │                            IphoneFinder, AppleDriver, UI kit
│  ├─ views/backup/             DeviceSelect → Guide → Android/IosSetup → Progress → Success
│  ├─ views/                    MoveChats (guided moves), Archives, Restore, Transfer (Move to iPhone),
│  │                            ToAndroid (iPhone chats → Android), Settings, Help
│  └─ lib/                      engine.ts (Tauri bridge + run state), settings, format
├─ src-tauri/                   Rust (Tauri 2) desktop host
│  ├─ src/lib.rs                Runs engine, streams events, cancel (kills process tree), open/reveal,
│  │                            delete archive (to the Recycle Bin)
│  ├─ src/apple.rs              Finds Apple's iPhone driver, installs Apple Devices on request
│  ├─ src/embedded.rs           Engine + ADB embedded with include_bytes!, unpacked on first run
│  ├─ build.rs                  Fails early with a clear message if engine or ADB is missing
│  ├─ binaries/                 wa-vault-engine.exe          (built by scripts/build-sidecar.ps1)
│  └─ resources/platform-tools/ adb.exe + DLLs               (fetched by scripts/fetch-adb.ps1)
├─ launcher/                    Tiny wrapper that carries the app + WebView2Loader.dll → WA-Vault.exe
├─ sidecar/                     Python engine → PyInstaller --onefile
│  ├─ sidecar.py                CLI: detect | wireless-scan | wireless-connect | ios-scan | iphone-detect | backup | restore |
│  │                            transfer | to-android | selftest
│  ├─ wavault/                  adb.py, wireless.py (Wi-Fi pairing), crypt.py (crypt15), ios.py, exporter.py (HTML viewer), protocol.py,
│  │                            iphone.py (iPhone via Apple's driver), backup_edit.py (edit iPhone backups), transfer.py (Android → iPhone chats),
│  │                            to_android.py (iPhone → Android chats), testdata.py (synthetic databases and backups for the tests)
│  └─ tests/                    test_transfer, test_to_android, test_iphone_direct, test_restore, test_wireless, test_vcard
├─ scripts/                     release.ps1, build-sidecar.ps1, fetch-adb.ps1
└─ .github/workflows/build.yml  Optional cloud build on GitHub Actions
```

---

## 🛠️ Build from Source

### One-Time Machine Setup (No Visual Studio, No Admin Rights)

1. **Node.js 20+**, **Python 3.10+**, and **rustup** (default `stable-x86_64-pc-windows-gnu` toolchain).
2. **Portable MinGW (WinLibs):** run `powershell -ExecutionPolicy Bypass -File scripts/fetch-mingw.ps1` once (about 275 MB, checksum-verified). Or by hand: unzip `winlibs-x86_64-posix-seh-gcc-*-mingw-w64msvcrt-*.zip` from [`brechtsanders/winlibs_mingw`](https://github.com/brechtsanders/winlibs_mingw/releases) so that `%LOCALAPPDATA%\wv-mingw\mingw64\bin\gcc.exe` exists. Use the **msvcrt** build; it matches Rust's GNU target.

### Build `WA-Vault.exe` and the installer

From the repository root in PowerShell:

```powershell
npm install
npm run release
```

`npm run release` runs the full pipeline in order:

1. Fetches ADB if missing (Google's official Platform-Tools — downloaded once on the build machine, never on users' PCs).
2. Builds the Python engine with PyInstaller and runs its self-test (skipped if its source hasn't changed).
3. Builds the React UI, then compiles the Tauri app with the engine and ADB embedded.
4. Wraps the app together with `WebView2Loader.dll` in `launcher/`, producing **`release/WA-Vault.exe`**.
5. Packs the same app into an NSIS installer, **`release/WA-Vault-Setup-<version>.exe`** (NSIS is downloaded once on the build machine).

> Windows security scanning sometimes briefly blocks the linker during large parallel builds; the script retries automatically and Cargo preserves finished work between attempts.

### UI Development Mode (Hot Reload)

To work on the UI in a browser (devices and backups are simulated automatically):

```powershell
npm run dev
```

---

## 🔌 Sidecar Protocol

The Rust host passes secrets (64-digit key, iTunes password or Wi-Fi pairing code) over **stdin**, so they never appear in the process list. The engine emits one JSON object per stdout line:

```json
{"type":"plan","stages":[{"id":"extract_db","label":"Extracting database"}],"skipped":[]}
{"type":"progress","stage":"pull_media","stagePercent":42.0,"overall":51.3,"message":"WhatsApp Images · 812 / 1,930 MB"}
{"type":"done","index":"C:\\…\\index.html","jobDir":"C:\\…","stats":{"chats":184,"messages":96231}}
{"type":"error","message":"Decryption failed: the 64-digit key does not match this backup"}
```

Plain `PROGRESS: 42` lines are also accepted for simple scripts. Run the engine standalone with:

```powershell
python sidecar/sidecar.py selftest
```

---

## ✅ Tested On

| Device | What was tested |
|---|---|
| Samsung Galaxy Note 10+ (Android 12) | Backup and restore over Wi-Fi |
| Samsung Galaxy S10e (Android 12) | Backup and restore over Wi-Fi |
| iPhone 12 | Backup and chat viewing |
| iPhone 12 → Samsung Galaxy Note 10+ | **iPhone chats → Android** (Move chats, **Only the iPhone chats** on): chats moved and restored with WhatsApp on the Note 10+ |
| Android → iPhone | Not tested on real phones yet |

Other Android phones should work but haven't been tested yet. If you try one, please [open an issue](https://github.com/papa24-afk/WA-vault/issues) with the phone model and Android version.

## ⚠️ Limits

- **Android:** Supports **crypt15** backups made with a **64-digit key**. Password-protected encrypted backups and `crypt12`/`crypt14` require the key file, which cannot be read without root.
- **Wi-Fi:** Needs Android 11+ and a network that lets devices see each other. Tests: `python -I sidecar/tests/test_wireless.py`.
- **iPhone:** Needs Apple's iPhone driver (WA-Vault installs it on request) and a cable, or a backup already on this PC. Backing up and restoring a connected iPhone directly isn't tested on a real iPhone yet; the tests use a simulated device, plus a check against a real encrypted iPhone backup.
- **Move to iPhone (Android → iPhone):** Not yet tested on real phones; the automated tests use synthetic backups and a simulated device. It restores the whole iPhone from the backup made at the start, so anything new on the iPhone during the move isn't kept. Needs Apple's iPhone driver (WA-Vault installs it on request), Find My off, and a cable. WhatsApp Business archives go to WhatsApp Business on the iPhone.
- **iPhone chats → Android:** Tested on real phones, iPhone 12 → Galaxy Note 10+: WhatsApp restored the merged backup. Other phones and WhatsApp versions aren't tested yet; the automated tests use a database with the real WhatsApp 2.26 layout and a crypt15 header laid out like a real one. The restored phone only has the Android archive's chats plus the iPhone's, so use a fresh Android archive. "Only the iPhone chats" is what that real test used, so it was restored by WhatsApp too.
- **Contact names after a move:** saving the phone's contacts with each backup and adding them to an Android phone's Contacts are new and not yet tested on real phones (automated tests with a simulated Contacts app and synthetic iPhone address books only). Before it, the real iPhone → Android test showed numbers instead of names. For an iPhone, importing the `.vcf` is still a step you do yourself. Either way WhatsApp needs permission to read Contacts.
- **Android → Android and iPhone → iPhone** in Move chats use the existing backup and restore; the iPhone → iPhone restore is the direct iPhone restore described above (not yet tested on a real iPhone).
- **Licence of a bundled library:** Everything that talks to a connected iPhone (backup, restore, Move to iPhone) uses [pymobiledevice3](https://github.com/doronz88/pymobiledevice3), which is licensed **GPL-3.0-or-later** and is bundled into `wa-vault-engine.exe`. Distributing builds that include it means meeting the GPL-3.0's terms for that engine.
- **Contact Names:** On Android, names come from the phone's Contacts app (read during a backup from the phone) and from `wa.db` when included in the backup (WhatsApp 2.26+). For a backup made from files on the PC, you can add a `.vcf` exported from your phone's Contacts app or Google Contacts (**Contact names → Add .vcf**, or `--contacts-vcf` / `--country-code` on the engine) to match names to phone numbers offline. Without any of these, chats display phone numbers. Tests: `python -I sidecar/tests/test_vcard.py`.
