"""Music: which of RomM's soundtracks EmulationStation plays as its menu music."""
import copy
import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import theme
from rbui.draw import fit_line, hline, leading, meter, scrollbar, text, text_lines, wrap
from rbui.theme import T, W
from rbui.widgets.layout import section_label
from rbui.widgets.rows import (BOTTOM, head_row, lead_help, M, row_h, row_height, ROW_GAP, side_title, SIDE_X, spot_row,
                               TOP as ROWS_Y)
from rbui.screens.base import ListScreen, Screen
from rbui.screens.text_input import TextInputScreen
from rbui.modals import Confirm


def plural_tracks(n):
    return _n("{:,} track", "{:,} tracks", n).format(n)


def cap_label(gb):
    return "%g GB" % gb if gb else _("No limit")


def minutes(secs):
    """ "68 min", "3 h 20 min"."""
    m = int(round((secs or 0) / 60))
    return _("%d min") % m if m < 100 else _("%(hours)d h %(minutes)02d min") % dict(zip(("hours", "minutes"), divmod(m, 60)))


def jukebox_failed(scr, attr):
    """The err callback of load_jukebox's totals: {} for them, and the reason kept for the screen to draw."""
    def failed(e):
        scr.load_error = str(e) or e.__class__.__name__
        setattr(scr, attr, {})
    return failed


def load_jukebox(scr):
    """Ask RomM, in the background, what its jukebox holds, onto scr: stats (its totals; {}
    when they couldn't be read), games ({rom id: RomM's music-games row}), playlists and
    favourites (how many are starred); lists_why says why the last two can't be read, when
    this token may not."""
    app, api = scr.app, scr.app.api
    app.bg(api.music_stats, lambda v: setattr(scr, "stats", v), jukebox_failed(scr, "stats"))
    app.bg(lambda: {g["rom_id"]: g for g in api.music_all("games") or []},
           lambda v: setattr(scr, "games", v), lambda e: setattr(scr, "games", {}))

    def no_lists(e):
        scr.playlists, scr.favourites = [], 0
        scr.lists_why = str(e) if isinstance(e, rommlib.ScopeMissing) else _("RomM didn't answer (%s)") % e
    app.bg(api.music_playlists, lambda v: setattr(scr, "playlists", v), no_lists)
    app.bg(lambda: api.music_page("favorites", 1)[1], lambda n: setattr(scr, "favourites", n),
           lambda e: setattr(scr, "favourites", 0))


class MusicScreen(ListScreen):
    """Menu music: a switch, the space it may take, and the sources that feed it (your RomM
    favourites, the games on this box, RomM playlists, single games, saved mixes). Each source is
    a switch; what's switched on adds up, and the app keeps its folder in EmulationStation's music
    folder in step. The master row on top says what's there; the column on the right, what the
    selected row means and, at its foot, what the last sync did."""
    LIST_W = 712                # the rows, as wide as Settings' (the help column beside them)
    ROW_H, ROWS = 56, 8         # a row and the gap under it (row_h() + ROW_GAP at Default)

    @property
    def HEAD(self):
        """The master switch's row, on top: it stays while the sources scroll."""
        return pygame.Rect(M, ROWS_Y, self.LIST_W, row_h())

    @property
    def LIST(self):
        """Where the sources go, under the master row."""
        top = ROWS_Y + row_h() + ROW_GAP + 4
        return pygame.Rect(M, top, self.LIST_W, BOTTOM - top)

    def __init__(self, app):
        super().__init__(app)
        self.sel = self.scroll = 0
        self.sources = app.music_sources()
        self.stats = None            # RomM's totals; {} when they couldn't be read
        self.playlists = None        # RomM's playlists; [] with lists_why set when this token may not read them
        self.lists_why = ""
        self.favourites = None       # how many tracks are starred
        self.games = None            # {rom id: RomM's music-games row}: names and counts for single games and the box
        self.here = set()            # rom ids on this box

    # ---------------------------------------------------------------- data

    def enter(self):
        app = self.app
        self.sources = app.music_sources()
        try:
            self.here = {int(k) for k in app.library.snapshot()}
        except Exception:                                # noqa: BLE001 — a count, never an error
            self.here = set()
        if self.games is None:                           # once: coming back from a list or the mix editor asks nothing again
            load_jukebox(self)

    def listed(self):
        return self.rows()

    def rows(self):
        """[(key, label, grey line, on or None, available)]: the switch, the sources, then the space."""
        cfg, s = self.app.cfg, self.sources
        out = [("on", _("Menu music"), "", bool(cfg["menu_music"]), True)]
        lists = not self.lists_why
        fav = _("Loading…") if self.favourites is None else _("%s you starred in RomM") % plural_tracks(self.favourites)
        out.append(("favourites", _("My RomM favourites"), fav if lists else _("Not available with this token"),
                    s["favourites"], lists))
        on_box = None if self.games is None else [g for rid, g in self.games.items() if rid in self.here]
        out.append(("on_box", _("Games on this box"),
                    _("Loading…") if on_box is None else
                    _n("%d of your games here has a soundtrack", "%d of your games here have a soundtrack", len(on_box))
                    % len(on_box),
                    s["on_box"], True))
        seen = set()
        for p in self.playlists or []:
            seen.add(p["id"])
            tracks = plural_tracks(p.get("track_count") or 0)
            out.append(("playlist:%d" % p["id"], p["name"],
                        _("Playlist · %(tracks)s · shared by %(owner)s") % {"tracks": tracks, "owner": p.get("owner_username", _("someone"))}
                        if p.get("is_public") else _("Playlist · %s · private") % tracks,
                        p["id"] in s["playlists"], True))
        for pid in s["playlists"]:
            if pid not in seen:                       # switched on earlier; not listed now (deleted, or not readable)
                out.append(("playlist:%d" % pid, _("A playlist RomM no longer lists"),
                            _("Not available with this token") if not lists else _("Switch it off to drop its tracks"),
                            True, True))
        for rid in s["games"]:
            g = (self.games or {}).get(rid)
            out.append(("game:%d" % rid, (g.get("name") or _("A game's soundtrack")) if g else _("A game's soundtrack"),
                        _("Soundtrack · %(tracks)s · %(platform)s") % {"tracks": plural_tracks(g.get("count") or 0), "platform": g.get("platform_name") or ""} if g else
                        (_("Loading…") if self.games is None else _("RomM has no soundtrack for it now")), True, True))
        for m in s["mixes"]:
            out.append(("mix:" + m["name"], m["name"], _("Mix · %s") % (mix_summary(m["filters"]) or _("every track")),
                        m["on"], True))
        n = len(self.games or {})
        out.append(("add_game", _("Add a game's soundtrack"),
                    _("Loading…") if self.games is None else _n("%d game in RomM has one", "%d games in RomM have one", n) % n,
                    None, True))
        out.append(("new_mix", _("New mix"), _("By game genre, music genre, artist, platform or decade"), None, True))
        out.append(("cap", _("Space for menu music"), _("The most these tracks may take on the box"), None, True))
        return out

    # ---------------------------------------------------------------- acting

    def crumbs(self):
        return self.trail(_("Menu music"))

    def hints(self):
        rows = self.rows()
        key = rows[min(self.sel, len(rows) - 1)][0]
        verb = _("Change") if key == "cap" else _("Open") if key in ("add_game", "new_mix") else \
            _("Turn on/off")        # i18n: the A button's hint on a music source: turns it on or off
        steps = [("LEFT RIGHT", _("Choose"))] if self.steps(rows[min(self.sel, len(rows) - 1)]) else []
        return [("A", verb)] + steps + ([("Y", _("Edit mix"))] if key.startswith("mix:") else []) + \
            [("X", _("Sync now")), ("B", _("Back"))]

    @staticmethod
    def steps(row):
        """Whether left and right change a row, as they change a setting's: a source or the master
        switch (left Off, right On), the space (its choices)."""
        key, on, ok = row[0], row[3], row[4]
        return key == "cap" or (on is not None and key not in ("add_game", "new_mix") and (ok or on))

    def step(self, row, d):
        app = self.app
        key, on = row[0], row[3]
        if key == "cap":
            ch = rommlib.MUSIC_CAP_CHOICES
            cur = app.cfg["menu_music_cap_gb"]
            k = max(0, min(len(ch) - 1, (ch.index(cur) if cur in ch else 0) + d))
            if ch[k] != cur:
                app.cfg["menu_music_cap_gb"] = ch[k]
                app.apply_config()
                app.sync_music()
        elif (d > 0) != bool(on):
            self.action("ok")

    def action(self, a):
        app = self.app
        rows = self.rows()
        if a == "ok":
            key, on, ok = (rows[min(self.sel, len(rows) - 1)][k] for k in (0, 3, 4))
            if not ok and on:
                self.switch_source(key, False)             # it can't be read, but it can always be switched off
            elif not ok:
                app.toast(self.lists_why or _("Not available"), theme.AMBER)
            elif key == "on":
                self.switch_all(not on)
            elif key == "cap":
                ch = rommlib.MUSIC_CAP_CHOICES
                cur = app.cfg["menu_music_cap_gb"]
                app.cfg["menu_music_cap_gb"] = ch[(ch.index(cur) + 1) % len(ch)] if cur in ch else ch[0]
                app.apply_config()
                app.sync_music()
            elif key == "add_game":
                self.add_game()
            elif key == "new_mix":
                app.push(MixScreen(app, self))
            else:
                self.switch_source(key, not on)
        elif a in ("left", "right") and self.steps(rows[min(self.sel, len(rows) - 1)]):
            self.step(rows[min(self.sel, len(rows) - 1)], 1 if a == "right" else -1)
        elif a == "y":
            key = rows[min(self.sel, len(rows) - 1)][0]
            mix = next((m for m in self.sources["mixes"] if "mix:" + m["name"] == key), None)
            if mix:
                app.push(MixScreen(app, self, mix))
        elif a == "x":
            if not app.cfg["menu_music"]:
                app.toast(_("Menu music is off: switch it on first"))
            else:
                app.sync_music()
                app.toast(_("Checking RomM for changes…"))
        elif not self.nav(a):
            super().action(a)

    def add_game(self):
        """A list of the games RomM has a soundtrack for: A adds one to the menu music."""
        app = self.app

        def load():
            return [{"value": g["rom_id"], "label": g.get("name") or _("A game"), "count": g.get("count") or 0,
                     "note": g.get("platform_name") or ""}
                    for g in sorted(app.api.music_all("games") or [], key=lambda g: (g.get("name") or "").lower())
                    if g["rom_id"] not in self.sources["games"]]

        def picked(values):
            for v in values:
                self.switch_source("game:%d" % v, True)
        app.push(MusicPickScreen(app, _("Add a game's soundtrack"), load, [], picked, single=True,
                                 about=_("The game's whole soundtrack joins the menu music, whether or not the game is "
                                         "on this box. Switch it off on the Menu music screen to drop it again.")))

    def switch_all(self, on):
        app = self.app
        st = self.app.music_kept()

        def apply():
            app.cfg["menu_music"] = on
            app.apply_config()
            app.sync_music()
        if on or not st["tracks"]:
            apply()
            if on and not rommlib.music_source_keys(self.sources):
                app.toast(_("Now switch on what should play: favourites, a playlist, your games"))
            return
        app.modal = Confirm(
            app, _("Turn menu music off?"),
            _("%(tracks)s (%(size)s) the app placed in EmulationStation's music folder will be removed. Batocera's own songs "
              "play again once they're gone. Music of your own is never touched.")
            % {"tracks": plural_tracks(st["tracks"]), "size": human_size(st["bytes"])}, _("Turn off"), apply,
            danger=True)                         # it deletes the tracks it placed: Keep first

    def switch_source(self, key, on):
        s = self.sources
        kind, arg = key.partition(":")[::2]
        if kind in ("favourites", "on_box"):
            s[kind] = on
        elif kind in ("playlist", "game"):
            ids = s["playlists" if kind == "playlist" else "games"]
            if on and int(arg) not in ids:
                ids.append(int(arg))
            elif not on and int(arg) in ids:
                ids.remove(int(arg))
        elif kind == "mix":
            for m in s["mixes"]:
                if m["name"] == arg:
                    m["on"] = on

        def saved():
            if self.app.cfg["menu_music"]:
                self.app.sync_music()
            elif on:
                self.app.toast(_("Saved. Menu music is off: switch it on to hear it"))
        self.clamp()
        self.app.save_music_sources(s, saved)

    # ---------------------------------------------------------------- drawing

    def summary(self):
        """The master row's sub-line and the sync's line: (what's in the menus, colour), (what the sync is doing or did, colour)."""
        app, m = self.app, self.app.music
        st = self.app.music_kept()
        res = m["result"] or {}
        cap = app.cfg["menu_music_cap_gb"]
        if not app.cfg["menu_music"] and not st["tracks"]:
            head = (_("Batocera's own songs play in the menus"), theme.DIM)
        elif cap:
            head = (_("%(tracks)s in the menus · %(size)s of %(limit)s") % {"tracks": plural_tracks(st["tracks"]), "size": human_size(st["bytes"]), "limit": cap_label(cap)},
                    theme.DIM)
        else:
            head = (_("%(tracks)s in the menus · %(size)s") % {"tracks": plural_tracks(st["tracks"]), "size": human_size(st["bytes"])}, theme.DIM)
        if m["busy"]:
            note = (_("Fetching %(n)d of %(total)d…") % {"n": min(m["done"] + 1, m["total"]), "total": m["total"]} if m["total"] else
                    _("Checking RomM…"), theme.ACCENT_HI)
        elif res.get("error"):
            note = (res["error"], theme.RED)
        elif res.get("no_room"):
            note = (_("Stopped: the space to keep free on the drive would be touched"), theme.AMBER)
        elif res.get("unreadable"):
            n = len(res["unreadable"])
            note = (_n("%d source can't be read right now: what it brought stays",
                       "%d sources can't be read right now: what they brought stays", n) % n, theme.AMBER)
        elif res.get("left_out"):
            note = (_("%s left out: over the space allowed") % plural_tracks(res["left_out"]), theme.AMBER)
        elif res.get("skipped"):
            note = (_("%s in a format EmulationStation can't play") % plural_tracks(res["skipped"]), theme.DIM)
        elif app.cfg["menu_music"] and res.get("when"):
            note = (_("Up to date"), theme.GREEN)
        else:
            note = ("", theme.DIM)
        return head, note

    # a heading above the row with this key (shown through _v())
    SECTIONS = {"favourites": N_("What plays in the menus"), "cap": N_("Space")}
    SECTION_H = 34              # a heading above a section's first row (grows with the text)

    def placed(self, rows, first):
        """[(row index, y)] of the rows under the master row from `first` on, as far as they fit,
        and [(heading, y)] above the ones that start a section."""
        out, heads, y = [], [], self.LIST.top
        for i in range(first, len(rows)):
            title = self.SECTIONS.get(rows[i][0])
            h = T(self.SECTION_H) if title else 0
            rh = self.row_size(rows[i])
            if y + h + rh > self.LIST.bottom:
                break
            if title:
                heads.append((_v(title), y))
            out.append((i, y + h))
            y += h + rh + ROW_GAP
        return out, heads

    def row_value(self, row):
        """A row's value at its right: On or Off for a source, the space for the cap's."""
        key, on, ok = row[0], row[3], row[4]
        if key == "cap":
            return cap_label(self.app.cfg["menu_music_cap_gb"])
        return "" if on is None or not (ok or on) else _("On") if on else _("Off")

    def row_size(self, row):
        """A row's height: a line more when its sub-line needs two (larger text, a long language)."""
        return row_height(self.f, self.LIST_W, row[1], row[2], self.row_value(row),
                          chevron=row[0] in ("add_game", "new_mix"), steps=self.steps(row))

    def draw(self, c):
        app, f = self.app, self.f
        rows = self.rows()
        self.clamp()
        # the master switch: a row of its own on top, its sub-line what's in the menus now
        hr = self.HEAD
        on = bool(app.cfg["menu_music"])
        app.hit(hr, lambda: self.tap_now(0))
        (line, col), note = self.summary()
        spot_row(c, f, hr, _("Menu music"), line, _("On") if on else _("Off"), self.sel == 0, sub_color=col,
                 slot="music-master", steps=True)
        self.draw_side(c, rows[min(self.sel, len(rows) - 1)], note)
        if self.load_error and self.stats == {}:
            self.draw_load_error(c, self.LIST.top + 8)
            return
        first = max(1, self.scroll)
        if 1 <= self.sel < first:
            first = self.sel
        placed, heads = self.placed(rows, first)
        while self.sel >= 1 and placed and self.sel > placed[-1][0]:
            first += 1
            placed, heads = self.placed(rows, first)
        self.scroll = first
        lst = self.LIST
        sh = f.small.get_height() / theme.K
        for title, y in heads:
            section_label(c, f, lst.left + 4, y + T(self.SECTION_H) - 8 - sh, lst.right, title)
        for i, y in placed:
            key, label, sub, on, ok = rows[i]
            r = pygame.Rect(lst.left, y, lst.width, self.row_size(rows[i]))
            app.hit(r, lambda i=i: self.tap_now(i))
            spot_row(c, f, r, label, sub, self.row_value(rows[i]), i == self.sel, chevron=key in ("add_game", "new_mix"),
                     sub_color=None if ok else theme.AMBER, enabled=ok, slot=("music-row", key),
                     steps=self.steps(rows[i]))
        n = len(rows) - 1
        if len(placed) < n:
            scrollbar(c, (lst.right + 8, lst.top, 4, lst.height), len(placed) / n, (first - 1) / max(1, n - len(placed)))

    def draw_side(self, c, row, note):
        """Beside the rows: the focused row's name and what it means in the lead style; at the
        foot, after a rule, how the last sync went, the space the tracks take and what RomM has."""
        app, f = self.app, self.f
        key, label, ok = row[0], row[1], row[4]
        x0, x1 = SIDE_X, W - M
        st, cap = self.app.music_kept(), rommlib.music_cap_bytes(app.cfg)
        bar = bool(st["tracks"]) and cap < 1 << 60
        stats = self.stats or {}
        romm = (_("RomM has %(tracks)s, %(time)s of music") % {"tracks": plural_tracks(stats.get("total_tracks") or 0),
                                                              "time": minutes(stats.get("total_duration_seconds"))}
                if stats.get("total_tracks") else _("Loading what RomM has…") if self.stats is None else
                _("RomM has no soundtracks yet"))
        foot = [(romm, theme.DIM)] + ([note] if note[0] else [])
        ph = T(26)
        a = BOTTOM - len(foot) * ph - (16 if bar else 0) - 14
        y = side_title(c, f, x0, ROWS_Y + 2, x1 - x0, label if key != "on" else _("Menu music"))
        lead_help(c, f, (x0, y + 14, x1 - x0, a - 24 - (y + 14)), self.about(key.partition(":")[0], key, ok),
                  key=key, slot=("music-help", key))
        hline(c, theme.LINE, (x0, a), (x1, a))
        y = a + 14
        for words, col in foot:
            fit_line(c, words, (x0, y), col, x1 - x0, (f.small, f.tiny), bg=theme.BG, slot=("music-foot", y))
            y += ph
        if bar:
            meter(c, (x0, y + 4, x1 - x0, 6), [(min(1.0, st["bytes"] / cap), theme.DIM)])

    def about(self, kind, key, ok):
        if not ok:
            return (_("%s. Favourites and playlists belong to an account, and the token decides what the box may read "
                      "of them. Mixes, single games and the games on this box work as they are.") % self.lists_why.rstrip("."))
        return {
            "on": _("RomM-o-Cera keeps the tracks you choose below in a folder of its own inside EmulationStation's "
                    "music folder (music/romm-o-cera), and EmulationStation plays from there at random. While any "
                    "track is there, Batocera's own songs don't play; turn this off and they return. Music of your "
                    "own in that folder is never touched."),
            "cap": _("The most room these tracks take. When what you've chosen is bigger, every album keeps some of "
                     "its tracks and this screen says how many were left out. Downloads also stop before the space "
                     "to keep free on the drive (Settings, Downloads) is touched."),
            "favourites": _("Every track you've starred in RomM's jukebox. Star or unstar there, and the box follows "
                            "the next time the app opens or you press Sync now."),
            "on_box": _("The soundtracks of the games you've downloaded to this box. A game you delete takes its "
                        "tracks along, unless something else here still asks for them."),
            "playlist": _("A playlist from RomM's jukebox: yours, or one someone shared with everyone. Change it in "
                          "RomM and the box follows."),
            "game": _("This game's whole soundtrack, added from its page. It stays whether or not the game is on the box."),
            "mix": _("A mix you saved: every track in RomM that fits it, so new soundtracks that fit arrive by "
                     "themselves. {Y} changes or deletes it."),
            "add_game": _("Pick a game from the ones RomM has a soundtrack for. Its page in the game lists offers the "
                          "same."),
            "new_mix": _("A mix is every track that fits what you pick: game genres, music genres, artists, platforms, "
                         "decades and a longest length. It's saved on this box and switched like any other source."),
        }[kind]


def mix_summary(filters):
    """A mix's filters in a line: "RPG, Racing · 1990s · up to 5 min"."""
    parts = []
    for k in ("game_genre", "genre", "artist"):
        if filters.get(k):
            parts.append(", ".join(filters[k][:3]) + ("…" if len(filters[k]) > 3 else ""))
    if filters.get("platform"):
        n = len(filters["platform"])
        parts.append(_n("%d platform", "%d platforms", n) % n)
    if filters.get("decade"):
        parts.append(", ".join(decade(d) for d in sorted(filters["decade"])))
    if filters.get("max_minutes"):
        parts.append(_("up to %g min") % filters["max_minutes"])
    return " · ".join(parts)



def decade(d):
    """ "1990s"."""
    return _("%ds") % d


# ---------------------------------------------------------------- picking values, and mixes

MIX_LENGTHS = (0, 2, 3, 5, 8, 12)        # a mix's longest track, minutes; 0: any length


class MusicPickScreen(ListScreen):
    """Rows with a count each, ticked with A: the values of one facet of RomM's jukebox (a
    mix's game genres, artists...), or, single, a list one row is chosen from. load() gives
    [{"value", "label", "count", "note"}] in the background; done(values) gets what's ticked
    when the screen is left (single: the row chosen, at once)."""
    PICKS = PICK_ALWAYS = True
    PICK_ALL = False
    ROWS, ROW_H = 9, 56

    def __init__(self, app, title, load, chosen, done, about="", single=False):
        super().__init__(app)
        self.title, self.load, self.done, self.about, self.single = title, load, done, about, single
        self.chosen = list(chosen)
        self.items = None
        self.sel = self.scroll = 0

    def enter(self):
        if self.items is not None:
            return

        def got(rows):
            self.items = rows
            self.picks.update((r["value"], r) for r in rows if r["value"] in self.chosen)
        self.app.bg(self.load, got, self.load_failed("items"))

    def pick_key(self, row):
        return row["value"]

    def showing_picks(self):
        return not self.single

    def crumbs(self):
        return self.trail(self.title)

    def hints(self):
        if self.single:
            return self.list_hints(("A", _("Add")))
        return self.list_hints(("A", _("Pick")), back=_("Done"))

    def list_hints(self, *own, back=None):
        # (L/R still page a long list: the bar keeps LB/RB for the tabs they are everywhere else)
        return list(own) + [("B", back or _("Back"))]

    def action(self, a):
        rows = self.listed()
        if a == "ok" and rows:
            if self.single:
                self.app.pop()
                self.done([rows[self.sel]["value"]])
            else:
                self.toggle_pick(move=False)
        elif a == "back":
            if not self.single and self.items is not None:
                self.done([r["value"] for r in self.picked()])
            self.app.pop()
        elif not self.nav(a):
            super().action(a)

    def tap_row(self, i):
        self.sel = i
        self.action("ok")

    TICK_W = 34                 # the tick boxes' column, left of the rows (picking many)

    def draw(self, c):
        f = self.f
        rows = self.listed()
        n = self.pick_count()
        x0 = M + (0 if self.single else self.TICK_W)
        lst = pygame.Rect(x0, ROWS_Y, M + MusicScreen.LIST_W - x0, BOTTOM - ROWS_Y)
        hh = head_row(c, f, ROWS_Y, self.title, "{:,}".format(len(self.items)) if self.items else "",
                      x0=M, x1=lst.right, right="" if self.single else _n("{:,} picked", "{:,} picked", n).format(n)
                      if n else _("None picked: any will do"))
        top = int(ROWS_Y + hh + T(16))
        self.draw_side(c)
        if self.draw_load_error(c, top + 8):
            return
        if self.items is None:
            text(c, f.body, _("Loading…"), (M, top + 12), theme.DIM)
        elif not rows:
            text(c, f.body, _("Nothing to pick here"), (M, top + 12), theme.DIM)
        self.clamp()
        pitch = row_h() + ROW_GAP
        fit = max(1, (BOTTOM - top + ROW_GAP) // pitch)
        for i in self.visible(fit):
            row = rows[i]
            r = pygame.Rect(lst.left, top + (i - self.scroll) * pitch, lst.width, row_h())
            self.app.hit(r.union((M, r.top, 1, r.height)), lambda i=i: self.tap_row(i))
            if not self.single:
                self.draw_pick(c, row, (M + 11, r.centery))
            spot_row(c, f, r, row["label"], row.get("note") or "", plural_tracks(row["count"]), i == self.sel,
                     slot="music-pick")
        if len(rows) > fit:
            scrollbar(c, (lst.right + 8, top, 4, fit * pitch - ROW_GAP), fit / len(rows),
                      self.scroll / max(1, len(rows) - fit))

    def draw_side(self, c):
        f = self.f
        x0, x1 = SIDE_X, W - M
        y = side_title(c, f, x0, ROWS_Y + 2, x1 - x0, self.title)
        lead_help(c, f, (x0, y + 14, x1 - x0, BOTTOM - (y + 14)), self.about, slot="music-pick-about")


class MixScreen(Screen):
    """A mix being made or changed: its name, a row per facet (each opens its values to tick), the
    longest track, Save and, for one that exists, Delete. The head on top counts the tracks that
    fit as the picks change."""
    ROW_H = 54
    # (key, its row, RomM's facet, what it picks); the row and what it picks shown through _v()
    FACETS = (("game_genre", N_("Game genre"), "game-genres", N_("Tracks from games of these genres")),
              ("genre", N_("Music genre"), "genres", N_("Tracks tagged with these music genres")),
              ("artist", N_("Artist"), "artists", N_("Tracks by these artists")),
              ("platform", N_("Platform"), "platforms", N_("Tracks from games on these platforms")),
              ("decade", N_("Decade"), "years", N_("Tracks from these decades")))

    def __init__(self, app, music, mix=None):
        super().__init__(app)
        self.music = music                       # the Music screen: its sources are saved from here
        self.was = mix["name"] if mix else None  # the mix being changed
        self.name = mix["name"] if mix else ""   # "": named after what's picked
        self.on = mix["on"] if mix else True
        self.filters = {k: list(v) if isinstance(v, list) else v for k, v in (mix["filters"] if mix else {}).items()}
        self.sel = 0
        self.count = None                        # (tracks, seconds) that fit; None while counting
        self.gen, self.counting = 0, False
        self.names = {}                          # platform id -> name, for the rows' values

    def enter(self):
        self.recount()

    def title(self):
        return self.name or mix_summary(self.filters) or _("Everything")

    def rows(self):
        f = self.filters
        out = [("name", _("Name"), self.title() if self.name else _("%s (named after what you pick)") % self.title())]
        for facet in self.FACETS:
            key, label = facet[:2]
            v = f.get(key) or []
            shown = [self.names.get(x, _("Platform %s") % x) for x in v] if key == "platform" else \
                [decade(x) for x in sorted(v)] if key == "decade" else v
            out.append((key, _v(label), ", ".join(shown) if v else _("Any")))
        out.append(("length", _("Longest track"), _("%g min") % f["max_minutes"] if f.get("max_minutes") else _("Any length")))
        out.append(("save", _("Save mix"), _("It joins the sources on the Menu music screen, switched on") if self.on else
                    _("It joins the sources on the Menu music screen, switched off")))
        if self.was:
            out.append(("delete", _("Delete mix"), _("Its tracks leave the menus unless another source asks for them")))
        return out

    def crumbs(self):
        return self.trail(_("Change mix") if self.was else _("New mix"))

    def hints(self):
        key = self.rows()[self.sel][0]
        verb = {"save": _("Save"), "delete": _("Delete"), "length": _("Change"), "name": _("Edit")}.get(key, _("Pick"))
        return [("A", verb), ("B", _("Back"))]

    def recount(self):
        """Count what fits, one question to RomM at a time: a change made while one is out is
        counted when it's back. A mix with nothing picked is everything, which RomM's totals say."""
        self.gen += 1
        self.count = None
        if self.counting:
            return
        gen, f, api = self.gen, dict(self.filters), self.app.api
        self.counting = True

        def ask():
            if not f:
                st = api.music_stats()
                return st.get("total_tracks") or 0, st.get("total_duration_seconds") or 0
            tracks = rommlib.music_mix_tracks(api, f) or []
            return len(tracks), sum(t.get("duration_seconds") or 0 for t in tracks)

        def got(count):
            self.counting = False
            if gen == self.gen:
                self.count = count
            else:
                self.recount()

        def failed(e):
            got((0, 0))
            self.app.toast(str(e), theme.RED)
        self.app.bg(ask, got, failed)

    def facet_rows(self, key, what):
        """A facet's values with their track counts, as MusicPickScreen lists them."""
        api = self.app.api
        got = api.music_all(what) or []
        if key == "platform":
            self.names.update({p["id"]: p["name"] for p in got})
            return [{"value": p["id"], "label": p["name"], "count": p["count"]} for p in got]
        if key == "decade":
            tens = {}
            for y in got:
                if isinstance(y.get("value"), int):
                    tens[y["value"] // 10 * 10] = tens.get(y["value"] // 10 * 10, 0) + y["count"]
            return [{"value": d, "label": decade(d), "count": n} for d, n in sorted(tens.items())]
        return [{"value": x["value"], "label": str(x["value"]), "count": x["count"]}
                for x in sorted(got, key=lambda x: str(x["value"]).lower())]

    def action(self, a):
        app = self.app
        rows = self.rows()
        if a in ("up", "down"):
            self.sel = (self.sel + (1 if a == "down" else -1)) % len(rows)
        elif a == "ok":
            key = rows[self.sel][0]
            facet = next((x for x in self.FACETS if x[0] == key), None)
            if facet:
                def picked(values, key=key):
                    self.filters[key] = values
                    if not values:
                        del self.filters[key]
                    self.recount()
                app.push(MusicPickScreen(app, _v(facet[1]), lambda: self.facet_rows(key, facet[2]),
                                         self.filters.get(key) or [], picked,
                                         about=_("%s. Tick as many as you like: a track fits when it matches any "
                                                 "one of them. None ticked means any.") % _v(facet[3])))
            elif key == "name":
                app.push(TextInputScreen(app, _("Name this mix"), self.name, self.rename,
                                         help=_("What the mix is called on the Menu music screen. Leave it empty to name it "
                                                "after what you pick.")))
            elif key == "length":
                cur = self.filters.get("max_minutes") or 0
                nxt = MIX_LENGTHS[(MIX_LENGTHS.index(cur) + 1) % len(MIX_LENGTHS)] if cur in MIX_LENGTHS else 0
                if nxt:
                    self.filters["max_minutes"] = nxt
                else:
                    self.filters.pop("max_minutes", None)
                self.recount()
            elif key == "save":
                self.save()
            elif key == "delete":
                app.modal = Confirm(app, _("Delete this mix?"),
                                    _("\"%s\" goes from the Music screen. Its tracks leave the menus at the next sync, "
                                      "unless another source still asks for them.") % self.was, _("Delete"), self.delete,
                                    danger=True)
        else:
            super().action(a)

    def rename(self, value):
        self.name = (value or "").strip()
        self.app.pop()

    def others(self):
        return [m for m in self.music.sources["mixes"] if m["name"] != self.was]

    def save(self):
        app, name = self.app, self.title()
        if name.lower() in {m["name"].lower() for m in self.others()}:
            app.toast(_("Another mix is called \"%s\": give this one a name of its own") % name, theme.AMBER)
            return
        mix = rommlib.music_mix({"name": name, "on": self.on, "filters": self.filters})
        sel = copy.deepcopy(self.music.sources)      # (the screen's own only once it's saved)
        mixes = sel["mixes"]
        at = next((i for i, m in enumerate(mixes) if m["name"] == self.was), None)
        if at is None:
            mixes.append(mix)
        else:
            mixes[at] = mix
        self.store(sel, _("Saved \"%s\"") % name)

    def delete(self):
        self.store(dict(self.music.sources, mixes=self.others()), _("Deleted \"%s\"") % self.was)

    def store(self, sel, said):
        """Saved, the editor closes; on a full disk it stays, with what was picked in it."""
        app = self.app

        def saved():
            if app.stack[-1] is self:            # (Back may have left it meanwhile)
                app.pop()
            app.toast(said, theme.GREEN)
            if app.cfg["menu_music"]:
                app.sync_music()
        app.save_music_sources(sel, saved)

    def draw(self, c):
        app, f = self.app, self.f
        x1 = M + MusicScreen.LIST_W
        # on top, as a list's head: how much fits what's picked, live
        if self.count is None:
            line = _("Counting what fits…")
        else:
            n, secs = self.count
            size = secs * self.app.music_kept()["rate"]
            line = _n("{n:,} track fits · {time} · about {size}", "{n:,} tracks fit · {time} · about {size}", n).format(
                n=n, time=minutes(secs), size=human_size(size)) if n else _("Nothing in RomM fits this yet")
        fit_line(c, line, (M, ROWS_Y), theme.TEXT, x1 - M, (f.h3, f.body), bg=theme.BG, slot="mix-count")
        y = ROWS_Y + f.h3.get_height() / theme.K + 2
        rule = wrap(f.small, _("A track fits when it matches one pick in every row that has any"), x1 - M, max_lines=2,
                    whole_words=True)                    # (a long language: two lines)
        y = text_lines(c, f.small, rule, (M, y), theme.DIM) - leading(f.small) + f.small.get_height() / theme.K
        top = int(y + T(16))
        rows = self.rows()
        self.sel = min(self.sel, len(rows) - 1)
        # larger text: taller rows, and they scroll when they don't all fit; an action's line under
        # its name takes a second line when it's longer than the row (a long language)
        hs = [row_height(f, x1 - M, label, value) if key in ("save", "delete") else row_h()
              for key, label, value in rows]
        room = BOTTOM - top + ROW_GAP
        top_i = min(getattr(self, "top", 0), self.sel)     # the first row shown: moves only to keep the picked one in view
        while top_i < self.sel and sum(h + ROW_GAP for h in hs[top_i:self.sel + 1]) > room:
            top_i += 1
        while top_i > 0 and sum(h + ROW_GAP for h in hs[top_i - 1:]) <= room:
            top_i -= 1                                       # (nothing left to show under: rows come back above)
        self.top = top_i
        shown, y = [], top
        for i in range(top_i, len(rows)):
            if y + hs[i] > BOTTOM:
                break
            shown.append((i, y))
            y += hs[i] + ROW_GAP
        if len(shown) < len(rows):
            fit = len(shown)
            scrollbar(c, (x1 + 8, top, 4, y - ROW_GAP - top), fit / len(rows), top_i / max(1, len(rows) - fit))
        for i, y in shown:
            key, label, value = rows[i]
            r = pygame.Rect(M, y, x1 - M, hs[i])
            app.hit(r, lambda i=i: self.tap_now(i))
            if key in ("save", "delete"):            # an action: its name, and what it does under it
                spot_row(c, f, r, label, value, "", i == self.sel, slot=("mix-row", key),
                         name_color=theme.RED if key == "delete" else None)
            else:
                spot_row(c, f, r, label, "", value, i == self.sel, chevron=key != "length", slot=("mix-row", key))
        x0, xr = SIDE_X, W - M
        y = side_title(c, f, x0, ROWS_Y + 2, xr - x0, self.title())
        lead_help(c, f, (x0, y + 14, xr - x0, BOTTOM - (y + 14)),
                  _("A mix is every track in RomM that fits what you pick here, so soundtracks added later that fit "
                    "arrive by themselves. Pick nothing in a row and it doesn't narrow the mix. Mixes are saved on "
                    "this box."), slot="mix-about")
