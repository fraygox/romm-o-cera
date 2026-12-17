"""BIOS files."""
import os

import rommlib
from rommlib import tr as _, trn as _n, trv as _v, N_
from rbui import theme
from rbui.draw import measure, text
from rbui.screens.base import ListScreen
from rbui.screens.box_data import bios_pill, bios_rows, focus_wanted
from rbui.modals import Confirm
from rbui.widgets.layout import hint_actions, need_width
from rbui.widgets.toolpage import CONTENT, message, row as list_row, ROW_GAP, ROWS_TOP, Side, split
from rbui.widgets.hero import day


class BiosScreen(ListScreen):
    """BIOS status per system: complete, missing but in RomM (A gets it,
    X gets everything RomM has), or missing everywhere — plus what RomM
    Browser has fetched before."""
    ROWS, ROW_H = 9, 56
    JUMP = N_("A–Z")

    def __init__(self, app):
        super().__init__(app)
        self.items = None
        self.sel = self.scroll = 0
        self.busy = False
        self.load()

    def load(self):
        app = self.app

        def loaded(rows):
            self.items = rows
            self.clamp(scroll=True)
            focus_wanted(self)
        self.load_error = None
        app.bg(lambda: bios_rows(app), loaded, self.load_failed("items"))

    def crumbs(self):
        return self.trail(_("BIOS files"))

    def hints(self):
        h = [("A", _("Get from RomM"))] if self.items and self.items[self.sel]["offers"] else []
        if self.items and any(r["offers"] for r in self.items):
            h.append(("X", _("Get all from RomM")))
        return self.list_hints(*h)

    def fetch(self, rows):
        app = self.app
        if self.busy:
            return
        ps4 = next((r["ps4"]["offer"] for r in rows if r.get("ps4")), None)
        offers = [(r["system"], o) for r in rows if not r.get("ps4") for o in r["offers"]]
        if ps4 and not offers:                   # a big zip of its own: asked about, with its size
            self.app.get_ps4_modules(ps4, self.load)
            return
        self.busy = True

        def run():
            done = []
            for system in dict.fromkeys(sy for sy, _o in offers):
                done += rommlib.fetch_bios(app.api, [o for sy, o in offers if sy == system], system)
            return done

        def ok(written):
            self.busy = False
            app.toast(_n("BIOS installed: %d file", "BIOS installed: %d files", len(written)) % len(written), theme.GREEN)
            self.load()

        def fail(e):
            self.busy = False
            app.toast(str(e), theme.RED)
            self.load()
        app.bg(run, ok, fail)

    def action(self, a):
        if not self.items:
            return super().action(a)
        if self.nav(a):
            return
        if a == "ok":
            r = self.items[self.sel]
            if r["offers"]:
                self.fetch([r])
            elif r["missing"]:
                self.app.toast(_("Not in RomM either: %s") % ", ".join(os.path.basename(m["file"])
                                                                         for m in r["missing"][:4]), theme.AMBER)
        elif a == "x" and any(r["offers"] for r in self.items):
            todo = [r for r in self.items if r["offers"] and not r.get("ps4")]
            if not todo:
                self.fetch([r for r in self.items if r["offers"]])
                return
            k = sum(len(r["offers"]) for r in todo)
            names = ", ".join(r["name"] for r in todo[:4])
            more = len(todo) - 4
            self.app.modal = Confirm(self.app, _n("Get %d BIOS file from RomM?", "Get %d BIOS files from RomM?", k) % k,
                                     _("For %s. Each is checked against Batocera's checksum; a wrong file "
                                       "already there is kept as .bak-romm.") % names +
                                     (" " + _n("and %d more", "and %d more", more) % more if more > 0 else ""),
                                     _("Get %d") % k, lambda: self.fetch(todo))
        else:
            super().action(a)

    def draw(self, c):
        if self.items is None:
            message(c, self.f, _("Checking BIOS files…"), meta=_("Files go to %s") % "/userdata/bios")
            return
        if self.load_error:
            message(c, self.f, _v(self.LOAD_ERROR_HEAD), color=theme.RED, body=_(
                "%s. Go back and open it again to try once more.") % self.load_error.rstrip("."))
            return
        if not self.items:
            message(c, self.f, _("No BIOS needed"), meta=_("Files go to %s") % "/userdata/bios",
                    body=_("None of the systems with games on this box needs BIOS files."))
            return
        ok = sum(1 for r in self.items if not r["missing"])
        can = sum(1 for r in self.items if r["offers"])
        gone = sum(1 for r in self.items if r["missing"] and not r["offers"])
        row = lambda it: (it["name"], (_("No games here yet · %s") % bios_pill(it)[2]  # noqa: E731
                                       if not it.get("here", True) else bios_pill(it)[2]), bios_pill(it)[0])
        lst, pan = split(need_width(self.f, [row(it) for it in self.items[:200]]))
        x = lst.left
        counts = ((_n("%d complete", "%d complete", ok) % ok, theme.GREEN),
                  (_n("%d RomM can fill", "%d RomM can fill", can) % can, theme.TEXT),
                  (_n("%d missing everywhere", "%d missing everywhere", gone) % gone, theme.AMBER))
        font, gap = self.f.h3, 24
        if sum(measure(font, label) + gap for label, _col in counts) - gap > lst.width - 16:
            font, gap = self.f.body, 16             # longer words (another language's): smaller, closer
        for label, col in counts:
            r = text(c, font, label, (x, CONTENT.top + 2 + (font is not self.f.h3) * 2), col,
                     maxw=max(40, lst.right - x))
            x = r.right + gap
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width, gap=ROW_GAP):
            it = self.items[i]
            name, sub, pill = row(it)
            list_row(c, self.f, r, on, name, sub, pill, bios_pill(it)[1], slot="bios")
        it = self.items[self.sel]
        pill, col, sub = bios_pill(it)
        p = Side(c, self.f, pan, app=self.app, key=self.sel, slot="bios-panel")
        ps4 = it.get("ps4")
        p.foot(_("Files go to %s") % (ps4["folder"] if ps4 else "/userdata/bios"))
        p.actions(hint_actions(self))
        p.title(it["name"], pill, col)
        if ps4:
            p.prose(self.app.ps4_progress() or sub, color=theme.ACCENT_HI if self.app.ps4_job else None, lines=2)
            p.lead(_("shadPS4 loads parts of a PS4's own firmware for some games: decrypted modules from your own "
                      "console, as a zip in your RomM's PS4 firmware. None come with the app."), lines=5)
            return
        p.fact(_("Files it needs"), len(it["required"]))
        offered = {os.path.basename(m["file"]) for m, _o in it["offers"]}
        missing = [os.path.basename(m["file"]) for m in it["missing"]]
        if offered:
            p.prose(", ".join(sorted(offered)), label=_("RomM has"), lines=3)
        gone_here = [m for m in missing if m not in offered]
        if gone_here:
            p.prose(", ".join(gone_here), label=_("Not in RomM either"), color=theme.AMBER, lines=3)
        if it["fetched"]:
            p.fact(_("Fetched by RomM-o-Cera"), _("%(n)d, last %(date)s") % {"n": len(it["fetched"]), "date": day(max(
                rec.get("when", "") for rec in it["fetched"].values()))})
        if not it.get("here", True):
            p.prose(_("No games for it on this box yet."), color=theme.FAINT, lines=2)
        if self.busy:
            p.prose(_("Fetching from RomM…"), color=theme.ACCENT_HI, lines=1)
