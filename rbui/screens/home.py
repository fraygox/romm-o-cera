"""Home and the platform list."""
import os
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.theme import SR, T, W
from rbui.draw import _fade, card, COVER_BOX, installed_mark, measure, rom_title, rrect, scrollbar, text, tick_box, wrap
from rbui.screens.base import Screen
from rbui.screens.collection import collection_items, CollectionArt, CollectionScreen
from rbui.screens.games import GameListScreen, SearchScreen, more_like
from rbui.screens.versions import versions_entry
from rbui.screens.gamenight import GameNightScreen, Scope
from rbui.screens.backlog import BacklogScreen, MyListScreen
from rbui.modals import ActionMenu, DownloadConfirm, ManageMenu
from rbui.screens.downloads import DownloadsScreen
from rbui.screens.game import GameScreen
from rbui.screens.settings import SettingsScreen
from rbui.screens.box import OnThisBoxScreen
from rbui.screens.music import plural_tracks
from rbui.widgets.chips import pill_row, PILL_H, tag
from rbui.widgets.hero import game_state, game_verb, meta_line, state_line, time_ago
from rbui.widgets.layout import list_head, Panel, split
from rbui.widgets.tiles import collection_card, cover, cover_capacity, mosaic, Shelf, tile_size

# the rail and shelves, the hero panel beside them
HOME_COLUMN, HOME_PANEL = split(702, pygame.Rect(48, 84, W - 96, 558), 24)


class HomeScreen(Screen):
    """A rail of destinations, then shelves of covers: Playing and Backlog from your RomM
    status, Recommended for you, New in RomM, Collections. The panel beside them shows
    whatever has the focus: a game (its verb), a collection, or what's behind a rail pill.
    Focus is a shelf's key ("rail" for the rail), so a shelf turning up above keeps it put."""
    RAIL = [("search", N_("Search"), N_("Find any game across every platform")),
            ("platforms", N_("Platforms"), N_("Browse by console")),
            ("collections", N_("Collections"), N_("Series, Top-N lists and themes")),
            ("downloads", N_("Activity"), N_("Downloads and compressing, as they run")),
            ("installed", N_("On this box"), N_("Your games, space, BIOS files and checks")),
            ("settings", N_("Settings"), N_("Server, controller, downloads, compression"))]
    MUSIC = ("music", N_("Music"), N_("RomM's soundtracks, played here or as your menu music"))     # on the rail once RomM's jukebox holds a track
    RAIL_Y = 84
    Y0, Y1 = 138, 674               # the shelf area, under the rail and above the hint bar
    GAP = 12
    HEAD = 30                       # a shelf's heading, above its covers
    LIST_MAX = 60                   # a RomM list's first page: what a shelf shows

    def __init__(self, app):
        super().__init__(app)
        self.focus = None           # None: the first shelf (the rail until one has games)
        self.rail_i = 0
        self.cols = {}              # shelf key -> the focused tile in it
        self.top = 0                # the first shelf shown
        self.shelf_of = {}          # shelf key -> its tiles.Shelf (keeps its scroll)
        self.free = None
        self.on_box = 0
        self.lists = {}             # "playing"/"backlog" -> {items, total}; [] items when unsupported
        self.colls = None           # collection items (rbui.screens.collection.item), by name
        self.art = CollectionArt(app)   # what their cards show
        self.played = {}            # rom id -> rommlib.played_here(...) (None: not on the box)
        self.rail_rects = []
        self._busy = set()
        self._retry = set()         # keys whose fetch failed: asked again on the next enter
        self.gen = app.conn_gen     # the connection the cached shelves came from

    def nav_key(self):
        return self.focus, self.rail_i, tuple(sorted(self.cols.items()))

    def set_rail(self):
        """Music joins the rail when RomM has soundtracks, at its end: the other pills stay
        where they are. The pill that had the focus keeps it."""
        base = HomeScreen.RAIL
        want = base + [self.MUSIC] if self.app.music_total else base
        if len(want) != len(self.RAIL):
            key = self.RAIL[min(self.rail_i, len(self.RAIL) - 1)][0]
            self.RAIL = want
            self.rail_i = next((i for i, r in enumerate(want) if r[0] == key), 0)

    # ---------------------------------------------------------------- data

    def load_recs(self):
        """Recommended for you, asked once a session. Nothing to show (nothing to
        recommend yet, a RomM before 5.4, or an error) hides the shelf:
        never a message at start."""
        app = self.app
        if app.recs is not None or not app.platforms:
            return
        app.recs = []
        gen = app.conn_gen

        def done(items):
            if gen != app.conn_gen:
                return
            app.recs = [(x["rom"], rommlib.recommendation_why(x),
                         x["seed_rom_name"].strip() if isinstance(x.get("seed_rom_name"), str) else "")
                        for x in items or [] if app.system_for(x["rom"])]
            if not app.recs:
                rommlib.log("recommendations: %s" % ("none from RomM yet" if items is not None else
                                                     "this RomM has none (no /api/recommendations)"))
        app.bg(lambda: app.api.recommendations(50), done, lambda e: None)

    def _once(self, key, fn, done, failed=None):
        """fn in the background, once (until done/failed clears the key)."""
        if key in self._busy:
            return
        self._busy.add(key)
        busy, gen = self._busy, self.gen

        def ok(r):
            busy.discard(key)
            if gen == self.gen == self.app.conn_gen:
                done(r)

        def err(e):
            busy.discard(key)
            if gen == self.gen == self.app.conn_gen:
                self._retry.add(key)
                (failed or (lambda e: None))(e)
        self.app.bg(fn, ok, err)

    def follow_connection(self):
        """After a reconnect (another server or user), forget the old one's shelves."""
        if self.gen == self.app.conn_gen:
            return
        self.gen = self.app.conn_gen
        self.lists, self.colls, self.recent = {}, None, None
        self.played, self.cols, self.shelf_of = {}, {}, {}
        self._busy, self._retry = set(), set()
        self.focus, self.top = None, 0

    def retry_failed(self):
        """Fetches that failed are asked again (their empty stand-ins dropped)."""
        for key in self._retry:
            if key in ("playing", "backlog"):
                self.lists.pop(key, None)
            elif key == "colls":
                self.colls = None
            elif key == "recent":
                self.recent = None
        self._retry = set()

    def load(self):
        """Everything the shelves show, each asked once when the platforms are in."""
        app = self.app
        self.follow_connection()
        self.load_recs()
        if not app.platforms:
            return
        pids = [p["id"] for p in app.platforms]
        for name in ("playing", "backlog"):
            if name not in self.lists:
                def got(page, name=name):
                    # a RomM that ignores the status filter can't list it: no shelf
                    self.lists[name] = {"items": [] if page["filtered"] else page["items"], "total": page["total"]}
                self._once(name, lambda name=name: app.api.user_list(name, limit=self.LIST_MAX, platform_ids=pids),
                           got, lambda e, name=name: self.lists.__setitem__(name, {"items": [], "total": 0}))
        self.load_recent()
        if self.colls is None:
            self._once("colls", app.api.collections, self._got_colls, lambda e: setattr(self, "colls", []))

    def _got_colls(self, cols):
        self.colls = sorted(collection_items(cols or []), key=lambda c: c["full"].lower())

    recent = None

    def load_recent(self):
        if self.recent is not None:
            return
        app = self.app
        p = {"limit": 24, "offset": 0, "order_by": "id", "order_dir": "desc",
             "with_char_index": "false", "with_filter_values": "false", "with_rom_id_index": "false",
             "platform_ids": [pl["id"] for pl in app.platforms]}
        self._once("recent", lambda: app.api.get("/api/roms", p).get("items", []),
                   lambda items: setattr(self, "recent", items), lambda e: setattr(self, "recent", []))

    def want_played(self, rom):
        """How much the focused game was played here (EmulationStation), asked once."""
        rid = rom["id"]
        system = self.app.system_for(rom)
        if rid in self.played or not system or self.app.rom_status(rom)[0] != "installed":
            return
        lib = self.app.library
        self._once(("played", rid), lambda: rommlib.played_here(lib, rom, system),
                   lambda r: self.played.__setitem__(rid, r), lambda e: self.played.__setitem__(rid, None))

    def enter(self):
        try:
            st = os.statvfs(rommlib.ROMS_ROOT)
            self.free = st.f_bavail * st.f_frsize
        except OSError:
            self.free = None
        try:
            self.on_box = len(self.app.library.snapshot())
        except Exception:                          # noqa: BLE001 — a glance, never an error
            self.on_box = 0
        self.played = {}                           # back from a game list: installs may have changed
        self.set_rail()
        self.follow_connection()
        self.retry_failed()

    # ---------------------------------------------------------------- shelves

    def per_shelf(self):
        """Covers a shelf shows at once: seven, or five bigger ones when this box can't keep
        about four shelves of seven covers in memory (a 4K screen on a small box)."""
        return 7 if cover_capacity() >= 36 else 5

    def tile(self):
        return tile_size(HOME_COLUMN.width, self.per_shelf(), self.GAP)

    def y0(self):
        """The shelves' top: under the rail, whose pills grow with the text."""
        return self.Y0 + T(PILL_H) - PILL_H

    def pitch(self):
        return T(self.HEAD) + self.tile()[1] + 14

    def shelves(self):
        """The shelves that have something: [(key, heading, note, items)]; Collections' items
        are collection dicts, the rest roms."""
        app = self.app
        out = []
        playing = self.lists.get("playing") or {}
        if playing.get("items"):
            n = max(playing["total"], len(playing["items"]))
            marked = _n("{:,} marked in RomM", "{:,} marked in RomM", n).format(n)  # i18n: how many games you marked Now Playing in RomM
            out.append(("playing", _("Playing"), marked,
                        playing["items"]))
        recs = app.recs or []
        if recs:
            seeds = list(dict.fromkeys(s for __, ___, s in recs if s))
            if len(seeds) > 2:
                note = _("Because you played {a} and {b} and more").format(a=seeds[0], b=seeds[1])
            elif len(seeds) == 2:
                note = _("Because you played {a} and {b}").format(a=seeds[0], b=seeds[1])
            elif seeds:
                note = _("Because you played %s") % seeds[0]
            else:
                note = _("Highly rated in your library")
            out.append(("recommended", _("Recommended for you"), note, [r for r, __, ___ in recs]))
        if self.recent and app.platforms:
            games, platforms = sum(p["rom_count"] for p in app.platforms), len(app.platforms)
            out.append(("new", _("New in RomM"), _n("{:,} game", "{:,} games", games).format(games) + " · " +
                        _n("%d platform", "%d platforms", platforms) % platforms, self.recent))
        backlog = self.lists.get("backlog") or {}
        if backlog.get("items"):
            items = backlog["items"]
            here = [r for r in items if app.rom_status(r)[0] == "installed"]
            fetch = sum(r.get("fs_size_bytes") or 0 for r in items if r not in here)
            n = max(backlog["total"], len(items))
            note = [_n("%d game", "%d games", n) % n] + ([_("%d on this box") % len(here)] if here else []) + \
                ([_("%s to download") % human_size(fetch)] if fetch else [])
            out.append(("backlog", _("Backlog"), " · ".join(note), items))
        if self.colls:
            out.append(("collections", _("Collections"), _("{:,} in RomM").format(len(self.colls)), self.colls))
        return out

    def focused(self):
        """(key, shelf or None, item or None): what has the focus now. key is "rail" or a
        shelf's key; the focus falls back to the first shelf (or the rail) when its shelf
        is gone."""
        shelves = self.shelves()
        keys = [s[0] for s in shelves]
        key = self.focus
        if key != "rail" and key not in keys:
            key = keys[0] if keys else "rail"
        if key == "rail":
            self.rail_i = max(0, min(self.rail_i, len(self.RAIL) - 1))
            return "rail", None, self.RAIL[self.rail_i]
        shelf = shelves[keys.index(key)]
        i = self.cols[key] = max(0, min(self.cols.get(key, 0), len(shelf[3]) - 1))
        return key, shelf, shelf[3][i]

    def focus_shelf(self, key, i=None):
        self.focus = key
        if i is not None:
            if key == "rail":
                self.rail_i = i
            else:
                self.cols[key] = i

    # ---------------------------------------------------------------- input

    def hints(self):
        key, shelf, it = self.focused()
        if shelf and key != "collections":
            return [("A", _("Open")), ("X", pads.ACTIONS), ("Y", _("Game night")), ("B", _("Exit"))]
        return [("A", _("Open")), ("Y", _("Game night")), ("B", _("Exit"))]

    def action(self, a):
        if a == "y":
            return self.game_night()
        if a == "back":
            return self.app.request_quit()
        key, shelf, it = self.focused()
        rows = ["rail"] + [s[0] for s in self.shelves()]
        row = rows.index(key)
        if a in ("up", "down"):
            self.focus = rows[max(0, min(len(rows) - 1, row + (1 if a == "down" else -1)))]
        elif a in ("left", "right", "l1", "r1"):
            step = (1 if a in ("right", "r1") else -1) * (1 if a in ("left", "right") else self.per_shelf())
            self.focus = key
            if key == "rail":
                self.rail_i = max(0, min(len(self.RAIL) - 1, self.rail_i + step))
            else:
                self.cols[key] = max(0, min(len(shelf[3]) - 1, self.cols[key] + step))
        elif a == "ok":
            if key == "rail":
                self.open_rail(it[0])
            elif key == "collections":
                self.open_collection(it)
            else:
                self.open_game(it, key)
        elif a == "x" and shelf and key != "collections":
            self.game_actions(it, shelf)

    def tap_tile(self, key, i):
        """Touch: a first tap focuses the tile, a second acts on it."""
        if self.focused()[0] == key and self.cols.get(key) == i:
            self.action("ok")
        else:
            self.focus_shelf(key, i)

    def tap_rail(self, i):
        self.focus_shelf("rail", i)
        self.action("ok")

    def open_game(self, rom, key=None):
        """A on a game: its page (left/right there step along its shelf)."""
        self.open_page(rom, key)

    def open_page(self, rom, key=None):
        why = next((w for r, w, _ in self.app.recs or [] if r["id"] == rom["id"] and w), None)
        self.app.push(GameScreen(self.app, rom, why=why, source=ShelfSource(self, key) if key else None))

    def open_collection(self, coll):
        self.app.push(GameListScreen(self.app, coll["full"], collection=coll, group=coll.get("group"),
                                     whole=coll["count"] <= GameListScreen.HOLD_MAX))

    def open_shelf(self, key):
        """The shelf as a full list: New in RomM is the Recently added list."""
        app = self.app
        if key == "recommended":
            return self.open_recs()
        if key == "new":
            return app.push(GameListScreen(app, _("Recently added"), order_by="id_desc"))
        if key == "backlog":
            return app.push(BacklogScreen(app))
        app.push(MyListScreen(app, "playing"))

    def game_actions(self, rom, shelf):
        """X on a game: what the list's menus offer for it, its page, and its shelf as a list."""
        app = self.app
        key, heading = shelf[0], shelf[1]
        name = rom_title(rom)
        more = [(_("Open the game page"), _("Facts, screenshots and your RomM notes"), lambda: self.open_page(rom, key)),
                (_("More like this"), name, lambda: more_like(app, rom)),
                *versions_entry(app, rom, lambda r: app.push(GameScreen(app, r))),
                (_("See the whole shelf"), heading, lambda: self.open_shelf(key))]
        if app.rom_status(rom)[0] == "installed":
            m = ManageMenu(app, rom)
            m.entries += [None] + more
        else:
            dl = game_verb(app, rom)
            m = ActionMenu(app, name, [(dl["label"], dl.get("detail", ""),
                                        (lambda: setattr(app, "modal", DownloadConfirm(app, rom)))
                                        if dl["kind"] == "go" else None)] + more)
        app.modal = m

    def open_rail(self, key):
        app = self.app
        if key == "settings":
            app.push(SettingsScreen(app))
        elif key == "installed":
            app.push(OnThisBoxScreen(app))
        elif key == "downloads":
            app.push(DownloadsScreen(app))
        elif key == "music":
            app.open_jukebox()
        elif not app.platforms:
            app.load_platforms()
            msg = app.error or (_("No RomM platform maps to a Batocera system")
                                if app.loaded else _("Still loading platforms…"))
            app.toast(msg, theme.AMBER)
        elif key == "search":
            app.push(SearchScreen(app))
        elif key == "platforms":
            app.push(PlatformScreen(app))
        elif key == "collections":
            app.push(CollectionScreen(app))

    def open_recs(self):
        app = self.app
        app.push(GameListScreen(app, _("Recommended for you"), static=[rec[0] for rec in app.recs],
                                why={rom["id"]: why for rom, why, __ in app.recs if why},
                                crumb=N_("Recommended for you")))

    def game_night(self):
        """Y: Game night, rolling from the whole library."""
        app = self.app
        if not app.platforms:
            app.toast(app.error or _("Still loading platforms…"), theme.AMBER)
            return
        app.push(GameNightScreen(app, Scope.library(app)))

    # ---------------------------------------------------------------- drawing

    def draw(self, c):
        self.load()
        key, shelf, it = self.focused()
        self.draw_rail(c, key)
        self.draw_shelves(c, key)
        self.draw_panel(c, key, shelf, it)

    def draw_rail(self, c, key):
        n = self.app.downloader.active_count()
        self.set_rail()                            # (RomM's jukebox total arrives after Home opens)
        labels = [_v(label) + (" · {:,}".format(n) if k == "downloads" and n else "") for k, label, sub in self.RAIL]
        self.rail_rects = pill_row(c, self.f.body, labels, HOME_COLUMN.left, HOME_COLUMN.right, self.RAIL_Y,
                                   focus=self.rail_i if key == "rail" else None, app=self.app, on_tap=self.tap_rail)

    def draw_shelves(self, c, key):
        app, col = self.app, HOME_COLUMN
        shelves = self.shelves()
        if not shelves:
            msg = ("" if app.error else _("Loading…")) if not app.platforms else \
                _("Loading…") if self.recent is None else _("Nothing new in RomM yet.")
            text(c, self.f.body, msg, (col.left, self.y0() + 4), theme.DIM)
            return
        pitch, y0 = self.pitch(), self.y0()
        vis = max(1, (self.Y1 - y0) // pitch)                  # whole shelves on screen; the next peeks
        keys = [s[0] for s in shelves]
        if key in keys:
            row = keys.index(key)
            self.top = max(row - vis + 1, min(self.top, row))
        self.top = max(0, min(self.top, len(shelves) - 1))
        area = pygame.Rect(col.left - 8, y0, col.width + 16, self.Y1 - y0)
        old = c.get_clip()
        c.set_clip(SR(area).clip(old))
        tw, th = self.tile()
        y = y0
        for k in range(self.top, len(shelves)):
            if y >= self.Y1:
                break
            skey, heading, note, items = shelves[k]
            on = skey == key
            cards = skey == "collections"
            list_head(c, self.f, pygame.Rect(col.left - 8, y - 6, col.width + 16, T(self.HEAD)), heading, note,
                      color=theme.TEXT if on else theme.DIM)
            sh = self.shelf_of.setdefault(skey, Shelf((tw, th), self.GAP, "bottom" if cards else "top"))
            sh.tile = ((col.width - self.GAP) // 2, th) if cards else (tw, th)
            sh.draw(c, app, items, col.left, col.right, y + T(self.HEAD), self.cols.get(skey, 0) if on else None,
                    tile=self.draw_card if cards else None,
                    on_tap=lambda i, k=skey: self.tap_tile(k, i), clip=area)
            y += pitch
        c.set_clip(old)
        if y > self.Y1:                                        # the next shelf peeks: fade it out
            _fade(c, theme.BG, SR(pygame.Rect(area.left, self.Y1 - 44, area.width, 44)), "bottom")

    def draw_card(self, c, coll, rect, on):
        return collection_card(c, self.app, coll["full"], self.art.cells(coll), rect, on,
                               sub=_n("{:,} game", "{:,} games", coll["count"]).format(coll["count"]))

    def draw_panel(self, c, key, shelf, it):
        app = self.app
        p = Panel(c, self.f, HOME_PANEL, app=app, key=(key, it.get("id") if isinstance(it, dict) else it),
                  slot="home-panel")
        u = rommlib.display_url(app.cfg["url"]) or _("No server set")
        insecure = u.lower().startswith("http://")
        p.foot(_("%s free on this box") % human_size(self.free) if self.free is not None else "",
               right=u if insecure else u.split("://")[-1], right_color=theme.AMBER if insecure else theme.FAINT)
        if not app.platforms:
            if app.error:
                p.title(_("Can't reach RomM"), sub=u, sub_color=theme.FAINT)
                p.prose(app.error, color=theme.RED, lines=4, line_h=24)
                p.line(_("Check Settings, then select any item to retry."), theme.FAINT)
            else:
                p.title(_("Loading…"))
        elif key == "rail":
            self.panel_rail(p, it)
        elif key == "collections":
            self.panel_collection(p, it)
        else:
            self.panel_game(p, key, it)

    def rail_rows(self, key):
        """A glance at what's behind a rail pill: [(name, value)]."""
        app = self.app
        if key == "search":
            total = sum(p["rom_count"] for p in app.platforms)
            return [(_("Across every platform"), _n("{:,} games", "{:,} games", total).format(total)),
                    (_("Platforms"), "{:,}".format(len(app.platforms)))]
        if key == "platforms":
            return [(p.get("display_name") or p["name"], "{:,}".format(p["rom_count"]))
                    for p in sorted(app.platforms, key=lambda p: -p["rom_count"])]
        if key == "collections":
            if self.colls is None:
                return [(_("Loading…"), "")]
            return [(cl["full"], "{:,}".format(cl["count"])) for cl in self.colls] or \
                [(_("No collections in RomM yet"), "")]
        if key == "downloads":
            jobs = [j for j in app.downloader.jobs if j.active]
            return [(j.name, j.state) for j in jobs] or [(_("Nothing downloading right now"), "")]
        if key == "music":
            st = rommlib.music_status()
            return [(_("Menu music"), _("On") if app.cfg["menu_music"] else _("Off")),
                    (_("In the menus"), plural_tracks(st["tracks"]) + (" · " + human_size(st["bytes"]) if st["tracks"] else "")),
                    (_("In RomM"), plural_tracks(app.music_total or 0))]
        if key == "installed":
            return [(_("Games from RomM"), "{:,}".format(self.on_box)),
                    (_("Free space"), human_size(self.free) if self.free is not None else "?")]
        if key == "settings":
            u = rommlib.display_url(app.cfg["url"]) or _("No server set")
            known = theme.THEMES.get(app.cfg.get("theme"))
            return [(_("Server"), u.split("://")[-1]),
                    (_("Theme"), _v(known[0]) if known else app.cfg.get("theme") or _("Default"))]
        return []

    def panel_rail(self, p, it):
        key, label, sub = it
        p.title(_v(label), sub=_v(sub))
        for name, value in self.rail_rows(key):
            if p.room() < T(38):
                break
            p.pair(name, value, theme.FAINT, theme.DIM)
            p.rule()

    def panel_collection(self, p, coll):
        p.verb(_("Open the collection"), "go", fn=lambda: self.action("ok"))
        mh = max(100, min(300, p.room() - T(110)))
        mw = mh * 232 // 300
        mosaic(p.c, self.app, self.art.cells(coll), (p.x + (p.w - mw) // 2, p.y, mw, mh))
        p.space(mh + 16)
        p.title(coll["full"], sub=_n("{:,} game", "{:,} games", coll["count"]).format(coll["count"]), center=True)

    def status_line(self, key, rom):
        """Your RomM status of the game, how recently it was played here, else RomM's reason
        for recommending it."""
        st = rommlib.user_status(rom)
        label = {"playing": _("Playing"), "backlog": _("On your backlog")}.get(key) or st["label"] or \
            (_("Playing") if st["now_playing"] else _("On your backlog") if st["backlogged"] else "")    # i18n: your status for a game in RomM: Playing is RomM's Now Playing, On your backlog its Backlogged
        parts = [label] if label else []
        here = self.played.get(rom["id"])
        if here and here.get("last_played"):
            parts.append(_("played here %s") % time_ago(here["last_played"]))
        if not parts and key == "recommended":
            return next((w for r, w, __ in self.app.recs or [] if r["id"] == rom["id"] and w), "")
        return " · ".join(parts)

    def panel_game(self, p, key, rom):
        app = self.app
        self.want_played(rom)
        vr = p.reserve(lambda: self.open_page(rom, key))           # where the game stands; A (or a tap): its page
        state_line(p.c, self.f, vr, *game_state(app, rom))
        ch = max(120, min(COVER_BOX[1], p.room() - T(162)))     # leaves a line of title, meta, status, 2 of summary
        cw = ch * 3 // 4
        cover(p.c, app, rom, (p.x + (p.w - cw) // 2, p.y, cw, ch), fit=True)
        p.space(ch + 14)
        p.title(rom_title(rom), sub=meta_line(app, rom, players=False), center=True)
        p.y -= 8
        status = self.status_line(key, rom)
        if status:
            p.line(status, theme.ACCENT_HI, self.f.cond, center=True)
        summary = rom.get("summary") or ""
        if summary and p.room() >= T(22):
            p.space(4)
            p.prose(summary, color=theme.FAINT, line_h=20)


class ShelfSource:
    """A Home shelf as a game page's source: left/right on the page step along the shelf, and
    the shelf's focus follows (GameScreen.step reads sel, listed(), page_rom(i), why)."""

    def __init__(self, home, key):
        self.home, self.key = home, key

    @property
    def sel(self):
        return self.home.cols.get(self.key, 0)

    @sel.setter
    def sel(self, i):
        self.home.focus_shelf(self.key, i)

    @property
    def why(self):
        return {r["id"]: w for r, w, _ in self.home.app.recs or [] if w} if self.key == "recommended" else {}

    def listed(self):
        return next((s[3] for s in self.home.shelves() if s[0] == self.key), [])

    def page_rom(self, i):
        items = self.listed()
        return items[i] if 0 <= i < len(items) else None

    def game_night(self):
        self.home.game_night()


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


class PlatformScreen(Screen):
    """The platforms as tiles. X Actions: Game night, or pick several platforms to download
    whole (A picks, X downloads them, Y picks all or none, B stops picking)."""
    COLS, CW, CH, GAP = 4, 284, 98, 14

    def __init__(self, app):
        super().__init__(app)
        self.sel = 0
        self.scroll = 0
        self.picking, self.picks = False, set()
        app.bg(lambda: here_counts(app), lambda n: app.here_count.update(n), lambda e: None)

    def crumbs(self):
        return [_("Platforms"), _("Picking")] if self.picking else [_("Platforms")]

    def action(self, a):
        n = len(self.app.platforms)
        if not n:
            return super().action(a)
        moves = {"left": -1, "right": 1, "up": -self.COLS, "down": self.COLS,
                 "l1": -self.COLS * 4, "r1": self.COLS * 4}
        p = self.app.platforms[self.sel]
        if a in moves:
            self.sel = max(0, min(n - 1, self.sel + moves[a]))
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
            self.app.push(GameListScreen(self.app, p.get("display_name") or p["name"], platform=p))
        elif a == "y":
            self.app.push(SearchScreen(self.app, platform=p))
        elif a == "x":
            self.app.modal = ActionMenu(self.app, p.get("display_name") or p["name"], [
                (_("Game night"), _("Roll a game from this platform for tonight"),
                 lambda: self.app.push(GameNightScreen(self.app, Scope.platform(self.app, p)))),
                (_("Pick several platforms"), _("Then {A} picks, {X} downloads them whole, {B} stops"),
                 self.start_picking)])
        else:
            super().action(a)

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
        scopes = [(p.get("display_name") or p["name"], {"platform_ids": [p["id"]]}, p.get("rom_count") or 0)
                  for p in plats]
        self.app.bulk_download(_n("Download {:,} platform?", "Download {:,} platforms?", n).format(n), scopes, whole=True,
                               after=self.stop_picking,
                               what=_("Every game not on this box yet, one platform after another."))

    def hints(self):
        if self.picking:
            return [("A", _("Pick")), ("X", _("Download selected platforms")),
                    ("Y", _("Pick none") if self.picks and len(self.picks) == len(self.app.platforms) else _("Pick all")),
                    ("B", _("Stop picking"))]
        return [("A", _("Open")), ("X", pads.ACTIONS), ("Y", _("Search platform")), ("L", _("Page up")),
                ("R", _("Page down")), ("B", _("Back"))]

    def draw(self, c):
        plats = self.app.platforms
        x0, y0 = 48, 88
        rows_vis = 4 if self.picking else 5          # picking: the picks' total under them
        row = self.sel // self.COLS
        if row < self.scroll:
            self.scroll = row
        elif row >= self.scroll + rows_vis:
            self.scroll = row - rows_vis + 1
        for i, p in enumerate(plats):
            r_i, c_i = divmod(i, self.COLS)
            if not (self.scroll <= r_i < self.scroll + rows_vis):
                continue
            r = pygame.Rect(x0 + c_i * (self.CW + self.GAP),
                            y0 + (r_i - self.scroll) * (self.CH + self.GAP), self.CW, self.CH)
            self.app.hit(r, lambda i=i: self.tap_now(i))
            on = i == self.sel
            card(c, r, on, 14)
            name = p.get("display_name") or p["name"]
            lines = wrap(self.f.h3, name, r.width - 36, 2)
            for k, ln in enumerate(lines):
                text(c, self.f.h3, ln, (r.left + 18, r.top + 14 + k * 24), theme.TEXT if on else theme.DIM)
            gx = r.left + 18
            if self.picking:                             # the tick box before the count: the name keeps its room
                tick_box(c, (gx + 9, r.bottom - 19), p["id"] in self.picks)
                gx += 28
            games = _n("{:,} game", "{:,} games", p["rom_count"]).format(p["rom_count"])
            here = self.app.here_count.get(p["id"])
            hx = gx + measure(self.f.small, games) + 16
            # what's on the box comes before the folder: "games", then the count, then the tag
            used = (hx + 11 + measure(self.f.small, "{:,}".format(here)) if here else
                    gx + measure(self.f.small, games)) + 10
            room = r.right - 14
            size = p.get("fs_size_bytes")
            # picking: RomM's size for it where the folder was (RomM 5.4 says it; an older one doesn't)
            tags = ([human_size(size)] if size else []) if self.picking else ["roms/" + p["_system"], p["_system"]]
            for label in tags:                                      # it gives way, never "games"
                if used + measure(self.f.tiny, label) + 12 <= room:
                    room = tag(c, self.f.tiny, label, (r.right - 14, r.bottom - 30), "topright").left - 10
                    break
            text(c, self.f.small, games, (gx, r.bottom - 28), theme.DIM if on else theme.FAINT)
            if here and hx + 11 + measure(self.f.small, "{:,}".format(here)) <= room:
                installed_mark(c, (hx, r.bottom - 19), 7)     # its games on the box, as its list ticks them
                text(c, self.f.small, "{:,}".format(here), (hx + 11, r.bottom - 28), theme.GREEN)
        if self.picking:
            self.draw_picked(c, pygame.Rect(x0, y0 + rows_vis * (self.CH + self.GAP) + 4,
                                            self.COLS * (self.CW + self.GAP) - self.GAP, 60))
        # scrollbar
        total_rows = (len(plats) + self.COLS - 1) // self.COLS
        if total_rows > rows_vis:
            scrollbar(c, (W - 20, y0, 4, rows_vis * (self.CH + self.GAP) - self.GAP), rows_vis / total_rows,
                      self.scroll / (total_rows - rows_vis))

    def draw_picked(self, c, r):
        """The picks in one line: how many platforms, games and GB (RomM's sizes), and the room here."""
        rrect(c, theme.PANEL_HI, r, 14)
        plats = self.picked()
        f = self.f
        if not plats:
            text(c, f.body, _("Pick platforms with {A}: every game of each comes down"), (r.left + 22, r.centery),
                 theme.DIM, "midleft", maxw=r.width - 44)
            return
        games = sum(p.get("rom_count") or 0 for p in plats)
        sizes = [p.get("fs_size_bytes") for p in plats]
        lead = text(c, f.h3, _n("%d platform", "%d platforms", len(plats)) % len(plats),
                    (r.left + 22, r.centery), theme.TEXT, "midleft")
        now = time.time()
        if now - getattr(self, "_free_at", 0) > 1.0:          # a statvfs a second, not a frame (a share can be slow)
            self._free, self._free_at = rommlib.free_bytes(), now
        free = text(c, f.body, _("%s free") % human_size(self._free), (r.right - 22, r.centery),
                    theme.DIM, "midright")
        what = _n("{n:,} game, {size} from RomM", "{n:,} games, {size} from RomM", games).format(
            n=games, size=human_size(sum(sizes))) if all(sizes) else _n("{:,} game", "{:,} games", games).format(games)
        text(c, f.body, what, (lead.right + 20, r.centery), theme.DIM, "midleft",
             maxw=max(0, free.left - lead.right - 40))
