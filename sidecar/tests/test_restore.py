"""End-to-end restore tests without real devices.

    python -I sidecar/tests/test_restore.py      (from the wa-vault folder, with sidecar/.deps on sys.path)

1. selftest: Android + iPhone backups, iPhone with a restorable copy.
2. iPhone restore into a sandboxed MobileSync folder (the real one is never touched).
3. Android restore onto a simulated phone file system (FakePhone maps device paths to a temp dir).
"""
import argparse
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / ".deps")]
import sidecar  # noqa: E402
from wavault import protocol, testdata as td, vcard  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  — ' + detail) if detail and not cond else ''}")


def run(fn, ns):
    """Run an engine command, capturing its JSON events."""
    buf = io.StringIO()
    protocol._out = buf
    try:
        rc = fn(ns)
    finally:
        protocol._out = sys.stdout
    events = [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]
    return rc, events


def tree_hash(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------ 1. selftest
print("1) selftest (Android + iPhone with restorable copy + Android-to-iPhone + iPhone-to-Android)")
out = Path(tempfile.mkdtemp(prefix="wv-t-"))
rc, ev = run(sidecar.cmd_selftest, argparse.Namespace(which="all", out=str(out), engine="builtin"))
done = [e for e in ev if e["type"] == "done"]
check("all four pipelines finished", rc == 0 and len(done) == 4, str([e.get("message") for e in ev if e["type"] == "error"]))
ios_job = next(Path(e["jobDir"]) for e in done if e.get("platform") == "ios" and not e.get("transfer"))
check("iPhone archive contains restorable backup copy", (ios_job / "iPhoneBackup").is_dir()
      and any((ios_job / "iPhoneBackup").glob("*/Manifest.db")))

# ------------------------------------------------------------------ 2. iPhone restore (sandboxed)
print("2) iPhone restore into a sandboxed Apple backup folder")
sandbox = Path(tempfile.mkdtemp(prefix="wv-home-"))
old_env = {k: os.environ.get(k) for k in ("USERPROFILE", "APPDATA")}
os.environ["USERPROFILE"], os.environ["APPDATA"] = str(sandbox / "home"), str(sandbox / "appdata")
try:
    udid = next((ios_job / "iPhoneBackup").iterdir()).name
    mobilesync = sandbox / "home" / "Apple" / "MobileSync" / "Backup"
    (mobilesync / udid).mkdir(parents=True)
    (mobilesync / udid / "NEWER-BACKUP-MARKER").write_text("current backup that must not be lost")
    rc, ev = run(sidecar.cmd_restore, argparse.Namespace(job=str(ios_job), adb=None, serial=None, variant=None, media=True))
    d = next((e for e in ev if e["type"] == "done"), None)
    check("restore finished", rc == 0 and d is not None, str([e.get("message") for e in ev if e["type"] == "error"]))
    check("saved backup is back in MobileSync, byte-identical",
          tree_hash(mobilesync / udid) == tree_hash(ios_job / "iPhoneBackup" / udid))
    aside = [p for p in mobilesync.iterdir() if p.name.startswith(udid + "-before-wavault-")]
    check("current backup was set aside, not deleted",
          len(aside) == 1 and (aside[0] / "NEWER-BACKUP-MARKER").is_file())
finally:
    for k, v in old_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


# ------------------------------------------------------------------ 3. Android restore onto a simulated phone
print("3) Android restore onto a simulated phone (WhatsApp 2.26 layout)")


class FakePhone:
    """Implements the Adb methods restore uses, backed by a folder that stands in for /sdcard."""

    def __init__(self, fs: Path):
        self.fs = fs
        self.log = []

    def _p(self, remote: str) -> Path:
        return self.fs / remote.lstrip("/")

    def state(self): return "device"
    def wait_for_device(self, timeout, on_tick=None): return True
    def installed(self, pkg): return pkg == "com.whatsapp"
    def exists(self, path): return self._p(path).exists()
    def list_dir(self, path):
        p = self._p(path)
        return sorted(x.name for x in p.iterdir()) if p.is_dir() else []
    def mkdirs(self, path): self._p(path).mkdir(parents=True, exist_ok=True)
    def whatsapp_root(self, variant): return "/sdcard/Android/media/com.whatsapp/WhatsApp"
    def data_roots(self, root):
        acc = self._p(root) / "accounts"
        return ([f"{root}/accounts/{a.name}" for a in sorted(acc.iterdir()) if a.name.isdigit()] if acc.is_dir() else []) + [root]

    def shell(self, cmd):
        self.log.append(cmd)
        import shlex
        parts = shlex.split(cmd)
        if parts[0] == "mv":
            self._p(parts[1]).rename(self._p(parts[2]))
        elif parts[0] == "touch":
            os.utime(self._p(parts[1]), None)
        return ""

    def pull(self, remote, local, on_poll=None):
        src, dst = self._p(remote), Path(local)
        if src.is_dir():
            shutil.copytree(src, dst / src.name, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
        return 0, ""

    def push(self, local, remote, on_poll=None):
        src = Path(local)
        if src.is_dir():
            shutil.copytree(src, self._p(remote) / src.name, dirs_exist_ok=True)
        else:
            self._p(remote).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, self._p(remote))
        return 0, ""


phone = Path(tempfile.mkdtemp(prefix="wv-phone-"))
wa = phone / "sdcard/Android/media/com.whatsapp/WhatsApp"
(wa / "accounts/1001/Databases").mkdir(parents=True)
(wa / "Databases").mkdir(parents=True)
(wa / "accounts/1001/Databases/msgstore.db.crypt15").write_bytes(b"PHONE-CURRENT-BACKUP")
(wa / "Databases/msgstore-2026-09-25.1.db.crypt14").write_bytes(b"OLD-DATED-BACKUP")

# Build an Android archive the way a real backup would leave it.
job = Path(tempfile.mkdtemp(prefix="wv-job-"))
(job / "WhatsApp/Databases").mkdir(parents=True)
(job / "WhatsApp/Backups/Stickers").mkdir(parents=True)
(job / "WhatsApp/Media/WhatsApp Images").mkdir(parents=True)
(job / "WhatsApp/Databases/msgstore.db.crypt15").write_bytes(b"ARCHIVED-BACKUP" * 100)
(job / "WhatsApp/Backups/wa.db.crypt15").write_bytes(b"CONTACTS")
(job / "WhatsApp/Backups/Stickers/s.webp.crypt15").write_bytes(b"STICKER")
(job / "WhatsApp/Media/WhatsApp Images/IMG-1.jpg").write_bytes(b"JPEG" * 50)
VCF = sidecar.CONTACTS_FILES["iPhone"]
(job / VCF).write_bytes(b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ama\r\nTEL;TYPE=CELL:+233200000001\r\nEND:VCARD\r\n")
(job / "manifest.json").write_text(json.dumps({"platform": "android", "device": {
    "variant": "whatsapp", "remoteRoot": "/sdcard/Android/media/com.whatsapp/WhatsApp/accounts/1001"},
    "contacts": {"file": VCF, "count": 1, "from": "iPhone"}}))

fake = FakePhone(phone)
real_adb, real_find = sidecar.Adb, sidecar.adbmod.find_adb
sidecar.Adb = lambda path, serial=None: fake
sidecar.adbmod.find_adb = lambda explicit=None: "fake-adb"
try:
    rc, ev = run(sidecar.cmd_restore, argparse.Namespace(job=str(job), adb=None, serial=None, variant=None, media=True))
finally:
    sidecar.Adb, sidecar.adbmod.find_adb = real_adb, real_find
d = next((e for e in ev if e["type"] == "done"), None)
check("restore finished", rc == 0 and d is not None, str([e.get("message") for e in ev if e["type"] == "error"]))

acct = wa / "accounts/1001"
check("archived backup is now msgstore.db.crypt15 in accounts/1001",
      (acct / "Databases/msgstore.db.crypt15").read_bytes() == b"ARCHIVED-BACKUP" * 100)
check("…and in the classic Databases folder too",
      (wa / "Databases/msgstore.db.crypt15").read_bytes() == b"ARCHIVED-BACKUP" * 100)
check("phone's previous backups renamed, not deleted",
      (acct / "Databases/msgstore.db.crypt15.wavault-old").read_bytes() == b"PHONE-CURRENT-BACKUP"
      and (wa / "Databases/msgstore-2026-09-25.1.db.crypt14.wavault-old").is_file())
safety = Path(d["safetyDir"]) if d and d.get("safetyDir") else None
check("safety copy of the phone's backup saved on the PC",
      safety is not None and any(p.read_bytes() == b"PHONE-CURRENT-BACKUP" for p in safety.rglob("msgstore.db.crypt15")))
check("Backups folder (contacts, stickers) restored",
      (acct / "Backups/wa.db.crypt15").is_file() and (acct / "Backups/Stickers/s.webp.crypt15").is_file())
check("media restored into accounts/1001/Media",
      (acct / "Media/WhatsApp Images/IMG-1.jpg").read_bytes() == b"JPEG" * 50)
check("restored backup marked as newest on the phone", any(c.startswith("touch") for c in fake.log))
check("the iPhone's contact names copied to the phone's Download folder",
      (phone / "sdcard/Download" / VCF).read_bytes() == (job / VCF).read_bytes())
check("done event says where the contacts file is", d and d.get("contacts") == {
    "file": VCF, "count": 1, "from": "iPhone", "remote": f"/sdcard/Download/{VCF}"}, str(d and d.get("contacts")))

# --no-contacts leaves the Download folder alone
phone3 = Path(tempfile.mkdtemp(prefix="wv-phone3-"))
fake3 = FakePhone(phone3)
sidecar.Adb = lambda path, serial=None: fake3
sidecar.adbmod.find_adb = lambda explicit=None: "fake-adb"
try:
    rc3, ev3 = run(sidecar.cmd_restore, argparse.Namespace(job=str(job), adb=None, serial=None, variant=None, media=False,
                                                           contacts=False))
finally:
    sidecar.Adb, sidecar.adbmod.find_adb = real_adb, real_find
d3 = next((e for e in ev3 if e["type"] == "done"), None)
check("--no-contacts: restored without copying the contacts file",
      rc3 == 0 and d3 and d3.get("contacts") is None and not (phone3 / "sdcard/Download").exists())

# Refuses cleanly when WhatsApp isn't installed
fake2 = FakePhone(Path(tempfile.mkdtemp(prefix="wv-phone2-")))
fake2.installed = lambda pkg: False
sidecar.Adb = lambda path, serial=None: fake2
sidecar.adbmod.find_adb = lambda explicit=None: "fake-adb"
try:
    rc2 = None
    try:
        run(sidecar.cmd_restore, argparse.Namespace(job=str(job), adb=None, serial=None, variant=None, media=True))
    except sidecar.AdbError as e:
        rc2 = str(e)
finally:
    sidecar.Adb, sidecar.adbmod.find_adb = real_adb, real_find
check("refuses with a clear message if WhatsApp isn't installed", bool(rc2) and "isn't installed" in rc2, str(rc2))

# ------------------------------------------------------------------ 4. Android -> Android: the phone's own names
print("4) An Android backup keeps the phone's saved contact names for a restore onto another phone")
tmp4 = Path(tempfile.mkdtemp(prefix="wv-bk-"))
plain4 = tmp4 / "msgstore.db"
td.android_msgstore_226(plain4)
wadb = tmp4 / "wa.db"
con = sqlite3.connect(wadb)
con.execute("CREATE TABLE wa_contacts(jid TEXT, is_whatsapp_user INTEGER, display_name TEXT, given_name TEXT, wa_name TEXT)")
con.executemany("INSERT INTO wa_contacts VALUES (?,1,?,?,?)", [
    (td.AMA_PHONE, "Ama Mensah", "Ama", "Ama!"),            # saved name wins over her profile name
    (td.KOFI_LID, None, "Kofi", "Kofi B"),                   # stored by LID: the backup's jid_map gives the number
    ("233200000005@s.whatsapp.net", None, None, "Profile"),  # not in the phone's contacts: left out
    (td.GROUP, "Family", None, None)])                       # a group, not a person
con.commit()
con.close()
job4 = tmp4 / "job"
job4.mkdir()
a4 = argparse.Namespace(platform="android", engine="builtin", _book=None)
rc4, ev4 = run(lambda _: sidecar.finish(a4, job4, plain4, None, {"files": 0, "bytes": 0}, {"name": "Test"},
                                        sidecar.Pipeline(sidecar.ANDROID_STAGES, ["export"]), time.time(),
                                        source="test", hashes={}, delete_plain=False, contacts=wadb), None)
vcf4 = job4 / sidecar.CONTACTS_FILES["backup"]
cards4 = vcard.parse_vcards(vcf4.read_text(encoding="utf-8")) if vcf4.is_file() else []
check("Contacts.vcf: the phone's saved names with numbers",
      rc4 == 0 and cards4 == [("Ama Mensah", ["+233200000001"]), ("Kofi", ["+233200000002"])], str(cards4))
man4 = json.loads((job4 / "manifest.json").read_text(encoding="utf-8"))
check("manifest marks them as this backup's own contacts",
      man4.get("contacts") == {"file": vcf4.name, "count": 2, "from": "backup"}, str(man4.get("contacts")))

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
