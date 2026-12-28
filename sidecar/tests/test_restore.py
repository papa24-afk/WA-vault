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


class FakeContacts:
    """Android's Contacts provider as the `content` tool sees it: raw contacts and their data rows."""
    PHONE = "vnd.android.cursor.item/phone_v2"
    DENIED = ("Error while accessing provider:com.android.contacts\n"
              "java.lang.SecurityException: Permission Denial: writing com.android.providers.contacts.ContactsProvider2")

    def __init__(self, numbers=(), deny=False, fail_names=(), people=()):
        self.raw, self.data, self.next = {}, [], 40
        self.deny, self.fail_names = deny, set(fail_names)
        for num in numbers:  # contacts already on the phone (e.g. from a Google account)
            self._have(None, num, None)
        for name, num, normalized in people:  # (name, number as typed, the phone's international form or None)
            self._have(name, num, normalized)

    def _have(self, name, num, normalized):
        self.next += 1
        self.raw[self.next] = {"account_type": "com.google"}
        if name:
            self.data.append({"raw_contact_id": self.next, "mimetype": "vnd.android.cursor.item/name", "data1": name})
        self.data.append({"raw_contact_id": self.next, "mimetype": self.PHONE, "data1": num, "data4": normalized})

    def run(self, cmd: str) -> str:
        import re
        import shlex
        p = shlex.split(cmd)
        if p[0] != "content":
            return ""
        if self.deny:
            return self.DENIED
        op, uri = p[1], p[p.index("--uri") + 1]
        where = p[p.index("--where") + 1] if "--where" in p else ""
        binds = {}
        for i, x in enumerate(p):
            if x == "--bind":
                col, typ, val = p[i + 1].split(":", 2)
                binds[col] = int(val) if typ in ("i", "l") else val
        rows = lambda vals, col: "\n".join(f"Row: {n} {col}={v}" for n, v in enumerate(vals)) or "No result found."  # noqa: E731
        if op == "insert" and uri.endswith("/raw_contacts"):
            self.next += 1
            self.raw[self.next] = binds
            return ""
        if op == "insert" and uri.endswith("/data"):
            if binds.get("raw_contact_id") not in self.raw:
                return "Error while accessing provider:com.android.contacts\njava.lang.IllegalArgumentException: no raw contact"
            if binds.get("data1") in self.fail_names:
                return "Error while accessing provider:com.android.contacts\njava.lang.IllegalStateException: disk full"
            self.data.append(binds)
            return ""
        if op == "query" and uri.endswith("/data/phones"):
            cols = p[p.index("--projection") + 1].split(":")
            out = []
            for d in self.data:
                if d["mimetype"] != self.PHONE:
                    continue
                name = next((x["data1"] for x in self.data if x["raw_contact_id"] == d["raw_contact_id"]
                             and x["mimetype"].endswith("/name")), None)
                vals = {"data1": d["data1"], "data4": d.get("data4"), "display_name": name}
                out.append(", ".join(f"{c}={'NULL' if vals[c] is None else vals[c]}" for c in cols))
            return "\n".join(f"Row: {n} {r}" for n, r in enumerate(out)) or "No result found."
        if op == "query" and uri.endswith("/raw_contacts"):
            ids = sorted(self.raw, reverse=True)
            m = re.fullmatch(r"_id>(\d+)", where)
            return rows([i for i in ids if not m or i > int(m.group(1))], "_id")
        if op == "delete" and uri.endswith("/raw_contacts"):
            rid = int(re.fullmatch(r"_id=(\d+)", where).group(1))
            self.raw.pop(rid, None)
            self.data = [d for d in self.data if d["raw_contact_id"] != rid]
            return ""
        return "Error while accessing provider: unknown " + uri

    def people(self, added_only=True) -> dict:
        """{name: (number, account_type)} of the contacts WA-Vault added."""
        out = {}
        for rid, raw in self.raw.items():
            rows = [d for d in self.data if d["raw_contact_id"] == rid]
            name = next((d["data1"] for d in rows if d["mimetype"].endswith("/name")), None)
            num = next((d["data1"] for d in rows if d["mimetype"] == self.PHONE), None)
            if name or not added_only:
                out[name] = (num, raw.get("account_type"))
        return out


class FakePhone:
    """Implements the Adb methods restore uses, backed by a folder that stands in for /sdcard."""

    def __init__(self, fs: Path, contacts: "FakeContacts | None" = None, maker="samsung"):
        self.fs = fs
        self.log = []
        self.contacts = contacts or FakeContacts()
        self.maker = maker

    def getprop(self, name): return self.maker if name == "ro.product.manufacturer" else ""
    def shell_all(self, cmd):
        self.log.append(cmd)
        return self.contacts.run(cmd)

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
NAMES = [("Ama Mensah", "+233200000001"), ("Esi O'Neil", "+233200000003"), ("Kofi", "+233200000002")]
vcard.save_vcards(job / VCF, NAMES)
(job / "manifest.json").write_text(json.dumps({"platform": "android", "device": {
    "variant": "whatsapp", "remoteRoot": "/sdcard/Android/media/com.whatsapp/WhatsApp/accounts/1001"},
    "contacts": {"file": VCF, "count": 3, "from": "iPhone"}}))

# The new phone already has Kofi, saved the local way (020…): he's skipped, not added twice.
fake = FakePhone(phone, FakeContacts(numbers=["020 000 0002"]))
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
people = fake.contacts.people()
check("the iPhone's names went straight into the phone's Contacts (Kofi was already there)",
      people == {"Ama Mensah": ("+233200000001", "vnd.sec.contact.phone"), "Esi O'Neil": ("+233200000003", "vnd.sec.contact.phone")},
      str(people))
check("…kept in Samsung's Phone storage, not a Google account",
      all(r.get("account_name") == "vnd.sec.contact.phone" for rid, r in fake.contacts.raw.items() if rid > 41))
check("…as mobile numbers", all(x.get("data2") == 2 for x in fake.contacts.data if x["mimetype"].endswith("phone_v2") and x["raw_contact_id"] > 41))
check("no file to import was left in Download", not (phone / "sdcard/Download").exists())
check("done event: 2 added, 1 already there", d and d.get("contacts") == {
    "file": VCF, "count": 3, "from": "iPhone", "added": 2, "skipped": 1}, str(d and d.get("contacts")))
plan = next((e for e in ev if e["type"] == "plan"), {})
check("the restore shows an Adding contact names step",
      [s["id"] for s in plan.get("stages", [])] == ["safety", "push_db", "contacts", "push_media"], str(plan.get("stages")))

# Run it again for a phone whose chats are already restored: nothing is added twice.
sidecar.Adb = lambda path, serial=None: fake
sidecar.adbmod.find_adb = lambda explicit=None: "fake-adb"
try:
    rc5, ev5 = run(sidecar.cmd_add_contacts, argparse.Namespace(job=str(job), adb=None, serial=None))
finally:
    sidecar.Adb, sidecar.adbmod.find_adb = real_adb, real_find
c5 = next((e for e in ev5 if e["type"] == "contacts"), None)
check("add-contacts again: all 3 already there, nothing added",
      rc5 == 0 and c5 and c5["added"] == 0 and c5["skipped"] == 3 and len(fake.contacts.people()) == 2, str(c5))

# A phone that doesn't let the shell write contacts gets the file in Download instead.
phone6 = Path(tempfile.mkdtemp(prefix="wv-phone6-"))
fake6 = FakePhone(phone6, FakeContacts(deny=True))
sidecar.Adb = lambda path, serial=None: fake6
sidecar.adbmod.find_adb = lambda explicit=None: "fake-adb"
try:
    rc6, ev6 = run(sidecar.cmd_add_contacts, argparse.Namespace(job=str(job), adb=None, serial=None))
finally:
    sidecar.Adb, sidecar.adbmod.find_adb = real_adb, real_find
c6 = next((e for e in ev6 if e["type"] == "contacts"), None)
check("not allowed: the names file goes to the phone's Download folder to open there",
      rc6 == 0 and c6 and c6["added"] == 0 and c6.get("remote") == f"/sdcard/Download/{VCF}"
      and (phone6 / "sdcard/Download" / VCF).read_bytes() == (job / VCF).read_bytes(), str(c6))
check("…with a warning that says so", any(e["type"] == "log" and e.get("level") == "warn" and "didn't let" in e["message"] for e in ev6))

# One name fails half-way: no half-made contact, and only that name goes to Download.
phone7 = Path(tempfile.mkdtemp(prefix="wv-phone7-"))
fake7 = FakePhone(phone7, FakeContacts(fail_names={"Esi O'Neil"}), maker="Google")
sidecar.Adb = lambda path, serial=None: fake7
sidecar.adbmod.find_adb = lambda explicit=None: "fake-adb"
try:
    rc7, ev7 = run(sidecar.cmd_add_contacts, argparse.Namespace(job=str(job), adb=None, serial=None))
finally:
    sidecar.Adb, sidecar.adbmod.find_adb = real_adb, real_find
c7 = next((e for e in ev7 if e["type"] == "contacts"), None)
left7 = vcard.read_cards(phone7 / "sdcard/Download" / VCF) if (phone7 / "sdcard/Download" / VCF).is_file() else None
check("one failure: the others are added, Esi's file goes to Download",
      rc7 == 0 and c7 and c7["added"] == 2 and c7.get("failed") == 1 and left7 == [("Esi O'Neil", "+233200000003")], f"{c7} {left7}")
check("…and her half-made contact was removed", set(fake7.contacts.people(added_only=False)) == {"Ama Mensah", "Kofi"},
      str(fake7.contacts.people(added_only=False)))
check("not a Samsung: device contacts (no account)",
      len(fake7.contacts.raw) == 2 and all("account_type" not in r and "account_name" not in r for r in fake7.contacts.raw.values()),
      str(fake7.contacts.raw))

# --no-contacts leaves Contacts and the Download folder alone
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
check("--no-contacts: restored without adding names or copying the file",
      rc3 == 0 and d3 and d3.get("contacts") is None and not fake3.contacts.raw and not (phone3 / "sdcard/Download").exists())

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

# ------------------------------------------------------------------ 5. contacts are part of every backup
print("5) Backups keep the phone's own contacts")
from wavault import address_book, backup_edit, ios, phone_contacts  # noqa: E402

book_phone = FakePhone(Path(tempfile.mkdtemp(prefix="wv-phone8-")), FakeContacts(people=[
    ("Ama Mensah", "024 123 4567", "+233241234567"),   # the phone worked out the international form
    ("Kofi, Jr", "020 000 0002", None),                 # it couldn't: the number stays as typed
    ("Esi", "+44 7700 900123", "+447700900123"),
    (None, "0201111111", None)]))                        # a number with no name
read8 = phone_contacts.read_cards(book_phone)
check("Android: every name and number in the phone's Contacts is read",
      read8 == [("Ama Mensah", "+233241234567"), ("Esi", "+447700900123"), ("Kofi, Jr", "0200000002")], str(read8))
check("…a phone that won't share them: the backup goes on without them",
      sidecar._read_phone_contacts(FakePhone(Path(tempfile.mkdtemp()), FakeContacts(deny=True))) == [])

job9 = tmp4 / "job9"
job9.mkdir()
rc9, _ = run(lambda _: sidecar.finish(a4, job9, plain4, None, {"files": 0, "bytes": 0}, {"name": "Test"},
                                      sidecar.Pipeline(sidecar.ANDROID_STAGES, ["export"]), time.time(), source="test",
                                      hashes={}, delete_plain=False, contacts=wadb,
                                      phone_cards=[("Ama (phone)", "+233200000001"), ("Yaw", "0277777777")]), None)
saved9 = vcard.read_cards(job9 / "Contacts.vcf") if (job9 / "Contacts.vcf").is_file() else None
check("the backup's contacts: the phone's Contacts first, then names only WhatsApp had",
      rc9 == 0 and saved9 == [("Ama (phone)", "+233200000001"), ("Kofi", "+233200000002"), ("Yaw", "0277777777")], str(saved9))
check("…counted by person", json.loads((job9 / "manifest.json").read_text(encoding="utf-8"))["contacts"]["count"] == 3)

# An encrypted iPhone backup: its address book is read with the backup password, then deleted.
tmp10 = Path(tempfile.mkdtemp(prefix="wv-ab-"))
ab_bytes = td.iphone_address_book(tmp10 / "src.sqlitedb")
bk10 = td.make_backup(tmp10 / "bk", "00008101-0000SELFTEST0010E", [
    ("HomeDomain", "", None), ("HomeDomain", "Library", None), ("HomeDomain", "Library/AddressBook", None),
    ("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb", ab_bytes)], td.PASSWORD)
want10 = [("Ama Mensah", "+233200000001"), ("City Pharmacy", "0302223333"), ("Yaw Boateng", "+233245550001"),
          ("Yaw Boateng", "0245550000")]
ib = ios.IosBackup(str(bk10), td.PASSWORD)
got10 = sidecar._read_iphone_contacts(lambda rel, dest: ib.extract_other(address_book.DOMAIN, rel, dest), tmp10 / "w1")
check("iPhone (encrypted backup): names and numbers from its address book", got10 == want10, str(got10))
check("…the copied address book is deleted afterwards", not (tmp10 / "w1").exists())
ed10 = backup_edit.BackupEditor(bk10, td.PASSWORD)
try:
    got10b = sidecar._read_iphone_contacts(lambda rel, dest: ed10.extract(address_book.DOMAIN, rel, dest), tmp10 / "w2")
finally:
    ed10.close()
check("…the same through the backup editor the moves use", got10b == want10, str(got10b))
check("…an iPhone backup without one gives none",
      sidecar._read_iphone_contacts(lambda rel, dest: ios.IosBackup(str(td.iphone_backup(tmp10 / "bk2")), td.PASSWORD)
                                    .extract_other(address_book.DOMAIN, rel, dest), tmp10 / "w3") == [])

# One person with two numbers becomes one contact with both.
fake11 = FakePhone(Path(tempfile.mkdtemp(prefix="wv-phone11-")))
res11 = phone_contacts.add_contacts(fake11, [("Yaw Boateng", "+233245550001"), ("Yaw Boateng", "0245550000")])
rows11 = [d for d in fake11.contacts.data if d["mimetype"].endswith("phone_v2")]
check("one person, two numbers: one contact holding both",
      res11["added"] == 1 and len(fake11.contacts.raw) == 1 and sorted(d["data1"] for d in rows11) == ["+233245550001", "0245550000"],
      f"{res11} {rows11}")

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
