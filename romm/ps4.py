"""The user's own PS4 system modules (a console's firmware, decrypted and unpacked), from a zip in
their RomM's PS4 firmware to the folder shadPS4 loads them from.

None ship with RomM-o-Cera, and none come from anywhere but the user's RomM. shadPS4 picks the
modules it wants from the folder by name. A folder with modules the app didn't put there is the
user's: it's left whole, as filling it in would mix two firmwares. Only files the app wrote, still
as it wrote them, are ever replaced or removed."""
import json
import os
import re
import shutil
import threading
import zipfile
import zlib

from . import core as _core, bios as _bios, extras as _extras, i18n as _i18n

SHADPS4_BIN = "/usr/bin/shadps4"
PS4_MODULE_EXTS = (".sprx", ".prx")
PS4_MAIN_MODULE = "libscelibcinternal.sprx"       # shadPS4 loads it for every game: its folder is the one to take
PS4_ZIP_MAX = 2 << 30
PS4_UNPACKED_MAX = 4 << 30
_ps4_lock = threading.Lock()


def ps4_modules_dir():
    """The folder this box's shadPS4 loads system modules from, None without shadPS4. Batocera up to
    43 (a folder /usr/bin/shadps4) starts it in configs/shadps4, where it uses "user"; from 44 (one
    program) it gets configs as its data home and uses configs/shadPS4. A folder set in shadPS4's
    own settings goes first."""
    configs = os.path.join(_core.USERDATA, "system", "configs")
    own = None
    if os.path.isdir(SHADPS4_BIN):
        base = os.path.join(configs, "shadps4", "user")
        try:
            with open(os.path.join(base, "config.toml"), encoding="utf-8", errors="replace") as f:
                m = re.search(r"""^\s*sysModulesPath\s*=\s*["']([^"'\n]*)["']""", f.read(), re.M)
            own = m and m.group(1)
        except OSError:
            pass
    elif os.path.isfile(SHADPS4_BIN):
        base = os.path.join(configs, "shadPS4")
        try:
            with open(os.path.join(base, "config.json"), encoding="utf-8") as f:
                own = json.load(f)["General"]["sys_modules_dir"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    else:
        return None
    return own if isinstance(own, str) and os.path.isabs(own) else os.path.join(base, "sys_modules")


def ps4_module_zips(api, platform_ids):
    """The zips in RomM's PS4 firmware, the highest version in the name first."""
    out = [fw for pid in platform_ids for fw in api.firmware(pid)
           if (fw.get("file_name") or "").lower().endswith(".zip")]
    return sorted(out, key=lambda fw: ([int(n) for n in re.findall(r"\d+", fw["file_name"])], fw["file_name"]),
                  reverse=True)


def _ps4_record_path():
    return os.path.join(_core.DATA_DIR, "ps4-modules.json")


def _ps4_record(folder):
    """What the app installed in folder: {"folder", "zip", "md5", "done", "files": {name: signature},
    "was": the same of the install it replaces, until that's done}; {} when nothing."""
    try:
        with open(_ps4_record_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) and got.get("folder") == folder else {}


def _modules_in(folder):
    try:
        return [n for n in os.listdir(folder) if n.lower().endswith(PS4_MODULE_EXTS)]
    except OSError:
        return []


def ps4_modules_state(zips=()):
    """{"folder": where shadPS4 looks (None: no shadPS4), "count": modules there, "state", "zip": the
    one installed, "offer": the zips worth installing}. state: "none", "yours" (put there another
    way: left alone), "ok" (installed by the app), "other" (installed, and RomM has another now)."""
    folder = ps4_modules_dir()
    out = {"folder": folder, "count": 0, "state": "none", "zip": None, "offer": []}
    if folder is None:
        return out
    rec, names = _ps4_record(folder), _modules_in(folder)
    out["count"] = len(names)
    if names and not rec:
        out["state"] = "yours"
    elif names and rec.get("done"):
        out["zip"] = rec.get("zip")
        same = not zips or any((z.get("md5_hash") or "").lower() == rec.get("md5") for z in zips)
        out["state"] = "ok" if same else "other"
    if out["state"] in ("none", "other"):
        out["offer"] = list(zips)
    return out


def _zip_modules(z):
    """The zip's modules: those in the same folder as libSceLibcInternal.sprx. RommError when it
    isn't a firmware's modules, or they're still encrypted."""
    infos = [i for i in z.infolist() if not i.is_dir()]
    top = next((os.path.dirname(i.filename) for i in infos
                if os.path.basename(i.filename).lower() == PS4_MAIN_MODULE), None)
    if top is None:
        raise _core.RommError(_i18n.tr("That zip has no PS4 system modules (libSceLibcInternal.sprx isn't in it)"))
    mods = {os.path.basename(i.filename): i for i in infos
            if os.path.dirname(i.filename) == top and i.filename.lower().endswith(PS4_MODULE_EXTS)}
    if sum(i.file_size for i in mods.values()) > PS4_UNPACKED_MAX:
        raise _core.RommError(_i18n.tr("That zip is too big for PS4 system modules; not installed"))
    for name, i in mods.items():
        with z.open(i) as f:
            if f.read(4) != b"\x7fELF":
                raise _core.RommError(_i18n.tr("%s in that zip isn't decrypted: shadPS4 needs decrypted modules") % name)
    return mods


def install_ps4_modules(api, fw, reserve=0, progress=None):
    """Download one of ps4_module_zips and unpack its modules to shadPS4's folder; nothing there
    changes until every one is downloaded, checked and unpacked. reserve: bytes to leave free.
    progress(stage, done, total): "Downloading" or "Unpacking"; it may sleep (a speed limit).
    Returns how many modules are installed."""
    with _ps4_lock:
        folder = ps4_modules_dir()
        if folder is None:
            raise _core.RommError(_i18n.tr("shadPS4 isn't on this box"))
        if ps4_modules_state()["state"] == "yours":
            raise _core.RommError(_i18n.tr("PS4 system modules put there another way are in shadPS4's folder: left as they are"))
        size = fw.get("file_size_bytes") or 0
        short = size * 2 + reserve - _core.free_bytes(_core.USERDATA)    # the zip and what's in it, for a while
        if size and short > 0:
            raise _core.RommError(_i18n.tr("Not enough space for the PS4 system modules: free %s more") % _core.human_size(short))
        work = os.path.join(_core.tmp_dir(), "ps4-modules")
        shutil.rmtree(work, ignore_errors=True)                          # one that was cut off
        os.makedirs(work)
        try:
            return _install_ps4(api, fw, folder, work, size, reserve, progress or (lambda *a: None))
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error):
            raise _core.RommError(_i18n.tr("%s is damaged or can't be unpacked; nothing was installed")
                                  % fw["file_name"]) from None
        except OSError as e:
            raise _core.RommError(_i18n.tr("PS4 system modules not installed: %s") % (e.strerror or e.__class__.__name__)) from None
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _install_ps4(api, fw, folder, work, size, reserve, progress):
    part, stage = os.path.join(work, "modules.zip"), os.path.join(work, "unpacked")
    api.download_firmware(fw["id"], fw["file_name"], part, PS4_ZIP_MAX, "PS4 system modules",
                          _i18n.tr("%s is too big for PS4 system modules; not installed.") % fw["file_name"],
                          tick=lambda n: progress(_i18n.N_("Downloading"), n, size))
    md5 = _bios.file_md5(part)
    if fw.get("md5_hash") and fw["md5_hash"].lower() != md5:
        raise _core.RommError(_i18n.tr("%s didn't arrive as RomM has it: try again") % fw["file_name"])
    os.mkdir(stage)
    files = {}
    with zipfile.ZipFile(part) as z:
        mods = _zip_modules(z)
        total, done = sum(i.file_size for i in mods.values()), 0
        if total + reserve > _core.free_bytes(_core.USERDATA):
            raise _core.RommError(_i18n.tr("Not enough space to unpack the PS4 system modules (%s)") % _core.human_size(total))
        for name, info in mods.items():
            p = os.path.join(stage, name)
            with z.open(info) as src, open(p, "wb") as dst:              # (reading to the end checks its CRC)
                shutil.copyfileobj(src, dst, 1 << 20)
            _core.sync_file(p)
            files[name] = _extras._sig(p)                                # a rename keeps it
            done += info.file_size
            progress(_i18n.N_("Unpacking"), done, total)
    os.makedirs(folder, exist_ok=True)
    old = _ps4_record(folder)
    was = {}                                                             # name: every signature the app gave it
    for had in (old.get("was") or {}, {n: [s] for n, s in (old.get("files") or {}).items()}):
        for n, sigs in had.items():
            was.setdefault(n, []).extend(sigs)
    rec = {"folder": folder, "zip": fw["file_name"], "md5": md5, "done": False, "files": files, "was": was}
    _core.atomic_write_json(_ps4_record_path(), rec)                     # first: a cut-off move is still the app's

    def ours(n):
        return _extras._sig(os.path.join(folder, n)) in was.get(n, [])
    for n in files:
        if not os.path.lexists(os.path.join(folder, n)) or ours(n):
            os.replace(os.path.join(stage, n), os.path.join(folder, n))
    for n in was:                                                        # the other firmware's that this one hasn't
        if n not in files and os.path.lexists(os.path.join(folder, n)) and ours(n):
            os.remove(os.path.join(folder, n))
    _core.atomic_write_json(_ps4_record_path(), dict(rec, done=True, was={}))
    _core.log("ps4: %d system modules from RomM's %s installed to %s" % (len(files), fw["file_name"], folder))
    return len(files)
