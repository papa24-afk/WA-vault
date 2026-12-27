"""WA-Vault backing up and restoring a connected iPhone itself (no Apple Devices buttons), without a real iPhone.

    python sidecar/tests/test_iphone_direct.py      (from the wa-vault folder, with the sidecar's venv)

The "connected iPhone" is a fake: iphone.device returns made-up facts, iphone.backup copies a complete synthetic
backup (real keybag, encrypted files), and iphone.restore records what it was given and writes into the backup
folder the way a phone may (status files), so the test can prove the archive's saved backup never changes.
"""
import argparse
import hashlib
import io
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / ".deps")]
import sidecar  # noqa: E402
from wavault import iphone, protocol, testdata as td  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  — ' + str(detail)) if detail and not cond else ''}")


def run(fn, ns):
    buf = io.StringIO()
    protocol._out = buf
    err = None
    try:
        rc = fn(ns)
    except Exception as e:  # noqa: BLE001
        rc, err = 1, e
    finally:
        protocol._out = sys.stdout
    return rc, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()], err


def tree_hash(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def stages(ev, status="active"):
    return [e["stage"] for e in ev if e["type"] == "stage" and e["status"] == status]


tmp = Path(tempfile.mkdtemp(prefix="wv-direct-"))
UDID = "00008101-0000SELFTEST0002E"
SOURCE, _ = td.iphone_backup_rich(tmp / "phone", int(time.time() * 1000), udid=UDID)
INFO = {"udid": UDID, "name": "Esi's iPhone", "product": "iPhone13,2", "ios": "18.2", "encrypted": True,
        "findMy": False, "whatsapp": True, "whatsappBusiness": False, "usedBytes": 1000}
calls: dict = {}


def fake_device(udid=None):
    calls["device"] = udid
    return dict(INFO)


def fake_backup(udid, dest_root, progress):
    calls["backup"] = udid
    if calls.get("fail_backup"):
        (Path(dest_root) / udid).mkdir(parents=True, exist_ok=True)
        raise iphone.IphoneError("The iPhone disconnected. Keep it plugged in and unlocked, then try again.", "dropped")
    progress(50, "50%")
    shutil.copytree(SOURCE, Path(dest_root) / udid)
    return Path(dest_root) / udid


def fake_restore(udid, backup_root, source, password, progress):
    root = Path(backup_root) / source
    calls["restore"] = {"udid": udid, "root": Path(backup_root), "source": source, "password": password,
                        "tree": tree_hash(root)}
    # What a phone may write during a restore: status files in the backup folder.
    (root / "Status.plist").write_bytes(b"written by the phone")
    with open(root / "Manifest.plist", "ab") as f:
        f.write(b"!")
    progress(60, "60%")
    if calls.get("fail_restore"):
        raise iphone.IphoneError("The iPhone disconnected. Keep it plugged in and unlocked, then try again.", "dropped")


def backup_ns(out, **kw):
    base = dict(platform="ios", out=str(out), variant="whatsapp", engine="builtin", secret_stdin=False,
                secret=td.PASSWORD, media=True, keep_db=True, adb=None, serial=None, skip_statuses=True,
                local_backup=None, local_media=None, ios_backup=None, contacts_vcf=None, country_code="",
                keep_ios_backup=True, from_iphone=True, udid=None)
    base.update(kw)
    return argparse.Namespace(**base)


def restore_ns(job, **kw):
    base = dict(job=str(job), adb=None, serial=None, variant=None, media=True, to_iphone=True, udid=None,
                secret_stdin=False, secret=td.PASSWORD)
    base.update(kw)
    return argparse.Namespace(**base)


real = (iphone.device, iphone.backup, iphone.restore)
iphone.device, iphone.backup, iphone.restore = fake_device, fake_backup, fake_restore
try:
    # ============================================================== 1. backup over the cable
    print("1) Back up a connected iPhone (keep a restorable copy)")
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out1"))
    done = next((e for e in ev if e["type"] == "done"), None)
    check("finished", rc == 0 and done is not None, err)
    check("stages: backup first, no separate copy step", stages(ev) == ["backup", "decrypt", "extract_db", "pull_media", "export"],
          stages(ev))
    job = Path(done["jobDir"]) if done else tmp
    man = json.loads((job / "manifest.json").read_text(encoding="utf-8")) if done else {}
    dev = man.get("device", {})
    check("the backup is the archive's restorable copy", dev.get("iosBackupCopy") == f"iPhoneBackup/{UDID}"
          and (job / "iPhoneBackup" / UDID / "Manifest.db").is_file())
    check("manifest says encrypted and where it came from", dev.get("encrypted") is True and "connected iPhone" in man.get("source", ""))
    check("chats read from it", done and done["stats"]["messages"] > 0 and (job / "index.html").is_file(), done and done["stats"])
    check("restorable copy identical to what the phone sent", tree_hash(job / "iPhoneBackup" / UDID) == tree_hash(SOURCE))

    print("2) Without a restorable copy")
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out2", keep_ios_backup=False))
    d2 = next((e for e in ev if e["type"] == "done"), None)
    check("finished and the full backup is removed", rc == 0 and d2 and not (Path(d2["jobDir"]) / "iPhoneBackup").exists(), err)
    m2 = json.loads((Path(d2["jobDir"]) / "manifest.json").read_text(encoding="utf-8")) if d2 else {}
    check("not offered for restore", "iosBackupCopy" not in m2.get("device", {}))

    print("3) Guards before the long backup")
    calls.clear()
    INFO["whatsapp"] = False
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out3"))
    check("WhatsApp missing: stops, no backup, no folder", rc == 1 and "isn't installed" in str(err) and "backup" not in calls
          and not (tmp / "out3").exists(), err)
    INFO["whatsapp"] = True
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out3", secret=""))
    check("encrypted iPhone without password: stops before the backup", rc == 1 and getattr(err, "kind", "") == "password"
          and "backup" not in calls, err)
    calls["fail_backup"] = True
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out3"))
    check("backup fails half-way: error, half-made folder removed", rc == 1 and "disconnected" in str(err)
          and not any((tmp / "out3").iterdir()), err)
    calls.pop("fail_backup")

    print("4) Wrong password: the long backup is kept for a retry")
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out4", secret="wrong password"))
    jobs4 = list((tmp / "out4").iterdir())
    kept = jobs4[0] / "iPhoneBackup" / UDID if jobs4 else None
    check("stops with a password error", rc == 1 and "password" in str(err).lower(), err)
    check("backup kept, nothing else", kept is not None and (kept / "Manifest.db").is_file()
          and [p.name for p in jobs4[0].iterdir()] == ["iPhoneBackup"])
    check("says where it is", any(str(kept) in e.get("message", "") for e in ev if e["type"] == "log" and e["level"] == "warn"))
    rc, ev, err = run(sidecar.cmd_backup, backup_ns(tmp / "out4b", from_iphone=False, ios_backup=str(kept)))
    check("retry from that folder works without the phone", rc == 0 and any(e["type"] == "done" for e in ev), err)

    # ============================================================== 5. restore straight onto the iPhone
    print("5) Restore the iPhone directly from the archive")
    saved = job / "iPhoneBackup" / UDID
    before = tree_hash(saved)
    calls.clear()
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job))
    rd = next((e for e in ev if e["type"] == "done"), None)
    check("finished", rc == 0 and rd and rd.get("direct") is True and rd.get("iphone") == "Esi's iPhone", err)
    check("stages", stages(ev) == ["check", "prepare", "restore"], stages(ev))
    r = calls.get("restore", {})
    check("restored from the saved backup's contents, with its password", r.get("tree") == before
          and r.get("source") == UDID and r.get("password") == td.PASSWORD and r.get("udid") == UDID, {k: v for k, v in r.items() if k != "tree"})
    check("restore ran from a staging copy, not the saved backup", r.get("root") and r["root"] != saved.parent)
    check("saved backup unchanged although the phone wrote status files", tree_hash(saved) == before)
    check("staging copy removed", not list(job.glob(".wv-restore-*")))
    m5 = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
    check("restore recorded in the archive", m5.get("restores") and m5["restores"][-1]["iphone"] == "Esi's iPhone")
    check("no Apple Devices step: nothing copied to MobileSync", not any(e.get("target") for e in ev if e["type"] == "done"))

    print("6) Restore guards (nothing sent to the phone)")
    calls.clear()
    INFO["findMy"] = True
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job))
    check("Find My on: refused", rc == 1 and getattr(err, "kind", "") == "findmy" and "restore" not in calls, err)
    INFO["findMy"] = False
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job, secret=""))
    check("encrypted backup without password: refused", rc == 1 and getattr(err, "kind", "") == "password" and "restore" not in calls, err)
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job, secret="not the password"))
    check("wrong password: refused before anything is sent", rc == 1 and getattr(err, "kind", "") == "password"
          and "isn't this backup's password" in str(err) and "restore" not in calls and not list(job.glob(".wv-restore-*")), err)
    INFO["ios"] = "17.6"
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job))
    check("backup newer than the iPhone's iOS: refused with what to do", rc == 1 and "Software Update" in str(err)
          and "restore" not in calls, err)
    INFO["ios"] = "18.2"
    INFO["udid"], INFO["name"] = "00008101-0000OTHERPHONE01E", "New iPhone"
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job))
    check("onto a different iPhone: allowed, with a note", rc == 0 and calls.get("restore", {}).get("udid") == INFO["udid"]
          and calls["restore"]["source"] == UDID
          and any("being restored onto New iPhone" in e.get("message", "") for e in ev if e["type"] == "log"), err)
    INFO["udid"], INFO["name"] = UDID, "Esi's iPhone"
    calls.clear()
    calls["fail_restore"] = True
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(job))
    check("phone drops mid-restore: error, saved backup intact, staging removed", rc == 1 and "disconnected" in str(err)
          and tree_hash(saved) == before and not list(job.glob(".wv-restore-*")), err)
    calls.pop("fail_restore")
    rc, ev, err = run(sidecar.cmd_restore, restore_ns(Path(d2["jobDir"])))
    check("archive without a restorable copy: explains", rc == 1 and "restorable" in str(err), err)

    print("7) Apple Devices route still there (without --to-iphone)")
    import os
    sandbox = tmp / "home"
    old = {k: os.environ.get(k) for k in ("USERPROFILE", "APPDATA")}
    os.environ["USERPROFILE"], os.environ["APPDATA"] = str(sandbox / "home"), str(sandbox / "appdata")
    try:
        rc, ev, err = run(sidecar.cmd_restore, restore_ns(job, to_iphone=False))
        d7 = next((e for e in ev if e["type"] == "done"), None)
        check("copies the backup for Apple Devices", rc == 0 and d7 and Path(d7["target"]).is_dir()
              and str(sandbox) in d7["target"], err)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
finally:
    iphone.device, iphone.backup, iphone.restore = real

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
