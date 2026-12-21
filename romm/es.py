"""EmulationStation: its HTTP API, playlists and a game's files."""
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

from . import core as _core, discs as _discs, pkg as _pkg, i18n as _i18n


ES_API = os.environ.get("ROMM_BROWSER_ES", "http://127.0.0.1:1234")     # Batocera ES's HTTP API


# ---------------------------------------------------------------- the ES client
# Every call to ES's HTTP API goes through EsClient: one timeout rule, replies
# as EsReply (status + body, read as text or JSON), and one error, EsError,
# whatever went wrong. The names below it (es_get, es_notify...) are thin
# wrappers that older code and the workers rely on.

class EsError(_core.RommError):
    """ES couldn't be asked (not running, timed out: .status None), answered
    with an HTTP error (.status 4xx/5xx) or with JSON that isn't JSON."""

    def __init__(self, path, status=None, reason=""):
        self.path, self.status, self.reason = path, status, reason
        super().__init__(_i18n.tr("EmulationStation didn't answer (%s)") % reason if status is None or reason
                         else _i18n.tr("EmulationStation answered HTTP %(status)d to %(path)s") % {"status": status, "path": path.split("?")[0]})


class EsReply:
    """What ES answered: .status, .body (bytes), .ok (2xx), .text, .json()."""

    __slots__ = ("path", "status", "body")

    def __init__(self, path, status, body):
        self.path, self.status, self.body = path, status, body or b""

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def json(self):
        """The body as JSON (empty: None). EsError if it isn't JSON."""
        try:
            return json.loads(self.body or b"null")
        except ValueError:
            raise EsError(self.path, self.status, "not JSON") from None


class EsClient:
    """Batocera EmulationStation's HTTP API (port 1234, localhost only).
    base: ES's address (ES_API, read at each call, by default)."""

    def __init__(self, base=None, timeout=5):
        self.base, self.timeout = base, timeout

    def request(self, method, path, data=None, ctype=None, timeout=None, errors=True):
        """One call: an EsReply. str data goes as UTF-8 text/plain. Raises
        EsError when ES can't be asked, and (errors=True) on an HTTP status
        >= 400; errors=False hands those back as replies (ES uses 404 for
        "nothing changed", for instance)."""
        import urllib.error
        import urllib.request
        if isinstance(data, str):
            data, ctype = data.encode("utf-8", "replace"), ctype or "text/plain; charset=utf-8"   # (a lone surrogate: "?")
        req = urllib.request.Request((self.base or ES_API) + path, data=data, method=method,
                                     headers={"Content-Type": ctype} if ctype else {})
        try:
            try:
                with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                    reply = EsReply(path, r.status, r.read())
            except urllib.error.HTTPError as e:
                try:
                    body = e.read()
                except Exception:
                    body = b""
                finally:
                    e.close()
                reply = EsReply(path, e.code, body)
        except Exception as e:                  # refused, timed out, reset, a bad address
            raise EsError(path, None, e.__class__.__name__) from None
        if errors and reply.status >= 400:
            raise EsError(path, reply.status)
        return reply

    def get(self, path, timeout=None, errors=True):
        return self.request("GET", path, timeout=timeout, errors=errors)

    def post(self, path, data, ctype=None, timeout=None, errors=True):
        return self.request("POST", path, data, ctype, timeout, errors)

    def json(self, path, timeout=None):
        """GET a JSON reply, parsed (empty: None). Raises EsError."""
        return self.get(path, timeout).json()

    def text(self, path, timeout=None):
        """GET a reply as text. Raises EsError."""
        return self.get(path, timeout).text


def es_get(path, timeout=5, base=None):
    """GET from ES's API: (status, body bytes). Raises EsError when ES can't be
    asked or answers with an HTTP error."""
    r = EsClient(base).get(path, timeout)
    return r.status, r.body


def es_running_game(app_busy=False, get=None):
    """Path of the game ES is running ('' when idle); None when ES can't be
    asked. This app itself counts as idle unless app_busy (rb_finalize must
    not reload ES under it). get: the (status, body) fetcher, es_get by default."""
    try:
        status, body = (get or es_get)("/runningGame")
    except Exception:
        return None
    if status != 200 or not body.strip():
        return ""
    try:
        path = json.loads(body).get("path") or ""
    except (ValueError, AttributeError):
        return ""                     # not a JSON object: as if nothing runs
    if not isinstance(path, str):
        return ""
    return "" if path.endswith("rommbrowser.pygame") and not app_busy else path


def es_is_idle(get=None):
    """ES's own word on background work (GET /isIdle, Batocera 36+): False
    while a game runs (this app included) or ES scrapes, installs content,
    computes RetroAchievements hashes or updates Batocera; None when ES can't
    say (an older ES answers 404; not running). get: as in es_running_game."""
    try:
        status, body = (get or es_get)("/isIdle")
        v = json.loads(body)
    except Exception:
        return None
    return v[0] if isinstance(v, list) and len(v) == 1 and isinstance(v[0], bool) else None


def es_busy(app_busy=False, get=None):
    """Why background work (conversions, handing games to ES) should wait:
    "" it may run, "game" a game runs (this app only with app_busy) or ES
    can't be asked, "es" ES is busy itself (scraping, hashing...: /isIdle).
    The running game first; /isIdle after it, so a game that just quit can't
    leave a stale False, and only when nothing runs: while this app runs
    /isIdle says False whatever ES does, so then the app alone counts (busy
    with app_busy, idle without). Without /isIdle (older ES) the running
    game alone decides."""
    path = es_running_game(app_busy=True, get=get)
    if path is None:
        return "game"
    if path:
        return "game" if app_busy or not path.endswith("rommbrowser.pygame") else ""
    return "es" if es_is_idle(get) is False else ""


def _es_json(path, timeout=10):
    return EsClient().json(path, timeout)


def es_game_list(systems=None):
    """Every game EmulationStation lists (not hidden ones: discs behind a
    playlist), as dicts with system, path, name, playcount, lastplayed
    ("YYYYmmddTHHMMSS" or "" if never). Raises RommError if ES can't be asked."""
    try:
        if systems is None:
            systems = [x["name"] for x in _es_json("/systems") or []
                       if x.get("gamesystem") == "true" and x.get("collection") != "true"
                       and int(x.get("totalGames") or 0) > 0]
        out, missed = [], 0
        for sysname in systems:
            try:
                games = _es_json("/systems/%s/games" % urllib.parse.quote(sysname)) or []
            except Exception:
                missed += 1
                continue
            for g in games:
                if g.get("hidden") == "true" or not g.get("path", "").startswith(_core.ROMS_ROOT + "/"):
                    continue
                out.append(dict(_played(g), system=sysname, path=g["path"], name=g.get("name") or
                                os.path.splitext(os.path.basename(g["path"]))[0]))
        if systems and missed == len(systems):
            _es_json("/systems")      # none answered: ES itself down raises (not "no games here")
        return out
    except _core.RommError:
        raise
    except Exception as e:
        raise _core.RommError(_i18n.tr("EmulationStation didn't answer (%s)") % e.__class__.__name__)


def _num(v):
    try:
        return max(0, int(float(v or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _played(g):
    """ES's play record of one game: {"playcount", "lastplayed" ("YYYYmmddTHHMMSS"
    or ""), "gametime" (seconds)}."""
    lp = g.get("lastplayed") or ""
    lp = lp if isinstance(lp, str) else ""
    return {"playcount": _num(g.get("playcount")), "lastplayed": lp if lp[:1].isdigit() and lp != "0" else "",
            "gametime": _num(g.get("gametime"))}


def es_play_stats(system, timeout=5):
    """{path: _played record} for every game ES has for a system (hidden
    discs too), {} when ES lists none for it, None when ES can't be asked."""
    try:
        games = EsClient(timeout=timeout).json("/systems/%s/games" % urllib.parse.quote(system))
    except EsError as e:
        return {} if e.status == 404 else None
    return {os.path.normpath(g["path"]): _played(g) for g in games or []
            if isinstance(g, dict) and isinstance(g.get("path"), str)}


def lastplayed_seconds(lp):
    """Epoch seconds of ES's "YYYYmmddTHHMMSS" (local time), None for ""."""
    import time
    try:
        return int(time.mktime(time.strptime(lp, "%Y%m%dT%H%M%S")))
    except (TypeError, ValueError, OverflowError):
        return None


def m3u_entry(line):
    """A playlist line's disc path as written; '' for a blank or # comment line."""
    s = line.strip()
    return "" if s.startswith("#") else s


def m3u_line(rel):
    """A disc's path as a playlist line: a name starting with "#" would read as a comment
    (here and in the emulators), so it's written as "./#..."."""
    return "./" + rel if rel.startswith("#") else rel


def m3u_lines(path):
    """The disc paths an .m3u lists, as written (blank and # lines skipped;
    odd bytes in names survive as-is). Raises OSError."""
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        return [e for e in map(m3u_entry, f) if e]


def m3u_paths(path):
    """m3u_lines() as normalised paths, relative to the playlist's folder."""
    d = os.path.dirname(path)
    return [os.path.normpath(os.path.join(d, e)) for e in m3u_lines(path)]


def playlists_naming(system, paths):
    """The other .m3u files in roms/<system> (not among `paths`: a user's own playlist)
    that list one of `paths`: ES keeps listing them, pointing at nothing, once the game
    goes. Their file names, sorted; they're never deleted (not ours)."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    ours = {os.path.normpath(p) for p in paths}
    out = []
    for dp, dns, fns in os.walk(sysdir):
        if os.path.normpath(dp) == os.path.normpath(sysdir):
            dns[:] = [d for d in dns if d not in _core.GAMELIST_MEDIA_DIRS]
        for n in fns:
            p = os.path.normpath(os.path.join(dp, n))
            if not n.lower().endswith(".m3u") or p in ours:
                continue
            try:
                if ours & set(m3u_paths(p)):
                    out.append(n)
            except OSError:
                pass
    return sorted(out)


def game_files(path):
    """Everything that makes up the game ES lists at `path`: a playlist's
    discs, a cue/gdi's tracks, the folder of a PS4 game unpacked here (ES lists an empty file
    in it) and its add-ons — never anything outside its system folder."""
    out, seen = [], set()

    def add(p):
        p = os.path.normpath(_pkg.pkg_folder_of(p))
        if p in seen or not os.path.lexists(p):
            return
        seen.add(p)
        out.append(p)
        if p.lower().endswith(_pkg.PKG_FOLDER):
            for q in _pkg.pkg_dlc_of(p):
                add(q)
        low = p.lower()
        if low.endswith(".m3u") and os.path.isfile(p):
            for q in m3u_paths(p):
                add(q)
        elif low.endswith((".cue", ".gdi")) and os.path.isfile(p):
            for q in _discs.sheet_sources(p):
                add(q)
    add(path)
    rel = os.path.relpath(path, _core.ROMS_ROOT).split(os.sep)
    sysdir = os.path.join(_core.ROMS_ROOT, rel[0]) if len(rel) > 1 else None
    return [p for p in out if sysdir and _core._inside(p, sysdir)]


class DeleteIncomplete(_core.RommError):
    """Some of a game's files couldn't be deleted; the rest are gone. paths: what
    went, freed: bytes freed, failed: [(path, error)]. (library.UninstallIncomplete
    is one too.)"""

    def __init__(self, msg, paths, freed, failed):
        super().__init__(msg)
        self.paths, self.freed, self.failed = paths, freed, failed


def _not_all_deleted(name, failed):
    first = os.path.basename(failed[0][0])
    n = len(failed) - 1
    if name and n:
        return _i18n.trn("Couldn't delete all of %(game)s: %(file)s and %(more)d more are still there",
                         "Couldn't delete all of %(game)s: %(file)s and %(more)d more are still there", n) % {"game": name, "file": first, "more": n}
    if name:
        return _i18n.tr("Couldn't delete all of %(game)s: %(file)s is still there") % {"game": name, "file": first}
    if n:
        return _i18n.trn("Couldn't delete all of the game: %(file)s and %(more)d more are still there",
                         "Couldn't delete all of the game: %(file)s and %(more)d more are still there", n) % {"file": first, "more": n}
    return _i18n.tr("Couldn't delete all of the game: %s is still there") % first


def _went_anyway(e, name, gone, freed, failed, why):
    """The error a delete raises when its files went (some or all) but what follows
    couldn't be recorded: it says what was deleted, with paths, freed and failed set
    to that. A RommError (LibraryUnreadable) keeps its class; anything else (an
    OSError: the disk is full) becomes a DeleteIncomplete, shown as it is."""
    what = _not_all_deleted(name, failed) if failed else _i18n.tr("Deleted %(game)s — %(size)s freed") % {
        "game": name, "size": _core.human_size(freed)}
    msg = _i18n.tr("%(what)s, but %(why)s") % {"what": what, "why": why}
    if not isinstance(e, _core.RommError):
        return DeleteIncomplete(msg, list(gone), freed, list(failed))
    e.args = (msg,)
    e.paths, e.freed, e.failed = list(gone), freed, list(failed)
    return e


def _remove_keeping_folders(p, system=None):
    """delete_game without a Library to tell game files from the owner's: a file goes,
    a folder only when it's empty."""
    if os.path.islink(p) or not os.path.isdir(p):
        if os.path.lexists(p):
            os.remove(p)
    elif not os.listdir(p):
        os.rmdir(p)


def delete_game(system, path, library=None, pins=None, extras=False):
    """Delete a game ES lists (any game, not only ours): its files, then any
    game folder left empty. Saves and states live elsewhere and are kept. A file
    that won't go doesn't stop the rest (DeleteIncomplete after, saying what
    went). Returns (deleted paths, bytes freed). When installed.json can't be
    updated (or ES's removal can't be queued), the error says so, with paths and
    freed (and failed) set to what was deleted, as Library.uninstall does: the
    files are gone (_went_anyway). extras: its update and DLC go too (not when a new copy
    takes its place)."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    files = [p for p in game_files(path) if _core._inside(p, sysdir)]
    if library is not None:
        # only files the app downloaded (its records, or inside a folder it downloaded): a playlist's
        # disc, a track or a sheet of someone else's stays, whatever lists it
        # as the app wrote them (a file put there since isn't); only the records that bear on this
        # game, so a batch of thousands doesn't check every file the app wrote for each one (#13)
        ours = library.owned(near=[path] + files)
        if library.owns(path, ours):
            # the app's own game: its files that are still as it wrote them
            files = [p for p in files if any(os.path.normpath(p) == o or os.path.normpath(p).startswith(o + os.sep)
                                             for o in ours)]
        else:
            # put here another way, and picked to delete: exactly its own files (a playlist alone,
            # never the discs it lists; a sheet with its tracks), as the confirm said
            # (what it takes is these files, inside its folder, or the "._" beside one, never the app's)
            near = [path] + files + [os.path.join(os.path.dirname(f), "._" + os.path.basename(f)) for f in files]
            files = library.their_files_at([path], system, library.owned(near=near))
    if pins is not None and library is not None:
        # (picked in a confirm: only files still as they were when it opened)
        files = [p for p in files if library.still_pinned(p, pins)]
    name = os.path.splitext(os.path.basename(path))[0]
    gone, failed, freed = [], [], 0
    remove = library.remove_path if library is not None else _remove_keeping_folders
    for p in files:
        size = _core.freed_size(p)             # (a link to a file kept elsewhere frees nothing)
        try:
            remove(p, system)                 # a game's folder keeps the owner's own files (notes, a manual)
        except OSError as e:
            failed.append((p, e))
            if os.path.lexists(p):
                freed += max(0, size - _core.freed_size(p))
                continue
        gone.append(p)
        freed += max(0, size - _core.freed_size(p)) if os.path.lexists(p) else size
    if library is not None and gone:
        # the patch the app put beside it (romm/patches.py) is the game's as its update and DLC
        # are: not among what a confirm pins, the app's own while it's the file it wrote, counted
        # in what was freed. Before the folders, so a folder it was the last file of goes too
        freed += library.take_patches(gone, failed=failed)
    for p in sorted({os.path.dirname(p) for p in gone}, key=len, reverse=True):
        d = p
        try:
            while _core._inside(d, sysdir) and os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)
        except OSError:
            pass
    _core.log("DELETE %s: %s (%s)%s" % (system, gone, _core.human_size(freed), " FAILED %r" % failed if failed else ""))
    queue_err = None
    if gone:           # queued first: the files are gone even if installed.json can't be updated
        try:
            _core.append_gamelist({"system": system, "remove": gone, "keep_media": True})
        except OSError as e:
            queue_err = e
            _core.log("DELETE %s: ES's removal not queued: %r" % (system, e))
    if library is not None and gone:
        done, dropped = {os.path.normpath(p) for p in gone}, set()

        if extras and not failed and system in _pkg.PKG_SYSTEMS:
            # a PS4 game's packages that didn't go into it (an update kept packed) go too, as on its page
            for rid, rec in library.snapshot().items():
                if isinstance(rec, dict) and done & {os.path.normpath(x) for x in rec.get("paths") or []} and \
                        any(os.path.lexists(x) for x in rec["paths"]):
                    more, size = library.uninstall({"id": rid, "name": rec.get("name") or name}, system)
                    gone += more
                    freed += size

        ups = set()                          # the folders holding what went (a folder download's record)
        for q in done:
            d = os.path.dirname(q)
            while d not in ups and d != os.path.dirname(d):
                ups.add(d)
                d = os.path.dirname(d)

        def drop(inst):
            # the records of what went, or of a folder it was in (a look first: only those are
            # reached, not every record, #13); each goes once none of its paths is left
            for rid, rec in list(inst.peek()):
                paths = [os.path.normpath(x) for x in rec.get("paths", [])] if isinstance(rec, dict) else []
                if any(x in done or x in ups for x in paths) and \
                        all(x in done or not os.path.exists(x) for x in paths):
                    inst.pop(rid, None)
                    dropped.add(rid)
        try:
            library.update(drop)
        except (_core.RommError, OSError) as e:      # LibraryUnreadable, a full disk: say what went, as uninstall does
            _core.log("DELETE %s: installed.json not updated: %r" % (system, e))
            raise _went_anyway(e, name, gone, freed, failed, _i18n.tr("installed.json can't be updated now")) from None
        finally:
            library.rescan(system)
        if extras and not failed:
            freed += sum(library.remove_extras({"id": rid}) for rid in dropped)
    if queue_err is not None:
        raise _went_anyway(queue_err, name, gone, freed, failed, _i18n.tr("the game list can't be updated now")) from None
    if failed and not gone:
        raise failed[0][1]                    # nothing went: why the first one didn't
    if failed:
        raise DeleteIncomplete(_not_all_deleted(name, failed), gone, freed, failed)
    return gone, freed


def es_media_present(system, gid, tag, base=None, timeout=15):
    """Does ES have the file of one of a game's media tags? (GET .../media/<tag>, only its
    headers read.) True: ES serves it; False: no such tag, or a path to a file that is gone
    (ES answers 200 with nothing: a game deleted and downloaded again gets its old entry
    back, media paths and all); None: ES can't be asked."""
    import urllib.error
    import urllib.request
    url = "%s/systems/%s/games/%s/media/%s" % (base or ES_API, urllib.parse.quote(system), gid, tag)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return int(r.headers.get("Content-Length") or 0) > 0
    except urllib.error.HTTPError as e:
        e.close()
        return False if e.code == 404 else None
    except Exception:
        return None


def es_notify(msg):
    """Show a popup in EmulationStation (Batocera's ES API). Best effort."""
    try:
        return EsClient().post("/notify", msg).ok
    except EsError:
        return False


def es_messagebox(msg):
    """A message box in EmulationStation that stays until the player closes
    it (POST /messagebox): for problems that need them, not for news (that's
    es_notify). Best effort."""
    try:
        return EsClient().post("/messagebox", msg).ok
    except EsError:
        return False


# Starting a game once this app has quit: ES runs one thing at a time and
# its POST /launch only starts a game when nothing else runs, so a detached
# waiter (stdlib only, its own session) asks for it once ES no longer reports
# the app running and has had a moment to get back to its menus. It gives up
# when anything else starts meanwhile, or when the app hasn't quit within a
# minute. Used to reopen the app after an update, and for Play now.
#
# /launch looks the path up in ES's in-memory game lists (every game system,
# the exact absolute path) and silently does nothing for a path it doesn't
# list: its reply is 200 either way. A game downloaded this session isn't
# listed until rb_finalize hands it to ES, which it does once the app has quit
# and ES is idle, so with `system` the waiter first waits (up to `wait` s)
# for /systems/<system>/games to list the path. ES lists it as soon as
# rb_finalize has reloaded its games, while rb_finalize is still writing
# game info and media (for it and others), so the waiter then also waits,
# within the same `wait`, until rb_finalize is done: its batch (the queue
# and its .work file) is gone, or no rb_finalize holds its lock (read from
# /proc/locks, never taken: a finalize starting then would think another
# runs and skip). A listed game then starts, or ES asks the player first
# (its "missing BIOS" warning waits for an answer), so nothing is checked
# after a game's launch.
#
# The launch is never posted the moment the app is gone. ES is then taking the screen back, and on
# some boxes (Batocera 44, labwc, NVIDIA: 2026-12-16) a launch landing in that hand-back left ES
# stalled in the driver with its window dropped: a black screen until ES was restarted. So ES
# must first have been idle for a few seconds, answering each time. It eases that race; it can't
# fix ES or the driver. Without `system` (the app reopening itself after an update) the waiter
# also checks that something did start, and says so in ES when nothing did.
#
# The net under that hand-back. When ES does lose that race, the compositor drops its window and
# says so in its log: "error in client communication (pid N)", N being ES. ES itself stays alive
# and its HTTP port goes on answering, with nothing on screen. So for NET seconds from the moment
# the app is gone the waiter also reads what the compositor's log (COMPOSITOR_LOG) gained since
# the app started the waiter, and on that very line for the running emulationstation's pid, with no game
# running, it restarts ES (batocera-es-swissknife --restart, when the box has it), waits until ES
# answers again, lets it settle and goes on with its launch (again, when it had been posted). ES
# scraping, installing content or updating Batocera is waited for first: that runs in the process
# the restart kills (the app's own downloads don't: rb_dl.py is a session of its own). It
# says what it did in the app's log. Never on a guess: no such log (X11, Batocera 43.1), another
# pid, a line from before, a game running or an ES that doesn't answer all leave everything alone.
# With no path (watch_es_when_closed: a plain Exit) the waiter is only that net.
_LAUNCHER = r"""
import json, os, re, shutil, subprocess, sys, time, urllib.parse, urllib.request
es, path, system, name, wait = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], float(sys.argv[5])
lock, queue = (sys.argv[6], sys.argv[7]) if len(sys.argv) > 7 else ("", "")
applog, complog, mark = (sys.argv[8], sys.argv[9], int(sys.argv[10])) if len(sys.argv) > 10 else ("", "", -1)
pace = float(os.environ.get("ROMM_BROWSER_LAUNCH_PACE") or 1)   # tests: the same waits, shorter
SETTLE = 4
SETTLE_BY = 90                        # s ES has for that, counted anew once it has been restarted
BUSY = 1800                           # s a restart waits for ES's own work (a scrape, a Batocera update) to end
NET = 30                              # s after the app is gone in which a dropped ES window is acted on
DROPPED = re.compile(rb"error in client communication \(pid (\d+)\)")
def logged():
    try:
        return os.path.getsize(complog) if complog else -1
    except OSError:
        return -1
# mark: the log's size as the app still ran, from the app itself (this script starts beside the app's
# closing, and a line written before it got here counts): only what comes after it does (-1: no log, no net)
gone = None                           # when the app was seen gone
def note(msg):
    try:
        fd = os.open(applog, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n").encode("utf-8", "backslashreplace"))
        finally:
            os.close(fd)
    except OSError:
        pass
def es_pids():
    found = set()
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open("/proc/" + d + "/cmdline", "rb") as f:
                    if os.path.basename(f.read().split(b"\0")[0]) == b"emulationstation":
                        found.add(int(d))
            except OSError:
                pass
    return found
def dropped():
    global mark
    size = logged()
    if size < mark:                   # the log was started over: only what comes after this look
        mark = size
    if mark < 0 or size == mark:
        return 0
    try:
        with open(complog, "rb") as f:
            f.seek(mark)
            new = f.read(size - mark)
    except OSError:
        return 0
    new = new[:new.rfind(b"\n") + 1]  # whole lines; the rest next time
    mark += len(new)
    pids = set(int(n) for n in DROPPED.findall(new))
    return next(iter(pids & es_pids()), 0) if pids else 0
def net():
    global mark
    if mark < 0 or gone is None or time.time() - gone > NET * pace:
        return False
    pid = dropped()
    if not pid:
        return False
    mark = -1                         # once
    said = "EmulationStation's window was dropped when the app closed (the compositor's log: error in client communication, pid %d)" % pid
    if running() != "":
        note("ES NET %s; a game is running or EmulationStation doesn't answer: left alone" % said)
        return False
    tool = shutil.which("batocera-es-swissknife")
    if not tool:
        note("ES NET %s; no batocera-es-swissknife here: left alone" % said)
        return False
    end, told = time.time() + BUSY * pace, False
    while busy():                     # the restart would cut that work off
        if not told:
            note("ES NET %s; it's scraping, installing or updating: restarted once that ends" % said)
            told = True
        if time.time() >= end:
            note("ES NET EmulationStation is still busy: left alone")
            return False
        time.sleep(1 * pace)
        if running() != "":
            note("ES NET a game is running or EmulationStation doesn't answer: left alone")
            return False
    note("ES NET %s: restarting EmulationStation" % said)
    try:
        subprocess.run([tool, "--restart"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60)
    except Exception as e:
        note("ES NET the restart failed: %r" % e)
        return False
    end = time.time() + 120 * pace
    while time.time() < end:
        time.sleep(1 * pace)
        if pid not in es_pids() and running() is not None:
            note("ES NET EmulationStation is back and answering")
            return True
    note("ES NET EmulationStation didn't answer again within 2 minutes")
    sys.exit()
def nap(s):
    time.sleep(s * pace)
    if net():
        settle()
def busy():                           # ES's word on its own work (/isIdle; an older ES can't say)
    try:
        return json.loads(get("/isIdle", 3)) == [False]
    except Exception:
        return False
def settle():                         # ES back in its menus, and settled there: idle on SETTLE looks
    end = time.time() + SETTLE_BY     # a second apart, each answered at once
    calm = 0
    while calm < SETTLE:
        if time.time() >= end:
            sys.exit()
        time.sleep(1 * pace)
        if net():                     # restarted, which can take longer than that: from the start again
            end, calm = time.time() + SETTLE_BY, 0
            continue
        t = time.time()
        calm = calm + 1 if running() == "" and time.time() - t < 1 else 0
def get(p, timeout=10):
    with urllib.request.urlopen(es + p, timeout=timeout) as r:
        return r.read()
def post(p, body):
    urllib.request.urlopen(urllib.request.Request(es + p, data=body.encode("utf-8"), method="POST"), timeout=5)
def running():
    try:
        return json.loads(get("/runningGame", 3) or b"{}").get("path") or ""
    except ValueError:
        return ""
    except Exception:
        return None
def listed():
    try:
        return any(g.get("path") == path for g in json.loads(get("/systems/" + urllib.parse.quote(system) + "/games", 30)))
    except Exception:
        return False
def say(msg):
    try:
        post("/notify", msg)
    except Exception:
        pass
def pending():
    try:
        if os.path.getsize(queue) > 0:
            return True
    except OSError:
        pass
    return os.path.exists(queue + ".work")
def locked():
    try:
        st = os.stat(lock)
    except OSError:
        return False
    key = "%02x:%02x:%d" % (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino)
    try:
        with open("/proc/locks") as f:
            return any(key in line.split() for line in f if "FLOCK" in line)
    except OSError:
        return True                   # can't tell: the batch files say
def finalizing():
    return bool(queue) and pending() and locked()
end = time.time() + 90
while running() != "":
    if time.time() >= end:
        sys.exit()
    time.sleep(0.3 * pace)
gone = time.time()
if not path:                          # a plain Exit: only the net
    while mark >= 0 and time.time() - gone <= NET * pace:
        nap(1)
    sys.exit()
settle()
if system:
    end = time.time() + wait
    while not listed():
        if running():                 # the player started something else
            sys.exit()
        if time.time() >= end:
            say("%s isn't in EmulationStation's list yet: start it from %s once it shows." % (name, system))
            sys.exit()
        nap(2)
    while finalizing():               # rb_finalize still writing game info: never under a running game
        if running():
            sys.exit()
        if time.time() >= end:
            say("%s is ready: start it from %s." % (name, system))
            sys.exit()
        nap(1)
    if running():
        sys.exit()
post("/launch", path)
# the app itself (after an update): ES answers 200 to a launch it then drops, so look whether it started.
# Either way the net stays under the launch: a window dropped now means ES never made it
end = 0 if system else time.time() + 20 * pace
while time.time() < end or (mark >= 0 and time.time() - gone <= NET * pace):
    if running():                     # it started (or the player started something)
        sys.exit()
    time.sleep(1 * pace)
    if net():
        settle()
        if running():
            sys.exit()
        post("/launch", path)
        end = 0 if system else time.time() + 20 * pace
if not system and not running():
    say("RomM-o-Cera didn't start again by itself: open it from Pygame.")
"""


def finalize_lock_path():
    """rb_finalize's lock (rb_finalize.lock_path(); the same file)."""
    return os.path.join(_core.DATA_DIR, "finalize.lock")


COMPOSITOR_LOG = os.environ.get("ROMM_BROWSER_COMPOSITOR_LOG", "/var/log/labwc.log")   # labwc's (Batocera 44 on Wayland)


def _compositor_log_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def launch_when_closed(path, system=None, name=None, wait=600, python=None):
    """Start the waiter that has ES launch `path` once this app has quit.
    system: the game's system, when ES may not list it yet (Play now: the
    waiter waits for the list, then for rb_finalize to finish); name: the
    game's name for the popup if ES never lists it. True when the waiter is
    running. It is also the net under the hand-back to ES (see _LAUNCHER)."""
    import subprocess
    import sys
    try:
        name = (name or "").encode("utf-8", "replace").decode("utf-8").replace("\0", "")   # a name from RomM: any text
        subprocess.Popen([python or sys.executable, "-c", _LAUNCHER, ES_API, path, system or "", name,
                          str(wait), finalize_lock_path(), _core.GAMELIST_QUEUE, _core.LOG_PATH, COMPOSITOR_LOG,
                          str(_compositor_log_size(COMPOSITOR_LOG))],
                         start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, ValueError):
        return False


def watch_es_when_closed(python=None):
    """A plain exit: the waiter as the net alone (see _LAUNCHER), for the half minute after the
    app has quit. Nothing is started on a box whose compositor keeps no such log. True when it runs."""
    if not os.path.exists(COMPOSITOR_LOG):
        return False
    return launch_when_closed("", python=python)


_XML_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml_text(v):
    """Text XML 1.0 can carry: the characters it forbids (C0 controls but tab, newline and
    return; surrogates; U+FFFE/U+FFFF) dropped, which ES would reject the whole body for."""
    return _XML_BAD.sub("", str(v))


def gamelist_xml(system, games):
    """A partial gamelist.xml (bytes) for games of a system: {absolute path:
    {tag: text}}; paths are written relative to the system folder."""
    sysdir = os.path.join(_core.ROMS_ROOT, system)
    root = ET.Element("gameList")
    for path, fields in games.items():
        rel = os.path.relpath(path, sysdir)
        if _XML_BAD.search(rel):
            _core.log("ADDGAMES %s: skipped %r (name can't be written as XML)" % (system, path))
            continue
        g = ET.SubElement(root, "game")
        ET.SubElement(g, "path").text = "./" + rel
        for k, v in (fields or {}).items():
            ET.SubElement(g, k).text = _xml_text(v)
    return ET.tostring(root, encoding="utf-8")


def es_add_games(system, games, timeout=30):
    """List new games in ES without reloading every system: POST
    /addgames/<system> with a partial gamelist.xml (gamelist_xml). ES adds
    files on disk with an extension the system takes, and merges the given
    tags. The status: 200 added; 201 added to a system ES hadn't loaded (ES
    then reloads everything by itself); 204 nothing taken (unknown files, or
    Batocera 43.1, whose ES rejects every body); 404 no such system; None
    when ES can't be asked."""
    try:
        return EsClient().post("/addgames/" + urllib.parse.quote(system), gamelist_xml(system, games),
                               "application/xml", timeout, errors=False).status
    except EsError:
        return None


# ---------------------------------------------------------------- ES systems

def _es_system_elements():
    """(system dir name, <system> element) for every system, the user's es_systems_*.cfg last."""
    paths = [os.environ.get("ROMM_BROWSER_ES_SYSTEMS",
                            "/usr/share/emulationstation/es_systems.cfg")]
    cfgdir = "/userdata/system/configs/emulationstation"
    if os.path.isdir(cfgdir):
        paths += sorted(os.path.join(cfgdir, p) for p in os.listdir(cfgdir)
                        if p.startswith("es_systems_") and p.endswith(".cfg"))
    for p in paths:
        try:
            root = ET.parse(p).getroot()
        except (OSError, ET.ParseError):
            continue
        for s in root.findall("system"):
            path = (s.findtext("path") or "").rstrip("/")
            if path:
                yield os.path.basename(path), s


def load_es_systems():
    """{system_dir_name: set(extensions)} from Batocera's es_systems.cfg: what ES lists."""
    return {name: set((s.findtext("extension") or "").lower().split()) for name, s in _es_system_elements()}


# what a system is called when ES's own es_systems.cfg can't say (no Batocera, or not listed)
SYSTEM_NAMES = {"psx": "PlayStation", "ps2": "PlayStation 2", "ps3": "PlayStation 3", "psp": "PSP",
                "psvita": "PS Vita", "gamecube": "GameCube", "wii": "Wii", "wiiu": "Wii U", "n64": "Nintendo 64",
                "nds": "Nintendo DS", "3ds": "Nintendo 3DS", "switch": "Switch", "gb": "Game Boy",
                "gbc": "Game Boy Color", "gba": "Game Boy Advance", "nes": "NES", "snes": "Super Nintendo",
                "megadrive": "Mega Drive", "mastersystem": "Master System", "megacd": "Mega-CD",
                "saturn": "Saturn", "dreamcast": "Dreamcast", "xbox": "Xbox", "xbox360": "Xbox 360",
                "pcengine": "PC Engine", "pcenginecd": "PC Engine CD", "neogeocd": "Neo Geo CD",
                "triforce": "Triforce", "zxspectrum": "ZX Spectrum", "pcfx": "PC-FX", "fbneo": "FinalBurn Neo",
                "mame": "MAME"}
_FULLNAMES = {}        # es_systems.cfg in use -> {system: its full name}, read once


def system_name(system):
    """A system's name for people ("PlayStation 2", not "ps2"): ES's own full name for it,
    else SYSTEM_NAMES, else the folder name."""
    src = os.environ.get("ROMM_BROWSER_ES_SYSTEMS", "")
    if src not in _FULLNAMES:
        _FULLNAMES[src] = {name: (s.findtext("fullname") or "").strip() for name, s in _es_system_elements()}
    return _FULLNAMES[src].get(system) or SYSTEM_NAMES.get(system) or system


def batocera_conf():
    """batocera.conf as {key: value} (comments and blank lines skipped); {} when unreadable."""
    out = {}
    try:
        with open(os.path.join(_core.USERDATA, "system", "batocera.conf"), encoding="utf-8",
                  errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def load_es_unopenable(conf=None):
    """{system_dir_name: set(extensions)} ES lists but the system's emulator and core can't open:
    the chosen core's incompatible_extensions (N64's default mupen64plus can't open .zip). The
    choice is batocera.conf's <system>.emulator / <system>.core, else the core es_systems marks
    default. Systems with nothing left out aren't in it."""
    conf = batocera_conf() if conf is None else conf
    out = {}
    for name, s in _es_system_elements():
        cores = [(e.get("name"), c) for e in s.iter("emulator") for c in e.iter("core")]
        want_emu, want_core = conf.get(name + ".emulator"), conf.get(name + ".core")
        pick = None
        if want_emu or want_core:
            pick = next((ec for ec in cores if (not want_emu or ec[0] == want_emu) and
                         (not want_core or (ec[1].text or "").strip() == want_core)), None)
            if pick is None and want_emu:
                pick = next((ec for ec in cores if ec[0] == want_emu and ec[1].get("default") == "true"),
                            next((ec for ec in cores if ec[0] == want_emu), None))
        if pick is None:
            pick = next((ec for ec in cores if ec[1].get("default") == "true"), cores[0] if cores else None)
        bad = set((pick[1].get("incompatible_extensions") or "").lower().split()) if pick is not None else set()
        if bad:
            out[name] = bad
        else:
            out.pop(name, None)
    return out


def es_hashes(system):
    """{path: RetroAchievements hash} EmulationStation computed for a system's
    games (hidden ones too). Empty if ES can't be asked."""
    try:
        games = _es_json("/systems/%s/games" % urllib.parse.quote(system)) or []
    except Exception:
        return {}
    return {g["path"]: g["cheevosHash"] for g in games if g.get("path") and g.get("cheevosHash")}


def es_counts():
    """{system: games EmulationStation lists}; empty if ES can't be asked."""
    try:
        return {x["name"]: int(x.get("totalGames") or 0) for x in _es_json("/systems", timeout=3) or []
                if x.get("name") and x.get("collection") != "true"}
    except Exception:
        return {}
