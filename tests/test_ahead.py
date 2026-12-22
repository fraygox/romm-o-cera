"""The artwork a next press shows is fetched before it (rbui/ahead.py), and never in the way of what's on screen."""
import threading
import time

import pytest

import rommlib
from rbui import ahead
from test_smooth import app, until  # noqa: F401  (a fixture)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(ahead, "REST", 0.02)


def frames(app, sig, make, ok=lambda: False, seconds=1.0):
    """The screen drawn again and again till ok()."""
    return until(lambda: app.ahead.want(sig, make) or ok(), seconds)


def test_fetched_once_the_focus_rests_one_at_a_time_the_likeliest_first(app, quick):
    app.live, got, going, most = True, [], [0], [0]

    def fetch(k):
        going[0] += 1
        most[0] = max(most[0], going[0])
        time.sleep(0.01)
        got.append(k)
        going[0] -= 1
    made = []

    def make(n):
        made.append(n)
        return [("%s%d" % (n, i), lambda i=i: fetch("%s%d" % (n, i))) for i in range(4)]
    for sig in "abc":                                       # moving on: nothing for the ones passed
        for _ in range(3):
            app.ahead.want(sig, lambda sig=sig: make(sig))
    assert frames(app, "c", lambda: make("c"), lambda: len(got) == 4)
    assert got == ["c0", "c1", "c2", "c3"] and most[0] == 1 and made == ["c"]
    assert frames(app, "d", lambda: make("c"), lambda: len(made) == 2) and not frames(app, "d", None, lambda: len(got) > 4, 0.1)


def test_it_waits_while_the_screen_waits_for_a_picture(app, quick, monkeypatch):
    app.live, got, waiting = True, [], [1]
    monkeypatch.setattr(app.cover_loader, "pending", lambda: waiting[0])
    make = lambda: [(i, lambda i=i: (got.append(i), waiting.__setitem__(0, 1))) for i in range(3)]      # noqa: E731
    assert not frames(app, "a", make, lambda: got, 0.15)
    waiting[0] = 0
    assert frames(app, "a", make, lambda: got == [0])       # (one is wanted on screen again by then)
    assert not frames(app, "a", make, lambda: len(got) > 1, 0.15)
    waiting[0] = 0
    assert frames(app, "a", make, lambda: got == [0, 1])


def test_a_new_focus_drops_what_was_wished_for(app, quick):
    app.live, got, go = True, [], threading.Event()
    slow = lambda: [(i, lambda i=i: (go.wait(5), got.append(i))) for i in range(10)]                     # noqa: E731
    assert frames(app, "a", slow, lambda: app.ahead.now == 0)
    app.ahead.want("b", lambda: [])
    go.set()
    assert not until(lambda: len(got) > 1, 0.1) and got == [0]


def test_what_is_asked_for_while_it_is_fetched_is_fetched_once(app, quick, monkeypatch):
    app.live, n, go = True, [0], threading.Event()

    def fetch():
        n[0] += 1
        go.wait(5)
        return None
    cached = lambda: None if n[0] else fetch()              # noqa: E731  (fetch_asset: there already)
    assert frames(app, "a", lambda: [(7, fetch)], lambda: app.ahead.now == 7)
    app.art(7, cached, lambda im: im)
    time.sleep(0.05)
    assert n[0] == 1 and app.cover_loader.pending() == 1
    go.set()
    assert until(lambda: app.cover_loader.pending() == 0) and n[0] == 1


def test_when_romm_is_away_it_stops_for_a_while(app, quick):
    app.live, n = True, [0]

    def bad():
        n[0] += 1
        raise rommlib.CoverError("cover: HTTP 502")
    assert frames(app, "a", lambda: [(i, bad) for i in range(5)], lambda: n[0])
    assert not frames(app, "b", lambda: [(i, bad) for i in range(5)], lambda: n[0] > 1, 0.15)
    app.ahead.forget()                                      # connected again
    assert frames(app, "b", lambda: [(i, bad) for i in range(5)], lambda: n[0] == 2)


def test_another_servers_failure_never_stops_this_one(app, quick):
    app.live, go, got = True, threading.Event(), []

    def bad():
        go.wait(5)
        raise rommlib.CoverError("cover: ConnectTimeout")
    assert frames(app, "a", lambda: [(1, bad)], lambda: app.ahead.now == 1)
    app.ahead.forget()                                      # reconnected, to another
    app.ahead.want("b", lambda: [(i, lambda i=i: got.append(i)) for i in range(3)])
    assert until(lambda: app.ahead.want("b", None) or app.ahead.todo)
    go.set()
    assert until(lambda: got == [0, 1, 2]) and app.ahead.until == 0.0


def test_one_the_focus_left_is_never_fetched_after_all(app, quick, monkeypatch):
    app.live, got, waiting = True, [], [0]
    monkeypatch.setattr(app.cover_loader, "pending", lambda: waiting[0])
    first = lambda: (got.append("a0"), waiting.__setitem__(0, 1))      # noqa: E731  (the screen wants one by the second)
    assert frames(app, "a", lambda: [("a0", first), ("a1", lambda: got.append("a1"))], lambda: got == ["a0"])
    app.ahead.want("b", lambda: [("b0", lambda: got.append("b0"))])
    waiting[0] = 0
    assert frames(app, "b", None, lambda: "b0" in got) and got == ["a0", "b0"]


def test_pictures_on_screen_never_leave_memory_and_the_ones_scrolled_away_do(app, monkeypatch):
    """A 4K wall of covers on a box with little memory takes more than their budget: dropped while they're
    drawn, they were loaded again and again."""
    import pygame
    from rbui import draw
    app.live, loads = True, []
    monkeypatch.setattr(draw, "COVER_BUDGET", 3 * 100 * 100 * 4)
    monkeypatch.setattr(app, "ON_SCREEN", 0.1)
    img = pygame.Surface((100, 100), pygame.SRCALPHA)
    path = rommlib.DATA_DIR + "/c.png"
    pygame.image.save(img, path)

    def drawn(keys):
        got = [app.art(k, lambda k=k: loads.append(k) or path, lambda im: im) for k in keys]
        with app.lock:
            fns, app.events_from_threads = app.events_from_threads, []
        for fn in fns:
            fn()
        return all(got)
    assert until(lambda: drawn(range(8)))
    n = len(loads)
    for _ in range(30):
        assert drawn(range(8))
        time.sleep(0.005)
    assert len(loads) == n == 8
    time.sleep(0.12)
    assert until(lambda: drawn(range(20, 22)))                  # scrolled on: back under the budget
    assert set(app.covers) >= {20, 21} and app.cover_bytes <= draw.COVER_BUDGET


def test_a_picture_kept_from_one_romm_is_never_shown_for_anothers(isolated, monkeypatch):
    """Two servers with the same ids and paths: each picture is kept under its server's name."""
    names = []
    rom = {"id": 3, "merged_screenshots": ["/assets/romm/resources/roms/1/3/screenshots/0.jpg"]}
    coll = {"id": 1, "path_covers_small": ["/assets/romm/resources/c.png"]}
    for base in ("http://127.0.0.1:1", "http://127.0.0.1:2"):
        api = rommlib.Api(base, "t")
        monkeypatch.setattr(api, "fetch_asset", lambda path, key, cap=None: names.append(key))
        api.fetch_screenshot(rom, 0)
        api.fetch_collection_cover(coll, 0)
    assert len(names) == len(set(names)) == 4


def test_the_games_next_to_the_focus():
    rows = [{"id": i} for i in range(100)]
    ids = lambda got: [(r["id"], big) for r, big in got]    # noqa: E731
    assert ids(ahead.beside(rows, 0, range(0, 7)))[:3] == [(1, True), (2, True), (3, True)]
    got = ids(ahead.beside(rows, 10, range(10, 20), 10, True))
    assert got[:4] == [(20, True), (11, True), (9, True), (0, True)]
    assert [i for i, big in got if not big] == list(range(20, 40)) + list(range(0, 10))
    rows[11] = None                                         # (its page isn't in yet)
    assert 11 not in [i for i, _b in ids(ahead.beside(rows, 10, range(10, 20), 10, True))]
    assert ahead.beside(rows[:1], 0, range(0, 1), 10, True) == []


def test_a_list_and_home_ask_for_their_neighbours(app, rb, quick, monkeypatch):
    """What's fetched is what a press then draws: the same key, so nothing is fetched twice."""
    app.live, app.loaded, app.status = True, True, "Online"
    games = [{"id": i, "name": "G%d" % i, "fs_name": "G%d.nes" % i, "platform_id": 1, "path_cover_small": "/assets/c%d.png" % i,
              "merged_screenshots": ["/assets/s%d.png" % i] if i % 2 else []} for i in range(1, 41)]
    asked = []
    monkeypatch.setattr(app.api, "fetch_cover", lambda r, large=False: asked.append(r["id"]))
    monkeypatch.setattr(app.api, "fetch_screenshot", lambda r, i: asked.append(("shot", r["id"], i)))
    monkeypatch.setattr(app, "bg", lambda *a, **k: None)
    scr = rb.GameListScreen(app, "Games", static=games)
    app.push(scr)
    assert until(lambda: app.draw() or {("shot", 3, 0), ("shot", 5, 0), 14} <= set(app.ahead.had))      # (rows 1-7 are drawn)
    assert len(asked) == len(set(asked)), "fetched twice"
    was = list(asked)
    scr.action("down")
    scr.action("down")
    assert until(lambda: app.draw() or ("shot", 3, 0) in app.covers)
    assert was.index(("shot", 3, 0)) < was.index(14)         # (the next game's picture before the next page's covers)
    home = rb.HomeScreen(app)
    home.recent = games
    app.ahead.forget()
    app.stack[:] = [home]
    home.tab = "new"
    assert until(lambda: app.draw() or ("shot", 5, 0) in app.ahead.had)
