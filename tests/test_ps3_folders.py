"""PS3 games RomM keeps as files EmulationStation can't list (Batocera 44: .iso, .ps3 folders, .psn,
.squashfs): a disc's folder is named Game.ps3; a PSN game (a .pkg, or the folder a package installs)
says RPCS3 has to install it first; RomM's update and DLC are said on the game's page."""
import os
import threading

import rommlib

PS3 = {".iso", ".ps3", ".psn", ".squashfs"}
DISC = {"PS3_DISC.SFB": b"sfb", "PS3_GAME/PARAM.SFO": b"\0PSF", "PS3_GAME/USRDIR/EBOOT.BIN": b"SCE\0"}
PSN = {"PARAM.SFO": b"\0PSF", "USRDIR/EBOOT.BIN": b"SCE\0", "ICON0.PNG": b"png"}
WAIT = "RPCS3 has to install it first (see the docs)"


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
        return _Resp(next(b for n, b in self.bodies.items() if url.endswith(os.path.basename(n))))


def _download(files):
    """A RomM PS3 game kept as the folder "Lorem Quest" holding files ({relative path: bytes})."""
    rom = {"id": 5, "name": "Lorem Quest", "fs_name": "Lorem Quest", "full_path": "ps3/Lorem Quest",
           "has_multiple_files": True, "fs_size_bytes": sum(len(b) for b in files.values()),
           "files": [{"id": 50 + i, "file_name": os.path.basename(n),
                      "full_path": "ps3/Lorem Quest/" + n, "file_size_bytes": len(b)}
                     for i, (n, b) in enumerate(files.items())]}
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = _Api(rom, files), dict(rommlib.DEFAULT_CONFIG), {"ps3": set(PS3)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    j = rommlib.Job(rom, "ps3")
    d.jobs.append(j)
    d._post(j, d._process(j))
    return d, j, os.path.join(rommlib.ROMS_ROOT, "ps3")


def test_a_discs_folder_is_named_so_es_lists_it(isolated):
    d, j, sysdir = _download(DISC)
    assert os.listdir(sysdir) == ["Lorem Quest.ps3"]
    folder = os.path.join(sysdir, "Lorem Quest.ps3")
    assert os.path.isfile(os.path.join(folder, "PS3_GAME", "USRDIR", "EBOOT.BIN"))
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [folder]
    assert j.message == "Ready to play"
    assert rommlib.play_target(d.library, {"id": 5, "fs_name": "Lorem Quest"}, "ps3", es={"ps3": PS3})[0] == folder
    assert rommlib.remove_game_path(folder, "ps3")[1] == [] and os.listdir(sysdir) == []


def test_a_psn_games_folder_keeps_its_name_and_says_rpcs3_installs_it(isolated):
    d, j, sysdir = _download(PSN)
    assert os.listdir(sysdir) == ["Lorem Quest"]
    assert j.message == "Downloaded, not playable: " + WAIT


def _make(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def test_what_rpcs3_has_to_install_first(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "ps3")
    cfg = dict(rommlib.DEFAULT_CONFIG)
    pkg = _make(os.path.join(sysdir, "Lorem Quest.pkg"))
    assert rommlib.not_unpacked("ps3", [pkg], cfg) == WAIT
    zipped = os.path.join(sysdir, "Ipsum")                  # a zip of a package and its licence, unpacked
    _make(os.path.join(zipped, "UP0000-NPUB00000_00-LOREMIPSUM000000.pkg"))
    _make(os.path.join(zipped, "UP0000-NPUB00000_00-LOREMIPSUM000000.rap"))
    assert rommlib.not_unpacked("ps3", [zipped], cfg) == WAIT
    # what ES lists and RPCS3 boots: nothing to say
    disc = os.path.join(sysdir, "Dolor.ps3")
    _make(os.path.join(disc, "PS3_GAME", "USRDIR", "EBOOT.BIN"))
    for p in (disc, _make(os.path.join(sysdir, "Sit.iso")), _make(os.path.join(sysdir, "Amet.psn"), b"NPUB00000\n"),
              _make(os.path.join(sysdir, "Elit.squashfs"))):
        assert rommlib.not_unpacked("ps3", [p], cfg) is None, p


def test_a_ps3_folder_of_the_psn_layout_says_so(isolated):
    """RPCS3 boots a .ps3 folder's PS3_GAME/USRDIR/EBOOT.BIN: a PSN game's folder named .ps3 doesn't start."""
    folder = os.path.join(rommlib.ROMS_ROOT, "ps3", "Lorem.ps3")
    for n in PSN:
        _make(os.path.join(folder, n))
    assert rommlib.not_unpacked("ps3", [folder], dict(rommlib.DEFAULT_CONFIG)) == WAIT


def test_romms_ps3_update_and_dlc_are_shown_not_fetched():
    rom = {"files": [{"id": 1, "file_name": "Lorem Quest.zip", "category": "game", "file_size_bytes": 10},
                     {"id": 2, "file_name": "UP0000-BLUS00000_00-LOREM-A0102-V0100-PE.pkg", "category": "update",
                      "file_size_bytes": 20},
                     {"id": 3, "file_name": "UP0000-BLUS00000_00-LOREMDLC.pkg", "category": "dlc",
                      "file_size_bytes": 30}]}
    shown = rommlib.romm_extras_shown(rom, "ps3")
    assert [f["file_name"] for f in shown] == ["UP0000-BLUS00000_00-LOREM-A0102-V0100-PE.pkg",
                                              "UP0000-BLUS00000_00-LOREMDLC.pkg"]
    assert rommlib.extras_about(shown) == "Update and 1 DLC" and rommlib.extras_bytes(shown) == 50
    assert rommlib.romm_extra_files(rom, "ps3") == []
