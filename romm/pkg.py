"""PS4 packages (.pkg): what a package is, from its header, which update and add-ons go with a game,
and Check games' look at the game folder one becomes. Batocera's shadPS4 plays a game's unpacked
files, never the package. 43.1's launcher starts the eboot.bin beside the .ps4 that EmulationStation
lists (44's takes that too, and a folder named "Name.ps4", which 43.1 lists and can't start). So a
game becomes the folder "Name.ps4game" with its files and an empty "Name.ps4". Its update is merged
into it (43.1 loads no separate one); its add-ons go to roms/ps4/DLC/<title ID>/<label>, where both
launchers have shadPS4 look. Unpacking is Orbis's job (romm/tools.py: a separate
open-source project, downloaded from its own GitHub page when its switch is turned on; neither it
nor any key comes with RomM-o-Cera). rb_chd.convert_ps4pkg runs it.

Orbis opens homebrew and dumps made as "fake" packages. One from the PlayStation Store is locked
to its console: nothing here can open it, and only trying tells."""
import ctypes
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import threading
import time

from . import core as _core, i18n as _i18n

PKG_SYSTEMS = {"ps4"}
PKG_MAGIC = b"\x7fCNT"
PKG_HEADER = 0x440
PKG_FOLDER = ".ps4game"                  # a game folder the app unpacked, with an empty "Name.ps4" in it
PKG_LAUNCHER = ".ps4"
PKG_DLC_FOLDER = "DLC"                   # roms/ps4/DLC: both launchers set it as shadPS4's add-on folder at every start
PKG_GAME, PKG_DLC, PKG_DELTA = (0x01, 0x1A), (0x02, 0x1B, 0x03, 0x1C), (0x04, 0x05, 0x1E)     # content types
PKG_NO_DATA = (0x03, 0x1C)               # an add-on that only unlocks something in the game
PKG_UPDATE_FLAGS = 0x00100000 | 0x20000000 | 0x40000000      # a game's first update, or a later one
PKG_EBOOT, PKG_SFO = "eboot.bin", "sce_sys/param.sfo"        # what shadPS4 starts and names a game by


class PkgError(Exception):
    """A package that can't become a game folder, and why."""


class PkgSeveral(PkgError):
    """A folder with more than one game's package."""


def _psf(b):
    """{key: text} of a param.sfo's bytes."""
    out = {}
    if b[:4] != b"\0PSF":
        return out
    keys, data, n = struct.unpack_from("<III", b, 8)
    for k in range(n):
        ko, fmt, used, _, do = struct.unpack_from("<HHIII", b, 20 + 16 * k)
        if fmt in (0x0204, 0x0004):
            name = b[keys + ko:b.index(b"\0", keys + ko)].decode("ascii", "replace")
            out[name] = b[data + do:data + do + used].rstrip(b"\0").decode("utf-8", "replace")
    return out


def _sfo(f, h):
    """{key: text} of the package's PARAM.SFO (never encrypted), {} when it can't be read."""
    try:
        count, = struct.unpack_from(">I", h, 0x10)
        at, = struct.unpack_from(">I", h, 0x18)
        f.seek(at)
        table = f.read(32 * min(count, 4096))
        for i in range(0, len(table) - 31, 32):
            eid, _, _, _, off, size = struct.unpack_from(">6I", table, i)
            if eid != 0x1000 or size > 1 << 20:
                continue
            f.seek(off)
            return _psf(f.read(size))
    except (OSError, struct.error, ValueError):
        pass
    return {}


def pkg_info(path):
    """A package's header: {"kind": "game" | "update" | "dlc", "title_id", "size": the whole
    package's, per its header; "content_id", "label": its last part, "version": APP_VER as a
    number (1.09: 109), 0 when it has none, "delta": an update that only holds what changed in
    each file, "data": False for an add-on that has none}. PkgError for anything else."""
    try:
        with open(path, "rb") as f:
            h = f.read(PKG_HEADER)
            sfo = _sfo(f, h) if h[:4] == PKG_MAGIC and len(h) == PKG_HEADER else {}
    except OSError as e:
        raise PkgError(_i18n.tr("can't read it (%s)") % (e.strerror or e)) from None
    if h[:4] == b"\x7fPKG":
        raise PkgError(_i18n.tr("it's a PS3, PSP or PS Vita package, not a PS4 one"))
    if h[:4] != PKG_MAGIC:
        raise PkgError(_i18n.tr("it isn't a PS4 package"))
    if len(h) < PKG_HEADER:
        raise PkgError(_i18n.tr("it's cut short: download it again, or replace RomM's copy"))
    kind, flags = struct.unpack_from(">II", h, 0x74)
    size, = struct.unpack_from(">Q", h, 0x430)
    cid = h[0x40:0x64].decode("ascii", "replace")
    m = re.match(r"[A-Z]{2}\d{4}-([A-Z0-9]{9})_", cid)
    v = re.fullmatch(r"(\d\d)\.(\d\d)", sfo.get("APP_VER", ""))
    return {"kind": "dlc" if kind in PKG_DLC else
            "update" if kind in PKG_DELTA or flags & PKG_UPDATE_FLAGS else "game",
            "title_id": m.group(1) if m else "", "size": size, "content_id": cid if m else "",
            "label": cid[20:] if m and re.fullmatch(r"[A-Z0-9]{16}", cid[20:]) else "",
            "version": int(v.group(1) + v.group(2)) if v else 0, "delta": kind in PKG_DELTA, "data": kind not in PKG_NO_DATA}


PS3_PKG_MAGIC = b"\x7fPKG"
PS3_PKG_FOLDERS = 4096                   # metadata entries looked through for one naming a folder (a package has a dozen)
_PS3_TITLE = re.compile(r"[A-Z0-9]{9}")
_PS3_FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def ps3_pkg_folders(path):
    """Where a PS3 package says it goes in RPCS3's game/, as RPCS3 reads it (Crypto/unpkg.cpp): the
    nine characters at 55 in its header (its title id, inside the content id at 0x30), and the folder
    its metadata names instead when it has an "install directory" entry (0xA: 8 bytes, then the name).
    Returns the ones that aren't plain names (a title id: A-Z and 0-9, nine of them; a named folder:
    letters, digits, - and _): [] for a package to hand to RPCS3. None for a file that isn't a PS3
    package (RPCS3 turns that away itself). OSError when it can't be read."""
    with open(path, "rb") as f:
        h = f.read(0x80)
        if h[:4] != PS3_PKG_MAGIC:
            return None
        title = h[55:64].decode("latin-1")
        odd = [] if _PS3_TITLE.fullmatch(title) else [title]
        if len(h) < 16:
            return odd or [""]
        at, count = struct.unpack_from(">II", h, 8)
        if count > PS3_PKG_FOLDERS:
            return odd + ["%d" % count]
        f.seek(at)
        for _ in range(count):
            head = f.read(8)
            if len(head) < 8:
                break
            kind, size = struct.unpack(">II", head)
            if kind == 0xA and size > 8:
                name = f.read(size)[8:].split(b"\0")[0].decode("latin-1")
                if not _PS3_FOLDER.fullmatch(name):
                    odd.append(name)
            else:
                f.seek(size, 1)
    return odd


def pkg_check(path):
    """pkg_info of a package that can become a game folder (as far as its header says: one locked
    to its console looks the same); PkgError, saying why, for any other."""
    info = pkg_info(path)
    if info["kind"] == "update":
        raise PkgError(_i18n.tr("it's a game's update: the game's own package isn't with it, and it needs that"))
    if info["kind"] == "dlc":
        raise PkgError(_i18n.tr("it's a game's add-on (DLC): the game's own package isn't with it, and it needs that"))
    have = os.path.getsize(path)
    if have < info["size"]:
        raise PkgError(_i18n.tr("it's cut short (%(have)s of %(size)s): download it again, or replace RomM's copy") % {"have": _core.human_size(have), "size": _core.human_size(info["size"])})
    return info


def packages(paths):
    """The .pkg files among paths, and in the folders among them, sorted."""
    out = []
    for p in paths:
        if os.path.isfile(p):
            out += [p] if p.lower().endswith(".pkg") else []
        else:
            out += [os.path.join(dp, n) for dp, _, fns in os.walk(p) for n in fns
                    if n.lower().endswith(".pkg") and not n.startswith(".")]
    return sorted(dict.fromkeys(out))


def game_package(paths):
    """The one package among paths that's a game (its updates and add-ons can lie beside it), or
    PkgError saying why none can be unpacked; None when there's no package at all."""
    found = packages(paths)
    if not found:
        return None
    good, why = [], None
    for p in found:
        try:
            pkg_check(p)
            good.append(p)
        except PkgError as e:
            why = why or e
    if len(good) > 1:
        raise PkgSeveral(_i18n.trn("%d games' packages came in one folder: use Compress games to unpack each",
                                   "%d games' packages came in one folder: use Compress games to unpack each",
                                   len(good)) % len(good))
    if not good:
        raise why
    return good[0]


def _near(src):
    """The packages that can belong to the game package src: all under its folder, or only the
    ones beside it when it lies straight in roms/ps4 among other games."""
    d = os.path.dirname(src)
    if os.path.normpath(os.path.dirname(os.path.normpath(d))) != os.path.normpath(_core.ROMS_ROOT):
        return packages([d])
    return packages([os.path.join(d, n) for n in os.listdir(d) if n.lower().endswith(".pkg")])


def pkg_parts(src):
    """What goes with the game package src: ([its updates, best first], [its add-ons]). An update is
    the game's by its whole content ID, an add-on by its title ID. Best: the newest; of several the
    same age, one in a folder called update (RomM's) before any other (a modded copy kept in extras)."""
    game, ups, dlc = pkg_info(src), [], {}
    for p in _near(src):
        try:
            i = pkg_info(p)
        except PkgError:
            continue
        if not i["title_id"] or i["title_id"] != game["title_id"]:
            continue
        if i["kind"] == "update" and i["content_id"] == game["content_id"]:
            ups.append((-i["version"], os.path.basename(os.path.dirname(p)).lower() not in ("update", "updates"), p))
        elif i["kind"] == "dlc" and i["label"]:
            dlc.setdefault(i["label"], p)
    return [u[-1] for u in sorted(ups)], [dlc[k] for k in sorted(dlc)]


def pkg_with_game(path):
    """path is an update or add-on whose game's package is here too: it goes with that."""
    top, d = os.path.normpath(_core.ROMS_ROOT), os.path.normpath(os.path.dirname(path))
    while d.startswith(top + os.sep):
        for p in packages([os.path.join(d, n) for n in os.listdir(d) if n.lower().endswith(".pkg")]):
            try:
                if p != path and pkg_info(p)["kind"] == "game" and any(path in x for x in pkg_parts(p)):
                    return True
            except (PkgError, OSError):
                pass
        d = os.path.dirname(d)
    return False


_VER = re.compile(r"(?:^|[^\w.])v?(\d{1,2})\.(\d\d)(?!\.?\d)|-A(\d\d)(\d\d)-V\d{4}", re.I)


def romm_pkg_extras(files):
    """Of a PS4 game's files in RomM, the packages to fetch with it: every add-on, and the newest
    update (each holds the ones before it), or all of them when their names don't say which."""
    def of(cat):
        return [f for f in files if str(f.get("category")).lower() == cat and (f.get("file_name") or "").lower().endswith(".pkg")]
    ups, vers = of("update"), []
    for f in ups:
        m = _VER.search(f["file_name"])
        vers.append(int((m.group(1) or m.group(3)) + (m.group(2) or m.group(4))) if m else None)
    if ups and None not in vers:
        ups = [f for f, v in zip(ups, vers) if v == max(vers)]
    return ups + of("dlc")


def pkg_launcher(folder):
    """The empty "Name.ps4" EmulationStation lists a game folder by ("Name.ps4game/Name.ps4")."""
    name = os.path.basename(os.path.normpath(folder))
    return os.path.join(folder, name[:-len(PKG_FOLDER)] + PKG_LAUNCHER)


def pkg_folder_of(path):
    """The game folder an EmulationStation entry ("Name.ps4game/Name.ps4") stands for, or path itself."""
    d = os.path.dirname(os.path.normpath(path))
    return d if d.lower().endswith(PKG_FOLDER) and os.path.normpath(path) == pkg_launcher(d) else path


def pkg_dlc_of(folder):
    """The add-ons in roms/ps4/DLC that are for the game unpacked in folder, whoever put them there."""
    try:
        with open(os.path.join(folder, *PKG_SFO.split("/")), "rb") as f:
            title = _psf(f.read(1 << 20)).get("TITLE_ID") or ""
        if not re.match(r"^[A-Z0-9]{9}$", title):
            return []
        d = os.path.dirname(pkg_dlc_dir(title, "x"))
        return [os.path.join(d, n) for n in sorted(os.listdir(d))]
    except (OSError, struct.error, ValueError):
        return []


def pkg_dlc_dir(title_id, label):
    """Where shadPS4 looks for an add-on."""
    return os.path.join(_core.ROMS_ROOT, "ps4", PKG_DLC_FOLDER, title_id, label)


def is_dlc_folder(path, system):
    """roms/ps4/DLC itself: add-ons, never a game."""
    return system in PKG_SYSTEMS and os.path.normpath(path) == os.path.normpath(
        os.path.join(_core.ROMS_ROOT, system, PKG_DLC_FOLDER))


def is_pkg_dlc(path):
    """path is one add-on's folder there."""
    rel = os.path.relpath(os.path.normpath(path), os.path.join(_core.ROMS_ROOT, "ps4", PKG_DLC_FOLDER)).split(os.sep)
    return len(rel) == 2 and ".." not in rel


# -------------------------------------- one add-on on its own (a game kept as .zar: romm/extras.py)
# The same rules as the worker's for a package's add-ons (rb_chd: _orbis_left_out, _unpacked_bad), which
# workers can't take from here until the release after this one (# next release: rb_chd may use these).
PKG_LICENCES = {"sce_sys/license.info", "sce_sys/license.dat"}     # the store's lock: shadPS4 never reads it
_DLC_SKIPPED = re.compile(r"(?m)^warning: skipped (.+?): ")
DLC_TIMEOUT = 4 * 3600                   # one Orbis step (a 7 GB add-on unpacks in minutes on a slow drive)


def _dlc_die_with_parent():
    """In Orbis, before it starts: the kernel stops it if the app goes (even killed), so it never
    runs on unseen, or twice into the same folder."""
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, 9)     # PR_SET_PDEATHSIG, SIGKILL
    except (OSError, AttributeError):
        pass


def _dlc_orbis(exe, *args, stop=None, paused=None):
    """(exit code, all Orbis printed), at the lowest priority. stop() is called every second and
    raises to end it (Orbis is killed, its exception goes on); while paused() is true (a game
    started, asked every few seconds) Orbis is stopped (SIGSTOP) and continued after."""
    try:
        p = subprocess.Popen(["nice", "-n", "19", exe] + list(args), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, preexec_fn=_dlc_die_with_parent)
    except OSError as e:
        raise PkgError(_i18n.tr("Orbis couldn't be started (%s)") % (e.strerror or e)) from None
    chunks, held = [], False
    reader = threading.Thread(target=lambda: chunks.append(p.stdout.read()), daemon=True)
    reader.start()
    try:
        until, tick = time.monotonic() + DLC_TIMEOUT, 0
        while p.poll() is None:
            if time.monotonic() > until:
                raise PkgError(_i18n.tr("Orbis took too long (a slow or failing drive?)"))
            if stop:
                stop()
            if paused and tick % 5 == 0:
                want = bool(paused())
                if want != held:
                    p.send_signal(signal.SIGSTOP if want else signal.SIGCONT)
                    held = want
            if held:
                until += 1                       # (time stopped for a game doesn't count)
            tick += 1
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        reader.join(timeout=5)
    return p.returncode, b"".join(chunks).decode("utf-8", "replace")


def _dlc_left_out(rc, out):
    """Why Orbis's answer isn't good enough, "" when all it left out is the store's lock (exit 3)."""
    if rc not in (0, 3):
        said = [ln[7:] for ln in out.splitlines() if ln.startswith("error: ")]
        return (_i18n.tr("Orbis couldn't read it: %s") % said[-1][:200] if said else
                _i18n.tr("Orbis couldn't read it: exit %d") % rc)
    lost = [p for p in _DLC_SKIPPED.findall(out) if p not in PKG_LICENCES]
    return _i18n.trn("%(count)d of its files are locked (%(files)s)", "%(count)d of its files are locked (%(files)s)", len(lost)) % {
        "count": len(lost), "files": ", ".join(lost[:3])} if lost else ""


def _dlc_files(folder):
    return {os.path.relpath(os.path.join(dp, n), folder).replace(os.sep, "/"): os.path.join(dp, n)
            for dp, _, fns in os.walk(folder) for n in fns}


def dlc_target(src):
    """(the folder the add-on package src unpacks to, its pkg_info); PkgError for one that can't."""
    info = pkg_info(src)
    if info["kind"] != "dlc" or not info["title_id"] or not info["label"]:
        raise PkgError(_i18n.tr("it isn't a game's add-on (DLC)"))
    return pkg_dlc_dir(info["title_id"], info["label"]), info


def dlc_work(to):
    """Where an add-on is put together before it takes the name to: a dot folder beside it."""
    return os.path.join(os.path.dirname(to), "." + os.path.basename(to) + ".part")


def unpack_dlc(exe, src, mine=(), before=None, stop=None, paused=None):
    """Unpack the add-on package src where shadPS4 looks (pkg_dlc_dir), checked first (every checksum
    it holds) and after (each file whole, by Orbis's own list). It's put together beside, as a dot
    folder (dlc_work), and only takes its name once whole. A folder already there is replaced only
    when it's in mine (the app's); anyone else's stays. before(to) is called once that's settled and
    before anything is written (the caller records it). stop, paused: as _dlc_orbis takes them.
    Returns (its folder, [its files]); PkgError says why not."""
    to, info = dlc_target(src)
    have = os.path.getsize(src)
    if have < info["size"]:
        raise PkgError(_i18n.tr("it's cut short (%(have)s of %(size)s)") % {"have": _core.human_size(have), "size": _core.human_size(info["size"])})
    if os.path.lexists(to) and os.path.normpath(to) not in {os.path.normpath(m) for m in mine}:
        raise PkgError(_i18n.tr("shadPS4 has that add-on already (%s)") % os.path.relpath(to, _core.ROMS_ROOT))
    want = {}
    if info["data"]:                     # one that only unlocks something holds nothing but what describes it
        rc, out = _dlc_orbis(exe, "list", "-q", "--json", src, stop=stop, paused=paused)
        if rc != 0:
            raise PkgError(_dlc_left_out(rc, out) or _i18n.tr("Orbis can't list its files"))
        try:
            listed = json.JSONDecoder().raw_decode(out[out.index("{"):])[0]     # (its warnings may follow)
            want = {i["path"]: i["size"] for i in listed["items"] if i["kind"] == "file"}
        except (ValueError, KeyError, TypeError):
            raise PkgError(_i18n.tr("Orbis's file list couldn't be read")) from None
        why = _dlc_left_out(*_dlc_orbis(exe, "verify", "--integrity", "-q", src, stop=stop, paused=paused))
        if why:
            raise PkgError(why)
    work = dlc_work(to)
    if before:
        before(to)                                   # recorded before anything's written (a power cut)
    shutil.rmtree(work, ignore_errors=True)          # half of one from an interrupted run
    os.makedirs(os.path.dirname(work), exist_ok=True)
    try:
        why = _dlc_left_out(*_dlc_orbis(exe, "extract", "-q", *([] if info["data"] else ["--metadata-only"]), src, "-o", work,
                                        stop=stop, paused=paused))
        got = _dlc_files(work) if os.path.isdir(work) else {}
        bad = [r for r in want if r not in PKG_LICENCES and (r not in got or os.path.getsize(got[r]) != want[r])]
        if not why and PKG_SFO not in got:
            bad.insert(0, PKG_SFO)                       # (shadPS4 knows an add-on by its param.sfo)
        if why or bad:
            raise PkgError(why or _i18n.tr("it didn't unpack whole (%s)") % bad[0])
        for p in got.values():
            _core.sync_file(p)                           # on disk before it takes its name (a power cut)
        if os.path.lexists(to):
            shutil.rmtree(to)                            # the app's own, from before (mine)
        os.replace(work, to)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return to, sorted(_dlc_files(to).values())


def pkg_folder_check(path, full=False, stop=None):
    """Check games on a game folder: None if it looks whole, else (problem, severity).
    Always: what shadPS4 starts and names the game by. full: every file read to its end; stop() is
    called between blocks (it raises to end the check). An empty .ps4 file beside a game folder
    (Batocera's other layout) has nothing to check."""
    if not os.path.isdir(path):
        return None
    for rel, magics in ((PKG_EBOOT, (b"\x7fELF", b"\x4f\x15\x3d\x1d")), (PKG_SFO, (b"\0PSF",))):
        try:
            with open(os.path.join(path, *rel.split("/")), "rb") as f:
                head = f.read(4)
        except FileNotFoundError:
            return _i18n.tr("Missing file: %s") % rel, "damaged"
        if head not in magics:
            return _i18n.tr("Damaged file: %s") % rel, "damaged"
    if path.lower().endswith(PKG_FOLDER) and not os.path.lexists(pkg_launcher(path)):
        return _i18n.tr("Missing file: %s (EmulationStation can't list the game without it)") % os.path.basename(pkg_launcher(path)), "damaged"
    if full:
        def unreadable(e):
            raise e
        for dp, dns, fns in os.walk(path, onerror=unreadable):
            dns.sort()
            for fn in sorted(fns):
                p = os.path.join(dp, fn)
                with open(p, "rb") as f:
                    want, got = os.fstat(f.fileno()).st_size, 0
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        got += len(chunk)
                        if stop:
                            stop()
                if got != want:
                    return _i18n.tr("Can't read %s to its end") % os.path.relpath(p, path), "damaged"
    return None
