"""The net under a hand-back to EmulationStation: when the compositor's log gains "error in
client communication (pid N)" for the running emulationstation after the app has quit, and no
game runs, the waiter restarts ES and goes on with its launch. Anything else: nothing."""
import os
import subprocess
import time

import pytest

import rommlib
from romm import es

PACE = 0.2
LINE = "00:00:12.345 [ERROR] [wayland] error in client communication (pid %d)\n"


@pytest.fixture
def box(isolated, monkeypatch, tmp_path):
    """A fake ES, a process named emulationstation, a compositor log and batocera-es-swissknife."""
    from fake_es import FakeES
    e = FakeES(rommlib.ROMS_ROOT, {"gba": {".gba"}})
    monkeypatch.setattr(rommlib, "ES_API", e.url)
    monkeypatch.setenv("ROMM_BROWSER_LAUNCH_PACE", str(PACE))
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    e.log = str(tmp_path / "labwc.log")
    with open(e.log, "w") as f:
        f.write("00:00:01.000 [INFO] started\n")
    monkeypatch.setattr(rommlib, "COMPOSITOR_LOG", e.log)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    e.restarts = str(tmp_path / "restarts")
    tool = bin_dir / "batocera-es-swissknife"
    tool.write_text('#!/bin/sh\necho "$@" >> "%s"\n' % e.restarts)
    tool.chmod(0o755)
    e.bin_dir = str(bin_dir)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    e.proc = subprocess.Popen(["emulationstation", "120"], executable="/bin/sleep")
    e.other = subprocess.Popen(["sleep", "120"])
    yield e
    for p in (e.proc, e.other):
        p.kill()
        p.wait()
    e.close()


def _say(box, pid):
    with open(box.log, "a") as f:
        f.write(LINE % pid)


def _restarts(box):
    try:
        with open(box.restarts) as f:
            return f.read().splitlines()
    except OSError:
        return []


def _applog():
    try:
        with open(rommlib.LOG_PATH) as f:
            return f.read()
    except OSError:
        return ""


def _until(cond, secs=10):
    end = time.time() + secs
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


APP = "/userdata/roms/pygame/rommbrowser/rommbrowser.pygame"


def test_a_dropped_es_window_after_an_update_restarts_es_and_the_app_opens(box):
    box.launch_works = False                         # the stalled ES takes the launch and never makes it
    assert rommlib.launch_when_closed(APP)
    assert _until(lambda: box.launched == [APP])
    assert _restarts(box) == []
    _say(box, box.proc.pid)
    assert _until(lambda: _restarts(box) == ["--restart"])
    box.proc.kill()                                  # (what the real tool does; the box starts ES again)
    box.proc.wait()
    box.proc = subprocess.Popen(["emulationstation", "120"], executable="/bin/sleep")
    box.launch_works = True
    assert _until(lambda: box.launched == [APP, APP])              # ... and the launch is made again
    assert _until(lambda: box.running == APP)
    time.sleep(40 * PACE)
    assert _restarts(box) == ["--restart"] and box.notes == []     # once, and nothing to tell
    log = _applog()
    assert "ES NET EmulationStation's window was dropped" in log and "restarting EmulationStation" in log
    assert "ES NET EmulationStation is back and answering" in log


def test_a_dropped_es_window_before_the_launch_restarts_es_then_the_game_starts(box):
    game = os.path.join(rommlib.ROMS_ROOT, "gba", "Lorem Quest.gba")
    os.makedirs(os.path.dirname(game))
    open(game, "wb").close()
    box.reload()
    assert rommlib.launch_when_closed(game, "gba", "Lorem Quest", wait=30)
    time.sleep(2 * PACE)
    assert box.launched == []                        # ES is still settling
    _say(box, box.proc.pid)
    assert _until(lambda: _restarts(box) == ["--restart"])
    box.proc.kill()
    box.proc.wait()
    assert _until(lambda: box.launched == [game])
    assert "ES NET" in _applog()


def test_a_window_dropped_before_the_waiter_is_up_counts(box):
    assert rommlib.watch_es_when_closed()
    _say(box, box.proc.pid)                          # at once: its Python is still starting
    assert _until(lambda: _restarts(box) == ["--restart"])


def test_what_es_is_doing_itself_is_waited_for(box):
    box.busy = True                                  # a scrape, a Batocera update: they die with ES
    assert rommlib.watch_es_when_closed()
    _say(box, box.proc.pid)
    assert _until(lambda: "restarted once that ends" in _applog())
    time.sleep(5 * PACE)
    assert _restarts(box) == []
    box.busy = False
    assert _until(lambda: _restarts(box) == ["--restart"])


def test_es_busy_for_good_is_left_alone(box, monkeypatch):
    monkeypatch.setattr(es, "_LAUNCHER", es._LAUNCHER.replace("BUSY = 1800 ", "BUSY = 3 "))
    box.busy = True
    assert rommlib.watch_es_when_closed()
    _say(box, box.proc.pid)
    assert _until(lambda: "still busy: left alone" in _applog())
    time.sleep(3 * PACE)
    assert _restarts(box) == []


def test_a_restart_longer_than_the_settling_time_keeps_the_launch(box, monkeypatch):
    short = es._LAUNCHER.replace("SETTLE_BY = 90 ", "SETTLE_BY = 2 ")
    assert short != es._LAUNCHER
    monkeypatch.setattr(es, "_LAUNCHER", short)
    assert rommlib.launch_when_closed(APP)
    time.sleep(2 * PACE)
    _say(box, box.proc.pid)
    assert _until(lambda: _restarts(box) == ["--restart"])
    time.sleep(2.5)                                  # ES takes its time to come back
    assert box.launched == []
    box.proc.kill()
    box.proc.wait()
    assert _until(lambda: box.launched == [APP])


def test_a_plain_exit_is_watched_too(box):
    assert rommlib.watch_es_when_closed()
    time.sleep(6 * PACE)
    assert _restarts(box) == []
    _say(box, box.proc.pid)
    assert _until(lambda: _restarts(box) == ["--restart"])
    box.proc.kill()
    box.proc.wait()
    assert _until(lambda: "is back and answering" in _applog())
    assert box.launched == []                        # nothing to start


@pytest.mark.parametrize("case", ["another pid", "an old line", "a game running", "no tool", "too late", "nothing"])
def test_anything_else_is_left_alone(box, case, monkeypatch):
    if case == "an old line":
        _say(box, box.proc.pid)
    if case == "no tool":
        os.remove(os.path.join(box.bin_dir, "batocera-es-swissknife"))
    assert rommlib.watch_es_when_closed()
    time.sleep(5 * PACE)
    if case == "another pid":
        _say(box, box.other.pid)
        _say(box, 1)
    elif case == "a game running":
        box.running = "/userdata/roms/gba/Lorem.gba"
        _say(box, box.proc.pid)
    elif case == "no tool":
        _say(box, box.proc.pid)
    elif case == "too late":
        time.sleep(30 * PACE)
        _say(box, box.proc.pid)
    time.sleep(12 * PACE)
    assert _restarts(box) == [] and box.launched == [] and box.notes == []
    log = _applog()
    if case in ("a game running", "no tool"):
        assert "left alone" in log                   # seen, said, nothing done
    else:
        assert log == ""


def test_no_compositor_log_no_watcher(box, monkeypatch):
    os.remove(box.log)
    assert rommlib.watch_es_when_closed() is False                 # X11, Batocera 43.1: not even started
    assert rommlib.launch_when_closed(APP)                         # and the waiter is what it was
    assert _until(lambda: box.running == APP)
    with open(box.log, "w") as f:                                  # a log that turns up later is no log
        f.write(LINE % box.proc.pid)
    time.sleep(10 * PACE)
    assert _restarts(box) == []


def test_a_plain_exit_starts_the_watcher_and_play_now_or_an_update_do_not(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    seen = []
    monkeypatch.setattr(rommlib, "watch_es_when_closed", lambda **kw: seen.append("watch") or True)
    monkeypatch.setattr(app, "spawn_helper", lambda name: None)
    monkeypatch.setattr(app, "_finish_moves", lambda: None)
    app.on_exit()                                    # headless (tests, screenshots): nothing
    assert seen == []
    app.headless = False
    app.on_exit()
    assert seen == ["watch"]
    app.play_after = "/userdata/roms/gba/Lorem.gba"  # its waiter is the net
    app.on_exit()
    app.play_after, app.updated = None, "9.9.9"      # restarts in place: no hand-back
    app.on_exit()
    assert seen == ["watch"]
