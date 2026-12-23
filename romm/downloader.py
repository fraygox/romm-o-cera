"""Downloads: the queue, the workers, space planning."""
import atexit
import contextlib
import itertools
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
import zipfile
import zlib

import requests

from . import (core as _core, config as _config, net as _net, discs as _discs, es as _es, ps3 as _ps3, convert as _convert,
               library as _library, leftovers as _leftovers, extras as _extras, switch as _switch, pkg as _pkg, rpcs3 as _rpcs3,
               tools as _tools, wiiu as _wiiu, stfs as _stfs, azahar as _azahar, cemu as _cemu, saves as _saves, i18n as _i18n)


# Systems whose downloads are usually archives of disc images: extracting
# roughly doubles them on disk (before any CHD compression).
EXPANDS = {"psx", "ps2", "ps3", "psp", "saturn", "dreamcast", "megacd", "pcenginecd", "neogeocd",
           "3do", "amigacd32", "amigacdtv", "cdi", "pcfx", "gamecube", "wii", "wiiu", "xbox",
           "xbox360", "3ds", "jaguarcd", "fmtowns"}


def _ext_of(name):
    return os.path.splitext(name)[1].lower()


def folder_archives(rom, system):
    """The files of a disc system's game that RomM keeps in a folder of its own as nothing but archives,
    each directly in it: one ("Game/Game.zip", with what isn't the game beside it) or one per disc
    ("Game/Game (Disc 1).zip", "Game/Game (Disc 2).zip"). [] for any other folder: that is the game as
    it is (its archives can be the game's own data, in folders of their own)."""
    files = [f for f in _library.romm_game_files(rom) if _library.is_game_name(f.get("file_name") or "")]
    top = (rom.get("full_path") or "").rstrip("/")
    if system not in EXPANDS or system in _library.FOLDER_GAME_SYSTEMS or not files or not top \
            or _ext_of(top) in _library.FOLDER_GAME_EXTS \
            or any(_ext_of(f["file_name"]) not in _core.ARCHIVE_EXTS or f.get("full_path") != top + "/" + f["file_name"]
                   for f in files):
        return []
    return files


def lone_archive(rom, system):
    """The one file of folder_archives, or None (none, or one per disc)."""
    files = folder_archives(rom, system)
    return files[0] if len(files) == 1 else None


# A Wii U disc image (.wud) is always the whole disc, whatever the game.
WUD_SIZE = 25_025_314_816


def _archived(rom):
    """The rom's archive files as RomM lists them, [] for loose files. Without
    a file list (a list record) its own file name says: None for an archive
    (or when nothing says), [] for anything else."""
    files = _library.romm_game_files(rom)
    if not files:
        name, ext = rom.get("fs_name") or "", (rom.get("fs_extension") or "").lower()
        if not name and not ext:
            return None                       # nothing says
        ext = "." + ext if ext else os.path.splitext(name)[1].lower()
        return None if ext in _core.ARCHIVE_EXTS else []
    return [f for f in files if os.path.splitext(f.get("file_name") or "")[1].lower() in _core.ARCHIVE_EXTS]


def _romm_members(f):
    """An archive file's members as RomM listed them, when it gave every size."""
    ms = f.get("archive_members") or []
    return ms if ms and all(isinstance(m.get("size"), int) for m in ms) else None


# Archive listings read from the server (zip_listing), by (rom id, size): a
# record fetched again (the download prompt's) finds what the downloader read.
_LISTINGS = {}
LISTINGS_KEPT = 2000


def _listing(rom):
    """{archive name: [{"name", "size"}]} read from the server for this rom,
    False when it couldn't be read, None when nobody tried."""
    got = rom.get("_members")
    if got is None:
        got = _LISTINGS.get((rom.get("id"), rom.get("fs_size_bytes")))
    return got


def _listed_members(listed, name, arcs):
    """One archive's members from a listing; a rom of a single archive takes
    the listing's single entry even when it was read under the rom's name."""
    ms = listed.get(name)
    if ms is None and len(arcs) == 1 and len(listed) == 1:
        ms = next(iter(listed.values()))
    return ms


def _unpacked(rom, system):
    """(bytes, exact) for unpacked_size."""
    if system in _core.ZIP_NATIVE:
        return None, False
    arcs = _archived(rom)
    if arcs == []:
        return None, False
    listed = _listing(rom) or {}
    if arcs:
        total = 0
        for f in arcs:
            ms = _romm_members(f)
            if ms is None:
                ms = _listed_members(listed, f.get("file_name"), arcs)
            if ms is None:
                break
            total += sum(m["size"] for m in ms)
        else:
            return total, True
    elif rom.get("fs_name") in listed:
        return sum(m["size"] for m in listed[rom["fs_name"]]), True
    return (WUD_SIZE, False) if system == "wiiu" else (None, False)


def unpacked_size(rom, system):
    """What a downloaded archive unpacks to, in bytes, when that's known:
    the sum of its members' sizes when RomM listed them (it does for the
    platforms it hashes) or the zip's own listing was read from the server
    (zip_listing), else for Wii U at most a full disc image (.wud; RomM lists
    no members for Wii U). None otherwise: not an archive, or nothing says."""
    return _unpacked(rom, system)[0]


def unpacked_upper_bound(rom, system):
    """unpacked_size is only the most it can be: a Wii U zip whose listing
    hasn't been (or couldn't be) read counts as a whole disc image."""
    size, exact = _unpacked(rom, system)
    return size is not None and not exact


def space_needed(rom, system):
    """Bytes on disk once downloaded and extracted, at the peak (the archive
    and what it unpacks to side by side): exact when the archive's unpacked
    size is known (unpacked_size), else about 2.2 times the download for the
    systems whose downloads are usually zipped disc images."""
    size = rom.get("fs_size_bytes") or 0
    if system in EXPANDS:
        inner = unpacked_size(rom, system)
        if inner is not None:
            return size + inner
        if _archived(rom) == []:
            return size                  # loose files: nothing to unpack
    return int(size * (2.2 if system in EXPANDS else 1.0))


# -- reading an archive's member list from the server ----------------------
# A zip lists its members at its end (the central directory, found from the
# end-of-central-directory record), so two or three small ranged GETs tell
# what a multi-GB download unpacks to.
ZIP_TAIL = 22 + 0xFFFF + 20 + 56     # EOCD + the longest comment + Zip64 locator and record
ZIP_DIR_MAX = 16 << 20               # a central directory bigger than this isn't read


class Unlistable(Exception):
    """The server's copy of an archive can't be listed (not a zip, no Range)."""


def needs_listing(rom, system, any_system=False):
    """The archives of this rom whose members only a ranged read would tell
    (RomM didn't list them, and nobody has read them yet): file names, [] when
    there is nothing to read. any_system: not only where it says what it unpacks to
    (elsewhere.with_listing compares what's inside)."""
    if not any_system and (system not in EXPANDS or system in _core.ZIP_NATIVE) or _listing(rom) is not None:
        return []
    arcs = _archived(rom)
    if arcs is None:
        name = rom.get("fs_name") or ""
        return [name] if name else []
    return [f.get("file_name") for f in arcs if _romm_members(f) is None]


class _RangedFile:
    """The read-only, seekable file zipfile needs, each read a ranged GET;
    the tail (where a zip's directory ends) is fetched once."""

    def __init__(self, get, size):
        self.get, self.size, self.pos = get, size, 0
        self.tail_at, self.tail = max(0, size - ZIP_TAIL), None

    def seekable(self):
        return True

    def seek(self, off, whence=0):
        self.pos = max(0, off if whence == 0 else self.pos + off if whence == 1 else self.size + off)
        return self.pos

    def tell(self):
        return self.pos

    def read(self, n=-1):
        n = self.size - self.pos if n is None or n < 0 else min(n, self.size - self.pos)
        if n <= 0:
            return b""
        if self.pos >= self.tail_at:
            if self.tail is None:
                self.tail = self.get(self.tail_at, self.size - 1)
            data = self.tail[self.pos - self.tail_at:self.pos - self.tail_at + n]
        else:
            if n > ZIP_DIR_MAX:
                raise Unlistable("central directory too big")
            data = self.get(self.pos, self.pos + n - 1)
        self.pos += len(data)
        return data


def _range_start(r):
    """Where a 206's body starts in the file ("bytes S-E/T"), or None."""
    m = re.match(r"\s*bytes\s+(\d+)-\d+/(\d+|\*)\s*$", r.headers.get("Content-Range") or "")
    return int(m.group(1)) if m else None


def _ranged_get(api, path, size):
    """get(start, end) -> those bytes of path on the RomM server, or Unlistable
    when the server doesn't answer with exactly that range of a file that size."""
    def get(start, end):
        try:
            r = api.s.get(api.base + path, headers={"Range": "bytes=%d-%d" % (start, end)},
                          stream=True, timeout=(10, 30))
        except requests.RequestException as e:      # an OSError: zipfile would call it "not a zip"
            raise NetError(_i18n.tr("Archive listing interrupted (%s).") % e.__class__.__name__) from None
        try:
            want = "bytes %d-%d/%d" % (start, end, size)
            if r.status_code != 206 or (r.headers.get("Content-Range") or "").strip() != want:
                raise Unlistable("no Range (HTTP %d)" % r.status_code)
            data, n = [], end - start + 1
            try:
                for chunk in r.iter_content(1 << 16):
                    data.append(chunk)
                    n -= len(chunk)
                    if n < 0:
                        raise Unlistable("more than the range asked for")
            except requests.RequestException as e:
                raise NetError(_i18n.tr("Archive listing interrupted (%s).") % e.__class__.__name__) from None
            if n:
                raise Unlistable("short range")
            return b"".join(data)
        finally:
            r.close()
    return get


def zip_listing(api, rom, system, any_system=False):
    """Read the member lists of this rom's unlisted archives (needs_listing)
    from the server with ranged GETs: {archive name: [{"name", "size", "crc_hash"}]}, or
    False when one can't be read (not a zip, Zip or Range trouble). Kept on
    the rom (rom["_members"]) and in _LISTINGS. A network error raises
    NetError and keeps nothing, so a later try reads it again."""
    names = needs_listing(rom, system, any_system)
    if not names:
        return _listing(rom)
    files = _library.romm_game_files(rom)
    by_name = {f.get("file_name"): f for f in files}
    out = {}
    try:
        for name in names:
            if not name.lower().endswith(".zip"):
                raise Unlistable("not a zip")
            f = by_name.get(name)
            if len(files) > 1 or f and _library.rom_is_folder(rom, files):     # an archive in a folder rom: its own file
                if not (f and f.get("id")):
                    raise Unlistable("no file id")
                path, size = "/api/roms/%d/files/content/%s" % (f["id"], _core.url_part(name)), \
                    f.get("file_size_bytes") or 0
            else:                         # the whole rom is this zip
                path = _library.content_path(dict(rom, fs_name=rom.get("fs_name") or name), files)
                size = (f or {}).get("file_size_bytes") or rom.get("fs_size_bytes") or 0
            if size < 22:
                raise Unlistable("size unknown")
            with zipfile.ZipFile(_RangedFile(_ranged_get(api, path, size), size)) as z:
                out[name] = [{"name": i.filename, "size": i.file_size, "crc_hash": "%08x" % i.CRC} for i in z.infolist()
                             if not i.is_dir()]
    except (Unlistable, zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, KeyError, EOFError) as e:
        _core.log("LIST %s: can't read the archive's member list (%s)" % (rom.get("fs_name"), e))
        out = False
    if len(_LISTINGS) >= LISTINGS_KEPT:
        _LISTINGS.clear()
    _LISTINGS[(rom.get("id"), rom.get("fs_size_bytes"))] = rom["_members"] = out
    return out


def _lands(rom, system):
    """(bytes the game takes once unpacked, bytes more while its archive is
    still beside them): what space_needed adds up, split. The archive goes as
    soon as it's unpacked; never count less than the download itself."""
    size = rom.get("fs_size_bytes") or 0
    need = space_needed(rom, system)
    if system in EXPANDS and system not in _core.ZIP_NATIVE and _archived(rom) != []:
        return max(need - size, size), size
    return need, 0


def space_for(items):
    """Bytes a batch of downloads [(rom, system)] needs at its peak: one
    archive at a time is beside what it unpacks to (the next downloads while
    it unpacks, but a download is never bigger than what it lands as), so the
    biggest archive plus every game's unpacked size."""
    lands = [_lands(rom, system) for rom, system in items]
    return sum(land for land, _ in lands) + max([extra for _, extra in lands] or [0])


def queue_forecast(jobs, free, keep, chd=True, cfg=None):
    """Space the unfinished downloads still need, and whether it fits.
    Each job: what's left of it once unpacked (done bytes are already on
    disk); plus the biggest archive (beside what it unpacks to until it's
    deleted, one at a time: space_for); plus the biggest conversion's working
    space (original and output side by side until the output is verified,
    the archive long gone): every converter that's on for the job's system
    (cfg; without it, CHD only, as chd says), times its space_factor (.zar:
    the extracted files and the archive)."""
    need, extra, conv, n = 0, 0, 0, 0
    for j in jobs:
        if not (j.active or j.state == Job.PAUSED):
            continue
        n += 1
        land, beside = _lands(j.rom, j.system)
        need += max(0, land - (j.done_bytes or 0))
        extra = max(extra, beside)
        if cfg is None:
            factor = 1 if chd and j.system in _core.CHD_CD_SYSTEMS | _core.CHD_DVD_SYSTEMS else 0
        else:
            factor = max([c.space_factor for c in _convert.converters_for(j.system)
                          if (c.chd and chd) or (not c.chd and c.enabled(cfg, j.system))] or [0])
        conv = max(conv, land * factor)
    total = need + extra + conv
    return {"jobs": n, "need": total, "free": free, "keep": keep,
            "fits": free - total >= keep, "short": max(0, total + keep - free)}


def bulk_space(items, jobs, free, keep, cfg=None, chd=True):
    """What adding these downloads [(rom, system)] to the queue (jobs) takes, counted as
    Activity's forecast counts it (queue_forecast: the queue already waiting, the biggest
    archive beside what it unpacks to, the biggest conversion's working space): queue_forecast's
    answer for the queue with them, plus "queue" (what the queue needed before), "need" (what
    they add) and "estimated" (some archive's unpacked size is a guess until it's read). keep:
    the keep-free reserve; 0 means the downloader's own small margin, as there."""
    before = queue_forecast(jobs, free, keep, chd, cfg)
    after = queue_forecast(list(jobs) + [Job(r, s) for r, s in items], free, keep, chd, cfg)
    if not keep:
        after = queue_forecast(list(jobs) + [Job(r, s) for r, s in items], free,
                               space_margin(after["need"]), chd, cfg)
    return dict(after, queue=before["need"], need=after["need"] - before["need"],
                estimated=any(needs_listing(r, s) or unpacked_upper_bound(r, s) for r, s in items))


MARGIN_MIN = 32 << 20              # keep_free_gb 0: what a download still leaves free, at least
MARGIN_SHARE = 20                   # ... or 1/20 (5%) of what it writes, up to core.SPACE_MARGIN (2 GB)


def space_margin(need):
    """The small margin a download leaves free when the keep-free reserve is 0
    (Settings: "no reserve beyond a small margin"): 5% of the bytes it writes,
    at least 32 MB and at most 2 GB. A fixed 2 GB would make a 600 KB cart
    wait on a nearly full card."""
    return min(_core.SPACE_MARGIN, max(MARGIN_MIN, int(need or 0) // MARGIN_SHARE))


def fit_in_space(items, free, reserve=_core.SPACE_MARGIN):
    """Greedy, keeping the given order: (that_fit, total_needed_for_them),
    the total counted like space_for."""
    fit, landed, extra = [], 0, 0
    for rom, system in items:
        land, beside = _lands(rom, system)
        if landed + land + max(extra, beside) + reserve <= free:
            fit.append((rom, system))
            landed, extra = landed + land, max(extra, beside)
    return fit, landed + extra


# ----------------------------------------------------------- downloads

HISTORY_KEEP = 50                   # finished downloads Activity still lists after a restart


_SAVED_VER = itertools.count(1)
_LAST_VER = [0]                     # the newest of them: any job of any queue changed since? (Downloader.board)
_ANY = object()                     # (Downloader.enqueue's seen: a plain ask, whatever the game's downloads are)


class Job:
    # (ids, kept English in the queue files; their words on screen: trv())
    QUEUED, DOWNLOADING, VERIFYING, EXTRACTING, DONE, FAILED, CANCELLED, PAUSED = (
        _i18n.N_("Queued"), _i18n.N_("Downloading"), _i18n.N_("Verifying"), _i18n.N_("Extracting"), _i18n.N_("Done"),
        _i18n.N_("Failed"), _i18n.N_("Cancelled"), _i18n.N_("Paused"))
    FINISHED = (DONE, FAILED, CANCELLED)
    restored = False              # listed by an earlier session (Activity's history): never announced
    # what the saved queue keeps of a job: setting one of these marks it changed (saved_ver), so a
    # save makes its entry again; one changed in place says so with touch()
    SAVED = frozenset(("rom", "system", "group", "user_paused", "replace", "replace_pins", "made", "sigs", "parts", "checked",
                       "state", "message", "warn", "verified", "chd_task", "chd_mode", "save_restored", "uid"))
    saved_ver = 0
    unpack_wait = False           # its message says it waits its turn to unpack (any new message: no longer)

    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)
        if k == "message":
            object.__setattr__(self, "unpack_wait", False)
        if k in Job.SAVED:
            self.touch()

    def touch(self):
        """Something SAVED was changed (said here when it was in place: the archive listing put in j.rom)."""
        ver = next(_SAVED_VER)
        object.__setattr__(self, "saved_ver", ver)
        _LAST_VER[0] = ver              # (after the change itself: a board made meanwhile is made again)

    def __init__(self, rom, system, group=None):
        self.rom = rom
        self.system = system
        self.group = group            # multi-disc set: {"id", "base", "rom_ids"}
        # Which download this is, as it was asked for: kept in the queue file, so the same across a restart
        # and a hand-over. Another one (renew) once it starts over after it ended (requeue) and once a plain
        # ask joins it (Downloader.enqueue): who noted it (a game sent from RomM: remote.py's record) finds
        # it under this only while it is still that download, asked for by nobody else since.
        self.uid = os.urandom(8).hex()
        self.state = Job.QUEUED
        self.done_bytes = 0
        self.got = 0                  # bytes it took from the network this session, never less (a resume's .part isn't)
        self.total_bytes = rom.get("fs_size_bytes") or 0
        self.speed = 0.0
        self.last_data = 0.0          # when the transfer last got anything (stalled: none for STALLED_AFTER s)
        self.message = ""
        # for logic, never the (translated) message: a finished job's warning (what its message says
        # after ", but "), why a finished one can't start (it says "Downloaded, not playable"), the
        # reason a queued one is tried again (its message, before "Retrying in"), and the HTTP status
        # of the error that failed it
        self.warn = ""
        self.not_playable = None
        self.retry_why = ""
        self.status = None
        self.chd_queued = False
        self.chd_task = None
        self.verified = None          # True once every file matched RomM's checksum
        self.save_restored = False    # the user's save came from RomM with it (romm/saves.py)
        self.attempts = 0
        self.retry_at = 0.0
        self.pause = False            # cancel, but keep it in the saved queue
        self.resume = False           # resumed while still stopping: queue it again once it has
        self.force = False            # "Download now": ignore the download hours
        self.user_paused = False      # paused by the user (not by "Pause all" / exit)
        self.short_space = 0          # waiting for space: bytes still to free
        self.replace = None           # broken copy under another name, removed once this one is in
        self.listing_tried = False    # the forecast's archive listing (zip_listing) was tried
        self.made = []                # finished files this job put where none was (cancel removes them)
        self.sigs = {}                # what each of them was once in (file_sig): another file put at its path isn't this job's
        self.parts = []               # partial files it has on disk (cancel removes them; None: a queue saved before they were noted)
        self.checked = []             # those of them that matched RomM's checksum when they came in
        self.moving = False           # its unpacked files are being moved into place (see MOVE_WAIT)
        self.proc = None              # its running 7z (killed by a pause or cancel: see _stop_unpacks)
        self.cancel = threading.Event()

    @property
    def name(self):
        return _library.game_title(self.rom) or "?"

    @property
    def label(self):
        """Name plus "Disc n" for a disc of a set (RomM often names every
        disc of a game the same)."""
        d = _library.disc_info(self.rom.get("fs_name_no_ext") or "") if self.group else None
        if d and not _library.disc_info(self.name):
            return _i18n.tr("%(game)s (Disc %(disc)d)") % {"game": self.name, "disc": d[1]}
        return self.name

    @property
    def active(self):
        return self.state in (Job.QUEUED, Job.DOWNLOADING, Job.VERIFYING, Job.EXTRACTING)

    def stalled(self, now=None):
        """Seconds the running transfer has gone without a byte, once that's STALLED_AFTER or more; else 0."""
        if self.state != Job.DOWNLOADING or not self.last_data:
            return 0
        gone = (time.time() if now is None else now) - self.last_data
        return gone if gone >= STALLED_AFTER else 0

    def renew(self):
        self.uid = os.urandom(8).hex()

    def requeue(self):
        if self.state in Job.FINISHED:
            self.renew()              # (it had ended: this is another download of the game)
        self.state, self.message, self.pause, self.resume = Job.QUEUED, "", False, False
        self.warn, self.not_playable, self.retry_why, self.status = "", None, "", None
        self.save_restored = False
        self.restored = False         # this session's now: its outcome is announced
        self._announced = False       # a retry's outcome is announced afresh (Done starts rb_chd)
        self.short_space = 0
        self.user_paused, self.force = False, False
        self.cancel = threading.Event()
        self.done_bytes, self.speed, self.attempts, self.retry_at = 0, 0.0, 0, 0.0


class Cancelled(Exception):
    pass


class InstallLater(Exception):
    """The game's emulator can't install it right now (a game is running, the emulator is open, ES
    doesn't answer): it stays downloaded and waits (pending_installs)."""


# The emulator installs that are waiting (a 3DS .cia through Azahar, a PS3 package through RPCS3): an
# install is never waited for in a download's thread, and never run while a game is. It is noted here
# before it's tried and taken off once it has ended, well or not; one that couldn't be tried, or was
# cut off (a game started, the app closed, the box went off), stays, and the app tries it again when
# it's open and no game runs (Downloader.install_pending: at its start, then every INSTALL_EVERY s).
INSTALL_EVERY = 20
INSTALL_SYSTEMS = _convert.Z3DS_SYSTEMS | _extras.PS3_SYSTEMS
WAITING_SYSTEMS = INSTALL_SYSTEMS | _extras.WIIU_SYSTEMS      # ... and those whose update and DLC alone can wait (Wii U, for Cemu)
_install_lock = threading.RLock()           # one install at a time: a download's own, or a waiting one's
_pending_lock = threading.Lock()


def _pending_path():
    return os.path.join(_core.DATA_DIR, "installs-pending.json")


def pending_installs():
    """{rom id: {"system", "rom"}} of the games whose emulator install is waiting."""
    try:
        with open(_pending_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in got.items() if isinstance(v, dict) and isinstance(v.get("rom"), dict)
            and v["rom"].get("id") is not None and isinstance(v.get("system"), str)} if isinstance(got, dict) else {}


def _pending_note(rom, system):
    with _pending_lock:
        got = pending_installs()
        got[str(rom["id"])] = {"system": system, "rom": {k: v for k, v in rom.items() if k != "_extras"}}
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        _core.atomic_write_json(_pending_path(), got)


def _pending_drop(rid):
    with _pending_lock:
        got = pending_installs()
        if got.pop(str(rid), None) is None:
            return
        if got:
            _core.atomic_write_json(_pending_path(), got)
        else:
            os.remove(_pending_path())


def _installers_gone(rec, gone):
    """A game's record once its installers went (Downloader._drop_installers): they leave its paths
    and files, and are noted under "installers" (Check games doesn't call them missing)."""
    if not isinstance(rec, dict) or not gone:
        return
    rec["paths"] = [p for p in rec.get("paths") or [] if os.path.normpath(p) not in gone]
    if isinstance(rec.get("files"), dict):
        rec["files"] = {p: sig for p, sig in rec["files"].items() if os.path.normpath(p) not in gone}
    rec["installers"] = sorted(set(rec.get("installers") or []) | set(gone))


class OutsideHours(Exception):
    """The download hours ended mid-transfer: back to the queue, .part kept."""


class NetError(_core.RommError):
    """Transient: worth retrying (connection drop, timeout, 5xx/429)."""


class ChecksumError(_core.RommError):
    """The file arrived but doesn't match RomM's checksum."""


# Batocera's 7z (p7zip with its Rar codec) opens .rar; a box with only 7zr can't (raised as trv(NO_RAR))
NO_RAR = _i18n.N_("It's a .rar archive, and this Batocera has no 7z that opens one: store the game unpacked, "
                  "or as a .zip or .7z, in RomM")


class DamagedArchive(_core.RommError):
    """The downloaded archive can't be listed or unpacked (a bad CRC, a cut-off
    stream, 7z failing): _post deletes the job's own copy so Retry downloads it again."""


def _kill_group(p):
    """Kill a 7z started in its own process group (_run_7z) and whatever it started."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:                      # its group is gone already (or isn't its own)
        p.kill()


RETRY_DELAYS = (15, 60, 180)        # seconds before attempts 2, 3, 4
STALLED_AFTER = 10                  # seconds with nothing arriving before a transfer is called stalled
AUTH_HOLD = _i18n.N_("RomM rejected the token: pair again in Settings, then resume")     # hold_why: trv(AUTH_HOLD)
SPACE_RECHECK = 30                  # seconds between free-space checks for a waiting download
WORKER_POLL = 1.0                   # seconds a download/unpack worker sleeps before re-checking its queue

# Stopping an unpack (Pause all, closing the app, the background worker handing
# the queue back, an update) is safe at any moment but one: the archive is
# unpacked into a private folder (leftovers.unpack_stage) and a stopped or killed
# unpack only leaves that folder, which the next attempt (or Free up space)
# deletes; the archive stays and is unpacked again. The one step that can't be
# rolled back is moving the unpacked files into place (Job.moving, short: one
# rename per file), until the game is recorded. Nothing stops a job then, and
# whatever closes waits for it, up to MOVE_WAIT seconds; past that a kill is
# caught by the move marker (leftovers.write_move_marker) on the next attempt.
MOVE_WAIT = 30
UNZIP_CHUNK = 1 << 20               # bytes copied between two looks at a pause or cancel
# A 7z/rar unpack is a child process. Its own thread only looks at a pause every
# half second, and a process that exits first (the app closing, rb_dl handing
# back) takes that thread with it: 7z would carry on writing into a stage the
# next attempt sweeps as stale, beside a second 7z. So whatever stops a job kills
# its 7z itself and waits this long for it to go.
UNPACK_KILL_WAIT = 3.0
_PROC_LOCK = threading.Lock()       # a 7z is started, or looked up to be killed, under it


# RomM hashes an archive by what's inside it (a zip's crc/md5/sha1 are its
# member's), so these never match the file itself; zips are checked member by
# member instead, the rest by size only.
CONTENT_HASHED = (".zip", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz")

# A sign-in or proxy page (Authentik, Cloudflare, a reverse proxy's error page)
# answering instead of RomM: never written into a game file, never resumed onto.
WEB_PAGE = _i18n.N_("RomM answered with a web page (a login or proxy page?).")    # raised as trv(WEB_PAGE)
WEB_PAGE_HEADS = (b"<!doctype html", b"<html")
WEB_PAGE_SNIFF = 64                 # bytes looked at before the first write


def looks_like_web_page(head):
    """True when the first bytes of a body are an HTML page."""
    return head.lstrip(b"\xef\xbb\xbf \t\r\n").lower().startswith(WEB_PAGE_HEADS)


def _is_web_page_type(r):
    return (r.headers.get("Content-Type") or "").split(";")[0].strip().lower() in ("text/html", "application/xhtml+xml")


def archive_member_path(name):
    """A member name with either slash as a folder separator ("Sub\\Game.iso"
    from a Windows zipper is Sub/Game.iso), so no file is ever named with a
    backslash."""
    return (name or "").replace("\\", "/")


def archive_member_outside(name):
    """True when a member would land outside the folder it's unpacked into:
    an absolute path, a drive letter, or a ".." step."""
    n = archive_member_path(name)
    return n.startswith("/") or bool(re.match(r"[A-Za-z]:", n)) or ".." in n.split("/")


def outside_message(name):
    return _i18n.tr("The archive has a file outside its folder (%s); left as it is") % archive_member_path(name)


def _member_key(n):
    return (n or "").replace("\\", "/").strip("/").lower()


def zip_member_finder(infos, wanted):
    """find(RomM's member name): the zip's entry for it, by its path (either
    slash, any case), else by its file name alone when only one entry in the
    zip and one of RomM's names (wanted) have it; None otherwise. (The same
    rule as audit's _member_finder.)"""
    by_path = {_member_key(i.filename): i for i in infos}
    bases, romm = {}, {}
    for i in infos:
        bases.setdefault(_member_key(i.filename).rsplit("/", 1)[-1], []).append(i)
    for n in wanted:
        b = _member_key(n).rsplit("/", 1)[-1]
        romm[b] = romm.get(b, 0) + 1

    def find(name):
        n = _member_key(name)
        if n in by_path:
            return by_path[n]
        b = n.rsplit("/", 1)[-1]
        hits = bases.get(b) or []
        return hits[0] if len(hits) == 1 and romm.get(b) == 1 else None
    return find


def zip_matches(path, members):
    """(True|False, "zip"): every RomM archive member is in the zip with the
    same size and CRC, and the data inside passes its CRCs (testzip)."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            find = zip_member_finder(infos, [m.get("name") or "" for m in members])
            for m in members:
                i = find(m.get("name") or "")
                if i is None:
                    return False, "zip"
                if m.get("size") is not None and i.file_size != m["size"]:
                    return False, "zip"
                if m.get("crc_hash") and ("%08x" % i.CRC) != m["crc_hash"].lower().zfill(8):
                    return False, "zip"
            if z.testzip() is not None:
                return False, "zip"
    except (NotImplementedError, RuntimeError):
        return None, None             # a method Python can't decompress (Deflate64, encrypted): size only
    except (zipfile.BadZipFile, OSError, EOFError, zlib.error):     # zlib.error: a damaged deflate stream
        return False, "zip"
    return True, "zip"


def zip_content_ok(path, f):
    """A zip RomM recorded without its member list: when it holds one file,
    RomM's file-level hashes are that file's (content hashing), so hash the
    decompressed member (reading it also checks the zip's own CRC).
    (None, None) for several members (RomM's combined hash can't be redone)."""
    import hashlib
    import zlib
    want = [(k, a) for k, a in (("sha1_hash", "sha1"), ("md5_hash", "md5"), ("crc_hash", "crc")) if f.get(k)]
    if not want:
        return None, None
    key, algo = want[0]
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if len(infos) != 1:
                return None, None
            h = hashlib.new(algo) if algo != "crc" else None
            c = 0
            with z.open(infos[0]) as fh:
                for b in iter(lambda: fh.read(1 << 22), b""):
                    if h:
                        h.update(b)
                    else:
                        c = zlib.crc32(b, c)
    except (NotImplementedError, RuntimeError):
        return None, None             # can't decompress it here: size only
    except (zipfile.BadZipFile, OSError, EOFError, zlib.error):
        return False, "zip"
    got = h.hexdigest() if h else "%08x" % c
    return got == f[key].lower().zfill(len(got)), "zip"


def zip_crc_bad(path, cancel=None):
    """The first member of a zip whose data fails its own CRC (or that can't
    be read at all: ""), else None. One streaming read, a chunk
    at a time so cancel (an Event) stops it: Cancelled. Members Python can't
    decompress (Deflate64, encrypted) aren't held against it."""
    try:
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if i.is_dir():
                    continue
                try:
                    with z.open(i) as fh:
                        while fh.read(UNZIP_CHUNK):
                            if cancel is not None and cancel.is_set():
                                raise Cancelled()
                except (NotImplementedError, RuntimeError):
                    continue
                except (zipfile.BadZipFile, zlib.error, EOFError):
                    return archive_member_path(i.filename)
    except (zipfile.BadZipFile, EOFError, zlib.error):
        return ""
    return None


def _still_made(j, p):
    """The file at p, one of j.made or j.sigs, is the one the job put there (or it isn't known what that was: an earlier version's queue)."""
    sig = (getattr(j, "sigs", None) or {}).get(os.path.normpath(p))
    try:
        return sig is None or _library.same_patch_file(p, sig)
    except OSError:
        return False


class _Whose:
    """Whose each file is that a download comes upon: worked out once for the many files of a folder game (a look at
    all of them for each one took minutes with thousands), while what's on the disk is looked at each time asked."""

    def __init__(self, j, rec):
        n, self.job, self.held = os.path.normpath, j, {}
        # (sigs: with those it put in the place of the app's own older ones, which a cancel leaves)
        self.made = {n(p) for p in getattr(j, "made", None) or [] if isinstance(p, str)} | set(getattr(j, "sigs", None) or {})
        self.named = {n(p) for p in getattr(j, "replace", None) or [] if isinstance(p, str)}
        self.pins = getattr(j, "replace_pins", None) or {}
        files = rec.get("files")
        # (a record from before files were recorded: its paths)
        self.files = {n(p): sig for p, sig in files.items()} if isinstance(files, dict) else None
        self.paths = {n(p) for p in rec.get("paths") or []}

    @staticmethod
    def up(p):
        """p and the folders it's in, below roms/."""
        p, root = os.path.normpath(p), os.path.normpath(_core.ROMS_ROOT)
        while p != root and p != os.path.dirname(p):
            yield p
            p = os.path.dirname(p)

    def named_at(self, p):
        """What the user confirmed replacing that p is, or is in (a game that's a folder); else None. A folder of the
        app's own says nothing of a file in it: the app knows which it wrote, and one changed since (a save) wasn't named."""
        for q in self.up(p):
            if q in self.named:
                if q != os.path.normpath(p) and q not in self.held:
                    self.held[q] = self.files is not None and self.recorded(q)
                return None if self.held.get(q) and q != os.path.normpath(p) else q
        return None

    def as_written(self, p):
        try:
            return p in self.files and _library.file_sig(p) == list(self.files[p])
        except (OSError, TypeError):
            return False

    def file(self, p):
        """p may be written over: this job made it, it's (in) what the user confirmed replacing, still as it was when
        they did, or it's the app's own download of this game, as it wrote it (a file put at its path since isn't)."""
        up = list(self.up(p))
        if any(q in self.made and _still_made(self.job, q) for q in up) or self.files and any(self.as_written(q) for q in up):
            return True
        named = self.named_at(p)
        if named is not None:
            # (a file in a folder it's to replace, on a drive that numbers its files anew: no telling the folder by its
            # number, and only the files RomM has are written)
            return _library.still_pinned(named, self.pins) or named != os.path.normpath(p) and self.pins.get(named) is not None \
                and os.path.isdir(named) and not os.path.islink(named) and _core.renumbers_files(os.path.dirname(named))
        return self.files is None and any(q in self.paths for q in up)

    def recorded(self, d):
        """The game's record has files in the folder d, whatever became of them since."""
        under = os.path.normpath(d) + os.sep
        return any(o.startswith(under) for o in (self.paths if self.files is None else self.files))

    def holds(self, d):
        """The app's own files of this game, or this job's that took their place, are in the folder d."""
        under = os.path.normpath(d) + os.sep
        return any(q.startswith(under) and q in self.job.sigs and _still_made(self.job, q) for q in self.made) or any(o.startswith(under) and (self.files is None or self.as_written(o))
                   for o in (self.paths if self.files is None else self.files))

    def ours(self, p):
        """p, a file or a folder, is this job's own, what it's to replace, or the app's download of this game."""
        return self.file(p) or (os.path.normpath(p) not in self.named and self.holds(p))


LEFT_AS_IS = _i18n.N_("%s isn't RomM's copy, so it was left as it is")      # (a file of the owner's where one of a folder game's goes)
NOT_OVER = _i18n.N_("%s is already on the box and wasn't downloaded by RomM-o-Cera; not writing over it. Move or rename it, then try again")


def file_hash_ok(path, f, name=None):
    """(ok, algo) — compare a file with a RomM file record's checksums.
    ok is None when RomM's record can't vouch for it (no hash, or an archive
    type RomM hashes by content)."""
    import hashlib
    import zlib
    f = f or {}
    name = (name or f.get("file_name") or path).lower()
    if name.endswith(".zip"):
        members = f.get("archive_members") or []
        return zip_matches(path, members) if members else zip_content_ok(path, f)
    if name.endswith(CONTENT_HASHED):
        return None, None
    for key, algo in (("sha1_hash", "sha1"), ("md5_hash", "md5"), ("crc_hash", "crc")):
        want = f.get(key)
        if not want:
            continue
        if algo == "crc":
            c = 0
            with open(path, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 22), b""):
                    c = zlib.crc32(b, c)
            return ("%08x" % c) == want.lower().zfill(8), algo
        h = hashlib.new(algo)
        with open(path, "rb") as fh:
            for b in iter(lambda: fh.read(1 << 22), b""):
                h.update(b)
        return h.hexdigest() == want.lower(), algo
    return None, None


class _Jobs(list):
    """Downloader.jobs: a list that counts its changes, so job_for's index is made again only
    after one (a lookup per game on screen, every frame, scanned the whole queue)."""
    ver = 0

    def _counted(name):
        real = getattr(list, name)

        def f(self, *a):
            self.ver += 1
            return real(self, *a)
        return f
    for _n in ("append", "extend", "insert", "remove", "pop", "clear", "sort", "reverse",
               "__setitem__", "__delitem__", "__iadd__"):
        locals()[_n] = _counted(_n)
    del _n, _counted


class Board:
    """The queue sorted by what its jobs are doing (Downloader.board): lists in the queue's order."""
    __slots__ = ("key", "active", "paused", "pending", "finished", "failed", "done", "going")

    def __init__(self, key, jobs):
        self.key = key
        self.active, self.paused, self.pending, self.finished, self.failed, self.going = [], [], [], [], [], []
        self.done = 0                       # (a count: a big run's are thousands)
        for j in jobs:
            st = j.state
            if st == Job.QUEUED:
                self.active.append(j)
                self.pending.append(j)
            elif st == Job.PAUSED:
                self.paused.append(j)
                self.pending.append(j)
            elif st in Job.FINISHED:
                self.finished.append(j)
                if st == Job.FAILED:
                    self.failed.append(j)
                elif st == Job.DONE:
                    self.done += 1
            else:                           # downloading, checked or unpacked right now
                self.active.append(j)
                self.pending.append(j)
                self.going.append(j)


class Downloader:
    """One worker thread; downloads are sequential (one at a time saturates a
    typical link). The queue is the ordered list self.jobs: the worker takes
    the first Queued job, so reordering the list reorders the queue."""

    SLIM_KEYS = ("id", "name", "fs_name", "fs_name_no_ext", "fs_size_bytes", "platform_id",
                 "platform_slug", "regions", "summary", "metadatum", "path_cover_small",
                 "path_cover_large", "has_multiple_files", "has_nested_single_file", "_members",
                 "languages", "has_manual", "path_manual", "_extras", "_extras_want", "_extras_named", "_version")
    HISTORY_KEYS = ("id", "name", "fs_name", "fs_name_no_ext", "fs_size_bytes", "platform_id", "platform_slug",
                    "path_cover_small", "path_cover_large", "has_multiple_files", "_extras", "_extras_want",
                    "_extras_named", "_version")     # enough to list it again, and to try it again as the same ask (which update and
    #                                 DLC it set out for: Retry of one that failed for a lost update takes no older one)

    def __init__(self, api, library, cfg, persist=True):
        self.api = api
        self.library = library
        self.cfg = cfg
        self.persist = persist
        self.qlock = threading.Lock()
        self._aside_lock = threading.Lock()     # held while a save asked for by the UI thread is written (save_aside)
        self.cv = threading.Condition()
        self.hold = False             # "Pause all": the worker starts nothing new
        self.rate_limit = 0           # bytes/s, 0 = unlimited (rb_dl.py sets it while a game runs)
        self.hold_why = ""            # why the queue was put on hold by itself (RomM turned the token away)
        self.unpacking_bytes = 0      # space games handed to the post thread will still take
        self.es = _es.load_es_systems()
        self.unopenable = _es.load_es_unopenable()  # listed by ES, but its emulator can't open them
        self.jobs = []
        self._closed = False
        Downloader.instances.append(self)
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()
        threading.Thread(target=self._list_run, daemon=True).start()

    instances = []

    def close(self):
        """Stop the worker (after its current job; used by tests)."""
        self.pause_all()
        with self.cv:
            self._closed = True
            self.cv.notify_all()
        self.t.join(30)
        self.fold_log()

    # -- queue ------------------------------------------------------------
    def enqueue(self, rom, system, group=None, replace=None, save=True, pins=None, seen=_ANY):
        """replace: paths of a broken copy under another name (Check games): once
        RomM's copy is in, saves move over, playlists follow, and they're deleted.
        save=False: the caller saves the queue once when it's done adding.

        seen: for an ask that was decided from a look at the game's downloads a while ago (a game sent
        from RomM: remote.remote_round), what that look found: seen_as() of its latest download, None for
        none. The ask is taken only while that still holds and the game has no download queued, under way
        or paused; else nothing is changed and None is returned, for the asker to decide afresh from what
        is there now. So it never brings back a download the player cancelled since, nor changes one it
        didn't see. A plain ask (the player's) joins or restarts whatever is there, and a download it
        joins is another from then on (Job.uid)."""
        rom = self._pinned(rom, system)
        with self.cv:
            if seen is not _ANY and not self._as_seen([x for x in self.jobs if x.rom["id"] == rom["id"]], seen):
                return None
            j = next((x for x in self.jobs if x.rom["id"] == rom["id"] and x.active), None)
            if j is not None:
                self._ask(j, rom)
                j.renew()
            else:
                j = next((x for x in self.jobs if x.rom["id"] == rom["id"]
                          and x.state in (Job.PAUSED, Job.FAILED, Job.CANCELLED)), None)
                if j is not None:                    # re-use a paused/failed entry in place
                    again = j.state != Job.PAUSED    # (a paused one is still wanted as it was: _ask)
                    j.requeue()
                    if not again:
                        j.renew()
                    j.group = group or j.group
                    self._ask(j, rom, again=again)
                else:
                    # downloaded before and finished: this download is its row now (two "Ready to play"
                    # rows for one game otherwise, once it's deleted and downloaded again)
                    self.jobs = [x for x in self.jobs if not (x.rom["id"] == rom["id"] and x.state == Job.DONE)]
                    j = Job(rom, system, group)
                    self.jobs.append(j)
                self.cv.notify_all()
            if replace:
                j.replace = sorted(set(j.replace or []) | set(replace))
                self._pin(j, replace, pins)
        if save:
            self.save_queue()
        return j

    @staticmethod
    def seen_as(j):
        """A game's latest download (job_for's) as a look found it, for enqueue's seen."""
        return None if j is None else (j.uid, j.state)

    @staticmethod
    def _as_seen(mine, seen):
        """Are a game's downloads (mine: its jobs, in the queue's order) still as an earlier look found
        them (seen: seen_as of the latest), with none queued, under way or paused?"""
        if any(x.active or x.state == Job.PAUSED for x in mine):
            return False
        return Downloader.seen_as(mine[-1] if mine else None) == seen

    def enqueue_many(self, items, save=True, seen=None):
        """Queue [(rom, system, group)] at once, each as enqueue would (one already queued stays
        as it is; a paused, failed or cancelled one is queued again in its place; a finished one's
        row goes), with one look over the queue and one save. Returns their jobs, in order.
        seen: {rom id: enqueue's seen} for the ones asked on that condition: None in the place of
        one that wasn't taken."""
        out, add, drop = [], [], set()
        items = [(self._pinned(rom, system), system, group) for rom, system, group in items]
        with self.cv:
            by_id = {}
            for j in self.jobs:
                by_id.setdefault(j.rom["id"], []).append(j)
            for rom, system, group in items:
                mine = by_id.get(rom["id"], [])
                if seen is not None and rom["id"] in seen and not self._as_seen(mine, seen[rom["id"]]):
                    out.append(None)
                    continue
                j = next((x for x in mine if x.active), None)
                if j is None:
                    j = next((x for x in mine if x.state in (Job.PAUSED, Job.FAILED, Job.CANCELLED)), None)
                    if j is not None:
                        again = j.state != Job.PAUSED
                        j.requeue()
                        if not again:
                            j.renew()
                        j.group = group or j.group
                        self._ask(j, rom, again=again)
                    else:
                        drop.update(id(x) for x in mine if x.state == Job.DONE)
                        j = Job(rom, system, group)
                        add.append(j)
                        by_id[rom["id"]] = [x for x in mine if x.state != Job.DONE] + [j]
                else:
                    self._ask(j, rom)
                    j.renew()
                out.append(j)
            if drop:
                self.jobs = [x for x in self.jobs if id(x) not in drop]
            self.jobs.extend(add)
            self.cv.notify_all()
        if save:
            self.save_queue()
        return out

    def _pinned(self, rom, system):
        """The game as its job keeps it: with which update and DLC files it sets out to get
        ("_extras_want", extras.extras_want), when it's asked for with them and the record at hand
        lists its files. (One that doesn't: _process notes them the first time it runs.) So a job
        that waited, was paused or runs in another session doesn't quietly take an older update
        when RomM has lost the one it was queued for (extras.extras_still)."""
        if rom.get("_extras") and "_extras_want" not in rom and system in _extras.EXTRAS_SYSTEMS \
                and isinstance(rom.get("files"), list):
            return dict(rom, _extras_want=_extras.extras_want(_extras.romm_extra_files(rom, system, self.cfg)))
        return rom

    @staticmethod
    def _ask(j, rom, again=False):
        """What this ask wants of the game: itself, with its update and DLC too (rom["_extras"]: True)
        or only those ("only"). An ask for a game that has a download never makes that download less
        than it was for: one on its way that was only fetching those goes on to the game
        (_post_extras_only); one not started gets them too; the game it was for stays (an ask for
        only its update and DLC, as RomM's page sends for a game it takes to be here, adds those). So
        with which files (_united). again: the job had ended (failed, cancelled) and starts over, so
        just this ask. A paused one hadn't: it's joined as one waiting. True when that changed what
        it fetches."""
        was, want = j.rom.get("_extras"), rom.get("_extras")
        if not again:
            want = True if (was == "only" and want != "only") or (want and not was and j.state == Job.QUEUED) else was
        had, mine = Downloader._chosen(j.rom), Downloader._chosen(rom)
        if again:
            pick = mine
        elif was != want or j.state == Job.QUEUED:
            pick = Downloader._united(had, mine)
        else:
            pick = had                               # (under way: what it fetches is settled)
        new = dict({k: v for k, v in j.rom.items() if k not in ("_extras_want", "_extras_named")}, _extras=want)
        if want and pick is not None and isinstance(pick[0], list):
            new.update(_extras_want=pick[0], **({"_extras_named": True} if pick[1] else {}))
        keys = ("_extras", "_extras_want", "_extras_named")
        changed = [new.get(k) for k in keys] != [j.rom.get(k) for k in keys]
        if changed or again:
            j.rom = new
        return changed

    @staticmethod
    def _chosen(rom):
        """Which of its update and DLC an ask (or a job) is for: None when none, else (the files it set
        out for (_pinned) or None when not noted yet, True when those and no others: "_extras_named",
        a game sent from RomM with the files RomM named)."""
        if not rom.get("_extras"):
            return None
        pin = rom.get("_extras_want") if isinstance(rom.get("_extras_want"), list) else None
        return pin, bool(pin is not None and rom.get("_extras_named"))

    @staticmethod
    def _united(a, b):
        """Two asks' update and DLC (_chosen's) as one job fetches them: all of them when either
        wants all; else the files either names."""
        if a is None or b is None:
            return b if a is None else a
        if not (a[1] and b[1]):
            return b if a[1] else a
        ids = {w.get("id") for w in a[0] if isinstance(w, dict)}
        keys = {(w.get("name"), w.get("category")) for w in a[0] if isinstance(w, dict)}
        return a[0] + [w for w in b[0] if isinstance(w, dict) and w.get("id") not in ids
                       and (w.get("name"), w.get("category")) not in keys], True

    @staticmethod
    def _pin(j, paths, given=None):
        """What each file the user confirmed replacing was when the confirm opened (given: its
        pin_files), else now (file_sig): one changed or swapped since (while the confirm was up,
        or before a queued download runs) is no longer the one they named."""
        pins = dict(getattr(j, "replace_pins", None) or {})
        given = {os.path.normpath(k): v for k, v in (given or {}).items()}
        for p in paths:
            q = os.path.normpath(p)
            if q in given:
                pins[q] = given[q]
                continue
            try:
                pins[q] = _library.file_sig(p)
            except OSError:
                pins[q] = None
        j.replace_pins = pins

    def move(self, job, where):
        """where: "top", "up" or "down" (among the jobs not yet finished)."""
        with self.cv:
            if job not in self.jobs:
                return
            i = self.jobs.index(job)
            self.jobs.pop(i)
            if where == "top":
                first = next((k for k, j in enumerate(self.jobs) if j.state == Job.QUEUED), len(self.jobs))
                self.jobs.insert(first, job)
            elif where == "up":
                self.jobs.insert(max(0, i - 1), job)
            else:
                self.jobs.insert(min(len(self.jobs), i + 1), job)
        self.save_queue()

    def speed_limit(self):
        """Bytes a second downloads may take now, 0 for no limit: the lower of the limit set for
        every download (download_speed) and the one while a game runs (rate_limit)."""
        try:
            always = float((self.cfg or {}).get("download_speed", 0) or 0) * 1e6
        except (TypeError, ValueError):
            always = 0
        both = [x for x in (always, self.rate_limit) if x and x > 0]
        return min(both) if both else 0

    def hold_all(self):
        """Pause the whole queue (the running transfer stops; its .part stays)."""
        with self.cv:
            self.hold = True
            stopped = []
            for j in self.jobs:
                if j.state in (Job.DOWNLOADING, Job.VERIFYING, Job.EXTRACTING):
                    j.pause, j.resume = True, False
                    j.cancel.set()
                    stopped.append(j)
        self._stop_unpacks(stopped)
        self.save_queue()

    @staticmethod
    def _stop_unpacks(jobs):
        """Kill the 7z of these jobs (their cancel is set already) and wait for it,
        UNPACK_KILL_WAIT at most: see _PROC_LOCK. A 7z started after this sees
        the cancel and never runs (_run_7z checks it under the same lock)."""
        with _PROC_LOCK:
            procs = [(j, j.proc) for j in jobs if getattr(j, "proc", None) is not None]
        for j, p in procs:
            try:
                if p.poll() is None:
                    _kill_group(p)
                p.wait(timeout=UNPACK_KILL_WAIT)
            except (OSError, subprocess.TimeoutExpired) as e:
                _core.log("UNPACK %s: 7z not stopped: %r" % (j.name, e))

    def release_all(self):
        with self.cv:
            self.hold, self.hold_why = False, ""
            for j in self.jobs:
                if j.user_paused:                                  # one you paused yourself stays paused
                    continue
                if j.state == Job.PAUSED:
                    j.requeue()
                elif j.pause and j.active:                         # Pause all hasn't stopped it yet
                    j.resume = True
            self.cv.notify_all()
        self.save_queue()

    def _unhold_if_empty(self):
        """Pause all paused the downloads there were: once none is left waiting or paused
        (cancelled, removed, cleared or finished), the next ones you queue start. The hold
        RomM's refusal put on (hold_why) stays until the box is paired again."""
        with self.cv:
            if self.hold and not self.hold_why and not any(j.active or j.state == Job.PAUSED for j in self.jobs):
                self.hold = False
                _core.log("QUEUE empty: Pause all is off")
                return True
        return False

    def _unhold_soon(self):
        """_unhold_if_empty now, or once at the end of one_save(): checked after each of 4,000
        cancels it read every job each time, and froze the screen for seconds."""
        if getattr(self, "_deferred", 0):
            self._unhold_due = True
        else:
            self._unhold_if_empty()

    def force_job(self, job):
        """Download this one now, outside the download hours."""
        with self.cv:
            job.force = True
            if job.state in (Job.PAUSED, Job.FAILED, Job.CANCELLED):
                job.requeue()
                job.force = True
            self.cv.notify_all()

    def pause_job(self, job):
        """Pause one download (keeps its .part and its place in the queue)."""
        with self.cv:
            job.user_paused = True
            if job.state == Job.QUEUED:
                job.state, job.message = Job.PAUSED, _i18n.tr("Paused")
            elif job.active:
                job.pause, job.resume = True, False
                job.cancel.set()
        self._stop_unpacks([job])
        self.save_queue()

    def resume_job(self, job):
        with self.cv:
            if job.state in (Job.PAUSED, Job.FAILED, Job.CANCELLED):
                job.requeue()
                self.cv.notify_all()
            elif job.pause and job.active:                         # its pause hasn't stopped it yet
                job.resume = True
        self.save_queue()

    def _part_files(self, job):
        """A download's partial files on disk (only those it began: one of the owner's may be in the game's folder;
        only inside roms/<system>, and its update and DLC's in their own folder)."""
        sysdir = os.path.join(_core.ROMS_ROOT, job.system)
        base = _core.rom_dest(job.rom, job.system)
        extras = []
        if job.rom.get("_extras") and job.system in _extras.EXTRAS_SYSTEMS:
            extras = _extras.extras_parts(job.rom)
        if not base:
            return extras
        cands = [base + ".part"]
        if job.parts is not None:
            cands += [p for p in job.parts if p not in cands and p not in extras]
        elif os.path.isdir(base):
            cands += [os.path.join(dp, f) for dp, _, fs in os.walk(base) for f in fs if f.endswith(".part")]
        return [p for p in cands if os.path.isfile(p) and _core._inside(p, sysdir)] + extras

    def part_bytes(self, job):
        """Bytes of a download's partial files on disk (what cancelling deletes)."""
        n = 0
        for p in self._part_files(job):
            try:
                n += os.path.getsize(p)
            except OSError:
                pass
        return n

    def _drop_parts(self, job):
        """Delete a cancelled/removed download's partial files, and the finished
        files it created (a folder game's members, an archive waiting to be
        unpacked): left behind, ES would list a broken game nothing can delete.
        Never a file that was there before the job (repair over an installed copy)."""
        sysdir = os.path.join(_core.ROMS_ROOT, job.system)
        made = [p for p in job.made if os.path.isfile(p) and not os.path.islink(p) and _core._inside(p, sysdir) and _still_made(job, p)]
        # an unpack of one of them killed while moving its files in left part of the
        # game where it lands: with its archive gone nothing would finish or list
        # it, and ES would list (and Play start) a broken game. Gone with it, unless
        # installed.json records it there (drop_unfinished_move says why that's safe),
        # or something there is newer than the unpack (put there by hand since: Free
        # up space offers it, and deletes it only when asked).
        for p in made:
            for marker in _leftovers.move_markers(os.path.dirname(p), p, job.rom.get("id")):
                _leftovers.drop_unfinished_move(marker, sysdir, keep=job.replace or (), if_untouched=True)
        for p in self._part_files(job) + made:
            try:
                os.remove(p)
            except OSError:
                pass
        for p in made:                         # (a folder game's archive: all it moved in is in made)
            if os.path.dirname(os.path.dirname(p)) == os.path.normpath(sysdir):
                _leftovers.drop_move_markers(list(_leftovers.move_markers(sysdir, p, job.rom.get("id"))))
        base = _core.rom_dest(job.rom, job.system)
        if made and base and _core._inside(base, sysdir):
            base = os.path.normpath(base)
            for p in made:                     # the game's own folders it emptied (only empty ones go)
                d = os.path.dirname(os.path.normpath(p))
                while d == base or d.startswith(base + os.sep):
                    try:
                        os.rmdir(d)
                    except OSError:
                        break
                    d = os.path.dirname(d)
        job.made, job.checked, job.parts, job.sigs = [], [], [], {}

    def cancel_job(self, job, only=None):
        """only: cancel it only while it is still the download noted under that Job.uid (a request
        cancelled in RomM stops the download it queued, never one the player has asked for since).
        False when it wasn't, nothing changed."""
        drop = False
        with self.cv:
            if only is not None and job.uid != only:
                return False
            if job.state in (Job.QUEUED, Job.PAUSED):
                job.state, job.message = Job.CANCELLED, _i18n.tr("Cancelled")
                drop = True
            elif job.active:
                job.pause = job.resume = False
                job.cancel.set()               # the worker drops the partial when it stops
        self._stop_unpacks([job])
        if drop:
            self._drop_parts(job)
        self._unhold_soon()
        self.save_queue()
        return True

    def remove(self, job):
        """Drop a finished/failed/cancelled/paused job from the list."""
        drop = False
        with self.cv:
            if job in self.jobs and not (job.active and job.state != Job.QUEUED):
                if job.state == Job.QUEUED:
                    job.state = Job.CANCELLED
                drop = job.state != Job.DONE
                self.jobs.remove(job)
        if drop:
            self._drop_parts(job)
        self._unhold_soon()
        self.save_queue()

    def clear_finished(self):
        with self.cv:
            n = len(self.jobs)
            self.jobs = [j for j in self.jobs if j.active or j.state == Job.PAUSED]
            n -= len(self.jobs)
        if self._unhold_if_empty() or n:
            self.save_queue()              # the history on disk goes too
        return n

    # -- persistence: pending jobs survive exit, reboot, or a hand-over to rb_dl.py
    @contextlib.contextmanager
    def one_save(self):
        """Many jobs changed in a row (retry, cancel or pause several): their saves become one,
        at the end. Without it each requeued job writes the whole queue again."""
        self._deferred = getattr(self, "_deferred", 0) + 1
        try:
            yield
        finally:
            self._deferred -= 1
            if not self._deferred:
                if getattr(self, "_unhold_due", False):
                    self._unhold_due = False
                    self._unhold_if_empty()
                self.save_queue()

    def save_queue(self):
        if not self.persist or getattr(self, "_deferred", 0):
            return
        ev = self._aside
        if ev is not None and threading.current_thread() is threading.main_thread():
            ev.set()                  # (save_aside)
            return
        self._save_now()

    _aside = None                     # save_aside: set when the queue is to be saved

    def save_aside(self, on=True):
        """on: a save the UI thread asks for (a game queued, moved or paused with a button) is written by
        a thread of its own, within moments, so a slow card never holds up the screen. Off: that one is
        written, if it's still to be, and from then on each save is on disk when save_queue returns."""
        if on:
            if self._aside is None:
                self._aside = threading.Event()
                threading.Thread(target=self._save_asides, args=(self._aside,), name="save-queue", daemon=True).start()
            return
        ev = self._aside
        if ev is not None:
            self._aside = None
            with self._aside_lock:            # (one under way ends first: nothing writes the queue behind the caller)
                due = ev.is_set()
                ev.stopped = True
            ev.set()                          # its thread ends
            if due:
                self._save_now()

    def _save_asides(self, ev):
        while True:
            ev.wait()
            with self._aside_lock:
                if getattr(ev, "stopped", False):
                    return
                ev.clear()                    # (before the save: what's changed during it is saved again)
                try:
                    self._save_now()
                except Exception as e:        # noqa: BLE001 — this thread goes on: the next save may go through
                    self.unsaved = True
                    _core.log("queue save failed: %r" % e)

    def _save_now(self):
        try:
            self._save_queue()        # (which notes that it went through, under its lock)
        except OSError as e:          # e.g. disk full: never take the worker down
            self.unsaved = True       # (noted there already; here only for one that failed before it got that far)
            _core.log("queue save failed: %r" % e)
    unsaved = False                   # the last save didn't go through: the queue on disk is an older one

    def saved(self):
        """Is the queue on disk the queue as it stands? A save that failed is tried again first. For who
        notes elsewhere that a game was queued (a kept collection's games seen): only once the job itself
        would survive this process ending, or the note outlives the job and the game never comes."""
        if not self.persist:
            return True               # (nothing of this queue is kept: there's none to fall behind)
        if getattr(self, "_deferred", 0):
            return False              # (saved when one_save ends)
        ev = self._aside
        with self._aside_lock:                # (one being written for the UI thread: wait for how it went)
            if self.unsaved or (ev is not None and ev.is_set()):
                if ev is not None:
                    ev.clear()
                self._save_now()
            return not self.unsaved

    def _save_queue(self):
        """Write the queue as it stands, and note whether that went through (unsaved), both under the one
        lock: noted after it, a save that went through could clear the failure of a later one (two threads
        save: the worker, and whoever queued), and saved() would answer for a queue that isn't on disk."""
        with self.qlock:
            try:
                pend, fin, gone = [], [], Job.FINISHED
                for j in list(self.jobs):
                    if j.state in gone:
                        fin.append(j)
                    else:                              # queued, under way or paused
                        pend.append(self._entry(j))
                # finished ones (Activity's list) survive a restart too: the last HISTORY_KEEP of them
                done = [self._entry(j, history=True) for j in fin[-HISTORY_KEEP:]]
                os.makedirs(_core.DATA_DIR, exist_ok=True)
                self._write_queue(bool(self.hold), pend, done)
            except OSError:
                self.unsaved = True
                raise
            self.unsaved = False

    def _entry(self, j, history=False):
        """The job as the saved queue lists it (pending, or as history), made again only after
        one of its Job.SAVED changed: a save looks at every job, thousands of them in a big queue."""
        k = "_hist" if history else "_pend"
        got, ver = j.__dict__.get(k), j.saved_ver      # (the version first: a change while it's built makes it stale)
        if got is not None and got[0] == ver:
            return got[1]
        if history:
            e = {"rom": {key: j.rom.get(key) for key in self.HISTORY_KEYS if j.rom.get(key) is not None},
                 "system": j.system, "group": j.group, "state": j.state, "message": j.message,
                 "verified": j.verified, "chd_task": j.chd_task, "chd_mode": getattr(j, "chd_mode", None),
                 "uid": j.uid}
            if j.state == Job.FAILED:             # what it has on disk, and was to replace: for Retry, and Remove to clean up
                e.update({k: v for k, v in (("made", list(j.made)), ("sigs", self._sigs_of(j)), ("replace", j.replace),
                                            ("replace_pins", getattr(j, "replace_pins", None))) if v}, parts=j.parts)
            if getattr(j, "warn", ""):
                e["warn"] = j.warn            # what its message says after ", but " (read by Activity, not parsed)
            if getattr(j, "save_restored", False):
                e["save_restored"] = True
        else:
            # the game's media for ES ride along as paths (_es_media), not RomM's whole metadata
            e = {"rom": self._saved_rom(j), "system": j.system,
                 "group": j.group, "paused": bool(j.user_paused), "replace": j.replace or None,
                 "replace_pins": getattr(j, "replace_pins", None) or None,
                 "made": list(j.made) or None, "sigs": self._sigs_of(j) or None, "parts": getattr(j, "parts", None), "checked": list(getattr(j, "checked", None) or []) or None,
                 "uid": j.uid}
        j.__dict__[k] = (ver, e)
        return e

    @staticmethod
    def _sigs_of(j):
        return dict(j.sigs)               # (a copy: more are added while it's written)

    def _saved_rom(self, j):
        """The part of j.rom the saved queue keeps, made again only when the record is another or
        has grown (the archive listing lands in it): a save looks at every job, and one per job
        state change otherwise rebuilt thousands of them each time."""
        rom, key = j.rom, (len(j.rom), id(j.rom.get("_members")))
        got = getattr(j, "_saved", None)
        if got is None or got[0] is not rom or got[1] != key:
            got = j._saved = (rom, key, dict({k: rom.get(k) for k in self.SLIM_KEYS}, _es_media=_library.es_media(rom),
                                                _version=_library.version_label(rom)))
        return got[2]

    # The queue on disk is a whole copy (download-queue.json, in the format every release reads)
    # plus a log of what changed since (core.read_queue). A save that only finishes, pauses or
    # updates jobs already in the copy appends those few lines; one that adds or reorders jobs, or
    # a log grown as big as the copy (at least LOG_MIN), writes a new copy and empties the log. A
    # save per job otherwise rewrites the whole queue: a 4,000-game queue wrote ~30 GB that way.
    LOG_MIN = 64 << 10

    def _write_queue(self, held, pend, done):
        last, path, log = getattr(self, "_disk", None), _core.QUEUE_PATH, _core.queue_changes_path()
        ids = [e["rom"].get("id") for e in pend]
        change = None
        if last is not None and None not in ids and len(set(ids)) == len(ids):
            try:
                on_disk = (os.stat(path).st_mtime_ns, os.path.getsize(path), os.path.getsize(log))
            except OSError:
                on_disk = None
            if on_disk == (last["mtime"], last["size"], last["log"]):   # nobody else wrote it since
                change = self._queue_change(last, held, pend, ids, done)
        if change == {}:
            return
        line = json.dumps(dict(change, g=last["gen"]), separators=(",", ":")) + "\n" if change else ""
        if change is None or last["log"] + len(line) > max(self.LOG_MIN, last["size"]):
            gen = os.urandom(6).hex()
            _core.atomic_write_json(path, {"held": held, "jobs": pend, "history": done, "gen": gen,
                                           "hk": HISTORY_KEEP})
            open(log, "w").close()            # its lines name the old copy: ignored even if this doesn't happen
            last = {"gen": gen, "mtime": os.stat(path).st_mtime_ns, "size": os.path.getsize(path), "log": 0,
                    "path": path}
        else:
            with open(log, "a") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
            last["log"] = os.path.getsize(log)
        last.update(held=held, ids=ids, jobs=dict(zip(ids, pend)), history=done)
        self._disk = last

    def fold_log(self):
        """Leave the saved queue as one whole file with no log beside it, as releases before the
        log read it (one gone back to after an update reads only download-queue.json): when this
        process is done with the queue (close, an update, exit; a save after it is folded at exit)."""
        self.save_aside(False)
        last = getattr(self, "_disk", None)
        if not self.persist or last is None or last.get("path") != _core.QUEUE_PATH or not last["log"]:
            return
        try:                                  # rb_dl, started as the app closes, may have the queue already
            mine = (os.stat(_core.QUEUE_PATH).st_mtime_ns, os.path.getsize(_core.QUEUE_PATH),
                    os.path.getsize(_core.queue_changes_path())) == (last["mtime"], last["size"], last["log"])
        except OSError:
            mine = False
        if mine:
            self._disk = None                 # a whole copy, whatever changed
            self.save_queue()

    @staticmethod
    def _queue_change(last, held, pend, ids, done):
        """What one log line must say to turn the copy on disk (last) into this queue: {} for
        nothing, None when a log line can't say it (jobs added or moved, the history not just
        grown at its end)."""
        old = last["ids"]
        it = iter(old)
        if not all(rid in it for rid in ids):           # not the old order with some gone
            return None
        history = last["history"]
        if done == history:
            grew = []
        else:
            grew = next((done[len(done) - k:] for k in range(1, len(done) + 1)
                         if (history + done[len(done) - k:])[-HISTORY_KEEP:] == done), None)
            if grew is None:
                return None
        kept = set(ids)
        change = {}
        if held != last["held"]:
            change["held"] = held
        gone = [rid for rid in old if rid not in kept]
        if gone:
            change["x"] = gone
        changed = [e for rid, e in zip(ids, pend) if last["jobs"][rid] != e]
        if changed:
            change["j"] = changed
        if grew:
            change["h"] = grew
        return change

    @staticmethod
    def saved_queue():
        try:
            data = _core.read_queue()
        except OSError:
            return []
        except ValueError:
            _core._keep_unreadable(_core.QUEUE_PATH)         # the next save replaces it: keep what's there
            return []
        return data.get("jobs", []) if isinstance(data, dict) else data   # old format: a list

    @staticmethod
    def saved_held():
        try:
            data = _core.read_queue()
        except (OSError, ValueError):
            return False
        return bool(isinstance(data, dict) and data.get("held"))

    @staticmethod
    def saved_history():
        try:
            data = _core.read_queue()
        except (OSError, ValueError):
            return []
        got = data.get("history") if isinstance(data, dict) else None
        return got if isinstance(got, list) else []

    def _restore_history(self):
        """The finished downloads a previous session listed, back in Activity
        (oldest first, before anything this session adds). Never announced
        again: restored is True."""
        if getattr(self, "_history_loaded", False):
            return
        self._history_loaded = True
        old = []
        for it in self.saved_history():
            rom = it.get("rom") if isinstance(it, dict) else None
            if not (isinstance(rom, dict) and rom.get("id") and it.get("system")
                    and it.get("state") in Job.FINISHED):
                continue
            j = Job(rom, it["system"], it.get("group"))
            j.state, j.message, j.verified = it["state"], it.get("message") or "", it.get("verified")
            j.warn = it.get("warn") if isinstance(it.get("warn"), str) else ""
            j.chd_task, j.chd_mode, j.restored = it.get("chd_task"), it.get("chd_mode"), True
            j.save_restored = it.get("save_restored") is True
            if isinstance(it.get("uid"), str):           # (a queue file of an earlier version has none: a new one)
                j.uid = it["uid"]
            if j.state == Job.FAILED:
                j.made, j.sigs = [p for p in it.get("made") or [] if isinstance(p, str)], dict(it.get("sigs") or {})
                j.parts = [p for p in it["parts"] if isinstance(p, str)] if isinstance(it.get("parts"), list) else None
                j.replace, pins = it.get("replace") or None, it.get("replace_pins") or {}
                j.replace_pins = {q: pins.get(q) for q in map(os.path.normpath, j.replace or [])}     # (one it says nothing of: not that one)
            j.done_bytes = j.total_bytes
            old.append(j)
        if old:
            with self.cv:
                self.jobs[:0] = old

    def resume(self):
        """Re-queue what a previous session (or rb_dl.py) left pending; a queue
        that was paused with "Pause all" stays paused. The finished ones it
        listed come back too, as history."""
        if self.saved_held():
            with self.cv:
                self.hold = True
        self._restore_history()
        saved = [it for it in self.saved_queue() if it.get("rom", {}).get("id") and it.get("system")]
        n = 0
        with self.cv:                     # (reentrant) the worker starts none of them before they're as they were
            were = {id(x) for x in self.jobs}
            jobs = self.enqueue_many([(it["rom"], it["system"], it.get("group")) for it in saved], save=False)
            for it, j in zip(saved, jobs):
                if id(j) not in were and isinstance(it.get("uid"), str):
                    j.uid = it["uid"]              # the download it was (one from an earlier version has none: a new one)
                if it.get("replace"):
                    j.replace = sorted(set(j.replace or []) | set(it["replace"]))
                    # what the files were when the user confirmed, not now (swapped while it was closed)
                    j.replace_pins = dict(it.get("replace_pins") or {}) or \
                        {os.path.normpath(p): None for p in it.get("replace") or []}
                if it.get("made") and not j.made:         # what it had created before the restart
                    j.made, j.sigs = [p for p in it["made"] if isinstance(p, str)], dict(it.get("sigs") or {})
                    j.checked = [p for p in it.get("checked") or [] if isinstance(p, str)]
                if not j.parts:
                    j.parts = [p for p in it["parts"] if isinstance(p, str)] if isinstance(it.get("parts"), list) else None
                if it.get("paused"):
                    j.user_paused = True
                    if j.state == Job.QUEUED:
                        j.state, j.message = Job.PAUSED, _i18n.tr("Paused")
                n += 1
        if self._unhold_if_empty() or n:  # (a Pause all saved with nothing left: an older version's)
            self.save_queue()            # once, whole: never a partly re-added queue on disk
        return n

    def pause_all(self):
        """Stop transfers but keep them queued (partials resume via Range)."""
        with self.cv:                      # the lock _failed / resume_job decide pause and resume under
            stopped = [j for j in self.jobs if j.active]
            for j in stopped:
                j.pause, j.resume = True, False
                j.cancel.set()
            waiting = getattr(self, "_installing", None)       # a waiting install being tried: it stays waiting
            if waiting is not None:
                waiting.cancel.set()
            self.cv.notify_all()
        self._stop_unpacks(stopped)        # before it returns: closing the app must not leave a 7z running
        self.save_queue()

    def pending_count(self):
        return len(self.board().pending)

    def moving_jobs(self):
        """Jobs whose unpacked files are being moved into place right now."""
        return [j for j in list(self.jobs) if getattr(j, "moving", False)]

    def wait_moves(self, timeout=MOVE_WAIT, tick=None, sleep=None):
        """Wait while a game's files are being moved into place (the one part of
        an unpack that mustn't be cut short), at most timeout seconds; tick(jobs,
        waited) on each poll. Returns True when none is moving any more."""
        clock, sleep = time.monotonic, sleep or time.sleep
        t0 = clock()
        while True:
            busy = self.moving_jobs()
            waited = clock() - t0
            if not busy or waited >= timeout:
                if busy:
                    _core.log("MOVE %s still going after %d s" % (busy[0].name, waited))
                return not busy
            if tick:
                tick(busy, waited)
            sleep(0.1)

    @property
    def jobs(self):
        return self._jobs

    @jobs.setter
    def jobs(self, jobs):
        self._jobs = jobs if isinstance(jobs, _Jobs) else _Jobs(jobs)

    def job_for(self, rom_id):
        """The latest job for this game, or None."""
        jobs, idx = self._jobs, getattr(self, "_idx", None)
        if idx is None or idx[0] is not jobs or idx[1] != jobs.ver:
            ver = jobs.ver                           # before the copy: a change made meanwhile makes it stale
            by_id = {}
            for j in list(jobs):
                by_id[j.rom["id"]] = j               # the later one wins, as a scan from the end found it
            idx = self._idx = (jobs, ver, by_id)
        return idx[2].get(rom_id)

    def board(self):
        """The queue as a Board, made again only after a job came, went or changed what it's doing:
        the screens ask several times a frame, and a big queue is thousands of jobs. Read-only."""
        jobs = self._jobs
        key = (id(jobs), jobs.ver, _LAST_VER[0])        # (read before the jobs: a change meanwhile makes it stale)
        got = getattr(self, "_board", None)
        if got is None or got.key != key:
            got = self._board = Board(key, list(jobs))
        return got

    def active_count(self):
        return len(self.board().active)

    # -- worker -------------------------------------------------------------
    def _next(self):
        with self.cv:
            while True:
                if self._closed:
                    return None
                now = time.time()
                for j in self.jobs:
                    if self.hold and not j.force:
                        continue                 # "Pause all" ("Download now" still goes)
                    if j.state != Job.QUEUED:
                        continue
                    if j.cancel.is_set():
                        j.state = Job.PAUSED if j.pause else Job.CANCELLED
                        continue
                    if j.retry_at > now:
                        continue
                    if not j.force and not _config.in_download_hours(self.cfg):
                        continue                 # waits for the download hours
                    j.state = Job.DOWNLOADING
                    return j
                self.cv.wait(WORKER_POLL)

    def _run(self):
        while True:
            j = self._next()
            if j is None:
                return
            self.save_queue()
            try:
                post = self._process(j)
                if post is not None:
                    if self._overlap(post):
                        self._hand_off(j, post)       # unpacks in the post thread; next download starts
                        continue
                    self._post(j, post)
            except Exception as e:                # every outcome is recorded on the job
                self._failed(j, e)
            self._settled(j)

    def _failed(self, j, e):
        """Record how a job ended when it didn't finish (shared by both threads)."""
        if isinstance(e, Cancelled):
            with self.cv:                  # pause/resume/cancel decide under the same lock
                if j.pause and j.resume:   # resumed before it stopped: the .part resumes it
                    j.requeue()
                    self.cv.notify_all()
                    return
                if not j.pause:
                    self._drop_parts(j)    # before the state flips: "Cancelled" means cleaned up
                j.state = Job.PAUSED if j.pause else Job.CANCELLED
                j.message = _i18n.tr("Paused") if j.pause else _i18n.tr("Cancelled")
        elif isinstance(e, _core.NoSpace):
            if not j.short_space:
                _core.log("SPACE %s: %s (keeping %s free)" % (j.name, e, _core.human_size(_config.keep_free_bytes(self.cfg))))
            j.state, j.message, j.speed = Job.QUEUED, str(e), 0.0
            j.short_space, j.retry_at = e.short, time.time() + SPACE_RECHECK
        elif isinstance(e, _core.AuthRejected):
            # every download would fail the same way: they all wait, said once, until the box is
            # paired again and the queue resumed
            j.state, j.message, j.speed = Job.QUEUED, "", 0.0
            if not self.hold:
                _core.log("AUTH %s: %s; the queue is on hold" % (j.name, e))
            self.hold, self.hold_why = True, _i18n.trv(AUTH_HOLD)
        elif isinstance(e, OutsideHours):
            j.state, j.message, j.speed = Job.QUEUED, _i18n.tr("Waiting for download hours"), 0.0
            _core.log("HOURS %s: paused until %s" % (j.name, _config.hours_label(_config.config_value(self.cfg, "download_hours"))))
        elif isinstance(e, (NetError, ChecksumError)):
            j.attempts += 1
            limit = 1 if isinstance(e, ChecksumError) else len(RETRY_DELAYS)
            if j.attempts <= limit:
                delay = RETRY_DELAYS[j.attempts - 1]
                j.state, j.retry_at = Job.QUEUED, time.time() + delay
                j.message = _i18n.tr("%(error)s Retrying in %(seconds)d s.") % {"error": e, "seconds": delay}
                j.retry_why = str(e)
                _core.log("RETRY %s (%d): %s" % (j.name, j.attempts, e))
            else:
                j.state, j.message = Job.FAILED, str(e)[:160]
                j.status = _core.http_status(e)
                _core.log("FAIL %s: %s" % (j.name, j.message))
        else:  # keep the worker alive whatever happens
            j.state = Job.FAILED
            # our own errors are written to be shown; anything else could carry
            # request details, so only its type goes on screen / in the log
            j.message = (str(e) if isinstance(e, (_core.RommError, OSError, zipfile.BadZipFile))
                         else _i18n.tr("Error (%s)") % e.__class__.__name__)[:160]
            j.status = _core.http_status(e) if isinstance(e, _core.RommError) else None
            _core.log("FAIL %s: %s" % (j.name, j.message))

    def _settled(self, j):
        if j.state == Job.DONE and j.group:
            try:
                self._finish_group(j.group, j.system)
            except Exception as e:
                _core.log("group %s: %r" % (j.group.get("base"), e))
        if j.state in Job.FINISHED:
            # what the saved history keeps, as a restart brings it back (_process merged RomM's whole
            # record in: ~30 KB a game, held until Clear finished): Activity's row, Play now and a
            # retry (which fetches it again) need no more
            j.rom = {k: j.rom[k] for k in self.HISTORY_KEYS if k in j.rom}
            j._saved = None                   # (it held the whole record)
            j.__dict__.pop("_pend", None)
            self._unhold_if_empty()           # (a "Download now" while paused, the last one)
        self.save_queue()

    # -- archive listings for the space forecast -----------------------------
    def _list_run(self):
        """Read the member list of each waiting job's archive RomM didn't list
        (zip_listing), once per job, so queue_forecast counts what it really
        unpacks to. Its own thread: a few small ranged GETs, never the UI's."""
        while True:
            with self.cv:
                while True:
                    if self._closed:
                        return
                    j = next((j for j in self.jobs if j.state in (Job.QUEUED, Job.PAUSED) and not j.listing_tried
                              and needs_listing(j.rom, j.system)), None)
                    if j is not None:
                        break
                    self.cv.wait(WORKER_POLL)
                j.listing_tried = True
                rom = j.rom
            try:
                got = zip_listing(self.api, rom, j.system)
            except Exception as e:         # NetError, or anything else: the estimate stands
                _core.log("LIST %s: %s" % (j.name, e.__class__.__name__))
                continue
            if j.rom is not rom and j.rom.get("id") == rom.get("id") and "_members" not in j.rom:
                j.rom["_members"] = got    # the job's record was replaced meanwhile
            j.touch()                      # zip_listing put it in j.rom in place
            self.save_queue()

    # -- unpacking while the next download runs ------------------------------
    allow_overlap = True          # rb_dl.py (background, mostly while a game runs) turns it off
    POST_BACKLOG = 2              # one unpacking + one waiting; the next download waits beyond that

    def _overlap(self, post):
        return self.allow_overlap and _config.config_value(self.cfg, "extract_parallel") and post.get("heavy")

    def _hand_off(self, j, post):
        with self.cv:
            if not hasattr(self, "_post_q"):
                self._post_q, self._post_busy = [], 0
                threading.Thread(target=self._post_run, daemon=True).start()
            while len(self._post_q) + self._post_busy >= self.POST_BACKLOG and not self._closed:
                self.cv.wait(WORKER_POLL)              # disk is busy enough: wait before downloading more
            j.state, j.message, j.speed = Job.EXTRACTING, _i18n.tr("Waiting to unpack"), 0.0
            j.unpack_wait = True
            self._post_q.append((j, post))
            self.unpacking_bytes += post.get("extra", 0)
            self.cv.notify_all()

    def _post_run(self):
        while True:
            with self.cv:
                while not self._post_q:
                    if self._closed:
                        return
                    self.cv.wait(WORKER_POLL)
                j, post = self._post_q.pop(0)
                self._post_busy += 1
            try:
                self._post(j, post)
            except Exception as e:
                self._failed(j, e)
            finally:
                with self.cv:
                    self._post_busy -= 1
                    self.unpacking_bytes = max(0, self.unpacking_bytes - post.get("extra", 0))
                    self.cv.notify_all()
            self._settled(j)

    def unpacking(self):
        """Jobs waiting for or in the post thread."""
        with self.cv:
            return [j for j, _ in getattr(self, "_post_q", [])]

    # -- transfer ------------------------------------------------------
    def _fetch(self, j, url_path, dest, size_hint, record=None, name=None, part=None):
        """Resumable GET into dest (via dest.part), then checksum against the
        RomM file record. Updates j progress; honours self.rate_limit.
        name: what the file is called in the end, when dest is only where it waits (its ending says how it's checked).
        part: its partial file, when dest + ".part" is someone else's."""
        name, free = name or dest, not os.path.lexists(dest)
        part = part or dest + ".part"
        if j.parts is not None and part not in j.parts:
            j.parts = j.parts + [part]                    # a new list, as made; saved, so a cancel after a power cut finds it
            self._noted(j, now=(size_hint or 0) >= self.NOTED_SIZE)
        have = os.path.getsize(part) if os.path.exists(part) else 0
        page_ok = name.lower().endswith((".htm", ".html"))   # the one game file that may be a web page
        if have and not page_ok:
            try:
                with open(part, "rb") as f:
                    head = f.read(WEB_PAGE_SNIFF)
            except OSError:
                head = b""
            if looks_like_web_page(head):
                os.remove(part)            # a sign-in page an older version kept: never resumed onto
                _core.log("DL %s: dropped a .part that is a web page" % j.name)
                have = 0
        headers = {"Range": "bytes=%d-" % have} if have else {}
        try:
            r = self.api.s.get(self.api.base + url_path, headers=headers,
                               stream=True, timeout=(10, 60))
        except requests.exceptions.SSLError:
            raise _core.RommError(_i18n.tr("TLS certificate rejected")) from None
        except Exception as e:
            raise NetError(_i18n.tr("Download interrupted (%s).") % e.__class__.__name__) from None
        if r.status_code == 416:      # .part already complete (verified below)
            _net.discard(r)
        elif r.status_code in (429, 500, 502, 503, 504):
            _net.discard(r)
            err = NetError(_i18n.tr("RomM busy (HTTP %d).") % r.status_code)
            err.status = r.status_code
            raise err
        elif r.status_code in (401, 403):
            _net.discard(r)                # the token, not this game: the whole queue waits (see _failed)
            err = _core.AuthRejected(_i18n.tr("RomM rejected the token (HTTP %d)") % r.status_code)
            err.status = r.status_code
            raise err
        elif r.status_code not in (200, 206):
            _net.discard(r)
            err = _core.RommError(_i18n.tr("Download failed: HTTP %d") % r.status_code)
            err.status = r.status_code
            raise err
        elif _is_web_page_type(r) and not page_ok:
            _net.discard(r)                # a sign-in or proxy page: worth trying again, never kept
            raise NetError(_i18n.trv(WEB_PAGE))
        else:
            if r.status_code == 200:
                have = 0
            elif have and _range_start(r) != have:
                # a 206 that isn't the rest of the .part (a proxy answering from 0, or
                # another range): appending it would corrupt the file
                if _range_start(r) == 0:
                    have = 0                       # the whole file after all: write it over the .part
                else:
                    _net.discard(r)
                    os.remove(part)                # start over from 0 next time
                    raise NetError(_i18n.tr("The server resumed at the wrong place; starting over."))
            chunks, head = r.iter_content(1 << 18), b""
            if not have and not page_ok:
                # the start of the file: a page without the text/html type is
                # caught by its first bytes, before anything is written over the .part
                try:
                    for chunk in chunks:
                        head += chunk
                        if len(head) >= WEB_PAGE_SNIFF:
                            break
                except Exception as e:
                    r.close()
                    raise NetError(_i18n.tr("Download interrupted (%s).") % e.__class__.__name__) from None
                if looks_like_web_page(head):
                    r.close()
                    raise NetError(_i18n.trv(WEB_PAGE))
            j.done_bytes += have
            t0, b0 = time.time(), j.done_bytes
            lim_t0, lim_b = time.time(), 0
            j.last_data = time.time()
            try:
                with open(part, "ab" if have else "wb") as f:
                    for chunk in itertools.chain([head] if head else [], chunks):
                        if j.cancel.is_set():
                            r.close()
                            raise Cancelled()
                        f.write(chunk)
                        if record is not None and size_hint and f.tell() > size_hint:
                            # more than the exact file RomM described (a multi-file rom's zip,
                            # made on the fly, has no exact size): never let a server fill the disk
                            r.close()
                            f.close()
                            os.remove(part)
                            raise _core.RommError(_i18n.tr("The server sent more than the file's size; download stopped."))
                        if not j.force and not _config.in_download_hours(self.cfg):
                            r.close()
                            raise OutsideHours()
                        j.done_bytes += len(chunk)
                        j.got += len(chunk)          # (only what came over the network: Activity's pace)
                        dt = time.time() - t0
                        if dt >= 1.0:
                            j.speed = (j.done_bytes - b0) / dt
                            t0, b0 = time.time(), j.done_bytes
                        j.last_data = time.time()
                        limit = self.speed_limit()
                        if limit:
                            lim_b += len(chunk)
                            ahead = lim_b / limit - (time.time() - lim_t0)
                            if ahead > 0:
                                time.sleep(min(ahead, 2.0))
                        else:
                            lim_t0, lim_b = time.time(), 0
            except (Cancelled, OutsideHours):
                raise
            except OSError as e:
                r.close()
                import errno
                if e.errno in (errno.ENOSPC, errno.EDQUOT):
                    raise _core.RommError(_i18n.tr("The disk is full.")) from None      # not worth retrying
                if e.errno in (errno.ENAMETOOLONG, errno.EINVAL, errno.EILSEQ):
                    # the drive won't take the name (a character exFAT refuses in a file a folder game or
                    # archive holds): the same every time, so not tried again and again as a dropped connection
                    _core.log("DL %s: %s: %r" % (j.name, part, e))
                    raise _core.RommError(_i18n.tr("RomM gave no usable file name for this game")) from None
                raise NetError(_i18n.tr("Download interrupted (%s).") % e.__class__.__name__) from None
            except Exception as e:
                r.close()
                raise NetError(_i18n.tr("Download interrupted (%s).") % e.__class__.__name__) from None
        if size_hint and os.path.getsize(part) != size_hint:
            got = os.path.getsize(part)
            if got < size_hint and r.status_code != 416:
                raise NetError(_i18n.tr("Download stopped early (%(got)s of %(size)s).") % {"got": _core.human_size(got), "size": _core.human_size(size_hint)})
            os.remove(part)      # wrong size: don't resume from it
            raise ChecksumError(_i18n.tr("Size mismatch (%(got)d != %(want)d bytes).") % {"got": got, "want": size_hint})
        prev = j.state
        j.state = Job.VERIFYING
        ok, algo = file_hash_ok(part, record, name=name)
        j.state = prev
        if ok is False:
            os.remove(part)
            raise ChecksumError(_i18n.tr("Zip contents don't match RomM's — got a damaged copy.") if algo == "zip" else
                                _i18n.tr("Checksum (%s) doesn't match RomM — got a damaged copy.") % algo)
        j.verified = (j.verified is not False) and bool(ok)
        checked = [p for p in getattr(j, "checked", None) or [] if os.path.normpath(p) != os.path.normpath(dest)]
        j.checked = checked + [dest] if ok is True else checked       # a reuse of it says "checksum OK" too
        if j.cancel.is_set():
            if not j.pause:
                os.remove(part)            # cancelled while verifying: don't keep it
            raise Cancelled()
        if free and os.path.lexists(dest):     # (put there while it downloaded: not the app's to write over)
            raise _core.RommError(_i18n.trv(NOT_OVER) % os.path.basename(dest))
        os.replace(part, dest)
        if j.parts is not None:
            j.parts = [p for p in j.parts if p != part]

    def _fetch_new(self, j, url_path, dest, size_hint, record=None, **kw):
        """_fetch, noting dest on the job when nothing was there before (a file
        this job created goes again on cancel; one it replaced never does). Whether nothing was."""
        existed = os.path.lexists(dest)
        self._fetch(j, url_path, dest, size_hint, record, **kw)
        j.sigs[os.path.normpath(dest)] = _library.file_sig(dest)
        if not existed and dest not in j.made:
            j.made = j.made + [dest]           # a new list: saved_ver (and the saved queue) see it
        elif existed:
            self._took_place(j, dest)
        return not existed

    def _free_bytes(self, path):
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize

    def _part_bytes(self, j, detail, files):
        """(sure, at most) bytes of this rom's download already on disk. In a folder game's folder: what it fetched, what
        it began, and the app's own copy, which each new file takes the place of. A copy the user confirmed replacing
        stays till all of the new one is here, so it only counts where it's RomM's already, which takes reading it: at most."""
        p = _core.rom_dest(detail, j.system)
        if not p:
            return 0, 0
        if os.path.isfile(p + ".part"):
            return (os.path.getsize(p + ".part"),) * 2
        p = self._renamed_folder(j, p)
        if not os.path.isdir(p):
            return 0, 0
        whose, at = self._whose(j), {os.path.normpath(dest): f for f, dest in self._folder_lands(p, detail, files)}
        sure = most = 0
        for dp, _, fs in os.walk(p):
            for n in fs:
                q = os.path.normpath(os.path.join(dp, n))
                try:
                    size = os.path.getsize(q)
                except OSError:
                    continue
                if n.endswith(".part"):
                    here = j.parts is None or q in map(os.path.normpath, j.parts)
                elif q in whose.made:
                    here = True
                elif whose.named_at(q):
                    here = False
                    if q in at and size == at[q].get("file_size_bytes"):
                        most += size
                else:
                    here = not n.startswith(".") and (q in at or whose.file(q))
                sure, most = sure + size * here, most + size * here
        return sure, most

    def _romms_already(self, j, detail, files):
        """Bytes of the copy to replace that are RomM's already (its files of the right size are read)."""
        p = self._renamed_folder(j, _core.rom_dest(detail, j.system))
        whose = self._whose(j)
        return sum(f.get("file_size_bytes") or 0 for f, dest in self._folder_lands(p, detail, files)
                   if whose.named_at(dest) and os.path.normpath(dest) not in whose.made and self._same_as(j, f, dest))

    @staticmethod
    def _kept_download(j, dest, rec, hash_it=False):
        """(reuse, verified) for a whole file already at dest (no .part beside it)
        of the size RomM gives, so it isn't downloaded again: when this job
        downloaded it itself (dest in j.made, which survives a restart in the saved
        queue), or (hash_it) when it passes RomM's checksum. The job's own passed
        _fetch's check before it took that name (verified when that was RomM's
        checksum: j.checked); a 7z/rar RomM can't vouch for again (CONTENT_HASHED),
        and a zip whose full re-test would read it all, are reused as they are. A
        stopped unpack (Pause all, closing, the background worker handing back, an
        update) leaves just such an archive. hash_it reads the whole file: never
        before the space check, which a job waiting for space repeats every
        SPACE_RECHECK."""
        try:
            whole = os.path.isfile(dest) and not os.path.exists(dest + ".part") and \
                os.path.getsize(dest) == j.total_bytes
        except OSError:
            return False, None
        if not whole:
            return False, None
        made = {os.path.normpath(p) for p in j.made if isinstance(p, str)}
        if j.total_bytes and os.path.normpath(dest) in made and not os.path.islink(dest) and _still_made(j, dest):
            checked = {os.path.normpath(p) for p in getattr(j, "checked", None) or [] if isinstance(p, str)}
            return True, (True if os.path.normpath(dest) in checked else None)
        if hash_it and file_hash_ok(dest, rec, name=dest)[0] is True:
            return True, True
        return False, None

    def _process(self, j):
        rom, system = j.rom, j.system
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        os.makedirs(sysdir, exist_ok=True)
        try:
            detail = self.api.rom(rom["id"])
        except _core.RommError as e:
            if e.unreachable:
                raise NetError(str(e) + ".") from None
            raise
        # (_version: worked out again from the record, which has the game's other versions; a saved queue's may not)
        j.rom = rom = dict({k: v for k, v in j.rom.items() if k != "_version"}, **detail)          # (j.rom: more asked for meanwhile, _ask)
        files = _library.romm_game_files(detail)
        # its update and DLC when asked for (rom["_extras"]: True with the game, "only" without it)
        extras = _extras.romm_extra_files(detail, system, self.cfg) if rom.get("_extras") else []
        j.extras_lost = ""
        if rom.get("_extras"):
            # the ones it set out for (_pinned; noted now when it wasn't then): one RomM has lost since
            # is said, and no older update comes in its place
            extras, lost = _extras.extras_still(rom.get("_extras_want"), detail, extras)
            if rom.get("_extras_named"):         # (asked for with these files and no others: _chosen)
                extras = _extras.extras_named(rom.get("_extras_want"), extras)
            if lost is None:
                j.rom = rom = dict(rom, _extras_want=_extras.extras_want(extras))
            else:
                j.extras_lost = _i18n.tr("RomM has no file for %s any more (missing from its library)") % lost
                _core.log("extras %s: %s" % (j.name, j.extras_lost))
        if rom.get("_extras") == "only":
            if not extras:
                raise _core.RommError(j.extras_lost or _i18n.tr("RomM lists no update or DLC for it"))
            return self._process_extras_only(j, rom, extras)
        j.extras = extras
        # (the game's own size: it's the game file's size hint; the update and DLC join it as they start)
        j.total_bytes = sum(f.get("file_size_bytes") or 0 for f in files) or detail.get("fs_size_bytes") or 0
        j.done_bytes, j.verified = 0, None
        if needs_listing(rom, system):       # what the archive really unpacks to, when RomM didn't say
            try:
                zip_listing(self.api, rom, system)
            except NetError as e:
                _core.log("LIST %s: %s" % (j.name, e))      # the estimate stands; read again next time
            j.touch()                        # it went into j.rom in place
        is_folder = files and _library.rom_is_folder(detail, files)
        rec = files[0] if len(files) == 1 else None
        dest = _core.rom_dest(detail, system)
        # the cheap part only (no file read): this check repeats every SPACE_RECHECK while it waits
        kept, verified = self._kept_download(j, dest, rec) if dest and not is_folder else (False, None)
        # extracted disc games are bigger than the zip; what's already
        # downloaded (.part, or the whole file kept) is on disk; and the keep-free reserve stays free
        on_disk, at_most = self._part_bytes(j, detail, files if is_folder else [])
        on_disk += j.total_bytes if kept else 0
        # (a RomM folder game's size counts its update/ and dlc/ already)
        # (nor what else RomM keeps in its folder: a soundtrack, hacks, a manual)
        sized = dict(rom, fs_size_bytes=j.total_bytes) if is_folder and not extras else rom
        def short_by(on_disk):
            rest = max(0, space_needed(sized, system) + (0 if is_folder else _extras.extras_bytes(extras)) - on_disk)
            need = rest + (_config.keep_free_bytes(self.cfg) or space_margin(rest))   # keep-free 0: a small margin
            return need - (self._free_bytes(sysdir) - self.unpacking_bytes)
        short = short_by(on_disk)
        if short > 0 and at_most > on_disk and short_by(at_most) <= 0:       # (enough if some of the old copy is RomM's)
            short = short_by(on_disk + self._romms_already(j, detail, files))
        if short > 0:
            raise _core.NoSpace(short)
        if j.short_space:
            _core.log("SPACE %s: enough space now" % j.name)
        j.short_space = 0
        j.message = ""                       # "Waiting for space…", a retry's reason: over now

        j.state = Job.DOWNLOADING
        target = _core.rom_dest(detail, system)
        if not target:
            name = _core.safe_name(detail.get("fs_name") or "")
            if name and os.path.islink(os.path.join(sysdir, name)):
                raise _core.RommError(_i18n.tr("%s on the box is a link the app didn't make; not writing through it. "
                                               "Move or remove it, then try again") % name)
            raise _core.RommError(_i18n.tr("RomM gave no usable file name for this game"))
        if is_folder:
            target = self._renamed_folder(j, target)
        lands = self._folder_lands(target, detail, files) if is_folder else []
        self._never_over_theirs(j, target, lands)
        whose = self._whose(j)
        for f, dest in lands:
            self._way_to(j, target, f, dest, whose)          # (refused before anything is fetched)
        # A RomM rom that is a *folder* (multi-file GDI/cue+bin set, or a folder
        # holding a single file) is pulled file by file, keeping its layout; the
        # whole-rom /content endpoint would hand back a zip or an extensionless
        # file named after the folder.
        if is_folder:
            folder = target
            self._fetch_folder(j, folder, lands, whose)
            self._fetch_extras(j, rom, extras)
            heavy = bool(self._folder_archives(j, folder)[0])
            return {"kind": "folder", "path": folder, "heavy": heavy,
                    "extra": max(0, space_needed(sized, system) - j.total_bytes) if heavy else 0}
        else:
            dest = target
            if not kept:                     # one RomM's checksum vouches for (reads it all)
                kept, verified = self._kept_download(j, dest, rec, hash_it=True)
            if kept:
                j.done_bytes, j.verified = j.total_bytes, verified   # already here (e.g. paused while unpacking)
            else:
                self._fetch_new(j, _library.content_path(detail, files), dest, j.total_bytes, rec)
                self.save_queue()                # it's this job's file now, even if the box dies unpacking it
            self._fetch_extras(j, rom, extras)
            heavy = self._will_extract(j, dest)
            return {"kind": "file", "path": dest, "heavy": heavy,
                    "extra": max(0, space_needed(rom, system) - j.total_bytes) if heavy else 0}

    def _fetch_folder(self, j, folder, lands, whose):
        """A folder game's files (lands) into its folder. The copy it replaces stays whole till all of the new one is here."""
        j.wrote, j.kept, swaps = [], [], []
        taken = {q for _f, dest in lands for q in whose.up(dest)}
        # (the owner's own folder, where another program's partial file may be)
        shared = any(p == folder or p.startswith(folder + os.sep) for p in whose.named) and not whose.recorded(folder)
        for f, dest in lands:
            if j.cancel.is_set():                 # (files that are here already are only read)
                raise Cancelled()
            way = self._way_to(j, folder, f, dest, whose)      # (as it is now: something may have been put there since)
            if way == "theirs":
                j.kept.append(dest)
                j.done_bytes += f.get("file_size_bytes") or 0
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            at, here = dest, way == "same" or bool(way) and self._same_as(j, f, dest)
            if way == "ours" and not here and os.path.normpath(dest) not in whose.made and whose.named_at(dest):
                at = self._waits_at(f, dest, whose, taken)
                swaps.append((at, dest))
                here = self._same_as(j, f, at)
            if here:
                j.done_bytes += f.get("file_size_bytes") or 0      # (in its own folder)
            else:
                kw = {"name": dest} if at != dest else {"part": self._part_for(j, dest)} if shared else {}
                if self._fetch_new(j, "/api/roms/%d/files/content/%s" % (f["id"], _core.url_part(f["file_name"])),
                                   at, f.get("file_size_bytes"), f, **kw):
                    whose.made.add(os.path.normpath(at))
                self._noted(j)
            j.wrote.append(dest)
        if j.cancel.is_set():
            raise Cancelled()                     # (the old copy is whole till here)
        if j.kept:
            j.verified = None                 # (not "checksum OK": one of them isn't RomM's)
        for _at, dest in swaps:
            if os.path.lexists(dest) and not whose.file(dest):      # (something else put there meanwhile isn't what was confirmed)
                raise _core.RommError(_i18n.trv(NOT_OVER) % os.path.basename(dest))
        try:
            for at, dest in swaps:
                os.replace(at, dest)
                self._took_place(j, dest)
                j.sigs.pop(os.path.normpath(at), None)
                j.sigs[os.path.normpath(dest)] = _library.file_sig(dest)
                j.made = [p for p in j.made if p != at]
        finally:
            if swaps:
                self.save_queue()

    @staticmethod
    def _took_place(j, dest):
        """RomM's file is where one the user confirmed replacing was: that's the one it may replace from now on (stopped
        before the game is recorded, it goes on from there)."""
        q = os.path.normpath(dest)
        if q in {os.path.normpath(p) for p in j.replace or []}:
            j.replace_pins = dict(getattr(j, "replace_pins", None) or {}, **{q: _library.file_sig(dest)})

    NOTED_EVERY = 3.0             # seconds between saves of what a folder game's download has made so far

    NOTED_SIZE = 8 << 20          # a file this big is noted before it begins, however many there are

    def _noted(self, j, now=False):
        """What the job made is in the saved queue, soon enough that a power cut leaves nothing it doesn't know as its own:
        at once the first times, then every few seconds, or more with thousands of files (the save lists them)."""
        t, (at, n) = time.monotonic(), j.__dict__.get("_noted_at", (0, 0))
        if now or n < 20 or t - at >= self.NOTED_EVERY + len(j.made) / 200:
            j.__dict__["_noted_at"] = t, n + 1
            self.save_queue()

    def _post(self, j, post):
        """After the download: extract, hand the game to ES, record it, queue its
        conversion, done."""
        rom, system = j.rom, j.system
        if post.get("kind") == "extras":
            return self._post_extras_only(j)
        j.after_warn, j.pending_chd, j.move_markers, j.packed_why, j.used = None, None, [], None, []
        if post.get("kind") != "folder":
            j.wrote = []                         # (a folder game's were listed as it was fetched)
        j.defer_chd = True                       # its conversion is queued below, once it's recorded
        j.save_restored = False
        recorded = False
        # what the user confirmed replacing (Check games, Download again, Compare: their confirm
        # listed it) stays; with nothing named, only the app's own recorded copy is replaced
        # (a file RomM's own download landed on, same name, or one of a folder game's: replaced by it, after _never_over_theirs
        # checked it was still the one confirmed; not "changed since")
        mine = {os.path.normpath(x) for x in list(j.made) + list(getattr(j, "wrote", None) or []) if isinstance(x, str)} | {os.path.normpath(post.get("path") or "")}
        in_place = [p for p in j.replace or [] if os.path.normpath(p) in mine]
        named = [p for p in j.replace or [] if os.path.lexists(p) and os.path.normpath(p) not in mine]
        whose = self._whose(j)
        olds = [p for p in named if whose.ours(p)]
        changed = [p for p in named if p not in olds]
        if changed:
            _core.log("replace %s: %s changed since you confirmed; kept" % (j.name, changed))
        # (stopped while it unpacks, it's still what the user confirmed; the app's own copy is never among it: no confirm
        # named it, and it's worked out again from the record)
        j.replace = olds + in_place or None
        olds = olds or [p for p in self._recorded_copy(j) if whose.ours(p)]
        try:
            if post["kind"] == "folder":
                left = None
                if post.get("heavy"):
                    j.state, j.message = Job.EXTRACTING, ""
                    if j.cancel.is_set():
                        raise Cancelled()
                    left = self._unpack_folder(j, post["path"])
                else:
                    left = self._folder_archives(j, post["path"])[1]      # why its archives stay packed, if it's said
                results = self._postprocess_folder(j, post["path"])
                j.packed_why = j.packed_why or left
            else:
                if post.get("heavy"):
                    j.state, j.message = Job.EXTRACTING, ""
                    if j.cancel.is_set():
                        raise Cancelled()
                try:
                    results = self._postprocess_file(j, post["path"])
                except _core.RommError:
                    # damaged, or refused before any file moved in (in the way, an unsafe
                    # layout): the job's archive goes, never left in roms/ where ES can't use it
                    self._drop_damaged(j, post["path"])
                    raise
            # every file of the game is whole and in place: from here on no failure
            # (and no removing the job from Activity) may delete them
            j.made, j.checked, j.sigs = [], [], {}
            self.save_queue()
            # the rest is bookkeeping: the game plays whether or not it all goes
            # through, so a failure is a warning on a finished job, not a failed one
            # (which would offer to download it all again)
            warn = j.after_warn
            if changed:
                warn = warn or (_i18n.tr("%s changed since you confirmed, so it was kept beside RomM's copy")
                                % os.path.basename(changed[0]))
            if post["kind"] == "folder" and getattr(j, "kept", None):
                _core.log("KEPT %s: %s" % (j.name, j.kept))
                warn = warn or _i18n.trv(LEFT_AS_IS) % os.path.basename(j.kept[0])
            if olds:
                warn = self._replace_old(j, results, olds) or warn
            j.replace = None
            results, named = self._es_folder_names(j, results)
            warn = warn or named
            results, launched = self._x360_launchers(j, results)
            warn = warn or launched
            entry = None
            # a game its emulator installs (below, once it's recorded): ES is told after that, of
            # the file that starts it
            installs = system in INSTALL_SYSTEMS
            # what this download wrote: its unpacked or fetched files, and a file kept as it is
            used = {os.path.normpath(p) for p in getattr(j, "used", None) or []}      # the owner's own launcher
            wrote = [r for r in results if os.path.isfile(r) and os.path.normpath(r) not in used] \
                + list(getattr(j, "wrote", None) or [])
            wrote = [p for p in dict.fromkeys(wrote) if os.path.lexists(p)]
            try:
                entry = self._queue_gamelist(rom, system, results, files=wrote, append=not installs)
            except OSError as e:
                _core.log("gamelist %s: %r" % (j.name, e))
                warn = warn or _i18n.tr("its game info couldn't be handed to the game list")
            try:
                stuck = self.library.mark(rom, system, results, group=j.group, meta=entry, files=wrote)
                recorded = True
                if stuck:                                 # an earlier patch of the app's that wouldn't go: said, not only logged
                    warn = warn or _i18n.tr("Couldn't delete %(file)s (%(why)s)") % {
                        "file": os.path.basename(stuck[0][0]), "why": stuck[0][1]}
            except (_core.RommError, OSError) as e:
                _core.log("mark %s: %s" % (j.name, e))
                warn = warn or _i18n.tr("installed.json can't be updated now")
        finally:
            j.moving = j.defer_chd = False
        if recorded:
            # its record now says the files are this game's: a later download may
            # unpack over them without the marker (and one kept while it isn't
            # recorded lets a download of it again do so)
            _leftovers.drop_move_markers(j.move_markers)
        if installs:
            # its emulator installs it, now that the download is recorded whatever becomes of that:
            # an install that can't happen now, or is cut off, leaves it downloaded and waiting
            told = False
            if recorded:
                try:
                    _pending_note(rom, system)
                    with _install_lock:
                        results, installed, told = self._install_game(j, results)
                    warn = warn or installed
                    _pending_drop(rom["id"])
                except (InstallLater, Cancelled) as e:
                    _core.log("install %s: waits (%s)" % (j.name, e or "stopped"))
                except OSError as e:
                    _core.log("install %s: %r" % (j.name, e))
            if entry and not told:
                try:
                    _core.append_gamelist(entry)
                except OSError as e:
                    _core.log("gamelist %s: %r" % (j.name, e))
                    warn = warn or _i18n.tr("its game info couldn't be handed to the game list")
        if system == "wiiu":
            # a Wii U disc plays (and decrypts) only with its key: RomM's firmware is asked when
            # this one has none here, and Cemu's keys.txt gets it (before its conversion is planned)
            try:
                _wiiu.wiiu_keys_for_box(self.api, [rom["platform_id"]] if rom.get("platform_id") else [], results)
            except (_core.RommError, OSError, ValueError) as e:
                _core.log("wiiu keys %s: %r" % (j.name, e))
        # queued only once the game is recorded: the converter updates that record
        # when it's done (queued first, a quick conversion could finish before it)
        if j.pending_chd:
            try:
                self._maybe_chd(j, *j.pending_chd)
            except Exception as e:
                _core.log("convert %s: %r" % (j.name, e))
                warn = warn or _i18n.tr("it couldn't be queued for compression")
        j.chd_queued = bool(j.chd_task)
        if any(getattr(j, k, None) for k in ("extras_wrote", "extras_left", "extras_failed")):
            warn = self._finish_extras(j) or warn
        if recorded:
            # the user's save from RomM, where the game has none here (romm/saves.py: a short list
            # of systems, never over a file). Whatever goes wrong, the game is in and stays Ready
            try:
                j.save_restored = bool(_saves.restore_save(self.api, self.library, self.cfg, rom, system, results))
            except Exception as e:
                _core.log("save %s: not restored: %s" % (j.name, e if isinstance(e, _core.RommError) else repr(e)))
        # a PS4 package nothing here will unpack doesn't play: said instead of "Ready"
        left = None if j.chd_task else _convert.not_unpacked(system, results, self.cfg)
        # an archive that stayed packed where nothing else plays (_unpack_folder, _unpack_inner)
        if getattr(j, "packed_why", None):
            if not left and not j.chd_task and not self._playable_paths(system, results):
                left = j.packed_why
            elif j.packed_why != left:
                warn = warn or j.packed_why
        if left:
            j.message = _i18n.tr("Downloaded, not playable: %(what)s, but %(why)s") % {"what": left, "why": warn} if warn else \
                _i18n.tr("Downloaded, not playable: %s") % left
        elif j.verified:
            j.message = _i18n.tr("Ready to play, checksum OK, but %s") % warn if warn else _i18n.tr("Ready to play, checksum OK")
        else:
            j.message = _i18n.tr("Ready to play, but %s") % warn if warn else _i18n.tr("Ready to play")
        j.warn, j.not_playable = warn or "", left or None
        j.state = Job.DONE                   # after its message: the app shows both as soon as it's done
        _core.log("OK %s -> %s%s%s" % (j.name, results, " [verified]" if j.verified else "",
                                       " WARNING: " + warn if warn else ""))

    # -- a Switch game's update and DLC (romm/extras.py) ---------------------
    def _fetch_extras(self, j, rom, extras):
        """Fetch the update and DLC files into the game's own folder outside roms/switch (one
        already there as RomM has it is kept)."""
        j.extras_wrote, j.extras_left, j.extras_failed = [], [], getattr(j, "extras_lost", "")
        if j.rom.get("_extras") != "only":
            j.total_bytes += _extras.extras_bytes(extras)
        mine = {os.path.normpath(p) for p in _extras.extras_here(rom)}    # (a rewritten .nsz isn't RomM's size)
        home = _extras.extras_home(j.system)
        wiiu_has = _extras.wiiu_haver(rom) if j.system in _extras.WIIU_SYSTEMS else None    # (its record read once)
        if not wiiu_has:
            return self._fetch_each(j, rom, extras, home, mine, None, set(), [])
        # a Wii U title is thousands of files: noted down a title at a time (each write is the whole of
        # extras.json), the places they go listed first, so what a power cut leaves is known for the app's
        landed = []
        titles = {}
        for f in extras:                           # what each title is made of: only a whole one is installed
            titles.setdefault(f.get("group") or f["file_name"], []).append(_extras.extras_dest(rom, f, home))
        stale = _extras.extras_fetching(rom, [p for ps in titles.values() for p in ps], titles)
        try:
            self._fetch_each(j, rom, extras, home, mine, wiiu_has, stale, landed)
        finally:                                   # (a cancel or a failure too: never one left unknown)
            _extras.record_extras(rom, landed, fetched=True)

    def _fetch_each(self, j, rom, extras, home, mine, wiiu_has, stale, landed):
        """_fetch_extras' files, one after the other. landed (Wii U): the ones fetched and not yet
        noted down, which the caller notes; stale: what an earlier fetch that was cut off left."""
        group = None
        for f in extras:
            dest = _extras.extras_dest(rom, f, home)
            size = f.get("file_size_bytes")
            if wiiu_has and landed and f.get("group") != group:
                _extras.record_extras(rom, landed)
                del landed[:]
            group = f.get("group")
            if os.path.normpath(dest) in mine or (wiiu_has(dest) if wiiu_has else _extras.extras_have(rom, dest, mine)):   # (a PS4 add-on: unpacked already)
                j.done_bytes += size or 0
                j.extras_wrote = j.extras_wrote + [dest]
                continue
            if os.path.normpath(dest) in stale and os.path.isfile(dest) and not os.path.islink(dest):
                os.remove(dest)                    # the app's own, from a fetch that was cut off: fetched again
            if os.path.lexists(dest):
                # a file there that the app didn't write (or no longer knows it wrote): left as it is
                j.done_bytes += size or 0
                j.extras_left = j.extras_left + [dest]
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            try:
                self._fetch_new(j, "/api/roms/%d/files/content/%s" % (
                    f["id"], _core.url_part(f["file_name"])), dest, size, f)
            except _core.RommError as e:
                # one RomM can't give stops neither the others nor the game: a warning on the finished job.
                # (Tried again first when that may help, as any download is; the game's file is kept)
                tries = len(RETRY_DELAYS) if isinstance(e, NetError) else 1 if isinstance(e, ChecksumError) else 0
                if isinstance(e, _core.AuthRejected) or j.attempts < tries:
                    raise
                _core.log("extras %s: %s: %s" % (j.name, dest, e))
                j.extras_failed = j.extras_failed or _i18n.tr("%(file)s didn't download (%(why)s)") % {"file": os.path.basename(dest), "why": str(e).rstrip(".")}
                if os.path.isfile(dest + ".part"):
                    os.remove(dest + ".part")
                continue
            # noted down as each one lands: a cancel or a failure later never leaves one unknown
            # (Remove its update and DLC takes it off, as deleting the game does)
            if wiiu_has:
                landed.append(dest)
            else:
                _extras.record_extras(rom, [dest])
            j.made = [m for m in j.made if m != dest]
            j.extras_wrote = j.extras_wrote + [dest]

    def _process_extras_only(self, j, rom, extras):
        """"Get its update and DLC" for a game already here: only those files."""
        j.total_bytes, j.done_bytes, j.verified = _extras.extras_bytes(extras), 0, None
        home = _extras.extras_home(j.system)
        os.makedirs(home, exist_ok=True)
        need = j.total_bytes + (_config.keep_free_bytes(self.cfg) or space_margin(j.total_bytes))
        free = self._free_bytes(home) - self.unpacking_bytes
        if free < need:
            raise _core.NoSpace(need - free)
        j.short_space, j.message = 0, ""
        j.state = Job.DOWNLOADING
        j.extras_only = extras
        self._fetch_extras(j, rom, extras)
        if j.extras_failed and not j.extras_wrote:
            raise _core.RommError(j.extras_failed)
        return {"kind": "extras", "heavy": False}

    def _finish_extras(self, j):
        """Make each solid .nsz or .xcz playable for Eden (a PS4 add-on package: unpack it where shadPS4
        looks; an Xbox 360 update or add-on: where xenia looks), then record the files. A warning, or None."""
        warn = getattr(j, "extras_failed", "") or None
        if not warn and getattr(j, "extras_left", None):
            warn = _i18n.tr("%s was there already and was left as it is") % os.path.basename(j.extras_left[0])
        ps3 = j.system in _extras.PS3_SYSTEMS
        if ps3:                                    # RPCS3 installs them, by their versions (extras.install_ps3)
            waiting = [p for p in j.extras_wrote if os.path.isfile(p) and _core._inside(p, _extras.ps3_root())]
            if waiting:
                j.message = _i18n.tr("Installing its update and DLC through RPCS3")
                try:
                    with _install_lock:
                        failed = self._ps3_install(j, waiting, False)[1]
                except (InstallLater, Cancelled) as e:     # they stay, recorded, and wait (install_pending)
                    _core.log("install %s: its update and DLC wait (%s)" % (j.name, e or "stopped"))
                    _pending_note(j.rom, j.system)
                    failed = []
                if failed:                         # the file stays, recorded: Remove takes it
                    warn = warn or _i18n.tr("%(file)s stays packed: %(why)s") % {
                        "file": os.path.basename(failed[0][0]), "why": failed[0][1]}
        n3ds = j.system in _extras.N3DS_SYSTEMS
        if n3ds:                                   # Azahar installs them, as it does the game's .cia (extras.install_3ds)
            waiting = [p for p in j.extras_wrote if os.path.isfile(p) and _core._inside(p, _extras.n3ds_root())]
            if waiting:
                j.message = _i18n.tr("Installing its update and DLC through Azahar")
                try:
                    with _install_lock:
                        failed = self._n3ds_install(j, waiting)[1]
                except (InstallLater, Cancelled) as e:     # they stay, recorded, and wait (install_pending)
                    _core.log("install %s: its update and DLC wait (%s)" % (j.name, e or "stopped"))
                    _pending_note(j.rom, j.system)
                    failed = []
                if failed:                         # the file stays, recorded: Remove takes it
                    warn = warn or _i18n.tr("%(file)s stays packed: %(why)s") % {
                        "file": os.path.basename(failed[0][0]), "why": failed[0][1]}
        wiiu = j.system in _extras.WIIU_SYSTEMS
        if wiiu:                                   # written into Cemu's storage by the app (extras.install_wiiu)
            waiting = [p for p in j.extras_wrote if os.path.isfile(p) and _core._inside(p, _extras.wiiu_root())]
            if waiting:
                j.message = _i18n.tr("Installing its update and DLC for Cemu")
                try:
                    with _install_lock:
                        failed = self._wiiu_install(j, waiting)[1]
                except (InstallLater, Cancelled) as e:     # they stay, recorded, and wait (install_pending)
                    _core.log("install %s: its update and DLC wait (%s)" % (j.name, e or "stopped"))
                    _pending_note(j.rom, j.system)
                    failed = []
                if failed:                         # the files stay, recorded: Remove takes them
                    warn = warn or _i18n.tr("%(file)s stays packed: %(why)s") % {
                        "file": self._wiiu_name(j, failed[0][0]), "why": failed[0][1]}
        for p in ([] if ps3 or n3ds or wiiu else j.extras_wrote):
            if j.system in _extras.X360_SYSTEMS:
                if not (os.path.isfile(p) and _core._inside(p, _extras.x360_root())):
                    continue                       # unpacked already
                # room for it unpacked beside its package (deleted once it's whole), and the reserve
                need = os.path.getsize(p) + (_config.keep_free_bytes(self.cfg) or space_margin(os.path.getsize(p)))
                free = self._free_bytes(_extras.x360_root())
                if free < need:
                    warn = warn or _i18n.tr("%(file)s stays packed: %(need)s more room is needed to unpack it") % {
                        "file": os.path.basename(p), "need": _core.human_size(need - free)}
                    continue
                j.message = _i18n.tr("Unpacking its update and DLC for xenia")

                def halt():
                    if j.cancel.is_set():
                        raise Cancelled()
                try:
                    _extras.unpack_x360(j.rom, p, pause=halt)
                except (_stfs.StfsError, OSError) as e:    # the package stays, recorded: Remove takes it
                    _core.log("extras %s: %r" % (p, e))
                    warn = warn or _i18n.tr("%(file)s stays packed: %(why)s") % {"file": os.path.basename(p), "why": e}
                continue
            if j.system in _pkg.PKG_SYSTEMS:
                if not (p.lower().endswith(".pkg") and os.path.isfile(p)):
                    continue                       # unpacked already
                exe = _tools.orbis_path()
                if not exe:
                    warn = warn or _i18n.tr("its DLC stays packed until Orbis is here (Unpack PS4 packages in Settings)")
                    continue
                # room for it unpacked beside its package (deleted once it's whole), and the reserve
                need = os.path.getsize(p) + (_config.keep_free_bytes(self.cfg) or space_margin(os.path.getsize(p)))
                there = os.path.join(_core.ROMS_ROOT, "ps4")
                os.makedirs(there, exist_ok=True)
                free = self._free_bytes(there)
                if free < need:
                    warn = warn or _i18n.tr("%(file)s stays packed: %(need)s more room is needed to unpack it") % {
                        "file": os.path.basename(p), "need": _core.human_size(need - free)}
                    continue
                j.message = _i18n.tr("Unpacking its DLC for shadPS4")

                def stop():
                    if j.cancel.is_set():
                        raise Cancelled()
                try:
                    _extras.unpack_ps4_dlc(j.rom, p, exe, stop=stop, paused=lambda: bool(_es.es_running_game()))
                except (_pkg.PkgError, OSError) as e:      # the package stays, recorded: Remove takes it
                    _core.log("extras %s: %r" % (p, e))
                    warn = warn or _i18n.tr("%(file)s stays packed: %(why)s") % {"file": os.path.basename(p), "why": e}
                continue
            try:
                if p.lower().endswith(_switch.NSZ_EXTS) and _convert.nsz_enabled(self.cfg, j.system):   # "Switch .nsz/.xcz for Eden"
                    j.message = _i18n.tr("Setting up its update and DLC for Eden")
                    if _extras.make_playable(p):
                        _extras.record_extras(j.rom, [p])     # one at a time: the app may close during the next
            except Exception as e:                 # SwitchError, OSError: kept as RomM has it
                _core.log("extras %s: %r" % (p, e))
                warn = warn or _i18n.tr("%s couldn't be set up for Eden") % os.path.basename(p)
        try:
            _extras.record_extras(j.rom, j.extras_wrote)
        except OSError as e:
            _core.log("extras %s: %r" % (j.name, e))
            warn = warn or _i18n.tr("its update and DLC couldn't be noted down")
        j.made, j.checked, j.sigs = [], [], {}
        self.save_queue()
        return warn

    def _post_extras_only(self, j):
        warn = self._finish_extras(j)
        about = _extras.extras_about(j.extras_only or [])
        with self.cv:
            if j.rom.get("_extras") != "only":       # the game was asked for meanwhile (_ask): now that
                if j.cancel.is_set():                # paused, cancelled or the app closing since
                    raise Cancelled()
                _core.log("OK %s extras -> %s; now the game" % (j.name, j.extras_wrote))
                j.requeue()
                self.cv.notify_all()
                return
            if about:
                j.message = _i18n.tr("%(what)s ready, but %(why)s") % {"what": about, "why": warn} if warn else _i18n.tr("%s ready") % about
            else:
                j.message = _i18n.tr("Update and DLC ready, but %s") % warn if warn else _i18n.tr("Update and DLC ready")
            j.warn = warn or ""
            j.state = Job.DONE
        _core.log("OK %s extras -> %s%s" % (j.name, j.extras_wrote, " WARNING: " + warn if warn else ""))

    def _drop_damaged(self, j, path):
        """The job's own download of an archive that won't unpack (damaged, or its
        unpack refused) goes (and out of j.made), so Retry downloads it again instead
        of reusing it on its size (_kept_download), and a failed job never leaves an
        archive in roms/. A file that was there before the job is never deleted:
        not being the job's, it's reused only when RomM's checksum vouches for it.
        Nor one the unpack already removed (its files are in)."""
        p = os.path.normpath(path)
        if p not in {os.path.normpath(x) for x in j.made if isinstance(x, str)}:
            return
        sysdir = os.path.join(_core.ROMS_ROOT, j.system)
        try:
            if os.path.isfile(p) and not os.path.islink(p) and _core._inside(p, sysdir):
                os.remove(p)
        except OSError as e:
            _core.log("UNPACK %s: damaged archive not removed: %r" % (j.name, e))
            return                           # still there: it's still the job's to delete on cancel
        j.made = [x for x in j.made if not (isinstance(x, str) and os.path.normpath(x) == p)]
        j.checked = [x for x in getattr(j, "checked", None) or [] if os.path.normpath(x) != p]
        _core.log("UNPACK %s: its archive removed (Retry downloads it again)" % j.name)
        self.save_queue()

    # -- multi-disc sets -----------------------------------------------
    def _finish_group(self, group, system):
        """When every disc of a set is on the box: write <base>.m3u (if the
        system plays playlists), hide the single discs in ES and give the
        playlist the game's metadata. Idempotent."""
        lib = self.library
        inst = lib.snapshot()
        recs = [inst.get(str(rid)) for rid in group["rom_ids"]]
        if not all(r and any(os.path.exists(p) for p in r.get("paths", [])) for r in recs):
            return None
        if not self._accepts(system, ".m3u"):
            _core.log("group %s: %s has no .m3u support; discs stay separate" % (group["base"], system))
            return None
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        prims = [_library.primary_path(system, r["paths"], self.es) for r in recs]
        if not all(prims):
            return None
        m3u = _core.m3u_path(sysdir, group["base"])
        lines = [_es.m3u_line(os.path.relpath(p, sysdir)) for p in prims]
        if os.path.exists(m3u):
            old = _es.m3u_lines(m3u)
            # done only when the playlist is right, every disc's record holds it (Compare
            # tells a disc's own files from the set's by that) and every disc is hidden
            # under it: Library.mark records a disc fetched again (under a new name too)
            # as not hidden yet; a record from before that was kept has no say, and was
            # hidden when its playlist was written
            if old == lines and all(m3u in r["paths"] and r.get("hidden_disc") is not False for r in recs):
                return m3u
            ours = any(m3u in r["paths"] for r in recs)     # we wrote it earlier
            if not ours and not all(os.path.normpath(os.path.join(sysdir, ln)) in
                       {os.path.normpath(p) for r in recs for p in r["paths"]} or
                       any(os.path.normpath(os.path.join(sysdir, ln)).startswith(os.path.normpath(p) + os.sep)
                           for r in recs for p in r["paths"]) for ln in old):
                _core.log("group %s: %s exists and isn't ours; not overwriting" % (group["base"], m3u))
                return None
        _core.atomic_write_text(m3u, "\n".join(lines) + "\n")
        ids = [str(rid) for rid in group["rom_ids"]]
        first = recs[0]
        meta = dict(first.get("meta") or {}, system=system, paths=[m3u],
                    name=group.get("title") or group["base"])
        # the hide is queued before the records say so: one that can't be queued
        # leaves them not hidden, and the next check (repair_groups) queues it again
        _core.append_gamelist({"system": system, "hide": prims}, meta)

        def add_m3u(inst):
            for rid in ids:
                r = inst.get(rid)
                if r and m3u not in r["paths"]:
                    r["paths"].append(m3u)
                if r and isinstance(r.get("files"), dict):
                    try:
                        r["files"][os.path.normpath(m3u)] = _library.file_sig(m3u)   # the app wrote it
                    except OSError:
                        pass
                if r:
                    r["hidden_disc"] = True             # its disc's hide is queued above
        lib.update(add_m3u)
        _core.log("group %s: wrote %s (%d discs)" % (group["base"], m3u, len(prims)))
        return m3u

    def repair_groups(self):
        """Re-check every disc set on the box (e.g. a CHD conversion finished
        while the playlist was being written). Cheap; file checks only."""
        seen = {}
        for rec in self.library.snapshot().values():
            g = rec.get("group")
            if g and g.get("id") not in seen:
                seen[g["id"]] = (g, rec["system"])
        for g, system in seen.values():
            try:
                self._finish_group(g, system)
            except Exception as e:
                _core.log("group %s: %r" % (g.get("base"), e))
        return len(seen)

    def _replace_old(self, j, results, olds=None):
        """The broken copy (another file name) goes now that RomM's is here:
        saves are copied to the new name, playlists pointed at it, then the
        old files are deleted (never the new ones, nor a set's playlist or a
        file another disc of the set holds or the playlist names; a playlist
        goes alone, never the discs it names). Each old copy on its own:
        one that can't go (or whose removal installed.json can't record) doesn't
        stop the rest. olds: the old copy (else j.replace). Returns a warning for the job's message, else None."""
        sysdir = os.path.join(_core.ROMS_ROOT, j.system)
        new = _library.primary_path(j.system, results, self.es) or results[0]
        new_set = {os.path.normpath(p) for r in results for p in ([r] + _es.game_files(r))}
        # a game folder the download (re)filled: whatever "old" file sits in it is
        # part of the new copy now (game_files doesn't look inside folders)
        new_dirs = [os.path.realpath(r) for r in results if os.path.isdir(r)]
        wrote = {os.path.normpath(p) for p in getattr(j, "wrote", None) or []}
        keep = new_set | self._others_files(j, olds) | wrote
        pins = getattr(j, "replace_pins", None) or {}
        warn, whose = None, self._whose(j)
        for old in olds or j.replace or []:
            if not os.path.exists(old) or os.path.normpath(old) in new_set or not _core._inside(old, sysdir):
                continue
            if any(os.path.realpath(old).startswith(d + os.sep) for d in new_dirs) and not (
                    wrote and os.path.normpath(old) in pins and os.path.normpath(old) not in wrote and whose.ours(old)):
                continue                     # (but one the confirm named, that the new copy has nothing of its name for)
            # a playlist alone, never what it names (the new disc and the set's other discs);
            # the set's own playlist stays: fix_m3us points it at the new disc
            playlist = old.lower().endswith(".m3u")
            files, whole = ([os.path.normpath(old)], False) if playlist else self._goes_with(j.system, old, pins)
            # (a track the confirm named that something else took the place of since isn't what it named)
            own = [p for p in files if p not in keep and _library.still_pinned(p, pins)]
            if not own:
                _core.log("replace %s: part of the set, kept" % old)
                continue
            try:
                _library.migrate_saves(j.system, old, new)
                _library.fix_m3us(sysdir, {os.path.normpath(old): new})
            except Exception as e:                    # (a full disk: its saves aren't under the new name, so it stays)
                _core.log("replace %s: %r" % (old, e))
                warn = warn or _i18n.tr("the old copy is still there")
                continue
            try:
                if own == files and whole:
                    _es.delete_game(j.system, old, self.library)      # queues ES's removal before the library's
                else:                                     # a playlist, or a sheet naming tracks that stay
                    self._delete_own(j.system, own)
            except (_core.RommError, OSError) as e:
                _core.log("replace %s: %s" % (old, e))
                warn = warn or (_i18n.tr("the old copy is still there") if os.path.lexists(old)
                                else _i18n.tr("installed.json can't be updated now"))
                continue
            _core.log("REPLACED %s -> %s" % (old, new))
        j.replace = None
        return warn

    def _goes_with(self, system, old, pins):
        """What of the files old names (a sheet's tracks) goes with it: those the confirm named, and any others only where
        old is the app's own (then its own ones): a file no confirm listed, of a game it didn't download, stays.
        And whether a delete of old takes just these."""
        files, first = _es.game_files(old), os.path.normpath(old)
        if all(p in pins for p in files):
            return files, True
        ours = self.library.owned(near=[old] + files)
        own = self.library.owns(old, ours)
        return [p for p in files if p == first or p in pins or own and any(p == o or p.startswith(o + os.sep) for o in ours)], own

    def _recorded_copy(self, j):
        """A game downloaded again (Check games, a disc of a set) replaces the copy
        its own record names, as the game page's Download again does: e.g. the CHD
        made here from its cue/bin, which the new download would only sit beside.
        Only paths no other game's record holds, inside roms/<system>."""
        try:
            recs = self.library.snapshot()
        except (_core.RommError, OSError):
            return []
        me = str((j.rom or {}).get("id"))
        sysdir = os.path.join(_core.ROMS_ROOT, j.system)
        rec = recs.get(me)
        mine = (rec.get("paths") or []) if isinstance(rec, dict) else []
        others = {os.path.normpath(p) for rid, rec in recs.items() if rid != me and isinstance(rec, dict)
                  for p in rec.get("paths") or []}
        return [p for p in mine if isinstance(p, str) and os.path.normpath(p) not in others
                and not p.lower().endswith(".m3u")                 # a set's playlist stays (fix_m3us)
                and os.path.lexists(p) and _core._inside(p, sysdir)]

    def _others_files(self, j, olds=None):
        """Files replacing a disc of a set must never delete: those another disc's record holds
        and the discs the set's playlist names (but the old copy). A playlist itself isn't
        followed (it names this disc too). Normalised paths; empty for a lone game."""
        out = set()
        me, group = str((getattr(j, "rom", None) or {}).get("id")), getattr(j, "group", None)
        if not group:
            return out
        for rid, rec in self.library.snapshot().items():
            if rid != me and isinstance(rec, dict) and rec.get("system") == j.system and \
                    (rec.get("group") or {}).get("id") == group.get("id"):
                out.update(os.path.normpath(p) for p in rec.get("paths") or [])
        if group.get("base"):
            m3u = _core.m3u_path(os.path.join(_core.ROMS_ROOT, j.system), group["base"])
            if os.path.isfile(m3u):
                out.add(os.path.normpath(m3u))
                mine = {os.path.normpath(p) for p in olds or j.replace or []}
                out.update(p for p in (os.path.normpath(q) for q in _es.m3u_paths(m3u)) if p not in mine)
        return out

    def _delete_own(self, system, files):
        """delete_game for a list of files as it is (no playlist or sheet followed): only the
        old copy's own files go when some of what it names is another game's or the new one's."""
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        files = [p for p in files if _core._inside(p, sysdir)]
        gone = []
        try:
            for p in files:                  # one that won't go stops the rest; what went is still told
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                elif os.path.lexists(p):
                    os.remove(p)
                gone.append(p)
        finally:
            _core.log("DELETE %s: %s%s" % (system, gone, "" if len(gone) == len(files) else
                                           " (not all: %s left)" % files[len(gone):]))
            if gone:
                done = {os.path.normpath(p) for p in gone}
                self.library.take_patches(gone)      # the app's patch named after the old copy goes with it

                def drop(inst):
                    for rid, rec in list(inst.items()):
                        paths = [os.path.normpath(x) for x in rec.get("paths", [])]
                        if paths and all(x in done or not os.path.exists(x) for x in paths):
                            inst.pop(rid, None)
                try:
                    _core.append_gamelist({"system": system, "remove": gone, "keep_media": True})  # queued first, as delete_game does
                finally:
                    try:
                        self.library.update(drop)
                    finally:
                        self.library.rescan(system)

    # -- post-processing -------------------------------------------------
    def _will_extract(self, j, path):
        """True when post-processing will unpack this file (the slow part)."""
        ext = os.path.splitext(path)[1].lower()
        if ext not in _core.ARCHIVE_EXTS or j.system in _core.ZIP_NATIVE:
            return False
        try:
            members = self._list_archive(path)
        except Exception:
            return False
        has_disc = any(os.path.splitext(m)[1].lower() in _core.DISC_EXTS for m in members)
        return bool(members) and not (self._accepts(j.system, ext) and not has_disc)

    def _zip_kept_ok(self, j, path):
        """A zip the emulator reads as it is (arcade, a cart zip) is never
        unpacked, which would check its CRCs: when no RomM checksum vouched for
        it (j.verified), it's read through once, so a damaged copy isn't "Ready to
        play". DamagedArchive: _post drops the job's copy, Retry downloads it again."""
        if j.verified:
            return
        prev = j.state
        j.state = Job.VERIFYING
        try:
            bad = zip_crc_bad(path, j.cancel)
        finally:
            j.state = prev
        if bad is not None:
            _core.log("VERIFY %s: %s fails its CRC" % (j.name, bad))
            raise DamagedArchive(_i18n.tr("the download is damaged (%s fails its check)") % bad if bad else
                                 _i18n.tr("the download is damaged (it isn't a zip that can be read)"))

    def _accepts(self, system, ext):
        """The system's emulator opens ext as it is (else a zip is unpacked)."""
        if ext.lower() in self.unopenable.get(system, ()):
            return False
        exts = self.es.get(system)
        return True if exts is None else ext.lower() in exts

    def _xbox_names(self, system, roots):
        """Make Xbox images bootable, part 1: "X.xiso" -> "X.iso" before anything
        filters by extension (ES lists .iso, not .xiso). Returns the roots."""
        if system != "xbox" or not _config.config_value(self.cfg, "xbox_bootable"):
            return roots
        out = []
        for r in roots:
            if os.path.isdir(r):
                for dp, _, fns in os.walk(r):
                    for fn in fns:
                        _discs.xiso_to_iso(os.path.join(dp, fn))
                out.append(r)
            else:
                out.append(_discs.xiso_to_iso(r))
        return out

    # what each system needs inside its game folder to start it without asking: the app can't know
    # which program it is, so a folder without one says so (a warning on the finished job)
    _FOLDER_LAUNCHERS = {
        "dos": ({"dosbox.bat", "dosbox.cfg", "dosbox.conf", "dosbox.aut"},
                _i18n.N_("it has no dosbox.bat naming its program, so it opens at a DOS prompt")),
        "windows": ({"autorun.cmd"},
                    _i18n.N_("it has no autorun.cmd (CMD=its program), so Wine opens a file browser")),
    }

    def _renamed_folder(self, j, target):
        """Where a folder game downloaded again goes: the folder the app itself renamed for ES
        (Game/ -> Game.pc, _es_folder_names) when that is this game's and Game/ isn't there, so it is
        refilled in place, never fetched beside it into a second folder ES doesn't list."""
        ending = _library.FOLDER_NAMES.get(j.system)
        if not ending or os.path.lexists(target):
            return target
        where, name = os.path.split(os.path.normpath(target))
        renamed = os.path.join(where, _core.drive_name(where, name + ending))
        if os.path.isdir(renamed) and not os.path.islink(renamed) and self._ours(j, renamed):
            return renamed
        return target

    def _es_folder_names(self, j, results):
        """A game folder under the name ES lists: "Game/" -> "Game.pc" (dos, windows), "Game.scummvm", "Game.easyrpg",
        a PS3 disc's "Game.ps3" (library.FOLDER_NAMES). Only a folder directly in roms/<system> whose every file this job wrote (never one
        holding the owner's files), named without an ending ES lists, and where the new name is free. Returns
        (results, a warning or None): the warning says what a folder still needs, or why it couldn't be named."""
        ending = _library.FOLDER_NAMES.get(j.system)
        sysdir = os.path.normpath(os.path.join(_core.ROMS_ROOT, j.system))
        if not ending or not self._accepts(j.system, ending):
            return results, None
        wrote = {os.path.normpath(p) for p in getattr(j, "wrote", None) or []}
        out, warn = [], None
        for r in results:
            p = os.path.normpath(r)
            name = os.path.basename(p)
            if os.path.islink(p) or not os.path.isdir(p) or os.path.dirname(p) != sysdir \
                    or self._accepts(j.system, os.path.splitext(name)[1]) and os.path.splitext(name)[1]:
                out.append(r)
                continue
            files = [os.path.normpath(os.path.join(dp, f)) for dp, _, fns in os.walk(p) for f in fns]
            if j.system == "easyrpg" and not any(f.lower() == "rpg_rt.ldb" for f in os.listdir(p)):
                out.append(r)                  # (EasyRPG's game folder is the one holding RPG_RT.ldb)
                continue
            if j.system == "ps3" and not os.path.isfile(os.path.join(p, _ps3.PS3_EBOOT)):
                out.append(r)                  # (RPCS3 boots a .ps3 folder's PS3_GAME/USRDIR/EBOOT.BIN: a disc's
                continue                       # folder; a PSN game's isn't one, not_unpacked says so)
            if not files or any(f not in wrote for f in files):
                out.append(r)
                warn = warn or _i18n.tr("its folder holds other files, so it wasn't renamed to %s for EmulationStation") \
                    % (name + ending)
                continue
            new = os.path.join(sysdir, _core.drive_name(sysdir, name + ending))
            if os.path.lexists(new):
                out.append(r)
                warn = warn or _i18n.tr("%s is already there: rename its folder to that so EmulationStation lists it") \
                    % os.path.basename(new)
                continue
            try:
                os.rename(p, new)
            except OSError as e:
                _core.log("name %s: %r" % (p, e))
                out.append(r)
                warn = warn or _i18n.tr("its folder couldn't be renamed to %s for EmulationStation") % os.path.basename(new)
                continue
            _core.log("folder %s -> %s" % (p, new))
            swap = lambda x: new + x[len(p):] if isinstance(x, str) and (x == p or x.startswith(p + os.sep)) else x   # noqa: E731
            j.wrote = [swap(os.path.normpath(x)) for x in getattr(j, "wrote", None) or []]
            if getattr(j, "pending_chd", None):
                sy, playable, roots = j.pending_chd
                j.pending_chd = (sy, [swap(os.path.normpath(x)) for x in playable], [swap(os.path.normpath(x)) for x in roots])
            out.append(new)
            need = self._FOLDER_LAUNCHERS.get(j.system)
            if need and not {n.lower() for n in os.listdir(new)} & need[0]:
                warn = warn or _i18n.trv(need[1])
        return out, warn

    def _ps3_install(self, j, paths, base):
        """extras.install_ps3 for the job: stopped by its cancel and by the app closing (Cancelled),
        never started and never carried on while a game runs (InstallLater: nothing waits for a
        game to end here), and each package only with room for what it unpacks to beside the reserve."""
        def stop():
            if j.cancel.is_set() or self._closed:
                raise Cancelled()

        def playing():
            if _es.es_running_game():
                raise InstallLater("a game is running")
            return False

        def room(p):
            need = os.path.getsize(p) + (_config.keep_free_bytes(self.cfg) or space_margin(os.path.getsize(p)))
            os.makedirs(_rpcs3.rpcs3_hdd0(), exist_ok=True)
            free = self._free_bytes(_rpcs3.rpcs3_hdd0())
            if free < need:
                raise _rpcs3.Rpcs3Error(_i18n.tr("%s more room is needed to install it") % _core.human_size(need - free))
        stop()
        playing()
        return _extras.install_ps3(j.rom, paths, base=base, stop=stop, paused=playing, room=room)

    def _n3ds_install(self, j, paths):
        """extras.install_3ds for the job's fetched update and DLC .cia files: stopped by its cancel and
        by the app closing (Cancelled), never while a game runs or Azahar is open (InstallLater: what's
        left waits), and each only with room for the copy Azahar makes of it beside the reserve."""
        def check():
            if j.cancel.is_set() or self._closed:
                raise Cancelled()
            busy = _azahar.azahar_busy()
            if busy:
                raise InstallLater(busy)

        def room(p):
            size = os.path.getsize(p)
            need = size + (_config.keep_free_bytes(self.cfg) or space_margin(size))
            there = _azahar.azahar_titles()
            while not os.path.isdir(there) and there != os.path.dirname(there):
                there = os.path.dirname(there)
            free = self._free_bytes(there)
            if free < need:
                raise _azahar.AzaharError(_i18n.tr("%s more room is needed to install it") % _core.human_size(need - free))
        exe = _azahar.azahar_path()
        if not exe:
            return [], []                      # (Azahar went since they were fetched: they stay as they are)
        check()
        # the game's own title id, from its files here: an update or DLC of another game isn't installed
        rec, game = self.library.snapshot().get(str(j.rom["id"])) or {}, _azahar.azahar_game(j.rom)
        for r in rec.get("paths") or []:
            for f in ([os.path.join(r, n) for n in sorted(os.listdir(r))] if os.path.isdir(r) else [r]):
                title = _azahar.n3ds_title(f) if os.path.isfile(f) else None
                game = game or (title if title and title[:8] == _azahar.AZAHAR_GAME else None)
        was, j.moving = j.moving, True         # (a hand-over waits for it, as for files moving into place)
        try:
            return _extras.install_3ds(j.rom, paths, exe, game=game, check=check, room=room)
        finally:
            j.moving = was

    @staticmethod
    def _wiiu_name(j, path):
        """What to call a fetched Wii U update or DLC file in a message: the title's folder (or zip)
        in the game's update/ or dlc/ folder, not one of the hundreds of files in it (any other
        system's: the file's own name)."""
        for c in _extras.EXTRAS_CATEGORIES:
            base = _extras.extras_folder(j.rom, c, _extras.wiiu_root())
            if _core._inside(path, base):
                rel = os.path.relpath(path, base).split(os.sep)
                return rel[0]
        return os.path.basename(path)

    def _wiiu_install(self, j, paths):
        """extras.install_wiiu for the job's fetched update and DLC: stopped by its cancel and by the
        app closing (Cancelled), never started while a game runs or Cemu is open and stopped when a
        game starts meanwhile (InstallLater: what's left waits), and each only with room for the
        title beside the reserve."""
        asked = [0.0]

        def stop():
            if j.cancel.is_set() or self._closed:
                raise Cancelled()
            if time.time() - asked[0] >= 2:    # (ES is asked every other second, not for each piece)
                asked[0] = time.time()
                if _es.es_running_game():
                    raise InstallLater("game")

        def check():
            if j.cancel.is_set() or self._closed:
                raise Cancelled()
            busy = _cemu.cemu_busy()
            if busy:
                raise InstallLater(busy)

        def room(size):
            need = size + (_config.keep_free_bytes(self.cfg) or space_margin(size))
            there = _cemu.cemu_titles()
            while not os.path.isdir(there) and there != os.path.dirname(there):
                there = os.path.dirname(there)
            free = self._free_bytes(there)
            if free < need:
                raise _cemu.CemuError(_i18n.tr("%s more room is needed to install it") % _core.human_size(need - free))

        def fetch():
            # the owner's own keys, from their RomM's Wii U firmware (romm/wiiu.py)
            try:
                before = len(_wiiu.wiiu_keys())
                return bool(j.rom.get("platform_id")) and _wiiu.fetch_wiiu_keys(self.api, j.rom["platform_id"]) != before
            except (_core.RommError, OSError, ValueError) as e:
                _core.log("wiiu keys %s: %r" % (j.name, e))
                return False
        if not _cemu.cemu_ready():
            return [], []                      # (Cemu went since they were fetched: they stay as they are)
        check()
        # the game's own title id, from its files here: an update or DLC of another game isn't installed
        rec = self.library.snapshot().get(str(j.rom["id"])) or {}
        game = _cemu.wiiu_game_title([p for p in rec.get("paths") or [] if isinstance(p, str) and os.path.lexists(p)])
        was, j.moving = j.moving, True         # (a hand-over waits for it, as for files moving into place)
        try:
            return _extras.install_wiiu(j.rom, paths, game=game, check=check, room=room, stop=stop, fetch=fetch)
        finally:
            j.moving = was

    def _psn_games(self, j, results):
        """A PSN game (a .pkg directly in roms/ps3, or a folder there holding packages and nothing ES
        lists) is installed into RPCS3 (Install PS3 packages, Batocera 44) and gets the ".psn" file
        Batocera starts it by, named after it, whose one line is its title id. What RPCS3 holds of it
        is recorded and goes when the game is deleted; its package goes once it's in (_drop_installers).
        The file joins the game's files. Returns (results, a warning or None)."""
        if j.system not in _extras.PS3_SYSTEMS or not _config.config_value(self.cfg, "ps3_install") \
                or not self._accepts(j.system, _rpcs3.PSN_EXT) or not _rpcs3.rpcs3_ready():
            return results, None
        sysdir = os.path.normpath(os.path.join(_core.ROMS_ROOT, j.system))
        out, warn = list(results), None
        for r in results:
            p = os.path.normpath(r)
            if os.path.islink(p) or os.path.dirname(p) != sysdir:
                continue
            if os.path.isfile(p) and p.lower().endswith(".pkg"):
                found, stem = [p], os.path.splitext(os.path.basename(p))[0]
            elif os.path.isdir(p) and not p.lower().endswith(".ps3"):
                names = sorted(os.listdir(p))
                if "PS3_GAME" in names or any(n.lower().endswith((".iso", ".squashfs", _rpcs3.PSN_EXT)) for n in names):
                    continue
                found = [os.path.join(p, n) for n in names if n.lower().endswith((".pkg",) + _rpcs3.RPCS3_LICENCES)
                         and os.path.isfile(os.path.join(p, n)) and not os.path.islink(os.path.join(p, n))]
                stem = os.path.basename(p)
            else:
                continue
            if not any(f.lower().endswith(".pkg") for f in found):
                continue
            launcher = os.path.join(sysdir, _core.drive_name(sysdir, stem + _rpcs3.PSN_EXT))
            j.message = _i18n.tr("Installing it through RPCS3")
            try:
                titles, failed = self._ps3_install(j, found, True)
            except OSError as e:
                _core.log("RPCS3 %s: %r" % (p, e))
                titles, failed = [], [(p, e.strerror or str(e))]
            if failed:
                warn = warn or _i18n.tr("%(file)s wasn't installed: %(why)s") % {
                    "file": os.path.basename(failed[0][0]), "why": failed[0][1]}
            boots = [os.path.basename(t) for t in titles if os.path.isfile(os.path.join(t, "USRDIR", "EBOOT.BIN"))]
            if len(boots) != 1:
                if not failed:
                    warn = warn or _i18n.tr("RPCS3 installed nothing to start from %s") % os.path.basename(p)
                continue
            mine = True
            try:
                if os.path.lexists(launcher):
                    # one that starts this very game is used as it is (the app's own, from this game's
                    # earlier download, stays the game's file; the owner's stays theirs); anything else stays
                    with open(launcher, errors="replace") as f:
                        same = not os.path.islink(launcher) and f.read(64).strip().upper() == boots[0]
                    if not same:
                        warn = warn or _i18n.tr("%s is already there, so this PSN game has no file to start it") \
                            % os.path.basename(launcher)
                        continue
                    mine = self._ours(j, launcher)
                else:
                    _core.atomic_write_text(launcher, boots[0] + "\n")
            except OSError as e:
                _core.log("launcher %s: %r" % (launcher, e))
                warn = warn or _i18n.tr("its .psn file couldn't be written")
                continue
            _core.log("launcher %s -> %s" % (launcher, boots[0]))
            out.insert(out.index(r), launcher)
            self._launcher(j, launcher, mine)
        return out, warn

    def _install_game(self, j, results, listed=False):
        """Have its emulator install the recorded game (a 3DS .cia: Azahar; a PSN game: RPCS3). The
        file that starts it joins the game's record and ES is told of it; the installer it came as
        goes (_drop_installers) and leaves the record. InstallLater or Cancelled when it can't be
        done now, or was stopped: the game stays as it is, downloaded. listed: ES was told of the
        game as it came (an install that had to wait). Returns (results, a warning or None, whether
        ES was handed the game as it is now: then the entry made before the install is stale, even
        where the paths stayed the same, a .cia in its game's folder with the link beside it)."""
        had = len(getattr(j, "wrote", None) or [])
        out, warn = self._azahar_games(j, results)
        out, launched = self._psn_games(j, out)
        warn = warn or launched
        made = list((getattr(j, "wrote", None) or [])[had:])
        if out == results and not made:        # (nothing was installed)
            return results, warn, False
        rid, entry = str(j.rom["id"]), None
        rec = self.library.snapshot().get(rid) or {}
        gone = self._drop_installers(j.rom, j.system, out, rec, made)
        out = [p for p in out if os.path.normpath(p) not in gone]
        try:
            entry = self._queue_gamelist(j.rom, j.system, out, files=sorted(
                (_library.owned_files(rec) or set()) - gone) + made)
            if listed:
                self._unlist(j.system, gone)
        except OSError as e:
            _core.log("gamelist %s: %r" % (j.name, e))
            warn = warn or _i18n.tr("its game info couldn't be handed to the game list")

        def put(inst):
            rec = inst.get(rid)
            if not isinstance(rec, dict):
                return
            rec["paths"] = list(out)
            files = rec["files"] if isinstance(rec.get("files"), dict) else {}
            for p in made:
                try:
                    files[os.path.normpath(p)] = _library.file_sig(p)
                except OSError:
                    pass
            rec["files"] = files
            _installers_gone(rec, gone)
            if entry:
                rec["meta"] = entry
        try:
            self.library.update(put)
        except (_core.RommError, OSError) as e:
            _core.log("mark %s: %s" % (j.name, e))
            warn = warn or _i18n.tr("installed.json can't be updated now")
        finally:
            self.library.rescan(j.system)
        return out, warn, True

    # -- a game never takes its space twice for good ---------------------------
    def _installers_done(self, rom, system, paths):
        """The installer files among a recorded game's paths that its emulator holds installed now,
        told from the box as it is (what makes the game Ready to play): a 3DS .cia whose link beside
        it is the title the app had Azahar install; a PSN game's packages and licences RPCS3 took
        in, with the file that starts it. None for an install that failed, waits or was cut off."""
        files = []
        for p in paths:
            if os.path.isdir(p) and not os.path.islink(p):
                files += [os.path.join(p, n) for n in sorted(os.listdir(p))]
            else:
                files.append(p)
        files = [os.path.normpath(p) for p in files if os.path.isfile(p) and not os.path.islink(p)]
        if system in _convert.Z3DS_SYSTEMS:
            cias = sorted(_azahar.azahar_launched(files).values())
            mine = set(_azahar.azahar_installed(rom)) if cias else ()
            return [cia for cia in cias if _azahar.azahar_app(_azahar.cia_title(cia)) in mine]
        if system in _extras.PS3_SYSTEMS:
            return _extras.ps3_installed(rom, files)
        return []

    def _drop_installers(self, rom, system, paths, rec, made=()):
        """The one rule for a game its emulator installs: once it's in (_installers_done), the
        installer the app downloaded for it is deleted, so the game is on the box once, not twice.
        Only a file of the game's record still as the app wrote it (never one put there since), and
        only while the record keeps a file of the app's that's there (made: the ones this install
        just wrote): with the owner's own file to start it, the installer stays the game's file.
        The game's folder goes with them once it's empty. Returns what went (normalised paths), for
        the record (_installers_gone)."""
        owned = _library.owned_files(rec) or set()
        done = [p for p in self._installers_done(rom, system, paths) if p in owned]
        stays = (owned | {os.path.normpath(p) for p in made}) - set(done)
        if not done or not any(os.path.lexists(p) for p in stays):
            return set()
        gone = set()
        for p in done:
            try:
                os.remove(p)
                gone.add(p)
            except OSError as e:
                _core.log("installer %s: %r" % (p, e))
        sysdir = os.path.normpath(os.path.join(_core.ROMS_ROOT, system))
        for d in {os.path.dirname(p) for p in gone} & {os.path.normpath(p) for p in paths}:
            if d != sysdir and _core._inside(d, sysdir):
                try:
                    os.rmdir(d)                # the game's own folder, only once it's empty
                    gone.add(d)
                except OSError:
                    pass
        if gone:
            _core.log("INSTALLED %s: its installer is no longer needed: deleted %s" % (rom.get("name") or rom["id"], sorted(gone)))
        return gone

    def _unlist(self, system, gone):
        """ES drops the installers that went, where it lists such files (their art stays the game's)."""
        drop = sorted(p for p in gone if os.path.splitext(p)[1].lower() in (self.es.get(system) or ()))
        if drop:
            _core.append_gamelist({"system": system, "remove": drop, "keep_media": True})

    def _sweep_installers(self):
        """Once, when the app starts: the games installed before installers were deleted (or whose
        installer couldn't be then) get the same rule. Never one whose install still waits or that
        is being downloaded."""
        waiting = pending_installs()
        try:
            recs = self.library.snapshot()
        except (_core.RommError, OSError):
            return
        for rid, rec in sorted(recs.items()):
            if self._closed:
                return
            if not isinstance(rec, dict) or rec.get("system") not in INSTALL_SYSTEMS or rid in waiting \
                    or any(j.active and str((j.rom or {}).get("id")) == rid for j in self.jobs):
                continue
            system = rec["system"]
            paths = [p for p in rec.get("paths") or [] if os.path.lexists(p)]
            try:
                with _install_lock:
                    gone = self._drop_installers({"id": rid, "name": rec.get("name")}, system, paths, rec)
                if not gone:
                    continue
                self._unlist(system, gone)
                self.library.update(lambda inst: _installers_gone(inst.get(rid), gone))
            except (_core.RommError, OSError) as e:
                _core.log("installer %s: %r" % (rec.get("name") or rid, e))
            finally:
                self.library.rescan(system)

    def install_pending(self):
        """Try the emulator installs that are waiting (pending_installs), one after the other; one
        that still can't happen (a game runs) keeps waiting. For the app, at its start and every
        INSTALL_EVERY seconds: never from a download's thread. Returns how many ended."""
        if not self.__dict__.get("_installers_swept"):
            self._installers_swept = True
            self._sweep_installers()
        done, waiting = 0, pending_installs()
        if not waiting or _es.es_running_game():
            return 0                           # (while a game runs, nothing is even looked at)
        for rid, it in sorted(waiting.items()):
            if self._closed:
                break
            if any(j.active and str((j.rom or {}).get("id")) == rid for j in self.jobs):
                continue                       # being downloaded again: that download installs it
            j = Job(it["rom"], it["system"])
            self._installing = j
            try:
                with _install_lock:
                    done += bool(self._install_waiting(j))
            except Exception as e:             # nothing a later try would change: it stays as it is
                _core.log("install %s: %r" % (j.name, e))
                _pending_drop(rid)
            finally:
                self._installing = None
        return done

    def _install_waiting(self, j):
        """install_pending for one game: the game itself when it's recorded, then (PS3, 3DS, Wii U) its fetched
        update and DLC that are still packages. False when it still waits."""
        rid = str(j.rom["id"])
        if j.system not in WAITING_SYSTEMS:
            _pending_drop(rid)
            return True
        rec = self.library.snapshot().get(rid)
        out, warn = None, None
        try:
            if isinstance(rec, dict) and rec.get("system") == j.system and j.system in INSTALL_SYSTEMS:
                results = [p for p in rec.get("paths") or [] if isinstance(p, str) and os.path.lexists(p)]
                out, warn = self._install_game(j, results, listed=True)[:2]
            failed = []
            if j.system in _extras.PS3_SYSTEMS and _config.config_value(self.cfg, "ps3_install") and _rpcs3.rpcs3_ready():
                waiting = [p for p in _extras.extras_here(j.rom) if os.path.isfile(p) and _core._inside(p, _extras.ps3_root())]
                failed = self._ps3_install(j, waiting, False)[1] if waiting else []
            if j.system in _extras.N3DS_SYSTEMS and _extras.n3ds_ready(self.cfg):
                waiting = [p for p in _extras.extras_here(j.rom) if os.path.isfile(p) and _core._inside(p, _extras.n3ds_root())]
                failed = self._n3ds_install(j, waiting)[1] if waiting else []
            if j.system in _extras.WIIU_SYSTEMS:
                waiting = [p for p in _extras.extras_here(j.rom) if os.path.isfile(p) and _core._inside(p, _extras.wiiu_root())]
                failed = self._wiiu_install(j, waiting)[1] if waiting else []
            if failed:
                warn = warn or _i18n.tr("%(file)s stays packed: %(why)s") % {
                    "file": self._wiiu_name(j, failed[0][0]), "why": failed[0][1]}
        except (InstallLater, Cancelled) as e:
            said = self.__dict__.setdefault("_install_said", {})
            if said.get(rid) != str(e):        # (once per reason: it's tried every INSTALL_EVERY s)
                _core.log("install %s: still waits (%s)" % (j.name, e or "stopped"))
                said[rid] = str(e)
            return False
        _pending_drop(rid)
        _core.log("install %s: done%s" % (j.name, " WARNING: " + warn if warn else ""))
        if out is None:
            return True
        # its row in Activity says how it ended
        left = _convert.not_unpacked(j.system, out, self.cfg)
        for old in self.jobs:
            if old.state == Job.DONE and str((old.rom or {}).get("id")) == rid and old.system == j.system \
                    and getattr(old, "not_playable", None):
                if left:
                    old.message = _i18n.tr("Downloaded, not playable: %(what)s, but %(why)s") % {"what": left, "why": warn} \
                        if warn else _i18n.tr("Downloaded, not playable: %s") % left
                elif old.verified:
                    old.message = _i18n.tr("Ready to play, checksum OK, but %s") % warn if warn else _i18n.tr("Ready to play, checksum OK")
                else:
                    old.message = _i18n.tr("Ready to play, but %s") % warn if warn else _i18n.tr("Ready to play")
                old.warn, old.not_playable = warn or "", left or None
        self.save_queue()
        return True

    def _x360_launchers(self, j, results):
        """An Xbox 360 digital game (an arcade title or a game on demand: a package, stfs.x360_game_packages)
        gets the ".xbox360" file Batocera starts it by, beside its folder and named after it: "Game/" ->
        "Game.xbox360", whose one line is the package's path from there. Only for a folder directly in
        roms/xbox360 holding nothing ES lists and exactly one such game, and only where that name is free.
        The file joins the game's files (deleted with it). Returns (results, a warning or None)."""
        sysdir = os.path.normpath(os.path.join(_core.ROMS_ROOT, j.system))
        if j.system not in _tools.ZAR_SYSTEMS or not self._accepts(j.system, _stfs.X360_LAUNCHER_EXT):
            return results, None
        out, warn = list(results), None
        for r in results:
            p = os.path.normpath(r)
            if os.path.islink(p) or not os.path.isdir(p) or os.path.dirname(p) != sysdir or _stfs.x360_listed(p):
                continue
            games = _stfs.x360_game_packages(p)
            if len(games) != 1:
                continue                       # (none, or several: not_unpacked says so on its row)
            launcher = os.path.join(sysdir, _core.drive_name(sysdir, os.path.basename(p) + _stfs.X360_LAUNCHER_EXT))
            line = os.path.relpath(games[0], sysdir).replace(os.sep, "/")
            mine = True
            try:
                if os.path.lexists(launcher):
                    # one that starts this very game is used as it is (the app's own, from this game's
                    # earlier download, stays the game's file; the owner's stays theirs); anything else stays
                    if os.path.islink(launcher) or _convert.launcher_target(launcher) != os.path.join(sysdir, line):
                        warn = warn or _i18n.tr("%s is already there, so this digital game has no file to start it") \
                            % os.path.basename(launcher)
                        continue
                    mine = self._ours(j, launcher)
                else:
                    _core.atomic_write_text(launcher, line + "\n")
            except OSError as e:
                _core.log("launcher %s: %r" % (launcher, e))
                warn = warn or _i18n.tr("its .xbox360 file couldn't be written")
                continue
            _core.log("launcher %s -> %s" % (launcher, games[0]))
            out.insert(out.index(r), launcher)
            self._launcher(j, launcher, mine)
        return out, warn

    @staticmethod
    def _launcher(j, launcher, mine):
        """Note the file that starts the game: the game's own file (deleted with it) when the app wrote
        it, for this download or an earlier one of this game; one the owner made is only used (j.used)."""
        key = "wrote" if mine else "used"
        setattr(j, key, list(getattr(j, key, None) or []) + [launcher])

    def _azahar_games(self, j, results):
        """A 3DS game that came as one decrypted .cia (an installer) is installed by Azahar itself
        (romm/azahar.py), and gets the file ES starts it by beside it: "Game.cia" -> "Game.app", a hard
        link to the installed title. Only
        where ES lists .app for 3DS and Azahar is on the box, never over a title in Azahar that isn't
        the app's own install, never while a game runs or Azahar is open (InstallLater: it waits,
        pending_installs), and only when the
        link's name is free and roms and saves are on one drive that holds hard links. Anything else leaves the .cia as it came
        (not_unpacked says what to do on its row). The link joins the game's files (deleted with it;
        Library.remove_extras takes what Azahar installed); the .cia goes once it's in
        (_drop_installers). Returns (results, a warning or None)."""
        if j.system not in _convert.Z3DS_SYSTEMS or not _config.config_value(self.cfg, "azahar_install") \
                or _azahar.AZAHAR_APP_EXT not in (self.es.get(j.system) or ()):
            return results, None
        files = []
        for r in results:
            if os.path.isdir(r) and not os.path.islink(r):
                files += [os.path.join(r, n) for n in sorted(os.listdir(r))]
            else:
                files.append(r)
        files = [os.path.normpath(p) for p in files if os.path.isfile(p) and not os.path.islink(p)]
        cias = [p for p in files if p.lower().endswith(".cia")]
        files = [p for p in files if os.path.splitext(p)[0] not in {os.path.splitext(c)[0] for c in cias}] + cias
        exe = _azahar.azahar_path()
        if len(cias) != 1 or not exe or _convert.n3ds_not_playable(files) is None or _convert.cia_encrypted(cias[0]):
            return results, None               # (something here plays already, or it's said on its row)
        cia = cias[0]
        info = _azahar.cia_title(cia)
        if info is None or info[0][:8] != _azahar.AZAHAR_GAME or _azahar.azahar_theirs(j.rom, info[0]):
            return results, None
        link, target = _azahar.azahar_launcher(cia), _azahar.azahar_app(info)
        # this game's earlier download: the app's own link, to the title the app itself installed
        # (after an install that was cut off, the link is still the old title's file)
        mine = os.path.isfile(link) and not os.path.islink(link) and (self._ours(j, link) or (
            _azahar.azahar_linked(link, target) and target in _azahar.azahar_installed(j.rom)))
        if os.path.lexists(link) and not mine:
            return results, _i18n.tr("%s is already there, so this digital game has no file to start it") % os.path.basename(link)
        nolink = _i18n.tr("this drive can't hold the link that starts it, so Azahar didn't install it")
        if not _azahar.azahar_one_drive(os.path.dirname(link)):
            return results, nolink
        # room for the copy Azahar makes of it (the .cia is there until that's in), beside the reserve
        size = os.path.getsize(cia)
        need = size + (_config.keep_free_bytes(self.cfg) or space_margin(size))
        there = _azahar.azahar_titles()
        while not os.path.isdir(there) and there != os.path.dirname(there):
            there = os.path.dirname(there)
        free = self._free_bytes(there)
        if free < need:
            return results, _i18n.tr("Azahar couldn't install it (%s)") % (
                _i18n.tr("%s more room is needed to install it") % _core.human_size(need - free))
        if j.cancel.is_set() or self._closed:
            raise Cancelled()
        busy = _azahar.azahar_busy()
        if busy:                               # a game runs, Azahar is open, or ES doesn't say: later
            raise InstallLater(busy)
        j.message = _i18n.tr("Installing it in Azahar")
        was, j.moving = j.moving, True         # (a hand-over waits for it, as for files moving into place)
        try:
            _azahar.azahar_install(j.rom, cia, exe, info)
            if mine:
                os.remove(link)                # (the install wrote the title anew: its old name goes)
            try:
                os.link(target, link)
            except OSError as e:               # a drive with no hard links: nothing of the install stays
                _core.log("azahar %s: %r" % (link, e))
                _azahar.azahar_remove(j.rom)
                return results, nolink
        except _azahar.AzaharTheirs:
            return results, None               # (put there since it was looked at: its row says so)
        except (_azahar.AzaharError, OSError) as e:
            _core.log("azahar %s: %r" % (cia, e))
            return results, _i18n.tr("Azahar couldn't install it (%s)") % e
        finally:
            j.moving = was
        out = list(results)
        if link not in out:
            at = next((i for i, r in enumerate(out) if os.path.normpath(r) == cia), None)
            if at is not None:
                out.insert(at, link)           # (a .cia inside its game's folder: the link is inside it too)
        j.wrote = list(getattr(j, "wrote", None) or []) + [link]
        return out, None

    def _convert(self, j, system, playable, roots):
        """Queue the game's conversion now, or (j.defer_chd: in _post) once it's recorded."""
        if getattr(j, "defer_chd", False):
            j.pending_chd = (system, playable, roots)
        else:
            self._maybe_chd(j, system, playable, roots)

    def _postprocess_file(self, j, path):
        """The game's files from a downloaded file (unpacked when the system needs
        it), and its conversion queued (from _post: left in j.pending_chd).
        Once the files are in place nothing fails the job: what goes wrong after
        is a warning in j.after_warn."""
        j.chd_task = None
        j.after_warn = None
        path = self._xbox_names(j.system, [path])[0]
        ext = os.path.splitext(path)[1].lower()
        system = j.system
        if system == "ps3" and ext == ".zip" and _convert.conversion_for(system, path, self.cfg, self._accepts) \
                and _ps3.ps3_zip_is_disc(path):
            self._convert(j, system, [path], [path])   # read in place: no unzipped copy beside it
            return [path]
        if ext not in _core.ARCHIVE_EXTS or system in _core.ZIP_NATIVE:
            # a bare .iso/.cue/... (or PS4 .pkg): convert it like an extracted one
            if ext in _core.DISC_EXTS or self._game_package(system, [path]):
                self._convert(j, system, [path], [path])
            elif ext == ".zip":
                self._zip_kept_ok(j, path)               # arcade: the zip is the game
            return [path]
        try:
            members = self._list_archive(path)
        except (zipfile.BadZipFile, zlib.error, EOFError) as e:
            raise DamagedArchive(_i18n.tr("the archive is damaged: %s") % str(e).rstrip(".").lower()) from None
        if not members:                       # 7z lists nothing in one it can't read either
            raise DamagedArchive(_i18n.tr("The archive is empty."))
        has_disc = any(os.path.splitext(m)[1].lower() in _core.DISC_EXTS for m in members)
        if self._accepts(system, ext) and not has_disc:
            if ext == ".zip":
                self._zip_kept_ok(j, path)
            return [path]          # cart rom in a zip the core reads directly
        out, target = self._unpack_here(j, path, members)
        out = self._unpack_inner(j, out, target, members)
        try:
            out = self._xbox_names(system, out)
        except OSError as e:
            _core.log("xbox %s: %r" % (j.name, e))
            j.after_warn = j.after_warn or _i18n.tr("it couldn't be renamed for xemu")
        # only what this download wrote is compressed: a sheet of someone else's in the same
        # folder (a translation, another release) is never joined to it
        wrote = {os.path.normpath(p) for p in getattr(j, "wrote", None) or []}
        # (PS4: the game's package alone, never with its update or add-ons as one set)
        playable = [p for p in (self._game_package if system in _pkg.PKG_SYSTEMS else self._playable_paths)(system, out)
                    if not wrote or os.path.normpath(p) in wrote]
        try:
            self._convert(j, system, playable, out)
        except Exception as e:                   # not deferred (Unpack from Games ES can't see)
            _core.log("convert %s: %r" % (j.name, e))
            j.after_warn = j.after_warn or _i18n.tr("it couldn't be queued for compression")
        if not getattr(j, "defer_chd", False):   # no _post to record it: the caller does
            j.moving = False
            _leftovers.drop_move_markers(j.move_markers)
        return out

    def _unpack_here(self, j, path, members, inner=False):
        """Unpack the downloaded archive path (its members listed) beside it, as the system needs, and
        delete it once its files are in place. Returns (what it became: [its folder] or [its one top
        entry], the folder it unpacked into). inner: an archive that came out of the download's archive
        (_unpack_inner): its move markers join the job's."""
        bad = next((m for m in members if archive_member_outside(m)), None)
        if bad is not None:
            raise _core.RommError(outside_message(bad))
        j.state = Job.EXTRACTING
        stem = os.path.splitext(os.path.basename(path))[0]
        top = {m.split("/")[0] for m in members}
        # one top entry unpacks straight into the system folder: never ES's own
        # files or folders, nor "." (that would make the system folder the game)
        if len(top) == 1 and next(iter(top)).lower() in _leftovers.ARCHIVE_RESERVED_TOPS:
            raise _core.RommError(_i18n.tr("Unsafe archive layout: %s at the top") % next(iter(top)))
        # several loose files (cue + bins) -> own folder named after the game;
        # a single file or an archive that already has one top folder -> sysdir
        sysdir = os.path.dirname(path)
        # a hack or translation from a game's folder (library.inner_versions) always gets a folder of its
        # own: inside its archive it's often called what the original is, and would land on it
        # (and an archive holding one file of its own name, zipped twice: it would land on itself)
        boxed = len(top) > 1 or (j.rom.get("id") or 0) < 0 \
            or os.path.join(sysdir, next(iter(top))).lower() == os.path.normpath(path).lower()
        if boxed:
            target = os.path.join(sysdir, stem)
        else:
            target = sysdir
        # where this game's files land must not already be another game's (or a
        # copy put there another way): unpacking would mix into it, and deleting
        # this game later would take that one with it
        _leftovers.sweep_stages(target)        # a killed unpack's folder isn't "already on the box"
        lands = target if boxed else os.path.join(sysdir, next(iter(top)))
        # an earlier attempt at this same archive for this same game that was cut
        # off while moving its files in (or before it was recorded): what's there
        # is its own half-made copy, unpacked over again now
        before = _leftovers.move_markers(sysdir, path, j.rom.get("id"))
        resumed = os.path.normpath(lands) in before.values()
        if resumed:
            _core.log("UNPACK %s: finishing an earlier unpack into %s that was cut off" % (j.name, lands))
        # a folder of that name with no game in it (the owner's manual or notes, kept when
        # the game was compressed to one file beside it) takes the game's files beside
        # them: none of them is ever written over, nor deleted with an unpack cut short
        owner = resumed and any((_leftovers.read_move_marker(m) or {}).get("keep") for m in before
                                if os.path.normpath(before[m]) == os.path.normpath(lands))
        new_owner = False
        if os.path.lexists(lands) and not resumed and not self._may_unpack_into(j, lands):
            if not os.path.isdir(lands) or os.path.islink(lands) \
                    or os.path.splitext(lands)[1].lower() in _library.FOLDER_GAME_EXTS:
                raise _core.RommError(_i18n.tr("%s is already on the box under that name and isn't this "
                                               "download's; not unpacking over it. Move or rename it, then "
                                               "try again") % os.path.basename(lands))
            # a folder of that name the app didn't make (the owner's notes, a translation, another
            # release beside it): the game's files go in beside what's there, never over any of it;
            # only the files this download writes are its own (recorded, compressed, deleted later)
            owner = new_owner = True
            _core.log("UNPACK %s: %s holds other files: unpacking beside them" % (j.name, lands))
        j.move_markers = (list(getattr(j, "move_markers", None) or []) if inner else []) + list(before)
        os.makedirs(target, exist_ok=True)
        self._extract(path, target, j, lands=lands, keep_existing=new_owner, keep_lands=bool(owner),
                      resumed=resumed)
        # the files are in place: whatever goes wrong now leaves a game that plays
        out = [target] if boxed else [os.path.join(sysdir, next(iter(top)))]
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            _core.log("UNPACK %s: archive not removed: %r" % (j.name, e))
            j.after_warn = j.after_warn or _i18n.tr("its archive couldn't be deleted")
        return out, target

    def _unpack_inner(self, j, out, target, members):
        """The download's archive held nothing but archives (a .zip with the disc's .7z in it, a zip of
        each disc's zip): each is unpacked in turn where it came out, by the same rules as the download
        (kept when the system opens it as it is and it holds no disc image), one level only. One that
        can't be unpacked, or doesn't fit with the keep-free reserve, stays as it is with a warning.
        Returns out with each unpacked one replaced by what it became."""
        if any(_ext_of(m) not in _core.ARCHIVE_EXTS for m in members):
            return out
        inner = [os.path.join(target, archive_member_path(m).replace("/", os.sep)) for m in members]
        inner = [p for p in inner if os.path.isfile(p) and not os.path.islink(p)]
        if not inner:
            return out
        j.made = list(j.made) + [p for p in inner if p not in j.made]      # a cancel takes them
        self.save_queue()
        # two that would unpack a file of the same name (each disc's archive holding game.iso): one disc
        # would land on the other, so all stay packed (as a folder of them does, _folder_archives)
        listed, seen = {}, set()
        for p in inner:
            try:
                listed[p] = got = self._list_archive(p)
            except (_core.RommError, NotImplementedError, RuntimeError, OSError, zipfile.BadZipFile, zlib.error, EOFError):
                continue                         # said in its turn below
            if not got or self._accepts(j.system, _ext_of(p)) and not any(_ext_of(m) in _core.DISC_EXTS for m in got):
                continue
            names = {(os.path.dirname(p), _member_key(m)) for m in got}
            if names & seen:
                j.packed_why = _i18n.tr("its archives hold files of the same name, so they stay packed")
                return out
            seen |= names
        for p in inner:
            # the files before it are in place (their marker says so): closing needn't wait for this unpack
            j.moving = False
            try:
                got = listed[p] if p in listed else self._list_archive(p)
                if not got or self._accepts(j.system, _ext_of(p)) \
                        and not any(_ext_of(m) in _core.DISC_EXTS for m in got):
                    continue                     # the emulator opens it as it is
                need = self._archive_bytes(p)
                short = need + (_config.keep_free_bytes(self.cfg) or space_margin(need)) - self._free_bytes(os.path.dirname(p))
                if short > 0:
                    j.packed_why = getattr(j, "packed_why", None) or _i18n.tr("%(file)s stays packed: %(need)s more room is needed to unpack it") % {
                        "file": os.path.basename(p), "need": _core.human_size(short)}
                    continue
                had = len(getattr(j, "wrote", None) or [])
                now, _ = self._unpack_here(j, p, got, inner=True)
                j.made = list(j.made) + list(j.wrote[had:])    # (as its archive was: a cancel takes them)
                self.save_queue()
            except (_core.RommError, NotImplementedError, RuntimeError, OSError, zipfile.BadZipFile, zlib.error,
                    EOFError) as e:
                if isinstance(e, Cancelled):
                    raise
                _core.log("UNPACK %s: %s left as it came: %r" % (j.name, os.path.basename(p), e))
                j.packed_why = getattr(j, "packed_why", None) or _i18n.tr("its archive couldn't be unpacked: %s") % (
                    str(e).rstrip(".") or e.__class__.__name__)
                continue
            if os.path.normpath(p) in {os.path.normpath(o) for o in out}:      # (else it's in a folder out has)
                out = [x for x in out if os.path.normpath(x) != os.path.normpath(p)] + now
        j.moving = True                          # every file is in place: recording it is waited for again
        return out

    def _archive_bytes(self, path):
        """What an archive's files add up to, unpacked (0 when it doesn't say)."""
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return sum(i.file_size for i in z.infolist() if not i.is_dir())
        res = subprocess.run([self._7z(), "l", "-slt", "-ba", path], capture_output=True, text=True, errors="replace").stdout
        return sum(int(l[7:]) for l in res.splitlines() if l.startswith("Size = ") and l[7:].strip().isdigit())

    def _whose(self, j):
        return _Whose(j, self.library.snapshot().get(str((getattr(j, "rom", None) or {}).get("id"))) or {})

    def _ours(self, j, path):
        """path is this job's own (made by it) or the app's download of this game (its record,
        or inside one of its recorded folders)."""
        return self._whose(j).ours(path)

    @staticmethod
    def _folder_lands(folder, detail, files):
        """[(RomM's file, where it goes)] of a folder game."""
        prefix, out = (detail.get("full_path") or "").rstrip("/") + "/", []
        for f in files:
            rel = f.get("full_path", "")
            rel = rel[len(prefix):] if rel.startswith(prefix) else f["file_name"]
            dest = folder
            for p in rel.split("/"):
                if p not in ("", ".", ".."):
                    dest = os.path.join(dest, _core.drive_name(dest, p))
            out.append((f, dest))
        return out

    @staticmethod
    def _same_as(j, f, path):
        """path is there and is RomM's file f, as far as its size and any checksum tell (read once, while it stays as it is)."""
        try:
            st = os.stat(path)
        except OSError:
            return False
        if st.st_size != f.get("file_size_bytes") or not os.path.isfile(path):
            return False
        # (RomM's checksums too: its file may be another by the next try)
        seen, key = j.__dict__.setdefault("_same", {}), (path, f.get("id"), f.get("sha1_hash"), f.get("md5_hash"), f.get("crc_hash"))
        sig = st.st_ino, st.st_mtime_ns
        if key not in seen or seen[key][0] != sig:
            seen[key] = sig, file_hash_ok(path, f, f.get("file_name"))[0] is not False
        return seen[key][1]

    @staticmethod
    def _waits_at(f, dest, whose, taken):
        """Where RomM's file f waits, beside dest, till it takes the place of what's there: a name of the app's own, and
        never one a file it didn't make has (dest + ".tmp" may be the owner's), nor one of taken (the game's own)."""
        n = 0
        while True:
            at = os.path.join(os.path.dirname(dest), "%s%s%s.tmp" % (_core.WAITING, f["id"], "-%d" % n if n else ""))
            if os.path.normpath(at) not in taken and (not os.path.lexists(at) or os.path.normpath(at) in whose.made and _still_made(whose.job, at)):
                return at
            n += 1

    @staticmethod
    def _part_for(j, dest):
        """The partial file of dest in a folder that's the owner's: never another program's of that name."""
        part, n = dest + ".part", 1
        while j.parts is not None and part not in j.parts and os.path.lexists(part):
            part, n = "%s.%d.part" % (dest, n), n + 1
        return part

    def _way_to(self, j, folder, f, dest, whose):
        """What's where RomM's file f of a folder game goes: "" (nothing), "ours" (it may take its place), "same" (it's
        RomM's already) or "theirs": a file of the owner's (their save of a name RomM's copy has now, one the game
        or they changed since), which stays, and the message says so. Refused: one that isn't any more what the user
        confirmed replacing, an archive (it would be unpacked with the game's), a folder, and a link in the way (it would
        land somewhere else)."""
        d = os.path.dirname(dest)
        while d.startswith(folder + os.sep):
            if os.path.islink(d):
                raise _core.RommError(_i18n.tr("%s on the box is a link the app didn't make; not writing through it. "
                                               "Move or remove it, then try again") % os.path.basename(d))
            d = os.path.dirname(d)
        if not os.path.lexists(dest):
            return ""
        if whose.file(dest):
            return "ours"
        if self._same_as(j, f, dest):
            return "same"
        if whose.named_at(dest) or os.path.isdir(dest) or _ext_of(dest) in _core.ARCHIVE_EXTS:
            raise _core.RommError(_i18n.trv(NOT_OVER) % os.path.basename(dest))
        return "theirs"

    def _never_over_theirs(self, j, target, lands=()):
        """The download's file or folder name is taken by something the app didn't download
        for this game (the owner's own zip of it, another game, a copy put there by hand):
        refused, never written over, reused or deleted after unpacking. lands: a folder game's files (_folder_lands)."""
        if not os.path.lexists(target) or self._ours(j, target) or self._half_done(j, target, lands):
            return
        if os.path.isdir(target) and not os.path.islink(target) and not _library.holds_game(target, j.system):
            return            # empty, or only the owner's notes (kept when the game was compressed): files go beside
        raise _core.RommError(_i18n.trv(NOT_OVER) % os.path.basename(os.path.normpath(target)))

    def _half_done(self, j, folder, lands=()):
        """folder is a folder game this job was fetching when it stopped (a pause, a dropped connection), or (lands: where
        its files go) holds the game it's to replace: every game file in it is its own, one the user confirmed replacing
        (as it was then), or RomM's already."""
        d = os.path.normpath(folder)
        if not os.path.islink(d) and os.path.isdir(d) and self._unpack_cut_off(j, d):
            return True
        whose, at = self._whose(j), {os.path.normpath(dest): f for f, dest in lands}
        if os.path.islink(d) or not os.path.isdir(d) or \
                not any(m.startswith(d + os.sep) or lands and m == d for m in (whose.made | whose.named if lands else whose.made)):
            return False
        games = (os.path.normpath(os.path.join(dp, n)) for dp, _, fns in os.walk(d) for n in fns if _library.is_game_name(n, j.system))
        return all(whose.file(q) or q in at and self._same_as(j, at[q], q) for q in games)

    @staticmethod
    def _unpack_cut_off(j, d):
        """A marker says this same RomM game was being unpacked in folder d when it stopped (_unpack_folder)."""
        where, rid = os.path.dirname(d), str((j.rom or {}).get("id"))
        try:
            names = [n for n in os.listdir(where) if n.startswith(_leftovers.MOVE_MARKER)]
        except OSError:
            return False
        got = [_leftovers.read_move_marker(os.path.join(where, n)) for n in names]
        return any(m and m.get("rom") == rid and m["lands"] == d and m["archive"].startswith(d + os.sep) for m in got)

    def _other_game_in(self, j, folder, target, members):
        """A game file in folder (one the app didn't download) that this download
        neither brings nor replaces: another game, which unpacking would mix this
        one in with (and Download again "replace" by unpacking beside). Its name
        relative to folder, else None."""
        d = os.path.normpath(folder)
        for rec in self.library.snapshot().values():
            if any(os.path.normpath(p) == d or os.path.normpath(p).startswith(d + os.sep)
                   for p in rec.get("paths") or []):
                return None                      # the app's own download: its files
        brings = {os.path.normpath(os.path.join(target, archive_member_path(m))).lower() for m in members}
        replaced = {os.path.normpath(p).lower() for p in j.replace or []}
        for dp, dns, fns in os.walk(d):
            dns[:] = [n for n in dns if n.lower() not in _core.MEDIA_DIRS]
            for n in sorted(fns):
                q = os.path.normpath(os.path.join(dp, n))
                if q.lower() not in brings and q.lower() not in replaced and _library.is_game_name(q, j.system):
                    return os.path.relpath(q, d)
        return None

    def _may_unpack_into(self, j, dest):
        """An existing folder/file may receive this download only when it's this
        same RomM game's (re-download, repair), the copy Check games replaces,
        or an empty folder left by an interrupted attempt."""
        d = os.path.normpath(dest)
        if os.path.isdir(d) and not os.path.islink(d) and not os.listdir(d):
            return True
        for old in j.replace or []:
            o = os.path.normpath(old)
            # (only a copy that's there: a missing file Check games named in a folder holding
            # another game never lets this one's files in among that one's)
            if os.path.lexists(o) and (o == d or o.startswith(d + os.sep) or d.startswith(o + os.sep)):
                return True
        return self._ours(j, d)                  # this game's own download, as it wrote it; else not ours

    def _folder_archives(self, j, folder):
        """The fetched archives of a folder game that's nothing else (folder_archives), when they're to be
        unpacked: the system doesn't open them as they are, no converter does, and each holds a game.
        All of them or none. Returns (them, None), or ([], what's in the way) when two would unpack a file of
        the same name (one disc's over another's)."""
        system, out, seen = j.system, [], set()
        wrote = {os.path.normpath(p) for p in getattr(j, "wrote", None) or []}
        for f in folder_archives(j.rom, system):
            path = os.path.join(folder, _core.safe_name(f["file_name"]))
            if not os.path.isfile(path) or self._accepts(system, _ext_of(path)) or os.path.normpath(path) not in wrote \
                    or _convert.conversion_for(system, path, self.cfg, self._accepts) is not None:
                return [], None
            try:
                inside = self._list_archive(path)
            except (zipfile.BadZipFile, zlib.error, EOFError, OSError):
                return [], None
            names = {_member_key(m) for m in inside}
            if not any(_ext_of(m) in _core.DISC_EXTS or self._accepts(system, _ext_of(m)) for m in inside):
                return [], None
            if names & seen:
                return [], _i18n.tr("its archives hold files of the same name, so they stay packed")
            seen |= names
            out.append(path)
        return out, None

    def _unpack_folder(self, j, folder):
        """Unpack a folder game's archives (_folder_archives: one, or one per disc) right where they are;
        each goes once its files are there. One that can't be unpacked stays as it came, as RomM has it:
        returns a warning then."""
        paths, warn = self._folder_archives(j, folder)
        moved = False
        for path in paths:
            j.moving = False                     # the one before is in place (its marker says so)
            left = self._unpack_folder_one(j, folder, path)
            moved, warn = moved or not left, warn or left
        j.moving = moved                         # recording what moved in is waited for
        return warn

    def _unpack_folder_one(self, j, folder, path):
        sysdir, had = os.path.join(_core.ROMS_ROOT, j.system), list(j.made)
        # one cut off while moving its files in is finished by this attempt (leftovers.write_move_marker)
        before = _leftovers.move_markers(sysdir, path, j.rom.get("id"))
        j.move_markers = list(getattr(j, "move_markers", None) or []) + list(before)
        try:
            brings = [os.path.normpath(os.path.join(folder, archive_member_path(m))) for m in self._list_archive(path)]
            # the job's from before the first is moved in: a cancel, or a kill half-way, finds them (never one
            # that was there before)
            j.made = had + [p for p in brings if not os.path.lexists(p) and p.startswith(os.path.normpath(folder) + os.sep)
                            and p not in had]
            self.save_queue()
            self._extract(path, folder, j, lands=folder, keep_lands=True, resumed=bool(before))
        except (_core.RommError, NotImplementedError, RuntimeError, OSError) as e:
            if isinstance(e, Cancelled) or j.moving:
                raise
            _core.log("UNPACK %s: left as it came: %r" % (j.name, e))
            j.made = had
            self.save_queue()
            return _i18n.tr("its archive couldn't be unpacked: %s") % (str(e).rstrip(".") or e.__class__.__name__)
        os.remove(path)
        j.wrote = [p for p in j.wrote if os.path.normpath(p) != os.path.normpath(path)]
        return None

    def _postprocess_folder(self, j, folder):
        j.chd_task = None
        j.after_warn = None
        self._xbox_names(j.system, [folder])
        playable = self._playable_paths(j.system, [folder])
        # the game file at the top of RomM's folder (a PS3 game: "<Game>/<Game>.zip" beside update/ and
        # dlc/) when a converter takes it: ES lists only what it becomes (.ps3), so it isn't "playable"
        try:
            top = sorted(os.path.join(folder, n) for n in os.listdir(folder))
        except OSError:
            top = []
        if j.system in _pkg.PKG_SYSTEMS:         # the game's package, never its update or add-ons beside it
            playable, top = [], self._game_package(j.system, [folder])
        playable += [p for p in top if os.path.isfile(p) and p not in playable
                     and _convert.conversion_for(j.system, p, self.cfg, self._accepts) is not None]
        self._convert(j, j.system, playable, [folder])
        return [folder]

    @staticmethod
    def _game_package(system, roots):
        """[the PS4 package in roots that's the game], [] when there's none (or it can't be told
        which: not_unpacked says why on its row)."""
        try:
            src = _pkg.game_package(roots) if system in _pkg.PKG_SYSTEMS else None
        except _pkg.PkgError as e:
            _core.log("PS4 package in %s: %s" % (roots[0], e))
            src = None
        return [src] if src else []

    def _playable_paths(self, system, roots):
        found = []
        for root in roots:
            if os.path.isfile(root):
                found.append(root)
                continue
            for dp, _, fns in os.walk(root):
                for fn in fns:
                    if self._accepts(system, os.path.splitext(fn)[1]):
                        found.append(os.path.join(dp, fn))
        return found

    def _list_archive(self, path):
        """The archive's file members, either slash a folder separator
        (archive_member_path)."""
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                names = [archive_member_path(i.filename) for i in z.infolist() if not i.is_dir()]
        else:
            if path.lower().endswith(".rar") and os.path.basename(self._7z()) == "7zr":
                # 7zr is 7-Zip's 7z-only build: it lists nothing in a .rar, and "empty" or "damaged"
                # would send it to be downloaded again for nothing
                raise _core.RommError(_i18n.trv(NO_RAR))
            out = subprocess.run([self._7z(), "l", "-slt", "-ba", path],
                                 capture_output=True, text=True).stdout
            names = [archive_member_path(l[7:]) for l in out.splitlines() if l.startswith("Path = ")]
        return [n for n in names if not n.endswith("/")]     # a Windows zipper's "Sub\" folder entry

    def _7z(self):
        for name in ("7zz", "7z", "7zr"):
            p = shutil.which(name)
            if p:
                return p
        for p in ("/userdata/system/7zz", "/usr/bin/7zz", "/usr/bin/7zr"):
            if os.path.exists(p):
                return p
        return "7zr"

    def _extract(self, path, target, j, lands=None, keep_existing=False, keep_lands=False, resumed=False):
        """Unpack the archive into target: into a private folder there first (a
        pause, cancel or kill until then leaves only that folder, swept later),
        then each file moved into place, which nothing interrupts. lands: where
        the game lands, for the move marker (see leftovers.write_move_marker).
        keep_existing: lands holds the owner's files, so no file there is written
        over (refused before any is moved); keep_lands: nor is lands ever deleted
        as an unfinished unpack."""
        _leftovers.sweep_stages(target)        # what an unpack killed half-way here left
        if path.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(path) as z:
                    real = os.path.realpath(target)
                    infos = z.infolist()
                    for info in infos:                     # check every member before writing any
                        dest = os.path.realpath(os.path.join(target, archive_member_path(info.filename)))
                        if archive_member_outside(info.filename) or not dest.startswith(real + os.sep):
                            raise _core.RommError(_i18n.tr("Unsafe path in archive: %s") % info.filename)
                    # unpack into a private folder beside the target and move into place only
                    # once all of it is out: a cancel or a full disk halfway leaves no
                    # half-extracted game, and a copy it replaces (repair) stays whole
                    stage = _leftovers.unpack_stage(target)
                    shutil.rmtree(stage, ignore_errors=True)
                    os.makedirs(stage)
                    try:
                        got = [self._unzip_member(z, info, stage, j) for info in infos]
                        moves = []
                        for p in got:                     # check every destination before replacing any
                            dest = os.path.join(target, os.path.relpath(p, stage))
                            if os.path.isdir(dest) != os.path.isdir(p) and os.path.lexists(dest):
                                raise _core.RommError((_i18n.tr("%s is in the way of the archive's folder") if os.path.isdir(p) else
                                                       _i18n.tr("%s is in the way of the archive's file")) % os.path.relpath(dest, target))
                            if not os.path.isdir(p) and os.path.lexists(dest) and (
                                    keep_existing or not (resumed or self._ours(j, dest))):
                                raise _core.RommError(self._not_over(dest, target))   # never over the owner's
                            moves.append((p, dest))
                        self._move_into_place(j, moves, path, lands, keep=keep_lands)
                    finally:
                        shutil.rmtree(stage, ignore_errors=True)
            except (zipfile.BadZipFile, zlib.error, EOFError) as e:     # a bad CRC, a cut-off stream
                raise DamagedArchive(_i18n.tr("the archive is damaged: %s") % str(e).rstrip(".").lower()) from None
        else:
            for m in self._list_archive(path):        # same zip-slip rule for 7z/rar
                if archive_member_outside(m):     # _postprocess_file names it first (outside_message)
                    raise _core.RommError(_i18n.tr("Unsafe path in archive: %s") % m)
            # 7z restores symlink entries, and would also write a member through a
            # link already on disk. So: unpack into a private folder beside the
            # target, refuse anything that isn't a plain file or folder, and move
            # each file into place only where its real destination stays inside
            # the target (no link along the way, planted earlier or now).
            stage = _leftovers.unpack_stage(target)
            shutil.rmtree(stage, ignore_errors=True)
            os.makedirs(stage)
            try:
                self._run_7z(path, stage, j)
                files = []
                for dp, dns, fns in os.walk(stage):
                    for n in dns + fns:
                        p = os.path.join(dp, n)
                        st = os.lstat(p)
                        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                            raise _core.RommError(_i18n.tr("Unsafe entry in archive (link or special file): %s")
                                                  % os.path.relpath(p, stage))
                        if stat.S_ISREG(st.st_mode):
                            files.append(os.path.relpath(p, stage))
                real = os.path.realpath(target)
                # a member 7z wrote with a backslash in its name goes where the zip
                # path says (Sub\Game.iso: Sub/Game.iso), as from a zip unpacked here
                moves = [(os.path.join(stage, rel), os.path.join(target, archive_member_path(rel).replace("/", os.sep)))
                         for rel in files]
                for src, dest in moves:          # check every destination before writing any
                    rel = os.path.relpath(src, stage)
                    parent = os.path.realpath(os.path.dirname(dest))    # resolves links that exist
                    if (parent != real and not parent.startswith(real + os.sep)) or os.path.islink(dest):
                        raise _core.RommError(_i18n.tr("Unsafe path in archive (through a link): %s") % rel)
                    # never over a file this job (or this game's own download) didn't write: one put
                    # there by hand, a hack under the game's name. A resumed unpack's own half-moved
                    # files are its own (its marker)
                    if os.path.lexists(dest) and (keep_existing or not (resumed or self._ours(j, dest))):
                        raise _core.RommError(self._not_over(dest, target))
                self._move_into_place(j, moves, path, lands, keep=keep_lands)
            finally:
                shutil.rmtree(stage, ignore_errors=True)

    @staticmethod
    def _not_over(dest, target):
        return _i18n.tr("%(file)s is already in %(folder)s and isn't this game's; not unpacking over it") % {
            "file": os.path.relpath(dest, target), "folder": os.path.basename(os.path.normpath(target))}

    @staticmethod
    def _unzip_member(z, info, stage, j):
        """One member into the stage, as ZipFile.extract names it, a chunk at a
        time so a pause or cancel stops it within a second (a disc image is one
        member: minutes). Returns the path written."""
        name = archive_member_path(info.filename)        # a Windows zipper's Sub\Game.iso: Sub/Game.iso
        arc = os.path.splitdrive(name.replace("/", os.sep))[1]
        arc = os.sep.join(x for x in arc.split(os.sep) if x not in ("", os.curdir, os.pardir))
        dest = os.path.normpath(os.path.join(stage, arc))
        if j.cancel.is_set():
            raise Cancelled()
        if info.is_dir() or name.endswith("/"):
            os.makedirs(dest, exist_ok=True)
            return dest
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with z.open(info) as src, open(dest, "wb") as out:
            while True:
                buf = src.read(UNZIP_CHUNK)
                if not buf:
                    break
                out.write(buf)
                if j.cancel.is_set():
                    raise Cancelled()
        return dest

    def _run_7z(self, path, stage, j):
        """7z x into the stage; a pause or cancel stops it (the stage is swept).
        The process is kept on the job (j.proc) so whatever stops the job kills it
        too (_stop_unpacks): this thread may not outlive the process."""
        with _PROC_LOCK:
            if j.cancel.is_set():
                raise Cancelled()
            # its own process group: a 7z that is a wrapper script (or starts
            # helpers) goes whole when it's stopped (_kill_group)
            p = subprocess.Popen([self._7z(), "x", "-y", "-o" + stage, path], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            j.proc = p
        try:
            while True:
                try:
                    rc = p.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if j.cancel.is_set():
                        raise Cancelled() from None
        finally:
            if p.poll() is None:
                _kill_group(p)
                p.wait()
            with _PROC_LOCK:
                j.proc = None
        if j.cancel.is_set():
            raise Cancelled()              # killed by _stop_unpacks: a pause, not a failed unpack
        if rc != 0:
            raise DamagedArchive(_i18n.tr("7z extract failed (rc %d)") % rc)

    def _move_into_place(self, j, moves, archive, lands, keep=False):
        """Move the staged files (src, dest) into place. The last point a pause or
        cancel stops the unpack is before the first one: from there the job is
        "moving" (whatever closes waits for it, see MOVE_WAIT) until _post has
        recorded the game, and a marker beside where it lands lets an attempt
        killed half-way be finished by the next one."""
        if j.cancel.is_set():
            raise Cancelled()
        j.moving = True
        try:
            marker = None
            if lands is not None:
                keep = keep or _leftovers.path_overlaps(lands, [os.path.normpath(p) for p in getattr(j, "replace", None) or []])
                marker = _leftovers.write_move_marker(os.path.dirname(os.path.normpath(lands)), lands, archive,
                                                      j.rom.get("id"), keep=keep)
                j.move_markers = list(getattr(j, "move_markers", None) or []) + [marker]
            for src, dest in moves:
                if os.path.isdir(src):
                    os.makedirs(dest, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.replace(src, dest)
                    j.wrote = list(getattr(j, "wrote", None) or []) + [dest]
            if marker is not None:
                _leftovers.mark_moved(marker)     # whole now: never offered as an unfinished unpack
        finally:
            if lands is None:
                j.moving = False                 # nothing records it after: the caller's own unpack
    def _maybe_chd(self, j, system, playable, roots):
        if system == "xbox":
            for p in playable if _config.config_value(self.cfg, "xbox_bootable") else []:
                if p.lower().endswith(".iso"):
                    try:
                        cut = _discs.make_xiso(p)
                    except (_core.NoSpace, OSError) as e:
                        _core.log("xbox: %s left as a full disc image (%s); rb_chd_plan.py can fix it later"
                            % (os.path.basename(p), e))
                        continue
                    if cut:
                        _core.log("xbox: %s: kept the game partition (xemu can't boot a full disc image), "
                            "-%s" % (os.path.basename(p), _core.human_size(cut)))
        # one conversion per download: CD images before DVD images (PS2), else
        # the system's own converter (rommlib.CONVERTERS decides what applies)
        tasks = _convert.conversion_tasks(system, playable, self.cfg, self._accepts)
        if tasks:
            conv, srcs = tasks[0]
            self._queue_conversion(j, system, conv.mode, srcs, roots)

    def _queue_conversion(self, j, system, mode, srcs, roots):
        os.makedirs(_core.CHD_QUEUE_DIR, exist_ok=True)
        task = {"system": system, "mode": mode, "sources": srcs, "roots": roots,
                "queued": time.time()}
        name = "%d-%d-%s.json" % (int(time.time() * 1000), j.rom.get("id") or 0, re.sub(r"\W+", "_", system))
        _convert.publish_queue_task(task, name)
        j.chd_task = name
        j.chd_mode = mode                    # in memory only: names the format on the Downloads screen

    def _queue_gamelist(self, rom, system, paths, files=None, append=True):
        """Hand gamelist metadata to the launcher's post-exit merge step
        (ES must not be written to while it runs — see rb_finalize.py).
        files: what the download wrote. In a folder holding other files too (a translation,
        another game of the owner's), the entry names its own game file ("game"): ES's
        first sheet in the folder may be the owner's. append=False: only made, for the caller to
        hand over (append_gamelist) once it knows the game's emulator installed nothing. "theirs_media": the media already
        there under the names ES gives this game's (the owner's: a copy of theirs scraped),
        which ES is never sent RomM's over and the app never deletes."""
        entry = _library.gamelist_entry(rom, system, paths, cfg=self.cfg)
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        dirs = [os.path.normpath(p) for p in paths if os.path.isdir(p) and not os.path.islink(p)
                and os.path.splitext(p)[1].lower() not in _library.FOLDER_GAME_EXTS]
        if files and dirs:
            mine = [p for p in paths if os.path.isfile(p)] + [
                f for f in files if any(os.path.normpath(f).startswith(d + os.sep) for d in dirs)]
            own = _library.primary_path(system, mine, self.es)
            if own and own != _library.primary_path(system, paths, self.es):
                entry["game"] = own
        named = list(paths) + [q for q in (entry.get("game"), _library.primary_path(system, paths, self.es)) if q]
        tags = list(dict.fromkeys(list(_library.MADE_MEDIA_TAGS) + list((entry.get("media") or {}).keys())))
        rec = (self.library.snapshot() if self.library is not None else {}).get(str(rom.get("id"))) or {}
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        before = _library.their_media(rec)
        # this game's earlier download by the app: what it had of these names then (but the
        # owner's) is the app's; a record from before this was kept says nothing either way
        stems = {os.path.splitext(os.path.basename(os.path.normpath(q)))[0]
                 for q in list(rec.get("paths") or []) + [meta.get("game")] if isinstance(q, str)}
        theirs = {}
        for tag, fs in _library.es_named_media(sysdir, named, tags).items():
            keep = [f for f in fs if os.path.normpath(f) in before
                    or os.path.basename(f).rsplit("-", 1)[0] not in stems]
            if keep:
                theirs[tag] = keep
        if theirs:
            entry["theirs_media"] = theirs
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        # a 3DS .cia Azahar installed: ES lists the installed game's link, and hides its installer
        launched = _azahar.azahar_launched(files or paths) if system in _convert.Z3DS_SYSTEMS else {}
        if launched:
            entry["game"] = sorted(launched)[0]
        if not append:
            return entry
        _core.append_gamelist(entry)
        if launched:
            _core.append_gamelist({"system": system, "hide": sorted(launched.values())})
        return entry

    def take_in(self, rom, system, files, theirs):
        """A game from elsewhere that's RomM's copy byte for byte counts as downloaded from now on: files (all it's made
        of) go on an install record, as a download's do, and those of them that are RomM's as the app's own
        (theirs: elsewhere.Compared.files; the owner's other files in a game folder stay the owner's). Nothing is
        fetched or moved, and EmulationStation isn't told: what it shows for the game, and any art there, stays the
        owner's. RommError when a file changed since it was compared, or is being converted."""
        self.library._refuse_busy(files)
        wrote = list(theirs)
        if not wrote or not all(os.path.lexists(f) and _library.still_pinned(f, theirs) for f in wrote):
            raise _core.RommError(_i18n.tr("It changed while it was being compared"))
        # (theirs: as they were compared, so one swapped this very moment is never taken for the app's)
        self.library.mark(rom, system, files, meta=self._queue_gamelist(rom, system, files, files=wrote, append=False), files=theirs)
        _core.log("TAKEN IN %s: %s is RomM's copy" % (rom.get("name") or rom.get("fs_name"), files))


def _fold_logs():
    """At exit: every downloader's saved queue left whole (Downloader.fold_log)."""
    for d in list(Downloader.instances):
        try:
            d.fold_log()
        except Exception as e:              # exiting anyway: the log stays, and this release reads it
            _core.log("queue fold at exit: %r" % e)


atexit.register(_fold_logs)


# A bulk download's listing keeps only these of each game (a scraped library's records are
# ~5 KB each; thousands of them held whole cost hundreds of MB): what the queue, its space
# forecast, the disc sets and Activity read before the download fetches the game's own record.
BULK_FIELDS = Downloader.SLIM_KEYS + ("fs_extension", "files", "full_path", "platform_fs_slug",
                                      "platform_display_name", "merged_screenshots", "path_video", "_es_media")
