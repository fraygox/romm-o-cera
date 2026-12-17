"""The List look for screens without a hero (Settings, menus, Music's settings, the On this box
tools): rows of a name, a sub-line and a value at the right, and the column beside them that
says more about the focused row in the lead style. Siblings of the Spotlight screens: the same
margin (M), type roles, focus box and line pitch.

    r = spot_row(c, f, rect, name, sub, value, on, chevron=True)    # one row; returns the value's rect
    y = side_title(c, f, x, y, w, "Download while extracting")      # the column's heading
    y = lead_help(c, f, (x, y, w, room), help_text, key=sel)       # its help behind the lead rule
    y = side_pairs(c, f, x0, x1, y, [(label, value)], end)          # a section's settings at a glance
    head_row(c, f, y, "Platforms", "15", note="A to Z")              # a list's head where there are no tabs

Everything is in logical units at scale 1; every height that holds text is theme.T(v) or a
font's own height, so Large and Extra large text need nothing of the caller."""
import pygame
from rbui import draw, theme
from rbui.theme import mix, T, W
from rbui.draw import (card, chevron as draw_chevron, fit_line, leading, marquee, measure, rich_width, rrect,
                       scroll_text, text, wrap)

M = 48                      # the margin, both sides (as spotlight.M)
ROW_H, ROW_GAP = 50, 6      # a row, at Default, and the gap under it
ROW_PAD = 18                # a row's text inset
SUB_AIR = 4                 # between a row's name and its sub-line (when the row has the room)
CHEV_W = 26                 # a row's › at its right end, with its room
STEP_W = 10                 # a value that steps keeps this clear at its right for its ›
RADIUS = 10                 # a row's corners (the cards' radius)
TOP = 81                    # the first row's top on a screen with no hero and no tabs
BOTTOM = 662                # content ends 12 above the hint bar's rule
SIDE_X = 800                # the column beside a list of rows, out to W - M
LEAD_RULE = 3               # the lead's rule, beside the help


def width(font, s):
    """s's width in font, a control's glyph ({A}) counted as drawn."""
    if s and "{" in s and draw.FONTS.get("f") and draw.GLYPH_RE.search(s):
        return rich_width(draw.FONTS["f"], font, s)
    return measure(font, s)


def row_h():
    """A row's height at the text size."""
    return T(ROW_H)


def row_pitch():
    """From one row's top to the next one's."""
    return T(ROW_H) + ROW_GAP


def lead_rule_color():
    """The lead rule's colour: a quiet line, between the ground and the text."""
    return mix(theme.BG, theme.TEXT, 0.35)


def _widths(f, w, name, sub, value, chevron, steps, value_room=None):
    """(value's width, the name and sub-line's width) in a row w wide."""
    room = w - 2 * ROW_PAD - (CHEV_W - 8 if chevron else 0) - (STEP_W if steps else 0)
    if not value:
        return 0, room
    want = width(f.body, value)
    cap = value_room if value_room is not None else max(room / 3, room - 24 - max(
        measure(f.body, name), min(width(f.small, sub), room * 0.55) if sub else 0))
    vw = min(want, cap)
    return vw, room - (vw + 24 + (16 if steps else 0))      # (16: the focused value's ‹)


def _sub_lines(f, sub, lw, n):
    """The sub-line in at most n lines of lw, whole words (the last one holds the rest)."""
    if not sub or width(f.small, sub) <= lw or n < 2:
        return [sub] if sub else []
    words = wrap(f.small, sub, lw, whole_words=True)
    if len(words) <= n:
        return words
    head = words[:n - 1]
    rest = " ".join(sub.split()[len(" ".join(head).split()):])
    return head + [rest]


def row_height(f, w, name, sub="", value="", chevron=False, steps=False, value_room=None, lines=2):
    """The height a row needs: T(ROW_H), and a line more for each extra line its sub-line takes
    when it doesn't fit beside the value (larger text, a long language), up to `lines` lines."""
    base = T(ROW_H)
    if not sub or lines < 2:
        return base
    _vw, lw = _widths(f, w, name, sub, value, chevron, steps, value_room)
    n = len(_sub_lines(f, sub, lw, lines))
    return base + (n - 1) * leading(f.small)


def spot_row(c, f, rect, name, sub="", value="", on=False, chevron=False, sub_color=None, value_color=None,
             name_color=None, steps=False, value_room=None, slot="row", bg=None, enabled=True, name_font=None):
    """One row in the List look: the focus box when on, else a PANEL card (bg: another fill);
    the name in body (TEXT, DIM when not focused; FAINT when not enabled) at +ROW_PAD with its
    sub-line in small DIM under it (on as many lines as the row is tall for: row_height); the
    value in body at the right (TEXT focused, else DIM; value_color wins), before a › when
    chevron; steps: a value left and right change, the focused one between ‹ ›. A row too short
    for two lines shows the name alone. The focused row's name, sub-line and value slide when
    too long; the others are cut with "…". value_room: the value's width at most (default: what
    the name leaves, never under a third of the row). Returns the value's rect (or a zero-width
    rect at the value's right edge when there's none). name_font: the name a step heavier (h3:
    the Settings hub's sections, a door to a screen of their own)."""
    r = pygame.Rect(rect)
    nf = name_font or f.body
    card(c, r, on, RADIUS, bg)
    fill = theme.PANEL_HI if on else (theme.PANEL if bg is None else bg)
    right = r.right - ROW_PAD - (CHEV_W - 8 if chevron else 0) - (STEP_W if steps else 0)
    if chevron:
        draw_chevron(c, theme.DIM if on else theme.FAINT, (r.right - ROW_PAD - 2, r.centery), "right")
    x = r.left + ROW_PAD
    bh = f.body.get_height() / theme.K
    sh = f.small.get_height() / theme.K
    two = bool(sub) and r.height >= bh + sh - 2
    vw, lw = _widths(f, r.width, name, sub if two else "", value, chevron, steps, value_room)
    vr = pygame.Rect(right, r.centery, 0, 0)
    if value:
        want = width(f.body, value)
        col = value_color or (theme.TEXT if on else theme.DIM)
        if want <= vw + 0.5:
            vr = text(c, f.body, value, (right, r.centery), col, "midright")
        elif width(f.tiny, value) <= vw + 0.5:          # a little too long (a long language): a size or two smaller
            vf = f.small if width(f.small, value) <= vw + 0.5 else f.tiny
            vr = text(c, vf, value, (right, r.centery), col, "midright")
        else:
            vr = marquee(c, f.body, value, (right - vw, r.centery), col, maxw=vw, focused=on, anchor="midleft",
                         bg=fill, slot=(slot, "value"))
        if steps and on:
            draw_chevron(c, theme.ACCENT_HI, (vr.left - 12, r.centery), "left")
            draw_chevron(c, theme.ACCENT_HI, (r.right - ROW_PAD + 4, r.centery), "right")
    ncol = name_color or ((theme.TEXT if on else theme.DIM) if enabled else theme.FAINT)
    if two:
        L = leading(f.small)
        n = max(1, min(2, 1 + int((r.height - T(ROW_H)) // L) if r.height > T(ROW_H) else 1))
        subs = _sub_lines(f, sub, lw, n)
        nh = nf.get_height() / theme.K
        air = min(SUB_AIR, max(0, r.height - (nh - 2 + sh + (len(subs) - 1) * L)))   # name to sub-line
        block = nh - 2 + air + sh + (len(subs) - 1) * L
        gap = max(0, (r.height - block) / 2)
        marquee(c, nf, name, (x, r.top + gap - 1), ncol, maxw=lw, focused=on, bg=fill, slot=(slot, "name"))
        for k, ln in enumerate(subs):
            marquee(c, f.small, ln, (x, r.top + gap + nh - 3 + air + k * L), sub_color or theme.DIM, maxw=lw,
                    focused=on, bg=fill, slot=(slot, "sub", k))
    else:
        marquee(c, nf, name, (x, r.centery), ncol, maxw=lw, focused=on, anchor="midleft", bg=fill,
                slot=(slot, "name"))
    return vr


def side_title(c, f, x, y, w, title, font=None, color=None, lines=2):
    """The side column's heading (h3 by default; h2 for a section's name) in whole words on up
    to `lines` lines (the last slides when even that isn't enough). Returns the y under it."""
    font = font or f.h3
    rows = wrap(font, title, w, whole_words=True)
    L = leading(font)
    fh = font.get_height() / theme.K
    if len(rows) > lines:
        rows = rows[:lines - 1] + [" ".join(title.split()[len(" ".join(rows[:lines - 1]).split()):])]
    for k, ln in enumerate(rows):
        fit_line(c, ln, (x, y + k * L), color or theme.TEXT, w, (font,), bg=theme.BG, slot=("side-title", x, k))
    return y + L * (len(rows) - 1) + fh


def lead_help(c, f, rect, body, key=None, slot="lead-help", color=None, font=None):
    """Help in the lead style: a quiet rule down its left, the words in body DIM 16 after it,
    whole lines at a real leading; scrolls by itself when longer than rect (x, y, w, room).
    Returns the y under it (rect's top when there's nothing to say)."""
    x, y, w, room = rect
    if not body or room <= 0:
        return y
    font = font or f.body
    got = scroll_text(c, font, body, (x + 16, y, w - 16, room), color or theme.DIM, key=key, line_h=26,
                      bg=theme.BG, slot=slot)
    rrect(c, lead_rule_color(), (x, got.top + 3, LEAD_RULE, max(4, got.height - 6)), 1)
    return got.bottom


def side_pairs(c, f, x0, x1, y, pairs, end, more=None):
    """Name and value lines across x0..x1 from y: the name small DIM at the left, the value
    small TEXT at the right (a long pair takes two lines: the value under its name), pitch
    T(26). Stops before `end`, the last line then saying how many more (more(n) -> the words).
    Returns the y under the last line."""
    ph = T(26)
    for k, (name, value) in enumerate(pairs):
        one = width(f.small, name) + 16 + (width(f.small, value) if value else 0) <= x1 - x0
        names = [name] if one or width(f.small, name) <= x1 - x0 else wrap(f.small, name, x1 - x0, whole_words=True)
        h = ph if one else len(names) * ph + (ph - 4 if value else 0) - (ph if not value else 0)
        h = max(h, ph)
        left = len(pairs) - k
        if y + h > end or (left > 1 and y + h + ph > end):
            if more is not None:
                text(c, f.small, more(left), (x0, y), theme.DIM)
                y += ph
            break
        if one:
            vw = width(f.small, value) if value else 0
            text(c, f.small, name, (x0, y), theme.DIM, maxw=x1 - x0 - (vw + 16 if value else 0))
            if value:
                text(c, f.small, value, (x1, y), theme.TEXT, "topright")
        else:                                    # the name on its own line(s), the value under it at the right
            for j, ln in enumerate(names):
                text(c, f.small, ln, (x0, y + j * ph), theme.DIM, maxw=x1 - x0)
            if value:
                text(c, f.small, value, (x1, y + len(names) * ph - 4), theme.TEXT, "topright", maxw=x1 - x0)
        y += h
    return y


def head_row(c, f, y, title, count="", note="", x0=M, x1=W - M, right=""):
    """A list's head where a screen has no tabs: the title in h3 TEXT, its count small DIM 8
    after it on the same foot, a small DIM note 26 after that; `right`: small DIM words flush
    with x1. Returns the head's height."""
    hh = f.h3.get_height() / theme.K
    sh = f.small.get_height() / theme.K
    foot = y + hh - sh - 1
    rw = measure(f.small, right) + 24 if right else 0
    t = fit_line(c, title, (x0, y), theme.TEXT, x1 - x0 - rw, (f.h3, f.body), bg=theme.BG, slot=("head-row", x0, y))
    x = t.right
    if count:
        x = text(c, f.small, count, (x + 8, foot), theme.DIM).right
    if note and x + 26 + measure(f.small, note) <= x1 - rw:
        text(c, f.small, note, (x + 26, foot), theme.DIM)
    if right:
        text(c, f.small, right, (x1, foot), theme.DIM, "topright")
    return hh
