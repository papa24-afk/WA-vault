# Puts the portable WinLibs MinGW that release.ps1 needs into %LOCALAPPDATA%\wv-mingw (about 275 MB, once).
# Pinned and checksum-verified. It must be the msvcrt build, which matches Rust's GNU target.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes large downloads many times slower
$dest = Join-Path $env:LOCALAPPDATA "wv-mingw"
if (Test-Path "$dest\mingw64\bin\gcc.exe") { Write-Host "MinGW is already in $dest"; return }

$url = "https://github.com/brechtsanders/winlibs_mingw/releases/download/16.2.0posix-23.1.3-14.0.0-msvcrt-r3/winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64msvcrt-14.0.0-r3.zip"
$sha256 = "62af32ea58acdea1318ea5dd8eb7017eaee694dd40b269d52a59c769dcfefb82"
$zip = Join-Path $env:TEMP ("wavault-mingw-" + [guid]::NewGuid() + ".zip")
try {
    Write-Host "Downloading $url" -ForegroundColor Cyan
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    $got = (Get-FileHash $zip -Algorithm SHA256).Hash
    if ($got -ne $sha256) { throw "MinGW checksum mismatch: expected $sha256, got $got" }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    # Windows' own tar unpacks zips far faster than Expand-Archive.
    & "$env:SystemRoot\System32\tar.exe" -xf $zip -C $dest
    if ($LASTEXITCODE -ne 0) { throw "Could not unpack MinGW" }
    & "$dest\mingw64\bin\gcc.exe" --version | Select-Object -First 1
    Write-Host "MinGW -> $dest" -ForegroundColor Green
}
finally { Remove-Item -Force $zip -ErrorAction SilentlyContinue }
