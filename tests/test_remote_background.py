"""Games sent from RomM while the app is closed: rb_watch.py's looks, the rounds the background
downloader (rb_dl.py) runs beside its queue, and the Batocera service that starts the watcher."""
import os
import shutil
import subprocess
import time

import pytest

import rommlib
from test_remote_install import app, romm, mock, pair, small_rom  # noqa: F401  (fixtures and helpers)

J = rommlib.Job


@pytest.fixture
def closed(app, rb, romm, monkeypatch):     # noqa: F811
    """The box paired, Receive games with the app closed on, and the app closed: its config."""
    import rb_dl
    pair(app, rb, romm)
    app.cfg["remote_background"] = True
    app.apply_config()
    app.remote_at = 0
    app.remote_tick()                              # RomM knows the box takes installs
    rom = small_rom(app)
    app.downloader.hold = True
    nap = time.sleep
    monkeypatch.setattr(rb_dl.time, "sleep", lambda s: nap(min(s, 0.02)))
    monkeypatch.setattr(rommlib, "es_running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_notify", lambda text: True)
    monkeypatch.setattr(rommlib, "es_messagebox", lambda text: True)
    cfg = rommlib.load_config()
    assert rommlib.remote_background(cfg)
    return cfg, rom


def _watch(monkeypatch, rounds=1):
    import rb_watch
    ran = []
    monkeypatch.setattr(rb_watch, "work", lambda: ran.append(1))
    rb_watch.main(sleep=lambda s: None, rounds=rounds)
    return len(ran)


def test_the_watcher_starts_the_worker_only_when_romm_has_a_game_for_the_box(closed, romm, monkeypatch):
    cfg, rom = closed
    assert _watch(monkeypatch, 2) == 0                       # nothing sent: RomM asked, no worker
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    assert _watch(monkeypatch) == 1
    assert not os.path.exists(rommlib.watch_pid_path())      # its pid file leaves with it


def test_the_watcher_waits_while_the_app_is_open_or_a_worker_downloads(closed, romm, monkeypatch):
    cfg, rom = closed
    mock(romm, "install", rom_id=rom["id"])
    with rommlib.try_lock(rommlib.app_lock_path()) as fd:
        assert fd is not None and _watch(monkeypatch, 3) == 0
    with rommlib.try_lock(rommlib.DL_LOCK) as fd:
        assert fd is not None and _watch(monkeypatch, 3) == 0
    assert _watch(monkeypatch) == 1


def test_the_watcher_ends_when_the_setting_is_off_or_the_box_is_unpaired(closed, romm, monkeypatch):
    cfg, rom = closed
    mock(romm, "install", rom_id=rom["id"])
    rommlib.save_config(dict(cfg, remote_background=False), force=True)
    assert _watch(monkeypatch, 5) == 0
    rommlib.save_config(dict(cfg, device_id=""), force=True)
    assert _watch(monkeypatch, 5) == 0
    rommlib.save_config(dict(cfg, remote_install=False), force=True)
    assert _watch(monkeypatch, 5) == 0


def test_a_second_watcher_leaves_at_once(closed, monkeypatch):
    with rommlib.try_lock(rommlib.watch_lock_path()) as fd:
        assert fd is not None and _watch(monkeypatch, 5) == 0


def test_a_pairing_romm_turns_away_is_not_asked_every_round(closed, romm, monkeypatch):
    import rb_watch
    cfg, rom = closed
    asked = []

    def refused(cfg, unsettled, tell=False):
        asked.append(1)
        e = rommlib.RommError("gone")
        e.status = 401
        raise e
    monkeypatch.setattr(rb_watch, "look", refused)
    assert _watch(monkeypatch, 4) == 0 and len(asked) == 1


def test_the_background_downloader_takes_the_game_and_tells_romm(closed, romm):
    """With nothing in the queue: the worker claims the game RomM holds, downloads it as any
    download, and RomM hears it is done, all in the one run."""
    import rb_dl
    cfg, rom = closed
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    notes = rb_dl.download(cfg)
    assert notes is not None and len(notes.ready) == 1
    assert rommlib.Library().is_installed(rom, "gba")
    assert [(e["rom_id"], e["status"]) for e in mock(romm, "state")[1]["ended"]] == [(rom["id"], "done")]
    assert rommlib.remote_load() == {}
    assert not rommlib.remote_waiting(rommlib.Api.from_config(cfg), cfg["device_id"], True)


def test_a_disc_sent_while_closed_comes_as_its_whole_set(closed, romm):
    import rb_dl
    cfg, _ = closed
    api = rommlib.Api.from_config(cfg)
    found = api.roms(search="Lorem Odyssey", limit=50)["items"]
    usa = {r["fs_name_no_ext"]: r for r in found if "(USA)" in r["fs_name_no_ext"]}
    sent = usa["Lorem Odyssey (USA) (Disc 2)"]
    mock(romm, "install", rom_id=sent["id"])
    rb_dl.download(cfg)
    lib = rommlib.Library()
    system = lib.snapshot()[str(sent["id"])]["system"]
    assert all(lib.is_installed(usa["Lorem Odyssey (USA) (Disc %d)" % n], system) for n in (1, 2, 3))
    assert os.path.exists(rommlib.m3u_path(os.path.join(rommlib.ROMS_ROOT, system), "Lorem Odyssey (USA)"))
    assert [(e["rom_id"], e["status"]) for e in mock(romm, "state")[1]["ended"]] == [(sent["id"], "done")]


def test_with_pause_all_on_the_game_joins_the_queue_and_waits(closed, romm):
    import rb_dl
    cfg, rom = closed
    api = rommlib.Api.from_config(cfg)
    other = next(r for r in api.roms(platform_ids=[rom["platform_id"]], limit=50)["items"] if r["id"] != rom["id"])
    d = rommlib.Downloader(api, rommlib.Library(), cfg)
    d.hold = True
    d.enqueue(other, "gba")                                  # a queue the player paused, with a game in it
    assert rommlib.Downloader.saved_held()
    mock(romm, "install", rom_id=rom["id"])
    rb_dl.download(cfg)
    assert sorted(it["rom"]["id"] for it in rommlib.Downloader.saved_queue()) == sorted([other["id"], rom["id"]])
    assert rommlib.Downloader.saved_held()
    assert not rommlib.Library().is_installed(rom, "gba") and mock(romm, "state")[1]["ended"] == []
    assert list(rommlib.remote_load().values())[0]["rom"]["id"] == rom["id"]


def test_without_the_setting_the_background_downloader_asks_romm_nothing(closed, romm):
    import rb_dl
    cfg, rom = closed
    mock(romm, "install", rom_id=rom["id"])
    rb_dl.download(dict(cfg, remote_background=False))
    assert not rommlib.Library().is_installed(rom, "gba") and mock(romm, "state")[1]["ended"] == []


def test_the_app_coming_back_stops_the_round_before_it_queues(closed, romm):
    cfg, rom = closed
    mock(romm, "install", rom_id=rom["id"])
    open(rommlib.DL_STOP, "w").close()
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    d.hold = True
    rommlib.remote_hook(cfg)(d, True)
    assert d.jobs == [] and rommlib.remote_load() == {}


def test_the_service_is_written_enabled_and_taken_away(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(rommlib, "USERDATA", str(tmp_path))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/" + name)
    ran = []
    run = lambda cmd, **kw: ran.append(cmd[1:])           # noqa: E731
    assert rommlib.remote_service_set(True, "/userdata/roms/pygame/it's here", run=run) is None
    path = rommlib.remote_service_path()
    assert path == str(tmp_path / "system" / "services" / "romm_o_cera") and os.access(path, os.X_OK)
    text = open(path).read()
    assert "rb_watch.py" in text and "APP='/userdata/roms/pygame/it'\\''s here'" in text
    assert ran == [["enable", "romm_o_cera"], ["start"]]              # enabled for the next boot, and started now
    assert rommlib.remote_service_set(False, "/x", run=run) is None
    assert not os.path.exists(path) and ran[-2:] == [["stop"], ["disable", "romm_o_cera"]]


def test_the_service_takes_itself_away_once_the_app_is_removed(isolated, tmp_path, monkeypatch):
    """Deleting the app's folder is how it's uninstalled: at the next start the service disables and deletes
    itself, once the folder had already been gone a day (a late drive or a cut-off update brings it back
    sooner). Not while the system folder itself isn't there (roms on a drive that isn't mounted yet)."""
    monkeypatch.setattr(rommlib, "USERDATA", str(tmp_path))
    bin_dir, said = tmp_path / "bin", tmp_path / "said"
    bin_dir.mkdir()
    tool = bin_dir / "batocera-services"
    tool.write_text("#!/bin/sh\necho \"$@\" >> '%s'\n" % said)
    tool.chmod(0o755)
    app = tmp_path / "roms" / "pygame" / "rommbrowser"
    path = rommlib.remote_service_path()
    os.makedirs(os.path.dirname(path))
    env = dict(os.environ, PATH="%s:%s" % (bin_dir, os.environ["PATH"]))

    def start():
        with open(path, "w") as f:
            f.write(rommlib.remote_service_script(str(app)))
        os.chmod(path, 0o755)
        assert subprocess.run([path, "start"], env=env, timeout=20).returncode == 0
        return os.path.exists(path)

    assert start() and not said.exists()                   # no roms/pygame at all: the drive may not be there yet
    app.mkdir(parents=True)
    assert start() and not said.exists()                   # the folder is there (an update swapping it in): kept
    app.rmdir()
    gone = rommlib.watch_pid_path() + ".gone"
    assert start() and os.path.exists(gone) and not said.exists()      # gone at this start: noted, not yet believed
    app.mkdir()
    (app / "rb_watch.py").write_text("")
    assert start() and not os.path.exists(gone)             # back (a drive mounted late, an update finished)
    (app / "rb_watch.py").unlink()
    app.rmdir()
    assert start() and start() and not said.exists()        # gone again, for less than a day
    old = time.time() - 2 * 86400
    os.utime(gone, (old, old))
    assert not start() and not os.path.exists(gone) and said.read_text().split() == ["disable", "romm_o_cera"]


def test_a_system_without_services_is_said_so(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(rommlib, "USERDATA", str(tmp_path))
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert "no services" in rommlib.remote_service_set(True, str(tmp_path))    # (a folder that's there: the script really runs)
    assert os.path.exists(rommlib.remote_service_path())


def test_leaving_the_app_starts_the_watcher(closed, app, monkeypatch):   # noqa: F811
    spawned = []
    monkeypatch.setattr(app, "spawn_helper", spawned.append)
    monkeypatch.setattr(app, "headless", False)
    monkeypatch.setattr(app, "_finish_moves", lambda: None)
    app.on_exit()
    assert "rb_watch.py" in spawned
    app.cfg["remote_background"] = False
    spawned.clear()
    app.on_exit()
    assert "rb_watch.py" not in spawned


def test_the_service_follows_the_settings(isolated, tmp_path, monkeypatch):
    """At each connect: in place for a paired box with both settings on, gone otherwise, and left
    alone when it's right already (nothing run, nothing written)."""
    monkeypatch.setattr(rommlib, "USERDATA", str(tmp_path))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/" + name)
    ran = []
    run = lambda cmd, **kw: ran.append(cmd[1])           # noqa: E731
    on = dict(rommlib.DEFAULT_CONFIG, url="http://romm.example", token="t", device_id="d")
    assert rommlib.DEFAULT_CONFIG["remote_background"] is True and rommlib.remote_background(on)
    assert rommlib.remote_service_sync(dict(on, device_id=""), "/app", run) is None and ran == []     # not paired
    assert rommlib.remote_service_sync(on, "/app", run) is None and ran == ["enable", "start"]
    assert rommlib.remote_service_sync(on, "/app", run) is None and ran == ["enable", "start"]               # right already
    rommlib.remote_service_sync(on, "/moved/app", run)                                                  # the app moved
    assert "/moved/app" in open(rommlib.remote_service_path()).read() and ran == ["enable", "start"] * 2
    for off in (dict(on, remote_background=False), dict(on, remote_install=False), dict(on, device_id="")):
        rommlib.remote_service_sync(on, "/app", run)
        del ran[:]
        assert rommlib.remote_service_sync(off, "/app", run) is None and ran == ["stop", "disable"]
        assert not os.path.exists(rommlib.remote_service_path())


def test_a_game_sent_while_a_game_is_played_waits_until_it_ends(closed, romm, monkeypatch):
    """No download starts by itself mid-game: the watcher asks nothing and starts nothing, and a
    worker already at the queue leaves the new game at RomM. After the game it comes."""
    cfg, rom = closed
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    monkeypatch.setattr(rommlib, "es_running_game", lambda: "/userdata/roms/snes/Some Game.sfc")
    assert _watch(monkeypatch, 3) == 0
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    d.hold = True
    each = rommlib.remote_hook(cfg)
    each(d, True)
    assert not d.jobs and rommlib.remote_load() == {}        # not queued, not recorded: still RomM's
    monkeypatch.setattr(rommlib, "es_running_game", lambda: "")
    assert _watch(monkeypatch) == 1
    each(d, True)
    assert [j.rom["id"] for j in d.jobs] == [rom["id"]] and rommlib.remote_load()


def test_a_refused_pairing_is_asked_again_after_an_hour(closed, monkeypatch):
    import rb_watch
    asked, clock = [], [1000.0]

    def refused(cfg, unsettled, tell=False):
        asked.append(1)
        e = rommlib.RommError("proxy says 404")
        e.status = 404
        raise e
    monkeypatch.setattr(rb_watch, "look", refused)
    monkeypatch.setattr(rb_watch.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(rb_watch, "work", lambda: None)
    rb_watch.main(sleep=lambda s: clock.__setitem__(0, clock[0] + s), rounds=3)
    assert len(asked) == 1                                   # 90 seconds on: still waiting
    clock[0] += rb_watch.AFTER_REFUSAL
    rb_watch.main(sleep=lambda s: clock.__setitem__(0, clock[0] + s), rounds=1)
    assert len(asked) == 2


def test_a_game_no_worker_can_queue_starts_one_less_and_less_often(closed, romm, monkeypatch):
    """RomM keeps holding a request a worker can't settle: not a worker every 30 seconds for days."""
    import rb_watch
    cfg, rom = closed
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    slept = []
    monkeypatch.setattr(rb_watch, "work", lambda: None)
    rb_watch.main(sleep=slept.append, rounds=9)
    assert slept == [30, 60, 120, 240, 480, 960, 1920, 3600, 3600]


def test_keep_downloading_after_exit_off_means_nothing_comes_while_closed(closed, romm, monkeypatch):
    """With that setting off the queue left behind must not start because a game was sent."""
    cfg, rom = closed
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    off = dict(cfg, background_downloads=False)
    assert not rommlib.remote_background(off) and rommlib.remote_hook(off) is None
    rommlib.save_config(off)
    assert _watch(monkeypatch, 3) == 0


def test_a_worker_the_watcher_started_leaves_when_the_app_is_open(closed, romm, monkeypatch):
    import rb_dl
    cfg, rom = closed
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    ran = []
    monkeypatch.setattr(rb_dl, "download", lambda cfg: ran.append(1))
    monkeypatch.setattr(rb_dl, "after_downloads", lambda cfg, notes: None)
    monkeypatch.setenv("ROMM_DL_FROM_WATCH", "1")
    with rommlib.try_lock(rommlib.app_lock_path()) as fd:
        assert fd is not None
        rb_dl.main()
    assert ran == []
    rb_dl.main()
    assert ran == [1]


def test_a_full_disk_does_not_end_the_worker(closed, romm, monkeypatch):
    cfg, rom = closed
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201

    def full(records):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib, "remote_save", full)
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    d.hold = True
    rommlib.remote_hook(cfg)(d, True)                        # logged, not raised


def test_the_watcher_tells_romm_the_box_takes_installs(closed, romm, monkeypatch):
    """A box paired and never opened since: RomM offers it for installs only once it said so."""
    import rb_watch
    cfg, rom = closed
    said = []
    real = rommlib.Api.device_update
    monkeypatch.setattr(rommlib.Api, "device_update", lambda self, did, **kw: said.append(kw) or real(self, did, **kw))
    monkeypatch.setattr(rb_watch, "work", lambda: None)
    rb_watch.main(sleep=lambda s: None, rounds=3)
    assert len(said) == 1 and said[0]["capabilities"] == {"remote_install": True}      # once, not every round


def test_the_watcher_hears_of_a_game_at_once(closed, romm, monkeypatch):
    """Its wait between looks ends when RomM says a game was sent: seconds, not the next look."""
    import threading
    import rb_watch
    cfg, rom = closed
    started = []
    monkeypatch.setattr(rb_watch, "work", lambda: started.append(time.time()))
    rommlib.save_config(dict(cfg, remote_push=True))         # (the fixture has the listening off)
    mock(romm, "push", ping_ms=300)
    t = threading.Thread(target=rb_watch.main, kwargs={"rounds": 3}, daemon=True)
    nap = threading.Event().wait                             # (the fixture shortens time.sleep)
    t.start()
    nap(3)                                                   # its first look: nothing; now it waits 30 s
    assert started == []
    sent = time.time()
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    for _ in range(80):
        if started:
            break
        nap(0.1)
    assert started and started[0] - sent < 6
    monkeypatch.setattr(rommlib, "remote_background", lambda cfg: False)     # ends at its next look
    t.join(40)


def test_hear_from_romm_off_means_the_watcher_only_looks(closed, monkeypatch):
    import rb_watch
    cfg, rom = closed
    made = []
    monkeypatch.setattr(rommlib, "Push", lambda *a, **kw: made.append(1))
    rommlib.save_config(dict(cfg, remote_push=False))
    monkeypatch.setattr(rb_watch, "work", lambda: None)
    rb_watch.main(sleep=lambda s: None, rounds=2)
    assert made == []


def test_a_game_already_here_is_said_on_the_box_too(closed, romm, monkeypatch):
    """RomM is told "already installed", and so is the player: a line in the log and a popup in ES."""
    import rb_dl
    cfg, rom = closed
    notes = []
    monkeypatch.setattr(rommlib, "es_notify", lambda text: notes.append(text) or True)
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    rb_dl.download(cfg)                                      # it comes
    notes.clear()
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201         # sent again
    rb_dl.download(cfg)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done", "already_installed"]
    assert any("already on this box" in n for n in notes)
    assert "already on this box" in open(rommlib.LOG_PATH, encoding="utf-8").read()


# ------------------------------------------------------------------ collections kept on this box

@pytest.fixture
def kept(closed, romm):
    """A collection kept on this box, and a small game RomM then adds to it."""
    import requests
    import rb_watch
    cfg, rom = closed
    api = rommlib.Api.from_config(cfg)
    col = next(c for c in api.collections() if rom["id"] not in c["rom_ids"])
    rommlib.tracked_save({"collection_id:%d" % col["id"]:
                          rommlib.tracked_record("collection_id", col["id"], col["name"], col["rom_ids"], api.base)})
    rb_watch.KEPT["at"] = 0.0
    yield cfg, rom, col, lambda: requests.post(romm + "/mock/collection", json={"id": col["id"], "add": [rom["id"]]}, timeout=10)
    requests.post(romm + "/mock/collection", json={"restore": True}, timeout=10)
    rb_watch.KEPT["at"] = 0.0


def test_the_watcher_starts_the_worker_for_a_game_added_to_a_kept_collection(kept, monkeypatch):
    import rb_watch
    cfg, rom, col, add = kept
    assert _watch(monkeypatch) == 0                    # nothing was added
    add()
    assert _watch(monkeypatch) == 0                    # looked at every TRACK_EVERY, not every round
    rb_watch.KEPT["at"] = 0.0
    assert _watch(monkeypatch) == 1


def test_the_background_downloader_gets_what_was_added_to_a_kept_collection(kept):
    """The worker's round queues it as the app's would, downloads it, and never takes it for new again."""
    import rb_dl
    cfg, rom, col, add = kept
    add()
    api = rommlib.Api.from_config(cfg)
    assert rommlib.kept_waiting(api)
    notes = rb_dl.download(cfg)
    assert notes is not None and rommlib.Library().is_installed(rom, "gba")
    assert rom["id"] in rommlib.tracked_load()["collection_id:%d" % col["id"]]["seen"]
    assert not rommlib.kept_waiting(api)


def test_a_box_romm_no_longer_takes_as_its_device_queues_nothing_from_a_kept_collection(kept, monkeypatch):
    """The background's round asked the kept collections first and RomM for the box's installs after:
    a box RomM had turned away still queued what was added, before it learned so."""
    cfg, rom, col, add = kept
    add()
    api = rommlib.Api.from_config(cfg)
    d = rommlib.Downloader(api, rommlib.Library(), cfg)
    d.hold = True

    def refused(did):
        raise rommlib._http_error("RomM error HTTP 403", 403)
    real = api.installs_claim
    monkeypatch.setattr(api, "installs_claim", refused)
    each = rommlib.remote_hook(cfg)
    each(d, True)
    each(d, True)
    assert not d.jobs and rom["id"] not in rommlib.tracked_load()["collection_id:%d" % col["id"]]["seen"]
    monkeypatch.setattr(api, "installs_claim", real)
    each = rommlib.remote_hook(cfg)                  # (and a box RomM takes: as ever)
    each(d, True)
    assert [j.rom["id"] for j in d.jobs] == [rom["id"]]
    d.close()


def _round(cfg, **kw):
    api, lib = rommlib.Api.from_config(cfg), rommlib.Library()
    d = rommlib.Downloader(api, lib, cfg)
    d.hold = True
    plats = {p["id"]: rommlib.platform_system(p, {}) for p in api.platforms()}
    return api, d, lambda: rommlib.kept_round(api, d, lib, lambda r: plats.get(r["platform_id"]), lambda r: "gba", **kw)


def test_a_game_started_while_romm_was_asked_leaves_the_kept_collections_games_for_the_next_round(kept):
    """Nothing was playing when the round began; a game started while RomM answered. Nothing is queued in
    the middle of it, and the games stay new for the round after it ends."""
    cfg, rom, col, add = kept
    add()
    playing = [True]
    api, d, go = _round(cfg, hold=lambda: playing[0])
    assert go() == [] and not d.jobs and rommlib.kept_waiting(api)
    assert rom["id"] not in rommlib.tracked_load()["collection_id:%d" % col["id"]]["seen"]
    playing[0] = False
    assert go() == [(col["name"], 1)] and [j.rom["id"] for j in d.jobs] == [rom["id"]] and not rommlib.kept_waiting(api)
    d.close()


def test_the_background_notes_a_kept_collections_game_as_seen_only_once_its_queue_is_saved(kept, monkeypatch):
    cfg, rom, col, add = kept
    add()
    api, d, go = _round(cfg)
    real = d._save_queue

    def full():
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(d, "_save_queue", full)
    assert go() == [] and [j.rom["id"] for j in d.jobs] == [rom["id"]]
    assert rommlib.kept_waiting(api)                                 # a downloader that ended here: found again
    assert not [e for e in rommlib.Downloader.saved_queue() if e["rom"]["id"] == rom["id"]]
    monkeypatch.setattr(d, "_save_queue", real)
    assert go() == [] and not rommlib.kept_waiting(api)              # saved now: noted, and queued the once
    assert [e["rom"]["id"] for e in rommlib.Downloader.saved_queue()] == [rom["id"]] and len(d.jobs) == 1
    d.close()


def test_a_collection_the_app_stopped_keeping_meanwhile_is_not_brought_back_by_the_background(kept, monkeypatch):
    cfg, rom, col, add = kept
    add()
    api, d, go = _round(cfg)
    by_id = api.roms_by_id
    monkeypatch.setattr(api, "roms_by_id", lambda ids, **kw: rommlib.tracked_save({}) or by_id(ids, **kw))
    go()
    assert rommlib.tracked_load() == {}
    d.close()


def test_a_delete_cut_short_is_settled_with_the_app_closed(kept):
    """The app ended after the files went and before that was noted: put back in RomM meanwhile, the game
    isn't new to a look at the list alone, so the watcher starts the round that settles it."""
    cfg, rom, col, add = kept
    add()
    api, d, go = _round(cfg)

    def cut(records):
        rec = records["collection_id:%d" % col["id"]]
        rec["seen"], rec["leaving"] = sorted(set(rec["seen"]) | {rom["id"]}), [rom["id"]]
    rommlib.tracked_update(cut)
    assert rommlib.kept_waiting(api)
    assert go() == [(col["name"], 1)] and [j.rom["id"] for j in d.jobs] == [rom["id"]] and not rommlib.kept_waiting(api)
    d.close()


def test_a_kept_collection_s_game_already_here_is_not_downloaded_again(kept, monkeypatch):
    cfg, rom, col, add = kept
    add()
    api = rommlib.Api.from_config(cfg)
    lib = rommlib.Library()
    monkeypatch.setattr(lib, "is_installed", lambda r, s: True)
    d = rommlib.Downloader(api, lib, cfg)
    plats = {p["id"]: rommlib.platform_system(p, {}) for p in api.platforms()}
    assert rommlib.kept_round(api, d, lib, lambda r: plats.get(r["platform_id"]), lambda r: "gba") == []
    assert not d.jobs and not rommlib.kept_waiting(api)             # looked at once, then left alone
    d.close()
