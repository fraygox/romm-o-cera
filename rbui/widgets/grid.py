"""The browsing grid of a set of sets (collections, platforms) under a compact Spotlight hero:
the frame (hero, the tab or head row, the grid to the hint bar), three looks of one item each
(Covers, Cards, List), the letter rail at the right (L2/R2), and how the focus moves in it.

    hero, ty, area = frame()                   # the hero, the tab row's y, the grid's room
    lay = layout("cards", area, f)             # cols, rows, the cell's size and gaps
    top = follow(top, sel // lay.cols, lay.rows, rows_of(n, lay.cols))
    for i, r in cells(lay, top, n): set_card(c, app, r, name, cells_, foot=..., focused=i == sel)
    letter_rail(c, f, rail_rect(area), letters, current, app, on_tap)

Everything is in logical units at Default text size; a height that holds text grows with it
(theme.T, draw.leading), so the grid shows fewer rows at Large and Extra large rather than
cutting what's in them. Only the cells in view are drawn."""
import math
from collections import namedtuple

import pygame
from rommlib import trn as _n
from rbui import theme
from rbui.theme import mix, S, T, W
from rbui.draw import (button_glyph, card, circle, fit_line, glyph_width, kept_mark, leading, marquee, measure,
                       meter, polygon, rrect, scroll_text, text, tick_box, wrap)
from rbui.widgets.spotlight import here_count, HERO_H, hero_rect, M, set_mark, state_mark
from rbui.widgets.tiles import art, cover, focus_ring, mosaic, placeholder

LOOKS = ("covers", "cards", "list")
TAB_GAP = 18                # under the hero to the tab row
TAB_STEP = 44               # from the tab row's top to the grid's (grows with the text)
GRID_FOOT = 662             # the grid's foot: 12 above the hint bar's rule
RAIL_W, RAIL_PITCH, RAIL_R = 30, 18, 10     # the letter rail: its width, a letter's step, the current one's disc
RAIL_ROOM = 42              # what the grid gives up at the right for the rail
CARD_GAP = (16, 12)         # Cards: across, down
CARD_COLS = 3
COVER_GAP = (18, 10)        # Covers: across, down
COVER_COLS, COVER_ROWS = 5, 2
COVER_EACH = 3              # covers side by side on a Covers tile
ROW_H, ROW_GAP = 38, 4      # List
PILL_H = 30                 # the Search pill on a head row
FAV = "*"              # the rail's mark for the favourites before A to Z (drawn as a star shape, never as text)

Layout = namedtuple("Layout", "look cols rows w h gx gy area")


def frame():
    """(hero rect, the tab row's y, the grid's area from the tab row + TAB_STEP to GRID_FOOT, M to
    W - M): the hero gives up what larger text takes from the tab row, so the grid keeps its place
    at every text size."""
    grow = T(TAB_STEP) - TAB_STEP
    hero = hero_rect("compact", height=HERO_H["compact"] - grow)
    ty = hero.bottom + TAB_GAP
    gy = ty + T(TAB_STEP)
    return hero, ty, pygame.Rect(M, gy, W - 2 * M, GRID_FOOT - gy)


def with_rail(area):
    """The grid's area when a letter rail stands at its right."""
    return pygame.Rect(area.left, area.top, area.width - RAIL_ROOM, area.height)


def rail_rect(area):
    """Where the letter rail goes beside a full-width area: RAIL_W wide, centred at W - M - 10."""
    return pygame.Rect(W - M - 10 - RAIL_W // 2, area.top, RAIL_W, area.height)


def card_min_h(f):
    """The least height a card needs for two lines of name over its foot."""
    bh = f.body.get_height() / theme.K
    sh = f.small.get_height() / theme.K
    return int(math.ceil(8 + bh + leading(f.body, 23) + 4 + sh + 8))


def layout(look, area, f, cols=None):
    """The look's grid in area: Cards CARD_COLS across in as many rows as hold two lines of name
    (3 at Default), Covers COVER_COLS by COVER_ROWS, List rows of T(ROW_H) ROW_GAP apart."""
    area = pygame.Rect(area)
    if look == "list":
        h = T(ROW_H)
        rows = max(1, (area.height + ROW_GAP) // (h + ROW_GAP))
        return Layout(look, 1, rows, area.width, h, 0, ROW_GAP, area)
    if look == "covers":
        k = cols or COVER_COLS
        gx, gy = COVER_GAP
        return Layout(look, k, COVER_ROWS, (area.width - gx * (k - 1)) // k,
                      (area.height - gy * (COVER_ROWS - 1)) // COVER_ROWS, gx, gy, area)
    k = cols or CARD_COLS
    gx, gy = CARD_GAP
    rows = max(1, (area.height + gy) // (card_min_h(f) + gy))
    return Layout("cards", k, rows, (area.width - gx * (k - 1)) // k,
                  (area.height - gy * (rows - 1)) // rows, gx, gy, area)


def rows_of(n, cols):
    return (n + cols - 1) // cols if n else 0


def follow(top, row, rows, total):
    """The first row in view so that row is in it: moved the least, never past the last page."""
    top = max(row - rows + 1, min(top, row))
    return max(0, min(top, max(0, total - rows)))


def cells(lay, top, n):
    """[(index, rect)] of the items in view: rows top..top + lay.rows of n items."""
    out = []
    a = lay.area
    for i in range(top * lay.cols, min(n, (top + lay.rows) * lay.cols)):
        r, c_ = divmod(i, lay.cols)
        out.append((i, pygame.Rect(a.left + c_ * (lay.w + lay.gx), a.top + (r - top) * (lay.h + lay.gy),
                                   lay.w, lay.h)))
    return out


def move(sel, a, n, cols, page):
    """Where a move takes the focus in a grid of n items cols across: left/right one (on to the
    next row), up/down a row (down onto a shorter last row: its last item), "page" rows with
    l1/r1. None when it would leave the grid upward (the row above it gets the focus); sel
    itself at the other edges."""
    if not n:
        return sel
    if a == "left":
        return max(0, sel - 1)
    if a == "right":
        return min(n - 1, sel + 1)
    if a == "up":
        return sel - cols if sel >= cols else None
    if a == "down":
        if sel + cols < n:
            return sel + cols
        return n - 1 if sel // cols < (n - 1) // cols else sel
    if a in ("l1", "r1"):
        step = cols * page
        return max(0, min(n - 1, sel + (step if a == "r1" else -step)))
    return sel


# ------------------------------------------------------------------ the letter rail

def starts_of(labels):
    """[(index, label)] where each run of the same label starts (labels in list order)."""
    out = []
    for i, lab in enumerate(labels):
        if not out or out[-1][1] != lab:
            out.append((i, lab))
    return out


def _star(c, center, r, color):
    x, y = center
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5
        rr = r if k % 2 == 0 else r * 0.45
        pts.append((S(x + rr * math.cos(a)), S(y + rr * math.sin(a))))
    polygon(c, color, pts)


def letter_rail(c, f, rect, starts, current, app=None, on_tap=None):
    """The letters a list starts with, top down in tiny FAINT at a step of T(RAIL_PITCH), the
    current one in TEXT on an ACCENT disc; FAV (the favourites before A to Z) as a star. More
    than fit: a window around the current one. starts: [(index, label)]; current: the label of
    the focused item. on_tap(index) with app: a letter taps to its first item."""
    rect = pygame.Rect(rect)
    if len(starts) < 2:
        return []
    pitch = T(RAIL_PITCH)
    fit = max(1, int(rect.height // pitch))
    at = next((k for k, (_i, lab) in enumerate(starts) if lab == current), 0)
    first = max(0, min(at - fit // 2, len(starts) - fit))
    shown = starts[first:first + fit]
    out = []
    cx = rect.centerx
    th = f.tiny.get_height() / theme.K
    for k, (i, lab) in enumerate(shown):
        cy = rect.top + k * pitch + pitch / 2
        on = lab == current
        if on:
            circle(c, theme.ACCENT, (cx, cy), T(RAIL_R))
        ink = theme.ink_on(theme.ACCENT) if on else theme.FAINT
        if lab == FAV:
            _star(c, (cx, cy), T(6), ink)
        else:
            text(c, f.tiny, lab, (cx, cy - th / 2 + 0.5), ink, "midtop")
        hit = pygame.Rect(rect.left, int(rect.top + k * pitch), rect.width, int(pitch + 0.999))
        if app is not None and on_tap:
            app.hit(hit, lambda i=i: on_tap(i))
        out.append((i, hit))
    return out


# ------------------------------------------------------------------ a head row (no tabs)

def search_pill(c, f, right, y, label, app=None, on_tap=None):
    """The Search pill flush right at `right`: the Y glyph, label in small DIM, on BG2, T(PILL_H)
    high, centred on an h3 line at y. Returns its rect (None when it was left out: no room)."""
    h = T(PILL_H)
    w = int(12 + glyph_width(f, "Y") + 8 + measure(f.small, label) + 16)
    hh = f.h3.get_height() / theme.K
    r = pygame.Rect(int(right - w), int(y + hh / 2 - h / 2), w, h)
    rrect(c, theme.BG2, r, h // 2)
    g = button_glyph(c, f, "Y", r.left + 12, r.centery - 11)
    text(c, f.small, label, (r.left + 12 + g + 8, r.centery), theme.DIM, "midleft")
    if app is not None and on_tap:
        app.hit(r, on_tap)
    return r


def search_pill_width(f, label):
    return int(12 + glyph_width(f, "Y") + 8 + measure(f.small, label) + 16)


def head_row(c, f, y, title, count="", note="", right=None):
    """A head row where a screen has no tabs: title in h3 TEXT, its count in small DIM 8 after,
    the note in small DIM 26 after that, all on the h3 line at y. right: where they must end."""
    hh = f.h3.get_height() / theme.K
    sh = f.small.get_height() / theme.K
    r = text(c, f.h3, title, (M, y), theme.TEXT)
    x = r.right
    if count:
        x = text(c, f.small, count, (x + 8, y + hh - sh - 1), theme.DIM).right
    if note and (right is None or x + 26 + measure(f.small, note) <= right):
        x = text(c, f.small, note, (x + 26, y + hh - sh - 1), theme.DIM).right
    return x


# ------------------------------------------------------------------ one item, three looks

def foot_words(here, total, known=True):
    """(mark, words, colour) for a set's foot: "4 of 12 here" with its mark when some are here
    (the tick, GREEN words, when all are), else "12 games". known False: the count alone."""
    if known and here and total:
        mark = set_mark(here, total)
        return mark, here_count(here, total), theme.GREEN if mark == "here" else theme.DIM
    return None, _n("{:,} game", "{:,} games", total).format(total), theme.DIM


def _foot(c, f, x, y, w, foot, bg, slot):
    mark, words, color = foot
    sh = f.small.get_height() / theme.K
    if mark:
        state_mark(c, mark, (x + 7, y + sh / 2), 6)
        x, w = x + 20, w - 20
    fit_line(c, words, (x, y), color, w, (f.small, f.tiny), bg=bg, slot=(slot, "foot"))


def set_card(c, app, rect, name, cells_, kind="", foot=None, focused=False, slot=None, kept=False, pick=None):
    """A set as a card (Cards look): its 2x2 mosaic at the left, card height - 16 square (at most
    so wide the words keep 230), then kind (small FAINT) over the name (body, whole words, two
    lines; three when the card is tall enough; the focused one scrolls when it needs more) and
    the foot at the card's foot (mark and "4 of 12 here", or "12 games"). kept: the kept-on-this-
    box mark on the mosaic's corner; pick (True/False): a pick's box there instead."""
    rect = pygame.Rect(rect)
    f = app.fonts
    card(c, rect, focused, 10)
    side = max(32, min(rect.height - 16, rect.width - 34 - 230))
    m = pygame.Rect(rect.left + 8, rect.top + (rect.height - side) // 2, side, side)
    mosaic(c, app, cells_, m, radius=6)
    if pick is not None:
        tick_box(c, (m.left + 13, m.top + 13), pick, 20)
    elif kept:
        kept_mark(c, (m.left + 13, m.top + 13), 9)
    tx = m.right + 14
    tw = rect.right - tx - 12
    sh = f.small.get_height() / theme.K
    bh = f.body.get_height() / theme.K
    L = leading(f.body, 23)
    bg = theme.PANEL_HI if focused else theme.PANEL
    foot_y = rect.bottom - 8 - sh
    y = rect.top + 8
    lines = wrap(f.body, name, tw, whole_words=True)

    def room(top):
        return max(1, min(3, int((foot_y - 4 - top - bh) // L) + 1))
    if kind and room(y + sh + 2) < min(3, len(lines)) <= room(y):
        kind = ""                       # (larger text) the name's lines before the kind
    if kind:
        fit_line(c, kind, (tx, y), theme.FAINT, tw, (f.small, f.tiny), bg=bg, slot=(slot, "kind"))
        y += sh + 2
    n = room(y)
    if focused and len(lines) > n:
        scroll_text(c, f.body, name, (tx, y, tw, L * n), theme.TEXT, line_h=23, bg=bg,
                    slot=("set-card", slot) if slot else None)
    else:
        for k, ln in enumerate(wrap(f.body, name, tw, n, whole_words=True)):
            text(c, f.body, ln, (tx, y + k * L), theme.TEXT if focused else theme.DIM)
    if foot:
        _foot(c, f, tx, foot_y, tw, foot, bg, slot)
    return rect


def badge(c, f, rect, words, mark=None):
    """A count on art ("4 of 12 here"): small TEXT on a dark pill at rect's bottom right, the
    tick before it when all are here."""
    sh = f.small.get_height() / theme.K
    h = int(sh + 6)
    w = int(measure(f.small, words)) + 16 + (18 if mark == "here" else 0)
    w = min(w, rect.width - 8)
    r = pygame.Rect(rect.right - w - 5, rect.bottom - h - 5, w, h)
    rrect(c, mix(theme.BG, theme.PANEL, 0.4), r, h // 2)
    x = r.left + 8
    if mark == "here":
        state_mark(c, "here", (x + 6, r.centery), 6)
        x += 18
    fit_line(c, words, (x, r.centery), theme.TEXT, r.right - 8 - x, (f.small, f.tiny), "midleft",
             bg=mix(theme.BG, theme.PANEL, 0.4), slot=("badge", r.left, r.top))
    return r


def cover_row(c, app, rect, cells_, n=COVER_EACH, gap=3, radius=6):
    """n covers side by side filling rect (a missing one: the placeholder tile)."""
    rect = pygame.Rect(rect)
    cw = (rect.width - gap * (n - 1)) / n
    cells_ = list(cells_)[:n]
    for k in range(n):
        r = pygame.Rect(round(rect.left + k * (cw + gap)), rect.top, int(cw), rect.height)
        cell = cells_[k] if k < len(cells_) else None
        if cell is None:
            placeholder(c, app.fonts, "", r, radius)
        elif isinstance(cell, tuple):
            art(c, app, cell[0], cell[1], r, radius)
        else:
            cover(c, app, cell, r, radius=radius, label=False)


def set_cover(c, app, rect, name, cells_, foot=None, focused=False, slot=None, kept=False):
    """A set as a Covers tile: COVER_EACH covers side by side across the top (lifted inside the
    focus ring when focused), the count on them (badge), the name under them in body, two
    lines of whole words (the focused one scrolls when it needs more)."""
    rect = pygame.Rect(rect)
    f = app.fonts
    bh = f.body.get_height() / theme.K
    L = leading(f.body, 21)
    ah = max(40, int(rect.height - 6 - bh - L))
    a = pygame.Rect(rect.left, rect.top, rect.width, ah)
    if focused:
        a = a.inflate(8, 8)
    cover_row(c, app, a, cells_)
    if focused:
        focus_ring(c, a, 6)
    if kept:
        kept_mark(c, (a.left + 13, a.top + 13), 9)
    if foot:
        badge(c, f, a, foot[1], foot[0])
    y = rect.top + ah + 6 + (4 if focused else 0)
    lines = wrap(f.body, name, rect.width, whole_words=True)
    n = max(1, min(2, int((rect.bottom - y - bh) // L) + 1))
    if focused and len(lines) > n:
        scroll_text(c, f.body, name, (rect.left, y, rect.width, L * n), theme.TEXT, line_h=21, bg=theme.BG,
                    slot=("set-cover", slot) if slot else None)
    else:
        for k, ln in enumerate(wrap(f.body, name, rect.width, n, whole_words=True)):
            text(c, f.body, ln, (rect.left, y + k * L), theme.TEXT if focused else theme.DIM)
    return rect


LIST_COUNT_W = 170          # a List row's count column (right-aligned before the meter)
LIST_KIND_W = 150           # ... and its kind column before that (the All tab)


def set_row(c, app, rect, name, cells_, kind="", foot=None, frac=None, focused=False, slot=None, kept=False):
    """A set as a List row: a small mosaic, the name in body (one line; it slides when focused
    and longer), the kind in small DIM (the All tab), then at the right the count in small and a
    120x4 GREEN meter of how much is here (frac; None: no meter)."""
    rect = pygame.Rect(rect)
    f = app.fonts
    card(c, rect, focused, 8)
    side = rect.height - 8
    mosaic(c, app, cells_, (rect.left + 4, rect.top + 4, side, side), gap=1, radius=4)
    if kept:
        kept_mark(c, (rect.left + 4 + side, rect.top + 8), 6)
    right = rect.right - 16
    sh = f.small.get_height() / theme.K
    cy = rect.centery
    if frac is not None:
        meter(c, (right - 120, cy - 2, 120, 4), [(frac, theme.GREEN)] if frac > 0 else [])
        right -= 120 + 16
    if foot:
        mark, words, color = foot
        fit_line(c, words, (right, cy - sh / 2), color, LIST_COUNT_W, (f.small, f.tiny), "topright",
                 bg=theme.PANEL_HI if focused else theme.PANEL, slot=(slot, "count"))
        right -= LIST_COUNT_W + 16
    if kind:
        fit_line(c, kind, (right, cy - sh / 2), theme.DIM, LIST_KIND_W, (f.small, f.tiny), "topright",
                 bg=theme.PANEL_HI if focused else theme.PANEL, slot=(slot, "kind"))
        right -= LIST_KIND_W + 16
    x = rect.left + side + 16
    bh = f.body.get_height() / theme.K
    marquee(c, f.body, name, (x, cy - bh / 2), theme.TEXT if focused else theme.DIM, maxw=right - x,
            focused=focused, bg=theme.PANEL_HI, slot=("set-row", slot))
    return rect


def door_tile(c, f, rect, look, title, about, focused=False, slot=None):
    """A door to another screen (Backlog, Your status) in the look's cell: a card with its title
    and a line of what it is (List: one row)."""
    rect = pygame.Rect(rect)
    if look == "list":
        card(c, rect, focused, 8)
        bh = f.body.get_height() / theme.K
        sh = f.small.get_height() / theme.K
        r = fit_line(c, title, (rect.left + 16, rect.centery - bh / 2), theme.TEXT if focused else theme.DIM,
                     rect.width // 2, (f.body, f.small), bg=theme.PANEL_HI if focused else theme.PANEL,
                     slot=(slot, "title"))
        fit_line(c, about, (r.right + 24, rect.centery - sh / 2), theme.FAINT, rect.right - 16 - (r.right + 24),
                 (f.small, f.tiny), bg=theme.PANEL_HI if focused else theme.PANEL, slot=(slot, "about"))
        return rect
    card(c, rect, focused, 10)
    x, w = rect.left + 20, rect.width - 40
    bg = theme.PANEL_HI if focused else theme.PANEL
    y = rect.top + 14
    fit_line(c, title, (x, y), theme.TEXT if focused else theme.DIM, w, (f.h3, f.body), bg=bg, slot=(slot, "title"))
    y += f.h3.get_height() / theme.K + 6
    L = leading(f.small, 22)
    rows = wrap(f.small, about, w, whole_words=True)
    n = max(0, int((rect.bottom - 8 - y - f.small.get_height() / theme.K) // L) + 1)
    if rows and len(rows) <= n:
        for k, ln in enumerate(rows):
            text(c, f.small, ln, (x, y + k * L), theme.FAINT)
    elif n > 0:
        scroll_text(c, f.small, about, (x, y, w, L * n), theme.FAINT, line_h=22, bg=bg, slot=(slot, "about"))
    return rect


def placeholder_cells(c, lay, n=None):
    """The look's cells as quiet BG2 boxes while the list loads."""
    for _i, r in cells(lay, 0, lay.rows * lay.cols if n is None else n):
        rrect(c, theme.BG2, r, 8 if lay.look == "list" else 10)
