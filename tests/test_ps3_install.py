"""PS3 packages through RPCS3 (romm/rpcs3.py, romm/extras.py install_ps3): a PSN game is installed
and gets its ".psn" file; a game's update and DLC go into RPCS3's storage by their versions; only files
the app put there are ever replaced or removed. RPCS3 here is a stand-in that reads made-up packages
(a JSON of files) and behaves as the real one was seen to on Batocera 44: it installs into the
dev_hdd0 its vfs.yml names, makes folders of its own there, logs "Successfully installed" or an
error line, and always ends with exit code 134."""
import base64
import json
import os
import stat
import struct
import sys
import threading

import pytest

import rommlib

PS3 = {".iso", ".ps3", ".psn", ".squashfs"}
TITLE = "NPXX12345"

FAKE = r'''#!/usr/bin/env python3
import base64, json, os, sys
args = sys.argv[1:]
pkg = args[args.index("--installpkg") + 1]
cfg, cache = os.environ["XDG_CONFIG_HOME"], os.environ["XDG_CACHE_HOME"]
assert os.environ["QT_QPA_PLATFORM"] == "offscreen" and "--headless" in args
hdd = json.loads(open(os.path.join(cfg, "rpcs3", "vfs.yml")).read().split(": ", 1)[1])
os.makedirs(os.path.join(cache, "rpcs3"), exist_ok=True)
log = open(os.path.join(cache, "rpcs3", "RPCS3.log"), "w", encoding="utf-8")
log.write("﻿RPCS3 v0.0.42\n·! 0:00:00.000008 SYS: argc: 4\n")
with open(os.path.join(os.path.dirname(os.path.dirname(cfg)), "rpcs3-runs"), "a") as f:
    f.write(pkg + "\n")
for d in ("game/TEST12345/USRDIR", "game/＄locks", "home/00000001/exdata", "savedata"):
    os.makedirs(os.path.join(hdd, d), exist_ok=True)
try:
    raw = open(pkg, "rb").read()
    data = json.loads(raw[raw.index(b"{"):] if raw[:4] == b"\x7fPKG" else raw)
except ValueError:
    log.write("·E 0:00:00.032412 PKG: Not a PKG file!\n·E 0:00:00.032415 GUI: Cannot install invalid package: ''\n")
    log.close()
    sys.exit(134)
if data.get("silent"):
    log.close()
    sys.exit(134)
for rel, b in data["files"].items():
    p = os.path.join(hdd, "game", data["title"], *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(base64.b64decode(b))
for rel in data.get("dirs", []):
    os.makedirs(os.path.join(hdd, "game", data["title"], *rel.split("/")), exist_ok=True)
log.write("·W 0:00:00.115687 {PKG Installer} PKG: Missing 1377 bytes from PKG total files size.\n")
log.write("·S 0:00:00.125274 GUI: Successfully installed %s (title_id=%s, title=Lorem (Ipsum), version=%s).\n"
          % (pkg, data["title"], data.get("version", "01.00")))
log.close()
sys.exit(134)
'''


def sfo(**kv):
    keys, data, idx = b"", b"", b""
    for k, v in sorted(kv.items()):
        b = v.encode() + b"\0"
        idx += struct.pack("<HHIII", len(keys), 0x0204, len(b), len(b), len(data))
        keys, data = keys + k.encode() + b"\0", data + b
    at = 20 + len(idx)
    return b"\0PSF" + struct.pack("<IIII", 0x101, at, at + len(keys), len(kv)) + idx + keys + data


def pkg(files, title=TITLE, version="01.00", **more):
    """A made-up package the stand-in RPCS3 installs."""
    return json.dumps(dict(more, title=title, version=version,
                           files={n: base64.b64encode(b).decode() for n, b in files.items()})).encode()


GAME = pkg({"PARAM.SFO": sfo(APP_VER="01.00", CATEGORY="HG", TITLE_ID=TITLE), "ICON0.PNG": b"icon",
            "USRDIR/EBOOT.BIN": b"SCE\0game 1.00", "USRDIR/data/a.dat": b"a" * 300}, dirs=["USRDIR/save"])
UP1 = pkg({"PARAM.SFO": sfo(APP_VER="01.01", CATEGORY="GD", TITLE_ID=TITLE), "USRDIR/EBOOT.BIN": b"SCE\0patch 1.01",
           "USRDIR/one.dat": b"1"}, version="01.01")
UP2 = pkg({"PARAM.SFO": sfo(APP_VER="01.02", CATEGORY="GD", TITLE_ID=TITLE), "USRDIR/EBOOT.BIN": b"SCE\0patch 1.02",
           "USRDIR/two.dat": b"2"}, version="01.02")
DLC = pkg({"PARAM.SFO": sfo(CATEGORY="GD", TITLE_ID=TITLE), "USRDIR/dlc/pack.dat": b"d" * 50})


@pytest.fixture
def rpcs3(isolated, tmp_path, monkeypatch):
    """Batocera 44 with the stand-in RPCS3; returns the file listing the packages it was run on."""
    exe, ver = tmp_path / "fake" / "rpcs3", tmp_path / "fake" / "batocera.version"
    exe.parent.mkdir()
    exe.write_text(FAKE)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    ver.write_text("44 2026/10/31 08:59\n")
    monkeypatch.setattr(rommlib, "RPCS3_BIN", str(exe))
    monkeypatch.setattr(rommlib, "BATOCERA_VERSION_FILE", str(ver))
    return os.path.join(rommlib.DATA_DIR, "rpcs3-runs")


def _put(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _tree(root):
    return sorted(os.path.relpath(os.path.join(dp, n), root) for dp, _, ns in os.walk(root) for n in ns)


def _store():
    with open(os.path.join(rommlib.DATA_DIR, "extras.json")) as f:
        return json.load(f)


def _game(*rel):
    return os.path.join(rommlib.rpcs3_games(), TITLE, *rel)


def _read(p):
    with open(p, "rb") as f:
        return f.read()


ROM = {"id": 5, "name": "Lorem"}


def _extras(files):
    """Fetched update and DLC files of ROM, as a download leaves them: {"update/x.pkg": bytes}."""
    out = [_put(rommlib.ps3_root(), "Lorem/" + rel, b) for rel, b in files.items()]
    rommlib.record_extras(ROM, out)
    return out


# ---------------------------------------------------------------- where and when

def test_only_batocera_44_with_rpcs3_and_never_before_its_storage_has_moved(rpcs3, monkeypatch, tmp_path):
    assert rommlib.rpcs3_ready()
    assert rommlib.rpcs3_hdd0() == os.path.join(rommlib.USERDATA, "saves", "ps3", "rpcs3", "dev_hdd0")
    old = os.path.join(rommlib.USERDATA, "system", "configs", "rpcs3", "dev_hdd0")
    os.makedirs(old)                         # an older Batocera's, which 44 moves at the next PS3 game's start
    assert not rommlib.rpcs3_ready()
    os.makedirs(rommlib.rpcs3_hdd0())        # moved (or both there): the new one is RPCS3's
    assert rommlib.rpcs3_ready()
    (tmp_path / "fake" / "batocera.version").write_text("43.1 2026/05/01 10:00\n")
    assert not rommlib.rpcs3_ready()
    (tmp_path / "fake" / "batocera.version").write_text("44 x\n")
    monkeypatch.setattr(rommlib, "RPCS3_BIN", str(tmp_path / "none"))
    assert not rommlib.rpcs3_ready()


def test_the_log_says_whether_it_was_installed():
    ok = "﻿RPCS3\n·! 0:00:00.0 PKG: Path\n·S 0:00:00.12 GUI: Successfully installed /a/b (x).pkg " \
         "(title_id=NPXX12345, title=Lorem (Ipsum), version=02.40).\n"
    assert rommlib.rpcs3_result(ok) == ("NPXX12345", "02.40")
    for log, why in (("·E 0:00:00.02 PKG: PKG file size mismatch (pkg_size=0x5f7620)\n"
                      "·E 0:00:00.02 GUI: Cannot install invalid package: ''\n", "PKG file size mismatch"),
                     ("·E 0:00:00.03 PKG: Not a PKG file!\n·E 0:00:00.03 GUI: Cannot install invalid package: ''\n",
                      "Not a PKG file!"),
                     ("·! 0:00:00.0 SYS: nothing\n", "doesn't say it was installed"), ("", "doesn't say")):
        with pytest.raises(rommlib.Rpcs3Error) as e:
            rommlib.rpcs3_result(log)
        assert why in str(e.value)


# ---------------------------------------------------------------- an update and DLC

def test_updates_go_in_by_version_then_dlc_and_remove_takes_only_them(rpcs3):
    # the game made its own data there before: none of it is the app's
    own = _put(rommlib.rpcs3_games(), TITLE + "/USRDIR/installed.dat", b"the game's own")
    paths = _extras({"update/b_first.pkg": UP2, "update/z_second.pkg": UP1, "dlc/pack.pkg": DLC, "dlc/pack.rap": b"r" * 16})
    titles, failed = rommlib.install_ps3(ROM, paths)
    assert failed == [] and titles == [_game()]
    assert _read(rpcs3).decode().count("\n") == 3
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.02"            # 1.01 first, then 1.02 over it
    assert rommlib.rpcs3_sfo(_game("PARAM.SFO"))["APP_VER"] == "01.02"         # the DLC's own didn't replace it
    assert _tree(_game()) == ["PARAM.SFO", "USRDIR/EBOOT.BIN", "USRDIR/dlc/pack.dat", "USRDIR/installed.dat",
                              "USRDIR/one.dat", "USRDIR/two.dat"]
    rap = os.path.join(rommlib.rpcs3_exdata(), "pack.rap")
    assert _read(rap) == b"r" * 16
    assert os.listdir(rommlib.ps3_root()) == []                                 # the fetched files are gone
    assert not os.path.exists(rommlib.rpcs3_staging())
    assert sorted(os.listdir(rommlib.rpcs3_games())) == [TITLE]                 # none of RPCS3's own new folders
    rec = _store()["5"]
    assert sorted(rec["files"]) == sorted([_game("PARAM.SFO"), _game("USRDIR", "EBOOT.BIN"), _game("USRDIR", "one.dat"),
                                           _game("USRDIR", "two.dat"), _game("USRDIR", "dlc", "pack.dat"), rap])
    assert "was" not in rec and all(rommlib.extras_have(ROM, p) for p in paths)
    assert sorted(rommlib.extras_here(ROM)) == sorted(rec["files"])
    rommlib.remove_extras(ROM)
    assert _tree(_game()) == ["USRDIR/installed.dat"] and _read(own) == b"the game's own"
    assert os.listdir(rommlib.rpcs3_exdata()) == [] and "5" not in _store()
    assert not any(rommlib.extras_have(ROM, p) for p in paths)


def test_an_older_update_never_goes_over_a_newer_one(rpcs3):
    newer = _put(rommlib.rpcs3_games(), TITLE + "/PARAM.SFO", sfo(APP_VER="01.05", CATEGORY="GD"))
    eboot = _put(rommlib.rpcs3_games(), TITLE + "/USRDIR/EBOOT.BIN", b"SCE\0patch 1.05, installed in RPCS3")
    paths = _extras({"update/up.pkg": UP2})
    titles, failed = rommlib.install_ps3(ROM, paths)
    assert failed == [] and titles == [_game()]                 # nothing to do: it's said to be there
    assert _read(eboot) == b"SCE\0patch 1.05, installed in RPCS3" and rommlib.rpcs3_sfo(newer)["APP_VER"] == "01.05"
    assert _tree(_game()) == ["PARAM.SFO", "USRDIR/EBOOT.BIN"]
    assert _store()["5"]["files"] == {} and rommlib.extras_have(ROM, paths[0])
    rommlib.remove_extras(ROM)
    assert _tree(_game()) == ["PARAM.SFO", "USRDIR/EBOOT.BIN"]


def test_a_file_rpcs3_already_had_is_never_replaced(rpcs3):
    theirs = _put(rommlib.rpcs3_games(), TITLE + "/USRDIR/EBOOT.BIN", b"SCE\0installed from RPCS3's own menu")
    paths = _extras({"update/up.pkg": UP1})
    titles, failed = rommlib.install_ps3(ROM, paths)
    assert titles == [] and failed[0][0] == paths[0]
    assert "is in RPCS3 already (saves/ps3/rpcs3/dev_hdd0/game/%s/USRDIR/EBOOT.BIN)" % TITLE in failed[0][1]
    assert _tree(_game()) == ["USRDIR/EBOOT.BIN"] and _read(theirs) == b"SCE\0installed from RPCS3's own menu"
    assert os.path.isfile(paths[0]) and not rommlib.extras_have(ROM, paths[0])       # kept, and not said to be in
    assert not os.path.exists(rommlib.rpcs3_staging())
    rommlib.remove_extras(ROM)                                   # the waiting package is the app's
    assert not os.path.exists(paths[0]) and _read(theirs)


def test_the_very_same_file_stays_rpcs3s_own_and_a_licence_is_never_replaced(rpcs3):
    same = _put(rommlib.rpcs3_games(), TITLE + "/USRDIR/dlc/pack.dat", b"d" * 50)
    rap = _put(rommlib.rpcs3_exdata(), "pack.rap", b"the user's own")
    paths = _extras({"dlc/pack.pkg": DLC, "dlc/pack.rap": b"r" * 16})
    titles, failed = rommlib.install_ps3(ROM, paths)
    assert failed == [] and titles == [_game()]
    assert _read(rap) == b"the user's own" and all(rommlib.extras_have(ROM, p) for p in paths)
    assert sorted(_store()["5"]["files"]) == [_game("PARAM.SFO")]       # only what it added
    rommlib.remove_extras(ROM)
    assert _tree(_game()) == ["USRDIR/dlc/pack.dat"] and os.path.isfile(same) and _read(rap) == b"the user's own"


def test_a_package_rpcs3_turns_away_or_says_nothing_of_stays_with_the_reason(rpcs3):
    paths = _extras({"update/bad.pkg": b"not a package", "dlc/quiet.pkg": pkg({}, silent=True)})
    titles, failed = rommlib.install_ps3(ROM, paths)
    assert titles == [] and [p for p, _ in failed] == paths
    assert failed[0][1] == "RPCS3 says: Not a PKG file!" and "doesn't say it was installed" in failed[1][1]
    assert all(os.path.isfile(p) for p in paths) and not os.path.exists(rommlib.rpcs3_games())
    assert not os.path.exists(rommlib.rpcs3_staging())


def test_it_waits_for_a_running_game_and_stops_when_cancelled(rpcs3):
    paths = _extras({"update/up.pkg": UP1})
    asked = []

    def paused():
        asked.append(1)
        return len(asked) < 3

    assert rommlib.install_ps3(ROM, paths, paused=paused)[1] == [] and len(asked) >= 3

    class Stop(Exception):
        pass

    def stop():
        raise Stop()
    more = _extras({"update/up2.pkg": UP2})
    with pytest.raises(Stop):
        rommlib.install_ps3(ROM, more, stop=stop, paused=lambda: True)
    assert os.path.isfile(more[0]) and not os.path.exists(rommlib.rpcs3_staging())
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.01"


def headed(body, content_id=b"UP0001-" + TITLE.encode() + b"_00-LOREMIPSUM000001", folder=None):
    """A package as far as RPCS3 reads where it goes: its header (the folder is characters 7 to 16 of
    the content id at 0x30) and, for one that names its folder itself, entry 0xA of its metadata."""
    h = bytearray(0x80)
    h[0:4] = b"\x7fPKG"
    h[0x30:0x30 + len(content_id)] = content_id
    meta = b""
    if folder is not None:
        data = bytes(8) + folder + b"\0"
        meta = struct.pack(">II", 0xA, len(data)) + data
        h[8:16] = struct.pack(">II", 0x80, 1)
    return bytes(h) + meta + body


@pytest.mark.parametrize("bad", [dict(content_id=b"UP0001-../../../x_00-LOREMIPSUM000001"),
                                 dict(content_id=b"UP0001-npxx12345_00-LOREMIPSUM000001"),
                                 dict(content_id=b""), dict(folder=b"../../../../../../x"), dict(folder=b"A/B"),
                                 dict(folder=b"..")])
def test_a_package_naming_another_place_than_a_game_folder_never_reaches_rpcs3(rpcs3, bad):
    paths = _extras({"update/up.pkg": headed(UP1, **bad)})
    titles, failed = rommlib.install_ps3(ROM, paths)
    assert titles == [] and failed[0][0] == paths[0] and failed[0][1].startswith("can't read it (")
    assert not os.path.exists(rpcs3) and os.path.isfile(paths[0])          # RPCS3 was never started on it
    assert not os.path.exists(rommlib.rpcs3_games())


def test_a_package_with_a_title_id_of_its_own_is_installed(rpcs3):
    paths = _extras({"update/up.pkg": headed(UP1), "dlc/pack.pkg": headed(DLC, folder=TITLE.encode())})
    assert rommlib.install_ps3(ROM, paths)[1] == []
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.01" and os.path.isfile(_game("USRDIR", "dlc", "pack.dat"))


def test_two_games_installing_at_once_take_turns(rpcs3):
    """One folder inside dev_hdd0 is the app's to install into: a second install waits for the
    first, and never clears it away under it."""
    mine = _extras({"update/up.pkg": UP1})
    other = {"id": 6, "name": "Dolor"}
    theirs = [_put(rommlib.ps3_root(), "Dolor/update/up.pkg", pkg({"USRDIR/EBOOT.BIN": b"SCE\0other"}, title="NPXX54321"))]
    rommlib.record_extras(other, theirs)
    second, got = [], {}

    def paused():
        # RPCS3 has installed the first one's package into the app's folder, and it's about to be
        # moved into place: a second game's install starts
        if not second and sys._getframe(1).f_code.co_name == "_install_ps3":
            second.append(threading.Thread(target=lambda: got.update(r=rommlib.install_ps3(other, theirs))))
            second[0].start()
            second[0].join(1.5)
            assert second[0].is_alive()
        return False
    assert rommlib.install_ps3(ROM, mine, paused=paused)[1] == []
    second[0].join(30)
    assert got["r"][1] == [] and not os.path.exists(rommlib.rpcs3_staging())
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.01"
    assert _read(os.path.join(rommlib.rpcs3_games(), "NPXX54321", "USRDIR", "EBOOT.BIN")) == b"SCE\0other"


def test_a_file_being_replaced_when_the_box_went_off_is_still_the_apps(rpcs3):
    paths = _extras({"update/up.pkg": UP1})
    rommlib.install_ps3(ROM, paths)
    got = _store()
    eboot = _game("USRDIR", "EBOOT.BIN")
    # as the record stands while 1.02 moves in: the file's new signature noted, the one there under "was"
    got["5"]["was"] = {eboot: got["5"]["files"][eboot]}
    got["5"]["files"][eboot] = [1, 2, 3]
    rommlib.atomic_write_json(os.path.join(rommlib.DATA_DIR, "extras.json"), got)
    more = _extras({"update/up2.pkg": UP2})
    assert rommlib.install_ps3(ROM, more)[1] == [] and _read(eboot) == b"SCE\0patch 1.02"
    rommlib.remove_extras(ROM)
    assert not os.path.exists(_game())


def test_an_update_cut_off_while_moving_in_isnt_said_to_be_installed(rpcs3, monkeypatch):
    paths = _extras({"update/up.pkg": UP1})
    real, moved = os.replace, []

    class Cut(BaseException):
        """The box going off."""

    def replace(s, d):
        if rommlib.RPCS3_STAGING in s and rommlib.rpcs3_games() in d:
            moved.append(d)
            if len(moved) == 2:
                raise Cut()
        return real(s, d)
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(Cut):
        rommlib.install_ps3(ROM, paths)
    monkeypatch.setattr(os, "replace", real)
    assert len(_tree(_game())) == 1 and os.path.isfile(paths[0])
    assert not rommlib.extras_have(ROM, paths[0])          # Get, not Remove: it isn't all in
    assert moved[0] in _store()["5"]["files"]               # what did move is known as the app's
    more = _extras({"update/up2.pkg": UP2})                 # and a second cut, one file later, loses none
    del moved[:]
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(Cut):
        rommlib.install_ps3(ROM, more)
    monkeypatch.setattr(os, "replace", real)
    del moved[:]
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(Cut):
        rommlib.install_ps3(ROM, more)
    monkeypatch.setattr(os, "replace", real)
    assert rommlib.install_ps3(ROM, more)[1] == [] and rommlib.extras_have(ROM, more[0])
    assert rommlib.install_ps3(ROM, paths)[1] == [] and rommlib.extras_have(ROM, paths[0])
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.02"
    rommlib.remove_extras(ROM)
    assert not os.path.exists(_game())


# ---------------------------------------------------------------- downloads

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


def _downloader(api, **cfg):
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = api, dict(rommlib.DEFAULT_CONFIG, **cfg), {"ps3": set(PS3)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    return d


def _rom(files, extra=(), name="Lorem"):
    folder = len(files) > 1
    main = next(iter(files))
    return {"id": 5, "name": "Lorem", "fs_name": name if folder else main, "fs_name_no_ext": name,
            "full_path": "ps3/" + (name if folder else main), "has_multiple_files": folder, "platform_slug": "ps3",
            "fs_size_bytes": sum(len(b) for b in files.values()),
            "files": [{"id": 50 + i, "file_name": n.rsplit("/", 1)[-1],
                       "full_path": "ps3/%s%s" % (name + "/" if folder or cat else "", n),
                       "file_size_bytes": len(b), "category": cat}
                      for i, (n, b, cat) in enumerate([(n, b, None) for n, b in files.items()] + list(extra))]}


def _download(files, extra=(), extras=False, **cfg):
    rom = _rom(files, extra)
    bodies = dict(files, **{n.rsplit("/", 1)[-1]: b for n, b, _ in extra})
    d = _downloader(_Api(rom, bodies), **cfg)
    j = rommlib.Job(dict(rom, _extras=True) if extras else rom, "ps3")
    d.jobs.append(j)
    d._post(j, d._process(j))
    return d, j, os.path.join(rommlib.ROMS_ROOT, "ps3"), rom


def test_a_psn_game_is_installed_and_gets_the_file_batocera_starts_it_by(rpcs3):
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME})
    assert sorted(os.listdir(sysdir)) == ["Lorem.pkg", "Lorem.psn"]
    launcher = os.path.join(sysdir, "Lorem.psn")
    assert _read(launcher) == (TITLE + "\n").encode()
    assert j.message == "Ready to play" and not j.not_playable, j.message
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0game 1.00" and os.path.isdir(_game("USRDIR", "save"))
    rec = d.library.snapshot()["5"]
    assert launcher in rec["paths"] and launcher in rec["files"]
    assert rommlib.play_target(d.library, rom, "ps3", es={"ps3": PS3}) == (launcher, None)
    # what RPCS3 holds of it is the game's: not what Remove its update and DLC takes
    assert "5" not in _store() and len(_store()["5:game"]["files"]) == 4
    assert rommlib.extras_here(rom) == [] and rommlib.remove_extras(rom) == 0
    assert os.path.isfile(_game("USRDIR", "EBOOT.BIN"))
    saved = _put(rommlib.rpcs3_games(), TITLE + "/USRDIR/save/progress.dat", b"made while playing")
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == []
    assert _tree(_game()) == ["USRDIR/save/progress.dat"] and os.path.isfile(saved)       # only what the app put there went
    assert _store() == {}


def test_a_psn_game_in_a_folder_with_its_licence_and_its_update_from_romm(rpcs3):
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME, "Lorem.rap": b"r" * 16},
                                  [("update/up2.pkg", UP2, "update"), ("update/up1.pkg", UP1, "update"),
                                   ("dlc/pack.pkg", DLC, "dlc"), ("dlc/pack.edat", b"e" * 8, "dlc")], extras=True)
    assert sorted(os.listdir(sysdir)) == ["Lorem", "Lorem.psn"]
    assert sorted(os.listdir(os.path.join(sysdir, "Lorem"))) == ["Lorem.pkg", "Lorem.rap"]
    assert j.message == "Ready to play", j.message
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.02"
    assert sorted(os.listdir(rommlib.rpcs3_exdata())) == ["Lorem.rap", "pack.edat"]
    files = rommlib.romm_extra_files(rom, "ps3")
    assert [f["file_name"] for f in files] == ["up1.pkg", "up2.pkg", "pack.edat", "pack.pkg"]
    assert rommlib.extras_about(files) == "Update and 1 DLC"
    assert rommlib.extras_on_box(rom, files, "ps3")
    # an update replaces the game's own files, so it goes with the game only
    assert rommlib.extras_here(rom) == [] and not _store()["5"]["files"]
    d.library.uninstall(rom, "ps3")
    assert not os.path.exists(_game()) and os.listdir(rommlib.rpcs3_exdata()) == [] and os.listdir(sysdir) == []


def test_a_disc_games_update_and_dlc_come_with_it_and_are_removed_alone(rpcs3):
    disc = {"PS3_DISC.SFB": b"sfb", "PARAM.SFO": b"\0PSF", "EBOOT.BIN": b"SCE\0"}
    rom = _rom(disc, [("update/up1.pkg", UP1, "update"), ("dlc/pack.pkg", DLC, "dlc")])
    for f, rel in zip(rom["files"], ("PS3_DISC.SFB", "PS3_GAME/PARAM.SFO", "PS3_GAME/USRDIR/EBOOT.BIN")):
        f["full_path"] = "ps3/Lorem/" + rel
    bodies = dict(disc, **{"up1.pkg": UP1, "pack.pkg": DLC})
    d = _downloader(_Api(rom, bodies))
    j = rommlib.Job(dict(rom, _extras=True), "ps3")
    d.jobs.append(j)
    d._post(j, d._process(j))
    assert j.message.startswith("Ready to play"), j.message
    assert os.listdir(os.path.join(rommlib.ROMS_ROOT, "ps3")) == ["Lorem.ps3"]
    assert _tree(_game()) == ["PARAM.SFO", "USRDIR/EBOOT.BIN", "USRDIR/dlc/pack.dat", "USRDIR/one.dat"]
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "ps3"), "ps3")
    assert len(rommlib.extras_here(rom)) == 4
    rommlib.remove_extras(rom)
    assert not os.path.exists(_game()) and os.path.isdir(os.path.join(rommlib.ROMS_ROOT, "ps3", "Lorem.ps3"))


def test_switched_off_or_on_an_older_batocera_the_package_stays_as_it_is(rpcs3, tmp_path):
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME}, [("update/up1.pkg", UP1, "update")], extras=True,
                                  ps3_install=False)
    assert os.listdir(sysdir) == ["Lorem.pkg"] and not os.path.exists(rpcs3)
    assert j.message == "Downloaded, not playable: RPCS3 has to install it first (see the docs)"
    assert rommlib.romm_extra_files(rom, "ps3", d.cfg) == [] and len(rommlib.romm_extras_shown(rom, "ps3")) == 1
    assert not os.path.exists(rommlib.rpcs3_hdd0())
    (tmp_path / "fake" / "batocera.version").write_text("43.1\n")
    assert rommlib.romm_extra_files(rom, "ps3") == []


def test_a_game_rpcs3_wont_install_says_why_and_isnt_ready(rpcs3):
    d, j, sysdir, rom = _download({"Lorem.pkg": b"junk"})
    assert os.listdir(sysdir) == ["Lorem.pkg"]
    assert j.message == ("Downloaded, not playable: RPCS3 has to install it first (see the docs), but "
                         "Lorem.pkg wasn't installed: RPCS3 says: Not a PKG file!")


def test_a_psn_name_thats_taken_is_left_and_said(rpcs3):
    theirs = _put(os.path.join(rommlib.ROMS_ROOT, "ps3"), "Lorem.psn", b"NPYY00001\n")
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME})
    assert _read(theirs) == b"NPYY00001\n" and "Lorem.psn is already there" in j.message


def test_a_psn_file_the_owner_made_for_the_same_game_is_used_and_never_deleted(rpcs3):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "ps3")
    for rel, b in json.loads(GAME)["files"].items():       # the same title, installed by hand in RPCS3
        _put(rommlib.rpcs3_games(), TITLE + "/" + rel, base64.b64decode(b))
    theirs = _put(sysdir, "Lorem.psn", (TITLE + "\n").encode())
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME})
    assert j.message == "Ready to play", j.message
    rec = d.library.snapshot()["5"]
    assert theirs in rec["paths"] and theirs not in rec["files"]
    assert rommlib.play_target(d.library, rom, "ps3", es={"ps3": PS3}) == (theirs, None)
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == ["Lorem.psn"] and _read(theirs) == (TITLE + "\n").encode()


# ---------------------------------------------------------------- an install that has to wait

PLAYING = "/userdata/roms/snes/Dolor.sfc"


def test_a_game_running_leaves_the_install_waiting_and_the_download_recorded(rpcs3, monkeypatch):
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: PLAYING)
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME})         # (it returns: nothing waits for the game to end)
    package = os.path.join(sysdir, "Lorem.pkg")
    assert j.state == rommlib.Job.DONE
    assert j.message == "Downloaded, not playable: RPCS3 has to install it first (see the docs)"
    assert os.listdir(sysdir) == ["Lorem.pkg"] and not os.path.exists(rpcs3)        # RPCS3 wasn't started
    assert package in d.library.snapshot()["5"]["files"] and j.made == []
    assert list(rommlib.pending_installs()) == ["5"]
    assert d.install_pending() == 0 and list(rommlib.pending_installs()) == ["5"]   # still playing
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    assert d.install_pending() == 1 and rommlib.pending_installs() == {}
    launcher = os.path.join(sysdir, "Lorem.psn")
    assert _read(launcher) == (TITLE + "\n").encode() and _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0game 1.00"
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [launcher, package] and launcher in rec["files"] and package in rec["files"]
    assert j.message == "Ready to play" and not j.not_playable
    assert rommlib.play_target(d.library, rom, "ps3", es={"ps3": PS3}) == (launcher, None)
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == [] and not os.path.exists(_game())


def test_the_app_closing_during_the_install_keeps_the_download_and_it_is_installed_next_time(rpcs3, monkeypatch):
    rom = _rom({"Lorem.pkg": GAME})
    d = _downloader(_Api(rom, {"Lorem.pkg": GAME}))
    j = rommlib.Job(rom, "ps3")
    d.jobs.append(j)
    post = d._process(j)
    real = rommlib.rpcs3_stage

    def stage(path, stop=None, paused=None):
        j.pause = True                          # the app closes (pause_all) while RPCS3 installs
        j.cancel.set()
        stop()
    monkeypatch.setattr(rommlib, "rpcs3_stage", stage)
    d._post(j, post)
    sysdir = os.path.join(rommlib.ROMS_ROOT, "ps3")
    assert j.state == rommlib.Job.DONE and j.not_playable and j.made == []
    assert os.listdir(sysdir) == ["Lorem.pkg"] and list(d.library.snapshot()) == ["5"]
    assert list(rommlib.pending_installs()) == ["5"] and not os.path.exists(rommlib.rpcs3_staging())
    monkeypatch.setattr(rommlib, "rpcs3_stage", real)
    again = _downloader(_Api(rom, {"Lorem.pkg": GAME}))        # the app, started again
    assert again.install_pending() == 1 and rommlib.pending_installs() == {}
    assert sorted(os.listdir(sysdir)) == ["Lorem.pkg", "Lorem.psn"]
    assert os.path.join(sysdir, "Lorem.psn") in again.library.snapshot()["5"]["files"]


def test_a_game_starting_during_the_install_stops_it_and_it_is_done_again_after(rpcs3, monkeypatch):
    asked = []

    def running(*a, **k):
        asked.append(1)
        return PLAYING if len(asked) > 2 else ""             # it starts once RPCS3 is at work
    monkeypatch.setattr(rommlib, "es_running_game", running)
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME})
    assert j.not_playable and os.listdir(sysdir) == ["Lorem.pkg"] and not os.path.exists(_game())
    assert list(rommlib.pending_installs()) == ["5"] and not os.path.exists(rommlib.rpcs3_staging())
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    assert d.install_pending() == 1 and j.message == "Ready to play"


def test_an_update_fetched_while_a_game_runs_is_installed_once_it_has_ended(rpcs3, monkeypatch):
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: PLAYING)
    disc = {"PS3_DISC.SFB": b"sfb", "PARAM.SFO": b"\0PSF", "EBOOT.BIN": b"SCE\0"}
    rom = _rom(disc, [("update/up1.pkg", UP1, "update")])
    for f, rel in zip(rom["files"], ("PS3_DISC.SFB", "PS3_GAME/PARAM.SFO", "PS3_GAME/USRDIR/EBOOT.BIN")):
        f["full_path"] = "ps3/Lorem/" + rel
    d = _downloader(_Api(rom, dict(disc, **{"up1.pkg": UP1})))
    j = rommlib.Job(dict(rom, _extras=True), "ps3")
    d.jobs.append(j)
    d._post(j, d._process(j))
    files = rommlib.romm_extra_files(rom, "ps3")
    assert j.message == "Ready to play" and not os.path.exists(_game())          # the disc game plays; its update waits
    assert len(rommlib.extras_here(rom)) == 1 and not rommlib.extras_on_box(rom, files, "ps3")
    assert list(rommlib.pending_installs()) == ["5"]
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    assert d.install_pending() == 1 and rommlib.pending_installs() == {}
    assert _read(_game("USRDIR", "EBOOT.BIN")) == b"SCE\0patch 1.01" and rommlib.extras_on_box(rom, files, "ps3")


def test_a_psn_game_downloaded_again_keeps_one_file_to_start_it(rpcs3):
    d, j, sysdir, rom = _download({"Lorem.pkg": GAME})
    d2, j2, sysdir, rom = _download({"Lorem.pkg": GAME})
    launcher = os.path.join(sysdir, "Lorem.psn")
    assert j2.message == "Ready to play" and sorted(os.listdir(sysdir)) == ["Lorem.pkg", "Lorem.psn"]
    assert launcher in d2.library.snapshot()["5"]["files"]
    d2.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == [] and not os.path.exists(_game())
