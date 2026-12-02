"""Text from RomM as ES can show it (rb_finalize.es_text): what its fonts have no glyph for is
replaced or left out, and everything they have stays as it is."""
import unicodedata

import pytest

import rommlib
import rb_finalize
from test_es_media import rom_54
from rb_finalize import es_text


@pytest.mark.parametrize("text", [
    "Plain ASCII, (USA) [!] & <b>",
    "café ß Łódź İstanbul",
    "“Quotes” ‘and’ — dashes – … • bullets ™ ® © × ½ € №",
    "Привет, мир",                                         # Cyrillic
    "テスト！ ～漢字・「」　",                  # Japanese
    "한국어", "مرحبا می‌خواهم", "שלום",
    "हिन्दी ไทย",                                          # no glyphs, but words: kept
    "★ ☆ ♥ ♪ → ■ ○ ① ∞ ✓", "One.\n\n  Two.\tThree.",
    " starts and ends with a space é ", "a b",
])
def test_what_es_draws_is_left_alone(text):
    assert es_text(text) == text


@pytest.mark.parametrize("text, want", [
    ("One.\r\nTwo.\rThree.", "One.\nTwo.\nThree."),
    ("Great \U0001f3ae game", "Great game"),
    ("\U0001f525 Hot!", "Hot!"),
    ("Hot \U0001f525\U0001f525", "Hot"),
    ("Family \U0001f468‍\U0001f469‍\U0001f467 fun", "Family fun"),
    ("I ❤️ it", "I ♥ it"),
    ("✔ done ✘ not ⭐", "✓ done ✗ not ★"),
    ("a ★\U0001f525 b", "a ★ b"),
    ("ﬁnal oﬀer", "final offer"),
    ("\U0001d400\U0001d401", "AB"),
    ("café", "café"),
    ("It\x92s \x93so\x94\x85", "It’s “so”…"),
    ("a\x81b\x9d", "ab"),
    ("the \xef\xac\x81eld", "the field"),                  # UTF-8 read as Windows-1252, from real descriptions
    ("or else!\xe2\u20ac\x9d and", "or else!\u201d and"),
    ("caf\xe9\x92s", "caf\xe9\u2019s"),
    ("﻿Soft­hyphen​", "Softhyphen"),
    ("flag here", "flag here"),
    ("a b", "a\nb"),
    ("\U0001f3ae", "\U0001f3ae"),                       # nothing else: kept, never an empty name
])
def test_what_es_cant_draw_is_replaced_or_left_out(text, want):
    assert es_text(text) == want
    assert es_text(want) == want                        # and stays so: nothing is sent again for it


def test_every_look_alike_is_one_es_draws():
    for c in rb_finalize._ALIKE.values():
        assert c in "-\n" or ord(c) in rb_finalize._DRAWN, hex(ord(c))


def test_no_letter_of_any_script_is_lost():
    for o in range(0xa0, 0x30000):
        c = chr(o)
        if unicodedata.category(c)[0] == "L" and not 0x1d400 <= o <= 0x1d7ff and not 0xfb00 <= o <= 0xfb06:
            assert es_text("x" + c) == unicodedata.normalize("NFC", "x" + c), hex(o)


def test_an_entrys_text_goes_to_es_cleaned():
    e = dict(rommlib.gamelist_entry(rom_54(), "nes", ["/x"]), name="Lorem \U0001f3ae Mages", desc="A\r\nB ✔",
             genres=["Puzzle \U0001f9e9"])
    f = rb_finalize.entry_fields(e)
    assert (f["name"], f["desc"], f["genre"]) == ("Lorem Mages", "A\nB ✓", "Puzzle")
