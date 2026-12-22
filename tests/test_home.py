"""Home: the spotlight hero showing whatever has the focus, the tabs (Playing, For you, New in
RomM, Backlog, Collections: LB/RB), the tab's shelf and the places row under it."""
import os

import pytest

import rommlib


def _rom(i, pid=1, **kw):
    return dict({"id": i, "name": "Lorem %d" % i, "fs_name": "Lorem %d.gba" % i, "platform_id": pid,
                 "fs_size_bytes": 1 << 20, "summary": "Ipsum dolor sit amet."}, **kw)


class FakeApi:
    def __init__(self):
        self.lists = {"playing": [_rom(i, rom_user={"now_playing": True}) for i in range(3)],
                      "backlog": [_rom(100 + i, rom_user={"backlogged": True}) for i in range(12)]}
        self.filtered = False
        self.recent = [_rom(200 + i) for i in range(10)]
        self.recs = [{"rom": _rom(300 + i), "seed_rom_name": "Alter Ego"} for i in range(4)]
        self.colls = [{"id": 7, "name": "Theme: Hidden Gems", "rom_count": 5},
                      {"id": 8, "name": "Top 25: Homebrew", "rom_count": 25},
                      {"id": 9, "name": "Empty", "rom_count": 0}]
        self.details = []

    def user_list(self, name, offset=0, limit=60, platform_ids=None):
        items = self.lists[name]
        return {"items": items, "total": len(items), "filtered": self.filtered}

    def recommendations(self, limit=50):
        return self.recs

    def get(self, path, params=None):
        assert path == "/api/roms"
        return {"items": self.recent}

    def collections(self):
        return self.colls

    def roms(self, platform_ids=None, collection=None, limit=60, **kw):
        return {"items": [_rom(400 + collection[1] * 10 + i) for i in range(4)]}

    def roms_all(self, collection=None, **kw):
        return [_rom(400 + collection[1] * 10 + i) for i in range(5)]

    def me(self):
        return {"id": 1}

    def rom(self, rid):
        self.details.append(rid)
        return dict(_rom(rid), summary="The whole record.")


@pytest.fixture
def home(isolated, rb, monkeypatch):
    """Home on an App whose RomM answers at once (FakeApi), covers never loading."""
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.api = FakeApi()

    def bg(fn, done=None, err=None):
        try:
            r = fn()
        except Exception as e:                      # noqa: BLE001
            if err:
                err(e)
            return
        if done:
            done(r)
    app.bg = bg
    app.platforms = [{"id": 1, "name": "Game Boy Advance", "display_name": "Game Boy Advance",
                      "rom_count": 40, "_system": "gba"}]
    app.platform_by_id = {1: app.platforms[0]}
    app.loaded = True
    app.cover = lambda rom: None
    app.on_box = set()
    monkeypatch.setattr(app, "rom_status", lambda rom: ("installed", None) if rom["id"] in app.on_box
                        else ("remote", None))
    h = rb.HomeScreen(app)
    app.push(h)
    app.draw()
    return h


def tab_keys(home):
    return [k for k, _label in home.TABS]


def test_the_tabs_in_order_and_the_first_one_focused(home):
    assert tab_keys(home) == ["playing", "recommended", "new", "backlog", "collections"]
    key, kind, rom = home.focused()
    assert (key, kind, rom["id"]) == ("playing", "game", 0)
    assert home.tab_note("playing") == "3 playing, then your backlog"      # a short shelf runs on
    assert home.tab_note("recommended") == "Because you played Alter Ego"
    assert home.tab_note("backlog") == "12.0 MB to download"                 # never a count twice
    assert home.tab_note("new") == "Newest first"
    assert home.slots("collections")[0] == [("coll", 0), ("coll", 1), ("colls", 2)]   # an empty one isn't one


def test_a_short_playing_shelf_runs_on_into_the_backlog(home):
    slots, div = home.slots("playing")
    assert div == 3 and slots[:4] == [("item", 0), ("item", 1), ("item", 2), ("run", 0)]
    assert len(slots) == 11                                       # one shelf's worth, no more
    home.focus_shelf("playing", 3)
    assert home.focused()[2]["id"] == 100 and home.shelf_of_focus() == "backlog"


def test_a_long_shelf_ends_in_see_all(home, rb):
    slots, div = home.slots("backlog")
    assert div is None and slots[-1] == ("all", 12) and len(slots) == 11
    home.focus_shelf("backlog", 10)
    assert home.focused()[1] == "all" and home.hints()[0] == ("A", "See all")
    home.app.dispatch("ok")
    assert isinstance(home.app.stack[-1], rb.BacklogScreen)


def test_tab_and_shelf_navigation(home):
    app = home.app
    app.dispatch("right")
    app.dispatch("right")
    assert home.focused()[2]["id"] == 2
    for _ in range(20):
        app.dispatch("right")                                     # the end of the shelf: stays
    assert home.cols["playing"] == 10
    app.dispatch("l1")                                            # the first tab: stays
    assert home.focused()[0] == "playing"
    app.dispatch("r1")
    assert home.focused()[0] == "recommended" and home.focused()[2]["id"] == 300
    app.dispatch("l1")
    assert home.cols["playing"] == 10                             # each tab keeps its place
    app.dispatch("down")
    assert home.focused()[0] == "rail" and home.focused()[2][0] == "search"
    app.dispatch("down")
    assert home.focused()[0] == "rail"                            # under the places: nothing
    app.dispatch("up")
    assert home.focused()[0] == "playing"
    for _ in range(9):
        app.dispatch("r1")
    assert home.focused()[0] == "collections"
    app.dispatch("down")
    app.dispatch("r1")                                            # LB/RB from the places: the tabs again
    assert home.focused()[0] == "collections"


def test_moving_on_home_sounds_and_the_edge_stays_quiet(home):
    app, played = home.app, []
    app.sfx.play = played.append
    app.dispatch("right")                                         # along a shelf
    app.dispatch("r1")                                            # to the next tab: a page turns
    app.dispatch("down")                                          # to the places
    app.dispatch("right")                                         # along them
    assert played == ["move", "page", "move", "move"]
    played.clear()
    app.dispatch("down")                                          # under the places: nothing moves
    app.dispatch("up")
    played.clear()
    app.dispatch("l1")
    app.dispatch("l1")                                            # the first tab: nothing moves
    assert played == ["page"]


def test_moving_on_the_keyboard_sounds(home, rb):
    app, played = home.app, []
    app.sfx.play = played.append
    app.push(rb.TextInputScreen(app, "Search", "", lambda v: None))
    app.dispatch("right")
    app.dispatch("down")
    assert played == ["move", "move"]


def test_empty_and_unsupported_tabs_say_so_and_the_first_with_games_shows(isolated, rb, home):
    app = home.app
    app.api.lists["playing"] = []
    app.api.filtered = True                                       # an older RomM: no lists at all
    home2 = rb.HomeScreen(app)
    app.stack[0] = home2
    app.recs = None
    app.api.recs = []
    app.draw()
    assert [home2.tab_state(k) for k in tab_keys(home2)] == ["missing", "empty", "ready", "missing", "ready"]
    assert home2.focused()[0] == "new"                            # the first tab with something
    home2.focus_shelf("playing")
    assert home2.focused() == ("playing", None, None)
    assert home2.hints() == [("Y", "Game night"), ("B", "Exit")]
    app.draw()                                                    # the hero says what to do


def test_a_failed_tab_is_an_error_not_an_empty_one(home):
    app = home.app
    home.colls = None

    def broken():
        raise OSError("timed out")
    app.api.collections = broken
    home.load()
    assert home.tab_state("collections") == "failed" and home.failed["collections"] == "timed out"
    home.focus_shelf("collections")
    drawn = []
    real = home.hero_tab_state
    home.hero_tab_state = lambda c, hero, key: drawn.append(key) or real(c, hero, key)
    app.draw()
    assert drawn == ["collections"]


def test_focus_stays_put_when_a_tab_turns_up(home):
    home.focus_shelf("rail", 5)
    lists = home.lists
    home.lists = {}
    assert home.focused()[2][0] == "settings"
    home.lists = lists
    assert home.focused()[2][0] == "settings"
    home.focus_shelf("new", 3)
    playing = home.lists.pop("playing")
    assert home.focused()[0] == "new" and home.focused()[2]["id"] == 203
    home.lists["playing"] = playing
    assert home.focused()[2]["id"] == 203


def test_a_moved_focus_keeps_its_tab_when_an_earlier_one_loads(home):
    home.lists.pop("playing")
    home._busy.add("playing")                                     # still on its way
    home.lists.pop("backlog")
    home._busy.add("backlog")
    home.app.recs, home.app.recs_state = [], "done"
    assert home.current_tab() == "playing"                        # loading: kept for it
    home.app.dispatch("r1")
    assert home.current_tab() == "recommended"
    home.app.dispatch("r1")
    assert home.current_tab() == "new"
    home.lists["playing"] = {"items": [_rom(1)], "total": 1, "filtered": False}
    assert home.current_tab() == "new"


def test_a_place_shows_whats_behind_it(home, rb, monkeypatch):
    app = home.app
    home.focus_shelf("rail", 1)
    assert home.hints()[0] == ("A", "Open")
    drawn = []
    real = rb.layout.text

    def spy(surf, font, s, *a, **k):
        drawn.append(s)
        return real(surf, font, s, *a, **k)
    rb.patch(monkeypatch, "text", spy)
    app.draw()
    assert "Platforms" in drawn and "Game Boy Advance" in drawn
    assert home.rail_rows("platforms") == [("Game Boy Advance", "40")]
    assert home.rail_rows("downloads") == [("Nothing downloading right now", "")]
    assert home.rail_rows("collections") == [("Theme: Hidden Gems", "5"), ("Top 25: Homebrew", "25")]
    app.dispatch("ok")
    assert isinstance(app.stack[-1], rb.PlatformScreen)


def test_the_places_span_the_row_and_open_on_tap(home, rb):
    app = home.app
    assert [k for k, _l, _a in home.RAIL] == ["search", "platforms", "gamenight", "downloads", "installed", "settings"]
    assert home.rail_rects[0].left == rb.spotlight.M and home.rail_rects[-1].right == rb.W - rb.spotlight.M
    app.tap(home.rail_rects[5].center)
    assert isinstance(app.stack[-1], rb.SettingsScreen)


def test_a_plays_what_is_here_and_opens_the_rest(home, rb, monkeypatch):
    app = home.app
    assert home.hints() == [("A", "Open to download"), ("X", rb.pads.ACTIONS), ("Y", "Game night"), ("B", "Exit")]
    app.dispatch("ok")                                            # A: the game's page, its shelf as the source
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom is home.focused()[2]
    page.action("right")                                          # left/right there step along the shelf
    assert page.rom["id"] == 1 and home.cols["playing"] == 1
    page.action("right")
    page.action("right")                                          # ...on into the backlog it runs on into
    assert page.rom["id"] == 100 and home.cols["playing"] == 3
    app.pop()
    home.focus_shelf("playing", 1)
    app.on_box.add(1)
    app.draw()
    assert home.hints()[0] == ("A", "Play now")
    assert rb.spotlight.game_mark(app, home.focused()[2])[0] == "here"    # the hero's tick
    started = []
    monkeypatch.setattr(app, "play_entry", lambda rom, *a: ("Play now", "", lambda: started.append(rom["id"])))
    app.dispatch("ok")
    assert started == [1] and app.stack[-1] is home
    monkeypatch.setattr(app, "play_entry", lambda rom, *a: ("Play now", "No emulator for it", None))
    app.dispatch("ok")
    assert app.toasts and app.stack[-1] is home                   # why it can't start, not its page
    app.dispatch("x")
    labels = [e[0] for e in app.modal.entries if e]
    assert labels[0] == "Play now" and "More like this" in labels and "See the whole shelf" in labels
    m = app.modal
    m.sel = next(i for i, e in enumerate(m.entries) if e and e[0] == "Open the game page")
    app.dispatch("ok")
    assert isinstance(app.stack[-1], rb.GameScreen) and app.stack[-1].rom is home.focused()[2]
    app.pop()
    app.modal = None
    opened = []
    home.open_game = lambda rom, key=None: opened.append(rom)     # the one place A on a game goes
    app.dispatch("ok")
    assert opened == [home.focused()[2]]


@pytest.mark.parametrize("state,verb", [("missing", "Open to download"), ("installed", "Play now"), ("active", "Open"),
                                        ("failed", "Open")])
def test_a_says_play_now_only_for_a_game_on_the_box(home, rb, monkeypatch, state, verb):
    app = home.app
    monkeypatch.setattr(rb.spotlight, "_game_case", lambda app, rom, status=None: (state, "gba", None, 0))
    assert rb.spotlight.a_verb(app, _rom(1)) == verb


@pytest.mark.parametrize("tab", ["backlog", "playing"])
def test_see_the_whole_shelf_opens_the_list(home, rb, tab):
    app = home.app
    home.focus_shelf(tab, 0)
    app.dispatch("x")
    m = app.modal
    m.sel = next(i for i, e in enumerate(m.entries) if e and e[0] == "See the whole shelf")
    app.dispatch("ok")
    scr = app.stack[-1]
    if tab == "backlog":
        assert isinstance(scr, rb.BacklogScreen)
    else:
        assert isinstance(scr, rb.MyListScreen) and scr.name == "playing" and scr.crumbs()[-1] == "Now Playing"


def test_new_in_romm_opens_as_recently_added_once(home, rb):
    app = home.app
    assert "Recently added" not in [label for _, label, _ in home.RAIL]
    home.focus_shelf("new", 0)
    app.dispatch("x")
    m = app.modal
    m.sel = next(i for i, e in enumerate(m.entries) if e and e[0] == "See the whole shelf")
    app.dispatch("ok")
    gl = app.stack[-1]
    assert isinstance(gl, rb.GameListScreen) and gl.title == "Recently added" and gl.order == rb.gamesort.Order("added", True)
    assert home.slots("new")[0][-1] == ("all", 40)                # See all: every game in RomM


def test_a_collection_card_opens_its_list_and_goes_first_next_time(home, rb):
    app = home.app
    home.focus_shelf("collections", 0)
    app.draw()
    assert home.art.roms                                          # no covers on the record: its games fetched
    assert home.hints()[0] == ("A", "Open")
    assert [c["id"] for c in home.coll_order()] == [7, 8]          # nothing opened yet: A to Z
    home.focus_shelf("collections", 1)
    app.dispatch("ok")
    gl = app.stack[-1]
    assert isinstance(gl, rb.GameListScreen) and gl.collection["id"] == 8
    assert gl.whole and gl.pills and gl.counts["all"] == 5        # the whole collection, with the box pills
    app.pop()
    home.enter()
    assert [c["id"] for c in home.coll_order()] == [8, 7]          # recently opened first
    assert home.tab_note("collections") == "Recently opened first"
    app.cfg["home_collections"] = "favourites"
    home.colls[0]["fav"] = True                                   # Theme: Hidden Gems, a favourite in RomM
    assert [c["id"] for c in home.coll_order()] == [7, 8]
    assert home.tab_note("collections") == "Favourites first, then A to Z"


def test_the_last_card_opens_every_collection(home, rb):
    app = home.app
    home.focus_shelf("collections", 2)
    assert home.focused()[1:] == ("colls", 2)
    app.draw()
    app.dispatch("ok")
    assert isinstance(app.stack[-1], rb.CollectionScreen)


def test_a_collections_here_count_comes_from_the_box_then_its_games(home, rb, monkeypatch):
    home.colls[0]["rom_ids"] = [1, 2, 3, 4, 5]
    home.here_ids = {"1", "2"}
    it = home.colls[0]
    assert home.coll_state(it)["here"] == 2
    assert rb.spotlight.here_count(2, it["count"]) == "2 of 5 here"
    monkeypatch.setattr(rb.draw, "NOW", 0.0)
    home.focus_since = (None, 0.0)
    home.coll_state(it, fetch=True)
    assert "roms" not in home.coll_state(it) and home.pending_at == home.COLL_WAIT   # a short wait first
    monkeypatch.setattr(rb.draw, "NOW", 1.0)
    st = home.coll_state(it, fetch=True)
    assert len(st["roms"]) == 5 and st["here"] == 0 and st["rest"] == 5 << 20 and st["plats"] == 1


def test_the_whole_record_is_asked_after_a_short_wait_and_kept(home, rb, monkeypatch):
    app = home.app
    monkeypatch.setattr(rb.draw, "NOW", 10.0)
    home.focus_since = (None, 0.0)
    rom = home.focused()[2]
    rec, pending = home.record(rom)
    assert app.api.details == [] and home.pending_at == 10.0 + home.DETAIL_WAIT  # moving along asks nothing
    monkeypatch.setattr(rb.draw, "NOW", 10.0 + home.DETAIL_WAIT)
    rec, pending = home.record(rom)
    assert app.api.details == [0] and rec["summary"] == "The whole record." and not pending
    home.record(rom)
    assert app.api.details == [0]                                 # kept: asked once


def test_tap_a_tile_focuses_then_acts(home, rb):
    app = home.app
    home.focus_shelf("new", 0)
    app.draw()
    rect = next(r for i, r in home.shelf_of["new"].rects if i == 2)
    app.tap(rect.center)
    assert home.focused()[0] == "new" and home.cols["new"] == 2 and app.modal is None
    app.draw()
    app.tap(rect.center)                                          # the second tap: its page
    assert isinstance(app.stack[-1], rb.GameScreen) and app.stack[-1].rom["id"] == 202
    assert home.focused()[2]["id"] == 202


def test_tap_a_tab_shows_it(home):
    app = home.app
    app.draw()
    app.tap(home.tab_rects["backlog"].center)
    assert home.focused()[0] == "backlog"


def test_status_line_says_how_recently_it_was_played_here(home, rb, monkeypatch):
    import time
    app = home.app
    app.on_box.add(0)
    monkeypatch.setattr(rb.rommlib, "played_here", lambda lib, rom, system, stats=None: {"last_played": time.time()})
    app.draw()
    assert home.status_line("playing", home.focused()[2]) == "Playing · played here today"
    assert home.game_state(home.focused()[2])[1].endswith(", played here today")
    rec = app.recs[0][0]
    assert home.status_line("recommended", rec) == app.recs[0][1]


def test_y_is_game_night_and_b_exits(home, rb, monkeypatch):
    app = home.app
    app.dispatch("y")
    assert isinstance(app.stack[-1], rb.GameNightScreen)
    app.pop()
    quit = []
    monkeypatch.setattr(app, "request_quit", lambda ask=False: quit.append(1))
    app.dispatch("back")
    assert quit == [1]


def test_offline_home_says_so_and_keeps_the_places(home, rb):
    app = home.app
    app.platforms, app.platform_by_id = [], {}
    app.error = "Couldn't reach the server: connection refused"
    assert all(home.tab_state(k) == "offline" for k in tab_keys(home))
    assert home.focused()[0] == "rail"                            # the places still work
    app.draw()
    app.dispatch("up")
    assert home.focused()[0] == "rail"
    home.focus_shelf("rail", 5)
    app.dispatch("ok")
    assert isinstance(app.stack[-1], rb.SettingsScreen)


@pytest.mark.parametrize("k,budget", [(1.0, 64 << 20), (3.0, 64 << 20), (3.0, 32 << 20)])
def test_the_shelf_spans_the_screen_at_every_scale_and_a_small_box_skips_the_big_art(rb, monkeypatch, k, budget):
    monkeypatch.setattr(rb.theme, "K", k)
    monkeypatch.setattr(rb.draw, "COVER_BUDGET", budget)
    sp = rb.spotlight
    rects = sp.shelf_rects(sp.PER, 0)
    assert rects[0].left == sp.M and rects[-1].right == rb.W - sp.M
    assert sp.art_fits(sp.art_rect(sp.hero_rect())) == (budget > 32 << 20 or k == 1.0)


def test_a_reconnect_drops_the_previous_servers_tabs(home, rb, monkeypatch):
    app = home.app
    assert home.lists["playing"]["items"][0]["id"] == 0 and home.colls
    monkeypatch.setattr(app, "load_platforms", lambda: None)
    monkeypatch.setattr(rb.rommlib.Api, "from_config", classmethod(lambda cls, cfg: FakeApi()))
    late = []
    app.bg = lambda fn, done=None, err=None: late.append((fn, done))
    home.load()                                       # nothing missing: nothing asked
    assert late == []
    app.apply_config(reconnect=True)
    late.clear()
    other = FakeApi()
    other.lists["playing"] = [_rom(900, rom_user={"now_playing": True})]
    other.colls = [{"id": 70, "name": "Another user's", "rom_count": 3}]
    app.api = other
    app.platforms = [{"id": 1, "name": "Game Boy Advance", "rom_count": 40, "_system": "gba"}]
    app.platform_by_id = {1: app.platforms[0]}
    home.load()
    assert home.lists == {} and home.colls is None and home.recent is None    # the old ones are gone
    for fn, done in late:
        done(fn())
    assert home.lists["playing"]["items"][0]["id"] == 900 and [c["id"] for c in home.colls] == [70]


def test_an_answer_from_before_a_reconnect_is_dropped(home):
    app = home.app
    home.lists.pop("playing")
    late = []
    app.bg = lambda fn, done=None, err=None: late.append((fn, done))
    home.load()
    app.conn_gen += 1
    for fn, done in late:
        done(fn())
    home.load()
    assert "playing" not in home.lists


def test_a_failed_tab_is_asked_again_on_the_next_enter(home):
    app = home.app
    home.colls = None
    real, calls = app.api.collections, []

    def broken():
        calls.append(1)
        raise OSError("timed out")
    app.api.collections = broken
    home.load()
    assert home.colls == [] and calls == [1]
    home.load()
    assert calls == [1]                               # not hammered every frame
    app.api.collections = real
    home.enter()
    home.load()
    assert [c["id"] for c in home.colls] == [7, 8] and home.tab_state("collections") == "ready"


def test_home_fits_above_the_hint_bar_at_every_text_size(home, rb):
    app = home.app
    try:
        for size in ("default", "large", "xlarge"):
            app.cfg["text_size"] = size
            app.apply_text_size()
            hero, ty, sy, py = home.layout()
            assert hero.top == rb.spotlight.HERO_TOP and py + rb.theme.T(rb.spotlight.PLACE_H) <= 674
            for tab in tab_keys(home):
                home.focus_shelf(tab, 0)
                app.draw()
    finally:
        app.cfg["text_size"] = "default"
        app.apply_text_size()


def test_the_collections_note_says_how_they_are_ordered_honestly(home):
    app = home.app
    assert home.opened == [] and home.tab_note("collections") == "A to Z, until you open some"
    home.colls[0]["fav"] = True
    assert home.tab_note("collections") == "Favourites first, until you open some"
    app.cfg["home_collections"] = "favourites"
    assert home.tab_note("collections") == "Favourites first, then A to Z"
    home.colls[0]["fav"] = False
    assert home.tab_note("collections") == "A to Z: none is a favourite in RomM"


def test_an_empty_tab_points_at_the_nearest_one_with_games(home, rb):
    app = home.app
    home.lists["playing"] = {"items": [], "total": 0, "filtered": False}
    home.focus_shelf("playing")
    assert home.pointer("playing") == ("recommended", "For you", "4 games")
    app.targets = []
    app.draw()
    panel = next(r for r, fn in app.targets if r.width > 1000)      # the one panel where the shelf goes
    app.tap(panel.center)
    assert home.focused()[0] == "recommended"
    for k in ("recommended", "new", "backlog"):
        home.failed[k] = "timed out"
    home.colls = []
    assert home.pointer("playing") is None


def test_every_collection_card_has_the_same_rows(home, rb, monkeypatch):
    seen = []
    rb.patch(monkeypatch, "spot_card", lambda c, app, r, name, cells, kind="", *a, **k: seen.append(kind))
    home.colls[0]["shelf"] = "yours"                                # a collection of no kind
    home.focus_shelf("collections", 0)
    home.app.draw()
    assert seen == ["Your collection", "Top lists"]                 # a kind line on every card


def test_on_this_box_and_activity_counts_on_the_places_row(home, monkeypatch):
    app = home.app
    assert home.place_counts() == {"platforms": "1", "downloads": "", "installed": ""}   # nothing: no count
    here = os.path.join(rommlib.ROMS_ROOT, "here.nes")
    os.makedirs(rommlib.ROMS_ROOT, exist_ok=True)
    open(here, "w").close()
    monkeypatch.setattr(app.library, "snapshot", lambda: {1: {"paths": [here]}, 2: {"paths": [here]},
                                                          3: {"paths": [here + ".gone"]}})   # On this box's count
    home._box_at = None
    home.count_box()
    monkeypatch.setattr(app.downloader, "active_count", lambda: 2)
    assert home.place_counts() == {"platforms": "1", "downloads": "2", "installed": "2"}
    drawn = home.rail_rects
    assert len({r.width for r in drawn}) <= 2                       # a row of equals (rounding aside)


def test_every_tab_empty_says_so_once_at_the_heros_size(home, rb, monkeypatch):
    """A first run (nothing on any tab): one message, the hero's title in its usual size, and
    neither a table of "Nothing yet" beside it nor the same words again where the shelf goes: the
    shelf says what fills this tab."""
    app = home.app
    app.recs = []
    for k in ("playing", "backlog"):
        home.lists[k] = {"items": [], "total": 0, "filtered": False}
    home.recent, home.colls = [], []
    home.focus_shelf("playing")
    said, tables = [], []
    real = rb.home.hero_words
    monkeypatch.setattr(rb.home, "hero_words", lambda c, f, hero, title, *a, **k: said.append(title) or real(c, f, hero, title, *a, **k))
    monkeypatch.setattr(rb.home, "fact_table", lambda *a, **k: tables.append(a))
    monkeypatch.setattr(rb.home, "shelf_message", lambda *a, **k: said.append(a[3]))
    app.draw()
    assert said == ["Nothing on these tabs yet", "Nothing marked Playing in RomM yet"] and tables == []


def test_b_on_home_asks_before_quitting_and_opens_on_quit(home, rb):
    """One B too many while backing out lands on Home: it asks. Quitting loses nothing, so the focus is on
    Quit (A leaves); B stays, as B backs out of every dialog."""
    app = home.app
    assert app.running
    app.dispatch("back")
    assert isinstance(app.modal, rb.Confirm) and not app.modal.danger and app.modal.focus == "ok"
    assert app.running
    app.dispatch("back")                                  # B: stay
    assert app.modal is None and app.running
    app.dispatch("back")
    app.dispatch("ok")                                    # A: quit
    assert not app.running


def test_the_quit_hotkey_does_not_ask_when_nothing_would_stop(home):
    app = home.app
    app.request_quit()
    assert not app.running and app.modal is None


def test_the_quit_question_leaves_the_hint_bar_as_the_page_has_it(home, rb, monkeypatch):
    """Backing into and out of the question changes nothing in the bar: its choices are on its own buttons."""
    app = home.app
    drawn = []
    real = app.draw_footer
    monkeypatch.setattr(app, "draw_footer", lambda c, top, modal_hints=None: (drawn.append(modal_hints), real(c, top, modal_hints)))
    app.dispatch("back")
    assert getattr(app.modal, "is_quit", False)
    app.draw()
    assert drawn == [None]                                # the page's own bar, once; none drawn for the dialog
