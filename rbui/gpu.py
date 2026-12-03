"""Drawing on the GPU: a canvas the screens draw on as if it were a pygame Surface.

GpuCanvas takes the few Surface calls the UI makes (fill, blit, the clip) and draw.py's shapes, and
keeps them as a list for the frame; present() hands the list to SDL's renderer. Images and text
are still made on the CPU, once, and stay on the GPU as textures while they're in use. Shapes are
drawn by pygame into small sprites, so a frame looks the same as one drawn on the CPU (a test
compares every screen).

startup.open_display() gives the app its window: a GpuScreen when the box has a GPU SDL can
use, else pygame's display Surface, which the app draws to as it always did."""
import ctypes
import os
import weakref
from collections import deque, OrderedDict

import pygame
import rommlib

BUDGET = 192 << 20          # what the textures may take (a full 4K screen of covers and text is ~60 MB)
SPRITES = 1024              # shapes kept, least recently drawn dropped first
TILE = 2048                 # the largest texture made: a wider image is cut up (small GPUs stop at 4096, some at 2048)
TRIES = 2                   # starts in a row that never got to show frames before the GPU is left alone
TRY_FRAMES = 30             # frames shown before a start counts as good
TRY_MARK = ".gpu-try"       # how many starts haven't got that far (startup.read_marker)
SOFT_GL = ("llvmpipe", "softpipe", "swrast", "swiftshader", "software rasterizer")


class Lost(Exception):
    """The renderer stopped working, while a screen draws or as it's shown: the app goes on drawing on the CPU."""


class Texture:
    __slots__ = ("ref", "tiles", "bytes", "frame")

    def __init__(self, ref, tiles, size, frame):
        self.ref, self.tiles, self.bytes, self.frame = ref, tiles, size, frame


class Textures:
    """The GPU's copies of Surfaces, each kept while its Surface lives and is being drawn. Only the
    thread that draws makes and drops them: a Surface let go elsewhere is noted, and dropped here."""

    def __init__(self, renderer, make):
        self.renderer, self.make = renderer, make
        self.kept = OrderedDict()           # id(Surface) -> Texture, least recently drawn first
        self.gone = deque()                 # ids whose Surface is gone (from any thread)
        self.bytes = self.uploads = self.serial = 0
        self.frame = 0

    def get(self, img):
        """[(texture, its serial, x, y, w, h)]: img's texture, or its pieces."""
        key = id(img)
        e = self.kept.get(key)
        if e is not None and e.ref() is img:
            e.frame = self.frame
            self.kept.move_to_end(key)
            return e.tiles
        if e is not None:                   # another Surface had this id before
            self.drop(key)
        tiles, (w, h) = [], img.get_size()
        for y in range(0, h, TILE):
            for x in range(0, w, TILE):
                r = pygame.Rect(x, y, min(TILE, w - x), min(TILE, h - y))
                self.serial += 1
                try:
                    tex = self.make(self.renderer, img if r.size == (w, h) else img.subsurface(r))
                except pygame.error as e:           # out of its memory, or gone
                    raise Lost(str(e))
                tiles.append((tex, self.serial) + tuple(r))
        size = w * h * 4
        gone = self.gone
        self.kept[key] = Texture(weakref.ref(img, lambda _, key=key: gone.append(key)), tiles, size, self.frame)
        self.bytes += size
        self.uploads += 1
        return tiles

    def drop(self, key):
        self.bytes -= self.kept.pop(key).bytes

    def next_frame(self):
        """After a frame: let go of textures whose Surface is gone, then the longest unused over the budget."""
        while self.gone:
            key = self.gone.popleft()
            e = self.kept.get(key)
            if e is not None and e.ref() is None:
                self.drop(key)
        while self.bytes > BUDGET and self.kept:
            key = next(iter(self.kept))
            if self.kept[key].frame == self.frame:      # all of it is on screen
                break
            self.drop(key)
        self.frame += 1


class GpuCanvas:
    """What the screens draw on. Like a Surface it's drawn in order, inside a clip; colours are opaque
    (veil() is the one see-through fill) and images are drawn at their own size."""

    def __init__(self, size, textures):
        self.size = tuple(size)
        self.textures = textures
        self.ops = []               # this frame: (texture, serial, source, target) or (None, colour, target)
        self.sprites = OrderedDict()        # (what, colour, size...) -> Surface
        self.clip = pygame.Rect((0, 0), self.size)

    # ---- the Surface calls the UI makes
    def get_size(self):
        return self.size

    def get_width(self):
        return self.size[0]

    def get_height(self):
        return self.size[1]

    def get_rect(self, **kw):
        r = pygame.Rect((0, 0), self.size)
        for k, v in kw.items():
            setattr(r, k, v)
        return r

    def get_clip(self):
        return self.clip.copy()

    def set_clip(self, rect=None):
        whole = pygame.Rect((0, 0), self.size)
        self.clip = whole if rect is None else whole.clip(rect)

    def fill(self, color, rect=None):
        r = self.clip if rect is None else self.clip.clip(rect)
        if r.width > 0 and r.height > 0:
            self.ops.append((None, (color[0], color[1], color[2], 255), tuple(r)))

    def veil(self, rgba):
        """A see-through colour over everything inside the clip."""
        if self.clip.width > 0 and self.clip.height > 0:
            self.ops.append((None, tuple(rgba), tuple(self.clip)))

    def blit(self, img, dest):
        x0, y0 = dest[0], dest[1]
        c = self.clip
        cl, ct, cr, cb = c.left, c.top, c.right, c.bottom
        w, h = img.get_size()
        if x0 >= cr or y0 >= cb or x0 + w <= cl or y0 + h <= ct:
            return                                              # never uploaded when it isn't seen
        for tex, serial, tx, ty, tw, th in self.textures.get(img):
            x, y = x0 + tx, y0 + ty
            left, top = max(x, cl), max(y, ct)
            right, bottom = min(x + tw, cr), min(y + th, cb)
            if left < right and top < bottom:
                self.ops.append((tex, serial, (left - x, top - y, right - left, bottom - top),
                                 (left, top, right - left, bottom - top)))

    # ---- shapes (draw.py)
    def sprite(self, key, size, paint):
        """The Surface paint(surface) draws at size, made once per key."""
        key = (key, size)
        img = self.sprites.get(key)
        if img is None:
            img = self.sprites[key] = pygame.Surface(size, pygame.SRCALPHA)
            paint(img)
            if len(self.sprites) > SPRITES:
                self.sprites.popitem(last=False)
        else:
            self.sprites.move_to_end(key)
        return img

    def shape(self, key, box, paint):
        """What paint(surface, dx, dy) draws inside box (physical), moved by (dx, dy). key: all that
        changes how it looks, its place aside."""
        if box.width > 0 and box.height > 0 and box.colliderect(self.clip):
            self.blit(self.sprite(key, box.size, lambda s: paint(s, -box.left, -box.top)), box.topleft)

    def rounded(self, color, rect, width, radius):
        """pygame.draw.rect with a border_radius: its corners from one small sprite, whatever the
        rect's size, the rest of it stretched from the sprite's middle."""
        x, y, w, h = rect
        if not rect.colliderect(self.clip):
            return
        color = tuple(color[:3])
        if radius <= 0 and not width:
            return self.fill(color, rect)
        m = max(radius, width) + 1
        sw, sh = min(w, 2 * m + 1), min(h, 2 * m + 1)
        img = self.sprite(("rect", color, width, radius), (sw, sh),
                          lambda s: pygame.draw.rect(s, color, (0, 0, sw, sh), width, border_radius=radius))
        if (sw, sh) == (w, h):
            return self.blit(img, (x, y))
        cols = [(0, sw, 0, w)] if sw == w else [(0, m, 0, m), (m, 1, m, w - 2 * m), (m + 1, m, w - m, m)]
        rows = [(0, sh, 0, h)] if sh == h else [(0, m, 0, m), (m, 1, m, h - 2 * m), (m + 1, m, h - m, m)]
        (tex, serial, *_), = self.textures.get(img)
        c = self.clip
        for sy, srh, dy, drh in rows:
            for sx, srw, dx, drw in cols:
                if srw != drw and srh != drh:                    # the middle: one colour, or nothing
                    if not width:
                        self.fill(color, (x + dx, y + dy, drw, drh))
                    continue
                d = pygame.Rect(x + dx, y + dy, drw, drh)
                k = d.clip(c)
                if k.width > 0 and k.height > 0:                 # a stretched side keeps its 1 px of source
                    self.ops.append((tex, serial, (
                        sx + (k.left - d.left if srw == drw else 0), sy + (k.top - d.top if srh == drh else 0),
                        k.width if srw == drw else 1, k.height if srh == drh else 1), tuple(k)))

    # ---- the frame
    def mark(self):
        """A number that changes when what's drawn so far does (Rest)."""
        return hash(tuple(op[1:] for op in self.ops))

    def begin(self):
        self.ops = []
        self.set_clip(None)


class GpuScreen:
    """The app's window when the GPU draws: get_size() as a display Surface has it, the canvas, and present()."""

    def __init__(self, window, renderer, driver, gl="", refresh=0, flip=None):
        from pygame._sdl2 import video
        self.window, self.renderer, self.driver, self.gl, self.refresh = window, renderer, driver, gl, refresh
        self.flip = flip or renderer.present        # (flip_of)
        self.size = tuple(window.size)
        self.textures = Textures(renderer, video.Texture.from_surface)
        self.canvas = None
        self.shown = 0
        self.ops = 0

    def get_size(self):
        return self.size

    def make_canvas(self, size):
        self.canvas = GpuCanvas(size, self.textures)
        return self.canvas

    def present(self, bg, flip=True):
        """Draw the canvas's frame, centred on bg, and show it (waits for the screen's refresh)."""
        c, r = self.canvas, self.renderer
        ox, oy = (self.size[0] - c.size[0]) // 2, (self.size[1] - c.size[1]) // 2
        try:
            r.draw_color = tuple(bg[:3]) + (255,)
            r.clear()
            color, blend = None, None
            for op in c.ops:
                if op[0] is None:
                    if op[1] != color:
                        color = op[1]
                        r.draw_color = color
                        if (color[3] < 255) != blend:
                            blend = color[3] < 255
                            r.draw_blend_mode = 1 if blend else 0
                    x, y, w, h = op[2]
                    r.fill_rect((x + ox, y + oy, w, h))
                else:
                    x, y, w, h = op[3]
                    op[0].draw(op[2], (x + ox, y + oy, w, h))
            if flip:
                self.flip()
        except pygame.error as e:
            raise Lost(str(e))
        self.ops = len(c.ops)
        self.textures.next_frame()
        self.shown += 1

    def close(self):
        """Give the window back, textures first."""
        if self.canvas is not None:
            self.canvas.begin()
        self.textures.kept.clear()
        self.textures = self.canvas = self.renderer = self.flip = None
        self.window.destroy()


# ------------------------------------------------------------------ opening it

def _sdl():
    """The SDL pygame uses (ctypes), or None: pygame doesn't say which GPU draws or the screen's rate."""
    try:
        with open("/proc/self/maps") as f:
            path = next((ln.split(None, 5)[5].strip() for ln in f if "/libSDL2-2" in ln), None)
        return ctypes.CDLL(path) if path else None
    except (OSError, IndexError):
        return None


class _Mode(ctypes.Structure):
    _fields_ = [("format", ctypes.c_uint32), ("w", ctypes.c_int), ("h", ctypes.c_int),
                ("refresh", ctypes.c_int), ("data", ctypes.c_void_p)]


def refresh_rate(sdl, display=0):
    """The screen's refresh rate in Hz, 0 when SDL can't say."""
    m = _Mode()
    try:
        return m.refresh if sdl and sdl.SDL_GetCurrentDisplayMode(display, ctypes.byref(m)) == 0 else 0
    except AttributeError:
        return 0


def flip_of(sdl, window):
    """SDL's own "show the frame" for window's renderer, or None. pygame's holds Python's lock while it waits
    for the screen, most of every frame: downloads, in their threads, then crawl (2 MB/s at 120 Hz). Called
    through ctypes it lets them run."""
    try:
        sdl.SDL_GetWindowFromID.restype = sdl.SDL_GetRenderer.restype = ctypes.c_void_p
        sdl.SDL_GetWindowFromID.argtypes = [ctypes.c_uint32]
        sdl.SDL_GetRenderer.argtypes = sdl.SDL_RenderPresent.argtypes = [ctypes.c_void_p]
        sdl.SDL_RenderPresent.restype = None
        renderer = sdl.SDL_GetRenderer(sdl.SDL_GetWindowFromID(window.id))
    except AttributeError:
        return None
    return (lambda: sdl.SDL_RenderPresent(renderer)) if renderer else None


def gl_name(sdl):
    """Who draws ("NVIDIA GeForce RTX …"), from the GL context the renderer made; "" when unknown."""
    try:
        sdl.SDL_GL_GetProcAddress.restype = ctypes.c_void_p
        p = sdl.SDL_GL_GetProcAddress(b"glGetString")
        s = ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_uint)(p)(0x1F01) if p else None     # GL_RENDERER
        return (s or b"").decode("utf-8", "replace")
    except AttributeError:
        return ""


def driver_order(names):
    """Which of SDL's renderers to try, by index: a real GPU's only, OpenGL first."""
    want = ("opengl", "opengles2", "metal")
    return [names.index(n) for n in want if n in names]


def open_gpu(title, size=None, vsync=True):
    """A GpuScreen, or None (logged why) when this box has none SDL can use."""
    try:
        from pygame._sdl2 import video
        names = [d.name for d in video.get_drivers()]
    except Exception as e:                      # pygame built without it
        rommlib.log("gpu: not in this pygame (%s)" % e.__class__.__name__)
        return None
    order = driver_order(names)
    forced = os.environ.get("ROMM_BROWSER_RENDERER")        # one of SDL's renderers by name (tests, support)
    if forced:
        order = [names.index(forced)] if forced in names else []
    sdl = _sdl()
    for i in order:
        window = renderer = None
        try:
            if size:
                window = video.Window(title, size)
            else:
                info = pygame.display.Info()
                window = video.Window(title, (info.current_w, info.current_h), fullscreen_desktop=True)
                pygame.event.pump()             # the window system answers with its real size
            renderer = video.Renderer(window, index=i, accelerated=0 if names[i] == "software" else 1, vsync=vsync)
            flip = flip_of(sdl, window)
            if flip is None and vsync:              # only pygame's, which would hold up the downloads
                raise pygame.error("no way to SDL itself")
            gl = gl_name(sdl) if sdl and names[i].startswith("opengl") else ""
            if not forced and any(s in gl.lower() for s in SOFT_GL):
                rommlib.log("gpu: %s draws on the CPU (%s)" % (names[i], gl))
                raise pygame.error("no GPU")
            screen = GpuScreen(window, renderer, names[i], gl, refresh_rate(sdl, window.display_index), flip)
            rommlib.log("gpu: %s%s, %dx%d at %s Hz, %s" % (
                names[i], " on " + gl if gl else "", *screen.size, screen.refresh or "?", pygame.display.get_driver()))
            return screen
        except Exception as e:
            rommlib.log("gpu: %s didn't start: %s" % (names[i], e))
            renderer = None
            if window is not None:
                window.destroy()
    return None
