"""Sound style: Classic is the sounds the app always had, to the byte, and a
box that never picks a style keeps them."""
import hashlib
import json
import os

import pytest

import rommlib

# sha256 (first 16) of each sound's WAV as v0.18.0 made it
CLASSIC_WAVS = {
    "move": "987a1e6c4e403dbb", "page": "a669301bc2317282", "ok": "729733c8deb70f1b",
    "back": "3574b9ef1ee94a3b", "toggle": "ba5d45630802e210", "deny": "15a352b8e929001e",
    "queued": "3ae3156e5a090367", "done": "f0107d86d018aa03", "reveal": "f2c99ce2866b60e2",
}


def digest(spec, rb):
    return hashlib.sha256(rb.sfx.Sfx._wav(*spec).getvalue()).hexdigest()[:16]


def test_classic_is_the_sounds_the_app_always_had(rb):
    assert rb.Sfx.SPEC is rb.sfx.CLASSIC and list(rb.sfx.STYLES)[0] == "classic"
    assert {k: digest(v, rb) for k, v in rb.Sfx.spec("classic").items()} == CLASSIC_WAVS
    assert rb.Sfx.spec("no such style") == rb.Sfx.spec("classic") == rb.Sfx.spec(None)


def test_a_config_without_a_style_is_classic(isolated):
    assert rommlib.DEFAULT_CONFIG["sound_style"] == "classic"
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    with open(rommlib.CONFIG_PATH, "w") as f:               # a v0.18.0 file: no sound_style
        json.dump({"sounds": "quiet", "popup_sounds": "off", "config_version": 2}, f)
    cfg = rommlib.load_config()
    assert (cfg["sound_style"], cfg["sounds"], cfg["popup_sounds"]) == ("classic", "quiet", "off")
    for junk in ("retired-style", 7, None, ["glass"]):      # a style a later version dropped, or a typo
        with open(rommlib.CONFIG_PATH, "w") as f:
            json.dump({"sound_style": junk, "sounds": "quiet"}, f)
        cfg = rommlib.load_config()
        assert cfg["sound_style"] == "classic" and cfg["sounds"] == "quiet"


def test_every_style_is_whole_and_short(rb, monkeypatch):
    assert tuple(rb.sfx.STYLES) == rommlib.SOUND_STYLES == rommlib.SETTING["sound_style"].choices
    for key, (name, sounds) in rb.sfx.STYLES.items():
        assert name and set(sounds) <= set(rb.sfx.CLASSIC), key
        spec = rb.Sfx.spec(key)
        assert list(spec) == list(rb.sfx.CLASSIC)           # a sound for every moment, in the channels' order
        for snd, s in spec.items():
            pcm = rb.Sfx._samples(*s)
            assert 200 < len(pcm) < 44100 * 0.7, (key, snd)                 # a click or a chime, never a tune
            assert 0.01 < max(abs(v) for v in pcm) / 32767 <= 0.25, (key, snd)   # heard, and no louder than Classic's league
            assert rb.Sfx._samples(*s) == pcm, (key, snd)                   # the same sound every start
    monkeypatch.setitem(rb.sfx.STYLES, "half", ("Half", {"move": ((500,), 20, 0.1, "square")}))
    assert rb.Sfx.spec("half")["done"] == rb.sfx.CLASSIC["done"]            # what a style leaves out is Classic's
    assert rb.Sfx.spec("half")["move"][3] == "square"


def test_the_app_makes_the_chosen_style_and_survives_no_audio(rb, monkeypatch):
    sfx = rb.Sfx("normal", "normal", "glass")
    if sfx.ready:
        assert sfx.style == "glass" and set(sfx.sounds) == set(rb.sfx.CLASSIC)
        sfx.set_style("gone")
        assert sfx.style == "classic"
        sfx.play("ok")
    old = rb.Sfx("quiet")                                    # called as v0.18.0 called it
    assert old.level == 0.4 and old.style in ("classic", None)
    monkeypatch.setattr(rb.sfx.pygame.mixer, "get_init", lambda: (_ for _ in ()).throw(RuntimeError("no audio")))
    mute = rb.Sfx("normal", "normal", "arcade")
    assert mute.sounds == {} and mute.style is None
    mute.set_style("wood")
    mute.play("ok")                                          # silent, never raises


@pytest.fixture
def ui(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.push(rb.HomeScreen(app))
    st = rb.SettingsScreen(app)
    app.push(st)
    yield app, st
    rb.apply_theme("default")


def test_the_row_steps_through_the_styles_and_plays_each(ui, rb):
    app, st = ui
    said = []
    app.sfx.set_style = lambda s: said.append(("style", s))
    app.sfx.play = lambda name, popup=False: said.append(name)
    st.sel = next(i for i, it in enumerate(st.items()) if it[0] == "soundstyle")
    assert st.current()[1] == "Sounds" and st.items()[st.sel][2] == "Classic"
    st.action("right")
    assert app.cfg["sound_style"] == "arcade" and said == [("style", "arcade"), "ok"]
    assert rommlib.load_config()["sound_style"] == "arcade"
    st.action("left")
    assert app.cfg["sound_style"] == "classic" and said[-2:] == [("style", "classic"), "ok"]
    st.action("left")                                        # wraps to the last one
    assert app.cfg["sound_style"] == rommlib.SOUND_STYLES[-1]
