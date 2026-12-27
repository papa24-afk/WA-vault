"""Decrypted WhatsApp database -> fully offline HTML archive.

Readers
  AndroidReader  msgstore.db (modern `message` schema, legacy `messages` fallback)
  IosReader      ChatStorage.sqlite (Core Data Z* tables)
Both yield the same normalized message dicts, so one renderer serves both.

Engines
  builtin        WA-Vault viewer: index.html with chat list + live chat pane.
  chat-exporter  KnugiHK/WhatsApp-Chat-Exporter in-process (Android or iOS mode),
                 wrapped in the same index.html shell. Falls back to builtin on failure.
"""
from __future__ import annotations

import contextlib
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import zlib
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional
from urllib.parse import quote

from . import protocol

Progress = Callable[[float, str], None]
URL_RE = re.compile(r"(https?://[^\s<]+)")
APPLE_EPOCH = 978307200

ANDROID_KIND = {0: "text", 1: "image", 2: "audio", 3: "video", 4: "contact", 5: "location", 7: "system",
                9: "document", 13: "gif", 15: "deleted", 20: "sticker", 42: "viewonce", 43: "viewonce"}
IOS_KIND = {0: "text", 1: "image", 2: "video", 3: "audio", 4: "contact", 5: "location", 6: "system",
            7: "text", 8: "document", 10: "system", 11: "gif", 14: "deleted", 15: "sticker"}
MEDIA_KINDS = {"image", "video", "audio", "document", "gif", "sticker"}


# ======================================================================= readers
class _Reader:
    platform = "?"
    hidden_chats = 0  # chats with nothing but system notices (not exported)

    def __init__(self, path: Path):
        self.conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        self.conn.text_factory = lambda b: b.decode("utf-8", errors="replace")
        self.tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self._cols: dict[str, set[str]] = {}
        self.book = None  # vcard.PhoneBook from a user-supplied .vcf
        self.book_hits: set[str] = set()

    def from_book(self, jid: Optional[str]) -> Optional[str]:
        name = self.book.lookup(jid) if self.book else None
        if name:
            self.book_hits.add(jid)
        return name

    def cols(self, table: str) -> set[str]:
        if table not in self._cols:
            self._cols[table] = {r[1] for r in self.conn.execute(f"PRAGMA table_info('{table}')")} if table in self.tables else set()
        return self._cols[table]

    def c(self, alias: str, table: str, col: str, as_: str) -> str:
        return f"{alias}.{col} AS {as_}" if col in self.cols(table) else f"NULL AS {as_}"

    def display(self, jid: Optional[str]) -> str:
        if not jid:
            return "Unknown"
        name = self.from_book(jid)
        if name:
            return name
        user, _, server = jid.partition("@")
        if server == "s.whatsapp.net":
            return "+" + user
        if server == "status" or user == "status":
            return "Status updates"
        return user or jid


class AndroidReader(_Reader):
    platform = "android"

    def __init__(self, path: Path, contacts: Optional[Path] = None):
        super().__init__(path)
        self.names = load_contacts(contacts)
        self.modern = {"message", "chat", "jid"} <= self.tables
        if not self.modern and "messages" not in self.tables:
            raise RuntimeError("Unrecognised Android database: no 'message' or 'messages' table.")
        self.lid: dict[str, str] = {}
        if "jid_map" in self.tables and {"lid_row_id", "jid_row_id"} <= self.cols("jid_map"):
            self.lid = {r[0]: r[1] for r in self.conn.execute(
                "SELECT l.raw_string, j.raw_string FROM jid_map m JOIN jid l ON l._id=m.lid_row_id JOIN jid j ON j._id=m.jid_row_id")}
        self.push = self._load_profile_names() if self.modern else {}

    def _load_profile_names(self) -> dict[str, str]:
        """WhatsApp 2.26+: names people set on their own profile (lid_display_name), plus names
        captured in @mentions. Address-book names aren't in the backup, so these are the best source."""
        names: dict[str, str] = {}
        for table in ("message_mentions", "message_quoted_mentions"):
            if {"jid_row_id", "display_name"} <= self.cols(table):
                for raw, name in self.conn.execute(
                        f"SELECT j.raw_string, t.display_name FROM {table} t JOIN jid j ON j._id=t.jid_row_id "
                        "WHERE t.display_name IS NOT NULL AND t.display_name != ''"):
                    names.setdefault(raw, name)
        if {"lid_row_id", "display_name"} <= self.cols("lid_display_name"):
            uname = "l.username" if "username" in self.cols("lid_display_name") else "NULL"
            for raw, name, user in self.conn.execute(
                    f"SELECT j.raw_string, l.display_name, {uname} FROM lid_display_name l JOIN jid j ON j._id=l.lid_row_id"):
                best = name or (f"@{user}" if user else None)
                if best:
                    names[raw] = best  # profile name beats a mention snapshot
        return names

    def display(self, jid):  # wa.db contacts > your .vcf > profile names > mapped phone number
        if not jid:
            return "Unknown"
        phone = self.lid.get(jid, jid)
        for key in (jid, phone):
            name = self.names.get(key)
            if name:
                return name
        name = self.from_book(phone)
        if name:
            return name
        for key in (jid, phone):
            name = self.push.get(key)
            if name:
                return name
        return super().display(phone)

    def chats(self) -> list[dict]:
        if self.modern:
            channel = ("(SELECT n.name FROM newsletter n WHERE n.chat_row_id=c._id LIMIT 1)"
                       if {"chat_row_id", "name"} <= self.cols("newsletter") else "NULL")
            # Chats holding only system notices (e.g. the 2.26 "privacy ID" threads) are hidden.
            rows = self.conn.execute(f"""
              SELECT * FROM (SELECT c._id AS id, j.raw_string AS jid,
                 COALESCE({self.c('c', 'chat', 'subject', 'subject').split(' AS ')[0]}, {channel}) AS subject,
                 (SELECT COUNT(*) FROM message m WHERE m.chat_row_id=c._id AND m.message_type != 7) AS count,
                 (SELECT MAX(m.timestamp) FROM message m WHERE m.chat_row_id=c._id) AS last
               FROM chat c JOIN jid j ON j._id=c.jid_row_id) WHERE count > 0 ORDER BY last DESC""")
            self.hidden_chats = self.conn.execute(
                "SELECT COUNT(*) FROM chat c WHERE EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id) "
                "AND NOT EXISTS (SELECT 1 FROM message m WHERE m.chat_row_id=c._id AND m.message_type != 7)"
            ).fetchone()[0]
        else:
            rows = self.conn.execute("""SELECT key_remote_jid AS id, key_remote_jid AS jid, NULL AS subject,
                 COUNT(*) AS count, MAX(timestamp) AS last FROM messages GROUP BY key_remote_jid ORDER BY last DESC""")
        out = []
        for r in rows:
            jid = r["jid"] or ""
            out.append({"id": r["id"], "jid": jid, "name": r["subject"] or self.display(jid),
                        "isGroup": jid.endswith("@g.us"), "isChannel": jid.endswith("@newsletter"),
                        "count": r["count"], "last": r["last"]})
        return out

    def messages(self, chat_id) -> Iterator[dict]:
        if not self.modern:
            sql = f"""SELECT _id AS id, key_from_me AS me, timestamp AS ts, data AS text, media_wa_type AS type,
                        remote_resource AS sender, {self.c('messages', 'messages', 'media_caption', 'caption')},
                        {self.c('messages', 'messages', 'media_mime_type', 'mime')},
                        {self.c('messages', 'messages', 'media_name', 'name')}, NULL AS file, NULL AS size,
                        NULL AS quoted, latitude AS lat, longitude AS lon, NULL AS place
                      FROM messages WHERE key_remote_jid=? ORDER BY timestamp, _id"""
            sql = sql.replace("latitude AS lat, longitude AS lon", "NULL AS lat, NULL AS lon") if "latitude" not in self.cols("messages") else sql
        else:
            joins, extra = [], []
            if "message_media" in self.tables:
                joins.append("LEFT JOIN message_media mm ON mm.message_row_id=m._id")
                extra += [self.c("mm", "message_media", "file_path", "file"), self.c("mm", "message_media", "mime_type", "mime"),
                          self.c("mm", "message_media", "media_name", "name"), self.c("mm", "message_media", "file_size", "size"),
                          self.c("mm", "message_media", "media_caption", "caption")]
            else:
                extra += ["NULL AS file", "NULL AS mime", "NULL AS name", "NULL AS size", "NULL AS caption"]
            if "message_quoted" in self.tables and "text_data" in self.cols("message_quoted"):
                joins.append("LEFT JOIN message_quoted mq ON mq.message_row_id=m._id")
                extra.append("mq.text_data AS quoted")
            else:
                extra.append("NULL AS quoted")
            if "message_location" in self.tables:
                joins.append("LEFT JOIN message_location ml ON ml.message_row_id=m._id")
                extra += [self.c("ml", "message_location", "latitude", "lat"), self.c("ml", "message_location", "longitude", "lon"),
                          self.c("ml", "message_location", "place_name", "place")]
            else:
                extra += ["NULL AS lat", "NULL AS lon", "NULL AS place"]
            sql = f"""SELECT m._id AS id, m.from_me AS me, m.timestamp AS ts, m.text_data AS text, m.message_type AS type,
                        sj.raw_string AS sender, {', '.join(extra)}
                      FROM message m LEFT JOIN jid sj ON sj._id=m.sender_jid_row_id {' '.join(joins)}
                      WHERE m.chat_row_id=? GROUP BY m._id ORDER BY m.timestamp, m._id"""
        for r in self.conn.execute(sql, (chat_id,)):
            kind = ANDROID_KIND.get(r["type"] or 0, "text")
            if kind == "text" and r["file"]:
                kind = "document"
            text = r["text"] or ""
            yield {
                "id": r["id"], "me": bool(r["me"]), "ts": r["ts"] or 0, "kind": kind,
                "text": "" if kind in MEDIA_KINDS else text,
                "caption": r["caption"] or (text if kind in MEDIA_KINDS else ""),
                "sender": self.display(r["sender"]) if r["sender"] else None,
                "file": r["file"], "mime": r["mime"], "name": r["name"], "size": r["size"],
                "quoted": r["quoted"], "lat": r["lat"], "lon": r["lon"], "place": r["place"],
            }


class IosReader(_Reader):
    platform = "ios"

    def __init__(self, path: Path):
        super().__init__(path)
        if not {"ZWAMESSAGE", "ZWACHATSESSION"} <= self.tables:
            raise RuntimeError("Unrecognised iOS database: ZWAMESSAGE / ZWACHATSESSION missing.")

    @staticmethod
    def _ms(apple_secs) -> int:
        return int(((apple_secs or 0) + APPLE_EPOCH) * 1000)

    def chats(self) -> list[dict]:
        rows = self.conn.execute(f"""
          SELECT * FROM (SELECT c.Z_PK AS id, c.ZCONTACTJID AS jid,
              {self.c('c', 'ZWACHATSESSION', 'ZPARTNERNAME', 'name')},
              (SELECT COUNT(*) FROM ZWAMESSAGE m WHERE m.ZCHATSESSION=c.Z_PK) AS count,
              (SELECT MAX(m.ZMESSAGEDATE) FROM ZWAMESSAGE m WHERE m.ZCHATSESSION=c.Z_PK) AS last
           FROM ZWACHATSESSION c) WHERE count > 0 ORDER BY last DESC""")
        return [{"id": r["id"], "jid": r["jid"] or "", "name": r["name"] or self.display(r["jid"]),
                 "isGroup": (r["jid"] or "").endswith("@g.us"), "count": r["count"], "last": self._ms(r["last"])}
                for r in rows]

    def messages(self, chat_id) -> Iterator[dict]:
        T, M, G = "ZWAMESSAGE", "ZWAMEDIAITEM", "ZWAGROUPMEMBER"
        has_media, has_group = M in self.tables, G in self.tables
        sql = f"""SELECT m.Z_PK AS id, m.ZISFROMME AS me, m.ZMESSAGEDATE AS ts, m.ZMESSAGETYPE AS type, m.ZTEXT AS text,
                    {self.c('m', T, 'ZFROMJID', 'fromjid')},
                    {self.c('g', G, 'ZCONTACTNAME', 'gname') if has_group else 'NULL AS gname'},
                    {self.c('g', G, 'ZMEMBERJID', 'gjid') if has_group else 'NULL AS gjid'},
                    {self.c('mi', M, 'ZMEDIALOCALPATH', 'file') if has_media else 'NULL AS file'},
                    {self.c('mi', M, 'ZTITLE', 'title') if has_media else 'NULL AS title'},
                    {self.c('mi', M, 'ZFILESIZE', 'size') if has_media else 'NULL AS size'},
                    {self.c('mi', M, 'ZLATITUDE', 'lat') if has_media else 'NULL AS lat'},
                    {self.c('mi', M, 'ZLONGITUDE', 'lon') if has_media else 'NULL AS lon'}
                  FROM ZWAMESSAGE m
                  {f'LEFT JOIN {G} g ON g.Z_PK=m.ZGROUPMEMBER' if has_group and 'ZGROUPMEMBER' in self.cols(T) else ''}
                  {f'LEFT JOIN {M} mi ON mi.Z_PK=m.ZMEDIAITEM' if has_media and 'ZMEDIAITEM' in self.cols(T) else ''}
                  WHERE m.ZCHATSESSION=? ORDER BY m.ZMESSAGEDATE, m.Z_PK"""
        if not (has_group and "ZGROUPMEMBER" in self.cols(T)):
            sql = re.sub(r"g\.Z\w+ AS (gname|gjid)", r"NULL AS \1", sql)
        if not (has_media and "ZMEDIAITEM" in self.cols(T)):
            sql = re.sub(r"mi\.Z\w+ AS (\w+)", r"NULL AS \1", sql)
        for r in self.conn.execute(sql, (chat_id,)):
            kind = IOS_KIND.get(r["type"] or 0, "text")
            text = r["text"] or ""
            file = r["file"]
            yield {
                "id": r["id"], "me": bool(r["me"]), "ts": self._ms(r["ts"]), "kind": kind,
                "text": "" if kind in MEDIA_KINDS else text,
                "caption": (r["title"] or text) if kind in MEDIA_KINDS else "",
                "sender": r["gname"] or (self.display(r["gjid"]) if r["gjid"] else None),
                "file": file, "mime": None, "name": Path(file).name if file else None, "size": r["size"],
                "quoted": None, "lat": r["lat"] if kind == "location" else None,
                "lon": r["lon"] if kind == "location" else None, "place": r["title"] if kind == "location" else None,
            }


def load_contacts(path: Optional[Path]) -> dict[str, str]:
    """jid -> best display name from a decrypted wa.db (wa_contacts table)."""
    if not path or not Path(path).is_file():
        return {}
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        cols = {r[1] for r in con.execute("PRAGMA table_info('wa_contacts')")}
        pick = [c for c in ("display_name", "wa_name", "given_name") if c in cols]
        if "jid" not in cols or not pick:
            return {}
        names = {}
        for row in con.execute(f"SELECT jid, {', '.join(pick)} FROM wa_contacts"):
            name = next((v for v in row[1:] if v), None)
            if row[0] and name:
                names[row[0]] = name
        con.close()
        return names
    except sqlite3.Error:
        return {}


def address_book(path: Optional[Path]) -> dict[str, str]:
    """jid -> the name saved in the phone's Contacts (wa.db display/given name; not people's own profile names)."""
    if not path or not Path(path).is_file():
        return {}
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info('wa_contacts')")}
            pick = [c for c in ("display_name", "given_name") if c in cols]
            if "jid" not in cols or not pick:
                return {}
            return {row[0]: next(v for v in row[1:] if v) for row in con.execute(f"SELECT jid, {', '.join(pick)} FROM wa_contacts")
                    if row[0] and any(row[1:])}
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def lid_map(db_path: Path) -> dict[str, str]:
    """LID -> phone-number jid from a WhatsApp 2.26+ msgstore.db (empty for older layouts)."""
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            return dict(con.execute("SELECT l.raw_string, p.raw_string FROM jid_map m JOIN jid l ON l._id=m.lid_row_id "
                                    "JOIN jid p ON p._id=m.jid_row_id"))
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def open_reader(db_path: Path, contacts: Optional[Path] = None, book=None):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    reader = IosReader(db_path) if "ZWAMESSAGE" in tables else AndroidReader(db_path, contacts)
    reader.book = book
    return reader


# ======================================================================= helpers
def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def linkify(s: str) -> str:
    return URL_RE.sub(r'<a href="\1" target="_blank" rel="noreferrer">\1</a>', esc(s))


def fmt_ts(ms, fmt="%H:%M") -> str:
    try:
        return datetime.fromtimestamp((ms or 0) / 1000).strftime(fmt)
    except (OSError, ValueError, OverflowError):
        return ""


def human_size(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


AVATAR_COLORS = ["#25a35a", "#2f80ed", "#9b51e0", "#d9467b", "#e0783a", "#c9a227", "#1fa2a6", "#d14b4b"]


def avatar(name: str, jid: str) -> tuple[str, str]:
    words = re.findall(r"[^\W_]+", name, re.UNICODE)
    initials = ("".join(w[0] for w in words[:2]) or "#").upper()
    return initials, AVATAR_COLORS[zlib.crc32((jid or name).encode()) % len(AVATAR_COLORS)]


class MediaResolver:
    """DB media paths -> links relative to chats/. `root` is the folder that contains Media/."""

    def __init__(self, root: Optional[Path], chats_dir: Path):
        self.root, self.chats_dir = root, chats_dir

    def resolve(self, file_path: Optional[str]) -> tuple[Optional[str], bool]:
        if not file_path or not self.root:
            return None, False
        fp = file_path.replace("\\", "/")
        i = fp.find("Media/")
        local = self.root / (fp[i:] if i != -1 else fp.lstrip("/"))
        try:
            href = quote(Path(os.path.relpath(local, self.chats_dir)).as_posix(), safe="/.-_~")
        except ValueError:  # other drive
            href = local.resolve().as_uri()
        return href, local.is_file()


# ======================================================================= viewer CSS/JS
FONT = '-apple-system,"Segoe UI Variable Text","Segoe UI",Inter,system-ui,sans-serif'

CHAT_CSS = f"""
:root{{--bg:#0b0d10;--bar:rgba(16,19,23,.86);--line:rgba(255,255,255,.07);--text:#e9edef;--muted:#8a949e;
--them:#1b2027;--me:#11402b;--accent:#2fd27a;--link:#5ee39a}}
*{{box-sizing:border-box}}html,body{{margin:0;background:var(--bg);color:var(--text);font:14.2px/1.42 {FONT};
-webkit-font-smoothing:antialiased}}a{{color:var(--link);text-decoration:none}}a:hover{{text-decoration:underline}}
header{{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:12px;padding:10px 18px;height:62px;
background:var(--bar);backdrop-filter:saturate(1.4) blur(18px);border-bottom:1px solid var(--line)}}
.av{{width:38px;height:38px;border-radius:50%;display:grid;place-items:center;font-weight:600;font-size:14px;color:#fff;flex:none}}
.ti{{min-width:0;flex:1}}.ti b{{display:block;font-size:15px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.ti span{{font-size:12px;color:var(--muted)}}
.back{{display:none;color:var(--muted);font-size:22px;padding:0 6px 0 0;cursor:pointer;background:none;border:0}}
.search{{background:rgba(255,255,255,.05);border:1px solid var(--line);color:var(--text);border-radius:9px;padding:7px 11px;
width:220px;outline:none;font:inherit;font-size:13px}}.search:focus{{border-color:rgba(47,210,122,.5)}}
main{{max-width:880px;margin:0 auto;padding:14px 22px 70px}}
.day{{position:sticky;top:72px;z-index:2;text-align:center;margin:14px 0 8px;pointer-events:none}}
.day span{{background:rgba(27,32,39,.92);backdrop-filter:blur(8px);color:var(--muted);font-size:11.5px;padding:4px 11px;border-radius:7px;
border:1px solid var(--line)}}
.m{{display:flex;margin:2px 0}}.m.me{{justify-content:flex-end}}.m.grp{{margin-top:8px}}
.b{{position:relative;max-width:min(78%,560px);padding:6px 9px 5px;border-radius:10px;background:var(--them);
white-space:pre-wrap;overflow-wrap:anywhere;box-shadow:0 1px .5px rgba(0,0,0,.3)}}
.me .b{{background:var(--me)}}.grp .b{{border-top-left-radius:3px}}.me.grp .b{{border-top-left-radius:10px;border-top-right-radius:3px}}
.who{{font-size:12.5px;font-weight:600;margin-bottom:1px}}
.t{{float:right;font-size:10.8px;color:rgba(233,237,239,.55);margin:6px 0 -3px 10px;white-space:nowrap}}
.me .t i{{color:#53bdeb;font-style:normal}}
.sys{{text-align:center;margin:8px 0}}.sys span{{display:inline-block;background:rgba(27,32,39,.9);color:var(--muted);font-size:12px;
padding:5px 11px;border-radius:8px;max-width:80%}}
.md{{margin:-2px -5px 4px;border-radius:7px;overflow:hidden}}.md img,.md video{{display:block;max-width:100%;max-height:380px;
border-radius:7px}}.md audio{{width:290px;max-width:100%;height:40px;margin:2px 0}}
.doc{{display:flex;gap:10px;align-items:center;background:rgba(0,0,0,.18);padding:9px 11px;border-radius:8px;margin-bottom:3px;color:var(--text)}}
.doc small{{display:block;color:var(--muted);font-size:11.5px}}.miss{{color:var(--muted);font-style:italic;font-size:13px}}
.q{{border-left:3px solid var(--accent);background:rgba(0,0,0,.2);padding:4px 8px;border-radius:5px;color:var(--muted);
font-size:12.5px;margin:1px -3px 5px;max-height:4.4em;overflow:hidden}}.del{{color:var(--muted);font-style:italic}}.loc{{font-family:Consolas,monospace;font-size:12px;color:var(--muted)}}
.hide{{display:none!important}}.empty{{text-align:center;color:var(--muted);margin-top:40px}}
@media (max-width:760px){{.back{{display:block}}.search{{width:130px}}main{{padding:10px 10px 60px}}.b{{max-width:88%}}}}
"""

CHAT_JS = """<script>
const q=document.getElementById('q'),ms=[...document.querySelectorAll('[data-s]')];
q.addEventListener('input',()=>{const t=q.value.trim().toLowerCase();let n=0;ms.forEach(e=>{const h=t&&!e.dataset.s.includes(t);
e.classList.toggle('hide',h);if(!h)n++});document.querySelectorAll('.day').forEach(d=>d.classList.toggle('hide',!!t));
document.getElementById('none').classList.toggle('hide',!t||n>0)});
document.querySelectorAll('.md img').forEach(i=>i.addEventListener('error',()=>{const d=document.createElement('div');
d.className='miss';d.textContent='Image unavailable';(i.closest('a')||i).replaceWith(d)}));
document.getElementById('back').addEventListener('click',()=>{if(parent!==window)parent.postMessage('wa-back','*');else location.href='../index.html'});
if(location.hash!=='#top')window.scrollTo(0,document.body.scrollHeight);
</script>"""

INDEX_CSS = f"""
:root{{--bg:#0b0d10;--side:#111418;--hover:rgba(255,255,255,.045);--sel:rgba(47,210,122,.12);--line:rgba(255,255,255,.07);
--text:#e9edef;--muted:#8a949e;--accent:#2fd27a}}
[hidden]{{display:none!important}}*{{box-sizing:border-box}}html,body{{margin:0;height:100%;background:var(--bg);color:var(--text);font:14px/1.4 {FONT};
-webkit-font-smoothing:antialiased;overflow:hidden}}
.app{{display:grid;grid-template-columns:minmax(300px,380px) 1fr;height:100%}}
aside{{background:var(--side);border-right:1px solid var(--line);display:flex;flex-direction:column;min-height:0}}
.top{{padding:18px 16px 12px}}.brand{{display:flex;align-items:center;gap:10px}}.brand b{{font-size:17px;letter-spacing:-.01em}}
.pill{{margin-left:auto;font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--accent);
border:1px solid rgba(47,210,122,.3);border-radius:99px;padding:2px 8px}}
.meta{{color:var(--muted);font-size:12px;margin:6px 0 12px}}
.search{{width:100%;background:rgba(255,255,255,.05);border:1px solid var(--line);color:var(--text);border-radius:10px;
padding:9px 12px;font:inherit;font-size:13.5px;outline:none}}.search:focus{{border-color:rgba(47,210,122,.5)}}
.stats{{display:flex;gap:14px;color:var(--muted);font-size:11.5px;margin-top:10px}}.stats b{{color:var(--text);font-weight:600}}
.list{{overflow-y:auto;flex:1;padding:4px 8px 12px}}
.row{{display:flex;align-items:center;gap:12px;padding:10px;border-radius:10px;color:var(--text);text-decoration:none;cursor:pointer}}
.row:hover{{background:var(--hover)}}.row.on{{background:var(--sel)}}
.av{{width:44px;height:44px;border-radius:50%;display:grid;place-items:center;font-weight:600;color:#fff;flex:none;font-size:15px}}
.ri{{min-width:0;flex:1}}.l1{{display:flex;justify-content:space-between;gap:8px}}.l1 b{{font-weight:600;font-size:14.5px;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.l1 span{{color:var(--muted);font-size:11.5px;flex:none}}
.l2{{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:13px;margin-top:2px}}
.l2 span{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.n{{flex:none;font-size:11px;background:rgba(255,255,255,.07);
border-radius:99px;padding:1px 7px}}
section{{position:relative;min-width:0}}iframe{{border:0;width:100%;height:100%;display:block;background:var(--bg)}}
.placeholder{{position:absolute;inset:0;display:grid;place-items:center;text-align:center;color:var(--muted)}}
.placeholder h2{{color:var(--text);font-weight:600;font-size:20px;margin:16px 0 6px}}
.foot{{padding:10px 16px;border-top:1px solid var(--line);color:var(--muted);font-size:11px}}
::-webkit-scrollbar{{width:10px}}::-webkit-scrollbar-thumb{{background:rgba(255,255,255,.08);border-radius:9px;border:3px solid transparent;
background-clip:padding-box}}
@media (max-width:760px){{.app{{grid-template-columns:1fr}}.app.open aside{{display:none}}.app:not(.open) section{{display:none}}}}
"""

INDEX_JS = """<script>
const app=document.querySelector('.app'),fr=document.getElementById('chat'),ph=document.querySelector('.placeholder'),
rows=[...document.querySelectorAll('.row')],q=document.getElementById('q');
function show(){const id=decodeURIComponent(location.hash.slice(1));const r=rows.find(x=>x.dataset.id===id);
rows.forEach(x=>x.classList.toggle('on',x===r));if(r){fr.src=r.dataset.href;fr.hidden=false;ph.hidden=true;app.classList.add('open');
document.title=r.dataset.name+' · WA-Vault'}else{fr.hidden=true;ph.hidden=false;app.classList.remove('open');document.title='WA-Vault Archive'}}
addEventListener('hashchange',show);show();
addEventListener('message',e=>{if(e.data==='wa-back')location.hash=''});
q.addEventListener('input',()=>{const t=q.value.trim().toLowerCase();rows.forEach(r=>r.classList.toggle('hide',t&&!r.dataset.s.includes(t)))});
addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key==='k'){e.preventDefault();q.focus()}});
</script><style>.hide{display:none!important}</style>"""

SHIELD = ('<svg width="26" height="26" viewBox="0 0 24 24" fill="none"><path d="M12 2.5 19.5 5.5v6c0 4.7-3.1 8.4-7.5 10-4.4-1.6-7.5-5.3-7.5-10v-6z" '
          'fill="#2fd27a"/><rect x="9" y="11" width="6" height="5" rx="1.2" fill="#07140d"/><path d="M10.2 11V9.6a1.8 1.8 0 0 1 3.6 0V11" '
          'stroke="#07140d" stroke-width="1.4"/></svg>')

KIND_PREVIEW = {"image": "Photo", "video": "Video", "audio": "Voice message", "document": "Document", "gif": "GIF",
                "sticker": "Sticker", "location": "Location", "contact": "Contact", "deleted": "Message deleted",
                "viewonce": "View-once media", "system": ""}


# ======================================================================= rendering
def render_message(m: dict, chat: dict, media: MediaResolver, stats: dict, grouped: bool, sender_color: str) -> str:
    kind = m["kind"]
    if kind == "system":
        txt = m["text"] or m["caption"] or "System message"
        return f'<div class="sys" data-s="{esc(txt.lower())}"><span>{esc(txt)}</span></div>'
    parts: list[str] = []
    if chat["isGroup"] and not m["me"] and not grouped and m["sender"]:
        parts.append(f'<div class="who" style="color:{sender_color}">{esc(m["sender"])}</div>')
    if m["quoted"]:
        parts.append(f'<div class="q">{esc(m["quoted"])}</div>')
    if kind == "deleted":
        parts.append('<span class="del">This message was deleted</span>')
    elif kind == "viewonce":
        parts.append('<span class="del">View-once media (not kept on the device)</span>')
    elif kind in MEDIA_KINDS:
        stats["media"] += 1
        href, ok = media.resolve(m["file"])
        mime = (m["mime"] or "").lower()
        name = m["name"] or (Path(m["file"]).name if m["file"] else "")
        if href and ok:
            stats["mediaFound"] += 1
            if kind in ("image", "sticker") or mime.startswith("image/"):
                parts.append(f'<div class="md"><a href="{href}" target="_blank"><img loading="lazy" src="{href}" alt=""></a></div>')
            elif kind in ("video", "gif") or mime.startswith("video/"):
                extra = " autoplay loop muted playsinline" if kind == "gif" else ""
                parts.append(f'<div class="md"><video controls preload="metadata"{extra} src="{href}"></video></div>')
            elif kind == "audio" or mime.startswith("audio/"):
                parts.append(f'<div class="md"><audio controls preload="none" src="{href}"></audio></div>')
            else:
                size = f"<small>{human_size(m['size'])}</small>" if m["size"] else ""
                parts.append(f'<a class="doc" href="{href}" target="_blank">📄<span>{esc(name)}{size}</span></a>')
        else:
            parts.append(f'<div class="miss">{KIND_PREVIEW.get(kind, "File")} not available{": " + esc(name) if name else ""}</div>')
        if m["caption"]:
            parts.append(linkify(m["caption"]))
    elif kind == "location" or m["lat"] is not None:
        lat, lon = m["lat"], m["lon"]
        # Plain text on purpose: the archive must never reach out to the internet.
        coords = f"{lat:.5f}, {lon:.5f}" if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) else ""
        parts.append(f'📍 <b>{esc(m["place"] or "Shared location")}</b><br><span class="loc">{esc(coords)}</span>')
    elif kind == "contact":
        parts.append(f"👤 {esc(m['text'] or 'Contact card')}")
    else:
        parts.append(linkify(m["text"]) if m["text"] else '<span class="del">Unsupported message</span>')
    tick = " <i>✓✓</i>" if m["me"] else ""
    parts.append(f'<span class="t">{fmt_ts(m["ts"])}{tick}</span>')
    search = f'{m["text"]} {m["caption"]} {m["name"] or ""} {m["sender"] or ""}'.lower()
    cls = "m" + (" me" if m["me"] else "") + ("" if grouped else " grp")
    return f'<div class="{cls}" data-s="{esc(search)}"><div class="b">{"".join(parts)}</div></div>'


def preview_of(m: dict) -> str:
    base = m["text"] or m["caption"] or KIND_PREVIEW.get(m["kind"], "")
    who = "You: " if m["me"] else (f'{m["sender"]}: ' if m.get("_group") and m["sender"] else "")
    return (who + base.replace("\n", " "))[:90]


def builtin_export(db_path: Path, job_dir: Path, media_root: Optional[Path], progress: Progress,
                   contacts: Optional[Path] = None, book=None) -> dict:
    reader = open_reader(db_path, contacts, book)
    chats_dir = job_dir / "chats"
    chats_dir.mkdir(parents=True, exist_ok=True)
    resolver = MediaResolver(media_root, chats_dir)
    chats = reader.chats()
    total = sum(c["count"] for c in chats) or 1
    stats = {"chats": len(chats), "messages": 0, "media": 0, "mediaFound": 0, "hiddenChats": reader.hidden_chats}
    if reader.hidden_chats:
        protocol.log(f"Skipped {reader.hidden_chats:,} chats that only contain system notices.")
    done = 0
    for idx, c in enumerate(chats, 1):
        c["file"] = f"chats/{idx}.html"
        c["key"] = str(idx)
        ini, color = avatar(c["name"], c["jid"])
        with open(job_dir / c["file"], "w", encoding="utf-8") as f:
            f.write(
                f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f"<title>{esc(c['name'])}</title><style>{CHAT_CSS}</style></head><body>"
                f'<header><button class="back" id="back" aria-label="Back">‹</button>'
                f'<div class="av" style="background:{color}">{esc(ini)}</div><div class="ti"><b>{esc(c["name"])}</b>'
                f'<span>{"Group · " if c["isGroup"] else "Channel · " if c.get("isChannel") else ""}{c["count"]:,} messages</span></div>'
                f'<input id="q" class="search" placeholder="Search in chat" autocomplete="off"></header><main>'
            )
            last_day, prev, last_msg = None, None, None
            for m in reader.messages(c["id"]):
                day = fmt_ts(m["ts"], "%A, %d %B %Y")
                if day != last_day:
                    f.write(f'<div class="day"><span>{day}</span></div>')
                    last_day, prev = day, None
                grouped = prev is not None and prev["me"] == m["me"] and prev["sender"] == m["sender"] and prev["kind"] != "system"
                sc = AVATAR_COLORS[zlib.crc32((m["sender"] or "").encode()) % len(AVATAR_COLORS)]
                f.write(render_message(m, c, resolver, stats, grouped, sc))
                prev = m
                if m["kind"] != "system":
                    last_msg = m
                stats["messages"] += 1
                done += 1
                if done % 400 == 0:
                    progress(done / total * 95, f"{c['name']} · {done:,} / {total:,} messages")
            f.write(f'<div id="none" class="empty hide">No matching messages</div></main>{CHAT_JS}</body></html>')
        if last_msg:
            last_msg["_group"] = c["isGroup"]
            c["preview"] = preview_of(last_msg)
    _book_stats(reader, stats)
    write_index(job_dir, chats, stats, engine="WA-Vault", platform=reader.platform)
    progress(100, f"Exported {stats['chats']:,} chats")
    return stats


def _book_stats(reader, stats: dict) -> None:
    if reader.book is not None:
        stats["vcfContacts"] = len(reader.book)
        stats["vcfMatched"] = len(reader.book_hits)
        protocol.log(f"Contacts file: {len(reader.book):,} contacts, names found for {len(reader.book_hits):,} WhatsApp numbers.")


def write_index(job_dir: Path, chats: list[dict], stats: dict, engine: str, platform: str = "", device: Optional[dict] = None) -> Path:
    rows = []
    for c in chats:
        ini, color = avatar(c["name"], c["jid"])
        when = fmt_ts(c.get("last"), "%d/%m/%Y")
        key = c.get("key") or c["file"]
        rows.append(
            f'<a class="row" href="#{esc(quote(key))}" data-id="{esc(key)}" data-href="{esc(c["file"])}" data-name="{esc(c["name"])}" '
            f'data-s="{esc((c["name"] + " " + c["jid"]).lower())}"><div class="av" style="background:{color}">{esc(ini)}</div>'
            f'<div class="ri"><div class="l1"><b>{esc(c["name"])}</b><span>{when}</span></div>'
            f'<div class="l2"><span>{esc(c.get("preview") or c["jid"])}</span><span class="n">{c.get("count", 0):,}</span></div></div></a>'
        )
    dev = device or {}
    origin = {"ios": "iPhone backup", "android": "Android backup"}.get(platform, "WhatsApp backup")
    label = " · ".join(x for x in (dev.get("name"), origin) if x)
    media = f"<span><b>{stats.get('mediaFound', 0):,}</b> media</span>" if stats.get("media") else ""
    n_hidden = stats.get("hiddenChats") or 0
    hidden = f"{n_hidden:,} system-only chats hidden · " if n_hidden else ""
    page = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>WA-Vault Archive</title><style>{INDEX_CSS}</style></head><body><div class="app"><aside><div class="top">'
        f'<div class="brand">{SHIELD}<b>WA-Vault</b><span class="pill">Offline</span></div>'
        f'<div class="meta">{esc(label)} · exported {datetime.now():%d %b %Y, %H:%M}</div>'
        '<input id="q" class="search" placeholder="Search chats  (Ctrl+K)" autocomplete="off">'
        f'<div class="stats"><span><b>{stats.get("chats", len(chats)):,}</b> chats</span>'
        f'<span><b>{stats.get("messages", 0):,}</b> messages</span>{media}</div></div>'
        f'<div class="list">{"".join(rows) or "<div class=meta style=padding:16px>No chats found.</div>"}</div>'
        f'<div class="foot">{hidden}Generated locally by WA-Vault · nothing uploaded</div></aside>'
        '<section><iframe id="chat" title="Chat" hidden></iframe><div class="placeholder"><div>'
        + SHIELD.replace('width="26" height="26"', 'width="64" height="64"')
        + '<h2>Your archive is ready</h2><div>Select a chat on the left to read it.</div></div></div></section></div>'
        f"{INDEX_JS}</body></html>"
    )
    path = job_dir / "index.html"
    path.write_text(page, encoding="utf-8")
    return path


# ======================================================================= Chat-Exporter
def chat_exporter_available() -> bool:
    try:
        import Whatsapp_Chat_Exporter  # noqa: F401
        return True
    except ImportError:
        return False


def chat_exporter_export(db_path: Path, job_dir: Path, media_root: Optional[Path], progress: Progress, book=None) -> dict:
    from Whatsapp_Chat_Exporter.__main__ import main as wce_main  # type: ignore

    reader = open_reader(db_path, book=book)
    out = job_dir / "chats"
    out.mkdir(parents=True, exist_ok=True)
    argv = ["wtsexporter", "-i" if reader.platform == "ios" else "-a", "-d", str(db_path), "-o", str(out)]
    if media_root:
        argv += ["-m", str(media_root)]
    progress(5, "Running WhatsApp-Chat-Exporter…")
    old_argv, old_cwd = sys.argv, os.getcwd()
    sys.argv = argv
    try:
        os.chdir(job_dir)
        with contextlib.redirect_stdout(protocol.LogWriter("debug")):
            try:
                wce_main()
            except SystemExit as e:
                if e.code not in (0, None):
                    raise RuntimeError(f"WhatsApp-Chat-Exporter exited with code {e.code}") from e
    finally:
        sys.argv = old_argv
        os.chdir(old_cwd)
    pages = sorted(out.glob("*.html"))
    if not pages:
        raise RuntimeError("WhatsApp-Chat-Exporter produced no HTML files.")
    progress(92, "Building index…")
    by_user = {(c["jid"] or "").split("@")[0]: c for c in reader.chats()}
    chats, msgs = [], 0
    for p in pages:
        c = dict(by_user.get(p.stem.split("@")[0], {"name": p.stem, "jid": p.stem, "count": 0, "last": None, "isGroup": False}))
        c["file"], c["key"] = f"chats/{quote(p.name)}", p.stem
        msgs += c.get("count") or 0
        chats.append(c)
    chats.sort(key=lambda c: c.get("last") or 0, reverse=True)
    stats = {"chats": len(chats), "messages": msgs, "media": 0, "mediaFound": 0}
    _book_stats(reader, stats)
    write_index(job_dir, chats, stats, engine="WhatsApp-Chat-Exporter", platform=reader.platform)
    progress(100, f"Exported {len(chats):,} chats")
    return stats


def export(engine: str, db_path: Path, job_dir: Path, media_root: Optional[Path], progress: Progress,
           contacts: Optional[Path] = None, book=None) -> tuple[dict, str]:
    """Returns (stats, engine actually used). `book` is a vcard.PhoneBook (names from a .vcf)."""
    if engine in ("auto", "chat-exporter"):
        if chat_exporter_available():
            try:
                return chat_exporter_export(db_path, job_dir, media_root, progress, book), "chat-exporter"
            except Exception as e:  # noqa: BLE001
                if engine == "chat-exporter":
                    raise
                protocol.warn(f"WhatsApp-Chat-Exporter failed ({e}); used the WA-Vault renderer instead.")
                shutil.rmtree(job_dir / "chats", ignore_errors=True)
        elif engine == "chat-exporter":
            raise RuntimeError("WhatsApp-Chat-Exporter is not bundled in this build.")
    return builtin_export(db_path, job_dir, media_root, progress, contacts, book), "builtin"
