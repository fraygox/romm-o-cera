"""Fonts, drawing primitives, text (glyph fallback, the rendered-text cache, wrapping) and
prose with inline controller glyphs.

TEXT_BUDGET / COVER_BUDGET are set at start-up (startup.fit_memory_budgets): read them
as draw.TEXT_BUDGET from other modules."""
import math
import os
import re
import sys
import threading
import unicodedata
from collections import OrderedDict

import pygame
import rommlib
from rommlib import tr as _
from rbui import APP_DIR, theme
from rbui.theme import LR, mix, S, SR
from rbui.pads import pad_face, TOKENS


# (asked of every text drawn: a look through the facade each time was a tenth of a frame)
FIT_CHECK, AUDIT_MARK, _language = rommlib.FIT_CHECK, rommlib.AUDIT, rommlib.language


FONT_DIRS = ["/usr/share/fonts/dejavu", "/usr/share/fonts/dejavu-sans-fonts",
             "/usr/share/fonts/truetype/dejavu", os.path.join(APP_DIR, "fonts")]


CJK_FONTS = ["/usr/share/emulationstation/resources/DroidSansFallbackFull.ttf",
             "/usr/share/fonts/truetype/droid/DroidSansFallback.ttf",
             "/usr/share/fonts/google-droid-sans-fonts/DroidSansFallbackFull.ttf"]
# Hangul: Droid has none. EmulationStation's own Korean font first (its weight
# matches Rubik's), Nanum otherwise. Batocera's Noto CJK fonts are variable
# fonts that SDL_ttf draws at their thinnest weight, so they aren't used.
HANGUL_FONTS = ["/usr/share/emulationstation/resources/PyeojinGothic-Medium.ttf",
                "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
                "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"]
HANGUL = ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7FF))
FALLBACK = {}   # Font -> [same-size Fonts tried in turn for characters it doesn't have]
FONT_PATH = {}  # Font -> the file it was made from (coverage is per file, at any size)
FONT_CACHE = {}  # (file, size) -> Font: one open file each, however often Fonts() is made
FONT_PT = {}     # Font -> its size in logical units (the point size at this text size), for leading()


def find_font(name):
    for d in FONT_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


class Fonts:
    def __init__(self):
        self.remake()

    def remake(self):
        """Make the fonts again at theme.K and theme.TEXT_SCALE, in place: every screen holds this
        object, so a new text size shows on the next frame."""
        fdir = os.path.join(APP_DIR, "fonts")
        bundled = lambda n: os.path.join(fdir, n) if os.path.exists(os.path.join(fdir, n)) else None  # noqa: E731
        dv = find_font("DejaVuSans.ttf")
        reg = bundled("Rubik-Regular.ttf") or dv
        med = bundled("Rubik-Medium.ttf") or find_font("DejaVuSans-Bold.ttf") or reg
        bold = bundled("Rubik-SemiBold.ttf") or med
        # for characters Rubik lacks: Greek, arrows, music and other symbols; Chinese
        # and Japanese; Korean (game titles and descriptions come in every script)
        chain = [p for p in (dv, next((p for p in CJK_FONTS if os.path.exists(p)), None),
                             next((p for p in HANGUL_FONTS if os.path.exists(p)), None)) if p and p != reg]
        def font(path, size):
            if (path, size) not in FONT_CACHE:
                f = FONT_CACHE[(path, size)] = pygame.font.Font(path, size)
                FONT_PATH[f] = path
            return FONT_CACHE[(path, size)]

        def mk(path, size):
            pt = size * theme.TEXT_SCALE
            size = max(6, int(round(pt * theme.K)))
            f = font(path, size)
            FALLBACK[f] = [font(p, size) for p in chain]
            FONT_PT[f] = pt
            return f
        mono = bundled("DejaVuSansMono.ttf") or find_font("DejaVuSansMono.ttf") or reg
        self.mono_at = lambda pt: mk(mono, pt / theme.TEXT_SCALE)   # fixed-width, at a size of its own: the reader fits it to its columns
        self.h1 = mk(bold, 36)
        self.h2 = mk(bold, 25)
        self.h3 = mk(med, 20)
        self.body = mk(reg, 19)
        self.row = mk(reg, 21)
        self.small = mk(reg, 18)
        self.cond = mk(reg, 18)
        self.strong = mk(med, 18)   # small's size a step heavier: a word that needs you ("Failed")
        self.tiny = mk(reg, 16)     # (a size under small, same weight: a line that falls back to it mustn't read as bold)
        self.key = mk(med, 24)
        self.btn = mk(bold, 16)


# ------------------------------------------------------------------ drawing

def shape(surf, key, box, paint):
    """Draw with pygame.draw on surf: paint(surface, dx, dy) draws the shape moved by (dx, dy). On a
    GPU canvas (rbui/gpu.py) it's drawn once for its key and kept; box: what it covers (physical)."""
    if isinstance(surf, pygame.Surface):
        paint(surf, 0, 0)
    else:
        surf.shape(key, box, paint)


def rect_px(surf, color, rect, width=0, radius=0):
    """pygame.draw.rect in physical pixels, on either kind of canvas."""
    if isinstance(surf, pygame.Surface):
        pygame.draw.rect(surf, color, rect, width, border_radius=radius)
    else:
        surf.rounded(color, pygame.Rect(rect), width, radius)


def _points(surf, what, color, pts, width, draw_at):
    """A shape through points (physical): draw_at(surface, points) draws it."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x, y, m = min(xs), min(ys), width + 1
    box = pygame.Rect(x - m, y - m, max(xs) - x + 2 * m + 1, max(ys) - y + 2 * m + 1)
    shape(surf, (what, tuple(color), width, tuple((a - x, b - y) for a, b in pts)), box,
          lambda s, dx, dy: draw_at(s, [(a + dx, b + dy) for a, b in pts]))


def polygon(surf, color, pts, width=0):
    """pygame.draw.polygon through points in physical pixels, on either kind of canvas."""
    _points(surf, "polygon", color, pts, width, lambda s, at: pygame.draw.polygon(s, color, at, width))


_VEIL = [None, None]        # ((width, colour), a strip of it): a dialog's veil is drawn every frame


def veil(surf, rgba):
    """A see-through colour over the whole canvas (what's under a dialog)."""
    fit_layer()
    if isinstance(surf, pygame.Surface):
        (w, h), step = surf.get_size(), 64
        if _VEIL[0] != (w, tuple(rgba)):
            strip = pygame.Surface((w, step), pygame.SRCALPHA)
            strip.fill(rgba)
            _VEIL[:] = (w, tuple(rgba)), strip
        for y in range(0, h, step):
            surf.blit(_VEIL[1], (0, y))
    else:
        surf.veil(rgba)


def rrect(surf, color, rect, radius=10, width=0):
    rect_px(surf, color, SR(rect), max(1, S(width)) if width else 0, S(radius))


def focus_box(surf, rect, radius=10):
    """The one focus treatment: lifted fill + violet outline."""
    rrect(surf, theme.PANEL_HI, rect, radius)
    rrect(surf, theme.ACCENT, rect, radius, 2)


def tick_box(surf, center, on, size=18):
    """A pick's box: filled and ticked when picked, an outline when not."""
    x, y = center
    h = size / 2
    rrect(surf, theme.ACCENT if on else theme.LINE, (x - h, y - h, size, size), 4, 0 if on else 2)
    if on:
        polyline(surf, theme.TEXT, [(x - 4, y), (x - 1, y + 3), (x + 4, y - 3)], 2)


def circle(surf, color, center, radius, width=0):
    x, y, r, w = S(center[0]), S(center[1]), max(1, S(radius)), max(1, S(width)) if width else 0
    shape(surf, ("circle", tuple(color), r, w), pygame.Rect(x - r - 1, y - r - 1, 2 * r + 3, 2 * r + 3),
          lambda s, dx, dy: pygame.draw.circle(s, color, (x + dx, y + dy), r, w))


def hline(surf, color, a, b, width=1):
    a, b, w = (S(a[0]), S(a[1])), (S(b[0]), S(b[1])), max(1, S(width))
    if isinstance(surf, pygame.Surface):
        pygame.draw.line(surf, color, a, b, w)
    elif a[1] == b[1]:                  # level: a plain bar, placed as pygame.draw.line places it
        surf.fill(color, (min(a[0], b[0]), a[1] - (w - 1) // 2, abs(b[0] - a[0]) + 1, w))
    else:
        _points(surf, "line", color, (a, b), w, lambda s, at: pygame.draw.line(s, color, at[0], at[1], w))


def polyline(surf, color, pts, width=1):
    w = max(1, S(width))
    _points(surf, "lines", color, [(S(x), S(y)) for x, y in pts], w,
            lambda s, at: pygame.draw.lines(s, color, False, at, w))


def arc(surf, color, rect, a0, a1, width=1):
    r, w = SR(rect), max(1, S(width))
    shape(surf, ("arc", tuple(color), a0, a1, w), r.inflate(4, 4),
          lambda s, dx, dy: pygame.draw.arc(s, color, r.move(dx, dy), a0, a1, w))


def installed_mark(surf, center, radius=9):
    """The green tick for "on this box"."""
    x, y = center
    k = radius / 9
    circle(surf, theme.GREEN, center, radius)
    polyline(surf, theme.BG, [(x - 4 * k, y), (x - k, y + 3 * k), (x + 4 * k, y - 3 * k)], 2)


def kept_mark(surf, center, radius=9):
    """The mark of a collection kept on this box: an arrow down onto a line (what's added to it
    in RomM comes down by itself), on the accent colour."""
    x, y = center
    k = radius / 9
    ink = theme.ink_on(theme.ACCENT)
    circle(surf, theme.ACCENT, center, radius)
    polyline(surf, ink, [(x, y - 5 * k), (x, y + 1.5 * k)], 2)
    polyline(surf, ink, [(x - 3 * k, y - 1.5 * k), (x, y + 1.5 * k), (x + 3 * k, y - 1.5 * k)], 2)
    polyline(surf, ink, [(x - 4 * k, y + 4.5 * k), (x + 4 * k, y + 4.5 * k)], 2)


def _wide(ch):
    return ord(ch) >= 0x2E80        # CJK, kana, hangul, fullwidth forms


def _unspaced(ch):
    """A character of a script written without spaces (Chinese, Japanese): a line may break
    beside it. Korean has spaces between its words."""
    return _wide(ch) and not any(a <= ord(ch) <= b for a, b in HANGUL)


_HAS = {}       # (font file, char) -> it has a glyph for it
_PROBE = {}     # font file -> (a small Font of it, its "missing glyph" pixels)


def _has_glyph(path, ch):
    """SDL_ttf draws a character a font lacks as that font's missing-glyph box
    (and its metrics don't tell): compare with an unassigned code point."""
    k = (path, ch)
    if k not in _HAS:
        if path in HANGUL_FONTS and not any(a <= ord(ch) <= b for a, b in HANGUL):
            _HAS[k] = False                 # only Hangul from these (their other glyphs aren't Rubik-like)
            return False
        if path not in _PROBE:
            f = pygame.font.Font(path, 16)
            _PROBE[path] = (f, pygame.image.tobytes(f.render("\u0378", True, (255,) * 3, (0,) * 3), "RGB"))
        f, missing = _PROBE[path]
        try:
            _HAS[k] = pygame.image.tobytes(f.render(ch, True, (255,) * 3, (0,) * 3), "RGB") != missing
        except pygame.error:                # zero width (a combining mark): nothing to draw, no box either
            _HAS[k] = True
    return _HAS[k]


def _font_for(font, chain, ch):
    if ch.isascii() or ch.isspace() or _has_glyph(FONT_PATH[font], ch):
        return font
    if any(a <= ord(ch) <= b for a, b in HANGUL):
        # Hangul from the Korean font first: Droid has some syllables, and draws several of them
        # wrong (감 as 가 and a loose ㅁ)
        chain = [f for f in chain if FONT_PATH[f] in HANGUL_FONTS] + [f for f in chain if FONT_PATH[f] not in HANGUL_FONTS]
    # the first fallback that has it; none does (an emoji): the font's own box
    return next((f for f in chain if _has_glyph(FONT_PATH[f], ch)), font)


AUDIT_SEEN = {}        # in the audit language ("xx", tools/i18n.py audit): text drawn that no tr() made -> times
AUDIT_OK = set()       # ...and text that did, its mark taken off (a marquee, a wrapped line drawn from it again)
AUDIT_SCENE = [None]   # what's on screen (tools/shots.py: the scene) -> AUDIT_WHERE[text]: where it was seen
AUDIT_WHERE = {}


def audit(s):
    """In the audit language: note a string about to be drawn that didn't come from tr(), and
    take the mark off one that did. Returns the string to draw. A string that's (part of) one
    whose mark was taken off already (a wrapped line of it, its "…" cut) isn't noted."""
    if _language() != "xx" or not isinstance(s, str):
        return s
    if AUDIT_MARK in s:
        s = s.replace(AUDIT_MARK, "")
        AUDIT_OK.add(" ".join(s.split()))
        return s
    if sum(ch.isalpha() for ch in s) >= 2:
        cut = s.strip().endswith("…")
        core = " ".join(s.strip().rstrip("…").split())
        if core not in AUDIT_OK and not any(_part_of(core, ok, cut) for ok in AUDIT_OK):
            AUDIT_SEEN[s] = AUDIT_SEEN.get(s, 0) + 1
            if AUDIT_SCENE[0]:
                AUDIT_WHERE.setdefault(s, set()).add(AUDIT_SCENE[0])
    return s


# ------------------------------------------------------------------ the fit check
#
# ROMM_BROWSER_FIT=1 (rommlib.FIT_CHECK, tools/shots.py writes fit.txt): the app's own text (what
# tr() made, which then carries the AUDIT mark) is followed through drawing, and what didn't fit is
# noted: "cut" (shortened with "…"), "dropped" (a hint left off the bar), "wide" (past the edge of
# what it's drawn on) and "overlap" (its letters on another text's in the same frame and layer: what
# a dialog or a toast covers is a layer below), and as "slides" a focusable row's line that's cut
# while unfocused (marquee shows it whole when focused). Off, it costs one dict lookup per text.

FIT = {"frame": [], "notes": [], "layer": 0, "mine": False, "slides": False}


def fit_frame():
    """Start noting a new frame (tools/shots.py: before the frame it saves)."""
    FIT["frame"], FIT["notes"], FIT["layer"], FIT["mine"] = [], [], 0, False


def fit_layer():
    """What's drawn from here on is over what came before (a dialog's veil, a toast)."""
    if FIT_CHECK["on"]:
        FIT["layer"] += 1


def _caller():
    """Where the text is drawn from: the first frame outside draw.py and the widgets, with the
    widget it went through."""
    f, via = sys._getframe(2), None
    while f is not None:
        fn = f.f_code.co_filename.replace("\\", "/")
        if "/rbui/" in fn and not fn.endswith("/rbui/draw.py"):
            if "/rbui/widgets/" in fn:
                via = via or "%s.%s" % (os.path.basename(fn)[:-3], f.f_code.co_name)
            else:
                return "%s:%d %s" % (fn[fn.rindex("/rbui/") + 1:], f.f_lineno, f.f_code.co_name), via
        f = f.f_back
    return "?", via


def fit_note(kind, s, font=None, room=None, need=None, rect=None):
    """Note app text that didn't fit: kind "cut" / "wide" / "dropped"; room and need in logical px."""
    if not FIT_CHECK["on"]:
        return
    if kind == "cut" and FIT["slides"]:
        kind = "slides"             # an unfocused row's line: it slides when the row is focused
    where, via = _caller()
    FIT["notes"].append({"kind": kind, "text": s.replace(AUDIT_MARK, ""), "room": room, "need": need,
                         "size": font.get_height() if font else None, "where": where, "via": via,
                         "rect": tuple(rect) if rect is not None else None})


_INK = {}       # id of a rendered Surface -> (Surface, its ink's rect, its ink's mask)


def _fit_drawn(surf, img, r, s, mine):
    """Note a text drawn at r (physical) for the overlap check: its ink, inside the clip."""
    ink = _INK.get(id(img))
    if ink is None or ink[0] is not img:
        ink = _INK[id(img)] = (img, img.get_bounding_rect(), pygame.mask.from_surface(img, 96))
        if len(_INK) > 4096:
            _INK.clear()
    raw = box = ink[1].move(r.topleft)
    clip = surf.get_clip() if isinstance(surf, pygame.Surface) else None
    if clip is not None:
        box = box.clip(clip)
    if not (box.width and box.height):
        return                              # out of sight (scrolled away)
    mine = mine or FIT["mine"]
    FIT["frame"].append((FIT["layer"], box, s, mine, _caller() if mine else None, ink[2], r.topleft, id(surf)))
    if mine and clip == surf.get_rect() and not clip.contains(raw):
        # past the edge of what it's drawn on, where nothing clips it on purpose
        over = max(clip.left - raw.left, raw.right - clip.right, clip.top - raw.top, raw.bottom - clip.bottom)
        fit_note("wide", s, None, None, round(over / theme.K, 1), LR(raw))


def fit_overlaps(least=2):
    """Pairs of texts in the frame, one of them the app's, whose letters touch: more than least
    logical px² of their ink (where it's seen) on the same pixels. [(text, other, its where,
    (the overlap's width, height))]."""
    out, seen, rows = [], set(), FIT["frame"]
    t = least * theme.K * theme.K
    for i, (la, a, sa, ma, wa, ka, pa, ca) in enumerate(rows):
        for lb, b, sb, mb, wb, kb, pb, cb in rows[i + 1:]:
            if la != lb or ca != cb or not (ma or mb) or sa == sb:      # (the same text over itself: on purpose)
                continue
            o = a.clip(b)
            if not (o.width and o.height):
                continue
            both = ka.overlap_mask(kb, (pb[0] - pa[0], pb[1] - pa[1]))
            seen_part = pygame.mask.Mask(ka.get_size())
            seen_part.draw(pygame.mask.Mask(o.size, fill=True), (o.left - pa[0], o.top - pa[1]))
            if both.overlap_area(seen_part, (0, 0)) > t:
                s, other, where = (sa, sb, wa) if ma else (sb, sa, wb)
                if (s, other) not in seen:
                    seen.add((s, other))
                    out.append((s, other, where, (o.width / theme.K, o.height / theme.K)))
    return out


def _part_of(core, ok, cut):
    """core is a piece of the translated ok as drawing makes them: a wrapped line of it (whole
    words), or with cut, its start cut short with "…" (which may end mid-word). Never just any
    letters inside it ("Off" isn't part of "Offline")."""
    at = ok.find(core)
    while at >= 0:
        end = at + len(core)
        if (at == 0 or not ok[at - 1].isalnum() or not core[0].isalnum()) and \
                (cut or end == len(ok) or not ok[end].isalnum() or not core[-1].isalnum()):
            return True
        at = ok.find(core, at + 1)
    return False


MAX_DRAWN = 400        # characters of one piece of text drawn at most: the rest becomes "…"
_SPACE_LIKE = "\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f" + chr(0x85)       # (NEL)
LITERAL = chr(0x2060)        # after a "{" (literal()): what follows is text, never a control's glyph


def literal(s):
    """s as text that is drawn as it is written: a "{A}" in it stays those three characters where
    the app's own words would show the A button (text(), fit_line(), scroll_text() and marquee() put
    a control's glyph for a {TOKEN} and close the spaces round it). For what RomM or a file says: a
    walkthrough's lines, a note, a summary, a game's name. The mark it leaves after each "{" is
    invisible: it's kept through wrapping and dropped as the text is measured and drawn (_runs)."""
    if not s or "{" not in s:
        return s
    return s.replace(LITERAL, "").replace("{", "{" + LITERAL)


def drawable(s):
    """s as the fonts can draw it. Names come from RomM in any Unicode: a lone surrogate (a
    broken escape in its JSON) becomes U+FFFD, a tab or line break a space, and other control
    and format characters (NUL, ESC, zero-width spaces and joiners, bidi controls) go: SDL_ttf
    refuses NUL and surrogates outright, and a piece of text made only of invisible characters
    has no width, which it refuses too. Combining marks are joined to their letter (NFC), as
    the fonts have most accented letters whole."""
    if LITERAL in s:
        return LITERAL.join(drawable(part) for part in s.split(LITERAL))      # (kept: _runs drops it)
    if s.isprintable():
        return s if s.isascii() or unicodedata.is_normalized("NFC", s) else unicodedata.normalize("NFC", s)
    out = []
    for ch in s:
        cat = unicodedata.category(ch)
        if cat == "Cs":
            out.append(chr(0xFFFD))
        elif cat in ("Cc", "Zl", "Zp"):
            if ch in _SPACE_LIKE or cat != "Cc":
                out.append(" ")
        elif cat != "Cf":
            out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def _starts(s):
    """Where each character of s starts with the combining marks after it (never between a
    letter and its accent, or an emoji and its variation selector), and len(s)."""
    if s.isascii():
        return list(range(len(s) + 1))
    out = [i for i, ch in enumerate(s) if i == 0 or not unicodedata.category(ch).startswith("M")]
    return out + [len(s)]


def _drop_last(s):
    """s without its last character and that character's combining marks."""
    cut = _starts(s)
    return s[:cut[-2]] if len(cut) > 1 else ""


def _fit(font, s, width, tail="", least=0):
    """The longest start of s (cut between characters, never inside one's marks) that with
    tail measures at most width; at least `least` characters of it. Halving, not one by one:
    a name thousands of characters long is cut in a dozen measures."""
    cut = _starts(s)
    lo, hi = min(least, len(cut) - 1), len(cut) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _width(font, s[:cut[mid]] + tail) / theme.K <= width:     # (not kept: these halves are measured once)
            lo = mid
        else:
            hi = mid - 1
    return s[:cut[lo]]


def _runs(font, s):
    """Split s into (font, chunk) runs: each character in the first font of
    font + FALLBACK[font] that has it; a combining mark stays with its letter's
    font when that font has it. s is made drawable() first and cut to MAX_DRAWN."""
    if AUDIT_MARK in s:
        s = s.replace(AUDIT_MARK, "")
    s = drawable(s)
    if LITERAL in s:
        s = s.replace(LITERAL, "")
    if len(s) > MAX_DRAWN:
        s = _drop_last(s[:MAX_DRAWN + 1]) + "…"
    chain = FALLBACK.get(font)
    if not chain or s.isascii():
        return [(font, s)]
    out = []
    for ch in s:
        if out and unicodedata.category(ch).startswith("M") and _has_glyph(FONT_PATH[out[-1][0]], ch):
            f = out[-1][0]
        else:
            f = _font_for(font, chain, ch)
        if out and out[-1][0] is f:
            out[-1] = (f, out[-1][1] + ch)
        else:
            out.append((f, ch))
    return out


def _render_run(f, chunk, color):
    try:
        return f.render(chunk, True, color)
    except pygame.error:                    # nothing in it has width (a mark on its own): nothing to draw
        return pygame.Surface((0, f.get_height()), pygame.SRCALPHA)


def line_extra(font, s):
    """How much taller (logical px) a line of s is than one in font's own letters: a fallback
    font's characters (CJK, kana, Hangul) keep font's baseline but take their own line height,
    so a layout that steps lines by a constant made for font adds this for such a line."""
    if not s or s.isascii() or not FALLBACK.get(font):
        return 0
    h = max(f.get_height() for f, _chunk in _runs(font, s))
    return max(0, h - font.get_height()) / theme.K


def fitting_font(s, width, *fonts):
    """The first of fonts (largest first) that draws s within width; else the last."""
    for f in fonts:
        if measure(f, s) <= width:
            return f
    return fonts[-1]


LEADING = 1.3          # wrapped lines are at least this many times the font's size apart


def leading(font, at_least=0):
    """The step from one wrapped line to the next in font (logical px): at least LEADING times
    its size at the current text size, and at least T(at_least) (a layout's own pitch, given at
    Default). Every block of wrapped prose steps by this, so larger text keeps air between lines."""
    pt = FONT_PT.get(font) or font.get_height() / theme.K / 1.2
    return max(theme.T(at_least) if at_least else 0, int(math.ceil(LEADING * pt - 1e-6)))


def text_lines(surf, font, lines, pos, color=None, pitch=None):
    """Lines (already wrapped) from pos (topleft) down, pitch apart (default: leading(font)).
    Returns the y under the last line's step."""
    x, y = pos
    step = leading(font, pitch or 0)
    for ln in lines:
        text(surf, font, ln, (x, y), color)
        y += step
    return y


def fit_line(surf, s, pos, color, maxw, fonts, anchor="topleft", bg=None, slot=None):
    """One line in maxw: in the first of fonts (largest first) it fits in, drawn as text() would;
    when it fits in none (larger text, a long language) it slides in the last, as marquee() does.
    anchor: topleft, midleft, midtop, center, topright or midright. Returns the rect drawn."""
    s = s or ""
    rich = bool(FONTS.get("f") and "{" in s and GLYPH_RE.search(s))
    width = (lambda f: rich_width(FONTS["f"], f, s)) if rich else (lambda f: measure(f, s))
    font = next((f for f in fonts if width(f) <= maxw), None)
    if font is not None:
        return (rich_text(surf, FONTS["f"], font, s, pos, color, anchor, maxw=maxw) if rich else
                text(surf, font, s, pos, color, anchor, maxw=maxw))
    x, y = pos
    if anchor in ("midtop", "center"):
        x -= maxw / 2
    elif anchor in ("topright", "midright"):
        x -= maxw
    mid = "midleft" if anchor in ("midleft", "midright", "center") else "topleft"
    return marquee(surf, fonts[-1], s, (x, y), color, maxw=maxw, anchor=mid, bg=bg, slot=slot or ("fit-line", s))


_WIDTHS = {}            # (font, text) -> its width (physical px): a screen asks for the same few hundred every frame
_CUTS = {}              # (font, text, width, K) -> the text as text() draws it in that width
_WRAPPED = {}           # (font, text, width, max_lines, whole_words, K) -> wrap()'s lines
KEPT = 4096             # of each, at most: then it starts over (a screen fills it again in one frame)
KEPT_LEN = 1000         # a longer text isn't kept: it's measured once as it's wrapped, not every frame


def _keep(cache, key, value):
    if len(cache) >= KEPT:
        cache.clear()
    cache[key] = value
    return value


def _width(font, s):
    return sum(f.size(chunk)[0] for f, chunk in _runs(font, s))


def measure(font, s):
    """width in logical units"""
    key = (font, s)
    w = _WIDTHS.get(key)
    if w is None:
        w = _width(font, s)
        if len(s) <= KEPT_LEN:
            _keep(_WIDTHS, key, w)
    return w / theme.K


# Memory: rendered text and decoded covers are kept in RAM by size, not by
# count: at 4K one line of text is ~180 KB and one cover several MB, so a count
# limit let a long scroll reach gigabytes. What's dropped comes back from the
# fonts / the disk cache, in milliseconds.
TEXT_BUDGET = 64 << 20          # rendered strings (a full screen of 4K text is ~25 MB)
COVER_BUDGET = 64 << 20         # decoded covers, already shrunk to what's drawn (~1.8 MB each at 4K)
COVER_ENTRIES = 400            # covers tracked at once, loading and "no cover" ones included
COVER_DECODES = threading.BoundedSemaphore(2)   # a 4000 px cover is ~100 MB while it decodes


def surface_bytes(img):
    return img.get_width() * img.get_height() * img.get_bytesize() if isinstance(img, pygame.Surface) else 0


_TEXT_CACHE = OrderedDict()     # (font, text, colour) -> Surface, least recently drawn first
_TEXT_BYTES = [0]


def render_cached(font, s, color):
    key = (id(font), s, color)
    img = _TEXT_CACHE.get(key)
    if img is not None:
        _TEXT_CACHE.move_to_end(key)
        return img
    img = _TEXT_CACHE[key] = render(font, s, color)
    _TEXT_BYTES[0] += surface_bytes(img)
    while _TEXT_BYTES[0] > TEXT_BUDGET and len(_TEXT_CACHE) > 1:
        _TEXT_BYTES[0] -= surface_bytes(_TEXT_CACHE.popitem(last=False)[1])
    return img


def render(font, s, color):
    """s drawn in font, its characters a fallback font draws (CJK, Hangul, symbols) on the
    font's own baseline and in a box of its own height, so text in any script lines up with
    the rest and takes the room the layout gave the font."""
    runs = _runs(font, s)
    if len(runs) == 1 and runs[0][0] is font:
        return _render_run(font, runs[0][1], color)
    imgs = [(f, _render_run(f, chunk, color)) for f, chunk in runs]
    h = font.get_height()
    out = pygame.Surface((sum(i.get_width() for _, i in imgs), h), pygame.SRCALPHA)
    x = 0
    for f, i in imgs:
        # align baselines
        out.blit(i, (x, font.get_ascent() - f.get_ascent()))
        x += i.get_width()
    return out


FONTS = {}            # the app's Fonts, so text() can draw {TOKEN} glyphs anywhere


def text(surf, font, s, pos, color=None, anchor="topleft", maxw=None):
    s = audit(s)
    mine = False
    if FIT_CHECK["on"] and s and AUDIT_MARK in s:
        mine, s = True, s.replace(AUDIT_MARK, "")
    color = theme.TEXT if color is None else color
    s = s or ""
    if "{" in s and FONTS.get("f") and GLYPH_RE.search(s):
        # prose naming a control: same glyphs as the hint bar, whoever draws it
        f = FONTS["f"]
        w = rich_width(f, font, s) if not maxw else min(maxw, rich_width(f, font, s))
        lh = font.get_height() / theme.K
        x = {"topright": pos[0] - w, "midright": pos[0] - w, "center": pos[0] - w / 2,
             "midtop": pos[0] - w / 2, "midbottom": pos[0] - w / 2}.get(anchor, pos[0])
        top = {"center": pos[1] - lh / 2, "midleft": pos[1] - lh / 2, "midright": pos[1] - lh / 2,
               "bottomleft": pos[1] - lh, "bottomright": pos[1] - lh, "midbottom": pos[1] - lh}.get(anchor, pos[1])
        if mine:
            s = AUDIT_MARK + s
        return rich_text(surf, f, font, s, (x, top), color, maxw=maxw)
    key = (font, s, maxw, theme.K)
    cut = None if FIT_CHECK["on"] else _CUTS.get(key)
    if cut is None:
        cut = drawable(s)
        if maxw is not None and measure(font, cut) > maxw:
            if mine or FIT["mine"]:
                fit_note("cut", cut, font, maxw, measure(font, cut))
            cut = _fit(font, cut, maxw, "…").rstrip() + "…"
        if len(s) <= KEPT_LEN:
            _keep(_CUTS, key, cut)
    s = cut
    img = render_cached(font, s, color)
    r = img.get_rect(**{anchor: (S(pos[0]), S(pos[1]))})
    surf.blit(img, r)
    if FIT_CHECK["on"]:
        _fit_drawn(surf, img, r, s, mine)
    return LR(r)


NUMBER_UNIT = re.compile(r"(?<=\d) (?=[^\s\d,]{1,4}(?:[\s,.;:)/]|$))")    # a number and its unit ("3 min", "4.1 GB")


_NO_START = set("、。,.)」』】〕〉》!?:;ー〜…・ゃゅょっャュョッァィゥェォ") | \
    {chr(0xFF00 + k) for k in (0x01, 0x09, 0x0C, 0x0E, 0x1A, 0x1B, 0x1F)}     # ...and their fullwidth forms: never open a CJK line


_LATIN = re.compile(r"\d[\d.,]*(?: ?[A-Za-z%]{1,4}(?![A-Za-z]))?|[A-Za-z][A-Za-z0-9.'\-]*")   # a number and its unit, a word


def _break_at(s, k):
    """Where to break a CJK run s that fits up to k characters: never inside a Latin word or a
    number and its unit ("RomM", "542.5 MB" in a Japanese sentence), nor before a mark that never
    opens a line (、。), when that leaves at least half the line; k otherwise."""
    j = k
    for m in _LATIN.finditer(s):
        if m.start() >= j:
            break
        if j < m.end():
            j = m.start()
            break
    for _i in range(3):
        if 0 < j < len(s) and s[j] in _NO_START:
            j -= 1
    return j if j >= max(1, k // 2) else k


def join_lines(lines):
    """Wrapped lines put back together: a space between words, none inside a CJK run."""
    out = ""
    for ln in lines:
        out += ("" if not out or (_unspaced(out[-1]) and ln and _unspaced(ln[0])) else " ") + ln
    return out


def wrap(font, s, width, max_lines=None, whole_words=False):
    """s wrapped to width by word; a word wider than the line is split where it stops fitting
    (a CJK run has no spaces, and breaks between characters even with whole_words), or with
    whole_words kept whole and cut with "…" (a name in a narrow box reads better short than
    broken mid-word). max_lines: the last line ends in "…"."""
    s = audit(s)
    if FIT_CHECK["on"] or not s or len(s) > KEPT_LEN:      # (the fit check notes what it cuts, each time)
        return _wrap(font, s, width, max_lines, whole_words)
    key = (font, s, width, max_lines, whole_words, theme.K)
    lines = _WRAPPED.get(key)
    if lines is None:
        lines = _keep(_WRAPPED, key, _wrap(font, s, width, max_lines, whole_words))
    return list(lines)


def _wrap(font, s, width, max_lines, whole_words):
    mine = bool(FIT_CHECK["on"] and s and AUDIT_MARK in s)
    lines = []
    for para in (s or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cur = ""
        for w in NUMBER_UNIT.sub("\x01", drawable(para)).split():   # a number keeps its unit: "599.8 GB"
            w = w.replace("\x01", " ")
            t = (cur + " " + w).strip()
            if measure(font, t) <= width:
                cur = t
                continue
            cjk = any(_unspaced(ch) for ch in w)
            if cur and not cjk:
                lines.append(cur)
            cur = t if cur and cjk else w           # a CJK run fills the line, then breaks between characters
            if whole_words and not cjk:
                if measure(font, cur) > width:
                    if mine:
                        fit_note("cut", s, font, width, measure(font, cur))
                    cur = _fit(font, cur, width, "…", 1).rstrip() + "…"
                continue
            while measure(font, cur) > width and len(_starts(cur)) > 2:   # unbreakable (CJK) run
                k = _break_at(cur, len(_fit(font, cur, width, "", 1)))
                lines.append(cur[:k].rstrip())
                cur = cur[k:].lstrip()
        lines.append(cur)
    # drop blank paragraph gaps beyond one
    lines = [l for i, l in enumerate(lines) if l or (i and lines[i - 1])]
    while lines and not lines[-1]:
        lines.pop()
    if max_lines and len(lines) > max_lines:
        if mine:
            fit_note("cut", s, font, width, None)
            FIT["notes"][-1]["lines"] = (max_lines, len(lines))
        lines = lines[:max_lines]
        lines[-1] = _fit(font, lines[-1], width, "…").rstrip() + "…"
    return lines


def glyph_ink(col):
    """(fill, ink) of a pad glyph of colour col: its letter in whichever of TEXT and BG reads better
    on it. On a light theme a quiet button (LB, View: DIM) is a light key with dark letters, never
    a heavy dark blob."""
    if col == theme.DIM and theme.light_theme():
        return mix(theme.BG2, theme.TEXT, 0.14), theme.TEXT
    return col, theme.ink_on(col)


def glyph_width(fonts, token):
    kind, lab, _col = pad_face(token)
    if kind == "dpad":
        return 22
    if kind == "arrows":
        return 40
    return 22 if kind in ("letter", "shape") else int(measure(fonts.btn, lab)) + 14


def button_glyph(surf, fonts, label, x, y):
    """Pad-button glyph in the active controller style; returns its width.
    The only place controls are drawn: hints, prose and menus all come here."""
    kind, lab, col = pad_face(label)
    cx, cy = x + 11, y + 11
    if kind == "dpad":                  # a D-pad, its left/right arms lit
        rrect(surf, theme.LINE, (cx - 3.5, cy - 10, 7, 20), 2)
        rrect(surf, theme.LINE, (cx - 11, cy - 3.5, 22, 7), 2)
        rrect(surf, theme.TEXT, (cx - 11, cy - 3.5, 7, 7), 2)
        rrect(surf, theme.TEXT, (cx + 4, cy - 3.5, 7, 7), 2)
        return 22
    if kind == "arrows":                # ← → keys
        fill, ink = glyph_ink(col)
        rrect(surf, fill, (x, y + 1, 40, 20), 10)
        polyline(surf, ink, [(x + 15, y + 6), (x + 9, y + 11), (x + 15, y + 16)], 2)
        polyline(surf, ink, [(x + 25, y + 6), (x + 31, y + 11), (x + 25, y + 16)], 2)
        return 40
    if kind == "letter":
        fill, ink = glyph_ink(col)
        circle(surf, fill, (cx, cy), 11)
        text(surf, fonts.btn, lab, (cx, cy), ink, "center")
        return 22
    if kind == "shape":                 # PlayStation symbols, drawn (no font has them all)
        circle(surf, theme.BG2, (cx, cy), 11)
        circle(surf, col, (cx, cy), 11, 2)
        if lab == "cross":
            hline(surf, col, (cx - 4, cy - 4), (cx + 4, cy + 4), 2)
            hline(surf, col, (cx - 4, cy + 4), (cx + 4, cy - 4), 2)
        elif lab == "circle":
            circle(surf, col, (cx, cy), 5, 2)
        elif lab == "square":
            rrect(surf, col, (cx - 4.5, cy - 4.5, 9, 9), 1, 2)
        else:
            polyline(surf, col, [(cx, cy - 5), (cx + 5, cy + 4), (cx - 5, cy + 4), (cx, cy - 5)], 2)
        return 22
    w = int(measure(fonts.btn, lab)) + 14
    fill, ink = glyph_ink(col)
    rrect(surf, fill, (x, y, w, 22), 11)
    text(surf, fonts.btn, lab, (x + w // 2, y + 11), ink, "center")
    return w


def as_rgba(img):
    """Covers can be palette / 8-bit images (GIF-ish PNGs); smoothscale only
    takes 24/32-bit surfaces, so normalise once at load."""
    if img.get_bitsize() in (24, 32):
        return img
    out = pygame.Surface(img.get_size(), pygame.SRCALPHA, 32)
    out.blit(img, (0, 0))
    return out


def solid(img):
    """img as it's drawn fastest, for one that's drawn every frame: four bytes a pixel and, when it's
    opaque all over, no alpha (three to four times quicker on a canvas drawn on the CPU)."""
    if img.get_colorkey() is not None:
        return img                          # (one colour of it is see-through)
    if img.get_flags() & pygame.SRCALPHA:
        w, h = img.get_size()
        if pygame.mask.from_surface(img, 254).count() < w * h:
            return img                      # (see-through somewhere)
    elif img.get_bitsize() == 32:
        return img
    out = pygame.Surface(img.get_size(), 0, 32)
    out.blit(img, (0, 0))
    return out


COVER_BOX = (192, 256)          # the game panel's cover (logical): the largest any screen draws


def cover_fit(img):
    """A decoded cover scaled once to the game panel's cover box, the largest
    any screen draws it (Home's smaller shelf crops from it). RomM's large
    covers are often 1000-4000 px: kept whole they cost ~10x the RAM, and a
    smaller one needed a second, enlarged copy for the panel."""
    iw, ih = img.get_size()
    pw, ph = SR(pygame.Rect((0, 0), COVER_BOX)).size
    f = min(pw / iw, ph / ih)
    size = (max(1, int(iw * f)), max(1, int(ih * f)))
    return img if size == (iw, ih) else smooth_scale(img, size)


SHOT_BOX = (400, 225)           # a screenshot's largest drawn size (logical): the game page crops from it


def shot_fit(img):
    """A decoded screenshot scaled down once to cover SHOT_BOX (never enlarged): a 1080p shot
    kept whole is ~8 MB."""
    iw, ih = img.get_size()
    pw, ph = SR(pygame.Rect((0, 0), SHOT_BOX)).size
    f = min(1.0, max(pw / iw, ph / ih))
    size = (max(1, int(iw * f + 0.5)), max(1, int(ih * f + 0.5)))
    return img if size == (iw, ih) else smooth_scale(img, size)


def smooth_scale(img, size):
    try:
        return pygame.transform.smoothscale(img, size)
    except ValueError:                    # any other odd format: plain scale, never crash
        return pygame.transform.scale(img, size)


def rom_name(rom):
    """The rom's name, plus what tells it from RomM's other versions of it
    (rommlib.version_label), and its disc number when RomM gives every disc
    of a game the same name ("Lorem Odyssey" ×3). The words themselves: what a search
    matches, a list is sorted or jumped by, a log says. To draw it: rom_title()."""
    name = rommlib.game_title(rom)
    d = rommlib.disc_info(rom.get("fs_name_no_ext") or "")
    if d and not rommlib.disc_info(name):
        return _("%(game)s (Disc %(disc)d)") % {"game": name, "disc": d[1]}
    return name


def rom_title(rom):
    """rom_name() as it's drawn (text(), marquee(), a toast, a dialog's title): RomM's words, so a
    "{A}" in a name is not the A button (literal(), whose mark is only for the drawing: never
    compared, searched, sorted or written anywhere)."""
    return literal(rom_name(rom))


GLYPH_RE = re.compile(r"\{(%s)\}" % "|".join(re.escape(t) for t in TOKENS))


def rich_width(fonts, font, s):
    """Width of a line with {TOKEN} glyphs, as rich_text draws it."""
    parts = GLYPH_RE.split(s)
    w = 0
    for i, part in enumerate(parts):
        if i % 2:
            w += glyph_width(fonts, part) + 7
        else:
            if i > 0:
                part = part.lstrip()
            if i + 1 < len(parts):
                part = part.rstrip()
            if part:
                w += measure(font, part) + (7 if i + 1 < len(parts) else 0)
    return w


def rich_lines(fonts, font, s, width, max_lines=0):
    """Word-wrap prose that may hold {TOKEN} glyphs (a glyph never splits)."""
    out = []
    for para in s.split("\n"):
        cur = ""
        for word in re.split(r"(\{[^}]+\} ?|\s+)", para):
            if not word or word.isspace():
                if cur and not cur.endswith(" "):
                    cur += " "
                continue
            trial = cur + word
            if cur and rich_width(fonts, font, trial.rstrip()) > width:
                out.append(cur.rstrip())
                cur = word
            else:
                cur = trial
        out.append(cur.rstrip())
    if max_lines and len(out) > max_lines:
        out = out[:max_lines]
        while out[-1] and rich_width(fonts, font, out[-1] + "…") > width:
            out[-1] = _drop_last(out[-1])
        out[-1] = out[-1].rstrip() + "…"
    return out


def rich_text(surf, fonts, font, s, pos, color=None, anchor="topleft", maxw=None):
    """Text with inline pad glyphs: "Press {START} to see all results" draws
    the same glyph the hint bar uses, in the active controller style, so
    prose and hints always match. Supports topleft/midleft anchors; maxw
    shortens the text (never a glyph) with "…"."""
    s = audit(s)
    mine = bool(FIT_CHECK["on"] and s and AUDIT_MARK in s)
    if mine:
        s = s.replace(AUDIT_MARK, "")
    color = theme.TEXT if color is None else color
    if maxw and rich_width(fonts, font, s) > maxw:
        if mine or FIT["mine"]:
            fit_note("cut", s, font, maxw, rich_width(fonts, font, s))
        s = rich_lines(fonts, font, s, maxw, 1)[0]
    was, FIT["mine"] = FIT["mine"], FIT["mine"] or mine
    try:
        return _rich_text(surf, fonts, font, s, pos, color, anchor)
    finally:
        FIT["mine"] = was


def _rich_text(surf, fonts, font, s, pos, color, anchor):
    parts = GLYPH_RE.split(s)            # text, token, text, token, ...
    lh = font.get_height() / theme.K
    x, y = pos
    top = y - lh / 2 if anchor == "midleft" else y
    cy = top + lh / 2
    for i, part in enumerate(parts):
        if i % 2:
            x += button_glyph(surf, fonts, part, x, cy - 11) + 7
        else:
            if i > 0:
                part = part.lstrip()      # the glyph's own gap replaces the space
            if i + 1 < len(parts):
                part = part.rstrip()
            if part:
                r = text(surf, font, part, (x, cy), color, "midleft")
                x = r.right + (7 if i + 1 < len(parts) else 0)
    return pygame.Rect(pos[0], top, x - pos[0], lh)


def card(surf, rect, on=False, radius=12, bg=None):
    """A row or tile's box: focused, the focus box; else a plain fill (default PANEL)."""
    if on:
        focus_box(surf, rect, radius)
    else:
        rrect(surf, theme.PANEL if bg is None else bg, rect, radius)


def play_mark(surf, color, center, paused=False, size=10):
    """A small play triangle, or two pause bars, centred on center: what the player is doing."""
    cx, cy = center
    h = size / 2
    if paused:
        w = size * 0.32
        for x in (cx - h, cx + h - w):
            rect_px(surf, color, (S(x), S(cy - h), max(1, S(w)), max(1, S(size))))
    else:
        polygon(surf, color, [(S(cx - h * 0.8), S(cy - h)), (S(cx + h), S(cy)), (S(cx - h * 0.8), S(cy + h))])


def chevron(surf, color, center, side, span=12, depth=6, width=2):
    """A chevron pointing to side ("left", "right", "up", "down"): a choice's ‹ ›, "more above"."""
    cx, cy = center
    d = 1 if side in ("right", "down") else -1
    s, k = span / 2, depth / 2
    if side in ("left", "right"):
        pts = [(cx - k * d, cy - s), (cx + k * d, cy), (cx - k * d, cy + s)]
    else:
        pts = [(cx - s, cy - k * d), (cx, cy + k * d), (cx + s, cy - k * d)]
    polyline(surf, color, pts, width)


def scrollbar(surf, rect, shown, pos, color=None, min_h=24, radius=2):
    """Where a list is: a LINE track (rect, logical) with a thumb `shown` (0..1) of it tall at
    `pos` (0 top .. 1 bottom), in color (default a quiet grey: ACCENT is the focus's alone, and a
    violet bar beside a list read as a stray mark). Draw it only when the list overflows."""
    track = pygame.Rect(rect)
    rrect(surf, theme.LINE, track, radius)
    th = min(track.height, max(min_h, int(track.height * min(1.0, shown))))
    y = track.top + int((track.height - th) * max(0.0, min(1.0, pos)))
    rrect(surf, mix(theme.LINE, theme.DIM, 0.55) if color is None else color, (track.left, y, track.width, th), radius)


def progress_bar(surf, rect, frac, color=None):
    """A rounded bar on a LINE track, frac (0..1) of it filled in color (default ACCENT)."""
    meter(surf, rect, [(frac, theme.ACCENT if color is None else color)])


def _stripes(surf, prect, color, step=9):
    old = surf.get_clip()
    surf.set_clip(prect.clip(old) if old else prect)
    for x in range(prect.left - prect.height, prect.right, max(2, S(step))):
        pygame.draw.line(surf, color, (x, prect.bottom), (x + prect.height, prect.top), max(1, S(2)))
    surf.set_clip(old)


def hatch(surf, rect, color, step=9):
    """Diagonal stripes over rect (logical): space that's set aside, not used."""
    r = SR(rect)
    shape(surf, ("hatch", tuple(color), step), r, lambda s, dx, dy: _stripes(s, r.move(dx, dy), color, step))


_MASKS = OrderedDict()      # physical size -> the rounded-bar alpha mask meter() clips to
_BARS = OrderedDict()       # how a meter looks -> its Surface: drawn again only when a segment's pixels change


def _bar(size, track, reserved, segs, open_end):
    """meter()'s bar: segs = [(x, width, colour)], the last `reserved` px striped, clipped to its rounded ends."""
    w, h = size
    bar = pygame.Surface(size, pygame.SRCALPHA)
    bar.fill(track)
    if reserved:
        _stripes(bar, pygame.Rect(w - reserved, 0, reserved, h), theme.LINE)
    for k, (x, sw, col) in enumerate(segs):
        cap = h // 2 if k == len(segs) - 1 and not open_end else -1
        pygame.draw.rect(bar, col, (x, 0, sw, h), border_top_right_radius=cap, border_bottom_right_radius=cap)
    mask = _MASKS.get(size)
    if mask is None:
        mask = _MASKS[size] = pygame.Surface(size, pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=h // 2)
        if len(_MASKS) > 32:
            _MASKS.popitem(last=False)
    bar.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return bar


def meter(surf, rect, parts, track=None, least=None, reserve=0.0):
    """A bar of segments, left to right: parts = [(fraction of the whole, colour)], on a track
    (default LINE), the whole clipped to one rounded bar; the last segment's end is rounded.
    least: the narrowest a segment shows (logical, default the bar's height). reserve: the last
    fraction of the track striped in LINE (space downloads never use). Progress, Backlog's
    "fits now / waits", the drive's space by kind."""
    pr = SR(rect)
    w, h = pr.size
    if w <= 0 or h <= 0:
        return
    track = theme.LINE if track is None else track
    kw = int(w * min(1.0, reserve)) if reserve > 0 else 0
    least = h if least is None else S(least)
    segs, cx = [], 0
    for frac, col in parts:
        if frac > 0 and cx < w:
            sw = min(w - cx, max(least, int(round(w * min(1.0, frac)))))
            segs.append((cx, sw, tuple(col)))
            cx += sw
    # (the last one's end is rounded, unless one after it found no room)
    open_end = len(segs) < sum(1 for frac, _ in parts if frac > 0)
    key = (pr.size, tuple(track), tuple(theme.LINE), kw, tuple(segs), open_end, S(9))
    bar = _BARS.get(key)
    if bar is None:
        bar = _BARS[key] = _bar(pr.size, track, kw, segs, open_end)
        if len(_BARS) > 32:
            _BARS.popitem(last=False)
    else:
        _BARS.move_to_end(key)
    surf.blit(bar, pr.topleft)


def state_stripe(surf, rect, color):
    """A row's state as a 4 px colour bar down its left edge, inset from its rounded corners."""
    x, y, w, h = rect
    inset = min(12, h // 4)
    rrect(surf, color, (x, y + inset, 4, h - 2 * inset), 2)


# ------------------------------------------------------------------ text that scrolls in its box
#
# Text longer than the box it's drawn in is never cut: scroll_text() moves a block of prose up
# by itself (a pause at the top, a calm glide, a pause at the end, back to the top) and marquee()
# slides the focused row's one-line label sideways. Both run on the app's frame clock (NOW,
# which App.run sets to app.t every frame), start over when their text or key changes, and
# don't move at all when the text fits.

NOW = 0.0                   # the app's frame clock, seconds (App.run: draw.NOW = app.t)
SCROLL_WAIT = 2.0           # seconds still at the top, and again at the end, before moving on
SCROLL_SPEED = 18           # logical px a second up: a calm reading pace (~ a line every 1.4 s)
MARQUEE_WAIT = 1.5
MARQUEE_SPEED = 40          # logical px a second sideways

_SCROLLS = {}               # slot -> [signature, start time, last drawn]
_WRAPS = OrderedDict()      # (font, text, width) -> wrapped lines
_FADES = OrderedDict()      # (colour, w, h, side) -> a small alpha gradient Surface


def scroll_offset(elapsed, overflow, speed=SCROLL_SPEED, wait=SCROLL_WAIT):
    """How far (logical px) text `overflow` px longer than its box has moved after `elapsed`
    seconds: still for `wait`, then `speed` px/s to the end, still for `wait`, then back to
    0 and round again. 0 when it fits."""
    if overflow <= 0 or elapsed <= 0:
        return 0.0
    run = overflow / float(speed)
    t = elapsed % (wait + run + wait)
    if t < wait:
        return 0.0
    return min(float(overflow), (t - wait) * speed)


MOTION = [math.inf]         # seconds till what this frame drew moves by itself (inf: it doesn't)


def moving(after=0.0):
    """What's being drawn moves by itself, `after` seconds from now: the main loop (App.Rest) slows
    down on a screen that doesn't. For whatever is animated: a number or a bar that follows a
    download needs none of it, it's drawn several times a second all the same."""
    if after < MOTION[0]:
        MOTION[0] = max(0.0, after)


def scrolled(elapsed, overflow, speed=SCROLL_SPEED, wait=SCROLL_WAIT):
    """scroll_offset() for what's drawn now: it says when it moves on (moving)."""
    if overflow > 0:
        run = overflow / float(speed)
        t = elapsed % (wait + run + wait)
        # under way: two frames for each pixel it moves by (on a small screen that's far from every frame)
        moving(wait - t if t < wait else 0.5 / (speed * theme.K) if t < wait + run else wait + run + wait - t)
    return scroll_offset(elapsed, overflow, speed, wait)


def scroll_elapsed(slot, sig, t=None):
    """Seconds since what `slot` shows last changed (its signature) or came back on screen.
    A slot not drawn for half a second starts over: a dialog opened again starts at the top."""
    now = NOW if t is None else t
    st = _SCROLLS.get(slot)
    if st is None or st[0] != sig or now - st[2] > 0.5 or now < st[1]:
        st = _SCROLLS[slot] = [sig, now, now]
        if len(_SCROLLS) > 64:                  # forget slots that went off screen
            for k in [k for k, v in _SCROLLS.items() if now - v[2] > 1.0 and k != slot]:
                del _SCROLLS[k]
    st[2] = now
    return now - st[1]


def wrapped(font, s, width):
    """Lines of s wrapped to width, {TOKEN} glyphs kept whole; cached per (font, text, width)."""
    s = audit(s)
    key = (id(font), s, width)
    lines = _WRAPS.get(key)
    if lines is None:
        if FONTS.get("f") and "{" in s and GLYPH_RE.search(s):
            lines = rich_lines(FONTS["f"], font, s, width)
        else:
            lines = wrap(font, s, width)
        _WRAPS[key] = lines
        if len(_WRAPS) > 256:
            _WRAPS.popitem(last=False)
    else:
        _WRAPS.move_to_end(key)
    return lines


def _fade(surf, color, prect, side):
    """Fade the text at one edge of prect (physical) into color: "top", "bottom", "left", "right"."""
    if prect.width <= 0 or prect.height <= 0:
        return
    key = (tuple(color), prect.width, prect.height, side)
    img = _FADES.get(key)
    if img is None:
        img = pygame.Surface(prect.size, pygame.SRCALPHA)
        n = prect.height if side in ("top", "bottom") else prect.width
        for i in range(n):
            a = int(255 * (1 - (i + 0.5) / n) ** 1.5)       # solid at the edge, clear inwards
            j = i if side in ("top", "left") else n - 1 - i
            if side in ("top", "bottom"):
                img.fill(tuple(color) + (a,), (0, j, prect.width, 1))
            else:
                img.fill(tuple(color) + (a,), (j, 0, 1, prect.height))
        _FADES[key] = img
        if len(_FADES) > 24:
            _FADES.popitem(last=False)
    surf.blit(img, prect)


def _clip_to(surf, prect):
    old = surf.get_clip()
    surf.set_clip(prect.clip(old))
    return old


SCROLL_BAR = 10             # logical px a scrolling box keeps free on its right for its position bar


def scroll_box(surf, rect, total, paint, sig, slot=None, bg=None, t=None, edge=16, clean=False):
    """The scroller for any content: paint(top) draws `total` logical px of it from y=top, clipped
    to rect (logical). Taller than rect, it scrolls up by itself (scroll_offset) with its edges
    fading into bg (default PANEL) and a thin position bar in the rightmost SCROLL_BAR px (leave
    them free); otherwise it stays still. sig: what, when it changes, starts the scroll over.
    slot: which scroller this is (default: the rect); edge: how deep the fades are (logical px);
    clean: the content's rest positions are clean cuts (whole lines), so the edges fade only
    while it moves. Returns the rect the content took up."""
    bg = theme.PANEL if bg is None else bg
    rect = pygame.Rect(rect)
    over = max(0.0, total - rect.height)
    off = scrolled(scroll_elapsed(slot or ("v",) + tuple(rect), sig, t), over) if over > 0.5 else 0.0
    prect = SR(rect)
    old = _clip_to(surf, prect)
    paint(rect.top - off)
    if over > 0.5:
        fh = max(2, S(min(edge, rect.height / 4)))
        moving = 0.5 < off < over - 0.5
        if off > 0.5 and (moving or not clean):
            _fade(surf, bg, pygame.Rect(prect.left, prect.top, prect.width, fh), "top")
        if off < over - 0.5 and (moving or not clean):
            _fade(surf, bg, pygame.Rect(prect.left, prect.bottom - fh, prect.width, fh), "bottom")
        scrollbar(surf, (rect.right - 3, rect.top + 2, 3, rect.height - 4), rect.height / total, off / over,
                  theme.FAINT, 12, 1)
    surf.set_clip(old)
    return pygame.Rect(rect.left, rect.top, rect.width, int(min(total, rect.height) + 0.999))


def prose_pitch(font, line_h=None):
    """The line step scroll_text uses: line_h (a Default-size pitch, grown with the text size) or
    the font's height and 4, never closer than leading(font)."""
    if line_h:
        return leading(font, line_h)
    return max(leading(font), font.get_height() / theme.K + 4)


def scroll_text(surf, font, s, rect, color=None, key=None, line_h=None, bg=None, slot=None, t=None):
    """Prose wrapped into rect (logical), never drawn outside it: scroll_box's scroller, so when
    it's taller than rect it scrolls up by itself; when it fits it stays still.
    s: a string (\\n splits paragraphs; {TOKEN} glyphs work) or a list of paragraphs.
    key: anything else that should start the scroll over when it changes (the selection).
    bg: the colour behind it (default PANEL). slot: which scroller this is (default: the rect).
    Returns the rect the text took up (its height is the text's, at most rect's; one that
    scrolls shows whole lines at rest, so its height is a whole number of lines); scroll_fits()
    tells beforehand whether it will move."""
    s = audit(s)
    color = theme.TEXT if color is None else color
    rect = pygame.Rect(rect)
    s = "\n".join(s) if isinstance(s, (list, tuple)) else (s or "")
    lh = prose_pitch(font, line_h)
    lines = wrapped(font, s, rect.width)
    if len(lines) * lh - rect.height > 0.5:            # room for the position bar
        lines = wrapped(font, s, rect.width - SCROLL_BAR)
        rect.height = max(1, int(rect.height // lh)) * lh      # whole lines at rest, never a cut one
    top_clip = SR(rect)

    def paint(top):
        py0 = S(top)
        for i, ln in enumerate(lines):
            py = py0 + S(i * lh)
            if py + S(lh) < top_clip.top or py > top_clip.bottom:
                continue
            y = py / theme.K
            if FONTS.get("f") and "{" in ln and GLYPH_RE.search(ln):
                rich_text(surf, FONTS["f"], font, ln, (rect.left, y), color)
            else:
                text(surf, font, ln, (rect.left, y), color)
    return scroll_box(surf, rect, len(lines) * lh, paint, (s, key, rect.width), slot, bg, t, lh * 0.7, clean=True)


def doc_layout(fonts, lines, width):
    """Rows for release-note style lines [(kind, text)] (kind "h" heading, "li" bullet, "p"
    paragraph) wrapped to width: [(font, colour, x offset, text, y)], and the total height."""
    rows, y, prev = [], 0.0, None
    for kind, s in lines:
        if kind == "h":
            y += 14 if prev is not None else 0
            font, col, indent = fonts.h3, theme.TEXT, 0
        else:
            font, col, indent = fonts.body, theme.DIM, (22 if kind == "li" else 0)
            y += 6 if prev == "p" and kind == "p" else 0
        lh = font.get_height() / theme.K + 4
        for k, ln in enumerate(wrapped(font, s, int(width - indent)) or [""]):
            if kind == "li" and k == 0:
                rows.append((font, theme.FAINT, 6, "•", y))
            rows.append((font, col, indent, ln, y))
            y += lh
        prev = kind
    return rows, y


def scroll_doc(surf, fonts, lines, rect, key=None, bg=None, slot=None, t=None):
    """scroll_text for a document: [(kind, text)] lines with headings (h), bullets (li) and
    paragraphs (p), e.g. update.release_note_lines(). Scrolls by itself when taller than rect
    (scroll_nudge moves it). Returns the rect it took up."""
    rect = pygame.Rect(rect)
    rows, total = doc_layout(fonts, lines, rect.width)
    if total - rect.height > 0.5:
        rows, total = doc_layout(fonts, lines, rect.width - SCROLL_BAR)
    clip = SR(rect)

    def paint(top):
        for font, col, dx, s, y in rows:
            py = S(top + y)
            if py + font.get_height() < clip.top or py > clip.bottom:
                continue
            text(surf, font, s, (rect.left + dx, top + y), col)
    return scroll_box(surf, rect, total, paint, (tuple(lines), key, rect.width), slot, bg, t)


def scroll_nudge(slot, seconds):
    """Move a scroller (scroll_text, scroll_doc, scroll_box by its slot) as if `seconds` more
    (or, negative, fewer) had passed: up/down on a long text. No-op for a slot not drawn yet."""
    st = _SCROLLS.get(slot)
    if st is None:
        return
    el = st[2] - st[1]
    if seconds > 0 and el < SCROLL_WAIT:          # past the pause at the top at once
        el = SCROLL_WAIT
    st[1] = st[2] - max(0.0, el + seconds)


def scroll_fits(font, s, width, height, line_h=None):
    """Whether scroll_text would draw s still (it fits width x height)."""
    s = "\n".join(s) if isinstance(s, (list, tuple)) else (s or "")
    lh = prose_pitch(font, line_h)
    return len(wrapped(font, s, width)) * lh <= height + 0.5


def marquee(surf, font, s, pos, color=None, maxw=None, focused=True, anchor="topleft", key=None,
            bg=None, slot=None, t=None):
    """A one-line label in maxw: unfocused (or fitting) it's text() with its "…"; focused and too
    long it slides left after MARQUEE_WAIT to show its end, waits, and comes back, its cut edges
    fading into bg (default PANEL_HI, the focused row). topleft or midleft anchors."""
    s = audit(s)
    s = s or ""
    rich = bool(FONTS.get("f") and "{" in s and GLYPH_RE.search(s))
    w = rich_width(FONTS["f"], font, s) if rich else measure(font, s) if maxw else 0
    if not focused or not maxw or w <= maxw:
        if not FIT_CHECK["on"]:
            return text(surf, font, s, pos, color, anchor, maxw=maxw)
        FIT["slides"] = bool(maxw and w > maxw)          # (the fit check: cut now, slides when focused)
        try:
            return text(surf, font, s, pos, color, anchor, maxw=maxw)
        finally:
            FIT["slides"] = False
    bg = theme.PANEL_HI if bg is None else bg
    lh = font.get_height() / theme.K
    top = pos[1] - lh / 2 if anchor == "midleft" else pos[1]
    box = pygame.Rect(int(pos[0]), int(top), int(maxw), int(lh + 1.999))
    over = w - maxw
    off = scrolled(scroll_elapsed(slot or ("h", box.left, box.top, box.width), (s, key), t),
                   over, MARQUEE_SPEED, MARQUEE_WAIT)
    prect = SR(box)
    old = _clip_to(surf, prect)
    text(surf, font, s, (pos[0] - off, pos[1]), color, anchor)
    fw = max(2, S(14))
    if off > 0.5:
        _fade(surf, bg, pygame.Rect(prect.left, prect.top, fw, prect.height), "left")
    if off < over - 0.5:
        _fade(surf, bg, pygame.Rect(prect.right - fw, prect.top, fw, prect.height), "right")
    surf.set_clip(old)
    return box
