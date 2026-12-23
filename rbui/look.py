"""What's drawn asks the disk every frame: is this game here, how much is free, is the converter installed.
Looker answers with what it knew, at once, and looks again off the UI thread: a slow card, a sleeping
drive or a share that's gone away never holds up a frame.

    app.look(key, fn)       # while drawing: fn()'s last answer; anywhere else: fn(), as it is now

What's acted on is never a remembered answer: a button's action asks the library itself."""
import queue
import threading
import time

import rommlib


class Looker:
    KEEP = 1.0              # seconds an answer is drawn before it's asked for again
    MOST = 4000             # answers kept: then it starts over

    def __init__(self):
        self.known = {}                     # key -> [answer, when it was asked for, its stamp, being asked]
        self.todo = queue.SimpleQueue()
        self.thread = None

    def get(self, key, fn, stamp=None, first=None, keep=None):
        """fn()'s last answer for key. One more than keep (KEEP) seconds old, or of another stamp (what
        changes when the answer may have), is asked for again in the background. The first time there's
        nothing to show yet: first() says it when it can (None: it can't) and is checked in the
        background; else fn() itself, here and now."""
        now = time.monotonic()
        got = self.known.get(key)
        if got is None:
            if len(self.known) >= self.MOST:
                self.known.clear()
            guess = first() if first else None
            if guess is None:
                self.known[key] = [fn(), now, stamp, False]
                return self.known[key][0]
            got = self.known[key] = [guess, 0.0, stamp, False]
        known = got[0]
        if not got[3] and (now - got[1] >= (self.KEEP if keep is None else keep) or got[2] != stamp):
            got[1], got[2], got[3] = now, stamp, True
            self.todo.put((got, fn))
        if got[3]:
            self.start()
        return known

    def warm(self, key, fn, stamp=None):
        """Ask for an answer before anything draws it, so the first frame that does needn't wait for the disk."""
        def ask():
            now = time.monotonic()
            self.known.setdefault(key, [fn(), now, stamp, False])
        self.later(ask)

    def later(self, fn):
        """fn() in the background, in turn with the looks: it keeps its answer itself."""
        self.todo.put(([None, 0.0, None, True], fn))
        self.start()

    def start(self):
        """The thread that looks, if it isn't there yet (or couldn't start when something was asked)."""
        if self.thread is None:
            t = threading.Thread(target=self._run, name="look", daemon=True)
            try:
                t.start()
            except RuntimeError:                # (no room for a thread just now: tried again at the next look)
                return
            self.thread = t

    def _run(self):
        while True:
            got, fn = self.todo.get()
            try:
                got[0] = fn()
            except Exception as e:                  # noqa: BLE001 — what was known stays up
                rommlib.log_once("look " + e.__class__.__name__, "look: %r" % e)
            finally:
                got[3] = False
