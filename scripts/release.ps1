# One command -> release\WA-Vault.exe (portable) and release\WA-Vault-Setup-<version>.exe (installer)
#   app (Tauri + embedded Python engine + ADB)  ->  wrapped with WebView2Loader.dll by launcher/
# Needs only Node, Python, rustup (GNU toolchain) and the portable WinLibs MinGW in
# %LOCALAPPDATA%\wv-mingw (no Visual Studio, no admin rights).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $mingw = Join-Path $env:LOCALAPPDATA "wv-mingw\mingw64\bin"
    if (-not (Test-Path "$mingw\gcc.exe")) { throw "Portable MinGW not found in $mingw (see README: 'Build WA-Vault.exe')." }
    $env:PATH = "$mingw;$env:PATH"

    if (-not (Test-Path "src-tauri\resources\platform-tools\adb.exe")) { & "$PSScriptRoot\fetch-adb.ps1" }
    # Rebuild the engine when it's missing or older than its source, so a release never ships a stale one.
    $engine = Get-Item "src-tauri\binaries\wa-vault-engine.exe" -ErrorAction Ignore
    $newest = Get-ChildItem "sidecar\sidecar.py", "sidecar\requirements.txt", "sidecar\wavault\*.py" | Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $engine -or $newest.LastWriteTime -gt $engine.LastWriteTime) { & "$PSScriptRoot\build-sidecar.ps1" }

    npm run build
    if ($LASTEXITCODE -ne 0) { throw "frontend build failed" }

    # Short build folders: deep project paths hit Windows' 260-character limit while linking.
    $appTarget = Join-Path $env:LOCALAPPDATA "wv-build"
    $env:CARGO_TARGET_DIR = $appTarget
    Push-Location src-tauri
    # Windows security scanning occasionally blocks a linker process; cargo keeps finished work, so retry.
    for ($i = 1; $i -le 10; $i++) { cargo build --release --features tauri/custom-protocol; if ($LASTEXITCODE -eq 0) { break } }
    Pop-Location
    if ($LASTEXITCODE -ne 0) { throw "app build failed" }

    $env:WAVAULT_APP_EXE = Join-Path $appTarget "release\wa-vault.exe"
    $env:WAVAULT_WV2_DLL = Join-Path $appTarget "release\WebView2Loader.dll"
    $env:CARGO_TARGET_DIR = Join-Path $env:LOCALAPPDATA "wv-build-launcher"
    Push-Location launcher
    for ($i = 1; $i -le 5; $i++) { cargo build --release; if ($LASTEXITCODE -eq 0) { break } }
    Pop-Location
    if ($LASTEXITCODE -ne 0) { throw "launcher build failed" }

    $out = New-Item -ItemType Directory -Force -Path (Join-Path $root "release")
    Copy-Item (Join-Path $env:CARGO_TARGET_DIR "release\WA-Vault.exe") $out -Force

    # Installer (NSIS, per-user, no admin rights). Runs last: Tauri marks the app exe with its bundle type.
    # The first run downloads NSIS from Tauri's GitHub releases and caches it in %LOCALAPPDATA%\tauri.
    $env:CARGO_TARGET_DIR = $appTarget
    $bundle = Join-Path $appTarget "release\bundle\nsis"
    if (Test-Path $bundle) { Remove-Item "$bundle\*-setup.exe" -Force }
    npx tauri bundle --bundles nsis
    if ($LASTEXITCODE -ne 0) { throw "installer build failed" }
    $version = (Get-Content "package.json" -Raw | ConvertFrom-Json).version
    $setup = Join-Path $out "WA-Vault-Setup-$version.exe"
    Copy-Item (Get-ChildItem "$bundle\*-setup.exe" | Select-Object -First 1).FullName $setup -Force

    Write-Host ""
    Write-Host "Done: $out\WA-Vault.exe" -ForegroundColor Green
    Write-Host "Done: $setup" -ForegroundColor Green
}
finally { Pop-Location }
