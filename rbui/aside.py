"""Small writes a button asks for (a choice saved, a task taken out of a queue) wait for the card: half a
second on a slow one, with the screen standing still. Asides does them on a thread of its own, one after
another in the order they were asked for, so none overtakes the one before it.

    app.aside(fn, done, err)    # fn() off the UI thread; then done(its answer) or err(what it raised) on it

What must be on disk before something else happens calls settle() first: the app closing, a helper process
about to be started, a background look at what was just written."""
import collections
import threading

import rommlib


class Asides:
    def __init__(self, post):
        self.post = post                    # hands a function to the UI thread
        self.todo = collections.deque()     # (fn, done, err), the oldest first
        self.cv = threading.Condition()
        self.turn = threading.RLock()       # held while one is done: one at a time, whoever does it
        self.thread = None

    def do(self, fn, done=None, err=None):
        with self.cv:
            self.todo.append((fn, done, err))
            self.cv.notify()
            if self.thread is not None:
                return
            self.thread = t = threading.Thread(target=self._run, name="aside", daemon=True)
        try:
            t.start()
        except RuntimeError:                # (a box out of threads: here and now, then)
            self.thread = None
            self.settle()

    def _one(self):
        """Do the oldest; False when there's none."""
        with self.turn:
            with self.cv:
                if not self.todo:
                    return False
                fn, done, err = self.todo.popleft()
            try:
                got = fn()
            except Exception as e:          # noqa: BLE001 — said, and the next one goes on
                if err:
                    self.post(lambda e=e: err(e))
                else:
                    rommlib.log("aside: %r" % e)
            else:
                if done:
                    self.post(lambda: done(got))
            return True

    def settle(self):
        """Everything asked for so far is done when this returns, by this thread if the other hasn't got to it."""
        while self._one():
            pass

    def _run(self):
        while True:
            with self.cv:
                while not self.todo:
                    self.cv.wait()
            self._one()
