"""The spotlight widgets (rbui/widgets/spotlight.py) Home is built on, and the shared pieces
they changed: the body in whole sentences, the one count grammar, the shelf's slots, the
collections opened lately, the Home collections setting, the focus ring and the leading."""
import json

import pytest

import rommlib


@pytest.fixture
def fonts(rb, monkeypatch):
    import pygame
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    f = rb.Fonts()
    monkeypatch.setitem(rb.draw.FONTS, "f", f)
    return f


# ---- whole sentences

def test_the_body_is_whole_sentences_never_a_cut_word(rb, fonts):
    sp = rb.spotlight
    s = "Lorem ipsum dolor sit amet. Consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore."
    assert sp.whole_sentences(fonts.body, s, 2000, 1) == [s]                 # all of it when it fits
    lines = sp.whole_sentences(fonts.body, s, 300, 1)
    assert lines == ["Lorem ipsum dolor sit amet."]                           # cut after a sentence
    assert sp.whole_sentences(fonts.body, "Lorem ipsum dolor sit amet consectetur adipiscing.", 120, 1) == []
    assert not any("…" in ln for n in (1, 2, 3) for ln in sp.whole_sentences(fonts.body, s * 3, 300, n))


def test_a_semicolon_ends_a_sentence_and_an_abbreviation_doesnt(rb, fonts):
    sp = rb.spotlight
    note = "Beat arcade mode on normal; next up, the hard stages and the secret boss at the very end."
    assert sp.whole_sentences(fonts.body, note, 360, 1) == ["Beat arcade mode on normal."]
    s = "Collect gems, e.g. rubies and opals, across many long winding levels. Then rest."
    got = sp.whole_sentences(fonts.body, s, 400, 2)
    assert got and " ".join(got).startswith("Collect gems, e.g. rubies")       # not cut at "e.g."


def test_romms_markdown_and_line_breaks_read_as_one_paragraph(rb):
    assert rb.spotlight.plain("**Lorem** ipsum.\n\nDolor  sit.") == "Lorem ipsum. Dolor sit."


# ---- the count grammar

@pytest.mark.parametrize("here,total,said", [(4, 12, "4 of 12 here"), (0, 12, "0 of 12 here"), (12, 12, "All 12 here"),
                                             (1, 1, "Here"), (0, 0, ""), (1200, 1500, "1,200 of 1,500 here")])
def test_here_count(rb, here, total, said):
    assert rb.spotlight.here_count(here, total) == said


def test_here_sentence(rb):
    hs = rb.spotlight.here_sentence
    assert hs(4, 12) == "4 of 12 on this box"
    assert hs(4, 12, 4 << 30, 100 << 30) == "4 of 12 on this box, the rest is 4.0 GB, it fits"
    assert hs(4, 12, 4 << 30, 1 << 30) == "4 of 12 on this box, the rest is 4.0 GB, more than is free"
    assert hs(12, 12) == "All 12 on this box" and hs(1, 1) == "On this box" and hs(0, 0) == ""
    assert [rb.spotlight.set_mark(h, 12) for h in (0, 4, 12)] == ["absent", "some", "here"]


@pytest.mark.parametrize("count,said", [("1", "1 player"), ("1-2", "1 or 2 players"), ("1-4", "Up to 4 players"),
                                        (None, "")])
def test_players_fact(rb, count, said):
    assert rb.spotlight.players_fact(count) == said


# ---- the shelf

def test_shelf_slots(rb):
    slots = rb.spotlight.shelf_slots
    assert slots(3, 3) == ([("item", 0), ("item", 1), ("item", 2)], None)
    assert slots(3, 3, run_on=20)[1] == 3 and len(slots(3, 3, run_on=20)[0]) == 11    # runs on to fill it
    assert slots(60, 10000)[0][-1] == ("all", 10000) and len(slots(60, 10000)[0]) == 11
    assert slots(11, 11) == ([("item", i) for i in range(11)], None)                  # exactly full: no See all
    assert slots(0, 0, run_on=5) == ([], None)                                        # nothing to run on from


def test_a_shelf_draws_the_focused_tile_last(rb, fonts):
    import pygame
    c = pygame.Surface((rb.W, rb.H))
    order = []
    sh = rb.spotlight.SpotShelf()
    sh.draw(c, None, [("item", i) for i in range(4)], 400, sel=1,
            tile=lambda c_, slot, r, on: order.append((slot[1], on)))
    assert order == [(0, False), (2, False), (3, False), (1, True)]
    assert sh.index_at(sh.rects[2][1].center) == 2


def test_the_tab_row_returns_a_rect_for_each_tab(rb, fonts):
    import pygame
    c = pygame.Surface((rb.W, rb.H))
    rects = rb.spotlight.tab_row(c, fonts, 440, [("a", "Lorem", ""), ("b", "Ipsum", "3")], "a", "Dolor sit")
    assert set(rects) == {"a", "b"} and rects["a"].right < rects["b"].left


# ---- collections opened lately

def test_recently_opened_collections_newest_first_per_server(isolated):
    a, b = "http://romm.example", "http://other.example"
    assert rommlib.recent_collections(a) == []
    rommlib.note_collection_opened("collection_id", 7, a, now=1)
    rommlib.note_collection_opened("virtual_collection_id", "genre-rpg", a, now=2)
    rommlib.note_collection_opened("collection_id", 7, a, now=3)                 # again: first, once
    rommlib.note_collection_opened("collection_id", 9, b, now=4)
    assert rommlib.recent_collections(a) == [("collection_id", 7), ("virtual_collection_id", "genre-rpg")]
    assert rommlib.recent_collections(b) == [("collection_id", 9)]


def test_recently_opened_keeps_a_bounded_list_and_survives_a_bad_file(isolated):
    import os
    for i in range(rommlib.RECENT_KEEP + 10):
        rommlib.note_collection_opened("collection_id", i, "s", now=i)
    got = rommlib.recent_collections("s")
    assert len(got) == rommlib.RECENT_KEEP and got[0] == ("collection_id", rommlib.RECENT_KEEP + 9)
    with open(rommlib.recent_path(), "w") as f:
        f.write("{not json")
    assert rommlib.recent_collections("s") == []
    with open(rommlib.recent_path(), "w") as f:
        json.dump({"s": [["collection_id"], 5, ["collection_id", 3, 1]]}, f)
    assert rommlib.recent_collections("s") == [("collection_id", 3)]
    assert os.path.basename(rommlib.recent_path()) == "recent-collections.json"


# ---- the Home collections setting

def test_the_home_collections_setting(isolated, rb):
    assert rommlib.DEFAULT_CONFIG["home_collections"] == "recent"
    cfg = dict(rommlib.DEFAULT_CONFIG)
    show = rb.SettingsScreen.SHOW["homecolls"]
    assert show(cfg) == "Recently opened"
    cfg["home_collections"] = "favourites"
    assert show(cfg) == "Favourites first"
    rommlib.save_config(dict(rommlib.DEFAULT_CONFIG, home_collections="bogus"))
    assert rommlib.load_config()["home_collections"] == "recent"                 # a bad value: the default


# ---- the shared pieces

def test_the_focus_ring_sits_outside_the_art_with_a_bg_line(rb, monkeypatch):
    import pygame
    calls = []
    rb.patch(monkeypatch, "rrect", lambda c, col, r, radius=0, width=0: calls.append((col, pygame.Rect(r), width)))
    art = pygame.Rect(100, 100, 88, 117)
    rb.tiles.focus_ring(None, art)
    (bg, inner, w1), (acc, outer, w2) = calls
    assert bg == rb.theme.BG and acc == rb.theme.ACCENT and (w1, w2) == (rb.tiles.RING_GAP, rb.tiles.RING_W)
    assert inner == art.inflate(2, 2) and outer == art.inflate(10, 10)        # 1 px of BG, then 4 of focus


@pytest.mark.parametrize("size,scale", [("default", 1.0), ("large", 1.15), ("xlarge", 1.3)])
def test_wrapped_text_steps_with_air_at_every_text_size(rb, monkeypatch, size, scale):
    import pygame
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    rb.theme.set_text_size(size)
    try:
        f = rb.Fonts()
        for font in (f.tiny, f.small, f.body, f.row, f.h3):
            step = rb.leading(font)
            assert step >= font.get_height() + 1                                  # never touching
            assert step >= rb.draw.FONT_PT[font] * 1.3 - 1e-6
        assert rb.leading(f.body, 28) == max(rb.theme.T(28), rb.leading(f.body))
    finally:
        rb.theme.set_text_size("default")


# ---- state marks: shapes, not colours

def test_every_state_mark_is_its_own_shape_even_in_one_colour(rb, monkeypatch):
    """Each state (here, absent, part here, downloading, waiting, paused, failed, no system) reads
    without colour: drawn with every colour the same, no two marks leave the same pixels."""
    import pygame
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 2.0)
    for k in ("GREEN", "RED", "AMBER", "BLUE", "DIM", "FAINT", "LINE", "TEXT"):
        monkeypatch.setattr(rb.theme, k, (255, 255, 255))
    monkeypatch.setattr(rb.theme, "BG", (0, 0, 0))
    seen = {}
    kinds = [k for k in rb.spotlight.STATE_MARKS if k != "warn"]        # (warn: failed's shape in AMBER)
    for kind in kinds:
        surf = pygame.Surface((40, 40))
        surf.fill((0, 0, 0))
        rb.spotlight.state_mark(surf, kind, (10, 10), 7, frac=0.5 if kind == "busy" else None)
        seen[kind] = pygame.image.tobytes(surf, "RGB")
    for a in kinds:
        for b in kinds:
            if a < b:
                assert seen[a] != seen[b], (a, b)


def test_a_game_not_here_says_how_to_get_it(rb, monkeypatch):
    """Home and lists: A opens the page "to download"; the state line says what downloading takes."""
    sp = rb.spotlight

    class App:
        def rom_bytes(self, rom):
            return 512 * 1024
    monkeypatch.setattr(sp, "_game_case", lambda app, rom, status=None: ("missing", "nes", None, 0))
    assert sp.a_verb(App(), {}) == "Open to download"
    assert sp.game_mark(App(), {}, free=10 << 30) == ("absent", "Not on this box: 512 KB to download, 10.0 GB free",
                                                         None)
    assert sp.game_mark(App(), {}, free=100)[1] == "Not on this box: 512 KB to download, more than the 100 B free here"


def test_home_counts_the_games_on_this_box_as_on_this_box_does(rb, tmp_path):
    """One number: a multi-disc set is one game, a record whose files are gone is none."""
    a, b = tmp_path / "a.chd", tmp_path / "b1.chd"
    a.write_bytes(b"x")
    b.write_bytes(b"x")
    g = {"id": 9, "rom_ids": [2, 3], "base": "B"}
    snap = {"1": {"paths": [str(a)]}, "2": {"paths": [str(b)], "group": g}, "3": {"paths": [str(b)], "group": g},
            "4": {"paths": [str(tmp_path / "gone.chd")]}}
    from rbui.screens.box_data import box_game_count
    assert box_game_count(snap) == 2


# ---- state marks: big enough to read, and each its own shape

@pytest.mark.real_text
def test_state_marks_are_14_px_and_each_a_shape_of_its_own(rb, monkeypatch):
    """At Default every state mark is at least 14 px across at 720p (larger with the text), and
    no two marks are the same shape: compared as ink masks (colour left out, as a colour-blind
    reader sees them), every pair differs in a good part of its ink."""
    import pygame
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    rb.theme.set_text_size("default")
    sp = rb.spotlight
    masks = {}
    for mark in sp.STATE_MARKS:
        c = pygame.Surface((40, 40))
        c.fill(rb.theme.BG)
        sp.state_mark(c, mark, (20, 20), frac=0.5)
        m = pygame.mask.from_threshold(c, rb.theme.BG, (6, 6, 6, 255))
        m.invert()
        box = m.get_bounding_rects()
        assert box, mark
        r = box[0].unionall(box[1:]) if len(box) > 1 else box[0]
        assert min(r.width, r.height) >= 14, (mark, r)
        masks[mark] = m
    names = list(masks)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            both = masks[a].overlap_area(masks[b], (0, 0))
            union = masks[a].count() + masks[b].count() - both
            assert union - both >= 0.15 * union, (a, b)         # a good part of the ink differs
    rb.theme.set_text_size("xlarge")
    c = pygame.Surface((40, 40))
    c.fill(rb.theme.BG)
    sp.state_mark(c, "absent", (20, 20))
    m = pygame.mask.from_threshold(c, rb.theme.BG, (6, 6, 6, 255))
    m.invert()
    assert m.get_bounding_rects()[0].width >= 17                 # it grows with the text
    rb.theme.set_text_size("default")


def test_a_covers_state_badge_is_as_large_as_a_lists_mark(rb, monkeypatch):
    """The Covers look's here tick and failed mark are at least the lists' mark size, scaled
    with the text, on a dark halo so they read on any art."""
    import pygame
    for size in ("default", "xlarge"):
        monkeypatch.setattr(rb.theme, "TEXT_SCALE", rb.theme.TEXT_SCALES[size])
        assert rb.tiles.cover_badge_r(pygame.Rect(0, 0, 74, 99)) >= rb.spotlight.mark_r()
