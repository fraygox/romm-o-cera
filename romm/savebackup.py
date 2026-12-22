"""Saves made on the box, backed up to RomM (Back up my saves to RomM): the counterpart of saves.py.

Upload only. A game's save that changed since it was last sent goes to RomM as a new version in a
slot of this box's own; nothing in RomM is replaced or deleted, and the box's file is only read.
The games and files are the ones saves.py restores, by the same rules (SAVE_SYSTEMS, the box's own
emulator and core, one file that starts, no disc of a set), so what is backed up can come back.

What RomM does with it, seen live on 5.5.2 (2026-12-21): new bytes in a slot are a new version, the
newest 50 are kept (MAX_SAVES_PER_SLOT); the same bytes again make none, so sending again after an
answer that never came is harmless; other slots aren't touched. No device_id is sent: with one, a
slot somebody else wrote to answers 409 for good. A RomM before 5.1 has no slots and would write
over a save of the same name: never sent to (BACKUP_ROMM).
Every upload sets the game's last played in RomM to now, and RomM takes no play session older than
that: so plays are told first (plays.py), and a box's first look sends nothing, it only notes the
saves there are; so is a save older than its game's download, left from an earlier copy.
everything=True (Back up all saves now) sends those too.

An installed game's id is RomM's as it was then: at another server, or one set up anew, it is another
game's. So RomM is asked before each send, and a save goes only to a game of the same file name. What
was seen is kept by the save's path, whatever id or address its game has now.
"""
import hashlib
import json
import os
import re
import threading
import time

from . import core as _core, config as _config, es as _es, library as _library, plays as _plays, saves as _saves

BACKUP_ROMM = (5, 1)               # the first RomM whose saves have slots
BACKUP_SETTLED = 2                 # s a save must have lain unchanged: an emulator may still be writing it
BACKUP_AGAIN = 3600                # s before a save RomM failed on, or a token it refused, is tried again


def backup_state_path():
    return os.path.join(_core.DATA_DIR, "save-backup.json")


def backup_lock_path():
    return os.path.join(_core.DATA_DIR, "save-backup.lock")


def backup_state_load():
    """{"box": this box's own part of its slot's name, "server": RomM's address, "unscoped": the token
    (play_token_key) RomM lets write no saves, "told": the one the player was told that of,
    "refused": [a token RomM didn't take (401), until when it isn't tried], "looked": a first look was
    made, "saves": {path: {"sig": its file_sig, "md5", "rid": the game RomM has it under, "sent": when
    it went there, or None, "done": nothing is left to send (sent, brought from RomM, or blank),
    "wait": not tried again before}}}."""
    try:
        with open(backup_state_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = None
    got = got if isinstance(got, dict) else {}
    box, refused, seen = got.get("box"), got.get("refused"), got.get("saves")

    def word(k):
        return got[k] if isinstance(got.get(k), str) else None
    return {"box": box if isinstance(box, str) and re.fullmatch(r"[0-9a-f]{6}", box) else os.urandom(3).hex(),
            "id": word("id"), "server": word("server"), "unscoped": word("unscoped"), "told": word("told"),
            "refused": refused if isinstance(refused, list) and len(refused) == 2 and isinstance(refused[1], (int, float)) else None,
            "looked": got.get("looked") is True,
            "saves": {k: v for k, v in (seen if isinstance(seen, dict) else {}).items() if isinstance(v, dict)}}


def backup_state_save(state):
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(backup_state_path(), state)


def _backup_kept(state):
    """The state on disk is still this look's: not forgotten since (the setting off, and maybe on again)."""
    return backup_state_load()["id"] == state["id"]


_backup_state_lock = threading.Lock()       # what's forgotten isn't written back by a look under way (_backup_keep)


def _backup_keep(state):
    """Save a look's state, unless what it knew was forgotten since (_backup_kept): False, and nothing written."""
    with _backup_state_lock:
        if not _backup_kept(state):
            return False
        backup_state_save(state)
        return True


def backup_forget():
    """The setting is off: what was seen is forgotten, so turning it on again sends nothing from
    before. The slot's name stays: this box's versions go on in one place."""
    with _backup_state_lock:
        if not os.path.exists(backup_state_path()):
            return
        try:
            backup_state_save({"box": backup_state_load()["box"]})
        except OSError as e:
            _core.log("backup: %r" % e)


def backup_tell(token):
    """Whether the player is still to be told that this token may not write saves: True once a token,
    whoever found it out (the helper, with the app closed)."""
    key = _plays.play_token_key(token)
    try:
        with _core.try_lock(backup_lock_path()) as fd:
            state = backup_state_load()
            if fd is None or state["unscoped"] != key or state["told"] == key:
                return False
            backup_state_save(dict(state, told=key))
            return True
    except OSError as e:
        _core.log("backup: %r" % e)
        return False


def backed_up(rom_id):
    """When this box last sent RomM this game's save (seconds), or None. Reads a file: off the UI thread."""
    at = [v.get("sent") for v in backup_state_load()["saves"].values() if v.get("rid") == rom_id]
    return max([t for t in at if isinstance(t, (int, float)) and t > 0], default=None)


def _blank_save(system, data):
    """Nothing in it yet: one byte all through, or a PlayStation card with no block in use. Left out:
    the newest save is the one a restore takes."""
    if len(set(data)) <= 1:
        return True
    return system == "psx" and data[:2] == b"MC" and not any(data[128 * n] & 0xF0 == 0x50 for n in range(1, 16))


def _backup_name(path):
    """The file's name for RomM, short enough for the time RomM adds to it."""
    stem, ext = os.path.splitext(os.path.basename(path))
    return stem.encode("utf-8", "replace")[:200].decode("utf-8", "ignore").rstrip() + ext


def _backup_files(library):
    """[(system, save path, [(rom id, installed record)])] for every save this box's emulator wrote
    for a game of the app's, where saves.py would put one. Several records can be one file (RomM gave
    the game a new id, or two versions have one name): the one downloaded last first."""
    out, conf, there = {}, None, {}
    for system in _saves.SAVE_SYSTEMS:
        try:
            names = os.listdir(os.path.join(_core.SAVES_ROOT, system))
        except OSError:
            names = []
        there[system] = {n for n in names if n.lower().endswith(_saves.SAVE_EXTS.get(system, _saves.SAVE_EXT))}
    snap = library.snapshot()
    for rid in sorted((r for r in snap if r.isdigit()), key=int):
        rec = snap[rid]
        system = rec.get("system") if isinstance(rec, dict) else None
        if not isinstance(system, str) or not there.get(system) or rec.get("group"):
            continue
        game, _files = _saves._game_files(system, library.paths_for({"id": int(rid), "fs_name": rec.get("fs_name")}, system))
        if not game:
            continue
        name = os.path.splitext(os.path.basename(game))[0] + _saves.SAVE_EXTS.get(system, _saves.SAVE_EXT)
        path = os.path.join(_core.SAVES_ROOT, system, name)
        if name not in there[system] or not _save_sized(system, path):
            continue
        conf = _es.batocera_conf() if conf is None else conf
        if not _saves._why_not_this_box(system, os.path.basename(game), conf):
            out.setdefault(path, (system, path, []))[2].append((int(rid), rec))
    for _system, _path, owners in out.values():
        owners.sort(key=lambda o: (str(o[1].get("when") or ""), o[0]), reverse=True)
    return list(out.values())


def _save_sized(system, path):
    """A file as big as a save of the system can be."""
    try:
        size = os.path.getsize(path) if os.path.isfile(path) and not os.path.islink(path) else 0
    except OSError:
        return False
    return size == _saves.PSX_CARD if system == "psx" else 0 < size <= _saves.SAVE_LIMITS.get(system, _saves.SAVE_MAX)


def _read_save(system, path):
    """(the save's file_sig, its bytes), whole and at rest; (None, None) when it changes under the reading."""
    sig = _library.file_sig(path)
    if 0 <= time.time() - sig[2] / 1e9 < BACKUP_SETTLED:
        time.sleep(BACKUP_SETTLED)
        sig = _library.file_sig(path)
    if not _save_sized(system, path):
        return None, None
    with open(path, "rb") as f:
        data = f.read()
    return (sig, data) if len(data) == sig[0] and _library.file_sig(path) == sig else (None, None)


def _before_download(sig, owners):
    """The save is older than every download of its game: an earlier copy's, not played since."""
    whens = []
    for _rid, rec in owners:
        try:
            whens.append(time.mktime(time.strptime(rec.get("when") or "", "%Y-%m-%d %H:%M:%S")))
        except (TypeError, ValueError, OverflowError):
            return False
    return sig[2] / 1e9 < min(whens)


def _still_its_game(api, rid, rec):
    """RomM's game of this id is the one the record is of (by its file name), and still there."""
    try:
        rom = api.rom(rid)
    except _core.RommError as e:
        if getattr(e, "status", None) == 404:
            return False
        raise
    mine = _core.name_key(rec.get("fs_name"))
    return bool(mine) and _core.name_key(rom.get("fs_name")) == mine


def _slots_there(api):
    m = re.match(r"(\d+)\.(\d+)", api.server_version() or "")
    return None if not m else (int(m.group(1)), int(m.group(2))) >= BACKUP_ROMM


def backup_round(cfg, api, library, everything=False, now=None, taken=None):
    """One look: send RomM the saves that changed since the last one. Off the UI thread; never
    raises for RomM or ES being away. Returns (what, saves sent): what is
      "off"        the setting is off (what was seen is forgotten) or no server is set
      "playing"    a game runs, or ES can't be asked: nothing read
      "busy"       another look is under way (the app's and the helper's)
      "unscoped"   RomM lets this token write no saves: nothing is sent till it's paired again; what
                   changes meanwhile is sent then
      "old"        this RomM keeps no versions of saves
      "down"       RomM couldn't be told of all of them: the rest waits for a later look
      "ok"         done (sent may be 0; a save whose game RomM doesn't have stays here)
    taken: a set that gets the id of each game RomM took a save of, whatever this look comes to."""
    if not _config.config_value(cfg, "backup_saves"):
        backup_forget()
        return "off", 0
    token = _config.config_value(cfg, "token")
    if not (api.base and token):
        return "off", 0
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    with _core.try_lock(backup_lock_path()) as fd:
        if fd is None:
            return "busy", 0
        return _backup_look(api, library, _plays.play_token_key(token), everything,
                            time.time() if now is None else now, set() if taken is None else taken)


def _backup_look(api, library, key, everything, now, taken):
    if _es.es_running_game() != "":
        return "playing", 0
    state = backup_state_load()
    seen, first, slots, sent, late = state["saves"], not state["looked"], None, 0, False
    if state["server"] != api.base:
        # moved, or another RomM: what changed and wasn't sent still is to be (to the same game only);
        # what was sent went to the old address, so Back up all saves now sends it here
        for v in seen.values():
            if v.get("sent") or v.get("no"):
                v.update(sent=None, done=False)
            if v.pop("no", None):
                v.update(sig=None, md5=None)          # (the other RomM didn't have its game: this one may)
            v.pop("wait", None)
        state.update(server=api.base, unscoped=None, refused=None)
    if state["unscoped"] == key:
        return "unscoped", 0
    if state["refused"] and state["refused"][0] == key and now < state["refused"][1] and not everything:
        return "down", 0
    if not state["id"]:                  # a first look: known by it from here on (_backup_kept)
        state["id"] = os.urandom(8).hex()
        try:
            backup_state_save(state)
        except OSError as e:
            _core.log("backup: nothing sent: %r" % e)
            return "down", 0

    def end(what):
        if not _config.config_value(_config.load_config(), "backup_saves"):
            backup_forget()              # switched off while this look was under way
            return "off", sent
        try:
            if not _backup_keep(state):
                return "off", sent       # off and on again meanwhile: what this look knew is from before
        except OSError as e:
            _core.log("backup: %r" % e)
            return "down", sent
        return what, sent

    for system, path, owners in _backup_files(library):
        was, name = seen.get(path) or {}, os.path.basename(path)
        try:
            if was.get("sig") == _library.file_sig(path) and (was.get("done") or not everything):
                continue
            if now < (was.get("wait") or 0) and not everything:
                late = True
                continue
            sig, data = _read_save(system, path)
        except OSError as e:
            _core.log("backup %s: %r" % (name, e))
            continue
        if sig is None:
            late = True
            continue
        md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
        if was.get("md5") == md5 and (was.get("done") or not everything):
            was["sig"] = sig             # written again, the same
            continue
        brought = any(isinstance(r.get("save"), dict) and r["save"].get("path") == path and r["save"].get("sig") == sig
                      for _rid, r in owners)
        fresh = {"sig": sig, "md5": md5, "rid": None, "sent": None, "done": brought or _blank_save(system, data)}
        if fresh["done"] or (not everything and (first or (not was and _before_download(sig, owners)))):
            seen[path] = fresh
            continue
        if slots is None:
            slots = _slots_there(api)
            if not slots:
                return end("down" if slots is None else "old")
        if not _config.config_value(_config.load_config(), "backup_saves"):
            return end("off")            # switched off meanwhile
        try:
            if not _backup_keep(state):
                return "off", sent       # (and on again)
            # (saved before each send: a disk too full to note what was sent would have it sent again and again)
        except OSError as e:
            _core.log("backup: nothing sent: %r" % e)
            return "down", sent
        try:
            rid = next((r for r, rec in owners if _still_its_game(api, r, rec)), None)
            if rid is None:
                _core.log("backup %s: RomM no longer has its game" % name)
                seen[path] = dict(fresh, no=True)
                continue
            if _es.es_running_game() != "":              # (asking RomM for the game took a moment)
                return end("playing")
            if not _backup_kept(state):                  # (or switched off meanwhile, and maybe on again)
                return end("off")
            api.save_send(rid, _saves.SAVE_SYSTEMS[system][2][0], "Batocera %s" % state["box"], _backup_name(path), data, md5)
        except _core.RommError as e:
            st = getattr(e, "status", None)
            _core.log("backup %s: %s" % (name, e))
            if st == 403:
                state["unscoped"] = key
                return end("unscoped")
            if st == 401:
                state["refused"] = [key, now + BACKUP_AGAIN]
                return end("down")
            if st in (None, 429, 502, 503, 504):
                return end("down")       # RomM is away: no use asking for the next
            if st in (400, 404, 413, 422):       # RomM won't have this one: not again till it changes
                seen[path] = dict(fresh, no=True)
            else:                        # it failed on this one: the others go on
                seen[path], late = dict(was, wait=now + BACKUP_AGAIN), True
            continue
        seen[path] = dict(fresh, rid=rid, sent=now, done=True)
        sent += 1
        taken.add(rid)
        _core.log("backup %s: sent to RomM (%d bytes)" % (name, len(data)))
        if _es.es_running_game() != "":
            return end("playing")
    state["looked"] = True
    return end("down" if late else "ok")


def backup_waiting(library):
    """How many saves Back up all saves now would send. Reads folders: off the UI thread."""
    seen, n = backup_state_load()["saves"], 0
    for _system, path, _owners in _backup_files(library):
        was = seen.get(path) or {}
        try:
            n += not (was.get("done") and was.get("sig") == _library.file_sig(path))
        except OSError:
            continue
    return n
