# Builds the Python engine into a single .exe and drops it where Tauri expects
# src-tauri/binaries/wa-vault-engine.exe (embedded into WA-Vault.exe at compile time)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$side = Join-Path $root "sidecar"
Push-Location $side
try {
    # Prefer an isolated venv; fall back to the global interpreter if this
    # Python's ensurepip is broken (happens with some Windows installs).
    $py = $null
    try {
        if (-not (Test-Path ".venv\Scripts\python.exe")) { python -m venv .venv | Out-Null }
        & ".venv\Scripts\python.exe" -m pip --version | Out-Null
        if ($LASTEXITCODE -eq 0) { $py = (Resolve-Path ".venv\Scripts\python.exe").Path }
    } catch { }
    if (-not $py) {
        Write-Warning "Could not create a working venv; using the global Python."
        Remove-Item -Recurse -Force .venv -ErrorAction SilentlyContinue
        $py = (Get-Command python).Source
    }
    & $py -m pip install -q -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }


    # --console is required: a windowed PyInstaller build has no stdout for the JSON
    # protocol. Tauri spawns it with CREATE_NO_WINDOW, so no console ever appears.
    & $py -m PyInstaller sidecar.py `
        --onefile --console --noconfirm --clean `
        --name wa-vault-engine `
        --distpath dist --workpath build --specpath build `
        --collect-all Whatsapp_Chat_Exporter `
        --collect-submodules iphone_backup_decrypt `
        --collect-submodules pyiosbackup `
        --hidden-import Crypto.Cipher.AES `
        --hidden-import pymobiledevice3.services.mobilebackup2 `
        --hidden-import pymobiledevice3.services.installation_proxy `
        --hidden-import pymobiledevice3.usbmux `
        --copy-metadata pymobiledevice3 `
        --copy-metadata pyimg4
    # pyimg4 (imported by pymobiledevice3's backup service) reads its own version from package
    # metadata at import time, with no fallback; without --copy-metadata the frozen engine fails.
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

    $dest = Join-Path $root "src-tauri\binaries\wa-vault-engine.exe"
    Copy-Item "dist\wa-vault-engine.exe" $dest -Force
    Write-Host "Sidecar -> $dest" -ForegroundColor Green

    Write-Host "Running engine self-test..." -ForegroundColor Cyan
    $out = & $dest selftest --out (Join-Path $env:TEMP "wavault-selftest-out")
    # Android import, iPhone import, Android-to-iPhone and iPhone-to-Android must all finish.
    $done = @($out | Select-String '"type": "done"')
    $errors = @($out | Select-String '"type": "error"')
    if ($done.Count -lt 4 -or $errors.Count) { $out | Select-Object -Last 15; throw "Self-test failed" }
    Write-Host "Self-test passed." -ForegroundColor Green
}
finally { Pop-Location }
