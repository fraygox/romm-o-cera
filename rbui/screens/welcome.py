"""The first-run Welcome: the language, the server address, pairing with RomM, then the platform list.

Shown over Home when the box has no server or no token (or its token is turned away on the
first platform fetch); never on a box whose server and token come from the environment. The
steps on the left, the current one on the right with the shared keyboard. Everything it sets
goes through rbui.server, as Settings' rows do."""
import os
import urllib.parse

import pygame
import rommlib
from rbui import server, theme
from rommlib import tr as _, trv as _v, N_
from rbui.theme import T, W
from rbui.draw import (button_glyph, card, fit_line, hline, installed_mark, leading, marquee, measure, rich_text, rich_width,
                       join_lines, rrect, scroll_text, text, text_lines, wrap)
from rbui.screens.about import draw_qr
from rbui.screens.base import Screen
from rbui.screens.devicepair import BOTTOM, DevicePairFlow, pair_words, problem, TOP
from rbui.screens.home import PlatformScreen
from rbui.screens.settings import SettingsScreen
from rbui.widgets.chips import button_chip, button_chip_width, PILL_GAP, PILL_PAD, pill_row, step_dot
from rbui.widgets.keyboard import Keyboard, code_slots, text_field
from rbui.widgets.rows import lead_help, M, row_height, spot_row

LANGUAGE_STEP = -1          # the step before the address: the language (only when Welcome starts there)
# the steps on the left, LANGUAGE_STEP's first (marked here, translated where they're drawn)
STEPS = ((N_("Language"), ""),
         (N_("Server address"), N_("Where your RomM lives")),
         (N_("Pair with RomM"), N_("Scan a code, or type RomM's")),
         (N_("Pick a platform"), N_("Your library loads; browse or search")))
STEP_H, STEP_GAP = 64, 6
LANG_ROWS = 6              # the languages in two columns, this many down the first
LEFT = pygame.Rect(M, TOP, 372, BOTTOM - TOP)                  # the steps
RIGHT = pygame.Rect(468, TOP, W - M - 468, BOTTOM - TOP)       # the step at hand
LANG_H, LANG_GAP = 50, 6   # a language's row
TLS_LABELS = (N_("On"), N_("Off"), N_("CA bundle"))
TLS_MODES = ("on", "off", "ca")

# a certificate that didn't verify: why, and what to do (TlsRejected.why); shown through _v()
CERT_SAYS = {
    "self-signed": N_("It's self-signed, which is usual for a home server. If that's what you expect, turn "
                      "verification off or add your CA bundle under Advanced."),
    "unknown": N_("It's signed by an authority this box doesn't know, which is usual for a home-lab certificate. "
                  "If that's what you expect, turn verification off or add your CA bundle under Advanced."),
    "expired": N_("It has expired. Renew it on the server (or check this box's date and time), then try again."),
    "hostname": N_("It was made for a different name than this address. Type the name the certificate is for, "
                   "or turn verification off under Advanced."),
    "plain-http": N_("This address doesn't answer https at all: it looks like plain http. Go back and type the "
                     "address starting with http:// instead."),
    "other": N_("It couldn't be checked. For a self-signed or home-lab certificate, turn verification off or add "
                "your CA bundle under Advanced."),
}


def welcome_due(cfg):
    """Welcome at start: no server or no token, not put off before, not set by the environment."""
    if rommlib.env_configured() or rommlib.config_value(cfg, "welcome_seen") is True:
        return False
    return not ((cfg.get("url") or "").strip() and (cfg.get("token") or "").strip())


def welcome_on_rejected(app):
    """Welcome again when RomM turns the saved token away on the first platform fetch."""
    if rommlib.env_configured() or not (app.cfg.get("token") or "").strip():
        return False
    return not any(isinstance(s, WelcomeScreen) for s in app.stack)


class WelcomeScreen(Screen):
    """step LANGUAGE_STEP (-1) the language, 0 the address (view "keys", "advanced" or "cert"), 1 the
    pairing (pair_view "scan": a code to scan with a phone, the box becoming one of RomM's devices;
    "type": RomM's 8-character code, the only way before RomM 5.4), 2 the library loading, then Platforms. A first run starts at the language; one
    opened for a turned-away token starts at the address or the code."""
    setting_up = True        # the top bar says nothing of a connection while you set one up
    own_start = True

    def __init__(self, app, step=LANGUAGE_STEP, rejected=False):
        super().__init__(app)
        self.rejected = rejected    # here because RomM turned the saved token away: the code step says so
        self.step, self.view, self.back_to = step, "keys", "keys"
        self.asks_language = step == LANGUAGE_STEP      # B on the address goes back to it (else: Later)
        codes = rommlib.LANGUAGE_CODES
        self.lang_sel = codes.index(rommlib.language()) if rommlib.language() in codes else 0
        self.field = "url"
        cur = app.cfg["url"] or "https://"
        if rommlib.url_has_userinfo(cur):
            cur = "https://"                       # never pre-fill an embedded password
        self.url_kb = Keyboard("", self.connect, cur, context="url", y_key=None)
        self.token_kb = Keyboard("", self.connect, "", context="token", y_key=None)
        self.code_kb = Keyboard("", self.check_code, "", mode="code", maxlen=rommlib.PAIR_CODE_LEN,
                                on_change=self.code_changed)
        self.pair_view = "scan"
        self.pairing = DevicePairFlow(app, self.paired_as_device)
        self.pairing_for = None     # the address the code on screen was asked of
        self.label_keys()
        self.adv_sel = self.err_sel = 0
        self.cert = None            # TlsRejected.why while the certificate error shows
        self.busy = None            # what's being checked ("Connecting to …")
        self.done = False

    def label_keys(self):
        """The keyboards' big key, in the language now spoken (it changes on the first step)."""
        self.url_kb.primary = self.token_kb.primary = _("Connect")
        self.code_kb.primary = _("Check")

    def nav_key(self):
        keys = self.kb.nav_key() if self.text_entry else None
        return (self.step, self.view, self.pair_view, self.field, self.adv_sel, self.err_sel, self.lang_sel, keys)

    # ---- state
    @property
    def kb(self):
        if self.step == 1:
            return self.code_kb
        return self.token_kb if self.field == "token" else self.url_kb

    @property
    def text_entry(self):
        return self.view == "keys" and (self.step == 0 or (self.step == 1 and self.pair_view == "type"))

    def url(self):
        try:
            return rommlib.clean_server_url(self.url_kb.value)
        except rommlib.RommError:
            return ""

    def host(self):
        return urllib.parse.urlsplit(self.url()).hostname or ""

    def type_text(self, s):
        if self.text_entry:
            self.kb.type_text(s)

    def mark_seen(self):
        self.app.cfg["welcome_seen"] = True
        self.app.apply_config()

    def leave(self):
        self.pairing.stop()

    def later(self):
        self.mark_seen()
        if self.app.stack[-1] is self:
            self.app.pop()

    def finish(self):
        if self.app.stack[-1] is not self:
            return
        self.mark_seen()
        self.app.pop()
        self.app.push(PlatformScreen(self.app))

    # ---- the first step: the language
    def choose_language(self, i):
        """Speak LANGUAGES[i] from now on, saved as Settings' Language row saves it; on to the address."""
        app = self.app
        self.lang_sel = i
        st = rommlib.SETTING["language"]
        app.cfg[st.key] = rommlib.LANGUAGE_CODES[i]
        app.apply_config()
        for e in st.effects:
            SettingsScreen.EFFECTS[e](None, app)
        self.label_keys()
        self.step = 0

    def language_action(self, a):
        n = len(rommlib.LANGUAGES)
        if a in ("up", "down"):
            self.lang_sel = (self.lang_sel + (1 if a == "down" else -1)) % n
        elif a in ("left", "right"):              # the other column, the same row (or its last)
            col, row = divmod(self.lang_sel, LANG_ROWS)
            col = max(0, min((n - 1) // LANG_ROWS, col + (1 if a == "right" else -1)))
            self.lang_sel = min(n - 1, col * LANG_ROWS + row)
        elif a == "ok":
            self.choose_language(self.lang_sel)
        elif a == "back":
            self.later()

    # ---- step 1: the address
    def connect(self):
        if self.busy:
            return
        app = self.app
        try:
            url = rommlib.clean_server_url(self.url_kb.value)
        except rommlib.RommError as e:
            app.toast(str(e), theme.RED)
            return
        if not urllib.parse.urlsplit(url).hostname:
            app.toast(_("Type your RomM's address first"), theme.AMBER)
            self.field, self.view = "url", "keys"
            return
        token = self.token_kb.value.strip() if self.field == "token" else None
        if token == "":
            app.toast(_("Type the token first"), theme.AMBER)
            return
        self.busy = _("Connecting to %s…") % urllib.parse.urlsplit(url).hostname
        self.cert, self.view = None, "keys"

        def ok(_plats, _version):
            self.busy = None
            if token:
                app.cfg["token"] = token
            server.save_url(app, url, say=False)
            self.step = 2

        def failed(e):
            self.busy = None
            if isinstance(e, rommlib.TlsRejected):
                self.cert, self.view, self.err_sel = e.why, "cert", 0
            elif isinstance(e, rommlib.AuthRejected) and not token:
                server.save_url(app, url, say=False)       # RomM is there: now the code
                self.step = 1
            else:
                app.toast(str(e), theme.RED)
        server.check_server(app, url, ok, failed, token=token)

    def open_advanced(self):
        if self.step == 0 and self.view != "advanced":
            self.back_to, self.view, self.adv_sel = self.view, "advanced", 0

    def open_token(self):
        self.field, self.view = "token", "keys"

    def edit_address(self):
        self.field, self.view, self.cert = "url", "keys", None

    def tls_choice(self, i):
        """Advanced: pick On, Off or the CA bundle (known only once config.json names one)."""
        choices = rommlib.tls_choices(self.app.cfg)
        self.adv_sel = 0
        if i >= len(choices):
            self.app.toast(_("Put your CA bundle's path in config.json as verify_tls first"), theme.AMBER)
            return
        server.set_verify(self.app, choices[i])

    # ---- step 2: pairing, by a code to scan
    def scan_tick(self):
        """Keep the code to scan going while it shows: ask for one on arriving (and again for another
        address), then ask RomM whether it was approved. A RomM that can't pair this way goes to its
        8-character code."""
        pr = self.pairing
        if self.pairing_for != self.app.cfg["url"]:
            self.pairing_for = self.app.cfg["url"]
            pr.start()
        if pr.unsupported:
            self.pair_view = "type"
            return
        pr.poll()

    def paired_as_device(self, res):
        server.paired_as_device(self.app, res)
        self.step = 2

    def leave_pairing(self):
        self.pairing.stop()
        self.pairing_for = None

    # ---- step 2: or the code RomM shows
    def code_changed(self):
        if len(self.code_kb.value) == rommlib.PAIR_CODE_LEN:
            self.check_code()

    def check_code(self):
        if self.busy:
            return
        app = self.app
        self.busy = _("Checking the code…")

        def paired(res):
            self.busy = None
            app.toast(_("Paired with RomM (%s)") % res["name"] if res.get("name") else _("Paired with RomM"),
                      theme.GREEN)
            self.leave_pairing()
            self.step = 2

        def failed(e):
            self.busy = None
            app.toast(str(e), theme.RED)
            if len(self.code_kb.value) == rommlib.PAIR_CODE_LEN:
                self.code_kb.clear()               # a refused code: start the next one afresh
        server.pair(app, self.code_kb.value, paired, failed)

    # ---- input
    def hints(self):
        if self.step == LANGUAGE_STEP:
            return [("A", _("Choose")), ("B", _("Later"))]
        if self.step == 2:
            return ([("A", _("Try again"))] if self.app.error else []) + [("B", _("Later"))]
        if self.view == "advanced":
            return [("A", _("Choose")), ("LEFT RIGHT", _("On / Off / CA")), ("B", _("Close"))]
        if self.view == "cert":
            return [("A", _("Select")), ("Y", _("Advanced")), ("X", _("Edit the address")), ("B", _("Later"))]
        if self.step == 1 and self.pair_view == "scan":
            return (([("A", _("New code"))] if self.pairing.error else []) + [("Y", _("Type a code instead")),
                                                                              ("B", _("Back"))])
        hs = self.kb.hints()
        if self.step == 0:
            hs = hs[:-1] + [("Y", _("Advanced"))] + hs[-1:]
            later = self.field == "url" and not self.asks_language
            return hs + [("B", _("Later") if later else _("Back"))]
        return hs + [("B", _("Back"))]

    def action(self, a):
        if self.step == LANGUAGE_STEP:
            return self.language_action(a)
        if self.step == 2:
            if a == "back":
                self.later()
            elif a == "ok" and self.app.error:
                self.app.load_platforms()
            return
        if self.view == "advanced":
            return self.advanced_action(a)
        if self.view == "cert":
            opts = self.cert_options()
            if a in ("up", "down"):
                self.err_sel = (self.err_sel + (1 if a == "down" else -1)) % len(opts)
            elif a == "ok":
                opts[self.err_sel][3]()
            elif a in ("y", "x"):
                next(o for o in opts if o[0].lower() == a)[3]()
            elif a == "back":
                self.later()
            return
        if self.step == 1 and self.pair_view == "scan":
            if a == "ok" and self.pairing.error:
                self.pairing.start()
            elif a == "y":
                self.leave_pairing()
                self.pair_view = "type"
            elif a == "back":
                self.leave_pairing()
                self.step = 0
            return
        if a == "back":
            if self.step == 1 and not self.pairing.unsupported:
                self.pair_view = "scan"              # back to the code to scan
            elif self.step == 1:
                self.step = 0
            elif self.field == "token":
                self.field = "url"
            elif self.asks_language:
                self.step = LANGUAGE_STEP
            else:
                self.later()
        elif a == "y" and self.step == 0:
            self.open_advanced()
        else:
            self.kb.action(a)

    def advanced_action(self, a):
        if a in ("up", "down"):
            self.adv_sel = 1 - self.adv_sel
        elif a in ("left", "right") and self.adv_sel == 0:
            server.step_verify(self.app, -1 if a == "left" else 1)
        elif a == "ok" and self.adv_sel == 0:
            server.step_verify(self.app, 1)
        elif a == "ok":
            self.open_token()
        elif a in ("back", "y"):
            self.view = self.back_to if self.cert else "keys"

    def cert_options(self):
        return [("Y", _("Advanced"), _("Turn verification off, or add a CA bundle"), self.open_advanced),
                ("A", _("Try again"), _("Connect once more, as it is"), self.connect),
                ("X", _("Edit the address"), _("Back to the keyboard"), self.edit_address)]

    # ---- drawing
    def draw(self, c):
        if self.step == 2 and self.app.loaded and not self.done:
            self.done = True
            self.app.post(self.finish)
        self.draw_steps(c)
        p = Column(c, self.f, RIGHT)
        if self.step == LANGUAGE_STEP:
            self.draw_language(c, p)
        else:
            (self.draw_server, self.draw_pair, self.draw_loading)[self.step](c, p)

    def draw_steps(self, c):
        """The left: "Welcome" where Home's title sits, what it's for, then the steps as List-look
        rows (the one at hand lifted; done ones ticked, saying what was set; a done one tapped
        goes back to it)."""
        f = self.f
        fit_line(c, _("Welcome"), (LEFT.left, LEFT.top), theme.TEXT, LEFT.width, (f.h1, f.h2), bg=theme.BG,
                 slot="welcome-title")
        y = LEFT.top + f.h1.get_height() / theme.K + 5
        meta = wrap(f.body, _("Four steps and your library's here."), LEFT.width, 2, whole_words=True)
        y = text_lines(c, f.body, meta, (LEFT.left, y), theme.DIM) - leading(f.body) + f.body.get_height() / theme.K + 3
        y += 22
        steps = []
        for i, (label, sub) in enumerate(STEPS):
            n = i - 1                                   # the step it is (LANGUAGE_STEP first)
            state = "done" if n < self.step else "now" if n == self.step else "next"
            sub = _v(sub)
            if n == LANGUAGE_STEP:                      # the language spoken, in its own name
                sub = rommlib.LANGUAGE_NAMES.get(rommlib.language(), "English")
            elif state == "done" and n == 0:
                sub = self.host() or sub
            elif state == "done":
                sub = _("Paired")
            steps.append((i, n, label, sub, state))
        most = 3                                        # sub-lines per step: fewer when they'd pass the foot
        while most > 1 and y + sum(mark_row_h(f, LEFT.width, st[3], most=most) + STEP_GAP for st in steps) > BOTTOM + STEP_GAP:
            most -= 1
        for i, n, label, sub, state in steps:
            r = pygame.Rect(LEFT.left, y, LEFT.width, mark_row_h(f, LEFT.width, sub, most=most))
            if n == LANGUAGE_STEP and state == "done" and self.step == 0:
                self.app.hit(r, lambda: setattr(self, "step", LANGUAGE_STEP))
            elif n == 0 and state == "done" and self.step == 1:
                self.app.hit(r, lambda: setattr(self, "step", 0))
            mark_row(c, f, r, _v(label), sub, lambda ctr, i=i, st=state: step_dot(c, f, ctr, i + 1, st),
                     lifted=state == "now", name_color=theme.TEXT if state == "now" else theme.DIM,
                     slot="welcome-step-%d" % i)
            y += r.height + STEP_GAP
        L = leading(f.small, 22)
        later = _("Settings has all of this later, too.")
        n = len(wrap(f.small, later, LEFT.width, whole_words=True))
        if y + 10 + n * L <= BOTTOM + 4:                # (larger text, a long language: the steps come first)
            text_lines(c, f.small, wrap(f.small, later, LEFT.width, whole_words=True), (LEFT.left, y + 10), theme.DIM, 22)

    def draw_language(self, c, p):
        """Every language by its own name, in two columns of rows; the one spoken now ticked."""
        p.title(_("Language"))
        gap = 12
        cw = (p.w - gap) // 2
        rh = T(LANG_H)
        here = rommlib.language()
        for i, (code, name) in enumerate(rommlib.LANGUAGES):
            col, row = divmod(i, LANG_ROWS)
            r = pygame.Rect(p.x + col * (cw + gap), p.y + row * (rh + LANG_GAP), cw, rh)
            on = i == self.lang_sel
            self.app.hit(r, lambda i=i: self.choose_language(i))
            spot_row(c, self.f, r, name, on=on, slot="welcome-lang-%d" % i)
            if code == here:
                installed_mark(c, (r.right - 26, r.centery), 9)

    def blink(self):
        return int(self.app.t * 2) % 2 == 0

    def draw_server(self, c, p):
        f, token = self.f, self.field == "token"
        said = self.busy or (_("{START} connects when the token is complete.") if token else
                             _("{START} connects when the address is complete."))
        if self.view == "advanced":
            p.foot(said)
        if token:
            # i18n: Profile and Client API Tokens are RomM's own names: write them as RomM's web page shows them in your language
            how = _("In RomM: Profile › Client API Tokens, then create a token.")
            p.title(_("Type an API token"), how)
        else:
            p.title(_("Where is your RomM?"), _("The address you open in a browser."))
        cw = button_chip_width(f, "Y", _("Advanced"))
        fr = pygame.Rect(p.x, p.y, p.w - cw - 12, T(56))
        keys = self.view == "keys"
        text_field(c, f, fr, self.kb.value if keys or not token else self.url_kb.value,
                   "rmm_…" if token else "https://romm.example.com", focused=keys, cursor=keys and self.blink(),
                   secret=token and keys)
        chip = pygame.Rect(fr.right + 12, fr.centery - T(36) // 2, cw, T(36))
        self.app.hit(chip, self.open_advanced)
        button_chip(c, f, chip.topleft, "Y", _("Advanced"), hot=self.view == "advanced")
        area = pygame.Rect(p.x, fr.bottom + 18, p.w, p.bottom - fr.bottom - 18)
        if self.view == "advanced":
            self.draw_advanced(c, area)
        elif self.view == "cert":
            self.draw_cert(c, area)
        else:
            self.draw_keys(c, self.kb, area.left, area.top, area.bottom, said)

    def draw_keys(self, c, kb, x, top, bottom, said, centerx=None):
        """The shared keyboard at the shared key size from top (shorter keys only when larger
        text leaves less room above bottom), what Start does under it."""
        f = self.f
        kr = kb.rect_at(x, top, room=bottom - top - 18 - f.small.get_height() / theme.K, centerx=centerx)
        kb.draw(c, f, kr, True, self.app.hit)
        kb.note(c, f, kr, said, slot="welcome-foot", width=RIGHT.width)

    def draw_advanced(self, c, area):
        """Verify TLS certificate (its three choices as pills, what the one chosen does in the lead
        style), then a row to type a token instead."""
        f, app = self.f, self.app
        x, w, y = area.left, area.width, area.top + 4
        text(c, f.body, _("Verify TLS certificate"), (x, y), theme.TEXT if self.adv_sel == 0 else theme.DIM, maxw=w)
        y += f.body.get_height() / theme.K + 10
        mode = TLS_MODES.index(server.tls_mode(app.cfg["verify_tls"]))
        labels = [_v(lab) for lab in TLS_LABELS]
        x1 = x + sum(measure(f.body, lab) + 2 * PILL_PAD for lab in labels) + PILL_GAP * (len(labels) - 1)
        pills = pill_row(c, f.body, labels, x, int(min(x1, x + w)), y, focus=mode if self.adv_sel == 0 else None,
                         active=mode, app=app, on_tap=self.tls_choice)
        y = (pills[-1].bottom if pills else y) + 14
        says = _v(server.TLS_SAYS[TLS_MODES[mode]])
        if mode == 2:                       # what it says, then the bundle in use
            says = _("%(says)s Now: %(file)s") % {"says": says, "file": os.path.basename(rommlib.norm_verify(app.cfg["verify_tls"]))}
        y = lead_help(c, f, (x, y, w, 2 * leading(f.body, 26)), says, key=mode, slot="welcome-tls") + 22
        name = _("Type an API token instead")
        # i18n: Profile and Client API Tokens are RomM's own names: write them as RomM's web page shows them in your language
        sub = _("For a RomM that can't pair: Profile › Client API Tokens, create a token")
        r = pygame.Rect(x, y, w, max(T(58), row_height(f, w, name, sub, chevron=True)))
        app.hit(r, self.open_token)
        spot_row(c, f, r, name, sub, on=self.adv_sel == 1, chevron=True, slot="welcome-adv-token")
        if r.bottom + 14 + f.small.get_height() / theme.K <= area.bottom:
            text(c, f.small, _("Both are in Settings later, too."), (x, r.bottom + 14), theme.DIM, maxw=w)

    def draw_cert(self, c, area):
        """What's wrong with the certificate (the needs-you mark, the why in the lead style), then
        the three ways on as rows with their buttons."""
        f = self.f
        host = self.host()
        opts = self.cert_options()
        hs = [mark_row_h(f, area.width, sub, base=58) for _t, _l, sub, _fn in opts]
        rows_h = sum(hs) + 2 * 8
        y = problem(c, f, area.left, area.top + 4, area.width,
                    _("Couldn't verify %s's certificate") % host if host else _("Couldn't verify the server's certificate"),
                    _v(CERT_SAYS.get(self.cert, CERT_SAYS["other"])), bottom=area.bottom - rows_h - 12,
                    slot="welcome-cert")
        y = min(y + 4, area.bottom - rows_h)
        for i, (tok, label, sub, fn) in enumerate(opts):
            r = pygame.Rect(area.left, y, area.width, hs[i])
            self.app.hit(r, fn)
            mark_row(c, f, r, label, sub, lambda ctr, t=tok: button_glyph(c, f, t, ctr[0] - 11, ctr[1] - 11),
                     on=i == self.err_sel, slot="welcome-cert-%d" % i)
            y += r.height + 8

    def draw_scan(self, c, p):
        """The code to scan: RomM's approval page as a QR code, the words and the short code beside it."""
        f, pr = self.f, self.pairing
        p.foot(_("{Y} types RomM's 8-character code instead."))
        p.title(_("Scan to pair with RomM"))
        side = min(320, p.room())
        x = p.x
        if pr.flow and not pr.error:
            draw_qr(c, pr.qr, pygame.Rect(p.x, p.y, side, side))
            x = p.x + side + 32
        pair_words(c, f, pr, x, p.y, p.x + p.w - x, p.bottom, slot="welcome-scan",
                   lead=_("RomM turned the saved token away. Pair again:") if self.rejected else None)

    def draw_pair(self, c, p):
        if self.pair_view == "scan":
            self.scan_tick()
        if self.pair_view == "scan":
            return self.draw_scan(c, p)
        f = self.f
        said = self.busy or _("{START} checks the code; eight characters check by themselves.")
        # i18n: Profile, Client API Tokens and Pair device are RomM's own names: write them as RomM's web page shows them in your language
        rejected = _("RomM turned the saved token away. Pair again: Profile › Client API Tokens › Pair device.")
        # i18n: Profile, Client API Tokens and Pair device are RomM's own names: write them as RomM's web page shows them in your language
        fresh = _("In RomM: Profile › Client API Tokens › Pair device. It's good for a minute.")
        p.title(_("Type the code RomM shows"), rejected if self.rejected else fresh)
        cx = p.x + self.code_kb.width_for() / 2            # the code over the keys, both from the column's left
        slots = code_slots(c, f, cx, p.y, self.code_kb.value)
        fit_line(c, _("Letters and digits; the dash goes in by itself."), (cx, slots.bottom + 10),
                 theme.DIM, p.w, (f.small, f.tiny), "midtop", bg=theme.BG, slot="pair-said")
        self.draw_keys(c, self.code_kb, p.x, slots.bottom + 18 + T(28), p.bottom, said)

    def draw_loading(self, c, p):
        if self.app.error:
            p.foot(_("{A} tries again · {B} goes to Home"))
            p.title(_("Pick a platform"), _("Your RomM answered; the library didn't load."))
            problem(c, self.f, p.x, p.y, p.w, _("Couldn't load your library"), self.app.error, bottom=p.bottom,
                    slot="welcome-load")
        else:
            p.title(_("Pick a platform"), _("Your library is loading…"))
            lead_help(c, self.f, (p.x, p.y, p.w, p.room()),
                      _("The platform list opens by itself as soon as RomM sends it. Pick one to browse its games, "
                        "or press {Y} there to search it."), slot="welcome-loading")


class Column:
    """The step at hand, drawn top down on the ground (no panel): its title in h2 on the line of
    the Welcome title, a line under it in body DIM, then what the step holds; a foot (a rule and
    one small line) drawn first takes its room from the bottom."""

    def __init__(self, c, f, rect):
        self.c, self.f = c, f
        self.rect = rect = pygame.Rect(rect)
        self.x, self.w = rect.left, rect.width
        self.y, self.bottom = rect.top, rect.bottom

    def room(self):
        return self.bottom - self.y

    def title(self, s, sub=None):
        f = self.f
        h1, h2 = f.h1.get_height() / theme.K, f.h2.get_height() / theme.K
        top = self.rect.top + (h1 - h2) * 0.75                     # on the foot of "Welcome", near enough
        fit_line(self.c, s, (self.x, top), theme.TEXT, self.w, (f.h2, f.h3), bg=theme.BG, slot=("welcome-col", "title"))
        self.y = self.rect.top + h1 + 5
        if sub:
            # one line (small when body won't do), else two lines of whole words
            one = measure(f.small, sub) <= self.w
            lines = [sub] if one else wrap(f.body, sub, self.w, max_lines=2, whole_words=True)
            if one:
                fit_line(self.c, sub, (self.x, self.y), theme.DIM, self.w, (f.body, f.small), bg=theme.BG,
                         slot=("welcome-col", "sub"))
            else:
                text_lines(self.c, f.body, lines, (self.x, self.y), theme.DIM)
            self.y += leading(f.body) * (len(lines) - 1) + f.body.get_height() / theme.K + 3
        self.y += 22

    def foot(self, s):
        """A rule and one line ({TOKEN} glyphs work) at the bottom; a long one takes two lines."""
        f = self.f
        sh = f.small.get_height() / theme.K
        two = rich_width(f, f.small, s) > self.w
        h = 2 * T(22) if two else sh
        y = self.bottom - h
        if two:
            scroll_text(self.c, f.small, s, (self.x, y, self.w, h + 2), theme.DIM, line_h=22, bg=theme.BG,
                        slot="welcome-foot")
        else:
            rich_text(self.c, f, f.small, s, (self.x, y), theme.DIM)
        hline(self.c, theme.LINE, (self.x, y - 14), (self.x + self.w, y - 14))
        self.bottom = y - 30


MARK_IN = 56                # a mark row's words, after its mark


def _mark_sub(f, w, sub):
    return wrap(f.small, sub, w - MARK_IN - 18, whole_words=True) if sub else []


def mark_row_h(f, w, sub, base=STEP_H, most=3):
    """A mark row's height: base at the text size, a line more for each more its sub-line takes
    (`most` lines at most)."""
    return T(base) + leading(f.small) * (min(most, max(1, len(_mark_sub(f, w, sub)))) - 1)


def mark_row(c, f, r, name, sub, mark, on=False, lifted=False, name_color=None, slot="mark-row"):
    """A List-look row with a mark at its left (mark(center): a step's dot, a button's glyph):
    the name in body over its sub-line in small DIM, 56 in. on: the focus box; lifted: the focus
    fill without the ring (the step at hand, which isn't what the pad moves)."""
    r = pygame.Rect(r)
    if lifted and not on:
        rrect(c, theme.PANEL_HI, r, 10)
    else:
        card(c, r, on, 10)
    fill = theme.PANEL_HI if on or lifted else theme.PANEL
    mark((r.left + 28, r.centery))
    x, w = r.left + MARK_IN, r.width - MARK_IN - 18
    bh, sh = f.body.get_height() / theme.K, f.small.get_height() / theme.K
    lines = _mark_sub(f, r.width, sub)
    L = leading(f.small)
    n = max(1, min(len(lines), 3, int((r.height - T(STEP_H) + 1) // L) + 1))     # the sub-line's lines it has room for
    two = len(lines) > 1 and n > 1
    gap = max(0, (r.height - (bh + sh - 2 + L * (n - 1))) / 2)
    ncol = name_color or (theme.TEXT if on else theme.DIM)
    marquee(c, f.body, name, (x, r.top + gap - 1), ncol, maxw=w, focused=on, bg=fill, slot=(slot, "name"))
    if two:                                     # whole lines, the rest on the last (sliding if need be)
        for k in range(n - 1):
            text(c, f.small, lines[k], (x, r.top + gap + bh - 3 + k * L), theme.DIM)
        marquee(c, f.small, join_lines(lines[n - 1:]), (x, r.top + gap + bh - 3 + (n - 1) * L), theme.DIM, maxw=w,
                focused=on, bg=fill, slot=(slot, "sub2"))
    elif sub:
        marquee(c, f.small, sub, (x, r.top + gap + bh - 3), theme.DIM, maxw=w, focused=on, bg=fill, slot=(slot, "sub"))
