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
