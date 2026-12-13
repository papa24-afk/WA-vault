//! WA-Vault.exe: the one file users get.
//!
//! The real app links WebView2Loader.dll at load time, so it can't carry that DLL
//! inside itself. This tiny launcher (no dependencies) does: it unpacks the app and
//! the DLL once to %LOCALAPPDATA%\app.wavault.desktop\app\<version-hash>\, then runs it.
#![windows_subsystem = "windows"]

use std::{env, fs, io::Write, path::{Path, PathBuf}, process::Command};

static APP: &[u8] = include_bytes!(env!("WAVAULT_APP_EXE"));
static WV2: &[u8] = include_bytes!(env!("WAVAULT_WV2_DLL"));

#[link(name = "user32")]
extern "system" {
    fn MessageBoxW(hwnd: *mut u8, text: *const u16, caption: *const u16, kind: u32) -> i32;
}

fn alert(msg: &str) {
    let w = |s: &str| s.encode_utf16().chain(Some(0)).collect::<Vec<u16>>();
    unsafe { MessageBoxW(std::ptr::null_mut(), w(msg).as_ptr(), w("WA-Vault").as_ptr(), 0x10) };
}

fn fnv1a(seed: u64, bytes: &[u8]) -> u64 {
    bytes.iter().fold(seed, |h, b| (h ^ u64::from(*b)).wrapping_mul(0x0100_0000_01b3))
}

fn write_once(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    if fs::metadata(path).map(|m| m.len() == bytes.len() as u64).unwrap_or(false) {
        return Ok(());
    }
    let tmp = path.with_extension("part");
    let mut f = fs::File::create(&tmp)?;
    f.write_all(bytes)?;
    f.sync_all()?;
    drop(f);
    fs::rename(&tmp, path)
}

fn unpack() -> std::io::Result<PathBuf> {
    let base = env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(env::temp_dir);
    let root = base.join("app.wavault.desktop").join("app");
    let tag = format!("{}-{:016x}", env!("CARGO_PKG_VERSION"), fnv1a(fnv1a(0xcbf2_9ce4_8422_2325, APP), WV2));
    let dir = root.join(&tag);
    fs::create_dir_all(&dir)?;
    write_once(&dir.join("WebView2Loader.dll"), WV2)?;
    let exe = dir.join("WA-Vault-app.exe");
    write_once(&exe, APP)?;
    if let Ok(entries) = fs::read_dir(&root) {
        for e in entries.flatten() {
            if e.file_name().to_string_lossy() != tag.as_str() {
                let _ = fs::remove_dir_all(e.path()); // skipped while an old copy is running
            }
        }
    }
    Ok(exe)
}

fn main() {
    let exe = match unpack() {
        Ok(p) => p,
        Err(e) => return alert(&format!("WA-Vault could not prepare its files:\n{e}")),
    };
    match Command::new(&exe).args(env::args_os().skip(1)).status() {
        Ok(s) => std::process::exit(s.code().unwrap_or(0)),
        Err(e) => alert(&format!("WA-Vault could not start:\n{e}\n\n{}", exe.display())),
    }
}
