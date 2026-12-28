"""Android WhatsApp chats -> the iPhone's WhatsApp database (ChatStorage.sqlite).

ChatStorage.sqlite is WhatsApp's Core Data store, so new rows follow Core Data's rules: Z_PK comes
from Z_PRIMARYKEY.Z_MAX for the entity (raised afterwards), Z_ENT is the entity number and Z_OPT
starts at 1. Only columns that exist in this phone's schema are written.

What the iPhone already has is kept: chats are merged by WhatsApp ID (phone number or LID, using
Android's jid_map to match one to the other), messages already present (same message ID) are not
added twice, and each chat's ZSORT order is renumbered by date so old Android messages appear
before newer iPhone ones.

Imported messages are written in WhatsApp's "finished" state (status 8, observed on both sent and
received messages of a real phone), so WhatsApp never treats them as waiting to be sent. Other
flag-like values are copied from the phone's own messages where it has any.
"""
from __future__ import annotations

import mimetypes
import sqlite3
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import vcard
from .exporter import APPLE_EPOCH, AndroidReader

Progress = Callable[[float, str], None]

# Android message_type -> iPhone ZMESSAGETYPE. Anything else (system notices, view-once, calls,
# polls, payments...) is skipped and counted.
ANDROID_TO_IOS = {0: 0, 1: 1, 2: 3, 3: 2, 4: 4, 5: 5, 9: 8, 13: 11, 15: 14, 20: 15}
ANDROID_LABEL = {7: "system notices", 42: "view-once media", 43: "view-once media", 90: "calls", 99: "polls"}
MEDIA_TYPES = {1, 2, 3, 9, 13, 20}            # Android types with a file
CHAT_SERVERS = {"s.whatsapp.net", "lid", "g.us"}
FINISHED = 8                                   # ZMESSAGESTATUS of delivered/read messages on a real iPhone
DEFAULT_FLAGS = {1: 16777280, 0: 16777216}     # most common ZFLAGS on a real iPhone (sent / received)
LEARNED = ("ZFLAGS", "ZGROUPEVENTTYPE", "ZSPOTLIGHTSTATUS", "ZENCRETRYCOUNT", "ZFILTEREDRECIPIENTCOUNT",
           "ZDATAITEMVERSION", "ZCHILDMESSAGESDELIVEREDCOUNT", "ZCHILDMESSAGESPLAYEDCOUNT", "ZCHILDMESSAGESREADCOUNT")
EXT_BY_MIME = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4",
               "audio/ogg": ".opus", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "application/pdf": ".pdf"}


class TransferError(RuntimeError):
    pass


@dataclass
class MediaCopy:
    src: Path
    rel: str  # "Media/<jid>/<x>/<y>/<uuid>.<ext>", relative to WhatsApp's Message folder


@dataclass
class MergeResult:
    chats_new: int = 0
    chats_merged: int = 0
    messages: int = 0
    duplicates: int = 0
    media_missing: int = 0
    skipped: Counter = field(default_factory=Counter)
    media: list[MediaCopy] = field(default_factory=list)
    # "Only the iPhone chats": the Android backup's own chats left out
    chats_removed: int = 0
    messages_removed: int = 0
    # [(name, digits)]: the names the old phone showed, for the new phone's Contacts (vcard.contact_cards)
    contacts: list = field(default_factory=list)

    def stats(self) -> dict:
        out = {"chatsNew": self.chats_new, "chatsMerged": self.chats_merged, "messages": self.messages,
               "duplicates": self.duplicates, "mediaFiles": len(self.media), "mediaMissing": self.media_missing,
               "skipped": dict(self.skipped)}
        if self.chats_removed or self.messages_removed:
            out.update(chatsRemoved=self.chats_removed, messagesRemoved=self.messages_removed)
        if self.contacts:
            out["contacts"] = vcard.people(self.contacts)
        return out


# ------------------------------------------------------------------ the iPhone side
class _Store:
    """Core Data-aware inserts into ChatStorage.sqlite."""

    TABLE = {"WAChatSession": "ZWACHATSESSION", "WAMessage": "ZWAMESSAGE", "WAMediaItem": "ZWAMEDIAITEM",
             "WAGroupMember": "ZWAGROUPMEMBER", "WAGroupInfo": "ZWAGROUPINFO", "WAProfilePushName": "ZWAPROFILEPUSHNAME"}

    def __init__(self, conn: sqlite3.Connection):
        self.c = conn
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        need = {"ZWACHATSESSION", "ZWAMESSAGE", "Z_PRIMARYKEY"}
        if not need <= tables:
            raise TransferError("The iPhone's WhatsApp database has an unexpected layout "
                                f"(missing {', '.join(sorted(need - tables))}).")
        self.cols = {t: {r[1] for r in conn.execute(f"PRAGMA table_info('{t}')")} for t in self.TABLE.values() if t in tables}
        self.ent: dict[str, int] = {}
        self.max: dict[str, int] = {}
        for ent, name, zmax in conn.execute("SELECT Z_ENT, Z_NAME, Z_MAX FROM Z_PRIMARYKEY"):
            table = self.TABLE.get(name)
            if table in self.cols:
                top = conn.execute(f"SELECT MAX(Z_PK) FROM {table}").fetchone()[0] or 0
                self.ent[name], self.max[name] = ent, max(zmax or 0, top)
        for name in ("WAChatSession", "WAMessage"):
            if name not in self.ent:
                raise TransferError(f"The iPhone's WhatsApp database has no {name} entity.")

    def can(self, entity: str) -> bool:
        return entity in self.ent

    def insert(self, entity: str, values: dict) -> int:
        table = self.TABLE[entity]
        self.max[entity] += 1
        pk = self.max[entity]
        row = {"Z_PK": pk, "Z_ENT": self.ent[entity], "Z_OPT": 1}
        row.update({k: v for k, v in values.items() if k in self.cols[table]})
        keys = list(row)
        self.c.execute(f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                       [row[k] for k in keys])
        return pk

    def update(self, table: str, pk: int, values: dict) -> None:
        values = {k: v for k, v in values.items() if k in self.cols[table]}
        if values:
            self.c.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in values)} WHERE Z_PK=?", [*values.values(), pk])

    def finish(self) -> None:
        for name, zmax in self.max.items():
            self.c.execute("UPDATE Z_PRIMARYKEY SET Z_MAX=? WHERE Z_NAME=?", (zmax, name))

    def learned_defaults(self) -> dict[int, dict]:
        """Most common flag-like values on the phone's own ordinary messages, per direction."""
        out = {0: {"ZFLAGS": DEFAULT_FLAGS[0]}, 1: {"ZFLAGS": DEFAULT_FLAGS[1]}}
        cols = [c for c in LEARNED if c in self.cols["ZWAMESSAGE"]]
        for me in (0, 1):
            for col in cols:
                row = self.c.execute(
                    f"SELECT {col}, COUNT(*) n FROM ZWAMESSAGE WHERE ZISFROMME=? AND ZMESSAGETYPE IN (0,1,2,3,8) "
                    f"GROUP BY {col} ORDER BY n DESC LIMIT 1", (me,)).fetchone()
                if row and row[0] is not None:
                    out[me][col] = row[0]
                else:
                    out[me].setdefault(col, 0)
        return out


# ------------------------------------------------------------------ the Android side
def _android_rows(a: sqlite3.Connection, cols: Callable[[str], set], chat_id: int):
    def c(alias, table, col, as_):
        return f"{alias}.{col} AS {as_}" if col in cols(table) else f"NULL AS {as_}"

    joins, extra = [], []
    if cols("message_media"):
        joins.append("LEFT JOIN message_media mm ON mm.message_row_id=m._id")
    extra += [c("mm", "message_media", x, y) for x, y in (("file_path", "file"), ("file_size", "size"), ("mime_type", "mime"),
              ("media_name", "name"), ("media_caption", "caption"), ("media_duration", "duration"))]
    if cols("message_location"):
        joins.append("LEFT JOIN message_location ml ON ml.message_row_id=m._id")
    extra += [c("ml", "message_location", x, y) for x, y in (("latitude", "lat"), ("longitude", "lon"), ("place_name", "place"))]
    if cols("message_vcard"):
        joins.append("LEFT JOIN message_vcard mv ON mv.message_row_id=m._id")
    extra.append(c("mv", "message_vcard", "vcard", "vcard"))
    sql = f"""SELECT m._id AS id, {c('m', 'message', 'key_id', 'key')}, m.from_me AS me, m.timestamp AS ts,
                     m.message_type AS type, m.text_data AS text, {c('m', 'message', 'starred', 'starred')},
                     sj.raw_string AS sender, {', '.join(extra)}
              FROM message m LEFT JOIN jid sj ON sj._id=m.sender_jid_row_id {' '.join(joins)}
              WHERE m.chat_row_id=? GROUP BY m._id ORDER BY m.timestamp, m._id"""
    return a.execute(sql, (chat_id,)).fetchall()


def _name(reader: AndroidReader, jid: Optional[str]) -> Optional[str]:
    """A real name for a WhatsApp ID (wa.db contacts, then profile names), never a made-up '+number'.
    Names can be stored under the phone number or the LID, so both are tried."""
    if not jid:
        return None
    if not hasattr(reader, "_lid_of"):
        reader._lid_of = {v: k for k, v in reader.lid.items()}
    keys = [k for k in (jid, reader.lid.get(jid), reader._lid_of.get(jid)) if k]
    for source in (reader.names, reader.push):
        for key in keys:
            if source.get(key):
                return source[key]
    return None


def _media_rel(session_jid: str, src: Path, mime: Optional[str]) -> str:
    ext = src.suffix.lower() or EXT_BY_MIME.get((mime or "").split(";")[0].strip()) or \
        mimetypes.guess_extension((mime or "").split(";")[0].strip() or "application/octet-stream") or ""
    u = str(uuid.uuid4()).upper()
    return f"Media/{session_jid}/{u[0]}/{u[1]}/{u}{ext}"


def _preview(m, itype: int) -> Optional[str]:
    if itype == 0:
        return m["text"]
    return m["caption"] or None


# ------------------------------------------------------------------ merge
def merge(android_db: Path, ios_db: Path, media_root: Optional[Path], *, contacts: Optional[Path] = None,
          include_media: bool = True, progress: Optional[Progress] = None) -> MergeResult:
    """Add the Android chats to ios_db (a writable copy of ChatStorage.sqlite). media_root is the
    folder that contains Android's Media/. Files to copy into the backup come back in result.media."""
    progress = progress or (lambda p, m: None)
    res = MergeResult()
    reader = AndroidReader(android_db, contacts)
    if not reader.modern:
        raise TransferError("This Android backup is from a very old WhatsApp version; update WhatsApp on the "
                            "Android phone, make a new backup, then try again.")
    a = reader.conn
    acols = reader.cols
    phone_of = dict(reader.lid)                       # lid -> phone jid
    lid_of = {v: k for k, v in phone_of.items()}      # phone jid -> lid

    i = sqlite3.connect(ios_db)
    i.row_factory = sqlite3.Row
    try:
        store = _Store(i)
        defaults = store.learned_defaults()
        sessions = {r["ZCONTACTJID"]: (r["Z_PK"], r["ZSESSIONTYPE"])
                    for r in i.execute("SELECT Z_PK, ZCONTACTJID, ZSESSIONTYPE FROM ZWACHATSESSION WHERE ZCONTACTJID IS NOT NULL")}
        chat_cols = acols("chat")
        chats = a.execute(f"""SELECT c._id AS id, j.raw_string AS jid, j.server AS server,
                                     {'c.subject' if 'subject' in chat_cols else 'NULL'} AS subject,
                                     {'c.archived' if 'archived' in chat_cols else '0'} AS archived
                              FROM chat c JOIN jid j ON j._id=c.jid_row_id ORDER BY c._id""").fetchall()
        pushnames: dict[str, str] = {}
        people: list[str] = []  # person chats moved, for the iPhone's Contacts afterwards
        for n, chat in enumerate(chats, 1):
            progress(n / max(len(chats), 1) * 100, f"Chat {n:,} of {len(chats):,}")
            rows = _android_rows(a, acols, chat["id"])
            if not rows:
                continue
            if chat["server"] not in CHAT_SERVERS:
                res.skipped["status updates and channels"] += len(rows)
                continue
            importable = []
            for m in rows:
                if m["type"] in ANDROID_TO_IOS and not (m["type"] == 0 and not m["text"]):
                    importable.append(m)
                else:
                    res.skipped[ANDROID_LABEL.get(m["type"], "other message types")] += 1
            if not importable:
                continue

            jid, group = chat["jid"], chat["server"] == "g.us"
            if not group:
                people.append(jid)
            found = next((sessions[j] for j in (jid, phone_of.get(jid), lid_of.get(jid)) if j and j in sessions), None)
            if found:
                spk = found[0]
                sjid = i.execute("SELECT ZCONTACTJID FROM ZWACHATSESSION WHERE Z_PK=?", (spk,)).fetchone()[0]
                group = group or found[1] == 1
                res.chats_merged += 1
            else:
                sjid = jid
                spk = store.insert("WAChatSession", {
                    "ZCONTACTJID": jid, "ZPARTNERNAME": chat["subject"] if group else _name(reader, jid),
                    "ZSESSIONTYPE": 1 if group else 0, "ZARCHIVED": 1 if chat["archived"] else 0, "ZHIDDEN": 0,
                    "ZREMOVED": 0, "ZUNREADCOUNT": 0, "ZFLAGS": 0, "ZSPOTLIGHTSTATUS": 0, "ZMESSAGECOUNTER": 0,
                    "ZIDENTITYVERIFICATIONEPOCH": 0, "ZIDENTITYVERIFICATIONSTATE": 0})
                sessions[jid] = (spk, 1 if group else 0)
                if group and store.can("WAGroupInfo"):
                    gi = store.insert("WAGroupInfo", {"ZCHATSESSION": spk, "ZSTATE": 0})
                    store.update("ZWACHATSESSION", spk, {"ZGROUPINFO": gi})
                res.chats_new += 1

            have = {r[0] for r in i.execute("SELECT ZSTANZAID FROM ZWAMESSAGE WHERE ZCHATSESSION=? AND ZSTANZAID IS NOT NULL", (spk,))}
            members = {r[1]: r[0] for r in i.execute("SELECT Z_PK, ZMEMBERJID FROM ZWAGROUPMEMBER WHERE ZCHATSESSION=?", (spk,))} \
                if group and store.can("WAGroupMember") else {}

            for m in importable:
                key = m["key"] or f"WAVAULT{m['id']:013d}"
                if key in have:
                    res.duplicates += 1
                    continue
                have.add(key)
                me = 1 if m["me"] else 0
                itype = ANDROID_TO_IOS[m["type"]]
                date = (m["ts"] or 0) / 1000 - APPLE_EPOCH
                member = None
                if group and not me and m["sender"] and store.can("WAGroupMember"):
                    member = members.get(m["sender"])
                    if member is None:
                        member = store.insert("WAGroupMember", {
                            "ZCHATSESSION": spk, "ZMEMBERJID": m["sender"], "ZCONTACTNAME": _name(reader, m["sender"]),
                            "ZISACTIVE": 1, "ZISADMIN": 0, "ZSENDERKEYSENT": 0})
                        members[m["sender"]] = member
                if m["sender"] and _name(reader, m["sender"]):
                    pushnames.setdefault(m["sender"], _name(reader, m["sender"]))
                caption = m["caption"] or (m["text"] if m["type"] in MEDIA_TYPES else None)
                text = m["text"] if itype in (0, 4) else (caption if itype == 8 else None)
                mpk = store.insert("WAMessage", {
                    **defaults[me], "ZCHATSESSION": spk, "ZISFROMME": me, "ZMESSAGEDATE": date, "ZSENTDATE": date,
                    "ZMESSAGETYPE": itype, "ZTEXT": text, "ZSTANZAID": key, "ZSTARRED": 1 if m["starred"] else 0,
                    "ZFROMJID": None if me else sjid, "ZTOJID": sjid if me else None, "ZGROUPMEMBER": member,
                    "ZMESSAGESTATUS": FINISHED, "ZMESSAGEERRORSTATUS": 0, "ZSORT": 0})
                res.messages += 1

                if (m["type"] in MEDIA_TYPES or itype in (4, 5)) and store.can("WAMediaItem"):
                    item = {"ZMESSAGE": mpk, "ZMEDIAORIGIN": 0, "ZFILESIZE": m["size"]}
                    if m["type"] in MEDIA_TYPES:
                        item["ZTITLE"] = m["name"] if itype == 8 and m["name"] else caption
                        if m["duration"] and itype in (2, 3):
                            item["ZMOVIEDURATION"] = int(m["duration"])
                        fp = (m["file"] or "").replace("\\", "/")
                        src = None
                        if fp and media_root:
                            at = fp.find("Media/")
                            src = media_root / (fp[at:] if at != -1 else fp.lstrip("/"))
                        if src is not None and src.is_file():
                            if include_media:
                                copy = MediaCopy(src, _media_rel(sjid, src, m["mime"]))
                                res.media.append(copy)
                                item["ZMEDIALOCALPATH"] = copy.rel
                                item["ZFILESIZE"] = src.stat().st_size
                        else:
                            res.media_missing += 1
                    elif itype == 5:
                        item.update(ZLATITUDE=m["lat"], ZLONGITUDE=m["lon"], ZTITLE=m["place"])
                    elif itype == 4:
                        item.update(ZVCARDSTRING=m["vcard"], ZVCARDNAME=m["text"])
                    store.update("ZWAMESSAGE", mpk, {"ZMEDIAITEM": store.insert("WAMediaItem", item)})

            # Renumber this chat's order by date and point the chat at its newest message.
            order = i.execute("SELECT Z_PK, ZMESSAGEDATE, ZMESSAGETYPE, ZTEXT, ZMEDIAITEM FROM ZWAMESSAGE WHERE ZCHATSESSION=? "
                              "ORDER BY ZMESSAGEDATE, Z_PK", (spk,)).fetchall()
            i.executemany("UPDATE ZWAMESSAGE SET ZSORT=? WHERE Z_PK=?", [(n + 1, r["Z_PK"]) for n, r in enumerate(order)])
            last = order[-1]
            preview = last["ZTEXT"]
            if preview is None and last["ZMEDIAITEM"] and store.can("WAMediaItem"):
                preview = (i.execute("SELECT ZTITLE FROM ZWAMEDIAITEM WHERE Z_PK=?", (last["ZMEDIAITEM"],)).fetchone() or [None])[0]
            store.update("ZWACHATSESSION", spk, {"ZMESSAGECOUNTER": len(order), "ZLASTMESSAGE": last["Z_PK"],
                                                 "ZLASTMESSAGEDATE": last["ZMESSAGEDATE"], "ZLASTMESSAGETEXT": preview})

        if store.can("WAProfilePushName") and pushnames:
            known = {r[0] for r in i.execute("SELECT ZJID FROM ZWAPROFILEPUSHNAME")}
            for j, name in pushnames.items():
                if j not in known:
                    store.insert("WAProfilePushName", {"ZJID": j, "ZPUSHNAME": name})
        # WhatsApp on the iPhone shows names only from its Contacts: the Android side's names (its contacts,
        # else the name people set on WhatsApp) with phone numbers, as a .vcf to import there.
        res.contacts = vcard.contact_cards((phone_of.get(j, j), _name(reader, j)) for j in [*people, *pushnames])
        store.finish()
        i.commit()
        check = i.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise TransferError(f"The merged iPhone database failed its integrity check ({check}); nothing was changed on the phone.")
        i.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        i.close()
        reader.conn.close()
    return res
