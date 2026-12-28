"""iPhone WhatsApp chats -> an Android WhatsApp backup's own database (msgstore.db).

Rows are only ever added to the database the Android phone itself wrote, so its layout is exactly
what that WhatsApp version expects; nothing is built from scratch. The rules below come from a
real WhatsApp 2.26 msgstore.db:

- Chats are keyed by a jid row. WhatsApp 2.26 keys people by LID and jid_map links a LID to its
  phone number, so an iPhone chat stored by phone number joins the Android chat stored by LID.
- message.key_id is the same message ID the iPhone keeps in ZSTANZAID, so messages already on the
  Android side are skipped by it.
- sender_jid_row_id is 0 except on received group messages, where it is the sender.
- Sent messages get status 13 (read) and received ones 0, so WhatsApp never tries to send them.
  received_timestamp / receipt_server_timestamp follow the phone's own rows.
- Captions live in message.text_data; so does a contact card's name, with the card in message_vcard.
- Voice notes are message_type 2 with origin 1, in Media/WhatsApp Voice Notes/<year><week>/.
- A chat lists its messages by sort_id. A merged chat's sort_ids are handed out again in date
  order, reusing the values its own rows had plus the new rows' ids, so nothing outside the chat
  moves and every value stays below the next id WhatsApp gives out.
- A chat appears in the list only with its last-message pointers set; new chats also get their
  read pointers on the last message, so they don't show as unread.
- Every other column gets the value most of the phone's own similar rows have (when most agree),
  so columns this code doesn't know about still look like WhatsApp's own.

WhatsApp leaves its search index out of backups and rebuilds it after a restore (props fts_ready=0),
so moved messages become searchable as well.
"""
from __future__ import annotations

import base64
import hashlib
import mimetypes
import re
import sqlite3
import struct
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import vcard
from .exporter import APPLE_EPOCH
from .transfer import MediaCopy, MergeResult, TransferError

Progress = Callable[[float, str], None]
Fetch = Callable[[str], Optional[Path]]

# iPhone ZMESSAGETYPE -> Android message_type. Anything else (group notices, calls, polls...) is skipped.
IOS_TO_ANDROID = {0: 0, 1: 1, 2: 3, 3: 2, 4: 4, 5: 5, 7: 0, 8: 9, 11: 13, 14: 15, 15: 20}
IOS_LABEL = {6: "system notices", 10: "system notices"}
MEDIA = {1, 2, 3, 9, 13, 20}                   # Android types with a file
CHAT_SERVERS = {"s.whatsapp.net", "lid", "g.us"}
SENT, RECEIVED = 13, 0                         # message.status: read / received
LONG_MIN = -(2 ** 63)
SENTINELS = {-1, 0, 1, LONG_MIN}               # "none" markers WhatsApp keeps in *_row_id / *_sort_id columns
JID_TYPE = {"lid": 18, "s.whatsapp.net": 0, "g.us": 1}
# folder, file prefix, default extension; sent files go into a Sent/ subfolder like on the phone
FOLDERS = {1: ("WhatsApp Images", "IMG", ".jpg"), 3: ("WhatsApp Video", "VID", ".mp4"),
           13: ("WhatsApp Animated Gifs", "VID", ".mp4"), 20: ("WhatsApp Stickers", "STK", ".webp"),
           2: ("WhatsApp Audio", "AUD", ".m4a"), 9: ("WhatsApp Documents", "DOC", "")}
MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
        ".heic": "image/heic", ".mp4": "video/mp4", ".mov": "video/quicktime", ".3gp": "video/3gpp",
        ".opus": "audio/ogg; codecs=opus", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac",
        ".mp3": "audio/mpeg", ".amr": "audio/amr", ".wav": "audio/wav", ".pdf": "application/pdf",
        ".vcf": "text/x-vcard", ".txt": "text/plain", ".zip": "application/zip"}
FALLBACK_CHAT = {"hidden": 0, "archived": 0, "spam_detection": 1, "plaintext_disabled": 1, "vcard_ui_dismissed": 0,
                 "change_number_notified_message_row_id": 1, "last_important_message_row_id": 1,
                 "show_group_description": 0, "ephemeral_expiration": 0, "ephemeral_setting_timestamp": 0,
                 "ephemeral_disappearing_messages_initiator": 0, "unseen_missed_calls_count": 0,
                 "unseen_important_message_count": 0, "group_type": 0, "last_message_reaction_row_id": 0,
                 "last_seen_message_reaction_row_id": 0, "unseen_message_reaction_count": 0,
                 "unseen_comment_message_count": 0, "has_new_community_admin_dialog_been_acknowledged": 0,
                 "history_sync_progress": 0, "chat_lock": 0, "chat_encryption_state": 2, "limited_sharing": 0,
                 "limited_sharing_setting_timestamp": 0, "ephemeral_after_read_duration": 0, "business_chat_state": 0,
                 "last_sticker_annotation_sort_id": LONG_MIN}
POINTERS = [("last_message_row_id", "last_message_sort_id"), ("display_message_row_id", "display_message_sort_id"),
            ("last_read_message_row_id", "last_read_message_sort_id"),
            ("last_read_receipt_sent_message_row_id", "last_read_receipt_sent_message_sort_id")]


# ------------------------------------------------------------------ helpers
def image_size(path: Path) -> tuple[int, int]:
    """(width, height) of a JPEG or PNG, else (0, 0). Lets WhatsApp size the bubble before loading it."""
    try:
        with open(path, "rb") as f:
            head = f.read(26)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return struct.unpack(">II", head[16:24])
            if head[:2] != b"\xff\xd8":
                return 0, 0
            f.seek(2)
            while True:
                marker = f.read(2)
                if len(marker) < 2 or marker[0] != 0xFF:
                    return 0, 0
                if marker[1] in (0xD8, 0x01) or 0xD0 <= marker[1] <= 0xD7:
                    continue
                size = struct.unpack(">H", f.read(2))[0]
                if marker[1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">xHH", f.read(5))
                    return w, h
                f.seek(size - 2, 1)
    except (OSError, struct.error):
        return 0, 0


def file_hash(path: Path) -> str:
    """WhatsApp's file_hash: base64 of the file's SHA-256."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode()


def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name).strip(" .")
    return name[:120] or "document"


def _media_path(rel: Optional[str]) -> Optional[str]:
    """iPhone ZMEDIALOCALPATH ('Media/<jid>/a/b/x.jpg', sometimes with a leading folder) -> 'Media/...'."""
    if not rel:
        return None
    rel = rel.replace("\\", "/")
    at = rel.find("Media/")
    return rel[at:] if at != -1 else rel.lstrip("/")


class _Db:
    """Column-aware inserts into msgstore.db, plus "what do most of the phone's own rows say" defaults."""

    def __init__(self, conn: sqlite3.Connection):
        self.c = conn
        self.tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        need = {"message", "chat", "jid"}
        if not need <= self.tables:
            raise TransferError("This Android backup is from a very old WhatsApp version; update WhatsApp on the "
                                "Android phone, make a new backup, then try again.")
        self._cols: dict[str, list[str]] = {}
        for col in ("key_id", "sort_id", "chat_row_id", "from_me", "timestamp", "message_type"):
            if col not in self.cols("message"):
                raise TransferError(f"The Android backup's database has an unexpected layout (message.{col} is missing). "
                                    "Update WhatsApp on the Android phone, make a new backup, then try again.")

    def cols(self, table: str) -> list[str]:
        if table not in self._cols:
            self._cols[table] = [r[1] for r in self.c.execute(f"PRAGMA table_info('{table}')")] if table in self.tables else []
        return self._cols[table]

    def has(self, table: str, col: str = "") -> bool:
        return table in self.tables and (not col or col in self.cols(table))

    def insert(self, table: str, values: dict) -> int:
        row = {k: v for k, v in values.items() if k in self.cols(table)}
        keys = list(row)
        cur = self.c.execute(f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                             [row[k] for k in keys])
        return cur.lastrowid

    def update(self, table: str, where: str, args: tuple, values: dict) -> None:
        values = {k: v for k, v in values.items() if k in self.cols(table)}
        if values:
            self.c.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in values)} WHERE {where}", [*values.values(), *args])

    def typical(self, table: str, where: str = "1", args: tuple = ()) -> dict:
        """Per column, the value most of the matching rows share (only when at least half agree). Blobs, ids
        and free text are never copied: only numbers, NULL, and text that takes at most a few values. Fewer
        than 5 rows say nothing typical (one location message's coordinates aren't a default)."""
        if table not in self.tables:
            return {}
        total = self.c.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]
        out: dict = {}
        if total < 5:
            return out
        pk = {r[1] for r in self.c.execute(f"PRAGMA table_info('{table}')") if r[5]}
        for col in self.cols(table):
            if col in pk:
                continue
            v, kind, k = self.c.execute(f"SELECT {col}, typeof({col}), COUNT(*) n FROM {table} WHERE {where} "
                                        f"GROUP BY 1 ORDER BY n DESC LIMIT 1", args).fetchone()
            if k * 2 < total or kind == "blob":
                continue
            if kind == "text":
                distinct = self.c.execute(f"SELECT COUNT(DISTINCT {col}) FROM {table} WHERE {where}", args).fetchone()[0]
                if distinct > 3:
                    continue
            if (col.endswith("_row_id") or col.endswith("_sort_id")) and v not in SENTINELS and v is not None:
                continue
            out[col] = v
        return out


# ------------------------------------------------------------------ merge
class _Merger:
    def __init__(self, a: sqlite3.Connection, i: sqlite3.Connection, fetch: Fetch, include_media: bool,
                 taken: set[str], progress: Progress):
        self.db = _Db(a)
        self.a, self.i, self.fetch, self.include_media, self.progress = a, i, fetch, include_media, progress
        self.res = MergeResult()
        self.taken = {t.lower() for t in taken}
        if self.db.has("message_media", "file_path"):
            self.taken |= {r[0].lower() for r in a.execute("SELECT file_path FROM message_media WHERE file_path IS NOT NULL")}
        self.counters: Counter = Counter()
        self.icols = {t: {r[1] for r in i.execute(f"PRAGMA table_info('{t}')")}
                      for t in ("ZWACHATSESSION", "ZWAMESSAGE", "ZWAMEDIAITEM", "ZWAGROUPMEMBER", "ZWAGROUPINFO",
                                "ZWAPROFILEPUSHNAME")}
        db = self.db
        real = "last_message_row_id IS NOT NULL AND jid_row_id IN (SELECT _id FROM jid WHERE server {})"
        groups = db.typical("chat", real.format("='g.us'")) if db.has("chat", "last_message_row_id") else {}
        people = db.typical("chat", real.format("IN ('lid','s.whatsapp.net')")) if db.has("chat", "last_message_row_id") else {}
        self.chat_base = {True: {**FALLBACK_CHAT, **people, **groups}, False: {**FALLBACK_CHAT, **groups, **people}}
        self.msg_base = {me: db.typical("message", "message_type IN (0,1,2,3,9) AND from_me=?", (me,)) for me in (0, 1)}
        self.media_base = db.typical("message_media")
        self.loc_base = db.typical("message_location")
        self.member_base = db.typical("group_participant_user")
        self.jid_type = dict(JID_TYPE)
        for server in JID_TYPE:
            t = db.typical("jid", "server=? AND agent=0 AND device=0", (server,)).get("type")
            if isinstance(t, int):
                self.jid_type[server] = t
        # LID <-> phone number, as rows and as strings
        self.lid_to_phone: dict[str, str] = {}
        self.phone_to_lid: dict[str, str] = {}
        if db.has("jid_map", "lid_row_id"):
            for lid, phone in a.execute("SELECT l.raw_string, p.raw_string FROM jid_map m JOIN jid l ON l._id=m.lid_row_id "
                                        "JOIN jid p ON p._id=m.jid_row_id"):
                self.lid_to_phone[lid] = phone
                self.phone_to_lid[phone] = lid
        self.jid_rows: dict[str, int] = {}
        self.me_lid = None
        row = a.execute("SELECT _id FROM jid WHERE user='' AND server='lid_me'").fetchone()
        if row:
            self.me_lid = row[0]
        self.names: dict[str, str] = {}

    # ---- iPhone side
    def ic(self, alias: str, table: str, col: str, as_: str) -> str:
        return f"{alias}.{col} AS {as_}" if col in self.icols.get(table, ()) else f"NULL AS {as_}"

    def ios_messages(self, session: int):
        M, G, I = "ZWAMESSAGE", "ZWAGROUPMEMBER", "ZWAMEDIAITEM"
        joins = []
        if self.icols[G] and "ZGROUPMEMBER" in self.icols[M]:
            joins.append(f"LEFT JOIN {G} g ON g.Z_PK=m.ZGROUPMEMBER")
        if self.icols[I] and "ZMEDIAITEM" in self.icols[M]:
            joins.append(f"LEFT JOIN {I} mi ON mi.Z_PK=m.ZMEDIAITEM")
        g = (lambda c, a: self.ic("g", G, c, a)) if any(j.startswith(f"LEFT JOIN {G}") for j in joins) else (lambda c, a: f"NULL AS {a}")
        mi = (lambda c, a: self.ic("mi", I, c, a)) if any(j.startswith(f"LEFT JOIN {I}") for j in joins) else (lambda c, a: f"NULL AS {a}")
        sql = f"""SELECT m.Z_PK AS id, m.ZISFROMME AS me, m.ZMESSAGEDATE AS ts, m.ZMESSAGETYPE AS type, m.ZTEXT AS text,
                         {self.ic('m', M, 'ZSTANZAID', 'key')}, {self.ic('m', M, 'ZSTARRED', 'starred')},
                         {g('ZMEMBERJID', 'member')}, {mi('ZMEDIALOCALPATH', 'file')}, {mi('ZTITLE', 'title')},
                         {mi('ZMOVIEDURATION', 'duration')}, {mi('ZLATITUDE', 'lat')}, {mi('ZLONGITUDE', 'lon')},
                         {mi('ZVCARDNAME', 'vname')}, {mi('ZVCARDSTRING', 'vcard')}
                  FROM {M} m {' '.join(joins)} WHERE m.ZCHATSESSION=? ORDER BY m.ZMESSAGEDATE, m.Z_PK"""
        return self.i.execute(sql, (session,)).fetchall()

    # ---- Android side
    def jid_row(self, jid: str) -> int:
        if jid in self.jid_rows:
            return self.jid_rows[jid]
        user, _, server = jid.partition("@")
        row = self.a.execute("SELECT _id FROM jid WHERE raw_string=? ORDER BY (agent=0 AND device=0) DESC LIMIT 1", (jid,)).fetchone()
        if not row:
            row = self.a.execute("SELECT _id FROM jid WHERE user=? AND server=? AND IFNULL(agent,0)=0 AND IFNULL(device,0)=0 "
                                 "ORDER BY (type=?) DESC LIMIT 1", (user, server, self.jid_type.get(server, 0))).fetchone()
        rid = row[0] if row else self.db.insert("jid", {"user": user, "server": server, "agent": 0, "device": 0,
                                                       "type": self.jid_type.get(server, 0), "raw_string": jid})
        self.jid_rows[jid] = rid
        return rid

    def person(self, jid: Optional[str]) -> Optional[str]:
        """Android 2.26 refers to people by LID; use the LID for a phone number when the backup knows it."""
        if not jid:
            return None
        return self.phone_to_lid.get(jid, jid)

    def find_chat(self, jid: str) -> Optional[int]:
        for cand in dict.fromkeys(x for x in (jid, self.phone_to_lid.get(jid), self.lid_to_phone.get(jid)) if x):
            row = self.a.execute("SELECT c._id FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE j.raw_string=?", (cand,)).fetchone()
            if row:
                return row[0]
        return None

    def new_chat(self, jid: str, group: bool, subject: Optional[str], archived: bool, created: Optional[int],
                 members: list[str]) -> int:
        jrow = self.jid_row(jid)
        row = {**self.chat_base[group], "jid_row_id": jrow, "account_jid_row_id": jrow, "hidden": 0,
               "subject": subject if group else None, "created_timestamp": created, "archived": 1 if archived else 0,
               "unseen_earliest_message_received_time": 0, "unseen_message_count": 0, "unseen_row_count": 0,
               "unseen_missed_calls_count": 0, "unseen_important_message_count": 0, "unseen_message_reaction_count": 0,
               "unseen_comment_message_count": 0, "group_member_count": (len(members) + (1 if self.me_lid else 0)) if group else -1,
               "mod_tag": None, "gen": None}
        for rcol, scol in POINTERS:
            row[rcol] = row[scol] = None
        chat_id = self.db.insert("chat", row)
        if group and self.db.has("group_participant_user", "group_jid_row_id"):
            people = [self.jid_row(self.person(m)) for m in dict.fromkeys(members)]
            if self.me_lid:
                people.append(self.me_lid)
            for p in dict.fromkeys(people):
                self.db.insert("group_participant_user", {**self.member_base, "group_jid_row_id": jrow, "user_jid_row_id": p,
                                                          "rank": 0, "pending": 0, "label": None})
        return chat_id

    def media_rel(self, atype: int, me: bool, ts_ms: int, src: Path, title: Optional[str]) -> str:
        folder, prefix, default_ext = FOLDERS[atype]
        day = datetime.fromtimestamp(ts_ms / 1000)
        ext = src.suffix.lower() or default_ext
        ptt = atype == 2 and ext == ".opus"
        if ptt:
            folder, prefix = f"WhatsApp Voice Notes/{day:%Y}{day.isocalendar()[1]:02d}", "PTT"
        elif me and atype != 20:  # stickers share one folder
            folder += "/Sent"
        if atype == 9:
            name = _safe_name(title or src.name)
            if not Path(name).suffix and ext:
                name += ext
            stem, suf = Path(name).stem, Path(name).suffix
            rel, n = f"Media/{folder}/{name}", 1
            while rel.lower() in self.taken:
                rel, n = f"Media/{folder}/{stem} ({n}){suf}", n + 1
        else:
            while True:  # numbers from 9001 up, so files WhatsApp names later on the same day don't collide
                self.counters[(folder, day.date())] += 1
                rel = f"Media/{folder}/{prefix}-{day:%Y%m%d}-WA{9000 + self.counters[(folder, day.date())]:04d}{ext}"
                if rel.lower() not in self.taken:
                    break
        self.taken.add(rel.lower())
        return rel

    # ---- one chat
    def chat(self, s) -> None:
        jid = s["jid"]
        server = jid.partition("@")[2]
        rows = self.ios_messages(s["id"])
        if not rows:
            return
        if server not in CHAT_SERVERS:
            self.res.skipped["status updates, broadcasts and channels"] += len(rows)
            return
        importable = []
        for m in rows:
            t = m["type"]
            if t in IOS_TO_ANDROID and not (IOS_TO_ANDROID[t] == 0 and not (m["text"] or "").strip()):
                importable.append(m)
            else:
                self.res.skipped[IOS_LABEL.get(t, "other message types")] += 1
        if not importable:
            return
        group = server == "g.us"
        chat_id = self.find_chat(jid)
        first_ts = int((importable[0]["ts"] or 0) * 1000 + APPLE_EPOCH * 1000)
        if chat_id:
            self.res.chats_merged += 1
            target_jid = self.a.execute("SELECT j.raw_string FROM chat c JOIN jid j ON j._id=c.jid_row_id WHERE c._id=?",
                                        (chat_id,)).fetchone()[0]
        else:
            members = []
            created = first_ts
            if group:
                if self.icols["ZWAGROUPMEMBER"]:
                    active = "AND ZISACTIVE=1" if "ZISACTIVE" in self.icols["ZWAGROUPMEMBER"] else ""
                    members = [r[0] for r in self.i.execute(
                        f"SELECT ZMEMBERJID FROM ZWAGROUPMEMBER WHERE ZCHATSESSION=? AND ZMEMBERJID IS NOT NULL {active}", (s["id"],))]
                if {"ZCREATIONDATE", "ZCHATSESSION"} <= self.icols["ZWAGROUPINFO"]:
                    r = self.i.execute("SELECT ZCREATIONDATE FROM ZWAGROUPINFO WHERE ZCHATSESSION=? AND ZCREATIONDATE IS NOT NULL",
                                       (s["id"],)).fetchone()
                    if r:
                        created = int((r[0] + APPLE_EPOCH) * 1000)
            target_jid = jid
            chat_id = self.new_chat(jid, group, s["name"], bool(s["archived"]), created, members)
            self.res.chats_new += 1
            if not group and s["name"]:
                self.names.setdefault(self.person(jid), s["name"])
        have = {r[0] for r in self.a.execute("SELECT key_id FROM message WHERE chat_row_id=?", (chat_id,))}
        old_last = self.a.execute("SELECT last_message_row_id, last_read_message_row_id FROM chat WHERE _id=?",
                                  (chat_id,)).fetchone() if self.db.has("chat", "last_read_message_row_id") else None
        new_ids: list[int] = []

        for m in importable:
            ts = int(round(((m["ts"] or 0) + APPLE_EPOCH) * 1000))
            me = 1 if m["me"] else 0
            key = m["key"] or "WV" + hashlib.sha1(f"{target_jid}|{me}|{m['ts']}|{m['text']}".encode()).hexdigest()[:18].upper()
            if key in have:
                self.res.duplicates += 1
                continue
            have.add(key)
            atype = IOS_TO_ANDROID[m["type"]]
            sender = 0
            if group and not me and m["member"]:
                sender = self.jid_row(self.person(m["member"]))
            caption = (m["title"] or m["text"]) if atype in (1, 3, 13) else (m["text"] if atype == 9 else None)
            text = {0: m["text"], 4: m["vname"] or m["text"], 9: caption}.get(atype, caption if atype in (1, 3, 13) else None)
            src = None
            if atype in MEDIA:
                path = _media_path(m["file"])
                src = self.fetch(path) if (path and self.include_media) else None
                if src is None and self.include_media:
                    self.res.media_missing += 1
            ptt = atype == 2 and ((src.suffix.lower() if src else Path(m["file"] or "").suffix.lower()) == ".opus")
            mid = self.db.insert("message", {
                **self.msg_base[me], "chat_row_id": chat_id, "from_me": me, "key_id": key, "sender_jid_row_id": sender,
                "status": SENT if me else RECEIVED, "broadcast": 0, "recipient_count": 0, "participant_hash": None,
                "origination_flags": 0, "origin": 1 if ptt else 0, "timestamp": ts,
                "received_timestamp": 0 if me else ts, "receipt_server_timestamp": ts if me else -1,
                "message_type": atype, "text_data": text or None, "starred": 1 if m["starred"] else 0, "lookup_tables": 0,
                "message_add_on_flags": 0, "view_mode": 0, "sort_id": 0, "translated_text": None,
                "view_replies_thread_id": None, "server_sts": None})
            new_ids.append(mid)
            self.res.messages += 1

            if atype in MEDIA and self.db.has("message_media", "message_row_id"):
                item = {**self.media_base, "message_row_id": mid, "chat_row_id": chat_id, "transferred": 0, "file_path": None,
                        "file_size": 0, "file_length": 0, "media_duration": int(m["duration"] or 0),
                        "media_name": None, "media_caption": None, "message_url": None, "direct_path": None,
                        "media_key": None, "media_key_timestamp": 0, "enc_file_hash": None, "file_hash": None,
                        "e2ee_media_key": None, "media_job_uuid": None, "first_scan_sidecar": None, "first_scan_length": 0,
                        "partial_media_hash": None, "partial_media_enc_hash": None, "original_file_hash": None,
                        "width": 0, "height": 0, "thumbnail_height_width_ratio": 0.0, "face_x": 0, "face_y": 0,
                        "autotransfer_retry_enabled": 0, "is_offloaded": 0, "transcoded": 0, "first_viewed_timestamp": 0,
                        "accessibility_label": None, "emoji_tags": None, "metadata_url": None, "multicast_id": None,
                        "doodle_id": None, "sticker_flags": None, "raw_transcription_text": None, "qr_url": None,
                        "media_upload_handle": None, "dash_manifest_url": None, "motion_photo_presentation_offset_ms": None}
                ext = (src.suffix if src else Path(m["file"] or "").suffix).lower()
                item["mime_type"] = MIME.get(ext) or (mimetypes.guess_type("x" + ext)[0] if ext else None) or "application/octet-stream"
                if atype == 9:
                    item["media_name"] = _safe_name(m["title"] or (src.name if src else Path(m["file"] or "document").name))
                if src is not None:
                    rel = self.media_rel(atype, bool(me), ts, src, m["title"])
                    size = src.stat().st_size
                    item.update(transferred=1, file_path=rel, file_size=size, file_length=size, file_hash=file_hash(src))
                    if atype in (1, 20):
                        w, h = image_size(src)
                        item.update(width=w, height=h, thumbnail_height_width_ratio=(h / w) if w else 0.0)
                    self.res.media.append(MediaCopy(src, rel))
                self.db.insert("message_media", item)
            elif atype == 5 and self.db.has("message_location", "message_row_id"):
                self.db.insert("message_location", {**self.loc_base, "message_row_id": mid, "chat_row_id": chat_id,
                                                    "latitude": m["lat"], "longitude": m["lon"], "place_name": m["title"],
                                                    "place_address": None, "url": None})
            elif atype == 4 and m["vcard"] and self.db.has("message_vcard", "message_row_id"):
                self.db.insert("message_vcard", {"message_row_id": mid, "vcard": m["vcard"]})

        if new_ids:
            self.reorder(chat_id, set(new_ids), old_last)
            # WhatsApp keeps a hidden chat row per contact; one that now has messages must show in the list.
            if self.db.has("chat", "hidden"):
                self.a.execute("UPDATE chat SET hidden=0 WHERE _id=? AND hidden != 0", (chat_id,))

    def reorder(self, chat_id: int, new: set[int], old_last) -> None:
        """Date order for the chat's rows, using the sort_ids its old rows had plus the new rows' ids."""
        a = self.a
        rows = a.execute("SELECT _id, sort_id, timestamp, message_type FROM message WHERE chat_row_id=?", (chat_id,)).fetchall()
        old = sorted((r for r in rows if r[0] not in new), key=lambda r: (r[1], r[0]))
        add = sorted((r for r in rows if r[0] in new), key=lambda r: (r[2] or 0, r[0]))
        merged, i, j = [], 0, 0
        while i < len(old) or j < len(add):
            if j < len(add) and (i >= len(old) or (add[j][2] or 0) < (old[i][2] or 0)):
                merged.append(add[j])
                j += 1
            else:
                merged.append(old[i])
                i += 1
        pool = sorted([r[1] for r in old] + [r[0] for r in add])
        for k in range(1, len(pool)):
            pool[k] = max(pool[k], pool[k - 1] + 1)
        changes = [(pool[k], r[0]) for k, r in enumerate(merged) if r[1] != pool[k] or r[0] in new]
        a.executemany("UPDATE message SET sort_id=? WHERE _id=?", changes)
        sort_of = {r[0]: pool[k] for k, r in enumerate(merged)}
        last = merged[-1]
        display = next((r for r in reversed(merged) if r[3] != 7), last)
        db = self.db
        if old_last is None or old_last[0] not in sort_of or last[0] in new:
            values = {"last_message_row_id": last[0], "last_message_sort_id": sort_of[last[0]],
                      "display_message_row_id": display[0], "display_message_sort_id": sort_of[display[0]],
                      "sort_timestamp": last[2]}
            fully_read = old_last is None or old_last[0] is None or old_last[1] == old_last[0]
            if fully_read:
                values.update(last_read_message_row_id=last[0], last_read_message_sort_id=sort_of[last[0]],
                              last_read_receipt_sent_message_row_id=last[0],
                              last_read_receipt_sent_message_sort_id=sort_of[last[0]])
            db.update("chat", "_id=?", (chat_id,), values)
        # Keep every pointer's sort_id in step with the row it points at.
        present = [c for p in POINTERS for c in p if db.has("chat", c)]
        if present:
            got = dict(zip(present, a.execute(f"SELECT {', '.join(present)} FROM chat WHERE _id=?", (chat_id,)).fetchone()))
            fix = {s: sort_of[got[r]] for r, s in POINTERS if r in got and s in got and got[r] in sort_of}
            db.update("chat", "_id=?", (chat_id,), fix)
        for table, col in (("group_history_bundle_association", "message_sort_id"), ("embeddings_deletion_log", "sort_id")):
            if db.has(table, col) and db.has(table, "message_row_id"):
                a.execute(f"UPDATE {table} SET {col}=(SELECT sort_id FROM message WHERE _id={table}.message_row_id) "
                          f"WHERE message_row_id IN (SELECT _id FROM message WHERE chat_row_id=?)", (chat_id,))

    # ---- "only the iPhone chats"
    def clear_chats(self) -> None:
        """Leave out the Android phone's own person and group chats, with every row tied to them, so the backup
        holds only the chats added next. Called after __init__, so the defaults above were learned from the
        phone's own rows first. WhatsApp keeps no triggers or foreign keys in msgstore.db, so each table that
        points at a message or a chat is cleared here. Kept: WhatsApp's own setup (jid, jid_map, props,
        contacts' state), the empty chat rows it keeps for contacts, channels, status updates and the call list."""
        a, db = self.a, self.db
        a.execute("DROP TABLE IF EXISTS temp.wv_gone_chat")
        a.execute("DROP TABLE IF EXISTS temp.wv_gone_msg")
        a.execute("CREATE TEMP TABLE wv_gone_chat (id INTEGER PRIMARY KEY, jid INTEGER, grp INTEGER)")
        a.execute("CREATE TEMP TABLE wv_gone_msg (id INTEGER PRIMARY KEY)")
        # Left out: every chat in the list (not hidden, with messages or a last-message pointer) and every chat with
        # real messages. Kept: the hidden rows WhatsApp makes per contact, which hold at most its own notices
        # (type 7, e.g. "messages are end-to-end encrypted"); a real phone has hundreds of those.
        any_msg = "EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id)"
        real_msg = "EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id AND m.message_type != 7)"
        last = f"({any_msg} OR c.last_message_row_id > 1)" if db.has("chat", "last_message_row_id") else any_msg
        shown = f"(c.hidden = 0 AND {last})" if db.has("chat", "hidden") else last
        a.execute(f"""INSERT INTO wv_gone_chat SELECT c._id, c.jid_row_id, j.server='g.us' FROM chat c
                      JOIN jid j ON j._id=c.jid_row_id WHERE j.server IN ('s.whatsapp.net','lid','g.us')
                      AND ({shown} OR {real_msg})""")
        a.execute("INSERT INTO wv_gone_msg SELECT _id FROM message WHERE chat_row_id IN (SELECT id FROM wv_gone_chat)")
        self.res.chats_removed = a.execute("SELECT COUNT(*) FROM wv_gone_chat").fetchone()[0]
        self.res.messages_removed = a.execute("SELECT COUNT(*) FROM wv_gone_msg").fetchone()[0]
        virtual = {r[0] for r in a.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE 'CREATE VIRTUAL%'")}
        for t in sorted(db.tables - virtual - {"message", "chat", "sqlite_sequence"}):
            if t.startswith("sqlite_"):
                continue
            conds = [f"{c} IN (SELECT id FROM wv_gone_msg)" for c in db.cols(t) if c.endswith("message_row_id")]
            conds += [f"{c} IN (SELECT id FROM wv_gone_chat)" for c in db.cols(t) if c in ("chat_row_id", "recent_chat_row_id")]
            if t in ("group_participant_user", "group_past_participant_user", "group_notification_version"):
                conds.append("group_jid_row_id IN (SELECT jid FROM wv_gone_chat WHERE grp)")
            if conds:
                a.execute(f"DELETE FROM {t} WHERE {' OR '.join(conds)}")
        a.execute("DELETE FROM message WHERE _id IN (SELECT id FROM wv_gone_msg)")
        a.execute("DELETE FROM chat WHERE _id IN (SELECT id FROM wv_gone_chat)")
        # self.taken still holds the left-out chats' media names, so new files never reuse a name already on the phone.

    def push_names(self) -> None:
        if not self.db.has("lid_display_name", "lid_row_id"):
            return
        names = dict(self.names)
        if {"ZJID", "ZPUSHNAME"} <= self.icols["ZWAPROFILEPUSHNAME"]:
            for jid, name in self.i.execute("SELECT ZJID, ZPUSHNAME FROM ZWAPROFILEPUSHNAME WHERE ZPUSHNAME IS NOT NULL AND ZPUSHNAME != ''"):
                if jid:
                    names[self.person(jid)] = name  # a profile name beats an address-book name
        for jid, name in names.items():
            if not jid or not jid.endswith("@lid") or not name:
                continue
            row = self.a.execute("SELECT j._id FROM jid j WHERE j.raw_string=?", (jid,)).fetchone()
            if not row:
                continue  # only label people that are in these chats
            if not self.a.execute("SELECT 1 FROM lid_display_name WHERE lid_row_id=?", (row[0],)).fetchone():
                self.db.insert("lid_display_name", {"lid_row_id": row[0], "display_name": name, "username": None})

    def contact_cards(self) -> list[tuple[str, str]]:
        """The names the iPhone showed (its chats and group members), with phone numbers, for the Android
        phone's Contacts: WhatsApp on Android shows names only from there. LIDs use the number in jid_map."""
        pairs: list[tuple[Optional[str], Optional[str]]] = []
        cs = self.icols["ZWACHATSESSION"]
        if "ZPARTNERNAME" in cs:
            people = " AND ZSESSIONTYPE=0" if "ZSESSIONTYPE" in cs else ""
            for jid, name in self.i.execute(f"SELECT ZCONTACTJID, ZPARTNERNAME FROM ZWACHATSESSION WHERE ZCONTACTJID IS NOT NULL{people}"):
                pairs.append((self.lid_to_phone.get(jid, jid), name))
        if {"ZMEMBERJID", "ZCONTACTNAME"} <= self.icols["ZWAGROUPMEMBER"]:
            for jid, name in self.i.execute("SELECT ZMEMBERJID, ZCONTACTNAME FROM ZWAGROUPMEMBER WHERE ZMEMBERJID IS NOT NULL"):
                pairs.append((self.lid_to_phone.get(jid, jid), name))
        return vcard.contact_cards(pairs)


def merge(ios_db: Path, android_db: Path, fetch: Fetch, *, include_media: bool = True,
          taken: Optional[set[str]] = None, progress: Optional[Progress] = None, only_iphone: bool = False) -> MergeResult:
    """Add the iPhone chats in ios_db (ChatStorage.sqlite; a -wal next to it is read too) to android_db, a
    writable copy of the Android backup's msgstore.db. fetch('Media/...') returns the iPhone file on this PC,
    or None. taken: media paths (relative to the WhatsApp folder) already used, so new names never clash.
    Files to copy come back in result.media with their path relative to the WhatsApp folder.
    only_iphone: leave the Android backup's own chats out, so it ends up holding only the iPhone chats."""
    progress = progress or (lambda p, m: None)
    i = sqlite3.connect(ios_db)
    i.row_factory = sqlite3.Row
    i.text_factory = lambda b: b.decode("utf-8", errors="replace")
    a = sqlite3.connect(android_db)
    try:
        tables = {r[0] for r in i.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"ZWACHATSESSION", "ZWAMESSAGE"} <= tables:
            raise TransferError("The iPhone's WhatsApp database has an unexpected layout (ZWACHATSESSION / ZWAMESSAGE missing).")
        mg = _Merger(a, i, fetch, include_media, taken or set(), progress)
        if only_iphone:
            progress(0, "Leaving out the Android backup's own chats…")
            mg.clear_chats()
        cs = mg.icols["ZWACHATSESSION"]
        sessions = i.execute(f"""SELECT Z_PK AS id, ZCONTACTJID AS jid,
                                        {'ZPARTNERNAME' if 'ZPARTNERNAME' in cs else 'NULL'} AS name,
                                        {'ZARCHIVED' if 'ZARCHIVED' in cs else '0'} AS archived
                                 FROM ZWACHATSESSION WHERE ZCONTACTJID IS NOT NULL ORDER BY Z_PK""").fetchall()
        for n, s in enumerate(sessions, 1):
            progress(n / max(len(sessions), 1) * 100, f"Chat {n:,} of {len(sessions):,}")
            mg.chat(s)
        mg.push_names()
        mg.res.contacts = mg.contact_cards()
        a.commit()
        if only_iphone:
            a.execute("VACUUM")  # the left-out chats' rows don't linger in free pages of the new backup
        check = a.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise TransferError(f"The merged Android database failed its integrity check ({check}); nothing was saved.")
        return mg.res
    finally:
        a.close()
        i.close()
