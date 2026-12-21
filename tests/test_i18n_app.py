"""The app in another language: what it decides stays the same as in English, only the words
change. A throwaway Polish catalog (a few strings, each marked « », built here with tools/i18n.py)
stands in for real translations, so these tests don't depend on what a translator wrote."""
import importlib.util
import os
import sys
import time

import pytest

import conftest

import rommlib

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("i18n_tool", os.path.join(HERE, "..", "tools", "i18n.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

WORDS = {"On": "«Wł»", "Off": "«Wył»", "Not available": "«Niedostępne»", "%(on)d of %(total)d on": "«%(on)d z %(total)d wł»",
         "Online · %s": "«Połączono · %s»", "Online": "«Połączono»", "Offline": "«Offline»",
         "Queued again: %s": "«Ponownie w kolejce: %s»", "Ready: %s": "«Gotowe: %s»",
         "Ready to play": "«Gotowe do gry»", "Ready to play, but %s": "«Gotowe do gry, ale %s»",
         "%(error)s Retrying in %(seconds)d s.": "«%(error)s Ponowna próba za %(seconds)d s.»", "Waiting to unpack": "«Czeka na rozpakowanie»",
         "Unpacking": "«Rozpakowywanie»", "Queued": "«W kolejce»", "Downloading": "«Pobieranie»"}
PLURALS = {("Queued %s download again", "Queued %s downloads again"): ["«%s pobranie»", "«%s pobrania»", "«%s pobrań»"],
           ("{:,} game", "{:,} games"): ["«{:,} gra»", "«{:,} gry»", "«{:,} gier»"]}


@pytest.fixture
def polish(tmp_path, monkeypatch):
    """A function that switches to the throwaway catalog (English again after the test)."""
    monkeypatch.delenv("ROMM_BROWSER_LANG", raising=False)
    entries = {(None, k, None): [v] for k, v in WORDS.items()}
    entries.update({(None, one, many): forms for (one, many), forms in PLURALS.items()})
    d = tmp_path / "locale" / "pl" / "LC_MESSAGES"
    d.mkdir(parents=True)
    (d / (tool.DOMAIN + ".mo")).write_bytes(tool.mo_bytes("pl", entries))
    monkeypatch.setattr(rommlib._i18n, "locale_dir", lambda: str(tmp_path / "locale"))
    yield lambda: rommlib.set_language("pl")
    rommlib.set_language("en")


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    a = rb.App(None, headless=True)
    conftest.no_worker(a)
    a.input.names = lambda: ["Xbox Wireless Controller"]
    a.spawned, a.chimes = [], []
    monkeypatch.setattr(a, "spawn_helper", lambda name: a.spawned.append(name))
    monkeypatch.setattr(a.sfx, "play", lambda name, popup=False: a.chimes.append(name))
    yield a
    rb.apply_theme("default")


def test_a_plural_takes_the_languages_own_form(polish):
    polish()
    assert [rommlib.trn("{:,} game", "{:,} games", n).format(n) for n in (1, 3, 5, 22, 25)] == \
        ["«1 gra»", "«3 gry»", "«5 gier»", "«22 gry»", "«25 gier»"]
    assert rommlib.tr("Not in the catalog") == "Not in the catalog"          # English where it has none


def test_settings_counts_the_same_switches_on_in_another_language(app, rb, polish):
    """The hub's "N of M on" counts switches by their state, never by the word On."""
    st = rb.SettingsScreen(app)
    app.push(st)
    counted = [(title, rows) for _h, title, rows in st.sections() if st.SECTIONS[title][1] is None]
    assert counted
    english = [st.headline(title, rows) for title, rows in counted]
    assert all(" of " in h and h.endswith(" on") for h in english)
    polish()
    assert [st.headline(title, rows) for title, rows in counted] == \
        [h.replace(" of ", " z ").replace(" on", " wł").join("«»") for h in english]
    values = {it[0]: it[2] for it in st.items()}
    assert values["remoteinstall"] in ("«Wł»", "«Wył»")                       # a switch, in the new words


def test_switching_language_changes_what_is_drawn_without_a_restart(app, rb, polish, monkeypatch):
    """Settings' Language row sets the language at once: the next frame is in it."""
    import pygame
    st = rb.SettingsScreen(app)
    app.push(st)
    drawn = []
    real = rb.draw.text
    rb.patch(monkeypatch, "text", lambda surf, font, s, *a, **k: drawn.append(s) or real(surf, font, s, *a, **k))
    st.sel = next(i for i, it in enumerate(st.items()) if it[0] == "remoteinstall")
    c = pygame.Surface((rb.W, rb.H))
    st.draw(c)
    assert {"On", "Off"} & set(drawn) and not {"«Wł»", "«Wył»"} & set(drawn)
    polish()
    app.cfg["language"] = "pl"
    st.EFFECTS["language"](st, app)                  # what the row's change sets off (already "pl": it stays)
    drawn.clear()
    st.draw(c)
    assert {"«Wł»", "«Wył»"} & set(drawn) and not {"On", "Off"} & set(drawn)


def test_the_header_says_online_in_the_language_and_its_dot_stays_green(app, rb, polish, monkeypatch):
    dots = []
    real = rb.draw.circle
    rb.patch(monkeypatch, "circle", lambda surf, col, *a, **k: dots.append(col) or real(surf, col, *a, **k))
    app.push(rb.Screen(app))
    app.status, app.romm_version = "Online", "5.4.0"
    polish()
    assert app.status_label() == "«Połączono · RomM 5.4.0»"
    app.draw()
    assert rb.theme.GREEN in dots
    app.status, dots[:] = "Offline", []
    assert app.status_label() == "«Offline»"
    app.draw()
    assert rb.theme.RED in dots and rb.theme.GREEN not in dots


def test_queueing_again_chimes_in_any_language(app, rb, polish):
    """The queued chime is chosen by what happened, not by the toast's (translated) first word."""
    polish()
    scr = rb.DownloadsScreen(app)
    app.push(scr)
    scr.each(lambda j: None, [object(), object()], scr.said_queued_again)()
    assert app.toasts[-1][0] == "«2 pobrania»" and app.chimes == ["queued"]
    app.chimes.clear()
    scr.each(lambda j: None, [object()], scr.said_removed)()
    assert app.chimes == []
    app.toast("«Gotowe: Lorem»")                     # a toast that doesn't say: no guessing from its words
    assert app.chimes == []
    app.toast_as("done", rommlib.tr("Ready: %s") % "Lorem", rb.theme.GREEN)
    assert app.chimes == ["done"]


def _job(app, state, **kw):
    j = rommlib.Job({"id": 7, "name": "Lorem (USA)", "fs_name": "Lorem (USA).zip", "fs_size_bytes": 1 << 20}, "psx")
    j.state = state
    for k, v in kw.items():
        setattr(j, k, v)
    app.downloader.jobs.append(j)
    return j


def test_activity_reads_a_jobs_warning_and_retry_from_the_engine_not_its_words(app, rb, polish, monkeypatch):
    polish()
    scr = rb.DownloadsScreen(app)
    app.push(scr)
    monkeypatch.setattr(scr, "still_here", lambda j: True)
    J = rommlib.Job
    warned = _job(app, J.DONE, message=rommlib.tr("Ready to play, but %s") % "«gamelist»", warn="«gamelist»")
    assert scr.status(warned) == ("«Gotowe do gry»", rb.theme.AMBER)
    assert scr.detail(warned) == ("«gamelist»", rb.theme.AMBER)
    fine = _job(app, J.DONE, message=rommlib.tr("Ready to play"))
    assert scr.status(fine) == ("«Gotowe do gry»", rb.theme.GREEN)
    # one from an older history file: no warn of its own, the English message it was saved with
    old = _job(app, J.DONE, message="Ready to play, but installed.json can't be updated now")
    assert scr.detail(old) == ("installed.json can't be updated now", rb.theme.AMBER)
    retry = _job(app, J.QUEUED, attempts=1, retry_at=time.time() + 60,
                 message=rommlib.tr("%(error)s Retrying in %(seconds)d s.") % {"error": "«RomM zajęty»", "seconds": 60}, retry_why="«RomM zajęty»")
    assert scr.detail(retry)[0] == "roms/psx · «RomM zajęty»"
    waiting = _job(app, J.EXTRACTING)
    waiting.message, waiting.unpack_wait = rommlib.tr("Waiting to unpack"), True
    assert scr.status(waiting) == ("«Czeka na rozpakowanie»", rb.theme.DIM)       # routine: neutral
    waiting.message = ""                             # (unpacking now: a new message)
    assert scr.status(waiting) == ("«Rozpakowywanie»", rb.theme.DIM)


def test_every_list_screens_jump_words_are_in_the_catalog(rb):
    """JUMP, JUMP_OFF and LOAD_ERROR_HEAD are drawn through trv(): each one N_()-marked where it's set."""
    marked = {k[1] for k in tool.extract()[0]}
    seen = 0
    for name, mod in list(sys.modules.items()):
        if not name.startswith("rbui.screens"):
            continue
        for cls in vars(mod).values():
            if not isinstance(cls, type):
                continue
            for attr in ("JUMP", "JUMP_OFF", "LOAD_ERROR_HEAD"):
                v = vars(cls).get(attr)
                if isinstance(v, str):
                    seen += 1
                    assert v in marked, "%s.%s = %r isn't N_()-marked" % (cls.__name__, attr, v)
    assert seen >= 10
