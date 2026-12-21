"""Your RomM save, put back when a game arrives on a box that has no save for it.

Only where the file RomM holds is the very file the box's emulator reads, byte for byte: a
battery save (.srm) written by the same libretro core Batocera starts the system with. Checked
on Batocera 44 (2026-12-21) by starting games through EmulationStation and planting a save:

  system      core Batocera starts   the save it reads
  nes         fceumm                 saves/nes/<game file's name without extension>.srm
  snes        snes9x                 saves/snes/....srm
  gb, gbc     gambatte               saves/gb/....srm, saves/gbc/....srm
  gba         mgba                   saves/gba/....srm
  megadrive   genesisplusgx          saves/megadrive/....srm

(RetroArch names it after the file it's given, a .zip included, with savefile_directory
/userdata/saves/<system> and no sorting into folders.) Left out on purpose: N64 (Batocera starts
the standalone mupen64plus, whose .eep/.sra/.mpk/.fla files aren't the .srm a libretro core
writes), PlayStation and Nintendo DS (not checked on a box: memory cards and playlists, and
melonDS's own file), and every save RomM would have to convert.

The rules: it only ever writes a file where the game has no save or state at all (never over,
never beside one), only when the box starts the system with that core (Batocera's own defaults
file and batocera.conf say), only a save whose `emulator` RomM names as that core, and only once
the bytes match the size and checksum RomM lists. Anything else: nothing is written, the log
says why. The file is noted in the game's record (`save`); deleting the game leaves it, as it
leaves every save.
"""
import datetime
import errno
import hashlib
import os
import re
import time

from . import core as _core, config as _config, es as _es, library as _library

SAVE_EXT = ".srm"
SAVE_MAX = 4 << 20                 # no battery save of these systems comes near it
# Batocera system -> (the emulator and core it must start the system with, the names RomM's
# saves carry for that core: the libretro core's own name, which RomM's web player sends)
SAVE_SYSTEMS = {
    "nes": ("libretro", "fceumm", ("fceumm",)),
    "snes": ("libretro", "snes9x", ("snes9x",)),
    "gb": ("libretro", "gambatte", ("gambatte",)),
    "gbc": ("libretro", "gambatte", ("gambatte",)),
    "gba": ("libretro", "mgba", ("mgba",)),
    "megadrive": ("libretro", "genesisplusgx", ("genesis_plus_gx", "genesisplusgx")),
}
# where a Batocera says which emulator starts each system: 44's launcher, then 43's configgen;
# each with the file of what this kind of machine changes
EMULATOR_DEFAULTS = (
    ("/usr/share/batocera/launch/defaults/config.yml", "/usr/share/batocera/launch/defaults/config-arch.yml"),
    ("/usr/share/batocera/configgen/configgen-defaults.yml", "/usr/share/batocera/configgen/configgen-defaults-arch.yml"),
)
_CHOICE_RE = re.compile(r"(emulator|core)\s*:\s*([^\s#]*)")
_NOT_SET = ("", "auto", "default")
# a save RetroArch was told to keep beside the game (states: library._STATE_RE)
_BESIDE_EXTS = (".srm", ".sav", ".rtc", ".eep", ".fla", ".sra", ".mpk", ".dsv")


def _defaults_choice(path, system):
    """{"emulator": …, "core": …} as far as a Batocera defaults file gives them for the system
    (its top-level block; the file is plain two-level YAML). OSError when it can't be read."""
    out, inside, depth = {}, False, None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            text = line.rstrip()
            if not text.strip() or text.lstrip().startswith("#"):
                continue
            if not text[0].isspace():
                inside, depth = text.split("#")[0].strip() in (system + ":", '"%s":' % system, "'%s':" % system), None
                continue
            if not inside:
                continue
            indent = len(text) - len(text.lstrip())
            depth = indent if depth is None else depth
            m = _CHOICE_RE.fullmatch(text.strip()) if indent == depth else None
            if m and m.group(2).strip("'\""):
                out[m.group(1)] = m.group(2).strip("'\"")
    return out


def box_emulator(system):
    """(emulator, core) this Batocera starts the system with when nothing is set, from its own
    defaults file; None when the box has no such file or it doesn't say."""
    for main, arch in EMULATOR_DEFAULTS:
        try:
            got = _defaults_choice(main, system)
        except OSError:
            continue
        try:
            got.update(_defaults_choice(arch, system))
        except OSError:
            pass
        return (got["emulator"], got["core"]) if got.get("emulator") and got.get("core") else None
    return None


def _why_not_this_box(system, game_name, conf=None):
    """Why the box may not read saves/<system>/<name>.srm with the core SAVE_SYSTEMS names
    (words for the log), or None when it does: its defaults and batocera.conf both say so."""
    emulator, core, _names = SAVE_SYSTEMS[system]
    box = box_emulator(system)
    if box is None:
        return "this box doesn't say which emulator starts %s" % system
    if box != (emulator, core):
        return "this Batocera starts %s with %s/%s, not %s/%s" % ((system,) + box + (emulator, core))
    conf = _es.batocera_conf() if conf is None else conf
    for key, value in conf.items():
        head, _, what = key.rpartition(".")
        if what in ("emulator", "core"):
            # the system's own choice, a folder's or this game's (gba.core, gba["Game.zip"].core)
            mine = head == system or (head.startswith(system + "[") and game_name in head) \
                or head.startswith(system + ".folder[")
            if mine and value.strip().lower() not in _NOT_SET and value.strip() != (emulator if what == "emulator" else core):
                return "batocera.conf sets %s=%s" % (key, value)
        elif ".retroarch.save" in key or ".retroarch.sort_save" in key:
            if key.startswith(("global.", system + ".", system + "[")):
                return "batocera.conf moves RetroArch's saves (%s)" % key
    return None


def _in_the_way(system, game_path):
    """A save or state the game already has (a path), or None: anything named after the game in
    saves/<system> (a folder under it too), or a save beside the game itself."""
    name = os.path.basename(game_path)
    stems = {os.path.splitext(name)[0].lower(), _core.stem_of(name).lower()}
    root = os.path.join(_core.SAVES_ROOT, system)
    for dp, _dirs, fns in os.walk(root):
        for fn in fns:
            if any(fn.lower().startswith(st + ".") for st in stems):
                return os.path.join(dp, fn)
    try:
        beside = os.listdir(os.path.dirname(game_path))
    except OSError:
        beside = []
    for fn in beside:
        low = fn.lower()
        if fn != name and any(low.startswith(st + ".") for st in stems) and (
                os.path.splitext(low)[1] in _BESIDE_EXTS or _library._STATE_RE.search(low)):
            return os.path.join(os.path.dirname(game_path), fn)
    return None


def _when(save):
    """A RomM save's last change as a number (0 when it has no time that reads)."""
    for key in ("updated_at", "created_at"):
        try:
            t = datetime.datetime.fromisoformat(str(save.get(key) or "").replace("Z", "+00:00").replace(" ", "T"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=datetime.timezone.utc)
            return t.timestamp()
        except (ValueError, OverflowError):
            continue
    return 0


def pick_save(saves, system, rom_id):
    """(the newest of RomM's saves for the game that this box's core reads as it is, why the
    others were left: words for the log). A save is taken only when RomM names the same core as
    its `emulator`, it's a .srm, and it's there; one from another emulator is never converted."""
    names = SAVE_SYSTEMS[system][2]
    good, left = [], []
    for s in saves:
        if not isinstance(s, dict) or s.get("rom_id") != rom_id or not isinstance(s.get("id"), int):
            continue
        emu = str(s.get("emulator") or "").strip().lower()
        name = str(s.get("file_name") or "")
        size = s.get("file_size_bytes")
        if emu not in names:
            left.append("%s is from %s" % (name or s["id"], emu or "an emulator RomM doesn't name"))
        elif not name.lower().endswith(SAVE_EXT):
            left.append("%s isn't a %s" % (name or s["id"], SAVE_EXT))
        elif s.get("missing_from_fs") or not isinstance(size, int) or not 0 < size <= SAVE_MAX:
            left.append("%s is missing or not a battery save's size" % name)
        else:
            good.append(s)
    good.sort(key=lambda s: (_when(s), s["id"]))
    return (good[-1] if good else None), left


def _write_new(dest, data):
    """data as dest, only if nothing is there (never over a file: a save that appeared meanwhile
    wins). True when written whole; False when something was in the way."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dest), ".romm-save-%d-%d.tmp" % (os.getpid(), time.monotonic_ns()))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, dest)                  # whole or not at all, and it fails on a file that's there
            return True
        except FileExistsError:
            return False
        except OSError as e:
            if e.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK, errno.EXDEV):
                raise
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    # a drive without hard links (exFAT): made only if it isn't there, and taken away again if cut short
    try:
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return False
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    return True


def restore_save(api, library, cfg, rom, system, results):
    """The game has just been downloaded: when it has no save here and RomM holds one this
    box's emulator reads as it is, the newest such save is written where the emulator looks.
    The path written, or None (off, not one of SAVE_SYSTEMS, a save or state already here,
    nothing in RomM, nothing certain); the log says why. Raises what the network or the disk
    raise (RommError, OSError): the caller logs it, a download never fails on its save."""
    if system not in SAVE_SYSTEMS or not _config.config_value(cfg, "restore_saves"):
        return None
    rid, name = rom.get("id"), rom.get("fs_name") or rom.get("name") or ""
    games = [p for p in results or [] if os.path.isfile(p) and not p.lower().endswith(".m3u")]
    if not isinstance(rid, int) or len(games) != 1:
        _core.log("save %s: not looked for (%d game files)" % (name, len(games)))
        return None
    game = games[0]
    why = _why_not_this_box(system, os.path.basename(game))
    if why:
        _core.log("save %s: not looked for, %s" % (name, why))
        return None
    there = _in_the_way(system, game)
    if there:
        _core.log("save %s: the box has %s, nothing fetched" % (name, there))
        return None
    save, left = pick_save(api.saves(rid), system, rid)
    if left:
        _core.log("save %s: left in RomM: %s" % (name, "; ".join(left[:5])))
    if not save:
        return None
    data = api.save_content(save["id"], SAVE_MAX)
    md5 = str(save.get("content_hash") or "").strip().lower()
    if len(data) != save["file_size_bytes"] or (re.fullmatch(r"[0-9a-f]{32}", md5) and hashlib.md5(data).hexdigest() != md5):
        _core.log("save %s: what RomM sent isn't the save it lists (%d bytes), nothing written" % (name, len(data)))
        return None
    dest = os.path.join(_core.SAVES_ROOT, system, os.path.splitext(os.path.basename(game))[0] + SAVE_EXT)
    there = _in_the_way(system, game)                 # (a game started meanwhile makes its own)
    if there or not _write_new(dest, data):
        _core.log("save %s: %s appeared meanwhile, nothing written" % (name, there or dest))
        return None
    note = {"path": dest, "sig": _library.file_sig(dest), "romm_save": save["id"],
            "emulator": save.get("emulator"), "when": time.strftime("%Y-%m-%d %H:%M:%S")}

    def put(inst):
        rec = inst.get(str(rid))
        if isinstance(rec, dict):
            inst[str(rid)] = dict(rec, save=note)
    try:
        library.update(put)
    except (_core.RommError, OSError) as e:
        _core.log("save %s: in place, not noted in its record: %s" % (name, e))
    _core.log("save %s: RomM's save %s (%s, %d bytes) restored as %s"
              % (name, save["id"], save.get("emulator"), len(data), dest))
    return dest
