"""Patches RomM keeps with a game (RomM 5.5's "patch" files: a patch/ folder of a game's
folder, or a patch file among its hacks or translations), played without changing the game:
RetroArch applies a patch that lies beside the game under the game's own name each time the
game starts ("soft-patching"), so a hack or a translation costs kilobytes and the game's file
stays as RomM has it.

The file the app puts there is the app's own: noted in the game's install record ("patch":
its path, what told it apart when written, RomM's name for it), deleted with the game, and
never written over a patch that was already there. One patch a game.

What holds at every step, and after a stop or a failure at any of them:
 1. The app never deletes or writes over a file it didn't make. Its own is the file the record
    notes by what file_sig told of it once it was written whole (library.noted_file), never a
    file known by its name alone.
 2. No patch of the app's has the game's name (where RetroArch finds it) without the record
    already noting that very file.
 3. No part of a patch ever has the game's name: the bytes are written whole and made durable
    somewhere else, and the finished file is given the name in one step.
 4. A stop anywhere leaves the patch that was on, or the new one, and at most files RetroArch
    takes for nothing: ones the record notes, cleared by the game's next patch change or with
    the game, or one no record notes, which stays for good (never guessed at by its name).
 5. A change that fails keeps the patch that was on.

How: the bytes are staged as a new file (_stage_folders: in the app's own data when the game
is on the same drive, so nothing unfinished is in the owner's folders; else in the game's
folder under a name RetroArch matches to no game). Only then, whole and durable, does the
record note the change: "next", the name the file will have, where it's staged, and what tells
that one file apart, which it keeps when it's given the name (a hard link, or a rename: same
file). Then it gets the name: by a step that never replaces a file (core.publish_new), or, when
the app's own earlier patch has that very name, by swapping names with it in one step
(_swap_in), after which what came out is told: the earlier patch goes, anything else gets its
name back. Last, _settle: the earlier patch under another name goes,
"next" becomes the note, the staged name is cleared. No file is ever removed by its name after
a look at it (another program could put its own there in between): it's moved out to a hidden
name first, told there, and deleted there or put back, never over a file (library.remove_own). _settle is also all there is to do after a
stop, so it runs before every change: a "next" that has the game's name is finished, one that
hasn't is dropped with what it staged, and a file that won't go keeps its note (the change
asked for then fails: nothing is noted over it). The one file no record notes is a staged one
whose writing a power cut stopped before the record was written; it's left where it is. One
change at a time a game (_game_lock).

Checked on Batocera 44 through EmulationStation (docs/development.md, "Patches"): the systems
and cores of PATCH_SYSTEMS, a cart as it is or in a .zip/.7z, the patch named after the file
EmulationStation starts (the archive's name, not the cart's inside it)."""
import contextlib
import errno
import hashlib
import os
import re
import threading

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
PATCH_UNCHECKED = "nosum"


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


def patch_checked(patch):
    """RomM lists a checksum for this patch (romm_patches' record), so what it sends can be told
    as the patch it lists. One it lists none for (RomM's hash calculation turned off) is never
    put on, and never fetched."""
    return bool(_PATCH_MD5.fullmatch(str(patch.get("md5") or "")))


def _patch_target(library, rom, system):
    """The file EmulationStation starts for a game the app downloaded, when a patch beside it
    would be applied: one cart of a PATCH_SYSTEMS system, as it is or in an archive, on a box
    that starts the system with the core it was checked with. None otherwise."""
    if system not in PATCH_SYSTEMS or not isinstance(rom.get("id"), int) or rom["id"] <= 0 \
            or library.group_for(rom["id"]):
        return None
    mine = library.downloaded(rom)
    if not mine and not _game_as_recorded(library, rom):
        return None                                  # (before the box's systems are read for a game that isn't the app's)
    path = _library.play_target(library, rom, system)[0]
    emulator, core, exts = PATCH_SYSTEMS[system]
    if not path or not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in exts + _ARCHIVES:
        return None
    if not mine and not _game_as_recorded(library, rom, path):
        return None
    # (asked for every page of a game on the box: nothing logged)
    return None if _saves.emulator_elsewhere(system, emulator, core, os.path.basename(path)) else path


def _noted_patch(library, rom):
    return (library.snapshot().get(str(rom.get("id"))) or {}).get("patch")


def _game_as_recorded(library, rom, path=None):
    """The file path (None: any file) of a game's record is still the one the app downloaded, by
    the rule its patch is told by (library.same_patch_file): on a drive that numbers its files
    anew, where no game reads as the app's download after a restart (Library.downloaded), a game
    it did download keeps its patches. Only whether a patch may lie beside the game hangs on it:
    what the app may delete or replace of the game itself doesn't."""
    files = (library.snapshot().get(str(rom.get("id"))) or {}).get("files")
    if not isinstance(files, dict):
        return False
    for p, sig in files.items():
        try:
            if (path is None or os.path.normpath(p) == os.path.normpath(path)) and _library.same_patch_file(p, sig):
                return True
        except (OSError, TypeError):
            pass
    return False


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
    mine, game = _library.patch_files(rec), _library.owned_files(rec) or ()
    beside = [os.path.normpath(stem + e) for e in SOFT_PATCH_EXTS if os.path.lexists(stem + e)]
    on = next((n for n in _library._patch_notes(rec) if _library.noted_file(rec, n) in beside), None)
    came = [p for p in beside if p not in mine and p in game]
    theirs = [p for p in beside if p not in mine and p not in game]
    return {"on": str(on.get("name") or "") if on else None,
            "came": came[0] if came else None,
            "theirs": theirs[0] if theirs else None,
            "save": _saves._in_the_way(system, target, [target])}


_PATCH_MD5 = re.compile(r"[0-9a-f]{32}")
_LOCKS, _LOCKS_GUARD = {}, threading.Lock()

def _game_lock(rom):
    """The lock a game's patch is changed under: putting one on and taking it off never
    overlap for one game (two at once each wrote a file, the record remembering one)."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(rom.get("id")), threading.Lock())


def patch_busy(rom):
    """A patch of this game is being put on or taken off right now."""
    return _game_lock(rom).locked()


def _stage_folders(dest):
    """Where a patch for dest may be staged, best first: the app's own folder for it when it's
    on the drive dest is on (a file there can be given a name beside the game as the file it
    is), then the game's folder."""
    return _library.stage_folders(dest)


def _stage(folder, rid, data):
    """data written whole and durable as a new file of folder, under a name nothing had and
    RetroArch matches to no game: (its path, what tells it apart). Nothing is left of a write
    that failed."""
    tmp = os.path.join(folder, ".romm-patch-%s-%s.tmp" % (rid, os.urandom(6).hex()))
    _core.new_file(tmp, data)
    return tmp, _library.file_sig(tmp)


def _unstage(tmp, sig):
    """Remove a file this call staged, while it's still that file."""
    with contextlib.suppress(OSError):
        _library.remove_own(tmp, sig)


def _swap_in(tmp, dest, sig):
    """Give the staged file tmp the name dest in place of the app's own earlier patch there (sig:
    what the record tells that one by), and never in place of any other file: the two swap
    names in one step (core.exchange_files), and only then is what came out told: the app's
    earlier patch goes; another program's file, put there at any moment before, gets its name
    back (False, as when something is in the way). A drive that answers "swapped" and wrote the
    new one over the other instead: the change is done ("rename"). On a drive with no such swap the earlier
    one is moved out first (library.take_own), the new one given the name only if nothing has
    it, and the earlier one put back when that can't be done (None)."""
    got = _core.exchange_files(tmp, dest)
    if got == "replaced":
        # the drive said "swapped" and wrote the new one over what had the name (exfat-fuse does):
        # the new patch is on, nothing has the staged name, and what it took the place of, told
        # as the app's own a moment before (the caller's), is gone. Done, and the drive is asked
        # for no swap again (core.exchange_files): the next change moves the earlier one out first
        _core.log("patches: this drive put %s in place by writing over the app's earlier patch" % dest)
        return "rename"
    if got:
        try:
            mine = _library.same_patch_file(tmp, sig)
        except OSError:
            mine = False
        if not mine:
            _core.exchange_files(tmp, dest)
            return False
        with contextlib.suppress(OSError):   # (it won't go: still told by its note, _settle's to clear)
            os.remove(tmp)
        return "rename"
    aside = _library.take_own(dest, sig)
    if not aside:
        return False
    try:
        how = _core.publish_new(tmp, dest)
    except BaseException:
        _library.put_back(aside, dest)
        raise
    if how is None:
        _library.put_back(aside, dest)
        return None
    # the new one has the name, or another program took it meanwhile (theirs now): the earlier one goes
    try:
        os.remove(aside)
    except OSError as e:
        _core.log("patches: the earlier patch of %s stays as %s (%r)" % (dest, aside, e))
    return how


def _publish(tmp, dest, over=None):
    """Give the staged file the name dest: only if nothing has it (core.publish_new: "link" or
    "rename"; False when something was in the way; None when this drive can do it in no one
    step), or, over given (what the record tells the app's own earlier patch of that very name
    by), in place of that file and no other (_swap_in)."""
    return _swap_in(tmp, dest, over) if over else _core.publish_new(tmp, dest)


def _set_note(library, rid, was, new):
    """A game's patch note changed from was to new (None: none), only while it's still was.
    True when it's written."""
    def put(inst):
        rec = inst.get(rid)
        if not isinstance(rec, dict) or rec.get("patch") != was:
            return False
        if new is None:
            rec.pop("patch", None)
        else:
            rec["patch"] = new
        return True
    return was == new or bool(library.update(put))


def _settle(library, rid):
    """Bring a game's patch files and its note to rest (the last steps of a change, and all of
    what a stop left to do): a "next" that has the game's name becomes the note, the app's
    earlier patch under another name going first (it won't go: the new one is taken back, and
    the earlier stays the patch); a "next" that hasn't is dropped; what either staged is
    removed. Only files the note tells as the app's (library.noted_file), and one that won't go
    stays noted: OSError then, with the rest done."""
    rec = library.snapshot().get(rid)
    note = rec.get("patch") if isinstance(rec, dict) else None
    if not isinstance(note, dict):
        return
    keep = {k: v for k, v in note.items() if k != "next"}
    new, nxt, err = keep, note.get("next"), None
    if isinstance(nxt, dict):
        there, old = _library.noted_file(rec, nxt), _library.noted_file(rec, keep)
        if there and old and old != there:
            try:
                _library.remove_own(old, keep["sig"])
            except OSError as e:
                _library.remove_own(there, nxt["sig"])       # (it won't go either: both stay noted, tried again next time)
                there, err = None, e
        if there:
            new = dict(nxt)
        else:
            try:
                tmp = _library.noted_file(rec, nxt, "staged")
                if tmp:
                    _library.remove_own(tmp, nxt["sig"])
            except OSError as e:
                new, err = dict(keep, next=nxt), err or e
    if "staged" in new:                      # (the note that stands: its patch under the name it was staged as)
        try:
            # (and the earlier patch, which a change to one of the very same name swaps out to there)
            for sig in (new.get("sig"), keep.get("sig")):
                tmp = _library.noted_file(rec, {"staged": new["staged"], "sig": sig}, "staged")
                if tmp:
                    _library.remove_own(tmp, sig)
            new = {k: v for k, v in new.items() if k != "staged"}
        except OSError as e:
            err = err or e
    _set_note(library, rid, note, new if new.get("path") or new.get("next") else None)
    if err:
        raise err


def _drop_own_patch(library, rom):
    """The app's own patch of a game taken off the box (only while it's the file it wrote) and
    out of its record, with what a change cut short left. The path that went, or None."""
    rid = str(rom["id"])
    _settle(library, rid)
    rec = library.snapshot().get(rid)
    note, mine = _noted_patch(library, rom), _library.own_patch(rec)
    if mine:
        sig = next(n["sig"] for n in _library._patch_notes(rec) if _library.noted_file(rec, n) == mine)
        if not _library.remove_own(mine, sig):   # (one that won't go keeps its note: asked again, it's tried again)
            mine = None                          # (another file by now: it stays)
    if note is not None:
        try:
            _set_note(library, rid, note, None)
        except (_core.RommError, OSError) as e:      # (a note of a file that isn't there reads as no patch)
            _core.log("patches: the note of %s not dropped: %r" % (rid, e))
    return mine


def apply_patch(api, library, rom, system, patch):
    """Put one of RomM's patches (romm_patches' record) beside the game under the game's name,
    in place of the app's own earlier one: (the path written or in the way, PATCH_ON /
    PATCH_THEIRS (a patch the app didn't put there is beside the game: nothing changed) /
    PATCH_CAME (the game came down with a patch of its own beside it: nothing changed) /
    PATCH_UNCHECKED (RomM lists no checksum for it: nothing is fetched) / PATCH_BAD (what RomM
    sent isn't the patch it lists: its MD5, its size when listed, the format's first bytes) /
    PATCH_NOT (not a game a patch is put on)). Never over a file. Raises RommError, OSError, GameBusy (a game is running)."""
    _library.not_while_playing()
    with _game_lock(rom):
        return _apply(api, library, rom, system, patch)


def _patch_refused(library, rom, system):
    """Why a patch isn't put on a game as the box is now, as apply_patch answers, or None."""
    st = patch_state(library, rom, system)
    if st is None:
        return None, PATCH_NOT
    if st["came"]:
        return st["came"], PATCH_CAME
    if st["theirs"]:
        return st["theirs"], PATCH_THEIRS
    return None


def _apply(api, library, rom, system, patch):
    _settle(library, str(rom.get("id")))            # what an earlier change left (it won't go: nothing is changed)
    no = _patch_refused(library, rom, system)       # (before anything is fetched)
    if no:
        return no
    if not patch_checked(patch):                    # (what it sent couldn't be told as the patch it lists)
        _core.log("patches: RomM lists no checksum for %s: not fetched" % patch["file_name"])
        return None, PATCH_UNCHECKED
    ext = os.path.splitext(patch["file_name"])[1].lower()
    data = api.rom_file(patch["id"], patch["file_name"], PATCH_MAX)
    # what RomM sent is the patch it lists: its checksum, its size when listed, and the format's first bytes
    md5 = str(patch.get("md5") or "")
    if hashlib.md5(data, usedforsecurity=False).hexdigest() != md5 or not data.startswith(_PATCH_MAGIC[ext]) \
            or (patch.get("size") and len(data) != patch["size"]):
        _core.log("patches: %s isn't the patch RomM lists (%d bytes)" % (patch["file_name"], len(data)))
        return None, PATCH_BAD
    # the box as it is now the patch is here: a game started, deleted or given a patch meanwhile
    _library.not_while_playing()
    no = _patch_refused(library, rom, system)
    target = None if no else _patch_target(library, rom, system)
    if not target:
        return no or (None, PATCH_NOT)
    rid = str(rom["id"])
    dest = os.path.normpath(os.path.splitext(target)[0] + ext)
    was = _noted_patch(library, rom)
    old = _library.own_patch(library.snapshot().get(rid))
    for folder in _stage_folders(dest):
        tmp, sig = _stage(folder, rid, data)             # (it can't be written: nothing has changed)
        nxt = {"path": dest, "sig": sig, "name": patch["name"], "id": patch["id"], "staged": tmp}
        note = dict(was if isinstance(was, dict) else {}, next=nxt)
        try:
            if not _set_note(library, rid, was, note):
                _unstage(tmp, sig)
                return None, PATCH_NOT                   # (the game went meanwhile: no patch without its record)
        except BaseException:
            _unstage(tmp, sig)
            raise
        # noted: from here on what's staged is cleared by its note alone (_settle)
        try:
            # the app's earlier patch under this very name: the new one takes its place in one step
            # (told as the app's own only once it's out from under the name: _swap_in)
            done = _publish(tmp, dest, over=was["sig"] if old == dest and isinstance(was, dict) else None)
        except OSError as e:
            gone = _noted_patch(library, rom) != note    # the game was deleted meanwhile, and what was staged with it
            _settle(library, rid)
            if isinstance(e, FileNotFoundError) and gone:
                return None, PATCH_NOT
            if e.errno == errno.EXDEV and folder != os.path.dirname(dest):
                continue                                 # (not one drive after all: staged beside the game instead)
            raise
        break
    if _noted_patch(library, rom) != note:
        # the game was deleted while the patch got its name: no patch without its record
        for p in (dest, tmp):
            _unstage(p, sig)
        return None, PATCH_NOT
    try:
        _settle(library, rid)
    except (_core.RommError, OSError) as e:              # (RommError: the record can't be read to write the last note)
        if not done or _library.own_patch(library.snapshot().get(rid)) != dest:
            raise                                        # (the earlier patch wouldn't go: it's still the one that's on)
        _core.log("patches: %s is on; what was staged for it stays noted (%r)" % (dest, e))
    if not done:
        if done is None:
            # neither a hard link nor a rename that won't replace on this drive: not written
            # straight under the game's name, where a stop midway would leave RetroArch part of a patch
            _core.log("patches: this drive can't put a whole file under a new name in one step: %s not put on" % dest)
            return None, PATCH_NOT
        return dest, PATCH_THEIRS
    _core.log("patches: %s on %s" % (patch["file_name"], dest))
    return dest, PATCH_ON


def remove_patch(library, rom, system):
    """Take the app's own patch off a game: (the path that went or None, PATCH_OFF). A patch
    the app didn't write stays. Raises OSError, GameBusy (a game is running)."""
    _library.not_while_playing()
    with _game_lock(rom):
        gone = _drop_own_patch(library, rom)
    if gone:
        _core.log("patches: %s taken off" % gone)
    return gone, PATCH_OFF
