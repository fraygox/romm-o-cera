"""Check games: the quick and full check of what's on the box."""
import os
import threading
import time

import rommlib
from rbui import pads, theme
from rbui.draw import text
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v, N_
from rbui.widgets.layout import bubble_at
from rbui.widgets.toolpage import (CONTENT, head as list_head, message, need_mark, row as list_row, ROW_GAP, ROWS_TOP,
                                  Side as Panel, split, tall_rows, two_line_extra)
from rbui.replace import by_title_note
from rbui.screens.base import ListScreen, Screen
from rbui.screens.box_data import files_count
from rbui.screens.unseen import UnseenScreen
from rbui.modals import Confirm, NAMED, what_goes
from rbui.widgets.hero import day


WHY_UNVERIFIED = {rommlib.UNVERIFIED_ROMM: N_("RomM didn't send its record"),           # (_v() where shown)
                  rommlib.UNVERIFIED_ZIP: N_("a zip the box can't unpack"),
                  rommlib.UNVERIFIED_SLOW: N_("chdman verify didn't finish (see the log)"),
                  rommlib.UNVERIFIED_ERROR: N_("the check itself went wrong (in the log)")}


def check_counts(findings):
    """(damaged, can't be read, differ from RomM), in games: a game with two
    findings counts once, as the worse of them."""
    worst = {}
    for f in findings:
        rel = os.path.relpath(f.get("path") or "?", os.path.join(rommlib.ROMS_ROOT, f.get("system") or ""))
        key = (f.get("system"), rel.split(os.sep)[0]) if f.get("path") else id(f)
        rank = 1 if f.get("io_error") else 0 if f["severity"] == "damaged" else 2
        worst[key] = min(rank, worst.get(key, 2))
    n = list(worst.values())
    return n.count(0), n.count(1), n.count(2)


def unverified_line(st):
    """What a check couldn't verify, as one line ("12 games not verified
    (missing chdman)"), or ""."""
    n = st.get("unverified")
    if not n:
        return ""
    tools = st.get("unverified_tools") or ["chdman"]        # a check saved by v0.9.0: CHDs only
    by = st.get("unverified_by") or {}
    missing = [t for t in tools if t not in WHY_UNVERIFIED]
    bits = ([_("missing %s") % ", ".join(missing)] if missing else []) + \
        [(_n("%(why)s for %(n)d", "%(why)s for %(n)d", by[t]) % {"why": _v(WHY_UNVERIFIED[t]), "n": by[t]} if by.get(t) and len(tools) > 1
          else _v(WHY_UNVERIFIED[t])) for t in tools if t in WHY_UNVERIFIED]
    return _n("%(n)s game not verified (%(why)s)", "%(n)s games not verified (%(why)s)", n) % {"n": "{:,}".format(n), "why": "; ".join(bits)}


def unmatched_line(st):
    n = st.get("unmatched")
    return _n("%s game not in RomM under the same file name", "%s games not in RomM under the same file name",
              n) % "{:,}".format(n) if n else ""


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def not_fully_checked(st):
    """Games a check couldn't compare with RomM in full: not verified, or not
    in RomM under their file name (only their tracks and disc images looked at)."""
    st = st if isinstance(st, dict) else {}
    return _count(st.get("unverified")) + _count(st.get("unmatched"))


def games_in(findings):
    """How many games the findings are about (a game with two counts once)."""
    return sum(check_counts(findings))


def check_result(st, findings, deep):
    """What a finished check found, as one line and its colour, for the toast."""
    st = st or {}
    if st.get("no_games_folder"):
        return _("The games folder %s wasn't found: nothing was checked") % rommlib.ROMS_ROOT, theme.AMBER
    if not st.get("checked"):
        return _("No games found to check"), theme.AMBER
    head = _n("Checked %(n)s game: %(result)s", "Checked %(n)s games: %(result)s", st["checked"])
    n = "{:,}".format(st["checked"])
    if findings:
        return head % {"n": n, "result": needs_a_look(games_in(findings))}, theme.AMBER
    k = not_fully_checked(st)
    if k:
        return head % {"n": n, "result": _n("nothing wrong found · %d not fully checked",
                                            "nothing wrong found · %d not fully checked", k) % k}, theme.GREEN
    return head % {"n": n, "result": _("every game looks right") if deep else _("nothing wrong found")}, theme.GREEN


def needs_a_look(n):
    """'3 games need a look'."""
    return _n("%s game needs a look", "%s games need a look", n) % "{:,}".format(n)


class QueuedAgain:
    """The findings queued to download again (path -> its job). One counts while its
    download waits, runs or is done; once that failed or was cancelled it can be
    queued again (its row says so instead of "queued")."""

    def __init__(self):
        self.jobs = {}

    def add(self, path, job=None):
        self.jobs[path] = job

    def __contains__(self, path):
        if path not in self.jobs:
            return False
        j = self.jobs[path]
        return j is None or getattr(j, "state", None) not in (rommlib.Job.FAILED, rommlib.Job.CANCELLED)

    def done(self, path):
        """Its download finished (RomM's copy is on the box now)."""
        j = self.jobs.get(path)
        return j is not None and getattr(j, "state", None) == rommlib.Job.DONE

    def tag(self, path):
        """The row's tag while it counts: "downloaded" once done, else "queued"."""
        return _("downloaded") if self.done(path) else _("queued")

    def failed(self, path):
        """Why the download queued for this finding failed (its job's message), else None."""
        j = self.jobs.get(path)
        if j is not None and getattr(j, "state", None) == rommlib.Job.FAILED:
            return getattr(j, "message", "") or _("It didn't finish")
        return None

    def forget_finished(self):
        """A newer check came in: what it finds is the game as it is now, so a download that
        already finished or failed says nothing about it (one still waiting or running stays)."""
        for path, j in list(self.jobs.items()):
            if j is not None and getattr(j, "state", None) in (rommlib.Job.DONE, rommlib.Job.FAILED, rommlib.Job.CANCELLED):
                del self.jobs[path]


class AuditScreen(ListScreen):
    """Check what's on the box against RomM; damaged games can be downloaded
    again. Red: damaged or incomplete. Amber: not RomM's copy (another dump,
    a trimmed image…), which may well play. Picked findings (amber ones
    too) download again together from the X Actions menu."""
    LOAD_ERROR_HEAD = N_("The check didn't finish")
    ROWS, ROW_H = 9, 56
    PICKS, PICK_WHAT, JUMP = True, "findings", N_("System")
    running = None        # the last check's "finished" event: one check runs at a time, even after B

    def __init__(self, app, deep=False, systems=None):
        """systems: only these folders (the platforms a big download brought in); such a check
        isn't kept as the last check, which covers every system."""
        super().__init__(app)
        self.deep = deep
        self.cancel = threading.Event()
        self.finished = AuditScreen.running = threading.Event()
        self.where = ""
        self.earlier = False               # an earlier check's result is on disk
        self.saved = False                 # this one's is, or is being written
        self.findings = None
        self.stats = None
        self.sel = self.scroll = 0
        self.queued = QueuedAgain()
        self.t0 = time.time()
        by_sys = {}
        for p in app.platforms:
            if systems is None or p["_system"] in systems:
                by_sys.setdefault(p["_system"], []).append(p["id"])

        def progress(system, name):
            self.where = "roms/%s/%s" % (system, name)

        def run():
            try:
                f, stats = rommlib.audit(app.api, by_sys, deep=deep, progress=progress, cancel=self.cancel)
                f = self.order(f)
                self.earlier = os.path.exists(rommlib.audit_path())
                if self.cancel.is_set():
                    return f, stats
                # some systems, or no games folder (a drive not mounted?): keep the last; no games at all clears it
                if systems is None and by_sys and not (stats or {}).get("no_games_folder"):
                    self.saved = True                    # (from here on B only leaves: this result is the last one)
                    try:
                        rommlib.save_audit(f, stats, deep)
                        last = rommlib.load_audit()
                        app.post(lambda: app.audit_saved(last)) if app.live else app.audit_saved(last)
                    except OSError as e:
                        self.saved = False
                        rommlib.log("audit save: %s" % e)
                return f, stats
            finally:
                self.finished.set()                      # stopped for real: a new check may start

        def done(res):
            f, self.stats = res
            self.findings = self.order(f)
            st = app.stack
            if self.cancel.is_set():
                if not self.saved:
                    app.toast(_("Check stopped; the last result is kept") if self.earlier
                              else _("Check stopped; nothing was saved"))
                elif st and isinstance(st[-1], CheckScreen):
                    app.last_check(st[-1].checked)       # (Back came while it was being saved: Check games read the one before)
                return
            if len(st) > 1 and st[-1] is self and isinstance(st[-2], CheckScreen):
                app.toast(*check_result(self.stats, self.findings, deep))
                app.pop()                                # Check games shows what was found
        app.bg(run, done, self.load_failed("findings"))

    findings = None     # what the check found, once it's done
    base = 0            # sel of the first finding (CheckScreen puts three tiles above them)

    def listed(self):
        return self.findings or []

    @staticmethod
    def order(findings):
        rank = {"damaged": 0, "differs": 1}
        return sorted(findings, key=lambda x: (rank.get(x["severity"], 2), x["system"], x["path"]))

    def crumbs(self):
        return self.trail(_("Full check") if self.deep else _("Quick check"))

    def hints(self):
        if self.findings is None:
            return [("B", _("Stop"))]
        h = [("A", _("Download again")), ("X", pads.ACTIONS)] if self.findings else []
        if self.redownloadable():
            h.append(("Y", _("Download all damaged again")))
        return self.list_hints(*h)

    def ours(self, f):
        """The finding is in a game the app downloaded (its records): only those are downloaded
        again over; a copy put here another way is never written over or deleted by the app."""
        lib = self.app.library                     # as the app wrote it (a file put in its place isn't)
        # (only the records that bear on this file are looked at, not every file the app ever wrote:
        # the same answer as owns() over them all, since a file that makes it true is one of theirs)
        return lib.owns(f["path"], lib.owned(near=[f["path"]]))

    SHOWN_FOR = 2.0                 # the detail panel's reading of the disk is this old at most

    def shown(self, f):
        """(ours(f), the file's size in words) for the detail panel, which is drawn every frame:
        read from the disk again only when the focus is on another finding, the app's records
        changed (a download or delete finished: Library.stamp), or SHOWN_FOR has passed (a file
        put in its place by hand changes no record). What a download again replaces never goes by
        this: replaced() asks ours() afresh."""
        def read():
            try:
                here = human_size(os.path.getsize(f["path"]))
            except OSError:
                here = ""
            return self.ours(f), here
        return self.app.look(("finding", f["path"]), read, self.app.records_stamp(), keep=self.SHOWN_FOR)

    def redownloadable(self):
        """What "Download all damaged again" takes: not a file the box
        couldn't read (the drive may be failing or gone: downloading every game again onto it
        wouldn't help)."""
        return [f for f in (self.findings or []) if f["severity"] == "damaged" and f.get("rom")
                and not f.get("io_error") and f["path"] not in self.queued]

    def jump_label(self, f):
        return f["system"]

    def pickable(self, f):
        return bool(f.get("rom")) and f["path"] not in self.queued

    def unpickable_why(self, f):
        return _("Already queued") if f["path"] in self.queued else \
            _("Not in RomM under this name — can't download it again") if not f.get("rom") else \
            _("Can't download it again")

    def list_actions(self):
        n = len({f["rom"]["id"] for f in self.redownloadable()})
        return [(_("Download all damaged again"), _n("%s game; amber ones are left alone",
                                                     "%s games; amber ones are left alone", n) % "{:,}".format(n),
                 self.redownload_all)] if n else []

    def pick_entries(self, picked):
        todo = [f for f in picked if self.pickable(f)]
        dmg = sum(1 for f in todo if f["severity"] == "damaged")
        dif = len(todo) - dmg
        sub = ", ".join(x for x in (_n("%d damaged", "%d damaged", dmg) % dmg if dmg else "",
                                    _n("%d differs from RomM", "%d differ from RomM", dif) % dif if dif else "") if x)
        k = len({f["rom"]["id"] for f in todo})
        return [(_n("Download %s again", "Download %s again", len(todo)) % "{:,}".format(len(todo)), sub,
                 (lambda: self.redownload_many(
                     todo, _n("Download %s picked game again?", "Download %s picked games again?", k) % "{:,}".format(k),
                     _("RomM's copies replace the ones on the box (saves are kept), the ones that only differ "
                       "from RomM too.") + self.by_name_note(todo))) if todo else None)]

    @staticmethod
    def by_name_note(todo):
        """The confirm's word on games RomM has only under another name: matched by title,
        so another release of the game than the one here."""
        return by_title_note(f["rom"] for f in todo if f.get("via") == "name")

    def inside_folder(self, f):
        """The finding is a file inside a game's folder (a track, a disc of a set)."""
        return os.path.dirname(os.path.normpath(f["path"])) != os.path.join(rommlib.ROMS_ROOT, f["system"])

    @staticmethod
    def renamed(f):
        """RomM's copy has another file name than the broken one on the box."""
        new = (f["rom"].get("fs_name_no_ext") or os.path.splitext(f["rom"].get("fs_name") or "")[0]).lower()
        return bool(f.get("via")) or (new and new != os.path.splitext(os.path.basename(f["path"]))[0].lower())

    def replaced(self, f):
        """The files downloading this finding's game again replaces when the app didn't download
        it: exactly the game's own files (their_files) and the broken file. [] for the app's own."""
        # (every damaged file of the game, not only the one it was asked on)
        bad = [f] + [g for g in self.findings or [] if g is not f and g["severity"] == "damaged" and g["system"] == f["system"]
                     and (g.get("rom") or {}).get("id") == f["rom"]["id"]]
        if all(self.ours(g) for g in bad):
            return []
        lib = self.app.library
        # (and the broken sheet's own tracks: RomM's copy may have another name, which finds none of them)
        mine = lib.their_files(f["rom"], f["system"]) + lib.their_files_at([f["path"]], f["system"])
        return sorted({os.path.normpath(p) for p in mine} | {os.path.normpath(g["path"]) for g in bad})

    def theirs_note(self, todo, replaced=None):
        """The confirm's word on games the app didn't download: the files RomM's copies replace.
        replaced: {game id: replaced() of its finding}, when already worked out (redownload_many)."""
        uniq = {}
        for f in todo:                           # each game once, by the finding its download goes by
            uniq.setdefault(f["rom"]["id"], f)
        if replaced is None:
            replaced = {rid: self.replaced(f) for rid, f in uniq.items()}
        theirs = [f for rid, f in uniq.items() if replaced[rid]]
        if not theirs:
            return ""
        files = [os.path.relpath(p, os.path.join(rommlib.ROMS_ROOT, f["system"]))
                 for f in theirs for p in replaced[f["rom"]["id"]]]
        return " " + _n("Not as RomM-o-Cera downloaded them (%(n)s game: put here another way, or changed since), so "
                        "these files are replaced: %(files)s. Notes, saves and other files beside them stay.",
                        "Not as RomM-o-Cera downloaded them (%(n)s games: put here another way, or changed since), so "
                        "these files are replaced: %(files)s. Notes, saves and other files beside them stay.", len(theirs)) % {
            "n": "{:,}".format(len(theirs)), "files": what_goes(files, NAMED)}

    def redownload(self, f, pins=None, replace=None):
        """replace, pins: what its confirm named and as it was then (open_finding, redownload_many);
        without them, what the game's files are now."""
        app = self.app
        # always the broken file shown, which the user asked to replace: RomM's copy can land under
        # another name, or unpack beside it (a zipped cue/bin for a junk .chd of that name); the
        # downloader never deletes a path the new copy holds
        if replace is None:
            replace = self.replaced(f) or [f["path"]]
        job = app.downloader.enqueue(dict(f["rom"]), f["system"], replace=replace, pins=pins)
        self.queued.add(f["path"], job)

    def action(self, a):
        app = self.app
        if self.findings is None:
            if a in ("back", "quit"):
                self.cancel.set()
                app.toast(_("Stopping the check…"))
                super().action("back")
            return
        n = len(self.findings)
        if self.planning:                        # working out a confirm (plan): Back leaves, and drops it
            if a == "back":
                self.cancel.set()
                super().action(a)
            return
        if self.nav(a) or self.pick_action(a):
            return
        if a == "ok" and n:
            self.open_finding(self.findings[self.sel])
        elif a == "y" and self.redownloadable():
            self.redownload_all()
        else:
            if a == "back":
                self.cancel.set()
            super().action(a)

    def open_finding(self, f):
        app = self.app
        if not f.get("rom"):
            app.toast(_("Not in RomM under this name — can't download it again"), theme.AMBER)
        elif f["path"] in self.queued:
            app.toast(_("Already queued"))
        else:
            def work():                          # what RomM's copy replaces, pinned as it is now: not on the UI thread
                files = self.replaced(f)         # ([] for a game as the app downloaded it)
                return files, rommlib.pin_files(files or [f["path"]])
            self.plan(work, lambda res: self.ask_again(f, *res), key=lambda: self.sel)

    def ask_again(self, f, files, pins):
        """The confirm of downloading one finding's game again: files (replaced(f)) are named, and
        with pins (as they were when it was worked out) they are all the download replaces."""
        app = self.app
        name = f["rom"].get("name") or os.path.basename(f["path"])
        if self.inside_folder(f):
            how = _("RomM's copy of the game is downloaded into its folder again (saves are kept).")
        elif self.renamed(f):
            how = _("RomM's copy (%s) is downloaded; then saves move to its name and the broken file is "
                    "deleted.") % (f["rom"].get("fs_name") or name)
        else:
            how = _("RomM's copy replaces the one on the box (saves are kept).")
        if f.get("via") == "name":
            how += " " + _("RomM has it only under another name, matched by title: it's another release.")
        if files:
            sysdir = os.path.join(rommlib.ROMS_ROOT, f["system"])
            how += " " + _("It isn't as RomM-o-Cera downloaded it (put here another way, or changed since), so "
                           "these files are replaced: %s.") % what_goes([os.path.relpath(p, sysdir) for p in files], len(files))
        if f.get("io_error"):
            how = _("The box couldn't read this file: check the drive or card first.") + " " + how
        app.modal = Confirm(app, _("Download %s again?") % name, "%s. %s" % (f["problem"].split(" · ")[0], how),
                            _("Download again"),
                            lambda: (self.redownload(f, pins, files or [f["path"]]),
                                     app.toast_as("queued", _("Queued: %s") % name, theme.GREEN)),
                            danger=True)                     # it replaces the files here

    def redownload_all(self):
        todo = self.redownloadable()
        n = len({f["rom"]["id"] for f in todo})
        self.redownload_many(todo, _n("Download %s damaged game again?", "Download %s damaged games again?", n)
                             % "{:,}".format(n),
                             _("RomM's copies replace the damaged ones. Games that only differ from RomM "
                               "(amber) are left alone.") + self.by_name_note(todo))

    def redownload_many(self, todo, title, body):
        """Each game once (two findings can be one game), after a confirm: body, then the files
        replaced of games the app didn't download (theirs_note)."""
        app = self.app
        uniq = {}
        for f in todo:
            uniq.setdefault(f["rom"]["id"], f)

        def work():                              # each game's files read and pinned as they are now: not on the UI thread
            files = {rid: self.replaced(f) for rid, f in uniq.items()}
            return files, {rid: rommlib.pin_files(files[rid] or [f["path"]]) for rid, f in uniq.items()}

        def ask(res):
            files, pins = res

            def go():
                for rid, f in uniq.items():
                    self.redownload(f, pins[rid], files[rid] or [f["path"]])
                self.picks.clear()
                self.picking = False
                app.toast_as("queued", _n("Queued %s game", "Queued %s games", len(uniq)) % "{:,}".format(len(uniq)),
                             theme.GREEN)
            app.modal = Confirm(app, title, body + self.theirs_note(todo, files), _("Download %s") % "{:,}".format(len(uniq)),
                                go, danger=True)
        self.plan(work, ask, key=lambda: set(self.picks))

    def draw(self, c):
        if self.findings is None:
            secs = int(time.time() - self.t0)
            elapsed = _("%(minutes)d:%(seconds)02d elapsed") % {"minutes": secs // 60, "seconds": secs % 60}
            message(c, self.f, _("Checking games…"), meta=self.where or _("Asking RomM what it has…"),
                    body=elapsed + (" · " + _("full check: checksums every file") if self.deep else ""))
            return
        if self.load_error:
            message(c, self.f, _v(self.LOAD_ERROR_HEAD), color=theme.RED, body=_(
                "%s. Go back and open it again to try once more.") % self.load_error.rstrip("."))
            return
        st = self.stats or {}
        top = CONTENT.top + 2
        if not self.findings and (st.get("no_games_folder") or not st.get("checked")):
            message(c, self.f, check_result(st, self.findings, self.deep)[0] + ".", color=theme.AMBER)
            return
        dmg = sum(1 for f in self.findings if f["severity"] == "damaged")
        dif = len(self.findings) - dmg
        head = _("%(checked)d checked, %(matched)d matched to RomM.") % {"checked": st.get("checked", 0), "matched": st.get("matched", 0)} + " "
        if st.get("unverified"):
            head += unverified_line(st) + ". "
        if not self.findings:
            message(c, self.f, _("Everything looks right.") if self.deep and not not_fully_checked(st)
                    else _("Nothing wrong found."), meta=head.strip(), body=_(
                        "%s: only their tracks and disc images were looked at.") % unmatched_line(st)
                    if st.get("unmatched") else "")
            return
        x = CONTENT.left
        said = self.planning_note()
        if said:
            text(c, self.f.h3, said, (x, top), theme.AMBER, maxw=CONTENT.width)
            self.draw_rows(c, ROWS_TOP, self.ROWS)
            return
        r = text(c, self.f.h3, head, (x, top), theme.TEXT, maxw=CONTENT.width)
        x = r.right + 6
        if dmg:
            r = text(c, self.f.h3, _n("%d damaged", "%d damaged", dmg) % dmg, (x, top), theme.RED)
            x = r.right + 16
        if dif:
            text(c, self.f.h3, _n("%d differs from RomM", "%d differ from RomM", dif) % dif, (x, top), theme.AMBER)
        self.draw_rows(c, ROWS_TOP, self.ROWS)

    def draw_rows(self, c, y, rows):
        for i, r, on in self.row_rects(y, x=CONTENT.left, w=CONTENT.width, gap=ROW_GAP, rows=rows):
            f = self.findings[i]
            col = theme.RED if f["severity"] == "damaged" else theme.AMBER
            queued = f["path"] in self.queued
            list_row(c, self.f, r, on, os.path.relpath(f["path"], os.path.join(rommlib.ROMS_ROOT, f["system"])),
                     f["problem"], sub_color=col, slot="check",
                     tag=(self.queued.tag(f["path"]) if isinstance(self.queued, QueuedAgain) else _("queued")) if queued
                     else f["system"],
                     tag_color=theme.GREEN if queued else theme.DIM,
                     mark=lambda ctr, f=f, col=col: self.draw_pick(c, f, ctr) or need_mark(c, ctr, col))


DOOR = {"door": "unseen"}            # the row under the findings: Games ES can't see
CHECK = {"door": "check"}            # never checked: the first row starts one
NOTES = {"door": "notes"}            # what the last check couldn't verify or match, under DOOR

# (marked only: _v() where they're shown)
KIND = {"damaged": (N_("Damaged"), "RED"), "differs": (N_("Differs from RomM"), "AMBER")}
WHY = {"damaged": N_("It's broken or cut short, so it may not start or may stop partway. Downloading it again "
                     "replaces it; saves and states follow."),
       "differs": N_("It isn't RomM's copy: another dump or a trimmed image. It may well play. Downloading it "
                     "again replaces it with RomM's; saves and states follow.")}
WHY_IO = N_("The box got an error reading this file. The drive or card may be failing, loose or unplugged, "
            "so it isn't in Download all damaged again. Check the drive first; downloading this one again "
            "writes a fresh copy.")


def when(t):
    return day(t, clock=True)


class CheckScreen(AuditScreen):
    """Check games, from On this box: the last finished check's findings as a list beside a detail
    panel (damaged first; files changed since drop out), each one downloadable again, and under
    them the way into Games ES can't see. Y runs a quick check; X Actions has the full check and
    downloads every damaged game again."""
    ROWS, ROW_H = 9, 56
    base = 0

    def __init__(self, app):
        Screen.__init__(self, app)
        self.deep = False
        self.cancel = threading.Event()
        self.queued = QueuedAgain()
        self.sel = self.scroll = 0
        self.last = {}                     # the last finished check; None: never checked, {}: not read yet
        self.findings, self.stats = [], {}
        self.unseen = None                 # files ES can't see (counted in the background)
        self.unseen_err = None             # why that count failed

    def enter(self):
        self.app.last_check(self.checked)
        es = self.app.downloader.es
        self.unseen_err = None

        def failed(e):                     # not "Looking…" for good: say so (opening the row says why)
            self.unseen, self.unseen_err = None, e
        self.app.bg(lambda: len(rommlib.find_unseen(es)), lambda n: setattr(self, "unseen", n), failed)

    def checked(self, last):
        """The last finished check, as read (App.last_check)."""
        on = self.pick_key(self.current()) if self.last else None
        before, self.last = self.last, last
        if (before or {}).get("time") != (last or {}).get("time"):
            self.queued.forget_finished()      # a check since: a game broken again can be downloaded again
        self.findings = self.order(last["findings"]) if last else []
        self.stats = (last or {}).get("stats") or {}
        if on is not None:                     # read again: the same game keeps the focus
            self.sel = next((i for i, f in enumerate(self.listed()) if self.pick_key(f) == on), self.sel)
        self.clamp()

    def listed(self):
        return ([CHECK] if self.last is None else []) + list(self.findings) + [DOOR] + ([NOTES] if self.notes() else [])

    def notes(self):
        """The last check's lines on what it couldn't verify or match ([] for none)."""
        st = self.stats or {}
        return [x for x in (unverified_line(st), unmatched_line(st)) if x] if self.last else []

    def carried(self):
        """Findings of the last full check a later quick check kept (it can't find them itself)."""
        return [f for f in self.findings if f.get("full_time")] if self.last and not self.last.get("deep") else []

    def current(self):
        items = self.listed()
        return items[min(self.sel, len(items) - 1)]

    def crumbs(self):
        return self.trail(_("Check games"))

    def pickable(self, f):
        return f not in (DOOR, CHECK, NOTES) and AuditScreen.pickable(self, f)

    def pick_key(self, f):
        return f.get("path") or ("door", f["door"])      # the door rows have no file

    def jump_label(self, f):
        return "ES" if f is DOOR else _c("noun", "Check") if f in (CHECK, NOTES) else self.app.system_name(f["system"])

    def unpickable_why(self, f):
        # i18n: "Games ES can't see" is the name of a row in this list
        return _("Games ES can't see opens a screen of its own: it can't be picked") if f is DOOR else \
            _("Nothing to download here") if f is NOTES else AuditScreen.unpickable_why(self, f)

    def hints(self):
        it = self.current()
        if it is DOOR:
            first = [("A", _c("verb", "Open"))]
        elif it is CHECK:
            first = [("A", _("Quick check"))]
        elif it is NOTES:
            first = []
        elif not it.get("rom") or it["path"] in self.queued:
            first = []
        else:
            first = [("A", _("Download again"))]
        y = [] if it is CHECK else [("Y", _("Quick check"))]
        return self.list_hints(*(first + [("X", pads.ACTIONS)] + y))

    def list_actions(self):
        out = [(_("Quick check"), _("Missing tracks, damaged zips, cut-short discs, sizes against RomM"),
                lambda: self.start(False)),
               (_("Full check"), _("Also checksums every file and verifies CHDs: hours for a big library"),
                lambda: self.start(True))]
        return out + AuditScreen.list_actions(self)

    def start(self, deep):
        app = self.app
        if AuditScreen.running is not None and not AuditScreen.running.is_set():
            app.toast(_("The last check is still stopping; try again in a moment"), theme.AMBER)
            return
        if not app.platforms:                      # offline: a check would find nothing and say all is well
            app.load_platforms()
            app.toast(app.error or _("Still loading platforms…"), theme.AMBER)
            return
        app.push(AuditScreen(app, deep=deep))

    def action(self, a):
        app = self.app
        if self.planning:                        # working out a confirm (plan): Back leaves, and drops it
            return Screen.action(self, a) if a == "back" else None
        if self.nav(a) or self.pick_action(a):
            return
        it = self.current()
        if a == "ok":
            if it is DOOR:
                app.push(UnseenScreen(app))
            elif it is CHECK:
                self.start(False)
            elif it is not NOTES:
                self.open_finding(it)
        elif a == "y":
            self.start(False)
        else:
            Screen.action(self, a)

    def name(self, f):
        return (f.get("rom") or {}).get("name") or os.path.splitext(os.path.basename(f["path"]))[0]

    def draw(self, c):
        items = self.listed()
        a = self.last
        st = self.stats
        rows = ([] if a is not None else [(_("Check now"), _("A quick check takes a few minutes"), "")]) + \
            [(self.name(f), f["problem"].split(" · ")[0], self.app.system_name(f["system"]))
             for f in self.findings] + \
            [(_("Games ES can't see"), _("Archives a system doesn't take, games in the wrong folder"), "")] + \
            ([(_("Not fully checked"), " · ".join(self.notes()), "")] if self.notes() else [])
        lst, pan = split()
        self.BUBBLE_AT = bubble_at(lst)
        if not a:
            list_head(c, self.f, lst, _("Not checked yet") if a is None else "")
        else:
            k = st.get("checked", 0)
            note = (_n("Full check, %(date)s · %(n)s checked", "Full check, %(date)s · %(n)s checked", k) if a.get("deep") else
                    _n("Quick check, %(date)s · %(n)s checked", "Quick check, %(date)s · %(n)s checked", k)) % {
                "date": when(a.get("time")), "n": "{:,}".format(k)}
            kept = self.carried()
            if kept:
                note += " · " + _n("%(n)d from the full check of %(date)s", "%(n)d from the full check of %(date)s", len(kept)) % {
                    "n": len(kept), "date": when(max(f["full_time"] for f in kept))}
            if self.findings:
                list_head(c, self.f, lst, needs_a_look(games_in(self.findings)), self.planning_note() or note)
            else:       # a quick check can't vouch for checksums, nor any check for games it couldn't compare
                list_head(c, self.f, lst, _("Every game here looks right") if a.get("deep") and not not_fully_checked(st)
                          else _("Nothing wrong found"), note, color=theme.GREEN)
        def door_st():
            n = self.unseen
            st_, col = (files_count(n), theme.AMBER) if n else ((_("None"), theme.GREEN) if n == 0 else ("", None))
            return (_("Couldn't look"), theme.AMBER) if self.unseen_err is not None else (st_, col)

        def need(i):                            # the door's or the notes' line, when it takes two lines
            if items[i] not in (DOOR, NOTES):
                return 0
            return two_line_extra(self.f, self.ROW_H, lst.width - 22 - 20 - (28 if items[i] is DOOR else 0),
                                  rows[i][1], door_st()[0] if items[i] is DOOR else "")
        for i, r, on in tall_rows(self, lst, need):
            f = items[i]
            if f is CHECK:
                list_row(c, self.f, r, on, rows[i][0], rows[i][1], slot="check-now", chevron=True)
                continue
            if f is NOTES:
                list_row(c, self.f, r, on, rows[i][0], rows[i][1], slot="check-notes")
                continue
            if f is DOOR:
                st_, col = door_st()
                list_row(c, self.f, r, on, rows[i][0], rows[i][1], st_, col, slot="check-door", chevron=True)
                continue
            col = getattr(theme, self.kind(f)[1])
            queued = f["path"] in self.queued
            failed = not queued and isinstance(self.queued, QueuedAgain) and self.queued.failed(f["path"])
            # its system as the row's state words; queued again or failed: a tag in that colour instead
            tag = (self.queued.tag(f["path"]) if isinstance(self.queued, QueuedAgain) else _("queued")) if queued \
                else _("failed") if failed else None
            list_row(c, self.f, r, on, rows[i][0], rows[i][1], "" if tag else rows[i][2], sub_color=col, slot="check",
                     tag=tag, tag_color=theme.GREEN if queued else theme.RED,
                     mark=lambda ctr, f=f, col=col: self.draw_pick(c, f, ctr) or need_mark(c, ctr, col))
        self.draw_panel(c, pan, self.current())

    def draw_panel(self, c, pan, it):
        p = Panel(c, self.f, pan, app=self.app, key=self.sel, slot="check-panel")
        if it is DOOR:
            n = self.unseen
            if self.unseen_err is not None:
                p.title(_("Games ES can't see"), _("Couldn't look through the games folder"), theme.AMBER)
            else:
                p.title(_("Games ES can't see"), _("Looking…") if n is None else files_count(n) if n else
                        _("ES sees every game file here"), theme.AMBER if n else theme.GREEN if n == 0 else None)
            p.lead(_("Archives in a system that doesn't take them, and games in another system's folder. "
                     "Unpack them, move them where they belong, or delete them."), lines=4)
            return
        if it is CHECK:
            p.title(_("Check games"), _("Not checked yet"))
            p.lead(_("Quick check looks for missing tracks, damaged zips and cut-short discs, and compares "
                      "sizes with RomM: a few minutes. Full check (in Actions) also checksums every file: hours "
                      "for a big library."), lines=5)
            p.lead(_("What it finds stays here until the next check. Damaged games can be downloaded again; "
                     "saves follow."))
            return
        if it is NOTES:
            st = self.stats or {}
            p.title(_("Not fully checked"), " · ".join(self.notes()))
            if st.get("unverified"):
                p.prose(_("%s. A missing tool can be installed. Games that couldn't be verified are "
                          "tried again on the next check; some (a zip this box can't unpack) never can be.")
                        % unverified_line(st), label=_("Not verified"), lines=4)
            if st.get("unmatched"):
                p.prose(_("%s: only their tracks and disc images were looked at, not their sizes or checksums "
                          "against RomM.") % unmatched_line(st), label=_("Not in RomM"), lines=4)
                names = [n for n in st.get("unmatched_names") or [] if isinstance(n, str)]
                if names:              # which they are (an older version's check didn't keep their names)
                    more = _count(st.get("unmatched")) - len(names)
                    p.prose(" · ".join(names) + (" · " + _n("and %d more", "and %d more", more) % more
                                                 if more > 0 else ""), label=_("Which games"))
            return
        if it is None or not self.findings:
            return
        kind, col = self.kind(it)
        failed = self.queued.failed(it["path"]) if isinstance(self.queued, QueuedAgain) else None
        done = isinstance(self.queued, QueuedAgain) and self.queued.done(it["path"])
        p.title(self.name(it), _("Downloaded again: Quick check to see it") if done else
                _("Queued to download again") if it["path"] in self.queued else
                _("Download failed") if failed else kind,
                theme.GREEN if it["path"] in self.queued else theme.RED if failed else getattr(theme, col))
        ours, here = self.shown(it)             # (read from the disk: not every frame)
        last = self.last or {}
        # (the day alone: the fact has one line, and the list's header gives the time)
        found = (_("Full check, %s") % day(it["full_time"])) if it.get("full_time") else \
            (_("Full check, %s") if last.get("deep") else _("Quick check, %s")) % day(last.get("time"))
        p.facts([(_("System"), self.app.system_name(it["system"])), (_("On this box"), here), (_("Found by"), found)],
                lines=2)
        p.facts([(_("File"), "roms/%s/%s" % (it["system"], os.path.relpath(
            it["path"], os.path.join(rommlib.ROMS_ROOT, it["system"]))))], cols=1, lines=2)
        p.prose(it["problem"].replace(" · ", ". ") + ".", label=_("What's wrong"), lines=3)
        if failed:
            p.prose(failed.rstrip(".") + ".", label=_("Downloading it again failed"), lines=3)
        p.lead(_v(WHY_IO) if it.get("io_error") else
                _("RomM has no game under this file name, so it can't be downloaded again from here.")
                if not it.get("rom") else _v(WHY.get(it["severity"], "")) + ("" if ours else
                " " + _("It isn't as RomM-o-Cera downloaded it (put here another way, or changed since): downloading it "
                        "again replaces its files (listed in the confirm); notes, saves and other files beside it "
                        "stay.")), lines=5)

    @staticmethod
    def kind(f):
        """(what the finding is, theme colour name)."""
        if f.get("io_error"):
            return _("Can't be read"), "RED"
        k = KIND.get(f["severity"])
        return (_v(k[0]), k[1]) if k else (_("Needs a look"), "AMBER")
