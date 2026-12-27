//! Apple's iPhone driver: find it, and set it up in one click.
//!
//! WA-Vault reaches a connected iPhone through Apple's device service on 127.0.0.1:27015. Apple doesn't
//! allow its driver files to be redistributed, so WA-Vault doesn't bundle them. Instead it installs Apple
//! Devices (Apple's own app, Microsoft Store product 9NP83LWLPZ9K) with winget and starts it once: that
//! first start sets up Apple's USB driver and device process, and from then on Windows starts the device
//! process at sign-in. Nobody has to use the Apple Devices app itself.

use std::io::Read;
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

/// Apple Devices in the Microsoft Store (publisher Apple Inc.).
pub const STORE_ID: &str = "9NP83LWLPZ9K";
/// Its package family name, used to start it without a path.
const PFN: &str = "AppleInc.AppleDevices_nzyj5cx40ttqa";
/// The service iTunes (desktop version) installs.
const SERVICE: &str = "Apple Mobile Device Service";
const EVENT: &str = "appledriver";
/// winget: "package is already installed" and "no newer version".
const ALREADY: [u32; 2] = [0x8A15_0061, 0x8A15_002B];

static BUSY: AtomicBool = AtomicBool::new(false);

fn quiet(cmd: &mut Command) -> &mut Command {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd
}

/// Whether Apple's device service answers (what pymobiledevice3 connects to).
fn ready() -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], 27015).into();
    TcpStream::connect_timeout(&addr, Duration::from_millis(400)).is_ok()
}

fn wait_ready(limit: Duration) -> bool {
    let start = Instant::now();
    while start.elapsed() < limit {
        if ready() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(1000));
    }
    ready()
}

/// App execution aliases (WindowsApps\*.exe) are reparse points: check them without following.
fn alias(name: &str) -> Option<PathBuf> {
    let p = PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join("Microsoft").join("WindowsApps").join(name);
    std::fs::symlink_metadata(&p).ok().map(|_| p)
}

fn store_app() -> bool {
    alias("AppleDevices.exe").is_some()
        || std::env::var_os("LOCALAPPDATA").map(|d| PathBuf::from(d).join("Packages").join(PFN).is_dir()).unwrap_or(false)
}

/// None: not installed. Some(running).
fn service() -> Option<bool> {
    let out = quiet(Command::new("sc.exe").args(["query", SERVICE])).output().ok()?;
    if !out.status.success() {
        return None; // 1060: no such service
    }
    let text = String::from_utf8_lossy(&out.stdout);
    Some(text.contains("RUNNING") || text.contains(": 4 "))
}

pub fn status() -> Value {
    json!({
        "ready": ready(),
        "storeApp": store_app(),
        "service": service().is_some(),
        "winget": alias("winget.exe").is_some(),
        "storeId": STORE_ID,
    })
}

/// Install (if needed) and start Apple's iPhone driver. Blocking: run it off the UI thread.
/// Err("nowinget") means winget isn't on this PC, so the Microsoft Store page should be opened instead.
pub fn setup(app: &AppHandle) -> Result<String, String> {
    if BUSY.swap(true, Ordering::SeqCst) {
        return Err("Apple's driver is already being set up.".into());
    }
    let res = setup_inner(app);
    BUSY.store(false, Ordering::SeqCst);
    res
}

fn setup_inner(app: &AppHandle) -> Result<String, String> {
    let say = |m: &str| {
        let _ = app.emit(EVENT, json!({ "message": m }));
    };
    if ready() {
        return Ok("ready".into());
    }
    if !store_app() {
        if service() == Some(false) {
            // iTunes (desktop version): Apple's service is installed but stopped. Starting it needs admin rights.
            say("Starting Apple's iPhone service… If Windows asks for permission, click Yes.");
            start_service_elevated()?;
            if wait_ready(Duration::from_secs(30)) {
                return Ok("ready".into());
            }
        }
        let winget = alias("winget.exe").ok_or_else(|| "nowinget".to_string())?;
        say("Downloading Apple Devices from the Microsoft Store…");
        install(&say, &winget)?;
        let start = Instant::now();
        while !store_app() && start.elapsed() < Duration::from_secs(15) {
            std::thread::sleep(Duration::from_millis(500));
        }
    }
    // Opening Apple Devices once sets up Apple's USB driver and starts its device process.
    say("Starting Apple's iPhone driver… If Windows asks for permission, click Yes. Apple Devices may open; you can close it.");
    quiet(Command::new("explorer.exe").arg(format!("shell:AppsFolder\\{PFN}!App")))
        .spawn()
        .map_err(|e| format!("Couldn't start Apple Devices: {e}"))?;
    if wait_ready(Duration::from_secs(120)) {
        Ok("ready".into())
    } else {
        Err("Apple Devices is installed, but its iPhone service didn't start yet. Restart the PC, then press Try again.".into())
    }
}

fn start_service_elevated() -> Result<(), String> {
    let ps = format!("Start-Process -FilePath sc.exe -ArgumentList 'start','\"{SERVICE}\"' -Verb RunAs -WindowStyle Hidden -Wait");
    let ok = quiet(Command::new("powershell.exe").args(["-NoProfile", "-NonInteractive", "-Command", &ps]))
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if ok {
        Ok(())
    } else {
        Err("Windows permission was declined, so Apple's iPhone service wasn't started.".into())
    }
}

/// Printable text of one winget output line: progress-bar blocks and spinners dropped.
fn clean(raw: &[u8]) -> String {
    let s: String = String::from_utf8_lossy(raw).chars().map(|c| if c.is_ascii_graphic() { c } else { ' ' }).collect();
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// winget redraws its progress bar with \r: split on \r and \n, keep lines worth showing, drop repeats.
#[derive(Default)]
struct Lines {
    part: Vec<u8>,
    last: String,
    all: String,
}

impl Lines {
    fn push(&mut self, bytes: &[u8], out: &mut Vec<String>) {
        for &b in bytes {
            if b == b'\r' || b == b'\n' {
                self.flush(out);
            } else {
                self.part.push(b);
            }
        }
    }

    fn flush(&mut self, out: &mut Vec<String>) {
        let s = clean(&self.part);
        self.part.clear();
        if s.len() >= 3 && s != self.last {
            self.all.push_str(&s);
            self.all.push('\n');
            self.last = s.clone();
            out.push(s);
        }
    }
}

fn install(say: &dyn Fn(&str), winget: &Path) -> Result<(), String> {
    let mut child = quiet(Command::new(winget).args([
        "install", "--id", STORE_ID, "--source", "msstore", "--exact",
        "--accept-source-agreements", "--accept-package-agreements", "--silent",
    ]))
    .stdin(Stdio::null())
    .stdout(Stdio::piped())
    .stderr(Stdio::null())
    .spawn()
    .map_err(|e| format!("Couldn't start winget: {e}"))?;

    let mut out = child.stdout.take().ok_or("winget gave no output")?;
    let (mut buf, mut lines, mut shown) = ([0u8; 4096], Lines::default(), Vec::new());
    loop {
        let n = out.read(&mut buf).unwrap_or(0);
        if n == 0 {
            break;
        }
        lines.push(&buf[..n], &mut shown);
        shown.drain(..).for_each(|s| say(&s));
    }
    lines.flush(&mut shown);
    shown.drain(..).for_each(|s| say(&s));
    let status = child.wait().map_err(|e| e.to_string())?;
    let code = status.code().unwrap_or(-1) as u32;
    if status.success() || ALREADY.contains(&code) || lines.all.to_lowercase().contains("already installed") {
        Ok(())
    } else {
        Err(format!("The Microsoft Store couldn't install Apple Devices (winget error 0x{code:08X}). {}", lines.last).trim_end().to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    #[test]
    fn progress_lines() {
        let (mut l, mut out) = (Lines::default(), Vec::new());
        l.push("Found Apple Devices [9NP83LWLPZ9K]\r\n  -\r  \\\r  \u{2588}\u{2588}\u{2592}\u{2592}  10.0 MB /  240 MB\r  \u{2588}\u{2588}\u{2592}\u{2592}  10.0 MB /  240 MB".as_bytes(), &mut out);
        l.push("\r  \u{2588}\u{2588}\u{2588}\u{2588}  240 MB /  240 MB\r\nSuccessfully installed".as_bytes(), &mut out);
        l.flush(&mut out);
        assert_eq!(out, ["Found Apple Devices [9NP83LWLPZ9K]", "10.0 MB / 240 MB", "240 MB / 240 MB", "Successfully installed"]);
    }

    fn fake_winget(name: &str, body: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("wv-fake-winget-{name}-{}.cmd", std::process::id()));
        std::fs::write(&p, format!("@echo off\r\n{body}\r\n")).unwrap();
        p
    }

    fn run(name: &str, body: &str) -> (Result<(), String>, Vec<String>) {
        let p = fake_winget(name, body);
        let said = RefCell::new(Vec::new());
        let res = install(&|m: &str| said.borrow_mut().push(m.to_string()), &p);
        let _ = std::fs::remove_file(&p);
        (res, said.into_inner())
    }

    #[test]
    fn install_ok_already_and_failure() {
        let (res, said) = run("ok", "echo Downloading\r\necho Successfully installed\r\nexit /b 0");
        assert!(res.is_ok() && said == ["Downloading", "Successfully installed"], "{res:?} {said:?}");
        // 0x8A150061 (already installed) as a signed exit code
        let (res, _) = run("already", "echo Found an existing package\r\nexit /b -1978335135");
        assert!(res.is_ok(), "{res:?}");
        let (res, _) = run("fail", "echo The Microsoft Store is blocked by policy\r\nexit /b 1");
        let err = res.unwrap_err();
        assert!(err.contains("0x00000001") && err.ends_with("blocked by policy"), "{err}");
    }

    #[test]
    fn status_on_this_pc() {
        let v = status();
        println!("{v}");
        for k in ["ready", "storeApp", "service", "winget"] {
            assert!(v[k].is_boolean(), "{k}");
        }
        assert_eq!(v["storeId"], STORE_ID);
    }
}
