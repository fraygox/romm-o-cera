"""Covers and screenshots: the shared scaled-cover cache, a cover tile (focus ring, on-box tick, "+N" badge,
placeholder), a horizontal shelf of tiles, and 2x2 mosaics for collections.

Scaled copies live in app.scaled_covers ({rom id: [the cover, {variant: Surface}]}), so a
cover leaving memory (App.trim_covers / forget_covers) takes its copies with it; together
they stay under SCALED_SHARE of draw.COVER_BUDGET."""
import time

import pygame
from rbui import draw, theme
from rbui.theme import mix, SR, T
from rbui.draw import (card, circle, installed_mark, marquee, measure, rrect, scroll_text, smooth_scale, solid, surface_bytes, text,
                       wrap)

SCALED_SHARE = 0.5          # scaled copies may take this much of draw.COVER_BUDGET


def cover_variant(app, rom, key, make):
    """app.cover(rom) made into a variant by make(cover) -> Surface, cached under key until the
    cover changes or leaves memory. None while the cover loads (or there is none)."""
    return art_variant(app, rom["id"], app.cover(rom), key, make)


SIZE_LATELY = 2.0           # seconds a tile's size counts as on screen (premade)


def _group(rid):
    """What kind of image a key of app.art's store is: "rom" (a cover), "shot", "coll"..."""
    return rid[0] if isinstance(rid, tuple) else "rom"


def premade(app, rid, img):
    """{key: copy} of an image that just came in, in the sizes its kind was drawn at lately: made on the
    loader's thread, so a page of covers isn't scaled between two frames."""
    now = time.monotonic()
    try:
        return {key: solid(make(img)) for (kind, key), (make, at) in list(app.tile_sizes.items())
                if kind == _group(rid) and now - at < SIZE_LATELY}
    except (pygame.error, MemoryError):     # (no memory for them: the cover itself is fine)
        return {}


QUICK = 0.008               # seconds a big copy may take between two frames
COPY_RETRY = 15             # seconds before one that couldn't be made (no memory) is tried again


def _timed(app, make, img, kind):
    """make(img), as it's drawn fastest, noting how long a big copy of its kind takes on this box (a
    blurred cover is far quicker than a screenshot)."""
    t = time.perf_counter()
    out = solid(make(img))
    took, was = time.perf_counter() - t, app.copy_took.get(kind)
    app.copy_took[kind] = took if was is None else was * 0.6 + took * 0.4
    return out


def _made_later(app, rid, img, key, make, ent):
    """Have a big copy made in the background, on a thread of its own (the covers' may all be waiting
    for a server that doesn't answer)."""
    want, colours = ("copy", rid, key), (tuple(theme.BG), theme.K)
    app.painter.drawn(want)
    if want in app.copies_due or time.monotonic() < app.copies_failed.get(want, 0):
        return

    def over():
        app.copies_due.discard(want)

    def done(out):
        over()
        app.copies_failed.pop(want, None)
        if app.scaled_covers.get(rid) is ent and colours == (tuple(theme.BG), theme.K):
            ent[1][key] = out               # (else its cover went, or the theme changed: asked for again when drawn)
            trim_copies(app, rid)

    def failed():
        over()
        if len(app.copies_failed) > 200:
            app.copies_failed.clear()
        app.copies_failed[want] = time.monotonic() + COPY_RETRY
    app.copies_due.add(want)
    app.painter.want(want, lambda: _timed(app, make, img, key[0]), done, failed, over, lambda: want in app.copies_due)


def art_variant(app, rid, img, key, make, later=False):
    """cover_variant for any image of app.art's store (img: what it returned for rid, None while
    it loads): the copies stay under rid, so they leave memory with it. later: one as large as a
    hero takes tens of milliseconds on a small box, so there it's made in the background; till it's in,
    the game's picture shown before it (its last screenshot), or None. One its kind takes less than
    QUICK for is made at once."""
    if not img:
        return None
    ent = app.scaled_covers.pop(rid, None)        # re-inserted last: the most recently drawn
    if not ent or ent[0] is not img:
        ent = [img, {}]
    app.scaled_covers[rid] = ent
    out, game = ent[1].get(key), rid[1] if _group(rid) == "shot" else rid
    if not later:
        app.tile_sizes[(_group(rid), key)] = make, time.monotonic()
    if out is None:
        if later and app.live and app.copy_took.get(key[0], 1.0) > QUICK:
            _made_later(app, rid, img, key, make, ent)
            was = app.art_shown
            return was[2] if was and was[:2] == (game, key) else None
        out = _timed(app, make, img, key[0]) if later else make(img)
        out = ent[1][key] = out if later or out is img else solid(out)
        trim_copies(app, rid)
    if later:
        app.art_shown = (game, key, out)
    return out


def trim_copies(app, keep):
    """The copies drawn longest ago out of memory, past their share of the covers' budget; never one on screen."""
    def size(ent):
        return sum(surface_bytes(s) for s in ent[1].values() if s is not ent[0])
    total = sum(size(e) for e in app.scaled_covers.values())
    for rid in list(app.scaled_covers):
        if total <= draw.COVER_BUDGET * SCALED_SHARE:
            break
        if rid != keep and not app.on_screen(rid):
            total -= size(app.scaled_covers.pop(rid))


def crop_to(img, size, upper=False):
    """img scaled to cover size (physical px) whole, the overflow cropped evenly; upper: of the
    height cut, a fifth off the top and the rest off the foot (a wide hero: heads and titles,
    not only feet)."""
    iw, ih = img.get_size()
    f = max(size[0] / iw, size[1] / ih)
    scaled = smooth_scale(img, (max(1, int(iw * f + 0.5)), max(1, int(ih * f + 0.5))))
    crop = pygame.Rect((0, 0), size)
    crop.center = scaled.get_rect().center
    if upper:
        crop.top = int((scaled.get_height() - size[1]) * 0.2)
    return scaled.subsurface(crop.clip(scaled.get_rect())).copy()


def fit_in(img, size):
    """img scaled to fit inside size (physical px), never cropped; itself when it already does. (pygame
    refuses to blit a Surface another thread is scaling: an image drawn by itself like that is never one
    that also has a copy made `later`.)"""
    iw, ih = img.get_size()
    f = min(size[0] / iw, size[1] / ih)
    out = (max(1, int(iw * f)), max(1, int(ih * f)))
    return img if abs(out[0] - iw) <= 1 and abs(out[1] - ih) <= 1 else smooth_scale(img, out)


def cover(c, app, rom, rect, fit=False, radius=8, label=True):
    """rom's cover in rect (logical): filling it, cropped (default), or with fit the whole cover,
    top-centred. While it loads (or when there's none) a quiet box with the game's name.
    Returns the rect the art took up (logical)."""
    rect = pygame.Rect(rect)
    pr = SR(rect)
    img = cover_variant(app, rom, ("fit" if fit else "crop", pr.size),
                        lambda im: (fit_in if fit else crop_to)(im, pr.size))
    if img:
        r = img.get_rect(midtop=pr.midtop)
        c.blit(img, r)
        return pygame.Rect(rect.left + (rect.width - round(r.width / theme.K)) // 2, rect.top,
                           round(r.width / theme.K), round(r.height / theme.K))
    placeholder(c, app.fonts, (rom.get("name") or "") if label else "", rect, radius)
    return rect


def shot(c, app, rom, i, rect, radius=8):
    """rom's i-th screenshot filling rect (logical), cropped evenly; a quiet box while it loads
    (or when RomM has none). True when the shot was drawn."""
    rect = pygame.Rect(rect)
    pr = SR(rect)
    key = ("shot", rom["id"], i)
    img = art_variant(app, key, app.screenshot(rom, i), ("crop", pr.size), lambda im: crop_to(im, pr.size))
    if img:
        c.blit(img, pr.topleft)
        return True
    placeholder(c, app.fonts, "", rect, radius)
    return False


def placeholder(c, f, name, rect, radius=8):
    """A recessed box with the name in it, as far as it fits by whole words (none on a thumbnail)."""
    rrect(c, theme.BG2, rect, radius)
    if not name or rect.width < 60:
        return
    step = T(17)                # the line step grows with the text
    lines = wrap(f.tiny, name, rect.width - 12, max(1, (rect.height - 12) // step), whole_words=True)
    for j, ln in enumerate(lines):
        text(c, f.tiny, ln, (rect.left + 6, rect.top + 8 + j * step), theme.FAINT)


RING_W, RING_GAP = 4, 1     # the focus ring's width, and the BG line between it and the art


def focus_ring(c, rect, radius=8):
    """The focus outline around art (covers, mosaics, screenshots): a RING_W ring in the focus
    colour just outside rect, with a RING_GAP line of BG between it and the art, so it stays
    seen on busy or violet art. It reaches RING_W + RING_GAP past rect each way."""
    r = pygame.Rect(rect)
    g = RING_GAP
    rrect(c, theme.BG, r.inflate(2 * g, 2 * g), radius + g, g)
    rrect(c, theme.ACCENT, r.inflate(2 * (g + RING_W), 2 * (g + RING_W)), radius + g + RING_W, RING_W)


def plus_badge(c, f, n, rect, corner="top"):
    """"+N" (more beyond the edge) on rect's top-right corner, inside it (corner "bottom":
    the bottom-right one, clear of a card's name)."""
    s = "+%d" % n
    w = int(measure(f.tiny, s)) + 14
    rr = pygame.Rect(rect.right - w - 4, rect.top + 4 if corner == "top" else rect.bottom - 26, w, 22)
    rrect(c, mix(theme.BG, theme.PANEL, 0.5), rr, 11)
    text(c, f.tiny, s, rr.center, theme.TEXT, "center")
    return rr


def cover_badge_r(r):
    """A cover's state badge's radius: the lists' mark size (scaled with the text), smaller only
    on a small cover."""
    return max(6, min(9 * theme.TEXT_SCALE, r.width / 8))


def cover_tile(c, app, rom, rect, focused=False, on_box=None, badge=0, radius=8):
    """A shelf tile: the cover filling rect; focused, lifted 4 px each way inside the focus ring;
    the green tick when the game is on the box (on_box None: ask the app); "+badge" on its
    corner. Returns the rect drawn (the lifted one when focused)."""
    r = pygame.Rect(rect).inflate(8, 8) if focused else pygame.Rect(rect)
    cover(c, app, rom, r, radius=radius)
    if focused:
        focus_ring(c, r, radius)
    if on_box is None:
        on_box = app.rom_status(rom)[0] == "installed"
    if on_box:                             # on a dark halo, so it reads on any art; as large as the lists' marks
        k = cover_badge_r(r)
        ctr = (r.right - k - 5, r.bottom - k - 5)
        circle(c, theme.BG, ctr, k + 2)
        installed_mark(c, ctr, k)
    if badge:
        plus_badge(c, app.fonts, badge, r)
    return r


def art(c, app, key, img, rect, radius=8):
    """Any image of app.art's store (img: what it returned for key, None while it loads) filling
    rect (logical), cropped evenly; a quiet box while it loads. True when it was drawn."""
    rect = pygame.Rect(rect)
    pr = SR(rect)
    out = art_variant(app, key, img, ("crop", pr.size), lambda im: crop_to(im, pr.size))
    if out:
        c.blit(out, pr.topleft)
        return True
    placeholder(c, app.fonts, "", rect, radius)
    return False


def mosaic(c, app, cells, rect, gap=2, radius=8):
    """Up to four covers as a 2x2 mosaic filling rect; missing ones leave a quiet cell. cells:
    roms (their covers), or (key, img) pairs of app.art's store (a collection record's own
    covers, app.collection_cover). One cell alone fills the whole square."""
    rect = pygame.Rect(rect)
    rrect(c, theme.BG2, rect, radius)
    cells = list(cells)[:4]
    cw, ch = (rect.width - gap) // 2, (rect.height - gap) // 2
    for i, cell in enumerate(cells):
        r = rect if len(cells) == 1 else \
            pygame.Rect(rect.left + (i % 2) * (cw + gap), rect.top + (i // 2) * (ch + gap), cw, ch)
        if isinstance(cell, tuple):
            art(c, app, cell[0], cell[1], r, 4)
        else:
            cover(c, app, cell, r, radius=4, label=False)


def collection_card(c, app, name, roms, rect, focused=False, sub=""):
    """A wide collection tile: the mosaic at its left, the name (two lines) and sub beside it."""
    rect = pygame.Rect(rect)
    f = app.fonts
    card(c, rect, focused, 10)
    side = min(rect.height - 12, rect.width // 2)
    mosaic(c, app, roms, (rect.left + 6, rect.top + 6, side, rect.height - 12), radius=6)
    tx = rect.left + side + 18
    tw = rect.right - tx - 12
    if focused:                         # all of it, scrolling when it's longer than two lines
        scroll_text(c, f.body, name, (tx, rect.top + 12, tw, 2 * T(24)), theme.TEXT, line_h=T(24), bg=theme.PANEL_HI,
                    slot=("card",) + tuple(rect))
    else:
        for i, ln in enumerate(wrap(f.body, name, tw, 2)):
            text(c, f.body, ln, (tx, rect.top + 12 + i * T(24)), theme.DIM)
    if sub:
        marquee(c, f.small, sub, (tx, rect.bottom - 30), theme.DIM, maxw=tw, focused=focused, bg=theme.PANEL_HI,
                slot=("card-sub",) + tuple(rect))
    return rect


# ------------------------------------------------------------------ the shelf

def shelf_fit(width, tile_w, gap):
    """(tiles that fit in width at least gap apart, the gap that sets the last one flush with
    the right edge). One tile when not even one fits."""
    per = max(1, int((width + gap) // (tile_w + gap)))
    return per, ((width - per * tile_w) / (per - 1) if per > 1 else 0.0)


class Shelf:
    """A row of tiles from x0 to x1: as many as fit, the last flush with x1 (the slack goes into
    the gaps), scrolled so the focused one is in view, a "+N" on the last when more lie beyond.
    Keep one per shelf on the screen: it remembers its scroll and the rects it drew (index_at)."""

    def __init__(self, tile=(90, 120), gap=12, badge="top"):
        self.tile, self.gap, self.badge = tile, gap, badge
        self.first = 0
        self.rects = []                 # [(item index, Rect)] as last laid out

    def follow(self, sel, n, per):
        """Scroll the least that brings sel into view; never past the end."""
        if sel is not None:
            if sel < self.first:
                self.first = sel
            elif sel >= self.first + per:
                self.first = sel - per + 1
        self.first = max(0, min(self.first, max(0, n - per)))

    def layout(self, x0, x1, y, n, sel=None):
        """[(item index, Rect)] of the tiles in view (sel brought into view first)."""
        tw, th = self.tile
        per, gap = shelf_fit(x1 - x0, tw, self.gap)
        self.follow(sel, n, per)
        self.per = per
        self.rects = [(i, pygame.Rect(x0 + round((i - self.first) * (tw + gap)), y, tw, th))
                      for i in range(self.first, min(n, self.first + per))]
        return self.rects

    def tapped(self, i, n, on_tap):
        """A tap on a tile; one at the edge with more beyond it brings the next into view, since
        a finger has no other way along the shelf."""
        on_tap(i)
        if i == self.first + len(self.rects) - 1 and i < n - 1:
            self.first += 1
        elif i == self.first and i > 0:
            self.first -= 1

    def more(self, n):
        """How many lie beyond the right edge."""
        return max(0, n - self.first - len(self.rects))

    def index_at(self, pos):
        """The item under a point (logical), as last laid out; None between tiles."""
        return next((i for i, r in self.rects if r.collidepoint(pos)), None)

    def draw(self, c, app, items, x0, x1, y, sel=None, tile=None, on_tap=None, clip=None):
        """Lay out and draw items: tile(c, item, rect, focused) draws one (default: a cover_tile
        of a rom). on_tap(i) runs when a tile is tapped (clip: only where a tile shows inside
        that rect, for a shelf scrolled half out of its area). Returns the rects drawn."""
        rects = self.layout(x0, x1, y, len(items), sel)
        more = self.more(len(items))
        for k, (i, r) in enumerate(rects):
            tap = r if clip is None else r.clip(clip)
            if on_tap and tap.height > 0:
                app.hit(tap, lambda i=i: self.tapped(i, len(items), on_tap))
            on = i == sel
            if tile:
                drawn = tile(c, items[i], r, on)
            else:
                drawn = cover_tile(c, app, items[i], r, on)
            if more and k == len(rects) - 1:
                plus_badge(c, app.fonts, more, drawn or r, self.badge)
        return rects


def cover_capacity():
    """How many covers fit in memory at once (draw.COVER_BUDGET over one decoded cover at this
    scale): a screen showing more than this many at a time makes them load over and over."""
    pw, ph = SR(pygame.Rect((0, 0), draw.COVER_BOX)).size
    return int(draw.COVER_BUDGET // max(1, pw * ph * 4))
