"""Game titles and descriptions come in every script: each character is drawn
in the first font that has it (Rubik, then the box's fallbacks), never as a
missing-glyph box when a font on the box has it. Batocera's own fonts aren't
in the test image; pygame's bundled FreeSans stands in for a fallback."""
import os

import pytest


@pytest.fixture
def fonts(rb, monkeypatch):
    import pygame
    pygame.font.init()
    rubik = os.path.join(rb.APP_DIR, "fonts", "Rubik-Regular.ttf")
    free = os.path.join(os.path.dirname(pygame.__file__), pygame.font.get_default_font())
    monkeypatch.setattr(rb.draw, "_HAS", {})
    main, fb = pygame.font.Font(rubik, 20), pygame.font.Font(free, 20)
    rb.FONT_PATH.update({main: rubik, fb: free})
    rb.FALLBACK[main] = [fb]
    yield rb, main, fb, free
    rb.FALLBACK.pop(main, None)


def test_a_missing_glyph_is_told_from_a_real_one(fonts):
    rb, main, fb, free = fonts
    rubik = rb.FONT_PATH[main]
    assert rb._has_glyph(rubik, "A") and rb._has_glyph(rubik, "é") and rb._has_glyph(rubik, "ﬁ")   # ﬁ
    assert not rb._has_glyph(rubik, "Λ")                                   # Λ: Rubik has no Greek
    assert rb._has_glyph(free, "Λ") and not rb._has_glyph(free, "\U0001f938")
    assert rb._has_glyph(rubik, "́")                                      # a combining mark: no box


def test_each_character_goes_to_the_first_font_that_has_it(fonts):
    rb, main, fb, _ = fonts
    assert rb._runs(main, "Darius Plus") == [(main, "Darius Plus")]
    assert rb._runs(main, "Garfield ﬁ") == [(main, "Garfield ﬁ")]   # Rubik has the ligature
    assert rb._runs(main, "Λ Core") == [(fb, "Λ"), (main, " Core")]
    assert rb._runs(main, "Hyper \U0001f938") == [(main, "Hyper \U0001f938")]   # no font has it: Rubik's box
    img = rb.render(main, "Λ Core α", (255, 255, 255))
    assert img.get_height() == main.get_height()
    assert abs(rb.measure(main, "Λ Core α") * rb.K - img.get_width()) <= 1


def test_the_korean_font_is_used_for_hangul_only(fonts, monkeypatch):
    """Its other glyphs don't match Rubik (an emoji drew as a wrong symbol)."""
    rb, main, fb, free = fonts
    monkeypatch.setattr(rb.draw, "HANGUL_FONTS", [free])
    assert not rb._has_glyph(free, "Λ") and rb._runs(main, "Λ") == [(main, "Λ")]
    assert rb._runs(main, "한") == [(main, "한")]      # FreeSans has no Hangul either


def test_without_fallback_fonts_text_still_draws(rb):
    import pygame
    pygame.font.init()
    f = pygame.font.Font(os.path.join(rb.APP_DIR, "fonts", "Rubik-Regular.ttf"), 20)
    assert rb._runs(f, "배틀 Λ") == [(f, "배틀 Λ")]   # never made by Fonts: as is
    assert rb.render(f, "배틀", (255, 255, 255)).get_width() > 0


def test_hangul_comes_from_the_korean_font_before_another_that_claims_it(fonts, monkeypatch):
    """Droid (the CJK fallback, before the Korean font) has some Hangul syllables and draws
    several wrong: 감 as 가 and a loose ㅁ."""
    rb, main, fb, free = fonts
    import pygame
    medium = os.path.join(rb.APP_DIR, "fonts", "Rubik-Medium.ttf")
    korean = pygame.font.Font(medium, 20)
    rb.FONT_PATH[korean] = medium
    monkeypatch.setattr(rb.draw, "HANGUL_FONTS", [medium])
    rb.draw._HAS.update({(rb.FONT_PATH[main], "감"): False, (free, "감"): True, (medium, "감"): True,
                         (free, "日"): True, (medium, "日"): False})
    assert rb.draw._font_for(main, [fb, korean], "감") is korean
    assert rb.draw._font_for(main, [fb, korean], "日") is fb


def test_a_cjk_sentence_wraps_between_characters_and_keeps_numbers_and_words_whole(fonts):
    """whole_words keeps a Latin word whole (or cuts it with "…"), but a CJK run has no spaces: it
    breaks between characters, never inside "RomM" or "542.5 MB", and no line starts with 、 or 。"""
    rb, main, fb, free = fonts
    s = "Amber Rallyを削除します。約542.5 MB空きます。すべてのファイルがroms/から削除され、RomMのセーブは保持されます。"
    for width in (120, 160, 200, 260, 330):
        lines = rb.draw.wrap(main, s, width, whole_words=True)
        assert "".join(lines).replace(" ", "") == s.replace(" ", ""), (width, lines)    # nothing cut
        assert all(rb.measure(main, ln) <= width for ln in lines), (width, lines)
        assert all(ln[0] not in "、。" for ln in lines), (width, lines)
        joined = "\n".join(lines)
        assert "Rom\nM" not in joined and "542.5\nMB" not in joined and "542\n" not in joined, (width, lines)
    assert rb.draw.join_lines(["すべてのファイ", "ルが", "Amber", "Rally"]) == "すべてのファイルが Amber Rally"


def test_korean_wraps_by_words(fonts):
    """Korean puts spaces between its words: it wraps there, never inside one (검|사에서)."""
    rb, main, fb, free = fonts
    s = "확인이 필요한 게임 2개: 손상 1개, 1개가 RomM과 다릅니다. 검사에서 할 일을 안내합니다."
    for width in (150, 220, 300):
        lines = rb.draw.wrap(main, s, width, whole_words=True)
        assert " ".join(lines) == s, (width, lines)
    assert rb.draw.join_lines(["다릅니다.", "검사에서"]) == "다릅니다. 검사에서"
