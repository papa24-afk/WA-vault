use std::{env, path::Path, process::Command};

fn main() {
    // Payload paths are passed in by scripts/release.ps1.
    for var in ["WAVAULT_APP_EXE", "WAVAULT_WV2_DLL"] {
        let p = env::var(var).unwrap_or_else(|_| panic!("\n\n  {var} not set. Build via `npm run release`.\n\n"));
        if !Path::new(&p).is_file() {
            panic!("\n\n  {var} points to a missing file: {p}\n\n");
        }
        println!("cargo:rerun-if-env-changed={var}");
        println!("cargo:rerun-if-changed={p}");
    }

    // Icon + version info for Explorer, compiled with windres (MinGW).
    let out = env::var("OUT_DIR").unwrap();
    let obj = Path::new(&out).join("launcher_res.o");
    let status = Command::new("windres")
        .args(["launcher.rc", "-O", "coff", "-o"])
        .arg(&obj)
        .status()
        .expect("windres not found: put MinGW's bin folder on PATH");
    assert!(status.success(), "windres failed");
    println!("cargo:rustc-link-arg-bins={}", obj.display());
    println!("cargo:rerun-if-changed=launcher.rc");
    println!("cargo:rerun-if-changed=../src-tauri/icons/icon.ico");
}
