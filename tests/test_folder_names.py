"""A game RomM keeps as a folder lands under the name EmulationStation lists it by (Batocera 44:
dos and windows list a folder ending .pc, scummvm .scummvm, easyrpg .easyrpg), and is found,
checked and deleted under it."""
import os
import threading


import rommlib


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
        return _Resp(next(b for n, b in self.bodies.items() if url.endswith(n)))


def _downloader(api, system, exts):
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = api, dict(rommlib.DEFAULT_CONFIG), {system: set(exts)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    return d


def _rom(slug, files):
    return {"id": 5, "name": "Lorem Quest", "fs_name": "Lorem Quest", "full_path": slug + "/Lorem Quest",
            "has_multiple_files": True, "fs_size_bytes": sum(len(b) for b in files.values()),
            "files": [{"id": 50 + i, "file_name": n, "full_path": "%s/Lorem Quest/%s" % (slug, n),
                       "file_size_bytes": len(b)} for i, (n, b) in enumerate(files.items())]}


def _download(system, ending_exts, files):
    rom = _rom(system, files)
    d = _downloader(_Api(rom, files), system, ending_exts)
    j = rommlib.Job(rom, system)
    d.jobs.append(j)
    d._post(j, d._process(j))
    return d, j, os.path.join(rommlib.ROMS_ROOT, system)


DOS = {".pc", ".dos", ".zip", ".iso"}


def test_a_dos_folder_is_named_so_es_lists_it(isolated):
    d, j, sysdir = _download("dos", DOS, {"GAME.EXE": b"MZ", "DATA.DAT": b"data"})
    assert sorted(os.listdir(sysdir)) == ["Lorem Quest.pc"]
    assert sorted(os.listdir(os.path.join(sysdir, "Lorem Quest.pc"))) == ["DATA.DAT", "GAME.EXE"]
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [os.path.join(sysdir, "Lorem Quest.pc")]
    assert sorted(rec["files"]) == sorted(os.path.join(sysdir, "Lorem Quest.pc", n) for n in ("DATA.DAT", "GAME.EXE"))
    assert "no dosbox.bat" in j.message and j.message.startswith("Ready to play, but")


def test_a_dos_folder_with_its_launcher_says_nothing(isolated):
    d, j, sysdir = _download("dos", DOS, {"GAME.EXE": b"MZ", "DOSBOX.BAT": b"GAME.EXE"})
    assert os.listdir(sysdir) == ["Lorem Quest.pc"]
    assert j.message == "Ready to play"


def test_a_windows_folder_says_it_needs_autorun(isolated):
    d, j, sysdir = _download("windows", {".exe", ".pc", ".wine"}, {"game.exe": b"MZ"})
    assert os.listdir(sysdir) == ["Lorem Quest.pc"]
    assert "autorun.cmd" in j.message


def test_a_windows_folder_with_autorun_says_nothing(isolated):
    d, j, sysdir = _download("windows", {".exe", ".pc"}, {"game.exe": b"MZ", "autorun.cmd": b"CMD=game.exe"})
    assert os.listdir(sysdir) == ["Lorem Quest.pc"] and j.message == "Ready to play"


def test_a_scummvm_folder_needs_nothing_more(isolated):
    d, j, sysdir = _download("scummvm", {".scummvm", ".squashfs"}, {"data.bin": b"1234"})
    assert os.listdir(sysdir) == ["Lorem Quest.scummvm"]
    assert j.message == "Ready to play"


def test_a_system_es_lists_no_such_ending_for_is_left_alone(isolated):
    d, j, sysdir = _download("dos", {".zip", ".iso"}, {"GAME.EXE": b"MZ"})
    assert os.listdir(sysdir) == ["Lorem Quest"]


def _job(system, names):
    j = rommlib.Job({"id": 1, "fs_name": "Lorem Quest"}, system)
    j.wrote = list(names)
    return j


def test_the_owners_files_in_the_folder_keep_it_as_it_is(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "dos")
    mine, theirs = os.path.join(sysdir, "Lorem Quest", "GAME.EXE"), os.path.join(sysdir, "Lorem Quest", "notes.md")
    for p in (mine, theirs):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
    d = _downloader(None, "dos", DOS)
    out, warn = d._es_folder_names(_job("dos", [mine]), [os.path.dirname(mine)])
    assert out == [os.path.dirname(mine)] and os.path.isdir(os.path.dirname(mine))
    assert "holds other files" in warn and "Lorem Quest.pc" in warn


def test_a_name_already_taken_is_left_and_said(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "dos")
    mine = os.path.join(sysdir, "Lorem Quest", "GAME.EXE")
    os.makedirs(os.path.dirname(mine))
    open(mine, "w").close()
    os.makedirs(os.path.join(sysdir, "Lorem Quest.pc"))
    d = _downloader(None, "dos", DOS)
    out, warn = d._es_folder_names(_job("dos", [mine]), [os.path.dirname(mine)])
    assert out == [os.path.dirname(mine)] and "already there" in warn


def test_a_folder_already_named_for_es_is_not_renamed_again(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "dos")
    mine = os.path.join(sysdir, "Lorem Quest.dos", "GAME.EXE")
    os.makedirs(os.path.dirname(mine))
    open(mine, "w").close()
    d = _downloader(None, "dos", DOS)
    assert d._es_folder_names(_job("dos", [mine]), [os.path.dirname(mine)]) == ([os.path.dirname(mine)], None)


def test_easyrpg_takes_only_the_folder_that_holds_rpg_rt(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "easyrpg")
    d = _downloader(None, "easyrpg", {".easyrpg", ".zip"})
    for name, files in (("Lorem", ["RPG_RT.ldb", "Map0001.lmu"]), ("Ipsum", ["Game/RPG_RT.ldb"])):
        paths = []
        for f in files:
            p = os.path.join(sysdir, name, f)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
            paths.append(p)
        out, _ = d._es_folder_names(_job("easyrpg", paths), [os.path.join(sysdir, name)])
        assert out == [os.path.join(sysdir, name + (".easyrpg" if name == "Lorem" else ""))]
    assert sorted(os.listdir(sysdir)) == ["Ipsum", "Lorem.easyrpg"]


def test_the_renamed_folder_goes_whole_with_the_game(isolated):
    d, j, sysdir = _download("dos", DOS, {"GAME.EXE": b"MZ"})
    folder = os.path.join(sysdir, "Lorem Quest.pc")
    open(os.path.join(folder, "SAVE.DAT"), "w").close()
    assert rommlib.remove_game_path(folder, "dos")[1] == []
    assert os.listdir(sysdir) == []


def test_the_games_on_the_box_find_it_by_romms_name(isolated):
    d, j, sysdir = _download("scummvm", {".scummvm"}, {"data.bin": b"1234"})
    games = rommlib.local_games("scummvm")
    assert [g["key"] for g in games] == ["lorem quest"]


def test_downloading_a_renamed_folder_again_refills_it(isolated):
    """Check games' or Compare's Download again of a folder the app renamed (Game/ -> Game.pc) fetches
    it back into Game.pc: no second, unlisted Game/ beside it, and its record still names Game.pc."""
    files = {"GAME.EXE": b"MZ", "DATA.DAT": b"data"}
    d, j, sysdir = _download("dos", DOS, files)
    folder = os.path.join(sysdir, "Lorem Quest.pc")
    broken = os.path.join(folder, "DATA.DAT")
    with open(broken, "wb") as f:
        f.write(b"da")                         # cut short
    open(os.path.join(folder, "SAVE.DAT"), "w").close()     # what the game wrote keeps its place
    again = rommlib.Job(_rom("dos", files), "dos")
    again.replace = [broken]
    d.jobs.append(again)
    d._post(again, d._process(again))
    assert sorted(os.listdir(sysdir)) == ["Lorem Quest.pc"]
    assert sorted(os.listdir(folder)) == ["DATA.DAT", "GAME.EXE", "SAVE.DAT"]
    assert open(broken, "rb").read() == b"data"
    assert again.message.startswith("Ready to play")
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [folder]
    assert [g["key"] for g in rommlib.local_games("dos")] == ["lorem quest"]
    assert rommlib.remove_game_path(folder, "dos")[1] == [] and os.listdir(sysdir) == []
