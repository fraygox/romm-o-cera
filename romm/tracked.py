"""Collections kept on this box: a RomM collection marked Keep on this box gets the games added
to it later downloaded by themselves, as ordinary downloads.

What's kept is, per collection, the ids of the games it held when last looked at ("seen"). A
round compares RomM's list of collections (each comes with its game ids) with that: an id not
seen before is a game added in RomM, and is queued unless it's here. A game is only ever queued
by this the round it first shows up, so one deleted on the box, or whose download was cancelled,
stays away. A game taken out of the collection in RomM is never deleted by itself: tracked_left says
which those are, and the collection's Actions offer to delete the ones still here. A collection RomM no longer has stops being kept. Regular and smart collections
only: RomM's virtual ones (by genre, by company) aren't kept.

Also here: the collections opened lately on this box (Home's Collections tab lists them first),
per RomM server, newest first."""
import json
import os
import time

from . import core as _core

TRACK_EVERY = 900             # seconds between rounds while the app is open
TRACK_FIRST = 20              # the first one, this long after connecting
TRACK_PARAMS = ("collection_id", "smart_collection_id")


def tracked_path():
    return os.path.join(_core.DATA_DIR, "kept-collections.json")


def tracked_key(param, cid):
    return "%s:%s" % (param, cid)


def tracked_load():
    """{key: {"param", "id", "name", "server", "since", "checked", "seen": [game ids]}}."""
    try:
        with open(tracked_path()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(got, dict):
        return {}
    return {k: v for k, v in got.items()
            if isinstance(v, dict) and v.get("param") in TRACK_PARAMS and isinstance(v.get("id"), int)
            and isinstance(v.get("seen"), list) and k == tracked_key(v["param"], v["id"])}


def tracked_save(records):
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_json(tracked_path(), records)


def tracked_update(change):
    """Change what's kept, as it is on disk now: change(records) alters tracked_load()'s answer in place,
    which is saved and returned. The app and the background downloader both write this file (each notes
    the games it queued as seen), each from a copy read earlier: saving that copy whole would undo what the
    other noted since, and a game it queued that was cancelled since would be queued again as new. So every
    writer says only what it changes, under one lock (its file opened to append, as every lock file here:
    never emptied, whatever is in one). Raises OSError (nothing saved)."""
    import fcntl
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    with open(tracked_path() + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        records = tracked_load()
        change(records)
        tracked_save(records)
    return records


def tracked_record(param, cid, name, rom_ids, server, now=None):
    return {"param": param, "id": cid, "name": name, "server": server,
            "since": time.time() if now is None else now, "checked": None,
            "seen": sorted({i for i in rom_ids if isinstance(i, int)})}


def tracked_plan(records, listing, server):
    """What a round finds. listing: {param: [RomM's collection records] or None when that list
    couldn't be had}; server: the RomM in use (records of another are left alone).

    Returns (new, gone): new {key: [ids of games added since it was last looked at]} for every
    collection looked at (an empty list: nothing new), gone [keys RomM no longer has]."""
    new, gone = {}, []
    by = {p: ({c["id"]: c for c in lst if isinstance(c, dict) and "id" in c} if lst is not None else None)
          for p, lst in listing.items()}
    for key, rec in records.items():
        have = by.get(rec["param"])
        if rec.get("server") != server or have is None:
            continue
        c = have.get(rec["id"])
        if c is None:
            gone.append(key)
            continue
        ids = c.get("rom_ids")
        if not isinstance(ids, list):
            continue                                    # (a RomM that doesn't say: nothing to compare)
        seen = set(rec["seen"])
        new[key] = [i for i in ids if isinstance(i, int) and i not in seen]
    return new, gone


def tracked_seen(rec, ids, now=None):
    """The record after a round that dealt with these newly added ids."""
    rec["seen"] = sorted(set(rec["seen"]) | set(ids))
    rec["checked"] = time.time() if now is None else now
    return rec


def tracked_left(records, listing, server):
    """{key: ids of the games that were in a kept collection and aren't now}, listing and server as for
    tracked_plan. Never one another kept collection holds (as RomM lists it now, or as last seen when it
    doesn't say), and none at all for a collection RomM doesn't have, lists empty or gives no games for:
    that isn't somebody taking a game out."""
    now = {}
    for key, rec in records.items():
        if rec.get("server") == server:
            c = next((c for c in listing.get(rec["param"]) or [] if isinstance(c, dict) and c.get("id") == rec["id"]), None)
            ids = c.get("rom_ids") if c else None
            now[key] = {i for i in ids if isinstance(i, int)} if isinstance(ids, list) else set()
    out = {}
    for key, ids in now.items():
        held = set().union(*(got or set(records[k]["seen"]) for k, got in now.items() if k != key))
        out[key] = sorted(set(records[key]["seen"]) - ids - held) if ids else []
    return out


def tracked_forget(rec, ids):
    """These games left the collection and the box: put back in it in RomM, they're new again."""
    rec["seen"] = sorted(set(rec["seen"]) - set(ids))
    return rec


# A delete of games that left a collection is two writes, the files' and this file's, and the app can end
# between them. So the ids are noted as "leaving" before their files go, and settled by what's on the box
# after: at the end of the delete, or by the next round of whichever process looks first.

def tracked_leaving(records, ids, server):
    """Note in every record of server's that has seen them that these games are about to be deleted."""
    for rec in records.values():
        mine = set(ids) & set(rec["seen"])
        if mine and rec.get("server") == server:
            rec["leaving"] = sorted(mine.union(_leaving(rec)))


def _leaving(rec):
    return {i for i in rec["leaving"] if isinstance(i, int)} if isinstance(rec.get("leaving"), list) else set()


def tracked_unsettled(records, server):
    """The games noted as leaving in server's records (a set of ids; empty when every delete was settled)."""
    return set().union(*(_leaving(r) for r in records.values() if r.get("server") == server))


def tracked_settle(records, ids, gone, server):
    """The delete of these games is over: the gone ones are forgotten, the rest are as they were."""
    for rec in records.values():
        if rec.get("server") == server:
            tracked_forget(rec, gone)
            still = _leaving(rec) - set(ids)
            if still:
                rec["leaving"] = sorted(still)
            else:
                rec.pop("leaving", None)


# ------------------------------------------------------------------ opened lately

RECENT_KEEP = 60              # collections remembered as opened, per server


def recent_path():
    return os.path.join(_core.DATA_DIR, "recent-collections.json")


def _recent_all():
    try:
        with open(recent_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def recent_collections(server):
    """The collections opened on this box from server, newest first: [(param, id)]."""
    out = []
    for e in _recent_all().get(server or "") or []:
        if isinstance(e, list) and len(e) >= 2 and isinstance(e[0], str) and isinstance(e[1], (int, str)):
            out.append((e[0], e[1]))
    return out


def note_collection_opened(param, cid, server, now=None):
    """Remember that a collection of server's was opened: it goes first in recent_collections.
    False when it couldn't be saved (nothing else depends on it)."""
    d = _recent_all()
    keep = [e for e in d.get(server or "") or [] if isinstance(e, list) and e[:2] != [param, cid]]
    d[server or ""] = [[param, cid, int(now if now is not None else time.time())]] + keep[:RECENT_KEEP - 1]
    try:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        _core.atomic_write_json(recent_path(), d, sync=False)
    except OSError:
        return False
    return True
