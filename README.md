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

- **Single Portable Executable (`~31 MB`)** — The React UI, Python decryption/export engine, Google's ADB, and the WebView2 loader are all packed into `WA-Vault.exe`. Nothing to install, no admin rights required.
- **100% Offline & Private** — Never uses the internet. The engine only talks to your phone over USB or, if you choose it, your own Wi-Fi (ADB, encrypted), or reads local iTunes/Apple Devices backups on disk.
- **No Cable Needed** — On Android 11+, pair once with a 6-digit code and back up or restore over Wi-Fi.
- **Setup That Checks Itself** — Connect the phone and WA-Vault skips the steps you've already done, spots a missing or wrong type of WhatsApp backup, and ticks it off once it's fixed.
- **Fail-Fast Decryption** — Decryption runs **before** pulling gigabytes of media, so a wrong 64-digit key or backup password fails in seconds.
- **Self-Contained HTML Archive** — Generates a clean, browsable local HTML chat viewer with all CSS and JS inlined, plus a `manifest.json` with SHA-256 hashes.

> On first launch, `WA-Vault.exe` unpacks itself once to `%LOCALAPPDATA%\app.wavault.desktop\` and reuses that afterwards; a newer version unpacks fresh and removes the old copy.

---

## 📸 Screenshots

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/01-device-select.png" alt="Device Selection" />
      <p align="center"><sub><b>Device Selection</b> — Choose Android (USB or Wi-Fi + 64-digit key) or iPhone (local backup)</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/02-android-guide.png" alt="Guided Phone Preparation" />
      <p align="center"><sub><b>Guided Setup</b> — Step-by-step phone preparation with visual instructions</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/03-android-configure.png" alt="Backup Configuration" />
      <p align="center"><sub><b>Configure &amp; Extract</b> — 64-digit key entry, optional contacts <code>.vcf</code>, media toggles</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/04-archives.png" alt="Archives Manager" />
      <p align="center"><sub><b>Archives</b> — Browse, open, or restore previously extracted backups</sub></p>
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
3. Follow the on-screen guide for **Android** or **iPhone**.

### Connecting over Wi-Fi (Android 11+)

1. Put the phone and the PC on the same Wi-Fi.
2. On the phone: **Developer options → Wireless debugging → On → Pair device with pairing code**. Keep that window open.
3. In WA-Vault choose **Wi-Fi**. The address is usually filled in for you; type the 6-digit code and click **Pair & connect**.

Next time, choose **Already paired**; no code needed. If the phone isn't found automatically (guest networks and some routers block discovery), type the address it shows. A USB cable is still faster for large media libraries.

---

## ⚙️ How It Works

```text
Android: Extract DB (adb pull) → Decrypt (crypt15, 64-digit key) → Pull media → Build archive
iPhone : Unlock backup (iTunes password) → Extract ChatStorage.sqlite → Extract media → Build archive
```

### Output Folder Structure

```text
Documents/WA-Vault Backups/2026-12-03_101500_Galaxy-S23/
├─ index.html          ← open this: chat list on the left, conversation on the right
├─ chats/1.html …
├─ WhatsApp/Media/…    (Android)   or   iPhone/Message/Media/… (iPhone)
├─ WhatsApp/Databases/ msgstore.db.crypt15 (+ decrypted msgstore.db if "Keep database" is on)
└─ manifest.json       device, source, SHA-256 hashes, counts
```

---

## 🗂️ Project Layout

```text
wa-vault/
├─ app-icon.svg                 App logo & icon source
├─ docs/screenshots/            UI screenshots used in README
├─ src/                         React 19 + Tailwind 4 + Framer Motion UI (TypeScript)
│  ├─ App.tsx                   Shell: title bar + sidebar + views
│  ├─ components/               TitleBar, Sidebar, Stepper, KeyInput, DeviceArt, UI kit
│  ├─ views/backup/             DeviceSelect → Guide → Android/IosSetup → Progress → Success
│  ├─ views/                    Archives, Settings, Help
│  └─ lib/                      engine.ts (Tauri bridge + run state), settings, format
├─ src-tauri/                   Rust (Tauri 2) desktop host
│  ├─ src/lib.rs                Runs engine, streams events, cancel (kills process tree), open/reveal
│  ├─ src/embedded.rs           Engine + ADB embedded with include_bytes!, unpacked on first run
│  ├─ build.rs                  Fails early with a clear message if engine or ADB is missing
│  ├─ binaries/                 wa-vault-engine.exe          (built by scripts/build-sidecar.ps1)
│  └─ resources/platform-tools/ adb.exe + DLLs               (fetched by scripts/fetch-adb.ps1)
├─ launcher/                    Tiny wrapper that carries the app + WebView2Loader.dll → WA-Vault.exe
├─ sidecar/                     Python engine → PyInstaller --onefile
│  ├─ sidecar.py                CLI: detect | wireless-scan | wireless-connect | ios-scan | backup | restore | selftest
│  └─ wavault/                  adb.py, wireless.py (Wi-Fi pairing), crypt.py (crypt15), ios.py, exporter.py (HTML viewer), protocol.py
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

Other Android phones should work but haven't been tested yet. If you try one, please [open an issue](https://github.com/papa24-afk/WA-vault/issues) with the phone model and Android version.

## ⚠️ Limits

- **Android:** Supports **crypt15** backups made with a **64-digit key**. Password-protected encrypted backups and `crypt12`/`crypt14` require the key file, which cannot be read without root.
- **Wi-Fi:** Needs Android 11+ and a network that lets devices see each other. Tests: `python -I sidecar/tests/test_wireless.py`.
- **iPhone:** Requires a local backup made with Apple Devices or iTunes on this PC.
- **Contact Names:** On Android, names come from `wa.db` when included in the backup (WhatsApp 2.26+). Otherwise, provide a `.vcf` exported from your phone's Contacts app or Google Contacts (**Contact names → Add .vcf**, or `--contacts-vcf` / `--country-code` on the engine) to match names to phone numbers offline. Without either, chats display phone numbers. Tests: `python -I sidecar/tests/test_vcard.py`.
