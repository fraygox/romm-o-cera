"""On this box: shared data and the space bar, for its screens."""
import os
import re
import time

import pygame
import rommlib
from rommlib import human_size
from rbui import theme
from rbui.draw import hatch, measure, meter, rrect, text
from rbui.widgets.hero import day


# ---- On this box: shared data and the space bar


def installed_games(lib):
    """Games RomM-o-Cera installed that are still on the box, biggest first.
    A multi-disc set is one row."""
    out, sets = [], {}
    for rid, rec in lib.snapshot().items():
        paths = [p for p in rec.get("paths", []) if os.path.exists(p)]
        if not paths:
            continue
        g = rec.get("group")
        if g:
            it = sets.get(g["id"])
            if it is None:
                it = sets[g["id"]] = {"id": int(rid), "group": g, "paths": [],
                                      "name": "%s (%d discs)" % (g.get("title") or g["base"],
                                                                 len(g.get("rom_ids") or [])),
                                      "system": rec.get("system"), "when": rec.get("when", "")}
                out.append(it)
            it["paths"] += [p for p in paths if p not in it["paths"]]
            continue
        out.append({"id": int(rid), "name": rec.get("name") or os.path.basename(paths[0]),
                    "system": rec.get("system"), "when": rec.get("when", ""), "paths": paths})
    for it in out:
        it["size"] = sum(rommlib.path_size(p) for p in it.pop("paths"))
    return sorted(out, key=lambda i: -i["size"])


def storage_by_system(lib):
    """Space per system: RomM-o-Cera's games, other games, and media."""
    ours = {os.path.normpath(p) for rec in lib.snapshot().values() for p in rec.get("paths", [])}
    ours |= rommlib.extras_files()               # (a Switch add-on keeps updates and DLC under roms/)
    out = []
    for system in sorted(os.listdir(rommlib.ROMS_ROOT)):
        sysdir = os.path.join(rommlib.ROMS_ROOT, system)
        if not os.path.isdir(sysdir) or os.path.islink(sysdir):
            continue
        # a hidden folder (a copy's leftover, .Trash) is no system: counted, but not listed as one (#13)
        row = {"system": system, "ours": 0, "other": 0, "media": 0, "hidden": system.startswith(".")}
        for dp, dns, fns in os.walk(sysdir):
            rel = os.path.relpath(dp, sysdir)
            media = rel != "." and rel.split(os.sep)[0] in rommlib.MEDIA_DIRS
            top = None if rel == "." else os.path.normpath(os.path.join(sysdir, rel.split(os.sep)[0]))
            for fn in fns:
                p = os.path.join(dp, fn)
                try:
                    n = os.lstat(p).st_size
                except OSError:
                    continue
                if media:
                    row["media"] += n
                elif os.path.normpath(p) in ours or (top and top in ours):
                    row["ours"] += n
                elif fn.lower().endswith((".xml", ".txt")) or ".bak" in fn.lower():
                    row["media"] += n
                else:
                    row["other"] += n
        row["total"] = row["ours"] + row["other"] + row["media"]
        if row["total"]:
            out.append(row)
    return sorted(out, key=lambda r: -r["total"])


def disk_space(cfg):
    """(total, free, keep-free reserve) of the roms drive; zeros if unknown."""
    try:
        st = os.statvfs(rommlib.ROMS_ROOT)
        total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    except OSError:
        total = free = 0
    return total, free, rommlib.keep_free_bytes(cfg)


def pending_roms(app):
    """Downloads still queued or paused: their partial files aren't leftovers."""
    d = app.downloader
    pend = [(j.rom, j.system) for j in list(d.jobs) if j.active or j.state == rommlib.Job.PAUSED]
    return pend + [(it["rom"], it["system"]) for it in rommlib.Downloader.saved_queue()
                   if it.get("rom") and it.get("system")]


UPDATE_WAITS = (rommlib.Job.DOWNLOADING, rommlib.Job.VERIFYING, rommlib.Job.EXTRACTING)


def conversion_rows():
    """Conversions: the one running, the queue, then recent results (newest
    first), from what the worker (rb_chd.py) publishes: rommlib.conversions_state()."""
    state = rommlib.conversions_state()
    cur = state["current"]
    rows = []
    for n, t in state["queue"]:
        if t is None:
            continue
        srcs = t.get("sources") or []
        size = 0
        for x in srcs:                               # a cue/gdi: the sheet and every track it names
            parts = [x] + (rommlib.sheet_sources(x) if x.lower().endswith((".cue", ".gdi")) else [])
            for f in parts:
                try:
                    size += os.path.getsize(f)
                except OSError:
                    pass
        rows.append({"kind": "running" if n == cur.get("task") else "queued", "name": n, "task": t,
                     "tool": rommlib.waits_for_tool(t),          # "wiiu-tools": waiting for it, not failed
                     "title": os.path.splitext(os.path.basename(srcs[0]))[0] if srcs else n,
                     "discs": len(srcs), "size": size, "cur": cur if n == cur.get("task") else None})
    rows.sort(key=lambda r: r["kind"] != "running")
    # a "waiting" result is where its task stood then: shown on its queued row while it's
    # still queued, and gone from the results once the task has a later one (done, failed)
    latest, listed = {}, {r["name"]: r for r in rows}
    for d in state["results"]:
        latest[d.get("task")] = d
    for d in reversed(state["results"]):
        if d.get("result") == "waiting":
            r = listed.get(d.get("task"))
            if r is not None or latest.get(d.get("task")) is not d:
                if r is not None and r["kind"] == "queued" and latest.get(d.get("task")) is d \
                        and "for space" in (d.get("message") or ""):
                    r["wait"], r["message"] = "space", d.get("message") or ""   # rb_chd.wait_for_room
                continue
        srcs = d.get("sources") or [""]
        rows.append({"kind": d.get("result"), "name": d.get("task"), "task": d.get("retry"),
                     "title": os.path.splitext(os.path.basename(srcs[0]))[0], "discs": len(srcs),
                     "message": d.get("message") or "", "time": d.get("time", 0), "mode": d.get("mode"),
                     "sizes": rommlib.result_sizes(d)})
    return rows


_ROOM = re.compile(r"needs ~([^,]+), ([^,]+) free, keeping ([^)]+) free")


def room_note(r):
    """A conversion waiting for space, in a sentence: what it needs, from the worker's note."""
    m = _ROOM.search(r.get("message") or "")
    need = ("It needs about %s beside the original until the copy checks out (%s free, keeping %s free). "
            % m.groups()) if m else "The copy sits beside the original until it checks out. "
    return "Waiting for space. " + need + "It starts by itself as soon as there's room."


def conversion_left(r):
    """Seconds the running row's conversion still needs, from its progress so far; None until
    there's enough of it to tell (or while it's paused)."""
    cu = r.get("cur") or {}
    pct = cu.get("pct")
    if not pct or pct <= 2 or cu.get("paused"):
        return None
    el = time.time() - (cu.get("since") or time.time())
    return el * (100 - pct) / pct


def time_left(secs, about=True):
    """A duration as said on screen: "40 s", "about 7 min", "about 1 h 20 min" ("7 min" without
    about, where the line already says it's a guess and the word coming and going would move it)."""
    secs = max(0, int(round(secs)))
    if secs < 60:
        return "%d s" % max(1, secs)
    mins = max(1, round(secs / 60))
    said = "%d min" % mins if mins < 60 else "%d h %d min" % divmod(mins, 60)
    return "about " + said if about else said


def conversion_status(r):
    """'Converting 42% · about 2 min left' for the running row."""
    cu = r.get("cur") or {}
    pct = cu.get("pct")
    st = cu.get("step") or "Starting"
    if pct:
        st += " %d%%" % pct
        left = conversion_left(r)
        if left is not None:
            st += " · %s left" % time_left(left)         # counted as the time on Activity's card is
    return st, (pct or 0) / 100.0


def space_parts(rows, total, free):
    """The space bar's used parts, summed over systems; the rest of the used
    space is Batocera itself, saves and BIOS."""
    parts = [(key, col, lab, sum(r[key] for r in rows or [])) for key, col, lab in theme.SPACE_PARTS]
    rest = max(0, total - free - sum(p[3] for p in parts))
    return parts + [("system", theme.SYSTEM_COL, "Batocera and saves", rest)]


def space_bar(surf, fonts, rect, parts, total, free, keep, cols=2, legend=True):
    """The whole drive as one bar: each used part in its colour, the free
    space as an empty track whose last stretch, the keep-free reserve
    downloads never use, is striped. Then the legend (unless legend is False); returns its bottom."""
    x, y, w, h = rect
    if total <= 0:
        return y
    meter(surf, rect, [(n / total, col) for key, col, lab, n in parts], track=theme.BG2, least=3,
          reserve=min(keep, total) / total)
    if not legend:
        return y + h
    usable = max(0, free - keep)
    items = [(lab, n, col) for key, col, lab, n in parts if n] + \
        [("Free for downloads", usable, None), ("Kept free", min(keep, total), "hatch")]
    if cols > 1 and any(measure(fonts.small, lab) + measure(fonts.small, human_size(n)) + 64 > w // cols
                        for lab, n, col in items):
        cols = 1                                  # labels that don't fit beside each other go under each other
    colw = w // cols
    ly = y + h + 16
    for i, (lab, n, col) in enumerate(items):
        lx, yy = x + (i % cols) * colw, ly + (i // cols) * 28
        sw = pygame.Rect(lx, yy + 3, 14, 14)
        if col == "hatch":
            rrect(surf, theme.BG2, sw, 4)
            hatch(surf, sw, theme.DIM, 5)
        elif col is None:
            rrect(surf, theme.BG2, sw, 4)
            rrect(surf, theme.LINE, sw, 4, 1)
        else:
            rrect(surf, col, sw, 4)
        size = human_size(n)
        text(surf, fonts.small, size, (lx + colw - 28, yy), theme.TEXT, "topright")
        text(surf, fonts.small, lab, (lx + 24, yy), theme.DIM, maxw=colw - 64 - measure(fonts.small, size))
    return ly + ((len(items) + cols - 1) // cols) * 28


def bios_rows(app):
    """BIOS status: systems with games here first (needing attention first),
    then the others RomM has BIOS files for."""
    by_sys = {}
    for p in app.platforms:
        by_sys.setdefault(p["_system"], []).append(p["id"])
    with_games = set()
    try:
        for d in os.listdir(rommlib.ROMS_ROOT):
            full = os.path.join(rommlib.ROMS_ROOT, d)
            if os.path.isdir(full) and any(not n.startswith(".") and n not in
                                           ("gamelist.xml", "_info.txt") + rommlib.GAMELIST_MEDIA_DIRS
                                           for n in os.listdir(full)):
                with_games.add(d)
    except OSError:
        pass
    rows = rommlib.bios_status(app.api if app.platforms else None, by_sys, with_games)
    ps4 = ps4_row(app, by_sys.get("ps4", []), "ps4" in with_games)
    if ps4:
        rows.append(ps4)
    for r in rows:
        r["here"] = r["system"] in with_games
    return sorted(rows, key=lambda r: (not r["here"], 0 if r["offers"] else 1 if r["missing"] else 2,
                                       r["name"].lower()))


def ps4_row(app, pids, games):
    """The BIOS row for PS4 system modules (shadPS4's, not in Batocera's BIOS list): "ps4" holds
    rommlib.ps4_modules_state. None without shadPS4, or with no PS4 games and nothing in RomM."""
    if rommlib.ps4_modules_dir() is None:
        return None
    try:
        zips = rommlib.ps4_module_zips(app.api, pids) if pids and app.api else []
    except rommlib.RommError:
        zips = []
    st = rommlib.ps4_modules_state(zips)
    if not games and not zips:
        return None
    what = {"file": "system modules"}
    return {"system": "ps4", "name": rommlib.system_name("ps4"), "required": ["system modules"], "fetched": {},
            "missing": [what] if st["state"] == "none" else [], "offers": [(what, st["offer"])] if st["offer"] else [],
            "ps4": st}


def ps4_pill(st):
    if st["state"] == "none":
        if st["offer"]:
            return "In your RomM", theme.ACCENT_HI, "System modules: %s" % st["offer"][0]["file_name"]
        return "None here, not in RomM", theme.AMBER, "System modules, which some games need"
    n = plural(st["count"], "system module")
    if st["state"] == "yours":
        return "Here", theme.GREEN, "%s, put there another way" % n
    if st["state"] == "other":
        return "RomM has another", theme.ACCENT_HI, "%s from %s" % (n, st["zip"])
    return "Installed", theme.GREEN, "%s from %s" % (n, st["zip"])


def bios_pill(it):
    """(pill text, colour, detail line) for one system's BIOS row."""
    if it.get("ps4"):
        return ps4_pill(it["ps4"])
    nmiss, noff = len(it["missing"]), len(it["offers"])
    if not nmiss:
        sub = "%d file%s" % (len(it["required"]), "" if len(it["required"]) == 1 else "s")
        if it["fetched"]:
            f, rec = sorted(it["fetched"].items(), key=lambda kv: kv[1].get("when", ""))[-1]
            sub += " · %d fetched by RomM-o-Cera, last %s" % (len(it["fetched"]), day(rec.get("when", "")))
        return "Complete", theme.GREEN, sub
    if noff:
        return ("RomM has %d of %d missing" % (noff, nmiss), theme.ACCENT_HI,
                ", ".join(os.path.basename(m["file"]) for m, _ in it["offers"][:4]))
    return ("%d missing, not in RomM" % nmiss, theme.AMBER,
            ", ".join(os.path.basename(m["file"]) for m in it["missing"][:4]))


def plural(n, word, many=None):
    return "{:,} %s".format(n) % (word if n == 1 else (many or word + "s"))


# ---- a batch running in the background (deleting many games), shown in the top bar and Activity (#10)

def work_begin(app, verb, total, what="game"):
    """Start a batch ("Deleting", 40 games): False, said in a popup, while another one runs (one
    at a time: the top bar and Activity show one)."""
    w = getattr(app, "work", None)
    if w:
        said = work_label(w)
        app.toast("Still %s: wait for it to finish" % (said[:1].lower() + said[1:]), theme.AMBER)
        return False
    app.work = {"verb": verb, "n": 0, "total": total, "what": what}
    return True


def work_step(app, n):
    """The batch is on its nth: False once it's been asked to stop (the app is closing), so it
    stops between two, never halfway through one (#13)."""
    w = getattr(app, "work", None)
    if w:
        if w.get("stop"):
            return False
        w["n"] = n
    return True


def work_note(w):
    """What closing the app does to a batch, said before it closes (#13)."""
    label = work_label(w)
    return "Still %s: it stops after the %s it's on, and the rest stay as they are." % (
        label[:1].lower() + label[1:], w["what"])


def work_end(app):
    """The batch is over, however it ended (call it in a finally)."""
    app.work = None


def work_label(w):
    """'Deleting 12 of 40 games'."""
    n, total = w["n"], w["total"]
    return "{} {:,} of {:,} {}".format(w["verb"], n, total, w["what"] if total == 1 else w["what"] + "s")


# a finished conversion's state, as every screen says it
RESULT_LABELS = {"ok": "Done", "failed": "Failed", "skipped": "Skipped", "waiting": "Waiting", "stopped": "Stopped"}


_TAG = re.compile(r"^(?:SKIP|FAIL|STOPPED|WAIT)\s+(?:(?:%s)\s+)?" % "|".join(
    re.escape(m) for m in sorted(rommlib.CONVERT_LABELS, key=len, reverse=True)))


def reason(msg):
    """A conversion's note as people read it: the worker's own tag ("SKIP z3ds ", "FAIL ")
    and the "file.ext: " in front of the reason left out, the rest whole, a capital first."""
    msg = _TAG.sub("", (msg or "").strip())
    head, sep, rest = msg.partition(": ")
    if sep and re.search(r"\.\w{1,5}$", head):
        msg = rest
    return msg[:1].upper() + msg[1:]


def short_reason(msg):
    """A failure's reason for one narrow line: reason() without a trailing "(…)" aside, which
    the Conversions screen's panel still shows whole."""
    msg = _TAG.sub("", (msg or "").strip())
    head, sep, rest = msg.partition(": ")
    if sep and re.search(r"\.\w{1,5}$", head):          # "Lorem (USA).cue: …"
        msg = rest
    if msg.endswith(")") and " (" in msg:
        msg = msg[:msg.rfind(" (")]
    return msg


def result_line(r, mode):
    """A finished conversion's grey line: what it became and how much smaller, or why not
    (never the worker's own log line)."""
    if r.get("kind") == "ok":
        sizes = r.get("sizes")
        return ("to %s" % mode if mode else "Compressed") + (
            " · %s, now %s" % (human_size(sizes[0]), human_size(sizes[1])) if sizes else "")
    return short_reason(r.get("message") or "")
