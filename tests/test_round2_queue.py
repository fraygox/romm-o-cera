"""The download queue's own promises, from the second review of the release: what's noted of a save, and
what asking again for a game that has a download does to that download (never less than it was for)."""
import os
import threading

import rommlib


def _d(persist=True):
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    d = rommlib.Downloader(None, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG), persist=persist)
    d.hold = True
    return d


def test_a_save_that_went_through_never_clears_a_later_one_that_failed(isolated, monkeypatch):
    """Two threads save the queue. The first's write went through; before it noted so, the second's
    failed. saved() then said the queue was on disk, and whoever asked noted games as queued that
    a restart would not bring back."""
    d = _d()
    out, go, state = threading.Event(), threading.Event(), {"depth": 0, "fail": False}
    real_lock, real_write = d.qlock, d._write_queue

    class Lock:                                   # the queue's lock, stopping the first thread right after it lets go
        def __enter__(self):
            real_lock.acquire()
            state["depth"] += 1

        def __exit__(self, *exc):
            state["depth"] -= 1
            real_lock.release()
            if not state["depth"] and threading.current_thread() is first:
                out.set()
                go.wait(10)

    def write(*a):
        if state["fail"]:
            raise OSError(28, "No space left on device")
        return real_write(*a)
    monkeypatch.setattr(d, "_write_queue", write)
    d.qlock = Lock()
    first = threading.Thread(target=d.save_queue)
    first.start()
    assert out.wait(10)
    state["fail"] = True
    d.save_queue()                                # the later save: it fails
    assert d.unsaved
    go.set()
    first.join(10)
    assert d.unsaved                              # ...and stays known as failed
    state["fail"] = False
    assert d.saved() and not d.unsaved            # (tried again, and through)
    d.close()


def test_a_lock_file_is_never_emptied(isolated):
    """A lock file was opened for writing, which empties it before the lock is even asked for: a file of
    that name the owner put there lost what was in it."""
    import glob
    import re
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    lock = rommlib.tracked_path() + ".lock"
    with open(lock, "w") as f:
        f.write("mine")
    rommlib.tracked_update(lambda records: None)
    assert open(lock).read() == "mine"
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for path in glob.glob(os.path.join(here, "romm", "*.py")) + glob.glob(os.path.join(here, "rb_*.py")) \
            + glob.glob(os.path.join(here, "rbui", "**", "*.py"), recursive=True):
        src = open(path, encoding="utf-8").read()
        assert not re.search(r"""open\([^)\n]*lock[^)\n]*["']w""", src, re.I), path


def _rom(**more):
    return dict({"id": 7, "name": "G", "fs_name": "G.nsp", "fs_name_no_ext": "G"}, **more)


def _named(only, *names):
    return _rom(_extras="only" if only else True, _extras_named=True,
                _extras_want=[{"id": 10 + ord(n), "name": n + ".nsp", "category": "dlc"} for n in names])


ALL = [{"id": 3, "name": "G [v2].nsp", "category": "update"}] + _named(True, "A", "B", "C")["_extras_want"]


def _picked(j):
    return j.rom.get("_extras"), [w["name"] for w in j.rom.get("_extras_want") or []], bool(j.rom.get("_extras_named"))


def test_asking_for_a_games_dlc_never_makes_its_download_less(isolated):
    """A game sent from RomM as "its DLC alone" (RomM took the game to be here) joins the download the
    game has: the game it was for still comes. Paused, that download became one for the DLC alone."""
    d = _d(persist=False)
    j = d.enqueue(_rom(), "switch")
    assert d.enqueue(_named(True, "A"), "switch") is j
    assert _picked(j) == (True, ["A.nsp"], True)                  # the game, and the one file named
    j.state = rommlib.Job.PAUSED
    j.rom = _rom()
    assert d.enqueue(_named(True, "A"), "switch") is j and j.state == rommlib.Job.QUEUED
    assert _picked(j) == (True, ["A.nsp"], True)                  # paused: still the game, with it
    # one that had ended starts over as what is asked now (the game is here: its DLC alone)
    j.state = rommlib.Job.FAILED
    j.rom = _rom()
    d.enqueue(_named(True, "A"), "switch")
    assert _picked(j) == ("only", ["A.nsp"], True)
    d.close()


def test_two_asks_for_a_games_update_and_dlc_are_fetched_as_both(isolated):
    d = _d(persist=False)
    j = d.enqueue(_named(True, "A"), "switch")
    d.enqueue(_named(True, "B", "A"), "switch")
    assert _picked(j) == ("only", ["A.nsp", "B.nsp"], True)       # what either named
    d.enqueue(_rom(), "switch")
    assert _picked(j) == (True, ["A.nsp", "B.nsp"], True)         # the game asked for: with those, not with all
    d.enqueue(_rom(_extras=True, _extras_want=ALL), "switch")
    assert _picked(j) == (True, [w["name"] for w in ALL], False)  # all of them asked for: all
    d.enqueue(_named(False, "A"), "switch")
    assert _picked(j) == (True, [w["name"] for w in ALL], False)  # ...and one named after doesn't take that back
    d.close()


def test_a_download_for_named_files_takes_those_and_no_others():
    f = lambda i, cat, name, **m: dict({"id": i, "file_name": name, "category": cat}, **m)       # noqa: E731
    v3, a, b = f(6, "update", "G [v3].nsp"), f(4, "dlc", "A.nsp"), f(5, "dlc", "B.nsp")
    named = rommlib.extras_named
    assert named(None, [v3, a, b]) == [v3, a, b]                                      # none named: as ever
    assert named([{"id": 4, "name": "A.nsp", "category": "dlc"}], [v3, a, b]) == [a]
    assert named([{"id": 104, "name": "B.nsp", "category": "dlc"}], [v3, a, b]) == [b]            # by its name, under a new id
    assert named([{"id": 104, "name": "B.nsp", "category": "update"}], [a, b]) == []
    # an update named stands for the one the box takes
    assert named([{"id": 3, "name": "G [v2].nsp", "category": "update"}], [v3, a, b]) == [v3]
    t = [f(10 + i, "dlc", n, group="dlc/Pack") for i, n in enumerate(("app.xml", "cos.xml"))]
    assert named([{"id": 99, "name": "Pack", "category": "dlc"}], t + [a]) == t                # a Wii U title, whole
