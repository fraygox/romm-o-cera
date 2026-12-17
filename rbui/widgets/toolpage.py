"""The frame of the tool screens without a hero (On this box's Check games, Games ES can't see,
Games from RomM, Conversions, BIOS files; Compare with RomM; Credits, What's new): the Spotlight
family's margin, type roles and List look, with a list at the left and the column beside it
that says more about the focused row, on the ground (no boxed panel).

    lst, side = split(need)                     # the list from M, the column out to W - M
    head(c, f, lst, "2 games need a look", "Quick check, 3 Oct")
    for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width, gap=ROW_GAP):
        row(c, f, r, on, name, sub, status)     # layout.list_row in the List look
    p = Side(c, f, side, app=self.app, key=self.sel)   # layout.Panel's calls, on the ground
    p.title(name, "Damaged", theme.RED); p.lead(why)
    message(c, f, _("No BIOS needed"), body=..., meta=...)   # a finished empty, loading or failed state

Rows are T(50) high, 6 apart (ROW_H 56 with gap ROW_GAP), the first at ROWS_TOP; the head
sits at the content's top (81)."""
import math

import pygame
from rbui import theme
from rbui.theme import W
from rbui.draw import fit_line, leading, measure, rrect, scroll_text, text, wrap
from rbui.widgets.layout import list_head, list_row, Panel
from rbui.widgets.rows import lead_rule_color
from rbui.widgets.spotlight import M, state_line, state_mark, whole_sentences

CONTENT = pygame.Rect(M, 81, W - 2 * M, 662 - 81)   # under the app bar, 12 above the hint bar's rule
GAP = 40                    # between the list and the column beside it
ROWS_TOP = 125              # the first row, under the head
ROW_H, ROW_GAP = 56, 6      # a row's pitch at Default (the row 50, as Settings'), and the gap in it


LIST_W = 712                # the list's width: Settings' rows, so every screen of rows shares one grid


def split(need=None, content=CONTENT):
    """(list rect, column rect) across the content: the list LIST_W wide from its left (need: kept
    for callers that measure their rows; the grid doesn't move for them), the column beside it
    GAP after, out to the right edge (x 800 to W - M, as Settings')."""
    content = pygame.Rect(content)
    lst = pygame.Rect(content.left, content.top, LIST_W, content.height)
    return lst, pygame.Rect(lst.right + GAP, content.top, content.right - lst.right - GAP, content.height)


def head(c, f, lst, title, note="", color=None, note_color=None):
    """The list's head at the content's top: what the list is (h3) on the left, a count or
    when at the right (small DIM)."""
    list_head(c, f, pygame.Rect(lst.left - 8, CONTENT.top - 4, lst.width + 16, 0), title, note,
              note_color or theme.DIM, color)


def row(c, f, r, on, label, sub="", status="", status_color=None, sub_color=None, **kw):
    """layout.list_row in the List look: a PANEL card (the focus box when on), the name in body,
    its sub-line in small DIM (sub_color: a state's colour). Returns the text's x."""
    kw.setdefault("box", theme.PANEL)
    if sub and status and not kw.get("tag") and "aside" not in kw:
        # a sub-line that won't fit beside the status (larger text, a long language): the status
        # goes up to the name's line and the sub-line runs the row's width under both
        tx = r.left + (kw.get("mark_w", 48) if kw.get("mark") else 22)
        right = r.right - 20 - (28 if kw.get("chevron") else 0)
        sw = min(measure(f.small, status), r.width * 2 // 5)
        if right - tx >= measure(f.small, sub) > right - sw - 24 - tx:
            kw["aside"] = ""
        # (longer than the row's width too: it takes two lines beside the status where the row has room)
    return list_row(c, f, r, on, label, sub, status, status_color, sub_color=sub_color or theme.DIM, name_font=f.body,
                    **kw)


class Side(Panel):
    """layout.Panel's calls (title, facts, prose, foot…) for the column beside a list: no box,
    the column's own edges (no inset), on BG (Panel's bg); lead(s): help in the lead style."""
    PAD = 0

    def __init__(self, c, f, rect, app=None, key=None, slot="side"):
        self.c, self.f, self.app, self.key, self.slot = c, f, app, key, slot
        self.bg = theme.BG
        self.rect = rect = pygame.Rect(rect)
        self.x, self.w = rect.left, rect.width
        self.y, self.bottom = rect.top + 2, rect.bottom
        self.n = 0

    def lead(self, s, lines=None, color=None):
        """Words in the lead style: a quiet rule down their left, body DIM 16 after it, at most
        `lines` lines (default all the room left), scrolling when longer."""
        if not s:
            return
        L = leading(self.f.body, 26)
        h = self.room() if lines is None else min(self.room(), lines * L)
        if h < L:
            return
        got = scroll_text(self.c, self.f.body, s, (self.x + 16, self.y, self.w - 16, h), color or theme.DIM,
                          key=self.key, line_h=26, bg=self.bg, slot=self._slot())
        rrect(self.c, lead_rule_color(), (self.x, got.top + 3, 3, max(4, got.height - 6)), 1)
        self.y = got.bottom + 16


    def title(self, s, sub=None, sub_color=None, lines=2, note=None, small=False, center=False):
        """Panel.title, its lines stepped at the font's real leading (a long name on two whole
        lines, never one line and a scroller)."""
        font = self.f.h3 if small else self.f.h2
        L = leading(font, 25 if small else 32)
        if center or note:
            return Panel.title(self, s, sub, sub_color, lines, note, small, center)
        self.y = scroll_text(self.c, font, s, (self.x, self.y, self.w, lines * L), theme.TEXT, key=self.key,
                             line_h=25 if small else 32, bg=self.bg, slot=self._slot()).bottom + 4
        if sub:
            self.line(sub, sub_color or theme.DIM, self.f.body, False, 30)
        self.y += 12


def two_line_extra(f, row_h, room, sub, status=""):
    """How much taller than row_h (a row's height, its gap included) a row must be for its line
    under the name (sub, in a room this wide less the status at its right) to take two lines;
    0 when it fits on one or needs more than two (then it slides)."""
    if status:
        room -= min(measure(f.small, status), room * 2 // 5) + 24
    if not sub or measure(f.small, sub) <= room or len(wrap(f.small, sub, room)) != 2:
        return 0
    lh, sh = f.body.get_height() / theme.K, f.small.get_height() / theme.K
    return max(0, math.ceil(lh + 2 * sh + 8 - (row_h - ROW_GAP)))


def tall_rows(scr, lst, need):
    """scr.row_rects at ROWS_TOP, but a row whose line under its name needs two lines (need(i):
    how much taller, two_line_extra) gets that much taller and the rows under it move down;
    only when the last row shown still ends above the content's foot (else it slides, as before)."""
    vis = list(scr.visible())
    extra = {i: e for i in vis for e in (need(i),) if e > 0}
    if ROWS_TOP + len(vis) * scr.ROW_H + sum(extra.values()) - ROW_GAP > CONTENT.bottom:
        extra = {}
    y = ROWS_TOP
    for i in vis:
        r = pygame.Rect(lst.left, y, lst.width, scr.ROW_H + extra.get(i, 0) - ROW_GAP)
        scr.app.hit(r, lambda i=i: scr.tap_row(i + scr.base))
        yield i, r, i + scr.base == scr.sel
        y = r.bottom + ROW_GAP


def message(c, f, title, body="", meta="", color=None, state=None, top=None, width=760):
    """A screen's finished empty, loading or failed state in the hero's words (no art): the
    title in h1 (color: default TEXT, RED for a failure), meta in body DIM, the body in whole
    sentences (body DIM, up to 4 lines), then a state line (mark, words). top: the title's top
    (default the content's, as a compact hero's). Returns the y under the words."""
    x, y = M, CONTENT.top + 2 if top is None else top
    width = min(width, W - 2 * M)
    fit_line(c, title, (x, y), color or theme.TEXT, width, (f.h1, f.h2), bg=theme.BG, slot=("tool-msg", "title"))
    y += f.h1.get_height() / theme.K + 5
    bh = f.body.get_height() / theme.K
    if meta:
        fit_line(c, meta, (x, y), theme.DIM, width, (f.body, f.small), bg=theme.BG, slot=("tool-msg", "meta"))
        y += bh + 3
    L = leading(f.body, 28)
    rows = whole_sentences(f.body, body, width, 4) if body else []
    if body and not rows:                     # not one whole sentence fits: it scrolls, never cut
        y += 12
        got = scroll_text(c, f.body, body, (x, y, width, 4 * L), theme.DIM, line_h=28, bg=theme.BG,
                          slot=("tool-msg", "body"))
        y = got.bottom
    elif rows:
        y += 12
        for k, ln in enumerate(rows):
            text(c, f.body, ln, (x, y + k * L), theme.DIM)
        y += L * (len(rows) - 1) + bh
    if state:
        y += 12
        state_line(c, f, x, y, *state, width=width)
        y += bh
    return y


def need_mark(c, center, color=None):
    """The needs-you mark, a shape: a disc (RED; AMBER for what may well be fine) with a BG bar
    and dot down it, an exclamation. Returns True (a list_row mark that drew)."""
    state_mark(c, "warn" if color == theme.AMBER else "failed", center, 7)
    return True
