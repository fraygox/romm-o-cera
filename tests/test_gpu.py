"""Drawing on the GPU (rbui/gpu.py), on SDL's software renderer: the canvas draws what pygame draws, textures
come and go with their Surfaces, and a box where the GPU fails goes on without it. The screenshot harness
(tools/shots.py --gpu, test_rvz_overlap) compares every screen."""
import gc
import os
import random
import threading

import pygame
import pytest

import rommlib

SIZE = (640, 360)


@pytest.fixture(autouse=True)
def started():
    pygame.init()


@pytest.fixture
def screen(rb, isolated, monkeypatch):
    monkeypatch.setenv("ROMM_BROWSER_RENDERER", "software")
    scr = rb.gpu.open_gpu("test", SIZE, vsync=False)
    assert scr is not None
    scr.make_canvas(SIZE)
    yield scr
    if scr.renderer is not None:
        scr.close()


def _pixels(scr):
    scr.present((10, 20, 30), flip=False)
    return scr.renderer.to_surface()


def _same(rb, scr, paint):
    """paint(canvas) on both kinds of canvas; the largest difference of any channel."""
    from PIL import Image, ImageChops
    cpu = pygame.Surface(SIZE)
    cpu.fill((10, 20, 30))
    paint(cpu)
    scr.canvas.begin()
    paint(scr.canvas)
    gpu = _pixels(scr)
    a, b = (Image.frombytes("RGB", SIZE, pygame.image.tobytes(s, "RGB")) for s in (cpu, gpu))
    return max(hi for _, hi in ImageChops.difference(a, b).getextrema())


def test_rounded_rects_of_every_size_look_as_pygame_draws_them(rb, screen):
    rnd = random.Random(7)
    for _ in range(60):
        jobs = [(tuple(rnd.randrange(256) for _ in range(3)),
                 (rnd.randrange(-40, 600), rnd.randrange(-40, 330), rnd.randrange(1, 260), rnd.randrange(1, 160)),
                 rnd.choice((0, 0, 1, 2, 3, 6)), rnd.choice((0, 1, 4, 9, 12, 20, 60))) for _ in range(6)]
        clip = pygame.Rect(rnd.randrange(100), rnd.randrange(80), 400, 220)
        # pygame itself draws an outline wrong when it's cut by the clip's edge, or thicker than its box
        jobs = [j for j in jobs if not j[2] or (clip.contains(j[1]) and 2 * j[2] < min(j[1][2:]))]

        def paint(c):
            c.set_clip(clip)
            for col, r, width, radius in jobs:
                rb.draw.rect_px(c, col, r, width, radius)
            c.set_clip(None)
        assert _same(rb, screen, paint) == 0, (jobs, clip)


def test_lines_circles_bars_and_text_look_the_same(rb, screen, monkeypatch):
    for k in (1.0, 1.5, 3.0):
        monkeypatch.setattr(rb.theme, "K", k)
        d, f = rb.draw, rb.Fonts()

        def paint(c):
            for i, w in enumerate((1, 2, 3, 5)):
                d.hline(c, (200, 90, 20), (90, 10 + 9 * i), (20, 10 + 9 * i), w)
                d.hline(c, (20, 90, 200), (100 + 9 * i, 5), (100 + 9 * i, 40), w)
                d.hline(c, (20, 190, 20), (10 + 9 * i, 45), (40 + 9 * i, 70), w)
                d.circle(c, (250, 250, 10), (150 + 22 * i, 20), 4 + 2 * i, 0 if i % 2 else w)
                d.arc(c, (90, 250, 10), (20 + 30 * i, 80, 24, 24), 0.3, 4.0, w)
            d.polyline(c, (255, 0, 255), [(150, 50), (160, 60), (175, 44)], 2)
            d.play_mark(c, (255, 255, 255), (190, 55))
            d.chevron(c, (255, 255, 255), (200, 80), "up")
            d.hatch(c, (130, 70, 30, 20), (90, 90, 90))
            d.meter(c, (10, 110, 180, 9), [(.2, (255, 0, 0)), (.3, (0, 255, 0))], reserve=.2)
            d.text(c, f.body, "Lorem ipsum", (12, 95), (240, 240, 255))
            d.marquee(c, f.body, "Dolor sit amet, consectetur", (110, 95), (240, 240, 255), maxw=70, t=3.0)
            d.veil(c, (0, 0, 0, 100))
        assert _same(rb, screen, paint) <= 6


def test_a_texture_goes_when_its_surface_does_and_never_on_another_thread(rb, screen):
    t = screen.textures
    img = pygame.Surface((50, 40), pygame.SRCALPHA)
    img.fill((255, 0, 0, 255))
    screen.canvas.blit(img, (0, 0))
    _pixels(screen)
    assert len(t.kept) == 1 and t.bytes == 50 * 40 * 4 and t.uploads == 1
    screen.canvas.begin()
    screen.canvas.blit(img, (5, 5))
    _pixels(screen)
    assert t.uploads == 1                           # kept from the frame before
    box = [img]
    del img
    th = threading.Thread(target=box.clear)         # a cover thread lets go of it last
    th.start()
    th.join()
    gc.collect()
    assert len(t.kept) == 1                         # only noted there
    screen.canvas.begin()
    _pixels(screen)
    assert not t.kept and t.bytes == 0


def test_textures_stay_in_the_budget_but_never_lose_whats_on_screen(rb, screen, monkeypatch):
    monkeypatch.setattr(rb.gpu, "BUDGET", 3 * 100 * 100 * 4)
    imgs = [pygame.Surface((100, 100)) for _ in range(6)]
    for im in imgs:
        screen.canvas.blit(im, (0, 0))
    _pixels(screen)
    assert len(screen.textures.kept) == 6           # all drawn in this frame
    screen.canvas.begin()
    screen.canvas.blit(imgs[0], (0, 0))
    _pixels(screen)
    assert len(screen.textures.kept) == 3 and id(imgs[0]) in screen.textures.kept


def test_an_image_larger_than_a_small_gpu_takes_is_cut_up(rb, screen, monkeypatch):
    monkeypatch.setattr(rb.gpu, "TILE", 64)
    img = pygame.Surface((300, 150))
    for x in range(300):
        pygame.draw.line(img, (x % 256, 255 - x % 256, (x * 7) % 256), (x, 0), (299 - x, 149))

    def paint(c):
        c.set_clip(pygame.Rect(40, 30, 230, 90))
        c.blit(img, (20, 11))
        c.set_clip(None)
    assert _same(rb, screen, paint) == 0


def test_a_still_frame_rests_and_a_changed_one_wakes(rb, screen):
    c, img = screen.canvas, pygame.Surface((9, 9))

    def mark(x):
        c.begin()
        c.fill((1, 2, 3))
        c.blit(img, (x, 4))
        return c.mark()
    assert mark(5) == mark(5) != mark(6)


@pytest.mark.parametrize("where", ["shown", "drawn"])
def test_a_renderer_that_stops_working_hands_over_to_the_cpu(rb, screen, monkeypatch, fast_mock_url, where):
    app = rb.App(screen, headless=True)
    app.canvas.fill((1, 2, 3))

    class Broken:
        def clear(self):
            raise pygame.error("the device is gone")
    plain = pygame.Surface(SIZE)
    monkeypatch.setattr(rb.app, "open_display", lambda on_gpu=None: plain)
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    if where == "shown":
        screen.renderer = Broken()
    else:                                           # no room for another texture, as a screen draws
        def full(*a):
            raise pygame.error("out of memory")
        screen.textures.make = full
    frames = []
    app.run(lambda a: frames.append(1) or setattr(a, "running", len(frames) < 3) or [])
    assert app.screen is plain and isinstance(app.canvas, pygame.Surface)
    app.canvas.fill((1, 2, 3))
    app.show()
    assert plain.get_at((300, 200))[:3] == (1, 2, 3)


def test_a_gpu_that_takes_the_app_down_is_left_alone(rb, isolated, monkeypatch):
    """Each start that never shows its frames counts; a good one, or the setting turned off and on, starts over."""
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    tried = []
    plain, works = pygame.Surface(SIZE), object()
    monkeypatch.setattr(rb.gpu, "open_gpu", lambda title: tried.append(1) or works)
    monkeypatch.setattr(pygame.display, "set_mode", lambda *a: plain)
    monkeypatch.setattr(pygame.display, "set_caption", lambda *a: None)
    start = rb.startup.open_display
    assert start() is works and start() is works    # (never got as far as gpu_works())
    assert start() is plain and len(tried) == 2
    rb.startup.gpu_works()
    assert start() is works
    rb.startup.gpu_works()
    cfg = rommlib.load_config()
    cfg["gpu"] = False
    rommlib.save_config(cfg)
    assert start() is plain and len(tried) == 3
    monkeypatch.setattr(rb.gpu, "open_gpu", lambda title: None)      # none here: that's no failure
    assert start(True) is plain and not os.path.exists(os.path.join(rommlib.DATA_DIR, rb.gpu.TRY_MARK))


def test_the_frame_counter_and_a_recording(rb, isolated, monkeypatch):
    app = rb.App(None, headless=True)
    p = app.perf
    now = [100.0]
    monkeypatch.setattr(rb.perf.time, "perf_counter", lambda: now[0])
    monkeypatch.setattr(rb.perf.time, "strftime", lambda *a: "profile-20260101-000000.txt")

    def frames(seconds):
        for _ in range(int(seconds * 120)):
            now[0] += 1 / 120
            p.frame(1 / 120, .001, .002, .005, 200, False)
    frames(2)
    s = p.stats(p.recent())
    assert 119 < s["fps"] < 121 and abs(s["work"] - 3) < .01 and s["ops"] == 200
    for mode in ("fps", "profiler"):
        app.cfg["frame_counter"] = mode
        now[0] += 1
        frames(1)
        p.overlay(app.canvas)
        assert p.lines[0] == "120 fps"
    app.cfg["frame_counter"] = "off"
    assert p.record() and not p.record() and p.busy
    frames(10.1)
    assert p.rec is None and not p.busy
    with open(os.path.join(rommlib.DATA_DIR, "profiles", "profile-20260101-000000.txt")) as f:
        out = f.read()
    assert "120.0 fps" in out and "enough for 333 fps" in out and "tottime" in out
    assert (rommlib.load_config()["token"] or "no token") not in out


def test_waiting_for_the_screen_never_holds_up_the_downloads(rb, screen, monkeypatch):
    """pygame's present() keeps Python's lock while it waits for the screen, most of every frame: a download's
    thread then read one 16 KB record a frame. SDL's own is called instead, through ctypes, which lets go of it;
    where that can't be had, the CPU draws."""
    called = []
    sdl = rb.gpu._sdl()
    assert rb.gpu.flip_of(sdl, screen.window) is not None
    assert screen.flip != screen.renderer.present
    monkeypatch.setattr(screen, "flip", lambda: called.append(1))
    screen.present((0, 0, 0))
    assert called == [1]
    monkeypatch.setattr(rb.gpu, "_sdl", lambda: None)
    assert rb.gpu.open_gpu("test", SIZE, vsync=True) is None


def test_the_frame_rate_limit_shows_frames_in_even_steps(rb, isolated, monkeypatch):
    app = rb.App(None, headless=True)
    now, slept = [100.0], []
    monkeypatch.setattr(rb.app.time, "perf_counter", lambda: now[0])

    def sleep(s):
        slept.append(s)
        now[0] += s
    monkeypatch.setattr(rb.app.time, "sleep", sleep)

    def frames(n, work=(.002, .005)):
        """When each of n frames was shown; they take turns at how long they take."""
        at = []
        for i in range(n):
            now[0] += work[i % len(work)]
            app.hold()
            at.append(now[0])
        return at

    class Screen:
        refresh = 120
    app.screen = Screen()
    frames(5)
    assert not slept and app.rate() == 120                  # no limit: the screen sets the pace
    app.cfg["max_fps"] = 120
    frames(5)
    assert not slept and app.rate() == 120                  # nor does a limit the screen doesn't go over
    app.cfg["max_fps"] = 60                                 # counts at once
    at = frames(61)
    assert app.rate() == 60 and abs(at[-1] - at[1] - 59 / 60) < 1e-6
    assert all(abs(b - a - 1 / 60) < 1e-6 for a, b in zip(at[1:], at[2:]))
    now[0] += 30                                            # after a rest: at once, with no frames to catch up on
    del slept[:]
    first, *rest = frames(4)
    assert len(slept) == 3 and rest[0] - first > 1 / 61
    Screen.refresh = 0                                      # a screen that doesn't say: the limit still holds
    assert app.rate() == 60
    app.screen, app.fps = None, 30                          # 4K on the processor: its own 30 is the lower one
    del slept[:]
    frames(3)
    assert not slept and app.rate() == 30
