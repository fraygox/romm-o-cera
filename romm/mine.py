"""Your side of RomM, read-only: statuses and lists, notes, RetroAchievements
progress, screenshots. Plain functions over RomM's records (no requests)."""
import calendar
import json
import os
import re

from . import core as _core, i18n as _i18n


# RomM 5.4's own status words (RomUserStatus) and its web UI's names for them
# i18n: RomM's own name for this status: write it as RomM's web page shows it in your language
STATUS_LABELS = {"incomplete": _i18n.N_("Incomplete"),
                 "finished": _i18n.N_("Finished"),                # i18n: RomM's own name for this status: write it as RomM's web page shows it in your language
                 "completed_100": _i18n.N_("Completed 100%"),     # i18n: RomM's own name for this status: write it as RomM's web page shows it in your language
                 "retired": _i18n.N_("Retired"),                  # i18n: RomM's own name for this status: write it as RomM's web page shows it in your language
                 "never_playing": _i18n.N_("Never Playing")}      # i18n: RomM's own name for this status: write it as RomM's web page shows it in your language

# your lists: name -> (RomM's statuses filter values, any of them; order_by; order_dir). Now
# Playing and Backlogged are RomM's two flags; the rest one each of its statuses (RomUserStatus)
USER_LISTS = {
    "playing": (("now_playing",), "last_played", "desc"),
    "backlog": (("backlogged",), "name", "asc"),
    "incomplete": (("incomplete",), "last_played", "desc"),
    "finished": (("finished",), "last_played", "desc"),
    "completed_100": (("completed_100",), "last_played", "desc"),
    "retired": (("retired",), "name", "asc"),
    "never_playing": (("never_playing",), "name", "asc"),
}
# each list's name as the screens show it, and RomM's own name for the mark that puts a game on
# it (its web page's words); STATUS_LISTS: the ones behind Your status, in RomM's order
LIST_LABELS = {"playing": _i18n.N_("Now Playing"), "backlog": _i18n.N_("Backlog"), **STATUS_LABELS}
# i18n: RomM's own name for this mark: write it as RomM's web page shows it in your language
LIST_MARKS = {"playing": _i18n.N_("Now Playing"),
              "backlog": _i18n.N_("Backlogged"),     # i18n: RomM's own name for this mark: write it as RomM's web page shows it in your language
              **STATUS_LABELS}
STATUS_LISTS = ("incomplete", "finished", "completed_100", "retired", "never_playing")


def utc_seconds(stamp):
    """Epoch seconds of one of RomM's datetimes ("2026-10-01T12:30:00Z", "+02:00",
    fractions; one without a zone is UTC, as RomM writes them): None when there
    is none or it isn't one."""
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.\d+)?\s*(?:Z|([+-])(\d\d)(?::?(\d\d))?)?",
                 stamp or "") if isinstance(stamp, str) else None
    if not m:
        return None
    try:
        t = calendar.timegm(tuple(int(x) for x in m.groups()[:6]) + (0, 0, 0))
    except (ValueError, OverflowError):
        return None
    if m.group(7):
        off = int(m.group(8)) * 3600 + int(m.group(9) or 0) * 60
        t -= off if m.group(7) == "+" else -off
    return t


def user_status(rom):
    """Your RomM status of a game, from the rom_user any list or detail record
    carries (RomM 5.x): {"status": "finished" or None, "label": "Finished" or
    "", "now_playing", "backlogged", "hidden": bools, "rating", "difficulty",
    "completion": RomM's ints (0 = unset), "last_played": epoch seconds or
    None, "has_notes": bool}. A game you never marked (RomM's stand-in, id -1,
    or no rom_user at all) has everything off."""
    ru = rom.get("rom_user") if isinstance(rom, dict) else None
    ru = ru if isinstance(ru, dict) else {}

    def num(k):
        v = ru.get(k)
        return v if type(v) is int else 0
    status = ru.get("status") if ru.get("status") in STATUS_LABELS else None
    return {"status": status, "label": _i18n.trv(STATUS_LABELS.get(status, "")),
            "now_playing": ru.get("now_playing") is True, "backlogged": ru.get("backlogged") is True,
            "hidden": ru.get("hidden") is True, "rating": num("rating"), "difficulty": num("difficulty"),
            "completion": num("completion"), "last_played": utc_seconds(ru.get("last_played")),
            "has_notes": rom.get("has_notes") is True if isinstance(rom, dict) else False}


def on_user_list(rom, name):
    """True when the game's rom_user puts it on that USER_LISTS list."""
    st = user_status(rom)
    if st["hidden"]:
        return False
    flags = {"now_playing": st["now_playing"], "backlogged": st["backlogged"]}
    return any(flags[v] if v in flags else st["status"] == v for v in USER_LISTS[name][0])


def my_notes(detail, user_id=None):
    """Your own notes on a game, newest first, from a detail record's
    all_user_notes (RomM 5.4 keeps notes apart from rom_user): [{"title",
    "content" (RomM's raw Markdown), "updated_at" (epoch seconds), "public"}].
    user_id: yours (Api.me()["id"]); without it, rom_user's."""
    if user_id is None:
        uid = (detail.get("rom_user") or {}).get("user_id")
        user_id = uid if type(uid) is int and uid > 0 else None
    out = []
    for n in detail.get("all_user_notes") or []:
        if not isinstance(n, dict) or user_id is None or n.get("user_id") != user_id:
            continue
        out.append({"title": str(n.get("title") or ""), "content": str(n.get("content") or ""),
                    "updated_at": utc_seconds(n.get("updated_at")), "public": n.get("is_public") is True})
    out.sort(key=lambda n: n["updated_at"] or 0, reverse=True)
    return out


def ra_progress(user, rom):
    """Your RetroAchievements progress in a game, from Api.me()'s
    ra_progression matched on the rom's ra_id: {"earned", "earned_hardcore",
    "total", "last" (epoch seconds or None), "award" ("mastered"... or "")}, or
    None (no RA game, no RA account linked in RomM, or nothing earned yet)."""
    ra_id = rom.get("ra_id")
    prog = (user or {}).get("ra_progression") if isinstance(user, dict) else None
    if not ra_id or not isinstance(prog, dict):
        return None
    for r in prog.get("results") or []:
        if isinstance(r, dict) and r.get("rom_ra_id") == ra_id:
            def num(k):
                v = r.get(k)
                return v if type(v) is int and v >= 0 else 0
            earned = num("num_awarded") or len(r.get("earned_achievements") or [])
            return {"earned": earned, "earned_hardcore": num("num_awarded_hardcore"),
                    "total": num("max_possible"), "last": utc_seconds(r.get("most_recent_awarded_date")),
                    "award": str(r.get("highest_award_kind") or "")}
    return None


def ra_linked(user):
    """True when your RomM account has a RetroAchievements account linked: RomM names it
    (ra_username) or keeps progress for it. A RomM without one sends ra_progression as {}."""
    if not isinstance(user, dict):
        return False
    prog = user.get("ra_progression")
    return bool(user.get("ra_username")) or (isinstance(prog, dict) and bool(prog.get("results")))


def ra_achievements(user, rom):
    """The game's RetroAchievements set with what you earned (RomM's merged_ra_metadata
    achievements against Api.me()'s earned_achievements for its ra_id): [{"title",
    "description", "points", "earned" (epoch seconds or None), "hardcore": bool}], the earned
    ones first (newest first), then the rest in RA's own order. RomM 5.5 names an earned one by
    its RA id ("ra_id"; "id" is the badge, which achievements can share), an older RomM by the
    badge alone. [] for a game with no set."""
    if not isinstance(rom, dict) or not rom.get("ra_id"):
        return []
    ach = [a for a in ((rom.get("merged_ra_metadata") or {}).get("achievements") or []) if isinstance(a, dict)]
    by_ra, by_badge = {}, {}
    prog = (user or {}).get("ra_progression") if isinstance(user, dict) else None
    for r in (prog.get("results") or []) if isinstance(prog, dict) else []:
        if isinstance(r, dict) and r.get("rom_ra_id") == rom["ra_id"]:
            for e in r.get("earned_achievements") or []:
                if isinstance(e, dict) and e.get("ra_id") is not None:
                    by_ra[str(e["ra_id"])] = e
                elif isinstance(e, dict) and e.get("id") is not None:
                    by_badge[str(e["id"])] = e            # an older RomM: the badge only (some share one)
    got, key = (by_ra, "ra_id") if by_ra else (by_badge, "badge_id")
    out = []
    for i, a in enumerate(ach):
        e = got.get(str(a.get(key))) if a.get(key) is not None else None
        hard = utc_seconds(e.get("date_hardcore")) if e else None
        pts = a.get("points")
        out.append({"title": str(a.get("title") or ""), "description": str(a.get("description") or ""),
                    "points": pts if type(pts) is int and pts >= 0 else 0,
                    "earned": (utc_seconds(e.get("date")) or hard or 0) if e else None, "hardcore": bool(hard),
                    "_order": (a.get("display_order") if type(a.get("display_order")) is int else 0, i)})
    out.sort(key=lambda a: (a["earned"] is None, -(a["earned"] or 0), a["_order"]))
    for a in out:
        del a["_order"]
    return out


def server_paths(paths):
    """The plain server paths among paths (the only ones the session may fetch), in order, no repeats."""
    out = []
    for p in paths or []:
        if isinstance(p, str) and p.startswith("/") and not p.startswith("//") \
                and ".." not in p.split("?")[0].split("/") and p not in out:
            out.append(p)
    return out


def screenshot_paths(rom):
    """The game's screenshots on the RomM server (merged_screenshots: what
    RomM's scrapers stored), as server paths Api.fetch_screenshot takes;
    anything that isn't a plain server path is left out."""
    return server_paths(rom.get("merged_screenshots"))


def collection_cover_paths(coll):
    """A collection's cover paths (path_covers_small: RomM's own 2x2 of its games' covers,
    up to four used), as server paths Api.fetch_collection_cover takes."""
    return server_paths(coll.get("path_covers_small"))[:4]


# ------------------------------------------------------------------ walkthroughs (RomM 5.5)

WALKTHROUGH_EXTS = (".txt", ".md")        # what the app can show: text (a GameFAQs guide RomM fetched is .txt)
WALKTHROUGH_MAX = 4 << 20                 # bytes of one: the longest text guides are a couple of MB
WALKTHROUGH_COLS = 80                     # the width text guides are written to


def walkthroughs(detail):
    """A game's walkthroughs the app can show, from its detail record: RomM's files of the
    walkthrough category that are text, by name: [{"id", "name" (without the extension),
    "file_name", "size"}]. A PDF or a picture is left to RomM's own page."""
    out = []
    for f in detail.get("files") or []:
        if not isinstance(f, dict) or str(f.get("category")).lower() != "walkthrough" or type(f.get("id")) is not int:
            continue
        name = str(f.get("file_name") or "")
        size = f.get("file_size_bytes")
        if name.lower().endswith(WALKTHROUGH_EXTS) and f.get("missing_from_fs") is not True \
                and (type(size) is not int or size <= WALKTHROUGH_MAX):
            out.append({"id": f["id"], "name": name.rsplit(".", 1)[0], "file_name": name, "size": size if type(size) is int else 0})
    return sorted(out, key=lambda w: w["name"].lower())


def walkthrough_lines(raw, cols=WALKTHROUGH_COLS):
    """A text guide as the lines to show: decoded (UTF-8, else Latin-1: old guides), tabs spread
    to 8, what can't be drawn dropped, a line longer than cols cut at a space into several (the
    following ones as far in as it began), the empty lines at both ends gone and never more
    than two in a row. Columns stay as written: guides draw their tables and maps with them."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raw = raw.decode("latin-1")
    out, blank = [], 0
    for ln in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        ln = "".join(ch for ch in ln.expandtabs(8) if ch >= " " and ch != "\x7f").rstrip()
        if not ln:
            blank += 1
            if blank <= 2 and out:
                out.append("")
            continue
        blank = 0
        pad = ln[:len(ln) - len(ln.lstrip())]
        pad = pad if len(pad) < cols // 2 else ""
        # what's left of the line is pre + ln[pos:]: only each piece is copied, never the rest
        # of the line again (a guide of one 4 MiB line took seconds that way)
        pos, pre, n = 0, "", len(ln)
        while len(pre) + n - pos > cols:
            head = pre + ln[pos:pos + cols + 1 - len(pre)]
            cut = head.rfind(" ", len(pad) + 1, cols + 1)
            cut = cut if cut > len(pad) else cols
            out.append(head[:cut].rstrip())
            pos += cut - len(pre)
            while pos < n and ln[pos].isspace():
                pos += 1
            pre = pad
        out.append(pre + ln[pos:] if pos else ln)
    while out and not out[-1]:
        out.pop()
    return out


def reader_path():
    return os.path.join(_core.DATA_DIR, "reader.json")        # where each text was left: {key: line}


READER_KEEP = 100             # texts whose place is remembered


def reader_place(key):
    """The line a text was left at (0: never opened, or not remembered any more)."""
    try:
        with open(reader_path()) as f:
            got = json.load(f)
        v = got.get(key) if isinstance(got, dict) else None
        return v if type(v) is int and v > 0 else 0
    except (OSError, ValueError):
        return 0


def reader_leave(key, line):
    """Remember the line a text is left at (the newest READER_KEEP of them). A full disk: not remembered."""
    try:
        with open(reader_path()) as f:
            got = json.load(f)
        got = got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        got = {}
    got.pop(key, None)
    got[key] = int(line)
    keep = dict(list(got.items())[-READER_KEEP:])
    try:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        _core.atomic_write_json(reader_path(), keep)
    except OSError as e:
        _core.log("reader: %r" % e)

