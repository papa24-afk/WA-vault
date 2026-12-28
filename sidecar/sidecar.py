"""WA-Vault engine - the bundled sidecar (compiled to wa-vault-engine.exe).

    sidecar detect                         list Android phones + WhatsApp backups on them
    sidecar wireless-scan                  phones on this Wi-Fi with Wireless debugging on
    sidecar wireless-connect ...           pair (code on stdin) and/or connect to a phone over Wi-Fi
    sidecar ios-scan [--path DIR]          list iPhone backups on this PC
    sidecar iphone-detect                  connected iPhones (through Apple Devices / iTunes' driver)
    sidecar backup --platform android ...  extract DB -> decrypt -> pull media -> build archive
    sidecar backup --platform ios ...      (back up connected iPhone ->) unlock backup -> extract DB -> media -> archive
    sidecar restore --job DIR [--to-iphone] Android: push the WhatsApp backup; iPhone: restore the phone directly
    sidecar add-contacts --job DIR         add an archive's saved contact names to a connected Android phone's Contacts
    sidecar transfer --job DIR ...         Android archive -> back up iPhone -> merge chats -> restore iPhone
    sidecar to-android --job DIR ...       iPhone chats -> added to an Android archive's own backup -> new archive
                                           (then `restore` puts it on the Android phone)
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
from typing import Optional

from wavault import adb as adbmod
from wavault import (address_book, backup_edit, crypt, exporter, ios, iphone, phone_contacts, protocol, to_android,
                     transfer, vcard, wireless)
from wavault.adb import Adb, AdbError, local_tree_size
from wavault.protocol import (ANDROID_STAGES, IOS_STAGES, RESTORE_IOS_STAGES, RESTORE_IPHONE_STAGES, RESTORE_STAGES,
                              TO_ANDROID_STAGES, TRANSFER_STAGES, Pipeline, emit, log, warn)

VERSION = "1.3.0"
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

    # The phone's own contacts (names and numbers), so a move or restore can put them on the new phone.
    phone_cards = _read_phone_contacts(adb) if adb and getattr(a, "save_contacts", True) else []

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
                  delete_plain=not a.keep_db and not plain_src, contacts=contacts, phone_cards=phone_cards)


def _read_phone_contacts(adb: Adb) -> list:
    try:
        cards = phone_contacts.read_cards(adb)
    except (phone_contacts.ContactsError, AdbError) as e:
        warn(f"The phone's contacts couldn't be read ({e}), so this backup doesn't include them.")
        return []
    log(f"Saved the phone's contacts: {vcard.people(cards):,} people with phone numbers.")
    return cards


def _read_iphone_contacts(extract, work: Path) -> list:
    """The iPhone's contacts from its backup. extract(relativePath, dest) copies a HomeDomain file out."""
    try:
        cards = address_book.from_backup(extract, work)
    except Exception as e:  # noqa: BLE001 - contacts are a bonus; the chats matter
        log(f"The iPhone's contacts couldn't be read from the backup ({e}).", "warn")
        return []
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if cards:
        log(f"Read the iPhone's contacts: {vcard.people(cards):,} people with phone numbers.")
    return cards


# =================================================================== ios
def _space_warning(info: dict, out: str) -> None:
    where = Path(out).expanduser().resolve()
    while not where.exists() and where.parent != where:  # the output folder may not exist yet
        where = where.parent
    free, used = shutil.disk_usage(where).free, info.get("usedBytes")
    if used and free < used:
        warn(f"This PC has {free / 1e9:,.0f} GB free and the iPhone has {used / 1e9:,.0f} GB in use. "
             "The backup may not fit; free some space if it stops.")


def _backup_iphone(a, secret: str, pipe_stages: list[str]) -> tuple[Path, Path, dict, Pipeline]:
    """Back up the connected iPhone into a new archive folder, the way Apple Devices' Back Up Now does.
    Returns (archive folder, backup folder, phone facts, pipeline)."""
    iphone.forward_logs(lambda level, m: log(m, level))
    info = iphone.device(getattr(a, "udid", None) or None)
    app = "WhatsApp Business" if a.variant == "business" else "WhatsApp"
    has = info.get("whatsappBusiness" if a.variant == "business" else "whatsapp")
    if has is False:
        raise iphone.IphoneError(f"{app} isn't installed on the iPhone, so there are no chats to back up.", "whatsapp")
    if has is None:
        warn(f"Couldn't check whether {app} is installed on the iPhone.")
    if info.get("encrypted") and not secret:
        raise iphone.IphoneError("This iPhone encrypts its backups. Enter its backup password (the one set in iTunes or "
                                 "Apple Devices when “Encrypt local backup” was turned on).", "password")
    _space_warning(info, a.out)
    job = new_job(a.out, info["name"])
    pipe = Pipeline(IOS_STAGES, pipe_stages)
    pipe.start("backup", f"Backing up {info['name']}… keep it connected and unlocked")
    try:
        bk = iphone.backup(info["udid"], job / "iPhoneBackup", lambda p, m: pipe.update("backup", p, m))
    except BaseException:
        shutil.rmtree(job, ignore_errors=True)  # a half-made backup is no use to anyone
        raise
    pipe.finish("backup", f"{ios.tree_size(bk) / 1073741824:,.1f} GB")
    return job, bk, info, pipe


def run_ios(a, secret: str, t0: float) -> int:
    live = bool(getattr(a, "from_iphone", False))
    if not live and not a.ios_backup:
        raise ios.IosError("Choose an iPhone backup folder first.")
    enabled = ((["backup"] if live else []) + ["decrypt", "extract_db"] + (["pull_media"] if a.media else [])
               + (["snapshot"] if a.keep_ios_backup and not live else []) + ["export"])
    if live:
        job, src, info, pipe = _backup_iphone(a, secret, enabled)
    else:
        src = Path(a.ios_backup)
    meta = ios.describe(src)
    if not meta:
        raise ios.IosError("That folder is not an iPhone backup (Manifest.plist / Manifest.db missing).")
    if not live:
        job = new_job(a.out, meta["deviceName"])
        pipe = Pipeline(IOS_STAGES, enabled)

    try:
        pipe.start("decrypt", "Checking backup password…" if meta["encrypted"] else "Opening backup…")
        bk = ios.IosBackup(str(src), secret, a.variant)
        pipe.finish("decrypt", "Backup unlocked" if meta["encrypted"] else "Backup is not encrypted")

        pipe.start("extract_db", "Extracting ChatStorage.sqlite…")
        base = job / "iPhone"
        plain = bk.extract_db(base / "ChatStorage.sqlite")
        pipe.finish("extract_db", f"ChatStorage.sqlite · {plain.stat().st_size / 1048576:.1f} MB")
        # The iPhone's own contacts (names and numbers), so a move can put them on the new phone.
        phone_cards = _read_iphone_contacts(lambda rel, dest: bk.extract_other(address_book.DOMAIN, rel, dest),
                                            job / ".contacts") if getattr(a, "save_contacts", True) else []

        media = {"files": 0, "bytes": 0}
        if a.media:
            pipe.start("pull_media", "Reading media index…")
            media = bk.extract_media(base, lambda p, m: pipe.update("pull_media", p, m))
            pipe.finish("pull_media", f"{media['files']:,} file{'s' if media['files'] != 1 else ''} · {media['bytes'] / 1048576:,.0f} MB")
    except BaseException as e:
        if live:
            # The backup itself took a long time and is fine: keep it so a retry (e.g. with the right
            # password) doesn't have to back up the iPhone again.
            for p in job.iterdir():
                if p.name != "iPhoneBackup":
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            warn(f"The iPhone backup was kept in {src}. To try again without backing up the iPhone again, "
                 "choose “Backup on this PC” and pick that folder.")
        raise e

    device = {"name": meta["deviceName"], "model": meta["product"], "ios": meta["iosVersion"], "udid": meta["udid"],
              "encrypted": bool(meta["encrypted"])}
    if live:
        if a.keep_ios_backup:
            device["iosBackupCopy"] = f"iPhoneBackup/{src.name}"  # the backup was made right here: no copy needed
        else:
            shutil.rmtree(job / "iPhoneBackup", ignore_errors=True)
            log("Full iPhone backup removed (Keep a restorable copy is off).")
    elif a.keep_ios_backup:
        # Apple Devices keeps one backup per iPhone and overwrites it; this copy makes the archive restorable.
        pipe.start("snapshot", "Copying the full iPhone backup…")
        dest = job / "iPhoneBackup" / meta["udid"]
        copied = ios.copy_tree(src, dest, lambda p, m: pipe.update("snapshot", p, m))
        device["iosBackupCopy"] = f"iPhoneBackup/{meta['udid']}"
        pipe.finish("snapshot", f"{copied / 1073741824:.1f} GB restorable copy saved")
    return finish(a, job, plain, base / "Message", media, device, pipe, t0,
                  source=f"connected iPhone ({info['name']})" if live else a.ios_backup,
                  hashes={}, delete_plain=not a.keep_db, phone_cards=phone_cards)


# =================================================================== shared tail
def finish(a, job, plain, media_root, media, device, pipe, t0, *, source, hashes, delete_plain, contacts=None,
           phone_cards=None) -> int:
    # The phone's contacts (phone_cards: its Contacts app), plus on Android the names in wa.db, are saved
    # with the archive so a move or a restore onto another phone brings them along.
    cards = list(phone_cards or [])
    if a.platform == "android" and contacts:
        names = exporter.address_book(contacts)
        if names:
            lids = exporter.lid_map(plain) if plain.exists() else {}
            cards = vcard.merge_cards(cards, vcard.contact_cards((lids.get(j, j), n) for j, n in names.items()))
    pipe.start("export", "Reading database…")
    stats, used = exporter.export(a.engine, plain, job, media_root, lambda p, m: pipe.update("export", p, m),
                                  contacts=contacts,
                                  book=getattr(a, "_book", None) or (vcard.book_from_cards(cards) if cards else None))
    pipe.finish("export", f"{stats['chats']:,} chats · {stats['messages']:,} messages")
    if plain.exists():
        hashes["database"] = crypt.sha256_file(plain)
    saved_contacts = save_contacts(job, cards, CONTACTS_FILES["backup"], "backup")
    if delete_plain:
        plain.unlink(missing_ok=True)
        if contacts:
            Path(contacts).unlink(missing_ok=True)
        log("Decrypted databases removed (Keep database is off).")
    manifest = {
        "tool": f"WA-Vault {VERSION}", "platform": a.platform, "createdAt": datetime.now().isoformat(timespec="seconds"),
        "device": device, "source": source, "sha256": hashes, "media": media, "engine": used, "stats": stats,
    }
    if saved_contacts:
        manifest["contacts"] = saved_contacts
    (job / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    emit("done", index=str(job / "index.html"), jobDir=str(job), engine=used, platform=a.platform,
         stats={**stats, "mediaFiles": media["files"], "mediaBytes": media["bytes"], "seconds": round(time.time() - t0, 1)})
    return 0


CONTACTS_FILES = {"iPhone": "Contacts from iPhone.vcf", "Android": "Contacts from Android.vcf", "backup": "Contacts.vcf"}


def save_contacts(job: Path, cards: list, file_name: str, source: str) -> Optional[dict]:
    """WhatsApp shows names only from the phone's own Contacts, so the names go next to the archive as a .vcf
    for the new phone to import. Returns the manifest's "contacts" entry (None when there are no names)."""
    if not cards:
        return None
    vcard.save_vcards(job / file_name, cards)
    n = vcard.people(cards)
    log(f"Saved {n:,} contact{'' if n == 1 else 's'} in {file_name}, for the new phone's Contacts.")
    return {"file": file_name, "count": n, "from": source}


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


def _saved_ios_backup(job: Path, manifest: dict) -> Path:
    rel = (manifest.get("device") or {}).get("iosBackupCopy")
    src = job / rel if rel else None
    if not src or not (src / "Manifest.db").is_file():
        raise ios.IosError("This archive doesn't include a restorable iPhone backup. Turn on "
                           "“Keep a restorable copy” when backing up an iPhone.")
    return src


def _ios_version(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


# What the iPhone may write into the backup folder during a restore. Everything else is only read.
_RESTORE_WRITABLE = ("Manifest.plist", "Manifest.db", "Info.plist", "Status.plist")


def restore_iphone(job: Path, manifest: dict, a, t0: float) -> int:
    """Restore the connected iPhone from the archive's saved full backup, the way Apple Devices'
    Restore Backup does (WhatsApp on iPhone can only restore chats from iCloud, so a full-device
    restore is the only offline route). The saved backup itself is never changed."""
    src = _saved_ios_backup(job, manifest)
    password = read_secret(a)
    meta = ios.describe(src) or {}
    iphone.forward_logs(lambda level, m: log(m, level))
    pipe = Pipeline(RESTORE_IPHONE_STAGES, [s for s, _, _ in RESTORE_IPHONE_STAGES])

    # 1. Everything that would make Apple refuse, before anything is sent to the phone.
    pipe.start("check", "Checking the iPhone…")
    info = iphone.device(getattr(a, "udid", None) or None)
    if info.get("findMy"):
        raise iphone.IphoneError("Turn off Find My on the iPhone first (Settings → your name → Find My → Find My iPhone). "
                                 "Apple doesn't allow restoring an iPhone while it's on.", "findmy")
    if info.get("findMy") is None:
        warn("Couldn't check Find My. If it's on, Apple will refuse the restore; turn it off now.")
    if meta.get("encrypted") and not password:
        raise iphone.IphoneError("This backup is encrypted. Enter the iPhone backup password it was made with.", "password")
    made_on, phone_ios = meta.get("iosVersion") or "", info.get("ios") or ""
    if made_on and phone_ios and _ios_version(made_on) > _ios_version(phone_ios):
        raise iphone.IphoneError(f"This backup is from iOS {made_on}, newer than the iPhone's iOS {phone_ios}. Update the "
                                 "iPhone (Settings → General → Software Update), then try again.", "ios")
    if meta.get("udid") and info["udid"] != meta["udid"]:
        warn(f"This backup was made on {meta.get('deviceName') or 'another iPhone'} and is being restored onto "
             f"{info['name']}. Apple allows that; the iPhone becomes a copy of the one in the backup.")
    if meta.get("encrypted"):
        # Check it here, so a typo fails now instead of after the iPhone has started restoring.
        pipe.update("check", 30, "Checking the backup password…", force=True)
        try:
            ios.IosBackup(str(src), password)
        except ios.IosError as e:
            raise iphone.IphoneError("That isn't this backup's password. It's the one that was set in iTunes or Apple Devices "
                                     "(“Encrypt local backup”) when the backup was made.", "password") from e
    pipe.finish("check", f"{info['name']} · iOS {phone_ios or '?'}")

    # 2. Restore from a linked copy, so nothing the phone writes can reach the saved backup.
    pipe.start("prepare", "Preparing the saved backup…")
    stage = job / f".wv-restore-{datetime.now():%Y%m%d-%H%M%S}"
    staged = stage / src.name
    try:
        backup_edit.link_copy(src, staged)
        for name in _RESTORE_WRITABLE:  # real copies: a write through a hard link would change the original
            if (src / name).is_file():
                (staged / name).unlink(missing_ok=True)
                shutil.copy2(src / name, staged / name)
        size = ios.tree_size(src)
        pipe.finish("prepare", f"{size / 1073741824:,.1f} GB")

        # 3. From here on the iPhone is being changed: the app doesn't offer Cancel.
        pipe.start("restore", "Restoring… keep the iPhone connected and unlocked")
        iphone.restore(info["udid"], stage, src.name, password, lambda p, m: pipe.update("restore", p, m))
        pipe.finish("restore", "Done · the iPhone is restarting")
    finally:
        shutil.rmtree(stage, ignore_errors=True)  # removes only the links; the saved backup stays

    manifest.setdefault("restores", []).append(
        {"at": datetime.now().isoformat(timespec="seconds"), "iphone": info["name"], "udid": info["udid"]})
    (job / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    emit("done", restore=True, platform="ios", direct=True, iphone=info["name"], jobDir=str(job),
         stats={"mediaFiles": 0, "mediaBytes": size, "failedFolders": [], "seconds": round(time.time() - t0, 1)})
    return 0


def restore_ios(job: Path, manifest: dict, t0: float) -> int:
    """Put a saved full iPhone backup back where Apple Devices / iTunes look for it, for Apple's
    own Restore Backup. (restore_iphone restores a connected iPhone directly instead.)"""
    dev = manifest.get("device") or {}
    src = _saved_ios_backup(job, manifest)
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


PHONE_DOWNLOADS = "/sdcard/Download"


def archive_contacts(job: Path, manifest: dict) -> Optional[dict]:
    """The archive's saved contact names ({file, count, from} plus the full path), if the file is there."""
    c = manifest.get("contacts") or {}
    path = job / c["file"] if c.get("file") else None
    return {**c, "path": str(path)} if path and path.is_file() else None


def _push_vcf(adb: Adb, local: Path, name: str) -> Optional[str]:
    """Copy a .vcf to the phone's Download folder, to open in Contacts there. Returns where it went."""
    remote = f"{PHONE_DOWNLOADS}/{name}"
    try:
        adb.mkdirs(PHONE_DOWNLOADS)
        rc, out = adb.push(str(local), remote)
    except AdbError as e:
        rc, out = 1, str(e)
    if rc != 0:
        warn(f"The contact names weren't copied to the phone ({out[-160:].strip()}). {name} is in the archive "
             "folder: copy it to the phone and open it there to add the names.")
        return None
    # So the Files and Downloads apps list it straight away (harmless where the broadcast is ignored).
    adb.shell(f"am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d {adbmod.q('file://' + remote)}")
    log(f"Copied {name} to the phone: {remote}")
    return remote


def _contacts_to_phone(adb: Adb, job: Path, manifest: dict, progress=None) -> Optional[dict]:
    """Put the archive's saved contact names into the phone's Contacts (WhatsApp shows names only from there).
    Names the phone already has are skipped. If the phone won't take them over USB, the .vcf goes to its
    Download folder to open there instead. Never fails the restore."""
    c = archive_contacts(job, manifest)
    if not c:
        return None
    entry = {"file": c["file"], "count": c["count"], "from": c.get("from"), "added": 0, "skipped": 0}
    try:
        res = phone_contacts.add_contacts(adb, vcard.read_cards(c["path"]), progress)
    except (phone_contacts.ContactsError, AdbError, OSError) as e:
        warn(f"This phone didn't let WA-Vault add the names to Contacts ({e}). {c['file']} goes to its Download "
             "folder instead: open it there to add them.")
        remote = _push_vcf(adb, Path(c["path"]), c["file"])
        return {**entry, **({"remote": remote} if remote else {})}
    entry.update(added=res["added"], skipped=res["skipped"])
    log(f"Added {res['added']:,} contact name{'' if res['added'] == 1 else 's'} to the phone's Contacts"
        + (f" ({res['skipped']:,} already there)" if res["skipped"] else "") + ".")
    if res["failed"]:
        entry["failed"] = len(res["failed"])
        with tempfile.TemporaryDirectory(prefix="wv-contacts-") as tmp:
            rest = Path(tmp) / c["file"]
            vcard.save_vcards(rest, res["failed"])
            remote = _push_vcf(adb, rest, c["file"])
        if remote:
            entry["remote"] = remote
    return entry


def _connected(adb: Adb) -> None:
    state = adb.state()
    if state == "unauthorized":
        raise AdbError("The phone hasn't allowed this computer yet. Unlock it and tap Allow on the USB debugging prompt.")
    if state != "device":
        raise AdbError("No phone connected. Plug it in (or connect over Wi-Fi), unlock it and make sure debugging is on.")


def cmd_add_contacts(a) -> int:
    """Add an archive's saved contact names to a connected Android phone's Contacts, for a phone whose chats
    are already restored. Emits one "contacts" event."""
    job = Path(a.job).expanduser().resolve()
    manifest = json.loads((job / "manifest.json").read_text(encoding="utf-8")) if (job / "manifest.json").is_file() else {}
    if not archive_contacts(job, manifest):
        raise AdbError("This archive has no contact names saved. Move the chats again with this version of WA-Vault, "
                       "then add the names from the new archive.")
    adb = Adb(adbmod.find_adb(a.adb), a.serial)
    _connected(adb)

    def tick(i: int, n: int) -> None:
        if i == n or i % 10 == 0:
            log(f"Contact names: {i:,} of {n:,}")

    res = _contacts_to_phone(adb, job, manifest, tick)
    emit("contacts", **res)
    return 0


def cmd_restore(a) -> int:
    """Android: put a saved WhatsApp backup back on the phone so WhatsApp offers to restore it.
    iPhone: restore the connected iPhone from the saved full backup (--to-iphone), or put that
    backup back for Apple Devices' Restore Backup."""
    t0 = time.time()
    job = Path(a.job).expanduser().resolve()
    if (job / "manifest.json").is_file():
        m = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
        if m.get("platform") == "ios":
            return restore_iphone(job, m, a, t0) if getattr(a, "to_iphone", False) else restore_ios(job, m, t0)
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
    _connected(adb)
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
    has_contacts = getattr(a, "contacts", True) and archive_contacts(job, manifest) is not None
    pipe = Pipeline(RESTORE_STAGES, ["safety", "push_db"] + (["contacts"] if has_contacts else [])
                    + (["push_media"] if has_media else []))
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

    # The old phone's contact names, into this phone's Contacts app (WhatsApp shows names only from there).
    names = None
    if has_contacts:
        pipe.start("contacts", "Adding contact names to the phone…")
        names = _contacts_to_phone(adb, job, manifest,
                                   lambda i, n: pipe.update("contacts", i / n * 100, f"{i:,} of {n:,} names"))
        if not names:
            done_msg = "Contact names not added"
        elif names["added"]:
            done_msg = f"{names['added']:,} names added to Contacts"
        elif names.get("remote"):
            done_msg = "Copied the names file to the phone's Download folder"
        else:
            done_msg = "The names are already on the phone"
        pipe.finish("contacts", done_msg)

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
         backup=db.name, variant=variant, contacts=names,
         stats={"mediaFiles": media["files"], "mediaBytes": media["bytes"],
                "failedFolders": media["failedFolders"], "seconds": round(time.time() - t0, 1)})
    return 0


# =================================================================== transfer (Android -> iPhone)
def cmd_iphone_detect(a) -> int:
    iphone.forward_logs(lambda level, m: log(m, level))
    emit("iphones", **iphone.detect())
    return 0


def _transfer_secrets(a) -> tuple[str, str]:
    """(iPhone backup password, Android 64-digit key). On stdin: one per line, either may be empty."""
    if getattr(a, "secret_stdin", False):
        return sys.stdin.readline().rstrip("\r\n"), sys.stdin.readline().rstrip("\r\n")
    return (getattr(a, "password", None) or os.environ.get("WAVAULT_IOS_PASSWORD", ""),
            getattr(a, "key", None) or os.environ.get("WAVAULT_SECRET", ""))


def _android_source(job: Path, key: str, work: Path) -> tuple[Path, Path | None]:
    """The archive's decrypted msgstore.db (decrypting its saved crypt15 backup if it kept none),
    and wa.db for contact names when there is one."""
    db_dir = job / "WhatsApp" / "Databases"
    plain = db_dir / "msgstore.db"
    if not plain.is_file():
        enc = _pick_backup_file(db_dir) if db_dir.is_dir() else None
        if not enc:
            raise transfer.TransferError("This archive has no WhatsApp database to move (WhatsApp/Databases is empty).")
        if not key:
            raise crypt.CryptError("Enter the 64-digit key of this Android backup.")
        plain = work / "msgstore.db"
        crypt.decrypt_crypt15(enc, plain, key, on_warn=warn)
    contacts = db_dir / "wa.db" if (db_dir / "wa.db").is_file() else None
    if contacts is None and key:
        for enc_wa in (job / "WhatsApp" / "Backups" / "wa.db.crypt15", db_dir / "wa.db.crypt15"):
            if enc_wa.is_file():
                try:
                    contacts = crypt.decrypt_crypt15(enc_wa, work / "wa.db", key)
                    break
                except crypt.CryptError as e:
                    warn(f"Contact names couldn't be read ({e}); new chats will show phone numbers.")
    return plain, contacts


def _check_iphone(info: dict, variant: str, password: str, out: str) -> None:
    """Stop before the long backup if the restore at the end can't work."""
    app = "WhatsApp Business" if variant == "business" else "WhatsApp"
    has = info.get("whatsappBusiness" if variant == "business" else "whatsapp")
    if has is False:
        raise iphone.IphoneError(f"{app} isn't installed on the iPhone. Install it, verify your number, then try again.",
                                 "whatsapp")
    if has is None:
        warn(f"Couldn't check whether {app} is installed on the iPhone.")
    if info.get("findMy"):
        raise iphone.IphoneError("Turn off Find My on the iPhone first (Settings → your name → Find My → Find My iPhone). "
                                 "Apple doesn't allow restoring an iPhone while it's on.", "findmy")
    if info.get("findMy") is None:
        warn("Couldn't check Find My. If it's on, the restore at the end will be refused; turn it off now.")
    if info.get("encrypted") and not password:
        raise iphone.IphoneError("This iPhone encrypts its backups. Enter the backup password.", "password")
    _space_warning(info, out)


def cmd_transfer(a) -> int:
    """Back up the connected iPhone, add the Android archive's chats to that backup, save it as an
    archive (with an untouched copy of the original backup), then restore it onto the iPhone."""
    t0 = time.time()
    src = Path(a.job).expanduser().resolve()
    src_manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8")) if (src / "manifest.json").is_file() else {}
    if src_manifest.get("platform") == "ios":
        raise transfer.TransferError("That archive came from an iPhone. Choose an Android archive to move to the iPhone.")
    variant = a.variant or (src_manifest.get("device") or {}).get("variant") or "whatsapp"
    domain = ios.DOMAINS[variant]
    password, key = _transfer_secrets(a)
    offline = bool(a.from_backup)
    do_restore = a.restore and not offline
    iphone.forward_logs(lambda level, m: log(m, level))
    pipe = Pipeline(TRANSFER_STAGES, ["read_android", "backup", "convert"] + (["media"] if a.media else [])
                    + ["export"] + (["restore"] if do_restore else []))
    work = Path(tempfile.mkdtemp(prefix="wv-transfer-"))
    job = None
    archived = False
    try:
        # 1. Android first: a wrong key fails in seconds, not after a long iPhone backup.
        pipe.start("read_android", "Opening the Android backup…")
        plain, contacts = _android_source(src, key, work)
        con = sqlite3.connect(plain.resolve().as_uri() + "?mode=ro", uri=True)  # as_uri escapes '#', '?', spaces
        try:
            total = con.execute("SELECT COUNT(*) FROM message").fetchone()[0]
        except sqlite3.DatabaseError as e:
            raise transfer.TransferError(f"The Android database can't be read: {e}") from e
        finally:
            con.close()
        pipe.finish("read_android", f"{total:,} messages" + (" · contact names found" if contacts else ""))

        # 2. A fresh full backup of the iPhone; an untouched copy of it is kept next to the merged one.
        if offline:
            meta = ios.describe(Path(a.from_backup))
            if not meta:
                raise ios.IosError("That folder is not an iPhone backup (Manifest.plist / Manifest.db missing).")
            info = {"udid": meta["udid"] or Path(a.from_backup).name, "name": meta["deviceName"],
                    "product": meta["product"], "ios": meta["iosVersion"], "encrypted": meta["encrypted"]}
            if info["encrypted"] and not password:
                raise iphone.IphoneError("This backup is encrypted. Enter the iPhone backup password.", "password")
        else:
            info = iphone.device(a.udid)
            _check_iphone(info, variant, password, a.out)
        udid = info["udid"]
        job = new_job(a.out, f"{info['name']}-from-android")
        bk_root = job / "iPhoneBackup"
        bk, original = bk_root / udid, job / "iPhoneBackup-original" / udid
        pipe.start("backup", "Copying the iPhone backup…" if offline else
                   f"Backing up {info['name']}… keep it connected and unlocked")
        prog = lambda p, m: pipe.update("backup", p * 0.97, m)  # noqa: E731
        if offline:
            backup_edit.link_copy(Path(a.from_backup), bk, prog)
        else:
            iphone.backup(udid, bk_root, prog)
        how = backup_edit.link_copy(bk, original)
        size = ios.tree_size(bk)
        log(f"Untouched copy of the iPhone backup kept in {original} ({how}).")
        pipe.finish("backup", f"{size / 1073741824:,.1f} GB · original kept")

        # 3. Merge the chats into the backup's WhatsApp database.
        pipe.start("convert", "Unlocking the iPhone backup…" if info.get("encrypted") else "Opening the iPhone backup…")
        ed = backup_edit.BackupEditor(bk, password)
        try:
            cs = work / "iphone" / "ChatStorage.sqlite"
            if not ed.extract(domain, "ChatStorage.sqlite", cs):
                app = "WhatsApp Business" if variant == "business" else "WhatsApp"
                raise transfer.TransferError(f"{app} on the iPhone hasn't been set up yet. Open it, verify your number and "
                                             "finish setup, then try again.")
            for ext in ("-wal", "-shm"):  # the newest iPhone messages may still be in the write-ahead log
                ed.extract(domain, f"ChatStorage.sqlite{ext}", Path(f"{cs}{ext}"))
            res = transfer.merge(plain, cs, src / "WhatsApp", contacts=contacts, include_media=a.media,
                                 progress=lambda p, m: pipe.update("convert", p * 0.95, m))
            for what, n in res.skipped.items():
                log(f"Not moved: {n:,} {what}")
            if res.duplicates:
                log(f"{res.duplicates:,} message{' was' if res.duplicates == 1 else 's were'} already on the iPhone "
                    "and left as they are.")
            if not res.messages:
                raise transfer.TransferError("Nothing to move: every message in this archive is already on the iPhone.")
            ed.write(domain, "ChatStorage.sqlite", cs)
            for ext in ("-wal", "-shm"):  # everything is in the database file now; stale log pages would undo it
                if ed.has(domain, f"ChatStorage.sqlite{ext}"):
                    ed.write(domain, f"ChatStorage.sqlite{ext}", b"")
            pipe.finish("convert", f"{res.messages:,} messages · {res.chats_new:,} new chats · {res.chats_merged:,} merged")

            # 4. Media files, into WhatsApp's own folder layout in the backup.
            if a.media:
                pipe.start("media", "Adding media…")
                tmpl = ed.find(domain, "Message/Media/%")
                template = (domain, tmpl[1]) if tmpl else (domain, "ChatStorage.sqlite")
                total_b = sum(m.src.stat().st_size for m in res.media) or 1
                done_b = 0
                for n, mc in enumerate(res.media, 1):
                    st = mc.src.stat()
                    ed.write(domain, f"Message/{mc.rel}", mc.src, template=template, mtime=st.st_mtime)
                    done_b += st.st_size
                    pipe.update("media", done_b / total_b * 100, f"{n:,} / {len(res.media):,} files")
                if res.media_missing:
                    warn(f"{res.media_missing:,} photos/files weren't in the archive, so those messages show without them.")
                pipe.finish("media", f"{len(res.media):,} files · {done_b / 1048576:,.0f} MB")
            ed.save()
        except BaseException:
            ed.close()
            raise

        # 5. Read the merged backup back with a second, independent reader before the phone is touched,
        #    and save it as an archive (so it's in Archives even if the restore fails).
        pipe.start("export", "Checking the new backup…")
        base = job / "iPhone"
        rb = ios.IosBackup(str(bk), password, variant)
        plain_ios = rb.extract_db(base / "ChatStorage.sqlite")
        if crypt.sha256_file(plain_ios) != crypt.sha256_file(cs):
            raise transfer.TransferError("The new iPhone backup didn't read back correctly, so the iPhone was not touched.")
        media = {"files": 0, "bytes": 0}
        if a.media:
            media = rb.extract_media(base, lambda p, m: pipe.update("export", 5 + p * 0.55, m))
        stats, used = exporter.export(a.engine, plain_ios, job, base / "Message",
                                      lambda p, m: pipe.update("export", 60 + p * 0.4, m))
        src_dev = src_manifest.get("device") or {}
        # The Android phone's contacts saved with its backup, plus the names its WhatsApp showed, for the iPhone.
        android_book = archive_contacts(src, src_manifest)
        if android_book:
            res.contacts = vcard.merge_cards(vcard.read_cards(android_book["path"]), res.contacts)
        saved_contacts = save_contacts(job, res.contacts, CONTACTS_FILES["Android"], "Android")
        manifest = {
            "tool": f"WA-Vault {VERSION}", "platform": "ios", "createdAt": datetime.now().isoformat(timespec="seconds"),
            "device": {"name": info["name"], "model": info.get("product"), "ios": info.get("ios"), "udid": udid,
                       "iosBackupCopy": f"iPhoneBackup/{udid}", "originalBackup": f"iPhoneBackup-original/{udid}"},
            "source": str(bk), "sha256": {"database": crypt.sha256_file(plain_ios)}, "media": media, "engine": used,
            "stats": stats,
            "transfer": {"fromArchive": str(src), "fromDevice": src_dev.get("name") or src_dev.get("model"),
                         "variant": variant, "restored": False, **res.stats()},
        }
        if saved_contacts:
            manifest["contacts"] = saved_contacts
        mpath = job / "manifest.json"
        mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        archived = True
        pipe.finish("export", f"{stats['chats']:,} chats · {stats['messages']:,} messages")

        # 6. Restore. From here on the iPhone is being changed: the app doesn't offer Cancel.
        if do_restore:
            pipe.start("restore", "Restoring… keep the iPhone connected and unlocked")
            try:
                iphone.restore(udid, bk_root, udid, password, lambda p, m: pipe.update("restore", p, m))
            except iphone.IphoneError as e:
                raise iphone.IphoneError(f"The iPhone wasn't restored: {e} The merged chats are saved in Archives, "
                                         "where Restore can put them on the iPhone with Apple Devices.", e.kind) from e
            manifest["transfer"].update(restored=True, restoredAt=datetime.now().isoformat(timespec="seconds"))
            mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            pipe.finish("restore", "Done · the iPhone is restarting")

        emit("done", transfer=True, restored=do_restore, platform="ios", index=str(job / "index.html"), jobDir=str(job),
             engine=used, iphone=info["name"], safetyDir=str(original),
             contactsFile=str(job / saved_contacts["file"]) if saved_contacts else None,
             stats={**res.stats(), "mediaBytes": media["bytes"], "seconds": round(time.time() - t0, 1)})
        return 0
    except BaseException:
        if job is not None and not archived:
            # Nothing was changed on the iPhone; don't leave a half-made multi-GB folder behind.
            shutil.rmtree(job, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


# =================================================================== iPhone -> Android
def _iphone_chats(a, password: str, domain: str, work: Path, pipe: Pipeline, out_root: Path):
    """Where the iPhone chats come from: a connected iPhone (backed up now), an iPhone archive, or an
    iPhone backup folder. Returns (ChatStorage.sqlite copy, fetch(rel) -> file, iPhone facts, editor to close)."""
    app = "WhatsApp Business" if domain == ios.DOMAINS["business"] else "WhatsApp"
    ios_db = work / "iphone" / "ChatStorage.sqlite"
    if a.ios_job:
        job = Path(a.ios_job).expanduser().resolve()
        m = json.loads((job / "manifest.json").read_text(encoding="utf-8")) if (job / "manifest.json").is_file() else {}
        if m.get("platform") != "ios":
            raise transfer.TransferError("That archive isn't from an iPhone. Choose an iPhone archive.")
        dev = m.get("device") or {}
        info = {"name": dev.get("name") or "iPhone", "udid": dev.get("udid")}
        kept = job / "iPhone" / "ChatStorage.sqlite"
        if kept.is_file():
            pipe.start("iphone", "Reading the iPhone archive…")
            ios_db.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(kept, ios_db)  # a copy: opening the database can write next to it
            media = job / "iPhone" / "Message"

            def fetch(rel: str):
                p = media / rel
                return p if p.is_file() else None
            pipe.finish("iphone", f"{info['name']} · saved {str(m.get('createdAt', ''))[:10]}")
            return ios_db, fetch, info, None
        rel = dev.get("iosBackupCopy")
        if not rel or not (job / rel / "Manifest.db").is_file():
            raise transfer.TransferError("This iPhone archive kept neither its WhatsApp database nor a full iPhone backup. "
                                         "Back up the iPhone again with “Keep database” on, or use the connected iPhone.")
        bk = job / rel
        pipe.start("iphone", "Opening the iPhone backup saved in the archive…")
    elif a.from_backup:
        bk = Path(a.from_backup).expanduser().resolve()
        meta = ios.describe(bk)
        if not meta:
            raise ios.IosError("That folder is not an iPhone backup (Manifest.plist / Manifest.db missing).")
        info = {"name": meta["deviceName"], "udid": meta["udid"]}
        pipe.start("iphone", "Opening the iPhone backup…")
    else:
        info = iphone.device(a.udid)
        has = info.get("whatsappBusiness" if app == "WhatsApp Business" else "whatsapp")
        if has is False:
            raise iphone.IphoneError(f"{app} isn't installed on the iPhone, so there are no chats to move.", "whatsapp")
        if info.get("encrypted") and not password:
            raise iphone.IphoneError("This iPhone encrypts its backups. Enter the backup password.", "password")
        free, used = shutil.disk_usage(out_root).free, info.get("usedBytes")
        if used and free < used:
            warn(f"This PC has {free / 1e9:,.0f} GB free and the iPhone has {used / 1e9:,.0f} GB in use. "
                 "The backup may not fit; free some space if it stops.")
        pipe.start("iphone", f"Backing up {info['name']}… keep it connected and unlocked")
        bk = iphone.backup(info["udid"], work / "iphone-backup", lambda p, m: pipe.update("iphone", p * 0.95, m))
    ed = backup_edit.BackupEditor(bk, password)
    try:
        if not ed.extract(domain, "ChatStorage.sqlite", ios_db):
            raise transfer.TransferError(f"{app} on the iPhone hasn't been set up, so there are no chats to move.")
        for ext in ("-wal", "-shm"):  # the newest iPhone messages may still be in the write-ahead log
            ed.extract(domain, f"ChatStorage.sqlite{ext}", Path(f"{ios_db}{ext}"))
    except BaseException:
        ed.close()
        raise
    cache = work / "iphone-media"

    def fetch(rel: str):
        return ed.extract(domain, f"Message/{rel}", cache / rel)
    pipe.finish("iphone", f"{info['name']} · WhatsApp database read")
    return ios_db, fetch, info, ed


def _iphone_book(a, password: str, work: Path, ed) -> list:
    """The iPhone's contacts: from the iPhone backup just opened, else the iPhone archive's saved contacts
    (or the full iPhone backup kept in it). Empty when there's no way to read them."""
    where = work / "iphone-contacts"
    if ed:
        return _read_iphone_contacts(lambda rel, dest: ed.extract(address_book.DOMAIN, rel, dest), where)
    if not a.ios_job:
        return []
    job = Path(a.ios_job).expanduser().resolve()
    m = json.loads((job / "manifest.json").read_text(encoding="utf-8")) if (job / "manifest.json").is_file() else {}
    saved = archive_contacts(job, m)
    if saved:
        return vcard.read_cards(saved["path"])
    rel = (m.get("device") or {}).get("iosBackupCopy")
    if not rel or not (job / rel / "Manifest.db").is_file():
        return []
    try:
        kept = backup_edit.BackupEditor(job / rel, password)
    except Exception as e:  # noqa: BLE001 - e.g. an encrypted backup and no password: the chats still move
        log(f"The iPhone's contacts couldn't be read from the backup in its archive ({e}); "
            "using the names its WhatsApp showed.", "warn")
        return []
    try:
        return _read_iphone_contacts(lambda r, dest: kept.extract(address_book.DOMAIN, r, dest), where)
    finally:
        kept.close()


def cmd_to_android(a) -> int:
    """Add an iPhone's WhatsApp chats to an Android archive's own WhatsApp backup and save the result as a
    new Android archive, locked with the same 64-digit key. Neither phone is changed: Restore puts the new
    archive on the Android phone afterwards, the same way as any other archive."""
    t0 = time.time()
    base = Path(a.job).expanduser().resolve()
    bm = json.loads((base / "manifest.json").read_text(encoding="utf-8")) if (base / "manifest.json").is_file() else {}
    if bm.get("platform") == "ios":
        raise transfer.TransferError("That archive came from an iPhone. Choose the Android archive to add the iPhone chats to.")
    db_dir = base / "WhatsApp" / "Databases"
    enc = _pick_backup_file(db_dir) if db_dir.is_dir() else None
    if not enc or not enc.name.endswith(".crypt15"):
        raise transfer.TransferError("This archive has no WhatsApp backup made with a 64-digit key "
                                     "(WhatsApp/Databases/msgstore.db.crypt15), so the result couldn't be restored. "
                                     "Back up the Android phone with WA-Vault first.")
    password, key = _transfer_secrets(a)
    if not key:
        raise crypt.CryptError("Enter the Android backup's 64-digit key; the new backup is locked with the same key.")
    crypt.normalize_key(key)
    bdev = bm.get("device") or {}
    variant = a.variant or bdev.get("variant") or "whatsapp"
    domain = ios.DOMAINS[variant]
    out_root = Path(a.out).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    for stale in out_root.glob(".wv-to-android-*"):  # left by a cancelled run (only one engine runs at a time)
        shutil.rmtree(stale, ignore_errors=True)
    iphone.forward_logs(lambda level, m: log(m, level))
    pipe = Pipeline(TO_ANDROID_STAGES, ["read_android", "iphone", "convert"] + (["media"] if a.media else [])
                    + ["encrypt", "export"])
    # Next to the archives (same drive): an iPhone backup can be large, and files move by hard link.
    work = Path(tempfile.mkdtemp(prefix=".wv-to-android-", dir=out_root))
    job, ed, archived = None, None, False
    try:
        # 1. The Android backup first: a wrong key fails in seconds, not after a long iPhone backup.
        pipe.start("read_android", "Checking the key…")
        plain = work / "msgstore.db"
        crypt.decrypt_crypt15(enc, plain, key, on_progress=lambda p, m: pipe.update("read_android", p, m), on_warn=warn)
        created = bm.get("createdAt")
        if created:
            try:
                age = (datetime.now() - datetime.fromisoformat(created)).total_seconds() / 86400
                if age > STALE_HOURS / 24:
                    warn(f"This Android archive is {age:.1f} days old. Messages the Android phone got after it was made "
                         "won't be in the new backup; back up the Android phone again first if it has newer chats.")
            except ValueError:
                pass
        pipe.finish("read_android", "Key accepted · " + enc.name)

        # 2. The iPhone chats, and the iPhone's contacts for the Android phone's Contacts app.
        ios_db, fetch, info, ed = _iphone_chats(a, password, domain, work, pipe, out_root)
        iphone_cards = _iphone_book(a, password, work, ed)

        # 3. Add them to the Android database.
        pipe.start("convert", "Adding the chats…")
        media_dir = base / "WhatsApp" / "Media"
        taken = {f"Media/{p.relative_to(media_dir).as_posix()}" for p in media_dir.rglob("*") if p.is_file()} \
            if media_dir.is_dir() else set()
        only = bool(getattr(a, "only_iphone", False))
        res = to_android.merge(ios_db, plain, fetch, include_media=a.media, taken=taken, only_iphone=only,
                               progress=lambda p, m: pipe.update("convert", p * 0.95, m))
        if only:
            log(f"Only the iPhone chats: the Android backup's own {res.chats_removed:,} chats "
                f"({res.messages_removed:,} messages) were left out. They stay in the original archive.")
        for what, n in res.skipped.items():
            log(f"Not moved: {n:,} {what}")
        if res.duplicates:
            one = res.duplicates == 1
            log(f"{res.duplicates:,} message{' was' if one else 's were'} already in the Android backup, so "
                f"{'it was' if one else 'they were'}n't added again.")
        if not res.messages:
            raise transfer.TransferError("Nothing to move: every iPhone message is already in this Android backup.")
        pipe.finish("convert", f"{res.messages:,} messages · {res.chats_new + res.chats_merged:,} chats" if only else
                    f"{res.messages:,} messages · {res.chats_new:,} new chats · {res.chats_merged:,} merged")

        # 4. The new archive: the Android archive's files (hard links, so no extra space) plus the new ones.
        #    Only the iPhone chats: the old media belonged to the left-out chats, so it isn't brought along.
        name = bdev.get("name") or bdev.get("model") or "Android"
        job = new_job(a.out, f"{name}-iphone-chats" if only else f"{name}-from-iphone")
        wa = job / "WhatsApp"
        for sub in (("Backups",) if only else ("Media", "Backups")):
            if (base / "WhatsApp" / sub).is_dir():
                backup_edit.link_copy(base / "WhatsApp" / sub, wa / sub)
        (wa / "Databases").mkdir(parents=True, exist_ok=True)
        for f in db_dir.iterdir():
            if f.is_file() and not f.name.startswith("msgstore"):
                shutil.copy2(f, wa / "Databases" / f.name)
        if a.media:
            pipe.start("media", "Adding media…")
            total_b = sum(mc.src.stat().st_size for mc in res.media) or 1
            done_b = 0
            for n, mc in enumerate(res.media, 1):
                dest = wa / mc.rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.unlink(missing_ok=True)  # never write through a hard link into the original archive
                shutil.copy2(mc.src, dest)
                done_b += dest.stat().st_size
                pipe.update("media", done_b / total_b * 100, f"{n:,} / {len(res.media):,} files")
            if res.media_missing:
                warn(f"{res.media_missing:,} photos/files weren't in the iPhone backup, so those messages arrive without them.")
            pipe.finish("media", f"{len(res.media):,} files · {done_b / 1048576:,.0f} MB")

        # 5. Lock it like the phone's own backup, then read it back with the key before saving.
        pipe.start("encrypt", "Locking the new backup…")
        new_enc = wa / "Databases" / "msgstore.db.crypt15"
        crypt.encrypt_crypt15(plain, new_enc, key, enc, on_progress=lambda p, m: pipe.update("encrypt", p * 0.7, m))
        check = work / "check.db"
        crypt.decrypt_crypt15(new_enc, check, key, on_progress=lambda p, m: pipe.update("encrypt", 70 + p * 0.3, "Reading it back…"))
        if crypt.sha256_file(check) != crypt.sha256_file(plain):
            raise transfer.TransferError("The new backup didn't read back correctly, so it wasn't saved.")
        kept = wa / "Databases" / "msgstore.db"
        shutil.copyfile(plain, kept)
        pipe.finish("encrypt", f"{new_enc.name} · {new_enc.stat().st_size / 1048576:,.1f} MB · same key")

        # 6. Viewer + manifest. Restore uses device.remoteRoot / variant to put it back the same way.
        pipe.start("export", "Building the viewer…")
        # The iPhone's contacts (and, for anyone not in them, the names its WhatsApp showed): a .vcf that Restore
        # adds to the Android phone's Contacts, and names in WA-Vault's own viewer.
        res.contacts = vcard.merge_cards(iphone_cards, res.contacts)
        saved_contacts = save_contacts(job, res.contacts, CONTACTS_FILES["iPhone"], "iPhone")
        contacts = wa / "Databases" / "wa.db"
        stats, used = exporter.export(a.engine, kept, job, wa, lambda p, m: pipe.update("export", p, m),
                                      contacts=contacts if contacts.is_file() else None,
                                      book=vcard.book_from_cards(res.contacts) if res.contacts else None)
        nbytes, nfiles = local_tree_size(wa / "Media") if (wa / "Media").is_dir() else (0, 0)
        manifest = {
            "tool": f"WA-Vault {VERSION}", "platform": "android", "createdAt": datetime.now().isoformat(timespec="seconds"),
            "device": {**bdev, "name": name, "variant": variant}, "source": str(enc),
            "sha256": {"backup": crypt.sha256_file(new_enc), "database": crypt.sha256_file(kept)},
            "media": {"files": nfiles, "bytes": nbytes}, "engine": used, "stats": stats,
            "transfer": {"direction": "toAndroid", "fromDevice": info.get("name"), "fromArchive": str(base),
                         "variant": variant, "restored": False, "onlyIphone": only, **res.stats()},
        }
        if saved_contacts:
            manifest["contacts"] = saved_contacts
        (job / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        archived = True
        pipe.finish("export", f"{stats['chats']:,} chats · {stats['messages']:,} messages")
        emit("done", transfer=True, direction="toAndroid", platform="android", index=str(job / "index.html"),
             jobDir=str(job), engine=used, iphone=info.get("name"), android=name, onlyIphone=only,
             contactsFile=str(job / saved_contacts["file"]) if saved_contacts else None,
             stats={**res.stats(), "mediaBytes": sum((wa / mc.rel).stat().st_size for mc in res.media) if a.media else 0,
                    "seconds": round(time.time() - t0, 1)})
        return 0
    except BaseException:
        if job is not None and not archived:
            shutil.rmtree(job, ignore_errors=True)
        raise
    finally:
        if ed is not None:
            ed.close()
        shutil.rmtree(work, ignore_errors=True)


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
    if a.which in ("all", "transfer"):
        rc |= selftest_transfer(tmp, out, a.engine)
    if a.which in ("all", "to-android"):
        rc |= selftest_to_android(tmp, out, a.engine)
    return rc


def selftest_to_android(tmp: Path, out: Path, engine: str) -> int:
    """iPhone backup -> added to an Android archive's crypt15 backup (WhatsApp 2.26 layout), offline."""
    from wavault import testdata

    key = os.urandom(32).hex()
    arch = tmp / "android-226"
    dbs = arch / "WhatsApp" / "Databases"
    dbs.mkdir(parents=True)
    plain = tmp / "android-226-plain.db"
    base = testdata.android_msgstore_226(plain, media_root=arch / "WhatsApp")
    (dbs / "msgstore.db.crypt15").write_bytes(testdata.crypt15_like_phone(plain.read_bytes(), key))
    (arch / "manifest.json").write_text(json.dumps({
        "platform": "android", "createdAt": datetime.now().isoformat(timespec="seconds"),
        "device": {"name": "Test Android", "variant": "whatsapp", "remoteRoot": "/sdcard/Android/media/com.whatsapp/WhatsApp"}}),
        encoding="utf-8")
    bk, facts = testdata.iphone_backup_rich(tmp / "iphone-rich", base["now"], password=testdata.PASSWORD)
    ns = argparse.Namespace(job=str(arch), out=str(out), udid=None, ios_job=None, from_backup=str(bk), variant=None,
                            engine=engine, secret_stdin=False, password=testdata.PASSWORD, key=key, media=True)
    rc = cmd_to_android(ns)
    job = max(out.glob("*-from-iphone"), key=lambda p: p.stat().st_mtime)
    got = json.loads((job / "manifest.json").read_text(encoding="utf-8"))["transfer"]
    assert got["messages"] == facts["messages"] and got["duplicates"] == facts["duplicates"], got
    assert got["mediaFiles"] == facts["media_files"], got
    crypt.decrypt_crypt15(job / "WhatsApp" / "Databases" / "msgstore.db.crypt15", tmp / "to-android-check.db", key)
    log(f"to-android check ok: {got['messages']} messages, {got['mediaFiles']} media files, new backup opens with the key")
    return rc


def selftest_transfer(tmp: Path, out: Path, engine: str) -> int:
    """Android archive -> encrypted iPhone backup, offline (no phone): merge, add media, read back."""
    import pymobiledevice3.services.mobilebackup2  # noqa: F401 - proves the iPhone control library is bundled
    from wavault import testdata

    log("pymobiledevice3 available")
    arch = tmp / "android-archive"
    (arch / "WhatsApp" / "Databases").mkdir(parents=True)
    facts = testdata.android_msgstore(arch / "WhatsApp" / "Databases" / "msgstore.db", media_root=arch / "WhatsApp")
    (arch / "manifest.json").write_text(json.dumps({"platform": "android", "device": {"name": "Test Android"}}),
                                        encoding="utf-8")
    bk = testdata.iphone_backup(tmp / "iphone-src", password=testdata.PASSWORD)
    ns = argparse.Namespace(job=str(arch), out=str(out), from_backup=str(bk), restore=False, media=True, variant=None,
                            udid=None, engine=engine, secret_stdin=False, password=testdata.PASSWORD, key="")
    rc = cmd_transfer(ns)
    job = max(out.glob("*-from-android"), key=lambda p: p.stat().st_mtime)
    got = json.loads((job / "manifest.json").read_text(encoding="utf-8"))["transfer"]
    assert got["messages"] == facts["importable"] and got["duplicates"] == facts["duplicates"], got
    assert got["mediaFiles"] == facts["media_files"], got
    log(f"transfer check ok: {got['messages']} messages, {got['mediaFiles']} media files, "
        f"{got['duplicates']} duplicate skipped")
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
    b.add_argument("--no-contacts", dest="save_contacts", action="store_false",
                   help="don't save the phone's own contacts (names and numbers) with the archive")
    b.add_argument("--contacts-vcf", help="contacts exported as .vcf; fills in names for phone numbers")
    b.add_argument("--country-code", default="", help="your country calling code (e.g. 233) for local numbers in the .vcf")
    b.add_argument("--keep-ios-backup", action="store_true",
                   help="also keep a full copy of the iPhone backup so the archive can be restored later")
    b.add_argument("--from-iphone", action="store_true",
                   help="iPhone: back up the connected iPhone first (instead of --ios-backup); password on stdin")
    b.add_argument("--udid", help="which iPhone, when more than one is connected")

    r = sub.add_parser("restore", help="put an archive's backup back on a phone (Android, or iPhone with --to-iphone)")
    r.add_argument("--job", required=True, help="archive folder (contains WhatsApp/Databases)")
    r.add_argument("--adb")
    r.add_argument("--serial")
    r.add_argument("--variant", choices=list(adbmod.VARIANTS))
    r.add_argument("--no-media", dest="media", action="store_false")
    r.add_argument("--no-contacts", dest="contacts", action="store_false",
                   help="Android: don't add the archive's saved contact names to the phone's Contacts")
    r.add_argument("--to-iphone", action="store_true",
                   help="iPhone archive: restore the connected iPhone from its saved backup")
    r.add_argument("--udid", help="which iPhone, when more than one is connected")
    r.add_argument("--secret-stdin", action="store_true", help="read the iPhone backup password from stdin")
    r.add_argument("--secret", help="(testing only; visible in the process list)")

    ac = sub.add_parser("add-contacts", help="add an archive's saved contact names to a connected Android phone's Contacts")
    ac.add_argument("--job", required=True, help="archive folder with saved contact names (manifest 'contacts')")
    ac.add_argument("--adb")
    ac.add_argument("--serial")

    sub.add_parser("iphone-detect", help="connected iPhones, through Apple Devices / iTunes' driver")

    tr = sub.add_parser("transfer", help="move an Android archive's chats onto a connected iPhone")
    tr.add_argument("--job", required=True, help="Android archive folder (contains WhatsApp/Databases)")
    tr.add_argument("--out", required=True, help="where the new iPhone archive is saved")
    tr.add_argument("--udid", help="which iPhone, when more than one is connected")
    tr.add_argument("--variant", choices=list(adbmod.VARIANTS))
    tr.add_argument("--engine", choices=["auto", "builtin", "chat-exporter"], default="builtin")
    tr.add_argument("--secret-stdin", action="store_true",
                    help="stdin line 1: iPhone backup password (may be empty); line 2: the Android backup's "
                         "64-digit key (only needed when the archive kept no decrypted database)")
    tr.add_argument("--password", help="(testing only; visible in the process list)")
    tr.add_argument("--key", help="(testing only; visible in the process list)")
    tr.add_argument("--no-media", dest="media", action="store_false")
    tr.add_argument("--no-restore", dest="restore", action="store_false", help="stop after saving the merged backup")
    tr.add_argument("--from-backup", help="offline: start from this iPhone backup folder instead of a connected "
                                          "iPhone (never restores)")

    ta = sub.add_parser("to-android", help="add an iPhone's WhatsApp chats to an Android archive's backup (new archive)")
    ta.add_argument("--job", required=True, help="Android archive whose WhatsApp backup the chats are added to")
    ta.add_argument("--out", required=True, help="where the new Android archive is saved")
    src = ta.add_mutually_exclusive_group()
    src.add_argument("--udid", help="connected iPhone to back up (default: the only one connected)")
    src.add_argument("--ios-job", help="iPhone archive to take the chats from instead of a connected iPhone")
    src.add_argument("--from-backup", help="iPhone backup folder (contains Manifest.db) to take the chats from")
    ta.add_argument("--variant", choices=list(adbmod.VARIANTS))
    ta.add_argument("--engine", choices=["auto", "builtin", "chat-exporter"], default="builtin")
    ta.add_argument("--secret-stdin", action="store_true",
                    help="stdin line 1: iPhone backup password (may be empty); line 2: the Android backup's 64-digit key")
    ta.add_argument("--password", help="(testing only; visible in the process list)")
    ta.add_argument("--key", help="(testing only; visible in the process list)")
    ta.add_argument("--no-media", dest="media", action="store_false")
    ta.add_argument("--only-iphone", action="store_true",
                    help="leave the Android backup's own chats out: the new backup holds only the iPhone chats")

    t = sub.add_parser("selftest")
    t.add_argument("which", nargs="?", choices=["all", "android", "ios", "transfer", "to-android"], default="all")
    t.add_argument("--out")
    t.add_argument("--engine", choices=["auto", "builtin", "chat-exporter"], default="builtin")

    a = p.parse_args()
    try:
        return {"detect": cmd_detect, "wireless-scan": cmd_wireless_scan, "wireless-connect": cmd_wireless_connect,
                "ios-scan": cmd_ios_scan, "iphone-detect": cmd_iphone_detect, "backup": cmd_backup,
                "restore": cmd_restore, "add-contacts": cmd_add_contacts, "transfer": cmd_transfer,
                "to-android": cmd_to_android,
                "selftest": cmd_selftest}[a.cmd](a)
    except iphone.IphoneError as e:
        emit("error", message=str(e), kind=type(e).__name__, reason=e.kind)
    except (AdbError, crypt.CryptError, ios.IosError, vcard.VcardError, transfer.TransferError,
            backup_edit.BackupEditError) as e:
        emit("error", message=str(e), kind=type(e).__name__)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        emit("error", message=f"{type(e).__name__}: {e}", kind="internal")
    return 1


if __name__ == "__main__":
    sys.exit(main())
