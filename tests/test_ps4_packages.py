"""PS4 packages (.pkg) to .ps4 game folders (romm/pkg.py, rb_chd.convert_ps4pkg) and Orbis, the
separate tool that unpacks them. Every package is made up: a real header, then nothing Orbis could
read. Orbis is a stand-in that says and exits as v0.6.0 did on homebrew packages, good and broken."""
import hashlib
import json
import os
import struct
import sys

import pytest

import rommlib
from romm import tools as T

GAME, UPDATE, DLC = (0x1A, 0x0A000000), (0x1A, 0x60000000), (0x1B, 0x0A000000)
def sfo(**kv):
    keys, data, idx = b"", b"", b""
    for k, v in sorted(kv.items()):
        b = v.encode() + b"\0"
        idx += struct.pack("<HHIII", len(keys), 0x0204, len(b), len(b), len(data))
        keys, data = keys + k.encode() + b"\0", data + b
    at = 20 + len(idx)
    return b"\0PSF" + struct.pack("<IIII", 0x101, at, at + len(keys), len(kv)) + idx + keys + data


FILES = {"eboot.bin": b"\x7fELF" + b"e" * 900, "sce_sys/param.sfo": sfo(TITLE_ID="LOAD00001", CATEGORY="gd"),
         "assets/Lorem 50%.dat": b"d" * 5000}
NEW = {"eboot.bin": b"\x7fELF" + b"E" * 700, "sce_sys/param.sfo": sfo(TITLE_ID="LOAD00001", CATEGORY="gd", APP_VER="01.09"), "assets/new.dat": b"n" * 300}
ADDON = {"sce_sys/param.sfo": b"\0PSF" + b"a" * 40, "extra.dat": b"x" * 200}
LICENCE = "warning: skipped sce_sys/license.info: no decryption key for slot 2\n"

FAKE = r'''#!%s
import json, os, sys
cmd, src, mode = sys.argv[1], next((a for a in sys.argv[2:] if a.endswith(".pkg")), ""), os.environ.get("FAKE_ORBIS", "")
if cmd == "--version":
    print("orbis 0.6.0"); sys.exit(0)
h = open(src, "rb").read(0x80) if src else b""
what = "dlc" if h[0x77:0x78] in (b"\x1b", b"\x1c") else "update" if h[0x78:0x79] == b"\x60" else "game"
if what != "game":                                   # what goes wrong with the update or add-on alone
    mode = os.environ.get("FAKE_" + what.upper(), "")
FILES = {k: bytes.fromhex(v) for k, v in json.loads(os.environ["FAKE_FILES"])[what].items()}
def end(rc, err):
    sys.stderr.write(err); sys.exit(rc)
LICENCE = "warning: skipped sce_sys/license.info: no decryption key for slot 2\n"
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(cmd + ("" if what == "game" else ":" + what) + "\n")
if cmd == "install":
    assert "--dry-run" in sys.argv and "--merge" in sys.argv and os.path.isfile(os.path.join(sys.argv[sys.argv.index("--base") + 1], "eboot.bin"))
    if mode == "refused":
        end(1, "error: expected a PS4 full-file cumulative or first update package\n")
    sys.exit(0)
if cmd == "list":
    if mode == "locked":
        print(json.dumps({"items": [], "warnings": ["x"]}))
        end(3, "warning: cannot decrypt EKPFS: decryption error\n")
    if mode in ("odd", "strange"):
        end(3, "warning: filesystem unavailable: %%s; showing PKG entries only\\n" %%
            ("cannot open outer PFS: bad superblock" if mode == "odd" else "unsupported thing"))
    items = [{"path": p, "size": len(b), "kind": "file"} for p, b in FILES.items()]
    items += [{"path": "sce_sys/license.info", "size": 512, "kind": "file"}, {"path": "assets", "size": 0, "kind": "directory"}]
    if mode == "nogame":
        items = items[1:]
    print(json.dumps({"items": items, "warnings": []})); sys.exit(0)
if cmd == "verify":
    if mode == "damaged":
        end(1, "error: integrity verification failed: SHA-256 mismatch: PFS image\n")
    if mode == "part":
        end(3, LICENCE + "warning: skipped eboot.bin: no decryption key for slot 2\n")
    end(3, LICENCE + "Incomplete: 3 files checked; 1 entries skipped.\n")
out = sys.argv[sys.argv.index("-o") + 1]
assert what != "update" or "--force" in sys.argv
for p, b in FILES.items():
    if "--metadata-only" in sys.argv and not p.startswith("sce_sys"):
        continue
    q = os.path.join(out, *p.split("/"))
    os.makedirs(os.path.dirname(q), exist_ok=True)
    with open(q, "wb") as f:
        f.write(b[:-1] if mode == "short" and p.startswith("assets") else b)
    if mode == "full":
        end(1, "error: cannot write to %%s: No space left on device (os error 28)\n" %% q)
end(3, LICENCE + "Incomplete: 3 files extracted; 1 entries skipped.\n")
''' % sys.executable


def make_pkg(path, kind=GAME, size=0x2000, says=None, magic=b"\x7fCNT", cid="LOAD00001_00-LOREMIPSUM000000", ver=None):
    h = bytearray(max(size, 0x438))
    h[:4] = magic
    h[0x40:0x64] = b"IV0000-" + cid.encode()
    if ver:
        b = sfo(APP_VER=ver, CATEGORY="gp")
        struct.pack_into(">I", h, 0x10, 1)
        struct.pack_into(">I", h, 0x18, 0x500)
        struct.pack_into(">6I", h, 0x500, 0x1000, 0, 0, 0, 0x600, len(b))
        h[0x600:0x600 + len(b)] = b
    struct.pack_into(">II", h, 0x74, *kind)
    struct.pack_into(">Q", h, 0x430, says or size)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(bytes(h[:size]))
    return path


@pytest.fixture
def box(isolated, tmp_path, monkeypatch):
    """A box with shadPS4, Orbis (a stand-in) installed and the switch on."""
    import rb_chd
    shad = tmp_path / "shadps4"
    shad.write_bytes(b"")
    monkeypatch.setattr(rommlib, "SHADPS4_BIN", str(shad))
    monkeypatch.setattr(T, "_machine", lambda: "x86_64")
    monkeypatch.setenv("ROMM_BROWSER_TOOLS", str(tmp_path / "tools"))
    exe = tmp_path / "tools" / rommlib.TOOL_ORBIS.folder / "orbis"
    exe.parent.mkdir(parents=True)
    exe.write_text(FAKE)
    exe.chmod(0o755)
    monkeypatch.setenv("FAKE_FILES", json.dumps(
        {n: {k: v.hex() for k, v in f.items()} for n, f in (("game", FILES), ("update", NEW), ("dlc", ADDON))}))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "ran"))
    cfg = dict(rommlib.DEFAULT_CONFIG, ps4_pkg=True, keep_free_gb=0)
    monkeypatch.setattr(rommlib, "load_config", lambda: dict(cfg))
    monkeypatch.setattr(rb_chd, "TOOL_POLL", 0.02)
    monkeypatch.setattr(rb_chd, "running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_busy", lambda app_busy=False, get=None: "")
    monkeypatch.setattr(rb_chd, "finalize_later", lambda: None)

    class Box:
        worker, config, exe_path = rb_chd, cfg, exe
        dir = os.path.join(rommlib.ROMS_ROOT, "ps4")
        library = rommlib.Library()

        def dl(self):
            d = rommlib.Downloader(None, self.library, cfg, persist=False)
            d.es = {"ps4": {".ps4"}}
            return d

        def run(self, j=None):
            rb_chd.main()

        def result(self):
            return rommlib.conversions_state()["results"][-1]

        def ran(self):
            p = tmp_path / "ran"
            return p.read_text().split() if p.exists() else []

        def why(self, *paths):
            return rommlib.not_unpacked("ps4", list(paths), cfg)
    return Box()


def game(stem, *more):
    """What a game folder holds: its files and the empty one EmulationStation lists."""
    out = dict(FILES)
    for m in more:
        out.update(m)
    return dict(out, **{stem + ".ps4": b""})


def tree(root):
    return {os.path.relpath(os.path.join(dp, f), root): open(os.path.join(dp, f), "rb").read()
            for dp, _, fs in os.walk(root) for f in fs}


# ------------------------------------------------------------ what a package is

def test_the_header_says_what_a_package_is(tmp_path):
    p = str(tmp_path / "X.pkg")
    assert rommlib.pkg_check(make_pkg(p)) == {
        "kind": "game", "title_id": "LOAD00001", "size": 0x2000, "content_id": "IV0000-LOAD00001_00-LOREMIPSUM000000",
        "label": "LOREMIPSUM000000", "version": 0, "delta": False, "data": True}
    assert rommlib.pkg_info(make_pkg(p, UPDATE, ver="01.09"))["version"] == 109
    for kw, words in (({"kind": UPDATE}, "a game's update: the game's own package"), ({"kind": (0x1A, 0x00100000)}, "update"),
                      ({"kind": (0x1E, 0)}, "update"), ({"kind": DLC}, "add-on (DLC)"),
                      ({"says": 0x9000}, "cut short"), ({"size": 0x300, "says": 0x300}, "cut short"),
                      ({"magic": b"\x7fPKG"}, "PS3, PSP or PS Vita"), ({"magic": b"Rar!"}, "isn't a PS4 package")):
        with pytest.raises(rommlib.PkgError, match=words.replace("(", r"\(").replace(")", r"\)")):
            rommlib.pkg_check(make_pkg(p, **kw))
    with pytest.raises(rommlib.PkgError, match="can't read it"):
        rommlib.pkg_check(str(tmp_path / "gone.pkg"))


# ------------------------------------------------------------ download to game folder

def test_a_downloaded_package_becomes_the_folder_es_lists(box):
    src = make_pkg(os.path.join(box.dir, "Lorem Quest.pkg"))
    d, j = box.dl(), rommlib.Job({"id": 7, "name": "Lorem Quest"}, "ps4")
    assert d._postprocess_file(j, src) == [src] and j.chd_task
    assert rommlib.needed_to_play("ps4pkg")                     # never "Ready" before it's done
    box.library.mark(j.rom, "ps4", [src], files=[src])
    box.run()
    out = os.path.join(box.dir, "Lorem Quest.ps4game")
    assert os.listdir(box.dir) == ["Lorem Quest.ps4game"] and tree(out) == game("Lorem Quest")
    assert box.ran() == ["list", "verify", "extract"] and box.result()["result"] == "ok" and "note" not in box.result()
    assert rommlib.Library().snapshot()["7"]["paths"] == [out]
    # Batocera 43.1 starts the eboot.bin beside the .ps4 it's given: the file in the folder, never the folder
    listed = os.path.join(out, "Lorem Quest.ps4")
    assert rommlib.play_target(rommlib.Library(), j.rom, "ps4", {"ps4": {".ps4"}}) == (listed, None)
    assert os.path.isfile(os.path.join(os.path.dirname(listed), "eboot.bin"))
    with open(rommlib.GAMELIST_QUEUE) as f:
        assert json.loads(f.readlines()[-1])["rename"] == {src: listed}
    assert box.why(out) is None and rommlib.pkg_folder_check(out, full=True) is None
    os.remove(listed)
    assert "Lorem Quest.ps4" in rommlib.pkg_folder_check(out)[0]


def fetched(box, parts, rom=None):
    """A game folder the app downloaded: [(path in it, make_pkg's arguments)], the game first."""
    rom, folder = rom or {"id": 7, "name": "Lorem Quest"}, os.path.join(box.dir, "Lorem Quest")
    files = [make_pkg(os.path.join(folder, *p.split("/")), **kw) for p, kw in parts]
    d, j = box.dl(), rommlib.Job(rom, "ps4")
    d._postprocess_folder(j, folder)
    assert json.load(open(os.path.join(rommlib.CHD_QUEUE_DIR, j.chd_task)))["sources"] == [files[0]]
    box.library.mark(rom, "ps4", [folder], files=files)
    return folder, files, j


BASE, UP = ("Lorem Quest.pkg", {}), ("update/Lorem Quest v1.09.pkg", {"kind": UPDATE, "ver": "01.09"})
EXTRA = ("dlc/Extra.pkg", {"kind": DLC, "cid": "LOAD00001_00-EXTRALEVEL000001"})


def test_its_update_goes_into_it_and_its_dlc_where_shadps4_looks(box, rb):
    folder, files, j = fetched(box, [BASE, UP, ("update/Lorem Quest v1.02.pkg", {"kind": UPDATE, "ver": "01.02"}), EXTRA,
                                     ("dlc/Key.pkg", {"kind": (0x1C, 0x0A000000), "cid": "LOAD00001_00-UNLOCKTHING00001"})])
    box.run()
    out, dlc = os.path.join(box.dir, "Lorem Quest.ps4game"), os.path.join(box.dir, "DLC", "LOAD00001")
    assert tree(out) == game("Lorem Quest", NEW)                # the update's files win, the rest are the game's
    assert tree(dlc) == {**{"EXTRALEVEL000001/" + k: v for k, v in ADDON.items()},
                         "UNLOCKTHING00001/sce_sys/param.sfo": ADDON["sce_sys/param.sfo"]}
    assert "extract:update" in box.ran() and box.ran().index("verify:update") < box.ran().index("extract")
    assert box.result()["note"] == "with its update 1.09 and 2 DLC"
    # an older update holds nothing the new one doesn't: not merged, kept, and the game's
    assert os.listdir(os.path.join(folder, "update")) == ["Lorem Quest v1.02.pkg"] and os.listdir(folder) == ["update"]
    from rbui.screens.box_data import conversion_rows, result_line
    assert result_line(conversion_rows()[0], "PS4 folder").endswith("with its update 1.09 and 2 DLC")
    lib = rommlib.Library()
    assert sorted(lib.snapshot()["7"]["paths"]) == sorted([out, files[2]] + [os.path.join(dlc, n) for n in os.listdir(dlc)])
    assert rommlib.play_target(lib, j.rom, "ps4", {"ps4": {".ps4"}}) == (os.path.join(out, "Lorem Quest.ps4"), None)
    assert not rommlib.find_leftovers() and [u["path"] for u in rommlib.find_unseen({"ps4": {".ps4"}})] == [files[2]]
    assert [g["name"] for g in rommlib.local_games("ps4") if g["path"].startswith(dlc[:-10])] == []     # (DLC is no game)
    lib.uninstall(j.rom, "ps4")                                 # and deleting the game takes all of it
    assert os.listdir(box.dir) == []


@pytest.mark.parametrize("ours", [True, False])
def test_free_up_space_takes_the_whole_game_not_the_empty_file_es_lists(box, rb, monkeypatch, ours):
    fetched(box, [BASE, EXTRA])
    box.run()
    out = os.path.join(box.dir, "Lorem Quest.ps4game")
    listed, dlc = os.path.join(out, "Lorem Quest.ps4"), os.path.join(box.dir, "DLC", "LOAD00001", "EXTRALEVEL000001")
    theirs = os.path.join(os.path.dirname(dlc), "MINE")
    os.makedirs(theirs)
    open(os.path.join(theirs, "x"), "w").close()
    if not ours:                                                # the app's record is gone: only the game they picked
        box.library.update(lambda inst: inst.clear())
    lib = rommlib.Library()
    monkeypatch.setattr(rommlib._es, "es_game_list", lambda systems=None: [{"system": "ps4", "path": listed, "name": "L"}])
    g, = rb.freeable_games(lib)
    size = sum(map(len, FILES.values()))
    assert g["ours"] == ours and g["size"] == size + (sum(map(len, ADDON.values())) if ours else 0)
    pins = rommlib.pin_files(rommlib.game_files(listed))
    pins.update(rommlib.pin_files(lib.their_files_at([listed], "ps4")))
    gone, freed = rommlib.delete_game("ps4", listed, lib, pins=pins)
    assert freed == g["size"] and not os.path.exists(out) and os.path.exists(dlc) != ours and os.path.exists(theirs)
    assert "7" not in rommlib.Library().snapshot()


def test_free_up_space_takes_the_packages_that_stayed_packed_too(box):
    folder, files, j = fetched(box, [BASE, UP, ("extras/A 60 fps.pkg", {"kind": UPDATE, "ver": "01.09"})])
    box.run()
    open(os.path.join(folder, "mine.txt"), "w").close()
    listed = os.path.join(box.dir, "Lorem Quest.ps4game", "Lorem Quest.ps4")
    assert os.path.exists(files[2])
    rommlib.delete_game("ps4", listed, rommlib.Library(), pins=rommlib.pin_files(rommlib.game_files(listed)), extras=True)
    assert os.listdir(box.dir) == ["Lorem Quest"] and os.listdir(folder) == ["mine.txt"] and not rommlib.Library().snapshot()


def test_the_owners_own_dlc_and_files_stay(box):
    theirs = os.path.join(box.dir, "DLC", "LOAD00001", "EXTRALEVEL000001")
    os.makedirs(theirs)
    open(os.path.join(theirs, "x"), "w").close()
    folder, files, j = fetched(box, [BASE, EXTRA])
    mine = make_pkg(os.path.join(folder, "mine.pkg"), UPDATE, ver="01.50")       # put there by the owner since: never used
    box.run()
    assert os.listdir(theirs) == ["x"]
    assert box.result()["note"] == "Extra.pkg stays packed: shadPS4 has that add-on already (ps4/DLC/LOAD00001/EXTRALEVEL000001)"
    rommlib.Library().uninstall(j.rom, "ps4")
    assert os.listdir(theirs) == ["x"] and os.listdir(folder) == ["mine.pkg"] and os.path.exists(mine)


@pytest.mark.parametrize("env,mode,words", [
    ("FAKE_UPDATE", "locked", "it's a locked PlayStation Store package"), ("FAKE_UPDATE", "damaged", "it's damaged"),
    ("FAKE_UPDATE", "refused", "it only holds the changes to an earlier version"),
    ("FAKE_DLC", "locked", "it's a locked PlayStation Store package"), ("FAKE_DLC", "short", "it didn't unpack whole")])
def test_an_update_or_dlc_that_cant_be_used_never_holds_up_the_game(box, rb, monkeypatch, env, mode, words):
    monkeypatch.setenv(env, mode)
    if env == "FAKE_DLC" and mode == "short":
        ADDON_SHORT = {"sce_sys/param.sfo": b"\0PSF", "assets/x": b"12345"}
        f = json.loads(os.environ["FAKE_FILES"])
        f["dlc"] = {k: v.hex() for k, v in ADDON_SHORT.items()}
        monkeypatch.setenv("FAKE_FILES", json.dumps(f))
    part = UP if env == "FAKE_UPDATE" else EXTRA
    folder, files, j = fetched(box, [BASE, part])
    box.run()
    assert tree(os.path.join(box.dir, "Lorem Quest.ps4game")) == game("Lorem Quest") and os.path.exists(files[1])
    assert not os.path.exists(os.path.join(box.dir, "DLC"))
    assert box.result()["result"] == "ok"
    assert box.result()["note"].startswith("%s stays packed: %s" % (os.path.basename(files[1]), words))
    import pygame
    pygame.init()
    app = rb.App(None, headless=True)
    app.cfg, app.library = box.config, rommlib.Library()
    j.state, j.message = rommlib.Job.DONE, "Ready to play"
    scr = rb.DownloadsScreen(app)
    assert scr.status(j)[0] == "Ready to play" and words in scr.detail(j)[0] and scr.detail(j)[1] == rb.theme.AMBER
    app.library.uninstall(j.rom, "ps4")
    assert os.listdir(box.dir) == []


def test_an_update_that_stops_halfway_leaves_every_package(box, monkeypatch):
    monkeypatch.setenv("FAKE_UPDATE", "full")                   # the drive fills while it's going in
    folder, files, j = fetched(box, [BASE, UP])
    box.run()
    assert all(os.path.exists(p) for p in files) and os.listdir(box.dir) == ["Lorem Quest"]
    assert box.why(folder).startswith("adding its update: the drive filled up")


def test_of_several_updates_the_one_romm_calls_the_update_is_used(box):
    """A modded copy of the same version kept in another folder isn't taken for it, nor another edition's."""
    folder, files, j = fetched(box, [BASE, ("extras/A 60 fps.pkg", {"kind": UPDATE, "ver": "01.09"}), UP,
                                     ("update/US.pkg", {"kind": UPDATE, "ver": "01.10", "cid": "LOAD00001_00-LOREMIPSUM000001"})])
    assert rommlib.pkg_parts(files[0]) == ([files[2], files[1]], [])
    box.run()
    assert box.result()["note"] == "with its update 1.09" and not os.path.exists(files[2])
    assert os.path.exists(files[1]) and os.path.exists(files[3])


def test_romm_gives_a_ps4_game_with_its_newest_update_and_dlc():
    def f(name, cat=None, sub=""):
        return {"id": 1, "file_name": name, "category": cat, "full_path": "roms/ps4/L/%s%s" % (sub, name), "file_size_bytes": 1}
    rom = {"platform_slug": "ps4", "full_path": "roms/ps4/L", "files": [
        f("L.pkg"), f("L [v01.09].pkg", "update", "update/"), f("L [v01.10].pkg", "update", "update/"),
        f("L DLC.pkg", "dlc", "dlc/"), f("guide.pdf", "manual", "manual/")]}
    names = lambda r: [x["file_name"] for x in rommlib.romm_game_files(r)]
    assert names(rom) == ["L.pkg", "L [v01.10].pkg", "L DLC.pkg"]
    assert names(dict(rom, files=rom["files"] + [f("odd.pkg", "update", "update/")]))[1:4] == [
        "L [v01.09].pkg", "L [v01.10].pkg", "odd.pkg"]          # which is newest can't be told: all, the header tells
    assert names(dict(rom, platform_slug="ps3")) == ["L.pkg"]   # RPCS3 installs its own
    assert names(dict(rom, files=[f("L.zar")] + rom["files"][1:])) == ["L.zar"]       # nothing to merge it into


def test_a_zipped_package_is_unpacked_twice(box):
    import zipfile
    pkg = make_pkg(os.path.join(box.dir, "tmp", "Lorem.pkg"))
    z = os.path.join(box.dir, "Lorem.zip")
    with zipfile.ZipFile(z, "w") as f:
        f.write(pkg, "Lorem.pkg")
    os.remove(pkg)
    os.rmdir(os.path.dirname(pkg))
    d, j = box.dl(), rommlib.Job({"id": 7, "name": "Lorem"}, "ps4")
    assert d._postprocess_file(j, z) == [os.path.join(box.dir, "Lorem.pkg")] and j.chd_task
    box.run()
    assert os.listdir(box.dir) == ["Lorem.ps4game"]


def test_packages_already_here_through_compress(box):
    import rb_chd_plan
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"))
    make_pkg(os.path.join(box.dir, "Lorem update.pkg"), UPDATE)
    for p in (src, os.path.join(box.dir, "Lorem update.pkg")):
        os.utime(p, (1, 1))
    skipped = []
    got = rb_chd_plan.candidates(["ps4"], box.config, skipped)
    assert [(c["mode"], c["files"], c["enabled"]) for c in got] == [("ps4pkg", [src], True)]
    assert skipped == []                                        # its update goes with it
    assert rb_chd_plan.queue(got) == 1
    box.run()
    assert os.listdir(box.dir) == ["Lorem.ps4game"] and tree(os.path.join(box.dir, "Lorem.ps4game")) == game("Lorem", NEW)
    make_pkg(src, UPDATE)
    os.utime(src, (1, 1))
    assert rb_chd_plan.candidates(["ps4"], box.config, skipped) == [] and "the game's own package isn't with it" in skipped[0][2]


def test_compress_unpacks_a_game_with_its_update_as_a_download_does(box):
    """Turned on after the download: the game lands beside its folder, and plays."""
    import rb_chd_plan
    folder = os.path.join(box.dir, "Lorem Quest")
    base, upd = os.path.join(folder, "Lorem Quest.pkg"), os.path.join(folder, "A update.pkg")
    for p, k in ((base, GAME), (upd, UPDATE)):
        os.utime(make_pkg(p, k), (1, 1))
    rom = {"id": 7, "name": "Lorem Quest"}
    box.library.mark(rom, "ps4", [folder], files=[base, upd])
    assert rb_chd_plan.queue(rb_chd_plan.candidates(["ps4"], box.config, [])) == 1
    box.run()
    out = os.path.join(box.dir, "Lorem Quest.ps4game")
    assert tree(out) == game("Lorem Quest", NEW) and not os.path.exists(folder)
    lib = rommlib.Library()
    assert lib.snapshot()["7"]["paths"] == [out]
    assert rommlib.play_target(lib, rom, "ps4", {"ps4": {".ps4"}}) == (os.path.join(out, "Lorem Quest.ps4"), None)


def test_in_the_owners_own_folders_the_game_stays_where_they_put_it(box):
    import rb_chd_plan
    src = make_pkg(os.path.join(box.dir, "Stuff", "Homebrew", "thing.pkg"))
    os.utime(src, (1, 1))
    keep = [os.path.join(box.dir, "Stuff", "Other.ps4", "savedata"), os.path.join(box.dir, "Stuff", "empty")]
    for d in keep:
        os.makedirs(d)
    assert rb_chd_plan.queue(rb_chd_plan.candidates(["ps4"], box.config, [])) == 1
    box.run()
    assert os.listdir(os.path.dirname(src)) == ["thing.ps4game"] and all(os.path.isdir(d) for d in keep)


def test_one_already_unpacked_is_never_replaced_and_reads_plainly(box):
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"))
    theirs = os.path.join(box.dir, "Lorem.ps4game")
    os.makedirs(theirs)
    open(os.path.join(theirs, "x"), "w").close()
    d, j = box.dl(), rommlib.Job({"id": 7, "name": "Lorem"}, "ps4")
    d._postprocess_file(j, src)
    box.run()
    assert os.listdir(theirs) == ["x"] and os.path.exists(src)
    assert box.why(src).startswith("a folder named Lorem.ps4game is already here")


def test_the_popup_after_a_background_download_never_says_ready_too_soon(box):
    import rb_dl
    from types import SimpleNamespace as NS
    n = rb_dl.Notes({"notify": True})
    job = lambda name, msg, task=None, mode=None: NS(state=rommlib.Job.DONE, message=msg, name=name, chd_task=task,
                                                     chd_mode=mode, short_space=0)
    n.collect(NS(jobs=[job("A", "Ready to play", "t", "ps4pkg"), job("B", "Ready to play", "t", "createcd"),
                       job("C", "Downloaded, not playable: x")]))
    assert n.text() == ("RomM-o-Cera: 1 game ready: B; 1 downloaded, being set up to play: A; "
                        "1 downloaded but not playable (Activity says why): C")


def test_two_games_in_one_folder_unpack_inside_it(box, monkeypatch):
    import rb_chd_plan
    folder = os.path.join(box.dir, "Pair")
    for n in ("a.pkg", "b.pkg"):
        os.utime(make_pkg(os.path.join(folder, n)), (1, 1))
    assert rb_chd_plan.queue(rb_chd_plan.candidates(["ps4"], box.config, [])) == 2
    box.run()
    assert sorted(os.listdir(folder)) == ["a.ps4game", "b.ps4game"]
    assert box.why(folder) is None
    walk = os.walk
    for back in (False, True):                                           # whatever order the drive lists them in
        def ordered(top, *more, **kw):
            for dp, dns, fns in walk(top, *more, **kw):
                dns.sort(reverse=back)
                yield dp, dns, fns
        monkeypatch.setattr(os, "walk", ordered)
        assert rommlib.primary_path("ps4", [folder], {"ps4": {".ps4"}}) == os.path.join(folder, "a.ps4game", "a.ps4")


# ------------------------------------------------------------ what goes wrong, in plain words

@pytest.mark.parametrize("mode,words", [
    ("locked", "it's a locked PlayStation Store package: only homebrew"),
    ("damaged", "it's damaged (its own checksums don't match): download it again, or replace RomM's copy"),
    ("part", "1 of its files are locked (eboot.bin)"),
    ("odd", "it's damaged"), ("strange", "Orbis couldn't unpack it: unsupported thing"),
    ("nogame", "there's no game in it to start"),
    ("full", "the drive filled up while unpacking it"),
    ("short", "1 of its 4 files didn't unpack whole (assets/Lorem 50%.dat)")])
def test_a_failure_keeps_the_package_and_says_why(box, rb, monkeypatch, mode, words):
    monkeypatch.setenv("FAKE_ORBIS", mode)
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"))
    before = open(src, "rb").read()
    d, j = box.dl(), rommlib.Job({"id": 7, "name": "Lorem"}, "ps4")
    d._postprocess_file(j, src)
    box.run()
    assert os.listdir(box.dir) == ["Lorem.pkg"] and open(src, "rb").read() == before     # nothing half-made either
    assert box.result()["result"] == "failed"
    assert box.why(src).startswith(words)
    from rbui.screens.box_data import conversion_rows, reason, result_line
    row = conversion_rows()[0]
    assert reason(row["message"]).lower().startswith(words.lower()) and "/" not in result_line(row, "")[:12]
    box.library.mark(j.rom, "ps4", [src], files=[src])
    path, why = rommlib.play_target(box.library, j.rom, "ps4", {"ps4": {".ps4"}})
    assert path is None and why.lower().startswith(words.lower())


def test_it_waits_for_the_room_it_unpacks_to(box, monkeypatch):
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"), size=0x1000)      # 4 KB that becomes about 6 KB
    monkeypatch.setattr(rommlib, "free_bytes", lambda p=None: 0x1400)
    task = {"system": "ps4", "mode": "ps4pkg", "sources": [src], "roots": [src]}
    assert box.worker.convert(task) is None                              # kept in the queue
    assert box.worker._state["wait"] == "space" and box.worker._state["room"][1] > 0x1400
    assert box.ran() == ["list"] and os.listdir(box.dir) == ["Lorem.pkg"]


def test_what_a_package_that_stays_one_says(box, monkeypatch):
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"))
    box.config["ps4_pkg"] = False
    d, j = box.dl(), rommlib.Job({"id": 7, "name": "Lorem"}, "ps4")
    d._postprocess_file(j, src)
    assert j.chd_task is None and "turn on Unpack PS4 packages" in box.why(src)
    assert rommlib.find_unseen({"ps4": {".ps4"}})[0]["why"].startswith("PS4 package: turn on Unpack")
    box.config["ps4_pkg"] = True
    assert "use Compress games" in box.why(src)
    make_pkg(os.path.join(box.dir, "Two", "a.pkg"))
    make_pkg(os.path.join(box.dir, "Two", "b.pkg"))
    assert "2 games' packages" in box.why(os.path.join(box.dir, "Two"))
    task = {"system": "ps4", "mode": "ps4pkg", "sources": [src]}
    state = {"queue": [("t", task)], "results": [], "current": {}}
    assert rommlib.not_unpacked("ps4", [src], box.config, state).startswith("it's queued")     # (an old failure is over)
    monkeypatch.setattr(rommlib, "SHADPS4_BIN", "/nowhere")
    assert box.why(src) == "shadPS4 isn't on this box"
    # a PS3 .pkg is none of the PS4 unpacker's business: RPCS3 installs it (test_ps3_folders.py)
    assert rommlib.not_unpacked("ps3", [src], box.config) == "RPCS3 has to install it first (see the docs)"


def test_activity_never_calls_a_package_ready(box, rb, monkeypatch):
    import pygame
    pygame.init()
    box.config["ps4_pkg"] = False
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"))
    app = rb.App(None, headless=True)
    app.cfg, app.library = box.config, box.library
    j = rommlib.Job({"id": 7, "name": "Lorem", "fs_name": "Lorem.pkg"}, "ps4")
    j.state, j.message = rommlib.Job.DONE, "Ready to play"
    box.library.mark(j.rom, "ps4", [src], files=[src])
    scr = rb.DownloadsScreen(app)
    assert scr.status(j) == ("Not playable", rb.theme.AMBER) and "Unpack PS4 packages" in scr.detail(j)[0]
    app.toast_ready(j)
    assert app.toasts[-1][0].startswith("Downloaded: Lorem · turn on Unpack")


def test_mapped_file_pages_are_not_counted_as_memory(box, tmp_path):
    """Orbis maps the package: the file's cached pages count in VmRSS, and a 30 GB game must not
    look like a tool eating the box's memory."""
    import mmap
    p = tmp_path / "big"
    with open(p, "wb") as f:
        f.truncate(64 << 20)
    with open(p, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        sum(m[i] for i in range(0, len(m), 4096))
        assert box.worker._rss(os.getpid()) - box.worker._rss(os.getpid(), mapped=True) > 60 << 20


def test_a_ps3_update_is_never_offered_as_a_copy_of_the_game():
    from romm import leftovers
    assert ".pkg" not in leftovers.COPY_SOURCES and ".ps4game" in leftovers.FOLDER_OUTPUTS


def test_check_games_looks_at_the_folder(box, tmp_path):
    d = tmp_path / "X.ps4"
    d.mkdir()
    assert rommlib.pkg_folder_check(str(d)) == ("Missing file: eboot.bin", "damaged")
    (d / "eboot.bin").write_bytes(b"junk")
    assert rommlib.pkg_folder_check(str(d)) == ("Damaged file: eboot.bin", "damaged")
    (tmp_path / "Y.ps4").write_bytes(b"")                    # Batocera's other layout: an empty file beside the folder
    assert rommlib.pkg_folder_check(str(tmp_path / "Y.ps4")) is None


# ------------------------------------------------------------ Orbis itself

def _appimage(works=True):
    """Something that answers --appimage-extract as an AppImage does."""
    body = ("mkdir -p \"squashfs-root/$(dirname \"$2\")\"; printf '#!/bin/sh\\necho orbis 0.6.0\\n' > squashfs-root/$2; "
            "chmod +x squashfs-root/$2") if works else "exit 127"
    return ("#!/bin/sh\n[ \"$1\" = --appimage-extract ] || exit 9\n%s\n" % body).encode()


def test_orbis_comes_from_its_own_page_and_only_as_pinned(box, monkeypatch):
    import shutil
    from test_rvz_overlap import _serve
    for pin in T.ORBIS_ALL.values():
        assert pin["url"].startswith("https://github.com/Antti/orbis/releases/download/v") and len(pin["sha256"]) == 64
    shutil.rmtree(os.path.dirname(str(box.exe_path)))
    assert rommlib.TOOL_ORBIS.installed() is None and rommlib.DEFAULT_CONFIG["ps4_pkg"] is False
    good = _appimage()
    srv, url = _serve(good)
    try:
        with pytest.raises(rommlib.RommError, match="didn't match its checksum"):
            rommlib.install_tool(rommlib.TOOL_ORBIS, url=url)
        assert rommlib.TOOL_ORBIS.installed() is None
        path = rommlib.install_tool(rommlib.TOOL_ORBIS, url=url, sha256=hashlib.sha256(good).hexdigest())
    finally:
        srv.shutdown()
    assert sorted(os.listdir(os.path.dirname(path))) == ["LICENSE-APACHE", "LICENSE-MIT", "orbis"]
    bad = _appimage(False)
    srv, url = _serve(bad)
    try:
        with pytest.raises(rommlib.RommError, match="couldn't be unpacked on this box"):
            rommlib.install_tool(rommlib.TOOL_ORBIS, url=url, sha256=hashlib.sha256(bad).hexdigest())
    finally:
        srv.shutdown()
    assert os.path.exists(path)                              # the one installed before is untouched
    assert os.listdir(os.path.dirname(os.path.dirname(path))) == [rommlib.TOOL_ORBIS.folder]


def test_a_release_taken_down_says_so(box, monkeypatch):
    class Gone:
        status_code, headers = 404, {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(rommlib, "plain_get", lambda url, **kw: Gone())
    monkeypatch.setattr(rommlib, "discard", lambda r: None)
    with pytest.raises(rommlib.RommError, match="isn't on its GitHub page any more"):
        rommlib.install_tool(rommlib.TOOL_ORBIS)


def test_a_task_waits_for_orbis_and_the_row_says_what_for(box, monkeypatch):
    import shutil
    shutil.rmtree(os.path.dirname(str(box.exe_path)))
    src = make_pkg(os.path.join(box.dir, "Lorem.pkg"))
    d, j = box.dl(), rommlib.Job({"id": 7, "name": "Lorem"}, "ps4")
    d._postprocess_file(j, src)
    box.run()
    assert os.listdir(rommlib.CHD_QUEUE_DIR) == [j.chd_task] and rommlib.conversions_waiting_for_tools(box.config) == {"orbis": 1}
    assert rommlib.needed_to_play("ps4pkg")                  # its tool missing: still not ready to play


# ------------------------------------------------- a game kept as .zar: its DLC alone (romm/extras.py)

ZAR_ROM = {"id": 9, "name": "Lorem Quest", "platform_slug": "ps4", "fs_name_no_ext": "Lorem Quest"}
KEY = ("dlc/Key.pkg", {"kind": (0x1C, 0x0A000000), "cid": "LOAD00001_00-UNLOCKTHING00001"})


def test_romm_offers_a_zar_games_dlc_and_never_its_update():
    def f(name, cat=None, sub=""):
        return {"id": 1, "file_name": name, "category": cat, "full_path": "roms/ps4/L/%s%s" % (sub, name), "file_size_bytes": 1}
    rest = [f("L [v01.09].pkg", "update", "update/"), f("B DLC.pkg", "dlc", "dlc/"), f("A DLC.pkg", "dlc", "dlc/"),
            f("notes.txt", "dlc", "dlc/"), f("guide.pdf", "manual", "manual/")]
    zar = {"platform_slug": "ps4", "full_path": "roms/ps4/L", "files": [f("L.zar")] + rest}
    names = lambda r: [x["file_name"] for x in rommlib.romm_extra_files(r, "ps4")]
    assert names(zar) == ["A DLC.pkg", "B DLC.pkg"]             # the update is in the .zar already
    assert rommlib.extras_about(rommlib.romm_extra_files(zar, "ps4")) == "2 DLC"
    assert names(dict(zar, files=[f("L.pkg")] + rest)) == []    # a package brings its own as it's unpacked
    assert names(dict(zar, files=[f("L.zar"), f("L.pkg")] + rest)) == []
    assert [x["file_name"] for x in rommlib.romm_game_files(zar)] == ["L.zar"]


def zar_dlc(box, *parts):
    """Add-on packages fetched for ZAR_ROM ([(name under dlc/, make_pkg's arguments)]), and the job they came in."""
    home = rommlib.extras_home("ps4")
    assert home == rommlib.ps4_root() and rommlib.extras_home() != home
    paths = [make_pkg(rommlib.extras_dest(ZAR_ROM, {"category": "dlc", "file_name": n.split("/")[-1]}, home), **kw)
             for n, kw in parts]
    rommlib.record_extras(ZAR_ROM, paths)
    j = rommlib.Job(ZAR_ROM, "ps4")
    j.extras_wrote, j.extras_left, j.extras_failed = list(paths), [], ""
    return paths, j


def files_of(*parts):
    return [{"id": i + 1, "category": "dlc", "file_name": n.split("/")[-1]} for i, (n, _) in enumerate(parts)]


def test_a_zar_games_dlc_is_unpacked_where_shadps4_looks_and_goes_with_it(box):
    paths, j = zar_dlc(box, EXTRA, KEY)
    assert box.dl()._finish_extras(j) is None
    dlc = os.path.join(box.dir, "DLC", "LOAD00001")
    assert tree(dlc) == {**{"EXTRALEVEL000001/" + k: v for k, v in ADDON.items()},
                         "UNLOCKTHING00001/sce_sys/param.sfo": ADDON["sce_sys/param.sfo"]}
    assert box.ran() == ["list:dlc", "verify:dlc", "extract:dlc", "extract:dlc"]     # (one that only unlocks: no data to check)
    assert not any(os.path.exists(p) for p in paths) and os.listdir(rommlib.ps4_root()) == []    # the packages go
    assert not [n for n in os.listdir(dlc) if n.startswith(".")]
    files = files_of(EXTRA, KEY)
    assert rommlib.extras_on_box(ZAR_ROM, files, "ps4")
    assert sorted(rommlib.extras_here(ZAR_ROM)) == sorted(os.path.join(dp, n) for dp, _, ns in os.walk(dlc) for n in ns)
    # fetched again: nothing is fetched or unpacked, it's here already
    d, again = box.dl(), rommlib.Job(ZAR_ROM, "ps4")
    d._fetch_new = lambda *a, **k: pytest.fail("fetched again")
    again.total_bytes = again.done_bytes = 0
    d._fetch_extras(again, ZAR_ROM, files)
    assert again.extras_left == [] and d._finish_extras(again) is None and len(box.ran()) == 4
    # deleting the game (or Remove its update and DLC) takes what was unpacked, and only that
    os.makedirs(os.path.join(box.dir, "DLC", "LOAD00002", "OWNERSOWN0000001"))
    assert rommlib.remove_extras(ZAR_ROM) > 0
    assert os.listdir(os.path.join(box.dir, "DLC")) == ["LOAD00002"] and not rommlib.extras_on_box(ZAR_ROM, files, "ps4")


def test_an_add_on_unpacked_before_by_the_app_is_replaced_but_never_the_owners(box):
    (a,), j = zar_dlc(box, EXTRA)
    box.dl()._finish_extras(j)
    to = os.path.join(box.dir, "DLC", "LOAD00001", "EXTRALEVEL000001")
    (b,), j = zar_dlc(box, EXTRA)                     # RomM's copy fetched again (Remove, then Get): the app's own goes
    assert box.dl()._finish_extras(j) is None and not os.path.exists(b) and tree(to) == ADDON
    rommlib.remove_extras(ZAR_ROM)
    os.makedirs(to)
    open(os.path.join(to, "mine.dat"), "wb").write(b"m")
    (c,), j = zar_dlc(box, EXTRA)
    warn = box.dl()._finish_extras(j)
    assert "Extra.pkg stays packed: shadPS4 has that add-on already" in warn and os.path.isfile(c)
    assert tree(to) == {"mine.dat": b"m"}
    rommlib.remove_extras(ZAR_ROM)                    # the package the app fetched goes; the owner's folder stays
    assert not os.path.exists(c) and tree(to) == {"mine.dat": b"m"}


@pytest.mark.parametrize("env, mode, words", [
    ("FAKE_DLC", "damaged", "Orbis couldn't read it: integrity verification failed"),
    ("FAKE_DLC", "part", "1 of its files are locked (eboot.bin)"),
    ("FAKE_DLC", "short", "it didn't unpack whole (assets/x.dat)"),
])
def test_an_add_on_that_cant_be_used_stays_packed_and_says_why(box, monkeypatch, env, mode, words):
    monkeypatch.setenv(env, mode)
    addon = dict(ADDON, **{"assets/x.dat": b"x" * 10}) if mode == "short" else ADDON
    monkeypatch.setenv("FAKE_FILES", json.dumps(
        {n: {k: v.hex() for k, v in f.items()} for n, f in (("game", FILES), ("update", NEW), ("dlc", addon))}))
    (a,), j = zar_dlc(box, EXTRA)
    warn = box.dl()._finish_extras(j)
    assert warn.startswith("Extra.pkg stays packed: ") and words in warn, warn
    assert os.path.isfile(a) and not os.path.exists(os.path.join(box.dir, "DLC", "LOAD00001", "EXTRALEVEL000001"))
    d = os.path.join(box.dir, "DLC", "LOAD00001")
    assert not os.path.isdir(d) or os.listdir(d) == []               # no half-made folder left
    assert a in rommlib.extras_here(ZAR_ROM)          # still the app's: Remove takes it


def test_without_orbis_its_dlc_waits_packed(box, monkeypatch):
    here = T.orbis_path
    monkeypatch.setattr(T, "orbis_path", lambda: None)
    (a,), j = zar_dlc(box, EXTRA)
    assert "stays packed until Orbis is here" in box.dl()._finish_extras(j) and os.path.isfile(a) and box.ran() == []
    files = files_of(EXTRA)
    assert not rommlib.extras_on_box(ZAR_ROM, files, "ps4")  # so the game's page still offers Get its update and DLC
    monkeypatch.setattr(T, "orbis_path", here)        # Orbis came (the switch turned on)
    d, again = box.dl(), rommlib.Job(ZAR_ROM, "ps4")
    d._fetch_new = lambda *a, **k: pytest.fail("fetched again")      # the package waiting is used
    again.total_bytes = again.done_bytes = 0
    d._fetch_extras(again, ZAR_ROM, files)
    assert d._finish_extras(again) is None and not os.path.exists(a) and rommlib.extras_on_box(ZAR_ROM, files, "ps4")


def test_a_power_cut_after_an_add_on_lands_leaves_it_the_apps(box):
    (a,), j = zar_dlc(box, EXTRA)
    box.dl()._finish_extras(j)
    to = os.path.join(box.dir, "DLC", "LOAD00001", "EXTRALEVEL000001")
    store = os.path.join(rommlib.DATA_DIR, "extras.json")
    rec = json.load(open(store))
    rec["9"]["files"] = {}                            # its files not noted yet when the box went off
    json.dump(rec, open(store, "w"))
    (b,), j = zar_dlc(box, EXTRA)                     # Get its DLC again: the app's own folder is replaced
    assert box.dl()._finish_extras(j) is None and tree(to) == ADDON
    os.makedirs(rommlib.dlc_work(to))                 # half of one, from a power cut while unpacking
    open(os.path.join(rommlib.dlc_work(to), "x"), "wb").write(b"x" * 9)
    rommlib.remove_extras(ZAR_ROM)                    # Remove finds both
    assert not os.path.exists(os.path.join(box.dir, "DLC", "LOAD00001"))


def test_an_owners_file_in_the_apps_add_on_folder_keeps_it_theirs(box):
    (a,), j = zar_dlc(box, EXTRA)
    box.dl()._finish_extras(j)
    to = os.path.join(box.dir, "DLC", "LOAD00001", "EXTRALEVEL000001")
    open(os.path.join(to, "mod.dat"), "wb").write(b"m")
    (b,), j = zar_dlc(box, EXTRA)
    assert "shadPS4 has that add-on already" in box.dl()._finish_extras(j) and tree(to) == dict(ADDON, **{"mod.dat": b"m"})
    rommlib.remove_extras(ZAR_ROM)                    # only what the app wrote goes
    assert tree(to) == {"mod.dat": b"m"} and not os.path.exists(b)


def test_without_room_to_unpack_it_it_waits(box, monkeypatch):
    (a,), j = zar_dlc(box, EXTRA)
    d = box.dl()
    monkeypatch.setattr(d, "_free_bytes", lambda path: 10)
    assert "more room is needed to unpack it" in d._finish_extras(j) and os.path.isfile(a) and box.ran() == []


def test_cancelling_stops_orbis_and_keeps_the_package(box):
    (a,), j = zar_dlc(box, EXTRA)
    j.cancel.set()
    with pytest.raises(rommlib.Cancelled):
        box.dl()._finish_extras(j)
    d = os.path.join(box.dir, "DLC", "LOAD00001")
    assert os.path.isfile(a) and (not os.path.isdir(d) or os.listdir(d) == [])
    assert a in rommlib.extras_here(ZAR_ROM)


def test_orbis_waits_while_a_game_runs_and_dies_with_a_stop(tmp_path):
    from romm import pkg as P
    exe = tmp_path / "slow"
    exe.write_text("#!/bin/sh\nsleep 2\necho done\n")
    exe.chmod(0o755)
    asked = []

    def paused():
        asked.append(1)
        return len(asked) == 1                       # a game running at first, then not
    assert P._dlc_orbis(str(exe), paused=paused) == (0, "done\n") and len(asked) >= 2

    def stop():
        raise KeyError("stopped")
    with pytest.raises(KeyError):
        P._dlc_orbis(str(exe), stop=stop)
