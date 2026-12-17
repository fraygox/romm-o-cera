"""A game list (platform, collection, search results) and Search."""
import os
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.draw import (_wide, COVER_BOX, fit_line, focus_box, marquee, measure, rich_text, rom_title, rrect, scroll_text,
                       text, wrap)
from rbui.screens.base import letter_of, ListScreen
from rbui.screens.gamebrowse import BOX_FILTERS, GameBrowse
from rbui.screens.compare import compare_entry
from rbui.screens.game import GameScreen, layout_facts
from rbui.screens.gamenight import GameNightScreen, Scope
from rbui.screens.text_input import KeyboardScreen
from rbui.screens.versions import also, also_line, versions_entry
from rbui.widgets.keyboard import Keyboard
from rbui.modals import ActionMenu, DownloadConfirm, InfoDialog, ManageMenu
from rbui.widgets.factsheet import facts
from rbui.widgets.hero import game_verb, rom_year, verb_button, VERB_H
from rbui.widgets.tiles import cover
from rbui.widgets.gamegrid import short_platform
from rbui.widgets.layout import split


REGION_ABBR = {"USA": "US", "Europe": "EU", "Japan": "JP", "World": "World", "Australia": "AU",
               "Brazil": "BR", "Korea": "KR", "China": "CN", "Germany": "DE", "France": "FR",
               "Spain": "ES", "Italy": "IT", "UK": "UK", "Asia": "Asia"}


GAME_LIST, GAME_PANEL = split(676)      # a list beside RomM's record (Games from RomM on this box)

JUNK_MARKERS = ("~hack~", "~unlicensed~", "~prototype~", "~demo~", "~homebrew~", "(proto",
                "(beta", "(demo", "(sample", "(hack", "(pirate", "(unl)")


def rank_search(query, items):
    """RomM's search order is effectively alphabetical ('~Hack~', 'BS …' first).
    Re-rank the first page: real titles containing every query word, USA/World
    releases, Latin names first; hacks/protos/BS broadcasts last. Stable."""
    words = [w for w in query.lower().split() if w]

    def key(rom):
        name = (rom.get("name") or rom.get("fs_name_no_ext") or "").lower()
        fs = (rom.get("fs_name") or "").lower()
        score = 0
        if not all(w in name for w in words):
            score += 4
        if name.startswith(query.lower()) or name.startswith("the " + query.lower()):
            score -= 1
        if any(m in name or m in fs for m in JUNK_MARKERS):
            score += 6
        if any(_wide(ch) for ch in name):
            score += 3
        regions = [r.lower() for r in (rom.get("regions") or [])]
        if any(r in ("usa", "world") for r in regions):
            score -= 2
        elif any(r in ("europe", "uk", "australia") for r in regions):
            score -= 1
        return score
    return sorted(items, key=key)


def more_like(app, rom):
    """RomM's similar games to rom, as a list of their own."""
    name = rom.get("name") or rom.get("fs_name_no_ext")

    def done(roms):
        if not roms:
            app.toast(_("RomM has no similar games for %s") % name, theme.AMBER)
            return
        app.push(GameListScreen(app, _("Games like %s") % name, static=roms))
    app.bg(lambda: app.api.similar(rom["id"]), done)


class GameListScreen(GameBrowse, ListScreen):
    """A list of games (a platform's, a collection's, search results, More like this, Recommended
    for you, Recently added) in the Spotlight language (rbui/screens/gamebrowse.py): the focused
    game in the hero, the All / On this box / Not here tabs (LB/RB), the count of what's on this
    box with its meter and Search (Y), Covers or List, the letter rail (L2/R2) when the list is in
    name order. Paged from RomM, a page at a time where the cursor is; a collection of HOLD_MAX
    games or fewer, and a fixed list, are held whole and filtered here.

    On this box and Not here for a paged list: RomM can't filter by what's on this box, so the box
    answers. Once the first page is in, the whole list (with the list's own filters) is listed from
    RomM in the background keeping only the games this box has (Library.is_installed, the rule the
    ticks follow), each cut to what a row and a download need: that's the On this box tab, and its
    length the count (no listing at all when no game folder of the list's systems holds a game;
    for a list of more than SCAN_AUTO games across many platforms, only when the tab is chosen).
    Not here is RomM's list with those left out, read page after page as the cursor moves (no
    letter jumps there; when nothing is here it's the whole list, paged as All is)."""
    PAGE = 60
    REGION_CHOICES = [(None, N_("All regions")), (["USA", "World"], N_("USA + World")),
                      (["Europe", "World"], N_("Europe + World")), (["Japan"], N_("Japan"))]
    PLAYER_CHOICES = [(0, N_("Any")), (2, "2+"), (3, "3+"), (4, "4+")]     # the party filter: n or more players
    HOLD_MAX = 1000         # a collection this size or less is held whole and filtered here (downloads: any size)
    SCAN_AUTO = 5000        # a list across many platforms this size or less is checked against the box at once
    PICKS, PICK_ALL, PICK_WHAT = True, False, "games"
    JUMP, JUMP_OFF = N_("A–Z"), N_("A–Z jump works in full lists sorted by name")
    KEEP = rommlib.BULK_FIELDS + ("rom_user", "platform_display_name", "has_notes")   # a game found on this box

    def __init__(self, app, title, platform=None, collection=None, search=None,
                 order_by="name", static=None, why=None, crumb=N_("More like this"), group=None, whole=False):
        """collection with whole: every game of it is fetched (up to HOLD_MAX) and held here;
        without: paged from RomM as a platform's list is. group: the collection's shelf, for the
        crumbs."""
        super().__init__(app)
        self.static = static          # a fixed list (e.g. "More like this"): no paging/filters
        self.why = why or {}          # rom id -> why it's listed (Recommended for you), the hero's lead
        self.crumb = crumb            # a fixed list's breadcrumb (marked with N_: translated when shown)
        self.group = group
        self.only_verified = False
        self.hide_junk = False
        self.title = title
        self.platform = platform
        self.collection = collection
        if collection and collection.get("id") is not None:      # Home's Collections tab: opened lately first
            rommlib.note_collection_opened(collection.get("param"), collection["id"], app.cfg.get("url") or "")
        self.search = search
        self.order_by = order_by
        self.region_i = 0
        self.players = 0              # the party filter: only games for this many players or more (0: any)
        self.box_filter = "all"       # the tabs: "all", "here" (on this box), "away" (not here)
        self.counts = {}              # a held list's tab counts: {"all", "here", "away"}
        self.counts_sig = None        # the queue they were counted against
        self.all_total = None         # how many RomM lists with this list's filters (the All tab)
        self.scan = {"sig": None, "state": None, "items": [], "redo": False}   # On this box, for a paged list
        self.bios = None              # [(missing, firmware)] RomM can supply
        self.ps4 = None               # RomM's zips of PS4 system modules worth installing
        self.whole = bool(collection and whole)
        self.fetching_whole = self.whole and static is None
        self.reset()
        if self.fetching_whole:
            col = (collection["param"], collection["id"])

            def got(roms):
                self.fetching_whole = False
                self.static = roms or []
                self.reset()

            def failed(e):
                self.fetching_whole = False
                self.static = []
                self.load_failed("items")(e)
                self.total = 0
            app.bg(lambda: app.api.roms_all(limit=250, cap=self.HOLD_MAX, collection=col), got, failed)
        if platform and platform.get("_system"):
            app.bg(lambda: rommlib.bios_offer(app.api, platform["_system"], platform["id"]),
                   lambda offers: setattr(self, "bios", offers), lambda e: None)
            self._look_for_ps4()

    @property
    def pills(self):
        """A whole collection, once its games are in (Download the rest)."""
        return self.whole and self.static is not None

    @property
    def held(self):
        """The list is in memory (a fixed list or a whole collection): filtered and counted here."""
        return self.static is not None

    @property
    def hide_installed(self):
        """(The Not here tab.)"""
        return self.box_filter == "away"

    def box_ok(self, rom):
        return self.box_filter == "all" or (self.box_filter == "here") == self.installed(rom)

    def set_box_filter(self, i):
        key = BOX_FILTERS[i][0]
        if key == self.box_filter:
            return
        cur = self.focused_rom()
        self.box_filter = key
        self.reset()
        if cur is not None and self.held:                   # the same game keeps the focus when it's there
            self.sel = next((k for k, r in enumerate(self.items) if r and r["id"] == cur["id"]), 0)
        if key == "here" and not self.held:
            self.want_scan(asked=True)
            self.show_scan()

    def cycle_box_filter(self, step=1):
        keys = [k for k, _ in BOX_FILTERS]
        self.set_box_filter((keys.index(self.box_filter) + step) % len(keys))

    @property
    def regions(self):
        return self.REGION_CHOICES[self.region_i][0]

    def nothing_here(self):
        """The box was asked and holds none of this list."""
        sc = self.scan
        return sc["state"] == "done" and sc["sig"] == self.scan_sig() and not sc["items"]

    @property
    def dense(self):
        """Not here on a paged list: RomM's pages read in order with the games here left out
        (offsets shift as rows are dropped), unless nothing of the list is here."""
        return self.box_filter == "away" and self.static is None and not self.nothing_here()

    def reset(self):
        # items is a sparse list (None = row not fetched yet) once total is known,
        # so jumping to a letter loads just that page, not everything before it
        self.items = []
        self.total = None
        self.load_error = None
        self.pending = set()
        self.failed = {}          # offset -> (retry after, failures)
        self.starts = []          # [(offset, letter)] from RomM's char_index
        self.sel = 0
        self.scroll = 0
        self.gen = getattr(self, "gen", 0) + 1
        self.bubble, self.bubble_until = None, 0.0
        self.server_off, self.server_total, self.exhausted = 0, None, False
        self.__dict__.pop("_local_starts", None)
        if self.fetching_whole:
            return                    # the whole collection is on its way: nothing to page
        if self.static is not None:
            self.count_held()
            self.items = [r for r in self.static if self.party_ok(r) and self.box_ok(r)]
            self.total = self.server_total = len(self.items)
            self.exhausted = True
            return
        if self.scan["sig"] != self.scan_sig():
            self.scan.update(sig=None, state=None, items=[])
            self.all_total = None
        if self.box_filter == "here":
            return self.show_scan()
        self.fetch_page(0)

    def count_held(self):
        """A held list's tab counts, against what's on the box now."""
        here = sum(1 for r in self.static if self.party_ok(r) and self.installed(r))
        n = sum(1 for r in self.static if self.party_ok(r))
        self.counts = {"all": n, "here": here, "away": n - here}
        self.counts_sig = self.queue_sig()

    def queue_sig(self):
        """What changes when a download lands or a game goes: the queue's length and what runs."""
        d = self.app.downloader
        return len(d.jobs), d.active_count(), sum(1 for j in d.jobs if j.state == rommlib.Job.DONE)

    # -- On this box for a paged list (see the class)
    def scan_sig(self):
        """The list's filters as RomM is asked them: a change asks the box again."""
        return (self.search, (self.platform or {}).get("id"), (self.collection or {}).get("id"), self.order_by,
                tuple(self.regions or ()), self.only_verified, self.hide_junk, self.players)

    def scan_systems(self):
        """The systems whose folders this list's games would be in."""
        if self.platform:
            return [self.platform.get("_system")]
        return [p.get("_system") for p in self.app.platforms]

    def any_game_here(self):
        """A quick look: does any folder of the list's systems hold a game at all?"""
        for system in dict.fromkeys(filter(None, self.scan_systems())):
            try:
                if any(rommlib.is_game_name(n, system) for n in os.listdir(os.path.join(rommlib.ROMS_ROOT, system))):
                    return True
            except OSError:
                continue
        return False

    def want_scan(self, asked=False, again=False):
        """List what of this list is on the box (see the class); asked: the tab was chosen (a big
        list across many platforms is listed only then); again: the box changed since."""
        sc, sig = self.scan, self.scan_sig()
        if self.static is not None or (self.all_total is None and not asked):
            return
        if sc["state"] == "busy":
            sc["redo"] = sc["redo"] or again or sc["sig"] != sig
            return
        if sc["sig"] == sig and sc["state"] == "done" and not again:
            return
        big = not self.platform and (self.all_total or 0) > self.SCAN_AUTO
        if big and not asked and self.box_filter != "here":
            sc.update(sig=sig, state="skip", items=[])
            return
        if not self.any_game_here():
            sc.update(sig=sig, state="done", items=[], redo=False)
            self._scanned()
            return
        sc.update(sig=sig, state="busy", redo=False)
        app, lib = self.app, self.app.library
        query = lambda off, n: self._query(off, n)       # noqa: E731

        def keep(r):
            system = app.system_for(r)
            return bool(system) and lib.is_installed(r, system)

        def done(items):
            if sc["sig"] != sig:
                return
            redo = sc["redo"]
            sc.update(state="done", items=items or [], redo=False)
            if redo:
                return self.want_scan(again=True)
            self._scanned()

        def failed(e):
            if sc["sig"] == sig:
                sc.update(state="failed", error=str(e) or e.__class__.__name__, redo=False)
                if self.box_filter == "here":
                    self.show_scan()
        app.bg(lambda: app.api.roms_all(limit=250, query=query, keep=keep, fields=self.KEEP), done, failed)

    def _scanned(self):
        self.scan["at"] = self.queue_sig()
        if self.box_filter == "here":
            cur = self.focused_rom()
            self.show_scan()
            if cur is not None:
                self.sel = next((k for k, r in enumerate(self.items) if r and r["id"] == cur["id"]), self.sel)
            self.clamp()
        elif self.box_filter == "away" and self.nothing_here() and not self.starts:
            self.reset()                                     # nothing here after all: Not here pages as All

    def show_scan(self):
        """The On this box tab of a paged list: the games the box has, once they're listed."""
        sc = self.scan
        self.exhausted = True
        if sc["state"] == "done" and sc["sig"] == self.scan_sig():
            self.items = [r for r in sc["items"] if self.installed(r)]
            self.total = self.server_total = len(self.items)
            self.load_error = None
        elif sc["state"] == "failed":
            self.items, self.total, self.load_error = [], 0, sc.get("error")
        else:
            self.items, self.total = [], None
        self.__dict__.pop("_local_starts", None)

    def check_box_changed(self):
        """A download landed or a game went: a held list counts again; a paged list asks the box
        again (a big one when you come back to it)."""
        sig = self.queue_sig()
        if self.static is not None:
            if sig != self.counts_sig:
                self.count_held()
            return
        sc = self.scan
        if sc["state"] == "done" and sc.get("at") != sig and (self.all_total or 0) <= self.SCAN_AUTO:
            sc["at"] = sig
            self.want_scan(again=True)

    def enter(self):
        if self.static is None and self.scan["state"] in ("done", "failed"):
            self.want_scan(again=True)

    def crumbs(self):
        if self.collection:             # the collection's own name is the last crumb
            return [_("Collections")] + ([_v(self.group)] if self.group else []) + \
                [self.collection.get("name") or self.title]
        if self.static is not None:
            return [_v(self.crumb)]
        out = []
        if self.platform and not self.search:
            out.append(_("Platforms"))
        if self.search:
            out.append(_("Search"))
            if self.platform:
                out.append(self.platform.get("display_name") or self.platform["name"])
            out.append(_('"%s"') % self.search)
        else:
            out.append(self.title)
        return out

    @property
    def loading(self):
        return self.total is None

    def _pids(self):
        if self.platform:
            return [self.platform["id"]]
        if self.search or self.order_by == "id_desc":
            return [p["id"] for p in self.app.platforms]
        return None

    def _query(self, offset, limit, char_index=False, players=None):
        """One page from RomM with this list's filters (blocking); players: another party
        filter than the list's own (Game night's)."""
        app, pids = self.app, self._pids()
        players = self.players if players is None else players
        counts = rommlib.party_values(app.player_counts, players) if players else None
        if players and not counts:
            return {"items": [], "total": 0}           # no game in the library is for that many players
        if self.order_by == "id_desc":
            p = {"offset": offset, "limit": limit, "with_char_index": "false",
                 "with_filter_values": "false", "with_rom_id_index": "false",
                 "order_by": "id", "order_dir": "desc", "platform_ids": pids}
            if self.regions:
                p["regions"], p["regions_logic"] = self.regions, "any"
            if self.only_verified:
                p["verified"] = "true"
            if self.hide_junk and app.junk:
                p["tags"], p["tags_logic"] = app.junk, "none"
            if counts:
                p["player_counts"], p["player_counts_logic"] = counts, "any"
            return app.api.get("/api/roms", p)
        return app.api.roms(platform_ids=pids, search=self.search, offset=offset, limit=limit,
                            order_by=self.order_by, char_index=char_index, regions=self.regions,
                            verified=self.only_verified,
                            exclude_tags=app.junk if self.hide_junk else None, player_counts=counts,
                            collection=(self.collection["param"], self.collection["id"])
                            if self.collection else None)

    def party_ok(self, rom):
        """A game the party filter keeps (a fixed list filters here; RomM filters the rest)."""
        return not self.players or \
            rommlib.max_players((rom.get("metadatum") or {}).get("player_count")) >= self.players

    def installed(self, rom):
        system = self.app.system_for(rom)
        return bool(system) and self.app.library.is_installed(rom, system)

    def rail_starts(self):
        """Where each letter starts: RomM's char_index for a paged list (rows not loaded yet jump
        too); a held list (or the On this box tab) in name order, from its own names."""
        if self.dense:
            return []
        if self.static is None and self.box_filter != "here":
            return self.starts
        if self.order_by != "name" or self.search:
            return []
        key = (id(self.items), len(self.items))
        got = self.__dict__.get("_local_starts")
        if got and got[0] == key:
            return got[1]
        out, seen = [], set()
        for i, r in enumerate(self.items):
            lab = letter_of(rom_title(r)) if r is not None else None
            if lab is None:
                out = []
                break
            if not out or out[-1][1] != lab:
                if lab in seen:                         # not in name order: no jumps
                    out = []
                    break
                seen.add(lab)
                out.append((i, lab))
        self.__dict__["_local_starts"] = (key, out)
        return out

    def pick_key(self, rom):
        return rom["id"]

    def pickable(self, rom):
        return bool(self.app.system_for(rom)) and self.rom_status(rom)[0] != "installed"

    def unpickable_why(self, rom):
        return _("Already on this box") if self.app.system_for(rom) else _("No Batocera system for this platform")

    def picked(self):
        return list(self.picks.values())        # rows far from the cursor are dropped (forget_far): picks stay

    def fetch_page(self, offset):
        if self.static is not None or self.box_filter == "here":
            return
        if self.dense:
            return self._fetch_dense()
        if offset in self.pending:
            return
        if self.failed.get(offset, (0, 0))[0] > time.time():
            return                                 # failed a moment ago: back off
        self.pending.add(offset)
        app, gen = self.app, self.gen
        first = self.total is None
        want_ci = first and self.order_by == "name" and not self.search
        limit = 250 if self.search and offset == 0 else self.PAGE

        def done(page):
            if gen != self.gen:
                return
            self.pending.discard(offset)
            self.load_error = None
            total = page.get("total", len(page.get("items", [])))
            self.server_total = total
            if self.total is None or total != self.total:
                self.items = (self.items + [None] * total)[:total]
                self.total = total
            got = page.get("items", [])
            if self.search and offset == 0:
                got = rank_search(self.search, got)
            for k, rom in enumerate(got):
                if offset + k < total:
                    self.items[offset + k] = rom
            self.forget_far()
            self.refresh_menu()
            if want_ci and page.get("char_index"):
                merged = {}
                for ch, off in page["char_index"].items():
                    lab = letter_of(ch)
                    if off < total and (lab not in merged or off < merged[lab]):
                        merged[lab] = off
                self.starts = sorted((off, lab) for lab, off in merged.items())
            if self.all_total != total:
                self.all_total = total
                self.want_scan()

        def err(e):
            if gen != self.gen:
                return
            self.pending.discard(offset)
            if self.total is None:
                self.total = 0
                self.load_error = str(e) or e.__class__.__name__     # not "No games found": it couldn't ask
            n = self.failed.get(offset, (0, 0))[1] + 1
            self.failed[offset] = (time.time() + min(60, 5 * 2 ** (n - 1)), n)
            if n == 1:
                app.toast(str(e), theme.RED)             # once per page, not every retry
        app.bg(lambda: self._query(offset, limit, want_ci), done, err)

    def _fetch_dense(self):
        """Sequential pages, installed games filtered out, until there's a
        screenful past the cursor (or the list ends)."""
        if "dense" in self.pending or self.exhausted:
            return
        self.pending.add("dense")
        app, gen, off = self.app, self.gen, self.server_off

        def done(page):
            if gen != self.gen:
                return
            self.pending.discard("dense")
            got = page.get("items", [])
            self.server_total = page.get("total", 0)
            self.server_off = off + len(got)
            self.exhausted = not got or self.server_off >= self.server_total
            self.items.extend(r for r in got if not self.installed(r))
            self.total = len(self.items)
            self.refresh_menu()
            if self.all_total != self.server_total:
                self.all_total = self.server_total
                self.want_scan()
            if gen == self.gen and not self.exhausted and len(self.items) < self.sel + 3 * self.ROWS:
                self._fetch_dense()

        def err(e):
            if gen != self.gen:
                return
            self.pending.discard("dense")
            self.exhausted = True
            if not self.items:
                self.load_error = str(e) or e.__class__.__name__
            self.total = len(self.items)
            app.toast(str(e), theme.RED)
        app.bg(lambda: self._query(off, 120), done, err)

    KEEP_ROWS = 600     # rows kept either side of the cursor: RomM's records are ~16 KB each

    def forget_far(self):
        """Drop loaded pages far from the cursor (paging a 60,000-game platform
        end to end kept every record: ~1 GB); ensure() fetches them again on
        the way back. Only the sparse, page-addressed lists."""
        if self.static is not None or self.dense or self.box_filter == "here" or len(self.items) <= 2 * self.KEEP_ROWS:
            return
        lo = max(0, (self.sel - self.KEEP_ROWS) // self.PAGE * self.PAGE)
        hi = (self.sel + self.KEEP_ROWS) // self.PAGE * self.PAGE + self.PAGE
        for start in range(0, len(self.items), self.PAGE):
            if (start + self.PAGE <= lo or start >= hi) and self.items[start] is not None:
                self.items[start:start + self.PAGE] = [None] * len(self.items[start:start + self.PAGE])

    def ensure(self, i):
        """Make sure the page holding row i is loaded (or loading)."""
        if self.static is not None or self.box_filter == "here":
            return
        if self.dense:
            if i >= len(self.items) - self.ROWS:
                self._fetch_dense()
            return
        if self.total is None or not (0 <= i < self.total):
            return
        start = (i // self.PAGE) * self.PAGE
        if any(r is None for r in self.items[start:start + self.PAGE]):
            self.fetch_page(start)

    def wants_page(self, i):
        self.ensure(i)

    # -- actions ------------------------------------------------------------
    def action(self, a):
        if a in ("l1", "r1"):
            return self.cycle_box_filter(1 if a == "r1" else -1)
        if a == "y":                                # Search, in every list of games
            return self.open_search()
        if self.browse_nav(a):
            if a in ("l2", "r2"):
                self.ensure(self.sel)              # the letter's page (the top of the list now)
            self.ensure(self.sel + self.ROWS)
        elif self.pick_action(a):
            if a == "ok":
                self.ensure(self.sel + self.ROWS)
        elif a == "ok" and self.focused_rom() is not None:
            self.open_game(self.focused_rom())
        else:
            super().action(a)

    def open_search(self):
        self.app.push(SearchScreen(self.app, platform=self.platform, collection=self.collection))

    def game_why(self, rom):
        return self.why.get(rom["id"])

    def page_rom(self, i):
        """Row i's game for the game page's previous/next (None while its page loads)."""
        self.ensure(i)
        return self.items[i] if 0 <= i < len(self.items) else None

    def open_menu(self):
        self.menu_rom = self.focused_rom()
        super().open_menu()

    def menu_title(self):
        if self.collection:
            return self.collection.get("full") or self.title
        if self.static is not None or self.search:
            return self.title if self.static is not None else _('Results for "%s"') % self.search
        return self.title

    def pick_entries(self, roms):
        size = sum(r.get("fs_size_bytes") or 0 for r in roms)
        return [(_n("Download {:,} picked", "Download {:,} picked", len(roms)).format(len(roms)), human_size(size),
                 self._download_marked)]

    def game_entries(self, rom):
        """The focused game's rows at the top of X: its download (or, on the box, its own menu:
        Play now, delete...), its page, More like this, its other versions."""
        app = self.app
        e = []
        st = self.rom_status(rom)[0]
        if st == "installed" and app.system_for(rom):
            e += [x for x in ManageMenu(app, rom, then=lambda: self.want_scan(again=True)).entries if x]
        elif app.system_for(rom):
            dl = game_verb(app, rom)
            e.append((dl["label"], dl.get("detail", ""), (lambda: setattr(app, "modal", DownloadConfirm(app, rom)))
                      if dl["kind"] == "go" else None))
        e.append((_("Open the game page"), _("Facts, screenshots and your RomM notes"), lambda: self.open_page(rom)))
        e.append((_("More like this"), rom_title(rom), lambda: self._more_like(rom)))
        e += versions_entry(app, rom, lambda r: app.push(GameScreen(app, r, source=self)))
        return e

    def list_actions(self):
        """Actions first (they close the menu); list_controls() change the
        list in place while the menu stays open."""
        e = []
        cur = getattr(self, "menu_rom", None)
        if self.pills:                              # a whole collection: what isn't here yet, first
            away = [r for r in self.static if not self.installed(r)]
            e.append((_("Download the rest"), _n("{n:,} game · {size}", "{n:,} games · {size}", len(away)).format(
                n=len(away), size=human_size(sum(r.get("fs_size_bytes") or 0 for r in away)))
                if away else _("Every game is on this box already"), self._download_rest if away else None))
        if cur is not None:
            e += self.game_entries(cur)
        shown = self.total if self.dense or self.static is not None else self.server_total
        if shown != 0:
            e.append((_("Game night"), ((_n("Roll one of these {:,} games for tonight",
                                            "Roll one of these {:,} games for tonight", shown).format(shown)
                                         if shown != 1 else _("Roll the one game in this list")) if shown else
                                        _("Roll a game from this list for tonight")), self.game_night))
        tot = self.all_total if self.all_total is not None else self.server_total
        if self.pills:
            pass
        elif self.static is not None:
            n = len([r for r in self.items if r])
            if n:
                e.append((_("Download every game in this list"),
                          _n("{:,} game, skipped if it's already on this box",
                             "{:,} games, skipping any already on this box", n).format(n), self._download_all))
        elif tot is None:
            e.append((_("Download every game in this list"), _("Counting games…"), None))
        elif tot:
            e.append((_("Download every game in this list"),
                      _n("{:,} game, skipped if it's already on this box",
                         "{:,} games, skipping any already on this box", tot).format(tot), self._download_all))
        if (self.platform or self.collection) and not self.search and (self.static is None or self.whole):
            e.append(compare_entry(self.app, self.menu_title(), self.platform, self.collection))
        if self.platform:
            sy = self.platform["_system"]
            e.append((_("Fill in game info for roms/%s") % sy,
                      _("Art, videos, descriptions from RomM for games already here"),
                      lambda: InfoDialog.start(self.app, [(sy, [self.platform["id"]])])))
        if self.bios:
            n = len(self.bios)
            e.append((_("Get BIOS for %s") % (self.platform.get("display_name") or self.platform["_system"]),
                      _n("%d file from RomM, checksum-verified", "%d files from RomM, checksum-verified", n) % n,
                      self._fetch_bios))
        if self.ps4:
            e.append((_("Install PS4 system modules"), self.app.ps4_progress() or _("Your own, from RomM, for shadPS4"),
                      lambda: self.app.get_ps4_modules(self.ps4, self._look_for_ps4)))
        return e

    def list_controls(self):
        e = [self.look_control()]
        if self.static is None and not self.search and not self.collection:
            e.append((_("Sort"), "", lambda d=1: self._toggle_sort(),
                      _("Newest first") if self.order_by == "id_desc" else _("A to Z"), "choice"))
        if self.static is None:
            e.append((_("Region"), "", self._cycle_region, _v(self.REGION_CHOICES[self.region_i][1]), "choice"))
        e.append((_("Show"), "", lambda d=1: self.cycle_box_filter(d), _v(dict(BOX_FILTERS)[self.box_filter]),
                  "choice"))
        e.append((_("Players"), "", self._cycle_players, self.player_label(), "choice"))
        if self.static is None:
            e.append((_("Hide prototypes, demos and hacks"), "", self._toggle_junk, self.hide_junk, "switch"))
            e.append((_("Only checksum-verified dumps"), "", self._toggle_verified, self.only_verified, "switch"))
        return e

    def refresh_menu(self):
        m = self.app.modal
        if isinstance(m, ActionMenu) and getattr(m.refresh, "__self__", None) is self:
            m.reload()

    def _more_like(self, rom):
        more_like(self.app, rom)

    def night_scope(self):
        """Where Game night rolls from when opened here: this list with its filters, its party
        filter left to Game night's own."""
        where = self.menu_title()
        if self.static is not None:
            return Scope(where, pool=list(self.static))
        filtered = self.search or self.regions or self.hide_junk or self.only_verified
        col = (self.collection["param"], self.collection["id"]) if self.collection else None
        pids = self._pids() or [p["id"] for p in self.app.platforms]
        whole = self.platform and not filtered and not col
        return Scope(where, query=lambda off, lim, n: self._query(off, lim, players=n),
                     random=None if filtered else {"platform_ids": pids, "collection": col},
                     systems={self.platform["_system"]} if whole else None,
                     pids=[self.platform["id"]] if whole else None)

    def game_night(self):
        self.app.push(GameNightScreen(self.app, self.night_scope()))

    def _toggle_junk(self):
        app = self.app
        if not self.hide_junk and app.junk is None:
            def done(tags):
                app.junk = rommlib.junk_tags(tags)
                self.hide_junk = True
                self.reset()
                if app.stack[-1] is self:
                    self.refresh_menu()
            app.bg(app.api.all_tags, done)
            return
        self.hide_junk = not self.hide_junk
        self.reset()

    def _toggle_verified(self):
        self.only_verified = not self.only_verified
        self.reset()

    def _toggle_sort(self):
        self.order_by = "name" if self.order_by == "id_desc" else "id_desc"
        self.reset()

    def player_label(self):
        return _v(next(lab for n, lab in self.PLAYER_CHOICES if n == self.players))

    def _cycle_players(self, step=1):
        """The party filter's next (or previous) size. RomM filters by its own
        player count values, so the first use asks it for them."""
        app = self.app
        ns = [n for n, _ in self.PLAYER_CHOICES]
        want = ns[(ns.index(self.players) + step) % len(ns)]
        if want and app.player_counts is None and self.static is None:
            if getattr(self, "_asking_players", False):
                return
            self._asking_players = True

            def done(f):
                self._asking_players = False
                app.player_counts = [c for c in f.get("player_counts") or [] if isinstance(c, str)]
                if app.stack[-1] is not self:
                    return                   # the list was closed meanwhile: no fetch for it
                self.players = want
                self.reset()
                self.refresh_menu()

            def failed(e):
                self._asking_players = False
                app.toast(str(e), theme.RED)
            app.bg(app.api.rom_filters, done, failed)
            return
        self.players = want
        self.reset()

    def _cycle_region(self, step=1):
        self.region_i = (self.region_i + step) % len(self.REGION_CHOICES)
        self.reset()

    def _unpick(self):
        self.picks.clear()
        self.picking = False

    def _queue_many(self, roms, title):
        self.app.queue_many(roms, title, self._unpick)

    def _download_marked(self):
        self._queue_many(self.picked(), _("Download picked games?"))

    def _download_rest(self):
        """A whole collection: what isn't on the box yet, whatever the tab shows."""
        self._queue_many([r for r in self.static if not self.installed(r)],
                         _("Download %s?") % (self.collection.get("full") or self.title))

    def _download_all(self):
        app = self.app
        if self.static is not None:                # "More like this": exactly what's shown
            return self._queue_many([r for r in self.items if r], _("Download this whole list?"))
        whole = bool(self.platform) and not (self.search or self.regions or self.hide_junk or self.only_verified
                                             or self.players or self.collection)
        what = (_("%s, every game.") if whole else _("%s, with this list's filters.")) % self.title
        app.bulk_download(_("Download this whole list?"), [(self.title, {"query": lambda off, n: self._query(off, n)},
                                                         self.all_total)],
                          whole=whole, after=self._unpick, what=what)

    def _look_for_ps4(self):
        app, platform = self.app, self.platform
        if platform["_system"] == "ps4":
            app.bg(lambda: rommlib.ps4_modules_state(rommlib.ps4_module_zips(app.api, [platform["id"]]))["offer"],
                   lambda zips: setattr(self, "ps4", zips), lambda e: None)

    def _fetch_bios(self):
        app, offers, system = self.app, self.bios, self.platform["_system"]

        def done(written):
            self.bios = [o for o in offers if o[0]["file"] not in written]
            app.toast(_("BIOS installed: %s") % ", ".join(os.path.basename(w) for w in written), theme.GREEN)
        app.bg(lambda: rommlib.fetch_bios(app.api, offers, system), done)

    def hints(self):
        return self.browse_hints()

    def rom_status(self, rom):
        return self.app.rom_status(rom)

    # -- what the hero and the tab row say (GameBrowse's hooks)
    def browse_title(self):
        return self.title if not self.search else _('Results for "%s"') % self.search

    def browse_meta(self):
        if self.collection:
            return _v(self.collection.get("kind") or self.group or "")
        if self.platform and self.platform.get("_system") and not self.search:
            return _("Its games go to roms/%s") % self.platform["_system"]
        return ""

    def here_total(self):
        if self.static is not None:
            if self.fetching_whole or not self.counts.get("all"):
                return None
            return self.counts["here"], self.counts["all"]
        sc = self.scan
        if sc["state"] == "done" and sc["sig"] == self.scan_sig() and self.all_total:
            return min(len(sc["items"]), self.all_total), self.all_total
        return None

    def total_known(self):
        return self.all_total if self.static is None else self.counts.get("all")

    def filter_note(self):
        flt = [lab for on, lab in ((self.regions, _v(self.REGION_CHOICES[self.region_i][1])),
                                   (self.players, _("%d+ players") % self.players),
                                   (self.picks, _n("{:,} picked", "{:,} picked", len(self.picks)).format(len(self.picks))))
               if on]
        if self.order_by == "id_desc" and not self.search:
            flt.insert(0, _("Newest first"))
        return ", ".join(flt)

    def search_label(self):
        if self.platform:
            name = short_platform(self.platform.get("display_name") or self.platform.get("name") or "")
            if name and measure(self.f.small, name) <= 150:
                return _("Search %s") % name
        return _("Search")

    def is_loading(self):
        return self.loading or self.fetching_whole or (
            self.box_filter == "here" and self.static is None and self.scan["state"] in (None, "busy", "skip"))

    def list_failed(self):
        return self.load_error if not self.items else None

    def empty_words(self):
        filtered = self.regions or self.players or self.hide_junk or self.only_verified
        if self.box_filter == "here":
            return (_("None of these games is on this box yet"),
                    _("Download one from its page, or the whole list from {X} Actions."))
        if self.box_filter == "away":
            return _("Every game is on this box already"), ""
        if filtered:
            return _("No games found"), _("Nothing matches the filters: {X} Actions changes them.")
        if self.search:
            return _("No games found"), _("No game in RomM has “%s” in its name.") % self.search
        return _("No games found"), ""

    def row_col(self, rom):
        if self.platform is None:
            p = self.app.platform_by_id.get(rom.get("platform_id")) or {}
            return short_platform(p.get("display_name") or p.get("name") or rom.get("platform_display_name")
                                  or rom.get("platform_slug") or "")
        return ", ".join(rom.get("regions") or [])

    def draw(self, c):
        self.check_box_changed()
        self.draw_browse(c)

    # -- the old side panel's record (Games from RomM on this box draws it)
    def draw_detail(self, c, rom):
        app = self.app
        p = self.pan
        rrect(c, theme.PANEL, p, 16)
        cov = pygame.Rect((p.left + 24, p.top + 24), COVER_BOX)
        if app.cover(rom):
            cover(c, app, rom, cov, fit=True)
        else:
            rrect(c, theme.BG2, cov, 10)
            text(c, self.f.small, _("no cover") if rom["id"] in app.covers and
                 app.covers[rom["id"]] is None else "…", cov.center, theme.FAINT, "center")
        tx, tw = cov.right + 20, p.right - cov.right - 44
        y = p.top + 24
        title = rom_title(rom)
        tl = wrap(self.f.h3, title, tw)
        tf, lh = (self.f.h3, 25) if len(tl) <= 3 else (self.f.body, 22)
        y = scroll_text(c, tf, title, (tx, y, tw, 5 * lh), theme.TEXT, key=rom["id"], line_h=lh,
                        slot="detail-title").bottom + 8
        why = getattr(self, "why", {}).get(rom["id"])    # (Games from RomM draws this panel too)
        if why:                                    # Recommended for you: RomM's reason, first
            text(c, self.f.small, _("Why"), (tx, y), theme.FAINT)
            used = scroll_text(c, self.f.cond, why, (tx, y + 17, tw, 3 * 20), theme.ACCENT_HI, key=rom["id"],
                               line_h=20, slot="detail-why")
            y += 25 + used.height
        md = rom.get("metadatum") or {}
        plat = app.platform_by_id.get(rom.get("platform_id"))
        year = rom_year(rom)
        size, fmt = human_size(app.rom_bytes(rom)), ""
        lay = app.layout(rom)
        if lay:
            size, fmt = layout_facts(size, lay)
        # action area
        ar = pygame.Rect(p.left + 24, p.bottom - 76, p.width - 48, VERB_H)
        self.app.hit(ar, lambda: self.panel_verb(rom))
        st, j = self.rom_status(rom)
        system = app.system_for(rom)
        notes = (st == "failed") + bool(system and not self.picking and st not in ("installed", "active")
                                        and self.variants(rom, system))
        bottom = ar.top - 12 - 22 * max(1, notes)       # above the button and its notes; a long one scrolls
        y = facts(c, self.f, [
            (_("Platform"), (plat.get("display_name") or plat["name"]) if plat else
             (rom.get("platform_display_name") or "?")),
            (_("Released"), year),
            (_("Genre"), ", ".join((md.get("genres") or [])[:2])),
            (_("Players"), md.get("player_count") or ""),
            (_("Size"), size),
            (_("Format"), fmt),
            (_("Achievements"), (_("%(n)d · %(points)d points") % dict(zip(("n", "points"), ra))) if (ra := rommlib.ra_summary(rom)) and ra[0] else ""),
            (_("Manual"),
             _("Included") if rommlib.manual_path(rom) else ""),    # i18n: the game's manual comes with it
        ], (tx, y, tw, max(42, bottom - y)), cols=1, key=rom["id"], slot="detail-facts").bottom
        # summary
        sy = max(y, cov.bottom) + 18
        summ = rom.get("summary") or ""
        if summ and bottom - sy >= 20:                  # a long fact list leaves none: no summary over the button
            scroll_text(c, self.f.small, summ, (p.left + 24, sy, p.width - 48, bottom - sy), theme.DIM,
                        key=rom["id"], line_h=20, slot="detail-summary")
        if system and self.picking and st != "installed":           # A picks here
            on = self.pick_key(rom) in self.picks
            verb_button(c, self.f, ar, _("Unpick") if on else _("Pick"), "quiet" if on else "go",
                        _n("{:,} picked", "{:,} picked", self.pick_count()).format(self.pick_count()))
            return
        verb_button(c, self.f, ar, glyph="", **game_verb(app, rom, (st, j), play=_("On this box"),
                                                         play_detail="roms/%s" % system,
                                                         go_detail=_("to roms/%s") % system))
        line = also_line(self.f.small, *also(app, rom), ar.width)
        if not notes and line:                          # (the line kept free above the button)
            text(c, self.f.small, line, (ar.left, ar.top - 22), theme.ACCENT_HI, maxw=ar.width)
        if system and st not in ("installed", "active"):
            yy = ar.top - 22
            if st == "failed":
                text(c, self.f.small, j.message, (ar.left, yy), theme.RED, maxw=ar.width)
                yy -= 22
            var = self.variants(rom, system)
            if var:
                text(c, self.f.small, _("Already here: {name} +{n} more").format(name=var[0], n=len(var) - 1)
                     if len(var) > 1 else _("Already here: %s") % var[0],
                     (ar.left, yy), theme.AMBER, maxw=ar.width)

    def variants(self, rom, system):
        """Other versions of this game on the box (cached per rom)."""
        cache = self.__dict__.setdefault("_variants", {})
        if rom["id"] not in cache:
            if len(cache) > 300:
                cache.clear()
            cache[rom["id"]] = self.app.library.variants(rom, system)
        return cache[rom["id"]]


from rbui.screens.search import SearchScreen  # noqa: E402,F401  (Search lives in search.py; Home and Y find it here)
