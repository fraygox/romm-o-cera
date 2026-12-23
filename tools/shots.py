#!/usr/bin/env python3
"""Screenshot harness: every screen and dialog, in every control style.

  python tools/shots.py OUT_DIR [--styles xbox,playstation,nintendo,kb] [--scenes home,settings,...]

Runs the app headless against tools/mock_romm.py (fake library) and
tests/fake_es.py (fake EmulationStation API) on a throwaway data/roms tree,
then writes OUT_DIR/<style>/<scene>.png and OUT_DIR/index.html (a contact
sheet). No box, no RomM, no display needed. Also checks every hint token is
one the glyph helper knows (exit code 1 otherwise) — controls are never
hand-drawn.
"""
import argparse
import html
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--styles", default="xbox,playstation,nintendo,kb")
ap.add_argument("--scenes", default="")
ap.add_argument("--theme", default="default", help="colour theme (rommbrowser THEMES key), e.g. xbox_oled")
ap.add_argument("--readme", action="store_true",
                help="also copy the README set (Xbox style) into screenshots/ next to the app")
ap.add_argument("--fixed-wait", action="store_true",
                help="old pacing: always wait the full 50 frames per scene instead of drawing as soon as "
                     "the app's background work has settled (which gives up after 200)")
ap.add_argument("--gpu", action="store_true",
                help="draw every scene through the GPU canvas too (rbui/gpu.py, on SDL's software renderer) and "
                     "compare: a scene that looks different fails, its GPU version saved as <scene>.gpu.png")
args = ap.parse_args()

work = tempfile.mkdtemp(prefix="rb-shots-")
os.environ["ROMM_BROWSER_DATA"] = os.path.join(work, "data")
os.environ["ROMM_BROWSER_ROMS"] = os.path.join(work, "roms")
os.environ["ROMM_BROWSER_TOOLS"] = os.path.join(work, "tools")
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "tests"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


port = free_port()
mock = subprocess.Popen([sys.executable, os.path.join(APP, "tools", "mock_romm.py"), "--port", str(port),
                         "--rate-mb", "400", "--collections", "150"] + os.environ.get("ROMM_SHOTS_MOCK", "").split(),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL)
os.environ["ROMM_URL"] = "http://127.0.0.1:%d" % port
os.environ["ROMM_TOKEN"] = "demo"
os.environ["ROMM_BROWSER_GITHUB_API"] = os.environ["ROMM_URL"]     # What's new reads the mock's release notes

import pygame  # noqa: E402
import requests  # noqa: E402
import rommlib  # noqa: E402
from fake_es import FakeES  # noqa: E402
import uifacade  # noqa: E402  (tests/uifacade.py)

# Text a scene makes up in the app's place (a message a worker or a check wrote, a gallery's
# labels): through tr(), so it's in the player's language where the app has the same words, and the
# audit language (ROMM_BROWSER_LANG=xx) lists only what the app itself draws untranslated.
T, TN = rommlib.tr, rommlib.trn

for _ in range(100):
    try:
        if requests.get(os.environ["ROMM_URL"] + "/api/platforms", timeout=1).ok:
            break
    except requests.RequestException:
        time.sleep(0.1)

# ---- a small box: games, media, leftovers, a cut-short disc
R = rommlib.ROMS_ROOT


def mk(rel, size):
    p = os.path.join(R, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.truncate(size)


MB = 1 << 20
mk("psx/Copper Lighthouse (USA)/Copper Lighthouse (USA) (Disc 1).chd", 520 * MB)
mk("psx/Cobalt Comet Rally (USA).chd", 380 * MB)
mk("psx/images/crash.png", 40 * MB)
mk("ps2/Velvet Heron Racing (USA).iso", 4000 * MB)
mk("gba/Apotris (World).gba", 4 * MB)
for _t in ("Mossy Kite Quest (USA)", "Saffron Ferry Derby (Europe)"):        # uncompressed cue/bin: Compress screens
    mk("psx/%s/%s.bin" % (_t, _t), 460 * MB if "Quest" in _t else 610 * MB)
    with open(os.path.join(R, "psx", _t, _t + ".cue"), "w") as _f:
        _f.write('FILE "%s.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n' % _t)
    for _p in ("%s.bin" % _t, "%s.cue" % _t):            # an hour old: not "still being written"
        os.utime(os.path.join(R, "psx", _t, _p), (time.time() - 3600,) * 2)
mk("psx/Gone (USA).zip.part", 120 * MB)
mk("psx/Cobalt Comet Rally (USA).7z", 300 * MB)                          # a copy of a game already here as CHD
os.makedirs(os.path.join(R, "psx", "Empty Game"), exist_ok=True)
es = FakeES(R, {"psx": {".chd", ".cue", ".m3u"}, "ps2": {".iso", ".chd"}, "gba": {".gba", ".zip"},
                "gb": {".gb", ".zip"}, "nes": {".nes", ".zip"}, "switch": {".nsp", ".nsz", ".xci"}})
es.mem["psx"][os.path.join(R, "psx/Cobalt Comet Rally (USA).chd")].update(lastplayed="20261003T200000", playcount="4")
rommlib.ES_API = es.url

rb = uifacade.load(APP, "rb")             # rommbrowser.pygame, every UI name readable as rb.X
_real_statvfs = os.statvfs


def _fixed_statvfs(path):
    """The same disk in every run (1.8 TB, 644 GB free): screenshots don't drift with the host's disk."""
    st = _real_statvfs(path)
    frsize = 4096
    return os.statvfs_result((frsize, frsize, 1800 * 10 ** 9 // frsize, 644 * 10 ** 9 // frsize,
                              644 * 10 ** 9 // frsize, st.f_files, st.f_ffree, st.f_favail, st.f_flag,
                              st.f_namemax))


os.statvfs = _fixed_statvfs
rommlib.display_url = lambda url, **k: "romm.example.com"     # not the mock's 127.0.0.1:<port>
pygame.init()
app = rb.App(None, headless=True)
app.ONBOX_REST = 0                       # every screen that counts looks at the box again (no rest between looks)
app.cfg["theme"] = rb.apply_theme(args.theme)
app.downloader.hold = True               # scenes fake their own jobs; nothing really downloads
_rom = app.api.rom

import settle  # noqa: E402  (tools/settle.py)
settled = settle.install(app)            # scenes are drawn once background loads have landed


def _rom_with_members(rid):
    """The mock's generated disc zips list no members; real RomM usually does.
    Give PlayStation ones a cue + bin so the detail panel shows its Format row."""
    d = _rom(rid)
    for f in d.get("files") or []:
        if d.get("platform_id") == 6 and f["file_name"].endswith(".zip") and not f.get("archive_members"):
            stem = f["file_name"][:-4]
            f["archive_members"] = [{"name": stem + ".cue", "size": 120},
                                    {"name": stem + ".bin", "size": int(f["file_size_bytes"] * 1.6)}]
    return d


app.api.rom = _rom_with_members
VERSIONS = (("translation", "French v1.2"), ("hack", "Hard Mode v2.0"))       # invented


def game_versions(page=True, then=None, many=0):
    """The featured homebrew as RomM gives a game kept in a folder with a translation and a hack of it: its page
    (then: the buttons pressed on it, one at a time once settled), or its row in the list."""
    rom = app.api.user_list("playing")["items"][0]
    rid = rom["id"]
    vs = VERSIONS + tuple(("hack", "Level Pack %d" % (i + 1)) for i in range(many))

    def get(i):
        if i < 0:
            return next(r for r in rommlib.inner_versions(get(rid)) if r["id"] == i)
        d = _rom_with_members(i)
        if i != rid:
            return d
        top, own, size = "roms/nes/" + d["fs_name_no_ext"], d["fs_name_no_ext"] + ".zip", rom["fs_size_bytes"]
        files = [("game", own, size)] + [(c, "%s/%s.zip" % (c, n), size + 9000 * (k + 1)) for k, (c, n) in enumerate(vs)]
        return dict(d, full_path=top, fs_size_bytes=sum(f[2] for f in files), files=[
            {"id": 900000 + k, "rom_id": rid, "file_name": os.path.basename(p), "file_size_bytes": s, "category": c,
             "full_path": "%s/%s" % (top, p)} for k, (c, p, s) in enumerate(files)])
    app.api.rom = get
    app.details.clear()
    gl = show_list(app.platform_by_id[rom["platform_id"]])
    app.push(gl)
    if page:
        app.push(rb.GameScreen(app, rom, source=gl))
        if then:
            setattr(app, "_after", then)
    else:                                 # its row, wherever A to Z puts it (its page loads as for a jump)
        allr = app.api.roms(platform_ids=[rom["platform_id"]], limit=5000)["items"]
        at = next(i for i, r in enumerate(allr) if r["id"] == rid)

        def pick():
            gl.sel, gl.scroll = at, max(0, at - 2)
            gl.wants_page(at)
        app._after = pick
LATER = time.time() + 10 ** 9            # fake queued jobs "retry" far in the future: the worker skips them
J = rommlib.Job


def fake_jobs():
    pools = {}

    def real(system):
        """The mock library's next game on system's platform (its cover and screenshots show), or None."""
        if system not in pools:
            plat = next((p for p in app.platforms if p["_system"] == system), None)
            pools[system] = list(app.api.roms(platform_ids=[plat["id"]], limit=12)["items"]) if plat else []
        return dict(pools[system].pop(0)) if pools[system] else None

    def job(name, system, state, **kw):
        rec = real(system)
        size = kw.pop("size", None)
        if rec:                                     # (Activity's rows and hero: a game from the mock library)
            if size:
                rec["fs_size_bytes"] = size
            j = J(rec, system)
            if state == J.DONE:                     # on the box, as a finished download is
                f = os.path.join(R, system, (rec.get("fs_name_no_ext") or rec["name"]) + ".chd")
                mk(os.path.relpath(f, R), 2 * MB)
                app.library.mark(rec, system, [f])
        else:
            j = J({"id": abs(hash(name)) % 100000, "name": name, "fs_name": name + ".zip",
                   "fs_size_bytes": size or 700 * MB}, system)
        j.state = state
        for k, v in kw.items():
            setattr(j, k, v)
        return j
    return [
        job("Quill Archive Tactics (USA) (Disc 1)", "psx", J.DOWNLOADING, done_bytes=420 * MB, speed=38 * MB,
            total_bytes=700 * MB),
        job("Velvet Heron Racing (USA)", "ps2", J.EXTRACTING, message=""),
        job("Russet Badger Party (USA)", "psx", J.EXTRACTING, message=T("Waiting to unpack"), unpack_wait=True),
        job("Juniper Glacier Chronicles (USA) (Disc 1)", "psx", J.QUEUED, short_space=3 << 30, retry_at=LATER,
            message=T("Waiting for space")),
        job("Pebble Otter (Europe)", "psx", J.QUEUED, retry_at=LATER),
        job("Cobalt Comet Rally (USA)", "psx", J.DONE, verified=True, message=T("Ready to play, checksum OK")),
        job("Flaky Cart (USA)", "gba", J.FAILED, message=T("Checksum doesn't match RomM after 2 tries")),
    ]


def fake_conversions():
    import json as _j
    rommlib.hold_conversions(False)
    q = rommlib.CHD_QUEUE_DIR
    os.makedirs(q, exist_ok=True)
    mk("psx/Juniper Glacier Chronicles (USA) (Disc 1).cue", 2 * MB)
    mk("gamecube/Tidal Caravan (USA).iso", 1400 * MB)
    for n, t in (("1-run.json", {"system": "psx", "mode": "createcd",
                                 "sources": [os.path.join(R, "psx/Juniper Glacier Chronicles (USA) (Disc 1).cue")]}),
                 ("2-next.json", {"system": "gamecube", "mode": "rvz",
                                  "sources": [os.path.join(R, "gamecube/Tidal Caravan (USA).iso")]})):
        with open(os.path.join(q, n), "w") as f:
            _j.dump(t, f)
    with open(os.path.join(rommlib.DATA_DIR, "chd-current.json"), "w") as f:
        _j.dump({"task": "1-run.json", "since": time.time() - 90, "file": "Juniper Glacier Chronicles (USA) (Disc 1).cue",
                 "step": "Converting", "pct": 42.0}, f)
    with open(os.path.join(rommlib.DATA_DIR, "chd-results.jsonl"), "w") as f:
        f.write(_j.dumps({"time": time.time() - 600, "task": "0-a.json", "result": "ok",
                          "message": "OK Indigo Pagoda 2 (USA).cue -> Indigo Pagoda 2 (USA).chd (0.43 GB -> 0.21 GB)",
                          "sources": ["Indigo Pagoda 2 (USA).cue"], "mode": "createcd"}) + "\n")
        f.write(_j.dumps({"time": time.time() - 300, "task": "0-b.json", "result": "failed",
                          "message": "Misplaced.iso: " + T("not a GameCube/Wii disc image (dolphin-tool verify failed)"),
                          "sources": ["Misplaced.iso"], "mode": "rvz", "retry": {"mode": "rvz"}}) + "\n")


def conversions_waiting_for_room():
    """A conversion the worker can't start for lack of space (it waits for room), a
    download waiting for space too: what Activity and Conversions say then."""
    import json as _j
    no_conversions()
    os.makedirs(rommlib.CHD_QUEUE_DIR, exist_ok=True)
    src = os.path.join(R, "psx/Juniper Glacier Chronicles (USA) (Disc 1).cue")
    mk("psx/Juniper Glacier Chronicles (USA) (Disc 1).cue", 66 * MB)
    with open(os.path.join(rommlib.CHD_QUEUE_DIR, "1-wait.json"), "w") as f:
        _j.dump({"system": "psx", "mode": "createcd", "sources": [src]}, f)
    with open(os.path.join(rommlib.DATA_DIR, "chd-results.jsonl"), "w") as f:
        f.write(_j.dumps({"time": time.time() - 600, "task": "0-a.json", "result": "ok", "mode": "createcd",
                          "sources": ["Indigo Pagoda 2 (USA).cue"], "in_size": 430 * MB, "out_size": 210 * MB}) + "\n")
        f.write(_j.dumps({"time": time.time() - 60, "task": "1-wait.json", "result": "waiting", "mode": "createcd",
                          "message": "WAIT for space Juniper Glacier Chronicles (USA) (Disc 1).cue (needs ~66.1 MB, "
                                     "5.0 GB free, keeping 5.0 GB free)", "sources": [src]}) + "\n")
    j = J({"id": 4242, "name": "Pebble Otter (Europe)", "fs_name": "Pebble Otter (Europe).zip",
           "fs_size_bytes": 80 * MB}, "psx")
    j.state, j.short_space, j.retry_at, j.message = J.QUEUED, 86 * MB, LATER, "Waiting for space"
    app.downloader.jobs.__init__([j])
    app.downloader.hold = False


def no_conversions():
    """Nothing queued, running or finished: the empty Activity screen."""
    import shutil as _sh
    _sh.rmtree(rommlib.CHD_QUEUE_DIR, ignore_errors=True)
    rommlib.hold_conversions(False)
    for n in ("chd-current.json", "chd-results.jsonl"):
        try:
            os.remove(os.path.join(rommlib.DATA_DIR, n))
        except OSError:
            pass


def no_audit():
    try:
        os.remove(rommlib.audit_path())
    except OSError:
        pass


def fake_audit():
    """A finished quick check with one damaged and one differing game."""
    stem = os.path.join(R, "psx/Copper Lighthouse (USA)/Copper Lighthouse (USA) (Disc 1).chd")
    rommlib.save_audit([
        {"system": "psx", "path": stem, "severity": "damaged",
         "rom": {"id": 901, "name": "Copper Lighthouse (USA) (Disc 1)", "fs_name": "Copper Lighthouse (USA) (Disc 1).zip",
                 "fs_name_no_ext": "Copper Lighthouse (USA) (Disc 1)", "platform_id": 7},
         "problem": T("Disc image cut short: boot files missing")},
        {"system": "psx", "path": os.path.join(R, "psx/Cobalt Comet Rally (USA).chd"), "severity": "differs", "rom": None,
         "problem": T("Smaller than RomM's copy (a trimmed image?)")}],
        {"checked": 412, "matched": 398, "unmatched": 14,
         "unmatched_names": ["psx/Pebble Otter (My hack).chd", "gba/Kettle Derby (Homebrew).gba",
                             "nes/Marble Teapot (Homebrew).nes"]}, False)
    with open(rommlib.audit_path()) as f:              # a fixed time: screenshots don't change by the minute
        d = json.load(f)
    d["time"] = 1791057600                             # 2026-10-03 20:00 UTC
    rommlib.atomic_write_json(rommlib.audit_path(), d)


def fake_unseen():
    """Files ES can't see: zips in a system that doesn't take .zip, a GameCube/Wii
    image in n64/, a file no system lists (the Downloader's es map plays es_systems.cfg)."""
    disc = {".gcm", ".iso", ".gcz", ".ciso", ".wbfs", ".rvz", ".m3u"}
    app.downloader.es = {"psx": {".chd", ".cue", ".m3u"}, "ps2": {".iso", ".chd"}, "gba": {".gba", ".zip"},
                         "n64": {".z64", ".n64", ".v64", ".zip", ".7z"}, "gamecube": disc, "wii": set(disc)}
    mk("ps2/Kettle Derby (Homebrew).zip", 1900 * MB)
    mk("ps2/Nimbus Terrace (Homebrew).7z", 2600 * MB)
    mk("n64/Marble Teapot (Homebrew).rvz", 1100 * MB)
    mk("n64/Fennel Demo (Homebrew).z64", 8 * MB)
    mk("psx/Notes.xyz", 1 * MB)


ENC3DS = os.path.join(R, "3ds", "Brass Windmill (Encrypted).3ds")


def encrypted_3ds():
    """A 3DS dump Z3DS can't pack (its NCCH says encrypted): Compress lists it as can't convert.
    reset() removes it, so it shows up in the Compress scenes only."""
    os.makedirs(os.path.dirname(ENC3DS), exist_ok=True)
    h = bytearray(0x200)
    h[0x100:0x104] = b"NCCH"
    with open(ENC3DS, "wb") as f:
        f.write(bytes(h))
        f.truncate(1800 * MB)


def paused_cancel():
    """The cancel prompt of a paused download (deletes the partial file)."""
    jobs = fake_jobs()
    j = jobs[4]
    j.state, j.done_bytes = J.PAUSED, 230 * MB
    app.downloader.jobs.__init__(jobs)
    app.downloader.hold = False
    app.push(rb.DownloadsScreen(app))
    app.stack[-1].confirm_cancel(j)


CART_EXT = {"gb": ".gb", "gbc": ".gbc", "nes": ".nes", "gba": ".gba", "snes": ".sfc", "megadrive": ".md",
            "n64": ".z64", "mastersystem": ".sms", "pcengine": ".pce", "zxspectrum": ".tzx"}


def install_some(plat=None):
    """A few games from the mock library 'on the box' (files + install records): PlayStation
    ones as the app's CHDs, or a cartridge platform's as cart files."""
    lib = app.library
    plat = plat or first_platform()
    sy = plat["_system"]
    for r in app.api.roms(platform_ids=[plat["id"]], limit=6)["items"][:4]:
        p = os.path.join(R, sy, r["fs_name_no_ext"] + CART_EXT.get(sy, ".chd"))
        mk(os.path.relpath(p, R), int(r.get("fs_size_bytes") or 300 * MB) // (1 if sy in CART_EXT else 2))
        lib.mark(r, sy, [p])
    return r


def elsewhere_some():
    """Games the app didn't download, copied over by hand: under RomM's file name, under another of the same
    game, and one RomM doesn't have. (EmulationStation lists only these, till elsewhere_restore.)"""
    plat = next(p for p in app.platforms if p["_system"] == "gba")
    stems = [r["fs_name_no_ext"] for r in app.api.roms(platform_ids=[plat["id"]], limit=60)["items"]
             if rommlib.strip_tags(r["fs_name_no_ext"]) and "Apotris" not in r["fs_name"]][:5]
    stems[1] = rommlib.strip_tags(stems[1]).title() + " (Rev 9)"
    if ES_LISTS:
        return
    ES_LISTS.append(es.mem)
    es.mem = {"gba": {}}
    for i, stem in enumerate(stems + ["My Own Homebrew"]):
        mk("gba/%s.gba" % stem, (32 >> i) * MB)
        es.mem["gba"][os.path.join(R, "gba", stem + ".gba")] = {}


ES_LISTS = []                      # what the fake EmulationStation lists in every other scene


def elsewhere_restore():
    if ES_LISTS:
        for p in es.mem["gba"]:
            if os.path.exists(p):
                os.remove(p)
        es.mem = ES_LISTS.pop()
        app.found.forget()


def elsewhere_differs():
    g = dict(app.stack[-1].items[0])
    rom = app.found.ask(g)[0]
    app.modal = rb.DownloadConfirm(app, app.api.rom(rom["id"]), replace=g["files"], pins=rommlib.pin_files(g["files"]),
                                   lead="Compared with RomM's copy, this one differs (RomM's copy is another size).")


def delete_with_media():
    """Delete from this box for a game the app downloaded: its art and video go too, and the
    owner's own playlist naming it is named (and kept)."""
    plat = first_platform()
    r = install_some(plat)
    sy = plat["_system"]
    stem = r["fs_name_no_ext"]
    for k in ("image", "thumb", "marquee"):
        mk("%s/images/%s-%s.png" % (sy, stem, k), 300 * 1024)
    mk("%s/videos/%s-video.mp4" % (sy, stem), 3 * MB)
    with open(os.path.join(R, sy, "%s (My playlist).m3u" % stem.split(" (")[0]), "w") as f:
        f.write(stem + CART_EXT.get(sy, ".chd") + "\n")
    app.push(show_list(plat))
    app.modal = rb.ManageMenu(app, r)
    app._after = lambda: [app.dispatch(k) for k in ("down", "ok")]


def compare_box():
    """Games for Compare with RomM: the app's compressed installs, one RomM changed since, one
    copied over by hand that matches, one at another size, and the homebrew already here."""
    lib = app.library
    roms = app.api.roms(platform_ids=[first_platform()["id"]], limit=10)["items"]
    install_some()
    changed = roms[4]
    p = os.path.join(R, "psx", changed["fs_name_no_ext"] + ".chd")
    mk(os.path.relpath(p, R), 300 * MB)
    lib.mark(dict(changed, fs_size_bytes=(changed.get("fs_size_bytes") or 0) + 1, sha1_hash="0" * 40), "psx", [p])
    mk("psx/" + roms[5]["fs_name"], int(roms[5].get("fs_size_bytes") or 1))
    mk("psx/" + roms[6]["fs_name"], int(roms[6].get("fs_size_bytes") or 1) + 4096)


def compare_collection():
    """A collection with games on the box: a homebrew one, eight of its cartridge games put here
    (else one with games compare_box put on the box)."""
    here = {str(k) for k in app.library.snapshot()}
    for c in app.api.collections():
        if "Homebrew" not in c["name"]:
            continue
        put = 0
        for r in app.api.roms_all(collection=("collection_id", c["id"])):
            plat = app.platform_by_id.get(r.get("platform_id"))
            sy = plat and plat["_system"]
            if sy in CART_EXT and put < 8:
                p = os.path.join(R, sy, r["fs_name_no_ext"] + CART_EXT[sy])
                mk(os.path.relpath(p, R), int(r.get("fs_size_bytes") or MB))
                app.library.mark(r, sy, [p])
                put += 1
        if put:
            return {"name": c["name"], "tag": "", "group": "Your collections", "count": c["rom_count"],
                    "full": c["name"], "param": "collection_id", "id": c["id"]}
    for c in app.api.collections():
        ids = {str(r["id"]) for r in app.api.roms_all(collection=("collection_id", c["id"]))}
        if ids & here:
            return {"name": c["name"], "tag": "", "group": "Your collections", "count": c["rom_count"],
                    "full": c["name"], "param": "collection_id", "id": c["id"]}
    return collection_item()


def compare_at(filt="all", sel=0, collection=False, wait=False, theme_key=None):
    """Compare with RomM on PlayStation (or a collection), a filter and row chosen."""
    compare_box()
    if theme_key:
        rb.apply_theme(theme_key)
    if collection:
        it = compare_collection()
        sc = rb.CompareScreen(app, it["full"], collection=it)
    else:
        sc = rb.CompareScreen(app, "PlayStation", platform=first_platform())
    app.push(sc)

    def after():
        if wait:
            sc.result = None
            return
        sc.filt = filt
        sc.sel = min(sel, max(0, len(sc.listed()) - 1))
    app._after = after


def whats_new(theme_key=None, prev="0.8.2"):
    if theme_key:
        rb.apply_theme(theme_key)
    app.push(rb.WhatsNewScreen(app, rommlib.release_notes(), prev))


def install_backlog():
    """Three of the mock's backlog games on the box."""
    lib = app.library
    got = [r for r in app.api.user_list("backlog", limit=100)["items"] if app.system_for(r)]
    for r in got[:6:2]:
        sy = app.system_for(r)
        p = os.path.join(R, sy, r["fs_name_no_ext"] + ".chd")
        mk(os.path.relpath(p, R), int(r.get("fs_size_bytes") or 300 * MB) // 2)
        lib.mark(r, sy, [p])


def my_list(name, empty=False, failed=False):
    """One of your RomM lists (Now playing, Finished...) as Backlog's screen; empty: RomM has no game
    marked so; failed: RomM couldn't be reached (reset() puts the real listing back)."""
    if empty or failed:
        def user_list(*a, **k):
            if failed:
                raise rommlib.RommError("RomM error HTTP 503 on /api/roms")
            return {"items": [], "total": 0, "filtered": False}
        app.api.user_list = user_list
    app.push(rb.MyListScreen(app, name))


def game_night(players=0, here=False, rolls=4, scope=None, then=None):
    """Game night from Home after a few rolls (the same ones every run)."""
    import random
    random.seed(7)
    if here:
        install_some(show_platform())
    app.night_opts = {"players": players, "here": here}
    scr = rb.GameNightScreen(app, scope or rb.Scope.library(app))
    app.push(scr)

    def more():
        for _ in range(rolls - 1):
            rom, why, pool = rb.gamenight.roll(app, scr.scope, players, here, [r["id"] for r in scr.picks])
            if rom:
                scr.picks.append(rom)
                scr.rolls += 1
        scr.sel = max(0, len(scr.picks) - 1)
        if then:
            then()
    app._after = more


def search_ready(query="land", platform=None, pick=None, failed=None):
    sc = rb.SearchScreen(app, platform=platform)
    app.push(sc)
    sc.query = query
    sc.pending_at = time.time() - 1          # run the live search now
    if failed:                               # the look for matches failed: the error state
        sc.pending_at, sc.preview_error = None, failed
    if pick is not None:
        app._after = lambda: setattr(sc, "pick", pick)


def first_platform():
    return next(p for p in app.platforms if p["_system"] == "psx")


SHOW = "gb"          # game lists and pages: a platform full of real homebrew (tools/mock_assets)


def show_platform(system=SHOW):
    return next(p for p in app.platforms if p["_system"] == system)


def show_list(plat=None):
    plat = plat or show_platform()
    return rb.GameListScreen(app, plat.get("display_name") or plat["name"], platform=plat)


def collection_item():
    regular = app.api.collections()
    c = regular[0]
    return {"name": c["name"], "tag": "", "group": "Your collections", "count": c["rom_count"],
            "full": c["name"], "param": "collection_id", "id": c["id"]}


def a_rom():
    return app.api.roms(platform_ids=[show_platform()["id"]], limit=5)["items"][0]


def party_list(players=2, menu=False):
    """A game list with the party filter on (the menu open on it, with menu)."""
    app.player_counts = app.api.rom_filters().get("player_counts")
    gl = show_list(show_platform("nes"))
    gl.players = players
    gl.reset()
    app.push(gl)
    if menu:
        def opened():
            gl.action("x")
            app.modal.sel = next(i for i, e in enumerate(app.modal.entries) if e and e[0] == rommlib.tr("Players"))     # (as the menu says it)
        app._after = opened


def game_soundtrack(menu=False):
    """The page of a game RomM has a soundtrack for; menu: its Actions, offering it for the menu music."""
    g = app.api.music_all("games")[0]
    rom = app.api.rom(g["rom_id"])
    gl = show_list(app.platform_by_id[rom["platform_id"]])
    app.push(gl)
    app.push(rb.GameScreen(app, rom, source=gl))
    if menu:
        setattr(app, "_after", lambda: app.dispatch("x"))


def game_page(here=False, plain=False):
    """A game's page from its platform's list: the featured homebrew (your status, note, RA,
    manual, screenshots); here: on the box, played 3 days ago; plain: a game RomM knows little about."""
    if plain:
        gl = rb.GameListScreen(app, "PlayStation", platform=first_platform())
        rom = next(r for r in app.api.roms(platform_ids=[first_platform()["id"]], limit=100)["items"]
                   if not r.get("merged_screenshots") and app.rom_status(r)[0] != "installed")
    else:
        rom = app.api.user_list("playing")["items"][0]
        gl = show_list(app.platform_by_id[rom["platform_id"]])
    app.push(gl)
    if not here and app.rom_status(rom)[0] == "installed":     # an earlier scene put it here: the page is of a
        app.library.uninstall(rom, app.platform_by_id[rom["platform_id"]]["_system"])   # game not on the box
    if here:
        sy = app.platform_by_id[rom["platform_id"]]["_system"]
        p = os.path.join(R, sy, rom["fs_name_no_ext"] + CART_EXT.get(sy, ".chd"))
        mk(os.path.relpath(p, R), int(rom.get("fs_size_bytes") or 257 * MB))
        app.library.mark(rom, sy, [p])
        es.mem.setdefault(sy, {})[p] = {"playcount": "4", "lastplayed": time.strftime("%Y%m%dT%H%M%S",
                                                                       time.localtime(time.time() - 3 * 86400))}
        rommlib._PLAY.clear()
    app.push(rb.GameScreen(app, rom, source=gl))


def game_achievements(menu=False, sel=0):
    """The featured game's page with your RetroAchievements (3 of 8 in the mock); menu: its Actions
    (Achievements among them); otherwise its Achievements list with row sel focused."""
    game_page()

    def after():
        page = app.stack[-1]
        if menu:
            return app.dispatch("x")
        page.show_achievements(page.achievements(page.record()))
        app.stack[-1].sel = sel
    app._after = after


BRACES_GUIDE = ["CONTROLS", "", "+-----------+--------------------+", "| Button    | What it does       |",
                "+-----------+--------------------+", "| {A}       | Jump               |", "| {X}       | Dash               |",
                "| {START}   | Pause              |", "| {L} + {R} | Reset the room     |", "| { A }     | (not a button)     |",
                "+-----------+--------------------+", "", "Hold {A} then tap {X}: a long jump.  {  } and {foo} are just text."]


def game_walkthrough(top=0, menu=False, lines=None):
    """The featured game's walkthrough (an invented text guide in the mock) in the reader, from
    line top; menu: the page's Actions, Read walkthrough among them; lines: this text instead."""
    game_page()

    def after():
        page = app.stack[-1]
        if menu:
            return app.dispatch("x")
        w = rommlib.walkthroughs(page.record())[0]
        app.push(rb.ReaderScreen(app, w["name"], lines or app.api.walkthrough(w), source=page))
        app.stack[-1].top = app.stack[-1].clamp(top)
    app._after = after


def game_save(menu=False):
    """The featured game on the box with no save here while RomM holds two of yours: About says
    so; menu: its Actions, Bring my save from RomM among them."""
    rom = app.api.user_list("playing")["items"][0]
    for k in (1, 2):
        requests.post(app.api.base + "/mock/saves", timeout=10, json={"add": {
            "rom_id": rom["id"], "emulator": "fceumm", "file_name": rom["fs_name_no_ext"] + ".srm", "hex": "00" * 64 * k}})
    app.details.pop(rom["id"], None)
    game_page(here=True)
    after = [lambda: requests.post(app.api.base + "/mock/saves", timeout=10, json={"reset": True})]
    if menu:
        after.append(lambda: app.dispatch("x"))
    app._after = lambda: [f() for f in after]


PATCH_SCENE = []                         # game_patches' stand-in for the box's emulator, and the game it patched


def game_patches(show="page"):
    """The featured game on the box, with the two patches the mock RomM keeps for it (invented).
    show: "actions": its Actions before any is on, Patches among them ("actions-on": with one
    on, which the delete row counts); "ask": the question before
    one goes on ("ask-save": when the game has a save here); "page": About once one is on; "menu":
    the Patches menu then, with the way back."""
    rom = app.api.user_list("playing")["items"][0]
    app.details.pop(rom["id"], None)
    system = app.system_for(rom)
    save = os.path.join(R, system, rom["fs_name_no_ext"] + ".srm")       # (RetroArch told to keep saves beside the game)
    # all that patches_off() undoes, before anything below can fail: a scene that does must not
    # leave the next one's reset with half of it
    PATCH_SCENE[:] = [rommlib.box_emulator, rom, save]
    # (no Batocera here to say which core starts the system: the one a patch was checked with)
    rommlib.box_emulator = lambda system: rommlib.PATCH_SYSTEMS.get(system, (None, None))[:2]
    game_page(here=True)
    page = app.stack[-1]
    patches = rommlib.romm_patches(app.api.rom(rom["id"]))
    if show in ("page", "menu", "actions-on"):
        rommlib.apply_patch(app.api, app.library, rom, system, patches[1])
    if show == "ask-save":
        mk(os.path.relpath(save, R), 8192)

    def after():
        if show in ("actions", "actions-on"):
            app.dispatch("x")
        elif show in ("ask", "ask-save"):
            page.ask_patch(patches[1])
        elif show == "menu":
            page.open_patches(patches)
    app._after = after


def patches_off():
    """After a game_patches scene: the box says nothing about its emulators again, the patch is gone."""
    if PATCH_SCENE:
        rommlib.box_emulator, rom, save = PATCH_SCENE
        del PATCH_SCENE[:]
        if os.path.exists(save):
            os.remove(save)
        rommlib.remove_patch(app.library, rom, app.system_for(rom))


GAME_JOB = []                            # the game page's download states: the job a scene put in the queue


def game_page_job(state, tab=None, then=None):
    """The featured game's page while its download is in some state: "downloading", "queued"
    (two ahead), "paused", "failed", "unpacking"; tab: the tab shown; then: pressed once drawn."""
    rom = app.api.user_list("playing")["items"][0]
    app.library.update(lambda inst: inst.pop(str(rom["id"]), None))      # (an earlier scene put it on the box)
    gl = show_list(app.platform_by_id[rom["platform_id"]])
    app.push(gl)
    system = app.system_for(rom)
    jobs = []
    if state == "queued":
        for k in range(2):
            o = J({"id": 880000 + k, "name": "Lorem queued %d" % k, "fs_name": "x%d.zip" % k, "fs_size_bytes": MB}, system)
            o.state, o.retry_at = (J.DOWNLOADING if k == 0 else J.QUEUED), LATER
            jobs.append(o)
    j = J(rom, system)
    j.total_bytes = 128 * 1024
    if state == "downloading":
        j.state, j.done_bytes, j.speed, j.last_data = J.DOWNLOADING, 54 * 1024, 1024, time.time() + 10 ** 6
    elif state == "queued":
        j.state, j.retry_at = J.QUEUED, LATER
    elif state == "paused":
        j.state, j.done_bytes, j.user_paused = J.PAUSED, 54 * 1024, True
    elif state == "failed":
        j.state, j.message = J.FAILED, "RomM error HTTP 503 on the file: the server is busy."
    elif state == "unpacking":
        j.state, j.done_bytes = J.EXTRACTING, 128 * 1024
    jobs.append(j)
    GAME_JOB[:] = jobs
    app.downloader.jobs.extend(jobs)
    app.downloader.hold = False
    page = rb.GameScreen(app, rom, source=gl)
    if tab:
        page.tab = tab
    app.push(page)
    if then:
        app._after = then


def game_page_tab(tab, here=False, text=None):
    """The featured game's page on one of its tabs."""
    game_page(here=here)
    app.stack[-1].tab = tab


def shot_viewer(name=None, hints=True):
    """A game's screenshots full screen, opened from its page at its second one: name: the game
    (the featured one's are NES pixel art, blown up by whole pixels); hints: the strip at the foot,
    else faded away."""
    if name:
        plat = next(p for p in app.platforms if any(r["name"] == name for r in app.api.roms(
            platform_ids=[p["id"]], limit=200)["items"]))
        rom = next(r for r in app.api.roms(platform_ids=[plat["id"]], limit=200)["items"] if r["name"] == name)
        gl = show_list(plat)
        app.push(gl)
        app.push(rb.GameScreen(app, rom, source=gl))
    else:
        game_page()

    def after():
        page = app.stack[-1]
        page.shown = 1
        page.view_shots()
        v = app.stack[-1]
        v.seen = v.now() + (10 ** 6 if hints else -10 ** 6)
    app._after = after


def game_page_nosystem():
    """The page of a game on a platform no Batocera system takes: A does nothing, the state line says why."""
    plat = next(p for p in app.unmapped if p.get("fs_slug") == "switch")     # (no Switch in the harness's ES)
    rom = app.api.roms(platform_ids=[plat["id"]], limit=5)["items"][0]
    app.push(rb.GameScreen(app, rom))


def eden(state):
    """A Switch system run by Eden (state "found": its config doesn't list the update and DLC
    folder yet; "ready": it does), or none (None)."""
    d = os.path.join(work, "eden-%s" % state)
    os.makedirs(d, exist_ok=True)
    cfgs = os.path.join(d, "es_systems.cfg")
    with open(cfgs, "w") as f:
        f.write('<systemList><system><name>switch</name><path>%s/switch</path><extension>.nsp .nsz .xci</extension>'
                '<emulators><emulator name="%s"><cores><core>x</core></cores></emulator></emulators></system>'
                '</systemList>' % (R, "eden" if state else "other"))
    os.environ["ROMM_BROWSER_ES_SYSTEMS"] = cfgs
    ini = os.path.join(rommlib.USERDATA, "system", "configs", "eden", "qt-config.ini")
    os.makedirs(os.path.dirname(ini), exist_ok=True)
    with open(ini, "w") as f:
        f.write("[UI]\nPaths\\external_content_dirs\\size=%d\n%s" % (
            state == "ready", "Paths\\external_content_dirs\\1\\path=%s\n" % rommlib.extras_root()
            if state == "ready" else ""))
    app.eden_state(fresh=True)


def ps4_modules(then=None):
    """BIOS files on the PS4 row: shadPS4 is here, and RomM has a zip of system modules."""
    scr = rb.BiosScreen(app)
    app.push(scr)
    zips = [{"id": 1, "file_name": "system modules 11.00.zip", "file_size_bytes": 548 << 20, "md5_hash": "0" * 32}]
    what = {"file": "system modules"}
    row = {"system": "ps4", "name": "PlayStation 4", "required": ["system modules"], "fetched": {}, "here": True,
           "missing": [what], "offers": [(what, zips)],
           "ps4": {"folder": "/userdata/system/configs/shadps4/user/sys_modules", "count": 0, "state": "none",
                   "zip": None, "offer": zips}}

    def after():
        scr.items = [row] + [r for r in scr.items or [] if r["system"] != "ps4"]
        scr.sel = 0
        if then:
            then(scr)
    app._after = after


PS4_REAL = rommlib.orbis_supported, rommlib.not_unpacked
PS4_ROM = {"id": 990001, "name": "Lorem Loader", "fs_name": "Lorem Loader.pkg", "fs_name_no_ext": "Lorem Loader",
           "fs_size_bytes": 6 << 20, "platform_id": 1, "files": []}


def ps4_noted(*notes):
    """Finished PS4 downloads whose update and DLC went in, or stayed packed and why (Activity, Conversions)."""
    import json as _j
    no_conversions()
    jobs = []
    with open(os.path.join(rommlib.DATA_DIR, "chd-results.jsonl"), "w") as f:
        for n, note in enumerate(notes):
            j = J(dict(PS4_ROM, id=4300 + n), "ps4")
            j.state, j.message, j.chd_task, j.chd_mode = J.DONE, "Ready to play", "0-ps4-%d.json" % n, "ps4pkg"
            jobs.append(j)
            f.write(_j.dumps({"time": time.time() - 60 * n - 60, "task": j.chd_task, "result": "ok", "mode": "ps4pkg",
                              "message": "OK", "sources": ["Lorem %d.pkg" % n], "in_size": 12200 * MB,
                              "out_size": 12400 * MB, "note": note}) + "\n")
    app.downloader.jobs.__init__(jobs)
    rommlib.not_unpacked = lambda system, paths, cfg, state=None: None
    scr = rb.DownloadsScreen(app)
    scr.still_here, scr.chd_state = lambda j, now=None: True, lambda j: "done"
    app.push(scr)


def ps4_packages(why=None, confirm=False, system="ps4"):
    """Activity with a finished PS4 package that can't start (why), or the question Unpack PS4 packages asks.
    system="3ds": a 3DS .cia instead (why: what n3ds_not_playable says)."""
    rommlib.orbis_supported = lambda: True
    if confirm:
        s = settings_at("ps4pkg")
        app.push(s)
        s.action("ok")
        return
    rom = dict(PS4_ROM, fs_name="Lorem Loader.cia") if system == "3ds" else dict(PS4_ROM)
    j = rommlib.Job(rom, system)
    j.state, j.message, j.restored = rommlib.Job.DONE, "Downloaded, not playable: " + why, False
    j.done_bytes = j.total_bytes = 6 << 20
    app.downloader.jobs.append(j)
    rommlib.not_unpacked = lambda s, paths, cfg, state=None: why if s == system else None
    scr = rb.DownloadsScreen(app)
    scr.still_here = lambda j, now=None: True
    app.push(scr)


def switch_page(here=False, state="ready", extras_here=False, then=None):
    """The invented Switch game RomM keeps with its update and two DLC packs (tools/mock_romm.py):
    its page; here: on the box (extras_here: its update and DLC too); then: what to do once drawn."""
    eden(state)
    # (no Switch system in the harness's ES: listed for these scenes only, reset() takes it out)
    plat = next(p for p in app.platforms + app.unmapped if p.get("fs_slug") == "switch")
    plat["_system"] = "switch"
    if plat not in app.platforms:
        app.platforms.append(plat)
    app.platform_by_id[plat["id"]] = plat
    rom = app.api.roms(platform_ids=[plat["id"]], limit=5)["items"][0]
    # each scene starts from a box without it (an earlier one put it here: A would be Play now)
    shutil.rmtree(os.path.join(R, "switch"), ignore_errors=True)
    shutil.rmtree(rommlib.extras_root(), ignore_errors=True)
    app.library.update(lambda inst: inst.pop(str(rom["id"]), None))
    rommlib.remove_extras(rom)
    app.downloader.jobs = [j for j in app.downloader.jobs if j.rom["id"] != rom["id"]]
    gl = show_list(plat)
    app.push(gl)
    if here:
        p = os.path.join(R, "switch", rom["fs_name"], rom["fs_name"] + "[v0].nsp")
        mk(os.path.relpath(p, R), 14 * 1024 * MB)
        app.library.mark(rom, "switch", [os.path.dirname(p)], files=[p])
        if extras_here:
            d = app.api.rom(rom["id"])
            made = []
            for f in rommlib.romm_extra_files(d, "switch"):
                q = rommlib.extras_dest(rom, f)
                os.makedirs(os.path.dirname(q), exist_ok=True)
                with open(q, "wb") as fh:
                    fh.truncate(f["file_size_bytes"])
                made.append(q)
            rommlib.record_extras(rom, made)
    app.push(rb.GameScreen(app, rom, source=gl))
    if then:
        app._after = then


def settings_at(key, nth=0):
    """Settings with the cursor on a row (its section open), or on the nth "§" (the hub)."""
    s = rb.SettingsScreen(app)
    s.sel = [i for i, it in enumerate(s.items()) if it[0] == key][nth]
    return s


def picker_at(key, oled=False):
    """Settings, Theme's picker with the cursor on a theme (previewed, as moving there would)."""
    app.push(settings_at("theme"))
    p = rb.ThemePickerScreen(app)
    app.push(p)
    p.go(p.items.index(key))
    if oled:
        p.oled.add(key)
    p.preview()


def welcome_at(step=0, url="https://romm.", view="keys", code="", cert=None, field="url", pair="type"):
    w = rb.WelcomeScreen(app, step=step)
    w.pair_view = pair
    if pair == "scan":
        w.pairing_for = app.cfg["url"]
        fixed_pairing(w.pairing)
    w.url_kb.clear()
    w.url_kb.insert(url)
    w.code_kb.insert(code, notify=False)
    w.view, w.cert, w.field = view, cert, field
    if field == "token":
        w.token_kb.insert("rmm_" + "7f3a9c2e" * 3)
    app.push(w)


def custom_at(sel=0, **v):
    """Settings, Theme, Custom with these choices made (previewed, as making them would)."""
    s = rb.CustomThemeScreen(app)
    s.v.update(v)
    s.sel = sel
    s.preview()
    return s


class WidgetsGallery(rb.Screen):
    """Every rbui/widgets building block on one frame (the "widgets-gallery" scene)."""

    def __init__(self, app_):
        super().__init__(app_)
        install_some()
        self.roms = app_.api.roms(platform_ids=[first_platform()["id"]], limit=14)["items"]
        self.colls = [(c["name"], c.get("rom_count", 0)) for c in app_.api.collections()[:3]]
        self.shelf = rb.Shelf((90, 120), 12)
        self.cards = rb.Shelf((212, 104), 12)
        self.installed = next(r for r in self.roms if app_.rom_status(r)[0] == "installed")
        self.remote = next(r for r in self.roms if app_.rom_status(r)[0] != "installed")

    def crumbs(self):
        return [T("Widgets")]

    def draw(self, c):
        f, a, roms = self.f, self.app, self.roms
        x0, x1 = 48, 744
        rb.pill_row(c, f.body, [T(x) for x in ("Search", "Platforms", "Collections", "Downloads", "On this box", "Settings")],
                    x0, x1, 84, focus=1)
        rb.text(c, f.h3, T("Recently added"), (x0, 136), rb.TEXT)
        rb.text(c, f.small, TN("%s game", "%s games", len(roms)) % len(roms), (x1, 139), rb.FAINT, "topright")
        self.shelf.draw(c, a, roms, x0, x1, 166, sel=0)
        cards = [(name, roms[3 * i:3 * i + 4], n) for i, (name, n) in enumerate(self.colls)]
        self.cards.draw(c, a, cards, x0, x1, 306, sel=1, tile=lambda c_, it, r, on: rb.collection_card(
            c_, a, it[0], it[1], r, on, TN("%s game", "%s games", it[2]) % it[2]))
        rb.pill_row(c, f.small, ["%s · %d" % (T(x), n) for x, n in (("All", 12), ("Matches RomM", 8), ("Newer in RomM", 2),
                                                                    ("Not in RomM", 2))],
                    x0, x1, 426, active=1, dots=[None, rb.GREEN, rb.BLUE, rb.FAINT], h=32)
        for k, (col, title, parts) in enumerate((
                (rb.BLUE, T("Downloading %d%%, %s/s") % (42, "12.0 MB"), [(0.42, rb.BLUE)]),
                (rb.AMBER, T("Backlog: 6 fit now, 2 wait for space"), [(0.6, rb.ACCENT), (0.3, rb.AMBER)]))):
            r = pygame.Rect(x0, 472 + k * 64, x1 - x0, 58)
            rb.rrect(c, rb.PANEL, r, 12)
            rb.state_stripe(c, r, col)
            rb.cover_tile(c, a, roms[5 + k], (r.left + 16, r.top + 6, 34, 46), radius=4)
            rb.text(c, f.body, rb.rom_title(roms[5 + k]), (r.left + 62, r.top + 8), rb.TEXT, maxw=300)
            rb.text(c, f.small, title, (r.left + 62, r.top + 32), rb.FAINT, maxw=300)
            rb.meter(c, (r.right - 260, r.centery - 3, 240, 6), parts)
        y = 616
        x = rb.status_chip(c, f.small, T("Playing"), (x0, y + 12), anchor="midleft").right + 10
        x = rb.status_chip(c, f.small, T("On your backlog"), (x, y + 12), rb.AMBER, "midleft").right + 14
        x = rb.stars(c, 3, (x, y + 12)) + 14
        rb.tag(c, f.tiny, "roms/psx", (x, y + 12), "midleft")
        # the hero side: cover, facts, a dialog's choices
        rom = self.installed
        art = rb.cover(c, a, rom, (788, 84, 120, 160), fit=True)
        rb.focus_ring(c, art)
        tx, tw = 928, 1232 - 928
        rb.text(c, f.h2, rb.rom_title(rom), (tx, 84), rb.TEXT, maxw=tw)
        rb.text(c, f.small, "PlayStation · 1998 · Racing", (tx, 118), rb.DIM, maxw=tw)
        rb.facts(c, f, [(T("Size"), rb.human_size(rom.get("fs_size_bytes"))), (T("Format"), T("CHD (from CUE/BIN)")),
                        (T("Region"), "USA"), (T("Developer"), "Placeholder Soft"), (T("Players"), "1-2"),
                        (T("Released"), "1998"), (T("Genre"), "Racing, Arcade"), (T("Manual"), T("Included"))],
                 (tx, 148, tw, 112), cols=2, bg=rb.BG, slot="gallery-facts", strong=(T("Size"),))
        # a dialog's choices: its action (deleting: in red) and the way out
        ok = rb.dialog_choice(c, f, (788, 290, 280, 40), "A", T("Delete"), rb.RED)
        rb.dialog_choice(c, f, (ok.right + 16, 290, 1232 - ok.right - 16, 40), "B", T("Keep"), rb.DIM)
        ok = rb.dialog_choice(c, f, (788, 350, 280, 40), "A", T("Download"), rb.TEXT)
        rb.dialog_choice(c, f, (ok.right + 16, 350, 1232 - ok.right - 16, 40), "B", T("Back"), rb.DIM)
        rb.progress_bar(c, (788, 430, 1232 - 788, 8), 0.7, rb.GREEN)


def collections_box():
    """Some of a few collections' games on the box (files + install records), so the shelves
    show their green lines: a third of the first few, all of the homebrew Top list."""
    install_some()
    lib = app.library
    for k, c in enumerate(app.api.collections()[:6]):
        roms = app.api.roms_all(collection=("collection_id", c["id"]))
        for r in roms[:len(roms) if k == 0 else len(roms) // 3]:
            sy = app.platform_by_id[r["platform_id"]]["_system"]
            p = os.path.join(R, sy, r["fs_name_no_ext"] + CART_EXT.get(sy, ".chd"))
            if not os.path.exists(p):
                mk(os.path.relpath(p, R), 4 * MB)
            lib.mark(r, sy, [p])


def music_screen(on=False, sel=0):
    """The Music screen; on: menu music switched on with a few sources and tracks in place."""
    if on:
        app.cfg["menu_music"] = True
        rommlib.save_music_sources({"favourites": True, "on_box": False, "playlists": [1], "games": [],
                                    "mixes": [{"name": "Rainy day", "on": True,
                                               "filters": {"genre": ["Ambient"], "decade": [1990], "max_minutes": 5}}]})
        last = {"on": True, "wanted": 41, "placed": 38, "bytes": 286 << 20, "downloaded": 38, "removed": 0, "left_out": 3,
                "skipped": 0, "failed": 0, "no_room": False, "stopped": False, "error": "", "when": 1}
        rommlib.atomic_write_json(rommlib.music_state_path(), {
            "tracks": {str(i): {"file": "t%d.mp3" % i, "bytes": (286 << 20) // 38, "seconds": 230.0} for i in range(38)},
            "last": last})
        app.music["result"] = last
    app.push(rb.JukeboxScreen(app))
    scr = rb.MusicScreen(app)
    app.push(scr)
    scr.sel = sel


class Hush:
    """A music stream that makes no sound (the harness has none), a while into its track."""
    def __init__(self, pos):
        self.busy, self.pos = False, pos

    def load(self, path):
        pass

    def play(self):
        self.busy = True

    def pause(self):
        self.busy = False

    unpause = play
    stop = pause
    unload = pause

    def get_busy(self):
        return True

    def get_pos(self):
        return self.pos


def music_play(tracks=None, paused=False, focus=None, back=False, mix=False, view=0, wall=False, search=None):
    """Music: the shelves, grouped by `view` (an index of Browse by), focus (row key, index along it; default
    the first group's shelf); tracks: "open", the focused thing's list; "game", it playing; "all", everything
    shuffled; paused: paused there; back: back on the shelves while it plays; mix: with a saved mix among your
    lists; wall: the focused shelf as a wall; search: what a search for that finds."""
    if mix:
        rommlib.save_music_sources({"favourites": False, "on_box": False, "playlists": [], "games": [],
                                    "mixes": [{"name": "Rainy day", "on": False,
                                               "filters": {"genre": ["Ambient"], "decade": [1990], "max_minutes": 5}}]})
    for g in app.api.music_all("games")[:3]:          # a few of them on the box: the On this box shelf
        r = app.api.rom(g["rom_id"])
        sy = app.platform_by_id[r["platform_id"]]["_system"]
        path = os.path.join(R, sy, r["fs_name"])
        if not os.path.exists(path):
            mk(os.path.relpath(path, R), 4 * MB)
        app.library.mark(r, sy, [path])
    juke = rb.JukeboxScreen(app)
    app.push(juke)
    sys.modules[type(juke).__module__].FOCUS_WAIT = 0      # the focused thing's tracks at once: the panel is what's shot
    app.player.out = Hush(42000)
    app.player.rng.seed(7)

    def opened():
        juke.set_view(view)
        rows = juke.rows()
        key, col = focus or (next(r["key"] for r in rows if isinstance(r["key"], tuple)), 1)
        juke.at = key
        juke.cols[key] = col
        if tracks == "all":
            juke.at = "pills"
            juke.cols["pills"] = next(i for i, p in enumerate(juke.pills()) if p["key"] == ("all",))
        if search:
            app.push(rb.MusicSearchScreen(app, search, {"albums": juke.albums()}))
        elif wall == "all":
            app.push(rb.AlbumWallScreen(app, T("Every soundtrack"), juke.albums()))
            app.stack[-1].i = 3
        elif wall:
            juke.action("y")
        elif tracks:
            juke.action("ok" if tracks in ("open", "all") else "x")

            def playing():
                if paused:
                    app.player.toggle()
                if back:
                    app.pop()
            app._after = playing
    app._after = opened


def music_mix(pick=False):
    """The mix editor on a saved mix; pick: its game genres being ticked."""
    music_screen(on=True)
    mix = {"name": "Rainy day", "on": True, "filters": {"game_genre": ["Adventure", "Puzzle"], "decade": [1990], "max_minutes": 5}}
    scr = rb.MixScreen(app, app.stack[-1], mix)
    app.push(scr)
    if pick:
        scr.sel = 1
        setattr(app, "_after", lambda: scr.action("ok"))


def collections_at(tab="theme", i=4, look="cards", menu=False, inside=None, kept=(), romm=None, at_door=False,
                   letter=None, left=0, ask=False):
    """Collections on a tab (its key: "all", "theme", "kept"...) with item i focused, in a look
    (Settings' Collections look); menu: its Actions; inside: its games ("away": the Not here
    pills); kept: the (shelf, item) places in group_collections' shelves of the collections kept
    on this box; at_door: on the last tab, RomM's lists; romm: Browse by RomM open on that tab
    ("genre"... or "lists"), item i focused ("chooser": the Your status door opened); letter:
    L2/R2 pressed that many times (negative: L2); left: that many games here left it in RomM; ask: their
    delete's question."""
    collections_box()
    app.tracked.clear()
    app.cfg["collections_look"] = look
    scr = rb.CollectionScreen(app)
    app.push(scr)

    def after():
        for r, c_ in kept:
            x = scr.kinds[r]["items"][c_]
            app.tracked[rommlib.tracked_key(x["param"], x["id"])] = rommlib.tracked_record(
                x["param"], x["id"], x["full"], x["rom_ids"], app.api.base)
        if kept:
            scr.kinds = rb.group_collections(*scr.lists, kept=app.kept)
        if romm:
            v = rb.CollectionScreen(app, "genre", "Genre")
            v.tab = "lists" if romm == "chooser" else romm
            app.push(v)

            def inner():
                v.sels[v.tab] = i
                if romm == "chooser":
                    v.open(v.current()[1])
                elif v.current()[1] is not None and not rb.door(v.current()[1]):
                    v.fetch_roms(v.current()[1])
                if menu:
                    v.menu(v.current()[1])
            app._after = inner
            return
        scr.tab = "browse" if at_door else tab           # (RomM's lists, the last tab)
        scr.sels[tab] = i
        for _k in range(abs(letter or 0)):
            scr.jump(letter > 0)
        it = scr.current()[1]
        if it is None:
            return
        scr.fetch_roms(it)                     # at once, not after the focus has rested
        if left:
            rows = [{"id": -k, "name": n, "system": "gba", "size": (9 - 4 * k) * MB}
                    for k, n in enumerate(("Lorem Orchard", "Ipsum Rally")[:left])]
            scr.find_left = lambda only=None: {rommlib.tracked_key(it["param"], it["id"]): rows}
            scr.left = scr.find_left()
        if ask:
            scr.delete_left(it)
        if menu:
            scr.menu(it)
        elif inside:
            gl = scr.list_of(it)
            if inside == "away":
                gl.set_box_filter(2)
            app.push(gl)
    app._after = after


def collections_copied():
    """Collections with most of the second Theme's games copied to the box by hand (files by
    RomM's names, no install record): its card counts them all the same, from the app's index
    of what's on this box (romm/onbox.py), without the collection ever having the focus."""
    scr = rb.CollectionScreen(app)
    app.push(scr)

    def after():
        scr.tab = "theme"
        scr.sels["theme"] = 0
        it = scr.items()[1]
        for r in app.api.roms_all(collection=(it["param"], it["id"]))[1:]:
            sy = (app.platform_by_id.get(r["platform_id"]) or {}).get("_system")
            if sy and r["fs_name"].endswith(".zip"):
                mk("%s/%s" % (sy, r["fs_name"]), 4 * MB)
        app.onbox_soon()
    app._after = after


def collections_state(state):
    """Collections in a state of its own: "loading" (RomM not answered yet), "failed" (RomM
    couldn't send them), "none" (no collections: Browse by RomM has the focus), "none-grid"
    (the same, the focus on the empty grid), "one" (a single collection)."""
    app.cfg["collections_look"] = "cards"
    scr = rb.CollectionScreen(app)
    app.push(scr)

    def after():
        if state in ("loading", "failed"):
            scr.kinds = None
            scr.load_error = "Can't reach RomM (ConnectionError)" if state == "failed" else None
        elif state.startswith("none"):
            scr.kinds = rb.group_collections([], [])
            scr.at_door = state == "none"
        else:
            scr.lists = ([c for c in scr.lists[0] if c.get("rom_count")][:1], [])
            scr.kinds = rb.group_collections(*scr.lists)
            scr.fetch_roms(scr.current()[1])
    app._after = after


def platform_roms(pid):
    return app.api.roms_all(limit=250, platform_ids=[pid], fields=rommlib.BULK_FIELDS)


def bulk(kind):
    """The bulk download dialog: listing (part way), fits (a cart platform, whole), whole (a disc
    platform too big for the box), list (the same as a filtered list: its three choices), many
    (five whole platforms)."""
    app.push(rb.PlatformScreen(app))
    if kind == "listing":
        m = rb.BulkDownload(app, "Download this whole list?", roms=[],
                            what="Nintendo Entertainment System, every game.")
        m.state, m.listed, m.total = "listing", 750, 1240
    elif kind == "many":
        pids = (1, 4, 3, 5, 2)
        names = {p["id"]: p.get("display_name") or p["name"] for p in app.platforms}
        roms, labels = [], []
        for pid in pids:
            got = platform_roms(pid)
            roms += got
            labels += [names[pid]] * len(got)
        m = rb.BulkDownload(app, TN("Download {:,} platform?", "Download {:,} platforms?", 5).format(5), roms=roms,
                            labels=labels, whole=True, what=T("Every game not on this box yet, one platform after another."))
    else:
        pid = 1 if kind == "fits" else 6
        name = next(p.get("display_name") or p["name"] for p in app.platforms if p["id"] == pid)
        m = rb.BulkDownload(app, T("Download this whole list?"), roms=platform_roms(pid), whole=kind != "list",
                            what=(T("%s, every game.") if kind != "list" else T("%s, with this list's filters.")) % name)
    app.modal = m


def platforms_picking():
    scr = rb.PlatformScreen(app)
    app.push(scr)
    scr.start_picking()
    scr.picks = {1, 2, 3, 4, 5}
    scr.sel = next(i for i, p in enumerate(app.platforms) if p["id"] == 6)


def big_run():
    """Activity part way through a whole-platforms download: 12 done, 4,399 to come."""
    jobs, k = [], 0
    for system, n in (("nes", 1240), ("snes", 980), ("gba", 821), ("megadrive", 760), ("gb", 610)):
        for i in range(n):
            k += 1
            j = J({"id": 500000 + k, "name": "Lorem %s %04d" % (system, i), "fs_name": "L%d.zip" % k,
                   "fs_size_bytes": 300 * 1024}, system)
            j.state = J.DONE if k <= 12 else J.QUEUED
            if k == 13:
                j.state, j.done_bytes, j.speed, j.total_bytes = J.DOWNLOADING, 120 * 1024, 31 * MB, 300 * 1024
            jobs.append(j)
    app.downloader.jobs.__init__(jobs[12:] + jobs[:12])
    app.downloader.hold = False
    fake_conversions()
    app.push(rb.DownloadsScreen(app))


class SpotlightGallery(rb.Screen):
    """The spotlight widgets Home is built on, on one frame (the "spotlight-gallery" scene): a
    compact game hero (lead, whole-sentence body, chip, facts with progress, state line, art,
    screenshot thumbnails), a tab row with counts, a note and a door, a shelf that runs on after
    a divider and ends in See all, collection cards and the door card, every state mark, and the
    places row."""

    def __init__(self, app_):
        super().__init__(app_)
        install_some()
        self.roms = app_.api.roms(platform_ids=[first_platform()["id"]], limit=14)["items"]
        self.colls = rb.collection_items(app_.api.collections())[:2]
        self.art = rb.CollectionArt(app_)
        self.shelf = rb.spotlight.SpotShelf()
        hit = app_.api.roms(search="Super Tilt Bro.", limit=5)["items"]      # the mock's FEATURED homebrew
        self.rom = app_.api.rom(hit[0]["id"])                                  # screenshots, a summary

    def crumbs(self):
        return [T("Widgets")]

    def draw(self, c):
        sp, f, a = rb.spotlight, self.f, self.app
        rom = self.rom
        hero = sp.hero_rect("compact")
        shots = len(rommlib.screenshot_paths(rom))
        sp.game_art(c, a, rom, hero, shots, 0)
        sp.shot_strip(c, a, rom, shots, 0, hero)
        sp.hero_words(c, f, hero, rb.rom_title(rom), sp.game_meta(a, rom), size="compact",
                      lead=(T("Your note"), T("Beat the first world; the second one waits.")),
                      body=rom.get("summary") or "", chip=T("Playing"),
                      facts=sp.game_facts(rom)[0], progress=(0.4, T("%d%% done") % 40),
                      state=("busy", T("Downloading %d%%") % 42, 0.42))
        y = hero.bottom + 12
        sp.tab_row(c, f, y, [("a", T("Playing"), "3"), ("b", T("For you"), ""), ("c", T("Backlog"), "12")], "a",
                   T("3 playing, then your backlog"), door=(T("Collections"), "161"))
        y += 40
        roms = self.roms

        def tile(c_, slot, r, on):
            if slot[0] == "all":
                sp.see_all_tile(c_, f, r, slot[1], TN("game", "games", slot[1]), on)
            else:
                rb.cover_tile(c_, a, roms[slot[1] + (3 if slot[0] == "run" else 0)], r, on)
        slots = [("item", 0), ("item", 1), ("item", 2), ("run", 0), ("run", 1), ("run", 2), ("run", 3),
                 ("run", 4), ("run", 5), ("run", 6), ("all", 1240)]
        self.shelf.draw(c, a, slots, y, sel=1, tile=tile, div=3)
        y += sp.TILE[1] + 14
        cards = sp.card_rects(3, y, per=4)
        for i, (it, r) in enumerate(zip(self.colls, cards)):
            sp.spot_card(c, a, r, it["name"], self.art.cells(it), rb.shown(it["group"]),
                         sp.here_count(i * 3, it["count"]), rb.GREEN if i else rb.DIM, i == 0, slot=("g", i))
        sp.door_card(c, f, cards[2], TN("All {:,} collection", "All {:,} collections", 161).format(161),
                     T("By series, theme and list, and by RomM's genres"))
        x = sp.card_rects(4, y, per=4)[3].left                   # the fourth card's place: every state mark
        lh = (sp.CARD_H - 4) // 4
        marks = (("here", T("On this box")), ("absent", T("Not on this box")), ("some", sp.here_count(4, 12)),
                 ("failed", T("Download failed")))
        for k, (mark, words) in enumerate(marks):
            sp.state_line(c, f, x, y + 2 + k * lh, mark, words, width=rb.W - sp.M - x)
        y += sp.CARD_H + 14
        sp.places_row(c, f, [(T("Search"), ""), (T("Platforms"), "15"), (T("Game night"), ""), (T("Activity"), "2"),
                             (T("On this box"), "8"), (T("Settings"), "")], y, focus=2)


HOME = {}                   # what home_as() changed: reset() puts it back


def home_as(state, tab=None, col=None):
    """Home in one of its states, a fresh HomeScreen in the stack's place: "empty" (RomM has
    nothing on any tab: a first run), "failed" (Playing's fetch failed), "offline" (RomM can't
    be reached), "loading" (nothing in yet), "downloading" (a For you game on its way)."""
    HOME.setdefault("home", app.stack[0])
    HOME.setdefault("app", (app.recs, getattr(app, "recs_state", "done"), app.platforms, app.platform_by_id,
                            app.error, app.status))
    h = rb.HomeScreen(app)
    if state == "empty":
        app.recs, app.recs_state = [], "done"
        h.lists = {k: {"items": [], "total": 0, "filtered": False} for k in ("playing", "backlog")}
        h.recent, h.colls = [], []
    elif state == "failed":
        h.lists["playing"] = {"items": [], "total": 0, "filtered": False}
        h.failed["playing"] = T("Couldn't reach the server: timed out")
        tab = "playing"
    elif state == "offline":
        app.platforms, app.platform_by_id, app.status = [], {}, "Offline"
        app.error = T("Couldn't reach the server: connection refused")
    elif state == "loading":
        app.recs, app.recs_state = [], "loading"
        h._busy.update(("playing", "backlog", "new", "colls", "me"))
    elif state == "downloading":
        rom = app.recs[1][0]
        j = J(rom, app.system_for(rom))
        j.state, j.done_bytes, j.total_bytes, j.speed = J.DOWNLOADING, 40 * 1024, 128 * 1024, 2 * MB
        HOME["job"] = j
        app.downloader.jobs.append(j)
        tab, col = "recommended", 1
    app.stack[0] = h
    h.enter()
    if tab:
        h.focus_shelf(tab, col)


def home_restore():
    if "home" in HOME:
        app.stack[0] = HOME.pop("home")
        app.recs, app.recs_state, app.platforms, app.platform_by_id, app.error, app.status = HOME.pop("app")
    j = HOME.pop("job", None)
    if j in app.downloader.jobs:
        app.downloader.jobs.remove(j)


# (name, setup) — setup pushes a screen / opens a modal; returns an optional
# "ready" predicate (default: no background work pending)
def fixed_pairing(pairing, error=None):
    """A pairing as a device with a code that stays the same from run to run (or why it ended)."""
    pairing.gen += 1                               # RomM's own answer, if it comes, is dropped
    link = "https://romm.example.com/pair/device?user_code=K7QM2XWD"
    pairing.flow = None if error else {"device_code": "x", "user_code": "K7QM2XWD", "link": link, "expires_in": 600,
                                       "interval": 5}
    pairing.qr, pairing.error = None if error else rommlib.qr_matrix(link), error
    pairing.ends, pairing.next_poll = time.monotonic() + 590, float("inf")


def device_pair(error=None):
    """Pair by scanning a code."""
    app.push(rb.SettingsScreen(app))
    scr = rb.DevicePairScreen(app)
    fixed_pairing(scr.pairing, error)
    app.push(scr)


def game_list_at(system="nes", look="list", tab=0, sel=2, here=(1, 4), busy=6, failed=None, search=None,
                 rows=None, fail_load=False, sort=None, my=None, menu=False, order=None, menu_tab=0, fields=False):
    """A list of games in the Spotlight language: a platform's (system), its rows here (here: indexes of
    the first games by name put on the box, busy: one downloading at 42 %, failed: one whose download
    failed), in a look ("list" / "covers"), on a tab (0 All, 1 On this box, 2 Not here), sel focused;
    search: results for that query instead; rows: a fixed list of these games; fail_load: RomM can't
    be reached; sort: "added" (Recently added); my: one of your RomM lists (Backlog's screen);
    menu: X Actions open, menu_tab tabs on from the one it opens at; order: the list in
    that order (a field of gamesort.FIELDS, or an Order); fields: Sort by open."""
    app.cfg["game_look"] = look
    plat = show_platform(system)
    sy = plat["_system"]
    first = app.api.roms(platform_ids=[plat["id"]], limit=12)["items"]
    lib = app.library
    for i in here:
        r = first[i]
        p = os.path.join(R, sy, r["fs_name_no_ext"] + CART_EXT.get(sy, ".chd"))
        mk(os.path.relpath(p, R), int(r.get("fs_size_bytes") or MB))
        lib.mark(r, sy, [p])
    jobs = []
    if busy is not None:
        j = J(first[busy], sy)
        j.state, j.total_bytes, j.done_bytes, j.speed = J.DOWNLOADING, 1000 * MB, 420 * MB, 12 * MB
        jobs.append(j)
    if failed is not None:
        j = J(first[failed], sy)
        j.state, j.message = J.FAILED, T("Checksum doesn't match RomM after 2 tries")
        jobs.append(j)
    app.downloader.jobs[:] = jobs
    if fail_load:
        def boom(*a, **k):
            raise rommlib.RommError("RomM error HTTP 503 on /api/roms")
        app.api.roms = boom
        app.api.get = boom
    if my:
        scr = rb.MyListScreen(app, my)
    elif rows is not None:
        scr = rb.GameListScreen(app, T("More like this"), static=[first[i] for i in rows])
    elif search:
        scr = rb.GameListScreen(app, T("Search"), search=search)
    elif sort:
        scr = rb.GameListScreen(app, T("Recently added"), order=rb.gamesort.start(sort))
    else:
        scr = show_list(plat)
    if order:
        scr.set_order(order if isinstance(order, tuple) else rb.gamesort.start(order))
    app.push(scr)

    def after():
        if tab:
            scr.set_box_filter(tab)
        app._after = lambda: (setattr(scr, "sel", min(sel, max(0, len(scr.listed()) - 1))),
                              menu and scr.action("x"), fields and scr.sort_controls()[0][2](),
                              menu_tab and setattr(app, "_after", lambda: [app.dispatch("r1") for _i in range(menu_tab)]))
    app._after = after


def game_list_restore():
    """Puts back what game_list_at stood in for."""
    for k in ("roms", "get"):
        app.api.__dict__.pop(k, None)
    app.downloader.jobs[:] = [j for j in app.downloader.jobs if j.state not in (J.DOWNLOADING, J.FAILED)
                              or j.rom["id"] == PS4_ROM["id"]]


SCENES = [
    ("home", lambda: (install_some(), app.stack[0].enter())),          # a few games the app put here: On this box has a count
    ("platforms", lambda: app.push(rb.PlatformScreen(app))),
    ("music", lambda: music_screen()),
    ("music-on", lambda: music_screen(on=True, sel=3)),
    ("music-shelves", lambda: music_play(mix=True)),
    ("music-shelves-list", lambda: music_play(mix=True, focus=("lists", 1))),
    ("music-shelves-genres", lambda: music_play(mix=True, view=1)),
    ("music-shelves-composers", lambda: music_play(view=2)),
    ("music-shelves-browse", lambda: music_play(mix=True, view=3, focus=("views", 3))),
    ("music-shelves-playing", lambda: music_play("game", back=True, mix=True)),
    ("music-wall", lambda: music_play(view=4, focus=("here", 0), wall=True)),
    ("music-wall-all", lambda: music_play(wall="all")),
    ("music-search", lambda: music_play(search="o")),
    ("music-album", lambda: music_play("open")),
    ("music-play-tracks", lambda: music_play("game")),
    ("music-play-all", lambda: music_play("all", paused=True)),
    ("music-mix", lambda: music_mix()),
    ("music-mix-pick", lambda: music_mix(pick=True)),
    ("music-add-game", lambda: (music_screen(), app.stack[-1].add_game())),
    ("collections", lambda: collections_at("theme", 4)),
    ("collections-all", lambda: collections_at("all", 0)),
    ("collections-copied", collections_copied),
    ("collections-covers", lambda: collections_at("theme", 4, look="covers")),
    ("collections-list", lambda: collections_at("theme", 4, look="list")),
    ("collections-all-list", lambda: collections_at("all", 2, look="list")),
    ("collections-letter", lambda: collections_at("series", 0, letter=3)),
    ("settings-colllook", lambda: app.push(settings_at("colllook"))),
    ("collections-top", lambda: collections_at("top", 0)),
    ("collections-loading", lambda: collections_state("loading")),
    ("collections-failed", lambda: collections_state("failed")),
    ("collections-none", lambda: collections_state("none")),
    ("collections-none-grid", lambda: collections_state("none-grid")),
    ("collections-one", lambda: collections_state("one")),
    # run with ROMM_SHOTS_MOCK=--series-library: a curated real server's shape (172, nearly all Series)
    ("collections-series", lambda: collections_at("all", 1)),
    ("collections-series-covers", lambda: collections_at("all", 1, look="covers")),
    ("collections-series-list", lambda: collections_at("all", 1, look="list")),
    ("collections-romm-series", lambda: collections_at(romm="collection", i=40)),
    ("collections-door", lambda: collections_at("theme", 1, at_door=True)),
    ("collections-genres", lambda: collections_at(romm="genre", i=0)),
    ("collections-genres-covers", lambda: collections_at(romm="genre", i=3, look="covers")),
    ("collections-franchise-empty", lambda: collections_at(romm="franchise", i=0)),
    ("collection-menu", lambda: collections_at("theme", 4, menu=True)),
    ("collections-kept", lambda: collections_at("kept", 1, kept=((1, 4), (0, 0), (2, 1)))),
    ("collections-kept-on-its-shelf", lambda: collections_at("theme", 4, kept=((1, 4), (0, 0), (2, 1)))),
    ("collection-menu-kept", lambda: collections_at("kept", 1, menu=True, kept=((1, 4), (0, 0), (2, 1)))),
    ("collections-kept-left", lambda: collections_at("kept", 1, kept=((1, 4), (0, 0), (2, 1)), left=2)),
    ("collection-menu-left", lambda: collections_at("kept", 1, menu=True, kept=((1, 4), (0, 0), (2, 1)), left=2)),
    ("collection-delete-left", lambda: collections_at("kept", 1, kept=((1, 4), (0, 0), (2, 1)), left=2, ask=True)),
    ("collection-games", lambda: collections_at("theme", 4, inside=True)),
    ("collection-games-away", lambda: collections_at("theme", 4, inside="away")),
    ("game-list", lambda: app.push(show_list())),
    ("list-menu", lambda: (app.push(show_list()),
                           setattr(app, "_after", lambda: app.stack[-1].action("x")))),
    ("list-picking", lambda: (app.push(show_list()),
                              setattr(app, "_after", lambda: (setattr(app.stack[-1], "picking", True),
                                                              [app.dispatch(k) for k in ("down", "down", "down", "down", "ok")])))),
    ("game-list-party", lambda: party_list(2)),
    ("list-menu-party", lambda: party_list(4, menu=True)),
    ("game-night", lambda: game_night()),
    ("game-night-here", lambda: game_night(players=2, here=True)),
    ("game-night-menu", lambda: game_night(rolls=1, then=lambda: app.dispatch("x"))),
    ("game-night-empty", lambda: game_night(players=4, here=True, rolls=1, scope=rb.Scope("Weekend Favourites", pool=[]))),
    ("backlog", lambda: (install_backlog(), app.push(rb.BacklogScreen(app)),
                         setattr(app, "_after", lambda: [app.dispatch("down") for _ in range(3)]))),
    ("my-list-playing", lambda: my_list("playing")),
    ("my-list-finished", lambda: my_list("finished")),
    ("my-list-empty", lambda: my_list("retired", empty=True)),
    ("my-list-failed", lambda: my_list("incomplete", failed=True)),
    ("collections-door-playing", lambda: collections_at(romm="lists", i=1)),
    ("collections-door-statuses", lambda: collections_at(romm="lists", i=2)),
    ("status-chooser", lambda: collections_at(romm="chooser", i=2)),
    ("backlog-tight", lambda: (install_backlog(), app.cfg.update(keep_free_gb=636),
                               app.push(rb.BacklogScreen(app)))),
    ("home-recommended", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("recommended", 1))),
    ("home-rail", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("rail", 1))),
    ("home-gamenight", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("rail", 2))),
    ("home-collections", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("collections", 1))),
    ("home-collections-all", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("collections", 3))),
    ("home-backlog", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("backlog", 0))),
    ("home-new", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("new", 0))),
    ("home-see-all", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("recommended", 10))),
    ("home-here", lambda: setattr(app, "_after", lambda: app.stack[0].focus_shelf("playing", 1))),
    ("home-empty", lambda: home_as("empty")),
    ("home-error", lambda: home_as("failed")),
    ("home-offline", lambda: home_as("offline")),
    ("home-loading", lambda: home_as("loading")),
    ("home-downloading", lambda: home_as("downloading")),
    ("home-actions", lambda: setattr(app, "_after", lambda: app.dispatch("x"))),
    ("recommended", lambda: setattr(app, "_after", lambda: app.stack[0].open_recs())),
    ("search", search_ready),
    ("search-empty", lambda: search_ready("")),
    ("search-none", lambda: search_ready("zzq")),
    ("search-platform", lambda: search_ready("an", platform=show_platform())),
    ("search-platform-none", lambda: search_ready("zzq", platform=show_platform())),
    ("search-pick", lambda: search_ready(pick=1)),
    ("search-failed", lambda: search_ready("land", failed=T("RomM didn't answer in time"))),
    ("download-confirm", lambda: setattr(app, "modal", rb.DownloadConfirm(app, a_rom()))),
    ("bulk-listing", lambda: bulk("listing")),
    ("bulk-fits", lambda: bulk("fits")),
    ("bulk-whole-too-big", lambda: bulk("whole")),
    ("bulk-list-too-big", lambda: bulk("list")),
    ("bulk-platforms", lambda: bulk("many")),
    ("platforms-picking", platforms_picking),
    ("downloads-big-run", big_run),
    ("downloads-actions", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", False),
                                   fake_conversions(), app.push(rb.DownloadsScreen(app)),
                                   setattr(app, "_after", lambda: app.dispatch("x")))),
    ("downloads", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", False),
                           fake_conversions(), app.push(rb.DownloadsScreen(app)))),
    ("downloads-compress", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", False),
                                    fake_conversions(), app.push(rb.DownloadsScreen(app)),
                                    setattr(app, "_after", lambda: app.dispatch("r1")))),
    ("downloads-paused", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", True),
                                  fake_conversions(), rommlib.hold_conversions(True),
                                  app.push(rb.DownloadsScreen(app)))),
    # Activity's Compressing tab while compressing is paused (by you)
    ("downloads-compress-paused", lambda: (app.downloader.jobs.__init__(fake_jobs()),
                                           setattr(app.downloader, "hold", True), fake_conversions(),
                                           rommlib.hold_conversions(True), app.push(rb.DownloadsScreen(app)),
                                           setattr(app, "_after", lambda: app.dispatch("r1")))),
    # a failed download has the focus: the hero says why
    ("downloads-failed", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", False),
                                  no_conversions(), app.push(rb.DownloadsScreen(app)),
                                  setattr(app, "_after", lambda: [app.dispatch("down") for _ in range(5)]))),
    # a finished download that brought the user's save from RomM: its line says so
    ("downloads-save", lambda: (app.downloader.jobs.__init__([setattr(j, "save_restored", True) or j
                                                              for j in fake_jobs() if j.state == J.DONE]),
                                setattr(app.downloader, "hold", False), no_conversions(), app.push(rb.DownloadsScreen(app)))),
    # picking several downloads: the pick boxes take the covers' place
    ("downloads-picking", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", False),
                                   no_conversions(), app.push(rb.DownloadsScreen(app)),
                                   setattr(app, "_after", lambda: (setattr(app.stack[-1], "picking", True),
                                                                   [app.dispatch(k) for k in ("ok", "ok")])))),
    # the Compressing tab with nothing compressing: what it's for, and the way into Compress
    ("downloads-compress-empty", lambda: (app.downloader.jobs.__init__(fake_jobs()),
                                          setattr(app.downloader, "hold", False), no_conversions(),
                                          app.push(rb.DownloadsScreen(app)),
                                          setattr(app, "_after", lambda: app.dispatch("r1")))),
    ("downloads-picked", lambda: (app.downloader.jobs.__init__(fake_jobs()), setattr(app.downloader, "hold", False),
                                  rommlib.hold_conversions(False),
                                  app.push(rb.DownloadsScreen(app)),
                                  setattr(app, "_after", lambda: (setattr(app.stack[-1], "picking", True),
                                                                  [app.dispatch(k) for k in ("ok", "ok", "x")])))),
    ("conversions", lambda: (fake_conversions(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ConversionsScreen(app)))),
    ("downloads-space", lambda: (conversions_waiting_for_room(), app.push(rb.DownloadsScreen(app)))),
    ("conversions-space", lambda: (conversions_waiting_for_room(), app.push(rb.OnThisBoxScreen(app)),
                                   app.push(rb.ConversionsScreen(app)))),
    ("downloads-cancel", paused_cancel),
    ("downloads-empty", lambda: (app.downloader.jobs.clear(), no_conversions(), app.push(rb.DownloadsScreen(app)))),
    ("downloads-deleting", lambda: (app.downloader.jobs.clear(), no_conversions(),
                                    setattr(app, "work", {"verb": "Deleting", "n": 118, "total": 2259, "what": "game"}),
                                    app.push(rb.DownloadsScreen(app)))),
    ("quit-deleting", lambda: (setattr(app, "work", {"verb": "Deleting", "n": 118, "total": 2259, "what": "game"}),
                               app.request_quit())),
    ("settings", lambda: app.push(rb.SettingsScreen(app))),
    ("settings-pair", lambda: app.push(settings_at("pair"))),
    ("pair-code", lambda: (app.push(settings_at("pair")), app.stack[-1].pair(),
                           app.stack[-1].type_text("abcd-23"))),
    ("settings-pairqr", lambda: app.push(settings_at("pairqr"))),
    ("settings-remoteinstall", lambda: (app.cfg.update(device_id="dev-1"), app.push(settings_at("remoteinstall")))),
    ("settings-remotepush", lambda: (app.cfg.update(device_id="dev-1"), app.push(settings_at("remotepush")))),
    ("settings-playsync", lambda: (setattr(app, "play_unscoped", False), app.push(settings_at("playsync")))),
    # a pairing from before the box asked RomM for roms.user.write: the row says to pair again
    ("settings-playsync-unscoped", lambda: (setattr(app, "play_unscoped", True), app.push(settings_at("playsync")))),
    ("device-pair", lambda: device_pair()),
    ("device-pair-error", lambda: device_pair(T("The pairing was refused in RomM"))),
    ("settings-downloads", lambda: app.push(settings_at("overlap"))),
    ("settings-restoresaves", lambda: app.push(settings_at("restoresaves"))),
    ("settings-backupsaves", lambda: (setattr(app, "backup_unscoped", False), app.push(settings_at("backupsaves")))),
    ("settings-backupsaves-unscoped", lambda: (setattr(app, "backup_unscoped", True), app.push(settings_at("backupsaves")))),
    ("settings-sendshots", lambda: (setattr(app, "shots_unscoped", False), app.push(settings_at("sendshots")))),
    ("settings-backupall", lambda: app.push(settings_at("backupall"))),
    ("settings-metadata", lambda: app.push(settings_at("esvideo"))),
    ("settings-hub-metadata", lambda: app.push(settings_at("§", 3))),
    ("settings-compression", lambda: app.push(settings_at("rvz"))),
    ("settings-ps4pkg", lambda: app.push(settings_at("ps4pkg"))),
    ("settings-ps4pkg-confirm", lambda: ps4_packages(confirm=True)),
    ("downloads-ps4-off", lambda: ps4_packages(T("turn on %s in Settings, then use Compress games") % T("Unpack PS4 packages"))),
    ("downloads-ps4-noted", lambda: ps4_noted(
        "Lorem Quest [v01.12].pkg stays packed: it only holds the changes to an earlier version (a delta update): a full "
        "one is needed (and 2 more); unpacked with its update 1.09 and 2 DLC", "with its update 1.09 and 2 DLC")),
    ("downloads-ps4-locked", lambda: ps4_packages(
        T("it's a locked PlayStation Store package: only homebrew and unlocked dumps of your own games can be unpacked"))),
    ("downloads-3ds-cia", lambda: ps4_packages(
        T("a .cia must be installed: start it, let Azahar install it, then open it from Azahar's list"), system="3ds")),
    ("settings-switchkeys", lambda: app.push(settings_at("switchkeys"))),
    ("settings-nszblock", lambda: app.push(settings_at("nszblock"))),
    ("settings-ciainstall", lambda: app.push(settings_at("ciainstall"))),
    ("settings-app", lambda: app.push(settings_at("credits"))),
    ("settings-soundstyle", lambda: (app.cfg.update(sound_style="glass"), app.push(settings_at("soundstyle")))),
    ("settings-performance", lambda: app.push(settings_at("maxfps"))),
    ("settings-sounds", lambda: (app.cfg.update(sounds="quiet", popup_sounds="off"), app.push(settings_at("popupsounds")))),
    ("rvz-confirm", lambda: (app.push(settings_at("rvz")), app.stack[-1]._toggle_tool("rvz"))),
    ("credits", lambda: app.push(rb.CreditsScreen(app))),
    ("settings-docs", lambda: app.push(settings_at("docs"))),
    ("docs", lambda: (app.push(rb.SettingsScreen(app)), app.push(rb.DocsScreen(app)))),
    ("settings-updates", lambda: app.push(settings_at("checkupdates"))),
    ("settings-theme", lambda: app.push(settings_at("theme"))),
    ("settings-ratings", lambda: app.push(settings_at("ratings"))),
    ("theme-picker", lambda: picker_at(rb.theme_base(app.cfg["theme"]))),
    ("theme-picker-consoles", lambda: picker_at("famicom")),
    ("theme-picker-light", lambda: picker_at("dreamcast")),
    ("theme-picker-moods", lambda: picker_at("synthwave")),
    ("theme-picker-oled", lambda: picker_at("playstation", oled=True)),
    ("theme-picker-custom", lambda: picker_at("custom")),
    ("theme-custom", lambda: (picker_at("custom"), app.push(rb.CustomThemeScreen(app)))),
    ("theme-custom-copy", lambda: (picker_at("synthwave"), app.stack[-1].edit_copy())),
    ("theme-custom-light", lambda: (picker_at("custom"), app.push(custom_at(accent=150, tint=30, strength=60,
                                                                            mode="light")))),
    ("theme-custom-oled", lambda: (picker_at("custom"), app.push(custom_at(accent=330, tint=280, strength=100,
                                                                           mode="oled", sel=2)))),
    ("welcome-language", lambda: welcome_at(step=rb.LANGUAGE_STEP, url="https://")),
    ("welcome-server", lambda: welcome_at()),
    ("welcome-advanced", lambda: welcome_at(url="https://romm.example.com", view="advanced")),
    ("welcome-tls-error", lambda: welcome_at(url="https://romm.example.com", view="cert", cert="unknown")),
    ("welcome-token", lambda: welcome_at(url="https://romm.example.com", field="token")),
    ("welcome-scan", lambda: welcome_at(step=1, url="https://romm.example.com", pair="scan")),
    ("welcome-pair", lambda: welcome_at(step=1, url="https://romm.example.com", code="ABCD2")),
    ("url-edit", lambda: app.push(rb.TextInputScreen(app, "Server address", "https://romm.example.com",
                                                     lambda v: None, context="url", help=rb.field_help("url")))),
    ("token-edit", lambda: app.push(rb.TextInputScreen(app, "API token", "rmm_" + "7f3a9c2e" * 5,
                                                       lambda v: None, secret=True, context="token",
                                                       help=rb.field_help("token")))),
    ("on-this-box", lambda: (install_some(), fake_audit(), fake_conversions(), app.push(rb.OnThisBoxScreen(app)))),
    ("on-this-box-space", lambda: (app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("space"))),
    ("on-this-box-compress", lambda: (app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("compress"))),
    ("compress", lambda: (encrypted_3ds(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.CompressScreen(app)))),
    ("compress-cant", lambda: (encrypted_3ds(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.CompressScreen(app)),
                               app.push(rb.CantConvertScreen(app, "3ds", [
                                   (ENC3DS, "an encrypted dump (Azahar runs decrypted ones only)")])))),
    ("compress-system", lambda: (app.push(rb.OnThisBoxScreen(app)), app.push(rb.CompressScreen(app)),
                                 app.push(rb.CompressSystemScreen(app, "psx")))),
    ("on-this-box-bios", lambda: (app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("bios"))),
    ("on-this-box-check", lambda: (fake_audit(), app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("check"))),
    ("on-this-box-conversions", lambda: (fake_conversions(), app.push(rb.OnThisBoxScreen(app)),
                                         app.stack[-1].tap_tab("conv"))),
    ("on-this-box-info", lambda: (app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("info"))),
    ("on-this-box-space-systems", lambda: (app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("space"),
                                           setattr(app, "_after", lambda: app.dispatch("left")))),
    ("on-this-box-games-down", lambda: (install_some(), app.push(rb.OnThisBoxScreen(app)),
                                        setattr(app, "_after", lambda: [app.dispatch("down") for _ in range(2)]))),
    ("on-this-box-never-checked", lambda: (no_audit(), app.push(rb.OnThisBoxScreen(app)),
                                           app.stack[-1].tap_tab("check"))),
    ("on-this-box-loading", lambda: (app.push(rb.OnThisBoxScreen(app)),
                                     setattr(app, "_after", lambda: app.stack[-1].__dict__.update(
                                         games=None, storage=None)))),
    ("games-from-romm", lambda: (install_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.InstalledScreen(app)))),
    ("on-this-box-elsewhere", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.stack[-1].tap_tab("elsewhere"))),
    ("games-from-elsewhere", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ElsewhereScreen(app)))),
    ("games-from-elsewhere-renamed", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ElsewhereScreen(app)),
                                              setattr(app, "_after", lambda: app.dispatch("down")))),
    ("games-from-elsewhere-unknown", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ElsewhereScreen(app)),
                                              setattr(app, "_after", lambda: [app.dispatch("down") for _ in range(5)]))),
    ("games-from-elsewhere-menu", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ElsewhereScreen(app)),
                                           setattr(app, "_after", lambda: app.dispatch("ok")))),
    ("games-from-elsewhere-picked", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ElsewhereScreen(app)),
                                             setattr(app, "_after", lambda: (app.stack[-1].pick_all(), app.dispatch("x"))))),
    ("games-from-elsewhere-differs", lambda: (elsewhere_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.ElsewhereScreen(app)),
                                              setattr(app, "_after", elsewhere_differs))),
    ("games-from-romm-menu", lambda: (install_some(), app.push(rb.OnThisBoxScreen(app)),
                                      app.push(rb.InstalledScreen(app)),
                                      setattr(app, "_after", lambda: app.dispatch("ok")))),
    ("check-games", lambda: (fake_audit(), fake_unseen(), app.push(rb.OnThisBoxScreen(app)),
                             app.push(rb.CheckScreen(app)))),
    ("check-games-door", lambda: (fake_audit(), fake_unseen(), app.push(rb.OnThisBoxScreen(app)),
                                  app.push(rb.CheckScreen(app)), setattr(app.stack[-1], "sel", 2))),
    ("check-games-actions", lambda: (fake_audit(), fake_unseen(), app.push(rb.OnThisBoxScreen(app)),
                                     app.push(rb.CheckScreen(app)),
                                     setattr(app, "_after", lambda: app.dispatch("x")))),
    ("check-games-never", lambda: (no_audit(), fake_unseen(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.CheckScreen(app)))),
    ("check-unseen", lambda: (fake_unseen(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.CheckScreen(app)),
                              app.push(rb.UnseenScreen(app)))),
    ("check-unseen-menu", lambda: (fake_unseen(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.CheckScreen(app)),
                                   app.push(rb.UnseenScreen(app)),
                                   setattr(app, "_after", lambda: app.stack[-1].action("ok")))),
    ("check-unseen-picked", lambda: (fake_unseen(), app.push(rb.OnThisBoxScreen(app)),
                                     app.push(rb.CheckScreen(app)), app.push(rb.UnseenScreen(app)),
                                     setattr(app, "_after", lambda: [app.dispatch(k) for k in
                                                                     ("x", "ok", "down", "ok", "ok")]))),
    ("manage", lambda: (app.push(show_list()),
                        setattr(app, "_after", lambda: setattr(app, "modal", rb.ManageMenu(
                            app, install_some(show_platform())))))),
    # X on a game that's on the box, while what it takes is still being read (a folder game on a slow card)
    ("manage-reading", lambda: (app.push(show_list()),
                                setattr(app, "_after", lambda: setattr(app.stack[-1], "planning", (object(), 0.0))))),
    ("free-up", lambda: (app.push(rb.OnThisBoxScreen(app)), app.push(rb.FreeUpScreen(app)))),
    ("free-up-menu", lambda: (app.push(rb.FreeUpScreen(app)),
                              setattr(app, "_after", lambda: app.stack[-1].open_menu()))),
    ("free-up-none", lambda: (app.push(rb.OnThisBoxScreen(app)), app.push(rb.FreeUpScreen(app, ["mame_backup"])))),
    ("leftovers", lambda: (app.push(rb.OnThisBoxScreen(app)), app.push(rb.LeftoversScreen(app)))),
    ("bios", lambda: (app.push(rb.OnThisBoxScreen(app)), app.push(rb.BiosScreen(app)))),
    ("bios-ps4", lambda: ps4_modules()),
    ("bios-ps4-confirm", lambda: ps4_modules(lambda scr: scr.action("ok"))),
    ("compare", lambda: compare_at()),
    ("compare-newer", lambda: compare_at("newer")),
    ("compare-not-in-romm", lambda: compare_at("not_in_romm")),
    ("compare-collection", lambda: compare_at(collection=True)),
    ("compare-waiting", lambda: compare_at(wait=True)),
    ("compare-oled", lambda: compare_at("newer", theme_key="playstation_oled")),
    ("compare-light", lambda: compare_at(sel=3, theme_key="dreamcast")),
    ("whats-new", lambda: whats_new()),
    ("whats-new-oled", lambda: whats_new("playstation_oled")),
    ("whats-new-light", lambda: whats_new("dreamcast", prev=None)),
    ("whats-new-nightly", lambda: (setattr(rommlib, "VERSION_LABEL", rommlib.VERSION + "+n20261013.2109.95f4f7a"),
                                   whats_new(prev=rommlib.VERSION + "+n20261012.1502.16147fb"))),
    ("whats-new-offline", lambda: (app.push(rb.WhatsNewScreen(app, None, None)), setattr(
        app, "_after", lambda: app.stack[-1].__dict__.update(rel=None, lines=[], failed=True)))),
    ("whats-new-full", lambda: (whats_new(), app.stack[-1].full_notes())),
    ("settings-whatsnew", lambda: app.push(settings_at("whatsnew"))),
    ("widgets-gallery", lambda: app.push(WidgetsGallery(app))),
    ("spotlight-gallery", lambda: app.push(SpotlightGallery(app))),
    ("game-page", lambda: game_page()),
    ("game-page-here", lambda: game_page(here=True)),
    ("game-page-versions", lambda: game_versions()),
    ("game-page-versions-many", lambda: game_versions(many=9)),
    ("game-versions", lambda: game_versions(then=lambda: app.dispatch("y"))),
    ("game-list-versions", lambda: game_versions(page=False)),
    ("game-page-plain", lambda: game_page(plain=True)),
    ("game-page-soundtrack", lambda: game_soundtrack()),
    ("game-page-soundtrack-actions", lambda: game_soundtrack(menu=True)),
    ("game-page-actions", lambda: (game_page(here=True), setattr(app, "_after", lambda: app.dispatch("x")))),
    ("game-achievements-actions", lambda: game_achievements(menu=True)),
    ("game-achievements", lambda: game_achievements(sel=1)),
    ("game-walkthrough", lambda: game_walkthrough()),
    ("game-walkthrough-map", lambda: game_walkthrough(top=62)),
    # a guide's own braces: a table of controls written "{A}" stays text, in its columns
    ("game-walkthrough-braces", lambda: game_walkthrough(lines=BRACES_GUIDE)),
    ("game-walkthrough-actions", lambda: game_walkthrough(menu=True)),
    # on the box with no save, and RomM holds yours: About's fact, and Bring my save from RomM in its Actions
    ("game-save", lambda: game_save()),
    ("game-save-actions", lambda: game_save(menu=True)),
    # RomM keeps patches for a game on the box: Patches in its Actions, the question before one goes
    # on, About's Patch fact once it is, and the menu with the way back to the game as it is
    ("game-patches-actions", lambda: game_patches("actions")),
    ("game-patches-ask", lambda: game_patches("ask")),
    ("game-patches-ask-save", lambda: game_patches("ask-save")),
    ("game-patches-on", lambda: game_patches("page")),
    ("game-patches-menu", lambda: game_patches("menu")),
    ("game-patches-actions-on", lambda: game_patches("actions-on")),
    ("game-achievements-unearned", lambda: game_achievements(sel=7)),
    ("game-page-shots", lambda: game_page_tab("shots")),
    ("shot-viewer", lambda: shot_viewer("Gravity Wave")),
    ("shot-viewer-clean", lambda: shot_viewer(hints=False)),
    ("game-page-achievements-tab", lambda: game_page_tab("ach")),
    ("game-page-notes", lambda: game_page_tab("notes")),
    ("game-page-downloading", lambda: game_page_job("downloading", tab="notes")),
    ("game-page-queued", lambda: game_page_job("queued")),
    ("game-page-paused", lambda: game_page_job("paused")),
    ("game-page-failed", lambda: game_page_job("failed")),
    ("game-page-unpacking", lambda: game_page_job("unpacking")),
    ("game-page-no-system", lambda: game_page_nosystem()),
    ("switch-page", lambda: switch_page()),
    ("switch-download", lambda: switch_page(then=lambda: app.dispatch("ok"))),
    ("switch-download-no-eden", lambda: switch_page(state=None, then=lambda: app.dispatch("ok"))),
    ("switch-eden-confirm", lambda: switch_page(state="found", then=lambda: (
        app.dispatch("ok"), setattr(app, "_after", lambda: app.dispatch("ok"))))),
    ("switch-actions", lambda: switch_page(here=True, then=lambda: app.dispatch("x"))),
    ("switch-page-here", lambda: switch_page(here=True, extras_here=True)),
    ("switch-actions-here", lambda: switch_page(here=True, extras_here=True, then=lambda: app.dispatch("x"))),
    ("toast", lambda: app.toast(TN("Picked %s game (%s) — check the list, then {X} to delete them",
                                     "Picked %s games (%s) — check the list, then {X} to delete them", 3) % ("3", "4.2 GB"))),
    ("confirm-long-verb", lambda: setattr(app, "modal", rb.Confirm(
        app, T("Go back to %s?") % "v0.9.0+n20261013.1653.af9aecd", T("Swaps the previous version back in, then restarts."),
        T("Go back and restart"), lambda: None, danger=True))),
    # the real flow: three games picked in Games from RomM, X, "Delete 3 picked": the dialog names them
    ("home-quit", lambda: app.request_quit(ask=True)),
    ("confirm-danger", lambda: (install_some(), app.push(rb.OnThisBoxScreen(app)), app.push(rb.InstalledScreen(app)),
                                setattr(app, "_after", lambda: (setattr(app.stack[-1], "picking", True), [
                                    app.dispatch(k) for k in ("ok", "down", "ok", "down", "ok", "x")], pick_last())))),
    ("confirm-long-title", lambda: setattr(app, "modal", rb.Confirm(
        app, T("Download %s again?") % "Copper Lighthouse (USA) (Disc 1)", T("Missing file: %s") %
        "Copper Lighthouse (USA) (Disc 1) (Track 2).bin" + ". " + T("RomM's copy of the game is downloaded into its folder again."),
        T("Download again"), lambda: None))),
    ("delete-confirm-media", delete_with_media),
    ("check-games-notes", lambda: (fake_audit(), fake_unseen(), app.push(rb.OnThisBoxScreen(app)),
                                   app.push(rb.CheckScreen(app)),
                                   setattr(app, "_after", lambda: app.stack[-1].__setattr__(
                                       "sel", len(app.stack[-1].listed()) - 1)))),
]

def audit_running():
    """Check games while a check runs: the check's own worker not started (it would finish and
    close the screen before the shot), the file it's on made up."""
    app.push(rb.OnThisBoxScreen(app))
    app.push(rb.CheckScreen(app))
    app.bg = lambda *a, **k: None
    try:
        scr = rb.AuditScreen(app)
    finally:
        del app.bg
    scr.where, scr.t0 = "roms/psx/Amber Aviary Rally.chd", time.time() - 83
    app.push(scr)


# The tool screens' finished states (On this box's tools, Compare, Credits): loading and empty.
SCENES += [
    ("check-running", audit_running),
    ("conversions-empty", lambda: (no_conversions(), app.push(rb.OnThisBoxScreen(app)),
                                   app.push(rb.ConversionsScreen(app)))),
    ("credits-last", lambda: (app.push(rb.CreditsScreen(app)),
                              setattr(app, "_after", lambda: [app.dispatch("r1") for _ in range(2)]))),
]

# Settings in the List look: a destructive confirm from a section, a section at its last tab, a long menu
SCENES += [
    ("settings-reset", lambda: (app.push(settings_at("resetcfg")), app.stack[-1].action("ok"))),
    ("settings-updates-tabs", lambda: app.push(settings_at("whatsnew"))),
    ("menu-long", lambda: setattr(app, "modal", rb.ActionMenu(app, T("Game night"), [
        (T("Open"), "", lambda: None),
        (T("Compare with RomM"), T("Which games here match RomM's, which RomM has newer"), lambda: None),
        (T("Download the rest"), T("Picked %s game (%s) — check the list, then {X} to delete them") % ("3", "4.2 GB"),
         lambda: None),
        None,
        (T("Sounds"), "", lambda d: None, T("Quiet"), "choice"),
        (T("Popups in the app"), "", lambda: None, True, "switch"),
        (T("Not available"), T("Turning it on downloads wuatool once"), None)]))),
]


def welcome_loading(error=None):
    """Welcome's last step: the library loading, or (error) RomM answered but the list didn't come."""
    HOME.setdefault("home", app.stack[0])              # (home_restore puts app.error back)
    HOME.setdefault("app", (app.recs, getattr(app, "recs_state", "done"), app.platforms, app.platform_by_id,
                            app.error, app.status))
    app.error = error
    w = rb.WelcomeScreen(app, step=2)
    w.done = True                                      # (the harness's library is in: stay on the step)
    app.push(w)


def welcome_rejected():
    """Welcome opened for a token RomM turned away: the code to scan, saying why it's back."""
    w = rb.WelcomeScreen(app, step=1, rejected=True)
    w.pair_view, w.pairing_for = "scan", app.cfg["url"]
    fixed_pairing(w.pairing)
    app.push(w)


def device_pair_waiting():
    """Pair by scanning a code, while RomM is asked for one."""
    app.push(rb.SettingsScreen(app))
    scr = rb.DevicePairScreen(app)
    scr.pairing.gen += 1                                # RomM's own answer, if it comes, is dropped
    scr.pairing.flow = scr.pairing.qr = scr.pairing.error = None
    app.push(scr)


# Welcome and pairing's other states: the library loading or failing, a token turned away, a code on its way
SCENES += [
    ("welcome-loading", lambda: welcome_loading()),
    ("welcome-load-error", lambda: welcome_loading(T("Couldn't reach the server: timed out"))),
    ("welcome-rejected", welcome_rejected),
    ("welcome-scan-error", lambda: (welcome_at(step=1, url="https://romm.example.com", pair="scan"),
                                    fixed_pairing(app.stack[-1].pairing, T("The pairing was refused in RomM")))),
    ("device-pair-waiting", device_pair_waiting),
]


def game_night_as(state):
    """Game night with nothing rolled yet: "rolling" (the first roll still out), "error" (it failed)."""
    app.night_opts = {"players": 0, "here": False}
    bg = app.bg
    app.bg = lambda *a, **k: None                 # the roll never comes back: the state is set here
    try:
        scr = rb.GameNightScreen(app, rb.Scope.library(app))
    finally:
        app.bg = bg
    if state == "error":
        scr.rolling, scr.error = False, T("RomM didn't answer in time")
    app.push(scr)


SCENES += [
    ("game-night-rolling", lambda: game_night_as("rolling")),
    ("game-night-error", lambda: game_night_as("error")),
    ("game-night-players", lambda: game_night(players=2, then=lambda: setattr(app.stack[-1], "sel", 1))),
]



SCENES += [
    ("games-list", lambda: game_list_at()),
    ("games-covers", lambda: game_list_at(look="covers")),
    ("games-compact", lambda: game_list_at(look="compact", sel=3)),
    ("games-compact-here", lambda: game_list_at(look="compact", tab=1, sel=1, here=(0, 1, 2, 4, 5, 8))),
    ("games-here", lambda: game_list_at(tab=1, sel=1, here=(0, 1, 2, 4, 5, 8))),
    ("games-away", lambda: game_list_at(tab=2, sel=0)),
    ("games-away-covers", lambda: game_list_at(look="covers", tab=2, sel=3)),
    ("games-failed-row", lambda: game_list_at(failed=3, sel=3)),
    ("games-none-here", lambda: game_list_at(rows=(5, 7, 8, 9), here=(), busy=None, tab=1)),
    ("games-load-failed", lambda: game_list_at(fail_load=True)),
    ("games-menu", lambda: game_list_at(sel=1, menu=True)),
    ("games-menu-away", lambda: game_list_at(sel=0, menu=True)),
    # the menu's other tabs (R): what acts on the whole list, then what changes the view
    ("games-menu-list", lambda: game_list_at(sel=1, menu=True, menu_tab=1)),
    ("games-menu-view", lambda: game_list_at(sel=1, menu=True, menu_tab=2)),
    ("games-menu-away-list", lambda: game_list_at(sel=0, menu=True, menu_tab=1)),
    ("games-menu-away-view", lambda: game_list_at(sel=0, menu=True, menu_tab=2)),
    ("games-search", lambda: game_list_at(search="amber", sel=0)),
    ("games-search-one", lambda: game_list_at(search="adipiscing alley", sel=0)),     # one entry, still marked "+4"
    ("games-search-none", lambda: game_list_at(search="zzq")),
    ("games-recent", lambda: game_list_at(sort="added", sel=0, look="covers")),
    ("games-rated", lambda: game_list_at(order="rating", sel=0, here=(), busy=None)),
    ("games-by-date", lambda: game_list_at(order="released", sel=0, here=(), busy=None)),
    ("games-by-played", lambda: game_list_at(search="a", order="played", sel=0, here=(), busy=None)),
    ("games-by-length", lambda: game_list_at(my="backlog", order="length", sel=0, here=(), busy=None)),
    ("games-by-name-back", lambda: game_list_at(order=rb.gamesort.Order("name", True), sel=0, here=(), busy=None)),
    ("games-sorted-view", lambda: game_list_at(order="size", sel=0, menu=True, menu_tab=2)),
    ("games-sort-by", lambda: game_list_at(order="released", sel=0, here=(), busy=None, fields=True)),
    ("games-fixed", lambda: game_list_at(rows=(0, 1, 2, 3, 4, 5, 6, 7, 8))),
    # one entry per game (the mock's region copies, on Game Boy Color): RomM's pick of each, "+N" for the rest;
    # -here: the Japan copy is on the box, so the entry is that one; -menu: X leads to the other versions
    ("games-one", lambda: game_list_at(system="gbc", here=(), busy=None, sel=0)),
    ("games-one-covers", lambda: game_list_at(system="gbc", look="covers", here=(), busy=None, sel=0)),
    ("games-one-compact", lambda: game_list_at(system="gbc", look="compact", here=(), busy=None, sel=1)),
    ("games-one-here", lambda: game_list_at(system="gbc", here=(2,), busy=None, sel=0)),
    ("games-one-menu", lambda: game_list_at(system="gbc", here=(), busy=None, sel=0, menu=True)),
    ("games-one-off", lambda: (app.cfg.update(one_per_game=False),
                               game_list_at(system="gbc", here=(), busy=None, sel=0))),
    ("games-collection-covers", lambda: collections_at(1, 4, inside=True) or app.cfg.update(game_look="covers")),
    ("mylist-backlog-covers", lambda: (install_backlog(), app.cfg.update(game_look="covers"),
                                       app.push(rb.BacklogScreen(app)))),
    ("mylist-backlog-away", lambda: (install_backlog(), app.push(rb.BacklogScreen(app)),
                                     setattr(app, "_after", lambda: app.stack[-1].set_box_filter(2)))),
    ("mylist-search", lambda: (install_backlog(), app.push(rb.BacklogScreen(app)),
                               setattr(app, "_after", lambda: (app.dispatch("y"), setattr(app.stack[-1], "query", "an"),
                                                               setattr(app.stack[-1], "pending_at", time.time() - 1))))),
]
wanted = set(filter(None, args.scenes.split(",")))
# The Themes page's examples: a theme each, on one of the main screens (screenshots/themes/).
THEME_SCENES = {"synthwave": ("synthwave", "home"), "brick": ("dmg", "collections"),
                "playstation-oled": ("playstation_oled", "game-page"), "xbox": ("xbox", "downloads"),
                "kyoto": ("nintendo", "game-night"), "high-contrast-light": ("high_contrast_light", "settings")}


def themed(theme_key, scene):
    rb.apply_theme(theme_key)              # reset() puts the app's own theme back for the next scene
    ALL_SCENES[scene]()


SCENES += [("theme-" + name, lambda t=t, sc=sc: themed(t, sc)) for name, (t, sc) in THEME_SCENES.items()]
ALL_SCENES = dict(SCENES)
SCENES = [s for s in SCENES if not wanted or s[0] in wanted]


BASE = {}


def _box_files():
    out = set()
    for root, _dirs, files in os.walk(R):
        out.update(os.path.join(root, f) for f in files)
    return out


def _lib_files():
    st = rommlib.STATE_PATH
    return [st, st + ".changes", st + ".bak"]


def back_to_base():
    """Every scene starts from one state of the box (so Home's "On this box" count, the queue in
    the top bar and the ticks agree from scene to scene): the games install_some() put here at the
    first scene, no others, and the downloads queue as it was then. What a scene added (files,
    install records, jobs) goes before the next one is set up."""
    if not BASE:
        install_some()
        BASE["files"] = _box_files()
        BASE["lib"] = {p: open(p, "rb").read() for p in _lib_files() if os.path.exists(p)}
        BASE["jobs"] = list(app.downloader.jobs)
        return
    for p in _box_files() - BASE["files"]:
        try:
            os.remove(p)
        except OSError:
            pass
    for p in _lib_files():
        if p in BASE["lib"]:
            with open(p, "wb") as f:
                f.write(BASE["lib"][p])
        elif os.path.exists(p):
            os.remove(p)
    lib = app.library
    with lib.lock:
        lib._sig, lib._fps = None, None
        lib._stems.clear()
        lib._reload()
    app.downloader.jobs[:] = BASE["jobs"]


def pick_last():
    """Choose the open menu's last row (Delete: always last, after a rule)."""
    m = app.modal
    m.sel = max(i for i, e in enumerate(m.entries) if e)
    m.action("ok")


def reset():
    back_to_base()
    patches_off()
    elsewhere_restore()
    if os.path.exists(ENC3DS):
        os.remove(ENC3DS)
    del app.stack[1:]
    home_restore()
    app.api.__dict__.pop("user_list", None)      # my_list's stand-in
    app.stack[0].focus = None
    rb.apply_theme(app.theme_key())          # a theme a picker scene previewed
    app.modal = None
    app.work = None                               # the batch scenes' state
    app.toasts = []
    app._after = None
    if app.api.rom is not _rom_with_members:        # game_versions' stand-in
        app.api.rom = _rom_with_members
        app.details.clear()
    if os.environ.pop("ROMM_BROWSER_ES_SYSTEMS", None):     # a Switch scene's Eden
        app.eden_state(fresh=True)
        app.platforms = [p for p in app.platforms if p.get("fs_slug") != "switch"]
        app.platform_by_id = {p["id"]: p for p in app.platforms}
    app.downloader.hold = True
    app.cfg["keep_free_gb"] = KEEP_FREE
    app.cfg["collections_look"] = "cards"
    app.cfg["game_look"] = rommlib.DEFAULT_CONFIG["game_look"]     # the game list scenes' look
    app.cfg["one_per_game"] = rommlib.DEFAULT_CONFIG["one_per_game"]
    game_list_restore()
    app.cfg["menu_music"] = False                 # the Music scenes' state
    app.cfg["sounds"] = app.cfg["popup_sounds"] = "normal"    # settings-sounds' Quiet and Off
    for p in (rommlib.music_state_path(), rommlib.music_sources_path()):
        if os.path.exists(p):
            os.remove(p)
    app.music["result"] = {}
    app.player.stop()                             # the Play music scenes' state
    app.player.queue, app.player.order, app.player.shuffle, app.player.error, app.player.out = [], [], False, "", None
    rommlib.orbis_supported, rommlib.not_unpacked = PS4_REAL      # ps4_packages' stand-ins
    app.downloader.jobs[:] = [j for j in app.downloader.jobs if j.rom["id"] != PS4_ROM["id"]]
    rommlib.VERSION_LABEL = VERSION_LABEL         # a nightly's label (whats-new-nightly)
    app.downloader.jobs[:] = [j for j in app.downloader.jobs if j not in GAME_JOB]     # the game page's download states
    GAME_JOB[:] = []


VERSION_LABEL = rommlib.VERSION_LABEL
KEEP_FREE = app.cfg.get("keep_free_gb", 20)
bad_tokens = set()
failures = []
results = {}
plan = [(st, name, setup) for st in args.styles.split(",") for name, setup in SCENES]
state = {"i": -1, "phase": "boot", "frames": 0}
SETTLE_FRAMES = 3                                  # consecutive settled frames before a scene is drawn


def set_style(st):
    rb.INPUT_MODE["kb"] = st == "kb"
    app.cfg["button_style"] = "xbox" if st == "kb" else st
    app.apply_config()


def step(app_):
    if state["phase"] == "boot":                   # until the platform list is in
        state["frames"] += 1
        if app.loaded or state["frames"] > 600:
            state["phase"] = "setup"
        return []
    if state["i"] >= len(plan):
        app.running = False
        return []
    if state["phase"] == "setup":
        state["i"] += 1
        if state["i"] >= len(plan):
            app.running = False
            return []
        st, name, setup = plan[state["i"]]
        rb.draw.AUDIT_SCENE[0] = name
        reset()
        set_style(st)
        try:
            setup()
        except Exception as e:                     # record and move on
            failures.append((st, name, "setup: %r" % e))
            state["phase"] = "setup"
            return []
        state["phase"], state["frames"] = "wait", 0
        return []
    st, name, _ = plan[state["i"]]
    state["frames"] += 1
    # let background loads land: fixed 25 (+25 after _after) frames with --fixed-wait; otherwise as
    # soon as the app has settled for SETTLE_FRAMES frames in a row, those same frame counts the upper bound
    calm = state["calm"] = state.get("calm", 0) + 1 if not args.fixed_wait and settled() else 0
    if getattr(app, "_after", None) and (state["frames"] == 25 or calm >= SETTLE_FRAMES):
        after, app._after = app._after, None
        state["calm"] = 0
        try:
            after()
        except Exception as e:
            failures.append((st, name, "after: %r" % e))
        return []
    if state["frames"] < (50 if args.fixed_wait else 200) and (args.fixed_wait or calm < SETTLE_FRAMES or app._after):
        return []
    state["calm"] = 0
    try:
        for tok, _ in app.stack[-1].hints():
            if tok not in rb.TOKENS:
                bad_tokens.add((name, tok))
        if name != "toast":
            app.toasts = []                        # messages from earlier steps would cover the screen
        rb.draw.fit_frame()
        app.draw()
        if FIT:
            fit_scene(st, name)
        d = os.path.join(args.out, st)
        os.makedirs(d, exist_ok=True)
        pygame.image.save(app.canvas, os.path.join(d, name + ".png"))
        differs = None
        for _ in range(4 if args.gpu else 0):      # a live scene (a download) may move on between the two
            differs = same_on_gpu()
            if not differs:
                break
            app.draw()
        if differs:
            failures.append((st, name, differs))
            pygame.image.save(gpu_state["differs"], os.path.join(d, name + ".gpu.png"))
        results.setdefault(name, []).append(st)
    except Exception as e:
        failures.append((st, name, "draw: %r" % e))
    state["phase"] = "setup"
    return []


def same_on_gpu():
    """Draw the frame again on the GPU canvas and compare: None, or what differs."""
    cpu, size = app.canvas, app.canvas.get_size()
    if "screen" not in gpu_state:
        os.environ.setdefault("ROMM_BROWSER_RENDERER", "software")
        gpu_state["screen"] = rb.gpu.open_gpu("shots", size, vsync=False)
    scr = gpu_state["screen"]
    app.canvas = scr.canvas or scr.make_canvas(size)
    try:
        app.draw()
        scr.present(rb.theme.BG, flip=False)
        drawn = scr.renderer.to_surface()
        mark = app.canvas.mark()
        app.draw()
        again = app.canvas.mark()
        scr.present(rb.theme.BG, flip=False)
        if mark != again and pygame.image.tobytes(scr.renderer.to_surface(), "RGB") == pygame.image.tobytes(drawn, "RGB"):
            gpu_state["differs"] = drawn
            return "the same picture is made of new images every frame: the screen never rests (App.Rest)"
    finally:
        app.canvas = cpu
    a, b = pygame.image.tobytes(cpu, "RGB"), pygame.image.tobytes(drawn, "RGB")
    if a == b:
        return None
    from PIL import Image, ImageChops
    d = ImageChops.difference(Image.frombytes("RGB", size, a), Image.frombytes("RGB", size, b))
    worst = max(hi for _, hi in d.getextrema())
    r, g, b = d.split()
    off = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > GPU_OFF else 0)
    if off.getbbox() is None:
        return None
    gpu_state["differs"] = drawn
    return "the GPU canvas differs by up to %d in %s" % (worst, off.getbbox())


FIT = rommlib.FIT_CHECK["on"]          # ROMM_BROWSER_FIT=1: what didn't fit, per scene, in fit.txt / fit.json
fit_found = []


def fit_scene(st, name):
    """The fit check's findings in the frame just drawn (rbui/draw.py: fit_note, fit_overlaps)."""
    seen = set()
    for n in rb.draw.FIT["notes"]:
        k = (n["kind"], n["text"], n["where"])
        if k not in seen:
            seen.add(k)
            fit_found.append(dict(n, style=st, scene=name, rect=None))
    for s_, other, where, (w, h) in rb.draw.fit_overlaps():
        fit_found.append({"kind": "overlap", "text": s_, "other": other, "where": where[0], "via": where[1],
                          "need": round(min(w, h), 1), "room": None, "size": None, "style": st, "scene": name})


GPU_OFF = 6                 # a blended pixel may be this far off (each side rounds in its own way)
gpu_state = {}

try:
    app.run(step)
finally:
    es.close()
    mock.terminate()

# contact sheet
styles = args.styles.split(",")
os.makedirs(args.out, exist_ok=True)
with open(os.path.join(args.out, "index.html"), "w") as f:
    f.write("<!doctype html><meta charset=utf-8><title>RomM-o-Cera screens</title>"
            "<style>body{background:#111;color:#ddd;font:14px sans-serif}img{width:100%%;border:1px solid #333}"
            "table{border-collapse:collapse;width:100%%}td{vertical-align:top;padding:4px;width:%d%%}</style>"
            % (100 // max(1, len(styles))))
    f.write("<table><tr>" + "".join("<th>%s</th>" % html.escape(s) for s in styles) + "</tr>")
    for name, _ in SCENES:
        f.write("<tr><td colspan=%d><h3>%s</h3></td></tr><tr>" % (len(styles), html.escape(name)))
        for st in styles:
            f.write("<td><img src='%s/%s.png' loading=lazy></td>" % (st, name))
        f.write("</tr>")
    f.write("</table>")
README_SET = {"home": "home", "platforms": "platforms", "game-list": "game-list", "list-menu": "menu",
              "search": "search", "manage": "manage", "on-this-box": "on-this-box", "downloads": "downloads",
              "settings-compression": "settings", "collections": "collections", "collections-kept": "collections-kept",
              "conversions": "conversions", "free-up": "free-up", "credits": "credits",
              "compress-system": "compress", "theme-picker": "theme-picker", "theme-custom": "custom-theme",
              "game-night": "game-night", "home-recommended": "recommended",
              "music-shelves-genres": "music", "music-play-tracks": "music-playing",
              "platforms-picking": "platforms-picking", "bulk-platforms": "bulk-download",
              "bulk-whole-too-big": "bulk-no-room", "device-pair": "pair", "settings-soundstyle": "sounds",
              "games-from-elsewhere": "games-from-elsewhere"}
if args.readme:
    import shutil
    dst = os.path.join(APP, "screenshots")
    for scene, name in README_SET.items():
        src = os.path.join(args.out, "xbox", scene + ".png")
        if os.path.exists(src):
            shutil.copy(src, os.path.join(dst, name + ".png"))
    for name in THEME_SCENES:
        src = os.path.join(args.out, "xbox", "theme-%s.png" % name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(dst, "themes", name + ".png"))
    print("README screenshots updated in", dst)
if rommlib.language() == "xx":       # the audit language: what reached the screen without going through tr()
    seen = sorted(rb.draw.AUDIT_SEEN.items(), key=lambda kv: kv[0].lower())
    with open(os.path.join(args.out, "untranslated.txt"), "w", encoding="utf-8") as f:
        f.write("".join("%5d  %s    [%s]\n" % (n, s_.replace("\n", "\\n"),
                                                " ".join(sorted(rb.draw.AUDIT_WHERE.get(s_, ()))[:3]))
                        for s_, n in seen))
    print("%d strings drawn without tr(): %s" % (len(seen), os.path.join(args.out, "untranslated.txt")))
    # ...and the values trv() translated that no N_() (or tr()) marks: the catalog won't have them
    sys.path.insert(0, os.path.join(APP, "tools"))
    import i18n as i18n_tool
    marked = {k[1] for k in i18n_tool.extract()[0]}
    loose = sorted((s_ for s_ in rommlib.TRV_SEEN if isinstance(s_, str) and s_ not in marked), key=str.lower)
    with open(os.path.join(args.out, "unmarked-values.txt"), "w", encoding="utf-8") as f:
        f.write("".join("%s\n" % s_.replace("\n", "\\n") for s_ in loose))
    print("%d values given to trv() that no N_() marks: %s" % (len(loose), os.path.join(args.out, "unmarked-values.txt")))
if FIT:
    with open(os.path.join(args.out, "fit.json"), "w", encoding="utf-8") as f:
        json.dump({"lang": rommlib.language(), "scale": rb.theme.K, "found": fit_found,
                   "sources": {k: list(v) for k, v in rommlib.FIT_SRC.items()}}, f, ensure_ascii=False, indent=0)
    with open(os.path.join(args.out, "fit.txt"), "w", encoding="utf-8") as f:
        for n in fit_found:
            extra = ("  over: %r" % n["other"]) if n["kind"] == "overlap" else \
                ("  room %s need %s" % (n["room"] if n["room"] is None else int(n["room"]),
                                        n["need"] if n["need"] is None else int(n["need"] + 0.999)))
            f.write("%s/%s\t%s\t%r%s\t[%s%s]\n" % (n["style"], n["scene"], n["kind"], n["text"], extra, n["where"],
                                                    " via " + n["via"] if n.get("via") else ""))
    kinds = {}
    for n in fit_found:
        kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
    print("fit check: %s in %s" % (", ".join("%d %s" % (v, k) for k, v in sorted(kinds.items())) or "nothing",
                                   os.path.join(args.out, "fit.txt")))
print("%d screenshots in %s (%d scenes x %d styles)" % (sum(len(v) for v in results.values()), args.out,
                                                        len(SCENES), len(styles)))
for f_ in failures:
    print("FAIL", *f_)
for b in sorted(bad_tokens):
    print("UNKNOWN HINT TOKEN", *b)
sys.exit(1 if failures or bad_tokens else 0)
