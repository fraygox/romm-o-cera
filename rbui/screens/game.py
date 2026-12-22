"""A game's own page, in the Spotlight language: the game's hero at the top (its screenshot
filling the right of the screen, its words at the left: title, meta, summary, your RomM status
and rating, where it stands), then tabs about it (About, Screenshots, Achievements, Notes; each
only when it has something). A is the page's one verb, named in the hint bar and nowhere else;
the state line says what makes the choice (size, folder, room, progress, why it waits or
failed). The Achievements list screen is here too."""

import os
import re
import time

import pygame
import rommlib
from rommlib import human_size, tr as _, trn as _n, trv as _v, N_
from rbui import pads, theme
from rbui.theme import S, SR, T, W
from rbui.draw import (_fade, chevron, fit_line, leading, literal, measure, meter, polygon, rom_title, rrect, scroll_text,
                       scrollbar, smooth_scale, text, wrap)
from rbui.modals import ActionMenu, Confirm, manage_plan, ManageMenu, menu_tab
from rbui.screens.about import draw_qr
from rbui.screens.base import ListScreen, Screen
from rbui.screens.jukebox import album_order, TracksScreen
from rbui.screens.music import minutes, plural_tracks
from rbui.screens.reader import ReaderScreen
from rbui.screens.versions import also, open_versions, versions_entry
from rbui.screens.viewer import ScreenshotViewer
from rbui.widgets.chips import stars
from rbui.widgets.hero import day, press_verb, rom_year, time_ago, time_left
from rbui.widgets.spotlight import (a_lead, a_lead_w, art_fits, hang_w, players_fact, CHIP_H, hero_frame, lead_rule, facts_line, FOOT, game_art, game_facts, game_score, scored_line, game_meta, GAP,
                                    lead_block, lead_rows, M, mark_r, mark_room, PIN, plain,
                                    standing_covers, state_mark, tab_row, TEXT_W, whole_sentences)
from rbui.widgets.tiles import art_variant, crop_to, focus_ring, shot

ART_X = 600                 # the page's art: x 600 to the right edge, under the app bar to the hint bar
ART_BOTTOM = 674
VEIL_RISE, VEIL_FALL, VEIL_A = 110, 20, 240     # the BG veil over the art: from hero bottom - 110 to + 20, up to 240
LIGHT_RISE, LIGHT_LEFT = 44, 0.42               # a light theme's: shorter, so the art stays crisp (a long fade
                                                # into a pale ground reads as the art washed out)


def veil_rise():
    """How far above the hero's foot the veil starts (shorter on a light theme)."""
    return LIGHT_RISE if theme.light_theme() else VEIL_RISE
BODY_MAX = 5                # summary lines in the hero at most
PAGE_STEP = 44                # from the tab row's top to its content's (grows with the text)
PAGE_END = 662           # the content's foot: 12 above the hint bar's rule
SECOND = 624                # a second column's left (Achievements)
ROW = 34                    # About's fact rows (grows with the text)
COL = 270                   # About's second column starts at least this far in
QR = 112
SHOT_W, SHOT_H, SHOT_GAP = 192, 144, 16         # the Screenshots tab's thumbnails
SHOTS_MAX = 5
ACH_ROW = 36                # Achievements: a row of the newest earned
ACH_ROWS = 3
NUMBER_UNIT = re.compile(r"(?<=\d) (?=[^\s\d,]{1,4}(?:[\s,.;:)/]|$))")    # a number and its unit ("3 min", "4.1 GB")


def status_word(st):
    """The chip for your RomM status: Playing and the backlog first, then RomM's own word."""
    return _("Playing") if st["now_playing"] else _("On your backlog") if st["backlogged"] else st["label"]    # i18n: your status for a game in RomM: Playing is RomM's Now Playing, On your backlog its Backlogged


def plain_note(content):
    """A note's Markdown as one line of plain text."""
    return literal(" ".join(s for _, s in rommlib.release_note_lines(content)))      # (your words: no glyphs)


def dlc_only(system):
    """What RomM-o-Cera fetches beside a game is DLC alone: a PS4 .zar game's (its update is in it).
    Otherwise it's an update and DLC; each sentence that says which is written out both ways."""
    return system in rommlib.PKG_SYSTEMS


def layout_facts(size, lay):
    """(the Size fact, the Format fact) of a game whose files RomM's layout describes: the size with
    what it takes unpacked, the format with its discs and what it becomes here."""
    if lay["unpacked"]:
        size = _("{size} · {unpacked} unpacked").format(
            size=size, unpacked=("~" if lay["estimated"] else "") + human_size(lay["unpacked"]))
    fmt = lay["label"]
    if lay["discs"] > 1:
        fmt = _n("{n} disc, {format}", "{n} discs, {format}", lay["discs"]).format(n=lay["discs"], format=fmt)
    if fmt and lay["convert"]:
        fmt = _("{format} (becomes {target})").format(format=fmt, target=_v(lay["convert"]))   # Rubik has no arrow glyph
    return size, fmt


def page_layout():
    """(hero, the tab row's y, the content's top): the hero gives up what larger text adds to the
    tab row, so the content keeps its place at every text size."""
    hero, ty = hero_frame("full")              # Home's height: one tall hero, one tab row y
    return hero, ty, ty + T(PAGE_STEP)


# ------------------------------------------------------------------ where it stands: A and the state line

def queue_words(app, j):
    """The state line of a download waiting in the queue: why it waits, or how many are ahead."""
    d = app.downloader
    if d.hold:
        return _("In the download queue, on hold in Activity")
    if not j.force and not rommlib.in_download_hours(app.cfg):
        return _("In the download queue until the download hours, %s") % rommlib.hours_label(app.cfg["download_hours"])
    if j.short_space:
        return _("In the download queue, waiting for %s of space") % human_size(j.short_space)
    wait = j.retry_at - time.time()
    if wait > 0 and j.attempts:
        return _("In the download queue, trying again in %d s") % (wait + 1)
    ahead = 0
    for x in list(d.jobs):
        if x is j:
            break
        if x.active:
            ahead += 1
    if not ahead:
        return _("In the download queue, next to start")
    return _n("In the download queue, {n:,} ahead of it", "In the download queue, {n:,} ahead of it", ahead).format(n=ahead)


def page_state(app, rom, free=None, play=None, converting=None):
    """What A does on the page and the state line that gives the facts behind it, read once from
    where the game stands so the two never disagree: (key, verb, mark, words, frac). key: "play",
    "download", "retry", "pause", "resume" or None (A does nothing: no Batocera system); verb: the
    hint's words for it; mark: the state mark ("here", "absent", "busy", "paused", "failed",
    "none"); frac: a bar's fill, or None. free: bytes free here (None: unknown); play: the box's
    plays of it ({"playcount", "last_played"}); converting: what's being done to it after its
    download (a conversion's words), for a game on the box."""
    st, j = app.rom_status(rom)
    system = app.system_for(rom)
    J = rommlib.Job
    if not system:
        return None, None, "none", _("No Batocera system for this platform"), None
    if st == "installed":
        # (after "(A) Play now · ": the facts behind it, lower case)
        words = _("on this box, in roms/%s") % system
        n = (play or {}).get("playcount") or 0
        if n and (play or {}).get("last_played"):
            # (the folder is in About: the line stays one line)
            words = _("on this box, played {when}").format(when=time_ago(play["last_played"]))
        if converting:
            words = "%s, %s" % (words, converting)
        return "play", _("Play now"), "here", words, None
    if st == "active":
        frac = (j.done_bytes / j.total_bytes) if j.total_bytes else 0.0
        if j.state == J.DOWNLOADING:
            gone = getattr(j, "stalled", lambda: 0)()
            if gone:
                words = _("downloading %(percent)d%%, stalled: nothing from RomM for %(seconds)s s") % {
                    "percent": frac * 100, "seconds": "{:,}".format(int(gone))}
            elif j.speed and j.total_bytes:               # (the speed: in the top bar)
                words = _("downloading %(percent)d%%, %(left)s left") % {
                    "percent": frac * 100, "left": time_left((j.total_bytes - j.done_bytes) / j.speed, about=False)}
            else:
                words = _("downloading %d%%") % (frac * 100)
            return "pause", _("Pause"), "busy", words, frac
        # (no bar for these: how far a check or an unpack is isn't known, and a bar always says how far)
        if j.state == J.VERIFYING:
            return "pause", _("Pause"), "busy", _("Checking the file…"), None
        if j.state == J.EXTRACTING:
            return "pause", _("Pause"), "busy", _("Waiting to unpack") if j.unpack_wait else _("Unpacking"), None
        return "pause", _("Pause"), "waiting", queue_words(app, j), None
    j = j or app.downloader.job_for(rom["id"])
    if j is not None and j.state == J.PAUSED:
        frac = (j.done_bytes / j.total_bytes) if j.total_bytes else None
        words = _("Paused at %d%%") % (frac * 100) if frac else _("Paused")
        return "resume", _("Resume"), "paused", words, frac
    if st == "failed":
        why = (j.message or "").strip().rstrip(".") if j is not None else ""
        return "retry", _("Retry download"), "failed", _("Download failed: %s") % why if why else _("Download failed"), None
    size = human_size(app.rom_bytes(rom))
    lay = app.layout(rom)
    conv = _v(lay["convert"]) if lay and lay["convert"] else None
    if not free:
        words = _("{size} into roms/{folder}").format(size=size, folder=system)
    elif app.rom_bytes(rom) > free:
        words = _("{size}, more than the {free} free here").format(size=size, free=human_size(free))
    elif conv:
        words = _("{size}, fits ({free} free), becomes {format}").format(size=size, free=human_size(free), format=conv)
    else:
        words = _("{size}, fits ({free} free)").format(size=size, free=human_size(free))
    return "download", _("Download"), "absent", words, None


def state_rows(f, words, width, frac=None, verb=None):
    """The state line's rows: its words wrapped by whole words in the room right of the mark (a
    bar's least room kept), at most two (the second slides when longer)."""
    bar = 16 + 64 if frac is not None else 0
    room = width - (a_lead_w(f, verb) if verb else mark_room()) - bar
    room2 = width - hang_w(f, verb) - bar           # a second line starts under the verb (draw_state)
    rows = []
    for w in NUMBER_UNIT.sub("\x01", words or "").split():         # a number keeps its unit: "599.8 GB"
        w = w.replace("\x01", " ")
        t = (rows[-1] + " " + w) if rows else w
        if rows and measure(f.body, t) <= (room if len(rows) == 1 else room2):
            rows[-1] = t
        else:
            rows.append(w)
    if len(rows) > 2:
        rows = [rows[0], " ".join(rows[1:])]
    if len(rows) == 2 and ", " in words:          # a last clause alone on the second line ("599.8 GB free"): left out
        head, _sep, last = words.rpartition(", ")
        if rows[1] == last and measure(f.body, head) <= room:
            rows = [head]
        elif len(rows[1].split()) == 1 and measure(f.body, head + ",") <= room and measure(f.body, last) <= room:
            rows = [head + ",", last]               # a word alone on the second line: its whole clause goes there
    return rows


def about_scroll_max(units, room):
    """How many of About's lines and rows (step, ink height) may scroll off the top: the least
    that lets the rest show whole in room."""
    for first in range(len(units)):
        y = 0
        for step, ink in units[first:]:
            if y + ink > room:
                break
            y += step
        else:
            return first
    return max(0, len(units) - 1)


def draw_state(c, f, x, y, width, mark, words, frac=None, slot="page-state", verb=None):
    """The state line, as Home's: the mark, the words in body (TEXT when the game is here, else
    DIM), wrapped onto a second line rather than cut; a download's bar 16 after the words on the
    last line (DIM while paused). Returns its height."""
    bh = f.body.get_height() / theme.K
    L = leading(f.body, 28)
    if verb:                                    # led by what A does: "(A) Download · 512 KB, fits (…)"
        tx = a_lead(c, f, x, y, verb)
    else:
        state_mark(c, mark, (x + mark_r(), y + bh / 2), frac=frac)
        tx = mark_room()
    col = theme.TEXT if mark == "here" else theme.DIM
    rows = state_rows(f, words, width, frac, verb)
    right = x + tx
    for k, ln in enumerate(rows):
        last = k == len(rows) - 1
        lx = tx if k == 0 else hang_w(f, verb)  # the second line under the verb (or the words), never hanging
        r = fit_line(c, ln, (x + lx, y + k * L), col, width - lx - (80 if frac is not None and last else 0),
                     (f.body,), bg=theme.BG, slot=(slot, k))
        right = r.right
    if frac is not None:
        room = x + width - (right + 16)
        if room >= 48:
            ly = y + (max(1, len(rows)) - 1) * L + bh / 2
            meter(c, (right + 16, ly - 2, min(160, room), 4), [(frac, theme.DIM if mark == "paused" else theme.BLUE)])
    return L * (max(1, len(rows)) - 1) + bh


# ------------------------------------------------------------------ the hero's words

def page_words(c, f, hero, title, meta="", lead=None, body="", chip=None, facts=(), progress=None, rating=0,
               state=None, size="full", max_body=BODY_MAX, pending=False, body_slides=False, slot="page", min_body=0,
               score=None):
    """The hero's words, as Home's (hero_words) with what a page adds: the meta on up to two
    lines, RomM's rating in its box after the title (score), your rating's stars after the
    facts, a state line that wraps rather than shrinks, and
    the summary either whole or in whole sentences, the rest left to the caller (About). Top down
    from a pinned title; nothing moves when what's under it changes. state: (mark, words, frac).
    body_slides: a body with no whole sentence that fits slides in its room instead of going.
    min_body: the summary gets at least that many lines here (the lead, then the facts line give
    way first); when not even its first sentence fits them, none of it shows here and all of it
    is left to the caller (About leads with it). Never a sentence cut with "…". Returns (the y under the last part, the summary's text not shown: "" when all of it was)."""
    x, width, gap = M, TEXT_W, GAP[size]
    y = hero.top + PIN[size]
    scored_line(c, f, title, (x, y), theme.TEXT, width, (f.h1, f.h2), (slot, "title"), score)
    y += f.h1.get_height() / theme.K + 5
    bh = f.body.get_height() / theme.K
    L = leading(f.body, 28)
    if meta:
        rows = wrap(f.body, meta, width, whole_words=True)
        if len(rows) > 2:
            fit_line(c, meta, (x, y), theme.DIM, width, (f.body, f.small), bg=theme.BG, slot=(slot, "meta"))
            rows = rows[:1]
        else:
            for k, ln in enumerate(rows):
                text(c, f.body, ln, (x, y + k * leading(f.body, 26)), theme.DIM)
        y += leading(f.body, 26) * (len(rows) - 1) + bh + 3
    body = plain(body)
    if pending:
        return y, ""
    bottom = hero.bottom - FOOT[size]
    chip_h = T(CHIP_H)
    has_facts = bool(chip or facts or progress or rating)
    lead_n = 2 if lead else 0
    srows = state_rows(f, state[1], width, state[2], *state[3:4]) if state else []
    state_h = (gap + L * (max(1, len(srows)) - 1) + bh) if state else 0

    body_min = (gap + L * (min_body - 1) + bh) if body and min_body else 0
    lead_n0, facts0 = lead_n, has_facts

    def need(n, facts_on):
        return (gap + L * (n - 1) + bh if n else 0) + (gap + chip_h if facts_on else 0) + state_h
    while y + need(lead_n, has_facts) + body_min > bottom and (lead_n or has_facts):
        if lead_n:
            lead_n -= 1
        else:
            has_facts = False

    def body_rows(n_lead):
        top = y + (gap + L * (n_lead - 1) + bh if n_lead else 0)
        room = bottom - top - need(0, has_facts) - gap
        n = min(max_body, int((room - bh) // L) + 1 if room >= bh else 0)
        if not body or n <= 0:
            return [], n
        whole = wrap(f.body, body, width, whole_words=True)
        if len(whole) <= n:
            return whole, n
        return whole_sentences(f.body, body, width, n), n     # whole sentences only, never cut with "…"
    if lead_n:
        lead_n = len(lead_rows(f, lead[0], lead[1], width, lead_n))
    rows, n = body_rows(lead_n)
    if body and not rows and (lead_n, has_facts) != (lead_n0, facts0):
        # not one whole sentence even in min_body's room: the summary goes to the caller whole, and
        # the lead and facts line it made room for come back
        lead_n, has_facts = lead_n0, facts0
        while y + need(lead_n, has_facts) > bottom and (lead_n or has_facts):
            if lead_n:
                lead_n -= 1
            else:
                has_facts = False
        if lead_n:
            lead_n = len(lead_rows(f, lead[0], lead[1], width, lead_n))
        rows, n = body_rows(lead_n)
    if body and not rows and lead_n == 2:
        rows2, n2 = body_rows(1)
        if rows2:
            lead_n, rows, n = 1, rows2, n2
    if lead_n:
        y += gap
        y += lead_block(c, f, x, y, lead[0], lead[1], width, lead_n)
    rest = body
    if rows:
        y += gap
        for k, ln in enumerate(rows):
            text(c, f.body, ln, (x, y + k * L), theme.DIM)
        y += L * (len(rows) - 1) + bh
        shown = " ".join(rows)
        if shown.endswith("…"):
            cut = len(shown) - 1
            rest = "…" + body[cut:].strip() if body.startswith(shown[:-1]) else ""
        else:
            rest = body[len(shown):].strip() if body.startswith(shown[:-1]) else ""
    elif body and body_slides and n > 0:
        y += gap
        scroll_text(c, f.body, body, (x, y, width, L * (n - 1) + bh), theme.DIM, line_h=28, bg=theme.BG,
                    slot=(slot, "body"))
        y += L * (n - 1) + bh
        rest = ""
    if has_facts:
        y += gap
        fx = facts_line(c, f, x, y, chip_h, list(facts), progress, chip, width - (16 + 75 if rating else 0))
        if rating:                                # centred on the small text's capitals, as tall as they are
            sh, asc = f.small.get_height() / theme.K, f.small.get_ascent() / theme.K
            r = 6 * theme.TEXT_SCALE
            mid = y + (chip_h - sh) / 2 + asc * 0.62
            stars(c, rating, (fx + (16 if progress else 2), mid + 0.1 * r), r=r, pitch=2.5 * r)
        y += chip_h
    if state:
        y += gap
        y += draw_state(c, f, x, y, width, *state[:3], slot=(slot, "state"), verb=state[3] if len(state) > 3 else None)
    return y, rest


# ------------------------------------------------------------------ the art

def _page_art(img, size, veil_top, soft=False):
    """img made once into the page's art at size (physical): cropped to fill it (soft: blown up
    from a few pixels under a BG veil, as a cover with no screenshot), BG faded in from the left,
    and a BG veil from veil_top down (rising over VEIL_RISE + VEIL_FALL to VEIL_A), so the tabs'
    content over it stays readable."""
    w, h = size
    if soft:
        out = smooth_scale(smooth_scale(img, (12, 16)), size)
        v = pygame.Surface(size, pygame.SRCALPHA)
        v.fill(tuple(theme.BG) + (150,))
        out.blit(v, (0, 0))
        left = 0.55
    else:
        out = crop_to(img, size)
        left = LIGHT_LEFT if theme.light_theme() else 0.6
    _fade(out, theme.BG, pygame.Rect(0, 0, max(1, int(w * left)), h), "left")
    rise = max(1, S(veil_rise() + VEIL_FALL))
    full = 255 if theme.light_theme() else VEIL_A   # a pale ground: a hard stop, no milky art behind the tabs
    top = max(0, veil_top)
    if top < h:
        veil = pygame.Surface((w, h - top), pygame.SRCALPHA)
        for yy in range(h - top):
            a = int(full * min(1.0, (yy + 0.5) / rise))
            veil.fill(tuple(theme.BG) + (a,), (0, yy, w, 1))
        out.blit(veil, (0, top))
    return out


def page_art(c, app, rom, hero, shots, shown=0):
    """The game's art over the page's right: screenshot shown (of shots; None: not known yet,
    nothing drawn) from under the app bar to the hint bar, veiled under the hero; with none, its
    cover blown up soft with the cover standing in the hero. Made once per game and kept with the
    covers. A box whose memory budget can't keep one that big gets the hero's (game_art).
    Returns "shot", "cover" or None."""
    rect = pygame.Rect(ART_X, hero.top, W - ART_X, ART_BOTTOM - hero.top)
    if shots is None:
        return None
    if not art_fits(rect):
        return game_art(c, app, rom, hero, shots, shown)
    pr = SR(rect)
    veil_top = S(hero.bottom - veil_rise()) - pr.top
    if shots > 0:
        shown = max(0, min(shown, shots - 1))
        key = ("shot", rom["id"], shown)
        img = app.screenshot(rom, shown)
        if img is not None:
            v = art_variant(app, key, img, ("page", pr.size, tuple(theme.BG), veil_top),
                            lambda im: _page_art(im, pr.size, veil_top))
            c.blit(v, pr.topleft)
            return "shot"
        if not app.art_missing(key):
            return None                     # still loading: the cover would flash first
    v = art_variant(app, rom["id"], app.cover(rom), ("page-soft", pr.size, tuple(theme.BG), veil_top),
                    lambda im: _page_art(im, pr.size, veil_top, soft=True))
    if v is not None:
        c.blit(v, pr.topleft)
    standing_covers(c, app, [rom], hero, 1)
    return "cover"


# ------------------------------------------------------------------ the page

class GameScreen(Screen):
    """One game, the whole screen. A: its verb (Play now, Download, Pause, Resume, Retry
    download), named in the hint bar; X: its Actions; Y: the tab's own (Versions, Next
    screenshot, All achievements); LB/RB: the tabs; up/down: About's rows when they scroll;
    left/right: the previous or next game of the list it came from (source: a screen with sel,
    listed() and page_rom(i) -> rom or None while it loads); B: back. why: RomM's reason it was
    recommended."""
    PLAN_PILL = True                # (reading what a game on the box takes, before its menu: said in a pill)
    TABS = (("about", N_("About")), ("shots", N_("Screenshots")), ("ach", N_("Achievements")), ("notes", N_("Notes")))
    WIDE = (N_("Update & DLC"), N_("Soundtrack"), N_("On this box"), N_("In RomM"), N_("Developer"))
    LABELS = (N_("Size"), N_("Format"), N_("Region"), N_("Manual"), N_("Released"), N_("Genre"), N_("Players"),
              N_("Folder"), N_("Achievements"))     # About's other labels (facts), for one label column

    def __init__(self, app, rom, why=None, source=None, then=None):
        super().__init__(app)
        self.source, self.then = source, then
        self.me = None
        self.tab = "about"
        app.bg(lambda: app.api.me(), lambda me: setattr(self, "me", me or {}), lambda e: setattr(self, "me", {}))
        self.show(rom, why)

    def show(self, rom, why=None):
        self.rom, self.why = rom, why
        self.qr = None
        self.box = None                 # {"copy": box_copy, "play": played_here} once asked
        self.box_for = None
        self.ost = None                 # (tracks, seconds) of its soundtrack in RomM, once asked
        self.ost_for = None
        self.menu_music = None          # its soundtrack is one of the menu music's sources (read once)
        self.extras_for = None          # (rom id, status) extras_here was read for
        self.extras_got = None          # (RomM's update and DLC files, the ones on the box)
        self.shown = 0                  # the screenshot in the art
        self.about_off = 0              # About scrolled by this many lines and rows
        self.about_max = 0
        self.conv = (None, 0.0, None)   # (job, when read, its conversion's words)
        self.thumbs, self.door = [], None

    # ---- data
    def record(self):
        """The list's record merged with RomM's detail record once it's here (off the UI thread)."""
        d = self.app.detail(self.rom)
        return dict(self.rom, **d) if d else self.rom

    def known(self):
        """The record as far as it's here now, without asking RomM for more (hints, buttons)."""
        d = self.app.details.get(self.rom["id"])
        return dict(self.rom, **d) if d else self.rom

    def detail_loaded(self):
        return bool(self.app.details.get(self.rom["id"]))

    def settled(self):
        """RomM's detail record came, or couldn't be had: what's not there now won't come."""
        return self.rom["id"] in self.app.details

    def status(self):
        return self.app.rom_status(self.rom)

    def free(self):
        """Bytes free for downloads here, read at most every few seconds (drawn every frame)."""
        got = self.__dict__.get("_free")
        now = time.time()
        if got is None or now - got[0] > 3:
            got = self.__dict__["_free"] = (now, rommlib.free_bytes())
        return got[1]

    def box_facts(self):
        """The box's copy and its plays here, asked off the UI thread whenever the game is found on
        the box, and again whenever the box's records change (a delete and a download again, a
        patch put on or taken off, a save brought: by this page, another screen or a worker). What
        was known stays up for the moment the new answer takes, while it's the same game, here."""
        app, rom = self.app, self.rom
        system = app.system_for(rom)
        here = self.status()[0] == "installed"
        want = (rom["id"], here, (app.library.stamp(), app.backups) if here else None)
        if want != self.box_for:
            was = self.box_for
            if was is None or want[:2] != was[:2]:
                self.box = None
            self.box_for = want
            if here:
                def ask():
                    return {"copy": rommlib.box_copy(app.library, rom, system),
                            "play": rommlib.played_here(app.library, rom, system),
                            "save": rommlib.save_wanted(app.library, rom, system),    # (no save here, and one could land)
                            "backup": rommlib.backed_up(rom["id"]),
                            "patch": rommlib.patch_state(app.library, rom, system)}   # (None: no patch for this one)

                def got(res, want=want):
                    if self.box_for == want:
                        self.box = res
                app.bg(ask, got, lambda e: None)
        return self.box or {}

    def converting(self):
        """What's being done to the game after its download (it waits to be compressed, it's being
        compressed), as the state line says it; None. Read at most every 2 s."""
        j = self.app.downloader.job_for(self.rom["id"])
        task = getattr(j, "chd_task", None) if j is not None and j.state == rommlib.Job.DONE else None
        if not task:
            return None
        was, when, words = self.conv
        if was is not j or time.time() - when > 2:
            st = rommlib.chd_status(task, self.app.library, self.rom["id"], getattr(j, "chd_mode", None))
            said = rommlib.convert_words(getattr(j, "chd_mode", None))
            words = {"queued": said[0], "compressing": said[1]}.get(st)
            self.conv = (j, time.time(), words)
        return words

    def state(self):
        """page_state for this game now: (key, verb, mark, words, frac)."""
        facts = self.box_facts()               # (asked while the game isn't here too: what was known of its copy goes)
        play = facts.get("play") if self.status()[0] == "installed" else None
        return page_state(self.app, self.rom, self.free(), play, self.converting())

    def soundtrack(self, rec):
        """(tracks, seconds) of the game's soundtrack in RomM's jukebox, asked once off the UI
        thread for a game RomM says has one; None until it's known, or when there is none."""
        rid = self.rom["id"]
        if rec.get("has_soundtrack") and self.ost_for != rid:
            self.ost_for, self.ost = rid, None
            api = self.app.api

            def got(tracks, rid=rid):
                if self.ost_for == rid and tracks:
                    self.ost = (len(tracks), sum(t.get("duration_seconds") or 0 for t in tracks))
            self.app.bg(lambda: api.music_all("tracks", rom_id=rid), got, lambda e: None)
        return self.ost if self.ost_for == rid else None

    def play_soundtrack(self):
        """The game's soundtrack, playing from its first track, with its list in front."""
        app, rid = self.app, self.rom["id"]
        app.push(TracksScreen(app, rom_title(self.rom), lambda: album_order(app.api.music_all("tracks", rom_id=rid)),
                              ("game", rid), autoplay=True))

    def in_menu_music(self):
        if self.menu_music is None:
            self.menu_music = self.rom["id"] in rommlib.load_music_sources()["games"]
        return self.menu_music

    def toggle_menu_music(self):
        """Add this game's soundtrack to the menu music, or take it out again."""
        app, rid = self.app, self.rom["id"]
        sel = rommlib.load_music_sources()
        add = rid not in sel["games"]
        if add:
            sel["games"].append(rid)
        else:
            sel["games"].remove(rid)
        try:
            rommlib.save_music_sources(sel)
        except OSError as e:
            app.toast(_("That couldn't be saved (%s)") % (e.strerror or e), theme.RED)
            return
        self.menu_music = add
        if not add:
            app.toast(_("Its soundtrack leaves the menu music"))
        elif app.cfg["menu_music"]:
            app.toast(_("Its soundtrack joins the menu music"), theme.GREEN)
        else:
            app.toast(_("Saved. Menu music is off: switch it on under Music on Home"))
        app.sync_music()

    def extras(self, rec):
        """(RomM's update and DLC files for it, True when they're all on the box); None for a
        game with none, or while its detail record loads. What's here is read again when its
        state changes (a download of them finished, the game deleted)."""
        if not self.detail_loaded():
            return None
        system = self.app.system_for(self.rom)
        files = rommlib.romm_extra_files(rec, system, self.app.cfg) if system else []
        if not files:
            return None
        want = (self.rom["id"], self.status())
        if want != self.extras_for:
            self.extras_for = want
            try:
                self.extras_got = rommlib.extras_on_box(self.rom, files, system)
            except OSError:
                self.extras_got = False
        return files, self.extras_got

    def game_bytes(self, rec):
        """RomM's size for the game; without what else RomM keeps in its folder (update, DLC, hacks...)."""
        return self.app.rom_bytes(rec)

    def extras_fact(self, rec):
        got = self.extras(rec)
        if not got:
            system = self.app.system_for(self.rom)
            shown = rommlib.romm_extras_shown(rec, system) if self.detail_loaded() else []
            if shown and system in ("3ds", "ps3"):       # one .cia / .pkg each: "Update and 2 DLC · 300 MB · ..."
                # i18n: a 3DS game's update and DLC, in RomM: the app doesn't install them, Azahar does
                how = _("in RomM: install them through Azahar") if system == "3ds" else \
                    _("in RomM: install them through RPCS3")  # i18n: a PS3 game's update and DLC, in RomM: RPCS3 installs them
                return "%s · %s · %s" % (rommlib.extras_about(shown), human_size(rommlib.extras_bytes(shown)), how)
            # (a Wii U title is many files: their size, not a count of them. Here only for one kept in a
            # form the app doesn't install, or on a box without Cemu: romm_extra_files has the others)
            # i18n: a Wii U game's update and DLC, in RomM: the app doesn't install them, Cemu does
            return "%s · %s" % (human_size(rommlib.extras_bytes(shown)), _("in RomM: install them through Cemu")) \
                if shown else ""
        files, here = got
        out = "%s · %s" % (rommlib.extras_about(files), human_size(rommlib.extras_bytes(files)))
        if here:
            system = self.app.system_for(self.rom)
            # i18n: where the update and DLC are installed: in the emulator Eden, or in a folder
            out += " · " + (_("in Eden") if system == "switch" and self.app.eden_state() == "ready" else
                            _("in %s") % self.app.extras_where(system))      # i18n: %s is a folder ("saves/ps4/dlc")
        elif self.status()[0] == "installed":
            out += " · " + _("not on this box yet: Actions gets them")
        return out

    def notes(self, rec):
        if not self.detail_loaded():
            return []
        uid = (self.me or {}).get("id")
        return rommlib.my_notes(rec, uid if type(uid) is int else None)

    def ra(self, rec):
        """(earned, total, hardcore) for the Achievements tab, or None to hide it: nothing while
        your RomM user loads, when it couldn't be read, or when it has no RA account linked."""
        if not rommlib.ra_linked(self.me):
            return None
        prog = rommlib.ra_progress(self.me, rec)
        if prog and prog["total"]:
            return prog["earned"], prog["total"], prog["earned_hardcore"]
        summ = rommlib.ra_summary(rec)
        if summ and summ[0]:
            return 0, summ[0], 0
        return None

    def achievements(self, rec):
        """The game's RetroAchievements with what you earned, for the Achievements list; [] when
        it has none listed or your RomM has no RA account linked (or isn't known yet)."""
        if not rommlib.ra_linked(self.me):
            return []
        return rommlib.ra_achievements(self.me, rec)

    def read_walkthrough(self, guides):
        """Open the game's walkthrough in the reader; of several, the one picked."""
        app, api = self.app, self.app.api

        def read(w):
            app.modal = None
            app.push(ReaderScreen(app, w["name"], key="walkthrough:%s:%d" % (api.base, w["id"]),
                                  load=lambda: api.walkthrough(w), source=self))
        if len(guides) == 1:
            return read(guides[0])
        app.modal = ActionMenu(app, _("Read walkthrough"),
                               [(w["name"], human_size(w["size"]) if w["size"] else "", lambda w=w: read(w)) for w in guides])

    def show_achievements(self, items):
        self.app.push(AchievementsScreen(self.app, items, self.rom))

    def shot_count(self, rec):
        """Screenshots to show (at most SHOTS_MAX); None while the detail record that lists them loads."""
        n = len(rommlib.screenshot_paths(rec))
        if not n and self.rom["id"] not in self.app.details:
            return None
        return [i for i in range(min(SHOTS_MAX, n)) if not self.app.art_missing(("shot", self.rom["id"], i))]

    def your_romm(self, rec):
        """What you keep about it in RomM: (status word, stars 0-5, newest note, the box's plays)
        and the RA (earned, total, hardcore); each None when there's nothing to say."""
        st = rommlib.user_status(rec)
        word = status_word(st) or None
        rating = round(st["rating"] / 2) if st["rating"] else None       # RomM rates out of 10
        notes = self.notes(rec)
        note = plain_note(notes[0]["content"]) if notes else None
        p = self.box_facts().get("play") if self.status()[0] == "installed" else None
        return (word, rating, note, p if p and p.get("playcount") else None), self.ra(rec)

    def facts(self, rec):
        """About's facts, [(label, value)] (an empty value: not shown): the box's copy against
        RomM's when it's here, else its size and format; its folder, region, manual, a second
        developer, update and DLC, achievements (without an Achievements tab), soundtrack."""
        app = self.app
        md = rec.get("metadatum") or {}
        lay = app.layout(self.rom)
        size = human_size(self.game_bytes(rec))
        name = rec.get("fs_name") or ""
        ext = (rec.get("fs_extension") or (name.rpartition(".")[2] if "." in name else "")).upper()
        system = app.system_for(self.rom)
        copy = self.box_facts().get("copy") if self.status()[0] == "installed" else None
        if copy:
            romm_fmt = lay["label"] if lay else ext
            if lay and ext in ("ZIP", "7Z", "RAR"):
                romm_fmt = _("{format} in a {archive}").format(format=romm_fmt, archive=ext.lower())
            out = [(_("On this box"), " · ".join(b for b in (_v(copy["format"]), human_size(copy["size"])) if b)),
                   (_("In RomM"), " · ".join(b for b in (romm_fmt, size) if b))]
        else:
            fmt = ext
            if lay:
                size, fmt = layout_facts(size, lay)
            out = [(_("Size"), size), (_("Format"), fmt)]
        devs = [d for d in (md.get("developers") or md.get("companies") or []) if isinstance(d, str)]
        genres = [g for g in (md.get("genres") or rec.get("genres") or []) if isinstance(g, str) and g]
        ra = rommlib.ra_summary(rec)
        # i18n: a game's facts: the patch (a hack, a translation) the game is played with on this box
        return out + [
            (_("Patch"), self.patch_on() or self.patch_came() or ""),
            (_("Region"), "/".join(rec.get("regions") or [])),
            (_("Manual"), _("Included") if rommlib.manual_path(rec) else ""),    # i18n: the game's manual comes with it
            (_("Released"), rom_year(rec)),
            (_("Genre"), ", ".join(genres[:3])),
            (_("Players"), players_fact(md.get("player_count")) or ""),
            (_("Rating"), self.rating_fact(rec)),
            (_("Folder"), "roms/%s" % system if system else ""),
            (_("Developer"), ", ".join(devs[:2])),
            (_("Achievements"), (_("%(n)d · %(points)d points") % dict(zip(("n", "points"), ra)))
             if ra and ra[0] and self.ra(rec) is None else ""),
            (_("Update & DLC"), self.extras_fact(rec)),
            (_("Soundtrack"), self.soundtrack_fact(rec)),
            (_("Saves"), self.saves_fact(rec)),
        ]

    def rating_fact(self, rec):
        """About's Rating: the scores behind the hero's (RomM's average of them), each out of 100,
        the source RomM prefers first: "IGDB 85 · ScreenScraper 80". "" with none, or the setting off."""
        if not self.app.cfg.get("ratings", True):
            return ""
        return " · ".join("%s %d" % s for s in rommlib.rating_sources(rec, self.app.rating_order))

    def saves_fact(self, rec):
        """About's Saves: how many RomM holds for you, and when the game is here with none and
        one may be brought, that it isn't on the box."""
        n = len(rommlib.romm_saves(rec))
        if not n:
            return ""
        # i18n: a game's facts, beside "Saves": how many of the player's saves RomM holds for it
        said = _n("{n:,} in RomM", "{n:,} in RomM", n).format(n=n)
        here = self.status()[0] == "installed"
        if here and self.box_facts().get("backup"):
            # i18n: a game's facts, after "2 in RomM": when this box's own save was last sent there; {date} as "3 Oct 2026"
            return _("{saves} · backed up {date}").format(saves=said, date=day(self.box_facts()["backup"]))
        if here and self.box_facts().get("save"):
            # i18n: a game's facts, after "2 in RomM": the box has no save for this game
            return _("{saves} · none here").format(saves=said)
        return said

    def bring_save(self):
        """Actions' Bring my save from RomM: the newest save RomM holds that this box's emulator
        reads, written only where the game has none (nothing is replaced, so nothing is asked)."""
        app, rom = self.app, self.rom
        system = app.system_for(rom)
        words = {
            rommlib.BROUGHT: _("Your save from RomM is on this box"),
            rommlib.SAVE_HERE: _("This box already has a save for it: nothing was changed"),
            rommlib.NO_SAVE: _("RomM has no save of yours for it"),
            rommlib.OTHER_SAVE: _("RomM's saves for it are from another emulator than this box plays it with: left in RomM"),
            rommlib.OTHER_BOX: _("This box plays it with another emulator or keeps saves elsewhere: nothing was fetched"),
            rommlib.BAD_SAVE: _("What RomM sent isn't the save it lists: nothing was written"),
            # i18n: asked for a save from RomM: RomM's record of the save has no checksum (MD5), so the app can't check the file and leaves it
            rommlib.SAVE_UNCHECKED: _("RomM lists no checksum for your save, so it can't be checked and isn't brought"),
        }

        def got(res):
            self.box_for = None                # the facts ask the box again
            app.toast(words.get(res[1], _("A save can't be brought for this game")),
                      theme.GREEN if res[1] == rommlib.BROUGHT else None)
        app.toast(_("Asking RomM for your save…"))
        app.bg(lambda: rommlib.bring_save(app.api, app.library, rom, system), got)

    def patch_on(self):
        """The name of the patch from RomM the game on the box is played with, or None."""
        state = self.box_facts().get("patch") if self.status()[0] == "installed" else None
        return (state or {}).get("on")

    def patch_came(self):
        """The file name of the patch the game on the box came down with (it lies beside the game
        in RomM: one of the game's own files, and the game is played with it), or None."""
        state = self.box_facts().get("patch") if self.status()[0] == "installed" else None
        return os.path.basename((state or {}).get("came") or "") or None

    def say_patch_came(self, name=None):
        # i18n: a game's Patches: the game was downloaded with a patch file of its own (%s: its file name), so none of RomM's others is added
        self.app.toast(_("This game's copy in RomM comes with its own patch (%s): no other is put beside it")
                       % (name or self.patch_came() or ""))

    def open_patches(self, patches):
        """Actions' Patches: RomM's patches for the game, the one that's on marked, and the way
        back to the game as it is."""
        app, on = self.app, self.patch_on()
        rows = [(p["name"],
                 # i18n: beside a patch in a game's Patches menu: this is the one the game is played with now
                 _("On now") if on == p["name"] else " · ".join(b for b in (p["format"], human_size(p["size"]) if p["size"] else "") if b),
                 lambda p=p: self.ask_patch(p)) for p in patches]
        if on:
            # i18n: a game's Patches menu: take the patch off again
            rows += [None, (_("Play without a patch"), _("Takes “%s” off this box · RomM keeps it") % on, self.ask_no_patch)]
        # i18n: the title of a game's menu of patches (rom hacks, translations, fixes) kept in RomM
        app.modal = ActionMenu(app, _("Patches"), rows)

    def say_patch_unchecked(self):
        # i18n: a game's Patches: RomM's record of the patch has no checksum (MD5: its scan's hash calculation can be turned off), so the app can't check the file and doesn't use it
        self.app.toast(_("RomM lists no checksum for this patch, so it can't be checked and isn't put on. "
                         "RomM's hash calculation may be turned off."))

    def patch_done(self, res):
        """Say how putting a patch on or taking it off went, and ask the box again."""
        app = self.app
        self.box_for = None
        path, how = res
        words = {
            rommlib.PATCH_ON: _("The patch is on: the game starts with it from now on"),
            rommlib.PATCH_OFF: _("The patch is off: the game plays as it is in RomM"),
            rommlib.PATCH_BAD: _("What RomM sent isn't the patch it lists: nothing was changed"),
        }
        if how == rommlib.PATCH_CAME:
            return self.say_patch_came(os.path.basename(path or ""))
        if how == rommlib.PATCH_UNCHECKED:
            return self.say_patch_unchecked()
        if how == rommlib.PATCH_THEIRS:
            return app.toast(_("A patch the app didn't put there is beside this game (%s): nothing was changed")
                             % os.path.basename(path or ""))
        app.toast(words.get(how, _("A patch can't be used for this game on this box")),
                  theme.GREEN if how in (rommlib.PATCH_ON, rommlib.PATCH_OFF) else None)

    def ask_patch(self, patch):
        """Ask before a patch goes on: what it does, and what it means for the game's saves."""
        app, rom = self.app, self.rom
        system = app.system_for(rom)
        if not rommlib.patch_checked(patch):         # (said before anything is asked or fetched)
            app.modal = None
            return self.say_patch_unchecked()
        state = self.box_facts().get("patch") or {}
        body = _("“%s” is applied each time the game starts. The game's own file isn't changed.") % patch["name"]
        if state.get("save"):
            body += "\n\n" + _("This game has a save on this box, and the patched game uses it too. A save from one may "
                               "not work in the other: copy it somewhere first if it matters.")
        else:
            body += "\n\n" + _("Saves made with the patch are kept as this game's saves: they may not work once the patch is off.")

        def go():
            app.toast(_("Asking RomM for the patch…"))
            if rommlib.patch_busy(rom):          # one change at a time a game: the one under way finishes first
                return
            app.bg(lambda: rommlib.apply_patch(app.api, app.library, rom, system, patch), self.patch_done)
        # i18n: the question before a patch from RomM is put on a game, and its button
        app.modal = Confirm(app, _("Play with this patch?"), body, _("Use the patch"), go)

    def ask_no_patch(self):
        """Take the patch off: asked first when the game has a save, which may be the patched game's."""
        app, rom = self.app, self.rom
        system = app.system_for(rom)

        def go():
            if rommlib.patch_busy(rom):
                return app.toast(_("Asking RomM for the patch…"))
            app.bg(lambda: rommlib.remove_patch(app.library, rom, system), self.patch_done)
        if not (self.box_facts().get("patch") or {}).get("save"):
            return go()
        app.modal = Confirm(app, _("Play without a patch?"),
                            _("This game has a save on this box. One made with the patch may not work without it: "
                              "copy it somewhere first if it matters."),
                            _("Take the patch off"), go)

    def soundtrack_fact(self, rec):
        ost = self.soundtrack(rec)
        if not ost:
            return ""
        if self.in_menu_music():
            return _("{tracks} · {time} · in the menu music").format(tracks=plural_tracks(ost[0]), time=minutes(ost[1]))
        return "%s · %s" % (plural_tracks(ost[0]), minutes(ost[1]))

    def versions_fact(self, font, room):
        """The Versions row's value: the other versions' names, as many as fit room, the rest counted."""
        names, n = also(self.app, self.rom)
        for k in range(len(names), 0, -1):
            shown = ", ".join(names[:k])
            s = _n("{names} and {n:,} more", "{names} and {n:,} more", n - k).format(names=shown, n=n - k) \
                if n > k else shown
            if measure(font, s) <= room:
                return s
        return _n("{:,} other version", "{:,} other versions", n).format(n) if n else ""

    def tabs(self, rec):
        """The tabs that have something: [(key, label)]; About always."""
        have = {"about": True, "shots": bool(self.shot_count(rec)), "ach": self.ra(rec) is not None,
                "notes": bool(self.notes(rec))}
        return [(k, _v(label)) for k, label in self.TABS if have[k]]

    def current_tab(self, rec=None):
        keys = [k for k, _l in self.tabs(rec or self.known())]
        return self.tab if self.tab in keys else "about"

    # ---- controls
    def verb(self):
        """The verb's words for A, None when A does nothing here."""
        return self.state()[1]

    def y_hint(self, rec, tab):
        if tab == "shots" and len(self.shot_count(rec) or []) > 1:
            return _("Next screenshot")
        if tab == "ach" and self.achievements(rec):
            return _("All achievements")
        if tab in ("about", "notes") and also(self.app, self.rom)[1]:
            return _("Versions")
        return None

    def hints(self):
        rec = self.known()
        tab = self.current_tab(rec)
        verb = self.verb()
        out = [("A", verb)] if verb else []
        out.append(("X", pads.ACTIONS))
        y = self.y_hint(rec, tab)
        if y:
            out.append(("Y", y))
        if self.source is not None:
            out.append(("LEFT RIGHT", _("Previous / next game")))
        return out + [("B", _("Back"))]

    def crumbs(self):
        return self.trail(rom_title(self.rom))

    def nav_key(self):
        return self.rom.get("id")

    def action(self, a):
        if a == "ok":
            self.go()
        elif a == "x":
            self.open_menu()
        elif a == "y":
            self.press_y()
        elif a in ("l1", "r1"):
            self.step_tab(1 if a == "r1" else -1)
        elif a in ("up", "down"):
            self.scroll_about(1 if a == "down" else -1)
        elif a in ("left", "right"):
            self.step(1 if a == "right" else -1)
        else:
            super().action(a)

    def go(self):
        """The verb: Play now when it's here (the game menu's own Play now), Pause or Resume its
        download, else the download prompt."""
        key = self.state()[0]
        st, j = self.status()
        d = self.app.downloader
        if key == "pause" and j is not None:
            d.pause_job(j)
        elif key == "resume":
            j = j or d.job_for(self.rom["id"])
            if j is not None:
                d.resume_job(j)
        else:
            press_verb(self.app, self.rom, (st, j))

    def press_y(self):
        rec = self.known()
        tab = self.current_tab(rec)
        if tab == "shots":
            n = len(self.shot_count(rec) or [])
            if n > 1:
                self.shown = (self.shown + 1) % n
        elif tab == "ach":
            items = self.achievements(rec)
            if items:
                self.show_achievements(items)
        else:
            self.versions()

    def step_tab(self, d):
        keys = [k for k, _l in self.tabs(self.known())]
        cur = self.current_tab(self.known())
        i = keys.index(cur) if cur in keys else 0
        self.tab = keys[max(0, min(len(keys) - 1, i + d))]

    def tap_tab(self, key):
        self.tab = key

    def scroll_about(self, d):
        if self.current_tab(self.known()) == "about":
            self.about_off = max(0, min(self.about_max, self.about_off + d))

    def open_menu(self):
        """The game's Actions: what its menu in a list offers (delete, download again when it's
        here), More like this, and Game night from the list it came from. What a game on the box
        takes is read first, off the UI thread (a folder game is thousands of files)."""
        app, rom = self.app, self.rom
        if self.status()[0] == "installed":
            self.plan(lambda: manage_plan(app, rom), lambda plan: self.show_menu(rom, plan), key=lambda: self.rom.get("id"))
        else:
            self.show_menu(rom)

    def show_menu(self, rom, plan=None):
        app = self.app
        # (two tabs only when the menu is too long to show whole: else one list, a line between)
        entries = [menu_tab(_("This game")), (_("More like this"), _("Games RomM says are like it"), self.more_like)] + \
            versions_entry(app, rom, self.show)
        n = len(self.shot_count(self.known()) or [])
        if n:
            # i18n: a game's Actions: its screenshots, one by one over the whole screen
            entries.append((_n("View screenshot", "View screenshots", n),
                            _n("{n:,} screenshot, full screen", "{n:,} screenshots, full screen", n).format(n=n),
                            self.view_shots))
        night = getattr(self.source, "game_night", None)
        if night:
            entries.append((_("Game night"), _("Roll a game from the list this one is in"), night))
        guides = rommlib.walkthroughs(self.record())
        if guides:
            # i18n: a game's Actions: its walkthrough (a text guide kept in RomM), read here in the app
            entries.append((_("Read walkthrough"),
                            guides[0]["name"] if len(guides) == 1 else
                            _n("{n:,} walkthrough in RomM", "{n:,} walkthroughs in RomM", len(guides)).format(n=len(guides)),
                            lambda: self.read_walkthrough(guides)))
        ach = self.achievements(self.record())
        if ach:
            got = sum(1 for a in ach if a["earned"] is not None)
            entries.append((_("Achievements"), _("{earned} of {total} earned").format(earned=got, total=len(ach)),
                            lambda: self.show_achievements(ach)))
        ost = self.soundtrack(self.record())
        if ost:
            about = "%s · %s" % (plural_tracks(ost[0]), minutes(ost[1]))
            entries.append((_("Play soundtrack"), _("%s, here in the app") % about, self.play_soundtrack))
            entries.append((_("Remove soundtrack from menu music"), about, self.toggle_menu_music)
                           if self.in_menu_music() else
                           (_("Add soundtrack to menu music"), _("%s, played in EmulationStation's menus") % about,
                            self.toggle_menu_music))
        got = self.extras(self.record())
        box = []                            # its update and DLC, with the rest that's about the box
        installed = self.status()[0] == "installed"
        if got and installed and not got[1]:
            system = app.system_for(rom)
            try:                            # only what isn't here yet: an update that's in isn't fetched again
                files = rommlib.extras_missing(rom, got[0], system) or got[0]
            except OSError:
                files = got[0]
            about = "%s · %s" % (rommlib.extras_about(files), human_size(rommlib.extras_bytes(files)))
            box.append((_("Get its DLC") if dlc_only(system) else _("Get its update and DLC"),
                        "%s · %s" % (about, app.extras_note(system)),
                        lambda: app.eden_first(lambda: app.start_download(rom, extras="only", want=got[0]), system)))
        if self.status()[0] != "active" and rommlib.extras_here(rom):     # (also once the game itself is gone)
            system = app.system_for(rom)
            where = app.extras_where(system)
            box.append((_("Remove its DLC") if dlc_only(system) else _("Remove its update and DLC"),
                        _("Keeps the game · %s") % where if installed else where, self.ask_remove_extras))
        if installed and self.box_facts().get("save") and rommlib.romm_saves(self.known()):
            # i18n: a game's Actions: fetch the player's save for this game from RomM onto this box
            box.append((_("Bring my save from RomM"), _("This box has none for it · nothing is replaced"), self.bring_save))
        patches = rommlib.romm_patches(self.known()) if installed and self.box_facts().get("patch") else []
        if patches:
            on, came = self.patch_on(), self.patch_came()
            # i18n: a game's Actions: the patches (rom hacks, translations, fixes) RomM keeps for it
            box.append((_("Patches"), _("On: %s") % (on or came) if on or came else
                        _n("{n:,} in RomM · none on", "{n:,} in RomM · none on", len(patches)).format(n=len(patches)),
                        # (the one it came with is the game's own file: no other goes beside it)
                        self.say_patch_came if came and not on else lambda: self.open_patches(patches)))
        if installed:
            m = ManageMenu(app, rom, then=self.then, plan=plan)
            play = m.plan["play"][0]                   # the menu's own Play now: the page's verb has it
            entries += [menu_tab(_("On this box"))] + box + [e for e in m.entries if e and e[0] != play]
        elif box:
            entries += [menu_tab(_("On this box"))] + box
        app.modal = ActionMenu(app, rom_title(rom), entries, fold=True)

    def view_shots(self):
        """The screenshots full screen, from the one shown in the art."""
        shots = self.shot_count(self.known()) or []
        if shots:
            self.app.push(ScreenshotViewer(self.app, self, shots[max(0, min(self.shown, len(shots) - 1))]))

    def tap_shot(self, k):
        """A thumbnail tapped: shown in the art; tapped again, full screen."""
        if k == self.shown:
            self.view_shots()
        else:
            self.shown = k

    def versions(self):
        """Y: RomM's other versions over the page; the one picked is shown on it, in this one's place."""
        if also(self.app, self.rom)[1]:
            open_versions(self.app, self.rom, self.show, on_page=True)

    def ask_remove_extras(self):
        app, rom = self.app, self.rom
        system = app.system_for(rom)
        where, stays = app.extras_where(system), self.status()[0] == "installed"
        if dlc_only(system):
            title = _("Remove its DLC?")
            body = (_("Its DLC files go from %s; the game stays.") if stays else _("Its DLC files go from %s.")) % where
        else:
            title = _("Remove its update and DLC?")
            body = (_("Its update and DLC files go from %s; the game stays.") if stays else
                    _("Its update and DLC files go from %s.")) % where
        app.modal = Confirm(app, title, body, _("Remove"), lambda: app.remove_extras(rom, then=self.forget_extras),
                            danger=True)

    def forget_extras(self):
        self.extras_for = None              # read what's here again

    def more_like(self):
        from rbui.screens.games import more_like
        more_like(self.app, self.rom)

    def step(self, d):
        """The previous or next game of the source list (one still loading: stay)."""
        src = self.source
        if src is None:
            return
        i = src.sel + d
        if not 0 <= i < len(src.listed()):
            return
        rom = src.page_rom(i)
        if rom is None:
            return
        src.sel = i
        why = getattr(src, "why", None)
        self.show(rom, why.get(rom["id"]) if isinstance(why, dict) else None)

    # ---- drawing
    def draw(self, c):
        app, f, rom = self.app, self.f, self.rom
        rec = self.record()
        hero, ty, top = page_layout()
        shots = self.shot_count(rec)
        self.shown = min(self.shown, max(0, len(shots or []) - 1))
        page_art(c, app, rom, hero, len(shots) if shots is not None else None, shots[self.shown] if shots else 0)
        (word, rating, _note, _play), ra = self.your_romm(rec)
        facts, progress = game_facts(rec, self.me)
        key, verb, mark, words, frac = self.state()
        lead = (_("Why"), self.why) if self.why else None
        _y, rest = page_words(c, f, hero, rom_title(rec), game_meta(app, rec), lead=lead, body=literal(rec.get("summary") or ""),
                              chip=word, facts=facts, progress=progress, rating=rating or 0,
                              state=(mark, words, frac, verb if key else None), pending=not self.settled(),
                              min_body=2, score=game_score(app, rec))
        tabs = self.tabs(rec)
        tab = self.current_tab(rec)
        note = ""
        if tab == "shots" and shots and len(shots) > 1:
            note = _("{shown} of {total}").format(shown=self.shown + 1, total=len(shots))
        elif key == "pause":                    # downloading or queued: leaving doesn't stop it
            note = _("The download keeps going if you leave this page")
        tab_row(c, f, ty, [(k, label, "") for k, label in tabs], tab, note, app=app, on_tap=self.tap_tab,
                glyphs=len(tabs) > 1)
        self.thumbs, self.door = [], None
        if tab == "shots":
            self.draw_shots(c, shots or [], top)
        elif tab == "ach":
            self.draw_achievements(c, rec, ra, top)
        elif tab == "notes":
            self.draw_notes(c, rec, top)
        else:
            self.draw_about(c, rec, rest, top)

    def about_blocks(self, rec, rest, width):
        """About's parts top down: the rest of the summary ("text", lines), then the facts, paired
        two to a row where both columns fit ("pair", a, b) or one to a row ("one", fact). A fact is
        (label, value, tap or None). Also returns (column 1's label width, column 2's x offset,
        column 2's label width)."""
        f = self.f
        out = []
        facts = [(k, v, None) for k, v in self.facts(rec) if v]
        wide = {_v(w) for w in self.WIDE}
        if also(self.app, self.rom)[1]:
            facts.append((_("Versions"), self.versions_fact(f.body, width - 160), self.versions))
            wide.add(_("Versions"))
        small = [x for x in facts if x[0] not in wide]
        big = [x for x in facts if x[0] in wide]
        a, b = small[0::2], small[1::2]
        # every label a page can show sets the label column, so the values sit at one x whether
        # the game is here or not (and whatever facts this one has)
        every = [measure(f.small, _v(k)) for k in self.LABELS + self.WIDE] + [measure(f.small, _("Versions"))]
        lw_a = max(every)
        vw_a = max([measure(f.body, x[1]) for x in a] or [0])
        col2 = max(COL, lw_a + 16 + vw_a + 40)
        lw_b = max(measure(f.small, _v(k)) for k in self.LABELS)
        vw_b = max([measure(f.body, x[1]) for x in b] or [0])
        if b and col2 + lw_b + 16 + vw_b <= width:
            for k in range(len(a)):
                out.append(("pair", a[k], b[k] if k < len(b) else None))
        else:                                       # one to a row: every label in the one column
            out += [("one", x) for x in small]
        out += [("one", x) for x in big]
        if rest and rest == plain(literal(rec.get("summary") or "")):   # none of it in the hero: it leads About
            out.insert(0, ("text", wrap(f.body, rest, width, whole_words=True)))
        elif rest:                                  # the summary's rest, after what the hero shows of it
            out.append(("text", wrap(f.body, rest, width, whole_words=True)))
        return out, (lw_a, col2, lw_b)

    def draw_about(self, c, rec, rest, top):
        """The summary's rest (larger text, a long summary), the facts table, and the QR to the
        game in RomM at the right. The left part scrolls (up/down) by whole lines and rows: only
        whole ones show, never one cut at the foot, with a scroll bar beside them when there's more."""
        app, f = self.app, self.f
        right = W - M
        qr = self.draw_qr(c, top)
        if qr:
            right = qr - 32
        width = right - M - 14                      # (room for the scroll bar)
        blocks, (lw_a, col2, lw_b) = self.about_blocks(rec, rest, width)
        bh = f.body.get_height() / theme.K
        L = leading(f.body, 28)
        row = T(ROW)
        base = (f.body.get_ascent() - f.small.get_ascent()) / theme.K
        units = []                                  # (kind, what, step down to the next, ink height)
        for blk in blocks:
            if blk[0] == "text":
                n = len(blk[1])
                units += [("line", ln, L if k < n - 1 else bh + T(14), bh) for k, ln in enumerate(blk[1])]
            else:
                units.append((blk[0], blk, row, bh + 2))
        room = PAGE_END - top
        self.about_max = about_scroll_max([(u[2], u[3]) for u in units], room)
        self.about_off = min(self.about_off, self.about_max)
        y = top
        shown = 0
        for kind, blk, step, ink in units[self.about_off:]:
            if y + ink > top + room:
                break
            if kind == "line":
                text(c, f.body, blk, (M, y), theme.DIM)
            elif kind == "pair":
                self.fact_cell(c, blk[1], M, lw_a, col2 - 32, y, base)
                if blk[2]:
                    self.fact_cell(c, blk[2], M + col2, lw_b, width - col2, y, base)
            else:
                self.fact_cell(c, blk[1], M, lw_a, width, y, base)
                if blk[1][2]:
                    app.hit((M - 8, y - 6, width + 16, row), blk[1][2])
            y += step
            shown += 1
        if self.about_max:                          # beside what scrolls, not out at the QR
            far = M
            for kind, blk, _step, _ink in units:
                if kind == "line":
                    far = max(far, M + measure(f.body, blk))
                elif kind == "pair" and blk[2]:
                    far = max(far, M + col2 + lw_b + 16 + measure(f.body, blk[2][1]))
                else:
                    far = max(far, M + lw_a + 16 + measure(f.body, blk[1][1]))
            sx = min(right - 4, far + 24)
            scrollbar(c, (sx, top + 2, 4, room - 4), shown / len(units), self.about_off / self.about_max)

    def fact_cell(self, c, fact, x, lw, width, y, base):
        """A fact: its label in small DIM, its value in body TEXT 16 after the widest label, on one baseline."""
        f = self.f
        label, value, _tap = fact
        text(c, f.small, label, (x, y + base), theme.DIM)
        vx = x + lw + 16
        fit_line(c, value, (vx, y), theme.TEXT, max(40, x + width - vx), (f.body, f.small), bg=theme.BG,
                 slot=("about", label))

    def draw_qr(self, c, top):
        """The QR to the game's page in RomM at the right of About, its caption right-aligned
        beside it. Returns the caption's left (what's left of it is About's), or None without it."""
        app, f, rom = self.app, self.f, self.rom
        url = rommlib.display_url(app.cfg.get("url") or "", mask="").rstrip("/")
        rid = rom["id"]
        if rid < 0:                     # a version in a game's folder: that game's page has it
            rid = rom.get("_of") or (app.details.get(rid) or {}).get("_of")
        if not url or not rid:
            return None
        if self.qr is None:
            self.qr = rommlib.qr_matrix("%s/rom/%d" % (url, rid))
        box = pygame.Rect(W - M - QR, top, QR, QR)
        draw_qr(c, self.qr, box)
        x = box.left - 20
        host = "%s/rom/%d" % (url.split("://")[-1], rid)
        # i18n: beside a game's QR code on its page; \n is where the line breaks
        lines = [s for s in _("Open it in RomM\non your phone").split("\n") if s]
        L = leading(f.body, 30)
        left = x - max([measure(f.body, s) for s in lines] + [measure(f.small, host)])
        if left < M + 420:                          # (a long language, larger text): the address alone
            lines, left = [], x - min(measure(f.small, host), 320)
        y = top + 4
        for s in lines:
            text(c, f.body, s, (x, y), theme.TEXT, "topright")
            y += L
        fit_line(c, host, (x, y + (6 if lines else 0)), theme.DIM, x - left, (f.small, f.tiny), "topright",
                 bg=theme.BG, slot="game-qr")
        return left

    def draw_shots(self, c, shots, top):
        """The screenshots as thumbnails; the one shown in the art has a dot under it. A tap shows one,
        a tap on the one shown opens them full screen."""
        app, rom = self.app, self.rom
        for k, i in enumerate(shots):
            r = pygame.Rect(M + k * (SHOT_W + SHOT_GAP), top, SHOT_W, SHOT_H)
            shot(c, app, rom, i, r, radius=8)
            rrect(c, theme.LINE, r.inflate(2, 2), 9, 1)
            if k == self.shown:
                rrect(c, theme.TEXT, (r.centerx - 3, r.bottom + 9, 6, 6), 3)
            app.hit(r, lambda k=k: self.tap_shot(k))
            self.thumbs.append((k, r))

    def draw_achievements(self, c, rec, ra, top):
        """Left: how many you earned, the points and a meter; right: the newest earned (or the
        first to earn), then the door to the whole list."""
        app, f = self.app, self.f
        if not ra:
            return
        earned, total, hard = ra
        items = self.achievements(rec)
        h1 = f.h1.get_height() / theme.K
        r = text(c, f.h1, _("{earned} of {total}").format(earned=earned, total=total), (M, top - 6), theme.TEXT)
        asc = (f.h1.get_ascent() - f.body.get_ascent()) / theme.K
        # i18n: after "3 of 8" in big type on a game's Achievements tab
        fit_line(c, _("earned"), (r.right + 12, top - 6 + asc), theme.DIM, max(40, SECOND - 36 - r.right - 12),
                 (f.body, f.small), bg=theme.BG, slot="ach-earned")
        y = top - 6 + h1 + 6
        bh = f.body.get_height() / theme.K
        if items:
            pts = sum(a["points"] for a in items if a["earned"] is not None)
            every = sum(a["points"] for a in items)
            line = _("{points} of {all} points, {hard} in hardcore").format(points=pts, all=every, hard=hard) if hard \
                else _("{points} of {all} points").format(points=pts, all=every)
        else:
            line = _n("{:,} in hardcore", "{:,} in hardcore", hard).format(hard) if hard else ""
        if line:
            fit_line(c, line, (M, y), theme.DIM, SECOND - 36 - M, (f.body, f.small), bg=theme.BG, slot="ach-points")
            y += bh + 10
        meter(c, (M, y, 320, 4), [(earned / total if total else 0.0, theme.GREEN)])
        y += 4 + T(12)
        fit_line(c, _("From RetroAchievements, through RomM"), (M, y), theme.DIM, SECOND - 36 - M, (f.small, f.tiny),
                 bg=theme.BG, slot="ach-source")
        if not items:
            return
        x0, x1 = SECOND, W - M
        pitch = T(ACH_ROW)
        got = [a for a in items if a["earned"] is not None]
        rows = (got or [a for a in items if a["earned"] is None])[:ACH_ROWS]
        rows = rows[:max(0, int((PAGE_END - top - pitch - 9) // pitch))]
        date_w = max([measure(f.small, day(a["earned"])) for a in rows if a["earned"] is not None] or [0])
        y = top
        for a in rows:
            cy = y + bh / 2
            state_mark(c, "here" if a["earned"] is not None else "absent", (x0 + 8, cy))
            right = x1
            if a["earned"] is not None:
                text(c, f.small, day(a["earned"]), (x1, cy), theme.DIM, "midright")
            if date_w:
                right = x1 - date_w - 24
            pr = text(c, f.small, _n("%d point", "%d points", a["points"]) % a["points"], (right, cy), theme.DIM,
                      "midright")
            fit_line(c, a["title"], (x0 + 26, y), theme.TEXT, max(40, pr.left - 20 - (x0 + 26)), (f.body, f.small),
                     bg=theme.BG, slot=("ach-row", a["title"]))
            y += pitch
        rrect(c, theme.LINE, (x0, y - 4, x1 - x0, 1), 0)
        y += 5
        left = total - earned
        if not left:
            door = _n("All {total:,}, every one earned", "All {total:,}, every one earned", total).format(total=total)
        elif not earned:
            door = _n("All {total:,}, and how to earn them", "All {total:,}, and how to earn them", total).format(total=total)
        else:
            door = _n("All {total:,}, and how to earn the {left:,} to go", "All {total:,}, and how to earn the {left:,} to go",
                      left).format(total=total, left=left)
        fit_line(c, door, (x0, y), theme.TEXT, x1 - x0 - 30, (f.body, f.small), bg=theme.BG, slot="ach-door")
        chevron(c, theme.DIM, (x1 - 6, y + bh / 2), "right")
        self.door = pygame.Rect(x0 - 8, y - 6, x1 - x0 + 16, bh + 12)
        app.hit(self.door, lambda: self.show_achievements(items))

    def draw_notes(self, c, rec, top):
        """Your newest note in RomM behind the lead's rule, then where it's from."""
        f = self.f
        notes = self.notes(rec)
        if not notes:
            return
        words = literal(plain(notes[0]["content"] or notes[0]["title"]))
        sh = f.small.get_height() / theme.K
        bh = f.body.get_height() / theme.K
        L = leading(f.body, 28)
        width = min(800, W - 2 * M - 16)
        room = PAGE_END - top - sh - T(10)
        n = max(1, int((room - bh) // L) + 1)
        lines = wrap(f.body, words, width, whole_words=True)
        x = M + 16
        if len(lines) <= n:
            for k, ln in enumerate(lines):
                text(c, f.body, ln, (x, top + k * L), theme.TEXT)
            h = L * (len(lines) - 1) + bh
        else:
            h = L * (n - 1) + bh
            scroll_text(c, f.body, words, (x, top, width, h), theme.TEXT, line_h=28, bg=theme.BG, slot="game-note")
        y = top + h + T(10)
        cap = _("Your note, written in RomM") if len(notes) == 1 else \
            _n("Your newest of {:,} notes, written in RomM", "Your newest of {:,} notes, written in RomM",
               len(notes)).format(len(notes))
        fit_line(c, cap, (x, y), theme.DIM, width, (f.small, f.tiny), bg=theme.BG, slot="game-note-cap")
        rrect(c, lead_rule(), (M, top + 3, 3, y + sh - top - 6), 1)


def hard_mark(c, center, r=5):
    """Earned in hardcore: a small filled diamond in the text's colour (the focused row's state line
    says it in words)."""
    x, y = center
    polygon(c, theme.TEXT, [(S(x), S(y - r)), (S(x + r), S(y)), (S(x), S(y + r)), (S(x - r), S(y))])


class AchievementsScreen(ListScreen):
    """A game's RetroAchievements as RomM lists them, in the List look under the game's compact
    hero, which shows the focused one in full (its description, points, when you earned it). Tabs
    (LB/RB): All, Earned, To earn. The ones you earned come first (newest first), then the rest in
    RA's order. items: rommlib.ra_achievements(). Read-only: B goes back to the game's page."""
    TABS = (("all", N_("All")), ("earned", N_("Earned")), ("left", N_("To earn")))
    ROWS = 7

    def __init__(self, app, items, rom=None):
        super().__init__(app)
        self.items = list(items)
        self.rom = rom
        self.tab = "all"
        self.sel = self.scroll = 0
        self.rects = []

    def listed(self):
        if self.tab == "earned":
            return [a for a in self.items if a["earned"] is not None]
        if self.tab == "left":
            return [a for a in self.items if a["earned"] is None]
        return self.items

    def tabs(self):
        """[(key, label, count)]: the tabs with something in them (All always)."""
        n = {"all": len(self.items), "earned": sum(1 for a in self.items if a["earned"] is not None)}
        n["left"] = n["all"] - n["earned"]
        return [(k, _v(label), "{:,}".format(n[k])) for k, label in self.TABS if k == "all" or n[k]]

    def crumbs(self):
        return self.trail(_("Achievements"))

    def hints(self):
        out = []                                        # (LB/RB: the tab row shows them, as Home's)
        if len(self.listed()) > self.ROWS:
            out.append(("LEFT RIGHT", _("Page")))
        return out + [("B", _("Back"))]

    def action(self, a):
        if a in ("l1", "r1"):
            keys = [k for k, _l, _c in self.tabs()]
            i = keys.index(self.tab) if self.tab in keys else 0
            self.tab_to(keys[max(0, min(len(keys) - 1, i + (1 if a == "r1" else -1)))])
        elif not self.nav(a):
            super().action(a)

    def tab_to(self, key):
        if key != self.tab:
            self.tab, self.sel, self.scroll = key, 0, 0

    def counts(self):
        """(earned, total, points earned, points in all)."""
        got = [a for a in self.items if a["earned"] is not None]
        return len(got), len(self.items), sum(a["points"] for a in got), sum(a["points"] for a in self.items)

    def row(self, a):
        """(title, points, when earned or "", earned): what a row shows."""
        pts = _n("%d point", "%d points", a["points"]) % a["points"]
        if a["earned"] is None:
            return a["title"], pts, "", False
        when = day(a["earned"]) or _("Earned")
        return a["title"], pts, when, True

    def focused(self):
        rows = self.listed()
        return rows[max(0, min(self.sel, len(rows) - 1))] if rows else None

    def draw(self, c):
        app, f = self.app, self.f
        hero = hero_frame("compact")[0]
        rom = self.rom
        if rom is not None:
            rec = dict(rom, **(app.details.get(rom["id"]) or {}))
            paths = rommlib.screenshot_paths(rec)
            game_art(c, app, rom, hero, len(paths) if rom["id"] in app.details or paths else None, 0)
        a = self.focused()
        earned, total, pts, every = self.counts()
        if a is not None:
            title, points, when, got = self.row(a)
            meta = ", ".join(s for s in (rom_title(rom) if rom else "", points) if s)
            if got and a["hardcore"]:                    # the rows show it as a mark; here, in words
                when = _("%s, hardcore") % when
            st = ("here", _("Earned %s") % when) if got else ("absent", _("Not earned yet"))
            page_words(c, f, hero, title, meta, body=a["description"] or "", state=(st[0], st[1], None),
                       size="compact", max_body=3, body_slides=True, slot="ach-hero")
        else:
            page_words(c, f, hero, _("Achievements"), rom_title(rom) if rom else "", size="compact", slot="ach-hero")
        ty = hero.bottom + 18
        tabs = self.tabs()
        tab_row(c, f, ty, tabs, self.tab, _("{points} of {all} points").format(points=pts, all=every), app=app,
                on_tap=self.tab_to, glyphs=len(tabs) > 1)
        self.draw_rows(c, ty + T(PAGE_STEP))

    def draw_rows(self, c, top):
        """The List look: rows T(38) high, 5 apart, as many as fit to the content's foot; the
        focused one lifted with the focus ring, drawn last."""
        app, f = self.app, self.f
        rows = self.listed()
        rh, gap = T(38), 5
        hard = sum(1 for a in rows if a.get("hardcore") and a["earned"] is not None)
        sh = f.small.get_height() / theme.K
        end = PAGE_END - (sh + 10 if hard else 0)   # the diamond's key at the foot, when there's a diamond
        self.ROWS = max(1, int((end - top + gap) // (rh + gap)))
        n = len(rows)
        self.sel = max(0, min(self.sel, n - 1)) if n else 0
        if self.sel < self.scroll:
            self.scroll = self.sel
        elif self.sel >= self.scroll + self.ROWS:
            self.scroll = self.sel - self.ROWS + 1
        self.scroll = max(0, min(self.scroll, max(0, n - self.ROWS)))
        x0, x1 = M, W - M - (16 if n > self.ROWS else 0)
        shown = list(range(self.scroll, min(n, self.scroll + self.ROWS)))
        pts_w = max([measure(f.small, self.row(rows[i])[1]) for i in shown] or [0])
        when_w = max([measure(f.small, self.row(rows[i])[2]) for i in shown] or [0])
        self.rects = [(i, pygame.Rect(x0, top + k * (rh + gap), x1 - x0, rh)) for k, i in enumerate(shown)]
        order = [p for p in self.rects if p[0] != self.sel] + [p for p in self.rects if p[0] == self.sel]
        for i, r in order:
            app.hit(r, lambda i=i: self.tap_row(i))
            on = i == self.sel
            title, pts, when, got = self.row(rows[i])
            bg = theme.PANEL_HI if on else theme.PANEL
            rrect(c, bg, r, 8)
            if on:
                focus_ring(c, r, 8)
            cy = r.centery
            state_mark(c, "here" if got else "absent", (r.left + 18, cy))
            right = r.right - 16
            if when_w:
                text(c, f.small, when, (right, cy), theme.DIM, "midright")
                if rows[i]["hardcore"] and got:          # earned in hardcore: a diamond in its own column
                    hard_mark(c, (right - when_w - 14, cy))
                right -= when_w + 24 + 16
            text(c, f.small, pts, (right, cy), theme.DIM, "midright")
            right -= pts_w + 24
            fit_line(c, title, (r.left + 40, cy), theme.TEXT if on else theme.DIM, right - (r.left + 40),
                     (f.body, f.small), "midleft", bg=bg, slot=("ach-list", i))
        if n > self.ROWS:
            scrollbar(c, (x1 + 6, top, 4, self.ROWS * (rh + gap) - gap), self.ROWS / n, self.sel / max(1, n - 1))
        if hard:                                    # the key to the diamond: "◆ 1 in hardcore"
            ky = PAGE_END - sh
            hard_mark(c, (M + 18, ky + sh / 2))
            text(c, f.small, _n("{:,} in hardcore", "{:,} in hardcore", hard).format(hard), (M + 40, ky), theme.DIM)
