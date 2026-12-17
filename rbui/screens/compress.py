"""Compress games already here: by system, one system, what can't be converted."""
import os

import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.theme import H, T, W
from rbui.draw import scroll_text, text
from rbui.screens.base import letter_of, ListScreen
from rbui.modals import Confirm
from rbui.widgets.layout import (Panel, ROWS_TOP, bubble_at, hint_actions, list_head, list_row, need_width,
                                 split)


# what each converter does to the files, for Compress's panel (by its label; _v() where shown)
CONVERTER_NOTE = {
    "CHD": N_("Each disc image becomes a CHD: the same game byte for byte, read directly by the emulator. "
              "The original goes only after the CHD checks out."),
    "RVZ": N_("Each disc becomes an RVZ, Dolphin's own format: lossless, with the disc's padding dropped. "
              "The original goes only after the RVZ checks out."),
    "squashfs": N_("Each Xbox image becomes a compressed squashfs the emulator reads as it is. "
                   "The original goes only after it checks out."),
    "ZCCI": N_("Each 3DS game becomes a .zcci, compressed and read directly by Azahar. "
               "The original goes only after it checks out."),
    "ZAR": N_("Each Xbox 360 disc becomes a .zar archive the emulator reads directly. "
              "The original goes only after it checks out."),
    "WUA": N_("Each Wii U disc's game is decrypted into a .wua, which Cemu opens directly. "
              "The original goes only after it checks out."),
    "WUX": N_("Each Wii U disc becomes a .wux: the same disc, compressed, no keys needed. "
              "The original goes only after it checks out."),
    "block .nsz/.xcz": N_("Each solid Switch .nsz or .xcz is rewritten block-compressed, which Eden can start. "
                     "It replaces the original only after every part checks out."),
    "PS3 folder": N_("Each disc image becomes a .ps3 game folder that EmulationStation lists right away. "
                     "It's the game unpacked, so about the same size."),
    "PS4 folder": N_("Each package (.pkg) is unpacked into a game folder that EmulationStation lists right away, with its "
                     "update and DLC in it. The packages go only after every file checks out."),
}


def converter_note(label, shown):
    """What the converter with this label does (shown: the labels, English, for one with no note)."""
    note = CONVERTER_NOTE.get(label)
    return _v(note) if note else _("Converted to %s in the background.") % labels_text(shown)


def labels_text(labels):
    """Converters' labels (English: they're keys) as shown: translated, "/" between them."""
    return "/".join(_v(x) for x in labels)


def games_size(n, size):
    """'12 games, 3.4 GB'."""
    return _n("%(n)s game, %(size)s", "%(n)s games, %(size)s", n) % {"n": "{:,}".format(n), "size": human_size(size)}


def conversion_ratios():
    """{mode: output / source} over the conversions this box has finished."""
    return rommlib.conversion_ratios(rommlib.conversions_state()["results"])


def panel_estimate(p, cands, ratios):
    """Now and after, as two bars: after from this box's own conversions, else "about"."""
    now = sum(c["size"] for c in cands)
    after, measured = rommlib.estimate_after(cands, ratios)
    p.pair(_("Now"), human_size(now))
    p.bar(1.0, theme.FAINT)
    p.space(4)
    saved = now - after
    p.pair(_("After") if measured else _("After, about"),
           _("%(size)s, saves %(saved)s") % {"size": human_size(after), "saved": human_size(saved)} if saved > 0 else human_size(after),
           theme.GREEN if saved > 0 else theme.DIM)
    p.bar(after / now if now else 0)
    p.space(6)


def compress_scan(skipped=None):
    """Games here that could still be compressed (see rb_chd_plan.candidates);
    skipped gets (system, file, reason) for the ones that can't be."""
    import rb_chd_plan
    return rb_chd_plan.candidates(skipped=skipped)


def game_size(f):
    """A skipped image's size on disk: a .cue/.gdi with the tracks it names."""
    files = [f]
    if f.lower().endswith((".cue", ".gdi")):
        files += [p for p in rommlib.sheet_sources(f) if p != f]
    total = 0
    for p in files:
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total


def skipped_sizes(skipped):
    """{file: game_size} for the planner's skipped list (read off the UI thread)."""
    return {f: game_size(f) for _s, f, _w in skipped}


def cant_convert_rows(skipped, sizes=None):
    """[{"system", "n", "size", "skipped": [(file, reason)], "sizes", "cant": True}] in the planner's
    order: images a converter applies to but that can't be converted (an encrypted dump, a bad
    .cso…). sizes: skipped_sizes, from the background scan (else each is read here)."""
    sizes = sizes if sizes is not None else skipped_sizes(skipped)
    by = {}
    for system, f, why in skipped:
        r = by.setdefault(system, {"system": system, "n": 0, "size": 0, "skipped": [], "sizes": {}, "cant": True,
                                   "enabled": False})
        r["n"] += 1
        r["size"] += sizes.get(f, 0)
        r["sizes"][f] = sizes.get(f, 0)
        r["skipped"].append((f, why))
    return list(by.values())


def cant_convert_advice(system, why):
    """What to do about one image Compress can't convert, by the planner's reason."""
    w = why.lower()
    for start, fix in (
            ("a track is missing", N_("Put the missing track back beside its sheet, or download the game again "
                                      "(Check games finds it).")),
            ("it's still being written", N_("Wait until it's copied or unpacked, then open Compress again.")),
            ("can't read it", N_("Check the drive and the file's permissions, then open Compress again.")),
            ("another game here would also become", N_("Rename one of the two games (or its folder) so they get "
                                                       "different names.")),
            ("two of its discs would both become", N_("Rename the disc files (or their folders) so each disc gets "
                                                      "a name of its own.")),
            ("can't decrypt it", N_("Nothing to do: it's offered in the other format. Add the disc's key to get "
                                    "the decrypted one instead."))):
        if w.startswith(start):
            return _v(fix)
    if w.startswith(("a file named", "a folder named")) or "and its originals are both here" in w:     # (an older planner's)
        return _("If it's another copy of this game, keep the one that plays and delete the other (the "
                 "compressed file or the original files). If it's a different disc or game, rename one "
                 "of them so they get different names.")
    if system == "3ds":
        return _("Replace it with a decrypted dump and it shows up in Compress.")
    if system == "ps3":
        return _("Add the disc's key to bios/ps3keys and it shows up in Compress.")
    if system == "ps4":
        return _("Replace it with an unlocked package of the game itself and it shows up in Compress.")
    return _("Replace it with a good copy and it shows up in Compress.")


def needs(app, c):
    """What a candidate (or a system's row) waits for: ("setting", its name) for its switch, or,
    with the switch on, the tool it needs: ("downloading", tool) or ("install", tool, where in Settings)."""
    conv = rommlib.CONVERTER.get(c.get("mode"))
    spec = conv.tool if conv else None
    if spec and rommlib.config_value(app.cfg, conv.setting) and spec.supported():
        if getattr(app, spec.setting + "_busy", False):
            return ("downloading", spec.slug)
        if not spec.installed():
            return ("install", spec.slug, conv.setting_name)
    return ("setting", c["setting"])


def needs_text(app, c, say="text"):
    """needs() in words, starting lower case ("wiiu-tools is downloading…", "wiiu-tools isn't
    installed yet: Settings › Wii U to .wux", "turn on CHD in Settings"); say "toast" for it on
    its own, "first" after "First …", "first_then" for a system's panel."""
    k = needs(app, c)
    k = k[:-1] + (_v(k[-1]),) if k[0] != "downloading" else k      # (a Setting's name: English, as set)
    if k[0] == "downloading":
        return {"first": _("First %s is downloading…") % k[1],                         # i18n: %s is a tool's name
                "first_then": _("First %s is downloading… Then these compress like the others.") % k[1]   # i18n: %s is a tool's name
                }.get(say) or _("%s is downloading…") % k[1]
    if k[0] == "install":
        v = {"tool": k[1], "setting": k[2]}
        return {"first": _("First %(tool)s isn't installed yet: Settings › %(setting)s.") % v,
                "first_then": _("First %(tool)s isn't installed yet: Settings › %(setting)s. Then these compress like the others.")
                % v}.get(say) or _("%(tool)s isn't installed yet: Settings › %(setting)s") % v
    return {"toast": _("Turn on %s in Settings first") % k[1],
            "first": _("First turn on %s in Settings.") % k[1],
            "first_then": _("First turn on %s in Settings. Then these compress like the others.") % k[1]
            }.get(say) or _("turn on %s in Settings") % k[1]


def needs_toast(app, c):
    return needs_text(app, c, "toast")


def compress_by_system(cands):
    """[{"system", "n", "size", "label", "enabled", "setting", "mode"}], biggest first
    (setting and mode: of a candidate that needs its switch, if any). label: the converters'
    labels as shown; "labels": them in English."""
    by = {}
    for c in cands:
        r = by.setdefault(c["system"], {"system": c["system"], "n": 0, "size": 0, "labels": [],
                                        "enabled": c["enabled"], "setting": c["setting"], "mode": c["mode"]})
        r["n"] += 1
        r["size"] += c["size"]
        if c["label"] not in r["labels"]:
            r["labels"].append(c["label"])
        if r["enabled"] and not c["enabled"]:
            r["setting"], r["mode"] = c["setting"], c["mode"]
        r["enabled"] = r["enabled"] and c["enabled"]
    for r in by.values():
        r["label"] = labels_text(r["labels"])
    return sorted(by.values(), key=lambda r: -r["size"])


def compress_confirm(app, title, cands, done):
    """Ask before queueing a whole system: it can run for hours."""
    size = sum(c["size"] for c in cands)
    n = len(cands)
    app.modal = Confirm(app, title,
                        _n("%(n)s game, %(size)s to work through: this can take hours. It runs in the background, pauses "
                           "while you play, and each original goes only after its copy checks out.",
                           "%(n)s games, %(size)s to work through: this can take hours. It runs in the background, pauses "
                           "while you play, and each original goes only after its copy checks out.", n)
                        % {"n": "{:,}".format(n), "size": human_size(size)},
                        _("Compress %s") % "{:,}".format(n), lambda: compress_queue(app, cands, done))


def compress_queue(app, cands, done=None):
    import rb_chd_plan

    def run():
        return rb_chd_plan.queue(cands)

    def ok(n):
        prep = sum(1 for c in cands if c.get("prep") and c["enabled"])
        if n > prep:
            app.spawn_helper("rb_chd.py")
            k = n - prep
            app.toast_as("queued", _n("Queued %s game: it compresses in the background (On this box, Conversions)",
                         "Queued %s games: they compress in the background (On this box, Conversions)", k)
                      % "{:,}".format(k) + ("; " + _n("made %d Xbox game bootable", "made %d Xbox games bootable", prep) % prep     # i18n: follows "Queued 3 games: they compress in the background; "
                                            if prep else ""), theme.GREEN)
        else:
            app.toast(_n("Made %s Xbox game bootable", "Made %s Xbox games bootable", n) % "{:,}".format(n), theme.GREEN)
        if done:
            done()
    app.bg(run, ok)



def cand_title(c):
    """A compress candidate's name: its own, else its folder's ("Lorem 1.1 (USA)": a folder's
    dots aren't an extension), else its file's without the extension."""
    base = os.path.basename(c["root"].rstrip("/"))
    if c.get("name"):
        return c["name"]
    return base if c["root"] not in (c.get("files") or ()) else os.path.splitext(base)[0]

class CompressScreen(ListScreen):
    """Compress games already here: every system with disc images a converter
    still applies to, biggest first. A: that system's games; X: all of them."""
    ROWS, ROW_H = 9, 58

    def __init__(self, app):
        super().__init__(app)
        self.cands, self.rows = None, []
        self.sel = self.scroll = 0

    def enter(self):
        self.load_error = None
        failed = self.load_failed("cands")

        def scan():
            skipped = []
            cands = compress_scan(skipped)
            return cands, skipped, conversion_ratios(), skipped_sizes(skipped)
        self.app.bg(scan, lambda r: self._loaded(*r), lambda e: (setattr(self, "rows", []), failed(e)))

    ratios = {}

    def _loaded(self, cands, skipped=(), ratios=None, sizes=None):
        self.cands = cands
        self.ratios = ratios or {}
        # those it can't: last, never queued
        self.rows = compress_by_system(cands) + cant_convert_rows(skipped, sizes)
        self.clamp()

    def listed(self):
        return self.rows                 # set with cands, which every caller checks first

    def crumbs(self):
        return self.trail(_("Compress"))

    def hints(self):
        if not self.rows:
            return [("B", _("Back"))]
        r = self.rows[self.sel]
        if r.get("cant"):
            return self.list_hints(("A", _("Why")))
        every = _("Compress all: %s") % self.app.system_name(r["system"])      # i18n: %s is a system's name ("PlayStation")
        return self.list_hints(("A", _("Games")), *[("X", every)]
                               if r["enabled"] else [])

    def action(self, a):
        if not self.rows:
            return super().action(a)
        if self.nav(a):
            return
        r = self.rows[self.sel]
        if r.get("cant") and a in ("ok", "x"):
            if a == "ok":
                self.app.push(CantConvertScreen(self.app, r["system"], r["skipped"], r.get("sizes")))
            else:
                self.app.toast(_("These can't be converted: {A} shows why"), theme.AMBER)
        elif a == "ok":
            self.app.push(CompressSystemScreen(self.app, r["system"]))
        elif a == "x":
            if not r["enabled"]:
                self.app.toast(needs_toast(self.app, r), theme.AMBER)
            else:
                # i18n: %s is a system's name ("PlayStation")
                compress_confirm(self.app, _("%s: compress every game here?") % self.app.system_name(r["system"]),
                                 [c for c in self.cands if c["system"] == r["system"]], self.enter)
        else:
            super().action(a)

    def status(self, r):
        """A row's status: what it becomes, or what it waits for."""
        if r.get("cant"):
            return _("can't convert"), theme.AMBER
        if r["enabled"]:
            return _("to %s") % r["label"], theme.ACCENT_HI    # i18n: a conversion's target: %s is a file format ("to CHD")
        return (_("needs a setting") if needs(self.app, r)[0] == "setting" else _("needs its tool")), theme.FAINT

    def draw(self, c):
        if self.cands is None:
            text(c, self.f.h2, _("Looking through every system…"), (W // 2, H // 2), theme.DIM, "center")
            return
        if self.draw_load_error(c):
            return
        if not self.rows:
            text(c, self.f.h3, _("Nothing left to compress."), (56, 86), theme.GREEN)
            scroll_text(c, self.f.body, _("Everything a converter supports is compressed or queued. Formats with a "
                                          "Settings switch show up once it's on."), (56, 122, W - 112, 3 * 26),
                        theme.DIM, bg=theme.BG, line_h=26, slot="compress-empty")
            return
        subs = [games_size(r["n"], r["size"]) for r in self.rows]
        lst, pan = split(need_width(self.f, [(self.app.system_name(r["system"]), sub, self.status(r)[0]) for r, sub in zip(self.rows, subs)]))
        ok = [r for r in self.rows if r["enabled"]]
        if ok:
            k = sum(r["n"] for r in ok)
            list_head(c, self.f, lst, _n("%s game could be smaller", "%s games could be smaller", k) % "{:,}".format(k),
                      _("%s to work through") % human_size(sum(r["size"] for r in ok)))
        else:
            list_head(c, self.f, lst, _("Nothing left to compress"), color=theme.GREEN)
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width):
            row = self.rows[i]
            st, col = self.status(row)
            list_row(c, self.f, r, on, self.app.system_name(row["system"]), subs[i], st, col,
                     label_color=None if row["enabled"] or row.get("cant") else theme.FAINT, slot="compress")
        self.draw_panel(c, pan, self.rows[self.sel])

    def draw_panel(self, c, pan, row):
        p = Panel(c, self.f, pan, app=self.app, key=self.sel, slot="compress-panel")
        p.actions(hint_actions(self))
        p.title(self.app.system_name(row["system"]), games_size(row["n"], row["size"]))
        if row.get("cant"):
            p.prose(_("A converter takes these, but they can't be converted as they are, so they're left alone."),
                    lines=3)
            for f, why in row["skipped"][:4]:
                p.prose(why[:1].upper() + why[1:], label=os.path.basename(f), lines=2)
            return
        games = [cd for cd in self.cands if cd["system"] == row["system"]]
        if not row["enabled"]:
            p.prose(needs_text(self.app, row, "first_then"), lines=4)
        panel_estimate(p, games, self.ratios)
        p.prose(converter_note(row["labels"][0], row["labels"]), lines=4)
        p.rule()
        if p.room() >= T(48):
            text(c, self.f.small, _("Biggest"), (p.x, p.y), theme.FAINT)
            p.space(24)
        games.sort(key=lambda cd: -cd["size"])
        shown = 0
        for cd in games:
            if p.room() < T(24 if shown == len(games) - 1 else 48):      # room for "and N more" under it
                break
            p.pair(cand_title(cd), human_size(cd["size"]),
                   theme.FAINT, theme.DIM)
            shown += 1
        if shown < len(games):
            k = len(games) - shown
            text(c, self.f.small, _n("and %s more", "and %s more", k) % "{:,}".format(k), (p.x, p.y), theme.FAINT)


class CantConvertScreen(ListScreen):
    """One system's images a converter applies to but can't convert (an
    encrypted 3DS dump, a PS3 disc without its key, a damaged .cso…), each
    with the reason. Nothing to do here: they're left as they are."""
    ROWS, ROW_H = 9, 58

    def __init__(self, app, system, skipped, sizes=None):
        super().__init__(app)
        self.system, self.items = system, list(skipped)
        self.sel = self.scroll = 0
        self.sizes = dict(sizes or {})       # from the scan; any other is read when its row shows
        self.rows = [(os.path.basename(f), why[:1].upper() + why[1:]) for f, why in self.items]

    def crumbs(self):
        return self.trail(_("%s: can't convert") % self.app.system_name(self.system))

    def hints(self):
        return [("L", _("Page up")), ("R", _("Page down")), ("B", _("Back"))] if len(self.items) > self.ROWS \
            else [("B", _("Back"))]

    def action(self, a):
        if not self.nav(a):
            super().action(a)

    def size(self, i):
        f = self.items[i][0]
        if f not in self.sizes:
            self.sizes[f] = game_size(f)
        return human_size(self.sizes[f])

    def draw(self, c):
        rows = self.rows
        lst, pan = split(need_width(self.f, [(n, w, human_size(self.sizes[f]) if f in self.sizes else "1023.9 MB")
                                             for (n, w), (f, _w) in zip(rows[:200], self.items)]))
        n = len(self.items)
        list_head(c, self.f, lst, _n("%s game can't be converted", "%s games can't be converted", n) % "{:,}".format(n))
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width):
            name, why = rows[i]
            list_row(c, self.f, r, on, name, why, self.size(i), sub_color=theme.AMBER, slot="cant")
        if not rows:
            return
        name, why = rows[self.sel]
        p = Panel(c, self.f, pan, key=self.sel, slot="cant-panel")
        p.title(name, self.size(self.sel))
        p.prose(why + ".", label=_("Why"), color=theme.AMBER, lines=4)
        p.prose(_("It's left as it is.") + " " + cant_convert_advice(self.system, self.items[self.sel][1]),
                label=_("What to do"), lines=4)
        p.fact(_("Where"), "roms/%s/%s" % (self.system, os.path.relpath(self.items[self.sel][0], os.path.join(
            rommlib.ROMS_ROOT, self.system))))


class CompressSystemScreen(ListScreen):
    """One system's games that could still be compressed: A queues one; the
    X Actions menu queues them all, or the picked ones (asks first: it can take hours)."""
    ROWS, ROW_H = 9, 58
    PICKS, PICK_WHAT, JUMP = True, "games", N_("A–Z")

    def __init__(self, app, system):
        super().__init__(app)
        self.system = system
        self.cands = None
        self.sel = self.scroll = 0

    def enter(self):
        import rb_chd_plan
        self.load_error = None
        self.app.bg(lambda: (rb_chd_plan.candidates([self.system]), conversion_ratios()), lambda r: self._loaded(*r),
                    self.load_failed("cands"))

    ratios = {}

    def _loaded(self, cands, ratios=None):
        self.cands = cands
        self.ratios = ratios or {}
        self.clamp()

    def listed(self):
        return self.cands or []

    def crumbs(self):
        return self.trail(self.app.system_name(self.system))

    def title_of(self, c):
        return cand_title(c)

    def pick_key(self, c):
        return c["root"]

    def jump_label(self, c):
        return letter_of(self.title_of(c))

    def hints(self):
        if not self.cands:
            return [("B", _("Back"))]
        if not self.cands[0]["enabled"]:
            return self.list_hints()
        return self.list_hints(("A", _("Compress this one")), ("X", pads.ACTIONS))

    def list_actions(self):
        n = len(self.cands)
        return [(_n("Compress all %s", "Compress all %s", n) % "{:,}".format(n),
                 _("%s · asks first: it can take hours") % human_size(sum(x["size"] for x in self.cands)),
                 lambda: compress_confirm(
                     self.app, _n("%(system)s: compress the %(n)s game here?", "%(system)s: compress all %(n)s games here?", n)
                     % {"n": "{:,}".format(n), "system": self.app.system_name(self.system)}, list(self.cands), self.enter))]

    def pick_entries(self, cands):
        def done():
            self.picks.clear()
            self.picking = False
            self.enter()
        n = len(cands)
        return [(_n("Compress %s picked", "Compress %s picked", n) % "{:,}".format(n),
                 human_size(sum(x["size"] for x in cands)),
                 lambda: compress_confirm(self.app, _n("Compress %s picked game?", "Compress %s picked games?", n)
                                          % "{:,}".format(n), cands, done))]

    def action(self, a):
        if not self.cands:
            return super().action(a)
        if self.nav(a):
            return
        cand = self.cands[self.sel]
        if a in ("ok", "x") and not cand["enabled"]:
            self.app.toast(needs_toast(self.app, cand), theme.AMBER)
        elif self.pick_action(a):
            return
        elif a == "ok":
            compress_queue(self.app, [cand], self.enter)
        else:
            super().action(a)

    def draw(self, c):
        if self.cands is None:
            text(c, self.f.h2, _("Looking…"), (W // 2, H // 2), theme.DIM, "center")
            return
        if self.draw_load_error(c):
            return
        if not self.cands:
            text(c, self.f.h3, _("Nothing left to compress here."), (56, 86), theme.GREEN)
            return
        row = lambda cand: (self.title_of(cand), self.sub(cand), human_size(cand["size"]))   # noqa: E731
        lst, pan = split(need_width(self.f, [row(cand) for cand in self.cands[:200]], mark=self.showing_picks()))
        self.BUBBLE_AT = bubble_at(lst)
        n = len(self.cands)
        list_head(c, self.f, lst, _n("%(n)s game to %(format)s", "%(n)s games to %(format)s", n) % {"n": "{:,}".format(n), "format": _v(self.cands[0]["label"])},
                  human_size(sum(x["size"] for x in self.cands)))
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width):
            cand = self.cands[i]
            title, sub, size = row(cand)
            list_row(c, self.f, r, on, title, sub, size, mark=lambda ctr, cand=cand: self.draw_pick(c, cand, ctr),
                     slot="compress-system")
        cand = self.cands[self.sel]
        p = Panel(c, self.f, pan, app=self.app, key=self.sel, slot="compress-system-panel")
        p.actions(hint_actions(self))
        p.title(self.title_of(cand), self.sub(cand))
        if not cand["enabled"]:
            p.prose(needs_text(self.app, cand, "first"), lines=3)
        panel_estimate(p, [cand], self.ratios)
        if cand["cut"]:
            p.prose(_("Made bootable first: the image is cut to its game partition (%s less).")
                    % human_size(cand["cut"]), lines=3)
        p.prose(converter_note(cand["label"], [cand["label"]]), lines=4)
        p.fact(_("Where"), os.path.relpath(cand["root"], os.path.dirname(rommlib.ROMS_ROOT)))

    def sub(self, cand):
        """Its format, discs, and where it is when the name doesn't say."""
        discs = len(cand["files"])
        ext = os.path.splitext(cand["files"][0])[1].lower().lstrip(".")
        sub = {"cue": "CUE/BIN", "gdi": "GDI"}.get(ext, ext.upper())
        if discs > 1:
            sub = _n("%(n)d disc, %(format)s", "%(n)d discs, %(format)s", discs) % {"n": discs, "format": sub}
        where = os.path.relpath(cand["root"], os.path.join(rommlib.ROMS_ROOT, self.system))
        if os.path.splitext(where)[0] != self.title_of(cand):          # only when it says something new
            sub += " · " + where
        return sub
