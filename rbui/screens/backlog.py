"""Your RomM lists: Backlog (the games you marked Backlogged in RomM), Now playing and one per
RomM status (Finished, Retired...), each in RomM's order, and what downloading all of it would
fetch: what fits in the space left now and what waits for room. Your status is the chooser of
the status lists."""
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v
from rbui import pads, theme
from rbui.theme import H, T, W
from rbui.draw import rom_title, scroll_text, text
from rbui.screens.base import ListScreen
from rbui.screens.game import GameScreen
from rbui.screens.space import FreeUpScreen
from rbui.modals import ActionMenu
from rbui.widgets.hero import meta_line, press_verb
from rbui.widgets.layout import Panel, ROWS_TOP, bubble_at, list_head, list_row, need_width, split
from rbui.widgets.tiles import cover

THUMB = 40                  # the cover thumbnail's width in a row, for need_width


def backlog_plan(app, roms, fit):
    """backlog_fit's answer made into what the screen shows: {"fit": ids, "wait": ids, "todo":
    [roms] in RomM's order, "fit_bytes", "wait_bytes", "free", "here": games on the box,
    "platforms": [(name, games, bytes)] biggest first}."""
    fit_ids = {r["id"] for r, _ in fit["fit"]}
    wait_ids = {r["id"] for r, _ in fit["wait"]}
    todo = [r for r in roms if r["id"] in fit_ids or r["id"] in wait_ids]
    size = lambda r: r.get("fs_size_bytes") or 0          # noqa: E731
    per = {}
    for r in todo:
        pl = app.platform_by_id.get(r.get("platform_id")) or {}
        k = pl.get("display_name") or pl.get("name") or "?"
        n, b = per.get(k, (0, 0))
        per[k] = (n + 1, b + size(r))
    return {"fit": fit_ids, "wait": wait_ids, "todo": todo, "free": fit["free"],
            "fit_bytes": sum(size(r) for r in todo if r["id"] in fit_ids),
            "wait_bytes": sum(size(r) for r in todo if r["id"] in wait_ids),
            "here": sum(1 for r in roms if app.rom_status(r)[0] == "installed"),
            "platforms": sorted(((k, n, b) for k, (n, b) in per.items()), key=lambda x: (-x[2], x[0]))}


def status_chooser(app):
    """Your status: RomM's statuses (Finished, Retired...) to pick a list from."""
    entries = []
    for name in rommlib.STATUS_LISTS:
        label = _v(rommlib.LIST_LABELS[name])
        entries.append((label, _("The games you marked %s in RomM") % _v(rommlib.LIST_MARKS[name]),
                        lambda name=name: app.push(MyListScreen(app, name))))
    app.modal = ActionMenu(app, _("Your status"), entries)


class MyListScreen(ListScreen):
    """One of your RomM lists (rommlib.USER_LISTS: "backlog", "playing", "finished"...). A plays
    or downloads the game, Y downloads the whole list (what fits first, the rest waits for
    room), X: the actions (Free up space among them)."""
    ROWS, ROW_H = 9, 56
    PAGE = 100
    # every game on the list, each kept to what a download and these rows need (a whole
    # record is ~14 KB: 5,000 of them would be 70 MB; this, about 4 KB each)
    KEEP = rommlib.BULK_FIELDS + ("rom_user",)

    def __init__(self, app, name):
        super().__init__(app)
        self.name = name
        self.gen = 0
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
        # i18n: %s is RomM's own name for a status or mark (Finished, Now Playing)
        return {"loading": _("Loading your games…"), "empty": _("No games marked %s") % mark,
                "how": _("Mark games as %s in RomM and they show up here.") % mark,
                "all": _("Download all"), "ask": _("Download every game on this list?"),
                "done": _("Every game on this list is on this box or queued"),
                "here": _("Every game on this list is on this box already, or on its way."),
                "listing": _("Still listing your games…"), "order": _("Queued in the list's order.")}

    def crumbs(self):
        return self.trail(self.title())

    def enter(self):
        self.plan_sig = None                        # back from Free up space: the room changed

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
        return (len(d.jobs), d.active_count())

    def replan(self):
        """What fits, worked out again (the queue or the space changed): exact sizes from
        backlog_fit_listed, against the space left once the queue has landed."""
        app, gen = self.app, self.gen
        self.plan_sig = self.queue_sig()
        roms = list(self.items)
        items = [(r, app.system_for(r)) for r in roms]

        def on_box(r, system):
            j = app.downloader.job_for(r["id"])
            return bool(j and j.active) or app.library.is_installed(r, system)
        free = app.free_after_queue()

        def done(fit):
            if gen == self.gen and fit is not None:
                self.plan = backlog_plan(app, roms, fit)

        def err(e):
            if gen == self.gen:
                app.toast(str(e), theme.RED)
        app.bg(lambda: rommlib.backlog_fit_listed(app.api, items, app.cfg, free=free, on_box=on_box), done, err)

    # -- input
    def current(self):
        return self.items[self.sel] if self.items and self.sel < len(self.items) else None

    def page_rom(self, i):
        """Row i's game for the game page's previous/next."""
        return self.items[i] if 0 <= i < len(self.items) else None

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

    def menu_entries(self):
        app, rom, p = self.app, self.current(), self.plan
        verb = self.words()["all"]
        e = []
        if rom is not None and self.verb_label(rom):
            e.append((self.verb_label(rom), rom_title(rom), lambda: press_verb(app, rom)))
        if p is None:
            e.append((verb, _("Working out what fits…"), None))
        elif p["todo"]:
            e.append((verb, _n("{n:,} games, {size}", "{n:,} games, {size}", len(p["todo"])).format(
                n=len(p["todo"]), size=human_size(p["fit_bytes"] + p["wait_bytes"])), self.download_all))
        e.append((_("Free up space"), _("Pick games on this box to delete"), lambda: app.push(FreeUpScreen(app))))
        e.append((_("Reload from RomM"), "", self.load))
        return e

    def hints(self):
        rom = self.current()
        h = [("A", _("Open"))] if rom is not None else []
        h.append(("X", pads.ACTIONS))
        if self.plan and self.plan["todo"]:
            h.append(("Y", self.words()["all"]))
        return self.list_hints(*h)

    def action(self, a):
        rom = self.current()
        if self.nav(a):
            return
        if a == "ok" and rom is not None:
            self.app.push(GameScreen(self.app, rom, source=self))
        elif a == "x":
            self.app.modal = ActionMenu(self.app, self.title(), self.menu_entries())
        elif a == "y":
            self.download_all()
        else:
            super().action(a)

    # -- drawing
    def row(self, rom):
        """(label, sub, status, colour, tick) for a row."""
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
        app, f = self.app, self.f
        if self.draw_load_error(c):
            return
        if not self.items:
            w = self.words()
            text(c, f.h2, w["loading"] if self.loading else w["empty"], (W // 2, H // 2 - 20), theme.DIM, "center",
                 maxw=W - 96)
            if not self.loading:
                text(c, f.body, w["how"], (W // 2, H // 2 + 20), theme.FAINT, "center", maxw=W - 96)
            return
        if not self.loading and self.plan_sig != self.queue_sig():
            self.replan()
        rows = [self.row(r) for r in self.items[:200]]
        lst, pan = split(need_width(f, [r[:3] for r in rows]) + THUMB)
        self.BUBBLE_AT = bubble_at(lst)
        p = self.plan
        n = len(self.items)
        listed = self.total if not self.filtered else n
        note = _("{listed:,} in RomM · {here:,} on this box").format(listed=listed, here=p["here"]) if p else \
            _("{:,} in RomM").format(listed)
        list_head(c, f, lst, self.title(), note)
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width):
            rom = self.items[i]
            label, sub, status, col, tick = rows[i] if i < len(rows) else self.row(rom)
            list_row(c, f, r, on, label, sub, status, col, mark=None, slot="backlog", status_tick=tick,
                     thumb=lambda tr, rom=rom: cover(c, app, rom, tr, radius=4, label=False))
        self.draw_scrollbar(c, lst.right + 6, ROWS_TOP)
        self.draw_panel(c, pan)

    def draw_panel(self, c, pan):
        f, p = self.f, self.plan
        rom = self.current()
        w = self.words()
        pn = Panel(c, f, pan, app=self.app, key=self.sel, slot="backlog-panel")
        pn.title(w["all"], lines=1)
        if p is None:
            pn.prose(w["listing"] if self.loading else _("Working out what fits…"), color=theme.DIM, lines=2)
            return
        todo = p["todo"]
        if not todo:
            pn.prose(w["here"] if self.items else "", lines=3)
            return self.draw_game(pn, rom)
        total = p["fit_bytes"] + p["wait_bytes"]
        nf, nw = len(todo) - len(p["wait"]), len(p["wait"])
        pn.figure(human_size(total), _n("{:,} game not on this box yet", "{:,} games not on this box yet",
                                        len(todo)).format(len(todo)))
        share = p["fit_bytes"] / total if total else (1.0 if not nw else 0.0)
        pn.bar([(share, theme.ACCENT), (1 - share, theme.AMBER)] if nw else [(1.0, theme.ACCENT)])
        keep = rommlib.keep_free_bytes(self.app.cfg) or rommlib.space_margin(total)
        legend = [(theme.ACCENT, _n("%(n)d fits now · %(size)s", "%(n)d fit now · %(size)s", nf) % {
            "n": nf, "size": human_size(p["fit_bytes"])})] if nf else []
        if nw:
            legend.append((theme.AMBER, _n("%(n)d waits for space · %(size)s", "%(n)d wait for space · %(size)s", nw) % {
                "n": nw, "size": human_size(p["wait_bytes"])}))
        legend.append((None, _("%s free after the queue") % human_size(max(0, p["free"]))))
        legend.append((None, _("Keeping %s free (Settings)") % human_size(keep)))
        pn.legend(legend)
        pn.verb(_("Download {:,}").format(len(todo)), "go", human_size(total), glyph="Y", fn=self.download_all, foot=False)
        if nw:
            note = _("Starting now: {fit:,}. Waiting for room: {wait:,}.").format(fit=nf, wait=nw) if nf else \
                _("All of them wait for room.")
            note += " " + _("{X} %s has Free up space.") % pads.ACTIONS
        else:
            note = w["order"]
        pn.prose(note, color=theme.FAINT, lines=2, line_h=21)
        room = int((pn.room() - T(96)) // 24)
        for name, n, b in p["platforms"][:max(0, room)]:
            pn.pair(name, "%d · %s" % (n, human_size(b)))
        self.draw_game(pn, rom)

    def draw_game(self, pn, rom):
        if rom is None or pn.room() < T(70):
            return
        pn.space(4)
        pn.rule()
        app = self.app
        pn.line(rom_title(rom), theme.TEXT, self.f.h3, h=28)
        st = app.rom_status(rom)[0]
        p = self.plan
        if not app.system_for(rom):
            s = _("Its platform has no Batocera system, so it can't come to this box.")
        elif st == "installed":
            s = _("Already on this box. Playing it is a press away.")
        elif st == "active":
            s = _("In the download queue.")
        elif p and rom["id"] in p["wait"]:
            s = _("Waits for space: it starts once there's room.")
        else:
            s = _("Fits now: %s to download.") % human_size(rom.get("fs_size_bytes"))
        scroll_text(pn.c, self.f.small, s, (pn.x, pn.y, pn.w, min(pn.room(), 2 * T(21))), theme.DIM, key=rom["id"],
                    line_h=21, slot="backlog-game")


class BacklogScreen(MyListScreen):
    """Backlog: the games you marked Backlogged in RomM."""

    def __init__(self, app):
        super().__init__(app, "backlog")
