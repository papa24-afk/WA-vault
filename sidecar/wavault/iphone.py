"""Control a connected iPhone through Apple's own device service, using pymobiledevice3.

Apple Devices (Microsoft Store) and iTunes install Apple's driver and device service, which listens on
127.0.0.1:27015 and speaks usbmux (WA-Vault's Rust side installs Apple Devices on request: apple.rs). Through it WA-Vault reads the phone's basic facts (name, iOS,
backup encryption, Find My, storage, whether WhatsApp is installed) and drives mobilebackup2, the
same service Apple Devices uses for Back Up Now and Restore Backup.

pymobiledevice3 is GPL-3.0-or-later; see the README's licence note.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Callable, Optional

WHATSAPP = {"whatsapp": "net.whatsapp.WhatsApp", "business": "net.whatsapp.WhatsAppSMB"}
Progress = Callable[[float, str], None]
Log = Callable[[str, str], None]  # (level, message)


class IphoneError(RuntimeError):
    def __init__(self, message: str, kind: str = "iphone"):
        super().__init__(message)
        self.kind = kind


def _friendly(e: BaseException) -> IphoneError:
    """Turn pymobiledevice3 / socket errors into something a person can act on."""
    if isinstance(e, IphoneError):
        return e
    name, text = type(e).__name__, str(e)
    low = text.lower()
    if isinstance(e, (ConnectionRefusedError,)) or name in ("ConnectionFailedToUsbmuxdError", "MuxException"):
        return IphoneError("Apple's iPhone driver isn't running. Go back, click Find iPhone, and WA-Vault offers "
                           "to install or start it.", "service")
    if name in ("NoDeviceConnectedError", "DeviceNotFoundError"):
        return IphoneError("No iPhone found. Connect it with a cable and unlock it.", "missing")
    if name == "PairingDialogResponsePendingError":
        return IphoneError("Tap Trust on the iPhone and enter its passcode, then try again.", "trust")
    if name == "UserDeniedPairingError":
        return IphoneError("The iPhone said Don't Trust. Unplug it, plug it back in and tap Trust.", "trust")
    if name in ("PasswordRequiredError", "NotTrustedError", "NotPairedError", "InvalidHostIDError", "FatalPairingError"):
        return IphoneError("Unlock the iPhone (and tap Trust if it asks), then try again.", "locked")
    if name == "NotEnoughDiskSpaceError":
        return IphoneError(f"There isn't enough free space: {text}", "space")
    if name == "InvalidBackupPasswordError" or "password" in low and "incorrect" in low:
        return IphoneError("Incorrect iPhone backup password.", "password")
    if "find my" in low or "fmip" in low or "'ErrorCode': 211" in text:
        return IphoneError("Turn off Find My on the iPhone (Settings → your name → Find My → Find My iPhone), then try again.", "findmy")
    if name in ("ConnectionTerminatedError", "ConnectionAbortedError", "BrokenPipeError", "ConnectionResetError"):
        return IphoneError("The iPhone disconnected. Keep it plugged in and unlocked, then try again.", "dropped")
    return IphoneError(f"{text or name}", "iphone")


def _run(coro):
    try:
        return asyncio.run(coro)
    except IphoneError:
        raise
    except Exception as e:  # noqa: BLE001 - everything the library raises gets a readable message
        raise _friendly(e) from e


def forward_logs(log: Log) -> None:
    """Show pymobiledevice3's own messages (e.g. "enter the device passcode") in WA-Vault's log."""
    class _H(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            msg = record.getMessage()
            if "passcode" in msg.lower():
                log("warn", "Enter your iPhone passcode on the phone to let the backup continue.")
            elif record.levelno >= logging.WARNING:
                log("warn", msg)
            else:
                log("debug", msg)

    lg = logging.getLogger("pymobiledevice3")
    lg.setLevel(logging.INFO)
    lg.addHandler(_H())
    lg.propagate = False


async def _connect(udid: Optional[str] = None, pair_timeout: Optional[float] = None):
    from pymobiledevice3.lockdown import create_using_usbmux
    return await create_using_usbmux(serial=udid, autopair=True, pair_timeout=pair_timeout, label="WA-Vault")


async def _value(ld, domain: Optional[str] = None, key: Optional[str] = None):
    try:
        return await ld.get_value(domain, key)
    except Exception:  # noqa: BLE001 - optional facts: unknown is fine
        return None


async def _facts(ld) -> dict:
    from pymobiledevice3.services.installation_proxy import InstallationProxyService

    vals = await _value(ld) or {}
    disk = await _value(ld, "com.apple.disk_usage") or {}
    total = disk.get("TotalDataCapacity") or disk.get("TotalDiskCapacity") or 0
    free = disk.get("TotalDataAvailable") or disk.get("AmountDataAvailable") or 0
    fmip = await _value(ld, "com.apple.fmip", "IsAssociated")
    apps = {}
    try:
        async with InstallationProxyService(lockdown=ld) as ip:
            apps = await ip.get_apps(application_type="User", bundle_identifiers=list(WHATSAPP.values())) or {}
    except Exception:  # noqa: BLE001
        apps = None
    return {
        "udid": vals.get("UniqueDeviceID") or ld.udid, "name": vals.get("DeviceName") or "iPhone",
        "product": vals.get("ProductType") or "", "ios": vals.get("ProductVersion") or "",
        "encrypted": bool(await _value(ld, "com.apple.mobile.backup", "WillEncrypt")),
        "findMy": None if fmip is None else bool(fmip),
        "whatsapp": None if apps is None else WHATSAPP["whatsapp"] in apps,
        "whatsappBusiness": None if apps is None else WHATSAPP["business"] in apps,
        "usedBytes": max(0, int(total) - int(free)) if total else None,
    }


async def _detect() -> dict:
    from pymobiledevice3 import usbmux
    try:
        devices = await usbmux.list_devices()
    except Exception as e:  # noqa: BLE001
        err = _friendly(e)
        if err.kind == "service" or isinstance(e, OSError):
            return {"service": False, "devices": [], "message": _friendly(ConnectionRefusedError()).args[0]}
        raise err from e
    out, seen = [], set()
    for d in sorted(devices, key=lambda d: d.connection_type != "USB"):  # cable first
        if d.serial in seen:
            continue
        seen.add(d.serial)
        entry = {"udid": d.serial, "connection": d.connection_type, "state": "ready"}
        try:
            ld = await _connect(d.serial)
            try:
                entry.update(await _facts(ld))
            finally:
                await ld.close()
        except Exception as e:  # noqa: BLE001 - one phone that needs attention shouldn't hide the others
            err = _friendly(e)
            entry.update(state=err.kind, message=err.args[0])
        out.append(entry)
    return {"service": True, "devices": out}


def detect() -> dict:
    """Connected iPhones with what the transfer needs to know. Read-only."""
    return _run(_detect())


def device(udid: Optional[str]) -> dict:
    """Facts for one phone (the first one when udid is None); raises when it can't be used."""
    async def go():
        ld = await _connect(udid)
        try:
            return await _facts(ld)
        finally:
            await ld.close()
    return _run(go())


def backup(udid: Optional[str], dest_root: Path, progress: Progress) -> Path:
    """Full backup into dest_root/<udid>, exactly as Apple Devices would make it. Returns that folder."""
    from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service

    async def go():
        ld = await _connect(udid)
        try:
            async with Mobilebackup2Service(ld) as mb:
                await mb.backup(full=True, backup_directory=dest_root,
                                progress_callback=lambda p: progress(float(p or 0), f"{float(p or 0):.0f}%"))
            return dest_root / ld.udid
        finally:
            await ld.close()
    dest_root.mkdir(parents=True, exist_ok=True)
    return _run(go())


def restore(udid: Optional[str], backup_root: Path, source: str, password: str, progress: Progress) -> None:
    """Restore backup_root/<source> onto the phone the way Apple Devices' Restore Backup does: apps
    listed in the backup are re-created from the App Store if needed, the phone's current settings
    are kept, and it restarts at the end."""
    from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service
    import plistlib

    manifest = plistlib.loads((backup_root / source / "Manifest.plist").read_bytes())
    if manifest.get("IsEncrypted") and not password:
        # pymobiledevice3 would just log this and return, which would look like success.
        raise IphoneError("This backup is encrypted. Enter the iPhone backup password.", "password")

    async def go():
        ld = await _connect(udid)
        try:
            async with Mobilebackup2Service(ld) as mb:
                await mb.restore(backup_directory=backup_root, system=False, reboot=True, copy=False, settings=True,
                                 remove=False, password=password, source=source, skip_apps=False,
                                 progress_callback=lambda p: progress(float(p or 0), f"{float(p or 0):.0f}%"))
        finally:
            try:
                await ld.close()
            except Exception:  # noqa: BLE001 - the phone may already be rebooting
                pass
    _run(go())
