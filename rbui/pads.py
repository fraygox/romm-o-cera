"""Controller styles: which glyph and label each hint token shows for the pad in hand
(or the keyboard). PAD_STYLE and INPUT_MODE change at run time: read them through this
module (pads.INPUT_MODE)."""
from rommlib import language_gen as _language_gen, tr as _, trc as _c
from rbui import theme
from rbui.theme import BTN_COL, light_theme, mix


# --- controller styles -------------------------------------------------------
# Hints name *actions* with Xbox-ish tokens ("A" confirm, "B" back, "X"/"Y" the
# west/north buttons, "L"/"R", "L2 R2", "START", "SELECT"). PAD_STYLE turns a
# token into what is printed on the user's controller, by physical position, so
# the glyphs stay right with any style and with the confirm-button swap.
PAD_STYLE = {"style": "xbox", "ok": "south", "back": "east"}
FACE = {
    "xbox": {"south": ("A", (52, 211, 153)), "east": ("B", (248, 113, 113)),
             "west": ("X", (96, 165, 250)), "north": ("Y", (251, 191, 36))},
    "nintendo": {"south": ("B", (251, 191, 36)), "east": ("A", (248, 113, 113)),
                 "west": ("Y", (74, 222, 128)), "north": ("X", (96, 165, 250))},
    "playstation": {"south": ("cross", (125, 167, 230)), "east": ("circle", (236, 112, 112)),
                    "west": ("square", (226, 140, 205)), "north": ("triangle", (95, 205, 160))},
}
OTHER = {
    "xbox": {"L": "LB", "R": "RB", "L R": "LB RB", "L2 R2": "LT RT", "START": "Menu", "SELECT": "View"},
    "playstation": {"L": "L1", "R": "R1", "L R": "L1 R1", "L2 R2": "L2 R2", "START": "Options", "SELECT": "Create"},
    "nintendo": {"L": "L", "R": "R", "L R": "L R", "L2 R2": "ZL ZR", "START": "+", "SELECT": "−"},
}
STYLE_NAMES = {"xbox": "Xbox", "playstation": "PlayStation", "nintendo": "Nintendo"}
# While the keyboard is the last thing used, hints show key names instead.
# "text": a text field has the keys, so the letters type: Y is F2 there.
INPUT_MODE = {"kb": False, "text": False}
KEY_LABELS = {"A": "Enter", "B": "Esc", "X": "X", "Y": "Y", "L": "PgUp", "R": "PgDn", "L R": "PgUp PgDn",
              "L2 R2": "[ ]", "START": "Home", "SELECT": "Tab"}
TOKEN_ACTION = {"A": "ok", "B": "back", "X": "x", "Y": "y", "L": "l1", "R": "r1", "L R": "r1", "L2 R2": "r2",
                "START": "start", "SELECT": "select", "LEFT RIGHT": "right", "BKSP": "x"}
TOKEN_BACK = {"LEFT RIGHT": "left", "L R": "l1", "L2 R2": "l2"}      # a tap on the left half of these glyphs
# What X is called wherever it opens a list or game menu (Xbox's Menu and PlayStation's
# Options are Start's names, so X never reuses them): pads.ACTIONS, translated as it's read
# (__getattr__ below).
# Every control shown on screen is one of these tokens, drawn by button_glyph():
# in hints as (token, label), in prose as "{token}" through rich_text/rich_lines.
TOKENS = ("A", "B", "X", "Y", "L", "R", "L R", "L2 R2", "START", "SELECT", "LEFT RIGHT", "TYPE", "BKSP")
# keyboard-only: typing letters and Backspace in text fields
KEY_ONLY = {"TYPE": "a–z", "BKSP": "Bksp"}


def __getattr__(name):
    if name == "ACTIONS":
        return _("Actions")
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def _named(label):
    """A button's or key's label as the player's language calls it (letters and symbols as they are)."""
    # (the table is made as it's asked for a word new to _FACES, not for every glyph drawn)
    return {"Menu": _c("controller button", "Menu"), "View": _c("controller button", "View"),
            "Options": _c("controller button", "Options"), "Create": _c("controller button", "Create"),
            "Enter": _c("keyboard key", "Enter"), "Esc": _c("keyboard key", "Esc"),
            "PgUp": _c("keyboard key", "PgUp"), "PgDn": _c("keyboard key", "PgDn"),
            "PgUp PgDn": _c("keyboard keys", "PgUp PgDn"), "Home": _c("keyboard key", "Home"),
            "Tab": _c("keyboard key", "Tab"), "Bksp": _c("keyboard key", "Bksp")}.get(label, label)


def style_from_names(names):
    """Guess the label style from controller names SDL reports."""
    for n in names:
        n = (n or "").lower()
        if any(k in n for k in ("dualsense", "dualshock", "playstation", "ps3", "ps4", "ps5", "sony")):
            return "playstation"
        if any(k in n for k in ("nintendo", "pro controller", "joy-con", "joycon", "switch")):
            return "nintendo"
    return "xbox"


# "Match theme to controller": the theme of the pad's maker (the button labels'
# style when they're set by hand); the chosen Theme for a keyboard or a pad it
# doesn't know, and always for a high-contrast Theme.
XBOX_NAMES = ("xbox", "x-box", "microsoft", "xinput", "x360")


def pad_family(names):
    """playstation, nintendo or xbox from controller names; None when there's
    no controller or its name says nothing (style_from_names would say xbox)."""
    st = style_from_names(names)
    if st != "xbox" or any(k in (n or "").lower() for n in names for k in XBOX_NAMES):
        return st
    return None


def theme_for(name, auto, button_style, names):
    """The Theme setting (and Match theme to controller) -> the THEMES key to paint with."""
    if not auto or name.startswith("high_contrast") or name == "custom":
        return name                      # a theme the player chose for its own sake stays
    fam = button_style if button_style in FACE else pad_family(names)
    return fam + ("_oled" if name.endswith("_oled") else "") if fam else name


_FACES = {}      # (token, all that changes how it looks) -> pad_face()


def pad_face(token):
    """(kind, text_or_shape, colour) for a hint token in the active style; on a light
    theme the controller's colours a touch deeper, so they hold up on white without going muddy
    (their letter then takes the dark ink: draw.glyph_ink)."""
    key = (token, PAD_STYLE["style"], PAD_STYLE["ok"], PAD_STYLE["back"], INPUT_MODE["kb"], INPUT_MODE.get("text"),
           theme.DIM, theme.BG, _language_gen())
    face = _FACES.get(key)
    if face is None:
        if len(_FACES) >= 256:
            _FACES.clear()
        kind, label, col = _pad_face(token)
        face = _FACES[key] = kind, label, (mix(col, (0, 0, 0), 0.12) if light_theme() and col != theme.DIM else col)
    return face


def _pad_face(token):
    st = PAD_STYLE["style"]
    if token == "LEFT RIGHT":                 # D-pad left/right (arrow keys on a keyboard)
        return ("arrows" if INPUT_MODE["kb"] else "dpad"), "", theme.DIM
    if token in KEY_ONLY:
        return "pill", _named(KEY_ONLY[token]), theme.DIM
    if INPUT_MODE["kb"]:
        col = {"A": FACE["xbox"]["south"][1], "B": FACE["xbox"]["east"][1], "X": FACE["xbox"]["west"][1],
               "Y": FACE["xbox"]["north"][1]}.get(token, BTN_COL.get(token, theme.DIM))
        if token == "Y" and INPUT_MODE.get("text"):
            return "pill", "F2", col
        return "pill", _named(KEY_LABELS.get(token, token)), col
    pos = {"A": PAD_STYLE["ok"], "B": PAD_STYLE["back"], "X": "west", "Y": "north"}.get(token)
    if pos:
        lab, col = FACE[st][pos]
        return ("shape" if st == "playstation" else "letter"), lab, col
    return "pill", _named(OTHER[st].get(token, token)), BTN_COL.get(token, theme.DIM)


def pad_text(token):
    """Plain-text name of a button for prose ("Press Options to …")."""
    kind, lab, _col = pad_face(token)
    if kind in ("dpad", "arrows"):
        return _("Left/Right")
    return {"cross": _("Cross"), "circle": _("Circle"), "square": _("Square"), "triangle": _("Triangle")}.get(lab, lab)
