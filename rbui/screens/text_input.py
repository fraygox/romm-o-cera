"""Screens typed on the shared keyboard: the base layout, and a Settings text field."""
import pygame
from rommlib import tr as _
from rbui import theme
from rbui.theme import T, W
from rbui.draw import hline, marquee, text
from rbui.screens.base import Screen
from rbui.widgets.keyboard import Keyboard, mask, text_field, CONTEXT_SPAN, KEY_GAP, KEY_PITCH, UNIT_GAP
from rbui.widgets.rows import lead_help, M, side_title


FULL_W = (10 + UNIT_GAP + CONTEXT_SPAN) * KEY_PITCH - KEY_GAP      # a keyboard with its context keys, across


class KeyboardScreen(Screen):
    """The field and the keyboard on the left (the keys the same size as on every screen typed on),
    a side column the screen fills on the right, on the ground as Settings' is. self.kb is the
    Keyboard; A types, X deletes, Start / R does the primary verb."""
    KB_X, FIELD_Y = M, 81
    SIDE_X = 832                # the side column, out to W - M (as Search's matches)
    own_start = True
    text_entry = True

    def nav_key(self):
        return self.kb.nav_key()

    def type_text(self, s):
        self.kb.type_text(s)

    def field_rect(self):
        return pygame.Rect(self.KB_X, self.FIELD_Y, round(FULL_W), T(56))

    def kb_rect(self):
        """The keys under the field, at the shared key size."""
        return self.kb.rect_at(self.KB_X, self.field_rect().bottom + 24)

    def side(self):
        """The side column's rect (x, top, width, bottom)."""
        return pygame.Rect(self.SIDE_X, self.FIELD_Y, W - M - self.SIDE_X, 662 - self.FIELD_Y)

    def draw_keyboard(self, c, placeholder, secret=False, focused=True, font=None, shown=None, note=None):
        """The field, the keys and a note under them; returns the side column's rect."""
        text_field(c, self.f, self.field_rect(), self.kb.value if shown is None else shown, placeholder,
                   font=font, secret=secret, cursor=focused and int(self.app.t * 2) % 2 == 0)
        kr = self.kb_rect()
        self.kb.draw(c, self.f, kr, focused, self.app.hit)
        if note:
            self.kb.note(c, self.f, kr, note)
        return self.side()


class TextInputScreen(KeyboardScreen):
    """A text setting: Start saves, B cancels. context: the keys beside the grid ("url",
    "token" or a list); mode "code" for a pairing code (letters and digits, upper case)."""

    def __init__(self, app, title, value, on_save, secret=False, context=None, mode="text", help=None,
                 primary=None):
        super().__init__(app)
        self.title, self.on_save, self.secret, self.help = title, on_save, secret, help
        self.saved = value or ""
        self.kb = Keyboard(_("Save") if primary is None else primary, self.save, value, context=context, mode=mode)

    @property
    def value(self):
        return self.kb.value

    def crumbs(self):
        return [_("Settings"), self.title]

    def hints(self):
        return self.kb.hints() + [("B", _("Cancel"))]

    def action(self, a):
        if a == "back":
            self.app.pop()
        else:
            self.kb.action(a)

    def save(self):
        self.app.pop()
        self.on_save(self.kb.value.strip())

    def shown(self):
        v = self.kb.value
        if self.kb.mode == "code" and len(v) > 4:
            return v[:4] + "-" + v[4:]           # as RomM shows it
        return v

    def draw(self, c):
        f = self.f
        note = _("Letters and digits; the dash goes in by itself.") if self.kb.mode == "code" else \
            _("{START} saves · {B} leaves it as it was")
        p = self.draw_keyboard(c, self.title, secret=self.secret, shown=self.shown(), note=note)
        x, w = p.left, p.width
        y = side_title(c, f, x, p.top + 4, w, self.title)
        bottom = p.bottom
        if self.saved and self.kb.mode != "code":
            sh = f.small.get_height() / theme.K
            marquee(c, f.small, mask(self.saved) if self.secret else self.saved, (x, bottom - sh), theme.TEXT, maxw=w,
                    bg=theme.BG, slot="text-input-saved")
            text(c, f.small, _("Saved now"), (x, bottom - sh - T(24)), theme.DIM)
            bottom -= sh + T(24) + 18
            hline(c, theme.LINE, (x, bottom), (p.right, bottom))
            bottom -= 16
        if self.help:
            lead_help(c, f, (x, y + 14, w, bottom - y - 14), self.help, slot="text-input-help")
