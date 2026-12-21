"""The parts of a list of games in the Spotlight language (a platform's games, a collection,
Backlog, search results): the count of what's on this box with its meter and the Search pill at
the right of the tab row, the letter rail, a game as a cover tile and as a list row, each marking
only the exception (a tick where the game is here, a bar while it downloads, a red mark when it
needs you). Logical units at scale 1; every height that holds text is theme.T(v)."""
import pygame
from rommlib import human_size, tr as _
from rbui import theme
from rbui.theme import mix, T, W
from rbui.draw import button_glyph, circle, fit_line, marquee, measure, meter, rom_title, rrect, text, tick_box
from rbui.widgets.spotlight import game_score, here_sentence, M, mark_r, mark_room, state_mark
from rbui.widgets.tiles import cover, cover_badge_r, cover_tile, focus_ring

RAIL_W = 42                 # the letter rail's column at the right (the grid stops this far before W - M)
RAIL_X = W - M - 10         # the rail's letters are centred here
RAIL_PITCH = 18             # between its letters (grows with the text)
COUNT_METER = 140           # the "26 of 1,240 on this box" meter
TILE_W, TILE_H, PER, TILE_ROWS, TILE_GAP = 100, 133, 10, 2, 14     # the Covers look
ROW_H, ROW_GAP = 38, 5      # the List look (ROW_H grows with the text)
COMPACT_ROW_H, COMPACT_ROW_GAP = 30, 3      # the Compact look: the same rows, shorter, under a strip
SIZE_W, STATE_W = 96, 150   # the list's columns from the right: the size, then the exception
SCORE_W = 44                # then RomM's rating (with Settings' Game ratings on; grows with the text)


def meter_color():
    """The count meter's colour: neutral (GREEN is the tick's only)."""
    return mix(theme.BG, theme.TEXT, 0.7)


def count_width(f, here, total):
    """How wide count_meter draws (the words, 16, the meter)."""
    return measure(f.small, here_sentence(here, total)) + 16 + COUNT_METER


def count_meter(c, f, y, here, total, right, meter_on=True):
    """"26 of 1,240 on this box" (small DIM) and its meter 16 after it, ending at right, on the h3
    line of a tab row at y. meter_on False: the words alone. Returns the left edge drawn."""
    hh = f.h3.get_height() / theme.K
    sh = f.small.get_height() / theme.K
    words = here_sentence(here, total)
    x = right
    if meter_on:
        x -= COUNT_METER
        meter(c, (x, y + hh / 2 - 2, COUNT_METER, 4), [(here / max(1, total), meter_color())])
        x -= 16
    r = text(c, f.small, words, (x, y + hh - sh - 1), theme.DIM, "topright")
    return r.left


def search_pill_width(f, label):
    return 30 + measure(f.small, label) + 22


def search_pill(c, f, y, label, right, app=None, on_tap=None):
    """The Search entry of a searchable list: a T(30) pill on BG2 with the Y glyph and its label
    (small DIM), ending at right, centred on the h3 line of a tab row at y. Returns its rect."""
    hh = f.h3.get_height() / theme.K
    h = T(30)
    w = search_pill_width(f, label)
    r = pygame.Rect(round(right - w), round(y + hh / 2 - h / 2), round(w), h)
    rrect(c, theme.BG2, r, h // 2)
    button_glyph(c, f, "Y", r.left + 6, r.centery - 11)
    text(c, f.small, label, (r.left + 34, r.centery), theme.DIM, "midleft")
    if app is not None and on_tap:
        app.hit(r, on_tap)
    return r


RAIL_ON = 13                # the current letter's disc's radius (grows with the text): 26 px and more across


def rail_sample(n, cur, fit):
    """Which of n letters a rail with room for fit shows: all when they fit, else fit of them
    evenly spread from the first to the last, the current one (index cur) always among them."""
    if n <= fit:
        return list(range(n))
    fit = max(2, fit)
    picks = sorted({round(k * (n - 1) / (fit - 1)) for k in range(fit)})
    if cur is not None and 0 <= cur < n and cur not in picks:
        near = min(range(1, len(picks) - 1), key=lambda k: abs(picks[k] - cur), default=None)
        if near is not None:
            picks[near] = cur
        picks.sort()
    return picks


def rail(c, f, cx, top, bottom, labels, cur, width=RAIL_W, special=None):
    """A letter rail down x = cx from top to bottom: the letters in small DIM at the text's
    step, the current one (index cur) larger, h3 in ink on an ACCENT disc 26 px+ across, with room
    of its own so nothing overlaps; more than fit: evenly sampled from the first to the last (the
    current among them), never cut at the foot. special(c, center, colour, size) draws a label
    that isn't a letter (labels[k] is None). Returns [(k, rect)] as drawn."""
    pitch = T(RAIL_PITCH)
    on_r = T(RAIL_ON)
    big = max(pitch, 2 * on_r + 4)
    fit = max(1, int((bottom - top - (big - pitch)) // pitch)) if cur is not None else max(1, int((bottom - top) // pitch))
    picks = rail_sample(len(labels), cur, fit)
    out = []
    y = top
    for k in picks:
        h = big if k == cur else pitch
        cy = y + h / 2
        lab = labels[k]
        if k == cur:
            circle(c, theme.ACCENT, (cx, cy), on_r)
            ink = theme.ink_on(theme.ACCENT)
            if lab is None:
                special(c, (cx, cy), ink, on_r * 0.6)
            else:
                text(c, f.h3, lab, (cx, cy), ink, "center")
        elif lab is None:
            special(c, (cx, cy), theme.DIM, T(6))
        else:
            text(c, f.small, lab, (cx, cy), theme.DIM, "center")
        out.append((k, pygame.Rect(round(cx - width / 2), round(y), width, round(h))))
        y += h
    return out


def letter_rail(c, f, top, bottom, letters, cur, app=None, on_tap=None):
    """L2/R2's letters down the right (rail()). on_tap(letter) with app. Returns [(letter, rect)]
    as drawn."""
    letters = list(letters)
    at = letters.index(cur) if cur in letters else None
    out = []
    for k, r in rail(c, f, RAIL_X, top, bottom, letters, at):
        if app is not None and on_tap:
            app.hit(r, lambda ch=letters[k]: on_tap(ch))
        out.append((letters[k], r))
    return out


def tab_top(hero):
    """The tab row's y under a compact hero."""
    return hero.bottom + 18


def content_top(ty):
    """Where the covers or rows start under a tab row at ty."""
    return ty + T(44)


# ------------------------------------------------------------------ the exception marks

def busy_bar(c, rect, frac):
    """A download's 4 px BLUE bar inside a cover's foot, on a quiet strip so it reads on any art."""
    r = pygame.Rect(rect)
    rrect(c, theme.BG, (r.left + 5, r.bottom - 16, r.width - 10, 11), 5)
    meter(c, (r.left + 8, r.bottom - 13, r.width - 16, 5), [(max(0.0, min(1.0, frac or 0.0)), theme.BLUE)])


def alert_mark(c, center, r=None):
    """Needs you: state_mark's "failed" (a RED disc with an exclamation mark: a failed download)."""
    state_mark(c, "failed", center, r - 1 if r else None)


def game_tile(c, app, rom, rect, focused, exc, picked=None, more=0):
    """A game in the Covers look: its cover (lifted inside the focus ring when focused); the tick
    when it's here (exc[0] == "here"), a bar while it downloads ("busy", frac), the red mark when
    it failed ("failed"); picked True/False: a pick box at the top left; more: "+more" at the top
    right (the other versions an entry stands for)."""
    kind = exc[0] if exc else None
    r = cover_tile(c, app, rom, rect, focused, on_box=kind == "here", badge=more)
    if kind == "busy":
        busy_bar(c, r, exc[2] if len(exc) > 2 else 0)
    elif kind == "failed":
        k = cover_badge_r(r)
        ctr = (r.right - k - 5, r.bottom - k - 5)
        circle(c, theme.BG, ctr, k + 3)
        alert_mark(c, ctr, k + 1)
    if picked is not None:
        tick_box(c, (r.left + 14, r.top + 14), picked)
    return r


def blank_tile(c, rect):
    """A cover's place while its page loads."""
    rrect(c, theme.BG2, rect, 8)


def row_box(c, rect, focused, radius=8):
    """A list row's box: PANEL; focused PANEL_HI inside the focus ring."""
    rrect(c, theme.PANEL_HI if focused else theme.PANEL, rect, radius)
    if focused:
        focus_ring(c, rect, radius)


def game_row(c, app, rom, rect, focused, exc, col="", picked=None, slot="game-row"):
    """A game in the List look: a 24-wide cover, the title (body; it slides when focused and too
    long), then from the right: the size (small DIM), the exception (the tick and "Here", or the
    empty ring and "Not here" in a list where most are here, a bar and
    its percent, the red mark and why, or words such as "Waits for space" in exc[3]'s colour) and
    col (the region or the platform's short name, small DIM). picked True/False: a pick box in the
    cover's place."""
    f = app.fonts
    r = pygame.Rect(rect)
    row_box(c, r, focused)
    cy = r.centery
    ch = min(r.height - 8, 32)
    if picked is not None:
        tick_box(c, (r.left + 18, cy), picked)
    else:
        cover(c, app, rom, (r.left + 6, cy - ch // 2, 24, ch), radius=3, label=False)
    bg = theme.PANEL_HI if focused else theme.PANEL
    size = human_size(app.rom_bytes(rom)) if rom.get("fs_size_bytes") is not None or app.details.get(rom["id"]) \
        else ""
    if size:
        text(c, f.small, size, (r.right - 14, cy), theme.DIM, "midright")
    sx = r.right - 14 - SIZE_W - STATE_W
    kind = exc[0] if exc else None
    if kind in ("here", "absent"):
        state_mark(c, kind, (sx + mark_r(), cy))
        if exc[1]:
            text(c, f.small, exc[1], (sx + mark_room(), cy), theme.TEXT if kind == "here" else theme.DIM, "midleft",
                 maxw=STATE_W - mark_room() - 4)
    elif kind == "busy" and (len(exc) < 3 or exc[2] is None):      # busy with no measure: the mark, its words
        state_mark(c, "busy", (sx + mark_r(), cy))
        fit_line(c, exc[1], (sx + mark_room(), cy), theme.DIM, STATE_W - mark_room() - 4, (f.small, f.tiny), "midleft",
                 bg=bg, slot=(slot, "busy", rom["id"]))
    elif kind == "busy":
        meter(c, (sx, cy - 2, 90, 4), [(max(0.0, min(1.0, exc[2] or 0.0)), theme.BLUE)])
        fit_line(c, exc[1], (sx + 100, cy), theme.DIM, STATE_W - 104, (f.small, f.tiny), "midleft", bg=bg,
                 slot=(slot, "busy", rom["id"]))
    elif kind == "failed":
        alert_mark(c, (sx + mark_r(), cy))
        fit_line(c, exc[1], (sx + mark_room(), cy), theme.RED, STATE_W - mark_room() - 4, (f.strong, f.small, f.tiny),
                 "midleft", bg=bg, slot=(slot, "failed", rom["id"]))
    elif kind == "words":                     # a wait (AMBER) has the clock mark, the rest "none"'s
        state_mark(c, "waiting" if len(exc) > 3 and exc[3] == theme.AMBER else "none", (sx + mark_r(), cy))
        fit_line(c, exc[1], (sx + mark_room(), cy), exc[3] if len(exc) > 3 else theme.DIM,
                 STATE_W - mark_room() - 4, (f.small, f.tiny), "midleft", bg=bg, slot=(slot, "words", rom["id"]))
    left = sx - 24
    if app.cfg.get("ratings", True):          # RomM's rating in a column of its own: the number alone, no box
        score = game_score(app, rom)
        if score is not None:
            text(c, f.small, str(score), (left, cy), theme.DIM, "midright")
        left -= T(SCORE_W)
    if col:
        left = text(c, f.small, col, (left, cy), theme.DIM, "midright", maxw=260).left
    tx = r.left + 44
    marquee(c, f.body, rom_title(rom), (tx, cy), theme.TEXT if focused else theme.DIM, maxw=max(40, left - 24 - tx),
            focused=focused,
            anchor="midleft", key=rom["id"], bg=bg, slot=slot)
    return r


def blank_row(c, f, rect):
    """A row's place while its page loads."""
    r = pygame.Rect(rect)
    rrect(c, theme.PANEL, r, 8)
    text(c, f.body, "…", (r.left + 44, r.centery), theme.FAINT, "midleft")


def look_label(look):
    """A look's name as the menu and Settings say it."""
    return {"covers": _("Covers"), "compact": _("Compact")}.get(look, _("List"))


SHORT_PLATFORMS = {"Nintendo Entertainment System": "NES", "Super Nintendo Entertainment System": "SNES",
                   "Family Computer": "Famicom", "Game Boy Advance": "GBA", "Game Boy Color": "GBC",
                   "Sega Mega Drive/Genesis": "Mega Drive", "Sega Genesis/Mega Drive": "Mega Drive",
                   "Sega Master System": "Master System", "TurboGrafx-16/PC Engine": "PC Engine",
                   "PC Engine/TurboGrafx-16": "PC Engine", "Nintendo Switch": "Switch", "Nintendo 64": "N64",
                   "Nintendo GameCube": "GameCube", "Nintendo DS": "DS", "Nintendo 3DS": "3DS",
                   "Sony PlayStation": "PS1", "PlayStation": "PS1", "PlayStation 2": "PS2",
                   "Sony PlayStation 2": "PS2", "PlayStation 3": "PS3", "Sony PlayStation 3": "PS3",
                   "PlayStation 4": "PS4", "Sony PlayStation 4": "PS4", "PlayStation Vita": "PS Vita",
                   "PlayStation Portable": "PSP", "Sony PlayStation Portable": "PSP", "Sega Dreamcast": "Dreamcast",
                   "Sega Saturn": "Saturn", "Sega Game Gear": "Game Gear", "Neo Geo Pocket Color": "NGPC"}


def short_platform(name):
    """A platform's name short enough for a column or a pill ("NES", "GBA"); the name itself
    when it's short already or has no common short form."""
    return SHORT_PLATFORMS.get(name, name)
