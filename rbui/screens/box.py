"""On this box: the drive as the hero, its sections as tabs (LB/RB) over their lists."""
import os
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v, N_
from rbui import theme
from rbui.theme import mix, T, W
from rbui.draw import card, fit_line, hatch, leading, measure, meter, rrect, text
from rbui.widgets.layout import section_label
from rbui.screens.base import Screen
from rbui.screens.box_data import (bios_pill, bios_rows, conversion_status, disk_space,
                                   games_count, installed_games, pending_roms, RESULT_LABELS, short_reason, space_bar,
                                   space_parts, storage_by_system)
from rbui.screens.compress import (cant_convert_rows, compress_by_system, compress_scan, CantConvertScreen,
                                   CompressSystemScreen, needs)
from rbui.screens.installed import ConversionsScreen, InstalledScreen
from rbui.screens.elsewhere import ElsewhereScreen
from rbui.screens.space import FreeUpScreen, LeftoversScreen
from rbui.screens.bios import BiosScreen
from rbui.screens.check import (AuditScreen, CheckScreen, check_counts, DOOR, not_fully_checked, unmatched_line,
                                unverified_line)
from rbui.modals import InfoDialog
from rbui.widgets.gamegrid import short_platform
from rbui.widgets.hero import day
from rbui.widgets.spotlight import hero_frame, hero_words, M, tab_row, whole_sentences
from rbui.widgets.spotlist import (cover_lead, door_h, door_row, list_message, list_top, row_pitch,
                                   row_rect, rows_fit, spot_row, CONTENT_BOTTOM)

COL2 = 624                    # the second column (Space, Game info)
LEFT_W = 540                  # the first column's width: the hero's words column
DRIVE = pygame.Rect(624, 0, W - M - 624, 20)       # the drive's bar in the hero's art area (top: hero top + 26)


class OnThisBoxScreen(Screen):
    """What's on the box. The hero is the drive: what's free, what uses it, what needs you. Under
    it a tab for each section, LB/RB between them: Games (from RomM, biggest first), Elsewhere (the
    games the app didn't download), Space (the
    biggest systems and the ways to clean up), Compress (by system), BIOS, Checks (what the last
    check found), Conversions, Game info. Up/down move along a tab's list; A opens the row in its
    section's own screen, focused on it: every action (delete, compress, fetch, download again)
    and its confirmation is there, as before."""
    ITEMS = [("games", N_("Games from RomM")), ("elsewhere", N_("Games from elsewhere")), ("space", N_("Space")), ("compress", N_("Compress games already here")),
             ("bios", N_("BIOS files")), ("check", N_("Check games")), ("conv", N_("Conversions")),
             ("info", N_("Fill in game info"))]                     # (_v() where drawn)
    TABS = [("games", N_("Games")), ("elsewhere", N_("Elsewhere")), ("space", N_("Space")), ("compress", N_("Compress")), ("bios", N_("BIOS")),
            ("check", N_("Checks")), ("conv", N_("Conversions")), ("info", N_("Game info"))]

    def __init__(self, app):
        super().__init__(app)
        self.sel = 0                        # the tab, as an index of TABS (ITEMS: the same order)
        self.games = self.elsewhere = self.storage = self.leftovers = self.bios = self.counts = None
        self.elsewhere_error = ""           # why they couldn't be listed (EmulationStation didn't answer)
        self.kept_rows = {}                 # tab -> (its games, their rows)
        self.audit = {}                     # the last finished check; None: never checked, {}: not read yet
        self.convs, self.conv_at = [], 0
        self.compress = None
        self.cant = []                      # systems with disc images no converter takes
        self.row = {}                       # tab -> the focused row's index
        self.scroll = {}                    # tab -> the first row shown
        self.col = {}                       # tab -> 0 or 1: the column (Space, Game info)

    def enter(self):
        app = self.app

        def scanned():
            app.asides.settle()              # (a task just taken out of the queue is out)
            skipped = []
            return compress_scan(skipped), cant_convert_rows(skipped)
        app.bg(scanned, lambda v: (setattr(self, "compress", v[0]), setattr(self, "cant", v[1])),
               lambda e: (setattr(self, "compress", []), setattr(self, "cant", [])))
        app.bg(lambda: installed_games(app.library), lambda v: setattr(self, "games", v),
               lambda e: setattr(self, "games", []))
        app.bg(lambda: rommlib.elsewhere_games(app.library),
               lambda v: (setattr(self, "elsewhere", v), setattr(self, "elsewhere_error", "")),
               lambda e: (setattr(self, "elsewhere", self.elsewhere or []), setattr(self, "elsewhere_error", str(e))))
        app.bg(lambda: storage_by_system(app.library), lambda v: setattr(self, "storage", v),
               lambda e: setattr(self, "storage", []))
        app.bg(lambda: rommlib.find_leftovers(pending_roms(app)), lambda v: setattr(self, "leftovers", v),
               lambda e: setattr(self, "leftovers", []))
        app.bg(lambda: bios_rows(app), lambda v: setattr(self, "bios", v), lambda e: setattr(self, "bios", []))
        app.bg(rommlib.es_counts, lambda v: setattr(self, "counts", v), lambda e: setattr(self, "counts", {}))
        app.last_check(lambda a: setattr(self, "audit", a))
        self.convs, self.conv_at = app.convs.now().rows, time.time()

    def crumbs(self):
        return [_("On this box")]

    def nav_key(self):
        return self.sel, self.row.get(self.tab), self.col.get(self.tab)

    @property
    def tab(self):
        return self.TABS[self.sel][0]

    # ---------------------------------------------------------------- each tab's rows

    def rows(self, tab=None):
        """The focusable rows of a tab: [(kind, item)]; None while it's still being measured."""
        tab = tab or self.tab
        if tab in ("games", "elsewhere"):
            games = getattr(self, tab)
            if games is None:
                return None
            if self.kept_rows.get(tab, (None,))[0] is not games:       # (thousands: once a list, not every frame)
                self.kept_rows[tab] = games, [("game" if tab == "games" else "other", g) for g in games]
            return self.kept_rows[tab][1]
        if tab == "space":
            return [("leftovers", None), ("free", None)] + \
                [("system", r) for r in (self.storage or []) if not r.get("hidden")]
        if tab == "compress":
            if self.compress is None:
                return None
            return [("sys", r) for r in compress_by_system(self.compress)] + [("cant", r) for r in self.cant]
        if tab == "bios":
            return None if self.bios is None else [("bios", r) for r in self.bios]
        if tab == "check":
            a = self.audit
            if not a:
                return [("checknow", None)] if a is None else None
            return [("finding", f) for f in AuditScreen.order(a["findings"])] + [("unseen", DOOR)] + \
                ([("notes", None)] if self.check_notes() else [])
        if tab == "conv":
            return [("conv", r) for r in self.convs] if self.app.convs.known else None
        return [("infoall", None)] + [("infosys", s) for s in self.info_systems()]

    def check_notes(self):
        st = (self.audit or {}).get("stats") or {}
        return [x for x in (unverified_line(st), unmatched_line(st)) if x]

    def info_systems(self):
        """Systems with games here that RomM has a platform for, the most games first: [(system, n)]."""
        romm = {pl["_system"] for pl in self.app.platforms}
        return sorted(((k, v) for k, v in (self.counts or {}).items() if not romm or k in romm), key=lambda kv: -kv[1])

    @staticmethod
    def column_of(kind):
        """Space and Game info have two columns: which one a row is in."""
        return 1 if kind in ("free", "leftovers", "infosys") else 0

    def focus_index(self, rows=None):
        rows = self.rows() if rows is None else rows
        if not rows:
            return None
        i = max(0, min(self.row.get(self.tab, 0), len(rows) - 1))
        if self.tab in ("space", "info"):
            col = self.col.get(self.tab, 1 if self.tab == "space" else 0)
            mine = [k for k, (kind, _it) in enumerate(rows) if self.column_of(kind) == col] or list(range(len(rows)))
            if i not in mine:
                i = mine[0]
        return i

    def focused(self):
        rows = self.rows()
        i = self.focus_index(rows)
        return (None, None) if i is None else rows[i]

    # ---------------------------------------------------------------- input

    def hints(self):
        kind, it = self.focused()
        verb = {"system": _("Free up space here"), "infoall": _("Fill in"), "infosys": _("Fill in"),
                "notes": None, "checknow": _("Quick check")}.get(kind, _c("verb", "Open"))
        h = [("A", verb)] if kind and verb else []
        return h + [("B", _("Back"))]

    def action(self, a):
        if a in ("l1", "r1"):
            self.sel = (self.sel + (1 if a == "r1" else -1)) % len(self.TABS)
            return
        rows = self.rows()
        if a in ("up", "down", "left", "right"):
            if rows:
                self.move(a, rows)
            elif a in ("left", "right"):
                self.action("l1" if a == "left" else "r1")
        elif a == "ok" and rows:
            self.open(*rows[self.focus_index(rows)])
        else:
            super().action(a)

    def move(self, a, rows):
        tab = self.tab
        i = self.focus_index(rows)
        if tab in ("space", "info"):
            col = self.column_of(rows[i][0])
            if a in ("left", "right"):
                want = 0 if a == "left" else 1
                other = [k for k, (kind, _it) in enumerate(rows) if self.column_of(kind) == want]
                if want == col or not other:     # past the edge: the next tab, as LB/RB
                    return self.action("l1" if a == "left" else "r1")
                self.col[tab], self.row[tab] = want, other[0]
                return
            mine = [k for k, (kind, _it) in enumerate(rows) if self.column_of(kind) == col]
            p = mine.index(i) + (1 if a == "down" else -1)
            self.row[tab], self.col[tab] = mine[max(0, min(len(mine) - 1, p))], col
            return
        if a in ("left", "right"):          # one column: left/right move between the tabs, as LB/RB
            return self.action("l1" if a == "left" else "r1")
        self.row[tab] = max(0, min(len(rows) - 1, i + (1 if a == "down" else -1)))

    def tap_row(self, tab, i):
        """Touch: a first tap focuses the row, a second opens it."""
        rows = self.rows(tab)
        if tab != self.tab or not rows or i >= len(rows):
            return
        if self.focus_index(rows) == i:
            return self.open(*rows[i])
        self.row[tab] = i
        if tab in ("space", "info"):
            self.col[tab] = self.column_of(rows[i][0])

    def tap_tab(self, key):
        self.sel = next(i for i, (k, _l) in enumerate(self.TABS) if k == key)

    def open(self, kind, it):
        """A on a row: its section's own screen, on that row (the same screen and actions as before)."""
        app = self.app
        if kind in ("game", "other"):
            scr = InstalledScreen(app) if kind == "game" else ElsewhereScreen(app, self.elsewhere)
            scr.want = lambda g, gid=it["id"]: g.get("id") == gid
            app.push(scr)
        elif kind == "free":
            app.push(FreeUpScreen(app))
        elif kind == "leftovers":
            app.push(LeftoversScreen(app))
        elif kind == "system":
            app.push(FreeUpScreen(app, [it["system"]]))
        elif kind == "sys":
            app.push(CompressSystemScreen(app, it["system"]))
        elif kind == "cant":
            app.push(CantConvertScreen(app, it["system"], it["skipped"], it.get("sizes")))
        elif kind == "bios":
            scr = BiosScreen(app)
            scr.want = lambda r, sysn=it["system"]: r.get("system") == sysn
            app.push(scr)
        elif kind == "checknow":
            scr = CheckScreen(app)
            app.push(scr)
            scr.start(False)
        elif kind in ("finding", "unseen", "notes"):
            scr = CheckScreen(app)
            app.push(scr)
            listed = scr.listed()
            for k, f in enumerate(listed):
                if (kind == "unseen" and f is DOOR) or (kind == "notes" and k == len(listed) - 1) or \
                        (kind == "finding" and f.get("path") and f.get("path") == it.get("path")):
                    scr.sel = k
                    break
        elif kind == "conv":
            scr = ConversionsScreen(app)
            app.push(scr)
            for k, r in enumerate(scr.listed()):
                if r.get("name") == it.get("name") and r.get("kind") == it.get("kind"):
                    scr.sel = k
                    break
        elif kind == "infoall":
            InfoDialog.start_all(app)
        elif kind == "infosys":
            pids = app.platform_ids(it[0])
            if pids:
                InfoDialog.start(app, [(it[0], pids)])
            else:
                InfoDialog.start_all(app)          # (no platform list yet: it asks for it, and says so)

    # ---------------------------------------------------------------- the words

    def verdict(self, key):
        """The line a section's state comes to: (text, colour or None)."""
        if key in ("games", "elsewhere"):
            games = getattr(self, key)
            if games is None:
                return _("Measuring…"), None
            if not games:
                return _("None yet"), None
            return _("%s in all") % human_size(sum(g["size"] for g in games)), None
        if key == "space":
            total, free, keep = self.disk()
            if not total:
                return _("Can't read the drive"), theme.AMBER
            if free < keep:
                return _("%(free)s free: under the %(keep)s kept free") % {"free": human_size(free), "keep": human_size(keep)}, theme.AMBER
            return _("%(room)s for downloads, %(keep)s kept free") % {"room": human_size(free - keep), "keep": human_size(keep)}, None
        if key == "bios":
            if self.bios is None:
                return _("Checking…"), None
            here = [r for r in self.bios if r.get("here")]
            if not here:
                return _("No BIOS needed"), None
            offer = [r for r in here if r["offers"]]
            gone = [r for r in here if r["missing"] and not r["offers"]]
            if offer:
                if len(offer) == 1:
                    n = len(offer[0]["offers"])
                    return _n("%(system)s is missing %(n)s file RomM has", "%(system)s is missing %(n)s files RomM has", n) % {
                        "system": offer[0]["name"], "n": "{:,}".format(n)}, theme.ACCENT_HI
                return _n("%s system is missing files RomM has", "%s systems are missing files RomM has",
                          len(offer)) % "{:,}".format(len(offer)), theme.ACCENT_HI
            if gone:
                return _n("%s system missing files, not in RomM", "%s systems missing files, not in RomM",
                          len(gone)) % "{:,}".format(len(gone)), theme.AMBER
            return _n("All %s system complete", "All %s systems complete", len(here)) % "{:,}".format(len(here)), None
        if key == "check":
            a = self.audit
            if not a:
                return _("Not checked yet") if a is None else "", None
            when = day(a.get("time"))
            dmg, unread, dif = check_counts(a["findings"])
            if not a["findings"]:       # a quick check can't vouch for checksums: it says only what it saw
                k = not_fully_checked(a.get("stats"))
                if not a.get("deep"):
                    return _("Nothing wrong found on %s (quick check)") % when, None
                return (_n("Nothing wrong found on %(date)s · %(n)s not fully checked",
                           "Nothing wrong found on %(date)s · %(n)s not fully checked", k) % {"date": when, "n": "{:,}".format(k)} if k else
                        _("All good on %s") % when), None
            bits = ([_n("%s damaged", "%s damaged", dmg) % "{:,}".format(dmg)] if dmg else []) + \
                ([_n("%s can't be read", "%s can't be read", unread) % "{:,}".format(unread)] if unread else []) + \
                ([_n("%s differs from RomM", "%s differ from RomM", dif) % "{:,}".format(dif)] if dif else [])
            return ", ".join(bits), theme.RED if dmg or unread else theme.AMBER
        if key == "compress":
            if self.compress is None:
                return _("Looking…"), None
            ok = [c for c in self.compress if c["enabled"]]
            if not ok:
                return _("Nothing left to compress"), None
            return _("%s could be smaller") % human_size(sum(c["size"] for c in ok)), None
        if key == "conv":
            run = next((r for r in self.convs if r["kind"] == "running"), None)
            nq = sum(1 for r in self.convs if r["kind"] == "queued")
            if run:
                return (_n("Converting, %s waiting", "Converting, %s waiting", nq) % "{:,}".format(nq) if nq else
                        _("Converting")), theme.BLUE
            if nq:
                return _n("%s waiting for a quiet moment", "%s waiting for a quiet moment", nq) % "{:,}".format(nq), None
            failed = [r for r in self.convs if r["kind"] == "failed"]
            if failed:
                return _n("%s conversion failed: retry from here", "%s conversions failed: retry from here",
                          len(failed)) % "{:,}".format(len(failed)), theme.RED
            return _("Nothing waiting"), None
        return _("Art, videos, descriptions from RomM"), None

    def disk(self):
        """disk_space(): (total, free, kept free) of the drive the games are on; while drawing, as last known."""
        app = self.app
        return app.look(("disk", app.cfg["keep_free_gb"]), lambda: disk_space(app.cfg))

    def glance(self, key):
        """A section's short count, and its colour when it needs you."""
        if key in ("games", "elsewhere"):
            games = getattr(self, key)
            return ("" if games is None else games_count(len(games))), None
        if key == "space":
            total, free, keep = self.disk()
            return (_("%s free") % human_size(free) if total else ""), (theme.AMBER if total and free < keep else None)
        if key == "compress":
            ok = [c for c in (self.compress or []) if c["enabled"]]
            return (games_count(len(ok)) if ok else ""), None
        if key == "bios":
            offer = sum(len(r["offers"]) for r in (self.bios or []) if r.get("here"))
            return (_("Fetch %s") % "{:,}".format(offer), theme.ACCENT_HI) if offer else ("", None)
        if key == "check":
            dmg, unread, dif = check_counts((self.audit or {}).get("findings", []))
            if dmg:
                return _n("%s damaged", "%s damaged", dmg) % "{:,}".format(dmg), theme.RED
            if unread:
                return _n("%s can't be read", "%s can't be read", unread) % "{:,}".format(unread), theme.RED
            if dif:
                return _n("%s differ", "%s differ", dif) % "{:,}".format(dif), theme.AMBER
            return "", None
        if key == "conv":
            run = next((r for r in self.convs if r["kind"] == "running"), None)
            if run:
                return "%d%%" % (conversion_status(run)[1] * 100), theme.BLUE
            failed = sum(1 for r in self.convs if r["kind"] == "failed")
            return (_n("%s failed", "%s failed", failed) % "{:,}".format(failed), theme.RED) if failed else ("", None)
        return "", None

    def summary(self):
        """The hero's state line: (mark, words): what needs you first (what the last check found,
        BIOS files RomM has, a conversion that failed, the drive under its kept-free room), else
        what's running, else all's well. mark: "needs", "busy" or "here"."""
        a = self.audit or {}
        if a.get("findings"):
            n = len(a["findings"])
            head = _n("%s game needs you", "%s games need you", n) % "{:,}".format(n)
            # what to do about it: the Checks tab says what each one is and what A does
            return "needs", _("%(head)s: %(what)s. Checks says what to do.") % {"head": head,
                                                                               "what": self.verdict("check")[0]}
        for key in ("bios", "conv", "space"):
            line, col = self.verdict(key)
            if col in (theme.ACCENT_HI, theme.RED, theme.AMBER) and (key != "space" or self.disk()[0]):
                return "needs", line
        if any(r["kind"] == "running" for r in self.convs):
            return "busy", _("Compressing in the background")
        return "here", _("Everything here looks fine")

    def counts_for(self, key):
        """A tab's count, where it helps: games here, games to compress, BIOS systems missing files,
        findings, conversions running or waiting."""
        n = 0
        if key in ("games", "elsewhere"):
            n = len(getattr(self, key) or [])
        elif key == "compress":
            n = sum(1 for c in self.compress or [] if c["enabled"])
        elif key == "check":
            n = len((self.audit or {}).get("findings") or [])
        elif key == "conv":
            n = sum(1 for r in self.convs if r["kind"] in ("running", "queued"))
        elif key == "bios":
            n = sum(1 for r in self.bios or [] if r.get("here") and r["missing"])
        return "{:,}".format(n) if n else ""

    def tab_note(self, key):
        """The small note at the tab row's right about the tab shown."""
        if key in ("games", "elsewhere"):
            return _("Biggest first") if getattr(self, key) else ""
        if key == "compress":
            return self.verdict("compress")[0] if self.compress else ""
        if key == "bios":
            return _("Files go to %s") % "/userdata/bios"
        if key == "check":
            a = self.audit
            if not a:
                return ""
            k = (a.get("stats") or {}).get("checked", 0)
            return (_n("Full check, %(date)s · %(n)s checked", "Full check, %(date)s · %(n)s checked", k) if a.get("deep")
                    else _n("Quick check, %(date)s · %(n)s checked", "Quick check, %(date)s · %(n)s checked", k)) % {
                "date": day(a.get("time")), "n": "{:,}".format(k)}
        if key == "conv":
            return _("Runs while nothing is playing")
        return ""

    # ---------------------------------------------------------------- drawing

    def draw(self, c):
        if self.app.live or time.time() - self.conv_at > 1.0:
            self.convs, self.conv_at = self.app.convs.now().rows, time.time()
        hero, ty = hero_frame("compact")                # one tab row y for every compact hero
        self.draw_hero(c, hero)
        tabs = [(k, _v(lab), self.counts_for(k)) for k, lab in self.TABS]
        tab_row(c, self.f, ty, tabs, self.tab, self.tab_note(self.tab), app=self.app, on_tap=self.tap_tab)
        getattr(self, "draw_" + self.tab)(c, list_top(ty))

    def draw_hero(self, c, hero):
        f = self.f
        total, free, keep = self.disk()
        if not total:
            return hero_words(c, f, hero, _("Can't read the drive"), "roms/", size="compact",
                              body=_("The games folder's drive didn't answer. Check that it's plugged in, then come "
                                     "back here."), state=("failed", _("Space unknown"), None))
        if free < keep:
            body = _("Downloads wait until there's room: %s is kept free.") % human_size(keep)
        else:
            body = _("Downloads wait rather than fill it: %s stays free.") % human_size(keep)
        kind, words = self.summary()
        mark = {"needs": "failed", "busy": "busy", "here": "here"}[kind]
        y = hero_words(c, f, hero, _("%s free") % human_size(free), _("of %s on this box") % human_size(total),
                       body=body, size="compact", state=(mark, words, None))
        bar = DRIVE.move(0, hero.top + 26)
        if self.storage is None:
            meter(c, bar, [((total - free) / total, theme.SYSTEM_COL)], track=theme.BG2, least=3,
                  reserve=min(keep, total) / total)
            r = text(c, f.small, _("Measuring every system…"), (bar.left, bar.bottom + 16), theme.DIM)
            return max(y, r.bottom)
        parts = space_parts(self.storage, total, free)
        space_bar(c, f, bar, parts, total, free, keep, legend=False)
        return max(y, drive_legend(c, f, pygame.Rect(bar.left, bar.bottom + 14, bar.width,
                                                     hero.bottom - 14 - bar.bottom - 14), parts, free, keep, total))

    def window(self, key, i, n, count):
        """The first row shown of a list of count rows with room for n, row i in view."""
        s = self.scroll.get(key, 0)
        if i is not None:
            s = max(0, min(s, i, count - n), i - n + 1)
        self.scroll[key] = s
        return s

    def track(self, c, x, top, h, s, n, count):
        """Where the window is in a list longer than it: a thin track at x."""
        if count > n:
            th = max(24, h * n // count)
            y = top + (h - th) * s // max(1, count - n)
            rrect(c, theme.LINE, (x, top, 3, h), 1)
            rrect(c, mix(theme.LINE, theme.DIM, 0.55), (x, y, 3, th), 1)     # (as every scrollbar: neutral)

    # -- one column of List-look rows (Games, Compress, BIOS, Checks, Conversions)
    def draw_list(self, c, top, rows, draw_row, empty=None):
        """rows from top, the focused one in view; draw_row(r, kind, it, on). empty: (title, body)
        when there are none; rows None (still loading): "Measuring…"."""
        tab, f = self.tab, self.f
        if rows is None:
            list_message(c, f, M, top + 4, LEFT_W, _("Measuring…"))
            return
        if not rows:
            title, body = empty or ("", "")
            list_message(c, f, M, top + 4, W - 2 * M, title, body)
            return
        n = rows_fit(top)
        i = self.focus_index(rows)
        s = self.window(tab, i, n, len(rows))
        for k in range(s, min(len(rows), s + n)):
            r = row_rect(top, k - s)
            self.app.hit(r, lambda k=k: self.tap_row(tab, k))
            if k != i:
                draw_row(r, rows[k][0], rows[k][1], False)
        if s <= i < s + n:
            draw_row(row_rect(top, i - s), rows[i][0], rows[i][1], True)
        self.track(c, W - M + 8, top, n * row_pitch() - 5, s, n, len(rows))

    def draw_games(self, c, top):
        app = self.app

        def record(g, ask):
            if ask and g["id"] not in app.details:
                app.detail({"id": g["id"]})
            rec = app.details.get(g["id"])       # (a cover asked before its record is in would stay missing)
            return rec and dict(rec, id=g["id"])
        self.draw_game_rows(c, top, "games", record, (_("Nothing downloaded with RomM-o-Cera yet"),
                                                      _("The games it didn't download are in the next tab, Elsewhere.")))

    def draw_elsewhere(self, c, top):
        app = self.app

        def record(g, ask):
            got = app.found.of(g) if ask else app.found.known.get(app.found.key(g))
            return got and (got[0] or {})
        self.draw_game_rows(c, top, "elsewhere", record, (_v(self.LOAD_ERROR_HEAD), _(
            "%s. Go back and open it again to try once more.") % self.elsewhere_error.rstrip(".")) if self.elsewhere_error else (
                _("Nothing from elsewhere here"), _("Every game EmulationStation lists on this box came from RomM-o-Cera.")))

    def draw_game_rows(self, c, top, tab, record, empty):
        """A tab of games. record(g, ask): RomM's record of one, {} when there's none, None while it isn't here
        (ask: it's asked for then)."""
        app = self.app
        rows = self.rows(tab)
        if rows:                                 # the covers of the rows in view: RomM's records, one at a time
            n, i = rows_fit(top), self.focus_index(rows)
            s = self.window(tab, i, n, len(rows))
            for k in [i] + list(range(s, min(len(rows), s + n))):
                if record(rows[k][1], False) is None:
                    record(rows[k][1], True)
                    break

        def row(r, kind, g, on):
            rec = record(g, False)
            lead = cover_lead(app, rec) if rec else quiet_lead
            spot_row(c, self.f, r, on, g["name"], lead=lead, size=human_size(g["size"]),
                     meta=short_platform(app.system_name(g["system"])) if g["system"] else "", slot="box-game")
        self.draw_list(c, top, rows, row, empty)

    def draw_compress(self, c, top):
        app = self.app

        def row(r, kind, it, on):
            name = app.system_name(it["system"])
            if kind == "cant":
                n = len(it.get("skipped") or [])
                spot_row(c, self.f, r, on, name, meta=games_count(n), state=("words", _("can't convert"), theme.AMBER),
                         chevron_on=True, slot="box-compress")
                return
            meta = _n("%(n)s game, %(size)s", "%(n)s games, %(size)s", it["n"]) % {"n": "{:,}".format(it["n"]),
                                                                                  "size": human_size(it["size"])}
            if it["enabled"]:
                st = ("words", _("to %s") % it["label"], theme.TEXT)
            else:
                st = ("words", _("needs a setting") if needs(app, it)[0] == "setting" else _("needs its tool"),
                      theme.DIM)
            spot_row(c, self.f, r, on, name, meta=meta, state=st, chevron_on=True, slot="box-compress")
        self.draw_list(c, top, self.rows("compress"), row,
                       (_("Nothing left to compress"), _("Every disc game here that a converter supports is "
                                                          "compressed already (or queued).")))

    def draw_bios(self, c, top):
        def row(r, kind, it, on):
            pill, col, sub = bios_pill(it)
            if not it.get("here"):
                st = ("words", _("No games here"), theme.DIM)
            elif col == theme.GREEN:
                st = ("mark", "here", pill, theme.DIM)
            elif col == theme.AMBER:
                st = ("words", pill, theme.AMBER)
            else:
                st = ("mark", "absent", pill, theme.TEXT)
            spot_row(c, self.f, r, on, it["name"], sub=sub, state=st, state_w=300, slot="box-bios")
        self.draw_list(c, top, self.rows("bios"), row,
                       (_("No BIOS needed"), _("None of the systems with games on this box needs BIOS files.")))

    def draw_check(self, c, top):
        app, f = self.app, self.f
        rows = self.rows("check")

        def row(r, kind, it, on):
            if kind == "unseen":
                spot_row(c, f, r, on, _("Games ES can't see"),
                         sub=_("Archives a system doesn't take, games in the wrong folder"), chevron_on=True,
                         slot="box-unseen")
            elif kind == "notes":
                spot_row(c, f, r, on, _("Not fully checked"), sub=" · ".join(self.check_notes()), slot="box-notes")
            else:
                name = (it.get("rom") or {}).get("name") or os.path.splitext(os.path.basename(it["path"]))[0]
                problem = it["problem"].split(" · ")[0]
                bad = it["severity"] == "damaged" or it.get("io_error")
                st = ("mark", "needs", problem, theme.RED) if bad else ("words", problem, theme.AMBER)
                spot_row(c, f, r, on, name, meta=short_platform(app.system_name(it["system"])), state=st, state_w=440,
                         meta_w=170, slot="box-finding")
        if rows and rows[0][0] == "checknow":
            r = pygame.Rect(M, top, LEFT_W, door_h())
            self.app.hit(r, lambda: self.tap_row("check", 0))
            door_row(c, f, r, True, _("Check now"), _("A quick check takes a few minutes"), slot="box-check")
            list_message(c, f, COL2, top, W - M - COL2, _("Not checked yet"),
                         _("A quick check looks for missing tracks, damaged zips and cut-short discs, and "
                           "compares sizes with RomM. It takes a few minutes."))
            return
        if self.audit and not self.audit.get("findings"):
            fit_line(c, self.verdict("check")[0], (M, top + 4), theme.TEXT, W - 2 * M, (f.body, f.small),
                     bg=theme.BG, slot="box-check-ok")
            top += int(f.body.get_height() / theme.K + 22)
        self.draw_list(c, top, rows, row)

    def draw_conv(self, c, top):
        def row(r, kind, it, on):
            mode = _v(rommlib.CONVERT_LABELS.get((it.get("task") or {}).get("mode") or it.get("mode"), ""))
            k = it["kind"]
            size = human_size(it["size"]) if it.get("size") else ""
            if k == "running":
                words, frac = conversion_status(it)
                st = ("bar", frac, words, theme.DIM)
            elif k == "queued" and it.get("wait") == "space":
                st = ("words", _("Waiting for space"), theme.AMBER)
            elif k == "queued" and it.get("tool"):
                st = ("words", _("Waiting for %s") % it["tool"], theme.AMBER)
            elif k == "queued":
                st = ("words", "", theme.DIM)
            elif k == "ok":
                st = ("mark", "here", _v(RESULT_LABELS["ok"]), theme.DIM)
                sizes = it.get("sizes")
                size = human_size(sizes[1]) if sizes else ""
            elif k == "failed":
                why = short_reason(it.get("message") or "")
                st = ("mark", "needs", why[:1].upper() + why[1:] if why else _v(RESULT_LABELS["failed"]), theme.RED)
            else:
                st = ("words", _v(RESULT_LABELS.get(k, k or "")), theme.AMBER)
            spot_row(c, self.f, r, on, ConversionsScreen.title(it), meta=mode, state=st, size=size, state_w=420,
                     slot="box-conv")
        self.draw_list(c, top, self.rows("conv"), row,
                       (_("Nothing to convert"), _("Disc games are compressed in the background after they "
                                                   "download, while nothing is playing.")))

    # -- two columns: Space, Game info
    def column_label(self, c, x, y, s):
        return section_label(c, self.f, x, y, W - M if x >= COL2 else COL2 - 32, s)

    def draw_space(self, c, top):
        app, f = self.app, self.f
        rows = self.rows("space")
        i = self.focus_index(rows)
        y = self.column_label(c, COL2, top, _("To clean up"))         # the ways to clean up, at the right
        lo = self.leftovers
        size = sum(x["size"] for x in lo) if lo else 0
        if lo is None:
            lo_line = _("Looking…")
        elif not lo:
            lo_line = _("No leftovers to clean up.")
        elif size:
            lo_line = _("%s of leftovers to clean up") % human_size(size)
        else:
            lo_line = _n("%s empty leftover to clean up", "%s empty leftovers to clean up", len(lo)) % "{:,}".format(len(lo))
        for k, (name, line) in enumerate(((_("Clean up leftovers"), lo_line),
                                          (_("Free up space"), _("Every game on the box, least played first")))):
            r = pygame.Rect(COL2, y, W - M - COL2, door_h())
            self.app.hit(r, lambda k=k: self.tap_row("space", k))
            door_row(c, f, r, k == i, name, line, slot="box-space-door")
            y = r.bottom + 8
        y = self.column_label(c, M, top, _("Biggest systems"))         # the systems, at the left
        if self.storage is None:
            text(c, f.body, _("Measuring every system…"), (M, y), theme.DIM)
            return
        systems = [(k, it) for k, (kind, it) in enumerate(rows) if kind == "system"]
        if not systems:
            text(c, f.body, _("No games on this box yet."), (M, y), theme.DIM)
            return
        pitch = T(34)
        n = max(1, int((CONTENT_BOTTOM - y + 4) // pitch))
        sk = next((p for p, (k, _it) in enumerate(systems) if k == i), None)
        s = self.window("space", sk, n, len(systems))
        big = systems[0][1]["total"] or 1
        bh = f.body.get_height() / theme.K
        for p in range(s, min(len(systems), s + n)):
            k, it = systems[p]
            on = k == i
            r = pygame.Rect(M - 10, y + (p - s) * pitch, LEFT_W + 20, pitch - 4)
            card(c, r, on, 8, bg=theme.BG)
            self.app.hit(r, lambda k=k: self.tap_row("space", k))
            name = app.system_name(it["system"])
            if measure(f.small, name) > 188:                      # never cut while a short name says it whole
                name = short_platform(name)
            fit_line(c, name, (M, r.centery - bh / 2), theme.TEXT if on else theme.DIM, 188,
                     (f.body, f.small), bg=theme.PANEL_HI if on else theme.BG, slot=("box-sys", it["system"]))
            meter(c, (M + 200, r.centery - 2, 236, 4), [(it[key] / big, col) for key, col, _lab in theme.SPACE_PARTS],
                  track=theme.LINE, least=3)
            text(c, f.small, human_size(it["total"]), (M + LEFT_W, r.centery), theme.DIM, "midright")
        self.track(c, M + LEFT_W + 18, y, n * pitch - 4, s, n, len(systems))

    def draw_info(self, c, top):
        app, f = self.app, self.f
        rows = self.rows("info")
        i = self.focus_index(rows)
        step = leading(f.body, 28)               # what it does, and the way to do every system, at the left
        lines = whole_sentences(f.body, _("Descriptions, screenshots, box art, logos, videos and manuals from RomM, "
                                          "matched by file name. Only what's empty is filled: your own scrapes and "
                                          "edits are never replaced."), LEFT_W, 4)
        for k, ln in enumerate(lines):
            text(c, f.body, ln, (M, top + k * step), theme.DIM)
        y = top + (step * (len(lines) - 1) + f.body.get_height() / theme.K + 18 if lines else 0)
        r = pygame.Rect(M, y, LEFT_W, door_h())
        self.app.hit(r, lambda: self.tap_row("info", 0))
        door_row(c, f, r, i == 0, _("Fill in game info"), _("Every system RomM has, in one go"), slot="box-info-door")
        y = self.column_label(c, COL2, top, _("Systems RomM can fill in"))     # the systems, at the right
        if self.counts is None:
            text(c, f.body, _("Looking…"), (COL2, y), theme.DIM)
            return
        systems = [(k, it) for k, (kind, it) in enumerate(rows) if kind == "infosys"]
        if not systems:                         # (games here, but on systems RomM hasn't: not "no games")
            text(c, f.body, _("None of the systems with games here is in RomM.") if self.counts
                 else _("No games on this box yet."), (COL2, y), theme.DIM, maxw=W - M - COL2)
            return
        pitch = row_pitch()
        n = max(1, int((CONTENT_BOTTOM - y + 5) // pitch))
        sk = next((p for p, (k, _it) in enumerate(systems) if k == i), None)
        s = self.window("info", sk, n, len(systems))
        for p in range(s, min(len(systems), s + n)):
            k, (sysn, cnt) = systems[p]
            r = row_rect(y, p - s, COL2)
            self.app.hit(r, lambda k=k: self.tap_row("info", k))
            spot_row(c, f, r, k == i, app.system_name(sysn), size=games_count(cnt), slot="box-info")
        self.track(c, W - M + 8, y, n * pitch - 5, s, n, len(systems))


def drive_legend(c, f, rect, parts, free, keep, total):
    """The drive bar's key in two columns (rows T(26) apart, as many as rect holds): a swatch, the
    label in small DIM (every label in tiny when one would not fit; sliding, when still long), the size small TEXT at the right. The columns share
    the width as their words need it. Returns the bottom of the last row."""
    items = [(_v(lab), n, col) for _key, col, lab, n in parts if n] + \
        [(_("Free for downloads"), max(0, free - keep), None), (_("Kept free"), min(keep, total), "hatch")]
    pitch = T(26)
    rows = max(1, int(rect.height // pitch))
    items = items[:2 * rows]
    room = rect.width - 24
    for lf in (f.small, f.tiny):        # every label a size down when one doesn't fit (a long language, larger text)
        need = [max([22 + measure(lf, lab) + 12 + measure(f.small, human_size(n))
                     for k, (lab, n, _c) in enumerate(items) if k % 2 == side] or [1]) for side in (0, 1)]
        if sum(need) <= room:
            break
    w0 = int(min(max(room * need[0] / sum(need), room - need[1]), need[0])) if sum(need) > room else \
        (room // 2 if max(need) <= room // 2 else need[0])
    colws = (w0, room - w0)
    sh = f.small.get_height() / theme.K
    for i, (lab, n, col) in enumerate(items):
        x, y = rect.left + (i % 2) * (colws[0] + 24), rect.top + (i // 2) * pitch
        colw = colws[i % 2]
        sw = pygame.Rect(x, y + (sh - 12) / 2, 12, 12)
        if col == "hatch":
            rrect(c, theme.BG2, sw, 3)
            hatch(c, sw, theme.DIM, 5)
        elif col is None:
            rrect(c, theme.BG2, sw, 3)
            rrect(c, theme.LINE, sw, 3, 1)
        else:
            rrect(c, col, sw, 3)
        size = human_size(n)
        sr = text(c, f.small, size, (x + colw, y), theme.TEXT, "topright")
        fit_line(c, lab, (x + 22, y + (sh - lf.get_height() / theme.K) / 2), theme.DIM, sr.left - 12 - (x + 22), (lf,),
                 bg=theme.BG, slot=("drive-legend", i))
    return rect.top + ((len(items) + 1) // 2 - 1) * pitch + sh


def quiet_lead(c, r):
    """A row's cover while RomM's record of the game is still on its way: a quiet box."""
    rrect(c, theme.BG2, (r.left + 6, r.top + 4, 24, r.height - 8), 3)

