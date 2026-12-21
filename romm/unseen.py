"""Games EmulationStation can't see."""
import contextlib
import errno
import os
import re
import subprocess
import zipfile

from . import (core as _core, config as _config, discs as _discs, es as _es, ps3 as _ps3, pkg as _pkg, convert as _convert,
               downloader as _downloader, library as _library, i18n as _i18n)


# ------------------------------------------------- games ES can't see

# EmulationStation lists only files whose extension is in the system's
# <extension> list (es_systems.cfg); anything else in roms/<system>/ is
# silently ignored. find_unseen() names those files and why.
# never games, whatever folder they sit in: notes, pictures, saves, Batocera's pad configs
UNSEEN_IGNORE = (".txt", ".nfo", ".diz", ".md", ".pdf", ".xml", ".htm", ".html", ".jpg", ".jpeg",
                 ".png", ".gif", ".bmp", ".webp", ".srm", ".sav", ".state", ".ini", ".log", ".db",
                 ".keys", ".p2k.cfg", ".sfv", ".md5", ".sha1", ".url", ".lnk",
                 # saves and memory cards; patches and cheats RetroArch applies beside a game
                 ".rtc", ".eep", ".fla", ".sra", ".mpk", ".dsv", ".mcr", ".mcd", ".p2s", ".sstate",
                 ".ips", ".ups", ".bps", ".ppf", ".xdelta", ".aps", ".cht")
# loose disc-image parts named like the game ES lists beside them (Game.ccd + Game.img/.sub)
UNSEEN_COMPANIONS = {".bin", ".img", ".sub", ".sbi", ".mdf", ".ecm"}
# housekeeping, never games: backups (gamelist.xml.bak-…, X.bak-gdi), parked or half-done files
UNSEEN_HOUSEKEEPING = (".disabled", ".sqlite", ".torrent", ".part", ".tmp", ".tmp.chd")
# launchers that list almost anything: never a reason to say "this belongs elsewhere"
UNSEEN_CATCH_ALL = {"ports", "pygame", "windows", "windows_installers", "steam", "flatpak", "lutris",
                    "epic", "heroic"}
UNSEEN_MAX_TO = 3      # .rvz: GameCube/Triforce/Wii; more (.bin, .iso) doesn't say which system
GC_MAGIC, WII_MAGIC = b"\xc2\x33\x9f\x3d", b"\x5d\x1c\x9e\xa3"


def gc_or_wii(path):
    """'gamecube' / 'wii' from a plain disc image's header (.iso/.gcm), else None."""
    try:
        with open(path, "rb") as f:
            h = f.read(0x20)
    except OSError:
        return None
    if h[0x1C:0x20] == GC_MAGIC:
        return "gamecube"
    if h[0x18:0x1C] == WII_MAGIC:
        return "wii"
    return None


def _unseen_why(kind, system, ext, to, path=None):
    if kind == "archive" and system == "ps3" and ext == ".zip" and path and _ps3.ps3_zip_is_disc(path):
        try:
            need = _ps3.ps3_check(path)
        except _ps3.Ps3Error as e:
            return _i18n.tr("PS3 disc in a zip: %s") % e
        except (OSError, zipfile.BadZipFile):
            return _i18n.tr("PS3 disc in a zip that can't be read")
        return _i18n.tr("PS3 disc in a zip: Unpack makes it a game folder") if need["plain"] else \
            _i18n.tr("PS3 disc in a zip: Unpack makes it a game folder (its disc key is here)")
    if system in _pkg.PKG_SYSTEMS and ext == ".pkg" and path:
        return _i18n.tr("PS4 package: %s") % (_convert.not_unpacked(system, [path], _config.load_config())
                                              or _i18n.tr("it isn't unpacked yet"))
    if kind == "archive":
        return _i18n.tr("%(system)s doesn't list %(ext)s — ES can't see it") % {"system": _es.system_name(system), "ext": ext}
    if kind == "wrong":
        names = "/".join([_es.system_name(s) for s in to[:3]] + (["…"] if len(to) > 3 else []))
        an = names[:1] in "AEIOU"
        if ext in _core.DISC_EXTS:
            return (_i18n.tr("an %(systems)s image in %(folder)s/") if an else _i18n.tr("a %(systems)s image in %(folder)s/")) % {"systems": names, "folder": system}
        return (_i18n.tr("an %(systems)s game in %(folder)s/") if an else _i18n.tr("a %(systems)s game in %(folder)s/")) % {"systems": names, "folder": system}
    if to:                               # "unknown" but other systems list it: too generic to pick one
        return _i18n.tr("%(system)s doesn't list %(ext)s — ES can't list it here") % {"system": _es.system_name(system), "ext": ext}
    return _i18n.tr("ES can't list this file: no system takes %s") % ext


def find_unseen(es, cancel=None):
    """Files in roms/<system>/ EmulationStation silently ignores: [{"system",
    "path", "kind", "ext", "to", "size", "why", "twin"}], by system then path. twin: for an
    archive, the file of the same name ES lists beside it (the game already here, or another of
    that name), else None.
    kind: "archive" (a .zip/.7z/.rar the system doesn't list: unpack it),
    "wrong" (a loose file in the system folder whose extension at most three
    other systems list: move it to one of "to"), "unknown" (no system lists it, only launchers like ports do, or so
    many do that it says nothing: .bin, .iso). Backups (.bak…), parked and
    numbered files are housekeeping, not findings. Local only, no hashing. Skipped: media
    folders, gamelist.xml, hidden and unfinished files, notes/pictures/saves,
    whatever ES lists (a folder ES lists as a game isn't entered), the tracks
    and discs a sheet or playlist names, a sheet whose tracks ES lists, the
    other files of a game folder that holds a game ES lists, and the inside of
    game folders on folder-game systems (PS3, ports…)."""
    out = []
    try:
        systems = sorted(os.listdir(_core.ROMS_ROOT))
    except OSError:
        return out
    for system in systems:
        exts = es.get(system)
        sysdir = os.path.join(_core.ROMS_ROOT, system)
        if exts is None or not os.path.isdir(sysdir) or os.path.islink(sysdir):
            continue
        folders = system in _library.FOLDER_GAME_SYSTEMS
        refs = set()
        for dp, dns, fns in os.walk(sysdir):
            if cancel is not None and cancel.is_set():
                return out
            top = dp == sysdir
            dns[:] = sorted(d for d in dns if not d.startswith(".") and d not in _core.MEDIA_DIRS
                            and not folders and os.path.splitext(d)[1].lower() not in exts
                            and not d.lower().endswith(_pkg.PKG_FOLDER) and not _pkg.is_dlc_folder(os.path.join(dp, d), system)
                            and not os.path.islink(os.path.join(dp, d)))
            names = [n for n in fns if not n.startswith(".")]
            listed = [n for n in names if os.path.splitext(n)[1].lower() in exts]
            if listed and not top:
                continue                         # a game folder: the rest are its own files
            sheets = {}
            for n in names:
                if n.lower().endswith((".cue", ".gdi", ".m3u")):
                    p = os.path.join(dp, n)
                    try:                         # a link to a drive not mounted, or deleted meanwhile
                        srcs = [os.path.normpath(q) for q in
                                (_es.m3u_paths(p) if n.lower().endswith(".m3u") else _discs.sheet_sources(p))]
                    except OSError:
                        srcs = []
                    sheets[n] = srcs
                    refs.update(srcs)
            stems = {os.path.splitext(n)[0].lower() for n in listed}
            for n in sorted(names):
                low = n.lower()
                ext = os.path.splitext(low)[1]
                if not ext or ext in exts or low in ("gamelist.xml", "_info.txt") or ".bak" in low \
                        or low.endswith(UNSEEN_IGNORE + UNSEEN_HOUSEKEEPING) or ext[1:].isdigit() \
                        or re.search(r"\.state(\d+|\.auto)?$", low):          # save states: .state1, .state.auto
                    continue
                p = os.path.join(dp, n)
                if os.path.normpath(p) in refs or os.path.islink(p):
                    continue
                if ext in UNSEEN_COMPANIONS and os.path.splitext(low)[0] in stems:
                    continue
                if any(os.path.splitext(q)[1].lower() in exts for q in sheets.get(n, ())):
                    continue                     # ES lists its tracks (PS2 lists .bin, not .cue)
                if ext in _core.ARCHIVE_EXTS:
                    kind, to = "archive", []
                else:
                    to = sorted(s for s, e in es.items()
                                if s != system and s not in UNSEEN_CATCH_ALL and ext in e)
                    if {"gamecube", "wii"} <= set(to) and ext in (".iso", ".gcm"):
                        hw = gc_or_wii(p)
                        to = [hw] if hw else to
                    to.sort(key=lambda s: not os.path.isdir(os.path.join(_core.ROMS_ROOT, s)))   # on the box first
                    kind = "wrong" if top and 0 < len(to) <= UNSEEN_MAX_TO else "unknown"   # in a folder: part of a set
                try:
                    size = os.path.getsize(p)
                except OSError:
                    continue
                why = _unseen_why(kind, system, ext, to, p)
                # the same game already here in a form ES lists (Game.chd beside Game.zip)
                twin = next((q for q in sorted(listed) if kind == "archive"
                             and os.path.splitext(q)[0].lower() == os.path.splitext(low)[0]), None)
                if twin:
                    why = _i18n.tr("same name as %s here") % twin
                out.append({"system": system, "path": p, "kind": kind, "ext": ext,
                            "to": to if kind == "wrong" else [], "size": size, "why": why, "twin": twin})
    return out


def archive_contents(dl, path):
    """[(member name, size or None)] of a .zip/.7z/.rar, for the confirm."""
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            return [(_downloader.archive_member_path(i.filename), i.file_size) for i in z.infolist()
                    if not _downloader.archive_member_path(i.filename).endswith("/")]
    out, name = [], None
    res = subprocess.run([dl._7z(), "l", "-slt", "-ba", path], capture_output=True, text=True,
                         errors="replace").stdout
    for line in res.splitlines() + [""]:
        if line.startswith("Path = "):
            name, size, folder = line[7:], None, False
        elif line.startswith("Size = ") and name is not None:
            size = int(line[7:]) if line[7:].strip().isdigit() else None
        elif line.startswith("Folder = +"):
            folder = True
        elif not line.strip() and name is not None:
            if not folder:
                out.append((_downloader.archive_member_path(name), size))
            name = None
    return out


def _recorded(library, paths):
    """True when an install record (ours: installed.json) holds one of paths."""
    recs = library.snapshot().values()
    return any(p in (rec.get("paths") or []) for rec in recs for p in paths)


def unpack_unseen(dl, finding):
    """Unpack an archive ES can't see exactly as after a download (the
    Downloader's safety checks, then the conversion it queues); the archive
    goes once it's unpacked. Returns (paths, conversion task name or None)."""
    path, system = finding["path"], finding["system"]
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    if not os.path.isfile(path) or not _core._inside(path, sysdir):
        raise _core.RommError(_i18n.tr("%s isn't there any more") % os.path.basename(path))
    ext = os.path.splitext(path)[1].lower()
    if ext not in _core.ARCHIVE_EXTS or system in _core.ZIP_NATIVE or dl._accepts(system, ext):
        raise _core.RommError(_i18n.tr("ES lists %(ext)s files in %(folder)s/: nothing to unpack") % {"ext": ext, "folder": system})
    # the same game already here in a form ES lists (Game.chd beside Game.zip): unpacking it
    # would list the game twice
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    try:
        twin = sorted(n for n in os.listdir(os.path.dirname(path))
                      if os.path.splitext(n)[0].lower() == stem and n != os.path.basename(path)
                      and dl._accepts(system, os.path.splitext(n)[1].lower()))
    except OSError:
        twin = []
    if twin:
        raise _core.RommError(_i18n.tr("%(archive)s has the same name as %(game)s here: unpacked, ES would list both as one "
                                       "game. Same game: delete the archive. Another game: rename one of them")
                              % {"archive": os.path.basename(path), "game": twin[0]})
    # not a RomM game: id None matches no install record, so "already on the
    # box under that name" refuses to unpack over any game that's there
    j = _downloader.Job({"id": None, "name": os.path.splitext(os.path.basename(path))[0],
             "fs_name": os.path.basename(path)}, system)
    ps3 = system == "ps3" and ext == ".zip" and _ps3.ps3_zip_is_disc(path) \
        and _convert.conversion_for(system, path, dl.cfg, dl._accepts) is not None
    if ps3:
        try:                                        # say now why it can't become a game folder
            _ps3.ps3_check(path, dl.cfg)
        except _ps3.Ps3Error as e:
            raise _core.RommError("%s: %s" % (os.path.basename(path), e)) from None
    # the space a download would need: what it unpacks to, and Keep free on disk left free
    try:
        need = sum(n or 0 for _, n in archive_contents(dl, path))
    except Exception:
        need = 0
    keep = _config.keep_free_bytes(dl.cfg)
    try:
        free = dl._free_bytes(sysdir)
    except OSError:
        free = None
    if free is not None and need and free - need < keep:
        raise _core.RommError(_i18n.tr("%(archive)s unpacks to %(size)s, and only %(free)s is free (Keep free on disk is %(keep)s): free some space "
                                       "first") % {"archive": os.path.basename(path), "size": _core.human_size(need), "free": _core.human_size(free),
                                         "keep": _core.human_size(keep)})
    out = dl._postprocess_file(j, path)
    if ps3 and j.chd_task:
        _core.log("UNSEEN queued %s for a PS3 game folder (%s)" % (path, j.chd_task))
        return out, j.chd_task                      # the worker reads the zip in place
    if os.path.exists(path):
        raise _core.RommError(_i18n.tr("%s wasn't unpacked") % os.path.basename(path))
    _core.append_gamelist({"system": system, "rename": {path: out[0]}})     # ES lists it after a reload
    if _recorded(dl.library, [path]):
        try:
            dl.library.rename_paths({path: out[0]}, out[1:])          # it was ours: the record follows
        except _core.RommError as e:                 # unpacked and handed to ES: only the record lags
            _core.log("UNSEEN %s: couldn't update installed.json (%s)" % (path, e))
    _core.log("UNSEEN unpacked %s -> %s%s" % (path, out, " (queued %s)" % j.chd_task if j.chd_task else ""))
    return out, j.chd_task


def _move_file(src, dst):
    """Move without ever replacing dst: by a hard link or a rename that refuses to replace
    (core.publish_new). (A drive that does neither: rename, after checking dst again.)"""
    done = _core.publish_new(src, dst)
    if done is False or (done is None and os.path.lexists(dst)):
        raise FileExistsError(errno.EEXIST, "exists", dst)
    if done is None:
        os.rename(src, dst)
        return
    with contextlib.suppress(FileNotFoundError):      # (given its name by the rename: nothing left under the old one)
        os.unlink(src)


def move_unseen(finding, dest, library=None, es=None):
    """Move a game in the wrong system folder to roms/<dest>/ (same place
    inside it), with the tracks its .cue/.gdi or the discs its .m3u name.
    All or nothing, never over an existing file. An install record follows
    (and its game info); ES lists the game after a reload. Returns the new path."""
    src, system = os.path.normpath(finding["path"]), finding["system"]
    sysdir, dsys = os.path.join(_core.ROMS_ROOT, system), os.path.join(_core.ROMS_ROOT, dest)
    if dest == system or os.sep in dest or dest in ("", ".", "..") or (es is not None and dest not in es):
        raise _core.RommError(_i18n.tr("Can't move to %s") % dest)
    if not os.path.isfile(src) or not _core._inside(src, sysdir):
        raise _core.RommError(_i18n.tr("%s isn't there any more") % os.path.basename(src))
    if os.path.islink(dsys) or (os.path.exists(dsys) and not os.path.isdir(dsys)):
        raise _core.RommError(_i18n.tr("roms/%s isn't a plain folder; not moving into it") % dest)
    files = [src] + [p for p in _es.game_files(src) if p != src]
    moves = []
    for p in files:
        if not os.path.isfile(p) or os.path.islink(p):
            raise _core.RommError(_i18n.tr("%s isn't a plain file; not moving it") % os.path.basename(p))
        moves.append((p, os.path.join(dsys, os.path.relpath(p, sysdir))))
    for _, d in moves:
        if os.path.lexists(d):
            raise _core.RommError(_i18n.tr("%(file)s is already in %(folder)s/; not moving over it") % {"file": os.path.basename(d), "folder": dest})
    done = []
    try:
        for s, d in moves:
            os.makedirs(os.path.dirname(d), exist_ok=True)
            _move_file(s, d)
            done.append((s, d))
    except OSError as e:
        for s, d in reversed(done):                  # all or nothing
            try:
                _move_file(d, s)
            except OSError:
                pass
        if isinstance(e, FileExistsError):
            raise _core.RommError(_i18n.tr("Something is already in %s/ under that name; not moving over it") % dest) from None
        raise _core.RommError(_i18n.tr("Couldn't move %(file)s (%(why)s)") % {"file": os.path.basename(src), "why": e.strerror or e}) from None
    for d in sorted({os.path.dirname(s) for s, _ in moves}, key=len, reverse=True):
        while _core._inside(d, sysdir) and os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)
    rename = dict(moves)
    new = rename[src]
    entries = [{"system": dest, "rename": {src: new}}]
    _core.log("UNSEEN moved %s -> %s" % (src, new))
    try:
        if library is not None and _recorded(library, rename):
            moved = set(rename.values())

            def resystem(inst):
                for rec in inst.values():
                    ps = rec.get("paths") or []
                    if rec.get("system") == system and ps and any(p in moved for p in ps) \
                            and all(_core._inside(p, dsys) for p in ps):
                        rec["system"] = dest
                        if isinstance(rec.get("meta"), dict):
                            rec["meta"] = dict(rec["meta"], system=dest, paths=list(ps))
                            entries.append(rec["meta"])          # its game info follows
            try:
                library.rename_paths(rename)
                library.update(resystem)
            finally:
                library.rescan(system)
                library.rescan(dest)
    finally:           # the files moved even if installed.json can't be updated
        _core.append_gamelist(*entries)
    return new


def unseen_files(finding, library=None, refs=None, index=None):
    """The exact files deleting a file ES can't see takes, for its confirm to name and pin: the
    file, and the tracks its .cue/.gdi names. As any delete of a file the app didn't download
    (library.their_files): a playlist goes alone, never with the discs it lists (those are games
    or files of their own), and never a track another sheet or playlist names, nor a file of one
    of the app's games. One the app downloaded: with the files of it the app wrote. Never outside
    its system folder. refs: a dict kept across the files of one confirm; index: for many files,
    library.owned_index() taken once for them all (the same answers, the records read once)."""
    src, system = os.path.normpath(finding["path"]), finding["system"]
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    files = [p for p in [src] + [q for q in _es.game_files(src) if q != src]
             if os.path.isfile(p) and not os.path.islink(p) and _core._inside(p, sysdir)]
    if library is None or src not in files:
        return files
    if src.lower().endswith(".m3u"):
        return [src]                           # a playlist alone, whoever wrote it: its discs are games of their own
    owned = library.owned(near=files) if index is None else index.near(files)
    if not library.owns(src, owned):
        theirs = set(library.their_files_at([src], system, set(owned) - {src}, refs))
        return [p for p in files if p in theirs]
    # the app's own sheet: its tracks that no other sheet or playlist names, and that are this
    # game's own or nobody's (never a file of another of the app's games)
    free, mine = set(library.their_files_at([src], system, set(), refs)), \
        (library.owned_with(src) if index is None else index.owned_with(src))
    return [p for p in files if p == src or (p in free and (p in mine or p not in owned))]


def delete_unseen(finding, library=None, files=None, pins=None):
    """Delete a file ES can't see with what unseen_files() says goes with it. files, pins: what
    its confirm named, and as it was then (library.pin_files): never a file it didn't name, nor
    one changed since. Saves and states live elsewhere and stay. Our install record forgets those
    files (and goes once none are left), and their gamelist entries go. Returns (paths, bytes freed).
    A file that won't go, or the app's own patch beside one, doesn't stop the rest:
    es.DeleteIncomplete after, with what went (paths), what that freed (freed) and what didn't (failed)."""
    src, system = os.path.normpath(finding["path"]), finding["system"]
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    if os.path.islink(src) or not os.path.isfile(src) or not _core._inside(src, sysdir):
        raise _core.RommError(_i18n.tr("%s isn't there any more") % os.path.basename(src))
    paths = unseen_files(finding, library)
    if src not in paths:                      # a track of a sheet in another folder, or a file of one of the app's games
        raise _core.RommError(_i18n.tr("%s is part of another game here, so it stays") % os.path.basename(src))
    if files is not None:
        named = {os.path.normpath(f) for f in files}
        paths = [p for p in paths if p in named]
    if pins is not None:
        kept = [p for p in paths if not _library.still_pinned(p, pins)]
        if kept:
            _core.log("UNSEEN kept %s: changed since the confirm" % kept)
        paths = [p for p in paths if p not in kept]
    if src not in paths:                      # (the file itself was swapped while the question was up)
        raise _core.RommError(_i18n.tr("%s isn't there any more") % os.path.basename(src))
    freed, stuck, gone = 0, [], []
    for p in paths:
        try:
            size = os.path.getsize(p)
            os.remove(p)
        except FileNotFoundError:
            gone.append(p)
            continue
        except OSError as e:                  # one that won't go doesn't stop the rest, nor what follows for those that went
            stuck.append((p, e))
            continue
        gone.append(p)
        freed += size
    paths = gone
    if library is not None:
        freed += library.take_patches(paths, failed=stuck)      # a patch the app put beside one of them goes with it
    for d in sorted({os.path.dirname(p) for p in paths}, key=len, reverse=True):
        while _core._inside(d, sysdir) and os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)
    _core.log("UNSEEN deleted %s (%s)%s" % (paths, _core.human_size(freed), " FAILED %r" % stuck if stuck else ""))
    if paths:
        _core.append_gamelist({"system": system, "remove": paths, "keep_media": True})    # first: they're gone either way
    if library is not None and _recorded(library, paths):
        gone = set(paths)

        def forget(inst):
            for k, rec in list(inst.items()):
                ps = rec.get("paths") or []
                if gone & set(ps):
                    left = [p for p in ps if p not in gone]
                    if left:
                        rec["paths"] = left
                    else:
                        inst.pop(k)
        try:
            library.update(forget)
        finally:
            library.rescan(system)
    if stuck:
        # a file, or the app's patch beside one, that wouldn't go (the patch: still noted as its
        # own): said, with what did go and what that freed
        raise _es.DeleteIncomplete(_i18n.tr("Couldn't delete %(file)s (%(why)s)")
                                   % {"file": os.path.basename(stuck[0][0]), "why": stuck[0][1].strerror or stuck[0][1]},
                                   list(paths), freed, stuck)
    return paths, freed
