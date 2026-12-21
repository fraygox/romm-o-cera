"""Which of RomM's games are on this box, known ahead of the screens that count them.

OnBox is one index: per RomM platform, the ids of its games that are here by the rule the lists
tick them (Library.is_installed: an install record with a file still there, or a game file by
RomM's file name, so a game copied over by hand counts). Collections, Home and Platforms read
their "4 of 12 here" from it by set arithmetic on ids they already hold; a platform the index
doesn't know yet is counted as before it existed (the app's own install records).

onbox_pass() keeps it true, off the UI thread, one platform and one request at a time. Each
platform's answer is kept with a signature of both sides: the box's (the game names in its
folder that no install record owns, the ids of the records with a file still there, and the
ids of its games recorded under another folder, see below) and
RomM's (the platform's game count, size and date). A platform is listed from RomM again only
when its signature changed, or its answer is ONBOX_MAX_AGE old; one whose folder holds no game
needs no request at all. What the app itself changes (a download landing, a game deleted) goes
into the ids and the signature together (OnBox.note), so it costs no request either. A request
that fails leaves its platform unknown, never zero.

An install record names the folder its game went to, not its platform. One in a folder that
is no platform's now (the platform's folder changed since), or in a folder whose platforms
don't list it, is asked about once (Api.rom: whose game is it?) and counted for its platform;
the answers are kept with the index (OnBox.owners).

The index is saved in the data folder (on-this-box.json) per RomM server, so the counts are
there as soon as the app connects."""
import hashlib
import json
import os
import threading
import time

from . import core as _core, library as _library

ONBOX_FIRST = 3.0               # seconds after connecting before the first look
ONBOX_PAGE = 100                # games a request (small: a page's JSON is parsed in one go, beside the UI)
ONBOX_MAX_AGE = 7 * 86400       # a platform's answer older than this is asked for again whatever its signature
ONBOX_SERVERS = 3               # RomM servers the file keeps (the latest used)
ONBOX_FORMAT = 1


def onbox_path():
    return os.path.join(_core.DATA_DIR, "on-this-box.json")


def onbox_romm_sig(platform):
    """RomM's side of a platform's signature, from the platforms list (no request of its own)."""
    return [platform.get("rom_count") or 0, platform.get("fs_size_bytes") or 0, str(platform.get("updated_at") or "")]


def onbox_live(records):
    """{record id: its folder} of the install records with a file still there. records:
    Library.snapshot()."""
    return {str(rid): rec.get("system") for rid, rec in records.items()
            if isinstance(rec, dict) and any(isinstance(p, str) and os.path.exists(p) for p in rec.get("paths") or [])}


def onbox_box_sig(system, records, live=None, away=()):
    """The box's side for one platform: {"names": a digest of its folder's game names that no
    install record owns, "recs": the ids of the folder's records with a file still there, "away":
    the ids of the platform's games recorded under another folder (onbox_pass finds whose they
    are), "any": whether a game of it can be here at all}. records: Library.snapshot(); live:
    onbox_live(records)."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    live = onbox_live(records) if live is None else live
    try:
        names = [n for n in os.listdir(sysdir) if _library.is_game_name(n, system)]
    except OSError:
        names = []
    recs, owned = [], set()
    for rid, rec in records.items():
        if str(rid) not in live or rec.get("system") != system:
            continue
        paths = [p for p in rec.get("paths") or [] if isinstance(p, str)]
        recs.append(str(rid))
        for p in paths + [p for p in rec.get("files") or {} if isinstance(p, str)]:
            rel = os.path.relpath(p, sysdir)
            if not rel.startswith(os.pardir):
                owned.add(rel.split(os.sep, 1)[0])
    digest = hashlib.sha1("\0".join(sorted(n for n in names if n not in owned)).encode("utf-8", "surrogatepass"))
    away = sorted(str(i) for i in away)
    return {"names": digest.hexdigest(), "recs": sorted(recs), "away": away, "any": bool(names or recs or away)}


class OnBox:
    """The index for one RomM server: {platform id: its games here}. Read from any thread; a
    change bumps `version`, which is all a screen needs to look at each frame."""

    def __init__(self, server=""):
        self.lock = threading.Lock()
        self.server = server or ""
        self.entries = {}           # platform id -> {"system", "names", "recs": set, "away": set, "romm", "ids": set, "at"}
        self.owners = {}            # record id -> the platform its game is RomM's (None: no game of RomM's), see the module
        self.version = 0
        self.dirty = False          # changed since it was saved

    # ---- reading
    def knows(self, pid):
        return pid in self.entries

    def count(self, pid):
        """How many of the platform's games are here; None while it isn't known."""
        e = self.entries.get(pid)
        return len(e["ids"]) if e is not None else None

    def ids(self, pid):
        e = self.entries.get(pid)
        return frozenset(e["ids"]) if e is not None else None

    def known(self):
        """{platform id: its system folder} of the platforms it knows."""
        with self.lock:
            return {pid: e["system"] for pid, e in self.entries.items()}

    def all_ids(self):
        """The ids of every game it knows to be here."""
        with self.lock:
            return set().union(*(e["ids"] for e in self.entries.values())) if self.entries else set()

    def fresh(self, pid, system, box, romm, now=None):
        """The platform's answer still stands: both signatures as they were, and not too old."""
        e = self.entries.get(pid)
        now = time.time() if now is None else now
        return e is not None and e["system"] == system and e["romm"] == romm and e["names"] == box["names"] \
            and e["recs"] == set(box["recs"]) and e["away"] == set(box.get("away") or ()) \
            and 0 <= now - e["at"] < ONBOX_MAX_AGE

    # ---- changing
    def put(self, pid, system, box, romm, ids, now=None):
        entry = {"system": system, "names": box["names"], "recs": set(box["recs"]),
                 "away": set(box.get("away") or ()), "romm": list(romm),
                 "ids": set(ids), "at": time.time() if now is None else now}
        with self.lock:
            old = self.entries.get(pid)
            self.entries[pid] = entry
            self.dirty = True
            if old is None or old["ids"] != entry["ids"]:
                self.version += 1

    def forget(self, pid):
        """The platform is unknown again (its request failed)."""
        with self.lock:
            if self.entries.pop(pid, None) is not None:
                self.dirty = True
                self.version += 1

    def keep_only(self, systems):
        """systems: {platform id: its folder now}. A platform that is gone, or whose folder isn't
        the one its answer was for, is unknown again: never another folder's number."""
        for pid in [p for p, e in list(self.entries.items()) if systems.get(p) != e["system"]]:
            self.forget(pid)

    def note(self, system, rom_id, here, recorded, pid=None):
        """The app itself just changed one game (a download landed, a delete): it is here or not,
        and its install record has a file or not, from now on. Into the ids and the signature
        together, so the next look asks RomM nothing. A platform not known yet stays unknown."""
        with self.lock:
            for p, e in self.entries.items():
                if e["system"] != system:
                    continue
                was = (rom_id in e["ids"], str(rom_id) in e["recs"])
                (e["recs"].add if recorded else e["recs"].discard)(str(rom_id))
                if not here:
                    e["ids"].discard(rom_id)
                    e["away"].discard(str(rom_id))
                elif p == pid:
                    e["ids"].add(rom_id)
                now = (rom_id in e["ids"], str(rom_id) in e["recs"])
                if now != was:
                    self.dirty = True
                    self.version += now[0] != was[0]

    # ---- the file
    def load(self):
        """What was saved for this server, shown until onbox_pass has looked again."""
        got = _onbox_read().get(self.server) or {}
        entries = {}
        for key, e in (got.get("platforms") or {}).items() if isinstance(got, dict) else ():
            try:
                entries[int(key)] = {"system": str(e["system"]), "names": str(e["names"]),
                                     "recs": {str(i) for i in e["recs"]}, "away": {str(i) for i in e.get("away") or ()},
                                     "romm": list(e["romm"]),
                                     "ids": {int(i) for i in e["ids"]}, "at": float(e["at"])}
            except (KeyError, TypeError, ValueError):
                continue
        owners = got.get("owners") if isinstance(got, dict) and isinstance(got.get("owners"), dict) else {}
        with self.lock:
            self.entries, self.dirty = entries, False
            self.owners = {str(k): v for k, v in owners.items() if v is None or isinstance(v, int)}
            self.version += 1
        return self

    def save(self):
        """Write it down if it changed (the other servers' parts kept, the latest ONBOX_SERVERS)."""
        with self.lock:
            if not self.dirty or not self.server:
                return False
            mine = {"saved": time.time(), "owners": dict(self.owners), "platforms": {
                str(pid): {"system": e["system"], "names": e["names"], "recs": sorted(e["recs"]),
                           "away": sorted(e["away"]), "romm": e["romm"],
                           "ids": sorted(e["ids"]), "at": e["at"]} for pid, e in self.entries.items()}}
            self.dirty = False
        servers = dict(_onbox_read(), **{self.server: mine})
        latest = sorted(servers, key=lambda s: -float((servers[s] or {}).get("saved") or 0))[:ONBOX_SERVERS]
        try:
            os.makedirs(_core.DATA_DIR, exist_ok=True)
            _core.atomic_write_json(onbox_path(), {"format": ONBOX_FORMAT, "servers": {s: servers[s] for s in latest}},
                                    sync=False)
        except OSError as e:                # a full disk: the counts are worked out again next time
            _core.log("on this box: not saved: %r" % e)
            return False
        return True


def _onbox_read():
    """{server: its saved part}; {} when there is no file, or not one of this format."""
    try:
        with open(onbox_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(got, dict) or got.get("format") != ONBOX_FORMAT or not isinstance(got.get("servers"), dict):
        return {}
    return {s: v for s, v in got["servers"].items() if isinstance(v, dict)}


def onbox_list(api, library, platform, alive=None, pause=None, page=None):
    """The ids of a platform's games that are here, RomM's list of it read a page at a time and
    each game checked against the box. None when alive() said to stop. pause(): called between
    pages (the caller lets the UI's own requests go first). The list is whole when RomM's total is
    reached, or, from a RomM that gives none, at a page shorter than asked for; one that stops
    short of its total is no answer (_core.RommError)."""
    here = library.here_test(platform["_system"])
    page = page or ONBOX_PAGE
    ids, off = set(), 0
    while True:
        if alive is not None and not alive():
            return None
        got = api.roms(platform_ids=[platform["id"]], offset=off, limit=page)
        items = got.get("items") or []
        ids.update(r["id"] for r in items if isinstance(r, dict) and r.get("id") is not None and here(r))
        off += len(items)
        total = got.get("total")
        if isinstance(total, int) and not isinstance(total, bool):
            if off >= total:
                return ids
            if not items:
                raise _core.RommError("RomM listed %d of the platform's %d games" % (off, total))
        elif len(items) < page:
            return ids
        if pause is not None:
            pause()


def _onbox_owners(index, api, live, platforms, unplaced, alive=None, pause=None):
    """Whose game each install record is that its folder doesn't say: one in a folder that is no
    platform's now, or (unplaced) one in a folder whose platforms are all known and don't list
    it. Asked of RomM once a record (Api.rom) and kept in index.owners. Returns True when a
    record new to it turned out to be a platform's game under another folder than its own."""
    folder = {p["id"]: p.get("_system") for p in platforms}
    found, want = False, {}
    for rid, system in live.items():
        on = [pid for pid, s in folder.items() if s == system]
        if not on:
            want[rid] = None
        elif unplaced and all(index.knows(pid) for pid in on) and \
                not any(_onbox_int(rid) in index.entries[pid]["ids"] for pid in on if index.knows(pid)):
            want[rid] = None
    ask = [n for n in (_onbox_int(rid) for rid in want if rid not in index.owners) if n is not None and n > 0]
    had = api.rom_batch(ask, files=False) if alive is None or alive() else None   # all in one request, where RomM can
    for rid in want:
        if rid in index.owners:
            continue
        if alive is not None and not alive():
            break
        pid, n = None, _onbox_int(rid)
        if had is not None:
            pid = had.get(n, {}).get("platform_id")     # (not among them: no game of this RomM's)
        elif n is not None and n > 0:
            try:
                pid = api.rom(n).get("platform_id")
            except _core.RommError as e:
                if _core.http_status(e) != 404:         # (404: no game of this RomM's)
                    raise
            if pause is not None:
                pause()
        with index.lock:
            index.owners[rid] = pid if isinstance(pid, int) else None
            index.dirty = True
        found = found or (pid in folder and folder[pid] != live[rid])
    with index.lock:                                # (the full look only: the first one leaves the placed ones out)
        for rid in [r for r in index.owners if unplaced and r not in want]:
            del index.owners[rid]
            index.dirty = True
    return found


def _onbox_int(rid):
    try:
        return int(rid)
    except (TypeError, ValueError):
        return None


def onbox_pass(index, api, library, platforms, alive=None, pause=None, now=None):
    """Bring index in line with the box and RomM: every platform (the app's mapped ones, each
    with "_system") looked at, and only those whose signature changed listed from RomM, the
    smallest first. Saved as it goes. Returns the number of platforms listed; a request that
    fails leaves its platform unknown and ends the pass (raised on: _core.RommError, OSError)."""
    records = library.snapshot()
    live = onbox_live(records)
    platforms = [p for p in platforms if p.get("_system")]
    index.keep_only({p["id"]: p["_system"] for p in platforms})
    asked = 0
    _onbox_owners(index, api, live, platforms, False, alive, pause)
    for again in (False, True):
        if again and not _onbox_owners(index, api, live, platforms, True, alive, pause):
            break                                   # no record turned out to be another platform's: done
        asked += _onbox_round(index, api, library, platforms, records, live, alive, pause, now)
    index.save()
    return asked


def _onbox_round(index, api, library, platforms, records, live, alive, pause, now):
    """One go over the platforms (onbox_pass); returns how many were listed."""
    folder = {p["id"]: p["_system"] for p in platforms}
    away = {}
    for rid, pid in list(index.owners.items()):
        if pid in folder and rid in live and live[rid] != folder[pid]:
            away.setdefault(pid, []).append(rid)
    boxes, todo = {}, []
    for p in platforms:
        system, pid = p["_system"], p["id"]
        base = boxes.get(system)
        if base is None:
            base = boxes[system] = onbox_box_sig(system, records, live)
        box = base if pid not in away else dict(base, away=sorted(away[pid]), any=True)
        romm = onbox_romm_sig(p)
        if not romm[0] or not box["any"]:
            if not index.fresh(pid, system, box, romm, now) or index.count(pid):
                index.put(pid, system, box, romm, (), now)        # none of it can be here: no request
        elif not index.fresh(pid, system, box, romm, now):
            todo.append((p, box, romm))
    index.save()
    asked = 0
    for p, box, romm in sorted(todo, key=lambda t: t[2][0]):
        if alive is not None and not alive():
            break
        try:
            ids = onbox_list(api, library, p, alive, pause)
        except (_core.RommError, OSError):
            index.forget(p["id"])
            index.save()
            raise
        if ids is None:
            break
        index.put(p["id"], p["_system"], box, romm, ids, now)
        index.save()
        asked += 1
    return asked
