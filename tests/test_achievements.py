"""Your RetroAchievements on a game's page: the progress line in the Your RomM strip, and
Achievements in its Actions, a list of the set with what you earned first. Nothing at all
when your RomM has no RA account linked, the game has no set, or your RomM user can't be read."""
import json

import pytest
import requests

import rommlib

SET = [{"ra_id": 501, "badge_id": "9001", "title": "Lorem start", "description": "Begin the first stage.",
        "points": 5, "display_order": 1},
       {"ra_id": 502, "badge_id": "9002", "title": "Ipsum run", "description": "Finish without a hit.",
        "points": 25, "display_order": 2},
       {"ra_id": 503, "badge_id": "9003", "title": "Dolor end", "description": "See the last stage.",
        "points": 10, "display_order": 3},
       {"ra_id": 504, "badge_id": "9004", "title": "Sit amet", "description": "Collect every gem.",
        "points": 50, "display_order": 4}]


def _me(earned=(("9003", "2026-10-02 20:00:00", None), ("9001", "2026-10-05 18:00:00", "2026-10-05 18:00:00"))):
    got = [dict({"id": i, "date": d}, **({"date_hardcore": h} if h else {})) for i, d, h in earned]
    return {"id": 1, "ra_username": "me", "ra_progression": {"total": 1, "results": [
        {"rom_ra_id": 77, "max_possible": len(SET), "num_awarded": len(got), "num_awarded_hardcore": 1,
         "earned_achievements": got}]}}


NO_RA = {"id": 1, "ra_username": None, "ra_progression": {}}


def _rom(i=1, **kw):
    r = {"id": i, "name": "Lorem %d" % i, "platform_id": 7, "fs_name": "Lorem %d.zip" % i,
         "fs_name_no_ext": "Lorem %d" % i, "fs_extension": "zip", "fs_size_bytes": 300 << 20}
    r.update(kw)
    return r


def _ra_rom(i=1):
    return _rom(i, ra_id=77, merged_ra_metadata={"achievements": [dict(a) for a in SET]})


# ------------------------------------------------------------------ the data

def test_earned_first_newest_first_then_ras_order():
    got = rommlib.ra_achievements(_me(), _ra_rom())
    assert [a["title"] for a in got] == ["Lorem start", "Dolor end", "Ipsum run", "Sit amet"]
    assert [a["earned"] is not None for a in got] == [True, True, False, False]
    assert got[0]["hardcore"] and not got[1]["hardcore"] and got[0]["points"] == 5
    assert got[1]["earned"] == rommlib.utc_seconds("2026-10-02T20:00:00Z")
    assert got[2]["description"] == "Finish without a hit."


def test_earned_ones_named_by_ra_id_as_romm_55_sends_them():
    """RomM 5.5: {"id": the badge (achievements can share one), "ra_id": the achievement}."""
    me = _me(earned=())
    me["ra_progression"]["results"][0]["earned_achievements"] = [
        {"id": "9001", "ra_id": 502, "date": "2026-10-02 20:00:00"}]          # the badge names another one
    got = rommlib.ra_achievements(me, _ra_rom())
    assert [a["title"] for a in got if a["earned"]] == ["Ipsum run"]


def test_no_set_no_account_and_junk_give_nothing():
    assert rommlib.ra_achievements(_me(), _rom()) == []                       # no RA set
    assert [a["earned"] for a in rommlib.ra_achievements(NO_RA, _ra_rom())] == [None] * 4
    assert not rommlib.ra_linked(NO_RA) and not rommlib.ra_linked({}) and not rommlib.ra_linked(None)
    assert rommlib.ra_linked(_me()) and rommlib.ra_linked({"ra_username": "me", "ra_progression": {}})
    junk = {"ra_progression": {"results": ["x", {"rom_ra_id": 77, "earned_achievements": [None, {"id": None}]}]}}
    assert len(rommlib.ra_achievements(junk, _ra_rom())) == 4
    odd = _rom(ra_id=77, merged_ra_metadata={"achievements": [None, {"title": None, "points": "9"}]})
    assert rommlib.ra_achievements(_me(), odd) == [{"title": "", "description": "", "points": 0, "earned": None,
                                                    "hardcore": False}]


def test_the_mock_has_ra_progress_and_can_unlink_it(isolated, fast_mock_url):
    api = rommlib.Api(fast_mock_url, "demo")
    rom = api.rom(api.user_list("playing")["items"][0]["id"])          # the featured game: 3 of 8 earned
    got = rommlib.ra_achievements(api.me(), rom)
    assert len(got) == 8 and sum(a["earned"] is not None for a in got) == 3 and got[0]["hardcore"]
    try:
        requests.post(fast_mock_url + "/mock/ra", data=json.dumps({"linked": False}), timeout=5)
        me = rommlib.Api(fast_mock_url, "demo").me()
        assert me["ra_progression"] == {} and not rommlib.ra_linked(me)
    finally:
        requests.post(fast_mock_url + "/mock/ra", data=json.dumps({"linked": True}), timeout=5)


# ------------------------------------------------------------------ the page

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

    def bg(fn, done=None, err=None):            # background work, at once
        try:
            res = fn()
        except Exception as e:
            if err:
                err(e)
            return
        if done:
            done(res)
    a.bg = bg
    a.api.me = lambda max_age=300: _me()
    return a


def _page(rb, app, rom):
    app.details[rom["id"]] = rom
    page = rb.GameScreen(app, rom)
    app.push(page)
    return page


def _entries(app, page):
    page.action("x")
    names = [e and e[0] for e in app.modal.entries]
    app.modal = None
    return names


def _draw(app, scr):
    app.targets = []
    scr.draw(app.canvas)


def test_progress_shows_and_actions_open_the_list(rb, app):
    page = _page(rb, app, _ra_rom())
    assert page.your_romm(page.record())[1] == (2, 4, 1)
    page.tab = "ach"
    _draw(app, page)
    assert page.door is not None and ("Y", "All achievements") in page.hints()
    page.action("x")
    e = next(e for e in app.modal.entries if e and e[0] == "Achievements")
    assert e[1] == "2 of 4 earned"
    app.modal = None
    e[2]()
    scr = app.stack[-1]
    assert isinstance(scr, rb.AchievementsScreen) and scr.crumbs()[-1] == "Achievements"
    assert scr.counts() == (2, 4, 15, 90)
    assert scr.row(scr.items[0]) == ("Lorem start", "5 points", "5 Oct 2026", True)    # hardcore: a mark
    assert scr.row(scr.items[3]) == (scr.items[3]["title"], "50 points", "", False)
    for k in range(4):
        scr.sel = k
        _draw(app, scr)
    scr.action("down")
    assert scr.sel == 3
    assert [k for k, _l, _n in scr.tabs()] == ["all", "earned", "left"]
    scr.action("r1")
    assert scr.tab == "earned" and scr.sel == 0 and len(scr.listed()) == 2
    scr.action("r1")
    assert scr.tab == "left" and all(a["earned"] is None for a in scr.listed())
    _draw(app, scr)
    scr.action("back")
    assert app.stack[-1] is page


def test_no_ra_account_shows_nothing(rb, app):
    app.api.me = lambda max_age=300: dict(NO_RA)
    page = _page(rb, app, _ra_rom())
    assert page.your_romm(page.record())[1] is None and "ach" not in dict(page.tabs(page.record()))
    assert "Achievements" not in _entries(app, page)
    _draw(app, page)


def test_a_game_with_no_ra_set_shows_nothing(rb, app):
    page = _page(rb, app, _rom())
    assert page.ra(page.record()) is None
    assert "Achievements" not in _entries(app, page)


def test_a_failed_fetch_of_your_user_shows_nothing_and_the_page_still_works(rb, app):
    def boom(max_age=300):
        raise rommlib.RommError("RomM error HTTP 500 on /api/users/me")
    app.api.me = boom
    page = _page(rb, app, _ra_rom())
    assert page.me == {} and page.ra(page.record()) is None
    assert "Achievements" not in _entries(app, page)
    _draw(app, page)


def test_the_page_does_not_wait_for_your_user(rb, app):
    app.bg = lambda fn, done=None, err=None: None       # still on its way
    page = _page(rb, app, _ra_rom())
    assert page.me is None and page.ra(page.record()) is None
    assert "Achievements" not in _entries(app, page)
    _draw(app, page)
