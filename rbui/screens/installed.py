"""Games from RomM on this box, and the conversion queue."""
import os
import time

import rommlib
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v, N_
from rbui import pads, theme
from rbui.theme import H, T
from rbui.screens.base import follow, letter_of, ListScreen
from rbui.screens.game import GameScreen
from rbui.screens.game import layout_facts
from rbui.screens.games import GameListScreen
from rbui.screens.versions import also, also_line
from rbui.screens.box_data import (RESULT_LABELS, conversion_status, focus_wanted, installed_games,
                                   work_begin, work_end, work_step,
                                   reason, result_line, room_note)
from rbui.modals import ActionMenu, again_row, Confirm, danger_row, manage_plan, ManageMenu, playlists_note, what_goes
from rbui.widgets import toolpage
from rbui.widgets.toolpage import message, row as list_row, ROW_GAP, ROWS_TOP, Side, split
from rbui.widgets.hero import day, rom_year
from rbui.widgets.spotlight import game_mark, M, state_line
from rbui.draw import literal, rom_title


def ask_delete_installed(app, items, then, lead="", shown=3, still=None, going=None, body=None, remove=None):
    """Asks, then deletes several games the app downloaded (installed_games' rows), their saves kept; or, with
    body (all the question says) and remove(row) -> bytes freed, any others.
    then(True) once it ran (whatever couldn't go is said), then(False) when it couldn't. lead: a
    sentence before the question's own; shown: how many games it names. still(items): once it's answered,
    those of them that may still go (raising: none does); going(row): just before one goes. Both in the
    background."""
    lib = app.library
    size = sum(i["size"] for i in items)

    def run():
        freed, gone, why, todo = 0, 0, [], items
        try:
            todo = still(items) if still else items
            for n, it in enumerate(todo, 1):  # one that can't go (being compressed, a busy file) doesn't stop the rest
                if not work_step(app, n):    # the app is closing: stop between two
                    break
                try:
                    if going:
                        going(it)
                    if remove:
                        freed += remove(it)
                    elif it.get("group"):
                        freed += lib.uninstall_group(it["group"], it["system"])[1]
                    else:
                        freed += lib.uninstall({"id": it["id"], "name": it["name"]}, it["system"])[1]
                    gone += 1
                except (rommlib.RommError, OSError) as e:
                    freed += getattr(e, "freed", 0) or 0
                    went, note = delete_outcome(it["name"], e)
                    gone += went
                    why.append(note)
        finally:
            work_end(app)                    # the top bar and Activity stop saying it, however it ended
        return freed, gone, why, todo

    def done(res):
        freed, gone, why, todo = res
        if why:
            app.toast(deleted_some(gone, len(todo), freed, why), theme.AMBER)
        elif todo:
            app.toast(_n("Deleted %(n)s game — %(size)s freed. Saves are kept.", "Deleted %(n)s games — %(size)s freed. Saves are kept.",
                         len(todo)) % {"n": "{:,}".format(len(todo)), "size": human_size(freed)}, theme.GREEN)
        app.space_freed()
        then(True)

    def failed(e):
        app.toast(str(e), theme.RED)
        then(False)
    app.modal = Confirm(app, _n("Delete %s game?", "Delete %s games?", len(items)) % "{:,}".format(len(items)),
                        body or lead + _("Deletes %(names)s from this box (%(size)s). Saves and states are kept; download them "
                                 "again any time.") % {"names": what_goes([it.get("name") for it in items], shown),
                                                       "size": human_size(size)}, _("Delete %s") % "{:,}".format(len(items)),
                        lambda: work_begin(app, "Deleting", len(items)) and app.bg(run, done, failed), danger=True)


class InstalledScreen(ListScreen):
    """Games RomM-o-Cera installed, biggest first (Y: by name or newest),
    with RomM's cover and details beside them. A: the game's menu, as in a
    game list (delete, download again, more like this); X: delete several."""
    ROWS, ROW_H = 9, 56
    SORTS = (("size", N_("Biggest first")), ("name", N_("Name")), ("new", N_("Newest first")))    # (_v() where shown)
    PICKS, PICK_WHAT = True, "games"
    JUMP, JUMP_OFF = N_("A–Z"), N_("A–Z jump works when sorted by name ({Y})")
    BUBBLE_AT = (M + toolpage.LIST_W // 2, H // 2)
    sort = "size"
    summed = (None, 0)
    _more_like = GameListScreen._more_like

    AGAIN = 3.0                 # seconds between two readings while downloads keep landing

    def __init__(self, app, items=None):
        """items: the rows as On this box read them, shown till they're read again."""
        super().__init__(app)
        self.items = list(items) if items is not None else None
        self.sel = self.scroll = 0
        self.stamp, self.read_at = None, 0.0        # the app's records when the rows were read
        self.resort()
        self.load()

    def games_here(self):
        """The rows (blocking: off the UI thread)."""
        return installed_games(self.app.library)

    def load(self):
        self.load_error, self.stamp, self.read_at = None, None, time.monotonic()
        self.app.bg(self.games_here, self._loaded, self.load_failed("items"))

    def total(self):
        """What the rows take together, added up once for each list (it can hold thousands: not every frame)."""
        if self.summed[0] is not self.items:
            self.summed = self.items, sum(i["size"] for i in self.items)
        return self.summed[1]

    def follow(self):
        """A download landed or a game went while the list is up: its rows are read again."""
        now = self.app.records_stamp()
        if self.stamp is None:
            self.stamp = now
        elif now != self.stamp and time.monotonic() - self.read_at >= self.AGAIN and not self.planning:
            self.load()

    def _loaded(self, items):
        was, self.items = self.items or [], items
        self.resort()
        self.sel = follow(was, items, self.sel, self.pick_key)
        self.clamp(scroll=True)
        focus_wanted(self)

    def resort(self):
        if self.items is None:
            return
        if self.sort == "name":
            self.items.sort(key=lambda i: (i.get("name") or "").lower())
        elif self.sort == "new":
            self.items.sort(key=lambda i: i.get("when") or "", reverse=True)
        else:
            self.items.sort(key=lambda i: -(i.get("size") or 0))

    def cycle_sort(self, step=1):
        keys = [k for k, _lab in self.SORTS]
        self.sort = keys[(keys.index(self.sort) + step) % len(keys)]
        self.resort()
        self.clamp()

    def enter(self):
        self.load()

    def crumbs(self):
        return self.trail(_("Games from RomM"))

    def hints(self):
        if not self.items:
            return [("B", _("Back"))]
        return self.list_hints(("A", _c("verb", "Open")), ("X", pads.ACTIONS), ("Y", _v(dict(self.SORTS)[self.sort])))

    def pick_key(self, it):
        return it["id"]

    def jump_label(self, it):
        return letter_of(it.get("name")) if self.sort == "name" else None

    def rom_status(self, rom):
        return self.app.rom_status(rom)

    def panel_verb(self, rom):
        self.menu(self.items[self.sel])

    def page_rom(self, i):
        """Row i's RomM record for the game page's previous/next (None while it's asked for)."""
        d = self.record(self.items[i])
        return d if d and d.get("id") is not None and self.app.system_for(d) else None

    def record(self, it):
        """RomM's record of a row's game: a dict, {} when RomM hasn't got it
        (or can't be reached), None while it's being asked."""
        d = self.app.detail({"id": it["id"]})
        return d if isinstance(d, dict) else None

    def list_controls(self):
        return [(_("Sort"), "", self.cycle_sort, _v(dict(self.SORTS)[self.sort]), "choice")]

    def pick_entries(self, items):
        size = sum(i["size"] for i in items)
        return [danger_row(_n("Delete %s picked", "Delete %s picked", len(items)) % "{:,}".format(len(items)),
                 _("Frees %s, after you confirm") % human_size(size), lambda: self.ask_delete_many(items))]

    def unpick(self):
        self.picks.clear()
        self.picking = False

    def deleted(self, ok):
        if ok:
            self.unpick()
        self.load()

    def ask_delete_many(self, items):
        ask_delete_installed(self.app, items, self.deleted)

    def ask_delete(self, it):
        app = self.app
        rom = {"id": it["id"], "name": it["name"]}
        if it.get("group"):
            app.modal = Confirm(app, _("Delete %s?") % it["name"],
                                _("Removes every disc and the playlist from roms/%(folder)s (%(size)s). Saves and "
                                  "states are kept.") % {"folder": it["system"], "size": human_size(it["size"])}, _("Delete"),
                                lambda: app.uninstall_group(it["group"], it["system"], it["name"], self.load),
                                danger=True)
            return

        def work():                              # the playlists naming it: a walk of roms/<system>, not on the UI thread
            return playlists_note(it["system"], app.library.paths_for(rom, it["system"]))

        def ask(note):
            # (its art, video and manual stay, as with every delete: they're never named here)
            app.modal = Confirm(app, _("Delete %s?") % it["name"],
                                _("Removes it from roms/%(folder)s (%(size)s). Saves and states are kept.")
                                % {"folder": it["system"], "size": human_size(it["size"])} + note, _("Delete"),
                                lambda: app.uninstall(rom, it["system"], self.load), danger=True)
        self.plan(work, ask, key=lambda: self.sel)

    def menu(self, it):
        """The game's menu from a game list, plus More like this; delete only
        while RomM's record isn't here."""
        app = self.app
        d = self.record(it)
        if d and d.get("id") is not None and app.system_for(d):
            def show(plan):
                m = ManageMenu(app, d, then=self.load, plan=plan)
                m.entries.insert(1, (_("More like this"), _("Games RomM says are like it"), lambda: self._more_like(d)))
                app.modal = m
            self.plan(lambda: manage_plan(app, d), show, key=lambda: self.sel)   # (its files: not on the UI thread)
            return
        why = _("Looking it up in RomM…") if d is None else _("RomM doesn't have it, or can't be reached")
        app.modal = ActionMenu(app, it["name"], [
            (_("More like this"), why, None),
            danger_row(_("Delete from this box"), _("Frees %s") % human_size(it["size"]), lambda: self.ask_delete(it)),
            again_row(_("Download again"), why, None)])

    def action(self, a):
        if not self.items or self.planning:      # (working out a confirm: Back leaves, and drops it)
            return super().action(a)
        if self.nav(a) or self.pick_action(a):
            return
        if a == "ok":
            self.open_row(self.items[self.sel])
        elif a == "y":
            self.cycle_sort()
        else:
            super().action(a)

    def open_row(self, it):
        """A: the game's page, once RomM's record is here; its menu till then."""
        d = self.record(it)
        if d and d.get("id") is not None and self.app.system_for(d):
            self.app.push(GameScreen(self.app, d, source=self, then=self.load))
        else:
            self.menu(it)

    def none_here(self):
        """(the line with the free space, what it means) when the list is empty."""
        return _("No games from RomM here. %s free."), _("Nothing installed by RomM-o-Cera yet. The games it didn't download are "
                                                         "in Games from elsewhere.")

    def no_record(self, d):
        return _("Looking it up in RomM…") if d is None else \
            _("RomM doesn't have this game any more, or can't be reached: only Delete works.")

    def draw(self, c):
        if self.items is None:
            message(c, self.f, _("Measuring…"))
            return
        if self.load_error:
            message(c, self.f, _v(self.LOAD_ERROR_HEAD), color=theme.RED, body=_(
                "%s. Go back and open it again to try once more.") % self.load_error.rstrip("."))
            return
        self.follow()
        free = self.app.disk_free()
        free = "?" if free is None else human_size(free)
        if not self.items:
            head, body = self.none_here()
            message(c, self.f, head % free, body=body)
            return
        lst, side = split()
        k = len(self.items)
        head = _n("%(n)s game · %(size)s · %(free)s free", "%(n)s games · %(size)s · %(free)s free", k) % {
            "n": "{:,}".format(k), "size": human_size(self.total()), "free": free}
        n = self.pick_count()
        if n:
            head += " · " + _n("%s picked", "%s picked", n) % "{:,}".format(n)
        said = self.planning_note()
        toolpage.head(c, self.f, lst, head, said or _v(dict(self.SORTS)[self.sort]), note_color=theme.AMBER if said else None)
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width, gap=ROW_GAP):
            it = self.items[i]
            sub = (self.app.system_name(it["system"]) if it["system"] else "?") + (
                " · " + _("added %s") % day(it["when"]) if it.get("when") else "")
            list_row(c, self.f, r, on, it["name"], sub, human_size(it["size"]),
                     mark=lambda ctr, it=it: self.draw_pick(c, it, ctr), slot="installed")
        if len(self.items) > self.ROWS:
            self.draw_scrollbar(c, lst.right + 10, ROWS_TOP)
        it = self.items[self.sel]
        d = self.record(it)
        if d and d.get("id") is not None:
            self.draw_record(c, side, d, it)
        else:
            self.draw_local(c, side, it, self.no_record(d))

    def standing(self, rom, it, st):
        """(mark, words, progress) of the column's state line."""
        return game_mark(self.app, rom, st)

    def about(self, p, rom, it):
        """A line or two on the box's copy, under the state line."""
        system, st = self.app.system_for(rom), self.app.rom_status(rom)[0]
        if system and st not in ("installed", "active"):
            var = self.variants(rom, system)
            if var:
                p.line(_("Already here: {name} +{n} more").format(name=var[0], n=len(var) - 1) if len(var) > 1
                       else _("Already here: %s") % var[0], theme.AMBER)

    def size_of(self, rom, it):
        """(its size, its format) in words."""
        size, lay = human_size(self.app.rom_bytes(rom)), self.app.layout(rom)
        return layout_facts(size, lay) if lay else (size, "")

    def draw_record(self, c, side, rom, it):
        """RomM's record of the focused game in the side column, as the other tool screens' column:
        its cover with the name and platform beside it, where it stands, its facts, then the summary.
        A tap on the column opens the game's menu, as A does."""
        app, f = self.app, self.f
        app.hit(side, lambda: self.panel_verb(rom))
        p = Side(c, f, side, app=app, key=rom["id"], slot="installed-record")
        md = rom.get("metadatum") or {}
        plat = app.platform_by_id.get(rom.get("platform_id"))
        p.art(rom)
        p.title(rom_title(rom), small=True, lines=3)
        p.line(", ".join(x for x in ((plat.get("display_name") or plat["name"]) if plat else
                                     (rom.get("platform_display_name") or ""), rom_year(rom)) if x), theme.DIM, f.body,
               h=30)
        p.under_art()
        st, j = app.rom_status(rom)
        mark, words, frac = self.standing(rom, it, (st, j))
        p.space(state_line(c, f, p.x, p.y, mark, words, frac, width=p.w).height + 14)
        if st == "failed" and j is not None:
            p.line(j.message, theme.RED)
        self.about(p, rom, it)
        line = also_line(f.small, *also(app, rom), p.w)
        if line:
            p.line(line, theme.DIM)
        size, fmt = self.size_of(rom, it)
        ra = rommlib.ra_summary(rom)
        for label, value in ((_("Genre"), ", ".join((md.get("genres") or [])[:2])), (_("Players"), md.get("player_count") or ""),
                             (_("Size"), size), (_("Format"), fmt),
                             (_("Achievements"), (_("%(n)d · %(points)d points") % dict(zip(("n", "points"), ra)))
                              if ra and ra[0] else ""),
                             (_("Manual"), _("Included") if rommlib.manual_path(rom) else "")):   # i18n: the game's manual comes with it
            if value:
                p.pair(label, str(value))
        if rom.get("summary") and p.room() > T(60):
            p.space(10)
            p.lead(literal(rom["summary"]))

    def variants(self, rom, system):
        """Other versions of this game on the box."""
        lib = self.app.library
        return self.app.look(("variants", system, rom["id"]), lambda: lib.variants(rom, system), (id(lib), lib.changes),
                             lambda: lib.variants_known(rom, system))

    def draw_local(self, c, side, it, note):
        """The side column from what's on the box, while RomM's record isn't here."""
        p = Side(c, self.f, side, app=self.app, key=it["id"], slot="local")
        p.title(it["name"], small=True)
        p.pair(_("System"), self.app.system_name(it["system"]) if it["system"] else "?")
        p.pair(_("Size"), human_size(it["size"]))
        p.pair(_("Added"), day(it.get("when", "")))
        p.space(10)
        p.lead(note, lines=3)


def deleted_some(gone, total, freed, why):
    """The toast after deleting several games when some didn't go (or went only partly):
    how many of how many, what that freed, the first reason, and how many more there are."""
    said = _n("Deleted %(done)s of %(total)s game — %(size)s freed. %(why)s", "Deleted %(done)s of %(total)s games — %(size)s freed. %(why)s", total) % {
        "done": "{:,}".format(gone), "total": "{:,}".format(total), "size": human_size(freed), "why": why[0]}
    if len(why) > 1:
        said += " " + _n("(and %s more)", "(and %s more)", len(why) - 1) % "{:,}".format(len(why) - 1)
    return said


def delete_outcome(name, e):
    """(went, note) for a game whose delete raised e: went when its files are
    gone and only installed.json couldn't be updated; note says what happened,
    once with the game's name."""
    if isinstance(e, rommlib.LibraryUnreadable) and e.paths and not e.failed:
        return True, _("%s: deleted, but installed.json can't be updated now") % name
    if isinstance(e, rommlib.DeleteIncomplete) and e.paths and not e.failed:
        return True, str(e)                      # every file went; only a record or the game list lags
    if isinstance(e, (rommlib.LibraryUnreadable, rommlib.DeleteIncomplete)) and e.paths:
        return False, str(e)                     # "Couldn't delete all of <name>: …"
    if isinstance(e, OSError):
        return False, "%s: %s" % (name, e.strerror or e.__class__.__name__)
    return False, "%s: %s" % (name, e)


def _lastplayed_label(lp):
    return _("played %s") % day(lp) if lp and day(lp) else _("never played")


class ConversionsScreen(ListScreen):
    """Background CHD / RVZ conversions: the one running (progress, time
    left), the queue, and recent results (retry a failed one). The worker
    (rb_chd.py) publishes chd-current.json and chd-results.jsonl."""
    ROWS, ROW_H = 9, 56                 # as many as fit; L/R pages by as many
    MODES = rommlib.CONVERT_LABELS

    def __init__(self, app):
        super().__init__(app)
        self.sel = self.scroll = 0
        self.rows, self.at = [], 0
        self.refresh()

    def refresh(self):
        rows, name_now = self.app.convs.now().rows, self.app.convs.name_now
        if rows is not self.rows:
            # (a task that's done has a row of its own under the queue: the focus doesn't go there with it)
            self.sel = follow(self.rows, rows, self.sel, lambda r: (r["kind"] in ("queued", "running"), name_now(r["name"]), r.get("time")))
            self.rows = rows
            self.clamp()
        self.at = time.time()

    def changed(self, _done=None):
        """Something in the queue was changed here: read again."""
        self.app.convs.again()
        self.refresh()

    def listed(self):
        return self.rows

    def crumbs(self):
        return self.trail(_("Conversions"))

    def hints(self):
        h = [("A", _("Manage"))] if self.rows else []
        if any(r["kind"] in ("queued", "running") for r in self.rows):
            h.append(("X", _("Start now")))
        if any(r["kind"] not in ("queued", "running") for r in self.rows):
            h.append(("Y", _("Clear finished")))
        return self.list_hints(*h)

    def action(self, a):
        app = self.app
        n = len(self.rows)
        if self.nav(a):
            return
        if a == "ok" and n:
            self.menu(self.rows[self.sel])
        elif a == "x":
            app.spawn_helper("rb_chd.py")
            app.toast(_("Conversions start now if nothing is playing and there's room"))
        elif a == "y":
            app.aside(lambda: os.remove(rommlib.chd_results_path()), self.changed, self.changed)
        else:
            super().action(a)

    def menu(self, r):
        app = self.app
        e = []
        if r["kind"] == "queued":
            def done(ok, said=None):
                if not ok:
                    app.toast(_("It's converting now, or done already"), theme.AMBER)
                elif said:
                    app.toast(said)
                self.changed()

            def first():
                app.convs.first(r["name"], done)
                self.refresh()

            def drop():
                app.convs.drop(r["name"], lambda ok: done(ok, _("Removed from the queue — the original stays as it is")))
                self.refresh()
            e += [(_("Convert next"), "", first), (_("Remove from the queue"), _("The original is kept as it is"), drop)]
        elif r["kind"] == "running":
            e.append((_("Converting now"), _("It pauses by itself while a game runs"), None))
        elif r["kind"] in ("failed", "waiting", "stopped") and r.get("task"):
            def retry():
                def queued(_task):
                    app.spawn_helper("rb_chd.py")
                    app.toast_as("queued", _("Queued again: %s") % r["title"], theme.GREEN)
                    self.changed()
                name = "%d-retry.json" % int(time.time() * 1000)
                app.aside(lambda: rommlib.publish_queue_task(r["task"], name), queued,
                          lambda e: app.toast(_("Couldn't save that: %s") % e, theme.RED))
            e.append((_("Try again"), r.get("message") or "", retry))
        else:
            e.append((r["title"], r.get("message") or "", None))
        app.modal = ActionMenu(app, r["title"], e)

    def draw(self, c):
        if self.app.live or time.time() - self.at > 1.0:
            self.refresh()
        if not self.app.convs.known:
            return
        if not self.rows:
            message(c, self.f, _("Nothing to convert"),
                    body=_("Disc games are compressed here in the background after they download."))
            return
        nq = sum(1 for r in self.rows if r["kind"] == "queued")
        run = any(r["kind"] == "running" for r in self.rows)
        lst, pan = split()
        toolpage.head(c, self.f, lst, (_n("Converting, %d waiting", "Converting, %d waiting", nq) % nq if nq else
                                   _("Converting")) if run else
                  _n("%d waiting", "%d waiting", nq) % nq if nq else _("Queue empty"),
                  _("runs while nothing is playing") if nq or run else "")
        for i, box, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width, gap=ROW_GAP):
            r = self.rows[i]
            st, col, sub, frac = self.state(r)
            run = r["kind"] == "running"           # (its progress: words and a bar in the state column)
            list_row(c, self.f, box, on, self.title(r), sub, "%d%%" % (frac * 100) if run else
                     "" if r["kind"] == "queued" and not r.get("wait") and not r.get("tool") else st,
                     theme.DIM if run else col, slot="conv", aside=(frac, theme.BLUE) if run else None)
        r = self.rows[self.sel]
        st, col, sub, frac = self.state(r)
        p = Side(c, self.f, pan, app=self.app, key=self.sel, slot="conv-panel")
        p.title(self.title(r), st, col)
        if r["kind"] == "running":
            p.bar(frac, theme.BLUE)
            p.space(4)
        p.fact(_("Becomes"), self.mode(r))
        if r.get("size"):
            p.fact(_("Size now"), human_size(r["size"]))
        if r.get("time"):
            p.fact(_c("when it ended", "Finished"), day(r["time"], clock=True))     # i18n: when the conversion ended
        if r.get("wait") == "space":
            p.prose(room_note(r), lines=4)
        elif r["kind"] in ("queued", "running"):
            p.prose(_v(self.NEXT.get(r["kind"])) if not r.get("tool") else
                    _("It starts once %s is installed (Settings).") % r["tool"], lines=3)
        elif r["kind"] == "ok":
            mode = self.mode(r) or _("a smaller file")
            if r.get("sizes"):
                said = _("Compressed to %(format)s (%(before)s, now %(after)s). The original went once the copy checked out.") % dict(
                    zip(("format", "before", "after"), (mode,) + tuple(human_size(n) for n in r["sizes"])))
            else:
                said = _("Compressed to %s. The original went once the copy checked out.") % mode
            p.prose(said, lines=3)
        elif r.get("message"):
            p.prose(reason(r["message"]), label=_("What happened"), color=col)

    NEXT = {"queued": N_("It starts when nothing is playing and there's room. The original stays until the copy "
                         "checks out."),
            "running": N_("It pauses by itself while a game runs. The original goes only after the copy checks "
                          "out.")}                                   # (_v() where shown)
    COLOURS = {"running": "BLUE", "queued": "DIM", "ok": "GREEN", "failed": "RED", "skipped": "AMBER",
               "waiting": "AMBER", "stopped": "AMBER"}

    def mode(self, r):
        return _v(self.MODES.get((r.get("task") or {}).get("mode") or r.get("mode"), ""))     # (English: a key)

    @staticmethod
    def title(r):
        return _n("%(game)s (%(n)d disc)", "%(game)s (%(n)d discs)", r["discs"]) % {"game": r["title"], "n": r["discs"]} if r["discs"] > 1 else r["title"]

    def state(self, r):
        """(status, its colour, the grey line, progress 0-1) of a row."""
        k, mode = r["kind"], self.mode(r)
        col = getattr(theme, self.COLOURS.get(k, "DIM"))
        if k == "running":
            st, frac = conversion_status(r)
            return st, col, "%s · %s" % (mode, human_size(r["size"])), frac
        if k == "queued" and r.get("wait") == "space":
            return _("Waiting for space"), theme.AMBER, "%s · %s" % (mode, human_size(r["size"])), 0
        if k == "queued":
            return (_("Waiting for %s") % r["tool"] if r.get("tool") else _("Queued")), col, \
                "%s · %s" % (mode, human_size(r["size"])), 0
        st = _v(RESULT_LABELS.get(k, k))
        return st, col, result_line(r, mode), 0
