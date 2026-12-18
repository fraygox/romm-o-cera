"""PS3 packages through RPCS3 (Batocera 44): a PSN game, and a game's update and DLC.

RPCS3 boots a PSN game only from its own storage, dev_hdd0 (saves/ps3/rpcs3/dev_hdd0 on Batocera 44),
where a package is installed to game/<title id>; an update or DLC of a disc game goes to the same place.
Batocera starts an installed game through a ".psn" text file in roms/ps3 holding its title id.

`rpcs3 --headless --installpkg <file>` installs one package with no window (QT_QPA_PLATFORM=offscreen:
it needs no display), and always ends with exit code 134 (it aborts while closing), so the result is read
from its log: "Successfully installed <file> (title_id=..., title=..., version=...)", or the error line
before "Cannot install invalid package". On its own it writes over whatever is installed, an older
version over a newer one too, and into whichever storage the last game left in vfs.yml.

So it's never run on the user's storage or settings. It gets a settings folder of the app's (whose
vfs.yml points /dev_hdd0/ at an empty folder inside the real dev_hdd0, the same drive) and installs
there; romm/extras.py then moves each file into place by its own rules (install_ps3)."""
import json
import os
import re
import resource
import shutil
import signal
import struct
import subprocess
import threading
import time

from . import core as _core, pkg as _pkg, i18n as _i18n

RPCS3_BIN = "/usr/bin/rpcs3"
BATOCERA_VERSION_FILE = "/usr/share/batocera/batocera.version"
RPCS3_FIRST_BATOCERA = 44                # the first whose RPCS3 keeps dev_hdd0 in saves/ps3/rpcs3
RPCS3_USER = "00000001"                  # RPCS3's first user, the one Batocera runs it as
RPCS3_LICENCES = (".rap", ".edat")
RPCS3_STAGING = "romm-o-cera-install"    # the app's folder inside dev_hdd0, there only during an install
RPCS3_TIMEOUT = 4 * 3600                 # one package (time stopped for a game doesn't count)
PSN_EXT = ".psn"
_RPCS3_OK = re.compile(r"Successfully installed .*\(title_id=([A-Z0-9]{9}), title=.*, version=([^)]*)\)\.?\s*$")
_RPCS3_LINE = re.compile(r"^\W?[EF] [\d:.]+ (?:\{[^}]*\} )?(?:[A-Za-z0-9_]+: )?(.*)$")
# One install at a time, from its first step to its last (extras.install_ps3 holds it throughout): the
# app's folder inside dev_hdd0 is one, and each install clears it.
_rpcs3_lock = threading.RLock()


class Rpcs3Error(Exception):
    """Why RPCS3 didn't install a package (it's kept)."""


def rpcs3_hdd0():
    return os.path.join(_core.USERDATA, "saves", "ps3", "rpcs3", "dev_hdd0")


def rpcs3_games():
    """Where installed games, updates and DLC are: dev_hdd0/game/<title id>."""
    return os.path.join(rpcs3_hdd0(), "game")


def rpcs3_exdata():
    """Where licences (.rap, .edat) are read from: dev_hdd0/home/00000001/exdata."""
    return os.path.join(rpcs3_hdd0(), "home", RPCS3_USER, "exdata")


def rpcs3_staging():
    return os.path.join(rpcs3_hdd0(), RPCS3_STAGING)


def _rpcs3_home():
    """RPCS3's settings and log for an install: the app's own, never the user's."""
    return os.path.join(_core.DATA_DIR, "rpcs3-install")


def _rpcs3_batocera():
    try:
        with open(BATOCERA_VERSION_FILE, encoding="utf-8", errors="replace") as f:
            return int(re.match(r"\s*(\d+)", f.read(64)).group(1))
    except (OSError, AttributeError, ValueError):
        return 0


def rpcs3_ready():
    """True when packages can be installed here: Batocera 44's RPCS3. Not while an older Batocera's
    dev_hdd0 (system/configs/rpcs3/dev_hdd0) still waits to be moved to saves/: Batocera moves it at the
    next PS3 game's start, and only when the new one isn't there yet."""
    if not os.path.isfile(RPCS3_BIN) or _rpcs3_batocera() < RPCS3_FIRST_BATOCERA:
        return False
    old = os.path.join(_core.USERDATA, "system", "configs", "rpcs3", "dev_hdd0")
    return os.path.isdir(rpcs3_hdd0()) or not os.path.lexists(old)


def _rpcs3_child():
    """In RPCS3, before it starts: it goes when the app goes, and its abort on closing leaves no core file."""
    _pkg._dlc_die_with_parent()
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (OSError, ValueError):
        pass


def rpcs3_sfo(path):
    """{key: text} of a PARAM.SFO file, {} when it isn't there or can't be read."""
    try:
        with open(path, "rb") as f:
            return _pkg._psf(f.read(1 << 20))
    except (OSError, ValueError, IndexError, struct.error):
        return {}


def rpcs3_version(text):
    """"01.05" -> (1, 5); None for a missing or odd one."""
    m = re.fullmatch(r"\s*(\d{1,3})\.(\d{1,3})\s*", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def rpcs3_result(log):
    """(title id, version) from RPCS3's log of one install; Rpcs3Error with its own words when it
    didn't install, or when the log doesn't say it did."""
    why = None
    for line in log.splitlines():
        m = _RPCS3_OK.search(line)
        if m:
            return m.group(1), m.group(2)
        m = _RPCS3_LINE.match(line)
        if m and m.group(1).strip() and "Cannot install invalid package" not in line \
                and "Virtual File System" not in line and "Could not read file" not in line:
            why = m.group(1).strip()
    if why:
        raise Rpcs3Error(_i18n.tr("RPCS3 says: %s") % why[:200])
    raise Rpcs3Error(_i18n.tr("RPCS3's log doesn't say it was installed"))


def rpcs3_clear():
    """Take away what an install left in the app's folder inside dev_hdd0 (only that folder). Waits
    for an install that is using it."""
    d = rpcs3_staging()
    with _rpcs3_lock:
        if os.path.islink(d):
            os.remove(d)
        elif os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)


def rpcs3_stage(path, stop=None, paused=None):
    """Have RPCS3 install the package path into an empty folder of the app's inside dev_hdd0.
    Returns {"dir": that folder's game/, "titles": {folder name: its files, as paths from it},
    "empty": {folder name: its empty folders}, "title_id", "version": RPCS3's words for it}.
    stop() is called every second and raises to end it; while paused() is true (a game runs) RPCS3
    is stopped and continued after. Rpcs3Error says why it wasn't installed."""
    # the folder it installs to is the package's own word: one that isn't a plain name (a "../", a
    # path) could put its files outside the app's folder, so RPCS3 is never started on it
    try:
        odd = _pkg.ps3_pkg_folders(path)
    except OSError as e:
        raise Rpcs3Error(_i18n.tr("can't read it (%s)") % (e.strerror or e)) from None
    if odd:
        raise Rpcs3Error(_i18n.tr("can't read it (%s)") % odd[0][:64])
    with _rpcs3_lock:
        home, root = _rpcs3_home(), rpcs3_staging()
        if os.path.islink(root):
            raise Rpcs3Error(_i18n.tr("is in RPCS3 already (%s)") % RPCS3_STAGING)
        os.makedirs(root, exist_ok=True)
        n = 0
        while os.path.lexists(os.path.join(root, str(n))):
            n += 1
        hdd = os.path.join(root, str(n))
        os.makedirs(hdd)
        shutil.rmtree(home, ignore_errors=True)
        cfg, cache = os.path.join(home, "config"), os.path.join(home, "cache")
        os.makedirs(os.path.join(cfg, "rpcs3"))
        os.makedirs(cache)
        _core.atomic_write_text(os.path.join(cfg, "rpcs3", "vfs.yml"), "/dev_hdd0/: %s\n" % json.dumps(hdd + "/"))
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=cfg, XDG_CACHE_HOME=cache, LC_ALL="C")
        while paused and paused():
            if stop:
                stop()
            time.sleep(1)
        try:
            p = subprocess.Popen(["nice", "-n", "19", RPCS3_BIN, "--headless", "--installpkg", path],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                 env=env, cwd=home, preexec_fn=_rpcs3_child)
        except OSError as e:
            raise Rpcs3Error(_i18n.tr("RPCS3 couldn't be started (%s)") % (e.strerror or e)) from None
        held = False
        try:
            until, tick = time.monotonic() + RPCS3_TIMEOUT, 0
            while p.poll() is None:
                if time.monotonic() > until:
                    raise Rpcs3Error(_i18n.tr("RPCS3 took too long (a slow or failing drive?)"))
                if stop:
                    stop()
                if paused and tick % 5 == 0:
                    want = bool(paused())
                    if want != held:
                        p.send_signal(signal.SIGSTOP if want else signal.SIGCONT)
                        held = want
                if held:
                    until += 1
                tick += 1
                try:
                    p.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        try:
            with open(os.path.join(cache, "rpcs3", "RPCS3.log"), encoding="utf-8-sig", errors="replace") as f:
                log = f.read()
        except OSError:
            raise Rpcs3Error(_i18n.tr("RPCS3 left no log")) from None
        title_id, version = rpcs3_result(log)
        games = os.path.join(hdd, "game")
        titles, empty = {}, {}
        for t in sorted(os.listdir(games) if os.path.isdir(games) else []):
            top = os.path.join(games, t)
            if os.path.islink(top) or not os.path.isdir(top):
                continue
            files, bare = [], []
            for dp, dns, fns in os.walk(top):
                rel = os.path.relpath(dp, top)
                files += [os.path.normpath(os.path.join(rel, f)) for f in fns if os.path.isfile(os.path.join(dp, f))
                          and not os.path.islink(os.path.join(dp, f))]
                if not dns and not fns and rel != ".":
                    bare.append(rel)
            if files:                         # (RPCS3 makes folders of its own in a new dev_hdd0: they hold no file)
                titles[t], empty[t] = sorted(files), sorted(bare)
        if title_id not in titles:
            raise Rpcs3Error(_i18n.tr("RPCS3's log doesn't say it was installed"))
        _core.log("RPCS3 installed %s for %s (version %s): %d files in %s" % (
            os.path.basename(path), title_id, version, sum(len(v) for v in titles.values()), ", ".join(titles)))
        return {"dir": games, "titles": titles, "empty": empty, "title_id": title_id, "version": version}
