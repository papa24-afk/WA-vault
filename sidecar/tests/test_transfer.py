"""Android -> iPhone transfer tests, without a real iPhone.

    python sidecar/tests/test_transfer.py      (from the wa-vault folder, with the sidecar's venv)

The iPhone backups are synthetic but complete (real keybag, NSKeyedArchiver file records, encrypted
payloads), so two libraries that WA-Vault didn't write (pyiosbackup and iphone_backup_decrypt) are
used to check that the edited backups are valid. The connected-iPhone path runs against a fake
device whose "backup" is one of those synthetic backups.
"""
import argparse
import hashlib
import io
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / ".deps")]
import sidecar  # noqa: E402
from wavault import backup_edit, crypt, iphone, protocol, testdata as td, transfer, vcard  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  — ' + str(detail)) if detail and not cond else ''}")


def run(fn, ns):
    """Run an engine command, capturing its JSON events and any error it raises."""
    buf = io.StringIO()
    protocol._out = buf
    err = None
    try:
        rc = fn(ns)
    except Exception as e:  # noqa: BLE001
        rc, err = 1, e
    finally:
        protocol._out = sys.stdout
    return rc, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()], err


def tree_hash(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def android_archive(root: Path, keep_plain=True, key=None) -> tuple[Path, dict]:
    arch = root / "android-archive"
    dbs = arch / "WhatsApp" / "Databases"
    dbs.mkdir(parents=True)
    facts = td.android_msgstore(dbs / "msgstore.db", media_root=arch / "WhatsApp")
    if not keep_plain:
        (dbs / "msgstore.db.crypt15").write_bytes(crypt.encrypt_crypt15_for_test((dbs / "msgstore.db").read_bytes(), key))
        (dbs / "msgstore.db").unlink()
    (arch / "manifest.json").write_text(json.dumps({"platform": "android", "device": {"name": "Test Android"}}))
    return arch, facts


def ns(arch, out, **kw):
    base = dict(job=str(arch), out=str(out), from_backup=None, restore=True, media=True, variant=None, udid=None,
                engine="builtin", secret_stdin=False, password=td.PASSWORD, key="")
    base.update(kw)
    return argparse.Namespace(**base)


def chatstorage(bk: Path, password: str, dest: Path) -> sqlite3.Connection:
    ed = backup_edit.BackupEditor(bk, password)
    ed.extract(td.WA_DOMAIN, "ChatStorage.sqlite", dest)
    ed.close()
    return sqlite3.connect(dest)


# ================================================================== 1. offline, encrypted backup
print("1) Offline transfer into an encrypted iPhone backup")
tmp = Path(tempfile.mkdtemp(prefix="wv-tr-"))
arch, facts = android_archive(tmp)
# The Android phone's own contacts, saved when it was backed up: they come along to the iPhone first.
vcard.save_vcards(arch / "Contacts.vcf", [("Ama (Android)", "+233200000001"), ("Mum", "0244444444")])
_m = json.loads((arch / "manifest.json").read_text())
(arch / "manifest.json").write_text(json.dumps({**_m, "contacts": {"file": "Contacts.vcf", "count": 2, "from": "backup"}}))
src_bk = td.iphone_backup(tmp / "src", password=td.PASSWORD)
before = tree_hash(src_bk)
out = tmp / "out"
rc, ev, err = run(sidecar.cmd_transfer, ns(arch, out, from_backup=str(src_bk)))
done = next((e for e in ev if e["type"] == "done"), {})
check("finished", rc == 0 and done.get("transfer"), err)
st = done.get("stats", {})
check("message counts", st.get("messages") == facts["importable"] and st.get("duplicates") == facts["duplicates"], st)
check("chat counts", st.get("chatsNew") == facts["new_chats"] and st.get("chatsMerged") == facts["merged_chats"], st)
check("media counts", st.get("mediaFiles") == facts["media_files"] and st.get("mediaMissing") == facts["media_missing"], st)
check("nothing restored offline", done.get("restored") is False and not any(
    e["type"] == "stage" and e["stage"] == "restore" for e in ev))
job = Path(done["jobDir"])
udid = src_bk.name
merged, original = job / "iPhoneBackup" / udid, job / "iPhoneBackup-original" / udid
check("source backup untouched", tree_hash(src_bk) == before)
check("original copy identical to the iPhone's backup", tree_hash(original) == before)
check("merged copy differs", tree_hash(merged) != before)

from pyiosbackup import Backup  # noqa: E402
from iphone_backup_decrypt import EncryptedBackup  # noqa: E402

pb = Backup.from_path(merged, td.PASSWORD)
cs_bytes = pb.get_entry_by_domain_and_path(td.WA_DOMAIN, "ChatStorage.sqlite").read_bytes()
check("pyiosbackup reads the merged database", cs_bytes.startswith(b"SQLite format 3"))
eb = EncryptedBackup(backup_directory=str(merged), passphrase=td.PASSWORD)
eb.test_decryption()
x = tmp / "ibd.sqlite"
eb.extract_file(relative_path="ChatStorage.sqlite", domain_like=td.WA_DOMAIN, output_filename=str(x))
check("iphone_backup_decrypt reads the same database", x.read_bytes() == cs_bytes)
check("unrelated app data still there", pb.get_entry_by_domain_and_path(
    "HomeDomain", "Library/Preferences/com.example.untouched.plist").read_bytes() == b"untouched settings")
check("write-ahead log emptied", pb.get_entry_by_domain_and_path(td.WA_DOMAIN, "ChatStorage.sqlite-wal").read_bytes() == b"")

db = sqlite3.connect(x)
q = lambda sql, *a: db.execute(sql, a).fetchall()  # noqa: E731
check("database integrity", q("PRAGMA integrity_check") == [("ok",)])
check("iPhone's newest message (only in its -wal) kept", q("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZTEXT='Newest, iPhone only'") == [(1,)])
check("duplicate not added twice", q("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZSTANZAID=?", td.DUP_KEY) == [(1,)])
check("every Android key imported once", all(q("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZSTANZAID=?", k) == [(1,)]
                                             for k in ("3EB0A1", "3EB0A2", "3EB0G1", "3EB0K1", "3EB0K3")))
check("skipped types not imported", q("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZSTANZAID IN ('3EB0A5','3EB0G6','3EB0S1','3EB0N1')") == [(0,)])
sorts_ok = all([r[0] for r in q("SELECT ZSORT FROM ZWAMESSAGE WHERE ZCHATSESSION=? ORDER BY ZMESSAGEDATE, Z_PK", s)]
               == list(range(1, n + 1)) for s, n in q("SELECT ZCHATSESSION, COUNT(*) FROM ZWAMESSAGE GROUP BY ZCHATSESSION"))
check("chat order renumbered 1..n by date", sorts_ok)
check("chat counters and last message", all(
    c == n and last == top for c, n, last, top in q(
        "SELECT s.ZMESSAGECOUNTER, COUNT(m.Z_PK), s.ZLASTMESSAGE, (SELECT Z_PK FROM ZWAMESSAGE WHERE ZCHATSESSION=s.Z_PK "
        "ORDER BY ZMESSAGEDATE DESC, Z_PK DESC LIMIT 1) FROM ZWACHATSESSION s JOIN ZWAMESSAGE m ON m.ZCHATSESSION=s.Z_PK GROUP BY s.Z_PK")))
check("Z_PRIMARYKEY covers every row", all(
    (zmax or 0) >= (q(f"SELECT MAX(Z_PK) FROM {t}")[0][0] or 0) for t, zmax in [
        ("ZWACHATSESSION", q("SELECT Z_MAX FROM Z_PRIMARYKEY WHERE Z_NAME='WAChatSession'")[0][0]),
        ("ZWAMESSAGE", q("SELECT Z_MAX FROM Z_PRIMARYKEY WHERE Z_NAME='WAMessage'")[0][0]),
        ("ZWAMEDIAITEM", q("SELECT Z_MAX FROM Z_PRIMARYKEY WHERE Z_NAME='WAMediaItem'")[0][0]),
        ("ZWAGROUPMEMBER", q("SELECT Z_MAX FROM Z_PRIMARYKEY WHERE Z_NAME='WAGroupMember'")[0][0])]))
check("Ama's Android chat merged into the iPhone's LID chat", q(
    "SELECT COUNT(*) FROM ZWACHATSESSION WHERE ZCONTACTJID IN (?, ?)", td.AMA_LID, td.AMA_PHONE) == [(1,)])
check("imported messages are 'finished' (never re-sent)", q(
    "SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZSTANZAID LIKE '3EB0%' AND ZMESSAGESTATUS != 8") == [(0,)])
check("sent/received addressing", q(
    "SELECT ZFROMJID, ZTOJID FROM ZWAMESSAGE WHERE ZSTANZAID IN ('3EB0A1','3EB0A2') ORDER BY ZSTANZAID")
      == [(td.AMA_LID, None), (None, td.AMA_LID)])
grp = q("SELECT Z_PK, ZSESSIONTYPE, ZGROUPINFO, ZPARTNERNAME FROM ZWACHATSESSION WHERE ZCONTACTJID=?", td.GROUP)
check("group created with info row", grp and grp[0][1] == 1 and grp[0][2] and grp[0][3] == "Family 🏠", grp)
check("group senders linked", q("SELECT COUNT(*) FROM ZWAMESSAGE m JOIN ZWAGROUPMEMBER g ON g.Z_PK=m.ZGROUPMEMBER "
                                "WHERE m.ZCHATSESSION=? AND m.ZISFROMME=0", grp[0][0]) == [(3,)])
check("archived chat stays archived", q("SELECT ZARCHIVED FROM ZWACHATSESSION WHERE ZCONTACTJID=?", td.KOFI_PHONE) == [(1,)])
loc = q("SELECT i.ZLATITUDE, i.ZLONGITUDE FROM ZWAMESSAGE m JOIN ZWAMEDIAITEM i ON i.Z_PK=m.ZMEDIAITEM WHERE m.ZSTANZAID='3EB0G4'")
check("location kept", loc == [(5.6037, -0.187)], loc)
card = q("SELECT i.ZVCARDSTRING FROM ZWAMESSAGE m JOIN ZWAMEDIAITEM i ON i.Z_PK=m.ZMEDIAITEM WHERE m.ZSTANZAID='3EB0K2'")
check("contact card kept", card and "Yaw Boateng" in card[0][0])
paths = q("SELECT m.ZSTANZAID, i.ZMEDIALOCALPATH, i.ZTITLE FROM ZWAMESSAGE m JOIN ZWAMEDIAITEM i ON i.Z_PK=m.ZMEDIAITEM "
          "WHERE i.ZMEDIALOCALPATH IS NOT NULL AND m.ZSTANZAID LIKE '3EB0%'")
src_of = {"3EB0A3": "Media/WhatsApp Images/IMG-20261201-WA0001.jpg", "3EB0G3": "Media/WhatsApp Voice Notes/202649/PTT-20261201-WA0002.opus",
          "3EB0G5": "Media/WhatsApp Stickers/STK-20261201-WA0003.webp", "3EB0K1": "Media/WhatsApp Documents/Report 2026.pdf"}
check("media in the backup match the Android files", len(paths) == 4 and all(
    pb.get_entry_by_domain_and_path(td.WA_DOMAIN, "Message/" + p).read_bytes() == (arch / "WhatsApp" / src_of[k]).read_bytes()
    for k, p, _ in paths), paths)
check("caption and document name", dict((k, t) for k, _, t in paths).get("3EB0A3") == "Sunset"
      and dict((k, t) for k, _, t in paths).get("3EB0K1") == "Report 2026.pdf")
check("missing photo still imported (without file)", q(
    "SELECT i.ZMEDIALOCALPATH FROM ZWAMESSAGE m JOIN ZWAMEDIAITEM i ON i.Z_PK=m.ZMEDIAITEM WHERE m.ZSTANZAID='3EB0K3'") == [(None,)])
db.close()

man = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
check("saved as a restorable iPhone archive", man["platform"] == "ios" and (job / man["device"]["iosBackupCopy"] / "Manifest.db").is_file()
      and (job / "index.html").is_file())
html = (job / "index.html").read_text(encoding="utf-8")
check("archive shows merged chats", "Family 🏠" in html and "Ama" in html)

# The Android side's names, for the iPhone's Contacts (WhatsApp on the iPhone shows names from there).
vcf = job / sidecar.CONTACTS_FILES["Android"]
cards = vcard.parse_vcards(vcf.read_text(encoding="utf-8")) if vcf.is_file() else []
check("contacts file: the Android phone's saved contacts first, then names from its chats (Kofi, LID mapped)",
      cards == [("Ama (Android)", ["+233200000001"]), ("Kofi", ["+233200000002"]), ("Mum", ["0244444444"])], cards)
check("manifest and done event name the contacts file",
      man.get("contacts") == {"file": vcf.name, "count": 3, "from": "Android"} and st.get("contacts") == 3
      and done.get("contactsFile") == str(vcf), (man.get("contacts"), done.get("contactsFile")))

# WA-Vault's own iPhone import can open the merged backup too.
rc, ev2, err = run(sidecar.cmd_backup, argparse.Namespace(
    platform="ios", out=str(tmp / "reimport"), variant="whatsapp", engine="builtin", secret_stdin=False, secret=td.PASSWORD,
    media=True, keep_db=True, adb=None, serial=None, skip_statuses=True, local_backup=None, local_media=None,
    ios_backup=str(merged), contacts_vcf=None, country_code="", keep_ios_backup=False))
re_done = next((e for e in ev2 if e["type"] == "done"), {})
check("WA-Vault re-imports the merged backup", rc == 0 and re_done.get("stats", {}).get("messages") == 14, err or re_done.get("stats"))

# ================================================================== 2. idempotent, wrong password, plain backup
print("2) Running it again, wrong password, unencrypted backup")
rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "again", from_backup=str(merged)))
check("second run finds nothing new", isinstance(err, transfer.TransferError) and "Nothing to move" in str(err), err)
check("and leaves no half-made folder", not any((tmp / "again").glob("*-from-android")))
rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "wrong", from_backup=str(src_bk), password="nope"))
check("wrong backup password refused", isinstance(err, backup_edit.BackupEditError) and "Incorrect" in str(err), err)
check("no folder left after wrong password", not any((tmp / "wrong").glob("*-from-android")))
plain_bk = td.iphone_backup(tmp / "plain-src", password=None, udid="00008101-0000PLAINBACKUP01")
rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "plain-out", from_backup=str(plain_bk), password=""))
d2 = next((e for e in ev if e["type"] == "done"), {})
check("unencrypted backup works", rc == 0 and d2.get("stats", {}).get("messages") == facts["importable"], err)
if d2:
    c2 = chatstorage(Path(d2["jobDir"]) / "iPhoneBackup" / plain_bk.name, "", tmp / "plain.sqlite")
    check("unencrypted: integrity and newest iPhone message", c2.execute("PRAGMA integrity_check").fetchone() == ("ok",)
          and c2.execute("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZTEXT='Newest, iPhone only'").fetchone() == (1,))
    c2.close()

# ================================================================== 3. archive that kept only the encrypted backup
print("3) Archive with only msgstore.db.crypt15")
key = "ab" * 32
tmp3 = Path(tempfile.mkdtemp(prefix="wv-tr3-"))
arch3, _ = android_archive(tmp3, keep_plain=False, key=key)
rc, ev, err = run(sidecar.cmd_transfer, ns(arch3, tmp3 / "out", from_backup=str(src_bk)))
check("asks for the 64-digit key first", isinstance(err, crypt.CryptError) and not (tmp3 / "out").exists(), err)
rc, ev, err = run(sidecar.cmd_transfer, ns(arch3, tmp3 / "out", from_backup=str(src_bk), key=key))
check("works with the key", rc == 0 and any(e["type"] == "done" for e in ev), err)

# ================================================================== 4. connected iPhone (fake device)
print("4) Connected iPhone (simulated)")
calls = {}
INFO = {"udid": udid, "name": "Test iPhone", "product": "iPhone13,2", "ios": "18.1", "encrypted": True, "findMy": False,
        "whatsapp": True, "whatsappBusiness": False, "usedBytes": 1}


def fake_backup(u, dest_root, progress):
    calls["backup"] = (u, dest_root)
    progress(50, "50%")
    shutil.copytree(src_bk, dest_root / u)
    return dest_root / u


def fake_restore(u, backup_root, source, password, progress):
    calls["restore"] = (u, Path(backup_root), source, password, tree_hash(Path(backup_root) / source))
    if calls.get("fail_restore"):
        raise iphone.IphoneError("The iPhone disconnected. Keep it plugged in and unlocked, then try again.", "dropped")


real = (iphone.device, iphone.backup, iphone.restore)
iphone.device, iphone.backup, iphone.restore = (lambda u=None: dict(INFO)), fake_backup, fake_restore
try:
    rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "dev"))
    d4 = next((e for e in ev if e["type"] == "done"), {})
    check("restored after merging", rc == 0 and d4.get("restored") is True, err)
    order = [e["stage"] for e in ev if e["type"] == "stage" and e["status"] == "active"]
    check("stage order", order == ["read_android", "backup", "convert", "media", "export", "restore"], order)
    j4 = Path(d4["jobDir"])
    r = calls.get("restore", ())
    check("restores the merged backup with the password", r[:4] == (udid, j4 / "iPhoneBackup", udid, td.PASSWORD), r[:4])
    check("restored exactly what was saved in the archive", r and r[4] == tree_hash(j4 / "iPhoneBackup" / udid))
    check("archive notes the restore", json.loads((j4 / "manifest.json").read_text(encoding="utf-8"))["transfer"]["restored"])

    calls.clear()
    INFO["findMy"] = True
    rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "fm"))
    check("Find My on: stops before backing up", isinstance(err, iphone.IphoneError) and err.kind == "findmy"
          and "backup" not in calls, err)
    INFO["findMy"], INFO["whatsapp"] = False, False
    rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "nowa"))
    check("WhatsApp missing: stops before backing up", isinstance(err, iphone.IphoneError) and err.kind == "whatsapp"
          and "backup" not in calls, err)
    INFO["whatsapp"] = True
    rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "nopw", password=""))
    check("encrypted iPhone without password: stops before backing up", isinstance(err, iphone.IphoneError)
          and err.kind == "password" and "backup" not in calls, err)

    calls["fail_restore"] = True
    rc, ev, err = run(sidecar.cmd_transfer, ns(arch, tmp / "rfail"))
    jobs = list((tmp / "rfail").glob("*-from-android"))
    check("failed restore explains the fallback", isinstance(err, iphone.IphoneError) and "Archives" in str(err), err)
    check("and keeps the archive", len(jobs) == 1 and (jobs[0] / "manifest.json").is_file()
          and not json.loads((jobs[0] / "manifest.json").read_text(encoding="utf-8"))["transfer"]["restored"])
finally:
    iphone.device, iphone.backup, iphone.restore = real

# ================================================================== 5. iPhone module guards (no device needed)
print("5) iPhone module guards")
try:
    iphone.restore(None, merged.parent, udid, "", lambda p, m: None)
    check("restore refuses an encrypted backup without password", False)
except iphone.IphoneError as e:
    check("restore refuses an encrypted backup without password", e.kind == "password")
for cls_name, kind in [("PairingDialogResponsePendingError", "trust"), ("PasswordRequiredError", "locked"),
                       ("NoDeviceConnectedError", "missing"), ("ConnectionFailedToUsbmuxdError", "service"),
                       ("NotEnoughDiskSpaceError", "space")]:
    check(f"friendly error for {cls_name}", iphone._friendly(type(cls_name, (Exception,), {})("x")).kind == kind)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
