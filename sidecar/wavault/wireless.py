"""Wireless debugging (Android 11+): find, pair and connect to phones over the local Wi-Fi.

The phone shows two different addresses, which is what usually trips people up:
  * "Pair device with pairing code" shows a one-time address + 6-digit code (adb pair)
  * the Wireless debugging screen itself shows the address to connect to   (adb connect)
ADB discovers both over mDNS, so normally the user only types the code. Networks that block
mDNS (guest Wi-Fi, some routers) still work by typing the addresses.

Traffic stays on the local network and is TLS-encrypted by ADB.
"""
from __future__ import annotations

import ipaddress
import re
import subprocess
import time
from typing import Optional

from .adb import NO_WINDOW, Adb, AdbError

PAIRING, CONNECT = "_adb-tls-pairing._tcp", "_adb-tls-connect._tcp"
SERVICE_RE = re.compile(r"^(.+?)\s+(_adb[\w-]*\._tcp)\.?\s+(\d+\.\d+\.\d+\.\d+:\d+)\s*$")
AUTO_CONNECT_WAIT = 10  # seconds for the phone to appear after pairing

SAME_WIFI = "Make sure the phone and this PC are on the same Wi-Fi and Wireless debugging is still on."


def parse_address(text: str) -> str:
    """'192.168.1.5:37099' -> itself; anything else is rejected before it reaches adb."""
    host, _, port = (text or "").strip().partition(":")
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        raise AdbError("That isn't a valid address. Copy it from the phone, like 192.168.1.5:37099.") from None
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise AdbError("The address needs the port too, like 192.168.1.5:37099. The phone shows it after the colon.")
    return f"{host}:{int(port)}"


def parse_code(text: str) -> str:
    code = re.sub(r"\s", "", text or "")
    if not re.fullmatch(r"[0-9]{6}", code):
        raise AdbError("The pairing code is the 6 digits shown on the phone.")
    return code


def parse_services(out: str) -> dict[str, list[dict]]:
    """`adb mdns services` -> {"pairing": [...], "connect": [...]}, each {name, address}."""
    found: dict[str, list[dict]] = {"pairing": [], "connect": []}
    for line in out.splitlines():
        m = SERVICE_RE.match(line)
        if not m:
            continue
        kind = {PAIRING: "pairing", CONNECT: "connect"}.get(m.group(2))
        entry = {"name": m.group(1), "address": m.group(3)}
        if kind and entry not in found[kind]:
            found[kind].append(entry)
    return found


def discover(adb: Adb) -> dict[str, list[dict]]:
    try:
        return parse_services(adb.run("mdns", "services", timeout=15, check=False))
    except AdbError:
        return {"pairing": [], "connect": []}


def pair(adb: Adb, address: str, code: str) -> Optional[str]:
    """Pair and return the phone's mDNS name (guid). The code goes over stdin, never argv."""
    try:
        res = subprocess.run([adb.path, "pair", address], input=code + "\n", capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=40, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise AdbError(f"The phone didn't answer. {SAME_WIFI}") from None
    out = f"{res.stdout}\n{res.stderr}"
    if "successfully paired" in out.lower():
        m = re.search(r"\[guid=([^\]]+)\]", out)
        return m.group(1) if m else None
    low = out.lower()
    if "wrong password" in low or "pairing code" in low.replace("enter pairing code", ""):
        raise AdbError("The phone rejected the code. Tap “Pair device with pairing code” again for a new one.")
    raise AdbError("Pairing failed. The code and address change every time the phone's pairing window opens, so keep "
                   f"it open and use the ones shown now. {SAME_WIFI}")


def connect(adb: Adb, address: str) -> str:
    """`adb connect` exits 0 even when it fails, so the text decides. Returns the device serial."""
    try:
        out = adb.run("connect", address, timeout=30, check=False).strip()
    except AdbError:
        raise AdbError(f"The phone didn't answer at {address}. {SAME_WIFI}") from None
    if re.search(r"^(already )?connected to ", out, re.M):
        return address
    if "failed to authenticate" in out or "failed to connect" in out:
        raise AdbError("The phone didn't accept the connection. If this PC isn't paired with it yet, pair it with a code first.")
    raise AdbError(f"Nothing answered at {address}. Use the address at the top of the Wireless debugging screen "
                   f"(not the one in the pairing window). {SAME_WIFI}")


def _online(adb: Adb, guid: Optional[str], host: str) -> Optional[str]:
    """Serial of the just-paired phone if adb already connected to it by itself."""
    for d in adb.devices():
        s = d["serial"]
        if d["state"] == "device" and ((guid and s.startswith(guid)) or s.startswith(host + ":")):
            return s
    return None


def connect_after_pairing(adb: Adb, guid: Optional[str], host: str, wait: float = AUTO_CONNECT_WAIT) -> Optional[str]:
    """ADB usually connects to a newly paired phone on its own; otherwise use the address it announces.
    None means the phone wasn't discoverable and the user has to type the connect address."""
    end = time.monotonic() + wait
    while True:
        serial = _online(adb, guid, host)
        if serial:
            return serial
        for s in discover(adb)["connect"]:
            if (guid and s["name"].startswith(guid)) or s["address"].startswith(host + ":"):
                try:
                    return connect(adb, s["address"])
                except AdbError:
                    pass  # still starting up, or a stale announcement: keep trying until time runs out
        if time.monotonic() >= end:
            return None
        time.sleep(1)
