"""crypt15 decryption (WhatsApp end-to-end encrypted backups).

Self-contained re-implementation of what wa-crypt-tools / WhatsApp-Chat-Exporter
do, so the sidecar has no fragile third-party API surface:

  file   = [protobuf_len:1][0x01 feature flag:0-1][BackupPrefix protobuf][AES-256-GCM ciphertext][GCM tag:16][MD5:16]
  key    = HKDF-SHA256(salt=0*32, ikm=root_key, info=b"backup encryption", L=32)
  plain  = zlib(SQLite database)            (sometimes a zip holding msgstore.db)

The 64-hex-digit "root key" is the one WhatsApp shows when you enable an
end-to-end encrypted backup with a 64-digit key instead of a password.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import zipfile
import zlib
from pathlib import Path
from typing import Callable, Optional

from Crypto.Cipher import AES

SQLITE_MAGIC = b"SQLite format 3\x00"
CHUNK = 4 * 1024 * 1024


class CryptError(RuntimeError):
    pass


def normalize_key(raw: str) -> bytes:
    hexkey = re.sub(r"[^0-9a-fA-F]", "", raw or "")
    if len(hexkey) != 64:
        raise CryptError(f"The key must be exactly 64 hex digits (got {len(hexkey)}).")
    return bytes.fromhex(hexkey)


def derive_crypt15_key(root_key: bytes) -> bytes:
    prk = hmac.new(b"\x00" * 32, root_key, hashlib.sha256).digest()
    return hmac.new(prk, b"backup encryption" + b"\x01", hashlib.sha256).digest()


def _parse_header(head: bytes) -> tuple[int, list[bytes]]:
    """Return (ciphertext offset, candidate IVs) from the file header."""
    proto_len = head[0]
    off = 2 if head[1] == 0x01 else 1
    proto = head[off : off + proto_len]
    start = off + proto_len
    candidates: list[bytes] = []
    # BackupPrefix.c15_iv (field 3) -> C15_IV.IV (field 1, 16 bytes): 1a 12 0a 10 <iv>
    marker = proto.find(b"\x1a\x12\x0a\x10")
    if marker != -1:
        candidates.append(proto[marker + 4 : marker + 20])
    # Fallback: any "0a 10" length-delimited 16-byte field.
    for m in re.finditer(rb"\x0a\x10", proto):
        iv = proto[m.end() : m.end() + 16]
        if len(iv) == 16 and iv not in candidates:
            candidates.append(iv)
    return start, candidates


def _probe(key: bytes, iv: bytes, first_block: bytes) -> bool:
    """Does this IV decrypt the first block into a zlib stream header?"""
    out = AES.new(key, AES.MODE_GCM, nonce=iv).decrypt(first_block[:16])
    return len(out) >= 2 and out[0] == 0x78 and ((out[0] << 8) | out[1]) % 31 == 0


def decrypt_crypt15(
    src: Path,
    dst: Path,
    hex_key: str,
    on_progress: Optional[Callable[[float, str], None]] = None,
    on_warn: Optional[Callable[[str], None]] = None,
) -> Path:
    """Decrypt src (.crypt15) into dst (plain SQLite). Returns dst."""
    progress = on_progress or (lambda p, m: None)
    warn = on_warn or (lambda m: None)
    key = derive_crypt15_key(normalize_key(hex_key))
    size = src.stat().st_size
    if size < 200:
        raise CryptError("Backup file is too small to be a crypt15 database.")

    with open(src, "rb") as f:
        head = f.read(512)
    start, ivs = _parse_header(head)
    with open(src, "rb") as f:
        f.seek(start)
        first = f.read(16)
    iv = next((c for c in ivs if _probe(key, c, first)), None)
    if iv is None:
        # Last resort: brute-force the IV position inside the header (format drift).
        for o in range(1, min(start, 200) - 15):
            if _probe(key, head[o : o + 16], first):
                iv = head[o : o + 16]
                break
    if iv is None:
        raise CryptError(
            "Decryption failed: the 64-digit key does not match this backup "
            "(or the file is not a crypt15 backup)."
        )

    last_err: Optional[Exception] = None
    decoded = verified = False
    for trailer in (32, 16):  # [tag][md5] for single-file backups, [tag] for some others
        try:
            verified = _stream_decrypt(src, dst, key, iv, start, size, trailer, progress)
            decoded = True  # dst now holds a fully inflated database
            if verified:
                break
        except CryptError as e:
            last_err = e
    if not decoded:
        raise last_err or CryptError("Decryption failed.")
    if not verified:
        warn("GCM integrity tag did not verify; the database decompressed fine, continuing.")

    _unwrap_if_zip(dst)
    with open(dst, "rb") as f:
        if f.read(16) != SQLITE_MAGIC:
            raise CryptError("Decrypted output is not a SQLite database.")
    progress(100, "Database decrypted")
    return dst


def _stream_decrypt(src, dst, key, iv, start, size, trailer, progress) -> bool:
    ct_len = size - start - trailer
    cipher = AES.new(key, AES.MODE_GCM, nonce=iv)
    inflater = zlib.decompressobj()
    done = 0
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
            fin.seek(start)
            while done < ct_len:
                chunk = fin.read(min(CHUNK, ct_len - done))
                if not chunk:
                    break
                done += len(chunk)
                plain = cipher.decrypt(chunk)
                if not inflater.eof:
                    try:
                        fout.write(inflater.decompress(plain))
                    except zlib.error as e:
                        raise CryptError(f"Decompression failed ({e}). Wrong key?") from e
                progress(done / ct_len * 95, f"Decrypting {done / 1048576:.1f} / {ct_len / 1048576:.1f} MB")
            tag = fin.read(16)
            fout.write(inflater.flush())
        if not inflater.eof:
            raise CryptError("Compressed stream ended early - backup may be truncated.")
        try:
            cipher.verify(tag)
            verified = True
        except ValueError:
            verified = False
        os.replace(tmp, dst)
        return verified
    finally:
        if tmp.exists():
            tmp.unlink()


def _unwrap_if_zip(path: Path) -> None:
    with open(path, "rb") as f:
        if f.read(2) != b"PK":
            return
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.endswith(".db")] or z.namelist()
        member = next((n for n in names if "msgstore" in n), names[0])
        data = z.read(member)
    path.write_bytes(data)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def encrypt_crypt15(plain: Path, dst: Path, hex_key: str, template: Path,
                    on_progress: Optional[Callable[[float, str], None]] = None) -> Path:
    """Lock plain (a SQLite database) as a crypt15 backup that matches template, the phone's own backup:
    the same header (WhatsApp version, feature flags, key type) with only a fresh random IV, the database
    zlib-compressed and AES-256-GCM encrypted with the key, then the GCM tag and the MD5 of everything
    before it, exactly as WhatsApp writes it."""
    progress = on_progress or (lambda p, m: None)
    key = derive_crypt15_key(normalize_key(hex_key))
    with open(template, "rb") as f:
        head = f.read(512)
    if len(head) < 40:
        raise CryptError("The original backup is too small to be a crypt15 backup.")
    off = 2 if head[1] == 0x01 else 1
    header = bytearray(head[: off + head[0]])
    at = header.find(b"\x1a\x12\x0a\x10", off)  # BackupPrefix.c15_iv -> C15_IV.IV, 16 bytes
    if at == -1 or at + 20 > len(header):
        raise CryptError("The original backup's header has an unexpected layout, so it can't be re-created.")
    iv = os.urandom(16)
    header[at + 4 : at + 20] = iv
    cipher = AES.new(key, AES.MODE_GCM, nonce=iv)
    deflate = zlib.compressobj(6)  # what Java's Deflater does by default: a 78 9c zlib stream
    md5 = hashlib.md5()
    total = plain.stat().st_size or 1
    done = 0
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        with open(plain, "rb") as fin, open(tmp, "wb") as out:
            def put(b: bytes) -> None:
                out.write(b)
                md5.update(b)

            put(bytes(header))
            for chunk in iter(lambda: fin.read(CHUNK), b""):
                done += len(chunk)
                put(cipher.encrypt(deflate.compress(chunk)))
                progress(done / total * 100, f"Encrypting {done / 1048576:.1f} / {total / 1048576:.1f} MB")
            put(cipher.encrypt(deflate.flush()))
            put(cipher.digest())
            out.write(md5.digest())
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink()
    return dst


def encrypt_crypt15_for_test(plain_db: bytes, hex_key: str) -> bytes:
    """Build a crypt15-shaped file. Only used by `selftest`."""
    key = derive_crypt15_key(normalize_key(hex_key))
    iv = os.urandom(16)
    proto = b"\x08\x01" + b"\x1a\x12\x0a\x10" + iv
    cipher = AES.new(key, AES.MODE_GCM, nonce=iv)
    body, tag = cipher.encrypt_and_digest(zlib.compress(plain_db))
    blob = bytes([len(proto)]) + b"\x01" + proto + body + tag
    return blob + hashlib.md5(blob).digest()
