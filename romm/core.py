"""Paths, platform constants, errors and the small helpers every part uses."""
import contextlib
import ctypes
import errno
import functools
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse

import rommlib

from . import i18n as _i18n


DATA_DIR = os.environ.get("ROMM_BROWSER_DATA", "/userdata/system/romm-browser")
ROMS_ROOT = os.environ.get("ROMM_BROWSER_ROMS", "/userdata/roms")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
STATE_PATH = os.path.join(DATA_DIR, "installed.json")
GAMELIST_QUEUE = os.path.join(DATA_DIR, "gamelist-pending.jsonl")
CHD_QUEUE_DIR = os.path.join(DATA_DIR, "chd-queue")
COVER_CACHE = os.path.join(DATA_DIR, "cache", "covers")
LOG_PATH = os.path.join(DATA_DIR, "romm-browser.log")
QUEUE_PATH = os.path.join(DATA_DIR, "download-queue.json")   # survives exit / reboot
DL_LOCK = os.path.join(DATA_DIR, "downloads.lock")          # held by rb_dl.py
DL_STOP = os.path.join(DATA_DIR, "downloads.stop")          # app asks rb_dl.py to hand over
DL_STATUS = os.path.join(DATA_DIR, "downloads-status.json")


# data-dir files the worker and the app share, resolved at call time (DATA_DIR can be re-pointed)
def tmp_dir():
    return os.path.join(DATA_DIR, "tmp")              # scratch: find_leftovers offers what's left


def chd_lock_path():
    return os.path.join(DATA_DIR, "chd.lock")         # held by rb_chd.py while it works


def chd_current_path():
    return os.path.join(DATA_DIR, "chd-current.json")  # what the worker is converting now


def chd_results_path():
    return os.path.join(DATA_DIR, "chd-results.jsonl")  # finished tasks, for the Conversions screen
USERDATA = os.environ.get("ROMM_BROWSER_USERDATA") or os.path.dirname(ROMS_ROOT.rstrip("/"))
BIOS_DB = os.environ.get("ROMM_BROWSER_BIOS_DB", "/usr/bin/batocera-systems")
SAVES_ROOT = os.environ.get("ROMM_BROWSER_SAVES", "/userdata/saves")
UA = "romm-o-cera/" + rommlib.VERSION

# RomM platform fs_slug -> Batocera roms/<dir>. Anything not listed (or mapped
# to None) is hidden: there is no Batocera system that plays it.
PLATFORM_MAP = {
    "3do": "3do", "3ds": "3ds", "new-nintendo-3ds": "3ds", "64dd": "n64dd",
    "amiga": "amiga500", "amiga-cd32": "amigacd32", "commodore-cdtv": "amigacdtv",
    "arcade": "fbneo", "fba": "fbneo", "mame-advmame": "mame",   # (RomM 5.5 gives arcade sets a platform per emulator)
    "atari2600": "atari2600", "atari5200": "atari5200", "atari7800": "atari7800",
    "atari-jaguar-cd": "jaguarcd", "jaguar": "jaguar", "atari-st": "atarist",
    "lynx": "lynx", "c64": "c64", "colecovision": "colecovision",
    "dreamcast": "dreamcast", "fairchild-channel-f": "channelf", "fds": "fds",
    "fm-towns": "fmtowns", "gamecube": "gamecube", "game-dot-com": "gamecom",
    "gamegear": "gamegear", "g-and-w": "gameandwatch", "gb": "gb", "gba": "gba",
    "gbc": "gbc", "genesis": "megadrive", "intellivision": "intellivision",
    "mastersystem": "mastersystem", "mega-duck-slash-cougar-boy": "megaduck",
    "msx": "msx1", "msx2": "msx2", "n64": "n64", "nds": "nds",
    "neo-geo-cd": "neogeocd", "neo-geo-pocket": "ngp", "neo-geo-pocket-color": "ngpc",
    "nes": "nes", "odyssey-2": "odyssey2", "pc-9800-series": "pc98", "pc-fx": "pcfx",
    "philips-cd-i": "cdi", "pokemon-mini": "pokemini", "ps1": "psx", "ps2": "ps2",
    "ps3": "ps3", "psp": "psp", "psvita": "psvita", "satellaview": "satellaview",
    "saturn": "saturn", "sega32": "sega32x", "segacd": "megacd", "sega-pico": "pico",
    "sg1000": "sg1000", "sharp-x68000": "x68000", "snes": "snes",
    "sufami-turbo": "sufami", "supergrafx": "supergrafx", "supervision": "supervision",
    "triforce": "triforce",
    "turbografx16": "pcengine", "turbografx-cd": "pcenginecd", "vectrex": "vectrex",
    "virtualboy": "virtualboy", "vsmile": "vsmile", "wii": "wii", "wiiu": "wiiu",
    "wonderswan": "wswan", "wonderswan-color": "wswanc", "xbox": "xbox",
    "xbox360": "xbox360", "zxs": "zxspectrum",
    # RomM's own slugs for platforms Batocera names otherwise: a folder named by its slug, or
    # bound to it in RomM's config.yml (platform_system tries the slug when the folder isn't known)
    "acpc": "amstradcpc", "dc": "dreamcast", "tg16": "pcengine", "ngc": "gamecube", "sms": "mastersystem",
    "famicom": "nes", "sfam": "snes", "neogeoaes": "neogeo", "neogeomvs": "neogeo", "segacd32": "sega32x",
    "acorn-archimedes": "archimedes", "acorn-electron": "electron", "amstrad-gx4000": "gx4000",
    "appleii": "apple2", "apple-iigs": "apple2gs", "atari8bit": "atari800", "atari-xegs": "xegs",
    "c-plus-4": "cplus4", "vic-20": "c20", "colecoadam": "adam", "commander-x16": "commanderx16",
    "fm-7": "fm7", "interton-vc-4000": "vc4000", "vc-4000": "vc4000", "msx2plus": "msx2+",
    "msx-turbo": "msxturbor", "oric": "oricatmos", "atmos": "oricatmos", "pc-8800-series": "pc88",
    "rpg-maker": "easyrpg", "sam-coupe": "samcoupe", "super-acan": "supracan", "thomson-mo5": "thomson",
    "thomson-to": "thomson", "ti-994a": "ti99", "ti-99": "ti99", "tic-80": "tic80",
    "trs-80-color-computer": "coco", "tomy-tutor": "tutor", "wasm-4": "wasm4", "pico-8": "pico8",
    "epoch-super-cassette-vision": "scv", "epoch-cassette-vision": "cassettevision",
    "adventure-vision": "advision", "arcadia-2001": "arcadia", "creativision": "crvision",
    "camputers-lynx": "camplynx", "colour-genie": "cgenie", "videopac-g7400": "videopacplus",
    "casio-loopy": "loopy", "casio-pv-1000": "pv1000", "sharp-mz-80k7008001500": "mz700", "pdp-1": "pdp1",
    "super-vision-8000": "sv8000",
    # Batocera 44 systems RomM's slugs for these machines didn't reach
    "win": "windows", "nintendo-dsi": "nds", "amstrad-pcw": "pcw", "trs-80": "trs80", "trs-80-mc-10": "mc10",
    "dragon-32-slash-64": "dragon64", "pc-6001": "pc60", "nec-pc-6000-series": "pc60", "pc-8000": "pc80",
    "c16": "cplus4", "apf": "apfm1000",
    # more of RomM 5.5's slugs with a Batocera system under another name. Arcade: Naomi's GD-ROM games
    # are Naomi sets, ST-V's are MAME's (type-x and teknoparrot have no system: they stay hidden)
    "naomigd": "naomi", "stv": "mame", "advanced-pico-beena": "beena", "casio-pv-2000": "pv2000",
    "epoch-game-pocket-computer": "gamepock", "cpet": "pet", "hartung": "gmaster", "swancrystal": "wswanc",
    "tandy-vis": "vis", "bk-01": "bk", "laser200": "laser310",
}

# Disc images: an archive holding any of these is always extracted, even when
# the system nominally accepts .zip (saturn/pcfx/fmtowns do, but their cores
# want the raw cue/iso).
DISC_EXTS = {".cue", ".gdi", ".iso", ".chd", ".ccd", ".cdi", ".rvz", ".wbfs",
             ".gcm", ".gcz", ".ciso", ".cso", ".pbp", ".m3u", ".toc", ".img",
             ".mdf", ".nrg", ".wua", ".wud", ".wux", ".3ds", ".cia", ".squashfs", ".nsz", ".xcz"}
ARCHIVE_EXTS = {".zip", ".7z", ".rar"}
# Folders in a system folder that hold ES media, never games: scans (audit,
# leftovers, the planner, Space) skip them, and an archive may not unpack onto them.
MEDIA_DIRS = frozenset({"images", "videos", "manuals", "media", "downloaded_images", "downloaded_videos"})
# The subset gamelist media goes into (RomM-o-Cera's own and ES's): the only
# folders rb_finalize deletes an uninstalled game's media from, and all a
# system folder may hold besides gamelist.xml/_info.txt to count as "no games here".
GAMELIST_MEDIA_DIRS = ("images", "videos", "manuals")
# Systems where the zip IS the rom (romset name = zip name) — never extract.
ZIP_NATIVE = {"fbneo", "mame", "neogeo", "gameandwatch"}
# Systems whose extracted cue/gdi (createcd) or iso (createdvd) the background
# worker turns into CHD. PSP: PPSSPP (1.15+) reads CHD; made with 2048-byte
# hunks as PPSSPP recommends. GC/Wii (rvz needs dolphin-tool, not on Batocera),
# PS3, Xbox stay as-is.
# sega32x (32X CD games: PicoDrive) and supergrafx (its CD games: Beetle SuperGrafx): Batocera
# lists .chd for both and their one core reads it. Not fmtowns, vis or macintosh: MAME
# and the standalone emulators there don't all open a bare .chd.
CHD_CD_SYSTEMS = {"psx", "saturn", "dreamcast", "megacd", "pcenginecd", "neogeocd",
                  "3do", "amigacd32", "amigacdtv", "cdi", "pcfx", "sega32x", "supergrafx"}
CHD_DVD_SYSTEMS = {"ps2", "psp"}
# GameCube / Wii images the worker turns into RVZ with dolphin-tool (downloaded
# on demand: Settings, "GameCube and Wii to RVZ").
# Triforce (the GameCube-based arcade board): Batocera runs it in Dolphin and lists .iso and .rvz.
RVZ_SYSTEMS = {"gamecube", "wii", "triforce"}
RVZ_SOURCES = (".iso", ".gcm", ".wbfs", ".ciso", ".gcz")
# Xbox images packed into zstd squashfs (Settings, off by default). Batocera
# mounts a .squashfs at launch and hands xemu the file inside; xz packs ~5%
# smaller but reads ~20x slower (whole 1 MB blocks per read), so zstd.
SQUASH_SYSTEMS = {"xbox"}
SQUASH_ARGS = ("-comp", "zstd", "-b", "1M", "-noappend", "-quiet")
# Redump Xbox images: a DVD-video partition, then the game's own XDVDFS
# partition at one of these offsets (XGD1/2/3). xemu boots only the game
# partition (an "XISO"); a full redump image shows "Please insert an Xbox disc".
XBOX_PARTITIONS = (0x18300000, 0xFD90000, 0x2080000)
XDVDFS_MAGIC = b"MICROSOFT*XBOX*MEDIA"


def stem_of(name):
    """A game file's name without extension. "X.iso.squashfs" -> "X": a disc
    image packed into squashfs keeps its own extension inside the name."""
    base, ext = os.path.splitext(name)
    if ext.lower() == ".squashfs" and os.path.splitext(base)[1].lower() in DISC_EXTS:
        base = os.path.splitext(base)[0]
    return base


def cpu_threads():
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 4


# chdman's FLAC codecs leak memory on some builds (Batocera 43's chdman 0.285):
# DVDs always skip FLAC (rb_chd.DVD_CODECS); a CD's cdfl leak is bounded by the
# disc (~1-1.3 GB), harmless with 4 GB+, too much for a 1-2 GB box. A "4 GB"
# machine reports ~3.7-3.9 GiB (firmware/GPU reservations), hence 3.5 GiB.
LOW_RAM_BYTES = int(3.5 * 2 ** 30)


@functools.lru_cache(maxsize=None)
def total_ram():
    """Installed RAM in bytes (0 if unknown). Read once: it doesn't change while the app runs."""
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def low_ram(total=None):
    t = total_ram() if total is None else total
    return 0 < t < LOW_RAM_BYTES


class queue_lock:
    """Exclusive lock on gamelist-pending.jsonl: every writer appends under
    it and rb_finalize claims the file under it, so no append is lost."""

    def __enter__(self):
        import fcntl
        os.makedirs(DATA_DIR, exist_ok=True)
        self.f = open(GAMELIST_QUEUE + ".lock", "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        self.f.close()


@contextlib.contextmanager
def try_lock(path):
    """Hold path's exclusive flock for the with block, or yield None at once
    when another process holds it: `with try_lock(p) as fd: if fd is None: ...`.
    The file is made if missing and never truncated; not being able to open it
    raises OSError. Leaving the block releases the lock."""
    import fcntl
    fd = os.open(path, os.O_RDONLY | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield None
        else:
            yield fd
    finally:
        os.close(fd)


def append_gamelist(*entries):
    """Queue game-info entries for rb_finalize (whole lines, under the lock)."""
    if not entries:
        return
    data = "".join(json.dumps(e) + "\n" for e in entries)
    with queue_lock():
        with open(GAMELIST_QUEUE, "a") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())


def pending_gamelist_paths(system):
    """Paths of a system's games with game info still waiting for rb_finalize (queued, or
    deferred because ES couldn't take them yet): Fill in game info leaves them be."""
    out = set()
    for p in (GAMELIST_QUEUE, GAMELIST_QUEUE + ".work",       # .work: the batch rb_finalize is applying
              GAMELIST_QUEUE + ".work.done",                  # .done: that batch's result, being settled
              os.path.join(DATA_DIR, "gamelist-deferred.jsonl")):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            continue
        entries = []
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue                        # a torn line: rb_finalize sets it aside
            if isinstance(e, dict) and isinstance(e.get("left"), list):
                entries += e["left"]            # .work.done: {"left": [kept entries], "bad": [...]}
            else:
                entries.append(e)
        for e in entries:
            if isinstance(e, dict) and e.get("system") == system:
                out.update(p for p in (e.get("paths") or []) if isinstance(p, str))
                out.update(v for v in (e.get("rename") or {}).values() if isinstance(v, str))
    return out


LOG_MAX = 10 * 1024 * 1024     # romm-browser.log moves to .1 at this size
LOG_KEEP = 9                   # old logs kept: .1 (newest) ... .9


def log(msg):
    """Append a line to romm-browser.log. The app and every worker write it at
    once: each line is one O_APPEND write, so lines never mix, and the writer
    that takes the file past LOG_MAX rotates it (see _rotate_log)."""
    data = (time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n").encode("utf-8", "backslashreplace")
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        fd = os.open(LOG_PATH, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)
            full = os.fstat(fd).st_size >= LOG_MAX
        finally:
            os.close(fd)
        if full:
            _rotate_log()
    except OSError:
        pass


def _rotate_log():
    """romm-browser.log -> .1 -> .2 ... -> .9 (dropped), under a lock. Whoever
    gets the lock second finds a fresh log and leaves it. A writer still
    holding the old file appends to .1: nothing is lost."""
    import fcntl
    with open(LOG_PATH + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            if os.path.getsize(LOG_PATH) < LOG_MAX:
                return
        except OSError:
            return
        for i in range(LOG_KEEP - 1, 0, -1):
            try:
                os.replace("%s.%d" % (LOG_PATH, i), "%s.%d" % (LOG_PATH, i + 1))
            except FileNotFoundError:
                pass
        os.replace(LOG_PATH, LOG_PATH + ".1")


def sync_file(path):
    """Make a file's data durable (a rename to a new name doesn't flush it on ext4)."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# what a drive that keeps no hard links answers os.link with
_NO_LINKS = (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK, errno.EXDEV)
try:
    _renameat2 = ctypes.CDLL(None, use_errno=True).renameat2      # (Linux: rename, refusing to replace)
except (OSError, AttributeError):
    _renameat2 = None


def new_file(path, data):
    """data written whole (and durable) as path, a file this call makes: FileExistsError when
    something has the name (never written over, a link never followed), and nothing is left of
    a write that failed."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(path)
        raise


def publish_new(tmp, dest):
    """Give the finished file tmp the name dest, only if nothing has it (never over a file),
    and whole or not at all: a file in the owner's folders is never written under its real
    name, where a stop midway would leave part of it to pass for the real thing. "link" or
    "rename" when it has the name (below); False when something was in the way; None when this drive can do neither (the
    caller declines: nothing is written straight to dest). The file stays the one it was.
    How it got the name says what's left under the old one: "link" (tmp is still there too, the
    caller's to remove) or "rename" (tmp is dest now: nothing of the caller's has the old name,
    and whatever takes it afterwards is someone else's)."""
    try:
        os.link(tmp, dest)
        return "link"
    except FileExistsError:
        return False
    except OSError as e:
        if e.errno not in _NO_LINKS:
            raise
    if os.path.lexists(dest):                # (asked of the drive too, below: one that wouldn't refuse is never asked)
        return False
    was = _seen(tmp)
    try:
        if not _rename2(tmp, dest, _RENAME_NOREPLACE):
            return None
    except FileExistsError:
        return False
    # what the drive answered isn't taken for what it did (_seen)
    now = _seen(tmp), _seen(dest)
    if now[0] is None and now[1] and now[1][:2] == was[:2]:
        return "rename"
    if now == (was, None):
        return None
    raise OSError(errno.EIO, "the drive said it renamed a file and didn't", dest)


def _seen(path):
    """What tells the file that has a name now (size, time changed, inode), None when nothing has
    it: looked at before and after a step the drive is asked to take in one go, because a drive
    may answer "done" to a step it took another way (exFAT as Batocera mounts it, exfat-fuse,
    answers so to a swap of two names and writes the one over the other)."""
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return st.st_size, st.st_mtime_ns, st.st_ino


_RENAME_NOREPLACE, _RENAME_EXCHANGE = 1, 2
_NO_RENAME2 = (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP)


def _rename2(a, b, flags):
    """renameat2(a, b, flags): True when done, None when this box or this drive has no such
    rename (nothing changed), OSError (FileExistsError: b is taken, with _RENAME_NOREPLACE)."""
    if _renameat2 is None:
        return None
    if _renameat2(-100, os.fsencode(a), -100, os.fsencode(b), flags) == 0:      # AT_FDCWD
        return True
    err = ctypes.get_errno()
    if err in _NO_RENAME2:
        return None
    raise OSError(err, os.strerror(err), b if err == errno.EEXIST else a)


def take_file(path, aside):
    """Move whatever has the name path out to aside (a fresh name the caller made up, on the
    same drive), in one step and never over a file: for a file in the owner's folders the app
    means to remove or replace. What it is can only be told for sure once it's out of anyone
    else's reach by that name: a check of path followed by a removal by path would take
    whatever another program put there in between. The file stays the one it was (size, inode,
    time). FileNotFoundError: nothing has the name; FileExistsError: aside is taken; OSError
    (EXDEV: aside is on another drive). Where the box has no rename that refuses to replace,
    a plain one to aside, which nothing had a moment before."""
    if _rename2(path, aside, _RENAME_NOREPLACE) is None:
        if os.path.lexists(aside):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), aside)
        os.rename(path, aside)
    if not os.path.lexists(aside):           # (the drive's answer isn't taken for what it did)
        raise OSError(errno.EIO, "the drive said it moved a file and didn't", path)


_NO_EXCHANGE = set()        # drives (st_dev) seen to write one file over the other when asked to swap two


def exchange_files(a, b):
    """Swap the files named a and b in one step (each gets the other's name; neither name is
    ever without a file, and nothing is written over): True, or None when this box or this
    drive can't (nothing changed). FileNotFoundError when either isn't there.

    What the drive answers isn't taken for what it did: both names are looked at before and
    after (_seen). A drive that says "swapped" and has put a over b instead (exfat-fuse does:
    b now is the file a was, the file b was is gone, nothing has the name a) gets "replaced" for
    an answer, and is never asked to swap again while the app runs (None from then on, so the
    caller goes the way of a drive that can't). OSError when the two names hold anything else."""
    dev = os.lstat(b).st_dev
    was = [_seen(a), _seen(b)]
    if dev in _NO_EXCHANGE and None not in was:
        return None
    if not _rename2(a, b, _RENAME_EXCHANGE):
        return None
    now = [_seen(a), _seen(b)]
    if now == [was[1], was[0]]:
        return True
    if now[0] is None and now[1]:
        _NO_EXCHANGE.add(dev)
        log("this drive writes one file over the other when asked to swap two names (%s): not asked again" % b)
        return "replaced"
    if now == was:
        return None
    if None not in now and [n[:2] for n in now] == [was[1][:2], was[0][:2]]:
        return True                          # (a drive that numbers a file anew under its new name)
    raise OSError(errno.EIO, "the drive said it swapped two files and didn't", b)


def _atomic_write(path, write, errors="strict", mode=None, sync=True):
    tmp = "%s.tmp-%d-%d" % (path, os.getpid(), threading.get_ident())
    opener = None if mode is None else (lambda p, flags: os.open(p, flags, mode))
    try:
        with open(tmp, "w", encoding="utf-8", errors=errors, opener=opener) as f:
            write(f)
            if sync:
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path, text, errors="strict", mode=None, sync=True):
    """Replace a text file whole or not at all: write a temp file beside it
    (a unique name), fsync, rename over. A full disk or a kill leaves the old
    file intact. mode: permissions of the new file (e.g. 0o600); sync=False
    for a status file rewritten every few seconds (no fsync)."""
    _atomic_write(path, lambda f: f.write(text), errors, mode, sync)


def atomic_write_json(path, obj, mode=None, sync=True, **dump_kw):
    """atomic_write_text for json.dump(obj, **dump_kw)."""
    _atomic_write(path, lambda f: json.dump(obj, f, **dump_kw), mode=mode, sync=sync)


def queue_changes_path():
    """The saved download queue's change log, beside it (read_queue)."""
    return QUEUE_PATH + ".changes"


def read_queue():
    """The saved download queue ({"held", "jobs", "history"}) as it stands: the whole queue as
    download-queue.json last had it, with the changes logged since (queue_changes_path, one JSON
    line each) played over it in order. A line counts only for the copy whose "gen" it carries:
    one left over from an earlier copy (a crash, or a copy an older release wrote without a log)
    is ignored, and a torn last line (the box died mid-write) ends the replay. OSError when there's
    no saved queue, ValueError when it won't parse; an old saved queue (a bare list) comes back as it is."""
    with open(QUEUE_PATH) as f:
        data = json.load(f)
    gen = data.get("gen") if isinstance(data, dict) else None
    if not gen:
        return data
    try:
        with open(queue_changes_path()) as f:
            lines = f.read().splitlines()
    except OSError:
        return data
    jobs = {}
    for i, e in enumerate(data.get("jobs") or []):
        rid = (e.get("rom") or {}).get("id") if isinstance(e, dict) else None
        jobs[("#", i) if rid is None else rid] = e
    history, held = list(data.get("history") or []), data.get("held")
    for line in lines:
        try:
            c = json.loads(line)
        except ValueError:
            break
        if not isinstance(c, dict) or c.get("g") != gen:
            continue
        if "held" in c:
            held = c["held"]
        for rid in c.get("x") or []:
            jobs.pop(rid, None)
        for e in c.get("j") or []:
            jobs[e["rom"]["id"]] = e
        history.extend(c.get("h") or [])
    keep = data.get("hk") or len(history)
    return dict(data, held=held, jobs=list(jobs.values()), history=history[-keep:])


WORKER_NICE = 10        # background work gives way to ES, the games and the app (chdman: 19)


def spawn_detached(script, python=None):
    """Start one of the app's scripts (rb_chd.py, rb_dl.py, rb_finalize.py)
    in its own session with no stdio, so it outlives its parent. They're
    flock'd: a second one exits at once. Returns False (logged) if it can't.
    It runs at nice WORKER_NICE, and so does all it starts (7z, chdman: +19 caps
    at 19): after you leave, downloads, unpacks, compression and the hand-off to
    ES give way to ES's menus and the games."""
    nice = shutil.which("nice")
    step = WORKER_NICE - os.nice(0)       # (nice adds: a worker starting another keeps it at WORKER_NICE)
    try:
        subprocess.Popen(([nice, "-n", str(step)] if nice and step > 0 else []) +
                         [python or sys.executable, os.path.join(rommlib.APP_DIR, script)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
        return True
    except OSError as e:
        log("spawn %s failed: %r" % (script, e))
        return False


def _keep_unreadable(path):
    """A state file that won't parse is about to be replaced with defaults:
    keep a copy beside it first (once per content), so nothing is lost."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return
    d, base = os.path.split(path)
    for n in os.listdir(d or "."):
        if n.startswith(base + ".bad-"):
            try:
                with open(os.path.join(d, n), "rb") as f:
                    if f.read() == data:
                        return
            except OSError:
                pass
    dest = "%s.bad-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    try:
        with open(dest, "xb") as f:
            f.write(data)
        os.chmod(dest, 0o600)                      # it may hold the token
        log("%s couldn't be read; kept as %s" % (base, os.path.basename(dest)))
    except OSError:
        pass


def num(x, digits=1):
    """A number with `digits` decimals as the language writes it, for the screen: "1.5", "1,5"
    (logs and anything a program reads keep "%.1f")."""
    s = "%.*f" % (digits, x)
    mark = _i18n.trc("decimal mark", ".")   # i18n: the mark between a number's whole part and its decimals: "." or ","
    return s if mark == "." else s.replace(".", mark.replace(_i18n.AUDIT, ""))


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (n, unit)
        n /= 1024
    return ""


NAME_MAX = 255           # bytes in one file name on ext4, btrfs and the other Linux filesystems
NAME_SHORT = 200         # bytes a name too long for that is shortened to (room for ".part", ".iso.squashfs")


def safe_name(name):
    """A server-supplied file name made safe to write in roms/: no path separators, NUL or
    leading dots. A lone surrogate (a broken escape in RomM's JSON: no file name can hold
    one) becomes U+FFFD. A name too long for the drive (NAME_MAX bytes in UTF-8, with the
    ".part" a download adds: a hundred Chinese or Japanese characters are 300 bytes) is
    shortened between characters, keeping its extension and a short hash of the whole name,
    so two long names that start alike stay two files. Every name that could be written
    before comes out as it did."""
    name = name.replace("/", "_").replace("\\", "_").replace("\0", "")
    name = name.strip().lstrip(".")
    try:
        size = len(name.encode("utf-8"))
    except UnicodeEncodeError:
        name = "".join(chr(0xFFFD) if 0xD800 <= ord(ch) <= 0xDFFF else ch for ch in name)
        size = len(name.encode("utf-8"))
    if size + len(".part") > NAME_MAX:
        name = _shortened(name)
    return name or "unnamed"


def _shortened(name):
    """A name over NAME_MAX shortened to NAME_SHORT bytes: its start (whole characters, never
    a letter without its accents), "~" and 8 hex of the whole name's SHA-1, its extension."""
    stem, ext = os.path.splitext(name)
    if len(ext.encode("utf-8")) > 16:                       # not an extension: a dot in a long title
        stem, ext = name, ""
    tag = "~" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    room = NAME_SHORT - len(ext.encode("utf-8")) - len(tag)
    cut = stem.encode("utf-8")[:room].decode("utf-8", "ignore")
    while 0 < len(cut) < len(stem) and unicodedata.category(stem[len(cut)]).startswith("M"):
        cut = cut[:-1]                                      # (a mark after the cut takes its letter along)
    return cut.rstrip(" .") + tag + ext


# Characters exFAT and FAT32 refuse in a file name (Windows' list), and the control characters
_NOT_ON_FAT = re.compile(r'[\x00-\x1f\x7f"*:<>?|\\/]')
_FAT_TYPES = ("vfat", "msdos", "exfat")


def name_key(name):
    """A file name as names are compared: the same name typed on a Mac (letters and accents
    apart, NFD) and elsewhere (NFC), in any case, is one name; so is one with a character
    exFAT can't hold and its stand-in (portable_name)."""
    name = name or ""
    if not name.isascii():
        name = unicodedata.normalize("NFC", name)
    return _NOT_ON_FAT.sub("_", name).lower()


def portable_name(name):
    """name as exFAT and FAT32 can hold it: each character they refuse (: * ? " < > | and
    control characters) as "_", and no dot or space at its end."""
    name = _NOT_ON_FAT.sub("_", name).rstrip(" .")
    return name or "unnamed"


def _mount_of(path):
    """The mount path is on, from the mount table: (its filesystem type, its options, the device
    it's of). None when the table can't be read or names none."""
    try:
        real = os.path.realpath(path)
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    best, got = "", None
    for line in lines:
        left, _, right = line.partition(" - ")
        parts, rest = left.split(), right.split()
        if len(parts) < 6 or len(rest) < 3:
            continue
        mnt = parts[4].replace("\\040", " ")
        if (real == mnt or real.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best):
            best = mnt
            got = rest[0], (parts[5] + "," + rest[2]).split(","), rest[1].replace("\\040", " ")
    return got


def windows_names(path):
    """True when the drive path is on refuses the characters Windows refuses in file names
    (an exFAT or FAT32 drive, or one mounted with windows_names). Read from the mount table."""
    got = _mount_of(path)
    return bool(got) and (got[0] in _FAT_TYPES or "windows_names" in got[1])


WAITING = "romm-new-"       # a new file of a folder game waits under this name till all are in (Downloader._waits_at)


def renumbers_files(path):
    """True when the drive path is on gives a file another inode number over time (seen on
    Batocera 44: after the kernel drops its caches and after every mount), so that a number
    read once tells nothing later: FAT and exFAT by the kernel's drivers, and exFAT by
    exfat-fuse, as Batocera mounts it. That one is "fuseblk" in the mount table, as NTFS by
    ntfs-3g is, whose numbers stay: the two are told apart by the name the drive itself carries
    at its start. False for any other drive, and whenever it can't be told."""
    got = _mount_of(path)
    if not got:
        return False
    kind = got[0]
    if kind in _FAT_TYPES or kind in ("fuse.exfat", "fuseblk.exfat", "fuse.exfat-fuse", "fuseblk.exfat-fuse"):
        return True
    if kind != "fuseblk":
        return False
    try:
        with open(got[2], "rb") as f:
            return f.read(11)[3:] == b"EXFAT   "
    except OSError:
        return False


def write_png(data, dest):
    """Covers come as png or webp; ES and SDL_image both want png/jpg."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        try:
            import io
            from PIL import Image
            img = Image.open(io.BytesIO(data))
            img.save(dest, "PNG")
            return
        except Exception:
            pass
    with open(dest, "wb") as f:
        f.write(data)


# ----------------------------------------------------------------- API

class RommError(Exception):
    """An error with a message for the person (in the language set when it was made). Logic
    reads its attributes, never its text: status, the HTTP status RomM answered with (None when
    it didn't answer with one); unreachable, True when RomM couldn't be reached at all."""
    status = None
    unreachable = False


def http_status(e):
    """The HTTP status a RommError carries; for one made without it (by an older caller), the
    "HTTP nnn" its English text names. None when it names none."""
    st = getattr(e, "status", None)
    if st is None:
        m = re.search(r"\bHTTP (\d{3})\b", str(e))
        st = int(m.group(1)) if m else None
    return st


class AuthRejected(RommError):
    """RomM answered 401/403: the server is there, the token isn't good (or missing)."""


class TlsRejected(RommError):
    """The server's HTTPS certificate failed verification. why: "self-signed",
    "unknown" (an authority this box doesn't trust), "expired", "hostname" or "other"."""

    def __init__(self, msg, why="other"):
        super().__init__(msg)
        self.why = why


def tls_why(exc):
    """What an SSL error says about the certificate, as a TlsRejected.why word
    (only the kind is kept: the error text itself never reaches the screen)."""
    s = str(exc).lower()
    for why, words in (("plain-http", ("wrong version number", "record layer failure", "http request")),
                       ("self-signed", ("self-signed", "self signed")),
                       ("expired", ("expired",)),
                       ("hostname", ("hostname", "doesn't match", "not valid for")),
                       ("unknown", ("unable to get local issuer", "unknown ca", "unable to verify"))):
        if any(w in s for w in words):
            return why
    return "other"


class ConfigUnreadable(RommError):
    """config.json exists but can't be read: it's never saved over (that would
    lose what's in it) until the user fixes it or resets to a clean config."""
SPACE_MARGIN = 2 << 30


def disk_bytes(path=None, default=0):
    """The size of the drive path is on (the roms folder), all of it; default when it can't be read."""
    try:
        st = os.statvfs(path or ROMS_ROOT)
    except OSError:
        return default
    return st.f_blocks * st.f_frsize


def free_bytes(path=None, default=0):
    """Bytes free where path is (the roms folder); default when that can't be read now."""
    try:
        st = os.statvfs(path or ROMS_ROOT)
    except OSError:
        return default
    return st.f_bavail * st.f_frsize


class NoSpace(Exception):
    """A download doesn't fit (with the keep-free reserve): it waits, it doesn't fail."""
    def __init__(self, short):
        super().__init__(_i18n.tr("Waiting for space: free %s more") % human_size(short))
        self.short = short


def _inside(path, root):
    """True if path is strictly inside root (resolving symlinks)."""
    r = os.path.realpath(root)
    p = os.path.realpath(path)
    return p != r and p.startswith(r + os.sep)


def rom_dest(rom, system):
    """Where RomM's file (or folder) for rom goes: roms/<system>/<its fs_name,
    made safe>. None when RomM gave no name, or when that path would leave
    roms/<system> (resolving symlinks)."""
    if not rom.get("fs_name"):
        return None
    sysdir = os.path.join(ROMS_ROOT, system)
    path = os.path.join(sysdir, drive_name(sysdir, rom["fs_name"]))
    return path if _inside(path, sysdir) else None


def drive_name(folder, name):
    """safe_name(name) as it's written in folder: what's there under RomM's own name (or that
    name not shortened, on a drive that held it) stays its name; a new one goes on an exFAT or
    FAT32 drive as it can hold it (portable_name)."""
    safe = safe_name(name)
    plain = name.replace("/", "_").replace("\\", "_").replace("\0", "").strip().lstrip(".")
    if plain != safe and plain and os.path.lexists(os.path.join(folder, plain)):
        return plain                                    # a long name an exFAT drive held
    if portable_name(safe) == safe or os.path.lexists(os.path.join(folder, safe)):
        return safe
    return portable_name(safe) if windows_names(folder if os.path.isdir(folder) else ROMS_ROOT) else safe


def m3u_path(sysdir, base):
    """Where a multi-disc set's playlist goes: <base>.m3u in sysdir, its name as drive_name has it."""
    return os.path.join(sysdir, drive_name(sysdir, safe_name(base) + ".m3u"))


def url_part(name):
    """A file name as a URL path part: in UTF-8, and a lone surrogate (a byte that wasn't
    UTF-8 in the server's own file name) as that byte, else as "?"."""
    try:
        return urllib.parse.quote(name, errors="surrogateescape")
    except UnicodeEncodeError:
        return urllib.parse.quote(name, errors="replace")


def path_size(p):
    if os.path.isfile(p):
        return os.path.getsize(p)
    tot = 0
    for dp, _, fns in os.walk(p):
        for fn in fns:
            try:
                tot += os.path.getsize(os.path.join(dp, fn))
            except OSError:
                pass
    return tot


def freed_size(p):
    """What deleting p gives back: path_size(), but nothing for a file that has another name
    elsewhere (a hard link: a 3DS game's .app is Azahar's own file, and the space goes when
    that one does), alone or in a folder."""
    try:
        st = os.lstat(p)
    except OSError:
        return 0
    if stat.S_ISREG(st.st_mode):
        return st.st_size if st.st_nlink <= 1 else 0
    if not stat.S_ISDIR(st.st_mode):
        return path_size(p)
    tot = 0
    for dp, _, fns in os.walk(p):
        for fn in fns:
            f = os.path.join(dp, fn)
            try:
                st = os.lstat(f)
                if not (stat.S_ISREG(st.st_mode) and st.st_nlink > 1):
                    tot += os.path.getsize(f)
            except OSError:
                pass
    return tot
