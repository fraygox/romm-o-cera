"""The App (screen stack, modal, toasts, the main loop, background work) and the cover loader."""
import atexit
import contextlib
import copy
import math
import os
import threading
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v
from rbui import APP_NAME, draw, gpu, pads, theme
from rbui.theme import apply_theme, FPS, H, ink_on, S, set_custom, T, W
from rbui.draw import (as_rgba, button_glyph, circle, COVER_DECODES, COVER_ENTRIES, cover_fit, fit_line, Fonts,
                       glyph_width, hline, marquee, measure, play_mark, rich_width, rom_title, rrect, shot_fit, surface_bytes, text)
from rbui.pads import FACE, style_from_names, theme_for, TOKEN_ACTION, TOKEN_BACK
from rbui.sfx import Sfx, SOUND_FOR
from rbui.ahead import Ahead
from rbui.aside import Asides
from rbui.found import Found
from rbui.convs import Conversions
from rbui.look import Looker
from rbui.perf import Perf
from rbui.player import Player, track_title
from rbui.input import Input
from rbui.screens.base import ListScreen
from rbui.screens.box_data import conversion_rows, work_label, work_note
from rbui.screens.home import HomeScreen
from rbui.screens.downloads import DownloadsScreen, RateMeter
from rbui.screens.jukebox import JukeboxScreen, TracksScreen
from rbui.screens.whatsnew import notes_at_start, WhatsNewScreen
from rbui.screens.welcome import WelcomeScreen, welcome_due, welcome_on_rejected
from rbui.modals import ActionMenu, BulkDownload, Confirm
from rbui.widgets.gamegrid import short_platform
from rbui.widgets.tiles import premade, trim_copies
from rbui.startup import gpu_works, open_display, read_marker, write_marker


# ------------------------------------------------------------------- app

COVER_RETRY = (5, 15, 60)       # seconds before a cover RomM couldn't send is asked for again


class CoverLoader:
    """Covers come in on up to WORKERS threads, the newest request first, so
    the screen you're looking at fills before rows you scrolled past. A request
    for a cover nobody has drawn for STALE seconds is dropped when its turn
    comes; drawing that game again asks again."""
    WORKERS, STALE = 12, 1.5
    instances = []              # every loader made (tests settle them between tests)

    def __init__(self, app, workers=None):
        CoverLoader.instances.append(self)
        self.workers = workers      # (None: WORKERS)
        self.app = app
        self.cv = threading.Condition()
        self.todo = []              # (rid, load, done, failed, dropped), newest last
        self.seen = {}              # rid -> when cover() last asked for it (drawn)
        self.busy = self.threads = 0

    def want(self, rid, load, done, failed, dropped, wanted):
        """wanted(): False once the app no longer waits for this request (the
        cover was evicted or the covers reset): it's then skipped silently."""
        with self.cv:
            self.todo.append((rid, load, done, failed, dropped, wanted))
            if self.threads < min(self.WORKERS if self.workers is None else self.workers, self.busy + len(self.todo)):
                self.threads += 1
                threading.Thread(target=self._work, daemon=True).start()
            self.cv.notify()

    def drawn(self, rid):
        now = self.seen[rid] = time.monotonic()
        if len(self.seen) > 2000:
            self.seen = {r: t for r, t in self.seen.items() if now - t < self.STALE}

    def settle(self, timeout=5):
        """Drop what's queued and wait for the requests already running."""
        end = time.monotonic() + timeout
        with self.cv:
            self.todo.clear()
            while self.busy and time.monotonic() < end:
                self.cv.wait(0.05)

    def pending(self):
        """Requests not finished yet (the screenshot harness waits for 0)."""
        with self.cv:
            return self.busy + len(self.todo)

    def run_one(self, wait=True):
        """Take the newest request and run it on this thread; False if there was none."""
        with self.cv:
            while not self.todo:
                if not wait:
                    return False
                self.cv.wait()
            rid, load, done, failed, dropped, wanted = self.todo.pop()
            self.busy += 1
        try:
            if not wanted():
                pass
            elif time.monotonic() - self.seen.get(rid, 0) > self.STALE:
                self.app.post(dropped)
            else:
                try:
                    res = load()
                except Exception as e:
                    if rid not in self.app.cover_retry:      # once, not every minute it stays down
                        rommlib.log("cover %s: %s" % (rid, e if isinstance(e, rommlib.RommError)
                                                      else e.__class__.__name__))
                    self.app.post(failed)
                else:
                    self.app.post(lambda: done(res))
        finally:
            with self.cv:
                self.busy -= 1
                self.cv.notify_all()
        return True

    def _work(self):
        while True:
            self.run_one()


class _Either:
    """Set when either of two threading.Events is: a sync stops when the app closes or when a newer one is asked for."""
    def __init__(self, a, b):
        self.a, self.b = a, b

    def is_set(self):
        return self.a.is_set() or self.b.is_set()


def kept_note(paths):
    """After a delete: a game folder that stays because it holds the owner's own files."""
    kept = [p for p in paths or [] if os.path.isdir(p)]
    if not kept:
        return ""
    return ". " + _("Its folder %s stays: it holds your own files") % os.path.relpath(kept[0], os.path.dirname(
        rommlib.ROMS_ROOT))


class Rest:
    """When the main loop may slow down: nothing came in (input, a background result) for a moment
    and nothing drawn moves by itself (draw.moving: a sliding title, a scrolling text). A screen
    whose numbers or bar follow a download is still in that sense: it's drawn FPS times a second
    instead of 60 or 120, which leaves a small box's processor to the download. The next press, or
    a background result, is back to the full rate at once; what's about to move, in time for it."""
    FPS = 8                 # frames a second while resting
    AFTER = 0.5             # seconds since the last thing that came in before it rests (over a held button's first repeat)

    def __init__(self, on=True):
        self.on, self.resting = on, False
        self.still = False      # resting at FPS: nothing on the screen moves
        self.wait = 0.0         # resting: seconds till the next frame is due
        self.until = 0.0

    def frame(self, busy, motion, rate=60):
        """After a frame is drawn. busy: something came in for it; motion: seconds till what it shows
        moves on by itself (draw.MOTION); rate: the frames a second it's drawn at otherwise."""
        if not self.on:
            return
        now = time.monotonic()
        if busy:
            self.until = now + self.AFTER
        self.wait = min(1.0 / self.FPS, motion)
        self.resting = now >= self.until and self.wait > 1.0 / (rate or 60)
        self.still = self.resting and motion >= 1.0 / self.FPS


class App:
    # systems whose converter needs a downloaded tool: a finished download there may fetch it
    TOOL_SYSTEMS = frozenset(s for c in rommlib.CONVERTERS if c.tool for s in c.systems)

    def __init__(self, screen, headless=False):
        self.use_screen(screen)
        self.scaled_covers = {}      # (rbui/widgets/tiles.py, with the two below)
        self.copies_due = set()      # big copies of covers being made in the background
        self.copies_failed = {}      # ones that couldn't be -> when they're tried again
        self.copy_took = {}          # kind of big copy -> seconds one took lately
        self.art_shown = None        # (game, copy's key, Surface): the big copy last drawn, up till the game's next is in
        self.tile_sizes = {}         # (kind, copy's key) -> (how it's made, when it was last drawn)
        self.details, self.detail_busy = {}, False     # RomM's full record per rom id (files, archive members)
        self.cfg = rommlib.load_config()
        theme.set_text_size(rommlib.text_size(self.cfg))
        self.fonts = Fonts()
        draw.FONTS["f"] = self.fonts
        self.targets, self.modal_from, self.ptr = [], 0, None
        self.last_tap = (0.0, None, (0, 0))     # the last tap that acted: when, on what, where
        self.tapped, self.ptr_later = False, []    # a tap acted since the last frame; events held back
        self.sfx = Sfx(*((self.cfg["sounds"], self.cfg["popup_sounds"], self.cfg["sound_style"])
                         if screen is not None else ("off", "off")))
        self.input = Input(self.cfg["swap_ab"])
        self.log_pads()
        self.make_custom_theme()
        apply_theme(self.theme_key())
        self.headless = headless
        self.api = rommlib.Api.from_config(self.cfg)
        self.api.cache_limit = rommlib.cache_limit_bytes(self.cfg)
        self.loaded = False
        self.fetched = False          # the platform list was asked for once (a 401 then opens Welcome)
        self.junk = None              # filename tags hidden by "Hide prototypes, demos & hacks"
        self.player_counts = None     # RomM's player count values (the Players filter), asked for on first use
        self.remote_busy = 0.0        # when the round of remote installs on its way (claim, look up, report) began; 0: none
        self.remote_at = 0.0          # when the next round is due (time.monotonic)
        self.remote_told = None       # (conn_gen, on) RomM was last told about taking installs
        self.remote_off = None        # the conn_gen RomM refused this box's claims for: no more till a reconnect
        self.tracked = rommlib.tracked_load()   # the collections kept on this box (romm/tracked.py), by tracked_key
        self.track_busy = 0.0         # when the round looking at them began; 0: none
        self.track_at = 0.0           # when the next one is due (time.monotonic)
        self.track_gen = None         # the conn_gen track_at was set for
        self.track_unsaved = []       # changes to what's kept that couldn't be saved: saved with the next (track_save)
        self.track_retry = 0.0        # when those are tried again by themselves (time.monotonic)
        self.track_lock = threading.Lock()       # held while they're written
        self.listener = None          # (conn_gen, rommlib.Push): the listener for games sent from RomM, when that's on
        self.play_busy = False        # a look at what was played here (play_sync_now) is under way
        self.backup_unscoped = False  # RomM doesn't let this token write saves (Back up my saves to RomM)
        self.backups = 0              # goes up as saves are sent: a game's page looks again
        self.scope_said = None        # the conn_gen a token that may not send saves or screenshots was last told of in
        self.shots_unscoped = False   # RomM doesn't let this token send screenshots (Send my screenshots to RomM)
        self.play_unscoped = False    # RomM doesn't let this token write game data: Settings says to pair again
        self.recs = None              # Recommended for you: [(rom, why, seed name)], [] when RomM has none (Home asks once)
        self.conn_gen = 0             # bumped on every reconnect: per-server data from before it is dropped
        self.onbox = rommlib.OnBox()  # which RomM games are on this box (romm/onbox.py), kept true by onbox_tick
        self.onbox_gen = None         # the conn_gen it is for
        self.onbox_at = 0.0           # when its next look is due (time.monotonic)
        self.onbox_busy = False       # a look is under way
        self.onbox_hold = 0.0         # no look before this (RomM failed the last one)
        self.rating_order = None      # RomM's order of metadata sources (its preferred first); None: not known, RomM's default
        self.music_total = None       # tracks in RomM's jukebox (Home shows Music when there are any); None: not asked yet
        # menu music: the sync in the background and what the last one did (the Music screen shows it)
        self.music = {"busy": False, "done": 0, "total": 0, "again": False, "stop": threading.Event(),
                      "result": rommlib.music_status()["last"]}
        self.music_stop = threading.Event()
        self.player = Player(self)    # what's playing in the app (Music, Play music)
        self.update_tag = None
        self.library = rommlib.Library()
        self.downloader = rommlib.Downloader(self.api, self.library, self.cfg)
        self.platforms = []          # mapped platforms only
        self.platform_by_id = {}
        self.unmapped = []
        self.stack = []
        self.toasts = []
        self.work = None                 # a batch in the background (deleting many games): box_data.work_begin
        self.when_idle = None            # what waits for that batch to stop (closing the app): after_batch
        self.modal = None
        self.events_from_threads = []
        self.lock = threading.Lock()
        self.covers = {}             # rom_id -> Surface | "loading" | None
        self.cover_bytes = 0         # what the covers' Surfaces take (trim_covers keeps it in budget)
        self.big_picture = None      # (screen, shot, Surface, final): the one screen-sized picture held (hold_picture)
        self.cover_order = []
        self.cover_req = {}          # rom_id -> the request the app waits for (stale ones are ignored)
        self.also = {}               # rom_id -> (its detail record or None, its other versions' names): versions.also
        self.cover_retry = {}        # rom_id -> (monotonic time to ask again, failures): RomM was busy
        self.cover_loader = CoverLoader(self)
        self.painter = CoverLoader(self, workers=1)      # makes the big copies (tiles.art_variant)
        self.found = Found(self)     # which of RomM's games the ones from elsewhere are (rbui/found.py)
        self.ahead = Ahead(self)     # fetches the artwork of the games next to the focus (rbui/ahead.py)
        self.frame = None            # while a frame is drawn: what it has worked out already (once, look)
        self.live = False            # the main loop runs for a player: what's drawn from the disk is remembered (look)
        self.looker = Looker()
        self.asides = Asides(self.post)          # small writes a button asks for, one after another (aside)
        self.convs = Conversions(self, lambda *a: conversion_rows(*a))   # what the conversion worker publishes
        self.audit_known = None                  # (rommlib.load_audit() as last read,), see last_check
        self.audit_asks = self.audit_read = 0    # its reads: how many asked for, the newest that's in
        self.music_sel = None                    # the menu music's choice as made here (music_sources)
        self.perf = Perf(self)       # the frame counter and the profiler
        self.running = True
        self.due = 0.0               # when the next frame may be shown (hold)
        self.status = "Connecting…"      # (a key: "Connecting…", "Online" or "Offline"; status_label() says it)
        self.error = None
        self.romm_version = None     # RomM's own version once Online ("5.4.0")
        self.t = 0.0
        self._chd_spawned = 0

    def use_screen(self, screen):
        """Draw on screen from here on: gpu.GpuScreen, pygame's display Surface, or None (headless)."""
        self.screen = screen
        if screen is not None:
            sw, sh = screen.get_size()
            theme.K = min(sw / W, sh / H)
        else:
            theme.K = float(os.environ.get("ROMM_BROWSER_SCALE", "1"))
        size = (S(W), S(H))
        if isinstance(screen, gpu.GpuScreen):
            self.canvas = screen.make_canvas(size)
            # show() waits for the screen's refresh and sets the pace. This only holds it back when it
            # doesn't wait (a hidden window): a whole ms under one frame's time, so it never misses one
            self.fps = 1000 // max(1, 1000 // (screen.refresh or 240) - 1)
        else:
            self.canvas = pygame.Surface(size)
            self.fps = FPS if theme.K <= 1.5 else 30   # 4K drawn on the CPU: 30 fps is plenty for menus

    def rate(self):
        """The frames a second the app goes for; 0: as many as it can."""
        own = getattr(self.screen, "refresh", 0) or self.fps
        limit = self.cfg["max_fps"]
        return min(own, limit) if own and limit else own or limit

    def hold(self):
        """Wait until this frame is due, when the Frame rate limit is below the app's own rate. The times are
        even steps, not "so long after the last one": that drifts against the screen's refresh and stutters."""
        limit, own = self.cfg["max_fps"], getattr(self.screen, "refresh", 0) or self.fps
        if not limit or 0 < own <= limit:
            return
        step, now = 1.0 / limit, time.perf_counter()
        self.due = min(self.due + step, now + step)
        if self.due < now - step:               # far behind (a rest, a slow frame): on from here
            self.due = now
        if self.due > now:
            time.sleep(self.due - now)

    def show(self):
        """Put the canvas, drawn at the screen's own resolution, on the screen: centred, letterboxed
        when that isn't 16:9."""
        if self.screen is None:
            return
        if isinstance(self.screen, gpu.GpuScreen):
            self.screen.present(theme.BG)
            if self.screen.shown == gpu.TRY_FRAMES:
                gpu_works()
            return
        sw, sh = self.screen.get_size()
        cw, ch = self.canvas.get_size()
        if (sw, sh) != (cw, ch):
            self.screen.fill(theme.BG)
        self.screen.blit(self.canvas, ((sw - cw) // 2, (sh - ch) // 2))
        pygame.display.flip()

    def lose_gpu(self, e):
        """The GPU stopped working: on with a window drawn on the CPU."""
        rommlib.log("gpu: stopped working, drawing on the CPU from here on: %s" % e)
        self.screen.close()
        self.use_screen(open_display(on_gpu=False))

    def begin(self):
        """An empty frame to draw on."""
        if hasattr(self.canvas, "begin"):
            self.canvas.begin()
        self.canvas.fill(theme.BG)
        return self.canvas

    # ---- threading helpers
    def bg(self, fn, done=None, err=None):
        def run():
            try:
                res = fn()
                if done:
                    self.post(lambda: done(res))
            except Exception as e:
                if not isinstance(e, (rommlib.RommError, rommlib.UpdateError)):
                    # foreign exception text can carry request details: type only
                    e = rommlib.RommError(_("Error (%s)") % e.__class__.__name__)
                rommlib.log("bg error: %s" % e)
                # bind e now: Python 3 deletes `e` when the except block ends
                if err:
                    self.post(lambda e=e: err(e))
                else:
                    self.post(lambda e=e: self.toast(str(e), theme.RED))
        threading.Thread(target=run, daemon=True).start()

    def post(self, fn):
        with self.lock:
            self.events_from_threads.append(fn)

    def aside(self, fn, done=None, err=None):
        """A small write a button asks for, off the UI thread and in the order asked (rbui/aside.py): fn(), then
        done(its answer) or err(what it raised), here. In a test or a screenshot: here and now."""
        if self.live:
            return self.asides.do(fn, done, err)
        try:
            got = fn()
        except OSError as e:
            if err is None:
                raise
            return err(e)
        if done:
            done(got)

    def off(self, fn, done, err=None):
        """bg() for a read what's shown waits for only a moment. In a test or a screenshot: here and now."""
        if self.live:
            return self.bg(fn, done, err)
        done(fn())

    def last_check(self, got):
        """got(the last finished check, rommlib.load_audit()): as last read at once, if it was, then as it is
        now (it looks at the file of every finding)."""
        if self.live and self.audit_known:
            got(self.audit_known[0])

        self.audit_asks = n = self.audit_asks + 1

        def read(a):
            if n > self.audit_read:           # (one asked for before that took longer is of an older check)
                self.audit_read, self.audit_known = n, (a,)
            got(self.audit_known[0])
        self.off(rommlib.load_audit, read, lambda e: None)

    def audit_saved(self, a):
        """A check just finished and saved, as read back: newer than any read asked for before."""
        self.audit_asks += 1
        self.audit_read, self.audit_known = self.audit_asks, (a,)

    def music_sources(self):
        """rommlib.load_music_sources(), a copy to change: with what was chosen here since, on disk yet or not."""
        if not self.live:
            return rommlib.load_music_sources()
        if self.music_sel is None:
            self.music_sel = rommlib.load_music_sources()
        return copy.deepcopy(self.music_sel)

    def save_music_sources(self, sel, done=None):
        """Keep the menu music's choice; done() once it's on disk. One that couldn't be saved is said, and
        the screens open show the choice as it is there."""
        keep = copy.deepcopy(sel)

        def failed(e):
            if self.music_sel is keep:                      # (else chosen again since: that one's save says)
                self.music_sel = None
            for scr in self.stack:
                if isinstance(getattr(scr, "sources", None), dict):
                    scr.sources = self.music_sources()
            self.toast(_("That couldn't be saved (%s)") % (getattr(e, "strerror", None) or e), theme.RED)
        self.music_sel = keep
        self.aside(lambda: rommlib.save_music_sources(keep), lambda _saved: done and done(), failed)

    def toast_as(self, sound, msg, color=None, tap=None):
        """toast() with its sound: "done" (a download is ready) or "queued" (something was queued),
        never told by its text (that's translated). A red one sounds "deny" all the same."""
        self._toast_sound = sound
        try:
            return self.toast(msg, color) if tap is None else self.toast(msg, color, tap=tap)
        finally:
            self._toast_sound = None

    def toast(self, msg, color=None, tap=None):
        """A message at the bottom for a few seconds; tap: what tapping it does. toast_as() gives it
        the sound of something queued or ready."""
        sound = getattr(self, "_toast_sound", None)
        color = theme.TEXT if color is None else color
        now = time.time()
        last = self.toasts[-1] if self.toasts else None
        if last and last[0] == msg and last[1] == color and last[2] > now:
            burst = last[2] - 3.5 > now - 0.5    # e.g. every load of a screen failing at once: one sound
            last[2] = now + 3.5                  # the same message again: one toast, its time renewed, ×N
            last[3] += 1
            if burst:
                return
        else:
            # one too long for its pill slides to show its end (draw_toasts), so it stays up that much longer
            over = rich_width(self.fonts, self.fonts.body, msg) + 52 - self.TOAST_W
            extra = draw.MARQUEE_WAIT + over / draw.MARQUEE_SPEED if over > 0 else 0
            self.toasts.append([msg, color, now + (6 if tap else 3.5) + extra, 1, tap])
        if sound is None and rommlib.language() == "en":
            # (a caller that doesn't say: its English tells. Every caller should use toast_as)
            sound = "done" if msg.startswith("Ready") else "queued" if msg.startswith("Queued") else None
        if color == theme.RED:
            self.sfx.play("deny", popup=True)
        elif sound in ("done", "queued"):
            self.sfx.play(sound, popup=True)

    # ---- data
    def load_platforms(self):
        gen = self.conn_gen

        def done(plats):
            if gen != self.conn_gen:
                return                        # the previous server's answer
            over = self.cfg["platform_map"] or {}
            self.platforms, self.unmapped = [], []
            for p in plats:
                system = rommlib.platform_system(p, over)
                p["_system"] = system
                if not p.get("rom_count"):
                    continue
                (self.platforms if system else self.unmapped).append(p)
            if self.unmapped:                 # (support: why a platform isn't listed)
                rommlib.log("platforms with no Batocera system, not listed: %s" % ", ".join(
                    sorted("%s (%s)" % (p["fs_slug"], p.get("slug")) for p in self.unmapped)))
            self.platforms.sort(key=lambda p: (p.get("display_name") or p["name"]).lower())
            self.platform_by_id = {p["id"]: p for p in self.platforms}
            self.status = "Online"
            self.error = None
            self.loaded = True
            def about():
                """RomM's version, and how many tracks its jukebox holds: Home offers Music when
                there are any (a RomM without a jukebox: none). Asking for that never changes
                what the header says about the connection."""
                api, was = self.api, self.api.down
                try:
                    tracks = int(api.music_stats().get("total_tracks") or 0)
                    self.asides.settle()                 # (a choice just made is in the file it reads)
                    if tracks and rommlib.music_sources_for(api):
                        self.post(lambda: setattr(self, "music_sel", None))
                        self.post(lambda: self.toast(_("Menu music's playlists and single games were another RomM's: "
                                                       "they're switched off here"), theme.AMBER))
                except (rommlib.RommError, OSError, TypeError, ValueError):
                    tracks, api.down = 0, was
                version, was = api.server_version(), api.down
                order = api.metadata_priority()
                if order is None:                   # (a RomM that doesn't say: its default order, and no "Offline" for it)
                    api.down = was
                return version, tracks, order

            def told(v):
                if gen == self.conn_gen:
                    self.romm_version, self.music_total, self.rating_order = v
            self.bg(about, told, lambda e: None)
            self.sync_music()
            self.sync_switch_keys()
            self.sync_wiiu_keys()
            self.remote_background_changed(asked=False)
            self.play_sync_now()

        first, self.fetched = not self.fetched, True

        def err(e):
            if gen != self.conn_gen:
                return
            self.status = "Offline"
            self.error = str(e)
            if first and isinstance(e, rommlib.AuthRejected) and welcome_on_rejected(self):
                self.push(WelcomeScreen(self, step=1 if self.cfg["url"] else 0, rejected=True))
        self.bg(self.api.platforms, done, err)

    def status_label(self):
        """The connection as the header and Settings say it: "Online · RomM 5.4.0"."""
        if self.status != "Online":
            return {"Connecting…": _("Connecting…"), "Offline": _("Offline")}.get(self.status, self.status)
        # connected at the start, but its last answer since wasn't one: the header never says
        # Online over a screen that says it can't reach RomM
        down = getattr(self.api, "down", None)
        if down:
            return {"Offline": _("Offline"), "Token rejected": _("Token rejected")}.get(down, down)
        return rommlib.online_label(self.romm_version)

    def system_name(self, system):
        """What a system folder is called on screen: RomM's name for its platform, as
        Platforms shows it, else ES's ("psx" -> "PlayStation")."""
        p = next((p for p in self.platforms if p.get("_system") == system), None)
        return p["name"] if p and p.get("name") else rommlib.system_name(system)

    def system_for(self, rom):
        p = self.platform_by_id.get(rom.get("platform_id"))
        return p["_system"] if p else None

    def free_after_queue(self):
        """Free space once the queue already waiting has landed (None if unknown)."""
        try:
            st = os.statvfs(rommlib.ROMS_ROOT)
        except OSError:
            return None
        return st.f_bavail * st.f_frsize - rommlib.queue_forecast(
            self.downloader.jobs, 0, 0, rommlib.chd_enabled(self.cfg), self.cfg)["need"]

    def plan_text(self, rom, system):
        """One game's download in a sentence: size, unpacked size, conversion,
        where it goes and the space left afterwards."""
        lay = self.layout(rom)
        size = self.rom_bytes(rom)
        parts, lands = [_("%s to download") % human_size(size)], size

        def unpacked(upto, about, n):
            return (_("up to %s once unpacked") if upto else _("about %s once unpacked") if about else
                    _("%s once unpacked")) % human_size(n)
        if lay and lay["unpacked"]:
            lands = lay["unpacked"]
            parts.append(unpacked(lay.get("upto"), lay["estimated"], lands))
        elif (rom.get("fs_extension") or "").lower() in ("zip", "7z", "rar") and system in rommlib.EXPANDS:
            inner = rommlib.unpacked_size(rom, system)
            lands = rommlib.space_needed(rom, system) if inner is None else inner
            parts.append(unpacked(rommlib.unpacked_upper_bound(rom, system), inner is None, lands))
        detail = self.details.get(rom.get("id")) or rom
        extra = system in rommlib.PKG_SYSTEMS and any(str(f.get("category")).lower() in ("update", "dlc")
                                                      for f in rommlib.romm_game_files(detail))
        pkg = system in rommlib.PKG_SYSTEMS and any(
            n.lower().endswith(".pkg") for n in [rom.get("fs_name") or ""] +
            [f.get("file_name") or "" for f in detail.get("files") or []])
        if pkg:
            conv = rommlib.CONVERTER["ps4pkg"]
            if self.look(("ps4pkg", system), lambda: conv.switched_on(self.cfg, system)):
                parts.append(_("then unpacked into a game folder in the background, update and DLC included") if extra
                             else _("then unpacked into a game folder in the background"))
            else:
                parts.append(_("a package (.pkg), which can't start as it is: %s") % (
                    _("turn on %s in Settings first") % _v(conv.setting_name) if conv.tool.supported() else
                    conv.tool.unfit() or _v(conv.tool.help["cpu"])))
        elif lay and lay["convert"] == rommlib.CONVERTER["ps3"].label:
            parts.append(_("then made into a .ps3 game folder in the background (read from the zip)"))
        elif lay and lay["convert"]:
            parts.append(_("then compressed to %s in the background") % _v(lay["convert"]))
        # the parts are a list (", "), then where it goes and the space left, each its own sentence
        out = ", ".join(parts)
        after, keep = self.look("after queue", self.free_after_queue, self.downloader.board().key), rommlib.keep_free_bytes(self.cfg)
        if after is None:
            return out + ". " + _("Saves to roms/%s.") % system
        after -= lands
        return out + ". " + (_("Saves to roms/%(folder)s; %(free)s free afterwards.") % {"folder": system, "free": human_size(after)} if after >= keep else
                             _("Saves to roms/%(folder)s; it waits for space (keeping %(keep)s free).") % {"folder": system, "keep": human_size(keep)})

    def platform_ids(self, system):
        """RomM's platforms whose games go to roms/<system>."""
        return [p["id"] for p in self.platforms if p.get("_system") == system]

    def detail(self, rom):
        """RomM's full record for rom ({} if it couldn't be fetched), or None
        while it's being fetched. One fetch at a time: scrolling past a list
        fetches only where the selection stops."""
        rid, backups = rom["id"], self.backups
        if rid in self.details or self.detail_busy:
            return self.details.get(rid)
        self.detail_busy = True

        def keep(d):
            self.detail_busy = False
            if backups != self.backups:
                return                       # asked before a save went to RomM: asked again when it's drawn next
            if len(self.details) > 400:
                self.details.clear()
            self.details[rid] = d or {}
        self.bg(lambda: self.api.rom(rid), keep, lambda e: keep({}))
        return None

    def rom_bytes(self, rom):
        """What downloading rom fetches: less what else RomM keeps in its folder, once its record is here."""
        d = self.details.get(rom["id"])
        if not d:
            return rom.get("fs_size_bytes") or 0
        if "_bytes" not in d:
            d["_bytes"] = rommlib.game_bytes(d)
        return d["_bytes"]

    def layout(self, rom):
        """rommlib.disc_layout for rom once its record is here, else None."""
        system = self.system_for(rom)
        d = self.detail(rom)
        if not (d and system):
            return None
        return self.look(("layout", rom["id"], system, id(d)),
                         lambda: rommlib.disc_layout(d, system, self.cfg, self.downloader._accepts))

    def cover(self, rom):
        large = theme.K > 1.5
        return self.art(rom["id"], lambda: self.api.fetch_cover(rom, large=large), cover_fit)

    def screenshot(self, rom, i):
        """rom's i-th screenshot (Api.fetch_screenshot) in the covers' store and budget, under its
        own key: the Surface, or None while it loads (or when there's none: art_missing)."""
        return self.art(("shot", rom["id"], i), lambda: self.api.fetch_screenshot(rom, i), shot_fit)

    def art_ahead(self, roms):
        """[(key, fetch)] for Ahead: roms [(rom, big)]: big, the picture a hero draws of it (its first
        screenshot, else its cover), else its cover."""
        api, large, out = self.api, theme.K > 1.5, {}
        for rom, big in roms:
            if big and rommlib.screenshot_paths(rom):
                out.setdefault(("shot", rom["id"], 0), lambda rom=rom: api.fetch_screenshot(rom, 0))
            elif rom.get("path_cover_small") or rom.get("path_cover_large"):
                out.setdefault(rom["id"], lambda rom=rom: api.fetch_cover(rom, large=large))
        return list(out.items())

    def collection_cover(self, coll, i):
        """The i-th cover of a collection's record (Api.fetch_collection_cover) in the covers'
        store, under ("coll", param, id, i): the Surface, or None while it loads (or none)."""
        key = ("coll", coll.get("param"), coll["id"], i)
        return self.art(key, lambda: self.api.fetch_collection_cover(coll, i), cover_fit)

    def art_missing(self, key):
        """True when RomM had no image for a key of art() (not merely still loading)."""
        return key in self.covers and self.covers[key] is None

    def art(self, rid, fetch, fit):
        """An image from RomM's assets by key (a rom id: its cover; ("shot", id, i)...): fetch()
        -> a cached file path or None (blocking, on the cover loader), fit(Surface) -> what's kept.
        Kept least-recently-drawn under COVER_BUDGET with every other one. None while loading."""
        self.cover_loader.drawn(rid)
        c = self.covers.get(rid)
        if c is not None or rid in self.covers:
            if self.cover_order[-1] != rid:            # most recently drawn last: trimmed last
                self.cover_order.remove(rid)
                self.cover_order.append(rid)
            return None if c == "loading" else c
        retry = self.cover_retry.get(rid)
        if retry and time.monotonic() < retry[0]:
            return None                   # couldn't be fetched a moment ago: "…" until it's time
        self.covers[rid] = "loading"
        req = self.cover_req[rid] = object()
        self.cover_order.append(rid)
        self.trim_covers()

        sizes = {}                          # its copies in the sizes tiles are drawn at now, made with it

        def current():
            return self.cover_req.get(rid) is req

        def load():
            self.ahead.join(rid)
            for _try in (1, 2):
                path = fetch()
                if not path:
                    return None
                try:
                    with COVER_DECODES:
                        img = fit(as_rgba(pygame.image.load(path)))
                        if self.live:
                            sizes.update(premade(self, rid, img))
                        return img
                except (pygame.error, OSError):
                    # trimmed from the cache between finding and reading it
                    # (or unreadable): drop it and fetch once more
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            return None                     # fetched again and still not an image: no cover

        def done(img):
            if current():
                del self.cover_req[rid]
                self.covers[rid] = img
                if sizes and img is not None:
                    self.scaled_covers[rid] = [img, sizes]
                    trim_copies(self, rid)
                self.cover_bytes += surface_bytes(img)
                self.cover_retry.pop(rid, None)
                self.trim_covers(keep=rid)

        def failed():                       # RomM busy or unreachable: ask again after a wait
            if current():
                del self.cover_req[rid]
                del self.covers[rid]
                self.cover_order.remove(rid)
                n = self.cover_retry.get(rid, (0, 0))[1] + 1
                now = time.monotonic()
                self.cover_retry[rid] = (now + COVER_RETRY[min(n, len(COVER_RETRY)) - 1], n)
                if len(self.cover_retry) > 2000:
                    self.cover_retry = {r: v for r, v in self.cover_retry.items() if v[0] > now - 600}

        def dropped():                  # scrolled away before its turn: asked again when drawn
            if current():
                del self.cover_req[rid]
                del self.covers[rid]
                self.cover_order.remove(rid)
        self.cover_loader.want(rid, load, done, failed, dropped, current)
        return None

    def hold_picture(self, screen, shot, img, final):
        """Keep img, a picture made for the whole screen (the screenshot viewer's), as the one such picture
        in memory: it takes the place of the one held before, and counts in the covers' budget."""
        self.big_picture = (screen, shot, img, final)
        self.trim_covers()

    def let_go_picture(self, screen=None):
        """Drop the big picture screen holds (any, without screen)."""
        if self.big_picture and (screen is None or self.big_picture[0] is screen):
            self.big_picture = None

    ON_SCREEN = 0.3             # seconds since a picture was drawn that it counts as on screen (a resting screen draws every 0.125)

    def on_screen(self, key):
        """A picture of art()'s store is being drawn, or was a moment ago."""
        return self.live and time.monotonic() - self.cover_loader.seen.get(key, -1e9) < self.ON_SCREEN

    def trim_covers(self, keep=None):
        """Least recently drawn covers out of memory past COVER_BUDGET (or
        COVER_ENTRIES; it can run over by the cover just loaded when every
        other one was drawn more recently); a load still on its way for one
        is ignored. They come back from the disk cache when drawn again.
        The big picture held (hold_picture) counts in the budget. What's on screen always stays, over
        the budget if it must: dropped, it would be loaded again at once, and again."""
        big = surface_bytes(self.big_picture[2]) if self.big_picture else 0
        while self.cover_order and (self.cover_bytes + big > draw.COVER_BUDGET or len(self.cover_order) > COVER_ENTRIES):
            old = self.cover_order[0]
            if old == keep or self.on_screen(old):
                break                              # (in the order drawn: so is every one after it)
            self.cover_order.pop(0)
            self.cover_bytes -= surface_bytes(self.covers.pop(old, None))
            self.cover_req.pop(old, None)
            self.scaled_covers.pop(old, None)

    def forget_covers(self):
        """Drop every cover in memory (new server, cache cleared); loads on their way are ignored."""
        self.cover_bytes = 0
        self.big_picture = None
        self.covers.clear()
        self.cover_order.clear()
        self.cover_req.clear()
        self.cover_retry.clear()
        self.scaled_covers.clear()
        self.art_shown = None
        self.ahead.forget()

    def log_pads(self):
        """What controllers are connected and how they're read, for a report about buttons."""
        lines = self.input.describe()
        if lines != getattr(self, "pads_logged", None):      # both "added" events fire for one pad
            self.pads_logged = lines
            rommlib.log("pads: Batocera has mappings for %d" % self.input.es_mappings)
            for line in lines:
                rommlib.log(line)

    def make_custom_theme(self):
        """The Custom theme from config.json's four theme_custom_* settings."""
        c = self.cfg
        set_custom(c["theme_custom_accent"], c["theme_custom_tint"], c["theme_custom_strength"], c["theme_custom_mode"])

    def theme_key(self):
        return theme_for(self.cfg["theme"], self.cfg["theme_auto"], self.cfg["button_style"], self.input.names())

    def resolve_style(self):
        want = self.cfg["button_style"] or "auto"
        pads.PAD_STYLE["style"] = want if want in FACE else style_from_names(self.input.names())
        return pads.PAD_STYLE["style"]

    def apply_text_size(self):
        """Settings → Text size, from the next frame: the fonts made again at it (in place: every
        screen holds them)."""
        if theme.set_text_size(rommlib.text_size(self.cfg)):
            self.fonts.remake()

    def save_config(self):
        """Keep the settings as they are now in config.json: written in the background while the app is
        used (rommlib.save_config_aside), said when it can't be."""
        def failed(e):
            if isinstance(e, rommlib.ConfigUnreadable):
                self.toast(_("config.json can't be read: this change is not saved (Settings, Reset settings)"), theme.AMBER)
                return
            rommlib.log("config: not saved: %r" % (e,))     # a full disk: the file stays as it was
            self.toast(_("Settings couldn't be saved (%s): this change lasts until the app closes")
                       % (_("the disk is full") if getattr(e, "errno", None) == 28 else getattr(e, "strerror", None) or e), theme.AMBER)
        if self.live:
            return rommlib.save_config_aside(self.cfg, lambda e: self.post(lambda: failed(e)))
        try:
            rommlib.save_config(self.cfg)
        except (rommlib.ConfigUnreadable, OSError) as e:
            failed(e)

    def apply_config(self, reconnect=False):
        """Called by Settings after a change: persist, re-wire live objects."""
        self.save_config()
        self.input.set_swap(self.cfg["swap_ab"])
        self.make_custom_theme()
        apply_theme(self.theme_key())
        self.apply_text_size()
        self.resolve_style()
        if reconnect:
            self.conn_gen += 1
            self.api = rommlib.Api.from_config(self.cfg)
            self.api.cache_limit = rommlib.cache_limit_bytes(self.cfg)
            self.downloader.api = self.api
            self.forget_covers()
            self.details.clear()
            self.found.forget()
            self.player.reset()                      # its queue, and what it was fetching, are the other server's
            self.player_counts = self.recs = self.music_total = self.rating_order = None
            self.platforms, self.platform_by_id, self.loaded = [], {}, False
            self.onbox, self.onbox_gen = rommlib.OnBox(), None       # (the other server's: onbox_tick loads this one's)
            self.status, self.error, self.romm_version = "Connecting…", None, None
            self.load_platforms()

    def _uninstall_failed(self, then):
        """A delete that couldn't finish (a busy file, a conversion, installed.json):
        say why, and when some of it went, the space and the list still follow."""
        def err(e):
            self.toast(str(e), theme.AMBER if getattr(e, "paths", None) else theme.RED)
            if getattr(e, "freed", 0):
                self.space_freed()
            if then:
                then()
        return err

    def uninstall(self, rom, system, then=None):
        def done(res):
            paths, freed = res
            self.toast(_("Deleted %(game)s — %(size)s freed") % {"game": rom_title(rom), "size": human_size(freed)} + kept_note(paths),
                       theme.GREEN)
            self.onbox_note(rom, system)
            self.space_freed()
            if then:
                then()
        self.bg(lambda: self.library.uninstall(rom, system), done, self._uninstall_failed(then))

    def delete_theirs(self, rom, system, files, then=None, pins=None):
        """A game put on the box another way: exactly the files its confirm listed."""
        def done(res):
            paths, freed = res
            self.toast(_("Deleted %(game)s — %(size)s freed") % {"game": rom_title(rom), "size": human_size(freed)}, theme.GREEN)
            self.onbox_note(rom, system)
            self.space_freed()
            if then:
                then()
        self.bg(lambda: self.library.delete_theirs(rom, system, files, pins), done, self._uninstall_failed(then))

    def uninstall_group(self, group, system, title, then=None):
        """Every disc of a set and its playlist; like uninstall(), conversions
        waiting for room hear about the space."""
        recs = self.library.snapshot()
        discs = [{"id": i, "fs_name": (recs.get(str(i)) or {}).get("fs_name"),
                  "fs_name_no_ext": os.path.splitext((recs.get(str(i)) or {}).get("fs_name") or "")[0]}
                 for i in (group.get("rom_ids") if isinstance(group, dict) else None) or []]

        def done(res):
            self.toast(_("Deleted %(game)s — %(size)s freed") % {"game": title, "size": human_size(res[1])} + kept_note(res[0]), theme.GREEN)
            for r in discs:
                self.onbox_note(r, system)
            self.space_freed()
            if then:
                then()
        self.bg(lambda: self.library.uninstall_group(group, system), done, self._uninstall_failed(then))

    def start_download(self, rom, replace=None, group=None, pins=None, extras=None, want=None):
        """group: the disc set this game belongs to, kept when one disc is fetched again.
        pins: what the files of replace were when its confirm opened (rommlib.pin_files).
        extras: a Switch game's update and DLC too (True), or only those ("only"); want: the
        files of them the player was shown (rommlib.romm_extra_files'), which the download keeps to."""
        system = self.system_for(rom)
        if not system:
            self.toast(_("No Batocera system for this platform"), theme.RED)
            return
        if rommlib.gone(rom):
            self.toast(_("RomM has no file for %s any more (missing from its library)") % rom_title(rom), theme.RED)
            return
        if extras:
            rom = dict(rom, _extras=extras, **({"_extras_want": rommlib.extras_want(want)} if want else {}))
        self.downloader.enqueue(rom, system, replace=replace, pins=pins, **({'group': group} if group else {}))
        self.toast_as("queued", (_("Queued: its update and DLC") if extras == "only" else _("Queued: %s") % rom_title(rom))
                   + self.hours_note(), theme.AMBER if self.downloader.hold else theme.GREEN)
        self.space_check()

    # ---- collections kept on this box (romm/tracked.py)
    TRACK_ONE_BY_ONE = 12       # more games than this added at once: the collection is listed, not each game asked for

    def kept(self, it):
        """The record of a collection (a CollectionScreen item) kept on this box, or None."""
        rec = self.tracked.get(rommlib.tracked_key(it.get("param"), it.get("id")))
        return rec if rec is not None and rec.get("server") == self.api.base else None

    def keep_collection(self, it, on=True):
        """Keep a collection on this box from now on (the games it holds today count as seen:
        Download the rest gets those), or stop keeping it."""
        key = rommlib.tracked_key(it["param"], it["id"])
        rec = rommlib.tracked_record(it["param"], it["id"], it["full"], it["rom_ids"], self.api.base) if on else None

        def change(records):
            if on:
                records[key] = dict(rec)
            else:
                records.pop(key, None)
        self.track_save(change, lambda e: self.toast(_("Couldn't save that: %s") % e, theme.RED))

    def track_save(self, change, failed):
        """Change what's kept, in the file as it is now (tracked_update: a background downloader may have
        noted games as seen since this app read it) and here. failed(OSError): it couldn't be saved.
        A change that couldn't be saved is kept and saved with the next one, in order, and tried by
        itself every so often (track_tick) and as the app exits: each save says only its own change, so
        a collection the player stopped keeping while the disk was full would stay kept in the file, and
        a background downloader would go on fetching what's added to it. Written off the UI thread (aside):
        till it is, it counts as one that couldn't be."""
        change(self.tracked)                    # (here whether or not it can be saved, as ever)
        self.track_unsaved.append(change)
        self.track_retry = time.monotonic() + rommlib.REMOTE_EVERY
        self.aside(self._track_write, self._track_written, failed)

    def _track_write(self):
        """Put the changes not saved yet in the file, in order. The records it holds then; None: nothing to do."""
        with self.track_lock:
            todo = list(self.track_unsaved)     # (one made meanwhile goes on the end: written after)
            if not todo:
                return None

            def all_(records):
                for one in todo:
                    one(records)
            records = rommlib.tracked_update(all_)
            del self.track_unsaved[:len(todo)]
            return records

    def _track_written(self, records):
        if records is not None and not self.track_unsaved:      # (a later change isn't in them yet: its write says)
            self.track_adopt(records)

    def track_unsaved_save(self):
        """Put the changes to what's kept that aren't on disk there, here and now. True when none is left."""
        try:
            self._track_written(self._track_write())
        except OSError as e:
            rommlib.log("kept collections: still not saved: %s" % e)
        return not self.track_unsaved

    def track_adopt(self, records):
        """Take the kept collections' records as the file has them (a background downloader's notes of the
        games it queued) for the ones kept here."""
        for key in self.tracked.keys() & records.keys():
            self.tracked[key] = records[key]

    def track_settle(self, ids):
        """The delete of these games that left a kept collection is over (or the app ended in the middle of
        it, last time): the ones gone from the box are new again if they're put back in RomM."""
        if ids:
            server, gone = self.api.base, {i for i in ids if not self.library.recorded(i)}
            self.track_save(lambda records: rommlib.tracked_settle(records, ids, gone, server),
                            lambda e: rommlib.log("kept collections: %s" % e))

    def track_tick(self, now=None):
        """Every TRACK_EVERY seconds while connected: look at the collections kept on this box
        and queue the games added to them in RomM since the last look. One round at a time; the
        network and the queueing run off the UI thread."""
        now = time.monotonic() if now is None else now
        if self.track_unsaved and now >= self.track_retry:
            self.track_retry = now + rommlib.REMOTE_EVERY
            self.aside(self._track_write, self._track_written,
                       lambda e: rommlib.log("kept collections: still not saved: %s" % e))
        if not self.tracked or self.status != "Online":
            return
        gen, api = self.conn_gen, self.api
        server = api.base
        if self.track_gen != gen:
            self.track_gen, self.track_at = gen, now + rommlib.TRACK_FIRST
        if now < self.track_at or (self.track_busy and now - self.track_busy < self.REMOTE_STUCK):
            return
        if not self.work:                            # (while games are being deleted, they're settled at its end)
            self.track_settle(rommlib.tracked_unsettled(self.tracked, server))
        mine = {k: dict(r) for k, r in self.tracked.items() if r.get("server") == server}
        if not mine:
            return
        self.track_busy, self.track_at = now or 1e-9, now + rommlib.TRACK_EVERY

        def end():
            self.track_busy = 0.0

        def failed(e):
            end()
            rommlib.log("kept collections: %s" % e)             # looked at again next round

        def look():
            listing = {}
            for param, fn in (("collection_id", api.collections), ("smart_collection_id", api.smart_collections)):
                if any(r["param"] == param for r in mine.values()):
                    try:
                        listing[param] = fn()
                    except rommlib.RommError as e:
                        rommlib.log("kept collections: %s" % e)
                        listing[param] = None
            new, gone = rommlib.tracked_plan(mine, listing, server)
            roms = {}
            for key, ids in new.items():
                rec, want = mine[key], set(ids)
                if len(ids) > self.TRACK_ONE_BY_ONE:
                    roms[key] = api.roms_all(limit=250, collection=(rec["param"], rec["id"]),
                                             keep=lambda r, want=want: r.get("id") in want)
                    continue
                roms[key] = list(api.roms_by_id(ids).values())  # (one gone again already isn't among them: nothing to get)
            return new, gone, roms

        def looked(res):
            if gen != self.conn_gen:
                return end()
            new, gone, roms = res
            chosen, names = [], []
            for key, got in roms.items():
                if key not in self.tracked:
                    continue                                    # no longer kept since the round began
                n = len(chosen)
                for rom in got:
                    system = self.system_for(rom)
                    j = self.downloader.job_for(rom["id"])
                    if system and not rommlib.gone(rom) and not self.library.is_installed(rom, system) \
                            and not (j is not None and (j.active or j.state == j.PAUSED)):
                        chosen.append((rom, system))
                if len(chosen) > n:
                    names.append(self.tracked[key]["name"])

            def settle(queued=None):
                for key in gone:
                    rec = self.tracked.get(key)
                    if rec is not None:
                        self.toast(_("%s is no longer in RomM: it isn't kept on this box any more") % rec["name"],
                                   theme.AMBER)
                # seen only once the queue that holds them is on disk: noted over a queue that wasn't saved,
                # an app that ended there would leave them neither queued nor new (the next round notes them)
                held = self.downloader.saved()
                if not held:
                    rommlib.log("kept collections: the queue couldn't be saved, looked at again next round")

                def change(records):
                    for key in gone:
                        records.pop(key, None)
                    for key, ids in new.items():
                        if held and key in records:
                            rommlib.tracked_seen(records[key], ids)
                self.track_save(change, lambda e: rommlib.log("kept collections: %s" % e))
                if queued and queued[0]:
                    n = queued[0]
                    games = _n("{:,} game", "{:,} games", n).format(n)
                    self.toast_as("queued", (_("Added in RomM to %(collection)s: %(games)s queued") % {"collection": names[0], "games": games} if len(names) == 1 else
                                _n("Added in RomM to {n:,} kept collection: {games} queued",
                                   "Added in RomM to {n:,} kept collections: {games} queued", len(names)).format(n=len(names), games=games))
                               + self.hours_note(), theme.AMBER if self.downloader.hold else theme.GREEN)
                    self.space_check()
                end()
            if chosen:
                self.bg(lambda: self.queue_bulk(chosen), settle, failed)
            else:
                settle()
        self.bg(look, looked, failed)

    # ---- which of RomM's games are on this box, known ahead (romm/onbox.py)
    ONBOX_RETRY = 60            # seconds before a look that RomM failed is tried again
    ONBOX_REST = 5              # seconds between two looks
    ONBOX_YIELD = 3.0           # seconds a look waits, between two requests, for the covers the screen is loading

    def here_ids(self):
        """The ids (as text) of RomM's games on this box, for a collection's "4 of 12 here": exact
        (a game copied over by hand too) for the platforms the index knows, and this app's own
        install records for the rest, as before it has looked. One read of installed.json: call
        it when a screen opens or the index changed (app.onbox.version), not every frame."""
        known = self.onbox.known()
        waiting = {p.get("_system") for p in self.platforms if p["id"] not in known}
        settled = set(known.values()) - waiting         # the folders every platform of which is known
        out = {str(i) for i in self.onbox.all_ids()}
        try:
            snap = self.library.glimpse()
        except Exception:                               # noqa: BLE001 — a count, never an error
            snap = {}
        out.update(str(k) for k, rec in snap.items() if not isinstance(rec, dict) or rec.get("system") not in settled)
        return out

    def onbox_soon(self, delay=0.0):
        """Something on the box may have changed (a screen that counts opens, a download landed,
        a delete): look again in delay seconds. A look with nothing changed asks RomM nothing."""
        self.onbox_at = min(self.onbox_at, time.monotonic() + delay)

    def onbox_note(self, rom, system):
        """The app just put this game on the box or took it away: the index follows at once."""
        self.library.changes += 1                       # (and what's drawn: a file no record tells of, too)
        if rom.get("id") is None:                       # (one RomM hasn't got: it counts none of them)
            return
        try:
            self.onbox.note(system, rom["id"], self.library.is_installed(rom, system),
                            self.library.recorded(rom["id"]), rom.get("platform_id"))
        except Exception as e:                          # noqa: BLE001 — the next look puts it right
            rommlib.log("on this box: %s" % e.__class__.__name__)
        self.onbox_soon(2)

    def onbox_pause(self):
        """Between two of a look's requests: the covers the screen is waiting for go first."""
        end = time.monotonic() + self.ONBOX_YIELD
        while self.cover_loader.pending() and time.monotonic() < end:
            time.sleep(0.05)

    def onbox_tick(self, now=None):
        """While connected: load the saved index for this server at once, then look at the box
        and RomM (rommlib.onbox_pass) ONBOX_FIRST seconds after connecting and whenever
        onbox_soon asked, one look at a time, off the UI thread. A reconnect ends the look."""
        if self.status != "Online" or not self.loaded:
            return
        now = time.monotonic() if now is None else now
        gen = self.conn_gen
        if self.onbox_gen != gen:
            self.onbox, self.onbox_gen = rommlib.OnBox(self.api.base).load(), gen
            # (a platform whose folder changed since: its saved count was the old folder's)
            self.onbox.keep_only({p["id"]: p.get("_system") for p in self.platforms})
            self.onbox_at, self.onbox_hold = now + rommlib.ONBOX_FIRST, 0.0
        if self.onbox_busy or now < max(self.onbox_at, self.onbox_hold):
            return
        # (what onbox_soon asks for while this look runs is the next one's)
        self.onbox_busy, self.onbox_at = True, float("inf")
        index, api, plats = self.onbox, self.api, list(self.platforms)

        def done(n):                                    # (a moment's rest: screens ask for a look as they open)
            self.onbox_busy, self.onbox_hold = False, time.monotonic() + self.ONBOX_REST

        def failed(e):                                  # (its platform is unknown again: asked next time)
            self.onbox_busy = False
            rommlib.log("on this box: %s" % e)
            if gen == self.conn_gen:
                self.onbox_at, self.onbox_hold = 0.0, time.monotonic() + self.ONBOX_RETRY
        self.bg(lambda: rommlib.onbox_pass(index, api, self.library, plats, alive=lambda: gen == self.conn_gen,
                                           pause=self.onbox_pause), done, failed)

    # ---- games sent to this box from RomM's web page (romm/remote.py)
    def remote_changed(self):
        """Install from RomM's web page was switched: tell RomM now."""
        self.remote_told, self.remote_at = None, 0.0

    def remote_background_changed(self, asked=True):
        """Receive games with the app closed: its Batocera service is put in place when the box takes
        them (paired as a device, both settings on) and taken away when it doesn't, off the UI
        thread. asked: the setting was just switched, so say when that couldn't be done; at each
        connect it's only brought in line (a box paired since, an app folder that moved)."""
        if self.headless:
            return
        cfg = dict(self.cfg)

        def done(why):
            if why and asked and rommlib.remote_background(cfg):
                self.toast(_("Receive games with the app closed: %s") % why, theme.AMBER)
        self.bg(lambda: (rommlib.config_settle(), rommlib.remote_service_sync(cfg, rommlib.APP_DIR))[1], done, lambda e: done(str(e)))

    # ---- what was played on this box, told to RomM (romm/plays.py; Tell RomM what I play)
    def play_sync_now(self):
        """Tell RomM what was played on the box since the last look, off the UI thread: at each
        connect, and when the setting is switched (off: what was seen is forgotten). Quiet: what
        couldn't be sent waits for the next look, and only a token RomM won't let write game data
        shows, in Settings. The saves made here follow it (backup_now): RomM takes no play from
        before a save it was sent."""
        if self.headless or self.play_busy:
            return
        cfg, api, gen = dict(self.cfg), self.api, self.conn_gen
        self.play_busy = True

        def done(res):
            self.play_busy = False
            if gen == self.conn_gen and res[0] != "playing":
                self.play_unscoped = res[0] == "unscoped"
            self.backup_now()
            self.shots_now()

        def failed(e):
            self.play_busy = False
            rommlib.log("plays: %s" % e)
            self.backup_now()
            self.shots_now()

        def look():
            self.asides.settle()                  # (as in backup_now)
            return rommlib.play_sync_round(cfg, api, self.library)
        self.bg(look, done, failed)

    def backup_now(self, everything=False, again=True):
        """Send RomM the saves that changed here (romm/savebackup.py), off the UI thread. Quiet, but
        for a token RomM won't take saves from, said once, and what everything (asked for) did.
        again: a look that ends because the setting went off, and is on again by then (whose own look
        found this one still busy), is followed by a new one."""
        if self.headless:
            return
        cfg, api, gen, games = dict(self.cfg), self.api, self.conn_gen, set()

        def look():
            self.asides.settle()                  # (switched off just before: that's forgotten first)
            what, n = rommlib.backup_round(cfg, api, self.library, everything, taken=games)
            tell = what == "unscoped" and rommlib.backup_tell(rommlib.config_value(cfg, "token"))
            return what, n, tell, rommlib.backup_waiting(self.library) if everything and what == "ok" else 0

        def done(res):
            what, n, tell, left = res
            if gen != self.conn_gen:
                return
            for rid in games:                    # (its page says how many saves RomM holds, and when: asked again)
                self.details.pop(rid, None)
            self.backups += bool(games)
            if what == "off" and again and self.cfg["backup_saves"] and api.base and self.cfg["token"]:
                self.backup_now(again=False)
            if what not in ("playing", "busy"):
                self.backup_unscoped = what == "unscoped"
            if (tell and self.scope_said != gen) or (everything and what == "unscoped"):
                self.scope_said = gen
                self.toast(_("RomM doesn't let this box back up saves yet: pair again in Settings"), theme.AMBER)
            elif left:
                self.toast(_n("{n:,} save wasn't taken: RomM doesn't have its game any more, or refused it",
                              "{n:,} saves weren't taken: RomM doesn't have their games any more, or refused them",
                              left).format(n=left), theme.AMBER)
            elif everything and what != "off":           # (switched off meanwhile: what was asked for was taken back)
                self.toast({
                    "ok": _n("{n:,} save backed up to RomM", "{n:,} saves backed up to RomM", n).format(n=n) if n else
                          _("Nothing to back up: RomM has this box's saves"),
                    "old": _("Backing up saves needs RomM 5.1 or newer"),
                    "playing": _("A game is running: saves are backed up once it ends"),
                    "busy": _("Saves are being backed up already"),
                }.get(what, _("RomM couldn't be reached: the saves left are sent next time")),
                    theme.GREEN if what == "ok" else theme.AMBER)
        self.bg(look, done,
                lambda e: rommlib.log("backup: %s" % e))

    def shots_now(self, again=True):
        """Send RomM the screenshots taken in what was played here (romm/shots.py), off the UI thread.
        Quiet, but for a token RomM won't take them from: said once, and not on top of the same
        said of the saves. again: as in backup_now()."""
        if self.headless:
            return
        cfg, api, gen = dict(self.cfg), self.api, self.conn_gen

        def look():
            self.asides.settle()                  # (as in backup_now)
            what, _n_sent = rommlib.shots_round(cfg, api, self.library)
            return what, what == "unscoped" and rommlib.shots_tell(rommlib.config_value(cfg, "token"))

        def done(res):
            what, tell = res
            if gen != self.conn_gen:
                return
            if what == "off" and again and self.cfg["send_screenshots"] and api.base and self.cfg["token"]:
                self.shots_now(again=False)
            if what not in ("playing", "busy"):
                self.shots_unscoped = what == "unscoped"
            if tell and not self.backup_unscoped and self.scope_said != gen:
                self.scope_said = gen
                self.toast(_("RomM doesn't let this box send screenshots yet: pair again in Settings"), theme.AMBER)
        self.bg(look, done, lambda e: rommlib.log("screenshots: %s" % e))

    def push_sync(self, want):
        """Listen to RomM for games sent to this box (Hear from RomM at once) while want, on the
        connection in use: a game sent, or cancelled, then starts a round at once. The rounds
        every REMOTE_EVERY seconds go on either way."""
        gen, have = self.conn_gen, self.listener
        if have is not None and (not want or have[0] != gen):
            have[1].stop()
            have = self.listener = None
        if want and have is None:
            def heard(name, data, gen=gen):
                if gen == self.conn_gen:
                    self.remote_at = 0.0
            self.listener = (gen, rommlib.Push(self.api, rommlib.config_value(self.cfg, "token"), heard).start())

    REMOTE_STUCK = 300          # a round that never ended (its answer lost) gives way to a new one after this

    def remote_tick(self, now=None):
        """Every REMOTE_EVERY seconds while connected as a device: claim what RomM has for this
        box, queue the new ones, tell RomM how the earlier ones ended, stop the ones cancelled
        there. One round at a time; the network runs off the UI thread."""
        now = time.monotonic() if now is None else now
        cfg, gen = self.cfg, self.conn_gen
        did, want = cfg["device_id"], bool(cfg["remote_install"])
        self.push_sync(bool(did and want and cfg["remote_push"] and self.status == "Online" and self.remote_off != gen))
        if not did or self.status != "Online" or now < self.remote_at or self.remote_off == gen:
            return
        if self.remote_busy and now - self.remote_busy < self.REMOTE_STUCK:
            return
        if not want and self.remote_told == (gen, False):
            return
        self.remote_busy, self.remote_at = now or 1e-9, now + rommlib.REMOTE_EVERY
        api, told = self.api, self.remote_told == (gen, want)

        def end():
            self.remote_busy = 0.0

        def failed(e):
            end()
            if gen != self.conn_gen:
                return
            st = getattr(e, "status", None)
            if st in (401, 403, 404):       # not this box's device (any more), or RomM has installs off
                self.remote_off = gen
                rommlib.log("remote installs: off until the next connect (%s)" % e)
                if st == 401:               # the device was deleted in RomM, and its token with it
                    self.toast(_("RomM no longer knows this box: pair it again by scanning a code"), theme.AMBER)
                elif want:
                    self.toast(_("RomM can't send games to this box: pair it again by scanning a code "
                                 "(or installs are switched off in RomM)"), theme.AMBER)
            else:
                rommlib.log("remote installs: %s" % e)

        def slug_for(rom):
            plat = self.platform_by_id.get(rom.get("platform_id")) or {}
            return plat.get("fs_slug") or str(rom.get("platform_id"))

        def done(events):
            end()
            if gen != self.conn_gen:
                return
            self.remote_told = (gen, want)
            color = theme.AMBER if self.downloader.hold else theme.GREEN
            for ev in events:
                if ev[0] == "cancelled":
                    self.toast(_("Cancelled in RomM: %s") % ev[1].label, theme.AMBER)
                elif ev[0] == "unrecorded":
                    self.toast(str(ev[1]), theme.AMBER)
                elif ev[0] == "answered":
                    rommlib.log("remote installs: %s" % rommlib.remote_answer(*ev[1:]))
                    self.toast(rommlib.remote_answer(*ev[1:]), theme.AMBER)
                elif ev[0] == "set":
                    self.toast_as("queued", _("Sent from RomM: %(game)s — all %(n)d discs queued")
                                  % {"game": ev[1]["title"], "n": ev[2]} + self.hours_note(), color)
                else:
                    self.toast_as("queued", _("Sent from RomM: %s — queued") % rom_title(ev[1]) + self.hours_note(), color)
            if any(ev[0] in ("game", "set") for ev in events):
                self.space_check()
        # the whole round (rommlib.remote_round: rb_watch.py runs the same one while the app is closed)
        self.bg(lambda: rommlib.remote_round(api, did, self.downloader, self.library, self.system_for, slug_for,
                                             want=want, tell=None if told else want,
                                             alive=lambda: gen == self.conn_gen), done, failed)

    # ---- a Switch game's update and DLC (rommlib.romm_extra_files), loaded by Eden
    def eden_state(self, fresh=False):
        """rommlib.eden_state(): read off the UI thread once a session (None until it's in);
        fresh: read now (a choice about to be made on it)."""
        if fresh:
            try:
                self._eden = rommlib.eden_state()
            except OSError:
                self._eden = None
        elif not hasattr(self, "_eden"):
            self._eden = None
            self.bg(rommlib.eden_state, lambda st: setattr(self, "_eden", st), lambda e: None)
        return self._eden

    def sync_switch_keys(self, asked=False):
        """Copy the user's own prod.keys and title.keys from RomM's Switch firmware to Eden, in the
        background: at each connect, saying so only when one was copied or can't be used. asked:
        the setting was just turned on, so say how it went whatever it was."""
        if not self.cfg["switch_keys"]:
            return
        pids = self.platform_ids("switch")
        if not pids and not asked:
            return
        api, was = self.api, getattr(self.api, "down", None)

        def done(r):
            def names(files):                  # (prod.keys, title.keys: one or both)
                return files[0] if len(files) == 1 else _("%(first)s and %(last)s") % {"first": ", ".join(files[:-1]), "last": files[-1]}
            if r["bad"]:
                self.toast(_("%s in RomM's Switch firmware can't be read as Switch keys: not copied") % names(r["bad"]),
                           theme.AMBER)
            if r["copied"]:
                self.toast(_("%s copied from your RomM to Eden") % names(r["copied"]), theme.GREEN)
            if not asked or r["bad"] or r["copied"]:
                return
            if not r["romm"]:
                self.toast(_("No Switch keys in your RomM: add your own prod.keys and title.keys to its Switch "
                             "firmware (none come with the app)"), theme.AMBER)
            elif not r["folder"]:
                self.toast(_("Eden's keys folder isn't here yet: start Eden once, then open this app again"), theme.AMBER)
            elif r["yours"]:
                self.toast(_("Eden has its own %s: left as it is") % names(r["yours"]), theme.AMBER)
            else:
                self.toast(_("Eden has your RomM's Switch keys"), theme.GREEN)

        def err(e):
            if asked:
                self.toast(str(e), theme.RED)
            else:
                api.down = was               # what the header says about the connection stays
        self.bg(lambda: rommlib.fetch_switch_keys(api, pids), done, err)

    def sync_wiiu_keys(self):
        """At each connect, in the background: a Wii U disc on the box with no key gets it from RomM's
        Wii U firmware, and Cemu's keys.txt gets the keys of the discs here (rommlib.wiiu_keys_for_box)."""
        pids = self.platform_ids("wiiu")
        if not pids and not os.path.isdir(os.path.join(rommlib.ROMS_ROOT, "wiiu")):
            return                               # nothing Wii U here or in RomM
        api, was = self.api, getattr(self.api, "down", None)

        def err(e):
            rommlib.log("wiiu keys: %r" % e)
            if api:
                api.down = was               # what the header says about the connection stays
        self.bg(lambda: rommlib.wiiu_keys_for_box(api, pids), lambda n: None, err)

    # ---- the user's own PS4 system modules, from a zip in RomM's PS4 firmware (rommlib.install_ps4_modules)
    ps4_job = None                           # {"stage", "done", "total"} while one is being installed

    def ps4_progress(self):
        """"Downloading 43%" while PS4 system modules are being installed, else None."""
        j = self.ps4_job
        return j and _("%(stage)s %(percent)d%%") % {"stage": _v(j["stage"]), "percent": 100 * j["done"] / j["total"] if j["total"] else 0}

    def get_ps4_modules(self, zips, then=None):
        """Ask, then install PS4 system modules from one of zips (RomM's firmware records)."""
        if self.ps4_job:
            self.toast(_("PS4 system modules: %s") % self.ps4_progress().lower())
            return
        if len(zips) > 1:
            self.modal = ActionMenu(self, _("Which PS4 system modules?"), [
                (z["file_name"], human_size(z.get("file_size_bytes") or 0),
                 lambda z=z: self.get_ps4_modules([z], then)) for z in zips])
            return
        z = zips[0]
        self.modal = Confirm(self, _("Install PS4 system modules?"),
                             _("%(file)s (%(size)s) from your RomM, unpacked to where shadPS4 looks for them. They must be from "
                               "your own console: none come with the app. Keep the app open until it's done.")
                             % {"file": z["file_name"], "size": human_size(z.get("file_size_bytes") or 0)},
                             _("Install"), lambda: self._install_ps4_modules(z, then))

    def _install_ps4_modules(self, z, then):
        api, reserve = self.api, rommlib.keep_free_bytes(self.cfg)
        job = self.ps4_job = {"stage": "Downloading", "done": 0, "total": z.get("file_size_bytes") or 0}
        last = [time.time(), 0]

        def progress(stage, done, total):
            job.update(stage=stage, done=done, total=total)
            limit = self.downloader.speed_limit()
            if stage == "Downloading" and limit:         # Settings' download speed limit
                time.sleep(min(5.0, max(0.0, (done - last[1]) / limit - (time.time() - last[0]))))
            last[:] = [time.time(), done]

        def ended(msg, color):
            self.ps4_job = None
            self.toast(msg, color)
            if then:
                then()
        self.toast(_("Getting PS4 system modules from your RomM…"))
        self.bg(lambda: rommlib.install_ps4_modules(api, z, reserve, progress),
                lambda n: ended(_n("{:,} PS4 system module installed for shadPS4",
                                   "{:,} PS4 system modules installed for shadPS4", n).format(n), theme.GREEN),
                lambda e: ended(str(e), theme.RED))

    def extras_where(self, system=None):
        """Where a game's update and DLC go, as the box's share shows it (a PS4 game's DLC: where
        it's unpacked to, the packages it came as being gone by then)."""
        if system in rommlib.PKG_SYSTEMS:
            return os.path.relpath(rommlib.ps4_dlc_root(), rommlib.USERDATA)
        if system in rommlib.X360_SYSTEMS:
            return os.path.relpath(rommlib.x360_content_root(), rommlib.USERDATA)
        if system in rommlib.PS3_SYSTEMS:
            return os.path.relpath(rommlib.rpcs3_hdd0(), rommlib.USERDATA)
        if system in rommlib.N3DS_SYSTEMS:
            return os.path.relpath(os.path.join(rommlib.azahar_home(), "sdmc"), rommlib.USERDATA)
        if system in rommlib.WIIU_SYSTEMS:
            return os.path.relpath(rommlib.cemu_titles(), rommlib.USERDATA)
        return os.path.relpath(rommlib.extras_home(), rommlib.USERDATA)

    def extras_note(self, system=None):
        """What happens to the update and DLC on this box, for a menu's grey line."""
        if system in rommlib.PKG_SYSTEMS:
            return _("unpacked for shadPS4 in %s") % self.extras_where(system)
        if system in rommlib.X360_SYSTEMS:
            return _("unpacked for xenia in %s") % self.extras_where(system)
        if system in rommlib.PS3_SYSTEMS:
            return _("installed through RPCS3 in %s") % self.extras_where(system)
        if system in rommlib.N3DS_SYSTEMS:
            return _("installed through Azahar in %s") % self.extras_where(system)
        if system in rommlib.WIIU_SYSTEMS:
            return _("installed for Cemu in %s") % self.extras_where(system)
        st = self.eden_state()
        if st == "ready":
            return _("Eden loads them")
        if st == "found":
            return _("Eden can load them")
        return _("saved to %s") % self.extras_where()

    def eden_first(self, go, system=None):
        """Before fetching a game's update and DLC: when Eden is here but doesn't load their
        folder yet, offer to add it to Eden's External Content folders, or to go on without.
        (A PS4 game's: straight on, shadPS4 always looks where they go.)"""
        if system in rommlib.PKG_SYSTEMS or system in rommlib.X360_SYSTEMS or system in rommlib.PS3_SYSTEMS \
                or system in rommlib.N3DS_SYSTEMS or system in rommlib.WIIU_SYSTEMS or self.eden_state(fresh=True) != "found":
            go()
            return
        cfg, root = rommlib.eden_config(), rommlib.extras_root()

        def add():
            try:
                os.makedirs(root, exist_ok=True)
                rommlib.eden_add_dir(cfg, root)
                self.eden_state(fresh=True)
                self.toast(_("Eden loads updates and DLC from %s now") % self.extras_where(), theme.GREEN)
            except (OSError, rommlib.RommError) as e:
                self.toast(_("Eden's settings weren't changed: %s") % (getattr(e, "strerror", None) or e), theme.AMBER)
            go()
        self.modal = ActionMenu(self, _("Let Eden load updates and DLC?"), [
            (_("Add the folder to Eden, then download"),
             _("Changes one setting in %s and keeps a copy of it") % os.path.basename(cfg), add),
            (_("Download without changing Eden"),
             _("Add %s under Eden's External Content yourself") % self.extras_where(), go)])

    def remove_extras(self, rom, then=None):
        title = rom_title(rom)

        def done(freed):
            self.toast(_("Removed %(game)s's update and DLC — %(size)s freed") % {"game": title, "size": human_size(freed)}, theme.GREEN)
            self.space_freed()
            if then:
                then()
        def remove():
            rommlib.not_while_playing()       # (its emulator may hold them open, as when deleting the game)
            return rommlib.remove_extras(rom)
        self.bg(remove, done, lambda e: self.toast(_("Couldn't remove them: %s") % e, theme.RED))

    # ---- Play now: quit, and a waiter has EmulationStation start the game
    def play_entry(self, rom, system=None, title=None, path=None):
        """The "Play now" row for a game's menu: (label, grey line, action),
        the action None (and the grey line saying why) when it can't start now. path: what starts it, when
        that's known (a game from elsewhere: as EmulationStation lists it)."""
        system = system or self.system_for(rom)
        title = title or rom_title(rom)
        why = None
        j = self.downloader.job_for(rom["id"])
        if getattr(self, "updating", False):
            why = _("Wait for the update to finish")
        elif not system:
            why = _("No Batocera system for this platform")
        elif j and j.active:
            why = _("It's still downloading")
        elif path is None:
            path, why = rommlib.play_target(self.library, rom, system, getattr(self.downloader, "es", None))
        if why:
            return (_("Play now"), why, None)
        return (_("Play now"), _("%s closes and the game starts") % APP_NAME, lambda: self.play_now(path, system, title))

    def play_now(self, path, system, title, bios_asked=False):
        """Say what happens, ask first when the system has none of its BIOS files or downloads
        are still running, then quit."""
        lack = [] if bios_asked else rommlib.bios_all_missing(system)
        if lack:
            names = ", ".join(os.path.basename(f) for f in lack[:3]) + ("…" if len(lack) > 3 else "")
            self.modal = Confirm(self, _("%s may not start") % title,
                                 _("%(system)s needs a BIOS file and none is on this box (%(files)s), so the emulator will "
                                   "probably close again. On this box › BIOS files lists them and gets the "
                                   "ones RomM has.") % {"system": self.system_name(system), "files": names},
                                 _("Play anyway"), lambda: self.play_now(path, system, title, bios_asked=True))
            return
        d = self.downloader
        n = 0 if d.hold else d.active_count()
        work = self.work                            # (read once: the batch's thread ends it any time)
        if not n and not work:
            return self._play(path, system, title)
        body = _("%(app)s closes and %(game)s starts.") % {"app": APP_NAME, "game": title}
        if work:
            body += " " + work_note(work)
        if n:
            if self.cfg["background_downloads"]:
                body += " " + _n("{:,} download still running keeps going in the background while you play.",
                                 "{:,} downloads still running keep going in the background while you play.", n).format(n)
            else:
                body += " " + _n("{n:,} download still running is paused and resume next time you open {app}.",
                                 "{n:,} downloads still running are paused and resume next time you open {app}.",
                                 n).format(n=n, app=APP_NAME)
        self.modal = Confirm(self, _("Play %s now?") % title, body, _("Play now"),
                             lambda: self.after_batch(lambda: self._play(path, system, title)))

    def _play(self, path, system, title):
        python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None
        if not rommlib.launch_when_closed(path, system=system, name=title, python=python):
            self.toast(_("Couldn't start %s: open it from EmulationStation") % title, theme.RED)
            return
        self.play_after = path
        rommlib.es_notify(_("Starting %s…") % title)
        rommlib.log("PLAY NOW %s" % path)
        self._quit()

    def space_check(self):
        """After queueing: warn when the whole queue won't fit (it waits for room)."""
        fc = rommlib.queue_forecast(self.downloader.jobs, rommlib.free_bytes(),
                                    rommlib.keep_free_bytes(self.cfg), rommlib.chd_enabled(self.cfg), self.cfg)
        if fc["jobs"] and not fc["fits"]:
            self.toast(_("The queue needs %(need)s more space than this box has free (keeping %(keep)s free). "
                         "Downloads wait until there's room.") % {"need": human_size(fc["short"]), "keep": human_size(fc["keep"])},
                       theme.AMBER)

    def hours_note(self):
        """What keeps what was just queued from starting now, said after "Queued …": Pause all
        (the queue stays paused for them too), or the download hours."""
        if getattr(self.downloader, "hold", False):
            return " — " + _("paused (Activity, {X} Actions resumes)")
        if rommlib.in_download_hours(self.cfg):
            return ""
        return " — " + _("download hours: %s") % rommlib.hours_label(self.cfg["download_hours"])    # i18n: %s: the hours set in Settings ("1 am – 7 am"); this follows "Queued …"

    def rom_status(self, rom):
        """("active"|"failed"|"installed"|"remote", job or None). A finished
        download counts as installed only while its files are still there; a game
        on the box stays installed when a later download of it failed (Download
        again refused: what's there still plays, and can be deleted)."""
        j = self.downloader.job_for(rom["id"])
        if j and j.active:
            return "active", j
        system = self.system_for(rom)
        if system and self.is_here(rom, system):
            return "installed", j if j and j.state == rommlib.Job.DONE else None
        if j and j.state == rommlib.Job.FAILED:
            return "failed", j
        return "remote", None

    def free_space(self):
        """Bytes free for downloads here; while drawing, as last known (look)."""
        return self.look("free", rommlib.free_bytes)

    def disk_free(self):
        """Bytes free in the roms folder, None when it can't be read; while drawing, as last known (look)."""
        return self.look("disk free", lambda: rommlib.free_bytes(default=None))

    def records_stamp(self):
        """library.stamp(): what changes when the app's records do; while drawing, as last known (look)."""
        lib = self.library
        return self.look("stamp", lib.stamp, (id(lib), lib.changes))

    def music_kept(self):
        """rommlib.music_status(): the menu music on this box; while drawing, as last known (look)."""
        return self.look("music", rommlib.music_status)

    def is_here(self, rom, system):
        """library.is_installed(rom, system); while drawing, as last known (look)."""
        lib = self.library
        return self.look(("here", system, rom["id"], rom.get("fs_name"), rom.get("fs_name_no_ext")),
                         lambda: lib.is_installed(rom, system), (id(lib), lib.changes), lambda: lib.likely(rom, system))

    def here_now(self, wait=False):
        """library.is_installed for many games in a row: here(rom, system), each folder and the app's
        records looked at once (Library.here_test). wait: True for what's acted on, not only counted."""
        tests = {}

        def here(rom, system):
            if system not in tests:
                tests[system] = self.library.here_test(system, wait)
            return tests[system](rom)
        return here

    def set_title(self, rom):
        return rommlib.set_title(rom)

    def make_group(self, rom, discs):
        plat = self.platform_by_id.get(rom.get("platform_id")) or {}
        return rommlib.disc_group(plat.get("fs_slug") or str(rom.get("platform_id")), discs,
                                  self.set_title(rom))

    @staticmethod
    def set_entries(lib, dl, group, items, active=None):
        """One disc set's part of a download (rommlib.disc_set_entries)."""
        return rommlib.disc_set_entries(lib, dl, group, items, active)

    def queue_set(self, group, items, system):
        """items: [(rom, system)] of one disc set. Discs already on the box
        join the set instead of downloading again. Returns discs queued."""
        dl = self.downloader
        entries, unrecorded = App.set_entries(self.library, dl, group, items)
        if entries:
            dl.enqueue_many(entries)
        else:
            dl.save_queue()                  # the discs already downloading may have joined the set
        if unrecorded is not None:
            self.toast(str(unrecorded), theme.AMBER)
        elif not entries:                    # everything already here: just make the playlist
            self.bg(lambda: dl._finish_group(group, system),
                    lambda m3u: self.toast(_("Playlist made: %s") % os.path.basename(m3u) if m3u
                                           else _("All discs are already on this box"), theme.GREEN))
        return len(entries)

    def download_set(self, rom, discs):
        system = self.system_for(rom)
        group = self.make_group(rom, discs)
        n = self.queue_set(group, [(r, system) for _, r in discs], system)
        if n:
            self.toast_as("queued", _n("Queued {n:,} disc: {game}", "Queued {n:,} discs: {game}", n).format(n=n, game=group["title"]),
                          theme.GREEN)
            self.space_check()

    def expand_sets(self, items, pool=None):
        """Bulk downloads: give every disc its whole set and a shared group. Runs in a worker
        thread. pool: [(rom, system)] every disc game of the platforms listed, on the box or not
        (a whole platform's listing): a set is put together from it; else (picked games, a
        filtered list, two copies of one disc) it's found in RomM (find_disc_set: a few requests
        a set). Returns [(group|None, [(rom, system)])]."""
        def key_of(r):
            d = rommlib.disc_info(r.get("fs_name_no_ext") or "")
            return (d, (r.get("platform_id"), d[0].lower())) if d else (None, None)

        def title_of(r):
            return (r.get("platform_id"), rommlib.strip_tags(r.get("fs_name_no_ext") or ""))
        known = {}                               # the pool's discs by title: what a set is picked from
        for r, sy in pool or []:
            if key_of(r)[0]:
                known.setdefault(title_of(r), []).append(r)
        out, asked = [], {}
        for r, sy in items:
            d, key = key_of(r)
            if not d:
                out.append((None, [(r, sy)]))
                continue
            if key not in asked:
                asked[key] = []
                out.append(("set", key))
            asked[key].append((r, sy))
        groups, grouped = [], set()
        for it in out:
            if it[0] != "set":
                groups.append(it)
                continue
            # each disc asked for that no set made so far holds starts its own: the discs under one
            # name can be two editions' (plain and "(Limited Edition)"), a set each
            for first, sy in asked[it[1]]:
                if first["id"] in grouped:       # (in a set made already)
                    continue
                if pool:
                    found = rommlib.pick_disc_set(first, known.get(title_of(first)) or [])[0]
                else:
                    found = rommlib.find_disc_set(self.api, first)[0]
                # a disc is in one set only: one a set made already holds isn't lent to a second
                found = [x for x in found or [] if x[1]["id"] not in grouped]
                grouped.add(first["id"])
                if len(found) < 2:
                    groups.append((None, [(first, sy)]))     # a second copy of a disc, a set RomM has one disc of
                    continue
                grouped |= {x["id"] for _, x in found}
                groups.append((self.make_group(first, found), [(x, sy) for _, x in found]))
        return groups

    def queue_bulk(self, chosen, pool=None):
        """Worker side of queue_many: the sets put together (pool: expand_sets'), every game
        queued in one go. Returns (downloads queued, disc sets, an installed.json error or None,
        playlists made)."""
        lib, dl = self.library, self.downloader
        if any(rommlib.disc_info(r.get("fs_name_no_ext") or "") for r, _ in chosen):
            groups = self.expand_sets(chosen, pool)
        else:
            groups = [(None, [it]) for it in chosen]
        active = {j.rom["id"]: j for j in list(dl.jobs) if j.active}
        entries, unrecorded, sets, whole_sets = [], None, 0, []
        extras = self.cfg["bulk_extras"]         # its update and DLC come with a game that has them
        for group, members in groups:
            if not group:
                entries += [(dict(r, _extras=True) if extras and sy in rommlib.EXTRAS_SYSTEMS else r, sy, None)
                            for r, sy in members if not rommlib.gone(r)]
                continue
            sets += 1
            got, bad = App.set_entries(lib, dl, group, members, active)
            entries += got
            unrecorded = bad or unrecorded
            if not got and bad is None:
                whole_sets.append((group, members[0][1]))
        dl.enqueue_many(entries)
        made = 0
        for group, system in whole_sets:         # every disc already here: just the playlist
            try:
                made += bool(dl._finish_group(group, system))
            except Exception as e:
                rommlib.log("group %s: %r" % (group.get("base"), e))
        return len(entries), sets, unrecorded, made

    def queue_many(self, roms, title, after=None, whole=False, what=""):
        """Queue many games already in hand (a list, a collection, picked games): the bulk
        download dialog with them (BulkDownload: what they take, whether it fits). whole: they're
        every game of their platforms, the disc games here among them."""
        self.modal = BulkDownload(self, title, roms=roms, whole=whole, after=after, what=what)

    def bulk_download(self, title, scopes, whole=False, after=None, what="", sets=False):
        """Every game of the scopes ([(label, roms_all arguments[, games expected])]) listed from
        RomM, then the bulk download dialog."""
        self.modal = BulkDownload(self, title, scopes=scopes, whole=whole, after=after, what=what, sets=sets)

    def show_modal(self, m):
        """Open this dialog now, or, while another is open, once it closes (show_waiting)."""
        if self.modal is None or self.modal is m:
            self.modal = m
        else:
            self.modal_waiting = m

    def show_waiting(self):
        m = getattr(self, "modal_waiting", None)
        if m is not None and self.modal is None:
            self.modal, self.modal_waiting = m, None

    def bulk_go(self, chosen, pool=None, after=None):
        """Queue these [(rom, system)] in the background, all at once (queue_bulk), and say so."""
        app = self
        if after:
            after()
        app.toast(_n("Queueing {:,} game…", "Queueing {:,} games…", len(chosen)).format(len(chosen)))

        def queued(res):
            n, sets, unrecorded, made = res
            if unrecorded is not None:
                app.toast(str(unrecorded), theme.AMBER)       # then what was queued all the same
            if not n:
                app.toast(_n("Playlist made: every disc was already on this box",
                             "Playlists made: every disc was already on this box", made)
                          if made else _("Nothing to download — all on this box already"),
                          theme.GREEN if made else theme.AMBER)
                return
            said = _n("Queued {:,} download", "Queued {:,} downloads", n).format(n)
            if sets:
                said += ", " + _n("{:,} multi-disc set kept together", "{:,} multi-disc sets kept together",
                                  sets).format(sets)
            app.toast_as("queued", said + app.hours_note(), theme.AMBER if app.downloader.hold else theme.GREEN)
            app.space_check()
        app.bg(lambda: app.queue_bulk(chosen, pool), queued)

    def space_freed(self):
        """Space was just freed: conversions waiting for room shouldn't wait for
        the next download to be noticed. The worker is flock'd (no-op if running)."""
        self.onbox_soon(1)                       # (and what's on this box is counted again)
        if self.headless:
            return
        if rommlib.conversions_pending():
            self.spawn_helper("rb_chd.py")

    def spawn_helper(self, script):
        rommlib.config_settle()                   # (it reads config.json as it starts)
        rommlib.spawn_detached(script, "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None)

    # ---- navigation
    def push(self, screen):
        self.stack.append(screen)
        screen.enter()

    def pop(self):
        if len(self.stack) > 1:
            gone = self.stack.pop()
            self.stack[-1].enter()
            gone.leave()
            self.show_notes()

    notes_pending = None             # (release, previous version): What's new, waiting for Home

    def _notes_found(self, res):
        self.notes_pending = res
        self.show_notes()

    def show_notes(self):
        """What's new over Home, when it's due and nothing else is open (else on the way back)."""
        if self.notes_pending and len(self.stack) == 1 and self.modal is None:
            rel, prev = self.notes_pending
            self.notes_pending = None
            if rommlib.notes_due(self.cfg):           # not read meanwhile (Settings, What's new)
                self.push(WhatsNewScreen(self, rel, prev))

    def request_quit(self, ask=False):
        """Close the app. ask: B on Home, where one press too many while backing out lands: it asks
        first, the focus on Quit (A leaves, B stays). The hotkey and a second request quit without asking,
        unless something would be stopped or paused by it: that always asks, the focus on Stay."""
        if getattr(self, "updating", False):
            self.toast(_("Finishing the update first: %s closes by itself in a moment") % APP_NAME)
            return
        if getattr(self.modal, "is_quit", False):
            return self.after_batch(self._quit)     # asked twice: quit
        n = self.downloader.active_count()
        work = self.work                            # (read once: the batch's thread ends it any time)
        said = []
        if work:                                    # it runs in the app: closing stops it (#13)
            said.append(work_note(work))
        if self.ps4_job:
            said.append(_("PS4 system modules are still being installed. Quitting stops that; nothing is installed "
                          "until you start it again."))
        if n and not self.cfg["background_downloads"]:
            said.append(_n("{:,} download still running. They're paused and resume "
                           "next time you open RomM-o-Cera (or turn on \"Keep "
                           "downloading after exit\" in Settings).",
                           "{:,} downloads still running. They're paused and resume "
                           "next time you open RomM-o-Cera (or turn on \"Keep "
                           "downloading after exit\" in Settings).", n).format(n))
        if said:
            self.modal = Confirm(self, _("Quit %s?") % APP_NAME, " ".join(said), _("Quit"),
                                 lambda: self.after_batch(self._quit), danger=True,
                                 keep=_("Stay"))     # i18n: the safe choice when quitting: stay in the app
            self.modal.is_quit = True
        elif ask:
            self.modal = Confirm(self, _("Quit %s?") % APP_NAME, "", _("Quit"), self._quit, keep=_("Stay"))
            self.modal.is_quit = True
        else:
            self._quit()

    def _quit(self):
        self.running = False

    def after_batch(self, fn):
        """fn now, or once a batch running in the app (deleting many games) has stopped after
        the one it's on: closing never leaves a game half deleted (#13)."""
        w = self.work
        if not w:
            return fn()
        w["stop"] = True
        self.when_idle = fn
        self.toast(_("Stopping after the game it's on…") if w["what"] == "game" else
                   _("Stopping after the file it's on…"))             # (what: "game" or "file")

    def idle_check(self):
        """Each frame: run what waited for the batch to stop."""
        fn = getattr(self, "when_idle", None)
        if fn and not self.work:
            self.when_idle = None
            fn()

    # ---- main loop
    def _update_found(self, tag):
        if not tag:
            return
        self.update_tag = tag
        if read_marker(".update-notified") == tag:
            return
        self.toast(_("%(app)s %(version)s is out. Settings shows how to update.") % {"app": APP_NAME, "version": tag}, theme.BLUE)
        write_marker(".update-notified", tag)

    def on_pad_change(self):
        if (self.cfg["button_style"] or "auto") == "auto":
            self.resolve_style()
        if self.cfg["theme_auto"]:
            apply_theme(self.theme_key())

    def take_over_downloads(self):
        """A background rb_dl.py may still be working: ask it to hand over,
        then resume whatever is queued (here or left from last time)."""
        self.bg(self.downloader.repair_groups, lambda n: None, lambda e: None)
        try:
            import rb_dl
            # no arguments: the same call works with an rb_dl.py of any version. A
            # worker stops within seconds (an unpack under way rolls back, see
            # rommlib.MOVE_WAIT); only a game being moved into place is waited for.
            was_running = rb_dl.handover()
        except Exception as e:
            rommlib.log("handover: %r" % e)
            was_running = False
        self.track_adopt(rommlib.tracked_load())  # (the worker noted the games it queued for the kept collections)
        n = self.downloader.resume()
        if not self.headless and rommlib.conversions_pending():
            self.spawn_helper("rb_chd.py")        # discs left waiting last time (flock'd: no-op if running)
        if n and self.downloader.hold:
            self.toast(_n("{:,} download waiting — paused (Activity, {{X}} Actions resumes)",
                          "{:,} downloads waiting — paused (Activity, {{X}} Actions resumes)", n).format(n),
                       theme.AMBER)
        elif n:
            self.toast((_n("Resumed {:,} download from the background", "Resumed {:,} downloads from the background", n)
                        if was_running else _n("Resumed {:,} download", "Resumed {:,} downloads", n)).format(n), theme.BLUE)

    def _notice(self, title, sub):
        """One plain frame with two centred lines, for a wait outside the main loop."""
        try:
            c = self.begin()
            cx, cy = c.get_width() // 2, c.get_height() // 2
            text(c, self.fonts.body, title, (cx, cy - S(18)), theme.TEXT, "center")
            text(c, self.fonts.small, sub, (cx, cy + S(22)), theme.DIM, "center")
            self.show()
        except gpu.Lost as e:                     # (what's waited for must go on)
            self.lose_gpu(e)

    def fetch_tools(self, systems=None):
        """Fetch, quietly in the background, a tool a turned-on setting needs when
        there's a reason to (rommlib.tools_to_fetch: an upgrade, or games here it
        would convert; systems: only those, after a download). Pinned by SHA-256
        like any tool download; one toast, and a failure is shown once per version
        (logged every time)."""
        if self.headless:
            return
        self.bg(lambda: rommlib.tools_to_fetch(self.cfg, systems),
                lambda found: [self._fetch_tool(spec, why) for spec, why in found], lambda e: None)

    def _fetch_tool(self, spec, why):
        busy = spec.setting + "_busy"              # the Settings rows that need it show the progress
        if getattr(self, busy, False):
            return
        setattr(self, busy, True)
        mark = "%s-%s" % (spec.slug, spec.pin["version"])
        told = self.__dict__.setdefault("_tools_told", set())
        if mark not in told and read_marker(".tool-fetch-failed") != mark:    # failed before: quietly now
            told.add(mark)                                                  # and once per session
            self.toast(_("Getting %(tool)s for %(purpose)s…") % {"tool": spec.slug, "purpose": _v(spec.purpose) or _("compression")})
        rommlib.log("tools: fetching %s %s by itself (%s)" % (spec.slug, spec.pin["version"], why))

        def install():
            def prog(got, total):
                setattr(self, spec.setting + "_progress", (got / total) if total else None)
            try:
                return rommlib.install_tool(spec, prog)
            finally:
                setattr(self, busy, False)

        def done(paths):
            self.toast(_("%(tool)s %(version)s is ready") % {"tool": spec.slug, "version": spec.pin["version"]}, theme.GREEN)
            if rommlib.conversions_pending():
                self.spawn_helper("rb_chd.py")      # the conversions queued while it was coming

        def failed(e):
            rommlib.log("tools: %s %s couldn't be fetched: %r" % (spec.slug, spec.pin["version"], e))
            if read_marker(".tool-fetch-failed") != mark:     # said once; retried quietly next time
                write_marker(".tool-fetch-failed", mark)
                self.toast(_("Couldn't get %(tool)s (%(why)s); Settings can try again") % {
                    "tool": spec.slug, "why": e if isinstance(e, rommlib.RommError) else e.__class__.__name__}, theme.RED)
        self.bg(install, done, failed)

    def sync_music(self):
        """Bring the menu music folder in step with the Music screen's sources, in the
        background; asked again while one runs, it runs once more after. Off with nothing
        placed: nothing to do."""
        m = self.music
        if self.headless and not getattr(self, "music_in_tests", False):
            return
        if not self.cfg["menu_music"] and not rommlib.music_status()["tracks"]:
            return
        if m["busy"]:
            m["again"] = True
            m["stop"].set()                          # what was asked has changed: the one running ends after its track
            return
        stop = threading.Event()
        m.update(busy=True, done=0, total=0, again=False, stop=stop)
        cancel = _Either(self.music_stop, stop)
        cfg, sel, api, library = dict(self.cfg), self.music_sources(), self.api, self.library

        def finished(res):
            m.update(busy=False, result=res if isinstance(res, dict) else {})
            if m["again"]:
                self.sync_music()
        self.bg(lambda: rommlib.sync_music(api, sel, library, on=cfg["menu_music"], cap=rommlib.music_cap_bytes(cfg),
                                           keep_free=rommlib.keep_free_bytes(cfg), cancel=cancel,
                                           progress=lambda d, t: m.update(done=d, total=t)),
                finished, lambda e: finished({"error": str(e)}))

    def open_jukebox(self):
        """Music's "Play music": what there is to listen to."""
        self.push(JukeboxScreen(self))

    def open_player(self):
        """The list that's playing, with what's playing beside it (the top bar's title is tapped,
        or Play music's first row opened); nothing when that's the screen in front."""
        pl, top = self.player, self.stack[-1]
        if not pl.queue or (isinstance(top, TracksScreen) and top.key == pl.key):
            return
        queue = list(pl.queue)
        self.push(TracksScreen(self, pl.what, lambda: queue, pl.key))

    def startup_checks(self):
        """Things the player must know before anything else."""
        if rommlib.config_unreadable():
            kept = sorted(n for n in os.listdir(rommlib.DATA_DIR) if n.startswith("config.json.bad-"))
            rommlib.load_config()                    # keeps a copy beside it if there isn't one
            kept = sorted(n for n in os.listdir(rommlib.DATA_DIR) if n.startswith("config.json.bad-")) or kept
            self.modal = Confirm(
                self, _("Settings file can't be read"),
                _("config.json has an error, so defaults are in use and nothing is saved over it "
                  "(copy kept: %s). Fix it over SSH and restart, or reset: you then enter the "
                  "server and token again.") % (kept[-1] if kept else "config.json.bad-…"),
                _("Reset settings"), self.reset_config, danger=True)

    def welcome(self):
        """The first-run Welcome over Home, when the box isn't set up yet (its version's notes
        then count as seen: What's new is for updates)."""
        rommlib.notes_start_here(self.cfg)
        if welcome_due(self.cfg) and not self.modal:
            self.push(WelcomeScreen(self))

    def reset_config(self):
        rommlib.reset_config()
        self.cfg.clear()
        self.cfg.update(rommlib.load_config())
        self.downloader.cfg = self.cfg
        self.apply_config(reconnect=True)
        self.toast(_("Settings reset to defaults; the old file is kept"), theme.GREEN)

    def run(self, scripted=None):
        clock = pygame.time.Clock()
        self.startup_checks()
        self.resolve_style()
        apply_theme(self.theme_key())
        self.take_over_downloads()
        lim = rommlib.cache_limit_bytes(self.cfg)
        if lim:                                   # trim the cover cache once per start
            self.bg(lambda: rommlib.prune_cache(lim), lambda r: None, lambda e: None)
        self.load_platforms()
        if not self.headless:
            self.bg(lambda: rommlib.newer_release(self.cfg), self._update_found, lambda e: None)
        self.fetch_tools()
        self.push(HomeScreen(self))
        self.welcome()
        if not self.headless:                     # What's new, once after an update; offline: next time
            cfg = dict(self.cfg)
            self.bg(lambda: notes_at_start(cfg), self._notes_found, lambda e: None)
        self.live = self.live or scripted is None
        if self.live:
            self.downloader.save_aside()
            atexit.register(self.asides.settle)   # (however the app ends)
            self.convs.now()                      # (read by the time Activity or On this box opens)
            lib = self.library                    # (and what the first frames of most screens draw)
            for key, fn, stamp in (("free", rommlib.free_bytes, None), ("disk free", lambda: rommlib.free_bytes(default=None), None),
                                   ("music", rommlib.music_status, None), ("stamp", lib.stamp, (id(lib), lib.changes))):
                self.looker.warm(key, fn, stamp)
        rest = Rest(on=scripted is None and not self.headless)
        last = time.perf_counter()
        while self.running:
            early = []
            if rest.resting and not self.ptr_later:
                # nothing on screen moves till then: a few frames a second, and at once on any input
                ev = pygame.event.wait(max(1, int(1000 * rest.wait)))
                early = [] if ev.type == pygame.NOEVENT else [ev]
                dt = clock.tick() / 1000.0
            else:
                dt = clock.tick(self.fps) / 1000.0
            began = time.perf_counter()
            self.t += dt
            actions = []
            want_text = not self.modal and getattr(self.stack[-1], "text_entry", False)
            if want_text != self.input.text_mode:
                self.input.text_mode = pads.INPUT_MODE["text"] = want_text
                try:
                    (pygame.key.start_text_input if want_text else pygame.key.stop_text_input)()
                except Exception:
                    pass
            events = self.pointer_later() + early + pygame.event.get()
            for ev in events:
                if ev.type == pygame.QUIT:
                    actions.append("quit")
                elif not self.pointer(ev, actions):
                    if ev.type in (pygame.KEYDOWN, pygame.CONTROLLERBUTTONDOWN, pygame.JOYBUTTONDOWN) \
                            and not self.headless:
                        pygame.mouse.set_visible(False)
                    self.input.handle(ev, actions)
            self.input.repeats(actions)
            if scripted is not None:
                actions += scripted(self)
            with self.lock:
                fns, self.events_from_threads = self.events_from_threads, []
            for fn in fns:
                fn()
            for a in actions:
                self.dispatch(a)
            self.tick_downloads()
            self.remote_tick()
            self.track_tick()
            self.onbox_tick()
            self.idle_check()
            self.show_waiting()
            self.player.tick()
            drawing = time.perf_counter()
            try:
                self.draw()
                drawn = time.perf_counter()
                was, still = rest.resting, rest.still
                rest.frame(bool(events or actions or fns) or self.perf.busy, draw.MOTION[0], self.rate())
                if self.screen is not None:
                    self.perf.overlay(self.canvas)
                    if not was:
                        self.hold()
                    self.show()
            except gpu.Lost as e:
                self.lose_gpu(e)                  # this frame is lost with it, the next one isn't
                continue
            shown = time.perf_counter()
            self.perf.frame(shown - last, drawing - began, drawn - drawing, shown - drawn,
                            len(getattr(self.canvas, "ops", ())), still)
            last = shown
        self.on_exit()

    # ---- touch / mouse: screens register tap targets while drawing
    def hit(self, rect, fn):
        self.targets.append((pygame.Rect(rect), fn))

    def to_logical(self, pos):
        if self.screen is None:
            return pos
        sw, sh = self.screen.get_size()
        cw, ch = self.canvas.get_size()
        return ((pos[0] - (sw - cw) // 2) / theme.K, (pos[1] - (sh - ch) // 2) / theme.K)

    DRAG_STEP = 46
    TAP_SETTLE, TAP_NEAR = 0.35, 28     # a double tap: this soon after a tap, this near it

    def pointer(self, ev, actions):
        """A tap or click acts on what was under it when pressed, if it's let go
        on the same thing; a finger's drag and the wheel scroll. Returns True
        if the event was a pointer event."""
        t = ev.type
        if t not in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION, pygame.MOUSEWHEEL):
            return False
        if self.tapped or self.ptr_later:
            # a tap acted since the last frame was drawn: what's on screen is
            # about to change, so the rest waits for the next frame's targets
            self.ptr_later.append(ev)
            return True
        if t == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            at, was, where = self.last_tap
            p = self.to_logical(ev.pos)
            if time.time() - at < self.TAP_SETTLE and abs(p[0] - where[0]) <= self.TAP_NEAR \
                    and abs(p[1] - where[1]) <= self.TAP_NEAR and not self.same_target(self.target_at(p), was):
                # the second tap of a double tap, and something else is under it now: it was aimed at
                # what the first one hit (a row, not the Delete button or the setting that took its place)
                self.ptr = None
                return True
            touch = bool(getattr(ev, "touch", False))
            # show the cursor for a real mouse click only (evmapy maps the right
            # stick to a mouse, which must not make it pop up; touch needs none)
            if not touch and not self.headless:
                pygame.mouse.set_visible(True)
            p = self.to_logical(ev.pos)
            self.ptr = {"start": p, "y": p[1], "moved": False, "touch": touch,
                        "hit": self.target_at(p), "on": (self.stack[-1], self.modal)}
        elif t == pygame.MOUSEMOTION:
            if self.ptr and ev.buttons and ev.buttons[0]:
                p = self.to_logical(ev.pos)
                if abs(p[1] - self.ptr["start"][1]) > 14 or abs(p[0] - self.ptr["start"][0]) > 14:
                    self.ptr["moved"] = True
                # only a finger drags the list (up: content moves on): a mouse has its
                # wheel, and a click must never turn into a scroll (the pointer can jump while held)
                while self.ptr["touch"] and p[1] - self.ptr["y"] <= -self.DRAG_STEP:
                    actions.append("down")
                    self.ptr["y"] -= self.DRAG_STEP
                while self.ptr["touch"] and p[1] - self.ptr["y"] >= self.DRAG_STEP:
                    actions.append("up")
                    self.ptr["y"] += self.DRAG_STEP
        elif t == pygame.MOUSEBUTTONUP and ev.button == 1:
            ptr, self.ptr = self.ptr, None
            if ptr and not (ptr["moved"] and ptr["touch"]) and ptr["on"] == (self.stack[-1], self.modal):
                hit = self.target_at(self.to_logical(ev.pos))
                if self.same_target(hit, ptr["hit"]):
                    self.tapped = True
                    self.last_tap = (time.time(), hit, self.to_logical(ev.pos))
                    self.press(hit)
        elif t == pygame.MOUSEWHEEL:
            actions += ["up" if ev.y > 0 else "down"] * min(5, abs(ev.y))
        return True

    def pointer_later(self):
        """Pointer events held back until a frame was drawn after a tap."""
        later, self.ptr_later = self.ptr_later, []
        return later

    def target_at(self, pt):
        """(rect, fn) of the topmost tap target under pt in the frame on
        screen (only the dialog's while one is open), or None."""
        cands = self.targets[self.modal_from:] if self.modal else self.targets
        return next(((r, fn) for r, fn in reversed(cands) if r.collidepoint(pt)), None)

    @staticmethod
    def same_target(a, b):
        """The same thing on screen: same place, and the same row (a target's
        fn is a lambda with its row in its defaults, made anew each frame)."""
        if a is None or b is None:
            return a is b
        fa, fb = a[1], b[1]
        return a[0] == b[0] and (fa is fb or (fa is not None and fb is not None and
                                             fa.__code__ is fb.__code__ and fa.__defaults__ == fb.__defaults__))

    def tap(self, pt):
        self.press(self.target_at(pt))

    def press(self, hit):
        if hit:
            if hit[1]:
                self.sfx.play("ok")
                hit[1]()
        elif self.modal:
            self.dispatch("back")              # tap outside a dialog closes it

    def dispatch(self, a):
        if a.startswith("text:"):
            top = self.stack[-1]
            if not self.modal and hasattr(top, "type_text"):
                self.sfx.play("move")
                top.type_text(a[5:])
            return
        snd = SOUND_FOR.get(a)
        moving = snd in ("move", "page")
        before = self.nav_state() if moving else None
        if snd and not moving:
            self.sfx.play(snd)
        if a == "padchange":
            self.log_pads()
            self.on_pad_change()
            return
        if a == "quit":
            self.request_quit()
            return
        if self.modal:
            self.modal.action(a)
            self._moved_sound(snd, before)
            return
        if a == "select" and not isinstance(self.stack[-1], DownloadsScreen):
            self.push(DownloadsScreen(self))
            return
        if a == "start" and len(self.stack) > 1 and not getattr(self.stack[-1], "own_start", False):
            for s in self.stack[1:]:
                s.remember()                       # (a text's place: Home is a way out of it too)
            del self.stack[1:]
            self.make_custom_theme()               # Custom's unsaved colours aren't kept either
            apply_theme(self.theme_key())          # a theme being previewed (Settings, Theme) isn't kept
            self.stack[0].enter()
            return
        top = self.stack[-1]
        if a != "back" and getattr(top, "planning", None) and getattr(top, "PLAN_PILL", False):
            return                                 # working out a menu or a confirm (Screen.plan): Back leaves
        top.action(a)
        self._moved_sound(snd, before)

    def nav_state(self):
        """What a move/page could change: focus, scroll, keyboard cursor,
        menu row, screen/dialog identity."""
        with self.framed():
            return self._nav_state()

    def _nav_state(self):
        out = [len(self.stack), id(self.modal), id(self.stack[-1]), self.stack[-1].nav_key()]
        for o in (self.stack[-1], self.modal):
            if o is not None:
                out += [getattr(o, k, None) for k in ("sel", "scroll", "r", "c", "region_i")]
        ents = self.modal.entries if isinstance(self.modal, ActionMenu) else None
        if ents:                                   # in-place switches / choices in a menu
            out.append(tuple(e[3] if e and len(e) > 3 else None for e in ents))
        out.append(repr(sorted(self.cfg.items())))   # Settings rows cycled with left/right
        return tuple(out)

    def _moved_sound(self, snd, before):
        # held at the top/bottom of a list, repeats change nothing: stay quiet
        if before is not None and self.nav_state() != before:
            self.sfx.play(snd)

    READY_EVERY = 8.0           # seconds: during a big run, finished games are announced together this often

    def tick_downloads(self):
        J, board = rommlib.Job, self.downloader.board()
        waiting, going, ready, failed = len(board.pending), bool(board.active), [], []
        if board is not getattr(self, "_ticked", None):     # (every frame: only a changed queue is gone through)
            self._ticked = board
            for j in board.finished:
                if j.state in (J.DONE, J.FAILED) and not getattr(j, "_announced", False) \
                        and not getattr(j, "restored", False):  # (restored: an earlier session's, from the saved history)
                    j._announced = True
                    (ready if j.state == J.DONE else failed).append(j)
        # what this run has finished, for Activity's bar: a finished download leaves the queue, its
        # bytes stay counted till nothing is left to download (Clear finished doesn't set it back)
        self.run_done = 0 if not waiting else getattr(self, "run_done", 0) + \
            sum(max(j.total_bytes or j.rom.get("fs_size_bytes") or 0, j.done_bytes) for j in ready)
        # and how many games it finished, for its "12 of 4,411 done": counted from the same start, so
        # the rows of a run that ended (still listed) aren't done games of the next one
        self.run_n = 0 if not waiting else getattr(self, "run_n", 0) + len(ready)
        # the queue's pace, measured from its start wherever you are: Activity has it when opened
        meter = getattr(self, "dl_rate", None) or RateMeter()
        self.dl_rate = meter
        meter.rate(self.downloader.jobs, going and not self.downloader.hold, time.time())
        big = waiting >= DownloadsScreen.RUN_SHOWN       # (as Activity's header tells a big run)
        quiet = not rommlib.config_value(self.cfg, "notify_app")   # Settings: no "Ready" popups
        for j in ready:
            if quiet:
                pass                                                     # Activity still lists it
            elif big:
                self._ready_n = getattr(self, "_ready_n", 0) + 1          # told together, below
            else:
                self.toast_ready(j)
            self.onbox_note(j.rom, j.system)
            if j.chd_queued and not self.headless:
                self.spawn_helper("rb_chd.py")   # flock'd: no-op if already running
            if j.system in self.TOOL_SYSTEMS:
                self.fetch_tools({j.system})     # a first Wii U game: its converter's tool
        n, now = getattr(self, "_ready_n", 0), time.time()
        due = not big or now - getattr(self, "_ready_at", 0) >= self.READY_EVERY
        if not big:
            self._told_failed(now)                  # the ones held back first, then these by name
        for j in failed:
            if big:                     # told together, as the ready ones are: not a red popup each
                self._failed_n = getattr(self, "_failed_n", 0) + 1
                self._failed_one = self._failed_one if self._failed_n > 1 else j
            else:
                self.toast(_("Failed: %(game)s — %(why)s") % {"game": j.label, "why": j.message}, theme.RED)
        if n and due:
            self._ready_n, self._ready_at = 0, now
            self.toast_as("done", _n("Ready: {:,} more game · {{SELECT}} Activity lists them",
                          "Ready: {:,} more games · {{SELECT}} Activity lists them", n).format(n),
                       theme.GREEN)
        if due:
            self._told_failed(now)
        self.watch_conversions()
        self.install_tick()

    def _told_failed(self, now):
        """Say the failures a big run held back (tick_downloads): one by name, more as a count."""
        nf = getattr(self, "_failed_n", 0)
        if nf:
            self._failed_n, self._ready_at = 0, now
            j = self._failed_one
            self.toast(_("Failed: %(game)s — %(why)s") % {"game": j.label, "why": j.message} if nf == 1 else
                       _n("{:,} download failed · {{SELECT}} Activity, {{X}} Actions retries them",
                          "{:,} downloads failed · {{SELECT}} Activity, {{X}} Actions retries them", nf).format(nf),
                       theme.RED)

    def install_tick(self, now=None):
        """At the start, then every INSTALL_EVERY seconds: the games whose emulator install had to
        wait (a 3DS .cia or a PS3 package that arrived while a game ran or the app was closed, or
        whose install was cut off) are installed, off the UI thread; each waits on while a game runs.
        One small file is looked for; one round at a time."""
        now = time.monotonic() if now is None else now
        if self.headless or getattr(self, "_install_busy", False) \
                or now - getattr(self, "_install_at", -rommlib.INSTALL_EVERY) < rommlib.INSTALL_EVERY:
            return False
        self._install_at = now
        first, self._install_swept = not getattr(self, "_install_swept", False), True
        if not first and not rommlib.pending_installs():
            return False                        # (the first round also deletes installers no longer needed)
        self._install_busy = True

        def done(n):
            self._install_busy = False
            if n:                               # what starts a game changed: its page looks again
                self.library.changes += 1
        self.bg(self.downloader.install_pending, done, lambda e: done(0))
        return True

    CONV_WATCH = 10.0           # seconds between looks for a conversion worker that died mid-task

    def watch_conversions(self, now=None):
        """A conversion worker killed or crashed mid-task (its chd-current.json names
        a process that's gone) is started again, so the task doesn't sit there as
        converting until the app is closed. One small file read every CONV_WATCH."""
        now = time.monotonic() if now is None else now
        if self.headless or now - getattr(self, "_conv_watch_at", -self.CONV_WATCH) < self.CONV_WATCH:
            return False
        self._conv_watch_at = now
        if not rommlib.conversion_worker_gone():
            return False
        rommlib.log("chd: the conversion worker stopped mid-task; starting it again")
        self.spawn_helper("rb_chd.py")           # it clears the stale file and takes the task up again
        return True

    def toast_ready(self, j):
        """A finished download: "Ready", and when it can start now, where Play
        now is (tapping the toast plays it)."""
        cfg = dict(self.cfg)

        def packed():                           # (it may walk the game's folder)
            return None if getattr(j, "chd_task", None) else \
                rommlib.not_unpacked(j.system, self.library.paths_for(j.rom, j.system), cfg)
        self.off(packed, lambda why: self._toast_ready(j, why), lambda e: self._toast_ready(j, None))

    def _toast_ready(self, j, packed):
        title = (j.group.get("title") or j.label) if j.group else j.label
        play = self.play_entry(j.rom, j.system, title)[2]
        if packed:
            self.toast(_("Downloaded: %(game)s · %(why)s") % {"game": j.label, "why": packed}, theme.AMBER)
        elif getattr(j, "chd_task", None) and rommlib.needed_to_play(getattr(j, "chd_mode", None)):
            # a disc that can't start until it's set up: not "Ready" yet (Activity shows it getting ready)
            self.toast(_("Downloaded: %s · it plays once it's set up") % j.label, theme.AMBER)
        elif getattr(j, "save_restored", False):
            self.toast_as("done", _("Ready, with your save from RomM: %s") % j.label, theme.GREEN, tap=play)
        elif play:
            self.toast_as("done", _("Ready: %s · Play now from {SELECT} Activity") % j.label, theme.GREEN, tap=play)
        else:
            self.toast_as("done", _("Ready: %s") % j.label, theme.GREEN)

    def on_exit(self):
        rommlib.config_settle()                   # what was being written in the background is on disk before anything
        self.downloader.save_aside(False)         # else happens: the helpers started below, a restart
        for s in self.stack:
            try:
                s.remember()                      # what a screen remembers (a text's place), as Back saves it
            except Exception as e:                # noqa: BLE001  (never in the way of quitting)
                rommlib.log("exit: %s not kept: %r" % (s.__class__.__name__, e))
        rommlib.stop_running_checks()             # a Check games tool (chdman, dolphin-tool…) must not outlive the app
        self.asides.settle()                      # (what the screens just remembered, too)
        self.track_unsaved_save()                 # (a collection no longer kept: on disk before a background downloader reads it)
        self.music_stop.set()                     # a menu-music sync ends after the track it's on; the next start goes on
        self.player.stop()
        pending = 0 if self.downloader.hold else self.downloader.pending_count()
        # keeps them in download-queue.json, and kills a running 7z before it returns:
        # its thread dies with this process, and a 7z left running would go on
        # writing into a folder the next unpack (rb_dl) sweeps as abandoned
        self.downloader.pause_all()
        self._finish_moves()
        if self.headless or getattr(self, "updated", None):
            return                            # updated: it all carries on when the new version starts
        if not getattr(self, "play_after", None):     # (Play now's waiter is that net too)
            # the screen goes back to ES: a net under that for half a minute, where the compositor keeps a log
            rommlib.watch_es_when_closed(python="/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None)
        if rommlib.remote_background(self.cfg):
            self.spawn_helper("rb_watch.py")  # takes the games sent from RomM from here on (one at a time: flock)
        if pending and self.cfg["background_downloads"]:
            self.spawn_helper("rb_dl.py")     # finishes the queue while you play
            if getattr(self, "play_after", None) and os.path.exists(rommlib.GAMELIST_QUEUE):
                self.spawn_helper("rb_finalize.py")   # Play now: ES must list the game before the queue is done
            return                            # it runs CHD + gamelist merge when done
        if os.path.exists(rommlib.GAMELIST_QUEUE):
            self.spawn_helper("rb_finalize.py")
        if rommlib.conversions_pending():
            self.spawn_helper("rb_chd.py")

    def _finish_moves(self):
        """Pause all stops an unpack where it is (its private folder is swept
        later; the archive stays), except a game whose files are being moved into
        place: that is waited for, up to rommlib.MOVE_WAIT (30 s), with a
        frame saying why the app hasn't closed yet once it takes a moment."""
        if self.headless:
            return                                # tests and the screenshot harness never wait

        def tick(busy, waited):
            pygame.event.pump()
            if waited >= 1:
                self._notice(_n("Putting {:,} game in place", "Putting {:,} games in place", len(busy)).format(len(busy)),
                             _("The app closes when it's done"))
        self.downloader.wait_moves(rommlib.MOVE_WAIT, tick)

    # ---- drawing
    def once(self, key, fn):
        """fn(), worked out once a frame however often what's drawn asks for it; outside of drawing: now."""
        if self.frame is None:
            return fn()
        if key not in self.frame:
            self.frame[key] = fn()
        return self.frame[key]

    def look(self, key, fn, stamp=None, first=None, keep=None):
        """fn(), an answer from the disk. While drawing: the last one, asked for again in the background
        (rbui/look.py: stamp, first, keep). Anywhere else, so for whatever is acted on: as it is now."""
        if self.frame is None:
            return fn()
        if not self.live:                       # (a test, a screenshot: the truth, once a frame)
            return self.once(key, fn)
        return self.looker.get(key, fn, stamp, first, keep)

    @contextlib.contextmanager
    def framed(self):
        """What's inside sees one frame: once() and look() remember."""
        was, self.frame = self.frame, {} if self.frame is None else self.frame
        try:
            yield
        finally:
            self.frame = was

    def draw(self):
        with self.framed():
            self._draw()

    def _draw(self):
        draw.NOW, draw.MOTION[0] = self.t, math.inf      # the scrolling texts' clock; what moves says so
        c = self.begin()
        self.targets, self.tapped = [], False
        if self.big_picture and self.big_picture[0] not in self.stack:
            self.big_picture = None             # its screen went (Menu took the app Home): so does the picture
        top = self.stack[-1]
        if getattr(top, "full_screen", False):  # the screen alone: no app bar, no hint bar
            top.draw(c)
            self.draw_over(c, top)
            return
        # subtle top glow
        rrect(c, theme.BG2, (0, 0, W, 64), 0)
        hline(c, theme.LINE, (0, 64), (W, 64))
        # logo
        rrect(c, theme.ACCENT, (24, 16, 34, 34), 9)
        text(c, self.fonts.h3, "R", (41, 33), ink_on(theme.ACCENT), "center")
        text(c, self.fonts.h2, APP_NAME, (68, 33), theme.TEXT, "midleft")
        x = 68 + int(measure(self.fonts.h2, APP_NAME)) + 14
        self.hit((16, 8, x - 16, 50), lambda: self.dispatch("start") if len(self.stack) > 1 and not getattr(
            self.stack[-1], "own_start", False) else None)      # (there Start saves what's typed: the logo never does)
        if len(self.stack) > 1:
            self.hit((x, 8, 520, 50), lambda: self.dispatch("back"))
        # right side status, first: the crumbs get the room it leaves
        n = self.downloader.active_count()
        rx = W - 24
        gap = 0                                   # between the pill below and a label left of it
        if not getattr(top, "setting_up", False):  # (Welcome asks for the server: no connection to tell of yet)
            label = self.status_label()
            online = self.status == "Online" and not getattr(self.api, "down", None)
            dot = theme.GREEN if online else (theme.AMBER if self.status == "Connecting…" else theme.RED)
            r = text(c, self.fonts.small, label, (rx, 33), theme.DIM, "midright")
            circle(c, dot, (r.left - 12, 33), 5)
            rx = r.left - 30
        work = getattr(self, "work", None)       # (read once: the batch's thread ends it any time)
        if work:                                 # deleting many games: how far along, beside the queue
            r = text(c, self.fonts.small, work_label(work), (rx, 33), theme.BLUE, "midright")
            rx, gap = r.left - (24 if n else 0), 24
        if n:
            busy = rommlib.Job.DOWNLOADING
            j = next((j for j in self.downloader.board().going if j.state == busy), None)
            label = _("{n:,} in queue, {speed}/s").format(n=n, speed=human_size(j.speed)) if j and j.speed and not j.stalled() else \
                _("{:,} in queue").format(n)
            r = text(c, self.fonts.small, label, (rx, 33), theme.BLUE, "midright")
            rx, gap = r.left, 26
        if self.player.active() and self.player.current():      # what's playing: a tap opens its list
            on = self.player.state == "playing"
            cur = self.player.current()
            title, where = track_title(cur), cur.get("album") or cur.get("game_name") or ""
            tw = min(200, int(measure(self.fonts.small, title)) + 1)
            ww = min(190, int(measure(self.fonts.small, where)) + 1) if where and where != title else 0
            w = 32 + tw + (10 + ww if ww else 0) + 14
            pill = pygame.Rect(rx - gap - w, 17, w, 32)      # a pill: it's a button
            rrect(c, theme.PANEL_HI, pill, 16)
            play_mark(c, theme.ACCENT_HI if on else theme.DIM, (pill.left + 18, 33), paused=self.player.state == "paused")
            tr = text(c, self.fonts.small, title, (pill.left + 32, 33), theme.TEXT if on else theme.DIM, "midleft", maxw=tw)
            if ww:                                     # the soundtrack it's from, quieter
                text(c, self.fonts.small, where, (tr.right + 10, 33), theme.FAINT, "midleft", maxw=ww)
            self.hit((pill.left - 4, 8, pill.width + 8, 50), self.open_player)
            rx = pill.left - 4
        crumbs = list(top.crumbs())
        # one rule, whatever the status shows this second: the crumbs keep clear of room for the
        # connection and a queue, so a download starting or ending never changes how they collapse
        sm = self.fonts.small
        said = "" if getattr(top, "setting_up", False) else self.status_label()
        budget = measure(sm, said) + 30 + measure(sm, _("{n:,} in queue, {speed}/s").format(
            n=88, speed="88.8 MB")) + 26
        room = min(rx, W - 24 - budget)            # (how they collapse; the last one may use what's free now)

        def width(cs):
            return sum(18 + min(T(380), int(measure(self.fonts.h3, cr))) + 12 for cr in cs)
        # too long: the earliest crumbs give way to one "…", the last two kept while they fit
        if x + width(crumbs) > room - 24:
            tries = [["…"] + crumbs[k:] for k in range(1, len(crumbs))]
            crumbs = next((t for t in tries if x + width(t) <= room - 24), tries[-1] if tries else crumbs)
        for k, crumb in enumerate(crumbs):
            text(c, self.fonts.h3, "›", (x, 32), theme.FAINT, "midleft")
            x += 18
            mw = max(0, min(T(380), rx - 24 - x))
            if measure(self.fonts.h3, crumb) > mw:          # never cut with "…": a platform's short name,
                crumb = short_platform(crumb)               # then a size down, then it slides
            r = fit_line(c, crumb, (x, 33), theme.DIM, mw, (self.fonts.h3, self.fonts.body), "midleft", bg=theme.BG2,
                         slot=("crumb", k))
            x = r.right + 12
        top.draw(c)
        if isinstance(top, ListScreen):
            top.draw_bubble(c)                 # the letter (or system) an L2/R2 jump landed on
        self.draw_footer(c, top)
        self.draw_over(c, top)

    def draw_over(self, c, top):
        """What's drawn over the screen: an open dialog (with its own hint bar), then the toasts."""
        self.modal_from = len(self.targets)
        if self.modal:
            self.modal_hints = None
            self.modal.draw(c)
            # one rule for every dialog, menu and picker: it owns the hint bar while it's open (its
            # own buttons, over its veil), never the page's behind it
            if self.modal is not None and not self.modal_hints:
                own = getattr(self.modal, "hints", None)
                self.modal_hints = (own() if callable(own) else None) or [("A", _("Choose")), ("B", _("Back"))]
            # (the question before quitting says its two choices on its own buttons: the bar stays the
            # page's, dimmed with it, so backing into and out of it changes nothing down there)
            if self.modal_hints and not getattr(self.modal, "is_quit", False):
                rrect(c, theme.BG, (0, H - 46, W, 46), 0)
                self.draw_footer(c, top, self.modal_hints)
        self.draw_toasts(c)

    modal_hints = None                 # the open dialog's choices, (token, label) each, as it last drew them

    def draw_footer(self, c, top, modal_hints=None):
        """The hint bar: what the screen's buttons do, the global ones at the right (the version
        is in Settings and on the update screen, not here); modal_hints: a dialog's choices
        instead, without the global ones (they don't act while it's open)."""
        hline(c, theme.LINE, (0, H - 46), (W, H - 46))
        # right side first (the two global buttons): the hints get what's left
        rx = W - 24
        globals_ = [("START", "Home"), ("SELECT", "Activity")]
        if getattr(top, "own_start", False) or len(self.stack) == 1:
            globals_ = [g for g in globals_ if g[0] != "START"]     # Start means something else here
        if isinstance(top, DownloadsScreen):
            globals_ = [g for g in globals_ if g[0] != "SELECT"]
        if modal_hints:
            globals_ = []
        hints = modal_hints or top.hints()
        small = self.fonts.small

        def width(hs, gap=22):
            return sum(glyph_width(self.fonts, b) + 8 + measure(small, lab) + gap for b, lab in hs)
        names = [{"Home": _("Home"), "Activity": _("Activity")}[label] for _b, label in globals_]
        named = sum(glyph_width(self.fonts, b) + 8 + measure(small, n) + 22 for (b, _l), n in zip(globals_, names))
        # too long, in turn: page up/down go (L1/R1 still work), the two global buttons show their
        # glyphs only (they're the same everywhere), the hints sit closer
        if 24 + width(hints) > rx - named:
            hints = [h for h in hints if h[0] not in ("L", "R")]
        bare = 24 + width(hints) - 22 > rx - named        # (no gap after the last)
        if bare:
            names = ["" for _n in names]
        for (btn, _label), label in zip(globals_, names):
            gw = glyph_width(self.fonts, btn)
            r = text(c, small, label, (rx, H - 23), theme.DIM, "midright") if label else pygame.Rect(rx + 8, H - 34, 0, 22)
            button_glyph(c, self.fonts, btn, r.left - 8 - gw, H - 34)
            self.hit((r.left - 16 - gw, H - 46, r.width + gw + 24, 46),
                     lambda a=TOKEN_ACTION[btn]: self.dispatch(a))
            rx = r.left - 8 - gw - 22
        gap = 22 if 24 + width(hints) - 22 <= rx else 12
        if 24 + width(hints, gap) - gap > rx:          # still too long (larger text): the hints a size smaller,
            small = self.fonts.tiny                     # then L2/R2's goes (it still works) before any is dropped
            if 24 + width(hints, gap) - gap > rx:
                hints = [h for h in hints if h[0] != "L2 R2"]
        fx = 24
        for k, (btn, label) in enumerate(hints):
            if fx + glyph_width(self.fonts, btn) + 8 + measure(small, label) > rx:
                for _b, lab in hints[k:]:
                    draw.fit_note("dropped", lab, small, rx - fx, measure(small, lab))
                break
            x0 = fx
            gw = button_glyph(c, self.fonts, btn, fx, H - 34)
            fx += gw + 8
            r = text(c, small, label, (fx, H - 23), theme.TEXT, "midleft")
            if btn in TOKEN_ACTION:
                self.hit((x0 - 8, H - 46, r.right - x0 + 16, 46), lambda a=TOKEN_ACTION[btn]: self.dispatch(a))
            if btn in TOKEN_BACK:                    # a two-way control: its left half goes the other way
                self.hit((x0 - 8, H - 46, gw // 2 + 8, 46), lambda a=TOKEN_BACK[btn]: self.dispatch(a))
            fx = r.right + gap

    TOAST_W = 900                  # the widest a toast's pill gets

    def draw_toasts(self, c):
        draw.fit_layer()                         # (the fit check: a toast is over the screen)
        now = time.time()
        self.toasts = [t for t in self.toasts if t[2] > now][-3:]
        y = H - 64
        top = self.stack[-1] if self.stack else None
        said = top.planning_note() if self.modal is None and getattr(top, "PLAN_PILL", False) else ""
        # (a screen working out a game's menu, with no line of its own to say so: lowest, while it lasts)
        for t in ([[said, theme.AMBER, 0, 1, None]] if said else []) + list(reversed(self.toasts)):
            msg, color = t[0], t[1]
            if t[3] > 1:
                msg = "%s  ×%d" % (msg, t[3])
            w = min(self.TOAST_W, rich_width(self.fonts, self.fonts.body, msg) + 52)
            r = pygame.Rect(0, 0, w, 40)
            r.midbottom = (W // 2, y)
            rrect(c, theme.PANEL_HI, r, 20)
            circle(c, color, (r.left + 18, r.centery), 5)
            marquee(c, self.fonts.body, msg, (r.left + 30, r.centery), theme.TEXT, maxw=w - 44, anchor="midleft",
                    slot=("toast", t[0]))
            if len(t) > 4 and t[4] and self.modal is None:     # never tapped through an open dialog
                self.hit(r, t[4])
            y -= 48
