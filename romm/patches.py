"""Patches RomM keeps with a game (RomM 5.5's "patch" files: a patch/ folder of a game's
folder, or a patch file among its hacks or translations), played without changing the game:
RetroArch applies a patch that lies beside the game under the game's own name each time the
game starts ("soft-patching"), so a hack or a translation costs kilobytes and the game's file
stays as RomM has it.

The file the app puts there is the app's own: noted in the game's install record ("patch":
its path, what told it apart when written, RomM's name for it), deleted with the game, and
never written over a patch that was already there. One patch a game.

Checked on Batocera 44 through EmulationStation (docs/development.md, "Patches"): the systems
and cores of PATCH_SYSTEMS, a cart as it is or in a .zip/.7z, the patch named after the file
EmulationStation starts (the archive's name, not the cart's inside it)."""
import hashlib
import os

from . import core as _core, library as _library, saves as _saves

# what RetroArch applies by itself: of several beside one game it takes the .ips and no other
SOFT_PATCH_EXTS = (".ips", ".bps", ".ups")
_PATCH_MAGIC = {".ips": b"PATCH", ".bps": b"BPS1", ".ups": b"UPS1"}
PATCH_MAX = 32 << 20               # bytes of one (an IPS can't address more than 16 MB)
_ARCHIVES = (".zip", ".7z")        # RetroArch unpacks these itself and patches what was inside
# Batocera system -> (the emulator and core it must start the system with, the files of it a
# patch was seen applied to)
PATCH_SYSTEMS = {
    "nes": ("libretro", "fceumm", (".nes",)),
    "snes": ("libretro", "snes9x", (".sfc", ".smc")),
    "gb": ("libretro", "gambatte", (".gb",)),
    "gbc": ("libretro", "gambatte", (".gbc",)),
    "gba": ("libretro", "mgba", (".gba",)),
    "megadrive": ("libretro", "genesisplusgx", (".md", ".bin", ".gen")),
    "mastersystem": ("libretro", "genesisplusgx", (".sms",)),
}
# what apply_patch() and remove_patch() answer with (the UI has words for each)
PATCH_ON, PATCH_OFF, PATCH_THEIRS, PATCH_BAD, PATCH_NOT, PATCH_CAME = "on", "off", "theirs", "bad", "no", "came"


def romm_patches(detail):
    """The patches RomM keeps for a game that the app can put on, from its detail record:
    RomM's files of the patch category in a format RetroArch applies, by name:
    [{"id", "name" (without the extension), "file_name", "format", "size", "md5"}]. Not a
    patch lying beside the game itself: that one comes down with the game
    (library.romm_game_files)."""
    if not isinstance(detail.get("id"), int) or detail["id"] <= 0:
        return []
    top = str(detail.get("full_path") or "").rstrip("/")
    out = []
    for f in detail.get("files") or []:
        if not isinstance(f, dict) or str(f.get("category")).lower() != "patch" or type(f.get("id")) is not int \
                or f.get("missing_from_fs") is True:
            continue
        path = str(f.get("full_path") or "").rstrip("/")
        if top and (path == top or os.path.dirname(path) == top):      # beside the game: the game's own file
            continue
        name = str(f.get("file_name") or "")
        stem, ext = os.path.splitext(name)
        size = f.get("file_size_bytes")
        if stem and ext.lower() in SOFT_PATCH_EXTS and (type(size) is not int or 0 < size <= PATCH_MAX):
            out.append({"id": f["id"], "name": stem, "file_name": name, "format": ext[1:].upper(),
                        "size": size if type(size) is int else 0, "md5": str(f.get("md5_hash") or "").lower()})
    return sorted(out, key=lambda p: (p["name"].lower(), p["format"]))


def _patch_target(library, rom, system):
    """The file EmulationStation starts for a game the app downloaded, when a patch beside it
    would be applied: one cart of a PATCH_SYSTEMS system, as it is or in an archive, on a box
    that starts the system with the core it was checked with. None otherwise."""
    if system not in PATCH_SYSTEMS or not isinstance(rom.get("id"), int) or rom["id"] <= 0 \
            or library.group_for(rom["id"]) or not library.downloaded(rom):
        return None
    path = _library.play_target(library, rom, system)[0]
    emulator, core, exts = PATCH_SYSTEMS[system]
    if not path or not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in exts + _ARCHIVES:
        return None
    # (asked for every page of a game on the box: nothing logged)
    return None if _saves.emulator_elsewhere(system, emulator, core, os.path.basename(path)) else path


def _noted_patch(library, rom):
    return (library.snapshot().get(str(rom.get("id"))) or {}).get("patch")


def patch_state(library, rom, system):
    """What stands for patching a game on the box, or None when a patch from RomM can't be
    used for it (not the app's download, a system or an emulator it wasn't checked with, not
    one cart): {"on": the name of the app's patch that's beside the game now, or None,
    "came": a patch beside it that came down with the game (it lies beside the game in RomM
    too: one of the game's own recorded files, still as the app wrote it; its path; the game is
    played with it, and the app puts no other), "theirs": a patch beside it that the app didn't
    put there (its path; while it's there the app puts none), "save": a save or state the game
    has here (its path), or None}. Reads folders: off the UI thread."""
    target = _patch_target(library, rom, system)
    if not target:
        return None
    stem = os.path.splitext(target)[0]
    rec = library.snapshot().get(str(rom["id"]))
    mine, game = _library.own_patch(rec), _library.owned_files(rec) or ()
    beside = [os.path.normpath(stem + e) for e in SOFT_PATCH_EXTS if os.path.lexists(stem + e)]
    on = mine in beside
    came = [p for p in beside if p != mine and p in game]
    theirs = [p for p in beside if p != mine and p not in game]
    return {"on": str((_noted_patch(library, rom) or {}).get("name") or "") if on else None,
            "came": came[0] if came else None,
            "theirs": theirs[0] if theirs else None,
            "save": _saves._in_the_way(system, target, [target])}


def _drop_own_patch(library, rom):
    """The app's own patch of a game taken off the box (only while it's the file it wrote) and
    out of its record. The path that went, or None."""
    rid = str(rom["id"])
    mine = _library.own_patch(library.snapshot().get(rid))
    if mine:
        os.remove(mine)

    def forget(inst):
        rec = inst.get(rid)
        if isinstance(rec, dict) and "patch" in rec:
            del rec["patch"]
    if _noted_patch(library, rom) is not None:
        library.update(forget)
    return mine


def apply_patch(api, library, rom, system, patch):
    """Put one of RomM's patches (romm_patches' record) beside the game under the game's name,
    in place of the app's own earlier one: (the path written or in the way, PATCH_ON /
    PATCH_THEIRS (a patch the app didn't put there is beside the game: nothing changed) /
    PATCH_CAME (the game came down with a patch of its own beside it: nothing changed) /
    PATCH_BAD (what RomM sent isn't the patch it lists) / PATCH_NOT (not a game a patch is put
    on)). Never over a file. Raises RommError, OSError, GameBusy (a game is running)."""
    _library.not_while_playing()
    st = patch_state(library, rom, system)
    if st is None:
        return None, PATCH_NOT
    if st["came"]:
        return st["came"], PATCH_CAME
    if st["theirs"]:
        return st["theirs"], PATCH_THEIRS
    ext = os.path.splitext(patch["file_name"])[1].lower()
    data = api.rom_file(patch["id"], patch["file_name"], PATCH_MAX)
    if (patch.get("size") and len(data) != patch["size"]) or not data.startswith(_PATCH_MAGIC[ext]) \
            or (patch.get("md5") and hashlib.md5(data).hexdigest() != patch["md5"]):
        _core.log("patches: %s isn't the patch RomM lists (%d bytes)" % (patch["file_name"], len(data)))
        return None, PATCH_BAD
    target = _patch_target(library, rom, system)
    if not target:
        return None, PATCH_NOT
    dest = os.path.splitext(target)[0] + ext
    _drop_own_patch(library, rom)
    if not _saves._write_new(dest, data):
        return dest, PATCH_THEIRS
    note = {"path": dest, "sig": _library.file_sig(dest), "name": patch["name"], "id": patch["id"]}

    def put(inst):
        rec = inst.get(str(rom["id"]))
        if isinstance(rec, dict):
            rec["patch"] = note
            return True
        return False
    if not library.update(put):           # (the game went meanwhile: no patch without its record)
        os.remove(dest)
        return None, PATCH_NOT
    _core.log("patches: %s on %s" % (patch["file_name"], dest))
    return dest, PATCH_ON


def remove_patch(library, rom, system):
    """Take the app's own patch off a game: (the path that went or None, PATCH_OFF). A patch
    the app didn't write stays. Raises OSError, GameBusy (a game is running)."""
    _library.not_while_playing()
    gone = _drop_own_patch(library, rom)
    if gone:
        _core.log("patches: %s taken off" % gone)
    return gone, PATCH_OFF
