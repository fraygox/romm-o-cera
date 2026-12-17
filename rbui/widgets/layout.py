"""List + panel: the list takes the width its rows need (up to LIST_MAX of the content), the
detail panel beside it takes the rest, out to the right edge. No dead strip, no row stretched
across the whole screen.

    lst, pan = split(need_width(f, rows))           # or split(676): a fixed need
    for i, r, on in self.row_rects(124, x=lst.left, w=lst.width):
        list_row(c, f, r, on, label, sub, status)
    p = Panel(c, f, pan, app=self.app, key=self.sel)
    p.actions([("A", "Games", fn)])                  # footer first: the body knows its room
    p.title(name, "3 games, 1.2 GB"); p.fact("Where", path); p.prose(why)
"""
import pygame
from rbui import theme
from rbui.theme import H, mix, T, W
from rbui.draw import (card, chevron as draw_chevron, circle, doc_layout, fit_line, fitting_font, focus_box, hline,
                       installed_mark, marquee, measure, meter, progress_bar, rich_text, rich_width, rrect, scroll_doc,
                       scroll_text, text, wrap)
from rbui.widgets.chips import button_chip, button_chip_width, status_chip, tag as draw_tag
from rbui.widgets.factsheet import fact_row_h, facts
from rbui.widgets.hero import verb_button, VERB_H
from rbui.widgets.tiles import cover, placeholder

CONTENT = pygame.Rect(32, 80, W - 64, 576)     # under the top bar, above the hint bar
GAP = 20                                       # between the list and the panel
LIST_MAX = 0.62                                # the list's width, at most, of the content's
LIST_MIN = 0.45                                # and at least (short rows still read as a list)
PANEL_MIN = 340                                # the panel never gets narrower (4:3)
ROWS_TOP = CONTENT.top + 44                    # the first row's y, under list_head
ROW_PAD = 22                                   # a row's text inset; 48 with a tick box or mark


def split(need=None, content=CONTENT, gap=GAP):
    """(list rect, panel rect) in content: the list `need` wide, kept between LIST_MIN and
    LIST_MAX of the content (and leaving the panel PANEL_MIN); None: as wide as allowed. The
    panel takes the rest, so the two always span the content exactly."""
    content = pygame.Rect(content)
    hi = max(0, min(int(content.width * LIST_MAX), content.width - gap - PANEL_MIN))
    lo = min(hi, int(content.width * LIST_MIN))
    lw = hi if need is None else max(lo, min(hi, int(need)))
    lst = pygame.Rect(content.left, content.top, lw, content.height)
    return lst, pygame.Rect(lst.right + gap, content.top, content.right - lst.right - gap, content.height)


def need_width(f, rows, mark=False, limit=200):
    """The list width rows need: [(label, sub, status)], each part may be empty; measured over
    the first `limit` rows (a long list is capped by split anyway)."""
    lab = sub = st = 0
    for row in rows[:limit]:
        label, s, status = (tuple(row) + ("", "", ""))[:3]
        lab = max(lab, measure(f.row, label or ""))
        sub = max(sub, measure(f.small, s or ""))
        st = max(st, measure(f.small, status or ""))
    return (48 if mark else ROW_PAD) + max(lab, sub) + (32 + st if st else 0) + 20


def list_head(c, f, lst, title, note="", note_color=None, color=None, bg=None):
    """The line above the rows: what the list is on the left, a count or total on the right
    (bg: what's behind it, default BG, for a note that slides)."""
    room = max(lst.width // 3, lst.width - 36 - measure(f.h3, title))     # a short title leaves the note more
    # a note too long for its room (larger text, a long language) a size smaller; then, as a title
    # too long for what's left, it slides to show its end
    font = fitting_font(note, room, f.small, f.tiny) if note else f.small
    nw = min(measure(font, note), room) if note else 0
    bg = theme.BG if bg is None else bg
    marquee(c, f.h3, title, (lst.left + 8, lst.top + 6), color or theme.TEXT, maxw=lst.width - 16 - (nw + 20 if nw else 0),
            bg=bg, slot=("head-title", lst.left, lst.top))
    if note:
        marquee(c, font, note, (lst.right - 8 - nw, lst.top + 10), note_color or theme.FAINT, maxw=nw, bg=bg,
                slot=("head-note", lst.left, lst.top))


def list_row(c, f, r, on, label, sub="", status="", status_color=None, label_color=None, sub_color=None,
             mark=None, slot="row", tag=None, tag_color=None, chevron=False, thumb=None, status_tick=False,
             box=None, mark_w=48, aside=None):
    """One row: the focus box, a mark at the left (mark(center) draws a tick box or dot and
    returns True when it did; mark_w is the room it takes) or a thumbnail (thumb(rect) draws a
    cover in a 3:4 box down the row's left), the label with a grey line under it (the focused
    row's slide when too long; in a row tall enough, two lines), a short status right-aligned in the row (status_tick: the
    on-the-box tick before it) and, left of it, a tag (chips.tag: a system, "queued"); chevron:
    a › at the right end (the row opens something). box: None, the focus box when on; a colour,
    draw.card filled with it (the focus box when on); False, none (the caller drew it). aside: a
    right column of two lines: the status moves up to the label's line and under it (frac,
    colour) draws a progress bar, a callable(rect) anything else, "" nothing (the sub then runs
    under the status, the row's full width). Returns the text's x."""
    if box is None:
        if on:
            focus_box(c, r)
    elif box is not False:
        card(c, r, on, bg=box)
    if thumb:
        th = r.height - 8
        tr = pygame.Rect(r.left + 8, r.top + 4, th * 3 // 4, th)
        thumb(tr)
        tx = tr.right + 14
    else:
        tx = r.left + (mark_w if mark and mark((r.left + (mark_w - 4) // 2, r.centery)) else ROW_PAD)
    right = r.right - 20
    if chevron:
        draw_chevron(c, theme.DIM if on else theme.FAINT, (right - 4, r.centery), "right")
        right -= 28
    lh, sh = f.row.get_height() / theme.K, f.small.get_height() / theme.K
    top = r.centery - ((lh + sh) / 2 if sub else lh / 2)
    sub_right = None                      # the sub's own right edge, when it differs from the label's
    if aside is not None:
        aw = min(300, r.width * 2 // 5)
        if status:                        # (too long: it slides while the row is focused)
            sw = min(measure(f.small, status), aw)
            marquee(c, f.small, status, (right - sw, top + (lh - sh) / 2), status_color or theme.DIM, maxw=sw,
                    focused=on, slot=slot + "-status")
        low = pygame.Rect(right - aw, int(top + lh), aw, int(sh))
        if callable(aside):
            aside(low)
        elif aside:
            progress_bar(c, (low.left, low.centery - 3, aw, 6), aside[0], aside[1])
        elif not tag:
            sub_right = right             # nothing under the status: the sub runs the row's width
        right = low.left - 24
    elif status:
        sw = min(measure(f.small, status), r.width * 2 // 5)      # (too long: it slides while the row is focused)
        sr = marquee(c, f.small, status, (right - sw, r.centery), status_color or theme.DIM, maxw=sw, focused=on,
                     anchor="midleft", slot=slot + "-status")
        right = sr.left - 24
        if status_tick:
            installed_mark(c, (sr.left - 14, r.centery), 7)
            right -= 22
    if tag:
        right = draw_tag(c, f.tiny, tag, (right, r.centery), "midright", color=tag_color).left - 16
    sub_w = (sub_right or right) - tx
    two = None                            # a tall row's grey line too long for one line: two lines
    if sub and aside is None and r.height >= lh + 2 * sh + 8 and "{" not in sub and measure(f.small, sub) > sub_w:
        two = wrap(f.small, sub, sub_w)
        if len(two) == 2:
            top = r.centery - (lh + 2 * sh) / 2
        else:
            two = None
    marquee(c, f.row, label, (tx, top), label_color or (theme.TEXT if on else theme.DIM), maxw=right - tx,
            focused=on, slot=slot + "-label")
    if two:
        for k, ln in enumerate(two):
            text(c, f.small, ln, (tx, top + lh + k * sh), sub_color or theme.FAINT)
    elif sub:
        marquee(c, f.small, sub, (tx, top + lh), sub_color or theme.FAINT, maxw=sub_w,
                focused=on, slot=slot + "-sub")
    return tx


def heading(c, font, s, pos, width, color=None, line_h=30):
    """A side panel's heading at pos (topleft): on two lines when it's too long for one (cut at
    the second). Returns how much taller than one line it came out, for what goes under it.
    line_h: its line step at Default."""
    line_h = T(line_h)
    lines = [s] if measure(font, s) <= width else wrap(font, s, width, 2)
    for k, ln in enumerate(lines):
        text(c, font, ln, (pos[0], pos[1] + line_h * k), theme.TEXT if color is None else color, maxw=width)
    return line_h * (len(lines) - 1)


def pair_line(c, f, x0, x1, y, label, value, color, label_color, line_h):
    """A label at x0 and its value ending at x1 on one line, in f.small; when they don't both fit
    (16 px apart), the value goes on the next line, right-aligned. Returns the height used."""
    lw, vw = measure(f.small, label), measure(f.small, value)
    if lw + 16 + vw <= x1 - x0:
        text(c, f.small, value, (x1, y), color, "topright")
        text(c, f.small, label, (x0, y), label_color)
        return T(line_h)
    text(c, f.small, label, (x0, y), label_color, maxw=x1 - x0)
    text(c, f.small, value, (x1, y + T(line_h) - 4), color, "topright", maxw=x1 - x0)
    return 2 * T(line_h) - 4


def notice(c, f, rect, title, body, color=None, slot="notice"):
    """A boxed message in a state colour (default RED): the title in that colour over a tint of
    it, the explanation under it (scrolling when longer than the box). Returns the rect."""
    color = theme.RED if color is None else color
    rect = pygame.Rect(rect)
    bg = mix(theme.BG2, color, 0.12)
    rrect(c, bg, rect, 14)
    rrect(c, color, rect, 14, 2)
    fit_line(c, title, (rect.left + 20, rect.top + 16), color, rect.width - 40, (f.h3, f.body), bg=bg, slot=slot + "-title")
    scroll_text(c, f.small, body, (rect.left + 20, rect.top + T(46), rect.width - 40, rect.height - T(46) - 14),
                theme.DIM, line_h=T(21), bg=bg, slot=slot)
    return rect


class Panel:
    """A detail panel, drawn top down: each call puts its piece under the last. Footers
    (actions, foot) go at the bottom and shrink the room the body has, so draw them first."""
    PAD = 24

    def __init__(self, c, f, rect, app=None, key=None, slot="panel"):
        self.c, self.f, self.app, self.key, self.slot = c, f, app, key, slot
        self.rect = rect = pygame.Rect(rect)
        rrect(c, theme.PANEL, rect, 16)
        self.x, self.w = rect.left + self.PAD, rect.width - 2 * self.PAD
        self.y, self.bottom = rect.top + self.PAD - 2, rect.bottom - self.PAD
        self.n = 0

    def room(self):
        return self.bottom - self.y

    def space(self, h):
        self.y += h

    def _slot(self):
        self.n += 1
        return "%s-%d" % (self.slot, self.n)

    def title(self, s, sub=None, sub_color=None, lines=2, note=None, small=False, center=False):
        """The heading (wraps, up to `lines`, then scrolls) and a line under it. note: a quiet
        word at the top right ("a minute's read"); small: the h3 heading (beside cover art);
        center: heading and line centred in the panel (under a cover) while the heading fits."""
        font, lh = (self.f.h3, T(25)) if small else (self.f.h2, T(32))
        w = self.w
        rows = wrap(font, s, w) if center and not note else ()
        if rows and len(rows) <= lines:
            for ln in rows:
                text(self.c, font, ln, (self.x + self.w // 2, self.y), theme.TEXT, "midtop")
                self.y += lh
            self.y += 4
        else:
            center = False
            if note:
                nr = text(self.c, self.f.small, note, (self.x + self.w, self.y + 6), theme.FAINT, "topright",
                          maxw=self.w // 2)
                w = nr.left - 16 - self.x
            self.y = scroll_text(self.c, font, s, (self.x, self.y, w, lines * lh), theme.TEXT, key=self.key,
                                 line_h=lh, slot=self._slot()).bottom + 4
        if sub:
            self.line(sub, sub_color or theme.DIM, self.f.body, center, 30)
        self.y += 12

    def line(self, s, color=None, font=None, center=False, h=None):
        """One line (default f.small, DIM). Left: one too long slides. Centred (under a cover):
        one too long steps down a size or two, then ends in "…", still centred (a sliding line
        would sit left-aligned under centred ones)."""
        font = font or self.f.small
        h = T(24 if h is None else h)          # (h: at Default)
        if center:
            if measure(font, s) > self.w:
                font = next((alt for alt in (self.f.small, self.f.tiny) if measure(alt, s) <= self.w), font)
            text(self.c, font, s, (self.x + self.w // 2, self.y), color or theme.DIM, "midtop", maxw=self.w)
        else:
            marquee(self.c, font, s, (self.x, self.y), color or theme.DIM, maxw=self.w, bg=theme.PANEL,
                    slot=self._slot())
        self.y += h

    def art(self, rom, size=(104, 138), name=""):
        """Cover art at the top left (rom None: a quiet box with name); the title and the lines
        drawn next go beside it, until under_art()."""
        r = pygame.Rect(self.x, self.y + 2, size[0], size[1])
        if rom is not None and self.app is not None:
            cover(self.c, self.app, rom, r, fit=True)
        else:
            placeholder(self.c, self.f, name, r)
        self._art = (r, self.x, self.w)
        self.x, self.w = r.right + 18, self.w - size[0] - 18

    def under_art(self, gap=16):
        """Back to the panel's full width, under the cover art."""
        art = getattr(self, "_art", None)
        if art:
            r, self.x, self.w = art
            self.y = max(self.y, r.bottom + gap)
            self._art = None

    def status(self, label, color=None):
        """A coloured state chip (chips.status_chip): "Newer in RomM"."""
        r = status_chip(self.c, self.f.small, label, (self.x, self.y), color, h=26)
        self.y = r.bottom + 10

    def reserve(self, fn=None, foot=True):
        """The rect of the panel's one big action, tapped like fn. foot: at the bottom, a footer
        drawn before the body; otherwise where the body has got to."""
        if foot:
            r = pygame.Rect(self.x, self.bottom - VERB_H, self.w, VERB_H)
            self.bottom = r.top - 16
        else:
            r = pygame.Rect(self.x, self.y, self.w, VERB_H)
            self.y = r.bottom + 14
        if fn and self.app is not None:
            self.app.hit(r, fn)
        return r

    def verb(self, label, kind="go", detail="", glyph="A", fn=None, frac=0.0, foot=True):
        """The panel's one big action (hero.verb_button), in reserve()."""
        r = self.reserve(fn, foot)
        verb_button(self.c, self.f, r, label, kind, detail, glyph, frac)
        return r

    def head(self, title, note="", note_color=None, color=None):
        """A list_head line at the top: what the panel holds left, a short state right."""
        list_head(self.c, self.f, pygame.Rect(self.x - 8, self.y - 6, self.w + 16, 0), title, note, note_color, color,
                  bg=theme.PANEL)
        self.y += T(40)

    def label(self, s, color=None):
        """A small grey caption over what follows ("Lately")."""
        text(self.c, self.f.small, s, (self.x, self.y), color or theme.FAINT, maxw=self.w)
        self.y += T(24)

    def card(self, label, sub="", status="", on=False, h=58, more=0, bottom=False, tap=None, chevron=False,
             **row):
        """A focusable box in the panel (a recessed draw.card, a list_row in its top h): the next
        one down, or with bottom the lowest one (draw those first, as footers). more: room under
        the row for a bar or chips; chevron: a › at the right (it opens something). tap is
        registered for the whole box. Returns (box, the room under the row)."""
        h = T(h)
        w, hh = self.w + 24, h + more
        if bottom:
            r = pygame.Rect(self.x - 12, self.bottom - hh, w, hh)
            self.bottom = r.top - 12
        else:
            r = pygame.Rect(self.x - 12, self.y, w, hh)
            self.y = r.bottom + 8
        if tap and self.app:
            self.app.hit(r, tap)
        card(self.c, r, on, bg=theme.BG2)
        list_row(self.c, self.f, pygame.Rect(r.left, r.top, r.width, h), on, label, sub, status, box=False,
                 slot=self._slot(), chevron=chevron, **row)
        return r, pygame.Rect(r.left + ROW_PAD, r.top + h, r.width - 2 * ROW_PAD, more)

    def fact(self, label, value, color=None):
        """A grey label with its value under it (skipped when there's no value)."""
        if value in (None, "") or self.room() < T(40):
            return
        self.facts([(label, value)], cols=1, colors={label: color} if color else None)

    def facts(self, pairs, cols=2, lines=None, strong=(), colors=None):
        """factsheet.facts in the panel's width: label-over-value cells in cols columns, scrolling
        when they're taller than `lines` fact rows (default: all the room left)."""
        h = self.room() if lines is None else min(self.room(), lines * fact_row_h(self.f, pairs))
        if h < T(40):
            return
        used = facts(self.c, self.f, pairs, (self.x, self.y, self.w, h), cols, key=self.key, slot=self._slot(),
                     strong=strong, colors=colors)
        self.y = used.bottom + 6 if used.height else self.y

    def pair(self, label, value, color=None, label_color=None):
        """Label on the left, value on the right of one line; when both don't fit there, the
        value goes right-aligned on a line of its own under the label. Skipped when there's no room
        left for it (larger text)."""
        one = measure(self.f.small, label) + 16 + measure(self.f.small, value) <= self.w
        if self.room() < (T(24) if one else 2 * T(24) - 4):
            return
        self.y += pair_line(self.c, self.f, self.x, self.x + self.w, self.y, label, value, color or theme.DIM,
                            label_color or theme.FAINT, 24)

    def bar(self, frac, color=None):
        """A progress bar across the panel: frac (0..1) of it in color, or parts as for meter."""
        meter(self.c, (self.x, self.y, self.w, 10), frac if isinstance(frac, list) else
              [(frac, theme.ACCENT if color is None else color)])
        self.y += 22

    def prose(self, s, label=None, color=None, lines=None, line_h=22):
        """A sentence or a few (label above it, if given), scrolling when it's longer than its
        room: `lines` lines at most, else all the room left. line_h: the line step at Default."""
        line_h = T(line_h)
        if label:
            if self.room() < 2 * line_h:
                return
            text(self.c, self.f.small, label, (self.x, self.y), theme.FAINT)
            self.y += line_h
        h = self.room() if lines is None else min(self.room(), lines * line_h)
        if not s or h < line_h:
            return
        used = scroll_text(self.c, self.f.small, s, (self.x, self.y, self.w, h), color or theme.DIM,
                           key=self.key, line_h=line_h, slot=self._slot())
        self.y = used.bottom + 14

    def doc(self, lines, slot=None):
        """A document ([(kind, text)]: headings, bullets, paragraphs; draw.scroll_doc) in all the
        room left, scrolling when longer. slot: name it to scroll_nudge it. True when it overflows."""
        h = self.room()
        if not lines or h < 24:
            return False
        slot = slot or self._slot()
        used = scroll_doc(self.c, self.f, lines, (self.x, self.y, self.w, h), key=self.key, slot=slot)
        self.y = used.bottom + 14
        return doc_layout(self.f, lines, self.w)[1] > h + 0.5

    def figure(self, value, sub=None, color=None):
        """A big number (a total, a size) and a line under it."""
        fit_line(self.c, value, (self.x, self.y), color or theme.TEXT, self.w, (self.f.h1, self.f.h2), bg=theme.PANEL,
                 slot=(self.slot, "figure"))
        self.y += T(46)
        if sub:                                     # (too long for the line: a size smaller, or it slides)
            fit_line(self.c, sub, (self.x, self.y), theme.DIM, self.w, (self.f.body, self.f.small), bg=theme.PANEL,
                     slot=(self.slot, "figure-sub"))
            self.y += T(30)
        self.y += 6

    def legend(self, items):
        """Lines with a coloured dot before each: [(colour, label)], a bar's key (colour None: no dot)."""
        for color, label in items:
            x = self.x
            if color is not None:
                circle(self.c, color, (x + 6, self.y + T(10)), 6)
                x += 20
            col = theme.DIM if color is not None else theme.FAINT
            room = self.x + self.w - x
            lines = [label] if measure(self.f.small, label) <= room else wrap(self.f.small, label, room, 2)
            for ln in lines:                        # a long one on two lines
                text(self.c, self.f.small, ln, (x, self.y + T(10)), col, "midleft", maxw=room)
                self.y += T(24) if ln is lines[-1] else T(21)
        self.y += 6

    def rule(self):
        hline(self.c, theme.LINE, (self.x, self.y), (self.x + self.w, self.y))
        self.y += 14

    def actions(self, items):
        """Footer chips: [(token, label, fn or None)] left to right, wrapping upwards; a chip
        with fn is tapped like its button."""
        lines, cur, cw = [], [], 0
        for tok, lab, fn in items:
            w = button_chip_width(self.f, tok, lab, self.w)
            if cur and cw + 8 + w > self.w:
                lines.append(cur)
                cur, cw = [], 0
            cur.append((tok, lab, fn))
            cw += (8 if cw else 0) + w
        if cur:
            lines.append(cur)
        y = self.bottom - T(36)
        for line in reversed(lines):
            x = self.x
            for tok, lab, fn in line:
                r = button_chip(self.c, self.f, (x, y), tok, lab, maxw=self.w)
                if fn and self.app:
                    self.app.hit(r, fn)
                x = r.right + 8
            y -= T(36) + 8
        self.bottom = y + T(36) + 8 - 16

    def foot(self, s, color=None, right="", right_color=None):
        """A rule and one line ({TOKEN} glyphs work) at the bottom; right: a second, shorter one
        at its right end (a server address), or on a line of its own under it when both don't fit."""
        y = self.bottom - T(22)
        left = self.x + self.w
        if right and rich_width(self.f, self.f.small, s) + 16 + measure(self.f.small, right) > self.w:
            # both don't fit on one line: the second goes on a line of its own under the first
            text(self.c, self.f.small, right, (self.x + self.w, y), right_color or theme.FAINT, "midright",
                 maxw=self.w)
            right, y = "", y - T(24)
        if not right and rich_width(self.f, self.f.small, s) > self.w:      # a long one: two lines (more scroll)
            scroll_text(self.c, self.f.small, s, (self.x, y - T(33), self.w, T(44)), color or theme.DIM, line_h=T(22),
                        slot=self.slot + "-foot")
            y -= T(22)
            s = ""
        hline(self.c, theme.LINE, (self.x, y - T(20)), (self.x + self.w, y - T(20)))
        if right:
            room = max(self.w * 2 // 5, self.w - 16 - measure(self.f.small, s))
            left = text(self.c, self.f.small, right, (self.x + self.w, y), right_color or theme.FAINT, "midright",
                        maxw=room).left - 16
        if s:
            rich_text(self.c, self.f, self.f.small, s, (self.x, y), color or theme.DIM, "midleft", maxw=left - self.x)
        self.bottom = y - T(36)


def bubble_at(lst):
    """Where a list's letter bubble goes: over the list, not the panel."""
    return (lst.centerx, H // 2)


ACTION_OF = {"A": "ok", "X": "x", "Y": "y"}


def hint_actions(scr, tokens=("A", "X", "Y")):
    """The screen's own A/X/Y hints as Panel.actions chips, each tapped like its button: the
    panel's buttons always say what the hint bar says."""
    return [(tok, lab, lambda a=ACTION_OF[tok]: scr.action(a)) for tok, lab in scr.hints() if tok in tokens]
