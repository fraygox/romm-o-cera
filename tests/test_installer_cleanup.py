"""A game never takes its space twice for good: once its emulator has installed it (a 3DS .cia through
Azahar, a PSN package through RPCS3) the installer the app downloaded goes, and its record names what
starts it. It still counts as on this box, deletes cleanly, and nothing fetches it again unasked; an
install that failed or waits keeps its installer; one the owner put there is never touched."""
import json
import os

import pytest

import rommlib
import test_3ds_install as n3ds
import test_ps3_install as ps3
from test_3ds_install import box  # noqa: F401 (a fixture)
from test_ps3_install import rpcs3  # noqa: F401 (a fixture)

LINK = "Lorem Ipsum (World).app"


def _queued():
    try:
        with open(rommlib.GAMELIST_QUEUE) as f:
            return [json.loads(ln) for ln in f]
    except OSError:
        return []


def _old(download, monkeypatch):
    """A download as the release before this rule left it: installed, the installer kept."""
    with monkeypatch.context() as m:
        m.setattr(rommlib.Downloader, "_drop_installers", lambda self, *a, **k: set())
        return download()


def _started_again(es):
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # the app, started again
    d.cfg, d.es, d.unopenable = dict(rommlib.DEFAULT_CONFIG), es, {}
    d.library, d.jobs, d._closed = rommlib.Library(), [], False
    return d


class _Romm:
    def __init__(self, rom):
        self.games = [dict(rom, fs_name_no_ext=rom.get("fs_name_no_ext") or rommlib.stem_of(rom["fs_name"]), platform_id=1)]

    def roms_all(self, keep=None, **kw):
        return [r for r in self.games if keep is None or keep(r)]

    rom_batch, roms_by_id = (lambda self, ids, files=True: None), rommlib.Api.roms_by_id     # (a RomM that can't: one each)

    def rom(self, rid):
        return dict(self.games[0])


# ---------------------------------------------------------------- 3DS

def test_an_installed_cia_goes_and_the_game_is_still_on_this_box(box):
    body = n3ds.build_cia()
    d, j, sysdir = n3ds._download(body)
    link, cia = os.path.join(sysdir, LINK), os.path.join(sysdir, n3ds.NAME)
    assert os.listdir(sysdir) == [LINK]
    assert open(link, "rb").read() == b"NCCH" * 200 and j.message == "Ready to play" and not j.not_playable
    rec = d.library.snapshot()["7"]
    assert rec["paths"] == [link] and list(rec["files"]) == [link] and rec["installers"] == [cia]
    rom = n3ds._rom(body)
    lib = rommlib.Library()
    assert lib.is_installed(rom, "3ds") and lib.recorded(7) and lib.downloaded(rom) and lib.here_test("3ds")(rom)
    assert rommlib.onbox_live(lib.snapshot()) == {"7": "3ds"}
    assert rommlib.play_target(lib, rom, "3ds", es={"3ds": n3ds.N3DS}) == (link, None)
    # ES hears of the game that starts, and never of an installer
    (entry,) = _queued()
    assert entry["paths"] == [link] and "hide" not in entry and "remove" not in entry
    # deleting it frees what was installed
    gone, freed = lib.uninstall(rom, "3ds")
    assert gone == [link] and os.listdir(sysdir) == [] and os.listdir(rommlib.azahar_titles()) == []


def test_check_games_and_compare_take_the_installed_game_as_it_is(box):
    body = n3ds.build_cia()
    d, j, sysdir = n3ds._download(body)
    rom = dict(n3ds._rom(body), fs_name_no_ext="Lorem Ipsum (World)", fs_extension="cia")
    for deep in (False, True):
        assert rommlib.audit(_Romm(rom), {"3ds": [1]}, deep=deep)[0] == []
    got = rommlib.compare_games([rom], d.library.snapshot(), rommlib.local_games("3ds"), "3ds")
    assert [(it["status"], it["rom_ids"]) for it in got["items"]] == [("matches", [7])]
    assert rommlib.find_leftovers() == []


def test_a_failed_or_waiting_install_keeps_its_cia_until_it_is_in(box, monkeypatch):
    d, j, sysdir = n3ds._download(n3ds.build_cia(body=b"BROKEN"))
    assert os.listdir(sysdir) == [n3ds.NAME] and "installers" not in d.library.snapshot()["7"]
    d.library.uninstall({"id": 7, "fs_name": n3ds.NAME}, "3ds")
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/snes/Dolor.sfc")
    d, j, sysdir = n3ds._download(n3ds.build_cia())
    cia = os.path.join(sysdir, n3ds.NAME)
    assert os.listdir(sysdir) == [n3ds.NAME] and list(rommlib.pending_installs()) == ["7"]
    assert d.install_pending() == 0 and os.listdir(sysdir) == [n3ds.NAME]         # still playing: it stays
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    assert d.install_pending() == 1 and os.listdir(sysdir) == [LINK]
    assert d.library.snapshot()["7"]["paths"] == [os.path.join(sysdir, LINK)]
    assert j.message == "Ready to play"
    # ES had been told of the .cia while it waited: it's told to drop it
    assert _queued()[-1] == {"system": "3ds", "remove": [cia], "keep_media": True}


def test_a_cia_installed_before_this_rule_goes_at_the_next_start(box, monkeypatch):
    d, j, sysdir = _old(lambda: n3ds._download(n3ds.build_cia()), monkeypatch)
    link, cia = os.path.join(sysdir, LINK), os.path.join(sysdir, n3ds.NAME)
    assert sorted(os.listdir(sysdir)) == [LINK, n3ds.NAME] and rommlib.pending_installs() == {}
    again = _started_again({"3ds": set(n3ds.N3DS)})
    again.install_pending()
    assert os.listdir(sysdir) == [LINK]
    rec = again.library.snapshot()["7"]
    assert rec["paths"] == [link] and list(rec["files"]) == [link] and rec["installers"] == [cia]
    assert _queued()[-1] == {"system": "3ds", "remove": [cia], "keep_media": True}
    assert again.library.is_installed({"id": 7, "fs_name": n3ds.NAME}, "3ds")
    n = len(_queued())
    again.install_pending()                                # (once: nothing more to do, nothing said twice)
    assert len(_queued()) == n


def test_a_cia_the_owner_put_in_its_place_is_never_deleted(box, monkeypatch):
    d, j, sysdir = _old(lambda: n3ds._download(n3ds.build_cia()), monkeypatch)
    cia = os.path.join(sysdir, n3ds.NAME)
    body = open(cia, "rb").read()
    open(cia + ".new", "wb").write(body)                   # their own copy, put under the same name
    os.rename(cia + ".new", cia)
    again = _started_again({"3ds": set(n3ds.N3DS)})
    again.install_pending()
    assert sorted(os.listdir(sysdir)) == [LINK, n3ds.NAME]
    assert cia in again.library.snapshot()["7"]["paths"]


def test_download_again_fetches_and_installs_it_anew_and_ends_with_one_copy(box):
    n3ds._download(n3ds.build_cia())
    d, j, sysdir = n3ds._download(n3ds.build_cia(body=b"NCCH" * 300))
    link = os.path.join(sysdir, LINK)
    assert os.listdir(sysdir) == [LINK] and open(link, "rb").read() == b"NCCH" * 300
    assert j.message == "Ready to play" and d.library.snapshot()["7"]["paths"] == [link]
    d.library.uninstall({"id": 7, "fs_name": n3ds.NAME}, "3ds")
    assert os.listdir(sysdir) == [] and os.listdir(rommlib.azahar_titles()) == []


def test_a_cia_in_its_games_folder_goes_too_and_isnt_called_missing(box):
    body = n3ds.build_cia()
    rom = {"id": 7, "name": "Lorem Ipsum", "fs_name": "Lorem Ipsum", "fs_name_no_ext": "Lorem Ipsum",
           "full_path": "3ds/Lorem Ipsum", "has_multiple_files": True, "fs_size_bytes": 2 * len(body),
           "files": [{"id": 70 + i, "file_name": n, "full_path": "3ds/Lorem Ipsum/" + n, "file_size_bytes": len(body),
                      "category": None} for i, n in enumerate(("Lorem Ipsum.cia", "notes.nfo"))]}
    d = n3ds._download(body)[0]                            # (a downloader as the others use)
    d.library.uninstall(n3ds._rom(body), "3ds")
    d.api = n3ds._Api(rom, body)
    j = rommlib.Job(rom, "3ds")
    d.jobs.append(j)
    d._post(j, d._process(j))
    folder = os.path.join(rommlib.ROMS_ROOT, "3ds", "Lorem Ipsum")
    assert sorted(os.listdir(folder)) == ["Lorem Ipsum.app", "notes.nfo"] and j.message == "Ready to play", j.message
    rec = d.library.snapshot()["7"]
    assert rec["paths"] == [folder] and os.path.join(folder, "Lorem Ipsum.app") in rec["files"]
    assert rec["installers"] == [os.path.join(folder, "Lorem Ipsum.cia")]
    assert d.library.is_installed(rom, "3ds")
    assert [f["problem"] for f in rommlib.audit(_Romm(rom), {"3ds": [1]})[0]] == []
    d.library.uninstall(rom, "3ds")
    assert os.listdir(os.path.join(rommlib.ROMS_ROOT, "3ds")) == [] and os.listdir(rommlib.azahar_titles()) == []


# ---------------------------------------------------------------- PS3

def test_an_installed_psn_package_goes_and_the_game_is_still_on_this_box(rpcs3):
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME})
    launcher, package = os.path.join(sysdir, "Lorem.psn"), os.path.join(sysdir, "Lorem.pkg")
    assert os.listdir(sysdir) == ["Lorem.psn"] and j.message == "Ready to play" and not j.not_playable
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [launcher] and list(rec["files"]) == [launcher] and rec["installers"] == [package]
    lib = rommlib.Library()
    assert lib.is_installed(rom, "ps3") and lib.recorded(5) and lib.downloaded(rom) and lib.here_test("ps3")(rom)
    assert rommlib.onbox_live(lib.snapshot()) == {"5": "ps3"}
    assert rommlib.play_target(lib, rom, "ps3", es={"ps3": ps3.PS3}) == (launcher, None)
    assert all("remove" not in e for e in _queued())       # (ES never listed the package)
    # deleting it frees what RPCS3 holds of it
    held = sum(os.path.getsize(os.path.join(dp, n)) for dp, _, ns in os.walk(ps3._game()) for n in ns)
    gone, freed = lib.uninstall(rom, "ps3")
    assert freed == held + len(ps3.TITLE) + 1 and os.listdir(sysdir) == [] and not os.path.exists(ps3._game())
    assert ps3._store() == {}


def test_deleting_a_3ds_game_says_what_it_frees_once(box):
    body = n3ds.build_cia()
    d, j, sysdir = n3ds._download(body)
    rom, lib = n3ds._rom(body), rommlib.Library()
    link = os.path.join(sysdir, LINK)
    assert os.stat(link).st_nlink == 2                    # the file that starts it is Azahar's own, under a second name
    held = sum(os.path.getsize(p) for p in rommlib._azahar._az_load()[str(rom["id"])]["files"])   # the title, its ticket
    assert os.path.getsize(link) < held
    assert lib.uninstall(rom, "3ds")[1] == held           # not that file counted under both names


def test_nothing_is_deleted_while_a_game_is_being_played(box, monkeypatch):
    body = n3ds.build_cia()
    d, j, sysdir = n3ds._download(body)
    rom, lib = n3ds._rom(body), rommlib.Library()
    monkeypatch.setattr(rommlib._es, "es_running_game", lambda *a, **k: "/userdata/roms/nes/Lorem.nes")
    with pytest.raises(rommlib.GameBusy, match="A game is running"):
        lib.uninstall(rom, "3ds")
    assert os.path.exists(os.path.join(sysdir, LINK)) and lib.is_installed(rom, "3ds")
    monkeypatch.setattr(rommlib._es, "es_running_game", lambda *a, **k: None)      # ES can't be asked: not refused
    assert lib.uninstall(rom, "3ds")[0]


def test_a_psn_games_size_is_what_rpcs3_holds_of_it(rpcs3):
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME})
    launcher = os.path.join(sysdir, "Lorem.psn")
    held = sum(os.path.getsize(os.path.join(dp, n)) for dp, _, ns in os.walk(ps3._game()) for n in ns)
    lib = rommlib.Library()
    copy = rommlib.box_copy(lib, rom, "ps3")               # (the game's page; the delete prompt adds the same)
    assert copy["paths"] == [launcher] and copy["size"] == held + os.path.getsize(launcher)
    assert lib.install_bytes(rom, "ps3") == held and lib.install_bytes(rom, "3ds") == 0
    ps3._put(rommlib.rpcs3_games(), ps3.TITLE + "/USRDIR/save/progress.dat", b"made while playing")
    assert lib.install_bytes(rom, "ps3") == held           # (only what the app put there)
    assert lib.uninstall(rom, "ps3")[1] == copy["size"]    # and deleting it frees that
    assert lib.install_bytes(rom, "ps3") == 0


def test_the_lists_of_whats_on_the_box_size_a_psn_game_by_what_rpcs3_holds(rpcs3, monkeypatch):
    from rbui.screens.box_data import installed_games
    from rbui.screens.space import freeable_games
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME})
    launcher = os.path.join(sysdir, "Lorem.psn")
    held = sum(os.path.getsize(os.path.join(dp, n)) for dp, _, ns in os.walk(ps3._game()) for n in ns)
    whole = held + os.path.getsize(launcher)
    lib = rommlib.Library()
    assert [g["size"] for g in installed_games(lib)] == [whole]           # On this box
    monkeypatch.setattr(rommlib, "es_game_list", lambda systems=None: [
        {"system": "ps3", "path": launcher, "name": "Lorem", "playcount": 0, "lastplayed": ""}])
    assert [g["size"] for g in freeable_games(lib)] == [whole]            # Free up space
    assert lib.uninstall(rom, "ps3")[1] == whole                          # and that is what deleting it frees


def test_a_psn_game_in_a_folder_leaves_no_folder_behind(rpcs3):
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME, "Lorem.rap": b"r" * 16},
                                      [("update/up1.pkg", ps3.UP1, "update")], extras=True)
    assert os.listdir(sysdir) == ["Lorem.psn"] and j.message == "Ready to play", j.message
    assert os.listdir(rommlib.ps3_root()) == []            # its update's package went too, as before
    assert os.listdir(rommlib.rpcs3_exdata()) == ["Lorem.rap"]
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [os.path.join(sysdir, "Lorem.psn")]
    files = rommlib.romm_extra_files(rom, "ps3")
    assert rommlib.extras_on_box(rom, files, "ps3")        # the update still shows as installed
    for deep in (False, True):
        assert rommlib.audit(_Romm(rom), {"ps3": [1]}, deep=deep)[0] == []
    got = rommlib.compare_games([rom], d.library.snapshot(), rommlib.local_games("ps3"), "ps3")
    assert [(it["status"], it["rom_ids"]) for it in got["items"]] == [("matches", [5])]
    assert rommlib.find_leftovers() == []
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == [] and not os.path.exists(ps3._game()) and os.listdir(rommlib.rpcs3_exdata()) == []


def test_a_package_rpcs3_turned_away_stays_beside_the_ones_that_went(rpcs3):
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME, "extra.pkg": b"junk"})
    folder = os.path.join(sysdir, "Lorem")
    assert sorted(os.listdir(sysdir)) == ["Lorem", "Lorem.psn"] and os.listdir(folder) == ["extra.pkg"]
    assert "extra.pkg wasn't installed" in j.message
    rec = d.library.snapshot()["5"]
    assert rec["paths"] == [os.path.join(sysdir, "Lorem.psn"), folder]
    assert rec["installers"] == [os.path.join(folder, "Lorem.pkg")]
    # Check games doesn't call the package that was installed missing
    findings = rommlib.audit(_Romm(rom), {"ps3": [1]})[0]
    assert [f["problem"] for f in findings if "Missing" in f["problem"]] == []
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == [] and not os.path.exists(ps3._game())


def test_a_waiting_psn_install_keeps_its_package_until_it_is_in(rpcs3, monkeypatch):
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: ps3.PLAYING)
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME})
    assert os.listdir(sysdir) == ["Lorem.pkg"] and list(rommlib.pending_installs()) == ["5"]
    assert d.install_pending() == 0 and os.listdir(sysdir) == ["Lorem.pkg"]
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    assert d.install_pending() == 1 and os.listdir(sysdir) == ["Lorem.psn"]
    assert d.library.snapshot()["5"]["paths"] == [os.path.join(sysdir, "Lorem.psn")]
    assert j.message == "Ready to play"


def test_a_package_rpcs3_wont_install_is_kept(rpcs3):
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": b"junk"})
    assert os.listdir(sysdir) == ["Lorem.pkg"] and "installers" not in d.library.snapshot()["5"]


def test_a_psn_package_installed_before_this_rule_goes_at_the_next_start(rpcs3, monkeypatch):
    d, j, sysdir, rom = _old(lambda: ps3._download({"Lorem.pkg": ps3.GAME}), monkeypatch)
    assert sorted(os.listdir(sysdir)) == ["Lorem.pkg", "Lorem.psn"]
    runs = ps3._read(rpcs3)
    again = _started_again({"ps3": set(ps3.PS3)})
    again.install_pending()
    launcher = os.path.join(sysdir, "Lorem.psn")
    assert os.listdir(sysdir) == ["Lorem.psn"] and ps3._read(rpcs3) == runs      # (nothing was installed again)
    rec = again.library.snapshot()["5"]
    assert rec["paths"] == [launcher] and rec["installers"] == [os.path.join(sysdir, "Lorem.pkg")]
    again.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == [] and not os.path.exists(ps3._game())


def test_with_the_owners_own_psn_file_the_package_stays_the_games_file(rpcs3):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "ps3")
    theirs = ps3._put(sysdir, "Lorem.psn", (ps3.TITLE + "\n").encode())
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME})
    assert sorted(os.listdir(sysdir)) == ["Lorem.pkg", "Lorem.psn"]       # (nothing else here is the app's to delete later)
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == ["Lorem.psn"] and os.path.isfile(theirs)


def test_download_again_installs_a_psn_game_anew_and_ends_with_one_copy(rpcs3):
    ps3._download({"Lorem.pkg": ps3.GAME})
    d, j, sysdir, rom = ps3._download({"Lorem.pkg": ps3.GAME})
    launcher = os.path.join(sysdir, "Lorem.psn")
    assert j.message == "Ready to play" and os.listdir(sysdir) == ["Lorem.psn"]
    assert ps3._read(ps3._game("USRDIR", "EBOOT.BIN")) == b"SCE\0game 1.00"
    assert d.library.snapshot()["5"]["paths"] == [launcher]
    d.library.uninstall(rom, "ps3")
    assert os.listdir(sysdir) == [] and not os.path.exists(ps3._game())


@pytest.mark.parametrize("system", ["3ds", "ps3"])
def test_nothing_takes_an_installed_game_for_one_to_fetch(box, rpcs3, system):
    if system == "3ds":
        body = n3ds.build_cia()
        n3ds._download(body)
        rom = n3ds._rom(body)
    else:
        rom = ps3._download({"Lorem.pkg": ps3.GAME})[3]
    # what lists, kept collections, bulk downloads, Backlog and RomM's "Install on device" ask before they queue
    lib = rommlib.Library()
    assert lib.is_installed(rom, system) and lib.here_test(system)(rom) and lib.recorded(rom["id"])
    assert not os.path.exists(os.path.join(rommlib.ROMS_ROOT, system, rom["fs_name"]))
