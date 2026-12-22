"""A save made on the box goes to RomM as a new version (romm/savebackup.py)."""
import os
import time

import pytest

import rommlib
from test_restore_saves import box, mock  # noqa: F401  (the box fixture: a GBA cart, the mock RomM)

ONE, TWO = b"\x01\x02" * 16384, b"\x03\x04" * 16384


@pytest.fixture
def b(box, monkeypatch):  # noqa: F811
    """The cart installed by the app, ES idle; play() leaves a save as an emulator would."""
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: "")
    game = box.game()
    box.rid = str(box.cart["id"])
    box.lib.update(lambda inst: inst.__setitem__(box.rid, {
        "system": "gba", "fs_name": box.cart["fs_name"], "paths": [game], "files": [game]}))

    def play(data, path=None):
        path = path or box.srm
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        box.t = getattr(box, "t", time.time() - 1000) + 10
        os.utime(path, (box.t, box.t))
    box.play = play
    box.look = lambda cfg=None, **kw: rommlib.backup_round(cfg or box.cfg, box.api, box.lib, **kw)
    box.held = lambda: box.api.saves(box.cart["id"])
    box.sent = lambda: mock(box.url)["sent"]
    return box


def test_a_save_that_changed_goes_to_romm_and_the_box_keeps_its_own(b):
    b.play(ONE)
    assert b.look() == ("ok", 0) and b.sent() == 0            # the first look only notes what's there
    assert b.look() == ("ok", 0)
    b.play(TWO)
    assert b.look() == ("ok", 1)
    s, = b.held()
    assert s["emulator"] == s["core"] == "mgba" and s["slot"].startswith("Batocera ") and s["file_name"].endswith(".srm")
    assert open(b.srm, "rb").read() == TWO and rommlib.backed_up(b.cart["id"])
    assert b.look() == ("ok", 0) and b.sent() == 1            # nothing new: nothing asked
    os.utime(b.srm)                                           # written again, the same
    assert b.look() == ("ok", 0) and b.sent() == 1


def test_what_was_backed_up_comes_back(b):
    b.look()
    b.play(ONE)                                               # a game first played after the first look
    assert b.look() == ("ok", 1)
    os.remove(b.srm)
    assert b.restore() == b.srm and open(b.srm, "rb").read() == ONE
    assert b.look() == ("ok", 0) and b.sent() == 1            # RomM's own save isn't sent back to it
    assert rommlib.backup_waiting(b.lib) == 0


def test_a_save_brought_from_romm_isnt_sent_until_its_played(b):
    b.look()
    b.add(data=ONE)
    assert b.restore() == b.srm
    assert b.look() == ("ok", 0) and b.sent() == 0
    b.play(TWO)
    assert b.look() == ("ok", 1)


def test_all_of_them_when_asked(b):
    b.play(ONE)
    b.look()
    assert rommlib.backup_waiting(b.lib) == 1
    assert b.look(everything=True) == ("ok", 1)
    assert rommlib.backup_waiting(b.lib) == 0
    assert b.look(everything=True) == ("ok", 0)


@pytest.mark.parametrize("data", [b"\xff" * 32768, b"\x00" * 8192], ids=["ff", "00"])
def test_a_blank_save_is_never_sent(b, data):
    b.look()
    b.play(data)
    assert b.look() == ("ok", 0) and b.look(everything=True) == ("ok", 0)
    assert b.sent() == 0 and rommlib.backup_waiting(b.lib) == 0


def test_a_blank_playstation_card_is_told_from_one_in_use():
    card = bytearray(131072)
    card[:2] = b"MC"
    for n in range(1, 16):
        card[128 * n] = 0xA0
    assert rommlib._blank_save("psx", bytes(card))
    card[128] = 0x51
    assert not rommlib._blank_save("psx", bytes(card))


def test_a_token_that_may_not_write_saves_stops_it_and_a_new_one_sends_what_changed(b):
    b.look()
    b.play(ONE)
    mock(b.url, mode="noscope")
    assert b.look() == ("unscoped", 0) and b.look() == ("unscoped", 0) and b.sent() == 1     # not asked again and again
    assert rommlib.backup_tell("demo") and not rommlib.backup_tell("demo")        # said once, whoever found out
    mock(b.url, mode="ok")
    paired = dict(b.cfg, token="another")
    assert b.look(paired) == ("ok", 1)


def test_romm_away_it_is_sent_next_time(b):
    b.look()
    b.play(ONE)
    mock(b.url, mode="down")
    assert b.look() == ("down", 0)
    mock(b.url, mode="ok")
    assert b.look() == ("ok", 1)


@pytest.mark.parametrize("version, what", [("5.0.3", "old"), ("4.8.1", "old"), (None, "down"), ("5.1.0", "ok"), ("6.0.0", "ok")])
def test_a_romm_without_slots_is_never_sent_a_save(b, monkeypatch, version, what):
    monkeypatch.setattr(b.api, "server_version", lambda: version)
    b.look()
    b.play(ONE)
    assert b.look()[0] == what
    assert b.sent() == (1 if what == "ok" else 0)


def test_not_while_a_game_runs(b, monkeypatch):
    b.look()
    b.play(ONE)
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: "/userdata/roms/gba/x.gba")
    assert b.look() == ("playing", 0) and b.sent() == 0
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: None)
    assert b.look() == ("playing", 0) and b.sent() == 0


def test_off_nothing_is_read_and_on_again_sends_nothing_from_before(b):
    b.look()
    slot = rommlib.backup_state_load()["box"]
    b.play(ONE)
    assert b.look(dict(b.cfg, backup_saves=False)) == ("off", 0)
    assert b.look() == ("ok", 0) and b.sent() == 0
    assert rommlib.backup_state_load()["box"] == slot         # its versions stay in one slot


def test_another_emulators_save_stays_here(b, monkeypatch):
    b.look()
    b.play(ONE)
    monkeypatch.setattr(rommlib, "batocera_conf", lambda: {"gba.core": "vba-m"})
    assert b.look() == ("ok", 0) and b.sent() == 0


def test_a_new_address_still_gets_what_wasnt_sent(b):
    b.look()
    b.play(ONE)
    rommlib.backup_state_save(dict(rommlib.backup_state_load(), server="http://old-address"))
    assert b.look() == ("ok", 1)
    rommlib.backup_state_save(dict(rommlib.backup_state_load(), server="http://old-address"))
    assert b.look() == ("ok", 0) and rommlib.backup_waiting(b.lib) == 1      # sent there once; again when asked


def test_a_save_never_goes_to_another_game_under_the_same_id(b, monkeypatch):
    b.look()
    b.play(ONE)
    real = b.api.rom
    monkeypatch.setattr(b.api, "rom", lambda rid: dict(real(rid), fs_name="Another Game.zip"))   # RomM was set up anew
    assert b.look() == ("ok", 0) and b.sent() == 0
    assert b.look(everything=True) == ("ok", 0) and b.sent() == 0 and rommlib.backup_waiting(b.lib) == 1
    monkeypatch.setattr(b.api, "rom", real)
    assert b.look(everything=True) == ("ok", 1)


def test_a_game_under_a_new_id_is_backed_up_there(b):
    rec = rommlib.read_installed()[b.rid]
    b.lib.update(lambda inst: inst.__setitem__("1", dict(rec, when="2026-01-01 00:00:00", fs_name="Gone.zip")))    # RomM's id for it before
    b.lib.update(lambda inst: inst.__setitem__(b.rid, dict(rec, when="2026-02-01 00:00:00")))
    b.look()
    b.play(ONE)
    assert b.look() == ("ok", 1) and len(b.held()) == 1
    assert rommlib.backed_up(b.cart["id"]) and rommlib.backed_up(1) is None


def test_one_save_romm_fails_on_doesnt_hold_up_the_others(b, monkeypatch):
    other = os.path.join(rommlib.ROMS_ROOT, "gba", "Lorem.gba")
    open(other, "wb").write(b"x")
    b.lib.update(lambda inst: inst.__setitem__("1", {"system": "gba", "fs_name": "Lorem.gba", "paths": [other], "files": [other]}))
    b.look()
    b.play(ONE)
    b.play(TWO, os.path.join(rommlib.SAVES_ROOT, "gba", "Lorem.srm"))
    real_rom, real_send, tried = b.api.rom, b.api.save_send, []

    def send(rid, *a):
        tried.append(rid)
        if rid == 1:
            e = rommlib.RommError("HTTP 500")
            e.status = 500
            raise e
        return real_send(rid, *a)
    monkeypatch.setattr(b.api, "rom", lambda rid: {"fs_name": "Lorem.gba"} if rid == 1 else real_rom(rid))
    monkeypatch.setattr(b.api, "save_send", send)
    assert b.look() == ("down", 1) and sorted(tried) == sorted([1, b.cart["id"]])
    assert b.look() == ("down", 0) and len(tried) == 2                       # not every few minutes
    b.look(now=time.time() + rommlib.BACKUP_AGAIN + 1)
    assert len(tried) == 3


def test_switched_off_while_it_sends_the_rest_stay(b, monkeypatch):
    other = os.path.join(rommlib.ROMS_ROOT, "gba", "Lorem.gba")
    open(other, "wb").write(b"x")
    b.lib.update(lambda inst: inst.__setitem__("1", {"system": "gba", "fs_name": "Lorem.gba", "paths": [other], "files": [other]}))
    b.look()
    b.play(ONE)
    b.play(TWO, os.path.join(rommlib.SAVES_ROOT, "gba", "Lorem.srm"))
    real, tried = b.api.rom, []
    monkeypatch.setattr(b.api, "rom", lambda rid: {"fs_name": "Lorem.gba"} if rid == 1 else real(rid))

    def send(rid, *a):
        tried.append(rid)
        rommlib.save_config(dict(rommlib.load_config(), backup_saves=False))
    monkeypatch.setattr(b.api, "save_send", send)
    assert b.look() == ("off", 1) and len(tried) == 1


@pytest.mark.parametrize("first", ["backup_now", "shots_now"])
def test_pairing_again_is_asked_once_for_saves_and_screenshots(b, rb, monkeypatch, first):
    import pygame
    pygame.init()
    rommlib.save_config(dict(rommlib.load_config(), url=b.url, token="ro"), force=True)
    app = rb.App(None, headless=True)
    app.headless, said = False, []
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: done(fn()))
    monkeypatch.setattr(app, "toast", lambda m, c=None, **k: said.append(m))
    monkeypatch.setattr(rommlib, "backup_round", lambda *a, **k: ("unscoped", 0))
    monkeypatch.setattr(rommlib, "shots_round", lambda *a, **k: ("unscoped", 0))
    monkeypatch.setattr(rommlib, "backup_tell", lambda token: True)
    monkeypatch.setattr(rommlib, "shots_tell", lambda token: True)
    for look in (first, "shots_now" if first == "backup_now" else "backup_now"):
        getattr(app, look)()
    assert len(said) == 1 and "pair again" in said[0] and app.backup_unscoped and app.shots_unscoped


def test_off_and_on_again_during_a_look_starts_anew(b, monkeypatch):
    b.look()
    b.play(ONE)
    real = b.api.save_send

    def send(*a):
        rommlib.backup_forget()                               # off, and on again before the look is done
        return real(*a)
    monkeypatch.setattr(b.api, "save_send", send)
    assert b.look() == ("off", 1) and not rommlib.backup_state_load()["looked"]


@pytest.mark.parametrize("look, on", [("backup", "backup_saves"), ("shots", "send_screenshots")])
def test_switched_on_again_during_a_look_a_new_one_follows_it(b, rb, monkeypatch, look, on):
    """The look its switch asks for finds the old one busy: the old one's end starts it."""
    import pygame
    pygame.init()
    rommlib.save_config(dict(rommlib.load_config(), url=b.url, token="t", **{on: True}), force=True)
    app = rb.App(None, headless=True)
    app.headless, looks = False, []
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: done(fn()))
    monkeypatch.setattr(rommlib, look + "_round", lambda *a, **k: looks.append(1) or ("off", 0))
    getattr(app, look + "_now")()
    assert len(looks) == 2                                    # (one more, never round and round)
    app.cfg[on] = False
    getattr(app, look + "_now")()
    assert len(looks) == 3


def test_switched_off_while_romm_is_asked_for_the_game_sends_no_save(b, monkeypatch):
    b.look()
    b.play(ONE)
    real = b.api.rom
    monkeypatch.setattr(b.api, "rom", lambda rid: rommlib.backup_forget() or real(rid))
    assert b.look() == ("off", 0) and b.sent() == 0


def test_a_game_started_while_romm_is_asked_holds_the_save_back(b, monkeypatch):
    b.look()
    b.play(ONE)
    real, now = b.api.rom, [""]
    monkeypatch.setattr(rommlib, "es_running_game", lambda **kw: now[0])
    monkeypatch.setattr(b.api, "rom", lambda rid: now.__setitem__(0, "Game") or real(rid))
    assert b.look() == ("playing", 0) and b.sent() == 0
    now[0] = ""
    monkeypatch.setattr(b.api, "rom", real)
    assert b.look() == ("ok", 1)


def test_an_answer_without_a_save_doesnt_count(b, monkeypatch):
    b.look()
    b.play(ONE)
    monkeypatch.setattr(b.api, "send", lambda *a, **k: {})
    assert b.look()[1] == 0 and not rommlib.backed_up(b.cart["id"])


def test_a_backup_has_the_games_page_look_again(b, rb, monkeypatch):
    import pygame
    pygame.init()
    b.look()
    rommlib.save_config(dict(b.cfg), force=True)
    app = rb.App(None, headless=True)
    app.headless, app.api, app.library = False, b.api, b.lib
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: done(fn()))
    app.details.update({b.cart["id"]: {"user_saves": []}, 1: {}})
    app.backup_now()
    assert app.backups == 0 and len(app.details) == 2
    b.play(ONE)
    app.backup_now()
    assert app.backups == 1 and list(app.details) == [1]
    late = []
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: late.append((fn, done)))
    app.detail(b.cart)                                        # asked, and a save goes before the answer is in
    fn, keep = late.pop()
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: done(fn()))
    b.play(TWO)
    real = b.api.save_send
    monkeypatch.setattr(b.api, "save_send", lambda *a: rommlib.backup_forget() or real(*a))      # (switched off and on, too)
    app.backup_now()
    keep(fn())
    assert app.backups == 2 and b.cart["id"] not in app.details and not app.detail_busy


def test_a_full_disk_sends_nothing(b, monkeypatch):
    b.look()
    b.play(ONE)

    def full(state):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib, "backup_state_save", full)
    assert b.look() == ("down", 0) and b.look() == ("down", 0) and b.sent() == 0


def test_a_save_from_an_earlier_copy_waits_until_its_played(b):
    rommlib.backup_state_save(dict(rommlib.backup_state_load(), looked=True, server=b.cfg["url"]))
    b.play(ONE)
    b.lib.update(lambda inst: inst[b.rid].update(when=time.strftime("%Y-%m-%d %H:%M:%S")))    # downloaded again just now
    assert b.look() == ("ok", 0) and b.sent() == 0
    b.play(TWO)
    assert b.look() == ("ok", 1)


def test_a_refused_token_is_left_alone_for_a_while(b, monkeypatch):
    b.look()
    b.play(ONE)
    tried = []

    def send(*a):
        tried.append(1)
        e = rommlib.AuthRejected("HTTP 401")
        e.status = 401
        raise e
    monkeypatch.setattr(b.api, "save_send", send)
    assert b.look() == ("down", 0) and b.look() == ("down", 0) and tried == [1]


def test_an_answer_that_isnt_what_was_sent_doesnt_count(b, monkeypatch):
    monkeypatch.setattr(b.api, "send", lambda *a, **kw: {"id": 1, "content_hash": "0" * 32})
    b.look()
    b.play(ONE)
    assert b.look() == ("down", 0) and rommlib.backed_up(b.cart["id"]) is None


def test_a_long_name_leaves_room_for_romms_time():
    name = rommlib._backup_name("/x/" + "é" * 125 + ".srm")
    assert name.endswith(".srm") and len(name.encode()) <= 204


def test_the_helper_tells_the_plays_before_the_saves(b, monkeypatch):
    import rb_watch
    seen = []
    monkeypatch.setattr(rommlib, "play_sync_round", lambda *a: seen.append("plays") or ("ok", 0))
    monkeypatch.setattr(rommlib, "backup_round", lambda *a: seen.append("saves") or ("ok", 0))
    rb_watch.Plays(threaded=False).maybe(b.cfg)
    assert seen == ["plays", "saves"]
    rb_watch.Plays(threaded=False).maybe(dict(b.cfg, play_sync=False, backup_saves=False, send_screenshots=False))
    assert seen == ["plays", "saves"]
