"""Game ratings: RomM's rating of a game (its average of the sources that score it, out of 100)
in a box after the game's name in every hero, as a number on a list's rows, and the sources
behind it on the game's About tab, RomM's preferred source first. A game without one shows
nothing; Settings' Game ratings off hides all of it."""
import pytest

import rommlib


def _rom(i, score=None, **kw):
    r = {"id": i, "name": "Lorem %03d" % i, "fs_name": "Lorem %03d.nes" % i, "fs_name_no_ext": "Lorem %03d" % i,
         "platform_id": 1, "fs_size_bytes": 40 << 10, "metadatum": {"average_rating": score}}
    r.update(kw)
    return r


@pytest.mark.parametrize("value, want", [
    (82, 82), (82.4, 82), (82.5, 83), ("85.5", 86), ("7", 7), (100, 100), (250, 100), (0.2, 1),
    (0, None), (0.0, None), ("0.0", None), ("0", None), (None, None), ("", None), ("None", None), ("n/a", None),
    (-3, None), (True, None), (float("nan"), None), (float("inf"), None), ([80], None)])
def test_the_rating_is_romms_average_as_a_whole_number_or_nothing(value, want):
    assert rommlib.rating({"metadatum": {"average_rating": value}}) == want


def test_a_record_without_metadata_has_no_rating():
    assert rommlib.rating({}) is None and rommlib.rating({"metadatum": None}) is None
    assert rommlib.rating({"metadatum": []}) is None and rommlib.rating(None) is None


FULL = {"igdb_metadata": {"total_rating": "85.2"}, "moby_metadata": {"moby_score": "7.9"},
        "ss_metadata": {"ss_score": "8"}, "launchbox_metadata": {"community_rating": 3.9},
        "gamelist_metadata": {"rating": 0.75}}


def test_each_source_is_brought_to_the_same_scale_in_romms_order():
    assert rommlib.rating_sources(FULL) == [("IGDB", 85), ("MobyGames", 79), ("ScreenScraper", 80),
                                            ("LaunchBox", 78), ("gamelist.xml", 75)]
    # RomM's own order of metadata sources decides who's first; one it doesn't name goes last
    assert rommlib.rating_sources(FULL, ["ss", "hasheous", "launchbox", "igdb"]) == [
        ("ScreenScraper", 80), ("LaunchBox", 78), ("IGDB", 85), ("MobyGames", 79), ("gamelist.xml", 75)]
    assert rommlib.rating_sources(FULL, [None, 3]) == rommlib.rating_sources(FULL)


def test_only_the_sources_with_a_score_are_named():
    rec = {"igdb_metadata": {"total_rating": "0.0"}, "moby_metadata": {"moby_score": None},
           "ss_metadata": {"ss_score": "9.1"}, "launchbox_metadata": "odd", "gamelist_metadata": {}}
    assert rommlib.rating_sources(rec) == [("ScreenScraper", 91)]
    assert rommlib.rating_sources({}) == [] and rommlib.rating_sources(None) == []


def test_romms_source_order_is_read_from_its_config(mock_url):
    api = rommlib.Api(mock_url, "demo")
    assert api.metadata_priority()[:3] == ["igdb", "moby", "ss"]


@pytest.mark.parametrize("answer", [{}, {"SCAN_METADATA_PRIORITY": "igdb"}, [], rommlib.RommError("no")])
def test_a_romm_that_doesnt_say_its_order_gives_none(monkeypatch, answer):
    api = rommlib.Api("http://127.0.0.1:9", "x")

    def get(path, *a, **k):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(api, "get", get)
    assert api.metadata_priority() is None


# ------------------------------------------------------------------ the screens

@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    monkeypatch.setattr(rb.draw, "_SCROLLS", {})
    a = rb.App(None, headless=True)
    a.platforms = [{"id": 1, "name": "NES", "display_name": "Nintendo Entertainment System", "rom_count": 9,
                    "_system": "nes"}]
    a.platform_by_id = {1: a.platforms[0]}
    a.cover = lambda rom: None

    def bg(fn, done=None, err=None):
        try:
            res = fn()
        except Exception as e:                       # noqa: BLE001
            if err:
                err(e)
            return
        if done:
            done(res)
    a.bg = bg
    a.api.me = lambda max_age=300: {"id": 1}
    yield a
    a.cfg["text_size"] = "default"
    a.apply_text_size()


def _drawn(rb, app, monkeypatch, scr):
    """Every text the screen draws: [(text, pos)]."""
    calls = []
    real = rb.text

    def spy(c, font, s, pos, *a, **k):
        calls.append((s, pos))
        return real(c, font, s, pos, *a, **k)
    rb.patch(monkeypatch, "text", spy)
    app.targets = []
    scr.draw(app.canvas)
    rb.patch(monkeypatch, "text", real)
    return calls


def _count(calls, s):
    return sum(1 for t, _pos in calls if t == s)


ROMS = [_rom(1, 87), _rom(2, None), _rom(3, 0), _rom(4, "61.5")]


@pytest.mark.parametrize("look, rows", [("list", True), ("compact", True), ("covers", False)])
def test_a_list_shows_the_focused_games_rating_by_its_name_and_each_rows(rb, app, monkeypatch, look, rows):
    app.cfg["game_look"] = look
    app.detail = lambda rom: {}
    scr = rb.GameListScreen(app, "NES", static=ROMS)
    app.push(scr)
    scr.sel = 0
    calls = _drawn(rb, app, monkeypatch, scr)
    assert _count(calls, "87") == (2 if rows else 1)         # the hero's box, and its row
    assert _count(calls, "62") == (1 if rows else 0)         # "61.5": a row's, rounded
    assert not [t for t, _p in calls if t in ("0", "None", "N/A")]
    scr.sel = 1                                              # a game RomM has no rating for: nothing in its hero
    calls = _drawn(rb, app, monkeypatch, scr)
    assert _count(calls, "87") == (1 if rows else 0)
    app.cfg["ratings"] = False                               # Settings' Game ratings off: nowhere
    scr.sel = 0
    calls = _drawn(rb, app, monkeypatch, scr)
    assert not _count(calls, "87") and not _count(calls, "62")


def test_the_rows_keep_their_columns_without_the_rating(rb, app, monkeypatch):
    """Off, the region goes back to where it was: the rating's column takes no room."""
    app.detail = lambda rom: {}
    roms = [_rom(1, 87, regions=["Europe"]), _rom(2, 70, regions=["Japan"])]
    scr = rb.GameListScreen(app, "NES", static=roms, platform=app.platforms[0])
    app.push(scr)
    on = next(p for t, p in _drawn(rb, app, monkeypatch, scr) if t == "Europe")
    app.cfg["ratings"] = False
    scr.__dict__.pop("_col_on", None)
    off = next(p for t, p in _drawn(rb, app, monkeypatch, scr) if t == "Europe")
    assert off[0] - on[0] == rb.T(rb.gamegrid.SCORE_W)


def _page(rb, app, rec):
    app.detail = lambda rom: rec
    app.details[rec["id"]] = rec
    page = rb.GameScreen(app, rec)
    app.push(page)
    return page


def test_the_game_page_shows_the_rating_and_about_names_its_sources(rb, app, monkeypatch):
    rec = _rom(1, 82.5, igdb_metadata={"total_rating": "85.0"}, ss_metadata={"ss_score": "8.0"})
    page = _page(rb, app, rec)
    calls = _drawn(rb, app, monkeypatch, page)
    assert _count(calls, "83") == 1
    assert dict(page.facts(rec))["Rating"] == "IGDB 85 · ScreenScraper 80"
    app.rating_order = ["ss", "igdb"]                        # this RomM prefers ScreenScraper: it's first
    assert dict(page.facts(rec))["Rating"] == "ScreenScraper 80 · IGDB 85"
    app.cfg["ratings"] = False
    assert dict(page.facts(rec))["Rating"] == ""             # (an empty fact isn't drawn)
    assert not _count(_drawn(rb, app, monkeypatch, page), "83")


def test_one_source_is_named_once_and_none_leaves_about_without_the_row(rb, app):
    one = _rom(1, 90, moby_metadata={"moby_score": "9.0"})
    assert dict(_page(rb, app, one).facts(one))["Rating"] == "MobyGames 90"
    bare = _rom(2, None, igdb_metadata={"total_rating": "0.0"})
    assert dict(_page(rb, app, bare).facts(bare))["Rating"] == ""


@pytest.mark.parametrize("size", ["default", "xlarge"])
@pytest.mark.parametrize("title", ["Lorem", "Lorem Ipsum Dolor Sit Amet Consectetur Adipiscing Elit Sed Do Eiusmod"])
def test_the_rating_stays_inside_the_words_column_after_any_name(rb, app, monkeypatch, size, title):
    """A long name gives the box its room (it steps down a size, then slides): the box is never
    pushed out of the column, at Extra large text either."""
    app.cfg["text_size"] = size
    app.apply_text_size()
    sp, f = rb.spotlight, app.fonts
    boxes = []
    real = sp.score_box
    monkeypatch.setattr(sp, "score_box", lambda *a, **k: boxes.append(real(*a, **k)) or boxes[-1])
    sp.scored_line(app.canvas, f, title, (sp.M, 100), rb.theme.TEXT, sp.TEXT_W, (f.h1, f.h2), ("t", title), 100)
    assert len(boxes) == 1
    assert sp.M + min(rb.measure(f.h2, title), 40) < boxes[0].left and boxes[0].right <= sp.M + sp.TEXT_W + 1


def test_the_app_asks_romm_for_its_source_order_once_it_connects(rb, isolated, mock_url, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", mock_url)
    monkeypatch.setenv("ROMM_TOKEN", "demo")
    pygame.init()
    a = rb.App(None, headless=True)
    a.music_in_tests = True

    def bg(fn, done=None, err=None):
        try:
            r = fn()
        except Exception as e:                      # noqa: BLE001
            (err or (lambda e: None))(e)
            return
        if done:
            done(r)
    monkeypatch.setattr(a, "bg", bg)
    assert a.rating_order is None
    a.load_platforms()
    assert a.status == "Online" and a.rating_order[:3] == ["igdb", "moby", "ss"]
    monkeypatch.setattr(a.api, "metadata_priority", lambda: None)     # a RomM that doesn't say: still Online
    a.load_platforms()
    assert a.rating_order is None and a.status == "Online" and a.api.down is None


# ------------------------------------------------------------------ sorting a list by it

def _controls(scr):
    return {e[0]: e[3] for e in scr.list_controls() if len(e) > 3}


def test_a_platforms_list_sorts_a_to_z_newest_or_best_rated(rb, app):
    asked = []

    def get(path, params=None, **k):
        asked.append(dict(params or {}))
        return {"items": [dict(r) for r in ROMS], "total": len(ROMS), "char_index": {"l": 0}}
    app.api.get = get
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    assert _controls(scr)["Sort"] == "A to Z" and scr.starts == [(0, "L")]
    scr._cycle_sort()
    assert _controls(scr)["Sort"] == "Newest first"
    scr._cycle_sort()
    assert scr.order_by == "rating" and _controls(scr)["Sort"] == "Best rated first"
    q = asked[-1]
    assert (q["order_by"], q["order_dir"], q["platform_ids"]) == ("average_rating", "desc", [1])
    assert q["with_char_index"] == "false" and scr.starts == [] and scr.rail_starts() == []   # no letters to jump to
    assert scr.filter_note() == "Best rated first"
    name_sig = rb.GameListScreen(app, "NES", platform=app.platforms[0]).scan_sig()
    assert scr.scan_sig() != name_sig                    # On this box is listed again, in this order
    scr.box_filter = "away"                              # Not here reads RomM's pages in the same order
    scr.reset()
    assert asked[-1]["order_by"] == "average_rating" and asked[-1]["order_dir"] == "desc"
    scr._cycle_sort()
    assert scr.order_by == "name" and asked[-1]["order_by"] == "name"
    scr._cycle_sort(-1)                                  # and back the other way
    assert scr.order_by == "rating"
    scr._cycle_sort(-1)
    assert scr.order_by == "id_desc"


def test_best_rated_isnt_offered_with_game_ratings_off(rb, app):
    app.api.get = lambda path, params=None, **k: {"items": [], "total": 0}
    app.cfg["ratings"] = False
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    seen = []
    for _i in range(4):
        scr._cycle_sort()
        seen.append(scr.order_by)
    assert seen == ["id_desc", "name", "id_desc", "name"]
    scr._cycle_sort(-1)
    assert scr.order_by == "id_desc"


def test_lists_that_arent_romms_pages_dont_offer_a_sort(rb, app):
    app.api.get = lambda path, params=None, **k: {"items": [], "total": 0}
    assert "Sort" not in _controls(rb.GameListScreen(app, "More", static=[dict(r) for r in ROMS]))
    assert "Sort" not in _controls(rb.GameListScreen(app, "Lorem", search="lorem"))
    col = {"id": 3, "param": "collection_id", "name": "Lorem"}
    assert "Sort" not in _controls(rb.GameListScreen(app, "Lorem", collection=col))


def test_the_mock_sorts_by_rating_as_romm_does(mock_url):
    api = rommlib.Api(mock_url, "demo")
    pid = max(api.platforms(), key=lambda p: p["rom_count"])["id"]
    for way in ("desc", "asc"):
        got, off = [], 0
        while True:
            page = api.get("/api/roms", {"platform_ids": [pid], "limit": 100, "offset": off,
                                         "order_by": "average_rating", "order_dir": way})
            got += page["items"]
            off += 100
            if off >= page["total"] or not page["items"]:
                break
        scores = [r["metadatum"]["average_rating"] for r in got]
        rated = [s for s in scores if s is not None]
        assert rated and scores == rated + [None] * (len(scores) - len(rated))     # no rating: last either way
        assert rated == sorted(rated, reverse=way == "desc") and len(set(rated)) > 1
