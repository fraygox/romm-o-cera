"""The game page: a list's A opens it (picking still picks), A there is the game's verb (A, A
downloads; Play now when it's here; Pause and Resume a download), named in the hint bar with the
state line saying the same, X its Actions, Y the tab's own, LB/RB the tabs (each only with
something in it), left/right the list's previous/next game; the box's copy against RomM's, plays
here, your RomM, screenshots through the shared budgeted image store; every piece hidden when
RomM has nothing for it."""
import os
import time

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
    a.api.me = lambda max_age=300: {"id": 1, "ra_username": "me", "ra_progression": {"results": [
        {"rom_ra_id": 77, "max_possible": 40, "num_awarded": 12, "num_awarded_hardcore": 3}]}}
    return a


def _rom(i=1, **kw):
    r = {"id": i, "name": "Lorem %d" % i, "platform_id": 7, "fs_name": "Lorem %d.zip" % i,
         "fs_name_no_ext": "Lorem %d" % i, "fs_extension": "zip", "fs_size_bytes": 300 << 20}
    r.update(kw)
    return r


def _rich(i=1):
    """A game RomM knows a lot about: your status, rating, a note, RA, screenshots, a summary."""
    return _rom(i, ra_id=77, regions=["Japan"], summary="Lorem ipsum dolor sit amet. " * 20,
                metadatum={"developers": ["Lorem Ipsum Soft"], "genres": ["Puzzle"], "first_release_date": 915148800000},
                merged_ra_metadata={"achievements": [{"points": 5}] * 40},
                rom_user={"id": 3, "user_id": 1, "backlogged": True, "rating": 8},
                all_user_notes=[{"user_id": 1, "title": "t", "content": "Start on **hard**",
                                 "updated_at": "2026-10-01T00:00:00Z"}],
                merged_screenshots=["/assets/romm/resources/roms/7/%d/screenshots/%d.png" % (i, k) for k in range(4)])


def _draw(app, scr):
    app.targets = []
    scr.draw(app.canvas)
    return app.targets


def _install(app, rom, size=1 << 20):
    p = os.path.join(rommlib.ROMS_ROOT, "psx", rom["fs_name_no_ext"] + ".chd")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.truncate(size)
    app.library.mark(rom, "psx", [p])
    return p


def test_a_on_a_row_opens_the_page_and_picking_still_picks(rb, app):
    roms = [_rom(i) for i in range(1, 4)]
    gl = rb.GameListScreen(app, "Games", static=roms, why={2: "Because you played Lorem 1"})
    app.push(gl)
    gl.sel = 1
    gl.action("ok")
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom is roms[1] and page.source is gl
    assert page.why == "Because you played Lorem 1"
    assert page.crumbs() == ["More like this", "Lorem 2"]
    app.pop()
    gl.picking = True
    gl.action("ok")
    assert app.stack[-1] is gl and gl.pick_count() == 1
    assert ("A", "Open to download") in rb.GameListScreen(app, "Games", static=roms).hints()


def test_a_then_a_downloads(rb, app, monkeypatch):
    rom = _rom()
    got = []
    monkeypatch.setattr(app, "start_download", lambda r: got.append(r["id"]))
    page = rb.GameScreen(app, rom)
    app.push(page)
    assert page.hints()[0] == ("A", "Download")
    page.action("ok")
    assert isinstance(app.modal, rb.DownloadConfirm)
    app.modal.action("ok")
    assert got == [1] and app.modal is None


def test_on_the_box_a_plays_and_the_facts_compare_the_copies(rb, app, monkeypatch):
    rom = _rich()
    _install(app, rom, 257 << 20)
    played = []
    monkeypatch.setattr(app, "play_entry", lambda r, *a: ("Play now", "", lambda: played.append(r["id"])))
    monkeypatch.setattr(rommlib, "played_here", lambda lib, r, system, stats=None: {
        "playcount": 4, "last_played": time.time() - 3 * 86400, "gametime": 0, "es": True, "lastplayed": "x"})
    app.details[rom["id"]] = rom
    page = rb.GameScreen(app, rom)
    app.push(page)
    facts = dict(page.facts(page.record()))
    assert facts["On this box"] == "CHD · 257.0 MB" and facts["Folder"] == "roms/psx"
    assert facts["In RomM"] == "ZIP · 300.0 MB" and "Size" not in facts
    (word, stars, note, play), ra = page.your_romm(page.record())
    assert play["playcount"] == 4
    assert page.hints()[0] == ("A", "Play now")
    assert page.state()[2:4] == ("here", "on this box, played 3 days ago")
    page.action("ok")
    assert played == [1]
    _draw(app, page)


def test_play_now_says_why_it_cannot_start(rb, app, monkeypatch):
    rom = _rom()
    _install(app, rom)
    monkeypatch.setattr(app, "play_entry", lambda r, *a: ("Play now", "It's still downloading", None))
    page = rb.GameScreen(app, rom)
    page.action("ok")
    assert app.toasts[-1][0] == "It's still downloading" and app.modal is None


def test_your_romm_reads_status_rating_note_and_ra_and_each_tab_shows_with_content(rb, app):
    rom = _rich()
    app.details[rom["id"]] = rom
    page = rb.GameScreen(app, rom)
    (word, stars, note, play), ra = page.your_romm(page.record())
    assert (word, stars, note, play) == ("On your backlog", 4, "Start on hard", None)
    assert ra == (12, 40, 3)
    assert page.shot_count(page.record()) == [0, 1, 2, 3]
    assert [k for k, _l in page.tabs(page.record())] == ["about", "shots", "ach", "notes"]
    for tab in ("about", "shots", "ach", "notes"):
        page.tab = tab
        _draw(app, page)
    page.tab = "shots"
    assert ("Y", "Next screenshot") in page.hints()
    page.action("y")
    assert page.shown == 1
    page.action("r1")
    assert page.tab == "ach"
    page.action("r1")
    page.action("r1")                                       # the last one: stays
    assert page.tab == "notes"


def test_missing_data_hides_each_piece(rb, app):
    rom = _rom()
    page = rb.GameScreen(app, rom)
    assert page.shot_count(rom) is None                     # RomM's record on its way: placeholders
    _draw(app, page)
    app.details[rom["id"]] = {}                              # couldn't be fetched
    rec = page.record()
    assert page.shot_count(rec) == []
    page.me = {}
    assert page.ra(rec) is None
    facts = [k for k, v in page.facts(rec) if v]
    assert facts == ["Size", "Format", "Folder"]
    assert [k for k, _l in page.tabs(rec)] == ["about"]     # one tab: no LB/RB
    assert page.hints()[0] == ("A", "Download")
    _draw(app, page)
    rom2 = _rom(2, platform_id=99)                           # no Batocera system
    page2 = rb.GameScreen(app, rom2)
    assert page2.hints()[0] == ("X", rb.pads.ACTIONS)
    assert page2.state()[2:4] == ("none", "No Batocera system for this platform")
    _draw(app, page2)


def test_long_title_and_no_url_still_draw(rb, app):
    rom = _rom(name="Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 3)
    app.cfg["url"] = ""
    _draw(app, rb.GameScreen(app, rom))


def test_the_qr_code_never_carries_user_and_password(rb, app, monkeypatch):
    seen = []
    monkeypatch.setattr(rommlib, "qr_matrix", lambda s, *a: seen.append(s) or [[True]])
    app.cfg["url"] = "https://bob:pw@romm.example.com:8443/"
    _draw(app, rb.GameScreen(app, _rom(5)))
    assert seen == ["https://romm.example.com:8443/rom/5"]


def test_left_right_walk_the_list_it_came_from(rb, app):
    roms = [_rom(i) for i in range(1, 4)]
    gl = rb.GameListScreen(app, "Games", static=roms)
    app.push(gl)
    gl.sel = 2
    gl.action("ok")
    page = app.stack[-1]
    page.action("right")                                    # the last one: stays
    assert page.rom is roms[2]
    page.action("left")
    assert page.rom is roms[1] and gl.sel == 1
    assert ("LEFT RIGHT", "Previous / next game") in page.hints()
    assert ("LEFT RIGHT", "Previous / next game") not in rb.GameScreen(app, roms[0]).hints()


def test_actions_menu_is_the_games_menu(rb, app):
    rom = _rom()
    gl = rb.GameListScreen(app, "Games", static=[rom])
    app.push(gl)
    gl.action("ok")
    page = app.stack[-1]
    page.action("x")
    assert [e and e[0] for e in app.modal.entries] == ["More like this", "Game night"]
    app.modal = None
    _install(app, rom)
    page.action("x")
    assert [e and e[0] for e in app.modal.entries] == ["More like this", "Game night", None, "Download again",
                                                       None, "Delete from this box"]     # delete: last, set apart
    app.modal = None
    app.stack.pop()
    gl.action("x")                                     # the list's Actions: the same order rule, in the game's tab
    m = app.modal
    assert [t[:2] for t in m.tabs] == [("This game", rom["name"]), ("This list", "Games"), ("View", "Games")]
    lo, hi = m.span(0)
    assert (lo, m.tab()) == (0, 0)                     # it opens there, on the game's first row
    labels = [e and e[0] for e in m.entries[lo:hi]]
    assert labels[0] == "Play now" and labels[-3:] == ["Download again", None, "Delete from this box"]
    assert [e and e[0] for e in m.entries].count("Download again") == 1
    assert not [e for e in m.entries[hi:] if e and m.kind(e) in ("danger", "last")]    # nothing of the game's past its tab


def test_games_from_romm_rows_open_the_page(rb, app, monkeypatch):
    rec = _rom(5)
    monkeypatch.setattr(app, "detail", lambda r: rec if r["id"] == 5 else None)
    monkeypatch.setattr(rb.InstalledScreen, "load", lambda self: None)
    scr = rb.InstalledScreen(app)
    scr.items = [{"id": 5, "name": "Lorem 5", "system": "psx", "size": 1}, {"id": 6, "name": "X", "system": "psx",
                                                                              "size": 1}]
    app.push(scr)
    scr.action("ok")
    page = app.stack[-1]
    assert isinstance(page, rb.GameScreen) and page.rom is rec
    page.action("right")                                    # its record isn't here yet: stays
    assert page.rom is rec and scr.sel == 0


def test_screenshots_use_the_shared_image_store_per_shot(rb, app, monkeypatch):
    import pygame
    rom = _rich()
    asked = []
    loads = []

    class Loader:
        def drawn(self, key):
            pass

        def want(self, key, load, done, failed, dropped, wanted):
            loads.append((key, load, done))
    app.cover_loader = Loader()
    monkeypatch.setattr(app.api, "fetch_screenshot", lambda r, i: asked.append(i) or None)
    c = app.canvas
    assert rb.shot(c, app, rom, 0, pygame.Rect(0, 0, 270, 176)) is False      # loading: a placeholder
    assert rb.shot(c, app, rom, 1, pygame.Rect(0, 0, 270, 176)) is False
    assert [k for k, _, _ in loads] == [("shot", 1, 0), ("shot", 1, 1)]
    loads[0][1]()
    assert asked == [0]
    loads[0][2](None)                                       # RomM has no file for it
    assert app.art_missing(("shot", 1, 0)) and not app.art_missing(("shot", 1, 1))
    img = pygame.Surface((1920, 1080))
    loads[1][2](rb.shot_fit(img))
    kept = app.covers[("shot", 1, 1)]
    assert kept.get_size() == (400, 225)                     # scaled down once, in the covers' budget
    assert rb.shot(c, app, rom, 1, pygame.Rect(0, 0, 270, 176)) is True
    assert ("crop", (270, 176)) in app.scaled_covers[("shot", 1, 1)][1]
    app.details[rom["id"]] = rom
    assert rb.GameScreen(app, rom).shot_count(rom) == [1, 2, 3]   # the missing one is left out


def test_time_ago_and_box_copy(rb, app):
    now = time.mktime((2026, 10, 13, 12, 0, 0, 0, 0, -1))
    day = 86400
    assert [rb.time_ago(now - d * day, now) for d in (0, 1, 3, 20, 90, 800)] == [
        "today", "yesterday", "3 days ago", "2 weeks ago", "3 months ago", "2 years ago"]
    assert rb.time_ago(None) == ""
    assert [rb.time_ago(now - s, now, minutes=True) for s in (5, 60, 59 * 60, 2 * 3600)] == [
        "just now", "1 min ago", "59 min ago", "today"]
    rom = _rom()
    assert rommlib.box_copy(app.library, rom, "psx") is None
    _install(app, rom, 3 << 20)
    got = rommlib.box_copy(app.library, rom, "psx")
    assert got["format"] == "CHD" and got["size"] == 3 << 20


def test_a_and_the_state_line_agree_in_every_state(rb, app, monkeypatch):
    """One reading of where the game stands gives both the hint's verb and the state line: A
    pauses a download and resumes a paused one; a failed one says why and A retries."""
    J = rommlib.Job
    rom = _rom()
    page = rb.GameScreen(app, rom)
    app.push(page)
    monkeypatch.setattr(rommlib, "free_bytes", lambda *a, **k: 600 << 30)
    page.__dict__.pop("_free", None)
    assert page.state()[1:4] == ("Download", "absent", "300.0 MB, fits (600.0 GB free)")
    d = app.downloader
    j = J(rom, "psx")
    j.state, j.done_bytes, j.total_bytes, j.speed = J.DOWNLOADING, 150 << 20, 300 << 20, 5 << 20
    j.last_data = time.time()
    d.jobs.append(j)
    key, verb, mark, words, frac = page.state()
    assert (verb, mark, frac) == ("Pause", "busy", 0.5) and words == "downloading 50%, 30 s left"
    assert page.hints()[0] == ("A", "Pause")
    paused = []
    monkeypatch.setattr(d, "pause_job", lambda job: paused.append(job) or setattr(job, "state", J.PAUSED))
    page.action("ok")
    assert paused == [j]
    assert page.state()[1:5] == ("Resume", "paused", "Paused at 50%", 0.5)
    resumed = []
    monkeypatch.setattr(d, "resume_job", lambda job: resumed.append(job))
    page.action("ok")
    assert resumed == [j]
    j.state, j.retry_at = J.QUEUED, 0
    other = J(_rom(9), "psx")
    other.state = J.DOWNLOADING
    d.jobs.insert(0, other)
    d.hold = False
    app.cfg["download_hours"] = ""
    assert page.state()[1:4] == ("Pause", "waiting", "In the download queue, 1 ahead of it")
    d.jobs.remove(other)
    j.state, j.message = J.FAILED, "RomM error HTTP 503."
    assert page.state()[1:4] == ("Retry download", "failed", "Download failed: RomM error HTTP 503")
    j.state = J.EXTRACTING
    assert page.state()[1:4] == ("Pause", "busy", "Unpacking")
    for state in (J.DOWNLOADING, J.PAUSED, J.FAILED, J.QUEUED):
        j.state = state
        _draw(app, page)


def test_about_scrolls_when_it_holds_more_than_fits(rb, app, monkeypatch):
    rom = _rich()
    rom["summary"] = "Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 40
    app.details[rom["id"]] = rom
    page = rb.GameScreen(app, rom)
    _draw(app, page)
    assert page.about_max > 0
    page.action("down")
    assert page.about_off > 0
    for _ in range(200):
        page.action("down")
    assert page.about_off == page.about_max
    _draw(app, page)
    page.tab = "notes"
    page.action("up")                                       # only About scrolls
    assert page.about_off == page.about_max


def test_about_shows_only_whole_lines_and_rows(rb):
    """About never shows a line or row cut at its foot: it scrolls by whole ones."""
    units = [(30, 24)] * 3 + [(34, 26)] * 4                 # three summary lines, four fact rows
    assert rb.about_scroll_max(units, 500) == 0        # all fit: nothing to scroll
    m = rb.about_scroll_max(units, 100)
    y, shown = 0, 0
    for step, ink in units[m:]:
        if y + ink > 100:
            break
        y, shown = y + step, shown + 1
    assert m + shown == len(units)                          # scrolled to the end, the last row shows whole
    assert rb.about_scroll_max(units, 140) < m


@pytest.mark.parametrize("size", ["default", "xlarge"])
def test_one_title_line_two_hero_heights_and_one_tab_row_y_for_each(rb, app, monkeypatch, size):
    """Every hero's title starts on one line; heroes come in two heights (tall: Home, a game's page,
    Game night; compact: game lists, Collections and Platforms, Achievements, On this box, Activity),
    and the tab row stands at one y for each height, at any text size: moving between screens
    nothing under the app bar jumps."""
    monkeypatch.setattr(rb.theme, "TEXT_SCALE", rb.theme.TEXT_SCALES[size])
    sp = rb.spotlight
    assert len(set(sp.PIN.values())) == 1
    tall, compact = sp.hero_frame("full"), sp.hero_frame("compact")
    assert tall[0].top == compact[0].top == sp.HERO_TOP and tall[0].height > compact[0].height
    assert rb.HomeScreen(app).layout()[:2] == tall
    assert rb.game.page_layout()[:2] == tall
    night = rb.GameNightScreen.__new__(rb.GameNightScreen)
    assert night.layout()[:2] == tall
    assert rb.grid.frame()[:2] == compact                                   # Collections, Platforms
    assert rb.gamebrowse.frame()[:2] == compact                             # every game list
    assert rb.DownloadsScreen(app).layout()[:2] == compact                  # Activity
    seen = []
    real = rb.box.tab_row

    def spy(c, f, y, *a, **k):
        seen.append(y)
        return real(c, f, y, *a, **k)
    monkeypatch.setattr(rb.box, "tab_row", spy)
    scr = rb.OnThisBoxScreen(app)
    app.push(scr)
    _draw(app, scr)
    assert seen and set(seen) == {compact[1]}                               # On this box


@pytest.mark.real_text
def test_one_page_layout_in_every_state(rb, app, monkeypatch):
    """Here, not here or downloading, the summary starts in the hero (never only in About), About
    opens on the facts (the summary's rest after them), and the state line never leaves its last
    clause ("599.8 GB free") alone on a line of its own."""
    rom = _rich()
    rom["summary"] = ("A platform fighter where two characters brawl on floating stages, trying to knock each "
                      "other off the screen; it has a CPU opponent and a story mode. ") * 3
    rom["metadatum"]["player_count"] = "1-2"
    app.details[rom["id"]] = rom
    seen = {}
    real = rb.game.page_words

    def spy(*a, **k):
        y, rest = real(*a, **k)
        seen["rest"], seen["body"] = rest, k.get("body")
        return y, rest
    monkeypatch.setattr(rb.game, "page_words", spy)
    for here in (False, True):
        if here:
            _install(app, rom)
        page = rb.GameScreen(app, rom)
        _draw(app, page)
        assert seen["body"] and seen["rest"] != seen["body"]              # some of it in the hero
        blocks, _cols = page.about_blocks(page.record(), seen["rest"], 700)
        assert blocks[0][0] != "text" and blocks[-1][0] == "text"         # facts first
        labels = {b[1][0] for b in blocks if b[0] in ("pair", "one")} | {
            b[2][0] for b in blocks if b[0] == "pair" and b[2]}
        assert {"Region", "Released", "Genre", "Players"} <= labels
    f = app.fonts
    words = "Not on this box: 512 KB to download into roms/nes, 599.8 GB free"
    head = "Not on this box: 512 KB to download into roms/nes"
    width = int(rb.measure(f.body, head + ",")) + rb.spotlight.mark_room() + 2
    assert rb.game.state_rows(f, words, width) == [head]


def test_the_crumbs_collapse_the_same_whether_or_not_a_download_runs(rb, app, monkeypatch):
    """The trail gives way by one rule: the earliest crumbs to one "…", against room kept for the
    connection and a queue, so a download starting never changes it."""
    rom = _rom()
    app.platform_by_id[7]["name"] = "A Platform Called By A Rather Long Name Indeed"
    gl = rb.GameListScreen(app, "A Platform Called By A Rather Long Name Indeed", platform=app.platforms[0])
    app.push(gl)
    app.push(rb.GameScreen(app, rom, source=gl))
    seen = []
    import rbui.app as app_mod
    real = app_mod.text

    def spy(c, font, s, pos, *a, **k):
        if font is app.fonts.h3 and pos[1] in (32, 33):
            seen.append(s)
        return real(c, font, s, pos, *a, **k)
    monkeypatch.setattr(app_mod, "text", spy)
    real_fit = app_mod.fit_line

    def fit_spy(c, s, pos, *a, **k):            # (a crumb: fit_line, a size down before it slides)
        if pos[1] == 33:
            seen.append(s)
        return real_fit(c, s, pos, *a, **k)
    monkeypatch.setattr(app_mod, "fit_line", fit_spy)
    app.draw()
    calm, seen[:] = list(seen), []
    monkeypatch.setattr(app.downloader, "active_count", lambda: 3)
    app.draw()
    assert calm == seen and "…" in calm


def test_the_state_line_leads_with_the_a_glyph_and_its_verb(rb, app, monkeypatch):
    """No button on the page: the state line itself says what A does, with the pad's own A glyph
    (the glyph helper), then " · " and the facts behind it; Home says "Open to download"."""
    rom = _rom()
    monkeypatch.setattr(rommlib, "free_bytes", lambda *a, **k: 600 << 30)
    page = rb.GameScreen(app, rom)
    app.push(page)
    glyphs, said = [], []
    real_g, real_t = rb.spotlight.button_glyph, rb.spotlight.text
    monkeypatch.setattr(rb.spotlight, "button_glyph", lambda c, f, lab, x, y: glyphs.append(lab) or real_g(c, f, lab, x, y))
    monkeypatch.setattr(rb.spotlight, "text", lambda c, font, s, *a, **k: said.append(s) or real_t(c, font, s, *a, **k))
    _draw(app, page)
    assert "A" in glyphs and "Download" in said and " · " in said
    assert page.state()[3] == "300.0 MB, fits (600.0 GB free)"
