"""Spotlight: the screen language of every browsing screen. A hero across the top shows
whatever has the focus (a game, a collection, a list, a place); under it a tab row, then a
shelf, a grid or a list moves that focus.

    hero = hero_rect("full")                                   # or "compact" over a grid
    art = game_art(c, app, rom, hero, shots=n, shown=i)        # the right: screenshot, faded
    hero_words(c, f, hero, title, meta, lead=(_("Your note"), note), body=summary,
               chip=_("Playing"), facts=["Puzzle", "1 or 2 players"], progress=(.4, "40% done"),
               state=game_mark(app, rom))                       # the left, top down
    tab_row(c, f, hero.bottom + 18, [("all", "All", "12"), ...], "all", note="Newest first")
    sh = SpotShelf(); sh.draw(c, app, slots, y, sel, tile=..., on_tap=...)
    places_row(c, f, [("Search", ""), ("Platforms", "15")], y, focus=0)

Everything is in logical units at scale 1 (1280x720); a height that holds text grows with the
text size (theme.T, draw.leading), so Large and Extra large need nothing of the caller. Colours
come from theme only. Derived art (faded screenshots, soft covers) is made once per item and
kept with the covers' scaled copies (tiles.art_variant), under their memory budget: nothing is
scaled or blurred per frame. A hero too big for this box's budget is drawn without its art.

Rules the words follow (the owner's amendments to the spec):
- The title's top is pinned; the parts flow down from it; nothing is centred vertically, so
  moving along a shelf never makes the words jump.
- Meta and the state line are body text in DIM or TEXT; a count is "4 of 12 here".
- The body is whole sentences only (whole_sentences): never cut mid-word, never an "…".
- State marks are shapes: a tick (on this box), an empty ring (not here), a progress bar
  (downloading). ACCENT is for focus and the state chip only."""
import math
import re
from collections import OrderedDict

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v
from rbui import draw, theme
from rbui.theme import mix, S, SR, T, W
from rbui.draw import (_clip_to, _fade, button_glyph, card, chevron, circle, fit_line, fitting_font, focus_box, glyph_width,
                       installed_mark, leading, measure, meter, polygon, polyline, rrect, scroll_text, smooth_scale, text, wrap)
from rbui.widgets.chips import _slide, FADE_W, MIN_PAD, pill_rects
from rbui.widgets.hero import _game_case, rom_year, time_left
from rbui.widgets.tiles import art, art_variant, cover, crop_to, mosaic, shot

# ------------------------------------------------------------------ the frame

M = 48                      # the margin, both sides
TEXT_W = 540                # the hero's words column (about 60 characters of body text)
ART_W = 680                 # the hero's art, at the right edge
HERO_TOP = 65               # under the app bar's rule
HERO_H = {"full": 356, "compact": 236, "strip": 232}
PIN = {"full": 22, "compact": 22, "strip": 22}      # the title's top, under the hero's top: one line for every hero
TAB_UNDER_HERO = 18         # from the hero's foot to the tab row
GAP = {"full": 18, "compact": 12, "strip": 12}      # between the words' parts
FOOT = {"full": 22, "compact": 14, "strip": 14}     # kept clear at the hero's foot
MAX_BODY = {"full": 4, "compact": 2, "strip": 2}    # body lines at most (a collection: 3 on a full hero)
ART_SHARE = 0.25            # a hero's art is drawn only when one copy takes at most this much of COVER_BUDGET
ART_FADE_LEFT, ART_FADE_BOTTOM = 0.6, 120           # the screenshot fades into BG: 60 % from the left, 120 up
SOFT_VEIL, SOFT_FADE_LEFT = 150, 0.55               # a cover blown up soft: the BG over it, its left fade
THUMB_W, THUMB_H, THUMB_GAP = 96, 72, 10            # the screenshot strip
THUMB_CLEAR = 16            # between the strip's dots and the art's foot
THUMB_MAX = 4
CHIP_H, CHIP_PAD = 30, 12   # the state chip
TAB_GAP = 26                # between tabs
TAB_UNDER, TAB_LINE = 5, 3  # the active tab's underline: below the text, its height
TILE = (88, 117)            # a cover on a shelf
PER = 11                    # covers across a shelf
CARD_H, CARD_GAP, CARDS = 117, 16, 4                # collection cards on Home
PLACE_H, PLACE_GAP = 34, 10                         # the places row
PLACE_PAD = 14              # a place's words keep this much air each side in a row of equal pills


def hero_rect(size="full", top=HERO_TOP, height=None):
    """The hero's rect: the full width, from top, HERO_H[size] tall (height: another)."""
    return pygame.Rect(0, top, W, HERO_H[size] if height is None else height)


def hero_grow(size):
    """What a hero gives up to larger text, the same on every screen of its size: a tall one
    (Home, a game's page, Game night) what Home's tab row and places row grow by and the places
    row's air; a compact one what its tab row grows by. So there are two hero heights at any text
    size, and the tab row stands at one y for each."""
    if size == "full":
        return (T(40) - 40) + (T(PLACE_H) - PLACE_H) + 8
    return T(44) - 44


def hero_frame(size="compact"):
    """(hero, the tab row's y): the one frame every screen with a hero of size uses."""
    hero = hero_rect(size, height=HERO_H[size] - hero_grow(size))
    return hero, hero.bottom + TAB_UNDER_HERO


def art_rect(hero):
    """Where the hero's art goes: the right ART_W of it, full height."""
    return pygame.Rect(W - ART_W, hero.top, ART_W, hero.height)


# ------------------------------------------------------------------ words: grammar

SENTENCE_END = re.compile(r"[\u3002\uff01\uff1f]|;(?=\s)|[.!?](?=[\"'”’)\]]*(?:\s+(?![a-z])|$))")
_SENTENCES = OrderedDict()  # (font, text, width, lines) -> the lines


def plain(s):
    """RomM's text (Markdown in a note, line breaks in a summary) as one plain paragraph."""
    s = s or ""
    if any(ch in s for ch in "*_`#[") or "\n" in s:
        s = " ".join(t for _k, t in rommlib.release_note_lines(s) if t)
    return " ".join(s.split())


def whole_sentences(font, s, width, max_lines):
    """s in at most max_lines lines of width, cut after the last whole sentence that fits
    (".", "!", "?", or ";" which then ends with "."). All of s when it fits. [] when not even
    its first sentence fits: never a word cut short, never an "…". Cached."""
    s = plain(s)
    key = (id(font), s, width, max_lines)
    got = _SENTENCES.get(key)
    if got is not None:
        _SENTENCES.move_to_end(key)
        return got
    out = []
    if s and max_lines > 0:
        lines = wrap(font, s, width, whole_words=True)
        if len(lines) <= max_lines:
            out = lines
        else:
            for m in reversed(list(SENTENCE_END.finditer(s))):
                part = s[:m.end()].rstrip()
                if part.endswith(";"):
                    part = part[:-1].rstrip() + "."
                lines = wrap(font, part, width, whole_words=True)
                if len(lines) <= max_lines:
                    out = lines
                    break
    _SENTENCES[key] = out
    if len(_SENTENCES) > 256:
        _SENTENCES.popitem(last=False)
    return out


def here_count(here, total):
    """The one grammar for how much of a set is on this box: "4 of 12 here", "All 12 here",
    "Here" (a set of one). "" for an empty set."""
    if total <= 0:
        return ""
    if here >= total:
        return _("Here") if total == 1 else _("All {:,} here").format(total)
    return _n("{here:,} of {total:,} here", "{here:,} of {total:,} here", total).format(here=here, total=total)


def here_sentence(here, total, rest=None, free=None):
    """The hero's state line for a set (a collection, a list): "4 of 12 on this box, the rest is
    4.1 GB, it fits" (or "…, more than is free"; without rest known, the count alone), "All 12 on
    this box", "On this box" (a set of one)."""
    if total <= 0:
        return ""
    if here >= total:
        return _("On this box") if total == 1 else _("All {:,} on this box").format(total)
    if rest is None or free is None:
        return _n("{here:,} of {total:,} on this box", "{here:,} of {total:,} on this box", total).format(
            here=here, total=total)
    if rest <= free:
        return _n("{here:,} of {total:,} on this box, the rest is {size}, it fits",
                  "{here:,} of {total:,} on this box, the rest is {size}, it fits", total).format(
            here=here, total=total, size=human_size(rest))
    return _n("{here:,} of {total:,} on this box, the rest is {size}, more than is free",
              "{here:,} of {total:,} on this box, the rest is {size}, more than is free", total).format(
        here=here, total=total, size=human_size(rest))


def set_mark(here, total):
    """The state mark for a set: "here" (all of it), "some", or "absent" (none)."""
    return "here" if total and here >= total else "some" if here else "absent"


def players_fact(count):
    """RomM's player count as a fact: "1 player", "1 or 2 players", "Up to 4 players"; "" unknown."""
    n = rommlib.max_players(count)
    if n <= 0:
        return ""
    if n == 1:
        return _("1 player")
    if n == 2:
        return _("1 or 2 players")
    return _n("Up to %d player", "Up to %d players", n) % n


def game_meta(app, rec):
    """A game's meta line: "Platform, year, developer" (what's known)."""
    md = rec.get("metadatum") or {}
    pl = app.platform_by_id.get(rec.get("platform_id")) or {}
    year = rom_year(rec)
    dev = next((d for d in (md.get("developers") or md.get("companies") or []) if isinstance(d, str)), "")
    return ", ".join(b for b in (pl.get("display_name") or pl.get("name") or rec.get("platform_display_name") or "",
                                 year, dev) if b)


def game_facts(rec, me=None):
    """(facts, progress) for a game's plain facts line: up to two genres, how many play, your
    RetroAchievements ("3 of 8 achievements", with an RA account linked in RomM); progress is
    (fraction, "55% done") from your RomM completion, or None."""
    md = rec.get("metadatum") or {}
    out = [g for g in (md.get("genres") or rec.get("genres") or [])[:2] if isinstance(g, str) and g]
    p = players_fact(md.get("player_count"))
    if p:
        out.append(p)
    prog = rommlib.ra_progress(me, rec) if me else None
    if prog and prog["total"]:
        out.append(_n("{earned:,} of {total:,} achievement", "{earned:,} of {total:,} achievements",
                      prog["total"]).format(earned=prog["earned"], total=prog["total"]))
    done = rommlib.user_status(rec)["completion"]
    progress = (min(100, done) / 100.0, _("%d%% done") % min(100, done)) if done > 0 else None
    return out, progress


SCORE_GAP = 12              # between a line's words and the score after them
SCORE_PAD = 7               # a score's number to its box's sides


def game_score(app, rec):
    """RomM's rating of a game for score_box, 1 to 100 (rommlib.rating: the average of the sources
    that score it, which a list's records carry too); None when it has none, or with Settings'
    Game ratings off."""
    return rommlib.rating(rec) if app.cfg.get("ratings", True) else None


def score_width(f, score):
    return measure(f.small, str(score)) + 2 * SCORE_PAD


def score_box(c, f, score, x, cy):
    """RomM's rating as it shows everywhere: the number out of 100 in small TEXT in an outlined
    box (a critic's score card; never stars, which are your own rating), its left at x, centred
    on cy. Returns its rect."""
    sh = f.small.get_height() / theme.K
    r = pygame.Rect(round(x), round(cy - (sh + 4) / 2), round(score_width(f, score)), round(sh + 4))
    rrect(c, mix(theme.BG, theme.TEXT, 0.5), r, 5, 1)
    text(c, f.small, str(score), r.center, theme.TEXT, "center")
    return r


def scored_line(c, f, s, pos, color, width, fonts, slot, score=None):
    """fit_line(s) in width with the game's score (score_box) after its words: the words give
    the box its room, so a long line shrinks or slides a little sooner. score None: the line alone."""
    if score is None:
        return fit_line(c, s, pos, color, width, fonts, bg=theme.BG, slot=slot)
    room = width - SCORE_GAP - score_width(f, score)
    font = next((ft for ft in fonts if measure(ft, s) <= room), None)
    r = fit_line(c, s, pos, color, room, fonts, bg=theme.BG, slot=slot)
    end = pos[0] + (measure(font, s) if font else room)
    fh = (font or fonts[-1]).get_height() / theme.K
    score_box(c, f, score, end + SCORE_GAP, pos[1] + fh / 2 + 1)
    return r


def game_lead(rec, user_id=None, why=None):
    """The hero's lead: (label, words): your newest RomM note on it, else RomM's reason it
    recommends it; None for neither."""
    notes = rommlib.my_notes(rec, user_id) if rec.get("all_user_notes") else []
    for n in notes:
        words = draw.literal(plain(n.get("content") or n.get("title")))
        if words:
            return _("Your note"), words
    if why:
        return _("Why"), why
    return None


def a_verb(app, rom, status=None):
    """What A does on a game in a shelf, grid or list, as its hint says it: "Play now" when it's on
    this box; "Open to download" when it isn't (its page, where A downloads it: the hint names the
    way to the game); "Open" (its page) while it's on its way, paused or failed. A never downloads
    or pauses from a shelf."""
    case, _system, j, _frac = _game_case(app, rom, status)
    if case == "installed":
        return _("Play now")
    if case == "missing" and (j is None or j.state != rommlib.Job.PAUSED):
        return _("Open to download")
    return _("Open")


def game_mark(app, rom, status=None, free=None):
    """Where a game stands, for the hero's state line: (mark, words, progress or None). mark:
    "here" (the tick), "absent" (an empty ring), "busy" (a download: the bar), "failed",
    "none" (no system for it). free: bytes free here (default: the roms folder's). A game not
    here says what getting it takes, in the game page's words: "Not on this box: 512 KB to
    download, 599.8 GB free"."""
    case, system, j, frac = _game_case(app, rom, status)
    if case == "nosystem":
        return "none", _("No Batocera system for this platform"), None
    if case == "installed":
        return "here", _("On this box, in roms/%s") % system, None
    if case == "active":
        if j.state == rommlib.Job.DOWNLOADING:
            left = (j.total_bytes - j.done_bytes) / j.speed if j.speed and j.total_bytes else None
            if left is not None and not getattr(j, "stalled", lambda: 0)():
                return "busy", _("Downloading %(percent)d%%, %(left)s left") % {
                    "percent": frac * 100, "left": time_left(left, about=False)}, frac
            return "busy", _("Downloading %d%%") % (frac * 100), frac
        return "waiting", _v(j.state), None
    if case == "failed":
        return "failed", _("Download failed"), None
    if j is not None and j.state == rommlib.Job.PAUSED:
        return "paused", _("Paused at %d%%") % (100 * j.done_bytes / j.total_bytes) if j.total_bytes else _("Paused"), None
    size = app.rom_bytes(rom)
    free = app.free_space() if free is None else free
    if not free:
        return "absent", _("Not on this box: {size} to download").format(size=human_size(size)), None
    if size and size > free:
        return "absent", _("Not on this box: {size} to download, more than the {free} free here").format(
            size=human_size(size), free=human_size(free)), None
    return "absent", _("Not on this box: {size} to download, {free} free").format(
        size=human_size(size), free=human_size(free)), None


# ------------------------------------------------------------------ words: drawing

STATE_MARKS = ("here", "absent", "some", "busy", "waiting", "paused", "failed", "warn", "none")
MARK_R = 7                  # a state mark's radius at text 1.0: it grows with the text (mark_r), never smaller


def mark_r(r=None):
    """A state mark's radius: r, but never under MARK_R at the text size (14 px across and more at
    Default; larger with Large and Extra large text), so its shape reads from the couch."""
    least = MARK_R * theme.TEXT_SCALE
    return least if r is None else max(r, least)


def state_mark(c, mark, center, r=None, frac=None):
    """A state's mark: one set of glyphs, each its own shape at any size, so no state rests on
    colour alone (or on a blank: an absent game keeps its ring). "here" a filled disc with a tick
    (GREEN); "absent" an empty ring; "some" a GREEN disc with only its left half filled (part of a set here);
    "busy" a ring filling clockwise round a dot (BLUE; frac, else a quarter); "waiting" a ring with
    clock hands (queued, waiting for space or to unpack); "paused" a ring with two bars; "failed" a
    triangle with an exclamation mark (RED); "warn" a diamond with one (AMBER: what may well be
    fine); "none" a ring struck through (no system for it). r: at least mark_r()."""
    r = mark_r(r)
    x, y = center
    w = (2 if r < 9 else 2.5) + (0.5 if theme.light_theme() else 0)    # the ring's line (firmer on a pale ground)
    if mark == "here":
        installed_mark(c, center, r + 1)
    elif mark == "busy":
        circle(c, theme.LINE, center, r, w)
        f = 0.25 if frac is None else max(0.08, min(1.0, frac))
        if f >= 0.999:
            circle(c, theme.BLUE, center, r, w + 0.5)
        else:                                   # the ring's done part, clockwise from the top
            n = max(3, int(24 * f))
            ang = [-math.pi / 2 + 2 * math.pi * f * k / n for k in range(n + 1)]
            t = w + 0.5
            pts = [(x + r * math.cos(a), y + r * math.sin(a)) for a in ang] + \
                  [(x + (r - t) * math.cos(a), y + (r - t) * math.sin(a)) for a in reversed(ang)]
            polygon(c, theme.BLUE, [(S(px), S(py)) for px, py in pts])
        circle(c, theme.BLUE, center, max(1.5, r * 0.3))
    elif mark == "waiting":
        circle(c, theme.DIM, center, r, w)
        polyline(c, theme.DIM, [(x, y - r * 0.55), (x, y), (x + r * 0.45, y)], 2)     # the clock's hands
    elif mark == "paused":
        circle(c, theme.DIM, center, r, w)
        for dx in (-r * 0.3, r * 0.3):
            rrect(c, theme.DIM, (x + dx - 1, y - r * 0.42, 2, r * 0.84), 1)
    elif mark == "failed":                      # a triangle: never the tick's disc in another colour
        d = r + 1.5
        polygon(c, theme.RED, [(S(x), S(y - d)), (S(x + d * 1.12), S(y + d * 0.86)), (S(x - d * 1.12), S(y + d * 0.86))])
        _bang(c, x, y + d * 0.18, r * 0.95)
    elif mark == "warn":                        # a diamond: never only amber against failed's red
        d = r + 2
        polygon(c, theme.AMBER, [(S(x), S(y - d)), (S(x + d), S(y)), (S(x), S(y + d)), (S(x - d), S(y))])
        _bang(c, x, y, r + 1)
    elif mark == "some":                        # a half-filled disc: the here tick's green, half of it
        rr = r + 1                              # (as big as the here mark)
        circle(c, theme.GREEN, center, rr, w)
        k = 16                                  # the left half, solid to the edge
        ang = [math.pi / 2 + math.pi * i / k for i in range(k + 1)]
        polygon(c, theme.GREEN, [(S(x + rr * math.cos(a)), S(y + rr * math.sin(a))) for a in ang])
    elif mark == "none":
        circle(c, theme.DIM, center, r, w)
        polyline(c, theme.DIM, [(x - r * 0.7, y + r * 0.7), (x + r * 0.7, y - r * 0.7)], 2)
    else:
        circle(c, theme.DIM, center, r, w)


def _bang(c, x, y, r):
    """An exclamation mark in BG on a mark of radius r."""
    rrect(c, theme.BG, (x - 1, y - r * 0.6, 2, r * 0.72), 1)
    rrect(c, theme.BG, (x - 1, y + r * 0.3, 2, 2), 1)


def two_lines(font, s, width):
    """s on two lines of whole words when it's too long for one, else None (one line, or more
    than two: the caller's one-line way)."""
    if not s or measure(font, s) <= width:
        return None
    rows = wrap(font, s, width)
    if len(rows) == 2 and all(measure(font, r) <= width for r in rows):
        return rows
    return None


def no_lone_clause(font, s, width):
    """s without its last ", clause" when that clause would stand alone on a second line ("…,
    599.8 GB free" wrapping to "599.8 GB free") and the rest fits one: a line never ends with a
    leftover; else s."""
    if not s or ", " not in s or measure(font, s) <= width:
        return s
    head, _sep, last = s.rpartition(", ")
    if measure(font, head) <= width and wrap(font, s, width)[1:] == [last]:
        return head
    return s


def mark_room():
    """Where a line's words start after its state mark: the mark's width and 8 of air."""
    return round(2 * mark_r() + 9)


def a_lead_w(f, verb):
    """How wide a_lead draws: the A glyph, 8, the verb and " · "."""
    return glyph_width(f, "A") + 8 + measure(f.body, verb + " · ")


def hang_w(f, verb=None):
    """Where a state line's second line starts: under the verb (after the A glyph) when led by
    one, else under the words (after the mark)."""
    return glyph_width(f, "A") + 8 if verb else mark_room()


def a_lead(c, f, x, y, verb):
    """A state line's lead: the A glyph (the pad's own, as in the hint bar), what A does in body
    TEXT, then " · " before the facts behind it. y: the line's top. Returns its width."""
    bh = f.body.get_height() / theme.K
    g = button_glyph(c, f, "A", x, y + bh / 2 - 11)
    r = text(c, f.body, verb, (x + g + 8, y), theme.TEXT)
    text(c, f.body, " · ", (r.right, y), theme.DIM)
    return a_lead_w(f, verb)


def state_lines(f, words, width=TEXT_W, verb=None):
    """How many lines state_line takes for words (1, or 2 when they wrap by whole words)."""
    if verb:
        room = width - a_lead_w(f, verb)
        return 2 if two_lines(f.body, no_lone_clause(f.body, words, room), room) else 1
    return 2 if two_lines(f.body, no_lone_clause(f.body, words, width - mark_room()), width - mark_room()) else 1


def state_line(c, f, x, y, mark, words, frac=None, width=TEXT_W, verb=None, one_line=False):
    """The state line: its mark, then the words in body (TEXT when the game is here, else DIM),
    onto a second line by whole words when they're too long for one (state_lines; one_line: a
    size down instead, where the place has room for one line only, the Compact look's strip); a download's
    bar 16 right of the words on the last line (shorter, or none, when the words leave little
    room), so no state moves what's under it. Returns the line's rect."""
    lh = f.body.get_height() / theme.K
    if verb:                                    # led by what A does: "(A) Play now · on this box, …"
        tx = a_lead(c, f, x, y, verb)
    else:
        state_mark(c, mark, (x + mark_r(), y + lh / 2), frac=frac)
        tx = mark_room()
    col = theme.TEXT if mark == "here" else theme.DIM
    words = no_lone_clause(f.body, words, width - tx)
    rows = None if one_line else two_lines(f.body, words, width - tx)
    if rows:
        L = leading(f.body, 28)
        text(c, f.body, rows[0], (x + tx, y), col)
        r = text(c, f.body, rows[1], (x + hang_w(f, verb), y + L), col)      # under the verb, not hanging
        if frac is not None:
            room = x + width - (r.right + 16)
            if room >= 48:
                meter(c, (r.right + 16, y + L + lh / 2 - 2, min(160, room), 4), [(frac, theme.BLUE)])
        return pygame.Rect(x, y, width, int(L + lh + 0.999))
    r = fit_line(c, words, (x + tx, y), col, width - tx, (f.body, f.small), bg=theme.BG,
                 slot=("state-line", x, y))
    if frac is not None:
        room = x + width - (r.right + 16)
        if room >= 48:
            meter(c, (r.right + 16, y + lh / 2 - 2, min(160, room), 4), [(frac, theme.BLUE)])
    return pygame.Rect(x, y, width, int(lh + 0.999))


def state_chip(c, f, label, pos, h=None):
    """The state chip (the only pill in the hero): Playing, On your backlog, New in RomM,
    Favourite. pos: its topleft. Returns its rect."""
    h = T(CHIP_H) if h is None else h
    w = int(measure(f.small, label)) + 2 * CHIP_PAD
    r = pygame.Rect(int(pos[0]), int(pos[1]), w, h)
    # a tint and an outline, never focus's lifted fill: a label, not something to press
    rrect(c, mix(theme.BG, theme.ACCENT, 0.10), r, h // 2)
    rrect(c, theme.ACCENT_HI if theme.light_theme() else mix(theme.BG, theme.ACCENT_HI, 0.55), r, h // 2, 1)
    text(c, f.small, label, r.center, theme.ACCENT_HI, "center")
    return r


def facts_line(c, f, x, y, h, facts, progress=None, chip=None, width=TEXT_W):
    """One line: the state chip, the plain facts in small DIM joined with ", " (a fact that
    doesn't fit is left out whole), then progress as words and a thin meter. h: the line's
    height (the chip's). Returns the x after the last thing drawn."""
    right = x + width
    cx = x
    if chip:
        cx = state_chip(c, f, chip, (x, y), h).right + 14
    sh = f.small.get_height() / theme.K
    ty = y + (h - sh) / 2
    shown = []
    pw = (measure(f.small, progress[1]) + 10 + 64) if progress else 0
    for k in range(len(facts)):
        trial = ", ".join(shown + [facts[k]])
        if cx + measure(f.small, trial) + (14 + pw if progress else 0) <= right:
            shown.append(facts[k])
    if shown:
        cx = text(c, f.small, ", ".join(shown), (cx, ty), theme.DIM).right + 14
    if progress and cx + measure(f.small, progress[1]) <= right:
        cx = text(c, f.small, progress[1], (cx, ty), theme.DIM).right + 10
        if cx + 24 <= right:
            meter(c, (cx, y + h / 2 - 2, min(64, right - cx), 4), [(progress[0], theme.GREEN)])
            cx += min(64, right - cx)
    return cx


def lead_rows(f, label, words, width=TEXT_W, lines=2):
    """The lead's lines: whole sentences when they fit in `lines`; else (RomM's reasons, "Because
    you played X · a genre · a decade") as many whole " · " parts as fit; else none. Never cut."""
    room = width - 16 - (measure(f.small, label) + 14)
    got = whole_sentences(f.body, words, room, lines)
    cut_at_semicolon = got and plain(words).startswith(" ".join(got)[:-1] + ";")
    if got and not cut_at_semicolon:          # (your note's own words: never a ";" made into a full stop)
        return got
    parts = plain(words).split(" · ")
    while parts:
        rows = wrap(f.body, " · ".join(parts), room, whole_words=True)
        if len(rows) <= lines:
            return rows
        parts.pop()
    return []


def lead_rule():
    """The quote rule beside a note, a reason or help: a quiet line between the ground and the
    text (rows.lead_rule_color's), never the accent (that's the focus's)."""
    return mix(theme.BG, theme.TEXT, 0.35)


def lead_block(c, f, x, y, label, words, width=TEXT_W, lines=2):
    """The lead: the quote rule the height of its lines, label in small DIM, then up to `lines`
    lines of body TEXT (whole sentences when they fit, else whole words). Returns the height."""
    lw = measure(f.small, label) + 14
    L = leading(f.body, 28)
    rows = lead_rows(f, label, words, width, lines)
    if not rows:
        return 0
    bh = f.body.get_height() / theme.K
    rrect(c, lead_rule(), (x, y + 3, 3, L * (len(rows) - 1) + bh - 6), 1)      # (one quote rule everywhere)
    text(c, f.small, label, (x + 16, y + (bh - f.small.get_height() / theme.K)), theme.DIM)
    for k, ln in enumerate(rows):
        text(c, f.body, ln, (x + 16 + lw, y + k * L), theme.TEXT)
    return L * (len(rows) - 1) + bh


def hero_words(c, f, hero, title, meta="", lead=None, body="", chip=None, facts=(), progress=None, state=None,
               size="full", max_body=None, pending=False, x=M, width=TEXT_W, slot="hero", score=None):
    """The hero's words, top down from a pinned title: title (h1, one line: a size smaller, then
    sliding, when long; score: a game's rating in its box after it), meta (body DIM), the lead
    (label, words) by an accent rule, the body in
    whole sentences in what room is left (at most max_body lines, default MAX_BODY[size]), the
    facts line (the state chip, plain facts, progress), the state line (mark, words, frac).
    pending: the record is still loading: title and meta only, the rest left blank (it comes in
    under them: nothing above moves). When room is short (large text) the body goes first, then
    the lead's second line, the lead, the facts line; with no lead, a body whose first sentence
    doesn't fit in body type is tried in small before it goes. Returns the y under the last part."""
    gap = GAP[size]
    y = hero.top + PIN[size]
    th = f.h1.get_height() / theme.K
    scored_line(c, f, title, (x, y), theme.TEXT, width, (f.h1, f.h2), (slot, "title"), score)
    y += th + 5
    bh = f.body.get_height() / theme.K
    L = leading(f.body, 28)
    if meta:
        rows = two_lines(f.body, meta, width)        # too long for one line: two of whole words
        if rows:
            for k, ln in enumerate(rows):
                text(c, f.body, ln, (x, y + k * L), theme.DIM)
            y += L
        else:
            fit_line(c, meta, (x, y), theme.DIM, width, (f.body, f.small), bg=theme.BG, slot=(slot, "meta"))
        y += bh + 3
    if pending:
        return y
    bottom = hero.bottom - FOOT[size]
    chip_h = T(CHIP_H)
    has_facts = bool(chip or facts or progress)
    lead_lines = 2 if lead else 0
    state_h = (bh + L * (state_lines(f, state[1], width, *state[3:4]) - 1)) if state else 0

    def need(lead_n, facts_on):
        h = (gap + L * (lead_n - 1) + bh if lead_n else 0) + (gap + chip_h if facts_on else 0) + \
            (gap + state_h if state else 0)
        return h
    while y + need(lead_lines, has_facts) > bottom and (lead_lines or has_facts):
        if lead_lines:
            lead_lines -= 1
        else:
            has_facts = False
    cap = MAX_BODY[size] if max_body is None else max_body

    def body_rows(lead_n):
        top = y + (gap + L * (lead_n - 1) + bh if lead_n else 0)
        room = bottom - top - need(0, has_facts) - gap
        n = min(cap, int((room - bh) // L) + 1 if room >= bh else 0)
        return whole_sentences(f.body, body, width, n) if body and n > 0 else []
    if lead_lines:
        lead_lines = len(lead_rows(f, lead[0], lead[1], width, lead_lines))
    rows = body_rows(lead_lines)
    if body and not rows and lead_lines == 2 and whole_sentences(
            f.body, lead[1], width - 16 - (measure(f.small, lead[0]) + 14), 1):   # the description before
        rows2 = body_rows(1)                                                    # the lead's second line
        if rows2:
            lead_lines, rows = 1, rows2
    bf, BL, bbh = f.body, L, bh
    if body and not rows and not lead_lines:      # (larger text, no note) a whole sentence in small
        sbh = f.small.get_height() / theme.K
        SL = leading(f.small, 24)
        room = bottom - y - need(0, has_facts) - gap
        n = min(cap, int((room - sbh) // SL) + 1 if room >= sbh else 0)
        rows = whole_sentences(f.small, body, width, n) if n > 0 else []
        if rows:
            bf, BL, bbh = f.small, SL, sbh
    if lead_lines:
        y += gap
        y += lead_block(c, f, x, y, lead[0], lead[1], width, lead_lines)
    if rows:
        y += gap
        for k, ln in enumerate(rows):
            text(c, bf, ln, (x, y + k * BL), theme.DIM)
        y += BL * (len(rows) - 1) + bbh
    if has_facts:
        y += gap
        facts_line(c, f, x, y, chip_h, list(facts), progress, chip, width)
        y += chip_h
    if state:
        y += gap
        state_line(c, f, x, y, *state[:3], width=width, verb=state[3] if len(state) > 3 else None)
        y += state_h
    return y


def fact_table(c, f, rect, rows, slot="facts"):
    """Name and value rows across rect (a place's glance in the hero's art area): the name in
    body DIM at the left, the value in body TEXT at the right, a LINE rule under each; as many
    as fit. Returns how many were drawn."""
    rect = pygame.Rect(rect)
    pitch = T(40)
    bh = f.body.get_height() / theme.K
    n = 0
    for k, (name, value) in enumerate(rows):
        y = rect.top + k * pitch
        if y + pitch > rect.bottom + 1:
            break
        vw = min(measure(f.body, value), rect.width * 0.45) if value else 0
        if value:
            fit_line(c, value, (rect.right, y + (pitch - bh) / 2), theme.TEXT, vw + 1, (f.body,), "topright",
                     bg=theme.BG, slot=(slot, "v", k))
        fit_line(c, name, (rect.left, y + (pitch - bh) / 2), theme.DIM, rect.width - vw - (24 if value else 0),
                 (f.body, f.small), bg=theme.BG, slot=(slot, "n", k))
        if k < len(rows) - 1:
            rrect(c, theme.LINE, (rect.left, y + pitch - 1, rect.width, 1), 0)
        n += 1
    return n


# ------------------------------------------------------------------ art

def art_fits(rect):
    """Whether one copy of hero art for rect (logical) is cheap enough for this box's memory
    budget (a 4K screen on a small box goes without)."""
    pr = SR(rect)
    return pr.width * pr.height * 4 <= draw.COVER_BUDGET * ART_SHARE


def _faded(img, size, left=ART_FADE_LEFT, bottom=ART_FADE_BOTTOM):
    """img cropped to size (physical) with BG faded in from the left and from the foot, baked in
    (on a light theme over less of it: a long fade into a pale ground reads as the art washed out)."""
    if theme.light_theme():
        left, bottom = min(left, 0.42), min(bottom, 64)
    out = crop_to(img, size, upper=True)
    w, h = out.get_size()
    if left:
        _fade(out, theme.BG, pygame.Rect(0, 0, max(1, int(w * left)), h), "left")
    if bottom:
        fh = min(h, S(bottom))
        _fade(out, theme.BG, pygame.Rect(0, h - fh, w, fh), "bottom")
    return out


def _soft(img, size, veil=SOFT_VEIL, left=SOFT_FADE_LEFT):
    """img scaled to a few pixels and back up to size (a cheap blur, one surface) under a BG
    veil, faded in from the left: what's behind a collection's covers."""
    big = smooth_scale(smooth_scale(img, (12, 16)), size)
    v = pygame.Surface(size, pygame.SRCALPHA)
    v.fill(tuple(theme.BG) + (veil,))
    big.blit(v, (0, 0))
    _fade(big, theme.BG, pygame.Rect(0, 0, max(1, int(size[0] * left)), size[1]), "left")
    return big


def _cell_img(app, cell):
    """(key, Surface or None) of a mosaic cell: a rom's cover, or a (key, img) pair of app.art's store."""
    if isinstance(cell, tuple):
        return cell[0], cell[1]
    return cell["id"], app.cover(cell)


def soft_backdrop(c, app, cell, rect):
    """A cover (a rom, or a (key, img) cell) blown up soft across rect. True when drawn."""
    rect = pygame.Rect(rect)
    if not art_fits(rect):
        return False
    pr = SR(rect)
    key, img = _cell_img(app, cell)
    v = art_variant(app, key, img, ("hero-soft", pr.size, tuple(theme.BG)), lambda im: _soft(im, pr.size), later=True)
    if v is None:
        return False
    c.blit(v, pr.topleft)
    return True


def standing_covers(c, app, cells, hero, n=3):
    """Up to n covers (3:4) standing at the hero's right on a BG2 frame, hero height - 64 tall
    (less when that many would reach the words column), 16 apart, the last flush with W - M.
    Returns their rects."""
    cells = list(cells)[:n]
    room = W - M - (M + TEXT_W + 32)
    k = max(1, len(cells))
    cw = min((hero.height - 64) * 3 // 4, (room - (k - 1) * 16) // k)
    ch = cw * 4 // 3
    out = []
    for i, cell in enumerate(cells):
        r = pygame.Rect(W - M - (len(cells) - i) * cw - (len(cells) - 1 - i) * 16, hero.top + 32, cw, ch)
        rrect(c, theme.BG2, r.inflate(4, 4), 9)
        if isinstance(cell, tuple):
            art(c, app, cell[0], cell[1], r, 8)
        else:
            cover(c, app, cell, r, radius=8)
        out.append(r)
    return out


def collection_art(c, app, cells, hero, n=3):
    """A set's art (a collection, a list, a platform): its first cover blown up soft behind, and
    up to n of its covers standing at the right. Returns the covers' rects."""
    cells = list(cells)
    if cells:
        soft_backdrop(c, app, cells[0], art_rect(hero))
    return standing_covers(c, app, cells, hero, n)


def game_art(c, app, rom, hero, shots=None, shown=0):
    """A game's art: its screenshot `shown` across the art area, faded into BG from the left
    and the foot (made once, kept with the covers). shots: how many RomM has (None: not known
    yet, nothing drawn); with none (or the shot missing) its cover, blown up soft with the
    cover standing at the right. Returns "shot", "cover" or None (nothing yet)."""
    ar = art_rect(hero)
    if not art_fits(ar):
        return None
    if shots is None:
        return None
    if shots > 0:
        shown = max(0, min(shown, shots - 1))
        key = ("shot", rom["id"], shown)
        img = app.screenshot(rom, shown)
        if img is not None:
            pr = SR(ar)
            v = art_variant(app, key, img, ("hero", pr.size, tuple(theme.BG)), lambda im: _faded(im, pr.size), later=True)
            if v is None:
                return None                 # being made
            c.blit(v, pr.topleft)
            return "shot"
        if not app.art_missing(key):
            return None                     # still loading: the cover would flash first
    soft_backdrop(c, app, rom, ar)
    standing_covers(c, app, [rom], hero, 1)
    return "cover"


def shot_strip(c, app, rom, shots, shown, hero, on_tap=None):
    """The game's other screenshots as thumbnails at the art's foot (only with 2 or more, at
    most THUMB_MAX): a thin LINE border on all, a dot under the one shown, the last flush with
    W - M, THUMB_CLEAR above the hero's foot. on_tap(i) with app: tap targets. Returns
    [(i, rect)]."""
    k = min(shots or 0, THUMB_MAX)
    if k < 2:
        return []
    y = hero.bottom - THUMB_CLEAR - 10 - THUMB_H
    out = []
    for i in range(k):
        r = pygame.Rect(W - M - (k - i) * THUMB_W - (k - 1 - i) * THUMB_GAP, y, THUMB_W, THUMB_H)
        shot(c, app, rom, i, r, radius=6)
        rrect(c, theme.LINE, r.inflate(2, 2), 7, 1)
        if i == shown:
            circle(c, theme.TEXT, (r.centerx, r.bottom + 8), 3)
        if on_tap is not None:
            app.hit(r, lambda i=i: on_tap(i))
        out.append((i, r))
    return out


# ------------------------------------------------------------------ the tab row

def tab_row_height(f):
    """The tab row's height: an h3 line and its underline."""
    return f.h3.get_height() / theme.K + TAB_UNDER + TAB_LINE


def tab_fonts(f):
    """The (font, gap) steps a tab row takes, largest first, as room runs out."""
    return (f.h3, TAB_GAP), (f.h3, 18), (f.body, 18), (f.small, 14)


DOOR_CHEV = 18              # the › after a tab row's door


def _tab_widths(f, tabs, font, gap, door=None, glyphs=True):
    gl = glyph_width(f, "L") if glyphs else 0
    gr = glyph_width(f, "R") if glyphs else 0
    w = (gl + 16 if glyphs else 0) + sum(measure(font, lab) + (8 + measure(f.small, n) if n else 0)
                                         for _k, lab, n in tabs) + gap * (len(tabs) - 1) + (10 + gr if glyphs else 0)
    if door:
        w += 40 + 2 + measure(font, door[0]) + (8 + measure(f.small, door[1]) if door[1] else 0) + DOOR_CHEV
    return w


def tab_row_need(f, tabs, door=None, glyphs=True, smallest=False):
    """How wide tab_row draws tabs (and door): in its full size, or (smallest) once it has
    stepped down as far as it goes. What sits at the row's right keeps out of that."""
    font, gap = tab_fonts(f)[-1 if smallest else 0]
    return _tab_widths(f, tabs, font, gap, door, glyphs)


def tab_row(c, f, y, tabs, active, note="", door=None, app=None, on_tap=None, x0=M, x1=W - M, glyphs=True,
            door_on=False, min_gap=0):
    """The tab row at y: the L glyph, the tabs (h3; DIM, the active one TEXT with an ACCENT
    underline under its name and count), a count in small 8 after a name, the R glyph; at the
    right a small DIM note about the active tab (a tuple: the first that fits), and door (label, count): a way to another
    set after a LINE rule, never one of the tabs. tabs: [(key, label, count str or "")]. With
    larger text or long labels the row steps down a font, then drops the note. on_tap(key)
    with app (the door's key: "door"). door_on: the door has the focus (the focus box, its words
    in TEXT). Returns {key: rect}."""
    small = f.small
    font, gap = f.h3, TAB_GAP
    for font, gap in tab_fonts(f):              # (min_gap: tabs never closer than that, the caller fits them)
        gap = max(gap, min_gap)
        if _tab_widths(f, tabs, font, gap, door, glyphs) <= x1 - x0:
            break
    fh = font.get_height() / theme.K
    hh = f.h3.get_height() / theme.K
    ty = y + (hh - fh)                           # a smaller font sits on the same foot
    out = {}
    x = x0
    if glyphs:
        x += button_glyph(c, f, "L", x, y + hh / 2 - 11) + 16
    for k, lab, n in tabs:
        on = k == active
        r = text(c, font, lab, (x, ty), theme.TEXT if on else theme.DIM)
        right = r.right
        if n:
            right = text(c, small, n, (r.right + 8, ty + fh - small.get_height() / theme.K - 1), theme.DIM).right
        if on:
            rrect(c, theme.ACCENT, (r.left, y + hh + TAB_UNDER - 3, right - r.left, TAB_LINE), 1)
        hit = pygame.Rect(r.left - 8, y - 6, right - r.left + 16, hh + 14)
        out[k] = hit
        if app is not None and on_tap:
            app.hit(hit, lambda k=k: on_tap(k))
        x = right + gap
    if glyphs:
        x = x - gap + 10
        x += button_glyph(c, f, "R", x, y + hh / 2 - 11)
    right = x1
    if door:
        # a door, not a note: its words DIM (as a tab not chosen) and a › after them
        dw = measure(font, door[0]) + (8 + measure(small, door[1]) if door[1] else 0) + DOOR_CHEV
        dx = x1 - dw
        hit = pygame.Rect(dx - 8, y - 6, dw + 16, hh + 14)
        if door_on:
            focus_box(c, hit, 10)
        r = text(c, font, door[0], (dx, ty), theme.TEXT if door_on else theme.DIM)
        if door[1]:
            r = text(c, small, door[1], (r.right + 8, ty + fh - small.get_height() / theme.K - 1), theme.DIM)
        chevron(c, theme.TEXT if door_on else theme.DIM, (x1 - 4, y + hh / 2), "right", 12, 6)
        rrect(c, theme.LINE, (dx - 20, y + hh / 2 - 12, 2, 24), 1)
        out["door"] = hit
        if app is not None and on_tap:
            app.hit(hit, lambda: on_tap("door"))
        right = dx - 40
    if note:
        room = right - (x + 24)
        fits = next(((nf, s) for s in ((note,) if isinstance(note, str) else note) for nf in (small, f.tiny)
                     if measure(nf, s) <= room), None)
        if fits is not None:
            nf, said = fits
            text(c, nf, said, (right, y + hh - nf.get_height() / theme.K - 1), theme.DIM, "topright")
    return out


# ------------------------------------------------------------------ the shelf

def shelf_slots(n, total=None, run_on=0, per=PER):
    """The slots of a shelf of n items (of total in all) with room for per: [("item", i)], then
    either ("all", total), a See all tile in the last slot when more exist than are shown, or
    (a short shelf) [("run", j)] items of run_on after a divider. Returns (slots, the index of
    the first run-on slot or None)."""
    total = max(total or 0, n)
    show = min(n, per)
    if total > show:
        show = min(n, per - 1)
        return [("item", i) for i in range(show)] + [("all", total)], None
    slots = [("item", i) for i in range(show)]
    k = min(run_on, per - show)
    if k and show:
        return slots + [("run", j) for j in range(k)], show
    return slots, None


def shelf_rects(n, y, x0=M, x1=W - M, tile=TILE, per=PER):
    """Rects of n slots of a shelf at y: per of them would span x0..x1, the first flush at x0."""
    tw, th = tile
    g = (x1 - x0 - per * tw) / (per - 1) if per > 1 else 0
    return [pygame.Rect(round(x0 + i * (tw + g)), y, tw, th) for i in range(n)]


def see_all_tile(c, f, rect, n, what, focused=False):
    """The shelf's last tile when more exist than it shows: "See all" (small), the count (h2),
    what they are (small), centred on a card. One grammar with the grid's See all tiles."""
    rect = pygame.Rect(rect)
    card(c, rect, focused, 8)
    col = theme.TEXT if focused else theme.DIM
    w = rect.width - 10
    num = "{:,}".format(n)
    nf = fitting_font(num, w, f.h2, f.h3, f.body)
    sh, nh = f.small.get_height() / theme.K, nf.get_height() / theme.K
    total = sh + nh + sh + 4
    y = rect.centery - total / 2
    label = _("See all")
    if measure(f.tiny, label) > w:      # (a long translation, larger text) the short form: the number says the rest
        label = _("All")                # i18n: the short form of "See all" on a shelf's last tile, over its count
    fit_line(c, label, (rect.centerx, y), col, w, (f.small, f.tiny), "midtop", bg=theme.PANEL_HI if focused
             else theme.PANEL, slot=("see-all", rect.left, rect.top))
    text(c, nf, num, (rect.centerx, y + sh + 2), col, "midtop")
    fit_line(c, what, (rect.centerx, y + sh + nh + 4), theme.DIM, w,
             (f.small, f.tiny), "midtop", bg=theme.PANEL_HI if focused else theme.PANEL,
             slot=("see-all-what", rect.left, rect.top))


def shelf_divider(c, left, right):
    """The 2 px LINE rule between a short shelf and what runs on after it (inset 8 top and
    bottom). left, right: the slots on either side."""
    x = round((left.right + right.left) / 2) - 1
    rrect(c, theme.LINE, (x, left.top + 8, 2, left.height - 16), 1)


class SpotShelf:
    """A shelf of slots (see shelf_slots) from M to W - M. Keep one per shelf on the screen: it
    keeps the rects it drew (rects: [(slot index, Rect)], index_at) for taps and tests."""

    def __init__(self, tile=TILE, per=PER):
        self.tile, self.per = tile, per
        self.rects = []

    def index_at(self, pos):
        return next((i for i, r in self.rects if r.collidepoint(pos)), None)

    def draw(self, c, app, slots, y, sel=None, tile=None, div=None, on_tap=None):
        """Draw slots at y: tile(c, slot, rect, focused) draws each (sel: the focused slot's
        index); div: the first run-on slot (the divider goes before it); on_tap(i) with app."""
        rects = shelf_rects(len(slots), y, tile=self.tile, per=self.per)
        self.rects = list(enumerate(rects))
        for i, (slot, r) in enumerate(zip(slots, rects)):
            if on_tap is not None:
                app.hit(r, lambda i=i: on_tap(i))
            if i != sel:
                tile(c, slot, r, False)
        if div is not None and 0 < div < len(rects):
            shelf_divider(c, rects[div - 1], rects[div])
        if sel is not None and 0 <= sel < len(rects):
            tile(c, slots[sel], rects[sel], True)      # last: its lifted cover and ring over the gap
        return rects


def placeholder_shelf(c, y, n=PER, tile=TILE):
    """A shelf's empty slots while it loads: quiet BG2 boxes where the covers will be."""
    for r in shelf_rects(n, y, tile=tile):
        rrect(c, theme.BG2, r, 8)


# ------------------------------------------------------------------ cards (collections)

def card_rects(n, y, h=CARD_H, per=CARDS, gap=CARD_GAP, x0=M, x1=W - M):
    """Rects of n cards in a row at y, per of them spanning x0..x1, gap apart."""
    cw = (x1 - x0 - (per - 1) * gap) / per
    return [pygame.Rect(round(x0 + i * (cw + gap)), y, int(cw), h) for i in range(n)]


def _card_text(f, rect):
    """A spot_card's text column: (x, width, top, name step, body height, foot y)."""
    rect = pygame.Rect(rect)
    side = rect.height - 16
    tx = rect.left + side + 22
    sh = f.small.get_height() / theme.K
    return tx, rect.right - tx - 12, rect.top + 8, leading(f.body, 23), f.body.get_height() / theme.K, \
        rect.bottom - 8 - sh


def card_keeps_kind(f, rect, name):
    """Whether spot_card(rect, name, kind=...) keeps its kind line: False when (larger text) the
    kind would take the name's second line. A row of cards asks this for every name and gives
    them all the kind or none, so the names share one baseline."""
    tx, tw, y, L, bh, foot_y = _card_text(f, rect)
    sh = f.small.get_height() / theme.K

    def room(top):
        return max(1, min(2, int((foot_y - 4 - top - bh) // L) + 1))
    lines = wrap(f.body, name, tw, whole_words=True)
    return not (room(y + sh + 2) < min(2, len(lines)) <= room(y))


def spot_card(c, app, rect, name, cells, kind="", foot="", foot_color=None, focused=False, slot=None):
    """A collection as a card: its 2x2 mosaic at the left (card height - 16 square), then a small
    DIM kind over the name (body, up to two lines of whole words; the focused one scrolls when
    it's longer; with larger text the kind gives way to the name's second line) and foot
    (small; a "4 of 12 here" count, or (mark, words, colour): grid.foot_words's, with its mark)
    at the card's foot."""
    rect = pygame.Rect(rect)
    f = app.fonts
    card(c, rect, focused, 10)
    side = rect.height - 16
    mosaic(c, app, cells, (rect.left + 8, rect.top + 8, side, side), radius=6)
    tx = rect.left + side + 22
    tw = rect.right - tx - 12
    sh = f.small.get_height() / theme.K
    y = rect.top + 8
    bg = theme.PANEL_HI if focused else theme.PANEL
    L = leading(f.body, 23)
    bh = f.body.get_height() / theme.K
    foot_y = rect.bottom - 8 - sh
    lines = wrap(f.body, name, tw, whole_words=True)

    def room(top):
        return max(1, min(2, int((foot_y - 4 - top - bh) // L) + 1))
    if kind and not card_keeps_kind(f, rect, name):
        kind = ""                       # (larger text) the name's second line before the kind
    if kind:
        fit_line(c, kind, (tx, y), theme.DIM, tw, (f.small, f.tiny), bg=bg, slot=(slot, "kind"))
        y += sh + 2
    n = room(y)
    if focused and len(lines) > n:
        scroll_text(c, f.body, name, (tx, y, tw, L * n), theme.TEXT, line_h=23, bg=bg,       # n whole lines
                    slot=("spot-card", slot) if slot else None)
    else:
        for k, ln in enumerate(wrap(f.body, name, tw, n, whole_words=True)):
            text(c, f.body, ln, (tx, y + k * L), theme.TEXT if focused else theme.DIM)
    if isinstance(foot, tuple):                 # (mark, words, colour): the count with its state mark
        fm, foot, foot_color = foot
        if fm:
            state_mark(c, fm, (tx + mark_r(), foot_y + sh / 2))
            tx, tw = tx + mark_room(), tw - mark_room()
    if foot:
        fit_line(c, foot, (tx, foot_y), foot_color or theme.DIM, tw, (f.small, f.tiny), bg=bg,
                 slot=(slot, "foot"))
    return rect


def door_card(c, f, rect, title, about, focused=False):
    """The card that leads to the whole set ("All 161 collections"): title in h3, about in small
    DIM lines under it (tiny when small needs more lines than fit; left out, never cut, when
    neither fits)."""
    rect = pygame.Rect(rect)
    card(c, rect, focused, 10)
    x, w = rect.left + 20, rect.width - 40
    bg = theme.PANEL_HI if focused else theme.PANEL
    y = rect.top + 16
    fit_line(c, title, (x, y), theme.TEXT if focused else theme.DIM, w, (f.h3, f.body), bg=bg, slot=("door-card",))
    y += f.h3.get_height() / theme.K + 8
    for font, at in ((f.small, 22), (f.tiny, 19)):
        L = leading(font, at)
        rows = wrap(font, about, w, whole_words=True) if about else []
        if rows and y + L * (len(rows) - 1) + font.get_height() / theme.K <= rect.bottom - 8:
            for k, ln in enumerate(rows):
                text(c, font, ln, (x, y + k * L), theme.DIM)
            break
    return rect


# ------------------------------------------------------------------ the places row

def places_row(c, f, places, y, focus=None, app=None, on_tap=None, x0=M, x1=W - M, h=None):
    """Pills from x0 ending flush at x1 (a LINE outline; the focused one the focus box), each a place's name
    in small and its count DIM 10 after it. places: [(label, count str or "")]. When they can't
    all share the width (long labels, larger text) every pill keeps its words and the row slides
    to show the focused one. on_tap(i) with app. Returns the rects as drawn."""
    font = f.small
    h = T(PLACE_H) if h is None else h
    labels = [lab for lab, _n in places]
    leads = [(measure(font, n) + 10) if n else 0 for _l, n in places]
    rects = pill_rects(font, labels, x0, x1, y, h, PLACE_GAP, leads)
    return _places(c, f, places, rects, y, h, focus, app, on_tap, x0, x1)


def even_places_row(c, f, places, y, focus=None, app=None, on_tap=None, x0=M, x1=W - M, h=None):
    """places_row with every pill the same width when each one's words fit in it (a row of
    equals: no place looks heavier for a longer name or a count); as places_row otherwise."""
    font = f.small
    h = T(PLACE_H) if h is None else h
    n = len(places)
    if not n:
        return []
    w = (x1 - x0 - PLACE_GAP * (n - 1)) / n
    need = [measure(font, lab) + ((10 + measure(font, k)) if k else 0) + 2 * PLACE_PAD for lab, k in places]
    if max(need) > w:
        return places_row(c, f, places, y, focus, app, on_tap, x0, x1, h)
    rects = [pygame.Rect(round(x0 + i * (w + PLACE_GAP)), y, round(x0 + i * (w + PLACE_GAP) + w) -
                         round(x0 + i * (w + PLACE_GAP)), h) for i in range(n)]
    return _places(c, f, places, rects, y, h, focus, app, on_tap, x0, x1)


def _places(c, f, places, rects, y, h, focus, app, on_tap, x0, x1):
    """Draw a places row's pills at rects (sliding when they run past x1). Returns the rects."""
    font = f.small
    if not rects:
        return []
    off = 0
    over = rects[-1].right > x1
    box = pygame.Rect(x0, y, x1 - x0, h)
    old = None
    if over:
        off = _slide(("places", x0, y, len(places)), rects, x0, x1, focus)
        rects = [r.move(-off, 0) for r in rects]
        old = _clip_to(c, SR(box))
    try:
        for i, ((lab, n), r) in enumerate(zip(places, rects)):
            on = i == focus
            if on:
                focus_box(c, r, h // 2)
            else:                               # quiet at rest: an outline, no fill (the shelf above leads)
                rrect(c, theme.LINE, r, h // 2, 1)
            lw = measure(font, lab)
            gw = lw + ((10 + measure(font, n)) if n else 0)
            tx = r.centerx - gw / 2 if gw <= r.width - 2 * MIN_PAD else r.left + MIN_PAD
            t = text(c, font, lab, (tx, r.centery), theme.TEXT if on else theme.DIM, "midleft")
            if n:
                text(c, font, n, (t.right + 10, r.centery), theme.DIM, "midleft")
    finally:
        if old is not None:
            c.set_clip(old)
    if over:
        pr, fw = SR(box), max(2, S(FADE_W))
        if off > 0:
            _fade(c, theme.BG, pygame.Rect(pr.left, pr.top, fw, pr.height), "left")
        if rects[-1].right > x1:
            _fade(c, theme.BG, pygame.Rect(pr.right - fw, pr.top, fw, pr.height), "right")
    if app is not None and on_tap:
        for i, r in enumerate(rects):
            seen = r.clip(box)
            if seen.width > 0:
                app.hit(seen, lambda i=i: on_tap(i))
    return rects


# ------------------------------------------------------------------ a message where the shelf goes

def shelf_message(c, f, rect, title, body="", color=None):
    """A finished-looking empty or failed state in a shelf's place: a title in h3 (color:
    default TEXT; RED for a failure) and a sentence or two of what to do in body DIM."""
    rect = pygame.Rect(rect)
    rrect(c, theme.BG2, rect, 12)
    x, w = rect.left + 24, rect.width - 48
    hh = f.h3.get_height() / theme.K
    L = leading(f.body, 26)
    lines = wrap(f.body, body, w) if body else []
    n = max(0, min(len(lines), int((rect.height - 32 - hh - 8) // L)))
    total = hh + (8 + L * n if n else 0)
    y = rect.top + (rect.height - total) / 2
    fit_line(c, title, (x, y), theme.TEXT if color is None else color, w, (f.h3, f.body), bg=theme.BG2,
             slot=("shelf-msg", title))
    if n:
        scroll_text(c, f.body, body, (x, y + hh + 8, w, L * n), theme.DIM, line_h=26, bg=theme.BG2,
                    slot=("shelf-msg-body", title))
    return rect
