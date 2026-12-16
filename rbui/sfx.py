"""The UI's sounds."""
import io
import math
import random
import struct
import wave

import pygame
import rommlib
from rommlib import N_


# A sound: (notes in Hz, ms per note, peak amplitude, wave[, decay]). decay is how fast a note
# dies away (5: gone by its end; lower rings on, higher is a tick).
CLASSIC = {
    "move": ((1046,), 26, 0.09, "sine"),
    "page": ((784, 988), 22, 0.10, "sine"),
    "ok": ((784, 1175), 42, 0.14, "sine"),
    "back": ((1175, 784), 42, 0.12, "sine"),
    "toggle": ((988,), 40, 0.12, "sine"),
    "deny": ((196, 185), 70, 0.14, "triangle"),
    "queued": ((659, 880), 55, 0.13, "sine"),
    "done": ((523, 659, 784, 1046), 70, 0.12, "sine"),
    "reveal": ((659, 784, 988, 1319), 34, 0.12, "sine"),
}
# Sound style (config sound_style, rommlib.SOUND_STYLES): its name in Settings, and its sounds.
# A sound a style leaves out is Classic's. Classic is what the app always sounded like, and
# never changes: a box that doesn't pick a style hears no difference.
STYLES = {
    "classic": (N_("Classic"), CLASSIC),
    "arcade": (N_("Arcade"), {                        # square and pulse waves: an 8-bit cabinet
        "move": ((1319,), 18, 0.113, "pulse"),
        "page": ((988, 1319), 16, 0.116, "pulse"),
        "ok": ((988, 1480), 34, 0.086, "square"),
        "back": ((1480, 988), 34, 0.074, "square"),
        "toggle": ((1175,), 30, 0.079, "square"),
        "deny": ((147, 139), 70, 0.082, "square"),
        "queued": ((659, 988), 50, 0.074, "square"),
        "done": ((523, 659, 784, 1046, 1319), 48, 0.071, "square"),
        "reveal": ((659, 784, 988, 1319, 1568), 28, 0.114, "pulse"),
    }),
    "wood": (N_("Wood"), {                            # a knock with a falling pitch: wooden blocks
        "move": ((620,), 30, 0.111, "tock", 7),
        "page": ((520, 700), 26, 0.11, "tock", 7),
        "ok": ((520, 780), 40, 0.177, "tock", 6),
        "back": ((780, 520), 40, 0.148, "tock", 6),
        "toggle": ((660,), 40, 0.148, "tock", 6),
        "deny": ((170, 150), 70, 0.139, "tock", 5),
        "queued": ((523, 698), 60, 0.127, "tock", 5),
        "done": ((523, 659, 784, 1046), 75, 0.106, "tock", 5),
        "reveal": ((659, 784, 988, 1319), 40, 0.112, "tock", 6),
    }),
    "glass": (N_("Glass"), {                          # bell tones that ring on: a music box
        "move": ((2093,), 70, 0.073, "bell", 6),
        "page": ((1568, 2093), 50, 0.074, "bell", 5),
        "ok": ((1568, 2349), 90, 0.105, "bell", 4),
        "back": ((2349, 1568), 90, 0.09, "bell", 4),
        "toggle": ((1976,), 110, 0.089, "bell", 5),
        "deny": ((392, 370), 110, 0.066, "bell", 4),
        "queued": ((1319, 1760), 120, 0.084, "bell", 3.5),
        "done": ((1046, 1319, 1568, 2093), 130, 0.078, "bell", 3),
        "reveal": ((1319, 1568, 1976, 2637), 70, 0.075, "bell", 3),
    }),
    "deep": (N_("Deep"), {                            # low, round tones: a living-room console's menu
        "move": ((330,), 38, 0.182, "warm"),
        "page": ((262, 330), 30, 0.221, "warm"),
        "ok": ((330, 494), 60, 0.208, "warm", 4),
        "back": ((494, 330), 60, 0.178, "warm", 4),
        "toggle": ((392,), 55, 0.217, "warm"),
        "deny": ((131, 123), 90, 0.234, "warm", 4),
        "queued": ((330, 440), 80, 0.185, "warm", 4),
        "done": ((262, 330, 392, 523), 100, 0.162, "warm", 3.5),
        "reveal": ((330, 392, 494, 659), 50, 0.155, "warm", 4),
    }),
    "laser": (N_("Laser"), {                          # each note slides to the next: science-fiction chirps
        "move": ((1500, 2000), 24, 0.077, "chirp"),
        "page": ((1000, 1800), 34, 0.085, "chirp"),
        "ok": ((700, 1900), 60, 0.132, "chirp", 4),
        "back": ((1900, 700), 60, 0.092, "chirp", 4),
        "toggle": ((1200, 1500), 40, 0.1, "chirp"),
        "deny": ((320, 110), 130, 0.083, "chirp", 3),
        "queued": ((600, 1200, 900, 1800), 45, 0.092, "chirp", 3),
        "done": ((500, 1000, 750, 1500, 1000, 2000), 55, 0.1, "chirp", 3),
        "reveal": ((400, 2400), 170, 0.072, "chirp", 2.5),
    }),
}


TOP_HZ = 9000        # a square or pulse wave's harmonics stop here: above it they'd fold back as hiss


def _saw(cyc, hz):
    """A sawtooth from its harmonics up to TOP_HZ."""
    return sum(math.sin(2 * math.pi * k * cyc) / k * (1 if k % 2 else -1)
               for k in range(1, max(2, min(40, int(TOP_HZ / hz)) + 1))) * 2 / math.pi


def _voice(kind):
    """A wave's shape: fn(cycles so far, its pitch in Hz) -> about -1..1."""
    tau = 2 * math.pi
    if kind == "square":
        return lambda cyc, hz: _saw(cyc, hz) - _saw(cyc + 0.5, hz)
    if kind == "pulse":                             # a quarter on, three off: thinner than a square
        return lambda cyc, hz: (_saw(cyc, hz) - _saw(cyc + 0.25, hz)) / 1.5
    if kind == "bell":                              # a struck bar's partials
        return lambda cyc, hz: (math.sin(tau * cyc) + 0.5 * math.sin(tau * 2.76 * cyc)
                                + 0.25 * math.sin(tau * 5.4 * cyc)) / 1.75
    if kind == "warm":
        return lambda cyc, hz: (math.sin(tau * cyc) + 0.4 * math.sin(tau * 2 * cyc)
                                + 0.15 * math.sin(tau * 3 * cyc)) / 1.55
    return lambda cyc, hz: math.sin(tau * cyc)


class Sfx:
    """Small UI sounds, synthesised at start-up (no audio files): short notes
    with a fast attack and exponential decay, in the chosen style. Every
    failure is silent — a box without audio just stays quiet."""
    SPEC = CLASSIC
    LEVEL = {"normal": 1.0, "quiet": 0.4, "off": 0.0}

    def __init__(self, level="normal", popup_level="normal", style="classic"):
        self.sounds, self.channels = {}, {}
        self.style = None
        self.set_level(level)
        self.set_popup_level(popup_level)
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(44100, -16, 2, 512)
            pygame.mixer.set_num_channels(max(8, len(self.SPEC)))
            for i, name in enumerate(self.SPEC):
                self.channels[name] = pygame.mixer.Channel(i)
            self.ready = True
        except Exception as e:                 # no audio device, no mixer: stay silent
            rommlib.log("sound off: %s" % e.__class__.__name__)
            self.ready = False
        self.set_style(style)

    @staticmethod
    def spec(style):
        """A style's sounds, each of Classic's names in it; a style the app doesn't have is Classic."""
        return dict(CLASSIC, **STYLES.get(style, STYLES["classic"])[1])

    def set_style(self, style):
        """Sound style: makes that style's sounds. One it can't make leaves the sounds as they were."""
        style = style if style in STYLES else "classic"
        if style == self.style or not self.ready:
            return
        try:
            self.sounds = {name: pygame.mixer.Sound(file=self._wav(*spec))
                           for name, spec in self.spec(style).items()}
            self.style = style
        except Exception as e:
            rommlib.log("sound off: %s" % e.__class__.__name__)

    @staticmethod
    def _samples(notes, ms, amp, wave_kind, decay=5.0, rate=44100):
        n = int(rate * ms / 1000)
        out = []
        if wave_kind in ("sine", "triangle"):       # Classic's: these lines never change (a test has their bytes)
            for k, f in enumerate(notes):
                for i in range(n):
                    t = i / rate
                    ph = (f * t) % 1.0
                    v = math.sin(2 * math.pi * ph) if wave_kind == "sine" else (4 * abs(ph - 0.5) - 1)
                    env = min(1.0, i / (rate * 0.002)) * math.exp(-decay * i / n)   # 2 ms attack, decay
                    out.append(int(32767 * amp * env * v))
            return out
        rnd = random.Random(len(notes) * 1000 + ms)   # the same knock every start
        if wave_kind == "chirp":                    # each note slides to the next one; the last is only where it ends
            notes = list(zip(notes[::2], notes[1::2])) if len(notes) > 2 else [tuple(notes)]
        voice = _voice(wave_kind)
        fade = min(n // 4, int(rate * 0.004))       # a note ends at nothing: no click before the next one
        for f in notes:
            cyc, hiss, soft = 0.0, 0.0, 0.0
            for i in range(n):
                t = i / rate
                env = min(1.0, i / (rate * 0.002)) * math.exp(-decay * i / n) * min(1.0, (n - 1 - i) / fade)
                if wave_kind == "chirp":
                    hz = f[0] * (f[1] / f[0]) ** (i / n)
                elif wave_kind == "tock":           # the pitch falls in the first few ms, as a knock's does
                    hz = f * (1 + 0.6 * math.exp(-t * 260))
                else:
                    hz = f
                cyc += hz / rate
                v = voice(cyc, hz)
                if wave_kind == "tock" and t < 0.004:   # and the knock itself: 4 ms of dull noise, dying away
                    hiss += 0.3 * (rnd.uniform(-1, 1) - hiss)
                    soft += 0.3 * (hiss - soft)
                    v += 2.5 * soft * (1 - t / 0.004)
                out.append(int(32767 * amp * env * v))
        return out

    @classmethod
    def _wav(cls, notes, ms, amp, wave_kind, decay=5.0, rate=44100):
        out = cls._samples(notes, ms, amp, wave_kind, decay, rate)
        tail = int(rate * 0.01)                 # 10 ms of silence: no click at the end
        out += [0] * tail
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(struct.pack("<%dh" % len(out), *out))
        buf.seek(0)
        return buf

    def set_level(self, level):
        """The clicks as you browse (Sounds)."""
        self.level = self.LEVEL.get(level, 1.0)

    def set_popup_level(self, level):
        """A popup's chime (Popup sounds), apart from the clicks."""
        self.popup_level = self.LEVEL.get(level, 1.0)

    def play(self, name, popup=False):
        snd = self.sounds.get(name)
        level = self.popup_level if popup else self.level
        if not snd or not level:
            return
        try:
            snd.set_volume(level)
            self.channels[name].play(snd)        # one channel per sound: repeats restart, never pile up
        except Exception:
            pass


SOUND_FOR = {"up": "move", "down": "move", "left": "move", "right": "move",
             "l1": "page", "r1": "page", "l2": "page", "r2": "page",
             "ok": "ok", "x": "ok", "y": "ok", "start": "ok", "select": "ok", "back": "back"}
