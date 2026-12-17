"""Platforms: a compact Spotlight hero for the focused platform (three of its covers, the folder
its games go to, how many are on this box and the room left) over its cards, A to Z, three
across (a mosaic of its covers, the name, "26 of 1,240 here"). A opens its games, Y searches
them, X Actions: Game night, or pick several platforms to download whole (A picks, X downloads
them, Y picks all or none, B stops picking; the hero then sums up the picks)."""
import os
import time

import rommlib
from rommlib import human_size, tr as _, trn as _n
from rbui import pads, theme
from rbui.theme import W
from rbui.draw import scrollbar
from rbui.modals import ActionMenu
from rbui.screens.base import Screen
from rbui.screens.games import GameListScreen, SearchScreen
from rbui.screens.gamenight import GameNightScreen, Scope
from rbui.widgets.grid import (cells, follow, foot_words, frame, head_row, layout, move, rows_of, search_pill,
                               search_pill_width, set_card)
from rbui.widgets.spotlight import collection_art, hero_words, M, set_mark

ART_KEEP = 4                # covers a platform's mosaic shows
ART_ASK = 12                # its first games asked for them (the ones with a cover kept)


def here_counts(app):
    """{platform id: how many of its RomM games are on the box}, by the rule its game list
    ticks them (Library.is_installed: an install record, or a game file by RomM's name), not
    ES's count of the folder (games RomM doesn't have, or ES not reloaded yet). Only a
    platform whose folder holds a game is listed from RomM (game ids kept, nothing more)."""
    lib, out = app.library, {}
    for p in list(app.platforms):
        system = p.get("_system")
        try:
            any_game = bool(system) and any(rommlib.is_game_name(n, system)
                                            for n in os.listdir(os.path.join(rommlib.ROMS_ROOT, system)))
        except OSError:
            any_game = False
        if not any_game or not p.get("rom_count"):
            out[p["id"]] = 0
            continue
        try:
            got = app.api.roms_all(platform_ids=[p["id"]], keep=lambda r, s=system: lib.is_installed(r, s),
                                   fields=("id",))
        except (rommlib.RommError, OSError):
            continue                                   # unknown: its card shows no count
        out[p["id"]] = len(got or [])
    return out


class PlatformArt:
    """A platform's covers for its mosaic and the hero: a few of its first games with a cover,
    asked once a platform (one at a time) and kept for the connection (on the app, so the
    screen opened again shows them at once)."""

    def __init__(self, app):
        self.app = app
        self.busy = False
        self.seen = app.__dict__.setdefault("platform_art", {})      # (conn_gen, platform id) -> [roms]

    def cells(self, p):
        app = self.app
        key = (app.conn_gen, p["id"])
        got = self.seen.get(key)
        if got is not None:
            return got
        if not self.busy:
            self.busy = True
            if len(self.seen) > 400:
                self.seen.clear()

            def done(page):
                self.busy = False
                items = page.get("items") or []
                self.seen[key] = ([r for r in items if r.get("path_cover_small")] or items)[:ART_KEEP]

            def failed(e):
                self.busy = False
                self.seen[key] = []
            app.bg(lambda: app.api.roms(platform_ids=[p["id"]], limit=ART_ASK), done, failed)
        return []


def short_name(p):
    return p.get("display_name") or p["name"]


class PlatformScreen(Screen):
    """The platforms as cards under the focused one's hero."""

    def __init__(self, app):
        super().__init__(app)
        self.sel = 0
        self.top = 0
        self.picking, self.picks = False, set()
        self.art = PlatformArt(app)
        self.rects = {}
        self._free = (0.0, None)
        app.bg(lambda: here_counts(app), lambda n: app.here_count.update(n), lambda e: None)

    def crumbs(self):
        return [_("Platforms"), _("Picking")] if self.picking else [_("Platforms")]

    def lay(self):
        return layout("cards", frame()[2], self.f)

    def action(self, a):
        n = len(self.app.platforms)
        if not n:
            return super().action(a)
        self.sel = max(0, min(self.sel, n - 1))
        lay = self.lay()
        p = self.app.platforms[self.sel]
        if a in ("left", "right", "up", "down", "l1", "r1"):
            to = move(self.sel, a, n, lay.cols, lay.rows)
            if to is not None:
                self.sel = to
        elif self.picking:
            if a == "ok":
                self.picks ^= {p["id"]}
            elif a == "x":
                self.download_picked()
            elif a == "y":
                every = {q["id"] for q in self.app.platforms}
                self.picks = set() if self.picks == every else every
            elif a in ("back", "quit"):
                self.stop_picking()
            else:
                super().action(a)
        elif a == "ok":
            self.app.push(GameListScreen(self.app, short_name(p), platform=p))
        elif a == "y":
            self.search()
        elif a == "x":
            self.app.modal = ActionMenu(self.app, short_name(p), [
                (_("Game night"), _("Roll a game from this platform for tonight"),
                 lambda: self.app.push(GameNightScreen(self.app, Scope.platform(self.app, p)))),
                (_("Pick several platforms"), _("Then {A} picks, {X} downloads them whole, {B} stops"),
                 self.start_picking)])
        else:
            super().action(a)

    def search(self):
        plats = self.app.platforms
        if plats:
            self.app.push(SearchScreen(self.app, platform=plats[max(0, min(self.sel, len(plats) - 1))]))

    def tap(self, i):
        """Touch: a first tap focuses the card, a second opens it (picking: picks it)."""
        if self.sel == i:
            self.action("ok")
        else:
            self.sel = i

    def start_picking(self):
        self.picking, self.picks = True, set()

    def stop_picking(self):
        self.picking, self.picks = False, set()

    def picked(self):
        return [p for p in self.app.platforms if p["id"] in self.picks]

    def download_picked(self):
        plats = self.picked()
        if not plats:
            self.app.toast(_("Pick platforms with {A} first"), theme.AMBER)
            return
        n = len(plats)
        scopes = [(short_name(p), {"platform_ids": [p["id"]]}, p.get("rom_count") or 0) for p in plats]
        self.app.bulk_download(_n("Download {:,} platform?", "Download {:,} platforms?", n).format(n), scopes, whole=True,
                               after=self.stop_picking,
                               what=_("Every game not on this box yet, one platform after another."))

    def hints(self):
        if self.picking:
            return [("A", _("Pick")), ("X", _("Download selected platforms")),
                    ("Y", _("Pick none") if self.picks and len(self.picks) == len(self.app.platforms) else _("Pick all")),
                    ("B", _("Stop picking"))]
        if not self.app.platforms:
            return [("B", _("Back"))]
        # (LB/RB still page here; the bar keeps them for the tabs they are everywhere else)
        return [("A", _("Open")), ("X", pads.ACTIONS), ("Y", _("Search")), ("B", _("Back"))]

    def free(self):
        now = time.time()
        if now - self._free[0] > 1.0:                  # a statvfs a second, not a frame (a share can be slow)
            self._free = (now, rommlib.free_bytes())
        return self._free[1]

    # ---------------------------------------------------------------- drawing

    def foot(self, p):
        here = self.app.here_count.get(p["id"])
        return foot_words(here or 0, p.get("rom_count") or 0, here is not None)

    def draw(self, c):
        app, f = self.app, self.f
        plats = app.platforms
        hero, ty, area = frame()
        self.rects = {}
        if not plats:
            hero_words(c, f, hero, _("Platforms"), body=app.error or (_("No RomM platform maps to a Batocera system")
                                                                     if app.loaded else _("Still loading platforms…")),
                       size="compact")
            return
        self.sel = max(0, min(self.sel, len(plats) - 1))
        p = plats[self.sel]
        if self.picking:
            self.hero_picks(c, hero)
        else:
            self.hero_platform(c, hero, p)
        label = _("Search %s") % short_name(p)
        if search_pill_width(f, label) > 300:
            label = _("Search")
        pill = search_pill(c, f, W - M, ty, label, app, self.search) if not self.picking else None
        head_row(c, f, ty, _("Platforms"), "{:,}".format(len(plats)), _("A to Z"),
                 right=(pill.left - 24) if pill else W - M)
        lay = layout("cards", area, f)
        n = len(plats)
        total = rows_of(n, lay.cols)
        self.top = follow(self.top, self.sel // lay.cols, lay.rows, total)
        in_view = cells(lay, self.top, n)
        for i, r in in_view:
            app.hit(r, lambda i=i: self.tap(i))
            self.rects[i] = r
        for i, r in sorted(in_view, key=lambda x: x[0] == self.sel):     # the focused one last
            q = plats[i]
            set_card(c, app, r, short_name(q), self.art.cells(q), foot=self.foot(q), focused=i == self.sel,
                     slot=("plat", q["id"]), pick=(q["id"] in self.picks) if self.picking else None)
        if total > lay.rows:
            scrollbar(c, (W - 20, area.top, 4, area.height), lay.rows / total, self.top / (total - lay.rows))

    def hero_platform(self, c, hero, p):
        app = self.app
        collection_art(c, app, self.art.cells(p), hero)
        total = p.get("rom_count") or 0
        here = app.here_count.get(p["id"])
        free = self.free()
        free_s = human_size(free) if free else None
        if here is not None:
            words = (_n("{here:,} of {total:,} on this box, {free} free", "{here:,} of {total:,} on this box, {free} free",
                        total).format(here=here, total=total, free=free_s) if free_s else
                     _n("{here:,} of {total:,} on this box", "{here:,} of {total:,} on this box", total).format(
                         here=here, total=total))
            state = (set_mark(here, total), words, None)
        else:
            words = _n("{n:,} game in RomM, {free} free here", "{n:,} games in RomM, {free} free here", total).format(
                n=total, free=free_s) if free_s else _n("{:,} game", "{:,} games", total).format(total)
            state = ("absent", words, None)
        size = p.get("fs_size_bytes")
        facts = [_("%s in RomM") % human_size(size)] if size else []
        hero_words(c, self.f, hero, short_name(p), _("Its games go to roms/%s") % p.get("_system", "?"),
                   facts=facts, state=state, size="compact")

    def hero_picks(self, c, hero):
        """Picking: the picks in the hero: how many platforms, games and GB (RomM's sizes), the room here."""
        plats = self.picked()
        f = self.f
        free = self.free()
        state = ("none", _("%s free") % human_size(free), None) if free else None
        if not plats:
            return hero_words(c, f, hero, _("Pick several platforms"),
                              _("Pick platforms with {A}: every game of each comes down"), state=state,
                              size="compact")
        games = sum(p.get("rom_count") or 0 for p in plats)
        sizes = [p.get("fs_size_bytes") for p in plats]
        what = _n("{n:,} game, {size} from RomM", "{n:,} games, {size} from RomM", games).format(
            n=games, size=human_size(sum(sizes))) if all(sizes) else _n("{:,} game", "{:,} games", games).format(games)
        collection_art(c, self.app, [cl for p in plats[:3] for cl in self.art.cells(p)[:1]], hero)
        hero_words(c, f, hero, _n("%d platform", "%d platforms", len(plats)) % len(plats), what,
                   body=", ".join(short_name(p) for p in plats) + ".", state=state, size="compact")
