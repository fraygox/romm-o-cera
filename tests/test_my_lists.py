"""Your RomM lists beside Backlog: Now playing, and one per RomM status (Incomplete, Finished,
Completed 100%, Retired, Never Playing) behind Your status. Each is Backlog's screen for its own
list: its games, open one, download all of it; empty, a plain sentence; a failed load, the error."""
import pytest

import rommlib


def _rom(i, **ru):
    return {"id": i, "name": "Lorem %d" % i, "fs_name": "Lorem %d.chd" % i, "fs_name_no_ext": "Lorem %d" % i,
            "platform_id": 1, "fs_size_bytes": 100 << 20, "rom_user": dict({"id": i, "user_id": 1}, **ru)}


LISTS = {"playing": [_rom(1, now_playing=True), _rom(2, now_playing=True)],
         "backlog": [_rom(3, backlogged=True)],
         "incomplete": [_rom(4, status="incomplete")],
         "finished": [_rom(5, status="finished"), _rom(6, status="finished")],
         "completed_100": [_rom(7, status="completed_100")],
         "retired": [_rom(8, status="retired")],
         "never_playing": []}


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    a = rb.App(None, headless=True)
    a.platforms = [{"id": 1, "name": "PlayStation", "display_name": "PlayStation", "rom_count": 40, "_system": "psx"}]
    a.platform_by_id = {1: a.platforms[0]}
    a.cover = lambda rom: None
    asked = []

    def bg(fn, done=None, err=None):
        try:
            res = fn()
        except Exception as e:
            if err:
                err(e)
            return
        if done:
            done(res)
    a.bg = bg

    def user_list(name, offset=0, limit=60, platform_ids=None):
        asked.append(name)
        items = LISTS[name]
        return {"items": items[offset:offset + limit], "total": len(items), "filtered": False}
    a.api.user_list = user_list
    a.asked = asked
    monkeypatch.setattr(rommlib, "backlog_fit_listed", lambda api, items, *a, **k: {
        "fit": [(r, s) for r, s in items], "wait": [], "free": 50 << 30})
    return a


def _draw(app, scr):
    app.targets = []
    scr.draw(app.canvas)


@pytest.mark.parametrize("name", sorted(rommlib.USER_LISTS))
def test_each_list_shows_its_games(rb, app, name):
    scr = rb.MyListScreen(app, name)
    app.push(scr)
    assert app.asked == [name] and scr.items == [{k: r[k] for k in scr.KEEP if k in r} for r in LISTS[name]]
    assert scr.crumbs()[-1] == rommlib.LIST_LABELS[name]
    _draw(app, scr)
    _draw(app, scr)                                          # the plan lands


def test_every_romm_status_has_its_list():
    assert set(rommlib.STATUS_LISTS) == set(rommlib.STATUS_LABELS)
    assert all(rommlib.USER_LISTS[s][0] == (s,) for s in rommlib.STATUS_LISTS)


def test_a_list_opens_a_game_and_downloads_all_of_it_like_backlog(rb, app):
    scr = rb.MyListScreen(app, "finished")
    app.push(scr)
    _draw(app, scr)
    assert scr.plan and [r["id"] for r in scr.plan["todo"]] == [5, 6]
    assert ("Y", "Download all") in scr.hints()
    asked = []
    app.queue_many = lambda roms, title, **k: asked.append(([r["id"] for r in roms], title))
    scr.action("y")
    assert asked == [([5, 6], "Download every game on this list?")]
    scr.action("x")
    assert [e[0] for e in app.modal.entries][:2] == ["Download", "Download all"] and app.modal.title == "Finished"
    app.modal = None
    scr.action("ok")
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom["id"] == 5 and page.source is scr


def test_backlog_keeps_its_own_words(rb, app):
    scr = rb.BacklogScreen(app)
    _draw(app, scr)
    assert scr.name == "backlog" and ("Y", "Download my backlog") in scr.hints()


def test_an_empty_list_says_so_plainly(rb, app, monkeypatch):
    seen = []
    real = rb.backlog.text
    monkeypatch.setattr(rb.backlog, "text", lambda c, f, s, *a, **k: seen.append(s) or real(c, f, s, *a, **k))
    scr = rb.MyListScreen(app, "never_playing")
    _draw(app, scr)
    assert seen == ["No games marked Never Playing", "Mark games as Never Playing in RomM and they show up here."]
    assert ("Y", "Download all") not in scr.hints()


def test_a_failed_load_shows_the_error_not_the_empty_sentence(rb, app, monkeypatch):
    def boom(name, **k):
        raise rommlib.RommError("RomM error HTTP 500 on /api/roms")
    app.api.user_list = boom
    scr = rb.MyListScreen(app, "retired")
    assert scr.load_error and not scr.loading and scr.items == []
    seen = []
    real = rb.base.text
    monkeypatch.setattr(rb.base, "text", lambda c, f, s, *a, **k: seen.append(s) or real(c, f, s, *a, **k))
    monkeypatch.setattr(rb.backlog, "text", lambda c, f, s, *a, **k: seen.append(s) or real(c, f, s, *a, **k))
    _draw(app, scr)
    assert seen == ["Couldn't load this list"]


def test_collections_doors_open_now_playing_and_the_status_chooser(rb, app):
    doors = {it["id"]: it for it in rb.group_collections([], [])[-1]["items"]}
    scr = rb.CollectionScreen(app)
    scr.open(doors["playing"])
    assert isinstance(app.stack[-1], rb.MyListScreen) and app.stack[-1].name == "playing"
    scr.open(doors["statuses"])
    m = app.modal
    assert m.title == "Your status"
    assert [e[0] for e in m.entries] == ["Incomplete", "Finished", "Completed 100%", "Retired", "Never Playing"]
    assert m.entries[2][1] == "The games you marked Completed 100% in RomM"
    m.entries[3][2]()
    assert isinstance(app.stack[-1], rb.MyListScreen) and app.stack[-1].name == "retired"
    scr.open(doors["backlog"])
    assert isinstance(app.stack[-1], rb.BacklogScreen)
