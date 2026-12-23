"""Dialogs drawn over a screen: action menus, confirmations, info, the download prompt."""
import math
import os
import threading

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v, N_
from rbui import replace, theme
from rbui.theme import H, T, W
from rbui.draw import (button_glyph, card, chevron, fit_line, fitting_font, focus_box, glyph_width, hline, marquee, measure, meter, progress_bar,
                       prose_pitch, rom_title, rrect, scroll_text, text, veil, wrap, wrapped)
from rbui.widgets.hero import already_queued
from rbui.widgets.rows import ROW_PAD, row_height, spot_row
from rbui.widgets.spotlight import tab_row, tab_row_height


# ------------------------------------------------------------------ modals

HINTS_TOP = 674                                   # the button bar's rule


class ActionMenu:
    """Modal menu. entries: list of rows, None = divider. A row is
    (label, sub, fn or None=disabled[, value[, kind]]):
      kind "action" (default): A runs fn and closes the menu;
      kind "switch": value True/False drawn as a switch, A/◀▶ flip it in place;
      kind "choice": value drawn as ‹ value ›, A/▶ next, ◀ previous, in place;
      kind "pick": a choice with a chooser of its own: value drawn in line with the choices', A/▶
        close the menu and run fn, which opens it;
      kind "danger": an action that deletes or replaces what's on the box (danger_row): its name
        in RED, after a divider of its own;
      kind "last": an ordinary action that goes last before that divider (again_row: Download again).
    In-place rows need `refresh` (returns fresh entries) so values update.

    A long menu is tabs: a menu_tab(label, title) among the entries starts one, and the rows up to
    the next are its own (its danger rows last in it). L and R step through the tabs (the tab row
    every screen has), up and down stay in the one shown, and the dialog's title is the tab's.
    `entries` is every row of every tab, one after another, and `sel` an index into it, so the
    tab shown is the focused row's. One tab with rows, or (fold) a menu that fits the screen as one
    list: no tabs, the sections under one another with a divider between, as one list.
    open_on: the label of the tab to open at (the first, when it isn't there)."""
    ROW, ROW_SUB, CTRL, GAP = 46, 56, 46, 14      # (a row and the 6 under it: the List look's rows)
    WIDTH = 680
    TALLEST = HINTS_TOP - 16                      # the dialog, 8 from the top and from the button bar
    ACTS = ("action", "danger", "last")           # the kinds A runs and closes on
    TAB_GAP = 14                                  # from the tab row's underline to the first row

    def __init__(self, app, title, entries, refresh=None, fold=False, open_on=None):
        self.app, self.title, self.refresh, self.fold = app, title, refresh, fold
        self.offs, self.at = {}, {}               # per tab: how far it is scrolled, the row left in it
        self.lay(entries)
        t = next((i for i, tab in enumerate(self.tabs) if tab[0] == open_on), 0)
        self.sel = self.first(t)

    @classmethod
    def set_apart(cls, entries):
        """entries with the danger rows (a delete) moved to the end, set apart by a divider: what
        removes something is always last and never beside another action. Just before that divider,
        the "last" rows (Download again), so every game's menu has one order: ..., Download again,
        then Delete."""
        rest = [e for e in entries if not (e and cls.kind(e) in ("danger", "last"))]
        last = [e for e in entries if e and cls.kind(e) == "last"]
        danger = [e for e in entries if e and cls.kind(e) == "danger"]
        out = []
        for e in rest + last:                 # (no two dividers in a row, none first, none last)
            if e is None and (not out or out[-1] is None):
                continue
            out.append(e)
        while out and out[-1] is None:
            out.pop()
        return out + ([None] if out and danger else []) + danger

    @staticmethod
    def kind(e):
        return e[4] if len(e) > 4 else "action"

    def lay(self, entries):
        """Sets entries (every row, the tabs' one after another) and tabs ([(label, title, start,
        end)], empty for a menu that is one list) from what the screen gave."""
        groups = []
        for e in entries:
            if e is not None and self.kind(e) == "tab":
                groups.append((e[3], e[1], []))
            else:
                if not groups:
                    groups.append(("", "", []))
                groups[-1][2].append(e)
        raw = []                                  # as one list: the sections, a divider between
        for _label, _title, rows in groups:
            raw += [None] + rows
        flat = self.set_apart(raw)
        groups = [(label, title, rows) for label, title, rows in
                  ((label, title, self.set_apart(rows)) for label, title, rows in groups) if rows]
        self.entries, self.tabs = flat, []
        if len(groups) < 2 or (self.fold and self.fits(flat)):
            return
        self.entries = []
        for label, title, rows in groups:
            self.tabs.append((label, title or self.title, len(self.entries), len(self.entries) + len(rows)))
            self.entries += rows

    def fits(self, rows):
        """Whether rows show whole as one list, nothing scrolled (no fonts yet: taken to)."""
        if getattr(self.app, "fonts", None) is None:
            return True
        return self.rows_top(False) + sum(self._height(e) for e in rows) + 24 <= self.TALLEST

    def tab(self):
        """The index of the tab the focused row is in (0 without tabs)."""
        return next((i for i, t in enumerate(self.tabs) if t[2] <= self.sel < t[3]), 0)

    def span(self, t=None):
        """(start, end) in entries of tab t (the one shown): every row, without tabs."""
        if not self.tabs:
            return 0, len(self.entries)
        return self.tabs[self.tab() if t is None else t][2:4]

    def first(self, t=None):
        """The first row of tab t that does something (none: its first row)."""
        lo, hi = self.span(t)
        return next((i for i in range(lo, hi) if self.entries[i] and self.entries[i][2]), lo)

    def show_tab(self, t):
        """To tab t, on the row it was left at."""
        if not self.tabs or not 0 <= t < len(self.tabs) or t == self.tab():
            return
        if self.entries[self.sel]:
            self.at[self.tabs[self.tab()][0]] = self.entries[self.sel][0]
        lo, hi = self.span(t)
        was = self.at.get(self.tabs[t][0])
        self.sel = next((i for i in range(lo, hi) if self.entries[i] and self.entries[i][2] and self.entries[i][0] == was),
                        self.first(t))

    def action(self, a):
        lo, hi = self.span()
        n = hi - lo
        e = self.entries[self.sel] if n else None
        if a in ("up", "down") and n:
            for _step in range(n):
                self.sel = lo + (self.sel - lo + (1 if a == "down" else -1)) % n
                if self.entries[self.sel] and self.entries[self.sel][2]:
                    break
        elif a in ("l1", "r1"):
            self.show_tab(self.tab() + (1 if a == "r1" else -1))
        elif e and e[2] and self.kind(e) == "pick" and a in ("ok", "left", "right"):
            if a != "left":
                self.app.modal = None
                e[2]()
        elif e and e[2] and self.kind(e) not in self.ACTS and a in ("ok", "left", "right"):
            fn = e[2]
            if self.kind(e) == "choice":
                fn(-1 if a == "left" else 1)
            else:
                fn()
            self.reload()
        elif a == "ok" and e and e[2]:
            self.app.modal = None
            e[2]()
        elif a in ("back", "quit", "x"):
            self.app.modal = None

    def tap(self, i, a="ok"):
        self.sel = i
        self.action(a)

    def reload(self):
        """Re-read entries, keeping focus on the same row (by label) of the same tab (by label)."""
        if not self.refresh:
            return
        cur = self.entries[self.sel][0] if self.entries and self.entries[self.sel] else None
        t = self.tab()
        tab = self.tabs[t][0] if self.tabs else None
        self.lay(self.refresh())
        t = next((i for i, x in enumerate(self.tabs) if x[0] == tab), min(t, max(0, len(self.tabs) - 1)))
        lo, hi = self.span(t)
        self.sel = next((i for i in range(lo, hi) if self.entries[i] and self.entries[i][0] == cur), self.first(t))

    def rows_top(self, tabs):
        """From the dialog's top to its rows: under the title, and under the tab row with tabs."""
        top = 72 + T(30) - 30
        return top + (math.ceil(tab_row_height(self.app.fonts)) + self.TAB_GAP if tabs else 0)     # (whole: the rows' room is)

    def _height(self, e):
        if e is None:
            return self.GAP
        if self.kind(e) not in self.ACTS:
            return T(self.CTRL)
        if not e[1]:
            return T(self.ROW)
        # a line that doesn't fit beside the value (larger text, a long language) takes a second line
        return row_height(self.app.fonts, self.WIDTH - 32, e[0], e[1], e[3] if len(e) > 3 and e[3] else "") + \
            T(self.ROW_SUB) - T(50)

    def hints(self):
        """The menu's own buttons for the hint bar (a modal owns it): what A does on the focused
        row, then B Back."""
        e = self.entries[self.sel] if self.entries and 0 <= self.sel < len(self.entries) else None
        kind = self.kind(e) if e else "action"
        if kind == "switch":
            first = [("A", _("Turn on/off"))]
        elif kind == "choice":
            first = [("A", _("Change")), ("LEFT RIGHT", _("Choose"))]
        else:
            first = [("A", _("Choose"))] if e and e[2] else []
        return first + [("B", _("Back"))]

    def draw(self, c):
        f = self.app.fonts
        self.app.modal_hints = self.hints()
        veil(c, (0, 0, 0, 170))
        t = self.tab()
        lo, hi = self.span()
        tops, body = {}, 0
        for i in range(lo, hi):
            tops[i] = body
            body += self._height(self.entries[i])
        # (every tab in one frame: as tall as its longest, so the tab row stays put between them)
        tallest = max([sum(self._height(e) for e in self.entries[a:b]) for _l, _t, a, b in self.tabs] or [body])
        top = self.rows_top(self.tabs)           # the rows' top: under the title (and the tabs)
        r = pygame.Rect(0, 0, self.WIDTH, min(top + 6 + tallest + 18, self.TALLEST))    # a long menu scrolls
        r.center = (W // 2, H // 2)
        r.bottom = min(r.bottom, HINTS_TOP - 8)    # (clear of the button bar, which a modal still shows)
        self.app.hit(r, None)                    # taps on the dialog itself don't close it
        # the menu's ground is the recess, so its rows are the PANEL cards a list's rows are
        rrect(c, theme.BG2, r, 18)
        rrect(c, theme.LINE, r, 18, 1)
        title = self.tabs[t][1] if self.tabs else self.title
        tf = f.h2 if measure(f.h2, title) <= r.width - 56 else f.h3     # as Confirm's title
        tx = r.left + 16 + ROW_PAD                 # on the rows' words' line
        marquee(c, tf, title, (tx, r.top + 24 + (f.h2.get_height() - tf.get_height()) / theme.K / 2),
                theme.TEXT, maxw=r.right - 28 - tx, bg=theme.BG2, slot=("menu-title", id(self), t))
        if self.tabs:                            # the tab row, between L and R as on every screen
            tab_row(c, f, r.top + top - self.TAB_GAP - math.ceil(tab_row_height(f)), [(i, x[0], "") for i, x in enumerate(self.tabs)],
                    t, app=self.app, on_tap=self.show_tab, x0=tx, x1=r.right - 28)
        view = r.height - top - 24               # what the rows get
        off = self.offs.get(t, 0)
        if hi > lo:                              # keep the selected row in view
            st, sh = tops[self.sel], self._height(self.entries[self.sel])
            off = min(max(off, st + sh - view), st)
        self.off = self.offs[t] = off = max(0, min(off, body - view))
        for up, show in ((True, off > 0), (False, off + view < body)):
            if show:                             # more rows above / below
                chevron(c, theme.FAINT, (r.centerx, r.top + top - 10 if up else r.bottom - 10), "up" if up else "down",
                        16, 10)
        last = None
        for i in range(lo, hi):
            e = self.entries[i]
            h = self._height(e)
            y = r.top + top + tops[i] - off
            if y < r.top + top or y + h > r.top + top + view:
                continue                                # scrolled out of the dialog
            if e is None:                               # divider between actions and view controls
                hline(c, theme.LINE, (r.left + 28, y + h // 2), (r.right - 28, y + h // 2))
                continue
            if i == self.sel:
                last = (i, e, y, h)                     # the focused row: drawn last, its ring on top
                continue
            self.draw_entry(c, f, r, i, e, y, h, False)
        if last:
            self.draw_entry(c, f, r, last[0], last[1], last[2], last[3], True)

    def draw_entry(self, c, f, r, i, e, y, h, on):
        """One row in the List look (rows.spot_row): name body, its line small DIM, a value at the
        right; a switch's switch, or a choice's value between ‹ ›."""
        label, sub, fn = e[:3]
        value = e[3] if len(e) > 3 else None
        kind = self.kind(e)
        row = pygame.Rect(r.left + 16, y, r.width - 32, h - 6)
        if fn:
            self.app.hit(row, lambda i=i: self.tap(i))
        if kind in self.ACTS:
            spot_row(c, f, row, label, sub, value or "", on, value_color=theme.ACCENT_HI if on and value else None,
                     bg=theme.PANEL, enabled=bool(fn), slot=("menu", id(self), i),
                     name_color=theme.RED if kind == "danger" and fn else None)
            return
        card(c, row, on, 10, theme.PANEL)
        col = (theme.TEXT if on else theme.DIM) if fn else theme.FAINT
        # an on/off and a choice read as Settings' rows do: the value in words ("On"), between ‹ ›
        # when focused (one way to show a setting, everywhere)
        shown = (_("On") if value else _("Off")) if kind == "switch" else str(value)
        vr = text(c, f.body, shown, (row.right - 40, row.centery), (theme.TEXT if on else theme.DIM) if fn else
                  theme.FAINT, "midright")
        if on:
            for side, x0 in (("left", vr.left - 15), ("right", row.right - 25))[1 if kind == "pick" else 0:]:
                chevron(c, theme.ACCENT_HI, (x0, row.centery), side)
        if fn and kind == "choice":                     # ‹ and the value's left half step back
            bx = min(vr.left - 28, vr.centerx - 60)
            self.app.hit((bx, row.top, vr.centerx - bx, row.height), lambda i=i: self.tap(i, "left"))
        vw = (row.right - vr.left) + 24
        marquee(c, f.body, label, (row.left + 18, row.centery), col, anchor="midleft", maxw=row.width - 36 - vw,
                focused=on, bg=theme.PANEL_HI, slot="menu-label")


def media_note(media):
    """For a delete's confirm: the art, video and manual of the game that go with it."""
    if not media:
        return ""
    # i18n: continues "Removes game.cue from roms/psx": the box art, video and manual files that go with the game
    return _n(" and its %d art, video and manual file", " and its %d art, video and manual files", len(media)) % len(media)


def menu_tab(label, title=""):
    """Among an ActionMenu's entries: the rows from here to the next menu_tab are the tab `label`,
    and the dialog's title while it shows is `title` (none: the menu's own). Shaped as a row that
    does nothing and has no name, so what reads entries by their labels passes over it."""
    return ("", title, None, label, "tab")


def danger_row(label, sub, fn):
    """An ActionMenu row that deletes or replaces what's on the box: kind "danger"."""
    return (label, sub, fn, None, "danger")


def again_row(label, sub, fn):
    """An ActionMenu row that downloads a game on the box again: kind "last", the last ordinary row."""
    return (label, sub, fn, None, "last")


def what_goes(names, shown=3):
    """The first few of what a delete takes, for its confirmation: "A, B, C" (all of them, up to
    shown), else "A, B, C and 4 more". As a sentence: deletes_sentence."""
    names = [n for n in names if n]
    if len(names) <= shown:
        return ", ".join(names)
    return _n("{names} and {more:,} more", "{names} and {more:,} more", len(names) - shown).format(
        names=", ".join(names[:shown]), more=len(names) - shown)


def deletes_sentence(names, shown=3):
    """"Deletes A, B, C and 4 more." (a confirmation's first sentence: it names what goes)."""
    if not names:
        return ""
    s = _("Deletes %s.") % what_goes(names, shown)
    return (s[:-1] if s.endswith("..") else s) + " "          # (a name ending in "." ends the sentence)


def plural_files(n):
    return _n("{:,} file", "{:,} files", n).format(n)


NAMED = 60              # files a confirmation of several games names (it scrolls), then how many more: thousands may be picked


def files_list(files, system):
    """The files one game's confirm names, relative to roms/<system>: all of them (it scrolls)."""
    sysdir = os.path.join(rommlib.ROMS_ROOT, system)
    return what_goes([os.path.relpath(f, sysdir) for f in files], len(files))


def playlists_note(system, paths):
    """For a delete's confirm: a user's own playlist naming the game stays (it isn't ours),
    and ES goes on listing it."""
    names = rommlib.playlists_naming(system, paths) if paths else []
    if not names:
        return ""
    listed = rommlib.lists_playlists(system)             # (a system ES lists no playlists for: it doesn't)
    if len(names) == 1:
        return " " + (_("%s still points at it: it is kept, and ES lists it with nothing to start.") if listed else
                      _("%s still points at it: it is kept.")) % names[0]
    more = len(names) - 1
    return " " + (_n("%(playlist)s and %(more)d more playlists still point at it: they are kept, and ES lists them with nothing to start.",
                     "%(playlist)s and %(more)d more playlists still point at it: they are kept, and ES lists them with nothing to start.",
                     more) if listed else
                  _n("%(playlist)s and %(more)d more playlists still point at it: they are kept.",
                     "%(playlist)s and %(more)d more playlists still point at it: they are kept.", more)) % {"playlist": names[0], "more": more}


def manage_plan(app, rom):
    """What a game's menu (ManageMenu) shows and its confirmations name, read from the box in one
    pass: its files, what they take, whether they're the app's download, a disc set's discs, and
    whether it can start. This reads roms/ (a folder game: every file in it; a game that isn't
    the app's: every file the app wrote), so a screen asks for it through Screen.plan, off the
    UI thread, and ManageMenu(…, plan=…) then opens without touching the disk."""
    system = app.system_for(rom)
    lib = app.library
    paths = lib.paths_for(rom, system) if system else []
    name = rom_title(rom)
    group = lib.group_for(rom["id"]) if system else None
    plan = {"kind": "ours", "system": system, "paths": paths, "group": group, "title": name, "patch": []}
    if group:
        allp = []
        for rid in group["rom_ids"]:
            for p in lib.paths_for({"id": rid, "fs_name": None, "fs_name_no_ext": None}, system):
                if p not in allp:
                    allp.append(p)
        plan.update(kind="set", title=group.get("title") or name, files=allp,
                    size=sum(rommlib.path_size(p) for p in allp))
    elif paths and not lib.downloaded(rom):
        # put here another way (or changed since the app downloaded it): it acts on it only when
        # asked, and its confirm names every file that goes or gets replaced
        theirs = lib.their_files(rom, system)
        # (replaced as Games from elsewhere would: a playlist with its discs)
        every = lib.their_files_at(paths, system, discs=True)
        plan.update(kind="theirs", files=theirs, size=sum(rommlib.path_size(p) for p in theirs), game={
            "name": name, "path": paths[0], "system": system, "files": every, "size": sum(rommlib.path_size(p) for p in every),
            "when": "", "rom": rom} if every else None, no_game=_("Its files belong to another game here too"))
    else:
        plan["size"] = sum(rommlib.path_size(p) for p in paths) + (lib.install_bytes(rom, system) if paths else 0)
        if paths:
            # the app's own patch beside the game goes with it: a file more, and its bytes unless
            # it's in the game's own folder, counted there already
            plan["patch"] = rommlib.patch_files(lib.snapshot().get(str(rom["id"])))
            plan["size"] += sum(rommlib.path_size(p) for p in plan["patch"]
                                if not any(p.startswith(os.path.normpath(q) + os.sep) for q in paths))
    plan["play"] = app.play_entry(rom, system, plan["title"])
    return plan


def elsewhere_plan(app, g, rom, how, away=False):
    """manage_plan() of a game from elsewhere (rommlib.elsewhere_games' row): the menu is about its own files, whatever
    RomM calls the game. rom, how: RomM's game for it (rommlib.find_copy), or None. plan["rom"]: what the menu is
    opened for: RomM's record when the file has its name, else one of the file's own (no id). away: RomM couldn't be asked."""
    mine = dict(rom) if how == "name" else dict(rommlib.local_rom(g), name=(rom or g).get("name") or g["name"])
    return {"kind": "theirs", "rom": mine, "system": g["system"], "paths": [g["path"]], "group": None, "title": rom_title(mine),
            "patch": [], "files": g["files"], "size": g["size"], "game": dict(g, rom=rom, how=how) if rom else None,
            "no_game": _("RomM can't be reached now") if away else _("RomM doesn't have this game"),
            "play": app.play_entry(mine, g["system"], path=g["path"])}


def replace_row(label, fn, why):
    """An ActionMenu row that puts RomM's copy in the place of a game the app didn't download (rbui/replace.py);
    fn None: it can't be, and why."""
    return again_row(label, _v(replace.COMPARED) if fn else why, fn)


class ManageMenu(ActionMenu):
    """For a game already on the box. then: runs after a delete (a list to reload). plan:
    manage_plan() of the game, worked out before (Screen.plan); without it, it is read here."""

    def __init__(self, app, rom, then=None, plan=None):
        plan = manage_plan(app, rom) if plan is None else plan
        self.plan = plan
        system, paths, group, name = plan["system"], plan["paths"], plan["group"], rom_title(rom)

        def ask(read, show):
            """A confirmation's own reading (the playlists that name the game, its update and DLC,
            the files it names pinned as they are) is off the UI thread as well: the screen under
            the menu plans it, so it is dropped when that screen is left meanwhile."""
            stack = getattr(app, "stack", None)
            planner = getattr(stack[-1], "plan", None) if stack else None
            if planner is None:
                show(read())
            else:
                planner(read, show)

        if plan["kind"] == "set":
            n = len(group.get("rom_ids") or [])
            allp, gsize, title = plan["files"], plan["size"], plan["title"]
            gmedia = []                           # art and video stay: never deleted with a game

            def delete_set():
                ask(lambda: playlists_note(system, allp), lambda note: setattr(app, "modal", Confirm(
                    app, _n("Delete all %(n)d discs of %(game)s?", "Delete all %(n)d discs of %(game)s?", n) % {"n": n, "game": title},
                    _("Removes the discs and their playlist from roms/%(folder)s%(media)s (%(size)s). Saves and "
                      "states are kept.") % {"folder": system, "media": media_note(gmedia), "size": human_size(gsize)}
                    + note, _("Delete"),
                    lambda: app.uninstall_group(group, system, title, then), danger=True)))
            super().__init__(app, title, [
                plan["play"],
                danger_row(_n("Delete all {:,} discs", "Delete all {:,} discs", n).format(n), _("Frees %s. Saves are kept; download them again any time") % human_size(gsize),
                           delete_set if allp else None),
                again_row(_("Download this disc again"), _("Replaces this disc only"),
                          lambda: app.start_download(rom, group=group)),
            ])
            return

        if plan["kind"] == "theirs":
            theirs, tsize = plan["files"], plan["size"]

            def delete_theirs():
                def read():                            # what the confirm names, as it opens
                    return rommlib.pin_files(theirs), playlists_note(system, theirs)

                def show(res):
                    pins, note = res
                    app.modal = Confirm(app, _("Delete %s?") % name,
                                        _("Not downloaded by RomM-o-Cera, or changed since it was. These go from roms/%(folder)s (%(size)s): "
                                          "%(files)s. Anything else beside or in its folder stays (notes, saves, patches, other "
                                          "games); saves and states are kept.") % {"folder": system, "size": human_size(tsize),
                                                                                   "files": files_list(theirs, system)}
                                        + note,
                                        _("Delete"), lambda: app.delete_theirs(rom, system, theirs, then, pins),
                                        danger=True)
                ask(read, show)
            super().__init__(app, name, [
                plan["play"],
                danger_row(_("Delete from this box"), _("Not downloaded by RomM-o-Cera, or changed since: frees %(size)s (%(files)s)") % {
                    "size": human_size(tsize), "files": plural_files(len(theirs))}, delete_theirs if theirs else None),
                replace_row(_("Replace with RomM's copy"), (lambda: replace.replace_with_romm(app, [plan["game"]], then))
                            if plan["game"] else None, plan["no_game"]),
            ])
            return
        media = []                                # art and video stay: never deleted with a game
        size, patch = plan["size"], list(plan.get("patch") or ())

        def extras_note():                        # its update and DLC go with it: the confirm says so, and from where
            try:
                if not rommlib.extras_here(rom):
                    return ""
            except OSError:
                return ""
            said = _("Its DLC files go from %s.") if system in rommlib.PKG_SYSTEMS else _("Its update and DLC files go from %s.")
            return " " + said % app.extras_where(system)

        def delete():
            going = paths + patch
            files = ", ".join(os.path.basename(p) for p in going[:3]) + ("…" if len(going) > 3 else "")
            ask(lambda: extras_note() + playlists_note(system, paths), lambda notes: setattr(app, "modal", Confirm(
                app, _("Delete %s?") % name,
                _("Removes %(files)s from roms/%(folder)s%(media)s (%(size)s). Saves and states are kept.")
                % {"files": files, "folder": system, "media": media_note(media), "size": human_size(size)}
                + notes,
                _("Delete"), lambda: app.uninstall(rom, system, then), danger=True)))
        nf = len(paths) + len(media) + len(patch)
        super().__init__(app, name, [
            plan["play"],
            danger_row(_("Delete from this box"), _n("Frees %(size)s (%(n)d file). Saves are kept; download it again any time",
                                                     "Frees %(size)s (%(n)d files). Saves are kept; download it again any time",
                                                     nf) % {"size": human_size(size), "n": nf},
                       delete if paths else None),
            # (the app's own copy: the download replaces what of it is still as it wrote it, checked
            # when it runs, never a file put in its place meanwhile)
            again_row(_("Download again"), _("Replaces what's on the box"), lambda: setattr(
                app, "modal", DownloadConfirm(app, rom))),
        ])


def dialog_frame(app, c, size):
    """A dialog's ground: the screen dimmed, a panel of size (w, h) centred on it, taps
    outside it caught. Returns the panel's rect."""
    veil(c, (0, 0, 0, 170))
    r = pygame.Rect(0, 0, *size)
    r.center = (W // 2, H // 2)
    app.hit(r, None)
    rrect(c, theme.PANEL, r, 18)
    rrect(c, theme.LINE, r, 18, 1)
    return r


def dialog_buttons(app, c, r, label, on_ok, kind="go", back="", on_back=None, glyph="A", focus=None):
    """A dialog's choices along its bottom, each its pad button and its word, the same width and
    shape (choice_rects): the action ("danger": its word in red, nothing else differs) and, unless back is None, the way out (B; "" says Back). Both are taps;
    the hint bar names them too (app.modal_hints). focus ("ok" or "back"): the choices are
    focusable, the focused one ringed and A's (its glyph A, the way out's B when it isn't
    focused, the action's none then); the hint bar says what A does now, and B Back."""
    if focus is not None:
        return _focus_buttons(app, c, r, label, on_ok, kind, back, on_back, focus)
    f = app.fonts
    back = _("Back") if back == "" else back
    okr, nr = choice_rects(r)              # (alone, it keeps its place and size: one shape for choices)
    dialog_choice(c, f, okr, glyph, label, theme.RED if kind == "danger" else theme.TEXT)
    app.hit(okr, on_ok)
    app.modal_hints = [(glyph, label)]
    if back is not None:
        dialog_choice(c, f, nr, "B", back, theme.DIM)
        app.hit(nr, on_back)
        app.modal_hints.append(("B", back))


def _focus_buttons(app, c, r, label, on_ok, kind, back, on_back, focus):
    f = app.fonts
    back = _("Back") if back == "" else back
    okr, nr = choice_rects(r)
    on_ok_f, on_back_f = focus == "ok", focus == "back"
    dialog_choice(c, f, okr, "A" if on_ok_f else None, label, theme.RED if kind == "danger" else theme.TEXT,
                  focused=on_ok_f)
    dialog_choice(c, f, nr, "A" if on_back_f else "B", back, theme.TEXT if on_back_f else theme.DIM,
                  focused=on_back_f)
    app.hit(okr, on_ok)
    app.hit(nr, on_back)
    app.modal_hints = [("A", label if on_ok_f else back), ("LEFT RIGHT", _("Choose")), ("B", _("Back"))]


CHOICE_GAP = 16


def choice_rects(r, n=2):
    """A dialog's n choices along its foot: the same width and shape each (whatever their words:
    the focus, not the size, says which one A does), 16 apart across the panel's inner width."""
    x0, by, w = r.left + 32, r.bottom - 58, r.width - 64
    cw = (w - CHOICE_GAP * (n - 1)) // n
    return [pygame.Rect(x0 + k * (cw + CHOICE_GAP), by, cw, 40) for k in range(n)]


def dialog_choice(c, f, rect, glyph, label, color, focused=False):
    """One of a dialog's choices: a recessed pill (focused: the focus box), its pad button and its
    word in color, centred (a long word a size or two smaller). Returns its rect (logical)."""
    rect = pygame.Rect(rect)
    bg = theme.PANEL_HI if focused else theme.BG2
    if focused:                                  # the focus ring, as every focusable thing has it
        focus_box(c, rect, rect.height // 2)
    else:
        rrect(c, bg, rect, rect.height // 2)
    gw = glyph_width(f, glyph) + 12 if glyph else 0
    font = fitting_font(label, rect.width - 40 - gw, f.h3, f.body, f.small)
    x = rect.left + max(20, (rect.width - gw - measure(font, label)) / 2)      # glyph and word centred
    if glyph:
        button_glyph(c, f, glyph, x, rect.centery - 11)
    fit_line(c, label, (x + gw, rect.centery), color, rect.right - 20 - x - gw, (font,), "midleft", bg=bg,
             slot=("choice", label))
    return rect


class Confirm:
    """A question with two choices: the action (ok_label, on_ok) and the way out. danger: the
    action deletes or overwrites what's on the box, or can't be undone: its word in red, the way
    out named Keep, and the focus opens on Keep, so A straight away keeps; ◀ ▶ (▲ ▼) move to the
    action and A then does it. B always keeps. Otherwise the focus opens on the action. A tap
    does the choice tapped."""

    def __init__(self, app, title, body, ok_label, on_ok, danger=False, keep=None):
        """keep: the way out's word (default Keep on a danger dialog, else Back; quitting: Stay)."""
        self.app, self.title, self.body = app, title, body
        self.ok_label, self.on_ok, self.danger = ok_label, on_ok, danger
        self.keep = keep
        self._focus = None

    @property
    def focus(self):
        """The focused choice, "ok" or "back": until moved, Keep on a danger dialog."""
        return self._focus or ("back" if self.danger else "ok")

    @focus.setter
    def focus(self, v):
        self._focus = v

    def action(self, a):
        if a == "ok" and self.focus == "ok":
            self.app.modal = None
            self.on_ok()
        elif a in ("ok", "back", "quit"):
            self.app.modal = None
        elif a in ("left", "right", "up", "down"):
            self.focus = "ok" if self.focus == "back" else "back"

    LINES = 6                    # the body's lines before it scrolls (by itself, never cut)
    WIDTH = 640

    def draw(self, c):
        f = self.app.fonts
        bw = self.WIDTH - 64
        lh = prose_pitch(f.body, 26)
        n = max(1, min(self.LINES, len(wrapped(f.body, self.body, bw)))) if self.body else 0   # (a bare question: no hole)
        th = f.h2.get_height() / theme.K
        # the panel fits its words: the title, the body's lines, the buttons (never a hole under a short body)
        r = dialog_frame(self.app, c, (self.WIDTH, min(H - 80, int(28 + th + (16 + n * lh if n else 0) + 28 + 58))))
        # a long title (a game's full name) takes the smaller heading before it slides: a sliding
        # title reads as cut off at its edge
        tf = f.h2 if measure(f.h2, self.title) <= r.width - 64 else f.h3
        marquee(c, tf, self.title, (r.left + 32, r.top + 28 + (f.h2.get_height() - tf.get_height()) / theme.K / 2),
                theme.TEXT, maxw=r.width - 64, bg=theme.PANEL, slot=("confirm-title", id(self)))
        # a body longer than its lines scrolls by itself (never cut)
        if n:
            scroll_text(c, f.body, self.body, (r.left + 32, r.top + 28 + th + 16, bw, n * lh),
                        theme.DIM, key=self.title, line_h=26, slot=("confirm", id(self)))
        dialog_buttons(self.app, c, r, self.ok_label, self.tap_ok, "danger" if self.danger else "go",
                       (self.keep or _("Keep")) if self.danger else (self.keep or _("Back")), lambda: self.action("back"),     # deleting: B keeps it
                       focus=self.focus)

    def tap_ok(self):
        """A tap (or click) on the action does it, wherever the focus is."""
        self.focus = "ok"
        self.action("ok")


class InfoDialog(Confirm):
    """Fill in game info (text, screenshot, box art, logo, video, manual...)
    from RomM for games already on the box. Only what's missing is added — scrapes and
    edits stay — and it's written by the usual idle-time gamelist merge."""

    @staticmethod
    def all_systems(app):
        by = {}
        for p in app.platforms:
            by.setdefault(p["_system"], []).append(p["id"])
        return sorted(by.items())

    @classmethod
    def start(cls, app, systems):
        app.modal = cls(app, systems)

    @classmethod
    def start_all(cls, app):
        """Every system, once the platform list is here (asked for otherwise)."""
        if not app.platforms:
            app.load_platforms()
            app.toast(app.error or _("Still loading platforms…"), theme.AMBER)
        else:
            cls.start(app, cls.all_systems(app))

    def __init__(self, app, systems):
        super().__init__(app, _("Fill in game info"), _("Matching the games on this box with RomM…"),
                         _("Fill in"), lambda: None)
        self.pending, self.plan = True, []
        self.cancel = threading.Event()
        es = app.downloader.es
        cfg = dict(app.cfg)

        def run():
            tot = {"on_box": 0, "matched": 0, "complete": 0, "queued": 0, "waiting": 0}
            out = []
            for system, pids in systems:
                if self.cancel.is_set():
                    break
                self.body = _("Matching roms/%s with RomM…") % system
                ents, st = rommlib.plan_info(app.api, system, pids, es, cfg, self.cancel)
                out += ents
                for k in tot:
                    tot[k] += st.get(k, 0)
            return out, tot
        app.bg(run, self._planned, self._failed)

    def _failed(self, e):
        self.pending = False
        self.body = _("Couldn't ask RomM: %s") % e
        self.ok_label, self.on_ok = _("OK"), lambda: None

    def _planned(self, res):
        self.plan, st = res
        self.pending = False
        if not self.plan:
            self.title = _("Nothing to fill in")
            if st.get("waiting"):
                self.body = _("Games here: %(here)d · found in RomM: %(found)d · with everything RomM has: %(complete)d.") % {
                    "here": st["on_box"], "found": st["matched"], "complete": st["complete"]} + self._waiting(st)
            else:
                self.body = _("Games here: %(here)d · found in RomM: %(found)d. All of them already have everything RomM has "
                              "for them.") % {"here": st["on_box"], "found": st["matched"]}
            self.ok_label, self.on_ok = _("OK"), lambda: None
            return
        self.title = _n("Fill in info for {:,} game?", "Fill in info for {:,} games?", len(self.plan)).format(len(self.plan))
        self.body = _("Games here: {here:,} · found in RomM: {found:,} · already complete: {complete:,}. Only what's missing "
                      "is added: info, and art where there's no file yet; art already on the box is never replaced. "
                      "Saved when you leave RomM-o-Cera.").format(here=st["on_box"], found=st["matched"],
                                                                  complete=st["complete"]) + self._waiting(st)
        self.ok_label = _("Fill in {:,}").format(len(self.plan))
        self.on_ok = self._queue

    @staticmethod
    def _waiting(st):
        n = st.get("waiting", 0)
        return (" " + _n("{:,} more is already waiting to be saved when you leave.",
                         "{:,} more are already waiting to be saved when you leave.", n).format(n)) if n else ""

    def _queue(self):
        rommlib.queue_info(self.plan)
        self.app.toast(_n("Game info queued for {:,} games — saved when you leave RomM-o-Cera",
                          "Game info queued for {:,} games — saved when you leave RomM-o-Cera",
                          len(self.plan)).format(len(self.plan)), theme.GREEN)

    def action(self, a):
        if self.pending:
            if a in ("back", "quit"):
                self.cancel.set()
                self.app.modal = None
            return
        super().action(a)


class BulkDownload:
    """Many games at once, one dialog. First, when they aren't in hand, every game of the
    scopes is listed from RomM ([(label, roms_all arguments)], one after another, with progress;
    B stops it). Then what they take, counted as Activity's forecast counts space (bulk_space),
    on a bar: the queue already waiting, these, the keep-free reserve. Whole platforms download
    only when they all fit (else: Free up space, back here after); any other list can take the
    ones that fit, or all of them waiting for room."""
    WIDTH = 820

    def __init__(self, app, title, scopes=None, roms=None, whole=False, after=None, what="", labels=None, sets=False):
        """roms: the games already in hand (labels: each one's platform, for the table), else
        scopes [(label, roms_all arguments[, games expected])] to list from RomM first."""
        self.app, self.title, self.whole, self.after, self.what = app, title, whole, after, what
        self.here = app.library.is_installed
        self.sets, self.half = sets and not whole, {}     # sets: a list of entries (one a game), see _rest_of_sets
        self.cancel = threading.Event()
        self.state, self.error, self.sel, self.unknown, self.never, self.drive = "listing", None, 0, False, False, 0
        self.listed, self.total, self.wanted = 0, 0, 0
        self.labels, self.roms = [], []
        self.items, self.pool, self.rows, self.fit, self.size = [], None, [], [], 0   # (plan() fills them: a listing that failed never gets there)
        if roms is not None:
            self.labels = list(labels) if labels else [None] * len(roms)
            self.roms = list(roms)
            self.plan()
            return
        self.scopes = scopes
        self.total = sum(sc[2] for sc in scopes if len(sc) > 2 and sc[2])
        app.bg(self._list, self._listed, self._failed)

    # -- listing (a worker thread)
    def keep(self, r):
        """A game a download takes: one this box has a system for and doesn't hold yet; for
        whole platforms the disc games here too (their sets are put together from the listing)."""
        app = self.app
        sy = app.system_for(r)
        if not sy or rommlib.gone(r):
            return False
        if not self.here(r, sy):
            return True
        if not rommlib.disc_info(r.get("fs_name_no_ext") or ""):
            return False
        if self.sets:                             # a disc here, RomM's entry for its game: its other discs may not be
            more = [s["id"] for s in r.get("sibling_roms") or []
                    if s.get("id") is not None and rommlib.disc_info(s.get("fs_name_no_ext") or "")]
            if more:
                self.half[r["id"]] = more
            return bool(more)
        return self.whole

    def _list(self):
        out, labels, before = [], [], 0
        self.here = self.app.here_now(wait=True)               # (a whole library's games: the box looked at once; plan() looks again)
        for sc in self.scopes:
            label, kw = sc[0], sc[1]
            base = before

            def progress(n, total, base=base):
                self.listed = base + n
                if len(self.scopes) == 1 or not self.total:
                    self.total = max(self.total, base + total)
            got = self.app.api.roms_all(limit=250, cancel=self.cancel, keep=self.keep,
                                        fields=rommlib.BULK_FIELDS, progress=progress, **kw)
            if got is None:
                return None                           # stopped
            got = self._rest_of_sets(got)
            if got is None:
                return None
            out += got
            labels += [label] * len(got)
            self.wanted = len(out)
            before = self.listed
        return out, labels

    def _rest_of_sets(self, got):
        """A listing of entries (one a game) stands a whole disc set by one disc. Where that disc is on the box,
        the discs of its set that aren't take its place (asked from RomM in one go), so a set half here is
        finished as a whole platform's download finishes it. None if it was stopped; RommError when RomM
        couldn't be asked for them (_failed says so: a set left out would read as one that is whole)."""
        here = [r for r in got if r["id"] in self.half]
        if not here:
            return got
        app = self.app
        want = sorted({i for r in here for i in self.half[r["id"]]})
        sibs = app.api.roms_by_id(want)           # (RommError: the listing failed, said as such. Not "nothing to download")
        if self.cancel.is_set():
            return None
        out, seen = [], {r["id"] for r in got}
        for r in got:
            if r["id"] not in self.half:
                out.append(r)
                continue
            cands = [r] + [sibs[i] for i in self.half[r["id"]] if i in sibs]
            for _n_, d in rommlib.pick_disc_set(r, cands)[0] or []:
                sy = app.system_for(d)
                if d["id"] not in seen and sy and not rommlib.gone(d) and not app.library.is_installed(d, sy):
                    seen.add(d["id"])
                    out.append({k: d[k] for k in rommlib.BULK_FIELDS if k in d})
        return out

    def _listed(self, res):
        if res is None or self.cancel.is_set():
            return
        self.roms, self.labels = res
        self.plan()
        self.app.show_modal(self)           # (another dialog opened meanwhile: once it closes)

    def _failed(self, e):
        self.state, self.error = "failed", str(e)

    # -- what it takes
    def plan(self):
        """What's to download of the listing, what it takes and whether it fits, worked out
        (again, after Free up space) now."""
        app, d = self.app, self.app.downloader
        busy = {j.rom["id"] for j in list(d.jobs) if j.active}
        pick, labels, here = [], [], app.here_now(wait=True)
        for r, label in zip(self.roms, self.labels):
            sy = app.system_for(r)
            if sy and r["id"] not in busy and not here(r, sy):
                pick.append((r, sy))
                labels.append(label)
        self.items = pick
        self.pool = [(r, app.system_for(r)) for r in self.roms if app.system_for(r)
                     and rommlib.disc_info(r.get("fs_name_no_ext") or "")] if self.whole else None
        rows = {}
        for (r, _sy), label in zip(pick, labels):
            n, b = rows.get(label, (0, 0))
            rows[label] = (n + 1, b + (r.get("fs_size_bytes") or 0))
        self.rows = [(k, n, b) for k, (n, b) in rows.items()] if len(rows) > 1 else []
        self.size = sum(r.get("fs_size_bytes") or 0 for r, _ in pick)
        free = rommlib.free_bytes(default=None)
        self.unknown = free is None             # can't tell (a share that's away): no fit to judge, as before
        if self.unknown:
            free = 1 << 62
        # a paused (or failed) row of one of these is the same download queued again, not one more:
        # counted once, with them, not also as the queue they join
        ids = {r["id"] for r, _ in pick}
        queue = [j for j in list(d.jobs) if j.rom.get("id") not in ids]
        self.space = rommlib.bulk_space(pick, queue, free, rommlib.keep_free_bytes(app.cfg),
                                        app.cfg, rommlib.chd_enabled(app.cfg))
        # bigger than the whole drive (with what's queued and the keep-free space): no deleting makes room
        drive = rommlib.disk_bytes()
        self.never = bool(drive) and not self.space["fits"] and \
            self.space["queue"] + self.space["need"] + self.space["keep"] > drive
        self.drive = drive
        self.fit = []
        if pick and not self.space["fits"] and not self.whole:
            room = free - self.space["queue"]
            self.fit = rommlib.fit_in_space(pick, room, self.space["keep"])[0]
        speed = max([j.speed for j in list(d.jobs) if j.state == rommlib.Job.DOWNLOADING and j.speed] or [0])
        self.hours = self.size / speed / 3600 if speed else None
        self.speed = speed
        self.state = "empty" if not pick else "confirm"
        self.sel = 0

    def options(self):
        """The choices under the bar: (label, sub, fn)."""
        if self.state == "empty" or self.state == "failed":
            return [(_("OK"), "", lambda: None)]
        n = len(self.items)
        if self.space["fits"]:
            return [(_("Download {:,}").format(n), "", lambda: self.go(self.items))]
        if self.whole:
            return [] if self.never else \
                [(_("Free up space"), _("Pick games on this box to delete; back here after"), self.free_up)]
        out = []
        if self.fit:
            out.append((_n("Download the {:,} that fit", "Download the {:,} that fit", len(self.fit)).format(len(self.fit)),
                        _n("The other {:,} aren't queued", "The other {:,} aren't queued",
                           n - len(self.fit)).format(n - len(self.fit)), lambda: self.go(self.fit)))
        out.append((_n("Download all {:,} anyway", "Download all {:,} anyway", n).format(n),
                    _("The rest wait in the queue until there's room"), lambda: self.go(self.items)))
        if not self.never:
            out.append((_("Free up space"), _("Pick games on this box to delete; back here after"), self.free_up))
        return out

    def go(self, chosen):
        self.app.bulk_go(chosen, self.pool, self.after)

    def free_up(self):
        from rbui.screens.space import FreeUpScreen         # (screens import this module)
        gb = max(1, -(-self.space["short"] // (1 << 30)))

        def back():
            self.plan()
            self.app.modal = self
        self.app.push(FreeUpScreen(self.app, free_gb=gb, then=back,
                                   spare={sy for _, sy in self.items}))   # never the games it would fetch again

    def action(self, a):
        app = self.app
        if self.state == "listing":
            if a in ("back", "quit"):
                self.cancel.set()
                app.modal = None
                app.toast(_("Stopped listing; nothing was queued"))
            return
        opts = self.options()
        if self.state == "confirm" and not self.space["fits"] and not self.whole and a in ("up", "down"):
            self.sel = (self.sel + (1 if a == "down" else -1)) % len(opts)
        elif a == "ok":
            app.modal = None
            if opts:                                # (bigger than the drive: only Back)
                opts[min(self.sel, len(opts) - 1)][2]()
        elif a in ("back", "quit"):
            app.modal = None

    # -- drawing
    def draw(self, c):
        app, f = self.app, self.app.fonts
        listing = self.state in ("listing", "failed")
        list_opts = self.state == "confirm" and not self.space["fits"] and not self.whole
        r = dialog_frame(app, c, (self.WIDTH, min(self.height(list_opts), H - 120 if theme.default_text() else H - 40)))
        x, y, w = r.left + 32, r.top + 26, r.width - 64
        title = _("Listing every game") if listing else (_("Nothing to download") if self.state == "empty" else self.title)
        marquee(c, f.h2, title, (x, y), theme.TEXT, maxw=w, bg=theme.PANEL, slot=("bulk-title", id(self)))
        y += T(42)
        if self.state == "failed":
            scroll_text(c, f.body, _("RomM couldn't list them: %s") % self.error, (x, y, w, 3 * T(26)), theme.RED,
                        line_h=T(26), slot=("bulk-err", id(self)))
            return self._buttons(c, r, [(_("OK"), "", None)], back=False)
        if self.state == "listing":
            scroll_text(c, f.body, self.what + " " + _("Games already on this box are left out."), (x, y, w, 2 * T(26)),
                        theme.DIM, line_h=T(26), slot=("bulk-what", id(self)))
            y += 2 * T(26) + 14
            tot = max(self.total, self.listed)
            text(c, f.body, _("{shown:,} of {total:,} listed").format(shown=self.listed, total=tot) if tot else _("Asking RomM…"), (x, y),
                 theme.TEXT)
            progress_bar(c, (x, y + T(34), w, 10), self.listed / tot if tot else 0)
            return self._buttons(c, r, [(_("Stop"), "", None)], glyph="B", kind="quiet")
        if self.state == "empty":
            scroll_text(c, f.body, _("Every game here is on this box or already queued."), (x, y, w, 2 * T(26)),
                        theme.DIM, line_h=T(26), slot=("bulk-empty", id(self)))
            return self._buttons(c, r, [(_("OK"), "", None)], back=False)
        sp = self.space
        scroll_text(c, f.body, self.what, (x, y, w, T(26)), theme.DIM, line_h=T(26), slot=("bulk-what", id(self)))
        y += T(26) + 14
        if self.rows:
            y = self._table(c, f, x, y, w)
        else:
            y = self._facts(c, f, x, y, w)
        y = self._bar(c, f, x, y + 8, w)
        if list_opts:
            return self._list_opts(c, f, r, y + 10)
        if not sp["fits"]:
            if self.never:
                why = (_("This drive holds %s in all: these platforms can't come to this box whole (pick fewer).")
                       if self.rows else _("This drive holds %s in all: this platform can't come to this box whole.")
                       ) % human_size(self.drive)
            else:
                why = (_("Whole platforms download only when every game fits: free up %s first, or pick fewer.")
                       if self.rows else _("Whole platforms download only when every game fits: free up %s first.")
                       ) % human_size(sp["short"])
            scroll_text(c, f.small, why, (x, y + 4, w, 2 * T(22)), theme.AMBER, line_h=T(22), slot=("bulk-short", id(self)))
        opts = self.options()
        self._buttons(c, r, [(o[0], o[1], o[2]) for o in opts] or [(_("Back"), "", None)],
                      glyph="B" if not opts else "A", kind="quiet" if not opts else "go")

    def facts(self):
        """The dialog's numbers: (big, small, colour) each."""
        sp, n = self.space, len(self.items)
        out = [("{:,}".format(n), _n("game", "games", n), theme.TEXT),
               (human_size(self.size), _("to download"), theme.TEXT)]
        if sp["need"] > self.size * 1.02:                 # disc games: more while they unpack
            out.append((human_size(sp["need"]), _("room, estimated") if sp["estimated"] else _("room needed"), theme.TEXT))
        left = sp["free"] - sp["queue"] - sp["need"]
        if not self.unknown:
            out.append((human_size(left), _("free afterwards"), theme.TEXT) if sp["fits"] else
                       (human_size(sp["short"]), _("short of room"), theme.AMBER))
        return out

    def _facts(self, c, f, x, y, w):
        cells = self.facts()
        cw = (w - 16 * (len(cells) - 1)) // len(cells)
        for k, (big, small, col) in enumerate(cells):
            box = pygame.Rect(x + k * (cw + 16), y, cw, T(74))
            rrect(c, theme.BG2, box, 12)
            marquee(c, f.h2, big, (box.left + 16, box.top + 10), col, maxw=box.width - 32, bg=theme.BG2,
                    slot=("bulk-big", k, id(self)))
            fit_line(c, small, (box.left + 16, box.top + T(46)), theme.DIM, box.width - 32, (f.small, f.tiny),
                     bg=theme.BG2, slot=("bulk-fact", k, id(self)))
        return y + T(74) + 12

    def height(self, list_opts):
        """The dialog's height for what it shows (the layout draw() lays down)."""
        if self.state != "confirm":
            return 26 + T(42) + 2 * T(26) + 14 + T(48) + 20 + 62
        h = 26 + T(42) + T(26) + 14 + (T(28) + (len(self.rows) + 1) * T(30) + 6 if self.rows else T(74) + 12) + 8 + \
            (T(30) if self.unknown else 2 * T(28) + 28)
        h += T(26) if self.hours is not None else 0
        if list_opts:
            return h + 10 + sum(self.opt_h(o[1]) + 6 for o in self.options()) + 16
        return h + (2 * T(22) + 8 if not self.space["fits"] else 0) + 82

    def _table(self, c, f, x, y, w):
        games, dl = _("Games"), _c("table heading: the size to download", "Download")
        # the number columns as wide as their heading needs, at least 120 and 130 (the names give way)
        nw = max(120, int(measure(f.small, games)) + 8)
        sw = max(130, int(measure(f.small, dl)) + 8)
        text(c, f.small, _("Platform"), (x, y), theme.FAINT)
        text(c, f.small, games, (x + w - sw - 16, y), theme.FAINT, "topright")
        text(c, f.small, dl, (x + w, y), theme.FAINT, "topright")
        y += T(28)
        total = (_("All {:,}").format(len(self.rows)), len(self.items), self.size)
        for k, (label, n, b) in enumerate(self.rows + [total]):
            col = theme.TEXT if k == len(self.rows) else theme.DIM
            text(c, f.body, label, (x, y), theme.TEXT, maxw=w - nw - sw - 32)
            text(c, f.body, "{:,}".format(n), (x + w - sw - 16, y), col, "topright")
            text(c, f.body, human_size(b), (x + w, y), col, "topright")
            y += T(30)
        return y + 6

    def _bar(self, c, f, x, y, w):
        sp = self.space
        if self.unknown:
            text(c, f.small, _("The free space on this box can't be read right now"), (x, y), theme.AMBER)
            return y + T(30)
        free, queue, need, keep = sp["free"], sp["queue"], sp["need"], sp["keep"]
        whole = max(free, queue + need + keep, 1)
        text(c, f.small, _("Space on this box"), (x, y), theme.DIM)
        text(c, f.small, _("%s free") % human_size(free), (x + w, y), theme.FAINT, "topright")
        y += T(28)
        over = max(0, queue + need + keep - free)
        parts = [(queue / whole, theme.FAINT), (min(need, max(0, free - queue - keep)) / whole, theme.ACCENT)]
        if over:
            parts.append((over / whole, theme.AMBER))
        meter(c, (x, y, w, 16), parts, reserve=keep / whole if not over else 0)
        y += 26
        key = ([(_("waiting in the queue"), theme.FAINT)] if queue else []) + [
            (_("these games"), theme.ACCENT), (_("kept free: %s") % human_size(keep), theme.LINE)]
        if over:
            key.append((_("%s more than the box has") % human_size(over), theme.AMBER))
        kx = x
        for label, col in key:
            rrect(c, col, (kx, y + T(10) - 6, 12, 12), 3)
            kx = text(c, f.small, label, (kx + 18, y), theme.DIM).right + 22
            if kx > x + w:
                break
        if self.hours is not None:            # at the speed of the download under way
            speed = human_size(self.speed)
            if self.hours < 1:
                m = max(1, round(self.hours * 60))
                t = _n("about %(minutes)d min at %(speed)s/s", "about %(minutes)d min at %(speed)s/s", m) % {"minutes": m, "speed": speed}
            elif self.hours < 48:
                # i18n: hours is a number with one decimal, already written with the language's decimal mark: "1.5"
                t = _("about %(hours)s hours at %(speed)s/s") % {"hours": rommlib.num(self.hours, 1), "speed": speed}
            else:
                d = round(self.hours / 24)
                t = _n("about %(days)d days at %(speed)s/s", "about %(days)d days at %(speed)s/s", d) % {"days": d, "speed": speed}
            text(c, f.small, t, (x, y + T(26)), theme.FAINT)
            return y + T(28) + T(26) + 2
        return y + T(28) + 2

    def opt_lines(self, sub):
        """An option's line under its name, in whole words: one line, or two when it's longer
        (a long language, larger text)."""
        w = self.WIDTH - 40 - 28
        f = self.app.fonts
        if measure(f.small, sub) <= w:
            return [sub]
        rows = wrap(f.small, sub, w, whole_words=True)
        return rows if len(rows) == 2 else [sub]

    def opt_h(self, sub):
        return T(60) + (T(22) if len(self.opt_lines(sub)) == 2 else 0)

    def _list_opts(self, c, f, r, y):
        for i, (label, sub, _fn) in enumerate(self.options()):
            row = pygame.Rect(r.left + 20, y, r.width - 40, self.opt_h(sub))
            if i == self.sel:
                focus_box(c, row, 12)
            marquee(c, f.h3, label, (row.left + 14, row.top + 8), theme.TEXT, maxw=row.width - 28,
                    focused=i == self.sel, slot=("bulk-opt", i, id(self)))
            lines = self.opt_lines(sub)
            if len(lines) == 2:
                for k, ln in enumerate(lines):
                    text(c, f.small, ln, (row.left + 14, row.top + T(34) + k * T(22)), theme.DIM)
            else:
                marquee(c, f.small, sub, (row.left + 14, row.top + T(34)), theme.DIM, maxw=row.width - 28,
                        focused=i == self.sel, slot=("bulk-sub", i, id(self)))
            self.app.hit(row, lambda i=i: (setattr(self, "sel", i), self.action("ok")))
            y += row.height + 6

    def _buttons(self, c, r, opts, glyph="A", kind="go", back=True):
        """back: a Back button beside the first option (OK alone says it all)."""
        label = opts[0][0]
        stop = glyph == "B"                          # listing: B is the one button
        dialog_buttons(self.app, c, r, label, lambda: self.action("back" if stop else "ok"), kind,
                       None if stop or not back else _("Back"), lambda: self.action("back"), glyph=glyph)


GONE_SAYS = N_("RomM has no file for this game any more: it's marked missing from RomM's library. "
               "Once the file is back there and RomM has scanned again, it downloads as usual.")


class DownloadConfirm(Confirm):
    """Download one game. A disc of a multi-disc set first looks the set up in
    RomM, then offers all discs (one ES entry via an .m3u) or just this one."""

    def __init__(self, app, rom, replace=None, group=None, pins=None, lead=""):
        """pins: pin_files(replace), when they were read already (off the UI thread); lead: said before the rest. replace: files on the box this download takes the place of (another name: Compare's
        "Get the newer one"), removed once it's in. group: the disc set the game is part of, kept by the download."""
        system = app.system_for(rom)
        st = app.rom_status(rom)
        name = rom_title(rom)
        self.pending = False
        if not system:
            super().__init__(app, name, _("This platform has no Batocera system to put it in."),
                             _("OK"), lambda: None)
            return
        if st[0] == "active":
            super().__init__(app, name, already_queued(st[1]) + ".", _("OK"), lambda: None)
            return
        if rommlib.gone(rom):
            super().__init__(app, name, _v(GONE_SAYS), _("OK"), lambda: None)
            return
        self.app = app
        self._rom, self._replace, self._group, self._lead = rom, replace, group, lead
        self._theirs = pins is not None                                   # (compared already: not the app's)
        self._pins = pins if pins is not None or not replace else rommlib.pin_files(replace)      # the files it names, now
        body = self._body(rom, system, st)
        # downloading again over what's here, or in place of other files: it overwrites (Keep first)
        super().__init__(app, name, body, _("Download"), self._start,
                         danger=st[0] == "installed" or bool(replace))
        if rommlib.needs_listing(rom, system):       # an estimate until RomM tells what the zip holds
            def listed(_):
                j = app.downloader.job_for(rom["id"])
                if j is not None and j.rom is rom:
                    j.touch()                        # queued meanwhile: the listing went into its record
                if app.modal is self and not self.pending:
                    about = self.body[:len(self.body) - len(body)] if self.body.endswith(body) else ""
                    self.body = about + self._body(rom, system, st)
            app.bg(lambda: rommlib.zip_listing(app.api, rom, system), listed, lambda e: None)
        if system in rommlib.EXTRAS_SYSTEMS and st[0] != "installed" and replace is None and (
                system not in rommlib.PS3_SYSTEMS or (app.cfg["ps3_install"] and rommlib.rpcs3_ready())) and (
                system not in rommlib.N3DS_SYSTEMS or rommlib.n3ds_ready(app.cfg)) and (
                system not in rommlib.WIIU_SYSTEMS or rommlib.wiiu_ready(app.cfg)):
            # a Switch game's update and DLC (a PS4 .zar game's DLC) in RomM: offered beside the game, as a disc set's discs are
            self.pending = True
            self.body = _("Looking for its update and DLC in RomM…")
            app.bg(lambda: app.details.get(rom["id"]) or app.api.rom(rom["id"]),
                   lambda d: self._extras_found(rom, system, body, d),
                   lambda e: self._lookup_failed(body, e, extras=True))
        elif rommlib.disc_info(rom.get("fs_name_no_ext") or "") and st[0] != "installed" and replace is None:
            # (a replacement is this one disc on purpose: no set menu, which would drop replace)
            self.pending = True
            self.body = _("Looking for the other discs in RomM…")
            app.bg(lambda: rommlib.find_disc_set(app.api, rom),
                   lambda res: self._found(rom, system, body, *res),
                   lambda e: self._lookup_failed(body, e))

    def _start(self):
        kw = {} if self._replace is None else {"replace": self._replace, "pins": self._pins}
        if self._group:
            kw["group"] = self._group
        self.app.start_download(self._rom, **kw)

    def _body(self, rom, system, st):
        app = self.app
        body = app.plan_text(rom, system)
        if self._lead:
            body = self._lead + "  " + body
        elif st[0] == "installed":
            body = _("Already on this box. Download again anyway?") + "  " + body
        if self._replace and (self._theirs or (st[0] == "installed" and not app.library.downloaded(rom))):
            body += "  " + _("Not downloaded by RomM-o-Cera: once RomM's copy is in, these go: %s.") % files_list(
                self._replace, system)
        var = app.library.variants(rom, system) if not self._theirs else []     # (it's about the one here: named above)
        if len(var) > 1:
            body += "  " + _n("You already have %(game)s and %(more)d more.", "You already have %(game)s and %(more)d more.",
                              len(var) - 1) % {"game": var[0], "more": len(var) - 1}
        elif var:
            body += "  " + _("You already have %s.") % var[0]
        return body

    def _lookup_failed(self, body, e, extras=False):
        self.pending = False
        self.body = body + "  " + (_("(Couldn't look up its update and DLC: %s)") if extras else
                                   _("(Couldn't look up the other discs: %s)")) % e

    def _extras_found(self, rom, system, body, detail):
        app = self.app
        self.pending = False
        if app.modal is not self:
            return                            # closed meanwhile
        extras = rommlib.romm_extra_files(detail or {}, system, app.cfg)
        if not extras:
            self.body = body
            return
        game = sum(f.get("file_size_bytes") or 0 for f in rommlib.romm_game_files(detail)) or \
            rom.get("fs_size_bytes") or 0
        about = rommlib.extras_about(extras)
        size = game + rommlib.extras_bytes(extras)
        entries = [(_("Download with its %s") % about.replace("Update", "update"),
                    "%s · %s" % (human_size(size), app.extras_note(system)),
                    lambda: app.eden_first(lambda: app.start_download(rom, extras=True, want=extras), system)),
                   (_("Only the game"), (_("%s · the DLC stays in RomM") if system in rommlib.PKG_SYSTEMS
                                         else _("%s · the update and DLC stay in RomM")) % human_size(game),
                    lambda: app.start_download(rom))]
        app.modal = ActionMenu(app, self.title, entries)

    def _found(self, rom, system, body, discs, missing):
        app = self.app
        self.pending = False
        if app.modal is not self:
            return                            # closed meanwhile
        if not discs or len(discs) < 2:
            self.body = body + "  " + _("No other discs of it found in RomM.")
            return
        me = rommlib.disc_info(rom.get("fs_name_no_ext") or "")[1]
        here = [r for _, r in discs if r["id"] != rom["id"] and app.library.is_installed(r, system)]
        size = sum(r.get("fs_size_bytes") or 0 for _, r in discs
                   if r["id"] == rom["id"] or not app.library.is_installed(r, system))
        m3u = app.downloader._accepts(system, ".m3u")
        sub = "%s · %s" % (human_size(size), _("one entry in EmulationStation") if m3u
                           else _("each disc listed separately"))
        if here:
            sub += " · " + _n("{:,} already here", "{:,} already here", len(here)).format(len(here))
        entries = [(_n("Download all {:,} discs", "Download all {:,} discs", len(discs)).format(len(discs)), sub,
                    lambda: app.download_set(rom, discs))]
        if missing:
            entries.append((_n("Disc %s not in RomM", "Disc %s not in RomM", len(missing)) % ", ".join(map(str, missing)),
                            _("The set looks incomplete"), None))
        entries.append((_("Only disc %d") % me, human_size(rom.get("fs_size_bytes")),
                        lambda: app.start_download(rom)))
        var = app.library.variants(rom, system)
        if var:
            entries += [None, (_("Already here: %s") % var[0],
                               (_n("and %d more", "and %d more", len(var) - 1) % (len(var) - 1)) if len(var) > 1
                               else _("Another version"), None)]
        app.modal = ActionMenu(app, app.set_title(rom), entries)

    def action(self, a):
        if self.pending and a == "ok":
            return
        super().action(a)
