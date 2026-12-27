"""Edit an iPhone backup (Apple Devices / iTunes format) in place: read, replace and add files.

Works on encrypted and unencrypted backups made by iOS 10.2 or later:

  Manifest.db   SQLite: Files(fileID, domain, relativePath, flags, file). flags 1 = file, 2 = folder.
                When the backup is encrypted, the whole file is AES-256-CBC (zero IV, PKCS#7 padded)
                with the "manifest key" (Manifest.plist ManifestKey, wrapped by a class key).
  fileID        sha1("<domain>-<relativePath>"); contents live at <fileID[:2]>/<fileID>.
  file column   NSKeyedArchiver plist of an MBFile: size, mode, times, protection class and,
                in encrypted backups, EncryptionKey = <class:uint32 LE><the file's own key, AES-wrapped
                with that class key>. File contents are AES-256-CBC, zero IV, PKCS#7 padded.

Class keys come from the keybag in Manifest.plist, unlocked with the backup password.

Every change writes a new file and swaps it in (never edits a file in place), so a backup
folder that was copied with hard links (see `link_copy`) keeps its original version intact.
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import secrets
import shutil
import sqlite3
import struct
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional, Union

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap, aes_key_wrap

CHUNK = 4 * 1024 * 1024
ZERO_IV = b"\x00" * 16
FLAG_FILE, FLAG_DIR = 1, 2

Data = Union[bytes, Path]


class BackupEditError(RuntimeError):
    pass


def file_id(domain: str, relative_path: str) -> str:
    return hashlib.sha1(f"{domain}-{relative_path}".encode("utf-8")).hexdigest()


def link_copy(src: Path, dst: Path, progress: Optional[Callable[[float, str], None]] = None) -> str:
    """Copy a backup folder using hard links where the file system allows it (instant, no extra
    space), otherwise real copies. Returns "linked" or "copied"."""
    files = [Path(dp) / f for dp, _, fs in os.walk(src) for f in fs]
    mode = "linked"
    for i, s in enumerate(files, 1):
        d = dst / s.relative_to(src)
        d.parent.mkdir(parents=True, exist_ok=True)
        if mode == "linked":
            try:
                os.link(s, d)
            except OSError:
                mode = "copied"
        if mode == "copied":
            shutil.copy2(s, d)
        if progress and (i % 500 == 0 or i == len(files)):
            progress(i / max(len(files), 1) * 100, f"{i:,} / {len(files):,} files")
    return mode


# ------------------------------------------------------------------ crypto helpers
def _cbc(key: bytes):
    return Cipher(algorithms.AES(key), modes.CBC(ZERO_IV))


def _encrypt_to(data: Data, dst: Path, key: bytes) -> int:
    """Encrypt bytes or a file into dst (PKCS#7 padded). Returns the plaintext size."""
    enc, pad = _cbc(key).encryptor(), padding.PKCS7(128).padder()
    size = 0
    with open(dst, "wb") as out:
        if isinstance(data, Path):
            with open(data, "rb") as f:
                for chunk in iter(lambda: f.read(CHUNK), b""):
                    size += len(chunk)
                    out.write(enc.update(pad.update(chunk)))
        else:
            size = len(data)
            out.write(enc.update(pad.update(data)))
        out.write(enc.update(pad.finalize()) + enc.finalize())
    return size


def _decrypt_to(src: Path, dst: Path, key: bytes) -> None:
    dec, unpad = _cbc(key).decryptor(), padding.PKCS7(128).unpadder()
    with open(src, "rb") as f, open(dst, "wb") as out:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            out.write(unpad.update(dec.update(chunk)))
        out.write(unpad.update(dec.finalize()) + unpad.finalize())


def _class_keys(manifest: dict, password: str) -> dict[int, bytes]:
    from pyiosbackup.keybag import Keybag
    from pyiosbackup.manifest_plist import ManifestPlist

    try:
        return dict(Keybag.from_manifest(ManifestPlist(manifest), password)._wrapping_keys)
    except InvalidUnwrap as e:
        raise BackupEditError("Incorrect iPhone backup password.") from e


# ------------------------------------------------------------------ MBFile (NSKeyedArchiver) helpers
class _MBFile:
    """Mutable view of one Files.file blob."""

    def __init__(self, blob: bytes):
        self.pl = plistlib.loads(blob)
        self.objs = self.pl["$objects"]
        self.root = self.objs[self.pl["$top"]["root"].data]

    def get(self, key, default=None):
        return self.root.get(key, default)

    def set(self, key, value) -> None:
        self.root[key] = value

    def set_string(self, key: str, value: str) -> None:
        self.objs.append(value)  # a fresh object, so nothing else that pointed at the old string changes
        self.root[key] = plistlib.UID(len(self.objs) - 1)

    @property
    def encryption_key(self) -> Optional[bytes]:
        ref = self.root.get("EncryptionKey")
        if ref is None:
            return None
        obj = self.objs[ref.data]
        return obj["NS.data"] if isinstance(obj, dict) else bytes(obj)

    def set_encryption_key(self, data: bytes) -> None:
        ref = self.root.get("EncryptionKey")
        if ref is None:
            raise BackupEditError("Template entry has no encryption key; can't add an encrypted file.")
        old = self.objs[ref.data]
        self.objs.append({"NS.data": data, "$class": old["$class"]} if isinstance(old, dict) else data)
        self.root["EncryptionKey"] = plistlib.UID(len(self.objs) - 1)

    def dumps(self) -> bytes:
        return plistlib.dumps(self.pl, fmt=plistlib.FMT_BINARY)


# ------------------------------------------------------------------ editor
class BackupEditor:
    """Open one device backup folder (the one holding Manifest.plist) for editing; call save() at the end."""

    def __init__(self, device_dir: Union[str, Path], password: str = ""):
        self.dir = Path(device_dir)
        mpath = self.dir / "Manifest.plist"
        if not mpath.is_file() or not (self.dir / "Manifest.db").is_file():
            raise BackupEditError(f"Not an iPhone backup folder: {self.dir}")
        self.manifest = plistlib.loads(mpath.read_bytes())
        self.encrypted = bool(self.manifest.get("IsEncrypted"))
        self._tmp = Path(tempfile.mkdtemp(prefix="wv-manifest-"))
        self._db = self._tmp / "Manifest.db"
        self.class_keys: dict[int, bytes] = {}
        self._manifest_key = b""
        if self.encrypted:
            if not password:
                raise BackupEditError("This iPhone encrypts its backups. Enter the backup password.")
            self.class_keys = _class_keys(self.manifest, password)
            mk = self.manifest["ManifestKey"]
            cls = struct.unpack("<I", mk[:4])[0]
            if cls not in self.class_keys:
                raise BackupEditError("Incorrect iPhone backup password.")
            self._manifest_key = aes_key_unwrap(self.class_keys[cls], mk[4:])
            raw = (self.dir / "Manifest.db").read_bytes()
            if len(raw) % 16:
                raise BackupEditError("The backup's Manifest.db is damaged (size is not a multiple of 16).")
            dec = _cbc(self._manifest_key).decryptor()
            plain = dec.update(raw) + dec.finalize()
            n = plain[-1] if plain else 0
            if 1 <= n <= 16 and plain[-n:] == bytes([n]) * n:  # Apple pads it (PKCS#7); some tools don't
                plain = plain[:-n]
            self._db.write_bytes(plain)
        else:
            shutil.copyfile(self.dir / "Manifest.db", self._db)
            for ext in ("-wal", "-shm"):  # fold in anything Apple's service left in a write-ahead log
                side = self.dir / f"Manifest.db{ext}"
                if side.is_file():
                    shutil.copyfile(side, self._tmp / f"Manifest.db{ext}")
        self.conn = sqlite3.connect(self._db)
        try:
            self.conn.execute("SELECT fileID, domain, relativePath, flags, file FROM Files LIMIT 1").fetchall()
        except sqlite3.DatabaseError as e:
            raise BackupEditError("Incorrect iPhone backup password." if self.encrypted
                                  else f"The backup's Manifest.db can't be read: {e}") from e
        if not self.encrypted:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.conn.execute("PRAGMA journal_mode=DELETE")
        self._inode = secrets.randbits(32) + (1 << 40)
        self.added = 0

    # ---- lookup
    def entry(self, domain: str, rel: str) -> Optional[tuple[str, int, bytes]]:
        row = self.conn.execute("SELECT fileID, flags, file FROM Files WHERE domain=? AND relativePath=?",
                                (domain, rel)).fetchone()
        return (row[0], row[1], row[2]) if row else None

    def has(self, domain: str, rel: str) -> bool:
        return self.entry(domain, rel) is not None

    def find(self, domain: str, like: str, flags: int = FLAG_FILE) -> Optional[tuple[str, str, bytes]]:
        row = self.conn.execute("SELECT fileID, relativePath, file FROM Files WHERE domain=? AND relativePath LIKE ? "
                                "AND flags=? LIMIT 1", (domain, like, flags)).fetchone()
        return (row[0], row[1], row[2]) if row else None

    def payload(self, fid: str) -> Path:
        return self.dir / fid[:2] / fid

    def _file_key(self, mb: _MBFile) -> tuple[int, bytes]:
        data = mb.encryption_key
        if not data or len(data) < 8:
            raise BackupEditError("A file in the encrypted backup has no encryption key.")
        cls = struct.unpack("<I", data[:4])[0]
        if cls not in self.class_keys:
            raise BackupEditError(f"The backup password doesn't unlock protection class {cls}.")
        return cls, aes_key_unwrap(self.class_keys[cls], data[4:])

    # ---- read
    def extract(self, domain: str, rel: str, dest: Path) -> Optional[Path]:
        """Write the plain contents of one file to dest. Returns None if the backup doesn't have it."""
        e = self.entry(domain, rel)
        if not e or e[1] != FLAG_FILE:
            return None
        src = self.payload(e[0])
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not src.is_file():  # an empty file has no payload
            dest.write_bytes(b"")
            return dest
        if self.encrypted:
            _decrypt_to(src, dest, self._file_key(_MBFile(e[2]))[1])
        else:
            shutil.copyfile(src, dest)
        return dest

    def read(self, domain: str, rel: str) -> Optional[bytes]:
        tmp = self._tmp / f"read-{secrets.token_hex(6)}"
        try:
            return tmp.read_bytes() if self.extract(domain, rel, tmp) else None
        finally:
            tmp.unlink(missing_ok=True)

    # ---- write
    def write(self, domain: str, rel: str, data: Data, *, template: Optional[tuple[str, str]] = None,
              mtime: Optional[float] = None) -> str:
        """Create or replace a file. A new file copies its metadata (owner, mode, protection class)
        from `template` = (domain, relativePath) of an existing file. Returns the fileID."""
        now = int(mtime or time.time())
        existing = self.entry(domain, rel)
        if existing and existing[1] == FLAG_FILE:
            fid, mb = existing[0], _MBFile(existing[2])
            key = self._file_key(mb)[1] if self.encrypted else None
        else:
            if existing:  # a folder is in the way
                raise BackupEditError(f"'{rel}' is a folder in the backup.")
            t = self.entry(*template) if template else None
            if not t or t[1] != FLAG_FILE:
                raise BackupEditError(f"No template file to copy metadata from for '{rel}'.")
            fid, mb = file_id(domain, rel), _MBFile(t[2])
            mb.set_string("RelativePath", rel)
            mb.root.pop("ExtendedAttributes", None)
            mb.set("Birth", now)
            self._inode += 1
            mb.set("InodeNumber", self._inode)
            key = None
            if self.encrypted:
                cls = self._file_key(mb)[0]
                key = secrets.token_bytes(32)
                mb.set_encryption_key(struct.pack("<I", cls) + aes_key_wrap(self.class_keys[cls], key))
            self.ensure_dirs(domain, rel.rpartition("/")[0])
            self.added += 1

        dst = self.payload(fid)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".wv-new")
        if key is not None:
            size = _encrypt_to(data, tmp, key)
        elif isinstance(data, Path):
            shutil.copyfile(data, tmp)
            size = tmp.stat().st_size
        else:
            tmp.write_bytes(data)
            size = len(data)
        os.replace(tmp, dst)  # new file: a hard-linked original copy keeps its version

        mb.set("Size", size)
        mb.set("LastModified", now)
        mb.set("LastStatusChange", now)
        self.conn.execute("INSERT OR REPLACE INTO Files(fileID, domain, relativePath, flags, file) VALUES (?,?,?,?,?)",
                          (fid, domain, rel, FLAG_FILE, mb.dumps()))
        return fid

    def ensure_dirs(self, domain: str, rel_dir: str) -> None:
        """Make sure every folder on the way to rel_dir has its own Files row (flags 2)."""
        if not rel_dir:
            return
        parts = rel_dir.split("/")
        tmpl = None
        for i in range(1, len(parts) + 1):
            path = "/".join(parts[:i])
            if self.has(domain, path):
                continue
            if tmpl is None:
                row = (self.find(domain, "%", FLAG_DIR) or
                       self.conn.execute("SELECT fileID, relativePath, file FROM Files WHERE flags=2 LIMIT 1").fetchone())
                if not row:
                    raise BackupEditError("The backup has no folder entries to copy from.")
                tmpl = row[2]
            mb = _MBFile(tmpl)
            mb.set_string("RelativePath", path)
            mb.root.pop("ExtendedAttributes", None)
            now = int(time.time())
            for k in ("Birth", "LastModified", "LastStatusChange"):
                mb.set(k, now)
            self._inode += 1
            mb.set("InodeNumber", self._inode)
            self.conn.execute("INSERT OR REPLACE INTO Files(fileID, domain, relativePath, flags, file) VALUES (?,?,?,?,?)",
                              (file_id(domain, path), domain, path, FLAG_DIR, mb.dumps()))

    def remove(self, domain: str, rel: str) -> None:
        e = self.entry(domain, rel)
        if not e:
            return
        self.conn.execute("DELETE FROM Files WHERE domain=? AND relativePath=?", (domain, rel))
        self.payload(e[0]).unlink(missing_ok=True)

    # ---- finish
    def save(self) -> None:
        self.conn.commit()
        self.conn.close()
        out = self.dir / "Manifest.db.wv-new"
        if self.encrypted:
            _encrypt_to(self._db.read_bytes(), out, self._manifest_key)  # PKCS#7 padded, as Apple writes it
        else:
            shutil.copyfile(self._db, out)
        os.replace(out, self.dir / "Manifest.db")
        for ext in ("-wal", "-shm"):
            (self.dir / f"Manifest.db{ext}").unlink(missing_ok=True)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def close(self) -> None:
        """Discard unsaved Manifest.db changes (payload files already written stay, unreferenced)."""
        try:
            self.conn.close()
        except sqlite3.Error:
            pass
        shutil.rmtree(self._tmp, ignore_errors=True)
