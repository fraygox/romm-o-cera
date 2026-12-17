"""Spotlight's List look and the parts around it, for the screens with a compact hero over a list
(On this box, Activity) and Search's matches: rows, the head row of a list without tabs, door
rows (a way into another screen), the needs-you mark and a list's quiet message.

    top = list_top(tab_y)                                   # the rows' top, under the tab row
    n = rows_fit(top)                                       # how many rows fit down to CONTENT_BOTTOM
    for k, i in enumerate(scr.visible(n)):
        r = row_rect(top, k)
        spot_row(c, f, r, i == sel, title, lead=cover_lead(app, rom), size="190.2 MB",
                 meta="PlayStation", state=("bar", .62, "62%, 7 s left", theme.DIM))

Every height that holds text is theme.T() of its Default size, so Large and Extra large text get
taller rows (fewer fit; the list scrolls). Nothing here is cached per list: a row draws only what
it is given, so a screen with 10,000 rows draws the 7 it shows."""
import pygame
from rbui import theme
from rbui.theme import T, W
from rbui.draw import card, chevron, fit_line, leading, marquee, measure, meter, text, wrap
from rbui.widgets.spotlight import M, mark_r, mark_room, state_mark
from rbui.widgets.tiles import cover

ROW_H, ROW_GAP = 38, 5          # a list row (T(ROW_H) at the text size), and the room between two
COVER_W = 24                    # a row's cover, at +6
TITLE_X = 44                    # the title's x in a row with a cover (or a mark)
SIZE_W = 96                     # the size column, at the right
STATE_W = 150                   # the state column, left of it: exceptions only
BAR_W = 90                      # a state's progress bar
DOOR_H = 56                     # a door row (a name, a line, a chevron)
CONTENT_BOTTOM = 662            # 12 above the hint bar's rule
LIST_GAP = 44                   # from the tab row's top to the first row (T() of it)


def list_top(tab_y):
    """The first row's top under a tab (or head) row at tab_y."""
    return tab_y + T(LIST_GAP)


def row_pitch():
    return T(ROW_H) + ROW_GAP


def rows_fit(top, bottom=CONTENT_BOTTOM):
    """How many list rows fit from top down to bottom (at least 1)."""
    return max(1, int((bottom - top + ROW_GAP) // row_pitch()))


def row_rect(top, k, x0=M, x1=W - M):
    """The kth visible row's rect from top."""
    return pygame.Rect(x0, top + k * row_pitch(), x1 - x0, T(ROW_H))


def needs_mark(c, center, r=None):
    """What needs you: state_mark's "failed" (a RED disc with an exclamation mark)."""
    state_mark(c, "failed", center, r - 1 if r else None)


def mark(c, kind, center, r=None):
    """A state's mark: "needs" (needs_mark), or state_mark's kinds ("here" the tick, "absent" an
    empty ring, "busy", "failed", "some", "none")."""
    if kind == "needs":
        needs_mark(c, center, r + 1 if r else None)
    else:
        state_mark(c, kind, center, r)


def cover_lead(app, rom):
    """A row's lead: rom's cover, 24 wide, at +6 (a quiet box while it loads)."""
    def draw(c, r):
        cover(c, app, rom, (r.left + 6, r.top + 4, COVER_W, r.height - 8), radius=3, label=False)
    return draw


def mark_lead(kind):
    """A row's lead: a state mark centred where a cover would be."""
    def draw(c, r):
        mark(c, kind, (r.left + 6 + COVER_W // 2, r.centery))
    return draw


def spot_row(c, f, r, on, title, lead=None, size="", meta="", state=None, sub="", slot="spot-row",
             title_color=None, state_w=STATE_W, chevron_on=False, meta_w=None):
    """One List-look row in r: a PANEL card (the focus box when on), lead(c, r) at its left (a
    cover, a mark, a pick box; the title then starts at +TITLE_X, else +16), the title in body
    (TEXT focused, else DIM; title_color overrides; too long: cut, and sliding when focused),
    sub in small DIM after it on the same line when there's room. From the right: size (small
    DIM, T(SIZE_W), right-aligned), the state column (T(state_w); None leaves it out), meta (small DIM,
    right-aligned 24 before the state column; meta_w: at most that wide). state is one of
      ("bar", frac, words, colour): a BAR_W x 4 BLUE bar, then the words (small, colour);
      ("mark", kind, words, colour): mark(kind), then the words;
      ("words", words, colour): the words alone (AMBER: after the "waiting" mark, RED: "failed"'s).
    chevron_on: a › at the right end (the row opens something). Returns the title's rect."""
    r = pygame.Rect(r)
    card(c, r, on, 8)
    bg = theme.PANEL_HI if on else theme.PANEL
    right = r.right - 16
    if chevron_on:
        chevron(c, theme.DIM if on else theme.FAINT, (right - 4, r.centery), "right")
        right -= 24
    sh = f.small.get_height() / theme.K
    if size:
        fit_line(c, size, (right, r.centery), theme.DIM, T(SIZE_W), (f.small, f.tiny), "midright", bg=bg,
                 slot=(slot, "size", r.top))
        right -= T(SIZE_W) + 16
    if state is not None:
        sx = right - T(state_w)
        if state:
            kind = state[0]
            words, col = (state[2], state[3]) if kind in ("bar", "mark") else (state[1], state[2])
            if kind == "words" and col in (theme.AMBER, theme.RED):    # a colour never says it alone
                kind, state = "mark", ("mark", "waiting" if col == theme.AMBER else "failed", words, col)
            wx = sx
            if kind == "bar":
                meter(c, (sx, r.centery - 2, BAR_W, 4), [(max(0.0, min(1.0, state[1] or 0.0)), theme.BLUE)],
                      track=theme.LINE)
                wx = sx + BAR_W + 12
            elif kind == "mark":
                mark(c, state[1], (sx + mark_r(), r.centery))
                wx = sx + mark_room()
            if words:
                wf = (f.strong, f.small, f.tiny) if col == theme.RED else (f.small, f.tiny)    # failed: a bold word
                fit_line(c, words, (wx, r.centery), col or theme.DIM, right - wx, wf, "midleft",
                         bg=bg, slot=(slot, "state", r.top))
        right = sx - 24
    tx = r.left + (TITLE_X if lead else 16)
    if lead:
        lead(c, r)
    if meta:
        mw = min(measure(f.small, meta), meta_w or (right - tx) // 2)
        fit_line(c, meta, (right, r.centery), theme.DIM, mw, (f.small, f.tiny), "midright", bg=bg,
                 slot=(slot, "meta", r.top))
        right -= mw + 24
    bh = f.body.get_height() / theme.K
    col = title_color or (theme.TEXT if on else theme.DIM)
    tw = measure(f.body, title)
    if sub and tw + 16 + measure(f.small, sub) <= right - tx:
        tr = text(c, f.body, title, (tx, r.centery - bh / 2), col)
        text(c, f.small, sub, (tr.right + 16, r.centery - sh / 2), theme.DIM)
        return tr
    return marquee(c, f.body, title, (tx, r.centery - bh / 2), col, maxw=max(20, right - tx), focused=on, bg=bg,
                   slot=(slot, "title", r.top))


def door_row(c, f, r, on, name, line="", slot="door-row", line_color=None):
    """A way into another screen ("Free up space", "Compress games already here"): a card T(56)
    high with the name in body, a line in small DIM under it and a chevron at the right."""
    r = pygame.Rect(r)
    card(c, r, on, 8)
    bg = theme.PANEL_HI if on else theme.PANEL
    chevron(c, theme.DIM if on else theme.FAINT, (r.right - 20, r.centery), "right")
    w = r.width - 16 - 40
    bh, sh = f.body.get_height() / theme.K, f.small.get_height() / theme.K
    top = r.centery - ((bh + sh + 2) / 2 if line else bh / 2)
    fit_line(c, name, (r.left + 16, top), theme.TEXT if on else theme.DIM, w, (f.body, f.small), bg=bg,
             slot=(slot, "name", name))
    if line:
        fit_line(c, line, (r.left + 16, top + bh + 2), line_color or theme.DIM, w, (f.small, f.tiny), bg=bg,
                 slot=(slot, "line", name))
    return r


def door_h():
    return T(DOOR_H)


def head_row(c, f, y, title, count="", note="", x0=M, x1=W - M, right_w=0):
    """The row above a list without tabs, where a tab row would be: title in h3 TEXT, count small
    DIM 8 after it, note small DIM 26 after that; right_w: room kept at the right (a meter, a
    pill). Returns the x after what was drawn."""
    hh = f.h3.get_height() / theme.K
    sh = f.small.get_height() / theme.K
    r = fit_line(c, title, (x0, y), theme.TEXT, max(40, x1 - x0 - right_w - 40), (f.h3, f.body), bg=theme.BG,
                 slot=("head-row", title))
    x = r.right
    base = y + hh - sh - 1
    if count:
        x = text(c, f.small, count, (x + 8, base), theme.DIM).right
    if note:
        room = x1 - right_w - (x + 26)
        if room > 40:
            x = fit_line(c, note, (x + 26, base), theme.DIM, room, (f.small, f.tiny), bg=theme.BG,
                         slot=("head-row-note", title)).right
    return x


def list_message(c, f, x, y, w, title, body="", color=None, slot="list-msg"):
    """A list's quiet message where its rows go (empty, not loaded): title in body (TEXT, or
    color: RED for a failure), then body in body DIM, whole words, wrapped. Returns the y under it."""
    bh = f.body.get_height() / theme.K
    fit_line(c, title, (x, y), color or theme.TEXT, w, (f.body, f.small), bg=theme.BG, slot=(slot, title))
    y += bh
    if body:
        L = leading(f.body, 26)
        y += 6
        lines = wrap(f.body, body, w, whole_words=True)[:4]
        for k, ln in enumerate(lines):
            text(c, f.body, ln, (x, y + k * L), theme.DIM)
        y += L * (len(lines) - 1) + bh
    return y


def tab_y(hero):
    """The tab row's y under a compact hero."""
    return hero.bottom + 18

