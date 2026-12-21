"""A game's update and DLC from RomM (Switch): which files, where they go, what's here, and Eden.

RomM files a game's update and DLC in update/ and dlc/ beside it (file categories "update" and
"dlc"); romm_game_files leaves them out of the game. On request they're fetched into a folder of
their own outside roms/switch (ES would list each one as a game there), one folder per game, and
Eden loads them from it as External Content (no NAND install): it looks in subfolders too, and
matches each file to its game by the title ID inside it. Which folder depends on how Eden was put
on the box (extras_home). Only files the app wrote are ever deleted, as it wrote them.

PS4: a game kept as .zar has its update inside already, so only its DLC is offered. Each add-on
package is fetched to a folder of the app's (ps4_root), then unpacked where shadPS4 looks
(roms/ps4/DLC/<title ID>/<label>, romm/pkg.py) and deleted: the files it unpacked to are what's
recorded. A game kept as a package brings its DLC as it's unpacked (romm_game_files), not here.

Xbox 360: the update and DLC are packages (STFS) that xenia (xenia, xenia-canary and xenia-edge on
Batocera 44, whose content folder is saves/xbox360) reads only unpacked, from
saves/xbox360/0000000000000000/<title id>/<content type>/<package's name>: 000B0000 an update, 00000002
an add-on. Each package is fetched to a folder of the app's (x360_root), checked to be an update or an
add-on by its header, unpacked there (romm/stfs.py: every block against its SHA-1) under the title id
its header gives, and deleted: the files it unpacked to are what's recorded.

PS3 (Batocera 44): the update and DLC are packages RPCS3 installs into its dev_hdd0/game/<title id>, beside
whatever is there. Each is fetched to a folder of the app's (ps3_root), installed by RPCS3 into an empty
folder (romm/rpcs3.py), and its files moved into place by install_ps3: only where nothing of anyone else's
is replaced, never an older version over a newer one. The files it put there are what's recorded. A PSN
game's own package is installed the same way, under a record of its own ("<rom id>:game").

3DS (Batocera 44): the update and DLC are .cia files Azahar installs as titles of their own beside the
game's (romm/azahar.py). Each is fetched to a folder of the app's (n3ds_root), installed by Azahar
(install_3ds: the game's own, never over a title the app didn't install, never an older update over a
newer one) and deleted; what Azahar holds of it is recorded there (azahar.json), not here.

Wii U: the update and DLC are titles Cemu keeps in its storage (saves/wiiu/usr/title/0005000e/<id> and
0005000c/<id>), each a folder of decrypted files. RomM keeps one as a folder of many files, or a zip of
it: fetched to a folder of the app's (wiiu_root) with its layout, written into Cemu's storage by the app
(install_wiiu, romm/cemu.py: Cemu has no command for it), and deleted; the files it became are what's
recorded."""
import json
import os
import re
import shutil
import threading
import time

from . import (core as _core, config as _config, es as _es, pkg as _pkg, switch as _switch, stfs as _stfs, rpcs3 as _rpcs3,
               azahar as _azahar, cemu as _cemu, i18n as _i18n)

EXTRAS_SYSTEMS = {"switch", "ps4", "xbox360", "ps3", "3ds", "wiiu"}
X360_SYSTEMS = {"xbox360"}
PS3_SYSTEMS = {"ps3"}
N3DS_SYSTEMS = {"3ds"}
WIIU_SYSTEMS = {"wiiu"}
EXTRAS_CATEGORIES = ("update", "dlc")
# "[v131072]", or a bare "Update v1507328.nsp"
_VERSION_RE = re.compile(r"(?:^|[\[\s_(])v(\d+)(?=[\])\s_.]|$)", re.I)
_lock = threading.Lock()


def extras_root():
    """The app's own folder for updates and DLC: saves/switch/updates-dlc (Eden keeps its NAND
    installs under saves/switch too; nothing that looks at roms/ looks here)."""
    return os.path.join(_core.USERDATA, "saves", "switch", "updates-dlc")


# The Switch add-on for Batocera (foclabroc/New-batocera-switch) has folders of its own for them,
# roms/switch_update/update and /dlc. Its launcher sets Eden's External Content to exactly those two
# at every start, so a folder added to Eden is gone by the next game: there, they go in its folders.
ADDON_FOLDER = "switch_update"


def addon_root():
    return os.path.join(_core.ROMS_ROOT, ADDON_FOLDER)


def uses_addon():
    """True when the add-on's two folders are here and Eden loads them: its config lists both, or
    ES runs the add-on's Eden (eden-emu, eden-pgo, eden-nightly), whose launcher lists them."""
    dirs = [os.path.join(addon_root(), c) for c in EXTRAS_CATEGORIES]
    if not all(os.path.isdir(d) for d in dirs):
        return False
    try:
        cfg = _eden_ini()
        if cfg and all(eden_has(cfg, d) for d in dirs):
            return True
    except OSError:
        pass
    return any(n.startswith("eden-") for n in _eden_names())


def ps4_root():
    """Where a PS4 game's add-on packages wait to be unpacked: saves/ps4/dlc-packages."""
    return os.path.join(_core.USERDATA, "saves", "ps4", "dlc-packages")


def ps4_dlc_root():
    return os.path.join(_core.ROMS_ROOT, "ps4", _pkg.PKG_DLC_FOLDER)


def x360_root():
    """Where an Xbox 360 game's update and DLC packages wait to be unpacked: saves/xbox360/dlc-packages."""
    return os.path.join(_core.USERDATA, "saves", "xbox360", "dlc-packages")


def x360_content_root():
    """xenia's content every profile shares: saves/xbox360/0000000000000000 (its content_root on
    Batocera, then the all-profiles id)."""
    return os.path.join(_core.USERDATA, "saves", "xbox360", "0000000000000000")


def ps3_root():
    """Where a PS3 game's update and DLC packages wait for RPCS3 to install them: saves/ps3/dlc-packages."""
    return os.path.join(_core.USERDATA, "saves", "ps3", "dlc-packages")


def n3ds_root():
    """Where a 3DS game's update and DLC .cia files wait for Azahar to install them: saves/3ds/dlc-packages."""
    return os.path.join(_core.USERDATA, "saves", "3ds", "dlc-packages")


def n3ds_ready(cfg=None):
    """True where a 3DS game's update and DLC are fetched: where the game's own .cia is installed
    (Install 3DS .cia games on in cfg, Azahar on Batocera 44)."""
    return bool(_config.config_value(cfg, "azahar_install")) and _azahar.azahar_ready()


def wiiu_root():
    """Where a Wii U game's update and DLC wait to be written into Cemu's storage: saves/wiiu/dlc-packages
    (saves/wiiu is Cemu's storage on Batocera; it looks in usr/ and sys/ there, never here)."""
    return os.path.join(_core.USERDATA, "saves", "wiiu", "dlc-packages")


def wiiu_ready(cfg=None):
    """True where a Wii U game's update and DLC are fetched: where Cemu is (romm/cemu.py)."""
    return _cemu.cemu_ready()


def extras_home(system=None):
    """Where updates and DLC go on this box: for a PS4, Xbox 360, PS3, 3DS or Wii U game (system), the app's folder of
    packages; else the Switch add-on's folder when it's in use, else the app's own."""
    if system in WIIU_SYSTEMS:
        return wiiu_root()
    if system in N3DS_SYSTEMS:
        return n3ds_root()
    if system in _pkg.PKG_SYSTEMS:
        return ps4_root()
    if system in PS3_SYSTEMS:
        return ps3_root()
    if system in X360_SYSTEMS:
        return x360_root()
    return addon_root() if uses_addon() else extras_root()


def _game_folder(rom):
    return _core.safe_name(rom.get("fs_name_no_ext") or rom.get("name") or str(rom["id"]))


def extras_folder(rom, category, home=None):
    """The folder a game's update or DLC goes in: <app's folder>/<game>/update, or the add-on's
    update/<game>. home: extras_home(), when it's known already."""
    home = home or extras_home()
    if home == addon_root():
        return os.path.join(home, category, _game_folder(rom))
    return os.path.join(home, _game_folder(rom), category)


def extras_parts(rom):
    """The unfinished downloads (.part) in the game's folders, wherever they were going."""
    out = []
    for c in EXTRAS_CATEGORIES:                   # (a Wii U title is a folder of files: in its folders too)
        for dp, _, names in os.walk(extras_folder(rom, c, wiiu_root())):
            out += [p for p in (os.path.join(dp, n) for n in names if n.endswith(".part")) if os.path.isfile(p) and _root_of(p)]
    for home in (extras_root(), addon_root(), ps4_root(), x360_root(), ps3_root(), n3ds_root()):
        for c in EXTRAS_CATEGORIES:
            d = extras_folder(rom, c, home)
            names = os.listdir(d) if os.path.isdir(d) else []
            out += [p for p in (os.path.join(d, n) for n in names if n.endswith(".part"))
                    if os.path.isfile(p) and _root_of(p)]
    return out


def _root_of(p):
    """The folder of updates and DLC p is strictly inside (the app's own, the add-on's update or
    dlc, the PS4 packages' or shadPS4's add-ons', the Xbox 360 packages' or xenia's content), None
    for a path anywhere else."""
    return next((r for r in _roots() if _core._inside(p, r)), None)


def _roots():
    return [extras_root()] + [os.path.join(addon_root(), c) for c in EXTRAS_CATEGORIES] + [
        ps4_root(), ps4_dlc_root(), x360_root(), x360_content_root(), ps3_root(), _rpcs3.rpcs3_games(),
        _rpcs3.rpcs3_exdata(), n3ds_root(), wiiu_root(), _cemu.cemu_titles()]


def _version(name):
    m = _VERSION_RE.search(name or "")
    return int(m.group(1)) if m else -1


_N3DS_VERSION_RE = re.compile(r"(?:^|[\[\s_(])v(\d+(?:\.\d+)*)(?=[\])\s_]|\.[a-z]+$|$)", re.I)


def _n3ds_version(name):
    """The version a 3DS update's name gives ("[v2080]", "(v1.2.0)") as numbers, None when it gives none."""
    m = _N3DS_VERSION_RE.search(name or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def romm_extra_files(rom, system, cfg=None):
    """The update and DLC files RomM lists for a game (its detail record), [] for another
    system. Only the newest update ([vNNNN] in its name; Eden turns on one at a time), then
    every DLC by name (Xbox 360 too). PS4: a .zar game's add-on packages only (its update is in it already).
    PS3: every update and DLC package and their licences, and only where RPCS3 can install them
    (Install PS3 packages on in cfg, Batocera 44); elsewhere they're only shown (romm_extras_shown).
    3DS: the .cia files, and only where Azahar installs them (n3ds_ready). An update holds the whole of
    the ones before it, so only the newest when every update's name gives a version of its own; else
    all of them, by name (install_3ds then installs the newest by the version inside each). Then every DLC.
    Wii U: the files of each title RomM keeps in a form the app installs (_wiiu_files), and only where Cemu
    is; the newest update only, as for 3DS."""
    if system not in EXTRAS_SYSTEMS:
        return []
    if system in WIIU_SYSTEMS:
        if not wiiu_ready(cfg):
            return []
        # (a title is hundreds of files, and a game's page asks at every frame: the last answer is kept)
        # (kept by the list itself, which the answer holds on to: never another list at its address)
        key = (rom.get("id"), rom.get("full_path"), len(rom.get("files") or []))
        if _WIIU_LAST.get("key") == key and _WIIU_LAST.get("of") is rom.get("files"):
            return list(_WIIU_LAST["files"])
    files = [dict(f, category=str(f.get("category")).lower()) for f in rom.get("files") or []
             if str(f.get("category")).lower() in EXTRAS_CATEGORIES and f.get("id") and f.get("file_name")]
    if system in PS3_SYSTEMS:
        if not _config.config_value(cfg, "ps3_install") or not _rpcs3.rpcs3_ready():
            return []
        return sorted((f for f in files if f["file_name"].lower().endswith((".pkg",) + _rpcs3.RPCS3_LICENCES)),
                      key=lambda f: (f["category"] != "update", f["file_name"].lower()))
    if system in WIIU_SYSTEMS:
        _WIIU_LAST.update(key=key, of=rom.get("files"), files=_wiiu_files(rom, files))
        return list(_WIIU_LAST["files"])
    if system in N3DS_SYSTEMS:
        if not n3ds_ready(cfg):
            return []
        files = sorted((f for f in files if f["file_name"].lower().endswith(".cia")), key=lambda f: f["file_name"].lower())
        ups = [f for f in files if f["category"] == "update"]
        named = [_n3ds_version(f["file_name"]) for f in ups]
        if len(ups) > 1 and None not in named and len(set(named)) == len(named):
            ups = [ups[named.index(max(named))]]
        return ups + [f for f in files if f["category"] == "dlc"]
    if system in _pkg.PKG_SYSTEMS:
        game = [(f.get("file_name") or "").lower() for f in rom.get("files") or []
                if f.get("category") in (None, "game")]
        if not any(n.endswith(".zar") for n in game) or any(n.endswith(".pkg") for n in game):
            return []                    # a package brings its own as it's unpacked (romm_game_files)
        return sorted((f for f in files if f["category"] == "dlc" and f["file_name"].lower().endswith(".pkg")),
                      key=lambda f: f["file_name"].lower())
    ups = [f for f in files if f["category"] == "update"]
    dlc = sorted((f for f in files if f["category"] == "dlc"), key=lambda f: f["file_name"].lower())
    newest = max(ups, key=lambda f: (_version(f["file_name"]), f["file_name"]), default=None)
    return ([newest] if newest else []) + dlc


_WIIU_LAST = {}


def extras_want(files):
    """What a download sets out to get of a game's update and DLC (files: romm_extra_files'), as its job
    keeps it in the queue: [{"id", "name", "category"}], one a title (a Wii U title is hundreds of files:
    its first, under its folder's name)."""
    out, seen = [], set()
    for f in files:
        key = f.get("group") or f["id"]
        if key not in seen:
            seen.add(key)
            out.append({"id": f["id"], "name": os.path.basename(f["group"]) if f.get("group") else f["file_name"],
                        "category": f["category"]})
    return out


def _extra_key(name, category):
    return str(name or ""), str(category or "").lower()


def extras_still(want, rom, files):
    """A download that set out for `want` (extras_want's, None when it set out for nothing in particular)
    comes to run, RomM's record of the game (rom) now giving `files` (romm_extra_files'). Returns (the
    files to fetch, the name of one it set out for that RomM no longer lists or None). When an update it
    set out for is gone, no other update is fetched in its place: an older one taken quietly isn't what
    was asked for. A file it set out for is still there when RomM lists its id, or a file of its name in
    its category (RomM may give a game's files new ids when it scans its library again: the same file,
    not a lost one); gone only when neither is."""
    if not isinstance(want, list):
        return files, None
    listed = [f for f in rom.get("files") or [] if isinstance(f, dict)]
    have = {f.get("id") for f in listed}
    # (as extras_want names them: a file by its name, a Wii U title by its folder's. Every title RomM
    # lists, not only the ones in `files`: that has the newest update alone, and an older one it set out
    # for, listed under new ids beside a newer one, is still there, with the newer one coming for it)
    titles = _wiiu_titles(rom, [dict(f, category=str(f.get("category")).lower()) for f in listed
                                if str(f.get("category")).lower() in EXTRAS_CATEGORIES and f.get("file_name")])
    named = {_extra_key(f.get("file_name"), f.get("category")) for f in listed} \
        | {_extra_key(os.path.basename(f["group"]), f["category"]) for f in files + titles if f.get("group")}
    want = [w for w in want if isinstance(w, dict)]
    gone = [w for w in want if w.get("id") not in have and _extra_key(w.get("name"), w.get("category")) not in named]
    if not gone:
        return files, None
    if any(w.get("category") == "update" for w in gone):
        ids = {w.get("id") for w in want}
        keys = {_extra_key(w.get("name"), w.get("category")) for w in want}
        mine = {f.get("group") or f["id"] for f in files if f["id"] in ids or _extra_key(
            os.path.basename(f["group"]) if f.get("group") else f["file_name"], f["category"]) in keys}
        files = [f for f in files if f["category"] != "update" or (f.get("group") or f["id"]) in mine]
    return files, str(gone[0].get("name") or "")


def extras_named(want, files):
    """Of a game's update and DLC (files: romm_extra_files', after extras_still), the ones a download
    asked for by name (want: extras_want's) is for, and no others: a game sent from RomM with the files
    RomM named. A file is one of them by its id, or its name in its category (a Wii U title by its
    folder's). An update named stands for the update the box takes, the newest RomM has: the game with
    its update is what was asked for."""
    if not isinstance(want, list):
        return files
    want = [w for w in want if isinstance(w, dict)]
    ids, keys = {w.get("id") for w in want}, {_extra_key(w.get("name"), w.get("category")) for w in want}
    update = any(w.get("category") == "update" for w in want)
    mine = {f.get("group") or f["id"] for f in files if f["id"] in ids or _extra_key(
        os.path.basename(f["group"]) if f.get("group") else f["file_name"], f["category"]) in keys}
    return [f for f in files if (f.get("group") or f["id"]) in mine or (update and f["category"] == "update")]


def extras_listed(rom, system):
    """Every update and DLC file RomM lists for a game (its record), whether the box takes it or not
    (romm_extra_files picks those): a file of a Wii U title with its "group", as there."""
    files = [dict(f, category=str(f.get("category")).lower()) for f in rom.get("files") or []
             if isinstance(f, dict) and str(f.get("category")).lower() in EXTRAS_CATEGORIES and f.get("id") and f.get("file_name")]
    if system not in WIIU_SYSTEMS:
        return files
    titles = _wiiu_titles(rom, files)
    held = {f["id"] for f in titles}
    return titles + [f for f in files if f["id"] not in held]


def _wiiu_files(rom, files):
    """Those of RomM's update and DLC files for a Wii U game that belong to a title the app installs,
    each with "rel" (its path under update/ or dlc/, which it keeps here) and "group" (the title it's
    part of: the folder holding code/, content/ and meta/, or title.tmd and its .app files, or a zip
    directly in update/ or dlc/). Anything else (a .wua, a note) is left in RomM. Of several update
    titles only the newest, when the name of each gives a version of its own; else all of them
    (install_wiiu installs the newest by the version inside each)."""
    out = _wiiu_titles(rom, files)
    ups = sorted({f["group"] for f in out if f["category"] == "update"})
    named = [_n3ds_version(g.split("/", 1)[1] if "/" in g else "") for g in ups]
    if len(ups) > 1 and None not in named and len(set(named)) == len(named):
        newest = ups[named.index(max(named))]
        out = [f for f in out if f["category"] != "update" or f["group"] == newest]
    return out


def _wiiu_titles(rom, files):
    """_wiiu_files before the newest update is picked: the files of every title RomM lists."""
    top, out = (rom.get("full_path") or "").rstrip("/"), []
    for f in files:
        full = f.get("full_path") or ""
        parts = [p for p in (full[len(top) + 1:].split("/") if top and full.startswith(top + "/") else []) if p not in ("", ".", "..")]
        rel = parts[1:] if len(parts) > 1 and parts[0].lower() == f["category"] else [f["file_name"]]
        low = [p.lower() for p in rel]
        cut = next((i for i, p in enumerate(low[:-1]) if p in _cemu.CEMU_FOLDERS), None)
        if cut is not None:
            root = rel[:cut]
        elif low[-1] in ("title.tmd", "title.tik", "title.cert") or low[-1].endswith((".app", ".h3")):
            root = rel[:-1]
        elif low[-1].endswith(".zip") and len(rel) == 1:
            root = rel
        else:
            continue
        out.append(dict(f, rel=rel, group="/".join([f["category"]] + root)))
    out.sort(key=lambda f: (f["category"] != "update", [p.lower() for p in f["rel"]]))
    return out


# Systems whose update and DLC in RomM are shown where they aren't fetched. Wii U ones are titles kept
# in Cemu's own storage (saves/wiiu: usr/title/0005000e and 0005000c), decrypted: fetched and installed
# where Cemu is, in the forms _wiiu_files names; another form is only shown (Cemu installs it itself).
# 3DS ones are .cia files Azahar installs into its own SD card (saves/3ds/azahar-emu/sdmc), PS3 ones
# .pkg files RPCS3 installs into its dev_hdd0: both fetched and installed on Batocera 44 (romm_extra_files),
# shown where they can't be (an older Batocera, or Install 3DS .cia games / Install PS3 packages off).
EXTRAS_SHOWN = {"wiiu", "3ds", "ps3"}


def romm_extras_shown(rom, system):
    """The update and DLC files RomM lists for a game of EXTRAS_SHOWN (said on its page, not
    fetched), by name; [] for another system."""
    if system not in EXTRAS_SHOWN:
        return []
    return sorted((dict(f, category=str(f.get("category")).lower()) for f in rom.get("files") or []
                   if str(f.get("category")).lower() in EXTRAS_CATEGORIES and f.get("file_name")),
                  key=lambda f: (f["category"] != "update", f["file_name"].lower()))


def extras_about(files):
    """"Update and 3 DLC" / "Update" / "2 DLC" for a list romm_extra_files gave."""
    files = [f for f in files if not str(f.get("file_name") or "").lower().endswith(_rpcs3.RPCS3_LICENCES)]   # (a PS3 licence isn't one)
    up = any(f.get("category") == "update" for f in files)
    # (a Wii U title is many files: one DLC per title, not per file)
    n = len({f.get("group") or id(f) for f in files if f.get("category") == "dlc"})
    if up and n:
        return _i18n.trn("Update and {:,} DLC", "Update and {:,} DLC", n).format(n)
    if up:
        return _i18n.tr("Update")
    return _i18n.trn("{:,} DLC", "{:,} DLC", n).format(n) if n else ""


def extras_bytes(files):
    return sum(f.get("file_size_bytes") or 0 for f in files)


def extras_dest(rom, f, home=None):
    """Where one of RomM's update/DLC files goes: its game's folder (extras_folder)/<name> (a Wii U
    title's file: under the path it has in RomM's update/ or dlc/ folder)."""
    if f.get("rel"):
        return os.path.join(extras_folder(rom, f["category"], home), *[_core.safe_name(p) for p in f["rel"]])
    return os.path.join(extras_folder(rom, f["category"], home), _core.safe_name(f["file_name"]))


# ---------------------------------------------------------- what's here (extras.json)

def _store_path():
    return os.path.join(_core.DATA_DIR, "extras.json")


def _load():
    try:
        with open(_store_path(), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _sig(p):
    st = os.lstat(p)
    return [st.st_size, st.st_ino, st.st_mtime_ns]


def record_extras(rom, paths, fetched=False):
    """Note the files this download wrote for the game (added to what it had). fetched: the fetch
    extras_fetching listed files for has ended; what it listed and didn't bring is forgotten."""
    with _lock:
        got = _load()
        rec = got.get(str(rom["id"])) or {}
        files = dict(rec.get("files") or {})
        for p in paths:
            try:
                files[os.path.normpath(p)] = _sig(p)
            except OSError:
                pass
        rec = dict(rec, name=rom.get("name"), files=files)                      # (a PS4 one's "unpacked" stays)
        if rec.get("fetching"):
            rec["fetching"] = [p for p in rec["fetching"] if p not in files and (not fetched or os.path.lexists(p))]
        if not rec.get("fetching"):
            rec.pop("fetching", None)
        got[str(rom["id"])] = rec
        if fetched and not any(rec.get(k) for k in rec if k not in ("name", "wanted")):   # (a fetch that brought nothing leaves no record)
            del got[str(rom["id"])]
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)


def extras_fetching(rom, dests, titles=None):
    """Note, before they're fetched, the places among dests where nothing is yet: a file that turns up
    in one is the app's. For a Wii U title, whose thousands of files are noted down (record_extras) a
    title at a time and not one by one: what a fetch the box went off during left is then known for the
    app's own, never taken for a file of the owner's. Returns those: the places an earlier fetch
    listed that hold a file it never got to note down.
    titles: {a title's name in RomM (a file's "group"): where each of its files goes}, kept as what
    each title is made of ("wanted"): install_wiiu installs one only when every file of it is here."""
    with _lock:
        got = _load()
        rec = got.get(str(rom["id"])) or {"name": rom.get("name"), "files": {}}
        files = rec.get("files") or {}
        stale = {p for p in rec.get("fetching") or [] if p not in files and os.path.lexists(p)}
        new = {os.path.normpath(p) for p in dests if not os.path.lexists(p)}
        wanted = dict(rec.get("wanted") or {}, **{g: sorted(os.path.normpath(p) for p in ps) for g, ps in (titles or {}).items()})
        got[str(rom["id"])] = dict(rec, fetching=sorted(stale | new), **({"wanted": wanted} if wanted else {}))
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)
    return stale


def _still_ours(p, sig):
    try:
        return _sig(p) == sig and _root_of(p) is not None
    except OSError:
        return False


def _by_folder(test):
    """test(path), asked once for each folder and answered from that for every file in it. Whether a
    path is in one of the app's folders resolves links against each of them: a Wii U title is
    thousands of files in a few folders."""
    seen = {}

    def of(p):
        d = os.path.dirname(p)
        if d not in seen:
            seen[d] = test(p)
        return seen[d]
    return of


def _ours_by_folder():
    """_still_ours for many files: (path, signature) -> still as the app wrote it, in one of its folders
    (those resolved once, then each folder once: _by_folder)."""
    real = [os.path.realpath(r) for r in _roots()]

    def inside(p):                            # _root_of(p) is not None
        q = os.path.realpath(p)
        return any(q != r and q.startswith(r + os.sep) for r in real)
    rooted = _by_folder(inside)

    def ours(p, sig):
        try:
            return _sig(p) == sig and rooted(p)
        except OSError:
            return False
    return ours


def extras_here(rom):
    """The game's update and DLC files the app wrote that are still as it wrote them (a 3DS game's:
    also what the app had Azahar install of them)."""
    rec, ours = _load().get(str(rom["id"])) or {}, _ours_by_folder()
    return sorted([p for p, sig in (rec.get("files") or {}).items() if ours(p, sig)] + _azahar.azahar_extras(rom))


def extras_held(rid=None):
    """{rom id: bytes}: what the app wrote of each game's update and DLC that is still as it wrote it
    (what Remove its update and DLC frees, and deleting the game), plus what Azahar holds of a 3DS
    game besides the file that starts it. Each record read once: for a list of games. rid: that game
    only, and only its own files are looked at (a game's menu)."""
    out, ours = {}, _ours_by_folder()
    got = _load()
    for key, rec in (got.items() if rid is None else [(str(rid), got.get(str(rid)))]):
        if ":" in key or not isinstance(rec, dict):       # (a PSN game's own files: ps3_game_bytes)
            continue
        n = sum(sig[0] for p, sig in (rec.get("files") or {}).items() if ours(p, sig))
        if n:
            out[key] = n
    for key, n in _azahar.azahar_held(rid).items():
        out[key] = out.get(key, 0) + n
    return out


def extras_have(rom, dest, here=None):
    """dest (extras_dest) is here as the app wrote it, or (a PS4 add-on) what it was unpacked to is:
    its param.sfo, which shadPS4 knows it by, still as the app wrote it. A PS4 package still waiting
    to be unpacked isn't (shadPS4 can't use it yet: Get its update and DLC unpacks it)."""
    here = {os.path.normpath(p) for p in extras_here(rom)} if here is None else here
    if _core._inside(dest, n3ds_root()):                    # a 3DS one: Azahar holds what the app installed of it
        return _azahar.azahar_extra_has(rom, dest)
    if _core._inside(dest, wiiu_root()):                    # a Wii U one: the title it went into is still the app's
        return _wiiu_has(_load().get(str(rom["id"])) or {}, dest)
    if _core._inside(dest, ps3_root()):                     # a PS3 one: where RPCS3 has it is still there
        got = _load()
        to = next((t for t in (((got.get(k) or {}).get("unpacked") or {}).get(os.path.normpath(dest))
                               for k in (str(rom["id"]), _ps3_game_key(rom))) if t), None)
        return bool(to) and os.path.lexists(to)
    if os.path.normpath(dest) in here and not _core._inside(dest, ps4_root()) and not _core._inside(dest, x360_root()):
        return True
    to = ((_load().get(str(rom["id"])) or {}).get("unpacked") or {}).get(os.path.normpath(dest))
    if to and _core._inside(to, x360_content_root()):       # an Xbox 360 one: any file it unpacked to
        return any(_core._inside(p, to) for p in here)
    return bool(to) and os.path.normpath(os.path.join(to, *_pkg.PKG_SFO.split("/"))) in here


def _wiiu_has(rec, dest, memo=None):
    """The Wii U update or DLC file dest (where it was fetched to) is in Cemu, per the game's record
    rec: the title it went into is there, its code/app.xml still as the app wrote it (the fetched files
    stand for a title only once it's in its place: _wiiu_put). memo: a dict for the titles looked at
    already (a title is hundreds of files)."""
    to = (rec.get("unpacked") or {}).get(os.path.normpath(dest))
    if not isinstance(to, str):
        return False
    memo = {} if memo is None else memo
    if to not in memo:
        p = os.path.normpath(os.path.join(to, "code", "app.xml"))
        sig, was = (rec.get("files") or {}).get(p), (rec.get("was") or {}).get(p)   # ("was": while a newer one replaces it)
        memo[to] = (bool(sig) and _still_ours(p, sig)) or (bool(was) and _still_ours(p, was))
    return memo[to]


def wiiu_haver(rom):
    """dest -> _wiiu_has for the game, its record read once (for the hundreds of files of one title)."""
    rec, memo = _load().get(str(rom["id"])) or {}, {}
    return lambda dest: _wiiu_has(rec, dest, memo)


def extras_missing(rom, files, system=None):
    """The files of `files` (romm_extra_files for system) that aren't here as the app wrote them: what
    Get its update and DLC still has to fetch or install."""
    if system in WIIU_SYSTEMS:
        has, home = wiiu_haver(rom), wiiu_root()
        return [f for f in files if not has(extras_dest(rom, f, home))]
    here, home = {os.path.normpath(p) for p in extras_here(rom)}, extras_home(system)
    return [f for f in files if not extras_have(rom, extras_dest(rom, f, home), here)]


def extras_on_box(rom, files, system=None):
    """True when every file of `files` (romm_extra_files for system) is here as the app wrote it."""
    return bool(files) and not extras_missing(rom, files, system)


def _ps4_mine(rec):
    """The folders in roms/ps4/DLC the game's record says the app unpacked and that are still only
    the app's: every file in one is a file it recorded, as it wrote it. (One the record names with
    none of its files recorded yet: a power cut after it was put there, before they were noted.)"""
    files, out = rec.get("files") or {}, []
    for to in (rec.get("unpacked") or {}).values():
        if not os.path.isdir(to):
            continue
        inside = {p: s for p, s in files.items() if _core._inside(p, to)}
        there = [os.path.normpath(os.path.join(dp, n)) for dp, _, ns in os.walk(to) for n in ns]
        if not inside or all(p in inside and _still_ours(p, inside[p]) for p in there):
            out.append(to)
    return out


def unpack_ps4_dlc(rom, path, exe, stop=None, paused=None):
    """Unpack the add-on package path (fetched for the PS4 game rom) where shadPS4 looks, record the
    files it became in its place, then delete it. Its folder there from an earlier time is the app's
    to replace only when it's still only the app's (_ps4_mine). Where it goes is recorded before
    anything's written there, so Remove and deleting the game always find it. stop, paused: as
    pkg.unpack_dlc takes them. Returns that folder; PkgError (the package stays) says why not."""
    rid, src = str(rom["id"]), os.path.normpath(path)

    def noted(to):
        with _lock:
            got = _load()
            rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
            got[rid] = dict(rec, unpacked=dict(rec.get("unpacked") or {}, **{src: os.path.normpath(to)}))
            _core.atomic_write_json(_store_path(), got)
    to, made = _pkg.unpack_dlc(exe, path, _ps4_mine(_load().get(rid) or {}), before=noted, stop=stop, paused=paused)
    with _lock:
        got = _load()
        rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
        files = {p: s for p, s in (rec.get("files") or {}).items()
                 if os.path.normpath(p) != src and not _core._inside(p, to)}
        for p in made:
            files[os.path.normpath(p)] = _sig(p)
        got[rid] = dict(rec, files=files)
        _core.atomic_write_json(_store_path(), got)
    os.remove(path)                       # its files recorded first: a power cut leaves a package to unpack again
    d = os.path.dirname(path)
    while _root_of(d):                    # its emptied folders, up to the shared one
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)
    return to


def _x360_mine(rec, to, listing=None):
    """The folder to in xenia's content is the app's to replace: every file in it is one the game's
    record holds, as the app wrote it. (Or, put there before a power cut, before its files were noted:
    the record names it, and its files are exactly the package's, listing = stfs_listing's.)"""
    files = rec.get("files") or {}
    if os.path.islink(to):
        return False
    there = [os.path.normpath(os.path.join(dp, n)) for dp, _, ns in os.walk(to) for n in ns]
    if not any(_core._inside(p, to) for p in files) and os.path.normpath(to) in (rec.get("unpacked") or {}).values():
        try:
            return listing is not None and len(there) == len(listing) and all(
                os.path.getsize(os.path.join(to, *n.split("/"))) == size for n, size in listing.items())
        except OSError:
            return False
    ours = _ours_by_folder()
    return all(p in files and ours(p, files[p]) for p in there)


def unpack_x360(rom, path, pause=None):
    """Unpack the Xbox 360 update or add-on package path (fetched for the game rom) where xenia looks
    (x360_content_root()/<title id>/<type>/<its name>), every block checked against its SHA-1, record the
    files it became, then delete it. Its folder there from an earlier time is replaced only when it's
    still only the app's. Where it goes is recorded before anything's written. pause: stfs_unpack's.
    Returns that folder; StfsError (the package stays) says why not."""
    rid, src = str(rom["id"]), os.path.normpath(path)
    info = _stfs.stfs_info(path)
    if info["type"] not in (_stfs.STFS_UPDATE, _stfs.STFS_ADDON):
        raise _stfs.StfsError(_i18n.tr("isn't an update or an add-on"))
    to = os.path.normpath(os.path.join(x360_content_root(), "%08X" % info["title"], "%08X" % info["type"],
                                       os.path.basename(src)))
    with _lock:
        got = _load()
        rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
        if os.path.lexists(to) and not _x360_mine(rec, to, _stfs.stfs_listing(path)):
            raise _stfs.StfsError(_i18n.tr("is in xenia already (%s)") % os.path.relpath(to, _core.USERDATA))
        before = (rec.get("unpacked") or {}).get(src)
        got[rid] = dict(rec, unpacked=dict(rec.get("unpacked") or {}, **{src: to}))
        _core.atomic_write_json(_store_path(), got)
    work = to + ".unpacking"
    shutil.rmtree(work, ignore_errors=True)
    made_dirs = []
    d = os.path.dirname(to)
    while _root_of(d) and not os.path.isdir(d):
        made_dirs.append(d)
        d = os.path.dirname(d)
    os.makedirs(os.path.dirname(to), exist_ok=True)
    try:
        _stfs.stfs_unpack(path, work, pause=pause)
    except BaseException:
        # nothing of it stays: its half-made folder, the folders made for it, and its claim on to
        # (a folder xenia's own menu puts there later is never taken for the app's)
        shutil.rmtree(work, ignore_errors=True)
        for d in made_dirs:
            try:
                os.rmdir(d)
            except OSError:
                break
        with _lock:
            got = _load()
            rec = got.get(rid)
            if rec is not None:
                unpacked = {k: v for k, v in (rec.get("unpacked") or {}).items() if k != src}
                if before is not None:
                    unpacked[src] = before
                got[rid] = dict(rec, unpacked=unpacked)
                _core.atomic_write_json(_store_path(), got)
        raise
    if os.path.lexists(to):
        shutil.rmtree(to)                 # the app's own from before (checked above)
    os.rename(work, to)
    made = [os.path.join(dp, n) for dp, _, ns in os.walk(to) for n in ns]
    with _lock:
        got = _load()
        rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
        files = {p: s for p, s in (rec.get("files") or {}).items()
                 if os.path.normpath(p) != src and not _core._inside(p, to)}
        for p in made:
            files[os.path.normpath(p)] = _sig(p)
        got[rid] = dict(rec, files=files)
        _core.atomic_write_json(_store_path(), got)
    os.remove(path)                       # its files recorded first: a power cut leaves a package to unpack again
    d = os.path.dirname(path)
    while _root_of(d):
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)
    return to


def extras_files():
    """Every game's update and DLC files the app wrote (normalised paths)."""
    return {p for rec in _load().values() for p in (rec.get("files") or {})}


def remove_extras(rom, game=False):
    """Delete the game's update and DLC the app wrote (never a file put there since, never
    outside the folders of _root_of), then its emptied folders. game: what RPCS3 installed of a
    PSN game too (deleting the game). A 3DS game's: what the app had Azahar install of them, never
    the title's saves. Returns bytes freed."""
    with _lock:
        got = _load()
        keys = [k for k in [str(rom["id"])] + ([_ps3_game_key(rom)] if game else []) if got.get(k)]
        freed = sum(_remove_record(got, k) for k in keys)
        if keys:
            _core.atomic_write_json(_store_path(), got)
    return freed + _azahar.azahar_remove_extras(rom)      # (a 3DS game's: exactly what the app had Azahar install)


def _remove_record(got, rid):
    """remove_extras for one record of got (changed in place); bytes freed."""
    rec = got[rid]
    freed, left = 0, {}
    was = rec.get("was") or {}                # a PS3 file being replaced when the box went off
    # (a Wii U title is thousands of files: where each is, is looked up once a folder)
    ours, rooted, waiting = _ours_by_folder(), _by_folder(_root_of), _by_folder(lambda p: _core._inside(p, wiiu_root()))
    for p, sig in (rec.get("files") or {}).items():
        tmp = _switch.rewrite_temp(p)         # a rewrite the box went off during
        if os.path.isfile(tmp) and rooted(p):
            try:
                os.remove(tmp)
            except OSError:
                pass
        if p.lower().endswith(".zip") and waiting(p):     # a fetched zip's files, unpacked beside it when the box went off
            _cemu.cemu_rmtree(p + _cemu.CEMU_UNZIPPED)
        if not ours(p, sig) and not (p in was and ours(p, was[p])):
            continue                          # gone, or another file now: not the app's
        try:
            size = os.path.getsize(p)
            os.remove(p)
            freed += size
        except OSError as e:
            _core.log("extras %s: %s" % (p, e))
            left[p] = sig
    fetching = [p for p in rec.get("fetching") or [] if p not in (rec.get("files") or {})]
    for p in fetching:                        # what a fetch the box went off during left (extras_fetching)
        try:
            if os.path.isfile(p) and not os.path.islink(p) and waiting(p):
                size = os.path.getsize(p)
                os.remove(p)
                freed += size
        except OSError as e:
            _core.log("extras %s: %s" % (p, e))
    unpacked = rec.get("unpacked") or {}
    for to in set(unpacked.values()) | set(rec.get("installing") or []):     # a PS4 or Xbox 360 add-on's half-made folder (a power cut while unpacking), a Wii U title's
        if _core._inside(to, _rpcs3.rpcs3_hdd0()):
            continue
        work = to + ".unpacking" if _core._inside(to, x360_content_root()) else \
            to + _cemu.CEMU_WORK if _core._inside(to, _cemu.cemu_titles()) else _pkg.dlc_work(to)
        if _root_of(work) and os.path.isdir(work) and not os.path.islink(work):
            shutil.rmtree(work, ignore_errors=True)
    for d in sorted(rec.get("dirs") or [], key=len, reverse=True):     # folders a PS3 package made, when empty
        if _root_of(d):
            try:
                os.rmdir(d)
            except OSError:
                pass
    for d in {os.path.dirname(p) for p in list(rec.get("files") or {}) + fetching} | set(unpacked.values()):
        if _core._inside(d, _cemu.cemu_titles()):
            continue                          # (in Cemu's storage only the folders the app made go: "dirs")
        while _root_of(d):                    # up to the shared folder, which stays
            try:
                os.rmdir(d)                   # only when it's empty
            except FileNotFoundError:
                pass
            except OSError:
                break
            d = os.path.dirname(d)
    if left:
        got[rid] = dict(rec, files=left, unpacked={k: v for k, v in unpacked.items()
                                                    if any(_core._inside(p, v) for p in left)})
    else:
        got.pop(rid, None)
    _core.log("EXTRAS removed %s (%s)" % (rec.get("name"), _core.human_size(freed)))
    return freed


# ---------------------------------------------------------- PS3 packages, through RPCS3 (romm/rpcs3.py)

def _ps3_game_key(rom):
    """The record of what RPCS3 installed of a PSN game itself, and of its update and DLC (they
    replace its files, so they only go with it): not what Remove its update and DLC takes."""
    return "%s:game" % rom["id"]


def _ps3_ours(recs, p):
    """p is a file the app put in RPCS3's storage, still as it put it (per the records recs)."""
    try:
        sig = _sig(p)
    except OSError:
        return False
    return _root_of(p) is not None and any(sig in ((r.get("files") or {}).get(p), (r.get("was") or {}).get(p)) for r in recs)


def _ps3_same(a, b):
    """Two files hold the same bytes."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _ps3_order(staged):
    """Packages in the order they go in: what starts (a game, then its updates by version), then the rest."""
    title = staged["title_id"]
    boots = os.path.join("USRDIR", "EBOOT.BIN") in staged["titles"][title]
    sfo = _rpcs3.rpcs3_sfo(os.path.join(staged["dir"], title, "PARAM.SFO"))
    return (0 if boots else 1, _rpcs3.rpcs3_version(sfo.get("APP_VER")) or (0, 0))


def _ps3_merge(rom, src, staged, base):
    """Move what RPCS3 installed of the package src (rpcs3_stage's answer) into its storage, and record it.
    Per title folder: an update older than the one there is left out (the newer one stays); a package
    with no version of its own (DLC) keeps the PARAM.SFO that's there. A file there that isn't the app's
    is never replaced: one with the same bytes stays as it is, any other refuses the whole package before
    anything moves (Rpcs3Error). What's about to move is recorded first, by the signature it keeps across
    the move, so Remove knows every file even when the box goes off half way; that the package is
    installed is recorded last, once all of it is in. Returns the title folders that now hold it."""
    rid, src, games = str(rom["id"]), os.path.normpath(src), _rpcs3.rpcs3_games()
    with _lock:
        got = _load()
        key = _ps3_game_key(rom) if base or got.get(_ps3_game_key(rom)) else rid
        other = rid if key != rid else _ps3_game_key(rom)
        recs = [got.get(key) or {}, got.get(other) or {}]
        moves, dirs, into = [], set(), []
        for t in sorted(staged["titles"]):
            real, here = os.path.normpath(os.path.join(games, t)), os.path.join(staged["dir"], t)
            if os.sep in t or t in (".", "..") or os.path.islink(real) or (os.path.lexists(real) and not os.path.isdir(real)):
                raise _rpcs3.Rpcs3Error(_i18n.tr("is in RPCS3 already (%s)") % os.path.relpath(real, _core.USERDATA))
            new = _rpcs3.rpcs3_version(_rpcs3.rpcs3_sfo(os.path.join(here, "PARAM.SFO")).get("APP_VER"))
            has_sfo = os.path.isfile(os.path.join(real, "PARAM.SFO"))
            old = _rpcs3.rpcs3_version(_rpcs3.rpcs3_sfo(os.path.join(real, "PARAM.SFO")).get("APP_VER"))
            into.append(real)
            if new is not None and old is not None and new < old:
                _core.log("RPCS3 %s: %s has version %02d.%02d, older than the %02d.%02d installed: left out" % (
                    (os.path.basename(src), t) + new + old))
                continue
            for rel in staged["titles"][t]:
                if rel == "PARAM.SFO" and has_sfo and new is None:
                    continue
                d = os.path.join(real, rel)
                up = os.path.dirname(d)
                while up != real and not os.path.lexists(up):
                    dirs.add(up)
                    up = os.path.dirname(up)
                if not _core._inside(up, games):          # (a link out of RPCS3's games: not followed)
                    raise _rpcs3.Rpcs3Error(_i18n.tr("is in RPCS3 already (%s)") % os.path.relpath(d, _core.USERDATA))
                if not os.path.isdir(up) and os.path.lexists(up):
                    raise _rpcs3.Rpcs3Error(_i18n.tr("is in RPCS3 already (%s)") % os.path.relpath(up, _core.USERDATA))
                if os.path.lexists(d):
                    if os.path.islink(d) or not os.path.isfile(d):
                        raise _rpcs3.Rpcs3Error(_i18n.tr("is in RPCS3 already (%s)") % os.path.relpath(d, _core.USERDATA))
                    if not _ps3_ours(recs, d):
                        if _ps3_same(os.path.join(here, rel), d):
                            continue                  # RPCS3 has this very file: it stays its own
                        raise _rpcs3.Rpcs3Error(_i18n.tr("is in RPCS3 already (%s)") % os.path.relpath(d, _core.USERDATA))
                moves.append((os.path.join(here, rel), d))
            for rel in staged["empty"].get(t) or []:
                d = os.path.join(real, rel)
                while d != real and not os.path.lexists(d):
                    dirs.add(d)
                    d = os.path.dirname(d)
            if not os.path.lexists(real):
                dirs.add(real)
        rec = got.get(key) or {"name": rom.get("name"), "files": {}}
        files, was = dict(rec.get("files") or {}), {}
        taken = dict((got.get(other) or {}).get("files") or {})
        for s, d in moves:
            # the file it replaces, as it is there now (an earlier move the box went off during never
            # replaced it: its signature is still under that record's "was")
            for owner in (rec.get("was") or {}, (got.get(other) or {}).get("was") or {}, taken, files):
                if d in owner and os.path.lexists(d) and (d not in was or owner[d] == _sig(d)):
                    was[d] = owner[d]
            taken.pop(d, None)
            files[d] = _sig(s)
        # before anything moves, only what undoing it needs: the files and the ones they replace. That
        # the package is installed ("unpacked") is written once every file is in: a box that goes off
        # half way leaves an update that isn't said to be there (Get, which moves the rest in)
        got[key] = dict(rec, name=rom.get("name") or rec.get("name"), files=files, was=was,
                        dirs=sorted(set(rec.get("dirs") or []) | dirs))
        if got.get(other):
            got[other] = dict(got[other], files=taken)
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)
        for d in sorted(dirs, key=len):
            os.makedirs(d, exist_ok=True)
        for s, d in moves:
            os.replace(s, d)
        got = _load()
        rec = {k: v for k, v in (got.get(key) or {}).items() if k != "was"}
        to = os.path.normpath(os.path.join(games, staged["title_id"]))
        got[key] = dict(rec, unpacked=dict(rec.get("unpacked") or {}, **{src: to}))
        _core.atomic_write_json(_store_path(), got)
    _core.log("RPCS3 %s -> %s (%d files moved in)" % (os.path.basename(src), ", ".join(into), len(moves)))
    return into


def _ps3_licence(rom, src, base):
    """Copy the licence src (.rap, .edat) into RPCS3's exdata, unless one of that name is there (it's
    never replaced), and record the copy. Returns where RPCS3 has it."""
    rid, src = str(rom["id"]), os.path.normpath(src)
    dest = os.path.normpath(os.path.join(_rpcs3.rpcs3_exdata(), os.path.basename(src)))
    with _lock:
        got = _load()
        key = _ps3_game_key(rom) if base or got.get(_ps3_game_key(rom)) else rid
        rec = got.get(key) or {"name": rom.get("name"), "files": {}}
        files = dict(rec.get("files") or {})
        if not os.path.lexists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".romm-o-cera.tmp"
            try:
                shutil.copyfile(src, tmp)
                os.replace(tmp, dest)
            finally:
                if os.path.lexists(tmp):
                    os.remove(tmp)
            files[dest] = _sig(dest)
            _core.log("RPCS3 licence %s -> %s" % (os.path.basename(src), dest))
        got[key] = dict(rec, files=files, unpacked=dict(rec.get("unpacked") or {}, **{src: dest}))
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)
    return dest


def _ps3_done(rom, path):
    """A fetched update or DLC file that's installed goes, with its emptied folders and its line in
    the game's record (which goes too once it holds nothing)."""
    os.remove(path)
    d = os.path.dirname(path)
    while _root_of(d):
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)
    with _lock:
        got = _load()
        rid = str(rom["id"])
        rec = got.get(rid)
        if rec and os.path.normpath(path) in (rec.get("files") or {}):
            files = {k: v for k, v in rec["files"].items() if k != os.path.normpath(path)}
            if files or rec.get("unpacked"):
                got[rid] = dict(rec, files=files)
            else:
                got.pop(rid)
            _core.atomic_write_json(_store_path(), got)


def ps3_installed(rom, paths):
    """Those of a PSN game's own packages and licences among paths that RPCS3 holds now: the game's
    record says each went in whole, where it went is still there, and a ".psn" file among paths names
    a title that starts there. [] for a game whose install failed, waits or was cut off. (What makes
    their copy in roms/ps3 one too many: Downloader._drop_installers.)"""
    boots = False
    for p in paths:
        if p.lower().endswith(_rpcs3.PSN_EXT) and os.path.isfile(p):
            try:
                with open(p, errors="replace") as f:
                    title = f.read(64).strip().upper()
            except OSError:
                continue
            boots = boots or bool(re.fullmatch(r"[A-Z0-9]{9}", title) and os.path.isfile(
                os.path.join(_rpcs3.rpcs3_games(), title, "USRDIR", "EBOOT.BIN")))
    if not boots:
        return []
    unpacked = (_load().get(_ps3_game_key(rom)) or {}).get("unpacked") or {}
    return sorted(p for p in {os.path.normpath(p) for p in paths}
                  if isinstance(unpacked.get(p), str) and os.path.lexists(unpacked[p]))


def ps3_game_bytes(rom):
    """The size of what the app put into RPCS3 for a PSN game (its files there still as it put them):
    the game's size on this box once its package is gone."""
    rec = _load().get(_ps3_game_key(rom)) or {}
    total = 0
    for p, sig in (rec.get("files") or {}).items():
        if _still_ours(p, sig):
            total += sig[0]
    return total


def install_ps3(rom, paths, base=False, stop=None, paused=None, room=None):
    """Install the PS3 packages among paths through RPCS3, and copy the licences among them to its
    exdata. base: they're a PSN game's own files (recorded as the game's; the downloader deletes
    them once the game starts from RPCS3, _drop_installers); else its fetched update and DLC, each
    deleted once it's in. Updates (and all of a game's own)
    are installed by RPCS3 first and moved in by their versions, oldest first; DLC one at a time.
    stop, paused: rpcs3_stage's; nothing moves into RPCS3's storage while paused() (a game runs).
    room(path) raises Rpcs3Error when there's no space to install it.
    Returns (the title folders in RPCS3 that hold them, [(path, why it wasn't installed)])."""
    with _rpcs3._rpcs3_lock:                  # the whole of it: another game's install waits its turn
        return _install_ps3(rom, paths, base, stop, paused, room)


def _install_ps3(rom, paths, base, stop, paused, room):
    titles, failed = [], []
    for p in paths:
        if p.lower().endswith(_rpcs3.RPCS3_LICENCES):
            try:
                _ps3_licence(rom, p, base)
                if not base:
                    _ps3_done(rom, p)
            except OSError as e:
                failed.append((p, e.strerror or str(e)))
    pkgs = [p for p in paths if p.lower().endswith(".pkg")]
    first = [p for p in pkgs if base or os.path.basename(os.path.dirname(p)) == "update"]
    _rpcs3.rpcs3_clear()
    try:
        for group in [first] + [[p] for p in pkgs if p not in first]:
            staged = []
            for p in group:
                try:
                    if room:
                        room(p)
                    staged.append((p, _rpcs3.rpcs3_stage(p, stop=stop, paused=paused)))
                except (_rpcs3.Rpcs3Error, OSError) as e:
                    _core.log("RPCS3 %s: %s" % (p, e))
                    failed.append((p, getattr(e, "strerror", None) or str(e)))
            for p, st in sorted(staged, key=lambda x: _ps3_order(x[1])):
                while paused and paused():
                    if stop:
                        stop()
                    time.sleep(1)
                try:
                    titles += [t for t in _ps3_merge(rom, p, st, base) if t not in titles]
                    if not base:
                        _ps3_done(rom, p)
                except (_rpcs3.Rpcs3Error, OSError) as e:
                    _core.log("RPCS3 %s: %s" % (p, e))
                    failed.append((p, getattr(e, "strerror", None) or str(e)))
            _rpcs3.rpcs3_clear()
    finally:
        _rpcs3.rpcs3_clear()
    return titles, failed


# ---------------------------------------------------------- 3DS .cia files, through Azahar (romm/azahar.py)

def install_3ds(rom, paths, exe, game=None, check=None, room=None):
    """Have Azahar install the game's fetched update and DLC .cia files among paths, each deleted once
    it's in. Only an update (title 0004000e...) or DLC (0004008c...) of this very game (game: its title
    id; when that can't be told nothing is installed, as one of them could be another game's that RomM
    files under this one), decrypted, and never over a title Azahar holds that the app didn't install.
    Azahar replaces a title by whichever .cia it's given, so of several for one title only the newest
    goes in (by the version in each, then the biggest), and never over a newer one the app installed
    before: the others are left out and deleted, the title standing for them too.
    check(): called before each install, raises when it can't happen now (a game runs: what's left waits).
    room(path) raises AzaharError when there's no space to install it.
    Returns (the titles installed, [(path, why it wasn't installed)])."""
    titles, failed, groups = [], [], {}
    if not game:                                  # they stay as they came, and it's said
        why = _i18n.tr("can't read it (%s)") % (rom.get("fs_name") or rom.get("name") or "")
        return titles, [(p, why) for p in sorted(paths)]
    for p in sorted(paths):
        info = _azahar.cia_info(p)
        if info is None or info["title"][:8] not in (_azahar.AZAHAR_UPDATE, _azahar.AZAHAR_DLC) \
                or info["title"][8:] != game[8:]:
            failed.append((p, _i18n.tr("isn't an update or an add-on")))
        else:
            groups.setdefault(info["title"], []).append((info["version"], os.path.getsize(p), p, info))
    for title in sorted(groups, key=lambda t: (t[:8] != _azahar.AZAHAR_UPDATE, t)):      # the update, then the DLC
        best, rest = max(groups[title])[2:], [x[2] for x in sorted(groups[title])[:-1]]
        p, info = best
        try:
            if info["encrypted"]:
                raise _azahar.AzaharError(_i18n.tr("an encrypted .cia: Azahar installs decrypted ones only"))
            if _azahar.azahar_theirs(rom, title, extra=True):
                raise _azahar.AzaharTheirs()
            have = _azahar.azahar_version(title)
            if _azahar.azahar_extra_has(rom, p) and have == info["version"]:
                pass                              # in already (its file was fetched again)
            elif have is not None and have > info["version"]:
                _core.log("AZAHAR %s: version %d, older than the %d installed: left out" % (os.path.basename(p), info["version"], have))
                _azahar.azahar_extra_covers(rom, title, p)
            else:
                if room:
                    room(p)
                if check:
                    check()
                _azahar.azahar_install(rom, p, exe, (title, info["main"]), extra=True)
                titles.append(title)
        except _azahar.AzaharTheirs:
            failed.append((p, _i18n.tr("is in Azahar already (%s)") % os.path.relpath(
                os.path.dirname(_azahar.azahar_content(title)), os.path.dirname(_azahar.azahar_titles()))))
            continue
        except (_azahar.AzaharError, OSError) as e:
            _core.log("azahar %s: %r" % (p, e))
            failed.append((p, getattr(e, "strerror", None) or str(e)))
            continue
        for old in rest:                          # an older one of the same title: the one that's in stands for it
            _azahar.azahar_extra_covers(rom, title, old)
        for done in [p] + rest:
            try:
                _ps3_done(rom, done)
            except OSError as e:
                _core.log("azahar %s: %r" % (done, e))
    return titles, failed


# ---------------------------------------------------------- Wii U titles, into Cemu's storage (romm/cemu.py)

def _wiiu_mine(rec, to):
    """The title folder to in Cemu's storage is the app's to replace: every file in it is one the
    game's record holds, as the app wrote it (an empty one: a folder the record says the app made)."""
    files = rec.get("files") or {}
    if os.path.islink(to) or not os.path.isdir(to):
        return False
    there = []
    for dp, dns, names in os.walk(to):
        if any(os.path.islink(os.path.join(dp, d)) for d in dns):
            return False
        there += [os.path.normpath(os.path.join(dp, n)) for n in names]
    if not there:
        return os.path.normpath(to) in (rec.get("dirs") or [])
    ours, was = _ours_by_folder(), rec.get("was") or {}       # ("was": the one a swap the box went off during was replacing)
    return all((p in files and ours(p, files[p])) or (p in was and ours(p, was[p])) for p in there)


def _wiiu_put(rom, unit, to, stop=None, check=None):
    """Write the title unit holds (its folder "root", title_info's "info", the fetched files it "stands"
    for) into its place to in Cemu's storage. It's written beside its place first (to + ".installing":
    a name only the app writes, and one Cemu doesn't take for a title), whole and checked, then takes it
    in one rename: a title of the app's from before goes only then, and only when it's still all the
    app's (CemuTheirs). What the record says, step by step, so that a box that goes off at any point
    leaves the truth: "installing" names the place while the title is written (Remove finds what's
    half-written); just before the swap the new files are recorded by the signature they keep across
    the rename, and the old title's under "was" (still the app's to remove or replace, whole or half
    deleted); only once the title is in its place do the fetched files stand for it ("unpacked":
    _wiiu_has). check(): asked once more right before the swap, raises when a game started or Cemu was
    opened while the title was written: one from before is never replaced under a running Cemu (the
    fetched files stay, and it's written again later). A failure leaves nothing of it. CemuError says why not."""
    rid, to, work = str(rom["id"]), os.path.normpath(to), os.path.normpath(to) + _cemu.CEMU_WORK
    made_dirs, d = [], os.path.dirname(to)
    while _core._inside(d, _cemu.cemu_mlc()) and not os.path.isdir(d):
        made_dirs.append(d)
        d = os.path.dirname(d)
    made = {x for x in made_dirs if _root_of(x)}

    def under(p):                             # (the record's own paths, normalised as to is: told by their names)
        return p.startswith(to + os.sep)
    with _lock:
        got = _load()
        rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
        got[rid] = dict(rec, name=rom.get("name") or rec.get("name"), installing=sorted(set(rec.get("installing") or []) | {to}),
                        dirs=sorted(set(rec.get("dirs") or []) | made))
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)
    _cemu.cemu_rmtree(work)                   # a try that was cut off
    os.makedirs(os.path.dirname(to), exist_ok=True)
    noted = moved = False
    try:
        _cemu.title_build(unit["root"], unit["info"], work, stop)
        with _lock:
            got = _load()
            rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
            if os.path.lexists(to) and not _wiiu_mine(rec, to):
                raise _cemu.CemuTheirs("in Cemu already")
            if check:
                check()                       # (writing it took minutes: asked again, with nothing changed yet)
            was = dict(rec.get("was") or {})
            was.update({p: s for p, s in (rec.get("files") or {}).items() if under(p) and p not in was})
            files = {p: s for p, s in (rec.get("files") or {}).items() if not under(p)}
            dirs = set(rec.get("dirs") or []) | {to} | made
            for dp, dns, names in os.walk(work):
                at = os.path.normpath(os.path.join(to, os.path.relpath(dp, work)))
                dirs.update(os.path.join(at, x) for x in dns)
                for n in names:               # (a folder's rename leaves its files' size, inode and time as they are)
                    files[os.path.join(at, n)] = _sig(os.path.join(dp, n))
            rec = dict(rec, files=files, was=was, dirs=sorted(dirs))
            got[rid] = rec
            _core.atomic_write_json(_store_path(), got)
            noted = True
            if os.path.lexists(to):
                shutil.rmtree(to)             # the app's own from before
            os.rename(work, to)
            moved = True
            rec = dict(rec, unpacked=dict(rec.get("unpacked") or {}, **{s: to for s in unit["stands"]}),
                       was={p: s for p, s in was.items() if not under(p)},
                       installing=[x for x in rec.get("installing") or [] if x != to],
                       dirs=sorted(x for x in dirs if not under(x) or os.path.isdir(x)))
            got[rid] = {k: v for k, v in rec.items() if v or k not in ("was", "installing")}
            _core.atomic_write_json(_store_path(), got)
    except BaseException:
        _cemu.cemu_rmtree(work)
        for d in made_dirs:
            try:
                os.rmdir(d)
            except OSError:
                break
        with _lock:                           # the record says what's there again: the title from before, or none
            got = _load()
            rec = got.get(rid)
            if rec is not None:
                files, was = dict(rec.get("files") or {}), dict(rec.get("was") or {})
                if noted and not moved:
                    files = {p: s for p, s in files.items() if not under(p)}
                    files.update({p: s for p, s in was.items() if under(p)})
                if not moved:
                    was = {p: s for p, s in was.items() if not under(p)}
                rec = dict(rec, files=files, was=was, installing=[x for x in rec.get("installing") or [] if x != to],
                           dirs=[x for x in rec.get("dirs") or [] if x not in made_dirs or os.path.isdir(x)])
                got[rid] = {k: v for k, v in rec.items() if v or k not in ("was", "installing")}
                _core.atomic_write_json(_store_path(), got)
        raise
    _core.log("CEMU installed %s: title %s v%d -> %s" % (rom.get("name"), unit["info"]["title"], unit["info"]["version"], to))


def _wiiu_done(rom, unit, to):
    """The fetched files a title in Cemu stands for go, with their emptied folders: noted as there
    first (extras_have), then deleted, then out of the game's record."""
    rid = str(rom["id"])
    with _lock:
        got = _load()
        rec = got.get(rid) or {"name": rom.get("name"), "files": {}}
        got[rid] = dict(rec, unpacked=dict(rec.get("unpacked") or {}, **{s: os.path.normpath(to) for s in unit["stands"]}))
        _core.atomic_write_json(_store_path(), got)
    emptied, stands = set(), set(unit["stands"])
    for p in unit["stands"]:
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
        except OSError as e:
            _core.log("cemu %s: %r" % (p, e))
            continue
        emptied.add(os.path.dirname(p))
    for d in sorted(emptied, key=len, reverse=True):      # their folders, the deepest first, up to the shared one
        while _root_of(d):
            try:
                os.rmdir(d)
            except OSError:
                break
            d = os.path.dirname(d)
    with _lock:
        got = _load()
        rec = got.get(rid)
        if rec:
            got[rid] = dict(rec, files={p: s for p, s in (rec.get("files") or {}).items()
                                        if p not in stands or os.path.lexists(p)})
            wanted = {g: ps for g, ps in (rec.get("wanted") or {}).items() if not set(ps) <= stands}
            got[rid].pop("wanted", None)
            if wanted:
                got[rid]["wanted"] = wanted
            _core.atomic_write_json(_store_path(), got)


def install_wiiu(rom, paths, game=None, check=None, room=None, stop=None, fetch=None):
    """Write the game's fetched update and DLC among paths (files in wiiu_root, as RomM keeps them) into
    Cemu's storage, each deleted once it's in. A title is a folder there holding code/, content/ and
    meta/ (copied) or title.tmd and its packages (decrypted with the owner's own common key), or a zip
    of one. Only an update (title 0005000e...) or DLC (0005000c...) of this very game (game: its title
    id; when that can't be told nothing is installed, as one of them could be another game's that RomM
    files under this one), and never over a title Cemu holds that the app didn't put there. Cemu keeps
    one update and one DLC title per game, so of several for one title only the newest goes in (by
    the version in each, then the biggest), and never over a newer one the app installed before: the
    others are left out and deleted, the title standing for them too.
    check(): called before each install and again before a title takes its place, raises when it can't
    happen now (a game runs: what's left waits).
    room(bytes) raises CemuError when there's no space for that much more. stop(): called while one is
    written, raises to stop it (nothing of it stays). fetch(): asks RomM for the owner's keys once,
    when none here opens a title's packages; True when it brought some.
    A title not all of whose files are among paths (one didn't download: the fetch said so) is left
    as it is, whole or not at all: its files wait for the one that's missing.
    Returns (the titles installed, [(path, why it wasn't installed)])."""
    titles, failed, units, temps, done = [], [], [], [], []
    paths = sorted(os.path.normpath(p) for p in paths)
    if not game:                                  # they stay as they came, and it's said
        why = _i18n.tr("can't read it (%s)") % (rom.get("fs_name") or rom.get("name") or "")
        return titles, [(p, why) for p in paths]
    here = set(paths)
    for name, parts in sorted(((_load().get(str(rom["id"])) or {}).get("wanted") or {}).items()):
        if not set(parts) <= here and set(parts) & here:
            _core.log("CEMU %s: %s isn't whole yet (%d of its %d files): not installed" % (
                rom.get("name"), name, len(set(parts) & here), len(parts)))
            paths = [p for p in paths if p not in set(parts)]
    bases = [os.path.normpath(extras_folder(rom, c, wiiu_root())) for c in EXTRAS_CATEGORIES]
    zips = [p for p in paths if p.lower().endswith(".zip") and os.path.dirname(p) in bases]

    def why_of(e):
        return getattr(e, "strerror", None) or str(e)
    try:
        for z in zips:
            tmp = z + _cemu.CEMU_UNZIPPED
            temps.append(tmp)
            try:
                if room:
                    room(_cemu.unzip_size(z))
                if check:
                    check()
                _cemu.cemu_rmtree(tmp)
                _cemu.unzip_title(z, tmp, stop)
            except (_cemu.CemuError, OSError) as e:
                _core.log("cemu %s: %r" % (z, e))
                failed.append((z, why_of(e)))
                continue
            found = [(r, _cemu.title_info(r)) for r in _cemu.title_roots(tmp)]
            if not any(info for _, info in found):
                failed.append((z, _i18n.tr("isn't an update or an add-on")))
            units += [{"root": r, "info": info, "stands": [z]} for r, info in found if info]
        used = set(zips)
        for base in bases:
            for r in _cemu.title_roots(base) if os.path.isdir(base) else []:
                stands = [p for p in paths if p not in zips and p.startswith(r + os.sep)]
                info = _cemu.title_info(r) if stands and not any(_core._inside(r, t) or r == t for t in temps) else None
                if info:
                    units.append({"root": r, "info": info, "stands": stands})
                    used.update(stands)
        failed += [(p, _i18n.tr("isn't an update or an add-on")) for p in paths if p not in used]
        groups = {}
        for u in units:
            title = u["info"]["title"]
            if title[:8] not in (_cemu.CEMU_UPDATE, _cemu.CEMU_DLC) or title[8:] != game[8:]:
                failed += [(p, _i18n.tr("isn't an update or an add-on")) for p in u["stands"]]
            else:
                u["size"] = _cemu.title_size(u["root"], u["info"])
                groups.setdefault(title, []).append(u)
        for title in sorted(groups, key=lambda t: (t[:8] != _cemu.CEMU_UPDATE, t)):      # the update, then the DLC
            cands = sorted(groups[title], key=lambda u: (u["info"]["version"], u["size"], u["root"]))
            best, to = cands[-1], os.path.normpath(_cemu.cemu_title_dir(title))
            try:
                if os.path.lexists(to) and not _wiiu_mine(_load().get(str(rom["id"])) or {}, to):
                    raise _cemu.CemuTheirs("in Cemu already")
                have = (_cemu.title_info(to) or {}).get("version") if os.path.isdir(to) else None
                if have is not None and have >= best["info"]["version"]:
                    if have > best["info"]["version"]:
                        _core.log("CEMU %s: version %d, older than the %d installed: left out" % (
                            os.path.basename(best["root"]), best["info"]["version"], have))
                else:
                    if room:
                        room(best["size"])
                    if check:
                        check()
                    try:
                        _wiiu_put(rom, best, to, stop, check)
                    except _cemu.NoCommonKey:
                        if not (fetch and fetch()):
                            raise
                        _wiiu_put(rom, best, to, stop, check)
                    titles.append(title)
            except _cemu.CemuTheirs:
                where = os.path.relpath(to, _cemu.cemu_mlc())
                failed += [(p, _i18n.tr("is in Cemu already (%s)") % where) for u in cands for p in u["stands"]]
                continue
            except (_cemu.CemuError, OSError) as e:
                _core.log("cemu %s: %r" % (best["root"], e))
                failed += [(p, why_of(e)) for p in best["stands"]]
                continue
            done += [(u, to) for u in cands]      # (an older one of the same title: the one that's in stands for it)
    finally:
        # a zip goes once every title in it is in; then the files it was unpacked to, always
        whole = {s for u, _ in done for s in u["stands"]} - {s for u in units if not any(u is d for d, _ in done) for s in u["stands"]}
        for tmp in temps:
            _cemu.cemu_rmtree(tmp)
        for u, to in done:
            if all(s in whole for s in u["stands"]):
                try:
                    _wiiu_done(rom, u, to)
                except OSError as e:
                    _core.log("cemu %s: %r" % (u["root"], e))
    return titles, failed


def make_playable(path, pause=None, progress=None):
    """A solid .nsz or .xcz update or DLC (Eden turns those away) rewritten block-compressed in place,
    checked before it replaces the original. False when there was nothing to do or no zstd."""
    if not path.lower().endswith(_switch.NSZ_EXTS) or not _switch.nsz_supported():
        return False
    if _switch.nsz_kind(path) != "solid":
        return False
    tmp = _switch.rewrite_temp(path)
    try:
        _switch.nsz_reblock(path, tmp, pause=pause, progress=progress)
        _switch.nsz_verify(tmp, pause=pause)
        _core.sync_file(tmp)                      # on disk before it takes the name (a power cut)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return True


# ---------------------------------------------------------- Eden

EDEN_CONFIGS = (("system", "configs", "eden", "qt-config.ini"),       # Batocera's layout (XDG_CONFIG_HOME)
                ("system", ".config", "eden", "qt-config.ini"))
_EDEN_KEY = "Paths\\external_content_dirs\\"
_SECTION_RE = re.compile(r"^\s*\[(.*)\]\s*$")


def _eden_names():
    """What ES's switch system calls its Edens: "eden", or the add-on's "eden-emu", "eden-nightly"…"""
    names = [e.get("name", "").lower() for name, s in _es._es_system_elements()
             if name in EXTRAS_SYSTEMS for e in s.iter("emulator")]
    return [n for n in names if n == "eden" or n.startswith("eden-")]


def eden_config():
    """Eden's qt-config.ini when ES's switch system runs Eden and the file is there, else None."""
    return _eden_ini() if _eden_names() else None


def _eden_ini():
    for parts in EDEN_CONFIGS:
        p = os.path.join(_core.USERDATA, *parts)
        if os.path.isfile(p):
            return p
    return None


def _ui_span(lines):
    """(first, end) line indexes of the [UI] section's body; None when there is none."""
    start = None
    for i, line in enumerate(lines):
        m = _SECTION_RE.match(line)
        if m:
            if start is not None:
                return start, i
            if m.group(1) == "UI":
                start = i + 1
    return (start, len(lines)) if start is not None else None


def _setting(line):
    """(key, value) of a config line; Eden writes key=value, a launcher's rewrite key = value."""
    k, _, v = line.partition("=")
    return k.strip(), v.strip()


def _count(v):
    try:
        return max(0, int(v))
    except ValueError:
        return 0


def eden_dirs(path):
    """The External Content folders Eden's config lists: entries 1 to its size, as Eden reads them."""
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        lines = f.read().splitlines()
    span = _ui_span(lines)
    if span is None:
        return []
    got = dict(_setting(line) for line in lines[span[0]:span[1]])
    dirs = [got.get("%s%d\\path" % (_EDEN_KEY, i)) for i in range(1, _count(got.get(_EDEN_KEY + "size", "")) + 1)]
    return [d for d in dirs if d]


def eden_has(path, folder):
    want = os.path.normpath(folder)
    return any(os.path.normpath(d) == want for d in eden_dirs(path))


def eden_state():
    """"ready": Eden loads the update and DLC folder; "found": Eden is there but doesn't list it
    yet; None: no Eden."""
    if uses_addon():
        return "ready"
    cfg = eden_config()
    if cfg is None:
        return None
    try:
        return "ready" if eden_has(cfg, extras_root()) else "found"
    except OSError:
        return "found"


class EdenBusy(_core.RommError):
    pass


def eden_running():
    """True while an Eden process runs (started from ES or not): it writes its whole config
    back when it closes, over any change made meanwhile."""
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open("/proc/%s/comm" % pid) as f:
                if f.read().strip().lower().startswith("eden"):
                    return True
        except OSError:
            continue
    return False


def eden_add_dir(path, folder):
    """Add `folder` to Eden's External Content folders in its qt-config.ini: one line for the
    new entry and the count, every other line left as it is. The file is copied to
    qt-config.ini.romm-o-cera.bak first. Refused while a game runs (Eden would write its own
    copy over it on exit). Nothing happens when it's listed already."""
    path = os.path.realpath(path)             # (a linked qt-config.ini stays a link)
    if _es.es_running_game():
        raise EdenBusy(_i18n.tr("A game is running: try again once it's closed"))
    if eden_running():
        raise EdenBusy(_i18n.tr("Eden is open: close it first, as it saves its settings over this when it closes"))
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        text = f.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    if any(os.path.normpath(d) == os.path.normpath(folder) for d in eden_dirs(path)):
        return False
    span = _ui_span(lines)
    if span is None:
        lines += ["", "[UI]"]
        span = (len(lines), len(lines))
    size_key = _EDEN_KEY + "size"
    at, n = None, 0
    for i in range(*span):
        k, v = _setting(lines[i])
        if k == size_key:
            at, n = i, _count(v)
    # an entry past the size is one Eden doesn't read any more: this one takes its place
    stale = "%s%d\\" % (_EDEN_KEY, n + 1)
    for i in reversed(range(*span)):
        if lines[i].lstrip().startswith(stale):
            del lines[i]
            if at is not None and i < at:
                at -= 1
    entry = "%s%d\\path=%s" % (_EDEN_KEY, n + 1, folder)
    if at is None:
        lines[span[0]:span[0]] = ["%s=%d" % (size_key, n + 1), entry]
    else:
        lines[at] = "%s=%d" % (size_key, n + 1)
        lines.insert(at + 1, entry)
    bak = path + ".romm-o-cera.bak"
    with open(path, "rb") as src, open(bak, "wb") as dst:
        dst.write(src.read())
    tmp = path + ".romm-o-cera.tmp"
    mode = os.stat(path).st_mode & 0o7777
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(nl.join(lines) + nl)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    _core.log("EDEN added external content folder %s to %s (backup %s)" % (folder, path, bak))
    return True
