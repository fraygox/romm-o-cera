"""Games from elsewhere: the ones EmulationStation lists that the app has no install record of (copied over by
hand, there before the app). elsewhere_games() lists them, find_copy() says which of RomM's games one is, and
same_copy() whether it's the very same game, byte for byte: then it can count as downloaded (Downloader.take_in),
else RomM's copy can take its place (a download with replace). All of it reads the disk or asks RomM: never on
the UI thread."""
import os
import re
import shutil
import tempfile
import time
import zipfile
import zlib

from . import (core as _core, discs as _discs, es as _es, convert as _convert, library as _library, downloader as _downloader,
               audit as _audit, unseen as _unseen, pkg as _pkg, compare as _compare, i18n as _i18n)

SAME, OTHER, UNTOLD = "same", "other", "untold"          # what same_copy() says

# beside a game's data, never the data: a sheet says where the tracks are (another name for a track changes it),
# sub files are what a dump adds. (In a game that is a folder of files, or an arcade set, every file is the game.)
_SHEETS = frozenset({".cue", ".gdi", ".ccd", ".m3u"})
_BESIDE = _SHEETS | {".sub", ".sbi"} | _library.NOT_GAME_EXTS
_IMAGES = (_core.DISC_EXTS | {".gcm"}) - _BESIDE - {".img"}       # a game with one of these, or a sheet, is a disc…
_DISC = (_IMAGES | set(_audit.TRACK_EXTS)) - _BESIDE              # …and only these of its files hold it
# the converters whose own full check compares what they made with RomM's checksum, and of which of RomM's files
_PROVES = {"rvz": (".iso", ".gcm"), "wux": (".wud",), "z3ds": (".3ds", ".cci", ".cxi")}
_DATA_SHA1 = re.compile(r"(?mi)^\s*Data SHA1:\s*([0-9a-f]{40})\s*$")


# ---------------------------------------------------------------- which games

def elsewhere_games(library, systems=None):
    """The games EmulationStation lists that no install record of the app's holds, biggest first:
    [{"id" and "path" (what ES starts), "name", "system", "size", "when" (put on this drive), "files" (exactly the
    game's own, a playlist's discs with it: what deleting or replacing it takes)}]. RommError when ES can't be asked."""
    held = {os.path.normpath(p) for rec in library.snapshot().values() if isinstance(rec, dict)
            for p in rec.get("paths") or [] if isinstance(p, str)}

    def recorded(p):
        p = os.path.normpath(p)
        while p not in held:
            up = os.path.dirname(p)
            if up == p or p == _core.ROMS_ROOT:
                return False
            p = up
        return True
    owned, refs, out = library.owned(), {}, []
    for n, g in enumerate(_es.es_game_list(systems), 1):
        if n % 50 == 0:
            time.sleep(0.001)                              # thousands of games: the screen goes first
        if g["system"] in _unseen.UNSEEN_CATCH_ALL or recorded(g["path"]):
            continue                                       # (launchers, not game files; and Games from RomM's)
        files = library.their_files_at([g["path"]], g["system"], owned, refs, discs=True)
        try:
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.stat(g["path"]).st_ctime))
        except OSError:
            continue                                       # gone since ES listed it
        size = sum(_core.path_size(p) for p in files)
        if size:                                           # (not Batocera's own empty launchers)
            out.append({"id": g["path"], "path": g["path"], "name": g["name"], "system": g["system"], "files": files,
                        "size": size, "when": when})
    within = {f for g in out for f in g["files"] if f != os.path.normpath(g["path"])}     # a playlist's disc ES lists too
    return sorted((g for g in out if os.path.normpath(g["path"]) not in within), key=lambda g: -g["size"])


def local_rom(g):
    """A game from elsewhere as the records the app's menus take, for one RomM hasn't got: no id."""
    n = os.path.basename(g["path"])
    return {"id": None, "name": g["name"], "fs_name": n, "fs_name_no_ext": _core.stem_of(n)}


# ---------------------------------------------------------------- RomM's game for it

def find_copy(api, system, platform_ids, g, most=None, cancel=None):
    """RomM's game for one from elsewhere: (its record, how): "name", listed under its file's name; "same", a file
    with the same bytes under another name (most: a bigger file isn't read for it); "title", the one with
    its title, disc and region (audit.find_in_romm). (None, None): RomM hasn't got it. RommError: RomM can't be asked.
    cancel: raises convert.CheckStopped once set."""
    if not platform_ids:
        return None, None
    path = _pkg.pkg_folder_of(g["path"])
    names = _audit.names_of(path)
    listed = api.roms(platform_ids=platform_ids, search=_library.strip_tags(names[1]), limit=100).get("items") or []
    rom = _audit.listed_under(_audit.name_index(listed), names, path)
    if rom:
        return rom, "name"
    files = [f for f in g["files"] if not os.path.basename(f).startswith("._")]
    if len(files) == 1 and os.path.isfile(files[0]) and (most is None or os.path.getsize(files[0]) <= most):
        sha1 = _compare._digest(files[0], "sha1", cancel)
        rom = api.by_hash(sha1_hash=sha1) if sha1 else None
        if rom and rom.get("platform_id") in platform_ids:
            return rom, "same"
    rom = _audit.find_in_romm(api, system, platform_ids, path, listed=listed)[0]
    return (rom, "title") if rom else (None, None)


# ---------------------------------------------------------------- the same bytes?

def with_listing(api, detail, system):
    """detail with what's in the archives RomM lists no contents of, read from the server (downloader.zip_listing:
    the end of each zip). As it was when that can't be done."""
    try:
        listed = _downloader.zip_listing(api, detail, system, any_system=True)
    except _core.RommError:
        listed = None
    if not listed:
        return detail
    files = detail.get("files") or []
    arcs = [f for f in _library.romm_game_files(detail) if (f.get("file_name") or "").lower().endswith(".zip")]
    inside = {id(f): _downloader._listed_members(listed, f.get("file_name"), arcs) for f in arcs if not f.get("archive_members")}
    return dict(detail, files=[dict(f, archive_members=inside[id(f)]) if inside.get(id(f)) else f for f in files])


class Compared:
    """What same_copy() says. said: SAME, OTHER or UNTOLD; why: in words, when it isn't SAME; files: when it is,
    {each file here that's RomM's: file_sig() of it before it was read}."""
    __slots__ = ("said", "why", "files")

    def __init__(self, said, why="", files=None):
        self.said, self.why, self.files = said, why, files or {}


def _ending(name):
    return os.path.splitext(name)[1].lower()


def _parts(name):
    return [p for p in name.replace("\\", "/").lower().split("/") if p not in ("", ".")]


def _data_of(detail, whole):
    """The files of RomM's copy that hold the game: [{"name", "size", "sha1_hash", "md5_hash", "crc_hash"}], an
    archive as what's in it (size None: one nobody lists the contents of). whole: every file is the game (a folder of
    files, an arcade set)."""
    out = []
    prefix = (detail.get("full_path") or "").rstrip("/") + "/"
    for f in _library.romm_game_files(detail):
        name = f.get("file_name") or ""
        inside = [m for m in f.get("archive_members") or [] if m.get("name")]
        packed = name.lower().endswith(_downloader.CONTENT_HASHED)
        rel = f.get("full_path") or ""
        own = dict(f, name=rel[len(prefix):] if whole and rel.startswith(prefix) else name, size=None if packed else f.get("file_size_bytes"))
        out += inside or [own]
    if whole:
        return out
    if any(_ending(m["name"]) in _IMAGES | {".cue", ".gdi", ".ccd"} for m in out):       # a disc
        return [m for m in out if _ending(m["name"]) in _DISC]
    return [m for m in out if _ending(m["name"]) not in _BESIDE]


class _Here:
    """A file on the box, or one in a zip there."""
    __slots__ = ("path", "entry", "size", "rel")

    def __init__(self, path, entry, size, rel):
        self.path, self.entry, self.size, self.rel = path, entry, size, rel

    def hash(self, algo, cancel):
        if self.entry is None:
            with open(self.path, "rb") as fh:
                return _compare._hash_stream(fh, algo, cancel)
        with zipfile.ZipFile(self.path) as z, z.open(self.entry) as fh:
            return _compare._hash_stream(fh, algo, cancel)


def _real_files(files):
    """(each file, the game folder it's in or None) of what a game is made of, folders walked; no "._" file of a Mac's."""
    for top in files:
        if os.path.isdir(top) and not os.path.islink(top):
            for d, _dirs, ns in os.walk(top):
                for n in ns:
                    if not n.startswith("._"):
                        yield os.path.join(d, n), top
        elif not os.path.basename(top).startswith("._"):
            yield top, None


def _data_here(files, whole):
    """What the box's files hold, as _data_of; None: an archive that can't be looked into."""
    out = []
    for f, top in _real_files(files):
        low = f.lower()
        if top is None and low.endswith(".zip"):
            with zipfile.ZipFile(f) as z:
                out += [_Here(f, i, i.file_size, _parts(i.filename)) for i in z.infolist() if not i.is_dir()
                        and (whole or _ending(i.filename) not in _BESIDE)]
        elif top is None and low.endswith(_downloader.CONTENT_HASHED):
            return None
        elif whole or _ending(f) not in _BESIDE:
            out.append(_Here(f, None, os.path.getsize(f), _parts(os.path.relpath(f, top or os.path.dirname(f)))))
    return out


def _hash_of(want):
    """(the best hash RomM keeps of a file, its kind) or (None, None)."""
    for field, algo in _compare._HASHES:
        if want.get(field):
            return want[field].lower().zfill(8 if algo == "crc" else 0), algo
    return None, None


def _places(left, here):
    """Where each of RomM's files belongs in the game's folder (or set): as its archive has it, or without the one folder
    all of them are in there, when that's how all of them are here."""
    at = [_parts(w["name"]) for w in left]
    have, ways = {tuple(h.rel) for h in here}, [at]
    if all(len(a) > 1 and a[0] == at[0][0] for a in at):
        ways.append([a[1:] for a in at])
    return next((way for way in ways if all(tuple(a) in have for a in way)), at)


def _take_plain(left, here, whole, held, cancel):
    """Take out of left (RomM's files not found yet) each one that's among here, and out of here what it is, noting its
    file in held. (OTHER or UNTOLD, why) when one isn't, else None. whole: a file has to have its name and place, too."""
    for want, at in zip(list(left), _places(left, here) if whole else list(left)):
        if not isinstance(want.get("size"), int):
            return UNTOLD, _i18n.tr("RomM doesn't say what's in its archive")
        sized = [h for h in here if h.size == want["size"] and (not whole or h.rel == at)]
        if not sized:
            return OTHER, _i18n.tr("RomM's copy has files this one hasn't, or of another size")
        sha, algo = _hash_of(want)
        if sha is None:
            return UNTOLD, _i18n.tr("RomM keeps no checksum of its copy")
        got = next((h for h in sized if h.hash(algo, cancel) == sha), None)
        if got is None:
            return OTHER, _i18n.tr("Checksum doesn't match RomM's copy")
        here.remove(got)
        left.remove(want)
        held.add(got.path)
    return None


def _track_no(name):
    m = re.search(r"track\s*(\d+)", name, re.I)
    return int(m.group(1)) if m else 0, name.lower()


def _take_chd(left, chd, detail, chdman, cancel):
    """_take_plain for a disc compressed to a CHD: a DVD's by the checksum it holds of itself, once chdman found its data
    still has it; else its tracks, unpacked to a scratch folder that goes again, against RomM's."""
    bad = _audit.chd_header_problem(chd)
    if bad:
        return OTHER, bad
    info = _audit.chd_info(chd, chdman)
    if not info:
        return UNTOLD, _i18n.tr("chdman can't read it here")
    dvd, gd = "Tag='DVD" in info, bool(re.search(r"Tag='CHG[DT]", info))
    kinds = ("dvd", "cd") if dvd else ("cd", "dvd")          # (a CD made from an .iso, a DVD from a .bin)
    imgs = next((x for x in (_audit.disc_images(detail, chd, k) for k in kinds) if x), [])
    names = {m.get("name") or m.get("file_name") for m in imgs}
    disc = [w for w in left if w["name"] in names]
    if gd and any(w["name"].lower().endswith(".raw") for w in left):       # a .gdi's sound tracks have an ending of their own
        disc = [w for w in left if w["name"].lower().endswith((".bin", ".raw"))]
    if not disc or not all(isinstance(m.get("size"), int) and _hash_of(m)[0] for m in disc):
        return UNTOLD, _i18n.tr("RomM doesn't list this disc's tracks and their checksums")
    data = _DATA_SHA1.search(info) if dvd else None
    if data and len(disc) == 1 and disc[0].get("sha1_hash"):
        if data.group(1).lower() != disc[0]["sha1_hash"].lower():
            return OTHER, _i18n.tr("Checksum doesn't match RomM's copy")
        ok = _audit._chd_verify(chdman, chd, cancel)         # (the header says what it was made from, not what's in it now)
        if ok is not True:
            return (OTHER, _i18n.tr("this one is damaged")) if ok is False else (UNTOLD, _i18n.tr("chdman can't read it here"))
    else:
        no = _tracks_differ(chd, sorted(disc, key=lambda m: _track_no(m["name"])), "dvd" if dvd else "gd" if gd else "cd",
                            chdman, cancel)
        if no:
            return no
    left[:] = [w for w in left if w not in disc]
    return None


class _Files:
    """Files read one after another as one."""

    def __init__(self, paths):
        self.paths, self.fh = list(paths), None

    def read(self, n):
        while True:
            if self.fh is None:
                if not self.paths:
                    return b""
                self.fh = open(self.paths.pop(0), "rb")
            b = self.fh.read(n)
            if b:
                return b
            self.close()

    def close(self):
        if self.fh:
            self.fh.close()
        self.fh = None


def _tracks_differ(chd, disc, kind, chdman, cancel):
    """chd's tracks unpacked to a scratch folder and compared with disc, RomM's files of them in order. kind: "dvd",
    "cd", or "gd" (a Dreamcast disc: chdman writes it as a .gdi and its tracks)."""
    need = sum(m["size"] for m in disc)
    os.makedirs(_core.tmp_dir(), exist_ok=True)
    if _core.free_bytes(_core.tmp_dir()) < need + _core.SPACE_MARGIN:
        return UNTOLD, _i18n.tr("comparing it needs %s of free space") % _core.human_size(need)
    tmp = tempfile.mkdtemp(prefix="same-", dir=_core.tmp_dir())
    try:
        raw, sheet = os.path.join(tmp, "x.bin"), os.path.join(tmp, "x.gdi" if kind == "gd" else "x.cue")
        argv = ["nice", "-n", "19", chdman, "extractdvd" if kind == "dvd" else "extractcd", "-i", chd, "-f", "-o"]
        argv += [raw] if kind == "dvd" else [sheet] if kind == "gd" else [sheet, "-ob", raw]
        rc = _convert.run_check_tool(argv, cancel, timeout=_audit.CHD_CAP, stall=_audit.CHD_STALL)[0]
        if rc != 0:
            return UNTOLD, _i18n.tr("chdman can't read it here")
        tracks = _discs.sheet_sources(sheet) if kind == "gd" else [raw]
        if sum(os.path.getsize(t) for t in tracks) != need:
            return OTHER, _i18n.tr("RomM's copy is another size")
        fh = _Files(tracks)                                 # the tracks one after another, as RomM's files are
        try:
            for m in disc:
                sha, algo = _hash_of(m)
                if _compare._hash_stream(fh, algo, cancel, m["size"]) != sha:
                    return OTHER, _i18n.tr("Checksum doesn't match RomM's copy")
        finally:
            fh.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return None


def same_copy(files, detail, system, cancel=None, chdman="chdman"):
    """Is a game from elsewhere (files) RomM's copy (detail: its whole record), whatever either is packed in? Compared: SAME
    when every file of RomM's copy is here byte for byte and no other game data is; OTHER when not; UNTOLD when that can't
    be told. What isn't the game's data (a sheet, a picture, the owner's own files in a game folder) may differ or be
    more. cancel: raises convert.CheckStopped once set. Reads all of it: minutes for a big disc."""
    folder = any(os.path.isdir(f) for f in files)
    whole = folder or system in _core.ZIP_NATIVE
    left, held = _data_of(detail, whole), set()
    sigs = _library.pin_files([f for f, _top in _real_files(files)])      # as they are before any is read
    if not left:
        return Compared(UNTOLD, _i18n.tr("RomM doesn't say what its copy holds"))
    exts = {_ending(m["name"]) for m in left}
    if folder and len(left) == 1 and exts & (_IMAGES | set(_downloader.CONTENT_HASHED)):
        return Compared(UNTOLD, _i18n.tr("a game folder can't be compared with RomM's one file"))
    try:
        here = _data_here(files, whole)
        if here is None:
            return Compared(UNTOLD, _i18n.tr("its archive can't be looked into here"))
        for h in list(here):                               # compressed here, and not in RomM: by what it was made from
            ext = _ending(h.path)
            conv = _convert.output_converter(h.path)
            if whole or h.entry is not None or ext in exts or not (conv or ext == ".chd"):
                continue
            here.remove(h)
            held.add(h.path)
            no = _take_chd(left, h.path, detail, chdman, cancel) if ext == ".chd" else _take_converted(left, h.path, detail, conv, cancel)
            if no:
                return Compared(*no)
        no = _take_plain(left, here, whole, held, cancel)
        if no:
            return Compared(*no)
        if here and not folder:
            return Compared(OTHER, _i18n.tr("this one holds more than RomM's copy"))
    except (zipfile.BadZipFile, zlib.error, EOFError):
        return Compared(OTHER, _i18n.tr("this one is damaged"))
    except (NotImplementedError, RuntimeError):            # a zip packed or locked in a way Python can't unpack
        return Compared(UNTOLD, _i18n.tr("its archive can't be looked into here"))
    if not folder:                                         # (with its sheets and playlist: all of them its own)
        return Compared(SAME, files=sigs)
    return Compared(SAME, files={f: sig for f, sig in sigs.items() if f in {os.path.normpath(h) for h in held}})


def _take_converted(left, path, detail, conv, cancel):
    """_take_plain for a file one of the app's converters makes: its own full check, where that compares with RomM's."""
    orig = _audit._original(path, _library.romm_game_files(detail), conv)
    kinds = _PROVES.get(conv.mode, ())
    made = [w for w in left if orig and _parts(w["name"])[-1] == orig["name"].lower()]     # (two discs' of one name: which?)
    if len(made) != 1 or _ending(orig["name"]) not in kinds or not orig["crc"]:
        return UNTOLD, _i18n.tr("%s can't be compared with RomM's file") % _i18n.trv(conv.label)
    try:
        bad = conv.audit(path, orig, True, cancel=cancel)
    except _convert.NotVerified as e:
        return UNTOLD, _i18n.tr("comparing it needs %s") % e
    if bad:
        return OTHER, bad[0]
    left.remove(made[0])
    return None
