"""The user's own Switch keys (prod.keys, title.keys), copied from their RomM to where Eden reads them.

None ship with RomM-o-Cera, and none come from anywhere but the user's RomM: the files they put in
its Switch firmware, from a console they own. Eden reads exactly these two names from the keys
folder of its data folder, so a file of the user's there can't have RomM's beside it (as PS3 keys
do): it stays as it is. Only a copy the app wrote, still as it wrote it, follows RomM's."""
import json
import os
import re
import threading

from . import core as _core, bios as _bios, extras as _extras, i18n as _i18n

SWITCH_KEY_FILES = {"prod.keys": 1 << 20, "title.keys": 16 << 20}     # the names Eden reads: the biggest one taken
# where an Eden added by hand keeps its data ($XDG_DATA_HOME/eden), by how its launcher sets that
EDEN_DATA = (("saves", "switch", "eden"), ("system", "configs", "eden"), ("system", ".local", "share", "eden"))
_HEADER_KEY = re.compile(r"header_key[0-9a-f]{64}")
_TITLE_KEY = re.compile(r"[0-9a-f]{32}=[0-9a-f]{32}")
_keys_lock = threading.Lock()


def switch_keys_dir():
    """The folder this box's Eden reads its keys from, None when there's no Eden or it can't be
    told. The add-on links every Eden of its own to bios/switch/keys. An Eden added by hand makes
    "keys" in its data folder when it first starts; of several, the one whose log is newest."""
    if _extras.uses_addon():
        return os.path.join(_core.USERDATA, "bios", "switch", "keys")
    if not _extras._eden_names():
        return None
    found = {}
    for parts in EDEN_DATA:
        d = os.path.join(_core.USERDATA, *parts)
        if os.path.isdir(os.path.join(d, "keys")):
            found.setdefault(os.path.realpath(d), d)       # (one may be a link to another)
    if len(found) < 2:
        return next((os.path.join(d, "keys") for d in found.values()), None)
    logs = []
    for d in found.values():
        try:
            logs.append((os.stat(os.path.join(d, "log", "eden_log.txt")).st_mtime_ns, d))
        except OSError:
            pass
    return os.path.join(max(logs)[1], "keys") if logs else None


def is_switch_keys(name, data):
    """True when data is what Eden reads under that name: "name = hex" lines with the header key
    (no game opens without it) in prod.keys, "rights ID = key" lines in title.keys."""
    lines = ["".join(ln.split()).lower() for ln in data.decode("utf-8", "replace").splitlines()]
    if name == "prod.keys":
        return any(_HEADER_KEY.fullmatch(ln.replace("=", "", 1)) for ln in lines if ln.count("=") == 1)
    return any(_TITLE_KEY.fullmatch(ln) for ln in lines)


def switch_key_files(api, platform_ids):
    """{"prod.keys": RomM's firmware record, "title.keys": …}: those RomM has for its Switch platforms."""
    out = {}
    for pid in platform_ids:
        for fw in api.firmware(pid):
            n = (fw.get("file_name") or "").lower()
            if n in SWITCH_KEY_FILES:
                out.setdefault(n, fw)
    return out


def _keys_record():
    return os.path.join(_core.DATA_DIR, "switch-keys.json")


def _load_keys_record():
    try:
        with open(_keys_record(), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def fetch_switch_keys(api, platform_ids):
    """Copy prod.keys and title.keys from RomM's Switch firmware to Eden's keys folder. Returns
    {"folder": it or None, "romm": [names RomM has], "copied": [written now], "yours": [left alone:
    another file, not the app's, is there], "bad": [not a key file Eden could read]}."""
    with _keys_lock:
        folder = switch_keys_dir()
        files = switch_key_files(api, platform_ids)
        out = {"folder": folder, "romm": sorted(files), "copied": [], "yours": [], "bad": []}
        if not folder or not files:
            return out
        os.makedirs(folder, exist_ok=True)
        rec = _load_keys_record()
        for name, fw in sorted(files.items()):
            dest, md5 = os.path.join(folder, name), (fw.get("md5_hash") or "").lower()
            there = os.path.lexists(dest)
            if there and md5 and os.path.isfile(dest) and _bios.file_md5(dest) == md5:
                continue
            if there and rec.get(dest) != _extras._sig(dest):
                out["yours"].append(name)
                continue
            cap = SWITCH_KEY_FILES[name]
            if (fw.get("file_size_bytes") or 0) > cap:
                out["bad"].append(name)
                continue
            part = os.path.join(folder, ".romm-o-cera-%s.part" % name)
            try:
                api.download_firmware(fw["id"], fw["file_name"], part, cap, _i18n.tr("Key"),
                                      _i18n.tr("%s is too big for a key file; not kept.") % name)
                with open(part, "rb") as f:
                    good = is_switch_keys(name, f.read())
                if not good:
                    out["bad"].append(name)
                    _core.log("switch: %s from RomM isn't a key file Eden reads; not kept" % name)
                    continue
                try:
                    os.chmod(part, 0o600)
                except OSError:                       # a share or disk without permissions
                    pass
                os.replace(part, dest)
            finally:
                if os.path.exists(part):
                    os.remove(part)
            rec[dest] = _extras._sig(dest)
            os.makedirs(_core.DATA_DIR, exist_ok=True)
            _core.atomic_write_json(_keys_record(), rec)
            out["copied"].append(name)
            _core.log("switch: %s copied from RomM to %s" % (name, folder))
        return out
