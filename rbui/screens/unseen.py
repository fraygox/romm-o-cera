"""Files EmulationStation can't see."""
import os

import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.screens.base import ListScreen
from rbui.screens.box_data import work_begin, work_end, work_step
from rbui.modals import ActionMenu, Confirm, danger_row, deletes_sentence
from rbui.widgets.layout import bubble_at
from rbui.widgets.toolpage import (head as list_head, message, need_mark, row as list_row,
                                  Side as Panel, split, tall_rows, two_line_extra)


class UnseenScreen(ListScreen):
    """Check games › Games ES can't see: files in roms/<system>/ that
    EmulationStation ignores because the system doesn't list their extension
    (rommlib.find_unseen). Archives can be unpacked (as after a download),
    games in the wrong system folder moved, and anything deleted after a
    confirmation that names what goes. The X Actions menu picks files for doing
    several at once: unpack every picked archive, or delete them all."""
    ROWS, ROW_H = 9, 56
    MOVE_CHOICES = 5                   # the menu has no scrolling: the likeliest systems first
    PICKS, PICK_WHAT, JUMP = True, "files", N_("System")

    def __init__(self, app):
        super().__init__(app)
        self.items = None
        self.sel = self.scroll = 0
        self.busy = False
        self.progress = ""             # "Unpacking 3 of 13…" while a batch runs
        self.load()

    def load(self):
        es = self.app.downloader.es
        self.load_error = None
        self.app.bg(lambda: rommlib.find_unseen(es), self._loaded, self.load_failed("items"))

    def _loaded(self, items):
        self.items = items
        keep = {i["path"]: i for i in items if i["path"] in self.picks}
        self.picks.clear()
        self.picks.update(keep)
        self.clamp()

    def crumbs(self):
        return self.trail(_("Games ES can't see"))

    def hints(self):
        if not self.items:
            return [("B", _("Back"))]
        return self.list_hints(("A", _("Fix it")), ("X", pads.ACTIONS))

    def jump_label(self, it):
        return it["system"]

    def action(self, a):
        if not self.items or self.busy or self.planning:
            if self.busy and a in ("ok", "x", "y"):
                self.app.toast(_("Still working on the last one…"), theme.AMBER)
                return
            return super().action(a)
        if self.nav(a) or self.pick_action(a):
            return
        if a == "ok":
            self.menu(self.items[self.sel])
        else:
            super().action(a)

    def pick_entries(self, todo):
        arcs = [i for i in todo if i["kind"] == "archive" and not i.get("twin")]
        size = sum(i["size"] for i in todo)
        return [(_n("Unpack {:,} archive", "Unpack {:,} archives", len(arcs)).format(len(arcs)),
                 _("%s, as after a download") % human_size(sum(i["size"] for i in arcs)) if arcs
                 else _("None of the picked files is an archive to unpack"),
                 (lambda: self.ask_unpack_many(arcs)) if arcs else None),
                (_n("Delete {:,} file", "Delete {:,} files", len(todo)).format(len(todo)),
                 _("%s, after you confirm") % human_size(size), lambda: self.ask_delete_many(todo))]

    def ask_unpack_many(self, arcs):
        app = self.app
        systems = sorted({i["system"] for i in arcs})
        app.modal = Confirm(app, _n("Unpack {:,} archive?", "Unpack {:,} archives?", len(arcs)).format(len(arcs)),
                            _("Each is unpacked into its own system folder (%s) as after a download, compressed if "
                              "that's on, and deleted once it's out. One that can't be unpacked is left as it is.")
                            % ", ".join(systems), _("Unpack {:,}").format(len(arcs)), lambda: self.run_many("unpack", arcs))

    def ask_delete_many(self, todo):
        app = self.app
        size = sum(it["size"] for it in todo)

        def work():                                  # exactly what goes, and as it is now: nothing else is taken
            extra, refs, plan = 0, {}, {}
            index = app.library.owned_index()        # the app's records read once, not once a file
            for it in todo:
                files = rommlib.unseen_files(it, app.library, refs, index)
                plan[it["path"]] = (files, rommlib.pin_files(files))
                extra += max(0, len(files) - 1)
            return extra, plan

        def ask(res):
            extra, plan = res
            n = len(todo)
            files = _n("{:,} file", "{:,} files", n).format(n)
            body = (_n("Deletes {files} ({size}), with {n:,} file they name. Saves and states stay. This can't be undone.",
                       "Deletes {files} ({size}), with {n:,} files they name. Saves and states stay. This can't be undone.",
                       extra) if extra else
                    _("Deletes {files} ({size}). Saves and states stay. This can't be undone.")).format(
                files=files, size=human_size(size), n=extra)
            body = deletes_sentence([os.path.basename(it["path"]) for it in todo]) + body
            app.modal = Confirm(app, _n("Delete {:,} file?", "Delete {:,} files?", n).format(n), body,
                                _("Delete {:,}").format(n), lambda: self.run_many("delete", todo, plan), danger=True)
        self.plan(work, ask, key=lambda: set(self.picks))        # (many files, each read and pinned: not on the UI thread)

    def run_many(self, what, todo, plan=None):
        """Unpack or delete the picked files one after another; a failure is
        noted and the rest go on."""
        app = self.app
        verb = {"unpack": "Unpacking", "delete": "Deleting"}[what]          # (work_begin's: English)
        step = _("Unpacking {n:,} of {total:,}…") if what == "unpack" else _("Deleting {n:,} of {total:,}…")
        if not work_begin(app, verb, len(todo), "file"):
            return
        self.busy = True

        def run():
            done, failed, freed, tasks = 0, [], 0, False
            try:
                for n, it in enumerate(todo, 1):
                    self.progress = step.format(n=n, total=len(todo))
                    if not work_step(app, n):    # the app is closing: stop between two
                        break
                    if not os.path.lexists(it["path"]):
                        done += 1                       # went with a sheet picked before it
                        continue
                    try:
                        if what == "unpack":
                            tasks = bool(rommlib.unpack_unseen(app.downloader, it)[1]) or tasks
                        else:
                            freed += rommlib.delete_unseen(it, app.library, *(plan or {}).get(it["path"], (None, None)))[1]
                        done += 1
                    except Exception as e:              # a damaged archive is noted, the rest go on
                        if isinstance(e, rommlib.DeleteIncomplete):     # what went of it counts, and what didn't is said
                            freed += e.freed or 0
                            done += not os.path.lexists(it["path"])
                        why = str(e) if isinstance(e, rommlib.RommError) else _("can't be read (%s)") % (
                            e.strerror if isinstance(e, OSError) and e.strerror else e.__class__.__name__)
                        failed.append((os.path.basename(it["path"]), why))
            finally:
                work_end(app)                           # the top bar and Activity stop saying it
            return done, failed, freed, tasks

        def ok(res):
            done, failed, freed, tasks = res
            self.progress = ""
            self.picks.clear()
            self.picking = False
            if tasks and not app.headless:
                app.spawn_helper("rb_chd.py")          # flock'd: no-op if already running
            if what == "unpack":
                msg = (_("Unpacked {:,}, compressing in the background") if tasks else _("Unpacked {:,}")).format(done)
            else:
                msg = _("Deleted {n:,}, freed {size}").format(n=done, size=human_size(freed))
            if failed:
                msg = _n("{done} — {n:,} couldn't be: {name} ({why})", "{done} — {n:,} couldn't be: {name} ({why})",
                         len(failed)).format(done=msg, n=len(failed), name=failed[0][0], why=failed[0][1])
                rommlib.log("UNSEEN %s failed: %s" % (what, failed))
            self._done(msg, theme.AMBER if failed else theme.GREEN)

        def err(e):
            self.progress = ""
            self._failed(e)
        app.bg(run, ok, err)

    def menu(self, it):
        app = self.app
        name = os.path.basename(it["path"])
        leave = (_("Leave it"), _("Stays where it is"), lambda: None)
        delete = danger_row(_("Delete"), _("Removes it from the box after you confirm"), lambda: self.ask_delete(it))
        if self.busy:
            app.toast(_("Still working on the last one…"), theme.AMBER)
            return
        # (Delete last, set apart in red: ActionMenu's danger row)
        if it.get("twin"):
            entries = [leave, delete]
        elif it["kind"] == "archive":
            entries = [(_("Unpack"), _("Shows what's inside first; unpacked here as after a download"),
                        lambda: self.ask_unpack(it)), leave, delete]
        elif it["kind"] == "wrong":
            entries = [(_("Move to %s") % app.system_name(s),
                        ("roms/%s/" if os.path.isdir(os.path.join(rommlib.ROMS_ROOT, s)) else _("roms/%s/ (new folder)"))
                        % s, lambda s=s: self.move_to(it, s)) for s in it["to"][:self.MOVE_CHOICES]] + [leave, delete]
        else:
            entries = [(_("Leave it"), _("ES can't list it here; it does no harm"), lambda: None), delete]
        app.modal = ActionMenu(app, name, entries)

    def ask_unpack(self, it):
        app = self.app
        name = os.path.basename(it["path"])

        def shown(members):
            if not members:
                app.toast(_("%s is empty or can't be read") % name, theme.RED)
                return
            parts = ["%s (%s)" % (os.path.basename(m) or m, human_size(sz)) if sz is not None else m
                     for m, sz in members[:3]]
            more = len(members) - 3
            body = (_n("Inside: {files} and {n:,} more. Unpacked into roms/{system}/ as after a download (compressed "
                       "if that's on); the archive is deleted once it's out.",
                       "Inside: {files} and {n:,} more. Unpacked into roms/{system}/ as after a download (compressed "
                       "if that's on); the archive is deleted once it's out.", more) if more > 0 else
                    _("Inside: {files}. Unpacked into roms/{system}/ as after a download (compressed "
                      "if that's on); the archive is deleted once it's out.")).format(
                files=", ".join(parts), n=more, system=it["system"])
            app.modal = Confirm(app, _("Unpack %s?") % name, body, _("Unpack"), lambda: self.unpack(it))
        app.bg(lambda: rommlib.archive_contents(app.downloader, it["path"]), shown,
               lambda e: app.toast(_("Can't read {name} ({why})").format(name=name, why=e), theme.RED))

    def ask_delete(self, it):
        app = self.app
        name = os.path.basename(it["path"])

        def work():                                          # exactly what goes: named below, and pinned as it is now
            files = rommlib.unseen_files(it, app.library)
            return files, rommlib.pin_files(files)

        def ask(res):
            files, pins = res
            if os.path.normpath(it["path"]) not in files:    # (delete_unseen says why: another game's)
                return self.delete(it, [], {})               # an empty plan: nothing goes, whatever changes meanwhile
            n = max(0, len(files) - 1)
            body = (_n("Deletes {name} ({size}) with {n:,} file it names from roms/{system}/. Saves and states stay. "
                       "This can't be undone.",
                       "Deletes {name} ({size}) with {n:,} files it names from roms/{system}/. Saves and states stay. "
                       "This can't be undone.", n) if n else
                    _("Deletes {name} ({size}) from roms/{system}/. Saves and states stay. This can't be undone.")).format(
                name=name, size=human_size(it["size"]), n=n, system=it["system"])
            if n:                                            # every file it names, one a line: the text scrolls
                src = os.path.normpath(it["path"])
                body = "\n".join([body] + sorted(os.path.basename(f) for f in files if f != src))
            app.modal = Confirm(app, _("Delete %s?") % name, body, _("Delete"), lambda: self.delete(it, files, pins),
                                danger=True)
        self.plan(work, ask, key=lambda: self.sel)           # (a sheet's tracks, the app's records: not on the UI thread)

    def delete(self, it, files=None, pins=None):
        app = self.app
        name = os.path.basename(it["path"])
        self.busy = True
        app.bg(lambda: rommlib.delete_unseen(it, app.library, files, pins),
               lambda res: self._done(_("Deleted {name}, freed {size}").format(name=name, size=human_size(res[1]))),
               self._failed)

    def _done(self, msg, color=None):
        color = theme.GREEN if color is None else color
        self.busy = False
        self.app.toast(msg, color)
        self.load()

    def _failed(self, e):
        self._done(str(e), theme.RED)

    def unpack(self, it):
        app = self.app
        name = os.path.basename(it["path"])
        self.busy = True
        app.toast(_("Unpacking %s…") % name)

        def ok(res):
            out, task = res
            if task and not app.headless:
                app.spawn_helper("rb_chd.py")      # flock'd: no-op if already running
            self._done((_("Unpacked %s, compressing in the background — ES lists it when you leave RomM-o-Cera") if task
                        else _("Unpacked %s — ES lists it when you leave RomM-o-Cera")) % name)
        app.bg(lambda: rommlib.unpack_unseen(app.downloader, it), ok, self._failed)

    def move_to(self, it, system):
        app = self.app
        self.busy = True
        app.bg(lambda: rommlib.move_unseen(it, system, app.library, app.downloader.es),
               lambda new: self._done(_("Moved to roms/%s/ — ES lists it when you leave RomM-o-Cera") % system),
               self._failed)

    def draw(self, c):
        if self.items is None:
            message(c, self.f, _("Looking through roms/…"))
            return
        if self.load_error:
            message(c, self.f, _v(self.LOAD_ERROR_HEAD), color=theme.RED, body=_(
                "%s. Go back and open it again to try once more.") % self.load_error.rstrip("."))
            return
        if not self.items:
            message(c, self.f, _("ES sees every game file here."),
                    body=_("No archives a system doesn't take and no games in the wrong system folder."))
            return
        n_sys = len({i["system"] for i in self.items})
        row = lambda it: (os.path.relpath(it["path"], os.path.join(rommlib.ROMS_ROOT, it["system"])),  # noqa: E731
                          it["why"][:1].upper() + it["why"][1:], human_size(it["size"]))
        lst, pan = split()
        self.BUBBLE_AT = bubble_at(lst)
        picked = self.picked()
        note = _n("{n:,} picked, {size}", "{n:,} picked, {size}", len(picked)).format(
            n=len(picked), size=human_size(sum(i["size"] for i in picked))) if picked else \
            _n("in {:,} system", "in {:,} systems", n_sys).format(n_sys)
        list_head(c, self.f, lst, _n("{:,} file ES can't see", "{:,} files ES can't see", len(self.items)).format(
            len(self.items)), self.progress or self.planning_note() or note,
                  theme.AMBER if self.progress or self.planning_note() else None)
        def need(i):                             # a long reason takes two lines in a taller row
            name, why, size = row(self.items[i])
            return two_line_extra(self.f, self.ROW_H, lst.width - 48 - 20, why, size)
        for i, r, on in tall_rows(self, lst, need):
            it = self.items[i]
            harm = it["kind"] != "unknown"           # (a file no system takes does no harm: no mark)

            def mark(ctr, it=it, harm=harm):
                return self.draw_pick(c, it, ctr) or (need_mark(c, ctr, theme.AMBER) if harm else True)
            list_row(c, self.f, r, on, *row(it), sub_color=theme.AMBER if harm else None, mark=mark, slot="unseen")
        it = self.items[self.sel]
        p = Panel(c, self.f, pan, app=self.app, key=self.sel, slot="unseen-panel")
        p.title(os.path.basename(it["path"]), "%s · roms/%s" % (human_size(it["size"]), it["system"]))
        p.prose(row(it)[1] + ".", label=_("Why ES can't see it"), color=theme.AMBER if it["kind"] != "unknown" else None,
                lines=3)
        p.label(_("What you can do"), theme.DIM)
        p.lead((_("%s, which ES lists, has the same name: unpacked, the two would be listed as one game. If "
                   "it's the same game, delete the archive; if it's another, rename one of them.") % it["twin"])
                if it.get("twin")
                else _v(self.FIX.get(it["kind"], "")), lines=4)
        if it["kind"] == "wrong" and it.get("to"):
            p.fact(_("Systems that take it"), ", ".join(self.app.system_name(s) for s in it["to"][:self.MOVE_CHOICES]))

    FIX = {"archive": N_("Unpack it here, as after a download: ES then lists the game. Or delete it."),
           "wrong": N_("Move it to a system folder that takes it, or delete it."),
           "unknown": N_("Leave it (it does no harm) or delete it.")}
