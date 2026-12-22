#!/usr/bin/env python3
"""How fast the app draws, on a real screen: goes through the main screens as a player holding a button
would, and prints how long the frames of each took.

  python tools/bench.py [--cpu] [--no-vsync] [--seconds 3] [--window 1280x720] [--profile] [--shot out.png]

Uses tools/mock_romm.py's library and a throwaway data folder: no RomM, nothing of the box's touched.
On a Batocera box: DISPLAY=:0 XDG_RUNTIME_DIR=/var/run WAYLAND_DISPLAY=wayland-0 python3 tools/bench.py
(it covers whatever is on the screen until it's done). --no-vsync says how fast it could go."""
import argparse
import cProfile
import os
import pstats
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser()
ap.add_argument("--cpu", action="store_true", help="draw on the CPU, as without a GPU (at its own frame rate cap)")
ap.add_argument("--no-vsync", action="store_true", help="don't wait for the screen")
ap.add_argument("--seconds", type=float, default=3)
ap.add_argument("--finish", action="store_true",
                help="wait for the GPU to be done with each frame (a box without a screen: SDL_VIDEODRIVER=offscreen)")
ap.add_argument("--download", action="store_true",
                help="download meanwhile, as the app does in a thread, and say how fast that went")
ap.add_argument("--limit", type=int, default=0, help="the Frame rate limit (max_fps)")
ap.add_argument("--rest", action="store_true", help="let a still screen rest, as the app does")
ap.add_argument("--window", default="", help="WxH: a window instead of the whole screen")
ap.add_argument("--profile", action="store_true", help="Python's profiler over all of it (slows it down)")
ap.add_argument("--overlay", action="store_true", help="the app's own frame counter, with its details")
ap.add_argument("--shot", default="", help="save the last screen as a PNG")
args = ap.parse_args()

work = tempfile.mkdtemp(prefix="rb-bench-")
for var, name in (("DATA", "data"), ("ROMS", "roms"), ("TOOLS", "tools")):
    os.environ["ROMM_BROWSER_" + var] = os.path.join(work, name)
os.makedirs(os.path.join(work, "data"))
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ["SDL_AUDIODRIVER"] = "dummy"
if args.no_vsync:                                  # (Batocera's launcher may have it set: the hint wins)
    os.environ["SDL_RENDER_VSYNC"] = "0"
sys.path.insert(0, APP)
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
mock = subprocess.Popen([sys.executable, os.path.join(APP, "tools", "mock_romm.py"), "--port", str(port),
                         "--collections", "150"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
os.environ["ROMM_URL"] = "http://127.0.0.1:%d" % port
os.environ["ROMM_TOKEN"] = "demo"
os.environ["ROMM_BROWSER_GITHUB_API"] = os.environ["ROMM_URL"]

import pygame  # noqa: E402
import requests  # noqa: E402
import rommlib  # noqa: E402
from rbui import app as app_module, gpu  # noqa: E402
from rbui.app import App  # noqa: E402
from rbui.screens.games import GameListScreen  # noqa: E402
from rbui.screens.settings import SettingsScreen  # noqa: E402
from rbui.startup import fit_memory_budgets, open_display  # noqa: E402

for _ in range(100):
    try:
        if requests.get(os.environ["ROMM_URL"] + "/api/platforms", timeout=1).ok:
            break
    except requests.RequestException:
        time.sleep(0.1)

fit_memory_budgets()
pygame.init()
pygame.mouse.set_visible(False)
size = tuple(int(v) for v in args.window.split("x")) if args.window else None
screen = None if args.cpu else gpu.open_gpu("bench", size, vsync=not args.no_vsync)
if screen is None:
    screen = pygame.display.set_mode(size) if size else open_display(on_gpu=False)
if args.finish and isinstance(screen, gpu.GpuScreen):
    present = screen.present

    def finished(bg, flip=True):
        present(bg, flip=False)
        screen.renderer.to_surface(area=pygame.Rect(0, 0, 1, 1))       # reading a pixel waits for all of it
        screen.renderer.present()
    screen.present = finished
app = App(screen, headless=True)
app.live = True                     # (what is drawn from the disk is remembered, as for a player)
app.cfg["max_fps"] = args.limit
if args.rest:
    app_module.Rest = lambda on, made=app_module.Rest: made()
app.cfg["frame_counter"] = "profiler" if args.overlay else "off"
if args.no_vsync:
    app.fps = 0


def big():
    """The platform with the most games."""
    return max(app.platforms, key=lambda p: p["rom_count"])


def home():
    del app.stack[1:]
    app.modal = None


def games(view=None):
    home()
    app.push(GameListScreen(app, "Games", platform=big()))


def settings():
    home()
    app.push(SettingsScreen(app))


SERVE = r"""
import socket
s = socket.create_server(("127.0.0.1", 0)); print(s.getsockname()[1], flush=True)
c, _ = s.accept(); c.recv(65536); c.sendall(b"HTTP/1.0 200 OK\r\n\r\n"); z = bytes(1 << 20)
while True:
    c.sendall(z)
"""
pulled, pull_from = [0], []


def pull(port):
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        while True:
            pulled[0] += len(s.recv(1 << 14))       # HTTPS comes in 16 KB records, each read on its own


if args.download:
    server = subprocess.Popen([sys.executable, "-c", SERVE], stdout=subprocess.PIPE)
    threading.Thread(target=pull, args=(int(server.stdout.readline()),), daemon=True).start()
    pull_from += [time.perf_counter(), pulled[0]]


# (name, how to get there, the button held meanwhile)
SCENES = [("home", home, "right"), ("game list, still", games, None), ("game list, scrolling", games, "down"),
          ("game list, page by page", games, "r1"), ("game page", lambda: (games(), app.dispatch("ok")), None),
          ("menu over a list", lambda: (games(), app.dispatch("x")), "down"), ("settings", settings, "down")]
SETTLE, EVERY = 1.5, 0.06
state = {"i": -1, "until": 0.0, "from": 0.0, "press": 0.0, "cpu": None}
out, prof = [], cProfile.Profile() if args.profile else None


def step(a):
    now = time.perf_counter()
    if not app.loaded:
        return []
    if now >= state["until"]:
        if state["i"] >= 0:
            s = app.perf.stats([f for f in app.perf.frames if f[0] >= state["from"]])
            cpu = 100 * (time.process_time() - state["cpu"][1]) / (now - state["cpu"][0]) if state["cpu"] else 0
            out.append((SCENES[state["i"]][0], s, cpu, app.perf.resting))
        state["i"] += 1
        if state["i"] >= len(SCENES):
            app.running = False
            return []
        SCENES[state["i"]][1]()
        state.update(until=now + SETTLE + args.seconds, **{"from": now + SETTLE})
        state["cpu"] = None
        app.perf.frames.clear()
    if state["cpu"] is None and now >= state["from"]:
        state["cpu"] = (now, time.process_time())
    held = SCENES[state["i"]][2]
    if held and now >= state["press"]:
        state["press"] = now + EVERY
        return [held]
    return []


try:
    if prof:
        prof.enable()
    app.run(step)
    if prof:
        prof.disable()
    print("%s, Python %s, pygame %s, SDL %s" % (app.perf.screen_line(), sys.version.split()[0], pygame.version.ver,
                                                ".".join(map(str, pygame.get_sdl_version()))))
    print("%-26s %7s %8s %8s | %7s %7s %7s | %9s %7s %5s" % ("ms a frame", "fps", "median", "slow 1%", "update", "draw",
                                                         "show", "work 1%", "shapes", "core"))
    for name, s, cpu, resting in out:
        if resting or not s:
            print("%-26s at rest, %.0f%% of a core" % (name, cpu))
        else:
            print("%-26s %7.1f %8.2f %8.2f | %7.2f %7.2f %7.2f | %9.2f %7d %4.0f%%" % (
                name, s["fps"], s["p50"], s["p99"], s["update"], s["draw"], s["show"], s["work99"], s["ops"], cpu))
    if args.download:
        print("downloaded meanwhile: %.0f MB/s" % ((pulled[0] - pull_from[1]) / 1e6 / (time.perf_counter() - pull_from[0])))
        server.kill()
    if args.shot:
        app.draw()
        app.perf.overlay(app.canvas)
        if isinstance(screen, gpu.GpuScreen):
            screen.present((0, 0, 0), flip=False)
            pygame.image.save(screen.renderer.to_surface(), args.shot)
        else:
            pygame.image.save(app.canvas, args.shot)
    if prof:
        pstats.Stats(prof).strip_dirs().sort_stats("tottime").print_stats(35)
except Exception:
    traceback.print_exc()
finally:
    mock.terminate()
    for ln in open(rommlib.LOG_PATH) if os.path.exists(rommlib.LOG_PATH) else ():
        if "gpu" in ln or "crash" in ln:
            print(ln.strip())
    sys.stdout.flush()
    shutil.rmtree(work, ignore_errors=True)
    os._exit(0)
