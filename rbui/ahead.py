"""Artwork for the games next to the one in focus, fetched from RomM before it's asked for: over Wi-Fi the
fetch is nearly all of the wait for a picture. Only into the cover cache on the disk, so it takes no memory
and nothing is decoded that may never be drawn.

It keeps out of the way: one at a time, only while nothing on screen waits for a picture, only once the focus
rests, and only the few games a next press can reach. A new wish takes the place of the one before."""
import threading
import time

import rommlib

REST = 0.15                 # seconds the focus stays before anything is fetched for it
MOST = 24                   # pictures wished for at once
AWAY = 30                   # seconds without any after RomM couldn't send one
KNOWN = 4000                # pictures remembered as had


class Ahead:
    def __init__(self, app):
        self.app = app
        self.cv = threading.Condition()
        self.sig, self.since = None, 0.0    # what the screen wishes for now, and since when
        self.make = None                    # its list isn't worked out yet: makes it
        self.todo = []                      # [(key, fetch)], the likeliest first
        self.had = {}                       # keys fetched, or that RomM has nothing for (a dict: in order)
        self.now = None                     # the key being fetched
        self.until = 0.0                    # none before this (RomM is away)
        self.thread = None

    def want(self, sig, make):
        """Called with each frame. sig: changes when what's next to the focus does; make() -> [(key, fetch)]:
        app.art's key, and what puts the picture in the cache (blocking), called once the focus rests."""
        if not self.app.live:
            return
        now = time.monotonic()
        if sig != self.sig:
            with self.cv:
                self.sig, self.since, self.make, self.todo = sig, now, make, []
            return
        if self.make is None or now - self.since < REST or now < self.until or self.app.cover_loader.pending():
            return
        make, self.make = self.make, None
        todo = [(k, f) for k, f in make()[:MOST] if k not in self.had and k not in self.app.covers]
        if not todo:
            return
        with self.cv:
            self.todo = todo
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, name="ahead", daemon=True)
                self.thread.start()
            self.cv.notify_all()

    def join(self, key):
        """The picture is wanted now: if it's being fetched here, wait for it rather than fetch it twice."""
        with self.cv:
            while self.now == key:
                self.cv.wait(1)

    def forget(self):
        """Another server, or the cache was cleared."""
        with self.cv:
            self.sig, self.make, self.todo, self.until = None, None, [], 0.0
            self.had = {}

    def _run(self):
        while True:
            with self.cv:
                while not self.todo:
                    self.cv.wait()
                had, todo = self.had, self.todo
                key, fetch = self.todo.pop(0)
                self.now = key
            try:
                if self.app.cover_loader.pending():         # the screen waits for one: that first
                    if not self._yield(todo):
                        continue
                if key not in self.app.covers:
                    fetch()
                had[key] = True
                if len(had) > KNOWN:
                    for k in list(had)[:KNOWN // 4]:
                        had.pop(k, None)
            except Exception as e:                          # noqa: BLE001 — asked for again when it's drawn
                rommlib.log_once("ahead " + e.__class__.__name__, "artwork ahead: %s" % e.__class__.__name__)
                with self.cv:
                    if had is self.had:                     # (else another server's by now)
                        self.todo, self.until = [], time.monotonic() + AWAY
            finally:
                with self.cv:
                    self.now = None
                    self.cv.notify_all()

    def _yield(self, todo):
        """Wait till the screen has its pictures. False: the focus moved on, or it takes too long to be worth it."""
        with self.cv:
            key, self.now = self.now, None                  # (nobody waits for this one meanwhile)
            self.cv.notify_all()
        end = time.monotonic() + 5
        while self.app.cover_loader.pending() and time.monotonic() < end:
            time.sleep(0.02)
        with self.cv:
            if self.todo is not todo:
                return False
            if self.app.cover_loader.pending():
                self.todo = []
                return False
            self.now = key
            return True


def beside(rows, sel, visible, per=1, tiles=False):
    """[(rom, its big picture?)] next to rows[sel], the likeliest to be asked for first: the game a press
    away on each side, a few further on, then (tiles: the list draws covers) the covers of the page after and
    of the one before (of a wall: the next two rows, and the row above). visible: the range of rows drawn; per: games in a row."""
    out, n = [], len(rows)
    steps = [per, 1, -1, -per, 2, 2 * per] if per > 1 else [1, -1, 2, 3, -2, 4]
    for d in dict.fromkeys(steps):
        if 0 <= sel + d < n and rows[sel + d]:
            out.append((rows[sel + d], True))
    if tiles and len(visible):
        after, before = (2 * per, per) if per > 1 else (len(visible), len(visible))
        for i in list(range(visible[-1] + 1, min(n, visible[-1] + 1 + after))) + \
                list(range(max(0, visible[0] - before), visible[0])):
            if rows[i]:
                out.append((rows[i], False))
    return out
