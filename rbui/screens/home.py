"""Home and the platform list."""
import os
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import draw, pads, theme
from rbui.theme import T, W
from rbui.draw import card, fit_line, installed_mark, measure, rom_title, rrect, scrollbar, text, tick_box, wrap
from rbui.screens.base import Screen
from rbui.screens.collection import collection_items, CollectionArt, CollectionScreen, shown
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
from rbui.widgets.chips import tag
from rbui.widgets.hero import game_verb, time_ago
from rbui.widgets.spotlight import (a_verb, card_keeps_kind, shelf_message, art_rect, card_rects, collection_art, door_card, fact_table, game_art,
                                    game_facts, game_lead, game_mark, game_meta, here_count, here_sentence, hero_rect,
                                    HERO_H, hero_words, M, PIN, PLACE_H, placeholder_shelf, even_places_row, set_mark,
                                    see_all_tile, shelf_slots, shot_strip, spot_card, SpotShelf, tab_row,
                                    TILE)
from rbui.widgets.tiles import cover_tile

TAB_STEP = 40               # from the tab row's top to the shelf's (grows with the text)
SHELF_GAP = 18              # under the hero, and between the shelf and the places row


class HomeScreen(Screen):
    """Spotlight: a hero showing whatever has the focus over tabs (Playing, For you, New in RomM,
    Backlog, Collections: LB/RB), one shelf of the tab's covers (a See all tile when there are
    more; a short Playing shelf runs on into the backlog), and the places row (Search,
    Platforms, Game night, Activity, On this box, Settings, Music when RomM has soundtracks):
    down from the shelf. A plays a game that's on the box and opens one that isn't; X: its
    Actions; Y: Game night; B: exit. The focus is a tab's slot (self.tab, self.cols) or a
    place (self.rail_i, on_rail); a tab chosen by nothing yet (tab None) is the first that has
    something (or is still loading), fixed once you move."""
    TABS = [("playing", N_("Playing")), ("recommended", N_("For you")), ("new", N_("New in RomM")),
            ("backlog", N_("Backlog")), ("collections", N_("Collections"))]
    RAIL = [("search", N_("Search"), N_("Find any game across every platform")),
            ("platforms", N_("Platforms"), N_("Browse by console")),
            ("gamenight", N_("Game night"), N_("Roll a game for tonight from the whole library")),
            ("downloads", N_("Activity"), N_("Downloads and compressing, as they run")),
            ("installed", N_("On this box"), N_("Your games, space, BIOS files and checks")),
            ("settings", N_("Settings"), N_("Server, controller, downloads, compression"))]
    MUSIC = ("music", N_("Music"), N_("RomM's soundtracks, played here or as your menu music"))     # on the row once RomM's jukebox holds a track
    LIST_MAX = 60                   # a RomM list's first page: what a shelf holds
    DETAIL_WAIT = 0.25              # seconds a game keeps the focus before its whole record is asked
    COLL_WAIT = 0.4                 # ...and a collection before its games are
    COLLS_KEPT = 12                 # collections whose games stay in memory
    COLL_CARDS = 3                  # collections on the tab; the last card opens them all

    def __init__(self, app):
        super().__init__(app)
        self.tab = None             # the tab chosen (None: the first that has something)
        self.on_rail = False        # the focus is on the places row
        self.rail_i = 0
        self.cols = {}              # tab -> the focused slot in it
        self.shelf_of = {}          # tab -> its SpotShelf (the rects it drew)
        self.rail_rects, self.tab_rects, self.thumbs = [], {}, []
        self.free = None
        self.on_box = 0
        self.here_ids = set()       # ids of the games this app put on the box (collections' counts)
        self.lists = {}             # "playing"/"backlog" -> {items, total, filtered}
        self.colls = None           # collection items (rbui.screens.collection.item), by name
        self.recent = None          # New in RomM: the newest games
        self.failed = {}            # tab -> why its fetch failed (the error state, not the empty one)
        self.art = CollectionArt(app)   # what collection cards show
        self.coll_box = {}          # (param, id) -> {"here", "roms", "rest", "plats"}
        self.opened = []            # [(param, id)] opened lately on this box, newest first
        self._order = (None, [])    # coll_order's last answer and what it was made from
        self._box_at = None         # when count_box last looked
        self.played = {}            # rom id -> rommlib.played_here(...) (None: not on the box)
        self.shown_shot = {}        # rom id -> the screenshot the hero shows
        self.me = None              # your RomM user: notes' owner, RetroAchievements
        self.focus_since = (None, 0.0)
        self.pending_at = None      # when a debounced ask is due (the headless drivers wait on it)
        self._busy = set()
        self._retry = set()         # keys whose fetch failed: asked again on the next enter
        self.gen = app.conn_gen     # the connection the cached tabs came from

    # ---------------------------------------------------------------- the focus

    @property
    def focus(self):
        return "rail" if self.on_rail else self.current_tab()

    @focus.setter
    def focus(self, key):
        """None: back to the start (the first tab with something, its first slot)."""
        if key is None:
            self.tab, self.on_rail, self.cols, self.rail_i = None, False, {}, 0
        elif key == "rail":
            self.on_rail = True
        else:
            self.tab, self.on_rail = key, False

    def nav_key(self):
        return self.focus, self.rail_i, tuple(sorted(self.cols.items()))

    def set_rail(self):
        """Music joins the places row when RomM has soundtracks, at its end: the other pills stay
        where they are. The pill that had the focus keeps it."""
        base = HomeScreen.RAIL
        want = base + [self.MUSIC] if self.app.music_total else base
        if len(want) != len(self.RAIL):
            key = self.RAIL[min(self.rail_i, len(self.RAIL) - 1)][0]
            self.RAIL = want
            self.rail_i = next((i for i, r in enumerate(want) if r[0] == key), 0)

    # ---------------------------------------------------------------- data

    def load_recs(self):
        """Recommended for you, asked once a session. A RomM without them (before 5.4) says so
        on the tab; a failed ask is the tab's error until the next session."""
        app = self.app
        if app.recs is not None or not app.platforms:
            return
        app.recs = []
        app.recs_state = "loading"
        gen = app.conn_gen

        def done(items):
            if gen != app.conn_gen:
                return
            app.recs_state = "missing" if items is None else "done"
            app.recs = [(x["rom"], rommlib.recommendation_why(x),
                         x["seed_rom_name"].strip() if isinstance(x.get("seed_rom_name"), str) else "")
                        for x in items or [] if app.system_for(x["rom"])]
            if not app.recs:
                rommlib.log("recommendations: %s" % ("none from RomM yet" if items is not None else
                                                     "this RomM has none (no /api/recommendations)"))

        def failed(e):
            if gen == app.conn_gen:
                app.recs_state = "failed"
                self.failed["recommended"] = str(e) or e.__class__.__name__
        app.bg(lambda: app.api.recommendations(50), done, failed)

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
        """After a reconnect (another server or user), forget the old one's tabs."""
        if self.gen == self.app.conn_gen:
            return
        self.gen = self.app.conn_gen
        self.lists, self.colls, self.recent, self.failed = {}, None, None, {}
        self.played, self.cols, self.shelf_of, self.coll_box = {}, {}, {}, {}
        self._busy, self._retry = set(), set()
        self.tab, self.on_rail, self.me = None, False, None

    def retry_failed(self):
        """Fetches that failed are asked again (their stand-ins dropped)."""
        for key in self._retry:
            self.failed.pop({"colls": "collections"}.get(key, key), None)
            if key in ("playing", "backlog"):
                self.lists.pop(key, None)
            elif key == "colls":
                self.colls = None
            elif key == "new":
                self.recent = None
        self._retry = set()

    def _failed(self, key, store):
        def failed(e):
            self.failed[key] = str(e) or e.__class__.__name__
            store()
        return failed

    def load(self):
        """Everything the tabs show, each asked once when the platforms are in."""
        app = self.app
        self.follow_connection()
        self.load_recs()
        if not app.platforms:
            return
        pids = [p["id"] for p in app.platforms]
        for name in ("playing", "backlog"):
            if name not in self.lists:
                def got(page, name=name):
                    self.lists[name] = {"items": [] if page["filtered"] else page["items"], "total": page["total"],
                                        "filtered": page["filtered"]}
                self._once(name, lambda name=name: app.api.user_list(name, limit=self.LIST_MAX, platform_ids=pids),
                           got, self._failed(name, lambda name=name: self.lists.__setitem__(
                               name, {"items": [], "total": 0, "filtered": False})))
        self.load_recent()
        if self.colls is None:
            self._once("colls", app.api.collections, self._got_colls,
                       self._failed("collections", lambda: setattr(self, "colls", [])))
        if self.me is None:
            self.me = {}
            self._once("me", lambda: app.api.me(), lambda me: setattr(self, "me", me or {}))

    def _got_colls(self, cols):
        self.colls = sorted(collection_items(cols or []), key=lambda c: c["full"].lower())

    def load_recent(self):
        if self.recent is not None:
            return
        app = self.app
        p = {"limit": 24, "offset": 0, "order_by": "id", "order_dir": "desc",
             "with_char_index": "false", "with_filter_values": "false", "with_rom_id_index": "false",
             "platform_ids": [pl["id"] for pl in app.platforms]}
        self._once("new", lambda: app.api.get("/api/roms", p).get("items", []),
                   lambda items: setattr(self, "recent", items),
                   self._failed("new", lambda: setattr(self, "recent", [])))

    def want_played(self, rom):
        """How much the focused game was played here (EmulationStation), asked once."""
        rid = rom["id"]
        system = self.app.system_for(rom)
        if rid in self.played or not system or self.app.rom_status(rom)[0] != "installed":
            return
        lib = self.app.library
        self._once(("played", rid), lambda: rommlib.played_here(lib, rom, system),
                   lambda r: self.played.__setitem__(rid, r), lambda e: self.played.__setitem__(rid, None))

    def record(self, rom):
        """(the game's record, pending): the list's record merged with RomM's whole one once it's
        here. The whole one is asked when the game has kept the focus DETAIL_WAIT seconds (off
        the UI thread, one at a time, kept in app.details). pending: a note of yours is still to
        come (the lead goes above the body: nothing is drawn under the meta until it's in)."""
        app, rid = self.app, rom["id"]
        if self.focus_since[0] != rid:
            self.focus_since = (rid, draw.NOW)
        d = app.details.get(rid)
        if d is None:
            if draw.NOW - self.focus_since[1] >= self.DETAIL_WAIT:
                d = app.detail(rom) or app.details.get(rid)     # (an answer already in: at once)
            else:
                self.pending_at = self.focus_since[1] + self.DETAIL_WAIT
        if d:
            return dict(rom, **d), False
        return rom, d is None and rom.get("has_notes") is True

    def enter(self):
        try:
            st = os.statvfs(rommlib.ROMS_ROOT)
            self.free = st.f_bavail * st.f_frsize
        except OSError:
            self.free = None
        try:
            snap = self.app.library.snapshot()
            self.on_box, self.here_ids = len(snap), set(str(k) for k in snap)
        except Exception:                          # noqa: BLE001 — a glance, never an error
            self.on_box, self.here_ids = 0, set()
        self.opened = rommlib.recent_collections(self.app.cfg.get("url") or "")
        self._box_at = time.time()
        self.played = {}                           # back from a game list: installs may have changed
        self.coll_box = {}
        self.set_rail()
        self.follow_connection()
        self.retry_failed()

    # ---------------------------------------------------------------- the tabs

    def tab_state(self, key):
        """Where a tab stands: "offline" (no RomM), "loading", "failed" (its fetch failed:
        self.failed[key] says why), "missing" (this RomM can't list it), "empty" or "ready"."""
        app = self.app
        if not app.platforms:
            return "offline" if app.error else "loading"
        if key in self.failed:
            return "failed"
        if key in ("playing", "backlog"):
            got = self.lists.get(key)
            if got is None:
                return "loading"
            if got.get("filtered") and not got["items"]:
                return "missing"
            return "ready" if got["items"] else "empty"
        if key == "recommended":
            st = getattr(app, "recs_state", "done")
            if app.recs is None or st == "loading":
                return "loading"
            if st == "missing" and not app.recs:
                return "missing"
            return "ready" if app.recs else "empty"
        if key == "new":
            return "loading" if self.recent is None else "ready" if self.recent else "empty"
        return "loading" if self.colls is None else "ready" if self.colls else "empty"

    def current_tab(self):
        """The tab shown: the one chosen, else the first with something (or still loading)."""
        if self.tab:
            return self.tab
        for key, _label in self.TABS:
            if self.tab_state(key) in ("loading", "ready"):
                return key
        return self.TABS[0][0]

    def tab_items(self, key):
        """(the tab's games or collections, how many there are in all)."""
        app = self.app
        if key in ("playing", "backlog"):
            got = self.lists.get(key) or {}
            items = got.get("items") or []
            return items, max(got.get("total") or 0, len(items))
        if key == "recommended":
            items = [r for r, __, ___ in app.recs or []]
            return items, len(items)
        if key == "new":
            items = self.recent or []
            return items, max(len(items), sum(p.get("rom_count") or 0 for p in app.platforms))
        order = self.coll_order()
        return order, len(order)

    def run_on(self, key):
        """What a short Playing shelf runs on into: the backlog's games not already playing."""
        if key != "playing" or self.tab_state("backlog") != "ready":
            return []
        mine = {r["id"] for r in self.tab_items("playing")[0]}
        return [r for r in self.tab_items("backlog")[0] if r["id"] not in mine]

    def coll_order(self):
        """The collections in the Home collections order: Recently opened (on this box, newest
        first) or Favourites first; the rest by favourite first, then A to Z."""
        colls = self.colls or []
        mode = self.app.cfg.get("home_collections")
        key = (id(colls), len(colls), mode, tuple(self.opened), tuple(c.get("fav") for c in colls))
        if self._order[0] == key:                  # (asked several times a frame)
            return self._order[1]
        if mode == "favourites":
            order = sorted(colls, key=lambda c: (not c.get("fav"), c["full"].lower()))
        else:
            rank = {tuple(k): i for i, k in enumerate(self.opened)}
            order = sorted(colls, key=lambda c: (rank.get((c.get("param"), c["id"]), len(rank)), not c.get("fav"),
                                                 c["full"].lower()))
        self._order = (key, order)
        return order

    def slots(self, key):
        """(the tab's slots, the first run-on slot or None): [("item", i) | ("run", j) |
        ("all", total) | ("coll", i) | ("colls", n)]."""
        if self.tab_state(key) != "ready":
            return [], None
        items, total = self.tab_items(key)
        if key == "collections":
            return [("coll", i) for i in range(min(self.COLL_CARDS, len(items)))] + [("colls", len(items))], None
        return shelf_slots(len(items), total, len(self.run_on(key)))

    def slot_item(self, key, slot):
        """(kind, what): ("game", (rom, the shelf it's from)), ("all", key), ("coll", item),
        ("colls", n)."""
        kind, v = slot
        if kind == "item":
            return "game", (self.tab_items(key)[0][v], key)
        if kind == "run":
            return "game", (self.run_on(key)[v], "backlog")
        if kind == "all":
            return "all", key
        if kind == "coll":
            return "coll", self.tab_items(key)[0][v]
        return "colls", v

    def shelf_games(self, key):
        """The games on a tab's shelf, in slot order (a game page's left/right steps along them)."""
        out = []
        for slot in self.slots(key)[0]:
            kind, what = self.slot_item(key, slot)
            if kind == "game":
                out.append(what[0])
        return out

    def focused(self):
        """(key, kind, item): what has the focus. key: "rail" or the tab's key; kind: "place",
        "game", "all", "coll", "colls" or None (a tab with nothing); item: the place's (key,
        label, about), the rom, the tab's key, the collection, or how many collections."""
        if self.on_rail or not self.app.platforms:
            self.rail_i = max(0, min(self.rail_i, len(self.RAIL) - 1))
            return "rail", "place", self.RAIL[self.rail_i]
        key = self.current_tab()
        slots = self.slots(key)[0]
        if not slots:
            return key, None, None
        i = self.cols[key] = max(0, min(self.cols.get(key, 0), len(slots) - 1))
        kind, what = self.slot_item(key, slots[i])
        return key, kind, what[0] if kind == "game" else what

    def focus_shelf(self, key, i=None):
        if key == "rail":
            self.on_rail = True
            if i is not None:
                self.rail_i = i
            return
        self.tab, self.on_rail = key, False
        if i is not None:
            self.cols[key] = i

    def shelf_of_focus(self):
        """The shelf the focused game came from (a run-on backlog game's is the backlog)."""
        key, kind, it = self.focused()
        if kind != "game":
            return key
        slots = self.slots(key)[0]
        return self.slot_item(key, slots[self.cols.get(key, 0)])[1][1]

    # ---------------------------------------------------------------- input

    def hints(self):
        key, kind, it = self.focused()
        h = []
        if kind == "game":
            h = [("A", a_verb(self.app, it)), ("X", pads.ACTIONS)]
        elif kind == "all":
            h = [("A", _("See all"))]
        elif kind:
            h = [("A", _("Open"))]
        return h + [("Y", _("Game night")), ("B", _("Exit"))]

    def action(self, a):
        if a == "y":
            return self.game_night()
        if a == "back":
            return self.app.request_quit()
        key, kind, it = self.focused()
        if not self.tab and key != "rail" and self.app.platforms:
            self.tab = key                          # moved: the tab stays put from here on
        if a in ("l1", "r1"):
            keys = [k for k, _l in self.TABS]
            cur = keys.index(self.current_tab())
            self.tab = keys[max(0, min(len(keys) - 1, cur + (1 if a == "r1" else -1)))]
            self.on_rail = False
        elif a == "down" and not self.on_rail:
            self.on_rail = True
        elif a == "up" and self.on_rail and self.app.platforms:
            self.on_rail = False
        elif a in ("left", "right"):
            d = 1 if a == "right" else -1
            if key == "rail":
                self.rail_i = max(0, min(len(self.RAIL) - 1, self.rail_i + d))
            elif kind:
                self.cols[key] = max(0, min(len(self.slots(key)[0]) - 1, self.cols.get(key, 0) + d))
        elif a == "ok":
            self.press(kind, it)
        elif a == "x" and kind == "game":
            self.game_actions(it, self.shelf_of_focus())

    def press(self, kind, it):
        """A on what has the focus."""
        if kind == "place":
            self.open_rail(it[0])
        elif kind == "game":
            self.open_game(it, self.shelf_of_focus())
        elif kind == "all":
            self.open_shelf(it)
        elif kind == "coll":
            self.open_collection(it)
        elif kind == "colls":
            self.open_rail("collections")

    def tap_tile(self, key, i):
        """Touch: a first tap focuses the tile, a second acts on it."""
        if self.focused()[0] == key and self.cols.get(key) == i:
            self.action("ok")
        else:
            self.focus_shelf(key, i)

    def tap_tab(self, key):
        if key in dict(self.TABS):
            self.focus_shelf(key)

    def tap_rail(self, i):
        self.focus_shelf("rail", i)
        self.action("ok")

    def tap_shot(self, rom, i):
        self.shown_shot[rom["id"]] = i

    def open_game(self, rom, key=None):
        """A on a game: Play now when it's on the box (or why it can't start), else its page."""
        app = self.app
        if app.rom_status(rom)[0] == "installed" and app.system_for(rom):
            label, why, fn = app.play_entry(rom)
            if fn:
                return fn()
            return app.toast(why, theme.AMBER)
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
        if key == "collections":
            return app.push(CollectionScreen(app))
        app.push(MyListScreen(app, "playing"))

    def game_actions(self, rom, key):
        """X on a game: what the list's menus offer for it, its page, and its shelf as a list."""
        app = self.app
        heading = _v(dict(self.TABS).get(key, ""))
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
        elif key == "gamenight":
            self.game_night()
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

    # ---------------------------------------------------------------- what the words say

    def tab_note(self, key):
        """The small note at the tab row's right about the tab shown."""
        app = self.app
        if self.tab_state(key) != "ready":
            return ""
        if key == "playing":
            div = self.slots(key)[1]
            if div:
                return _n("{:,} playing, then your backlog", "{:,} playing, then your backlog", div).format(div)
            return ""
        if key == "recommended":
            seeds = list(dict.fromkeys(s for __, ___, s in app.recs or [] if s))
            if len(seeds) > 2:
                return _("Because you played {a} and {b} and more").format(a=seeds[0], b=seeds[1])
            if len(seeds) == 2:
                return _("Because you played {a} and {b}").format(a=seeds[0], b=seeds[1])
            if seeds:
                return _("Because you played %s") % seeds[0]
            return _("Highly rated in your library")
        if key == "new":
            return _("Newest first")
        if key == "backlog":
            items = self.tab_items(key)[0]
            fetch = sum(r.get("fs_size_bytes") or 0 for r in items if app.rom_status(r)[0] != "installed")
            return _("%s to download") % human_size(fetch) if fetch else ""
        favs = any(c.get("fav") for c in self.colls or [])
        if app.cfg.get("home_collections") == "favourites":
            return _("Favourites first, then A to Z") if favs else _("A to Z: none is a favourite in RomM")
        if self.opened:
            return _("Recently opened first")
        return _("Favourites first, until you open some") if favs else _("A to Z, until you open some")

    def chip_for(self, key, rec):
        """The hero's state chip for a game: your RomM status that put it on a tab, or New in RomM."""
        st = rommlib.user_status(rec)
        if st["now_playing"]:
            return _("Playing")       # i18n: your status for a game in RomM: Playing is RomM's Now Playing, On your backlog its Backlogged
        if st["backlogged"]:
            return _("On your backlog")
        return _("New in RomM") if key == "new" else None

    def status_line(self, key, rom):
        """Your RomM status of the game and how recently it was played here; else RomM's reason
        for recommending it (in one line: the hero's chip and state line say these apart)."""
        st = rommlib.user_status(rom)
        label = {"playing": _("Playing"), "backlog": _("On your backlog")}.get(key) or st["label"] or \
            (_("Playing") if st["now_playing"] else _("On your backlog") if st["backlogged"] else "")
        parts = [label] if label else []
        here = self.played.get(rom["id"])
        if here and here.get("last_played"):
            parts.append(_("played here %s") % time_ago(here["last_played"]))
        if not parts and key == "recommended":
            return next((w for r, w, __ in self.app.recs or [] if r["id"] == rom["id"] and w), "")
        return " · ".join(parts)

    def game_state(self, rom):
        """The hero's state line for a game: game_mark, with when it was last played here."""
        mark, words, frac = game_mark(self.app, rom, free=self.free)
        if mark == "here":
            self.want_played(rom)
            here = self.played.get(rom["id"])
            if here and here.get("last_played"):
                words = _("%(where)s, played here %(when)s") % {"where": words, "when": time_ago(here["last_played"])}
        return mark, words, frac

    def coll_state(self, it, fetch=False):
        """A collection's side on this box: {"here", "rest", "plats"}: here at once (RomM's game
        ids against this app's installs), exact with the size of the rest once its games are
        in (asked when it has kept the focus COLL_WAIT seconds; fetch)."""
        key = (it.get("param"), it["id"])
        st = self.coll_box.setdefault(key, {})
        if "here" not in st:
            st["here"] = len(self.here_ids.intersection(str(i) for i in it.get("rom_ids") or []))
        if fetch and "roms" not in st and ("coll", key) not in self._busy:
            if self.focus_since[0] != ("coll", key):
                self.focus_since = (("coll", key), draw.NOW)
            if draw.NOW - self.focus_since[1] < self.COLL_WAIT:
                self.pending_at = self.focus_since[1] + self.COLL_WAIT
            else:
                app = self.app

                def got(roms):
                    st["roms"] = roms or []
                    here = rest = 0
                    for r in st["roms"]:
                        system = app.system_for(r)
                        if system and app.library.is_installed(r, system):
                            here += 1
                        else:
                            rest += r.get("fs_size_bytes") or 0
                    st.update(here=here, rest=rest, plats=len({r.get("platform_id") for r in st["roms"]}))
                    held = [k for k, s in self.coll_box.items() if s.get("roms") is not None and k != key]
                    for old in held[:max(0, len(held) + 1 - self.COLLS_KEPT)]:
                        self.coll_box[old].pop("roms", None)
                self._once(("coll", key), lambda: app.api.roms_all(limit=250, cap=GameListScreen.HOLD_MAX,
                                                                   collection=key), got,
                           lambda e: st.update(roms=[]))
        return st

    def rail_rows(self, key):
        """A glance at what's behind a place: [(name, value)]."""
        app = self.app
        if key in ("search", "gamenight"):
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
            return [(j.name, _v(j.state)) for j in jobs] or [(_("Nothing downloading right now"), "")]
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

    def place_counts(self):
        """The places row's counts: Platforms, Activity (only while something runs), On this box."""
        app = self.app
        n = app.downloader.active_count()
        return {"platforms": "{:,}".format(len(app.platforms)) if app.platforms else "",
                "downloads": "{:,}".format(n) if n else "",
                "installed": "{:,}".format(self.on_box) if self.on_box else ""}

    # ---------------------------------------------------------------- drawing

    def layout(self):
        """(hero rect, tab row y, shelf y, places y): the hero gives up what larger text takes
        from the tab row and the places row, so the rest keeps its place at every text size."""
        grow = (T(TAB_STEP) - TAB_STEP) + (T(PLACE_H) - PLACE_H)
        hero = hero_rect("full", height=HERO_H["full"] - grow)
        ty = hero.bottom + SHELF_GAP
        sy = ty + T(TAB_STEP)
        return hero, ty, sy, sy + TILE[1] + SHELF_GAP

    def count_box(self):
        """How many games this app put on the box (On this box's count and the collections' here
        counts), looked at again every few seconds: a download or a delete elsewhere shows."""
        if self._box_at is not None and time.time() - self._box_at < 2:
            return
        self._box_at = time.time()
        try:
            snap = self.app.library.snapshot()
        except Exception:                          # noqa: BLE001 — a glance, never an error
            return
        if len(snap) != self.on_box:
            self.on_box, self.here_ids = len(snap), set(str(k) for k in snap)
            self.coll_box = {k: v for k, v in self.coll_box.items() if "roms" in v}

    def draw(self, c):
        self.load()
        self.count_box()
        self.set_rail()                            # (RomM's jukebox total arrives after Home opens)
        hero, ty, sy, py = self.layout()
        key, kind, it = self.focused()
        self.thumbs, self.pending_at = [], None
        self.draw_hero(c, hero, key, kind, it)
        tab = self.current_tab()
        tabs = [(k, _v(label), "") for k, label in self.TABS]
        self.tab_rects = tab_row(c, self.f, ty, tabs, tab, self.tab_note(tab), app=self.app, on_tap=self.tap_tab)
        self.draw_shelf(c, tab, sy, kind is not None and key != "rail")
        counts = self.place_counts()
        places = [(_v(label), counts.get(k, "")) for k, label, _about in self.RAIL]
        self.rail_rects = even_places_row(c, self.f, places, py, focus=self.rail_i if key == "rail" else None,
                                          app=self.app, on_tap=self.tap_rail)

    def draw_shelf(self, c, tab, y, focused):
        app = self.app
        state = self.tab_state(tab)
        sel = self.cols.get(tab, 0) if focused else None
        if state != "ready":
            if state == "loading":
                placeholder_shelf(c, y)
            else:
                self.draw_shelf_state(c, tab, state, y)
            self.shelf_of[tab] = SpotShelf()
            return
        slots, div = self.slots(tab)
        sh = self.shelf_of.setdefault(tab, SpotShelf())
        if tab == "collections":
            items = self.tab_items(tab)[0]
            rects = card_rects(len(slots), y)
            sh.rects = list(enumerate(rects))
            for i, (slot, r) in enumerate(zip(slots, rects)):
                app.hit(r, lambda i=i: self.tap_tile(tab, i))
                self.draw_card(c, slot, items, r, i == sel)
            return

        def tile(c_, slot, r, on):
            kind, what = self.slot_item(tab, slot)
            if kind == "all":
                see_all_tile(c_, self.f, r, slot[1], _n("game", "games", slot[1]), on)
            else:
                cover_tile(c_, app, what[0], r, on)
        sh.draw(c, app, slots, y, sel, tile=tile, div=div, on_tap=lambda i: self.tap_tile(tab, i))

    def cards_keep_kind(self, items, r):
        """Whether the collection cards shown all keep their kind line (larger text: one long name
        takes it from all of them, so their names stay on one baseline)."""
        shown_ = tuple(it["name"] for it in items[:self.COLL_CARDS])
        key = (shown_, r.size, theme.TEXT_SCALE)
        if getattr(self, "_kinds", (None,))[0] != key:
            self._kinds = (key, all(card_keeps_kind(self.f, r, n) for n in shown_))
        return self._kinds[1]

    def pointer(self, tab):
        """The nearest other tab with something on it: (key, its label, what it holds in words), or None."""
        keys = [k for k, _l in self.TABS]
        i = keys.index(tab)
        for k in sorted(keys, key=lambda k: (abs(keys.index(k) - i), keys.index(k))):
            if k != tab and self.tab_state(k) == "ready":
                n = self.tab_items(k)[1]
                what = _n("{:,} collection", "{:,} collections", n) if k == "collections" else \
                    _n("{:,} game", "{:,} games", n)
                return k, _v(dict(self.TABS)[k]), what.format(n)
        return None

    def draw_shelf_state(self, c, tab, state, y):
        """Where the shelf goes when the tab has nothing: one quiet panel. Offline: what still
        works; no server: where to start; else the nearest tab that has games, with the glyph
        that goes there (a tap goes too)."""
        app, f = self.app, self.f
        r = pygame.Rect(M, y, W - 2 * M, TILE[1])
        if state == "offline" or not app.platforms:
            if not (app.cfg.get("url") or "").strip():
                return shelf_message(c, f, r, _("Start in Settings"),
                                     _("Its RomM server section connects this box to your RomM."))
            return shelf_message(c, f, r, _("Your games on this box still play"),
                                 _("On this box, below, lists them, and plays them without RomM."))
        to = self.pointer(tab)
        if to is None:
            return shelf_message(c, f, r, _("Nothing on these tabs yet"),
                                 _("Search, Platforms and Game night, below, browse everything in RomM."))
        key, label, what = to
        rrect(c, theme.BG2, r, 12)
        app.hit(r, lambda: self.focus_shelf(key))
        keys = [k for k, _l in self.TABS]
        glyph = "R" if keys.index(key) > keys.index(tab) else "L"
        hh = f.h3.get_height() / theme.K
        gw = draw.glyph_width(f, glyph)
        go = _("Show it")
        right = r.right - 24 - measure(f.body, go) - 10 - gw
        fit_line(c, _("%(tab)s has %(what)s") % {"tab": label, "what": what}, (r.left + 24, r.centery - hh / 2),
                 theme.TEXT, right - 24 - (r.left + 24), (f.h3, f.body), bg=theme.BG2, slot=("home-pointer",))
        draw.button_glyph(c, f, glyph, right, r.centery - 11)
        text(c, f.body, go, (right + gw + 10, r.centery), theme.DIM, "midleft")

    def draw_card(self, c, slot, items, r, on):
        app = self.app
        if slot[0] == "colls":
            n = slot[1]
            door_card(c, self.f, r, _n("All {:,} collection", "All {:,} collections", n).format(n),
                      _("By series, theme and list, and by RomM's genres"), on)
            return
        it = items[slot[1]]
        st = self.coll_state(it)
        foot = here_count(st["here"], it["count"]) if st["here"] else \
            _n("{:,} game", "{:,} games", it["count"]).format(it["count"])
        kind = shown(it["group"]) if it.get("shelf") != "yours" else _("Your collection")
        if not self.cards_keep_kind(items, r):
            kind = ""                           # every card the same rows: the names on one baseline
        spot_card(c, app, r, it["name"], self.art.cells(it), kind, foot,
                  theme.GREEN if st["here"] and st["here"] >= it["count"] else theme.DIM, on, slot=("home-card", it["id"]))

    def draw_hero(self, c, hero, key, kind, it):
        """The hero for what has the focus (or the tab's state when it has nothing)."""
        app, f = self.app, self.f
        if not app.platforms:
            return self.hero_offline(c, hero)
        if kind == "place":
            return self.hero_place(c, hero, it)
        if kind == "game":
            return self.hero_game(c, hero, key, it)
        if kind == "all":
            return self.hero_list(c, hero, it)
        if kind == "coll":
            return self.hero_collection(c, hero, it)
        if kind == "colls":
            cells = [cl for col in (self.colls or [])[:3] for cl in self.art.cells(col)[:1]]
            collection_art(c, app, cells, hero)
            return hero_words(c, f, hero, _("Collections"), _n("{:,} collection", "{:,} collections", it).format(it),
                              body=_("Your collections in RomM by series, theme and list, and RomM's own by genre, "
                                     "company and game mode. Each one shows how much of it is on this box."))
        self.hero_tab_state(c, hero, key)

    def hero_offline(self, c, hero):
        app = self.app
        u = rommlib.display_url(app.cfg["url"]) or _("No server set")
        if app.error:
            self.place_table(c, hero, self.rail_rows("installed"))
            return hero_words(c, self.f, hero, _("Can't reach RomM"), u,
                              body=app.error.rstrip(".") + ". " + _("Check Settings, then select any item to retry."),
                              state=("failed", _("Offline"), None))
        if not (app.cfg.get("url") or "").strip():
            return hero_words(c, self.f, hero, _("No server set"),
                              body=_("Open Settings and pair this box with your RomM: your games show here once it's "
                                     "connected."))
        hero_words(c, self.f, hero, _("Loading…"), u)

    def hero_tab_state(self, c, hero, key):
        """A tab with nothing to show: what it is and what to do, in the hero's words."""
        state = self.tab_state(key)
        name = _v(dict(self.TABS)[key])
        if state == "loading":
            return hero_words(c, self.f, hero, _("Loading…"), rommlib.display_url(self.app.cfg["url"]))
        self.other_tabs(c, hero, key)
        if state == "failed":
            return hero_words(c, self.f, hero, _("Couldn't load %s") % name,
                              body=self.failed.get(key, "").rstrip(".") + ". " +
                              _("It's asked again when you come back to Home."), state=("failed", _("Not loaded"), None))
        said = {
            "playing": (_("Nothing marked Playing in RomM yet"),
                        _("Mark a game Now Playing on its page in RomM and it shows here, with your notes and "
                          "how far you've got.")),
            "backlog": (_("Your backlog in RomM is empty"),
                        _("Mark games Backlogged on their pages in RomM: they show here, and Backlog downloads "
                          "what fits.")),
            "recommended": (_("Nothing recommended yet"),
                            _("RomM recommends games once you've played or rated a few. Until then, New in RomM and "
                              "Game night are good places to start.")),
            "new": (_("Nothing new in RomM yet."), _("Games RomM adds show here, the newest first.")),
            "collections": (_("No collections in RomM yet"),
                            _("Make collections in RomM's web page: they show here, with how much of each is on "
                              "this box.")),
        }
        title, body = said[key]
        if state == "missing":
            title = _("This RomM can't list them")
            body = _("Recommendations came in RomM 5.4: update RomM to see them here.") if key == "recommended" else \
                _("Your Playing and Backlog lists need RomM 5 or newer.")
        hero_words(c, self.f, hero, title, body=body)

    def other_tabs(self, c, hero, key):
        """In the hero's art area of a tab with nothing: what the other tabs hold."""
        rows = []
        for k, label in self.TABS:
            if k == key:
                continue
            st = self.tab_state(k)
            if st == "ready":
                n = self.tab_items(k)[1]
                what = _n("{:,} collection", "{:,} collections", n) if k == "collections" else \
                    _n("{:,} game", "{:,} games", n)
                rows.append((_v(label), what.format(n)))
            elif st != "loading":
                rows.append((_v(label), _("Nothing yet") if st == "empty" else _("Not loaded") if st == "failed"
                             else "—"))
        self.place_table(c, hero, rows)

    def place_table(self, c, hero, rows):
        ar = art_rect(hero)
        top = hero.top + PIN["full"] + 6
        fact_table(c, self.f, pygame.Rect(ar.left + 40, top, ar.width - 40 - M, hero.bottom - 22 - top), rows,
                   slot="home-place")

    def hero_game(self, c, hero, key, rom):
        app, f = self.app, self.f
        rec, pending = self.record(rom)
        paths = rommlib.screenshot_paths(rec)
        known = "merged_screenshots" in rec or app.details.get(rom["id"]) is not None
        shots = len(paths) if known else None
        shown_i = self.shown_shot.get(rom["id"], 0)
        game_art(c, app, rom, hero, shots, shown_i)
        self.thumbs = shot_strip(c, app, rom, shots or 0, shown_i, hero, on_tap=lambda i: self.tap_shot(rom, i))
        why = next((w for r, w, __ in app.recs or [] if r["id"] == rom["id"] and w), None) \
            if key == "recommended" else None
        uid = (self.me or {}).get("id")
        lead = game_lead(rec, uid if type(uid) is int else None, why)
        facts, progress = game_facts(rec, self.me)
        hero_words(c, f, hero, rom_title(rom), game_meta(app, rec), lead=lead, body=rec.get("summary") or "",
                   chip=self.chip_for(key, rec), facts=facts, progress=progress, state=self.game_state(rom),
                   pending=pending)

    def hero_list(self, c, hero, key):
        """A shelf's See all: the whole list, what it is and how much of it is here."""
        app, f = self.app, self.f
        items, total = self.tab_items(key)
        collection_art(c, app, items[:3], hero)
        title = {"playing": _("Now playing"), "recommended": _("Recommended for you"), "new": _("Recently added"),
                 "backlog": _("Backlog")}[key]
        meta = {"playing": _("Your list in RomM, the latest played first"),
                "recommended": self.tab_note(key),
                "new": _("Every platform, the newest first"),
                "backlog": _("Your list in RomM, from A to Z")}[key]
        if key != "new" and total == len(items):
            here = sum(1 for r in items if app.rom_status(r)[0] == "installed")
            rest = sum(r.get("fs_size_bytes") or 0 for r in items if app.rom_status(r)[0] != "installed")
            state = (set_mark(here, total), here_sentence(here, total, rest, self.free), None)
        else:
            state = ("absent", _n("{:,} game", "{:,} games", total).format(total), None)
        hero_words(c, f, hero, title, meta, state=state)

    def hero_collection(self, c, hero, it):
        app, f = self.app, self.f
        collection_art(c, app, self.art.cells(it), hero)
        st = self.coll_state(it, fetch=True)
        n = it["count"]
        kind = _("Your collection") if it.get("shelf") == "yours" else shown(it["group"])
        facts = [_n("%d platform", "%d platforms", st["plats"]) % st["plats"]] if st.get("plats") else []
        hero_words(c, f, hero, it["name"], kind, body=it.get("about") or "", max_body=3,
                   chip=_("Favourite") if it.get("fav") else None, facts=facts,
                   state=(set_mark(st["here"], n), here_sentence(st["here"], n, st.get("rest"), self.free), None))

    def hero_place(self, c, hero, it):
        key, label, about = it
        hero_words(c, self.f, hero, _v(label), _v(about))
        self.place_table(c, hero, self.rail_rows(key))


class ShelfSource:
    """A Home shelf as a game page's source: left/right on the page step along the shelf, and
    the shelf's focus follows (GameScreen.step reads sel, listed(), page_rom(i), why)."""

    def __init__(self, home, key):
        self.home = home
        self.key = home.focus if home.focus not in ("rail", None) else key     # the tab the shelf is on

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
        return self.home.shelf_games(self.key)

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
                text(c, self.f.h3, ln, (r.left + 18, r.top + 14 + k * T(24)), theme.TEXT if on else theme.DIM)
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
