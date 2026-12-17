"""A game's one action (game_verb: what A does for it, press_verb: doing it) and the small
lines about a game (when, how long ago)."""
import datetime
import re
import time

import rommlib
from rommlib import human_size, tr as _, trn as _n, trc as _c, trv as _v
from rbui import theme

VERB_H = 52                 # a panel's foot button's height (layout.Panel.reserve)


def _game_case(app, rom, status=None):
    """Where a game stands, for game_state and game_verb: ("nosystem" | "installed" | "active" |
    "failed" | "missing", system, job, progress fraction)."""
    st, j = status or app.rom_status(rom)
    system = app.system_for(rom)
    if not system:
        return "nosystem", system, j, 0
    if st == "active":
        return st, system, j, (j.done_bytes / j.total_bytes) if j.total_bytes else 0
    return (st if st in ("installed", "failed") else "missing"), system, j, 0


def game_verb(app, rom, status=None, play=None, play_detail=None, go_detail=None):
    """verb_button's arguments for a game: Play now when it's on the box, Download (and its size,
    or go_detail) when not, its progress while it downloads, nothing to do without a system.
    status: (state, job) when the screen knows better than app.rom_status (a disc set). play and
    play_detail: None says "Play now" and "on this box"."""
    case, _system, j, frac = _game_case(app, rom, status)
    if case == "nosystem":
        return dict(label=_("No Batocera system for this platform"), kind="off")
    if case == "installed":
        return dict(label=_("Play now") if play is None else play, kind="play",
                    detail=_("on this box") if play_detail is None else play_detail)
    if case == "active":
        label = _v(j.state)
        if j.state == rommlib.Job.DOWNLOADING:
            label = _("Downloading %(percent)d%%, %(speed)s/s") % {"percent": frac * 100, "speed": human_size(j.speed)}
        return dict(label=label, kind="busy", frac=frac)
    return dict(label=_("Retry download") if case == "failed" else _("Download"), kind="go",
                detail=go_detail if go_detail is not None else human_size(app.rom_bytes(rom)))


def months():
    """The months' short names, January first, in the player's language."""
    return (_c("short month", "Jan"), _c("short month", "Feb"), _c("short month", "Mar"), _c("short month", "Apr"),
            _c("short month", "May"), _c("short month", "Jun"), _c("short month", "Jul"), _c("short month", "Aug"),
            _c("short month", "Sep"), _c("short month", "Oct"), _c("short month", "Nov"), _c("short month", "Dec"))


def day(when, clock=False):
    """A date as every screen shows it: "3 Oct 2026", with clock "3 Oct 2026 20:00". when: epoch
    seconds (local time), a struct_time, or a stamp as the app and ES store them ("2026-10-03
    20:00:05", "2026-10-03", "20261003T200005"). "" for none or one that can't be read."""
    if isinstance(when, str):
        m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})(?:[ T](\d{2}):?(\d{2}))?", when)
        if not m or not 1 <= int(m.group(2)) <= 12:
            return ""
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hm = (m.group(4), m.group(5)) if m.group(4) else None
    elif when:
        t = when if isinstance(when, time.struct_time) else time.localtime(when)
        y, mo, d, hm = t.tm_year, t.tm_mon, t.tm_mday, ("%02d" % t.tm_hour, "%02d" % t.tm_min)
    else:
        return ""
    # a date, "3 Oct 2026": a language puts its day, month and year in its own order
    date = _("{day} {month} {year}").format(day=d, month=months()[mo - 1], year=y)
    return date + (" %s:%s" % hm if clock and hm else "")


def time_ago(ts, now=None, minutes=False):
    """When epoch seconds ts was, in calendar days: "today", "yesterday", "3 days ago",
    "2 weeks ago", "5 months ago", "2 years ago". minutes: the last hour as "just now" and
    "12 min ago"."""
    if not ts:
        return ""
    now = time.time() if now is None else now
    if minutes and now - ts < 3600:
        m = int(max(0, now - ts) // 60)
        return _("just now") if m < 1 else _n("%d min ago", "%d min ago", m) % m
    days = (datetime.date.fromtimestamp(now) - datetime.date.fromtimestamp(ts)).days
    if days <= 0:
        return _("today")
    if days == 1:
        return _("yesterday")
    if days < 14:
        return _n("%d day ago", "%d days ago", days) % days
    if days < 60:
        return _n("%d week ago", "%d weeks ago", days // 7) % (days // 7)
    if days < 730:
        return _n("%d month ago", "%d months ago", days // 30) % (days // 30)
    return _n("%d year ago", "%d years ago", days // 365) % (days // 365)


def time_left(secs, about=True):
    """A duration as said on screen: "40 s", "about 7 min", "about 1 h 20 min" ("7 min" without
    about, where the line already says it's a guess and the word coming and going would move it)."""
    secs = max(0, int(round(secs)))
    if secs < 60:
        return _("%d s") % max(1, secs)
    mins = max(1, round(secs / 60))
    said = _("%d min") % mins if mins < 60 else _("%(hours)d h %(minutes)d min") % dict(zip(("hours", "minutes"), divmod(mins, 60)))
    return _("about %s") % said if about else said


def already_queued(j):
    """What asking for a game that's in the download queue already says: where it stands."""
    J = rommlib.Job
    state = getattr(j, "state", None)
    if state == J.QUEUED and j.short_space:
        return _("Already queued: it waits for %s of space") % human_size(j.short_space)
    if state == J.QUEUED:
        return _("Already in the download queue")
    if state in (J.VERIFYING, J.EXTRACTING):
        return _("Already downloaded: it's being unpacked")
    return _("Already downloading")


def press_verb(app, rom, status=None):
    """What pressing a game's verb does: Play now when it's on the box (or says why it can't
    start), the download prompt when it isn't, a word while it downloads."""
    st, j = (status or app.rom_status(rom))[:2]
    if not app.system_for(rom):
        app.toast(_("No Batocera system for this platform"), theme.AMBER)
    elif st == "installed":
        label, why, fn = app.play_entry(rom)
        if fn:
            fn()
        else:
            app.toast(why, theme.AMBER)
    elif st == "active":
        app.toast(already_queued(j), theme.AMBER)
    else:
        from rbui.modals import DownloadConfirm
        app.modal = DownloadConfirm(app, rom)


def rom_year(rom):
    """The year RomM says a game came out ("" when it doesn't)."""
    ts = (rom.get("metadatum") or {}).get("first_release_date")
    try:
        ts = int(ts)
        return time.strftime("%Y", time.gmtime(ts / (1000 if ts > 10 ** 11 else 1))) if ts else ""
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def meta_line(app, rom, platform=True, players=True):
    """A game in one grey line: platform · year · two genres · up to N players (what's known)."""
    md = rom.get("metadatum") or {}
    bits = []
    if platform:
        pl = app.platform_by_id.get(rom.get("platform_id")) or {}
        bits.append(pl.get("display_name") or pl.get("name") or rom.get("platform_display_name") or "")
    bits.append(rom_year(rom))
    bits.append(", ".join((md.get("genres") or rom.get("genres") or [])[:2]))
    n = rommlib.max_players(md.get("player_count"))
    if players and n > 1:
        bits.append(_n("up to %d player", "up to %d players", n) % n)
    return " · ".join(b for b in bits if b)
