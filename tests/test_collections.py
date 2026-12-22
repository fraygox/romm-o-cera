"""Collections: the shelves a collection's name puts it on, its tabs and looks, the box state of each
collection, the list a collection opens into (with its box pills), and A opening a game's page
from the other lists."""
import pytest


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.bg = lambda fn, done=None, err=None: None
    app.platforms = [{"id": 1, "name": "PlayStation", "display_name": "PlayStation", "rom_count": 40, "_system": "psx"}]
    app.platform_by_id = {1: app.platforms[0]}
    app.cover = lambda rom: None
    return app


def _col(i, name, ids=(1, 2, 3)):
    return {"id": i, "name": name, "rom_count": len(ids), "rom_ids": list(ids),
            "path_covers_small": ["/assets/c%d-%d.png" % (i, k) for k in range(2)]}


def _rom(i, size=100):
    return {"id": i, "name": "Lorem %d" % i, "fs_name": "Lorem %d.chd" % i, "fs_name_no_ext": "Lorem %d" % i,
            "platform_id": 1, "fs_size_bytes": size}


REGULAR = [_col(1, "Theme: Hidden Gems"), _col(2, "Top 100: PlayStation"), _col(3, "Top 25: Lorem"),
           _col(4, "Series: Dolor"), _col(5, "theme : Cosy Nights"), _col(6, "Weekend Favourites"),
           _col(7, "Picks: Rainy Day"), _col(8, "picks: Sunday"), _col(9, "Picks: Late"),
           _col(10, "Lorem: Best Of"), _col(11, "Empty", ()), _col(12, "Top10: Amet")]
SMART = [{"id": 1, "name": "Tiny games", "rom_count": 2, "rom_ids": [1, 2]}]


def test_names_put_collections_on_their_shelves_in_the_fixed_order(rb):
    kinds = rb.group_collections(REGULAR, SMART)
    assert [k["label"] for k in kinds] == ["Top lists", "Themes", "Series", "Picks", "Your collections", "Smart",
                                           "Browse by"]
    names = {k["label"]: [it["name"] for it in k["items"]] for k in kinds}
    assert names["Top lists"] == ["Top10: Amet", "Top 25: Lorem", "Top 100: PlayStation"]     # by N; the N stays
    assert names["Themes"] == ["Cosy Nights", "Hidden Gems"]            # the kind dropped, any case and spacing
    assert names["Series"] == ["Dolor"]
    assert names["Picks"] == ["Late", "Rainy Day", "Sunday"]            # three share "Picks:": a shelf of its own
    assert names["Your collections"] == ["Lorem: Best Of", "Weekend Favourites"]   # a one-off prefix is just a name
    assert names["Smart"] == ["Tiny games"]
    assert [it["name"] for it in names and kinds[-1]["items"]] == ["Genre", "Franchise", "Series", "Company",
                                                                   "Game mode", "Backlog", "Now Playing",
                                                                   "Your status"]
    assert all(rb.door(it) for it in kinds[-1]["items"])
    theme = kinds[1]["items"][0]
    assert (theme["full"], theme["kind"], theme["group"], theme["param"]) == ("theme : Cosy Nights", "theme", "Themes",
                                                                             "collection_id")
    assert "Empty" not in str(kinds)                                     # nothing in it: no tile


def test_no_collections_means_only_the_doors(rb):
    assert [k["label"] for k in rb.group_collections([], [])] == ["Browse by"]


def _screen(app, rb, tab="top"):
    scr = rb.CollectionScreen(app)
    scr.kinds = rb.group_collections(REGULAR, SMART)
    scr.tab = tab
    app.push(scr)
    return scr


def test_the_kinds_are_tabs_all_first_favourites_first_romms_lists_last(rb):
    regular = REGULAR + [dict(_col(13, "Series: Amet"), is_favorite=True)]
    tabs = rb.collection_tabs(rb.group_collections(regular, SMART))
    assert [t["label"] for t in tabs] == ["All", "Top lists", "Themes", "Series", "Picks", "Your collections", "Smart",
                                              "RomM's lists"]
    names = {t["key"]: [it["name"] for it in t["items"]] for t in tabs}
    assert names["series"] == ["Amet", "Dolor"]                      # the favourite first, the kind never repeated
    assert names["all"][0] == "Amet" and len(names["all"]) == 13     # every collection once, then A to Z
    assert names["all"][1:4] == ["Cosy Nights", "Dolor", "Hidden Gems"]
    many = regular + [_col(20 + i, "%s: Lorem %d" % (k, i)) for i, k in enumerate(["Aa", "Bb", "Cc"] * 3)]
    tabs = rb.collection_tabs(rb.group_collections(many, SMART))     # too many kinds: the rest share Others
    assert [t["label"] for t in tabs] == ["All", "Top lists", "Themes", "Series", "Others", "RomM's lists"]
    assert len(tabs[-2]["items"]) == 9 + 3 + 2 + 1
    assert [it["name"] for it in tabs[-1]["items"]][:2] == ["Genre", "Franchise"]     # doors, as Browse by's


def test_moving_in_the_grid_and_the_tabs_to_romms_lists(app, rb):
    scr = _screen(app, rb, "theme")
    k, it = scr.current()
    assert k["label"] == "Themes" and it["name"] == "Cosy Nights"
    assert scr.crumbs() == ["Collections"]
    scr.action("right")
    assert scr.current()[1]["name"] == "Hidden Gems"
    scr.action("right")                                              # past the end: stays
    assert scr.sel() == 1
    scr.action("up")                                                 # up from the top row: stays
    assert scr.sel() == 1 and not scr.at_door
    scr.action("r1")
    assert scr.current_tab()["key"] == "series"
    for _ in range(6):
        scr.action("r1")                                             # R to the last tab: RomM's lists
    k, it = scr.current()
    assert k["key"] == "browse" and it["name"] == "Genre" and ("A", "Open") in scr.hints()
    scr.action("ok")                                                 # a door: RomM's own groupings
    assert isinstance(app.stack[-1], rb.CollectionScreen) and app.stack[-1].vtype == "genre"
    app.pop()
    scr.action("l1")
    assert scr.current_tab()["key"] == "smart"
    scr.tab = "all"
    scr.sels["all"] = 0
    scr.action("down")                                               # Cards: three across
    assert scr.sel() == 3
    before = rb.letter_of(scr.current()[1]["name"])
    scr.action("r2")                                                 # the next letter
    assert rb.letter_of(scr.current()[1]["name"]) > before
    assert ("L2 R2", "A–Z") in scr.hints() and ("Y", "Search") in scr.hints()


def test_the_look_is_a_setting_switched_from_actions(app, rb, monkeypatch):
    monkeypatch.setattr(app, "apply_config", lambda *a, **kw: None)
    scr = _screen(app, rb, "theme")
    assert scr.look() == "cards"
    scr.menu(scr.current()[1])
    view = app.modal.entries[-1]
    assert view[0] == "View" and view[3] == "Cards" and view[4] == "choice"
    view[2](1)
    assert app.cfg["collections_look"] == "list"
    view[2](1)
    assert app.cfg["collections_look"] == "covers"
    for look in ("covers", "cards", "list"):
        app.cfg["collections_look"] = look
        app.targets = []
        scr.draw(app.canvas)
        assert len(scr.rects) == 2 and all(r.bottom <= 662 for r in scr.rects.values())


def test_a_tap_focuses_then_opens_and_the_door_opens_browse_by_romm(app, rb, monkeypatch):
    scr = _screen(app, rb, "theme")
    app.targets = []
    scr.draw(app.canvas)
    pushed = []
    monkeypatch.setattr(app, "push", pushed.append)
    second = scr.rects[1]
    app.tap(second.center)
    assert pushed == [] and scr.sel() == 1
    app.tap(second.center)
    assert isinstance(pushed[-1], rb.GameListScreen)
    scr.at_door = True
    assert ("X", rb.pads.ACTIONS) not in scr.hints()
    scr.action("ok")
    assert isinstance(pushed[-1], rb.CollectionScreen) and pushed[-1].vtype == "genre"


def test_browse_by_romm_has_a_tab_a_type_and_your_lists(app, rb, monkeypatch):
    scr = rb.CollectionScreen(app, "genre", "Genre")
    assert [t["key"] for t in scr.tabs()] == ["genre", "franchise", "collection", "company", "mode", "lists"]
    scr._loaded_virtual([{"id": "g1", "name": "Puzzle", "rom_count": 2, "rom_ids": [1, 2]}], "genre")
    app.push(scr)
    assert scr.current()[1]["name"] == "Puzzle" and scr.crumbs() == ["Collections", "Genre"]
    assert scr.hero_meta(scr.current()[1], {}) == "Genre, 2 games"
    scr.action("r1")
    assert scr.current_tab()["items"] is None and scr.current()[1] is None     # still loading
    app.draw()
    scr.tab = "lists"
    pushed = []
    monkeypatch.setattr(app, "push", pushed.append)
    assert [it["id"] for it in scr.items()] == ["backlog", "playing", "statuses"]
    scr.action("ok")
    assert isinstance(pushed[-1], rb.BacklogScreen)
    for _ in range(3):
        scr.action("r1")                                             # no door past its last tab
    assert not scr.at_door


def test_a_failed_type_says_so_and_the_others_still_load(app, rb):
    asked = []
    app.bg = lambda fn, done=None, err=None: asked.append((fn, done, err))
    scr = rb.CollectionScreen(app, "company", "Company")
    asked.pop(0)[2](rb.rommlib.RommError("Timed out"))
    assert scr.kind("company")["error"] == "Timed out" and len(asked) == 1     # the next type asked
    app.push(scr)
    app.draw()
    assert scr.current()[1] is None


def test_the_box_state_comes_from_romms_game_ids_then_the_games_themselves(app, rb, monkeypatch):
    scr = _screen(app, rb)
    k, it = scr.current()
    monkeypatch.setattr(app.library, "glimpse", lambda: {"1": {}, "9": {}})
    scr.enter()
    assert scr.state(it)["here"] == 1 and scr.foot(it)[1] == "1 of 3 here"
    roms = [_rom(1), _rom(2, 500), _rom(3, 700)]
    monkeypatch.setattr(app.library, "here_test", lambda system, wait=True: lambda rom: rom["id"] in (1, 2))
    scr.box[("collection_id", it["id"])]["roms"] = roms
    scr.enter()                                                          # back from a list: measured again
    st = scr.state(it)
    assert (st["here"], st["rest"]) == (2, 700)
    assert scr.foot(it)[1] == "2 of 3 here"
    scr.draw(app.canvas)


def test_the_focused_collections_games_are_fetched_after_a_moment_once(app, rb, monkeypatch):
    scr = _screen(app, rb)
    asked = []
    app.bg = lambda fn, done=None, err=None: asked.append(fn) or done(fn())
    monkeypatch.setattr(app.api, "roms_all", lambda **kw: [_rom(1), _rom(2)])
    k, it = scr.current()
    rb.draw.NOW = 10.0
    scr.draw(app.canvas)
    assert asked == []                                                   # just focused: not yet
    rb.draw.NOW = 11.0
    scr.draw(app.canvas)
    scr.draw(app.canvas)
    assert len(asked) == 1 and scr.box[("collection_id", 12)]["roms"][0]["id"] == 1
    assert scr.state(it)["rest"] == 200


def test_opening_a_collection_lists_all_of_it_with_the_box_pills(app, rb, monkeypatch):
    scr = _screen(app, rb)
    k, it = scr.current()
    roms = [_rom(1), _rom(2, 500), _rom(3, 700)]
    monkeypatch.setattr(app.library, "is_installed", lambda rom, system: rom["id"] == 1)
    monkeypatch.setattr(app.library, "here_test", lambda system, wait=True: lambda rom: rom["id"] == 1)
    scr.box.setdefault(("collection_id", it["id"]), {})["roms"] = roms
    gl = scr.list_of(it)
    assert isinstance(gl, rb.GameListScreen) and gl.whole and gl.pills and gl.static is roms
    assert gl.counts == {"all": 3, "here": 1, "away": 2} and gl.crumbs() == ["Collections", "Top lists", it["name"]]
    assert gl.here_total() == (1, 3)                                     # "1 of 3 on this box" at the tab row's right
    assert ("Y", "Search") in gl.hints()                                  # Y searches in every game list
    show = next(e for e in gl.list_controls() if e[0] == "Show")          # the filter: X Actions, and the pills
    assert show[3] == "All"
    show[2]()
    assert gl.box_filter == "here" and [r["id"] for r in gl.items] == [1]
    gl.set_box_filter(2)
    assert gl.box_filter == "away" and [r["id"] for r in gl.items] == [2, 3]
    labels = [e[0] for e in gl.list_actions()]
    assert "Download the rest" in labels and "Compare with RomM" in labels
    assert "Hide games on this box" not in [e[0] for e in gl.list_controls()]
    assert "Download the rest" in [e[0] for e in gl.list_actions()]
    sub = next(e[1] for e in gl.list_actions() if e[0] == "Download the rest")
    assert sub == "2 games · 1 KB"
    app.push(gl)
    app.targets = []
    gl.draw(app.canvas)
    grid = rb.gamebrowse.frame()[2]
    rows = [r for r, _ in app.targets if r.left == grid.left and r.width == grid.width]
    assert len(rows) == 2 and max(r.bottom for r in rows) <= 662          # the two not here, above the hint bar
    gl.action("ok")                                                      # A: the game's page from the list
    assert isinstance(app.stack[-1], rb.GameScreen) and app.stack[-1].source is gl


def test_a_whole_collection_is_fetched_when_it_isnt_in_yet(app, rb, monkeypatch):
    it = rb.item(_col(1, "Theme: Hidden Gems"), "collection_id", "Theme", "Hidden Gems", "Themes")
    fetched = []

    def bg(fn, done=None, err=None):
        fetched.append(fn)
        try:
            done(fn())
        except Exception as e:                      # noqa: BLE001 — a paged list asks RomM: no RomM here
            err(e)
    app.bg = bg
    monkeypatch.setattr(app.api, "roms_all", lambda **kw: [_rom(1), _rom(2)])
    gl = rb.GameListScreen(app, it["full"], collection=it, group="Themes", whole=True)
    assert len(fetched) == 1 and gl.pills and gl.counts["all"] == 2 and gl.total == 2
    big = rb.GameListScreen(app, it["full"], collection=dict(it, count=5000), group="Themes", whole=False)
    assert not big.whole and not big.pills and ("Y", "Search") in big.hints()


def test_the_menu_has_the_rest_to_download(app, rb, monkeypatch):
    scr = _screen(app, rb)
    k, it = scr.current()
    scr.menu(it)
    labels = [e[0] for e in app.modal.entries if e]
    assert labels == ["Open", "Compare with RomM", "Game night", "Download the rest", "Keep on this box", "View"]
    assert app.modal.entries[3][1] == "3 games" and app.modal.entries[3][2]
    monkeypatch.setattr(app.library, "glimpse", lambda: {"1": {}, "2": {}, "3": {}})
    scr.enter()
    scr.menu(it)
    assert app.modal.entries[3][1:] == ("Every game is on this box already", None)


def test_a_on_a_game_opens_its_page_from_backlog_and_game_night(app, rb, monkeypatch):
    rom = _rom(1)
    bl = rb.BacklogScreen(app)
    bl.items, bl.loading = [rom, _rom(2)], False
    assert ("A", "Open to download") in bl.hints()                 # not here: its page is the way to it
    bl.action("ok")
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom is rom and page.source is bl
    page.action("right")
    assert page.rom["id"] == 2 and bl.sel == 1
    gn = rb.GameNightScreen(app, rb.Scope.library(app))
    gn.picks = [rom]
    assert ("A", "Open to download") in gn.hints()
    gn.action("ok")
    assert isinstance(app.stack[-1], rb.GameScreen) and app.stack[-1].rom is rom


def test_an_empty_browse_by_type_says_so_instead_of_crashing(app, rb):
    """RomM with no franchise data: the Franchise wall opens, draws, moves and hints without a tile."""
    scr = rb.CollectionScreen(app, vtype="franchise", vlabel="Franchise")
    app.push(scr)
    scr._loaded_virtual([{"id": 1, "name": "Lorem", "rom_count": 0}])
    assert scr.current()[1] is None
    app.draw()
    assert scr.crumbs() == ["Collections", "Franchise"] and scr.hints() == [("B", "Back")]
    for a in ("left", "right", "down", "up", "ok", "x", "y", "l1", "r1"):
        scr.action(a)
    app.draw()


def test_ten_thousand_collections_draw_only_what_is_in_view(app, rb):
    many = [_col(100 + i, "Series: Lorem %05d" % i) for i in range(10000)]
    scr = rb.CollectionScreen(app)
    scr.kinds = rb.group_collections(many, [])
    scr.tab = "series"
    app.push(scr)
    app.draw()
    tabs = scr._tabs
    scr.action("r2")
    for _ in range(40):
        scr.action("down")
    app.draw()
    assert scr._tabs is tabs                                         # the tabs made once, not each frame
    assert len(scr.rects) <= 9 and scr.sel() > 100


def test_platforms_cards_picking_and_none(app, rb, monkeypatch):
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: None)
    app.platforms = [{"id": i, "name": "Lorem %d" % i, "display_name": "Lorem %d" % i, "rom_count": 10 * i,
                      "_system": "psx"} for i in range(1, 15)]
    scr = rb.PlatformScreen(app)
    app.push(scr)
    app.draw()
    assert len(scr.rects) == 9 and [h[0] for h in scr.hints()] == ["A", "X", "Y", "B"]
    scr.action("down")
    scr.action("right")
    assert scr.sel == 4
    scr.action("r1")                                                 # a page: three rows
    assert scr.sel == 13
    app.draw()
    scr.action("x")
    assert [e[0] for e in app.modal.entries if e] == ["Game night", "Pick several platforms"]
    app.modal.entries[1][2]()
    app.modal = None
    scr.action("ok")
    assert scr.picks == {14} and scr.crumbs() == ["Platforms", "Picking"]
    scr.action("y")
    assert len(scr.picks) == 14 and ("Y", "Pick none") in scr.hints()
    app.draw()
    scr.action("back")
    assert not scr.picking and not scr.picks
    app.platforms = []
    app.draw()
    assert scr.hints() == [("B", "Back")]
