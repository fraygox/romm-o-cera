"""Which of RomM's games the ones from elsewhere are (rommlib.find_copy), asked off the UI thread, one at a time, for
the game in focus and the rows in view: a screen draws what's known so far."""
import time

import rommlib


class Found:
    """app.found."""
    READ_UP_TO = 32 << 20       # a file up to this is read to know it by what's in it (a bigger one: only when it's to be replaced)
    AGAIN = 30.0                # seconds before RomM is asked again after it couldn't be
    MOST = 4000                 # answers kept: then it starts over

    def __init__(self, app):
        self.app = app
        self.known, self.busy, self.until = {}, None, 0.0       # {the game: (RomM's record or None, how)}

    @staticmethod
    def key(g):
        return g["path"], g["size"], g["when"]

    def of(self, g):
        """(RomM's record of it, how it was found), (None, None) when RomM hasn't got it, None while that isn't known."""
        k = self.key(g)
        got = self.known.get(k)
        if got is None and self.busy is None and time.monotonic() >= self.until and self.app.platforms:
            self.busy = mine = object()                          # (another server meanwhile: forget() drops the answer)

            def keep(res):
                if self.busy is mine:
                    self.busy = None
                    if len(self.known) >= self.MOST:
                        self.known.clear()
                    self.known[k] = res

            def failed(_e):
                if self.busy is mine:
                    self.busy, self.until = None, time.monotonic() + self.AGAIN
            self.app.bg(lambda: self.ask(g, self.READ_UP_TO), keep, failed)
            got = self.known.get(k)
        return got

    def ask(self, g, most=None, cancel=None):
        """The same, here and now (blocking: off the UI thread), as rommlib.find_copy. RommError: RomM can't be asked."""
        got = self.known.get(self.key(g))
        # (not found, or by its title only, without reading all of it: read now)
        if got and (most is not None or got[0] and got[1] != "title"):
            return got
        return rommlib.find_copy(self.app.api, g["system"], self.app.platform_ids(g["system"]), g, most, cancel)

    def away(self):
        """RomM couldn't be asked just now."""
        return time.monotonic() < self.until

    def forget(self):
        """Another server: its games are others."""
        self.known, self.busy, self.until = {}, None, 0.0
