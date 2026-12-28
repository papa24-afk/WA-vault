"""The iPhone's own address book (names and phone numbers), read from an iPhone backup.

iOS keeps Contacts in HomeDomain/Library/AddressBook/AddressBook.sqlitedb, iCloud contacts included (they are
stored on the phone too). ABPerson holds the names, ABMultiValue the numbers (property 3 = phone).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable, Optional

from . import vcard

DOMAIN = "HomeDomain"
REL = "Library/AddressBook/AddressBook.sqlitedb"
PHONE = 3  # kABPersonPhoneProperty
NAME_PARTS = ("Prefix", "First", "Middle", "Last", "Suffix")


def iphone_cards(db: Path) -> list[tuple[str, str]]:
    """Every name and phone number in an AddressBook.sqlitedb, as vcard cards. Read-only."""
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(ABPerson)")}
        want = [c for c in (*NAME_PARTS, "Organization", "Nickname") if c in cols]
        names: dict[int, str] = {}
        for rid, *vals in con.execute(f"SELECT ROWID{''.join(', ' + c for c in want)} FROM ABPerson"):
            v = {c: (x or "").strip() if isinstance(x, str) else "" for c, x in zip(want, vals)}
            names[rid] = " ".join(v[c] for c in NAME_PARTS if v.get(c)) or v.get("Organization", "") or v.get("Nickname", "")
        rows = con.execute("SELECT record_id, value FROM ABMultiValue WHERE property = ? AND value IS NOT NULL", (PHONE,))
        return vcard.cards_from_numbers((names.get(rid), str(value)) for rid, value in rows)
    finally:
        con.close()


def from_backup(extract: Callable[[str, Path], Optional[object]], work: Path) -> list[tuple[str, str]]:
    """Cards from an iPhone backup. extract(relativePath, dest) copies a HomeDomain file out and is falsy when
    the backup doesn't have it. The copied database is deleted afterwards: only the cards are kept."""
    db = work / "AddressBook.sqlitedb"
    work.mkdir(parents=True, exist_ok=True)
    try:
        if not extract(REL, db) or not db.is_file() or not db.stat().st_size:
            return []
        extract(REL + "-wal", Path(f"{db}-wal"))  # the newest changes may still be in the write-ahead log
        if Path(f"{db}-wal").is_file() and Path(f"{db}-wal").stat().st_size:
            con = sqlite3.connect(db)
            try:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                con.close()
        return iphone_cards(db)
    finally:
        for ext in ("", "-wal", "-shm"):
            Path(f"{db}{ext}").unlink(missing_ok=True)
