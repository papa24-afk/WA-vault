"""WA-Vault engine - the bundled sidecar (compiled to wa-vault-engine.exe).

    sidecar detect                         list Android phones + WhatsApp backups on them
    sidecar wireless-scan                  phones on this Wi-Fi with Wireless debugging on
    sidecar wireless-connect ...           pair (code on stdin) and/or connect to a phone over Wi-Fi
    sidecar ios-scan [--path DIR]          list iPhone backups on this PC
    sidecar backup --platform android ...  extract DB -> decrypt -> pull media -> build archive
    sidecar backup --platform ios ...      unlock backup -> extract DB -> extract media -> build archive
    sidecar selftest                       synthetic Android + iPhone backups through the whole pipeline

Secrets (64-digit key / iTunes password) arrive on stdin (--secret-stdin), never argv.
Output: one JSON object per stdout line (see wavault/protocol.py). The Tauri side also
accepts bare `PROGRESS: <0-100>` lines for simple scripts.
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import shutil
import re
import sqlite3
import sys
import tempfile
import time
import traceback
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from wavault import adb as adbmod
from wavault import crypt, exporter, ios, protocol, vcard, wireless
from wavault.adb import Adb, AdbError, local_tree_size
from wavault.protocol import ANDROID_STAGES, IOS_STAGES, RESTORE_IOS_STAGES, RESTORE_STAGES, Pipeline, emit, log, warn

VERSION = "1.2.0"
STALE_HOURS = 24


def slug(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z._-]+", "-", s or "").strip("-") or "device"


def read_secret(a) -> str:
    if getattr(a, "secret_stdin", False):
        return sys.stdin.readline().rstrip("\r\n")
    return getattr(a, "secret", None) or os.environ.get("WAVAULT_SECRET", "")


def new_job(out: str, label: str) -> Path:
    job = Path(out).expanduser().resolve() / f"{datetime.now():%Y-%m-%d_%H%M%S}_{slug(label)}"
    job.mkdir(parents=True, exist_ok=True)
    emit("job", dir=str(job))
    log(f"Output folder: {job}")
    return job


# =================================================================== discovery
def read_phone(path: str, serial: str) -> dict:
    """Everything the app shows about one connected phone. Read-only."""
    dev = Adb(path, serial)
    info = {"hw": dev.getprop("ro.serialno"), **dev.device_info(), "variants": []}
    for variant in adbmod.VARIANTS:
        root = dev.whatsapp_root(variant)
        if root:
            b = dev.find_backup(root)
            info["variants"].append({"id": variant, "root": root, "backup": b.to_dict() if b else None})
    return info


def cmd_detect(a) -> int:
    path = adbmod.find_adb(a.adb)
    adb = Adb(path)
    adb.start_server()
    out, seen = [], {}
    found = sorted(adb.devices(), key=lambda d: adbmod.is_wireless(d["serial"]))
    with ThreadPoolExecutor(max_workers=4) as pool:
        reads = {d["serial"]: pool.submit(read_phone, path, d["serial"]) for d in found if d["state"] == "device"}
    for d in found:
        entry = {"serial": d["serial"], "state": d["state"], "model": d.get("model", "").replace("_", " "),
                 "wireless": adbmod.is_wireless(d["serial"])}
        if d["state"] == "device":
            try:
                info = reads[d["serial"]].result()
            except AdbError:  # dropped off while being read; the others still count
                out.append({**entry, "state": "offline"})
                continue
            # The same phone can be listed twice (cable + Wi-Fi). Show it once; USB comes first because it's faster.
            hw = info.pop("hw")
            if hw and hw in seen:
                seen[hw]["aliases"].append(d["serial"])
                continue
            entry["aliases"] = []
            if hw:
                seen[hw] = entry
            entry.update(info)
        out.append(entry)
    emit("devices", adb=path, devices=out)
    return 0


def cmd_wireless_scan(a) -> int:
    adb = Adb(adbmod.find_adb(a.adb))
    adb.start_server()
    emit("wireless-services", **wireless.discover(adb))
    return 0


def cmd_wireless_connect(a) -> int:
    """--pair ADDR (code on stdin) pairs, then connects. --address ADDR connects to an already paired phone.
    serial=None means: paired, but the phone couldn't be found, so ask for the connect address."""
    if not a.pair and not a.address:
        raise AdbError("Enter the address shown on the phone.")
    pair_to = wireless.parse_address(a.pair) if a.pair else None
    address = wireless.parse_address(a.address) if a.address else None
    code = wireless.parse_code(sys.stdin.readline()) if pair_to else None
    adb = Adb(adbmod.find_adb(a.adb))
    adb.start_server()
    guid = wireless.pair(adb, pair_to, code) if pair_to else None
    if address:
        serial = wireless.connect(adb, address)
    else:
        serial = wireless.connect_after_pairing(adb, guid, pair_to.split(":")[0])
    emit("wireless", paired=bool(pair_to), serial=serial)
    return 0


def cmd_ios_scan(a) -> int:
    emit("ios-backups", roots=[str(r) for r in ios.default_backup_roots()], backups=ios.scan(a.path))
    return 0


# =================================================================== android
def android_pull_db(adb: Adb, backup, dest: Path, pipe: Pipeline) -> Path:
    pipe.start("extract_db", f"Pulling {backup.name}")
    local, total = dest / backup.name, backup.size or 1

    def poll():
        cur = local.stat().st_size if local.exists() else 0
        pipe.update("extract_db", cur / total * 100, f"{cur / 1048576:.1f} / {total / 1048576:.1f} MB")

    rc, out = adb.pull(backup.path, str(local), poll)
    if rc != 0 or not local.exists():
        raise AdbError(f"Could not pull {backup.path}: {out}")
    pipe.finish("extract_db", f"{backup.name} · {total / 1048576:.1f} MB")
    return local


RECONNECT_WAIT = 120  # seconds to wait for a phone that dropped off


def dropped_msg(adb: Adb) -> str:
    wait = f"waiting up to {RECONNECT_WAIT // 60} minutes…"
    if adbmod.is_wireless(adb.serial):
        return f"The phone dropped off Wi-Fi. Unlock it and check that Wireless debugging is still on; {wait}"
    return f"The phone disconnected from USB. Plug it back in and unlock it; {wait}"


DROPPED = ("not found", "no devices", "device offline", "unauthorized", "closed", "protocol fault")


def android_pull_media(adb: Adb, roots: list[str], wa_dir: Path, pipe: Pipeline, skip_statuses: bool) -> dict:
    """Copy Media/ from every WhatsApp data root (pre-2.26 folder first, account folder last so it wins),
    merging into one local Media/ folder. Survives USB and Wi-Fi drops by waiting for the phone and retrying."""
    pipe.start("pull_media", "Measuring media folders…")
    local = wa_dir / "Media"
    local.mkdir(parents=True, exist_ok=True)
    jobs: list[tuple[str, str, int]] = []
    for root in roots:
        remote = f"{root}/Media"
        for sub in adb.list_dir(remote):
            if skip_statuses and sub == ".Statuses":
                continue
            size = adb.du_bytes(f"{remote}/{sub}")
            if size:
                jobs.append((remote, sub, size))
    total = sum(j[2] for j in jobs) or 1
    log(f"Media: {len(jobs)} folders in {len(roots)} location(s), {total / 1048576:,.0f} MB on the phone")
    base, _ = local_tree_size(local)
    done_bytes, last, failures = 0, [0.0], []
    gave_up = False

    for remote, sub, size in jobs:
        if gave_up:
            failures.append(sub)
            continue

        def poll(sub=sub):
            if time.monotonic() - last[0] < 1.0:
                return
            last[0] = time.monotonic()
            cur, files = local_tree_size(local)
            got = max(0, cur - base)
            pipe.update("pull_media", min(got / total * 100, 99.5),
                        f"{sub} · {got / 1048576:,.0f} / {total / 1048576:,.0f} MB · {files:,} files")

        for attempt in range(1, 4):
            rc, out = adb.pull(f"{remote}/{sub}", str(local), poll)
            if rc == 0:
                break
            if adb.state() != "device" or any(k in out.lower() for k in DROPPED):
                warn(dropped_msg(adb))
                back = adb.wait_for_device(
                    RECONNECT_WAIT,
                    lambda left: pipe.update("pull_media", pipe.pct.get("pull_media", 0),
                                             f"Phone disconnected · waiting for it to come back ({left:.0f}s)"))
                if back:
                    log(f"Phone reconnected; retrying '{sub}' (attempt {attempt + 1}).")
                    continue
                warn("The phone didn't come back, so the remaining media was skipped. The archive "
                     "is still built from what was copied. "
                     + ("Staying close to the router, or using a USB cable, usually fixes this."
                        if adbmod.is_wireless(adb.serial) else "A different USB cable or port usually fixes this."))
                gave_up = True
                failures.append(sub)
                break
            # A genuine per-file error (e.g. a file WhatsApp is still writing): keep what we got.
            failures.append(sub)
            warn(f"Some files in '{sub}' could not be copied: {out[-200:]}")
            break
        done_bytes += size
    nbytes, nfiles = local_tree_size(local)
    pipe.finish("pull_media", f"{nfiles:,} files · {nbytes / 1048576:,.0f} MB" + (" · some skipped" if failures else ""))
    return {"files": nfiles, "bytes": nbytes, "failedFolders": failures}


def run_android(a, secret: str, t0: float) -> int:
    local_mode = bool(a.local_backup)
    plain_src = local_mode and not re.search(r"\.crypt\d+$", a.local_backup, re.I)
    if not plain_src:
        crypt.normalize_key(secret)  # format check before any slow work

    device, adb, backup, root = {}, None, None, None
    if not local_mode:
        adb = Adb(adbmod.find_adb(a.adb), a.serial)
        device = adb.device_info()
        device["name"] = " ".join(x for x in (device.get("manufacturer", "").title(), device.get("model")) if x)
        root = adb.whatsapp_root(a.variant)
        if not root:
            raise AdbError(f"No {adbmod.VARIANTS[a.variant][1]} folder found on the phone.")
        backup = adb.find_backup(root)
        if not backup:
            raise AdbError("No backup found. In WhatsApp: Settings → Chats → Chat backup → End-to-end encrypted "
                           "backup → use a 64-digit key, then tap Back up.")
        if backup.crypt != 15:
            raise crypt.CryptError(f"This is a crypt{backup.crypt} backup. Without root only crypt15 (64-digit key) backups can be opened.")
        if backup.mtime and (time.time() - backup.mtime) / 3600 > STALE_HOURS:
            warn(f"The phone's backup is {(time.time() - backup.mtime) / 86400:.1f} days old; newer messages won't be included.")

    job = new_job(a.out, device.get("model") or "android-import")
    wa_dir = job / "WhatsApp"
    db_dir = wa_dir / "Databases"
    db_dir.mkdir(parents=True, exist_ok=True)

    enabled = [] if local_mode else ["extract_db"]
    enabled += [] if plain_src else ["decrypt"]
    enabled += ["pull_media"] if (a.media and not local_mode) else []
    enabled += ["export"]
    pipe = Pipeline(ANDROID_STAGES, enabled)

    if local_mode:
        src = Path(a.local_backup)
        media_root = Path(a.local_media) if a.local_media else None
        if media_root and media_root.name.lower() == "media":
            media_root = media_root.parent
    else:
        src = android_pull_db(adb, backup, db_dir, pipe)
        media_root = wa_dir

    if plain_src:
        plain = src
    else:
        pipe.start("decrypt", "Deriving key…")
        plain = db_dir / "msgstore.db"
        crypt.decrypt_crypt15(src, plain, secret, on_progress=lambda p, m: pipe.update("decrypt", p, m), on_warn=warn)
        pipe.finish("decrypt", "Key accepted · database decrypted")

    # Keep the whole Backups/ folder (settings, stickers, wallpapers, wa.db…) so a restore is complete.
    if backup and not local_mode:
        remote_bk = f"{backup.root}/Backups"
        if adb.exists(remote_bk):
            rc, out = adb.pull(remote_bk, str(wa_dir))
            if rc != 0:
                warn(f"Some extra backup files could not be copied (restore will still work): {out[-160:]}")

    # Contacts (wa.db): since WhatsApp 2.26 it's backed up with the same key, which
    # gives real names instead of phone numbers, without root. Best effort only.
    contacts = None
    if backup and not plain_src:
        remote = adb.find_contacts(backup.root)
        if remote:
            enc_wa = db_dir / "wa.db.crypt15"
            local_copy = wa_dir / "Backups" / "wa.db.crypt15"
            if local_copy.exists():
                import shutil as _sh
                _sh.copyfile(local_copy, enc_wa)
                rc, out = 0, ""
            else:
                rc, out = adb.pull(remote, str(enc_wa))
            if rc == 0 and enc_wa.exists():
                try:
                    contacts = crypt.decrypt_crypt15(enc_wa, db_dir / "wa.db", secret)
                    log("Contact names loaded from wa.db backup.")
                except crypt.CryptError as e:
                    warn(f"Contacts backup could not be decrypted ({e}); showing phone numbers.")

    media = {"files": 0, "bytes": 0}
    if "pull_media" in enabled:
        # 2.26+ keeps new media in accounts/<id>/Media, but media from before the update stays in the
        # old WhatsApp/Media folder. Pull both (old first) so every message's file can be found.
        roots = [r for r in (root, backup.root) if adb.exists(f"{r}/Media")]
        media = android_pull_media(adb, list(dict.fromkeys(roots)), wa_dir, pipe, a.skip_statuses)

    if backup:
        device["remoteRoot"] = backup.root
        device["variant"] = a.variant
    return finish(a, job, plain, media_root, media, device, pipe, t0,
                  source=backup.path if backup else str(src), hashes={"backup": crypt.sha256_file(src)},
                  delete_plain=not a.keep_db and not plain_src, contacts=contacts)


# =================================================================== ios
def run_ios(a, secret: str, t0: float) -> int:
    if not a.ios_backup:
        raise ios.IosError("Choose an iPhone backup folder first.")
    enabled = (["decrypt", "extract_db"] + (["pull_media"] if a.media else [])
               + (["snapshot"] if a.keep_ios_backup else []) + ["export"])
    meta = ios.describe(Path(a.ios_backup))
    if not meta:
        raise ios.IosError("That folder is not an iPhone backup (Manifest.plist / Manifest.db missing).")
    job = new_job(a.out, meta["deviceName"])
    pipe = Pipeline(IOS_STAGES, enabled)

    pipe.start("decrypt", "Checking backup password…" if meta["encrypted"] else "Opening backup…")
    bk = ios.IosBackup(a.ios_backup, secret, a.variant)
    pipe.finish("decrypt", "Backup unlocked" if meta["encrypted"] else "Backup is not encrypted")

    pipe.start("extract_db", "Extracting ChatStorage.sqlite…")
    base = job / "iPhone"
    plain = bk.extract_db(base / "ChatStorage.sqlite")
    pipe.finish("extract_db", f"ChatStorage.sqlite · {plain.stat().st_size / 1048576:.1f} MB")

    media = {"files": 0, "bytes": 0}
    if a.media:
        pipe.start("pull_media", "Reading media index…")
        media = bk.extract_media(base, lambda p, m: pipe.update("pull_media", p, m))
        pipe.finish("pull_media", f"{media['files']:,} file{'s' if media['files'] != 1 else ''} · {media['bytes'] / 1048576:,.0f} MB")

    device = {"name": meta["deviceName"], "model": meta["product"], "ios": meta["iosVersion"], "udid": meta["udid"]}
    if a.keep_ios_backup:
        # Apple Devices keeps one backup per iPhone and overwrites it; this copy makes the archive restorable.
        pipe.start("snapshot", "Copying the full iPhone backup…")
        dest = job / "iPhoneBackup" / meta["udid"]
        copied = ios.copy_tree(Path(a.ios_backup), dest, lambda p, m: pipe.update("snapshot", p, m))
        device["iosBackupCopy"] = f"iPhoneBackup/{meta['udid']}"
        pipe.finish("snapshot", f"{copied / 1073741824:.1f} GB restorable copy saved")
    return finish(a, job, plain, base / "Message", media, device, pipe, t0, source=a.ios_backup,
                  hashes={}, delete_plain=not a.keep_db)


# =================================================================== shared tail
def finish(a, job, plain, media_root, media, device, pipe, t0, *, source, hashes, delete_plain, contacts=None) -> int:
    pipe.start("export", "Reading database…")
    stats, used = exporter.export(a.engine, plain, job, media_root, lambda p, m: pipe.update("export", p, m),
                                  contacts=contacts, book=getattr(a, "_book", None))
    pipe.finish("export", f"{stats['chats']:,} chats · {stats['messages']:,} messages")
    if plain.exists():
        hashes["database"] = crypt.sha256_file(plain)
    if delete_plain:
        plain.unlink(missing_ok=True)
        if contacts:
            Path(contacts).unlink(missing_ok=True)
        log("Decrypted databases removed (Keep database is off).")
    manifest = {
        "tool": f"WA-Vault {VERSION}", "platform": a.platform, "createdAt": datetime.now().isoformat(timespec="seconds"),
        "device": device, "source": source, "sha256": hashes, "media": media, "engine": used, "stats": stats,
    }
    (job / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    emit("done", index=str(job / "index.html"), jobDir=str(job), engine=used, platform=a.platform,
         stats={**stats, "mediaFiles": media["files"], "mediaBytes": media["bytes"], "seconds": round(time.time() - t0, 1)})
    return 0


def load_phonebook(a):
    """Read the optional .vcf up front so a bad file fails in a second, not after the media copy."""
    path = getattr(a, "contacts_vcf", None)
    if not path:
        return None
    try:
        book = vcard.load_vcf(path, getattr(a, "country_code", "") or "")
    except OSError as e:
        raise vcard.VcardError(f"Couldn't read the contacts file: {e}") from e
    if not len(book):
        warn("The contacts file has no contacts with phone numbers; chats will show numbers.")
        return None
    log(f"Contacts file loaded: {len(book):,} contacts with phone numbers.")
    return book


def cmd_backup(a) -> int:
    t0 = time.time()
    a._book = load_phonebook(a)
    secret = read_secret(a)
    return run_ios(a, secret, t0) if a.platform == "ios" else run_android(a, secret, t0)



# =================================================================== restore (Android)
def _pick_backup_file(db_dir: Path):
    cands = [p for p in db_dir.glob("msgstore*.db.crypt*") if re.search(r"\.crypt1[45]$", p.name)]
    cands.sort(key=lambda p: (p.name.startswith("msgstore.db."), p.stat().st_mtime), reverse=True)
    return cands[0] if cands else None


def _push_with_reconnect(adb: Adb, local: Path, remote_parent: str) -> tuple[bool, str]:
    for attempt in range(1, 4):
        rc, out = adb.push(str(local), remote_parent)
        if rc == 0:
            return True, ""
        if adb.state() != "device" or any(k in out.lower() for k in DROPPED):
            warn(dropped_msg(adb))
            if adb.wait_for_device(RECONNECT_WAIT):
                log(f"Phone reconnected; retrying '{local.name}' (attempt {attempt + 1}).")
                continue
            return False, "The phone didn't come back."
        return False, out[-200:]
    return False, "Too many retries."


def restore_ios(job: Path, manifest: dict, t0: float) -> int:
    """Put a saved full iPhone backup back where Apple Devices / iTunes look for it.
    The phone itself is then restored with Apple's own Restore Backup (WhatsApp on iPhone
    can only restore chats from iCloud, so a full-device restore is the only offline route)."""
    dev = manifest.get("device") or {}
    rel = dev.get("iosBackupCopy")
    src = job / rel if rel else None
    if not src or not (src / "Manifest.db").is_file():
        raise ios.IosError("This archive doesn't include a restorable iPhone backup. Turn on "
                           "“Keep a restorable copy” when backing up an iPhone.")
    udid = dev.get("udid") or src.name
    roots = ios.mobilesync_dirs()
    target_root = next((r for r in roots if (r / udid).exists()), None) or next((r for r in roots if r.is_dir()), roots[0])
    target_root.mkdir(parents=True, exist_ok=True)
    target = target_root / udid
    pipe = Pipeline(RESTORE_IOS_STAGES, ["safety", "push_db"])

    pipe.start("safety", "Checking for a newer backup of this iPhone…")
    aside = None
    if target.exists():
        aside = target_root / f"{udid}-before-wavault-{datetime.now():%Y%m%d-%H%M%S}"
        target.rename(aside)  # instant, nothing deleted
        log(f"The current backup of this iPhone was moved to {aside}")
    pipe.finish("safety", f"Kept as {aside.name}" if aside else "No other backup of this iPhone")

    pipe.start("push_db", "Copying the saved backup…")
    copied = ios.copy_tree(src, target, lambda p, m: pipe.update("push_db", p, m))
    pipe.finish("push_db", f"{copied / 1073741824:.1f} GB ready for Apple Devices")
    emit("done", restore=True, platform="ios", jobDir=str(job), target=str(target),
         safetyDir=str(aside) if aside else None, backup=udid,
         stats={"mediaFiles": 0, "mediaBytes": copied, "failedFolders": [], "seconds": round(time.time() - t0, 1)})
    return 0


def cmd_restore(a) -> int:
    """Android: put a saved WhatsApp backup back on the phone so WhatsApp offers to restore it.
    iPhone: put the saved full backup back for Apple Devices' Restore Backup."""
    t0 = time.time()
    job = Path(a.job).expanduser().resolve()
    if (job / "manifest.json").is_file():
        m = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
        if m.get("platform") == "ios":
            return restore_ios(job, m, t0)
    src = job / "WhatsApp"
    db = _pick_backup_file(src / "Databases")
    if not db:
        raise AdbError("This archive has no WhatsApp backup to restore (WhatsApp/Databases/msgstore.db.crypt15 is missing).")
    manifest = {}
    if (job / "manifest.json").is_file():
        manifest = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
    dev_info = manifest.get("device") or {}
    variant = a.variant or dev_info.get("variant") or "whatsapp"
    pkg, folder = adbmod.VARIANTS[variant]

    adb = Adb(adbmod.find_adb(a.adb), a.serial)
    state = adb.state()
    if state == "unauthorized":
        raise AdbError("The phone hasn't allowed this computer yet. Unlock it and tap Allow on the USB debugging prompt.")
    if state != "device":
        raise AdbError("No phone connected. Plug it in (or connect over Wi-Fi), unlock it and make sure debugging is on.")
    if not adb.installed(pkg):
        raise AdbError(f"{folder} isn't installed on this phone. Install it from the Play Store, but don't open it yet.")

    base = adb.whatsapp_root(variant) or f"/sdcard/Android/media/{pkg}/{folder}"
    targets = adb.data_roots(base)  # accounts/<id> folders (2.26+) and the classic folder
    original = dev_info.get("remoteRoot") or ""
    if f"/{folder}" in original:  # recreate the layout the backup came from (e.g. accounts/1001)
        same = base + original.split(f"/{folder}", 1)[1]
        if same not in targets:
            targets.insert(0, same)
    targets = list(dict.fromkeys(targets))
    media_target = targets[0]
    local_media = src / "Media"
    has_media = a.media and local_media.is_dir() and any(local_media.iterdir())
    pipe = Pipeline(RESTORE_STAGES, ["safety", "push_db"] + (["push_media"] if has_media else []))
    log(f"Restoring {db.name} ({db.stat().st_size / 1048576:.1f} MB) to {', '.join(targets)}")

    # 1. Safety copy of whatever backup the phone has now.
    pipe.start("safety", "Checking the phone for an existing backup…")
    safety = job / f"phone-before-restore-{datetime.now():%Y%m%d-%H%M%S}"
    saved = 0
    for i, t in enumerate(targets):
        for sub in ("Databases", "Backups"):
            remote = f"{t}/{sub}"
            if adb.exists(remote) and adb.list_dir(remote):
                dest = safety / "WhatsApp" / t[len(base):].lstrip("/")
                dest.mkdir(parents=True, exist_ok=True)
                rc, out = adb.pull(remote, str(dest))
                if rc != 0:
                    raise AdbError("Couldn't make a safety copy of the phone's current backup, so nothing was changed: "
                                   + out[-200:])
                saved += 1
        pipe.update("safety", (i + 1) / len(targets) * 100, f"Checked {i + 1} of {len(targets)} folders")
    pipe.finish("safety", f"Saved to {safety.name}" if saved else "No existing backup on the phone")
    if not saved:
        shutil.rmtree(safety, ignore_errors=True)

    # 2. Backup files. Older backups are renamed (not deleted) so WhatsApp can't prefer them.
    pipe.start("push_db", "Copying the backup…")
    for i, t in enumerate(targets):
        dbdir = f"{t}/Databases"
        adb.mkdirs(dbdir)
        for name in adb.list_dir(dbdir):
            if name.startswith("msgstore") and ".crypt" in name and not name.endswith(".wavault-old"):
                adb.shell(f"mv {adbmod.q(dbdir + '/' + name)} {adbmod.q(dbdir + '/' + name + '.wavault-old')}")
        rc, out = adb.push(str(db), dbdir + "/msgstore.db.crypt15")
        if rc != 0:
            raise AdbError(f"Couldn't copy the backup to the phone: {out[-200:]}")
        adb.shell(f"touch {adbmod.q(dbdir + '/msgstore.db.crypt15')}")  # newest backup on the phone
        extras = src / "Backups"
        if extras.is_dir():
            ok, err = _push_with_reconnect(adb, extras, t)
            if not ok:
                warn(f"Settings/sticker backups weren't copied ({err}); chats and media still restore.")
        elif (src / "Databases" / "wa.db.crypt15").is_file():
            adb.mkdirs(f"{t}/Backups")
            adb.push(str(src / "Databases" / "wa.db.crypt15"), f"{t}/Backups/wa.db.crypt15")
        pipe.update("push_db", (i + 1) / len(targets) * 100, f"Copied to {i + 1} of {len(targets)} folders")
    pipe.finish("push_db", f"{db.name} is now the newest backup on the phone")

    # 3. Media, into the folder WhatsApp reads after restoring.
    media = {"files": 0, "bytes": 0, "failedFolders": []}
    if has_media:
        pipe.start("push_media", "Copying media…")
        subs = [d for d in local_media.iterdir() if d.is_dir()]
        sizes = {d: local_tree_size(d)[0] for d in subs}
        total = sum(sizes.values()) or 1
        adb.mkdirs(f"{media_target}/Media")
        done_b = 0
        for d in subs:
            pipe.update("push_media", done_b / total * 100,
                        f"{d.name} · {done_b / 1048576:,.0f} / {total / 1048576:,.0f} MB")
            ok, err = _push_with_reconnect(adb, d, f"{media_target}/Media")
            if not ok:
                media["failedFolders"].append(d.name)
                warn(f"'{d.name}' wasn't fully copied: {err}")
                if "didn't come back" in err:
                    break
            done_b += sizes[d]
        media["bytes"], media["files"] = local_tree_size(local_media)
        pipe.finish("push_media", f"{media['files']:,} files · {media['bytes'] / 1048576:,.0f} MB")

    emit("done", restore=True, jobDir=str(job), target=media_target, safetyDir=str(safety) if saved else None,
         backup=db.name, variant=variant,
         stats={"mediaFiles": media["files"], "mediaBytes": media["bytes"],
                "failedFolders": media["failedFolders"], "seconds": round(time.time() - t0, 1)})
    return 0


# =================================================================== selftest
def _android_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript("""
      CREATE TABLE jid(_id INTEGER PRIMARY KEY, user TEXT, server TEXT, raw_string TEXT);
      CREATE TABLE chat(_id INTEGER PRIMARY KEY, jid_row_id INTEGER, subject TEXT);
      CREATE TABLE message(_id INTEGER PRIMARY KEY, chat_row_id INTEGER, from_me INTEGER, sender_jid_row_id INTEGER,
                           timestamp INTEGER, message_type INTEGER, text_data TEXT);
      CREATE TABLE message_media(message_row_id INTEGER, file_path TEXT, mime_type TEXT, media_name TEXT, file_size INTEGER);
      INSERT INTO jid VALUES (1,'233200000001','s.whatsapp.net','233200000001@s.whatsapp.net'),
                             (2,'120363000','g.us','120363000@g.us'),(3,'233200000002','s.whatsapp.net','233200000002@s.whatsapp.net');
      INSERT INTO chat VALUES (1,1,NULL),(2,2,'Family 🏠');""")
    now = int(time.time() * 1000)
    con.executemany("INSERT INTO message(_id,chat_row_id,from_me,sender_jid_row_id,timestamp,message_type,text_data) VALUES (?,?,?,?,?,?,?)", [
        (1, 1, 0, None, now - 90_000_000, 0, "Hello from the self-test! https://example.com"),
        (2, 1, 1, None, now - 89_000_000, 0, "Hi 👋\nSecond line"),
        (3, 1, 0, None, now - 3_600_000, 1, "Sunset"),
        (4, 2, 0, 3, now - 2000, 0, "Group message <b>escaped</b>"),
        (5, 2, 0, 3, now - 1000, 0, "Same sender, grouped bubble"),
        (6, 2, 1, None, now, 15, None)])
    con.execute("INSERT INTO message_media VALUES (3,'Media/WhatsApp Images/IMG-1.png','image/png','IMG-1.png',68)")
    con.commit()
    con.close()


def _png(w: int = 320, h: int = 200) -> bytes:
    """A small gradient PNG so the self-test archive shows a visible photo."""
    import struct
    import zlib as _z

    raw = b"".join(b"\x00" + bytes(c for x in range(w) for c in (20 + x * 60 // w, 120 + y * 100 // h, 90 + x * 120 // w)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", _z.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", _z.compress(raw)) + chunk(b"IEND", b"")


PNG = _png()


def _ios_backup(root: Path) -> Path:
    bk = root / "00008110-SELFTEST"
    bk.mkdir(parents=True)
    with open(bk / "Manifest.plist", "wb") as f:
        plistlib.dump({"IsEncrypted": False}, f)
    with open(bk / "Info.plist", "wb") as f:
        plistlib.dump({"Device Name": "Test iPhone", "Product Type": "iPhone15,2", "Product Version": "18.1",
                       "Last Backup Date": datetime.now()}, f)
    chat = root / "ChatStorage.sqlite"
    con = sqlite3.connect(chat)
    con.executescript("""
      CREATE TABLE ZWACHATSESSION(Z_PK INTEGER PRIMARY KEY, ZCONTACTJID TEXT, ZPARTNERNAME TEXT, ZLASTMESSAGEDATE REAL);
      CREATE TABLE ZWAGROUPMEMBER(Z_PK INTEGER PRIMARY KEY, ZMEMBERJID TEXT, ZCONTACTNAME TEXT);
      CREATE TABLE ZWAMEDIAITEM(Z_PK INTEGER PRIMARY KEY, ZMEDIALOCALPATH TEXT, ZTITLE TEXT, ZFILESIZE INTEGER,
                                ZLATITUDE REAL, ZLONGITUDE REAL);
      CREATE TABLE ZWAMESSAGE(Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER, ZISFROMME INTEGER, ZMESSAGEDATE REAL,
                              ZMESSAGETYPE INTEGER, ZTEXT TEXT, ZFROMJID TEXT, ZGROUPMEMBER INTEGER, ZMEDIAITEM INTEGER);
      INSERT INTO ZWACHATSESSION VALUES (1,'233200000009@s.whatsapp.net','Ama Mensah',0),(2,'1203@g.us','Uni Friends',0);
      INSERT INTO ZWAGROUPMEMBER VALUES (1,'233200000010@s.whatsapp.net','Kofi');
      INSERT INTO ZWAMEDIAITEM VALUES (1,'Media/233200000009@s.whatsapp.net/a/b/photo.png','Look!',68,NULL,NULL);""")
    t = time.time() - exporter.APPLE_EPOCH
    con.executemany("INSERT INTO ZWAMESSAGE VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, 1, 0, t - 500, 0, "Hey from an iPhone", None, None, None),
        (2, 1, 1, t - 400, 0, "Hi Ama!", None, None, None),
        (3, 1, 0, t - 300, 1, None, None, None, 1),
        (4, 2, 0, t - 100, 0, "Group hello", None, 1, None)])
    con.commit()
    con.close()
    files = [("ChatStorage.sqlite", chat.read_bytes()), ("Message/Media/233200000009@s.whatsapp.net/a/b/photo.png", PNG)]
    man = sqlite3.connect(bk / "Manifest.db")
    man.execute("CREATE TABLE Files(fileID TEXT PRIMARY KEY, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB)")
    for i, (rel, data) in enumerate(files):
        fid = f"{i:02x}" + "ab" * 19
        (bk / fid[:2]).mkdir(exist_ok=True)
        (bk / fid[:2] / fid).write_bytes(data)
        man.execute("INSERT INTO Files VALUES (?,?,?,1,NULL)", (fid, ios.DOMAINS["whatsapp"], rel))
    man.commit()
    man.close()
    return bk


def cmd_selftest(a) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="wavault-selftest-"))
    out = Path(a.out) if a.out else tmp / "out"
    base = dict(secret_stdin=False, out=str(out), serial=None, adb=None, variant="whatsapp", skip_statuses=True,
                engine=a.engine, keep_db=True, local_media=None, ios_backup=None, local_backup=None,
                keep_ios_backup=True)
    rc = 0
    if a.which in ("all", "android"):
        key = os.urandom(32).hex()
        db = tmp / "sample.db"
        _android_db(db)
        enc = tmp / "msgstore.db.crypt15"
        enc.write_bytes(crypt.encrypt_crypt15_for_test(db.read_bytes(), key))
        media = tmp / "WhatsApp" / "Media" / "WhatsApp Images"
        media.mkdir(parents=True)
        (media / "IMG-1.png").write_bytes(PNG)
        try:
            crypt.decrypt_crypt15(enc, tmp / "bad.db", os.urandom(32).hex())
            raise AssertionError("wrong key was accepted")
        except crypt.CryptError as e:
            log(f"wrong-key check ok: {e}")
        ns = argparse.Namespace(**base, platform="android", media=False, secret=key)
        ns.local_backup, ns.local_media = str(enc), str(tmp / "WhatsApp")
        rc |= cmd_backup(ns)
    if a.which in ("all", "ios"):
        import iphone_backup_decrypt  # noqa: F401 - proves the encrypted-backup library is bundled
        log("iphone_backup_decrypt available")
        bk = _ios_backup(tmp / "ios")
        found = ios.scan(str(tmp / "ios"))
        assert found and found[0]["deviceName"] == "Test iPhone", found
        ns = argparse.Namespace(**base, platform="ios", media=True, secret="")
        ns.ios_backup = str(bk)
        rc |= cmd_backup(ns)
    return rc


# =================================================================== main
def main() -> int:
    protocol.setup_streams()
    p = argparse.ArgumentParser(prog="wa-vault-engine")
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("detect")
    d.add_argument("--adb")

    ws = sub.add_parser("wireless-scan")
    ws.add_argument("--adb")
    wc = sub.add_parser("wireless-connect")
    wc.add_argument("--adb")
    wc.add_argument("--pair", metavar="IP:PORT", help="address in the phone's pairing window; the 6-digit code is read from stdin")
    wc.add_argument("--address", metavar="IP:PORT", help="address on the Wireless debugging screen")

    s = sub.add_parser("ios-scan")
    s.add_argument("--path", help="also look in / at this folder")

    b = sub.add_parser("backup")
    b.add_argument("--platform", choices=["android", "ios"], default="android")
    b.add_argument("--out", required=True)
    b.add_argument("--variant", choices=list(adbmod.VARIANTS), default="whatsapp")
    # "builtin" is the only fully offline renderer (Chat-Exporter's template pulls Tailwind from a CDN).
    b.add_argument("--engine", choices=["auto", "builtin", "chat-exporter"], default="builtin")
    b.add_argument("--secret-stdin", action="store_true", help="read 64-digit key / iTunes password from stdin")
    b.add_argument("--secret", help="(testing only; visible in the process list)")
    b.add_argument("--no-media", dest="media", action="store_false")
    b.add_argument("--no-keep-db", dest="keep_db", action="store_false")
    b.add_argument("--adb")
    b.add_argument("--serial")
    b.add_argument("--include-statuses", dest="skip_statuses", action="store_false")
    b.add_argument("--local-backup", help="Android offline import: msgstore.db.crypt15 or decrypted .db on this PC")
    b.add_argument("--local-media", help="Android offline import: WhatsApp folder containing Media/")
    b.add_argument("--ios-backup", help="iPhone backup folder (contains Manifest.db)")
    b.add_argument("--contacts-vcf", help="contacts exported as .vcf; fills in names for phone numbers")
    b.add_argument("--country-code", default="", help="your country calling code (e.g. 233) for local numbers in the .vcf")
    b.add_argument("--keep-ios-backup", action="store_true",
                   help="also keep a full copy of the iPhone backup so the archive can be restored later")

    r = sub.add_parser("restore", help="put an archive's WhatsApp backup back on an Android phone")
    r.add_argument("--job", required=True, help="archive folder (contains WhatsApp/Databases)")
    r.add_argument("--adb")
    r.add_argument("--serial")
    r.add_argument("--variant", choices=list(adbmod.VARIANTS))
    r.add_argument("--no-media", dest="media", action="store_false")

    t = sub.add_parser("selftest")
    t.add_argument("which", nargs="?", choices=["all", "android", "ios"], default="all")
    t.add_argument("--out")
    t.add_argument("--engine", choices=["auto", "builtin", "chat-exporter"], default="builtin")

    a = p.parse_args()
    try:
        return {"detect": cmd_detect, "wireless-scan": cmd_wireless_scan, "wireless-connect": cmd_wireless_connect,
                "ios-scan": cmd_ios_scan, "backup": cmd_backup, "restore": cmd_restore, "selftest": cmd_selftest}[a.cmd](a)
    except (AdbError, crypt.CryptError, ios.IosError, vcard.VcardError) as e:
        emit("error", message=str(e), kind=type(e).__name__)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        emit("error", message=f"{type(e).__name__}: {e}", kind="internal")
    return 1


if __name__ == "__main__":
    sys.exit(main())
