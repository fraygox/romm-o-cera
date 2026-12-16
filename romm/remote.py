"""Games sent to this box from RomM's web page ("install on device", RomM 5.4+).

The box is one of its owner's RomM devices (paired with a code to scan: api.device_pair_start) and
says it takes installs. RomM keeps each one asked for until the box claims it; the box queues it as
any download, and tells RomM how it ended: done, already here, or failed and why. A request
cancelled in RomM stops its download here. RomM is the list of what's asked for (a claim gives
every request the box still holds); what's kept here is only which of them the box queued, so
it can tell "done" from "was here already" and notice one that was cancelled."""
import json
import os
import threading
import time
import uuid

from . import core as _core, i18n as _i18n

REMOTE_EVERY = 30             # seconds between claims (RomM shows a device as online for 90 s after one)
# A request RomM no longer lists: cancelled there when it's younger than this, else run out (RomM
# drops one after DEVICE_INSTALL_REQUEST_TTL_DAYS, a day at the least): its download goes on.
REMOTE_CANCEL_WITHIN = 24 * 3600
REMOTE_KEYS = ("id", "name", "fs_name", "fs_name_no_ext", "fs_size_bytes", "platform_id", "platform_slug")
_remote_lock = threading.Lock()


def remote_store_path():
    return os.path.join(_core.DATA_DIR, "remote-installs.json")


def remote_load():
    """{request id: {"rom": {...}, "system", "at"}}: the installs this box queued and hasn't
    told RomM the end of."""
    try:
        with open(remote_store_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in got.items()
            if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("rom"), dict)
            and isinstance(v["rom"].get("id"), int) and isinstance(v.get("system"), str)} if isinstance(got, dict) else {}


def remote_save(records):
    with _remote_lock:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        _core.atomic_write_json(remote_store_path(), records)


def remote_record(rom, system, now=None):
    return {"rom": {k: rom.get(k) for k in REMOTE_KEYS}, "system": system, "at": time.time() if now is None else now}


def new_device_uid():
    """This box's own id for RomM, made once and kept in config.json: pairing again keeps its device."""
    return "romm-o-cera-" + uuid.uuid4().hex


def remote_plan(taken, records, job_for, installed, now=None):
    """What to do about the installs RomM says this box holds (taken: installs_claim's) given the
    ones it queued before (records: remote_load's). job_for(rom id) -> its download (a Job) or
    None; installed(rom, system) -> it's on the box.

    Returns (new, reports, cancels, gone):
      new      requests seen for the first time: look the game up, then remote_first decides
      reports  [(request id, status, reason)] to tell RomM, a record's download having ended
      cancels  [(request id, job)] cancelled in RomM while still downloading here
      gone     request ids to forget (RomM no longer lists them)"""
    now = time.time() if now is None else now
    new, reports, cancels, gone = [], [], [], []
    held = set()
    for req in taken:
        rid = req["id"]
        held.add(rid)
        rec = records.get(rid)
        if rec is None:
            new.append(req)
            continue
        j = job_for(rec["rom"]["id"])
        if j is not None and (j.active or j.state == j.PAUSED):
            continue                                   # still on its way
        if installed(rec["rom"], rec["system"]):
            reports.append((rid, "done", None))
        elif j is not None and j.state == j.FAILED:
            reports.append((rid, "failed", j.message or _i18n.tr("The download failed")))
        else:
            reports.append((rid, "failed", _i18n.tr("Cancelled on the box")))
    for rid, rec in records.items():
        if rid in held:
            continue
        gone.append(rid)
        j = job_for(rec["rom"]["id"])
        if j is not None and (j.active or j.state == j.PAUSED) and now - (rec.get("at") or 0) < REMOTE_CANCEL_WITHIN:
            cancels.append((rid, j))
    return new, reports, cancels, gone


def remote_first(req, rom, system, job, here):
    """A request seen for the first time, its game looked up (rom: RomM's record, None when RomM
    has no such game for this token; system: where it goes on the box, None when nowhere; job: its
    download if it has one; here: it's on the box). ("report", status, reason), ("adopt",) for one
    already downloading, or ("queue",)."""
    if rom is None:
        return "report", "failed", _i18n.tr("RomM has no such game for this box's token")
    if not system:
        if rom.get("platform_slug"):
            return "report", "failed", _i18n.tr("This box has no system that plays %s games") % rom["platform_slug"]
        return "report", "failed", _i18n.tr("This box has no system that plays these games")
    if job is not None and (job.active or job.state == job.PAUSED):
        return ("adopt",)
    if here:
        return "report", "already_installed", None
    if rom.get("missing_from_fs") is True:
        return "report", "failed", _i18n.tr("RomM has no file for it any more (missing from its library)")
    return ("queue",)
