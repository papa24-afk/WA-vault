"""An Android phone's Contacts over USB debugging: read them for a backup, and add names to a new phone.

WhatsApp shows names only from the phone's own Contacts, so after a move the chats show numbers until the
old phone's names are there. adb's shell may read and write contacts (Android's Shell app holds
READ_CONTACTS and WRITE_CONTACTS), and Android's `content` tool does it, so nobody has to import a file.

Only names and phone numbers: that is what WhatsApp needs. Added contacts are saved on the phone only
(Samsung's "Phone" storage, or Android's device contacts elsewhere), never to a Google account. Numbers the
phone already has are skipped, so running it twice adds nothing new.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from . import vcard
from .adb import q

RAW = "content://com.android.contacts/raw_contacts"
DATA = "content://com.android.contacts/data"
PHONES = "content://com.android.contacts/data/phones"
NAME_ROW = "vnd.android.cursor.item/name"
PHONE_ROW = "vnd.android.cursor.item/phone_v2"
MOBILE = 2  # Phone.TYPE_MOBILE
SAMSUNG_PHONE = "vnd.sec.contact.phone"  # Samsung Contacts' "Phone" storage (kept on the phone)

ROW_ID = re.compile(r"\b_id=(\d+)")
ROW_NUMBER = re.compile(r"data1=(.*)$", re.M)
# data4 is the number in international form, worked out by the phone (NULL when it couldn't)
ROW_CONTACT = re.compile(r"^Row: \d+ data1=(.*?), data4=(.*?), display_name=(.*)$", re.M)
FAILED = re.compile(r"Error while accessing provider|Exception|Permission Denial|Unknown URL", re.I)

number_key = vcard.number_key


class ContactsError(Exception):
    """This phone won't let the shell read or write contacts."""


def _run(adb, command: str) -> str:
    out = adb.shell_all(command)
    if FAILED.search(out):
        line = next((l.strip() for l in out.splitlines() if FAILED.search(l)), out.strip())
        raise ContactsError(line[:200])
    return out


# ------------------------------------------------------------------ reading (backups)
def read_cards(adb) -> list[tuple[str, str]]:
    """Every name and phone number in the phone's Contacts, as vcard cards."""
    out = _run(adb, f"content query --uri {PHONES} --projection data1:data4:display_name")
    pairs = []
    for raw, normalized, name in ROW_CONTACT.findall(out):
        number = normalized if normalized.startswith("+") else raw
        pairs.append((None if name == "NULL" else name, None if number == "NULL" else number))
    return vcard.cards_from_numbers(pairs)


# ------------------------------------------------------------------ writing (restores)
def phone_numbers(adb) -> set[str]:
    """Every number already in the phone's Contacts (as number_key)."""
    out = _run(adb, f"content query --uri {PHONES} --projection data1")
    return {k for k in (number_key(m) for m in ROW_NUMBER.findall(out)) if k}


def local_account(adb) -> list[str]:
    """Bindings that keep a new contact on this phone: Samsung's Phone storage; elsewhere no account at all
    (device contacts). Never a Google account, so nothing is uploaded."""
    maker = (adb.getprop("ro.product.manufacturer") or "").strip().lower()
    return [f"account_type:s:{SAMSUNG_PHONE}", f"account_name:s:{SAMSUNG_PHONE}"] if maker == "samsung" else []


def newest_raw_contact(adb) -> int:
    out = _run(adb, f"content query --uri {RAW} --projection _id --sort {q('_id DESC')}")
    return max((int(x) for x in ROW_ID.findall(out)), default=0)


def _insert(adb, uri: str, binds: list[str]) -> None:
    _run(adb, f"content insert --uri {uri} " + " ".join(f"--bind {q(b)}" for b in binds))


def add_one(adb, name: str, numbers: list[str], account: list[str], last: int) -> tuple[Optional[int], int]:
    """Add one person with their numbers. Returns (raw contact id, or None if it can't be told apart; newest id seen)."""
    _insert(adb, RAW, ["aggregation_mode:i:0", *account])
    new = [int(x) for x in ROW_ID.findall(_run(adb, f"content query --uri {RAW} --projection _id --where {q(f'_id>{last}')}"))]
    if len(new) != 1:
        return None, max(new, default=last)  # another app added a contact at the same moment: leave it alone
    rid = new[0]
    try:
        _insert(adb, DATA, [f"raw_contact_id:i:{rid}", f"mimetype:s:{NAME_ROW}", f"data1:s:{name}"])
        for tel in numbers:
            _insert(adb, DATA, [f"raw_contact_id:i:{rid}", f"mimetype:s:{PHONE_ROW}", f"data1:s:{tel}", f"data2:i:{MOBILE}"])
    except ContactsError:
        adb.shell_all(f"content delete --uri {RAW} --where {q(f'_id={rid}')}")  # no half-made contact
        raise
    return rid, rid


def add_contacts(adb, cards: list[tuple[str, str]],
                 progress: Optional[Callable[[int, int], None]] = None) -> dict:
    """Add the people in cards whose numbers the phone doesn't have yet (one contact each, with those numbers).
    Returns {"added", "skipped" (people already on the phone), "failed": [cards not added]}.
    Raises ContactsError when the phone won't take contacts at all."""
    have = phone_numbers(adb)
    todo = [(name, [t for t in tels if number_key(t) not in have]) for name, tels in vcard.by_person(cards).items()]
    skipped = sum(1 for _, tels in todo if not tels)
    todo = [(name, tels) for name, tels in todo if tels]
    account = local_account(adb) if todo else []
    last = newest_raw_contact(adb) if todo else 0
    added, failed = 0, []
    for i, (name, tels) in enumerate(todo):
        tels = [t for t in tels if number_key(t) not in have]  # two people can share a number
        if not tels:
            skipped += 1
        else:
            try:
                rid, last = add_one(adb, name, tels, account, last)
            except ContactsError:
                if not added:
                    raise  # the first one failed: this phone doesn't allow it
                rid = None
            if rid:
                added += 1
                have.update(number_key(t) for t in tels)
            else:
                failed += [(name, t) for t in tels]
        if progress:
            progress(i + 1, len(todo))
    return {"added": added, "skipped": skipped, "failed": failed}
