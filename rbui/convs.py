"""What the conversion worker (rb_chd.py) publishes, for the screens that show it (Activity, On this box,
Conversions): each asks again every second, and a big queue is a file for every game in it. Conversions reads
them off the UI thread and only what changed since; a screen draws what was read last."""
import json
import os
import threading
import time

import rommlib
from rbui.look import Looker

FRONT = "0000000000000-"    # what rommlib.queue_task_first() puts before a task's name
SIZES_KEPT = 60             # seconds a waiting task's size on disk is drawn before it's looked at again


class Seen:
    """One reading. rows: box_data.conversion_rows(); held: compressing is paused; state: rommlib.conversions_state()."""
    __slots__ = ("rows", "held", "state", "at")

    def __init__(self, rows=(), held=False, state=None, at=0.0):
        self.rows, self.held, self.at = list(rows), held, at
        self.state = state or {"current": {}, "queue": [], "results": []}


class Reader:
    """rommlib.conversions_state() again and again: a task's file is read once, and again when it was written since."""

    def __init__(self):
        self.tasks = {}             # name -> (its file's stamp, the task)
        self.results = (None, [])   # (the results file's stamp, its last lines)
        self.sizes = {}             # name -> (when, bytes)

    @staticmethod
    def stamp(st):
        return st.st_mtime_ns, st.st_size, st.st_ino

    def state(self, recent=60):
        cur, tasks = rommlib.conversion_current(), {}
        try:
            with os.scandir(rommlib.CHD_QUEUE_DIR) as it:
                for e in it:
                    if not e.name.endswith(".json"):
                        continue
                    try:
                        stamp, had = self.stamp(e.stat()), self.tasks.get(e.name)
                        if had is None or had[0] != stamp:
                            with open(e.path) as f:
                                had = (stamp, json.load(f))
                    except (OSError, ValueError):       # half-written, or taken meanwhile: asked again next time
                        had = (None, None)
                    tasks[e.name] = had
        except OSError:
            pass
        self.tasks = tasks
        self.sizes = {n: v for n, v in self.sizes.items() if n in tasks}
        path = rommlib.chd_results_path()
        try:
            stamp = self.stamp(os.stat(path))
            if self.results[0] != stamp:
                with open(path) as f:
                    self.results = (stamp, [json.loads(l) for l in f.readlines()[-recent:] if l.strip()])
        except (OSError, ValueError):
            self.results = (None, [])
        return {"current": cur, "queue": [(n, tasks[n][1]) for n in sorted(tasks)], "results": list(self.results[1])}

    def size(self, name, measure):
        """measure(): what the task's sources take on the box, kept a while."""
        now = time.monotonic()
        got = self.sizes.get(name)
        if got is None or not 0 <= now - got[0] < SIZES_KEPT:
            got = self.sizes[name] = (now, measure())
        return got[1]


class Conversions:
    """app.convs. now(): the last reading, one more than KEEP seconds old asked for again in the background
    (in a test or a screenshot: read here and now)."""
    KEEP = 1.0

    def __init__(self, app, rows):
        self.app, self.rows_of = app, rows          # rows(state, size): box_data.conversion_rows
        self.reader = Reader()
        self.seen, self.read_once = Seen(), False
        self.asked, self.busy = -1e9, False
        self.changed = 0                            # what's read since before the last change here is read again
        self.lock = threading.Lock()                # held while seen is replaced
        # held while the queue's folder is read (its names, then each task) or changed here: a task renamed between
        # the two was in neither, and gone from the list (the highlight off it) till the next look
        self.disk = threading.Lock()
        self.looker = Looker()                      # a thread of its own: another look may be stuck on a sleeping drive
        self.renamed = {}                           # a task's name -> its name since Convert next moved it to the front
        self.moves = []                             # changes to the queue not on disk yet: rows -> rows, drawn already
        self.holding, self.holds = None, 0          # Pause or Resume just pressed: said so till it's on disk (how many aren't)

    @property
    def known(self):
        """Something was read: until then nothing here isn't to be said."""
        return self.read_once or not self.app.live

    def read(self):
        with self.disk:
            state = self.reader.state()
        held = rommlib.conversions_held() if self.holding is None else self.holding
        return Seen(self.rows_of(state, self.reader.size), held, state, time.time())

    def now(self):
        if not self.app.live:
            self.seen = Seen(self.rows_of(), rommlib.conversions_held(), rommlib.conversions_state(), time.time())
            return self.seen
        now = time.monotonic()
        if not self.busy and now - self.asked >= self.KEEP:
            self.busy, self.asked = True, now
            self.looker.later(self._look)
        elif self.busy:
            self.looker.start()                     # (asked for when no thread could start: tried again)
        return self.seen

    def _look(self):
        try:
            while True:
                n = self.changed
                got = self.read()
                with self.lock:
                    if n == self.changed:
                        for move in self.moves:
                            got.rows = move(got.rows)
                        self.seen, self.read_once = got, True
                        return
        finally:
            self.busy = False

    def again(self):
        """Something was changed here (a task taken out, compressing paused): read again at once."""
        with self.lock:
            self.changed += 1
        self.asked = -1e9

    def _move(self, move, write, done):
        """Change the queue: drawn so at once (move: rows -> rows), written in a moment (write() -> False:
        it wasn't there any more), then done(whether it went), with the queue read again."""
        def over(ok):
            with self.lock:
                self.moves.remove(move)
            self.again()
            done(ok)
        def write_alone():
            with self.disk:
                return write()
        with self.lock:
            self.moves.append(move)
            s = self.seen
            self.seen = Seen(move(s.rows), s.held, s.state, s.at)
        self.again()
        self.app.aside(write_alone, over, lambda e: over(False))

    def name_now(self, name):
        """What the task drawn as name is called in the queue now (Convert next renames it, a moment after it's drawn so)."""
        while name in self.renamed:
            name = self.renamed[name]
        return name

    def same(self, a, b):
        """Two names of one task."""
        return self.name_now(a) == self.name_now(b)

    def drop(self, name, done):
        """Take a waiting task out of the queue."""
        self._move(lambda rows: [r for r in rows if r["kind"] != "queued" or not self.same(r["name"], name)],
                   lambda: rommlib.drop_queue_task(self.name_now(name)), done)

    def first(self, name, done):
        """Have a waiting task converted next."""
        def move(rows):
            it = [r for r in rows if r["kind"] == "queued" and self.same(r["name"], name)]
            rest = [r for r in rows if r not in it]
            at = next((i for i, r in enumerate(rest) if r["kind"] != "running"), len(rest))
            return rest[:at] + it + rest[at:]

        def over(ok):
            if not ok:
                with self.lock:
                    self.renamed.pop(was, None)
            done(ok)
        # (its new name is known from here on, not once it's written: only this thread changes names, so none
        # changes while the UI looks for a row by its name)
        with self.lock:
            was = self.name_now(name)
            self.renamed[was] = FRONT + was
        self._move(move, lambda: rommlib.queue_task_first(was), over)

    def hold(self, on):
        """Pause (on) or resume compressing: drawn so at once, on disk in a moment."""
        self.holding, self.holds = on, self.holds + 1
        s = self.seen
        self.seen = Seen(s.rows, on, s.state, s.at)
        self.again()

    def held(self):
        """What hold() asked for is on disk, or couldn't be put there."""
        self.holds -= 1
        if not self.holds:                          # (else pressed again since)
            self.holding = None
        self.again()
