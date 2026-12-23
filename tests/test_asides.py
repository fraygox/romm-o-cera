"""What a button saves is written by a thread of its own, in the order asked for (rbui/aside.py), and what the
conversion worker publishes is read off the UI thread, only what changed of it (rbui/convs.py)."""
import json
import os
import threading
import time

import pytest

import rommlib
from test_activity import _convs, _job
from test_smooth import app, until  # noqa: F401  (a fixture)


def pump(app):
    """What the main loop does with what threads post."""
    with app.lock:
        fns, app.events_from_threads = app.events_from_threads, []
    for fn in fns:
        fn()


def settled(app, ok, seconds=5):
    return until(lambda: pump(app) or ok(), seconds)


@pytest.fixture
def slow(monkeypatch):
    """A card that holds every write up till go is set."""
    go, real, me = threading.Event(), os.fsync, threading.main_thread()

    def fsync(fd):
        assert threading.current_thread() is not me or go.is_set(), "the UI thread waits for the card"
        go.wait(10)
        return real(fd)
    monkeypatch.setattr(os, "fsync", fsync)
    yield go
    go.set()


# ---- rbui/aside.py

def test_asides_are_done_in_order_off_the_ui_thread_and_answer_on_it(app):
    app.live, did, said = True, [], []
    for i in range(20):
        app.aside(lambda i=i: did.append((i, threading.current_thread() is threading.main_thread())) or i, said.append)
    assert not said                                             # (nothing on the UI thread but by the main loop)
    assert settled(app, lambda: len(said) == 20) and said == list(range(20)) and did == [(i, False) for i in range(20)]


def test_settle_does_what_is_left_and_waits_for_the_one_under_way(app):
    app.live, go, began, did = True, threading.Event(), threading.Event(), []
    app.aside(lambda: (began.set(), go.wait(5), did.append("a")))
    app.aside(lambda: did.append("b"))
    assert began.wait(5)
    threading.Timer(0.05, go.set).start()
    app.asides.settle()
    assert did == ["a", "b"]


def test_one_that_fails_is_said_and_the_next_goes_on(app):
    app.live, said, did = True, [], []

    def bad():
        raise OSError(28, "No space left on device")
    app.aside(bad, None, said.append)
    app.aside(bad)
    app.aside(lambda: did.append(1))
    assert settled(app, lambda: did and said) and said[0].errno == 28


# ---- what goes that way

def test_keeping_a_collection_never_waits_for_the_card_and_ends_as_last_asked(app, slow):
    app.live, app.status = True, "Online"
    it = {"param": "collection_id", "id": 5, "full": "Lorem", "rom_ids": [1, 2]}
    key = rommlib.tracked_key("collection_id", 5)
    for on in (True, False, True):
        app.keep_collection(it, on)
        assert (app.kept(it) is not None) is on                 # said at once
    assert rommlib.tracked_load() == {}
    slow.set()
    assert settled(app, lambda: not app.track_unsaved and not app.asides.todo)
    app.asides.settle()
    pump(app)
    assert rommlib.tracked_load()[key]["seen"] == [1, 2] and app.kept(it)["seen"] == [1, 2]


def test_a_later_change_isnt_undone_by_the_write_of_the_one_before(app, monkeypatch):
    """The records a write read are taken over only when nothing was changed here since."""
    app.live = True
    a, b = ({"param": "collection_id", "id": i, "full": "C%d" % i, "rom_ids": [1]} for i in (1, 2))
    app.keep_collection(a)
    app.asides.settle()                                         # written; its answer isn't in yet
    app.track_save(lambda recs: rommlib.tracked_seen(recs[rommlib.tracked_key("collection_id", 1)], [7]), lambda e: None)
    app.keep_collection(b)
    pump(app)
    assert app.kept(a)["seen"] == [1, 7] and app.kept(b)
    app.asides.settle()
    pump(app)
    assert app.kept(a)["seen"] == [1, 7] and set(rommlib.tracked_load()) == set(app.tracked)


def test_closing_the_app_puts_what_was_asked_for_on_disk_first(app, monkeypatch):
    app.live = True
    it = {"param": "collection_id", "id": 5, "full": "Lorem", "rom_ids": [1]}
    hold = threading.Event()
    app.aside(lambda: hold.wait(5))
    app.keep_collection(it)
    app.save_music_sources(dict(app.music_sources(), games=[3]))
    threading.Timer(0.05, hold.set).start()
    app.on_exit()
    assert rommlib.tracked_load() and rommlib.load_music_sources()["games"] == [3]


def test_a_collection_kept_on_a_full_disk_is_said_and_saved_later(app, monkeypatch):
    app.live, said = True, []
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    real = rommlib.tracked_save

    def full(records):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib._tracked, "tracked_save", full)
    it = {"param": "collection_id", "id": 5, "full": "Lorem", "rom_ids": [1]}
    app.keep_collection(it)
    assert settled(app, lambda: said) and "Couldn't save" in said[0] and app.kept(it) and len(app.track_unsaved) == 1
    monkeypatch.setattr(rommlib._tracked, "tracked_save", real)
    app.track_tick(now=app.track_retry + 1)
    assert settled(app, lambda: not app.track_unsaved) and rommlib.tracked_load()


def test_the_menu_musics_choice_is_known_at_once_and_a_failed_save_is_said(app, slow, monkeypatch):
    app.live, said = True, []
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    sel = app.music_sources()
    sel["games"].append(9)
    app.save_music_sources(sel)
    assert app.music_sources()["games"] == [9]
    sel["games"].append(10)                                     # (the screen's own copy, changed in place)
    assert app.music_sources()["games"] == [9]
    slow.set()
    app.asides.settle()
    assert rommlib.load_music_sources()["games"] == [9]

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib._music._core, "atomic_write_json", full)
    app.save_music_sources(sel)
    assert settled(app, lambda: said) and "couldn't be saved" in said[0]
    assert app.music_sources()["games"] == [9]                  # as it is on disk


@pytest.mark.parametrize("key,look", [("send_screenshots", "shots_round"), ("backup_saves", "backup_round"),
                                      ("play_sync", "play_sync_round")])
def test_switched_off_and_on_what_was_seen_is_forgotten_before_the_new_look(app, monkeypatch, key, look):
    app.live, app.headless, did, hold = True, False, [], threading.Event()
    app.api.base = "http://127.0.0.1:9"
    forget = {"send_screenshots": "shots_forget", "backup_saves": "backup_forget", "play_sync": "play_forget"}[key]
    monkeypatch.setattr(rommlib, forget, lambda: did.append("forget"))
    for n in ("shots_round", "backup_round"):
        monkeypatch.setattr(rommlib, n, lambda *a, _n=n, **k: did.append(_n) or ("ok", 0))
    monkeypatch.setattr(rommlib, "play_sync_round", lambda *a, **k: did.append("play_sync_round") or ("ok", 0))
    from rbui.screens.settings import SettingsScreen
    applied = next(v[key] for v in vars(SettingsScreen).values() if isinstance(v, dict) and key in v and callable(v[key]))
    app.aside(lambda: hold.wait(5))                             # (a slow card is still at something else)
    for on in (False, True):
        app.cfg[key] = on
        applied(None, app)
    time.sleep(0.05)
    assert did == []
    hold.set()
    assert until(lambda: look in did) and did.index("forget") < did.index(look)


def test_a_texts_place_is_kept_and_read_back_off_the_ui_thread(app, rb, slow, monkeypatch):
    app.live = True
    lines = ["line %d" % i for i in range(500)]
    scr = rb.ReaderScreen(app, "Guide", key="k", load=lambda: lines)
    assert settled(app, lambda: scr.placed)
    scr.top = 120
    scr.leave()
    again = rb.ReaderScreen(app, "Guide", key="k", load=lambda: lines)
    slow.set()
    assert settled(app, lambda: again.placed) and again.top == 120


# ---- rbui/convs.py

def test_the_reader_says_what_conversions_state_says_and_reads_a_task_once(isolated, monkeypatch):
    import builtins
    from rbui.convs import Reader
    names = _convs(queued=5)
    r, d = Reader(), rommlib.CHD_QUEUE_DIR
    assert r.state() == rommlib.conversions_state()
    opened, real = [], open
    with monkeypatch.context() as m:
        m.setattr(builtins, "open", lambda p, *a, **k: opened.append(str(p)) or real(p, *a, **k))
        assert r.state()["queue"]
    assert not [p for p in opened if p.startswith(d) or p == rommlib.chd_results_path()]
    os.remove(os.path.join(d, names[2]))
    os.replace(os.path.join(d, names[4]), os.path.join(d, "0000-" + names[4]))
    rommlib.atomic_write_json(os.path.join(d, names[3]), {"mode": "cso", "sources": []})
    real(os.path.join(d, "9-half.json"), "w").write('{"mode"')
    with real(rommlib.chd_results_path(), "a") as f:
        f.write(json.dumps({"task": "0-b.json", "result": "failed"}) + "\n")
    assert r.state() == rommlib.conversions_state()
    os.remove(rommlib.chd_results_path())
    assert r.state() == rommlib.conversions_state()


def test_a_reading_begun_before_a_change_here_is_never_shown(app, monkeypatch):
    app.live = True
    go, began, n = threading.Event(), threading.Event(), [0]
    real = app.convs.read

    def read():
        n[0] += 1
        got = real()
        if n[0] == 1:
            began.set()
            go.wait(5)
        return got
    monkeypatch.setattr(app.convs, "read", read)
    names = _convs(queued=1)
    app.convs.now()
    assert began.wait(5)
    os.remove(os.path.join(rommlib.CHD_QUEUE_DIR, names[1]))
    app.convs.again()
    go.set()
    assert until(lambda: app.convs.known) and [r["name"] for r in app.convs.seen.rows if r["kind"] != "ok"] == [names[0]]


def test_pause_pressed_twice_on_a_slow_card_ends_as_pressed_last(app, rb, slow, monkeypatch):
    app.live = True
    monkeypatch.setattr(app, "spawn_helper", lambda *a: True)
    _convs()
    app.push(rb.DownloadsScreen(app))
    scr = app.stack[-1]
    assert until(lambda: app.draw() or scr.focus == "panel")    # (the running conversion's tab, once it's known)
    scr.toggle_hold()
    assert scr.held and not rommlib.conversions_held()
    app.draw()
    scr.toggle_hold()
    assert not scr.held
    scr.toggle_hold()
    slow.set()
    for _ in range(20):
        app.draw()
        pump(app)
        assert scr.held                                         # never back to what's on disk meanwhile
        time.sleep(0.005)
    app.asides.settle()
    assert settled(app, lambda: app.convs.holding is None) and rommlib.conversions_held()


def test_taking_a_task_out_never_waits_for_the_card(app, rb, monkeypatch):
    app.live, said = True, []
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    names = _convs(queued=2)
    scr = rb.ConversionsScreen(app)
    app.push(scr)
    assert until(lambda: app.draw() or len(scr.rows) == 4)
    hold = threading.Event()
    app.aside(lambda: hold.wait(5))
    scr.menu(scr.rows[1])
    app.modal.entries[1][2]()                                   # Remove from the queue
    assert os.path.exists(os.path.join(rommlib.CHD_QUEUE_DIR, names[1])) and not said
    assert [r["name"] for r in scr.rows][:2] == [names[0], names[2]]       # gone from the list at once
    hold.set()
    assert settled(app, lambda: said) and "Removed" in said[0]
    assert until(lambda: app.draw() or [r["name"] for r in scr.rows][:2] == [names[0], names[2]])


def test_several_taken_out_or_moved_in_a_row_on_a_slow_card_all_go(app, rb, monkeypatch):
    """The row pressed is gone (or first) at the next press, though nothing is on disk yet, and no reading undoes it."""
    app.live, said = True, []
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    names = _convs(queued=5)
    app.push(rb.DownloadsScreen(app))
    scr = app.stack[-1]
    assert until(lambda: app.draw() or len(scr.queued()) == 5)
    hold = threading.Event()
    app.aside(lambda: hold.wait(5))
    app.looker.later(lambda: hold.wait(5))                      # (and another look is stuck on a sleeping drive)
    for _ in range(3):
        scr.take_out(scr.queued()[0])
        app.draw()
    scr.queue_first(scr.queued()[1])
    for _ in range(20):
        app.convs.asked = -1e9                                  # (read again and again meanwhile)
        app.draw()
        assert [r["name"] for r in scr.queued()] == [names[5], names[4]] and scr.running()
        time.sleep(0.005)
    hold.set()
    assert settled(app, lambda: len(said) == 3) and all("Taken out" in m for m in said)
    assert until(lambda: app.draw() or [r["name"] for r in scr.queued()] == ["0000000000000-" + names[5], names[4]])
    assert settled(app, lambda: not app.convs.moves)


def test_a_task_moved_to_the_front_is_taken_out_under_its_new_name(app, rb, monkeypatch):
    """PR #24: Convert next renames the task's file, so a Take out pressed before that was read again looked for the old
    name, left it in the queue and said it was converting."""
    app.live, said = True, []
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    names = _convs(queued=3)
    app.push(rb.DownloadsScreen(app))
    scr = app.stack[-1]
    assert until(lambda: app.draw() or len(scr.queued()) == 3)
    hold = threading.Event()
    app.aside(lambda: hold.wait(5))
    scr.queue_first(scr.queued()[2])
    assert scr.queued()[0]["name"] == names[3]
    scr.take_out(scr.queued()[0])
    assert [r["name"] for r in scr.queued()] == names[1:3]
    hold.set()
    assert settled(app, lambda: said) and "Taken out" in said[0] and len(said) == 1
    assert sorted(os.listdir(rommlib.CHD_QUEUE_DIR)) == sorted(names[:3])
    assert until(lambda: app.draw() or [r["name"] for r in scr.queued()] == names[1:3])


def test_an_answer_asked_for_ahead_never_waits_for_the_disk_when_its_drawn(monkeypatch):
    from rbui.look import Looker
    k, me = Looker(), threading.main_thread()

    def fn():
        assert threading.current_thread() is not me
        return 7
    k.warm("free", fn)
    assert until(lambda: "free" in k.known) and k.get("free", fn) == 7


def test_a_thread_that_cant_start_is_tried_again_at_the_next_look(monkeypatch):
    from rbui.look import Looker
    k, real, no = Looker(), threading.Thread.start, [1]

    def start(self):
        if no and self.name == "look":
            no.pop()
            raise RuntimeError("can't start new thread")
        return real(self)
    monkeypatch.setattr(threading.Thread, "start", start)
    k.warm("a", lambda: 1)
    assert k.thread is None
    k.warm("b", lambda: 2)
    assert until(lambda: k.known.get("a", [0])[0] == 1 and k.known.get("b", [0])[0] == 2)


def test_a_task_renamed_while_the_queue_is_read_is_never_missing(app, monkeypatch):
    """Seen on a slow machine: its old name was listed, then its file had the new one, and it was gone from the list."""
    app.live = True
    names = _convs(queued=6)
    assert until(lambda: len([r for r in app.convs.now().rows if r["kind"] == "queued"]) == 6)
    last = [e.name for e in os.scandir(rommlib.CHD_QUEUE_DIR) if e.name in names[1:]][-1]       # (looked at after the wait)
    began, hold, seen, real = threading.Event(), threading.Event(), [], type(app.convs.reader).stamp

    def slow(st):
        if threading.current_thread().name == "look" and not began.is_set():
            began.set()
            hold.set()                                          # (the rename is written now)
            time.sleep(0.15)
        return real(st)
    monkeypatch.setattr(type(app.convs.reader), "stamp", staticmethod(slow))
    app.aside(lambda: hold.wait(5))
    app.convs.first(last, lambda ok: None)                      # asked for, not written yet; the queue is read again
    app.convs.now()
    assert began.wait(5)
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        seen.append(len([r for r in app.convs.now().rows if r["kind"] == "queued"]))
        time.sleep(0.002)
    assert set(seen) == {6} and app.convs.now().rows[1]["name"] in (last, "0000000000000-" + last)


def test_a_task_renamed_while_the_highlight_is_worked_out_keeps_it(app, rb, monkeypatch):
    """Seen on a slow machine: the new name came in (another thread) between "which game was it on" and "where is it now"."""
    app.live = True
    names = _convs(queued=3)
    app.push(rb.ConversionsScreen(app))
    scr = app.stack[-1]
    assert until(lambda: app.draw() or len(scr.rows) >= 4 and [r["name"] for r in scr.rows[:4]] == names)
    scr.sel = 3
    hold, wrote, real, now = threading.Event(), threading.Event(), rommlib.queue_task_first, app.convs.name_now
    app.aside(lambda: hold.wait(5))

    def first(name):
        ok = real(name)
        wrote.set()
        return ok

    def name_now(name):
        got = now(name)
        if threading.current_thread() is threading.main_thread() and not hold.is_set():
            hold.set()                                          # the write is done right after this first look at a name
            assert wrote.wait(5)
        return got
    monkeypatch.setattr(rommlib, "queue_task_first", first)
    app.convs.first(names[3], lambda ok: None)
    monkeypatch.setattr(app.convs, "name_now", name_now)
    app.draw()
    assert wrote.is_set() and scr.sel == 1 and now(scr.rows[1]["name"]) == "0000000000000-" + names[3]


def test_a_tasks_new_name_is_known_by_the_time_its_file_has_it(app, rb, monkeypatch):
    """Seen on a slow machine: the list read between the two took it for another task, and the highlight left it. It's
    known as soon as it's asked for, and forgotten if the task had gone."""
    app.live, known, real = True, [], rommlib.queue_task_first
    names = _convs(queued=2)

    def first(name):
        ok = real(name)
        known.append(app.convs.name_now(name))
        return ok
    monkeypatch.setattr(rommlib, "queue_task_first", first)
    app.convs.first(names[2], lambda ok: None)
    assert app.convs.name_now(names[2]) == "0000000000000-" + names[2]
    assert until(lambda: known) and known == ["0000000000000-" + names[2]]
    monkeypatch.setattr(rommlib, "queue_task_first", lambda name: False)         # gone meanwhile: it has no new name
    done = []
    app.convs.first(names[1], done.append)
    assert settled(app, lambda: done) and done == [False] and app.convs.name_now(names[1]) == names[1]


@pytest.mark.parametrize("which", ["DownloadsScreen", "ConversionsScreen"])
def test_the_focus_stays_on_its_game_when_another_conversion_is_done(app, rb, which):
    """The list moved up as the running one finished, and Take out took the game below out."""
    app.live = True
    names = _convs(queued=3)
    app.push(getattr(rb, which)(app))
    scr, panel = app.stack[-1], which == "DownloadsScreen"

    def rows():
        return [r["name"] for r in (scr.panel_items()[:-1] if panel else scr.rows) if r["kind"] in ("queued", "running")]

    def on():
        return scr.panel_item().get("name") if panel else scr.rows[scr.sel]["name"]
    assert until(lambda: app.draw() or rows() == names)
    if panel:
        scr.focus = "panel"
    for _ in range(2):
        app.dispatch("down")
    assert on() == names[2]
    os.remove(os.path.join(rommlib.CHD_QUEUE_DIR, names[0]))                # the running one is done, the next begins
    with open(rommlib.chd_current_path(), "w") as f:
        json.dump({"task": names[1], "since": time.time(), "file": "x", "step": "Converting", "pct": 1.0}, f)
    app.convs.again()
    assert until(lambda: app.draw() or rows() == names[1:]) and on() == names[2]
    app.convs.first(names[3], lambda ok: None)                              # another goes before it
    assert until(lambda: app.draw() or rows() == [names[1], "0000000000000-" + names[3], names[2]]) and on() == names[2]
    app.convs.first(names[2], lambda ok: None)                              # and it goes first itself, under a new name
    pump(app)
    assert until(lambda: app.draw() or rows()[1] == "0000000000000-" + names[2]) and on() == "0000000000000-" + names[2]
    os.remove(os.path.join(rommlib.CHD_QUEUE_DIR, "0000000000000-" + names[2]))
    app.convs.again()
    assert until(lambda: app.draw() or len(rows()) == 2) and on() == "0000000000000-" + names[3]      # gone: the one in its place


def test_conversions_are_read_once_a_thread_can_start_again(app, monkeypatch):
    """PR #24: the first look asked for when no thread could start was never done, and none asked for after it."""
    app.live = True
    names, real, no = _convs(queued=1), threading.Thread.start, [1, 1, 1]

    def start(self):
        if no and self.name == "look":
            no.pop()
            raise RuntimeError("can't start new thread")
        return real(self)
    monkeypatch.setattr(threading.Thread, "start", start)
    assert not app.convs.now().rows and app.convs.busy
    assert until(lambda: [r["name"] for r in app.convs.now().rows][:2] == names)


def test_a_look_stuck_on_a_sleeping_drive_never_stops_the_conversions(app, rb):
    app.live, hold = True, threading.Event()
    app.looker.later(lambda: hold.wait(5))
    _convs(queued=2)
    app.push(rb.ConversionsScreen(app))
    assert until(lambda: app.draw() or len(app.stack[-1].rows) == 4, 2)
    hold.set()


def test_one_that_was_gone_already_is_said_and_shown_as_it_is(app, rb, monkeypatch):
    app.live, said = True, []
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    names = _convs(queued=2)
    app.push(rb.DownloadsScreen(app))
    scr = app.stack[-1]
    assert until(lambda: app.draw() or len(scr.queued()) == 2)
    monkeypatch.setattr(rommlib, "drop_queue_task", lambda n: False)        # (the worker began it)
    scr.take_out(scr.queued()[0])
    assert settled(app, lambda: said) and "converting now" in said[0]
    assert until(lambda: app.draw() or [r["name"] for r in scr.queued()] == names[1:])


def test_a_task_just_taken_out_can_be_compressed_again_at_once(app, rb, monkeypatch):
    import rb_chd_plan
    app.live, saw = True, []
    monkeypatch.setattr(rb_chd_plan, "candidates", lambda *a, **k: saw.append(len(os.listdir(rommlib.CHD_QUEUE_DIR))) or [])
    names = _convs(queued=1)
    hold = threading.Event()
    for push in (lambda: rb.DownloadsScreen(app), lambda: rb.CompressScreen(app), lambda: rb.OnThisBoxScreen(app)):
        hold.clear()
        _convs(queued=1)
        app.aside(lambda: hold.wait(5))
        app.convs.drop(names[1], lambda ok: None)
        app.push(push())
        time.sleep(0.03)
        hold.set()
        assert until(lambda: saw) and saw == [1], push         # (the running one is left)
        app.asides.settle()
        del saw[:]


# ---- a full disk, a check read again

@pytest.fixture
def full(app, monkeypatch):
    def write(*a, **k):
        raise OSError(28, "No space left on device")
    said = []
    app.live = True
    monkeypatch.setattr(app, "toast", lambda m, *a, **k: said.append(m))
    monkeypatch.setattr(app, "sync_music", lambda: said.append("SYNC"))
    monkeypatch.setattr(rommlib._music._core, "atomic_write_json", write)
    return said


def test_a_mix_that_couldnt_be_saved_stays_open_and_isnt_listed(app, rb, full):
    app.stack[:] = [rb.HomeScreen(app)]
    music = rb.MusicScreen(app)
    app.push(music)
    mix = rb.MixScreen(app, music)
    app.push(mix)
    mix.name = "Calm"
    mix.save()
    mix.save()                                                  # (pressed twice)
    assert settled(app, lambda: len(full) == 2)
    assert all("couldn't be saved" in m for m in full) and app.stack[-1] is mix and mix.name == "Calm"
    assert music.sources["mixes"] == [] == app.music_sources()["mixes"]


def test_a_games_soundtrack_that_couldnt_be_saved_isnt_said_to_be(app, rb, full):
    scr = rb.GameScreen(app, {"id": 4, "name": "G", "fs_name": "G.nes", "platform_id": 1})
    assert not scr.in_menu_music()
    scr.toggle_menu_music()
    assert settled(app, lambda: full) and len(full) == 1 and "couldn't be saved" in full[0] and not scr.in_menu_music()


def test_the_focused_finding_keeps_the_focus_when_the_check_is_read_again(app, rb, monkeypatch):
    """The screen opens with the check as last read; a game mended since drops out of it a moment later."""
    app.live = True
    found = [{"path": "/r/%s.zip" % n, "system": "nes", "severity": "damaged", "problem": "cut", "rom": {"id": i, "name": n}}
             for i, n in enumerate("ABC")]
    now = {"time": 1, "deep": False, "stats": {"checked": 3}, "findings": found[1:]}
    app.audit_known = (dict(now, findings=found),)
    monkeypatch.setattr(rommlib, "load_audit", lambda: now)
    scr = rb.CheckScreen(app)
    app.push(scr)
    scr.sel = 1
    assert scr.current()["path"] == "/r/B.zip"
    assert settled(app, lambda: len(scr.findings) == 2) and scr.current()["path"] == "/r/B.zip"
    now = dict(now, findings=found[2:])                         # the focused one itself is gone: the one in its place
    scr.enter()
    assert settled(app, lambda: len(scr.findings) == 1) and scr.sel == 0


# ---- nothing drawn touches the disk, not even what's looked at every so often

@pytest.mark.parametrize("screen", ["DownloadsScreen", "OnThisBoxScreen", "ConversionsScreen", "CheckScreen", "HomeScreen",
                                    "MusicScreen", "JukeboxScreen", "CompressScreen", "SettingsScreen"])
def test_what_is_looked_at_every_so_often_is_looked_at_in_the_background(app, rb, monkeypatch, screen):
    import builtins
    app.live, app.loaded, me = True, True, threading.main_thread()
    _convs(queued=3)
    j = _job(app, "Done", rommlib.Job.DONE)
    j.system, j.chd_task = "xbox360", "2-next.json"
    _job(app, "Going", rommlib.Job.DOWNLOADING, done=1 << 20)
    path = os.path.join(rommlib.ROMS_ROOT, "psx", "Game 0 (USA).cue")
    monkeypatch.setattr(app, "bg", lambda *a, **k: None)
    app.audit_known = ({"time": 1, "deep": False, "stats": {"checked": 1}, "findings": [
        {"path": path, "system": "psx", "severity": "damaged", "problem": "cut short", "rom": {"id": 1, "name": "G"}}]},)
    app.push(getattr(rb, screen)(app))
    for _ in range(3):
        app.draw()
        time.sleep(0.03)
    seen, later, real_t, real_m = [], [0.0], time.time, time.monotonic

    def watched(real, name):
        def f(*a, **k):
            if threading.current_thread() is me:
                seen.append((name, a[:1]))
            return real(*a, **k)
        return f
    with monkeypatch.context() as m:
        m.setattr(time, "time", lambda: real_t() + later[0])
        m.setattr(time, "monotonic", lambda: real_m() + later[0])
        for name in ("stat", "lstat", "listdir", "scandir", "statvfs", "fsync"):
            m.setattr(os, name, watched(getattr(os, name), name))
        m.setattr(builtins, "open", watched(open, "open"))
        for _ in range(4):
            later[0] += 11
            app.draw()
    assert not seen
