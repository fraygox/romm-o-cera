"""Games from elsewhere: the games on this box the app didn't download, managed as Games from RomM's are."""
import os

import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v
from rbui import theme
from rbui.modals import danger_row, elsewhere_plan, ManageMenu, what_goes
from rbui.replace import COMPARED, comparing, replace_with_romm, stop
from rbui.screens.game import GameScreen
from rbui.screens.installed import ask_delete_installed, InstalledScreen
from rbui.widgets.spotlight import game_mark


class ElsewhereScreen(InstalledScreen):
    """The games EmulationStation lists that have no install record, with RomM's cover and details where RomM has the game
    too. A: the game's menu (play it, replace it with RomM's copy, its page, delete it); X: replace or delete several."""

    AGAIN = 15.0                # (thousands of games: read again less often while downloads keep landing)

    def games_here(self):
        return rommlib.elsewhere_games(self.app.library)

    def crumbs(self):
        return self.trail(_("Games from elsewhere"))

    def record(self, it):
        """RomM's record of the same game: a dict, {} when RomM hasn't got it, None while that's being asked."""
        got = self.app.found.of(it)
        if got is None:
            return None
        rom = got[0]
        return dict(rom, **(self.app.detail(rom) or {})) if rom else {}

    def hints(self):
        return [(k, _("Play, replace, delete…") if k == "A" and not self.picking else w) for k, w in super().hints()]

    # ---- acting
    def open_row(self, it):
        self.menu(it)

    def menu(self, it):
        app = self.app

        def work():                                  # (RomM asked, the box looked at: not on the UI thread)
            try:
                rom, how = app.found.ask(it, app.found.READ_UP_TO)
            except rommlib.RommError:                # what's here still plays, and can be deleted
                return None, elsewhere_plan(app, it, None, None, away=True)
            return rom, elsewhere_plan(app, it, rom, how)

        def show(res):
            rom, plan = res
            m = ManageMenu(app, plan["rom"], then=self.load, plan=plan)
            if rom and app.system_for(rom):
                m.lay([m.entries[0], (_("Open the game page"), _("Facts, screenshots and your RomM notes"),
                                      lambda: app.push(GameScreen(app, rom, then=self.load))),
                       (_("More like this"), _("Games RomM says are like it"), lambda: self._more_like(rom))] + m.entries[1:])
            app.modal = m
        self.plan(work, show, key=lambda: self.sel)

    def list_actions(self):
        w = comparing(self.app)
        return [(_("Stop comparing"), "", lambda: stop(self.app))] if w else []

    def pick_entries(self, items):
        n = len(items)
        return [(_n("Replace %s with RomM's copy", "Replace %s with RomM's copies", n) % "{:,}".format(n), _v(COMPARED),
                 lambda: (self.unpick(), replace_with_romm(self.app, items, self.load))),
                danger_row(_n("Delete %s picked", "Delete %s picked", n) % "{:,}".format(n),
                           _("Frees %s, after you confirm") % human_size(sum(i["size"] for i in items)), lambda: self.ask_delete_many(items))]

    def ask_delete_many(self, items):
        lib = self.app.library

        def ask(pins):                               # what the confirm names, as it is while it opens
            files = [os.path.relpath(f, os.path.join(rommlib.ROMS_ROOT, i["system"])) for i in items for f in i["files"]]
            body = _("Deletes %(names)s from this box (%(size)s). RomM-o-Cera didn't download them, so these files go: %(files)s. "
                     "Anything else beside them stays; saves and states are kept.") % {
                "names": what_goes([i["name"] for i in items]), "size": human_size(sum(i["size"] for i in items)),
                "files": what_goes(files, 8)}
            ask_delete_installed(self.app, items, self.deleted, body=body, remove=lambda i: lib.delete_theirs(
                rommlib.local_rom(i), i["system"], i["files"], pins)[1])
        self.plan(lambda: rommlib.pin_files([f for i in items for f in i["files"]]), ask, key=lambda: set(self.picks))

    # ---- the words
    def none_here(self):
        return _("No games from elsewhere here. %s free."), _("Every game EmulationStation lists on this box came from RomM-o-Cera.")

    def no_record(self, d):
        if d is None and (not self.app.platforms or self.app.found.away()):
            return _("RomM can't be reached now. The game still plays, and can be deleted here.")
        return _("Looking it up in RomM…") if d is None else \
            _("RomM doesn't have this game, by its name or what's in it. It still plays, and can be deleted here.")

    def standing(self, rom, it, st):
        """It's on the box, whatever its file is called; a download that's to replace it shows as any."""
        if st[0] in ("active", "failed") or (st[1] is not None and st[1].state == rommlib.Job.PAUSED):
            return game_mark(self.app, rom, st)
        return "here", _("On this box, in roms/%s") % it["system"], None

    def about(self, p, rom, it):
        """How it goes with RomM's: another name for the same file, or another version of the game."""
        got = self.app.found.of(it)
        p.line(os.path.basename(it["path"]), theme.DIM)
        if got and got[1] in ("same", "title"):
            p.line(_("RomM has it as %s") % (rom.get("fs_name") or rom.get("name")), theme.DIM if got[1] == "same" else theme.AMBER)

    def size_of(self, rom, it):
        return human_size(it["size"]), rommlib.path_format(it["path"])
