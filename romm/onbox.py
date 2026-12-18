"""Which of RomM's games are on this box, known ahead of the screens that count them.

OnBox is one index: per RomM platform, the ids of its games that are here by the rule the lists
tick them (Library.is_installed: an install record with a file still there, or a game file by
RomM's file name, so a game copied over by hand counts). Collections, Home and Platforms read
their "4 of 12 here" from it by set arithmetic on ids they already hold; a platform the index
doesn't know yet is counted as before it existed (the app's own install records).

onbox_pass() keeps it true, off the UI thread, one platform and one request at a time. Each
platform's answer is kept with a signature of both sides: the box's (the game names in its
folder that no install record owns, and the ids of the records with a file still there) and
RomM's (the platform's game count, size and date). A platform is listed from RomM again only
when its signature changed, or its answer is ONBOX_MAX_AGE old; one whose folder holds no game
needs no request at all. What the app itself changes (a download landing, a game deleted) goes
into the ids and the signature together (OnBox.note), so it costs no request either. A request
that fails leaves its platform unknown, never zero.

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


def onbox_box_sig(system, records):
    """The box's side for one system folder: {"names": a digest of its game names that no install
    record owns, "recs": the ids of its records with a file still there, "any": whether a game of
    it can be here at all}. records: Library.snapshot()."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    try:
        names = [n for n in os.listdir(sysdir) if _library.is_game_name(n, system)]
    except OSError:
        names = []
    recs, owned = [], set()
    for rid, rec in records.items():
        if not isinstance(rec, dict) or rec.get("system") != system:
            continue
        paths = [p for p in rec.get("paths") or [] if isinstance(p, str)]
        if not any(os.path.exists(p) for p in paths):
            continue
        recs.append(str(rid))
        for p in paths + [p for p in rec.get("files") or {} if isinstance(p, str)]:
            rel = os.path.relpath(p, sysdir)
            if not rel.startswith(os.pardir):
                owned.add(rel.split(os.sep, 1)[0])
    digest = hashlib.sha1("\0".join(sorted(n for n in names if n not in owned)).encode("utf-8", "surrogatepass"))
    return {"names": digest.hexdigest(), "recs": sorted(recs), "any": bool(names or recs)}


class OnBox:
    """The index for one RomM server: {platform id: its games here}. Read from any thread; a
    change bumps `version`, which is all a screen needs to look at each frame."""

    def __init__(self, server=""):
        self.lock = threading.Lock()
        self.server = server or ""
        self.entries = {}           # platform id -> {"system", "names", "recs": set, "romm", "ids": set, "at"}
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
            and e["recs"] == set(box["recs"]) and 0 <= now - e["at"] < ONBOX_MAX_AGE

    # ---- changing
    def put(self, pid, system, box, romm, ids, now=None):
        entry = {"system": system, "names": box["names"], "recs": set(box["recs"]), "romm": list(romm),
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

    def keep_only(self, pids):
        for pid in [p for p in list(self.entries) if p not in pids]:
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
                                     "recs": {str(i) for i in e["recs"]}, "romm": list(e["romm"]),
                                     "ids": {int(i) for i in e["ids"]}, "at": float(e["at"])}
            except (KeyError, TypeError, ValueError):
                continue
        with self.lock:
            self.entries, self.dirty = entries, False
            self.version += 1
        return self

    def save(self):
        """Write it down if it changed (the other servers' parts kept, the latest ONBOX_SERVERS)."""
        with self.lock:
            if not self.dirty or not self.server:
                return False
            mine = {"saved": time.time(), "platforms": {
                str(pid): {"system": e["system"], "names": e["names"], "recs": sorted(e["recs"]), "romm": e["romm"],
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
    pages (the caller lets the UI's own requests go first)."""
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
        if not items or off >= (got.get("total") or 0):
            return ids
        if pause is not None:
            pause()


def onbox_pass(index, api, library, platforms, alive=None, pause=None, now=None):
    """Bring index in line with the box and RomM: every platform (the app's mapped ones, each
    with "_system") looked at, and only those whose signature changed listed from RomM, the
    smallest first. Saved as it goes. Returns the number of platforms listed; a request that
    fails leaves its platform unknown and ends the pass (raised on: _core.RommError, OSError)."""
    records = library.snapshot()
    boxes, todo = {}, []
    for p in platforms:
        system, pid = p.get("_system"), p["id"]
        if not system:
            continue
        box = boxes.get(system)
        if box is None:
            box = boxes[system] = onbox_box_sig(system, records)
        romm = onbox_romm_sig(p)
        if not romm[0] or not box["any"]:
            if not index.fresh(pid, system, box, romm, now) or index.count(pid):
                index.put(pid, system, box, romm, (), now)        # none of it can be here: no request
        elif not index.fresh(pid, system, box, romm, now):
            todo.append((p, box, romm))
    index.keep_only({p["id"] for p in platforms})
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
