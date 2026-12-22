"""Settings."""
import os
import shutil
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import APP_NAME, pads, server, theme
from rbui.theme import S, T, THEMES, W
from rbui.draw import fit_line, hline, measure, rich_text, scrollbar, text
from rbui.pads import style_from_names, STYLE_NAMES
from rbui.sfx import STYLES as SOUND_STYLES
from rbui.screens.base import Screen
from rbui.screens.text_input import TextInputScreen
from rbui.screens.about import CreditsScreen, docs_qr, DocsScreen, draw_qr
from rbui.screens.devicepair import DevicePairScreen
from rbui.screens.whatsnew import WhatsNewScreen
from rbui.screens.box_data import UPDATE_WAITS
from rbui.screens.bios import BiosScreen
from rbui.screens.themes import ThemePickerScreen
from rbui.modals import Confirm, InfoDialog
from rbui.startup import gpu_works
from rbui.widgets.hero import day
from rbui.widgets import rows
from rbui.widgets.rows import side_title
from rbui.widgets.spotlight import tab_row, tab_row_height
from rbui.widgets.gamegrid import look_label as gg_look_label


class SwitchValue(str):
    """A row's value that is a switch's state: its words, translated, and which state it is ("on",
    "off" or "na": not available). The hub counts the switches that are on by it, never by the words."""
    state = None

    @staticmethod
    def of(text, state):
        s = SwitchValue(text)
        s.state = state
        return s


def switch_value(state):
    """On, Off or Not available, as a row's value."""
    return SwitchValue.of(_("On") if state == "on" else _("Off") if state == "off" else _("Not available"), state)


def tool_value(t):
    """A converter's switch's value, from rommlib.tool_state: a SwitchValue when it's On, Off or Not available."""
    return SwitchValue.of(t["label"], t["state"]) if t.get("state") else t["label"]


def tool_for(key):
    """The tool a switch (its config key) needs downloaded."""
    return next(c.tool for c in rommlib.CONVERTERS if c.setting == key)


class SettingsScreen(Screen):
    """Everything in config.json, editable with the pad. Saved immediately.
    A hub (a row a section, the panel showing its values) opens each section
    on its own screen with that section's rows; L/R there go to the previous
    or next section. sel indexes items(), every section's rows under their
    "§" headers: on a header it's the hub, on a row it's that row's section."""

    VISIBLE = 10
    # the hub's rows, by section header: the grey line, and the row whose value the hub shows
    # (None: how many of its switches are on). Keyed by the section's English title, as items() holds it:
    # it's translated only where it's drawn.
    SECTIONS = {
        "RomM server": (N_("Address, token and pairing"), "url"),
        "Controller": (N_("Button labels and the confirm button"), "style"),
        "Downloads": (N_("When, how fast and how much room"), "hours"),
        "Metadata": (N_("What EmulationStation gets for a game"), "esimage"),
        "Disc compression": (N_("CHD, RVZ, 3DS, Xbox, Wii U, PS3 and PS4"), None),
        "Appearance": (N_("Theme, text size and how lists look"), "theme"),
        "Sounds": (N_("Their style, and how loud they are"), "soundstyle"),
        "Performance": (N_("GPU, frame rate and the cover cache"), ""),
        "Help": (N_("BIOS check, documentation, credits, reset"), ""),
        "Updates": (N_("Channel, daily check, what's new"), "update"),
    }

    def __init__(self, app):
        super().__init__(app)
        self.sel = 0
        self.scroll = 0
        self.cache_bytes = None
        self.prev = rommlib.backup_version()
        self._measure_cache()

    def _measure_cache(self):
        def size():
            tot = 0
            for dp, _dns, fns in os.walk(rommlib.COVER_CACHE):
                for f in fns:
                    try:
                        tot += os.path.getsize(os.path.join(dp, f))
                    except OSError:
                        pass
            return tot
        self.app.bg(size, lambda n: setattr(self, "cache_bytes", n))

    def items(self):
        return self.app.once(("settings", id(self)), self._items)

    def _items(self):
        cfg = self.app.cfg
        tok = cfg["token"] or ""
        masked = (tok[:4] + "…" + tok[-4:]) if len(tok) > 10 else (_("Set") if tok else _("Not set"))
        tls = rommlib.norm_verify(cfg["verify_tls"])
        tls_s = switch_value("on" if tls else "off") if isinstance(tls, bool) else _("CA: %s") % os.path.basename(tls)
        arcade = dict(cfg["platform_map"] or {}).get("arcade") or rommlib.PLATFORM_MAP["arcade"]
        def onoff(v):
            return switch_value("on" if v else "off")

        def tool_row(key):
            """A switch whose converter needs a download: its state, or how far the download is."""
            spec = tool_for(key)
            if getattr(self.app, spec.setting + "_busy", False):        # per tool: two switches can share one
                pr = getattr(self.app, spec.setting + "_progress", None)
                return {"label": _("Downloading %d%%") % (pr * 100) if pr is not None else _("Downloading…"),
                        "help": _v(self.TOOL_TEXT[key]["fetching"])}
            return self.app.look(("tool", key, cfg[key], rommlib.language()), lambda: rommlib.tool_state(spec, cfg, key))
        rvz, zar, wux, wua, ps4 = (tool_row(k) for k in ("rvz", "zar", "wux", "wua", "ps4_pkg"))
        sec = SettingsScreen.section

        # a row is (key, name, value, grey line). The name stays English (marked, translated where it's
        # drawn: sections and rows are found by it); the value and the grey line are translated here.
        def row(rid, value, sub=None):            # a config.json row: name and grey line from the table
            st = SETTING_ROW[rid]
            return rid, st.label, value, _v(st.sub) if sub is None else sub

        def table(rid):                           # a generic row: all of it from the table
            st = SETTING_ROW[rid]
            return rid, st.label, self._value(st), _v(st.sub)
        return [
            sec(N_("RomM server")),
            row("url", rommlib.display_url(cfg["url"]) or _("not set"),
                _("Plain HTTP: the token isn't encrypted") if plain_http(cfg) else None),
            row("token", masked),
            ("pair", N_("Pair with RomM"), _("Enter code"), _("Type the code from RomM's Pair button")),
            ("pairqr", N_("Pair by scanning a code"), _("Paired as a device") if cfg["device_id"] else _("Show code"),
             _("Scan it, then approve this box in RomM")),
            table("remoteinstall"),
            table("remotepush"),
            table("remotebg"),
            row("playsync", self._value(SETTING_ROW["playsync"]),
                _("Pair again by scanning a code to turn this on") if cfg["play_sync"] and self.app.play_unscoped else None),
            row("tls", tls_s),
            ("test", N_("Test connection"), "", _("Fetch the platform list now")),
            sec(N_("Controller")),
            row("style", self._style_value()),
            row("swap", _("East (right)") if cfg["swap_ab"] else _("South (bottom)")),
            sec(N_("Downloads")),
            table("hours"),
            table("keepfree"),
            table("overlap"),
            table("bgdl"),
            table("speedall"),
            table("speed"),
            table("notify"),
            table("notifyapp"),
            ("arcade", N_("Arcade games go to"), "roms/" + arcade, _("fbneo (forgiving) or mame (exact sets)")),
            table("switchkeys"),
            table("bulkextras"),
            table("ciainstall"),
            table("ps3install"),
            table("restoresaves"),
            row("backupsaves", self._value(SETTING_ROW["backupsaves"]),
                _("Pair again by scanning a code to turn this on") if cfg["backup_saves"] and self.app.backup_unscoped else None),
            ("backupall", N_("Back up all saves now"), "", _("Also the ones from before this was on")),
            row("sendshots", self._value(SETTING_ROW["sendshots"]),
                _("Pair again by scanning a code to turn this on") if cfg["send_screenshots"] and self.app.shots_unscoped else None),
            sec(N_("Metadata")),
            table("esimage"),
            table("esvideo"),
            table("esextra"),
            table("estags"),
            table("manuals"),
            ("fillinfo", N_("Fill in game info"), _("Open"), _("Add what RomM has to games already here")),
            sec(N_("Disc compression")),
            table("chd"),
            row("rvz", tool_value(rvz), rvz["help"]),
            table("xboxboot"),
            table("squashfs"),
            table("z3ds"),
            table("nszblock"),
            row("zar", tool_value(zar), zar["help"]),
            row("wux", tool_value(wux), wux["help"]),
            row("wua", tool_value(wua), wua["help"]),
            table("ps3folders"),
            row("ps3decrypt", onoff(cfg["ps3_decrypt"]) if rommlib.ps3_decrypt_supported() else switch_value("na")),
            row("ps4pkg", tool_value(ps4), ps4["help"]),
            row("chdthreads", (_("Auto (%(threads)d of %(total)d)") % {"threads": rommlib.auto_chd_threads(), "total": rommlib.cpu_threads()})
                if str(cfg["chd_threads"]) == "auto" else
                _("%(n)d of %(total)d") % {"n": rommlib.chd_threads(cfg), "total": rommlib.cpu_threads()}),
            row("chdlowmem", onoff(cfg["chd_low_memory"]) if isinstance(cfg["chd_low_memory"], bool) else
                # Auto (On, 8 GB RAM): what Auto chose, and the RAM it went by
                _("Auto (%(low)s, %(ram)s RAM)") % {"low": onoff(rommlib.chd_low_memory(cfg)), "ram": human_size(rommlib.total_ram())}
                if rommlib.total_ram() else _("Auto (%s)") % onoff(rommlib.chd_low_memory(cfg))),
            sec(N_("Appearance")),
            table("language"),
            row("theme", self._theme_value()),
            table("themeauto"),
            table("textsize"),
            table("colllook"),
            table("homecolls"),
            table("gamelook"),
            table("onepergame"),
            table("ratings"),
            sec(N_("Sounds")),
            table("soundstyle"),
            table("sounds"),
            table("popupsounds"),
            sec(N_("Performance")),
            table("gpu"),
            table("maxfps"),
            table("framecounter"),
            ("profile", N_("Record a profile"), _("Recording…") if self.app.perf.rec else _("10 seconds"),
             _("Where the time goes, for a bug report")),
            table("cachelimit"),
            ("cache", N_("Clear cover cache"),
             human_size(self.cache_bytes) if self.cache_bytes is not None else "…",
             _("Covers re-download as you browse")),
            sec(N_("Help")),
            ("docs", N_("Documentation"), _("QR code"), _("Open it on your phone")),
            ("bios", N_("BIOS files"), _("Open"), _("What each system needs, and what RomM has")),
            ("credits", N_("Credits and licenses"), _("Open"), _("The software RomM-o-Cera uses or downloads")),
            ("resetcfg", N_("Reset settings"), _("Can't be read") if self.app.look("config", rommlib.config_unreadable) else _("Reset"),
             _("Start over from the defaults; the old file is kept")),
            sec(N_("Updates")),
            table("channel"),
            table("checkupdates"),
            ("update", N_("Updates"), (_("%s available") % self.app.update_tag) if self.app.update_tag
             else "v" + rommlib.VERSION_LABEL,
             (_("Download, check and install %s") % self.app.update_tag) if self.app.update_tag
             else _("Check GitHub for a newer build") if cfg["update_channel"] == "nightly"
             else _("Check GitHub for a newer release")),
            ("whatsnew", N_("What's new in this version"), _("Open"), _("The release notes of v%s") % rommlib.VERSION_LABEL),
        ] + ([("rollback", N_("Go back to the previous version"), "v" + self.prev, _("Undo the last update"))]
             if self.prev else [])

    def pair(self):
        """Settings, Pair with RomM: type RomM's short code, get the token."""
        app, cfg = self.app, self.app.cfg
        if not (cfg["url"] or "").strip():
            app.toast(_("Set the server address first, then pair"), theme.AMBER)
            return
        app.push(TextInputScreen(app, _("Pairing code from RomM"), "", lambda v: server.pair(app, v), mode="code",
                                 primary=_("Pair"), help=field_help("pair")))

    @staticmethod
    def section(title):
        """A section's header row: its title stays English (SECTIONS is keyed by it); drawing translates it."""
        return ("§", title, "", "")

    # generic rows that need something this box may lack: (is it here?, the toast when it isn't)
    NEEDS = {
        "chd": (lambda: rommlib.chdman_supported(), N_("chdman isn't on this system, or doesn't run")),
        "squashfs": (lambda: rommlib.squashfs_supported(), N_("mksquashfs isn't on this system")),
        "z3ds": (lambda: rommlib.z3ds_supported(), N_("libzstd isn't on this system")),
        "nszblock": (lambda: rommlib.nsz_supported(), N_("libzstd isn't on this system")),
    }
    # a choice row's value text, from the whole config
    SHOW = {
        "hours": lambda cfg: rommlib.hours_label(cfg["download_hours"]),
        "keepfree": lambda cfg: "%d GB" % float(cfg["keep_free_gb"]) if cfg["keep_free_gb"] else _("Nothing (fill the disk)"),
        "speedall": lambda cfg: "%g MB/s" % float(cfg["download_speed"]) if cfg["download_speed"] else _("No limit"),
        "speed": lambda cfg: "%g MB/s" % float(cfg["speed_while_playing"]) if cfg["speed_while_playing"] else _("No limit"),
        "language": lambda cfg: rommlib.LANGUAGE_NAMES.get(cfg["language"], "English"),     # each in its own language
        "soundstyle": lambda cfg: _v(SOUND_STYLES.get(cfg["sound_style"], SOUND_STYLES["classic"])[0]),
        "sounds": lambda cfg: {"quiet": _("Quiet"), "off": switch_value("off")}.get(cfg["sounds"],
                                                                                   switch_value("on")),
        "popupsounds": lambda cfg: {"quiet": _("Quiet"), "off": switch_value("off")}.get(cfg["popup_sounds"],
                                                                                        switch_value("on")),
        "textsize": lambda cfg: {"large": _("Large"), "xlarge": _("Extra large")}.get(cfg["text_size"], _("Default")),
        "colllook": lambda cfg: {"covers": _("Covers"), "list": _("List")}.get(cfg["collections_look"], _("Cards")),
        "gamelook": lambda cfg: gg_look_label(cfg["game_look"]),
        "homecolls": lambda cfg: _("Favourites first") if cfg["home_collections"] == "favourites" else _("Recently opened"),
        "maxfps": lambda cfg: "%d fps" % cfg["max_fps"] if cfg["max_fps"] else _("No limit"),
        "framecounter": lambda cfg: {"fps": _("Frames"), "profiler": _("Details")}.get(cfg["frame_counter"],
                                                                                    switch_value("off")),
        "channel": lambda cfg: _("Nightly") if cfg["update_channel"] == "nightly" else _("Stable"),
        "cachelimit": lambda cfg: (rommlib.human_size(rommlib.cache_limit_bytes(cfg))
                                   if rommlib.cache_limit_bytes(cfg) else _("No limit")),
        "esimage": lambda cfg: _("Box art") if cfg["es_image"] == "boxart" else _("Screenshot"),
        "esvideo": lambda cfg: (_("Up to %d MB") % (rommlib.es_video_max(cfg) >> 20)) if rommlib.es_video_max(cfg)
        else switch_value("off"),
    }

    def _wake(self, app):
        with app.downloader.cv:
            app.downloader.cv.notify_all()

    def _sounds(self, app):
        app.sfx.set_level(app.cfg["sounds"])
        app.sfx.play("toggle")

    def _sound_style(self, app):
        app.sfx.set_style(app.cfg["sound_style"])
        app.sfx.play("ok")                        # how it sounds now

    def _popup_sounds(self, app):
        app.sfx.set_popup_level(app.cfg["popup_sounds"])
        app.sfx.play("done", popup=True)        # how a popup will sound now

    def _cache_limit(self, app):
        lim = rommlib.cache_limit_bytes(app.cfg)
        app.api.cache_limit = lim
        if lim:
            app.bg(lambda: rommlib.prune_cache(lim), lambda r: self._measure_cache(), lambda e: None)

    def _check_updates(self, app):
        """Daily check back on: check now, not at the next start. Off: forget what it found."""
        if app.cfg["check_updates"]:
            self._update_channel(app)
        else:
            app.update_tag = None

    def _update_channel(self, app):
        """A new channel: forget what the old one offered and ask GitHub again."""
        app.update_tag = None

        def found(tag):
            app.update_tag = tag
            if tag:
                app.toast(_("%s is available") % tag, theme.BLUE)
        app.bg(lambda: rommlib.newer_release(dict(app.cfg, check_updates=True), force=True), found,
               lambda e: None)

    # what a change to a generic row sets off, by name (rommlib.Setting.effects): (screen, app)
    EFFECTS = {
        "downloader": lambda screen, app: setattr(app.downloader, "cfg", app.cfg),
        "wake": _wake,
        "sounds": _sounds,
        "popup_sounds": _popup_sounds,
        "sound_style": _sound_style,
        "cache_limit": _cache_limit,
        "update_channel": _update_channel,
        "check_updates": _check_updates,
        "switch_keys": lambda screen, app: app.sync_switch_keys(asked=True),
        "remote_install": lambda screen, app: app.remote_changed(),
        "remote_background": lambda screen, app: app.remote_background_changed(),
        # off: what was seen is forgotten now, so turning it on again sends nothing from before
        "play_sync": lambda screen, app: app.play_sync_now() if app.cfg["play_sync"] else app.aside(rommlib.play_forget),
        "backup_saves": lambda screen, app: app.backup_now() if app.cfg["backup_saves"] else app.aside(rommlib.backup_forget),
        "send_screenshots": lambda screen, app: app.shots_now() if app.cfg["send_screenshots"] else app.aside(rommlib.shots_forget),
        "language": lambda screen, app: rommlib.set_language(app.cfg["language"]),
        "text_size": lambda screen, app: app.apply_text_size(),
        "gpu": lambda screen, app: gpu_works(),      # on again after it failed: try it again
    }

    def _available(self, st):
        need = self.NEEDS.get(st.row)
        return need is None or self.app.look(("needs", st.row), need[0])

    def _value(self, st):
        """A generic row's value text."""
        if not self._available(st):
            return switch_value("na")
        if st.kind == "choice":
            return self.SHOW[st.row](self.app.cfg)
        return switch_value("on" if self.app.cfg[st.key] else "off")

    STYLES = ["auto", "xbox", "playstation", "nintendo"]
    SPEEDS = rommlib.SPEEDS                   # MB/s, 0 = no limit
    THEME_CYCLE = list(THEMES)                       # what left and right cycle through
    LOW_MEMORY = ["auto", True, False]

    def _theme_value(self):
        cfg = self.app.cfg
        chosen = _v(THEMES.get(cfg["theme"], THEMES["default"])[0])
        now = self.app.theme_key()
        if now != cfg["theme"] and now in THEMES:              # matched to the controller
            return _("%(chosen)s (now %(now)s)") % {"chosen": chosen, "now": _v(THEMES[now][0])}
        return chosen

    def _style_value(self):
        want = self.app.cfg["button_style"] or "auto"
        if want == "auto":
            return _("Auto (%s)") % _v(STYLE_NAMES[style_from_names(self.app.input.names())])
        return _v(STYLE_NAMES.get(want, want))

    def sections(self):
        """[(header index, title, [row indexes])] of items()."""
        return self.app.once(("sections", id(self)), self._sections)

    def _sections(self):
        out = []
        for i, it in enumerate(self.items()):
            if it[0] == "§":
                out.append((i, it[1], []))
            else:
                out[-1][2].append(i)
        return out

    def current(self):
        """The open section (header index, title, row indexes), or None on the hub."""
        items = self.items()
        self.sel = max(0, min(self.sel, len(items) - 1))
        if items[self.sel][0] == "§":
            return None
        return next(sec for sec in self.sections() if self.sel in sec[2])

    def crumbs(self):
        sec = self.current()
        return [_("Settings")] + ([_v(sec[1])] if sec else [])

    def nav_key(self):
        sec = self.current()
        return sec and sec[0]

    ACTIONS = ("url", "token", "pair", "pairqr", "test", "profile", "cache", "update", "rollback", "bios", "credits", "docs", "whatsnew",
               "fillinfo", "backupall")
    STEPLESS = ACTIONS + ("resetcfg",)        # rows left/right don't step through
    OPENS = ("bios", "credits", "docs", "whatsnew", "fillinfo")
    ACTIONS = OPENS + ("pair", "pairqr", "resetcfg", "test", "profile", "backupall")     # rows that do something: no "Now:" state to show

    def hints(self):
        if self.current() is None:
            return [("A", _("Open")), ("B", _("Back"))]
        key = self.items()[self.sel][0]
        jump = []           # (LB RB: the section tabs, whose row shows the glyphs, as on every screen with tabs)
        if key in self.STEPLESS:
            return [("A", _("Open") if key in self.OPENS else _("Select"))] + jump + [("B", _("Back"))]
        if key == "theme":
            return [("A", _("All themes")), ("LEFT RIGHT", _("Choose"))] + jump + [("B", _("Back"))]
        return [("A", _("Change")), ("LEFT RIGHT", _("Choose"))] + jump + [("B", _("Back"))]

    def selectable(self):
        """The rows the cursor moves over: the sections on the hub, the open section's rows."""
        sec = self.current()
        return [h for h, _, _ in self.sections()] if sec is None else sec[2]

    def open_section(self, header):
        """Onto a section's first row (its own screen); None: back to the hub."""
        self.sel = self.current()[0] if header is None else sec_rows(self.sections(), header)[0]
        self.scroll, self.tapped = 0, None

    tapped = None                  # the row a tap picked: drawing doesn't scroll it away

    def tap_now(self, i, a="ok"):
        """Touch: act on the row at once ("left" on the left of a value steps back)."""
        self.sel = self.tapped = i
        self.action(a)

    def action(self, a):
        with self.app.framed():                    # (its rows, made once for all that asks)
            idx, sec = self.selectable(), self.current()
        if a in ("up", "down"):
            self.tapped = None
            self.sel = idx[(idx.index(self.sel) + (1 if a == "down" else -1)) % len(idx)]
        elif a in ("l1", "r1"):
            if sec:                               # the previous or next section, round the ring
                heads = [h for h, _, _ in self.sections()]
                self.open_section(heads[(heads.index(sec[0]) + (1 if a == "r1" else -1)) % len(heads)])
        elif a == "back":
            if sec:
                self.open_section(None)
            else:
                self.app.pop()
        elif a in ("ok", "left", "right"):
            key = self.items()[self.sel][0]
            app, cfg = self.app, self.app.cfg
            if key == "§":
                if a == "ok":
                    self.open_section(self.sel)
            elif key == "url" and a == "ok":
                cur = cfg["url"] or "https://"
                if rommlib.url_has_userinfo(cur):
                    cur = "https://"          # never pre-fill an embedded password
                app.push(TextInputScreen(app, _("Server address"), cur, lambda v: server.save_url(app, v),
                                         context="url", help=field_help("url")))
            elif key == "token" and a == "ok":
                app.push(TextInputScreen(app, _("API token"), cfg["token"] or "",
                                         lambda v: server.save_token(app, v), secret=True, context="token",
                                         help=field_help("token")))
            elif key == "pair" and a == "ok":
                self.pair()
            elif key == "pairqr" and a == "ok":
                if not (cfg["url"] or "").strip():
                    app.toast(_("Set the server address first, then pair"), theme.AMBER)
                else:
                    app.push(DevicePairScreen(app))
            elif key == "tls":
                server.step_verify(app, -1 if a == "left" else 1)
            elif key == "test" and a == "ok":
                app.toast(_("Testing…"))
                server.check_server(app, cfg["url"],
                                    lambda p, v: (app.toast(_n("Connected to %(server)s: %(n)d platform on the server",
                                                               "Connected to %(server)s: %(n)d platforms on the server", len(p))
                                                            % {"server": rommlib.romm_label(v), "n": len(p)}, theme.GREEN),
                                                  # RomM is back: the header and Home stop saying Offline
                                                  app.status != "Online" and app.load_platforms()),
                                    lambda e: app.toast(str(e), theme.RED))
            elif key in SETTING_ROW and SETTING_ROW[key].kind == "onoff":
                st = SETTING_ROW[key]
                if not self._available(st):
                    app.toast(_v(self.NEEDS[key][1]), theme.AMBER)
                else:
                    cfg[st.key] = not cfg[st.key]
                    app.apply_config()
                    for e in st.effects:
                        self.EFFECTS[e](self, app)
            elif key in SETTING_ROW and SETTING_ROW[key].kind == "choice":
                st = SETTING_ROW[key]
                opts, cur = list(st.choices), cfg[st.key]
                i = opts.index(cur) if cur in opts else opts.index(st.default)
                cfg[st.key] = opts[(i + (-1 if a == "left" else 1)) % len(opts)]
                app.apply_config()
                for e in st.effects:
                    self.EFFECTS[e](self, app)
            elif key == "profile" and a == "ok":
                if app.perf.record():
                    app.toast(_("Recording for 10 seconds: go to what's slow and use it"))
            elif key == "style":
                cur = cfg["button_style"] or "auto"
                i = self.STYLES.index(cur) if cur in self.STYLES else 0
                cfg["button_style"] = self.STYLES[(i + (-1 if a == "left" else 1)) % len(self.STYLES)]
                app.apply_config()
            elif key == "swap":
                cfg["swap_ab"] = not cfg["swap_ab"]
                app.apply_config()
                app.toast(_("Confirm is now the east button") if cfg["swap_ab"] else _("Confirm is now the south button"))
            elif key == "theme" and a == "ok":
                app.push(ThemePickerScreen(app))    # every theme as a card, previewed live
            elif key == "theme":
                keys = self.THEME_CYCLE
                cur = cfg["theme"] if cfg["theme"] in keys else "default"
                cfg["theme"] = keys[(keys.index(cur) + (-1 if a == "left" else 1)) % len(keys)]
                app.apply_config()                  # repaints in the new colours on the next frame
                app.sfx.play("toggle")
            elif key == "chdthreads":
                n = rommlib.cpu_threads()
                opts = ["auto"] + list(range(1, n + 1))
                cur = cfg["chd_threads"]
                cur = cur if cur in opts else "auto"
                cfg["chd_threads"] = opts[(opts.index(cur) + (-1 if a == "left" else 1)) % len(opts)]
                app.apply_config()
            elif key == "chdlowmem":
                opts, cur = self.LOW_MEMORY, cfg["chd_low_memory"]
                i = opts.index(cur) if isinstance(cur, bool) else 0
                cfg["chd_low_memory"] = opts[(i + (-1 if a == "left" else 1)) % len(opts)]
                app.apply_config()
            elif key in self.TOOL_TEXT or key == "ps4pkg":
                self._toggle_tool("ps4_pkg" if key == "ps4pkg" else key)
            elif key == "ps3decrypt":
                self._toggle_ps3_decrypt()
            elif key == "credits" and a == "ok":
                app.push(CreditsScreen(app))
            elif key == "docs" and a == "ok":
                app.push(DocsScreen(app))
            elif key == "whatsnew" and a == "ok":
                app.push(WhatsNewScreen(app))
            elif key == "resetcfg" and a == "ok":
                app.modal = Confirm(app, _("Reset all settings?"),
                                    _("Every setting goes back to its default, including the server address and "
                                      "token. The current settings file is kept beside it."),
                                    _("Reset settings"), app.reset_config, danger=True)
            elif key == "arcade":
                pm = dict(cfg["platform_map"] or {})
                cur = pm.get("arcade") or rommlib.PLATFORM_MAP["arcade"]
                pm["arcade"] = "mame" if cur == "fbneo" else "fbneo"
                cfg["platform_map"] = pm
                app.apply_config(reconnect=True)
            elif key == "update" and a == "ok":
                if app.update_tag:
                    tag = app.update_tag
                    app.modal = Confirm(app, _("Update to %s?") % tag,
                                        _("Downloads and checks it, then restarts %(app)s to install it. Downloads pause "
                                          "and carry on after; a disc being compressed starts over. v%(version)s is kept so "
                                          "you can go back.")
                                        % {"app": APP_NAME, "version": rommlib.VERSION_LABEL},
                                        _("Update and restart"), lambda: self._do_update())
                else:
                    app.toast(_("Checking GitHub…"))

                    def checked(tag):
                        app.update_tag = tag
                        app.toast((_("%s is available") % tag) if tag else
                                  _("You have the latest version (v%s)") % rommlib.VERSION_LABEL,
                                  theme.BLUE if tag else theme.GREEN)
                    app.bg(lambda: rommlib.newer_release(dict(cfg, check_updates=True), force=True, strict=True),
                           checked, lambda e: app.toast(str(e), theme.RED))
            elif key == "rollback" and a == "ok":
                app.modal = Confirm(app, _("Go back to v%s?") % self.prev,
                                    _("Swaps v%(old)s back in (v%(version)s is kept so you can undo this), then restarts %(app)s: "
                                      "downloads in progress pause and carry on when it's back.")
                                    % {"old": self.prev, "version": rommlib.VERSION_LABEL, "app": APP_NAME},
                                    _("Go back and restart"), lambda: self._swap(None, rommlib.rollback), danger=True)
            elif key == "bios" and a == "ok":
                app.push(BiosScreen(app))
            elif key == "fillinfo" and a == "ok":
                InfoDialog.start_all(app)
            elif key == "backupall" and a == "ok":
                self.backup_all()
            elif key == "cache" and a == "ok":
                shutil.rmtree(rommlib.COVER_CACHE, ignore_errors=True)
                app.forget_covers()
                self.cache_bytes = 0
                app.toast(_("Cover cache cleared"), theme.GREEN)
        else:
            super().action(a)

    def backup_all(self):
        """Back up all saves now: how many first, and what RomM makes of it."""
        app = self.app
        if not app.cfg["backup_saves"]:
            app.toast(_("Turn on Back up my saves to RomM first"), theme.AMBER)
            return

        def ask(n):
            if not n:
                app.toast(_("Nothing to back up: RomM has this box's saves"), theme.GREEN)
                return
            app.modal = Confirm(app, _n("Back up {n:,} save to RomM?", "Back up {n:,} saves to RomM?", n).format(n=n),
                                _("Each goes to your RomM as a new version; nothing there is replaced. RomM will show "
                                  "these games as played today."),
                                _("Back up"), lambda: app.backup_now(everything=True))
        app.bg(lambda: rommlib.backup_waiting(app.library), ask, lambda e: app.toast(str(e), theme.RED))

    # switches whose converter needs a tool downloaded (Converter.tool): what they say (marked here,
    # translated where it's said)
    TOOL_TEXT = {
        "rvz": {"cpu": N_("dolphin-tool is built for x86_64 and 64-bit ARM boxes only"),
                "busy": N_("dolphin-tool is still downloading"),
                "off": N_("GameCube and Wii conversion off (dolphin-tool stays installed)"),
                "on": N_("GameCube and Wii games will be converted to RVZ"),
                "title": N_("Download dolphin-tool?"),
                "body": N_("RVZ needs Dolphin's dolphin-tool {version}{size}, built from the Dolphin Batocera uses "
                           "(GPL-2.0-or-later) and checked by SHA-256 before use."),
                "start": N_("Downloading dolphin-tool…"),
                "fetching": N_("dolphin-tool, from RomM-o-Cera's GitHub releases"),
                "done": N_("dolphin-tool {version} installed: GameCube and Wii games convert to RVZ"),
                "failed": N_("dolphin-tool download failed ({error})")},
        "zar": {"cpu": N_("Xbox 360 emulation on Batocera is x86_64 only"),
                "busy": N_("The Xbox 360 tools are still downloading"),
                "off": N_("Xbox 360 conversion off (the tools stay installed)"),
                "on": N_("Xbox 360 games will be converted to .zar"),
                "title": N_("Download the Xbox 360 tools?"),
                "body": N_("Converting to .zar needs extract-xiso and zarchive{size}, built from their published "
                           "source and checked by SHA-256 before use. A .zar keeps the game's files, not the whole disc."),
                "start": N_("Downloading the Xbox 360 tools…"),
                "fetching": N_("extract-xiso and zarchive, from RomM-o-Cera's GitHub releases"),
                "done": N_("Xbox 360 tools installed: Xbox 360 games convert to .zar"),
                "failed": N_("Xbox 360 tools download failed ({error})")},
        "wux": {"cpu": N_("wuatool is built for x86_64 and 64-bit ARM boxes only"),
                "busy": N_("wuatool is still downloading"),
                "off": N_("Wii U to .wux off (wuatool stays installed)"),
                "on": N_("Wii U disc images will be compressed to .wux"),
                "title": N_("Download wuatool?"),
                "body": N_("Compressing to .wux needs wuatool {version}{size}: Cemu's disc code and ZArchive "
                           "(MPL-2.0), checked by SHA-256 before use. A .wux is lossless and needs no keys."),
                "start": N_("Downloading wuatool…"),
                "fetching": N_("wuatool, from RomM-o-Cera's GitHub releases"),
                "done": N_("wuatool {version} installed: Wii U disc images compress to .wux"),
                "failed": N_("wuatool download failed ({error})")},
        "wua": {"cpu": N_("wuatool is built for x86_64 and 64-bit ARM boxes only"),
                "busy": N_("wuatool is still downloading"),
                "off": N_("Decrypt Wii U discs off (wuatool stays installed)"),
                "on": N_("Wii U discs with their key will become .wua"),
                "title": N_("Download wuatool?"),
                "body": N_("Decrypting needs wuatool {version}{size}: Cemu's disc code and ZArchive (MPL-2.0), checked "
                           "by SHA-256 before use. Each disc needs its key (games you own); a .wua holds the game, not "
                           "the whole disc."),
                "start": N_("Downloading wuatool…"),
                "fetching": N_("wuatool, from RomM-o-Cera's GitHub releases"),
                "done": N_("wuatool {version} installed: Wii U discs with their key become .wua"),
                "failed": N_("wuatool download failed ({error})")},
        "ps4_pkg": {"cpu": N_("Orbis is made for x86_64 and 64-bit ARM boxes only"),
                    "busy": N_("Orbis is still downloading"),
                    "off": N_("PS4 packages stay as they are (Orbis stays installed)"),
                    "on": N_("PS4 packages will be unpacked into game folders"),
                    "title": N_("Download Orbis?"),
                    "body": N_("Orbis {version}{size} is a separate project, not part of RomM-o-Cera. It comes from its own page, "
                               "github.com/Antti/orbis. For homebrew and unlocked dumps of games you own; "
                               "PlayStation Store packages can't be unpacked."),
                    "start": N_("Downloading Orbis…"),
                    "fetching": N_("Orbis, from its own GitHub page"),
                    "done": N_("Orbis {version} installed. For packages already here, use Compress games"),
                    "failed": N_("Orbis download failed ({error})")},
    }

    def _toggle_tool(self, key):
        """Turn a converter on or off; the first time on, download its tool (asked first)."""
        app, cfg = self.app, self.app.cfg
        spec, say = tool_for(key), {k: _v(v) for k, v in self.TOOL_TEXT[key].items()}
        busy = spec.setting + "_busy"             # per tool: Wii U's two switches share wuatool
        if not spec.supported():
            app.toast(spec.unfit() or say["cpu"], theme.AMBER)
            return
        if getattr(app, busy, False):
            app.toast(say["busy"])
            return
        if spec.installed():
            cfg[key] = not cfg[key]
            app.apply_config()
            app.downloader.cfg = cfg
            if cfg[key]:
                app.toast(say["on"], theme.GREEN)
                self._after_tool_on(key)
            else:
                app.toast(say["off"])
            return
        t = spec.pin

        def install():
            def prog(got, total):
                setattr(app, spec.setting + "_progress", (got / total) if total else None)
            try:
                return rommlib.install_tool(spec, prog)
            finally:
                setattr(app, busy, False)

        def done(paths):
            cfg[key] = True
            app.apply_config()
            app.downloader.cfg = cfg
            app.toast(say["done"].format(version=t["version"]), theme.GREEN)
            self._after_tool_on(key)
            if rommlib.conversions_pending():
                app.spawn_helper("rb_chd.py")       # the conversions queued while it was coming

        def failed(e):
            app.toast(str(e) if isinstance(e, rommlib.RommError) else say["failed"].format(error=e.__class__.__name__),
                      theme.RED)
        size = (" (%s)" % human_size(t["size"])) if t.get("size") else ""
        app.modal = Confirm(app, say["title"], say["body"].format(version=t["version"], size=size), _("Download"),
                            lambda: start())

        def start():
            if getattr(app, busy, False):            # the app started fetching it meanwhile
                app.toast(say["busy"])
                return
            setattr(app, busy, True)                 # before the thread: never two installs at once
            app.toast(say["start"])
            app.bg(install, done, failed)

    def _after_tool_on(self, key):
        """Wii U: copy the disc keys in RomM's Wii U firmware (if any) into bios/wiiukeys, and the
        ones for discs here into Cemu's keys.txt."""
        if key != "wua":
            return
        app = self.app
        pid = next((p["id"] for p in app.platforms if p.get("_system") == "wiiu"), None)

        def done(n):
            if n:
                app.toast(_n("{:,} Wii U disc key ready", "{:,} Wii U disc keys ready", n).format(n), theme.GREEN)
            else:
                app.toast(_("No Wii U disc keys yet: put the keys for discs you own in Cemu's keys.txt "
                            "(bios/cemu) or bios/wiiukeys, or add them to RomM's Wii U firmware"), theme.AMBER)
        app.bg(lambda: rommlib.wiiu_keys_for_box(app.api, [pid] if pid else [], force=True),
               done, lambda e: (app.toast(str(e), theme.RED), done(len(rommlib.wiiu_keys()))))

    def _toggle_ps3_decrypt(self):
        """On: copy the disc keys in RomM's PS3 firmware (if any) into bios/ps3keys."""
        app, cfg = self.app, self.app.cfg
        if not rommlib.ps3_decrypt_supported():
            app.toast(_("Python's cryptography module isn't on this system"), theme.AMBER)
            return
        cfg["ps3_decrypt"] = not cfg["ps3_decrypt"]
        app.apply_config()
        app.downloader.cfg = cfg
        if not cfg["ps3_decrypt"]:
            return
        pid = next((p["id"] for p in app.platforms if p.get("_system") == "ps3"), None)

        def done(n):
            if n:
                app.toast(_n("{:,} disc key ready in bios/ps3keys", "{:,} disc keys ready in bios/ps3keys", n).format(n),
                          theme.GREEN)
            else:
                app.toast(_("No disc keys yet: put the keys for games you own in bios/ps3keys, or add "
                            "them to RomM's PS3 firmware"), theme.AMBER)
        app.bg(lambda: rommlib.fetch_ps3_keys(app.api, pid) if pid and app.api else len(rommlib.ps3_keys()),
               done, lambda e: (app.toast(str(e), theme.RED), done(len(rommlib.ps3_keys()))))

    def _do_update(self):
        tag = self.app.update_tag
        self._swap(lambda: rommlib.stage_release(rommlib.release_info(tag)), rommlib.install_staged)

    def _swap(self, prepare, install):
        """Update (prepare = download and check, while everything still runs)
        or go back, then close: downloads pause (kept in the queue), the
        background helpers stop, the app folder is swapped and the app closes,
        to start again as the version now in the folder.
        Nothing of the old version is left running beside the new files."""
        app = self.app
        if getattr(app, "updating", False):
            app.toast(_("An update is already running"))
            return
        app.updating = True
        closing = []

        def close(staged=None):
            closing.append(True)
            app.toast(_("Closing %s to install…") % APP_NAME)
            app.downloader.pause_all()

            def run():
                # a transfer or an unpack stops within a second or so (an unpack rolls
                # back: it's unpacked into a private folder); a game whose files are
                # being moved into place is let finish that, a few seconds at most
                start = time.monotonic()
                while True:
                    busy = [j for j in list(app.downloader.jobs) if j.state in UPDATE_WAITS]
                    moving = app.downloader.moving_jobs()
                    waited = time.monotonic() - start
                    if not busy or waited >= (rommlib.MOVE_WAIT if moving else 15):
                        break
                    time.sleep(0.2)
                rommlib.stop_helpers()
                # installed.json and the download queue whole, their change logs folded in: the
                # release that starts next may be one from before the logs (going back)
                for fold in (rommlib.fold_changes, app.downloader.fold_log):
                    try:
                        fold()
                    except Exception as e:
                        rommlib.log("UPDATE fold before the swap: %r" % e)
                return install(staged) if staged is not None else install()
            app.bg(run, done, err)

        def done(ver):
            # on_exit starts no helpers: all of it resumes when it's back. Once the app has closed, its
            # own process becomes the new version (rommbrowser.pygame: startup.restart_in_place)
            app.updated = ver or "?"                # (its version couldn't be read: swapped all the same)
            app._quit()

        def err(e):
            app.updating = False
            if app.live:
                app.downloader.save_aside()         # (fold_log ended it)
            msg = str(e) if isinstance(e, (rommlib.UpdateError, rommlib.RommError)) else \
                _("Update failed (%s)") % e.__class__.__name__
            app.toast(_("%s; downloads are paused (Activity, {X} Actions resumes)") % msg if closing else msg, theme.RED)
        if prepare:
            app.toast(_("Downloading and checking the update…"))
            app.bg(prepare, close, err)
        else:
            close()

    # the List look (rbui/widgets/rows.py): no hero; rows at the left, the column beside them says more
    ROW_X, ROW_W = rows.M, 712                     # the rows: x 48 to 760
    TOP, BOTTOM = rows.TOP, rows.BOTTOM            # the hub's rows from 81; content ends at 662
    TABS_Y = 83                                    # a section's tab row
    TAB_WINDOW = 5                                 # sections shown as tabs at once, around the open one
    SIDE = pygame.Rect(rows.SIDE_X, rows.TOP, W - rows.M - rows.SIDE_X, rows.BOTTOM - rows.TOP)   # x 800-1232
    PANEL = SIDE                                   # (older name: the column beside the rows)

    def headline(self, title, rows):
        """What the hub says beside a section: its key row's value, or how many switches are on."""
        items = self.items()
        row = self.SECTIONS[title][1]
        if row == "update" and self.app.update_tag:      # a nightly's tag is long: just that there is one
            return _("Update available")
        if row is not None:                              # "": nothing to say (Help's rows only open things)
            return next((it[2] for it in items if it[0] == row), "")
        states = [items[i][2].state for i in rows if getattr(items[i][2], "state", None)]   # the switches (SwitchValue)
        return _("%(on)d of %(total)d on") % {"on": states.count("on"), "total": len(states)}

    def draw(self, c):
        self.draw_rows(c, self.items())

    def rows_top(self, hub):
        """The first row's top: under the app bar on the hub, under the tab row in a section."""
        return self.TOP if hub else self.TABS_Y + tab_row_height(self.f) + 14

    def draw_tabs(self, c, sec):
        """A section's tab row: a window of TAB_WINDOW sections around the open one; LB RB go round
        them all (the ring), a tap opens one."""
        heads = self.sections()
        k = next(i for i, (h, _t, _r) in enumerate(heads) if h == sec[0])
        n = min(self.TAB_WINDOW, len(heads))
        first = max(0, min(k - n // 2, len(heads) - n))
        tabs = [(h, _v(t), "") for h, t, _r in heads[first:first + n]]
        tab_row(c, self.f, self.TABS_Y, tabs, sec[0], app=self.app, on_tap=self.open_section)

    def draw_rows(self, c, items):
        sec = self.current()
        hub = sec is None
        shown = [h for h, _, _ in self.sections()] if hub else sec[2]
        if not hub:
            self.draw_tabs(c, sec)
        top = self.rows_top(hub)
        hs = {i: self.row_height(items, i, hub) for i in shown}
        ys, y = {}, 0                                  # layout in list space
        for i in shown:
            ys[i] = y
            y += hs[i] + rows.ROW_GAP
        total, view = y - rows.ROW_GAP, self.BOTTOM - top
        box_h = hs[self.sel]
        if self.tapped == self.sel and -2 <= ys[self.sel] - self.scroll <= view - box_h:
            pass                               # a tapped row stays under the finger
        elif ys[self.sel] < self.scroll:
            self.scroll = ys[self.sel]
        elif ys[self.sel] + box_h > self.scroll + view:
            need = ys[self.sel] + box_h - view
            self.scroll = min(y for y in ys.values() if y >= need)     # start on a whole row
        # the end: a whole row at the top (the list's foot may then sit above the bottom)
        end = min(y for y in ys.values() if y >= total - view) if total > view else 0
        self.scroll = max(0, min(self.scroll, end))
        clip = c.get_clip()
        c.set_clip(pygame.Rect(S(self.ROW_X - 8), S(top - 6), S(self.ROW_W + 16), S(view + 12)))
        last = None
        for i in shown:
            y = top + ys[i] - self.scroll
            if y < top - 2 or y + hs[i] > self.BOTTOM + 1:
                continue                              # whole rows only
            if i == self.sel:
                last = (i, y)                         # the focused row: drawn last, its ring over its neighbours
                continue
            self.draw_row(c, items, i, y, hs[i], hub, False)
        if last:
            self.draw_row(c, items, last[0], last[1], hs[last[0]], hub, True)
        c.set_clip(clip)
        if total > view:
            scrollbar(c, (self.ROW_X + self.ROW_W + 14, top, 4, view), view / total,
                      self.scroll / max(1, total - view))
        if hub:
            self.draw_hub_side(c)
        else:
            self.draw_help_side(c, top)

    def row_words(self, items, i, hub):
        """(name, grey line, value) a row shows: on the hub, the section's line and state."""
        key, label, value, sub = items[i]
        if hub:
            return _v(label), _v(self.SECTIONS[label][0]), self.headline(label, sec_rows(self.sections(), i))
        return _v(label), sub, value

    def row_height(self, items, i, hub):
        name, sub, value = self.row_words(items, i, hub)
        key = items[i][0]
        return rows.row_height(self.f, self.ROW_W, name, sub, value, chevron=hub,
                               steps=not hub and key not in self.STEPLESS)

    def draw_row(self, c, items, i, y, box_h, hub, on):
        """One row: name, grey line and value (a section's state on the hub, with ›)."""
        key = items[i][0]
        label, sub, value = self.row_words(items, i, hub)
        r = pygame.Rect(self.ROW_X, y, self.ROW_W, box_h)
        self.app.hit(r, lambda i=i: self.tap_now(i))
        warn = key == "url" and plain_http(self.app.cfg)       # its grey line warns
        steps = not hub and key not in self.STEPLESS
        vcol = theme.ACCENT_HI if not hub and key in self.ACTIONS else None
        vr = rows.spot_row(c, self.f, r, label, sub, value, on, chevron=hub, steps=steps,
                           sub_color=theme.AMBER if warn else None, value_color=vcol, slot="settings",
                           name_font=self.f.h3 if hub else None)      # (a section: a step heavier than its line)
        if steps and value:                       # a tap left of the value's middle steps back
            bx = min(vr.left - 28, vr.centerx - 60)
            self.app.hit((bx, y, vr.centerx - bx, box_h), lambda i=i: self.tap_now(i, "left"))

    def draw_about(self, c, x, x1, bottom):
        """The app's own box at the foot of the column: name, version, the project, the state, how to exit."""
        f = self.f
        step = T(26)
        a = bottom - (f.h3.get_height() / theme.K + 6 + 4 * step)
        hline(c, theme.LINE, (x, a - 16), (x1, a - 16))
        text(c, f.h3, APP_NAME, (x, a), theme.TEXT)
        y = a + f.h3.get_height() / theme.K + 6
        made = day(rommlib.version_date()[1])   # a nightly's: the day it was built
        ver = _("v%(version)s · %(date)s · by %(author)s") % {"version": rommlib.VERSION_LABEL, "date": made, "author": rommlib.AUTHOR}
        if measure(f.small, ver) > x1 - x:                     # a nightly's long label: the author gives way
            ver = "v%s · %s" % (rommlib.VERSION_LABEL, made)
        text(c, f.small, ver, (x, y), theme.TEXT, maxw=x1 - x)
        upd = (_("%s is out: Updates installs it.") % self.app.update_tag) if self.app.update_tag else \
            rommlib.PROJECT_URL.replace("https://", "")
        text(c, f.small, upd, (x, y + step), theme.BLUE if self.app.update_tag else theme.DIM, maxw=x1 - x)
        n = len(self.app.platforms)
        fit_line(c, _n("%(status)s · %(n)d platform", "%(status)s · %(n)d platforms", n) % {"status": self.app.error or self.app.status_label(), "n": n},
                 (x, y + 2 * step), theme.DIM, x1 - x, (f.small, f.tiny), bg=theme.BG, slot=("about", "state"))
        rich_text(c, self.f, f.small, _("Alt+F4 exits") if pads.INPUT_MODE["kb"] else _("Hotkey + {START} exits"),
                  (x, y + 3 * step), theme.DIM)
        return a - 16

    def draw_hub_side(self, c):
        """Beside the hub: the focused section's name and each of its rows' current value, then the app's box."""
        items = self.items()
        head, title, rws = next(sec for sec in self.sections() if sec[0] == self.sel)
        p = self.SIDE
        x0, x1 = p.left, p.right
        rule = self.draw_about(c, x0, x1, p.bottom)
        y = side_title(c, self.f, x0, p.top + 2, x1 - x0, _v(title), font=self.f.h2) + 12
        rows.side_pairs(c, self.f, x0, x1, y, [(_v(items[i][1]), items[i][2]) for i in rws], rule - 16,
                        more=lambda left: _n("and %d more…", "and %d more…", left) % left)

    def default_value(self, key):
        """A generic row's default, as its value would say it ("On", "20 GB"); None for the rest."""
        st = SETTING_ROW.get(key)
        if st is None or st.kind not in ("onoff", "choice") or not self._available(st):
            return None
        if st.kind == "onoff":
            return switch_value("on" if st.default else "off")
        try:
            return self.SHOW[st.row](dict(self.app.cfg, **{st.key: st.default}))
        except (KeyError, TypeError, ValueError):
            return None

    def draw_help_side(self, c, top):
        """Beside a section's rows: the focused setting's name, its help in the lead style, its default."""
        items = self.items()
        key, label, value, sub = items[self.sel]
        p = self.SIDE
        x0, w = p.left, p.width
        y = side_title(c, self.f, x0, top + 4, w, _v(label)) + 14
        dv = self.default_value(key)
        foot = T(26) + 8 if dv is not None else 0
        qr = key == "docs"
        room = (4 * T(26) if qr else p.bottom - y - foot)
        y = rows.lead_help(c, self.f, (x0, y, w, room), _v(SETTING_HELP[key]) if key in SETTING_HELP else sub,
                           key=key, slot="settings-help")
        if qr:
            draw_qr(c, docs_qr(), pygame.Rect(x0, y + 14, w, p.bottom - y - 14))
        elif dv is not None:
            text(c, self.f.small, _("Default: %s") % dv, (x0 + 16, y + 10), theme.DIM, maxw=w - 16)


def sec_rows(sections, header):
    return next(rows for h, _, rows in sections if h == header)


def plain_http(cfg):
    """The server address is plain http://: the token travels unencrypted."""
    return (cfg["url"] or "").lower().startswith("http://")


# a text setting's help beside its keyboard, where {A} types and doesn't edit: its help without "{A} edits it."
FIELD_HELP = {
    "url": N_("Your RomM's address, e.g. https://romm.example.com. Plain http:// sends the token unencrypted."),
    # i18n: Profile and Client API Tokens are RomM's own names: write them as RomM's web page shows them in your language
    "token": N_("A RomM client API token with read access: in RomM, Profile, Client API Tokens."),
}


def field_help(key):
    """A text setting's help, beside its keyboard (where {A} types, not edits)."""
    return _v(FIELD_HELP.get(key) or SETTING_HELP[key])


# Settings rows for a config.json key take their name, grey line and help from rommlib.SETTINGS
SETTING_ROW = {s.row: s for s in rommlib.SETTINGS if s.row}
SETTING_HELP = dict({s.row: s.help for s in rommlib.SETTINGS if s.row}, **{
    # i18n: Profile, Client API Tokens and Pair device are RomM's own names: write them as RomM's web page shows them in your language
    "pair": N_("Sign in without typing the token: in RomM open Profile, Client API Tokens, press Pair device, and "
               "type the 8-character code here within a minute. Give each box its own token."),
    "pairqr": N_("Sign in without typing anything: the box shows a code, you scan it with your phone, sign in to "
                 "RomM and approve. RomM gives this box a token of its own, and can then send games to it from its "
                 "web page. It needs RomM 5.4 or newer."),
    "test": N_("Asks RomM for its platform list right now and says how many it found."),
    "arcade": N_("Where arcade games go: fbneo is forgiving about romset versions, mame needs exact sets."),
    "backupall": N_("Sends every save this box has for its games from RomM, also those from before backups were on. "
                    "RomM then shows these games as played today."),
    "resetcfg": N_("Puts every setting back to its default, server and token included. The old file is kept "
                   "as config.json.bad-…, so nothing is lost."),
    "profile": N_("Times every frame for 5 seconds, then notes for 5 more which parts of the app the time goes to. Go "
                  "to what's slow and use it meanwhile. The file goes to the profiles folder beside config.json: "
                  "it holds times and the app's own function names, nothing about your server or games."),
    "cache": N_("Deletes every cached cover; they download again as you browse."),
    "bios": N_("What each system needs, what's missing, and what your RomM can supply."),
    "credits": N_("The people and projects RomM-o-Cera is built on or downloads, and their licenses."),
    "docs": N_("Point your phone's camera at the code to open the documentation. {A} shows it bigger."),
    "update": N_("Checks GitHub for a newer version, then downloads it, checks it and restarts to install it. "
                 "Downloads pause meanwhile, and the current version is kept so you can go back."),
    "whatsnew": N_("This version's release notes from GitHub: what changed, in a minute's read."),
    "rollback": N_("Swaps the previous version back in and restarts the app. The current one is kept, so this can "
                   "be undone too."),
})
