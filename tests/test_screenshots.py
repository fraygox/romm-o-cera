"""Screenshots taken on the box go to the game they show in RomM (romm/shots.py)."""
import hashlib
import os
import time

import pytest
import requests

import rb_watch
import rommlib
from test_play_sync import box  # noqa: F401  (two of the app's games and one of the player's own, in ES)
from test_remote_install import romm  # noqa: F401

NOW = 1_800_000_000


def mock(url, **body):
    return requests.post(url + "/mock/shots", json=body, timeout=10).json()


@pytest.fixture
def b(box, monkeypatch, tmp_path):  # noqa: F811
    mock(box.url, reset=True)
    folder = tmp_path / "screenshots"
    folder.mkdir()
    monkeypatch.setattr(rommlib, "SHOTS_DIR", str(folder))
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: "")
    box.folder, box.called = folder, {}           # called: the name a picture has in RomM -> its name here

    def shot(at, name=None, data=None):
        taken = time.strftime("screenshot-%Y.%m.%d-%Hh%M.%S", time.localtime(at))
        p = folder / (name or taken + ".png")
        data = b"\x89PNG " + p.name.encode() if data is None else data
        p.write_bytes(data)
        os.utime(p, (at, at))
        box.called["%s-%s%s" % (taken, hashlib.sha256(data).hexdigest()[:16], p.suffix.lower())] = p.name
        return p.name
    box.shot = shot
    earlier = box.play
    box.play = lambda i, start, end: earlier(i, end - start, time.strftime("%Y%m%dT%H%M%S", time.localtime(end)))
    box.look = lambda cfg=None, now=NOW: rommlib.shots_round(cfg or box.cfg, box.api, box.lib, now=now)
    box.held = lambda: [(s["rom_id"], box.called.get(s["file_name"], s["file_name"])) for s in mock(box.url)]
    return box


def test_a_screenshot_goes_to_the_game_played_when_it_was_taken(b):
    assert b.look() == ("ok", 0)
    b.play(0, NOW + 100, NOW + 200)
    b.play(1, NOW + 300, NOW + 400)
    one, two = b.shot(NOW + 150), b.shot(NOW + 350)
    b.shot(NOW + 50), b.shot(NOW + 250), b.shot(NOW + 450)            # ES's menus, before, between and after
    assert b.look() == ("ok", 2)
    assert set(b.held()) == {(b.ids[0], one), (b.ids[1], two)}
    assert b.look() == ("ok", 0) and len(os.listdir(b.folder)) == 5   # once each, and the box keeps them


def test_a_screenshot_of_the_players_own_game_stays(b):
    b.look()
    b.play(2, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    assert b.look() == ("ok", 0) and not b.held()


def test_a_game_played_twice_between_looks_isnt_guessed_at(b):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.play(0, NOW + 900, NOW + 1000)
    b.shot(NOW + 950)
    assert b.look() == ("ok", 0) and not b.held()
    b.play(0, NOW + 2000, NOW + 2100)                                 # and the next play is exact again
    late = b.shot(NOW + 2050)
    assert b.look() == ("ok", 1) and b.held() == [(b.ids[0], late)]


def test_the_first_play_of_a_new_game_counts(b):
    b.look()
    p = os.path.join(rommlib.ROMS_ROOT, "nes", "New.nes")
    open(p, "wb").write(b"x")
    rom = requests.get(b.url + "/api/roms", params={"limit": 4}, timeout=10).json()["items"][3]
    b.lib.mark(rom, "nes", [p])
    b.es.mem["nes"][p] = dict(next(iter(b.es.mem["nes"].values())), path=p, playcount="0", gametime="0", lastplayed="")
    b.paths.append(p)
    b.play(3, NOW + 100, NOW + 200)
    one = b.shot(NOW + 150)
    assert b.look() == ("ok", 1) and b.held() == [(rom["id"], one)]


def test_nothing_from_before_it_was_on(b):
    b.play(0, NOW - 200, NOW - 100)
    b.shot(NOW - 150)
    assert b.look() == ("ok", 0)
    b.look(dict(b.cfg, send_screenshots=False))
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    assert b.look(now=NOW + 300) == ("ok", 0) and not b.held()


def test_only_plain_pictures(b):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "clip.mkv"), b.shot(NOW + 150, "empty.png", b""), b.shot(NOW + 150, ".hidden.png")
    (b.folder / "sub.png").mkdir()
    os.symlink("/etc/passwd", b.folder / "link.png")
    ok = b.shot(NOW + 150, "Game é (1).PNG")
    assert b.look() == ("ok", 1) and b.held() == [(b.ids[0], ok)]


def test_nothing_while_a_game_runs(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    for running in ("Game", None):
        monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: running)
        assert b.look() == ("playing", 0)
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: "")
    assert b.look() == ("ok", 1)


@pytest.mark.parametrize("status", [502, 429, 401, 500])
def test_romm_failing_it_is_sent_later(b, status):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    one = b.shot(NOW + 150)
    mock(b.url, mode=status)
    assert b.look() == ("down", 0)
    mock(b.url, mode="ok")
    b.api = rommlib.Api(b.url, b.cfg["token"])
    assert b.look(now=NOW + rommlib.SHOTS_AGAIN + 1) == ("ok", 1) and b.held() == [(b.ids[0], one)]


def test_one_romm_wont_have_isnt_sent_again(b):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    mock(b.url, mode=413)
    assert b.look() == ("ok", 0)
    mock(b.url, mode="ok")
    assert b.look() == ("ok", 0) and not b.held()


def test_they_wait_for_a_token_that_may(b):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    mock(b.url, mode=403)
    assert b.look() == ("unscoped", 0)
    assert rommlib.shots_tell(b.cfg["token"]) and not rommlib.shots_tell(b.cfg["token"])
    mock(b.url, mode="ok")
    b.play(0, NOW + 300, NOW + 400)
    b.shot(NOW + 350)
    assert b.look() == ("unscoped", 0) and not b.held()               # not asked again and again, but noted
    assert b.look(dict(b.cfg, token="another")) == ("ok", 2)


def test_never_to_another_game_with_its_id(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    monkeypatch.setattr(b.api, "rom", lambda rid: {"id": rid, "fs_name": "Something else.nes"})
    assert b.look() == ("ok", 0) and not b.held()


def test_one_deleted_or_changed_before_it_was_sent_is_dropped(b):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    gone, other = b.shot(NOW + 150), b.shot(NOW + 160)
    mock(b.url, mode=503)
    assert b.look() == ("down", 0)
    mock(b.url, mode="ok")
    os.remove(b.folder / gone)
    b.shot(NOW + 5000, other, b"another picture")
    assert b.look() == ("ok", 0) and not b.held()


def _again(b, i, when):
    """The app deleted the game and downloaded it again: ES counts it from nothing."""
    b.lib.update(lambda inst: inst[str(b.ids[i])].__setitem__("when", when))
    b.es.mem["nes"][b.paths[i]].update(playcount="0", gametime="0", lastplayed="")


def test_a_game_downloaded_again_is_counted_from_nothing(b):
    b.look()
    _again(b, 0, "2027-01-15 08:00:00")
    b.play(0, NOW + 10, NOW + 310)
    b.look()                                                          # seen at 1 play, 300 s
    _again(b, 0, "2027-01-15 09:00:00")
    b.play(0, NOW + 1000, NOW + 1500)
    b.play(0, NOW + 3000, NOW + 3400)                                 # 2 plays, 900 s: not one of 600 s
    b.shot(NOW + 2900)
    assert b.look() == ("ok", 0) and not b.held()
    _again(b, 0, "2027-01-15 10:00:00")
    b.play(0, NOW + 5000, NOW + 5950)                                 # 1 play again, and it's known
    one = b.shot(NOW + 5100)
    assert b.look() == ("ok", 1) and b.held() == [(b.ids[0], one)]


def test_a_play_dealt_with_isnt_sent_again_when_its_history_comes_back(b):
    b.look()
    _again(b, 0, "2027-01-15 08:00:00")
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    assert b.look() == ("ok", 1)
    rec = b.es.mem["nes"][b.paths[0]]
    kept = dict(rec)
    rec.update(playcount="0", gametime="0", lastplayed="")            # converted: ES lists the new file bare
    b.look()
    rec.update(kept)
    assert b.look() == ("ok", 0)


def test_a_game_under_a_new_id_gets_them_there(b, monkeypatch):
    rec = dict(b.lib.snapshot()[str(b.ids[0])], when="2027-01-15 09:00:00")
    new, real = max(b.ids) + 9000, b.api.rom
    b.lib.update(lambda inst: inst.__setitem__(str(new), rec))
    monkeypatch.setattr(b.api, "rom", lambda rid: {"id": rid, "fs_name": rec["fs_name"]} if rid == new else real(rid))
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    one = b.shot(NOW + 150)
    assert b.look() == ("ok", 1) and b.held() == [(new, one)]


def test_one_that_always_fails_doesnt_hold_up_the_others(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "a.png"), b.shot(NOW + 150, "z.png")
    real, tried = b.api.screenshot_send, []

    def send(rid, name, f):
        tried.append(b.called[name])
        if b.called[name] == "a.png":
            raise rommlib.RommError("connection reset")
        return real(rid, name, f)
    monkeypatch.setattr(b.api, "screenshot_send", send)
    b.look(), b.look()
    assert b.held() == [(b.ids[0], "z.png")]
    for _ in range(5):
        b.look()
    assert tried.count("a.png") == 3                                  # then once an hour
    for h in range(1, 40):
        b.look(now=NOW + h * (rommlib.SHOTS_AGAIN + 1))
    assert tried.count("a.png") == rommlib.SHOT_TRIES and b.look() == ("ok", 0)


def test_romm_away_costs_no_tries(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    real = b.api.rom

    def away(rid):
        raise rommlib.RommError("unreachable")
    monkeypatch.setattr(b.api, "rom", away)
    for _ in range(rommlib.SHOT_TRIES + 5):
        assert b.look() == ("down", 0)
    monkeypatch.setattr(b.api, "rom", real)
    assert b.look() == ("ok", 1)


def test_switched_off_while_sending_stops_it(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "a.png"), b.shot(NOW + 150, "z.png")
    real = b.api.screenshot_send

    def send(*a):
        rommlib.save_config(dict(b.cfg, send_screenshots=False))
        return real(*a)
    monkeypatch.setattr(b.api, "screenshot_send", send)
    assert b.look() == ("off", 1) and len(b.held()) == 1
    assert not os.path.exists(rommlib.shots_state_path())


def test_the_helper_sends_them_after_plays_and_saves(b, monkeypatch):
    seen = []
    for name in ("play_sync_round", "backup_round", "shots_round"):
        monkeypatch.setattr(rommlib, name, lambda *a, n=name: seen.append(n) or ("ok", 0))
    rb_watch.Plays(threaded=False).maybe(b.cfg)
    assert seen == ["play_sync_round", "backup_round", "shots_round"]


def test_what_a_picture_is_called_in_romm(b):
    """Batocera's own name is kept, any other becomes the time it was taken; then what the picture comes to."""
    at = time.mktime((2026, 12, 22, 5, 2, 3, 0, 0, -1))

    def called(name, data=b"one"):
        p = b.folder / name
        p.write_bytes(data)
        with open(p, "rb") as f:
            got = rommlib.shot_name(name, [len(data), int(at * 1e9)], f)
            assert f.read() == data                               # still to be sent whole
        return got
    one = hashlib.sha256(b"one").hexdigest()[:16]
    taken = "screenshot-2026.12.22-05h02.03-%s" % one
    assert called("screenshot-2026.12.22-05h02.03.png") == taken + ".png"
    assert called("screenshot-all-2026.12.22-05h02.03.png") == "screenshot-all-2026.12.22-05h02.03-%s.png" % one
    for other in ("Lorem Quest (World)-261222-050203.png", "Lorem Quest - Beat it (1234).png", "0001.png", "Gäme: (1) [!].PNG",
                  "screenshot-2026.12.22-05h02.03 (copy).png", "x" * 240 + ".png"):
        assert called(other) == taken + ".png", other
    assert called("0001.jpg") == taken + ".jpg"
    assert called("0001.png", b"two") != called("0001.png", b"one")


def test_two_pictures_of_one_name_are_two_in_romm_and_one_sent_twice_is_one(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "0001.png", b"one box")
    real = b.api.screenshot_send

    def lost(*a):
        real(*a)
        raise rommlib.RommError("connection reset")               # RomM has it, its answer was lost
    monkeypatch.setattr(b.api, "screenshot_send", lost)
    assert b.look() == ("down", 0)
    monkeypatch.setattr(b.api, "screenshot_send", real)
    assert b.look() == ("ok", 1) and len(mock(b.url)) == 1
    b.play(0, NOW + 300, NOW + 400)
    os.remove(b.folder / "0001.png")
    b.shot(NOW + 350, "0001.png", b"the next one")                # an emulator that counts from 1 again
    assert b.look() == ("ok", 1) and len({x["file_name"] for x in mock(b.url)}) == 2


def test_a_game_started_while_romm_is_asked_holds_it_back(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    real, now = b.api.rom, [""]
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: now[0])
    monkeypatch.setattr(b.api, "rom", lambda rid: now.__setitem__(0, "Game") or real(rid))
    assert b.look() == ("playing", 0) and not b.held()
    monkeypatch.setattr(b.api, "rom", real)
    now[0] = ""
    assert b.look() == ("ok", 1)


def test_off_and_on_again_during_a_look_starts_anew(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150), b.shot(NOW + 160), b.shot(NOW + 170)       # (the ones still waiting stay here)
    real = b.api.screenshot_send

    def send(*a):
        rommlib.shots_forget()                                    # off, and on again before the look is done
        return real(*a)
    monkeypatch.setattr(b.api, "screenshot_send", send)
    assert b.look() == ("off", 1) and not os.path.exists(rommlib.shots_state_path())
    monkeypatch.setattr(b.api, "screenshot_send", real)
    b.play(0, NOW + 300, NOW + 400)
    b.shot(NOW + 350)
    assert b.look(now=NOW + 500) == ("ok", 0) and len(b.held()) == 1


def test_one_that_cant_be_read_now_waits(b, monkeypatch):
    """Neither as it's matched to its game nor as it's sent does a read that fails lose it."""
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "0001.png")
    shots = rommlib._OWNER["shots_round"]
    real = shots._shot_called
    monkeypatch.setattr(shots, "_shot_called", lambda *a: None)
    assert b.look() == ("down", 0)
    w, = rommlib.shots_state_load()["waiting"]
    assert "called" not in w and w["tries"] == 1 and not b.held()
    monkeypatch.setattr(shots, "_shot_called", real)
    assert b.look() == ("down", 0)                                # (not before its wait is over)
    assert b.look(now=NOW + 2 * 24 * 3600) == ("ok", 1) and len(b.held()) == 1


def test_off_and_on_again_as_a_late_name_is_kept_sends_nothing_more(b, monkeypatch):
    """The setting off and on while RomM is asked for an unnamed one's game: the look's list isn't written back."""
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "0001.png"), b.shot(NOW + 160, "0002.png")
    mock(b.url, mode=503)
    b.look()
    mock(b.url, mode="ok")
    state = rommlib.shots_state_load()
    for w in state["waiting"]:
        del w["called"]
    rommlib.shots_state_save(state)
    real = b.api.rom
    monkeypatch.setattr(b.api, "rom", lambda rid: rommlib.shots_forget() or real(rid))
    assert b.look() == ("off", 0) and not b.held() and not os.path.exists(rommlib.shots_state_path())


def test_switched_off_while_romm_is_asked_for_the_game_sends_nothing(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150)
    real = b.api.rom
    monkeypatch.setattr(b.api, "rom", lambda rid: rommlib.shots_forget() or real(rid))
    assert b.look() == ("off", 0) and not b.held()


def test_a_retry_keeps_its_name_in_another_time_zone(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "0001.png")
    real = b.api.screenshot_send

    def lost(*a):
        real(*a)
        raise rommlib.RommError("connection reset")
    monkeypatch.setattr(b.api, "screenshot_send", lost)
    assert b.look() == ("down", 0)
    monkeypatch.setattr(b.api, "screenshot_send", real)
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        assert b.look() == ("ok", 1) and len(mock(b.url)) == 1
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_name_made_late_is_kept_before_its_sent(b, monkeypatch):
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "0001.png")
    mock(b.url, mode=503)
    b.look()
    mock(b.url, mode="ok")
    state = rommlib.shots_state_load()
    del state["waiting"][0]["called"]
    rommlib.shots_state_save(state)
    on_disk = []
    monkeypatch.setattr(b.api, "screenshot_send", lambda rid, called, f: on_disk.append(
        rommlib.shots_state_load()["waiting"][0].get("called") == called))
    assert b.look() == ("ok", 1) and on_disk == [True]


@pytest.mark.parametrize("there", [True, False])
def test_one_v0_23_0_was_sending_isnt_sent_twice(b, monkeypatch, there):
    """It sent a file under its own name: when RomM has that one, it's done; else it goes under its new name."""
    b.look()
    b.play(0, NOW + 100, NOW + 200)
    b.shot(NOW + 150, "0001.png")
    mock(b.url, mode=503)
    b.look()
    mock(b.url, mode="ok")
    state = rommlib.shots_state_load()
    del state["waiting"][0]["called"]
    rommlib.shots_state_save(state)
    real, size = b.api.rom, os.path.getsize(b.folder / "0001.png")
    monkeypatch.setattr(b.api, "rom", lambda rid: dict(real(rid), user_screenshots=[
        {"file_name": "0001.png", "file_size_bytes": size if there else size + 1}]))
    assert b.look() == ("ok", 0 if there else 1) and not rommlib.shots_state_load()["waiting"]
    assert b.held() == ([] if there else [(b.ids[0], "0001.png")])
