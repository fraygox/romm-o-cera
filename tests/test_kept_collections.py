"""Collections kept on this box: the games added to one in RomM download by themselves
(romm/tracked.py, App.track_tick, the Keep on this box row of a collection's Actions)."""
import os
import time

import pytest
import requests

import rommlib

SERVER = "http://romm"


def _rec(cid, seen, param="collection_id", server=SERVER):
    return rommlib.tracked_record(param, cid, "C%d" % cid, seen, server, now=1000)


def test_what_a_round_finds():
    records = {"collection_id:1": _rec(1, [1, 2]), "collection_id:2": _rec(2, [5]),
               "collection_id:3": _rec(3, [7]), "smart_collection_id:1": _rec(1, [9], "smart_collection_id"),
               "collection_id:4": _rec(4, [1], server="http://other"), "collection_id:5": _rec(5, [1])}
    listing = {"collection_id": [{"id": 1, "rom_ids": [2, 3, 1, 4]}, {"id": 2, "rom_ids": []},
                                 {"id": 4, "rom_ids": [1, 2]}, {"id": 5}],
               "smart_collection_id": None}
    new, gone = rommlib.tracked_plan(records, listing, SERVER)
    assert new == {"collection_id:1": [3, 4],          # added in RomM, in RomM's order
                   "collection_id:2": []}              # emptied there: nothing to get, nothing is deleted
    assert gone == ["collection_id:3"]                 # RomM no longer has it
    # the smart list couldn't be had, another server's record, a RomM that gives no ids: left alone


def test_a_game_is_only_ever_new_once():
    rec = _rec(1, [1, 2])
    rommlib.tracked_seen(rec, [3], now=2000)
    assert rec["seen"] == [1, 2, 3] and rec["checked"] == 2000
    assert rommlib.tracked_plan({"collection_id:1": rec}, {"collection_id": [{"id": 1, "rom_ids": [1, 3]}]}, SERVER) == \
        ({"collection_id:1": []}, [])
    # taken out of the collection and put back: not new again
    assert rommlib.tracked_plan({"collection_id:1": rec}, {"collection_id": [{"id": 1, "rom_ids": [1, 2, 3]}]}, SERVER)[0] == \
        {"collection_id:1": []}


def test_the_store_survives_a_broken_file_and_drops_what_it_cant_read(isolated):
    assert rommlib.tracked_load() == {}
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    with open(rommlib.tracked_path(), "w") as f:
        f.write("{not json")
    assert rommlib.tracked_load() == {}
    good = _rec(1, [3, 1, 3])
    assert good["seen"] == [1, 3]
    rommlib.tracked_save({"collection_id:1": good, "collection_id:9": dict(good), "x": 5,
                          "virtual_collection_id:1": dict(good, param="virtual_collection_id")})
    assert rommlib.tracked_load() == {"collection_id:1": good}


# ---------------------------------------------------------------- the app, against the mock RomM

def mock(url, **body):
    r = requests.post(url + "/mock/collection", json=body, timeout=10)
    return r.status_code, r.json()


@pytest.fixture
def app(isolated, rb, monkeypatch, fast_mock_url):
    import pygame
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    rommlib.save_config(dict(rommlib.DEFAULT_CONFIG, url=fast_mock_url, token="demo"), force=True)
    pygame.init()
    a = rb.App(None, headless=True)

    def bg(fn, done=None, err=None):              # at once, in this thread
        try:
            res = fn()
        except Exception as e:
            return err(e) if err else None
        if done:
            done(res)
    monkeypatch.setattr(a, "bg", bg)
    a.said = []
    monkeypatch.setattr(a, "toast", lambda msg, color=None, **k: a.said.append(msg))
    a.load_platforms()
    assert a.status == "Online"
    a.url = fast_mock_url
    yield a
    mock(fast_mock_url, restore=True)
    a.downloader.hold = True
    for j in list(a.downloader.jobs):
        a.downloader.cancel_job(j)


def collections(app, rb):
    scr = rb.CollectionScreen(app)
    app.push(scr)
    assert scr.kinds
    return scr


def find(scr, pred):
    return next(it for k in scr.kinds for it in k["items"] if not rb_door(it) and pred(it))


def rb_door(it):
    return bool(it.get("browse") or it.get("screen"))


def outside(app, it, n=1):
    """n small games RomM has that aren't in the collection nor on the box, of a system the box has."""
    pid = next(p["id"] for p in app.platforms if p.get("_system") == "gba")
    roms = app.api.roms(platform_ids=[pid], limit=60)["items"]
    out = [r for r in sorted(roms, key=lambda r: r["fs_size_bytes"])
           if r["id"] not in it["rom_ids"] and not r.get("has_multiple_files")][:n]
    assert len(out) == n
    return out


def round_(app):
    app.track_at = 0
    app.track_gen = app.conn_gen
    app.track_tick()
    assert not app.track_busy


def test_keeping_a_collection_and_getting_what_is_added_to_it_in_romm(app, rb):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and 3 <= it["count"] <= 30)
    assert app.kept(it) is None and scr.kinds[0]["key"] != "kept"
    scr.keep(it, True)
    assert app.kept(it)["seen"] == sorted(it["rom_ids"])
    assert scr.kinds[0]["key"] == "kept" and scr.current()[1]["id"] == it["id"] and scr.current_tab()["key"] == "kept"
    assert "Keeping %s on this box" % it["full"] in app.said
    assert rommlib.tracked_load().keys() == app.tracked.keys()       # it's on disk
    app.modal = None                                                 # (the Download the rest dialog: not taken)
    round_(app)
    assert not app.downloader.jobs                                   # nothing added in RomM: nothing queued
    assert app.kept(it)["checked"]
    a, b = outside(app, it, 2)
    mock(app.url, id=it["id"], add=[a["id"], b["id"]])
    round_(app)
    assert {j.rom["id"] for j in app.downloader.jobs} == {a["id"], b["id"]}
    assert any(s.startswith("Added in RomM to %s: 2 games queued" % it["full"]) for s in app.said)
    for j in list(app.downloader.jobs):                              # cancelled on the box: it stays away
        app.downloader.cancel_job(j)
    end = time.time() + 10                                           # (a download under way takes a moment to stop)
    while any(j.active for j in app.downloader.jobs) and time.time() < end:
        time.sleep(0.02)
    n = len(app.downloader.jobs)
    round_(app)
    assert len(app.downloader.jobs) == n and not any(j.active for j in app.downloader.jobs)


def test_a_first_round_after_connecting_waits_a_little_and_rounds_keep_their_distance(app, rb):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    app.keep_collection(it)
    app.track_tick(now=1000.0)
    assert app.track_at == 1000.0 + rommlib.TRACK_FIRST and app.kept(it)["checked"] is None
    app.track_tick(now=1000.0 + rommlib.TRACK_FIRST)
    assert app.kept(it)["checked"] and app.track_at == 1000.0 + rommlib.TRACK_FIRST + rommlib.TRACK_EVERY


def test_a_game_already_here_or_with_no_system_on_the_box_is_not_queued_and_not_asked_about_again(app, rb, monkeypatch):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    app.keep_collection(it)
    a, b = outside(app, it, 2)
    monkeypatch.setattr(app.library, "is_installed", lambda rom, system: rom["id"] == a["id"])
    monkeypatch.setattr(app, "system_for", lambda rom: None if rom["id"] == b["id"] else "gba")
    mock(app.url, id=it["id"], add=[a["id"], b["id"]])
    round_(app)
    assert not app.downloader.jobs and {a["id"], b["id"]} <= set(app.kept(it)["seen"])


def test_many_games_added_at_once_come_from_one_listing(app, rb, monkeypatch):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and 3 <= it["count"] <= 30)
    app.keep_collection(it)
    new = outside(app, it, app.TRACK_ONE_BY_ONE + 2)
    mock(app.url, id=it["id"], add=[r["id"] for r in new])
    monkeypatch.setattr(app.api, "rom", lambda i: pytest.fail("asked for one game"))
    round_(app)
    assert {j.rom["id"] for j in app.downloader.jobs} == {r["id"] for r in new}


def test_a_few_games_added_at_once_come_in_one_request_and_one_each_from_an_older_romm(app, rb, monkeypatch):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and 3 <= it["count"] <= 30)
    app.keep_collection(it)
    app.downloader.hold = True
    new = outside(app, it, 5)
    mock(app.url, id=it["id"], add=[r["id"] for r in new[:3]])
    one = app.api.rom
    monkeypatch.setattr(app.api, "rom", lambda i: pytest.fail("asked for one game"))
    round_(app)
    assert {j.rom["id"] for j in app.downloader.jobs} == {r["id"] for r in new[:3]}
    assert all(j.rom.get("files") for j in app.downloader.jobs)      # each with its files, as its own record has
    asked = []
    monkeypatch.setattr(app.api, "rom", lambda i: asked.append(i) or one(i))
    rommlib.ROM_IDS_OK.clear()
    try:
        requests.post(app.url + "/mock/rom-ids", json={"on": False}, timeout=10)     # a RomM older than 5.5
        mock(app.url, id=it["id"], add=[r["id"] for r in new[3:]])
        round_(app)
    finally:
        requests.post(app.url + "/mock/rom-ids", json={"on": True}, timeout=10)
    assert {j.rom["id"] for j in app.downloader.jobs} == {r["id"] for r in new}
    assert sorted(asked) == sorted(r["id"] for r in new[3:]) and rommlib.ROM_IDS_OK == {app.api.base: False}


def test_a_smart_collection_is_kept_too(app, rb):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "smart_collection_id")
    scr.keep(it, True)
    app.modal = None
    a, = outside(app, it)
    mock(app.url, id=it["id"], smart=True, add=[a["id"]])
    round_(app)
    assert [j.rom["id"] for j in app.downloader.jobs] == [a["id"]]


def test_romm_failing_leaves_everything_for_the_next_round(app, rb, monkeypatch):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    app.keep_collection(it)
    a, = outside(app, it)
    mock(app.url, id=it["id"], add=[a["id"]])
    real = app.api.rom

    def down(i):
        raise rommlib.RommError("RomM error HTTP 502 on /api/roms/%d" % i)
    monkeypatch.setattr(app.api, "rom", down)
    round_(app)
    assert not app.downloader.jobs and a["id"] not in app.kept(it)["seen"]
    monkeypatch.setattr(app.api, "collections", lambda: (_ for _ in ()).throw(rommlib.RommError("Offline")))
    round_(app)
    assert app.kept(it) is not None                                  # a list that couldn't be had: not "gone"
    monkeypatch.undo()
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: done(fn()) if done else fn())
    monkeypatch.setattr(app, "toast", lambda msg, color=None, **k: app.said.append(msg))
    assert app.api.rom is not down and real
    round_(app)
    assert [j.rom["id"] for j in app.downloader.jobs] == [a["id"]]


def test_a_collection_deleted_in_romm_stops_being_kept_and_says_so(app, rb):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    app.keep_collection(it)
    mock(app.url, id=it["id"], delete=True)
    round_(app)
    assert app.kept(it) is None and rommlib.tracked_load() == {}
    assert any("%s is no longer in RomM" % it["full"] in s for s in app.said)


def test_stop_keeping_it_and_the_actions_rows(app, rb):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    row = lambda: [e[0] for e in app.modal.entries if e][-2]         # noqa: E731  (the last: View)
    scr.menu(it)
    assert row() == "Keep on this box"
    scr.keep(it, True)
    app.modal = None
    scr.menu(scr.current()[1])
    assert row() == "Stop keeping it on this box"
    scr.keep(it, False)
    assert app.kept(it) is None and scr.kinds[0]["key"] != "kept" and scr.current()[1]["id"] == it["id"]
    assert rommlib.tracked_load() == {}
    a, = outside(app, it)
    mock(app.url, id=it["id"], add=[a["id"]])
    round_(app)
    assert not app.downloader.jobs
    door = next(x for k in scr.kinds for x in k["items"] if x.get("browse"))
    v = rb.CollectionScreen(app, door["browse"], door["name"])       # RomM's own groupings can't be kept
    app.push(v)
    v.menu(v.current()[1])
    assert "Keep on this box" not in [e[0] for e in app.modal.entries if e]


def test_another_romm_s_kept_collections_are_left_alone(app, rb):
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    app.keep_collection(it)
    key = rommlib.tracked_key(it["param"], it["id"])
    app.tracked[key]["server"] = "http://another"
    assert app.kept(it) is None
    a, = outside(app, it)
    mock(app.url, id=it["id"], add=[a["id"]])
    round_(app)
    assert not app.downloader.jobs and key in app.tracked


# ------------------------------------------------------------ seen only for what's safely queued; two writers

def test_a_game_whose_queue_could_not_be_saved_is_not_noted_as_seen(app, rb, monkeypatch):
    """Noted as seen over a queue that isn't on disk, an app that ended there left the game neither queued
    nor new. The next round, the queue saved, notes it."""
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    app.keep_collection(it)
    a, = outside(app, it)
    mock(app.url, id=it["id"], add=[a["id"]])
    app.downloader.hold, app.downloader.persist = True, True
    real = app.downloader._save_queue

    def full():
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(app.downloader, "_save_queue", full)
    round_(app)
    assert [j.rom["id"] for j in app.downloader.jobs] == [a["id"]] and not app.downloader.saved()
    assert a["id"] not in app.kept(it)["seen"] and a["id"] not in rommlib.tracked_load()[rommlib.tracked_key("collection_id", it["id"])]["seen"]
    monkeypatch.setattr(app.downloader, "_save_queue", real)
    round_(app)
    assert app.downloader.saved() and a["id"] in app.kept(it)["seen"]
    assert len(app.downloader.jobs) == 1                             # (queued once)


def test_a_collection_stopped_while_that_could_not_be_saved_is_stopped_by_the_next_save(app, rb, monkeypatch):
    """Each save says only its own change. The stop that couldn't be saved (a full disk) was never said
    again: the file kept the collection, and a background downloader went on fetching what was added."""
    scr = collections(app, rb)
    one = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    two = find(scr, lambda it: it["param"] == "collection_id" and it["id"] != one["id"])
    key = rommlib.tracked_key("collection_id", one["id"])
    app.keep_collection(one)
    real = rommlib.tracked_save

    def full(records):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib._tracked, "tracked_save", full)
    app.keep_collection(one, False)
    assert app.kept(one) is None and key in rommlib.tracked_load()   # stopped here, said so, not on disk
    assert any("Couldn't save that" in s for s in app.said)
    app.track_tick(now=0.0)                                          # (not tried again at every frame)
    assert key in rommlib.tracked_load() and len(app.track_unsaved) == 1
    monkeypatch.setattr(rommlib._tracked, "tracked_save", real)
    app.keep_collection(two)                                         # another change, saved: the stop goes with it
    assert set(rommlib.tracked_load()) == {rommlib.tracked_key("collection_id", two["id"])} and not app.track_unsaved
    # with no other change: by itself a little later, and as the app exits
    monkeypatch.setattr(rommlib._tracked, "tracked_save", full)
    app.keep_collection(two, False)
    monkeypatch.setattr(rommlib._tracked, "tracked_save", real)
    app.track_tick(now=app.track_retry + 1)
    assert rommlib.tracked_load() == {} and not app.track_unsaved
    app.keep_collection(one)
    monkeypatch.setattr(rommlib._tracked, "tracked_save", full)
    app.keep_collection(one, False)
    monkeypatch.setattr(rommlib._tracked, "tracked_save", real)
    assert app.track_unsaved_save() and rommlib.tracked_load() == {}


def test_what_a_background_downloader_noted_is_not_undone_by_the_apps_older_copy(app, rb):
    """Both write the kept collections' file. The app read it before the downloader noted a game it
    queued: saving another change, or its own round, keeps that note; taking the queue over reads it."""
    scr = collections(app, rb)
    one = find(scr, lambda it: it["param"] == "collection_id" and it["count"] >= 3)
    two = find(scr, lambda it: it["param"] == "collection_id" and it["id"] != one["id"])
    app.keep_collection(one)
    key = rommlib.tracked_key("collection_id", one["id"])
    a, b = outside(app, one, 2)

    def worker(i):                                                   # (as kept_round notes one)
        rommlib.tracked_update(lambda recs: rommlib.tracked_seen(recs[key], [i]))
    worker(a["id"])
    assert a["id"] not in app.kept(one)["seen"]                      # the app's copy is the older one
    app.keep_collection(two)                                         # a change to another collection
    assert a["id"] in rommlib.tracked_load()[key]["seen"] and a["id"] in app.kept(one)["seen"]
    worker(b["id"])
    app.take_over_downloads()
    assert b["id"] in app.kept(one)["seen"]
    worker(987654)
    app.keep_collection(two, False)
    assert 987654 in rommlib.tracked_load()[key]["seen"] and rommlib.tracked_key("collection_id", two["id"]) not in rommlib.tracked_load()
    # one the app stopped keeping isn't brought back by a downloader that began before
    app.keep_collection(one, False)
    rommlib.tracked_update(lambda recs: key in recs and rommlib.tracked_seen(recs[key], [1]))
    assert rommlib.tracked_load() == {} and app.kept(one) is None


# ---------------------------------------------------------------- games that left a kept collection in RomM

def test_which_games_left_a_kept_collection():
    records = {"collection_id:1": _rec(1, [1, 2, 3, 4]), "collection_id:2": _rec(2, [3, 9]),
               "smart_collection_id:7": _rec(7, [4, 8], "smart_collection_id"), "collection_id:5": _rec(5, [6]),
               "collection_id:6": _rec(6, [6]), "collection_id:8": _rec(8, [1], server="http://other")}
    listing = {"collection_id": [{"id": 1, "rom_ids": [1]}, {"id": 2, "rom_ids": [3]}, {"id": 5, "rom_ids": []},
                                 {"id": 8, "rom_ids": [2]}],
               "smart_collection_id": None}
    assert rommlib.tracked_left(records, listing, SERVER) == {
        "collection_id:1": [2],              # 3 is in another kept one, 4 in one RomM couldn't list just now
        "collection_id:2": [9],
        "smart_collection_id:7": [],         # not listed
        "collection_id:5": [],               # listed empty
        "collection_id:6": []}               # gone from RomM
    assert rommlib.tracked_forget(_rec(1, [1, 2, 3]), [2, 9])["seen"] == [1, 3]


def on_box(app, rom, group=None):
    """rom on the box as the app downloads it."""
    d = os.path.join(rommlib.ROMS_ROOT, "gba")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, rom["fs_name_no_ext"] + ".gba")
    with open(p, "wb") as f:
        f.write(b"x" * 1000)
    app.library.mark(rom, "gba", [p], group=group)
    return p


@pytest.fixture
def left(app, rb):
    """(screen, collection, two games kept with it and here, their files), both taken out of it in RomM."""
    scr = collections(app, rb)
    it = find(scr, lambda it: it["param"] == "collection_id" and 3 <= it["count"] <= 30)
    roms = outside(app, it, 2)
    mock(app.url, id=it["id"], add=[r["id"] for r in roms])
    scr.load()
    it = find(scr, lambda x: x["id"] == it["id"] and x["param"] == "collection_id")
    scr.keep(it, True)
    app.modal = None
    paths = [on_box(app, r) for r in roms]
    mock(app.url, id=it["id"], remove=[r["id"] for r in roms])
    scr.load()
    scr.tab = "kept"
    return scr, scr.current()[1], roms, paths


def row(app, scr, it):
    scr.menu(it)
    e = next((e for e in app.modal.entries if e and "left it" in e[0]), None)
    app.modal = None
    return e


def test_games_that_left_are_offered_named_and_deleted_and_download_again_when_put_back(app, rb, left):
    scr, it, roms, paths = left
    ids = {r["id"] for r in roms}
    assert {r["id"] for r in scr.left_rows(it)} == ids
    round_(app)
    assert all(os.path.exists(p) for p in paths)                      # nothing goes by itself
    e = row(app, scr, it)
    assert e[0] == "Delete 2 games that left it" and e[4] == "danger"
    e[2]()
    ask = app.modal
    assert isinstance(ask, rb.Confirm) and all(r["name"] in ask.body for r in roms) and it["full"] in ask.body
    assert all(os.path.exists(p) for p in paths)
    app.modal = None
    ask.on_ok()
    assert not any(os.path.exists(p) for p in paths)
    assert row(app, scr, it) is None and not ids & set(app.kept(it)["seen"])
    round_(app)
    assert not app.downloader.jobs
    app.downloader.hold = True
    mock(app.url, id=it["id"], add=[roms[0]["id"]])
    round_(app)
    assert [j.rom["id"] for j in app.downloader.jobs] == [roms[0]["id"]]


def test_what_isnt_offered(app, rb, left, monkeypatch):
    scr, it, (a, b), paths = left
    key = rommlib.tracked_key(it["param"], it["id"])
    found = lambda: {r["id"] for r in scr.find_left()[key]}          # noqa: E731
    assert found() == {a["id"], b["id"]}
    other = find(scr, lambda x: x["param"] == "collection_id" and x["id"] != it["id"])
    app.keep_collection(other)                                       # in another kept collection
    mock(app.url, id=other["id"], add=[a["id"]])
    assert found() == {b["id"]}
    app.keep_collection(other, False)                                # in one that isn't kept: offered
    assert found() == {a["id"], b["id"]}
    real = app.api.roms_by_id
    monkeypatch.setattr(app.api, "roms_by_id", lambda ids, **k: {i: r for i, r in real(ids, **k).items() if i != a["id"]})
    assert found() == {b["id"]}                                      # no longer in RomM: couldn't be had again
    monkeypatch.setattr(app.api, "roms_by_id", lambda ids, **k: {
        i: dict(r, fs_name="other.zip") if i == a["id"] else r for i, r in real(ids, **k).items()})
    assert found() == {b["id"]}                                      # another game under that id (another library)
    monkeypatch.setattr(app.api, "roms_by_id", real)
    app.library.update(lambda inst: inst.pop(str(a["id"])))          # not downloaded by the app
    assert found() == {b["id"]} and os.path.exists(paths[0])
    app.keep_collection(it, False)
    assert scr.left_rows(it) == [] and row(app, scr, it) is None     # no longer kept


def test_a_disc_set_is_offered_only_when_every_disc_left(app, rb, left):
    scr, it, (a, b), _paths = left
    key = rommlib.tracked_key(it["param"], it["id"])
    for ids, n in (([a["id"], b["id"]], 1), ([a["id"], b["id"], it["rom_ids"][0]], 0)):
        for r in (a, b):
            on_box(app, r, group={"id": "g", "base": "Lorem", "title": "Lorem", "rom_ids": ids})
        assert len(scr.find_left()[key]) == n


def test_it_is_looked_up_again_before_asking_and_romm_down_offers_nothing(app, rb, left, monkeypatch):
    scr, it, (a, b), paths = left
    e = row(app, scr, it)
    mock(app.url, id=it["id"], add=[a["id"], b["id"]])               # put back meanwhile
    e[2]()
    assert app.modal is None and app.said[-1] == "No game here has left %s any more" % it["full"]
    mock(app.url, id=it["id"], remove=[a["id"], b["id"]])
    scr.look_left()
    e = row(app, scr, it)

    def down():
        raise rommlib.RommError("RomM is down")
    monkeypatch.setattr(app.api, "collections", down)
    e[2]()
    assert app.modal is None and app.said[-1] == "RomM is down" and all(os.path.exists(p) for p in paths)


def test_a_game_that_couldnt_go_is_still_offered(app, rb, left, monkeypatch):
    scr, it, (a, b), _paths = left
    real = app.library.uninstall

    def busy(rom, system):
        if rom["id"] == a["id"]:
            raise rommlib.RommError("busy")
        return real(rom, system)
    monkeypatch.setattr(app.library, "uninstall", busy)
    scr.delete_left(it)
    app.modal.on_ok()
    assert {r["id"] for r in scr.left_rows(it)} == {a["id"]}
    assert a["id"] in app.kept(it)["seen"] and b["id"] not in app.kept(it)["seen"]


def test_a_file_a_game_still_kept_has_too_is_never_offered(app, rb, left, monkeypatch):
    """Two games in RomM can be one file on the box (the same one under famicom and nes): the one that left
    takes nothing while the other is still in a kept collection, or has an install record of its own."""
    scr, it, (a, b), _paths = left
    key = rommlib.tracked_key(it["param"], it["id"])
    found = lambda: {r["id"] for r in scr.find_left()[key]}          # noqa: E731
    twin = dict(a, id=it["rom_ids"][0], fs_name=a["fs_name_no_ext"].upper() + ".7z")
    real, asked = app.api.roms_all, []

    def roms_all(**k):
        asked.append(k["collection"])
        return real(**k) + [twin]
    monkeypatch.setattr(app.api, "roms_all", roms_all)
    assert app.library.is_installed(twin, "gba") and found() == {b["id"]}
    assert asked == [(it["param"], it["id"])]                        # only the kept ones are listed
    monkeypatch.setattr(app.api, "roms_all", real)
    assert found() == {a["id"], b["id"]}
    on_box(app, dict(twin, fs_name="x.zip"))                         # downloaded under its own id too: the same path
    assert found() == {b["id"]}


def test_a_look_that_ends_late_doesnt_bring_an_old_answer_back(app, rb, left, monkeypatch):
    scr, it, _roms, _paths = left
    ran = []
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: ran.append((fn, done)))
    scr.look_left()
    old = ran.pop()
    scr.look_left()
    ran.pop()[1]({})
    old[1]({rommlib.tracked_key(it["param"], it["id"]): [{"id": 1, "size": 1}]})
    assert scr.left_rows(it) == []


def test_a_playlist_naming_a_disc_that_stays_is_never_offered(app, rb, left):
    """Deleting a playlist deletes the discs it names that the app downloaded: another game's among them."""
    scr, it, (a, b), paths = left
    key = rommlib.tracked_key(it["param"], it["id"])
    m3u = os.path.join(os.path.dirname(paths[0]), a["fs_name_no_ext"] + ".m3u")
    with open(m3u, "w") as f:
        f.write(os.path.basename(paths[1]) + "\n")
    app.library.mark(a, "gba", [m3u])
    assert {r["id"] for r in scr.find_left()[key]} == {b["id"]}      # its own file alone: not the playlist's two
    os.remove(m3u)
    app.library.mark(a, "gba", [paths[0]])
    assert {r["id"] for r in scr.find_left()[key]} == {a["id"], b["id"]}


def test_smart_collections_that_cant_be_listed_offer_nothing(app, rb, left, monkeypatch):
    """What a kept smart collection holds isn't known then: its game may be the same file here."""
    scr, it, _roms, _paths = left
    app.keep_collection(find(scr, lambda x: x["param"] == "smart_collection_id"))

    def down():
        raise rommlib.RommError("RomM is down")
    monkeypatch.setattr(app.api, "smart_collections", down)
    with pytest.raises(rommlib.RommError):
        scr.find_left()
    scr.load()
    assert scr.left == {}


def test_one_put_back_while_the_question_is_up_stays(app, rb, left):
    scr, it, (a, b), paths = left
    scr.delete_left(it)
    ok, app.modal = app.modal.on_ok, None
    mock(app.url, id=it["id"], add=[a["id"]])
    ok()
    assert os.path.exists(paths[0]) and not os.path.exists(paths[1])
    assert a["id"] in app.kept(it)["seen"] and b["id"] not in app.kept(it)["seen"]


def test_every_one_put_back_or_romm_down_deletes_nothing(app, rb, left, monkeypatch):
    scr, it, (a, b), paths = left
    scr.delete_left(it)
    ok, app.modal = app.modal.on_ok, None

    def down():
        raise rommlib.RommError("RomM is down")
    real = app.api.collections
    monkeypatch.setattr(app.api, "collections", down)
    ok()
    assert "RomM is down" in app.said and all(os.path.exists(p) for p in paths) and not app.work
    monkeypatch.setattr(app.api, "collections", real)
    mock(app.url, id=it["id"], add=[a["id"], b["id"]])
    ok()
    assert app.said[-1] == "No game here has left %s any more" % it["full"] and all(os.path.exists(p) for p in paths)
    assert not any(s.startswith("Deleted 0") for s in app.said)


def test_the_app_ending_mid_delete_still_downloads_it_when_put_back(app, rb, left, monkeypatch):
    scr, it, (a, b), paths = left
    scr.delete_left(it)
    ok, app.modal = app.modal.on_ok, None
    real = app.library.uninstall

    def one_then_none(rom, system):
        if rom["id"] == b["id"]:
            raise SystemExit                                              # the power goes at the second
        return real(rom, system)
    monkeypatch.setattr(app.library, "uninstall", one_then_none)
    app.work, first = None, sorted([(a["id"], paths[0]), (b["id"], paths[1])], key=lambda x: x[0] == b["id"])
    with pytest.raises(SystemExit):
        ok()
    key = rommlib.tracked_key(it["param"], it["id"])
    there = {i for i, p in first if os.path.exists(p)}
    assert b["id"] in there
    app.tracked, app.work = rommlib.tracked_load(), None                  # started again
    round_(app)
    rec = rommlib.tracked_load()[key]
    assert "leaving" not in rec and {a["id"], b["id"]} & set(rec["seen"]) == there
    assert {r["id"] for r in scr.find_left()[key]} == there               # what stayed is still offered


def test_a_background_look_settles_a_delete_the_app_didnt_finish(app, rb, left):
    scr, it, (a, b), paths = left
    key = rommlib.tracked_key(it["param"], it["id"])
    rommlib.tracked_update(lambda recs: rommlib.tracked_leaving(recs, [a["id"], b["id"]], app.api.base))
    app.library.uninstall(a, "gba")
    app.downloader.hold = True
    assert rommlib.kept_round(app.api, app.downloader, app.library, app.system_for, lambda r: "gba") == []
    rec = rommlib.tracked_load()[key]
    assert "leaving" not in rec and a["id"] not in rec["seen"] and b["id"] in rec["seen"]


def test_a_delete_noted_nowhere_is_settled_at_its_end(app, rb, left, monkeypatch):
    """The lock can't even be opened while it runs: what went is still forgotten, once it can."""
    scr, it, (a, b), paths = left
    scr.delete_left(it)
    ok, app.modal = app.modal.on_ok, None
    real = rommlib._tracked.tracked_update

    def shut(change):
        raise OSError(30, "Read-only file system")
    monkeypatch.setattr(rommlib._tracked, "tracked_update", shut)
    ok()
    assert not any(os.path.exists(p) for p in paths) and app.track_unsaved
    monkeypatch.setattr(rommlib._tracked, "tracked_update", real)
    assert app.track_unsaved_save()
    assert not {a["id"], b["id"]} & set(rommlib.tracked_load()[rommlib.tracked_key(it["param"], it["id"])]["seen"])


def test_a_full_disk_doesnt_stop_the_delete_and_its_noted_after(app, rb, left, monkeypatch):
    scr, it, (a, b), paths = left
    scr.delete_left(it)
    ok, app.modal = app.modal.on_ok, None
    real, full = rommlib._tracked.tracked_save, [2]

    def save(records):
        if full[0]:
            full[0] -= 1
            raise OSError(28, "No space left on device")
        real(records)
    monkeypatch.setattr(rommlib._tracked, "tracked_save", save)
    ok()
    assert not any(os.path.exists(p) for p in paths) and not {a["id"], b["id"]} & set(app.kept(it)["seen"])
