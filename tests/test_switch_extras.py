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
    ex = os.path.dirname(rommlib.extras_folder(rom, "update"))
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
    assert rommlib.extras_here(rom) == [] and not os.path.exists(os.path.dirname(rommlib.extras_folder(rom, "update")))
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
    ex = os.path.dirname(rommlib.extras_folder(rom, "update"))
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


# ---- the Switch add-on for Batocera (foclabroc/New-batocera-switch): its names, its folders

def _addon(tmp_path, monkeypatch, launched=True):
    """The add-on as it installs: ES runs eden-emu and others, configs/eden is a link to
    configs/yuzu, and its launcher lists exactly its own two folders in Eden (once launched)."""
    up, dlc = (os.path.join(rommlib.ROMS_ROOT, "switch_update", c) for c in ("update", "dlc"))
    os.makedirs(up)
    os.makedirs(dlc)
    open(os.path.join(dlc, "_info.txt"), "w").write("x")
    ini = INI.replace("Paths\\external_content_dirs\\size=0\r\n",
                      "Paths\\external_content_dirs\\size=2\r\nPaths\\external_content_dirs\\1\\path=%s/\r\n"
                      "Paths\\external_content_dirs\\2\\path=%s/\r\n" % (dlc, up))
    cfg = _eden(tmp_path, monkeypatch, ini)
    if launched:
        cfg.parent.rename(cfg.parent.parent / "yuzu")
        cfg.parent.symlink_to("yuzu")
    else:
        cfg.unlink()
    es = tmp_path / "es_systems.cfg"
    es.write_text(es.read_text().replace('<emulator name="eden"><cores><core>eden</core></cores></emulator>', "".join(
        '<emulator name="%s"><cores><core>%s</core></cores></emulator>' % (n, n)
        for n in ("eden-emu", "eden-pgo", "eden-nightly", "citron-emu", "ryujinx-emu"))))
    return cfg, up, dlc


@pytest.mark.parametrize("name", ["eden-emu", "eden-pgo", "eden-nightly", "Eden"])
def test_eden_is_found_under_the_names_it_goes_by(isolated, tmp_path, monkeypatch, name):
    cfg = _eden(tmp_path, monkeypatch)
    es = tmp_path / "es_systems.cfg"
    es.write_text(es.read_text().replace('name="eden"', 'name="%s"' % name))
    assert rommlib.eden_config() == str(cfg) and rommlib.eden_state() == "found"
    assert rommlib.extras_home() == rommlib.extras_root()


@pytest.mark.parametrize("launched", [True, False])
def test_with_the_add_on_they_go_in_its_folders_and_eden_is_left_alone(isolated, fast_mock_url, tmp_path,
                                                                       monkeypatch, launched):
    cfg, up, dlc = _addon(tmp_path, monkeypatch, launched)
    before = cfg.read_bytes() if launched else None
    assert rommlib.eden_state() == "ready"                  # nothing to ask, nothing to change
    api, d, plats = _setup(isolated, fast_mock_url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    rom = _switch_game(api, plats)
    theirs = os.path.join(up, "theirs.nsp")                 # the owner's own update, loose as the add-on says
    open(theirs, "w").write("x")
    j = d.enqueue(dict(rom, _extras=True), "switch")
    _wait([j], 60)
    assert j.state == "Done", j.message
    here = rommlib.extras_here(rom)
    assert sorted(os.path.dirname(p) for p in here) == sorted(
        [os.path.join(dlc, rom["fs_name_no_ext"])] * 2 + [os.path.join(up, rom["fs_name_no_ext"])])
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(api.rom(rom["id"]), "switch"))
    assert not os.path.exists(rommlib.extras_root())
    assert rommlib.extras_files() == set(here)
    rommlib.Library().uninstall(rom, "switch")
    assert os.listdir(up) == ["theirs.nsp"] and os.listdir(dlc) == ["_info.txt"]
    os.remove(theirs)
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert rommlib.remove_extras(rom) > 0
    assert os.path.isdir(up) and os.listdir(up) == []       # the add-on's own folder stays, even empty
    assert (cfg.read_bytes() if launched else None) == before


def test_folders_named_like_the_add_ons_that_eden_doesnt_list_arent_used(isolated, tmp_path, monkeypatch):
    _eden(tmp_path, monkeypatch)
    for c in ("update", "dlc"):
        os.makedirs(os.path.join(rommlib.ROMS_ROOT, "switch_update", c))
    assert rommlib.extras_home() == rommlib.extras_root() and rommlib.eden_state() == "found"


def test_ones_fetched_before_the_add_on_came_are_still_removed(isolated, fast_mock_url, tmp_path, monkeypatch):
    api, d, plats = _setup(isolated, fast_mock_url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    rom = _switch_game(api, plats)
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    old = rommlib.extras_here(rom)
    assert len(old) == 3 and all(p.startswith(rommlib.extras_root()) for p in old)
    _addon(tmp_path, monkeypatch)
    assert not rommlib.extras_on_box(rom, rommlib.romm_extra_files(api.rom(rom["id"]), "switch"))   # not where Eden looks
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert len(rommlib.extras_here(rom)) == 6
    rommlib.remove_extras(rom)
    assert rommlib.extras_here(rom) == [] and os.listdir(rommlib.extras_root()) == []


def test_leftovers_never_offers_the_add_ons_folders(isolated, tmp_path, monkeypatch):
    _, up, dlc = _addon(tmp_path, monkeypatch)
    os.makedirs(os.path.join(up, "G"))
    part = os.path.join(up, "G", "G [v1].nsz.part")
    open(part, "w").write("half")
    os.utime(part, (1, 1))
    assert rommlib.find_leftovers(chd_busy=False) == []


def test_a_config_a_launcher_rewrote_is_read_and_added_to_as_eden_reads_it(isolated, tmp_path, monkeypatch):
    """Python's configparser writes "key = value" and keeps entries past the size it set."""
    key = "Paths\\external_content_dirs\\"
    ini = ("[UI]\n%s3\\path = /old\n%ssize = 2\n%s1\\path = /a/\n%s2\\path = /b\nx = 1\n\n[Core]\ny = 2\n"
           % (key, key, key, key))
    cfg = _eden(tmp_path, monkeypatch, ini)
    assert rommlib.eden_dirs(str(cfg)) == ["/a/", "/b"]                  # Eden reads no further than size
    assert rommlib.eden_add_dir(str(cfg), "/ours") is True
    assert rommlib.eden_dirs(str(cfg)) == ["/a/", "/b", "/ours"]
    after = cfg.read_text()
    assert after.count("size") == 1 and "/old" not in after and "[Core]\ny = 2\n" in after and "x = 1\n" in after


def _dl(isolated, url):
    api, d, plats = _setup(isolated, url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    return d, _switch_game(api, plats)


def test_a_dlc_romm_cant_give_is_a_warning_on_a_finished_game(isolated, fast_mock_url, monkeypatch):
    d, rom = _dl(isolated, fast_mock_url)
    real = d._fetch

    def fetch(j, url, dest, size, record=None):
        if os.sep + "dlc" + os.sep in dest:
            raise rommlib.RommError("Download failed: HTTP 404")
        return real(j, url, dest, size, record)
    monkeypatch.setattr(d, "_fetch", fetch)
    j = d.enqueue(dict(rom, _extras=True), "switch")
    _wait([j], 60)
    assert j.state == "Done" and "didn't download (Download failed: HTTP 404)" in j.message
    assert rommlib.Library().downloaded(rom)
    assert [os.path.basename(os.path.dirname(p)) for p in rommlib.extras_here(rom)] == ["update"]


def test_a_bulk_download_brings_the_game_after_a_cancelled_update_only(isolated, fast_mock_url):
    d, rom = _dl(isolated, fast_mock_url)
    d.hold = True
    d.cancel_job(d.enqueue(dict(rom, _extras="only"), "switch"))
    d.hold = False
    j, = d.enqueue_many([(rom, "switch", None)])
    _wait([j], 60)
    assert j.state == "Done" and rommlib.Library().downloaded(rom)


@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("bulk", [False, True])
def test_the_game_asked_for_while_only_its_update_is_coming_comes_too(isolated, fast_mock_url, monkeypatch, running, bulk):
    d, rom = _dl(isolated, fast_mock_url)
    real, jobs = d._fetch, []

    def ask():
        if not jobs:
            jobs.extend(d.enqueue_many([(rom, "switch", None)]) if bulk else [d.enqueue(rom, "switch")])

    def fetch(j, *a, **k):
        if running:
            ask()
        return real(j, *a, **k)
    monkeypatch.setattr(d, "_fetch", fetch)
    d.hold = True
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    if not running:
        ask()
    d.hold = False
    with d.cv:
        d.cv.notify_all()
    _wait([j], 60)
    assert jobs == [j] and j.state == "Done"
    assert rommlib.Library().downloaded(rom) and rommlib.extras_here(rom)


def test_one_rewritten_before_the_app_closed_is_still_the_apps(isolated, monkeypatch):
    import romm.extras as extras
    rom = {"id": 9, "name": "A", "fs_name": "A.nsz", "fs_name_no_ext": "A"}
    folder = os.path.join(rommlib.extras_root(), "A", "dlc")
    os.makedirs(folder)
    ps = [os.path.join(folder, "%d.nsz" % i) for i in (1, 2)]
    for p in ps:
        open(p, "wb").write(b"solid")
    rommlib.record_extras(rom, ps)
    d = rommlib.Downloader(None, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG), persist=False)
    j = rommlib.Job(rom, "switch")
    j.extras_wrote = ps

    def rewrite(p, **k):
        if p == ps[1]:
            open(rommlib.rewrite_temp(p), "wb").write(b"half")
            raise SystemExit                       # the box goes off during the second
        open(p + "x", "wb").write(b"block, bigger")
        os.replace(p + "x", p)
        return True
    monkeypatch.setattr(extras, "make_playable", rewrite)
    monkeypatch.setattr(extras._switch, "nsz_supported", lambda: True)
    with pytest.raises(SystemExit):
        d._finish_extras(j)
    assert rommlib.extras_here(rom) == ps
    rommlib.remove_extras(rom)
    assert not os.path.exists(folder)


@pytest.mark.parametrize("how", ["space", "theirs"])
def test_deleting_the_game_any_way_takes_its_update_and_dlc(isolated, how):
    rom = {"id": 9, "name": "A", "fs_name": "A.nsp", "fs_name_no_ext": "A"}
    game = os.path.join(rommlib.ROMS_ROOT, "switch", "A.nsp")
    dlc = os.path.join(rommlib.extras_root(), "A", "dlc", "x.nsp")
    for p in (game, dlc):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(b"x")
    lib = rommlib.Library()
    rommlib.record_extras(rom, [dlc])
    if how == "space":
        lib.mark(rom, "switch", [game], files=[game])
        rommlib.delete_game("switch", game, lib, extras=True)
    else:
        lib.delete_theirs(rom, "switch", [game])
    assert not os.path.exists(game) and not os.path.exists(dlc)


@pytest.mark.parametrize("how", ["dropped", "always", "pause", "hours", "restart"])
def test_a_folder_game_stopped_during_its_dlc_goes_on(isolated, fast_mock_url, monkeypatch, how):
    """The game's own file is in its folder already: that folder is this download's, not someone else's."""
    import romm.downloader as dl
    monkeypatch.setattr(dl, "RETRY_DELAYS", (0, 0, 0))
    d, rom = _dl(isolated, fast_mock_url)
    real, hit = d._fetch, []

    def fetch(j, url, dest, size, record=None):
        if os.sep + "dlc" + os.sep in dest and (not hit or how == "always"):
            hit.append(1)
            if how in ("pause", "restart"):
                d.pause_job(j) if how == "pause" else d.pause_all()
                raise dl.Cancelled()
            raise dl.OutsideHours() if how == "hours" else dl.NetError("Download interrupted (x).")
        return real(j, url, dest, size, record)
    monkeypatch.setattr(d, "_fetch", fetch)
    d.persist = how == "restart"
    j = d.enqueue(dict(rom, _extras=True), "switch")
    if how in ("pause", "restart"):
        _until(lambda: j.state == "Paused" or not j.active or (hit and j.state == "Queued"))
        if how == "restart":
            d.save_queue()
            d.close()
            d = rommlib.Downloader(d.api, rommlib.Library(), d.cfg)
            d.es = {"switch": {".nsp", ".nsz", ".xci"}}
            d.resume()
            j = next(x for x in d.jobs if x.rom["id"] == rom["id"])
        if j.state == "Paused":
            d.resume_job(j)
    _wait([j], 60)
    assert j.state == "Done", j.message
    assert ("didn't download" in j.message) == (how == "always")
    assert rommlib.Library().downloaded(rom)


def _until(ok, secs=20):
    import time
    end = time.time() + secs
    while not ok():
        assert time.time() < end
        time.sleep(0.02)


def test_a_folder_holding_another_game_file_too_is_still_refused(isolated):
    folder = os.path.join(rommlib.ROMS_ROOT, "switch", "G")
    os.makedirs(folder)
    mine, theirs = os.path.join(folder, "G.nsp"), os.path.join(folder, "mine.nsp")
    open(mine, "wb").write(b"x")
    d = rommlib.Downloader(None, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG), persist=False)
    j = rommlib.Job({"id": 9, "name": "G"}, "switch")
    j.made = [mine]
    d._never_over_theirs(j, folder)
    open(theirs, "wb").write(b"y")
    with pytest.raises(rommlib.RommError):
        d._never_over_theirs(j, folder)


def test_one_dlc_romm_cant_give_doesnt_stop_the_others(isolated, fast_mock_url, monkeypatch):
    d, rom = _dl(isolated, fast_mock_url)
    real, dead = d._fetch, ["update"]

    def fetch(j, url, dest, size, record=None):
        if any(os.sep + k + os.sep in dest for k in dead):
            raise rommlib.RommError("Download failed: HTTP 404")
        return real(j, url, dest, size, record)
    monkeypatch.setattr(d, "_fetch", fetch)
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert j.state == "Done" and "didn't download" in j.message
    assert {os.path.basename(os.path.dirname(p)) for p in rommlib.extras_here(rom)} == {"dlc"}
    rommlib.remove_extras(rom)
    dead.append("dlc")                                   # not one came: that's a failure
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _wait([j], 60)
    assert j.state == "Failed"


@pytest.mark.parametrize("act, end", [("cancel_job", "Cancelled"), ("pause_job", "Paused")])
def test_stopped_before_it_goes_on_to_the_game_it_stops(isolated, fast_mock_url, monkeypatch, act, end):
    d, rom = _dl(isolated, fast_mock_url)
    real = d._finish_extras

    def finish(j):
        out = real(j)
        d.enqueue(rom, "switch")
        getattr(d, act)(j)
        return out
    monkeypatch.setattr(d, "_finish_extras", finish)
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    _until(lambda: not j.active)
    assert j.state == end and not rommlib.Library().downloaded(rom)


def test_the_game_asked_for_meanwhile_is_saved(isolated, fast_mock_url):
    d, rom = _dl(isolated, fast_mock_url)
    d.persist = d.hold = True
    d.enqueue(dict(rom, _extras="only"), "switch")
    d.enqueue(rom, "switch")
    assert [e["rom"].get("_extras") for e in d.saved_queue()] == [True]


def test_wiiu_update_and_dlc_are_shown_not_fetched():
    rom = {"files": [{"id": 1, "file_name": "Lorem.wux", "category": "game"},
                     {"id": 2, "file_name": "title.tmd", "category": "update", "file_size_bytes": 10},
                     {"id": 3, "file_name": "00000001.app", "category": "DLC", "file_size_bytes": 5}]}
    assert rommlib.romm_extra_files(rom, "wiiu") == []
    assert [f["id"] for f in rommlib.romm_extras_shown(rom, "wiiu")] == [2, 3]
    assert rommlib.romm_extras_shown(rom, "switch") == []
