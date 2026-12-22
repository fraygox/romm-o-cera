"""What was played on the box, told to RomM (romm/plays.py; Settings: Tell RomM what I play):
ES's play time of the app's games against the last look, one session per game that grew."""
import os
import time

import pytest
import requests

import rommlib
from test_remote_install import app, mock, romm  # noqa: F401  (fixtures)


def plays(url, **body):
    return requests.post(url + "/mock/plays", json=body, timeout=10).json()


@pytest.fixture
def box(isolated, fake_es, fast_mock_url):
    """Two of RomM's games put on the box by the app (and one put there by hand), ES listing all
    three with some earlier play, and RomM keeping no sessions yet."""
    url = fast_mock_url
    mock(url, "reset")
    plays(url, reset=True)
    rommlib._PLAY.clear()
    rommlib._PLAY.clear()
    roms = requests.get(url + "/api/roms", params={"limit": 3}, timeout=10).json()["items"][:3]
    sysdir = os.path.join(rommlib.ROMS_ROOT, "nes")
    os.makedirs(sysdir)
    lib = rommlib.Library()
    paths = []
    for i, r in enumerate(roms):
        p = os.path.join(sysdir, "Game %d.nes" % i)
        open(p, "wb").write(b"x")
        paths.append(p)
        if i < 2:
            lib.mark(r, "nes", [p])                     # the third is the player's own
    es = fake_es({"nes": {".nes"}})
    for p in paths:
        es.mem["nes"][p].update(playcount="4", gametime="7200", lastplayed="20250101T100000")
    cfg = dict(rommlib.DEFAULT_CONFIG, url=url, token="rmm_test")

    class Box:
        pass
    b = Box()
    b.url, b.lib, b.es, b.cfg, b.paths, b.ids = url, lib, es, cfg, paths, [r["id"] for r in roms]
    b.api = rommlib.Api(url, cfg["token"])
    b.look = lambda cfg=None, api=None: rommlib.play_sync_round(cfg or b.cfg, api or b.api, lib)

    def play(i, seconds, at="20250102T203000"):
        rec = es.mem["nes"][paths[i]]
        rec.update(playcount=str(int(rec["playcount"]) + 1), gametime=str(int(rec["gametime"]) + seconds), lastplayed=at)
    b.play = play
    b.sessions = lambda: plays(url)["sessions"]
    return b


def test_the_first_look_only_sets_where_each_game_starts(box):
    assert box.look() == ("ok", 0)
    assert box.sessions() == []                                    # years of earlier play: never one made-up session
    games = rommlib.play_state_load()["games"]
    assert set(games) == {str(i) for i in box.ids[:2]}              # the app's games only
    assert games[str(box.ids[0])] == {"playcount": 4, "gametime": 7200}


def test_a_play_is_sent_once_with_its_time_and_romm_last_played(box):
    box.look()
    box.play(0, 1800, at="20250102T203000")
    assert box.look() == ("ok", 1)
    (s,) = box.sessions()
    end = time.mktime(time.strptime("20250102T203000", "%Y%m%dT%H%M%S"))
    assert s["rom_id"] == box.ids[0] and s["duration_ms"] == 1800 * 1000
    assert s["end_time"] == rommlib.play_session(1, "20250102T203000", 0)["end_time"]     # ES's lastplayed: the end
    assert s["start_time"] == rommlib.play_session(1, "", 0, now=end - 1800)["start_time"]
    assert [p["rom_id"] for p in plays(box.url)["played"]] == [box.ids[0]]
    assert box.look() == ("ok", 0) and len(box.sessions()) == 1                # a second look sends nothing


def test_two_games_played_and_one_played_again(box):
    box.look()
    box.play(0, 600)
    box.play(1, 900, at="20250103T090000")
    assert box.look() == ("ok", 2)
    box.play(0, 300, at="20250104T090000")
    assert box.look() == ("ok", 1)
    got = sorted((s["rom_id"], s["duration_ms"]) for s in box.sessions())
    assert got == sorted([(box.ids[0], 600000), (box.ids[1], 900000), (box.ids[0], 300000)])


def test_romm_down_keeps_the_play_for_the_next_look(box):
    box.look()
    box.play(0, 600)
    plays(box.url, mode="down")
    assert box.look() == ("down", 0)
    assert rommlib.play_state_load()["games"][str(box.ids[0])]["gametime"] == 7200    # not taken as sent
    box.play(0, 60, at="20250102T210000")
    plays(box.url, mode="ok")
    assert box.look() == ("ok", 2)
    # the first as it was first sent (RomM may have it: its answer never came), then the second
    assert sorted(s["duration_ms"] for s in box.sessions()) == [60000, 600000]


def test_a_session_romm_has_already_counts_as_sent(box):
    box.look()
    box.play(0, 600)
    s = rommlib.play_session(box.ids[0], "20250102T203000", 600)
    box.api.play_sessions_send(None, [s])                         # (sent before, the answer lost)
    assert box.look() == ("ok", 1) and len(box.sessions()) == 1
    assert box.look() == ("ok", 0)


def test_unreachable_romm_is_quiet(box, monkeypatch):
    box.look()
    box.play(0, 600)
    away = rommlib.Api(box.url, "rmm_test")

    def refused(*a, **k):
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(away.s, "request", refused)
    assert box.look(api=away) == ("down", 0)
    assert box.look() == ("ok", 1)


def test_a_romm_without_play_sessions_sends_nothing_later_either(box):
    box.look()
    box.play(0, 600)
    plays(box.url, mode="old")
    assert box.look() == ("old", 0)
    plays(box.url, mode="ok")
    assert box.look() == ("ok", 0) and box.sessions() == []        # no lump once RomM takes them


def test_a_token_without_the_scope_turns_it_off_quietly_until_paired_again(box):
    flow = rommlib.device_pair_start(box.url, "box-1", "Batocera")
    mock(box.url, "approve", user_code=flow["user_code"], without=["roms.user.write"])     # an older pairing
    old = rommlib.device_pair_poll(box.url, flow["device_code"])
    cfg = dict(box.cfg, token=old["token"], device_id=old["device_id"])
    api = rommlib.Api(box.url, old["token"])
    assert box.look(cfg, api) == ("ok", 0)
    box.play(0, 600)
    assert box.look(cfg, api) == ("unscoped", 0)
    calls = len(box.es.calls)
    box.play(0, 600)
    assert box.look(cfg, api) == ("unscoped", 0) and box.sessions() == []
    assert len(box.es.calls) == calls                              # not even ES is asked
    flow = rommlib.device_pair_start(box.url, "box-1", "Batocera")     # paired again: the new pairing asks for it
    mock(box.url, "approve", user_code=flow["user_code"])
    new = rommlib.device_pair_poll(box.url, flow["device_code"])
    assert "roms.user.write" in new["scopes"] and "roms.user.write" in rommlib.DEVICE_SCOPES
    cfg = dict(cfg, token=new["token"])
    api = rommlib.Api(box.url, new["token"])
    assert box.look(cfg, api) == ("ok", 0)                          # from here on
    box.play(1, 300)
    assert box.look(cfg, api) == ("ok", 1)
    (s,) = box.sessions()
    assert s["rom_id"] == box.ids[1] and s["device_id"] == new["device_id"]


def test_a_plain_token_romm_refuses_is_also_quiet(box):
    box.look()
    box.play(0, 600)
    plays(box.url, mode="noscope")
    assert box.look() == ("unscoped", 0) and box.look() == ("unscoped", 0)


def test_with_the_setting_off_nothing_is_sent_and_nothing_from_then_later(box):
    box.look()
    off = dict(box.cfg, play_sync=False)
    box.play(0, 600)
    assert box.look(off) == ("off", 0)
    assert not os.path.exists(rommlib.play_state_path())
    assert box.look() == ("ok", 0)                                  # on again: where it starts from
    assert box.sessions() == []


def test_a_game_not_put_there_by_the_app_is_left_out(box):
    box.look()
    box.play(2, 600)
    assert box.look() == ("ok", 0) and box.sessions() == []


def test_nothing_while_a_game_runs(box):
    box.look()
    box.play(0, 600)
    box.es.running = box.paths[1]
    before = open(rommlib.play_state_path()).read()
    assert box.look() == ("playing", 0)
    assert box.sessions() == [] and open(rommlib.play_state_path()).read() == before
    box.es.running = None
    assert box.look() == ("ok", 1)


def test_another_romm_starts_over(box):
    box.look()
    st = rommlib.play_state_load()
    st["server"] = "http://elsewhere"
    rommlib.play_state_save(st)
    box.play(0, 600)
    assert box.look() == ("ok", 0)                                  # its rom ids meant other games


def test_the_helper_looks_only_when_a_gamelist_changed(box, monkeypatch):
    import rb_watch
    seen = []
    monkeypatch.setattr(rommlib, "play_sync_round", lambda cfg, api, lib: seen.append(1) or ("ok", 0))
    clock = [1000.0]
    monkeypatch.setattr(rb_watch.time, "monotonic", lambda: clock[0])
    p = rb_watch.Plays(threaded=False)
    gl = os.path.join(rommlib.ROMS_ROOT, "nes", "gamelist.xml")
    open(gl, "w").write("<gameList/>")
    p.maybe(box.cfg)
    assert seen == [1]
    open(gl, "w").write("<gameList><game/></gameList>")
    clock[0] += 10
    p.maybe(box.cfg)
    assert seen == [1]                                              # changed, but not again so soon
    clock[0] += rommlib.PLAY_SYNC_GAP
    p.maybe(box.cfg)
    assert seen == [1, 1]
    clock[0] += rommlib.PLAY_SYNC_GAP + 1
    p.maybe(box.cfg)
    assert seen == [1, 1]                                           # nothing changed: nothing asked
    p.maybe(dict(box.cfg, play_sync=False, backup_saves=False, send_screenshots=False))
    clock[0] += rommlib.PLAY_SYNC_GAP + 1
    p.maybe(box.cfg)
    assert seen == [1, 1, 1]                                        # on again: a look


def test_the_helper_sends_a_play_after_the_game_ends(box):
    import rb_watch
    box.look()
    box.play(0, 600)
    p = rb_watch.Plays(threaded=False)
    p.maybe(box.cfg)
    assert len(box.sessions()) == 1


def test_settings_says_to_pair_again_when_romm_refused(app, rb):     # noqa: F811
    def sub():
        return next(it for it in rb.SettingsScreen(app).items() if it[0] == "playsync")[3]
    assert "Pair again" not in sub()
    app.play_unscoped = True
    assert sub() == "Pair again by scanning a code to turn this on"
    app.cfg["play_sync"] = False
    assert "Pair again" not in sub()


def test_disc_set_one_play_is_sent_once_per_disc(isolated, fake_es, fast_mock_url):
    url = fast_mock_url
    plays(url, reset=True)
    rommlib._PLAY.clear()
    roms = requests.get(url + "/api/roms", params={"limit": 2}, timeout=10).json()["items"][:2]
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx"); os.makedirs(sysdir)
    d1, d2, m3u = (os.path.join(sysdir, n) for n in ("G (Disc 1).chd", "G (Disc 2).chd", "G.m3u"))
    for p in (d1, d2):
        open(p, "wb").write(b"x")
    open(m3u, "w").write("G (Disc 1).chd\nG (Disc 2).chd\n")
    lib = rommlib.Library()
    lib.mark(roms[0], "psx", [d1, m3u])       # as Downloader._finish_group leaves a set: every disc holds the playlist
    lib.mark(roms[1], "psx", [d2, m3u])
    es = fake_es({"psx": {".chd", ".m3u"}})
    es.mem["psx"][m3u].update(playcount="1", gametime="100", lastplayed="20250101T100000")
    cfg = dict(rommlib.DEFAULT_CONFIG, url=url, token="rmm_test")
    api = rommlib.Api(url, "rmm_test")
    assert rommlib.play_sync_round(cfg, api, lib)[0] == "ok"
    es.mem["psx"][m3u].update(playcount="2", gametime="3700", lastplayed="20250102T100000")
    got = rommlib.play_sync_round(cfg, api, lib)
    sess = plays(url)["sessions"]
    print(got, [(s["rom_id"], s["duration_ms"]) for s in sess])
    assert len(sess) == 1, "one hour of the set was sent as %d sessions" % len(sess)


def test_turning_off_during_a_look_keeps_the_state(box, monkeypatch):
    box.look()
    real = box.api.play_sessions_send
    box.play(0, 600)

    def send(did, s):
        rommlib.save_config(dict(box.cfg, play_sync=False))      # Settings: switched off while the look
        rommlib.play_forget()                                    # waits on RomM
        return real(did, s)
    monkeypatch.setattr(box.api, "play_sessions_send", send)
    box.look()
    assert not os.path.exists(rommlib.play_state_path()), "what was seen survived the switch off"


def test_usage_carried_after_a_look_is_sent_as_one_bogus_session(box):
    """rb_finalize after a CHD conversion: ES lists the new file bare (gametime 0) after its
    reload, then set_meta carries the old file's play history over (merge_usage)."""
    box.look()                                                  # baseline 7200
    es = box.es
    es.mem["nes"][box.paths[0]].update(playcount="0", gametime="0", lastplayed="")   # reloaded: the new file, bare
    assert box.look() == ("ok", 0)
    es.mem["nes"][box.paths[0]].update(playcount="4", gametime="7200", lastplayed="20250101T100000")  # carried
    assert box.look() == ("ok", 0) and not box.sessions()


def test_a_game_downloaded_again_counts_from_where_it_fell_to(box):
    """Its play time in ES starts over: believed once it has stayed low (PLAY_DROP_AFTER)."""
    box.look()
    es, p, t = box.es, box.paths[0], time.time()
    es.mem["nes"][p].update(playcount="0", gametime="0", lastplayed="")
    assert rommlib.play_sync_round(box.cfg, box.api, box.lib, now=t) == ("ok", 0)
    es.mem["nes"][p].update(playcount="1", gametime="600", lastplayed="20250103T100000")
    assert rommlib.play_sync_round(box.cfg, box.api, box.lib, now=t + 60) == ("ok", 0)        # not believed yet
    assert rommlib.play_sync_round(box.cfg, box.api, box.lib, now=t + rommlib.PLAY_DROP_AFTER + 1) == ("ok", 1)
    assert [s["duration_ms"] for s in box.sessions()] == [600000]


def test_an_answer_that_never_came_is_asked_for_again_unchanged(box, monkeypatch):
    """RomM took the session but the answer was lost; more play before the next look. The first
    session goes again as it was (RomM: duplicate), the new play as its own."""
    box.look()
    box.play(0, 600)
    real = box.api.play_sessions_send

    def lost(did, s):
        real(did, s)
        raise rommlib.RommError("timed out")
    monkeypatch.setattr(box.api, "play_sessions_send", lost)
    assert box.look() == ("down", 0)
    monkeypatch.setattr(box.api, "play_sessions_send", real)
    box.play(0, 300, at="20250105T120000")
    assert box.look()[0] == "ok"
    assert sorted(s["duration_ms"] for s in box.sessions()) == [300000, 600000]
