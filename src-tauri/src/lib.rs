//! WA-Vault backend.
//!
//! Spawns the embedded Python engine (see embedded.rs), relays its stdout to
//! the UI as `engine` events, and owns the process lifetime. The engine speaks JSON
//! lines; plain `PROGRESS: <n>` lines are also understood so simple scripts work too.

mod apple;
mod embedded;

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

use serde::Deserialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager, State};
use tauri_plugin_opener::OpenerExt;
use tauri_plugin_shell::process::{Command, CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

const EVENT: &str = "engine";

#[derive(Default)]
struct Engine {
    child: Mutex<Option<CommandChild>>,
    /// An iPhone is being restored: stopping the engine now could leave it half-restored,
    /// so Cancel is refused and the window won't close until the restore ends.
    restoring_iphone: AtomicBool,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct BackupOptions {
    platform: String, // "android" | "ios"
    /// 64-digit key (Android) or iTunes backup password (iPhone). Sent over stdin.
    secret: String,
    out_dir: String,
    variant: String,
    engine: String,
    include_media: bool,
    include_statuses: bool,
    keep_db: bool,
    serial: Option<String>,
    local_backup: Option<String>,
    local_media: Option<String>,
    ios_backup: Option<String>,
    keep_ios_backup: Option<bool>,
    /// iPhone: back up the connected iPhone first, instead of reading a backup folder (`ios_backup`).
    from_iphone: Option<bool>,
    /// Which iPhone, when more than one is connected.
    udid: Option<String>,
    /// Contacts exported as .vcf; the engine fills in names for phone numbers.
    contacts_vcf: Option<String>,
    /// Save the phone's own contacts with the archive (default on).
    include_contacts: Option<bool>,
}

// ------------------------------------------------------------------ helpers
/// The embedded engine + ADB, unpacked on first use (see embedded.rs).
fn runtime(app: &AppHandle) -> Result<&'static embedded::Runtime, String> {
    let base = app.path().app_local_data_dir().map_err(|e| e.to_string())?;
    embedded::runtime(&base)
}

/// Engine command with `--adb <embedded adb>` appended for subcommands that talk to phones.
fn engine(app: &AppHandle, mut args: Vec<String>) -> Result<Command, String> {
    let rt = runtime(app)?;
    if matches!(args.first().map(String::as_str), Some("detect") | Some("backup") | Some("restore") | Some("wireless-scan") | Some("wireless-connect")) {
        args.extend(["--adb".into(), rt.adb.to_string_lossy().into_owned()]);
    }
    Ok(app.shell().command(&rt.engine).args(args))
}

/// One stdout line -> protocol event. JSON passes through; `PROGRESS: 42` becomes a
/// progress event; anything else is surfaced as a debug log line.
fn parse_line(bytes: &[u8]) -> Option<Value> {
    let text = String::from_utf8_lossy(bytes);
    let line = text.trim();
    if line.is_empty() {
        return None;
    }
    if let Ok(v) = serde_json::from_str::<Value>(line) {
        if v.is_object() {
            return Some(v);
        }
    }
    if let Some(rest) = line.strip_prefix("PROGRESS:") {
        if let Ok(n) = rest.trim().trim_end_matches('%').parse::<f64>() {
            return Some(json!({"type": "progress", "overall": n.clamp(0.0, 100.0)}));
        }
    }
    Some(json!({"type": "log", "level": "debug", "message": line}))
}

/// Run a short-lived engine command and return the first event of `want` type.
/// `stdin` is for secrets, which must not appear in the process list.
async fn run_once(app: &AppHandle, args: Vec<String>, stdin: Option<String>, want: &str) -> Result<Value, String> {
    let (mut rx, mut child) = engine(app, args)?
        .spawn()
        .map_err(|e| format!("Could not start the WA-Vault engine: {e}"))?;
    if let Some(line) = stdin {
        child.write(format!("{line}\n").as_bytes()).map_err(|e| e.to_string())?;
    }
    let (mut found, mut error, mut stderr) = (None, None, String::new());
    // Each Stdout event is one line. Read to the end so the engine always exits cleanly.
    while let Some(ev) = rx.recv().await {
        match ev {
            CommandEvent::Stdout(bytes) => {
                if let Some(v) = parse_line(&bytes) {
                    match v["type"].as_str() {
                        Some(t) if t == want => found = Some(v),
                        Some("error") => error = v["message"].as_str().map(str::to_owned),
                        _ => {}
                    }
                }
            }
            CommandEvent::Stderr(bytes) => stderr.push_str(&String::from_utf8_lossy(&bytes)),
            CommandEvent::Terminated(_) => break,
            _ => {}
        }
    }
    found.ok_or_else(|| error.unwrap_or_else(|| format!("The engine returned no result. {}", stderr.trim())))
}

/// PyInstaller --onefile = bootloader + interpreter child (+ adb grandchildren):
/// kill the whole tree, not just the direct child.
fn kill_tree(child: CommandChild) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let _ = std::process::Command::new("taskkill")
            .args(["/PID", &child.pid().to_string(), "/T", "/F"])
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .status();
    }
    let _ = child.kill();
}

// ------------------------------------------------------------------ commands
#[tauri::command]
async fn detect_devices(app: AppHandle) -> Result<Value, String> {
    run_once(&app, vec!["detect".to_string()], None, "devices").await
}

/// Phones on this Wi-Fi that have Wireless debugging on (found by ADB over mDNS).
#[tauri::command]
async fn wireless_scan(app: AppHandle) -> Result<Value, String> {
    run_once(&app, vec!["wireless-scan".to_string()], None, "wireless-services").await
}

#[derive(Deserialize)]
struct WirelessOptions {
    /// Address in the phone's pairing window; needs `code`.
    pair: Option<String>,
    code: Option<String>,
    /// Address on the Wireless debugging screen, for a phone that is already paired.
    address: Option<String>,
}

#[tauri::command]
async fn wireless_connect(app: AppHandle, opts: WirelessOptions) -> Result<Value, String> {
    let mut args = vec!["wireless-connect".to_string()];
    // "--flag=value", so whatever was typed can never be read as another option.
    if let Some(p) = opts.pair.as_ref().filter(|s| !s.is_empty()) {
        args.push(format!("--pair={p}"));
    }
    if let Some(a) = opts.address.as_ref().filter(|s| !s.is_empty()) {
        args.push(format!("--address={a}"));
    }
    run_once(&app, args, opts.code, "wireless").await
}

#[tauri::command]
async fn scan_ios_backups(app: AppHandle, path: Option<String>) -> Result<Value, String> {
    let mut args = vec!["ios-scan".to_string()];
    if let Some(p) = path.filter(|p| !p.is_empty()) {
        args.extend(["--path".into(), p]);
    }
    run_once(&app, args, None, "ios-backups").await
}

/// Spawn the engine and relay its events on `event` until it exits.
/// One engine run at a time (backup or restore), so cancel always targets the right process.
fn spawn_engine(app: &AppHandle, state: &State<'_, Engine>, args: Vec<String>, stdin: Option<String>,
                event: &'static str) -> Result<(), String> {
    if state.child.lock().unwrap().is_some() {
        return Err("WA-Vault is already busy with a backup or restore.".into());
    }
    let (mut rx, mut child) = engine(app, args)?
        .spawn()
        .map_err(|e| format!("Could not start the WA-Vault engine: {e}"))?;
    if let Some(line) = stdin {
        // Secrets travel over stdin so they never appear in the process list.
        child.write(format!("{line}\n").as_bytes()).map_err(|e| e.to_string())?;
    }
    *state.child.lock().unwrap() = Some(child);

    let handle = app.clone();
    tauri::async_runtime::spawn(async move {
        let mut finished = false;
        while let Some(ev) = rx.recv().await {
            match ev {
                CommandEvent::Stdout(bytes) => {
                    if let Some(v) = parse_line(&bytes) {
                        finished |= matches!(v["type"].as_str(), Some("done") | Some("error"));
                        // Move to iPhone's last stage, and restoring an iPhone archive directly.
                        if v["type"] == "stage" && v["stage"] == "restore" && (event == "transfer" || event == "restore") {
                            handle.state::<Engine>().restoring_iphone.store(v["status"] == "active", Ordering::SeqCst);
                        }
                        let _ = handle.emit(event, v);
                    }
                }
                CommandEvent::Stderr(bytes) => {
                    let line = String::from_utf8_lossy(&bytes).trim().to_string();
                    if !line.is_empty() {
                        let _ = handle.emit(event, json!({"type": "log", "level": "debug", "message": line}));
                    }
                }
                CommandEvent::Error(err) => {
                    let _ = handle.emit(event, json!({"type": "log", "level": "error", "message": err}));
                }
                CommandEvent::Terminated(payload) => {
                    handle.state::<Engine>().child.lock().unwrap().take();
                    handle.state::<Engine>().restoring_iphone.store(false, Ordering::SeqCst);
                    if !finished {
                        let _ = handle.emit(event, json!({
                            "type": "error", "kind": "exit",
                            "message": format!("The engine stopped unexpectedly (exit code {:?}).", payload.code),
                        }));
                    }
                    let _ = handle.emit(event, json!({"type": "exit", "code": payload.code}));
                    break;
                }
                _ => {}
            }
        }
    });
    Ok(())
}

#[tauri::command]
async fn start_backup(app: AppHandle, state: State<'_, Engine>, opts: BackupOptions) -> Result<(), String> {
    if opts.secret.contains(['\r', '\n']) {
        return Err("Passwords and keys can't contain line breaks.".into());
    }
    let mut args: Vec<String> = vec![
        "backup".into(), "--platform".into(), opts.platform.clone(), "--secret-stdin".into(),
        "--out".into(), opts.out_dir.clone(), "--variant".into(), opts.variant.clone(),
        "--engine".into(), opts.engine.clone(),
    ];
    let mut push_opt = |flag: &str, v: &Option<String>| {
        if let Some(s) = v.as_ref().filter(|s| !s.is_empty()) {
            args.push(flag.into());
            args.push(s.clone());
        }
    };
    push_opt("--serial", &opts.serial);
    push_opt("--local-backup", &opts.local_backup);
    push_opt("--local-media", &opts.local_media);
    push_opt("--ios-backup", &opts.ios_backup);
    push_opt("--contacts-vcf", &opts.contacts_vcf);
    if opts.include_contacts == Some(false) {
        args.push("--no-contacts".into());
    }
    if !opts.include_media {
        args.push("--no-media".into());
    }
    if opts.include_statuses {
        args.push("--include-statuses".into());
    }
    if !opts.keep_db {
        args.push("--no-keep-db".into());
    }
    if opts.keep_ios_backup.unwrap_or(false) {
        args.push("--keep-ios-backup".into());
    }
    if opts.from_iphone.unwrap_or(false) {
        args.push("--from-iphone".into());
        if let Some(u) = opts.udid.as_ref().filter(|s| !s.is_empty()) {
            args.push(format!("--udid={u}"));
        }
    }
    spawn_engine(&app, &state, args, Some(opts.secret.clone()), EVENT)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct RestoreOptions {
    job_dir: String,
    serial: Option<String>,
    include_media: bool,
    /// Android: copy the archive's contact names (.vcf) to the phone's Download folder (default on).
    include_contacts: Option<bool>,
    /// iPhone archive: restore the connected iPhone directly (otherwise the backup is copied for Apple Devices).
    to_iphone: Option<bool>,
    udid: Option<String>,
    /// The saved iPhone backup's password, if it is encrypted. Sent over stdin.
    password: Option<String>,
}

/// Android: push an archive's WhatsApp backup back onto the phone.
/// iPhone: restore the connected iPhone from the saved full backup (`to_iphone`),
/// or put that backup back for Apple Devices' Restore Backup.
#[tauri::command]
async fn start_restore(app: AppHandle, state: State<'_, Engine>, opts: RestoreOptions) -> Result<(), String> {
    if !Path::new(&opts.job_dir).join("manifest.json").is_file() {
        return Err(format!("Not a WA-Vault archive: {}", opts.job_dir));
    }
    let mut args: Vec<String> = vec!["restore".into(), "--job".into(), opts.job_dir.clone()];
    if let Some(s) = opts.serial.as_ref().filter(|s| !s.is_empty()) {
        args.extend(["--serial".into(), s.clone()]);
    }
    if !opts.include_media {
        args.push("--no-media".into());
    }
    if opts.include_contacts == Some(false) {
        args.push("--no-contacts".into());
    }
    let mut stdin = None;
    if opts.to_iphone.unwrap_or(false) {
        let password = opts.password.clone().unwrap_or_default();
        if password.contains(['\r', '\n']) {
            return Err("Passwords can't contain line breaks.".into());
        }
        args.extend(["--to-iphone".into(), "--secret-stdin".into()]);
        if let Some(u) = opts.udid.as_ref().filter(|s| !s.is_empty()) {
            args.push(format!("--udid={u}"));
        }
        stdin = Some(password);
    }
    spawn_engine(&app, &state, args, stdin, "restore")
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct AddContactsOptions {
    job_dir: String,
    serial: Option<String>,
}

/// Add an archive's saved contact names to the connected Android phone's Contacts app.
#[tauri::command]
async fn add_contacts(app: AppHandle, opts: AddContactsOptions) -> Result<Value, String> {
    if !Path::new(&opts.job_dir).join("manifest.json").is_file() {
        return Err(format!("Not a WA-Vault archive: {}", opts.job_dir));
    }
    let mut args: Vec<String> = vec!["add-contacts".into(), "--job".into(), opts.job_dir];
    if let Some(s) = opts.serial.filter(|s| !s.is_empty()) {
        args.extend(["--serial".into(), s]);
    }
    run_once(&app, args, None, "contacts").await
}

/// Connected iPhones, through Apple's driver (installed with Apple Devices or iTunes). Read-only.
#[tauri::command]
async fn detect_iphones(app: AppHandle) -> Result<Value, String> {
    run_once(&app, vec!["iphone-detect".to_string()], None, "iphones").await
}

/// Whether Apple's iPhone driver is installed and running, and whether winget can install it.
#[tauri::command]
async fn apple_driver_status() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(apple::status).await.map_err(|e| e.to_string())
}

/// Install Apple Devices from the Microsoft Store (if needed) and start Apple's iPhone driver.
/// Progress lines arrive as "appledriver" events.
#[tauri::command]
async fn install_apple_driver(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || apple::setup(&app)).await.map_err(|e| e.to_string())?
}

/// Apple Devices' page in the Microsoft Store, for PCs without winget.
#[tauri::command]
fn open_apple_store(app: AppHandle) -> Result<(), String> {
    app.opener()
        .open_url(format!("ms-windows-store://pdp/?ProductId={}", apple::STORE_ID), None::<&str>)
        .map_err(|e| e.to_string())
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct TransferOptions {
    /// Android archive to move.
    job_dir: String,
    /// Where the new iPhone archive (merged backup + untouched original) is saved.
    out_dir: String,
    udid: Option<String>,
    /// iPhone backup password, when the iPhone encrypts its backups. Sent over stdin.
    password: String,
    /// The Android backup's 64-digit key; only needed if the archive kept no decrypted database. Sent over stdin.
    key: String,
    include_media: bool,
}

/// Back up the connected iPhone, add the Android archive's chats to that backup, then restore it.
#[tauri::command]
async fn start_transfer(app: AppHandle, state: State<'_, Engine>, opts: TransferOptions) -> Result<(), String> {
    if !Path::new(&opts.job_dir).join("manifest.json").is_file() {
        return Err(format!("Not a WA-Vault archive: {}", opts.job_dir));
    }
    if opts.password.contains(['\r', '\n']) || opts.key.contains(['\r', '\n']) {
        return Err("Passwords and keys can't contain line breaks.".into());
    }
    let mut args: Vec<String> = vec![
        "transfer".into(), "--secret-stdin".into(), "--job".into(), opts.job_dir.clone(),
        "--out".into(), opts.out_dir.clone(),
    ];
    if let Some(u) = opts.udid.as_ref().filter(|s| !s.is_empty()) {
        args.push(format!("--udid={u}"));
    }
    if !opts.include_media {
        args.push("--no-media".into());
    }
    // Line 1: iPhone backup password, line 2: Android key (either may be empty).
    spawn_engine(&app, &state, args, Some(format!("{}\n{}", opts.password, opts.key)), "transfer")
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct ToAndroidOptions {
    /// Android archive whose WhatsApp backup the iPhone chats are added to.
    job_dir: String,
    /// Where the new Android archive is saved.
    out_dir: String,
    /// Connected iPhone to back up (when the chats come from a connected iPhone).
    udid: Option<String>,
    /// iPhone archive to take the chats from instead of a connected iPhone.
    ios_job: Option<String>,
    /// iPhone backup password, when that backup is encrypted. Sent over stdin.
    password: String,
    /// The Android backup's 64-digit key (the new backup is locked with it). Sent over stdin.
    key: String,
    include_media: bool,
    /// Leave the Android backup's own chats out: the new backup holds only the iPhone chats.
    only_iphone: Option<bool>,
}

/// Add an iPhone's WhatsApp chats to an Android archive's backup and save it as a new archive.
/// Neither phone is changed; Restore puts the new archive on the Android phone afterwards.
#[tauri::command]
async fn start_to_android(app: AppHandle, state: State<'_, Engine>, opts: ToAndroidOptions) -> Result<(), String> {
    if !Path::new(&opts.job_dir).join("manifest.json").is_file() {
        return Err(format!("Not a WA-Vault archive: {}", opts.job_dir));
    }
    if opts.password.contains(['\r', '\n']) || opts.key.contains(['\r', '\n']) {
        return Err("Passwords and keys can't contain line breaks.".into());
    }
    let mut args: Vec<String> = vec![
        "to-android".into(), "--secret-stdin".into(), "--job".into(), opts.job_dir.clone(),
        "--out".into(), opts.out_dir.clone(),
    ];
    if let Some(j) = opts.ios_job.as_ref().filter(|s| !s.is_empty()) {
        if !Path::new(j).join("manifest.json").is_file() {
            return Err(format!("Not a WA-Vault archive: {j}"));
        }
        args.push(format!("--ios-job={j}"));
    } else if let Some(u) = opts.udid.as_ref().filter(|s| !s.is_empty()) {
        args.push(format!("--udid={u}"));
    }
    if !opts.include_media {
        args.push("--no-media".into());
    }
    if opts.only_iphone.unwrap_or(false) {
        args.push("--only-iphone".into());
    }
    // Line 1: iPhone backup password (may be empty), line 2: Android key.
    spawn_engine(&app, &state, args, Some(format!("{}\n{}", opts.password, opts.key)), "toandroid")
}

#[tauri::command]
fn cancel_backup(app: AppHandle, state: State<'_, Engine>) -> bool {
    if state.restoring_iphone.load(Ordering::SeqCst) {
        return false; // stopping mid-restore could leave the iPhone half-restored
    }
    match state.child.lock().unwrap().take() {
        Some(child) => {
            kill_tree(child);
            let _ = app.emit(EVENT, json!({"type": "cancelled"}));
            true
        }
        None => false,
    }
}

#[tauri::command]
fn default_output_dir(app: AppHandle) -> Result<String, String> {
    let base = app.path().document_dir().or_else(|_| app.path().home_dir()).map_err(|e| e.to_string())?;
    Ok(base.join("WA-Vault Backups").to_string_lossy().into_owned())
}

/// Previous backups: every sub-folder of `out_dir` that has a manifest.json + index.html.
#[tauri::command]
fn list_archives(out_dir: String) -> Vec<Value> {
    let mut items: Vec<Value> = std::fs::read_dir(&out_dir)
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|entry| {
            let dir = entry.path();
            let index = dir.join("index.html");
            let manifest = std::fs::read_to_string(dir.join("manifest.json")).ok()?;
            if !index.is_file() {
                return None;
            }
            let mut m: Value = serde_json::from_str(&manifest).ok()?;
            let restorable = is_restorable(&dir, &m);
            // Move to iPhone reads the decrypted msgstore.db if the archive kept it; otherwise it needs the key.
            let ios = m["platform"].as_str() == Some("ios");
            // Android: the decrypted msgstore.db. iPhone: the WhatsApp database (ChatStorage.sqlite).
            let plain_db = if ios {
                dir.join("iPhone").join("ChatStorage.sqlite").is_file()
            } else {
                dir.join("WhatsApp").join("Databases").join("msgstore.db").is_file()
            };
            m["plainDb"] = json!(plain_db);
            m["movable"] = json!(!ios && (plain_db || restorable));
            // iPhone archives the chats can be taken from for "Add iPhone chats" on an Android archive.
            m["iphoneChats"] = json!(ios && (plain_db || restorable));
            m["restorable"] = json!(restorable);
            // Contact names saved next to the archive (.vcf), for the new phone's Contacts: only if still there.
            let contacts = m["contacts"]["file"].as_str().map(|f| dir.join(f)).filter(|p| p.is_file());
            match contacts {
                Some(p) => m["contacts"]["path"] = json!(p.to_string_lossy()),
                None => {
                    if let Some(o) = m.as_object_mut() {
                        o.remove("contacts");
                    }
                }
            }
            m["dir"] = json!(dir.to_string_lossy());
            m["index"] = json!(index.to_string_lossy());
            m["folder"] = json!(entry.file_name().to_string_lossy());
            Some(m)
        })
        .collect();
    items.sort_by(|a, b| b["createdAt"].as_str().cmp(&a["createdAt"].as_str()));
    items
}

/// Android: the encrypted WhatsApp backup is in the archive. iPhone: a full backup copy is.
fn is_restorable(dir: &Path, manifest: &Value) -> bool {
    if manifest["platform"].as_str() == Some("ios") {
        return manifest["device"]["iosBackupCopy"]
            .as_str()
            .map(|rel| dir.join(rel).join("Manifest.db").is_file())
            .unwrap_or(false);
    }
    std::fs::read_dir(dir.join("WhatsApp").join("Databases"))
        .map(|it| it.flatten().any(|e| {
            let n = e.file_name().to_string_lossy().to_string();
            n.starts_with("msgstore") && (n.ends_with(".crypt15") || n.ends_with(".crypt14"))
        }))
        .unwrap_or(false)
}

#[tauri::command]
fn open_archive(app: AppHandle, path: String) -> Result<(), String> {
    let p = Path::new(&path);
    let is_html = p.extension().map(|e| e.eq_ignore_ascii_case("html")).unwrap_or(false);
    if !is_html || !p.is_file() {
        return Err(format!("Archive not found: {path}"));
    }
    app.opener().open_path(path, None::<&str>).map_err(|e| e.to_string())
}

/// Move one archive to the Recycle Bin (it can be put back from there). Only a folder WA-Vault made
/// (manifest.json + index.html) directly inside `out_dir`, and never while a job is running.
#[tauri::command]
async fn delete_archive(app: AppHandle, dir: String, out_dir: String) -> Result<(), String> {
    let busy = app.state::<Engine>().child.lock().unwrap().is_some();
    if busy {
        return Err("Wait for the current backup, move or restore to finish first.".into());
    }
    let path = PathBuf::from(&dir);
    if !path.is_absolute() || !path.join("manifest.json").is_file() || !path.join("index.html").is_file() {
        return Err(format!("Not a WA-Vault archive: {dir}"));
    }
    // Compare real locations, so a link or ".." can't point the delete somewhere else.
    let inside = match (std::fs::canonicalize(&path), std::fs::canonicalize(&out_dir)) {
        (Ok(p), Ok(o)) => p.parent() == Some(o.as_path()),
        _ => false,
    };
    if !inside {
        return Err(format!("Only archives in {out_dir} can be deleted here."));
    }
    #[cfg(windows)]
    let owner = app.get_webview_window("main").and_then(|w| w.hwnd().ok()).map(|h| h.0 as isize).unwrap_or(0);
    #[cfg(not(windows))]
    let owner = 0isize;
    tauri::async_runtime::spawn_blocking(move || recycle::to_recycle_bin(&path, owner))
        .await
        .map_err(|e| e.to_string())?
}

#[cfg(windows)]
mod recycle {
    use std::ffi::c_void;
    use std::os::windows::ffi::OsStrExt;
    use std::path::Path;

    /// SHFILEOPSTRUCTW (natural alignment on 64-bit Windows).
    #[repr(C)]
    struct FileOp {
        hwnd: isize,
        func: u32,
        from: *const u16,
        to: *const u16,
        flags: u16,
        any_aborted: i32,
        name_mappings: *mut c_void,
        progress_title: *const u16,
    }

    #[link(name = "shell32")]
    extern "system" {
        fn SHFileOperationW(op: *mut FileOp) -> i32;
    }
    #[link(name = "ole32")]
    extern "system" {
        fn CoInitializeEx(reserved: *mut c_void, coinit: u32) -> i32;
        fn CoUninitialize();
    }

    const FO_DELETE: u32 = 3;
    const FOF_NOCONFIRMATION: u16 = 0x0010;
    const FOF_ALLOWUNDO: u16 = 0x0040; // to the Recycle Bin, not gone for good
    const FOF_NOCONFIRMMKDIR: u16 = 0x0200;
    // If something is too big for the Recycle Bin, Windows asks before deleting it for good
    // (this overrides FOF_NOCONFIRMATION for that case).
    const FOF_WANTNUKEWARNING: u16 = 0x4000;

    pub fn to_recycle_bin(path: &Path, owner: isize) -> Result<(), String> {
        let mut from: Vec<u16> = path.as_os_str().encode_wide().collect();
        from.extend([0, 0]); // a list of one path, ended by two NULs
        let mut op = FileOp {
            hwnd: owner,
            func: FO_DELETE,
            from: from.as_ptr(),
            to: std::ptr::null(),
            flags: FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOCONFIRMMKDIR | FOF_WANTNUKEWARNING,
            any_aborted: 0,
            name_mappings: std::ptr::null_mut(),
            progress_title: std::ptr::null(),
        };
        // The shell expects COM on the calling thread (apartment-threaded, no OLE1 DDE).
        let com = unsafe { CoInitializeEx(std::ptr::null_mut(), 0x2 | 0x4) };
        let rc = unsafe { SHFileOperationW(&mut op) };
        if com >= 0 {
            unsafe { CoUninitialize() };
        }
        if op.any_aborted != 0 {
            return Err("Not deleted.".into());
        }
        if rc != 0 {
            return Err(format!("Windows couldn't move it to the Recycle Bin (code {rc:#x}). Close anything using it and try again."));
        }
        if path.exists() {
            return Err("Some files couldn't be moved to the Recycle Bin. Close anything using them and try again.".into());
        }
        Ok(())
    }
}

#[cfg(not(windows))]
mod recycle {
    pub fn to_recycle_bin(_: &std::path::Path, _: isize) -> Result<(), String> {
        Err("Deleting archives is only available on Windows.".into())
    }
}

#[tauri::command]
fn reveal_path(app: AppHandle, path: String) -> Result<(), String> {
    if !PathBuf::from(&path).exists() {
        return Err(format!("Path not found: {path}"));
    }
    app.opener().reveal_item_in_dir(path).map_err(|e| e.to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(Engine::default())
        .setup(|app| {
            // Unpack the embedded engine in the background so the first click is instant.
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                if let Err(e) = runtime(&handle) {
                    let _ = handle.emit(EVENT, json!({"type": "log", "level": "error", "message": e}));
                }
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            detect_devices,
            wireless_scan,
            wireless_connect,
            scan_ios_backups,
            start_backup,
            start_restore,
            add_contacts,
            detect_iphones,
            apple_driver_status,
            install_apple_driver,
            open_apple_store,
            start_transfer,
            start_to_android,
            cancel_backup,
            default_output_dir,
            list_archives,
            open_archive,
            delete_archive,
            reveal_path
        ])
        .on_window_event(|window, event| {
            // Closing would stop the engine; mid-restore that could leave the iPhone half-restored.
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.state::<Engine>().restoring_iphone.load(Ordering::SeqCst) {
                    api.prevent_close();
                    let warning = json!({
                        "type": "log", "level": "warn",
                        "message": "WA-Vault is restoring your iPhone. Keep this window open until it finishes.",
                    });
                    for channel in ["transfer", "restore"] {
                        let _ = window.app_handle().emit(channel, warning.clone());
                    }
                }
            }
            // Never leave python/adb running after the window closes.
            if let tauri::WindowEvent::Destroyed = event {
                if let Some(child) = window.state::<Engine>().child.lock().unwrap().take() {
                    kill_tree(child);
                }
                // Stop the adb server we started, so nothing keeps running after exit.
                if let Ok(rt) = runtime(window.app_handle()) {
                    let mut cmd = std::process::Command::new(&rt.adb);
                    cmd.arg("kill-server");
                    #[cfg(windows)]
                    {
                        use std::os::windows::process::CommandExt;
                        cmd.creation_flags(0x0800_0000);
                    }
                    let _ = cmd.status();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running WA-Vault");
}
