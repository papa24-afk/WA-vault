//! Everything WA-Vault needs is compiled into this one executable.
//!
//! The Python engine (PyInstaller --onefile) and Google's ADB are embedded with
//! `include_bytes!`. On first launch they are unpacked once to
//! `%LOCALAPPDATA%\app.wavault.desktop\runtime\<version-hash>\` and reused afterwards.
//! A new build produces a new hash, so upgrades never run stale binaries.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

macro_rules! asset {
    ($rel:expr) => {
        include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/", $rel)) as &[u8]
    };
}

static ENGINE: &[u8] = asset!("binaries/wa-vault-engine.exe");

/// (file name, bytes) for everything ADB needs on Windows.
static ADB_FILES: &[(&str, &[u8])] = &[
    ("adb.exe", asset!("resources/platform-tools/adb.exe")),
    ("AdbWinApi.dll", asset!("resources/platform-tools/AdbWinApi.dll")),
    ("AdbWinUsbApi.dll", asset!("resources/platform-tools/AdbWinUsbApi.dll")),
];

pub struct Runtime {
    pub engine: PathBuf,
    pub adb: PathBuf,
}

static RUNTIME: OnceLock<Result<Runtime, String>> = OnceLock::new();

/// Unpacks on first call (blocking concurrent callers until done), then returns cached paths.
pub fn runtime(base: &Path) -> Result<&'static Runtime, String> {
    RUNTIME.get_or_init(|| unpack(base)).as_ref().map_err(Clone::clone)
}

/// 64-bit FNV-1a: cheap, dependency-free fingerprint of the embedded payload.
fn fnv1a(seed: u64, bytes: &[u8]) -> u64 {
    bytes.iter().fold(seed, |h, b| (h ^ u64::from(*b)).wrapping_mul(0x0100_0000_01b3))
}

fn unpack(base: &Path) -> Result<Runtime, String> {
    let mut h = fnv1a(0xcbf2_9ce4_8422_2325, ENGINE);
    for (_, bytes) in ADB_FILES {
        h = fnv1a(h, bytes);
    }
    let tag = format!("{}-{:016x}", env!("CARGO_PKG_VERSION"), h);
    let root = base.join("runtime");
    let dir = root.join(&tag);
    let tools = dir.join("platform-tools");
    fs::create_dir_all(&tools).map_err(|e| format!("Cannot create {}: {e}", tools.display()))?;

    let engine = dir.join("wa-vault-engine.exe");
    write_once(&engine, ENGINE)?;
    for (name, bytes) in ADB_FILES {
        write_once(&tools.join(name), bytes)?;
    }

    // Best effort: drop runtimes from older versions (skipped if a file is still in use).
    if let Ok(entries) = fs::read_dir(&root) {
        for e in entries.flatten() {
            if e.file_name().to_string_lossy() != tag.as_str() {
                let _ = fs::remove_dir_all(e.path());
            }
        }
    }
    Ok(Runtime { engine, adb: tools.join("adb.exe") })
}

/// Write via temp file + rename so a crash mid-write never leaves a broken exe behind.
fn write_once(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if fs::metadata(path).map(|m| m.len() == bytes.len() as u64).unwrap_or(false) {
        return Ok(());
    }
    let tmp = path.with_extension("part");
    let mut f = fs::File::create(&tmp).map_err(|e| format!("Cannot write {}: {e}", tmp.display()))?;
    f.write_all(bytes).and_then(|_| f.sync_all()).map_err(|e| format!("Cannot write {}: {e}", tmp.display()))?;
    drop(f);
    fs::rename(&tmp, path).map_err(|e| format!("Cannot place {}: {e}", path.display()))
}
