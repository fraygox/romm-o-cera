"""Screenshots taken on the box, sent to RomM (Send my screenshots to RomM).

Batocera names a screenshot by its time alone, so which game it shows is worked out from when it was
taken. EmulationStation adds one to a game's playcount and the play's length to its gametime as the
game ends, and sets its lastplayed to then: when playcount went up by exactly one since the last look,
that play ran from (lastplayed - what gametime grew by) to lastplayed, and nothing else ran meanwhile.
A game played more than once between two looks has no such times, and a screenshot from then stays on
the box, as one of ES's menus or of a game the app didn't download does: never a guess.

Only screenshots taken since the setting was first seen on, only the files in SHOTS_DIR itself, and
only read. RomM stores one under its file name, private to the player, and writes over one of the same
name without a word: shot_name() gives each picture a name of its own, the same at every try."""
import hashlib
import json
import os
import re
import stat
import threading
import time

from . import core as _core, config as _config, es as _es, plays as _plays, savebackup as _savebackup

SHOTS_DIR = os.path.join(_core.USERDATA, "screenshots")
SHOT_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
SHOT_MAX = 64 << 20                # a bigger file isn't a screenshot
SHOTS_AGAIN = 3600                 # s before one RomM failed on, or a token it refused, is tried again
# Batocera's own (its screenshot button; "all": every display). Anything else in the folder is an emulator's
# (RetroArch's "<game>-261222-050203", an achievement's, a plain number, which comes again on another box)
SHOT_NAMED = re.compile(r"screenshot(-all)?-\d{4}\.\d\d\.\d\d-\d\dh\d\d\.\d\d")
SHOT_TRIES = 12                    # uploads of one that failed before it's left on the box


def shots_state_path():
    return os.path.join(_core.DATA_DIR, "screenshots.json")


def shots_lock_path():
    return os.path.join(_core.DATA_DIR, "screenshots.lock")


def shots_state_load():
    """{"id": made anew when the setting goes on (shots_kept), "since": screenshots from before this are left alone (None: no look yet), "unscoped": the token
    (play_token_key) RomM takes no screenshots from, "told": the one the player was told that of,
    "refused": [a token RomM didn't take (401), until when it isn't tried], "games": {rom id:
    {"playcount", "gametime", "when": its download's, "upto": the end of its last play}} as last seen,
    "waiting": [{"name", "called": its name in RomM (none yet: noted by v0.23.0, which sent it as "name", or it couldn't be read then), "sig": [size, mtime ns], "games": [[rom id, file name]] it can go to, "tries":
    uploads that failed, "wait": not tried again before}] matched to a game and still to be sent}."""
    try:
        with open(shots_state_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = None
    got = got if isinstance(got, dict) else {}
    since, refused, games, waiting = (got.get(k) for k in ("since", "refused", "games", "waiting"))

    def word(k):
        return got[k] if isinstance(got.get(k), str) else None
    return {"id": word("id"), "since": since if isinstance(since, (int, float)) else None,
            "unscoped": word("unscoped"), "told": word("told"),
            "refused": refused if isinstance(refused, list) and len(refused) == 2 and isinstance(refused[1], (int, float)) else None,
            "games": {k: dict({n: _plays._play_num(v.get(n)) for n in ("playcount", "gametime", "upto")}, when=str(v.get("when") or ""))
                      for k, v in (games if isinstance(games, dict) else {}).items() if isinstance(v, dict)},
            "waiting": [w for w in (waiting if isinstance(waiting, list) else []) if isinstance(w, dict)
                        and isinstance(w.get("name"), str) and w["name"] == os.path.basename(w["name"]) and w["name"]
                        and isinstance(w.get("games"), list) and isinstance(w.get("sig"), list)]}


def shots_state_save(state):
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(shots_state_path(), state)


_shots_state_lock = threading.Lock()        # what's forgotten isn't written back by a look under way (_shots_keep)


def _shots_kept(state):
    """The state on disk is still this look's: not forgotten since (the setting off, and maybe on again)."""
    return shots_state_load()["id"] == state["id"]


def _shots_keep(state):
    """Save a look's state, unless what it knew was forgotten since (_shots_kept): False, and nothing written."""
    with _shots_state_lock:
        if not _shots_kept(state):
            return False
        shots_state_save(state)
        return True


def shots_forget():
    """The setting is off: what was seen is forgotten, so turning it on again sends nothing from before."""
    with _shots_state_lock:
        try:
            os.remove(shots_state_path())
        except FileNotFoundError:
            pass
        except OSError as e:
            _core.log("screenshots: %r" % e)


def shots_tell(token):
    """Whether the player is still to be told that this token may not send screenshots: True once a
    token, whoever found it out (the helper, with the app closed)."""
    key = _plays.play_token_key(token)
    try:
        with _core.try_lock(shots_lock_path()) as fd:
            state = shots_state_load()
            if fd is None or state["unscoped"] != key or state["told"] == key:
                return False
            shots_state_save(dict(state, told=key))
            return True
    except OSError as e:
        _core.log("screenshots: %r" % e)
        return False


def _shot_sig(name):
    """[size, mtime ns] of a screenshot, None when it's no plain file of a screenshot's size."""
    try:
        st = os.lstat(os.path.join(SHOTS_DIR, name))
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns] if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= SHOT_MAX else None


def shot_name(name, sig, f):
    """What a screenshot (f: it, open) is called in RomM: Batocera's own name, or for a file named any other
    way the same made from when it was taken, then what the picture itself comes to. So another picture never
    has the name (of another box, an emulator that counts, one the player uploaded), and one sent again after
    a lost answer is the same screenshot still, which a random name wouldn't be."""
    stem, ext = os.path.splitext(name)
    if not SHOT_NAMED.fullmatch(stem):
        stem = time.strftime("screenshot-%Y.%m.%d-%Hh%M.%S", time.localtime(sig[1] / 1e9))
    digest = hashlib.sha256()
    f.seek(0)
    for part in iter(lambda: f.read(1 << 20), b""):
        digest.update(part)
    f.seek(0)
    return "%s-%s%s" % (stem, digest.hexdigest()[:16], ext.lower())


def _shot_called(name, sig):
    """shot_name() of a file in SHOTS_DIR, None when it can't be read. Asked once, as it's put on the list, and
    kept with it: the box's clock may be in another time zone at the next try."""
    try:
        with open(os.path.join(SHOTS_DIR, name), "rb") as f:
            return shot_name(name, sig, f)
    except OSError as e:
        _core.log("screenshots: %s: %r" % (name, e))
        return None


def _shot_there(api, rid, w):
    """RomM has this one already, sent by v0.23.0 under the file's own name, its answer lost."""
    mine = api.rom(rid).get("user_screenshots")
    return any(isinstance(s, dict) and s.get("file_name") == w["name"] and s.get("file_size_bytes") == w["sig"][0]
               for s in (mine if isinstance(mine, list) else []))


def _shots_since(since):
    """[(when it was taken, name, sig)] of the screenshots not older than since."""
    try:
        names = sorted(os.listdir(SHOTS_DIR))
    except OSError:
        return []
    out = []
    for n in names:
        if n.startswith(".") or not n.lower().endswith(SHOT_EXTS):
            continue
        sig = _shot_sig(n)
        if sig and sig[1] / 1e9 >= since:
            out.append((sig[1] / 1e9, n, sig))
    return out


def _shot_owners(snap):
    """{rom id: [(rom id, record)]}: a game's own record and, the one downloaded last first, any other of
    the same file (RomM gave the game a new id). A disc set's playlist is on every disc's record: its
    play stays the first disc's, as in plays.py."""
    by = {}
    for rid, rec in snap.items():
        if rid.isdigit() and isinstance(rec, dict) and not rec.get("group"):
            for p in rec.get("paths") or []:
                by.setdefault(p, set()).add(rid)
    out = {}
    for rid, rec in snap.items():
        if rid.isdigit() and isinstance(rec, dict):
            ids = {rid}.union(*(by.get(p, ()) for p in rec.get("paths") or [])) if not rec.get("group") else {rid}
            out[rid] = sorted(((int(r), snap[r]) for r in ids), key=lambda o: (str(o[1].get("when") or ""), o[0]), reverse=True)
    return out


def _shots_match(state, library):
    """Note what was played since the last look, and put the screenshots taken in it on state's list."""
    there, owners, have = None, _shot_owners(library.snapshot()), {w["name"] for w in state["waiting"]}
    games = {rid: v for rid, v in state["games"].items() if rid in owners}      # (one deleted here starts over)
    state["games"] = games
    for rid, cur, lastplayed in _plays.played_numbers(library):
        if cur is None or rid not in owners:
            continue
        was, when = games.get(rid) or {}, str(owners[rid][0][1].get("when") or "")
        count, total, upto = was.get("playcount", 0), was.get("gametime", 0), was.get("upto", 0)
        if was.get("when") != when or cur["playcount"] < count or cur["gametime"] < total:
            count = total = 0            # downloaded again, or ES started it over: counted from nothing
        end, grew = _es.lastplayed_seconds(lastplayed) or 0, cur["gametime"] - total
        games[rid] = dict(cur, when=when, upto=max(upto, end))
        # (end <= upto: a play dealt with before, as after a conversion, when ES gets the old numbers back)
        if cur["playcount"] != count + 1 or grew <= 0 or end <= upto or end < state["since"]:
            continue
        there = _shots_since(state["since"]) if there is None else there
        for at, name, sig in there:
            if end - grew <= at < end + 1 and name not in have:       # (ES's times are whole seconds)
                called = _shot_called(name, sig)
                have.add(name)
                state["waiting"].append(dict({"called": called} if called else {}, name=name, sig=sig, tries=0,
                                             games=[[r, rec.get("fs_name")] for r, rec in owners[rid]]))


def shots_round(cfg, api, library, now=None):
    """One look: send RomM the screenshots taken in what was played since the last one. Off the UI
    thread; never raises for RomM or ES being away. Returns (what, screenshots sent): what is
      "off"        the setting is off (what was seen is forgotten) or no server is set
      "playing"    a game runs, or ES can't be asked: nothing read
      "busy"       another look is under way (the app's and the helper's)
      "unscoped"   RomM takes no screenshots from this token: they wait till it's paired again
      "down"       RomM couldn't be sent all of them: the rest waits for a later look
      "ok"         done (sent may be 0)"""
    if not _config.config_value(cfg, "send_screenshots"):
        shots_forget()
        return "off", 0
    token = _config.config_value(cfg, "token")
    if not (api.base and token):
        return "off", 0
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    with _core.try_lock(shots_lock_path()) as fd:
        if fd is None:
            return "busy", 0
        if _es.es_running_game() != "":
            return "playing", 0
        now = time.time() if now is None else now
        state = shots_state_load()
        if state["since"] is None:
            state["since"] = now
        was, state["id"] = state["id"], state["id"] or os.urandom(8).hex()
        _shots_match(state, library)
        try:
            if was is None:
                shots_state_save(state)
            elif not _shots_keep(state):
                return "off", 0              # off and on again while the pictures were matched
        except OSError as e:
            _core.log("screenshots: nothing sent: %r" % e)
            return "down", 0
        what, sent = _shots_send(state, api, _plays.play_token_key(token), now)
        if not _config.config_value(_config.load_config(), "send_screenshots"):
            shots_forget()                   # switched off while this look was under way
            return "off", sent
        try:
            if not _shots_keep(state):
                return "off", sent           # off and on again meanwhile: what this look knew is from before
        except OSError as e:                 # (they're sent once more: RomM still has each once)
            _core.log("screenshots: %r" % e)
        return what, sent


def _shots_send(state, api, key, now):
    """Send what waits, and take it off state's list."""
    if not state["waiting"]:
        return "ok", 0
    if state["unscoped"] == key:
        return "unscoped", 0
    if state["refused"] and state["refused"][0] == key and now < state["refused"][1]:
        return "down", 0
    sent, late, its = 0, False, {}

    def game_of(w):
        """The game in RomM this goes to: the first of its ids still that game's, else None."""
        for rid, fs_name in w["games"]:
            if rid not in its:
                its[rid] = _savebackup._still_its_game(api, rid, {"fs_name": fs_name})
            if its[rid]:
                return rid
        return None

    def again(w):
        """It wasn't sent, maybe for its own sake: behind the others, SHOT_TRIES times at most."""
        state["waiting"].remove(w)
        w["tries"] = w.get("tries", 0) + 1
        if w["tries"] < SHOT_TRIES:
            state["waiting"].append(w)

    for w in list(state["waiting"]):
        name, sending = w["name"], False
        if now < (w.get("wait") or 0):
            late = True
            continue
        if not _config.config_value(_config.load_config(), "send_screenshots") or not _shots_kept(state):
            return "off", sent               # switched off meanwhile (and maybe on again)
        if _es.es_running_game() != "":
            return "playing", sent
        if _shot_sig(name) != w["sig"]:      # deleted, or another picture by now
            state["waiting"].remove(w)
            continue
        try:
            rid = game_of(w)
            if rid is None:
                _core.log("screenshots: %s: RomM no longer has its game" % name)
                state["waiting"].remove(w)
                continue
            if not isinstance(w.get("called"), str):
                if _shot_there(api, rid, w):
                    state["waiting"].remove(w)
                    continue
                called = _shot_called(name, w["sig"])
                if called is None:                       # can't be read right now
                    again(w)
                    w["wait"], late = now + SHOTS_AGAIN, True
                    continue
                w["called"] = called
                if not _shots_keep(state):               # (kept, so a next try, whatever ends this one, has the same name)
                    return "off", sent
            with open(os.path.join(SHOTS_DIR, name), "rb") as f:
                if _es.es_running_game() != "":          # (asking RomM for the game took a moment)
                    return "playing", sent
                if not _shots_kept(state):               # (or switched off meanwhile, and maybe on again)
                    return "off", sent
                sending = True
                api.screenshot_send(rid, w["called"], f)
        except OSError as e:
            _core.log("screenshots: %s: %r" % (name, e))
            again(w)
            w["wait"], late = now + SHOTS_AGAIN, True
            continue
        except _core.RommError as e:
            st = getattr(e, "status", None)
            _core.log("screenshots: %s: %s" % (name, e))
            if st == 403:
                state["unscoped"] = key
                return "unscoped", sent
            if st == 401:
                state["refused"] = [key, now + SHOTS_AGAIN]
                return "down", sent
            if sending and st in (400, 404, 413, 415, 422):      # RomM won't have this one
                state["waiting"].remove(w)
                continue
            away = st in (None, 429, 502, 503, 504)
            if sending and st != 429:        # it may be this one alone (a proxy's limit): behind the others, then rarely
                again(w)
                if w["tries"] > 2 or not away:
                    w["wait"] = now + SHOTS_AGAIN
            if away:
                return "down", sent          # RomM is away: no use asking for the next
            late = True
            continue
        state["waiting"].remove(w)
        sent += 1
        _core.log("screenshots: %s sent to RomM" % name)
    return ("down" if late else "ok"), sent
