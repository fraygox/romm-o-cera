"""After an update (or going back) the app's own process becomes the new version: closed down
as for any exit, then exec with the command and environment it was started with. Nothing is
handed back to EmulationStation, unless that exec can't be made."""
import os
import subprocess
import sys

import pytest

import rommlib
from rbui import startup


@pytest.fixture
def steps(isolated, monkeypatch):
    """What restart_in_place does, in order, with nothing really closed or replaced."""
    seen = []
    monkeypatch.setattr(startup, "_close_for_exec", lambda: seen.append("close"))
    monkeypatch.setattr(startup.os, "chdir", lambda d: seen.append(("chdir", d)))
    monkeypatch.setattr(rommlib, "relaunch_when_closed", lambda **kw: seen.append("waiter") or True)
    monkeypatch.setattr(rommlib, "es_notify", lambda msg: seen.append(msg))
    return seen


def test_the_app_becomes_the_new_version_with_the_command_it_was_started_with(steps, monkeypatch):
    monkeypatch.setattr(startup.sys, "executable", "/usr/bin/pygame")
    monkeypatch.setattr(startup.sys, "orig_argv", ["pygame", "/userdata/roms/pygame/rommbrowser/rommbrowser.pygame"], raising=False)
    monkeypatch.setattr(startup.os, "execve", lambda exe, argv, env: steps.append(("exec", exe, argv, env)))
    env = {"HOME": "/userdata/system", "SDL_VIDEODRIVER": "wayland"}
    startup.restart_in_place("9.9.9", env, "/userdata/roms/pygame/rommbrowser")
    assert steps[:3] == ["close", ("chdir", "/userdata/roms/pygame/rommbrowser"),
                         ("exec", "/usr/bin/pygame", ["pygame", "/userdata/roms/pygame/rommbrowser/rommbrowser.pygame"], env)]
    with open(rommlib.LOG_PATH) as f:
        assert "UPDATE restarting in place as v9.9.9 (pid %d)" % os.getpid() in f.read()


def test_a_restart_that_cannot_be_made_has_es_open_the_app_again(steps, monkeypatch):
    def refuse(exe, argv, env):
        steps.append("exec")
        raise OSError(8, "Exec format error")
    monkeypatch.setattr(startup.os, "execve", refuse)
    startup.restart_in_place("9.9.9", {}, None)                   # returns: the entry point then quits
    assert steps[:3] == ["close", "exec", "waiter"]
    assert "v9.9.9" in steps[3] and "Opening it again" in steps[3]
    with open(rommlib.LOG_PATH) as f:
        assert "UPDATE no restart in place" in f.read()


def test_no_waiter_either_tells_the_player_to_open_it(steps, monkeypatch):
    monkeypatch.setattr(startup.os, "execve", lambda *a: (_ for _ in ()).throw(OSError("no")))
    monkeypatch.setattr(rommlib, "relaunch_when_closed", lambda **kw: False)
    startup.restart_in_place("9.9.9", {}, None)
    assert "Open it again from Pygame" in steps[-1]


def test_the_entry_point_restarts_only_after_an_update_with_the_lock_let_go(isolated, rb, monkeypatch):
    entry = rb._entry
    monkeypatch.setattr(entry, "APP_LOCK", os.path.join(rommlib.DATA_DIR, "app.lock"))
    seen = []

    def restart(version, env, cwd):
        with rommlib.try_lock(entry.APP_LOCK) as fd:              # the new version can take it
            seen.append((version, env is entry.START_ENV, cwd == entry.START_CWD, fd is not None))
    monkeypatch.setattr(entry, "restart_in_place", restart)
    monkeypatch.setattr(entry, "run", lambda: None)               # a plain exit
    entry.main()
    assert seen == []
    monkeypatch.setattr(entry, "run", lambda: "9.9.9")
    entry.main()
    assert seen == [("9.9.9", True, True, True)]


CHILD = r"""
import fcntl, os, sys, threading, time
sys.path.insert(0, sys.argv[1])
import rommlib
rommlib.DATA_DIR, rommlib.LOG_PATH = sys.argv[2], os.path.join(sys.argv[2], "log")
from rbui import startup
lock = os.path.join(sys.argv[2], "app.lock")
fd = os.open(lock, os.O_RDONLY | os.O_CREAT, 0o644)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
os.set_inheritable(fd, True)                       # the worst case: a lock on a file exec would hand on
import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(); s.set_inheritable(True)
threading.Thread(target=lambda: (time.sleep(0.3), open(os.path.join(sys.argv[2], "thread-done"), "w").close())).start()
import atexit
atexit.register(lambda: open(os.path.join(sys.argv[2], "atexit-done"), "w").close())
print("old", os.getpid(), flush=True)
after = r'''
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
print("new", os.getpid(), sorted(int(n) for n in os.listdir("/proc/self/fd") if int(n) > 2 and n != str(fd))[:-1], os.environ.get("MARK"), os.getcwd())
'''
startup.restart_in_place("9.9.9", dict(os.environ, MARK="as started"), sys.argv[2], argv=[sys.executable, "-c", after, lock])
"""


def test_a_real_restart_keeps_the_pid_and_hands_on_no_lock_or_socket(isolated, tmp_path):
    data = tmp_path / "d"
    data.mkdir()
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-c", CHILD, app_dir, str(data)], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy"))
    assert r.returncode == 0, r.stderr
    old, new = r.stdout.strip().splitlines()
    assert old.split()[0] == "old" and new.split()[0] == "new"
    assert new.split()[1] == old.split()[1]                       # the same process
    assert new.split(None, 2)[2] == "[] as started %s" % data     # no file handed on; env and folder as started
    assert (data / "thread-done").exists() and (data / "atexit-done").exists()
