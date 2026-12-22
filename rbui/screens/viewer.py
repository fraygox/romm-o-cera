"""A game's screenshots full screen: the picture alone on a black ground, whole (never cropped or
stretched), with one small strip of hints at the foot that fades away while nothing is pressed.

The small copy the game page keeps (draw.shot_fit, in the covers' store) stands in, blown up, until
a copy made for the screen comes in off the UI thread through the cover loader. That one is the
App's single big picture (App.big_picture): counted in the covers' budget while it's held, swapped
for the next one when you move on, and let go when the viewer closes."""
import time

import pygame
import rommlib
from rommlib import tr as _
from rbui import draw, pads, theme
from rbui.theme import H, S, W
from rbui.draw import as_rgba, button_glyph, COVER_DECODES, glyph_width, measure, smooth_scale, text
from rbui.screens.base import Screen

HINTS_FOR = 3.0         # seconds the hint strip stays after the last press
FADE = 0.4              # then it fades out over this long
STRIP_A = 225           # the strip's ground: the theme's background, this opaque
CRISP = 0.75            # a whole-number scale-up is used when it fills at least this much of what a smooth one would


def view_size(size, box, cap=None):
    """(w, h, crisp) a picture of size shows at in box (physical): whole, as large as fits. A small
    one (pixel art) is blown up by a whole number of times, pixel for pixel (crisp), when that
    takes at least CRISP of the room a smooth scale would; cap: the most bytes it may take."""
    iw, ih = size
    bw, bh = box
    f = min(bw / iw, bh / ih)
    n = int(f)
    crisp = n >= 2 and n / f >= CRISP
    if crisp:
        f = n
    if cap and iw * f * ih * f * 4 > cap:           # too big to keep: as large as the cap allows
        f = (cap / (iw * ih * 4)) ** 0.5
        n = int(f)
        crisp = crisp and n >= 2 and n / f >= CRISP
        if crisp:
            f = n
    return max(1, int(iw * f)), max(1, int(ih * f)), crisp


def view_fit(img, box, cap=None):
    """img made once into what the screen shows (view_size)."""
    w, h, crisp = view_size(img.get_size(), box, cap)
    if (w, h) == img.get_size():
        return img
    return pygame.transform.scale(img, (w, h)) if crisp else smooth_scale(img, (w, h))


def picture_cap():
    """The most the one big picture may take: half the covers' budget (a whole 4K screen is ~32 MB)."""
    return draw.COVER_BUDGET // 2


class ScreenshotViewer(Screen):
    """page's screenshots (a GameScreen: its shot_count is the list, live) full screen from shot i.
    left/right (the d-pad, the stick, the arrow keys): the previous or next, round; A: the hint
    strip off or on; B: back to the page, showing the one that was on screen. A tap on the left or
    right third steps, in the middle shows or hides the hints. A screenshot RomM turns out not to
    have is skipped. View and Menu act as everywhere."""
    full_screen = True              # App.draw: no app bar, no hint bar

    def __init__(self, app, page, i):
        super().__init__(app)
        self.page, self.rom = page, page.rom
        self.pos, self.dir = i, 1
        self.asked = None           # the key of the big picture asked for (None: not asked, or settled)
        self.settled = set()        # shots whose big picture came (or can't): not asked for again
        self.seen = self.now()      # the last press: the hints show for HINTS_FOR after it
        self.hidden = False         # hidden on purpose (A, a tap in the middle)
        self.strip = None           # (key, Surface, {alpha: faded copy}): the hint strip as last made
        self.strip_alpha = 0        # how opaque it was drawn last frame (0: not drawn)
        self.closing = False

    @staticmethod
    def now():
        return time.monotonic()

    # ---- what's shown
    def shots(self):
        return self.page.shot_count(self.page.known()) or []

    def place(self, shots):
        """The shot on screen, moved on (the way last stepped) past one RomM doesn't have."""
        if self.pos not in shots and shots:
            later = [i for i in shots if (i > self.pos if self.dir > 0 else i < self.pos)]
            self.pos = (later[0] if self.dir > 0 else later[-1]) if later else (shots[0] if self.dir > 0 else shots[-1])
        return self.pos

    def held(self):
        """(shot, Surface, final) of the picture held for the screen, or None."""
        got = self.app.big_picture
        return got[1:] if got and got[0] is self else None

    def hold(self, i, img, final):
        self.app.hold_picture(self, i, img, final)

    # ---- controls
    def crumbs(self):
        return self.trail(_("Screenshots"))

    def hints(self):
        # i18n: in the screenshot viewer: left/right shows the previous or next screenshot
        out = [("LEFT RIGHT", _("Previous / next"))] if len(self.shots()) > 1 else []
        return out + [("B", _("Back"))]

    def action(self, a):
        was_shown = self.hint_alpha() > 0
        self.seen = self.now()
        if a in ("left", "right"):
            self.hidden = False
            self.step(1 if a == "right" else -1)
        elif a == "ok":
            self.hidden = was_shown
        elif a == "back":
            self.close()
        else:
            self.hidden = False

    def tap(self, where):
        """A tap: on the left or right third, a step; in the middle, the hints off or on."""
        if where and len(self.shots()) > 1:
            self.action("left" if where < 0 else "right")
        else:
            self.action("ok")

    def step(self, d):
        shots = self.shots()
        if len(shots) < 2:
            return
        cur = self.place(shots)
        self.dir = d
        self.pos = shots[(shots.index(cur) + d) % len(shots)]

    def close(self):
        shots = self.shots()
        if self.pos in shots:
            self.page.shown = shots.index(self.pos)
        self.app.pop()

    def leave(self):
        self.app.let_go_picture(self)

    # ---- the picture
    def picture(self, c, shots):
        """The Surface to show for the shot on screen: the big one once it's here, the page's small one
        blown up while it loads; None while neither is."""
        app, i = self.app, self.pos
        box = c.get_size()
        got = self.held()
        if got is None or got[0] != i:
            small = app.screenshot(self.rom, i)      # (also tells when RomM has none: art_missing)
            if small is None:
                return None
            self.hold(i, view_fit(small, box, picture_cap()), False)
            got = self.held()
        if not got[2] and i not in self.settled:
            self.ask(i, box)
        return got[1]

    def ask(self, i, box):
        """The big picture of shot i, made off the UI thread through the cover loader."""
        app, rom = self.app, self.rom
        key = ("view", rom["id"], i)
        app.cover_loader.drawn(key)                 # (asked for while it's drawn, as a cover is)
        if self.asked == key:
            return
        self.asked = key
        cap = picture_cap()

        def load():
            path = app.api.fetch_screenshot(rom, i)
            if not path:
                return None
            try:
                with COVER_DECODES:
                    return view_fit(as_rgba(pygame.image.load(path)), box, cap)
            except (pygame.error, OSError):
                return None

        def wanted():
            return self.asked == key and self in app.stack

        def done(img):
            if self.asked == key:
                self.asked = None
            got = self.held()
            if img is None:
                self.settled.add(i)                 # (no bigger one to be had: the small one stays)
            elif self.pos == i and self in app.stack and got and got[0] == i:
                self.settled.add(i)
                self.hold(i, img, True)             # (the small one blown up goes: one picture held)
            # (moved on meanwhile: it's dropped, and asked for again when it's back on screen)

        def again():                                # dropped or failed: asked again while it's shown
            if self.asked == key:
                self.asked = None
        app.cover_loader.want(key, load, done, again, again, wanted)

    # ---- the hints
    def hint_alpha(self):
        """How opaque the strip is now (0 to 1): whole for HINTS_FOR after a press, then fading."""
        if self.hidden:
            return 0.0
        idle = self.now() - self.seen
        if idle <= HINTS_FOR:
            return 1.0
        return max(0.0, 1.0 - (idle - HINTS_FOR) / FADE)

    def make_strip(self, n, total):
        """The strip (a Surface, physical): previous / next, "2 of 5", B Back on a rounded ground."""
        f = self.f
        sm = f.small
        parts = []                                  # (glyph or None, words, colour)
        if total > 1:
            parts.append(("LEFT RIGHT", _("Previous / next"), theme.TEXT))
            parts.append((None, _("{shown} of {total}").format(shown=n, total=total), theme.DIM))
        parts.append(("B", _("Back"), theme.TEXT))
        pad, gap, between = 16, 8, 22
        h = max(22, sm.get_height() / theme.K) + 16
        w = pad * 2 + sum((glyph_width(f, g) + gap if g else 0) + measure(sm, s) for g, s, _c in parts) \
            + between * (len(parts) - 1)
        img = pygame.Surface((S(w), S(h)), pygame.SRCALPHA)
        pygame.draw.rect(img, tuple(theme.BG) + (STRIP_A,), img.get_rect(), border_radius=S(h / 2))
        x, cy = pad, h / 2
        for g, s, col in parts:
            if g:
                x += button_glyph(img, f, g, x, cy - 11) + gap
            x = text(img, sm, s, (x, cy), col, "midleft").right + between
        return img

    def draw_strip(self, c, n, total):
        a = self.hint_alpha()
        a = round(a * 8) / 8                         # (a few steps: the faded copy isn't made every frame)
        self.strip_alpha = a
        if a <= 0:
            return
        draw.moving(HINTS_FOR - (self.now() - self.seen))      # (then they fade)
        key = (n, total, theme.K, theme.TEXT_SCALE, tuple(theme.BG), tuple(theme.TEXT), rommlib.language(),
               pads.PAD_STYLE["style"], pads.INPUT_MODE["kb"])
        if self.strip is None or self.strip[0] != key:
            self.strip = (key, self.make_strip(n, total), {})
        _k, img, faded = self.strip
        if a < 1:
            if a not in faded:
                faded.clear()
                f = img.copy()
                f.fill((255, 255, 255, int(255 * a)), special_flags=pygame.BLEND_RGBA_MULT)
                faded[a] = f
            img = faded[a]
        r = img.get_rect(midbottom=(S(W / 2), S(H - 24)))
        c.blit(img, r.topleft)

    def draw(self, c):
        app = self.app
        c.fill((0, 0, 0))
        shots = self.shots()
        if not shots:                               # none left to show (RomM had none after all): back
            if self.page.settled() and not self.closing:
                self.closing = True
                app.post(self.close)
            return
        i = self.place(shots)
        img = self.picture(c, shots)
        if img is not None:
            cw, ch = c.get_size()
            c.blit(img, ((cw - img.get_width()) // 2, (ch - img.get_height()) // 2))
        third = W / 3
        app.hit((0, 0, third, H), lambda: self.tap(-1))
        app.hit((third, 0, third, H), lambda: self.tap(0))
        app.hit((2 * third, 0, W - 2 * third, H), lambda: self.tap(1))
        self.draw_strip(c, shots.index(i) + 1, len(shots))

