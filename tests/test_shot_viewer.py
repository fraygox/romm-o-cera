"""A game's screenshots full screen: opened from the page's Actions (only with screenshots) or a
second tap on the thumbnail shown, at the one shown; left/right step round (and only they do);
B goes back with the one on screen shown on the page; one RomM doesn't have is skipped; the hint
strip fades after a few seconds and comes back on any press; one big picture is held at a time,
counted in the covers' budget and let go when the viewer closes; no app bar, no hint bar."""
import pytest

import rommlib


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    monkeypatch.setattr(rb.draw, "_SCROLLS", {})
    a = rb.App(None, headless=True)
    a.platforms = [{"id": 7, "name": "PlayStation", "_system": "psx"}]
    a.platform_by_id = {7: a.platforms[0]}
    a.bg = lambda fn, done=None, err=None: done(fn()) if done else fn()
    a.api.me = lambda max_age=300: {"id": 1}
    return a


class Loader:
    """The cover loader, run by hand: loads[k] = (key, load, done, failed, dropped, wanted)."""
    def __init__(self):
        self.loads = []

    def drawn(self, key):
        pass

    def want(self, key, load, done, failed, dropped, wanted):
        self.loads.append((key, load, done, failed, dropped, wanted))

    def pending(self):
        return 0


def _rom(n=4, i=1):
    return {"id": i, "name": "Lorem %d" % i, "platform_id": 7, "fs_name": "Lorem.zip", "fs_name_no_ext": "Lorem",
            "fs_extension": "zip", "fs_size_bytes": 1 << 20,
            "merged_screenshots": ["/assets/romm/resources/roms/7/%d/screenshots/%d.png" % (i, k) for k in range(n)]}


def _page(rb, app, n=4, small=(256, 240)):
    """A game page with n screenshots, their small copies already in the store."""
    import pygame
    rom = _rom(n)
    app.details[rom["id"]] = rom
    app.cover_loader = Loader()
    for k in range(n):
        app.covers[("shot", rom["id"], k)] = pygame.Surface(small)
        app.cover_order.append(("shot", rom["id"], k))
    page = rb.GameScreen(app, rom)
    app.push(page)
    return page


def _viewer(rb, app, page):
    page.view_shots()
    v = app.stack[-1]
    assert isinstance(v, rb.ScreenshotViewer)
    return v


def test_the_actions_row_is_there_only_with_screenshots_and_opens_at_the_one_shown(rb, app):
    page = _page(rb, app, n=3)
    page.shown = 1
    page.action("x")
    labels = [e and e[0] for e in app.modal.entries]
    assert labels[:2] == ["More like this", "View screenshots"]
    row = app.modal.entries[1]
    assert row[1] == "3 screenshots, full screen"
    app.modal = None
    row[2]()
    v = app.stack[-1]
    assert isinstance(v, rb.ScreenshotViewer) and v.pos == 1
    app.pop()
    bare = rb.GameScreen(app, dict(_rom(0), id=2))
    app.details[2] = bare.rom
    app.push(bare)
    bare.action("x")
    assert "View screenshots" not in [e and e[0] for e in app.modal.entries]
    assert "View screenshot" not in [e and e[0] for e in app.modal.entries]


def test_one_screenshot_reads_singular(rb, app):
    page = _page(rb, app, n=1)
    page.action("x")
    row = app.modal.entries[1]
    assert row[:2] == ("View screenshot", "1 screenshot, full screen")


def test_a_second_tap_on_the_thumbnail_shown_opens_it(rb, app):
    page = _page(rb, app, n=3)
    page.tab = "shots"
    app.targets = []
    page.draw(app.canvas)
    thumbs = dict(page.thumbs)
    app.tap(thumbs[2].center)                       # first tap: shown in the art
    assert page.shown == 2 and app.stack[-1] is page
    app.targets = []
    page.draw(app.canvas)
    app.tap(dict(page.thumbs)[2].center)            # again: full screen, at it
    v = app.stack[-1]
    assert isinstance(v, rb.ScreenshotViewer) and v.pos == 2
    assert page.hints()[0][0] == "A"                # (A on the page is still its verb)


def test_left_right_wrap_and_nothing_else_steps(rb, app):
    page = _page(rb, app, n=3)
    v = _viewer(rb, app, page)
    assert v.pos == 0
    v.action("left")
    assert v.pos == 2
    v.action("right")
    assert v.pos == 0
    for a in ("ok", "l1", "r1", "y", "x", "up", "down"):
        v.action(a)
        assert v.pos == 0 and app.stack[-1] is v
    assert v.hints() == [("LEFT RIGHT", "Previous / next"), ("B", "Back")]


def test_b_goes_back_with_the_one_on_screen_shown(rb, app):
    page = _page(rb, app, n=4)
    v = _viewer(rb, app, page)
    v.action("right")
    v.action("right")
    v.action("back")
    assert app.stack[-1] is page and page.shown == 2


def test_taps_step_on_the_sides_and_toggle_the_hints_in_the_middle(rb, app):
    page = _page(rb, app, n=3)
    v = _viewer(rb, app, page)
    app.targets = []
    v.draw(app.canvas)
    W, H = rb.theme.W, rb.theme.H
    app.tap((W - 20, H / 2))
    assert v.pos == 1
    app.targets = []
    v.draw(app.canvas)
    app.tap((20, H / 2))
    assert v.pos == 0
    assert v.hint_alpha() == 1
    app.targets = []
    v.draw(app.canvas)
    app.tap((W / 2, H / 2))
    assert v.hint_alpha() == 0 and v.pos == 0
    app.tap((W / 2, H / 2))
    assert v.hint_alpha() == 1


def test_a_screenshot_romm_does_not_have_is_skipped(rb, app):
    page = _page(rb, app, n=4)
    app.covers[("shot", 1, 1)] = None               # RomM had no file for it
    v = _viewer(rb, app, page)
    v.action("right")
    assert v.pos == 2
    v.action("left")
    assert v.pos == 0
    v.pos, v.dir = 1, 1                             # on it when it turned out missing: on to the next
    v.draw(app.canvas)
    assert v.pos == 2
    v.action("back")
    assert page.shown == 1                          # (the page's list leaves it out: 0, 2, 3)


def test_the_hint_strip_fades_after_its_delay_and_comes_back_on_a_press(rb, app, monkeypatch):
    page = _page(rb, app, n=3)
    clock = [1000.0]
    monkeypatch.setattr(rb.ScreenshotViewer, "now", staticmethod(lambda: clock[0]))
    v = _viewer(rb, app, page)
    v.draw(app.canvas)
    assert v.strip_alpha == 1
    clock[0] += rb.viewer.HINTS_FOR + rb.viewer.FADE / 2
    v.draw(app.canvas)
    assert 0 < v.strip_alpha < 1
    clock[0] += rb.viewer.FADE
    v.draw(app.canvas)
    assert v.strip_alpha == 0
    v.action("up")                                  # any press brings it back
    v.draw(app.canvas)
    assert v.strip_alpha == 1
    v.action("ok")                                  # A: off on purpose
    v.draw(app.canvas)
    assert v.strip_alpha == 0


def test_the_strip_goes_through_the_glyph_helper(rb, app, monkeypatch):
    page = _page(rb, app, n=3)
    v = _viewer(rb, app, page)
    seen = []
    real = rb.viewer.button_glyph
    monkeypatch.setattr(rb.viewer, "button_glyph", lambda c, f, lab, x, y: seen.append(lab) or real(c, f, lab, x, y))
    v.draw(app.canvas)
    assert seen == ["LEFT RIGHT", "B"]
    one = _page(rb, app, n=1)
    seen[:] = []
    _viewer(rb, app, one).draw(app.canvas)
    assert seen == ["B"]                            # one screenshot: nothing to step to


def test_one_big_picture_held_counted_and_let_go_on_close(rb, app, monkeypatch):
    import pygame
    page = _page(rb, app, n=3)
    v = _viewer(rb, app, page)
    v.draw(app.canvas)
    shot, img, final = v.held()
    assert shot == 0 and not final                  # the small one blown up while the big one loads
    assert img.get_size() == (768, 720)             # 256x240 pixel art: 3x, whole pixels
    loads = app.cover_loader.loads
    assert [l[0] for l in loads] == [("view", 1, 0)]
    big = pygame.Surface((960, 720))
    loads[0][2](big)
    assert v.held() == (0, big, True)
    v.action("right")
    v.draw(app.canvas)
    assert v.held()[0] == 1 and app.big_picture[2] is not big     # one at a time: the last one went
    loads[-1][2](pygame.Surface((960, 720)))
    stale = loads[-1]
    v.action("right")
    v.draw(app.canvas)
    stale[2](pygame.Surface((960, 720)))            # a late one for a shot no longer shown: dropped
    assert v.held()[0] == 2
    v.action("back")
    assert app.big_picture is None


def test_the_big_picture_counts_in_the_covers_budget(rb, app, monkeypatch):
    page = _page(rb, app, n=3)
    app.cover_bytes = sum(rb.draw.surface_bytes(app.covers[k]) for k in app.cover_order)
    v = _viewer(rb, app, page)
    before = app.cover_bytes
    monkeypatch.setattr(rb.draw, "COVER_BUDGET", 1200 << 10)
    v.draw(app.canvas)                              # held: the least recently drawn small one makes room
    held = rb.draw.surface_bytes(v.held()[1])
    assert held <= 600 << 10                        # (never more than half the budget: a smaller picture)
    assert app.cover_bytes < before and app.cover_bytes + held <= 1200 << 10 and ("shot", 1, 0) in app.covers


def test_menu_taking_the_app_home_lets_the_picture_go(rb, app):
    page = _page(rb, app, n=2)
    app.stack.insert(0, rb.Screen(app))
    v = _viewer(rb, app, page)
    v.draw(app.canvas)
    assert app.big_picture is not None
    del app.stack[1:]                               # (what Menu does)
    app.draw()
    assert app.big_picture is None


def test_view_size_whole_steps_for_small_pictures_and_never_crops(rb):
    vs = rb.viewer.view_size
    assert vs((256, 240), (1280, 720)) == (768, 720, True)
    assert vs((640, 480), (1280, 720)) == (960, 720, False)       # 1.5x: smooth
    assert vs((640, 480), (3840, 2160)) == (2560, 1920, True)     # 4.5x: 4x, 89% of it
    assert vs((1920, 1080), (1280, 720)) == (1280, 720, False)
    assert vs((1000, 1000), (1280, 720))[:2] == (720, 720)
    w, h, _c = vs((1920, 1080), (3840, 2160), cap=16 << 20)
    assert w * h * 4 <= 16 << 20 and abs(w / h - 16 / 9) < 0.01


def test_the_viewer_draws_no_app_bar_and_no_hint_bar(rb, app, monkeypatch):
    page = _page(rb, app, n=2)
    app.stack.insert(0, rb.Screen(app))
    _viewer(rb, app, page)
    footers, said = [], []
    monkeypatch.setattr(app, "draw_footer", lambda *a, **k: footers.append(a))
    import rbui.app as app_mod
    real = app_mod.text
    monkeypatch.setattr(app_mod, "text", lambda c, font, s, *a, **k: said.append(s) or real(c, font, s, *a, **k))
    app.draw()
    assert footers == [] and rb.APP_NAME not in said
    app.pop()
    app.draw()
    assert footers and rb.APP_NAME in said


def test_view_and_menu_still_work_in_the_viewer(rb, app):
    page = _page(rb, app, n=2)
    app.stack.insert(0, rb.Screen(app))
    _viewer(rb, app, page)
    app.dispatch("select")
    assert isinstance(app.stack[-1], rb.DownloadsScreen)
    app.dispatch("start")
    assert len(app.stack) == 1
    assert rommlib.tr("Previous / next") == "Previous / next"
