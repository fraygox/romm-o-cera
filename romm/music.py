"""Menu music: tracks from RomM's jukebox kept in a folder EmulationStation
plays from. The owner picks sources (their RomM favourites, playlists, the games
on this box, single games, saved mixes); sync_music() makes the folder hold what
they add up to, under a space cap. It writes and removes only its own files.

Adding a kind of source is one entry in MUSIC_SOURCES; another way of laying the
files out is another music_file_name()."""
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import core as _core, config as _config, api as _api, i18n as _i18n

MUSIC_FOLDER = "romm-o-cera"                               # inside ES's music folder: ES plays its subfolders too
MUSIC_PLAYABLE = (".mp3", ".ogg", ".flac", ".wav", ".opus")   # what Batocera's ES plays (41+ for .opus)
MUSIC_RATE = 32000              # bytes a second assumed for a track not here yet (a 256 kbit/s MP3)
MUSIC_UNKNOWN_SECONDS = 180     # ... and its length when RomM read none
MUSIC_FILE_MAX = 512 << 20      # no single track is larger
MUSIC_FAILS = 3                 # downloads failing in a row before a sync gives up
MUSIC_CAP_CHOICES = (1, 2, 5, 10, 20, 50, 0)       # GB the Music screen offers; 0: no limit
MUSIC_MIX_FACETS = ("game_genre", "genre", "artist", "platform", "decade")     # a mix's lists; "max_minutes" beside them
MUSIC_ON_BOX_EACH = 8           # games on the box with a soundtrack asked for one by one; more: one listing of everything
MUSIC_CACHE_MAX = 256 << 20     # tracks fetched to be listened to in the app, kept for the next time
MUSIC_PART_AGE = 3600           # a ".part" in that cache older than this was left by a fetch that died
MUSIC_CACHE_ROOM = 64 << 20     # free space a fetch into that cache leaves on the drive, at the least
_MUSIC_BUSY = threading.Lock()


def music_num(v):
    """A track or disc number as RomM gives it, for sorting: the number, 0 for anything else (None, "01", a bool)."""
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def music_dir():
    """Where the app keeps its tracks: ES picks its songs from here (and anything else under music/)."""
    return os.path.join(_core.USERDATA, "music", MUSIC_FOLDER)


def music_state_path():
    return os.path.join(_core.DATA_DIR, "music.json")


def music_sources_path():
    return os.path.join(_core.DATA_DIR, "music-sources.json")


def music_cache_dir():
    """Tracks fetched to be played in the app (not ES's: it never looks here)."""
    return os.path.join(_core.DATA_DIR, "music-cache")


def music_cap_bytes(cfg):
    """The space menu music may take (menu_music_cap_gb; 0 or unreadable-as-zero: no limit)."""
    try:
        gb = float(_config.config_value(cfg, "menu_music_cap_gb") or 0)
    except (TypeError, ValueError, OverflowError):
        gb = _config.DEFAULT_CONFIG["menu_music_cap_gb"]
    return int(gb * (1 << 30)) if 0 < gb < 1e6 else 1 << 62


# ---------------------------------------------------------------- what the owner chose

def _music_ints(v):
    out = []
    for x in v if isinstance(v, list) else []:
        try:
            if int(x) not in out:
                out.append(int(x))
        except (TypeError, ValueError):
            pass
    return out


def music_mix(m):
    """A saved mix as the app keeps it: {"name", "on", "filters": {facet: [values], "max_minutes"}},
    or None for something that isn't one."""
    if not isinstance(m, dict) or not isinstance(m.get("name"), str) or not m["name"].strip():
        return None
    f, out = m.get("filters") if isinstance(m.get("filters"), dict) else {}, {}
    for k in MUSIC_MIX_FACETS:
        v = f.get(k) if isinstance(f.get(k), list) else []
        v = _music_ints(v) if k in ("platform", "decade") else [x for x in dict.fromkeys(v) if isinstance(x, str) and x]
        if v:
            out[k] = v
    try:
        if float(f.get("max_minutes") or 0) > 0:
            out["max_minutes"] = float(f["max_minutes"])
    except (TypeError, ValueError):
        pass
    return {"name": m["name"].strip(), "on": bool(m.get("on")), "filters": out}


def load_music_sources():
    """What feeds the menu music: {"favourites": bool, "on_box": bool, "playlists": [ids],
    "games": [rom ids], "mixes": [mix]}. Nothing chosen when the file isn't there or can't be read."""
    try:
        with open(music_sources_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    mixes, names = [], set()
    for m in d.get("mixes") if isinstance(d.get("mixes"), list) else []:
        m = music_mix(m)
        if m and m["name"].lower() not in names:
            names.add(m["name"].lower())
            mixes.append(m)
    return {"favourites": bool(d.get("favourites")), "on_box": bool(d.get("on_box")),
            "playlists": _music_ints(d.get("playlists")), "games": _music_ints(d.get("games")), "mixes": mixes}


def save_music_sources(sel, server=None):
    """Save the choice. server: the RomM it was made on (music_sources_for); left as it was when not given."""
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    if server is None:
        try:
            with open(music_sources_path(), encoding="utf-8") as f:
                server = json.load(f).get("server")
        except (OSError, ValueError, AttributeError):
            server = None
    out = dict(sel)
    if isinstance(server, str) and server:
        out["server"] = server
    _core.atomic_write_json(music_sources_path(), out, indent=1)


# ---------------------------------------------------------------- sources

@dataclass(frozen=True)
class MusicSource:
    """One kind of source. keys(sel): the source keys switched on ("favourites",
    "playlist:3", ...); tracks(api, key, ctx): that key's tracks, RomM's track records.
    ctx: {"sel", "library", "cancel"}."""
    kind: str
    keys: Callable
    tracks: Callable


def _music_on_box(api, key, ctx):
    """The soundtracks of the games installed here: RomM's list of games that have one,
    narrowed to the ones on the box."""
    here = set()
    for rid in ctx["library"].snapshot() if ctx.get("library") is not None else ():
        try:
            here.add(int(rid))
        except (TypeError, ValueError):
            pass
    if not here:
        return []
    games = api.music_all("games", cancel=ctx.get("cancel"))
    if games is None:
        return None
    ids = [g["rom_id"] for g in games if g.get("rom_id") in here]
    if len(ids) > MUSIC_ON_BOX_EACH:            # many: the whole listing once, not a request a game
        got = api.music_all("tracks", cancel=ctx.get("cancel"))
        return None if got is None else [t for t in got if t.get("rom_id") in set(ids)]
    out = []
    for rid in ids:
        got = api.music_all("tracks", cancel=ctx.get("cancel"), rom_id=rid)
        if got is None:
            return None
        out += got
    return out


def _music_mix_of(sel, key):
    name = key.partition(":")[2]
    return next((m for m in sel["mixes"] if m["name"] == name), None)


MUSIC_SOURCES = (
    MusicSource("favourites", lambda sel: ["favourites"] if sel["favourites"] else [],
                lambda api, key, ctx: api.music_all("favorites", cancel=ctx.get("cancel"))),
    MusicSource("on_box", lambda sel: ["on_box"] if sel["on_box"] else [], _music_on_box),
    MusicSource("playlist", lambda sel: ["playlist:%d" % i for i in sel["playlists"]],
                lambda api, key, ctx: api.music_all("playlists/%s/tracks" % key.partition(":")[2], cancel=ctx.get("cancel"))),
    MusicSource("game", lambda sel: ["game:%d" % i for i in sel["games"]],
                lambda api, key, ctx: api.music_all("tracks", cancel=ctx.get("cancel"), rom_id=int(key.partition(":")[2]))),
    MusicSource("mix", lambda sel: ["mix:" + m["name"] for m in sel["mixes"] if m["on"]],
                lambda api, key, ctx: music_mix_tracks(api, (_music_mix_of(ctx["sel"], key) or {}).get("filters") or {},
                                                       ctx.get("cancel"))),
)


def music_source_keys(sel):
    """Every source switched on, as (key, MusicSource), in MUSIC_SOURCES' order."""
    return [(k, src) for src in MUSIC_SOURCES for k in src.keys(sel)]


def music_mix_takes(filters, t):
    """A track fits a mix: one of the picked values in every facet that has any (a game
    counts for each of its genres), and no longer than the mix allows."""
    f = filters
    if f.get("artist") and t.get("artist") not in f["artist"]:
        return False
    if f.get("genre") and t.get("genre") not in f["genre"]:
        return False
    if f.get("game_genre") and not set(f["game_genre"]) & set(t.get("game_genres") or ()):
        return False
    if f.get("platform") and t.get("platform_id") not in f["platform"]:
        return False
    if f.get("decade") and not (isinstance(t.get("year"), int) and t["year"] // 10 * 10 in f["decade"]):
        return False
    if f.get("max_minutes") and not (isinstance(t.get("duration_seconds"), (int, float))
                                     and t["duration_seconds"] <= f["max_minutes"] * 60):
        return False
    return True


def _music_mix_calls(f):
    """(what every question to RomM for a mix carries, the questions): platforms and the length go
    along with each; the first facet with values picked is asked value by value."""
    base = {}
    if f.get("platform"):
        base["platform_ids"] = list(f["platform"])
    if f.get("max_minutes"):
        base["max_duration"] = f["max_minutes"] * 60
    for facet in ("artist", "genre", "game_genre"):
        if f.get(facet):
            return base, [{facet: v} for v in f[facet]]
    if f.get("decade"):
        return base, [{"min_year": d, "max_year": d + 9} for d in f["decade"]]
    return base, [{}]


def music_mix_sample(api, filters, n=60):
    """Some of the tracks that fit a mix, from one request: enough for its covers and a look at
    what's in it, without reading everything that fits (a broad mix is most of the jukebox)."""
    f = filters or {}
    base, calls = _music_mix_calls(f)
    got, _ = api.music_page("tracks", n, **dict(base, **calls[0]))
    return [t for t in got if music_mix_takes(f, t)]


def music_mix_tracks(api, filters, cancel=None):
    """A mix's tracks. RomM filters by one value of a facet at a time, so the first facet
    with values picked is asked value by value (platforms and the length go along with
    each call) and what comes back is checked against the whole mix here."""
    f = filters or {}
    base, calls = _music_mix_calls(f)
    out = {}
    for c in calls:
        got = api.music_all("tracks", cancel=cancel, **dict(base, **c))
        if got is None:
            return None
        for t in got:
            if music_mix_takes(f, t):
                out[t.get("rom_file_id")] = t
    return list(out.values())


def music_wanted(api, sel, library=None, cancel=None, unreadable=None):
    """{rom_file_id: track} over every source switched on; each track carries "_sources",
    the keys that asked for it. None if cancel was set. RommError when RomM can't be asked.
    unreadable: a list that gets the key of each source RomM won't give (favourites and
    playlists this token may not read, a playlist deleted since); with none given, such a
    source raises."""
    ctx = {"sel": sel, "library": library, "cancel": cancel}
    out = {}
    for key, src in music_source_keys(sel):
        try:
            got = src.tracks(api, key, ctx)
        except (_core.AuthRejected, _core.TlsRejected):
            raise
        except _core.RommError as e:
            # RomM answered, and said no to this one source (no scope for it, a playlist that's gone):
            # the others carry on. RomM not answering at all stops the sync, which then changes nothing.
            if unreadable is None or (api.down and not isinstance(e, _api.ScopeMissing)):
                raise
            unreadable.append(key)
            continue
        if got is None or (cancel is not None and cancel.is_set()):
            return None
        for t in got:
            fid = t.get("rom_file_id")
            if not isinstance(fid, int):
                continue
            kept = out.setdefault(fid, dict(t, _sources=[]))
            if key not in kept["_sources"]:
                kept["_sources"].append(key)
    return out


# ---------------------------------------------------------------- the files

def music_playable(t):
    return os.path.splitext(t.get("file_name") or "")[1].lower() in MUSIC_PLAYABLE


def music_file_name(t, taken=()):
    """The name a track gets in the music folder: "<Album> - <NN> <Title>.<ext>". ES shows
    an MP3's own title and the file name of anything else, so it's written to be read.
    taken: names (lower case) already used: a second track of the same name gets its id."""
    ext = os.path.splitext(t.get("file_name") or "")[1].lower()
    album = t.get("album") or t.get("game_name") or "Soundtrack"
    title = t.get("title") or os.path.splitext(t.get("file_name") or "")[0] or "Track"
    n = t.get("track")
    base = "%s - %s%s" % (album, "%02d " % n if isinstance(n, int) else "", title)
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", base).strip(" .") or "Track"
    base = base.encode("utf-8")[:180].decode("utf-8", "ignore")       # with its ending, inside a 255-byte name
    name = base + ext
    if name.lower() in taken:
        name = "%s (%s)%s" % (base, t.get("rom_file_id"), ext)
    return name


def load_music_state():
    """{"tracks": {rom_file_id (str): {"file", "bytes", "seconds", "title", "album",
    "artist", "rom_id", "sources"}}, "last": the last sync's result}."""
    try:
        with open(music_state_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    tracks = d.get("tracks") if isinstance(d, dict) and isinstance(d.get("tracks"), dict) else {}
    tracks = {k: v for k, v in tracks.items() if isinstance(v, dict) and isinstance(v.get("file"), str) and v["file"]}
    return {"tracks": tracks, "last": d.get("last") if isinstance(d, dict) and isinstance(d.get("last"), dict) else {},
            "server": d.get("server") if isinstance(d, dict) and isinstance(d.get("server"), str) else ""}


def _save_music_state(state):
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(music_state_path(), state, indent=1)


def _music_placed_path(rec):
    """Where a placed track is: always a plain file name inside the app's own folder."""
    return os.path.join(music_dir(), os.path.basename(rec["file"]))


def _music_held(rec, unreadable):
    """Every source that asked for a placed track is one RomM won't give right now: the track stays."""
    return bool(rec.get("sources")) and set(rec["sources"]) <= set(unreadable)


def music_same_jukebox(api, placed, sample=5):
    """The tracks placed earlier are this RomM's too: its address changed, not the server. A few of
    them are looked up by their game; most have to be there under the same id with the same title
    and length. False with nothing placed to go by. RommError when RomM can't be asked."""
    recs = [(fid, r) for fid, r in sorted(placed.items()) if isinstance(r.get("rom_id"), int)][:sample]
    hits = 0
    for fid, r in recs:
        got = api.music_all("tracks", rom_id=r["rom_id"]) or []
        t = next((t for t in got if str(t.get("rom_file_id")) == fid), None)
        secs = t.get("duration_seconds") if t else None
        if t and (t.get("title") or "") == (r.get("title") or "") and \
                abs((secs if isinstance(secs, (int, float)) else 0) - (r.get("seconds") or 0)) < 1.5:
            hits += 1
    return bool(recs) and hits * 2 > len(recs)


def music_sources_for(api):
    """Tie the saved choice of sources to this RomM, once it's known which one that is. A playlist's
    or a game's id, and a mix's platforms, mean something else on another server, so there they
    are dropped (favourites, games on this box and the rest of each mix stay). The same RomM
    under a new address keeps everything. Returns True when something was dropped. RommError
    when RomM can't be asked."""
    try:
        with open(music_sources_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(d, dict) or d.get("server") == api.base:
        return False
    sel = load_music_sources()
    dropped = False
    if isinstance(d.get("server"), str) and d["server"] and not music_same_jukebox(api, load_music_state()["tracks"]):
        dropped = bool(sel["playlists"] or sel["games"] or any(m["filters"].get("platform") for m in sel["mixes"]))
        sel["playlists"], sel["games"] = [], []
        for m in sel["mixes"]:
            m["filters"].pop("platform", None)
    save_music_sources(sel, api.base)
    return dropped


def _music_is_placed(rec, path):
    """The file at a placed track's path is still the one the app put there: there, and the size it was.
    One the owner copied over it since (their own file of that name) is theirs: never removed."""
    try:
        return os.path.isfile(path) and (not rec.get("bytes") or os.path.getsize(path) == rec["bytes"])
    except OSError:
        return False


_MUSIC_STATUS = {"sig": None, "value": None}


def music_status():
    """{"tracks": how many are in place, "bytes", "last": the last sync's result, "rate": bytes a
    second of what's here}. Screens ask every frame: the file is read again only when it has changed."""
    try:
        st = os.stat(music_state_path())
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        sig = None
    if _MUSIC_STATUS["value"] is None or _MUSIC_STATUS["sig"] != sig:
        state = load_music_state()
        _MUSIC_STATUS.update(sig=sig, value={
            "tracks": len(state["tracks"]), "bytes": sum(int(r.get("bytes") or 0) for r in state["tracks"].values()),
            "last": state["last"], "rate": music_rate(state["tracks"])})
    return dict(_MUSIC_STATUS["value"])


def music_rate(placed):
    """Bytes a second of the tracks already here (what the next ones will be about), else MUSIC_RATE."""
    known = [(r.get("bytes") or 0, r.get("seconds") or 0) for r in placed.values()]
    known = [(b, s) for b, s in known if b > 0 and s > 0]
    if len(known) < 5:
        return MUSIC_RATE
    return sum(b for b, _ in known) / sum(s for _, s in known)


def music_plan(wanted, placed, cap):
    """Which of the wanted tracks fit under cap bytes: (ids in the order they're taken, how
    many were left out). A track here already counts its real size, another its length times
    music_rate(). Past the cap, tracks are taken one from each album in turn, so every album
    keeps some."""
    rate = music_rate(placed)

    def size(fid, t):
        rec = placed.get(str(fid))
        if rec and rec.get("bytes"):
            return int(rec["bytes"])
        secs = t.get("duration_seconds")
        return int((secs if isinstance(secs, (int, float)) and secs > 0 else MUSIC_UNKNOWN_SECONDS) * rate)
    albums = {}
    for fid, t in wanted.items():
        albums.setdefault((str(t.get("album") or t.get("game_name") or "").lower(), music_num(t.get("rom_id"))), []).append((fid, t))
    rows = [sorted(v, key=lambda x: (music_num(x[1].get("disc")), music_num(x[1].get("track")), x[0]))
            for _, v in sorted(albums.items(), key=lambda kv: (kv[0][0], music_num(kv[0][1])))]
    order = [row[i] for i in range(max((len(r) for r in rows), default=0)) for row in rows if i < len(row)]
    keep, used = [], 0
    for fid, t in order:
        n = size(fid, t)
        if used + n > cap:
            continue                      # a shorter one further on may still fit
        used += n
        keep.append(fid)
    return keep, len(order) - len(keep)


def sync_music(api, sel, library=None, on=True, cap=10 << 30, keep_free=0, progress=None, cancel=None):
    """Make the music folder hold what the sources add up to: fetch what's missing, remove
    what's no longer wanted. on False: remove everything the app placed. Returns the result
    (also kept as music_status()["last"]): {"on", "wanted", "placed", "bytes", "downloaded",
    "removed", "left_out", "skipped", "failed", "no_room", "stopped", "error", "when"}; {"busy":
    True} when a sync is already running. RomM not answering changes nothing here.
    progress(done, total) after each download."""
    if not _MUSIC_BUSY.acquire(False):
        return {"busy": True}
    try:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        with _core.try_lock(os.path.join(_core.DATA_DIR, "music.lock")) as fd:
            if fd is None:                      # another copy of the app
                return {"busy": True}
            return _sync_music(api, sel, library, on, cap, keep_free, progress, cancel)
    finally:
        _MUSIC_BUSY.release()


def _sync_music(api, sel, library, on, cap, keep_free, progress, cancel):
    state = load_music_state()
    placed = state["tracks"]
    res = {"on": bool(on), "wanted": 0, "placed": 0, "bytes": 0, "downloaded": 0, "removed": 0, "left_out": 0,
           "skipped": 0, "failed": 0, "no_room": False, "stopped": False, "error": "", "unreadable": [],
           "when": int(time.time())}

    def done():
        res["placed"] = len(placed)
        res["bytes"] = sum(int(r.get("bytes") or 0) for r in placed.values())
        state["last"] = res
        _save_music_state(state)
        return res

    wanted = {}
    if on:
        try:
            wanted = music_wanted(api, sel, library, cancel, res["unreadable"])
        except _core.RommError as e:
            res["error"] = str(e)               # what's here stays and keeps playing
            return done()
        if wanted is None:
            res["stopped"] = True
            return done()
    if on and sel.get("on_box") and getattr(library, "unreadable", lambda: False)():
        res["unreadable"].append("on_box")      # the list of installed games is damaged (it reads as none): can't tell what's here
    res["wanted"] = len(wanted)
    playable = {fid: t for fid, t in wanted.items() if music_playable(t)}
    res["skipped"] = len(wanted) - len(playable)
    folder = music_dir()
    moved = False
    if (wanted or res["unreadable"]) and state.get("server") and state["server"] != api.base:
        # another address, and something to keep: is it another RomM, or this one moved? (nothing wanted: all of it goes anyway)
        try:
            moved = not music_same_jukebox(api, placed)
        except _core.RommError as e:
            res["error"] = str(e)
            return done()
    # what only unreadable sources asked for stays where it is, and takes its room out of the cap
    held = set() if moved else {fid for fid, r in placed.items() if _music_held(r, res["unreadable"])}
    room = max(0, cap - sum(int(placed[fid].get("bytes") or 0) for fid in held))
    keep, res["left_out"] = music_plan({fid: t for fid, t in playable.items() if str(fid) not in held}, {} if moved else placed, room)
    keep += [fid for fid in playable if str(fid) in held]
    keeping = {str(fid) for fid in keep}
    try:
        for n in os.listdir(folder):
            if n.endswith(".part"):             # a sync that died mid-file left it: only the app writes .part here
                os.remove(os.path.join(folder, n))
    except OSError:
        pass
    for fid in list(placed):
        rec = placed[fid]
        path = _music_placed_path(rec)
        ours = _music_is_placed(rec, path)
        if not moved and fid in held and ours:
            if int(fid) in playable:            # a readable source asks for it as well now
                rec["sources"] = list(dict.fromkeys(rec["sources"] + playable[int(fid)]["_sources"]))
            continue                            # all that asked for it can't be read right now: it stays
        if not moved and fid in keeping and ours:
            rec["sources"] = list(playable[int(fid)]["_sources"])
            continue
        if ours and (moved or fid not in keeping):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as e:
                _core.log("music: couldn't remove %s (%s); it stays listed" % (path, e.strerror or e))
                continue
            res["removed"] += 1
        del placed[fid]                         # (a kept one whose file is gone, or was replaced, is fetched again)
    state["server"] = api.base
    _save_music_state(state)
    todo = [fid for fid in keep if str(fid) not in placed]
    taken = {os.path.basename(r["file"]).lower() for r in placed.values()}
    rate, fails = music_rate(placed), 0
    for i, fid in enumerate(todo):
        if cancel is not None and cancel.is_set():
            res["stopped"] = True
            break
        t = playable[fid]
        secs = t.get("duration_seconds")
        guess = int((secs if isinstance(secs, (int, float)) and secs > 0 else MUSIC_UNKNOWN_SECONDS) * rate)
        os.makedirs(folder, exist_ok=True)
        if _core.free_bytes(folder) - guess < keep_free:
            res["no_room"] = True
            break
        name = music_file_name(t, taken)
        path = os.path.join(folder, name)
        if os.path.lexists(path):               # a file of that name the app didn't place: never written over
            name = music_file_name(t, taken | {name.lower()})
            path = os.path.join(folder, name)
        try:
            if os.path.lexists(path):
                raise _core.RommError(_i18n.tr("a file of that name is already there"))
            size = api.download_music(t, path + ".part", MUSIC_FILE_MAX)     # ES takes no ".part" for a song
            placed[str(fid)] = {"file": name, "bytes": size, "seconds": secs if isinstance(secs, (int, float)) else 0,
                                "title": t.get("title") or "", "album": t.get("album") or t.get("game_name") or "",
                                "artist": t.get("artist") or "", "rom_id": t.get("rom_id"), "sources": list(t["_sources"])}
            _save_music_state(state)             # the record first: a file is never there without one
            os.replace(path + ".part", path)
        except (_core.RommError, OSError) as e:
            placed.pop(str(fid), None)
            res["failed"] += 1
            res["error"] = str(e) if isinstance(e, _core.RommError) else _i18n.tr("Couldn't write to the music folder (%s)") % (e.strerror or e)
            fails += 1
            _core.log("music: %s not fetched (%s)" % (name, res["error"]))
            if fails >= MUSIC_FAILS or isinstance(e, (_core.AuthRejected, OSError)):
                break
            continue
        fails = 0
        taken.add(name.lower())
        res["downloaded"] += 1
        if progress:
            progress(i + 1, len(todo))
    if not placed:
        try:
            os.rmdir(folder)                    # only when empty: nothing of anyone's is in it
        except OSError:
            pass
    return done()


# ---------------------------------------------------------------- listening in the app

def _music_cached_path(t, server):
    """Where a track fetched to be listened to is kept: a folder for each RomM (its ids are its own)."""
    return os.path.join(music_cache_dir(), hashlib.sha1((server or "").encode("utf-8")).hexdigest()[:12],
                        "%d%s" % (t["rom_file_id"], os.path.splitext(str(t.get("file_name") or ""))[1].lower()))


def music_local(t, server=None):
    """The file of a track that's on the box already: in the menu music, or fetched earlier
    to be listened to. None when it has to be fetched. server: RomM's address; a track placed
    or cached from another server isn't this one's (without it only the menu music is looked in)."""
    if not isinstance(t.get("rom_file_id"), int):
        return None
    state = load_music_state()
    rec = state["tracks"].get(str(t["rom_file_id"]))
    if rec and (server is None or not state["server"] or state["server"] == server):
        path = _music_placed_path(rec)
        if _music_is_placed(rec, path):
            return path
    path = _music_cached_path(t, server)
    return path if server is not None and os.path.isfile(path) else None


def prune_music_cache(limit=MUSIC_CACHE_MAX, keep=()):
    """Bring the listening cache (every server's folder together) under limit bytes, the tracks
    played longest ago first; keep: paths that stay whatever their age (what's playing). Returns
    the bytes freed."""
    root, now, files, freed = music_cache_dir(), time.time(), [], 0
    for folder, _, names in os.walk(root):
        for n in names:
            path = os.path.join(folder, n)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if n.endswith(".part"):
                if now - st.st_mtime > MUSIC_PART_AGE:
                    files.append((0, st.st_size, path))        # a fetch that died: first to go, whatever the limit
                continue
            files.append((st.st_mtime, st.st_size, path))
    total = sum(size for _, size, path in files if not path.endswith(".part"))
    for when, size, path in sorted(files):
        part = path.endswith(".part")
        if not part and (total <= limit or path in keep):
            continue
        try:
            os.remove(path)
        except OSError:
            continue
        freed += size
        if not part:
            total -= size
    for folder in os.listdir(root) if os.path.isdir(root) else ():
        try:
            os.rmdir(os.path.join(root, folder))               # a server's folder with nothing left in it
        except OSError:
            pass
    return freed


def fetch_music(api, t, keep=()):
    """A file to play a track from: the one on the box when it's here (touched, so the
    cache keeps what's listened to), else fetched from RomM into the listening cache,
    which is then pruned (never the paths in keep). The cache is small and bounded, like
    the covers', so the space kept free for downloads isn't asked about; a drive that's
    all but full is. RommError when the track can't be had."""
    if not isinstance(t.get("rom_file_id"), int):
        raise _core.RommError(_i18n.tr("That isn't a track of RomM's jukebox"))
    path = music_local(t, api.base)
    if path:
        if os.path.dirname(os.path.dirname(path)) == music_cache_dir():
            try:
                os.utime(path)
            except OSError:
                pass
        return path
    path = _music_cached_path(t, api.base)
    d = os.path.dirname(path)
    secs = t.get("duration_seconds")
    guess = int((secs if isinstance(secs, (int, float)) and secs > 0 else MUSIC_UNKNOWN_SECONDS) * MUSIC_RATE)
    try:
        os.makedirs(d, exist_ok=True)
        if _core.free_bytes(d) - guess < MUSIC_CACHE_ROOM:
            prune_music_cache(0, keep)                      # room for this one before giving up
            if _core.free_bytes(d) - guess < MUSIC_CACHE_ROOM:
                raise _core.RommError(_i18n.tr("No room on the drive to fetch that track"))
        part = "%s.%d.part" % (path, threading.get_ident())
        api.download_music(t, part, MUSIC_FILE_MAX)
        os.replace(part, path)
    except OSError as e:
        raise _core.RommError(_i18n.tr("Couldn't keep that track on the drive (%s)") % (e.strerror or e)) from None
    prune_music_cache(MUSIC_CACHE_MAX, tuple(keep) + (path,))
    return path


# ---------------------------------------------------------------- the jukebox, soundtrack by soundtrack

MUSIC_INDEX_VERSION = 1
MUSIC_GROUPINGS = ("system", "genre", "composer", "decade", "letter")       # the ways Music's shelves can be grouped
MUSIC_SORTS = ("name", "added", "length", "year")
MUSIC_COMPOSER_SHELVES = 60     # the most composers shown as shelves


def music_index_path():
    return os.path.join(_core.DATA_DIR, "music-index.json")


def load_music_index(server=None):
    """The index build_music_index() last saved, or None (never built, another version, unreadable,
    or, with server given, read from another RomM)."""
    try:
        with open(music_index_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("version") != MUSIC_INDEX_VERSION or not isinstance(d.get("albums"), list):
        return None
    if server is not None and d.get("server") != server:
        return None
    return d


def build_music_index(api, stats=None, cancel=None):
    """Read RomM's whole track listing once and keep, per soundtrack, what Music groups, sorts and
    searches by: {"version", "stats" (RomM's totals when it was read: it's stale once they differ),
    "albums": [{"rom_id", "name", "platform_id", "platform", "cover", "count", "seconds", "year",
    "genres" (the game's), "artist" (who most of it is by, "" when unknown), "artists", "added"}]}.
    Saved for the next start. None if cancel was set; RommError when RomM can't be asked."""
    tracks = api.music_all("tracks", cancel=cancel)
    if tracks is None:
        return None
    albums = {}
    for t in tracks:
        rid = t.get("rom_id")
        if not isinstance(rid, int):
            continue
        a = albums.get(rid)
        if a is None:
            a = albums[rid] = {"rom_id": rid, "name": str(t.get("game_name") or t.get("album") or ""), "platform_id": t.get("platform_id"),
                               "platform": str(t.get("platform_name") or ""), "cover": t.get("game_cover_url") or t.get("cover_url"),
                               "count": 0, "seconds": 0.0, "year": None, "genres": [], "artist": "", "artists": {}, "added": ""}
        a["count"] += 1
        secs = t.get("duration_seconds")
        a["seconds"] += secs if isinstance(secs, (int, float)) else 0
        if isinstance(t.get("year"), int) and (a["year"] is None or t["year"] < a["year"]):
            a["year"] = t["year"]
        for g in t.get("game_genres") or []:
            if isinstance(g, str) and g not in a["genres"]:
                a["genres"].append(g)
        if isinstance(t.get("artist"), str) and t["artist"].strip():
            a["artists"][t["artist"].strip()] = a["artists"].get(t["artist"].strip(), 0) + 1
        if isinstance(t.get("added_at"), str) and t["added_at"] > a["added"]:
            a["added"] = t["added_at"]
    for a in albums.values():
        names = sorted(a["artists"], key=lambda n: (-a["artists"][n], n.lower()))
        a["artist"], a["artists"] = (names[0] if names else ""), names[:4]
        a["seconds"] = round(a["seconds"], 1)
    index = {"version": MUSIC_INDEX_VERSION, "server": api.base, "stats": stats if isinstance(stats, dict) else {},
             "albums": sorted(albums.values(), key=lambda a: (a["name"].lower(), a["rom_id"]))}
    try:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        _core.atomic_write_json(music_index_path(), index)
    except OSError as e:
        _core.log("music: the index wasn't saved (%s); it's read again next time" % (e.strerror or e))
    return index


def music_letter(name):
    """The letter a soundtrack files under: its name's first letter or digit ("#" for a digit or none)."""
    for ch in name or "":
        if ch.isalpha():
            return ch.upper()
        if ch.isdigit():
            return "#"
    return "#"


def music_sorted(albums, how="name"):
    """Albums in one of MUSIC_SORTS' orders: by name; newest in RomM first; longest first; oldest game first
    (the ones with no year last)."""
    by_name = sorted(albums, key=lambda a: ((a.get("name") or "").lower(), a.get("rom_id") or 0))
    if how == "added":
        return sorted(by_name, key=lambda a: a.get("added") or "", reverse=True)
    if how == "length":
        return sorted(by_name, key=lambda a: -(a.get("seconds") or 0))
    if how == "year":
        return sorted(by_name, key=lambda a: (not isinstance(a.get("year"), int), a.get("year") or 0))
    return by_name


def music_groups(albums, by):
    """[(label, [album, ...])]: the shelves Music shows for one of MUSIC_GROUPINGS. A game counts under
    each of its genres. Systems, genres and composers come biggest first; decades and letters in order.
    Composers: who most of a soundtrack is by; only those with two or more soundtracks when there are
    enough of them, MUSIC_COMPOSER_SHELVES at most. A soundtrack with no value for the grouping (no
    year, no composer) is on no shelf."""
    groups = {}
    for a in albums:
        if by == "system":
            keys = [a.get("platform") or _i18n.tr("Other")]
        elif by == "genre":
            keys = a.get("genres") or []
        elif by == "composer":
            keys = [a["artist"]] if a.get("artist") else []
        elif by == "decade":
            keys = ["%ds" % (a["year"] // 10 * 10)] if isinstance(a.get("year"), int) else []
        else:
            keys = [music_letter(a.get("name"))]
        for k in keys:
            groups.setdefault(k, []).append(a)
    out = [(k, music_sorted(v)) for k, v in groups.items()]
    if by in ("decade", "letter"):
        return sorted(out, key=lambda kv: kv[0])
    out.sort(key=lambda kv: (-len(kv[1]), kv[0].lower()))
    if by == "composer":
        several = [kv for kv in out if len(kv[1]) > 1]
        out = (several if len(several) >= 3 else out)[:MUSIC_COMPOSER_SHELVES]
    return out


def music_find(index, query):
    """(soundtracks, composers) of the index that hold every word of query, ignoring case: albums by
    name, and [(composer, their albums)] by name, both in name order. Empty for an empty query."""
    words = [w for w in (query or "").lower().split() if w]
    albums = (index or {}).get("albums") or []
    if not words:
        return [], []
    found = [a for a in albums if all(w in (a.get("name") or "").lower() for w in words)]
    by = {}
    for a in albums:
        for n in a.get("artists") or []:
            if all(w in n.lower() for w in words):
                by.setdefault(n, []).append(a)
    return music_sorted(found), sorted(((n, music_sorted(v)) for n, v in by.items()), key=lambda kv: kv[0].lower())
