use std::path::Path;

fn main() {
    // The engine and ADB are embedded with include_bytes! (see src/embedded.rs).
    let required = [
        ("binaries/wa-vault-engine.exe", "npm run sidecar"),
        ("resources/platform-tools/adb.exe", "npm run adb"),
        ("resources/platform-tools/AdbWinApi.dll", "npm run adb"),
        ("resources/platform-tools/AdbWinUsbApi.dll", "npm run adb"),
    ];
    for (file, fix) in required {
        println!("cargo:rerun-if-changed={file}");
        if !Path::new(file).is_file() {
            panic!("\n\n  WA-Vault: missing src-tauri/{file}\n  Run `{fix}` from the wa-vault folder first.\n\n");
        }
    }
    tauri_build::build()
}
