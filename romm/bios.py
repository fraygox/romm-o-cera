"""BIOS / firmware: what ES needs, what's missing, fetching it from RomM."""
import json
import os
import time

from . import core as _core, api as _api, i18n as _i18n


# ----------------------------------------------------------- BIOS

# Batocera's BIOS list (batocera-systems) is keyed by system name; a few of
# our roms folders use a different key there.
BIOS_ALIASES = {"megacd": ["segacd"], "pcenginecd": ["pcengine"], "fbneo": ["neogeo"],
                "msx1": ["msx"]}
_BIOS_DB = None
_MD5 = {}


def bios_requirements():
    """{system: {"biosFiles": [{"md5", "file"}...]}} from Batocera's own list
    (empty off-box)."""
    global _BIOS_DB
    if _BIOS_DB is None:
        try:
            import runpy
            _BIOS_DB = runpy.run_path(_core.BIOS_DB, run_name="romm_browser_bios").get("systems", {})
        except Exception:
            _BIOS_DB = {}
    return _BIOS_DB


def file_md5(path):
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime)
    if key not in _MD5:
        import hashlib
        h = hashlib.md5()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        _MD5[key] = h.hexdigest()
    return _MD5[key]


def _md5s(b):
    """The checksums Batocera accepts for one BIOS entry, lower-case. Its list gives one as a
    string, and from Batocera 44 a list of them where several dumps of a file are good; an older
    list may add "altmd5" for a second one."""
    out = []
    for v in (b.get("md5"), b.get("altmd5")):
        out += [m.lower() for m in ([v] if isinstance(v, str) else v or []) if isinstance(m, str) and m]
    return out


def _accepted(m):
    """Every checksum that is right for one missing_bios() entry."""
    return m.get("md5s") or [m["md5"]]


def zip_ok(path, members):
    """Batocera's own test of a BIOS zip: every file it lists inside the zip is there under
    that exact name and, when the list gives checksums, matches one (no checksum: just there)."""
    key = (path, os.stat(path).st_size, os.stat(path).st_mtime, tuple(sorted((n, tuple(h)) for n, h in members.items())))
    if key not in _MD5:
        import hashlib
        import zipfile
        ok = True
        try:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                for name, want in members.items():
                    if name not in names:
                        ok = False
                    elif want:
                        h = hashlib.md5()
                        with z.open(name) as f:
                            for blk in iter(lambda: f.read(1 << 20), b""):
                                h.update(blk)
                        ok = h.hexdigest() in want
                    if not ok:
                        break
        except (OSError, ValueError, EOFError, zipfile.BadZipFile, NotImplementedError, RuntimeError):
            ok = False
        _MD5[key] = ok
    return _MD5[key]


def _entries(system):
    """What Batocera lists for this system, one per file: {"file", "md5s", "members"}. A zip's
    "members" is {name inside: accepted checksums} (an entry with "zippedFile"); a plain file's
    is None. Several lines of one zip become one entry."""
    out = {}
    db = bios_requirements()
    for key in [system] + BIOS_ALIASES.get(system, []):
        for b in (db.get(key) or {}).get("biosFiles", []):
            f, md5s, zipped = b.get("file"), _md5s(b), b.get("zippedFile")
            if not f or (not zipped and not md5s):
                continue
            e = out.setdefault(f, {"file": f, "md5s": [] if zipped else md5s, "members": {} if zipped else None})
            if zipped and e["members"] is not None:
                e["members"].setdefault(zipped, md5s)
    return list(out.values())


def missing_bios(system):
    """BIOS files Batocera lists for this system that are absent or have the
    wrong checksum. (Some systems list alternatives — any one works.) Each entry has
    "md5s", every checksum accepted for the file, and "md5", the first of them. A BIOS zip
    is judged as Batocera does, by the files inside it: its entry has "members" ({name: md5s})
    and no checksum of its own."""
    out = []
    for e in _entries(system):
        path = os.path.join(_core.USERDATA, e["file"])
        try:
            if os.path.isfile(path) and (zip_ok(path, e["members"]) if e["members"] is not None
                                         else file_md5(path) in e["md5s"]):
                continue
        except OSError:
            pass
        out.append({"path": path, "md5": (e["md5s"] or [""])[0], "md5s": e["md5s"], "file": e["file"],
                    "members": e["members"]})
    return out


def _firmware_for(m, fws):
    """The RomM firmware that would satisfy a missing entry, else None: a plain file by checksum,
    a zip by its name (what is inside is checked once it is downloaded)."""
    if m.get("members") is not None:
        name = os.path.basename(m["file"]).lower()
        return next((fw for fw in fws if (fw.get("file_name") or "").lower() == name), None)
    by_md5 = {}
    for fw in fws:
        if fw.get("md5_hash"):
            by_md5.setdefault(fw["md5_hash"].lower(), fw)
    return next((by_md5[h] for h in _accepted(m) if h in by_md5), None)


def bios_offer(api, system, platform_id):
    """[(missing entry, RomM firmware)] that RomM can supply (by MD5; a zip by name)."""
    missing = missing_bios(system)
    if not missing or not platform_id:
        return []
    fws = api.firmware(platform_id)
    return [(m, fw) for m in missing for fw in [_firmware_for(m, fws)] if fw]


def bios_fetched():
    """{"bios/x.bin": {"when", "from", "system"}} — what RomM Browser fetched."""
    try:
        with open(os.path.join(_core.DATA_DIR, "bios-fetched.json")) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _record_bios(entries):
    data = bios_fetched()
    data.update(entries)
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(os.path.join(_core.DATA_DIR, "bios-fetched.json"), data, indent=1)


def bios_all_missing(system):
    """The BIOS files Batocera lists for this system when not one of them is here (as names:
    "bios/x.bin"), else []. Some systems list alternatives (a file per region: any one works),
    so only "none at all" says a game there probably won't start. A BIOS zip that is here counts as
    here whatever is inside it (Batocera calls a zip whose files don't all match "untested", not
    missing: the BIOS files screen still lists it)."""
    required = bios_required(system)
    absent = [m for m in missing_bios(system) if m.get("members") is None or not os.path.isfile(m["path"])]
    return required if required and len(absent) >= len(required) else []


def bios_required(system):
    """Distinct BIOS files Batocera lists for this system (with checksums)."""
    out, seen = [], set()
    db = bios_requirements()
    for key in [system] + BIOS_ALIASES.get(system, []):
        for b in (db.get(key) or {}).get("biosFiles", []):
            if not b.get("file") or not (b.get("zippedFile") or _md5s(b)) or b["file"] in seen:
                continue
            seen.add(b["file"])
            out.append(b["file"])
    return out


def bios_status(api, platforms_by_system, systems_with_games=()):
    """Per system that needs BIOS: [{"system", "name", "required", "missing",
    "offers", "fetched"}], for systems with games on the box or BIOS that
    RomM can supply. missing = entries absent/wrong; offers = the subset RomM
    has (matched by MD5)."""
    db = bios_requirements()
    rec = bios_fetched()
    out = []
    systems = [s for s in sorted(set(platforms_by_system) | set(systems_with_games)) if bios_required(s)]
    missing_in = {s: missing_bios(s) for s in systems}
    # every platform's firmware list at once (one request each)
    firmware = _api.fetch_many(api.firmware, {pid for s in systems if missing_in[s]
                                              for pid in platforms_by_system.get(s, [])}) if api is not None else {}
    for system in systems:
        required = bios_required(system)
        missing = missing_in[system]
        offers, seen = [], set()
        if missing and api is not None:
            for pid in platforms_by_system.get(system, []):
                try:
                    fws = _api.fetched(firmware[pid])
                except _core.RommError:
                    continue
                for m in missing:
                    fw = _firmware_for(m, fws)
                    if fw and m["file"] not in seen:
                        seen.add(m["file"])
                        offers.append((m, fw))
        if system not in systems_with_games and not offers:
            continue
        name = next(((db.get(k) or {}).get("name") for k in [system] + BIOS_ALIASES.get(system, [])
                     if (db.get(k) or {}).get("name")), system)
        out.append({"system": system, "name": name, "required": required, "missing": missing,
                    "offers": offers,
                    "fetched": {f: r for f, r in rec.items() if f in required}})
    return out


def fetch_bios(api, offers, system=None):
    """Download offered BIOS files to Batocera's paths; MD5-verified, an
    existing wrong file is kept as .bak-romm. Returns the files written."""
    written = []
    record = {}
    try:
        _fetch_bios_into(api, offers, system, written, record)
    finally:
        if record:
            _record_bios(record)              # what got written, even if a later file failed
    return written


def _fetch_bios_into(api, offers, system, written, record):
    biosdir = os.path.realpath(os.path.join(_core.USERDATA, "bios"))
    for m, fw in offers:
        if not os.path.realpath(m["path"]).startswith(biosdir + os.sep):
            continue
        os.makedirs(os.path.dirname(m["path"]), exist_ok=True)
        part = m["path"] + ".part"
        api.download_firmware(fw["id"], fw["file_name"], part, _api.BIOS_MAX, "BIOS",
                              _i18n.tr("BIOS download larger than %s; refused.") % _core.human_size(_api.BIOS_MAX))
        if not (zip_ok(part, m["members"]) if m.get("members") is not None else file_md5(part) in _accepted(m)):
            os.remove(part)
            raise _core.RommError(_i18n.tr("BIOS checksum mismatch for %s") % m["file"])
        if os.path.exists(m["path"]):
            os.replace(m["path"], m["path"] + ".bak-romm")
        os.replace(part, m["path"])
        written.append(m["file"])
        record[m["file"]] = {"when": time.strftime("%Y-%m-%d %H:%M"), "from": fw.get("file_name"),
                             "system": system}
        _core.log("BIOS %s <- RomM firmware %s" % (m["file"], fw["file_name"]))
