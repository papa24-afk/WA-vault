"""Contact names from a vCard (.vcf) export, matched to WhatsApp phone numbers.

Older Android backups don't contain the address book (wa.db needs root), so chats show
"+233 24…" instead of names. Users can export their contacts from the phone
(Contacts → Export → .vcf) or Google Contacts and WA-Vault fills the names in, offline.

Matching:
  1. International numbers (+233 24 123 4567, 00233…, 233…) must equal the WhatsApp number.
  2. Local numbers (024 123 4567, (415) 555-1234, 8123 4567) match a WhatsApp number that is
     the same digits behind a country code. With --country-code only that country counts;
     without it any 1–3 digit code is accepted as long as it points at a single contact.
"""
from __future__ import annotations

import quopri
import re
from pathlib import Path
from typing import Iterable, Optional

MIN_DIGITS = 7  # shorter "numbers" (short codes, extensions) are ignored


class VcardError(Exception):
    """A contacts file the user picked can't be used (shown to them as-is)."""


# ----------------------------------------------------------------------- parsing
def _unfold(text: str) -> list[str]:
    """RFC 6350 line folding (leading space/tab) and vCard 2.1 quoted-printable soft breaks (trailing '=')."""
    out: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        elif out and out[-1].endswith("=") and "QUOTED-PRINTABLE" in out[-1].split(":", 1)[0].upper():
            out[-1] = out[-1][:-1] + raw
        else:
            out.append(raw)
    return out


def _value(params: list[str], value: str) -> str:
    upper = [p.upper() for p in params]
    if "ENCODING=QUOTED-PRINTABLE" in upper or "QUOTED-PRINTABLE" in upper:
        charset = next((p.split("=", 1)[1] for p in params if p.upper().startswith("CHARSET=")), "utf-8")
        raw = quopri.decodestring(value.encode("latin-1", errors="replace"))
        try:
            value = raw.decode(charset, errors="replace")
        except LookupError:
            value = raw.decode("utf-8", errors="replace")
    return re.sub(r"\\([,;\\])", r"\1", value.replace("\\n", " ").replace("\\N", " ")).strip()


def _name_from_n(value: str) -> str:
    # N:Family;Given;Middle;Prefix;Suffix  ->  "Prefix Given Middle Family Suffix"
    parts = (value.split(";") + [""] * 5)[:5]
    family, given, middle, prefix, suffix = (p.strip() for p in parts)
    return " ".join(x for x in (prefix, given, middle, family, suffix) if x)


def parse_vcards(text: str) -> list[tuple[str, list[str]]]:
    """[(display name, [raw phone numbers])] for every card that has both."""
    cards: list[tuple[str, list[str]]] = []
    fn = n = org = ""
    tels: list[str] = []
    inside = False
    for line in _unfold(text):
        if ":" not in line:
            continue
        head, value = line.split(":", 1)
        parts = head.split(";")
        prop = parts[0].split(".")[-1].strip().upper()  # "item1.TEL" -> "TEL"
        if prop == "BEGIN" and value.strip().upper() == "VCARD":
            inside, fn, n, org, tels = True, "", "", "", []
        elif prop == "END" and value.strip().upper() == "VCARD":
            name = fn or n or org
            if inside and name and tels:
                cards.append((name, tels))
            inside = False
        elif not inside:
            continue
        elif prop == "FN":
            fn = _value(parts[1:], value)
        elif prop == "N":
            n = _name_from_n(_value(parts[1:], value))
        elif prop == "ORG":
            org = _value(parts[1:], value).replace(";", " ").strip()
        elif prop == "TEL":
            v = _value(parts[1:], value)
            tels.append(v[4:] if v.lower().startswith("tel:") else v)
    return cards


# ---------------------------------------------------------------------- numbers
def split_number(raw: str) -> tuple[Optional[str], Optional[str]]:
    """(international digits, local core digits). One of them is set for a usable number.
    International: written with + or 00. Local: anything else, leading trunk zeros removed;
    a local core may itself already include the country code (e.g. '233241234567')."""
    raw = re.split(r"[;,]|(?i:\s*(?:ext\.?|x)\s*\d+$)", raw.strip())[0]
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        return (digits, None) if len(digits) >= MIN_DIGITS else (None, None)
    if digits.startswith("00"):
        return (digits[2:], None) if len(digits) - 2 >= MIN_DIGITS else (None, None)
    core = digits.lstrip("0")
    return (None, core) if len(core) >= MIN_DIGITS else (None, None)


class PhoneBook:
    """Phone number -> contact name lookups for WhatsApp jids."""

    def __init__(self, cards: Iterable[tuple[str, list[str]]], country_code: str = ""):
        self.country_code = re.sub(r"\D", "", country_code or "")
        self.contacts = 0
        self.exact: dict[str, str] = {}
        self.local: dict[str, set[str]] = {}
        for name, tels in cards:
            self.contacts += 1
            for t in tels:
                intl, core = split_number(t)
                if intl:
                    self.exact.setdefault(intl, name)
                elif core:
                    self.local.setdefault(core, set()).add(name)

    def __len__(self) -> int:
        return self.contacts

    def lookup(self, jid_or_number: Optional[str]) -> Optional[str]:
        if not jid_or_number:
            return None
        user, _, server = jid_or_number.partition("@")
        if server and server != "s.whatsapp.net":
            return None  # groups, LIDs, channels, status
        d = re.sub(r"\D", "", user)
        if len(d) < MIN_DIGITS:
            return None
        if d in self.exact:
            return self.exact[d]
        same = self.local.get(d)  # saved without '+' but with the country code
        if same and len(same) == 1:
            return next(iter(same))
        cc = self.country_code
        if cc:  # numbers saved without a country code are in your own country
            names = self.local.get(d[len(cc):]) if d.startswith(cc) else None
            return sorted(names)[0] if names else None
        hits = {n for p in (1, 2, 3) for n in self.local.get(d[p:], ()) if len(d) - p >= MIN_DIGITS}
        return next(iter(hits)) if len(hits) == 1 else None


def read_text(path: Path) -> str:
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def load_vcf(path: Optional[Path | str], country_code: str = "") -> Optional[PhoneBook]:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        raise VcardError(f"Contacts file not found: {p}")
    return PhoneBook(parse_vcards(read_text(p)), country_code)


# ---------------------------------------------------------------------- writing
# WhatsApp shows names only from the phone's own Contacts app, and moving chats doesn't move an address
# book. So backups keep the phone's contacts, and a move saves the names the old phone showed, as a .vcf
# that a restore puts in the new phone's Contacts.
#
# A card is (name, number). The number is written as the phone had it, cleaned: "+233241234567" when it is
# international, or local digits such as "0241234567" (those still work on a phone in the same country).
MATCH = 9  # numbers are the same person when their last 9 digits match: +233 24 123 4567 and 024 123 4567


def number_key(number: Optional[str]) -> str:
    return re.sub(r"\D", "", number or "")[-MATCH:]


def clean_tel(raw: Optional[str]) -> Optional[str]:
    """'+233 24-123 4567' -> '+233241234567'; '0024…' -> '+24…'; '024 123 4567' -> '0241234567'; None if too short."""
    if not raw:
        return None
    raw = re.split(r"[;,]|(?i:\s*(?:ext\.?|x)\s*\d+$)", raw.strip())[0].strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        return "+" + digits if len(digits) >= MIN_DIGITS else None
    if digits.startswith("00"):
        return "+" + digits[2:] if len(digits) - 2 >= MIN_DIGITS else None
    return digits if len(digits.lstrip("0")) >= MIN_DIGITS else None


def _clean_name(name: Optional[str]) -> str:
    name = re.sub(r"\s+", " ", (name or "").strip().lstrip("~").strip())
    return "" if re.fullmatch(r"[\d\s+\-().]*", name) else name  # a "name" that is only a number is no name


def cards_from_numbers(pairs: Iterable[tuple[Optional[str], Optional[str]]]) -> list[tuple[str, str]]:
    """[(name, number)] from (name, raw number) pairs: one card per number (first name wins), sorted by name."""
    found: dict[str, tuple[str, str]] = {}
    for name, raw in pairs:
        name, tel = _clean_name(name), clean_tel(raw)
        if name and tel:
            found.setdefault(number_key(tel), (name, tel))
    return sorted(found.values(), key=lambda c: (c[0].casefold(), c[1]))


def merge_cards(*lists: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """All the cards, one per number: the first list that has a number gives its name."""
    return cards_from_numbers(c for cards in lists for c in cards)


def people(cards: Iterable[tuple[str, str]]) -> int:
    return len({name for name, _ in cards})


def by_person(cards: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    """{name: [numbers]}, in the cards' order."""
    out: dict[str, list[str]] = {}
    for name, tel in cards:
        out.setdefault(name, []).append(tel)
    return out


def card_digits(jid: Optional[str]) -> Optional[str]:
    """The number of a phone-number WhatsApp ID ('233241234567@s.whatsapp.net'); None for groups, LIDs, etc."""
    if not jid:
        return None
    user, _, server = jid.partition("@")
    if server not in ("", "s.whatsapp.net", "c.us"):
        return None
    user = user.split(":")[0]  # a device suffix ("…:12@s.whatsapp.net")
    return user if user.isdigit() and len(user) >= MIN_DIGITS else None


def contact_cards(pairs: Iterable[tuple[Optional[str], Optional[str]]]) -> list[tuple[str, str]]:
    """[(name, "+digits")] from (phone-number jid, name) pairs: one card per number (first name wins), sorted by
    name. Names that are only a number, and IDs without a phone number (LIDs, groups), are left out."""
    return cards_from_numbers((name, "+" + d) for jid, name in pairs if (d := card_digits(jid)))


def write_vcards(cards: Iterable[tuple[str, str]]) -> str:
    """vCard 3.0 text (CRLF, UTF-8), one card per person with all their numbers; Android and iPhone Contacts import it."""
    esc = lambda v: v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")  # noqa: E731
    lines: list[str] = []
    for name, tels in by_person(cards).items():
        lines += ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(name)}", f"N:;{esc(name)};;;",
                  *(f"TEL;TYPE=CELL:{t}" for t in tels), "END:VCARD"]
    return "\r\n".join(lines) + ("\r\n" if lines else "")


def save_vcards(path: Path, cards: list[tuple[str, str]]) -> None:
    path.write_bytes(write_vcards(cards).encode("utf-8"))


def read_cards(path: Path | str) -> list[tuple[str, str]]:
    """[(name, number)] back from a .vcf: one card per number."""
    return cards_from_numbers((name, t) for name, tels in parse_vcards(read_text(Path(path))) for t in tels)


def book_from_cards(cards: Iterable[tuple[str, str]]) -> PhoneBook:
    return PhoneBook([(name, [tel]) for name, tel in cards])
