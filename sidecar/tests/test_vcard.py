"""Contact names from a .vcf: parsing, number matching, and the names in a built archive.

    python -I sidecar/tests/test_vcard.py      (from the wa-vault folder; needs no extra packages)
"""
import io
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / ".deps")]
from wavault import exporter, protocol, vcard  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  — ' + str(detail)) if detail and not cond else ''}")


# Android's Contacts export (vCard 2.1, quoted-printable for non-ASCII) mixed with Google's (3.0, folded lines).
VCF = (
    "BEGIN:VCARD\r\nVERSION:2.1\r\nN:Mensah;Ama;;;\r\nFN:Ama Mensah\r\nTEL;CELL:024 123 4567\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:2.1\r\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:;=C3=89lodie;;;\r\n"
    "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=C3=89lodie =F0=9F=8C=B8 Dup=\r\nont\r\n"
    "TEL;CELL:+33 6 12 34 56 78\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Kofi\r\n  Boateng\r\nitem1.TEL;TYPE=CELL:+233 (20) 555-0001\r\n"
    "TEL;TYPE=WORK:0302 123 456 ext 12\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Smith;John;;Dr.;\r\nTEL:(415) 555-1234\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:No Number\r\nEMAIL:x@example.com\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:4.0\r\nFN:Tan Wei\r\nTEL;VALUE=uri:tel:8123-4567\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Short Code\r\nTEL:1234\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Twin A\r\nTEL:055 000 1111\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Twin B\r\nTEL:055 000 1111\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Saved With CC\r\nTEL:233209998888\r\nEND:VCARD\r\n"
)


def test_parse():
    print("parsing")
    cards = dict(vcard.parse_vcards(VCF))
    check("Android 2.1 card", cards.get("Ama Mensah") == ["024 123 4567"], cards)
    check("quoted-printable name with soft line break", "Élodie 🌸 Dupont" in cards, list(cards))
    check("folded FN line", "Kofi Boateng" in cards, list(cards))
    check("both numbers on a card", len(cards.get("Kofi Boateng", [])) == 2)
    check("name built from N when FN is missing", "Dr. John Smith" in cards, list(cards))
    check("card without a phone is skipped", "No Number" not in cards)
    check("vCard 4 tel: URI", cards.get("Tan Wei") == ["8123-4567"], cards.get("Tan Wei"))


def test_match():
    print("matching")
    book = vcard.PhoneBook(vcard.parse_vcards(VCF))
    jid = lambda n: f"{n}@s.whatsapp.net"
    check("local Ghana number, no country code given", book.lookup(jid("233241234567")) == "Ama Mensah")
    check("international French number", book.lookup(jid("33612345678")) == "Élodie 🌸 Dupont")
    check("international number with brackets", book.lookup(jid("233205550001")) == "Kofi Boateng")
    check("landline with extension", book.lookup(jid("233302123456")) == "Kofi Boateng")
    check("US local number behind +1", book.lookup(jid("14155551234")) == "Dr. John Smith")
    check("8-digit Singapore number behind +65", book.lookup(jid("6581234567")) == "Tan Wei")
    check("saved with country code but no +", book.lookup(jid("233209998888")) == "Saved With CC")
    check("stranger stays unnamed", book.lookup(jid("233249999999")) is None)
    check("longer number that merely contains a contact's digits", book.lookup(jid("4924123456700")) is None)
    check("short code never matches", book.lookup(jid("2331234")) is None)
    check("groups are never matched", book.lookup("233241234567@g.us") is None)
    check("two contacts, same number: no guess", book.lookup(jid("233550001111")) is None)
    gh = vcard.PhoneBook(vcard.parse_vcards(VCF), country_code="+233")
    check("country code picks between twins' numbers", gh.lookup(jid("233550001111")) in ("Twin A", "Twin B"))
    check("country code: same local number abroad is not matched", gh.lookup(jid("44241234567")) is None)
    check("country code: own country still matched", gh.lookup(jid("233241234567")) == "Ama Mensah")
    check("country code: international contacts still matched", gh.lookup(jid("33612345678")) == "Élodie 🌸 Dupont")
    check("contact count (cards with a phone)", len(book) == 9, len(book))


def _db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript("""
      CREATE TABLE jid(_id INTEGER PRIMARY KEY, user TEXT, server TEXT, raw_string TEXT);
      CREATE TABLE chat(_id INTEGER PRIMARY KEY, jid_row_id INTEGER, subject TEXT);
      CREATE TABLE message(_id INTEGER PRIMARY KEY, chat_row_id INTEGER, from_me INTEGER, sender_jid_row_id INTEGER,
                           timestamp INTEGER, message_type INTEGER, text_data TEXT);
      INSERT INTO jid VALUES (1,'233241234567','s.whatsapp.net','233241234567@s.whatsapp.net'),
                             (2,'120363000','g.us','120363000@g.us'),
                             (3,'233205550001','s.whatsapp.net','233205550001@s.whatsapp.net'),
                             (4,'233249999999','s.whatsapp.net','233249999999@s.whatsapp.net');
      INSERT INTO chat VALUES (1,1,NULL),(2,2,'Family'),(3,4,NULL);""")
    now = int(time.time() * 1000)
    con.executemany("INSERT INTO message VALUES (?,?,?,?,?,?,?)", [
        (1, 1, 0, None, now - 5000, 0, "Hi"), (2, 2, 0, 3, now - 4000, 0, "Group hi"),
        (3, 3, 0, None, now - 3000, 0, "Who am I?")])
    con.commit()
    con.close()


def test_archive():
    print("archive")
    tmp = Path(tempfile.mkdtemp(prefix="wavault-vcf-"))
    db, vcf = tmp / "msgstore.db", tmp / "contacts.vcf"
    _db(db)
    vcf.write_bytes(VCF.encode("utf-8"))
    protocol._out = io.StringIO()
    book = vcard.load_vcf(vcf)
    stats, _ = exporter.export("builtin", db, tmp / "job", None, lambda p, m: None, book=book)
    index = (tmp / "job" / "index.html").read_text(encoding="utf-8")
    pages = " ".join(p.read_text(encoding="utf-8") for p in (tmp / "job" / "chats").glob("*.html"))
    check("1:1 chat named in the chat list", "Ama Mensah" in index)
    check("group sender named inside the chat", "Kofi Boateng" in pages)
    check("group keeps its own subject", "Family" in index)
    check("unknown number still shown as a number", "+233249999999" in index)
    check("stats count matched numbers", stats.get("vcfMatched") == 2 and stats.get("vcfContacts") == 9, stats)

    stats2, _ = exporter.export("builtin", db, tmp / "job2", None, lambda p, m: None)
    check("no .vcf: no contact stats, numbers shown", "vcfMatched" not in stats2
          and "+233241234567" in (tmp / "job2" / "index.html").read_text(encoding="utf-8"))

    utf16 = tmp / "utf16.vcf"
    utf16.write_bytes(VCF.encode("utf-16"))
    check("UTF-16 file (some Windows exports)", vcard.load_vcf(utf16).lookup("233241234567@s.whatsapp.net") == "Ama Mensah")
    try:
        vcard.load_vcf(tmp / "missing.vcf")
        check("missing file gives a clear error", False)
    except vcard.VcardError as e:
        check("missing file gives a clear error", "not found" in str(e))


def test_write():
    # names for the new phone's Contacts
    print("writing")
    cards = vcard.contact_cards([
        ("233241234567@s.whatsapp.net", "Ama, \"Mama\"; Mensah\\"),  # characters vCard must escape
        ("233241234567@s.whatsapp.net", "Second name for the same number"),  # first name wins
        ("447700900123:12@s.whatsapp.net", "~ Kofi  B "),  # device suffix, "~" profile marker, extra spaces
        ("120363000@g.us", "A group"),  # not a person
        ("111222333@lid", "No number"),  # LID without a number
        ("233200000009@s.whatsapp.net", "+233 20 000 0009"),  # a name that's only the number
        ("233200000010@s.whatsapp.net", None),
        ("12345@s.whatsapp.net", "Too short"),
    ])
    check("contact_cards: one per number, sorted, cleaned", cards == [
        ("Ama, \"Mama\"; Mensah\\", "+233241234567"), ("Kofi B", "+447700900123")], str(cards))
    text = vcard.write_vcards(cards)
    check("write_vcards: vCard 3.0, CRLF, escaped", text.startswith("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ama\\, \"Mama\"\\; Mensah\\\\\r\n")
          and "\r\nTEL;TYPE=CELL:+447700900123\r\n" in text and text.endswith("END:VCARD\r\n") and "\n" not in text.replace("\r\n", ""))
    check("round trip: our reader gets the same names and numbers back",
          vcard.parse_vcards(text) == [("Ama, \"Mama\"; Mensah\\", ["+233241234567"]), ("Kofi B", ["+447700900123"])],
          str(vcard.parse_vcards(text)))
    book = vcard.book_from_cards(cards)
    check("book_from_cards: looks names up by WhatsApp ID", book.lookup("447700900123@s.whatsapp.net") == "Kofi B")
    check("no cards, empty file", vcard.write_vcards([]) == "")

    # a phone's own address book: numbers as people saved them
    check("clean_tel: international, 00, local and too short",
          [vcard.clean_tel(x) for x in ("+233 24-123 4567", "00447700900123", "024 123 4567", "(415) 555-1234 ext 9", "123", None)]
          == ["+233241234567", "+447700900123", "0241234567", "4155551234", None, None])
    book_cards = vcard.cards_from_numbers([
        ("Ama Mensah", "+233 24 123 4567"), ("Ama Mensah", "020 000 0001"),  # one person, two numbers
        ("Kofi", "024 123 4567"),  # the same number as Ama's first, written locally: Ama keeps it
        ("", "0200000002"), ("Yaw", ""), ("Esi", "0300000003")])
    check("cards_from_numbers: one card per number (local and +233 forms match), nameless left out", book_cards == [
        ("Ama Mensah", "+233241234567"), ("Ama Mensah", "0200000001"), ("Esi", "0300000003")], str(book_cards))
    text2 = vcard.write_vcards(book_cards)
    check("write_vcards: one card per person, with all their numbers",
          text2.count("BEGIN:VCARD") == 2 and "TEL;TYPE=CELL:+233241234567\r\nTEL;TYPE=CELL:0200000001\r\n" in text2, text2)
    tmp = Path(tempfile.mkdtemp(prefix="wv-vcf-"))
    vcard.save_vcards(tmp / "c.vcf", book_cards)
    check("read_cards: the same cards back, local numbers kept local", vcard.read_cards(tmp / "c.vcf") == book_cards,
          str(vcard.read_cards(tmp / "c.vcf")))
    merged = vcard.merge_cards([("Ama (phone)", "0241234567")], cards)
    check("merge_cards: the first list's name wins for a number, others are added",
          merged == [("Ama (phone)", "0241234567"), ("Kofi B", "+447700900123")], str(merged))
    check("people: counts names, not numbers", vcard.people(book_cards) == 2)
    check("book_from_cards: a local number still finds the WhatsApp ID", vcard.book_from_cards(book_cards).lookup("233200000001@s.whatsapp.net") == "Ama Mensah")


if __name__ == "__main__":
    test_parse()
    test_match()
    test_archive()
    test_write()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    sys.exit(1 if FAIL else 0)
