"""Collections: a compact Spotlight hero for the focused collection (its kind, games, platforms,
how much of it is on this box and what the rest weighs) over its kinds as tabs (All, Kept, Top
lists, Themes, Series, any other "Prefix:" your collections share, Your collections, Smart; LB
RB), favourites first, in one of three looks (Settings, Collections look: Covers, Cards or List;
X Actions switches it), with a letter rail (L2 R2). Browse by RomM, at the tab row's right (R
past the last tab, or up from the grid), opens RomM's own collections by genre, franchise,
series, company and game mode, and your RomM lists, in the same screen language. Opening a
collection lists its games against the box (GameListScreen)."""
import os
import re
import time

import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import draw, pads, theme
from rbui.theme import W
from rbui.draw import glyph_width, measure, scrollbar
from rbui.modals import ActionMenu, danger_row
from rbui.screens.base import letter_of, Screen
from rbui.screens.compare import compare_entry
from rbui.screens.box_data import installed_games
from rbui.screens.games import GameListScreen, SearchScreen
from rbui.screens.installed import ask_delete_installed
from rbui.screens.backlog import BacklogScreen, MyListScreen, status_chooser
from rbui.screens.gamenight import GameNightScreen, Scope
from rbui.widgets.grid import (cells, door_tile, FAV, follow, foot_words, frame, layout, letter_rail, LOOKS, move,
                               placeholder_cells, rail_rect, rows_of, search_pill, search_pill_width, set_card,
                               set_cover, set_row, starts_of, with_rail)
from rbui.widgets.spotlight import (collection_art, here_sentence, hero_words, M, set_mark, shelf_message, tab_row,
                                    TAB_GAP)
from rbui.widgets.tiles import cover_capacity


KNOWN_KINDS = re.compile(r"^(top\s*\d+|theme|series)$", re.I)
TOP_N = re.compile(r"^top\s*(\d+)$", re.I)
FIXED = {"top": N_("Top lists"), "theme": N_("Themes"), "series": N_("Series")}   # the shelves the known words get
VIRTUAL_TYPES = [("genre", N_("Genre"), "genre"), ("franchise", N_("Franchise"), "franchise"),
                 ("collection", N_("Series"), "series"), ("company", N_("Company"), "company"),
                 ("mode", N_("Game mode"), "game mode")]
# a virtual type's (tab with nothing on it, what it is), whole sentences for each
VIRTUAL_ABOUT = {
    "genre": (N_("RomM has no genre for its games yet: it fills them in from game metadata."),
              N_("Every game in RomM, grouped by genre. A group opens like any collection: what's here, "
                 "what isn't, and the size to get the rest.")),
    "franchise": (N_("RomM has no franchise for its games yet: it fills them in from game metadata."),
                  N_("Every game in RomM, grouped by franchise. A group opens like any collection: what's here, "
                     "what isn't, and the size to get the rest.")),
    "collection": (N_("RomM has no series for its games yet: it fills them in from game metadata."),
                   N_("Every game in RomM, grouped by series. A group opens like any collection: what's here, "
                      "what isn't, and the size to get the rest.")),
    "company": (N_("RomM has no company for its games yet: it fills them in from game metadata."),
                N_("Every game in RomM, grouped by company. A group opens like any collection: what's here, "
                   "what isn't, and the size to get the rest.")),
    "mode": (N_("RomM has no game mode for its games yet: it fills them in from game metadata."),
             N_("Every game in RomM, grouped by game mode. A group opens like any collection: what's here, "
                "what isn't, and the size to get the rest.")),
}

FOCUS_WAIT = 0.4                    # seconds a collection keeps the focus before its games are fetched
KEPT = N_("Kept on this box")       # the collections kept up with RomM (romm/tracked.py)
ROMS_KEPT = 12                      # collections whose games stay in memory (the focused ones, latest last)
YOURS, SMART, BROWSE, BACKLOG = N_("Your collections"), N_("Smart"), N_("Browse by"), N_("Backlog")
PLAYING, STATUSES = N_("Now Playing"), N_("Your status")     # your RomM lists' doors beside Backlog
ALL, KEPT_TAB, OTHERS, LISTS = N_("All"), N_("Kept"), N_("Others"), N_("Your lists")
ROMM = N_("Browse by RomM")         # the screen of RomM's own groupings
ROMM_TAB = N_("RomM's lists")       # the last tab: RomM's own groupings and your RomM lists, as doors
TAB_MIN_GAP = 24                    # tabs never closer than this (a count never touches the next name)
MAX_TABS = 7                        # more kinds than this: the ones after Series share one tab, Others
# a collection's kind in the hero ("Series, 64 games, 12 platforms"), one of its shelf
KIND_ONE = {"top": N_("Top list"), "theme": N_("Theme"), "series": N_("Series"), "yours": N_("Your collection"),
            "smart": N_("Smart collection")}
LOOK_NAMES = {"covers": N_("Covers"), "cards": N_("Cards"), "list": N_("List")}
# the app's own shelf, tab and door names (kept in English in the records, the ids and the tests),
# translated where they're shown; a kind or shelf named after RomM's collections is shown as it is
NAMED = set(FIXED.values()) | {label for _vt, label, _u in VIRTUAL_TYPES} | \
    {KEPT, YOURS, SMART, BROWSE, BACKLOG, PLAYING, STATUSES, ALL, KEPT_TAB, OTHERS, LISTS, ROMM, ROMM_TAB}


def shown(label):
    """A shelf's, kind's or door's name as the screen shows it."""
    return _v(label) if label in NAMED else label


def collection_kinds(names):
    """Prefixes ("Theme" in "Theme: Hidden Gems") that are real categories:
    a known word, or shared by 3+ collections. Anything else stays part of
    the name, so "Lorem: Best Of" isn't split into a tag."""
    counts = {}
    for n in names:
        if ":" in n:
            k = n.split(":", 1)[0].strip()
            counts[k.lower()] = counts.get(k.lower(), 0) + 1
    return {k for k, c in counts.items() if c >= 3 or KNOWN_KINDS.match(k)}


def kind_of(name, kinds):
    """(the kind as written, the rest of the name) for "Kind: Name" with a kind in kinds, else ("", name)."""
    if ":" in name:
        k, rest = name.split(":", 1)
        if k.strip().lower() in kinds:
            return k.strip(), rest.strip() or name
    return "", name


def shelf_key(kind):
    """The shelf a kind word goes on: "top" for any Top N, "theme", "series", else the word itself."""
    k = kind.lower()
    return "top" if TOP_N.match(k) else k


def item(c, param, kind="", name=None, group=""):
    """A collection record as the screens hold it: its name without the kind, the kind as written,
    the shelf's label, RomM's count and game ids, its own covers."""
    return {"full": c["name"], "name": name or c["name"], "kind": kind, "group": group,
            "count": c.get("rom_count") or 0, "param": param, "id": c["id"],
            "rom_ids": c.get("rom_ids") or [], "path_covers_small": c.get("path_covers_small") or [],
            "fav": c.get("is_favorite") is True, "about": c.get("description") if isinstance(c.get("description"), str) else ""}


def collection_items(regular):
    """Your collections with games as items, each on its shelf (group)."""
    kinds = collection_kinds([c["name"] for c in regular])
    labels, out = {}, []
    for c in regular:
        if not c.get("rom_count"):
            continue
        kind, name = kind_of(c["name"], kinds)
        key = shelf_key(kind) if kind else "yours"
        if kind and key not in FIXED:
            labels.setdefault(key, kind[:1].upper() + kind[1:])     # the first spelling seen names the shelf
        it = item(c, "collection_id", kind, c["name"] if key == "top" else name)   # a Top list keeps its N
        it["shelf"] = key
        out.append(it)
    for it in out:
        it["group"] = FIXED.get(it["shelf"]) or labels.get(it["shelf"]) or YOURS
    return out


def top_n(it):
    m = TOP_N.match(it["kind"])
    return int(m.group(1)) if m else 0


def group_collections(regular, smart=(), kept=lambda it: False):
    """The shelves, in the fixed order: Kept on this box (the ones kept(item) is true for, which
    stay on their own shelves too), Top lists, Themes, Series, then any other "Prefix:" kind
    A–Z, Your collections, Smart, Browse by (RomM's virtual collections and your backlog). A Top
    list shelf goes by N then name, the others by name; a kind with no collections has no shelf."""
    by = {}
    for it in collection_items(regular):
        by.setdefault(it["shelf"], []).append(it)
    for c in sorted(smart, key=lambda c: c["name"].lower()):
        if c.get("rom_count"):
            it = item(c, "smart_collection_id", SMART, group=SMART)
            it["shelf"] = "smart"
            by.setdefault("smart", []).append(it)
    custom = sorted(k for k in by if k not in FIXED and k not in ("yours", "smart"))
    out = []
    for key in ["top", "theme", "series"] + custom + ["yours", "smart"]:
        items = by.get(key)
        if items:
            items.sort(key=lambda it: ((top_n(it), it["name"].lower()) if key == "top" else (it["name"].lower(),)))
            out.append({"key": key, "label": items[0]["group"], "items": items})
    mine = sorted((it for k in out for it in k["items"] if kept(it)), key=lambda it: it["full"].lower())
    if mine:
        out.insert(0, {"key": "kept", "label": KEPT, "items": mine})
    out.append({"key": "browse", "label": BROWSE, "items": browse_doors()})
    return out


def browse_doors():
    """RomM's own groupings (a type each) and your RomM lists, as doors to other screens."""
    doors = [{"full": label, "name": label, "kind": "", "group": BROWSE, "count": None, "browse": vt,
              "unit": unit, "id": vt} for vt, label, unit in VIRTUAL_TYPES]
    doors += [{"full": label, "name": label, "kind": "", "group": BROWSE, "count": None, "screen": key, "unit": "",
               "id": key} for key, label in (("backlog", BACKLOG), ("playing", PLAYING), ("statuses", STATUSES))]
    return doors


def door(it):
    """A tile that opens another screen (Browse by, your RomM lists), not a collection of games."""
    return bool(it.get("browse") or it.get("screen"))


def favourites_first(items):
    """items with the favourites first, each part in the order it had."""
    return sorted(items, key=lambda it: not it.get("fav"))


def collection_tabs(kinds, max_tabs=MAX_TABS):
    """The top screen's tabs from group_collections' shelves: All (each collection once,
    favourites first, then A to Z by the name shown), then each shelf with its favourites first
    (Kept as "Kept"), and last RomM's lists (Browse by's doors: RomM's own groupings and your RomM
    lists), a tab like the others. With more than max_tabs, the shelves after Series share one
    tab, Others (favourites first, then A to Z); with fewer still, the ones after the first
    max_tabs - 2 do."""
    shelves = [k for k in kinds if k["key"] != "browse"]
    doors = next((k["items"] for k in kinds if k["key"] == "browse"), None) or browse_doors()
    every = {}
    for k in shelves:
        if k["key"] != "kept":
            for it in k["items"]:
                every.setdefault((it.get("param"), it["id"]), it)
    tabs = [{"key": "all", "label": ALL, "items": sorted(every.values(), key=lambda it: (
        not it.get("fav"), it["name"].lower(), it["full"].lower()))}]
    rest = [{"key": k["key"], "label": KEPT_TAB if k["key"] == "kept" else k["label"],
             "items": favourites_first(k["items"])} for k in shelves]
    if len(rest) + 1 > max_tabs:
        head = [k for k in rest if k["key"] in ("kept", "top", "theme", "series")][:max(1, max_tabs - 2)]
        tail = [it for k in rest if k not in head for it in k["items"]]
        rest = head + [{"key": "others", "label": OTHERS, "items": sorted(tail, key=lambda it: (
            not it.get("fav"), it["name"].lower(), it["full"].lower()))}]
    return tabs + rest + [{"key": "browse", "label": ROMM_TAB, "items": doors}]


def kind_one(it, vlabel=None):
    """A collection's kind in one word for its hero: "Series", "Theme", "Top list", "Your
    collection", a kind of its own as written ("Picks"), or the RomM grouping it's in."""
    if it.get("param") == "virtual_collection_id":
        return shown(vlabel or it.get("group") or "")
    sh = it.get("shelf")
    if sh in KIND_ONE:
        return _v(KIND_ONE[sh])
    return shown(it.get("group") or "")


def tab_width(f, tabs, door=None, font=None, gap=TAB_GAP):
    """How wide tab_row draws these tabs and door in font (h3, its largest) with gap between them,
    glyphs included."""
    font = font or f.h3
    w = glyph_width(f, "L") + 16 + sum(measure(font, lab) + (8 + measure(f.small, n) if n else 0)
                                        for _k, lab, n in tabs) + gap * (len(tabs) - 1) + 10 + glyph_width(f, "R")
    if door:
        w += 40 + 2 + measure(font, door[0]) + (8 + measure(f.small, door[1]) if door[1] else 0)
    return w


class CollectionArt:
    """What a collection's mosaic shows: the record's own covers (RomM's path_covers_small),
    or, for a record without them, four of its games fetched once when first drawn (one at a
    time). cells(coll) -> what tiles.mosaic takes. Fewer cells when covers are short of memory."""

    def __init__(self, app):
        self.app = app
        self.roms = {}              # (param, id) -> its first four games
        self.busy = False
        self.gen = app.conn_gen

    def per(self):
        return 4 if cover_capacity() >= 80 else 1

    def cells(self, coll):
        app = self.app
        if self.gen != app.conn_gen:
            self.roms, self.gen = {}, app.conn_gen
        key = (coll.get("param"), coll["id"])
        paths = rommlib.collection_cover_paths(coll)
        if paths:
            return [(("coll",) + key + (i,), app.collection_cover(coll, i)) for i in range(min(self.per(), len(paths)))]
        if key in self.roms:
            return self.roms[key][:self.per()]
        if not self.busy and app.platforms:
            self.busy = True
            pids = [p["id"] for p in app.platforms]

            def done(page):
                self.busy = False
                self.roms[key] = (page.get("items") or [])[:4]

            def failed(e):
                self.busy = False
                self.roms[key] = []
            app.bg(lambda: app.api.roms(platform_ids=pids, collection=key, limit=4), done, failed)
        return []


class CollectionScreen(Screen):
    """Your collections (no vtype): the kinds as tabs, the Browse by RomM door at the tab row's
    right. With vtype: Browse by RomM, RomM's own groupings as tabs (Genre, Franchise, Series,
    Company, Game mode; vtype's shown first) and Your lists (Backlog, Now playing, Your status)."""
    PLAN_PILL = True                # (looking up what left a kept collection, before its question: said in a pill)

    def __init__(self, app, vtype=None, vlabel=None):
        super().__init__(app)
        self.vtype, self.vlabel = vtype, vlabel
        self.kinds = None               # [{key, label, items}]: the shelves (group_collections), or RomM's types
        self.lists = None               # what RomM listed (regular, smart), to lay the shelves out again
        self.tab = None                 # the tab shown (None: the first)
        self.sels, self.tops = {}, {}   # tab -> the focused item, the first row in view
        self.at_door = False            # the focus is on Browse by RomM
        self.art = CollectionArt(app)
        self.box = {}                   # (param, id) -> {"here": n, "roms": its games or None, "rest": bytes}
        self.here_ids = set()           # ids of RomM's games on the box (App.here_ids)
        self.left = {}                  # a kept collection's tracked_key -> installed_games of those that left it in RomM
        self.box_ver = None             # the index's version they were read at
        self._busy = None               # the collection whose games are being fetched
        self._tabs = (None, [])         # (what the tabs were made from, the tabs)
        self._rail = {}                 # tab key -> (its items' id, [(index, label)])
        self._major = {}                # tab key -> (its items' id, whether they mix kinds)
        self._free = (0.0, None)        # (when, free bytes after the queue): asked once a second
        self.rects = {}                 # index -> rect of the cells drawn (taps, tests)
        self.tab_rects = {}
        self.focus_since = (None, 0.0)  # (what has the focus, since when)
        self.gen = app.conn_gen
        self.load()

    # ---------------------------------------------------------------- data

    def load(self):
        app = self.app
        self.kinds, self.load_error, self.left = None, None, {}
        self.snapshot()
        app.onbox_soon()
        if self.vtype:
            self.kinds = [{"key": vt, "label": label, "items": None} for vt, label, _u in VIRTUAL_TYPES] + \
                [{"key": "lists", "label": LISTS, "items": [d for d in browse_doors() if d.get("screen")]}]
            self.tab = self.tab or self.vtype
            order = [vt for vt, _l, _u in VIRTUAL_TYPES]
            self.load_virtual([self.vtype] + [vt for vt in order if vt != self.vtype] if self.vtype in order else order)
        else:
            app.bg(self._load_top, self._loaded_top, self.load_failed("kinds"))

    def load_virtual(self, order):
        """RomM's types one after another (the one shown first); each tab fills in as it comes."""
        if not order:
            return
        vt, rest, gen = order[0], order[1:], self.gen

        def done(cols):
            if gen == self.gen:
                self._loaded_virtual(cols, vt)
                self.load_virtual(rest)

        def failed(e):
            if gen == self.gen and self.kind(vt) is not None:
                k = self.kind(vt)
                k["items"], k["error"] = [], str(e) or e.__class__.__name__
                self.load_virtual(rest)
        self.app.bg(lambda: self.app.api.virtual_collections(vt), done, failed)

    def _load_top(self):
        api = self.app.api
        regular = api.collections()
        try:
            smart = api.smart_collections()
        except rommlib.RommError:
            smart = []            # older RomM without smart collections
        return regular, smart

    def _loaded_top(self, res):
        self.lists = res
        self.kinds = group_collections(*res, kept=self.app.kept)
        if not self.tabs()[0]["items"] and self.tab is None:
            self.tab = "browse"     # nothing of yours: RomM's own
        self.look_left()

    # -- the games that left a kept collection in RomM and are still here (nothing goes by itself)

    def find_left(self, only=None):
        """{tracked_key: [installed_games rows]} of the kept collections (only: just that one's), as RomM and
        the box are now (blocking; RommError when RomM can't be asked). Only games the app downloaded, that
        RomM still has under the name they came by (one gone from RomM couldn't be had again), and whose
        file isn't what a game still in a kept collection has here (stays_as)."""
        app, api = self.app, self.app.api
        records = {k: dict(r) for k, r in app.tracked.items() if r.get("server") == api.base}
        if not records:
            return {}
        listing = {"collection_id": api.collections()}
        if any(r["param"] == "smart_collection_id" for r in records.values()):
            listing["smart_collection_id"] = api.smart_collections()     # (failing: nothing is offered, what they hold isn't known)
        rows = {k: installed_games(app.library, set(ids))
                for k, ids in rommlib.tracked_left(records, listing, api.base).items() if ids and only in (None, k)}
        ids = [i for got in rows.values() for it in got for i in self.discs(it)]
        roms = api.roms_by_id(ids, files=False) if ids else {}
        recs = app.library.snapshot()

        def same(i, system):
            rom = roms.get(i)
            return rom is not None and not rommlib.gone(rom) and app.system_for(rom) == system and \
                (recs.get(str(i)) or {}).get("fs_name") == rom.get("fs_name")
        rows = {k: [it for it in got if all(same(i, it["system"]) for i in self.discs(it))] for k, got in rows.items()}
        if any(rows.values()):
            here = [(r["param"], r["id"]) for r in records.values()
                    if any(c.get("id") == r["id"] for c in listing.get(r["param"]) or [])]
            stays = self.stays_as(here, {it["system"] for got in rows.values() for it in got})
            rows = {k: [it for it in got if not self.shares(it, recs, stays)] for k, got in rows.items()}
        return rows

    def stays_as(self, colls, systems):
        """{system: the file names, as Library.is_installed looks for them, of the games in these collections}.
        Two games in RomM can be one file here (the same one under famicom and nes, which share a folder):
        while one of them is kept, the other's leaving takes nothing."""
        app, out = self.app, {s: set() for s in systems}
        pids = [p["id"] for p in app.platforms if p.get("_system") in systems]
        for coll in colls:
            for r in app.api.roms_all(limit=250, collection=coll, platform_ids=pids,
                                      fields=("platform_id", "fs_name", "fs_name_no_ext")):
                out.get(app.system_for(r), set()).update(rommlib.name_key(r.get(f)) for f in ("fs_name", "fs_name_no_ext"))
        return out

    def shares(self, it, recs, stays):
        """An installed game's file is another downloaded game's too, or one that stays goes by its name."""
        mine = {str(i) for i in self.discs(it)}
        paths = {os.path.normpath(p) for i in mine for p in (recs.get(i) or {}).get("paths") or []}
        for p in [p for p in paths if p.lower().endswith(".m3u") and os.path.isfile(p)]:
            paths.update(rommlib.m3u_paths(p))           # (a delete takes the discs its playlist names)
        if any(os.path.normpath(p) in paths for i, r in recs.items() if i not in mine for p in r.get("paths") or []):
            return True
        names = [os.path.basename(p) for p in paths] + [(recs.get(i) or {}).get("fs_name") for i in mine]
        return bool(stays[it["system"]] & {rommlib.name_key(x) for n in names if n for x in (n, rommlib.stem_of(n))})

    @staticmethod
    def discs(it):
        return [int(i) for i in (it.get("group") or {}).get("rom_ids") or [it["id"]]]

    def look_left(self):
        if self.vtype or not self.app.tracked:
            return
        gen, self.left_ask = self.gen, object()
        ask = self.left_ask

        def found(left):
            if gen == self.gen and ask is self.left_ask:       # (a look begun before a delete may end after the next one)
                self.left = left
        self.app.bg(self.find_left, found, lambda e: rommlib.log("kept collections: %s" % e))

    def left_rows(self, it):
        """What the last look found of a collection, while it's kept."""
        return self.left.get(rommlib.tracked_key(it.get("param"), it["id"])) or [] if self.app.kept(it) else []

    def delete_left(self, it):
        """Asks to delete them, looked up again first: RomM or the box may have changed since."""
        app, key = self.app, rommlib.tracked_key(it["param"], it["id"])

        def ask(left):
            rows = self.left[key] = left.get(key) or []
            if not rows:
                app.toast(_("No game here has left %s any more") % it["full"])
                return

            def still(items):
                """Asked of RomM once more, now that it's answered: one put back meanwhile stays."""
                may = {r["id"] for r in self.find_left(key).get(key) or []}
                return [r for r in items if r["id"] in may]
            was = {}                                    # a row's id -> {tracked_key: its ids seen there}

            def note(change):
                try:
                    rommlib.tracked_update(change)
                except OSError as e:                    # (a full disk stops no delete: done() tries again)
                    rommlib.log("kept collections: %s" % e)

            def forget(ids, r=None):
                def change(records):
                    mine = {k: ids & set(rec["seen"]) for k, rec in records.items() if rec.get("server") == app.api.base}
                    for k in mine:
                        rommlib.tracked_forget(records[k], ids)
                    if r is not None:
                        was[r["id"]] = mine
                return change

            def going(r):
                """Out of what the collections have seen before it goes, not after: put back in RomM it
                downloads again, however this ends."""
                note(forget(set(self.discs(r)), r))

            def stays(r):
                def again(records):
                    for k, ids in was.get(r["id"], {}).items():
                        if k in records:
                            records[k]["seen"] = sorted(set(records[k]["seen"]) | ids)
                note(again)

            def done(ok):
                app.track_adopt(rommlib.tracked_load())
                gone = {i for r in rows if r["id"] in was for i in self.discs(r) if not app.library.recorded(i)}
                if any(gone & set(rec["seen"]) for rec in app.tracked.values()):
                    app.track_save(forget(gone), lambda e: rommlib.log("kept collections: %s" % e))
                if ok and not was:
                    app.toast(_("No game here has left %s any more") % it["full"])
                app.onbox_soon()
                self.look_left()
            ask_delete_installed(app, rows, done, lead=_("No longer in %s in RomM.") % it["full"] + " ", shown=len(rows),
                                 still=still, going=going, stays=stays)
        self.plan(lambda: self.find_left(key), ask, key=lambda: self.nav_key())

    def _loaded_virtual(self, cols, vtype=None):
        vt = vtype or self.vtype
        label = next((lab for v, lab, _u in VIRTUAL_TYPES if v == vt), self.vlabel)
        items = [item(c, "virtual_collection_id", group=label)
                 for c in sorted(cols or [], key=lambda c: c["name"].lower()) if c.get("rom_count")]
        if self.kinds is None:
            self.kinds = [{"key": vt, "label": label, "items": items}]
        else:
            k = self.kind(vt)
            if k is None:
                self.kinds.insert(0, {"key": vt, "label": label, "items": items})
            else:
                k["items"] = items

    def kind(self, key):
        return next((k for k in self.kinds or [] if k["key"] == key), None)

    def snapshot(self):
        self.box_ver = self.app.onbox.version
        self.here_ids = self.app.here_ids()

    def recount(self, measure=False):
        """What's here changed: a collection counted from RomM's ids counts again when it's next
        drawn (not each frame). One whose games are in keeps what they said; measure (back from
        a list, never mid-draw): each of those games is checked on the box again."""
        self.snapshot()
        for st in self.box.values():
            if st.get("roms") is None:
                st.pop("here", None)
            elif measure:
                self.measure(st)

    def enter(self):
        """Back from a list: downloads and deletes may have changed what's here."""
        if self.gen != self.app.conn_gen:
            self.gen = self.app.conn_gen
            self.box, self.sels, self.tops = {}, {}, {}
            self.at_door = False
            self.load()
            return
        self.recount(measure=True)
        self.app.onbox_soon()
        self.look_left()

    def tabs(self):
        """[{key, label, items}]: the tabs (items None: still loading)."""
        if self.kinds is None:
            return [{"key": "all", "label": ALL, "items": None}]
        if self.vtype:
            return self.kinds
        made = (id(self.kinds), len(self.kinds), tuple(len(k["items"]) for k in self.kinds), id(self.f.h3))
        if self._tabs[0] != made:
            tabs = collection_tabs(self.kinds)
            for most in range(len(tabs) - 2, 2, -1):       # too wide in body with 24 between tabs: fewer
                if tab_width(self.f, [(t["key"], shown(t["label"]), "{:,}".format(len(t["items"]))) for t in tabs],
                             None, self.f.body, TAB_MIN_GAP) <= W - 2 * M:
                    break
                tabs = collection_tabs(self.kinds, most)
            self._tabs = (made, tabs)
            self._rail, self._major = {}, {}
            if self.tab is not None and all(t["key"] != self.tab for t in tabs):
                self.tab = "others"
        return self._tabs[1]

    def current_tab(self):
        tabs = self.tabs()
        k = next((t for t in tabs if t["key"] == self.tab), None)
        return k or tabs[0]

    def items(self):
        return self.current_tab()["items"] or []

    def sel(self):
        n = len(self.items())
        key = self.current_tab()["key"]
        i = self.sels[key] = max(0, min(self.sels.get(key, 0), n - 1)) if n else 0
        return i

    def current(self):
        """(the tab shown, the focused item), or (the tab, None) when it has nothing or the door
        has the focus (at_door)."""
        if self.kinds is None:
            return None, None
        k = self.current_tab()
        items = k["items"] or []
        if self.at_door or not items:
            return k, None
        return k, items[self.sel()]

    def state(self, it):
        """The box's side of a collection: {"here", "roms", "rest"}; here at once from RomM's
        game ids and what's on the box (App.here_ids: exact, games copied over by hand too, for
        every platform the app's index knows), counted once and kept until that changes; from
        its own games, each checked on the box, once they're in."""
        key = (it.get("param"), it["id"])
        st = self.box.setdefault(key, {})
        if "here" not in st:
            if st.get("roms") is not None:
                self.measure(st)
            else:
                st["here"] = min(len(self.here_ids.intersection(str(i) for i in it["rom_ids"])),
                                 it["count"] or len(it["rom_ids"]))
        return st

    def measure(self, st):
        """here, the size of the rest and how many platforms, from a collection's games, each
        checked on the box."""
        app = self.app
        here = rest = 0
        for r in st["roms"]:
            system = app.system_for(r)
            if system and app.library.is_installed(r, system):
                here += 1
            else:
                rest += r.get("fs_size_bytes") or 0
        st["here"], st["rest"] = here, rest
        st["plats"] = len({r.get("platform_id") for r in st["roms"]})

    def want_roms(self, it):
        """The focused collection's games (sizes, exact counts, the list it opens into), asked
        once it has kept the focus a moment; one collection at a time."""
        key = (it.get("param"), it["id"])
        if door(it) or self._busy or self.box.get(key, {}).get("roms") is not None:
            return
        if self.focus_since[0] != key:
            self.focus_since = (key, draw.NOW)
            return
        if draw.NOW - self.focus_since[1] < FOCUS_WAIT:
            return
        self.fetch_roms(it)

    def fetch_roms(self, it, then=None):
        """A collection's games in the background; then(roms) once they're in."""
        app, key = self.app, (it.get("param"), it["id"])
        st = self.box.setdefault(key, {})
        if st.get("roms") is not None:
            if then:
                then(st["roms"])
            return
        self._busy = key
        gen = self.gen

        def done(roms):
            self._busy = None
            if gen != self.gen or roms is None:
                return
            st["roms"] = roms
            self.measure(st)
            kept = [k for k, s in self.box.items() if s.get("roms") is not None and k != key]
            for old in kept[:max(0, len(kept) + 1 - ROMS_KEPT)]:
                self.box[old].pop("roms", None)
                self.box[old].pop("rest", None)
            if then:
                then(roms)

        def failed(e):
            self._busy = None
            app.toast(str(e), theme.RED)
        app.bg(lambda: app.api.roms_all(limit=250, cap=GameListScreen.HOLD_MAX, collection=key), done, failed)

    def free(self):
        """Free space once the queue has landed (None unknown), asked at most once a second."""
        now = time.time()
        if now - self._free[0] > 1.0:
            self._free = (now, self.app.free_after_queue())
        return self._free[1]

    def look(self):
        v = self.app.cfg.get("collections_look")
        return v if v in LOOKS else "cards"

    def set_look(self, look):
        """The look from now on, here and in Settings (saved)."""
        self.app.cfg["collections_look"] = look
        self.app.apply_config()

    def rail(self):
        """[(index, label)] where each letter starts in the tab shown (FAV: the favourites before
        A to Z); [] for a tab not in A to Z order (Top lists, by their N)."""
        k = self.current_tab()
        items = k["items"] or []
        if k["key"] in ("top", "lists") or not items:
            return []
        got = self._rail.get(k["key"])
        if got and got[0] == (id(items), len(items)):
            return got[1]
        starts = starts_of([FAV if it.get("fav") else letter_of(it["name"]) for it in items])
        self._rail[k["key"]] = ((id(items), len(items)), starts)
        return starts

    def letter(self):
        """The rail's label of the focused item."""
        starts, i = self.rail(), self.sel()
        return next((lab for at, lab in reversed(starts) if at <= i), None)

    # ---------------------------------------------------------------- input

    def nav_key(self):
        return self.current_tab()["key"], self.sel(), self.at_door

    def crumbs(self):
        if self.vtype:
            return [_("Collections"), shown(self.current_tab()["label"])]
        return [_("Collections")]

    def hints(self):
        k, it = self.current()
        if self.at_door:
            return [("A", _("Open")), ("Y", _("Search")), ("B", _("Back"))]
        if it is None:
            return [("B", _("Back"))]
        h = [("A", _("Open")), ("X", "%s · %s" % (pads.ACTIONS, _("View"))), ("Y", _("Search"))]   # (X › View: the looks)
        if len(self.rail()) > 1:
            h.append(("L2 R2", _("A–Z")))
        return h + [("B", _("Back"))]

    def action(self, a):
        if self.kinds is None or self.load_error or self.planning:
            return super().action(a)
        keys = [t["key"] for t in self.tabs()]
        cur = keys.index(self.current_tab()["key"])
        if a in ("l1", "r1"):
            if self.at_door:
                if a == "l1":
                    self.at_door = False
                    self.tab = keys[-1]
            else:
                self.tab = keys[max(0, min(len(keys) - 1, cur + (1 if a == "r1" else -1)))]
            return
        if a == "y":
            return self.search()
        if self.at_door:
            if a in ("down", "left") and self.items():
                self.at_door = False
            elif a == "ok":
                self.open_romm()
            elif a == "back":
                super().action(a)
            return
        k, it = self.current()
        if it is None:
            if a == "back":
                super().action(a)
            return
        lay = layout(self.look(), self.grid_area(), self.f)
        if a in ("left", "right", "up", "down"):
            to = move(self.sel(), a, len(k["items"]), lay.cols, lay.rows)
            if to is not None:
                self.sels[k["key"]] = to
        elif a in ("l2", "r2"):
            self.jump(a == "r2")
        elif a == "ok":
            self.open(it)
        elif a == "x":
            self.menu(it)
        else:
            super().action(a)

    def jump(self, forward):
        """L2/R2: to the first collection of the next (or this, then the previous) letter."""
        starts, i = self.rail(), self.sel()
        if len(starts) < 2:
            return
        g = max((k for k, (at, _l) in enumerate(starts) if at <= i), default=0)
        if forward:
            to = starts[g + 1][0] if g + 1 < len(starts) else None
        else:
            to = starts[g][0] if i > starts[g][0] else starts[g - 1][0] if g > 0 else None
        if to is not None:
            self.to_index(to, top=True)

    def to_index(self, i, top=False):
        """Focus item i (top: its row first in view)."""
        k = self.current_tab()
        self.sels[k["key"]] = i
        self.at_door = False
        if top:
            lay = layout(self.look(), self.grid_area(), self.f)
            self.tops[k["key"]] = follow(i // lay.cols, i // lay.cols, lay.rows,
                                         rows_of(len(k["items"] or []), lay.cols))

    def tap(self, i):
        """Touch: a first tap focuses the item, a second opens it."""
        if not self.at_door and self.sel() == i:
            self.action("ok")
        else:
            self.to_index(i)

    def tap_tab(self, key):
        if key == "door":
            if self.at_door:
                return self.open_romm()
            self.at_door = True
        else:
            self.tab, self.at_door = key, False

    def search(self):
        """Y: search the focused collection's games (all of RomM from a door)."""
        k, it = self.current()
        coll = it if it is not None and not door(it) else None
        self.app.push(SearchScreen(self.app, collection=coll))

    def open_romm(self):
        vt, label, _u = VIRTUAL_TYPES[0]
        self.app.push(CollectionScreen(self.app, vt, label))

    def open(self, it):
        app = self.app
        if it.get("screen") == "backlog":
            app.push(BacklogScreen(app))
        elif it.get("screen") == "statuses":
            status_chooser(app)
        elif it.get("screen"):
            app.push(MyListScreen(app, it["screen"]))
        elif it.get("browse"):
            app.push(CollectionScreen(app, it["browse"], it["name"]))
        else:
            app.push(self.list_of(it))

    def list_of(self, it):
        """The collection's games as a list (its games handed over when they're in already)."""
        st = self.box.get((it.get("param"), it["id"]), {})
        return GameListScreen(self.app, it["full"], collection=it, group=it["group"], static=st.get("roms"),
                              whole=it["count"] <= GameListScreen.HOLD_MAX)

    def look_entry(self):
        """The Actions row that switches the look in place: View ‹ Cards ›."""
        def step(d):
            self.set_look(LOOKS[(LOOKS.index(self.look()) + d) % len(LOOKS)])
        return (_("View"), _("Covers, cards or a list, for every collection"), step, _v(LOOK_NAMES[self.look()]),
                "choice")

    def menu(self, it):
        app = self.app
        if door(it):
            app.modal = ActionMenu(app, self.door_words(it)[0], [self.look_entry()],
                                   refresh=lambda: [self.look_entry()])
            return
        st = self.state(it)
        rest = it["count"] - st["here"]
        if not rest:
            dl = (_("Download the rest"), _("Every game is on this box already"), None)
        elif it["count"] > GameListScreen.HOLD_MAX:            # too many to hold whole: listed for the download
            dl = (_("Download the rest"), _n("{:,} games, skipping any already on this box",
                                             "{:,} games, skipping any already on this box", it["count"]).format(it["count"]),
                  lambda: self.download_rest(it))
        else:
            sub = _n("{:,} game", "{:,} games", rest).format(rest)
            if st.get("rest") is not None:
                sub += " · " + human_size(st["rest"])
            if st["here"]:
                sub = _n("{what}, skipping the {n:,} already here", "{what}, skipping the {n:,} already here",
                         st["here"]).format(what=sub, n=st["here"])
            dl = (_("Download the rest"), sub, lambda: self.download_rest(it))
        e = [(_("Open"), "", lambda: app.push(self.list_of(it))),
             compare_entry(app, it["full"], collection=it),
             (_("Game night"), _n("Roll its only game for tonight", "Roll one of its {:,} games for tonight",
                                  it["count"]).format(it["count"]),
              lambda: app.push(GameNightScreen(app, Scope.collection(app, it)))),
             dl]
        if it.get("param") in rommlib.TRACK_PARAMS:
            e.append(None)
            if app.kept(it):
                e.append((_("Stop keeping it on this box"), _("Its games stay; new ones no longer download by themselves"),
                          lambda: self.keep(it, False)))
            else:
                e.append((_("Keep on this box"), _("Games added to it in RomM download by themselves"),
                          lambda: self.keep(it, True)))
        left = self.left_rows(it)
        go = [danger_row(_n("Delete {:,} game that left it", "Delete {:,} games that left it", len(left)).format(len(left)),
                         _("Frees %s, after you confirm") % human_size(sum(r["size"] for r in left)),
                         lambda: self.delete_left(it))] if left else []
        app.modal = ActionMenu(app, it["full"], e + [None, self.look_entry()] + go,
                               refresh=lambda: e + [None, self.look_entry()] + go)

    def keep(self, it, on):
        """Keep the collection on this box (and offer its games that aren't here yet, as Download
        the rest does), or stop. The Kept tab follows, the focus staying on the collection."""
        app = self.app
        app.keep_collection(it, on)
        if self.lists is not None and not self.vtype:
            self.kinds = group_collections(*self.lists, kept=app.kept)
            key = "kept" if on else self.current_tab()["key"]
            tab = next((t for t in self.tabs() if t["key"] == key), None) or self.tabs()[0]
            self.tab, self.at_door = tab["key"], False
            self.sels[tab["key"]] = next((i for i, x in enumerate(tab["items"] or [])
                                          if x.get("param") == it["param"] and x["id"] == it["id"]), 0)
        if not on:
            app.toast(_("%s is no longer kept on this box") % it["full"])
            return
        app.toast(_("Keeping %s on this box") % it["full"], theme.GREEN)
        if it["count"] - self.state(it)["here"]:
            self.download_rest(it)

    def download_rest(self, it):
        app = self.app

        def listed(roms):
            if app.modal is not None or app.stack[-1] is not self:
                app.toast(_("List ready — press {X} on the collection again to download it"), theme.AMBER)
                return
            app.queue_many(roms, _("Download %s?") % it["full"])
        if it["count"] > GameListScreen.HOLD_MAX:            # too many to hold whole: listed for the download
            app.bulk_download(_("Download %s?") % it["full"], [(it["full"], {"collection": (it.get("param"), it["id"])},
                                                                it["count"])], what=_("Every game of the collection."))
            return
        if self.box.get((it.get("param"), it["id"]), {}).get("roms") is None:
            app.toast(_("Listing %s…") % it["full"])
        self.fetch_roms(it, listed)

    # ---------------------------------------------------------------- drawing

    def grid_area(self):
        """The grid's room: the frame's, less the letter rail's at the right."""
        return with_rail(frame()[2])

    def foot(self, it):
        """(mark, words, colour) of a collection's count: "4 of 12 here", or "12 games"."""
        return foot_words(self.state(it)["here"], it["count"])

    def kind_line(self, it, tab):
        """The small line over a name where a tab mixes kinds (All, Kept, Others): every
        collection's kind (kind_one), so the column reads the same on every row; none where
        the tab's collections are all of one kind."""
        if tab not in ("all", "kept", "others"):
            return ""
        items = self.current_tab()["items"] or []
        got = self._major.get(tab)
        if not got or got[0] != (id(items), len(items)):
            got = self._major[tab] = ((id(items), len(items)), len({kind_one(x) for x in items}) > 1)
        return kind_one(it) if got[1] else ""

    def draw(self, c):
        hero, ty, area = frame()
        self.rects = {}
        if self.box_ver != self.app.onbox.version:
            self.recount()
        k, it = self.current()
        f = self.f
        if self.load_error:
            hero_words(c, f, hero, _v(self.LOAD_ERROR_HEAD), _("Collections"), size="compact",
                       body=_("%s. Go back and open it again to try once more.") % self.load_error.rstrip("."),
                       state=("failed", _("Not loaded"), None))
            self.draw_tabs(c, ty)                # (no empty cells under it: the hero says what to do)
            return
        if self.kinds is None:
            hero_words(c, f, hero, _("Loading…"), _("Collections") if not self.vtype else shown(ROMM), size="compact")
            self.draw_tabs(c, ty)
            placeholder_cells(c, layout(self.look(), self.grid_area(), f))
            return
        if self.at_door:
            self.hero_romm(c, hero)
        elif it is None:
            self.hero_empty(c, hero, k)
        elif door(it):
            self.hero_door(c, hero, it)
        else:
            self.want_roms(it)
            self.hero_collection(c, hero, it)
        self.draw_tabs(c, ty)
        self.draw_grid(c, k)

    def tab_note(self, k):
        items = k["items"] or []
        if not items or k["key"] in ("top", "lists"):
            return ""
        return _("Favourites first, then A to Z") if items[0].get("fav") else _("A to Z")

    def draw_tabs(self, c, ty):
        f = self.f
        tabs = [(t["key"], shown(t["label"]), "{:,}".format(len(t["items"])) if t["items"] is not None else "")
                for t in self.tabs()]
        k = self.current_tab()
        door_ = None
        x1 = W - M
        pill = _("Search")
        pw = search_pill_width(f, pill)
        if self.kinds is not None and not self.load_error and \
                tab_width(f, tabs, door_) + 24 + pw <= W - 2 * M:     # the Search pill when the row has room
            search_pill(c, f, W - M, ty, pill, self.app, self.search)
            x1 = W - M - pw - 24
        self.tab_rects = tab_row(c, f, ty, tabs, None if self.at_door else k["key"], self.tab_note(k), door=door_,
                                 app=self.app, on_tap=self.tap_tab, x1=x1, door_on=self.at_door, min_gap=TAB_MIN_GAP)

    def draw_grid(self, c, k):
        app, f = self.app, self.f
        items = k["items"]
        area = self.grid_area()
        lay = layout(self.look(), area, f)
        if items is None:                                  # (Browse by RomM: this type still loading)
            placeholder_cells(c, lay)
            return
        if not items:
            return self.draw_empty(c, k, area)
        n = len(items)
        sel = None if self.at_door else self.sel()
        key = k["key"]
        cur_top = self.tops.get(key, 0)
        top = self.tops[key] = follow(cur_top, sel // lay.cols if sel is not None else cur_top, lay.rows,
                                      rows_of(n, lay.cols))
        in_view = cells(lay, top, n)
        for i, r in in_view:
            app.hit(r, lambda i=i: self.tap(i))
            self.rects[i] = r
            if i != sel:
                self.draw_item(c, lay.look, items[i], r, False, key)
        for i, r in in_view:
            if i == sel:
                self.draw_item(c, lay.look, items[i], r, True, key)
        starts = self.rail()
        rr = rail_rect(frame()[2])
        if len(starts) > 1:
            letter_rail(c, f, rr, starts, self.letter() if sel is not None else None, app,
                        lambda i: self.to_index(i, top=True))
        elif rows_of(n, lay.cols) > lay.rows:
            total = rows_of(n, lay.cols)
            scrollbar(c, (rr.centerx - 2, area.top, 4, area.height), lay.rows / total, top / (total - lay.rows))

    def draw_item(self, c, look, it, r, on, tab):
        app = self.app
        slot = ("coll", it.get("param"), it["id"])
        if door(it):
            title, about = self.door_words(it)
            return door_tile(c, self.f, r, look, title, about, on, slot)
        cells_ = self.art.cells(it)
        kept = app.kept(it) is not None
        foot = self.foot(it)
        fav = bool(it.get("fav")) and bool(self.rail()) and self.rail()[0][1] == FAV   # (the rail's star leads to them)
        if look == "covers":
            set_cover(c, app, r, it["name"], cells_, foot, on, slot, kept, fav=fav)
        elif look == "list":
            st = self.state(it)
            set_row(c, app, r, it["name"], cells_, self.kind_line(it, tab), foot,
                    st["here"] / it["count"] if it["count"] else 0, on, slot, kept, fav=fav)
        else:
            set_card(c, app, r, it["name"], cells_, self.kind_line(it, tab), foot, on, slot, kept, fav=fav)

    def draw_empty(self, c, k, area):
        if self.vtype and k["key"] in VIRTUAL_ABOUT:
            err = k.get("error")
            shelf_message(c, self.f, area, _("Couldn't load %s") % shown(k["label"]) if err else
                          _("Nothing under %s") % shown(k["label"]), err or _v(VIRTUAL_ABOUT[k["key"]][0]),
                          theme.RED if err else None)
            return
        shelf_message(c, self.f, area, _("No collections"),
                      _("Make some in RomM and they show up here, grouped by their names.") + " " +
                      _("RomM's own groupings, by genre, series and more, are on the last tab, RomM's lists."))

    # ---------------------------------------------------------------- the hero

    def door_words(self, it):
        """(title, what it is) of a door to your RomM lists or a RomM grouping."""
        if it.get("screen") == "backlog":
            return shown(BACKLOG), _("Your RomM list")
        if it.get("screen") == "playing":
            return shown(PLAYING), _("Your RomM list")
        if it.get("screen") == "statuses":
            return shown(STATUSES), _("Your RomM lists")
        return shown(it["name"]), _("RomM's own grouping")

    def hero_romm(self, c, hero):
        hero_words(c, self.f, hero, shown(ROMM), _("RomM's own collections, and your RomM lists"),
                   body=_("Every game in RomM, grouped by genre, franchise, series, company and game mode. Your "
                          "Backlog, Now playing and statuses are there too."),
                   size="compact")

    def hero_empty(self, c, hero, k):
        if self.vtype and k["key"] in VIRTUAL_ABOUT:
            if k["items"] is None:
                return hero_words(c, self.f, hero, _("Loading…"), shown(k["label"]), size="compact")
            return hero_words(c, self.f, hero, shown(k["label"]), _("RomM's own grouping"),
                              body=_v(VIRTUAL_ABOUT[k["key"]][1]), size="compact")
        hero_words(c, self.f, hero, _("No collections"), _("Collections"),
                   body=_("Make collections in RomM's web page: they show up here, grouped by their names, with "
                          "how much of each is on this box."), size="compact")

    def hero_door(self, c, hero, it):
        title, sub = self.door_words(it)
        if it.get("screen") == "backlog":
            # i18n: Backlogged is RomM's own name for the status: write it as RomM's web page shows it in your language
            body = _("The games you marked as Backlogged in RomM, with what fits on this box now.")
        elif it.get("screen") == "playing":
            # i18n: Now Playing is RomM's own name for the mark: write it as RomM's web page shows it in your language
            body = _("The games you marked as Now Playing in RomM, with what fits on this box now.")
        elif it.get("screen") == "statuses":
            names = ", ".join(_v(rommlib.LIST_LABELS[k]) for k in rommlib.STATUS_LISTS)
            # i18n: %s lists RomM's own names for its statuses: "Incomplete, Finished, Retired..."
            body = _("Your games by the status you gave them in RomM: %s.") % names
        else:
            body = _v(VIRTUAL_ABOUT[it["browse"]][1])
        hero_words(c, self.f, hero, title, sub, body=body, size="compact")

    def hero_meta(self, it, st):
        """"Series, 64 games, 12 platforms" (the platforms once its games are in)."""
        parts = [kind_one(it),
                 _n("{:,} game", "{:,} games", it["count"]).format(it["count"])]
        if st.get("plats"):
            parts.append(_n("%d platform", "%d platforms", st["plats"]) % st["plats"])
        return ", ".join(p for p in parts if p)

    def hero_collection(self, c, hero, it):
        app = self.app
        collection_art(c, app, self.art.cells(it), hero)
        st = self.state(it)
        n = it["count"]
        left = len(self.left_rows(it))
        facts = [_n("{:,} game that left it is still here", "{:,} games that left it are still here",
                    left).format(left) if left else _("Kept on this box: new games download by themselves")] \
            if app.kept(it) is not None else []
        hero_words(c, self.f, hero, draw.literal(it["name"]), self.hero_meta(it, st), body=draw.literal(it.get("about") or ""),
                   chip=_("Favourite") if it.get("fav") else None, facts=facts, size="compact",
                   state=(set_mark(st["here"], n), here_sentence(st["here"], n, st.get("rest"), self.free()), None))
