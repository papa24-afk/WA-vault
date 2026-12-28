"""Synthetic WhatsApp databases and iPhone backups for the self-test and the test suite.

Nothing here touches a real phone or a real backup. The iPhone backups are complete enough for
pyiosbackup, iphone_backup_decrypt and Apple's on-disk format: Manifest.plist with a working keybag
(encrypted variant), Manifest.db with NSKeyedArchiver MBFile rows, and hashed payload files.
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import sqlite3
import struct
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

APPLE_EPOCH = 978307200
WA_DOMAIN = "AppDomainGroup-group.net.whatsapp.WhatsApp.shared"
PASSWORD = "wa-vault-test"

# Column lists copied from a real ChatStorage.sqlite (WhatsApp for iOS, 2026).
IOS_TABLES = {
    "ZWACHATSESSION": "Z_PK Z_ENT Z_OPT ZARCHIVED ZCONTACTABID ZFLAGS ZHIDDEN ZIDENTITYVERIFICATIONEPOCH "
                      "ZIDENTITYVERIFICATIONSTATE ZMESSAGECOUNTER ZREMOVED ZSESSIONTYPE ZSPOTLIGHTSTATUS ZUNREADCOUNT "
                      "ZGROUPINFO ZLASTMESSAGE ZPROPERTIES ZLASTMESSAGEDATE ZLOCATIONSHARINGENDDATE ZCONTACTIDENTIFIER "
                      "ZCONTACTJID ZETAG ZLASTMESSAGETEXT ZPARTNERNAME ZSAVEDINPUT",
    "ZWAMESSAGE": "Z_PK Z_ENT Z_OPT ZCHILDMESSAGESDELIVEREDCOUNT ZCHILDMESSAGESPLAYEDCOUNT ZCHILDMESSAGESREADCOUNT "
                  "ZDATAITEMVERSION ZDOCID ZENCRETRYCOUNT ZFILTEREDRECIPIENTCOUNT ZFLAGS ZGROUPEVENTTYPE ZISFROMME "
                  "ZMESSAGEERRORSTATUS ZMESSAGESTATUS ZMESSAGETYPE ZSORT ZSPOTLIGHTSTATUS ZSTARRED ZCHATSESSION "
                  "ZGROUPMEMBER ZLASTSESSION ZMEDIAITEM ZMESSAGEINFO ZPARENTMESSAGE ZMESSAGEDATE ZSENTDATE ZFROMJID "
                  "ZMEDIASECTIONID ZPHASH ZPUSHNAME ZSTANZAID ZTEXT ZTOJID",
    "ZWAMEDIAITEM": "Z_PK Z_ENT Z_OPT ZCLOUDSTATUS ZFILESIZE ZMEDIAORIGIN ZMOVIEDURATION ZMESSAGE ZASPECTRATIO "
                    "ZHACCURACY ZLATITUDE ZLONGITUDE ZMEDIAURLDATE ZAUTHORNAME ZCOLLECTIONNAME ZMEDIALOCALPATH ZMEDIAURL "
                    "ZTHUMBNAILLOCALPATH ZTITLE ZVCARDNAME ZVCARDSTRING ZXMPPTHUMBPATH ZMEDIAKEY ZMETADATA",
    "ZWAGROUPMEMBER": "Z_PK Z_ENT Z_OPT ZCONTACTABID ZISACTIVE ZISADMIN ZSENDERKEYSENT ZCHATSESSION ZRECENTGROUPCHAT "
                      "ZCONTACTIDENTIFIER ZCONTACTNAME ZFIRSTNAME ZMEMBERJID",
    "ZWAGROUPINFO": "Z_PK Z_ENT Z_OPT ZSTATE ZCHATSESSION ZLASTMESSAGEOWNER ZCREATIONDATE ZSUBJECTTIMESTAMP ZCREATORJID "
                    "ZOWNERJID ZPICTUREID ZPICTUREPATH ZSOURCEJID ZSUBJECTOWNERJID",
    "ZWAPROFILEPUSHNAME": "Z_PK Z_ENT Z_OPT ZJID ZPUSHNAME",
    "ZWAMESSAGEINFO": "Z_PK Z_ENT Z_OPT ZMESSAGE ZRECEIPTINFO",
}
ENTITIES = ["WABlackListItem", "WAChatProperties", "WAChatPushConfig", "WAChatSession", "WAGroupInfo", "WAGroupMember",
            "WAGroupMembersChange", "WAMediaItem", "WAMessage", "WAMessageDataItem", "WAMessageInfo",
            "WAProfilePictureItem", "WAProfilePushName", "WAVCardMention", "WAZ1PaymentTransaction"]

# Message keys the tests look for.
DUP_KEY = "3EB0DUPLICATE0000001"
AMA_LID, AMA_PHONE = "111222333@lid", "233200000001@s.whatsapp.net"
KOFI_PHONE, KOFI_LID = "233200000002@s.whatsapp.net", "444555666@lid"
GROUP = "120363000@g.us"


def png(w: int = 64, h: int = 40) -> bytes:
    import zlib
    raw = b"".join(b"\x00" + bytes(c for x in range(w) for c in (20 + x * 3 % 200, 120, 90 + y)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# ======================================================================= Android
def android_msgstore(path: Path, media_root: Optional[Path] = None) -> dict:
    """A WhatsApp 2.26-style msgstore.db with one chat that also exists on the iPhone (by LID), a group,
    a new chat, and chats that must be skipped (status, channel). Writes the media files when media_root
    (the folder that contains Media/) is given. Returns facts the tests check."""
    now = int(time.time() * 1000)
    con = sqlite3.connect(path)
    con.executescript("""
      CREATE TABLE jid(_id INTEGER PRIMARY KEY, user TEXT, server TEXT, agent INTEGER, device INTEGER, type INTEGER, raw_string TEXT);
      CREATE TABLE jid_map(lid_row_id INTEGER, jid_row_id INTEGER, sort_id INTEGER);
      CREATE TABLE chat(_id INTEGER PRIMARY KEY, jid_row_id INTEGER, hidden INTEGER, subject TEXT, archived INTEGER, created_timestamp INTEGER);
      CREATE TABLE message(_id INTEGER PRIMARY KEY, chat_row_id INTEGER, from_me INTEGER, key_id TEXT, sender_jid_row_id INTEGER,
                           status INTEGER, timestamp INTEGER, message_type INTEGER, text_data TEXT, starred INTEGER, sort_id INTEGER);
      CREATE TABLE message_media(message_row_id INTEGER, chat_row_id INTEGER, file_path TEXT, file_size INTEGER, mime_type TEXT,
                                 media_name TEXT, media_caption TEXT, media_duration INTEGER, width INTEGER, height INTEGER);
      CREATE TABLE message_location(message_row_id INTEGER, chat_row_id INTEGER, latitude REAL, longitude REAL, place_name TEXT, place_address TEXT);
      CREATE TABLE message_vcard(_id INTEGER PRIMARY KEY, message_row_id INTEGER, vcard TEXT);
      CREATE TABLE lid_display_name(lid_row_id INTEGER, display_name TEXT, username TEXT);
    """)
    jids = [(1, "233200000001", "s.whatsapp.net", AMA_PHONE), (2, "111222333", "lid", AMA_LID), (3, "120363000", "g.us", GROUP),
            (4, "233200000002", "s.whatsapp.net", KOFI_PHONE), (5, "444555666", "lid", KOFI_LID),
            (6, "status", "broadcast", "status@broadcast"), (7, "1203630099", "newsletter", "1203630099@newsletter")]
    con.executemany("INSERT INTO jid(_id,user,server,agent,device,type,raw_string) VALUES (?,?,?,0,0,0,?)", jids)
    con.executemany("INSERT INTO jid_map VALUES (?,?,?)", [(2, 1, 1), (5, 4, 2)])
    con.executemany("INSERT INTO lid_display_name VALUES (?,?,NULL)", [(2, "Ama Mensah"), (5, "Kofi")])
    con.executemany("INSERT INTO chat VALUES (?,?,0,?,?,0)", [
        (1, 2, None, 0),            # Ama, keyed by LID - the iPhone already has this chat
        (2, 3, "Family 🏠", 0),     # group, new on the iPhone
        (3, 4, None, 1),            # Kofi, by phone number, archived
        (4, 6, None, 0),            # status updates: skipped
        (5, 7, "Tech news", 0),     # channel: skipped
    ])
    t = lambda mins_ago: now - mins_ago * 60_000
    msgs = [  # _id, chat, from_me, key, sender, ts, type, text, starred
        (1, 1, 0, "3EB0A1", None, t(600), 0, "Hello from Android! https://example.com", 0),
        (2, 1, 1, "3EB0A2", None, t(590), 0, "Hi Ama 👋\nSecond line", 1),
        (3, 1, 0, "3EB0A3", None, t(580), 1, None, 0),
        (4, 1, 0, "3EB0A4", None, t(570), 15, None, 0),
        (5, 1, 1, "3EB0A5", None, t(560), 7, None, 0),               # system notice: skipped
        (6, 1, 0, DUP_KEY, None, t(550), 0, "Already on the iPhone", 0),
        (7, 2, 0, "3EB0G1", 5, t(500), 0, "Group hello", 0),
        (8, 2, 1, "3EB0G2", None, t(490), 0, "Hi family", 0),
        (9, 2, 0, "3EB0G3", 2, t(480), 2, None, 0),
        (10, 2, 0, "3EB0G4", 5, t(470), 5, None, 0),
        (11, 2, 1, "3EB0G5", None, t(460), 20, None, 0),
        (12, 2, 0, "3EB0G6", 2, t(450), 42, None, 0),                # view-once: skipped
        (13, 3, 1, "3EB0K1", None, t(400), 9, None, 0),
        (14, 3, 0, "3EB0K2", None, t(390), 4, "Yaw Boateng", 0),
        (15, 3, 0, "3EB0K3", None, t(380), 1, None, 0),              # photo whose file is missing
        (16, 4, 0, "3EB0S1", None, t(300), 1, None, 0),              # status: skipped
        (17, 5, 0, "3EB0N1", None, t(200), 0, "Channel post", 0),    # channel: skipped
    ]
    con.executemany("INSERT INTO message(_id,chat_row_id,from_me,key_id,sender_jid_row_id,status,timestamp,message_type,"
                    "text_data,starred,sort_id) VALUES (?,?,?,?,?,13,?,?,?,?,?)", [m + (m[0],) for m in msgs])
    media = [  # message, chat, path, mime, name, caption, duration
        (3, 1, "Media/WhatsApp Images/IMG-20261201-WA0001.jpg", "image/jpeg", None, "Sunset", 0),
        (9, 2, "Media/WhatsApp Voice Notes/202649/PTT-20261201-WA0002.opus", "audio/ogg; codecs=opus", None, None, 7),
        (11, 2, "Media/WhatsApp Stickers/STK-20261201-WA0003.webp", "image/webp", None, None, 0),
        (13, 3, "Media/WhatsApp Documents/Report 2026.pdf", "application/pdf", "Report 2026.pdf", "Q4 numbers", 0),
        (15, 3, "Media/WhatsApp Images/IMG-20261201-WA0009.jpg", "image/jpeg", None, None, 0),
        (16, 4, "Media/.Statuses/abc.jpg", "image/jpeg", None, None, 0),
    ]
    blobs = {3: png(), 9: b"OggS" + b"\x00" * 60, 11: b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 40, 13: b"%PDF-1.4\n" + b"0" * 80}
    for mid, chat, fp, mime, name, caption, dur in media:
        size = len(blobs.get(mid, b"x" * 10))
        con.execute("INSERT INTO message_media VALUES (?,?,?,?,?,?,?,?,64,40)", (mid, chat, fp, size, mime, name, caption, dur))
        if media_root and mid in blobs:
            f = media_root / fp
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(blobs[mid])
    con.execute("INSERT INTO message_location VALUES (10, 2, 5.6037, -0.1870, 'Accra Mall', 'Spintex Rd')")
    con.execute("INSERT INTO message_vcard VALUES (1, 14, 'BEGIN:VCARD\nVERSION:3.0\nFN:Yaw Boateng\nTEL:+233200000003\nEND:VCARD')")
    con.commit()
    con.close()
    return {"importable": 12, "duplicates": 1, "media_files": 4, "media_missing": 1,
            "new_chats": 2, "merged_chats": 1, "keys": [m[3] for m in msgs]}


# ----------------------------------------------------------------------- Android, WhatsApp 2.26 layout
# CREATE TABLE statements copied from a real WhatsApp 2.26 msgstore.db (layout only; every row below is made up).
ANDROID_226_SCHEMA = """
CREATE TABLE message(_id INTEGER PRIMARY KEY AUTOINCREMENT,chat_row_id INTEGER NOT NULL,from_me INTEGER NOT NULL,key_id TEXT NOT NULL,sender_jid_row_id INTEGER,status INTEGER,broadcast INTEGER,recipient_count INTEGER,participant_hash TEXT,origination_flags INTEGER,origin INTEGER,timestamp INTEGER,received_timestamp INTEGER,receipt_server_timestamp INTEGER,message_type INTEGER,text_data TEXT,starred INTEGER,lookup_tables INTEGER,message_add_on_flags INTEGER,view_mode INTEGER,sort_id INTEGER NOT NULL DEFAULT 0,translated_text TEXT,view_replies_thread_id INTEGER,server_sts INTEGER);
CREATE TABLE chat(_id INTEGER PRIMARY KEY AUTOINCREMENT,jid_row_id INTEGER UNIQUE,hidden INTEGER,subject TEXT,created_timestamp INTEGER,display_message_row_id INTEGER,last_message_row_id INTEGER,last_read_message_row_id INTEGER,last_read_receipt_sent_message_row_id INTEGER,last_important_message_row_id INTEGER,archived INTEGER,sort_timestamp INTEGER,mod_tag INTEGER,gen REAL,spam_detection INTEGER,unseen_earliest_message_received_time INTEGER,unseen_message_count INTEGER,unseen_missed_calls_count INTEGER,unseen_row_count INTEGER,plaintext_disabled INTEGER,vcard_ui_dismissed INTEGER,change_number_notified_message_row_id INTEGER,show_group_description INTEGER,ephemeral_expiration INTEGER,ephemeral_setting_timestamp INTEGER,ephemeral_displayed_exemptions INTEGER,ephemeral_disappearing_messages_initiator INTEGER,unseen_important_message_count INTEGER NOT NULL DEFAULT 0,group_type INTEGER NOT NULL DEFAULT 0,last_message_reaction_row_id INTEGER,last_seen_message_reaction_row_id INTEGER,unseen_message_reaction_count INTEGER,unseen_comment_message_count INTEGER,growth_lock_level INTEGER,growth_lock_expiration_ts INTEGER,last_read_message_sort_id INTEGER,display_message_sort_id INTEGER,last_message_sort_id INTEGER,last_read_receipt_sent_message_sort_id INTEGER,has_new_community_admin_dialog_been_acknowledged INTEGER NOT NULL DEFAULT 0,history_sync_progress INTEGER,chat_lock INTEGER,chat_origin TEXT,participation_status INTEGER,account_jid_row_id INTEGER,chat_encryption_state INTEGER,group_member_count INTEGER,limited_sharing INTEGER,limited_sharing_setting_timestamp INTEGER,is_contact INTEGER,ephemeral_after_read_duration INTEGER,business_chat_state INTEGER,chat_props INTEGER, last_sticker_annotation_sort_id INTEGER, business_chat_preference INTEGER, reply_to_my_message_count INTEGER);
CREATE TABLE jid(_id INTEGER PRIMARY KEY AUTOINCREMENT,user TEXT NOT NULL,server TEXT NOT NULL,agent INTEGER,device INTEGER,type INTEGER,raw_string TEXT);
CREATE TABLE jid_map(lid_row_id INTEGER PRIMARY KEY NOT NULL,jid_row_id INTEGER NOT NULL,sort_id INTEGER);
CREATE TABLE message_media(message_row_id INTEGER PRIMARY KEY,chat_row_id INTEGER,autotransfer_retry_enabled INTEGER,transferred INTEGER,face_x INTEGER,face_y INTEGER,has_streaming_sidecar INTEGER,page_count INTEGER,thumbnail_height_width_ratio REAL,first_scan_sidecar BLOB,first_scan_length INTEGER,message_url TEXT,media_upload_handle TEXT,sticker_flags INTEGER,raw_transcription_text TEXT,first_viewed_timestamp INTEGER,is_animated_sticker INTEGER,premium_message INTEGER,media_caption TEXT,metadata_url TEXT,motion_photo_presentation_offset_ms INTEGER,qr_url TEXT,media_key_domain INTEGER,e2ee_media_key BLOB,emoji_tags TEXT,is_offloaded INTEGER,multicast_id TEXT,media_job_uuid TEXT,transcoded INTEGER,file_path TEXT,file_size INTEGER,suspicious_content INTEGER,trim_from INTEGER,trim_to INTEGER,media_key BLOB,media_key_timestamp INTEGER,width INTEGER,height INTEGER,gif_attribution INTEGER,direct_path TEXT,mime_type TEXT,file_length INTEGER,media_name TEXT,file_hash TEXT,media_duration INTEGER,enc_file_hash TEXT,partial_media_hash TEXT,partial_media_enc_hash TEXT,original_file_hash TEXT,mute_video INTEGER DEFAULT 0,doodle_id TEXT,media_source_type INTEGER,accessibility_label TEXT,media_transcode_quality INTEGER DEFAULT 0, dash_manifest_url TEXT);
CREATE TABLE message_location(message_row_id INTEGER PRIMARY KEY,chat_row_id INTEGER,latitude REAL,longitude REAL,place_name TEXT,place_address TEXT,url TEXT,live_location_share_duration INTEGER,live_location_sequence_number INTEGER,live_location_final_latitude REAL,live_location_final_longitude REAL,live_location_final_timestamp INTEGER,map_download_status INTEGER);
CREATE TABLE message_vcard(_id INTEGER PRIMARY KEY AUTOINCREMENT,message_row_id INTEGER,vcard TEXT);
CREATE TABLE message_quoted(message_row_id INTEGER PRIMARY KEY AUTOINCREMENT,chat_row_id INTEGER NOT NULL,parent_message_chat_row_id INTEGER NOT NULL,from_me INTEGER NOT NULL,sender_jid_row_id INTEGER,key_id TEXT NOT NULL,timestamp INTEGER,message_type INTEGER,origin INTEGER,text_data TEXT,payment_transaction_id TEXT,quoted_source INTEGER,lookup_tables INTEGER,quoted_type INTEGER);
CREATE TABLE message_thumbnail(message_row_id INTEGER PRIMARY KEY,thumbnail BLOB);
CREATE TABLE message_system(message_row_id INTEGER PRIMARY KEY,action_type INTEGER NOT NULL);
CREATE TABLE lid_display_name(lid_row_id INTEGER PRIMARY KEY NOT NULL,display_name TEXT NOT NULL,username TEXT);
CREATE TABLE group_participant_user(_id INTEGER PRIMARY KEY AUTOINCREMENT,group_jid_row_id INTEGER NOT NULL,user_jid_row_id INTEGER NOT NULL,rank INTEGER,pending INTEGER,add_timestamp INTEGER,label TEXT,join_method INTEGER,group_history_send_state INTEGER, show_admin_badge INTEGER);
CREATE TABLE group_history_bundle_association(message_row_id INTEGER PRIMARY KEY NOT NULL,bundle_message_row_id INTEGER NOT NULL,message_sort_id INTEGER,bundle_sender_jid_row_id INTEGER,bundle_message_key_id TEXT);
CREATE TABLE embeddings_deletion_log(_id INTEGER PRIMARY KEY,message_row_id INTEGER NOT NULL,sort_id INTEGER NOT NULL);
CREATE TABLE props(_id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, value TEXT);
"""
ESI_LID = "777888999@lid"
UNI_GROUP = "1203630001@g.us"
AMA_ANDROID_DUP = "3EB0AMA0000000000003"


def jpeg(w: int = 32, h: int = 24) -> bytes:
    """A tiny JPEG-shaped file whose SOF0 header says w x h (enough for the size reader)."""
    return (b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            + b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, h, w, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01" + b"\xff\xd9")


def android_msgstore_226(path: Path, media_root: Optional[Path] = None) -> dict:
    """A msgstore.db with the real WhatsApp 2.26 layout: Ama's chat (by LID, mapped to her phone number) with
    eleven messages and a photo, and a group. Returns facts the tests check."""
    now = int(time.time() * 1000)
    t = lambda mins_ago: now - mins_ago * 60_000  # noqa: E731
    con = sqlite3.connect(path)
    con.executescript(ANDROID_226_SCHEMA)
    con.executemany("INSERT INTO jid(_id,user,server,agent,device,type,raw_string) VALUES (?,?,?,0,0,?,?)", [
        (1, "", "lid_me", 11, "@lid_me"), (2, "111222333", "lid", 18, AMA_LID), (3, "233200000001", "s.whatsapp.net", 0, AMA_PHONE),
        (4, "444555666", "lid", 18, KOFI_LID), (5, "233200000002", "s.whatsapp.net", 0, KOFI_PHONE),
        (6, "120363000", "g.us", 1, GROUP), (7, "status", "broadcast", 5, "status@broadcast")])
    con.executemany("INSERT INTO jid_map VALUES (?,?,?)", [(2, 3, 100), (4, 5, 101)])
    con.execute("INSERT INTO lid_display_name VALUES (2, 'Ama', NULL)")
    msgs = []  # _id, chat, from_me, key, sender, ts, type, text
    for k in range(11):
        me = k % 2
        msgs.append((k + 1, 1, me, f"3EB0AMA{k:013d}", 0, t(500 - k * 10), 1 if k == 4 else 0, None if k == 4 else f"Ama chat message {k}"))
    msgs += [(12, 2, 0, "3EB0FAM0000000000001", 4, t(300), 0, "Family hello"), (13, 2, 1, "3EB0FAM0000000000002", 0, t(290), 0, "Hi all")]
    for mid, chat, me, key, sender, ts, mtype, text in msgs:
        con.execute("INSERT INTO message(_id,chat_row_id,from_me,key_id,sender_jid_row_id,status,broadcast,recipient_count,"
                    "origination_flags,origin,timestamp,received_timestamp,receipt_server_timestamp,message_type,text_data,"
                    "starred,lookup_tables,message_add_on_flags,view_mode,sort_id) VALUES (?,?,?,?,?,?,0,0,0,0,?,?,?,?,?,0,0,0,0,?)",
                    (mid, chat, me, key, sender, 13 if me else 0, ts, 0 if me else ts + 900, -1, mtype, text, mid))
    con.execute("UPDATE message SET sort_id=14 WHERE _id=13")  # WhatsApp's own sort_ids aren't always the row id
    con.execute("INSERT INTO message_media(message_row_id,chat_row_id,transferred,file_path,file_size,mime_type,file_length,"
                "media_duration,width,height,media_source_type) VALUES (5,1,1,'Media/WhatsApp Images/IMG-20261201-WA0001.jpg',?,"
                "'image/jpeg',?,0,32,24,-1)", (len(jpeg()), len(jpeg())))
    pointer = ("UPDATE chat SET display_message_row_id=?, last_message_row_id=?, last_read_message_row_id=?, "
               "last_read_receipt_sent_message_row_id=?, sort_timestamp=?, display_message_sort_id=?, last_message_sort_id=?, "
               "last_read_message_sort_id=?, last_read_receipt_sent_message_sort_id=? WHERE _id=?")
    con.execute("INSERT INTO chat(_id,jid_row_id,account_jid_row_id,hidden,archived,created_timestamp,spam_detection,plaintext_disabled,"
                "chat_encryption_state,group_member_count,participation_status,last_important_message_row_id,"
                "change_number_notified_message_row_id) VALUES (1,2,2,0,0,?,1,1,2,-1,0,1,1)", (t(600),))
    con.execute(pointer, (11, 11, 11, 11, msgs[10][5], 11, 11, 11, 11, 1))
    con.execute("INSERT INTO chat(_id,jid_row_id,account_jid_row_id,hidden,subject,archived,created_timestamp,spam_detection,"
                "plaintext_disabled,chat_encryption_state,group_member_count,participation_status) VALUES (2,6,6,0,'Family 🏠',0,?,1,1,2,2,2)",
                (t(700),))
    con.execute(pointer, (13, 13, 13, 13, t(290), 14, 14, 14, 14, 2))
    con.execute("INSERT INTO chat(_id,jid_row_id,account_jid_row_id,hidden) VALUES (3,7,7,0)")
    con.executemany("INSERT INTO group_participant_user(group_jid_row_id,user_jid_row_id,rank,pending,join_method,"
                    "group_history_send_state,show_admin_badge) VALUES (6,?,0,0,0,1,0)", [(4,), (1,)])
    con.executemany("INSERT INTO props(key,value) VALUES (?,?)", [("fts_ready", "0"), ("fts_contacts_ready", "1")])
    con.commit()
    con.close()
    if media_root:
        f = media_root / "Media" / "WhatsApp Images" / "IMG-20261201-WA0001.jpg"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(jpeg())
    return {"messages": 13, "chats_with_messages": 2, "ama_keys": [m[3] for m in msgs[:11]], "now": now}


def _pb_varint(n: int) -> bytes:
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def crypt15_like_phone(plain_db: bytes, hex_key: str) -> bytes:
    """A crypt15 backup with the same header layout as a real WhatsApp 2.26 phone backup: key type, IV,
    backup metadata (app version, a two-letter field, 35 feature flags) and a trailing field, then the
    zlib-compressed database under AES-256-GCM, the tag, and the MD5 of everything before it."""
    from Crypto.Cipher import AES
    import zlib

    from .crypt import derive_crypt15_key, normalize_key

    iv = os.urandom(16)
    flags = b"".join(_pb_varint(f << 3) + b"\x01" for f in list(range(4, 38)) + [39])
    meta = b"\x0a\x0a2.26.49.97" + b"\x1a\x02XX" + flags
    proto = b"\x08\x01" + b"\x1a\x12\x0a\x10" + iv + b"\x22" + _pb_varint(len(meta)) + meta + b"\x30\x03"
    cipher = AES.new(derive_crypt15_key(normalize_key(hex_key)), AES.MODE_GCM, nonce=iv)
    body, tag = cipher.encrypt_and_digest(zlib.compress(plain_db))
    blob = bytes([len(proto)]) + b"\x01" + proto + body + tag
    return blob + hashlib.md5(blob).digest()


# ======================================================================= iPhone database
def _ios_schema(con: sqlite3.Connection) -> dict[str, int]:
    for table, cols in IOS_TABLES.items():
        defs = ", ".join("Z_PK INTEGER PRIMARY KEY" if c == "Z_PK" else c for c in cols.split())
        con.execute(f"CREATE TABLE {table} ({defs})")
    con.execute("CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER PRIMARY KEY, Z_NAME VARCHAR, Z_SUPER INTEGER, Z_MAX INTEGER)")
    con.execute("CREATE TABLE Z_METADATA (Z_VERSION INTEGER PRIMARY KEY, Z_UUID VARCHAR(255), Z_PLIST BLOB)")
    con.execute("CREATE INDEX Z_WAMessage_byStanzaIDIndex ON ZWAMESSAGE (ZSTANZAID)")
    con.executemany("INSERT INTO Z_PRIMARYKEY VALUES (?,?,0,0)", [(i + 1, n) for i, n in enumerate(ENTITIES)])
    con.execute("INSERT INTO Z_METADATA VALUES (1, '44D37EE9-0000-4AEC-9640-000000000000', ?)", (plistlib.dumps({"NSStoreType": "SQLite"}),))
    return {n: i + 1 for i, n in enumerate(ENTITIES)}


def ios_chatstorage_rich(path: Path, now_ms: int) -> tuple[bytes, bytes, bytes, dict]:
    """An iPhone ChatStorage.sqlite to move to Android: Ama (stored by phone number, so it must join Android's
    LID chat), a new group with every message kind, a new chat with Esi, and a status update. The newest
    message is only in the write-ahead log. Returns (db, -wal, -shm, facts)."""
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    ent = _ios_schema(con)
    apple = lambda mins_ago: (now_ms - mins_ago * 60_000) / 1000 - APPLE_EPOCH  # noqa: E731
    sess = "INSERT INTO ZWACHATSESSION(Z_PK,Z_ENT,Z_OPT,ZCONTACTJID,ZPARTNERNAME,ZSESSIONTYPE,ZARCHIVED,ZHIDDEN,ZREMOVED) VALUES (?,?,1,?,?,?,0,0,0)"
    con.executemany(sess, [(1, ent["WAChatSession"], AMA_PHONE, "Ama Mensah", 0), (2, ent["WAChatSession"], UNI_GROUP, "Uni Friends", 1),
                           (3, ent["WAChatSession"], ESI_LID, "Esi Owusu", 0), (4, ent["WAChatSession"], "status@broadcast", None, 2)])
    con.executemany("INSERT INTO ZWAGROUPMEMBER(Z_PK,Z_ENT,Z_OPT,ZCHATSESSION,ZMEMBERJID,ZCONTACTNAME,ZISACTIVE) VALUES (?,?,1,2,?,?,1)",
                    [(1, ent["WAGroupMember"], KOFI_PHONE, "Kofi"), (2, ent["WAGroupMember"], ESI_LID, "Esi")])
    con.execute("INSERT INTO ZWAGROUPINFO(Z_PK,Z_ENT,Z_OPT,ZCHATSESSION,ZCREATIONDATE,ZSTATE) VALUES (1,?,1,2,?,0)",
                (ent["WAGroupInfo"], apple(5000)))
    con.executemany("INSERT INTO ZWAPROFILEPUSHNAME(Z_PK,Z_ENT,Z_OPT,ZJID,ZPUSHNAME) VALUES (?,?,1,?,?)",
                    [(1, ent["WAProfilePushName"], ESI_LID, "Esi"), (2, ent["WAProfilePushName"], KOFI_PHONE, "Kofi B")])
    media = [  # Z_PK, path, title, duration, lat, lon, vname, vcard
        (1, f"Media/{AMA_PHONE}/1/a/PHOTO-0001.jpg", "Beach", None, None, None, None, None),
        (2, f"Media/{AMA_PHONE}/2/b/VOICE-0002.opus", None, 7, None, None, None, None),
        (3, None, "Accra Mall", None, 5.6037, -0.1870, None, None),
        (4, None, None, None, None, None, "Yaw Boateng", "BEGIN:VCARD\nVERSION:3.0\nFN:Yaw Boateng\nTEL:+233200000003\nEND:VCARD"),
        (5, f"Media/{UNI_GROUP}/3/c/STICKER-0005.webp", None, None, None, None, None, None),
        (6, f"Media/{UNI_GROUP}/4/d/DOC-0006.pdf", "Report 2026.pdf", None, None, None, None, None),
        (7, f"Media/{ESI_LID}/5/e/VIDEO-0007.mp4", "Missing video", 12, None, None, None, None),
        (8, f"Media/{ESI_LID}/6/f/GIF-0008.mp4", None, 2, None, None, None, None),
        (9, "Media/status@broadcast/7/a/STATUS-0009.jpg", None, None, None, None, None, None),
    ]
    con.executemany("INSERT INTO ZWAMEDIAITEM(Z_PK,Z_ENT,Z_OPT,ZMEDIALOCALPATH,ZTITLE,ZMOVIEDURATION,ZLATITUDE,ZLONGITUDE,ZVCARDNAME,"
                    "ZVCARDSTRING,ZMEDIAORIGIN,ZFILESIZE) VALUES (?,?,1,?,?,?,?,?,?,?,0,0)", [(m[0], ent["WAMediaItem"], *m[1:]) for m in media])
    msgs = [  # Z_PK, session, me, mins_ago, type, text, key, member, media
        (1, 1, 0, 450, 0, "Same message on both phones", AMA_ANDROID_DUP, None, None),  # duplicate of Android's
        (2, 1, 0, 1000, 0, "Oldest, from the iPhone", "3EB0IOS0000000000001", None, None),
        (3, 1, 1, 455, 0, "Sent from the iPhone, between Android ones", "3EB0IOS0000000000002", None, None),
        (4, 1, 0, 300, 1, None, "3EB0IOS0000000000003", None, 1),
        (5, 1, 1, 200, 3, None, "3EB0IOS0000000000004", None, 2),
        (10, 2, 0, 100, 0, "Hi from Kofi", "3EB0IOS0000000000010", 1, None),
        (11, 2, 0, 95, 5, None, "3EB0IOS0000000000011", 2, 3),
        (12, 2, 0, 90, 4, None, "3EB0IOS0000000000012", 1, 4),
        (13, 2, 1, 85, 15, None, "3EB0IOS0000000000013", None, 5),
        (14, 2, 1, 80, 8, "Q4 numbers", "3EB0IOS0000000000014", None, 6),
        (15, 2, 0, 75, 14, None, "3EB0IOS0000000000015", 2, None),
        (16, 2, 0, 70, 6, None, "3EB0IOS0000000000016", None, None),     # group notice: skipped
        (20, 3, 0, 60, 2, None, "3EB0IOS0000000000020", None, 7),        # video whose file isn't in the backup
        (21, 3, 0, 55, 11, None, "3EB0IOS0000000000021", None, 8),
        (22, 3, 0, 50, 0, None, "3EB0IOS0000000000022", None, None),     # empty text: skipped
        (30, 4, 0, 40, 1, None, "3EB0IOS0000000000030", None, 9),        # status update: skipped
    ]
    ins = ("INSERT INTO ZWAMESSAGE(Z_PK,Z_ENT,Z_OPT,ZCHATSESSION,ZISFROMME,ZMESSAGEDATE,ZSENTDATE,ZMESSAGETYPE,ZTEXT,ZSTANZAID,"
           "ZGROUPMEMBER,ZMEDIAITEM,ZMESSAGESTATUS,ZFLAGS,ZSORT,ZSTARRED) VALUES (?,?,1,?,?,?,?,?,?,?,?,?,8,0,0,?)")
    for pk, s, me, ago, typ, text, key, member, mi in msgs:
        con.execute(ins, (pk, ent["WAMessage"], s, me, apple(ago), apple(ago), typ, text, key, member, mi, 1 if pk == 2 else 0))
    con.execute("UPDATE Z_PRIMARYKEY SET Z_MAX=40 WHERE Z_NAME='WAMessage'")
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.execute(ins, (40, ent["WAMessage"], 1, 0, apple(5), apple(5), 0, "Newest, iPhone only", "3EB0IOS0000000000040", None, None, 0))
    con.commit()
    captured = (path.read_bytes(), Path(f"{path}-wal").read_bytes(), Path(f"{path}-shm").read_bytes())
    con.close()
    files = {1: jpeg(), 2: b"OggS" + b"\x00" * 60, 5: b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 40,
             6: b"%PDF-1.4\n" + b"0" * 80, 8: b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 40, 9: jpeg(8, 8)}
    facts = {"messages": 13, "duplicates": 1, "media_files": 5, "media_missing": 1, "new_chats": 2, "merged_chats": 1,
             "skipped": {"system notices": 1, "other message types": 1, "status updates, broadcasts and channels": 1},
             "files": {m[1]: files[m[0]] for m in media if m[0] in files}}
    return (*captured, facts)


ADDRESS_BOOK = [  # (first, last, organization, [phone numbers as typed]) - made-up people
    ("Ama", "Mensah", None, ["+233 20 000 0001"]),          # also in the WhatsApp chats: the address book's name wins
    ("Yaw", "Boateng", None, ["024 555 0000", "+233 24 555 0001"]),  # two numbers, one written locally
    (None, None, "City Pharmacy", ["030 222 3333"]),          # a business: its name is the organization
    ("Nobody", None, None, []),                             # no number: left out
]


def iphone_address_book(path: Path, people=ADDRESS_BOOK) -> bytes:
    """An AddressBook.sqlitedb with the tables WA-Vault reads (ABPerson names, ABMultiValue numbers). Returns its bytes."""
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ABPerson (ROWID INTEGER PRIMARY KEY, First TEXT, Last TEXT, Middle TEXT, Prefix TEXT, "
                "Suffix TEXT, Nickname TEXT, Organization TEXT)")
    con.execute("CREATE TABLE ABMultiValue (UID INTEGER PRIMARY KEY, record_id INTEGER, property INTEGER, identifier INTEGER, "
                "label INTEGER, value TEXT)")
    for first, last, org, numbers in people:
        rid = con.execute("INSERT INTO ABPerson (First, Last, Organization) VALUES (?,?,?)", (first, last, org)).lastrowid
        con.executemany("INSERT INTO ABMultiValue (record_id, property, identifier, label, value) VALUES (?,3,0,1,?)",
                        [(rid, n) for n in numbers])
        con.execute("INSERT INTO ABMultiValue (record_id, property, identifier, label, value) VALUES (?,4,0,1,?)",
                    (rid, f"{(first or org or 'x').lower()}@example.com"))  # an email: not a phone number
    con.commit()
    con.close()
    return path.read_bytes()


def iphone_backup_rich(root: Path, now_ms: int, password: Optional[str] = PASSWORD,
                       udid: str = "00008101-0000SELFTEST0002E", address_book: bool = False) -> tuple[Path, dict]:
    """An iPhone backup holding ios_chatstorage_rich and its media files (the video left out on purpose).
    address_book: also the iPhone's Contacts (iphone_address_book)."""
    tmp = root / "_chatstorage"
    tmp.mkdir(parents=True, exist_ok=True)
    db, wal, shm, facts = ios_chatstorage_rich(tmp / "ChatStorage.sqlite", now_ms)
    shutil.rmtree(tmp, ignore_errors=True)
    files = [(WA_DOMAIN, "", None), (WA_DOMAIN, "Message", None), (WA_DOMAIN, "Message/Media", None),
             (WA_DOMAIN, "ChatStorage.sqlite", db), (WA_DOMAIN, "ChatStorage.sqlite-wal", wal),
             (WA_DOMAIN, "ChatStorage.sqlite-shm", shm)]
    files += [(WA_DOMAIN, f"Message/{rel}", data) for rel, data in facts["files"].items()]
    if address_book:
        tmp.mkdir(parents=True, exist_ok=True)
        ab = iphone_address_book(tmp / "AddressBook.sqlitedb")
        shutil.rmtree(tmp, ignore_errors=True)
        files += [("HomeDomain", "", None), ("HomeDomain", "Library", None), ("HomeDomain", "Library/AddressBook", None),
                  ("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb", ab)]
    return make_backup(root, udid, files, password, device_name="Esi's iPhone"), facts


def ios_chatstorage(path: Path) -> tuple[bytes, bytes, bytes]:
    """A ChatStorage.sqlite with the real schema, one chat with Ama (by LID) and a status session.
    The newest message is left in the write-ahead log, as on a live phone. Returns the bytes of
    (db, -wal, -shm) captured while the log is still uncheckpointed."""
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    for table, cols in IOS_TABLES.items():
        defs = ", ".join("Z_PK INTEGER PRIMARY KEY" if c == "Z_PK" else c for c in cols.split())
        con.execute(f"CREATE TABLE {table} ({defs})")
    con.execute("CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER PRIMARY KEY, Z_NAME VARCHAR, Z_SUPER INTEGER, Z_MAX INTEGER)")
    con.execute("CREATE TABLE Z_METADATA (Z_VERSION INTEGER PRIMARY KEY, Z_UUID VARCHAR(255), Z_PLIST BLOB)")
    con.execute("CREATE INDEX Z_WAMessage_byStanzaIDIndex ON ZWAMESSAGE (ZSTANZAID)")
    con.executemany("INSERT INTO Z_PRIMARYKEY VALUES (?,?,0,0)", [(i + 1, n) for i, n in enumerate(ENTITIES)])
    con.execute("INSERT INTO Z_METADATA VALUES (1, '44D37EE9-0000-4AEC-9640-000000000000', ?)", (plistlib.dumps({"NSStoreType": "SQLite"}),))
    ent = {n: i + 1 for i, n in enumerate(ENTITIES)}
    now = time.time() - APPLE_EPOCH
    con.execute("INSERT INTO ZWACHATSESSION(Z_PK,Z_ENT,Z_OPT,ZCONTACTJID,ZPARTNERNAME,ZSESSIONTYPE,ZARCHIVED,ZHIDDEN,ZREMOVED,"
                "ZUNREADCOUNT,ZFLAGS,ZMESSAGECOUNTER,ZLASTMESSAGEDATE) VALUES (1,?,1,?,'Ama',0,0,0,0,0,0,2,?)",
                (ent["WAChatSession"], AMA_LID, now - 60))
    con.execute("INSERT INTO ZWACHATSESSION(Z_PK,Z_ENT,Z_OPT,ZCONTACTJID,ZSESSIONTYPE,ZARCHIVED,ZHIDDEN,ZREMOVED,ZUNREADCOUNT,"
                "ZFLAGS,ZMESSAGECOUNTER) VALUES (2,?,1,'status@broadcast',2,0,1,0,0,0,0)", (ent["WAChatSession"],))
    ins = ("INSERT INTO ZWAMESSAGE(Z_PK,Z_ENT,Z_OPT,ZCHATSESSION,ZISFROMME,ZMESSAGEDATE,ZSENTDATE,ZMESSAGETYPE,ZTEXT,ZSTANZAID,"
           "ZFROMJID,ZTOJID,ZMESSAGESTATUS,ZFLAGS,ZSORT,ZGROUPEVENTTYPE,ZMESSAGEERRORSTATUS,ZSPOTLIGHTSTATUS,ZSTARRED) "
           "VALUES (?,?,1,1,?,?,?,0,?,?,?,?,8,?,?,0,0,0,0)")
    old = now - 86400 * 3  # older than every Android message: renumbering must keep it first
    con.execute(ins, (1, ent["WAMessage"], 0, old, old, "Already on the iPhone", DUP_KEY, AMA_LID, None, 16777216, 1))
    con.execute("UPDATE Z_PRIMARYKEY SET Z_MAX=2 WHERE Z_NAME='WAChatSession'")
    con.execute("UPDATE Z_PRIMARYKEY SET Z_MAX=1 WHERE Z_NAME='WAMessage'")
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    # The newest message only exists in the -wal file, like on a phone that hasn't checkpointed yet.
    con.execute(ins, (2, ent["WAMessage"], 1, now - 60, now - 60, "Newest, iPhone only", "3EB0IPHONE00000000002", None, AMA_LID, 16777280, 2))
    con.execute("UPDATE ZWACHATSESSION SET ZLASTMESSAGE=2, ZLASTMESSAGETEXT='Newest, iPhone only' WHERE Z_PK=1")
    con.execute("UPDATE Z_PRIMARYKEY SET Z_MAX=2 WHERE Z_NAME='WAMessage'")
    con.commit()
    captured = (path.read_bytes(), Path(f"{path}-wal").read_bytes(), Path(f"{path}-shm").read_bytes())
    con.close()
    return captured


# ======================================================================= iPhone backup
def _tlv(tag: bytes, value) -> bytes:
    if isinstance(value, int):
        value = struct.pack(">I", value)
    return tag + struct.pack(">I", len(value)) + value


def make_keybag(password: str, class_keys: dict[int, bytes], dpic: int = 10, iters: int = 10) -> bytes:
    salt, dpsl = os.urandom(20), os.urandom(20)
    round1 = hashlib.pbkdf2_hmac("sha256", password.encode(), dpsl, dpic, 32)
    kek = hashlib.pbkdf2_hmac("sha1", round1, salt, iters, 32)
    blob = (_tlv(b"VERS", 4) + _tlv(b"TYPE", 1) + _tlv(b"UUID", os.urandom(16)) + _tlv(b"HMCK", os.urandom(40))
            + _tlv(b"WRAP", 0) + _tlv(b"SALT", salt) + _tlv(b"ITER", iters) + _tlv(b"DPWT", 1)
            + _tlv(b"DPIC", dpic) + _tlv(b"DPSL", dpsl))
    for cls, key in class_keys.items():
        blob += (_tlv(b"UUID", os.urandom(16)) + _tlv(b"CLAS", cls) + _tlv(b"WRAP", 3) + _tlv(b"KTYP", 0)
                 + _tlv(b"WPKY", aes_key_wrap(kek, key)))
    return blob


def mbfile(rel: str, size: int, *, directory: bool = False, pclass: int = 3, enc: Optional[bytes] = None,
           inode: int = 1000) -> bytes:
    now = int(time.time())
    root = {"$class": plistlib.UID(3), "RelativePath": plistlib.UID(2), "LastModified": now, "LastStatusChange": now,
            "Birth": now, "Size": size, "Mode": 0o40755 if directory else 0o100644, "UserID": 501, "GroupID": 501,
            "InodeNumber": inode, "ProtectionClass": pclass, "Flags": 0}
    objs = ["$null", root, rel, {"$classname": "MBFile", "$classes": ["MBFile", "NSObject"]}]
    if enc is not None:
        root["EncryptionKey"] = plistlib.UID(4)
        objs += [{"NS.data": enc, "$class": plistlib.UID(5)},
                 {"$classname": "NSMutableData", "$classes": ["NSMutableData", "NSData", "NSObject"]}]
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": plistlib.UID(1)},
                           "$objects": objs}, fmt=plistlib.FMT_BINARY)


def _enc(data: bytes, key: bytes) -> bytes:
    pad = padding.PKCS7(128).padder()
    e = Cipher(algorithms.AES(key), modes.CBC(b"\x00" * 16)).encryptor()
    return e.update(pad.update(data) + pad.finalize()) + e.finalize()


def make_backup(root: Path, udid: str, files: list[tuple[str, str, Optional[bytes]]], password: Optional[str] = None,
                device_name: str = "Test iPhone", ios_version: str = "18.1") -> Path:
    """files: (domain, relativePath, contents); contents None = folder. Returns the device folder."""
    bk = root / udid
    bk.mkdir(parents=True)
    class_keys = {c: os.urandom(32) for c in (1, 2, 3, 4)} if password else {}
    man = sqlite3.connect(bk / "Manifest.db")
    man.execute("CREATE TABLE Files (fileID TEXT PRIMARY KEY, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB)")
    man.execute("CREATE TABLE Properties (key TEXT PRIMARY KEY, value BLOB)")
    for i, (domain, rel, data) in enumerate(files):
        fid = hashlib.sha1(f"{domain}-{rel}".encode()).hexdigest()
        if data is None:
            man.execute("INSERT INTO Files VALUES (?,?,?,2,?)", (fid, domain, rel, mbfile(rel, 0, directory=True, inode=100 + i)))
            continue
        enc = None
        payload = data
        if password:
            key = os.urandom(32)
            enc = struct.pack("<I", 3) + aes_key_wrap(class_keys[3], key)
            payload = _enc(data, key)
        (bk / fid[:2]).mkdir(exist_ok=True)
        (bk / fid[:2] / fid).write_bytes(payload)
        man.execute("INSERT INTO Files VALUES (?,?,?,1,?)", (fid, domain, rel, mbfile(rel, len(data), enc=enc, inode=100 + i)))
    man.commit()
    man.close()
    manifest = {"IsEncrypted": bool(password), "Version": "10.0", "Date": datetime.now(),
                "Lockdown": {"ProductVersion": ios_version, "DeviceName": device_name, "UniqueDeviceID": udid}}
    if password:
        manifest_key = os.urandom(32)
        manifest["BackupKeyBag"] = make_keybag(password, class_keys)
        manifest["ManifestKey"] = struct.pack("<I", 4) + aes_key_wrap(class_keys[4], manifest_key)
        (bk / "Manifest.db").write_bytes(_enc((bk / "Manifest.db").read_bytes(), manifest_key))  # padded, like Apple
    (bk / "Manifest.plist").write_bytes(plistlib.dumps(manifest, fmt=plistlib.FMT_BINARY))
    (bk / "Info.plist").write_bytes(plistlib.dumps({
        "Device Name": device_name, "Display Name": device_name, "Product Type": "iPhone13,2", "Product Version": ios_version,
        "Unique Identifier": udid.upper(), "Last Backup Date": datetime.now(),
        "Applications": {"net.whatsapp.WhatsApp": {"CFBundleIdentifier": "net.whatsapp.WhatsApp"}}}))
    (bk / "Status.plist").write_bytes(plistlib.dumps({"BackupState": "new", "IsFullBackup": True, "Version": "3.3",
                                                     "SnapshotState": "finished", "Date": datetime.now()},
                                                    fmt=plistlib.FMT_BINARY))
    return bk


def iphone_backup(root: Path, password: Optional[str] = PASSWORD, udid: str = "00008101-0000SELFTEST0001E") -> Path:
    """An iPhone backup with WhatsApp (ChatStorage + uncheckpointed -wal, one media file) and an unrelated app file."""
    tmp = root / "_chatstorage"
    tmp.mkdir(parents=True, exist_ok=True)
    db, wal, shm = ios_chatstorage(tmp / "ChatStorage.sqlite")
    shutil.rmtree(tmp, ignore_errors=True)
    files = [
        (WA_DOMAIN, "", None), (WA_DOMAIN, "Message", None), (WA_DOMAIN, "Message/Media", None),
        (WA_DOMAIN, "ChatStorage.sqlite", db), (WA_DOMAIN, "ChatStorage.sqlite-wal", wal),
        (WA_DOMAIN, "ChatStorage.sqlite-shm", shm),
        (WA_DOMAIN, f"Message/Media/{AMA_LID}/a/b/old.jpg", png(16, 16)),
        ("HomeDomain", "", None), ("HomeDomain", "Library", None),
        ("HomeDomain", "Library/Preferences/com.example.untouched.plist", b"untouched settings"),
    ]
    return make_backup(root, udid, files, password)
