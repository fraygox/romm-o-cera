"""Every screen holds its text in the long languages: the main screens drawn in German, Spanish
and Russian (which the app's own fonts draw) with the fit check on (ROMM_BROWSER_FIT=1,
rbui/draw.py) show none of the app's text cut short, pushed off the hint bar, past its edge or
over other text, except where a translation is longer than a place that can't grow (build/
i18n/too-long.json lists those for the translators: tools/fit_report.py). A row's line that's
cut while the row isn't focused is fine: it slides when it is."""
import json
import os
import subprocess
import sys

import pytest

SCENES = ("home,home-rail,game-list,game-page,downloads,on-this-box,settings,settings-theme,welcome-language,"
          "welcome-server,confirm-long-verb,whats-new,on-this-box-space,bios")

@pytest.fixture
def fonts(rb, monkeypatch):
    import pygame
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    f = rb.Fonts()
    monkeypatch.setitem(rb.draw.FONTS, "f", f)
    return f


# (language, translation drawn) that's too long for a place that can't grow; translators have it
TOO_LONG = set()


@pytest.mark.parametrize("lang", ["de", "es", "ru"])
def test_the_main_screens_hold_their_text_in_long_languages(tmp_path, lang):
    pytest.importorskip("pygame")
    from conftest import APP
    env = dict(os.environ, ROMM_BROWSER_FIT="1", ROMM_BROWSER_LANG=lang)
    r = subprocess.run([sys.executable, os.path.join(APP, "tools", "shots.py"), str(tmp_path), "--styles", "xbox",
                        "--scenes", SCENES], capture_output=True, text=True, timeout=300, env=env)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    with open(tmp_path / "fit.json", encoding="utf-8") as f:
        found = json.load(f)["found"]
    bad = sorted({(n["scene"], n["kind"], n["text"], n.get("other") or n["where"]) for n in found
                  if n["kind"] != "slides" and (lang, n["text"]) not in TOO_LONG})
    assert not bad, "\n".join(map(repr, bad))
    # the rail and Settings' values never need sliding: they make room
    slid = sorted({(n["scene"], n["text"]) for n in found
                   if n["kind"] == "slides" and ("pill" in (n.get("via") or "") or "draw_value" in n["where"])})
    assert not slid, slid


LARGER = SCENES + ",theme-picker,collections-browse,collections-kept,music-shelves,music-mix,bulk-list-too-big,url-edit"


@pytest.mark.parametrize("size", ["large", "xlarge"])
@pytest.mark.parametrize("lang", ["en", "de", "ru"])
def test_the_main_screens_hold_their_text_at_larger_text_sizes(tmp_path, size, lang):
    """Settings, Appearance, Text size: at Large and Extra large the same screens show none of
    the app's text cut, pushed off the hint bar, past its edge or over other text. What's too
    long for its place slides (or steps down a size) instead."""
    pytest.importorskip("pygame")
    from conftest import APP
    env = dict(os.environ, ROMM_BROWSER_FIT="1", ROMM_BROWSER_LANG=lang, ROMM_BROWSER_TEXT_SIZE=size)
    r = subprocess.run([sys.executable, os.path.join(APP, "tools", "shots.py"), str(tmp_path), "--styles", "xbox",
                        "--scenes", LARGER], capture_output=True, text=True, timeout=300, env=env)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    with open(tmp_path / "fit.json", encoding="utf-8") as f:
        found = json.load(f)["found"]
    bad = sorted({(n["scene"], n["kind"], n["text"], n.get("other") or n["where"]) for n in found
                  if n["kind"] != "slides" and (lang, n["text"]) not in TOO_LONG})
    assert not bad, "\n".join(map(repr, bad))


def test_the_fit_check_finds_cut_and_overlapping_text(isolated, rb, monkeypatch):
    """The check itself: a label cut with "…", one drawn over another, and RomM's text left alone."""
    import pygame
    import rommlib
    monkeypatch.setitem(rommlib.FIT_CHECK, "on", True)
    monkeypatch.setattr(rb.theme, "K", 1.0)
    pygame.init()
    fonts = rb.Fonts()
    c = pygame.Surface((rb.W, rb.H))
    rb.draw.fit_frame()
    mine = rommlib.tr("Settings")
    rb.text(c, fonts.body, mine, (10, 10), maxw=20)                       # cut
    rb.text(c, fonts.body, "A RomM game name far too long", (10, 50), maxw=20)       # RomM's: not ours to fit
    rb.text(c, fonts.body, mine, (10, 100))
    rb.text(c, fonts.body, "Overlapping", (14, 102))                      # on top of it
    rb.marquee(c, fonts.body, rommlib.tr("Download my backlog"), (10, 150), maxw=30, focused=False)
    kinds = [(n["kind"], n["text"]) for n in rb.draw.FIT["notes"]]
    assert ("cut", "Settings") in kinds and ("slides", "Download my backlog") in kinds
    assert not any("RomM game" in t for _k, t in kinds)
    assert [(s, o) for s, o, _w, _d in rb.draw.fit_overlaps()] == [("Settings", "Overlapping")]
    rb.draw.fit_frame()
    monkeypatch.setitem(rommlib.FIT_CHECK, "on", False)
    assert rommlib.tr("Settings") == "Settings"
    rb.text(c, fonts.body, "Settings", (10, 10), maxw=20)
    assert rb.draw.FIT["notes"] == [] and rb.draw.FIT["frame"] == []       # off: nothing kept


def test_text_in_a_taller_fallback_font_keeps_the_line_and_pushes_the_next_one_down(rb, fonts, monkeypatch):
    """CJK comes from a fallback font with taller lines than Rubik: drawn alone it still sits on
    Rubik's baseline in Rubik's box, and a layout stepping lines by a constant made for Rubik
    (the fact sheet's label over value) moves the next line down by what the taller font adds."""
    import pygame
    small = fonts.small
    path = rb.draw.FONT_PATH[small]
    tall = pygame.font.Font(path, small.get_height() + 8)    # a fallback whose lines are taller
    monkeypatch.setitem(rb.draw.FONT_PATH, tall, path)
    monkeypatch.setitem(rb.draw.FALLBACK, small, [tall])
    sym = "\u2211"                                          # drawn by the fallback
    monkeypatch.setattr(rb.draw, "_font_for", lambda font, chain, ch: chain[0] if ch == sym and chain else font)
    assert rb.draw.render(small, sym * 3, (255, 255, 255)).get_height() == small.get_height()
    extra = rb.draw.line_extra(small, sym)
    assert extra == (tall.get_height() - small.get_height()) / rb.theme.K > 0
    assert rb.draw.line_extra(small, "Region") == 0
    cells, total = rb.facts_layout(fonts, [("Region", "USA"), (sym, "USA")], 400, cols=1)
    (_l1, [(_v1, y1)], _x1, top1), (_l2, [(_v2, y2)], _x2, top2) = cells
    assert y1 == rb.factsheet.LABEL_H and y2 == rb.factsheet.LABEL_H + extra
    assert top2 - top1 == rb.FACT_ROW and total == 2 * rb.FACT_ROW + extra
