"""Converter tools RomM-o-Cera downloads: dolphin-tool, the Xbox 360 tools, wuatool, Orbis."""
import os
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from typing import Callable

import requests

from . import core as _core, config as _config, net as _net, ps4 as _ps4, i18n as _i18n


# ---------------------------------------------------------- dolphin-tool (GameCube / Wii -> RVZ)

# Built from a tagged Dolphin release (Batocera's own Dolphin has the CLI tool turned
# off) by tools/dolphin-tool/make.sh; published as its own release on GitHub with
# Dolphin's license and the exact source it came from. It needn't be the commit
# Batocera builds Dolphin from: RVZ is the same, and this binary also verifies.
_DT_BASE = "https://github.com/fraygox/romm-o-cera/releases/download/dolphin-tool-2609b/"
DOLPHIN_TOOLS = {           # per CPU: the archive RomM-o-Cera downloads, and its pinned SHA-256
    "x86_64": {"url": _DT_BASE + "dolphin-tool-2609b-x86_64.tar.gz",
               "sha256": "d9445b5b65fa9c4945c6be2ef751dfe12e2607f2d6f619a6f4996350e2cb7f18", "size": 8100005},
    "aarch64": {"url": _DT_BASE + "dolphin-tool-2609b-aarch64.tar.gz",
                "sha256": "3c966251ae97ae3d33495dcf49b3c9cfda2d2dd2a05dff5e932e4a55e33b5101", "size": 7403992},
}


def _machine():
    """The CPU dolphin-tool must be built for. uname says what the kernel is;
    a 64-bit kernel can run 32-bit programs only (some ARM boards), and the
    tool must match the programs, so a 32-bit Python means "not supported"."""
    import platform
    import struct
    m = platform.machine()
    m = {"AMD64": "x86_64", "arm64": "aarch64"}.get(m, m)
    if struct.calcsize("P") != 8:                  # 32-bit userland
        return {"x86_64": "i686", "aarch64": "armv7l"}.get(m, m)
    return m


DOLPHIN_TOOL = dict({"version": "2609b", "commit": "3a5b3743b18da3e8f04cbc44f20dc50fbd3a9ef3"},
                    **DOLPHIN_TOOLS.get(_machine(), {"url": "", "sha256": "", "size": 0}))
TOOLS_DIR = os.path.join(_core.DATA_DIR, "tools")
RVZ_ARGS = ["-f", "rvz", "-c", "zstd", "-l", "5", "-b", "131072"]   # Dolphin's recommended RVZ settings


# ---------------------------------------------------------- the tools, described once

@dataclass(frozen=True, eq=False)
class ToolSpec:
    """A program a converter needs that Batocera doesn't ship: downloaded when
    its setting is turned on, from its own GitHub release (one archive per CPU,
    pinned by SHA-256), into tools/<slug>-<version>. The converter that needs
    it names it (Converter.tool); Settings, Credits and the installer read it."""
    setting: str               # the converter's config key ("rvz", "zar")
    slug: str                  # its folder under tools/ is <slug>-<version> (the archive's top folder too, if any)
    label: str                 # in messages: "dolphin-tool", "Xbox 360 tools"
    subject: str               # starting a sentence: "dolphin-tool", "The Xbox 360 tools"
    pin: dict                  # version, the commits it's built from, this CPU's url / sha256 / size
    exes: tuple                # the programs in it
    probes: tuple              # per program: (arguments, a word its output holds when it runs here)
    env: str                   # ROMM_BROWSER_<env>_URL / _SHA256 replace the pin (tests, a local build)
    built_from: str            # the "installed" log line's detail
    help: dict                 # the Settings row's grey line: "cpu", "on", "missing", "off"
    supported: Callable        # () -> built for this box's CPU
    installed: Callable        # () -> what the converter runs (paths), or None when not installed
    purpose: str = ""          # what it's for, in "Getting <slug> for <purpose>…" (fetched by itself)
    appimage: dict = field(default_factory=dict)   # the download is one AppImage, not an archive: {path in it: our name}
    unfit: Callable = lambda: ""   # why this box has no use for it, whatever its CPU ("" when it has)

    @property
    def folder(self):
        return "%s-%s" % (self.slug, self.pin["version"])


def tool_dir(spec):
    return os.path.join(os.environ.get("ROMM_BROWSER_TOOLS", TOOLS_DIR), spec.folder)


def old_tool_dirs(spec):
    """Other versions of the tool installed beside this one (tools/<slug>-<version>)."""
    parent = os.path.dirname(tool_dir(spec))
    try:
        names = os.listdir(parent)
    except OSError:
        return []
    return [os.path.join(parent, n) for n in sorted(names) if n.startswith(spec.slug + "-") and n != spec.folder
            and not n.endswith(".new") and n[len(spec.slug) + 1:][:1].isdigit()
            and os.path.isdir(os.path.join(parent, n)) and not os.path.islink(os.path.join(parent, n))]


def tool_paths(spec):
    """Every program of the tool, when all are installed; else None."""
    exe = [os.path.join(tool_dir(spec), n) for n in spec.exes]
    return tuple(exe) if all(os.path.isfile(p) and os.access(p, os.X_OK) for p in exe) else None


def tool_state(spec, cfg, setting=None):
    """{"label", "help", "state"} for a Settings row whose switch needs the tool: spec's own
    setting, or another one sharing it (setting: Wii U to .wux and Decrypt Wii U
    discs share wuatool). On, its grey line is the Setting's own, if it has one. state: "on",
    "off", "na" (label Not available) or None (neither: the label says what's wrong)."""
    if not spec.supported():
        unfit = spec.unfit()
        return {"label": _i18n.tr("Not available") if unfit else _i18n.tr("Not on this CPU"),
                "help": unfit or _i18n.trv(spec.help["cpu"]), "state": "na" if unfit else None}
    key = setting or spec.setting
    on = _config.config_value(cfg, key)
    if on and spec.installed():
        return {"label": _i18n.tr("On"), "help": _i18n.trv(_config.SETTING[key].sub) or
                _i18n.trv(spec.help["on"]).format(version=spec.pin["version"]), "state": "on"}
    if on and _config.SETTING[key].default is True:
        # on by default (Wii U to .wux): the app fetches the tool once there's something for it, so a
        # box without such games isn't told something is missing
        return {"label": _i18n.tr("On"), "help": _i18n.tr("%s downloads by itself when needed") % _i18n.trv(spec.subject),
                "state": "on"}
    if on:
        return {"label": _i18n.tr("Tools missing") if len(spec.exes) > 1 else _i18n.tr("Tool missing"),
                "help": _i18n.trv(spec.help["missing"]), "state": None}
    return {"label": _i18n.tr("Off"), "help": _i18n.trv(spec.help["off"]), "state": "off"}


def dolphin_tool_path():
    """The installed dolphin-tool, or None."""
    p = tool_paths(TOOL_DOLPHIN)
    return p[0] if p else None


def rvz_supported():
    return _machine() in DOLPHIN_TOOLS


TOOL_DOLPHIN = ToolSpec(
    "rvz", "dolphin-tool", "dolphin-tool", "dolphin-tool", DOLPHIN_TOOL, ("dolphin-tool",),
    ((("--help",), "convert"),), "DOLPHIN", DOLPHIN_TOOL["commit"][:10],
    {"cpu": _i18n.N_("dolphin-tool is built for x86_64 and 64-bit ARM only"),
     "on": _i18n.N_("Lossless, usually much smaller (dolphin-tool {version})"),     # (tool_state fills in the version)
     "missing": _i18n.N_("{A} downloads dolphin-tool again"), "off": _i18n.N_("Turning it on downloads dolphin-tool once")},
    lambda: rvz_supported(), lambda: dolphin_tool_path(), _i18n.N_("GameCube and Wii to RVZ"))


def _fetch_tool_archive(label, url, want, dest, progress=None, appimage=None):
    """Download a tool archive, check its pinned SHA-256 and unpack it into
    dest + ".new" (returned). Refuses links, absolute paths and "..".
    appimage: it's an AppImage, and only these files are taken out of it."""
    import hashlib
    import tarfile
    if not want:
        raise _core.RommError(_i18n.tr("This version doesn't know %s's checksum yet.") % _i18n.trv(label))
    tmpdir = _core.tmp_dir()
    os.makedirs(tmpdir, exist_ok=True)
    tgz = os.path.join(tmpdir, os.path.basename(dest) + ".tar.gz")
    h = hashlib.sha256()
    try:
        with _net.plain_get(url, stream=True, timeout=30) as r:
            if r.status_code != 200:
                _net.discard(r)
                if appimage and r.status_code in (404, 410):       # another project's release: it can go
                    raise _core.RommError(_i18n.tr("This version of %s isn't on its GitHub page any more. A newer "
                                                   "RomM-o-Cera may use another one.") % _i18n.trv(label))
                raise _core.RommError(_i18n.tr("Couldn't download %(tool)s (HTTP %(status)d).") % {"tool": _i18n.trv(label), "status": r.status_code})
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            with open(tgz, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if progress:
                        progress(got, total)
    except BaseException as e:               # cut short (the network, a full disk): no part of it stays
        try:
            os.remove(tgz)
        except OSError:
            pass
        if isinstance(e, requests.RequestException):
            if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                raise _core.RommError(_i18n.tr("Couldn't reach GitHub to download %s. Check this box's internet connection, "
                                               "then try again.") % _i18n.trv(label)) from None
            raise _core.RommError(_i18n.tr("The %s download was cut off. Try again.") % _i18n.trv(label)) from None
        raise
    if h.hexdigest() != want:
        os.remove(tgz)
        raise _core.RommError(_i18n.tr("The %s download didn't match its checksum; not installed.") % _i18n.trv(label))
    staging = dest + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    if appimage:
        try:
            _open_appimage(label, tgz, staging, appimage)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        finally:
            os.remove(tgz)
        return staging
    with tarfile.open(tgz) as t:
        for m in t.getmembers():
            if not (m.isfile() or m.isdir()) or m.name.startswith(("/", "..")) or "/../" in m.name:
                raise _core.RommError(_i18n.tr("Unexpected file in the %(tool)s archive: %(file)s") % {"tool": _i18n.trv(label), "file": m.name})
        try:
            t.extractall(staging, filter="data")       # Python 3.12+: tarfile's own safety net too
        except TypeError:
            t.extractall(staging)
    os.remove(tgz)
    return staging


def _open_appimage(label, path, staging, files):
    """Take files ({path in it: name}) out of a checked AppImage into staging. Its program is then
    run by itself: no FUSE mount to leave behind, and pausing or stopping it reaches it directly."""
    os.chmod(path, 0o755)
    work = os.path.join(staging, "appimage")
    os.makedirs(work)
    for inner, name in files.items():
        try:
            subprocess.run([path, "--appimage-extract", inner], cwd=work, capture_output=True, timeout=120)
            os.replace(os.path.join(work, "squashfs-root", *inner.split("/")), os.path.join(staging, name))
        except (OSError, subprocess.SubprocessError) as e:
            raise _core.RommError(_i18n.tr("%(tool)s was downloaded but couldn't be unpacked on this box (%(why)s).") % {
                "tool": _i18n.trv(label), "why": getattr(e, "strerror", None) or e.__class__.__name__}) from None
    shutil.rmtree(work, ignore_errors=True)


def install_tool(spec, progress=None, url=None, sha256=None):
    """Download, check and unpack the tool into DATA_DIR/tools, and run each
    program once. Returns spec.installed(). The archive holds the programs,
    their licenses and their exact source (SOURCE.txt)."""
    are = len(spec.exes) > 1
    if not spec.supported():
        if spec.unfit():
            raise _core.RommError(spec.unfit() + ".")
        raise _core.RommError((_i18n.tr("%(tool)s aren't built for this CPU (%(cpu)s).") if are else
                               _i18n.tr("%(tool)s isn't built for this CPU (%(cpu)s).")) % {"tool": _i18n.trv(spec.subject), "cpu": _machine()})
    url = url or os.environ.get("ROMM_BROWSER_%s_URL" % spec.env) or spec.pin["url"]
    want = (sha256 or os.environ.get("ROMM_BROWSER_%s_SHA256" % spec.env) or spec.pin["sha256"]).lower()
    dest = tool_dir(spec)
    staging = _fetch_tool_archive(spec.label, url, want, dest, progress, spec.appimage)
    top = os.path.join(staging, spec.folder)
    root = top if os.path.isdir(top) else staging
    exe = [os.path.join(root, n) for n in spec.exes]
    missing = [n for n, p in zip(spec.exes, exe) if not os.path.isfile(p)]
    if missing:
        shutil.rmtree(staging, ignore_errors=True)
        raise _core.RommError(_i18n.tr("The %(tool)s archive has no %(file)s in it.") % {"tool": _i18n.trv(spec.label), "file": missing[0]})
    for p in exe:
        os.chmod(p, 0o755)
    try:
        outs = [subprocess.run([p] + list(args), capture_output=True, text=True, timeout=30)
                for p, (args, _) in zip(exe, spec.probes)]
    except OSError as e:
        shutil.rmtree(staging, ignore_errors=True)
        raise _core.RommError((_i18n.tr("%(tool)s don't run on this box (%(why)s).") if are else
                               _i18n.tr("%(tool)s doesn't run on this box (%(why)s).")) % {"tool": _i18n.trv(spec.subject), "why": e.strerror}) from None
    if not all(word in (o.stdout + o.stderr).lower() for o, (_, word) in zip(outs, spec.probes)):
        shutil.rmtree(staging, ignore_errors=True)
        raise _core.RommError((_i18n.tr("%s don't run on this box.") if are else
                               _i18n.tr("%s doesn't run on this box.")) % _i18n.trv(spec.subject))
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(root, dest)
    shutil.rmtree(staging, ignore_errors=True)
    _core.log("%s %s installed (%s)" % (spec.slug, spec.pin["version"], spec.built_from))
    # the version before (an upgrade) stays until the conversion worker removes it holding its lock
    # (rb_chd._drop_old_tools): a conversion may be using it right now
    return spec.installed()


# ---------------------------------------------------------- Xbox 360 -> .zar (ZArchive)

# xenia-canary (Batocera 43.1, x86_64 only) opens a ".zar": a ZArchive of the
# disc's files. Made with two small tools RomM-o-Cera downloads when the setting
# is turned on (like dolphin-tool): extract-xiso (game partition -> folder) and
# zarchive (folder -> .zar), built by tools/xbox360-tools/ and published as their
# own GitHub release with their licenses and exact source. Neither tool's exit
# code is enough on its own: extract-xiso exits 0 on a cut-short image and
# zarchive never checks its archive's SHA-256, so the worker checks both itself.
_X360_BASE = "https://github.com/fraygox/romm-o-cera/releases/download/xbox360-tools-2610a/"
X360_TOOLS_ALL = {          # per CPU (Batocera has no Xbox 360 off x86_64)
    "x86_64": {"url": _X360_BASE + "xbox360-tools-2610a-x86_64.tar.gz",
               "sha256": "b5b63fd0fd7b13a69b2c75c51059810df4bf89cda70cd711f0a4a267967bdd8f", "size": 757610},
}
X360_TOOLS = dict({"version": "2610a", "extract_xiso": "3f5b62cfe68f000b0e3c8a30104973f3a297948e",
                   "zarchive": "b467f7aa342895e66a1a003377ed63b3c1be3de3"},
                  **X360_TOOLS_ALL.get(_machine(), {"url": "", "sha256": "", "size": 0}))
ZAR_SYSTEMS = {"xbox360"}
ZAR_MAGIC, ZAR_VERSION = 0x169f52d6, 0x61bf3a01


def x360_tools():
    """(extract-xiso, zarchive) paths when both are installed, else None."""
    return tool_paths(TOOL_X360)


def zar_supported():
    return _machine() in X360_TOOLS_ALL


TOOL_X360 = ToolSpec(
    "zar", "xbox360-tools", _i18n.N_("Xbox 360 tools"), _i18n.N_("The Xbox 360 tools"), X360_TOOLS, ("extract-xiso", "zarchive"),
    ((("-h",), "extract-xiso"), ((), "zarchive")), "X360",
    "extract-xiso %s, zarchive %s" % (X360_TOOLS["extract_xiso"][:7], X360_TOOLS["zarchive"][:7]),
    {"cpu": _i18n.N_("Xbox 360 emulation on Batocera is x86_64 only"), "on": _i18n.N_("Smaller files xenia-canary opens directly"),
     "missing": _i18n.N_("{A} downloads them again"), "off": _i18n.N_("Turning it on downloads two small tools once")},
    lambda: zar_supported(), lambda: x360_tools(), _i18n.N_("Xbox 360 to .zar"))


# ---------------------------------------------------------- Wii U -> .wux, .wua (ZArchive)

# Cemu (Batocera 43.1: x86_64; master: aarch64 too) opens a ".wux" (a .wud with
# each distinct 32 KB sector stored once; wuatool wux writes it, no keys) and a
# ".wua": a ZArchive of the game partition of a Wii U disc. wuatool reads the disc
# with Cemu's own disc code and writes the archive with the ZArchive commit Cemu
# reads it with, then reads both back and compares every file. Built by tools/wiiu-tools/ (x86_64, and
# aarch64 for plain ARMv8) and published as its own GitHub release with its
# licenses and exact source. Disc keys are the user's (romm/wiiu.py).
_WIIU_BASE = "https://github.com/fraygox/romm-o-cera/releases/download/wiiu-tools-2610b/"
WIIU_TOOLS_ALL = {          # per CPU: the archive RomM-o-Cera downloads, and its pinned SHA-256
    "x86_64": {"url": _WIIU_BASE + "wiiu-tools-2610b-x86_64.tar.gz",
               "sha256": "8ab94774249cf8845430d1ac96d60b57ee9a7bf6a903a0f5d688cf29b7e12c3f", "size": 2702842},
    "aarch64": {"url": _WIIU_BASE + "wiiu-tools-2610b-aarch64.tar.gz",
                "sha256": "9e473a291414f1d4daef76d576ef1aaf65d1c6e941ce427e60dc9b9d20611ba9", "size": 2522697},
}
WIIU_TOOLS = dict({"version": "2610b", "cemu": "b9b46ecb65e2eb1c15793380048309df73d2084e",
                   "zarchive": "d2c717730092c7bf8cbb033b12fd4001b7c4d932"},
                  **WIIU_TOOLS_ALL.get(_machine(), {"url": "", "sha256": "", "size": 0}))
WUA_SYSTEMS = {"wiiu"}


def wuatool_path():
    """The installed wuatool, or None."""
    p = tool_paths(TOOL_WIIU)
    return p[0] if p else None


def wua_supported():
    return _machine() in WIIU_TOOLS_ALL


TOOL_WIIU = ToolSpec(
    "wua", "wiiu-tools", "wuatool", "wuatool", WIIU_TOOLS, ("wuatool",), ((("--version",), "wuatool"),), "WIIU",
    "Cemu %s, zarchive %s" % (WIIU_TOOLS["cemu"][:7], WIIU_TOOLS["zarchive"][:7]),
    {"cpu": _i18n.N_("wuatool is built for x86_64 and 64-bit ARM only"), "on": _i18n.N_("Smaller files Cemu opens directly"),
     "missing": _i18n.N_("{A} downloads wuatool (once, about 2 MB)"), "off": _i18n.N_("Turning it on downloads wuatool once")},
    lambda: wua_supported(), lambda: wuatool_path(), _i18n.N_("Wii U compression"))


# ---------------------------------------------------------- PS4 packages -> game folders (Orbis)

# Orbis (github.com/Antti/orbis, MIT or Apache-2.0) is somebody else's program: it's neither in
# RomM-o-Cera nor on its releases. Turning on Unpack PS4 packages downloads this one version from
# Orbis's own GitHub page, checked by SHA-256. Never mirror it: it holds the keys packages are opened
# with, and none of those are ours to hand out. A newer version: check its command line still says
# what rb_chd.convert_ps4pkg reads, then change the three values.
_ORBIS_BASE = "https://github.com/Antti/orbis/releases/download/v0.6.0/orbis-cli-0.6.0-linux-"
ORBIS_ALL = {
    "x86_64": {"url": _ORBIS_BASE + "x86_64.AppImage",
               "sha256": "698328815d4ffc3395bb4364b65095598c06bef34d900ac4bfe5b30fd77efbdd", "size": 2271736},
    "aarch64": {"url": _ORBIS_BASE + "aarch64.AppImage", "sha256": "d35a44fdd77a0ac3fa90871addb7d6ff03c0f9b62a6a8357a26dfd7f74a370f2", "size": 2193928},
}
ORBIS = dict({"version": "0.6.0"}, **ORBIS_ALL.get(_machine(), {"url": "", "sha256": "", "size": 0}))


def orbis_path():
    """The installed orbis, or None."""
    p = tool_paths(TOOL_ORBIS)
    return p[0] if p else None


def orbis_supported():
    return _machine() in ORBIS_ALL and os.path.exists(_ps4.SHADPS4_BIN)


TOOL_ORBIS = ToolSpec(
    "ps4_pkg", "orbis", "Orbis", "Orbis", ORBIS, ("orbis",), ((("--version",), "orbis"),), "ORBIS",
    "Orbis's own v%s release" % ORBIS["version"],
    {"cpu": _i18n.N_("Orbis is made for x86_64 and 64-bit ARM only"), "on": _i18n.N_("Packages become games shadPS4 can start"),
     "missing": _i18n.N_("{A} downloads Orbis again"), "off": _i18n.N_("Turning it on downloads Orbis, a separate project")},
    lambda: orbis_supported(), lambda: orbis_path(), _i18n.N_("PS4 packages"),
    appimage={"usr/bin/orbis": "orbis", "usr/share/licenses/orbis/LICENSE-MIT": "LICENSE-MIT",
              "usr/share/licenses/orbis/LICENSE-APACHE": "LICENSE-APACHE"},
    unfit=lambda: "" if os.path.exists(_ps4.SHADPS4_BIN) else _i18n.tr("shadPS4 isn't on this box"))
