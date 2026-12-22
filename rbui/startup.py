"""Start-up chores: markers, registering with ES, memory budgets, malloc tuning."""
import atexit
import fcntl
import gc
import os
import sys
import threading
import time

import pygame
import rommlib
from rommlib import tr as _
from rbui import APP_DIR, APP_NAME, draw, gpu
from rbui.theme import H, W


def read_marker(name):
    """A one-line marker file in the data folder (None if there's none)."""
    try:
        with open(os.path.join(rommlib.DATA_DIR, name)) as f:
            return f.read().strip()
    except OSError:
        return None


def write_marker(name, value):
    """Write it whole or not at all; a full disk only means it's written next time."""
    try:
        rommlib.atomic_write_text(os.path.join(rommlib.DATA_DIR, name), value)
        return True
    except OSError as e:
        rommlib.log("marker %s: %s" % (name, e.__class__.__name__))
        return False


def register_self():
    """Queue our own ES gamelist entry (name, icon, developer, release date)
    for the post-exit merge, so the pygame system lists the app by name, not a
    folder. Re-queued whenever the version changes, so ES stays current.
    Never stops the app from starting (a full disk: tried again next start)."""
    if read_marker(".registered") == rommlib.VERSION_LABEL:
        return
    import calendar
    rel = calendar.timegm(time.strptime(rommlib.RELEASE_DATE, "%Y-%m-%d")) * 1000
    entry = {"system": "pygame", "paths": [os.path.join(APP_DIR, "rommbrowser.pygame")],
             "name": APP_NAME,
             "desc": "Browse and search your RomM library with a controller and download games "
                     "straight into this box's roms folders. v%s · %s" % (rommlib.VERSION, rommlib.PROJECT_URL),
             "genres": ["Utility"], "developer": rommlib.AUTHOR, "publisher": rommlib.AUTHOR,
             "players": "1", "releasedate": rel,
             "image_local": os.path.join(APP_DIR, "icon.png")}
    try:
        rommlib.append_gamelist(entry)
    except OSError as e:
        rommlib.log("register: %s" % e.__class__.__name__)
        return
    write_marker(".registered", rommlib.VERSION_LABEL)


def fit_memory_budgets():
    """A box with under 3 GB of RAM keeps half as much text and covers in memory."""
    ram = rommlib.total_ram()
    if ram and ram < 3 << 30:
        draw.TEXT_BUDGET, draw.COVER_BUDGET = 32 << 20, 32 << 20
        gpu.BUDGET = 64 << 20


def open_display(on_gpu=None):
    """The app's fullscreen window: drawn to by the GPU (gpu.GpuScreen) when there's one and Settings
    doesn't say otherwise, else pygame's display Surface. A driver can take the app down with it,
    before a frame is ever seen: after gpu.TRIES such starts in a row the GPU is left alone, until
    the next version or until it's turned off and on again."""
    if on_gpu is None:
        on_gpu = rommlib.load_config()["gpu"]
    if on_gpu:
        version, _, n = (read_marker(gpu.TRY_MARK) or "").rpartition(" ")
        n = int(n) if version == rommlib.VERSION_LABEL and n.isdigit() else 0
        if n >= gpu.TRIES:
            rommlib.log("gpu: the last %d starts with it never showed a picture: drawing on the CPU" % n)
        elif write_marker(gpu.TRY_MARK, "%s %d" % (rommlib.VERSION_LABEL, n + 1)):
            screen = gpu.open_gpu(APP_NAME)
            if screen:
                return screen
            gpu_works()                         # it said no: nothing to be careful about
    try:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    except pygame.error:
        screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption(APP_NAME)
    return screen


def gpu_works():
    """This start got as far as showing frames (or never used the GPU)."""
    try:
        os.remove(os.path.join(rommlib.DATA_DIR, gpu.TRY_MARK))
    except OSError:
        pass


def tame_malloc():
    """glibc gives each thread its own heap (up to 8 per core) and keeps what's
    freed: with a dozen cover threads decoding images, the app's memory only
    ever grew (~200 MB more at 4K on a 2 GB box). Two heaps, and freed memory
    handed back to the system every 30 s. Best effort: not glibc, no change."""
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.mallopt(-8, 2)                        # M_ARENA_MAX
        malloc_trim = libc.malloc_trim
    except (ImportError, OSError, AttributeError):
        return

    def trim():
        while True:
            time.sleep(30)
            malloc_trim(0)
    threading.Thread(target=trim, daemon=True, name="malloc-trim").start()


SWITCH = 0.001                 # s a thread runs on when another wants its turn (Python's own: 5 ms)


def smooth_frames():
    """The thread that draws gets Python back within a millisecond from one that reads a listing or a
    cover, instead of five, several times a frame. And what's there once the app has started (its
    modules: tens of thousands of objects, there for good) is left out of the garbage collector's
    rounds, which stop everything while they last; those come less often, too: next to nothing the app
    makes needs them. Called once, before the main loop."""
    sys.setswitchinterval(SWITCH)
    gc.freeze()
    gc.set_threshold(5000, 10, 50)


# After an update (or going back) the app starts again as the version now in its folder. It does
# not quit and have EmulationStation start it: on some boxes (Batocera 44, labwc, NVIDIA:
# 2026-12-16 and 2026-12-21) ES taking the screen back for those few seconds left it stalled in
# the driver with its window dropped, a black screen until ES was restarted. So the process ES is
# waiting on stays: closed down as for any exit, it becomes the new version (exec: the same pid,
# the command and environment Batocera started it with). ES never sees its game end.
# The version that does this is the one running when the update is installed.
THREADS_WAIT = 10              # s given to threads Python would wait for at a normal exit


def _close_for_exec():
    """What a normal exit of the interpreter does and exec doesn't: threads that are waited for,
    the atexit work (installed.json and the queue folded, a running check stopped), what's
    written to stdout; and no open file is handed to the new version (locks go with them)."""
    end = time.monotonic() + THREADS_WAIT
    for t in threading.enumerate():
        if t is not threading.current_thread() and not t.daemon:
            t.join(max(0, end - time.monotonic()))
    atexit._run_exitfuncs()
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except (OSError, ValueError, AttributeError):
            pass
    try:
        fds = [int(n) for n in os.listdir("/proc/self/fd")]
    except (OSError, ValueError):
        fds = []
    for fd in fds:
        if fd > 2:
            try:
                fcntl.fcntl(fd, fcntl.F_SETFD, fcntl.fcntl(fd, fcntl.F_GETFD) | fcntl.FD_CLOEXEC)
            except OSError:
                pass


def restart_in_place(version, env, cwd=None, argv=None):
    """The closed app becomes the version now in its folder (see above). Called last, by the
    entry point: the window is closed and the app's lock let go. env, cwd: as the app was started.
    It only returns when the restart couldn't be made: then EmulationStation is asked to open the
    app once this one has quit, as before (rommlib.relaunch_when_closed), and says so."""
    argv = list(argv or getattr(sys, "orig_argv", None) or [sys.executable] + sys.argv)
    rommlib.log("UPDATE restarting in place as v%s (pid %d)" % (version, os.getpid()))
    try:
        if not sys.executable:
            raise OSError("no interpreter path")
        _close_for_exec()
        if cwd:
            try:
                os.chdir(cwd)                       # the app folder was swapped: the new one, by its path
            except OSError:
                pass
        os.execve(sys.executable, argv, env)
    except OSError as e:
        rommlib.log("UPDATE no restart in place (%s): EmulationStation is asked to open the app again" % e)
    back = rommlib.relaunch_when_closed(python="/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None)
    rommlib.es_notify((_("%(app)s is now v%(version)s. Opening it again…") if back else
                       _("%(app)s is now v%(version)s. Open it again from Pygame.")) % {"app": APP_NAME, "version": version})
