"""Your RomM save, put back where a game on the box has no save for it: with a download, or
when asked from the game's page.

Only where the file RomM holds is the very file the box's emulator reads, byte for byte: a save
written by the same libretro core Batocera starts the system with. Checked on Batocera 44
(2026-12-21) by starting games through EmulationStation and planting a save, which the core
loaded and wrote back:

  system      core Batocera starts   the save it reads
  nes         fceumm                 saves/nes/<game file's name without extension>.srm
  snes        snes9x                 saves/snes/....srm
  gb, gbc     gambatte               saves/gb/....srm, saves/gbc/....srm
  gba         mgba                   saves/gba/....srm
  megadrive   genesisplusgx          saves/megadrive/....srm
  psx         pcsx_rearmed           saves/psx/....srm: the game's own memory card 1, a raw
                                     131072-byte card ("MC"); named after the playlist when a
                                     .m3u is what starts. (Card 2, saves/psx/pcsx-card2.mcd, is
                                     one card for every game: never touched.)
  nds         melonds                saves/nds/....sav: the cartridge's save as it is, written by
                                     the core itself (a .srm beside it is not read)

A cart RomM keeps as a folder (roms/<system>/<name>/<name>.gba, as every game with a patch/
folder is kept) has its save under the name of the one file in the folder that starts, in
saves/<system> all the same (seen on Batocera 44 and 43.1, 2026-12-21).

(RetroArch names it after the file it's given, a .zip included, with savefile_directory
/userdata/saves/<system> and no sorting into folders.) Left out on purpose: N64 (Batocera starts
the standalone mupen64plus, whose .eep/.sra/.mpk/.fla files aren't the .srm a libretro core
writes), RomM's memory cards (/api/memory-cards: one zipped PCSX2 or Dolphin folder card a user
and emulator for RomM's own streaming, every game's saves in it, where Batocera's PCSX2 keeps a
card file), a disc of a set the app joined under one playlist (RomM keeps a save a disc, the
box one card for the set), and every save RomM would have to convert or rename: a DS save RomM
lists as a .srm stays there.

The rules: it only ever writes a file where the game has no save or state at all (never over,
never beside one), only when the box starts the system with that core (Batocera's own defaults
file and batocera.conf say), only a save whose `emulator` RomM names as that core, and only once
the bytes match the size and checksum RomM lists. Anything else: nothing is written, the log
says why. The file is noted in the game's record (`save`); deleting the game leaves it, as it
leaves every save.
"""
import contextlib
import datetime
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
    "psx": ("libretro", "pcsx_rearmed", ("pcsx_rearmed",)),
    "nds": ("libretro", "melonds", ("melonds",)),
}
SAVE_EXTS = {"nds": ".sav"}        # the file the core reads where it isn't RetroArch's .srm
SAVE_LIMITS = {"nds": 8 << 20}     # a system whose saves go past SAVE_MAX
PSX_CARD = 131072                  # a PlayStation memory card, whole: the only size pcsx_rearmed's .srm has
# systems whose game is several files: the one EmulationStation starts names the save (a
# playlist before a disc image)
DISC_SYSTEMS = ("psx",)
_DISC_EXTS = (".cue", ".chd", ".pbp", ".iso", ".ccd", ".img", ".toc", ".mdf", ".cbn")
# what bring_save() answers with (the UI has words for each)
BROUGHT, SAVE_HERE, NO_SAVE, OTHER_SAVE, OTHER_BOX, BAD_SAVE, NOT_BROUGHT = \
    "brought", "here", "none", "other", "box", "bad", "no"
SAVE_UNCHECKED = "nosum"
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


def emulator_elsewhere(system, emulator, core, game_name, conf=None):
    """Why the box may not start this game of the system with that emulator and core (words for
    the log), or None when its defaults and batocera.conf both say it does."""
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
            mine = head in (system, '%s["%s"]' % (system, game_name)) or head.startswith(system + ".folder[")
            if mine and value.strip().lower() not in _NOT_SET and value.strip() != (emulator if what == "emulator" else core):
                return "batocera.conf sets %s=%s" % (key, value)
    return None


# RetroArch's own settings that say where a game's battery save is or what it's called (its
# configuration.c: the folder, beside the content instead, a folder a core, a folder per content
# folder). Its savestate_* settings (savestate_auto_save, savestate_directory...) are about
# states and leave the battery save where it is.
SAVE_PATH_SETTINGS = frozenset(("savefile_directory", "savefiles_in_content_dir", "sort_savefiles_enable",
                                "sort_savefiles_by_content_enable"))


def _why_not_this_box(system, game_name, conf=None):
    """Why the box may not read saves/<system>/<name>.srm with the core SAVE_SYSTEMS names
    (words for the log), or None when it does: its defaults and batocera.conf both say so."""
    emulator, core, _names = SAVE_SYSTEMS[system]
    conf = _es.batocera_conf() if conf is None else conf
    why = emulator_elsewhere(system, emulator, core, game_name, conf)
    if why:
        return why
    for key in conf:
        head, _, what = key.rpartition(".")
        scope, _, kind = head.rpartition(".")
        # global.retroarch.<setting>, <system>.retroarch.<setting>, and a game's or a folder's
        # (<system>["<game>"]..., <system>.folder["<path>"]...): Batocera hands <setting> to
        # RetroArch as it is, and a core's own option the same way under retroarchcore
        moves = (kind == "retroarch" and what in SAVE_PATH_SETTINGS) or (kind == "retroarchcore" and "memcard" in what)
        if moves and (scope in ("global", system) or scope.startswith((system + "[", system + ".folder["))):
            return "batocera.conf moves RetroArch's saves (%s)" % key
    return None


def _game_files(system, results):
    """(the file EmulationStation starts, every file of the game) from what a download made or
    the game's paths; (None, files) when it isn't one file that starts. A disc system: its one
    playlist, else its one disc image, folders looked into. A cart RomM keeps as a folder (every
    game with a patch/ folder is one): the one file in it, at any depth, that EmulationStation
    lists for the system (its extensions: a patch, a manual or notes beside the cart start
    nothing); two that would start, or a box that doesn't say what the system starts: none."""
    files = []
    for p in results or []:
        if os.path.isfile(p):
            files.append(p)
        elif system in DISC_SYSTEMS and os.path.isdir(p):
            files += [os.path.join(dp, fn) for dp, _dirs, fns in os.walk(p) for fn in fns]
    if system in DISC_SYSTEMS:
        for exts in ((".m3u",), _DISC_EXTS):
            starts = [p for p in files if p.lower().endswith(exts)]
            if starts:
                return (starts[0] if len(starts) == 1 else None), files
        return None, files
    games = [p for p in files if not p.lower().endswith(".m3u")]
    inside = [os.path.join(dp, fn) for p in results or [] if os.path.isdir(p) for dp, _dirs, fns in os.walk(p) for fn in fns]
    if inside:
        exts = _es.load_es_systems().get(system)
        if not exts:
            return None, files
        games += [p for p in inside if os.path.splitext(p)[1].lower() in exts]
        # (a save or state lying in the folder is no file of the game: it's in the way, _in_the_way)
        files = files + [p for p in inside if os.path.splitext(p)[1].lower() not in _BESIDE_EXTS
                         and not _library._STATE_RE.search(p.lower())]
    return (games[0] if len(games) == 1 and not games[0].lower().endswith(".m3u") else None), files


def _in_the_way(system, game_path, files=()):
    """A save or state the game already has (a path), or None: anything named after the game
    (or another of its files: a disc started by itself) in saves/<system> (a folder under it
    too), or a save beside the game itself."""
    mine = {os.path.basename(p) for p in files} | {os.path.basename(game_path)}
    stems = set()
    for name in mine:
        stems |= {os.path.splitext(name)[0].lower(), _core.stem_of(name).lower()}
    root = os.path.join(_core.SAVES_ROOT, system)
    for dp, _dirs, fns in os.walk(root):
        for fn in fns:
            if any(fn.lower().startswith(st + ".") for st in stems):
                return os.path.join(dp, fn)
    for folder in {os.path.dirname(p) for p in files} | {os.path.dirname(game_path)}:
        try:
            beside = os.listdir(folder)
        except OSError:
            beside = []
        for fn in beside:
            low = fn.lower()
            if fn not in mine and any(low.startswith(st + ".") for st in stems) and (
                    os.path.splitext(low)[1] in _BESIDE_EXTS or _library._STATE_RE.search(low)):
                return os.path.join(folder, fn)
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
    its `emulator`, it has the extension the core reads (.srm; SAVE_EXTS), and it's there; one
    from another emulator is never converted, and none is renamed."""
    names = SAVE_SYSTEMS[system][2]
    ext, cap = SAVE_EXTS.get(system, SAVE_EXT), SAVE_LIMITS.get(system, SAVE_MAX)
    good, left = [], []
    for s in saves:
        if not isinstance(s, dict) or s.get("rom_id") != rom_id or not isinstance(s.get("id"), int):
            continue
        emu = str(s.get("emulator") or "").strip().lower()
        name = str(s.get("file_name") or "")
        size = s.get("file_size_bytes")
        if emu not in names:
            left.append("%s is from %s" % (name or s["id"], emu or "an emulator RomM doesn't name"))
        elif not name.lower().endswith(ext):
            left.append("%s isn't a %s" % (name or s["id"], ext))
        elif s.get("missing_from_fs") or not isinstance(size, int) or not 0 < size <= cap \
                or (system == "psx" and size != PSX_CARD):
            left.append("%s is missing or not a save's size for this system" % name)
        else:
            good.append(s)
    good.sort(key=lambda s: (_when(s), s["id"]))
    return (good[-1] if good else None), left


def _write_new(dest, data):
    """data as dest, only if nothing is there (never over a file: a save that appeared meanwhile
    wins), and never part of it: written whole under a name of the app's making that no
    emulator reads, then given its name in one step (core.publish_new). True when it's there;
    False when something was in the way; None when this drive can't give a finished file a
    name that way (nothing is written: a save cut short under the emulator's own name would
    pass for the player's progress at the next look)."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = os.path.join(os.path.dirname(dest), ".romm-save-%d-%s.tmp" % (os.getpid(), os.urandom(6).hex()))
    _core.new_file(tmp, data)                   # (a new file, or FileExistsError: only its own is cleared below)
    how = "link"
    try:
        how = _core.publish_new(tmp, dest)
        return how if how is None else bool(how)
    finally:
        if how != "rename":                     # (renamed, it's dest now: whatever has the staged name since isn't the app's)
            with contextlib.suppress(OSError):
                os.remove(tmp)


def romm_saves(rec):
    """The saves RomM's own record of a game lists as yours (`user_saves`, on the detail record only)."""
    got = rec.get("user_saves")
    return [s for s in got if isinstance(s, dict)] if isinstance(got, list) else []


def save_wanted(library, rom, system):
    """Whether a save from RomM could land for a game on the box: one of SAVE_SYSTEMS, one file
    that starts, not a disc of a set, and no save or state here. Reads folders: off the UI thread."""
    if system not in SAVE_SYSTEMS or not isinstance(rom.get("id"), int) or library.group_for(rom["id"]):
        return False
    game, files = _game_files(system, library.paths_for(rom, system))
    return bool(game) and not _in_the_way(system, game, files)


def restore_save(api, library, cfg, rom, system, results):
    """The game has just been downloaded: when it has no save here and RomM holds one this
    box's emulator reads as it is, the newest such save is written where the emulator looks.
    The path written, or None (off, not one of SAVE_SYSTEMS, a save or state already here,
    nothing in RomM, nothing certain); the log says why. Raises what the network or the disk
    raise (RommError, OSError): the caller logs it, a download never fails on its save."""
    if system not in SAVE_SYSTEMS or not _config.config_value(cfg, "restore_saves"):
        return None
    return bring_save(api, library, rom, system, results)[0]


def bring_save(api, library, rom, system, results=None):
    """restore_save() when asked for (the setting isn't looked at), with why: (the path written
    or None, BROUGHT / SAVE_HERE (a save or state is on the box: its path) / NO_SAVE (RomM has
    none for the game) / OTHER_SAVE (RomM's are another emulator's or format's) / OTHER_BOX (the
    box plays the system another way) / SAVE_UNCHECKED (RomM lists no checksum for the newest
    one the box reads: nothing is fetched) / BAD_SAVE (the bytes aren't the save RomM lists) /
    NOT_BROUGHT (not a game a save is brought for)). results: the game's files (None: the
    library's paths for it). Raises RommError, OSError."""
    if system not in SAVE_SYSTEMS:
        return None, NOT_BROUGHT
    rid, name = rom.get("id"), rom.get("fs_name") or rom.get("name") or ""
    if isinstance(rid, int) and library.group_for(rid):
        _core.log("save %s: not looked for (a disc of a set: one card for the set here, a save a disc in RomM)" % name)
        return None, NOT_BROUGHT
    game, files = _game_files(system, library.paths_for(rom, system) if results is None else results)
    if not isinstance(rid, int) or not game:
        _core.log("save %s: not looked for (%d files, not exactly one that starts)" % (name, len(files)))
        return None, NOT_BROUGHT
    why = _why_not_this_box(system, os.path.basename(game))
    if why:
        _core.log("save %s: not looked for, %s" % (name, why))
        return None, OTHER_BOX
    there = _in_the_way(system, game, files)
    if there:
        _core.log("save %s: the box has %s, nothing fetched" % (name, there))
        return None, SAVE_HERE
    listed = api.saves(rid)
    save, left = pick_save(listed, system, rid)
    if left:
        _core.log("save %s: left in RomM: %s" % (name, "; ".join(left[:5])))
    if not save:
        return None, OTHER_SAVE if left else NO_SAVE
    md5 = str(save.get("content_hash") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{32}", md5):
        # (a save RomM lists no checksum for, or something that isn't one, can't be told from another's
        # bytes: not written, so not fetched; and never an older one in its place)
        _core.log("save %s: RomM lists no checksum for its save %s, nothing fetched" % (name, save["id"]))
        return None, SAVE_UNCHECKED
    data = api.save_content(save["id"], SAVE_LIMITS.get(system, SAVE_MAX))
    if len(data) != save["file_size_bytes"] or hashlib.md5(data, usedforsecurity=False).hexdigest() != md5 \
            or (system == "psx" and data[:2] != b"MC"):
        _core.log("save %s: what RomM sent isn't the save it lists (%d bytes), nothing written" % (name, len(data)))
        return None, BAD_SAVE
    dest = os.path.join(_core.SAVES_ROOT, system, os.path.splitext(os.path.basename(game))[0] + SAVE_EXTS.get(system, SAVE_EXT))
    there = _in_the_way(system, game, files)          # (a game started meanwhile makes its own)
    done = False if there else _write_new(dest, data)
    if done is None:
        _core.log("save %s: this drive can't put a whole file under a new name in one step, nothing written" % name)
        return None, NOT_BROUGHT
    if not done:
        _core.log("save %s: %s appeared meanwhile, nothing written" % (name, there or dest))
        return None, SAVE_HERE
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
    return dest, BROUGHT
