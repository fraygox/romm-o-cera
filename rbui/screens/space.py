"""Storage: space by system, Free up space, Leftovers."""
import os

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v, N_
from rbui import pads, theme
from rbui.theme import H, T, W
from rbui.draw import circle, focus_box, hline, marquee, measure, rrect, scroll_text, text
from rbui.screens.base import letter_of, ListScreen
from rbui.screens.box_data import (disk_space, pending_roms, space_bar, space_parts, storage_by_system,
                                   work_begin, work_end, work_step)
from rbui.screens.installed import _lastplayed_label, deleted_some, delete_outcome
from rbui.widgets.hero import day
from rbui.modals import Confirm, danger_row, deletes_sentence
from rbui.widgets import toolpage as tp
from rbui.widgets.layout import bubble_at, need_width


class SpaceScreen(ListScreen):
    """The whole drive as one bar (what's used, what downloads may use, the
    keep-free reserve), the two ways to get space back, then space per
    system. A on a system: free up space there."""
    ROWS, ROW_H, TOP = 6, 54, 326
    TILES = (("free", N_("Free up space")), ("leftovers", N_("Clean up leftovers")))      # (_v() where drawn)
    base = 2

    def __init__(self, app):
        super().__init__(app)
        self.rows = self.leftovers = None
        self.sel = self.scroll = 0          # 0, 1: the tiles; 2…: systems

    def listed(self):
        return self.rows or []

    def enter(self):
        app = self.app
        app.bg(lambda: storage_by_system(app.library), self._loaded,
               lambda e: (setattr(self, "rows", []), app.toast(str(e), theme.RED)))
        app.bg(lambda: rommlib.find_leftovers(pending_roms(app)), lambda v: setattr(self, "leftovers", v),
               lambda e: setattr(self, "leftovers", []))

    def _loaded(self, rows):
        self.all_rows = rows                     # the bar counts every folder; the list, the systems
        self.rows = [r for r in rows if not r.get("hidden")]
        self.clamp()

    def crumbs(self):
        return self.trail(_("Space"))    # i18n: a screen's name: the drive's space, and freeing some

    def hints(self):
        if self.sel < 2:
            return [("A", _c("verb", "Open")), ("B", _("Back"))]
        return self.list_hints(("A", _("Free up space here")))

    def action(self, a):
        app = self.app
        n = len(self.rows or [])
        if self.tile_nav(a, wrap=True):
            return
        if a == "ok":
            if self.sel == 0:
                app.push(FreeUpScreen(app))
            elif self.sel == 1:
                app.push(LeftoversScreen(app))
            elif n:
                app.push(FreeUpScreen(app, [self.rows[self.sel - 2]["system"]]))
        else:
            super().action(a)

    def tap_tile(self, i):
        self.sel = i
        self.action("ok")

    def draw(self, c):
        total, free, keep = disk_space(self.app.cfg)
        low = free < keep
        text(c, self.f.h1, _("%s free") % human_size(free), (56, 78), theme.AMBER if low else theme.TEXT)
        text(c, self.f.small, _("of %(total)s   Keep free on disk: %(keep)s (Settings)") % {"total": human_size(total), "keep": human_size(keep)},
             (W - 56, 94), theme.FAINT, "topright")
        if self.rows is None:
            text(c, self.f.h2, _("Measuring every system…"), (W // 2, H // 2), theme.DIM, "center")
            return
        parts = space_parts(getattr(self, "all_rows", None) or self.rows, total, free)
        lb = space_bar(c, self.f, (56, 82 + T(46), W - 112, 26), parts, total, free, keep, cols=3)
        ty = max(240, lb + 8)               # the tiles under the legend, however many lines larger text gives it
        self.TOP = ty + T(64) + 22
        lo = self.leftovers
        subs = [_("Every game on the box, least played first"),
                _("Looking…") if lo is None else _("Nothing to clean up") if not lo else
                _("%s to clean up") % human_size(sum(i["size"] for i in lo))
                if sum(i["size"] for i in lo) else
                _n("%s empty leftover", "%s empty leftovers", len(lo)) % "{:,}".format(len(lo))]
        tw = (W - 96 - 16) // 2
        for i, (key, label) in enumerate(self.TILES):
            r = pygame.Rect(48 + i * (tw + 16), ty, tw, T(64))
            self.app.hit(r, lambda i=i: self.tap_tile(i))
            on = self.sel == i
            if on:
                focus_box(c, r, 12)
            else:
                rrect(c, theme.PANEL, r, 12)
            text(c, self.f.h3, _v(label), (r.left + 22, r.top + 10), theme.TEXT if on else theme.DIM)
            marquee(c, self.f.small, subs[i], (r.left + 22, r.top + 10 + T(27)),
                    theme.AMBER if key == "leftovers" and lo else theme.FAINT, maxw=r.width - 44, focused=on,
                    bg=theme.PANEL_HI if on else theme.PANEL, slot=("space-tile", i))
        hline(c, theme.LINE, (56, ty + T(64) + 12), (W - 56, ty + T(64) + 12))
        if not self.rows:
            text(c, self.f.body, _("No games on this box yet."), (56, self.TOP + 10), theme.DIM)
            return
        big = self.rows[0]["total"] or 1
        for i, r, on in self.row_rects(self.TOP):
            r_ = self.rows[i]
            if on:
                focus_box(c, r)
            text(c, self.f.row, self.app.system_name(r_["system"]), (r.left + 22, r.top + 4), theme.TEXT if on else theme.DIM)
            bx, bw = r.left + 600, r.width - 760
            x, ty = r.left + 22, r.top + T(28)   # each part's dot is its colour in the bar: the legend
            for key, col, lab in theme.SPACE_PARTS:
                room = bx - 20 - (x + 13)        # the legend ends short of the bar
                if r_[key] and room > 60:
                    circle(c, col, (x + 5, ty + T(9)), 5)
                    lab = "%s %s" % (_v(lab), human_size(r_[key]))
                    if measure(self.f.small, lab) > room:      # its dot names it (the bar's key above): the size alone
                        lab = human_size(r_[key])
                    x = text(c, self.f.small, lab, (x + 13, ty), theme.FAINT, maxw=room).right + 18
            x = bx
            for key, col, _lab in theme.SPACE_PARTS:
                w = int(bw * r_[key] / big)
                if w:
                    rrect(c, col, (x, r.centery - 5, w, 10), 4)
                    x += w
            text(c, self.f.small, human_size(r_["total"]), (r.right - 20, r.centery), theme.DIM, "midright")


def freeable_games(library, systems=None):
    """Every game ES lists, with what deleting it frees: the app's own files, or for one put
    here another way exactly its own files (their_files: a playlist alone, a sheet with its
    tracks). g["ours"]: the app downloaded it."""
    ours = library.owned()                        # as it wrote them: a file put in one's place isn't
    games = rommlib.es_game_list(systems)
    games = [g for g in games if g["system"] not in rommlib.UNSEEN_CATCH_ALL]   # launchers, not game files
    refs = {}                                     # each system's sheets and playlists, read once
    for g in games:
        g["ours"] = library.owns(g["path"], ours)
        # what deleting it takes: the app's own files, or exactly a game's own put here another way
        files = [p for p in rommlib.game_files(g["path"]) if library.owns(p, ours)] if g["ours"] else \
            library.their_files_at([g["path"]], g["system"], ours, refs)
        g["size"] = sum(rommlib.path_size(p) for p in files)
    return [g for g in games if g["size"]]


class FreeUpScreen(ListScreen):
    """Every game EmulationStation lists (the app's or put here another way), least played
    and biggest first. Always picking: A picks, X: delete the picked / pick
    enough to free N GB, Y: sort. Saves and states are never touched."""
    ROWS, ROW_H = 9, 56
    SORTS = (("unplayed", N_("Least played first")), ("size", N_("Biggest first")), ("name", N_("Name")))   # (_v())
    PICKS, PICK_ALWAYS, PICK_ALL, PICK_WHAT = True, True, False, "games"
    JUMP, JUMP_OFF = N_("A–Z"), N_("A–Z jump works when sorted by name ({Y})")

    def __init__(self, app, systems=None, free_gb=None, then=None, spare=()):
        """free_gb: enough picked to free that much once the games are measured (a download
        that doesn't fit); then: called on the way back; spare: systems whose games aren't
        offered (the ones that download would fetch again)."""
        super().__init__(app)
        self.systems = systems
        self.free_gb, self.then, self.spare = free_gb, then, set(spare)
        self.items = None
        self.sort = "unplayed"
        self.sel = self.scroll = 0
        self.busy = False
        self.load()

    def load(self):
        self.load_error = None
        self.app.bg(lambda: freeable_games(self.app.library, self.systems), self._loaded, self.load_failed("items"))

    def _loaded(self, items):
        items = [g for g in items if g.get("system") not in self.spare]
        self.items = items
        keep = {g["path"]: g for g in items if g["path"] in self.picks}
        self.picks.clear()
        self.picks.update(keep)
        self.resort()
        if self.free_gb and items:
            gb, self.free_gb = self.free_gb, None
            every = sum(g["size"] for g in items)
            if every >= gb << 30:
                self.suggest(gb)
            else:                                  # never every game here for room it can't make
                # i18n: size is everything the games here take (e.g. "12.5 GB"); need is how many GB that download needs freed
                self.app.toast(_("Everything here adds up to only %(size)s, less than the %(need)d GB to free for that download")
                               % {"size": human_size(every), "need": gb}, theme.AMBER)

    def leave(self):
        if self.then:
            self.then()

    def resort(self):
        if self.items is None:
            return
        if self.sort == "size":
            self.items.sort(key=lambda g: -g["size"])
        elif self.sort == "name":
            self.items.sort(key=lambda g: g["name"].lower())
        else:                       # never played first, then longest ago; bigger first within
            self.items.sort(key=lambda g: (g["lastplayed"] or "0", g["playcount"], -g["size"]))
        self.clamp()

    def crumbs(self):
        return self.trail(_("Free up space") + (" · " + ", ".join(self.app.system_name(x) for x in self.systems)
                                                if self.systems else ""))

    def hints(self):
        if not self.items:
            return [("B", _("Back"))]
        return self.list_hints(("Y", _v(dict(self.SORTS)[self.sort])))

    def jump_label(self, g):
        return letter_of(g["name"]) if self.sort == "name" else None

    def suggest(self, gb):
        """Pick the least-played, biggest games until about gb GB would be freed."""
        order = sorted(self.items, key=lambda g: (g["lastplayed"] or "0", g["playcount"], -g["size"]))
        self.picks.clear()
        tot = 0
        for g in order:
            if tot >= gb << 30:
                break
            self.picks[g["path"]] = g
            tot += g["size"]
        n = len(self.picks)
        self.app.toast(_n("Picked %(n)s game (%(size)s) — check the list, then {X} to delete them",
                          "Picked %(n)s games (%(size)s) — check the list, then {X} to delete them", n)
                       % {"n": "{:,}".format(n), "size": human_size(tot)})

    def delete_marked(self):
        app, todo = self.app, self.picked()
        size = sum(g["size"] for g in todo)
        # what the confirm names, as it opens: a file swapped while it's up isn't the one named
        pins = {g["path"]: rommlib.pin_files(rommlib.game_files(g["path"])) for g in todo}

        def run():
            freed, gone, why = 0, 0, []
            try:
                for n, g in enumerate(todo, 1):  # one that can't go (a busy file, installed.json) doesn't stop the rest
                    if not work_step(app, n):    # the app is closing: stop between two
                        break
                    try:
                        freed += rommlib.delete_game(g["system"], g["path"], app.library, pins=pins[g["path"]],
                                                     extras=True)[1]
                        gone += 1
                    except (rommlib.RommError, OSError) as e:     # its files went and only installed.json lags: deleted
                        freed += getattr(e, "freed", 0) or 0
                        went, note = delete_outcome(g["name"], e)
                        gone += went
                        why.append(note)
            finally:
                work_end(app)                    # the top bar and Activity stop saying it, however it ended
            return freed, gone, why

        def done(res):
            freed, gone, why = res
            self.busy = False
            self.picks.clear()
            if why:
                app.toast(deleted_some(gone, len(todo), freed, why), theme.AMBER)
            else:
                app.toast(_n("Deleted %(n)s game — %(size)s freed. Saves are kept.", "Deleted %(n)s games — %(size)s freed. Saves are kept.",
                             len(todo)) % {"n": "{:,}".format(len(todo)), "size": human_size(freed)}, theme.GREEN)
            app.space_freed()
            self.load()

        def err(e):                              # anything else: never stuck on "Deleting…"
            self.busy = False
            app.toast(str(e), theme.RED)
            app.space_freed()
            self.load()
        theirs = [g for g in todo if not g.get("ours", True)]
        names = []
        ours, refs = (app.library.owned(), {}) if theirs else (None, None)   # once, not once a game (#13)
        for g in theirs:                         # name what goes for games put here another way
            base = os.path.join(rommlib.ROMS_ROOT, g["system"])
            mine = app.library.their_files_at([g["path"]], g["system"], ours, refs)
            pins[g["path"]].update(rommlib.pin_files([f for f in mine if f not in pins[g["path"]]]))
            for f in mine:                       # (pinned too: a "._" beside one is named, and only as it is now)
                names.append(os.path.relpath(f, base))
        named = ""
        if names:
            listed = ", ".join(names) if len(names) <= 8 else _n("{names} and {more:,} more", "{names} and {more:,} more",
                                                                  len(names) - 8).format(names=", ".join(names[:8]),
                                                                                         more=len(names) - 8)
            # i18n: n is how many games; names lists their files ("a.cue, a.bin and 3 more")
            named = " " + _("Not downloaded by RomM-o-Cera (%(n)d): %(names)s.") % {"n": len(theirs), "names": listed}
        n = len(todo)
        app.modal = Confirm(app, _n("Delete %s game?", "Delete %s games?", n) % "{:,}".format(n),
                            deletes_sentence([g.get("name") for g in todo]) +
                            _("Frees about %s. Games RomM-o-Cera downloaded lose the files it wrote; "
                              "for the others only their game file, its sheet's tracks or a playlist go. Saves, states, "
                              "screenshots and anything else are kept.") % human_size(size) + named + " " +
                            _("EmulationStation drops them from its lists when you leave RomM-o-Cera."),
                            _("Delete %s") % "{:,}".format(n),
                            lambda: work_begin(app, "Deleting", len(todo)) and (setattr(self, "busy", True),
                                                                             app.bg(run, done, err)), danger=True)

    def pick_entries(self, games):
        return [danger_row(_n("Delete %s picked", "Delete %s picked", len(games)) % "{:,}".format(len(games)),
                           _("Frees about %s") % human_size(sum(g["size"] for g in games)), self.delete_marked)]

    def list_actions(self):
        return [(_("Pick enough to free %d GB") % gb, _("Least played, biggest first"), lambda gb=gb: self.suggest(gb))
                for gb in (10, 20, 50, 100)]

    def list_controls(self):
        return [(_("Sort"), "", self.cycle_sort, _v(dict(self.SORTS)[self.sort]), "choice")]

    def menu_title(self):
        n = self.pick_count()
        return _("Free up space") + (" · " + _n("%s picked", "%s picked", n) % "{:,}".format(n) if n else "")

    def cycle_sort(self, step=1):
        keys = [k for k, _lab in self.SORTS]
        self.sort = keys[(keys.index(self.sort) + step) % len(keys)]
        self.resort()

    def action(self, a):
        if not self.items or self.busy:
            return super().action(a)
        if self.nav(a) or self.pick_action(a):
            return
        if a == "y":
            self.cycle_sort()
        else:
            super().action(a)

    def draw(self, c):
        if self.items is None or self.busy:
            text(c, self.f.h2, _("Deleting…") if self.busy else _("Measuring games…"), (W // 2, H // 2), theme.DIM,
                 "center")
            return
        if self.draw_load_error(c):
            return
        free = rommlib.free_bytes()
        picked = self.picked()
        n, size = len(picked), sum(g["size"] for g in picked)
        head = _n("%(n)s game · %(free)s free", "%(n)s games · %(free)s free", len(self.items)) % {"n": "{:,}".format(len(self.items)),
                                                                               "free": human_size(free)}
        if not self.items:
            text(c, self.f.h3, head, (56, 86), theme.TEXT)
            if self.systems and len(self.systems) == 1:
                # one folder (Space › a row): what's in it isn't a game EmulationStation lists, so
                # there's nothing to pick here, and the reason, not a dead end (#13)
                d = self.systems[0]
                scroll_text(c, self.f.body, _("EmulationStation lists no games in roms/%(folder)s, and only games it lists "
                                              "can be deleted here. A folder that isn't a Batocera system, and files it "
                                              "doesn't show (BIOS files, a copy's leftovers), are yours to move or delete "
                                              "from a PC: %(path)s.") % {"folder": d, "path": "\\\\BATOCERA\\share\\roms\\" + d},
                            (56, 124, W - 112, 5 * 26), theme.DIM, bg=theme.BG, line_h=26, slot="freeup-none")
            else:
                text(c, self.f.body, _("No games found."), (56, 130), theme.DIM)
            return
        row = lambda g: (g["name"], "%s · %s" % (self.app.system_name(g["system"]), _lastplayed_label(g["lastplayed"])),  # noqa: E731
                         human_size(g["size"]))
        lst, pan = tp.split(need_width(self.f, [row(g) for g in self.items[:200]], mark=True))
        self.BUBBLE_AT = bubble_at(lst)
        tp.head(c, self.f, lst, head, _v(dict(self.SORTS)[self.sort]))
        for i, r, on in self.row_rects(tp.ROWS_TOP, x=lst.left, w=lst.width, gap=tp.ROW_GAP):
            g = self.items[i]
            tp.row(c, self.f, r, on, *row(g), mark=lambda ctr, g=g: self.draw_pick(c, g, ctr), slot="freeup")
        g = self.items[self.sel]
        p = tp.Side(c, self.f, pan, app=self.app, key=self.sel, slot="freeup-panel")
        p.foot(_n("%(n)s picked: frees %(size)s", "%(n)s picked: frees %(size)s", n) % {"n": "{:,}".format(n), "size": human_size(size)} if n else
               _("Nothing picked yet"),
               theme.TEXT if n else theme.FAINT)
        p.title(g["name"], "roms/" + g["system"])
        p.fact(_("Size"), human_size(g["size"]))
        lp = g["lastplayed"]
        p.fact(_("Last played"), (day(lp) or _("never played")) if lp else _("Never"))
        p.fact(_("Times played"), g["playcount"] or "")
        p.prose(_("Deleting it takes its files (every disc and track); saves, states and screenshots stay."),
                color=theme.FAINT, lines=3)


class LeftoversScreen(ListScreen):
    """Partial files and empty folders that interrupted downloads or
    conversions left behind, and copies of games already here converted (a
    .7z beside its .rvz). Partial downloads still queued are kept. A deletes
    one; the X Actions menu deletes the picked ones or all of them (Y)."""
    ROWS, ROW_H = 9, 56
    PICKS, PICK_WHAT, JUMP = True, "leftovers", N_("System")

    def __init__(self, app):
        super().__init__(app)
        self.items = None
        self.sel = self.scroll = 0
        self.load()

    def load(self):
        pend = pending_roms(self.app)
        self.load_error = None
        self.app.bg(lambda: rommlib.find_leftovers(pend), self._loaded, self.load_failed("items"))

    def _loaded(self, items):
        self.items = items
        self.clamp()

    def crumbs(self):
        return self.trail(_("Leftovers"))

    def hints(self):
        if not self.items:
            return [("B", _("Back"))]
        return self.list_hints(("A", _("Delete")), ("X", pads.ACTIONS), ("Y", _("Delete all")))

    def jump_label(self, it):
        """Grouped by system: roms/<system>/…, then the app's own folder."""
        p = it["path"]
        if p.startswith(rommlib.ROMS_ROOT + "/"):
            return os.path.relpath(p, rommlib.ROMS_ROOT).split(os.sep)[0]
        return "other"

    def list_actions(self):
        return [danger_row(_n("Delete all %s", "Delete all %s", len(self.items)) % "{:,}".format(len(self.items)),
                           _("%s, after you confirm") % human_size(sum(i["size"] for i in self.items)), self.ask_delete_all)]

    def pick_entries(self, items):
        n = len(items)
        return [danger_row(_n("Delete %s picked", "Delete %s picked", n) % "{:,}".format(n),
                 _("%s, after you confirm") % human_size(sum(i["size"] for i in items)),
                 lambda: setattr(self.app, "modal", Confirm(
                     self.app, _n("Delete %s leftover?", "Delete %s leftovers?", n) % "{:,}".format(n),
                     deletes_sentence([os.path.basename(i["path"]) for i in items]) +
                     _("Frees %s. Partial downloads that are still queued or paused are not listed and are kept.")
                     % human_size(sum(i["size"] for i in items)), _("Delete %s") % "{:,}".format(n),
                     lambda: self.remove(items), danger=True)))]

    def ask_delete_all(self):
        tot = sum(i["size"] for i in self.items)
        copies = sum(1 for i in self.items if i.get("note"))
        n = len(self.items)
        body = deletes_sentence([os.path.basename(i["path"]) for i in self.items]) + _("Frees %s.") % human_size(tot)
        if copies:
            body += " " + _n("Includes %s copy of games already here converted; the converted ones stay.",
                             "Includes %s copies of games already here converted; the converted ones stay.",
                             copies) % "{:,}".format(copies)
        body += " " + _("Partial downloads that are still queued or paused are not listed and are kept.")
        self.app.modal = Confirm(self.app, _n("Delete all %s leftover?", "Delete all %s leftovers?", n) % "{:,}".format(n)
                                 if n > 1 else _("Delete the leftover?"), body, _("Delete all"),
                                 lambda: self.remove(list(self.items)), danger=True)

    def remove(self, items):
        app = self.app

        def done(freed):
            self.picks.clear()
            self.picking = False
            kept = getattr(freed, "kept", 0)
            gone = getattr(freed, "removed", len(items))
            said = _n("Cleaned up %(n)s — %(size)s freed", "Cleaned up %(n)s — %(size)s freed", gone) % {"n": "{:,}".format(gone),
                                                                                     "size": human_size(freed)}
            if kept:
                said += "; " + _n("%s kept: they changed since the list was made",
                                  "%s kept: they changed since the list was made", kept) % "{:,}".format(kept)
            app.toast(said, theme.AMBER if kept else theme.GREEN)
            app.space_freed()
            self.load()
        app.bg(lambda: rommlib.delete_leftovers(items), done)

    def action(self, a):
        if not self.items:
            return super().action(a)
        if self.nav(a) or self.pick_action(a):
            return
        if a == "ok":
            it = self.items[self.sel]
            self.app.modal = Confirm(self.app, _v(self.DELETE_THIS.get(it["kind"])) or "Delete this %s?" % it["kind"].lower(),
                                     "%s (%s)" % (it["path"], human_size(it["size"])), _("Delete"),
                                     lambda: self.remove([it]), danger=True)
        elif a == "y":
            self.ask_delete_all()
        else:
            super().action(a)

    def draw(self, c):
        if self.items is None:
            text(c, self.f.h2, _("Looking for leftovers…"), (W // 2, H // 2), theme.DIM, "center")
            return
        if self.draw_load_error(c):
            return
        if not self.items:
            text(c, self.f.h3, _("Nothing to clean up."), (56, 86), theme.GREEN)
            scroll_text(c, self.f.body, _("No partial files, empty game folders or copies of converted games. "
                                          "Partial downloads still in the queue are kept so they can resume."),
                        (56, 124, W - 112, 3 * 26), theme.DIM, bg=theme.BG, line_h=26, slot="leftovers-none")
            return
        tot = sum(i["size"] for i in self.items)
        row = lambda it: (os.path.basename(self.where(it)), _v(it["kind"]) + " · " + (  # noqa: E731
            os.path.dirname(self.where(it)) or "/"), human_size(it["size"]) if it["size"] else "")
        lst, pan = tp.split(need_width(self.f, [row(it) for it in self.items[:200]], mark=self.showing_picks()))
        self.BUBBLE_AT = bubble_at(lst)
        n = len(self.items)
        tp.head(c, self.f, lst, _n("%s leftover", "%s leftovers", n) % "{:,}".format(n), _("%s in all") % human_size(tot))
        for i, r, on in self.row_rects(tp.ROWS_TOP, x=lst.left, w=lst.width, gap=tp.ROW_GAP):
            it = self.items[i]
            tp.row(c, self.f, r, on, *row(it), mark=lambda ctr, it=it: self.draw_pick(c, it, ctr), slot="leftover")
        it = self.items[self.sel]
        p = tp.Side(c, self.f, pan, app=self.app, key=self.sel, slot="leftover-panel")
        p.title(_v(it["kind"]), human_size(it["size"]) if it["size"] else _("Takes no space"))
        p.prose(self.where(it), label=_("Where"), lines=2)
        why, gone = self.WHY.get(it["kind"], ("", N_("Deleting it frees the space.")))
        p.prose((it["note"] + ". " if it.get("note") else "") + _v(why), label=_("Why it's here"), lines=4)
        p.prose(_v(gone), label=_("If you delete it"), lines=3)

    # by a leftover's kind (rommlib.find_leftovers: English, a key here; the N_() marks it, _v() shows it)
    WHY = {N_("Partial download"): (N_("A partial download (a .part file) unchanged for over an hour: one that "
                                       "stopped before it finished, the connection dropped or it was cancelled. "
                                       "Downloads still queued or paused aren't listed here."),
                                    N_("It frees the space. Downloading the game again starts over.")),
           N_("Empty folder"): (N_("A game folder with nothing left in it, or only files the system makes by itself "
                                   "(Thumbs.db, .DS_Store)."), N_("Nothing you can play changes.")),
           N_("Copy of a converted game"): (N_("The original of a game that's here converted too. The converted one "
                                               "is what EmulationStation runs. It passed its own check first (a CHD: "
                                               "chdman verify, and the same size as this disc), and no playlist or "
                                               "cue sheet still uses this file."),
                                            N_("It frees the space; the converted game stays and plays as before.")),
           N_("Unfinished conversion"): (N_("A conversion that was stopped before it finished. The original it came "
                                            "from is still here."), N_("It frees the space; the original stays.")),
           N_("Unfinished CHD"): (N_("A CHD that was stopped before it finished (a .chd.part file, unchanged for over "
                                     "an hour). The original it came from is still here."),
                                  N_("It frees the space; the original stays.")),
           N_("Unfinished unpack"): (N_("Part of a game, left when its unpack was stopped (the app closed, the power "
                                        "went). It won't play, and unpacking or downloading that game again starts "
                                        "over."), N_("It frees the space. Nothing you can play changes.")),
           N_("Temporary file"): (N_("A temporary file a download or an unpack left behind."),
                                  N_("It frees the space.")),
           N_("Leftover Mac file"): (N_("A \"._\" file a Mac wrote beside a file it copied here. The file it went "
                                        "with is gone, deleted or moved."),
                                     N_("It frees the space. Nothing you can play changes.")),
           N_("RomM-o-Cera scratch"): (N_("Scratch space an interrupted download or unpack left behind."),
                                       N_("It frees the space."))}
    DELETE_THIS = {"Partial download": N_("Delete this partial download?"),
                   "Empty folder": N_("Delete this empty folder?"),
                   "Copy of a converted game": N_("Delete this copy of a converted game?"),
                   "Unfinished conversion": N_("Delete this unfinished conversion?"),
                   "Unfinished CHD": N_("Delete this unfinished chd?"),
                   "Unfinished unpack": N_("Delete this unfinished unpack?"),
                   "Temporary file": N_("Delete this temporary file?"),
                   "Leftover Mac file": N_("Delete this leftover mac file?"),
                   "RomM-o-Cera scratch": N_("Delete this romm-o-cera scratch?")}

    @staticmethod
    def where(it):
        """Its path from roms/ (or the app's folder)."""
        p = it["path"]
        for root in (rommlib.ROMS_ROOT, rommlib.DATA_DIR):
            if p.startswith(root + "/"):
                return os.path.relpath(p, os.path.dirname(root))
        return p
