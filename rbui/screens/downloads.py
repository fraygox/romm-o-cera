"""Activity: the downloads, and the conversions on this box, on one screen."""
import math
import os
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import draw, pads, theme
from rbui.theme import T, W
from rbui.draw import fit_line, glyph_width, measure, rich_width, scrollbar, text
from rbui.screens.base import follow, ListScreen
from rbui.screens.box_data import (RESULT_LABELS, conversion_left, conversion_status, games_count, short_reason,
                                   room_note, work_label, result_line, time_left)
from rbui.screens.compress import CompressScreen
from rbui.screens.installed import ConversionsScreen
from rbui.screens.check import AuditScreen
from rbui.modals import ActionMenu, Confirm, what_goes
from rbui.widgets.gamegrid import short_platform
from rbui.widgets.spotlight import game_art, hero_frame, hero_words, M, tab_row, TEXT_W
from rbui.widgets.spotlist import (CONTENT_BOTTOM, COVER_W, cover_lead, door_h, door_row, list_top, mark_lead, ROW_GAP,
                                   ROW_H, row_pitch, row_rect, rows_fit, spot_row, STATE_W)

STATE_W_ACT = 300           # Activity's state column: a bar and its words, or why it waits or failed
SPEED_TAU = 5.0             # seconds: the headline's speed is smoothed over about this long
RATE_WINDOW = 60.0          # seconds: once it has RATE_MIN of them, the bytes that came in over this long
LABEL_HOLD = 2.0            # seconds a new headline must last before it replaces the one shown
RATE_MIN = 3.0              # set the pace (many small files: the time between them counts too)
NOT_PLAYABLE_TTL = 30       # seconds: a finished row's "not playable" is asked again this often when it hangs on files
                            # outside the game's own (and at once when those change)
RESULT_COLOURS = {"ok": "GREEN", "failed": "RED", "stopped": "AMBER", "skipped": "AMBER", "waiting": "AMBER"}
PAUSED_WHY = {"hold": N_("paused by you"), "game": N_("paused while you play"),      # (_v() where drawn)
              "es": N_("paused while ES is busy")}


def sentence(msg):
    """msg starting with a capital, the rest as it is (str.capitalize would turn
    "ES" into "es"); never a file name it starts with ("installed.json")."""
    first = msg.split(" ", 1)[0]
    return msg if "." in first or "/" in first else msg[:1].upper() + msg[1:]


def warning(j):
    """A finished job's warning (a step after it went in didn't go through): the engine's j.warn; for
    one from an older history file, which lacks it, what its (English) message says after ", but "."""
    return getattr(j, "warn", "") or (j.message or "").partition(", but ")[2]


class RateMeter:
    """How fast the queue really goes: the bytes downloads add, over the time they took,
    the last RATE_WINDOW seconds of it. Unlike the transfer speed it doesn't drop to nothing
    between two small files, nor jump with each one's burst. Kept on the app, which measures
    every frame (App.tick_downloads): Activity has the pace as soon as it opens."""

    EVERY = 0.2               # seconds between two looks at the jobs at least
    GAP = 5.0                 # seconds between two looks past which the clock jumped (or the app stood still)

    def __init__(self):
        self.seen, self.total, self.marks = {}, 0, []
        self.last = None          # (when, going, what it said): the app and Activity both ask, once a frame

    def rate(self, jobs, going, now):
        """Bytes a second over the window, or None until it has RATE_MIN seconds of downloading.
        going: something downloads (not paused, nor all of it on hold). Counts only what came
        over the network (Job.got): a resumed .part or a file already here isn't speed."""
        if self.last and self.last[1] == going and 0 <= now - self.last[0] < self.EVERY:
            return self.last[2]                    # asked again so soon: no second look at every job
        if not going or (self.marks and not 0 <= now - self.marks[-1][0] < self.GAP):
            self.seen, self.total, self.marks = {}, 0, []    # stopped, or the clock jumped: afresh
            if not going:
                self.last = (now, going, None)
                return None
        seen, fresh = {}, not self.marks
        for j in jobs:
            b = getattr(j, "got", 0) or 0
            # one queued since counts from nothing: a small file can come and finish between two looks
            was = self.seen.get(j, b if fresh else 0)
            if b > was:
                self.total += b - was
            seen[j] = b
        self.seen = seen
        if not self.marks or now - self.marks[-1][0] >= 0.5:
            self.marks.append((now, self.total))
        while len(self.marks) > 2 and now - self.marks[1][0] >= RATE_WINDOW:
            self.marks.pop(0)
        t0, b0 = self.marks[0]
        pace = None if now - t0 < RATE_MIN or self.total <= b0 else (self.total - b0) / (now - t0)
        self.last = (now, going, pace)
        return pace


def _stamp(path):
    """What changes when a file or folder (its entries) changes: its modification time and size."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


class DownloadsScreen(ListScreen):
    """Activity. Left: the download queue in the order it runs, then finished downloads (newest
    first). A: per-download menu (reorder, pause, cancel, retry, Play now); X: pause or resume
    everything, and pick several to pause, resume, cancel, retry or remove at once; Y clears
    the finished ones. Right: compressing on this box, the running conversion (A pause or
    resume, X stop it), the queue, what finished lately, and the way into Compress (Y).
    Left/right moves between the two; the line on top says when all of it is done."""
    ROWS, ROW_H = 6, 64
    PICKS, PICK_WHAT = True, "downloads"
    focus = "list"              # or "panel"
    psel = 0

    def __init__(self, app):
        super().__init__(app)
        self.sel = self.scroll = 0
        self.convs, self.held, self.conv_at = [], False, 0.0
        self.speed, self.speed_at = None, 0.0
        self.shown = None                    # the headline on screen: (kind, line, colour, when last said)
        self.work_said = None                # the batch's line, as state_line last said it
        self.time_shown = None               # (line, when) last drawn on the right
        self.time_est = None                 # (secs, when): the last time for all of it
        self.time_w = 0                      # the time's room, kept while it's said
        self.compressible = None             # what Compress could make smaller (its door's line), once looked
        self.opened = time.time()
        app.convs.again()
        self.refresh()
        self.show_converting(self.view())

    def enter(self):
        cfg = dict(self.app.cfg)

        def scan():                              # (with the app's settings: compress_scan would read config.json,
            import rb_chd_plan                   # which sets the language again, from a worker thread)
            return rb_chd_plan.candidates(cfg=cfg)

        def settled():
            self.app.asides.settle()             # (a task just taken out of the queue is out)
            return scan()
        self.app.bg(settled, lambda v: setattr(self, "compressible", v), lambda e: setattr(self, "compressible", []))

    def crumbs(self):
        return [_("Activity")]

    def nav_key(self):
        return self.focus, id(getattr(self, "sel_job", None))

    def listed(self):
        drawing = getattr(self, "_drawing", None)       # the list this frame is drawing: one look at the queue a frame
        return drawing if drawing is not None else self.view()

    _view = None                    # (the Board it's of, view()'s list)

    def view(self):
        board = self.app.downloader.board()        # (the same one until the queue changes: so is this list)
        if self._view is None or self._view[0] is not board:
            self._view = board, board.pending + board.finished[::-1]
        return self._view[1]

    def show_converting(self, jobs):
        """Nothing downloads and something converts (by a look since this opened): that tab first."""
        if not jobs and self.focus == "list" and not self.chose_tab and self.seen.at >= self.opened and self.converting():
            self.focus = "panel"

    def glance(self, key, fn, guess, stamp=None, acted=True):
        """fn(), an answer from the disk: while drawing, the last one, asked for again in the background
        (guess till there's one). What's acted on (acted) is asked as it is now."""
        if not self.app.live or (acted and self.app.frame is None):
            return fn()
        return self.app.looker.get(("activity", key), lambda: (fn(),), stamp, lambda: (guess,))[0]

    def refresh(self):
        """What the conversion worker publishes and the space forecast, once a second (app.convs, glance)."""
        app, d = self.app, self.app.downloader
        was = self.panel_items()
        self.seen, self.conv_at = app.convs.now(), time.time()
        self.convs, self.held, self.conv_state = self.seen.rows, self.seen.held, self.seen.state
        if len(was) > 1:                     # (one done moves the rest up: what's pressed next is still about the same game)
            self.psel = follow(was, self.panel_items(), self.psel, lambda r: app.convs.name_now(r.get("name") or r["kind"]))
        self._chd_st, self._packed = {}, {}
        cfg = dict(app.cfg)
        self._fc = self.glance("forecast", lambda: rommlib.queue_forecast(
            list(d.jobs), rommlib.free_bytes(), rommlib.keep_free_bytes(cfg), rommlib.chd_enabled(cfg), cfg),
            None, d.board().key, acted=False)
        self._run = self.run_counts(d.jobs)

    def changed(self, _done=None):
        """Something in the conversion queue was changed here: read again."""
        self.app.convs.again()
        self.refresh()

    RUN_SHOWN = 20                # a queue this long says how far along it is, and what's left by platform

    def run_counts(self, jobs):
        """How far along a big run is, for the header: "12 of 4,411 done", then what's still
        to come by platform, the most first ("" for a short queue). Once a second, not a frame."""
        J, app = rommlib.Job, self.app
        left, done = {}, 0
        for j in list(jobs):
            if j.active or j.state == J.PAUSED:
                left[j.system] = left.get(j.system, 0) + 1
            elif j.state == J.DONE and not j.restored:
                done += 1
        n = sum(left.values())
        if n < self.RUN_SHOWN:
            return ""
        if hasattr(app, "run_n"):                # this run's own (tick_downloads), not an earlier run's rows
            done = app.run_n
        out = _n("%(done)s of %(total)s done", "%(done)s of %(total)s done", done + n) % {"done": "{:,}".format(done), "total": "{:,}".format(done + n)}
        if len(left) > 1:
            out += " · " + ", ".join("{:,} {}".format(k, app.system_name(sy))
                                     for sy, k in sorted(left.items(), key=lambda x: -x[1]))
        return out

    # -- the compressing panel
    def running(self):
        return next((r for r in self.convs if r["kind"] == "running"), None)

    def queued(self):
        return [r for r in self.convs if r["kind"] == "queued"]

    def panel_items(self):
        """The Compressing tab's rows, top down: the running conversion (or "held" while you've
        paused compressing), the whole queue, then the way into Compress ("more")."""
        run = self.running()
        top = [run] if run else [{"kind": "held"}] if self.held else []
        return top + self.queued() + [{"kind": "more"}]

    def panel_item(self):
        items = self.panel_items()
        self.psel = max(0, min(self.psel, len(items) - 1))
        return items[self.psel]

    def toggle_hold(self):
        app, on = self.app, not self.held

        def done(_held):
            app.convs.held()
            if not on:
                app.spawn_helper("rb_chd.py")         # flock'd: no-op while one runs
            self.refresh()

        def failed(e):
            app.convs.held()
            app.toast(_("Couldn't save that: %s") % e, theme.RED)
        app.convs.hold(on)
        app.aside(lambda: rommlib.hold_conversions(on), done, failed)
        if on:
            app.toast(_("Compressing paused — it carries on where it stopped"), theme.AMBER)
        else:
            app.toast(_("Compressing resumed"), theme.GREEN)
        self.refresh()

    def ask_stop(self, r):
        app = self.app

        def stop():
            app.aside(lambda: rommlib.stop_conversion(r["name"]), self.changed,
                      lambda e: app.toast(_("Couldn't save that: %s") % e, theme.RED))
            app.toast(_("Stopping %s — the original stays as it is") % self.conv_title(r))
        app.modal = Confirm(app, _("Stop compressing?"), _("%s: what's compressed so far is dropped; the original "
                                                           "stays as it is. Conversions can queue it again.")
                            % self.conv_title(r), _("Stop"), stop, danger=True)

    def queue_first(self, r):
        self.app.convs.first(r["name"], self.moved)
        self.refresh()

    def moved(self, ok, said=None):
        if not ok:
            self.app.toast(_("It's converting now, or done already"), theme.AMBER)
        elif said:
            self.app.toast(said)
        self.changed()

    def take_out(self, r):
        self.app.convs.drop(r["name"], lambda ok: self.moved(ok, _("Taken out of the queue — the original stays as it is")))
        self.refresh()

    def compress(self):
        self.app.push(CompressScreen(self.app))

    def panel_action(self, a):
        """A button on the Compressing tab; False when it isn't one it takes."""
        items = self.panel_items()
        it = self.panel_item()
        k = it["kind"]
        step = {"up": -1, "down": 1, "left": -self.ROWS, "right": self.ROWS}.get(a)
        if step is not None:
            self.psel = max(0, min(len(items) - 1, self.psel + step))
        elif a == "ok":
            if k in ("running", "held"):
                self.toggle_hold()
            elif k == "queued":
                self.queue_first(it)
            else:
                self.compress()
        elif a == "x" and k == "running":
            self.ask_stop(it)
        elif a == "x" and k == "queued":
            self.take_out(it)
        elif a == "y":
            self.compress()
        elif a == "x":
            pass
        else:
            return False
        return True

    def tap_panel(self, i):
        if self.focus == "panel" and self.psel == i:
            self.action("ok")
        else:
            self.focus, self.psel = "panel", i

    def hints(self):
        # (LB RB move along the tabs: the tab row's own glyphs say so, as on every screen with tabs)
        d = self.app.downloader
        tabs = []
        if self.focus == "panel":
            k = self.panel_item()["kind"]
            h = {"running": [("A", _("Resume") if self.held else _("Pause")), ("X", _("Stop this one"))],
                 "held": [("A", _("Resume"))],
                 "queued": [("A", _("Convert next")), ("X", _("Take out"))]}.get(k, [("A", _("Compress games"))])
            if k != "more":
                h.append(("Y", _("Compress games")))
            return h + tabs + [("B", _("Back"))]
        if not d.jobs:
            return [("A", _("Compress games")), ("X", pads.ACTIONS)] + tabs + [("B", _("Back"))]
        j = self.focused_job()
        h = [("A", self.row_verb(j) if j is not None else _("Manage")), ("X", pads.ACTIONS)]
        if d.board().finished:
            h.append(("Y", _("Clear finished")))
        own = self.list_hints(*h)
        own = [x for x in own if x[0] not in ("L", "R")]          # LB RB are the tabs here; left/right page
        return own[:-1] + tabs + own[-1:]

    def focused_job(self):
        """The download row the focus is on (None: none, or not on a row)."""
        jobs = self.view() if self.focus != "panel" else []
        return jobs[min(self.sel, len(jobs) - 1)] if jobs and 0 <= self.sel else None

    def row_verb(self, j):
        """What A does on a download's row, as its hint says it: it opens the row's menu, named
        by what that menu is for ("Pause or cancel…")."""
        J = rommlib.Job
        if j.active:
            return _("Pause or cancel…")
        if j.state == J.PAUSED:
            return _("Resume or cancel…")
        if j.state == J.FAILED:
            return _("Retry or remove…")
        if j.state == J.CANCELLED:
            return _("Download again or remove…")
        return _("Play or remove…")

    def pick_key(self, j):
        return (j.rom.get("id"), j.system)

    def list_actions(self):
        d, app = self.app.downloader, self.app
        e = []
        if d.pending_count():
            if d.hold:
                e.append((_("Resume all"), "", lambda: (d.release_all(), app.toast(_("Downloads resumed"), theme.GREEN))))
            else:
                e.append((_("Pause all"), _("The partial files are kept"), lambda: (
                    d.hold_all(), app.toast(_("Downloads paused — partial files are kept"), theme.AMBER))))
        J = rommlib.Job
        failed = [j for j in list(d.jobs) if j.state == J.FAILED]
        if failed:
            e.append((_n("Retry the %s that failed", "Retry the %s that failed", len(failed)) % "{:,}".format(len(failed))
                      if len(failed) > 1 else _("Retry the one that failed"),
                      _("A file that stopped partway picks up where it was"),
                      self.each(d.resume_job, failed, self.said_queued_again)))
        systems = sorted({j.system for j in list(d.jobs) if j.state == J.DONE and not j.restored})
        if systems:
            names = [app.system_name(sy) for sy in systems]
            e.append((_("Check the games on %s") % names[0] if len(names) == 1 else
                      _n("Check the games on these %s platform", "Check the games on these %s platforms", len(names))
                      % "{:,}".format(len(names)),
                      _("Every file there read against RomM's checksums again: %s") % ", ".join(names)
                      if len(names) > 1 else _("Every file there read against RomM's checksums again"),
                      lambda: app.push(AuditScreen(app, deep=True, systems=systems))))
        if d.board().finished:
            e.append((_("Clear finished"), _("Done, failed and cancelled ones leave the list"), self.clear_finished))
        # (Conversions lives here, not on L2 R2: those are the letter jump on every list)
        e.append((_("Conversions"), "", lambda: app.push(ConversionsScreen(app))))
        return e


    def clear_finished(self):
        n = self.app.downloader.clear_finished()
        if n:
            self.app.toast(_n("Cleared %s finished", "Cleared %s finished", n) % "{:,}".format(n))

    # what each() says, by how many: whole sentences, each counted
    @staticmethod
    def said_queued_again(n):
        return _n("Queued %s download again", "Queued %s downloads again", n) % "{:,}".format(n)

    @staticmethod
    def said_cancelled(n):
        return _n("Cancelled %s download", "Cancelled %s downloads", n) % "{:,}".format(n)

    @staticmethod
    def said_paused(n):
        return _n("Paused %s download", "Paused %s downloads", n) % "{:,}".format(n)

    @staticmethod
    def said_resumed(n):
        return _n("Resumed %s download", "Resumed %s downloads", n) % "{:,}".format(n)

    @staticmethod
    def said_removed(n):
        return _n("Removed %s download from the list", "Removed %s downloads from the list", n) % "{:,}".format(n)

    def each(self, fn, todo, msg):
        """An action on several downloads: fn for each, picking ends, a toast says how many (msg(n);
        said_queued_again's with the queued chime)."""
        def run():
            with self.app.downloader.one_save():     # one save for all of them, not one each
                for j in todo:
                    fn(j)
            self.picks.clear()
            self.picking = False
            self.app.toast_as("queued" if msg == self.said_queued_again else None, msg(len(todo)))
        return run

    def pick_entries(self, jobs):
        """Pause, resume, cancel, retry or remove the picked downloads (each
        only those it applies to); cancelling asks first."""
        app, d, J = self.app, self.app.downloader, rommlib.Job
        live = [j for j in jobs if j.active and j.state != J.PAUSED]
        paused = [j for j in jobs if j.state == J.PAUSED]
        again = [j for j in jobs if j.state in (J.FAILED, J.CANCELLED)]
        over = [j for j in jobs if not (j.active or j.state == J.PAUSED)]

        each = self.each
        stop = live + paused
        cancel = each(d.cancel_job, stop, self.said_cancelled)
        e = []
        if live:
            e.append((_("Pause %s") % "{:,}".format(len(live)), _("Keeps their partial files"),
                      each(d.pause_job, live, self.said_paused)))
        if paused:
            e.append((_("Resume %s") % "{:,}".format(len(paused)), "", each(d.resume_job, paused, self.said_resumed)))
        if stop:
            e.append((_("Cancel %s") % "{:,}".format(len(stop)), _("Their partial files are deleted"),
                      lambda: setattr(app, "modal", Confirm(
                          app, _n("Cancel %s download?", "Cancel %s downloads?", len(stop)) % "{:,}".format(len(stop)),
                          _("Cancels %s.") % what_goes([j.label for j in stop]) + " " +
                          _("Their partial files are deleted; finished downloads in the pick stay as they are."),
                          _("Cancel %s") % "{:,}".format(len(stop)), cancel, danger=True))))
        if again:
            e.append((_("Retry %s") % "{:,}".format(len(again)), _("Failed and cancelled ones download again"),
                      each(d.resume_job, again, self.said_queued_again)))
        if over:
            e.append((_n("Remove %s from the list", "Remove %s from the list", len(over)) % "{:,}".format(len(over)),
                      _("Finished games stay on the box"), each(d.remove, over, self.said_removed)))
        return e

    def follow(self, jobs):
        """Keep the highlight on the same download when the list reorders."""
        sj = getattr(self, "sel_job", None)
        if sj in jobs:
            self.sel = jobs.index(sj)

    def tap_row(self, i):
        """The first tap also remembers the download, for follow(); from the panel it only
        brings the focus back to the list."""
        jobs = self.view()
        if self.focus != "list":
            self.focus, self.sel = "list", i
            self.sel_job = jobs[i] if i < len(jobs) else None
            return
        if self.sel != i:
            self.sel_job = jobs[i] if i < len(jobs) else None
        super().tap_row(i)

    def action(self, a):
        jobs = self.view()
        self.follow(jobs)
        if a in ("l1", "r1"):
            self.set_tab("list" if a == "l1" else "panel")
        elif self.focus == "panel" and (self.panel_action(a) or a != "back"):
            pass
        elif not jobs:
            if a == "ok":
                self.compress()
            elif a == "x":
                self.open_menu()
            elif a == "back":
                super().action(a)
        elif self.nav(a):
            self.sel_job = jobs[min(self.sel, len(jobs) - 1)]
        elif self.pick_action(a):
            jobs = self.view()
            if jobs:
                self.sel_job = jobs[min(self.sel, len(jobs) - 1)]
        elif a == "ok":
            self.menu(jobs[min(self.sel, len(jobs) - 1)])
        elif a == "y":
            self.clear_finished()
        else:
            super().action(a)

    def menu(self, j):
        app, d = self.app, self.app.downloader
        J = rommlib.Job
        queued = [x for x in d.jobs if x.active or x.state == J.PAUSED]
        e = []
        if j in queued and len(queued) > 1:
            i = queued.index(j)
            e += [(_("Move to top"), _("Downloads next"), (lambda: d.move(j, "top")) if i else None),
                  (_("Move up"), "", (lambda: d.move(j, "up")) if i else None),
                  (_("Move down"), "", (lambda: d.move(j, "down")) if i < len(queued) - 1 else None),
                  None]
        if j.state in (J.QUEUED, J.PAUSED) and not j.force and (d.hold or not rommlib.in_download_hours(app.cfg)):
            e.append((_("Download now"), _("Start this one anyway (download hours / Pause all)"), lambda: d.force_job(j)))
        if j.active:
            e.append((_("Pause"), _("Keeps the partial file; resume any time"), lambda: d.pause_job(j)))
            e.append((_("Cancel download"), "", lambda: self.confirm_cancel(j)))
        elif j.state == J.PAUSED:
            e.append((_("Resume"), "", lambda: d.resume_job(j)))
            e.append((_("Cancel download"), _("Deletes the part downloaded so far"), lambda: self.confirm_cancel(j)))
        elif j.state in (J.FAILED, J.CANCELLED):
            e.append((_("Retry") if j.state == J.FAILED else _("Download again"), j.message, lambda: d.resume_job(j)))
            e.append((_("Remove from the list"), "", lambda: d.remove(j)))
        else:                                      # done
            title = (j.group.get("title") or j.label) if j.group else j.label
            e.append(app.play_entry(j.rom, j.system, title))
            e.append((_("Remove from the list"), _("The game stays on the box"), lambda: d.remove(j)))
        app.modal = ActionMenu(app, j.label, e)

    def confirm_cancel(self, j):
        """Cancelling deletes the partial file, paused or not: ask first, and say how much goes."""
        app, d = self.app, self.app.downloader
        got = max(d.part_bytes(j), j.done_bytes)
        if got and j.total_bytes:
            body = _("%(game)s: the %(got)s downloaded so far (of %(size)s) is deleted.") % {"game": j.label, "got": human_size(got),
                                                                            "size": human_size(j.total_bytes)}
        elif got:
            body = _("%(game)s: the %(got)s downloaded so far is deleted.") % {"game": j.label, "got": human_size(got)}
        else:
            body = _("%s: nothing is downloaded yet.") % j.label
        if got and j.state == rommlib.Job.PAUSED:
            body += " " + _("Back keeps it, to resume later.")
        app.modal = Confirm(app, _("Cancel download?"), body, _("Cancel download"), lambda: d.cancel_job(j),
                            danger=True)

    # -- what a download row says

    def still_here(self, j, now=None):
        """A finished download's game is still on the box (it may have been deleted since):
        asked of the library at most every few seconds per job, as rows draw every frame."""
        return self.glance(("here", id(j), j.rom.get("id")), lambda: self._still_here(j, now), True)

    def _still_here(self, j, now=None):
        now = time.time() if now is None else now
        cache = self.__dict__.setdefault("_here", {})
        t, here = cache.get(id(j), (0.0, True))
        if now - t > 5:
            try:
                here = self.app.library.is_installed(j.rom, j.system)
            except Exception:
                here = True
            cache[id(j)] = (now, here)
        return here
    def status(self, j):
        """(the short status at the right of a row, its colour: the row's state colour)."""
        J, d = rommlib.Job, self.app.downloader
        if j.state == J.DOWNLOADING:
            frac = (j.done_bytes / j.total_bytes) if j.total_bytes else 0
            gone = getattr(j, "stalled", lambda: 0)()
            if gone:                              # the old speed and time left would be a guess
                return _("Stalled: nothing from RomM for %s s") % "{:,}".format(int(gone)), theme.AMBER
            if not j.speed:
                return "%d%%" % (frac * 100), theme.BLUE
            st = "%s/s" % human_size(j.speed)
            if j.total_bytes:
                st += " · " + _("%s left") % time_left(max(0, j.total_bytes - j.done_bytes) / j.speed)
            return (_("%s (slowed)") % st if d.speed_limit() else st), theme.BLUE
        if j.state == J.VERIFYING:
            return _("Checking the file…"), theme.BLUE
        if j.state == J.EXTRACTING:
            return (_("Waiting to unpack") if getattr(j, "unpack_wait", False) else _("Unpacking")), theme.DIM
        if j.state == J.QUEUED:
            if d.hold:
                return _("On hold"), theme.AMBER
            if not j.force and not rommlib.in_download_hours(self.app.cfg):
                return _("Waits for download hours"), theme.DIM          # (routine: it starts by itself)
            if j.short_space:
                return _("Waiting for %s of space") % human_size(j.short_space), theme.AMBER
            wait = j.retry_at - time.time()
            if wait > 0 and j.attempts:                  # a real retry, not just "later"
                return _("Retry %(attempt)d of %(tries)d in %(seconds)d s") % {"attempt": j.attempts, "tries": len(rommlib.RETRY_DELAYS), "seconds": wait + 1}, theme.DIM
            return _("Queued"), theme.DIM
        if j.state == J.DONE:
            if not self.still_here(j):
                return _("Deleted"), theme.FAINT        # (#13: "Deleted since" read as cut short)
            if self.not_unpacked(j):                     # a PS4 package, a Wii U disc with no key, a 3DS .cia, an uninstalled Vita game, an Xbox 360 folder xenia can't start
                return _("Not playable"), theme.AMBER
            if warning(j):                               # in and playable; a step after it didn't go through
                return _("Ready to play"), theme.AMBER
            if self.chd_state(j) in ("queued", "compressing") and rommlib.needed_to_play(getattr(j, "chd_mode", None)):
                return _("Getting it ready"), theme.DIM     # it can't start until it's set up (a package disc)
            return _("Ready to play"), theme.GREEN
        if j.state == J.FAILED:
            return _("Failed"), theme.RED
        if j.state == J.PAUSED:
            return _("Paused"), theme.DIM
        if j.state == J.CANCELLED:
            return _("Cancelled"), theme.FAINT
        return _v(j.state), theme.FAINT

    def detail(self, j):
        """(the grey line under a row's name, its colour): where it goes, then what happens or
        happened to it; a failure's reason in red."""
        J = rommlib.Job
        if j.state == J.FAILED:
            return sentence(j.message or _("Failed")), theme.RED
        parts = ["roms/" + j.system]
        if j.group:
            discs = len(j.group.get("rom_ids") or [])
            parts.append(_n("%(game)s, %(n)d disc", "%(game)s, %(n)d discs", discs) % {"game": j.group.get("title") or j.group.get("base"), "n": discs})
        if j.state == J.QUEUED and not j.force and not rommlib.in_download_hours(self.app.cfg) \
                and not self.app.downloader.hold:
            parts.append(rommlib.hours_label(self.app.cfg["download_hours"]))
        elif j.state == J.QUEUED and j.attempts and j.retry_at > time.time():
            parts.append(getattr(j, "retry_why", "") or (j.message or "").split(" Retrying")[0])
        if j.state == J.DONE and self.not_unpacked(j):
            warn = warning(j)
            return sentence(self.not_unpacked(j)) + (" · " + warn if warn else ""), theme.AMBER
        if j.state == J.DONE and warning(j):
            return sentence(warning(j)), theme.AMBER     # e.g. installed.json can't be updated now
        if j.state == J.DONE:
            if j.verified:
                parts.append(_("checksum OK"))
            if getattr(j, "save_restored", False):
                parts.append(_("with your save from RomM"))
            st = self.chd_state(j)
            words = rommlib.convert_words(getattr(j, "chd_mode", None))
            word = {"queued": words[0], "compressing": words[1], "done": words[2]}.get(st)
            if word:
                parts.append(word)
            if st == "done" and j.system == "ps4":       # its update and DLC: in it, or why not
                note = next((e.get("note") for e in reversed(self.conv_state["results"]) if e.get("task") == j.chd_task), None)
                if note and " stays packed: " in note:
                    return sentence(note), theme.AMBER
                if note:
                    return "%s %s" % (sentence(word), note), theme.FAINT      # "Unpacked with its update 1.09 and 2 DLC"
        return " · ".join(parts), theme.FAINT

    def chd_state(self, j):
        """A finished download's conversion: queued, compressing, done or None (cached per refresh)."""
        task = getattr(j, "chd_task", None)
        if not task:
            return None
        guess = "compressing" if self.conv_state["current"].get("task") == task else \
            "queued" if any(n == task for n, _t in self.conv_state["queue"]) else None
        return self.glance(("chd", id(j), task), lambda: self._chd_state(j), guess)

    def _chd_state(self, j):
        cache = self.__dict__.setdefault("_chd_st", {})
        if id(j) not in cache:
            task = getattr(j, "chd_task", None)
            cache[id(j)] = rommlib.chd_status(task, self.app.library, j.rom.get("id"),
                                              getattr(j, "chd_mode", None)) if task else None
        return cache[id(j)]

    def not_unpacked(self, j):
        """Why a finished PS4 download (or a Wii U disc with no key for Cemu, a 3DS .cia or
        encrypted dump, a Vita game Vita3K hasn't installed, an Xbox 360 game with nothing xenia
        starts) can't start (rommlib.not_unpacked), None while its unpacking is queued or
        running (cached per refresh, as chd_state)."""
        if j.system not in ("ps4", "ps3", "wiiu", "3ds", "psvita", "xbox360") or self.chd_state(j) in ("queued", "compressing"):
            return None
        return self.glance(("packed", id(j), j.rom.get("id")), lambda: self._not_unpacked(j), None)

    def _not_unpacked(self, j):
        cache = self.__dict__.setdefault("_packed", {})
        if id(j) not in cache:
            # asked again only when it can have changed (a Wii U or Xbox 360 check walks the whole folder):
            # the game's files or the folder beside them (a .xbox360 written there); what lies elsewhere
            # (Vita3K's installs, Azahar's, Cemu's keys, PS4's unpacking and settings) every NOT_PLAYABLE_TTL
            paths = self.app.library.paths_for(j.rom, j.system)
            key = (tuple(paths), tuple(_stamp(p) for p in dict.fromkeys(paths + [os.path.dirname(p) for p in paths])),
                   int(time.time() // NOT_PLAYABLE_TTL) if j.system in ("ps4", "wiiu", "psvita", "3ds") else 0,
                   self._conv_sig() if j.system == "ps4" else None)
            memo = self.__dict__.setdefault("_packed_memo", {})
            held = memo.get(id(j))
            if held and held[0] is j and held[1] == key:
                cache[id(j)] = held[2]
            else:
                cache[id(j)] = rommlib.not_unpacked(j.system, paths, self.app.cfg, self.conv_state)
                memo[id(j)] = (j, key, cache[id(j)])
        return cache[id(j)]

    def _conv_sig(self):
        """What of the conversion state a PS4 row's answer follows (what's queued, the latest result), once a refresh."""
        st = self.conv_state
        if getattr(self, "_conv_sig_of", None) is not st:
            last = st["results"][-1] if st["results"] else None
            self._conv_sig_of, self._conv_sig_v = st, (tuple(n for n, _ in st["queue"]), len(st["results"]),
                                                      repr(last) if last else None)
        return self._conv_sig_v

    # -- the line on top
    def smoothed(self, raw, now):
        """The downloads' total speed, smoothed over about SPEED_TAU seconds (None: not moving)."""
        if raw <= 0:
            self.speed = None
        elif self.speed is None:
            self.speed = float(raw)
        else:
            self.speed += (raw - self.speed) * (1 - math.exp(-max(0.0, now - self.speed_at) / SPEED_TAU))
        self.speed_at = now
        return self.speed

    OUTLOOK_EVERY = 0.2          # seconds the outlook drawn is kept while the queue stands as it did

    def outlook_now(self, now):
        """outlook() for drawing: it adds up every job there is, so in a big queue not every frame."""
        key, was = (self.app.downloader.board(), self.convs, self.held), self.__dict__.get("_outlook")
        if was is None or not 0 <= now - was[1] < self.OUTLOOK_EVERY or any(a is not b for a, b in zip(key, was[0])):
            was = self._outlook = key, now, self.outlook(now)
        return was[2]

    def outlook(self, now=None):
        """The whole picture: {"live", "convs" (counts), "secs" (until everything's done, None
        when a part can't be told), "dl_secs", "frac" (done of all of it)}. Downloads: what's
        left over the pace the queue keeps (RateMeter; the smoothed transfer speed for its first
        RATE_MIN seconds); the running conversion from the worker's progress, the
        ones queued behind it about as long each."""
        J = rommlib.Job
        now = time.time() if now is None else now
        board = self.app.downloader.board()
        live = board.pending
        fin = getattr(self.app, "run_done", 0) if live else 0      # what this run already finished
        total = fin + sum(max(j.total_bytes or j.rom.get("fs_size_bytes") or 0, j.done_bytes) for j in live)
        done = fin + sum(j.done_bytes for j in live)
        speed = self.smoothed(sum(j.speed for j in board.going if j.state == J.DOWNLOADING and not j.stalled(now)), now)
        d = self.app.downloader
        meter = getattr(self.app, "dl_rate", None) or RateMeter()
        self.app.dl_rate = meter
        pace = meter.rate(d.jobs, not d.hold and bool(board.active), now)
        speed = pace or speed                      # the pace once it's known; the transfer speed till then
        dl = 0.0 if total <= done else (total - done) / speed if speed else None
        if board.paused or any(getattr(j, "short_space", 0) and j.state == J.QUEUED for j in board.active):
            dl = None            # one is on hold (paused, no room for it): when it all ends can't be told
        # unpacking and checking a file take time nothing here can tell: while more is downloading
        # it hides in that, but once all of it is here there's nothing left to count (#12)
        after = dl == 0 and any(j.state in (J.EXTRACTING, J.VERIFYING) for j in board.going)
        run, queue = self.running(), self.queued()
        convs = ([run] if run else []) + queue
        ctotal = sum(r["size"] for r in convs)
        cdone, cv = 0, 0.0 if not convs or self.held else None    # paused: it waits for you, not the clock
        if run and not self.held:
            pct = ((run.get("cur") or {}).get("pct") or 0) / 100.0
            cdone = run["size"] * pct
            left = conversion_left(run)
            if left is not None:                  # the ones behind it: about as long each (a cue's size says little)
                el = now - ((run.get("cur") or {}).get("since") or now)
                cv = left + len(queue) * (el + left)
        secs = dl + cv if dl is not None and cv is not None and not after else None
        allb = total + ctotal
        return {"live": len(live), "convs": len(convs), "secs": secs, "dl_secs": dl, "left": max(0, total - done),
                "frac": (done + cdone) / allb if allb else 0.0, "running": bool(run),
                "conv_space": bool(queue) and queue[0].get("wait") == "space"}

    def headline(self, o):
        """(the line on top, its colour): never at odds with the rows under it."""
        d, J = self.app.downloader, rommlib.Job
        if d.hold and d.pending_count():
            if getattr(d, "hold_why", ""):
                return d.hold_why, theme.RED
            return _("Downloads are paused: {X} Actions resumes them"), theme.AMBER
        if not o["live"] and not o["convs"]:
            failed = len(d.board().failed)
            if failed:
                return _n("%s download failed", "%s downloads failed", failed) % "{:,}".format(failed), theme.RED
            return (_("All done") if d.jobs else _("Nothing running")), theme.DIM
        if not o["live"] and self.held:
            return _("Compressing is paused"), theme.AMBER
        if o["live"]:
            states = {j.state for j in d.board().going}
            fc = getattr(self, "_fc", None)          # the whole queue won't fit: said before it stalls on it
            if fc and not fc["fits"] and fc["short"] and not any(
                    getattr(j, "short_space", 0) for j in d.jobs if j.state == J.QUEUED):
                return _("The queue needs %s more space than this box has free") % human_size(fc["short"]), theme.AMBER
            if J.DOWNLOADING in states:
                return _("Downloading"), theme.TEXT
            if J.EXTRACTING in states:
                return _("Unpacking"), theme.TEXT
            if J.VERIFYING in states:
                return _("Checking downloads"), theme.TEXT
            if any(getattr(j, "short_space", 0) for j in d.jobs if j.state == J.QUEUED):
                return _("Downloads wait for space"), theme.AMBER
            return _("Waiting to download"), theme.DIM
        if o["running"]:
            return _("Compressing"), theme.TEXT
        if o["conv_space"]:
            return _("Compressing waits for space"), theme.AMBER
        return _("Waiting to compress"), theme.DIM

    def steady(self, said, now):
        """The headline to draw: what's shown stays while it keeps being said, and gives way to the
        newest line once it hasn't been for LABEL_HOLD seconds, so fast downloads (Downloading,
        Checking downloads, Downloading…) and the moment between two conversions ("All done")
        don't flicker. A batch's count going up is the same line; one
        that needs you (amber, red: paused, waiting for space, failed) comes and goes at once."""
        line, col = said
        kind = line
        if self.work_said is not None and line == self.work_said:
            kind = "work"                        # (state_line said it: the batch, as read once)
        urgent = (theme.AMBER, theme.RED)
        over = self.shown is not None and self.shown[0] == "work" and kind != "work"    # the batch ended: at once
        if self.shown is None or kind == self.shown[0] or col in urgent or self.shown[2] in urgent or over \
                or now - self.shown[3] >= LABEL_HOLD or now < self.shown[3]:
            self.shown = (kind, line, col, now)
            return line, col
        return self.shown[1], self.shown[2]

    def state_line(self, o):
        """(what's going on, its colour): the line on top without the time, which stands apart. A batch
        in the background (deleting many games, #10) comes first, unless something needs you: it's
        what's going on right now."""
        w = getattr(self.app, "work", None)      # (read once: the batch's thread changes it any time)
        said = self.headline(o)
        self.work_said = None
        if w and said[1] not in (theme.AMBER, theme.RED):
            self.work_said = work_label(w)
            return self.work_said, theme.TEXT
        return said

    def time_line(self, o, now=None):
        """"Done in 6 min": when what's running ends, one line in one colour (#12), or None when it
        can't be told. Paused compressing isn't counted (it waits for you). While downloads run
        and a conversion can't be told yet (just started, or waiting its turn), the last time for
        all of it keeps counting down, never below the downloads' own; with none yet, the
        downloads' time: the line stays put instead of blinking out or changing its words."""
        now = time.time() if now is None else now
        if self.app.downloader.hold and self.app.downloader.pending_count():
            return None
        if not o["live"] and (self.held or not o["convs"]):
            return None
        secs = o["secs"]
        if secs is not None:
            self.time_est = (secs, now)
        elif o["live"] and o["dl_secs"]:
            last = self.time_est
            secs = max(o["dl_secs"], last[0] - (now - last[1])) if last else o["dl_secs"]
        else:
            self.time_est = None
        if not secs:                                 # None: can't be told; 0: a step after it runs
            return None
        return _("Done in %s") % time_left(secs, about=False)

    def steady_time(self, said, now):
        """The time to draw: a moment without one (a file being checked) keeps the last for
        LABEL_HOLD seconds instead of blinking out."""
        if said is not None:
            self.time_shown = (said, now)
            return said
        if self.time_shown and now - self.time_shown[1] < LABEL_HOLD:
            return self.time_shown[0]
        self.time_shown = None
        return None

    # -- drawing: a compact hero for what has the focus, the tabs (Downloads, Compressing), one list

    DETAIL_WAIT = 0.6            # seconds a download keeps the focus before its game's whole record is asked
    TABS = (("list", N_("Downloads")), ("panel", N_("Compressing")))     # (_v() where drawn)
    chose_tab = False            # LB/RB (or a tap) chose the tab: an empty one stays shown
    pscroll = 0

    def layout(self):
        """(hero, tab row y, the list's top)."""
        hero, ty = hero_frame("compact")
        return hero, ty, list_top(ty)

    def set_tab(self, key):
        if self.picking:
            return
        self.focus, self.chose_tab = key, True

    def converting(self):
        """Something to show on the Compressing tab: one running, held or queued."""
        return bool(self.running() or self.held or self.queued())

    def draw(self, c):
        now = time.time()
        if now - self.conv_at > 1.0 or (self.app.live and self.app.convs.now() is not self.seen):
            self.refresh()
        jobs = self._drawing = self.view()
        try:
            self.follow(jobs)
            self.show_converting(jobs)
            hero, ty, top = self.layout()
            o = self.outlook_now(now)
            if self.focus == "list":                # (first: its rows are the first tap targets)
                self.draw_list(c, top, jobs)
            else:
                self.draw_panel(c, top)
            self.draw_hero(c, hero, jobs)
            self.draw_head(c, o, now, ty, jobs)
        finally:
            self._drawing = None

    # -- the tab row and its note: what's going on, how much is left, when it's all done
    def counts(self, o):
        """The queue's counts for the tab row's note: "5 in the queue", "1.2 GB to go", "2 paused",
        "2 compressing", "3 picked"; a big run says how far along it is first (run_counts)."""
        d = self.app.downloader
        queued = d.active_count()                  # as the header counts them
        paused = len(d.board().paused)
        nc = o["convs"]
        left = o.get("left", 0)
        parts = ([_n("%s in the queue", "%s in the queue", queued) % "{:,}".format(queued)] if queued else []) + \
            ([_("%s to go") % human_size(left)] if queued and left else []) + \
            ([_n("%s paused", "%s paused", paused) % "{:,}".format(paused)] if paused else []) + \
            ([_n("%s compressing", "%s compressing", nc) % "{:,}".format(nc)] if nc and o.get("running", True) else
             [_n("%s to compress", "%s to compress", nc) % "{:,}".format(nc)] if nc else [])   # none running: they only wait
        n = self.pick_count()
        if n:
            parts.append(_n("%s picked", "%s picked", n) % "{:,}".format(n))
        run = getattr(self, "_run", "")
        if run:                                    # a big run: how far along, and what's left by platform
            parts = [run] + (parts[1:] if queued else parts)       # (it says the queue's count itself)
        return parts

    def draw_head(self, c, o, now=None, y=None, jobs=None):
        """The tab row, and at its right one note: what needs you (paused, waiting for space,
        failed: in its colour), else the counts and, last, when it's all done ("Done in 6 min", in
        TEXT, kept in a box as wide as the widest time so far, so a time ticking down only changes
        its end, #12). On the Compressing tab: why compressing is paused, or that it pauses while
        you play."""
        now = time.time() if now is None else now
        f = self.f
        y = self.layout()[1] if y is None else y
        jobs = self.app.downloader.jobs if jobs is None else jobs     # (only its count is read)
        on = self.focus
        live = self.converting()
        tabs = [("list", _v(self.TABS[0][1]), "{:,}".format(len(jobs)) if jobs else ""),
                ("panel", _v(self.TABS[1][1]), "{:,}".format(len(([self.running()] if self.running() else []) +
                                                                     self.queued())) if live else "")]
        rects = tab_row(c, f, y, tabs, on, app=self.app, on_tap=self.set_tab)
        x0 = max(r.right for r in rects.values()) + glyph_width(f, "R") + 32
        x1 = W - M
        hh = f.h3.get_height() / theme.K
        base = y + hh - f.small.get_height() / theme.K - 1
        said, col = self.steady(self.state_line(o), now)
        when = self.steady_time(self.time_line(o, now), now)
        if on == "panel":
            run = self.running()
            why = "hold" if self.held else ((run or {}).get("cur") or {}).get("paused") or ""
            note = _v(PAUSED_WHY.get(why)) or (_("pauses while you play") if run or self.queued() else "")
            self.time_w = 0
            if note:
                self.note_at(c, note, x1, base, x1 - x0, theme.AMBER if why else theme.DIM)
            return
        if col in (theme.AMBER, theme.RED):       # what needs you says it alone, in its colour
            self.time_w = 0
            self.note_at(c, said, x1, base, x1 - x0, col)
            return
        right = x1
        if when:
            w = max(min(int(measure(f.small, when)) + 1, (x1 - x0) // 2), self.time_w)
            self.time_w = w
            fit_line(c, when, (x1 - w, base), theme.TEXT, w, (f.small, f.tiny), bg=theme.BG, slot="act-time")
            right -= w + 16
        else:
            self.time_w = 0
        parts = self.counts(o)
        if self.work_said and jobs:                # a batch in the background (with no rows, the hero says it)
            parts = [said] + parts
        quiet = not jobs and not o["convs"]            # (nothing at all: the hero says so)
        room = right - x0
        if parts and parts[0] == getattr(self, "_run", None) and rich_width(f, f.small, ", ".join(parts)) > room:
            parts[0] = parts[0].split(" · ")[0]          # a big run short of room: how far along, not by platform
        while len(parts) > 1 and rich_width(f, f.small, ", ".join(parts)) > room:
            parts.pop()                                  # the least of the counts first
        note = ", ".join(parts) or ("" if when or quiet else said)
        if note and room > 40:
            self.note_at(c, note, right, base, room, theme.DIM)

    def note_at(self, c, s, right, y, room, color):
        """s ending at right (small; tiny, then sliding, when it needs more than room)."""
        f = self.f
        w = rich_width(f, f.small, s)
        x = right - w if w <= room else right - room
        fit_line(c, s, (x, y), color, room, (f.small, f.tiny), bg=theme.BG, slot=("act-note", right))

    # -- the hero
    def record(self, j):
        """The download's game: its list record, merged with RomM's whole one once that's here
        (asked when the row has kept the focus DETAIL_WAIT seconds, one at a time; never per frame)."""
        app, rom = self.app, j.rom
        rid = rom.get("id")
        if rid is None:
            return rom
        if self.__dict__.get("focus_since", (None,))[0] != rid:
            self.focus_since = (rid, draw.NOW)
        d = app.details.get(rid)
        if d is None and app.platforms and draw.NOW - self.focus_since[1] >= self.DETAIL_WAIT:
            d = app.detail(rom)
        return dict(rom, **d) if d else rom

    def job_meta(self, j):
        """"PlayStation, to roms/psx" (and a multi-disc game's discs)."""
        pl = self.app.platform_by_id.get(j.rom.get("platform_id")) or {}
        parts = [pl.get("display_name") or pl.get("name") or self.app.system_name(j.system), _("to roms/%s") % j.system]
        if j.group:
            n = len(j.group.get("rom_ids") or [])
            parts.append(_n("%d disc", "%d discs", n) % n)
        return ", ".join(parts)

    def extras(self, j):
        """What detail() says beyond where the game goes and its discs (download hours, a retry's
        reason, checksum OK, compressed): plain parts for the hero's state line."""
        sub, scol = self.detail(j)
        if scol != theme.FAINT:
            return []
        parts = sub.split(" · ")[1:]
        return parts[1:] if j.group else parts

    def job_state(self, j):
        """(body or None, the hero's state line (mark, words, frac)) for a download: its progress,
        speed and time while it downloads; what it waits for; where it went; why it failed (the
        reason, or a warning, is the body then: it's what matters most)."""
        J, d = rommlib.Job, self.app.downloader
        st, col = self.status(j)
        sub, scol = self.detail(j)
        body = None
        if scol in (theme.AMBER, theme.RED) and sub:
            body = sub if sub[-1:] in ".!?" else sub + "."
        frac = (j.done_bytes / j.total_bytes) if j.total_bytes else 0.0
        more = self.extras(j)
        if j.state == J.DOWNLOADING:
            if col == theme.AMBER:                 # stalled
                return body, ("busy", st, frac)
            words = [_("Downloading %d%%") % (frac * 100)]
            if j.speed:
                if j.total_bytes:
                    words.append(_("%s left") % time_left(max(0, j.total_bytes - j.done_bytes) / j.speed, about=False))
                words.append((_("%s (slowed)") if d.speed_limit() else "%s") % ("%s/s" % human_size(j.speed)))
            return body, ("busy", ", ".join(words), frac)
        if j.state in (J.VERIFYING, J.EXTRACTING):
            return body, ("busy", st, None)
        if j.state == J.QUEUED:
            return body, ("waiting", ", ".join([st] + more), None)
        if j.state == J.PAUSED:
            return body, ("paused", _("Paused at %d%%") % (frac * 100), frac)
        if j.state == J.DONE:
            if st == _("Deleted"):
                return body, ("absent", st, None)
            if col == theme.GREEN:
                return body, ("here", ", ".join([_("On this box, in roms/%s") % j.system] + more), None)
            if st == _("Getting it ready"):
                return body, ("busy", st, None)
            return body, ("failed" if st == _("Not playable") else "here", st, None)
        if j.state == J.FAILED:
            return body, ("failed", _("Download failed"), None)
        return body, ("absent", st, None)

    def draw_hero(self, c, hero, jobs):
        if self.focus == "list":
            if jobs:
                return self.hero_job(c, hero, jobs[min(self.sel, len(jobs) - 1)])
            return self.hero_empty(c, hero)
        self.hero_conv(c, hero, self.panel_item())

    def hero_job(self, c, hero, j):
        app = self.app
        rec = self.record(j)
        known = "merged_screenshots" in rec or app.details.get(j.rom.get("id")) is not None
        shots = len(rommlib.screenshot_paths(rec)) if known else None
        if j.rom.get("id") is not None:
            game_art(c, app, j.rom, hero, shots, 0)
        body, state = self.job_state(j)
        title = (j.group.get("title") or j.label) if j.group else j.label
        hero_words(c, self.f, hero, title, self.job_meta(j), body=body or draw.literal(rec.get("summary") or ""), state=state,
                   size="compact", slot="act-hero")

    def hero_empty(self, c, hero):
        """Nothing downloading: what Activity is for, and the room there is (or the batch running)."""
        w = getattr(self.app, "work", None)        # (read once: the batch's thread ends it any time)
        if w:
            state = ("busy", work_label(w), w["n"] / w["total"] if w["total"] else None)
        else:
            room = max(0, self.app.free_space() - rommlib.keep_free_bytes(self.app.cfg))
            state = ("absent", _("%s free for downloads") % human_size(room), None)
        hero_words(c, self.f, hero, _("Nothing downloading"), _("Games you download from RomM line up here"),
                   body=_("They keep going while you play, and wait when the drive is short of room."),
                   state=state, size="compact", slot="act-hero")

    def compress_line(self):
        """The door's line: how much Compress could make smaller, once the look is in."""
        ok = [x for x in (self.compressible or []) if x.get("enabled")]
        if ok:
            return games_count(len(ok)) + ", " + _("%s could be smaller") % human_size(sum(x["size"] for x in ok))
        return _("Pick games already here to make smaller")

    def hero_conv(self, c, hero, it):
        """The Compressing tab's focus: the conversion (what it becomes, how far), or the way into Compress."""
        k = it["kind"]
        f = self.f
        if k == "more":
            return hero_words(c, f, hero, _("Compress games already here"), self.compress_line(),
                              body=_("Disc games are compressed here after they download, while nothing is playing."),
                              size="compact", slot="act-hero")
        if k == "held":
            nq = len(self.queued())
            return hero_words(c, f, hero, _("Compressing is paused"),
                              _n("%s game waiting · {A} resumes", "%s games waiting · {A} resumes", nq) % "{:,}".format(nq),
                              state=("paused", _("Compressing paused — it carries on where it stopped"), None),
                              size="compact", slot="act-hero")
        system = (it.get("task") or {}).get("system")
        meta = ", ".join(([self.app.system_name(system)] if system else []) + [_("to %s") % self.mode(it)] +
                         ([human_size(it["size"])] if it.get("size") else []))
        if k == "running":
            st, frac = conversion_status(it)
            if self.held or ((it.get("cur") or {}).get("paused")):
                state = ("paused", _("Paused at %d%%") % (frac * 100), frac)
            else:
                state = ("busy", st, frac)
            body = None
        else:
            state = ("waiting", sentence(self.wait_words(it)), None)
            body = room_note(it) if it.get("wait") == "space" else None
        hero_words(c, f, hero, self.conv_title(it), meta, body=body or "", state=state, size="compact",
                   slot="act-hero")

    @staticmethod
    def wait_words(it):
        return _("waits for %s") % it["tool"] if it.get("tool") else \
            _("waits for space") if it.get("wait") == "space" else _("waits its turn")

    # -- the Downloads tab
    def row_state(self, j):
        """A download's state column (spotlist.spot_row's state): a bar and how far while it runs
        or unpacks; a wait the clock mark and its words (neutral; AMBER only when it needs you:
        space, Pause all, a stall); the tick and where it
        went when done; the needs-you mark and why when it failed."""
        J, d = rommlib.Job, self.app.downloader
        st, col = self.status(j)
        if j.state == J.DOWNLOADING:
            if col == theme.AMBER:                 # stalled
                return ("words", st, theme.AMBER)
            frac = (j.done_bytes / j.total_bytes) if j.total_bytes else 0.0
            words = "%d%%" % (frac * 100)
            if j.speed and j.total_bytes:
                words += ", " + _("%s left") % time_left(max(0, j.total_bytes - j.done_bytes) / j.speed)
            return ("bar", frac, _("%s (slowed)") % words if d.speed_limit() else words, theme.DIM)
        if j.state in (J.VERIFYING, J.EXTRACTING):
            if getattr(j, "unpack_wait", False):
                return ("mark", "waiting", st, theme.DIM)
            return ("mark", "busy", st, theme.DIM)       # (no bar: how far an unpack is isn't known)
        if j.state == J.QUEUED:          # routine waits in neutral words; AMBER only for what needs you (space)
            return ("mark", "waiting", st, col)
        if j.state == J.PAUSED:
            frac = (j.done_bytes / j.total_bytes) if j.total_bytes else 0.0
            return ("mark", "paused", _("Paused at %d%%") % (frac * 100), theme.DIM)
        if j.state == J.DONE:
            if col == theme.GREEN:
                if self.chd_state(j) == "compressing":
                    return ("words", _("Compressing"), theme.DIM)
                return ("mark", "here", _("Done, in roms/%s") % j.system, theme.DIM)
            return ("words", st, theme.AMBER if col == theme.AMBER else theme.DIM)
        if j.state == J.FAILED:
            why = _("Failed: %s") % short_reason(j.message) if j.message else ""
            f = self.f
            if not why or measure(f.small, why) > STATE_W_ACT - 22:     # (a long reason: the hero says it whole)
                why = _("Failed")
            return ("mark", "needs", why, theme.RED)
        return ("words", st, theme.DIM)

    def draw_list(self, c, top, jobs):
        f, app = self.f, self.app
        n = self.ROWS = rows_fit(top)
        if not jobs:
            text(c, f.body, _("Nothing failed or finished lately."), (M, top), theme.DIM)
            r = pygame.Rect(M, top + f.body.get_height() / theme.K + 16, TEXT_W, door_h())
            app.hit(r, self.compress)
            door_row(c, f, r, True, _("Compress games already here"), self.compress_line(), slot="act-door")
            return
        self.sel = min(self.sel, len(jobs) - 1)
        over = len(jobs) > n
        for k, i in enumerate(self.visible(n)):
            r = row_rect(top, k, x1=W - M - (12 if over else 0))
            app.hit(r, lambda i=i: self.tap_row(i))
            j = jobs[i]

            def lead(c_, rr, j=j):
                if not self.draw_pick(c_, j, (rr.left + 6 + COVER_W // 2, rr.centery)):
                    cover_lead(app, j.rom)(c_, rr)
            size = j.total_bytes or j.rom.get("fs_size_bytes") or 0
            spot_row(c, f, r, i == self.sel, j.label, lead=lead, size=human_size(size) if size else "",
                     meta=short_platform(app.system_name(j.system)), state=self.row_state(j), state_w=STATE_W_ACT, slot="act-dl")
        if over:
            scrollbar(c, (W - M - 4, top, 4, n * row_pitch() - ROW_GAP), n / len(jobs), self.sel / max(1, len(jobs) - 1))

    # -- the Compressing tab
    def draw_panel(self, c, top):
        f, app = self.f, self.app
        items = self.panel_items()
        self.psel = max(0, min(self.psel, len(items) - 1))
        n = rows_fit(top)
        if len(items) == 1:                        # nothing compressing: say so, then the way into Compress
            text(c, f.body, _("Nothing compressing."), (M, top), theme.DIM)
            r = pygame.Rect(M, top + f.body.get_height() / theme.K + 16, TEXT_W, door_h())
            app.hit(r, lambda: self.tap_panel(0))
            door_row(c, f, r, True, _("Compress games already here"), self.compress_line(), slot="act-door")
            self.draw_lately(c, r.bottom + 24, n - 2)
            return
        if self.psel < self.pscroll:
            self.pscroll = self.psel
        elif self.psel >= self.pscroll + n:
            self.pscroll = self.psel - n + 1
        self.pscroll = max(0, min(self.pscroll, len(items) - n)) if len(items) > n else 0
        shown = items[self.pscroll:self.pscroll + n]
        for k, it in enumerate(shown):
            i = self.pscroll + k
            r = row_rect(top, k, x1=W - M - (12 if len(items) > n else 0))
            app.hit(r, lambda i=i: self.tap_panel(i))
            self.conv_row(c, r, it, i == self.psel)
        if len(items) > n:
            scrollbar(c, (W - M - 4, top, 4, n * row_pitch() - ROW_GAP), n / len(items),
                      self.psel / max(1, len(items) - 1))
        else:
            self.draw_lately(c, top + len(items) * row_pitch() + 10, n - len(items))

    def conv_row(self, c, r, it, on):
        f, k = self.f, it["kind"]
        if k == "more":
            spot_row(c, f, r, on, _("Compress games already here"), sub=self.compress_line(), chevron_on=True,
                     slot="act-conv")
            return
        if k == "held":
            nq = len(self.queued())
            spot_row(c, f, r, on, _("Compressing is paused"), lead=mark_lead("absent"),
                     state=("words", _n("%s game waiting", "%s games waiting", nq) % "{:,}".format(nq), theme.AMBER),
                     state_w=STATE_W_ACT, slot="act-conv")
            return
        system = (it.get("task") or {}).get("system")
        meta = _("to %s") % self.mode(it)
        if k == "running":
            st, frac = conversion_status(it)
            paused = self.held or (it.get("cur") or {}).get("paused")
            left = conversion_left(it)
            words = "%d%%" % (frac * 100) + (", " + _("%s left") % time_left(left) if left is not None else "")
            state = ("mark", "paused", _("Paused at %d%%") % (frac * 100), theme.AMBER) if paused else \
                ("bar", frac, words, theme.DIM)
        else:
            wait = it.get("tool") or it.get("wait") == "space"
            state = ("words", sentence(self.wait_words(it)), theme.AMBER if wait else theme.DIM)
        spot_row(c, f, r, on, self.conv_title(it), lead=mark_lead("busy" if k == "running" else "waiting"),
                 size=human_size(it["size"]) if it.get("size") else "",
                 meta=", ".join(([short_platform(self.app.system_name(system))] if system else []) + [meta]),
                 state=state, state_w=STATE_W_ACT, slot="act-conv")

    def draw_lately(self, c, y, room):
        """What finished lately (done, failed, skipped), under the queue while there's room: rows
        that only say (Conversions, under X Actions, acts on them)."""
        done = [r for r in self.convs if r["kind"] in RESULT_COLOURS]
        if not done or room < 2:
            return
        f = self.f
        text(c, f.small, _("Lately"), (M, y), theme.DIM)
        y += f.small.get_height() / theme.K + 8
        for k, r in enumerate(done[:room - 1]):
            rr = pygame.Rect(M, y + k * row_pitch(), W - 2 * M, T(ROW_H))
            if rr.bottom > CONTENT_BOTTOM:
                break
            kind = r["kind"]
            word, col = _v(RESULT_LABELS[kind]), getattr(theme, RESULT_COLOURS[kind])
            spot_row(c, f, rr, False, self.conv_title(r), lead=mark_lead({"ok": "here", "failed": "needs"}.get(kind, "absent")),
                     meta=result_line(r, self.mode(r)), state=("words", word, col if kind != "ok" else theme.DIM),
                     state_w=STATE_W, slot="act-lately")


    @staticmethod
    def conv_title(r):
        return ConversionsScreen.title(r)

    @staticmethod
    def mode(r):
        return _v(rommlib.CONVERT_LABELS.get((r.get("task") or {}).get("mode") or r.get("mode"), ""))
