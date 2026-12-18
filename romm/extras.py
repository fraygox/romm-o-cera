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
its header gives, and deleted: the files it unpacked to are what's recorded."""
import json
import os
import re
import shutil
import threading

from . import core as _core, es as _es, pkg as _pkg, switch as _switch, stfs as _stfs, i18n as _i18n

EXTRAS_SYSTEMS = {"switch", "ps4", "xbox360"}
X360_SYSTEMS = {"xbox360"}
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


def extras_home(system=None):
    """Where updates and DLC go on this box: for a PS4 or Xbox 360 game (system), the app's folder of
    packages; else the Switch add-on's folder when it's in use, else the app's own."""
    if system in _pkg.PKG_SYSTEMS:
        return ps4_root()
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
    for home in (extras_root(), addon_root(), ps4_root(), x360_root()):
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
    return next((r for r in [extras_root()] + [os.path.join(addon_root(), c) for c in EXTRAS_CATEGORIES]
                 + [ps4_root(), ps4_dlc_root(), x360_root(), x360_content_root()] if _core._inside(p, r)), None)


def _version(name):
    m = _VERSION_RE.search(name or "")
    return int(m.group(1)) if m else -1


def romm_extra_files(rom, system):
    """The update and DLC files RomM lists for a game (its detail record), [] for another
    system. Only the newest update ([vNNNN] in its name; Eden turns on one at a time), then
    every DLC by name (Xbox 360 too). PS4: a .zar game's add-on packages only (its update is in it already)."""
    if system not in EXTRAS_SYSTEMS:
        return []
    files = [dict(f, category=str(f.get("category")).lower()) for f in rom.get("files") or []
             if str(f.get("category")).lower() in EXTRAS_CATEGORIES and f.get("id") and f.get("file_name")]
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


# Systems whose update and DLC in RomM are only shown, never fetched: Wii U's install into Cemu's
# own storage (saves/wiiu: usr/title/0005000e and 0005000c), decrypted; Cemu does that itself.
# 3DS ones are .cia files Azahar installs into its own SD card (saves/3ds/azahar-emu/sdmc). PS3 ones
# are .pkg files RPCS3 installs into its dev_hdd0 (saves/ps3/rpcs3/dev_hdd0 on Batocera 44).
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
    up = any(f.get("category") == "update" for f in files)
    n = sum(1 for f in files if f.get("category") == "dlc")
    if up and n:
        return _i18n.trn("Update and {:,} DLC", "Update and {:,} DLC", n).format(n)
    if up:
        return _i18n.tr("Update")
    return _i18n.trn("{:,} DLC", "{:,} DLC", n).format(n) if n else ""


def extras_bytes(files):
    return sum(f.get("file_size_bytes") or 0 for f in files)


def extras_dest(rom, f, home=None):
    """Where one of RomM's update/DLC files goes: its game's folder (extras_folder)/<name>."""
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


def record_extras(rom, paths):
    """Note the files this download wrote for the game (added to what it had)."""
    with _lock:
        got = _load()
        rec = got.get(str(rom["id"])) or {}
        files = dict(rec.get("files") or {})
        for p in paths:
            try:
                files[os.path.normpath(p)] = _sig(p)
            except OSError:
                pass
        got[str(rom["id"])] = dict(rec, name=rom.get("name"), files=files)     # (a PS4 one's "unpacked" stays)
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)


def _still_ours(p, sig):
    try:
        return _sig(p) == sig and _root_of(p) is not None
    except OSError:
        return False


def extras_here(rom):
    """The game's update and DLC files the app wrote that are still as it wrote them."""
    rec = _load().get(str(rom["id"])) or {}
    return sorted(p for p, sig in (rec.get("files") or {}).items() if _still_ours(p, sig))


def extras_have(rom, dest, here=None):
    """dest (extras_dest) is here as the app wrote it, or (a PS4 add-on) what it was unpacked to is:
    its param.sfo, which shadPS4 knows it by, still as the app wrote it. A PS4 package still waiting
    to be unpacked isn't (shadPS4 can't use it yet: Get its update and DLC unpacks it)."""
    here = {os.path.normpath(p) for p in extras_here(rom)} if here is None else here
    if os.path.normpath(dest) in here and not _core._inside(dest, ps4_root()) and not _core._inside(dest, x360_root()):
        return True
    to = ((_load().get(str(rom["id"])) or {}).get("unpacked") or {}).get(os.path.normpath(dest))
    if to and _core._inside(to, x360_content_root()):       # an Xbox 360 one: any file it unpacked to
        return any(_core._inside(p, to) for p in here)
    return bool(to) and os.path.normpath(os.path.join(to, *_pkg.PKG_SFO.split("/"))) in here


def extras_on_box(rom, files, system=None):
    """True when every file of `files` (romm_extra_files for system) is here as the app wrote it."""
    here, home = {os.path.normpath(p) for p in extras_here(rom)}, extras_home(system)
    return bool(files) and all(extras_have(rom, extras_dest(rom, f, home), here) for f in files)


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
    return all(p in files and _still_ours(p, files[p]) for p in there)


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


def remove_extras(rom):
    """Delete the game's update and DLC the app wrote (never a file put there since, never
    outside the folders of _root_of), then its emptied folders. Returns bytes freed."""
    rid = str(rom["id"])
    with _lock:
        got = _load()
        rec = got.get(rid)
        if not rec:
            return 0
        freed, left = 0, {}
        for p, sig in (rec.get("files") or {}).items():
            tmp = _switch.rewrite_temp(p)         # a rewrite the box went off during
            if _root_of(p) and os.path.isfile(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if not _still_ours(p, sig):
                continue                          # gone, or another file now: not the app's
            try:
                size = os.path.getsize(p)
                os.remove(p)
                freed += size
            except OSError as e:
                _core.log("extras %s: %s" % (p, e))
                left[p] = sig
        unpacked = rec.get("unpacked") or {}
        for to in set(unpacked.values()):         # a PS4 or Xbox 360 add-on's half-made folder (a power cut while unpacking)
            work = to + ".unpacking" if _core._inside(to, x360_content_root()) else _pkg.dlc_work(to)
            if _root_of(work) and os.path.isdir(work) and not os.path.islink(work):
                shutil.rmtree(work, ignore_errors=True)
        for d in {os.path.dirname(p) for p in rec.get("files") or {}} | set(unpacked.values()):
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
        _core.atomic_write_json(_store_path(), got)
    _core.log("EXTRAS removed %s (%s)" % (rec.get("name"), _core.human_size(freed)))
    return freed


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
