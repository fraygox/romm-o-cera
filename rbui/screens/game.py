"""A game's own page: cover and backdrop, facts, summary, your RomM (status, rating, note,
RetroAchievements), screenshots, a QR to open it on your phone, and its one verb."""

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v
from rbui import pads, theme
from rbui.theme import W
from rbui.draw import button_glyph, card, glyph_width, marquee, measure, progress_bar, rom_title, scroll_fits, scroll_text, text
from rbui.modals import ActionMenu, Confirm, ManageMenu
from rbui.screens.about import draw_qr
from rbui.screens.base import ListScreen, Screen
from rbui.screens.jukebox import album_order, TracksScreen
from rbui.screens.music import minutes, plural_tracks
from rbui.screens.versions import also, also_line, open_versions, versions_entry
from rbui.widgets.chips import stars, status_chip
from rbui.widgets.factsheet import fact_row_h, facts
from rbui.widgets.hero import (backdrop, day, game_note, game_verb, meta_line, press_verb, time_ago, verb_button,
                               verb_note, VERB_H)
from rbui.widgets.layout import Panel, ROWS_TOP, need_width, split, list_head, list_row
from rbui.widgets.tiles import cover, placeholder, shot

X0, X1 = 48, W - 48                 # the page's edges
TOP = 92
COVER = pygame.Rect(X0, TOP, 240, 320)
TX = COVER.right + 32               # the column right of the cover
TW = X1 - TX
SHOTS_Y, SHOT_H, SHOT_GAP = 452, 176, 12
SIDE = pygame.Rect(X0 + 3 * (270 + SHOT_GAP), SHOTS_Y, X1 - (X0 + 3 * (270 + SHOT_GAP)), SHOT_H)   # verb, QR
ROW_PITCH = 28                      # a line of the Your RomM strip


def status_word(st):
    """The chip for your RomM status: Playing and the backlog first, then RomM's own word."""
    return _("Playing") if st["now_playing"] else _("On your backlog") if st["backlogged"] else st["label"]    # i18n: your status for a game in RomM: Playing is RomM's Now Playing, On your backlog its Backlogged


def plain_note(content):
    """A note's Markdown as one line of plain text."""
    return " ".join(s for _, s in rommlib.release_note_lines(content))


def dlc_only(system):
    """What RomM-o-Cera fetches beside a game is DLC alone: a PS4 .zar game's (its update is in it).
    Otherwise it's an update and DLC; each sentence that says which is written out both ways."""
    return system in rommlib.PKG_SYSTEMS


def layout_facts(size, lay):
    """(the Size fact, the Format fact) of a game whose files RomM's layout describes: the size with
    what it takes unpacked, the format with its discs and what it becomes here."""
    if lay["unpacked"]:
        size = _("{size} · {unpacked} unpacked").format(
            size=size, unpacked=("~" if lay["estimated"] else "") + human_size(lay["unpacked"]))
    fmt = lay["label"]
    if lay["discs"] > 1:
        fmt = _n("{n} disc, {format}", "{n} discs, {format}", lay["discs"]).format(n=lay["discs"], format=fmt)
    if fmt and lay["convert"]:
        fmt = _("{format} (becomes {target})").format(format=fmt, target=_v(lay["convert"]))   # Rubik has no arrow glyph
    return size, fmt


class GameScreen(Screen):
    """One game, the whole screen. A: its verb (Play now / Download, as a list's A), X: its
    Actions, left/right: the previous or next game of the list it came from (source: a screen
    with sel, listed() and page_rom(i) -> rom or None while it loads), B: back. why: RomM's
    reason it was recommended."""

    def __init__(self, app, rom, why=None, source=None, then=None):
        super().__init__(app)
        self.source, self.then = source, then
        self.me = None
        app.bg(lambda: app.api.me(), lambda me: setattr(self, "me", me or {}), lambda e: setattr(self, "me", {}))
        self.show(rom, why)

    def show(self, rom, why=None):
        self.rom, self.why = rom, why
        self.qr = None
        self.box = None                 # {"copy": box_copy, "play": played_here} once asked
        self.box_for = None
        self.ost = None                 # (tracks, seconds) of its soundtrack in RomM, once asked
        self.ost_for = None
        self.menu_music = None          # its soundtrack is one of the menu music's sources (read once)
        self.extras_for = None          # (rom id, status) extras_here was read for
        self.extras_got = None          # (RomM's update and DLC files, the ones on the box)

    # ---- data
    def record(self):
        """The list's record merged with RomM's detail record once it's here (off the UI thread)."""
        d = self.app.detail(self.rom)
        return dict(self.rom, **d) if d else self.rom

    def detail_loaded(self):
        return bool(self.app.details.get(self.rom["id"]))

    def status(self):
        return self.app.rom_status(self.rom)

    def box_facts(self):
        """The box's copy and its plays here, asked off the UI thread whenever the game is found on
        the box (again after a download or a delete)."""
        app, rom = self.app, self.rom
        system = app.system_for(rom)
        here = self.status()[0] == "installed"
        want = (rom["id"], here)
        if want != self.box_for:
            self.box_for, self.box = want, None
            if here:
                def ask():
                    return {"copy": rommlib.box_copy(app.library, rom, system),
                            "play": rommlib.played_here(app.library, rom, system)}

                def got(res, want=want):
                    if self.box_for == want:
                        self.box = res
                app.bg(ask, got, lambda e: None)
        return self.box or {}

    def soundtrack(self, rec):
        """(tracks, seconds) of the game's soundtrack in RomM's jukebox, asked once off the UI
        thread for a game RomM says has one; None until it's known, or when there is none."""
        rid = self.rom["id"]
        if rec.get("has_soundtrack") and self.ost_for != rid:
            self.ost_for, self.ost = rid, None
            api = self.app.api

            def got(tracks, rid=rid):
                if self.ost_for == rid and tracks:
                    self.ost = (len(tracks), sum(t.get("duration_seconds") or 0 for t in tracks))
            self.app.bg(lambda: api.music_all("tracks", rom_id=rid), got, lambda e: None)
        return self.ost if self.ost_for == rid else None

    def play_soundtrack(self):
        """The game's soundtrack, playing from its first track, with its list in front."""
        app, rid = self.app, self.rom["id"]
        app.push(TracksScreen(app, rom_title(self.rom), lambda: album_order(app.api.music_all("tracks", rom_id=rid)),
                              ("game", rid), autoplay=True))

    def in_menu_music(self):
        if self.menu_music is None:
            self.menu_music = self.rom["id"] in rommlib.load_music_sources()["games"]
        return self.menu_music

    def toggle_menu_music(self):
        """Add this game's soundtrack to the menu music, or take it out again."""
        app, rid = self.app, self.rom["id"]
        sel = rommlib.load_music_sources()
        add = rid not in sel["games"]
        if add:
            sel["games"].append(rid)
        else:
            sel["games"].remove(rid)
        try:
            rommlib.save_music_sources(sel)
        except OSError as e:
            app.toast(_("That couldn't be saved (%s)") % (e.strerror or e), theme.RED)
            return
        self.menu_music = add
        if not add:
            app.toast(_("Its soundtrack leaves the menu music"))
        elif app.cfg["menu_music"]:
            app.toast(_("Its soundtrack joins the menu music"), theme.GREEN)
        else:
            app.toast(_("Saved. Menu music is off: switch it on under Music on Home"))
        app.sync_music()

    def extras(self, rec):
        """(RomM's update and DLC files for it, True when they're all on the box); None for a
        game with none, or while its detail record loads. What's here is read again when its
        state changes (a download of them finished, the game deleted)."""
        if not self.detail_loaded():
            return None
        system = self.app.system_for(self.rom)
        files = rommlib.romm_extra_files(rec, system) if system else []
        if not files:
            return None
        want = (self.rom["id"], self.status())
        if want != self.extras_for:
            self.extras_for = want
            try:
                self.extras_got = rommlib.extras_on_box(self.rom, files, system)
            except OSError:
                self.extras_got = False
        return files, self.extras_got

    def game_bytes(self, rec):
        """RomM's size for the game; without what else RomM keeps in its folder (update, DLC, hacks...)."""
        return self.app.rom_bytes(rec)

    def extras_fact(self, rec):
        got = self.extras(rec)
        if not got:
            return ""
        files, here = got
        out = "%s · %s" % (rommlib.extras_about(files), human_size(rommlib.extras_bytes(files)))
        if here:
            system = self.app.system_for(self.rom)
            # i18n: where the update and DLC are installed: in the emulator Eden, or in a folder
            out += " · " + (_("in Eden") if system not in rommlib.PKG_SYSTEMS and self.app.eden_state() == "ready" else
                            _("in %s") % self.app.extras_where(system))      # i18n: %s is a folder ("saves/ps4/dlc")
        return out

    def notes(self, rec):
        if not self.detail_loaded():
            return []
        uid = (self.me or {}).get("id")
        return rommlib.my_notes(rec, uid if type(uid) is int else None)

    def ra(self, rec):
        """(earned, total, hardcore) for the RetroAchievements bar, or None to hide it: nothing
        while your RomM user loads, when it couldn't be read, or when it has no RA account linked."""
        if not rommlib.ra_linked(self.me):
            return None
        prog = rommlib.ra_progress(self.me, rec)
        if prog and prog["total"]:
            return prog["earned"], prog["total"], prog["earned_hardcore"]
        summ = rommlib.ra_summary(rec)
        if summ and summ[0]:
            return 0, summ[0], 0
        return None

    def achievements(self, rec):
        """The game's RetroAchievements with what you earned, for the Achievements list; [] when
        it has none listed or your RomM has no RA account linked (or isn't known yet)."""
        if not rommlib.ra_linked(self.me):
            return []
        return rommlib.ra_achievements(self.me, rec)

    def show_achievements(self, items):
        self.app.push(AchievementsScreen(self.app, items))

    def shot_count(self, rec):
        """Screenshots to show (at most 3); None while the detail record that lists them loads."""
        n = len(rommlib.screenshot_paths(rec))
        if not n and self.rom["id"] not in self.app.details:
            return None
        return [i for i in range(min(3, n)) if not self.app.art_missing(("shot", self.rom["id"], i))]

    def platform_in_crumbs(self):
        plat = self.app.platform_by_id.get(self.rom.get("platform_id"))
        name = plat and (plat.get("display_name") or plat.get("name"))
        return bool(name) and name in self.trail()

    def meta_line(self, rec):
        return meta_line(self.app, rec, platform=not self.platform_in_crumbs())

    def facts(self, rec):
        app = self.app
        md = rec.get("metadatum") or {}
        lay = app.layout(self.rom)
        size = human_size(self.game_bytes(rec))
        name = rec.get("fs_name") or ""
        ext = (rec.get("fs_extension") or (name.rpartition(".")[2] if "." in name else "")).upper()
        copy = self.box_facts().get("copy") if self.status()[0] == "installed" else None
        if copy:
            romm_fmt = lay["label"] if lay else ext
            if lay and ext in ("ZIP", "7Z", "RAR"):
                romm_fmt = _("{format} in a {archive}").format(format=romm_fmt, archive=ext.lower())
            out = [(_("On this box"), " · ".join(b for b in (_v(copy["format"]), human_size(copy["size"]),
                                                          "roms/%s" % app.system_for(self.rom)) if b)),
                   (_("In RomM"), " · ".join(b for b in (romm_fmt, size) if b))]
        else:
            fmt = ext
            if lay:
                size, fmt = layout_facts(size, lay)
            out = [(_("Size"), size), (_("Format"), fmt)]
        ra = rommlib.ra_summary(rec)
        return out + [
            (_("Region"), "/".join(rec.get("regions") or [])),
            (_("Developer"), ", ".join((md.get("developers") or [])[:2])),
            (_("Update & DLC"), self.extras_fact(rec)),
            (_("Achievements"), (_("%(n)d · %(points)d points") % dict(zip(("n", "points"), ra))) if ra and ra[0] else ""),
            (_("Manual"),
             _("Included") if rommlib.manual_path(rec) else ""),    # i18n: the game's manual comes with it
            (_("Soundtrack"), self.soundtrack_fact(rec)),
        ]

    def soundtrack_fact(self, rec):
        ost = self.soundtrack(rec)
        if not ost:
            return ""
        if self.in_menu_music():
            return _("{tracks} · {time} · in the menu music").format(tracks=plural_tracks(ost[0]), time=minutes(ost[1]))
        return "%s · %s" % (plural_tracks(ost[0]), minutes(ost[1]))

    # ---- controls
    def verb(self):
        return game_verb(self.app, self.rom, play_detail="roms/%s" % self.app.system_for(self.rom))

    def hints(self):
        v = self.verb()
        out = [] if v["kind"] in ("busy", "off") else [("A", v["label"])]
        out.append(("X", pads.ACTIONS))
        if also(self.app, self.rom)[1]:
            out.append(("Y", _("Versions")))
        if self.source is not None:
            out.append(("LEFT RIGHT", _("Next game")))
        return out + [("B", _("Back"))]

    def crumbs(self):
        return self.trail(rom_title(self.rom))

    def nav_key(self):
        return self.rom.get("id")

    def action(self, a):
        if a == "ok":
            self.go()
        elif a == "x":
            self.open_menu()
        elif a == "y":
            self.versions()
        elif a in ("left", "right"):
            self.step(1 if a == "right" else -1)
        else:
            super().action(a)

    def go(self):
        """The verb: Play now when it's here (the game menu's own Play now), else the download prompt."""
        press_verb(self.app, self.rom, self.status())

    def open_menu(self):
        """The game's Actions: what its menu in a list offers (delete, download again when it's
        here), More like this, and Game night from the list it came from."""
        app, rom = self.app, self.rom
        entries = [(_("More like this"), _("Games RomM says are like it"), self.more_like)] + \
            versions_entry(app, rom, self.show)
        night = getattr(self.source, "game_night", None)
        if night:
            entries.append((_("Game night"), _("Roll a game from the list this one is in"), night))
        ach = self.achievements(self.record())
        if ach:
            got = sum(1 for a in ach if a["earned"] is not None)
            entries.append((_("Achievements"), _("{earned} of {total} earned").format(earned=got, total=len(ach)),
                            lambda: self.show_achievements(ach)))
        ost = self.soundtrack(self.record())
        if ost:
            about = "%s · %s" % (plural_tracks(ost[0]), minutes(ost[1]))
            entries.append((_("Play soundtrack"), _("%s, here in the app") % about, self.play_soundtrack))
            entries.append((_("Remove soundtrack from menu music"), about, self.toggle_menu_music)
                           if self.in_menu_music() else
                           (_("Add soundtrack to menu music"), _("%s, played in EmulationStation's menus") % about,
                            self.toggle_menu_music))
        got = self.extras(self.record())
        box = []                            # its update and DLC, with the rest that's about the box
        installed = self.status()[0] == "installed"
        if got and installed and not got[1]:
            files = got[0]
            about = "%s · %s" % (rommlib.extras_about(files), human_size(rommlib.extras_bytes(files)))
            system = app.system_for(rom)
            box.append((_("Get its DLC") if dlc_only(system) else _("Get its update and DLC"),
                        "%s · %s" % (about, app.extras_note(system)),
                        lambda: app.eden_first(lambda: app.start_download(rom, extras="only"), system)))
        if self.status()[0] != "active" and rommlib.extras_here(rom):     # (also once the game itself is gone)
            system = app.system_for(rom)
            where = app.extras_where(system)
            box.append((_("Remove its DLC") if dlc_only(system) else _("Remove its update and DLC"),
                        _("Keeps the game · %s") % where if installed else where, self.ask_remove_extras))
        if installed:
            play = app.play_entry(rom)[0]              # the menu's own Play now: the page's verb has it
            entries += [None] + box + [e for e in ManageMenu(app, rom, then=self.then).entries if e and e[0] != play]
        elif box:
            entries += [None] + box
        app.modal = ActionMenu(app, rom_title(rom), entries)

    def versions(self):
        """Y: RomM's other versions over the page; the one picked is shown on it, in this one's place."""
        if also(self.app, self.rom)[1]:
            open_versions(self.app, self.rom, self.show, on_page=True)

    def ask_remove_extras(self):
        app, rom = self.app, self.rom
        system = app.system_for(rom)
        where, stays = app.extras_where(system), self.status()[0] == "installed"
        if dlc_only(system):
            title = _("Remove its DLC?")
            body = (_("Its DLC files go from %s; the game stays.") if stays else _("Its DLC files go from %s.")) % where
        else:
            title = _("Remove its update and DLC?")
            body = (_("Its update and DLC files go from %s; the game stays.") if stays else
                    _("Its update and DLC files go from %s.")) % where
        app.modal = Confirm(app, title, body, _("Remove"), lambda: app.remove_extras(rom, then=self.forget_extras),
                            danger=True)

    def forget_extras(self):
        self.extras_for = None              # read what's here again

    def more_like(self):
        from rbui.screens.games import more_like
        more_like(self.app, self.rom)

    def step(self, d):
        """The previous or next game of the source list (one still loading: stay)."""
        src = self.source
        if src is None:
            return
        i = src.sel + d
        if not 0 <= i < len(src.listed()):
            return
        rom = src.page_rom(i)
        if rom is None:
            return
        src.sel = i
        why = getattr(src, "why", None)
        self.show(rom, why.get(rom["id"]) if isinstance(why, dict) else None)

    # ---- drawing
    def draw(self, c):
        """With screenshots: cover and text above (the Your RomM strip right under the summary,
        at the lowest level with the cover's foot), the shots and the verb/QR column below (the
        mockup). Without: the text runs down the right column, the QR goes under the cover and the
        Your RomM strip and the verb share the column's foot."""
        app, f, rom = self.app, self.f, self.rom
        rec = self.record()
        backdrop(c, app, rom, (0, 64, W, 340))
        cover(c, app, rom, COVER, fit=True)
        y = self.draw_head(c, rec)
        shots = self.shot_count(rec)
        strip_h = self.strip_height(rec)
        if shots == []:
            verb = pygame.Rect(SIDE.left, SIDE.bottom - 32 - VERB_H, SIDE.width, VERB_H)
            strip = pygame.Rect(TX, verb.top, verb.left - 16 - TX, strip_h)
            bottom = verb.top - 16
            qr = pygame.Rect(X0, SIDE.bottom - 120, 120, 120)
            cap = pygame.Rect(X0, COVER.bottom + 18, COVER.width, qr.top - 12 - COVER.bottom - 18)
        else:
            verb = pygame.Rect(SIDE.left, SIDE.top, SIDE.width, VERB_H)
            strip = pygame.Rect(TX, COVER.bottom - strip_h, TW, strip_h)
            bottom = (strip.top if strip_h else COVER.bottom) - 10
            qr = pygame.Rect(SIDE.left, SIDE.bottom - 80, 80, 80)
            cap = pygame.Rect(qr.right + 14, qr.top, SIDE.right - qr.right - 14, qr.height)
        pairs = [p for p in self.facts(rec) if p[1]]
        row_h = fact_row_h(f, pairs)
        y = facts(c, f, pairs, (TX, y, TW, max(row_h, min(2 * row_h, bottom - y - 40))), cols=3 if len(pairs) > 4 else 2,
                  key=rom["id"], slot="game-facts", bg=theme.BG,
                  strong=(_("On this box"), _("In RomM"))).bottom + 6
        summ = rec.get("summary") or ""
        fits = True
        if summ and bottom - y >= 40:
            fits = scroll_fits(f.small, summ, TW, bottom - y, 20)
            y = scroll_text(c, f.small, summ, (TX, y, TW, bottom - y), theme.DIM, key=rom["id"], line_h=20,
                            bg=theme.BG, slot="game-summary").bottom
        if strip_h and shots != [] and fits:          # the strip follows a short summary, not a gap
            strip.top = min(strip.top, y + 14)
        if strip_h:
            self.draw_strip(c, rec, strip)
        if shots:
            self.draw_shots(c, rec, shots)
        elif shots is None:             # the record that lists them is on its way
            self.draw_shots(c, rec, [0, 1, 2], loading=True)
        app.hit(verb, lambda: self.action("ok"))
        verb_button(c, f, verb, **self.verb())
        verb_note(c, f, verb, game_note(app, rom))
        self.draw_qr(c, qr, cap)

    def draw_head(self, c, rec):
        """Title (one big line, or two smaller), the meta line, RomM's reason. Returns the y below."""
        f = self.f
        title = rom_title(rec)
        y = TOP
        if measure(f.h1, title) <= TW:
            text(c, f.h1, title, (TX, y - 4), theme.TEXT)
            y += 44
        else:
            y = scroll_text(c, f.h2, title, (TX, y, TW, 2 * 30), theme.TEXT, key=rec["id"], line_h=30,
                            bg=theme.BG, slot="game-title").bottom + 6
        meta = self.meta_line(rec)
        names, n = also(self.app, self.rom)
        room = TW
        if n:                           # the other versions, at the end of the same line
            g = glyph_width(f, "Y") + 8
            line = also_line(f.body, names, n, TW - (measure(f.body, meta) + 32 if meta else 0) - g)
            x = X1 - measure(f.body, line)
            text(c, f.body, line, (x, y), theme.ACCENT_HI)
            button_glyph(c, f, "Y", x - g, y)
            self.app.hit((x - g - 8, y - 6, X1 - x + g + 16, 34), self.versions)
            room = x - g - 24 - TX
        if meta:
            marquee(c, f.body, meta, (TX, y), theme.DIM, maxw=room, bg=theme.BG, slot="game-meta")
        if meta or n:
            y += 28
        if self.why:
            marquee(c, f.small, self.why, (TX, y), theme.ACCENT_HI, maxw=TW, bg=theme.BG, slot="game-why")
            y += 24
        return y + 6

    def strip_rows(self, rec):
        """What the Your RomM strip holds: (status word, stars 0-5, note, played here) and the RA
        bar's (earned, total, hardcore); each None when there's nothing to say."""
        st = rommlib.user_status(rec)
        word = status_word(st) or None
        rating = round(st["rating"] / 2) if st["rating"] else None       # RomM rates out of 10
        notes = self.notes(rec)
        note = plain_note(notes[0]["content"]) if notes else None
        play = None
        p = self.box_facts().get("play") if self.status()[0] == "installed" else None
        if p and p.get("playcount"):
            n = p["playcount"]
            play = _n("Played here {when} · {n} play", "Played here {when} · {n} plays", n).format(
                when=time_ago(p["last_played"]), n=n) if p.get("last_played") else \
                _n("Played %d time here", "Played %d times here", n) % n
        return (word, rating, note, play), self.ra(rec)

    def strip_height(self, rec):
        first, ra = self.strip_rows(rec)
        n = any(first) + bool(ra)
        return 10 + ROW_PITCH * n if n else 0

    def draw_strip(self, c, rec, r):
        f = self.f
        (word, rating, note, play), ra = self.strip_rows(rec)
        card(c, r)
        cy = r.top + 19
        if any((word, rating, note, play)):
            x, right = r.left + 16, r.right - 16
            if play:
                right = text(c, f.small, play, (right, cy), theme.DIM, "midright", maxw=r.width // 2).left - 16
            if word:
                x = status_chip(c, f.small, word, (x, cy), anchor="midleft").right + 12
            if rating:
                x = stars(c, rating, (x, cy)) + 12
            if note and right - x > 40:
                marquee(c, f.small, _("“%s”") % note, (x, cy), theme.DIM, maxw=right - x, anchor="midleft",
                        bg=theme.PANEL, slot="game-note", key=rec["id"])
            cy += ROW_PITCH
        if ra:
            earned, total, hard = ra
            progress_bar(c, (r.left + 16, cy - 3, 180, 6), earned / total, theme.GREEN)
            lab = text(c, f.small, "RetroAchievements", (r.right - 16, cy), theme.FAINT, "midright")
            s = _n("{earned} of {total} achievements · {hard} hardcore", "{earned} of {total} achievements · {hard} hardcore",
                   total) if hard else _n("{earned} of {total} achievements", "{earned} of {total} achievements", total)
            s = s.format(earned=earned, total=total, hard=hard)
            text(c, f.small, s, (r.left + 210, cy), theme.DIM, "midleft", maxw=lab.left - 16 - (r.left + 210))

    def draw_shots(self, c, rec, shots, loading=False):
        f = self.f
        text(c, f.small, _("Screenshots"), (X0, SHOTS_Y - 24), theme.FAINT)
        n = len(shots)
        span = SIDE.left - SHOT_GAP - X0
        w = min(int(SHOT_H * 16 / 9), (span - SHOT_GAP * (n - 1)) // n)
        for k, i in enumerate(shots):
            r = pygame.Rect(X0 + k * (w + SHOT_GAP), SHOTS_Y, w, SHOT_H)
            if loading:
                placeholder(c, f, "", r)
            else:
                shot(c, self.app, rec, i, r)

    def draw_qr(self, c, qr, cap):
        """The QR to the game's page in RomM, its caption and address in cap."""
        app, f, rom = self.app, self.f, self.rom
        url = rommlib.display_url(app.cfg.get("url") or "", mask="").rstrip("/")
        rid = rom["id"]
        if rid < 0:                     # a version in a game's folder: that game's page has it
            rid = rom.get("_of") or (app.details.get(rid) or {}).get("_of")
        if not url or not rid:
            return
        if self.qr is None:
            self.qr = rommlib.qr_matrix("%s/rom/%d" % (url, rid))
        draw_qr(c, self.qr, qr)
        scroll_text(c, f.small, _("Open it in RomM on your phone."), (cap.left, cap.top + 2, cap.width, cap.height - 24),
                    theme.DIM, line_h=20, bg=theme.BG, slot="game-qr")
        host = url.split("://")[-1]
        text(c, f.tiny, "%s/rom/%d" % (host, rid), (cap.left, cap.bottom - 2), theme.FAINT, "bottomleft",
             maxw=cap.width)


class AchievementsScreen(ListScreen):
    """A game's RetroAchievements as RomM lists them, the ones you earned first (ticked, with
    the day, newest first), then the rest in RA's order; the focused one in full in the panel.
    items: rommlib.ra_achievements(). Read-only: B goes back to the game's page."""
    ROWS, ROW_H = 9, 56

    def __init__(self, app, items):
        super().__init__(app)
        self.items = list(items)
        self.sel = self.scroll = 0

    def crumbs(self):
        return self.trail(_("Achievements"))

    def hints(self):
        return self.list_hints()

    def action(self, a):
        if not self.nav(a):
            super().action(a)

    def counts(self):
        """(earned, total, points earned, points in all)."""
        got = [a for a in self.items if a["earned"] is not None]
        return len(got), len(self.items), sum(a["points"] for a in got), sum(a["points"] for a in self.items)

    def row(self, a):
        """(label, sub, status, colour, tick, tag) for a row."""
        pts = _n("%d point", "%d points", a["points"]) % a["points"]
        if a["earned"] is None:
            return a["title"], a["description"], pts, theme.DIM, False, None
        return a["title"], a["description"], day(a["earned"]) or _("Earned"), theme.GREEN, True, pts

    def draw(self, c):
        f = self.f
        rows = [self.row(a) for a in self.items]
        lst, pan = split(need_width(f, [r[:3] for r in rows]) + 120)
        earned, total, _p, _a = self.counts()
        list_head(c, f, lst, _("Achievements"), _("{earned} of {total} earned").format(earned=earned, total=total))
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width):
            label, sub, status, col, tick, tag = rows[i]
            list_row(c, f, r, on, label, sub, status, col, slot="ach", status_tick=tick, tag=tag)
        self.draw_scrollbar(c, lst.right + 6, ROWS_TOP)
        self.draw_panel(c, pan)

    def draw_panel(self, c, pan):
        earned, total, pts, all_pts = self.counts()
        pn = Panel(c, self.f, pan, app=self.app, key=self.sel, slot="ach-panel")
        pn.figure(_("{earned} of {total}").format(earned=earned, total=total),
                  _("{points} of {all} points").format(points=pts, all=all_pts))
        pn.bar(earned / total if total else 0.0, theme.GREEN)
        if not self.items or pn.room() < 90:
            return
        a = self.items[max(0, min(self.sel, len(self.items) - 1))]
        pn.space(4)
        pn.rule()
        pn.title(a["title"], small=True)
        pn.pair(_("Points"), "%d" % a["points"])
        if a["earned"] is None:
            pn.pair(_("Earned"), _("Not yet"))
        else:
            when = day(a["earned"]) or _("Yes")
            pn.pair(_("Earned"), _("%s · hardcore") % when if a["hardcore"] else when, theme.GREEN)
        pn.space(6)
        pn.prose(a["description"])
