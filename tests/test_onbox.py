"""What of RomM is on this box, known ahead (romm/onbox.py): the index counts by the rule the
lists tick (a game copied over by hand too), is saved per server with a signature of both sides
so only what changed is asked again, follows the app's own downloads and deletes with no
request, never turns a failed request into a zero, and stops when the connection changes. And
the screens that read it: Platforms, Collections, Home and a game list's count."""
import json
import os

import pytest

import rommlib

SERVER = "http://romm.test"


def _file(system, name, data=b"x"):
    p = os.path.join(rommlib.ROMS_ROOT, system, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _rom(rid, fs_name, pid=1):
    return {"id": rid, "name": os.path.splitext(fs_name)[0], "fs_name": fs_name,
            "fs_name_no_ext": os.path.splitext(fs_name)[0], "platform_id": pid}


class FakeApi:
    """RomM's game lists by platform, a page at a time; every request is written down."""
    base = SERVER

    def __init__(self, games):
        self.games, self.asked, self.fail, self.looked = games, [], (), []

    def roms(self, platform_ids=None, offset=0, limit=60, **kw):
        pid = platform_ids[0]
        self.asked.append((pid, offset))
        if pid in self.fail:
            raise rommlib.RommError("Timed out")
        mine = [r for r in self.games if r["platform_id"] == pid]
        return self.page(mine, offset, limit)

    def page(self, mine, offset, limit):
        return {"items": mine[offset:offset + limit], "total": len(mine)}

    rom_batch, roms_by_id = (lambda self, ids, files=True: None), rommlib.Api.roms_by_id     # (a RomM that can't: one each)

    def rom(self, rom_id):
        self.looked.append(rom_id)
        got = next((r for r in self.games if r["id"] == rom_id), None)
        if got is None:
            e = rommlib.RommError("HTTP 404")
            e.status = 404
            raise e
        return got


def _plats(games, extra=()):
    plats = [{"id": 1, "_system": "megadrive", "fs_size_bytes": 300, "updated_at": "2026-01-01"},
             {"id": 2, "_system": "gba", "fs_size_bytes": 500, "updated_at": "2026-01-01"}] + list(extra)
    for p in plats:
        p["rom_count"] = sum(1 for r in games if r["platform_id"] == p["id"])
    return plats


@pytest.fixture
def box(isolated):
    """A megadrive folder with one game copied by hand, one the app installed and one RomM
    doesn't have; a gba platform with nothing here. -> (library, api, platforms)"""
    lib = rommlib.Library()
    games = [_rom(10, "Tangle (World).md"), _rom(11, "Abbey (World).md"), _rom(12, "Away (World).md"),
             _rom(20, "Lorem (World).gba", 2), _rom(21, "Ipsum (World).gba", 2)]
    _file("megadrive", "Tangle (World).md")
    lib.mark(games[1], "megadrive", [_file("megadrive", "Abbey (World).md")])
    _file("megadrive", "Not In RomM.md")
    return lib, FakeApi(games), _plats(games)


def _look(index, box, **kw):
    lib, api, plats = box
    api.asked = []
    n = rommlib.onbox_pass(index, api, lib, plats, **kw)
    return n, sorted({pid for pid, _off in api.asked})


def test_the_index_counts_what_the_lists_tick_and_asks_only_where_a_game_can_be(box):
    index = rommlib.OnBox(SERVER)
    assert index.count(1) is None                                   # not known yet: no count, not a zero
    assert _look(index, box) == (1, [1])                            # gba's folder holds nothing: never asked
    assert index.ids(1) == {10, 11} and index.count(2) == 0         # copied by hand, and installed; not RomM's: no
    assert index.all_ids() == {10, 11}


def test_a_big_platform_is_read_a_page_at_a_time_pausing_between(box, monkeypatch):
    lib, api, plats = box
    monkeypatch.setattr(rommlib, "ONBOX_PAGE", 2)
    paused = []
    index = rommlib.OnBox(SERVER)
    rommlib.onbox_pass(index, api, lib, plats, pause=lambda: paused.append(len(api.asked)))
    assert api.asked == [(1, 0), (1, 2)] and paused == [1]          # one request at a time, a pause between two
    assert index.ids(1) == {10, 11}


def test_the_saved_index_is_shown_at_once_and_nothing_is_asked_again(box):
    _look(rommlib.OnBox(SERVER), box)
    index = rommlib.OnBox(SERVER).load()                            # the app opened again
    assert index.count(1) == 2 and index.count(2) == 0              # there before any look
    assert _look(index, box) == (0, [])
    assert json.load(open(rommlib.onbox_path()))["servers"][SERVER]["platforms"]["1"]["ids"] == [10, 11]


def test_a_game_copied_over_by_hand_has_its_platform_asked_again(box):
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    _file("megadrive", "Away (World).md")
    _file("gba", "Lorem (World).gba")
    _file("megadrive", "images/Tangle (World)-image.png")           # art isn't a game: changes nothing
    assert _look(index, box) == (2, [1, 2])
    assert index.ids(1) == {10, 11, 12} and index.ids(2) == {20}
    os.remove(os.path.join(rommlib.ROMS_ROOT, "gba", "Lorem (World).gba"))      # deleted from ES
    assert _look(index, box) == (0, []) and index.count(2) == 0     # an empty folder needs no request


def test_a_change_in_romm_has_only_that_platform_asked_again(box):
    lib, api, plats = box
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    _file("gba", "Lorem (World).gba")
    _look(index, box)
    api.games.append(_rom(13, "Not In RomM.md"))                    # RomM gained the game that was here all along
    plats[0]["rom_count"] += 1
    assert _look(index, box) == (1, [1]) and index.ids(1) == {10, 11, 13}
    plats[1]["updated_at"] = "2026-02-02"
    assert _look(index, box) == (1, [2])
    plats[1]["fs_size_bytes"] += 1
    assert _look(index, box) == (1, [2])
    assert _look(index, box) == (0, [])


def test_an_old_answer_is_asked_for_again(box):
    index = rommlib.OnBox(SERVER)
    _look(index, box, now=1000.0)
    assert _look(index, box, now=1000.0 + rommlib.ONBOX_MAX_AGE - 1) == (0, [])
    assert _look(index, box, now=1000.0 + rommlib.ONBOX_MAX_AGE + 1) == (1, [1])


def test_the_apps_own_download_and_delete_cost_no_request(box):
    lib, api, plats = box
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    away = api.games[2]
    lib.mark(away, "megadrive", [_file("megadrive", "Away (World).md")])        # a download landed
    v = index.version
    index.note("megadrive", 12, lib.is_installed(away, "megadrive"), lib.recorded(12), pid=1)
    assert index.ids(1) == {10, 11, 12} and index.version == v + 1             # at once
    assert _look(index, box) == (0, []) and index.ids(1) == {10, 11, 12}
    lib.uninstall(away, "megadrive")
    index.note("megadrive", 12, lib.is_installed(away, "megadrive"), lib.recorded(12))
    assert index.ids(1) == {10, 11}
    assert _look(index, box) == (0, [])
    assert rommlib.OnBox(SERVER).load().ids(1) == {10, 11}                      # and it was saved so


def test_a_download_the_app_didnt_see_has_its_platform_asked_again(box):
    lib, api, plats = box
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    lib.mark(api.games[2], "megadrive", [_file("megadrive", "Away (World).md")])    # landed with the app closed
    assert _look(index, box) == (1, [1]) and index.ids(1) == {10, 11, 12}
    os.remove(os.path.join(rommlib.ROMS_ROOT, "megadrive", "Away (World).md"))      # and deleted from ES
    assert _look(index, box) == (1, [1]) and index.ids(1) == {10, 11}


def test_a_failed_request_leaves_the_platform_unknown_never_zero(box):
    lib, api, plats = box
    index = rommlib.OnBox(SERVER)
    _file("gba", "Lorem (World).gba")
    api.fail = (1,)
    with pytest.raises(rommlib.RommError):
        _look(index, box)
    assert index.count(1) is None and index.count(2) == 1           # the smaller platform was done first
    api.fail = ()
    assert _look(index, box) == (1, [1]) and index.count(1) == 2
    _file("megadrive", "Away (World).md")                           # known, changed, and RomM fails: unknown again
    api.fail = (1,)
    with pytest.raises(rommlib.RommError):
        _look(index, box)
    assert index.count(1) is None and rommlib.OnBox(SERVER).load().count(1) is None


def test_a_connection_change_stops_the_look(box, monkeypatch):
    lib, api, plats = box
    monkeypatch.setattr(rommlib, "ONBOX_PAGE", 1)
    _file("gba", "Lorem (World).gba")
    index = rommlib.OnBox(SERVER)
    rommlib.onbox_pass(index, api, lib, plats, alive=lambda: len(api.asked) < 1)
    assert api.asked == [(2, 0)]                                    # nothing more was asked
    assert index.count(1) is None and index.count(2) is None        # and half an answer isn't one


def test_another_server_never_gets_this_ones_index(box):
    _look(rommlib.OnBox(SERVER), box)
    other = rommlib.OnBox("http://other.test").load()
    assert other.count(1) is None and other.all_ids() == set()
    lib, api, plats = box
    rommlib.onbox_pass(other, FakeApi([_rom(10, "Away (World).md")]), lib, plats[:1])
    assert other.ids(1) == set()                                    # its own answer for its own platform 1
    assert rommlib.OnBox(SERVER).load().ids(1) == {10, 11}          # and the first server's is still there
    assert set(json.load(open(rommlib.onbox_path()))["servers"]) == {SERVER, "http://other.test"}


def test_a_damaged_or_older_file_is_no_index(box):
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    for text in ("{not json", '{"format": 0, "servers": {"%s": {"platforms": {"1": {"ids": [1]}}}}}' % SERVER,
                 '{"format": 1, "servers": {"%s": {"platforms": {"1": {"ids": [1]}}}}}' % SERVER):
        with open(rommlib.onbox_path(), "w") as f:
            f.write(text)
        assert rommlib.OnBox(SERVER).load().count(1) is None


def test_is_installed_and_its_batch_form_agree(box):
    lib, api, plats = box
    here = lib.here_test("megadrive")
    for r in api.games:
        assert here(r) == lib.is_installed(r, "megadrive")
    assert lib.recorded(11) and not lib.recorded(10)


# ------------------------------------------------ a game recorded under another folder than its platform's

def test_a_game_installed_under_the_platforms_old_folder_is_counted_and_missed_when_it_goes(box):
    lib, api, plats = box
    old = _file("megadrive-old", "Away (World).md")             # downloaded before the platform's folder changed
    lib.mark(api.games[2], "megadrive-old", [old])
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    assert index.ids(1) == {10, 11, 12}                         # the lists tick it: counted
    assert _look(index, box) == (0, [])
    os.remove(old)                                              # deleted from ES: nothing in megadrive changed
    assert _look(index, box) == (1, [1]) and index.ids(1) == {10, 11}


def test_a_platform_with_an_empty_folder_and_a_game_under_its_old_one_is_not_zero(box):
    lib, api, plats = box
    lib.mark(api.games[3], "gba-old", [_file("gba-old", "Lorem (World).gba")])
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    assert index.ids(2) == {20}                                 # roms/gba is empty, and it is here all the same
    api.looked = []
    assert _look(index, box) == (0, []) and api.looked == []    # whose game it is was asked once


def test_a_game_recorded_in_another_platforms_folder_reaches_its_own_platform(box):
    lib, api, plats = box
    lib.mark(api.games[3], "megadrive", [_file("megadrive", "Lorem (World).gba.bin")])   # gba's game, megadrive's folder
    lib.mark({"id": 99, "fs_name": "Gone.md"}, "megadrive", [_file("megadrive", "Gone.md")])   # no longer in RomM
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    assert index.ids(1) == {10, 11} and index.ids(2) == {20}
    assert sorted(api.looked) == [20, 99]                       # the two records no list claimed, asked about once
    api.looked = []
    assert _look(index, box) == (0, []) and api.looked == []
    assert rommlib.OnBox(SERVER).load().ids(2) == {20}


def test_whose_game_the_unclaimed_records_are_is_one_request_where_romm_can(box):
    lib, api, plats = box
    lib.mark(api.games[3], "megadrive", [_file("megadrive", "Lorem (World).gba.bin")])
    lib.mark({"id": 99, "fs_name": "Gone.md"}, "megadrive", [_file("megadrive", "Gone.md")])
    batches = []
    api.rom_batch = lambda ids, files=True: batches.append((sorted(ids), files)) or {
        r["id"]: r for r in api.games if r["id"] in ids}
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    assert index.ids(1) == {10, 11} and index.ids(2) == {20}
    assert [b for b in batches if b[0]] == [([20, 99], False)] and api.looked == []   # both in one, without files; none alone
    assert sorted(index.owners.values(), key=str) == [2, None]


# ------------------------------------------------------------ a listing RomM cut short is no answer

@pytest.mark.parametrize("page", [
    lambda mine, off, lim: {"items": mine[off:off + lim]} if off == 0 else {"items": []},          # no total, then nothing
    lambda mine, off, lim: {"items": mine[off:off + lim] if off == 0 else [], "total": len(mine)},  # an empty page mid-list
])
def test_a_listing_cut_short_leaves_the_platform_unknown(box, monkeypatch, page):
    lib, api, plats = box
    monkeypatch.setattr(rommlib, "ONBOX_PAGE", 2)
    api.page = page
    index = rommlib.OnBox(SERVER)
    if "total" in page([1, 2, 3], 2, 2):
        with pytest.raises(rommlib.RommError):
            _look(index, box)
        assert index.count(1) is None                           # half an answer is none
    else:
        _look(index, box)                                       # no total: a short page is the end
        assert api.asked == [(1, 0), (1, 2)] and index.ids(1) == {10, 11}


def test_a_romm_that_gives_no_total_is_read_to_its_short_page(box, monkeypatch):
    lib, api, plats = box
    monkeypatch.setattr(rommlib, "ONBOX_PAGE", 1)
    api.page = lambda mine, off, lim: {"items": mine[off:off + lim]}
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    assert api.asked == [(1, 0), (1, 1), (1, 2), (1, 3)] and index.ids(1) == {10, 11}


def test_a_page_with_no_total_that_isnt_short_never_ends_the_listing_early(box, monkeypatch):
    lib, api, plats = box
    monkeypatch.setattr(rommlib, "ONBOX_PAGE", 2)
    api.page = lambda mine, off, lim: {"items": mine[off:off + lim], "total": None}
    index = rommlib.OnBox(SERVER)
    _look(index, box)
    assert api.asked == [(1, 0), (1, 2)] and index.ids(1) == {10, 11}      # (before: stopped after the first page)


# ---------------------------------------------------------------- the app and its screens

@pytest.fixture
def app(box, rb, monkeypatch):
    import pygame
    lib, api, plats = box
    monkeypatch.setenv("ROMM_URL", SERVER)
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.api, app.library = api, lib
    for p in plats:
        p["name"] = p["display_name"] = "Lorem %d" % p["id"]
    app.platforms, app.platform_by_id = plats, {p["id"]: p for p in plats}
    app.status, app.loaded = "Online", True
    app.cover = lambda rom: None
    app.ran = []

    def bg(fn, done=None, err=None):                # a look runs at once, in this thread; the rest never comes back
        if "onbox_pass" not in fn.__code__.co_names:
            return
        app.ran.append(fn)
        try:
            res = fn()
        except rommlib.RommError as e:
            return err(e)
        done(res)
    app.bg = bg
    return app


def test_the_app_looks_a_few_seconds_after_connecting_and_again_when_asked(app):
    app.onbox_tick(now=100.0)
    assert not app.ran and app.onbox.server == SERVER               # the saved index is loaded; the look waits
    app.onbox_tick(now=100.0 + rommlib.ONBOX_FIRST - 0.1)
    assert not app.ran
    app.onbox_tick(now=100.0 + rommlib.ONBOX_FIRST)
    assert len(app.ran) == 1 and app.onbox.count(1) == 2
    app.onbox_tick(now=500.0)
    assert len(app.ran) == 1                                        # nobody asked: no look
    app.onbox_soon()
    app.onbox_hold, app.api.asked = 0.0, []
    app.onbox_tick()
    assert len(app.ran) == 2 and app.api.asked == []                # asked: looked, and nothing had changed


def test_a_reconnect_drops_the_index_and_loads_the_new_servers(app, monkeypatch):
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    assert app.onbox.count(1) == 2
    monkeypatch.setattr(app, "load_platforms", lambda: None)
    monkeypatch.setattr(rommlib, "save_config", lambda cfg: None)
    app.apply_config(reconnect=True)
    assert app.onbox.count(1) is None and app.onbox.server == ""    # the other server's counts are gone at once
    app.api = FakeApi([])
    app.api.base = "http://other.test"
    app.status, app.loaded, app.platforms = "Online", True, _plats([])
    app.onbox_tick(now=20.0)
    assert app.onbox.server == "http://other.test" and app.onbox.count(1) is None


def test_a_failed_look_is_tried_again_later_not_at_once(app):
    app.api.fail = (1,)
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    assert app.onbox.count(1) is None and len(app.ran) == 1
    app.onbox_soon()                                                # a screen opens: RomM isn't asked again yet
    app.onbox_tick()
    assert len(app.ran) == 1
    app.api.fail = ()
    app.onbox_hold = 0.0                                            # ... a minute later it is
    app.onbox_tick()
    assert app.onbox.count(1) == 2


def test_collections_count_hand_copied_games_once_the_index_knows_and_records_before(app, rb):
    it = {"param": "collection_id", "id": 5, "full": "Lorem", "name": "Lorem", "count": 4, "rom_ids": [10, 11, 12, 20],
          "group": "Your collections", "kind": "", "shelf": "yours", "fav": False, "path_covers_small": [], "about": ""}
    scr = rb.CollectionScreen(app)
    scr.kinds = [{"key": "yours", "label": "Your collections", "items": [it]}]
    assert scr.foot(it)[1] == "1 of 4 here"                         # before: the app's own install only
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    app.push(scr)
    app.draw()                                                      # the index changed: counted again, once
    assert scr.foot(it)[1] == "2 of 4 here"
    snaps = []
    real = app.library.snapshot
    app.library.snapshot = lambda: snaps.append(1) or real()
    for _ in range(5):
        app.draw()
    assert snaps == [] and scr.foot(it)[1] == "2 of 4 here"         # no disk read a frame


def test_a_platform_the_index_doesnt_know_falls_back_to_the_install_records(app):
    assert app.here_ids() == {"11"}                                 # nothing known yet: as before the index
    app.api.fail = (1,)
    _file("gba", "Lorem (World).gba")
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    assert app.here_ids() == {"11", "20"}                           # megadrive failed: its record; gba: exact


def test_platform_cards_and_a_platforms_list_read_the_index(app, rb):
    scr = rb.PlatformScreen(app)
    lst = rb.GameListScreen(app, "Lorem 1", platform=app.platforms[0])
    assert scr.foot(app.platforms[0])[1] == "3 games" and lst.here_total() is None      # not known: no count
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    assert scr.foot(app.platforms[0])[1] == "2 of 3 here" and scr.foot(app.platforms[1])[1] == "0 of 2 here"
    assert lst.here_total() == (2, 3)                               # before the list has counted for itself
    lst.hide_junk = True
    assert lst.here_total() is None                                 # a filtered list: the index can't say


def test_a_download_landing_and_a_delete_show_at_once(app):
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    away = app.api.games[2]
    app.library.mark(away, "megadrive", [_file("megadrive", "Away (World).md")])
    app.onbox_note(away, "megadrive")
    assert app.onbox.count(1) == 3 and "12" in app.here_ids()
    app.library.uninstall(away, "megadrive")
    app.onbox_note(away, "megadrive")
    assert app.onbox.count(1) == 2
    app.onbox_hold = 0.0
    app.onbox_at = 0.0
    app.api.asked = []
    app.onbox_tick()
    assert app.api.asked == []                                      # and the look after it asks RomM nothing


def test_a_saved_count_for_another_folder_is_not_shown_after_the_platform_moved(app, rb):
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    assert app.onbox.count(1) == 2
    app.platforms[0]["_system"] = "megadrive-new"               # the platform map changed, and the app reconnected
    app.conn_gen += 1
    app.onbox_tick(now=20.0)
    assert app.onbox.count(1) is None and app.onbox.count(2) == 0      # the old folder's number isn't this one's


def test_a_stale_count_never_reads_more_than_the_platform_holds(app, rb):
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)
    app.platforms[0]["rom_count"] = 1                           # RomM lost games since the index looked
    scr = rb.PlatformScreen(app)
    assert scr.foot(app.platforms[0])[1] == rb.spotlight.here_count(1, 1)       # not "2 of 1 here"
    drawn = []
    app.push(scr)
    import rbui.screens.platforms as pl
    was = pl.hero_words
    pl.hero_words = lambda *a, **k: drawn.append(k.get("state")) or was(*a, **k)
    try:
        app.draw()
    finally:
        pl.hero_words = was
    assert drawn and "1 of 1 on this box" in drawn[0][1]
    it = {"param": "collection_id", "id": 5, "full": "Lorem", "name": "Lorem", "count": 1, "rom_ids": [10, 11],
          "group": "Your collections", "kind": "", "shelf": "yours", "fav": False, "path_covers_small": [], "about": ""}
    cs = rb.CollectionScreen(app)
    assert cs.state(it)["here"] == 1                            # RomM's count and its ids disagree: never "2 of 1"


def test_an_index_change_never_checks_loaded_collections_game_by_game(app, rb, monkeypatch):
    it = {"param": "collection_id", "id": 5, "full": "Lorem", "name": "Lorem", "count": 3, "rom_ids": [10, 11, 12],
          "group": "Your collections", "kind": "", "shelf": "yours", "fav": False, "path_covers_small": [], "about": ""}
    other = dict(it, id=6, full="Ipsum", name="Ipsum")
    scr = rb.CollectionScreen(app)
    scr.kinds = [{"key": "yours", "label": "Your collections", "items": [it, other]}]
    scr.box[("collection_id", 5)] = {"roms": [dict(r) for r in app.api.games[:3]]}
    scr.measure(scr.box[("collection_id", 5)])
    assert scr.state(it)["here"] == 2 and scr.state(other)["here"] == 1
    app.push(scr)
    checked = []
    real, batch = app.library.is_installed, app.here_now
    monkeypatch.setattr(app.library, "is_installed", lambda rom, system: checked.append(rom["id"]) or real(rom, system))
    monkeypatch.setattr(app, "here_now", lambda: (
        lambda here: lambda rom, system: checked.append(rom["id"]) or here(rom, system))(batch()))
    app.onbox_tick(now=0.0)
    app.onbox_tick(now=10.0)                                    # the index changes under the screen
    app.draw()
    assert checked == []                                        # no game-by-game check on the UI thread, mid-draw
    assert scr.state(other)["here"] == 2 and scr.state(it)["here"] == 2
    scr.enter()                                                 # back from a list: measured again, as before
    assert sorted(checked) == [10, 11, 12]
