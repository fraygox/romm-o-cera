"""Nothing the screen draws or a button does waits for a slow card: what's drawn from the disk is remembered
and looked at again in the background, and what's saved is written by a thread of its own."""
import json
import os
import threading
import time

import pytest

import rommlib


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    pygame.init()
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    a = rb.App(None, headless=True)
    a.platforms = [{"id": 1, "name": "NES", "fs_slug": "nes", "_system": "nes"}]
    a.platform_by_id = {1: a.platforms[0]}
    return a


def until(ok, seconds=5):
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        time.sleep(0.005)
    return ok()


# ---- rbui/look.py

def test_what_is_drawn_is_the_last_answer_and_is_asked_for_again_behind_it():
    from rbui.look import Looker
    look, asked, go = Looker(), [], threading.Event()

    def fn():
        asked.append(threading.current_thread())
        if len(asked) > 1:
            go.wait(5)
        return len(asked)
    assert look.get("k", fn, keep=0) == 1 and asked == [threading.main_thread()]      # nothing to show yet: here and now
    assert look.get("k", fn, keep=0) == 1                                              # what was known, at once
    assert until(lambda: len(asked) == 2) and asked[1] is not threading.main_thread()
    assert look.get("k", fn, keep=0) == 1 and len(asked) == 2                          # one look at a time, however slow
    go.set()
    assert until(lambda: look.known["k"][0] == 2)
    assert look.get("k", fn) == 2 and len(asked) == 2                                  # fresh: not asked again
    look.get("k", fn, stamp="another")
    assert until(lambda: len(asked) == 3)                                              # what it's of changed


def test_a_guess_is_drawn_first_and_checked_and_a_look_that_fails_keeps_what_was_known():
    from rbui.look import Looker
    look = Looker()
    assert look.get("k", lambda: True, first=lambda: False) is False
    assert until(lambda: look.known["k"][0] is True)

    def fails():
        raise OSError("gone")
    assert look.get("k", fails, keep=0) is True and until(lambda: not look.known["k"][3])
    assert look.get("k", lambda: True) is True
    assert look.get("n", lambda: "asked", first=lambda: None) == "asked"               # no guess: asked


def test_outside_of_drawing_the_disk_is_asked(app):
    app.live, answers = True, iter(range(9))

    def fn():
        return next(answers)
    assert [app.look("k", fn), app.look("k", fn)] == [0, 1]
    with app.framed():
        assert [app.look("k", fn), app.look("k", fn), app.once("o", fn), app.once("o", fn)] == [2, 2, 3, 3]
    assert app.look("k", fn) == 4 and app.once("o", fn) == 5


def test_a_games_state_drawn_follows_a_download_and_a_delete(app, isolated):
    app.live = True
    rom = {"id": 7, "platform_id": 1, "name": "Lorem", "fs_name": "Lorem.zip", "fs_name_no_ext": "Lorem"}
    system = app.system_for(rom)
    folder = os.path.join(rommlib.ROMS_ROOT, system)
    os.makedirs(folder, exist_ok=True)

    def drawn():
        with app.framed():
            return app.rom_status(rom)[0]
    assert drawn() == "remote"
    path = os.path.join(folder, "Lorem.zip")
    open(path, "w").close()
    app.library.mark(rom, system, [path])                 # (as a download in its thread does)
    assert app.rom_status(rom)[0] == "installed"                  # what's acted on: at once
    assert until(lambda: drawn() == "installed", 2)
    os.remove(path)
    app.onbox_note(rom, system)
    assert app.rom_status(rom)[0] == "remote" and until(lambda: drawn() == "remote", 2)


def test_a_frame_doesnt_wait_for_a_record_being_written(app, isolated):
    app.live = True
    rom = {"id": 8, "platform_id": 1, "name": "Ipsum", "fs_name": "Ipsum.zip", "fs_name_no_ext": "Ipsum"}
    app.library.is_installed(rom, app.system_for(rom))            # (its folder has been listed)
    held, go = threading.Event(), threading.Event()

    def write():
        with app.library.lock:
            held.set()
            go.wait(5)
    threading.Thread(target=write, daemon=True).start()
    held.wait(5)
    t = time.monotonic()
    with app.framed():
        assert app.rom_status(rom)[0] == "remote"
    app.library.glimpse()
    assert time.monotonic() - t < 1
    go.set()


@pytest.mark.parametrize("screen", ["home", "settings", "downloads", "box", "platforms"])
def test_a_screen_drawn_again_never_touches_the_disk(app, isolated, monkeypatch, screen):
    """(Each frame of Settings once looked at a hundred files.)"""
    import builtins
    from rbui.screens import box, downloads, home, platforms, settings
    app.live, app.loaded, me = True, True, threading.main_thread()
    monkeypatch.setattr(app, "bg", lambda *a, **k: None)
    monkeypatch.setattr(app.looker.__class__, "KEEP", 0.0)         # (asked for again with every frame: behind it)
    app.push({"home": home.HomeScreen, "settings": settings.SettingsScreen, "downloads": downloads.DownloadsScreen,
              "box": box.OnThisBoxScreen, "platforms": platforms.PlatformScreen}[screen](app))
    if screen == "settings":
        app.stack[-1].action("ok")
    app.draw()
    seen = []

    def watched(real, name):
        def f(*a, **k):
            if threading.current_thread() is me:
                seen.append((name, a[:1]))
            return real(*a, **k)
        return f
    with monkeypatch.context() as m:
        for name in ("stat", "lstat", "listdir", "scandir", "statvfs", "fsync"):
            m.setattr(os, name, watched(getattr(os, name), name))
        m.setattr(builtins, "open", watched(open, "open"))
        app.draw()
    assert not seen


def test_home_shows_the_free_space_as_it_is_and_counts_the_box_only_when_it_changed(app, isolated, monkeypatch):
    from rbui.screens import home
    app.live, free, counted = True, [100 << 30], []
    monkeypatch.setattr(rommlib, "free_bytes", lambda *a, **k: free[0])
    monkeypatch.setattr(app.looker.__class__, "KEEP", 0.01)
    real = home.box_game_count
    monkeypatch.setattr(home, "box_game_count", lambda snap: counted.append(1) or real(snap))
    app.push(home.HomeScreen(app))
    scr = app.stack[-1]
    app.draw()
    assert scr.free == 100 << 30
    free[0] = 20 << 30
    assert until(lambda: app.draw() or scr.free == 20 << 30)
    n = len(counted)
    for _ in range(5):
        scr._box_at = None
        app.draw()
        time.sleep(0.02)
    assert len(counted) == n
    p = os.path.join(rommlib.ROMS_ROOT, "nes", "A.nes")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()
    app.library.mark({"id": 5, "name": "A", "fs_name": "A.nes"}, "nes", [p])

    def shown():
        scr._box_at = None
        app.draw()
        return scr.on_box == 1
    assert until(shown)


# ---- the queue

def test_a_queue_saved_aside_is_on_disk_when_it_has_to_be(isolated, monkeypatch):
    api = rommlib.Api("http://127.0.0.1:1", "t")
    d = rommlib.Downloader(api, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG))
    d.hold = True
    real, by, go = d._save_queue, [], threading.Event()

    def slow():
        by.append(threading.current_thread())
        go.wait(5)
        real()
    monkeypatch.setattr(d, "_save_queue", slow)
    ids = lambda: [e["rom"]["id"] for e in rommlib.Downloader.saved_queue()]  # noqa: E731
    d.save_aside()
    d.enqueue({"id": 1, "name": "a", "fs_name": "a.zip"}, "nes")
    d.enqueue({"id": 2, "name": "b", "fs_name": "b.zip"}, "nes")
    assert until(lambda: by) and threading.main_thread() not in by and ids() == []
    go.set()
    assert d.saved() and ids() == [1, 2]                          # who asks whether it's saved waits for it
    d.enqueue({"id": 3, "name": "c", "fs_name": "c.zip"}, "nes")
    d.save_aside(False)
    assert ids() == [1, 2, 3]                                     # and so does the app closing
    n = len(by)
    d.enqueue({"id": 4, "name": "d", "fs_name": "d.zip"}, "nes")
    assert ids() == [1, 2, 3, 4] and by[n:] == [threading.main_thread()]
    d.close()


def test_a_queue_that_couldnt_be_saved_aside_isnt_said_to_be(isolated, monkeypatch):
    api = rommlib.Api("http://127.0.0.1:1", "t")
    d = rommlib.Downloader(api, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG))
    d.hold = True
    real, write = d._write_queue, []

    def full(*a):
        write.append(1)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(d, "_write_queue", full)
    d.save_aside()
    d.enqueue({"id": 1, "name": "a", "fs_name": "a.zip"}, "nes")
    assert until(lambda: write) and not d.saved()
    monkeypatch.setattr(d, "_write_queue", real)
    assert d.saved()
    d.close()


def test_the_thread_that_saves_the_queue_outlives_a_save_that_fails(isolated, monkeypatch):
    api = rommlib.Api("http://127.0.0.1:1", "t")
    d = rommlib.Downloader(api, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG))
    d.hold = True
    d.save_aside()
    with monkeypatch.context() as m:
        m.setattr(d, "_save_queue", lambda: 1 / 0)
        d.enqueue({"id": 1, "name": "a", "fs_name": "a.zip"}, "nes")
        assert until(lambda: d.unsaved)
    d.enqueue({"id": 2, "name": "b", "fs_name": "b.zip"}, "nes")
    assert until(lambda: len(rommlib.Downloader.saved_queue()) == 2)
    d.close()


def test_the_board_follows_every_change_and_is_made_only_then(isolated):
    api, J = rommlib.Api("http://127.0.0.1:1", "t"), rommlib.Job
    d = rommlib.Downloader(api, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG))
    d.hold = True
    for i in range(6):
        d.enqueue({"id": i, "name": str(i), "fs_name": "%d.zip" % i}, "nes", save=False)

    def slowly():
        jobs = list(d.jobs)
        return ([j for j in jobs if j.active], [j for j in jobs if j.state == J.PAUSED],
                [j for j in jobs if j.active or j.state == J.PAUSED], [j for j in jobs if j.state in J.FINISHED],
                [j for j in jobs if j.state == J.FAILED], sum(j.state == J.DONE for j in jobs))

    def same():
        b = d.board()
        assert (b.active, b.paused, b.pending, b.finished, b.failed, b.done) == slowly() and d.board() is b
        assert d.active_count() == len(b.active) and d.pending_count() == len(b.pending)
    same()
    for i, st in enumerate((J.PAUSED, J.DONE, J.FAILED, J.CANCELLED, J.EXTRACTING)):
        d.jobs[i].state = st
        same()
    assert d.board().going == [d.jobs[4]]
    d.move(d.jobs[5], "top")
    same()
    d.jobs[0].requeue()
    same()
    d.clear_finished()
    same()
    d.close()


# ---- config.json

@pytest.fixture
def slow_config(isolated, monkeypatch):
    config = rommlib._OWNER["save_config"]
    real, go, wrote = config._write_config, threading.Event(), []

    def slow(cfg, force=False):
        go.wait(5)
        real(cfg, force)
        wrote.append(cfg.get("sounds"))
    monkeypatch.setattr(config, "_write_config", slow)
    yield go, wrote
    go.set()
    rommlib.config_settle()


def test_a_setting_saved_aside_is_read_at_once_and_only_the_newest_is_written(slow_config):
    go, wrote = slow_config
    cfg = rommlib.load_config()
    for v in ("quiet", "off", "normal", "quiet"):
        cfg["sounds"] = v
        rommlib.save_config_aside(cfg, lambda e: None)
        assert rommlib.load_config()["sounds"] == v               # (who reads it before it's written: the new one)
    cfg["sounds"] = "off"
    assert rommlib.load_config()["sounds"] == "quiet"             # (a copy: what's changed since isn't saved)
    go.set()
    rommlib.config_settle()
    assert json.load(open(rommlib.CONFIG_PATH))["sounds"] == "quiet" and len(wrote) <= 2
    rommlib.save_config(dict(cfg, sounds="normal"))
    assert rommlib.load_config()["sounds"] == "normal" == json.load(open(rommlib.CONFIG_PATH))["sounds"]


def test_a_token_from_the_environment_never_lands_in_a_file_saved_aside(isolated, monkeypatch):
    rommlib.save_config(dict(rommlib.load_config(), token="mine"), force=True)
    monkeypatch.setenv("ROMM_TOKEN", "theirs")
    rommlib.save_config_aside(rommlib.load_config(), lambda e: None)
    rommlib.config_settle()
    assert json.load(open(rommlib.CONFIG_PATH))["token"] == "mine"


def test_a_setting_that_couldnt_be_saved_aside_is_said(app, monkeypatch):
    config, said = rommlib._OWNER["save_config"], []

    def full(cfg, force=False):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(config, "_write_config", full)
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    app.live = True
    app.save_config()
    assert until(lambda: app.events_from_threads)
    app.events_from_threads.pop()()
    rommlib.config_settle()
    assert "the disk is full" in said[0]


def test_a_setting_is_saved_when_no_thread_can_write_it(isolated, monkeypatch):
    config = rommlib._OWNER["save_config"]
    cfg, said = dict(rommlib.load_config(), sounds="quiet"), []

    def none(self):
        raise RuntimeError("can't start new thread")
    with monkeypatch.context() as m:
        m.setattr(config.threading.Thread, "start", none)
        rommlib.save_config_aside(cfg, said.append)
    assert json.load(open(rommlib.CONFIG_PATH))["sounds"] == "quiet" and not said
    with monkeypatch.context() as m:                              # a write that fails in any way ends, and is said
        m.setattr(config, "_write_config", lambda *a, **k: 1 / 0)
        rommlib.save_config_aside(cfg, said.append)
        rommlib.config_settle()
        assert until(lambda: said and not config._aside["busy"])
    rommlib.save_config_aside(dict(cfg, sounds="off"), said.append)
    rommlib.config_settle()
    assert json.load(open(rommlib.CONFIG_PATH))["sounds"] == "off" and len(said) == 1


def test_a_setting_changed_just_before_a_crash_is_kept(isolated):
    import subprocess
    import sys
    code = """if 1:
        import os, time, rommlib
        real = os.fsync
        os.fsync = lambda fd: time.sleep(0.3) or real(fd)
        rommlib.save_config_aside(dict(rommlib.load_config(), sounds="quiet"), print)
        raise SystemError("a crash")"""
    env = dict(os.environ, ROMM_BROWSER_DATA=rommlib.DATA_DIR, ROMM_BROWSER_ROMS=rommlib.ROMS_ROOT)
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert "a crash" in p.stderr and json.load(open(rommlib.CONFIG_PATH))["sounds"] == "quiet"


# ---- many games at once

def test_a_folder_read_only_halfway_hides_no_game_and_is_read_again(isolated, monkeypatch):
    library = rommlib._OWNER["Library"]
    lib, folder = rommlib.Library(), os.path.join(rommlib.ROMS_ROOT, "nes")
    os.makedirs(folder)
    roms = [{"id": i, "fs_name": "RomM %d.zip" % i, "fs_name_no_ext": "RomM %d" % i} for i in range(6)]
    for r in roms:
        p = os.path.join(folder, "Here %d.nes" % r["id"])
        open(p, "w").close()
        lib.mark(r, "nes", [p])
    old = time.time() - 3600
    os.utime(folder, (old, old))
    real, broken = os.scandir, [True]

    class Halfway:
        def __init__(self, d):
            self.it = real(d)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.it.close()

        def __iter__(self):
            for n, e in enumerate(self.it):
                if n == 2 and broken[0]:
                    raise OSError(5, "Input/output error")
                yield e
    monkeypatch.setattr(library.os, "scandir", Halfway)
    lib = rommlib.Library()
    assert all(map(lib.here_test("nes"), roms))                   # what the listing lacks is looked for itself
    broken[0] = False
    assert len(lib._listing("nes")[3]) == 6                       # and the folder isn't taken as read


def test_a_folder_that_changes_while_its_listed_is_listed_again(isolated, monkeypatch):
    library, folder = rommlib._OWNER["Library"], os.path.join(rommlib.ROMS_ROOT, "nes")
    os.makedirs(folder)
    old = time.time() - 3600
    os.utime(folder, (old, old))
    lib, real = rommlib.Library(), os.scandir
    monkeypatch.setattr(library.os, "scandir", lambda d: lib.rescan("nes") or real(d))
    assert lib._listing("nes")[:2] == (None, 0.0)
    monkeypatch.setattr(library.os, "scandir", real)
    assert lib._listing("nes")[1] is None



def test_many_games_are_looked_for_in_one_listing_as_each_would_be(isolated, monkeypatch):
    lib, folder = rommlib.Library(), os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(os.path.join(folder, "Dir Game"))
    roms = [{"id": i, "fs_name": n, "fs_name_no_ext": n.rpartition(".")[0]} for i, n in enumerate(
        ("Here.chd", "Gone.chd", "Named only.chd", "Nowhere.chd", "In a folder.cue"))]
    for n in ("Here.chd", "Named only.chd", "Dir Game/In a folder.cue"):
        open(os.path.join(folder, n), "w").close()
    lib.mark(roms[0], "psx", [os.path.join(folder, "Here.chd")])
    lib.mark(roms[1], "psx", [os.path.join(folder, "Gone.chd")])
    lib.mark(roms[4], "psx", [os.path.join(folder, "Dir Game", "In a folder.cue")])
    here = lib.here_test("psx")
    assert [here(r) for r in roms] == [lib.is_installed(r, "psx") for r in roms] == [True, False, True, False, True]


# ---- big answers, read a record at a time

class _Answer:
    def __init__(self, text):
        self.content = text.encode() if isinstance(text, str) else text

    def json(self):
        return json.loads(self.content)


BIG = [{"id": i, "name": "Lorem é \\u00e9 \" ] } ,", "files": [{"n": 1.5e3}, [], {}], "none": None} for i in range(3000)]


@pytest.mark.parametrize("what", [BIG, {"items": BIG, "total": 3000, "char_index": {"A": 0}, "empty": [], "x": "y" * 9, "n": -1.5},
                                  {"a": 1, "items": BIG}, [[], {}, *BIG], {"text": "z" * 300_000}])
@pytest.mark.parametrize("kw", [{}, {"indent": 1}, {"separators": (",", ":")}, {"ensure_ascii": False}])
def test_a_big_answer_reads_as_json_does(what, kw, monkeypatch):
    api = rommlib._OWNER["Api"]
    r = _Answer(" " + json.dumps(what, **kw) + "\n")
    assert len(r.content) >= api.BIG_ANSWER and api.parsed(r) == what == api._by_record(r.content.decode())


@pytest.mark.parametrize("bad", ["", "{", "[", "[1,]", "[1 2]", "{\"a\":1,}", "{\"a\" 1}", "{1:2}", "[1] 2", "{\"a\":[1,]}", "{\"a\":[1}",
                                 "nope", "[1", "{\"a\":1 \"b\":2}", "<html>"])
def test_a_big_answer_that_isnt_json_is_refused_as_json_does(bad, monkeypatch):
    api = rommlib._OWNER["Api"]
    monkeypatch.setattr(api, "BIG_ANSWER", 0)
    with pytest.raises(ValueError):
        json.loads(bad)
    with pytest.raises(ValueError):
        api.parsed(_Answer(bad))


def test_the_collector_and_the_threads_are_set_once_the_app_is_up():
    import gc
    import sys
    from rbui import startup
    was = sys.getswitchinterval(), gc.get_threshold()
    try:
        startup.smooth_frames()
        assert sys.getswitchinterval() == pytest.approx(startup.SWITCH) and gc.get_freeze_count() > 1000 and gc.isenabled()
    finally:
        sys.setswitchinterval(was[0])
        gc.set_threshold(*was[1])
        gc.unfreeze()


def test_a_page_read_a_record_at_a_time_holds_each_key_once():
    api = rommlib._OWNER["Api"]
    a, b = api._by_record(json.dumps([{"id": 1, "deep": {"lorem": 1}}, {"id": 2, "deep": {"lorem": 2}}]))
    assert all(x is y for x, y in zip([*a, *a["deep"]], [*b, *b["deep"]]))
