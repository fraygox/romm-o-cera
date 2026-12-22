"""Compare with RomM: the games of one platform or collection that are on this box, each against
RomM's copy (opened from that platform's or collection's game list, never library-wide)."""
import os
import threading
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.draw import circle, installed_mark, measure, text
from rbui.modals import Confirm, DownloadConfirm
from rbui.screens.base import letter_of, ListScreen
from rbui.widgets.hero import time_ago

from rbui.widgets.spotlight import tab_row
from rbui.widgets.toolpage import CONTENT, message, need_mark, row as list_row, ROW_GAP, ROWS_TOP, Side, split

TOP = ROWS_TOP                               # the rows' y, under the filter tabs
AREA = pygame.Rect(CONTENT.left, TOP, CONTENT.width, CONTENT.bottom - TOP)
# (key, pill label, statuses it shows)
FILTERS = [("all", N_("All"), None),
           ("matches", N_("Matches RomM"), (rommlib.MATCHES, rommlib.COMPRESSED)),
           ("newer", N_("Newer in RomM"), (rommlib.NEWER,)),
           ("differs", N_("Differs"), (rommlib.DIFFERS,)),
           ("not_in_romm", N_("Not in RomM"), (rommlib.NOT_IN_ROMM,))]
# what an empty filter says, by its key
NONE_HERE = {"all": N_("No games here."), "matches": N_("No game here matches RomM."),
             "newer": N_("No game here is newer in RomM."), "differs": N_("No game here differs from RomM."),
             "not_in_romm": N_("No game here is missing from RomM.")}


ROW_LABEL = {rommlib.COMPRESSED: N_("Matches (compressed)")}      # a row's status, short enough for narrow lists


def row_label(it):
    return _v(ROW_LABEL[it["status"]]) if it["status"] in ROW_LABEL else it["label"]


def state_color(status):
    """A compare status's colour (theme tokens, read when drawn)."""
    return {rommlib.MATCHES: theme.GREEN, rommlib.COMPRESSED: theme.GREEN,
            rommlib.NEWER: theme.BLUE, rommlib.DIFFERS: theme.AMBER}.get(status, theme.DIM if status else theme.TEXT)


def display_name(it):
    """RomM's name for a game it has, else the file's name without its extension."""
    rom = it.get("rom")
    if rom and rom.get("name"):
        return rom["name"]
    n = it["name"]
    return os.path.splitext(n)[0] if it.get("size") is not None else n


def system_of(it):
    """The roms/<system> folder an item is in."""
    rel = os.path.relpath(it["path"], rommlib.ROMS_ROOT)
    return rel.split(os.sep)[0]


ACTIONABLE = (rommlib.NEWER, rommlib.DIFFERS)


def parts_of(it):
    """The RomM games an item holds, each with its own status and files (one for a lone game)."""
    return it.get("parts") or ([{"rom": it["rom"], "status": it["status"], "paths": it["paths"]}] if it.get("rom") else [])


def targets(it):
    """The RomM games of an item that RomM has a different copy of: [{"rom", "status", "paths"}].
    A set of discs lists only the ones that changed."""
    return [x for x in parts_of(it) if x["status"] == it["status"]]


def replaceable(it):
    """The targets with files of their own to replace (a file that more than one record holds is
    nobody's own). Empty: Get the newer one has nothing here to take the place of."""
    return [x for x in targets(it) if x["paths"]]


def say(it, recorded=False):
    """The one plain sentence about an item (a few sentences, each whole, for a set of discs)."""
    st, rom = it["status"], it.get("rom") or {}
    if st == rommlib.MATCHES:
        if it.get("renamed"):
            return _("The same file RomM has, here under another name. Nothing to do.")
        return _("The same file RomM has. Nothing to do.")
    if st == rommlib.COMPRESSED:
        fmt = rommlib.rom_format(rom)
        # the compressed file, not a playlist listing it
        main = next((p for p in it.get("paths") or () if not p.lower().endswith(".m3u")), it["path"])
        if not recorded:
            return (_("A %s named like RomM's game: compressed from it, as far as names tell. Compare can't "
                      "tell what's in it; Check games' Full check catches a damaged one.") % _v(rommlib.path_format(main)))
        if fmt == "Folder":
            return _("RomM's files, compressed here to %s to save space. The same game: nothing to do.") % \
                _v(rommlib.path_format(main))
        return _("RomM's {format}, compressed here to {target} to save space. The same game: nothing to do.").format(
            format=_v(fmt), target=_v(rommlib.path_format(main)))
    shared = _("Its files here are shared with another game, so there's nothing of its own to replace.")
    if st == rommlib.NEWER:
        n, r = len(targets(it)), len(replaceable(it))
        if n > 1 or (n == 1 and len(parts_of(it)) > 1):
            head = _n("RomM has a newer copy of {:,} of this set's discs.", "RomM has a newer copy of {:,} of this set's discs.",
                      n).format(n) if n > 1 else _("RomM has a newer copy of one of this set's discs.")
            if not r:
                tail = _("Their files here are shared with other discs, so there's nothing of their own to replace.") \
                    if n > 1 else _("Its files here are shared with other discs, so there's nothing of its own to replace.")
            elif r < n:
                tail = _n("Only %d have files of their own here: getting them replaces those discs; saves are kept.",
                          "Only %d have files of their own here: getting them replaces those discs; saves are kept.",
                          r) % r if r > 1 else \
                    _("Only one has files of its own here: getting it replaces that disc; saves are kept.")
            else:
                tail = _("Getting them replaces those discs here; saves are kept.") if n > 1 else \
                    _("Getting it replaces that disc here; saves are kept.")
            return head + " " + tail
        return (_("RomM's copy changed since this one was downloaded.") if recorded else
                _("RomM has a different copy under the same name.")) + " " + (
            _("Getting it replaces the file here; saves are kept.") if r else shared)
    get = _("Getting RomM's replaces the file here; saves are kept.")
    if st == rommlib.DIFFERS:
        main = it.get("path") or ""        # the file ES lists (a CHD before the .cue/.bin beside it)
        if main.lower().endswith(".m3u"):
            main = next((p for p in it.get("paths") or () if not p.lower().endswith(".m3u")), main)
        if main and rom and rommlib.path_format(main) != rommlib.rom_format(rom):
            # compressed from RomM's file, but not a whole one (compare's _bad_conversion): its size says nothing
            return (_("This %s isn't a whole one: it may have been cut short or damaged, so the game may not "
                      "start.") % _v(rommlib.path_format(main))) + " " + (get if replaceable(it) else shared)
        return (_("This copy isn't the size of RomM's file: it may have been cut short or changed since it "
                  "was downloaded.") if recorded else
                _("RomM has a copy under the same name at another size. It may be the older one, or this "
                  "one may be trimmed or cut.")) + " " + (get if replaceable(it) else shared)
    return _("RomM has no game by this name: it was put here another way. It still plays.")


class CompareScreen(ListScreen):
    """A platform's or collection's games on this box against RomM, filtered by state with the
    pills (Y), the selected one's two copies side by side. The comparison runs in the
    background; B while it runs stops it."""
    ROWS, ROW_H = 9, 56
    JUMP = N_("A–Z")
    BUBBLE_AT = (AREA.left + AREA.width // 4, AREA.centery)

    def __init__(self, app, title, platform=None, collection=None):
        super().__init__(app)
        self.title, self.platform, self.collection = title, platform, collection
        self.filt = "all"
        self.result = None
        self.when = None
        self.cancel = threading.Event()
        self._view = None                   # (result id, filter) -> rows, cached: 10,000 rows filter once
        self._need = None
        self._added = {}                    # path -> mtime, for the selected rows only
        self._watch = []                    # rows to compare again once downloaded (see watch_for)
        self._poll_at = 0.0          # when the downloads are looked at next (time.monotonic)
        self.sel = self.scroll = 0
        self.start()

    # -- the comparison
    def start(self):
        app = self.app
        self.cancel.set()
        self.cancel = cancel = threading.Event()
        self.result, self.load_error, self._view, self._need = None, None, None, None
        if self.platform:
            system = self.platform["_system"]
            pids = [p["id"] for p in app.platforms if p.get("_system") == system] or [self.platform["id"]]

            def run():
                return rommlib.compare_platform(app.api, app.library, system, pids, cancel)
        else:
            col = (self.collection["param"], self.collection["id"])

            def run():
                return rommlib.compare_collection(app.api, app.library, col, app.system_for, cancel)

        def done(res):
            if cancel is self.cancel and res is not None:
                self.result, self.when = res, time.time()
                self.clamp(scroll=True)

        def failed(e):
            if cancel is self.cancel:
                self.load_error = str(e) or e.__class__.__name__
                self.result = {"items": [], "counts": {}}
                app.toast(self.load_error, theme.RED)
        app.bg(run, done, failed)

    @property
    def comparing(self):
        return self.result is None

    def filters(self):
        """The pills: a collection has no "Not in RomM" (games outside it aren't listed); "Differs" shows when a game does."""
        counts = (self.result or {}).get("counts") or {}
        return [f for f in FILTERS if (f[0] != "not_in_romm" or not self.collection)
                and (f[0] != "differs" or counts.get(rommlib.DIFFERS) or self.filt == "differs")]

    def count(self, statuses):
        counts = (self.result or {}).get("counts") or {}
        if statuses is None:
            return len((self.result or {}).get("items") or [])
        return sum(counts.get(s, 0) for s in statuses)

    def listed(self):
        if not self.result:
            return []
        key = (id(self.result), self.filt)
        if not self._view or self._view[0] != key:
            want = dict((k, s) for k, _, s in FILTERS)[self.filt]
            items = self.result["items"]
            self._view = (key, items if want is None else [it for it in items if it["status"] in want])
        return self._view[1]

    def current(self):
        rows = self.listed()
        return rows[self.sel] if 0 <= self.sel < len(rows) else None

    def set_filter(self, i):
        self.filt = self.filters()[i][0]
        self.sel = self.scroll = 0

    def cycle_filter(self, step=1):
        keys = [k for k, _, _ in self.filters()]
        self.set_filter((keys.index(self.filt) + step) % len(keys))

    def jump_label(self, it):
        return letter_of(display_name(it))

    # -- input
    def crumbs(self):
        return [_("Platforms") if self.platform else _("Collections"), self.title, _("Compare with RomM")]

    def hints(self):
        if self.comparing:
            return [("B", _("Stop"))]
        it = self.current()
        own = [("A", self.verb(it))] if it and it["status"] in ACTIONABLE and replaceable(it) else []
        return self.list_hints(*own, ("X", pads.ACTIONS), ("Y", _("Filter")))

    def action(self, a):
        if a in ("back", "quit"):
            self.cancel.set()
            return super().action(a)
        if self.comparing:
            return
        if self.nav(a):
            return
        if a == "y":
            self.cycle_filter()
        elif a == "x":
            self.open_menu()
        elif a == "ok":
            it = self.current()
            if it and it["status"] in ACTIONABLE and replaceable(it):
                self.get_newer(it)
        else:
            super().action(a)

    def menu_title(self):
        return _("Compare with RomM")

    def list_actions(self):
        return [(_("Compare again"), _("Read RomM's list for %s again") % self.title, self.start)]

    def list_controls(self):
        return [(_("Show"), "", self.cycle_filter, _v(dict((k, lab) for k, lab, __ in FILTERS)[self.filt]), "choice")]

    @staticmethod
    def verb(it):
        return _("Get the newer one") if it["status"] == rommlib.NEWER else _("Get RomM's copy")

    def get_newer(self, it):
        """RomM's whole record of each game that changed (a set's other discs stay), then the usual
        download-again dialog; the files of that game here are replaced once the new one is in (a
        .chd made from RomM's old zip too; the new files are kept)."""
        app, want = self.app, replaceable(it)
        if not want:
            return

        def own(x):       # only the files of that RomM game's own record, never another game's or disc's
            return list(x["paths"])

        def group(full):  # a disc fetched again stays in its set
            return app.library.group_for(full["id"])

        def asked(ids):   # in one request; one RomM has lost since is asked for alone, to say so as ever
            had = app.api.roms_by_id(ids)
            return [had[i] if i in had else app.api.rom(i) for i in ids]

        def got(fulls):
            if app.stack[-1] is not self or app.modal is not None:
                return
            if len(fulls) == 1:
                modal = DownloadConfirm(app, fulls[0], replace=own(want[0]), group=group(fulls[0]))
            else:
                def go():
                    for full, x in zip(fulls, want):
                        app.start_download(full, own(x), group(full))
                modal = Confirm(app, display_name(it), _n("Download the %d discs RomM has newer copies of? "
                                                          "Each replaces its own disc here; saves are kept.",
                                                          "Download the %d discs RomM has newer copies of? "
                                                          "Each replaces its own disc here; saves are kept.",
                                                          len(fulls)) % len(fulls), _("Download"), go, danger=True)
            app.modal = modal
            self._watch.append(self.watch_for(it, want, modal))
        app.toast(_("Asking RomM for %s…") % display_name(it))
        app.bg(lambda: asked([x["rom"]["id"] for x in want]), got, lambda e: app.toast(str(e), theme.RED))

    WATCH_EVERY = 0.5                       # seconds between looks at the downloads
    START_WITHIN = 120                      # seconds a download has to start once its dialog is gone

    def watch_for(self, it, want, modal):
        """A row to compare again once its downloads are in. before: each game's job and that job's
        state now, to tell a download started for it from the one that was already there."""
        d = self.app.downloader
        before = {}
        for x in want:
            j = d.job_for(x["rom"]["id"])
            before[x["rom"]["id"]] = (j, j.state if j else None)
        return {"item": it, "before": before, "modal": modal, "closed": None, "started": set()}

    @staticmethod
    def _ours(j, was):
        """A job is the one this row's download made: active, or finished since the dialog."""
        if j is None:
            return False
        return j.active or (j.state == rommlib.Job.DONE and (j is not was[0] or was[1] != rommlib.Job.DONE))

    def poll_downloads(self):
        """Compare a row again once the downloads "Get the newer one" started are done (or gone from
        the list after they started). A watch ends when a download fails or is stopped, or when none
        was seen to start within START_WITHIN seconds of the dialogs closing (the row is compared
        again once then). Looks every WATCH_EVERY seconds."""
        now = time.monotonic()
        if not self._watch or now < self._poll_at:
            return
        self._poll_at = now + self.WATCH_EVERY
        app, d, J = self.app, self.app.downloader, rommlib.Job
        for w in list(self._watch):
            if app.modal is not None:
                continue                                       # still asking (or another dialog is up)
            w["closed"] = w["closed"] or now
            states = {}
            for rid, was in w["before"].items():
                j = d.job_for(rid)
                if self._ours(j, was):
                    w["started"].add(rid)
                    states[rid] = j.state
                elif rid in w["started"]:
                    states[rid] = None                         # started, then removed from the list
                else:
                    states[rid] = "idle"
                if rid in w["started"] and j is not None and j.state in (J.FAILED, J.CANCELLED, J.PAUSED):
                    states[rid] = j.state
            if any(st in (J.FAILED, J.CANCELLED, J.PAUSED) for st in states.values()):
                self._watch.remove(w)
            elif len(w["started"]) == len(w["before"]) and all(st in (None, J.DONE) for st in states.values()) or \
                    (len(w["started"]) < len(w["before"]) and now - w["closed"] > self.START_WITHIN):
                self._watch.remove(w)           # done, or never seen to start (a finished job may be cleared unseen)
                it = w["item"]
                app.bg(lambda it=it: rommlib.recheck(it, app.library, system_of(it)),
                       lambda fresh, it=it: self.replace_item(it, fresh), lambda e: None)

    def replace_item(self, old, fresh):
        items = (self.result or {}).get("items") or []
        if fresh is None or not any(x is old for x in items):
            return
        items[:] = [fresh if x is old else x for x in items]
        counts = self.result["counts"]
        counts[old["status"]] = counts.get(old["status"], 1) - 1
        counts[fresh["status"]] = counts.get(fresh["status"], 0) + 1
        self._added.pop(old["path"], None)
        self._view = None
        self.clamp()

    # -- drawing
    def added(self, it):
        p = it["path"]
        if p not in self._added:
            if len(self._added) > 200:
                self._added.clear()
            try:
                self._added[p] = os.path.getmtime(p)
            except OSError:
                self._added[p] = None
        return self._added[p]

    def recorded(self, it):
        """The app downloaded this one (its install record), for what the panel says."""
        rom = it.get("rom")
        if not rom or it["status"] not in (rommlib.NEWER, rommlib.DIFFERS):
            return False
        if "_rec" not in it:
            it["_rec"] = str(rom.get("id")) in self.app.library.snapshot()
        return it["_rec"]

    def sub(self, it):
        size = human_size(it["size"]) if it.get("size") is not None else ""
        return " · ".join(x for x in ("roms/" + system_of(it), _v(rommlib.path_format(it["path"])).lower()
                                      if it.get("size") is not None else _("folder"), size) if x)

    def queued(self, it):
        for rid in it.get("rom_ids") or ():
            j = self.app.downloader.job_for(rid)
            if j and j.active:
                return _("downloading")
        return None

    def draw_pills(self, c):
        """The filters as a tab row (Y steps along them; a tap picks one), each with its count
        once the comparison is in."""
        fl = self.filters()
        tabs = [(k, _v(lab), "" if self.comparing else "{:,}".format(self.count(st))) for k, lab, st in fl]
        keys = [k for k, __, ___ in fl]
        x1 = split()[0].right
        small = self.f.small                   # (tab_row's smallest step): a window round the active one when
        a = keys.index(self.filt)              # even that's too wide (larger text, a long language)
        lo, hi = 0, len(tabs)
        while hi - lo > 1 and sum(measure(small, lab) + (8 + measure(small, n) if n else 0)
                                  for __, lab, n in tabs[lo:hi]) + 14 * (hi - lo - 1) > x1 - CONTENT.left:
            if hi - 1 - a >= a - lo:
                hi -= 1
            else:
                lo += 1
        tabs = tabs[lo:hi]
        tab_row(c, self.f, CONTENT.top + 2, tabs, self.filt, glyphs=False, app=self.app, x1=x1,
                on_tap=None if self.comparing else lambda k: self.set_filter(keys.index(k)))

    def draw(self, c):
        f = self.f
        if self.comparing:
            message(c, f, _("Comparing with RomM…"), meta=_("Reading RomM's list for %s") % self.title,
                    body=_("Each game here is checked against RomM's copy: the same file, the same game compressed "
                           "here, a newer copy in RomM, or a game RomM doesn't have. {B} stops."))
            return
        self.poll_downloads()
        if self.load_error:
            message(c, f, _v(self.LOAD_ERROR_HEAD), color=theme.RED, body=_(
                "%s. Go back and open it again to try once more.") % self.load_error.rstrip("."))
            return
        rows = self.listed()
        if not self.result["items"]:
            message(c, f, _("None of these games are on this box") if self.collection else
                    _("No %s games on this box") % self.title,
                    body=_("Download a few and compare again from the {X} menu."))
            return
        self.draw_pills(c)
        lst, pan = split()
        if not rows:
            text(c, f.body, _v(NONE_HERE[self.filt]), (lst.left, TOP + 12), theme.DIM, maxw=lst.width)
        every = self.filt == "all"                   # on a filter's tab its rows all say the same: no words
        norm = self.norm() if every else None        # on All, the words go to what differs from most rows
        for i, r, on in self.row_rects(TOP, x=lst.left, w=lst.width, gap=ROW_GAP):
            it = rows[i]
            col = state_color(it["status"])
            ok = it["status"] in (rommlib.MATCHES, rommlib.COMPRESSED)

            def mark(ctr, col=col, ok=ok, st=it["status"]):
                if ok:
                    installed_mark(c, ctr, 8)
                elif st == rommlib.DIFFERS:
                    need_mark(c, ctr, theme.AMBER)
                else:
                    circle(c, col, ctr, 7, 2)
                return True
            busy = self.queued(it)
            said = row_label(it) if every and it["status"] != norm else ""
            list_row(c, f, r, on, display_name(it), self.sub(it), said, col, mark=mark,
                     slot="cmp", tag=busy)
        self.draw_scrollbar(c, lst.right + 10, TOP)
        n = len(self.result["items"])
        text(c, f.small, _n("{n:,} game here · compared with RomM {when}", "{n:,} games here · compared with RomM {when}",
                            n).format(n=n, when=time_ago(self.when, minutes=True) or _("just now")),
             (lst.left, TOP + self.ROWS * self.ROW_H + 4), theme.DIM, maxw=lst.width)
        self.draw_bubble(c)
        it = self.current()
        if it is None:
            return
        self.draw_panel(c, pan, it)

    def norm(self):
        """The status most games here share when it's most of them (their rows show only the mark),
        else None. Counted once per result."""
        items = self.result["items"]
        got = self.__dict__.get("_norm")
        if got is None or got[0] is not items:
            n = {}
            for it in items:
                n[it["status"]] = n.get(it["status"], 0) + 1
            top = max(n, key=n.get) if n else None
            got = (items, top if top is not None and n[top] * 2 > len(items) else None)
            self._norm = got
        return got[1]

    def draw_panel(self, c, pan, it):
        app, rom = self.app, it.get("rom")
        p = Side(c, self.f, pan, app, key=it["path"], slot="cmp-panel")
        if it["status"] in ACTIONABLE and not replaceable(it):
            p.foot(_("Its files are shared"), theme.DIM)
        p.art(rom, name=display_name(it))
        p.title(display_name(it), lines=3, small=True)
        p.status(it["label"], state_color(it["status"]))
        p.under_art()
        here = _v(rommlib.path_format(it["path"])) + (" · " + human_size(it["size"]) if it.get("size") is not None else "")
        added = time_ago(self.added(it)) or _("not known")
        if rom:
            pairs = [(_("Here"), here),
                     (_("In RomM"), "%s · %s" % (_v(rommlib.rom_format(rom)), human_size(rom.get("fs_size_bytes")))),
                     # a copy under another name: which file it is, beside RomM's name for it
                     (_("File") if it.get("renamed") else _("Folder"),
                      os.path.basename(it["path"]) if it.get("renamed") else "roms/" + system_of(it)),
                     (_("RomM's file"), rom.get("fs_name") or _("not known")),
                     (_("Added here"), added),
                     (_("Updated in RomM"), time_ago(rommlib.utc_seconds(rom.get("updated_at"))) or _("not known"))]
        else:
            pairs = [(_("Here"), here), (_("Folder"), "roms/" + system_of(it)), (_("Added here"), added)]
        p.facts(pairs, cols=2, lines=4, strong=(_("Here"), _("In RomM")))
        p.lead(say(it, self.recorded(it)))


def compare_entry(app, title, platform=None, collection=None):
    """The "Compare with RomM" row of a platform's or collection's Actions menu."""
    return (_("Compare with RomM"), _("Which games here match RomM's, which RomM has newer"),
            lambda: app.push(CompareScreen(app, title, platform=platform, collection=collection)))
