"""Your RomM lists: Backlog (the games you marked Backlogged in RomM), Now playing and one per
RomM status (Finished, Retired...), each in RomM's order, and what downloading all of it would
fetch: what fits in the space left now and what waits for room. Your status is the chooser of
the status lists."""
import time

import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v
from rbui import theme
from rbui.draw import rom_name, rom_title
from rbui.screens.base import ListScreen
from rbui.screens.gamebrowse import BOX_FILTERS, GameBrowse
from rbui.screens.games import GameListScreen, SearchScreen
from rbui.screens.space import FreeUpScreen
from rbui.modals import ActionMenu
from rbui.widgets import gamesort
from rbui.widgets.gamegrid import short_platform
from rbui.widgets.hero import meta_line, press_verb


def backlog_plan(app, roms, fit):
    """backlog_fit's answer made into what the screen shows: {"fit": ids, "wait": ids, "todo":
    [roms] in RomM's order, "fit_bytes", "wait_bytes", "free", "here": games on the box,
    "platforms": [(name, games, bytes)] biggest first}."""
    fit_ids = {r["id"] for r, _ in fit["fit"]}
    wait_ids = {r["id"] for r, _ in fit["wait"]}
    todo = [r for r in roms if r["id"] in fit_ids or r["id"] in wait_ids]
    size = lambda r: r.get("fs_size_bytes") or 0          # noqa: E731
    test = app.here_now()

    def on_box(r):                                         # (as rom_status says it, many at once)
        system, j = app.system_for(r), app.downloader.job_for(r["id"])
        return bool(system) and not (j and j.active) and test(r, system)
    per = {}
    for r in todo:
        pl = app.platform_by_id.get(r.get("platform_id")) or {}
        k = pl.get("display_name") or pl.get("name") or "?"
        n, b = per.get(k, (0, 0))
        per[k] = (n + 1, b + size(r))
    return {"fit": fit_ids, "wait": wait_ids, "todo": todo, "free": fit["free"],
            "fit_bytes": sum(size(r) for r in todo if r["id"] in fit_ids),
            "wait_bytes": sum(size(r) for r in todo if r["id"] in wait_ids),
            "here": sum(1 for r in roms if on_box(r)),
            "platforms": sorted(((k, n, b) for k, (n, b) in per.items()), key=lambda x: (-x[2], x[0]))}


def status_chooser(app):
    """Your status: RomM's statuses (Finished, Retired...) to pick a list from."""
    entries = []
    for name in rommlib.STATUS_LISTS:
        label = _v(rommlib.LIST_LABELS[name])
        entries.append((label, _("The games you marked %s in RomM") % _v(rommlib.LIST_MARKS[name]),
                        lambda name=name: app.push(MyListScreen(app, name))))
    app.modal = ActionMenu(app, _("Your status"), entries)


class MyListScreen(GameBrowse, ListScreen):
    """One of your RomM lists (rommlib.USER_LISTS: "backlog", "playing", "finished"...) in the
    Spotlight language (rbui/screens/gamebrowse.py): the focused game in the hero, All / On this box
    / Not here (LB/RB), how much of it is here, Search (Y: in this list), Covers or List. A plays a
    game that's here and opens one that isn't; X: its Actions, downloading the whole list there
    (what fits first, the rest waits for room: a game that waits says so in its row), Free up
    space, reload."""
    PAGE = 100
    # every game on the list, each kept to what a download and these rows need (a whole
    # record is ~14 KB: 5,000 of them would be 70 MB; this, about 4 KB each)
    KEEP = rommlib.BULK_FIELDS + gamesort.KEEP

    def __init__(self, app, name):
        super().__init__(app)
        self.name = name
        self.gen = 0
        self.box_filter = "all"
        field, desc = rommlib.USER_LISTS[name][1:]
        self.order = self.own_order = gamesort.Order({"last_played": "played"}.get(field, field), desc == "desc")
        self.load()

    def title(self):
        return _v(rommlib.LIST_LABELS[self.name])

    def words(self):
        """What the screen says, the backlog's in its own words."""
        if self.name == "backlog":
            return {"loading": _("Loading your backlog…"), "empty": _("Nothing on your backlog"),
                    # i18n: Backlogged is RomM's own name for the status: write it as RomM's web page shows it in your language
                    "how": _("Mark games as Backlogged in RomM and they show up here."),
                    "all": _("Download my backlog"), "ask": _("Download my backlog?"),
                    "done": _("Every game on your backlog is on this box or queued"),
                    "here": _("Every game on your backlog is on this box already, or on its way."),
                    "listing": _("Still listing your backlog…"), "order": _("Queued in your backlog's order.")}
        mark = _v(rommlib.LIST_MARKS[self.name])
        return {"loading": _("Loading your games…"),
                # i18n: %s is RomM's own name for a status or mark (Finished, Now Playing)
                "empty": _("No games marked %s") % mark,
                "how": _("Mark games as %s in RomM and they show up here.") % mark,
                "all": _("Download all"), "ask": _("Download every game on this list?"),
                "done": _("Every game on this list is on this box or queued"),
                "here": _("Every game on this list is on this box already, or on its way."),
                "listing": _("Still listing your games…"), "order": _("Queued in the list's order.")}

    def crumbs(self):
        return self.trail(self.title())

    def enter(self):
        self.plan_sig = None                        # back from Free up space: the room changed
        self.__dict__.pop("_view", None)

    # -- loading: RomM's pages, then the fit
    def load(self):
        self.gen += 1
        gen, app = self.gen, self.app
        self.items, self.total, self.filtered, self.loading = [], None, False, True
        self.load_error, self.plan, self.plan_sig = None, None, None
        self.sel = self.scroll = 0
        seen = set()

        def fetch(off):
            app.bg(lambda: app.api.user_list(self.name, offset=off, limit=self.PAGE),
                   lambda got: landed(off, got), failed)

        def landed(off, got):
            if gen != self.gen:
                return
            for r in got.get("items") or []:
                if r and r.get("id") not in seen:
                    seen.add(r["id"])
                    self.items.append({k: r[k] for k in self.KEEP if k in r})
            self.total = got.get("total") or 0
            self.filtered = self.filtered or got.get("filtered")
            if off + self.PAGE < self.total:
                fetch(off + self.PAGE)
            else:
                self.loading = False

        def failed(e):
            if gen == self.gen:
                self.loading = False
                self.load_failed("items")(e)
        fetch(0)

    def queue_sig(self):
        d = self.app.downloader
        return (len(d.jobs), d.active_count(), self.order)       # (downloading all of it goes in the order shown)

    def box_sig(self):
        """What changes the tabs' answers: a download landing or a game going."""
        d = self.app.downloader
        return len(d.jobs), d.active_count(), d.board().done

    def replan(self):
        """What fits, worked out again (the queue or the space changed): exact sizes from
        backlog_fit_listed, against the space left once the queue has landed."""
        app, gen = self.app, self.gen
        self.plan_sig = sig = self.queue_sig()
        roms = list(self.in_order())
        items = [(r, app.system_for(r)) for r in roms]

        def on_box(r, system):
            j = app.downloader.job_for(r["id"])
            return bool(j and j.active) or app.library.is_installed(r, system)
        free = app.free_after_queue()

        def done(fit):
            if gen == self.gen and sig == self.plan_sig and fit is not None:
                self.plan = backlog_plan(app, roms, fit)
                if isinstance(app.modal, ActionMenu) and app.modal.refresh == self.menu_entries:
                    app.modal.reload()              # (its row was waiting for this)

        def err(e):
            if gen == self.gen:
                app.toast(str(e), theme.RED)
        app.bg(lambda: rommlib.backlog_fit_listed(app.api, items, app.cfg, free=free, on_box=on_box), done, err)

    # -- the tabs: the list as RomM orders it, filtered here
    def here_ids(self):
        """Ids of the list's games on this box, worked out again when the box changes."""
        key = (id(self.items), len(self.items), self.box_sig())
        got = self.__dict__.get("_here")
        if got and got[0] == key:
            return got[1]
        app = self.app
        test = app.here_now()
        ids = {r["id"] for r in self.items if app.system_for(r) and test(r, app.system_for(r))}
        self.__dict__["_here"] = (key, ids)
        return ids

    def in_order(self):
        """The list's games in the order chosen (RomM's until then), all tabs together."""
        if self.order == self.own_order:
            return self.items
        got, key = self.__dict__.get("_ordered"), (len(self.items), self.order)
        if not got or got[0] is not self.items or got[1] != key:
            got = self.__dict__["_ordered"] = (self.items, key, self.arranged(self.items))
        return got[2]

    def reorder(self):
        self.sel = self.scroll = 0
        self.plan = self.plan_sig = None        # downloading all of it goes in the order shown: worked out again
        self.__dict__.pop("_view", None)

    def rail_starts(self):
        return [] if self.loading else self.own_starts(self.listed())

    def listed(self):
        items = self.in_order()
        if self.box_filter == "all":
            return items
        here = self.here_ids()
        key = (id(items), len(items), self.box_filter, id(here))
        got = self.__dict__.get("_view")
        if got and got[0] == key:
            return got[1]
        view = [r for r in items if (r["id"] in here) == (self.box_filter == "here")]
        self.__dict__["_view"] = (key, view)
        return view

    def set_box_filter(self, i):
        key = BOX_FILTERS[i][0]
        if key == self.box_filter:
            return
        cur = self.current()
        self.box_filter = key
        rows = self.listed()
        self.sel = next((k for k, r in enumerate(rows) if cur is not None and r["id"] == cur["id"]), 0)
        self.scroll = 0

    def cycle_box_filter(self, step=1):
        keys = [k for k, _l in BOX_FILTERS]
        self.set_box_filter((keys.index(self.box_filter) + step) % len(keys))

    # -- input
    def current(self):
        rows = self.listed()
        return rows[self.sel] if rows and 0 <= self.sel < len(rows) else None

    def page_rom(self, i):
        """Row i's game for the game page's previous/next."""
        rows = self.listed()
        return rows[i] if 0 <= i < len(rows) else None

    def verb_label(self, rom):
        st = self.app.rom_status(rom)[0]
        if not self.app.system_for(rom) or st == "active":
            return None
        return _("Play now") if st == "installed" else _("Download")

    def download_all(self):
        p = self.plan
        if not p or not p["todo"]:
            self.app.toast(self.words()["done"], theme.AMBER)
            return
        self.app.queue_many(p["todo"], self.words()["ask"])

    def plan_detail(self):
        """What downloading the whole list would do, in one line: how many, how big, what waits."""
        p = self.plan
        out = _n("{n:,} games, {size}", "{n:,} games, {size}", len(p["todo"])).format(
            n=len(p["todo"]), size=human_size(p["fit_bytes"] + p["wait_bytes"]))
        nw = len(p["wait"])
        if nw:
            out += "; " + _n("%(n)d waits for space · %(size)s", "%(n)d wait for space · %(size)s", nw) % {
                "n": nw, "size": human_size(p["wait_bytes"])}
        return out

    def menu_entries(self):
        app, rom, p = self.app, self.current(), self.plan
        verb = self.words()["all"]
        e = []
        if rom is not None and self.verb_label(rom):
            e.append((self.verb_label(rom), rom_title(rom), lambda: press_verb(app, rom)))
        if p is None:
            e.append((verb, _("Working out what fits…"), None))
        elif p["todo"]:
            e.append((verb, self.plan_detail(), self.download_all))
        if rom is not None:
            e.append((_("Open the game page"), _("Facts, screenshots and your RomM notes"), lambda: self.open_page(rom)))
        e.append((_("Free up space"), _("Pick games on this box to delete"), lambda: app.push(FreeUpScreen(app))))
        e.append((_("Reload from RomM"), "", self.load))
        return e + [None, self.look_control()] + self.sort_controls() + [
            (_("Show"), "", lambda d=1: self.cycle_box_filter(d), _v(dict(BOX_FILTERS)[self.box_filter]), "choice")]

    def hints(self):
        return self.browse_hints()

    def action(self, a):
        rom = self.current()
        if a in ("l1", "r1"):
            return self.cycle_box_filter(1 if a == "r1" else -1)
        if a == "y":
            return self.open_search()
        if self.browse_nav(a):
            return
        if a == "ok" and rom is not None:
            self.open_game(rom)
        elif a == "x":
            self.app.modal = ActionMenu(self.app, self.title(), self.menu_entries(), refresh=self.menu_entries)
        else:
            super().action(a)

    def open_search(self):
        """Y: find a game in this list by its name."""
        self.app.push(ListSearchScreen(self.app, self.title(), list(self.in_order())))

    # -- what the hero and the tab row say (GameBrowse's hooks)
    def browse_title(self):
        return self.title()

    def browse_meta(self):
        return _("Your list in RomM")

    def here_total(self):
        if self.loading or not self.items:
            return None
        n = len(self.items)
        return len(self.here_ids()), n

    def is_loading(self):
        return self.loading

    def empty_words(self):
        w = self.words()
        if self.loading:
            return w["loading"], ""
        if self.items and self.box_filter == "here":
            return _("None of these games is on this box yet"), _("{X} Actions downloads the whole list.")
        if self.items and self.box_filter == "away":
            return w["here"], ""
        return w["empty"], w["how"]

    def row_col(self, rom):
        p = self.app.platform_by_id.get(rom.get("platform_id")) or {}
        col = short_platform(p.get("display_name") or p.get("name") or rom.get("platform_display_name") or "")
        return self.sorted_col(rom, col, beside=True)

    def extra_exception(self, rom):
        if not self.app.system_for(rom):
            return "words", _("No Batocera system"), None, theme.DIM
        p = self.plan
        if p and rom["id"] in p["wait"]:
            return "words", _("Waits for space"), None, theme.AMBER
        return None

    def game_state(self, rom):
        p = self.plan
        if p and rom["id"] in p["wait"] and self.app.rom_status(rom)[0] not in ("installed", "active"):
            return "absent", _("Waits for space · %s") % human_size(rom.get("fs_size_bytes")), None
        return GameBrowse.game_state(self, rom)

    def row(self, rom):
        """(label, sub, status, colour, tick) for a row, as words (tests, and what the row marks)."""
        app, p = self.app, self.plan
        size = human_size(rom.get("fs_size_bytes"))
        if not app.system_for(rom):
            return rom_title(rom), meta_line(app, rom), _("No Batocera system"), theme.FAINT, False
        st = app.rom_status(rom)[0]
        if st == "installed":
            status, col, tick = _("On this box"), theme.GREEN, True
        elif st == "active":
            status, col, tick = _("In the queue"), theme.ACCENT_HI, False
        elif p and rom["id"] in p["wait"]:
            status, col, tick = _("Waits for space · %s") % size, theme.AMBER, False
        else:
            status, col, tick = size, theme.DIM, False
        return rom_title(rom), meta_line(app, rom), status, col, tick

    def draw(self, c):
        if not self.loading and self.plan_sig != self.queue_sig():
            self.replan()
        self.draw_browse(c)


class ListSearchScreen(SearchScreen):
    """Y on one of your lists: its games whose names hold every word typed, live beside the
    keyboard; Search lists them all."""

    def __init__(self, app, where, pool):
        super().__init__(app)
        self.list_name, self.pool = where, pool

    def where(self):
        return self.list_name

    def crumbs(self):
        return [_("Search"), self.list_name]

    def matches(self, q):
        words = [w for w in q.lower().split() if w]
        return [r for r in self.pool if all(w in rom_name(r).lower() for w in words)]

    def live_preview(self):
        if self.pending_at and time.time() >= self.pending_at:
            self.pending_at = None
            q = self.query.strip()
            if len(q) < 2:
                self.preview, self.preview_total = [], None
                return
            got = self.matches(q)
            self.preview, self.preview_total, self.preview_error = got[:8], len(got), None
            if self.pick is not None:
                self.pick = min(self.pick, len(self.preview) - 1) if self.preview else None

    def go(self):
        q = self.query.strip()
        if len(q) < 2:
            self.app.toast(_("Type at least 2 characters"), theme.AMBER)
            return
        self.app.push(GameListScreen(self.app, _('Results for "%s"') % q, static=self.matches(q),
                                     crumb=self.list_name))


class BacklogScreen(MyListScreen):
    """Backlog: the games you marked Backlogged in RomM."""

    def __init__(self, app):
        super().__init__(app, "backlog")
