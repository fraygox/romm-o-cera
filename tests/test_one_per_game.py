"""One entry per game (Settings, on unless turned off): a platform's list and search results show RomM's
versions of a game (its regions, revisions...) as one entry, grouped and counted by RomM (Api.GROUPED); the
entry is the copy on this box when one is. Collections, fixed lists and On this box list every copy."""
import os

import pytest

import rommlib

GBC = 13                      # the mock's region copies are here (tools/mock_romm.py REGION_COPIES)
PICKS = ["Adipiscing Alley (USA)", "Adipiscing Arena (Europe)", "Adipiscing Athletics (Japan)"]


@pytest.fixture
def app(isolated, rb, monkeypatch, fast_mock_url):
    import pygame
    monkeypatch.setenv("ROMM_URL", fast_mock_url)
    monkeypatch.setenv("ROMM_TOKEN", "demo")
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    a = rb.App(None, headless=True)

    def bg(fn, done=None, err=None):              # at once, in this thread
        try:
            res = fn()
        except Exception as e:                    # noqa: BLE001
            return err(e) if err else None
        if done:
            done(res)
    monkeypatch.setattr(a, "bg", bg)
    a.load_platforms()
    a.downloader.hold = True
    return a


def _gbc(app):
    return next(p for p in app.platforms if p["id"] == GBC)


def _copies(app, name):
    return [r for r in app.api.roms(platform_ids=[GBC], search=name, limit=50)["items"] if r["name"] == name]


def _put(system, stem, ext=".gbc"):
    folder = os.path.join(rommlib.ROMS_ROOT, system)
    os.makedirs(folder, exist_ok=True)
    open(os.path.join(folder, stem + ext), "wb").write(b"x" * 64)


def _stems(scr, n=4):
    scr.ensure(0)
    return [r["fs_name_no_ext"] for r in scr.items[:n]]


def _draw(app, scr):
    app.targets = []
    scr.draw(app.canvas)


# ---------------------------------------------------------------- what RomM is asked, and answers (the mock)
def test_the_setting_is_on_unless_turned_off(isolated):
    assert rommlib.DEFAULT_CONFIG["one_per_game"] is True
    assert rommlib.Api.GROUPED == {"group_by_meta_id": "true"}


def test_romm_lists_one_entry_a_game_and_counts_entries(isolated, fast_mock_url):
    api = rommlib.Api(fast_mock_url, "demo")
    every = api.roms(platform_ids=[GBC], limit=10, char_index=True)
    one = api.roms(platform_ids=[GBC], limit=10, char_index=True, group=True)
    assert every["total"] - one["total"] == 6                     # nine files of three games
    assert [r["fs_name_no_ext"] for r in one["items"][:3]] == PICKS
    # USA first, a full release before a beta; no USA: Europe; a prototype never before a release
    assert [len(r["sibling_roms"]) for r in one["items"][:3]] == [4, 1, 1]
    assert {"id", "name", "fs_name_no_ext"} <= set(one["items"][0]["sibling_roms"][0])
    assert every["char_index"]["a"] == one["char_index"]["a"] == 0
    b = next(k for k in sorted(one["char_index"]) if k > "a")
    assert every["char_index"][b] - one["char_index"][b] == 6     # the letters count entries too
    assert not any(r.get("sibling_roms") for r in one["items"][3:])   # a game of one file is itself


def test_the_other_filters_come_first_so_a_region_filter_shows_that_regions_copy(isolated, fast_mock_url):
    api = rommlib.Api(fast_mock_url, "demo")
    japan = api.roms(platform_ids=[GBC], search="adipiscing alley", regions=["Japan"], group=True)
    assert [r["fs_name_no_ext"] for r in japan["items"]] == ["Adipiscing Alley (Japan)"] and japan["total"] == 1
    assert api.roms(platform_ids=[GBC], search="adipiscing alley", group=True)["total"] == 1
    assert api.roms(platform_ids=[GBC], search="adipiscing alley")["total"] == 5


# ---------------------------------------------------------------- the list screen
def test_a_platforms_list_shows_one_entry_a_game_marked_with_its_other_versions(app, rb):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    every = app.api.roms(platform_ids=[GBC], limit=1)["total"]
    assert scr.one and scr.total == scr.all_total == every - 6
    assert _stems(scr, 3) == PICKS
    assert [scr.more_versions(r) for r in scr.items[:4]] == [4, 1, 1, 0]
    assert scr.row_col(scr.items[0]) == "USA +4" and scr.row_col(scr.items[1]) == "Europe +1"
    for look in ("list", "compact", "covers"):
        app.cfg["game_look"] = look
        _draw(app, scr)
    # its other versions are one press away: X on the entry
    assert "Other versions" in [e[0] for e in scr.game_entries(scr.items[0])]


def test_off_lists_every_copy_as_before(app, rb):
    app.cfg["one_per_game"] = False
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    assert not scr.one and scr.total == app.api.roms(platform_ids=[GBC], limit=1)["total"]
    assert sorted(_stems(scr, 5)) == ["Adipiscing Alley (Europe)", "Adipiscing Alley (Japan)", "Adipiscing Alley (USA)",
                                      "Adipiscing Alley (USA) (Beta)", "Adipiscing Alley (USA) (Rev 1)"]
    assert scr.row_col(scr.items[1]) == "Europe" and scr.more_versions(scr.items[1]) == 0
    _draw(app, scr)


def test_the_setting_changed_under_an_open_list_asks_it_again(app, rb):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    folded = scr.total
    app.cfg["one_per_game"] = False
    scr.enter()                                               # back from Settings
    assert not scr.one and scr.total == folded + 6
    app.cfg["one_per_game"] = True
    scr.enter()
    assert scr.one and scr.total == folded


def test_the_region_filter_shows_that_regions_copies(app, rb):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app), search="adipiscing alley")
    app.push(scr)
    assert _stems(scr) == ["Adipiscing Alley (USA)"]
    scr.region_i = [lab for _r, lab in scr.REGION_CHOICES].index("Japan")
    scr.reset()
    assert _stems(scr) == ["Adipiscing Alley (Japan)"] and scr.total == 1


def test_an_entry_is_the_copy_on_this_box(app, rb):
    """RomM picks the USA copy; the Japan one is here: the entry is the Japan one, ticked, and A plays it."""
    _put("gbc", "Adipiscing Alley (Japan)")
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    first = scr.items[0]
    assert first["fs_name_no_ext"] == "Adipiscing Alley (Japan)" and first["regions"] == ["Japan"]
    assert scr.exception(first) == ("here", "") and scr.more_versions(first) == 4
    assert ("A", "Play now") in scr.hints()
    assert scr.items[1]["fs_name_no_ext"] == "Adipiscing Arena (Europe)"       # the others as RomM picks
    assert scr.total == app.api.roms(platform_ids=[GBC], limit=1)["total"] - 6
    _draw(app, scr)


def test_a_pages_copies_on_this_box_come_in_one_request(app, rb, monkeypatch):
    _put("gbc", "Adipiscing Alley (Japan)")
    _put("gbc", "Adipiscing Arena (Japan)")
    _put("gbc", "Adipiscing Athletics (World) (Proto)")
    asked, get = [], app.api.s.get
    monkeypatch.setattr(app.api.s, "get", lambda url, **kw: asked.append((url[len(app.api.base):], kw.get("params") or {})) or get(url, **kw))
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    assert _stems(scr, 3) == ["Adipiscing Alley (Japan)", "Adipiscing Arena (Japan)", "Adipiscing Athletics (World) (Proto)"]
    assert all(scr.exception(r) == ("here", "") for r in scr.items[:3])
    assert len([1 for path, q in asked if "rom_ids" in q]) == 1 and not [path for path, q in asked if path.startswith("/api/roms/")]


def test_on_this_box_lists_every_copy_here_and_not_here_leaves_their_game_out(app, rb):
    _put("gbc", "Adipiscing Alley (Japan)")
    _put("gbc", "Adipiscing Alley (Europe)")
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    scr.set_box_filter(1)                                     # On this box: the files here, both
    assert sorted(r["fs_name_no_ext"] for r in scr.items) == ["Adipiscing Alley (Europe)", "Adipiscing Alley (Japan)"]
    assert not scr.folded() and all(scr.more_versions(r) == 0 for r in scr.items)
    scr.set_box_filter(2)                                     # Not here: no entry for a game that is here
    assert scr.dense and not [r for r in scr.items if r["name"] == "Adipiscing Alley"]
    assert scr.items[0]["fs_name_no_ext"] == "Adipiscing Arena (Europe)"


def test_search_results_and_the_top_matches_are_one_entry_a_game(app, rb):
    scr = rb.GameListScreen(app, "Search", search="adipiscing alley")
    app.push(scr)
    assert scr.one and scr.total == 1 and _stems(scr) == ["Adipiscing Alley (USA)"]
    assert scr.row_col(scr.items[0]).endswith(" +4")          # across platforms the column is the platform
    asked = []
    real = app.api.roms
    app.api.roms = lambda **kw: asked.append(kw) or real(**kw)
    s = rb.SearchScreen(app)
    app.push(s)
    s.kb.type_text("adipiscing alley")
    s.pending_at = 1
    s.live_preview()
    assert asked and asked[-1]["group"] is True
    assert s.preview_total == 1 and [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (USA)"]
    app.cfg["one_per_game"] = False
    s.kb.type_text("x")
    s.pending_at = 1
    s.live_preview()
    assert asked[-1]["group"] is False


def test_a_collection_and_a_fixed_list_list_every_copy(app, rb):
    copies = _copies(app, "Adipiscing Alley")
    assert len(copies) == 5
    fixed = rb.GameListScreen(app, "More like this", static=copies)
    assert not fixed.one and fixed.total == 5 and fixed.more_versions(copies[0]) == 0
    asked = []
    real = app.api.roms
    app.api.roms = lambda **kw: asked.append(kw) or real(**kw)
    col = app.api.collections()[0]
    scr = rb.GameListScreen(app, col["name"], collection={"param": "collection_id", "id": col["id"],
                                                         "name": col["name"]})
    assert not scr.one and asked and not any(kw.get("group") for kw in asked)


def test_download_every_game_takes_what_the_list_shows_and_says_so(app, rb, monkeypatch):
    _put("gbc", "Adipiscing Alley (Japan)")
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app), search="a")
    app.push(scr)
    shown = scr.total
    [entry] = [e for e in scr.list_actions() if e[0] == "Download every game in this list"]
    assert "{:,} games".format(shown) in entry[1]
    seen = {}
    monkeypatch.setattr(app, "bulk_download", lambda title, scopes, whole=False, after=None, what="", sets=False:
                        seen.update(scopes=scopes, whole=whole, what=what, sets=sets))
    scr._download_all()
    assert seen["scopes"][0][2] == shown and not seen["whole"]
    got = app.api.roms_all(limit=250, **seen["scopes"][0][1])
    assert len(got) == shown                                  # exactly the entries, as the list has them
    names = [r["fs_name_no_ext"] for r in got if r["name"] in ("Adipiscing Alley", "Adipiscing Arena")]
    assert names == ["Adipiscing Alley (Japan)", "Adipiscing Arena (Europe)"]      # the copy here is the entry: skipped
    plain = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    plain._download_all()
    assert seen["what"] == "GBC, one copy of each game." and not seen["whole"] and seen["sets"]
    app.cfg["one_per_game"] = False
    every = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    every._download_all()
    assert seen["what"] == "GBC, every game." and seen["whole"]


def test_the_count_of_whats_here_is_in_entries_like_the_list(app, rb):
    """Three copies of one game on the box are one of the list's entries, not three of them."""
    for region in ("Japan", "Europe", "USA"):
        _put("gbc", "Adipiscing Alley (%s)" % region)
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    scr.ensure(0)
    assert scr.scan["state"] == "done" and len(scr.scan["items"]) == 3       # On this box still lists the three
    assert scr.here_total() == (1, scr.all_total)
    app.cfg["one_per_game"] = False
    every = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(every)
    every.ensure(0)
    assert every.here_total() == (3, every.all_total)


def test_before_it_has_counted_a_list_of_entries_doesnt_borrow_a_count_of_files(app, rb, monkeypatch):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    monkeypatch.setattr(app.onbox, "count", lambda pid: 3)
    scr.all_total = scr.platform["rom_count"] - 6           # RomM folded copies: entries aren't files here
    assert scr.here_ahead() is None
    scr.all_total = scr.platform["rom_count"]               # nothing folded on this platform: the same thing
    assert scr.here_ahead() == (3, scr.platform["rom_count"])


def test_download_every_game_finishes_a_disc_set_half_on_this_box(app, rb, monkeypatch):
    """An entry stands a whole set by one disc. With that disc here and another not, the other is taken
    (as a whole platform's download did before entries); another region's discs and a set all here aren't."""
    def disc(i, stem, **kw):
        return dict({"id": i, "name": stem.split(" (")[0], "fs_name": stem + ".chd", "fs_name_no_ext": stem,
                     "fs_extension": "chd", "fs_size_bytes": 1000, "platform_id": 6, "platform_slug": "psx",
                     "platform_fs_slug": "psx", "files": [], "full_path": "roms/psx/%s.chd" % stem}, **kw)
    stems = {9001: "Lorem Saga (USA) (Disc 1)", 9002: "Lorem Saga (USA) (Disc 2)",
             9003: "Lorem Saga (Europe) (Disc 1)", 9004: "Lorem Saga (Europe) (Disc 2)",
             9011: "Ipsum Saga (USA) (Disc 1)", 9012: "Ipsum Saga (USA) (Disc 2)"}
    full = {i: disc(i, s) for i, s in stems.items()}
    sib = lambda *ids: [{"id": i, "fs_name_no_ext": stems[i]} for i in ids]       # noqa: E731
    page = [disc(9001, stems[9001], sibling_roms=sib(9002, 9003, 9004)),
            disc(9011, stems[9011], sibling_roms=sib(9012)),
            disc(9020, "Dolor Cart (USA)")]
    for i in (9001, 9011, 9012):                                                  # half of one set, all of another
        _put("psx", stems[i], ".chd")
    asked = []
    monkeypatch.setattr(app.api, "roms_by_id", lambda ids, files=True: asked.append(sorted(ids)) or
                        {i: full[i] for i in ids})
    monkeypatch.setattr(app, "show_modal", lambda m: None)
    m = rb.BulkDownload(app, "t", scopes=[("PSX", {"query": lambda off, n: {"items": page if not off else [],
                                                                         "total": len(page)}}, len(page))], sets=True)
    assert asked == [[9002, 9003, 9004, 9012]]                                    # one request for them all
    assert sorted(r["id"] for r, _sy in m.items) == [9002, 9020]
    asked.clear()
    plain = rb.BulkDownload(app, "t", scopes=[("PSX", {"query": lambda off, n: {"items": page if not off else [],
                                                                             "total": len(page)}}, len(page))])
    assert asked == [] and [r["id"] for r, _sy in plain.items] == [9020]          # a filtered list: as before

    def down(ids, files=True):
        raise rommlib.RommError("RomM error HTTP 502")
    monkeypatch.setattr(app.api, "roms_by_id", down)                              # the other discs can't be asked for:
    m = rb.BulkDownload(app, "t", scopes=[("PSX", {"query": lambda off, n: {"items": page[:1] if not off else [],
                                                                         "total": 1}}, 1)], sets=True)
    assert m.state == "failed" and "502" in m.error                               # said, not "every game is here"


def test_the_lists_that_read_what_romm_holds_ask_for_every_file(isolated, fast_mock_url, monkeypatch):
    """Check games, Compare, whole platforms, kept collections (Api.roms_all without a list's query): never grouped."""
    api = rommlib.Api(fast_mock_url, "demo")
    asked = []
    real = api.get
    monkeypatch.setattr(api, "get", lambda path, params=None, **kw: asked.append(params) or real(path, params, **kw))
    got = api.roms_all(platform_ids=[GBC], limit=250, fields=("id", "name"))
    assert sum(1 for r in got if r["name"] == "Adipiscing Alley") == 5
    assert asked and not any("group_by_meta_id" in (p or {}) for p in asked)


# ---------------------------------------------------------------- which copy is here
def test_copy_here_is_another_version_on_the_box_never_a_disc_of_the_same_set():
    sib = lambda i, stem: {"id": i, "name": "Lorem", "fs_name_no_ext": stem}        # noqa: E731
    rom = {"id": 1, "fs_name": "Lorem (USA).zip", "fs_name_no_ext": "Lorem (USA)",
           "sibling_roms": [sib(2, "Lorem (Europe)"), sib(3, "Lorem (Japan)")]}
    here = lambda names: (lambda r: r["fs_name_no_ext"] in names)                   # noqa: E731
    assert rommlib.copy_here(rom, here({"Lorem (Japan)"})) == 3
    assert rommlib.copy_here(rom, here({"Lorem (Europe)", "Lorem (Japan)"})) == 2   # the first RomM lists
    assert rommlib.copy_here(rom, here({"Lorem (USA)", "Lorem (Japan)"})) is None   # RomM's pick is here
    assert rommlib.copy_here(rom, here(set())) is None
    assert rommlib.copy_here(dict(rom, sibling_roms=[]), here({"Lorem (Japan)"})) is None
    disc = {"id": 1, "fs_name": "Lorem (USA) (Disc 1).zip", "fs_name_no_ext": "Lorem (USA) (Disc 1)",
            "sibling_roms": [sib(2, "Lorem (USA) (Disc 2)"), sib(3, "Lorem (Europe) (Disc 1)")]}
    assert rommlib.copy_here(disc, here({"Lorem (USA) (Disc 2)"})) is None          # its own set's disc
    assert rommlib.copy_here(disc, here({"Lorem (Europe) (Disc 1)"})) == 3


# ---------------------------------------------------------------- the copy here stays within the list's filters
def _region(scr, name):
    scr.region_i = [lab for _r, lab in scr.REGION_CHOICES].index(name)
    scr.reset()


def test_a_region_filter_never_shows_another_regions_copy_for_being_here(app, rb):
    """Japan's games are listed and only the Europe copy is on the box: the entry stays the Japan one."""
    _put("gbc", "Adipiscing Alley (Europe)")
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app), search="adipiscing alley")
    app.push(scr)
    assert _stems(scr) == ["Adipiscing Alley (Europe)"]                   # no filter: the copy here
    _region(scr, "Japan")
    assert _stems(scr) == ["Adipiscing Alley (Japan)"] and scr.exception(scr.items[0]) != ("here", "")
    # of two copies here, the one the filter keeps stands for the entry, not the first RomM lists
    _put("gbc", "Adipiscing Alley (USA) (Rev 1)")
    _region(scr, "Europe + World")
    assert _stems(scr) == ["Adipiscing Alley (Europe)"]
    _region(scr, "USA + World")
    assert _stems(scr) == ["Adipiscing Alley (USA) (Rev 1)"]


def test_hidden_prototypes_and_verified_only_keep_the_copy_here_out_too(app, rb):
    _put("gbc", "Adipiscing Alley (USA) (Beta)")
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app), search="adipiscing alley")
    app.push(scr)
    assert _stems(scr) == ["Adipiscing Alley (USA) (Beta)"]
    app.junk, scr.hide_junk = ["Beta"], True
    scr.reset()
    assert _stems(scr) == ["Adipiscing Alley (USA)"]                       # a beta is hidden: RomM's pick stays
    scr.hide_junk, scr.only_verified = False, True
    scr.reset()
    assert _stems(scr) == ["Adipiscing Alley (USA)"]                       # only RomM can tell: its pick stays
    assert scr.swap_keeps() is False
    scr.only_verified, scr.players = False, 9
    name = {"name": "Adipiscing Alley"}                                     # (the list is a search's: found by it too)
    assert not scr.swap_keeps()(dict(name, regions=["USA"], metadatum={"player_count": "1-4"}))
    assert scr.swap_keeps()(dict(name, metadatum={"player_count": "1-10"}))
    assert not scr.swap_keeps()({"name": "Lorem Lane", "metadatum": {"player_count": "1-10"}})


# ---------------------------------------------------------------- an open list follows the box
def test_an_open_list_shows_the_copy_downloaded_meanwhile_without_being_read_again(app, rb, monkeypatch):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    assert _stems(scr, 2) == PICKS[:2]
    second = scr.items[1]
    asked, get = [], app.api.s.get
    monkeypatch.setattr(app.api.s, "get", lambda url, **kw: asked.append(
        dict(kw.get("params") or {}, _path=url[len(app.api.base):])) or get(url, **kw))
    _put("gbc", "Adipiscing Alley (Japan)")                   # (through Other versions, on its page)
    scr.enter()                                               # back to the list
    assert [r["fs_name_no_ext"] for r in scr.items[:2]] == ["Adipiscing Alley (Japan)", PICKS[1]]
    assert scr.exception(scr.items[0]) == ("here", "") and scr.more_versions(scr.items[0]) == 4
    one = [q for q in asked if "rom_ids" in q or q.get("_path", "").startswith("/api/roms/")]
    assert len(one) == 1 and scr.items[1] is second          # only its row was asked
    # and it went again: RomM's pick is back, with nothing asked
    del asked[:]
    os.remove(os.path.join(rommlib.ROMS_ROOT, "gbc", "Adipiscing Alley (Japan).gbc"))
    app.library.rescan("gbc")
    scr.enter()
    assert [r["fs_name_no_ext"] for r in scr.items[:2]] == PICKS[:2]
    assert not [q for q in asked if "rom_ids" in q or q["_path"].startswith("/api/roms/")]
    # RomM's pick downloaded while another copy stood for it: the pick again
    _put("gbc", "Adipiscing Alley (Japan)")
    scr.enter()
    _put("gbc", "Adipiscing Alley (USA)")
    scr.enter()
    assert scr.items[0]["fs_name_no_ext"] == "Adipiscing Alley (USA)"


def test_a_download_landing_while_the_list_is_up_changes_its_entry(app, rb, monkeypatch):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    scr.ensure(0)
    _draw(app, scr)
    _put("gbc", "Adipiscing Arena (Japan)")
    _draw(app, scr)
    assert scr.items[1]["fs_name_no_ext"] == PICKS[1]         # (nothing said the box changed)
    monkeypatch.setattr(scr, "queue_sig", lambda: (1, 0, 1))  # a download landed
    _draw(app, scr)
    assert scr.items[1]["fs_name_no_ext"] == "Adipiscing Arena (Japan)"


# ---------------------------------------------------------------- the "+N" mark
def test_one_result_standing_for_more_is_still_marked_in_the_list_looks(app, rb):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app), search="adipiscing alley")
    app.push(scr)
    assert _stems(scr) == ["Adipiscing Alley (USA)"] and scr.row_col(scr.items[0]) == "USA +4"
    assert not scr.col_says_something(scr.items)              # one row: the region column says nothing
    said = []
    import rbui.widgets.gamegrid as gg
    real = gg.game_row
    try:
        gg.game_row = lambda c, a, rom, r, focused, exc, col, *rest: said.append(col) or real(c, a, rom, r, focused, exc, col, *rest)
        for look in ("list", "compact"):
            app.cfg["game_look"] = look
            _draw(app, scr)
    finally:
        gg.game_row = real
    assert said and set(said) == {"+4"}


def test_searchs_top_matches_follow_the_box_when_you_come_back_to_them(app, rb):
    s = rb.SearchScreen(app)
    app.push(s)
    s.kb.type_text("adipiscing alley")
    s.pending_at = 1
    s.live_preview()
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (USA)"]
    _put("gbc", "Adipiscing Alley (Japan)")                   # downloaded from the match's page
    s.enter()                                                 # back to Search
    s.live_preview()
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (Japan)"]


# ---------------------------------------------------------------- a search is a filter too; looks that overlap
def _renamed(app, monkeypatch, stem, name):
    """RomM's record of one version under another name (its versions of a game needn't share one)."""
    real = app.api.roms_by_id

    def by_id(ids, **kw):
        got = real(ids, **kw)
        for r in got.values():
            if r.get("fs_name_no_ext") == stem:
                r["name"] = name
                r["fs_name"] = r["fs_name"].replace("Adipiscing Alley", "Lane")
        return got
    monkeypatch.setattr(app.api, "roms_by_id", by_id)


def test_the_copy_here_stands_for_a_search_s_result_only_when_the_search_finds_it(app, rb, monkeypatch):
    _put("gbc", "Adipiscing Alley (Japan)")
    s = rb.SearchScreen(app)
    app.push(s)
    s.kb.type_text("adipiscing alley")
    s.pending_at = 1
    s.live_preview()
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (Japan)"]     # found too: it stands for it
    scr = rb.GameListScreen(app, "Search", search="adipiscing alley")
    app.push(scr)
    assert _stems(scr) == ["Adipiscing Alley (Japan)"]
    _renamed(app, monkeypatch, "Adipiscing Alley (Japan)", "Lorem Lane")     # the copy here is one the search doesn't find
    s.pending_at = 1
    s.live_preview()
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (USA)"]
    scr = rb.GameListScreen(app, "Search", search="adipiscing alley")
    app.push(scr)
    assert _stems(scr) == ["Adipiscing Alley (USA)"]
    scr.enter()                                               # and looking at the box again keeps to it
    assert _stems(scr) == ["Adipiscing Alley (USA)"]
    # words in the file's name count as found, accents and case aside; no words: the other filters alone
    import rbui.screens.games as games
    keeps = games.search_keeps("alléy JAPAN")
    assert keeps({"name": "Adipiscing Alley", "fs_name": "Adipiscing Alley (Japan).gbc"})
    assert not keeps({"name": "Adipiscing Alley", "fs_name": "Adipiscing Alley (USA).gbc"})
    assert games.search_keeps("") is None and games.search_keeps("alley", False) is False


def test_a_look_at_the_box_that_answers_late_never_undoes_a_newer_one(app, rb, monkeypatch):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    assert _stems(scr, 2) == PICKS[:2]
    late = []
    now = app.bg
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: late.append((fn, done)))
    _put("gbc", "Adipiscing Alley (Japan)")                   # another version lands: RomM is asked for it…
    scr.fresh_entries()
    assert len(late) == 1 and scr.items[0]["fs_name_no_ext"] == PICKS[0]
    fn, done = late[0]
    answer = fn()                                             # (RomM answered for the box as it was)
    _put("gbc", "Adipiscing Alley (USA)")                     # …and RomM's pick lands before the answer is in
    scr.fresh_entries()
    assert len(late) == 1                                     # (the pick is here: nothing to ask)
    done(answer)                                              # the older answer
    assert scr.items[0]["fs_name_no_ext"] == PICKS[0] and scr.stands == {}
    monkeypatch.setattr(app, "bg", now)


def test_searchs_top_matches_take_the_newest_look_not_the_last_to_answer(app, rb, monkeypatch):
    s = rb.SearchScreen(app)
    app.push(s)
    s.kb.type_text("adipiscing alley")
    s.pending_at = 1
    s.live_preview()
    late = []
    now = app.bg
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: late.append((fn, done)))
    s.enter()
    s.live_preview()                                          # asked again; no answer yet
    first = late[0][0]()
    _put("gbc", "Adipiscing Alley (Japan)")
    s.enter()                                                 # back from the match's page: asked again
    s.live_preview()
    late[1][1](late[1][0]())
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (Japan)"]
    late[0][1](first)                                         # the first look answers last
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (Japan)"]
    monkeypatch.setattr(app, "bg", now)


def test_romm_s_pick_a_row_stood_for_goes_when_the_row_is_dropped_far_from_the_cursor(app, rb, monkeypatch):
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    app.push(scr)
    monkeypatch.setattr(rb.GameListScreen, "KEEP_ROWS", 60)
    scr.items = [{"id": 1000 + i, "name": "g%d" % i} for i in range(600)]
    scr.stands = {1003: {"id": 1}, 1590: {"id": 2}}
    scr.sel = 590
    scr.forget_far()
    assert scr.items[3] is None and scr.items[590] is not None and scr.stands == {1590: {"id": 2}}


def test_a_page_asked_before_a_download_landed_and_answering_after_shows_the_copy_that_s_here(app, rb, monkeypatch):
    """The list looked at the box when the download landed, but the page wasn't in yet: its rows
    are looked at again when it comes, not left as RomM's picks for the box as it was."""
    late, now, sig = [], app.bg, [(0, 0, 0)]
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: late.append((fn, done)))
    scr = rb.GameListScreen(app, "GBC", platform=_gbc(app))
    monkeypatch.setattr(scr, "queue_sig", lambda: sig[0])
    app.push(scr)
    scr.ensure(0)
    fn, done = late.pop(0)
    answer = fn()                                             # (RomM answered for the box as it was)
    _put("gbc", "Adipiscing Alley (Japan)")
    sig[0] = (1, 0, 1)                                        # a download landed…
    scr.check_box_changed()                                   # …and the list looked: no row is loaded yet
    done(answer)                                              # the page, asked before it
    while late:
        fn, done = late.pop(0)
        done(fn())
    assert [r["fs_name_no_ext"] for r in scr.items[:2]] == ["Adipiscing Alley (Japan)", PICKS[1]]
    monkeypatch.setattr(app, "bg", now)


def test_searchs_top_matches_asked_before_a_download_landed_are_looked_for_again(app, rb, monkeypatch):
    s = rb.SearchScreen(app)
    app.push(s)
    s.kb.type_text("adipiscing alley")
    late, now = [], app.bg
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: late.append((fn, done)))
    s.pending_at = 1
    s.live_preview()
    fn, done = late.pop(0)
    answer = fn()
    _put("gbc", "Adipiscing Alley (Japan)")
    app.downloader.jobs.append(rommlib.Job({"id": 1, "name": "x"}, "gbc"))       # (the queue changed meanwhile)
    done(answer)
    monkeypatch.setattr(app, "bg", now)
    assert s.pending_at
    s.live_preview()
    assert [r["fs_name_no_ext"] for r in s.preview] == ["Adipiscing Alley (Japan)"]
