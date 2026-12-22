"""Sorting a list of games (rbui/widgets/gamesort.py): every field RomM sorts by, both ways, in every list."""
import pytest

import rommlib


def rom(i, name, **k):
    r = {"id": i, "platform_id": 1, "name": name, "fs_name": name + ".zip", "fs_name_no_ext": name,
         "fs_size_bytes": 1000 * i, "regions": ["USA"], "metadatum": {}, "platform_slug": "nes"}
    return dict(r, **k)


# (B has nothing RomM could sort by but what every game has)
A = rom(1, "Amet", metadatum={"first_release_date": 800000000000, "average_rating": 60.0},
        hltb_metadata={"main_story": 7200}, rom_user={"last_played": "2026-10-01T10:00:00Z"},
        created_at="2026-01-03T00:00:00Z", updated_at="2026-02-01T00:00:00Z", fs_name="zz.zip")
B = rom(2, "Bibendum", hltb_metadata=None, rom_user={"last_played": None},
        created_at="2026-01-02T00:00:00Z", updated_at="2026-02-02T00:00:00Z")
C = rom(3, "The Cras", name_sort_key="cras", metadatum={"first_release_date": 700000000000, "average_rating": 90.0},
        hltb_metadata={"main_story": 90000}, rom_user={"last_played": "2026-11-01T10:00:00+00:00"},
        created_at="2026-01-01T00:00:00Z", updated_at="2026-02-03T00:00:00Z")


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.bg = lambda fn, done=None, err=None: done(fn()) if done else fn()
    app.platforms = [{"id": 1, "name": "NES", "display_name": "NES", "_system": "nes", "rom_count": 3}]
    app.platform_by_id = {1: app.platforms[0]}
    app.asked = []

    def get(path, params=None, **k):
        app.asked.append(dict(params or {}))
        return {"items": [dict(r) for r in (A, B, C)], "total": 3, "char_index": {"a": 0, "b": 1, "c": 2}}
    app.api.get = get
    return app


def names(scr):
    return [r["name"] for r in scr.listed()]


def controls(scr):
    return {e[0]: e for e in scr.list_controls()}


def test_every_field_orders_both_ways_with_the_unknown_last(rb):
    gs = rb.gamesort
    up = {"name": "ABC", "file": "BCA", "size": "ABC", "released": "CAB", "rating": "ACB", "length": "ACB",
          "played": "ACB", "added": "CBA", "updated": "ABC", "platform": "ABC"}
    assert set(up) == set(gs.FIELDS)
    ids = {"A": 1, "B": 2, "C": 3}
    unknown = {"released", "rating", "length", "played"}
    for key, want in up.items():
        got = [r["id"] for r in gs.ordered([B, C, A], gs.Order(key, False))]
        assert got == [ids[c] for c in want], key
        back = [r["id"] for r in gs.ordered([B, C, A], gs.Order(key, True))]
        want = want[:2][::-1] + want[2] if key in unknown else want if key == "platform" else want[::-1]
        assert back == [ids[c] for c in want], key


def test_romm_is_asked_for_the_order_of_a_list_it_pages(rb, app):
    gs = rb.gamesort
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    assert (app.asked[-1]["order_by"], app.asked[-1]["order_dir"]) == ("name", "asc") and scr.filter_note() == ""
    for key, f in gs.FIELDS.items():
        for desc in (False, True):
            scr.set_order(gs.Order(key, desc))
            q = next(p for p in reversed(app.asked) if p["limit"] == scr.PAGE)
            assert (q["order_by"], q["order_dir"]) == (f.romm, "desc" if desc else "asc") and q["platform_ids"] == [1]
            assert q["with_char_index"] == ("true" if key in ("name", "file") else "false")
    scr.box_filter = "away"                                  # Not here reads RomM's pages in the same order
    scr.reset()
    assert app.asked[-1]["order_by"] == "fs_name" and app.asked[-1]["order_dir"] == "desc"


def test_the_menu_opens_the_fields_and_turns_the_order_around_in_place(rb, app):
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    app.push(scr)
    assert controls(scr)["Sort by"][3] == "Name" and controls(scr)["Order"][3] == "A to Z"
    scr.open_menu()
    m = app.modal
    m.sel = next(i for i, e in enumerate(m.entries) if e and e[0] == "Sort by")
    m.action("left")                                         # there's nothing to step back to
    assert app.modal is m
    m.action("ok")
    pick = app.modal
    assert isinstance(pick, rb.SortMenu) and pick.entries[pick.sel][0] == "Name"
    assert "Platform" not in [e[0] for e in pick.entries]    # one platform's list
    pick.sel = next(i for i, e in enumerate(pick.entries) if e[0] == "Size")
    pick.action("ok")
    assert app.modal is None and scr.order == ("size", True) and scr.filter_note() == "Size · Biggest first"
    assert scr.filter_note(short=True) == "Biggest first" and scr.rail_starts() == []
    scr.open_menu()
    m = app.modal
    m.sel = next(i for i, e in enumerate(m.entries) if e and e[0] == "Order")
    m.action("right")
    assert app.modal is m and m.entries[m.sel][3] == "Smallest first" and scr.order == ("size", False)


def test_rating_goes_with_game_ratings(rb, app):
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    assert "rating" in scr.sort_keys()
    app.cfg["ratings"] = False
    assert "rating" not in scr.sort_keys()


def test_a_search_opens_best_match_first_and_sorts_too(rb, app):
    scr = rb.GameListScreen(app, "Search", search="lorem")
    assert app.asked[0]["order_by"] == "" and app.asked[0]["limit"] == 250
    assert controls(scr)["Sort by"][3] == "Best match" and "Order" not in controls(scr)
    assert scr.sort_keys()[0] == "best" and "platform" in scr.sort_keys()
    scr.set_order(rb.gamesort.start("released"))
    q = app.asked[-1]
    assert (q["order_by"], q["search_term"], q["limit"]) == ("first_release_date", "lorem", scr.PAGE)
    assert names(scr) == ["Amet", "Bibendum", "The Cras"]                 # RomM's order stands: not ranked again


def test_a_paged_collection_keeps_its_games_when_sorted(rb, app):
    col = {"id": 3, "param": "collection_id", "name": "Lorem"}
    scr = rb.GameListScreen(app, "Lorem", collection=col)
    scr.set_order(rb.gamesort.start("size"))
    q = app.asked[-1]
    assert q["collection_id"] == 3 and q["order_by"] == "fs_size_bytes" and "platform_ids" not in q


def test_games_held_here_are_sorted_here(rb, app):
    scr = rb.GameListScreen(app, "More", static=[dict(r) for r in (C, A, B)])
    n = len(app.asked)
    assert names(scr) == ["The Cras", "Amet", "Bibendum"] and controls(scr)["Sort by"][3] == "As listed"
    scr.set_order(rb.gamesort.start("length"))
    assert names(scr) == ["Amet", "The Cras", "Bibendum"]
    scr.set_order(rb.gamesort.start("name"))
    assert names(scr) == ["Amet", "Bibendum", "The Cras"]
    assert [lab for _i, lab in scr.rail_starts()] == ["A", "B", "C"]        # "The Cras" is under C, as in RomM
    scr.set_order(rb.gamesort.Order("name", True))
    assert [lab for _i, lab in scr.rail_starts()] == ["C", "B", "A"]
    scr.set_order(scr.own_order)
    assert names(scr) == ["The Cras", "Amet", "Bibendum"] and len(app.asked) == n


def test_on_this_box_is_listed_once_and_sorted_here(rb, app, monkeypatch):
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    monkeypatch.setattr(scr, "installed", lambda r: r["id"] != 2)
    scr.scan.update(sig=scr.scan_sig(), state="done", items=[dict(A), dict(B), dict(C)])
    scr.set_box_filter(1)
    assert names(scr) == ["Amet", "The Cras"]
    n = len(app.asked)
    scr.set_order(rb.gamesort.start("size"))
    assert names(scr) == ["The Cras", "Amet"] and len(app.asked) == n


def test_what_a_kept_game_carries_is_enough_to_sort_it(rb):
    for keep in (rb.GameListScreen.KEEP, rb.MyListScreen.KEEP):
        cut = [{k: r[k] for k in keep if k in r} for r in (A, B, C)]
        for key in rb.gamesort.FIELDS:
            assert [rb.gamesort.value(r, key) for r in cut] == [rb.gamesort.value(r, key) for r in (A, B, C)], key


def test_your_lists_sort_and_download_in_the_order_shown(rb, app, monkeypatch):
    monkeypatch.setattr(rommlib.Api, "user_list", lambda self, name, offset=0, limit=100, platform_ids=None:
                        {"items": [dict(r) for r in (C, A, B)], "total": 3, "filtered": False})
    planned = []
    monkeypatch.setattr(rommlib, "backlog_fit_listed", lambda api, items, cfg, **k: planned.append(
        [r["id"] for r, _s in items]) or {"fit": [(r, 1) for r, _s in items], "wait": [], "free": 1})
    scr = rb.MyListScreen(app, "playing")
    assert scr.order == ("played", True) and scr.filter_note() == "" and names(scr)[0] == "The Cras"
    scr.replan()
    scr.set_order(rb.gamesort.start("name"))
    assert names(scr) == ["Amet", "Bibendum", "The Cras"] and scr.plan_sig != scr.queue_sig()
    scr.replan()
    assert planned == [[3, 1, 2], [1, 2, 3]] and [r["id"] for r in scr.plan["todo"]] == [1, 2, 3]
    assert {"Sort by", "Order"} <= {e[0] for e in scr.menu_entries() if e}


def test_a_row_says_what_the_list_is_sorted_by(rb, app):
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    assert scr.row_col(A) == "USA"
    for key, said, none in (("released", "1995", ""), ("length", "2 h", ""), ("played", "1 Oct 2026", ""),
                            ("size", "USA", "USA")):
        scr.set_order(rb.gamesort.start(key))
        assert (scr.row_col(A), scr.row_col(B)) == (said, none), key
    many = rb.GameListScreen(app, "Search", search="lorem")
    many.set_order(rb.gamesort.start("released"))
    assert (many.row_col(A), many.row_col(B)) == ("NES · 1995", "NES")
    said = [rb.gamesort.value_words({"hltb_metadata": {"main_story": s}}, "length") for s in (0, 1500, 5400, 90000)]
    assert said == ["", "25 min", "1 h 30 min", "25 h"]


def test_the_mock_sorts_by_every_field_as_romm_does(mock_url, rb):
    gs = rb.gamesort
    api = rommlib.Api(mock_url, "demo")
    pid = min(api.platforms(), key=lambda p: p["rom_count"] if p["rom_count"] > 30 else 10 ** 9)["id"]
    for key in set(gs.FIELDS) - {"added"}:                   # (the mock puts its real games first there)
        for desc in (False, True):
            vals = [gs.value(r, key) for r in api.roms_all(platform_ids=[pid], limit=250, **gs.asked(gs.Order(key, desc)))]
            known = [v for v in vals if v is not None]
            assert vals == known + [None] * (len(vals) - len(known)) and known == sorted(known, reverse=desc), key


def test_a_tall_menu_stays_clear_of_the_button_bar(rb, app):
    import pygame
    from rbui import modals
    app.push(rb.GameListScreen(app, "NES", platform=app.platforms[0]))
    m = rb.ActionMenu(app, "Lorem", [("Row %d" % i, "", lambda: None) for i in range(30)])
    app.modal = m
    boxes = []
    real, modals.rrect = modals.rrect, lambda c, col, r, *a, **k: (boxes.append(pygame.Rect(r)), real(c, col, r, *a, **k))[1]
    try:
        app.draw()
    finally:
        modals.rrect = real
    menu = next(b for b in boxes if b.width == m.WIDTH)
    assert menu.top >= 8 and menu.bottom <= modals.HINTS_TOP - 8


def test_an_entry_shown_as_the_copy_here_says_the_value_it_was_placed_by(rb, app):
    """One entry a game: RomM orders the list by its own pick, so the column says that one's date."""
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    scr.set_order(rb.gamesort.start("released"))
    copy = dict(B, id=9, metadatum={"first_release_date": 1500000000000})
    scr.stands[9] = A
    assert scr.folded() and scr.row_col(copy) == "1995" and scr.row_col(C) == "1992"


def test_game_night_doesnt_change_what_a_row_stands_for(rb, app, monkeypatch):
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    given = []
    monkeypatch.setattr(rb.games, "here_first", lambda app, page, keeps, picks: given.append(picks) or page)
    scr._query(0, 60)
    scr._query(0, 60, players=0)
    assert given[0] is scr.stands and given[1] is None
