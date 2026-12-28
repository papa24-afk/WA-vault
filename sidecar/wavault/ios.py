"""iPhone support: read WhatsApp out of an iTunes / Apple Devices backup on this PC.

Encrypted backups are opened with `iphone_backup_decrypt` and the backup password.
Unencrypted backups are read directly: Manifest.db maps (domain, relativePath)
to a SHA-1 fileID stored at <backup>/<fileID[:2]>/<fileID>.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

# WhatsApp keeps ChatStorage.sqlite and Message/Media/... in its shared app-group domain.
DOMAINS = {
    "whatsapp": "AppDomainGroup-group.net.whatsapp.WhatsApp.shared",
    "business": "AppDomainGroup-group.net.whatsapp.WhatsAppSMB.shared",
}
DB_REL = "ChatStorage.sqlite"
MEDIA_LIKE = "Message/Media/%"

Progress = Callable[[float, str], None]


class IosError(RuntimeError):
    pass


def default_backup_roots() -> list[Path]:
    roots = []
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "Apple Computer" / "MobileSync" / "Backup")
    if os.environ.get("USERPROFILE"):
        roots.append(Path(os.environ["USERPROFILE"]) / "Apple" / "MobileSync" / "Backup")
    roots.append(Path.home() / "Library" / "Application Support" / "MobileSync" / "Backup")  # macOS, for dev
    return [r for r in roots if r.is_dir()]


def _plist(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            return plistlib.load(f)
    except Exception:  # noqa: BLE001 - corrupt/missing plist just means "unknown"
        return {}


def describe(backup_dir: Path) -> Optional[dict]:
    """Metadata for one backup folder, or None if it isn't an iOS backup."""
    backup_dir = Path(backup_dir)
    if not (backup_dir / "Manifest.plist").is_file() or not (backup_dir / "Manifest.db").is_file():
        return None
    manifest = _plist(backup_dir / "Manifest.plist")
    info = _plist(backup_dir / "Info.plist")
    when = info.get("Last Backup Date")
    if isinstance(when, datetime):
        ts = when.timestamp()
    else:
        ts = (backup_dir / "Manifest.db").stat().st_mtime
    size = tree_size(backup_dir)
    return {
        "path": str(backup_dir),
        "deviceName": info.get("Device Name") or info.get("Display Name") or "iPhone",
        "product": info.get("Product Type") or "",
        "iosVersion": info.get("Product Version") or "",
        "encrypted": bool(manifest.get("IsEncrypted")),
        "lastBackup": ts,
        "size": size,
        "udid": backup_dir.name,
    }


def tree_size(path: Path) -> int:
    total = 0
    for dirpath, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
            except OSError:
                pass
    return total


def copy_tree(src: Path, dst: Path, progress: Progress) -> int:
    """Copy a backup folder file by file with byte progress. Returns bytes copied."""
    total = tree_size(src) or 1
    done = 0
    for dirpath, _, files in os.walk(src):
        rel = Path(dirpath).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            s_, d_ = Path(dirpath) / f, dst / rel / f
            shutil.copy2(s_, d_)
            done += s_.stat().st_size
            progress(done / total * 100, f"{done / 1048576:,.0f} / {total / 1048576:,.0f} MB")
    return done


def mobilesync_dirs() -> list[Path]:
    """Where Apple Devices / iTunes look for backups (Store app first, then classic iTunes)."""
    out = []
    if os.environ.get("USERPROFILE"):
        out.append(Path(os.environ["USERPROFILE"]) / "Apple" / "MobileSync" / "Backup")
    if os.environ.get("APPDATA"):
        out.append(Path(os.environ["APPDATA"]) / "Apple Computer" / "MobileSync" / "Backup")
    return out


def scan(extra: Optional[str] = None) -> list[dict]:
    found, seen = [], set()
    candidates: list[Path] = []
    if extra:
        p = Path(extra)
        candidates += [p] + ([c for c in p.iterdir() if c.is_dir()] if p.is_dir() else [])
    for root in default_backup_roots():
        candidates += [c for c in root.iterdir() if c.is_dir()]
    for c in candidates:
        key = str(c.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        d = describe(c)
        if d:
            found.append(d)
    found.sort(key=lambda d: d["lastBackup"] or 0, reverse=True)
    return found


class IosBackup:
    """Uniform access to encrypted and unencrypted backups."""

    def __init__(self, backup_dir: str, password: str = "", variant: str = "whatsapp"):
        self.dir = Path(backup_dir)
        meta = describe(self.dir)
        if not meta:
            raise IosError("That folder is not an iPhone backup (Manifest.plist / Manifest.db missing).")
        self.meta = meta
        self.domain = DOMAINS[variant]
        self._enc = None
        if meta["encrypted"]:
            if not password:
                raise IosError("This backup is encrypted. Enter the backup password you set in iTunes / Apple Devices.")
            from iphone_backup_decrypt import EncryptedBackup
            from iphone_backup_decrypt.exceptions import IncorrectPassphraseError

            try:
                self._enc = EncryptedBackup(backup_directory=str(self.dir), passphrase=password)
                self._enc.test_decryption()
            except IncorrectPassphraseError as e:
                raise IosError("Incorrect backup password.") from e

    # -- manifest rows: (fileID, relativePath) -------------------------------------
    def _rows(self, like: str) -> list[tuple[str, str]]:
        sql = "SELECT fileID, relativePath FROM Files WHERE domain = ? AND relativePath LIKE ? AND flags = 1"
        if self._enc:
            with self._enc.manifest_db_cursor() as cur:
                return list(cur.execute(sql, (self.domain, like)))
        con = sqlite3.connect(f"file:{self.dir / 'Manifest.db'}?mode=ro", uri=True)
        try:
            return list(con.execute(sql, (self.domain, like)))
        finally:
            con.close()

    def extract_db(self, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        rows = self._rows(DB_REL)
        if not rows:
            raise IosError("WhatsApp's ChatStorage.sqlite is not in this backup. Is WhatsApp installed on that iPhone?")
        self._copy_out(DB_REL, dest)
        # The newest messages can still be in WhatsApp's write-ahead log: fold them into the database.
        # (SQLite rebuilds the -shm index itself, so only the log is needed.)
        wal = Path(f"{dest}-wal")
        wal.unlink(missing_ok=True)
        try:
            if self._rows(DB_REL + "-wal"):
                self._copy_out(DB_REL + "-wal", wal)
        except Exception:  # noqa: BLE001 - no usable log: the database file alone is still complete up to its last checkpoint
            wal.unlink(missing_ok=True)
        if wal.is_file() and wal.stat().st_size:
            con = sqlite3.connect(dest)
            try:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                con.execute("PRAGMA journal_mode=DELETE")
            finally:
                con.close()
        for ext in ("-wal", "-shm"):
            Path(f"{dest}{ext}").unlink(missing_ok=True)
        return dest

    def extract_other(self, domain: str, rel: str, dest: Path) -> bool:
        """Copy one file from any part of the backup (e.g. the address book). False if the backup doesn't have it."""
        sql = "SELECT fileID FROM Files WHERE domain = ? AND relativePath = ? AND flags = 1"
        if self._enc:
            with self._enc.manifest_db_cursor() as cur:
                rows = list(cur.execute(sql, (domain, rel)))
        else:
            con = sqlite3.connect(f"file:{self.dir / 'Manifest.db'}?mode=ro", uri=True)
            try:
                rows = list(con.execute(sql, (domain, rel)))
            finally:
                con.close()
        if not rows:
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self._enc:
            self._enc.extract_file(relative_path=rel, domain_like=domain, output_filename=str(dest))
        else:
            src = self.dir / rows[0][0][:2] / rows[0][0]
            if not src.is_file():
                return False
            shutil.copyfile(src, dest)
        return True

    def _copy_out(self, rel: str, dest: Path) -> None:
        if self._enc:
            self._enc.extract_file(relative_path=rel, domain_like=self.domain, output_filename=str(dest))
        else:
            fid = self._rows(rel)[0][0]
            src = self.dir / fid[:2] / fid
            if src.is_file():
                shutil.copyfile(src, dest)
            else:
                dest.write_bytes(b"")  # an empty file has no payload in the backup

    def extract_media(self, out_root: Path, progress: Progress) -> dict:
        """Recreate <out_root>/Message/Media/... exactly as WhatsApp references it."""
        rows = self._rows(MEDIA_LIKE)
        total = len(rows) or 1
        done = nbytes = 0
        if self._enc:
            def cb(*, n, total_files, relative_path, **kwargs):
                progress(n / max(total_files, 1) * 100, f"{n:,} / {total_files:,} files")
                return True

            self._enc.extract_files(
                relative_paths_like=MEDIA_LIKE, domain_like=self.domain, output_folder=str(out_root),
                preserve_folders=True, incremental=True, filter_callback=cb,
            )
        else:
            for fid, rel in rows:
                src = self.dir / fid[:2] / fid
                dst = out_root / rel
                if src.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
                done += 1
                if done % 50 == 0 or done == total:
                    progress(done / total * 100, f"{done:,} / {total:,} files")
        for dirpath, _, files in os.walk(out_root / "Message"):
            for f in files:
                try:
                    nbytes += os.path.getsize(os.path.join(dirpath, f))
                except OSError:
                    pass
        return {"files": len(rows), "bytes": nbytes, "failedFolders": []}
