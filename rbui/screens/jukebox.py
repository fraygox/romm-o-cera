"""Music: RomM's soundtracks on shelves you can regroup (JukeboxScreen), one shelf as a wall
(AlbumWallScreen), search (MusicSearchScreen), and a list of tracks with what's playing beside it
(TracksScreen). The playing itself is rbui/player.py."""
import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v, N_
from rbui import draw, theme
from rbui.theme import SR, T, W
from rbui.draw import (_fade, button_glyph, card, cover_fit, fit_line, marquee, measure, play_mark, progress_bar, rrect,
                       scroll_text, scrollbar, text, wrap)
from rbui.player import track_title
from rbui.screens.base import letter_jump, ListScreen, Screen
from rbui.screens.music import load_jukebox, minutes, mix_summary, MusicScreen, plural_tracks
from rbui.screens.text_input import TextInputScreen
from rbui.widgets.chips import pill_row
from rbui.widgets.layout import hint_actions, list_row, Panel, ROWS_TOP
from rbui.widgets.rows import lead_rule_color, head_row
from rbui.widgets.spotlight import places_row, tab_row, tab_row_height
from rbui.widgets.tiles import art_variant, crop_to, fit_in, focus_ring, mosaic, placeholder, Shelf

# the player's state in words; these tables are marked here and shown through _v()
STATE_WORDS = {"loading": N_("Loading…"), "playing": N_("Now playing"), "paused": N_("Paused"), "stopped": N_("Stopped")}
# the shelves (or a wall, a list) on Settings' grid, and the focused thing in the column beside them
COLUMN, SIDE = pygame.Rect(48, 81, 712, 581), pygame.Rect(800, 81, W - 48 - 800, 581)
PILL_H, VIEW_H, HEAD_H = 34, 32, 30
SHELF_TILE, TILE_GAP, SHELF_GAP = (90, 120), 12, 14   # a shelf: covers, seven across
LIST_FOOT = 40                                 # your lists: a mosaic with a name and a count under it
WALL_PER, WALL_GAP = 6, 12                     # a wall: covers, six a row
FOCUS_WAIT = 0.35                              # seconds a tile keeps the focus before its tracks are asked for
RECENT = 14                                    # soundtracks on the Recently added shelf
VIEWS = (("system", N_("Systems")), ("genre", N_("Game genres")), ("composer", N_("Composers")), ("decade", N_("Decades")),
         ("letter", N_("A–Z")))
VIEW_ABOUT = {"system": N_("One shelf for each system, the biggest first."),
              "genre": N_("One shelf for each kind of game. A game sits on every shelf that fits it."),
              "composer": N_("One shelf for each composer or group that most of a soundtrack is by."),
              "decade": N_("One shelf for each decade the games came out in."),
              "letter": N_("Every soundtrack by name, a shelf a letter.")}
SORTS = (("name", N_("A–Z")), ("added", N_("Newest in RomM")), ("length", N_("Longest")), ("year", N_("Oldest game")))
SEARCH_TRACKS = 200                            # the most tracks a search lists


def clock(secs):
    """ "3:42", "1:02:03"."""
    s = int(round(secs or 0))
    return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


def album_order(tracks):
    """One game's tracks as its album runs: by disc, then track number, then file name."""
    return sorted(tracks or [], key=lambda t: (rommlib.music_num(t.get("disc")), rommlib.music_num(t.get("track")),
                                               str(t.get("file_name") or "").lower()))


def ost_art(app, rom_id, url):
    """(key, image) of the cover RomM gives for a game's soundtrack, in app.art's store; the image
    is None while it loads or when there's none."""
    key = ("ost", rom_id)
    return key, app.art(key, lambda: app.api.fetch_asset(url, "ost-%s" % rom_id), cover_fit)


def album_art(c, app, rom_id, url, rect, name="", fit=True, left=False):
    """A soundtrack's cover in rect (logical): whole and centred (fit; left: at rect's left edge),
    or filling it, cropped.
    A quiet box with the name while it loads or when there's none. Returns the rect it took."""
    rect = pygame.Rect(rect)
    pr = SR(rect)
    key, src = ost_art(app, rom_id, url)
    img = art_variant(app, key, src, ("fit" if fit else "crop", pr.size),
                      lambda im: (fit_in if fit else crop_to)(im, pr.size))
    if img:
        r = img.get_rect(center=pr.center)
        if left:
            r.left = pr.left
        c.blit(img, r)
        return pygame.Rect(round(r.left / theme.K), round(r.top / theme.K), round(r.width / theme.K), round(r.height / theme.K))
    placeholder(c, app.fonts, name, rect)
    return rect


def covers_of(app, tracks, n=4):
    """Up to n (key, image) cells for a mosaic: the covers of the first games a list's tracks are from."""
    seen, out = set(), []
    for t in tracks or []:
        if t.get("rom_id") not in seen:
            seen.add(t.get("rom_id"))
            out.append(ost_art(app, t.get("rom_id"), t.get("game_cover_url") or t.get("cover_url")))
            if len(out) >= n:
                break
    return out


def album_item(a):
    """A soundtrack of the index (rommlib.build_music_index), or a row of RomM's /music/games, as the
    thing the walls show: its key, name, system, cover and what's known of its length, year and composer."""
    return {"key": ("game", a["rom_id"]), "rom_id": a["rom_id"], "name": a.get("name") or "",
            "kind": a.get("platform") or a.get("platform_name") or "", "cover": a.get("cover") or a.get("cover_url"),
            "count": a.get("count") or 0, "seconds": a.get("seconds"), "year": a.get("year"), "artist": a.get("artist") or "",
            "album": True}


class Side(Panel):
    """The column beside the shelves and lists, in the family's no-hero look: no box around it, the
    heading left-aligned, prose behind the lead rule. Panel's calls, so the screens here draw it as
    they drew their panel; the one big action and the button chips are the hint bar's (A is never
    repeated as a button): verb() only makes the column a tap target for it, actions() says nothing."""

    def __init__(self, c, f, rect, app=None, key=None, slot="panel"):
        self.c, self.f, self.app, self.key, self.slot = c, f, app, key, slot
        self.rect = rect = pygame.Rect(rect)
        self.x, self.w = rect.left, rect.width
        self.y, self.bottom = rect.top + 2, rect.bottom
        self.n = 0
        self.tapped = False

    def verb(self, label, kind="go", detail="", glyph="A", fn=None, frac=0.0, foot=True):
        if fn and self.app is not None and not self.tapped:
            self.app.hit(self.rect, fn)
            self.tapped = True
        return pygame.Rect(self.x, self.y, 0, 0)

    def actions(self, items):
        pass

    def title(self, s, sub=None, sub_color=None, lines=2, note=None, small=False, center=False):
        font, lh = (self.f.h3, T(25)) if small else (self.f.h2, T(32))
        lh = draw.leading(font, lh)
        n = max(1, min(lines, len(wrap(font, s, self.w))))
        scroll_text(self.c, font, s, (self.x, self.y, self.w, n * lh), theme.TEXT, key=self.key, line_h=lh, bg=theme.BG,
                    slot=self._slot())
        self.y += (n - 1) * lh + font.get_height() / theme.K + 4
        if sub:
            marquee(self.c, self.f.body, sub, (self.x, self.y), sub_color if sub_color not in (None, theme.FAINT)
                    else theme.DIM, maxw=self.w, bg=theme.BG, slot=self._slot())
            self.y += T(30)
        self.y += 10

    def line(self, s, color=None, font=None, center=False, h=None):
        font = font or self.f.small
        marquee(self.c, font, s, (self.x, self.y), color or theme.DIM, maxw=self.w, bg=theme.BG, slot=self._slot())
        self.y += T(24 if h is None else h)

    def pair(self, label, value, color=None, label_color=None):
        """Name small DIM, value small TEXT (as Settings' hub column)."""
        super().pair(label, value, color if color not in (None, theme.DIM) else theme.TEXT,
                     label_color if label_color not in (None, theme.FAINT) else theme.DIM)

    def label(self, s, color=None):
        text(self.c, self.f.small, s, (self.x, self.y), color if color not in (None, theme.FAINT) else theme.DIM,
             maxw=self.w)
        self.y += T(26)

    def prose(self, s, label=None, color=None, lines=None, line_h=26):
        """Words behind the lead rule, in body DIM."""
        lh = draw.leading(self.f.body, line_h)
        if label:
            self.label(label)
        h = self.room() if lines is None else min(self.room(), lines * lh)
        if not s or h < lh:
            return
        used = scroll_text(self.c, self.f.body, s, (self.x + 16, self.y, self.w - 16, h), color or theme.DIM,
                           key=self.key, line_h=line_h, bg=theme.BG, slot=self._slot())
        rrect(self.c, lead_rule_color(), (self.x, used.top + 3, 3, max(4, used.height - 6)), 1)
        self.y = used.bottom + 14


class AlbumFocus:
    """What the screens showing soundtracks as covers share: the focused thing's tracks (asked for
    once it has kept the focus a moment), opening and playing it, its tile and its panel."""

    def init_focus(self):
        self.tracks = {}                           # key -> its tracks ("loading" while asked for)
        self.sums = {}                             # key -> (seconds, artists, earliest year) of those tracks, worked out once
        self.focus_since = (None, 0.0)

    def loader(self, it):
        if it.get("load"):
            return it["load"]
        if it.get("album"):
            api, rid = self.app.api, it["rom_id"]
            return lambda: album_order(api.music_all("tracks", rom_id=rid))
        return None

    def ask_tracks(self, it):
        key, load = it["key"], it.get("sample") or self.loader(it)       # (a mix: some of what fits, for a look)
        if load and self.tracks.get(key) is None:
            self.tracks[key] = "loading"

            def got(v, key=key):
                v = list(v or [])
                years = [t["year"] for t in v if isinstance(t.get("year"), int)]
                self.sums[key] = (sum(t["duration_seconds"] for t in v if isinstance(t.get("duration_seconds"), (int, float))),
                                  sorted({t["artist"] for t in v if isinstance(t.get("artist"), str) and t["artist"]}),
                                  min(years) if years else None)
                self.tracks[key] = v
            self.app.bg(load, got, lambda e, key=key: self.tracks.__setitem__(key, []))

    def tracks_of(self, it):
        """The focused thing's tracks, asked for once it has kept the focus a moment; None until they're in."""
        key = it["key"]
        got = self.tracks.get(key)
        if got is None and self.loader(it) and not it.get("whole"):      # (everything at once is never fetched for a look)
            if self.focus_since[0] != key:
                self.focus_since = (key, draw.NOW)
            elif draw.NOW - self.focus_since[1] >= FOCUS_WAIT:
                self.ask_tracks(it)
        return got if isinstance(got, list) else None

    def open_item(self, it, play=False):
        """Its list of tracks in front; play: playing from the top (shuffled, for Shuffle everything)."""
        app, load = self.app, self.loader(it)
        if load:
            app.push(TracksScreen(app, it.get("title") or it["name"], load, it["key"], shuffle=it.get("shuffle", False),
                                  autoplay=play or it.get("shuffle", False)))

    def album_tile(self, c, it, r, on):
        app = self.app
        if on:
            focus_ring(c, r)
        album_art(c, app, it["rom_id"], it.get("cover"), r, it["name"], fit=False)
        cur = app.player.current() if app.player.active() else None
        if cur and cur.get("rom_id") == it["rom_id"]:                 # the game the playing track is from: a small mark
            m = pygame.Rect(r.left + 5, r.bottom - 27, 22, 22)
            rrect(c, theme.ACCENT, m, 11)
            play_mark(c, theme.ink_on(theme.ACCENT), m.center, paused=app.player.state == "paused", size=8)
        return r

    def list_tile(self, c, li, r, on):
        """A list as a tile: a mosaic of the covers its tracks are from, its name and how much it holds."""
        f = self.f
        art = pygame.Rect(r.left, r.top, r.width, r.width)
        if on:
            focus_ring(c, art)
        if li.get("small"):
            self.ask_tracks(li)                    # favourites and playlists: asked for as soon as they're drawn
        got = self.tracks_of(li) if on else self.tracks.get(li["key"])       # a mix can be the whole jukebox: only once focused
        mosaic(c, self.app, covers_of(self.app, got if isinstance(got, list) else None), art)
        fit_line(c, li["name"], (r.left, art.bottom + 4), theme.TEXT if on else theme.DIM, r.width, (f.small, f.tiny),
                 bg=theme.BG, slot=("list-tile", str(li["key"])))
        n = li["count"] if li.get("count") is not None else len(got) if isinstance(got, list) and not li.get("sample") else None
        fit_line(c, plural_tracks(n) if n is not None else li["kind"], (r.left, art.bottom + 4 + T(22)), theme.DIM,
                 r.width, (f.small, f.tiny), bg=theme.BG, slot=("list-tile-n", str(li["key"])))
        return art

    def item_panel(self, c, it, actions=("X",)):
        """The panel for a soundtrack or a list: its cover (or a mosaic), what it holds and its first tracks."""
        app = self.app
        p = Side(c, self.f, SIDE, app=app, key=str(it["key"]), slot="music-panel")
        p.actions(hint_actions(self, actions))
        tracks = self.tracks_of(it)
        whole = tracks is not None and not it.get("sample")              # a mix's are a sample: no totals from them
        summed = self.sums.get(it["key"]) if whole else None
        secs = summed[0] if summed else it.get("seconds")
        count = len(tracks) if whole else it.get("count")
        p.verb(_("Play") if it.get("shuffle") else _("Open"), "go", plural_tracks(count) if count else "",
               fn=lambda: self.action("ok"))
        h = max(120, min(224, p.room() - T(250)))
        if it.get("album"):
            album_art(c, app, it["rom_id"], it.get("cover"), (p.x, p.y, p.w, h), it["name"], left=True)
        else:
            mosaic(c, app, covers_of(app, tracks), (p.x, p.y, h, h))
        p.space(h + 14)
        artists = summed[1] if summed else []
        year = (summed[2] if summed else None) or it.get("year")
        if it.get("album"):
            sub = " · ".join(x for x in (it["kind"], str(year) if year else "") if x)
        else:
            sub = it.get("about") or it.get("kind") or _("Every soundtrack in RomM, in a new order each time")
        p.title(it.get("title") or it["name"], sub=sub, sub_color=theme.FAINT, center=True)
        p.y -= 6
        by = artists[0] if len(artists) == 1 else _n("{:,} artist", "{:,} artists", len(artists)).format(len(artists)) \
            if artists else it.get("artist")
        if by:
            p.pair(_c("jukebox field", "By"), by)               # i18n: the artist or composer of an album or track
        if count:
            p.pair(_("Length"), "%s · %s" % (plural_tracks(count), minutes(secs)) if secs else plural_tracks(count))
        if tracks is None:
            if self.loader(it) and not count:
                p.line(_("Loading…"), theme.FAINT)
            return
        if it.get("shuffle"):
            return
        p.space(6)
        p.rule()
        if it.get("sample"):
            p.label(_("A few tracks from this mix"))
        for t in tracks[:max(0, int(p.room() // T(24)))]:       # the first tracks, as far as there's room
            p.pair(track_title(t), clock(t["duration_seconds"]) if t.get("duration_seconds") else "", theme.FAINT, theme.DIM)


class MusicSearchInput(TextInputScreen):
    def crumbs(self):
        return self.trail(_("Search"))


class JukeboxScreen(AlbumFocus, Screen):
    """Music, from Home. Pills on top (what's playing, shuffle everything, search, menu music), then
    Browse by: how the shelves below are grouped (system, game genre, composer, decade, name). The
    shelves: your lists (RomM favourites, playlists, saved mixes), what's new, what's on this box,
    then one shelf for each group, covers side by side. A opens what's focused, X plays it, Y shows
    the focused shelf as a wall; L and R change the grouping from anywhere. The panel shows the
    focused thing. Groupings other than by system wait for the jukebox index (read once in the
    background and kept), since RomM's list of soundtracks only says which system each is on."""

    def __init__(self, app):
        super().__init__(app)
        self.init_focus()
        self.at = None                             # the focused row's key; None: the first shelf, once there is one
        self.cols = {}                             # row key -> the focused thing along it
        self.off = 0                               # pixels scrolled
        self.view = min(getattr(app, "music_view", 0), len(VIEWS) - 1)
        self.sources = rommlib.load_music_sources()
        self.stats = self.playlists = self.favourites = self.games = None
        self.lists_why = ""
        self.index, self.index_asked, self.index_error = None, False, ""
        self.here = set()                          # rom ids on this box
        self.shelf_of, self.cached = {}, (None, None)

    def enter(self):
        app = self.app
        self.sources = rommlib.load_music_sources()
        try:
            self.here = {int(k) for k in app.library.snapshot()}
        except Exception:                                # noqa: BLE001 — a shelf, never an error
            self.here = set()
        if self.games is None:
            load_jukebox(self)
        if not self.index_asked:
            self.index_asked = True
            api = app.api
            self.index = rommlib.load_music_index(api.base)      # last time's, at once; replaced if RomM has changed

            def read():
                stats = api.music_stats()
                kept = rommlib.load_music_index(api.base)
                return kept if kept and kept.get("stats") == stats else rommlib.build_music_index(api, stats)

            def failed(e):
                self.index_error = str(e)
            app.bg(read, lambda v: setattr(self, "index", v or self.index), failed)

    # ---------------------------------------------------------------- what's on it

    def pills(self):
        app, pl = self.app, self.app.player
        st = self.stats or {}
        out = []
        if pl.queue and pl.current():
            out.append({"key": "now", "label": _("Now playing"), "dot": theme.ACCENT_HI if pl.state == "playing" else theme.FAINT})
        out.append({"key": ("all",), "label": _("Shuffle everything"), "name": _("Shuffle everything"), "title": _("Everything"),
                    "shuffle": True, "whole": True, "load": lambda: app.api.music_all("tracks"), "count": st.get("total_tracks") or 0,
                    "seconds": st.get("total_duration_seconds") or 0})
        out.append({"key": "search", "label": _("Search")})
        out.append({"key": "menu", "label": _("Menu music: On") if app.cfg["menu_music"] else _("Menu music: Off"),
                    "dot": theme.GREEN if app.cfg["menu_music"] else None})
        return out

    def lists(self):
        api, out = self.app.api, []
        if not self.lists_why:
            if self.favourites:
                out.append({"key": ("favourites",), "name": _("Favourites"), "kind": _("Starred in RomM"), "small": True,
                            "count": self.favourites, "load": lambda: api.music_all("favorites")})
            for p in self.playlists or []:
                out.append({"key": ("playlist", p["id"]), "name": p["name"], "count": p.get("track_count") or 0, "small": True,
                            "kind": _("Playlist by %s") % p.get("owner_username", _("someone")) if p.get("is_public") else
                            _("Your playlist"),
                            "load": lambda pid=p["id"]: api.music_all("playlists/%d/tracks" % pid)})
        for m in self.sources["mixes"]:
            out.append({"key": ("mix", m["name"]), "name": m["name"], "kind": _("Mix"), "count": None,
                        "about": mix_summary(m["filters"]) or _("every track"),
                        "sample": lambda f=m["filters"]: rommlib.music_mix_sample(api, f),
                        "load": lambda f=m["filters"]: rommlib.music_mix_tracks(api, f)})
        return out

    def albums(self):
        """Every soundtrack as the index has it; before the index is in, as RomM's list of games gives it."""
        if self.index:
            return self.index["albums"]
        return [{"rom_id": g["rom_id"], "name": g.get("name") or "", "platform": g.get("platform_name") or "",
                 "cover": g.get("cover_url"), "count": g.get("count") or 0} for g in (self.games or {}).values()]

    def shelves(self):
        """The shelves under Browse by, as rows: {"key", "kind" ("shelf", or "note": a line that isn't
        focused), "label", "items", "tile"}. Worked out again only when what they're made of changes."""
        by = VIEWS[self.view][0]
        mixes = repr(self.sources["mixes"])
        sig = (id(self.index), id(self.games), by, self.favourites, id(self.playlists), self.lists_why,
               mixes, frozenset(self.here), self.index_error, rommlib.language_gen())      # (their words: the language)
        if self.cached[0] == sig:
            return self.cached[1]
        if self.cached[0] is not None and self.cached[0][6] != mixes:      # a mix was changed: what was read for the old one goes
            for d in (self.tracks, self.sums):
                for k in [k for k in d if isinstance(k, tuple) and k[0] == "mix"]:
                    del d[k]
        out, albums = [], self.albums()
        lists = self.lists()
        if lists:
            out.append({"key": "lists", "kind": "shelf", "label": _("Your lists"), "items": lists, "tile": "list"})
        if self.index and len(albums) > RECENT:
            recent = [a for a in rommlib.music_sorted(albums, "added") if a.get("added")][:RECENT]
            if recent:
                out.append({"key": "recent", "kind": "shelf", "label": _("Recently added"), "albums": recent})
        here = [a for a in albums if a["rom_id"] in self.here]
        if here:
            out.append({"key": "here", "kind": "shelf", "label": _("On this box"), "albums": rommlib.music_sorted(here)})
        if by != "system" and not self.index:
            out.append({"key": "wait", "kind": "note", "label": self.index_error or _("Reading RomM's jukebox…")})
        else:
            for label, group in rommlib.music_groups(albums, by):
                out.append({"key": ("group", by, label), "kind": "shelf", "label": label, "albums": group})
            if not albums:
                out.append({"key": "wait", "kind": "note",
                            "label": _("Loading…") if self.games is None else _("No soundtracks in RomM yet")})
        for row in out:
            if "albums" in row:
                row.update(items=[album_item(a) for a in row["albums"]], tile="album")
        self.cached = (sig, out)
        return out

    def rows(self):
        return [{"key": "pills", "kind": "pills", "items": self.pills()},
                {"key": "views", "kind": "views", "items": [{"key": ("view", k), "label": _v(lab)} for k, lab in VIEWS]}] + \
            self.shelves()

    def where(self, rows=None):
        """(rows, the focused row's index, the focused thing along it), the focus mended when its row has gone."""
        rows = rows or self.rows()
        i = next((k for k, r in enumerate(rows) if r["key"] == self.at), None)
        if i is None:
            i = next((k for k, r in enumerate(rows) if isinstance(r["key"], tuple)), None)        # a group's shelf
            if i is None:
                i = next((k for k, r in enumerate(rows) if r["kind"] == "shelf"), 0)
            if self.at is not None or rows[i]["kind"] == "shelf":
                self.at = rows[i]["key"]
        row = rows[i]
        col = self.view if row["kind"] == "views" else max(0, min(self.cols.get(row["key"], 0), len(row["items"]) - 1))
        return rows, i, col

    def current(self):
        rows, i, col = self.where()
        return rows[i], (rows[i]["items"][col] if rows[i]["items"] else None)

    def set_view(self, v):
        self.view = self.app.music_view = v % len(VIEWS)
        if isinstance(self.at, tuple):
            self.at = "views" if self.at[0] == "view" else None      # a group's shelf: onto the new grouping's first

    # ---------------------------------------------------------------- acting

    def crumbs(self):
        return [_("Music")]

    def nav_key(self):
        return self.at, tuple(sorted((str(k), v) for k, v in self.cols.items())), self.view

    def hints(self):
        row, it = self.current()
        if row["kind"] == "views":
            return [("LEFT RIGHT", _("Browse by")), ("B", _("Back"))]
        if row["kind"] == "pills":
            return [("A", _("Play") if it and it["key"] == ("all",) else _("Open")), ("L R", _("Browse by")), ("B", _("Back"))]
        own = [("A", _("Open")), ("X", _("Play"))] + ([("Y", _("See all"))] if row.get("tile") == "album" else [])
        return own + [("L R", _("Browse by")), ("B", _("Back"))]

    def action(self, a):
        app = self.app
        row, it = self.current()
        if a in ("ok", "x") and it:
            key = it["key"]
            if row["kind"] == "views":
                pass                                # left and right have chosen already
            elif key == "now":
                app.open_player()
            elif key == "menu":
                app.push(MusicScreen(app))
            elif key == "search":
                app.push(MusicSearchInput(app, _("Search music"), "", self.search, primary=_("Search"),
                                          help=_("Finds soundtracks by the game's name, composers, and tracks by their "
                                                 "title, artist or album.")))
            elif a == "ok" or row["kind"] == "shelf":
                self.open_item(it, play=a == "x")
        elif a == "y" and row.get("tile") == "album":
            app.push(AlbumWallScreen(app, row["label"], row["albums"]))
        elif a in ("l1", "r1"):
            self.set_view(self.view + (1 if a == "r1" else -1))
        elif a in ("left", "right", "up", "down"):
            self.move(a)
        else:
            super().action(a)

    def search(self, value):
        app = self.app
        app.pop()
        if (value or "").strip():
            app.push(MusicSearchScreen(app, value.strip(), {"albums": self.albums()}))

    def move(self, a):
        rows, i, col = self.where()
        row = rows[i]
        if a in ("left", "right"):
            col += 1 if a == "right" else -1
            if row["kind"] == "views":
                if 0 <= col < len(VIEWS):
                    self.set_view(col)
            else:
                self.cols[row["key"]] = max(0, min(col, len(row["items"]) - 1))
            return
        d = 1 if a == "down" else -1
        j = i + d
        while 0 <= j < len(rows) and rows[j]["kind"] == "note":
            j += d
        if 0 <= j < len(rows):
            self.at = rows[j]["key"]

    def tap(self, key, i):
        rows, at, col = self.where()
        row = next((r for r in rows if r["key"] == key), None)
        if row is None:
            return
        if row["kind"] == "views":
            self.at = key
            self.set_view(i)
            self.at = "views"
            return
        same = rows[at]["key"] == key and col == i
        self.at = key
        self.cols[key] = i
        if same or row["kind"] == "pills":
            self.action("ok")

    # ---------------------------------------------------------------- drawing

    def row_h(self, row):
        if row["kind"] == "pills":
            return T(PILL_H) + 18
        if row["kind"] == "views":
            return int(tab_row_height(self.f) + 0.999) + 22
        if row["kind"] == "note":
            return T(56)
        return T(HEAD_H) + (T(SHELF_TILE[0]) + T(LIST_FOOT) if row["tile"] == "list" else SHELF_TILE[1]) + SHELF_GAP

    def draw(self, c):
        app, f = self.app, self.f
        if self.load_error and self.stats == {}:
            self.draw_load_error(c)
            return
        rows, at, col = self.where()
        ys, y = [], 0
        for row in rows:
            ys.append(y)
            y += self.row_h(row)
        total = y - SHELF_GAP
        top, bottom = ys[at], ys[at] + self.row_h(rows[at]) - (SHELF_GAP if rows[at]["kind"] == "shelf" else 0)
        if at <= 2 and bottom <= COLUMN.height:
            top = 0                                    # the first shelf fits under the pills: show them with it
        self.off = max(bottom - COLUMN.height, min(self.off, top))
        self.off = max(0, min(self.off, max(0, total - COLUMN.height)))
        area = pygame.Rect(COLUMN.left - 8, COLUMN.top - 6, COLUMN.width + 16, COLUMN.height + 6)
        old = c.get_clip()
        c.set_clip(SR(area).clip(old) if old else SR(area))
        for k, row in enumerate(rows):
            y = COLUMN.top + ys[k] - self.off
            if y + self.row_h(row) < COLUMN.top - 6 or y > COLUMN.bottom:
                continue
            on = k == at
            if row["kind"] == "pills":
                self.draw_pills(c, row, y, col if on else None)
            elif row["kind"] == "views":
                self.draw_views(c, row, y, on)
            elif row["kind"] == "note":
                text(c, f.body, row["label"], (COLUMN.left, y + 14), theme.RED if self.index_error else theme.DIM, maxw=COLUMN.width)
            else:
                n = len(row["items"])
                # a list's name and count are words under its mosaic: the tile widens with the text
                tile = (T(SHELF_TILE[0]), T(SHELF_TILE[0]) + T(LIST_FOOT)) if row["tile"] == "list" else SHELF_TILE
                sh = self.shelf_of.setdefault(row["key"], Shelf(tile, TILE_GAP))
                sh.tile = tile
                per = max(1, (COLUMN.width + TILE_GAP) // (tile[0] + TILE_GAP))
                note = "{:,} / {:,}".format(col + 1, n) if on and n > per else "{:,}".format(n)
                if row["key"] == "lists" and self.lists_why:
                    note = _("Favourites and playlists need another token")
                if row["key"] == "lists" and self.lists_why:
                    fit_line(c, row["label"], (COLUMN.left, y), theme.TEXT, COLUMN.width // 2, (f.h3, f.body),
                             bg=theme.BG, slot=("shelf-head", row["key"]))
                    fit_line(c, note, (COLUMN.right, y + 2), theme.AMBER, COLUMN.width // 2 - 16, (f.small, f.tiny),
                             "topright", bg=theme.BG, slot=("shelf-note", row["key"]))
                else:
                    head_row(c, f, y, row["label"], "{:,}".format(n), x0=COLUMN.left, x1=COLUMN.right,
                             right="{:,} / {:,}".format(col + 1, n) if on and n > per else "")
                sh.draw(c, app, row["items"], COLUMN.left, COLUMN.right, y + T(HEAD_H), col if on else None,
                        tile=self.list_tile if row["tile"] == "list" else self.album_tile,
                        on_tap=lambda i, key=row["key"]: self.tap(key, i), clip=area)
        c.set_clip(old)
        if total - self.off > COLUMN.height:
            _fade(c, theme.BG, SR(pygame.Rect(area.left, COLUMN.bottom - 40, area.width, 40)), "bottom")
        if self.off > 0:
            _fade(c, theme.BG, SR(pygame.Rect(area.left, COLUMN.top - 6, area.width, 30)), "top")
        self.draw_panel(c, rows[at], rows[at]["items"][col] if rows[at]["items"] else None)

    def draw_pills(self, c, row, y, focus):
        """What's playing, Shuffle everything, Search and Menu music: a places row (as Home's) across
        the column; the pill of what plays carries a dot (lit while it plays), Menu music's when on."""
        pills = row["items"]
        rects = places_row(c, self.f, [(p["label"], "") for p in pills], y, focus=focus, app=self.app,
                           on_tap=lambda i: self.tap("pills", i), x0=COLUMN.left, x1=COLUMN.right, h=T(PILL_H))
        for p, r in zip(pills, rects):
            if p.get("dot") and r.right <= COLUMN.right and r.left >= COLUMN.left:
                draw.circle(c, p["dot"], (r.left + 14, r.centery), 4)

    def draw_views(self, c, row, y, on):
        """Browse by as the tab row (LB RB from anywhere); with the focus here the grouping in use
        carries the focus ring, and left and right move it."""
        f = self.f
        tabs = [(i, v["label"], "") for i, v in enumerate(row["items"])]
        got = tab_row(c, f, y, tabs, self.view, _v(VIEW_ABOUT[VIEWS[self.view][0]]), app=self.app,
                      on_tap=lambda i: self.tap("views", i), x0=COLUMN.left, x1=COLUMN.right)
        if on and self.view in got:
            r = got[self.view].inflate(4, 0)
            rrect(c, theme.ACCENT, (r.left, r.top, r.width, r.height + 4), 10, 2)

    def draw_panel(self, c, row, it):
        app = self.app
        if it is None:
            return
        key = it["key"]
        if row["kind"] == "shelf" or key == ("all",):
            self.item_panel(c, it, ("X", "Y") if row.get("tile") == "album" else ("X",) if row["kind"] == "shelf" else ())
            return
        p = Side(c, self.f, SIDE, app=app, key=str(key), slot="music-panel")
        if row["kind"] == "views":
            by, label = VIEWS[self.view]
            groups = [r for r in self.shelves() if isinstance(r["key"], tuple)]
            p.title(_("Browse by: %s") % _v(label).lower())
            p.y -= 8
            p.prose(_v(VIEW_ABOUT[by]), lines=3)
            if groups:
                p.pair(_("Shelves"), "{:,}".format(len(groups)))
                p.pair(_("Soundtracks"), "{:,}".format(len(self.albums())))
                p.space(6)
                p.rule()
                for g in groups[:max(0, int(p.room() // T(24)))]:
                    p.pair(g["label"], "{:,}".format(len(g["items"])), theme.FAINT, theme.DIM)
            elif not self.index:
                p.prose(self.index_error or _("Reading RomM's jukebox for the first time. It's kept after that, and read "
                                              "again only when RomM's soundtracks change."))
        elif key == "menu":
            st = rommlib.music_status()
            p.verb(_("Open"), "go", _("On") if app.cfg["menu_music"] else _("Off"), fn=lambda: self.action("ok"))
            p.title(_("Menu music"), sub=_("In EmulationStation's menus"))
            if st["tracks"]:
                p.pair(_("In the menus"), "%s · %s" % (plural_tracks(st["tracks"]), human_size(st["bytes"])))
                p.space(8)
            p.prose(_("Have EmulationStation play these soundtracks in its menus: your favourites, a playlist, the games "
                      "on this box, or a mix. It's separate from what you play here."))
        elif key == "search":
            p.verb(_("Open"), "go", fn=lambda: self.action("ok"))
            p.title(_("Search"), sub=_("Soundtracks, composers and tracks"))
            p.prose(_("Type part of a game's name, a composer or a track title. Soundtracks and composers are found on "
                      "the box at once; tracks are asked of RomM."))
        elif key == "now":
            pl = app.player
            t = pl.current()
            p.verb(_("Open"), "go", _("Track %(n)d of %(total)d") % {"n": pl.at + 1, "total": len(pl.order)}, fn=lambda: self.action("ok"))
            h = max(120, min(224, p.room() - T(150)))
            album_art(c, app, t.get("rom_id"), t.get("game_cover_url") or t.get("cover_url"), (p.x, p.y, p.w, h),
                      t.get("game_name") or "", left=True)
            p.space(h + 14)
            p.title(track_title(t), sub=t.get("artist") or "", center=True)
            p.line("%s · %s" % (_v(STATE_WORDS[pl.state]).rstrip("…"), pl.what), theme.ACCENT_HI, center=True)


class AlbumWallScreen(AlbumFocus, Screen):
    """One shelf, or one composer's soundtracks, as a wall of covers. A opens, X plays, Y changes
    the order (by name, newest in RomM, longest, oldest game); L and R go a screenful, L2 and R2
    to the next letter while it's in name order."""

    def __init__(self, app, title, albums):
        super().__init__(app)
        self.init_focus()
        self.title, self.albums = title, list(albums)
        self.sort, self.i, self.top = 0, 0, 0
        self.listed = self.letters = None

    def items(self):
        if self.listed is None:
            self.listed = [album_item(a) for a in rommlib.music_sorted(self.albums, SORTS[self.sort][0])]
        return self.listed

    def tile(self):
        w = (COLUMN.width - WALL_GAP * (WALL_PER - 1)) // WALL_PER
        return w, w * 4 // 3

    def rows_shown(self):
        return max(1, (COLUMN.height - T(HEAD_H) + WALL_GAP) // (self.tile()[1] + WALL_GAP))

    def crumbs(self):
        return self.trail(self.title)

    def nav_key(self):
        return self.i, self.sort

    def hints(self):
        own = [("A", _("Open")), ("X", _("Play")), ("Y", _("Sort: %s") % _v(SORTS[self.sort][1]))]
        if SORTS[self.sort][0] == "name" and len(self.starts()) > 1:
            own.append(("L2 R2", _("A–Z")))
        if len(self.items()) > WALL_PER * self.rows_shown():
            own += [("L", _("Page up")), ("R", _("Page down"))]
        return own + [("B", _("Back"))]

    def starts(self):
        if self.letters is not None:
            return self.letters
        out, last = [], None
        for i, it in enumerate(self.items()):
            letter = rommlib.music_letter(it["name"])
            if letter != last:
                out.append((i, letter))
                last = letter
        self.letters = out
        return out

    def action(self, a):
        items = self.items()
        n = len(items)
        self.i = max(0, min(self.i, n - 1))
        if a in ("ok", "x") and items:
            self.open_item(items[self.i], play=a == "x")
        elif a == "y":
            self.sort = (self.sort + 1) % len(SORTS)
            self.listed, self.letters, self.i, self.top = None, None, 0, 0
        elif a in ("left", "right"):
            d = 1 if a == "right" else -1
            if 0 <= self.i % WALL_PER + d < WALL_PER and 0 <= self.i + d < n:
                self.i += d
        elif a in ("up", "down", "l1", "r1"):
            step = WALL_PER * (self.rows_shown() if a in ("l1", "r1") else 1)
            j = self.i + (step if a in ("down", "r1") else -step)
            if 0 <= j < n:
                self.i = j
            elif a in ("down", "r1") and self.i // WALL_PER < (n - 1) // WALL_PER:
                self.i = n - 1                         # under a shorter last row: its end
            elif a == "l1":
                self.i %= WALL_PER
        elif a in ("l2", "r2") and SORTS[self.sort][0] == "name":
            to = letter_jump(self.starts(), self.i, a == "r2")
            if to:
                self.i = to[0]
        else:
            super().action(a)

    def tap(self, i):
        if self.i == i:
            self.action("ok")
        else:
            self.i = i

    def draw(self, c):
        app, f = self.app, self.f
        items = self.items()
        self.i = max(0, min(self.i, len(items) - 1))
        tw, th = self.tile()
        vis = self.rows_shown()
        row = self.i // WALL_PER
        self.top = max(row - vis + 1, min(self.top, row))
        rows = (len(items) + WALL_PER - 1) // WALL_PER
        head_row(c, f, COLUMN.top, self.title, "{:,}".format(len(items)), x0=COLUMN.left, x1=COLUMN.right,
                 right=_v(SORTS[self.sort][1]))
        y0 = COLUMN.top + T(HEAD_H)
        for i, it in enumerate(items):
            r_i, c_i = divmod(i, WALL_PER)
            if not (self.top <= r_i < self.top + vis):
                continue
            r = pygame.Rect(COLUMN.left + c_i * (tw + WALL_GAP), y0 + (r_i - self.top) * (th + WALL_GAP), tw, th)
            app.hit(r, lambda i=i: self.tap(i))
            self.album_tile(c, it, r, i == self.i)
        if rows > vis:
            scrollbar(c, (COLUMN.right + 8, y0, 4, vis * (th + WALL_GAP) - WALL_GAP), vis / rows, self.top / (rows - vis))
        if items:
            self.item_panel(c, items[self.i], ("X", "Y"))
        else:
            text(c, f.body, _("No soundtracks here"), (COLUMN.left, y0 + 12), theme.DIM)


class MusicSearchScreen(ListScreen):
    """What a search found: soundtracks whose game's name holds every word typed, composers the same
    way (both from what the box knows of the jukebox), then tracks RomM finds by title, artist or
    album. A opens a soundtrack or a composer's soundtracks, and plays a track (the tracks found
    play on from it)."""
    ROWS, ROW_H = 9, 56

    def __init__(self, app, query, index):
        super().__init__(app)
        self.query = query
        albums, composers = rommlib.music_find(index, query)
        self.found = [{"kind": "album", "item": album_item(a)} for a in albums] + \
                     [{"kind": "composer", "name": n, "albums": v} for n, v in composers]
        self.tracks = None                         # the tracks RomM found; [] when it found none or couldn't be asked
        self.more = 0                              # tracks found beyond the ones listed
        self.sel = self.scroll = 0

    def enter(self):
        if self.tracks is not None:
            return
        api, q = self.app.api, self.query

        def got(page):
            tracks, total = page
            self.tracks, self.more = list(tracks), max(0, total - len(tracks))
        self.app.bg(lambda: api.music_page("tracks", SEARCH_TRACKS, search=q), got, self.load_failed("tracks"))

    def listed(self):
        return self.found + [{"kind": "track", "track": t} for t in self.tracks or []]

    def key(self):
        return ("search", self.query)

    def crumbs(self):
        return self.trail(_("\"%s\"") % self.query)

    def hints(self):
        rows = self.listed()
        kind = rows[min(self.sel, len(rows) - 1)]["kind"] if rows else None
        return self.list_hints(("A", _("Play") if kind == "track" else _("Open"))) if rows else [("B", _("Back"))]

    def action(self, a):
        app, rows = self.app, self.listed()
        if a == "ok" and rows:
            row = rows[min(self.sel, len(rows) - 1)]
            if row["kind"] == "album":
                it = row["item"]
                api, rid = app.api, it["rom_id"]
                app.push(TracksScreen(app, it["name"], lambda: album_order(api.music_all("tracks", rom_id=rid)), it["key"]))
            elif row["kind"] == "composer":
                app.push(AlbumWallScreen(app, row["name"], row["albums"]))
            else:
                pl, t = app.player, row["track"]
                if pl.active() and pl.key == self.key() and pl.playing(t):
                    pl.toggle()
                elif not rommlib.music_playable(t):
                    app.toast(_("\"%s\" is in a format the app can't play") % track_title(t), theme.AMBER)
                else:
                    pl.play(self.tracks, t, _("Search: %s") % self.query, self.key())
        elif not self.nav(a):
            super().action(a)

    def draw(self, c):
        app, f, pl = self.app, self.f, self.app.player
        lst, pan = COLUMN, SIDE
        rows = self.listed()
        n_alb = sum(1 for r in self.found if r["kind"] == "album")
        n_comp = len(self.found) - n_alb
        parts = [_n("{:,} soundtrack", "{:,} soundtracks", n_alb).format(n_alb)] if n_alb else []
        parts += [_n("{:,} composer", "{:,} composers", n_comp).format(n_comp)] if n_comp else []
        if self.tracks:
            parts.append(plural_tracks(len(self.tracks)) + ("+" if self.more else ""))
        head_row(c, f, lst.top, _("Search: %s") % self.query, x0=lst.left, x1=lst.right,
                 right=" · ".join(parts) if parts else _("Asking RomM…") if self.tracks is None else "")
        if not rows:
            if self.load_error:
                self.draw_load_error(c, ROWS_TOP + 8)
            else:
                text(c, f.body, _("Asking RomM…") if self.tracks is None else
                     _("Nothing in RomM's jukebox matches \"%s\"") % self.query,
                     (lst.left + 8, ROWS_TOP + 12), theme.DIM, maxw=lst.width - 16)
            return
        self.clamp()
        live = pl.active() and pl.key == self.key()
        for i in self.visible():
            row = rows[i]
            r = pygame.Rect(lst.left, ROWS_TOP + (i - self.scroll) * self.ROW_H, lst.width, self.ROW_H - 4)
            app.hit(r, lambda i=i: self.tap_row(i))
            if row["kind"] == "album":
                it = row["item"]
                sub = _("Soundtrack · %s") % it["kind"] if it["kind"] else _("Soundtrack")
                if it["kind"] and measure(f.small, sub) > lst.width - 260:
                    sub = it["kind"]                      # (larger text: the system alone; the cover says it's a soundtrack)
                list_row(c, f, r, i == self.sel, it["name"], sub,
                         plural_tracks(it["count"]), theme.FAINT, slot="search-row",
                         thumb=lambda tr, it=it: album_art(c, app, it["rom_id"], it.get("cover"), tr, fit=False), chevron=True)
            elif row["kind"] == "composer":
                n = len(row["albums"])
                list_row(c, f, r, i == self.sel, row["name"], _("Composer"), _n("{:,} soundtrack", "{:,} soundtracks", n).format(n),
                         theme.FAINT, slot="search-row", chevron=True)
            else:
                t = row["track"]
                cur = live and pl.playing(t)
                sub = " · ".join(x for x in (t.get("artist"), t.get("album") or t.get("game_name")) if x)
                status = _v(STATE_WORDS[pl.state]) if cur else clock(t["duration_seconds"]) if t.get("duration_seconds") else ""
                list_row(c, f, r, i == self.sel, track_title(t), sub, status, theme.ACCENT_HI if cur else theme.FAINT, slot="search-row",
                         label_color=theme.ACCENT_HI if cur else None,
                         thumb=lambda tr, t=t: album_art(c, app, t.get("rom_id"), t.get("game_cover_url") or t.get("cover_url"), tr, fit=False))
        self.draw_scrollbar(c, lst.right + 6, ROWS_TOP)
        row = rows[min(self.sel, len(rows) - 1)]
        p = Side(c, f, pan, app=app, key=self.sel, slot="search-panel")
        if row["kind"] == "album":
            it = row["item"]
            p.verb(_("Open"), "go", plural_tracks(it["count"]), fn=lambda: self.action("ok"))
            h = max(120, min(224, p.room() - T(150)))
            album_art(c, app, it["rom_id"], it.get("cover"), (p.x, p.y, p.w, h), it["name"], left=True)
            p.space(h + 14)
            p.title(it["name"], sub=" · ".join(x for x in (it["kind"], str(it["year"]) if it.get("year") else "") if x),
                    sub_color=theme.FAINT, center=True)
            p.y -= 6
            if it.get("artist"):
                p.pair(_c("jukebox field", "By"), it["artist"])   # i18n: the artist or composer of an album or track
            if it.get("seconds"):
                p.pair(_("Length"), "%s · %s" % (plural_tracks(it["count"]), minutes(it["seconds"])))
        elif row["kind"] == "composer":
            n = len(row["albums"])
            p.verb(_("Open"), "go", _n("{:,} soundtrack", "{:,} soundtracks", n).format(n), fn=lambda: self.action("ok"))
            p.title(row["name"], sub=_("Composer"), sub_color=theme.FAINT)
            for a in row["albums"][:max(0, int(p.room() // T(24)))]:
                p.pair(a.get("name") or "", a.get("platform") or "", theme.FAINT, theme.DIM)
        else:
            t = row["track"]
            p.verb(_("Play"), "go", clock(t["duration_seconds"]) if t.get("duration_seconds") else "", fn=lambda: self.action("ok"))
            h = max(120, min(224, p.room() - T(170)))
            album_art(c, app, t.get("rom_id"), t.get("game_cover_url") or t.get("cover_url"), (p.x, p.y, p.w, h), t.get("game_name") or "", left=True)
            p.space(h + 14)
            p.title(track_title(t), sub=t.get("artist") or "", center=True)
            p.y -= 6
            p.pair(_c("jukebox field", "From"), t.get("album") or t.get("game_name") or "")   # i18n: the album or game the track is from
            p.pair(_("System"), t.get("platform_name") or "")


class TracksScreen(ListScreen):
    """A list of tracks (a soundtrack, a playlist, a mix, everything) and, beside it, what's
    playing from it, or the list itself when nothing is. A plays from the selected track, and
    the list plays on from there; on the track that's playing it pauses. X pauses whatever
    plays here, Y shuffles, L2/R2 go to the previous and next track. Leaving the screen doesn't
    stop the music. A soundtrack's rows are one line (number, title, length); a list across
    several soundtracks names each track's artist and game under it."""

    def __init__(self, app, title, load, key, shuffle=False, autoplay=False, game=None):
        super().__init__(app)
        self.title, self.load, self.key, self.shuffle, self.autoplay, self.game = title, load, key, shuffle, autoplay, game
        self.items = None
        self.sel = self.scroll = 0
        self.many = False            # tracks of more than one album: a row says which
        self.about = {"seconds": 0, "artists": [], "years": None, "genres": [], "games": 0}     # of the whole list, worked out once
        self.was = None              # the track that was playing when last drawn

    @property
    def ROW_H(self):
        return T(56 if self.many else 46)

    @property
    def ROWS(self):
        h = 56 if self.many else 46
        return (9 if self.many else 11) * h // T(h)

    def enter(self):
        if self.items is not None:
            return

        def got(tracks):
            self.items = list(tracks or [])
            self.many = len({(t.get("album"), t.get("rom_id")) for t in self.items}) > 1
            years = [t["year"] for t in self.items if isinstance(t.get("year"), int)]
            self.about = {"seconds": sum(t["duration_seconds"] for t in self.items if isinstance(t.get("duration_seconds"), (int, float))),
                          "artists": sorted({t["artist"] for t in self.items if isinstance(t.get("artist"), str) and t["artist"]}),
                          "years": (min(years), max(years)) if years else None,
                          "genres": sorted({t["genre"] for t in self.items if isinstance(t.get("genre"), str) and t["genre"]}),
                          "games": len({t.get("rom_id") for t in self.items})}
            pl = self.app.player
            if self.autoplay and self.items and self in self.app.stack and not (self.mine() and pl.active()):
                pl.play(self.items, None, self.title, self.key, shuffle=self.shuffle)      # (left before it arrived: stays quiet)
            self.to_current()
        self.app.bg(self.load, got, self.load_failed("items"))

    def mine(self):
        """The player's queue is this list."""
        pl = self.app.player
        return bool(pl.queue) and pl.key == self.key

    def live(self):
        return self.mine() and self.app.player.active()

    def to_current(self):
        cur = self.app.player.current() if self.mine() else None
        for i, t in enumerate(self.items or []):
            if cur and t.get("rom_file_id") == cur.get("rom_file_id"):
                self.sel = i

    def crumbs(self):
        return self.trail(self.title)

    def hints(self):
        pl, rows = self.app.player, self.listed()
        t = rows[min(self.sel, len(rows) - 1)] if rows else None
        if not self.live():
            return self.list_hints(("A", _("Play")), ("X", _("Play all")), ("Y", _("Shuffle")))
        word = _("Resume") if pl.state == "paused" else _("Pause")
        if pl.state == "loading":                  # nothing to pause yet
            own = [] if pl.playing(t) else [("A", _("Play"))]
        else:
            own = [("A", word)] if pl.playing(t) else [("A", _("Play")), ("X", word)]     # on the playing track A and X do the same
        return self.list_hints(*own, ("Y", _("In order") if pl.shuffle else _("Shuffle")), ("L2 R2", _("Previous, next")))

    def action(self, a):
        app, pl, rows = self.app, self.app.player, self.listed()
        live = self.live()
        if a == "ok" and rows:
            t = rows[min(self.sel, len(rows) - 1)]
            if live and pl.playing(t):
                pl.toggle()
            elif not rommlib.music_playable(t):
                app.toast(_("\"%s\" is in a format the app can't play") % track_title(t), theme.AMBER)
            else:
                pl.play(rows, t, self.title, self.key)
        elif a == "x" and rows:
            if live:
                pl.toggle()
            else:
                pl.play(rows, None, self.title, self.key, shuffle=False)
                self.to_current()
        elif a == "y" and rows:
            if live:
                pl.set_shuffle(not pl.shuffle)
                app.toast(_("Shuffled from here on") if pl.shuffle else _("In the list's order from here on"))
            else:
                pl.play(rows, None, self.title, self.key, shuffle=True)
                self.to_current()
        elif a in ("l2", "r2"):
            if live:
                (pl.next if a == "r2" else pl.prev)()
        elif not self.nav(a):
            super().action(a)

    def follow(self):
        """The selection stays on the playing track when it was on it and the track changed."""
        cur = self.app.player.current() if self.live() else None
        fid = cur.get("rom_file_id") if cur else None
        rows = self.listed()
        if fid != self.was and self.was is not None and rows \
                and rows[min(self.sel, len(rows) - 1)].get("rom_file_id") == self.was:
            self.to_current()
        self.was = fid

    def draw(self, c):
        app, f, pl = self.app, self.f, self.app.player
        lst, pan = COLUMN, SIDE
        rows = self.listed()
        head_row(c, f, lst.top, self.title, x0=lst.left, x1=lst.right,
                 right="%s · %s" % (plural_tracks(len(rows)), minutes(self.about["seconds"])) if rows else "")
        if self.draw_load_error(c, ROWS_TOP + 8):
            return
        if self.items is None:
            text(c, f.body, _("Loading…"), (lst.left + 8, ROWS_TOP + 12), theme.DIM)
        elif not rows:
            text(c, f.body, _("No tracks here"), (lst.left + 8, ROWS_TOP + 12), theme.DIM)
        self.clamp()
        self.follow()
        live = self.live()
        for i in self.visible():
            t = rows[i]
            r = pygame.Rect(lst.left, ROWS_TOP + (i - self.scroll) * self.ROW_H, lst.width, self.ROW_H - 4)
            app.hit(r, lambda i=i: self.tap_row(i))
            cur, ok = live and pl.playing(t), rommlib.music_playable(t)
            dur = clock(t["duration_seconds"]) if t.get("duration_seconds") else ""
            if cur:
                status = _v(STATE_WORDS[pl.state]) if pl.state != "playing" else "%s / %s" % (clock(pl.position()), dur or "?")
            else:
                status = dur if ok else _("Can't be played here")
            sub = " · ".join(x for x in (t.get("artist"), t.get("album") or t.get("game_name")) if x) if self.many else ""

            def mark(center, i=i, cur=cur):
                if cur:
                    play_mark(c, theme.ACCENT_HI, center, paused=pl.state == "paused", size=11)
                else:
                    text(c, f.small, str(i + 1), center, theme.FAINT, "center")
                return True
            list_row(c, f, r, i == self.sel, track_title(t), sub, status, theme.ACCENT_HI if cur else theme.FAINT,
                     slot="track-row", label_color=theme.ACCENT_HI if cur else None if ok else theme.FAINT, mark=mark, mark_w=52)
        self.draw_scrollbar(c, lst.right + 6, ROWS_TOP)
        if rows:
            (self.panel_playing if live else self.panel_list)(c, pan, rows)

    def cover(self, c, t, rect, tracks=None):
        """The art for the panel: a soundtrack's cover, or a mosaic of the covers a mixed list draws on."""
        if t is not None:
            return album_art(c, self.app, t.get("rom_id"), t.get("game_cover_url") or t.get("cover_url"), rect,
                             t.get("game_name") or "", left=True)
        rect = pygame.Rect(rect)
        side = min(rect.width, rect.height)
        r = pygame.Rect(rect.left, rect.top, side, side)
        mosaic(c, self.app, covers_of(self.app, tracks), r)
        return r

    def panel_list(self, c, pan, rows):
        """Nothing from here is playing: the list itself, and the one big action."""
        app, pl = self.app, self.app.player
        p = Side(c, self.f, pan, app=app, key=str(self.key), slot="tracks-panel")
        p.actions(hint_actions(self, ("X", "Y")))
        t = rows[min(self.sel, len(rows) - 1)]
        p.verb(_("Play"), "go", _("from track %(n)d: %(track)s") % {"n": self.sel + 1, "track": track_title(t)} if self.sel else _("from the top"),
               fn=lambda: self.action("ok"))
        if self.mine() and pl.error:
            p.status(pl.error, theme.RED)
        h = max(120, min(232, p.room() - T(210)))
        self.cover(c, None if self.many else rows[0], (p.x, p.y, p.w, h), rows)
        p.space(h + 14)
        artists, years = self.about["artists"], self.about["years"]
        if self.many:
            sub = _n("%d soundtrack", "%d soundtracks", self.about["games"]) % self.about["games"]
        else:
            sub = artists[0] if len(artists) == 1 else _n("{:,} artist", "{:,} artists", len(artists)).format(len(artists)) \
                if artists else ""
        p.title(self.title, sub=sub, sub_color=theme.DIM, center=True)
        p.y -= 6
        p.pair(_("Length"), "%s · %s" % (plural_tracks(len(rows)), minutes(self.about["seconds"])))
        if not self.many:
            p.pair(_("Platform"), rows[0].get("platform_name") or "")
            if years:
                p.pair(_("Released"), str(years[0]))
            genres = self.about["genres"]
            if genres:
                p.pair(_("Genre"), ", ".join(genres[:2]))
        elif years:
            p.pair(_("Years"), _("%(first)d to %(last)d") % dict(zip(("first", "last"), years)) if years[0] != years[1] else str(years[0]))

    def panel_playing(self, c, pan, rows):
        """Something from here is playing: the track, how far in, the controls, what's next."""
        app, f, pl = self.app, self.f, self.app.player
        t = pl.current()
        p = Side(c, f, pan, app=app, key=t.get("rom_file_id"), slot="now-panel")
        p.actions([("L2 R2", _("Previous, next"), None),
                   ("Y", _("In order") if pl.shuffle else _("Shuffle"), lambda: self.action("y"))])
        # the one big control: pause or resume, with the track's progress along its foot
        r = p.reserve(lambda: self.action("x"))
        dur = t.get("duration_seconds") or 0
        pos = min(pl.position(), dur or 1e9)
        rrect(c, theme.BG2, r, 12)
        gx = r.left + 18
        cy = r.top + 23 - (T(10) - 10)              # (larger text: clear of the bar)
        gx += button_glyph(c, f, "X", gx, cy - 11) + 12
        text(c, f.h3, {"playing": _("Pause"), "paused": _("Resume"), "loading": _("Loading…")}.get(pl.state, _("Play")),
             (gx, cy),
             theme.TEXT, "midleft")
        text(c, f.small, "%s / %s" % (clock(pos), clock(dur) if dur else "?"), (r.right - 20, cy), theme.DIM, "midright")
        progress_bar(c, (r.left + 18, r.bottom - 14, r.width - 36, 6), pos / dur if dur else 0,
                     theme.ACCENT if pl.state == "playing" else theme.FAINT)
        # the track
        text(c, f.small, _v(STATE_WORDS[pl.state]), (p.x, p.y), theme.ACCENT_HI if pl.state == "playing" else theme.FAINT)
        note = (_("%(n)d of %(total)d, shuffled") if pl.shuffle else _("%(n)d of %(total)d")) % {"n": pl.at + 1, "total": len(pl.order)}
        text(c, f.small, note, (p.x + p.w, p.y), theme.FAINT, "topright")
        p.space(T(30))
        ar = self.cover(c, t, (p.x, p.y, 132, 176))
        tx = p.x + 132 + 18
        tw = p.x + p.w - tx
        lines = min(2, len(wrap(f.h2, track_title(t), tw)))
        ty = p.y + 6 + scroll_text(c, f.h2, track_title(t), (tx, p.y + 2, tw, lines * T(32)), theme.TEXT,
                                   key=t.get("rom_file_id"), line_h=T(32), bg=theme.BG, slot="now-title").height
        marquee(c, f.body, t.get("artist") or _("Unknown artist"), (tx, ty), theme.DIM, maxw=tw, bg=theme.BG,
                slot="now-artist", key=t.get("rom_file_id"))
        marquee(c, f.small, t.get("album") or t.get("game_name") or "", (tx, ty + T(36)), theme.FAINT, maxw=tw, bg=theme.BG,
                slot="now-album", key=t.get("rom_file_id"))
        about = (t.get("platform_name"), str(t["year"]) if isinstance(t.get("year"), int) else None)
        marquee(c, f.small, " · ".join(x for x in about if x), (tx, ty + T(60)), theme.FAINT, maxw=tw, bg=theme.BG,
                slot="now-about", key=t.get("rom_file_id"))
        p.space(max(176, ty + T(60) + T(24) - p.y) + 18)     # under the cover, or the lines beside it
        # what's next
        nxt = [pl.queue[i] for i in pl.order[pl.at + 1:pl.at + 1 + max(0, int((p.room() - 30 - 2 * (T(24) - 24)) // T(24)))]]
        if nxt:
            p.rule()
            p.label(_("Up next"))
            for x in nxt:
                p.pair(track_title(x), clock(x["duration_seconds"]) if x.get("duration_seconds") else "", theme.FAINT, theme.DIM)
        elif p.room() > T(40):
            p.rule()
            p.label(_("The last track of this list"))
