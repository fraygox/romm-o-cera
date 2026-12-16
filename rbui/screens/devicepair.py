"""Pair by scanning a code: the box as one of your RomM devices."""
import socket
import time

import pygame
import rommlib
from rommlib import tr as _, trn as _n
from rbui import server, theme
from rbui.theme import W
from rbui.draw import rrect, scroll_text, text, wrap
from rbui.screens.about import draw_qr
from rbui.screens.base import Screen


def box_name():
    """What RomM calls this box until its owner renames it there."""
    try:
        host = socket.gethostname().strip()
    except OSError:
        host = ""
    return "Batocera" if not host or host.lower() == "batocera" else "Batocera (%s)" % host[:60]


class DevicePairScreen(Screen):
    """Settings, Pair by scanning a code: RomM's approval page as a QR code and the short code
    beside it. The box asks RomM every few seconds whether it was approved; once it is, RomM's
    token for this box is stored and the app reconnects with it."""

    def __init__(self, app):
        super().__init__(app)
        self.flow = self.qr = self.error = None
        self.gen = 0                  # bumped on every start and on leaving: answers of an older one are dropped
        self.asking = False
        self.next_poll = self.ends = 0.0
        self.start()

    def crumbs(self):
        return [_("Settings"), _("RomM server"), _("Pair by scanning a code")]

    def hints(self):
        return ([("A", _("New code"))] if self.error else []) + [("B", _("Back"))]

    def leave(self):
        self.gen += 1

    def action(self, a):
        if a == "ok" and self.error:
            self.start()
        elif a == "back":
            self.app.pop()

    def start(self):
        app, cfg = self.app, self.app.cfg
        self.gen += 1
        gen, self.flow, self.qr, self.error, self.asking = self.gen, None, None, None, False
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

    def poll(self):
        """Ask RomM whether the pairing was approved (called as the screen draws)."""
        now = time.monotonic()
        if not self.flow or self.asking or now < self.next_poll:
            return
        if now > self.ends:
            self.failed(self.gen, rommlib.RommError(rommlib.DEVICE_PAIR_GONE))
            return
        app, gen, flow = self.app, self.gen, self.flow
        url, verify = app.cfg["url"], app.cfg["verify_tls"]
        self.asking = True

        def got(res):
            if gen != self.gen:
                return
            self.asking, self.next_poll = False, time.monotonic() + flow["interval"]
            if res:
                self.gen += 1
                server.paired_as_device(app, res)
                if app.stack and app.stack[-1] is self:
                    app.pop()

        def err(e):
            if gen != self.gen:
                return
            if "Can't reach RomM" in str(e):          # a blip: the code is still good, ask again (romm/api.py's text)
                self.asking, self.next_poll = False, time.monotonic() + flow["interval"]
            else:
                self.failed(gen, e)
        app.bg(lambda: rommlib.device_pair_poll(url, flow["device_code"], verify), got, err)

    def draw(self, c):
        self.poll()
        p = pygame.Rect(48, 84, W - 96, 554)
        rrect(c, theme.PANEL, p, 16)
        box = pygame.Rect(p.left + 32, p.top + 32, 490, p.height - 64)
        x, w = box.right + 40, p.right - 32 - (box.right + 40)
        text(c, self.f.h2, _("Pair by scanning a code"), (x, p.top + 60), theme.TEXT, maxw=w)
        yy = p.top + 108
        if self.error:
            lines = [(self.error, theme.RED), (_("Press {A} for a new code."), theme.DIM)]
        elif not self.flow:
            lines = [(_("Asking RomM for a code…"), theme.DIM)]
        else:
            draw_qr(c, self.qr, box)
            left = max(0, int(self.ends - time.monotonic()))
            lines = [(_("Point your phone's camera at the code, sign in to RomM and approve this box."), theme.DIM),
                     (_("Or open RomM, go to /pair/device and type this code:"), theme.DIM)]
        for para, col in lines:
            for ln in wrap(self.f.body, para, w):
                text(c, self.f.body, ln, (x, yy), col)
                yy += 28
            yy += 14
        if self.flow and not self.error:
            text(c, self.f.h1, self.flow["user_code"], (x, yy), theme.ACCENT_HI, maxw=w)
            yy += 64
            mins = (left + 59) // 60
            for para in (_n("Good for %d more minute. This screen moves on by itself once you approve.",
                            "Good for %d more minutes. This screen moves on by itself once you approve.", mins) % mins,
                         _("RomM gives this box a token of its own, which replaces the one it has. With it, games "
                           "you send to this box from RomM's web page download here.")):
                scroll_text(c, self.f.body, para, (x, yy, w, 4 * 26), theme.DIM, line_h=26,
                            slot="devicepair-%d" % yy)
                yy += len(wrap(self.f.body, para, w)[:4]) * 26 + 14
