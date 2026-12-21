"""Games sent to the box from RomM's web page: pairing as a device with a code to scan, claiming
what RomM has for the box, queueing it, and telling RomM how it ended (romm/remote.py)."""
import json
import os
import time
import types

import pytest
import requests

import rommlib
from test_lost_extras import lose

J = rommlib.Job


def mock(url, what, **body):
    r = requests.post("%s/mock/device/%s" % (url, what), json=body, timeout=10)
    return r.status_code, r.json()


@pytest.fixture
def romm(fast_mock_url):
    mock(fast_mock_url, "reset")
    return fast_mock_url


# ---------------------------------------------------------------- the rules (pure)

class FakeJob:
    PAUSED, FAILED, DONE, CANCELLED = J.PAUSED, J.FAILED, J.DONE, J.CANCELLED

    def __init__(self, state, message="", uid=None):
        self.state, self.message, self.uid = state, message, uid
        self.active = state in (J.QUEUED, J.DOWNLOADING, J.VERIFYING, J.EXTRACTING)


def _req(rid, rom_id):
    return {"id": rid, "rom_id": rom_id, "file_ids": [rom_id * 10], "status": "taken"}


def test_what_becomes_of_the_installs_the_box_holds():
    rec = lambda rom_id, at=1000: {"rom": {"id": rom_id, "name": "G%d" % rom_id}, "system": "nes", "at": at}   # noqa: E731
    jobs = {2: FakeJob(J.DOWNLOADING), 3: FakeJob(J.PAUSED), 4: FakeJob(J.DONE), 5: FakeJob(J.FAILED, "No room"),
            6: FakeJob(J.CANCELLED), 8: FakeJob(J.DOWNLOADING, uid="u8"), 9: FakeJob(J.QUEUED), 11: FakeJob(J.DONE)}
    here = {4, 7}
    taken = [_req("r%d" % i, i) for i in (1, 2, 3, 4, 5, 6, 7, 11)]
    records = {"r%d" % i: rec(i) for i in (2, 3, 4, 5, 6, 7, 11)}
    records["r8"], records["r9"], records["r10"] = dict(rec(8, at=1000), job="u8"), rec(9, at=1000 - 30 * 3600), rec(10)
    new, reports, cancels, gone = rommlib.remote_plan(
        taken, records, jobs.get, lambda rom, system: rom["id"] in here, now=1100)
    assert [r["id"] for r in new] == ["r1"]                    # never seen: looked up first
    assert reports == [("r4", "done", None), ("r5", "failed", "No room"),      # (r2 downloading, r3 paused: they wait)
                       ("r6", "failed", "Cancelled on the box"), ("r7", "done", None),     # r7: its row was cleared
                       ("r11", "failed", "G11 isn't on the box")]         # downloaded, deleted since: not "cancelled"
    assert [(rid, j is jobs[8]) for rid, j in cancels] == [("r8", True)]       # cancelled in RomM while downloading
    assert sorted(gone) == ["r10", "r8", "r9"]                 # r9 ran out at RomM after a day: its download goes on


def test_an_install_seen_for_the_first_time():
    rom, req = {"id": 1, "platform_slug": "nes"}, _req("r1", 1)
    f = rommlib.remote_first
    assert f(req, rom, "nes", None, False) == ("queue",)
    assert f(req, rom, "nes", FakeJob(J.FAILED), False) == ("queue",)                 # an earlier try that failed
    assert f(req, rom, "nes", FakeJob(J.QUEUED), False) == ("adopt",)                  # picked on the box already
    assert f(req, rom, "nes", None, True) == ("report", "already_installed", None)
    assert f(req, None, None, None, False)[:2] == ("report", "failed")
    assert "no system that plays nes games" in f(req, rom, None, None, False)[2]
    assert "missing" in f(req, dict(rom, missing_from_fs=True), "nes", None, False)[2]
    # it names an update or DLC: one RomM has lost fails it whatever else is so; ones not on the box come
    assert f(req, rom, "nes", None, True, lost="G [v2].nsp") == \
        ("report", "failed", "RomM has no file for G [v2].nsp any more (missing from its library)")
    assert f(req, rom, "nes", FakeJob(J.QUEUED), False, lost="G [v2].nsp")[:2] == ("report", "failed")
    assert f(req, rom, "nes", None, True, more=True) == ("extras",)
    assert f(req, rom, "nes", None, False, more=True) == ("queue",)
    assert f(req, rom, "nes", None, True, lost="") == f(req, rom, "nes", None, False, lost="") == \
        ("report", "failed", "RomM no longer lists a file that was asked for with it")     # (an id RomM lists no more)


def test_the_store_survives_a_torn_or_foreign_file(isolated):
    assert rommlib.remote_load() == {}
    rommlib.remote_save({"r1": rommlib.remote_record({"id": 5, "name": "G", "files": [1]}, "nes", now=7)})
    assert rommlib.remote_load() == {"r1": {"rom": dict.fromkeys(rommlib.REMOTE_KEYS, None) | {"id": 5, "name": "G"},
                                            "system": "nes", "at": 7}}
    for text in ("", "[]", '{"r1": 3, "r2": {"rom": {"id": "x"}, "system": "nes"}}'):
        with open(rommlib.remote_store_path(), "w") as f:
            f.write(text)
        assert rommlib.remote_load() == {}


# ---------------------------------------------------------------- pairing with a code to scan

def test_pairing_as_a_device(romm):
    flow = rommlib.device_pair_start(romm, "box-1", "Batocera")
    assert flow["link"] == "%s/pair/device?user_code=%s" % (romm, flow["user_code"]) and flow["interval"] >= 2
    assert rommlib.device_pair_poll(romm, flow["device_code"]) is None             # not approved yet
    mock(romm, "approve", user_code=flow["user_code"])
    res = rommlib.device_pair_poll(romm, flow["device_code"])
    assert rommlib.valid_token(res["token"]) and res["device_id"] and "devices.write" in res["scopes"]
    with pytest.raises(rommlib.RommError, match="ran out or was used"):
        rommlib.device_pair_poll(romm, flow["device_code"])                         # RomM gives the token once
    st = mock(romm, "state")[1]
    dv = st["devices"][res["device_id"]]
    assert (dv["client"], dv["platform"], dv["client_version"]) == ("romm-o-cera", "batocera", rommlib.VERSION)
    # the same box pairing again keeps its device
    again = rommlib.device_pair_start(romm, "box-1", "Batocera")
    mock(romm, "approve", user_code=again["user_code"])
    assert rommlib.device_pair_poll(romm, again["device_code"])["device_id"] == res["device_id"]


def test_a_pairing_refused_in_romm_says_so(romm):
    flow = rommlib.device_pair_start(romm, "box-2", "Batocera")
    mock(romm, "deny", user_code=flow["user_code"])
    with pytest.raises(rommlib.RommError, match="refused in RomM"):
        rommlib.device_pair_poll(romm, flow["device_code"])


def test_a_romm_without_device_pairing_says_what_it_needs(romm, monkeypatch):
    with pytest.raises(rommlib.RommError, match="needs RomM 5.4 or newer"):
        rommlib.device_pair_start(romm + "/nowhere", "box-3", "Batocera")
    with pytest.raises(rommlib.RommError, match="Set the server address first"):
        rommlib.device_pair_start("", "box-3", "Batocera")
    with pytest.raises(rommlib.RommError, match="Can't reach RomM"):
        rommlib.device_pair_start("http://127.0.0.1:9", "box-3", "Batocera", timeout=2)


# ---------------------------------------------------------------- the app, against the mock

@pytest.fixture
def app(isolated, rb, monkeypatch, romm):
    import pygame
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    rommlib.save_config(dict(rommlib.DEFAULT_CONFIG, url=romm, token="demo", remote_push=False), force=True)
    pygame.init()
    a = rb.App(None, headless=True)

    def bg(fn, done=None, err=None):              # at once, in this thread
        try:
            res = fn()
        except Exception as e:
            return err(e) if err else None
        if done:
            done(res)
    monkeypatch.setattr(a, "bg", bg)
    a.said = []
    monkeypatch.setattr(a, "toast", lambda msg, color=None, **k: a.said.append(msg))
    a.load_platforms()
    assert a.status == "Online"
    a.push(rb.Screen(a))                           # (something to go back to)
    yield a
    a.push_sync(False)
    a.downloader.hold = True
    for j in list(a.downloader.jobs):
        a.downloader.cancel_job(j)


def pair(app, rb, romm, **approve):
    """Settings, Pair by scanning a code, approved in RomM. The screen."""
    scr = rb.DevicePairScreen(app)
    app.push(scr)
    assert scr.flow and scr.qr and not scr.error
    scr.pairing.next_poll = 0
    scr.poll()
    assert app.cfg["device_id"] == "" and scr.flow                 # still waiting
    mock(romm, "approve", user_code=scr.flow["user_code"], **approve)
    scr.pairing.next_poll = 0
    scr.poll()
    return scr


def small_rom(app):
    """A small game of a system the box has, not on the box."""
    pid = next(p["id"] for p in app.platforms if p.get("_system") == "gba")
    roms = app.api.roms(platform_ids=[pid], limit=50)["items"]
    return min((r for r in roms if not r.get("has_multiple_files")), key=lambda r: r["fs_size_bytes"])


def tick(app):
    app.remote_at = 0
    app.remote_tick()
    assert not app.remote_busy


def finished(app, rom_id, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        j = app.downloader.job_for(rom_id)
        if j is not None and j.state in J.FINISHED:
            return j
        time.sleep(0.05)
    raise AssertionError("the download didn't end: %s" % getattr(app.downloader.job_for(rom_id), "state", None))


def test_pairing_by_code_stores_romms_token_and_device(app, rb, romm):
    scr = pair(app, rb, romm)
    st = mock(romm, "state")[1]
    (dv,) = st["devices"].values()
    assert app.cfg["token"] == dv["token"] and app.cfg["device_id"] == dv["id"] and app.cfg["device_uid"]
    assert app.stack[-1] is not scr and any("Paired with RomM as a device" in s for s in app.said)
    saved = json.load(open(rommlib.CONFIG_PATH))
    assert saved["device_id"] == dv["id"] and saved["token"] == dv["token"]
    assert app.api.s.headers["Authorization"] == "Bearer " + dv["token"]
    # a token typed in, or RomM's Pair button code, isn't the device's: the box stops claiming
    rb.server.save_token(app, "rmm_" + "a" * 40, say=False)
    assert app.cfg["device_id"] == ""


def test_a_pairing_that_was_refused_or_ran_out_offers_a_new_code(app, rb, romm):
    scr = rb.DevicePairScreen(app)
    app.push(scr)
    first = scr.flow["user_code"]
    mock(romm, "deny", user_code=first)
    scr.pairing.next_poll = 0
    scr.poll()
    assert "refused in RomM" in scr.error and scr.hints()[0] == ("A", "New code") and app.cfg["device_id"] == ""
    scr.action("ok")
    assert scr.flow and not scr.error and scr.flow["user_code"] != first
    scr.pairing.ends = 0                                                   # the ten minutes passed
    scr.pairing.next_poll = 0
    scr.poll()
    assert "ran out" in scr.error
    scr.action("back")
    assert app.stack[-1] is not scr


def test_several_games_sent_at_once_are_asked_for_in_one_request(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    tick(app)
    pid = next(p["id"] for p in app.platforms if p.get("_system") == "gba")
    a, b = sorted((r for r in app.api.roms(platform_ids=[pid], limit=50)["items"] if not r.get("has_multiple_files")),
                  key=lambda r: r["fs_size_bytes"])[:2]
    app.downloader.hold = True
    batches, alone, batch, one = [], [], app.api.rom_batch, app.api.rom
    monkeypatch.setattr(app.api, "rom_batch", lambda ids, files=True: batches.append(sorted(ids)) or batch(ids, files))
    monkeypatch.setattr(app.api, "rom", lambda i: alone.append(i) or one(i))
    assert mock(romm, "install", rom_id=a["id"])[0] == 201 and mock(romm, "install", rom_id=b["id"])[0] == 201
    tick(app)
    assert batches == [sorted([a["id"], b["id"]])] and alone == []
    assert sorted(r["rom"]["id"] for r in rommlib.remote_load().values()) == sorted([a["id"], b["id"]])


def test_a_game_sent_from_romm_downloads_and_romm_hears_it_is_done(app, rb, romm):
    pair(app, rb, romm)
    tick(app)                                                      # says it takes installs
    (dv,) = mock(romm, "state")[1]["devices"].values()
    assert dv["capabilities"] == {"remote_install": True} and dv["client_version"] == rommlib.VERSION
    rom = small_rom(app)
    assert mock(romm, "install", rom_id=rom["id"])[0] == 201
    tick(app)
    assert any(s.startswith("Sent from RomM: ") for s in app.said)
    assert list(rommlib.remote_load().values())[0]["rom"]["id"] == rom["id"]
    assert mock(romm, "state")[1]["ended"] == []                   # still on its way: nothing told yet
    j = finished(app, rom["id"])
    assert j.state == J.DONE, j.message
    tick(app)
    (ended,) = mock(romm, "state")[1]["ended"]
    assert (ended["rom_id"], ended["status"], ended["reason"]) == (rom["id"], "done", None)
    assert rommlib.remote_load() == {} and mock(romm, "state")[1]["installs"] == {}
    # sent again: it's here already
    mock(romm, "install", rom_id=rom["id"])
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done", "already_installed"]
    assert rommlib.remote_load() == {}


def test_one_disc_sent_from_romm_brings_the_whole_game(app, rb, romm):
    """RomM sends the one disc its page was on; the box gets every disc of that set (its own
    region and numbering only) and their playlist, and tells RomM the disc it asked for is done."""
    pair(app, rb, romm)
    tick(app)
    found = app.api.roms(search="Lorem Odyssey", limit=50)["items"]
    usa = {r["fs_name_no_ext"]: r for r in found if "(USA)" in r["fs_name_no_ext"]}
    sent = usa["Lorem Odyssey (USA) (Disc 2)"]
    assert mock(romm, "install", rom_id=sent["id"])[0] == 201
    tick(app)
    assert "Sent from RomM: Lorem Odyssey — all 3 discs queued" in app.said
    want = [usa["Lorem Odyssey (USA) (Disc %d)" % n]["id"] for n in (1, 2, 3)]
    assert sorted(j.rom["id"] for j in app.downloader.jobs) == sorted(want)
    for rid in want:
        assert finished(app, rid).state == J.DONE
    system = app.downloader.job_for(sent["id"]).system
    m3u = rommlib.m3u_path(os.path.join(rommlib.ROMS_ROOT, system), "Lorem Odyssey (USA)")
    end = time.time() + 10
    while not os.path.exists(m3u) and time.time() < end:
        time.sleep(0.05)
    assert len(open(m3u).read().splitlines()) == 3
    tick(app)
    assert [(e["rom_id"], e["status"]) for e in mock(romm, "state")[1]["ended"]] == [(sent["id"], "done")]
    # another disc of it sent afterwards: here already
    mock(romm, "install", rom_id=want[0])
    tick(app)
    assert mock(romm, "state")[1]["ended"][-1]["status"] == "already_installed"


def test_the_box_tells_romm_after_a_restart(app, rb, romm):
    pair(app, rb, romm)
    tick(app)
    rom = small_rom(app)
    mock(romm, "install", rom_id=rom["id"])
    tick(app)
    assert finished(app, rom["id"]).state == J.DONE
    app.downloader.jobs = []                                       # the app closed and opened: no row, the game is here
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done"]


def test_a_game_cancelled_in_romm_stops_downloading_here(app, rb, romm):
    pair(app, rb, romm)
    app.downloader.hold = True                                     # (so it's still waiting when it's cancelled)
    rom = small_rom(app)
    tick(app)
    rid = mock(romm, "install", rom_id=rom["id"])[1]["id"]
    tick(app)
    j = app.downloader.job_for(rom["id"])
    assert j.state == J.QUEUED and rid in rommlib.remote_load()
    mock(romm, "cancel", id=rid)
    tick(app)
    assert j.state == J.CANCELLED and rommlib.remote_load() == {}
    assert any(s.startswith("Cancelled in RomM: ") for s in app.said)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["cancelled"]     # nothing more told


def test_a_game_cancelled_on_the_box_is_told_to_romm_as_failed(app, rb, romm):
    pair(app, rb, romm)
    app.downloader.hold = True
    rom = small_rom(app)
    tick(app)
    mock(romm, "install", rom_id=rom["id"])
    tick(app)
    app.downloader.cancel_job(app.downloader.job_for(rom["id"]))
    tick(app)
    (ended,) = mock(romm, "state")[1]["ended"]
    assert (ended["status"], ended["reason"]) == ("failed", "Cancelled on the box") and rommlib.remote_load() == {}


def test_a_switch_games_update_and_dlc_come_along_when_romm_sends_them(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    monkeypatch.setattr(app, "system_for", lambda rom: "switch")
    pid = next(p["id"] for p in app.api.platforms() if p["fs_slug"] == "switch")
    rom = next(app.api.rom(r["id"]) for r in app.api.roms(platform_ids=[pid], limit=50)["items"])
    extras = rommlib.romm_extra_files(rom, "switch")
    game = [f["id"] for f in rom["files"] if f.get("category") in (None, "game")]
    assert extras and game
    rid = mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])[1]["id"]
    tick(app)
    assert app.downloader.job_for(rom["id"]).rom.get("_extras") is True
    mock(romm, "cancel", id=rid)
    tick(app)
    mock(romm, "install", rom_id=rom["id"], file_ids=game)        # the game alone
    tick(app)
    assert not app.downloader.job_for(rom["id"]).rom.get("_extras")


def _switch(app, monkeypatch):
    """A Switch game with an update and DLC in RomM, the box ready for it: (its record, the update
    and DLC the box fetches, its own files' ids)."""
    monkeypatch.setattr(app, "system_for", lambda rom: "switch")
    app.downloader.es = dict(app.downloader.es, switch={".nsp", ".nsz", ".xci"})
    pid = next(p["id"] for p in app.api.platforms() if p["fs_slug"] == "switch")
    rom = next(app.api.rom(r["id"]) for r in app.api.roms(platform_ids=[pid], limit=50)["items"])
    extras = rommlib.romm_extra_files(rom, "switch")
    assert extras[0]["category"] == "update" and len(extras) > 1
    return rom, extras, [f["id"] for f in rom["files"] if f.get("category") in (None, "game")]


def test_an_install_naming_an_update_romm_has_lost_is_never_told_as_installed(app, rb, romm, monkeypatch):
    """RomM's record leaves a lost update out (api.present): the request that names it isn't answered
    from the game alone, neither "done" after queueing what's left nor "already here"."""
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    lose(app.api, monkeypatch, lambda f: f["id"] == extras[0]["id"])
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    (ended,) = mock(romm, "state")[1]["ended"]
    assert ended["status"] == "failed" and ended["reason"] == \
        "RomM has no file for %s any more (missing from its library)" % extras[0]["file_name"]
    assert app.downloader.job_for(rom["id"]) is None and rommlib.remote_load() == {}
    assert any("can't be downloaded" in s and extras[0]["file_name"] in s for s in app.said)
    # with the game on the box it's the same answer, not "already here"
    monkeypatch.setattr(app.library, "is_installed", lambda r, system: True)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [extras[0]["id"]])
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["failed", "failed"]
    # the game alone is still what it was: here already
    mock(romm, "install", rom_id=rom["id"], file_ids=game)
    tick(app)
    assert mock(romm, "state")[1]["ended"][-1]["status"] == "already_installed"


def test_an_update_lost_while_its_install_waited_ends_it_as_failed_not_done(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    j = app.downloader.job_for(rom["id"])
    assert j.rom["_extras"] is True and list(rommlib.remote_load().values())[0]["files"] == sorted(f["id"] for f in extras)
    lose(app.api, monkeypatch, lambda f: f["id"] == extras[0]["id"])
    app.downloader.release_all()
    j = finished(app, rom["id"], 60)
    assert j.state == J.DONE and app.library.is_installed(rom, "switch")
    tick(app)
    (ended,) = mock(romm, "state")[1]["ended"]
    assert ended["status"] == "failed" and ended["reason"] == \
        "RomM has no file for %s any more (missing from its library)" % extras[0]["file_name"]
    assert rommlib.remote_load() == {}


def test_an_install_with_its_update_and_dlc_is_done_once_they_are_here_too(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    assert finished(app, rom["id"], 60).state == J.DONE
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done"]
    # sent again, update and DLC included: all of it is here
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done", "already_installed"]


def test_an_install_naming_dlc_for_a_game_already_here_fetches_them(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    monkeypatch.setattr(app.library, "is_installed", lambda r, system: True)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    assert mock(romm, "state")[1]["ended"] == []                       # not "already here": its update and DLC aren't
    assert app.downloader.job_for(rom["id"]).rom["_extras"] == "only"
    app.downloader.release_all()
    assert finished(app, rom["id"], 60).state == J.DONE
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done"]
    assert rommlib.extras_on_box(rom, extras, "switch")


def test_an_install_naming_one_dlc_fetches_that_one_and_no_other(app, rb, romm, monkeypatch):
    """RomM names the files it wants on the box. One DLC named was every DLC and the update fetched."""
    pair(app, rb, romm)
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    one = next(f for f in extras if f["category"] == "dlc")
    rest = [f for f in extras if f is not one]
    assert rest
    # with the game
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [one["id"]])
    tick(app)
    assert finished(app, rom["id"], 60).state == J.DONE
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done"]
    assert rommlib.extras_on_box(rom, [one], "switch") and rommlib.extras_missing(rom, extras, "switch") == rest
    # for a game that's here: another one alone (the update named: the one the box takes)
    up = extras[0]
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [up["id"]])
    tick(app)
    j = app.downloader.job_for(rom["id"])
    assert j.rom["_extras"] == "only" and [w["id"] for w in j.rom["_extras_want"]] == [up["id"]]
    assert finished(app, rom["id"], 60).state == J.DONE
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["done", "done"]
    assert rommlib.extras_missing(rom, extras, "switch") == [f for f in rest if f is not up]


def test_an_install_naming_dlc_for_a_game_the_box_is_already_downloading_fetches_them_after(app, rb, romm, monkeypatch):
    """Picked on the box first, then sent from RomM with its update and DLC: the download under way
    is the game alone. When it ends the update and DLC are fetched by themselves, and RomM hears
    "done" once they're here, never "failed" for a download that didn't fail."""
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    first = app.downloader.enqueue(rom, "switch")
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    assert app.downloader.job_for(rom["id"]) is first and not first.rom.get("_extras")     # taken as it is
    app.downloader.release_all()
    assert finished(app, rom["id"], 60).state == J.DONE
    app.downloader.hold = True
    tick(app)
    assert mock(romm, "state")[1]["ended"] == []                       # not ended: its update and DLC are on their way
    j = app.downloader.job_for(rom["id"])
    assert j is not first and j.rom["_extras"] == "only"
    tick(app)
    assert mock(romm, "state")[1]["ended"] == [] and app.downloader.job_for(rom["id"]) is j     # asked for once
    app.downloader.release_all()
    assert finished(app, rom["id"], 60).state == J.DONE
    tick(app)
    assert [(e["status"], e["reason"]) for e in mock(romm, "state")[1]["ended"]] == [("done", None)]
    assert rommlib.extras_on_box(rom, extras, "switch") and rommlib.remote_load() == {}


def test_named_files_that_still_are_not_here_after_being_fetched_alone_are_said_as_that(isolated):
    """Fetched by themselves once and still not on the box, with no download to say why: the reason
    names the file, never a download that failed when none did."""
    up = {"id": 3, "file_name": "G [v2].nsp", "category": "update", "file_size_bytes": 4}
    rom = {"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": [{"id": 2, "file_name": "G.nsp", "category": "game"}, up]}
    assert rommlib.remote_short(rom, "switch", dict(rommlib.DEFAULT_CONFIG), [3]) == "G [v2].nsp isn't on the box"
    done = FakeJob(J.DONE)
    done.warn, done.message = "", ""
    assert rommlib.remote_short(rom, "switch", dict(rommlib.DEFAULT_CONFIG), [3], done) == "G [v2].nsp isn't on the box"
    assert rommlib.remote_unasked(rom, "switch", dict(rommlib.DEFAULT_CONFIG), [3], done) is True
    assert rommlib.remote_unasked(rom, "switch", dict(rommlib.DEFAULT_CONFIG), [3], None) is True
    assert rommlib.remote_unasked(rom, "switch", dict(rommlib.DEFAULT_CONFIG), [3], FakeJob(J.FAILED)) is False
    assert rommlib.remote_unasked(rom, "switch", dict(rommlib.DEFAULT_CONFIG), [3], FakeJob(J.CANCELLED)) is False
    lost = dict(rom, files=rom["files"][:1], _lost_extras=[up])
    assert rommlib.remote_unasked(lost, "switch", dict(rommlib.DEFAULT_CONFIG), [3], done) is False     # it can't come


def test_files_a_request_named_are_still_the_ones_after_romm_gave_them_new_ids(isolated):
    """RomM scanned its library again while the game downloaded and its files came back under other
    ids: the request's update is still the file of that name in that category, so a box without it
    doesn't tell RomM "done"."""
    cfg = dict(rommlib.DEFAULT_CONFIG)
    up = {"id": 3, "file_name": "G [v2].nsp", "category": "update", "file_size_bytes": 4}
    game = {"id": 2, "file_name": "G.nsp", "category": "game"}
    rom = {"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": [game, up]}
    named, _lost = rommlib.remote_named(rom, "switch", cfg, [3])
    rec = rommlib.remote_record(rom, "switch", files=named)
    assert rec["files"] == [3] and rec["names"] == ["update//G [v2].nsp"]
    again = dict(rom, files=[game, dict(up, id=103)])
    assert [f["id"] for f in rommlib.remote_named(again, "switch", cfg, rec["files"], rec["names"])[0]] == [103]
    assert rommlib.remote_short(again, "switch", cfg, rec["files"], names=rec["names"]) == "G [v2].nsp isn't on the box"
    assert rommlib.remote_unasked(again, "switch", cfg, rec["files"], names=rec["names"]) is True
    # lost from RomM's disk under its new id: said as that
    lost = dict(rom, files=[game], _lost_extras=[dict(up, id=103)])
    assert rommlib.remote_short(lost, "switch", cfg, rec["files"], names=rec["names"]) == \
        "RomM has no file for G [v2].nsp any more (missing from its library)"
    # another file of that name in another category isn't it
    other = dict(rom, files=[game, dict(up, id=103, category="dlc")])
    assert rommlib.remote_named(other, "switch", cfg, rec["files"], rec["names"])[0] == []


def test_an_older_update_named_stands_for_the_games_update_also_when_romm_has_lost_it(isolated):
    """The box takes a game's newest update only. A request naming an older one is one for the game with
    its update: never "done" from a box with no update, whether RomM still has the one named or lost it."""
    cfg = dict(rommlib.DEFAULT_CONFIG)
    old = {"id": 3, "file_name": "G [v65536].nsp", "category": "update", "file_size_bytes": 4}
    new = {"id": 4, "file_name": "G [v131072].nsp", "category": "update", "file_size_bytes": 4}
    dlc = {"id": 5, "file_name": "G [DLC].nsp", "category": "dlc", "file_size_bytes": 4}
    game = {"id": 2, "file_name": "G.nsp", "category": "game"}
    rom = {"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": [game, old, new, dlc]}
    ids = lambda r, want: [f["id"] for f in rommlib.remote_named(r, "switch", cfg, want)[0]]       # noqa: E731
    assert ids(rom, [3, 4, 5]) == [4, 5] and ids(rom, [4]) == [4] and ids(rom, [5]) == [5] and ids(rom, [2]) == []
    assert ids(rom, [3]) == [4] and ids(rom, [3, 5]) == [4, 5]
    lost = dict(rom, files=[game, new, dlc], _lost_extras=[old])                # the older one lost, a newer there
    assert ids(lost, [3]) == [4]
    assert rommlib.remote_short(lost, "switch", cfg, [3]) == "G [v131072].nsp isn't on the box"
    assert rommlib.remote_unasked(lost, "switch", cfg, [3]) is True             # (fetched by itself, then done)
    only = dict(rom, files=[game, dlc], _lost_extras=[old])                     # lost, and no other: as ever
    assert rommlib.remote_short(only, "switch", cfg, [3]) == "RomM has no file for G [v65536].nsp any more (missing from its library)"
    newest = dict(rom, files=[game, old, dlc], _lost_extras=[new])              # the newest lost, the one named there: it comes
    assert ids(newest, [3]) == [3] and rommlib.remote_named(newest, "switch", cfg, [3])[1] == set()


def test_every_file_a_request_named_is_looked_for_before_romm_hears_done(isolated, monkeypatch):
    """What the box noted of a request is the files it named. Each is one RomM still lists (by its id, or
    its name under a new one), or one the box has under the name it had, or the request isn't done: a
    file RomM lists no more at all was left out, and with none left the answer was "done"."""
    cfg = dict(rommlib.DEFAULT_CONFIG)
    v2 = {"id": 3, "file_name": "G [v65536].nsp", "category": "update", "file_size_bytes": 4}
    dlc = {"id": 5, "file_name": "G [DLC].nsp", "category": "dlc", "file_size_bytes": 4}
    game = {"id": 2, "file_name": "G.nsp", "category": "game"}
    rom = {"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": [game, v2, dlc]}
    rec = rommlib.remote_record(rom, "switch", files=rommlib.remote_named(rom, "switch", cfg, [3, 5])[0])
    short = lambda r, job=None, rec=rec: rommlib.remote_short(r, "switch", cfg, rec["files"], job, rec.get("names"))  # noqa: E731
    # the update it named has a new id and a newer one is beside it: the newer one is the one, and it isn't here
    v3 = {"id": 104, "file_name": "G [v131072].nsp", "category": "update", "file_size_bytes": 4}
    again = dict(rom, files=[game, dict(v2, id=103), v3, dict(dlc, id=105)])
    assert [f["id"] for f in rommlib.remote_named(again, "switch", cfg, rec["files"], rec["names"])[0]] == [104, 105]
    assert short(again) == "G [v131072].nsp isn't on the box"
    # the DLC it named is in RomM's list no more, lost or not: not done, and what its download said is the reason
    bare = dict(rom, files=[game])
    only = dict(rec, files=[5], names=["dlc//G [DLC].nsp"])
    gone = "RomM has no file for %s any more (missing from its library)"
    assert short(bare, rec=only) == gone % "G [DLC].nsp"
    failed = FakeJob(J.FAILED, "RomM lists no update or DLC for it")
    failed.warn = ""
    # (a file that can't come is the reason before what its download said: sending it again changes nothing)
    assert short(bare, failed, only) == short(bare, FakeJob(J.CANCELLED), only) == gone % "G [DLC].nsp"
    assert short(bare, rec=dict(rec, files=[3], names=["update//G [v65536].nsp"])) == \
        gone % "G [v65536].nsp"                                                   # (an update too, when RomM has none now)
    # a record of an earlier version has ids alone: one RomM lists no more is never "done"
    assert rommlib.remote_short(bare, "switch", cfg, [5]) == "RomM no longer lists a file that was asked for with it"
    assert rommlib.remote_short(bare, "switch", cfg, [5], failed) == "RomM no longer lists a file that was asked for with it"
    assert rommlib.remote_short(rom, "switch", cfg, [2]) is None                  # (the game's own file: nothing named)
    # on the box under the name it was fetched by: here, so done
    seen = []
    monkeypatch.setattr(rommlib._extras, "extras_missing", lambda r, files, system=None: seen.extend(files) or [])
    assert short(bare, rec=only) is None and seen == [{"category": "dlc", "file_name": "G [DLC].nsp"}]


def test_a_game_gone_from_romm_is_not_told_done_for_the_files_it_named_unless_they_are_here(isolated, monkeypatch):
    rec = {"rom": {"id": 1, "name": "G", "fs_name": "G.nsp", "fs_name_no_ext": "G"}, "system": "switch",
           "files": [3], "names": ["update//G [v2].nsp"]}
    f = rommlib.remote_unlisted
    assert f(rec, FakeJob(J.FAILED, "No room")) == "No room" and f(rec, FakeJob(J.CANCELLED)) == "Cancelled on the box"
    warned = FakeJob(J.DONE)
    warned.warn = "its update didn't come"
    assert f(rec, warned) == "its update didn't come"
    assert f(rec, None) == f(rec, FakeJob(J.DONE)) == "G [v2].nsp isn't on the box"
    monkeypatch.setattr(rommlib._extras, "extras_missing", lambda rom, files, system=None: [])
    assert f(rec, None) is None and f(rec, FakeJob(J.DONE)) is None             # they are here: done
    for names in ([], ["update/0005000E10101D00/title.tmd"], ["what"]):         # nothing says which files: never "done"
        assert f(dict(rec, names=names), None) == "RomM has no such game for this box's token"


def test_named_files_whose_download_failed_are_told_failed_when_the_game_is_gone_from_romm(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    monkeypatch.setattr(app.library, "is_installed", lambda r, system: True)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    j = app.downloader.job_for(rom["id"])
    assert j.rom["_extras"] == "only"
    app.downloader.cancel_job(j)
    one = app.api.rom

    def gone(i):
        if i == rom["id"]:
            raise rommlib._http_error("RomM error HTTP 404", 404)
        return one(i)
    monkeypatch.setattr(app.api, "rom", gone)
    tick(app)
    assert [(e["status"], e["reason"]) for e in mock(romm, "state")[1]["ended"]] == [("failed", "Cancelled on the box")]


def test_a_game_started_while_romm_was_asked_leaves_what_was_sent_at_romm(app, rb, romm):
    pair(app, rb, romm)
    app.downloader.hold = True
    rom = small_rom(app)
    tick(app)
    mock(romm, "install", rom_id=rom["id"])
    did, asked = app.cfg["device_id"], []
    go = lambda hold: rommlib.remote_round(app.api, did, app.downloader, app.library, app.system_for,    # noqa: E731
                                           lambda r: "x", hold=hold)
    assert go(lambda: asked.append(1) or len(asked) > 1) == []       # nothing played as it began; a game started since
    assert len(asked) == 2 and not app.downloader.jobs and rommlib.remote_load() == {}
    assert mock(romm, "state")[1]["ended"] == []                     # nothing told: RomM still has it for the box
    assert [e[0] for e in go(lambda: False)] == ["game"] and app.downloader.job_for(rom["id"])


def test_a_game_sent_is_noted_as_queued_only_once_the_queue_is_saved(app, rb, romm, monkeypatch):
    """Noted over a queue that isn't on disk, an app that ended there would tell RomM the game was cancelled
    on the box. RomM gives it again the next round; it is queued the once."""
    pair(app, rb, romm)
    app.downloader.hold = app.downloader.persist = True
    rom = small_rom(app)
    tick(app)
    mock(romm, "install", rom_id=rom["id"])
    real = app.downloader._save_queue

    def full():
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(app.downloader, "_save_queue", full)
    tick(app)
    assert app.downloader.job_for(rom["id"]) and rommlib.remote_load() == {}
    monkeypatch.setattr(app.downloader, "_save_queue", real)
    tick(app)
    assert len(rommlib.remote_load()) == 1 and len(app.downloader.jobs) == 1 and mock(romm, "state")[1]["ended"] == []


def test_a_game_romm_no_longer_has_is_told_as_failed(app, rb, romm):
    pair(app, rb, romm)
    tick(app)
    mock(romm, "install", rom_id=small_rom(app)["id"], as_rom_id=99999999)
    tick(app)
    (ended,) = mock(romm, "state")[1]["ended"]
    assert ended["status"] == "failed" and "no such game" in ended["reason"]
    assert app.downloader.jobs == [] and rommlib.remote_load() == {}


def test_switched_off_the_box_tells_romm_it_takes_none(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    tick(app)
    app.cfg["remote_install"] = False
    app.remote_changed()
    calls = []
    real = app.api.send
    monkeypatch.setattr(app.api, "send", lambda *a, **k: (calls.append(a[:2]), real(*a, **k))[1])
    app.remote_tick()
    (dv,) = mock(romm, "state")[1]["devices"].values()
    assert dv["capabilities"] == {"remote_install": False} and [m for m, _ in calls] == ["PUT"]
    assert mock(romm, "install", rom_id=small_rom(app)["id"])[0] == 400          # RomM stops offering the box
    tick(app)
    tick(app)
    assert len(calls) == 1                                         # and the box asks nothing more


def test_a_box_that_isnt_paired_as_a_device_asks_romm_nothing(app, rb, romm, monkeypatch):
    monkeypatch.setattr(app.api, "send", lambda *a, **k: pytest.fail("asked RomM"))
    tick(app)


def test_romm_refusing_the_box_stops_the_asking_until_it_reconnects(app, rb, romm):
    pair(app, rb, romm)
    tick(app)
    mock(romm, "off")                                              # installs switched off in RomM
    tick(app)
    assert app.remote_off == app.conn_gen and sum("can't send games to this box" in s for s in app.said) == 1
    tick(app)
    assert sum("can't send games to this box" in s for s in app.said) == 1      # said once
    mock(romm, "reset")
    app.cfg["device_id"] = "dev-9"                                 # a device RomM doesn't know (deleted there)
    app.apply_config(reconnect=True)
    tick(app)
    assert app.remote_off == app.conn_gen


def test_a_device_deleted_in_romm_says_to_pair_again(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    tick(app)

    def gone(*a, **k):
        e = rommlib.AuthRejected("RomM rejected the token (HTTP 401)")
        e.status = 401
        raise e
    monkeypatch.setattr(app.api, "send", gone)
    tick(app)
    tick(app)
    assert app.remote_off == app.conn_gen and sum("no longer knows this box" in s for s in app.said) == 1


def test_a_token_without_the_devices_scope_says_so(app, rb, romm):
    pair(app, rb, romm, without=["devices.write"])
    assert any("without the devices scope" in s for s in app.said)


# ---------------------------------------------------------------- hearing from RomM at once (romm/push.py)

def test_what_a_packet_from_romm_says():
    r = rommlib.push_read
    assert rommlib.push_packets('2\x1e42/devices,["install:queued",{"id":"a","rom_id":3}]') == \
        ["2", '42/devices,["install:queued",{"id":"a","rom_id":3}]']
    assert rommlib.push_packets("") == [] and rommlib.push_packets(None) == []
    assert r("2") == ("ping",) and r("1") == ("close",) and r("6") is None
    assert r('40/devices,{"sid":"x"}') == ("connected",)
    assert r('44/devices,{"message":"unauthorized"}') == ("refused", "unauthorized")
    assert r("41/devices,") == ("close",)
    assert r('42/devices,["install:queued",{"id":"a","rom_id":3}]') == ("event", "install:queued", {"id": "a", "rom_id": 3})
    assert r('42/devices,["install:cancelled"]') == ("event", "install:cancelled", None)
    assert r('42["install:updated",{}]') == ("event", "install:updated", {})      # the default namespace's
    assert r('42/other,["install:queued",{}]') is None                          # another namespace's
    assert r("42/devices,not json") is None and r('42/devices,{"a":1}') is None and r("") is None


def _wait(cond, secs=10):
    end = time.time() + secs
    while not cond() and time.time() < end:
        time.sleep(0.02)
    return cond()


def _device(romm):
    start = rommlib.device_pair_start(romm, "uid-push", "Box")
    mock(romm, "approve", user_code=start["user_code"])
    got = rommlib.device_pair_poll(romm, start["device_code"])
    api = rommlib.Api(romm, got["token"])
    api.device_update(got["device_id"], capabilities={"remote_install": True})
    return api, got["token"], got["device_id"]


def test_the_box_hears_of_a_game_sent_and_of_one_cancelled(romm):
    api, token, did = _device(romm)
    mock(romm, "push", ping_ms=300)
    heard = []
    p = rommlib.Push(api, token, lambda name, data: heard.append((name, data))).start()
    try:
        assert _wait(lambda: heard == [("connected", None)]) and p.state == "on"
        assert mock(romm, "push")[1]["sockets"] == [did]
        time.sleep(1.0)                                    # several pings answered: RomM keeps it
        _, req = mock(romm, "install", rom_id=1)
        assert _wait(lambda: len(heard) == 2, 3)
        assert heard[1] == ("install:queued", {"id": req["id"], "rom_id": 1})
        mock(romm, "cancel", id=req["id"])
        assert _wait(lambda: len(heard) == 3, 3) and heard[2][0] == "install:cancelled"
        mock(romm, "push", drop=True)                      # RomM restarts: the box connects again by itself
        assert _wait(lambda: heard[3:] == [("connected", None)], 12), heard
    finally:
        p.stop()
    p.thread.join(5)
    assert not p.thread.is_alive() and p.state == ""


def test_a_token_that_is_no_device_s_is_turned_away_and_the_listener_gives_up(romm):
    api = rommlib.Api(romm, "rmm_demo")
    p = rommlib.Push(api, "rmm_demo", lambda *a: pytest.fail("nothing to hear")).start()
    p.thread.join(10)
    assert not p.thread.is_alive() and p.state == rommlib.PUSH_REFUSED


def test_a_server_without_the_channel_is_tried_again_later_not_hammered(fast_mock_url):
    api, waits = rommlib.Api(fast_mock_url + "/nothing-here", "rmm_demo"), []
    p = rommlib.Push(api, "rmm_demo", lambda *a: None)

    def sleep(secs):
        waits.append(secs)
        if len(waits) == 6:
            p.stop()
    p._sleep = sleep
    p.start()
    p.thread.join(10)
    assert waits == [5, 15, 60, 300, 300, 300]


def test_a_listening_that_held_and_then_dropped_connects_again_after_the_first_wait(fast_mock_url, monkeypatch):
    # (RomM forgets a session now and then: with several workers, about once an hour)
    api, waits, now = rommlib.Api(fast_mock_url, "rmm_demo"), [], [0.0]
    p = rommlib.Push(api, "rmm_demo", lambda *a: None)
    monkeypatch.setattr(rommlib._push, "time", types.SimpleNamespace(monotonic=lambda: now[0]))

    def session():
        p.state = "on"
        now[0] += 3600
        raise rommlib.RommError("HTTP 400")

    def sleep(secs):
        waits.append(secs)
        if len(waits) == 3:
            p.stop()
    p._session, p._sleep = session, sleep
    p.start()
    p.thread.join(10)
    assert waits == [5, 5, 5]


def test_the_app_starts_a_round_the_moment_romm_says_a_game_was_sent(app, rb, romm):
    mock(romm, "push", ping_ms=300)
    pair(app, rb, romm)
    rom = small_rom(app)
    tick(app)                                              # (the fixture has the listening off)
    assert app.listener is None and app.remote_at > 0
    app.cfg["remote_push"] = True
    app.remote_tick()
    assert app.listener is not None and _wait(lambda: app.listener[1].state == "on")
    assert _wait(lambda: app.remote_at == 0.0)             # connected: what was sent while away is claimed now
    app.remote_tick()
    assert app.remote_at > 0 and app.downloader.job_for(rom["id"]) is None
    mock(romm, "install", rom_id=rom["id"])
    assert _wait(lambda: app.remote_at == 0.0, 3)          # heard: no wait for the 30 seconds
    app.remote_tick()
    assert app.downloader.job_for(rom["id"]) is not None
    was = app.listener[1]
    app.cfg["remote_push"] = False                         # switched off: the listening stops
    app.remote_tick()
    assert app.listener is None and was.stopped


def test_no_listening_on_a_box_that_isnt_paired_as_a_device_or_takes_no_installs(app, rb, romm):
    app.cfg["remote_push"] = True
    app.remote_tick()
    assert app.listener is None                            # a plain token
    pair(app, rb, romm)
    app.cfg["remote_install"] = False
    tick(app)
    assert app.listener is None
    app.cfg["remote_install"] = True
    tick(app)
    assert app.listener is not None


# ------------------------------------------------ round three: what a request named, accounted for

def test_an_update_romm_has_removed_is_not_answered_with_the_older_one_left(isolated):
    """The request's update (the newest then) is gone from RomM's list altogether and an older one is
    left: the older one was fetched in its place and RomM told "done"."""
    cfg = dict(rommlib.DEFAULT_CONFIG)
    game = {"id": 2, "file_name": "G.nsp", "category": "game"}
    v2 = {"id": 3, "file_name": "G [v65536].nsp", "category": "update", "file_size_bytes": 4}
    v3 = {"id": 4, "file_name": "G [v131072].nsp", "category": "update", "file_size_bytes": 4}
    rom = {"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": [game, v2, v3]}
    rec = rommlib.remote_record(rom, "switch", files=rommlib.remote_named(rom, "switch", cfg, [4])[0])
    assert rec["names"] == ["update//G [v131072].nsp"]
    left = dict(rom, files=[game, v2])
    done = FakeJob(J.DONE)
    assert rommlib.remote_named(left, "switch", cfg, rec["files"], rec["names"])[0] == []
    assert rommlib.remote_unasked(left, "switch", cfg, rec["files"], done, rec["names"]) is False
    assert rommlib.remote_short(left, "switch", cfg, rec["files"], done, rec["names"]) == \
        "RomM has no file for G [v131072].nsp any more (missing from its library)"
    # still listed (under a new id) beside a newer one: the newer one is the game's update, as ever
    v4 = {"id": 9, "file_name": "G [v196608].nsp", "category": "update", "file_size_bytes": 4}
    more = dict(rom, files=[game, v2, dict(v3, id=104), v4])
    assert [f["id"] for f in rommlib.remote_named(more, "switch", cfg, rec["files"], rec["names"])[0]] == [9]


def test_a_file_id_romm_no_longer_lists_fails_the_request_when_it_is_first_seen(app, rb, romm, monkeypatch):
    """A DLC picked in RomM and gone from its list before the box looked: the id matched nothing and was
    left out, so a game on the box was "already installed" and one to download came without it, as done."""
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [extras[1]["id"], 987654321])
    tick(app)
    (ended,) = mock(romm, "state")[1]["ended"]
    assert (ended["status"], ended["reason"]) == ("failed", "RomM no longer lists a file that was asked for with it")
    assert app.downloader.job_for(rom["id"]) is None and rommlib.remote_load() == {}
    monkeypatch.setattr(app.library, "is_installed", lambda r, system: True)
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [987654321])
    tick(app)
    assert [e["status"] for e in mock(romm, "state")[1]["ended"]] == ["failed", "failed"]


def test_named_files_are_asked_for_again_when_the_download_joined_did_not_take_them(app, rb, romm, monkeypatch):
    """The game alone had ended, and the same game was downloading again (picked on the box) when the round
    asked for the update and DLC the request named: a download under way keeps what it fetches, so they
    weren't asked for at all. Noted as asked, they never came and RomM heard "failed"."""
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    first = app.downloader.enqueue(rom, "switch")
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    app.downloader.release_all()
    assert finished(app, rom["id"], 60) is first and first.state == J.DONE
    app.downloader.hold = True
    real, mine = app.downloader.enqueue, []

    def racing(r, system, *a, **k):               # picked on the box again right before the round's own ask
        monkeypatch.setattr(app.downloader, "enqueue", real)
        mine.append(real(dict(rom), "switch"))
        mine[0].state = J.DOWNLOADING
        return real(r, system, *a, **k)
    monkeypatch.setattr(app.downloader, "enqueue", racing)
    tick(app)
    (rec,) = rommlib.remote_load().values()
    assert mine and not mine[0].rom.get("_extras") and not rec.get("asked")      # not taken: still to ask for
    assert mock(romm, "state")[1]["ended"] == []
    mine[0].state = J.DONE                         # that download ended: now they are fetched by themselves
    tick(app)
    j = app.downloader.job_for(rom["id"])
    assert j.rom["_extras"] == "only" and list(rommlib.remote_load().values())[0]["asked"] is True
    app.downloader.release_all()
    assert finished(app, rom["id"], 60).state == J.DONE
    tick(app)
    assert [(e["status"], e["reason"]) for e in mock(romm, "state")[1]["ended"]] == [("done", None)]


# ---- a round decides from a look at the game's downloads and acts later: only on what it saw

def test_an_ask_decided_from_an_earlier_look_is_taken_only_while_that_look_holds(app, rb, romm):
    d = app.downloader
    d.hold, d.hold_why = True, "held"                    # (a hold that an emptied queue doesn't lift)
    rom = small_rom(app)
    look = lambda: d.seen_as(d.job_for(rom["id"]))      # noqa: E731
    seen = look()
    assert seen is None
    mine = d.enqueue(rom, "gba")
    d.cancel_job(mine)                                   # queued and cancelled by the player since
    assert d.enqueue(rom, "gba", seen=seen) is None and mine.state == J.CANCELLED and d.jobs == [mine]
    seen = look()                                        # seen cancelled, and still that: taken, another download now
    assert d.enqueue(rom, "gba", seen=seen) is mine and mine.state == J.QUEUED and mine.uid != seen[0]
    for pause in (False, True):                          # one queued or paused is never joined
        if pause:
            d.pause_job(mine)
        was = mine.uid
        assert d.enqueue(dict(rom, _extras="only"), "gba", seen=look()) is None
        assert not mine.rom.get("_extras") and mine.uid == was
    d.resume_job(mine)
    assert mine.state == J.QUEUED and mine.uid == was    # paused and resumed: the same download
    d.cancel_job(mine)
    seen = look()
    d.resume_job(mine)                                   # cancelled, started again and cancelled again by the player
    d.cancel_job(mine)
    assert look() != seen and d.enqueue(rom, "gba", seen=seen) is None and mine.state == J.CANCELLED
    d.resume_job(mine)
    was = mine.uid
    assert d.enqueue(rom, "gba") is mine and mine.uid != was          # a plain ask joins it: the player's too now
    assert d.enqueue_many([(rom, "gba", None)], seen={rom["id"]: look()}) == [None]
    d.cancel_job(mine)
    assert d.enqueue_many([(rom, "gba", None)], seen={rom["id"]: look()}) == [mine] and mine.state == J.QUEUED
    assert d.cancel_job(mine, only="another") is False and mine.state == J.QUEUED
    assert d.cancel_job(mine, only=mine.uid) is True and mine.state == J.CANCELLED


def test_which_download_a_job_is_survives_a_restart_and_an_older_queue_file_loads(app, rb, romm):
    d = app.downloader
    d.hold = True
    rom, other = small_rom(app), None
    other = next(r for r in app.api.roms(platform_ids=[rom["platform_id"]], limit=50)["items"] if r["id"] != rom["id"])
    a, b = d.enqueue(rom, "gba"), d.enqueue(other, "gba")
    d.cancel_job(b)
    assert [e["uid"] for e in rommlib.Downloader.saved_queue()] == [a.uid]
    assert [e["uid"] for e in rommlib.Downloader.saved_history()] == [b.uid]
    d2 = rommlib.Downloader(None, app.library, dict(rommlib.DEFAULT_CONFIG))
    try:
        d2.hold = True
        assert d2.resume() == 1 and {j.rom["id"]: j.uid for j in d2.jobs} == {rom["id"]: a.uid, other["id"]: b.uid}
    finally:
        d2.close()
    # a queue file of a version before: no "uid" in it. It loads, each job with one of its own
    data = rommlib.read_queue()
    for e in data["jobs"] + data["history"]:
        del e["uid"]
    rommlib.atomic_write_json(rommlib.QUEUE_PATH, data)
    open(rommlib.queue_changes_path(), "w").close()
    d3 = rommlib.Downloader(None, app.library, dict(rommlib.DEFAULT_CONFIG))
    try:
        d3.hold = True
        assert d3.resume() == 1 and [j.state for j in d3.jobs] == [J.CANCELLED, J.PAUSED if d3.jobs[1].user_paused else J.QUEUED]
        assert all(isinstance(j.uid, str) and j.uid not in (a.uid, b.uid) for j in d3.jobs)
    finally:
        d3.close()


def _dlc_for_a_game_already_here(app, rb, romm, monkeypatch):
    """A request for the DLC of a game that's on the box, its download queued: (the game, the request's id, its job)."""
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    monkeypatch.setattr(app.library, "is_installed", lambda r, system: True)
    rid = mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])[1]["id"]
    tick(app)
    j = app.downloader.job_for(rom["id"])
    assert j.rom["_extras"] == "only" and rommlib.remote_load()[rid]["job"] == j.uid
    return rom, rid, j


def test_a_request_cancelled_in_romm_stops_the_download_it_queued(app, rb, romm, monkeypatch):
    rom, rid, j = _dlc_for_a_game_already_here(app, rb, romm, monkeypatch)
    app.downloader.pause_job(j)                    # (paused on the box: still the request's own)
    mock(romm, "cancel", id=rid)
    tick(app)
    assert j.state == J.CANCELLED and rommlib.remote_load() == {}
    assert any(s.startswith("Cancelled in RomM: ") for s in app.said)


def test_a_request_cancelled_in_romm_leaves_a_download_the_player_started_since(app, rb, romm, monkeypatch):
    """The DLC of a game already here, sent from RomM; the player stops that and downloads the game again.
    Cancelled in RomM then, the request's record still named the game: the player's download was cancelled."""
    rom, rid, j = _dlc_for_a_game_already_here(app, rb, romm, monkeypatch)
    app.downloader.hold_why = "held"               # (a hold that an emptied queue doesn't lift)
    app.downloader.cancel_job(j)
    mine = app.downloader.enqueue(dict(rom), "switch")             # the game again, picked on the box
    mock(romm, "cancel", id=rid)
    tick(app)
    assert mine.state == J.QUEUED and mine.rom.get("_extras") is None and rommlib.remote_load() == {}
    assert not any(s.startswith("Cancelled in RomM: ") for s in app.said)


def test_a_request_cancelled_in_romm_leaves_a_download_the_player_asked_for_too(app, rb, romm, monkeypatch):
    """... and one the player's own ask has joined since (the game wanted on the box as well): no longer
    only the request's, so it is left as it is and the request forgotten."""
    rom, rid, j = _dlc_for_a_game_already_here(app, rb, romm, monkeypatch)
    assert app.downloader.enqueue(dict(rom), "switch") is j and j.rom["_extras"] is True      # the game too now
    mock(romm, "cancel", id=rid)
    tick(app)
    assert j.state == J.QUEUED and j.rom["_extras"] is True and rommlib.remote_load() == {}
    assert not any(s.startswith("Cancelled in RomM: ") for s in app.said)


def test_a_request_cancelled_in_romm_leaves_a_download_it_found_there(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    mine = app.downloader.enqueue(dict(rom), "switch")
    rid = mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])[1]["id"]
    tick(app)
    assert "job" not in rommlib.remote_load()[rid]                 # taken as it is: the player's
    mock(romm, "cancel", id=rid)
    tick(app)
    assert mine.state == J.QUEUED and rommlib.remote_load() == {}


def _game_alone_ended_with_named_files_to_come(app, rb, romm, monkeypatch):
    pair(app, rb, romm)
    app.downloader.hold = True
    tick(app)
    rom, extras, game = _switch(app, monkeypatch)
    first = app.downloader.enqueue(rom, "switch")
    mock(romm, "install", rom_id=rom["id"], file_ids=game + [f["id"] for f in extras])
    tick(app)
    app.downloader.release_all()
    assert finished(app, rom["id"], 60) is first and first.state == J.DONE
    app.downloader.hold = True
    return rom, extras


def test_named_files_fetched_after_never_bring_back_a_download_the_player_cancelled(app, rb, romm, monkeypatch):
    """The game alone had ended; the round saw that and went to fetch the update and DLC the request named.
    The player had queued the game again and cancelled it in between: that cancelled download was started
    again, as the update and DLC alone."""
    rom, extras = _game_alone_ended_with_named_files_to_come(app, rb, romm, monkeypatch)
    real, mine = app.downloader.enqueue, []

    app.downloader.hold_why = "held"
    def racing(r, system, *a, **k):               # picked on the box and cancelled right before the round's own ask
        monkeypatch.setattr(app.downloader, "enqueue", real)
        mine.append(real(dict(rom), "switch"))
        app.downloader.cancel_job(mine[0])
        return real(r, system, *a, **k)
    monkeypatch.setattr(app.downloader, "enqueue", racing)
    tick(app)
    (rec,) = rommlib.remote_load().values()
    assert mine and mine[0].state == J.CANCELLED and not mine[0].rom.get("_extras") and not rec.get("asked")
    assert app.downloader.jobs == mine and mock(romm, "state")[1]["ended"] == []
    tick(app)                                      # the next round decides from what is there: a download cancelled on the box
    (ended,) = mock(romm, "state")[1]["ended"]
    assert (ended["status"], ended["reason"]) == ("failed", "Cancelled on the box") and mine[0].state == J.CANCELLED


def test_a_download_started_while_romm_was_asked_is_waited_for(app, rb, romm, monkeypatch):
    """The round's first look found no download of the game; one the player started while RomM was asked
    for the game's record was taken for an ended one: RomM heard "failed" while it was on its way."""
    rom, extras = _game_alone_ended_with_named_files_to_come(app, rb, romm, monkeypatch)
    real, mine = app.api.rom, []

    def asked(rid, *a, **k):
        got = real(rid, *a, **k)
        if not mine:
            mine.append(app.downloader.enqueue(dict(rom, _extras=True), "switch"))
        return got
    monkeypatch.setattr(app.api, "rom", asked)
    tick(app)
    (rec,) = rommlib.remote_load().values()
    assert mine and mine[0].state == J.QUEUED and not rec.get("asked") and mock(romm, "state")[1]["ended"] == []
    assert app.downloader.job_for(rom["id"]) is mine[0]
