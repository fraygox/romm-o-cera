"""What every screen builds on: Screen, ListScreen and the letter-jump helpers."""
import time
import unicodedata

import pygame
from rommlib import tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.theme import H, W
from rbui.draw import measure, rrect, scroll_text, scrollbar, text, tick_box
from rbui.modals import ActionMenu


# ------------------------------------------------------------------ screens

class RowHeight:
    """A list's ROW_H: its height at Default, grown with the text size (theme.T). Set by
    ListScreen.__init_subclass__ for a whole number written as ROW_H in a class body."""
    def __init__(self, h):
        self.h = h

    def __get__(self, obj, cls=None):
        return theme.T(self.h)


class RowCount:
    """A list's ROWS: as many of its rows as fit, at the text size, where ROWS rows fit with text
    at 1.0 (rows grow with the text, Default's included; the room they're drawn in doesn't). An
    instance's own self.ROWS = n still wins (a non-data descriptor)."""
    def __init__(self, n):
        self.n = n

    def __get__(self, obj, cls=None):
        h0 = next((getattr(k.__dict__["ROW_H"], "h", None) for k in (cls or type(obj)).__mro__ if "ROW_H" in k.__dict__), None)
        if h0 is None or not isinstance(h0, int):
            return self.n                   # (a ROW_H of its own making: the screen sizes its rows)
        return max(1, self.n * h0 // theme.T(h0))


class Screen:
    def __init__(self, app):
        self.app = app
        self.f = app.fonts

    def enter(self):
        pass

    def leave(self):
        """Back from this screen (app.pop), once the one under it is shown again."""

    def remember(self):
        """Save what the screen remembers for next time (a text's place). Called whichever way
        it goes: Back (its leave() calls it), Home from anywhere, the app quitting."""

    def crumbs(self):
        return []

    def nav_key(self):
        """What a move changed beyond sel/scroll (the app plays the move sound when it differs)."""
        return None

    def trail(self, *more):
        """Crumbs that follow the way here: the screen below's, then ours."""
        st = self.app.stack
        i = next((k for k, s in enumerate(st) if s is self), len(st))
        return (st[i - 1].crumbs() if i > 0 else []) + list(more)

    def hints(self):
        return [("A", _("Select")), ("B", _("Back"))]    # i18n: the A button's hint: open or choose what's focused

    def action(self, a):
        if a == "back":
            self.app.pop()

    def draw(self, c):
        pass

    load_error = None               # why the screen's list couldn't load: drawn instead of "nothing here"
    LOAD_ERROR_HEAD = N_("Couldn't load this list")      # (a screen's own: N_() it too; drawn through trv)

    def load_failed(self, attr):
        """The err callback of a list load: an empty list, and the reason kept so
        draw() says what went wrong instead of a reassuring "nothing here"."""
        def failed(e):
            self.load_error = str(e) or e.__class__.__name__
            setattr(self, attr, [])
            self.app.toast(self.load_error, theme.RED)
        return failed

    def draw_load_error(self, c, y=86):
        """True (and drawn) when the last load failed."""
        if not self.load_error:
            return False
        text(c, self.f.h3, _v(self.LOAD_ERROR_HEAD), (56, y), theme.RED)
        scroll_text(c, self.f.body, _("%s. Go back and open it again to try once more.") % self.load_error.rstrip("."),
                    (56, y + 38, W - 112, 3 * 26), theme.DIM, bg=theme.BG, line_h=26, slot="load-error")
        return True

    # -- working out what a confirmation or a menu needs before it opens (what a delete takes,
    # each file pinned as it is): off the UI thread, so many picks or a slow card never freeze the app
    planning = None                 # (token, since) while plan() works
    PLAN_PILL = False               # a screen with no place of its own for planning_note(): the app says it
                                    # in a pill (draw_toasts) and lets only Back through meanwhile (dispatch)
    PLAN_SAYS_AFTER = 0.3           # a plan that takes longer says so (a quick one never flickers)

    def plan(self, work, show, key=None):
        """work() runs in the background (app.bg), then show(its result) here, on the UI thread: the
        confirmation or menu opens with exactly what work() found, so what it names and the pins it
        took of those files come from one pass. Meanwhile the screen is `planning`: its action()
        lets only Back through, planning_note() says it's working, and a second plan() starts
        nothing (False). The result is dropped, unseen, when by then another screen or popup is
        shown, the app has connected again, or key() (what was picked or focused) gives something
        else; so is a failure, which is otherwise said in a popup."""
        app = self.app
        if self.planning:
            return False
        token = object()
        self.planning = (token, time.time())

        def shown():
            stack = getattr(app, "stack", None)
            return (stack[-1] if stack else None, app.modal), (getattr(app, "conn_gen", None), key() if key else None)
        was = shown()

        def wanted():
            if not self.planning or self.planning[0] is not token:
                return False
            self.planning = None
            now = shown()
            return was[0][0] is now[0][0] and was[0][1] is now[0][1] and was[1] == now[1]
        app.bg(work, lambda res: wanted() and show(res), lambda e: wanted() and app.toast(str(e), theme.RED))
        return True

    def planning_note(self):
        """What the screen says while plan() works, once it has taken a moment; "" otherwise."""
        p = self.planning
        return _("Looking through roms/…") if p and time.time() - p[1] >= self.PLAN_SAYS_AFTER else ""

    def tap_row(self, i):
        """Touch: first tap selects (detail panels update), second opens."""
        if getattr(self, "sel", None) == i:
            self.action("ok")
        else:
            self.sel = i

    def tap_now(self, i):
        """Touch: select and open in one tap (menus, settings, tiles)."""
        self.sel = i
        self.action("ok")


class Picks(dict):
    """A dict that counts its changes, for what's worked out from it once."""
    ver = 0

    def _counted(name):
        real = getattr(dict, name)

        def f(self, *a, **kw):
            self.ver += 1
            return real(self, *a, **kw)
        return f
    for _name in ("__setitem__", "__delitem__", "clear", "pop", "popitem", "setdefault", "update"):
        locals()[_name] = _counted(_name)
    del _name, _counted


def follow(was, now, i, key):
    """The focus of a list whose rows were read again: on the row it was on, wherever that is now (key(row): what makes
    it the same one; None: never followed), else in the same place."""
    k = key(was[i]) if 0 <= i < len(was) else None
    return i if k is None else next((n for n, r in enumerate(now) if key(r) == k), i)


class ListScreen(Screen):
    """A list of rows: sel/scroll, up/down a row, L/R a page, the visible
    window (scroll follows sel when drawn) and each row's tap target.
    `base`: tiles above the list, which sel counts first. All state here is
    class attributes: no __init__ or action/draw of its own, so a screen
    that skips its parents' __init__ or action still works."""
    def __init_subclass__(cls, **kw):
        """ROW_H and ROWS written as whole numbers grow and shrink with the text size: the rows
        get taller and fewer of them fit (a list scrolls)."""
        super().__init_subclass__(**kw)
        for name, kind in (("ROW_H", RowHeight), ("ROWS", RowCount)):
            v = cls.__dict__.get(name)
            if type(v) is int:
                setattr(cls, name, kind(v))

    ROWS, ROW_H = 9, 56
    STEP = None                  # L/R page step when it isn't ROWS (not PAGE: GameList's is its fetch size)
    base = 0
    sel = scroll = 0

    def listed(self):
        """The rows; a screen keeping them elsewhere overrides this."""
        return getattr(self, "items", None) or []

    def clamp(self, scroll=False):
        """After a reload: sel onto the last row if the list got shorter
        (and, with scroll, the window back over it at once)."""
        self.sel = max(0, min(self.sel, self.base + len(self.listed()) - 1))
        if scroll:
            self.scroll = min(self.scroll, self.sel)

    def move(self, d):
        self.sel = max(self.base, min(self.base + len(self.listed()) - 1, self.sel + d))

    def nav(self, a):
        """up/down a row, L/R and left/right a page, L2/R2 to the previous or
        next letter (or system) in a list with jumps; False when `a` isn't
        one of them or nothing's listed."""
        step = self.STEP or self.ROWS
        d = {"up": -1, "down": 1, "l1": -step, "r1": step, "left": -step, "right": step}.get(a)
        if not self.listed():
            return False
        if a in ("l2", "r2") and self.JUMP:
            if not self.jump(a == "r2") and len(self.letter_starts()) < 2 and self.JUMP_OFF:
                self.app.toast(_v(self.JUMP_OFF))
            return True
        if d is None:
            return False
        self.move(d)
        return True

    # -- L2/R2: letters in a list sorted by name, systems in one grouped by system
    JUMP = None                  # the hint ("A–Z", "System": N_() it, it's drawn through trv); None: no jumps
    JUMP_OFF = None              # said when the list isn't in an order that jumps right now (N_() it too)
    BUBBLE_AT = (W // 2, H // 2)
    bubble, bubble_until = None, 0.0

    def jump_label(self, row):
        """The run a row belongs to; None while the list isn't in an order that jumps."""
        return letter_of(row.get("name"))

    def letter_starts(self):
        """[(sel, label)] where each run of rows with the same label starts.
        Kept per list (and sort): hints() asks every frame."""
        rows = self.listed()
        key = (id(rows), len(rows), getattr(self, "sort", None))
        got = self.__dict__.get("_starts")
        if got and got[0] == key:
            return got[1]
        out = []
        for i, r in enumerate(rows):
            lab = self.jump_label(r) if r is not None else None
            if lab is None:
                out = []
                break
            if not out or out[-1][1] != lab:
                out.append((i + self.base, lab))
        self.__dict__["_starts"] = (key, out)
        return out

    def jump(self, forward):
        """To the first row of the next/previous run, put at the top of the list."""
        hit = letter_jump(self.letter_starts(), self.sel, forward)
        if hit:
            self.sel = hit[0]
            self.scroll = max(0, min(hit[0] - self.base, len(self.listed()) - self.ROWS))
            self.bubble, self.bubble_until = hit[1], time.time() + 0.7
        return hit

    def draw_bubble(self, c):
        draw_bubble(c, self.f, self.bubble, self.bubble_until, self.BUBBLE_AT)

    def list_hints(self, *own, back=None):
        """A list's hint bar: its own buttons (while picking, A and X say what
        they do then), L2/R2 and L/R when they do something here, then B (back:
        what it says, None: Back)."""
        own = list(own)
        back = _("Back") if back is None else back
        if self.picking or self.PICK_ALWAYS:
            n = self.pick_count()
            # i18n: Pick: the A button's hint that ticks the focused item, to act on several at once
            own = [("A", _("Pick")), ("X", _n("Act on {:,}", "Act on {:,}", n).format(n) if n else pads.ACTIONS)] + \
                [h for h in own if h[0] not in ("A", "X")]
            if not self.PICK_ALWAYS:
                back = _("Stop picking")
        n = len(self.listed())
        if self.JUMP and n and len(self.letter_starts()) > 1:
            own.append(("L2 R2", _v(self.JUMP)))
        # (L/R still page a long list: the bar keeps LB/RB for the tabs they are everywhere else)
        return own + [("B", back)]

    # -- picking several rows: one scheme on every list that acts on more than
    # one. X opens the list's menu, where "Pick several" starts picking. While
    # picking, A picks or unpicks the row and moves on, X opens the menu (what
    # to do with the picks first), B stops (the picks stay ticked until they're
    # used or cleared). Deleting or cancelling picks still asks first.
    PICKS = False                # this list can pick rows
    PICK_ALWAYS = False          # a list that's only for picking (Free up space): A always picks, B goes back
    PICK_ALL = True              # "Pick all" in the menu (not on game lists: RomM-sized)
    PICK_WHAT = "rows"           # what's picked, a key: "Pick several <what>" (pick_several_label has each)
    picking = False

    @property
    def picks(self):
        """pick_key -> row of the picked rows (made on first use: no __init__ here)."""
        return self.__dict__.setdefault("_picks", Picks())

    def pick_key(self, row):
        return row["path"]

    def pickable(self, row):
        return True

    def unpickable_why(self, row):
        return _("This one can't be picked")

    def picked(self):
        """The picked rows still listed, in list order."""
        p = self.picks
        return [r for r in self.listed() if r is not None and self.pick_key(r) in p] if p else []

    def pick_count(self):
        """len(picked()), counted again only when the list or the picks changed (asked for every frame, of thousands)."""
        rows, picks = self.listed(), self.picks
        if not picks:
            return 0
        got = self.__dict__.get("_counted")
        if got is None or got[0] is not rows or got[1:3] != (len(rows), picks.ver):
            got = self._counted = rows, len(rows), picks.ver, len(self.picked())
        return got[3]

    def showing_picks(self):
        return self.PICKS and (self.picking or self.PICK_ALWAYS or bool(self.picks))

    def toggle_pick(self, move=True):
        rows, i = self.listed(), self.sel - self.base
        if not 0 <= i < len(rows) or rows[i] is None:
            return
        r = rows[i]
        k = self.pick_key(r)
        if k in self.picks:
            del self.picks[k]
        elif self.pickable(r):
            self.picks[k] = r
        else:
            self.app.toast(self.unpickable_why(r), theme.AMBER)
        if move:
            self.move(1)

    def pick_all(self):
        """Pick every row that can be (all picked already: clear them)."""
        rows = [r for r in self.listed() if r is not None and self.pickable(r)]
        if rows and len(self.picked()) == len(rows):
            self.picks.clear()
        else:
            self.picks.update((self.pick_key(r), r) for r in rows)

    def pick_action(self, a):
        """X: the list's menu; while picking, A picks and B stops. False when
        `a` isn't one of those here."""
        if a == "x":
            self.open_menu()
        elif a == "ok" and (self.picking or self.PICK_ALWAYS):
            self.toggle_pick()
        elif a == "back" and self.picking and not self.PICK_ALWAYS:
            self.picking = False
        else:
            return False
        return True

    def tap_row(self, i):
        """Touch while picking: one tap picks or unpicks the row."""
        if self.picking or self.PICK_ALWAYS:
            self.sel = i
            self.toggle_pick(move=False)
        else:
            super().tap_row(i)

    def pick_entries(self, rows):
        """Menu rows for what to do with the picked rows (the screen's)."""
        return []

    def list_actions(self):
        """Menu rows acting on the whole list (the screen's)."""
        return []

    def list_controls(self):
        """Menu rows that change the list in place: sort, filters (the screen's)."""
        return []

    def menu_opens_at(self):
        """The label of the tab the menu opens at, when it has tabs (None: its first)."""
        return None

    def menu_title(self):
        n = self.pick_count()
        return _n("{:,} picked", "{:,} picked", n).format(n) if n else (self.crumbs() or [""])[-1]

    def act_entries(self, actions=None):
        """What to do with the picks, the whole-list actions (actions: those, in place of
        list_actions()), then picking itself."""
        rows = self.picked()
        e = self.pick_entries(rows) if rows else []
        e += self.list_actions() if actions is None else actions
        if self.PICKS:
            if self.picking and not self.PICK_ALWAYS:
                e.append((_("Stop picking"), "", lambda: setattr(self, "picking", False)))
            elif not self.PICK_ALWAYS:
                e.append((self.pick_several_label(), _("Then {A} picks, {X} acts on the picks, {B} stops"),
                          lambda: setattr(self, "picking", True)))
            can = [r for r in self.listed() if r is not None and self.pickable(r)] if self.PICK_ALL else []
            if can and len(rows) < len(can):
                e.append((_n("Pick all {:,}", "Pick all {:,}", len(can)).format(len(can)), "",
                          lambda: (self.pick_all(), setattr(self, "picking", True))))
            if rows:
                e.append((_("Clear picks"), "", self.picks.clear))
        return e

    def menu_entries(self):
        """What to do with the picks, the whole-list actions, picking itself,
        then (below a line) what changes the list in place."""
        ctl = self.list_controls()
        return self.act_entries() + ([None] + ctl if ctl else [])

    def pick_several_label(self):
        """The menu row that starts picking, for PICK_WHAT."""
        said = {"rows": _("Pick several rows"), "games": _("Pick several games"), "files": _("Pick several files"),
                "leftovers": _("Pick several leftovers"), "downloads": _("Pick several downloads"),
                "findings": _("Pick several findings")}
        return said.get(self.PICK_WHAT) or "Pick several %s" % self.PICK_WHAT

    def open_menu(self):
        e = self.menu_entries()
        if e:
            self.app.modal = ActionMenu(self.app, self.menu_title(), e, refresh=self.menu_entries, open_on=self.menu_opens_at())

    def draw_pick(self, c, row, center):
        """A row's tick box while picks show; True when drawn (it takes the
        place of the row's own dot or icon)."""
        if not self.showing_picks():
            return False
        tick_box(c, center, self.pick_key(row) in self.picks)
        return True

    def visible(self, rows=None):
        """The indexes on screen, after scrolling so sel's row is one of them."""
        rows = rows or self.ROWS
        k = max(0, self.sel - self.base)
        if k < self.scroll:
            self.scroll = k
        elif k >= self.scroll + rows:
            self.scroll = k - rows + 1
        return range(self.scroll, min(len(self.listed()), self.scroll + rows))

    def draw_scrollbar(self, c, x, y, rows=None, n=None):
        """Where sel is in the list: draw.scrollbar at x from y, as tall as rows rows, when the
        list (n rows, default all listed) is longer than that."""
        rows, n = rows or self.ROWS, len(self.listed()) if n is None else n
        if n > rows:
            scrollbar(c, (x, y, 4, rows * self.ROW_H - 4), rows / n, (self.sel - self.base) / max(1, n - 1))

    def tile_nav(self, a, wrap=False):
        """The `base` tiles above the rows: left/right among them (wrap: past
        the end to the other side), down into the rows, up from the first row
        to tile 0 (on a tile: stays), L/R and left/right page only in the
        rows. False when `a` isn't one of those here."""
        b, n = self.base, len(self.listed())
        if a in ("left", "right") and self.sel < b:
            d = 1 if a == "right" else -1
            self.sel = (self.sel + d) % b if wrap else max(0, min(b - 1, self.sel + d))
        elif a == "down" and n:
            self.sel = b if self.sel < b else min(b - 1 + n, self.sel + 1)
        elif a == "up":
            self.sel = 0 if self.sel == b else max(0, self.sel - 1) if self.sel > b else self.sel
        elif a in ("l1", "r1", "left", "right") and self.sel >= b:
            step = self.STEP or self.ROWS
            self.sel = max(b, min(b - 1 + n, self.sel + (step if a in ("r1", "right") else -step)))
        else:
            return False
        return True

    def row_rects(self, y, x=48, w=None, gap=4, rows=None, tap=None):
        """(i, rect, on) for each visible row from y down, its tap target
        (tap_row unless given, at i + base) registered before it's drawn."""
        for i in self.visible(rows):
            r = pygame.Rect(x, y + (i - self.scroll) * self.ROW_H, w or W - 96, self.ROW_H - gap)
            self.app.hit(r, lambda i=i: (tap or self.tap_row)(i + self.base))
            yield i, r, i + self.base == self.sel


ListScreen.ROW_H, ListScreen.ROWS = RowHeight(56), RowCount(9)


def letter_of(name):
    """Jump-bucket for a title: A–Z, '#' for digits/symbols, else the first
    character itself (kana/kanji/hangul get their own buckets). Invisible characters
    before it (a zero-width space, a byte-order mark, a stray accent) don't count."""
    for ch in (name or ""):
        if ch.isspace() or ch in "'\"[(~.!¡¿-_*" or unicodedata.category(ch) in ("Cc", "Cf", "Mn", "Me"):
            continue
        if ch.isdigit():
            return "#"
        if "a" <= ch.lower() <= "z":
            return ch.upper()
        return ch if ch.isalpha() else "#"
    return "#"


def letter_jump(starts, sel, forward):
    """starts: sorted [(index, label)]. Next/previous letter from sel; going
    back from inside a letter first returns to that letter's start."""
    if not starts:
        return None
    g = max((k for k, (i, _) in enumerate(starts) if i <= sel), default=0)
    if forward:
        return starts[g + 1] if g + 1 < len(starts) else None
    if sel > starts[g][0]:
        return starts[g]
    return starts[g - 1] if g > 0 else None


def draw_bubble(c, f, label, until, center):
    if label and time.time() < until:
        r = pygame.Rect(0, 0, max(120, int(measure(f.h1, label)) + 48), 120)    # a system name is wider
        r.center = center
        rrect(c, theme.ACCENT, r, 24)
        text(c, f.h1, label, r.center, theme.TEXT, "center")
