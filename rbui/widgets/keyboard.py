"""The one on-screen keyboard (Search, Settings text fields, Welcome) and its text field.

Keyboard owns the value, the layout, focus, touch, hardware typing, Shift and the #+=
symbols layer; a screen gives it a rect to draw into, a primary verb and its context keys."""
import re

import pygame
from rommlib import tr as _, trc as _c
from rbui import pads, theme
from rbui.draw import circle, fit_line, hline, marquee, measure, polyline, rrect, text

UNIT_GAP = 0.2          # the space between the grid and the context column, in key pitches
CONTEXT_SPAN = 1.6      # a context key's width, in key pitches
KEY_PITCH = 64              # one letter key and its gap, across (logical units): the same on every screen
KEY_GAP = 8                 # between two keys, both ways
KEY_H = 52              # a key's height; MIN_KEY_H when a screen's larger text leaves less room
MIN_KEY_H = 42
KEY_PAD = 10            # a word key's inset each side
PRIMARY_SPAN = (2, 3.25) # the primary verb's key, in pitches: as wide as its word needs, within these
WORD_KEYS = ("space", "delete", "clear")    # an icon, and the word beside it where the key has room

CONTEXT = {"url": ["https://", "http://", ":", "/"],
           "search": ["&", ":", "!", "(", ")"],
           "token": ["rmm_", "_"]}


class Key:
    __slots__ = ("label", "kind", "x0", "x1")

    def __init__(self, label, kind, x0, span):
        self.label, self.kind, self.x0, self.x1 = label, kind, x0, x0 + span

    @property
    def mid(self):
        return (self.x0 + self.x1) / 2


class Keyboard:
    """Four character rows (digits always on top), the action row, and an optional
    column of context keys beside them, one per row. mode "code": upper-case letters
    and digits only, for a pairing code."""
    LETTERS = ["1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm.,'"]
    SYMBOLS = ["1234567890", "!@#$%^&*()", "~`<>[]{}|\\", "_=+;:\"/?,."]
    CODE = ["1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"]
    # the action row, in pitches; Space takes what the primary key (sized to its word) leaves
    ACTIONS = [("shift", 1), ("sym", 1.25), ("space", None), ("delete", 1.75), ("clear", 1.75), ("primary", None)]
    CODE_ACTIONS = [("delete", 2.5), ("clear", 2.5), ("primary", None)]

    def __init__(self, primary, on_submit=None, value="", context=None, mode="text", maxlen=2048,
                 y_key="shift", on_change=None, on_touch=None):
        self.primary = primary
        self.on_submit, self.on_change, self.on_touch = on_submit, on_change, on_touch
        self.mode, self.maxlen, self.y_key = mode, maxlen, y_key
        context = CONTEXT.get(context, context) if isinstance(context, str) else context
        on_rows = set("".join(self.LETTERS))           # a key already on the rows isn't offered twice
        self.context = [] if mode == "code" else [k for k in (context or []) if k not in on_rows][:5]
        self.value = ""
        self.shift = self.sym = False
        self.r, self.c = 1, 0
        self.primary_span = PRIMARY_SPAN[0]     # set from the word's width as it's drawn (fit_primary)
        self.insert(value or "", notify=False)

    def nav_key(self):
        """The cursor and layer: a change is a move (the app's move sound)."""
        return self.r, self.c, self.shift, self.sym

    # ---- layout, in key pitches (one letter key + its gap = 1)
    def char_rows(self):
        if self.mode == "code":
            return self.CODE
        if self.sym:
            return self.SYMBOLS
        if self.shift:
            return [self.LETTERS[0]] + [r.upper() for r in self.LETTERS[1:]]
        return self.LETTERS

    @property
    def units(self):
        return 10 + (UNIT_GAP + CONTEXT_SPAN if self.context else 0)

    def keys(self):
        out = []
        for row in self.char_rows():
            x = (10 - len(row)) / 2
            out.append([Key(ch, "char", x + i, 1) for i, ch in enumerate(row)])
        x, acts = 0, []
        spec = self.CODE_ACTIONS if self.mode == "code" else self.ACTIONS
        p = self.primary_span if self.mode != "code" else 10 - sum(sp for k, sp in spec if sp)
        rest = 10 - p - sum(sp for k, sp in spec if sp)
        for kind, span in spec:
            span = span or (p if kind == "primary" else rest)
            acts.append(Key(self.label(kind), kind, x, span))
            x += span
        out.append(acts)
        for i, label in enumerate(self.context):
            out[i].append(Key(label, "context", 10 + UNIT_GAP, CONTEXT_SPAN))
        return out

    def label(self, kind):
        if kind == "primary":
            return self.primary
        if kind == "sym":
            return "abc" if self.sym else "#+="
        return {"space": _c("keyboard key", "Space"), "delete": _c("keyboard key", "Delete"),
                "clear": _c("keyboard key", "Clear")}.get(kind, "")

    def row_len(self, r):
        return len(self.keys()[r])

    @property
    def focus(self):
        return self.keys()[self.r][self.c]

    def at_edge(self, side):
        """Focus is on the first (side "left") or last ("right") key of its row."""
        return self.c == (0 if side == "left" else self.row_len(self.r) - 1)

    def enter(self, side, row):
        """Focus arrives from outside: the key at that end of a row."""
        self.r = max(0, min(4, row))
        self.c = 0 if side == "left" else self.row_len(self.r) - 1

    def _move_v(self, step):
        rows = self.keys()
        mid = rows[self.r][self.c].mid
        self.r = (self.r + step) % len(rows)
        self.c = min(range(len(rows[self.r])), key=lambda i: abs(rows[self.r][i].mid - mid))

    # ---- editing
    def allowed(self, ch):
        if self.mode == "code":
            return ch.isascii() and ch.isalnum()
        return ch.isprintable()

    def insert(self, s, notify=True):
        s = "".join(ch for ch in s if self.allowed(ch))
        if self.mode == "code":
            s = s.upper()
        if s:
            self.value = (self.value + s)[:self.maxlen]
            if notify:
                self.changed()

    def changed(self):
        if self.on_change:
            self.on_change()

    def delete(self):
        self.value = self.value[:-1]
        self.changed()

    def clear(self):
        self.value = ""
        self.changed()

    def submit(self):
        if self.on_submit:
            self.on_submit()

    def toggle_shift(self):
        if self.mode != "code":
            self.shift = self.sym or not self.shift
            self.sym = False

    def toggle_sym(self):
        if self.mode != "code":
            self.sym = not self.sym

    def press(self):
        k = self.focus
        if k.kind == "context" and k.label.endswith("://") and re.match(r"^[a-z]+://", self.value):
            # the scheme key on an address that has one (https:// is typed in already): it replaces it
            self.value = (k.label + self.value.split("://", 1)[1])[:self.maxlen]
            self.changed()
        elif k.kind in ("char", "context"):
            self.insert(k.label)
        else:
            {"shift": self.toggle_shift, "sym": self.toggle_sym, "space": lambda: self.insert(" "),
             "delete": self.delete, "clear": self.clear, "primary": self.submit}[k.kind]()
        self.c = min(self.c, self.row_len(self.r) - 1)

    def type_text(self, s):
        """A hardware keyboard's text: what this keyboard could type, nothing else."""
        self.insert(s)

    def tap(self, r, c):
        if self.on_touch:
            self.on_touch()
        self.r, self.c = r, c
        self.press()

    def action(self, a):
        """D-pad, A, X (delete), Y (space or Shift), Start and R (the primary verb), L (#+=).
        True if the keyboard used it."""
        if a in ("up", "down"):
            self._move_v(-1 if a == "up" else 1)
        elif a in ("left", "right"):
            self.c = (self.c + (1 if a == "right" else -1)) % self.row_len(self.r)
        elif a == "ok":
            self.press()
        elif a == "x":
            self.delete()
        elif a == "y" and self.y_key == "space":
            self.insert(" ")
        elif a == "y" and self.y_key == "shift":
            self.toggle_shift()
        elif a == "l1":
            self.toggle_sym()
        elif a in ("start", "r1"):
            self.submit()
        else:
            return False
        self.c = min(self.c, self.row_len(self.r) - 1)
        return True

    def hints(self):
        """The hint bar's keyboard part; the screen adds its own B."""
        if pads.INPUT_MODE["kb"]:
            return [("TYPE", _("Letters")), ("BKSP", _c("keyboard key", "Delete")), ("START", self.primary)]
        y = {"space": [("Y", _c("keyboard key", "Space"))],
             "shift": [("Y", _c("keyboard key", "Shift"))]}.get(self.y_key if self.mode != "code" else None, [])
        # (Menu still does it: the on-screen key names it, so the bar doesn't say it twice)
        return [("A", _c("verb", "Type")), ("X", _c("keyboard key", "Delete"))] + y

    # ---- drawing
    @staticmethod
    def height_for(kh=KEY_H, gap=KEY_GAP):
        return 5 * kh + 4 * gap

    def width_for(self, kw=KEY_PITCH - KEY_GAP, gap=KEY_GAP):
        return self.units * (kw + gap) - gap

    def rect_at(self, x, y, room=None, centerx=None):
        """The keyboard's rect at (x, y): every screen's keys the same size (KEY_PITCH across, KEY_H
        high), shorter keys (down to MIN_KEY_H) only when `room` (the height there is) is less.
        centerx: centred on it instead of starting at x."""
        kh = KEY_H if room is None else max(MIN_KEY_H, min(KEY_H, (room - 4 * KEY_GAP) // 5))
        r = pygame.Rect(x, y, round(self.width_for()), self.height_for(kh))
        if centerx is not None:
            r.centerx = centerx
        return r

    def fit_primary(self, f):
        """The primary key as wide as its word needs (in h3, PRIMARY_SPAN pitches at most)."""
        if self.mode == "code":
            return
        need = (measure(f.h3, self.primary) + 2 * KEY_PAD + KEY_GAP) / KEY_PITCH
        self.primary_span = max(PRIMARY_SPAN[0], min(PRIMARY_SPAN[1], round(need * 4 + 0.49) / 4))

    def rects(self, rect, gap=KEY_GAP):
        """[(row, col, Key, pygame.Rect)] for the keyboard drawn into rect."""
        rect = pygame.Rect(rect)
        p = (rect.width + gap) / self.units
        kh = (rect.height - 4 * gap) / 5
        out = []
        for ri, row in enumerate(self.keys()):
            y = rect.top + ri * (kh + gap)
            for ci, k in enumerate(row):
                x0, x1 = rect.left + k.x0 * p, rect.left + k.x1 * p - gap
                out.append((ri, ci, k, pygame.Rect(round(x0), round(y), round(x1) - round(x0), round(kh))))
        return out

    @staticmethod
    def row_at(y, rect, gap=KEY_GAP):
        """The row at height y, for focus coming in from beside the keyboard."""
        rect = pygame.Rect(rect)
        return max(0, min(4, int((y - rect.top) // ((rect.height + gap) / 5))))

    def row_mid(self, rect, gap=KEY_GAP):
        """The focused row's centre height, for focus leaving to beside the keyboard."""
        rect = pygame.Rect(rect)
        return rect.top + self.r * (rect.height + gap) / 5 + (rect.height - 4 * gap) / 10

    def draw(self, c, f, rect, focused=True, hit=None, gap=KEY_GAP):
        """Draw into rect (rect_at's); hit(rect, fn) registers each key's tap target. Letters in the
        key font; Shift, Space, Delete and Clear as icons, the word beside the icon where it fits;
        the primary verb in h3 on a key sized to it."""
        self.fit_primary(f)
        rects = self.rects(rect, gap)
        # the words beside the icons only when every word key has room for its own (one look per row)
        words = all(word_fits(f, k.label, kr) for _r, _c, k, kr in rects if k.kind in WORD_KEYS)
        for ri, ci, k, kr in rects:
            if hit:
                hit(kr, lambda ri=ri, ci=ci: self.tap(ri, ci))
            on = focused and (ri, ci) == (self.r, self.c)
            hot = (k.kind == "shift" and self.shift) or (k.kind == "sym" and self.sym)
            if on:                              # the focus: the lifted fill and a firm ring, the loudest key
                fill = theme.PANEL_HI
                rrect(c, fill, kr, 10)
                rrect(c, theme.ACCENT, kr, 10, 3)
            else:
                fill = theme.BG2 if k.kind == "context" else theme.PANEL_HI if hot else theme.PANEL
                rrect(c, fill, kr, 10)
            if k.kind == "context" and not on:
                rrect(c, theme.LINE, kr, 10, 1)
            # the primary key (Search, Connect) is marked by its label's tint alone until it has the focus
            col = theme.TEXT if on or hot else theme.ACCENT_HI if k.kind == "primary" else theme.DIM
            if k.kind == "shift":
                key_icon(c, f, "shift", kr.center, col)
            elif k.kind in WORD_KEYS:
                word_key(c, f, k.kind, k.label if words else "", kr, col)
            else:
                font = key_font(f, k, kr)
                if font:
                    text(c, font, k.label, kr.center, col, "center")
                else:                           # too long even in tiny: cut, and sliding on the focused key
                    marquee(c, f.tiny, k.label, (kr.left + KEY_PAD, kr.centery), col, maxw=kr.width - 2 * KEY_PAD,
                            focused=on, anchor="midleft", bg=fill, slot=("key", ri, ci))
        return pygame.Rect(rect)

    def note(self, c, f, rect, s, slot="kb-note", width=None):
        """A line under the keys ({TOKEN} glyphs work), small DIM, 18 below them, as wide as the
        keys (or width); a long one steps down to tiny, then slides. Returns the y under it."""
        rect = pygame.Rect(rect)
        r = fit_line(c, s, (rect.left, rect.bottom + 18), theme.DIM, width or rect.width, (f.small, f.tiny),
                     bg=theme.BG, slot=slot)
        return r.bottom


def key_font(f, k, kr):
    """The font a lettered key's label fits in: the key font for a letter, h3 for a word, a size
    or two smaller for a long one (another language's, larger text); None if not even tiny."""
    fonts = (f.key, f.h3, f.body) if len(k.label) <= 3 and k.kind != "primary" else (f.h3, f.body)
    room = kr.width - 2 * (KEY_PAD if k.kind == "primary" else 6)
    return next((ft for ft in fonts + (f.small, f.tiny) if measure(ft, k.label) <= room), None)


def icon_w(f):
    """An action key's icon width, at the text size."""
    return round(f.small.get_height() / theme.K)


def key_icon(c, f, kind, center, col):
    """Shift (an outlined arrow up), Space (an open bracket), Delete (a backspace tag with an x)
    or Clear (an x in a ring), drawn at center, as wide as icon_w."""
    cx, cy = center
    h = icon_w(f) / 2
    if kind == "shift":
        polyline(c, col, [(cx, cy - h), (cx + h, cy), (cx + h * .45, cy), (cx + h * .45, cy + h * .85),
                          (cx - h * .45, cy + h * .85), (cx - h * .45, cy), (cx - h, cy), (cx, cy - h)], 2)
    elif kind == "space":
        polyline(c, col, [(cx - h, cy - h * .2), (cx - h, cy + h * .45), (cx + h, cy + h * .45),
                          (cx + h, cy - h * .2)], 2)
    elif kind == "delete":
        t = h * .7
        polyline(c, col, [(cx - h, cy), (cx - h * .4, cy - t), (cx + h, cy - t), (cx + h, cy + t),
                          (cx - h * .4, cy + t), (cx - h, cy)], 2)
        d, mx = t * .45, cx + h * .3
        hline(c, col, (mx - d, cy - d), (mx + d, cy + d), 2)
        hline(c, col, (mx - d, cy + d), (mx + d, cy - d), 2)
    elif kind == "clear":
        circle(c, col, (cx, cy), h * .85, 2)
        d = h * .35
        hline(c, col, (cx - d, cy - d), (cx + d, cy + d), 2)
        hline(c, col, (cx - d, cy + d), (cx + d, cy - d), 2)


def word_fits(f, word, kr):
    """An action key's icon and word fit inside its padding."""
    return icon_w(f) + 6 + measure(f.small, word) <= kr.width - 2 * KEY_PAD


def word_key(c, f, kind, word, kr, col):
    """An action key's face: its icon, and its word (small) beside it when given and both fit
    inside the key's padding; else the icon alone (the hint bar names the button that does it)."""
    iw = icon_w(f)
    ww = measure(f.small, word) if word else 0
    if word and word_fits(f, word, kr):
        x = kr.centerx - (iw + 6 + ww) / 2
        key_icon(c, f, kind, (x + iw / 2, kr.centery), col)
        text(c, f.small, word, (x + iw + 6, kr.centery), col, "midleft")
        return True
    key_icon(c, f, kind, kr.center, col)
    return False


def mask(value):
    """A secret shown as its ends only."""
    if len(value) > 16:
        return value[:4] + "•" * min(24, len(value) - 8) + value[-4:]
    return "•" * len(value)


def text_field(c, f, rect, value, placeholder="", font=None, focused=True, cursor=True, secret=False):
    """A one-line text field: the value's tail stays in view, a cursor at its end."""
    font = font or f.h3
    rect = pygame.Rect(rect)
    rrect(c, theme.BG2, rect, 14)
    rrect(c, theme.ACCENT if focused else theme.LINE, rect, 14, 2)
    shown = mask(value) if secret else value
    while shown and measure(font, shown) > rect.width - 50:
        shown = shown[1:]
    if shown:
        r = text(c, font, shown, (rect.left + 22, rect.centery), theme.TEXT, "midleft")
    else:
        text(c, font, placeholder, (rect.left + 22, rect.centery), theme.FAINT, "midleft", maxw=rect.width - 44)
        r = pygame.Rect(rect.left + 20, rect.top, 0, rect.height)
    if cursor:
        hline(c, theme.ACCENT_HI, (r.right + 3, rect.top + 16), (r.right + 3, rect.bottom - 16), 2)
    return r


def code_slots(c, f, center_x, y, value, n=8, split=4, w=62, h=68, gap=10):
    """A short code as n boxes (a dash after the first `split`), the next one to fill outlined
    and underlined: a pairing code being typed. Returns the row's rect."""
    total = n * w + (n - 1) * gap + 2 * gap
    x0 = center_x - total // 2
    for i in range(n):
        r = pygame.Rect(x0 + i * (w + gap) + (2 * gap if i >= split else 0), y, w, h)
        cur = i == len(value)
        rrect(c, theme.PANEL_HI if cur else theme.BG2, r, 12)
        if cur:
            rrect(c, theme.ACCENT, r, 12, 2)
            hline(c, theme.ACCENT_HI, (r.centerx - 10, r.bottom - 14), (r.centerx + 10, r.bottom - 14), 2)
        if i < len(value):
            text(c, f.h1, value[i], r.center, theme.TEXT, "center")
        if i == split - 1:
            text(c, f.h2, "-", (r.right + gap * 1.5, r.centery), theme.FAINT, "center")
    return pygame.Rect(x0, y, total, h)
