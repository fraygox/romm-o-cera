"""A 3DS game kept as a decrypted .cia is installed by Azahar itself once it's downloaded
(Batocera 44: "azahar -i", no window) and gets the "Game.app" link EmulationStation starts it by;
the .cia goes once it's in (tests/test_installer_cleanup.py).
Never over a title in Azahar the app didn't install, never while a game runs; deleting the game
takes exactly what the install made, and leaves the title's saves."""
import json
import os
import stat
import sys
import threading

import pytest

import rommlib

N3DS = {".3ds", ".app", ".cci", ".cia", ".cxi", ".zcci", ".zcia", ".zcxi"}
TITLE, CONTENT = "000400000f00d100", "0a1b2c3d"

# What Azahar does with "-i file.cia", as seen on Batocera 44: the TMD and each content into
# $XDG_DATA_HOME/azahar-emu/sdmc/.../title/<high>/<low>/content, a ticket into nand/dbs/ticket.db;
# exit 0 "Installed CIA successfully.", 6 "CIA is invalid.", 7 "CIA is encrypted.", 4 "File not found."
FAKE_AZAHAR = r'''#!%s
import os, sys
assert sys.argv[1] == "-i" and os.environ["QT_QPA_PLATFORM"] == "offscreen", sys.argv
up = lambda n: (n + 63) // 64 * 64
def fail(rc, why):
    print("Failed to install CIA: %%s." %% why)
    sys.exit(rc)
try:
    b = open(sys.argv[2], "rb").read()
except OSError:
    fail(4, "File not found")
hsize, cert, tik, tmd = (int.from_bytes(b[o:o + 4], "little") for o in (0, 8, 12, 16))
t = b[up(hsize) + up(cert) + up(tik):][:tmd]
if int.from_bytes(t[:4], "big") != 0x10004 or b"BROKEN" in b:
    fail(6, "CIA is invalid")
chunks = 0x140 + 0xC4 + 64 * 0x24
if t[chunks + 7] & 1:
    fail(7, "CIA is encrypted")
title, cid = t[0x140 + 0x4C:0x140 + 0x54].hex(), t[chunks:chunks + 4].hex()
home = os.path.join(os.environ["XDG_DATA_HOME"], "azahar-emu")
content = os.path.join(home, "sdmc", "Nintendo 3DS", "0" * 32, "0" * 32, "title", title[:8], title[8:], "content")
os.makedirs(content, exist_ok=True)
os.makedirs(os.path.join(home, "nand", "dbs", "ticket.db"), exist_ok=True)
for n in os.listdir(content):
    os.remove(os.path.join(content, n))
open(os.path.join(content, "00000000.tmd"), "wb").write(t)
open(os.path.join(content, cid + ".app"), "wb").write(b[up(hsize) + up(cert) + up(tik) + up(tmd):])
open(os.path.join(home, "nand", "dbs", "ticket.db", title.upper() + ".0004AAAABBBBCCCC.tik"), "wb").write(b"t" * 848)
print("Installed CIA successfully.")
''' % sys.executable


def build_cia(body=b"NCCH" * 200, title=TITLE, content=CONTENT, encrypted=False, version=0):
    """A CIA as far as its header and TMD go: one content, RSA-2048 signed TMD."""
    up = lambda n: (n + 63) // 64 * 64                      # noqa: E731
    hdr, cert, tik = 0x2020, 0xA00, 0x350
    chunks = 0x140 + 0xC4 + 64 * 0x24
    tmd = bytearray(chunks + 0x30)
    tmd[0:4] = (0x10004).to_bytes(4, "big")
    tmd[0x140 + 0x4C:0x140 + 0x54] = bytes.fromhex(title)
    tmd[0x140 + 0x9C:0x140 + 0x9E] = version.to_bytes(2, "big")
    tmd[0x140 + 0x9E:0x140 + 0xA0] = (1).to_bytes(2, "big")
    tmd[chunks:chunks + 4] = bytes.fromhex(content)
    tmd[chunks + 6:chunks + 8] = (1 if encrypted else 0).to_bytes(2, "big")
    head = bytearray(up(hdr) + up(cert) + up(tik))
    for off, v in ((0, hdr), (8, cert), (12, tik), (16, len(tmd))):
        head[off:off + 4] = v.to_bytes(4, "little")
    return bytes(head + tmd) + b"\0" * (up(len(tmd)) - len(tmd)) + body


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

    def __init__(self, detail, body):
        self.detail, self.body, self.s = detail, body, self

    rom_batch, roms_by_id = (lambda self, ids, files=True: None), rommlib.Api.roms_by_id     # (a RomM that can't: one each)

    def rom(self, rid):
        return self.detail

    def get(self, url, headers=None, **k):
        return _Resp(self.body)


NAME = "Lorem Ipsum (World).cia"


def _rom(body):
    return {"id": 7, "name": "Lorem Ipsum", "fs_name": NAME, "full_path": "3ds/" + NAME,
            "has_multiple_files": False, "fs_size_bytes": len(body),
            "files": [{"id": 70, "file_name": NAME, "full_path": "3ds/" + NAME, "file_size_bytes": len(body),
                       "category": None}]}


@pytest.fixture
def box(isolated, tmp_path, monkeypatch):
    """A box with Azahar on it and no game running."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "azahar"
    exe.write_text(FAKE_AZAHAR)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", "%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]))
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "azahar_running", lambda: False)
    return tmp_path


def _download(body, exts=N3DS, cfg=None, cancel=False):
    rom = _rom(body)
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = _Api(rom, body), dict(rommlib.DEFAULT_CONFIG, **(cfg or {})), {"3ds": set(exts)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    j = rommlib.Job(rom, "3ds")
    d.jobs.append(j)
    post = d._process(j)
    if cancel:
        j.cancel.set()
    d._post(j, post)
    return d, j, os.path.join(rommlib.ROMS_ROOT, "3ds")


def _content():
    return rommlib.azahar_content(TITLE)


def _queued():
    with open(rommlib.GAMELIST_QUEUE) as f:
        return [json.loads(ln) for ln in f]


def test_the_title_id_and_the_main_content_come_from_the_tmd(tmp_path):
    p = tmp_path / "a.cia"
    p.write_bytes(build_cia())
    assert rommlib.cia_title(str(p)) == (TITLE, CONTENT)
    p.write_bytes(b"\0" * 40)
    assert rommlib.cia_title(str(p)) is None and rommlib.cia_title(str(tmp_path / "none.cia")) is None


def test_a_decrypted_cia_is_installed_and_es_gets_a_link_to_start_it(box):
    body = build_cia()
    d, j, sysdir = _download(body)
    link, cia = os.path.join(sysdir, "Lorem Ipsum (World).app"), os.path.join(sysdir, NAME)
    assert os.listdir(sysdir) == ["Lorem Ipsum (World).app"]                    # the .cia went once it was in
    assert not os.path.islink(link) and os.path.samefile(link, os.path.join(_content(), CONTENT + ".app"))
    assert open(link, "rb").read() == b"NCCH" * 200
    assert j.message == "Ready to play" and not j.not_playable
    rec = d.library.snapshot()["7"]
    assert rec["paths"] == [link] and link in rec["files"] and cia not in rec["files"]
    rom = {"id": 7, "fs_name": NAME}
    assert rommlib.play_target(d.library, rom, "3ds", es={"3ds": N3DS}) == (link, None)
    assert rommlib.not_unpacked("3ds", [link], {}) is None
    # ES is told of the link: it is the game
    (entry,) = _queued()
    assert entry["paths"] == [link]
    # what the install made is recorded, file by file
    made = rommlib.azahar_installed(rom)
    assert sorted(os.path.basename(p) for p in made) == sorted(
        ["00000000.tmd", CONTENT + ".app", TITLE.upper() + ".0004AAAABBBBCCCC.tik"])


def test_deleting_the_game_takes_only_what_the_install_made(box):
    d, j, sysdir = _download(build_cia())
    title = os.path.dirname(_content())
    save = os.path.join(title, "data", "00000001", "save.bin")
    os.makedirs(os.path.dirname(save))
    open(save, "wb").write(b"s" * 9)                       # the game's save, beside its content
    other = os.path.join(rommlib.azahar_titles(), "00040000", "0aaaaa00", "content", "11111111.app")
    os.makedirs(os.path.dirname(other))
    open(other, "wb").write(b"theirs")                     # another title, installed in Azahar itself
    put = os.path.join(_content(), "cmd", "00000001.cmd")
    os.makedirs(os.path.dirname(put))
    open(put, "wb").write(b"later")                        # something put into the title's content since
    d.library.uninstall({"id": 7, "fs_name": NAME}, "3ds")
    assert os.listdir(sysdir) == []
    left = sorted(os.path.relpath(os.path.join(dp, n), rommlib.azahar_home())
                  for dp, _, ns in os.walk(rommlib.azahar_home()) for n in ns)
    assert left == sorted(os.path.relpath(p, rommlib.azahar_home()) for p in (save, other, put))
    assert rommlib.azahar_installed({"id": 7}) == []
    assert json.load(open(os.path.join(rommlib.DATA_DIR, "azahar.json"))) == {}


def test_with_no_saves_the_titles_folders_go_too(box):
    d, j, sysdir = _download(build_cia())
    d.library.uninstall({"id": 7, "fs_name": NAME}, "3ds")
    assert os.listdir(rommlib.azahar_titles()) == []       # the folders the install made, emptied
    assert os.path.isdir(rommlib.azahar_tickets())         # Azahar's own folders stay


def test_a_title_installed_in_azahar_already_is_never_installed_over(box):
    theirs = os.path.join(_content(), CONTENT + ".app")
    os.makedirs(_content())
    open(theirs, "wb").write(b"their install")
    d, j, sysdir = _download(build_cia())
    assert os.listdir(sysdir) == [NAME]
    assert open(theirs, "rb").read() == b"their install" and os.listdir(_content()) == [CONTENT + ".app"]
    assert j.not_playable and "it's in Azahar already" in j.message
    assert not os.path.exists(os.path.join(rommlib.DATA_DIR, "azahar.json"))
    # deleting the game leaves their install alone
    d.library.uninstall({"id": 7, "fs_name": NAME}, "3ds")
    assert open(theirs, "rb").read() == b"their install"


def test_an_encrypted_cia_is_not_given_to_azahar(box):
    d, j, sysdir = _download(build_cia(encrypted=True))
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    assert j.not_playable and "an encrypted .cia" in j.message


def test_a_failed_install_leaves_nothing_behind_and_says_why(box):
    d, j, sysdir = _download(build_cia(body=b"BROKEN"))
    assert os.listdir(sysdir) == [NAME]                    # the .cia is kept, no link
    assert json.load(open(os.path.join(rommlib.DATA_DIR, "azahar.json"))) == {}
    assert not os.path.isdir(_content())
    assert j.not_playable and "a .cia must be installed" in j.message
    assert j.warn == "Azahar couldn't install it (CIA is invalid)" and j.warn in j.message


@pytest.mark.parametrize("why", ["off", "no .app in ES", "no azahar"])
def test_turned_off_or_without_azahar_the_cia_stays_as_it_came(box, monkeypatch, why):
    if why == "no azahar":
        monkeypatch.setattr(rommlib, "azahar_path", lambda: None)
    d, j, sysdir = _download(build_cia(), exts=N3DS - {".app"} if why == "no .app in ES" else N3DS,
                             cfg={"azahar_install": False} if why == "off" else None)
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    assert j.not_playable and "a .cia must be installed" in j.message


def test_it_is_never_installed_while_a_game_runs(box, monkeypatch):
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/snes/Dolor.sfc")
    d, j, sysdir = _download(build_cia(), cancel=True)     # (the app closing ends the wait)
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: None)      # ES can't say: not now
    d, j, sysdir = _download(build_cia())
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "azahar_running", lambda: True)               # Azahar is open
    d, j, sysdir = _download(build_cia(), cancel=True)
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())


def test_with_no_room_for_the_install_azahar_isnt_started(box, monkeypatch):
    real = rommlib.Downloader._free_bytes
    os.makedirs(rommlib.SAVES_ROOT, exist_ok=True)
    monkeypatch.setattr(rommlib.Downloader, "_free_bytes", lambda self, path: (
        100 if os.path.normpath(path).startswith(rommlib.SAVES_ROOT) else real(self, path)))
    d, j, sysdir = _download(build_cia())
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    assert j.not_playable and "more room is needed to install it" in j.warn, j.message
    assert not os.path.exists(os.path.join(rommlib.DATA_DIR, "azahar.json"))


class _Killed(BaseException):
    """The app going away while Azahar installs."""


def _cut_off(monkeypatch, tmp_path, body=None):
    """An install the app was killed during: Azahar had written the title's .tmd and its ticket."""
    cia = tmp_path / "Lorem.cia"
    cia.write_bytes(body or build_cia())
    real = rommlib._az_run

    def run(exe, path):
        real(exe, path)
        os.remove(os.path.join(_content(), CONTENT + ".app"))
        raise _Killed()
    monkeypatch.setattr(rommlib, "_az_run", run)
    info = rommlib.cia_title(str(cia))
    with pytest.raises(_Killed):
        rommlib.azahar_install({"id": 7, "name": "Lorem"}, str(cia), rommlib.azahar_path(), info)
    monkeypatch.setattr(rommlib, "_az_run", real)
    assert os.listdir(_content()) == ["00000000.tmd"]
    return str(cia), info


def test_an_install_the_app_was_killed_during_is_known_as_its_own_and_done_again(box, monkeypatch, tmp_path):
    rom = {"id": 7, "name": "Lorem"}
    cia, info = _cut_off(monkeypatch, tmp_path)
    assert not rommlib.azahar_theirs(rom, TITLE)           # what it left is the app's, not "in Azahar already"
    assert rommlib.azahar_theirs({"id": 8}, TITLE)         # (to any other game it's somebody's)
    main = rommlib.azahar_install(rom, cia, rommlib.azahar_path(), info)
    assert open(main, "rb").read() == b"NCCH" * 200 and len(rommlib.azahar_installed(rom)) == 3
    rommlib.azahar_remove(rom)
    assert os.listdir(rommlib.azahar_titles()) == [] and os.listdir(rommlib.azahar_tickets()) == []


def test_deleting_a_game_whose_install_was_cut_off_takes_what_it_left(box, monkeypatch, tmp_path):
    theirs = os.path.join(rommlib.azahar_tickets(), TITLE + ".0004111122223333.tik")
    os.makedirs(rommlib.azahar_tickets())
    open(theirs, "wb").write(b"a ticket that was there")
    _cut_off(monkeypatch, tmp_path)
    assert rommlib.azahar_remove({"id": 7}) > 0
    assert os.listdir(rommlib.azahar_titles()) == [] and os.listdir(rommlib.azahar_tickets()) == [os.path.basename(theirs)]
    assert json.load(open(os.path.join(rommlib.DATA_DIR, "azahar.json"))) == {}


def test_a_cia_that_arrives_while_a_game_runs_is_installed_once_it_has_ended(box, monkeypatch):
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/snes/Dolor.sfc")
    d, j, sysdir = _download(build_cia())                  # (it returns: nothing waits for the game to end)
    link, cia = os.path.join(sysdir, "Lorem Ipsum (World).app"), os.path.join(sysdir, NAME)
    assert j.state == rommlib.Job.DONE and j.not_playable and "a .cia must be installed" in j.message
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    assert cia in d.library.snapshot()["7"]["files"] and list(rommlib.pending_installs()) == ["7"]
    assert len(_queued()) == 1 and "hide" not in _queued()[0]      # ES is told of the .cia as it is, for now
    assert d.install_pending() == 0                        # still playing
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: None)
    assert d.install_pending() == 0 and list(rommlib.pending_installs()) == ["7"]      # ES can't say: not now
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "azahar_running", lambda: True)
    assert d.install_pending() == 0 and not os.path.exists(rommlib.azahar_home())      # Azahar is open
    monkeypatch.setattr(rommlib, "azahar_running", lambda: False)
    assert d.install_pending() == 1 and rommlib.pending_installs() == {}
    assert os.path.samefile(link, os.path.join(_content(), CONTENT + ".app"))
    rec = d.library.snapshot()["7"]
    assert rec["paths"] == [link] and link in rec["files"] and cia not in rec["files"]
    assert j.message == "Ready to play" and not j.not_playable
    first, entry, drop = _queued()                         # the link is the game; the .cia ES knew of is gone
    assert entry["paths"] == [link] and drop == {"system": "3ds", "remove": [cia], "keep_media": True}
    d.library.uninstall({"id": 7, "fs_name": NAME}, "3ds")
    assert os.listdir(sysdir) == [] and os.listdir(rommlib.azahar_titles()) == []


def test_the_app_killed_while_azahar_installs_finishes_it_when_it_is_open_again(box, monkeypatch):
    real = rommlib._az_run

    def run(exe, path):
        real(exe, path)
        raise _Killed()
    monkeypatch.setattr(rommlib, "_az_run", run)
    with pytest.raises(_Killed):
        _download(build_cia())
    monkeypatch.setattr(rommlib, "_az_run", real)
    sysdir = os.path.join(rommlib.ROMS_ROOT, "3ds")
    again = rommlib.Downloader.__new__(rommlib.Downloader)          # the app, started again
    again.cfg, again.es, again.unopenable = dict(rommlib.DEFAULT_CONFIG), {"3ds": set(N3DS)}, {}
    again.library, again.persist, again.qlock, again.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    again.jobs, again._closed = [], False
    assert os.path.join(sysdir, NAME) in again.library.snapshot()["7"]["files"]     # the download is on record
    assert again.install_pending() == 1 and rommlib.pending_installs() == {}
    link = os.path.join(sysdir, "Lorem Ipsum (World).app")
    assert os.path.samefile(link, os.path.join(_content(), CONTENT + ".app"))
    assert link in again.library.snapshot()["7"]["files"] and len(rommlib.azahar_installed({"id": 7})) == 3


def test_a_link_name_thats_taken_is_left_and_said(box):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "3ds")
    os.makedirs(sysdir)
    open(os.path.join(sysdir, "Lorem Ipsum (World).app"), "wb").write(b"their game")
    d, j, sysdir = _download(build_cia())
    assert open(os.path.join(sysdir, "Lorem Ipsum (World).app"), "rb").read() == b"their game"
    assert not os.path.exists(rommlib.azahar_home())


def test_downloading_it_again_installs_over_the_apps_own_install(box):
    d, j, sysdir = _download(build_cia())
    d2, j2, sysdir = _download(build_cia(body=b"NCCH" * 300))
    link = os.path.join(sysdir, "Lorem Ipsum (World).app")
    assert open(link, "rb").read() == b"NCCH" * 300 and j2.message == "Ready to play"
    d2.library.uninstall({"id": 7, "fs_name": NAME}, "3ds")
    assert os.listdir(sysdir) == [] and os.listdir(rommlib.azahar_titles()) == []


def test_a_cia_in_its_games_folder_is_deleted_whole_with_the_link_that_starts_it(box):
    body = build_cia()
    rom = {"id": 7, "name": "Lorem Ipsum", "fs_name": "Lorem Ipsum", "fs_name_no_ext": "Lorem Ipsum",
           "full_path": "3ds/Lorem Ipsum", "has_multiple_files": True, "fs_size_bytes": 2 * len(body),
           "files": [{"id": 70 + i, "file_name": n, "full_path": "3ds/Lorem Ipsum/" + n, "file_size_bytes": len(body),
                      "category": None} for i, n in enumerate(("Lorem Ipsum.cia", "notes.nfo"))]}
    d = _download(body)[0]                                 # (a downloader as the others use)
    d.library.uninstall(_rom(body), "3ds")
    d.api = _Api(rom, body)
    j = rommlib.Job(rom, "3ds")
    d.jobs.append(j)
    d._post(j, d._process(j))
    folder = os.path.join(rommlib.ROMS_ROOT, "3ds", "Lorem Ipsum")
    link = os.path.join(folder, "Lorem Ipsum.app")
    assert os.path.samefile(link, os.path.join(_content(), CONTENT + ".app")) and j.message == "Ready to play"
    assert link in d.library.snapshot()["7"]["files"]      # the link is the game's file, as beside a loose .cia
    d.library.uninstall(rom, "3ds")
    assert os.listdir(os.path.join(rommlib.ROMS_ROOT, "3ds")) == [] and os.listdir(rommlib.azahar_titles()) == []


def test_a_game_romm_keeps_in_a_folder_is_handed_to_es_once(box):
    body = build_cia()
    rom = {"id": 7, "name": "Lorem Ipsum", "fs_name": "Lorem Ipsum", "fs_name_no_ext": "Lorem Ipsum",
           "full_path": "3ds/Lorem Ipsum", "has_multiple_files": True, "fs_size_bytes": 2 * len(body),
           "files": [{"id": 70 + i, "file_name": n, "full_path": "3ds/Lorem Ipsum/" + n, "file_size_bytes": len(body),
                      "category": None} for i, n in enumerate(("Lorem Ipsum.cia", "notes.nfo"))]}
    d = _download(body)[0]
    d.library.uninstall(_rom(body), "3ds")
    os.remove(rommlib.GAMELIST_QUEUE)
    d.api = _Api(rom, body)
    j = rommlib.Job(rom, "3ds")
    d.jobs.append(j)
    d._post(j, d._process(j))
    folder = os.path.join(rommlib.ROMS_ROOT, "3ds", "Lorem Ipsum")
    link = os.path.join(folder, "Lorem Ipsum.app")
    assert os.path.isfile(link) and j.message == "Ready to play"
    told = [e for e in _queued() if e.get("paths")]
    assert len(told) == 1 and told[0]["paths"] == [folder]     # (the link lands in the folder: the paths stay the same)


def _held(rid=7):
    """The bytes Azahar holds of what the app installed for this game."""
    return sum(os.path.getsize(p) for p in rommlib._azahar._az_load()[str(rid)]["files"])


def test_free_up_space_says_the_space_deleting_the_installed_game_really_frees(box):
    d, j, sysdir = _download(build_cia())
    link = os.path.join(sysdir, "Lorem Ipsum (World).app")
    held = _held()
    gone, freed = rommlib.delete_game("3ds", link, d.library, pins=rommlib.pin_files(rommlib.game_files(link)), extras=True)
    assert gone == [link] and os.listdir(rommlib.azahar_titles()) == []
    assert freed == held                                   # (its main file once, not again for the link to it)


def test_deleting_a_game_kept_in_a_folder_says_the_space_it_really_frees(box):
    body = build_cia()
    rom = {"id": 7, "name": "Lorem Ipsum", "fs_name": "Lorem Ipsum", "fs_name_no_ext": "Lorem Ipsum",
           "full_path": "3ds/Lorem Ipsum", "has_multiple_files": True, "fs_size_bytes": 2 * len(body),
           "files": [{"id": 70 + i, "file_name": n, "full_path": "3ds/Lorem Ipsum/" + n, "file_size_bytes": len(body),
                      "category": None} for i, n in enumerate(("Lorem Ipsum.cia", "notes.nfo"))]}
    d = _download(body)[0]
    d.library.uninstall(_rom(body), "3ds")
    d.api = _Api(rom, body)
    j = rommlib.Job(rom, "3ds")
    d.jobs.append(j)
    d._post(j, d._process(j))
    folder = os.path.join(rommlib.ROMS_ROOT, "3ds", "Lorem Ipsum")
    names = sorted(os.listdir(folder))
    assert "Lorem Ipsum.app" in names and len(names) > 1   # the link, and what else RomM keeps in the folder
    rest = sum(os.path.getsize(os.path.join(folder, n)) for n in names if n != "Lorem Ipsum.app")
    held = _held()
    assert d.library.uninstall(rom, "3ds")[1] == held + rest


def test_what_deleting_frees_leaves_out_a_file_with_another_name_elsewhere(tmp_path):
    folder = tmp_path / "Game"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.bin").write_bytes(b"a" * 10)
    (folder / "sub" / "b.bin").write_bytes(b"b" * 7)
    (tmp_path / "kept.bin").write_bytes(b"k" * 100)
    os.link(tmp_path / "kept.bin", folder / "sub" / "linked.bin")
    assert rommlib.freed_size(str(folder)) == 17 and rommlib.path_size(str(folder)) == 117
    assert rommlib.freed_size(str(folder / "sub" / "linked.bin")) == 0 and rommlib.freed_size(str(folder / "a.bin")) == 10
    assert rommlib.freed_size(str(tmp_path / "nothing")) == 0


def test_roms_on_another_drive_get_no_install(box, monkeypatch):
    monkeypatch.setattr(rommlib, "azahar_one_drive", lambda folder: False)
    d, j, sysdir = _download(build_cia())
    assert os.listdir(sysdir) == [NAME] and not os.path.exists(rommlib.azahar_home())
    assert "this drive can't hold the link" in j.warn


def test_a_drive_with_no_hard_links_keeps_nothing_of_the_install(box, monkeypatch):
    def no_link(src, dst):
        raise OSError(1, "Operation not permitted")
    monkeypatch.setattr(os, "link", no_link)
    d, j, sysdir = _download(build_cia())
    assert os.listdir(sysdir) == [NAME] and os.listdir(rommlib.azahar_titles()) == []
    assert "this drive can't hold the link" in j.warn


class _Romm:
    """RomM listing the one game on platform 1."""

    def __init__(self, rom):
        self.games = [dict(rom, fs_name_no_ext=rommlib.stem_of(rom["fs_name"]), platform_id=1)]

    def roms_all(self, keep=None, **kw):
        return [r for r in self.games if keep is None or keep(r)]

    rom_batch, roms_by_id = (lambda self, ids, files=True: None), rommlib.Api.roms_by_id     # (a RomM that can't: one each)

    def rom(self, rid):
        return dict(self.games[0])


@pytest.mark.parametrize("deep", [False, True])
def test_check_games_has_nothing_to_say_about_the_installed_game(box, deep):
    body = build_cia()
    d, j, sysdir = _download(body)
    findings, stats = rommlib.audit(_Romm(_rom(body)), {"3ds": [1]}, deep=deep)
    print(findings, stats)
    assert findings == []
