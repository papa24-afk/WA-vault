"""Wireless debugging: parsing adb's output, pairing/connect decisions, and phones listed twice.

    python -I sidecar/tests/test_wireless.py      (from the repository root; no phone needed)
"""
import argparse
import io
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / ".deps")]
from wavault import adb as adbmod  # noqa: E402
from wavault import protocol, wireless  # noqa: E402
from wavault.adb import Adb, AdbError  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  - ' + ascii(detail)) if detail and not cond else ''}")


def error_of(fn, *args):
    try:
        fn(*args)
    except AdbError as e:
        return str(e)
    return None


class FakeAdb(Adb):
    """Answers adb commands from a table; records what was asked."""

    def __init__(self, replies, serial=None):
        super().__init__("adb", serial)
        self.replies, self.calls = replies, []

    def run(self, *args, timeout=60, check=True):
        self.calls.append(args)
        r = self.replies.get(args, self.replies.get(args[0], ""))
        return r.pop(0) if isinstance(r, list) else r


SERVICES = ("List of discovered mdns services\n"
            "adb-RF8X-abc\t_adb-tls-connect._tcp\t192.168.1.5:41301\n"
            "adb-RF8X-abc (2)\t_adb-tls-connect._tcp\t192.168.1.5:41301\n"
            "adb-RF8X-abc\t_adb-tls-pairing._tcp\t192.168.1.5:37099\n"
            "adb-old\t_adb._tcp\t192.168.1.9:5555\n")


def test_input():
    print("input")
    check("address accepted and trimmed", wireless.parse_address(" 192.168.1.5:37099 ") == "192.168.1.5:37099")
    for bad in ("", "192.168.1.5", "192.168.1.5:", "192.168.1.5:0", "192.168.1.5:70000", "300.1.1.1:5555",
                "phone.local:5555", "-s:5555", "192.168.1.5:55 --x", "192.168.1.5:5:5"):
        check(f"address rejected: {bad!r}", error_of(wireless.parse_address, bad))
    check("code with a space", wireless.parse_code("123 456\n") == "123456")
    for bad in ("", "12345", "1234567", "12a456"):
        check(f"code rejected: {bad!r}", error_of(wireless.parse_code, bad))


def test_parsing():
    print("adb output")
    s = wireless.parse_services(SERVICES)
    check("pairing service", s["pairing"] == [{"name": "adb-RF8X-abc", "address": "192.168.1.5:37099"}], s)
    check("connect services, legacy tcpip ignored", [x["address"] for x in s["connect"]] == ["192.168.1.5:41301"] * 2, s)
    devs = FakeAdb({"devices": "List of devices attached\n"
                    "RF8X                   device product:a15 model:SM_A155F device:a15 transport_id:1\n"
                    "adb-RF8X-abc (2)._adb-tls-connect._tcp device product:a15 model:SM_A155F transport_id:2\n"
                    "192.168.1.7:5555       offline transport_id:3\n"
                    "ZZ unauthorized usb:1-1\n\n"}).devices()
    check("serial containing a space", devs[1]["serial"] == "adb-RF8X-abc (2)._adb-tls-connect._tcp", devs)
    check("states", [d["state"] for d in devs] == ["device", "device", "offline", "unauthorized"], devs)
    check("model not overwritten by codename field", devs[0]["model"] == "SM_A155F" and devs[0]["state"] == "device", devs)
    check("wireless detection", [adbmod.is_wireless(d["serial"]) for d in devs] == [False, True, True, False])


def test_pair():
    print("pairing")
    real, seen = subprocess.run, {}

    def fake(out, rc=0):
        def run(cmd, **kw):
            seen.update(cmd=cmd, input=kw.get("input"))
            return subprocess.CompletedProcess(cmd, rc, out, "")
        return run

    try:
        subprocess.run = fake("Enter pairing code: Successfully paired to 192.168.1.5:37099 [guid=adb-RF8X-abc]\n")
        check("guid returned", wireless.pair(Adb("adb"), "192.168.1.5:37099", "123456") == "adb-RF8X-abc")
        check("code only on stdin", "123456" not in seen["cmd"] and seen["input"] == "123456\n", seen)
        subprocess.run = fake("Enter pairing code: Failed: Wrong password or connection was dropped.\n", 1)
        check("wrong code explained", "rejected the code" in (error_of(wireless.pair, Adb("adb"), "1.1.1.1:1", "000000") or ""))
        subprocess.run = fake("Enter pairing code: error: protocol fault (couldn't read status message): No error\n", 1)
        check("closed window explained", "keep it open" in (error_of(wireless.pair, Adb("adb"), "1.1.1.1:1", "000000") or ""))
    finally:
        subprocess.run = real


def test_connect():
    print("connecting")
    ok = "192.168.1.5:41301"
    check("connected", wireless.connect(FakeAdb({"connect": f"connected to {ok}\n"}), ok) == ok)
    check("already connected", wireless.connect(FakeAdb({"connect": f"already connected to {ok}\n"}), ok) == ok)
    check("refused (adb exits 0)", "Nothing answered" in (error_of(wireless.connect, FakeAdb({"connect": "cannot connect to x: refused (10061)"}), ok) or ""))
    check("not paired", "pair it" in (error_of(wireless.connect, FakeAdb({"connect": f"failed to connect to {ok}"}), ok) or ""))

    auto = "adb-RF8X-abc._adb-tls-connect._tcp"
    a = FakeAdb({"devices": f"List\n{auto} device model:X\n"})
    check("uses adb's own auto-connection", wireless.connect_after_pairing(a, "adb-RF8X-abc", "192.168.1.5", 0) == auto)
    a = FakeAdb({"devices": "List\nOTHER device model:X\n", "mdns": SERVICES, "connect": f"connected to {ok}"})
    check("otherwise connects to the announced address", wireless.connect_after_pairing(a, "adb-RF8X-abc", "192.168.1.5", 0) == ok)
    a = FakeAdb({"devices": "List\nOTHER device model:X\n", "mdns": SERVICES, "connect": "connected to x"})
    check("never picks somebody else's phone", wireless.connect_after_pairing(a, "adb-NEW-xyz", "192.168.1.77", 0) is None, a.calls)

    a = FakeAdb({"get-state": ["", "device"], "connect": "connected"}, serial=ok)
    adbmod.time.sleep, sleep = (lambda s: None), adbmod.time.sleep
    try:
        check("reconnects a phone added by address after a drop", a.wait_for_device(5) and ("connect", ok) in a.calls, a.calls)
    finally:
        adbmod.time.sleep = sleep


def test_detect():
    print("phone on cable and Wi-Fi at once")
    import sidecar

    class Dev(FakeAdb):
        def __init__(self, path, serial=None):
            super().__init__({"devices": "List\nadb-RF8X-abc._adb-tls-connect._tcp device model:SM_A\nRF8X device model:SM_A\n"
                                         "192.168.1.8:4000 device model:Pixel\n"}, serial)

        def getprop(self, name):
            return ("PIXEL" if "192" in self.serial else "RF8X") if name == "ro.serialno" else "x"

        def whatsapp_root(self, variant):
            return None

    buf, old = io.StringIO(), (sidecar.Adb, sidecar.adbmod.find_adb, protocol._out)
    sidecar.Adb, sidecar.adbmod.find_adb, protocol._out = Dev, (lambda e=None: "adb"), buf
    try:
        sidecar.cmd_detect(argparse.Namespace(adb=None))
    finally:
        sidecar.Adb, sidecar.adbmod.find_adb, protocol._out = old
    devs = next(e for e in map(json.loads, buf.getvalue().splitlines()) if e["type"] == "devices")["devices"]
    check("listed once, USB preferred", [(d["serial"], d["wireless"]) for d in devs] == [("RF8X", False), ("192.168.1.8:4000", True)], devs)
    check("Wi-Fi serial kept as alias", devs[0]["aliases"] == ["adb-RF8X-abc._adb-tls-connect._tcp"], devs)


def test_phone_reading():
    print("reading a phone")
    root = "/sdcard/Android/media/com.whatsapp.w4b/WhatsApp Business"
    listing = (f"500 1700000300 {root}/accounts/1001/Databases/msgstore.db.crypt15\n"
               f"900 1700000900 {root}/accounts/tmp/Databases/msgstore.db.crypt15\n"
               f"700 1700000100 {root}/Databases/msgstore-2026-12-01.1.db.crypt14\n"
               f"800 1700000999 {root}/Databases/msgstore-increment-1.db.crypt15\n"
               "stat: something unexpected\n")
    a = FakeAdb({"shell": listing})
    a.key_type = lambda path: "key"
    b = a.find_backup(root)
    check("newest real backup, folder with a space", b and (b.size, b.mtime, b.crypt, b.key_type) == (500, 1700000300, 15, "key"), b)
    check("account folder kept for media", b and b.root == f"{root}/accounts/1001", b)
    check("one round trip", len(a.calls) == 1, a.calls)
    check("no backup", FakeAdb({"shell": ""}).find_backup(root) is None)
    check("app folder found", FakeAdb({"shell": root + "\n"}).whatsapp_root("business") == root)
    check("app not there", FakeAdb({"shell": ""}).whatsapp_root("business") is None)
    info = FakeAdb({"shell": "manufacturer=\nmodel=SM-A155F\nandroid=17\nsdk=37\n"}).device_info()
    check("blank property doesn't shift the others", info == {"manufacturer": "", "model": "SM-A155F", "android": "17", "sdk": "37"}, info)

    import sidecar

    class Dev(FakeAdb):
        def __init__(self, path, serial=None):
            super().__init__({"devices": "List\nGOOD device model:A\nGONE device model:B\n"}, serial)

        def getprop(self, name):
            if self.serial == "GONE":
                raise AdbError("device not found")
            return self.serial

    buf, old = io.StringIO(), (sidecar.Adb, sidecar.adbmod.find_adb, protocol._out)
    sidecar.Adb, sidecar.adbmod.find_adb, protocol._out = Dev, (lambda e=None: "adb"), buf
    try:
        sidecar.cmd_detect(argparse.Namespace(adb=None))
    finally:
        sidecar.Adb, sidecar.adbmod.find_adb, protocol._out = old
    devs = json.loads(buf.getvalue().splitlines()[-1])["devices"]
    check("a phone that drops out doesn't hide the others", [(d["serial"], d["state"]) for d in devs] == [("GOOD", "device"), ("GONE", "offline")], devs)


if __name__ == "__main__":
    for t in (test_input, test_parsing, test_pair, test_connect, test_detect, test_phone_reading):
        t()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    sys.exit(1 if FAIL else 0)
