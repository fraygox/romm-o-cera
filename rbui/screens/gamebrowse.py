"""What every list of games shares (a platform's games, an opened collection, search results,
Backlog and your status lists), in the Spotlight language: a compact hero showing the focused game,
the tab row with the All / On this box / Not here filters (LB/RB) and, at its right, how much of
the list is on this box with its meter and the Search pill (Y); under it the games in one of two
looks, Covers or List (Settings › Game lists look, or X › View), with the letter rail (L2/R2) at
the right when the list is in name order. A plays a game that's on this box and opens the page of
one that isn't; X: Actions.

GameBrowse is a mix-in for a ListScreen: the screen keeps its rows (listed(): a list, None for a
row whose page is still loading) and says what the tab row and the hero need through the hooks
under "the screen's"."""
import time

import pygame
import rommlib
from rommlib import tr as _, trv as _v, N_
from rbui import draw, pads, theme
from rbui.ahead import beside
from rbui.theme import T, W
from rbui.draw import measure, rom_title
from rbui.screens.game import GameScreen
from rbui.widgets import gamegrid as gg, gamesort
from rbui.screens.base import letter_jump, letter_of
from rbui.widgets.spotlight import (a_verb, game_art, game_lead, game_mark, game_meta, game_score, scored_line, here_sentence, hero_frame,
                                    hero_rect, hero_words, M, set_mark, shelf_message, shot_strip, state_line,
                                    TAB_UNDER_HERO, tab_row, tab_row_need, TEXT_W)

BOX_FILTERS = [("all", N_("All")), ("here", N_("On this box")), ("away", N_("Not here"))]
LOOKS = ("list", "compact", "covers")       # X › View steps through them in this order
CONTENT_BOTTOM = 662        # 12 above the hint bar's rule


def strip_h():
    """The Compact look's hero: a strip as tall as its title (h2) and one state line, grown with
    the text."""
    return 22 + T(32) + 4 + T(24) + 12


def frame(look="list"):
    """(hero, tab row y, the content's rect): the compact hero (the Compact look: a strip, so more
    rows fit), the tab row under it, the covers or rows from tab row + T(44) to CONTENT_BOTTOM,
    stopping before the letter rail."""
    if look == "compact":
        hero = hero_rect("compact", height=strip_h())
        ty = hero.bottom + TAB_UNDER_HERO
    else:
        hero, ty = hero_frame("compact")
    top = gg.content_top(ty)
    return hero, ty, pygame.Rect(M, top, W - 2 * M - gg.RAIL_W, CONTENT_BOTTOM - top)


def tile_geometry(grid):
    """The Covers look in grid: (tile w, tile h, x gap, rows): 10 across, 2 rows, 3:4 covers, as
    tall as TILE_H when there's room."""
    rows = gg.TILE_ROWS
    th = min(gg.TILE_H, (grid.height - (rows - 1) * gg.TILE_GAP - 10) // rows)
    tw = th * 3 // 4
    gap = (grid.width - gg.PER * tw) / (gg.PER - 1)
    return tw, th, gap, rows


class GameBrowse(gamesort.Sorted):
    """The mix-in (see the module). The screen keeps box_filter ("all", "here", "away")."""
    DETAIL_WAIT = 0.25              # seconds a game keeps the focus before its whole record is asked
    JUMP = N_("A–Z")
    JUMP_OFF = None
    box_filter = "all"
    pending_at = None

    # ---------------------------------------------------------------- the screen's
    def browse_title(self):
        """The list's name (the hero's title when no game has the focus)."""
        return ""

    def browse_meta(self):
        """What the list is, under its name in the hero."""
        return ""

    def here_total(self):
        """(here, total) for the count at the tab row's right; None while it isn't known."""
        return None

    def total_known(self):
        """How many games the whole list holds (the count while what's here isn't known), or None."""
        return None

    def filter_note(self, short=False):
        """The list's order and own filters in words (a small note after the tabs), or "". short: for less room."""
        return self.sort_note(short)

    def search_label(self):
        return _("Search")

    def open_search(self):
        pass

    def cycle_box_filter(self, step=1):
        pass

    def set_box_filter(self, i):
        pass

    def rail_starts(self):
        """[(index, letter)] where each letter starts, when the list is in name order; else []."""
        return []

    def own_starts(self, rows):
        """rail_starts() of games held here, from their own names (a list of names in no order: [])."""
        field = self.order.field
        if field not in gamesort.LEXICAL + ("listed",):
            return []
        got = self.__dict__.get("_local_starts")
        if got and got[0] is rows and got[1] == (len(rows), field):
            return got[2]
        out, seen = [], set()
        for i, r in enumerate(rows):
            lab = letter_of(gamesort.lexical(r, field)) if r is not None else None
            if lab is None:
                out = []
                break
            if not out or out[-1][1] != lab:
                if lab in seen:                         # not in name order: no jumps
                    out = []
                    break
                seen.add(lab)
                out.append((i, lab))
        self.__dict__["_local_starts"] = (rows, (len(rows), field), out)
        return out

    def list_failed(self):
        """Why the list couldn't load, or None."""
        return getattr(self, "load_error", None)

    def is_loading(self):
        return bool(getattr(self, "loading", False))

    def empty_words(self):
        """(title, words) for an empty list (or filter tab)."""
        return _("No games found"), ""

    def row_col(self, rom):
        """The List look's column beside the exception: the region, or the platform in a list of many."""
        return ""

    def row_mark(self, rom):
        """"+N" for an entry that stands for N more versions: said in the column, and alone when the
        column is left out (col_says_something: a search with one result is still marked)."""
        n = self.more_versions(rom)
        return "+%d" % n if n else ""

    def more_versions(self, rom):
        """How many other versions of the game this row stands for (a list of one entry per game), else 0."""
        return 0

    def extra_exception(self, rom):
        """An exception of the screen's own for a game not here and not downloading (Backlog's
        "Waits for space"), as gamegrid's exc tuple, or None."""
        return None

    def game_why(self, rom):
        """RomM's reason it recommends this game, or None."""
        return None

    def open_page(self, rom):
        self.app.push(GameScreen(self.app, rom, self.game_why(rom), source=self))

    def wants_page(self, i):
        """Make sure row i's page is loaded or loading (a paged list)."""

    # ---------------------------------------------------------------- the look
    @property
    def look(self):
        v = self.app.cfg.get("game_look")
        return v if v in LOOKS else rommlib.DEFAULT_CONFIG.get("game_look", "list")

    def set_look(self, look):
        """List, Compact or Covers, kept in config.json (Settings shows the same)."""
        if look not in LOOKS or look == self.look:
            return
        self.app.cfg["game_look"] = look
        self.app.save_config()
        self.scroll = 0
        self.visible()

    def toggle_look(self, step=1):
        self.set_look(LOOKS[(LOOKS.index(self.look) + step) % len(LOOKS)])

    def look_control(self):
        """The X menu's row that switches the look in place."""
        return (_("View"), "", lambda d=1: self.toggle_look(d), gg.look_label(self.look), "choice")

    def row_h(self):
        """A row's height in the List look, or the Compact look's shorter one (grows with the text)."""
        return T(gg.COMPACT_ROW_H if self.look == "compact" else gg.ROW_H)

    def row_gap(self):
        return gg.COMPACT_ROW_GAP if self.look == "compact" else gg.ROW_GAP

    @property
    def ROW_H(self):
        """The pitch from one row of the list (or of covers) to the next."""
        if self.look == "covers":
            return tile_geometry(frame()[2])[1] + gg.TILE_GAP
        return self.row_h() + self.row_gap()

    @property
    def ROWS(self):
        """How many games one screen shows: a page."""
        grid = frame(self.look)[2]
        if self.look == "covers":
            return gg.PER * tile_geometry(grid)[3]
        return max(1, (grid.height + self.row_gap()) // (self.row_h() + self.row_gap()))

    def visible(self, rows=None):
        """The indexes on screen (scrolled so sel's is one of them); covers scroll a row of 10 at a time."""
        n = len(self.listed())
        if self.look != "covers":
            rows = rows or self.ROWS
            k = max(0, self.sel)
            if k < self.scroll:
                self.scroll = k
            elif k >= self.scroll + rows:
                self.scroll = k - rows + 1
            self.scroll = max(0, min(self.scroll, max(0, n - rows)))
            return range(self.scroll, min(n, self.scroll + rows))
        per, nrows = gg.PER, tile_geometry(frame()[2])[3]
        srow, row = self.scroll // per, max(0, self.sel) // per
        if row < srow:
            srow = row
        elif row >= srow + nrows:
            srow = row - nrows + 1
        last = max(0, (n - 1) // per - nrows + 1)
        srow = max(0, min(srow, last))
        self.scroll = srow * per
        return range(self.scroll, min(n, self.scroll + per * nrows))

    # ---------------------------------------------------------------- input
    def focused_rom(self):
        rows = self.listed()
        return rows[self.sel] if rows and 0 <= self.sel < len(rows) else None

    def browse_nav(self, a):
        """The d-pad over the list: the List look moves a row (left/right a page), Covers a cover
        (up/down a row of them); L2/R2 jump by letter. True when a was one of those."""
        n = len(self.listed())
        if a in ("l1", "r1"):
            return False
        if self.look == "covers" and n and a in ("up", "down", "left", "right"):
            d = {"up": -gg.PER, "down": gg.PER, "left": -1, "right": 1}[a]
            if a == "down" and self.sel + d >= n:
                if self.sel // gg.PER == (n - 1) // gg.PER:
                    return True                         # the last row already
                d = n - 1 - self.sel                    # a short last row: onto its last cover
            self.move(d)
            return True
        return self.nav(a)

    def jump_to_letter(self, letter):
        """The rail's letter tapped: to where it starts."""
        hit = next((s for s in self.rail_starts() if s[1] == letter), None)
        if hit:
            self.sel = hit[0]
            self.scroll = hit[0] if self.look != "covers" else hit[0] // gg.PER * gg.PER
            self.wants_page(self.sel)

    def letter_starts(self):
        return self.rail_starts()

    def jump(self, forward):
        """L2/R2: to the next or previous letter, its first game at the top."""
        hit = letter_jump(self.rail_starts(), self.sel, forward)
        if hit:
            self.sel = hit[0]
            self.scroll = hit[0] if self.look != "covers" else hit[0] // gg.PER * gg.PER
            self.bubble, self.bubble_until = hit[1], time.time() + 0.7
        return hit

    def open_game(self, rom):
        """A on a game: Play now when it's on this box (or why it can't start), else its page."""
        app = self.app
        if app.rom_status(rom)[0] == "installed" and app.system_for(rom):
            label, why, fn = app.play_entry(rom)
            if fn:
                return fn()
            return app.toast(why, theme.AMBER)
        self.open_page(rom)

    def tap_tab(self, key):
        keys = [k for k, _l in BOX_FILTERS]
        if key in keys:
            self.set_box_filter(keys.index(key))

    def tap_shot(self, rom, i):
        self.__dict__.setdefault("_shown_shot", {})[rom["id"]] = i

    def browse_hints(self, *own):
        """A (what it does to the focused game), X Actions, Y Search, L2 R2 when the list jumps,
        B: Back (while picking, A picks and X acts on the picks)."""
        rom = self.focused_rom()
        h = [("A", a_verb(self.app, rom))] if rom is not None else []
        # (X › View switches the look: the hint names it, so a first-timer sees where the looks are)
        h += [("X", "%s · %s" % (pads.ACTIONS, _("View"))), ("Y", _("Search"))] + list(own)
        back = _("Back")
        if getattr(self, "picking", False):
            n = self.pick_count()
            # i18n: Pick: the A button's hint that ticks the focused item, to act on several at once
            h = [("A", _("Pick")), ("X", rommlib.trn("Act on {:,}", "Act on {:,}", n).format(n) if n else pads.ACTIONS)] \
                + [x for x in h if x[0] not in ("A", "X")]
            back = _("Stop picking")
        if len(self.rail_starts()) > 1:
            h.append(("L2 R2", _v(self.JUMP)))
        return h + [("B", back)]

    # ---------------------------------------------------------------- the focused game's record
    def record(self, rom):
        """(record, pending): the row's record merged with RomM's whole one once it's here (asked
        when the game has kept the focus DETAIL_WAIT seconds; kept in app.details). pending: a note
        of yours may still come (nothing is drawn under the meta until it's in)."""
        app, rid = self.app, rom["id"]
        since = self.__dict__.get("_focus_since", (None, 0.0))
        if since[0] != rid:
            since = self.__dict__["_focus_since"] = (rid, draw.NOW)
        d = app.details.get(rid)
        if d is None:
            if draw.NOW - since[1] >= self.DETAIL_WAIT:
                d = app.detail(rom) or app.details.get(rid)
            else:
                self.pending_at = since[1] + self.DETAIL_WAIT
        if d:
            return dict(rom, **d), False
        return rom, d is None and rom.get("has_notes") is True

    def free_here(self):
        """Bytes free in the roms folder (None: it can't be read)."""
        return self.app.disk_free()

    def game_state(self, rom):
        """The hero's state line for a game: where it stands (a failed download says why)."""
        mark, words, frac = game_mark(self.app, rom, free=self.free_here())
        if mark == "failed":
            j = self.app.rom_status(rom)[1]
            if j is not None and getattr(j, "message", ""):
                words = "%s: %s" % (words, j.message)
        return mark, words, frac

    def exception(self, rom):
        """What marks a game in the list: ("here", "") the tick, ("absent", "") the empty ring (a
        shape on every row, never a word: the tabs and the hero say it in words, and a column never
        has a word on some of those rows and not on others), ("busy", "42%", frac), ("failed",
        why), or the screen's own (extra_exception)."""
        st, j = self.app.rom_status(rom)
        if st == "installed":
            return ("here", "")
        if st == "active":
            frac = (j.done_bytes / j.total_bytes) if j.total_bytes else 0.0
            if j.state == rommlib.Job.DOWNLOADING:
                return "busy", "%d%%" % (frac * 100), frac
            return "busy", _v(j.state), None        # (queued, unpacking: the busy mark, no bar without a number)
        if st == "failed":
            return "failed", _("Failed")
        return self.extra_exception(rom) or ("absent", "")

    # ---------------------------------------------------------------- drawing
    def draw_browse(self, c):
        app, f = self.app, self.f
        self.pending_at = None
        hero, ty, grid = frame(self.look)
        rows = self.listed()
        rom = self.focused_rom()
        if self.look == "compact":
            self.draw_strip(c, hero, rom)
        elif rom is not None:
            self.draw_game_hero(c, hero, rom)
        else:
            self.draw_list_hero(c, hero)
        ht = self.here_total()
        self.mostly_here = self.look != "covers" and bool(ht) and ht[0] * 2 > ht[1]
        failed = self.list_failed()
        if failed:
            shelf_message(c, f, grid, _v(self.LOAD_ERROR_HEAD),
                          _("%s. Go back and open it again to try once more.") % failed.rstrip("."), theme.RED)
        elif not rows:
            if self.is_loading():
                self.draw_placeholders(c, grid)
            else:
                title, words = self.empty_words()
                shelf_message(c, f, grid, title, words)
        elif self.look == "covers":
            self.draw_covers(c, grid, rows)
        else:
            self.draw_rows(c, grid, rows)
        starts = self.rail_starts()
        if len(starts) > 1 and rows:
            cur = next((lab for i, lab in reversed(starts) if i <= self.sel), starts[0][1])
            letters = list(dict.fromkeys(lab for _i, lab in starts))
            gg.letter_rail(c, f, grid.top, grid.bottom, letters, cur, app=app, on_tap=self.jump_to_letter)
        self.draw_head(c, ty)                  # (after the rows: a row is the first tap target)

    def draw_placeholders(self, c, grid):
        if self.look == "covers":
            tw, th, gap, nrows = tile_geometry(grid)
            for i in range(gg.PER * nrows):
                gg.blank_tile(c, (round(grid.left + (i % gg.PER) * (tw + gap)), grid.top + (i // gg.PER) * (th + gg.TILE_GAP),
                                  tw, th))
        else:
            pitch = self.row_h() + self.row_gap()
            for k in range(self.ROWS):
                draw.rrect(c, theme.BG2, (grid.left, grid.top + k * pitch, grid.width, self.row_h()), 8)

    def picked_state(self, rom):
        """True/False (its pick box) while picks show, else None."""
        if not (getattr(self, "PICKS", False) and self.showing_picks()):
            return None
        return self.pick_key(rom) in self.picks

    def draw_covers(self, c, grid, rows):
        app = self.app
        tw, th, gap, nrows = tile_geometry(grid)
        shown = list(self.visible())
        focus = None
        for i in shown:
            k = i - self.scroll
            r = pygame.Rect(round(grid.left + (k % gg.PER) * (tw + gap)), grid.top + (k // gg.PER) * (th + gg.TILE_GAP),
                            tw, th)
            app.hit(r, lambda i=i: self.tap_row(i))
            rom = rows[i]
            if rom is None:
                self.wants_page(i)
                gg.blank_tile(c, r)
                continue
            if i == self.sel:
                focus = (rom, r)
                continue
            gg.game_tile(c, app, rom, r, False, self.exception(rom), self.picked_state(rom), self.more_versions(rom))
        if focus:
            gg.game_tile(c, app, focus[0], focus[1], True, self.exception(focus[0]), self.picked_state(focus[0]),
                         self.more_versions(focus[0]))

    def col_says_something(self, rows):
        """Whether the List look's column (region, platform) tells rows apart: a list whose every
        loaded row says the same ("World" on each) leaves it out, as the state column does its norm.
        Looked at again when the list changes and every few seconds (as pages come in), not per frame."""
        key = (id(rows), len(rows), int(time.time() / 3))
        got = self.__dict__.get("_col_on")
        if got and got[0] == key:
            return got[1]
        seen = set()
        for r in rows[:5000]:
            if r is not None:
                seen.add(self.row_col(r))
                if len(seen) > 1:
                    break
        on = len(seen) > 1
        self._col_on = (key, on)
        return on

    def draw_rows(self, c, grid, rows):
        app = self.app
        pitch = self.row_h() + self.row_gap()
        focus = None
        col = self.row_col if self.col_says_something(rows) else self.row_mark
        for i in self.visible():
            r = pygame.Rect(grid.left, grid.top + (i - self.scroll) * pitch, grid.width, self.row_h())
            app.hit(r, lambda i=i: self.tap_row(i))
            rom = rows[i]
            if rom is None:
                self.wants_page(i)
                gg.blank_row(c, self.f, r)
                continue
            if i == self.sel:
                focus = (rom, r)
                continue
            gg.game_row(c, app, rom, r, False, self.exception(rom), col(rom), self.picked_state(rom))
        if focus:
            gg.game_row(c, app, focus[0], focus[1], True, self.exception(focus[0]), col(focus[0]),
                        self.picked_state(focus[0]))

    def draw_head(self, c, ty):
        """The tab row: the filters at the left, the count with its meter and the Search pill at the right."""
        app, f = self.app, self.f
        right = W - M
        pill = gg.search_pill(c, f, ty, self.search_label(), right, app=app, on_tap=self.open_search)
        right = pill.left - 24
        tabs = [(k, _v(lab), "") for k, lab in BOX_FILTERS]
        full = right - M - tab_row_need(f, tabs) - 24          # beside the tabs at their full size
        least = right - M - tab_row_need(f, tabs, smallest=True) - 24
        note = tuple(filter(None, (self.filter_note(), self.filter_note(short=True))))
        noted = 24 + measure(f.tiny, note[0]) if note else 0    # (the bar makes way for the note: the count says the same)
        ht = self.here_total()
        if ht is not None and ht[1] > 0:
            words_w = gg.count_width(f, *ht) - 16 - gg.COUNT_METER
            if words_w <= least:                               # (no room even beside the smallest tabs: the hero says it)
                right = gg.count_meter(c, f, ty, ht[0], ht[1], right,
                                       meter_on=gg.count_width(f, *ht) + noted <= full) - 24
        else:
            n = self.total_known()
            words = rommlib.trn("{:,} game", "{:,} games", n).format(n) if n else ""
            if words and measure(f.small, words) <= least:
                hh, sh = f.h3.get_height() / theme.K, f.small.get_height() / theme.K
                right = draw.text(c, f.small, words, (right, ty + hh - sh - 1), theme.DIM, "topright").left - 24
        self.tab_rects = tab_row(c, f, ty, tabs, self.box_filter,
                                 note, app=app, on_tap=self.tap_tab,
                                 x1=max(M + 200, right))

    def look_ahead(self, rom):
        """The artwork a next press shows is fetched once the focus rests (rbui/ahead.py)."""
        app, rows, vis = self.app, self.listed(), self.visible()
        per = gg.PER if self.look == "covers" else 1
        end = rows[min(len(rows) - 1, vis[-1] + max(2 * per, len(vis)))] if rows and len(vis) else None    # (pages still come in)
        app.ahead.want((id(self), rom["id"], self.sel, len(rows), vis, end is None),
                       lambda: app.art_ahead(beside(rows, self.sel, vis, per, True)))

    def draw_strip(self, c, hero, rom):
        """The Compact look's hero: the focused game's title and its state line (or the list's name
        and how much of it is here), its art at the right; the rest is on its page."""
        app, f = self.app, self.f
        score = None
        if rom is not None:
            game_art(c, app, rom, hero, None, 0)
            self.look_ahead(rom)
            title, state, score = rom_title(rom), self.game_state(rom), game_score(app, rom)
        else:
            ht = self.here_total()
            title = self.browse_title()
            state = (set_mark(*ht), here_sentence(*ht), None) if ht is not None and ht[1] > 0 else None
        y = hero.top + 22
        scored_line(c, f, title, (M, y), theme.TEXT, TEXT_W, (f.h2, f.h3), ("strip", "title"), score)
        if state:
            state_line(c, f, M, y + T(32) + 4, *state, width=TEXT_W, one_line=True)     # (the strip holds one)

    def draw_list_hero(self, c, hero):
        """No game has the focus (the list loads, or it's empty): the list's own words."""
        f = self.f
        ht = self.here_total()
        state = None
        if ht is not None and ht[1] > 0:
            state = (set_mark(*ht), here_sentence(*ht), None)
        meta = self.browse_meta()
        if self.is_loading() and not self.list_failed():
            meta = _("Loading…")
        hero_words(c, f, hero, self.browse_title(), meta, state=state, size="compact")

    def draw_game_hero(self, c, hero, rom):
        app, f = self.app, self.f
        rec, pending = self.record(rom)
        paths = rommlib.screenshot_paths(rec)
        known = "merged_screenshots" in rec or app.details.get(rom["id"]) is not None
        shots = len(paths) if known else None
        shown = self.__dict__.get("_shown_shot", {}).get(rom["id"], 0)
        game_art(c, app, rom, hero, shots, shown)
        self.look_ahead(rom)
        shot_strip(c, app, rom, shots or 0, shown, hero, on_tap=lambda i: self.tap_shot(rom, i))
        lead = game_lead(rec, None, self.game_why(rom))
        if lead is None:
            lead = self.variants_lead(rom)
        hero_words(c, f, hero, rom_title(rom), game_meta(app, rec), lead=lead, body=draw.literal(rec.get("summary") or ""),
                   state=self.game_state(rom), size="compact", pending=pending, score=game_score(app, rec))

    def variants_lead(self, rom):
        """Other versions of the game already on this box, as the hero's lead; None for none."""
        system = self.app.system_for(rom)
        if not system or self.app.rom_status(rom)[0] in ("installed", "active"):
            return None
        lib = self.app.library
        var = self.app.look(("variants", system, rom["id"]), lambda: lib.variants(rom, system), (id(lib), lib.changes),
                            lambda: lib.variants_known(rom, system))
        if not var:
            return None
        return _("Already here"), (_("{name} +{n} more").format(name=var[0], n=len(var) - 1) if len(var) > 1
                                   else var[0])

