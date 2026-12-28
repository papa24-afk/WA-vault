"""iPhone -> Android tests, without real phones.

    python sidecar/tests/test_to_android.py      (from the wa-vault folder, with the sidecar's venv)

The Android side is a database with the real WhatsApp 2.26 layout (made-up rows) inside a crypt15 file
whose header has the same layout as a real phone backup. The iPhone side is a complete synthetic backup
(encrypted, with an uncheckpointed write-ahead log). The connected-iPhone path runs against a fake device.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / ".deps")]
import sidecar  # noqa: E402
from wavault import crypt, exporter, iphone, protocol, testdata as td, vcard  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  — ' + str(detail)) if detail and not cond else ''}")


def run(fn, ns):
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


KEY = os.urandom(32).hex()


def android_archive(root: Path, name="android-226") -> tuple[Path, dict]:
    arch = root / name
    dbs = arch / "WhatsApp" / "Databases"
    dbs.mkdir(parents=True)
    plain = root / f"{name}-plain.db"
    facts = td.android_msgstore_226(plain, media_root=arch / "WhatsApp")
    (dbs / "msgstore.db.crypt15").write_bytes(td.crypt15_like_phone(plain.read_bytes(), KEY))
    (dbs / "wa.db.crypt15").write_bytes(b"contacts backup stand-in")
    (arch / "WhatsApp" / "Backups").mkdir()
    (arch / "WhatsApp" / "Backups" / "chatsettingsbackup.db.crypt15").write_bytes(b"settings stand-in")
    (arch / "manifest.json").write_text(json.dumps({
        "platform": "android", "createdAt": datetime.now().isoformat(timespec="seconds"),
        "device": {"name": "Test Android", "variant": "whatsapp", "remoteRoot": "/sdcard/Android/media/com.whatsapp/WhatsApp/accounts/1001"}}))
    return arch, facts


def ns(arch, out, **kw):
    base = dict(job=str(arch), out=str(out), udid=None, ios_job=None, from_backup=None, variant=None, engine="builtin",
                secret_stdin=False, password=td.PASSWORD, key=KEY, media=True, only_iphone=False)
    base.update(kw)
    return argparse.Namespace(**base)


def header(blob: bytes) -> bytes:
    off = 2 if blob[1] == 1 else 1
    return blob[: off + blob[0]]


# ================================================================== 1. offline, encrypted iPhone backup
print("1) iPhone backup -> Android archive")
tmp = Path(tempfile.mkdtemp(prefix="wv-ta-"))
arch, afacts = android_archive(tmp)
bk, ifacts = td.iphone_backup_rich(tmp / "iphone", afacts["now"])
before = tree_hash(arch)
rc, ev, err = run(sidecar.cmd_to_android, ns(arch, tmp / "out", from_backup=str(bk)))
done = next((e for e in ev if e["type"] == "done"), None)
check("finished", rc == 0 and done is not None, err or [e.get("message") for e in ev if e["type"] == "error"])
st = done["stats"] if done else {}
check("counts match the iPhone data", st.get("messages") == ifacts["messages"] and st.get("duplicates") == ifacts["duplicates"]
      and st.get("chatsNew") == ifacts["new_chats"] and st.get("chatsMerged") == ifacts["merged_chats"], st)
check("media counts", st.get("mediaFiles") == ifacts["media_files"] and st.get("mediaMissing") == ifacts["media_missing"], st)
check("skipped kinds reported", st.get("skipped") == ifacts["skipped"], st.get("skipped"))
check("stage order", [e["stage"] for e in ev if e["type"] == "stage" and e["status"] == "active"]
      == ["read_android", "iphone", "convert", "media", "encrypt", "export"])
check("Android archive untouched (hard links never written through)", tree_hash(arch) == before)
check("no work folder left behind", not list((tmp / "out").glob(".wv-to-android-*")))

job = Path(done["jobDir"])
wa = job / "WhatsApp"
man = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
check("manifest: Android archive, from the iPhone, restore layout kept",
      man["platform"] == "android" and man["transfer"]["direction"] == "toAndroid"
      and man["transfer"]["fromDevice"] == "Esi's iPhone" and man["device"]["remoteRoot"].endswith("accounts/1001"))
check("old media, settings and contacts backup carried over",
      (wa / "Media" / "WhatsApp Images" / "IMG-20261201-WA0001.jpg").is_file()
      and (wa / "Backups" / "chatsettingsbackup.db.crypt15").is_file() and (wa / "Databases" / "wa.db.crypt15").is_file())

# --- the new crypt15
new_blob = (wa / "Databases" / "msgstore.db.crypt15").read_bytes()
old_blob = (arch / "WhatsApp" / "Databases" / "msgstore.db.crypt15").read_bytes()
nh, oh = header(new_blob), header(old_blob)
iv_at = oh.find(b"\x1a\x12\x0a\x10") + 4
check("header identical to the phone's except a fresh IV",
      len(nh) == len(oh) and nh[:iv_at] == oh[:iv_at] and nh[iv_at + 16:] == oh[iv_at + 16:] and nh[iv_at:iv_at + 16] != oh[iv_at:iv_at + 16])
check("MD5 trailer like WhatsApp's", hashlib.md5(new_blob[:-16]).digest() == new_blob[-16:])
dec = tmp / "new.db"
crypt.decrypt_crypt15(wa / "Databases" / "msgstore.db.crypt15", dec, KEY)
check("new backup opens with the same key and equals the kept database",
      crypt.sha256_file(dec) == crypt.sha256_file(wa / "Databases" / "msgstore.db"))
try:
    crypt.decrypt_crypt15(wa / "Databases" / "msgstore.db.crypt15", tmp / "bad.db", os.urandom(32).hex())
    check("other keys are refused", False)
except crypt.CryptError:
    check("other keys are refused", True)
from Crypto.Cipher import AES  # noqa: E402
iv = nh[iv_at:iv_at + 16]
first = AES.new(crypt.derive_crypt15_key(crypt.normalize_key(KEY)), AES.MODE_GCM, nonce=iv).decrypt(new_blob[len(nh):len(nh) + 2])
check("compressed like WhatsApp (78 9c)", first == b"\x78\x9c", first.hex())

# --- the merged database
a = sqlite3.connect(dec)
a.row_factory = sqlite3.Row
q = lambda sql, *args: a.execute(sql, args).fetchall()  # noqa: E731
check("integrity check", q("PRAGMA integrity_check")[0][0] == "ok")
check("props untouched (search index rebuilt by WhatsApp)", q("SELECT value FROM props WHERE key='fts_ready'")[0][0] == "0")
chat_of = {r["raw_string"]: r["_id"] for r in q("SELECT c._id, j.raw_string FROM chat c JOIN jid j ON j._id=c.jid_row_id")}
check("Ama's iPhone chat (by phone number) joined her Android chat (by LID)",
      chat_of.get(td.AMA_LID) == 1 and td.AMA_PHONE not in chat_of)
check("new chats: the group and Esi", td.UNI_GROUP in chat_of and td.ESI_LID in chat_of and len(chat_of) == 5)
count = lambda c: q("SELECT COUNT(*) FROM message WHERE chat_row_id=?", c)[0][0]  # noqa: E731
check("message counts per chat", count(1) == 16 and count(chat_of[td.UNI_GROUP]) == 6 and count(chat_of[td.ESI_LID]) == 2
      and count(2) == 2, (count(1), count(chat_of[td.UNI_GROUP]), count(chat_of[td.ESI_LID])))
check("duplicate not added twice", q("SELECT COUNT(*) FROM message WHERE key_id=?", td.AMA_ANDROID_DUP)[0][0] == 1)

ama = q("SELECT _id, sort_id, timestamp, key_id, text_data, from_me, status FROM message WHERE chat_row_id=1 ORDER BY sort_id")
check("Ama's chat in date order", [r["timestamp"] for r in ama] == sorted(r["timestamp"] for r in ama))
check("oldest iPhone message first", ama[0]["key_id"] == "3EB0IOS0000000000001")
pos = [r["key_id"] for r in ama].index("3EB0IOS0000000000002")
check("in-between iPhone message lands between the Android ones",
      ama[pos - 1]["key_id"] == "3EB0AMA0000000000004" and ama[pos + 1]["key_id"] == "3EB0AMA0000000000005")
check("newest (write-ahead log only) message is last", ama[-1]["text_data"] == "Newest, iPhone only")
seq = q("SELECT seq FROM sqlite_sequence WHERE name='message'")[0][0]
check("sort_ids unique in the chat and below the next id WhatsApp gives out",
      len({r["sort_id"] for r in ama}) == len(ama) and max(r["sort_id"] for r in ama) <= seq)
check("sent messages read (13), received 0: nothing gets re-sent",
      all(r["status"] == (13 if r["from_me"] else 0) for r in ama if r["key_id"].startswith("3EB0IOS")))
c1 = q("SELECT * FROM chat WHERE _id=1")[0]
last = ama[-1]
check("chat points at its newest message", c1["last_message_row_id"] == last["_id"] and c1["last_message_sort_id"] == last["sort_id"]
      and c1["display_message_row_id"] == last["_id"] and c1["sort_timestamp"] == last["timestamp"])
check("was fully read, stays fully read", c1["last_read_message_row_id"] == last["_id"] and c1["last_read_message_sort_id"] == last["sort_id"])
check("other chats' order untouched", q("SELECT sort_id FROM message WHERE _id=13")[0][0] == 14
      and q("SELECT last_message_sort_id FROM chat WHERE _id=2")[0][0] == 14)

g = chat_of[td.UNI_GROUP]
gc = q("SELECT * FROM chat WHERE _id=?", g)[0]
gj = q("SELECT * FROM jid WHERE raw_string=?", td.UNI_GROUP)[0]
check("group chat: name, jid type, creation date, read", gc["subject"] == "Uni Friends" and gj["type"] == 1
      and abs(gc["created_timestamp"] - (afacts["now"] - 5000 * 60_000)) < 2000 and gc["last_read_message_row_id"] == gc["last_message_row_id"]
      and gc["unseen_message_count"] == 0 and gc["account_jid_row_id"] == gc["jid_row_id"])
esi = q("SELECT _id, type FROM jid WHERE raw_string=?", td.ESI_LID)[0]
parts = {r[0] for r in q("SELECT user_jid_row_id FROM group_participant_user WHERE group_jid_row_id=?", gj["_id"])}
check("group members: Kofi by LID, Esi, and you", parts == {4, esi["_id"], 1} and gc["group_member_count"] == 3, parts)
gm = {r["key_id"]: r for r in q("SELECT * FROM message WHERE chat_row_id=?", g)}
check("group senders (Kofi's phone number mapped to his LID)", gm["3EB0IOS0000000000010"]["sender_jid_row_id"] == 4
      and gm["3EB0IOS0000000000011"]["sender_jid_row_id"] == esi["_id"] and gm["3EB0IOS0000000000013"]["sender_jid_row_id"] == 0)
check("new LID jid looks like WhatsApp's", esi["type"] == 18)
check("1:1 senders are 0", all(r["sender_jid_row_id"] == 0 for r in q("SELECT sender_jid_row_id FROM message WHERE chat_row_id=1")))

loc = q("SELECT * FROM message_location WHERE message_row_id=?", gm["3EB0IOS0000000000011"]["_id"])
check("location", gm["3EB0IOS0000000000011"]["message_type"] == 5 and loc and abs(loc[0]["latitude"] - 5.6037) < 1e-9
      and loc[0]["place_name"] == "Accra Mall" and loc[0]["chat_row_id"] == g)
vc = q("SELECT vcard FROM message_vcard WHERE message_row_id=?", gm["3EB0IOS0000000000012"]["_id"])
check("contact card", gm["3EB0IOS0000000000012"]["message_type"] == 4 and gm["3EB0IOS0000000000012"]["text_data"] == "Yaw Boateng"
      and vc and "FN:Yaw Boateng" in vc[0][0])
check("deleted message", gm["3EB0IOS0000000000015"]["message_type"] == 15 and gm["3EB0IOS0000000000015"]["text_data"] is None)


def media(key):
    return q("SELECT m.message_type, m.text_data, m.origin, mm.* FROM message m JOIN message_media mm ON mm.message_row_id=m._id "
             "WHERE m.key_id=?", key)[0]


photo, voice, sticker, doc = (media(k) for k in ("3EB0IOS0000000000003", "3EB0IOS0000000000004", "3EB0IOS0000000000013",
                                                    "3EB0IOS0000000000014"))
video, gif = media("3EB0IOS0000000000020"), media("3EB0IOS0000000000021")
day = datetime.fromtimestamp(ama[[r["key_id"] for r in ama].index("3EB0IOS0000000000003")]["timestamp"] / 1000)
check("photo: path, caption, size, hash", photo["message_type"] == 1
      and photo["file_path"] == f"Media/WhatsApp Images/IMG-{day:%Y%m%d}-WA9001.jpg" and photo["text_data"] == "Beach"
      and photo["width"] == 32 and photo["height"] == 24 and photo["transferred"] == 1 and photo["mime_type"] == "image/jpeg"
      and photo["file_hash"] == base64.b64encode(hashlib.sha256(td.jpeg()).digest()).decode(), dict(photo))
check("voice note: type 2, origin 1, Voice Notes folder, duration",
      voice["message_type"] == 2 and voice["origin"] == 1 and voice["file_path"].startswith("Media/WhatsApp Voice Notes/")
      and voice["file_path"].endswith(".opus") and "/PTT-" in voice["file_path"] and voice["media_duration"] == 7
      and voice["mime_type"].startswith("audio/ogg"), voice["file_path"])
check("sticker", sticker["message_type"] == 20 and sticker["file_path"].startswith("Media/WhatsApp Stickers/STK-")
      and sticker["file_path"].endswith(".webp"))
check("document: name, caption, Sent folder", doc["message_type"] == 9
      and doc["file_path"] == "Media/WhatsApp Documents/Sent/Report 2026.pdf" and doc["media_name"] == "Report 2026.pdf"
      and doc["text_data"] == "Q4 numbers" and doc["mime_type"] == "application/pdf")
check("gif", gif["message_type"] == 13 and gif["file_path"].startswith("Media/WhatsApp Animated Gifs/VID-"))
check("video without its file: message kept, no file", video["message_type"] == 3 and video["transferred"] == 0
      and video["file_path"] is None and video["media_duration"] == 12)
files_ok = all((wa / r["file_path"]).is_file() for r in (photo, voice, sticker, doc, gif))
check("media files are in the new archive with the right bytes", files_ok
      and (wa / photo["file_path"]).read_bytes() == td.jpeg()
      and (wa / doc["file_path"]).read_bytes() == ifacts["files"][f"Media/{td.UNI_GROUP}/4/d/DOC-0006.pdf"])
names = {r[0]: r[1] for r in q("SELECT j.raw_string, l.display_name FROM lid_display_name l JOIN jid j ON j._id=l.lid_row_id")}
check("names: Esi's profile name, Kofi's added, Ama's kept", names.get(td.ESI_LID) == "Esi" and names.get(td.KOFI_LID) == "Kofi B"
      and names.get(td.AMA_LID) == "Ama", names)
user_version = q("PRAGMA user_version")[0][0]
a.close()
orig = tmp / "orig.db"
crypt.decrypt_crypt15(arch / "WhatsApp" / "Databases" / "msgstore.db.crypt15", orig, KEY)
o = sqlite3.connect(orig)
check("schema unchanged (no tables or columns added)", user_version == o.execute("PRAGMA user_version").fetchone()[0]
      and {r[0]: r[1] for r in o.execute("SELECT name, sql FROM sqlite_master")}
      == {r[0]: r[1] for r in sqlite3.connect(dec).execute("SELECT name, sql FROM sqlite_master")})
o.close()
rd = exporter.AndroidReader(dec)
check("WA-Vault's own reader sees all chats", len(rd.chats()) == 4)
rd.conn.close()
check("viewer built", (job / "index.html").is_file() and man["stats"]["messages"] == afacts["messages"] + ifacts["messages"])

# The iPhone's names, for the Android phone's Contacts (WhatsApp on Android shows names only from there).
vcf = job / sidecar.CONTACTS_FILES["iPhone"]
cards = vcard.parse_vcards(vcf.read_text(encoding="utf-8")) if vcf.is_file() else []
check("contacts file: the iPhone's names with numbers (Esi has no number, so she's left out)",
      cards == [("Ama Mensah", ["+233200000001"]), ("Kofi", ["+233200000002"])], cards)
check("contacts file is vCard 3.0 with CRLF", vcf.read_bytes().startswith(b"BEGIN:VCARD\r\nVERSION:3.0\r\n"))
check("manifest and done event name the contacts file",
      man.get("contacts") == {"file": vcf.name, "count": 2, "from": "iPhone"} and man["transfer"].get("contacts") == 2
      and done.get("contactsFile") == str(vcf) and st.get("contacts") == 2, (man.get("contacts"), done.get("contactsFile")))
viewer = "".join(p.read_text(encoding="utf-8", errors="replace") for p in job.rglob("*")
                 if p.suffix in (".html", ".js", ".json") and "WhatsApp" not in p.parts and p.name != "manifest.json")
check("WA-Vault's viewer shows the iPhone's name for Ama (the Android backup only had 'Ama')", "Ama Mensah" in viewer)

# ================================================================== 2. again: nothing new
print("2) Second run on the new archive")
os.utime(job, None)
rc, ev, err = run(sidecar.cmd_to_android, ns(job, tmp / "out2", from_backup=str(bk)))
check("stops: nothing to move", rc == 1 and "Nothing to move" in str(err), err)
check("no folder left behind", not (tmp / "out2").exists() or not [p for p in (tmp / "out2").iterdir()])

# ================================================================== 3. guards
print("3) Guards")
rc, ev, err = run(sidecar.cmd_to_android, ns(arch, tmp / "g1", from_backup=str(bk), key=os.urandom(32).hex()))
check("wrong key stops in the first stage", rc == 1 and isinstance(err, crypt.CryptError)
      and not [e for e in ev if e["type"] == "stage" and e["stage"] == "iphone"], err)
rc, ev, err = run(sidecar.cmd_to_android, ns(arch, tmp / "g2", from_backup=str(bk), key=""))
check("no key: asks for it", rc == 1 and "64-digit key" in str(err), err)
rc, ev, err = run(sidecar.cmd_to_android, ns(arch, tmp / "g3", from_backup=str(bk), password="wrong"))
check("wrong iPhone password", rc == 1 and "password" in str(err).lower(), err)
ios_arch = tmp / "ios-arch"
ios_arch.mkdir()
(ios_arch / "manifest.json").write_text(json.dumps({"platform": "ios"}))
rc, ev, err = run(sidecar.cmd_to_android, ns(ios_arch, tmp / "g4", from_backup=str(bk)))
check("an iPhone archive can't be the Android side", rc == 1 and "came from an iPhone" in str(err), err)
no_c15 = tmp / "plain-only"
(no_c15 / "WhatsApp" / "Databases").mkdir(parents=True)
td.android_msgstore_226(no_c15 / "WhatsApp" / "Databases" / "msgstore.db")
rc, ev, err = run(sidecar.cmd_to_android, ns(no_c15, tmp / "g5", from_backup=str(bk)))
check("archive without a 64-digit-key backup is refused", rc == 1 and "64-digit key" in str(err), err)
bad = tmp / "bad-template.crypt15"
bad.write_bytes(bytes([4, 1]) + b"\x08\x01\x30\x03" + b"\x00" * 60)
try:
    crypt.encrypt_crypt15(orig, tmp / "x.crypt15", KEY, bad)
    check("unknown header layout is refused", False)
except crypt.CryptError:
    check("unknown header layout is refused", True)

# ================================================================== 4. without media
print("4) Without media")
arch4, _ = android_archive(tmp, "android-nomedia")
rc, ev, err = run(sidecar.cmd_to_android, ns(arch4, tmp / "out4", from_backup=str(bk), media=False))
d4 = next((e for e in ev if e["type"] == "done"), None)
check("finished without the media stage", rc == 0 and d4 and d4["stats"]["mediaFiles"] == 0 and d4["stats"]["mediaMissing"] == 0
      and not [e for e in ev if e["type"] == "stage" and e["stage"] == "media" and e["status"] == "active"], err)
if d4:
    c = sqlite3.connect(Path(d4["jobDir"]) / "WhatsApp" / "Databases" / "msgstore.db")
    check("media messages kept, without files", c.execute("SELECT COUNT(*) FROM message_media WHERE file_path IS NULL").fetchone()[0] == 6
          and c.execute("SELECT COUNT(*) FROM message_media").fetchone()[0] == 7)
    c.close()

# ================================================================== 5. from an iPhone archive
print("5) From an iPhone archive made by WA-Vault")
bk5, _ = td.iphone_backup_rich(tmp / "iphone5", afacts["now"], password=None, udid="00008101-0000SELFTEST0005E",
                               address_book=True)
base = dict(secret_stdin=False, out=str(tmp / "ios-out"), serial=None, adb=None, variant="whatsapp", skip_statuses=True,
            engine="builtin", keep_db=True, local_media=None, local_backup=None, keep_ios_backup=False,
            platform="ios", media=True, secret="", ios_backup=str(bk5))
rc, ev, err = run(sidecar.cmd_backup, argparse.Namespace(**base))
ios_job = next((Path(e["jobDir"]) for e in ev if e["type"] == "done"), None)
check("iPhone archive made", rc == 0 and ios_job is not None, err)
c = sqlite3.connect(ios_job / "iPhone" / "ChatStorage.sqlite")
check("iPhone archive now includes messages from the write-ahead log",
      c.execute("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZTEXT='Newest, iPhone only'").fetchone()[0] == 1)
c.close()
check("no -wal/-shm left next to it", not list((ios_job / "iPhone").glob("ChatStorage.sqlite-*")))
BOOK = [("Ama Mensah", "+233200000001"), ("City Pharmacy", "0302223333"), ("Yaw Boateng", "+233245550001"),
        ("Yaw Boateng", "0245550000")]
ios_man = json.loads((ios_job / "manifest.json").read_text(encoding="utf-8"))
saved5 = ios_job / "Contacts.vcf"
check("the iPhone backup saved the iPhone's contacts (names and numbers, local numbers kept local)",
      saved5.is_file() and vcard.read_cards(saved5) == BOOK, saved5.is_file() and vcard.read_cards(saved5))
check("…counted by person, marked as this backup's own", ios_man.get("contacts") == {"file": "Contacts.vcf", "count": 3, "from": "backup"},
      str(ios_man.get("contacts")))
check("…and the address book itself isn't kept in the archive", not list(ios_job.rglob("AddressBook.sqlitedb*"))
      and not (ios_job / ".contacts").exists())
arch5, _ = android_archive(tmp, "android-5")
rc, ev, err = run(sidecar.cmd_to_android, ns(arch5, tmp / "out5", ios_job=str(ios_job), password=""))
d5 = next((e for e in ev if e["type"] == "done"), None)
check("moved from the archive", rc == 0 and d5 and d5["stats"]["messages"] == ifacts["messages"]
      and d5["stats"]["mediaFiles"] == ifacts["media_files"], err or (d5 or {}).get("stats"))
WITH_CHATS = sorted([*BOOK, ("Kofi", "+233200000002")], key=lambda c: (c[0].casefold(), c[1]))
moved5 = Path(d5["jobDir"]) / sidecar.CONTACTS_FILES["iPhone"] if d5 else None
check("the move brings the iPhone's contacts, plus names from its chats (Kofi)",
      moved5 is not None and moved5.is_file() and vcard.read_cards(moved5) == WITH_CHATS, moved5 and moved5.is_file() and vcard.read_cards(moved5))
check("…counted by person", d5 and d5["stats"].get("contacts") == 4, d5 and d5["stats"].get("contacts"))
arch5b, _ = android_archive(tmp, "android-5b")
rc, ev, err = run(sidecar.cmd_to_android, ns(arch5b, tmp / "out5b", from_backup=str(bk5), password=""))
d5b = next((e for e in ev if e["type"] == "done"), None)
moved5b = Path(d5b["jobDir"]) / sidecar.CONTACTS_FILES["iPhone"] if d5b else None
check("straight from an iPhone backup: its address book is read too",
      rc == 0 and moved5b is not None and vcard.read_cards(moved5b) == WITH_CHATS, err or (moved5b and vcard.read_cards(moved5b)))

# ================================================================== 6. connected iPhone (fake device)
print("6) Connected iPhone (simulated)")
INFO = {"udid": "00008101-0000SELFTEST0002E", "name": "Esi's iPhone", "encrypted": True, "whatsapp": True,
        "whatsappBusiness": False, "findMy": True, "usedBytes": 1000}
calls = {}


def fake_backup(u, dest_root, progress):
    calls["backup"] = u
    progress(50, "50%")
    from wavault.backup_edit import link_copy
    link_copy(bk, Path(dest_root) / u)
    return Path(dest_root) / u


real = (iphone.device, iphone.backup)
iphone.device, iphone.backup = (lambda u=None: dict(INFO)), fake_backup
try:
    arch6, _ = android_archive(tmp, "android-6")
    rc, ev, err = run(sidecar.cmd_to_android, ns(arch6, tmp / "out6"))
    d6 = next((e for e in ev if e["type"] == "done"), None)
    check("backs up the iPhone and moves the chats (Find My doesn't matter: the iPhone isn't changed)",
          rc == 0 and d6 and calls.get("backup") == INFO["udid"] and d6["stats"]["messages"] == ifacts["messages"], err)
    check("the temporary iPhone backup is removed", not list((tmp / "out6").glob(".wv-to-android-*")))
    calls.clear()
    INFO["whatsapp"] = False
    rc, ev, err = run(sidecar.cmd_to_android, ns(arch6, tmp / "out6b"))
    check("WhatsApp missing on the iPhone: stops before the backup", rc == 1 and "isn't installed" in str(err) and "backup" not in calls, err)
    INFO["whatsapp"] = True
    rc, ev, err = run(sidecar.cmd_to_android, ns(arch6, tmp / "out6c", password=""))
    check("encrypted iPhone without password: stops before the backup", rc == 1 and getattr(err, "kind", "") == "password"
          and "backup" not in calls, err)
    rc, ev, err = run(sidecar.cmd_to_android, ns(arch6, tmp / "out6d", key=os.urandom(32).hex()))
    check("wrong Android key: stops before the iPhone backup", rc == 1 and "backup" not in calls, err)
finally:
    iphone.device, iphone.backup = real

# ================================================================== 7. only the iPhone chats
print("7) Only the iPhone chats")
PEOPLE = "('s.whatsapp.net','lid','g.us')"
arch7, _ = android_archive(tmp, "android-only")
orig = tmp / "android-only-orig.db"
crypt.decrypt_crypt15(arch7 / "WhatsApp" / "Databases" / "msgstore.db.crypt15", orig, KEY)
c = sqlite3.connect(orig)
# A hidden chat row with only a WhatsApp notice, like the hundreds a real phone keeps per contact: it must stay.
hid_jid = c.execute("INSERT INTO jid (user, server, agent, device, type, raw_string) VALUES "
                    "('999000111', 'lid', 0, 0, 18, '999000111@lid')").lastrowid
hid_chat = c.execute("INSERT INTO chat (jid_row_id, hidden) VALUES (?, 1)", (hid_jid,)).lastrowid
c.execute("INSERT INTO message (chat_row_id, from_me, key_id, timestamp, message_type, sort_id) VALUES (?, 0, 'NOTICE1', 1, 7, 0)",
          (hid_chat,))
c.commit()
(arch7 / "WhatsApp" / "Databases" / "msgstore.db.crypt15").write_bytes(td.crypt15_like_phone(orig.read_bytes(), KEY))
gone_chats = {r[0] for r in c.execute(f"SELECT c._id FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE j.server IN {PEOPLE} "
                                      "AND EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id AND m.message_type != 7)")}
gone_msgs = {r[0] for r in c.execute(f"SELECT _id FROM message WHERE chat_row_id IN ({','.join(map(str, gone_chats))})")}
kept_other = c.execute(f"SELECT COUNT(*) FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE j.server NOT IN {PEOPLE}").fetchone()[0]
o_schema = {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master")}
o_uv = c.execute("PRAGMA user_version").fetchone()[0]
o_jidmap = c.execute("SELECT COUNT(*) FROM jid_map").fetchone()[0] if "jid_map" in o_schema else None
c.close()
before7 = tree_hash(arch7)
rc, ev, err = run(sidecar.cmd_to_android, ns(arch7, tmp / "out7", from_backup=str(bk), only_iphone=True))
d7 = next((e for e in ev if e["type"] == "done"), None)
check("finished", rc == 0 and d7 is not None and d7.get("onlyIphone") is True, err)
s7 = d7["stats"] if d7 else {}
check("reports the Android backup's own chats as left out", s7.get("chatsRemoved") == len(gone_chats)
      and s7.get("messagesRemoved") == len(gone_msgs) and len(gone_chats) > 0, s7)
check("every iPhone message added, none counted as already there (the Android copies are gone)",
      s7.get("messages") == ifacts["messages"] + ifacts["duplicates"] and s7.get("duplicates") == 0, s7)
check("every iPhone chat is there", s7.get("chatsNew", 0) + s7.get("chatsMerged", 0) == ifacts["new_chats"] + ifacts["merged_chats"], s7)
job7 = Path(d7["jobDir"]) if d7 else tmp
wa7 = job7 / "WhatsApp"
c = sqlite3.connect(wa7 / "Databases" / "msgstore.db")
check("database intact", c.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
check("layout and version unchanged", {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master")} == o_schema
      and c.execute("PRAGMA user_version").fetchone()[0] == o_uv)
check("none of the Android backup's own messages are left", not c.execute(
    f"SELECT COUNT(*) FROM message WHERE _id IN ({','.join(map(str, gone_msgs))})").fetchone()[0])
check("person and group chats hold exactly the iPhone messages", c.execute(
    f"SELECT COUNT(*) FROM message m JOIN chat c ON c._id=m.chat_row_id JOIN jid j ON j._id=c.jid_row_id WHERE j.server IN {PEOPLE} "
    f"AND c._id != {hid_chat}").fetchone()[0] == s7.get("messages"))
tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE 'CREATE VIRTUAL%'")]
orphans = []
for t in tables:
    if t in ("message", "chat") or t.startswith("sqlite_"):
        continue
    for col in [r[1] for r in c.execute(f"PRAGMA table_info('{t}')")]:
        ids = gone_msgs if col.endswith("message_row_id") else gone_chats if col == "chat_row_id" else None
        if ids and c.execute(f"SELECT COUNT(*) FROM {t} WHERE {col} IN ({','.join(map(str, ids))})").fetchone()[0]:
            orphans.append(f"{t}.{col}")
check("nothing left pointing at a removed message or chat", not orphans, orphans)
dupes = c.execute("SELECT COUNT(*) FROM (SELECT group_jid_row_id, user_jid_row_id FROM group_participant_user "
                  "GROUP BY 1, 2 HAVING COUNT(*) > 1)").fetchone()[0]
check("group members listed once", dupes == 0, dupes)
check("status updates and channels kept", c.execute(
    f"SELECT COUNT(*) FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE j.server NOT IN {PEOPLE}").fetchone()[0] == kept_other)
if o_jidmap is not None:
    check("WhatsApp's own setup kept (LID ↔ number map)", c.execute("SELECT COUNT(*) FROM jid_map").fetchone()[0] == o_jidmap)
every_chat_listed = c.execute(f"""SELECT COUNT(*) FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE j.server IN {PEOPLE}
                                  AND c.hidden = 0 AND EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id)
                                  AND (c.last_message_row_id IS NULL OR c.last_message_row_id NOT IN (SELECT _id FROM message))""").fetchone()[0]
check("every chat points at its own last message", every_chat_listed == 0)
check("WhatsApp's hidden per-contact chat row kept, with its notice", c.execute(
    "SELECT COUNT(*) FROM chat WHERE _id=? AND hidden=1", (hid_chat,)).fetchone()[0] == 1
      and c.execute("SELECT COUNT(*) FROM message WHERE chat_row_id=? AND message_type=7", (hid_chat,)).fetchone()[0] == 1)
check("no chat with iPhone messages is hidden", c.execute(
    f"SELECT COUNT(*) FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE j.server IN {PEOPLE} AND c.hidden != 0 "
    "AND EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id AND m.message_type != 7)").fetchone()[0] == 0)
c.close()
dec7 = tmp / "only.db"
crypt.decrypt_crypt15(wa7 / "Databases" / "msgstore.db.crypt15", dec7, KEY)
check("new backup opens with the same key", crypt.sha256_file(dec7) == crypt.sha256_file(wa7 / "Databases" / "msgstore.db"))
media7 = [p for p in (wa7 / "Media").rglob("*") if p.is_file()] if (wa7 / "Media").is_dir() else []
check("only the iPhone's media comes along", len(media7) == s7.get("mediaFiles")
      and not (wa7 / "Media" / "WhatsApp Images" / "IMG-20261201-WA0001.jpg").exists(), len(media7))
check("settings backup still carried over", (wa7 / "Backups" / "chatsettingsbackup.db.crypt15").is_file())
m7 = json.loads((job7 / "manifest.json").read_text(encoding="utf-8")) if d7 else {}
check("archive marked and named", m7.get("transfer", {}).get("onlyIphone") is True and job7.name.endswith("iphone-chats"))
check("original Android archive untouched", tree_hash(arch7) == before7)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
