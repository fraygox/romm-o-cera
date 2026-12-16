"""Collections kept on this box: a RomM collection marked Keep on this box gets the games added
to it later downloaded by themselves, as ordinary downloads.

What's kept is, per collection, the ids of the games it held when last looked at ("seen"). A
round compares RomM's list of collections (each comes with its game ids) with that: an id not
seen before is a game added in RomM, and is queued unless it's here. A game is only ever queued
by this the round it first shows up, so one deleted on the box, or whose download was cancelled,
stays away. A collection RomM no longer has stops being kept. Regular and smart collections
only: RomM's virtual ones (by genre, by company) aren't kept."""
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
