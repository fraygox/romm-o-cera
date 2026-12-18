"""Xbox 360 digital games and add-ons (romm/stfs.py, romm/extras.py): an arcade title or a game on
demand from RomM gets the ".xbox360" file Batocera 44 starts it by; a disc game's update and DLC
from RomM are unpacked where xenia reads them (saves/xbox360/0000000000000000/<title>/<type>/<name>).
Every package is made up (tests/stfs_build.py)."""
import json
import os
import shutil
import threading

import rommlib
from stfs_build import build_package

TITLE = 0x4D2A0001
ARCADE, GOD = 0x000D0000, 0x00007000
X360 = {".iso", ".xbox360", ".xex", ".zar"}


def _svod_header(kind=GOD, title=TITLE):
    """A game on demand's header file: a signed package's header, nothing STFS after it."""
    head = bytearray(0xA000)
    head[:4] = b"LIVE"
    head[0x344:0x348] = kind.to_bytes(4, "big")
    head[0x360:0x364] = title.to_bytes(4, "big")
    head[0x3A9:0x3AD] = (1).to_bytes(4, "big")
    return bytes(head)


def _put(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


# ---------------------------------------------------------------- what's a digital game

def test_an_arcade_title_and_a_game_on_demand_are_found(tmp_path):
    root = str(tmp_path)
    arcade = _put(root, "A/4D2A0001/000D0000/0123ABCD", build_package({"default.xex": b"x"}, ARCADE, TITLE))
    god = _put(root, "B/4D2A0001/00007000/89ABCDEF", _svod_header())
    os.makedirs(god + ".data")
    _put(root, "B/4D2A0001/00007000/89ABCDEF.data/Data0000", b"d" * 100)
    assert rommlib.x360_game_packages(os.path.join(root, "A")) == [arcade]
    assert rommlib.x360_game_packages(os.path.join(root, "B")) == [god]


def test_a_package_whose_header_disagrees_with_its_place_isnt_a_game(tmp_path):
    root = str(tmp_path)
    _put(root, "4D2A0002/000D0000/0123ABCD", build_package({"a": b"x"}, ARCADE, TITLE))     # another title id
    _put(root, "4D2A0001/000D0000/0123ABCE", build_package({"a": b"x"}, 0x00000002, TITLE))  # an add-on
    _put(root, "4D2A0001/00007000/89ABCDEF", _svod_header())                                 # no .data beside it
    _put(root, "4D2A0001/000D0000/readme.txt", b"hello")
    assert rommlib.x360_game_packages(root) == []
    assert "none of its files" in rommlib.x360_not_playable([root])


def test_what_es_lists_plays_and_several_games_say_so(tmp_path):
    root = str(tmp_path)
    disc = _put(root, "Disc/default.xex", b"x")
    assert rommlib.x360_not_playable([os.path.dirname(disc)]) is None
    two = os.path.join(root, "Two")
    for n, t in (("0123ABCD", TITLE), ("0123ABCE", TITLE + 1)):
        _put(two, "%08X/000D0000/%s" % (t, n), build_package({"a": b"x"}, ARCADE, t))
    assert "several digital games" in rommlib.x360_not_playable([two])
    assert rommlib.not_unpacked("xbox360", [two], dict(rommlib.DEFAULT_CONFIG)) == rommlib.x360_not_playable([two])


# ---------------------------------------------------------------- a download of one

class _Resp:
    def __init__(self, body):
        self.body, self.status_code, self.headers = body, 200, {}

    def iter_content(self, n):
        for i in range(0, len(self.body), n or 1):
            yield self.body[i:i + n]

    def close(self):
        pass


class _Api:
    base = "http://romm"

    def __init__(self, detail, bodies):
        self.detail, self.bodies, self.s = detail, bodies, self

    def rom(self, rid):
        return self.detail

    def get(self, url, headers=None, **k):
        return _Resp(next(b for n, b in self.bodies.items() if url.endswith(n.rsplit("/", 1)[-1])))


def _downloader(api, exts=X360):
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = api, dict(rommlib.DEFAULT_CONFIG), {"xbox360": set(exts)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    return d


def _rom(files, extra=()):
    every = list(files.items()) + list(extra)
    return {"id": 5, "name": "Lorem Arcade", "fs_name": "Lorem Arcade", "full_path": "xbox360/Lorem Arcade",
            "has_multiple_files": True, "fs_size_bytes": sum(len(b) for b in files.values()),
            "files": [{"id": 50 + i, "file_name": n.rsplit("/", 1)[-1], "full_path": "xbox360/Lorem Arcade/" + n,
                       "file_size_bytes": len(b), "category": cat}
                      for i, (n, b, cat) in enumerate([(n, b, None) for n, b in files.items()] + list(extra))]}


def _download(files, exts=X360):
    rom = _rom(files)
    d = _downloader(_Api(rom, files), exts)
    j = rommlib.Job(rom, "xbox360")
    d.jobs.append(j)
    d._post(j, d._process(j))
    return d, j, os.path.join(rommlib.ROMS_ROOT, "xbox360")


ARCADE_FILES = {"4D2A0001/000D0000/0123ABCD": build_package({"default.xex": b"x" * 300}, ARCADE, TITLE)}


def test_an_arcade_title_gets_the_file_batocera_starts_it_by(isolated):
    d, j, sysdir = _download(ARCADE_FILES)
    assert sorted(os.listdir(sysdir)) == ["Lorem Arcade", "Lorem Arcade.xbox360"]
    launcher = os.path.join(sysdir, "Lorem Arcade.xbox360")
    assert open(launcher).read() == "Lorem Arcade/4D2A0001/000D0000/0123ABCD\n"
    assert rommlib.launcher_audit(launcher) is None
    assert j.message == "Ready to play" and not j.not_playable
    rec = d.library.snapshot()["5"]
    assert launcher in rec["paths"] and launcher in rec["files"]
    rom = {"id": 5, "fs_name": "Lorem Arcade"}
    assert rommlib.play_target(d.library, rom, "xbox360", es={"xbox360": X360}) == (launcher, None)
    d.library.uninstall(rom, "xbox360")
    assert os.listdir(sysdir) == []


def test_a_launcher_name_thats_taken_is_left_and_said(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "xbox360")
    os.makedirs(sysdir)
    with open(os.path.join(sysdir, "Lorem Arcade.xbox360"), "w") as f:
        f.write("Other/thing\n")
    d, j, sysdir = _download(ARCADE_FILES)
    assert open(os.path.join(sysdir, "Lorem Arcade.xbox360")).read() == "Other/thing\n"
    assert "Lorem Arcade.xbox360 is already there" in j.message


def test_without_xbox360_in_es_nothing_is_written_and_it_isnt_ready(isolated):
    d, j, sysdir = _download(ARCADE_FILES, exts={".iso", ".xex"})
    assert os.listdir(sysdir) == ["Lorem Arcade"]
    assert j.message.startswith("Downloaded, not playable: it has no .xbox360 file")


# ---------------------------------------------------------------- a disc game's update and DLC

def _rec():
    with open(os.path.join(rommlib.DATA_DIR, "extras.json")) as f:
        return json.load(f)["5"]


def test_an_update_and_an_addon_are_unpacked_where_xenia_reads_them(isolated):
    rom = {"id": 5, "name": "Lorem"}
    content = os.path.join(rommlib.USERDATA, "saves", "xbox360", "0000000000000000")
    up = _put(rommlib.x360_root(), "Lorem/update/TU_0001", build_package({"default.xexp": b"p" * 900}, 0x000B0000, TITLE))
    dlc = _put(rommlib.x360_root(), "Lorem/dlc/ABCD0001", build_package({"maps/a.dat": b"m" * 5000}, 2, TITLE,
                                                                         folders=("maps",)))
    for p in (up, dlc):
        rommlib.record_extras(rom, [p])
        rommlib.unpack_x360(rom, p)
    assert os.listdir(rommlib.x360_root()) == []              # the packages are gone, then their folders
    assert open(os.path.join(content, "4D2A0001", "000B0000", "TU_0001", "default.xexp"), "rb").read() == b"p" * 900
    assert os.path.isfile(os.path.join(content, "4D2A0001", "00000002", "ABCD0001", "maps", "a.dat"))
    assert rommlib.extras_have(rom, up) and rommlib.extras_have(rom, dlc)
    assert len(_rec()["files"]) == 2
    xenias = _put(content, "4D2A0001/00000002/OTHER/x.dat", b"theirs")     # installed from xenia's own menu
    rommlib.remove_extras(rom)
    assert os.listdir(os.path.join(content, "4D2A0001")) == ["00000002"]
    assert os.listdir(os.path.join(content, "4D2A0001", "00000002")) == ["OTHER"] and os.path.isfile(xenias)


def test_a_package_that_isnt_an_update_or_addon_or_is_there_already_stays(isolated):
    rom = {"id": 5, "name": "Lorem"}
    game = _put(rommlib.x360_root(), "Lorem/dlc/GAME", build_package({"a": b"x"}, ARCADE, TITLE))
    try:
        rommlib.unpack_x360(rom, game)
        assert False
    except rommlib.StfsError as e:
        assert "isn't an update or an add-on" in str(e)
    assert os.path.isfile(game)
    theirs = _put(rommlib.x360_content_root(), "4D2A0001/00000002/ABCD0001/x.dat", b"theirs")
    dlc = _put(rommlib.x360_root(), "Lorem/dlc/ABCD0001", build_package({"a": b"x"}, 2, TITLE))
    try:
        rommlib.unpack_x360(rom, dlc)
        assert False
    except rommlib.StfsError as e:
        assert "is in xenia already" in str(e)
    assert open(theirs, "rb").read() == b"theirs" and os.path.isfile(dlc)


def test_a_disc_games_update_and_dlc_come_with_it(isolated):
    tu = build_package({"default.xexp": b"p" * 900}, 0x000B0000, TITLE)
    dlc = build_package({"a.dat": b"m" * 50}, 2, TITLE)
    files = {"Lorem.iso": b"\0" * 4096}
    rom = _rom(files, [("update/TU_0001", tu, "update"), ("dlc/ABCD0001", dlc, "dlc")])
    rom["files"][0]["file_name"] = "Lorem.iso"
    assert [f["file_name"] for f in rommlib.romm_extra_files(rom, "xbox360")] == ["TU_0001", "ABCD0001"]
    d = _downloader(_Api(rom, {"TU_0001": tu, "ABCD0001": dlc, "Lorem.iso": files["Lorem.iso"]}))
    j = rommlib.Job(dict(rom, _extras=True), "xbox360")
    d.jobs.append(j)
    d._post(j, d._process(j))
    content = rommlib.x360_content_root()
    assert os.path.isfile(os.path.join(content, "4D2A0001", "000B0000", "TU_0001", "default.xexp"))
    assert os.path.isfile(os.path.join(content, "4D2A0001", "00000002", "ABCD0001", "a.dat"))
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "xbox360"), "xbox360")
    assert j.message.startswith("Ready to play"), j.message


def _damaged(pkg, data):
    at = pkg.rfind(data)
    return pkg[:at] + bytes([data[0] ^ 1]) + pkg[at + 1:]


def test_an_update_that_failed_to_unpack_claims_no_folder(isolated):
    """A damaged update fails to unpack; the user then installs it from xenia's menu: the app's next
    Get update must not take that folder for its own (nor Remove delete it)."""
    rom = {"id": 5, "name": "Lorem"}
    data = b"p" * 9000
    good = build_package({"default.xexp": data}, 0x000B0000, TITLE)
    up = _put(rommlib.x360_root(), "Lorem/update/TU_0001", _damaged(good, data))
    rommlib.record_extras(rom, [up])
    try:
        rommlib.unpack_x360(rom, up)
        assert False
    except rommlib.StfsError:
        pass
    to = os.path.join(rommlib.x360_content_root(), "4D2A0001", "000B0000", "TU_0001")
    assert not os.path.lexists(to) and not os.path.lexists(to + ".unpacking")
    assert not _rec().get("unpacked")
    theirs = _put(to, "default.xexp", b"installed from xenia")
    _put(rommlib.x360_root(), "Lorem/update/TU_0001", good)
    try:
        rommlib.unpack_x360(rom, up)
        assert False
    except rommlib.StfsError as e:
        assert "is in xenia already" in str(e)
    rommlib.remove_extras(rom)
    assert open(theirs, "rb").read() == b"installed from xenia"


def test_a_power_cut_after_unpacking_is_finished_only_when_the_folder_is_the_packages(isolated):
    """Cut off after the folder took its name, before its files were noted: the folder is the app's
    to unpack again when its files are the package's, never when they're anything else."""
    rom = {"id": 5, "name": "Lorem"}
    pkg = build_package({"default.xexp": b"p" * 900}, 0x000B0000, TITLE)
    to = os.path.join(rommlib.x360_content_root(), "4D2A0001", "000B0000", "TU_0001")
    for inside, mine in (({"default.xexp": b"p" * 900}, True), ({"default.xexp": b"other"}, False),
                         ({"default.xexp": b"p" * 900, "theirs.txt": b"x"}, False)):
        up = _put(rommlib.x360_root(), "Lorem/update/TU_0001", pkg)
        rommlib.record_extras(rom, [up])
        got = json.load(open(os.path.join(rommlib.DATA_DIR, "extras.json")))
        got["5"]["unpacked"] = {os.path.normpath(up): to}
        json.dump(got, open(os.path.join(rommlib.DATA_DIR, "extras.json"), "w"))
        for n, b in inside.items():
            _put(to, n, b)
        try:
            assert rommlib.unpack_x360(rom, up) == to and mine
            assert sorted(os.listdir(to)) == ["default.xexp"]
            rommlib.remove_extras(rom)
        except rommlib.StfsError as e:
            assert not mine and "is in xenia already" in str(e)
            assert sorted(os.listdir(to)) == sorted(inside)
            shutil.rmtree(to)
            os.remove(up)


def test_a_launcher_the_owner_made_for_the_same_game_is_used_and_never_deleted(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "xbox360")
    os.makedirs(sysdir)
    theirs = os.path.join(sysdir, "Lorem Arcade.xbox360")
    with open(theirs, "w") as f:
        f.write("Lorem Arcade/4D2A0001/000D0000/0123ABCD\n")
    d, j, sysdir = _download(ARCADE_FILES)
    assert j.message == "Ready to play", j.message
    rec = d.library.snapshot()[str(j.rom["id"])]
    assert theirs in rec["paths"] and theirs not in rec["files"]
    d.library.uninstall(j.rom, "xbox360")
    assert os.listdir(sysdir) == ["Lorem Arcade.xbox360"]
