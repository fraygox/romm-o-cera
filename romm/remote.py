"""Games sent to this box from RomM's web page ("install on device", RomM 5.4+).

The box is one of its owner's RomM devices (paired with a code to scan: api.device_pair_start) and
says it takes installs. RomM keeps each one asked for until the box claims it; the box queues it as
any download, and tells RomM how it ended: done, already here, or failed and why. A request
cancelled in RomM stops the download the box queued for it (that very one, and only while nobody on
the box has asked for the game since). RomM is the list of what's asked for (a claim gives
every request the box still holds); what's kept here is only which of them the box queued, so
it can tell "done" from "was here already" and notice one that was cancelled. A request can name
an update or DLC with the game: RomM is told "done" or "already here" only once those are on the box
too (remote_account, remote_settle), and "failed" at once for one that can't come."""
import collections
import json
import os
import shutil
import subprocess
import threading
import time
import uuid

from . import (core as _core, config as _config, i18n as _i18n, api as _api, library as _library, extras as _extras, es as _es,
               tracked as _tracked, downloader as _downloader)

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
    told RomM the end of. With "files" (ids) and "names" (_named_key's) when the request named
    update or DLC files the box fetches (remote_account), and "job": the download the box queued for it
    (its Job.uid; none for a request that found the game downloading already, which is the player's)."""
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


def _named_key(f):
    """What tells one of a game's update and DLC files (remote_account's) from the others when RomM
    lists it under another id: its category, the title it's part of (a Wii U title's folder) and
    its name."""
    return "%s/%s/%s" % (f.get("category"), f.get("group") or "", f.get("file_name"))


def remote_record(rom, system, now=None, files=None, job=None):
    """files: the update and DLC files the request names that the box fetches (remote_account's).
    job: the download queued for it (its Job.uid)."""
    rec = {"rom": {k: rom.get(k) for k in REMOTE_KEYS}, "system": system, "at": time.time() if now is None else now}
    if job:
        rec["job"] = job
    if files:
        rec["files"] = sorted(f["id"] for f in files)
        rec["names"] = sorted(_named_key(f) for f in files)
    return rec


# What a request named, and what becomes of it. One accounting (remote_account) for both sides: what is
# asked of the downloader (remote_ask) and what RomM is told (remote_first, remote_settle). The table
# is in docs/development.md ("A game sent from RomM with update or DLC files"); tests/test_remote_table.py
# has a row for each line of it.

Named = collections.namedtuple("Named", "files lost absent gone")


def _what(f):
    """The name a file is said by: its own, or its title's folder (a Wii U title is hundreds of files)."""
    return os.path.basename(f.get("group") or "") or f["file_name"]


def remote_account(rom, system, cfg, ids, names=None):
    """Every file a request named, accounted for: by id (ids: the request's "file_ids", or its record's
    "files") and, for a request kept since, by what it was noted as (names: the record's "names",
    _named_key's). rom: RomM's record of the game now. Returns Named:

      files   RomM's files that answer it, of the update and DLC this box fetches
              (extras.romm_extra_files' choice), one RomM has lost from its disk included
      lost    the ids of those of `files` RomM has lost from its disk (present()'s "_lost_extras")
      absent  those of `files` that aren't on the box and can still come
      gone    what can't come and isn't on the box, by name: a file RomM has lost from its disk, or one
              it lists no more at all ("" when nothing says its name: an id alone). A request with
              any of these is never done.

    A file is the one named when RomM lists it under that id, or (names) under that category and name
    with another id: RomM may give a game's files new ids when it scans its library again. A named
    update that RomM still lists and that isn't the one the box takes (an older one; the box takes the
    newest) stands for the update the box takes of those RomM still has on its disk: the game with its
    update is what was asked for. One RomM lists no more at all stands for nothing, and nothing stands
    for it: with only others left it is gone (an older one fetched in its place isn't what was asked
    for; extras.extras_still holds a download to the same). A file named that RomM lists and the box
    doesn't fetch (the game's own, a manual, a kind the system's emulator can't take) is no part of
    this: the game alone answers it. One listed no more is looked for on the box under its noted name
    (a Wii U title's files are known by RomM's list of them alone, so that one can't be found here).
    An id that matches nothing in RomM's list with no name noted (a request first seen, a record of an
    earlier version) is gone, on a system whose update and DLC the app fetches: nothing says it wasn't one."""
    ids = {i for i in ids if isinstance(i, int)} if isinstance(ids, list) else set()
    names = [n for n in names if isinstance(n, str)] if isinstance(names, list) else []
    if not ids or system not in _extras.EXTRAS_SYSTEMS:
        return Named([], set(), [], [])
    marked = [f for f in rom.get("_lost_extras") or [] if isinstance(f, dict)]
    full = dict(rom, files=list(rom.get("files") or []) + marked) if marked else rom
    every = _extras.extras_listed(full, system)
    mine = lambda f: f["id"] in ids or _named_key(f) in names        # noqa: E731
    files = [f for f in _extras.romm_extra_files(full, system, cfg) if mine(f)]
    if not any(f["category"] == "update" for f in files) and any(f["category"] == "update" and mine(f) for f in every):
        files = [f for f in _extras.romm_extra_files(rom, system, cfg) if f["category"] == "update"] + files
    lost = {f.get("id") for f in marked} & {f["id"] for f in files}
    short = _extras.extras_missing(rom, files, system) if files else []
    gone = list(dict.fromkeys(_what(f) for f in short if f["id"] in lost))
    if names:
        keys = {_named_key(f) for f in every}
        spare = [f for f in every if f["id"] in ids and _named_key(f) not in names]   # (named anew in RomM, the same row)
        for key in names:
            if key in keys:
                continue
            category, _, rest = key.partition("/")
            group, _, name = rest.rpartition("/")
            same = next((f for f in spare if f["category"] == category), None)
            if same is not None:
                spare.remove(same)
                continue
            f = {"category": category, "file_name": name}
            if group or not name or category not in _extras.EXTRAS_CATEGORIES or _extras.extras_missing(rom, [f], system):
                what = os.path.basename(group) or name
                if what not in gone:
                    gone.append(what)
    elif isinstance(rom.get("files"), list):
        listed = {f.get("id") for f in full["files"] if isinstance(f, dict)}
        if ids - listed:
            gone.append("")
    return Named(files, lost, [f for f in short if f["id"] not in lost], gone)


def _cant(name):
    """Why a request isn't done: a file it named can't come (remote_account's gone)."""
    if name:
        return _i18n.tr("RomM has no file for %s any more (missing from its library)") % name
    return _i18n.tr("RomM no longer lists a file that was asked for with it")


def remote_settle(rom, system, cfg, ids, names=None, job=None, asked=True):
    """What becomes of a request that named update or DLC files (ids, names: its record's "files" and
    "names") once its game is on the box and no download of it is under way. rom: RomM's record now;
    job: the game's latest download (None when it's no longer listed); asked: its files were asked of
    the downloader (with the game, or by themselves since). Returns (remote_account's, what, why):

      "done"    every file it named is on the box
      "failed"  why: a file can't come (said before anything else: sending it again changes nothing);
                else its download was cancelled; else what its download said (a warning, a failure);
                else the file that isn't on the box
      "fetch"   they were never asked for (the game was downloading already when the request came, as
                the game alone: remote_first's "adopt") and that download ended well, or is no longer
                listed: fetching them by themselves is what's left to do"""
    n = remote_account(rom, system, cfg, ids, names)
    if n.gone:
        return n, "failed", _cant(n.gone[0])
    if not n.absent:
        return n, "done", None
    if job is not None and job.state == job.CANCELLED:
        return n, "failed", _i18n.tr("Cancelled on the box")
    said = job is not None and (getattr(job, "warn", "") or (job.state == job.FAILED and job.message))
    if said:
        return n, "failed", said
    if not asked and (job is None or job.state == job.DONE):
        return n, "fetch", None
    return n, "failed", _i18n.tr("%s isn't on the box") % _what(n.absent[0])


def remote_named(rom, system, cfg, ids, names=None):
    """(remote_account's files, its lost)."""
    n = remote_account(rom, system, cfg, ids, names)
    return n.files, n.lost


def remote_short(rom, system, cfg, ids, job=None, names=None):
    """Why a request whose files were asked for isn't done (remote_settle's), None when it is."""
    return remote_settle(rom, system, cfg, ids, names, job)[2]


def remote_unasked(rom, system, cfg, ids, job=None, names=None):
    """Fetching the files it named by themselves is what's left to do (remote_settle's "fetch")."""
    return remote_settle(rom, system, cfg, ids, names, job, asked=False)[1] == "fetch"


def remote_ask(rom, named, lost=(), only=False):
    """The game as the downloader is asked for it with the update and DLC files a request names
    (named, lost: remote_account's files and lost): those files and no others (not every DLC RomM has
    for it because one was named), with the game or by themselves (only: the game is here). One RomM has
    lost isn't asked for (it's on the box already, or the request was answered). The game alone when
    none is left."""
    want = _extras.extras_want([f for f in named if f["id"] not in lost])
    return dict(rom, _extras="only" if only else True, _extras_want=want, _extras_named=True) if want else rom


def remote_carried(job, ask):
    """Does a download (job: what Downloader.enqueue gave for ask, remote_ask's) fetch the files asked
    for? Only when the files it set out for ("_extras_want": noted when it was queued or when it started,
    and kept from then on) have every one asked for, by id or by name and category; an update it set out
    for stands for the one asked for (the box takes the newest RomM has, whichever was named:
    extras.extras_still, extras_named). So also for a download of the game with all its update and DLC:
    what it set out for may be older than a DLC RomM lists now. One that has noted none yet takes all the
    box fetches of the game's when it starts. Not carried: they are still to be asked for, once it has ended."""
    rom = job.rom if job is not None else {}
    if not rom.get("_extras"):
        return False
    pin = rom.get("_extras_want")
    if not isinstance(pin, list):
        return True                          # (none noted yet: all the box takes of the game's, as RomM lists them then)
    pin = [w for w in pin if isinstance(w, dict)]
    ids = {w.get("id") for w in pin}
    keys = {_extras._extra_key(w.get("name"), w.get("category")) for w in pin}
    update = any(w.get("category") == "update" for w in pin)
    return all(w["id"] in ids or _extras._extra_key(w.get("name"), w.get("category")) in keys
               or (update and w.get("category") == "update") for w in ask.get("_extras_want") or [])


def remote_unlisted(rec, job=None):
    """remote_settle's why for a request (rec: its record) whose game RomM no longer has, so nothing
    lists the files it named: None when it is done, which is only when every file it named ("names") is
    on the box under its name. Else what its download said (job: the game's latest); else the file that
    isn't here, or, when that can't be told (a Wii U title's files, known by RomM's list of them; a
    record with no names), that RomM has no such game. Never "done" on the game alone."""
    files, known = [], True
    for key in rec.get("names") or []:
        category, _, rest = str(key).partition("/")
        group, _, name = rest.rpartition("/")
        if group or not name or category not in _extras.EXTRAS_CATEGORIES:
            known = False
        else:
            files.append({"category": category, "file_name": name})
    known = known and bool(files)
    missing = _extras.extras_missing(rec["rom"], files, rec["system"]) if files else []
    if known and not missing:
        return None
    if job is not None and job.state == job.CANCELLED:
        return _i18n.tr("Cancelled on the box")
    if job is not None and (getattr(job, "warn", "") or job.state == job.FAILED):
        return getattr(job, "warn", "") or job.message or _i18n.tr("The download failed")
    if not known:
        return _i18n.tr("RomM has no such game for this box's token")
    return _i18n.tr("%s isn't on the box") % missing[0]["file_name"]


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
      cancels  [(request id, job)] cancelled in RomM while the download the box queued for it (its
               record's "job": that very one, Job.uid) is still queued, under way or paused. A download
               the request found there, one the player started since, or one an ask of the player's has
               joined since is none of the request's: left as it is, the record forgotten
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
        elif j is not None and j.state == j.DONE:      # downloaded, and gone again since: nobody cancelled it
            reports.append((rid, "failed", _i18n.tr("%s isn't on the box") % (
                rec["rom"].get("name") or rec["rom"].get("fs_name") or "")))
        else:
            reports.append((rid, "failed", _i18n.tr("Cancelled on the box")))
    for rid, rec in records.items():
        if rid in held:
            continue
        gone.append(rid)
        j = job_for(rec["rom"]["id"])
        if j is not None and (j.active or j.state == j.PAUSED) and now - (rec.get("at") or 0) < REMOTE_CANCEL_WITHIN \
                and rec.get("job") and getattr(j, "uid", None) == rec["job"]:
            cancels.append((rid, j))
    return new, reports, cancels, gone


def remote_first(req, rom, system, job, here, lost=None, more=False):
    """A request seen for the first time, its game looked up (rom: RomM's record, None when RomM
    has no such game for this token; system: where it goes on the box, None when nowhere; job: its
    download if it has one; here: it's on the box; lost: a file the request names that can't come and
    the box hasn't got (remote_account's gone: its name, "" for one nothing names; None when there is
    none); more: it names update or DLC files that aren't on the box and can come). ("report", status, reason), ("adopt",) for one already downloading, ("queue",), or
    ("extras",): the game is here, only the update and DLC it names are fetched."""
    if rom is None:
        return "report", "failed", _i18n.tr("RomM has no such game for this box's token")
    if not system:
        if rom.get("platform_slug"):
            return "report", "failed", _i18n.tr("This box has no system that plays %s games") % rom["platform_slug"]
        return "report", "failed", _i18n.tr("This box has no system that plays these games")
    if lost is not None:  # never "done" or "already here" for a request whose file can't come, and nothing queued for it
        return "report", "failed", _cant(lost)
    if job is not None and (job.active or job.state == job.PAUSED):
        return ("adopt",)
    if here:
        return ("extras",) if more else ("report", "already_installed", None)
    if rom.get("missing_from_fs") is True:
        return "report", "failed", _i18n.tr("RomM has no file for it any more (missing from its library)")
    return ("queue",)


# ------------------------------------------------- one round, for the app and for rb_watch.py

def disc_set_entries(lib, dl, group, items, active=None):
    """One disc set's part of a download: [(rom, system, group)] for enqueue_many, its discs
    already on the box joining the set instead of downloading again. Returns (entries, the
    installed.json error that kept a disc unrecorded or None). active: {rom id: job} of the
    downloads under way (looked up per disc otherwise)."""
    entries, unrecorded = [], None
    for r, system in items:
        j = active.get(r["id"]) if active is not None else dl.job_for(r["id"])
        if j and j.active:
            j.group = group
            continue
        try:
            if lib.is_installed(r, system) and lib.adopt(r, system, group):
                continue
        except _core.RommError as e:         # installed.json can't be written now: it's here all the same
            _core.log("adopt %s: %s" % (r.get("id"), e))
            unrecorded = e
            continue
        if not _api.gone(r):                    # RomM has no file for it any more: never queued
            entries.append((r, system, group))
    return entries, unrecorded


def remote_round(api, did, dl, lib, system_for, slug_for, want=True, tell=None, alive=None, hold=None):
    """One round of the games sent from RomM, start to end, for whoever holds the queue: the app
    while it's open, rb_watch.py while it's closed. Claims what RomM has for this box (device
    did), stops the downloads cancelled there, queues the new ones on dl (a disc as its whole set,
    a game with the update and DLC RomM named), and tells RomM how the earlier ones ended.

    system_for(rom) -> the roms/<system> it goes to or None; slug_for(rom) -> its platform's
    folder name in RomM (a disc set's id). want: Settings' Install from RomM's web page; tell:
    say so to RomM first (True/False), None when it knows. alive() -> False once the connection
    this round began on is gone: it stops where it is. hold() -> True: queue nothing new this
    round (a game is being played: remote_playing); what was sent stays at RomM and is asked for
    again, while cancels and the ends of earlier ones are still dealt with.

    Returns what happened, for whoever tells the player: [("cancelled", job), ("game", rom),
    ("set", group, discs queued), ("unrecorded", error), ("answered", rom or None, status, reason):
    a game sent that isn't downloaded, RomM told "already_installed" or "failed" with the reason;
    remote_answer has the sentence]. RommError: RomM couldn't be asked
    (its status 401/403/404: this box isn't its device any more, or installs are off there)."""
    alive = alive or (lambda: True)
    events = []
    if tell is not None:
        api.device_update(did, capabilities={"remote_install": bool(tell)}, client_version=_core.UA.rpartition("/")[2])
    if not want:
        return events
    taken = api.installs_claim(did)
    if not alive():
        return events
    records = remote_load()
    new, reports, cancels, gone = remote_plan(taken, records, dl.job_for, lib.is_installed)
    if new and hold and hold():
        new = []
    asked = False
    for i, (rid, status, _why) in enumerate(reports):
        rec = records[rid]
        if status != "done" or not rec.get("files"):
            continue
        # it named update or DLC files: done only once those are here too
        if str(rec["rom"]["id"]) in _downloader.pending_installs():
            reports[i] = None                              # they wait to be installed: not ended yet
            continue
        try:
            now, j = api.rom(rec["rom"]["id"]), dl.job_for(rec["rom"]["id"])
            if j is not None and (j.active or j.state == j.PAUSED):
                reports[i] = None                          # one started since the round's first look: waited for
                continue
            n, what, short = remote_settle(now, rec["system"], dl.cfg, rec["files"], rec.get("names"), j, bool(rec.get("asked")))
            if what == "fetch":
                # the game was downloading already when RomM sent it, as the game alone: its update
                # and DLC are fetched by themselves now, as for a game that was here already
                reports[i] = None                          # not ended yet
                if not (hold and hold()):                  # (a game is being played: next round)
                    # (only while the game's downloads are as this look found them, j: one the player queued
                    # since, cancelled or not, is left as it is, and the next round decides from what is there)
                    ask = remote_ask(now, n.files, n.lost, only=True)
                    got = dl.enqueue(ask, rec["system"], seen=dl.seen_as(j))
                    if got is not None and remote_carried(got, ask) and dl.saved():   # (asked once: noted only with the queue that holds it)
                        rec["asked"] = asked = True
                        rec["job"] = got.uid               # the download a cancel in RomM stops, from now
                continue
        except _core.RommError as e:
            if _core.http_status(e) != 404:
                _core.log("remote installs: %s" % e)       # looked at again next round
                reports[i] = None
                continue
            # gone from RomM since: its record can't say which files those are now. What the box knows does
            short = remote_unlisted(rec, dl.job_for(rec["rom"]["id"]))
        if short:
            reports[i] = (rid, "failed", short)
    reports = [r for r in reports if r]
    if asked:
        remote_save(records)
    for rid, j in cancels:
        if dl.cancel_job(j, only=records[rid]["job"]):         # (still that download now, not only when looked at)
            events.append(("cancelled", j))
    for rid in gone:
        records.pop(rid, None)
    if gone:
        remote_save(records)
    roms, sets = {}, {}
    try:
        had = api.rom_batch([req["rom_id"] for req in new])    # all of them in one request, where RomM can
    except _core.RommError:
        had = None                                             # (each asked alone says why, below)
    for req in new:
        try:
            if had is not None and req["rom_id"] not in had:
                roms[req["id"]] = None             # hidden from this token, or deleted
                continue
            rom = roms[req["id"]] = had[req["rom_id"]] if had is not None else api.rom(req["rom_id"])
        except _core.RommError as e:
            if _core.http_status(e) == 404:
                roms[req["id"]] = None             # hidden from this token, or deleted
            else:
                _core.log("remote installs: %s" % e)      # asked again next round
            continue
        if _library.disc_info(rom.get("fs_name_no_ext") or ""):
            # one disc of a set: RomM sends the disc it was asked for, the box gets the game
            discs = _library.find_disc_set(api, rom)[0]
            if discs and len(discs) > 1:
                sets[req["id"]] = discs
    if not alive():
        return events
    if new and hold and hold():
        new = []                # a game started while RomM was asked: nothing was queued or told, the next round has them
    answered, fresh = {}, {}
    for req in new:
        if req["id"] not in roms:
            continue
        rom = roms[req["id"]]
        system = system_for(rom) if rom else None
        j = dl.job_for(rom["id"]) if rom else None
        here = bool(rom and system and lib.is_installed(rom, system))
        named, lost, absent, cant = remote_account(rom, system, dl.cfg, req.get("file_ids")) if rom else Named([], set(), [], [])
        what = remote_first(req, rom, system, j, here, more=bool(absent), lost=cant[0] if cant else None)
        made = None                                # the download queued for it (Job.uid): what a cancel in RomM stops
        if what[0] == "report":
            reports.append((req["id"],) + tuple(what[1:]))
            answered[req["id"]] = ("answered", rom, what[1], what[2])    # nothing downloads: the box says why too
            continue
        if what[0] == "queue" and req["id"] in sets:
            discs = sets[req["id"]]
            group = _library.disc_group(slug_for(rom), discs, _library.set_title(rom))
            entries, unrecorded = disc_set_entries(lib, dl, group, [(r, system) for _, r in discs])
            if entries:
                # (each disc only while its downloads are as they were found: enqueue's seen)
                got = dl.enqueue_many(entries, seen={r["id"]: dl.seen_as(dl.job_for(r["id"])) for r, _, _ in entries})
                made = next((g.uid for g in got if g is not None and g.rom["id"] == rom["id"]), None)
            else:
                dl.save_queue()                    # the discs already downloading may have joined the set
            if unrecorded is not None:
                events.append(("unrecorded", unrecorded))
            events.append(("set", group, len(discs)))
            named = []                             # (a disc set comes as its discs alone)
        elif what[0] in ("queue", "extras"):
            # with its update and DLC when the request names one the box fetches (one RomM has lost
            # is on the box already here, or the request was answered above)
            # (only while the game's downloads are as the look above found them, j: else nothing is
            # queued or noted, and the next round decides from what is there)
            got = dl.enqueue(remote_ask(rom, named, lost, only=what[0] == "extras"), system, seen=dl.seen_as(j))
            if got is None:
                continue
            made = got.uid
            events.append(("game", rom))
        fresh[req["id"]] = remote_record(rom, system, files=named, job=made)
    if fresh and not dl.saved():
        # the queue isn't on disk (a full disk): a downloader that ended here would leave these noted as
        # queued with no download, told to RomM as cancelled on the box. Not noted: RomM gives them again
        _core.log("remote installs: the queue couldn't be saved; %d sent from RomM looked at again next round" % len(fresh))
    elif fresh:
        records.update(fresh)
        remote_save(records)
    ended = []
    for rid, status, reason in reports:
        try:
            api.install_report(did, rid, status, reason)
            ended.append(rid)
            if rid in answered:          # said once RomM has it (a report it refuses is tried each round)
                events.append(answered[rid])
        except _core.RommError as e:
            _core.log("remote installs: %s" % e)          # told again next round
    if ended:
        left = remote_load()
        if any(left.pop(rid, None) for rid in ended):
            remote_save(left)
    return events


# ------------------------------------------- while the app is closed (rb_watch.py, rb_dl.py)
#
# rb_watch.py asks RomM every REMOTE_EVERY seconds whether it has a game for this box, and starts
# rb_dl.py when it has: the one background downloader, which runs these same rounds (remote_hook)
# beside its queue. So a game sent from RomM while the app is closed takes the road any download
# takes after the app exits. A Batocera service (remote_service_set) starts rb_watch.py at boot.

SERVICE = "romm_o_cera"                # /userdata/system/services/<this>: Batocera's own name rules


def app_lock_path():
    return os.path.join(_core.DATA_DIR, "app.lock")          # held while the app runs (rommbrowser.pygame)


def watch_lock_path():
    return os.path.join(_core.DATA_DIR, "watch.lock")        # held while rb_watch.py runs


def watch_pid_path():
    return os.path.join(_core.DATA_DIR, "watch.pid")


def app_running():
    try:
        with _core.try_lock(app_lock_path()) as fd:
            return fd is None
    except OSError:
        return False


def remote_background(cfg):
    """True when this box takes games sent from RomM while the app is closed: paired as a device,
    Install from RomM's web page on, Receive games with the app closed on, and Keep downloading
    after exit on (off, nothing downloads while the app is closed: a game sent then would start
    the whole queue the player left waiting)."""
    get = lambda k: cfg.get(k, _config.DEFAULT_CONFIG[k])        # noqa: E731
    return bool(get("url") and get("device_id") and get("remote_install") and get("remote_background")
                and get("background_downloads"))


def remote_answer(rom, status, reason):
    """The sentence for a game sent from RomM that the box doesn't download (remote_round's
    "answered"): it's here already, or why it can't come."""
    name = (rom or {}).get("name") or (rom or {}).get("fs_name_no_ext") or _i18n.tr("a game")
    if status == "already_installed":
        return _i18n.tr("Sent from RomM: %s is already on this box") % name
    return _i18n.tr("Sent from RomM: %(game)s can't be downloaded. %(why)s") % {"game": name, "why": reason or ""}


def remote_playing():
    """Is a game being played? Then the background takes no new game sent from RomM: a download
    starting by itself in the middle of someone's game isn't what they asked for. It waits at
    RomM and comes once the game ends. (EmulationStation not answering: not playing.)"""
    return bool(_es.es_running_game())


def remote_waiting(api, did, unsettled=False, tell=False):
    """Has RomM something for this box that a round would act on? Claims (which also shows the
    box as online in RomM). True for a request this box hasn't queued yet; with unsettled, also
    when it has queued some it hasn't told RomM the end of (the app closed before it could).
    tell: first say to RomM that this box takes installs."""
    if tell:        # RomM offers a box for installs only once the box said it takes them (the app says so too)
        api.device_update(did, capabilities={"remote_install": True}, client_version=_core.UA.rpartition("/")[2])
    taken = api.installs_claim(did)
    records = remote_load()
    return any(r["id"] not in records for r in taken) or bool(unsettled and records)


def kept_listing(api, records):
    """RomM's collection lists for the kinds these kept records are of: {param: [records] or None
    when that list couldn't be had} (tracked_plan's listing)."""
    listing = {}
    for param, fn in (("collection_id", api.collections), ("smart_collection_id", api.smart_collections)):
        if any(r["param"] == param for r in records.values()):
            try:
                listing[param] = fn()
            except _core.RommError as e:
                _core.log("kept collections: %s" % e)
                listing[param] = None
    return listing


def kept_waiting(api):
    """Has RomM a game, added to a collection kept on this box, that a round (kept_round) hasn't
    looked at yet? For the watcher, while the app is closed: two list requests at most. True too
    while a delete of games that left one, cut short, is still to be settled (kept_round does): until
    then one put back wouldn't be seen as new."""
    mine = {k: r for k, r in _tracked.tracked_load().items() if r.get("server") == api.base}
    if not mine:
        return False
    if _tracked.tracked_unsettled(mine, api.base):
        return True
    new, _gone = _tracked.tracked_plan(mine, kept_listing(api, mine), api.base)
    return any(new.values())


KEPT_ONE_BY_ONE = 20          # more games new in one collection than this: its listing, not one request each


def kept_round(api, dl, lib, system_for, slug_for, alive=lambda: True, hold=None):
    """The app's round for the collections kept on this box (App.track_tick), for a background
    downloader: the games added to them in RomM since the last look are queued, a disc with its
    whole set, each with its update and DLC as Download all does, and never looked at as new
    again. A game already here or downloading is left alone. A collection RomM no longer has is
    left for the app to say so. Returns [(collection name, games queued)]. RommError: RomM
    couldn't be asked (nothing is marked: the next round finds the same).

    hold() -> True: a game is being played (remote_playing). Asked again once RomM has answered, right
    before anything is queued: one that started meanwhile leaves the games unqueued and unseen, for the
    next round with nothing playing. A collection's games are noted as seen only once the queue that
    holds them is on disk (Downloader.saved): noted over a queue that wasn't saved, a downloader that
    ended there would leave them neither queued nor new. And noted into the file as it is then
    (tracked_update), never from this round's earlier copy of it: the app may have changed it since."""
    server = api.base
    mine = {k: r for k, r in _tracked.tracked_load().items() if r.get("server") == server}
    if not mine:
        return []
    ids = _tracked.tracked_unsettled(mine, server)
    if ids:                                               # (the app ended while it was deleting them)
        gone = {i for i in ids if not lib.recorded(i)}
        mine = {k: r for k, r in _tracked.tracked_update(lambda recs: _tracked.tracked_settle(recs, ids, gone, server)).items()
                if r.get("server") == server}
    new, _gone = _tracked.tracked_plan(mine, kept_listing(api, mine), server)
    extras, out = dl.cfg.get("bulk_extras", _config.DEFAULT_CONFIG["bulk_extras"]), []
    for key, ids in new.items():
        rec, roms = mine[key], []
        if len(ids) > KEPT_ONE_BY_ONE:
            want = set(ids)
            roms = api.roms_all(limit=250, collection=(rec["param"], rec["id"]), keep=lambda r, want=want: r.get("id") in want)
        else:
            roms = list(api.roms_by_id(ids).values())     # (one gone again already isn't among them: nothing to get)
        if not alive():
            break                                         # the app is back: its own round takes these
        def left(rom):
            system, j = system_for(rom), dl.job_for(rom["id"])
            return not system or _api.gone(rom) or lib.is_installed(rom, system) \
                or (j is not None and (j.active or j.state == j.PAUSED))
        sets, done = {}, set()
        for rom in roms:                                  # (RomM asked for each disc's set: before the last look below)
            if rom["id"] not in done and not left(rom) and _library.disc_info(rom.get("fs_name_no_ext") or ""):
                sets[rom["id"]] = _library.find_disc_set(api, rom)[0]
                done |= {r["id"] for _, r in sets[rom["id"]] or []}
        if not alive() or (hold is not None and hold()):
            break                                         # the app is back, or a game started: these stay unseen
        entries, done = [], set()
        for rom in roms:
            system = system_for(rom)
            if rom["id"] in done or left(rom):
                continue
            discs = sets.get(rom["id"])
            if discs and len(discs) > 1:
                group = _library.disc_group(slug_for(rom), discs, _library.set_title(rom))
                entries += disc_set_entries(lib, dl, group, [(r, system) for _, r in discs])[0]
                done |= {r["id"] for _, r in discs}
            else:
                entries.append((dict(rom, _extras=True) if extras and system in _extras.EXTRAS_SYSTEMS else rom, system, None))
        if entries:
            dl.enqueue_many(entries)
        if not dl.saved():
            _core.log("kept collections: %s: the queue couldn't be saved, looked at again next round" % rec["name"])
            break
        if entries:
            out.append((rec["name"], len(entries)))

        def seen(records, key=key, ids=ids):
            if key in records:                            # (no longer kept since: nothing to note)
                _tracked.tracked_seen(records[key], ids)
        _tracked.tracked_update(seen)
    return out


def remote_hook(cfg):
    """each(downloader, force=False) for a background downloader's loop: a round (remote_round) every
    REMOTE_EVERY seconds, or now with force, and after it one for the collections kept on this box
    (kept_round) every TRACK_EVERY: never before RomM has answered this round's claim, and never
    once it has refused the box. None when this box takes none in the background.
    What it queued and why it stopped go to the log."""
    if not remote_background(cfg):
        return None
    did = cfg["device_id"]
    st = {"at": 0.0, "plats": None, "off": False, "told": False, "kept": 0.0}

    def each(d, force=False):
        now = time.monotonic()
        if st["off"] or (now < st["at"] and not force):
            return
        st["at"] = now + REMOTE_EVERY
        api = d.api
        alive = lambda: not os.path.exists(_core.DL_STOP)        # noqa: E731  (the app is back: it takes over)
        try:
            if st["plats"] is None:
                over = cfg.get("platform_map") or {}
                st["plats"] = {p["id"]: dict(p, _system=_library.platform_system(p, over)) for p in api.platforms()}
            plats = st["plats"]
            # first, for RomM to say whether this box is still its device (the claim: refused, this run takes
            # nothing more): only then the kept collections, so a box RomM has turned away queues nothing new
            events = remote_round(
                api, did, d, d.library,
                lambda rom: (plats.get(rom.get("platform_id")) or {}).get("_system"),
                lambda rom: (plats.get(rom.get("platform_id")) or {}).get("fs_slug") or str(rom.get("platform_id")),
                tell=None if st["told"] else True, alive=alive, hold=remote_playing)
            st["told"] = True
            if now >= st["kept"] and alive() and not remote_playing():
                st["kept"] = now + _tracked.TRACK_EVERY
                try:
                    for name, n in kept_round(
                            api, d, d.library,
                            lambda rom: (plats.get(rom.get("platform_id")) or {}).get("_system"),
                            lambda rom: (plats.get(rom.get("platform_id")) or {}).get("fs_slug") or str(rom.get("platform_id")),
                            alive, remote_playing):
                        _core.log("kept collections: added in RomM to %s: %d queued" % (name, n))
                except (_core.RommError, OSError) as e:      # looked at again next round
                    _core.log("kept collections: %r" % e)
        except _core.RommError as e:
            if getattr(e, "status", None) in (401, 403, 404):
                st["off"] = True         # not this box's device any more, or RomM has installs off
                _core.log("remote installs: off for this run (%s)" % e)
            else:
                _core.log("remote installs: %s" % e)
            return
        except OSError as e:             # a full disk: its record can't be written; the next round tries again
            _core.log("remote installs: %r" % e)
            return
        for ev in events:
            if ev[0] == "cancelled":
                _core.log("remote installs: cancelled in RomM: %s" % ev[1].name)
            elif ev[0] == "set":
                _core.log("remote installs: sent from RomM: %s, all %d discs queued" % (ev[1]["title"], ev[2]))
            elif ev[0] == "game":
                _core.log("remote installs: sent from RomM: %s queued" % (ev[1].get("name") or ev[1].get("fs_name")))
            elif ev[0] == "answered":
                said = remote_answer(*ev[1:])
                _core.log("remote installs: %s" % said)
                _es.es_notify("RomM-o-Cera: " + said)        # (no game is running: a round takes nothing new then)
    return each


def remote_service_path():
    return os.path.join(_core.USERDATA, "system", "services", SERVICE)


def remote_service_script(app_dir):
    """The Batocera service that starts rb_watch.py at boot (batocera-services start/stop)."""
    return """#!/bin/bash
# RomM-o-Cera: takes the games sent to this box from RomM's web page while the app is closed.
# Written by RomM-o-Cera (Settings: Receive games with the app closed); turning that off
# there removes this file, and it removes itself once the app's folder has been gone a day. It only starts
# the app's own watcher, which does nothing when the setting is off.
APP=%(app)s
PID=%(pid)s
GONE="$PID.gone"
running() { [ -f "$PID" ] && grep -qa rb_watch.py "/proc/$(cat "$PID")/cmdline" 2>/dev/null; }
case "$1" in
    start)
        if [ -f "$APP/rb_watch.py" ]; then
            rm -f "$GONE"
            running || (cd / && setsid nice -n 10 python3 "$APP/rb_watch.py" >/dev/null 2>&1 &)
        elif [ -d "$(dirname "$APP")" ] && [ ! -e "$APP" ]; then
            # the app's folder is gone from a system folder that's there: removed, unless a drive isn't
            # mounted yet or an update was cut off. So this goes only when it was already gone at a
            # start a day or more ago.
            if [ -n "$(find "$GONE" -mmin +1440 2>/dev/null)" ]; then
                command -v batocera-services >/dev/null && batocera-services disable %(name)s >/dev/null 2>&1
                rm -f "$GONE" "$0"
                rmdir "$(dirname "$GONE")" 2>/dev/null
            elif [ ! -e "$GONE" ]; then
                mkdir -p "$(dirname "$GONE")" && : > "$GONE"
            fi
        fi ;;
    stop) running && kill "$(cat "$PID")" ;;
    status) running && echo started || echo stopped ;;
esac
exit 0
""" % {"app": _sh(app_dir), "pid": _sh(watch_pid_path()), "name": SERVICE}


def _sh(s):
    return "'" + s.replace("'", "'\\''") + "'"


def remote_service_set(on, app_dir, run=None):
    """Put the service in place, enable and start it (on), or stop, disable and remove it. Batocera lists it
    under System Settings, Services too. Returns None, or why it couldn't (a text for the player).
    run: subprocess.run's stand-in, for tests."""
    run = run or subprocess.run
    path, tool = remote_service_path(), shutil.which("batocera-services")
    try:
        if on:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            text = remote_service_script(app_dir)
            try:
                with open(path, encoding="utf-8") as f:
                    same = f.read() == text
            except OSError:
                same = False
            if not same:
                _core.atomic_write_text(path, text)
            os.chmod(path, 0o755)
        quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
        if not on and os.path.lexists(path):
            run([path, "stop"], **quiet)           # the watcher would end by itself, at its next look
        if tool:
            run([tool, "enable" if on else "disable", SERVICE], **quiet)
        if on:
            # enabling only counts from the next boot: start it now too (it does nothing when it runs
            # already, and the watcher waits while the app is open)
            run([path, "start"], **quiet)
        if not on and os.path.lexists(path):
            os.remove(path)
    except (OSError, subprocess.SubprocessError) as e:
        _core.log("remote service: %r" % e)
        return str(e)
    if on and not tool:
        return _i18n.tr("this system has no services: it runs until the box restarts, then once the app has been opened")
    return None


def remote_service_sync(cfg, app_dir, run=None):
    """Make the service match the settings: in place and current when this box takes games with the
    app closed (remote_background), gone when it doesn't. Does nothing when it's right already.
    Returns remote_service_set's answer, None when nothing was needed."""
    want, path = remote_background(cfg), remote_service_path()
    try:
        with open(path, encoding="utf-8") as f:
            have = f.read()
    except OSError:
        have = None
    if (have == remote_service_script(app_dir)) if want else have is None:
        return None
    return remote_service_set(want, app_dir, run)
