"""The frame counter (Settings, Performance) and the profiler behind it: how long frames take, and where the
time goes. Perf.frame() is told about every frame; overlay() draws what "frame_counter" asks for."""
import cProfile
import io
import os
import pstats
import time
from collections import deque

import rommlib
from rommlib import tr as _
from rbui import theme
from rbui.draw import measure, rrect, text
from rbui.theme import H, S, W

KEEP = 1200                 # frames remembered (10 s at 120 a second)
SAY = 0.25                  # the counter's numbers change this often (seconds), so they can be read
TIMED, PROFILED = 5.0, 5.0  # a recording: this long timed as it is, then this long with Python's profiler on it
KEEP_FILES = 10             # recordings kept


def percentile(values, p):
    v = sorted(values)
    return v[min(len(v) - 1, int(len(v) * p))] if v else 0.0


class Perf:
    def __init__(self, app):
        self.app = app
        self.frames = deque(maxlen=KEEP)    # (when, interval, update, draw, show, shapes), seconds
        self.resting = False
        self.said, self.lines = 0.0, []
        self.rec = None                     # {"start", "phase", "frames", "prof"} while recording

    @property
    def mode(self):
        return self.app.cfg["frame_counter"]

    @property
    def busy(self):
        """Keep the full frame rate on a still screen: what's measured would be the rest."""
        return self.rec is not None or self.mode == "profiler"

    def frame(self, interval, update, drawn, shown, ops, resting):
        """After a frame. interval: since the one before; the rest is what each part of it took."""
        now = time.perf_counter()
        self.resting = resting
        if not resting:
            self.frames.append((now, interval, update, drawn, shown, ops))
        if self.rec:
            self._recording(now)

    # ---- numbers
    def recent(self, seconds=1.0):
        since = time.perf_counter() - seconds
        out = []
        for f in reversed(self.frames):
            if f[0] < since:
                break
            out.append(f)
        return out

    @staticmethod
    def stats(frames):
        """What a run of frames came to (times in ms)."""
        if not frames:
            return None
        total = sum(f[1] for f in frames)
        mean = lambda i: 1000 * sum(f[i] for f in frames) / len(frames)  # noqa: E731
        work = [f[2] + f[3] for f in frames]
        return {"frames": len(frames), "fps": len(frames) / total if total else 0.0,
                "p50": 1000 * percentile([f[1] for f in frames], .5), "p99": 1000 * percentile([f[1] for f in frames], .99),
                "update": mean(2), "draw": mean(3), "show": mean(4),
                "work": 1000 * sum(work) / len(work), "work99": 1000 * percentile(work, .99),
                "ops": frames[0][5]}

    def screen_line(self):
        """Who draws: "opengl, NVIDIA …, 3840x2160 at 120 Hz"."""
        s = self.app.screen
        if s is None:
            return "no screen"
        size = "%dx%d" % tuple(s.get_size())
        if not hasattr(s, "driver"):
            return "CPU, %s" % size
        return "%s%s, %s%s" % (s.driver, ", " + s.gl.split("/")[0] if s.gl else "", size,
                               " at %d Hz" % s.refresh if s.refresh else "")

    # ---- on screen
    WIDE = 400                  # the counter's widest line

    def overlay(self, c):
        if self.mode == "off" and not self.rec:
            return
        f, now = self.app.fonts, time.perf_counter()
        if now - self.said >= SAY:
            self.said = now
            self.lines = self._lines()
        lines, graph = self.lines, self.mode == "profiler"
        w = min(self.WIDE, max([measure(f.tiny, ln) for ln in lines] + [240 if graph else 0])) + 20
        h = 20 * len(lines) + 10 + (48 if graph else 0)
        x, y = W - w - 12, H - 54 - h
        rrect(c, theme.BG2, (x, y, w, h), 8)
        rrect(c, theme.LINE, (x, y, w, h), 8, 1)
        for i, ln in enumerate(lines):
            text(c, f.tiny, ln, (x + 10, y + 5 + 20 * i), theme.TEXT if i == 0 else theme.DIM, maxw=self.WIDE)
        if graph:
            self._graph(c, x + 10, y + h - 8, 40)

    def _lines(self):
        s = self.stats(self.recent())
        left = max(0, round(self.rec["start"] + TIMED + PROFILED - time.perf_counter())) if self.rec else None
        if self.resting or not s:
            return [_("At rest: nothing moves") if left is None else _("Recording, %d s left") % left]
        out = ["%.0f fps" % s["fps"] if left is None else _("Recording, %(seconds)d s left, %(fps).0f fps") % {"seconds": left, "fps": s["fps"]}]
        if self.mode == "profiler":
            out += ["frame %.1f ms, slowest 1%% %.1f" % (s["p50"], s["p99"]),
                    "update %.1f  draw %.1f  show %.1f ms" % (s["update"], s["draw"], s["show"])]
            scr = self.app.screen
            if hasattr(scr, "textures"):
                t = scr.textures
                out.append("%d shapes, %d textures, %d MB" % (s["ops"], len(t.kept), t.bytes >> 20))
            who, _sep, size = self.screen_line().rpartition(", ")
            out += [size, who]
        return out

    def _graph(self, c, x, bottom, high):
        """The last 120 frames' work (update and draw) as bars, the line what one frame may take."""
        rate = self.app.rate() or 60
        full = 2.0 / rate                                       # the graph's height: two frames' time
        for i, f in enumerate(list(self.frames)[-120:]):
            took = f[2] + f[3]
            h = max(1, S(high * min(1.0, took / full)))
            c.fill(theme.GREEN if took <= full / 2 else theme.AMBER if took <= full else theme.RED,
                   (S(x + i * 2), S(bottom) - h, max(1, S(1.5)), h))
        c.fill(theme.DIM, (S(x), S(bottom - high / 2), S(240), max(1, S(0.5))))

    # ---- recording
    def record(self):
        """Time the next seconds, then profile as many more, and write what came of it."""
        if self.rec:
            return False
        self.rec = {"start": time.perf_counter(), "frames": [], "prof": None}
        return True

    def _recording(self, now):
        r, t = self.rec, now - self.rec["start"]
        if t < TIMED:
            r["frames"].append(self.frames[-1] if self.frames else None)
        elif r["prof"] is None:
            r["prof"] = cProfile.Profile()
            try:
                r["prof"].enable()
            except ValueError:                  # another profiler runs already
                self.rec = None
                self.app.toast(_("Another profiler is running"), theme.AMBER)
        elif t >= TIMED + PROFILED:
            self._stop()

    def _stop(self):
        r, self.rec = self.rec, None
        r["prof"].disable()
        try:
            path = self._write(r)
        except OSError as e:
            rommlib.log("profile: %s" % e)
            self.app.toast(_("Couldn't write the profile"), theme.RED)
            return
        rommlib.log("profile: %s" % path)
        self.app.toast(_("Profile saved: %s") % path, theme.GREEN)

    def report(self, r):
        s = self.stats([f for f in r["frames"] if f])
        out = io.StringIO()
        out.write("%s %s\n%s\n" % ("RomM-o-Cera", rommlib.VERSION_LABEL, self.screen_line()))
        if s:
            out.write("\n%d frames in %.0f s: %.1f fps\nframe   %.2f ms (median), %.2f (slowest 1%%)\n"
                      "update  %.2f ms\ndraw    %.2f ms\nshow    %.2f ms (waits for the screen, or the Frame rate limit)\n"
                      "update + draw: %.2f ms, slowest 1%% %.2f: enough for %d fps\n%d shapes a frame\n" % (
                          s["frames"], TIMED, s["fps"], s["p50"], s["p99"], s["update"], s["draw"], s["show"],
                          s["work"], s["work99"], 1000 / max(s["work"], .01), s["ops"]))
        out.write("\nPython's profiler, the %d s after that (it slows the app down itself):\n" % PROFILED)
        for order in ("tottime", "cumulative"):
            pstats.Stats(r["prof"], stream=out).strip_dirs().sort_stats(order).print_stats(40)
        return out.getvalue()

    def _write(self, r):
        d = os.path.join(rommlib.DATA_DIR, "profiles")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, time.strftime("profile-%Y%m%d-%H%M%S.txt"))
        rommlib.atomic_write_text(path, self.report(r))
        for old in sorted(n for n in os.listdir(d) if n.startswith("profile-"))[:-KEEP_FILES]:
            os.remove(os.path.join(d, old))
        return path
