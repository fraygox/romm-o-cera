"""The first-run Welcome's first step: the language, each by its own name, English first and
focused. Choosing one saves it as Settings' Language row does and the rest of Welcome speaks it;
B on the address comes back to it."""
import json
import os
import re

import pytest
import rommlib


@pytest.fixture(autouse=True)
def english_again():
    yield
    rommlib.set_language("en")


def _app(rb, monkeypatch, cfg=None):
    import pygame
    monkeypatch.delenv("ROMM_URL", raising=False)
    monkeypatch.delenv("ROMM_TOKEN", raising=False)
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    with open(rommlib.CONFIG_PATH, "w") as f:
        json.dump(cfg or {}, f)
    pygame.init()
    app = rb.App(None, headless=True)
    app.push(rb.HomeScreen(app))
    return app


def _first_run(rb, monkeypatch):
    app = _app(rb, monkeypatch)
    app.welcome()
    w = app.stack[-1]
    assert isinstance(w, rb.WelcomeScreen)
    return app, w


def test_it_starts_on_the_language_with_english_focused(isolated, rb, monkeypatch):
    app, w = _first_run(rb, monkeypatch)
    assert w.step == rb.LANGUAGE_STEP and not w.text_entry
    assert rommlib.LANGUAGES[0] == ("en", "English") and w.lang_sel == 0
    assert w.hints() == [("A", "Choose"), ("B", "Later")]
    app.draw()


def test_choosing_one_saves_it_and_speaks_it_at_once(isolated, rb, monkeypatch):
    app, w = _first_run(rb, monkeypatch)
    i = rommlib.LANGUAGE_CODES.index("fr")
    for _ in range(i):
        app.dispatch("down")
    assert w.lang_sel == i
    app.dispatch("ok")
    assert w.step == 0 and w.field == "url" and w.text_entry
    assert app.cfg["language"] == "fr" and rommlib.language() == "fr"
    assert json.load(open(rommlib.CONFIG_PATH))["language"] == "fr"
    assert rommlib.load_config()["language"] == "fr"
    assert w.url_kb.primary == rommlib.tr("Connect")        # the keyboard's big key in the new language too
    app.draw()


def test_the_two_columns_move_left_and_right(isolated, rb, monkeypatch):
    app, w = _first_run(rb, monkeypatch)
    n = len(rommlib.LANGUAGES)
    app.dispatch("right")
    assert w.lang_sel == rb.LANG_ROWS                        # the same row, the other column
    app.dispatch("left")
    assert w.lang_sel == 0
    app.dispatch("up")
    assert w.lang_sel == n - 1                               # up from the first: the last
    app.dispatch("left")
    assert w.lang_sel == (n - 1) % rb.LANG_ROWS


def test_back_from_the_address_returns_to_it_and_back_again_is_later(isolated, rb, monkeypatch):
    app, w = _first_run(rb, monkeypatch)
    app.dispatch("ok")                                       # English
    assert w.step == 0 and w.hints()[-1] == ("B", "Back")
    app.dispatch("back")
    assert w.step == rb.LANGUAGE_STEP and app.stack[-1] is w
    app.draw()
    app.dispatch("back")                                     # Later
    assert len(app.stack) == 1 and json.load(open(rommlib.CONFIG_PATH))["welcome_seen"] is True


def test_keeping_english_leaves_the_rest_as_it_was(isolated, rb, monkeypatch):
    app, w = _first_run(rb, monkeypatch)
    app.dispatch("ok")
    assert rommlib.language() == "en" and app.cfg["language"] == "en"
    assert w.step == 0 and w.view == "keys" and w.kb is w.url_kb
    assert w.url_kb.primary == "Connect" and w.code_kb.primary == "Check"
    assert [h for h in w.hints() if h[0] in ("Y", "START")] == [("Y", "Advanced")]   # (Connect: its key)


def test_a_turned_away_token_skips_it(isolated, rb, monkeypatch):
    """Welcome opened for a refused token starts at the code; B goes back to the address, then Later."""
    app = _app(rb, monkeypatch, {"url": "https://romm.example.com"})
    w = rb.WelcomeScreen(app, step=1, rejected=True)
    app.push(w)
    app.draw()
    app.dispatch("back")
    assert w.step == 0 and w.hints()[-1] == ("B", "Later")
    app.dispatch("back")
    assert len(app.stack) == 1


def test_settings_language_row_still_cycles_and_speaks_it(isolated, rb, monkeypatch):
    app = _app(rb, monkeypatch)
    app.push(rb.SettingsScreen(app))
    scr = app.stack[-1]
    scr.sel = next(i for i, it in enumerate(scr.items()) if it[0] == "language")
    app.dispatch("right")
    code = rommlib.LANGUAGE_CODES[1]
    assert app.cfg["language"] == code and rommlib.language() == code
    app.draw()
    app.dispatch("left")
    assert app.cfg["language"] == "en" and rommlib.language() == "en"


def test_a_text_settings_help_beside_its_keyboard_is_as_it_was(rb):
    """field_help() once cut "{A} edits it." out of the row's help: the same English, now its own text."""
    for key in ("url", "token", "pair"):
        assert rb.field_help(key) == re.sub(r"\s*\{A\} edits it\.", "", rb.SETTING_HELP[key])
