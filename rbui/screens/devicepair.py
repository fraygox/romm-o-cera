"""Pair by scanning a code: the box as one of your RomM devices."""
import socket
import time

import pygame
import rommlib
from rommlib import tr as _, trn as _n, trv as _v
from rbui import server, theme
from rbui.theme import W
from rbui.draw import fit_line, leading, scroll_text, wrap
from rbui.screens.about import draw_qr
from rbui.screens.base import Screen
from rbui.widgets.rows import lead_help, M
from rbui.widgets.spotlight import PIN, state_mark, TEXT_W

TOP = 65 + PIN["full"]          # a title's top on a screen without a hero: where Home's hero title sits
BOTTOM = 662                    # content ends 12 above the hint bar's rule


def paragraphs(c, f, x, y, w, paras, bottom, slot="paras"):
    """Paragraphs [(words, colour)] in body from y, whole lines at a real leading, 12 between
    them; the last one scrolls by itself when the room left is short. Returns the y under them."""
    L = leading(f.body, 26)
    bh = f.body.get_height() / theme.K
    for k, (s, col) in enumerate(paras):
        if not s or bottom - y < bh:
            continue
        n = len(wrap(f.body, s, w))
        room = min(bottom - y, L * n)
        got = scroll_text(c, f.body, s, (x, y, w, room), col, line_h=26, bg=theme.BG, slot=(slot, k))
        y = got.bottom + 12
    return y


def problem(c, f, x, y, w, title, body="", bottom=BOTTOM, slot="problem"):
    """What went wrong, as the screens say it: the needs-you mark (a red disc) and the title in
    h3 RED, then the words in the lead style. Returns the y under it."""
    hh = f.h3.get_height() / theme.K
    state_mark(c, "failed", (x + 8, y + hh / 2), 9)
    fit_line(c, title, (x + 26, y), theme.RED, w - 26, (f.h3, f.body), bg=theme.BG, slot=(slot, "title"))
    y += hh + 10
    if body:
        y = lead_help(c, f, (x, y, w, bottom - y), body, slot=(slot, "body")) + 12
    return y


def pair_words(c, f, pr, x, y, w, bottom, lead=None, note=None, slot="pair-words"):
    """The words beside a code to scan: what to do, RomM's short code in h1 ACCENT_HI, how long
    it's good for (or why it stopped, or that it's being asked for); lead: a line before them
    in the lead style (a token RomM turned away); note: a closing paragraph (what pairing does),
    in the lead style. Returns the y under them."""
    if lead:
        y = lead_help(c, f, (x, y, w, bottom - y), lead, slot=(slot, "lead")) + 16
    if pr.error:
        y = problem(c, f, x, y, w, pr.error, bottom=bottom, slot=(slot, "error"))
        return paragraphs(c, f, x, y, w, [(_("Press {A} for a new code."), theme.DIM)], bottom, slot=slot)
    if not pr.flow:
        return paragraphs(c, f, x, y, w, [(_("Asking RomM for a code…"), theme.DIM)], bottom, slot=slot)
    y = paragraphs(c, f, x, y, w, [(_("Point your phone's camera at the code, sign in to RomM and approve this box."),
                                    theme.DIM),
                                   (_("Or open RomM, go to /pair/device and type this code:"), theme.DIM)],
                   bottom, slot=slot)
    hh = f.h1.get_height() / theme.K
    fit_line(c, pr.flow["user_code"], (x, y), theme.ACCENT_HI, w, (f.h1, f.h2), bg=theme.BG, slot=(slot, "code"))
    y += hh + 14
    mins = pr.minutes_left()
    y = paragraphs(c, f, x, y, w, [(_n("Good for %d more minute. This screen moves on by itself once you approve.",
                                       "Good for %d more minutes. This screen moves on by itself once you approve.",
                                       mins) % mins, theme.DIM)], bottom, slot=(slot, "left"))
    if note and bottom - y > f.body.get_height() / theme.K:
        y = lead_help(c, f, (x, y + 4, w, bottom - y - 4), note, slot=(slot, "note")) + 12
    return y


def box_name():
    """What RomM calls this box until its owner renames it there."""
    try:
        host = socket.gethostname().strip()
    except OSError:
        host = ""
    return "Batocera" if not host or host.lower() == "batocera" else "Batocera (%s)" % host[:60]


class DevicePairFlow:
    """One pairing as a device, for the screen showing it: asks RomM for a code (start), then asks
    every few seconds whether its owner approved it (poll, called as the screen draws). flow: RomM's
    answer (the short code, the link) and qr its link as a QR code, once there; error: why it
    stopped; unsupported: this RomM can't pair this way. on_paired(res) once approved."""

    def __init__(self, app, on_paired):
        self.app, self.on_paired = app, on_paired
        self.flow = self.qr = self.error = None
        self.unsupported = False
        self.gen = 0                  # bumped on every start and stop: answers of an older one are dropped
        self.asking = False
        self.next_poll = self.ends = 0.0

    def stop(self):
        self.gen += 1
        self.flow = self.qr = None
        self.asking = False

    def minutes_left(self):
        return (max(0, int(self.ends - time.monotonic())) + 59) // 60

    def start(self):
        app, cfg = self.app, self.app.cfg
        self.gen += 1
        gen, self.flow, self.qr, self.error, self.asking = self.gen, None, None, None, False
        self.unsupported = False
        url, verify, uid = cfg["url"], cfg["verify_tls"], cfg["device_uid"] or rommlib.new_device_uid()

        def got(flow):
            if cfg["device_uid"] != uid:               # the box's own id, made at its first pairing and kept
                cfg["device_uid"] = uid
                app.apply_config()
            if gen != self.gen:
                return
            self.flow, self.qr = flow, rommlib.qr_matrix(flow["link"])
            self.ends = time.monotonic() + flow["expires_in"]
            self.next_poll = time.monotonic() + flow["interval"]
        app.bg(lambda: rommlib.device_pair_start(url, uid, box_name(), verify), got, lambda e: self.failed(gen, e))

    def failed(self, gen, e):
        if gen == self.gen:
            self.flow, self.qr, self.error, self.asking = None, None, str(e) or e.__class__.__name__, False
            self.unsupported = isinstance(e, rommlib.DevicePairUnsupported)

    def poll(self):
        """Ask RomM whether the pairing was approved (called as the screen draws)."""
        now = time.monotonic()
        if not self.flow or self.asking or now < self.next_poll:
            return
        if now > self.ends:
            self.failed(self.gen, rommlib.RommError(_v(rommlib.DEVICE_PAIR_GONE)))
            return
        app, gen, flow = self.app, self.gen, self.flow
        url, verify = app.cfg["url"], app.cfg["verify_tls"]
        self.asking = True

        def got(res):
            if gen != self.gen:
                return
            self.asking, self.next_poll = False, time.monotonic() + flow["interval"]
            if res:
                self.stop()
                self.on_paired(res)

        def err(e):
            if gen != self.gen:
                return
            if getattr(e, "unreachable", False):     # a blip: the code is still good, ask again
                self.asking, self.next_poll = False, time.monotonic() + flow["interval"]
            else:
                self.failed(gen, e)
        app.bg(lambda: rommlib.device_pair_poll(url, flow["device_code"], verify), got, err)


class DevicePairScreen(Screen):
    """Settings, Pair by scanning a code: RomM's approval page as a QR code and the short code
    beside it. The box asks RomM every few seconds whether it was approved; once it is, RomM's
    token for this box is stored and the app reconnects with it."""

    def __init__(self, app):
        super().__init__(app)
        self.pairing = DevicePairFlow(app, self.paired)
        self.pairing.start()

    flow = property(lambda self: self.pairing.flow)
    qr = property(lambda self: self.pairing.qr)
    error = property(lambda self: self.pairing.error)

    def crumbs(self):
        return [_("Settings"), _("RomM server"), _("Pair by scanning a code")]

    def hints(self):
        return ([("A", _("New code"))] if self.error else []) + [("B", _("Back"))]

    def leave(self):
        self.pairing.stop()

    def action(self, a):
        if a == "ok" and self.error:
            self.pairing.start()
        elif a == "back":
            self.app.pop()

    def start(self):
        self.pairing.start()

    def poll(self):
        self.pairing.poll()

    def paired(self, res):
        app = self.app
        server.paired_as_device(app, res)
        if app.stack and app.stack[-1] is self:
            app.pop()

    def draw(self, c):
        """No hero: the words column at the left (the title where Home's sits), the code to
        scan standing at the right as a hero's art would, flush with the margin."""
        self.poll()
        f = self.f
        x, w = M, TEXT_W
        fit_line(c, _("Pair by scanning a code"), (x, TOP), theme.TEXT, w, (f.h1, f.h2), bg=theme.BG,
                 slot="devicepair-title")
        y = TOP + f.h1.get_height() / theme.K + 5
        host = rommlib.display_url(self.app.cfg["url"] or "")
        if host:
            fit_line(c, host, (x, y), theme.DIM, w, (f.body, f.small), bg=theme.BG, slot="devicepair-meta")
            y += f.body.get_height() / theme.K + 3
        y += 18
        if self.flow and not self.error:
            side = min(440, BOTTOM - TOP, W - M - (x + w + 48))
            draw_qr(c, self.qr, pygame.Rect(W - M - side, TOP, side, side))
        pair_words(c, f, self.pairing, x, y, w, BOTTOM, slot="devicepair",
                   note=_("RomM gives this box a token of its own, which replaces the one it has. With it, games "
                          "you send to this box from RomM's web page download here."))
