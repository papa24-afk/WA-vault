# Downloads Google's official Android Platform-Tools and copies only what ADB needs
# into src-tauri/resources/platform-tools (bundled into the installer).
# By running this you accept the Android SDK Platform-Tools license:
# https://developer.android.com/studio/releases/platform-tools
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $root "src-tauri\resources\platform-tools"
$url  = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
$tmp  = Join-Path $env:TEMP ("wavault-pt-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path $tmp, $dest | Out-Null
try {
    Write-Host "Downloading $url" -ForegroundColor Cyan
    Invoke-WebRequest -Uri $url -OutFile "$tmp\pt.zip" -UseBasicParsing
    Expand-Archive "$tmp\pt.zip" -DestinationPath $tmp -Force
    foreach ($f in "adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt") {
        Copy-Item (Join-Path "$tmp\platform-tools" $f) $dest -Force
    }
    & (Join-Path $dest "adb.exe") version
    Write-Host "ADB bundled into $dest" -ForegroundColor Green
}
finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
