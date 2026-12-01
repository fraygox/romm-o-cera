"""A Switch game's update and DLC from RomM: which files, fetched beside the game (or alone for a
game already here) into their own folder outside roms/, deleted with the game, and Eden's
External Content folder added to its qt-config.ini without touching anything else."""
import os

import pytest

import rommlib
from test_pipeline import _setup, _wait


def _f(fid, cat, name, size=10):
    return {"id": fid, "file_name": name, "category": cat, "file_size_bytes": size,
            "full_path": "roms/switch/G/%s" % name}


def test_only_the_newest_update_and_every_dlc_for_switch():
    rom = {"id": 1, "files": [_f(1, "game", "G [v0].nsp"), _f(2, "update", "G [v65536].nsp"),
                              _f(3, "update", "G [v131072].nsp"), _f(4, "dlc", "G - B.nsp"),
                              _f(5, "dlc", "G - A.nsp"), _f(6, "manual", "G.pdf")]}
    got = rommlib.romm_extra_files(rom, "switch")
    assert [f["id"] for f in got] == [3, 5, 4]
    assert rommlib.romm_extra_files(rom, "ps3") == []
    assert rommlib.extras_about(got) == "Update and 2 DLC"
    # a bare "v1507328" counts too, and RomM's category in capitals
    rom["files"] += [_f(7, "UPDATE", "G Switch NSP Update v1507328.nsp"), _f(8, "update", "G (v2).nsp")]
    assert rommlib.romm_extra_files(rom, "switch")[0]["id"] == 7
    assert rommlib.extras_about(got[:1]) == "Update"
    assert rommlib.extras_about(got[1:]) == "2 DLC"
    # the game itself still leaves them out
    assert [f["id"] for f in rommlib.romm_game_files(rom)] == [1]


INI = ("[DisabledAddOns]\r\nsize=0\r\n\r\n[UI]\r\nfullscreen=true\r\nPaths\\gamedirs\\size=1\r\n"
       "Paths\\external_content_dirs\\size=0\r\nPaths\\gamedirs\\1\\path=SDMC\r\n\r\n[Core]\r\nx=1\r\n")


def _eden(tmp_path, monkeypatch, ini=INI):
    cfg = tmp_path / "system" / "configs" / "eden" / "qt-config.ini"
    cfg.parent.mkdir(parents=True)
    cfg.write_bytes(ini.encode())
    es = tmp_path / "es_systems.cfg"
    es.write_text('<systemList><system><name>switch</name><path>/userdata/roms/switch</path>'
                  '<extension>.nsp .nsz</extension><emulators><emulator name="eden"><cores><core>eden</core>'
                  '</cores></emulator></emulators></system></systemList>')
    monkeypatch.setenv("ROMM_BROWSER_ES_SYSTEMS", str(es))
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "eden_running", lambda: False)
    return cfg


def test_eden_is_found_and_its_folder_added_once_leaving_the_rest(isolated, tmp_path, monkeypatch):
    cfg = _eden(tmp_path, monkeypatch)
    assert rommlib.eden_config() == str(cfg)
    assert rommlib.eden_state() == "found"
    root = rommlib.extras_root()
    assert rommlib.eden_add_dir(str(cfg), root) is True
    after = cfg.read_bytes().decode()
    assert after == INI.replace("Paths\\external_content_dirs\\size=0\r\n",
                                "Paths\\external_content_dirs\\size=1\r\n"
                                "Paths\\external_content_dirs\\1\\path=%s\r\n" % root)
    assert (cfg.parent / "qt-config.ini.romm-o-cera.bak").read_bytes().decode() == INI
    assert rommlib.eden_dirs(str(cfg)) == [root]
    assert rommlib.eden_state() == "ready"
    assert rommlib.eden_add_dir(str(cfg), root) is False          # listed already: nothing written
    assert cfg.read_bytes().decode() == after


def test_eden_folder_joins_ones_the_user_added(isolated, tmp_path, monkeypatch):
    ini = INI.replace("Paths\\external_content_dirs\\size=0\r\n",
                      "Paths\\external_content_dirs\\size=1\r\nPaths\\external_content_dirs\\1\\path=/mine\r\n")
    cfg = _eden(tmp_path, monkeypatch, ini)
    rommlib.eden_add_dir(str(cfg), "/ours")
    assert sorted(rommlib.eden_dirs(str(cfg))) == ["/mine", "/ours"]
    assert "Paths\\external_content_dirs\\2\\path=/ours\r\n" in cfg.read_bytes().decode()
    assert "Paths\\external_content_dirs\\size=2\r\n" in cfg.read_bytes().decode()


def test_eden_left_alone_while_a_game_runs(isolated, tmp_path, monkeypatch):
    cfg = _eden(tmp_path, monkeypatch)
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/switch/x.nsp")
    with pytest.raises(rommlib.EdenBusy):
        rommlib.eden_add_dir(str(cfg), "/ours")
    assert cfg.read_bytes().decode() == INI


def test_eden_left_alone_while_eden_is_open(isolated, tmp_path, monkeypatch):
    cfg = _eden(tmp_path, monkeypatch)
    monkeypatch.setattr(rommlib, "eden_running", lambda: True)
    with pytest.raises(rommlib.EdenBusy):
        rommlib.eden_add_dir(str(cfg), "/ours")
    assert cfg.read_bytes().decode() == INI


def test_no_eden_without_the_emulator_in_es(isolated, tmp_path, monkeypatch):
    _eden(tmp_path, monkeypatch)
    es = tmp_path / "es_systems.cfg"
    es.write_text(es.read_text().replace('name="eden"', 'name="other"'))
    assert rommlib.eden_config() is None and rommlib.eden_state() is None


def _switch_game(api, plats):
    return api.roms(platform_ids=[plats["switch"]], limit=50)["items"][0]


def test_download_with_update_and_dlc_then_delete(isolated, fast_mock_url):
    api, d, plats = _setup(isolated, fast_mock_url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    rom = _switch_game(api, plats)
    j = d.enqueue(dict(rom, _extras=True), "switch")
    _wait([j], 60)
    assert j.state == "Done", j.message
    folder = os.path.join(rommlib.ROMS_ROOT, "switch", rom["fs_name"])
    assert os.listdir(folder) == [n for n in os.listdir(folder) if "[v0].nsp" in n] and len(os.listdir(folder)) == 1
    ex = rommlib.extras_dir(rom)
    assert ex.startswith(rommlib.extras_root())
    assert sorted(os.listdir(os.path.join(ex, "update"))) == [n for n in os.listdir(os.path.join(ex, "update"))
                                                               if "[v131072]" in n]
    assert len(os.listdir(os.path.join(ex, "dlc"))) == 2
    here = rommlib.extras_here(rom)
    assert len(here) == 3
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(api.rom(rom["id"]), "switch"))
    mine = os.path.join(ex, "dlc", "mine.txt")                  # the owner's: stays
    open(mine, "w").write("x")
    rommlib.Library().uninstall(rom, "switch")
    assert not os.path.exists(folder)
    assert rommlib.extras_here(rom) == [] and os.listdir(ex) == ["dlc"] and os.listdir(os.path.join(ex, "dlc")) == ["mine.txt"]


def test_only_the_update_and_dlc_for_a_game_already_here(isolated, fast_mock_url):
    api, d, plats = _setup(isolated, fast_mock_url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    rom = _switch_game(api, plats)
    j = d.enqueue(rom, "switch")
    _wait([j], 60)
    assert j.state == "Done" and rommlib.extras_here(rom) == []
    game = os.path.join(rommlib.ROMS_ROOT, "switch", rom["fs_name"])
    before = {n: os.stat(os.path.join(game, n)).st_mtime_ns for n in os.listdir(game)}
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert j.state == "Done", j.message
    assert j.message.startswith("Update and 2 DLC ready")
    assert {n: os.stat(os.path.join(game, n)).st_mtime_ns for n in os.listdir(game)} == before   # untouched
    assert len(rommlib.extras_here(rom)) == 3
    # asked again: what it wrote stays as it is (a rewritten .nsz isn't RomM's size any more)
    p = rommlib.extras_here(rom)[0]
    with open(p, "ab") as f:
        f.write(b"rewritten")
    rommlib.record_extras(rom, [p])
    sig = os.stat(p).st_mtime_ns
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert j.state == "Done" and os.stat(p).st_mtime_ns == sig
    assert rommlib.remove_extras(rom) > 0
    assert rommlib.extras_here(rom) == [] and not os.path.exists(rommlib.extras_dir(rom))
    assert os.listdir(game)                                      # the game stays


def test_a_file_already_where_an_update_goes_is_left_as_it_is(isolated, fast_mock_url):
    api, d, plats = _setup(isolated, fast_mock_url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    rom = _switch_game(api, plats)
    up = rommlib.romm_extra_files(api.rom(rom["id"]), "switch")[0]
    theirs = rommlib.extras_dest(rom, up)
    os.makedirs(os.path.dirname(theirs))
    with open(theirs, "wb") as f:
        f.write(b"x" * up["file_size_bytes"])           # RomM's size, but not the app's
    j = d.enqueue(dict(rom, _extras=True), "switch")
    _wait([j], 60)
    assert j.state == "Done" and "was there already and was left as it is" in j.message, j.message
    assert open(theirs, "rb").read() == b"x" * up["file_size_bytes"]
    assert theirs not in rommlib.extras_here(rom) and len(rommlib.extras_here(rom)) == 2
    rommlib.Library().uninstall(rom, "switch")
    assert os.path.exists(theirs) and rommlib.extras_here(rom) == []


def test_cancelling_leaves_no_part_and_what_landed_can_be_removed(isolated, mock_url):
    api, d, plats = _setup(isolated, mock_url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    rom = _switch_game(api, plats)
    ex = rommlib.extras_dir(rom)
    os.makedirs(os.path.join(ex, "dlc"))
    part = os.path.join(ex, "dlc", "x.nsp.part")
    open(part, "wb").write(b"half")
    d.hold = True                                       # it stays queued until cancelled
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    assert j.state == "Queued"
    d.cancel_job(j)
    assert j.state == "Cancelled" and not os.path.exists(part)
    d.hold = False
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert len(rommlib.extras_here(rom)) == 3
    rommlib.remove_extras(rom)
    assert not os.path.exists(ex)
