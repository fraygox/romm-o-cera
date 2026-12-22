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
    assert ("Y", "Search") in scr.hints() and ("A", "Open to download") in scr.hints()
    asked = []
    app.queue_many = lambda roms, title, **k: asked.append(([r["id"] for r in roms], title))
    scr.action("x")
    assert [e[0] for e in app.modal.entries if e][:2] == ["Download", "Download all"] and app.modal.title == "Finished"
    assert app.modal.entries[1][1] == "2 games, 200.0 MB"
    app.modal.entries[1][2]()
    assert asked == [([5, 6], "Download every game on this list?")]
    app.modal = None
    scr.action("y")                                          # Y: search this list
    found = app.stack[-1]
    assert isinstance(found, rb.ListSearchScreen) and found.matches("lorem 6") == [scr.items[1]]
    app.pop()
    scr.action("ok")
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom["id"] == 5 and page.source is scr


def test_backlog_keeps_its_own_words(rb, app):
    scr = rb.BacklogScreen(app)
    _draw(app, scr)
    _draw(app, scr)
    assert scr.name == "backlog" and "Download my backlog" in [e[0] for e in scr.menu_entries() if e]


def test_an_empty_list_says_so_plainly(rb, app, monkeypatch):
    seen = []
    monkeypatch.setattr(rb.gamebrowse, "shelf_message", lambda c, f, rect, title, body="", color=None: seen.append(
        (title, body, color)))
    scr = rb.MyListScreen(app, "never_playing")
    _draw(app, scr)
    assert seen == [("No games marked Never Playing", "Mark games as Never Playing in RomM and they show up here.",
                     None)]
    assert "Download all" not in [e[0] for e in scr.menu_entries() if e]


def test_a_failed_load_shows_the_error_not_the_empty_sentence(rb, app, monkeypatch):
    def boom(name, **k):
        raise rommlib.RommError("RomM error HTTP 500 on /api/roms")
    app.api.user_list = boom
    scr = rb.MyListScreen(app, "retired")
    assert scr.load_error and not scr.loading and scr.items == []
    seen = []
    monkeypatch.setattr(rb.gamebrowse, "shelf_message", lambda c, f, rect, title, body="", color=None: seen.append(
        (title, color)))
    _draw(app, scr)
    assert seen == [("Couldn't load this list", rb.theme.RED)]


def test_the_tabs_filter_a_list_by_what_is_on_this_box(rb, app, monkeypatch):
    monkeypatch.setattr(app.library, "is_installed", lambda rom, system: rom["id"] == 6)
    monkeypatch.setattr(app.library, "here_test", lambda system, wait=True: lambda rom: rom["id"] == 6)
    scr = rb.MyListScreen(app, "finished")
    app.push(scr)
    _draw(app, scr)
    assert scr.here_total() == (1, 2)
    scr.action("r1")
    assert scr.box_filter == "here" and [r["id"] for r in scr.listed()] == [6] and scr.current()["id"] == 6
    assert ("A", "Play now") in scr.hints()
    scr.action("r1")
    assert [r["id"] for r in scr.listed()] == [5]
    scr.action("r1")
    assert scr.box_filter == "all" and len(scr.listed()) == 2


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


def test_a_name_with_a_button_s_name_in_braces_is_found_by_typing_it(rb, app):
    """What marks a name as text for the drawing ({A} is not the A button) is only for the drawing: the
    words a search matches, and the letter a list jumps by, are the name as RomM has it."""
    rom = {"id": 901, "name": "{A} Lorem", "fs_name": "{A} Lorem.gba", "fs_name_no_ext": "{A} Lorem"}
    other = {"id": 902, "name": "Ipsum", "fs_name": "Ipsum.gba", "fs_name_no_ext": "Ipsum"}
    assert rb.draw.rom_name(rom) == "{A} Lorem" and rb.draw.rom_title(rom) != "{A} Lorem"
    assert rb.draw.LITERAL not in rb.draw.rom_name(rom) and not rb.draw.GLYPH_RE.search(rb.draw.rom_title(rom))
    found = rb.ListSearchScreen(app, "Finished", [rom, other])
    assert found.matches("{a}") == [rom] and found.matches("{a} lor") == [rom] and found.matches("ipsum") == [other]
