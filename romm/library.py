"""installed.json (Library), multi-disc sets and gamelist entries."""
import atexit
import contextlib
import copy
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET

from . import (core as _core, config as _config, discs as _discs, es as _es, convert as _convert, extras as _extras, pkg as _pkg, azahar as _azahar,
               i18n as _i18n)


# Filename tags that mark something other than a finished release. Matched as
# substrings against RomM's tag list, so "Proto 2", "Beta 1", "E3 demo" count.
# Homebrew, Aftermarket, Unlicensed stay visible on purpose.
JUNK_TAG_WORDS = ("proto", "beta", "alpha", "demo", "hack", "pirate", "sample", "kiosk",
                  "debug", "preview", "sampler", "bootleg")


def junk_tags(tags):
    return [t for t in tags if any(w in t.lower() for w in JUNK_TAG_WORDS)
            and "homebrew" not in t.lower()]


# ------------------------------------------------------- what counts as a game file

# Names of something on its way in or out, never a game: a download's .part, a
# converter's output while it's written (.chd.part, .cso-iso.part, .xiso.part,
# .ps3.part, chdman's .tmp.chd), a copy's .partial, an atomic write's X.tmp-<pid>-<tid>,
# an unpack's hidden .rb-extract-* folder (and any other hidden name: ES skips those).
TEMP_SUFFIXES = (".part", ".partial", ".tmp", ".tmp.chd")
_TEMP_RE = re.compile(r"\.tmp-\d+(?:-\d+)?$", re.I)
# Files beside a game that are never the game: saves and states (RetroArch can keep
# them beside the rom), images, videos, manuals, notes and checksums.
NOT_GAME_EXTS = frozenset({
    ".srm", ".sav", ".rtc", ".eep", ".fla", ".sra", ".mpk", ".dsv", ".mcr", ".p2s", ".sstate",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".mp4", ".avi", ".mkv", ".webm", ".pdf", ".cbz",
    ".txt", ".nfo", ".xml", ".md5", ".sfv", ".sha1", ".log", ".cfg", ".ini", ".url", ".bak",
    # patches and cheats RetroArch applies beside a game: the owner's, never the game itself
    ".ips", ".ups", ".bps", ".ppf", ".xdelta", ".aps", ".cht"})
_STATE_RE = re.compile(r"\.state(?:\d+|\.auto)?$", re.I)        # .state, .state1, .state.auto
# folders named like a file ("Game.ps3"): the folder "extensions" ES lists as one game
FOLDER_GAME_EXTS = frozenset({".ps3", ".ps4", _pkg.PKG_FOLDER, ".xbox360", ".wiiu", ".pc", ".psvita", ".daphne", ".scummvm",
                              ".easyrpg"})
# folders the app makes beside a game's entry and fills itself (an Xbox 360 package disc's
# packages, unpacked: pictures and data files of any name): deleted whole with the game
OWN_FOLDER_EXTS = frozenset({".packages"})
# systems whose games are folders of files named anyhow (a PS3 game folder, a port)
FOLDER_GAME_SYSTEMS = {"ps3", "psvita", "xbox360", "wiiu", "switch", "windows", "windows_installers",
                       "steam", "flatpak", "ports", "pygame", "lutris", "epic", "heroic", "vita3k"}


# Systems whose games are folders ES lists only when the folder's name ends in the system's own
# ending (Batocera 44 es_systems.cfg: dos lists .pc/.dos, windows .pc/.wine, scummvm .scummvm,
# easyrpg .easyrpg, ps3 .ps3 for a disc's PS3_GAME folder; a plain folder of files isn't a game there).
# A downloaded folder takes it (Downloader._es_folder_names): the app finds, checks and deletes it under that name.
FOLDER_NAMES = {"dos": ".pc", "windows": ".pc", "scummvm": ".scummvm", "easyrpg": ".easyrpg", "ps3": ".ps3"}


def in_progress_name(name):
    """True for a file or folder name that is still being written or unpacked."""
    low = os.path.basename((name or "").rstrip("/")).lower()
    return low.startswith(".") or low.endswith(TEMP_SUFFIXES) or bool(_TEMP_RE.search(low))


# Systems whose games have an extension NOT_GAME_EXTS holds (PICO-8 and Voxatron carts
# are .p8.png / .vx.png pictures): what they take when ES's own list can't be read.
GAME_EXTS_FALLBACK = {"pico8": frozenset({".p8", ".png"}), "voxatron": frozenset({".vx", ".png"})}
_ES_EXTS = {}          # es_systems.cfg in use -> {system: extensions ES lists}, read once


def platform_system(plat, overrides=None):
    """The roms/<system> a RomM platform's games go to, or None (hidden: no Batocera system
    plays it). By RomM's folder name (fs_slug): Settings' platform_map (None there hides it),
    PLATFORM_MAP, a folder named like one of Batocera's own systems (RomM takes "psx",
    "megadrive", "fbneo"... as they are, so a library copied from a Batocera share keeps
    them); then by RomM's own slug for the platform the same three ways (a folder bound to a
    platform in RomM's config.yml)."""
    fs, slug = plat.get("fs_slug"), plat.get("slug")
    try:
        over = dict(overrides or {})      # (an older config.json may hold a list of pairs)
    except (TypeError, ValueError):
        over = {}
    systems = _es_systems()
    for name in (fs, slug):
        if isinstance(name, str) and name:
            if name in over:
                return over[name] or None
            if name in _core.PLATFORM_MAP:
                return _core.PLATFORM_MAP[name]
            if name in systems:
                return name
    return None


def _es_systems():
    src = os.environ.get("ROMM_BROWSER_ES_SYSTEMS", "")
    if src not in _ES_EXTS:
        _ES_EXTS[src] = _es.load_es_systems()
    return _ES_EXTS[src]


def lists_playlists(system):
    """True unless ES's list for system is known and takes no .m3u."""
    exts = _system_exts(system)
    return exts is None or ".m3u" in exts


def _system_exts(system):
    """The extensions ES lists for a system (lowercased), or None when unknown."""
    if not system:
        return None
    return _es_systems().get(system) or GAME_EXTS_FALLBACK.get(system)


def is_game_name(name, system=None):
    """True when a name in roms/<system> can be (part of) a game: not a file being
    written, a save or state, a media folder or file, or a note. An extension the
    system's ES list takes is always a game's (PICO-8's .p8.png carts are pictures)."""
    if not name or in_progress_name(name):
        return False
    low = os.path.basename(name.rstrip("/")).lower()
    if low in _core.MEDIA_DIRS or _STATE_RE.search(low):
        return False
    ext = os.path.splitext(low)[1]
    if ext not in NOT_GAME_EXTS:
        return True
    exts = _system_exts(system) or ()
    # a cart's double extension: "X.p8.png" is a .p8 game even where ES lists only .p8
    return ext in exts or (low.endswith((".p8.png", ".vx.png")) and os.path.splitext(low[:-4])[1] in exts)


def holds_game(path, system=None):
    """A folder in roms/<system> is (part of) a game only when a game file is in it,
    at any depth outside media folders. One holding only notes, a manual or pictures
    isn't: a game's folder kept for the owner's files once the game was compressed
    to one file beside it, or a folder made by hand. A file: is_game_name."""
    if not os.path.isdir(path):
        return is_game_name(os.path.basename(path), system)
    if _pkg.is_dlc_folder(path, system):
        return False
    try:
        for dp, dns, fns in os.walk(path):
            dns[:] = [d for d in dns if d not in _core.MEDIA_DIRS and not in_progress_name(d)]
            if any(is_game_name(f, system) and not _points_out(os.path.join(dp, f), path) for f in fns):
                return True
    except OSError:
        return True                  # can't tell: as before, the name decides
    return False


SHEET_EXTS = (".cue", ".gdi", ".ccd", ".toc", ".m3u")


def _points_out(p, folder):
    """A playlist in folder whose every entry lies outside it (one compressing left beside
    the game's CHDs, pointing at them): it lists a game elsewhere, it isn't one here."""
    if not p.lower().endswith(".m3u"):
        return False
    try:
        targets = _es.m3u_paths(p)
    except OSError:
        return False
    root = os.path.normpath(folder) + os.sep
    return bool(targets) and not any(os.path.normpath(q).startswith(root) for q in targets)


def named_game(path, system=None):
    """A folder found by its name (not one the app downloaded) is that game only when a
    game file in it carries its name too: "Lorem (USA)/Lorem (USA).cue", "... (Track 2).bin",
    "... (Disc 2).chd". Anything else in a folder named like a RomM game (another game's
    MyGame.chd, a cheat, a patch, a soundtrack, a save) is the owner's: the folder is never
    counted, checked, compared, replaced or deleted as RomM's game. A playlist pointing out of
    the folder doesn't count. A folder game ("Game.ps3", a PS3 or Wii U system's folder):
    holds_game. A file: is_game_name."""
    if not os.path.isdir(path) or os.path.splitext(os.path.normpath(path))[1].lower() in FOLDER_GAME_EXTS \
            or system in FOLDER_GAME_SYSTEMS:
        return holds_game(path, system)
    stem = os.path.basename(os.path.normpath(path)).lower()
    try:
        for dp, dns, fns in os.walk(path):
            dns[:] = [d for d in dns if d not in _core.MEDIA_DIRS and not in_progress_name(d)]
            for f in fns:
                if _same_game_name(f, stem) and is_game_name(f, system) \
                        and not _points_out(os.path.join(dp, f), path):
                    return True
    except OSError:
        return True                  # can't tell: as before, the name decides
    return False


def remove_game_path(p, system=None):
    """Delete one path of a game. A file (or a link) goes; a folder ES lists as one
    game ("Game.ps3", FOLDER_GAME_EXTS) goes whole, and so does one the app filled
    itself ("Game.packages", OWN_FOLDER_EXTS). A plain folder ("Game/", a disc's
    cue and tracks) loses only its game files (is_game_name): the owner's notes,
    manuals, pictures and saves in it stay, and so does the folder then (an emptied
    one, and its emptied sub folders, go). Returns (bytes freed, files kept). A file
    that won't go doesn't stop the rest; the first error is raised after."""
    if os.path.islink(p) or not os.path.isdir(p):
        size = _core.path_size(p) if not os.path.islink(p) else 0
        if os.path.lexists(p):
            os.remove(p)
        return size, []
    if os.path.splitext(os.path.normpath(p))[1].lower() in FOLDER_GAME_EXTS | OWN_FOLDER_EXTS \
            or _pkg.is_pkg_dlc(p):
        size = _core.path_size(p)
        shutil.rmtree(p)
        return size, []
    freed, kept, err = 0, [], None
    for dp, dns, fns in os.walk(p, topdown=False):
        for n in fns:
            f = os.path.join(dp, n)
            if not is_game_name(n, system):
                kept.append(f)
                continue
            try:
                size = os.path.getsize(f) if not os.path.islink(f) else 0
                os.remove(f)
                freed += size
            except OSError as e:
                err = err or e
        for n in dns:
            d = os.path.join(dp, n)
            try:
                if os.path.islink(d):
                    os.remove(d)
                elif not os.listdir(d):
                    os.rmdir(d)
            except OSError:
                pass
    try:
        if not os.listdir(p):
            os.rmdir(p)
    except OSError:
        pass
    if err is not None:
        raise err
    return freed, kept


_PART_OF_GAME = re.compile(r"^(?:\s*\((?:disc|disk|cd|track)\s*\d+\))?$", re.I)


def _same_game_name(name, stem):
    """name (a file in a folder named stem) is that game's own: the folder's name exactly, or
    with a disc or track number ("Game (Disc 2).cue", "Game (Track 03).bin"). "Game [T-En].cue",
    "Game (Rev 1).cue", "Game (Hack).bin" are other releases or the owner's own: not taken."""
    low = os.path.splitext(name.lower())[0]
    return low.startswith(stem) and bool(_PART_OF_GAME.match(low[len(stem):]))


def _sheet_refs(sysdir):
    """{file: the sheets and playlists in sysdir that name it} (normalised paths)."""
    shared = {}
    for dp, dns, fns in os.walk(sysdir):
        dns[:] = [d for d in dns if d not in _core.MEDIA_DIRS]
        for n in fns:
            q = os.path.join(dp, n)
            low = n.lower()
            try:
                refs = _es.m3u_paths(q) if low.endswith(".m3u") else \
                    _discs.sheet_sources(q) if low.endswith((".cue", ".gdi")) else ()
            except OSError:
                refs = ()
            for r in refs:
                shared.setdefault(os.path.normpath(r), set()).add(os.path.normpath(q))
    return shared


def their_files(paths, system, owned=(), refs=None, discs=False):
    """The exact files of a game put on the box another way, for a confirm to list and an
    explicit delete or replace to take: a file, and the tracks its .cue/.gdi names; a playlist
    alone (never the discs it lists: those are games or files of their own); in a plain folder
    the files named like it and the tracks their sheets name; a folder game ("Game.ps3") whole.
    Never a file one of the app's own games holds (owned: normalised, as Library.owned() gives
    them), nor anything else in a folder (notes, saves, patches, cheats, another game).
    Normalised paths, inside roms/<system>. refs: a dict kept across the calls of one listing or
    confirm, so many games read roms/<system>'s sheets and playlists once, not once each. discs: a
    playlist takes the discs it lists too, but for one another playlist or sheet names (Games from
    elsewhere: the game is all of it, and what deletes or replaces it names every file)."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    if not isinstance(owned, (set, frozenset)):
        owned = {os.path.normpath(o) for o in owned}
    out = []

    def add(q):
        q = os.path.normpath(q)
        if q not in out and q not in owned and os.path.lexists(q) and _core._inside(q, sysdir):
            out.append(q)

    shared = None

    def others_use(t, sheet):
        """t is named by a sheet or playlist in roms/<system> other than sheet: another game's."""
        nonlocal shared
        if shared is None:
            shared = refs.get(system) if refs is not None else None
            if shared is None:
                shared = _sheet_refs(sysdir)
                if refs is not None:
                    refs[system] = shared
        return bool(shared.get(os.path.normpath(t), set()) - {os.path.normpath(sheet or "")})

    def _users_of(t):
        return shared.get(os.path.normpath(t), set()) if shared is not None else set()

    def with_tracks(f, root):
        add(f)
        if f.lower().endswith((".cue", ".gdi")) and os.path.isfile(f):
            for t in _discs.sheet_sources(f):
                if os.path.normpath(t).startswith(os.path.normpath(root) + os.sep):
                    add(t)
    for p in paths:
        p = os.path.normpath(_pkg.pkg_folder_of(p))
        if os.path.isdir(p) and not os.path.islink(p):
            if os.path.splitext(p)[1].lower() in FOLDER_GAME_EXTS or system in FOLDER_GAME_SYSTEMS:
                add(p)
                continue
            stem = os.path.basename(p).lower()
            for dp, dns, fns in os.walk(p):
                dns[:] = [d for d in dns if d not in _core.MEDIA_DIRS]
                for n in sorted(fns):
                    f = os.path.join(dp, n)
                    if _same_game_name(n, stem) and is_game_name(n, system) and not _points_out(f, p):
                        with_tracks(f, p)
        elif p.lower().endswith(".m3u"):
            add(p)
            for q in _es.m3u_paths(p) if discs and os.path.isfile(p) else ():
                if not others_use(q, p):
                    with_tracks(q, os.path.dirname(q))
        else:
            with_tracks(p, os.path.dirname(p))
    # a file a sheet or playlist outside this game names (another game's track, the owner's own
    # mix of discs) is that one's too: never taken with this game, however it was found
    mine = set(out)
    out[:] = [q for q in out if q.lower().endswith((".cue", ".gdi", ".m3u")) or not (
        others_use(q, None) and _users_of(q) - mine)]
    for q in list(out):              # the "._" file a Mac copy leaves beside each one is its, and goes with it
        mac = os.path.join(os.path.dirname(q), "._" + os.path.basename(q))
        if apple_double(mac):
            add(mac)
    return out


def apple_double(p):
    """p is a macOS "._" file (AppleDouble: what a Mac writes beside a file it copies to a share
    that can't keep its extra info), by its first bytes, not only its name."""
    try:
        if not stat.S_ISREG(os.lstat(p).st_mode):
            return False
        with open(p, "rb") as f:
            return f.read(4) == b"\x00\x05\x16\x07"
    except OSError:
        return False


def pin_files(files):
    """{path: file_sig} of files as they are now (a confirm opening): what it names."""
    out = {}
    for f in files:
        try:
            out[os.path.normpath(f)] = file_sig(f)
        except OSError:
            out[os.path.normpath(f)] = None
    return out


def still_pinned(f, pins):
    """f is still the file pins recorded (pin_files), or pins doesn't name it. (On a drive that numbers its files anew
    over time a file by its size and time, a folder by being one: a long download would never find what it was to replace.)"""
    want = pins.get(os.path.normpath(f), "unpinned")
    if want == "unpinned":
        return True
    try:
        return want is not None and (same_patch_file(f, want) or (
            list(want)[::2] == [None, None] == file_sig(f)[::2] and _core.renumbers_files(os.path.dirname(f))))
    except (OSError, TypeError):
        return False


def remove_their_files(files, system):
    """Delete exactly files (their_files, as a confirm listed them), then the folders that leaves
    empty inside roms/<system>. Returns (deleted, bytes freed, [(path, error)])."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    gone, failed, freed = [], [], 0
    for f in files:
        if not _core._inside(f, sysdir) or not os.path.lexists(f):
            continue
        try:
            size = _core.path_size(f)
            if os.path.isdir(f) and not os.path.islink(f):
                shutil.rmtree(f)
            else:
                os.remove(f)
            gone.append(f)
            freed += size
        except OSError as e:
            failed.append((f, e))
    for d in sorted({os.path.dirname(f) for f in gone}, key=len, reverse=True):
        try:
            while _core._inside(d, sysdir) and os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)
        except OSError:
            pass
    return gone, freed, failed


def remove_owned_in(folder, owned):
    """Delete the files in folder that owned (normalised paths) names, then the sub folders and
    the folder that leaves empty. Everything else in it stays. Returns bytes freed."""
    freed, err = 0, None
    for dp, dns, fns in os.walk(folder, topdown=False):
        for n in fns:
            f = os.path.join(dp, n)
            if os.path.normpath(f) not in owned:
                continue
            try:
                size = os.path.getsize(f) if not os.path.islink(f) else 0
                os.remove(f)
                freed += size
            except OSError as e:
                err = err or e
        for n in dns:
            try:
                os.rmdir(os.path.join(dp, n))      # only succeeds when empty
            except OSError:
                pass
    try:
        os.rmdir(folder)
    except OSError:
        pass
    if err is not None:
        raise err
    return freed


def _is_dir(entry):
    try:
        return entry.is_dir()
    except OSError:
        return False


# ------------------------------------------------------- installed tracking

STAMP_KEYS = (("fs_size_bytes", "size"), ("sha1_hash", "sha1"), ("md5_hash", "md5"), ("crc_hash", "crc"))


def romm_stamp(rom):
    """What RomM said about the game's file when it was installed (size and
    hashes), kept on its record so Compare can tell RomM's copy changed since."""
    return {k: rom[f] for f, k in STAMP_KEYS if rom.get(f)}


class LibraryUnreadable(_core.RommError):
    """installed.json is there but can't be read now (or is damaged and couldn't be
    copied aside): it's never written over (that would lose every record in it).
    From a delete, paths and freed say what went before that was found."""
    paths, freed, failed = (), 0, ()


def file_sig(p):
    """What tells the file the app wrote from another put at the same path later: [size, inode,
    mtime in ns] (a folder: [None, inode, None]; an inode number can be reused, the three
    together hardly)."""
    st = os.lstat(p)
    folder = os.path.isdir(p) and not os.path.islink(p)
    return [None if folder else st.st_size, st.st_ino, None if folder else st.st_mtime_ns]


def owned_files(rec):
    """The paths of a record that are still the files the app wrote (their size and inode as
    it recorded them), normalised; None for a record from before files were recorded (its
    paths are taken as the app's, as then)."""
    files = rec.get("files") if isinstance(rec, dict) else None
    if not isinstance(files, dict):
        return None
    out = set()
    for p, sig in files.items():
        try:
            # the same file: its inode (reused at once on ext4 by a file put in its place), size and
            # modification time. Damage in place (bit rot) keeps all three; a copy put there, or the
            # file cut short or rewritten by something else, doesn't: it's no longer the app's to touch
            if file_sig(p) == list(sig):
                out.add(os.path.normpath(p))
        except (OSError, TypeError, IndexError):
            pass
    return out


class OwnedIndex:
    """Library.owned(near=…) and Library.owned_with() for the many files of one plan (a bulk
    delete's confirmation): the records are read once and each record's files are looked at once,
    where asking the Library for every file reads all the records again each time (thousands of
    files against thousands of records took most of a minute). Its answers are the Library's own
    for records and files that don't change meanwhile; a delete still asks the Library itself."""

    def __init__(self, records):
        self._recs = [r for r in records if isinstance(r, dict)]
        self._exact, self._inside = {}, {}      # {a record's path or file: its records}; {a folder holding one: …}
        self._files, self._chains = {}, {}      # {record: owned_files()}; {folder: the folders holding it}
        for i, r in enumerate(self._recs):
            files = r.get("files")
            for c in list(r.get("paths") or []) + (list(files) if isinstance(files, dict) else []):
                c = os.path.normpath(c) if isinstance(c, str) else ""
                if not c:
                    continue
                self._exact.setdefault(c, set()).add(i)
                k = c.find(os.sep)
                while k >= 0:                   # every q that c.startswith(q + os.sep)
                    self._inside.setdefault(c[:k], set()).add(i)
                    k = c.find(os.sep, k + 1)

    def _ups(self, q):
        d = os.path.dirname(q)
        got = self._chains.get(d)
        if got is None:
            got, e = [], d
            while e != os.path.dirname(e):
                got.append(e)
                e = os.path.dirname(e)
            self._chains[d] = got
        return got

    def _owned_files(self, i):
        if i not in self._files:
            self._files[i] = owned_files(self._recs[i])
        return self._files[i]

    def near(self, paths):
        """Library.owned(near=paths)."""
        hit = set()
        for q in {os.path.normpath(p) for p in paths}:
            hit |= self._exact.get(q, set())
            hit |= self._inside.get(q, set())
            for d in self._ups(q):
                hit |= self._exact.get(d, set())
        out = set()
        for i in hit:
            of = self._owned_files(i)
            out |= of if of is not None else {os.path.normpath(q) for q in self._recs[i].get("paths") or []}
        return out

    def owned_with(self, path):
        """Library.owned_with(path)."""
        q, out = os.path.normpath(path), set()
        for i in self._exact.get(q, ()):
            of = self._owned_files(i)
            if of and q in of:
                out |= of
        return out


def same_patch_file(p, sig):
    """The file at p is the one sig tells (what file_sig told of it once it was written whole),
    for the patches the app puts beside games (romm/patches.py) and what a confirm named (still_pinned): the one
    rule every test of a patch as the app's own goes by, the file beside the game, the one its
    bytes were staged in and one moved aside alike. Its size, inode and modification time, as for
    a game's files; on a drive that numbers its files anew over time (core.renumbers_files: FAT
    and exFAT, where the number read after a restart is another, and another file may have the
    old one) its size and modification time alone, which read the same there before and after a
    restart. OSError when nothing is at p."""
    now = file_sig(p)
    try:
        sig = list(sig)
    except TypeError:
        return False
    if now == sig:
        return True
    return len(sig) == 3 and None not in now and type(sig[0]) is int and type(sig[2]) is int \
        and now[0] == sig[0] and now[2] == sig[2] and _core.renumbers_files(os.path.dirname(p))


def patch_stage_dir():
    """The app's own folder a patch's bytes are written in before the file gets its game's name
    (romm/patches.py): in the app's data, so on a box that keeps its games on the same drive
    nothing unfinished is ever in the owner's folders."""
    return os.path.join(_core.DATA_DIR, "patch-stage")


def noted_file(rec, note, key="path"):
    """The file a record's patch note (its "patch", or that note's "next": a change under way)
    names under key ("path": beside the game; "staged": where its bytes were written first),
    while it's still the file the app wrote: what file_sig told of it once it was written whole,
    which a file keeps when it's given another name. Its path, normalised; None when there's
    none or another file is there now (never the app's to touch), or it's nowhere the app puts
    one (a system's folder; staged: there or the app's own patch_stage_dir)."""
    try:
        p = os.path.normpath(note[key])
        if not same_patch_file(p, note["sig"]):
            return None
    except (OSError, TypeError, KeyError, ValueError):
        return None
    system = rec.get("system") if isinstance(rec, dict) else None
    if system and isinstance(system, str) and _core._inside(p, os.path.join(_core.ROMS_ROOT, system)):
        return p
    return p if key == "staged" and _core._inside(p, patch_stage_dir()) else None


def _patch_notes(rec):
    note = rec.get("patch") if isinstance(rec, dict) else None
    nxt = note.get("next") if isinstance(note, dict) else None
    return [n for n in (nxt, note) if isinstance(n, dict)]


def own_patch(rec):
    """The patch the app put beside a game (romm/patches.py: the record's "patch"), while it's
    still the file it wrote: its path, normalised. None when there's none or it's another file
    now (the owner's: never the app's to touch). (Of a change a stop cut short, the new one once
    it has the game's name.)"""
    return next((p for p in (noted_file(rec, n) for n in _patch_notes(rec)) if p), None)


def _patch_files(rec):
    out = []
    for n in _patch_notes(rec):
        out += [(p, n["sig"]) for p in (noted_file(rec, n, "path"), noted_file(rec, n, "staged"))
                if p and p not in [q for q, _sig in out]]
    return out


def patch_files(rec):
    """Every file a record's patch note says is the app's and that still is (noted_file): the
    patch beside the game, and what a change cut short left (the one it was putting on, the
    file its bytes were staged in). All of them go with the game."""
    return [p for p, _sig in _patch_files(rec)]


def stage_folders(path):
    """Where the app may keep a file that is, or is to be, path for a moment, best first: its
    own patch_stage_dir when that's on the drive path is on (a file moves between the two as
    the file it is), then path's own folder."""
    folder, own = os.path.dirname(path), patch_stage_dir()
    out = [folder]
    with contextlib.suppress(OSError):
        os.makedirs(own, exist_ok=True)
        if os.stat(own).st_dev == os.stat(folder).st_dev:
            out.insert(0, own)
    return out


def put_back(aside, path):
    """Give a file take_own() moved out its name back, never over a file (core.publish_new).
    FileExistsError when something took the name meanwhile: the file then stays as aside, a
    hidden name no record notes (it's not the app's to remove, and nothing is written over)."""
    how = _core.publish_new(aside, path)
    if how is None and not os.path.lexists(path):
        # (a drive with neither a hard link nor a rename that refuses to replace: the name was
        # this file's a moment ago and nothing has it)
        os.rename(aside, path)
        how = "rename"
    if not how:
        _core.log("%s: something else has the name now, what was there is kept as %s" % (path, aside))
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), path)
    if how == "link":
        with contextlib.suppress(OSError):
            os.remove(aside)


def take_own(path, sig):
    """Move the file named path out of the owner's reach by that name, if it's the file the app
    wrote (sig: what file_sig told of it then): the name it has now (hidden, in stage_folders),
    or None when nothing has the name or what has it is another file (never the app's to touch:
    it has its name back). Taken first and told after (core.take_file): a file another program
    puts at path at any moment is never removed, at worst moved out and back. OSError when it
    can't be moved, or (FileExistsError) what was moved out isn't the app's and its name was
    taken meanwhile (put_back)."""
    for folder in stage_folders(path):
        aside = os.path.join(folder, ".romm-patch-took-%s.tmp" % os.urandom(8).hex())
        try:
            _core.take_file(path, aside)
            break
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno != errno.EXDEV or folder == os.path.dirname(path):
                raise
    try:
        mine = same_patch_file(aside, sig)
    except OSError:
        mine = False
    if mine:
        return aside
    put_back(aside, path)
    return None


def remove_own(path, sig):
    """Delete the file named path if it's the file the app wrote (take_own: moved out first,
    told after, so never a file another program put there meanwhile). What os.lstat told of it
    when it went, or None when it wasn't the app's (it stays) or wasn't there. OSError when it
    won't go (it has its name back)."""
    aside = take_own(path, sig)
    if not aside:
        return None
    try:
        st = os.lstat(aside)
        os.remove(aside)
    except OSError:
        put_back(aside, path)
        raise
    return st


def _take_own_patch(rec, failed=None):
    """Delete what the app put beside a record's game as its patch (patch_files: only while each
    is still the file it wrote, remove_own; the owner's own, or one they changed, stays), then
    the folders inside roms/<system> that leaves empty. Bytes freed; one that won't go joins
    failed as (its path, the error), and stays the app's by its note."""
    sysdir = os.path.join(_core.ROMS_ROOT, str(rec.get("system") or "\0"))
    freed = 0
    for patch, sig in _patch_files(rec):
        try:
            st = remove_own(patch, sig)
        except OSError as e:
            _core.log("patch %s stays (%r)" % (patch, e))
            if failed is not None:
                failed.append((patch, e))
            continue
        if st is None:
            continue                         # (another file by now: the owner's)
        _core.log("patch %s went with its game" % patch)
        freed += st.st_size if st.st_nlink == 1 else 0
        d = os.path.dirname(patch)
        with contextlib.suppress(OSError):
            while _core._inside(d, sysdir) and not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)
    return freed


class NotDownloadedHere(_core.RommError):
    """A game found on the box by its name, not downloaded by the app: never deleted,
    replaced or overwritten by it (it may be another game, a hack, the owner's own copy)."""


# the game's name, then why it's left as it is (raised as trv(NOT_OURS) % name)
NOT_OURS = _i18n.N_("%s wasn't downloaded by RomM-o-Cera, or was changed since, so it doesn't delete it: delete it "
                    "from EmulationStation or a file manager if you're sure")


class GameBusy(_core.RommError):
    """The game can't be deleted now (its conversion is queued or running, or a game is being played)."""


def not_while_playing():
    """Refuse (GameBusy) while EmulationStation runs a game: its emulator may have the very files
    open, or hold what was installed into it. The app itself counts as no game; ES not answering
    doesn't refuse."""
    if _es.es_running_game():
        raise GameBusy(_i18n.tr("A game is running: try again once it's closed"))


class UninstallIncomplete(_es.DeleteIncomplete):
    """Some of a game's files couldn't be deleted; the rest are gone. paths: what
    went, freed: bytes freed, failed: [(path, error)]. (Deleting a game ES lists
    raises its base, es.DeleteIncomplete.)"""


def _file_sig(st):
    """What tells one version of a file from the next: a second write within the
    same timestamp tick still changes the size or (an atomic replace) the inode."""
    return st.st_mtime_ns, st.st_size, st.st_ino


def _clean_records(data, dropped=None):
    """installed.json's records with odd types made safe to read: records that
    aren't objects dropped (their ids added to dropped, when given), "paths" a list
    of strings, "group" an object or gone."""
    out = {}
    for rid, rec in data.items():
        if not isinstance(rec, dict):
            if dropped is not None:
                dropped.append(str(rid))
            continue
        ps = rec.get("paths")
        rec["paths"] = [p for p in ps if isinstance(p, str) and p] if isinstance(ps, list) else []
        if "group" in rec and not isinstance(rec["group"], dict):
            del rec["group"]
        out[str(rid)] = rec
    return out


def _read_records(path, digest=None):
    """(records, signature) of an installed.json; OSError or ValueError when it
    can't be read or isn't a JSON object. Records that cleaning has to drop (JSON
    that parses but holds the wrong types) are logged, and the file is kept as
    <name>.bad-<when> first (once per content), as a damaged one is: a write
    from the cleaned records would otherwise lose them without a trace.
    digest: a list the sha1 of the bytes read is put in."""
    with open(path, "rb") as f:
        sig = _file_sig(os.fstat(f.fileno()))
        raw = f.read()
    if digest is not None:
        digest.append(hashlib.sha1(raw).hexdigest())
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    dropped = []
    recs = _clean_records(data, dropped)
    if dropped and path == _core.STATE_PATH:
        _core.log("%s: %d records dropped for not being objects: %s" % (
            os.path.basename(path), len(dropped), ", ".join(dropped[:20])))
        _core._keep_unreadable(path)
    return recs, sig


def _backup_path():
    return _core.STATE_PATH + ".bak"


def _read_backup(with_log=True):
    """The records of installed.json.bak (installed.json as it was after its last
    whole write), or None. with_log: the changes logged since played over it, when
    it is a copy of the installed.json they were logged against (_log_header's sha)."""
    try:
        recs = _read_records(_backup_path())[0]
    except (OSError, ValueError):
        return None
    if with_log and _backup_has_log():
        _replay(recs, 0)
    return recs


def _backup_has_log():
    """installed.json.bak is the very copy the change log was started against."""
    h = _log_header()
    if not (h and h.get("sha")):
        return False
    try:
        return _sha(_backup_path()) == h["sha"]
    except OSError:
        return False


# ---------------------------------------------- installed.json's change log
# installed.json stays one whole JSON object, as every release reads it. What changed since it
# was last written whole goes in installed.json.changes: a first line naming that copy by its
# bytes' hash ({"sha"}), then a line per change, {"set": {id: record}, "del": [id]}. A copy
# written with other contents by anything else (an older release, a hand) has another hash, and
# the log is ignored. The log is folded into a whole installed.json once it's as
# big as installed.json, as a process that logged changes exits, and before a rollback, so a
# release from before the log finds every record. (A rewrite per installed game made a
# 4,000-game download write ~14 GB.)
LOG_MIN = 256 << 10
_LOGGED = set()          # the installed.json paths this process logged changes to: folded at exit


def _changes_path():
    return _core.STATE_PATH + ".changes"


def _log_size():
    try:
        return os.path.getsize(_changes_path())
    except OSError:
        return 0


def _sha(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _fp(rec):
    """A record's fingerprint: what tells a changed record from the one written."""
    return hashlib.blake2b(json.dumps(rec, sort_keys=True).encode(), digest_size=16).digest()


def _log_header():
    """The change log's first line ({"sha", "len": its own length}), or None."""
    try:
        with open(_changes_path(), "rb") as f:
            first = f.readline()
    except OSError:
        return None
    try:
        h = json.loads(first)
    except ValueError:
        return None
    if not (isinstance(h, dict) and isinstance(h.get("sha"), str) and first.endswith(b"\n")):
        return None
    return dict(h, len=len(first))


def _replay(recs, start, fps=None):
    """Play the log's whole lines from byte offset start over recs (fps: their fingerprints,
    kept up). A line that won't parse (the box died writing it) is skipped. Returns the
    offset after the last whole line."""
    try:
        with open(_changes_path(), "rb") as f:
            f.seek(start)
            data = f.read()
    except OSError:
        return start
    end = data.rfind(b"\n") + 1
    for line in data[:end].splitlines():
        try:
            c = json.loads(line)
        except ValueError:
            continue
        if not isinstance(c, dict):
            continue
        for rid in c.get("del") or []:
            recs.pop(str(rid), None)
            if fps is not None:
                fps.pop(str(rid), None)
        if isinstance(c.get("set"), dict):
            for rid, rec in _clean_records(c["set"]).items():
                recs[rid] = rec
                if fps is not None:
                    fps[rid] = _fp(rec)
    return start + end


def _read_state():
    """(records, sig): installed.json with its change log played over it. sig: (installed.json's
    signature, how far into the log was read, whether the log is installed.json's own). Raises
    as _read_records does."""
    sha = []
    recs, ssig = _read_records(_core.STATE_PATH, sha)
    h = _log_header()
    if h is not None and h.get("sha") == sha[0]:       # by content: a touched date doesn't part them
        return recs, (ssig, _replay(recs, 0), True)
    return recs, (ssig, _log_size(), False)


def read_installed():
    """installed.json's records as they stand (its change log played over it). Raises as
    _read_records does."""
    return _read_state()[0]


class _Touched(dict):
    """The records an update's fn works on: each record it reaches is a copy made then (records
    others hold are never changed under them), and which ones it reached is noted (touched;
    everything once it iterates the records), so only those are compared for the log."""

    def __init__(self, recs):
        super().__init__(recs)
        self.touched, self.copied, self.everything = set(), set(), False

    def _own(self, k):
        self.touched.add(k)
        if k not in self.copied and dict.__contains__(self, k):
            dict.__setitem__(self, k, copy.deepcopy(dict.__getitem__(self, k)))
            self.copied.add(k)

    def _all(self):
        self.everything = True
        for k in list(dict.keys(self)):
            self._own(k)

    def __getitem__(self, k):
        self._own(k)
        return dict.__getitem__(self, k)

    def get(self, k, default=None):
        self._own(k)
        return dict.get(self, k, default)

    def __setitem__(self, k, v):
        self.touched.add(k)
        self.copied.add(k)
        dict.__setitem__(self, k, v)

    def __delitem__(self, k):
        self.touched.add(k)
        dict.__delitem__(self, k)

    def pop(self, k, *default):
        self.touched.add(k)
        return dict.pop(self, k, *default)

    def setdefault(self, k, default=None):
        if dict.__contains__(self, k):
            return self[k]
        self[k] = default
        return default

    def peek(self):
        """The records as they are, to look at only: neither copied nor marked touched. Reach
        one through [k] to change it."""
        return dict.items(self)

    def values(self):
        self._all()
        return dict.values(self)

    def items(self):
        self._all()
        return dict.items(self)

    def update(self, *a, **kw):
        self._all()
        dict.update(self, *a, **kw)

    def popitem(self):
        self._all()
        return dict.popitem(self)

    def clear(self):
        self._all()
        dict.clear(self)

    def copy(self):
        self._all()
        return dict(self)


BAK_COPY_EVERY = 60     # seconds: where .bak has to be a copy, at most one per this long


def _keep_backup(force=False):
    """installed.json (just written by us, so known good) is copied to installed.json.bak
    (under a temp name and renamed over .bak, so .bak is always whole). A real copy,
    never a hard link: a link would share installed.json's blocks, so damage to the
    file in place (a power cut on exFAT, an editor writing in place) would take .bak
    with it. Copied only when .bak is BAK_COPY_EVERY old, unless force: deleting
    200 games from Free up space would otherwise copy the whole file 200 times. A
    copied .bak up to a minute behind is as good: it's only read when installed.json
    is missing (then a minute's changes are lost instead of all of them) or damaged,
    where the salvage of the damaged file always wins and .bak only fills in what
    the damage took (a game recorded in that last minute and lost there still shows
    by its file name; one deleted then comes back as a record whose files are gone,
    which nothing lists), and the damaged bytes themselves are kept as
    installed.json.bad-* first. Never called for a file that wasn't just written
    here, so a damaged or unknown installed.json never becomes .bak."""
    bak = _backup_path()
    tmp = "%s.tmp-%d-%d" % (bak, os.getpid(), threading.get_ident())
    try:
        try:
            age = time.time() - os.stat(bak).st_mtime
        except OSError:
            age = None
        if not force and age is not None and 0 <= age < BAK_COPY_EVERY:
            return                          # a recent copy stands (copied aside, then renamed: always whole)
        shutil.copyfile(_core.STATE_PATH, tmp)
        os.replace(tmp, bak)
    except OSError as e:
        _core.log("installed.json.bak not kept: %r" % e)
    try:                                    # a copy that failed half-way
        os.remove(tmp)
    except OSError:
        pass


def _from_backup():
    """installed.json is missing but installed.json.bak reads fine: its records.
    Nothing in the app deletes installed.json (a write replaces it in one
    rename), so a missing one was lost (a filesystem check, a rename cut off, a
    hand): .bak is the only copy of every record left, never deleted with it."""
    recs = _read_backup()
    if recs:
        _core.log("installed.json is MISSING: carrying on from installed.json.bak (%d records)" % len(recs))
    return recs


_JSON = json.JSONDecoder()
_WS = re.compile(r"[ \t\n\r]*")
# a record's key at the top level of installed.json as we write it (indent=1): one
# space in, at the start of a line; nested keys are two or more in, and a newline
# never appears inside a JSON string
_TOP_KEY = re.compile(r'\n "((?:[^"\\\n]|\\.)*)": (?=\{)')


def salvage_records(text):
    """(records, whole) from the text of a damaged installed.json: every complete
    "id": {record} pair up to the damage, read one by one, then any after it that
    start a line the way our writes lay them out (a bad block in the middle). whole:
    the top-level object was read to its end (only junk after it)."""
    out, whole = {}, False
    text = text.lstrip(chr(0xFEFF))      # a BOM (chr: no BOM character in the source)
    i = _WS.match(text).end()
    if text.startswith("{", i):
        i = _WS.match(text, i + 1).end()
        try:
            if text.startswith("}", i):
                whole = True
            while not whole:
                key, j = _JSON.raw_decode(text, i)
                if not isinstance(key, str):
                    break
                j = _WS.match(text, j).end()
                if not text.startswith(":", j):
                    break
                val, j = _JSON.raw_decode(text, _WS.match(text, j + 1).end())
                out[key] = val
                i = _WS.match(text, j).end()
                if text.startswith(",", i):
                    i = _WS.match(text, i + 1).end()
                    continue
                whole = text.startswith("}", i)
                break
        except ValueError:                         # the damage: i is where it starts
            pass
    if not whole:
        for m in _TOP_KEY.finditer(text, max(0, i - 1)):
            try:
                key = json.loads('"%s"' % m.group(1))
                val = _JSON.raw_decode(text, m.end())[0]
            except ValueError:
                continue
            out[key] = val
    return _clean_records(out), whole


def _bad_copy_kept(raw):
    """True when an installed.json.bad-* copy holds exactly these bytes."""
    d, base = os.path.split(_core.STATE_PATH)
    try:
        names = [n for n in os.listdir(d) if n.startswith(os.path.basename(base) + ".bad-")]
    except OSError:
        return False
    for n in names:
        try:
            with open(os.path.join(d, n), "rb") as f:
                if f.read() == raw:
                    return True
        except OSError:
            pass
    return False


def _recover():
    """(records, safe) for an installed.json that is there but won't parse.

    Its exact bytes are kept as installed.json.bad-<when> first; safe is False when
    that copy couldn't be made (or it can't be read now), and then nothing may be
    written over it. The records are what can be salvaged from the damaged text;
    when it was cut short, installed.json.bak (the file after its last good write) fills
    in the records the damage took. The salvage always wins over .bak: it's the
    newer of the two, so a record it holds is never set back to an older one, and
    .bak only adds what the salvage lost (at worst a game deleted in the last writes
    comes back as a record whose files are gone, which nothing lists). .bak is
    a copy refreshed after a write at most a minute apart, and at once after a
    recovery (_keep_backup)."""
    try:
        with open(_core.STATE_PATH, "rb") as f:
            raw = f.read()
    except OSError as e:
        _core.log("installed.json couldn't be read (%r)" % e)
        return None, False
    _core._keep_unreadable(_core.STATE_PATH)
    safe = _bad_copy_kept(raw)
    recs, whole = salvage_records(raw.decode("utf-8", "replace"))
    found = len(recs)
    bak = None if whole else _read_backup(with_log=False)
    if bak:
        recs = dict(bak, **recs)
    if _backup_has_log():                      # what was logged since is newer than both
        _replay(recs, 0)
    _core.log("installed.json is damaged (%d bytes): %d records salvaged%s%s" % (
        len(raw), found, ", %d more from installed.json.bak" % (len(recs) - found) if bak else "",
        "" if safe else "; its copy couldn't be kept, so it is left as it is"))
    return recs, safe


def _record_live(rec):
    """An install record with a path that still exists."""
    return bool(rec) and any(os.path.exists(p) for p in rec.get("paths") or [])


def _named_in(rom, stems):
    """A game file by RomM's file name is among a folder's names (Library._scan)."""
    fs = _core.name_key(rom.get("fs_name"))       # (a copy from a Mac: its accents apart, NFD)
    return fs in stems or _core.name_key(rom.get("fs_name_no_ext")) in stems


class Library:
    """What's already on the box: our own installs (installed.json) plus a
    filename-stem scan of roms/<sys>, so games pushed earlier (same RomM
    filenames) also show as installed."""

    # seconds: a folder changed this recently is listed again once it settles. FAT32
    # (most SD cards and USB sticks) keeps mtimes to 2 s and a CIFS share caches a
    # folder's attributes for ~1 s, so a second change can hide in that long a tick.
    STEMS_SETTLE = 3.0

    def __init__(self):
        self.lock = threading.RLock()
        self.installed = {}
        self._stems = {}         # system -> (its folder's signature, recheck at or None, its games' names and stems,
                                 # {every name in it: is it a folder}, [by_title's answer, once asked for])
        self._rescans = {}       # system -> how often its folder was said to have changed (rescan)
        self._sig = None         # installed.json's signature when last read
        self._bad = None         # ... when last found unreadable: not read again until it changes
        self._bak_sig = False    # installed.json.bak's when read in installed.json's place (False: never)
        self._fps = None         # {id: _fp(record)} as written, while self.installed is installed.json's (else None)
        self.changes = 0         # goes up as this process changes the records (what's drawn from them looks again)
        self._reload()

    # installed.json is shared with rb_chd.py / rb_dl.py (other processes):
    # every change is a read-modify-write under an flock, and reads pick up
    # changes made elsewhere.
    def _reload(self):
        try:
            sig = _file_sig(os.stat(_core.STATE_PATH))
        except FileNotFoundError:          # lost: what .bak holds, else nothing
            try:
                bsig = _file_sig(os.stat(_backup_path()))
            except OSError:
                bsig = None
            if self._sig is not None or bsig != self._bak_sig:      # read (and logged) once per change
                self.installed, self._bak_sig = _from_backup() or {}, bsig
            self._sig, self._bad = None, None
            return
        except OSError:
            return
        if sig == self._bad:
            return
        cur = self._sig
        if cur is not None and cur[0] == sig:
            n = _log_size()
            if n == cur[1]:
                return
            if cur[2] and n > cur[1]:      # lines another process logged: just those
                self._sig = (sig, _replay(self.installed, cur[1], self._fps), True)
                return
        try:
            self.installed, self._sig = _read_state()
            self._bad, self._fps = None, None
        except FileNotFoundError:
            self.installed, self._sig, self._bad, self._fps = _from_backup() or {}, None, None, None
        except OSError:
            pass                           # can't open it now: what we had stands, try again later
        except ValueError:
            self._bad, self._fps = sig, None
            recs = _recover()[0]
            if recs is not None:           # what the next write carries on from
                self.installed = recs

    def unreadable(self):
        """True while installed.json is there but can't be read (and no backup stood in): what's
        installed is unknown, not "nothing"."""
        with self.lock:
            self._reload()
            return self._bad is not None

    def snapshot(self):
        """installed.json's records as they are now ({rom id: record}), re-read
        first if another process changed it. A new dict, safe to iterate
        outside the lock; the records themselves are shared: read-only."""
        with self.lock:
            self._reload()
            return dict(self.installed)

    def glimpse(self):
        """snapshot() for a screen's counts: never waits while a record is being written (to a slow
        card: with the lock held); what's in memory then."""
        if self.lock.acquire(blocking=False):
            try:
                self._reload()
            finally:
                self.lock.release()
        return dict(self.installed)

    def stamp(self):
        """What changes whenever the records do (a download, delete or conversion recorded, by
        this process or a worker): for a screen to keep what it worked out from them until then.
        Looks at installed.json and its change log (their size and time), reads them only when
        they changed."""
        with self.lock:
            self._reload()
            return self._sig, self._bak_sig, self._bad

    def _load_for_write(self):
        """(records, state): state "good" (installed.json read fine), "missing"
        (what installed.json.bak holds, else none) or "recovered" (damaged: what
        _recover salvaged). A file that is there but can't
        be read is never written over with what this process happens to hold (a
        fresh rb_dl or rb_chd holds nothing): LibraryUnreadable when it can't be
        opened now (try again later) or its damaged bytes couldn't be kept aside."""
        try:
            return read_installed(), "good"
        except FileNotFoundError:
            return _from_backup() or {}, "missing"
        except OSError as e:
            _core.log("installed.json couldn't be opened (%r); not writing over it" % e)
            raise LibraryUnreadable(_i18n.tr("installed.json can't be read right now, so nothing was "
                                             "recorded; try again"))
        except ValueError:
            recs, safe = _recover()
            if not safe:
                raise LibraryUnreadable(_i18n.tr("installed.json is damaged and couldn't be copied aside, "
                                                 "so nothing was recorded"))
            return recs, "recovered"

    def update(self, fn):
        """Apply fn(installed) to the freshest installed.json and save it: the records it
        changed as a line of the change log, or (the log as big as installed.json, or not its
        own) installed.json written whole. Raises LibraryUnreadable (nothing written) when it's
        there but can't be read now, or is damaged and couldn't be copied aside first."""
        import fcntl
        with self.lock:
            os.makedirs(_core.DATA_DIR, exist_ok=True)
            with open(_core.STATE_PATH + ".lock", "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                state = self._fresh()
                before = self.installed
                if self._fps is None:
                    self._fps = {k: _fp(v) for k, v in before.items()}
                t = _Touched(before)
                try:
                    out = fn(t)
                except BaseException:
                    self._sig = self._fps = None      # read again next time
                    raise
                after = dict(t)
                sets, dels = {}, []
                for k in (set(before) | set(after)) if t.everything else t.touched:
                    if k not in after:
                        if k in self._fps:
                            dels.append(k)
                    else:
                        f = _fp(after[k])
                        if f != self._fps.get(k):
                            sets[k] = after[k]
                for k in [k for k in dels if isinstance(before.get(k), dict) and "patch" in before[k]]:
                    # a record that goes, whoever drops it: the patch the app put beside its game
                    # goes first (those that delete a game take it before: take_patches). One that
                    # won't go keeps what says it's the app's: the record stays as a record of no
                    # game file, so the patch is taken when the game is deleted or downloaded again
                    # and never passes for the owner's
                    _take_own_patch(before[k])
                    if patch_files(before[k]):
                        left = {f: before[k][f] for f in ("system", "name", "fs_name", "when", "patch") if f in before[k]}
                        after[k] = sets[k] = dict(left, paths=[], files={})
                        dels.remove(k)
                self.installed = after
                self.changes += 1
                try:
                    self._save(state, sets, dels)
                except BaseException:
                    self._sig = self._fps = None      # not on disk: read it again next time
                    raise
            return out

    def _fresh(self):
        """Bring self.installed up to installed.json (and its log) as it is now: "good", or how
        it was had when it couldn't be read as it is (_load_for_write's state)."""
        self._reload()
        try:
            now = _file_sig(os.stat(_core.STATE_PATH))
        except OSError:
            now = None
        if self._bad is None and self._sig is not None and self._sig[0] == now:
            return "good"              # (else changed and not read: _load_for_write tries, or refuses)
        self.installed, state = self._load_for_write()
        self._sig = self._fps = None
        return state

    def _save(self, state, sets, dels):
        cur = self._sig
        line = json.dumps({"set": sets, "del": dels}, separators=(",", ":")) + "\n" if sets or dels else ""
        if state == "good" and cur is not None and cur[2] and _log_size() == cur[1] \
                and cur[1] + len(line) <= max(LOG_MIN, cur[0][1]):
            if line:
                with open(_changes_path(), "a") as f:
                    f.write(line)
                    f.flush()
                    os.fsync(f.fileno())
                self._sig = (cur[0], cur[1] + len(line.encode()), True)
                _LOGGED.add(_core.STATE_PATH)
        else:
            self._write_whole()
        for k in dels:
            self._fps.pop(k, None)
        for k, rec in sets.items():
            self._fps[k] = _fp(rec)

    def _write_whole(self):
        """installed.json written whole, a new log started against it, and .bak the same bytes
        (a recovery from it carries the log on)."""
        _core.atomic_write_json(_core.STATE_PATH, self.installed, indent=1)
        sig = _file_sig(os.stat(_core.STATE_PATH))
        head = json.dumps({"sha": _sha(_core.STATE_PATH)}) + "\n"
        _core.atomic_write_text(_changes_path(), head)
        _keep_backup(force=True)
        self._sig, self._bad = (sig, len(head.encode()), True), None

    def fold(self):
        """installed.json whole again, with what's logged in it: what a release from before the
        log reads (a rollback, a process exiting). False when there was nothing to fold."""
        import fcntl
        with self.lock:
            if not os.path.exists(_core.STATE_PATH):
                return False
            with open(_core.STATE_PATH + ".lock", "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                if self._fresh() != "good" or not self._sig[2]:
                    return False
                h = _log_header()
                if h is None or _log_size() <= h["len"]:
                    return False                      # only the header: installed.json is whole already
                self._write_whole()
                return True

    def _scan(self, system):
        """The lowercased names and stems of the game files in roms/<system> (_listing)."""
        return self._listing(system)[2]

    def _listing(self, system):
        """What's in roms/<system> (_stems says what this holds): the lowercased names and stems of the game files in roms/<system>, listed
        again whenever the folder changes (a download, a copy over the network, a
        delete from ES), one stat per call. Not under self.lock: a big folder on a slow card
        takes a while, and two that list it at once only do it twice."""
        d = os.path.join(_core.ROMS_ROOT, system)
        now = time.time()
        try:
            st = os.stat(d)
            sig = (st.st_mtime_ns, st.st_ino, st.st_size)
        except OSError:
            st = sig = None
        ent = self._stems.get(system)
        if ent and ent[0] == sig and (ent[1] is None or now < ent[1]):
            return ent
        stems, names, titles, whole, asked = set(), {}, [], True, self._rescans.get(system, 0)
        try:
            with os.scandir(d) as it:
                for e in it:
                    n, folder = e.name, _is_dir(e)
                    if folder or not e.is_symlink() or os.path.exists(e.path):      # (a link to nothing isn't there)
                        names[n] = folder
                    if is_game_name(n, system) and (not folder or named_game(e.path, system)):
                        stems.add(_core.name_key(_core.stem_of(n)))
                        stems.add(_core.name_key(n))
        except OSError:
            whole = st is None                   # (no such folder; else a card or a share that failed halfway)
        # changed within the last moment: another change in the same timestamp tick
        # wouldn't show in the signature, so list it once more after it settles. A
        # folder dated in the future (a box with no clock battery, before NTP) isn't
        # "just changed": it would be listed again on every call.
        recheck = None
        if st is not None and 0 <= now - st.st_mtime < self.STEMS_SETTLE:
            recheck = now + self.STEMS_SETTLE
        ent = (sig, recheck, stems, names, titles)
        if not whole or self._rescans.get(system, 0) != asked:      # (or it changed while it was listed: rescan)
            ent = (None, 0.0) + ent[2:]          # good for now, and listed again at the next look
        self._stems[system] = ent
        return ent

    def owned(self, near=None):
        """Every path the app wrote and that's still as it wrote it, normalised: a record's
        files (owned_files), or for a record from before files were recorded, its paths.
        near: only those of records with a path or file that is one of these paths, inside one
        or holds one (everything that bears on deleting them), so a delete checks its own
        records' files, not every file the app ever wrote (a batch of thousands, #13)."""
        qs = None if near is None else {os.path.normpath(p) for p in near}
        ups, under = set(), tuple(q + os.sep for q in qs or ())     # the folders holding one; inside one
        for q in qs or ():
            d = os.path.dirname(q)
            while d not in ups and d != os.path.dirname(d):
                ups.add(d)
                d = os.path.dirname(d)

        def bears(r):
            files = r.get("files")
            for c in list(r.get("paths") or []) + (list(files) if isinstance(files, dict) else []):
                c = os.path.normpath(c) if isinstance(c, str) else ""
                if c and (c in qs or c in ups or c.startswith(under)):
                    return True
            return False
        out = set()
        for r in self.snapshot().values():
            if not isinstance(r, dict) or (qs is not None and not bears(r)):
                continue
            of = owned_files(r)
            out |= of if of is not None else {os.path.normpath(q) for q in r.get("paths") or []}
        return out

    def owned_index(self):
        """owned(near=…) and owned_with() over the records as they are now, for the many files of
        one plan (OwnedIndex)."""
        return OwnedIndex(self.snapshot().values())

    def owned_with(self, path):
        """The files the app wrote for the game(s) path is a file of (owned_files of their records):
        what an app-made file may take with it, and never another of the app's games' files."""
        q, out = os.path.normpath(path), set()
        for r in self.snapshot().values():
            of = owned_files(r) if isinstance(r, dict) else None
            if of and q in of:
                out |= of
        return out

    def downloaded(self, rom):
        """True when the app downloaded this game and its record still names a file that's
        there and still the one it wrote (owned_files): only such a game is ever deleted or
        replaced by the app."""
        with self.lock:
            self._reload()
            rec = self.installed.get(str(rom["id"]))
        if not rec or not any(os.path.lexists(p) for p in rec.get("paths") or []):
            return False
        of = owned_files(rec)
        return of is None or any(os.path.normpath(p) in of or any(o.startswith(os.path.normpath(p) + os.sep)
                                                                  for o in of)
                                 for p in rec.get("paths") or [])

    @staticmethod
    def still_pinned(f, pins):
        """still_pinned(), for es.delete_game (es can't import this module)."""
        return still_pinned(f, pins)

    def their_files_at(self, paths, system, owned=None, refs=None, discs=False):
        """their_files() of the given paths (a game ES lists, picked in Free up space). For many
        games at once, pass owned (self.owned(), taken once) and a refs dict kept across them."""
        return their_files(paths, system, self.owned() if owned is None else owned, refs, discs)

    def their_files(self, rom, system):
        """their_files() of a game found on the box by its name (not the app's download)."""
        return their_files(self.paths_for(rom, system), system, self.owned())

    def take_patches(self, gone=(), rid=None, failed=None):
        """The one place a game's delete or replacement takes the app's own patch with it
        (romm/patches.py; own_patch: only while it's the file the app wrote, like the game's
        recorded files, so nothing of the owner's): the patch of the record rid, and of every
        record whose patch lay beside one of gone (game files just deleted: the same name with
        another ending). Its note leaves the record, and a folder it was the last file of goes.
        Called by everything that deletes a game's files (uninstall, es.delete_game,
        delete_theirs, unseen.delete_unseen, the Downloader's replacing of an old copy); a
        record dropped any other way loses its patch in update(). A patch that won't go keeps
        its note (and its record, update()), and joins failed as (path, error) for the caller to
        say the delete was incomplete. Bytes freed."""
        stems = {os.path.splitext(os.path.normpath(g))[0] for g in gone if not os.path.lexists(g)}
        freed, took = 0, []
        for k, rec in self.snapshot().items():
            if not isinstance(rec, dict) or "patch" not in rec or not (k == rid or stems):
                continue
            if k == rid or any(os.path.splitext(p)[0] in stems for p in patch_files(rec)):
                freed += _take_own_patch(rec, failed)
                took.append(k)
        if took:
            def forget(inst):
                for k in took:
                    if dict.__contains__(inst, k) and "patch" in inst[k] and not patch_files(inst[k]):
                        del inst[k]["patch"]
            try:
                self.update(forget)
            except (LibraryUnreadable, OSError) as e:      # (a note of a file that's gone: read as none)
                _core.log("patch notes of %s not dropped: %r" % (took, e))
        return freed

    def delete_theirs(self, rom, system, files, pins=None):
        """Delete a game put on the box another way: exactly files (what its confirm listed,
        their_files), never more, and only those still as they were when it opened (pins:
        pin_files() then; a file swapped meanwhile is someone else's). Queues ES's removal of
        its entries and drops any record of it. Returns (deleted paths, bytes freed)."""
        entries = [p for p in self.paths_for(rom, system)]
        self._refuse_busy(files)
        mine, kept = self.owned(near=files), []                            # (its own records' files: a batch is thousands)
        files = [f for f in files if os.path.normpath(f) not in mine]      # never one of the app's games
        if pins is not None:
            kept = [f for f in files if not still_pinned(f, pins)]
            if kept:
                _core.log("DELETE %s: kept %s: changed since the confirm" % (rom.get("name"), kept))
            files = [f for f in files if f not in kept]
            if kept and not files:
                raise _core.RommError(_i18n.tr("It changed since you confirmed, so it was kept"))
        gone, freed, failed = remove_their_files(files, system)
        freed += self.take_patches(gone, failed=failed)      # the app's own patch of the copy that went
        _core.log("DELETE (not downloaded here) %s: %s (%s)%s" % (rom.get("name") or rom.get("fs_name"), gone,
                                                                 _core.human_size(freed),
                                                                 " FAILED %r" % failed if failed else ""))
        drop = [p for p in dict.fromkeys(entries + gone) if not os.path.lexists(p)]
        if drop:
            _core.append_gamelist({"system": system, "remove": drop, "keep_media": True})   # (its media is the owner's)
        self.rescan(system)
        if failed:
            raise UninstallIncomplete(_incomplete_msg(rom.get("name") or rom.get("fs_name"), failed),
                                      gone, freed, failed)
        if gone and rom["id"] is not None and not self.paths_for(rom, system):
            freed += self.remove_extras(rom)
        return gone, freed

    @staticmethod
    def remove_extras(rom):
        """A deleted game's update and DLC go with it (only those the app wrote), what RPCS3
        installed of a PSN game, and what the app had Azahar install for it (a 3DS .cia). Bytes freed."""
        freed = 0
        for remove in (lambda r: _extras.remove_extras(r, game=True), _azahar.azahar_remove):
            try:
                freed += remove(rom)
            except (OSError, ValueError) as e:
                _core.log("extras %s: %r" % (rom.get("name") or rom.get("id"), e))
        return freed

    @staticmethod
    def install_bytes(rom, system, held=None):
        """What the game takes on this box outside roms/<system> that deleting it frees: what the
        app installed into its emulator (a PSN game in RPCS3: its package went once it was in), and
        its update and DLC the app wrote (a 3DS game's in Azahar too). 0 for a game with neither.
        (A 3DS title Azahar holds is the game's own .app file in roms/3ds, under a second name:
        counted there.) held: extras_held(), read once for a list of games; without it only this
        game's own files are looked at."""
        held = _extras.extras_held(rom["id"]) if held is None else held
        return (_extras.ps3_game_bytes(rom) if system in _extras.PS3_SYSTEMS else 0) + held.get(str(rom["id"]), 0)

    def owns(self, path, owned=None):
        """path is the app's (owned()), or inside a folder of the app's, or holds a file of it."""
        q = os.path.normpath(path)
        owned = self.owned() if owned is None else owned
        return any(q == o or q.startswith(o + os.sep) or o.startswith(q + os.sep) for o in owned)

    def is_installed(self, rom, system):
        with self.lock:
            self._reload()
            rec = self.installed.get(str(rom["id"]))
        return _record_live(rec) or _named_in(rom, self._scan(system))

    def likely(self, rom, system):
        """is_installed from what's in memory, for a row that comes into view while a list is scrolled:
        never waits for the lock (a record being written to a slow card holds it) nor lists a folder.
        None when nothing is known of the folder yet."""
        ent = self._stems.get(system)
        if ent is None:
            return None
        return _named_in(rom, ent[2]) or _record_live(self.installed.get(str(rom["id"])))

    def recorded(self, rom_id):
        """The app's install record of this game has a file that's still there."""
        with self.lock:
            self._reload()
            return _record_live(self.installed.get(str(rom_id)))

    def here_test(self, system, wait=True):
        """is_installed for many games of one system: here(rom) against the box as it is now
        (installed.json and the folder looked at once, not once a game). wait: False for a screen's
        counts, which don't wait for a record that's being written (glimpse)."""
        installed = self.snapshot() if wait else self.glimpse()
        listing, folder = self._listing(system), os.path.join(_core.ROMS_ROOT, system)
        stems, names = listing[2], listing[3]          # (all that's in it, just listed: no look at each game's file but the missing)

        def there(p):
            d, n = os.path.split(p)
            return (d == folder and n in names) or os.path.exists(p)

        def here(rom):
            rec = installed.get(str(rom["id"]))
            return bool(rec) and any(there(p) for p in rec.get("paths") or []) or _named_in(rom, stems)
        return here

    def mark(self, rom, system, paths, group=None, meta=None, files=None):
        """files: what this download wrote (each file unpacked or fetched): only those are ever
        deleted or replaced later, and only while they're as it wrote them (file_sig; {path: its file_sig}:
        as they were then, whatever is there now). None:
        the paths themselves (a file, or a folder taken as a whole). Returns what of an earlier
        patch of the app's (one named after a file the game no longer has, or left where this
        game's file is now) couldn't be removed: [(path, error)], each still noted as the app's."""
        rec = {"system": system, "paths": list(paths), "name": game_title(rom) or None,
               "fs_name": rom.get("fs_name"), "when": time.strftime("%Y-%m-%d %H:%M:%S")}
        sigs = {}
        for p in (paths if files is None else files):
            try:
                sigs[os.path.normpath(p)] = files[p] if isinstance(files, dict) else file_sig(p)
            except OSError:
                pass
        rec["files"] = sigs
        stamp = romm_stamp(rom)
        if stamp:
            rec["romm"] = stamp
        if group:
            rec["group"] = group
            rec["hidden_disc"] = False            # not hidden under the playlist yet (Downloader._finish_group)
        if meta:
            rec["meta"] = meta
        m3u = _core.m3u_path(os.path.join(_core.ROMS_ROOT, system), group["base"]) \
            if group and group.get("base") else None

        def put(inst):
            # a disc of a set fetched again keeps the set's playlist, as every disc's record
            # holds it once the set is written: Compare tells a disc's own files by that
            if m3u and m3u not in rec["paths"] and os.path.isfile(m3u) and any(
                    m3u in (r.get("paths") or []) for r in inst.values()
                    if isinstance(r, dict) and (r.get("group") or {}).get("id") == group.get("id")):
                rec["paths"].append(m3u)
                try:
                    rec["files"][os.path.normpath(m3u)] = file_sig(m3u)     # the set's playlist, the app's
                except OSError:
                    pass
            was = inst.get(str(rom["id"]))
            if isinstance(was, dict) and was.get("save"):
                rec["save"] = was["save"]          # the save that came from RomM with it (romm/saves.py) stays noted
            del failed[:]
            beside = {os.path.splitext(os.path.normpath(p))[0] for p in list(rec["files"]) + rec["paths"]}
            if isinstance(was, dict) and "patch" in was:
                # the patch the app put beside it (romm/patches.py) stays its own while it's beside
                # the game as it's named now. One named after a file this record no longer holds goes,
                # before its note does: one that won't go stays noted here, the app's to take away
                # with the game or at its next patch change, and never passes for the owner's
                # (with no patch beside the game, what a change cut short left staged goes the same way)
                if os.path.splitext(own_patch(was) or "")[0] not in beside:
                    _take_own_patch(was, failed)
                if patch_files(was):
                    rec["patch"] = was["patch"]
            for oid, other in list(inst.peek()):
                # the patch of a game whose file went without its record (a delete cut short), where
                # this game's file is now: never played with another game's patch. It goes first,
                # and its note only once it has (else it's still that record's to take away)
                if oid != str(rom["id"]) and isinstance(other, dict) and "patch" in other \
                        and os.path.splitext(own_patch(other) or "")[0] in beside and owned_files(other) == set():
                    _take_own_patch(other, failed)
                    if not patch_files(other):
                        del inst[oid]["patch"]
            inst[str(rom["id"])] = rec
        failed = []
        try:
            self.update(put)
        finally:
            self.rescan(system)
        if failed:
            _core.log("MARK %s: an earlier patch of the app's couldn't be removed: %r" % (rom.get("name") or rom.get("id"), failed))
        return failed

    def group_for(self, rom_id):
        with self.lock:
            self._reload()
            rec = self.installed.get(str(rom_id)) or {}
            return rec.get("group")

    def _by_title(self, system):
        """{title, its tags removed: [(stem without its track tag, name, disc_info)]} of the game files
        in roms/<system>, made once per listing of the folder (_scan)."""
        names, made = self._listing(system)[3:5]
        if not made:
            out = {}
            for n in sorted(names):
                if is_game_name(n, system) and not n.lower().endswith(".m3u"):
                    stem = n if names[n] else _core.stem_of(n)
                    low = _LIB_TRACK_TAG.sub("", stem).lower()
                    out.setdefault(strip_tags(low), []).append((low, n, disc_info(stem)))
            made.append(out)
        return made[0]

    def variants_known(self, rom, system):
        """variants() without a look at the folder: [] when it hasn't been asked for since it changed."""
        ent = self._stems.get(system)
        return self._variants(rom, ent[4][0]) if ent is not None and ent[4] else []

    def variants(self, rom, system):
        """Other versions of this game on the box (different region/revision),
        by filename: same title once every (...)/[...] tag is removed, but not
        the rom itself nor another disc of the same set. One name per game (a
        cue/bin set is its .cue), only game files (no saves, images or notes)."""
        return self._variants(rom, self._by_title(system))

    @staticmethod
    def _variants(rom, by_title):
        mine = (rom.get("fs_name_no_ext") or "").lower()
        dset = disc_info(rom.get("fs_name_no_ext") or "")
        games = {}                                     # one per game: its track-less stem -> name
        for low, n, other in by_title.get(strip_tags(mine), ()):
            if low == mine:
                continue
            if dset and other and other[0].lower() == dset[0].lower():
                continue                               # another disc of the same set
            if low not in games or _name_rank(n) < _name_rank(games[low]):
                games[low] = n
        return list(games.values())

    def adopt(self, rom, system, group):
        """A disc that is already on the box joins a set being downloaded:
        record it (keeping an existing record's details) with the group."""
        paths = [p for p in self.paths_for(rom, system) if not p.lower().endswith(".m3u")]
        if not paths:
            return False

        def put(inst):
            rec = inst.get(str(rom["id"])) or {
                "system": system, "name": rom.get("name"), "fs_name": rom.get("fs_name"),
                "when": time.strftime("%Y-%m-%d %H:%M:%S"),
                "files": {}}                      # already here, not downloaded: never the app's to delete
            rec["paths"] = list(dict.fromkeys([p for p in rec.get("paths") or [] if os.path.exists(p)] + paths))
            rec["group"] = group
            rec.setdefault("meta", gamelist_entry(rom, system, paths))
            inst[str(rom["id"])] = rec
        try:
            self.update(put)
        finally:
            self.rescan(system)
        return True

    def rename_paths(self, rename, extra=()):
        """A CHD conversion replaced files: point records at the new ones
        (keeping their other paths, e.g. a set's .m3u)."""
        def fix(inst):
            for rec in inst.values():
                ps = rec.get("paths") or []
                if not any(p in rename for p in ps):
                    continue
                files = rec.get("files")
                if isinstance(files, dict):
                    # what a converted file of the app's became is the app's too (the CHD, the playlist)
                    for old, new in rename.items():
                        o = os.path.normpath(old)
                        mine = [k for k in files if k == o or k.startswith(o + os.sep)]
                        if mine and new:
                            for q in [new] + list(extra):
                                try:
                                    files[os.path.normpath(q)] = file_sig(q)
                                except OSError:
                                    pass
                    for k in [k for k in files if not os.path.lexists(k)]:
                        del files[k]
                    for k in [k for k in files if k.lower().endswith(".m3u")]:
                        try:
                            files[k] = file_sig(k)           # its playlist, rewritten to the new files
                        except OSError:
                            pass
                out = []
                for p in ps:
                    for q in ([rename[p]] + list(extra)) if p in rename else [p]:
                        if q not in out:
                            out.append(q)
                rec["paths"] = out
        self.update(fix)

    def rewritten(self, path, was):
        """The app rewrote path in place, under its own name (a Switch .nsz): a record that holds
        it as it was (was: its file_sig then) holds it as it is now. One that wasn't the app's
        stays someone else's."""
        q = os.path.normpath(path)

        def fix(inst):
            for rid, rec in list(inst.peek()):    # (a look: only the record it changes is copied)
                files = rec.get("files") if isinstance(rec, dict) else None
                if isinstance(files, dict) and list(files.get(q) or ()) == list(was):
                    inst[rid]["files"][q] = file_sig(q)
        self.update(fix)

    def rescan(self, system):
        """roms/<system> changed: its next look lists it again (what was known is drawn till then)."""
        self._rescans[system] = self._rescans.get(system, 0) + 1
        ent = self._stems.get(system)
        if ent is not None:
            self._stems[system] = (None, 0.0) + ent[2:]

    def paths_for(self, rom, system):
        """Files/folders that make up this rom on the box: our own install
        record, else its game files by name in roms/<system> (never its saves,
        states, images or notes, nor a file still being written); an .m3u brings
        its discs when it is the game (a record's, or RomM's file itself). Only
        ever paths inside roms/<system>."""
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        with self.lock:
            self._reload()
            rec = self.installed.get(str(rom["id"])) or {}
            out = [p for p in rec.get("paths") or [] if os.path.exists(p)]
        follow = list(out)
        if not out:
            fs = _core.name_key(rom.get("fs_name"))
            names = {fs, _core.name_key(rom.get("fs_name_no_ext"))}
            names.discard("")
            try:
                for n in sorted(os.listdir(sysdir)):
                    if is_game_name(n, system) and (_core.name_key(n) in names or
                                                    _core.name_key(os.path.splitext(n)[0]) in names) \
                            and named_game(os.path.join(sysdir, n), system):
                        out.append(os.path.join(sysdir, n))
            except OSError:
                pass
            # a same-named playlist goes with the game, but its discs are only the
            # game's when the playlist is what RomM has
            follow = [p for p in out if _core.name_key(os.path.basename(p)) == fs]
        for p in follow:
            if p.lower().endswith(".m3u") and os.path.isfile(p):
                for q in _es.m3u_paths(p):
                    if os.path.exists(q) and q not in out:
                        out.append(q)
        return [p for p in out if _core._inside(p, sysdir)]

    def _refuse_busy(self, paths):
        why = conversion_of(paths)
        if why:
            raise GameBusy((_i18n.tr("%s: delete it once that's done") if why[1]
                            else _i18n.tr("%s: take it out of Conversions to delete it now")) % why[0])

    def uninstall_group(self, group, system):
        """Delete every disc of a set (and its .m3u). Nothing is deleted while one
        of its discs is being converted; a disc that couldn't all go doesn't stop
        the others (UninstallIncomplete after)."""
        recs = self.snapshot()
        roms = []
        for rid in group.get("rom_ids") or []:
            rec = recs.get(str(rid)) or {}
            roms.append({"id": rid, "name": rec.get("name"), "fs_name": rec.get("fs_name"),
                         "fs_name_no_ext": os.path.splitext(rec.get("fs_name") or "")[0]})
        self._refuse_busy([p for r in roms for p in self.paths_for(r, system)])
        freed, paths, failed, unrecorded = 0, [], [], None
        for r in roms:
            try:
                p, f = self.uninstall(r, system)
            except (UninstallIncomplete, LibraryUnreadable) as e:
                p, f = list(e.paths), e.freed
                failed += e.failed
                if isinstance(e, LibraryUnreadable):
                    unrecorded = e
            paths += p
            freed += f
        if unrecorded is not None:
            raise _unrecorded(group.get("title") or group.get("base"), paths, freed, failed, unrecorded)
        if failed:
            raise UninstallIncomplete(_incomplete_msg(group.get("title") or group.get("base"), failed),
                                      paths, freed, failed)
        return paths, freed

    @staticmethod
    def remove_path(p, system=None):
        """remove_game_path(), for es.delete_game (es can't import this module)."""
        return remove_game_path(p, system)

    def made_media(self, rom, system, paths=None):
        """game_media_files() of a game the app downloaded (it has an install record):
        the art, video and manual ES keeps for it under the names it gives what the app
        sends. Nothing for a game found only by name (its media may be the user's)."""
        with self.lock:
            self._reload()
            rec = self.installed.get(str(rom["id"]))
            if rec is None:
                return []
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        # media that was there under those names before the app handed the game to ES is the
        # owner's (a copy of theirs scraped, art they put there): never the app's to delete
        theirs = their_media(rec)
        return [f for f in game_media_files(sysdir, self.paths_for(rom, system) if paths is None else paths)
                if os.path.normpath(f) not in theirs]

    def uninstall(self, rom, system):
        """Delete the rom's files (never saves/states, never outside
        roms/<system>, never the art, videos and manuals ES keeps for it),
        queue their gamelist entries for removal and drop its record. Refused (GameBusy) while its conversion is queued or running. A
        file that won't go doesn't stop the rest: the record keeps what's left
        and UninstallIncomplete says what that is."""
        not_while_playing()
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        with self.lock:
            self._reload()
            rec = self.installed.get(str(rom["id"])) or {}
        # only what the app downloaded (its record): a copy found by its name is the owner's
        paths = [p for p in rec.get("paths") or [] if os.path.lexists(p) and _core._inside(p, sysdir)]
        # its playlist takes the discs it names that the app downloaded too (a set's other discs)
        theirs = {os.path.normpath(q) for r in self.snapshot().values() if isinstance(r, dict)
                  for q in r.get("paths") or []}
        for m in [p for p in paths if p.lower().endswith(".m3u") and os.path.isfile(p)]:
            paths += [q for q in _es.m3u_paths(m) if os.path.normpath(q) in theirs and q not in paths
                      and os.path.lexists(q) and _core._inside(q, sysdir)]
        if not paths:
            freed, failed = 0, []
            if patch_files(rec):
                # a delete cut short left only the patch the app put beside it: it goes now, and
                # the record with it; one that still won't go stays noted, and that's said
                freed = self.take_patches(rid=str(rom["id"]), failed=failed)
                if failed:
                    raise UninstallIncomplete(_incomplete_msg(rom.get("name"), failed), [], 0, failed)
                self.update(lambda inst: inst.pop(str(rom["id"]), None))
            if self.paths_for(rom, system):
                raise NotDownloadedHere(_i18n.trv(NOT_OURS) % (rom.get("name") or rom.get("fs_name")))
            return [], freed
        self._refuse_busy(paths)
        owned = self.owned(near=paths)           # (all that bears on these paths: the same, inside, holding)
        if paths:
            # only what the app wrote, as it wrote it: a file put at the same path since, or added
            # to the game's folder (a patch, a cheat, another game), is the owner's
            keep = [p for p in paths if os.path.normpath(p) not in owned
                    and not any(o.startswith(os.path.normpath(p) + os.sep) for o in owned)]
            paths = [p for p in paths if p not in keep]
            if not paths:
                raise NotDownloadedHere(_i18n.trv(NOT_OURS) % (rom.get("name") or rom.get("fs_name")))
        gone, failed, freed = [], [], 0
        # a folder that's another game's too (two unpacked into one): only this game's own files go from it
        mine, shared = owned_files(rec) or set(), []
        others = [r for oid, r in self.snapshot().items() if oid != str(rom["id"]) and isinstance(r, dict)]
        for p in paths:
            if not os.path.isdir(p) or os.path.islink(p):
                continue
            theirs_in = set().union(*(owned_files(r) or () for r in others if p in (r.get("paths") or [])))
            if any(f.startswith(os.path.normpath(p) + os.sep) for f in theirs_in - mine):
                shared.append(p)
        for p in shared:
            for f in sorted(mine):
                if f.startswith(os.path.normpath(p) + os.sep) and os.path.isfile(f):
                    paths.append(f)
        paths = [p for p in paths if p not in shared]
        if not paths:                            # (all in it is the other game's, or nothing says it's this one's)
            raise NotDownloadedHere(_i18n.trv(NOT_OURS) % (rom.get("name") or rom.get("fs_name")))
        if patch_files(rec):
            # the patch the app put beside it goes with it (one that won't go: told, and still noted)
            freed += self.take_patches(rid=str(rom["id"]), failed=failed)
        for p in paths:
            size = _core.freed_size(p)
            try:
                if os.path.isdir(p) and not os.path.islink(p) and os.path.normpath(p) not in owned:
                    remove_owned_in(p, owned)      # a plain folder: only the files the app put in it
                else:
                    remove_game_path(p, system)    # a folder keeps the owner's own files
            except OSError as e:
                failed.append((p, e))
                if os.path.lexists(p):
                    freed += max(0, size - _core.freed_size(p))
                    continue
            gone.append(p)
            freed += max(0, size - _core.freed_size(p)) if os.path.lexists(p) else size
            if system in _pkg.PKG_SYSTEMS:              # an update kept packed, an add-on: the folders it was alone in
                d = os.path.dirname(os.path.normpath(p))
                with contextlib.suppress(OSError):     # (only while they're empty)
                    while d.startswith(os.path.normpath(sysdir) + os.sep):
                        os.rmdir(d)
                        d = os.path.dirname(d)
        rid = str(rom["id"])
        # (its art, video and manual stay: a file there may be the owner's, or one they put in the
        # app's one's place; ES drops the entry, the files are left as they are)
        gone_set = set(gone)

        def drop(inst):
            # the playlist can take other discs' files with it: their records follow what's on disk
            for oid, other in list(inst.peek()):  # (a look: only the records it changes are copied)
                if oid == rid or not isinstance(other, dict):
                    continue
                ops = other.get("paths") or []
                if not any(p in gone_set for p in ops):
                    continue
                other = inst[oid]
                if any(os.path.lexists(p) for p in ops if p not in gone_set):
                    other["paths"] = [p for p in ops if p not in gone_set]
                else:
                    del inst[oid]
            rec = inst.get(rid)
            left = [p for p in (rec.get("paths") or []) if os.path.lexists(p)] if isinstance(rec, dict) else []
            if failed and left:
                rec["paths"] = left               # what's still there stays findable (and deletable)
            else:
                inst.pop(rid, None)
        try:
            if gone:
                # (its art, videos and manuals stay, whoever put them there)
                _core.append_gamelist({"system": system, "remove": gone, "keep_media": True})
        finally:
            try:
                self.update(drop)
            except (LibraryUnreadable, OSError) as e:          # OSError: installed.json can't be written
                if not gone and not failed:
                    raise
                raise _unrecorded(rom.get("name"), gone, freed, failed, e) from None
            finally:
                self.rescan(system)
        if not failed:
            freed += self.remove_extras(rom)
        _core.log("UNINSTALL %s: %s (%s)%s" % (rom.get("name"), gone, _core.human_size(freed),
                                                " FAILED %r" % failed if failed else ""))
        if failed:
            raise UninstallIncomplete(_incomplete_msg(rom.get("name"), failed), gone, freed, failed)
        return gone, freed


def _unrecorded(name, paths, freed, failed, err):
    """The LibraryUnreadable a delete raises when its files went (some or all) but
    installed.json couldn't be updated: it says what was deleted."""
    _core.log("UNINSTALL %s: %s deleted, installed.json not updated: %s" % (name, paths, err))
    if failed:
        what = _incomplete_msg(name, failed)
    elif name:
        what = _i18n.tr("Deleted %(game)s — %(size)s freed") % {"game": name, "size": _core.human_size(freed)}
    else:
        what = _i18n.tr("Deleted the game — %s freed") % _core.human_size(freed)
    e = LibraryUnreadable(_i18n.tr("%s, but installed.json can't be updated now") % what)
    e.paths, e.freed, e.failed = list(paths), freed, list(failed)
    return e


def _incomplete_msg(name, failed):
    return _es._not_all_deleted(name, failed)


_LIB_TRACK_TAG = re.compile(r"\s*\((?:track|disc track)\s*\d+\)", re.I)


def _name_rank(name):
    """How well a file stands for its game in a list (a .cue before its .bin)."""
    e = os.path.splitext(name)[1].lower()
    return (PRIMARY_ORDER.index(e) if e in PRIMARY_ORDER else 99, len(name))


def _holds(paths, src):
    src = os.path.normpath(src)
    return any(src == p or src.startswith(p.rstrip(os.sep) + os.sep) for p in paths)


def conversion_of(paths):
    """(why, running) when a conversion of these files is queued or running, else
    None: why is "Being compressed to CHD (40%)" or "Waiting to be compressed to RVZ"."""
    paths = [os.path.normpath(p) for p in paths]
    if not paths:
        return None
    state = _convert.conversions_state(recent=1)
    for name, task in state["queue"]:
        if isinstance(task, dict) and any(isinstance(s, str) and _holds(paths, s) for s in task.get("sources") or []):
            words = _convert.convert_words(task.get("mode"))
            cur = state["current"] if isinstance(state["current"], dict) else {}
            if cur.get("task") == name:
                pct = cur.get("pct")
                return "%s%s" % (words[3], " (%d%%)" % pct if isinstance(pct, (int, float)) else ""), True
            return words[4], False
    return None


# ----------------------------------------------------------- multi-disc

# "(CD32)" is Amiga CD32's platform tag and "(DVD5)"/"(DVD9)" a disc's type, never a disc number
DISC_RE = re.compile(r"\s*\((?!CD\s*32\)|DVD\s*[59]\))(?:Disc|Disk|Side|CD|DVD)\s*([0-9]{1,2}|[A-H])"
                     r"(?:\s*of\s*[0-9]{1,2})?\)", re.I)


def romm_game_files(rom):
    """The files of a RomM game that are the game on the box: the ones RomM
    calls the game, and a patch (.ips, .bps, .ppf...) lying beside them, which
    the emulator applies from there. A PS4 game kept as a package comes with its
    update and add-ons: they go into it as it's unpacked. RomM 5.5 calls a patch file a "patch"
    wherever it lies; RomM up to 5.4 called one beside the game a game file.
    Manuals, DLC, updates and whatever is in a patch/ folder stay on RomM."""
    gp = (rom.get("full_path") or "").rstrip("/")
    out = []
    for f in rom.get("files") or []:
        category = f.get("category")
        if category in (None, "game"):
            out.append(f)
        elif category == "patch" and gp:
            fp = (f.get("full_path") or "").rstrip("/")
            if fp == gp or os.path.dirname(fp) == gp:
                out.append(f)
    if _core.PLATFORM_MAP.get(rom.get("platform_slug"), rom.get("platform_slug")) in _pkg.PKG_SYSTEMS \
            and any((f.get("file_name") or "").lower().endswith(".pkg") for f in out):
        out += [f for f in _pkg.romm_pkg_extras(rom.get("files") or []) if f not in out]
    return out


def game_bytes(rom):
    """The size of what Download fetches: RomM's for the game, less what else it keeps in the game's folder (hacks,
    translations, updates, a soundtrack), which only a detail record tells."""
    files, whole = rom.get("files") or [], rom.get("fs_size_bytes") or 0
    game = romm_game_files(rom) if files else []
    return (sum(f.get("file_size_bytes") or 0 for f in game) or whole) if len(game) < len(files) else whole


def rom_is_folder(detail, files=None):
    """True when a RomM game is a folder (cue/bin set, GDI, a folder holding
    one file, per-disc subfolders...): some file of it lives at another path
    than the game itself. RomM's has_multiple_files / has_nested_single_file
    only count files directly in the folder, so a game whose files all sit in
    subfolders (Game/Game (Disc 1)/...) reports neither."""
    if detail.get("has_multiple_files") or detail.get("has_nested_single_file"):
        return True
    files = files if files is not None else (detail.get("files") or [])
    gp = (detail.get("full_path") or "").rstrip("/")
    return bool(files) and bool(gp) and any((f.get("full_path") or "").rstrip("/") != gp for f in files)


# After the disc tag, a tag in brackets either tells one release of the game from another, as it does
# anywhere in a name ("(Rev 1)", "(v1.1)", "(2M)", "(Unl)", "(Demo)", "(En,Fr)"), or it names the disc
# ("(Disc 2) (Summer)", "(Disc 1) (Game Disc)", "(Disc 2) (Bonus Disc) (Limited Edition)"). The first
# kind is a short known list; anything else there is the disc's own name and no part of the set's.
# An edition's name there ("(Disc 1) (Limited Edition)", "(Disc 2) (Limited Edition)") can't be told
# from a disc's by the name alone: pick_disc_set tells it by RomM having a disc number twice.
_REV_TAG = r"Rev\s*\w+|v\d[\w.]*|\d{1,2}[A-Z](?:\s*,\s*\d{1,2}[A-Z])*|Alt(?:\s*\d+)?"
_LANG = (r"(?:En|Ja|Fr|De|Es|It|Nl|Pt|Sv|No|Da|Fi|Zh|Ko|Pl|Ru|El|Cs|Hu|Tr|Ar|He|Ca)(?:-[A-Za-z]+)?")
_REV_TAG_RE = re.compile(r"\((?:%s)\)$" % _REV_TAG, re.I)
_RELEASE_TAG_RE = re.compile(
    r"\((?:(?i:%s|Unl|Demo|Beta(?:\s*\d+)?|Proto(?:type)?(?:\s*\d+)?|Possible Proto|Alpha(?:\s*\d+)?|Sample|Pirate"
    r"|Aftermarket|Kiosk[^()]*|Debug[^()]*|Promo[^()]*|Pre-?Production|Preview|Review[^()]*|Not for Resale"
    r"|Trial[^()]*|Taikenban[^()]*|\d{4}-\d\d-\d\d)"
    r"|%s(?:\s*[,+]\s*%s)*)\)$" % (_REV_TAG, _LANG, _LANG))
_PAREN_RE = re.compile(r"\s*\([^()]*\)")


def _disc_parts(name):
    """(what comes before the disc tag, its number, the tags after it that tell releases apart,
    the tags after it that name the disc, what else follows), None when name is no disc's."""
    m = DISC_RE.search(name or "")
    if not m:
        return None
    v = m.group(1)
    n = int(v) if v.isdigit() else ord(v.upper()) - ord("A") + 1
    release, labels = [], []

    def take(t):
        tag = t.group(0).strip()
        if _RELEASE_TAG_RE.match(tag) or {x.strip().lower() for x in tag[1:-1].split(",")} <= _REGION_TAGS:
            release.append(tag)
            return t.group(0)
        labels.append(tag)
        return ""
    return name[:m.start()], n, release, labels, _PAREN_RE.sub(take, name[m.end():])


def disc_info(name):
    """("Base Name (USA)", n) for "Base Name (USA) (Disc 2)"; None when not a disc. Two discs with
    the same base are of one set: a tag that only names the disc ("(Disc 2) (Summer)") is no part
    of it, one that tells releases apart ("(Disc 2) (Rev 1)") is."""
    p = _disc_parts(name)
    if not p:
        return None
    return re.sub(r"\s{2,}", " ", (p[0] + p[4]).strip()), p[1]


def disc_labels(name):
    """The tags that name a disc of a set, in its own name: ["(Summer)"]."""
    p = _disc_parts(name)
    return p[3] if p else []


def _disc_loose(name):
    """What two discs share when only a revision tells them apart ("(Disc 1) (Rev 1)" beside the one
    "(Disc 2)" both revisions play with): the base without those tags."""
    p = _disc_parts(name)
    rest = _PAREN_RE.sub(lambda t: "" if _REV_TAG_RE.match(t.group(0).strip()) or t.group(0).strip() in p[3]
                         else t.group(0), name[DISC_RE.search(name).end():])
    return re.sub(r"\s{2,}", " ", (p[0] + rest).strip()).lower()


def strip_tags(name):
    return re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", name or "").strip().lower()


def find_disc_set(api, rom):
    """Every disc of the set `rom` belongs to, in disc order: [(n, rom)].
    Candidates come from RomM's siblings and a title search on the same
    platform; pick_disc_set says which of them are its set.
    Returns (discs, missing_numbers) or (None, None) if `rom` isn't a disc."""
    me = disc_info(rom.get("fs_name_no_ext") or "")
    if not me:
        return None, None
    loose = _disc_loose(rom.get("fs_name_no_ext") or "")
    pid = rom.get("platform_id")
    cands = {rom["id"]: rom}
    title = strip_tags(me[0]) or me[0]
    try:
        for r in api.roms(platform_ids=[pid], search=title, limit=250).get("items", []):
            cands.setdefault(r["id"], r)
    except _core.RommError:
        pass
    try:
        more = []
        for sib in (api.rom(rom["id"]).get("sibling_roms") or []):
            if sib.get("id") not in cands:
                name = sib.get("fs_name_no_ext") or ""
                if disc_info(name) and _disc_loose(name) == loose:
                    more.append(sib["id"])
        cands.update(api.roms_by_id(more, some=True))      # (one RomM fails on doesn't take those before it along)
    except _core.RommError:
        pass
    found = pick_disc_set(rom, cands.values())
    if len(found[0]) < 2 or found[1]:
        # RomM's search can miss a game it lists (its index is one step behind, or stuck): the games
        # listed beside this one by name are asked for too before a disc is called missing
        for r in _named_alike(api, rom):
            cands.setdefault(r["id"], r)
        found = pick_disc_set(rom, cands.values())
    return found


def _named_alike(api, rom, page=250, pages=8):
    """The games of rom's platform that RomM's list, in name order, holds under rom's own name:
    read from where its first letter starts (RomM's letter index), a few pages at the most."""
    pid, name = rom.get("platform_id"), rom.get("name") or ""
    key = (rom.get("name_sort_key") or name).lower()
    if not key:
        return []
    out = []
    try:
        index = api.roms(platform_ids=[pid], limit=1, char_index=True).get("char_index") or {}
        offset = index.get(key[0], index.get("#", 0) if not key[0].isalpha() else None)
        if offset is None:
            return []
        for _ in range(pages):
            items = api.roms(platform_ids=[pid], offset=offset, limit=page).get("items") or []
            for r in items:
                if (r.get("name") or "").lower() == name.lower():
                    out.append(r)
            last = items[-1] if items else None
            if not last or len(items) < page or (last.get("name_sort_key") or last.get("name") or "").lower() > key:
                break
            offset += page
    except (_core.RommError, TypeError, ValueError, AttributeError):
        pass
    return out


def pick_disc_set(rom, cands):
    """The set of disc `rom` among cands (rom records of any games): ([(n, rom)] in disc order,
    the numbers missing), (None, None) when rom is no disc.

    Its discs are those of its platform with its base name (disc_info: the same title, region and
    release, whatever each disc is itself called). Where RomM has a number twice, the copy named
    most like the one picked wins, and the discs of another edition are left out (the tags after the
    disc tag that several numbers carry: "(Limited Edition)" discs are one set, the plain ones
    another), then the same way of writing the number ("Disc 01" and "Disc 1" never mix). A
    number still missing is filled by a disc only a revision tells apart ("(Disc 1) (Rev 1)" plays
    with the one "(Disc 2)" RomM has), never by a demo or a prototype."""
    mine = rom.get("fs_name_no_ext") or ""
    me = disc_info(mine)
    if not me:
        return None, None
    base, loose, pid = me[0].lower(), _disc_loose(mine), rom.get("platform_id")

    def tag_style(name):
        m = DISC_RE.search(name)
        g = m.group(0)                     # "(Disc 01)" vs "(Disc 1)": the digit count is the style
        return (g[:m.start(1) - m.start(0)] + "#" * len(m.group(1)) + g[m.end(1) - m.start(0):]).strip().lower()

    def tags(name):
        return {t.lower() for t in _disc_parts(name)[2] + _disc_parts(name)[3]}
    style, my_tags = tag_style(mine), tags(mine)

    def rank(r):
        name = r.get("fs_name_no_ext") or ""
        theirs = tags(name)
        return (-len(theirs & my_tags), len(theirs - my_tags), tag_style(name) != style, r["id"])
    exact, near, family = {}, {}, []
    for r in cands:
        name = r.get("fs_name_no_ext") or ""
        d = disc_info(name)
        if not d or r.get("platform_id") != pid or r["id"] == rom["id"]:
            continue
        if r.get("missing_from_fs") is True:
            continue                     # RomM has no file for that disc any more: told as one it lacks
        into = exact if d[0].lower() == base else near if _disc_loose(name) == loose else None
        if into is not None:
            family.append((r, name, d, into))
    # Two editions of the game ("(Disc 1)", "(Disc 2)" and "(Disc 1) (Limited Edition)", "(Disc 2)
    # (Limited Edition)", "(Disc 3) (Limited Edition)") share a base. They show by a disc number
    # being there twice; then a tag that more than one number carries is an edition's, not a disc's
    # own name, and only the discs with the picked one's are its set.
    numbers = [me[1]] + [d[1] for _, _, d, into in family if into is exact]
    edition = set()
    if len(set(numbers)) < len(numbers):
        on = {}
        for name, n in [(mine, me[1])] + [(name, d[1]) for _, name, d, _ in family]:
            for t in disc_labels(name):
                on.setdefault(t.lower(), set()).add(n)
        edition = {t for t, ns in on.items() if len(ns) > 1}
    of = lambda name: {t.lower() for t in disc_labels(name)} & edition        # noqa: E731
    for r, name, d, into in family:
        if of(name) != of(mine):
            continue
        if d[1] not in into or rank(r) < rank(into[d[1]]):
            into[d[1]] = r
    discs = dict(near)
    discs.update(exact)
    discs[me[1]] = rom                                # always the one actually picked
    ordered = sorted(discs.items())
    first = 0 if 0 in discs else 1                    # some sets have a "Disc 0"
    missing = [n for n in range(first, max(discs) + 1) if n not in discs]
    return ordered, missing


def disc_group(platform_slug, discs, title=None):
    """The group record a disc set's jobs share. Its base names the playlist: the set's own name,
    with a tag every one of its discs carries after the disc tag ("(Limited Edition)")."""
    names = [r.get("fs_name_no_ext") or "" for _, r in discs]
    base = disc_info(names[0])[0]
    every = [t for t in disc_labels(names[0]) if all(t.lower() in [x.lower() for x in disc_labels(n)] for n in names[1:])]
    if len(names) > 1 and every:
        base = "%s %s" % (base, " ".join(every))
    return {"id": "%s:%s" % (platform_slug, base.lower()), "base": base,
            "title": title or re.sub(r"\s*[\(\[].*$", "", base) or base,
            "rom_ids": [r["id"] for _, r in discs]}


# ------------------------------------------------ versions (rom hacks, translations, revisions)

_TAG_RE = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]")
# what a file name calls its region; the screens show RomM's, and ES has its flag
_REGION_CODES = {"u": "usa", "us": "usa", "e": "europe", "eu": "europe", "j": "japan", "jp": "japan", "w": "world",
                 "au": "australia", "br": "brazil", "ca": "canada", "ch": "china", "cn": "china", "fr": "france", "f": "france",
                 "g": "germany", "de": "germany", "s": "spain", "es": "spain", "i": "italy", "it": "italy", "kr": "korea",
                 "k": "korea", "ue": "usa,europe", "ju": "japan,usa", "jue": "japan,usa,europe"}
_REGION_TAGS = frozenset(_REGION_CODES) | frozenset((
    "usa", "europe", "japan", "world", "australia", "brazil", "canada", "china", "france", "germany", "spain", "italy",
    "korea", "netherlands", "sweden", "uk", "asia", "taiwan", "hong kong", "russia", "scandinavia", "latin america",
    "unknown"))


# "En,Fr,De" and "Rev 1" say nothing more where the region already tells two releases apart
_PLAIN_TAG_RE = re.compile(r"(?:[A-Z][a-z](?:-[A-Za-z]+)?(?:\s*[,+]\s*[A-Z][a-z](?:-[A-Za-z]+)?)*|Rev\s*\w+"
                           r"|Unl|Aftermarket|Digital|SGB Enhanced|GB Compatible|Rumble Version)$")


def _plain(s):
    """Letters and digits only, no accents: "Pokémon: X" and "Pokemon - X" are the same title."""
    s = unicodedata.normalize("NFKD", s or "").lower().replace("&", "and")
    return "".join(c for c in s if c.isalnum())


def _version_tags(stem):
    """(its region tags, its other tags in order) of a file name; a disc's number is neither."""
    regions, rest = set(), []
    for m in _TAG_RE.finditer(DISC_RE.sub("", stem or "")):
        tag = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
        parts = {t.strip().lower() for t in tag.split(",")}
        if m.group(1) is not None and parts <= _REGION_TAGS:
            for t in parts:
                regions |= set(_REGION_CODES.get(t, t).split(","))
        elif tag and tag != "!":
            rest.append(tag)
    return frozenset(regions), rest


def version_label(rom):
    """What tells a game from RomM's other versions of it (sibling_roms) with the same title: the
    tags of its file name ("T+Eng", "Subset - Bonus"; "Rev 1" and languages only beside one of the
    same region), or the file's own title when that's what differs. "" for a game that needs none. Kept on the record
    ("_version"), and by one slimmed for the queue, which has no siblings any more."""
    v = rom.get("_version")
    if not isinstance(v, str):
        v = _version_of(rom)
        if "sibling_roms" in rom:
            rom["_version"] = v
    return v


def _version_of(rom):
    stem = rom.get("fs_name_no_ext") or ""
    regions, tags = _version_tags(stem)
    disc, title, alike, same_region = disc_info(stem), _plain(rom.get("name")), [], False
    for s in rom.get("sibling_roms") or []:
        other = s.get("fs_name_no_ext") or ""
        d = disc_info(other)
        if disc and d and d[0].lower() == disc[0].lower():
            continue                                    # another disc of the same set
        if _plain(s.get("name")) == title:
            theirs = _version_tags(other)[0]
            alike.append(other)
            same_region = same_region or theirs == regions or not theirs or not regions
    if not alike and rom.get("is_identified") is not False:
        return ""                       # (RomM links no versions of a game it doesn't know: its tags say)
    shared = set.intersection(*(set(_version_tags(o)[1]) for o in alike)) if alike else set()
    tags = [t for t in tags if t not in shared]
    if not same_region:
        tags = [t for t in tags if not _PLAIN_TAG_RE.match(t)]
    mine = _TAG_RE.sub("", stem).strip()
    if same_region and _plain(mine) != title and any(_plain(_TAG_RE.sub("", o)) != _plain(mine) for o in alike):
        tags = [mine] + tags
    return ", ".join(_patch_name(t, title) if t.startswith("patched-") else t.replace("_", " ").strip() for t in tags)


def _patch_name(tag, title):
    """RomM's own patcher names its file "Game (patched-<patch file>)": the patch, less the words of
    its name that are the game's again ("Lorem_Quest_HardMode" of Lorem Quest: "HardMode")."""
    tag = tag[len("patched-"):].replace("_", " ").strip()
    words = (tag if " " in tag else tag.replace("-", " ")).split()          # "Lorem-Quest-English-v1.0" too
    rest = list(words)
    while rest and (not _plain(rest[0]) or _plain(rest[0]) in title):
        del rest[0]
    return " ".join(rest or words)


# -- versions kept inside a game's own folder: RomM files "Game/hack/X.gba" and "Game/translation/Y.gba"
#    with the game. Each is a game of its own here, under an id RomM has none of: minus its first file's.

VERSION_CATEGORIES = ("hack", "translation")
_PATCH_EXTS = frozenset({".ips", ".ups", ".bps", ".ppf", ".xdelta", ".aps"})
# the language a translation's file name gives: "T+Por1.0", "T-Eng", "Por", "Pt-BR"
_LANG_WORDS = {"en": "English", "eng": "English", "fr": "French", "fre": "French", "fra": "French", "de": "German",
               "ger": "German", "deu": "German", "es": "Spanish", "spa": "Spanish", "it": "Italian", "ita": "Italian",
               "pt": "Portuguese", "por": "Portuguese", "bra": "Portuguese", "ru": "Russian", "rus": "Russian",
               "pl": "Polish", "pol": "Polish", "nl": "Dutch", "dut": "Dutch", "sv": "Swedish", "swe": "Swedish",
               "ko": "Korean", "kor": "Korean", "zh": "Chinese", "chi": "Chinese", "el": "Greek", "gre": "Greek",
               "ar": "Arabic", "ara": "Arabic", "ja": "Japanese", "jap": "Japanese", "jpn": "Japanese"}


def _languages_in(stem):
    """RomM's names of the languages a translation's file name gives, [] when it gives none."""
    names = {v.lower(): v for v in _LANG_WORDS.values()}
    out = []
    for tag in _version_tags(stem)[1]:
        if tag.startswith("patched-"):                  # RomM's patcher: the patch file's name
            out += [names.get(w.lower()) for w in re.split(r"[\s_-]+", tag)]
            continue
        m = re.match(r"T[+-]\s*([A-Za-z]{2,3})", tag)
        for w in [m.group(1)] if m else re.split(r"[\s,+]+", tag):
            w = w.lower().split("-")[0]
            out.append(_LANG_WORDS.get(w) or names.get(w))
    out += [names.get(w.lower()) for w in re.split(r"[\s_]+", _TAG_RE.sub("", stem))]      # "English v1.0.sfc"
    return list(dict.fromkeys(x for x in out if x))


_SHEET_EXTS = (".cue", ".gdi", ".ccd", ".mds", ".toc")
_DISC_PARTS = (".bin", ".raw", ".img", ".wav", ".sub", ".sbi", ".mdf", ".ogg", ".mp3", ".flac", ".ape")


def _disc_stem(name):
    return _LIB_TRACK_TAG.sub("", _core.stem_of(name)).lower()


def inner_versions(rom):
    """The rom hacks and translations in a game's own folder, as records like RomM's (from its
    detail record: a list's has no files). One per file, per cue/bin set or per folder; a loose
    patch (.ips...) is no game. Their files go to the box under a name that says whose they are:
    "Game (English v1.0).sfc" for Game/translation/English v1.0.sfc."""
    top = (rom.get("full_path") or "").rstrip("/")
    if not top or (rom.get("id") or 0) < 0:
        return []
    groups, sheets = {}, {}
    for f in rom.get("files") or []:                    # the disc sheets right in hack/ or translation/
        path = f.get("full_path") or ""
        rel = path[len(top) + 1:].split("/")
        if path.startswith(top + "/") and len(rel) == 2 and rel[1].lower().endswith(_SHEET_EXTS):
            sheets.setdefault(rel[0], []).append(_disc_stem(rel[1]))
    for f in rom.get("files") or []:
        path, name = f.get("full_path") or "", f.get("file_name") or ""
        cat = str(f.get("category")).lower()
        if cat not in VERSION_CATEGORIES or not f.get("id") or not path.startswith(top + "/"):
            continue
        parts = path[len(top) + 1:].split("/")
        low = name.lower()
        if len(parts) < 2 or in_progress_name(name) or os.path.splitext(low)[1] in _PATCH_EXTS:
            continue
        if len(parts) == 2:
            if low.endswith(".m3u") or not is_game_name(name) and not low.endswith((".p8.png", ".vx.png")):
                continue                                # (discs side by side: the app makes their playlist)
            here = sheets.get(parts[0]) or []
            if here and low.endswith(_SHEET_EXTS + _DISC_PARTS):
                # a disc's sheet and its tracks: those called like it, and all of them beside the only one
                key = (cat, parts[0], "", here[0] if len(set(here)) == 1 else _disc_stem(name))
            else:
                key = (cat, parts[0], "", low)
        else:
            key = (cat, parts[0], parts[1], "")
        groups.setdefault(key, []).append(f)
    # the names other versions have: two games of one name would be one on the box
    out, taken = [], {(s.get("fs_name_no_ext") or "").lower() for s in rom.get("sibling_roms") or []}
    for (cat, folder, sub, _), files in sorted(groups.items()):
        if not any(is_game_name(f["file_name"]) for f in files) and sub:
            continue                                    # a folder of notes or pictures
        out.append(_inner_version(rom, top, cat, folder, sub, files, taken))
    ids = [{"id": r["id"], "name": rom.get("name"), "fs_name_no_ext": r["fs_name_no_ext"], "_version": r["_version"]}
           for r in out]
    me = {"id": rom["id"], "name": rom.get("name"), "fs_name_no_ext": rom.get("fs_name_no_ext")}
    for r in out:
        r["sibling_roms"] = [me] + list(rom.get("sibling_roms") or []) + [s for s in ids if s["id"] != r["id"]]
    return out


# what RomM says about the base game's file, not about another version of it
_BASE_ONLY = ("_version", "_members", "_es_media", "_extras", "revision", "ra_id", "merged_ra_metadata", "has_soundtrack")


def _inner_version(rom, top, cat, folder, sub, files, taken):
    files = sorted((dict(f, category="game") for f in files), key=lambda f: (f.get("full_path") or "").lower())
    one = files[0] if len(files) == 1 and not sub else None
    first = next((f for f in files if f["file_name"].lower().endswith((".m3u",) + _SHEET_EXTS)), files[0])
    own = sub or _core.stem_of(first["file_name"])      # what its maker called it
    ext = first["file_name"][len(own):] if one else ""
    base = rom.get("fs_name_no_ext") or rom.get("fs_name") or rom.get("name") or ""
    title = _plain(_TAG_RE.sub("", base))
    word = cat.capitalize()
    # always the game's whole name first, so no other game's version has it: then what its own says beyond that
    head, plain_title = _TAG_RE.sub("", own).strip(), _TAG_RE.sub("", base).strip()
    if plain_title and head.lower().startswith(plain_title.lower()):
        head = head[len(plain_title):].strip(" -_")
    has = {m.group(0).lower() for m in _TAG_RE.finditer(base)}
    extra = [m.group(0) for m in _TAG_RE.finditer(own) if m.group(0).lower() not in has]
    discs = [t for t in extra if DISC_RE.search(t)]
    extra = [t for t in extra if t not in discs and not {x.strip().lower() for x in t[1:-1].split(",")} <= _REGION_TAGS]
    says = (["(%s)" % re.sub(r"\s+", " ", head)] if head else []) + extra or ["(%s)" % word]
    name = " ".join([base] + says + discs)
    if name.lower() in taken:
        name = "%s (%s %d)" % (name, word, min(f["id"] for f in files))
    taken.add(name.lower())
    # its label: the words its name has beyond the game's, and its tags but those the game has too
    left = _patch_name("patched-" + _TAG_RE.sub("", own), _plain(rom.get("name")) + " " + title)
    tags = [_patch_name(t, _plain(rom.get("name")) + " " + title) if t.startswith("patched-") else t.replace("_", " ")
            for t in _version_tags(own)[1] if t not in _version_tags(base)[1]]
    said = [left] if left and _plain(left) not in (title, _plain(rom.get("name"))) else []
    out = {k: v for k, v in rom.items() if k not in _BASE_ONLY}
    out.update({
        "id": -min(f["id"] for f in files), "_of": rom["id"], "_kind": cat, "_version": ", ".join(said + tags) or word,
        "fs_name": name + ext, "fs_name_no_ext": name, "fs_extension": ext.rpartition(".")[2], "files": files,
        "full_path": one["full_path"] if one else "/".join([top, folder] + ([sub] if sub else [])),
        "fs_size_bytes": sum(f.get("file_size_bytes") or 0 for f in files),
        "has_multiple_files": len(files) > 1, "has_nested_single_file": False,
        "languages": (_languages_in(own) or rom.get("languages") or []) if cat == "translation" else rom.get("languages") or []})
    for k in ("crc_hash", "md5_hash", "sha1_hash", "ra_hash", "chd_sha1_hash"):
        out[k] = one.get(k) if one else None
    # gone when RomM has lost a file of its own, or the whole game (not: a file of the base game only)
    out["missing_from_fs"] = any(f.get("missing_from_fs") is True for f in files) or (
        rom.get("missing_from_fs") is True and not rom.get("_lost_file"))
    out.pop("_lost_file", None)
    return out


def content_path(rom, files):
    """Where RomM gives out a game that is one file."""
    if rom["id"] < 0:                                   # a version inside a game's folder: its file
        return "/api/roms/%d/files/content/%s" % (files[0]["id"], _core.url_part(files[0]["file_name"]))
    return "/api/roms/%d/content/%s" % (rom["id"], _core.url_part(rom["fs_name"]))


def other_versions(rom):
    """The ids of RomM's other versions of the game: its siblings there, the other discs of its own
    set aside, and those in its own folder (inner_versions: when rom is its detail record)."""
    disc = disc_info(rom.get("fs_name_no_ext") or "")
    out = []
    for s in rom.get("sibling_roms") or []:
        d = disc_info(s.get("fs_name_no_ext") or "")
        if s.get("id") and not (disc and d and d[0].lower() == disc[0].lower()):
            out.append(s["id"])
    return out + [r["id"] for r in inner_versions(rom)]


def copies_here(rom, here):
    """The ids of RomM's other versions of rom that are on the box when rom itself isn't (else none), as RomM
    lists them. here(record): Library.here_test's for rom's system (a version is on its platform); another disc
    of rom's own set is no other version (other_versions)."""
    if not rom.get("sibling_roms") or here(rom):
        return []
    ids = set(other_versions(rom))
    return [s["id"] for s in rom["sibling_roms"]
            if s.get("id") in ids and s["id"] >= 0 and s.get("fs_name_no_ext") and
            here({"id": s["id"], "fs_name": s.get("fs_name"), "fs_name_no_ext": s["fs_name_no_ext"]})]


def copy_here(rom, here):
    """The first of copies_here, else None."""
    return next(iter(copies_here(rom, here)), None)


def version_kind(rom):
    """"Rom hack" or "Translation" for one RomM files as such (inner_versions), else ""."""
    return {"hack": _i18n.tr("Rom hack"), "translation": _i18n.tr("Translation")}.get(rom.get("_kind"), "")


def _regions_of(stem):
    """"Japan" or "USA/Europe": the regions a file name gives, in its order."""
    out = []
    for m in _TAG_RE.finditer(stem or ""):
        parts = [t.strip().lower() for t in (m.group(1) or "").split(",")]
        if set(parts) <= _REGION_TAGS:
            out += [r for p in parts for r in _REGION_CODES.get(p, p).split(",")]
    return "/".join(r.upper() if r in ("usa", "uk") else r.title() for r in dict.fromkeys(out))


def _version_name(r, rom, family):
    """What to call r beside rom, the game on the screen: only what differs. Its label, its region when that's
    another, its title when that's another, "Original" for the one all that is missing from."""
    title = _plain(rom.get("name"))
    if _plain(r.get("name")) != title:
        return game_title(r)
    label, stem = version_label(r), r.get("fs_name_no_ext")
    mine = _version_tags(stem)[0]
    if label:
        other = mine and mine != _version_tags(rom.get("fs_name_no_ext"))[0]
        return "%s, %s" % (_regions_of(stem), label) if other else label
    if any(_version_tags(o.get("fs_name_no_ext"))[0] != mine for o in family if _plain(o.get("name")) == title):
        return _regions_of(stem) or _i18n.tr("Original")
    return _i18n.tr("Original")


def _one_per_set(roms):
    """The versions, a disc set as its first disc."""
    best = {}
    for r in roms:
        d = disc_info(r.get("fs_name_no_ext") or "")
        key = d[0].lower() if d else r["id"]
        if key not in best or d[1] < best[key][0]:
            best[key] = (d[1] if d else 0, r)
    return [r for _, r in best.values()]


def version_names(rom, limit):
    """(the names of the first limit other versions, how many there are), those in its own folder first."""
    inner = sorted(inner_versions(rom), key=lambda r: game_title(r).lower())         # (as Api.versions has them)
    ids = set(other_versions(rom)) - {r["id"] for r in inner}
    sibs = [s for s in rom.get("sibling_roms") or [] if s.get("id") in ids]
    others = _one_per_set(inner + sorted(sibs, key=lambda s: s["id"] >= 0 and s["id"] != rom.get("_of")))
    family = [rom] + others
    names = []
    for r in others[:limit]:
        if "sibling_roms" not in r:                     # (a sibling as RomM lists it: its own are the others)
            r = dict(r, sibling_roms=[o for o in family if o["id"] != r["id"]])
        names.append(_version_name(r, rom, family))
    return list(dict.fromkeys(names)), len(others)      # (two copies of one version: named once, counted)


def version_rows(rom, roms):
    """[(record, name)] of a game's versions (Api.versions), a disc set as one (rom's own as rom)."""
    disc = disc_info(rom.get("fs_name_no_ext") or "")
    mine = [r for r in roms if r["id"] == rom["id"]]
    rest = [r for r in roms if r["id"] != rom["id"] and not (
        disc and (disc_info(r.get("fs_name_no_ext") or "") or ("",))[0].lower() == disc[0].lower())]
    keep = {r["id"] for r in mine + _one_per_set(rest)}
    roms = [r for r in roms if r["id"] in keep]
    names = [_version_name(r, rom, roms) for r in roms]
    return [(r, n if names.count(n) == 1 else r.get("fs_name_no_ext") or n) for r, n in zip(roms, names)]


def game_title(rom):
    """RomM's title, with what tells this version from the others (version_label)."""
    name, v = rom.get("name") or rom.get("fs_name_no_ext") or "", version_label(rom)
    return _labelled(name, v)


def _labelled(name, label):
    """The title with its label, unless its last words say that already."""
    said = re.findall(r"\w+", name.lower())
    words = re.findall(r"\w+", label.lower())
    return "%s (%s)" % (name, label) if label and said[len(said) - len(words):] != words else name


def set_title(rom):
    """A disc set's title, from one of its discs: the game's, without the disc's number."""
    name = rom.get("name") or rom.get("fs_name_no_ext") or ""
    d = disc_info(name)
    label = version_label(rom)
    if label.lower() in {t[1:-1].lower() for t in disc_labels(rom.get("fs_name_no_ext") or "")}:
        label = ""                       # what this one disc is called ("Spring") isn't the set's
    return _labelled(d[0] if d else name, label)


PRIMARY_ORDER = [".m3u", ".chd", ".gdi", ".cue", ".cdi", ".iso", ".rvz"]


def primary_path(system, paths, es):
    """The one file ES lists for a rom made of `paths` (files or folders)."""
    exts = es.get(system)
    cands = []
    for p in paths:
        if p.lower().endswith(_pkg.PKG_FOLDER) and os.path.isdir(p):      # (tens of thousands of files: not walked)
            cands += [q for q in [_pkg.pkg_launcher(p)] if os.path.isfile(q)]
        elif os.path.isdir(p):
            for dp, dns, fns in os.walk(p):
                inner = [d for d in dns if os.path.splitext(d)[1].lower() in FOLDER_GAME_EXTS]
                dns[:] = [d for d in dns if d not in inner]          # "Game/Game.ps4": one game, not its files
                cands += [os.path.join(dp, f) for f in fns + inner]
                cands += [q for q in (_pkg.pkg_launcher(os.path.join(dp, d)) for d in inner if d.lower().endswith(_pkg.PKG_FOLDER))
                          if os.path.isfile(q)]
        elif os.path.exists(p):
            cands.append(p)
    if exts is not None:
        cands = [c for c in cands if os.path.splitext(c)[1].lower() in exts]
    cands = [c for c in cands if not c.lower().endswith(".m3u")] or cands
    if not cands:
        return None

    def key(c):
        e = os.path.splitext(c)[1].lower()
        return (PRIMARY_ORDER.index(e) if e in PRIMARY_ORDER else 99, len(c), c)   # (the name last: never the drive's own order)
    return sorted(cands, key=key)[0]


def play_target(library, rom, system, es=None):
    """What EmulationStation would start for a game on the box: (path, None),
    or (None, why not now). The path is the one ES lists: a multi-disc set's
    .m3u, a game folder ES lists as one game (a PS3 .ps3 folder), else the
    game's primary file (.chd, .rvz, .zar, .wua... once converted). Never a
    game whose conversion is queued or running: its files are about to be
    replaced. es: {system: extensions} (load_es_systems() when None)."""
    paths = [os.path.normpath(p) for p in library.paths_for(rom, system)]
    if not paths:
        return None, _i18n.tr("It isn't on this box")
    busy = conversion_of(paths)
    if busy:
        return None, _i18n.tr("%s: it plays once that's done") % busy[0]
    es = es if es is not None else _es.load_es_systems()
    exts = es.get(system)
    accepts = (lambda p: exts is None or os.path.splitext(p)[1].lower() in exts)
    m3u = [p for p in paths if p.lower().endswith(".m3u") and os.path.isfile(p) and accepts(p)]
    if m3u:
        return m3u[0], None
    group = library.group_for(rom["id"])
    if group and (exts is None or ".m3u" in exts):
        for rid in group.get("rom_ids") or []:
            if not library.paths_for({"id": rid, "fs_name": None, "fs_name_no_ext": None}, system):
                return None, _i18n.tr("Its other discs aren't on the box yet")
    for p in paths:                      # "Game.ps3", never "Dr. Mario (USA)" (". Mario (USA)" isn't one)
        ext = os.path.splitext(p)[1].lower()
        if os.path.isdir(p) and ext and (ext in exts if exts is not None else ext in FOLDER_GAME_EXTS):
            return p, None
    prim = primary_path(system, paths, es)
    if prim:
        return prim, None
    why = _convert.not_unpacked(system, paths, _config.load_config())
    return None, why[:1].upper() + why[1:] if why else _i18n.tr("EmulationStation can't start these files")


RESOURCES = "/assets/romm/resources/"


def resource_path(p, exts=None):
    """A file RomM keeps in its resources, as a server path the app's session
    fetches ("/assets/romm/resources/roms/1/2/logo/logo.png"), or None. RomM's
    records give these as "roms/1/2/..." (ss_metadata's *_path, path_video) or
    already under /assets/romm/resources/. Anything else (an upstream scraper
    URL, a path climbing out) is None: the app only ever asks RomM."""
    if not p or not isinstance(p, str) or "://" in p or p.startswith("//") or "\\" in p:
        return None
    p = p.split("?")[0].lstrip("/")
    if p.startswith(RESOURCES[1:]):
        p = p[len(RESOURCES) - 1:]
    if not p or ".." in p.split("/") or p.startswith("assets/"):
        return None
    if exts and not p.lower().endswith(tuple(exts)):
        return None
    return RESOURCES + p


def manual_path(rom):
    """Server path of the rom's manual PDF in RomM's assets, or None. (Never
    url_manual: that's the upstream scraper URL, not RomM.)"""
    return resource_path(rom.get("path_manual"), (".pdf",)) if rom.get("has_manual") else None


# ES's media tags RomM can fill beyond image (a screenshot) and thumbnail (the box art), and
# where RomM keeps each: its ScreenScraper media first, then what it read from a gamelist.xml
# or LaunchBox — the order RomM's own gamelist export uses. These *_path fields are files RomM
# stored itself (config.yml scan: media:), never the *_url ones (upstream links). ES's
# "marquee" is the game's logo (ES calls it Logo), "boxart" its alternative (3D) box.
ES_MEDIA_SOURCES = (
    ("marquee", (("ss_metadata", "logo_path"), ("ss_metadata", "marquee_path"),
                 ("gamelist_metadata", "marquee_path"))),
    ("titleshot", (("ss_metadata", "title_screen_path"), ("gamelist_metadata", "title_screen_path"))),
    ("boxart", (("ss_metadata", "box3d_path"), ("gamelist_metadata", "box3d_path"),
                ("launchbox_metadata", "box3d_path"))),
    ("boxback", (("ss_metadata", "box2d_back_path"), ("gamelist_metadata", "box2d_back_path"),
                 ("launchbox_metadata", "box2d_back_path"))),
    ("fanart", (("ss_metadata", "fanart_path"), ("gamelist_metadata", "fanart_path"))),
    ("cartridge", (("ss_metadata", "physical_path"), ("gamelist_metadata", "physical_path"))),
)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def _first(paths):
    return list(dict.fromkeys(p for p in paths if p))


def es_media(rom):
    """{ES media tag: RomM server paths, best first} for what RomM has of this
    game: image = its first screenshot (the cover when it has none), thumbnail
    = the box art (the cover, else ScreenScraper's 2D box), video, and the
    ES_MEDIA_SOURCES. Tags RomM has nothing for are left out. A record saved
    with the download queue carries this already ("_es_media")."""
    if isinstance(rom.get("_es_media"), dict):
        return rom["_es_media"]
    cover = rom.get("path_cover_large") or rom.get("path_cover_small")
    cover = cover if isinstance(cover, str) and cover.startswith("/") and not cover.startswith("//") \
        and ".." not in cover.split("?")[0].split("/") else None
    md = {k: rom.get(k) if isinstance(rom.get(k), dict) else {}
          for k in ("ss_metadata", "gamelist_metadata", "launchbox_metadata")}
    shots = [resource_path(p, IMAGE_EXTS) for p in (rom.get("merged_screenshots") or [])[:1]]
    out = {"image": _first(shots + [cover]),
           "thumbnail": _first([cover, resource_path(md["ss_metadata"].get("box2d_path"), IMAGE_EXTS)]),
           "video": _first([resource_path(rom.get("path_video"), (".mp4",))])}
    for tag, sources in ES_MEDIA_SOURCES:
        out[tag] = _first(resource_path(md[k].get(f), IMAGE_EXTS) for k, f in sources)
    return {k: v for k, v in out.items() if v}


EXTRA_ART = tuple(tag for tag, _ in ES_MEDIA_SOURCES)       # Settings, Metadata: Extra art


def es_video_max(cfg):
    """Bytes a game's video clip may take (Settings, Metadata, Videos); 0: no videos."""
    try:
        mb = int(_config.config_value(cfg, "es_video_mb"))
    except (TypeError, ValueError):
        mb = _config.DEFAULT_CONFIG["es_video_mb"]
    return max(0, mb) << 20


def es_pick(media, cfg):
    """es_media's tags as Settings' Metadata section asks for them: the box art as the
    image when asked (the thumbnail stays the box art), no video when they're off, no
    extra art when that is."""
    out = dict(media)
    if _config.config_value(cfg, "es_image") == "boxart" and out.get("thumbnail"):
        out["image"] = out["thumbnail"]
    if not es_video_max(cfg):
        out.pop("video", None)
    if not _config.config_value(cfg, "es_extra_art"):
        for tag in EXTRA_ART:
            out.pop(tag, None)
    return out


# -- media RomM offers that never arrives (a video over the size cap, a file that 404s):
# noted per game and tag, so Fill in game info stops listing the game as incomplete for
# it. A different file at RomM (a new path) or a cap it fits under is tried again.
SKIPS_MAX = 2000                  # games remembered (the oldest forgotten first)


def media_skips_path():
    return os.path.join(_core.DATA_DIR, "media-skipped.json")


def media_skips():
    """{"system/rom id": {tag: {"path": server path, "size": bytes or None}}}; notes
    of another shape (a hand edit, a damaged file) are left out."""
    try:
        with open(media_skips_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for key, game in (d.items() if isinstance(d, dict) else ()):
        if not isinstance(game, dict):
            continue
        game = {t: n for t, n in game.items() if isinstance(n, dict)
                and (n.get("size") is None or (isinstance(n["size"], int) and not isinstance(n["size"], bool)))}
        if game:
            out[key] = game
    return out


_SKIPS_LOCK = threading.Lock()


@contextlib.contextmanager
def _skips_locked():
    """media-skipped.json's read-modify-write, one at a time across threads and
    processes (the app and rb_finalize both note skips)."""
    import fcntl
    with _SKIPS_LOCK:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        with open(media_skips_path() + ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            yield


def _save_skips(d):
    while len(d) > SKIPS_MAX:
        del d[next(iter(d))]
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(media_skips_path(), d, sync=False)   # a note: lost, it costs one retry


def record_media_skip(system, rom_id, tag, path, size=None):
    """Note that `tag` for this game couldn't be fetched from `path` (size: it was
    over the video cap, that big; None: the file didn't come)."""
    if not rom_id:
        return
    with _skips_locked():
        d = media_skips()
        key = "%s/%s" % (system, rom_id)
        game = d.pop(key, None) or {}
        game[tag] = {"path": path, "size": size}
        d[key] = game
        _save_skips(d)


def clear_media_skip(system, rom_id, tag):
    """The tag came after all: forget its note."""
    if not rom_id:
        return
    key = "%s/%s" % (system, rom_id)
    if tag not in (media_skips().get(key) or {}):
        return                                         # the usual case: nothing to write
    with _skips_locked():
        d = media_skips()
        if tag in (d.get(key) or {}):
            del d[key][tag]
            if not d[key]:
                del d[key]
            _save_skips(d)


# -- a game's ES image that is only its box art again: versions before 0.11 gave ES the cover
# as the image, and Fill in game info then added the same cover as the thumbnail. ES names
# the files it is sent images/<stem>-image.<ext> and <stem>-thumb.<ext> (Batocera's scraper
# too); a new image under another extension leaves the old file behind.
ART_EXTS = (".png", ".jpg", ".jpeg", ".gif")


def es_art_files(sysdir, game_path, kind):
    """ES's files of one kind ("image", "thumb") for a game: images/<stem>-<kind>.<ext>."""
    stem = os.path.splitext(os.path.basename(game_path))[0]
    return [p for p in (os.path.join(sysdir, "images", "%s-%s%s" % (stem, kind, x)) for x in ART_EXTS)
            if os.path.isfile(p)]


ES_FILE_NAMES = {"thumbnail": "thumb", "boxart": "box"}     # its file name for these tags; the rest: the tag
ES_MEDIA_FILE_EXTS = {"video": (".mp4", ".avi", ".mkv", ".webm"), "manual": (".pdf", ".cbz")}


def es_media_file(sysdir, game_path, tag):
    """The file ES names for a game's media tag, when it's there: images/<stem>-<name>.<ext>
    (videos/, manuals/ for those); None otherwise."""
    stem = os.path.splitext(os.path.basename(game_path))[0]
    d = {"video": "videos", "manual": "manuals"}.get(tag, "images")
    for x in ES_MEDIA_FILE_EXTS.get(tag, ART_EXTS):
        p = os.path.join(sysdir, d, "%s-%s%s" % (stem, ES_FILE_NAMES.get(tag, tag), x))
        if os.path.isfile(p):
            return p
    return None


def es_media_file_here(sysdir, game_path, tag):
    return es_media_file(sysdir, game_path, tag) is not None


MADE_MEDIA_TAGS = ("image", "thumbnail", "video", "manual") + EXTRA_ART     # what a download fills


def es_named_media(sysdir, paths, tags=MADE_MEDIA_TAGS, any_entry=False):
    """{tag: [files]} of the media files there are under the names ES gives what it is sent
    for a game made of `paths` (images/<stem>-image.png, videos/<stem>-video.mp4...: the
    stem of each path), whoever put them there. any_entry: anything under such a name counts
    (a link, a broken one too, a folder): what's there is never written over or through."""
    stems = {os.path.splitext(os.path.basename(os.path.normpath(p)))[0] for p in paths if isinstance(p, str)}
    stems.discard("")
    out = {}
    for tag in tags:
        d = os.path.join(sysdir, {"video": "videos", "manual": "manuals"}.get(tag, "images"))
        for stem in sorted(stems):
            for x in ES_MEDIA_FILE_EXTS.get(tag, IMAGE_EXTS):
                f = os.path.join(d, "%s-%s%s" % (stem, ES_FILE_NAMES.get(tag, tag), x))
                if (os.path.lexists(f) if any_entry else os.path.isfile(f)) and f not in out.get(tag, ()):
                    out.setdefault(tag, []).append(f)
    return out


def their_media(rec):
    """The media files an install record says were the owner's when the app handed the game
    to ES (its gamelist entry's "theirs_media"), as normalised paths; none for an older record."""
    tm = ((rec or {}).get("meta") or {}).get("theirs_media") if isinstance((rec or {}).get("meta"), dict) else None
    return {os.path.normpath(f) for fs in (tm.values() if isinstance(tm, dict) else ())
            if isinstance(fs, list) for f in fs if isinstance(f, str)}


def game_media_files(sysdir, paths):
    """The media files ES keeps under the names it gives what the app sends it for a game
    made of `paths` (images/<stem>-image.png, videos/<stem>-video.mp4, manuals/...; the stem
    of each of its files), that nothing staying still uses: no other file or folder in the
    system folder has that stem (ES would name its media the same), and no other
    gamelist.xml entry names the file. A gamelist.xml that can't be read keeps them all.
    Media under any other name (a user's own) is never in it."""
    found = []
    for files in es_named_media(sysdir, paths).values():
        found += [(os.path.basename(f).rsplit("-", 1)[0], f) for f in files if f not in (g for _, g in found)]
    if not found:
        return []
    gone = {os.path.normpath(p) for p in paths}
    kept = set()
    for dp, dns, fns in os.walk(sysdir):
        if os.path.normpath(dp) == os.path.normpath(sysdir):
            dns[:] = [d for d in dns if d not in _core.GAMELIST_MEDIA_DIRS]
        system = os.path.basename(os.path.normpath(sysdir))
        for n, folder in [(n, False) for n in fns] + [(n, True) for n in dns]:
            q = os.path.normpath(os.path.join(dp, n))
            if q in gone or any(q.startswith(g + os.sep) for g in gone):
                continue
            # only a game still here shares its media's names: a folder kept for the user's
            # notes, or a note named like the game, doesn't
            if holds_game(q, system) if folder else is_game_name(n, system):
                kept.add(os.path.splitext(n)[0])
    found = [f for stem, f in found if stem not in kept]
    try:
        root = ET.parse(os.path.join(sysdir, "gamelist.xml")).getroot()
    except OSError:
        root = None
    except ET.ParseError:
        return []
    for g in root.findall("game") if root is not None else ():
        if os.path.normpath(os.path.join(sysdir, g.findtext("path") or "")) in gone:
            continue
        named = {os.path.normpath(os.path.join(sysdir, (c.text or "").strip())) for c in g if (c.text or "").strip()}
        found = [f for f in found if os.path.normpath(f) not in named]
    return found


def same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def image_is_thumb_again(sysdir, game_path):
    """True when one of the game's image files is the same file as one of its thumbnails:
    a sign ES's image is the box art twice (ES's own answer is the sure one)."""
    thumbs = es_art_files(sysdir, game_path, "thumb")
    return any(same_file(i, t) for i in es_art_files(sysdir, game_path, "image") for t in thumbs)


def wants_own_image(media):
    """The entry offers an image that isn't its box art (a screenshot, as Settings asks)."""
    img, thumb = (media or {}).get("image"), (media or {}).get("thumbnail")
    return bool(img) and bool(thumb) and img[0] != thumb[0]


def skipped_tags(entry, cfg, skips=None):
    """The entry's media tags a recorded skip still covers: the same first path at RomM,
    and (for a video over the cap) still bigger than today's cap."""
    skips = media_skips() if skips is None else skips
    noted = skips.get("%s/%s" % (entry.get("system"), entry.get("rom_id")))
    noted = noted if isinstance(noted, dict) else {}
    media = entry.get("media")
    out = set()
    for tag, paths in (media.items() if isinstance(media, dict) else ()):
        n = noted.get(tag)
        if isinstance(n, dict) and isinstance(paths, (list, tuple)) and paths and n.get("path") == paths[0]:
            size = n.get("size")
            if size is None or (isinstance(size, int) and size > es_video_max(cfg)):
                out.add(tag)
    man = noted.get("manual")
    if isinstance(man, dict) and entry.get("manual") and man.get("path") == entry["manual"]:
        out.add("manual")
    return out


# RomM's region and language names (its filename tags and providers) as the codes
# EmulationStation keeps. Regions: Batocera's ES shows a region's flag by its code
# (resources/flags/<code>.png: "us", "eu", "jp", "wr" for World, "es" Spain, "sw" Sweden...),
# so those codes where it has a flag, ScreenScraper's otherwise. Languages: ScreenScraper's
# codes, as Batocera's own scraper writes them ("en", "fr", "jp")
ES_REGIONS = {
    "usa": "us", "europe": "eu", "japan": "jp", "world": "wr", "australia": "au", "brazil": "br",
    "canada": "ca", "china": "cn", "england": "uk", "uk": "uk", "united kingdom": "uk", "france": "fr",
    "germany": "de", "greece": "gr", "holland": "nl", "netherlands": "nl", "italy": "it", "korea": "kr",
    "norway": "no", "russia": "ru", "spain": "es", "sweden": "sw", "portugal": "pt", "poland": "pl",
    "india": "in", "asia": "asi", "finland": "fi", "hong kong": "hk", "taiwan": "tw", "americas": "ame",
    "denmark": "dk", "new zealand": "nz", "oceania": "oce", "middle east": "mor", "turkey": "tr",
    "israel": "il", "czech republic": "cz", "hungary": "hu", "slovakia": "sk", "bulgaria": "bg",
    "chile": "cl", "peru": "pe", "kuwait": "kw",
}
ES_LANGS = {
    "english": "en", "french": "fr", "german": "de", "spanish": "es", "italian": "it",
    "japanese": "jp", "korean": "ko", "chinese": "zh", "dutch": "nl", "portuguese": "pt",
    "russian": "ru", "swedish": "sv", "danish": "da", "finnish": "fi", "norwegian": "no",
    "polish": "pl", "greek": "el", "arabic": "ar", "serbian": "sr",
}


def _codes(names, table):
    out = []
    for n in names or []:
        if not isinstance(n, str):
            continue
        low = n.strip().lower()
        c = table.get(low) or (low if low in table.values() else None)
        if c and c not in out:
            out.append(c)
    return out


def es_region(rom):
    """The game's region as ES keeps it ("us", "eu", "jp", "wr"...): the first
    of RomM's regions ES has a code for (not Unlicensed, Unknown...), or None."""
    return (_codes(rom.get("regions"), ES_REGIONS) or [None])[0]


def es_lang(rom):
    """The game's languages as ES keeps them ("en", "en,it"), or None."""
    return ",".join(_codes(rom.get("languages"), ES_LANGS)) or None


def ra_summary(rom):
    """(achievements, points) from RomM's RetroAchievements data, or None."""
    if not rom.get("ra_id"):
        return None
    ach = (rom.get("merged_ra_metadata") or {}).get("achievements") or []
    return len(ach), sum(int(a.get("points") or 0) for a in ach)


def gamelist_entry(rom, system, paths, manual=None, cfg=None):
    """What ES gets for the game, as Settings' Metadata section asks (cfg; its defaults
    without one). manual: given, overrides the Download manuals setting."""
    md = rom.get("metadatum") or {}
    fam = [f for f in (md.get("franchises") or []) if isinstance(f, str) and f.strip()]
    if manual is None:
        manual = bool(_config.config_value(cfg, "manuals"))
    tags = bool(_config.config_value(cfg, "es_tags"))
    return {
        "manual": manual_path(rom) if manual else None,
        "system": system, "paths": paths, "rom_id": rom["id"],
        "name": game_title(rom) if rom.get("name") else None, "desc": rom.get("summary"),
        "releasedate": md.get("first_release_date"),
        "genres": md.get("genres") or [],
        "developer": ", ".join(md.get("developers") or md.get("companies") or []),
        "publisher": ", ".join(md.get("publishers") or []),
        "players": md.get("player_count"),
        "rating": md.get("average_rating"),
        "region": es_region(rom) if tags else None, "lang": es_lang(rom) if tags else None,
        "family": fam[0] if fam and tags else None,
        "cover": rom.get("path_cover_large") or rom.get("path_cover_small"),
        "media": es_pick(es_media(rom), cfg),
    }


# -- a game under a new file name (conversions, a replaced broken copy)
def migrate_saves(system, old_path, new_path):
    """Copy saves/states keyed on the old file name to the new one. RetroArch
    keys on the stem ("Game (USA).srm"), PCSX2 states on the full basename
    ("Game (USA).iso.p2s"), so both forms are mapped."""
    root = os.path.join(_core.SAVES_ROOT, system)
    if not os.path.isdir(root):
        return 0
    ob, nb = os.path.basename(old_path), os.path.basename(new_path)
    pairs = [(ob, nb), (os.path.splitext(ob)[0], os.path.splitext(nb)[0])]
    pairs = [(o, n) for o, n in pairs if o != n]
    copied = 0
    for dp, _, fns in os.walk(root):
        for fn in fns:
            for o, n in pairs:
                if fn.startswith(o + "."):
                    dst = os.path.join(dp, n + fn[len(o):])
                    if not os.path.exists(dst):
                        # whole or not at all: a cut-short copy under the new name
                        # would never be redone and the emulator would load it
                        tmp = "%s.tmp-%d" % (dst, os.getpid())
                        try:
                            shutil.copy2(os.path.join(dp, fn), tmp)
                            _core.sync_file(tmp)
                            os.replace(tmp, dst)
                        except BaseException:
                            try:
                                os.remove(tmp)
                            except OSError:
                                pass
                            raise
                        copied += 1
                    break
    if copied:
        _core.log("saves: copied %d file(s) %s -> %s" % (copied, ob, nb))
    return copied


def fix_m3us(sysdir, old_to_new):
    """Point existing .m3u playlists at the new files. Returns m3us touched."""
    touched = []
    for dp, _, fns in os.walk(sysdir):
        for fn in fns:
            if not fn.lower().endswith(".m3u"):
                continue
            p = os.path.join(dp, fn)
            try:
                with open(p, errors="surrogateescape") as f:      # odd bytes in names survive as-is
                    lines = f.read().splitlines()
            except OSError:
                continue
            changed = False
            out = []
            for ln in lines:
                entry = _es.m3u_entry(ln)
                target = os.path.normpath(os.path.join(dp, entry)) if entry else ""
                if target in old_to_new:
                    out.append(_es.m3u_line(os.path.relpath(old_to_new[target], dp)))
                    changed = True
                else:
                    out.append(ln)
            if changed:
                try:
                    mode = os.stat(p).st_mode & 0o7777          # the owner's own playlist keeps its permissions
                except OSError:
                    mode = None
                _core.atomic_write_text(p, "\n".join(out) + "\n", errors="surrogateescape", mode=mode)
                if mode is not None:
                    try:
                        os.chmod(p, mode)                       # (the umask may have trimmed it)
                    except OSError:
                        pass
                touched.append(p)
    return touched


def fold_changes():
    """installed.json whole again with its logged changes in it (Library.fold): before a
    rollback, so the release it goes back to (which reads only installed.json) has every record."""
    return Library().fold()


def _fold_at_exit():
    if _core.STATE_PATH in _LOGGED:
        try:
            fold_changes()
        except Exception as e:                   # exiting anyway: the log stays, and this release reads it
            _core.log("installed.json fold at exit: %r" % e)


atexit.register(_fold_at_exit)
