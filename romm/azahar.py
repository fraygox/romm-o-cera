"""3DS: a game kept as a .cia, installed by Azahar itself so EmulationStation can start it.

A .cia is an installer. Azahar (Batocera 44's 3DS emulator) installs a decrypted one from its
command line with no window ("azahar -i file.cia", QT_QPA_PLATFORM=offscreen), into its SD card:
saves/3ds/azahar-emu/sdmc/Nintendo 3DS/<32 zeros>/<32 zeros>/title/<id high>/<id low>/content
(a .tmd and one .app per content), with a ticket in nand/dbs/ticket.db. It writes over a title
that's there without asking, so the app looks first: a title whose content isn't all the app's own
(azahar.json: each file it installed, as it was then) is never installed over.

ES lists .app for 3DS and Batocera hands the path to Azahar as it is, so the game gets a second
name for the title's main content beside its .cia, "Game.app" (a hard link: the same file, no
second copy, and inside roms/3ds like any game file): that is what ES starts. It needs roms and
saves on one drive that can hold hard links (ext4, btrfs; not exFAT); elsewhere nothing is
installed. Deleting the game takes the link with it (the library's own file) and exactly the
files this install made (azahar_remove); the title's saves (its data folder, beside content) are
never touched."""
import json
import os
import re
import shutil
import subprocess
import threading
import time

from . import core as _core, es as _es, pkg as _pkg

AZAHAR_APP_EXT = ".app"                 # what ES lists and Azahar boots: an installed title's content
AZAHAR_GAME = "00040000"                # the title id's high half of a game (an update: 0004000e, DLC: 0004008c)
AZAHAR_TIMEOUT = 3600                   # seconds: an install is a copy (1.5 GB took 4 s on a test box)
_az_lock = threading.RLock()


class AzaharError(_core.RommError):
    """Azahar didn't install the .cia (its own words, or what stopped it)."""


class AzaharTheirs(AzaharError):
    """The title is in Azahar already and isn't the app's install: left as it is."""


def azahar_path():
    """Azahar's program on this box, or None."""
    return shutil.which("azahar")


def azahar_home():
    return os.path.join(_core.SAVES_ROOT, "3ds", "azahar-emu")


def azahar_titles():
    """Azahar's SD card title folder (Batocera 44: XDG_DATA_HOME is saves/3ds)."""
    return os.path.join(azahar_home(), "sdmc", "Nintendo 3DS", "0" * 32, "0" * 32, "title")


def azahar_tickets():
    return os.path.join(azahar_home(), "nand", "dbs", "ticket.db")


def cia_title(path):
    """(title id, main content id) of a .cia, as lower-case hex (16 and 8 digits), from its TMD:
    where Azahar installs it (title/<first 8>/<last 8>/content) and the .app it boots (the content
    with index 0). None when the file can't be read as a CIA."""
    def up(n):
        return (n + 63) // 64 * 64
    try:
        with open(path, "rb") as f:
            h = f.read(0x20)
            hsize, cert, tik, tmd = (int.from_bytes(h[o:o + 4], "little") for o in (0, 8, 12, 16))
            f.seek(up(hsize) + up(cert) + up(tik))
            t = f.read(min(tmd, 1 << 20))
    except OSError:
        return None
    sig = {0x10003: 0x200, 0x10004: 0x100, 0x10005: 0x3C}.get(int.from_bytes(t[:4], "big"))
    if len(h) < 0x20 or sig is None:
        return None
    hdr = 4 + sig + (-(4 + sig)) % 0x40                       # the TMD's header, after its signature
    count, chunks = int.from_bytes(t[hdr + 0x9E:hdr + 0xA0], "big"), hdr + 0xC4 + 64 * 0x24
    recs = [t[chunks + i * 0x30:chunks + i * 0x30 + 8] for i in range(count)]
    recs = [r for r in recs if len(r) == 8]
    if len(t) < hdr + 0x54 or not recs:
        return None
    main = next((r for r in recs if r[4:6] == b"\0\0"), recs[0])
    return t[hdr + 0x4C:hdr + 0x54].hex(), main[:4].hex()


def azahar_content(title):
    """The content folder of an installed title (cia_title's id)."""
    return os.path.join(azahar_titles(), title[:8], title[8:], "content")


def azahar_app(info):
    """The file Azahar boots for an installed title: info is cia_title's answer."""
    return os.path.join(azahar_content(info[0]), info[1] + AZAHAR_APP_EXT)


def _az_walk(folder):
    return {os.path.normpath(os.path.join(dp, n)) for dp, _, ns in os.walk(folder) for n in ns}


def _az_tiks(title):
    try:
        return {os.path.normpath(os.path.join(azahar_tickets(), n)) for n in os.listdir(azahar_tickets())
                if n.lower().startswith(title + ".")}
    except OSError:
        return set()


def azahar_has(title):
    """True when Azahar holds content for the title (whoever installed it)."""
    return bool(_az_walk(azahar_content(title)))


def azahar_launcher(cia):
    """The file ES starts an installed .cia by: the .cia's own name, ending .app."""
    return os.path.splitext(cia)[0] + AZAHAR_APP_EXT


def azahar_linked(link, app):
    """True when link is the installed title's .app under another name (a hard link to it)."""
    try:
        return not os.path.islink(link) and os.path.isfile(link) and os.path.samefile(link, app)
    except OSError:
        return False


def azahar_launched(paths):
    """{link: its .cia} for the installed .cia games among paths (the link beside its .cia, as
    azahar_launcher names it, to its title in Azahar): what ES lists, and the installer it shouldn't."""
    out = {}
    for p in paths:
        info = cia_title(p) if p.lower().endswith(".cia") and os.path.isfile(p) else None
        if info and azahar_linked(azahar_launcher(p), azahar_app(info)):
            out[azahar_launcher(p)] = p
    return out


def azahar_one_drive(folder):
    """True when folder is on the drive Azahar installs to (a hard link can't cross drives)."""
    d = azahar_titles()
    while not os.path.isdir(d) and d != os.path.dirname(d):
        d = os.path.dirname(d)
    try:
        return os.stat(d).st_dev == os.stat(folder).st_dev
    except OSError:
        return False


def azahar_running():
    """True while an Azahar is open on the box (a game, or its own window)."""
    try:
        pids = [n for n in os.listdir("/proc") if n.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open("/proc/%s/comm" % pid) as f:
                if f.read().strip() == "azahar":
                    return True
        except OSError:
            pass
    return False


def azahar_busy():
    """Why a .cia can't be installed right now: "game" one runs, "es" ES can't say whether one
    does, "azahar" Azahar is open; "" when it can."""
    playing = _es.es_running_game()
    if playing is None:
        return "es"
    if playing:
        return "game"
    return "azahar" if azahar_running() else ""


# ---------------------------------------------------------- what the app installed (azahar.json)

def _az_store():
    return os.path.join(_core.DATA_DIR, "azahar.json")


def _az_load():
    try:
        with open(_az_store(), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _az_sig(p):
    st = os.lstat(p)
    return [st.st_size, st.st_ino, st.st_mtime_ns]


def _az_ours(p, sig):
    """p is still the file the app's install made, and somewhere Azahar installs to."""
    try:
        return _az_sig(p) == list(sig) and (_core._inside(p, azahar_titles()) or _core._inside(p, azahar_tickets()))
    except (OSError, TypeError):
        return False


def azahar_installed(rom):
    """The files the app's install of this game made that are still as it made them."""
    rec = _az_load().get(str(rom["id"])) or {}
    return sorted(p for p, sig in (rec.get("files") or {}).items() if _az_ours(p, sig))


def _az_cut_off(rec):
    """The files that were in the title's place before an install of the app's that never ended (the
    app was killed while Azahar ran: the record still says "installing"), None when there's none.
    Everything else there is that install's: the app's own."""
    if not isinstance(rec, dict) or not isinstance(rec.get("installing"), list) \
            or not re.fullmatch(r"[0-9a-f]{16}", str(rec.get("title") or "")):
        return None
    return {p for p in rec["installing"] if isinstance(p, str)}


def azahar_theirs(rom, title):
    """True when Azahar holds content for the title that isn't the app's own install of this game
    (it's never installed over): a file of another's, or one changed since. What an install of this
    game left when it was cut off is the app's."""
    rec = _az_load().get(str(rom["id"])) or {}
    had = _az_walk(azahar_content(title))
    if rec.get("title") != title:
        return bool(had)
    kept = _az_cut_off(rec)
    if kept is not None:
        return bool(had & kept)
    mine = rec.get("files") or {}
    return any(p not in mine or not _az_ours(p, mine[p]) for p in had)


def _az_settle(got, rid):
    """Take away what an install of this game left when it was cut off (exactly the files that
    weren't there before it, then the folders it made, where empty), and its record from got.
    Returns the bytes freed, None when no install was cut off."""
    rec = got.get(rid)
    kept = _az_cut_off(rec)
    if kept is None:
        return None
    title = rec["title"]
    left = [p for p in (_az_walk(azahar_content(title)) | _az_tiks(title)) - kept
            if _core._inside(p, azahar_titles()) or _core._inside(p, azahar_tickets())]
    freed = _az_drop(left, [d for d in rec.get("dirs") or [] if isinstance(d, str) and _core._inside(d, azahar_titles())])
    got.pop(rid)
    _core.atomic_write_json(_az_store(), got)
    _core.log("AZAHAR %s: an install was cut off; what it left is gone (%d files)" % (rec.get("name"), len(left)))
    return freed


def _az_run(exe, cia):
    """(exit code, what Azahar printed last) of "azahar -i cia", with no window, on the folders
    Batocera gives Azahar."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               XDG_CONFIG_HOME=os.path.join(_core.USERDATA, "system", "configs"),
               XDG_DATA_HOME=os.path.join(_core.SAVES_ROOT, "3ds"),
               XDG_CACHE_HOME=os.path.join(_core.USERDATA, "system", "cache"))
    try:
        p = subprocess.Popen(["nice", "-n", "19", exe, "-i", cia], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                             preexec_fn=_pkg._dlc_die_with_parent)      # it goes when the app goes
    except OSError as e:
        raise AzaharError(e.strerror or str(e)) from None
    try:
        out = p.communicate(timeout=AZAHAR_TIMEOUT)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise AzaharError("timed out") from None
    lines = [ln.strip() for ln in (out or b"").decode("utf-8", "replace").splitlines() if ln.strip()]
    return p.returncode, lines[-1] if lines else ""


def _az_drop(files, dirs):
    """Delete these files, then these folders where they're empty (deepest first). Bytes freed."""
    freed = 0
    for p in files:
        try:
            size = os.lstat(p).st_size
            os.remove(p)
            freed += size
        except OSError as e:
            _core.log("azahar %s: %s" % (p, e))
    for d in sorted(dirs, key=len, reverse=True):
        try:
            os.rmdir(d)                       # only when it's empty (a title's saves are beside its content)
        except OSError:
            pass
    return freed


def azahar_install(rom, cia, exe, info):
    """Have Azahar install the decrypted game .cia for the game rom, and record every file and
    folder that made (azahar.json). Never over a title whose content isn't all the app's own
    install of this game (AzaharTheirs). A failed install leaves nothing of its own behind
    (AzaharError says why, in Azahar's own words). Before Azahar starts, the record says an install
    is under way and what was there before it: when the app goes away meanwhile, what Azahar left is
    known as the app's, and the next install (or deleting the game) takes exactly that away first.
    info: cia_title(cia). The caller sees to it that no game runs. Returns the .app ES starts."""
    rid, title = str(rom["id"]), info[0]
    content, main = azahar_content(title), azahar_app(info)
    with _az_lock:
        got = _az_load()
        if (got.get(rid) or {}).get("title") == title:
            _az_settle(got, rid)
        rec = got.get(rid) or {}
        mine = dict(rec.get("files") or {}) if rec.get("title") == title else {}
        had = _az_walk(content)
        if any(p not in mine or not _az_ours(p, mine[p]) for p in had):
            raise AzaharTheirs("in Azahar already")
        before = had | _az_tiks(title)
        dirs, d = list(rec.get("dirs") or []) if mine else [], content
        while _core._inside(d, azahar_titles()) and not os.path.isdir(d):
            dirs.append(os.path.normpath(d))  # the folders this install makes: gone with it, once empty
            d = os.path.dirname(d)
        os.makedirs(os.path.dirname(_az_store()), exist_ok=True)
        _core.atomic_write_json(_az_store(), dict(got, **{rid: {
            "name": rom.get("name"), "title": title, "files": mine, "dirs": sorted(set(dirs)),
            "installing": sorted(before - set(mine))}}))
        try:
            rc, said = _az_run(exe, cia)
            after = _az_walk(content) | _az_tiks(title)
            if rc != 0 or not os.path.isfile(main):
                why = said.split("Failed to install CIA:")[-1].strip().rstrip(".") if rc else ""
                raise AzaharError(why or "exit code %d" % rc)
        except AzaharError:
            _az_drop((_az_walk(content) | _az_tiks(title)) - before, [x for x in dirs if x not in (rec.get("dirs") or [])])
            _core.atomic_write_json(_az_store(), got)         # as it was: no install under way
            raise
        files = {p: _az_sig(p) for p in after if p not in before or p in mine}
        got = _az_load()
        got[rid] = {"name": rom.get("name"), "title": title, "files": files, "dirs": sorted(set(dirs))}
        _core.atomic_write_json(_az_store(), got)
    _core.log("AZAHAR installed %s: title %s (%d files)" % (rom.get("name"), title, len(files)))
    return main


def azahar_remove(rom):
    """Delete what the app's install of this game made in Azahar: its files still as they were
    made, then the folders made for them where they're empty now. Never a file put there since,
    never the title's saves. Returns bytes freed."""
    rid = str(rom["id"])
    with _az_lock:
        got = _az_load()
        freed = _az_settle(got, rid)          # an install that was cut off: what it left
        if freed is not None:
            return freed
        rec = got.pop(rid, None)
        if not isinstance(rec, dict):
            return 0
        freed = _az_drop([p for p, sig in (rec.get("files") or {}).items() if _az_ours(p, sig)],
                         [d for d in rec.get("dirs") or [] if isinstance(d, str) and _core._inside(d, azahar_titles())])
        _core.atomic_write_json(_az_store(), got)
    _core.log("AZAHAR removed %s (%s)" % (rec.get("name"), _core.human_size(freed)))
    return freed


def azahar_wait(cancelled, poll=3.0):
    """Wait until a .cia can be installed (no game running, Azahar closed). False when it can't be
    known (ES doesn't answer) or cancelled() says to stop waiting."""
    while True:
        busy = azahar_busy()
        if not busy:
            return True
        if busy == "es" or cancelled():
            return False
        time.sleep(poll)
