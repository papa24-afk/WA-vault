"""Thin ADB wrapper for non-rooted devices.

Everything here works with the plain `shell` user: since Android 11 WhatsApp
stores its backups under /sdcard/Android/media/<pkg>/, which adb can read
without root. Older devices keep them under /sdcard/WhatsApp/.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Optional

NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW

VARIANTS = {
    "whatsapp": ("com.whatsapp", "WhatsApp"),
    "business": ("com.whatsapp.w4b", "WhatsApp Business"),
}

# `adb devices` line. Serials can contain spaces: a phone found twice over Wi-Fi is "adb-XYZ (2)._adb-tls-connect._tcp".
DEVICE_RE = re.compile(r"^(\S.*?)\s+(device|offline|unauthorized|authorizing|connecting|recovery|sideload|bootloader|host|no permissions)\b(.*)$")
IP_SERIAL_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+:\d+$")

BACKUP_RE = re.compile(r"^msgstore(?:-(\d{4}-\d{2}-\d{2})\.\d+)?\.db\.crypt(\d+)$")


class AdbError(RuntimeError):
    pass


def is_wireless(serial: Optional[str]) -> bool:
    return bool(serial) and (bool(IP_SERIAL_RE.match(serial)) or "._adb-tls-connect." in serial)


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def find_adb(explicit: Optional[str] = None) -> str:
    exe = "adb.exe" if os.name == "nt" else "adb"
    candidates = [explicit, os.environ.get("WAVAULT_ADB")]
    base = _app_dir()
    candidates += [
        str(base / "platform-tools" / exe),
        str(base.parent / "platform-tools" / exe),
        str(base / exe),
    ]
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if sdk:
        candidates.append(str(Path(sdk) / "platform-tools" / exe))
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        candidates.append(str(Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk" / "platform-tools" / exe))
    for c in candidates:
        if c and Path(c).is_file():
            return c
    found = shutil.which("adb")
    if found:
        return found
    raise AdbError(
        "ADB was not found. Reinstall WA-Vault (it ships with ADB) or install "
        "Android Platform-Tools and add it to PATH."
    )


def q(path: str) -> str:
    """Single-quote a string for the device's /system/bin/sh."""
    return "'" + path.replace("'", "'\\''") + "'"


@dataclass
class BackupInfo:
    path: str
    name: str
    crypt: int
    size: int
    mtime: int
    root: str
    key_type: Optional[str] = None  # "key" (64-digit, decryptable offline) | "password" (server-held) | None


    def to_dict(self) -> dict:
        d = asdict(self)
        d["ageHours"] = round((time.time() - self.mtime) / 3600, 1) if self.mtime else None
        d["keyType"] = d.pop("key_type")
        return d


class Adb:
    def __init__(self, path: str, serial: Optional[str] = None):
        self.path = path
        self.serial = serial

    def _cmd(self, *args: str) -> list[str]:
        cmd = [self.path]
        if self.serial:
            cmd += ["-s", self.serial]
        return cmd + list(args)

    def run(self, *args: str, timeout: float = 60, check: bool = True) -> str:
        try:
            res = subprocess.run(
                self._cmd(*args),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                stdin=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired as e:
            raise AdbError(f"adb {' '.join(args)} timed out after {timeout}s") from e
        if check and res.returncode != 0:
            raise AdbError((res.stderr or res.stdout).strip() or f"adb {args[0]} failed ({res.returncode})")
        return res.stdout

    def shell(self, command: str, timeout: float = 60) -> str:
        return self.run("shell", command, timeout=timeout, check=False).strip()

    def shell_all(self, command: str, timeout: float = 60) -> str:
        """Like shell(), with the command's error output too (Android's `content` tool reports errors there)."""
        return self.shell(f"{command} 2>&1", timeout=timeout)

    # ---- discovery -------------------------------------------------------
    def start_server(self) -> None:
        self.run("start-server", timeout=30, check=False)

    def devices(self) -> list[dict]:
        out = self.run("devices", "-l", timeout=20)
        devices = []
        for line in out.splitlines()[1:]:
            m = DEVICE_RE.match(line)
            if not m:
                continue
            extra = dict(p.split(":", 1) for p in m.group(3).split() if ":" in p)
            devices.append({**extra, "serial": m.group(1), "state": m.group(2)})
        return devices

    def state(self) -> str:
        """'device' when usable; 'unauthorized' / 'offline' / 'missing' otherwise."""
        try:
            out = self.run("get-state", timeout=10, check=False).strip()
        except AdbError:
            return "missing"
        return out if out in ("device", "unauthorized", "offline", "recovery") else "missing"

    def wait_for_device(self, timeout: float, on_tick: Optional[Callable[[float], None]] = None) -> bool:
        """Poll until the phone is back (cables and Wi-Fi do drop). Returns False on timeout."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.state() == "device":
                return True
            if self.serial and IP_SERIAL_RE.match(self.serial):
                # adb only re-finds phones it discovered itself; ones added by address need a nudge.
                try:
                    self.run("connect", self.serial, timeout=10, check=False)
                except AdbError:
                    pass
            if on_tick:
                on_tick(end - time.monotonic())
            time.sleep(2)
        return False

    def getprop(self, name: str) -> str:
        return self.shell(f"getprop {name}")

    def exists(self, path: str) -> bool:
        return self.shell(f"[ -e {q(path)} ] && echo yes") == "yes"

    def list_dir(self, path: str) -> list[str]:
        out = self.shell(f"ls -1 {q(path)} 2>/dev/null")
        return [l.strip() for l in out.splitlines() if l.strip() and "No such file" not in l]

    def stat(self, path: str) -> tuple[int, int]:
        out = self.shell(f"stat -c '%s %Y' {q(path)}")
        try:
            size, mtime = out.split()[:2]
            return int(size), int(mtime)
        except ValueError:
            return 0, 0

    def head_bytes(self, path: str, n: int = 16) -> bytes:
        try:
            res = subprocess.run(self._cmd("exec-out", f"head -c {n} {q(path)}"), capture_output=True,
                                 timeout=20, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            return res.stdout[:n]
        except subprocess.TimeoutExpired:
            return b""

    def key_type(self, path: str) -> Optional[str]:
        """crypt15 header: [len][0x01?][BackupPrefix: field 1 = key_type, 0 = HSM/password, 1 = end-to-end key]."""
        h = self.head_bytes(path, 8)
        if len(h) < 5:
            return None
        off = 2 if h[1] == 0x01 else 1
        if h[off] != 0x08:
            return None
        return {0: "password", 1: "key"}.get(h[off + 1])

    def du_bytes(self, path: str) -> int:
        out = self.shell(f"du -sk {q(path)} 2>/dev/null")
        try:
            return int(out.split()[0]) * 1024
        except (ValueError, IndexError):
            return 0

    def pull(self, remote: str, local: str, on_poll: Optional[Callable[[], None]] = None) -> tuple[int, str]:
        """Run `adb pull`, calling on_poll() a few times per second while it runs."""
        return self._transfer(["pull", "-a", remote, local], on_poll)

    def push(self, local: str, remote: str, on_poll: Optional[Callable[[], None]] = None) -> tuple[int, str]:
        """Run `adb push` (folders are created as <remote>/<basename>)."""
        return self._transfer(["push", local, remote], on_poll)

    def installed(self, package: str) -> bool:
        return "package:" in self.shell(f"pm path {package}")

    def mkdirs(self, path: str) -> None:
        self.shell(f"mkdir -p {q(path)}")

    def _transfer(self, args: list[str], on_poll: Optional[Callable[[], None]]) -> tuple[int, str]:
        proc = subprocess.Popen(
            self._cmd(*args),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
        )
        chunks: list[str] = []
        reader = threading.Thread(target=lambda: chunks.append(proc.stdout.read()), daemon=True)
        reader.start()
        while proc.poll() is None:
            if on_poll:
                on_poll()
            time.sleep(0.35)
        reader.join(timeout=5)
        if on_poll:
            on_poll()
        return proc.returncode, "".join(chunks).strip()

    # ---- WhatsApp specifics ----------------------------------------------
    def whatsapp_root(self, variant: str) -> Optional[str]:
        pkg, folder = VARIANTS[variant]
        roots = (
            f"/sdcard/Android/media/{pkg}/{folder}",
            f"/storage/emulated/0/Android/media/{pkg}/{folder}",
            f"/sdcard/{folder}",
        )
        # One round trip: every `adb shell` costs a few hundred ms over Wi-Fi.
        out = self.shell(f"for r in {' '.join(map(q, roots))}; do for s in Databases Media accounts; do "
                         '[ -e "$r/$s" ] && echo "$r" && exit 0; done; done')
        return next((r for r in roots if r == out), None)

    def data_roots(self, root: str) -> list[str]:
        """WhatsApp 2.26+ keeps each account in <root>/accounts/<id>/; older builds use <root>/ itself."""
        accounts = [f"{root}/accounts/{a}" for a in self.list_dir(f"{root}/accounts") if a.isdigit()]
        return accounts + [root]

    def find_backup(self, root: str) -> Optional[BackupInfo]:
        found: list[BackupInfo] = []
        # Same folders as data_roots(), listed and measured in one round trip.
        out = self.shell(f"for d in {q(root)}/accounts/* {q(root)}; do "
                         "stat -c '%s %Y %n' \"$d\"/Databases/msgstore*.crypt* 2>/dev/null; done")
        for line in out.splitlines():
            parts = line.strip().split(" ", 2)
            if len(parts) != 3 or not (parts[0].isdigit() and parts[1].isdigit()):
                continue
            path = parts[2]
            db_dir, _, name = path.rpartition("/")
            data_root = db_dir.rpartition("/")[0]
            m = BACKUP_RE.match(name)
            if not m or (data_root != root and not data_root.rpartition("/")[2].isdigit()):
                continue
            found.append(BackupInfo(path, name, int(m.group(2)), int(parts[0]), int(parts[1]), data_root))
        if not found:
            return None
        # Newest file wins, across the old layout and every account folder.
        found.sort(key=lambda b: (b.mtime, b.name.startswith("msgstore.db."), b.crypt), reverse=True)
        best = found[0]
        if best.crypt == 15:
            best.key_type = self.key_type(best.path)
        return best

    def find_contacts(self, data_root: str) -> Optional[str]:
        """wa.db backup (contacts); encrypted with the same key as msgstore since WhatsApp 2.26."""
        for cand in (f"{data_root}/Backups/wa.db.crypt15", f"{data_root}/Databases/wa.db.crypt15"):
            if self.exists(cand):
                return cand
        return None

    def device_info(self) -> dict:
        props = {"manufacturer": "ro.product.manufacturer", "model": "ro.product.model",
                 "android": "ro.build.version.release", "sdk": "ro.build.version.sdk"}
        out = self.shell("; ".join(f'echo "{k}=$(getprop {p})"' for k, p in props.items()))
        got = dict(line.strip().split("=", 1) for line in out.splitlines() if "=" in line)
        return {k: got.get(k, "") for k in props}


def local_tree_size(path: Path) -> tuple[int, int]:
    """(bytes, files) under path; tolerant of files vanishing mid-walk."""
    total = files = 0
    for dirpath, _, filenames in os.walk(path):
        for f in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
                files += 1
            except OSError:
                pass
    return total, files
