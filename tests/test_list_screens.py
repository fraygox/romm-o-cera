"""List screens: selection, paging, the scroll that follows the selection,
the visible window's row hit rects and the touch rule (first tap selects,
second opens). The expected values are today's behaviour, hard-coded, so a
shared list base can replace each screen's own copy without changing it."""
import pytest


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.feed = None

    def bg(fn, done=None, err=None):               # background loads hand back app.feed
        if done and app.feed is not None:
            done(app.feed)
    monkeypatch.setattr(app, "bg", bg)
    return app


def _leftovers(rb, app, n):
    return [{"path": "/nowhere/f%02d.part" % i, "kind": "Partial file", "size": i + 1} for i in range(n)]


def _installed(rb, app, n):
    return [{"id": i, "name": "Game %02d" % i, "system": "gba", "when": "2026-01-01", "size": i + 1}
            for i in range(n)]


def _cands(n, systems=False):
    return [{"system": "s%02d" % i if systems else "psx", "root": "/r/psx/G%02d.cue" % i,
             "files": ["/r/psx/G%02d.cue" % i], "name": "G%02d" % i, "mode": "createcd", "label": "CHD",
             "size": (n - i) << 20, "enabled": True, "setting": "x", "xiso": False, "cut": 0} for i in range(n)]


def _bios(rb, app, n):
    return [{"name": "System %02d" % i, "system": "s%02d" % i, "missing": [], "offers": [], "required": ["a.bin"],
             "fetched": {}, "here": True} for i in range(n)]


def _games(rb, app, n):
    return [{"path": "/nowhere/gba/G%02d.gba" % i, "name": "Game %02d" % i, "system": "gba", "size": (n - i) << 20,
             "lastplayed": None, "playcount": 0} for i in range(n)]


def _unseen(rb, app, n):
    return [{"path": "%s/gba/F%02d.7z" % (rb.rommlib.ROMS_ROOT, i), "system": "gba", "kind": "archive",
             "why": "an archive gba doesn't take", "size": i + 1} for i in range(n)]


def _conversions(n):
    return [{"kind": "queued", "name": "%02d.json" % i, "title": "Disc %02d" % i, "discs": 1, "size": 1 << 20,
             "mode": "createcd"} for i in range(n)]


def _findings(n):
    return [{"severity": "damaged", "system": "gba", "path": "/nowhere/gba/G%02d.gba" % i, "problem": "Bad zip",
             "rom": None} for i in range(n)]


def _make(rb, app, name, n, monkeypatch=None):
    """(screen with n rows, reload(m): the same screen re-read with m rows)."""
    if name == "LeftoversScreen":
        app.feed = _leftovers(rb, app, n)
        scr = rb.LeftoversScreen(app)
        return scr, lambda m: scr._loaded(_leftovers(rb, app, m))
    if name == "InstalledScreen":
        app.feed = _installed(rb, app, n)
        app.detail = lambda rom: {}                   # RomM hasn't got them: the panel from what's on the box
        scr = rb.InstalledScreen(app)
        return scr, lambda m: scr._loaded(_installed(rb, app, m))
    if name == "CompressSystemScreen":
        scr = rb.CompressSystemScreen(app, "psx")
        scr._loaded(_cands(n))
        return scr, lambda m: scr._loaded(_cands(m))
    if name == "CompressScreen":
        scr = rb.CompressScreen(app)
        scr._loaded(_cands(n, systems=True))
        return scr, lambda m: scr._loaded(_cands(m, systems=True))
    if name == "BiosScreen":
        app.feed = _bios(rb, app, n)
        scr = rb.BiosScreen(app)

        def reload(m):
            app.feed = _bios(rb, app, m)
            scr.load()
        return scr, reload
    if name == "FreeUpScreen":
        app.feed = _games(rb, app, n)
        scr = rb.FreeUpScreen(app)
        return scr, lambda m: scr._loaded(_games(rb, app, m))
    if name == "UnseenScreen":
        app.feed = _unseen(rb, app, n)
        scr = rb.UnseenScreen(app)
        return scr, lambda m: scr._loaded(_unseen(rb, app, m))
    if name == "ConversionsScreen":
        have = [_conversions(n)]
        rb.patch(monkeypatch, "conversion_rows", lambda: have[0])
        scr = rb.ConversionsScreen(app)

        def reload(m):
            have[0] = _conversions(m)
            scr.refresh()
        return scr, reload
    if name == "AuditScreen":                         # one check, no reload
        app.feed = (_findings(n), {"checked": 0})
        return rb.AuditScreen(app), None
    raise AssertionError(name)


# name: (ROWS, first row's y, ROW_H, gap below each row box)
GEOMETRY = {
    "LeftoversScreen": (9, 125, 56, 6),
    "InstalledScreen": (9, 125, 56, 6),
    "CompressSystemScreen": (9, 125, 56, 6),
    "CompressScreen": (9, 125, 56, 6),
    "BiosScreen": (9, 125, 56, 6),
    "FreeUpScreen": (9, 125, 56, 6),
    "UnseenScreen": (9, 125, 56, 6),
    "ConversionsScreen": (9, 125, 56, 6),
    "AuditScreen": (9, 125, 56, 6),
}
# the list's x and width where it isn't the whole screen (a panel beside it); "split": as wide as
# its rows need (layout.split), the panel taking the rest
XW = {"InstalledScreen": (48, 712), "LeftoversScreen": (48, 712), "UnseenScreen": (48, 712), "CompressScreen": (48, 712),
      "CompressSystemScreen": (48, 712), "ConversionsScreen": (48, 712), "BiosScreen": (48, 712), "FreeUpScreen": (48, 712)}
# (the tool screens' fixed grid, rbui/widgets/toolpage.py: a 712-wide list at the margin, the column from 800)


def _xw(rb, app, scr, name):
    got = XW.get(name, (48, rb.W - 96))
    if got != "split":
        return got
    rows = _frame(app, scr, rows=True)
    lst = rb.CONTENT
    w = rows[0][2]
    assert rb.split(w)[0].width == w and lst.width * rb.LIST_MIN <= w + 1 and w <= lst.width * rb.LIST_MAX
    return lst.left, w


def _script(rows):
    return (["down"] * (rows + 1) + ["r1"] * 3 + ["l1"] + ["up"] * 3 + ["r1"] * 4 + ["down"] +
            ["l1"] * 5 + ["up"])


# (sel, scroll) after each step of _script, on 3 * ROWS + 2 rows
TRACE = {
    9: [(1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 0), (8, 0), (9, 1), (10, 2), (19, 11), (28, 20),
        (28, 20), (19, 19), (18, 18), (17, 17), (16, 16), (25, 17), (28, 20), (28, 20), (28, 20), (28, 20),
        (19, 19), (10, 10), (1, 1), (0, 0), (0, 0), (0, 0)],
    10: [(1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 0), (8, 0), (9, 0), (10, 1), (11, 2), (21, 12),
         (31, 22), (31, 22), (21, 21), (20, 20), (19, 19), (18, 18), (28, 19), (31, 22), (31, 22), (31, 22),
         (31, 22), (21, 21), (11, 11), (1, 1), (0, 0), (0, 0), (0, 0)],
    8: [(1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 0), (8, 1), (9, 2), (17, 10), (25, 18), (25, 18),
        (17, 17), (16, 16), (15, 15), (14, 14), (22, 15), (25, 18), (25, 18), (25, 18), (25, 18), (17, 17),
        (9, 9), (1, 1), (0, 0), (0, 0), (0, 0)],
}


def _frame(app, scr, rows=False):
    """The hit rects drawn; rows: only the rows' (not a panel's chips, right of the list)."""
    app.targets = []
    scr.draw(app.canvas)
    rects = [tuple(r) for r, _ in app.targets]
    if rows and rects:
        return [r for r in rects if r[0] == rects[0][0] and r[2] == rects[0][2]]
    return rects


@pytest.mark.parametrize("name", sorted(GEOMETRY))
def test_moves_pages_and_scroll_follow(app, rb, name, monkeypatch):
    rows, y0, rh, gap = GEOMETRY[name]
    n = 3 * rows + 2
    scr, _ = _make(rb, app, name, n, monkeypatch)
    app.push(scr)
    x, w = _xw(rb, app, scr, name)
    assert getattr(scr, "ROWS", rows) == rows and scr.ROW_H == rh
    assert _frame(app, scr, rows=True) == [(x, y0 + k * rh, w, rh - gap) for k in range(rows)]
    seen = []
    for a in _script(rows):
        scr.action(a)
        rects = _frame(app, scr, rows=True)
        seen.append((scr.sel, scr.scroll))
        assert 0 <= scr.sel <= n - 1
        assert scr.scroll <= scr.sel < scr.scroll + rows
        vis = min(rows, n - scr.scroll)
        assert rects == [(x, y0 + k * rh, w, rh - gap) for k in range(vis)]
    assert seen == TRACE[rows]


@pytest.mark.parametrize("name", sorted(set(GEOMETRY) - {"FreeUpScreen"}))     # Free up space: a tap picks
def test_first_tap_selects_second_opens(app, rb, name, monkeypatch):
    rows, y0, rh, gap = GEOMETRY[name]
    scr, _ = _make(rb, app, name, 2 * rows, monkeypatch)
    app.push(scr)
    x, _ = _xw(rb, app, scr, name)
    for _ in range(rows + 3):
        scr.action("down")
    _frame(app, scr, rows=True)
    assert (scr.sel, scr.scroll) == (rows + 3, 4)
    opened = []
    monkeypatch.setattr(scr, "action", opened.append)
    pt = (x + 100, y0 + 2 * rh + rh // 2)             # the third visible row: row 6
    app.tap(pt)
    assert scr.sel == 6 and opened == []
    _frame(app, scr, rows=True)
    assert scr.scroll == 4
    app.tap(pt)
    assert scr.sel == 6 and opened == ["ok"]


@pytest.mark.parametrize("name", sorted(set(GEOMETRY) - {"AuditScreen"}))
def test_reload_clamps_the_selection(app, rb, name, monkeypatch):
    """A shorter list after a reload: sel moves to the new last row; Installed
    and BIOS clamp scroll at once, the rest leave it to the next draw."""
    rows = GEOMETRY[name][0]
    scr, reload = _make(rb, app, name, 3 * rows, monkeypatch)
    app.push(scr)
    for _ in range(3):
        scr.action("r1")
    _frame(app, scr)
    assert (scr.sel, scr.scroll) == (3 * rows - 1, 2 * rows)
    reload(5)
    keeps = name not in ("InstalledScreen", "BiosScreen")
    assert (scr.sel, scr.scroll) == (4, 2 * rows if keeps else 4)
    _frame(app, scr)
    assert (scr.sel, scr.scroll) == (4, 4)
    reload(0)
    assert scr.sel == 0
    for a in ("down", "up", "r1", "l1"):
        scr.action(a)
        assert scr.sel == 0
    _frame(app, scr)
    assert app.targets == [] and app.stack[-1] is scr


def test_compress_lists_rows_not_cands(app, rb):
    """Compress moves through its per-system rows, not the games under them."""
    scr = rb.CompressScreen(app)
    cands = _cands(4, systems=True) + [dict(c, root=c["root"] + "x") for c in _cands(4, systems=True)]
    scr._loaded(cands)
    assert len(scr.rows) == 4 and len(scr.cands) == 8
    for _ in range(6):
        scr.action("down")
    assert scr.sel == 3
    scr.action("r1")
    assert scr.sel == 3
    scr.action("l1")
    assert scr.sel == 0


def test_list_base_moves_pages_and_offsets_taps_past_tiles(app, rb):
    """The shared base on its own: STEP pages instead of ROWS, `base` tiles
    come before the rows (sel counts them; taps land at i + base), and a
    screen without `items` lists nothing rather than failing."""
    class Tiles(rb.ListScreen):
        ROWS, ROW_H, STEP, base = 4, 50, 3, 2

    scr = Tiles(app)
    assert (scr.sel, scr.scroll) == (0, 0) and scr.listed() == []
    assert not scr.nav("down") and scr.sel == 0 and not scr.nav("ok")
    scr.items = list("abcdefghij")
    scr.sel = 2
    assert scr.nav("r1") and scr.sel == 5
    scr.nav("r1"), scr.nav("r1"), scr.nav("r1")
    assert scr.sel == 11                                  # base + n - 1
    scr.nav("up")
    app.targets = []
    rows = list(scr.row_rects(100, x=10, w=300, gap=6))
    assert [i for i, _, _ in rows] == [5, 6, 7, 8] and scr.scroll == 5
    assert [tuple(r) for _, r, _ in rows] == [(10, 100 + k * 50, 300, 44) for k in range(4)]
    assert [on for _, _, on in rows] == [False, False, False, True]
    tapped = []
    scr.tap_row = tapped.append
    app.targets[0][1]()
    assert tapped == [7]                                  # row 5, after the 2 tiles
    scr.sel = 0                                            # on a tile: the window stays at the top row
    assert list(scr.visible()) == [0, 1, 2, 3] and scr.scroll == 0
    for _ in range(12):
        scr.nav("l1")
    assert scr.sel == 2
    scr.items, scr.sel, scr.scroll = list("abc"), 11, 6
    scr.clamp(scroll=True)
    assert (scr.sel, scr.scroll) == (4, 4)
    scr.items = []
    scr.clamp()
    assert scr.sel == 1                                   # max(0, base - 1): nothing below the tiles


def test_credits_pages_like_a_list_beside_its_panel_and_a_tap_only_selects(app, rb, monkeypatch):
    """Credits: 9 rows beside the column, paging like the other lists; a tap selects and never opens."""
    monkeypatch.setattr(rb.about, "CREDITS", [("Name %02d" % i, "what", "MIT", "https://x/%d" % i,
                                               "" if i % 2 else "a note") for i in range(29)])
    scr = rb.CreditsScreen(app)
    app.push(scr)
    n, rh, y0 = len(rb.CREDITS), 56, 125
    x, w = _frame(app, scr, rows=True)[0][0], _frame(app, scr, rows=True)[0][2]
    assert (x, w) == (48, 712)                       # toolpage's grid: the list at the margin
    assert _frame(app, scr, rows=True) == [(x, y0 + k * rh, w, rh - 6) for k in range(9)]
    seen = []
    for a in _script(9):
        scr.action(a)
        rects = _frame(app, scr, rows=True)
        seen.append((scr.sel, scr.scroll))
        assert rects == [(x, y0 + k * rh, w, rh - 6) for k in range(min(9, n - scr.scroll))]
    assert seen == TRACE[9]
    opened = []
    monkeypatch.setattr(scr, "action", opened.append)
    pt = (x + 100, y0 + 2 * rh + rh // 2)
    app.tap(pt)
    app.tap(pt)
    assert scr.sel == scr.scroll + 2 and opened == []


def test_audit_moves_only_once_the_check_is_done(app, rb):
    """While the check runs only B does anything (it stops the check)."""
    app.feed = None
    app.push(rb.Screen(app))
    scr = rb.AuditScreen(app)
    app.push(scr)
    for a in ("down", "r1", "ok", "y"):
        scr.action(a)
    assert (scr.sel, scr.scroll) == (0, 0) and app.stack[-1] is scr and not scr.cancel.is_set()
    scr.action("back")
    assert scr.cancel.is_set() and app.stack[-1] is not scr


# -- tiles above a list (Space, Check), Downloads, Collections, game lists ----------------

def _tile_script(rows):
    return (["left", "left", "right", "l1", "r1", "up", "down"] + ["down"] * (rows + 1) + ["r1"] * 3 +
            ["left", "l1"] + ["up"] * 3 + ["l1"] * 4 + ["up", "up", "right", "down", "up"])


def _systems(n):
    return [{"system": "s%02d" % i, "ours": n - i, "other": 1, "media": 0, "total": n - i + 1} for i in range(n)]


def _space(rb, app, n):
    scr = rb.SpaceScreen(app)
    app.push(scr)
    scr.leftovers = []
    scr._loaded(_systems(n))
    return scr


def _check(rb, app, n, monkeypatch):
    found = _findings(n)
    monkeypatch.setattr(rb.rommlib, "load_audit", lambda: {"findings": found, "stats": {"checked": n},
                                                           "time": 0, "deep": False})
    scr = rb.CheckScreen(app)
    app.push(scr)
    return scr


# name: (tiles, ROWS, first row's y, ROW_H, gap)
TILED = {"SpaceScreen": (2, 6, 326, 54, 4)}

# (sel, scroll) after each step of _tile_script, on 3 * ROWS + 2 rows
TRACE_TILED = {
    "SpaceScreen": [(1, 0), (0, 0), (1, 0), (1, 0), (1, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0),
                    (7, 0), (8, 1), (9, 2), (15, 8), (21, 14), (21, 14), (15, 13), (9, 7), (8, 6),
                    (7, 5), (6, 4), (2, 0), (2, 0), (2, 0), (2, 0), (0, 0), (0, 0), (1, 0), (2, 0), (0, 0)],
    "CheckScreen": [(0, 0), (0, 0), (1, 0), (1, 0), (1, 0), (1, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 0),
                    (8, 0), (9, 0), (10, 1), (11, 2), (18, 9), (25, 16), (25, 16), (18, 15), (11, 8),
                    (10, 7), (9, 6), (8, 5), (3, 0), (3, 0), (3, 0), (3, 0), (0, 0), (0, 0), (1, 0),
                    (3, 0), (0, 0)],
}


@pytest.mark.parametrize("name", sorted(TILED))
def test_tiles_then_rows_move_page_and_scroll(app, rb, name, monkeypatch):
    """Left/right among the tiles (Space's two swap, Check's three stop at the
    ends), down into the rows, up from the first row to tile 0, L/R (and
    left/right in the rows) page only in the rows; rows tap at i + tiles,
    the first tap selecting."""
    tiles, rows, y0, rh, gap = TILED[name]
    n = 3 * rows + 2
    scr = _space(rb, app, n) if name == "SpaceScreen" else _check(rb, app, n, monkeypatch)
    rects = _frame(app, scr)
    assert rects[tiles:] == [(48, y0 + k * rh, rb.W - 96, rh - gap) for k in range(rows)]
    seen = []
    for a in _tile_script(rows):
        scr.action(a)
        rects = _frame(app, scr)
        seen.append((scr.sel, scr.scroll))
        assert 0 <= scr.sel <= tiles + n - 1
        if scr.sel >= tiles:
            assert scr.scroll <= scr.sel - tiles < scr.scroll + rows
        vis = min(rows, n - scr.scroll)
        assert rects[tiles:] == [(48, y0 + k * rh, rb.W - 96, rh - gap) for k in range(vis)]
    assert seen == TRACE_TILED[name]
    opened = []
    monkeypatch.setattr(scr, "action", opened.append)
    pt = (rb.W // 2, y0 + 2 * rh + rh // 2)
    app.tap(pt)
    assert scr.sel == tiles + scr.scroll + 2 and opened == []
    app.tap(pt)
    assert opened == ["ok"]
    app.tap((rects[1][0] + 5, rects[1][1] + 5))
    assert scr.sel == 1 and opened == ["ok", "ok"]          # a tile opens at once


@pytest.mark.parametrize("name", sorted(TILED))
def test_tiles_reload_and_empty_rows(app, rb, name, monkeypatch):
    """A shorter list after a reload: sel onto its last row, or onto the last
    tile when nothing's left; then only the tiles move."""
    tiles, rows = TILED[name][:2]
    if name == "SpaceScreen":
        scr = _space(rb, app, 3 * rows)
        reload = lambda m: scr._loaded(_systems(m))
    else:
        scr = _check(rb, app, 3 * rows, monkeypatch)

        def reload(m):
            found = _findings(m)
            monkeypatch.setattr(rb.rommlib, "load_audit", lambda: {"findings": found, "stats": {}, "time": 0})
            scr.enter()
    for a in ["down"] + ["r1"] * 4:
        scr.action(a)
    _frame(app, scr)
    assert scr.sel == tiles + 3 * rows - 1
    reload(5)
    assert scr.sel == tiles + 4
    reload(0)
    assert scr.sel == tiles - 1
    for a in ("down", "r1", "l1"):
        scr.action(a)
        assert scr.sel == tiles - 1
    scr.action("up")
    assert scr.sel == tiles - 1                              # on a tile: up stays


def _jobs(rb, app, n, paused=0):
    J = rb.rommlib.Job
    out = []
    for i in range(n):
        j = J({"id": i, "name": "Game %02d" % i, "fs_name": "G%02d.gba" % i, "fs_size_bytes": 1 << 20}, "gba")
        j.state = J.PAUSED if i < paused else (J.DONE if i % 3 else J.FAILED)
        out.append(j)
    app.downloader.jobs[:] = out
    return out


def _act_script(rows):
    """_script with Activity's paging: LB RB are its tabs, left/right page."""
    return [{"r1": "right", "l1": "left"}.get(a, a) for a in _script(rows)]


# (sel, scroll) after each step of _act_script(7) on 23 jobs: the same with Pause all on (the tab row says so)
TRACE_DOWNLOADS = [(1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 1), (8, 2), (15, 9), (22, 16), (22, 16),
                   (15, 15), (14, 14), (13, 13), (12, 12), (19, 13), (22, 16), (22, 16), (22, 16), (22, 16),
                   (15, 15), (8, 8), (1, 1), (0, 0), (0, 0), (0, 0)]


@pytest.mark.parametrize("hold", [False, True])
def test_downloads_move_page_and_scroll(app, rb, hold, monkeypatch):
    """Activity's downloads page by 7 (left/right) in List-look rows under the tab row; Pause all
    doesn't move them."""
    n = 23
    jobs = _jobs(rb, app, n, paused=4 if hold else 0)
    app.downloader.hold = hold
    scr = rb.DownloadsScreen(app)
    app.push(scr)
    top = scr.layout()[2]
    want = [tuple(rb.row_rect(top, k, x1=rb.W - rb.M - 12)) for k in range(7)]
    rows = _frame(app, scr)[:7]
    assert rows == want and scr.ROWS == 7
    seen = []
    for a in _act_script(7):
        scr.action(a)
        rects = _frame(app, scr)
        seen.append((scr.sel, scr.scroll))
        assert scr.sel_job is scr.view()[scr.sel]
        assert scr.scroll <= scr.sel < scr.scroll + 7
        assert rects[:min(7, n - scr.scroll)] == want[:min(7, n - scr.scroll)]
    assert seen == TRACE_DOWNLOADS and len(jobs) == n


def test_downloads_tap_selects_the_job_and_the_highlight_follows_it(app, rb, monkeypatch):
    """A tap selects a download (and remembers it: the highlight stays on it
    when the queue reorders); a tap on the selected one opens it."""
    jobs = _jobs(rb, app, 10)
    scr = rb.DownloadsScreen(app)
    app.push(scr)
    _frame(app, scr)
    top = scr.layout()[2]
    pt = rb.row_rect(top, 3).center
    opened = []
    monkeypatch.setattr(scr, "action", opened.append)
    app.tap(pt)
    v = scr.view()
    assert scr.sel == 3 and scr.sel_job is v[3] and opened == []
    v[3].state = rb.rommlib.Job.PAUSED                     # now first in the queue
    _frame(app, scr)
    assert scr.sel == 0 and scr.view()[0] is v[3]
    app.tap(rb.row_rect(top, 0).center)
    assert opened == ["ok"] and len(jobs) == 10


# (sel, scroll, rows asked to be fetched) on a 40-row list: _script(12), left/right paging, then A–Z jumps
def test_game_list_moves_pages_jumps_and_fetches_ahead(app, rb, monkeypatch):
    """A game list in the List look: down a row, left/right a page, L2/R2 to a letter's first game at
    the top (asking for its page and the page a screen ahead after every move); LB/RB switch the
    All / On this box / Not here tabs; a tap selects a row, a second opens it."""
    roms = [{"id": i, "name": "Game %02d" % i, "fs_name": "G%02d.gba" % i, "platform_id": 1, "fs_size_bytes": 1 << 20}
            for i in range(40)]
    app.cfg["game_look"] = "list"
    scr = rb.GameListScreen(app, "Games", static=roms)
    asked = []
    monkeypatch.setattr(scr, "ensure", asked.append)
    app.push(scr)
    grid = rb.gamebrowse.frame()[2]
    rows, pitch = scr.ROWS, rb.theme.T(38) + 5
    assert rows == 7

    def frame():
        return [r for r in _frame(app, scr) if r[0] == grid.left and r[2] == grid.width]
    assert frame() == [(grid.left, grid.top + k * pitch, grid.width, rb.theme.T(38)) for k in range(rows)]
    scr.action("down")
    assert (scr.sel, scr.scroll, asked) == (1, 0, [1 + rows])
    scr.action("right")
    frame()
    assert scr.sel == 1 + rows and scr.scroll <= scr.sel < scr.scroll + rows
    scr.action("left")
    assert scr.sel == 1
    scr.starts = [(0, "G"), (14, "H"), (31, "K")]
    monkeypatch.setattr(scr, "rail_starts", lambda: scr.starts)
    asked.clear()
    scr.action("r2")
    assert scr.sel == 14 and scr.scroll == 14 and asked == [14, 14 + rows]
    frame()
    assert scr.scroll == 14                                    # the letter at the top
    scr.action("l2")
    assert scr.sel == 0
    scr.action("r1")
    assert scr.box_filter == "here"
    scr.action("l1")
    assert scr.box_filter == "all"
    opened = []
    rects = frame()
    monkeypatch.setattr(scr, "action", opened.append)
    pt = rects[2][0] + 300, rects[2][1] + 10
    app.tap(pt)
    assert scr.sel == scr.scroll + 2 and opened == []
    app.tap(pt)
    assert opened == ["ok"]


def test_game_list_covers_move_a_cover_and_a_row(app, rb, monkeypatch):
    """The Covers look: left/right a cover, up/down a row of ten, a short last row is reached from
    the one above; the look is switched in X Actions and kept in Settings."""
    roms = [{"id": i, "name": "Game %02d" % i, "fs_name": "G%02d.gba" % i, "platform_id": 1, "fs_size_bytes": 1 << 20}
            for i in range(25)]
    app.cfg["game_look"] = "list"
    scr = rb.GameListScreen(app, "Games", static=roms)
    app.push(scr)
    scr.action("x")
    view = next(e for e in app.modal.entries if e and e[0] == "View")
    assert view[3] == "List"
    view[2]()                                                        # List, Compact, Covers
    assert app.cfg["game_look"] == "compact" and scr.ROWS >= 10
    view[2]()
    app.modal = None
    assert app.cfg["game_look"] == "covers" and scr.ROWS == 20
    _frame(app, scr)
    for a, want in (("right", 1), ("down", 11), ("down", 21), ("down", 21), ("up", 11), ("left", 10)):
        scr.action(a)
        assert scr.sel == want, a
    scr.sel = 15
    scr.action("down")
    assert scr.sel == 24                                       # onto the short last row
    _frame(app, scr)
    assert scr.scroll == 10                                    # a row of ten at a time



# -- one way to pick several rows, A-Z / system jumps and paging on every list ----------------

def _picking(rb, app, name, n, monkeypatch):
    """A list that can pick rows, with n of them."""
    if name == "DownloadsScreen":
        _jobs(rb, app, n, paused=n)
        return rb.DownloadsScreen(app)
    if name == "GameListScreen":
        app.platform_by_id = {1: {"_system": "gba", "id": 1, "name": "GBA"}}
        roms = [{"id": i, "name": "Game %02d" % i, "fs_name": "G%02d.gba" % i, "platform_id": 1,
                 "fs_size_bytes": 1 << 20} for i in range(n)]
        return rb.GameListScreen(app, "Games", static=roms)
    if name == "AuditScreen":
        app.feed = ([dict(f, rom={"id": k, "name": "G%02d" % k}, severity="damaged" if k % 2 else "differs")
                     for k, f in enumerate(_findings(n))], {"checked": n})
        return rb.AuditScreen(app)
    return _make(rb, app, name, n, monkeypatch)[0]


PICKING = ["AuditScreen", "CompressSystemScreen", "DownloadsScreen", "GameListScreen", "InstalledScreen",
           "LeftoversScreen", "UnseenScreen"]
# what the first entry of the X menu says with two rows picked
PICKED_FIRST = {"AuditScreen": "Download 2 again", "CompressSystemScreen": "Compress 2 picked",
                "DownloadsScreen": "Resume 2", "GameListScreen": "Download 2 picked",
                "InstalledScreen": "Delete 2 picked", "LeftoversScreen": "Delete 2 picked",
                "UnseenScreen": "Unpack 2 archives"}


@pytest.mark.parametrize("name", PICKING)
def test_every_list_picks_several_the_same_way(app, rb, name, monkeypatch):
    """X opens the list's menu, whose "Pick several" starts picking; then A
    picks and moves on, X's menu starts with what to do with the picks, B
    stops picking (the picks stay ticked) and a second B goes back."""
    monkeypatch.setattr(rb.AuditScreen, "ours", lambda self, f: True)       # findings in the app's downloads
    app.push(rb.Screen(app))
    scr = _picking(rb, app, name, 12, monkeypatch)
    app.push(scr)
    _frame(app, scr)
    assert ("X", "Actions") in scr.hints() and not scr.picking
    scr.action("x")
    labels = [e[0] for e in app.modal.entries if e]
    k = next(i for i, e in enumerate(app.modal.entries) if e and e[0].startswith("Pick several"))
    app.modal.sel = k
    app.modal.action("ok")
    assert app.modal is None and scr.picking
    h = scr.hints()
    assert h[:2] == [("A", "Pick"), ("X", "Actions")] and h[-1] == ("B", "Stop picking")
    scr.action("ok")
    scr.action("ok")
    assert scr.pick_count() == 2 and scr.sel == 2 and scr.hints()[1] == ("X", "Act on 2")
    _frame(app, scr)                                      # tick boxes drawn
    scr.action("x")
    assert app.modal.title.startswith("2 picked") or name == "GameListScreen"
    first = next(e for e in app.modal.entries if e and e[0] == PICKED_FIRST[name])
    assert first[2]                                       # (a delete: last, set apart)
    assert "Stop picking" in [e[0] for e in app.modal.entries if e]
    app.modal = None
    scr.action("back")
    assert not scr.picking and scr.pick_count() == 2 and app.stack[-1] is scr
    scr.action("back")
    assert app.stack[-1] is not scr
    assert "Pick several" in " ".join(labels)


@pytest.mark.parametrize("name", PICKING)
def test_a_tap_picks_while_picking(app, rb, name, monkeypatch):
    monkeypatch.setattr(rb.AuditScreen, "ours", lambda self, f: True)       # findings in the app's downloads
    scr = _picking(rb, app, name, 12, monkeypatch)
    app.push(scr)
    scr.picking = True
    _frame(app, scr)
    rect = app.targets[0][0]                              # the first row (drawn before a list's tab row)
    app.tap(rect.center)
    assert scr.pick_count() == 1 and scr.sel == scr.base
    app.tap(rect.center)
    assert scr.pick_count() == 0


@pytest.mark.parametrize("name, entry, title", [
    ("InstalledScreen", -1, "Delete 2 games?"), ("LeftoversScreen", -1, "Delete 2 leftovers?"),
    ("UnseenScreen", 1, "Delete 2 files?"), ("DownloadsScreen", 1, "Cancel 2 downloads?")])
def test_deleting_or_cancelling_picks_asks_first(app, rb, name, entry, title, monkeypatch):
    scr = _picking(rb, app, name, 6, monkeypatch)
    app.push(scr)
    scr.picking = True
    scr.action("ok")
    scr.action("ok")
    scr.action("x")
    app.modal.sel = entry if entry >= 0 else next(i for i, e in enumerate(app.modal.entries)
                                                  if e and e[0] == "Delete 2 picked")      # (a delete: set apart, last)
    app.modal.action("ok")
    assert isinstance(app.modal, rb.Confirm) and app.modal.danger and app.modal.title == title


def test_free_up_space_is_always_picking(app, rb, monkeypatch):
    """Free up space only picks: A picks from the start, B goes back, a tap
    picks; X deletes the picks after a confirm, or picks enough to free N GB."""
    app.push(rb.Screen(app))
    scr = _make(rb, app, "FreeUpScreen", 12, monkeypatch)[0]
    app.push(scr)
    assert scr.hints()[:3] == [("A", "Pick"), ("X", "Actions"), ("Y", "Least played first")]
    scr.action("ok")
    assert scr.pick_count() == 1 and scr.sel == 1
    scr.action("x")
    assert app.modal.entries[-1][0] == "Delete 1 picked"                # (a delete: last, set apart)
    assert "Pick several games" not in [e[0] for e in app.modal.entries if e]
    app.modal.sel = len(app.modal.entries) - 1
    app.modal.action("ok")
    assert isinstance(app.modal, rb.Confirm) and app.modal.danger
    app.modal = None
    scr.action("x")
    app.modal.sel = next(i for i, e in enumerate(app.modal.entries) if e and e[0].startswith("Pick enough"))
    app.modal.action("ok")                                # pick enough to free 10 GB: all 12 (78 MB)
    assert scr.pick_count() == 12
    scr.action("back")
    assert app.stack[-1] is not scr


def test_check_findings_amber_ones_download_again_together(app, rb, monkeypatch):
    """Picked findings download again together, the amber "differs" ones too;
    a finding RomM hasn't got can't be picked."""
    monkeypatch.setattr(rb.AuditScreen, "ours", lambda self, f: True)       # findings in the app's downloads
    found = [dict(f, rom={"id": k, "name": "G%02d" % k}, severity="damaged" if k == 0 else "differs")
             for k, f in enumerate(_findings(3))]
    found.append(dict(_findings(4)[3], severity="differs"))           # rom None
    monkeypatch.setattr(rb.rommlib, "load_audit", lambda: {"findings": found, "stats": {}, "time": 0})
    scr = rb.CheckScreen(app)
    app.push(scr)
    queued = []
    monkeypatch.setattr(app.downloader, "enqueue", lambda rom, system, **kw: queued.append(rom["id"]))
    scr.picking = True
    scr.sel = scr.base
    for _ in range(4):
        scr.action("ok")
    assert scr.pick_count() == 3 and "can't download it again" in app.toasts[-1][0]
    scr.action("x")
    assert app.modal.entries[0][:2] == ("Download 3 again", "1 damaged, 2 differ from RomM")
    app.modal.action("ok")
    app.modal.action("left")                    # (it opens on Keep: move to the action)
    app.modal.action("ok")
    assert sorted(queued) == [0, 1, 2] and scr.picks == {} and not scr.picking


def test_downloads_menu_pauses_all_and_picks_cancel_several(app, rb, monkeypatch):
    jobs = _jobs(rb, app, 5, paused=3)
    scr = rb.DownloadsScreen(app)
    app.push(scr)
    scr.action("x")
    assert app.modal.entries[0][0] == "Pause all"
    app.modal.action("ok")
    assert app.downloader.hold
    scr.picking = True
    scr.action("ok")
    scr.action("ok")
    scr.action("x")
    labels = [e[0] for e in app.modal.entries if e]
    assert labels[:2] == ["Resume 2", "Cancel 2"]
    app.modal.sel = 1
    app.modal.action("ok")
    app.modal.action("left")                    # (it opens on Keep: move to the action)
    app.modal.action("ok")
    J = rb.rommlib.Job
    assert [j.state for j in jobs[:3]] == [J.CANCELLED, J.CANCELLED, J.PAUSED] and not scr.picking


@pytest.mark.parametrize("name, label", [("FreeUpScreen", "A–Z"), ("InstalledScreen", "A–Z"),
                                         ("LeftoversScreen", "System"), ("UnseenScreen", "System"),
                                         ("BiosScreen", "A–Z"), ("CompressSystemScreen", "A–Z")])
def test_letter_or_system_jumps(app, rb, name, label, monkeypatch):
    """L2/R2 on every list in name (or system) order; the jump puts the run
    at the top of the list. Free up space and Games from RomM jump only
    when sorted by name, and say so."""
    scr = _make(rb, app, name, 30, monkeypatch)[0]
    app.push(scr)
    rows = scr.listed()
    for k, r in enumerate(rows):                          # three runs of ten: A…, B…, C…
        ch = "ABC"[k // 10]
        if name in ("LeftoversScreen", "UnseenScreen"):
            sy = "s" + ch
            r["path"] = "%s/%s/f%02d" % (rb.rommlib.ROMS_ROOT, sy, k)
            r["system"] = sy
        elif name == "CompressSystemScreen":
            r["name"] = ch + r["name"]
        else:
            r["name"] = ch + "%02d" % k
    if name in ("FreeUpScreen", "InstalledScreen"):
        scr.action("r2")
        assert scr.sel == 0 and "sorted by name" in app.toasts[-1][0]
        assert ("L2 R2", label) not in scr.hints()
        while scr.sort != "name":
            scr.action("y")
    scr.__dict__.pop("_starts", None)                     # names changed in place
    rows = scr.listed()
    first = {k: rows[k] for k in (0, 10, 20)}
    assert ("L2 R2", label) in scr.hints()
    scr.action("r2")
    assert scr.listed()[scr.sel] is first[10] and scr.scroll == 10 and scr.bubble
    scr.action("r2")
    assert scr.listed()[scr.sel] is first[20] and scr.scroll == min(20, 30 - scr.ROWS)
    scr.action("down")
    scr.action("l2")                                      # back to the start of its own run first
    assert scr.listed()[scr.sel] is first[20]
    scr.action("l2")
    assert scr.listed()[scr.sel] is first[10]


def test_page_hints_and_left_right_on_every_list(app, rb, monkeypatch):
    """The bar never hints paging on LB/RB (they are tabs everywhere else; they still page a
    long list); left/right page too."""
    for name in sorted(GEOMETRY):
        rows = GEOMETRY[name][0]
        scr, _ = _make(rb, app, name, 2 * rows + 1, monkeypatch)
        assert not [h for h in scr.hints() if h[0] in ("L", "R", "L R")], name
        scr.action("r1")
        assert scr.sel >= rows, name
        scr.sel = 0
        scr.action("right")
        assert scr.sel == rows, name
        scr.action("left")
        assert scr.sel == 0, name


def test_games_from_romm_sorts_and_offers_the_game_list_menu(app, rb, monkeypatch):
    """Games from RomM: Y sorts (biggest, name, newest); A opens the game's page once RomM's
    record is here (else a menu with Delete only); the side column shows RomM's record and a tap
    on it opens the game list's menu, plus More like this."""
    app.platform_by_id = {1: {"_system": "gba", "id": 1, "name": "GBA"}}
    recs = {}
    monkeypatch.setattr(app, "detail", lambda rom: recs.get(rom["id"]))
    items = [{"id": i, "name": "Game %s" % c, "system": "gba", "when": "2026-01-%02d" % (10 - i), "size": s}
             for i, (c, s) in enumerate([("B", 5), ("C", 9), ("A", 1)])]
    app.feed = items
    scr = rb.InstalledScreen(app)
    app.push(scr)
    assert [i["name"] for i in scr.items] == ["Game C", "Game B", "Game A"]
    scr.action("y")
    assert [i["name"] for i in scr.items] == ["Game A", "Game B", "Game C"]
    scr.action("y")
    assert [i["id"] for i in scr.items] == [0, 1, 2] and ("Y", "Newest first") in scr.hints()
    scr.action("ok")                                      # RomM's record not here yet: delete only
    m = app.modal
    assert [(e[0], bool(e[2])) for e in m.entries if e] == [("More like this", False), ("Delete from this box", True),
                                                             ("Download again", False)]
    assert m.entries[3][1] == "Looking it up in RomM…"
    app.modal = None
    _frame(app, scr)
    recs[0] = {"id": 0, "name": "Game B", "fs_name": "Game B.gba", "platform_id": 1, "fs_size_bytes": 5}
    rects = _frame(app, scr)
    assert (800, 81, 432, 581) in rects                   # the side column with RomM's record (the tool screens')
    tap = next(fn for r, fn in app.targets if tuple(r) == (800, 81, 432, 581))
    tap()                                                 # tapped: the game's menu at once
    assert isinstance(app.modal, rb.ManageMenu)
    assert [e and e[0] for e in app.modal.entries] == ["Play now", "More like this", "Download again", None,
                                                       "Delete from this box"]
    app.modal = None
    scr.action("ok")                                      # A: the game's page, deletes reload this list
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom is recs[0] and page.then == scr.load


def test_a_check_row_whose_line_needs_two_lines_grows(app, rb, monkeypatch):
    """Check games: the door's (or the notes') line takes two lines in a taller row when it's too
    long for one, the rows under it moving down; never when that would push the last past the foot."""
    import pygame
    scr, _ = _make(rb, app, "AuditScreen", 4, monkeypatch)
    app.push(scr)
    lst = pygame.Rect(48, 81, 712, 581)
    rows = [r for _i, r, _on in rb.tall_rows(scr, lst, lambda i: 20 if i == 1 else 0)]
    assert rows[1].height == rows[0].height + 20 and rows[2].top == rows[1].bottom + 6
    rows = [r for _i, r, _on in rb.tall_rows(scr, lst, lambda i: 999)]
    assert len({r.height for r in rows}) == 1


def test_two_line_extra_only_for_a_line_that_takes_two(app, rb):
    f = app.fonts
    assert rb.two_line_extra(f, 56, 600, "Short") == 0
    two = "Archives a system doesn't take, games in the wrong folder, and more words to wrap it"
    w = int(rb.measure(f.small, two) * 0.7)
    assert rb.two_line_extra(f, 56, w, two) > 0
    assert rb.two_line_extra(f, 56, w // 3, two) == 0              # three lines' worth: it slides


def test_a_bulk_options_line_takes_two_lines_when_long(app, rb):
    m = rb.BulkDownload(app, "Download this whole list?", roms=[], whole=False)
    assert m.opt_lines("Short") == ["Short"] and m.opt_h("Short") == 60
    long_ = "Pick games on this box to delete, then it goes on from here with the rest of the list " * 3
    assert len(m.opt_lines(long_)) == 1                   # three lines' worth: one line that slides
    two = "Pick games on this box to delete; then it goes on from here with the rest of what you picked"
    assert len(m.opt_lines(two)) == 2 and m.opt_h(two) > 60
