"""Release checks and the in-app updater."""
import io
import json
import os
import re
import shutil
import signal
import time
import zipfile

import requests

import rommlib
from . import core as _core, config as _config, es as _es, net as _net, i18n as _i18n


UPDATE_REPO = os.environ.get("ROMM_BROWSER_UPDATE_REPO", "fraygox/romm-o-cera")
UPDATE_CACHE = os.path.join(_core.DATA_DIR, "update-check.json")


# ----------------------------------------------------------- updates

def _vtuple(v):
    """(major, minor, patch) for a RomM-o-Cera version/tag ("v0.6.5", "0.6.5+abc");
    anything else (e.g. the "dolphin-tool-2603a" release) is (0,): never an update."""
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[+-].*)?$", (v or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else (0,)


NIGHTLY_TAG = "nightly"      # the rolling prerelease the nightly channel follows
_NIGHTLY = re.compile(r"\bv?(\d+\.\d+\.\d+\+n\d{8}\.\d{4}\.[0-9a-f]+)\b")


def version_key(label):
    """How versions order, release channels included: 0.8.1 < a nightly built
    after it (0.8.1+n20261012.1903.ab12cd3, ordered by its UTC stamp) < 0.8.2.
    An internal build (0.8.1+ab12cd3, deploy.sh) sorts after 0.8.1 and before
    any nightly of it. Anything else is (0,): never an update."""
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:\+(\S+))?$", (label or "").strip())
    if not m:
        return (0,)
    base = tuple(int(x or 0) for x in m.groups()[:3])
    build = m.group(4) or ""
    if not build:
        return base + (0, "")
    if re.match(r"^n\d{8}\.\d{4}\.", build):
        return base + (2, build)
    return base + (1, "")


def _gh_json(path):
    r = _net.plain_get("%s/repos/%s/%s" % (GITHUB_API, UPDATE_REPO, path), timeout=6,
                       headers={"User-Agent": _core.UA, "Accept": "application/vnd.github+json"})
    if r.status_code != 200:
        _net.discard(r)
        return None
    return r.json()


def _latest_on(channel):
    """The newest version labels the channel offers: the latest release's tag,
    plus on nightly the nightly build's label (from its release title)."""
    out = []
    rel = _gh_json("releases/latest")
    if rel and rel.get("tag_name"):
        out.append(rel["tag_name"])
    if channel == "nightly":
        nightly = _gh_json("releases/tags/" + NIGHTLY_TAG)
        m = _NIGHTLY.search((nightly or {}).get("name") or "")
        if m:
            out.append("v" + m.group(1))
    return out


CHECK_RETRY = 3600     # seconds before a daily check that couldn't reach GitHub asks again


def newer_release(cfg, force=False, strict=False):
    """The newest version on the configured channel (update_channel) if it is
    newer than this one, else None: a release tag ("v0.8.2"), or a nightly's
    label ("v0.8.1+n20261012.1903.ab12cd3"). The nightly channel offers a
    release too when it's newer. Checked at most once a day, and again when
    the channel changes (cached); never raises, unless strict: then UpdateError
    when GitHub couldn't be asked just now (so "you have the latest" is never a guess)."""
    if not _config.config_value(cfg, "check_updates"):
        return None
    channel = _config.config_value(cfg, "update_channel")
    now = time.time()
    cache = {}
    try:
        with open(UPDATE_CACHE) as f:
            cache = json.load(f)
    except (OSError, ValueError):
        pass
    if not isinstance(cache, dict):
        cache = {}
    checked = cache.get("checked", 0)
    asked = True
    if force or now - checked > 86400 or checked > now + 3600 or cache.get("channel", "stable") != channel:
        try:
            found = _latest_on(channel)
            asked = bool(found)
            latest = max(found, key=version_key) if found else cache.get("latest", "")
            when = now if found else now - 86400 + CHECK_RETRY    # an error answer (rate limit, 5xx): soon too
        except Exception:
            asked = False
            latest = cache.get("latest", "") if cache.get("channel", "stable") == channel else ""
            when = now - 86400 + CHECK_RETRY              # couldn't ask (offline, GitHub slow): again soon, not tomorrow
        cache = {"checked": when, "latest": latest, "channel": channel}
        try:
            os.makedirs(_core.DATA_DIR, exist_ok=True)
            _core.atomic_write_json(UPDATE_CACHE, cache)
        except OSError:
            pass
    latest = cache.get("latest") or ""
    if strict and not asked:
        raise UpdateError(_i18n.tr("Couldn't ask GitHub for the latest version — check the network and try again"))
    return latest if version_key(latest) > version_key(rommlib.VERSION_LABEL) else None


# ----------------------------------------------------------- self-update
# Manual, from GitHub releases only: the release zip must match the release's
# SHA256SUMS, contain only rommbrowser/…, compile, and carry the version its tag
# names. It is staged next to the app and swapped in with two renames; the
# previous version is kept for one-step rollback. The RomM token is never sent
# (plain requests, not the RomM session). SHA256SUMS comes from the same
# release, so it guards against corruption, not against a compromised repo.
GITHUB_API = os.environ.get("ROMM_BROWSER_GITHUB_API", "https://api.github.com")
APP_STAGING = os.path.join(_core.DATA_DIR, "app-staging")
APP_BACKUP = os.path.join(_core.DATA_DIR, "app-backup")     # outside roms/: ES must not list it
MAX_RELEASE_BYTES = 40 << 20


class UpdateError(Exception):
    pass


def _gh_get(url, **kw):
    kw.setdefault("timeout", (6, 20))      # GitHub unreachable: say so in 6 s, not after the 20 s a read may take
    headers = {"User-Agent": _core.UA, "Accept": "application/vnd.github+json"}
    try:
        r = _net.plain_get(url, headers=headers, **kw)
    except requests.RequestException as e:
        raise UpdateError(_i18n.tr("Can't reach GitHub (%s)") % e.__class__.__name__) from None
    if r.status_code != 200:
        _net.discard(r)
        raise UpdateError(_i18n.tr("GitHub answered HTTP %d") % r.status_code)
    return r


def release_info(tag=None):
    """{"tag", "zip", "sums", "label"} for the latest (or a given) release.
    A nightly label ("v0.8.1+n…") or the nightly tag means the nightly
    build; its "label" is what its zip must hold (stage_release checks it),
    since the nightly is replaced in place by the next one."""
    if tag and (tag == NIGHTLY_TAG or _NIGHTLY.search(tag)):
        tag = NIGHTLY_TAG
    path = "releases/tags/%s" % tag if tag else "releases/latest"
    try:
        data = _gh_get("%s/repos/%s/%s" % (GITHUB_API, UPDATE_REPO, path)).json()
    except ValueError:
        data = None
    if not isinstance(data, dict):          # a captive portal's page, say
        raise UpdateError(_i18n.tr("GitHub's answer wasn't readable — check the network and try again"))
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets") or []}
    if not assets.get("romm-o-cera.zip") or not assets.get("SHA256SUMS"):
        raise UpdateError(_i18n.tr("Release %s has no romm-o-cera.zip / SHA256SUMS") % data.get("tag_name"))
    info = {"tag": data.get("tag_name") or "", "zip": assets["romm-o-cera.zip"], "sums": assets["SHA256SUMS"]}
    if info["tag"] == NIGHTLY_TAG:
        m = _NIGHTLY.search(data.get("name") or "")
        if not m:
            raise UpdateError(_i18n.tr("The nightly build has no version in its title"))
        info["label"] = m.group(1)
    return info


def _version_in(app_dir, label=False):
    """The app's VERSION, or with label=True its VERSION_LABEL (VERSION+BUILD)."""
    try:
        with open(os.path.join(app_dir, "rommlib.py")) as f:
            src = f.read()
    except OSError:
        return None
    m = re.search(r'^VERSION = "([^"]+)"', src, re.M)
    if not m or not label:
        return m.group(1) if m else None
    b = re.search(r'^BUILD = "([^"]*)"', src, re.M)
    return m.group(1) + ("+" + b.group(1) if b and b.group(1) else "")


def stage_release(info, staging=None):
    """Download, verify and unpack a release into staging; returns the staged
    app folder. Raises UpdateError and leaves nothing behind on any problem."""
    import hashlib
    import io
    staging = staging or APP_STAGING
    sums = _gh_get(info["sums"]).text
    want = None
    for ln in sums.splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].lstrip("*") == "romm-o-cera.zip":
            want = parts[0].lower()
    if not want:
        raise UpdateError(_i18n.tr("SHA256SUMS doesn't list romm-o-cera.zip"))
    r = _gh_get(info["zip"], stream=True)
    buf = io.BytesIO()
    try:
        for chunk in r.iter_content(1 << 16):
            buf.write(chunk)
            if buf.tell() > MAX_RELEASE_BYTES:
                raise UpdateError(_i18n.tr("Release zip is unexpectedly large"))
    except requests.RequestException as e:
        raise UpdateError(_i18n.tr("The download from GitHub broke off (%s)") % e.__class__.__name__) from None
    finally:
        r.close()
    data = buf.getvalue()
    if hashlib.sha256(data).hexdigest() != want:
        raise UpdateError(_i18n.tr("Checksum mismatch — download corrupted, nothing changed"))
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                parts = n.replace("\\", "/").split("/")
                if n.startswith("/") or ".." in parts or parts[0] != "rommbrowser":
                    raise UpdateError(_i18n.tr("Unexpected path in release: %s") % n)
            z.extractall(staging)
        app = os.path.join(staging, "rommbrowser")
        need = ["rommbrowser.pygame", "rommlib.py", "romm/__init__.py", "romm/core.py"]
        try:                                            # the UI package, when this release's entry file uses it
            with open(os.path.join(app, "rommbrowser.pygame"), encoding="utf-8") as f:
                if re.search(r"^\s*(from|import) rbui\b", f.read(), re.M):
                    need += ["rbui/__init__.py", "rbui/app.py"]
        except OSError:
            pass
        for path in need:
            if not os.path.isfile(os.path.join(app, path)):
                raise UpdateError(_i18n.tr("Release is missing %s") % path)
        for root, _dirs, files in os.walk(app):         # romm/ and rbui/ too: the engine and the UI live there
            for fn in files:
                if fn.endswith((".py", ".pygame")):
                    path = os.path.join(root, fn)
                    with open(path, encoding="utf-8") as f:
                        compile(f.read(), os.path.relpath(path, app), "exec")
        if info.get("label"):
            got = _version_in(app, label=True)
            if got != info["label"]:
                raise UpdateError(_i18n.tr("The nightly build changed while it downloaded (%(got)s, not %(want)s); try again")
                                  % {"got": got, "want": info["label"]})
            return app
        ver = _version_in(app)
        if not ver or _vtuple(ver) != _vtuple(info["tag"]):
            raise UpdateError(_i18n.tr("Release %(tag)s contains version %(version)s") % {"tag": info["tag"], "version": ver})
        return app
    except UpdateError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, SyntaxError, OSError, UnicodeDecodeError) as e:
        shutil.rmtree(staging, ignore_errors=True)
        raise UpdateError(_i18n.tr("Release failed checks (%s)") % e.__class__.__name__) from None


def _move(src, dst):
    """Move a folder. A rename where it can be (atomic on one filesystem).
    Across filesystems it copies to dst + ".partial" first and renames that
    into place, and only then removes src: a copy that fails (disk full, an
    I/O error) leaves src whole and takes its partial copy away with it."""
    try:
        os.rename(src, dst)                 # atomic on the same filesystem
        return
    except OSError:
        pass
    part = dst + ".partial"
    shutil.rmtree(part, ignore_errors=True)
    try:
        if os.path.isdir(src):
            shutil.copytree(src, part, symlinks=True)
        else:
            shutil.copy2(src, part)
        os.rename(part, dst)
    except BaseException:
        if os.path.isdir(part):
            shutil.rmtree(part, ignore_errors=True)
        elif os.path.lexists(part):
            os.remove(part)
        raise
    gone = src + ".moved"                   # off src's path in one step, then deleted
    try:
        shutil.rmtree(gone, ignore_errors=True)
        os.rename(src, gone)
    except OSError:
        gone = src
    if os.path.isdir(gone):
        shutil.rmtree(gone, ignore_errors=True)
    else:
        try:
            os.remove(gone)
        except OSError:
            pass


def _exchange(a, b):
    """Swap two existing paths in one atomic step (Linux renameat2
    RENAME_EXCHANGE). OSError where the filesystem can't (exFAT, or a and b
    on different filesystems)."""
    import ctypes
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    if libc.renameat2(-100, os.fsencode(a), -100, os.fsencode(b), 2) != 0:     # AT_FDCWD, RENAME_EXCHANGE
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), a)


def install_staged(staged_app, app_dir=rommlib.APP_DIR, backup=None):
    """Swap the staged app in; the current one becomes the backup. One atomic
    exchange where the filesystem allows it, so a power cut can never leave no
    app at all (the old two-step swap had that moment); else the two steps.
    The old backup is kept (as backup + ".prev") until the new one is in place,
    and a failure at any step leaves the app as it was."""
    backup = backup or APP_BACKUP
    prev = backup + ".prev"
    shutil.rmtree(prev, ignore_errors=True)
    if os.path.lexists(backup):
        os.rename(backup, prev)                 # same folder: one step

    def keep_old_backup():
        if os.path.lexists(prev) and not os.path.lexists(backup):
            os.rename(prev, backup)
    try:
        _exchange(staged_app, app_dir)              # app_dir: new version; staged_app: the old one
        exchanged = True
    except (OSError, AttributeError):
        exchanged = False
    if exchanged:
        try:
            _move(staged_app, backup)
        except BaseException:
            try:
                _exchange(staged_app, app_dir)      # failed to keep the old one: undo
            except OSError:
                pass
            keep_old_backup()
            raise
    else:
        # The new version goes next to the app first (a copy when the app is
        # on another filesystem), so the app is only moved once it's ready.
        ready = app_dir + ".new"
        shutil.rmtree(ready, ignore_errors=True)
        try:
            _move(staged_app, ready)
        except BaseException:
            keep_old_backup()
            raise
        try:
            _move(app_dir, backup)              # a failed copy leaves app_dir whole
        except BaseException:
            shutil.rmtree(ready, ignore_errors=True)
            keep_old_backup()
            raise
        try:
            if os.path.lexists(app_dir):        # what a half-finished delete left
                shutil.rmtree(app_dir)
            _move(ready, app_dir)               # same filesystem: a rename
        except BaseException:
            shutil.rmtree(app_dir, ignore_errors=True)
            _move(backup, app_dir)              # put the old version back
            keep_old_backup()
            shutil.rmtree(ready, ignore_errors=True)
            raise
    shutil.rmtree(prev, ignore_errors=True)
    shutil.rmtree(os.path.dirname(staged_app), ignore_errors=True)
    _core.log("UPDATE installed %s (previous %s kept for rollback)" % (_version_in(app_dir, True),
                                                                     _version_in(backup, True)))
    return _version_in(app_dir, True)


# The background helpers this app starts (spawn_detached: each its own session).
# An update stops them first, so no old copy keeps running beside the new one.
HELPERS = ("rb_dl.py", "rb_chd.py", "rb_finalize.py", "rb_watch.py")


def helper_pids(app_dir=rommlib.APP_DIR, proc="/proc"):
    """{pid: script} for this app's helpers running now, any version: matched
    by the script path on their command line (never by a loose pattern)."""
    want = {os.path.join(app_dir, s): s for s in HELPERS}
    out = {}
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for d in names:
        if not d.isdigit() or int(d) == os.getpid():
            continue
        try:
            with open(os.path.join(proc, d, "cmdline"), "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:
            continue
        for a in argv[1:3]:                      # python3 [-u] /…/rb_x.py
            if os.fsdecode(a) in want:
                out[int(d)] = want[os.fsdecode(a)]
                break
    return out


def _alive(pid, proc="/proc"):
    """Running (a zombie, gone but not reaped by its parent, counts as gone)."""
    try:
        with open(os.path.join(proc, str(pid), "stat")) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


# rb_dl stops at once when asked to hand over (an unpack under way rolls back:
# it's unpacked into a private folder), except while a game's files are being
# moved into place: its status file says "moving" then, and it gets up to
# DL_MOVE_WAIT for that (rb_dl.MOVE_WAIT, plus a margin to save its queue).
DL_MOVE_WAIT = 35
DL_STATUS_FRESH = 10            # seconds: an older status file is a worker that's gone


def dl_moving():
    """The game the background download worker says it is moving into place
    (its status file is fresh), else None. An older worker never says so."""
    try:
        with open(_core.DL_STATUS) as f:
            st = json.load(f)
        if time.time() - float(st.get("updated") or 0) < DL_STATUS_FRESH:
            return st.get("moving") or None
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def stop_helpers(timeout=20, app_dir=rommlib.APP_DIR, proc="/proc", move_timeout=DL_MOVE_WAIT):
    """Stop this app's background helpers before an update swaps their files.
    rb_dl is asked to hand over (as when the app starts: it saves the queue,
    the partial file stays for a resume); rb_chd and rb_finalize get SIGTERM
    (rb_chd stops its tool and keeps the originals; the task stays queued).
    rb_dl gets SIGTERM too if it hasn't gone after a short grace (past its
    download loop it no longer looks for the hand-over), except while its
    status file says a game's files are being moved into place: then it's left
    to finish that, up to move_timeout. Whatever is still running after `timeout` (and is still
    that helper: pids get reused) is killed with its session (a paused chdman
    too). Returns the scripts that were running."""
    pids = helper_pids(app_dir, proc)
    if "rb_dl.py" in pids.values():
        try:
            open(_core.DL_STOP, "w").close()
        except OSError:
            pass
    for pid, script in pids.items():
        if script != "rb_dl.py":
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    start = time.monotonic()
    grace, end, nudged = start + min(5, timeout / 2), start + timeout, False
    dl_grace, dl_end = grace, end
    killed, said = set(), False
    while any(_alive(p, proc) for p in pids if p not in killed):
        now = time.monotonic()
        dl = [p for p, s in pids.items() if s == "rb_dl.py" and _alive(p, proc)]
        moving = dl and now - start < move_timeout and dl_moving()
        if moving:
            if not said:
                _core.log("UPDATE waiting for the background worker to finish moving %s into place" % moving)
                said = True
            # once it's done, the usual grace to save its queue and go by itself
            dl_grace, dl_end = max(dl_grace, now + 5), max(dl_end, now + 10)
        kill = {p for p in pids if p not in killed and now >= (dl_end if p in dl else end)}
        if kill:
            _kill_helpers({p: pids[p] for p in kill}, app_dir, proc)
            killed |= kill
        if not nudged and now >= dl_grace:
            nudged = True
            for pid in dl:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        time.sleep(0.2)
    if pids:
        _core.log("UPDATE stopped %s" % ", ".join(sorted(set(pids.values()))))
    return sorted(set(pids.values()))


def _kill_helpers(pids, app_dir, proc):
    """SIGKILL each helper still running (and still that helper: pids get
    reused), with its session when it leads one (its tools go too)."""
    still = helper_pids(app_dir, proc)
    for pid in pids:
        if not _alive(pid, proc) or still.get(pid) != pids[pid]:
            continue
        try:
            if os.getpgid(pid) == pid:           # its own session: its tools go too
                os.killpg(pid, signal.SIGCONT)
                os.killpg(pid, signal.SIGKILL)
            else:
                os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def relaunch_when_closed(app_dir=rommlib.APP_DIR, python=None):
    """Reopen the app through ES once it has quit (after an update)."""
    return _es.launch_when_closed(os.path.join(app_dir, "rommbrowser.pygame"), python=python)


def backup_version(backup=None):
    backup = backup or APP_BACKUP
    return _version_in(backup, True) if os.path.isdir(backup) else None


def rollback(app_dir=rommlib.APP_DIR, backup=None):
    """Swap app and backup (so a rollback can itself be undone)."""
    backup = backup or APP_BACKUP
    if not os.path.isdir(backup):
        raise UpdateError(_i18n.tr("No previous version to go back to"))
    try:
        _exchange(app_dir, backup)              # one atomic step: never a moment without an app
    except (OSError, AttributeError):
        tmp = backup + ".swap"
        shutil.rmtree(tmp, ignore_errors=True)
        _move(app_dir, tmp)
        try:
            _move(backup, app_dir)
        except Exception:
            _move(tmp, app_dir)                  # put the current version back
            raise UpdateError(_i18n.tr("Couldn't swap versions; nothing changed"))
        _move(tmp, backup)
    _core.log("ROLLBACK now %s (backup %s)" % (_version_in(app_dir, True), _version_in(backup, True)))
    return _version_in(app_dir, True)


# ----------------------------------------------------------- What's new
NOTES_MAX = 20000            # characters of a release's notes kept (GitHub allows 125,000)


def release_notes(label=None):
    """The GitHub release notes of a version (this one by default): {"tag",
    "name", "body" (Markdown), "url", "label"}, or None when GitHub can't be
    asked or has none. A nightly label reads the nightly build's notes, an
    internal build (0.9.0+abc1234) its release's. Blocking; never raises."""
    label = label or rommlib.VERSION_LABEL
    tag = NIGHTLY_TAG if _NIGHTLY.search(label) else "v" + label.split("+")[0].lstrip("v")
    try:
        rel = _gh_json("releases/tags/" + tag)
    except Exception:
        return None
    if not isinstance(rel, dict) or not isinstance(rel.get("body"), str) or not rel["body"].strip():
        return None
    return {"tag": rel.get("tag_name") or tag, "name": str(rel.get("name") or tag),
            "body": rel["body"][:NOTES_MAX], "url": str(rel.get("html_url") or ""), "label": label}


def notes_due(cfg):
    """The version whose notes What's new should show now, or None: once per
    version, after an update. A fresh install (nothing set up, notes never
    shown) has nothing to catch up on."""
    seen = _config.config_value(cfg, "notes_seen") or ""
    label = rommlib.VERSION_LABEL
    if not seen:
        return label if _config.config_value(cfg, "url") else None
    return label if version_key(label) > version_key(seen) else None


def notes_start_here(cfg):
    """A fresh install (no server set, notes never shown): this version's notes are the ones it
    came with, so mark them seen in cfg (saved with the next config write, e.g. Welcome's
    address) and the second start doesn't show them. True when it did."""
    if _config.config_value(cfg, "notes_seen") or _config.config_value(cfg, "url"):
        return False
    cfg["notes_seen"] = rommlib.VERSION_LABEL
    return True


def whats_new(cfg):
    """release_notes() for this version when notes_due(cfg), else None.
    Blocking (one GitHub call). Offline: None, and it's asked again next time."""
    label = notes_due(cfg)
    return release_notes(label) if label else None


def mark_notes_seen(cfg, label=None):
    """Remember in config.json that this version's notes were shown (or that
    a fresh install starts here). False when config.json can't be written."""
    cfg["notes_seen"] = label or rommlib.VERSION_LABEL
    try:
        _config.save_config(cfg)
    except (OSError, _core.RommError):
        return False
    return True


def release_note_lines(body):
    """A release's Markdown as lines to draw: [(kind, text)], kind "h" (a
    heading), "li" (a list item) or "p"; links keep their text, emphasis and
    code marks go, blank lines and HTML comments are dropped."""
    out = []
    body = re.sub(r"<!--.*?-->", "", body or "", flags=re.S)
    fenced = False
    for ln in body.splitlines():
        s = ln.strip()
        if re.match(r"^(```|~~~)", s):
            fenced = not fenced           # a code fence line (```sh): what's between stays, as it is
            continue
        if fenced:
            if s:
                out.append(("p", s))      # a command: its # isn't a heading, its * and _ aren't emphasis
            continue
        if not s or re.fullmatch(r"[-*_=]{3,}", s):
            continue
        kind = "p"
        m = re.match(r"^#{1,6}\s+(.*)$", s)
        if m:
            kind, s = "h", m.group(1)
        else:
            m = re.match(r"^(?:[-*+]|\d+[.)])\s+(.*)$", s)
            if m:
                kind, s = "li", m.group(1)
        s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"(\*\*|__|`)", "", s)
        s = re.sub(r"(?<!\w)[*_](\S[^*_]*?)[*_](?!\w)", r"\1", s).strip()
        if s:
            out.append((kind, s))
    return out


_NIGHTLY_BUILD = re.compile(r"^n(\d{4})(\d{2})(\d{2})\.\d{4}\.(\w+)$")      # a nightly's build: n<date>.<time>.<commit>


def short_months():
    """The months' short names, January first, in the player's language (as rbui's dates say them)."""
    return (_i18n.trc("short month", "Jan"), _i18n.trc("short month", "Feb"), _i18n.trc("short month", "Mar"),
            _i18n.trc("short month", "Apr"), _i18n.trc("short month", "May"), _i18n.trc("short month", "Jun"),
            _i18n.trc("short month", "Jul"), _i18n.trc("short month", "Aug"), _i18n.trc("short month", "Sep"),
            _i18n.trc("short month", "Oct"), _i18n.trc("short month", "Nov"), _i18n.trc("short month", "Dec"))


def version_parts(label):
    """("0.10.0", what kind of build) for a version label: "" for a release, "nightly of 13 Oct,
    95f4f7a" for a nightly ("0.10.0+n20261013.2109.95f4f7a"), "build 5433a7c" for any other."""
    base, _, build = str(label or "").partition("+")
    m = _NIGHTLY_BUILD.match(build)
    if m:
        day = time.strptime("%s%s%s" % m.groups()[:3], "%Y%m%d")
        return base, _i18n.tr("nightly of %(day)d %(month)s, %(commit)s") % {
            "day": day.tm_mday, "month": short_months()[day.tm_mon - 1], "commit": m.group(4)}
    return base, _i18n.tr("build %s") % build if build else ""


def version_date(label=None):
    """(word, struct_time) of when this version was made: ("Built", its day) for a
    nightly (its label's stamp: n20261103.0143.c0a5797 was built on 3 Nov), else
    ("Released", RELEASE_DATE): a nightly is days or weeks newer than its base release."""
    build = str(rommlib.VERSION_LABEL if label is None else label).partition("+")[2]
    m = re.match(r"^n(\d{8})\.\d{4}\.\w+$", build)
    if m:
        try:
            return _i18n.tr("Built"), time.strptime(m.group(1), "%Y%m%d")
        except ValueError:
            pass
    return _i18n.tr("Released"), time.strptime(rommlib.RELEASE_DATE, "%Y-%m-%d")


def short_version(label):
    """A version label short enough for a line: "v0.10.0", "v0.10.0 nightly", "v0.10.0 build"."""
    base, _, build = str(label or "").partition("+")
    if not build:
        return "v" + base
    return (_i18n.tr("v%s nightly") if _NIGHTLY_BUILD.match(build) else _i18n.tr("v%s build")) % base
