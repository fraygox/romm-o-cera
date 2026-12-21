"""Search: the query as the page's title, the shared keyboard under it and RomM's top matches
beside it, live a moment after typing. Start (or R, or the Search key) lists every match
(GameListScreen, in games.py)."""
import time

import pygame
from rommlib import human_size, tr as _
from rbui import pads, theme
from rbui.theme import T, W
from rbui.draw import fit_line, focus_box, installed_mark, leading, marquee, measure, rom_title, rrect, text, wrap
from rbui.screens.game import GameScreen
from rbui.screens.text_input import KeyboardScreen
from rbui.widgets.keyboard import Keyboard
from rbui.widgets.spotlight import M
from rbui.widgets.tiles import cover

TITLE_Y = 83                # the query's top (h1)
COL_X = 832                 # the matches' column, to W - M
MATCH_W = 36                # a match's cover
MATCH_H, MATCH_GAP = 48, 8  # a match's height (T() of it) and the room between two
MATCH_MAX = 8


class SearchScreen(KeyboardScreen):
    """Search on the shared keyboard, the Top matches beside it (live, a moment after typing)."""
    COL = pygame.Rect(COL_X, TITLE_Y, W - M - COL_X, 662 - TITLE_Y)

    @property
    def MATCH_Y(self):
        """The keyboard's and the matches' top: 185, lower when larger text needs it under the query."""
        f = self.f
        return max(185, round(TITLE_Y + (f.h1.get_height() + f.body.get_height()) / theme.K + 2 + 16))

    def kb_rect(self):
        return self.kb.rect_at(M, self.MATCH_Y)

    def __init__(self, app, platform=None, collection=None):
        super().__init__(app)
        self.platform = platform
        self.collection = collection      # search inside this collection only
        self.kb = Keyboard(_("Search"), self.go, context="search", maxlen=60, y_key="space",
                           on_change=self.typed, on_touch=self.unpick)
        self.preview = []
        self.preview_total = None
        self.preview_error = None       # why the last look for matches failed
        self.preview_q = None           # the query the matches shown were found for
        self.pending_at = None
        self.pick = None                  # the focused Top match; None: the keyboard has focus
        self.match_n = MATCH_MAX          # how many matches fit (larger text: fewer), as last drawn

    def enter(self):
        # back from a match's page: a version downloaded or deleted there changes which copy
        # stands for its game, so the matches are looked for again
        if self.preview:
            self.pending_at = time.time()

    @property
    def query(self):
        return self.kb.value

    @query.setter
    def query(self, v):
        self.kb.value = v

    def crumbs(self):
        out = [_("Search")]
        if self.platform:
            out.append(self.platform.get("display_name") or self.platform["name"])
        elif self.collection:
            out.append(self.where())
        return out

    def where(self):
        """What is searched, for the crumbs and the line under the query."""
        if self.platform:
            return self.platform.get("display_name") or self.platform["name"]
        if self.collection:
            return self.collection.get("full") or self.collection.get("name") or _("this collection")
        return _("all games")

    def searching(self):
        """The line under the query: what Search looks through."""
        if self.platform or self.collection:
            return _("Searching %s") % self.where()
        return _("Searching all games in RomM")

    def hints(self):
        if self.pick is not None:
            return [("A", _("Open")), ("B", _("Keyboard"))] + ([] if pads.INPUT_MODE["kb"] else [("START", _("Search"))])
        # (the matches and the symbols are said here, once: no line under the keys repeats the bar)
        more = [("LEFT RIGHT", _("Top matches"))] if self.shown_n() else []
        return self.kb.hints() + more + [("L", _("Symbols")), ("B", _("Back"))]

    def typed(self):
        self.pending_at = time.time() + 0.45
        if not self.query:
            self.preview, self.preview_total = [], None

    @property
    def text_entry(self):
        """A physical keyboard types here, except on the Top matches (Enter opens one)."""
        return self.pick is None

    def type_text(self, s):
        self.pick = None
        self.kb.type_text(s)

    def unpick(self):
        self.pick = None                  # a key tapped after a match was open types, not reopens it

    def open(self, rom):
        """A Top match opens the game's page (its verb and menu are there)."""
        self.app.push(GameScreen(self.app, rom))

    def tap_pick(self, i):
        self.pick = None                  # a tap opens it; focus stays with the keyboard
        self.open(self.preview[i])

    # -- the matches' column
    def pitch(self):
        return T(MATCH_H) + MATCH_GAP

    def match_y(self, i):
        return self.MATCH_Y + i * self.pitch()

    def match_rect(self, i):
        """Match i's row (its tap target and focus box)."""
        return pygame.Rect(self.COL.left - 10, self.match_y(i) - 4, self.COL.width + 20, T(MATCH_H) + 8)

    def fit_n(self):
        """How many matches fit above the content's foot at this text size."""
        return max(1, min(MATCH_MAX, (662 - self.MATCH_Y + MATCH_GAP) // self.pitch()))

    def shown_n(self):
        return min(len(self.preview), self.match_n)

    def pick_action(self, a):
        """Focus on the Top matches: up/down among them, left/right back to the
        keyboard row beside the focused one, B too."""
        n = self.shown_n()
        if a in ("up", "down") and n:
            self.pick = max(0, min(n - 1, self.pick + (1 if a == "down" else -1)))
        elif a in ("left", "right", "back"):
            row = self.kb.row_at(self.match_y(self.pick) + T(MATCH_H) // 2, self.kb_rect())
            self.kb.enter("left" if a == "right" else "right", row)
            self.pick = None
        elif a == "ok" and n:
            self.open(self.preview[self.pick])
        elif a in ("start", "r1"):
            self.go()

    def action(self, a):
        if self.pick is not None:
            return self.pick_action(a)
        n = self.shown_n()
        if a in ("left", "right") and n and self.kb.at_edge(a):
            # past the keyboard's edge: the match beside the focused row
            mid = self.kb.row_mid(self.kb_rect())
            self.pick = max(0, min(n - 1, int((mid - self.MATCH_Y) // self.pitch())))
        elif a == "back":
            self.app.pop()
        else:
            self.kb.action(a)

    def go(self):
        from rbui.screens import games            # (games imports this module: asked when used)
        q = self.query.strip()
        if len(q) < 2:
            self.app.toast(_("Type at least 2 characters"), theme.AMBER)
            return
        self.app.push(games.GameListScreen(self.app, _("Search"), platform=self.platform,
                                           collection=self.collection, search=q))

    def live_preview(self):
        if self.pending_at and time.time() >= self.pending_at:
            from rbui.screens import games        # (as in go)
            self.pending_at = None
            q = self.query.strip()
            if len(q) < 2:
                self.preview, self.preview_total = [], None
                return
            app = self.app
            pids = [self.platform["id"]] if self.platform else [p["id"] for p in app.platforms]
            col = (self.collection["param"], self.collection["id"]) if self.collection else None

            self.preview_gen = gen = getattr(self, "preview_gen", 0) + 1    # an earlier look still out is not taken
            box = games.queue_sig(app)

            def failed(e, q=q):
                if q == self.query.strip() and gen == self.preview_gen:
                    self.preview, self.preview_total, self.preview_error = [], None, str(e)

            def done(page, q=q):
                if q == self.query.strip() and gen == self.preview_gen:
                    self.preview_error = None
                    self.preview_q = q
                    self.preview = page.get("items", [])
                    self.preview_total = page.get("total")
                    if self.pick is not None:
                        self.pick = min(self.pick, self.shown_n() - 1) if self.preview else None
                    if box != games.queue_sig(app):       # the box's games changed while it was asked: looked for again
                        self.pending_at = time.time()

            def call():
                one = bool(app.cfg.get("one_per_game", True)) and not col      # as the list of results is asked
                page = app.api.roms(platform_ids=pids, search=q, limit=250, collection=col, group=one)
                if one:
                    games.here_first(app, page, games.search_keeps(q))     # (the copy here only when it's found too)
                page["items"] = games.rank_search(q, page.get("items", []))[:MATCH_MAX]
                return page
            app.bg(call, done, failed)

    # -- drawing
    def state(self):
        """What the matches' column shows: "offline", "short" (under 2 characters), "waiting"
        (asked, no answer yet), "failed", "none" or "matches"."""
        q = self.query.strip()
        if len(q) < 2:
            return "short"
        if self.preview:
            return "matches"
        if not self.app.platforms and self.app.error:
            return "offline"
        if self.pending_at or self.preview_total is None and not self.preview_error:
            return "waiting"
        if self.preview_error:
            return "failed"
        return "none"

    def draw(self, c):
        self.live_preview()
        f = self.f
        self.match_n = self.fit_n()
        focused = self.pick is None
        # the query, as the page's title, and what's searched under it
        x, kr = M, self.kb_rect()
        th = f.h1.get_height() / theme.K
        room = kr.width
        q = self.query
        if q:
            r = fit_line(c, q, (x, TITLE_Y), theme.TEXT, room - 12, (f.h1, f.h2), bg=theme.BG, slot="search-query")
            # (too long for the title: it slides to show its end; the caret stays at the line's end)
            cx = min(r.right, x + room - 12) + 3
        else:
            fit_line(c, _("Type a name"), (x + 10, TITLE_Y), theme.FAINT, room - 22, (f.h1, f.h2), bg=theme.BG,
                     slot="search-placeholder")
            cx = x                                       # the caret before the placeholder
        if focused and int(self.app.t * 2) % 2 == 0:
            rrect(c, theme.TEXT, (cx, TITLE_Y + 4, 2, th - 8), 1)
        meta_y = TITLE_Y + th + 2
        fit_line(c, self.searching(), (x, meta_y), theme.DIM, room, (f.body, f.small), bg=theme.BG,
                 slot="search-where")
        self.kb.draw(c, f, kr, focused, self.app.hit)
        self.draw_matches(c)

    def draw_matches(self, c):
        f, col = self.f, self.COL
        x, w = col.left, col.width
        hh = f.h3.get_height() / theme.K
        base = TITLE_Y + f.h1.get_height() / theme.K - hh - 4      # "Top matches" on the query's foot
        tw = 0
        st = self.state()
        if st == "matches" and self.preview_total is not None:
            tw = text(c, f.small, _("{:,} found").format(self.preview_total), (col.right, base + hh - f.small.get_height() / theme.K),
                      theme.DIM, "topright").width + 16
        fit_line(c, _("Top matches"), (x, base), theme.TEXT, w - tw, (f.h3, f.body), bg=theme.BG,
                 slot="search-top")
        y = self.MATCH_Y
        if st == "matches":
            return self.draw_rows(c)
        if st == "short":
            return self.message(c, y, _("Start typing and matches show up here."),
                                _("Two letters are enough; the Search key lists every match."))
        if st == "waiting":
            return self.message(c, y, "", _("Searching…"))
        if st == "offline":
            return self.message(c, y, _("Can't reach RomM"), self.app.error, theme.RED)
        if st == "failed":
            return self.message(c, y, _("Couldn't search: %s") % self.preview_error,
                                _("It's asked again as you type."), theme.RED)
        q = self.query.strip()
        if self.platform or self.collection:
            head = _("No game in %(where)s has “%(query)s” in its name.") % {"where": self.where(), "query": q}
            advice = _("Fewer letters find more, or search all games from Home.")
        else:
            head = _("No game in RomM has “%s” in its name.") % q
            advice = _("Fewer letters find more; a platform's own search looks in one place.")
        self.message(c, y, head, advice)

    def message(self, c, y, head, body, color=None):
        """A sentence or two where the matches go: head in body TEXT (color: RED for a failure),
        body in body DIM, both wrapped by whole words."""
        f, col = self.f, self.COL
        L = leading(f.body, 30)
        bh = f.body.get_height() / theme.K
        for words, colr in ((head, color or theme.TEXT), (body, theme.DIM)):
            if not words:
                continue
            lines = wrap(f.body, words, col.width, max_lines=4, whole_words=True)
            for k, ln in enumerate(lines):
                text(c, f.body, ln, (col.left, y + k * L), colr)
            y += L * (len(lines) - 1) + bh + 10

    def draw_rows(self, c):
        f, col, app = self.f, self.COL, self.app
        mh = T(MATCH_H)
        bh, sh = f.body.get_height() / theme.K, f.small.get_height() / theme.K
        rows = list(enumerate(self.preview[:self.match_n]))
        if self.pick is not None:                       # the focused one last: its box over the gap
            rows.sort(key=lambda r: r[0] == self.pick)
        for i, rom in rows:
            y = self.match_y(i)
            box = self.match_rect(i)
            app.hit(box, lambda i=i: self.tap_pick(i))
            on = i == self.pick
            if on:
                focus_box(c, box, 10)
            ch = min(mh, MATCH_W * 4 // 3)
            cover(c, app, rom, (col.left, y + (mh - ch) / 2, MATCH_W, ch), radius=4, label=False)
            tx = col.left + MATCH_W + 14
            right = col.right
            if app.rom_status(rom)[0] == "installed":
                installed_mark(c, (right - 8, y + mh / 2), 8)
                right -= 30
            top = y + (mh - bh - sh - 2) / 2
            bg = theme.PANEL_HI if on else theme.BG
            marquee(c, f.body, rom_title(rom), (tx, top), theme.TEXT, maxw=right - tx, focused=on, key=rom.get("id"),
                    bg=bg, slot=("search-match", i))
            pl = app.platform_by_id.get(rom.get("platform_id")) or {}
            name = pl.get("display_name") or pl.get("name") or rom.get("platform_display_name") or ""
            size = human_size(rom.get("fs_size_bytes")) if rom.get("fs_size_bytes") else ""
            sub = ", ".join(b for b in (name, size) if b)
            if sub and measure(f.small, sub) > right - tx and pl.get("_system") and size:
                sub = "%s, %s" % (pl["_system"], size)     # a long platform name: its short one
            fit_line(c, sub, (tx, top + bh + 2), theme.DIM, right - tx, (f.small, f.tiny), bg=bg,
                     slot=("search-match-sub", i))

