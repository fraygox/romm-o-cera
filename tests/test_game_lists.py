"""Every list of games in the Spotlight language (rbui/screens/gamebrowse.py): the Game lists look
setting, A (Play now on the box, else the game's page), the game's own rows in X, and On this box /
Not here for a list RomM pages (the box lists what it has)."""
import os

import pytest

import rommlib


def _rom(i, name=None):
    return {"id": i, "name": name or "Lorem %03d" % i, "fs_name": "Lorem %03d.nes" % i,
            "fs_name_no_ext": "Lorem %03d" % i, "platform_id": 1, "fs_size_bytes": 40 << 10}


ROMS = [_rom(i) for i in range(130)]


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    a = rb.App(None, headless=True)
    a.platforms = [{"id": 1, "name": "NES", "display_name": "Nintendo Entertainment System", "rom_count": 130,
                    "_system": "nes"}]
    a.platform_by_id = {1: a.platforms[0]}
    a.cover = lambda rom: None
    a.detail = lambda rom: {}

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
    a.asked = []

    def roms(offset=0, limit=60, **kw):
        a.asked.append((offset, limit))
        return {"items": ROMS[offset:offset + limit], "total": len(ROMS), "char_index": {"L": 0}}
    a.api.roms = roms
    return a


def _here(rb, app, monkeypatch, ids):
    folder = os.path.join(rommlib.ROMS_ROOT, "nes")
    os.makedirs(folder, exist_ok=True)
    for i in ids:
        open(os.path.join(folder, "Lorem %03d.nes" % i), "w").close()
    monkeypatch.setattr(app.library, "is_installed", lambda rom, system: rom["id"] in ids)


def _draw(app, scr):
    app.targets = []
    scr.draw(app.canvas)


def test_the_game_lists_look_setting(isolated, rb):
    assert rommlib.DEFAULT_CONFIG["game_look"] == "list"
    show = rb.SettingsScreen.SHOW["gamelook"]
    cfg = dict(rommlib.DEFAULT_CONFIG)
    assert show(cfg) == "List"
    cfg["game_look"] = "covers"
    assert show(cfg) == "Covers"
    cfg["game_look"] = "compact"
    assert show(cfg) == "Compact"
    rommlib.save_config(dict(rommlib.DEFAULT_CONFIG, game_look="bogus"))
    assert rommlib.load_config()["game_look"] == "list"


def test_on_this_box_is_listed_by_the_box_for_a_paged_list(rb, app, monkeypatch):
    _here(rb, app, monkeypatch, {3, 70, 129})
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    app.push(scr)
    assert scr.here_total() == (3, 130) and scr.all_total == 130
    _draw(app, scr)
    scr.action("r1")                                          # On this box
    assert scr.box_filter == "here" and [r["id"] for r in scr.items] == [3, 70, 129]
    assert ("A", "Play now") in scr.hints()
    _draw(app, scr)
    scr.action("r1")                                          # Not here: RomM's pages, those left out
    assert scr.dense and 3 not in [r["id"] for r in scr.items] and scr.rail_starts() == []
    _draw(app, scr)
    scr.action("r1")
    assert scr.box_filter == "all" and scr.total == 130


def test_a_list_with_nothing_here_never_lists_the_whole_of_it(rb, app):
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    assert app.asked == [(0, 60)] and scr.here_total() == (0, 130)
    scr.set_box_filter(2)                                     # Not here is All then: paged, letters and all
    assert not scr.dense and scr.total == 130


def test_a_plays_a_game_here_and_opens_one_that_isnt(rb, app, monkeypatch):
    _here(rb, app, monkeypatch, {1})
    played = []
    monkeypatch.setattr(app, "play_entry", lambda rom, *a: ("Play now", "", lambda: played.append(rom["id"])))
    scr = rb.GameListScreen(app, "NES", static=ROMS[:5])
    app.push(scr)
    scr.sel = 1
    scr.action("ok")
    assert played == [1] and app.stack[-1] is scr
    scr.sel = 2
    scr.action("x")
    labels = [e[0] for e in app.modal.entries if e]
    assert labels[:3] == ["Download", "Open the game page", "More like this"] and "View" in labels
    app.modal = None
    scr.action("ok")
    assert isinstance(app.stack[-1], rb.GameScreen) and app.stack[-1].rom["id"] == 2


def test_the_lists_menu_is_three_tabs_and_opens_at_the_game_or_at_the_picks(rb, app, monkeypatch):
    """X on a list: the focused game's rows under its name, the whole list's under the list's,
    the view's last. It opens at the game; with games picked, at the list's tab, on what to do
    with them. A filter changed in the View tab stays there. No game focused: no tab for one."""
    scr = rb.GameListScreen(app, "NES", static=ROMS[:5])
    app.push(scr)
    scr.sel = 2
    scr.action("x")
    m = app.modal
    assert [t[:2] for t in m.tabs] == [("This game", "Lorem 002"), ("This list", "NES"), ("View", "NES")]
    tabs = [[e[0] for e in m.entries[a:b] if e] for _l, _t, a, b in m.tabs]
    assert tabs == [["Download", "Open the game page", "More like this"],
                    ["Game night", "Download every game in this list", "Pick several games"],
                    ["View", "Sort by", "Show", "Players"]]
    # (list_actions() is still every row that closes the menu, the game's among the list's)
    assert [e[0] for e in scr.list_actions()] == tabs[0] + tabs[1][:2]
    assert m.entries[m.sel][0] == "Download"
    m.sel = next(i for i, e in enumerate(m.entries) if e and e[0] == "Show")
    m.action("right")                                   # in place: the menu stays, on the same row of the same tab
    assert app.modal is m and scr.box_filter == "here" and (m.tab(), m.entries[m.sel][0]) == (2, "Show")
    m.action("left")
    app.modal = None
    scr.picking = True
    scr.sel = 1
    scr.action("ok")
    scr.action("x")
    m = app.modal
    assert m.tabs[m.tab()][0] == "This list" and m.entries[m.sel][0] == "Download 1 picked"
    app.modal = None
    scr._unpick()
    scr.sel = 0
    monkeypatch.setattr(scr, "focused_rom", lambda: None)
    scr.action("x")
    assert [t[0] for t in app.modal.tabs] == ["This list", "View"] and app.modal.tab() == 0


def test_an_empty_tab_and_a_failed_load_say_so(rb, app, monkeypatch):
    seen = []
    monkeypatch.setattr(rb.gamebrowse, "shelf_message", lambda c, f, rect, title, body="", color=None: seen.append(
        (title, color)))
    scr = rb.GameListScreen(app, "NES", static=ROMS[:3])
    scr.set_box_filter(1)
    _draw(app, scr)
    assert seen == [("None of these games is on this box yet", None)]

    def boom(**kw):
        raise rommlib.RommError("RomM error HTTP 503 on /api/roms")
    app.api.roms = boom
    seen.clear()
    _draw(app, rb.GameListScreen(app, "NES", platform=app.platforms[0]))
    assert seen == [("Couldn't load this list", rb.theme.RED)]


def test_a_list_marks_every_game_by_shape_and_none_by_a_word(rb, app, monkeypatch):
    """Every row keeps its shape (the tick here, the empty ring not here) and neither carries a word:
    a column never has a word on some of those rows and not on others (the tabs and the hero say
    it in words). No state is a blank cell."""
    _here(rb, app, monkeypatch, {0, 1, 2, 3})
    scr = rb.GameListScreen(app, "NES", static=ROMS[:5])
    app.push(scr)
    _draw(app, scr)
    assert scr.exception(ROMS[0]) == ("here", "") and scr.exception(ROMS[4]) == ("absent", "")
    app.cfg["game_look"] = "covers"                           # a cover keeps its tick
    _draw(app, scr)
    assert scr.exception(ROMS[0]) == ("here", "") and scr.exception(ROMS[4]) == ("absent", "")
    app.cfg["game_look"] = "list"
    _here(rb, app, monkeypatch, {0})
    scr = rb.GameListScreen(app, "NES", static=ROMS[:5])
    app.push(scr)
    _draw(app, scr)
    assert scr.exception(ROMS[0]) == ("here", "") and scr.exception(ROMS[4]) == ("absent", "")


def test_a_column_every_row_says_the_same_in_is_left_out(rb, app):
    """Region "World" on every row says nothing: the column goes, as the state column's norm does."""
    same = [dict(r, regions=["World"]) for r in ROMS[:5]]
    scr = rb.GameListScreen(app, "NES", static=same, platform=app.platforms[0])
    assert scr.row_col(same[0]) == "World" and not scr.col_says_something(same)
    mixed = same[:4] + [dict(ROMS[4], regions=["Japan"])]
    assert scr.col_says_something(mixed)


@pytest.mark.real_text
@pytest.mark.parametrize("size", ["default", "xlarge"])
def test_the_letter_rail_reaches_z_and_shows_the_current_letter_large(rb, app, monkeypatch, size):
    """More letters than fit: evenly sampled from the first to the last, the current one among
    them, nothing past the foot; the current letter on a disc 22 px and more across."""
    monkeypatch.setattr(rb.theme, "TEXT_SCALE", rb.theme.TEXT_SCALES[size])
    gg = rb.gamegrid
    letters = [chr(65 + k) for k in range(26)]
    discs = []
    real = gg.circle
    monkeypatch.setattr(gg, "circle", lambda c, col, ctr, r, *a: discs.append(r) or real(c, col, ctr, r, *a))
    for cur in ("A", "M", "Z"):
        drawn = gg.letter_rail(app.canvas, app.fonts, 300, 520, letters, cur)
        shown = [ch for ch, _r in drawn]
        assert shown[0] == "A" and shown[-1] == "Z" and cur in shown and len(shown) < 26
        assert drawn[-1][1].bottom <= 521
    assert min(discs) * 2 >= 22
    # a collection's rail is the same rail
    starts = [(k, ch) for k, ch in enumerate(letters)]
    out = rb.grid.letter_rail(app.canvas, app.fonts, (900, 300, 30, 220), starts, "Q")
    assert out[0][0] == 0 and out[-1][0] == 25 and 16 in [i for i, _r in out]


@pytest.mark.real_text
@pytest.mark.parametrize("size,least", [("default", 10), ("xlarge", 8)])
def test_the_compact_look_shows_ten_rows_and_more_of_the_same_rows(rb, app, monkeypatch, size, least):
    """Compact: the List look's rows (same marks, same columns), shorter, under a strip with the
    focused game's name and state: 10 rows and more at Default at 720p, every one inside the
    content's foot."""
    monkeypatch.setattr(rb.theme, "TEXT_SCALE", rb.theme.TEXT_SCALES[size])
    app.cfg["game_look"] = "compact"
    scr = rb.GameListScreen(app, "NES", platform=app.platforms[0])
    app.push(scr)
    rows = []
    real = rb.gamegrid.game_row
    monkeypatch.setattr(rb.gamegrid, "game_row", lambda c, app_, rom, r, *a, **k: rows.append(r) or real(c, app_, rom, r, *a, **k))
    _draw(app, scr)
    assert scr.ROWS >= least and len(rows) == scr.ROWS
    assert all(r.bottom <= rb.gamebrowse.CONTENT_BOTTOM for r in rows)
    app.cfg["game_look"] = "list"
    assert scr.ROWS < len(rows)
