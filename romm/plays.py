"""What was played on this box, told to RomM (Settings: Tell RomM what I play; RomM 5.5+).

EmulationStation keeps, per game, how often it was played (playcount), for how long in all
(gametime, seconds) and when last (lastplayed). A look reads those for the games this app put on
the box (installed.json) and compares them with what the last look saw (play-sync.json): a game
whose gametime grew was played since, and RomM gets one play session for the growth, then its
last played is set. A game seen for the first time only sets where it starts from, so years of
earlier play are never sent as one made-up session; a game whose session couldn't be sent keeps
its old numbers and is sent at a later look.

The app looks at each connect (App.play_sync_now), and rb_watch.py while the app is closed and
no game is played, when a gamelist changed (gamelists_signature) and not more often than every
PLAY_SYNC_GAP seconds. Never while a game runs: ES only writes a game's numbers once it ends."""
import datetime
import hashlib
import json
import os
import time

from . import core as _core, config as _config, es as _es, compare as _compare

PLAY_SYNC_GAP = 180           # seconds: the helper looks no more often than this
PLAY_BATCH = 100              # sessions RomM takes in one call
# A game's play time in ES falling is believed only once it has stayed low this long (seconds):
# after a conversion ES lists the new file bare for a while, then rb_finalize carries the old
# file's history over, and that history is not a play
PLAY_DROP_AFTER = 1800
# ES's journal: a file per game changed since gamelist.xml was written (as rb_finalize reads it)
PLAY_ES_JOURNAL = os.path.join(_core.USERDATA, "system", "configs", "emulationstation", "recovery")


def play_state_path():
    return os.path.join(_core.DATA_DIR, "play-sync.json")


def play_lock_path():
    return os.path.join(_core.DATA_DIR, "play-sync.lock")


def play_state_load():
    """{"server": RomM's address, "games": {rom id: {"playcount", "gametime"}}, "unscoped": the
    token (play_token_key) RomM refused this to, or None, "pending": [{"rid", "session", "cur"}]
    sessions sent whose answer never came (sent again unchanged, so RomM knows them)}. Missing or
    unreadable: nothing seen yet."""
    try:
        with open(play_state_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = None
    got = got if isinstance(got, dict) else {}
    games = got.get("games") if isinstance(got.get("games"), dict) else {}
    pending = [p for p in got.get("pending") or [] if isinstance(p, dict) and isinstance(p.get("rid"), str)
               and isinstance(p.get("session"), dict) and isinstance(p.get("cur"), dict)] \
        if isinstance(got.get("pending"), list) else []
    return {"server": got.get("server") if isinstance(got.get("server"), str) else None,
            "unscoped": got.get("unscoped") if isinstance(got.get("unscoped"), str) else None,
            "pending": pending,
            "games": {k: _play_seen(v) for k, v in games.items() if isinstance(k, str) and isinstance(v, dict)}}


def _play_seen(v):
    """A game's numbers as last seen, with a fall in its play time not yet believed ("drop": the
    lower time, "drop_at": when it was first seen): PLAY_DROP_AFTER."""
    out = {"playcount": _play_num(v.get("playcount")), "gametime": _play_num(v.get("gametime"))}
    if isinstance(v.get("drop"), int) and isinstance(v.get("drop_at"), (int, float)):
        out.update(drop=_play_num(v["drop"]), drop_at=v["drop_at"])
    return out


def _play_num(v):
    return v if isinstance(v, int) and v >= 0 else 0


def play_state_save(state):
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(play_state_path(), state, sync=False)


def play_forget():
    """The setting is off: forget what was seen, so turning it on again sends nothing from before."""
    try:
        os.remove(play_state_path())
    except FileNotFoundError:
        pass
    except OSError as e:
        _core.log("plays: %r" % e)


def _play_on():
    """The setting as saved now (a look holds the settings it started with)."""
    return bool(_config.load_config().get("play_sync", _config.DEFAULT_CONFIG["play_sync"]))


def play_token_key(token):
    """A short fingerprint of the token (the token itself is never written here)."""
    return hashlib.sha256((token or "").strip().encode("utf-8", "replace")).hexdigest()[:16]


def gamelists_signature():
    """What changes when ES writes a game's numbers: each system's gamelist.xml and ES's journal
    beside them. A few dozen stat calls: cheap enough for the idle helper."""
    out = []
    try:
        systems = sorted(os.listdir(_core.ROMS_ROOT))
    except OSError:
        systems = []
    for n in systems:
        try:
            st = os.stat(os.path.join(_core.ROMS_ROOT, n, "gamelist.xml"))
        except OSError:
            continue
        out.append((n, st.st_mtime_ns, st.st_size))
    for dp, dirs, files in os.walk(PLAY_ES_JOURNAL):
        dirs.sort()
        for f in sorted(files):
            try:
                st = os.stat(os.path.join(dp, f))
            except OSError:
                continue
            out.append((os.path.join(dp, f), st.st_mtime_ns, st.st_size))
    return tuple(out)


def _iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()


def play_session(rom_id, lastplayed, grew, now=None):
    """RomM's session for grew seconds of play that ended at ES's lastplayed.

    ES's lastplayed is when the game ENDED: batocera-emulationstation's FileData::launchGame sets
    playcount, gametime and lastplayed (to now) after the emulator's command returns. That is from
    reading its source, not checked on a box here. Plays between two looks come as one session
    ending at the last one's end. No usable lastplayed: it ended by now."""
    now = time.time() if now is None else now
    end = _es.lastplayed_seconds(lastplayed) if lastplayed else None
    end = min(now, end) if end else now
    return {"rom_id": int(rom_id), "start_time": _iso(end - grew), "end_time": _iso(end), "duration_ms": int(grew) * 1000}


def played_numbers(library):
    """ES's numbers for every game the app put on the box: (rom id, {"playcount", "gametime"}, ES's
    lastplayed), with None for the numbers of a game that isn't on the box right now, that ES doesn't
    list (yet), or when ES can't be asked. ES is asked anew, once per system."""
    stats, claimed, snap = {}, set(), library.snapshot()
    for rid in sorted(snap, key=lambda r: (not r.isdigit(), int(r) if r.isdigit() else 0)):
        rec = snap[rid]
        system = rec.get("system") if isinstance(rec, dict) else None
        if not (isinstance(system, str) and system and rid.isdigit()):
            continue
        if system not in stats:
            stats[system] = _compare.play_stats(system, max_age=0)
        # (claimed: a disc set's playlist is on each disc's record; its play is the first disc's)
        got = _compare.play_records(library, {"id": int(rid), "fs_name": rec.get("fs_name")}, system,
                                    stats[system], claimed)
        if got is None or not got[1] or not got[0]:
            yield rid, None, ""
            continue
        yield (rid, {"playcount": sum(r["playcount"] for r in got[0]), "gametime": sum(r["gametime"] for r in got[0])},
               max(r["lastplayed"] for r in got[0]))


def play_sync_round(cfg, api, library, now=None):
    """One look: tell RomM what was played since the last one. Off the UI thread; never raises
    for RomM or ES being away. Returns (what, sessions sent): what is
      "off"        the setting is off (what was seen is forgotten) or no server is set
      "playing"    a game runs, or ES can't be asked: nothing read, nothing changed
      "busy"       another look is under way (the app's and the helper's)
      "unscoped"   RomM doesn't let this token write game data: nothing is sent till it's paired again
      "old"        this RomM keeps no play sessions: what was seen is kept, nothing sent
      "down"       RomM couldn't be told: the plays wait for the next look
      "ok"         done (sessions sent may be 0)"""
    if not cfg.get("play_sync", _config.DEFAULT_CONFIG["play_sync"]):
        play_forget()
        return "off", 0
    token = _config.config_value(cfg, "token")
    if not (api.base and token):
        return "off", 0
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    with _core.try_lock(play_lock_path()) as fd:
        if fd is None:
            return "busy", 0
        state = play_state_load()
        key = play_token_key(token)
        if state["unscoped"] == key:
            return "unscoped", 0
        running = _es.es_running_game()
        if running is None or running:
            return "playing", 0
        same = state["server"] == api.base
        old = state["games"] if same else {}
        did = cfg.get("device_id") or None
        t = time.time() if now is None else now

        def send(part):
            """RomM's answers for part ([(rid, session, cur)]), or the word for why not."""
            try:
                return api.play_sessions_send(did, [s for _, s, _ in part])
            except _core.RommError as e:
                st = getattr(e, "status", None)
                if st == 403:
                    _core.log("plays: RomM doesn't let this token write game data; not told till it's paired again")
                    return "unscoped"
                if st in (404, 405):
                    _core.log("plays: RomM keeps no play sessions here (%s)" % e)
                    return "old"
                _core.log("plays: %s" % e)
                return "down"

        def take(part, res, into):
            n = 0
            for i, (rid, _, cur) in enumerate(part):
                if res.get(i) in ("created", "duplicate"):
                    into[rid] = cur
                    n += 1
                elif res.get(i) == "error":
                    _core.log("plays: RomM didn't take the session of game %s" % rid)
                    into[rid] = cur          # (a game RomM doesn't have any more): not sent again and again
            return n

        sent = 0
        # sessions sent last time whose answer never came: the same ones again (RomM answers
        # "duplicate" for those it has), before anything is worked out from the numbers
        waiting = [(p["rid"], p["session"], _play_seen(p["cur"])) for p in state["pending"]] if same else []
        for i in range(0, len(waiting), PLAY_BATCH):
            res = send(waiting[i:i + PLAY_BATCH])
            if res == "unscoped":
                play_state_save({"server": api.base, "unscoped": key, "games": {}})
                return "unscoped", sent
            if res == "down":
                return "down", sent
            if res == "old":
                old.update({rid: cur for rid, _, cur in waiting})
                break
            sent += take(waiting[i:i + PLAY_BATCH], res, old)
        seen, grown = {}, []
        for rid, cur, lp in played_numbers(library):
            if cur is None:
                if rid in old:           # not on the box right now, ES can't say, or doesn't list it yet
                    seen[rid] = old[rid]
                continue
            was = old.get(rid)
            if was is not None and cur["gametime"] < was["gametime"]:
                # less than before: ES started the game over (downloaded again), or it lists a
                # converted file before its history is carried over. Believed after PLAY_DROP_AFTER
                if "drop" not in was:
                    seen[rid] = dict(was, drop=cur["gametime"], drop_at=t)
                    continue
                if t - was["drop_at"] < PLAY_DROP_AFTER:
                    seen[rid] = was
                    continue
                was = {"playcount": 0, "gametime": min(was["drop"], cur["gametime"])}     # from where it fell to
            elif was is not None:
                was = {"playcount": was["playcount"], "gametime": was["gametime"]}
            if was is not None and cur["gametime"] > was["gametime"]:
                grown.append((rid, play_session(rid, lp, cur["gametime"] - was["gametime"], now), cur))
                seen[rid] = was          # until RomM has it
            else:
                seen[rid] = cur          # first seen (where it starts from), or not played
        what = "ok"
        for i in range(0, len(grown), PLAY_BATCH):
            part = grown[i:i + PLAY_BATCH]
            try:                         # written down first: an answer that never comes is asked for again
                play_state_save({"server": api.base, "unscoped": None, "games": seen,
                                 "pending": [{"rid": r, "session": s, "cur": c} for r, s, c in part]})
            except OSError as e:
                _core.log("plays: %r" % e)
            res = send(part)
            if res == "unscoped":
                play_state_save({"server": api.base, "unscoped": key, "games": {}})
                return "unscoped", sent
            if res == "old":
                # no play sessions at this RomM (or the token is another device's): taken as seen,
                # so nothing piles up to be sent as one lump once it has them
                what = "old"
                for rid, _, cur in grown[i:]:
                    seen[rid] = cur
                break
            if res == "down":
                what = "down"            # (its pending list stays: sent again unchanged)
                if not _play_on():
                    play_forget()
                    return "off", sent
                return what, sent
            sent += take(part, res, seen)
        # (RomM sets the game's last played to the session's end itself, marks it Now playing, and
        # turns a Finished or unset status to Incomplete: handler/play_session_handler.py in 5.5)
        if not _play_on():               # switched off while this look was under way: nothing is kept
            play_forget()
            return "off", sent
        try:
            play_state_save({"server": api.base, "unscoped": None, "games": seen})
        except OSError as e:
            _core.log("plays: %r" % e)
        if sent:
            _core.log("plays: told RomM of %d" % sent)
        return what, sent
