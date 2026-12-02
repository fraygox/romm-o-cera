"""A game's update and DLC from RomM (Switch): which files, where they go, what's here, and Eden.

RomM files a game's update and DLC in update/ and dlc/ beside it (file categories "update" and
"dlc"); romm_game_files leaves them out of the game. On request they're fetched into a folder of
their own outside roms/ (ES would list each one as a game there), one folder per game, and Eden
loads them from it as External Content (no NAND install): it matches each file to its game by
the title ID inside it. Only files the app wrote are ever deleted, as it wrote them."""
import json
import os
import re
import threading

from . import core as _core, es as _es, switch as _switch

EXTRAS_SYSTEMS = {"switch"}
EXTRAS_CATEGORIES = ("update", "dlc")
# "[v131072]", or a bare "Update v1507328.nsp"
_VERSION_RE = re.compile(r"(?:^|[\[\s_(])v(\d+)(?=[\])\s_.]|$)", re.I)
_lock = threading.Lock()


def extras_root():
    """Where every game's update and DLC go: saves/switch/updates-dlc (Eden keeps its NAND
    installs under saves/switch too; nothing that looks at roms/ looks here)."""
    return os.path.join(_core.USERDATA, "saves", "switch", "updates-dlc")


def extras_dir(rom):
    """This game's own folder under extras_root()."""
    return os.path.join(extras_root(), _core.safe_name(rom.get("fs_name_no_ext") or rom.get("name") or str(rom["id"])))


def _version(name):
    m = _VERSION_RE.search(name or "")
    return int(m.group(1)) if m else -1


def romm_extra_files(rom, system):
    """The update and DLC files RomM lists for a game (its detail record), [] for another
    system. Only the newest update ([vNNNN] in its name; Eden turns on one at a time), then
    every DLC by name."""
    if system not in EXTRAS_SYSTEMS:
        return []
    files = [dict(f, category=str(f.get("category")).lower()) for f in rom.get("files") or []
             if str(f.get("category")).lower() in EXTRAS_CATEGORIES and f.get("id") and f.get("file_name")]
    ups = [f for f in files if f["category"] == "update"]
    dlc = sorted((f for f in files if f["category"] == "dlc"), key=lambda f: f["file_name"].lower())
    newest = max(ups, key=lambda f: (_version(f["file_name"]), f["file_name"]), default=None)
    return ([newest] if newest else []) + dlc


def extras_about(files):
    """"Update and 3 DLC" / "Update" / "2 DLC" for a list romm_extra_files gave."""
    up = any(f.get("category") == "update" for f in files)
    n = sum(1 for f in files if f.get("category") == "dlc")
    dlc = "{:,} DLC".format(n) if n else ""
    return " and ".join(b for b in ("Update" if up else "", dlc) if b)


def extras_bytes(files):
    return sum(f.get("file_size_bytes") or 0 for f in files)


def extras_dest(rom, f):
    """Where one of RomM's update/DLC files goes: <its game's folder>/update or dlc/<name>."""
    return os.path.join(extras_dir(rom), f["category"], _core.safe_name(f["file_name"]))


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
        got[str(rom["id"])] = {"name": rom.get("name"), "dir": extras_dir(rom), "files": files}
        os.makedirs(os.path.dirname(_store_path()), exist_ok=True)
        _core.atomic_write_json(_store_path(), got)


def _still_ours(p, sig):
    try:
        return _sig(p) == sig and _core._inside(p, extras_root())
    except OSError:
        return False


def extras_here(rom):
    """The game's update and DLC files the app wrote that are still as it wrote them."""
    rec = _load().get(str(rom["id"])) or {}
    return sorted(p for p, sig in (rec.get("files") or {}).items() if _still_ours(p, sig))


def extras_on_box(rom, files):
    """True when every file of `files` (romm_extra_files) is here as the app wrote it."""
    here = {os.path.normpath(p) for p in extras_here(rom)}
    return bool(files) and all(os.path.normpath(extras_dest(rom, f)) in here for f in files)


def remove_extras(rom):
    """Delete the game's update and DLC the app wrote (never a file put there since, never
    outside extras_root()), then its emptied folders. Returns bytes freed."""
    rid = str(rom["id"])
    with _lock:
        got = _load()
        rec = got.get(rid)
        if not rec:
            return 0
        freed, left = 0, {}
        for p, sig in (rec.get("files") or {}).items():
            if not _still_ours(p, sig):
                continue                          # gone, or another file now: not the app's
            try:
                size = os.path.getsize(p)
                os.remove(p)
                freed += size
            except OSError as e:
                _core.log("extras %s: %s" % (p, e))
                left[p] = sig
        root = os.path.realpath(extras_root())
        d = rec.get("dir") or ""
        for sub in ("update", "dlc", ""):
            q = os.path.join(d, sub) if sub else d
            if q and os.path.realpath(q).startswith(root + os.sep):
                try:
                    os.rmdir(q)                   # only when it's empty
                except OSError:
                    pass
        if left:
            got[rid] = dict(rec, files=left)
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
    tmp = path + ".part"
    try:
        _switch.nsz_reblock(path, tmp, pause=pause, progress=progress)
        _switch.nsz_verify(tmp, pause=pause)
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


def eden_config():
    """Eden's qt-config.ini when ES's switch system runs Eden and the file is there, else None."""
    uses = any(e.get("name", "").lower() == "eden" for name, s in _es._es_system_elements()
               if name in EXTRAS_SYSTEMS for e in s.iter("emulator"))
    if not uses:
        return None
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


def eden_dirs(path):
    """The External Content folders Eden's config lists."""
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        lines = f.read().splitlines()
    span = _ui_span(lines)
    if span is None:
        return []
    out = []
    for line in lines[span[0]:span[1]]:
        k, sep, v = line.partition("=")
        if sep and k.startswith(_EDEN_KEY) and k.endswith("\\path"):
            out.append(v.strip())
    return out


def eden_has(path, folder):
    want = os.path.normpath(folder)
    return any(os.path.normpath(d) == want for d in eden_dirs(path))


def eden_state():
    """"ready": Eden loads the update and DLC folder; "found": Eden is there but doesn't list it
    yet; None: no Eden."""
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
        raise EdenBusy("A game is running: try again once it's closed")
    if eden_running():
        raise EdenBusy("Eden is open: close it first, as it saves its settings over this when it closes")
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
        k, sep, v = lines[i].partition("=")
        if sep and k == size_key:
            at = i
            try:
                n = int(v.strip())
            except ValueError:
                n = 0
    used = [int(m.group(1)) for line in lines[span[0]:span[1]]
            for m in [re.match(re.escape(_EDEN_KEY) + r"(\d+)\\", line)] if m]
    n = max([n] + used)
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
