"""Replace with RomM's copy, for a game the app didn't download, wherever it's asked for (Games from elsewhere, a game
list, a game's page). The game here is compared with RomM's first (rommlib.same_copy), in the background as a batch
the top bar shows: the same bytes count as downloaded from then on and nothing is fetched; anything else is the
download every game gets, whose confirmation names the files that go."""
import os

import rommlib
from rommlib import human_size, tr as _, trn as _n, N_
from rbui import modals, theme
from rbui.screens.box_data import work_begin, work_end, work_step

COMPARED = N_("Compared first: one that's the same isn't downloaded again")      # what every way in says
NOT_IN_ROMM, TWICE = "none", "twice"            # besides same_copy()'s: RomM doesn't have it; its copy is here already


def by_title_note(roms):
    """A confirmation's word on RomM's games that were matched by title only: another release than the one here."""
    named = sorted({r.get("fs_name") or r.get("name") or "" for r in roms})
    if not named:
        return ""
    return " " + _n("%(n)s game is matched by title only, so RomM's copy is another release: %(games)s.",
                    "%(n)s games are matched by title only, so RomM's copy is another release: %(games)s.", len(named)) % {
        "n": "{:,}".format(len(named)), "games": ", ".join(named)}


class _Stop:
    """What a comparison looks at to stop halfway: the app is closing, Stop comparing was chosen, or the app is on
    another RomM than the one it began with (whose game ids mean other games)."""

    def __init__(self, app):
        self.app, self.gen = app, app.conn_gen

    def moved(self):
        return self.app.conn_gen != self.gen

    def is_set(self):
        return self.moved() or bool((self.app.work or {}).get("stop"))


def comparing(app):
    """The comparison running now (app.work), or None."""
    w = app.work
    return w if w and w["verb"] == "Comparing" else None


def stop(app):
    w = comparing(app)
    if w:
        w["stop"] = True


def _compare(app, api, g, stopped):
    """One game against RomM's (blocking): dict(g, said, why, full (RomM's whole record), pins). One that's the same is taken in."""
    lib = app.library
    # (known by its title only: another file of RomM's may be this very one)
    rom, how = (g["rom"], g.get("how")) if g.get("rom") and g.get("how") != "title" else app.found.ask(g, cancel=stopped)
    full = api.rom(rom["id"]) if rom else None
    if full is None or rommlib.gone(full):
        return dict(g, said=NOT_IN_ROMM)
    if lib.recorded(full["id"]) and not set(lib.paths_for(full, g["system"])) & set(g["files"]):
        return dict(g, said=TWICE, full=full)
    pins = rommlib.pin_files(g["files"])
    got = rommlib.same_copy(g["files"], rommlib.with_listing(api, full, g["system"]), g["system"], cancel=stopped)
    if stopped.is_set():
        raise rommlib.CheckStopped()
    if got.said == rommlib.SAME:
        app.downloader.take_in(full, g["system"], g["files"], got.files)
    return dict(g, said=got.said, why=got.why, full=full, pins=pins, how=how)


def replace_with_romm(app, games, then=None):
    """games: [{"name", "path", "system", "size", "when", "files" (all that's replaced), "rom" and "how": what
    app.found said, when it's known}]. then(): something here changed (a game was taken in)."""
    if not work_begin(app, "Comparing", len(games)):
        return
    api, stopped = app.api, _Stop(app)

    def run():
        out, failed = [], []
        try:
            for n, g in enumerate(games, 1):
                if not work_step(app, n):
                    break
                try:
                    out.append(_compare(app, api, g, stopped))
                except rommlib.CheckStopped:
                    break
                except (rommlib.RommError, OSError) as e:       # one that can't be read or asked for doesn't stop the rest
                    failed.append("%s: %s" % (g["name"], getattr(e, "strerror", None) or e))
        finally:
            work_end(app)
        return out, failed

    def done(res):
        out, failed = res
        if stopped.moved():                                     # (its answers are about the other RomM's games)
            return
        same = [g for g in out if g["said"] == rommlib.SAME]
        taken = {g["full"]["id"] for g in same}
        for g in out:                                           # another version of one of them: RomM's copy is here now
            if g["said"] in (rommlib.OTHER, rommlib.UNTOLD) and g["full"]["id"] in taken:
                g["said"] = TWICE
        for g in same:
            app.onbox_note(g["full"], g["system"])
        if same and then:
            then()
        if failed:
            app.toast(failed[0] + (" " + _n("(and %s more)", "(and %s more)", len(failed) - 1) % "{:,}".format(len(failed) - 1)
                                   if len(failed) > 1 else ""), theme.RED)
        if len(games) == 1:
            return out and _say_one(app, out[0])
        _say_many(app, out, same)
    app.bg(run, done)


def _say_one(app, g):
    name, said = g["name"], g["said"]
    if said == rommlib.SAME:
        app.toast(_("%s is RomM's copy already: it's in Games from RomM now, nothing to download") % name, theme.GREEN)
    elif said == NOT_IN_ROMM:
        app.toast(_("RomM doesn't have %s") % name, theme.AMBER)
    elif said == TWICE:
        app.toast(_("RomM's copy of %(game)s is here too, in Games from RomM. Deleting this one frees %(size)s.") % {
            "game": name, "size": human_size(g["size"])}, theme.AMBER)
    elif app.modal is not None:                     # (something else is being asked: never on top of it)
        app.toast(_("%s was compared: choose Replace with RomM's copy again to download it") % name, theme.AMBER)
    else:
        lead = _("Compared with RomM's copy, this one differs (%s).") if said == rommlib.OTHER else \
            _("It can't be told whether this one is RomM's copy (%s).")
        app.modal = modals.DownloadConfirm(app, g["full"], replace=g["files"], pins=g["pins"],
                                           lead=lead % g["why"] + by_title_note([g["full"]] if g["how"] == "title" else []))


def _say_many(app, out, same):
    todo = [g for g in out if g["said"] in (rommlib.OTHER, rommlib.UNTOLD)]
    left = len(out) - len(same) - len(todo)
    said = [_n("%s was RomM's copy already: it's in Games from RomM now.", "%s were RomM's copies already: they're in Games from RomM now.",
               len(same)) % "{:,}".format(len(same))] if same else []
    if left:
        said.append(_n("%s stays as it is: RomM doesn't have it, or its copy is here already.",
                       "%s stay as they are: RomM doesn't have them, or its copies are here already.", left) % "{:,}".format(left))
    if not todo or app.modal is not None:
        if said:
            app.toast(" ".join(said), theme.GREEN if same else theme.AMBER)
        return
    n, size = len(todo), sum(rommlib.game_bytes(g["full"]) for g in todo)
    said.append(_n("%(n)s differs, or it can't be told: RomM's copy is %(size)s to download. Once it's in, these go: %(names)s. "
                   "Saves are kept.",
                   "%(n)s differ, or it can't be told: RomM's copies are %(size)s to download. Once each is in, its files here go: "
                   "%(names)s. Saves are kept.", n) % {"n": "{:,}".format(n), "size": human_size(size),
                                                       "names": modals.what_goes(
                           [os.path.relpath(f, rommlib.ROMS_ROOT) for g in todo for f in g["files"]], modals.NAMED)}
                + by_title_note(g["full"] for g in todo if g["how"] == "title"))

    def queue():
        for g in todo:
            app.downloader.enqueue(g["full"], g["system"], replace=g["files"], pins=g["pins"], save=False)
        app.downloader.save_queue()

    def queued(_none):
        app.toast_as("queued", _n("Queued %s game", "Queued %s games", n) % "{:,}".format(n) + app.hours_note(),
                     theme.AMBER if app.downloader.hold else theme.GREEN)
        app.space_check()

    def go():                                       # (hundreds, maybe: not on the UI thread)
        app.bg(queue, queued)
    app.modal = modals.Confirm(app, _n("Replace %s game with RomM's copy?", "Replace %s games with RomM's copies?", n) % "{:,}".format(n),
                               " ".join(said), _("Download"), go, danger=True)
