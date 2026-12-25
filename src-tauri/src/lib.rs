//! WA-Vault backend.
//!
//! Spawns the embedded Python engine (see embedded.rs), relays its stdout to
//! the UI as `engine` events, and owns the process lifetime. The engine speaks JSON
//! lines; plain `PROGRESS: <n>` lines are also understood so simple scripts work too.

mod embedded;

use std::path::{Path, PathBuf};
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
    /// Contacts exported as .vcf; the engine fills in names for phone numbers.
    contacts_vcf: Option<String>,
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
    spawn_engine(&app, &state, args, Some(opts.secret.clone()), EVENT)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct RestoreOptions {
    job_dir: String,
    serial: Option<String>,
    include_media: bool,
}

/// Android: push an archive's WhatsApp backup back onto the phone.
/// iPhone: put the saved full backup back for Apple Devices' Restore Backup.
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
    spawn_engine(&app, &state, args, None, "restore")
}

#[tauri::command]
fn cancel_backup(app: AppHandle, state: State<'_, Engine>) -> bool {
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
            m["restorable"] = json!(is_restorable(&dir, &m));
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
            cancel_backup,
            default_output_dir,
            list_archives,
            open_archive,
            reveal_path
        ])
        .on_window_event(|window, event| {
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
