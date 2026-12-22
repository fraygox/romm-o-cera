"""A long text read on the screen, scrolled by hand: a game's walkthrough from RomM."""
import rommlib
from rommlib import tr as _
from rbui import theme
from rbui.theme import W
from rbui.draw import fit_line, hline, literal, measure, scrollbar, text
from rbui.screens.base import Screen
from rbui.widgets.rows import M, TOP

FOOT = 662                  # the text's foot: 12 above the hint bar's rule (as the game page's)
STEP = 3                    # lines a press of up or down moves
LEAP = 10                   # pages a press of LB or RB moves
MONO_PT = (24, 22, 20, 18, 16, 15, 14)      # sizes tried, largest first, for the columns to fit the width


class ReaderScreen(Screen):
    """A text in its own columns (a guide's tables and maps are drawn with them), in a fixed-width
    font as large as its COLS columns fit, scrolled by hand: up/down a few lines, left/right a
    page, LB/RB ten pages; held, each repeats. The place it's left at is remembered (key), so
    opening it again goes on where it was. lines: the text, or None while it's fetched (load:
    fetches it, off the UI thread). Read-only: B goes back."""
    COLS = rommlib.WALKTHROUGH_COLS

    def __init__(self, app, title, lines=None, key=None, load=None, source=None):
        super().__init__(app)
        self.title, self.key, self.source = title, key, source
        self.lines, self.error, self.top = lines, None, 0
        self.placed = lines is not None
        self.kept = None            # the line last saved as its place (remember)
        if lines is not None:
            self.top = self.clamp(rommlib.reader_place(key) if key else 0)
        elif load:
            def read():
                got = load()
                app.asides.settle()             # (where it was left a moment ago is on disk)
                return got, rommlib.reader_place(key) if key else 0
            app.bg(read, lambda got: self.loaded(*got), self.failed)

    # ---- the text
    def loaded(self, lines, place=0):
        self.lines = list(lines)
        self.top = self.clamp(place)
        self.placed = True

    def failed(self, e):
        self.error = str(e)

    def font(self):
        """The fixed-width font: the largest whose COLS columns fit the width."""
        width = W - 2 * M - 24
        for pt in MONO_PT:
            f = self.f.mono_at(pt)
            if measure(f, "M" * self.COLS) <= width:
                return f
        return self.f.mono_at(MONO_PT[-1])

    def pitch(self, font=None):
        """A line's height (logical): the font's, opened up a little for reading."""
        return (font or self.font()).get_linesize() / theme.K * 1.08

    def rows(self):
        return max(1, int((FOOT - 34 - TOP) // self.pitch()))

    def clamp(self, top):
        return max(0, min(int(top), max(0, len(self.lines or ()) - self.rows())))

    def pages(self):
        """(the page shown, how many): by whole screens of text."""
        rows, n = self.rows(), len(self.lines or ())
        last = max(1, -(-n // rows))
        return (last if self.top >= max(0, n - rows) and n else min(last, self.top // rows + 1)), last

    # ---- controls
    def crumbs(self):
        return self.trail(_("Walkthrough"))

    def hints(self):
        out = []
        if self.lines and len(self.lines) > self.rows():
            # i18n: in the walkthrough reader: left/right turns a page of text
            out.append(("LEFT RIGHT", _("Page")))
            if self.pages()[1] > LEAP:
                # i18n: in the walkthrough reader: the shoulder buttons move ten pages at once
                out.append(("L R", _("10 pages")))
        return out + [("B", _("Back"))]

    def nav_key(self):
        return self.top

    def action(self, a):
        if self.lines:
            rows = self.rows()
            move = {"up": -STEP, "down": STEP, "left": -rows, "right": rows, "l1": -LEAP * rows, "r1": LEAP * rows}.get(a)
            if move is not None:
                self.top = self.clamp(self.top + move)
                return
        if a == "back":
            self.app.pop()

    def leave(self):
        self.remember()

    def remember(self):
        if self.key and self.placed and self.lines and self.top != self.kept:
            key, top = self.key, self.top
            self.app.aside(lambda: rommlib.reader_leave(key, top))
            self.kept = top

    # ---- drawing
    def draw(self, c):
        f = self.f
        fit_line(c, literal(self.title), (M, TOP - 6), theme.TEXT, W - 2 * M - 220, (f.h3, f.small), slot=("reader-title", id(self)))
        y0 = TOP + 34
        hline(c, theme.LINE, (M, y0 - 8), (W - M, y0 - 8))
        if self.lines is None:
            text(c, f.body, self.error or _("Loading…"), (M, y0 + 8), theme.RED if self.error else theme.DIM)
            return
        if not self.lines:
            text(c, f.body, _("This walkthrough is empty"), (M, y0 + 8), theme.DIM)
            return
        font = self.font()
        lh, rows, n = self.pitch(font), self.rows(), len(self.lines)
        for k, ln in enumerate(self.lines[self.top:self.top + rows]):
            if ln:
                # the guide's own characters, each in its column: a "{A}" in a table is no button
                text(c, font, literal(ln), (M, y0 + k * lh), theme.TEXT)
        if n > rows:
            scrollbar(c, (W - M - 4, y0, 4, rows * lh), rows / n, self.top / max(1, n - rows))
            page, last = self.pages()
            # i18n: beside a walkthrough's name: where you are in it
            text(c, f.small, _("Page {n:,} of {total:,}").format(n=page, total=last), (W - M, TOP - 4), theme.DIM, "topright")
            for a, rect in (("left", (0, y0, W // 3, rows * lh)), ("right", (W - W // 3, y0, W // 3, rows * lh))):
                self.app.hit(rect, lambda a=a: self.app.dispatch(a))        # a tap on a side: a page that way
