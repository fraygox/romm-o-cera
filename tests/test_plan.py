"""What a confirmation needs is worked out in the background (Screen.plan): the screen stays
alive, a second press starts nothing, a result nobody waits for is dropped, and the confirmation
still names, pins and takes exactly the same files."""
import os
import types

import pytest
import rommlib


def _w(rel, data=b"x"):
    p = os.path.join(rommlib.ROMS_ROOT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    return p


def _cue(stem, system="n64"):
    _w("%s/%s.bin" % (system, stem), b"\0" * 2352)
    return _w("%s/%s.cue" % (system, stem), 'FILE "%s.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n' % stem)


def _finding(path, system="n64"):
    return {"system": system, "path": path, "size": os.path.getsize(path), "kind": "other"}


class Later:
    """app.bg as the app runs it, one step at a time: the work, then what's posted back."""
    def __init__(self):
        self.calls = []

    def __call__(self, fn, done=None, err=None):
        self.calls.append((fn, done, err))

    def finish(self, i=0, before_done=None):
        fn, done, err = self.calls.pop(i)
        try:
            res = fn()
        except Exception as e:
            return err(e)
        if before_done:
            before_done()
        return done(res)


@pytest.fixture
def ui(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.said = []
    monkeypatch.setattr(app, "toast", lambda msg, color=None, tap=None: app.said.append(msg))
    return app


def _screen(rb, ui, monkeypatch, cls=None, **attrs):
    """A screen on top of the stack, its own loading left out; app.bg held back (Later)."""
    cls = cls or rb.UnseenScreen
    scr = cls.__new__(cls)
    rb.Screen.__init__(scr, ui)
    for k, v in dict({"items": [], "busy": False, "progress": ""}, **attrs).items():
        setattr(scr, k, v)
    ui.push(scr)
    later = Later()
    monkeypatch.setattr(ui, "bg", later)
    return scr, later


# ---------------------------------------------------------------- the helper itself

def test_a_plan_runs_in_the_background_and_then_shows(rb, ui, monkeypatch):
    scr, later = _screen(rb, ui, monkeypatch)
    shown = []
    assert scr.plan(lambda: "found", shown.append) is True
    assert scr.planning and not shown and len(later.calls) == 1        # the handler is back at once
    later.finish()
    assert shown == ["found"] and scr.planning is None


def test_a_second_press_while_planning_starts_nothing(rb, ui, monkeypatch):
    scr, later = _screen(rb, ui, monkeypatch)
    shown = []
    scr.plan(lambda: 1, shown.append)
    assert scr.plan(lambda: 2, shown.append) is False and len(later.calls) == 1
    later.finish()
    assert shown == [1]
    assert scr.plan(lambda: 3, shown.append) is True                   # and once it's over, the next one does
    later.finish()
    assert shown == [1, 3]


@pytest.mark.parametrize("change", ["left", "covered", "modal", "reconnected", "picked"])
def test_a_plan_nobody_waits_for_is_dropped(rb, ui, monkeypatch, change):
    under = rb.Screen(ui)
    ui.push(under)
    scr, later = _screen(rb, ui, monkeypatch)
    picks, shown = {"a"}, []
    scr.plan(lambda: 1, shown.append, key=lambda: set(picks))
    other = rb.Confirm(ui, "Another question", "", "OK", lambda: None)

    def meanwhile():
        if change == "left":
            ui.pop()
        elif change == "covered":
            ui.push(rb.Screen(ui))
        elif change == "modal":
            ui.modal = other
        elif change == "reconnected":
            ui.conn_gen += 1
        else:
            picks.add("b")
    later.finish(before_done=meanwhile)
    assert shown == [] and scr.planning is None
    assert ui.modal is (other if change == "modal" else None)


def test_a_plan_that_fails_says_so_and_is_over(rb, ui, monkeypatch):
    ui.push(rb.Screen(ui))
    scr, later = _screen(rb, ui, monkeypatch)
    shown = []

    def work():
        raise rommlib.RommError("the card went away")
    scr.plan(work, shown.append)
    later.finish()
    assert shown == [] and scr.planning is None and ui.said == ["the card went away"]
    ui.said.clear()
    scr.plan(work, shown.append)
    ui.pop()                                                           # left meanwhile: not said over another screen
    later.finish()
    assert ui.said == [] and scr.planning is None


def test_it_says_it_is_working_only_once_that_takes_a_moment(rb, ui, monkeypatch):
    scr, later = _screen(rb, ui, monkeypatch)
    assert scr.planning_note() == ""
    scr.plan(lambda: 1, lambda res: None)
    assert scr.planning_note() == ""                                   # (a quick one never flickers)
    scr.planning = (scr.planning[0], scr.planning[1] - 5)
    assert scr.planning_note() == "Looking through roms/…"
    later.finish()
    assert scr.planning_note() == ""


def test_app_bg_itself_gives_the_plan_back_on_the_ui_thread(rb, ui):
    """With the app's own bg (a thread): nothing is shown until the main loop runs what it posted."""
    scr = rb.Screen(ui)
    ui.push(scr)
    shown = []
    scr.plan(lambda: "found", shown.append)
    for _ in range(200):
        with ui.lock:
            if ui.events_from_threads:
                break
        import time
        time.sleep(0.01)
    assert shown == [] and scr.planning
    with ui.lock:
        fns, ui.events_from_threads = ui.events_from_threads, []
    for fn in fns:
        fn()
    assert shown == ["found"] and scr.planning is None


# ---------------------------------------------------------------- Games ES can't see

def test_deleting_many_files_es_cant_see_plans_in_the_background(rb, ui, monkeypatch):
    cues = [_cue("Tallow %d" % i) for i in range(3)]
    todo = [_finding(c) for c in cues]
    scr, later = _screen(rb, ui, monkeypatch, items=todo)
    calls = []
    real = rommlib.unseen_files
    monkeypatch.setattr(rommlib, "unseen_files", lambda *a, **k: calls.append(a[0]["path"]) or real(*a, **k))
    scr.ask_delete_many(todo)
    assert calls == [] and ui.modal is None and scr.planning           # nothing read yet: the handler is back
    scr.ask_delete_many(todo)                                          # pressed again
    assert len(later.calls) == 1
    for a in ("ok", "x", "y", "down"):                                 # and nothing else starts or moves under it
        scr.action(a)
    assert ui.modal is None and scr.sel == 0 and len(later.calls) == 1
    later.finish()
    assert calls == cues and scr.planning is None
    m = ui.modal
    assert m.title == "Delete 3 files?" and "with 3 files they name" in m.body
    for c in cues:
        assert os.path.basename(c) in m.body


def test_back_leaves_while_it_plans_and_the_question_never_opens(rb, ui, monkeypatch):
    under = rb.Screen(ui)
    ui.push(under)
    todo = [_finding(_cue("Tallow"))]
    scr, later = _screen(rb, ui, monkeypatch, items=todo)
    scr.ask_delete_many(todo)
    scr.action("back")
    assert ui.stack[-1] is under
    later.finish()
    assert ui.modal is None and os.path.exists(todo[0]["path"])


def test_many_files_deleted_are_the_ones_planned_as_they_were_then(rb, ui, monkeypatch):
    """The pins are taken in the same pass as the plan: a track swapped after it (before the
    question opens, or while it's up) stays, and so does one that joins a sheet later."""
    a, b = _cue("Tallow"), _cue("Fennel")
    todo = [_finding(a), _finding(b)]
    scr, later = _screen(rb, ui, monkeypatch, items=todo)
    monkeypatch.setattr(scr, "load", lambda: None)
    scr.ask_delete_many(todo)
    later.finish(before_done=lambda: _w("n64/Tallow.bin", b"\1" * 4704))      # swapped before the question opened
    assert "with 2 files they name" in ui.modal.body
    _w("n64/Late.bin", b"\2" * 10)                                            # joins a sheet while it's up
    _w("n64/Fennel.cue", 'FILE "Fennel.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n'
                         'FILE "Late.bin" BINARY\n  TRACK 02 MODE2/2352\n    INDEX 01 00:00:00\n')
    ui.modal.action("left")
    ui.modal.action("ok")
    later.finish()
    left = sorted(os.listdir(os.path.join(rommlib.ROMS_ROOT, "n64")))
    # Tallow's sheet went, its swapped track stays; Fennel's sheet changed since it was pinned: it and all it names stay
    assert left == ["Fennel.bin", "Fennel.cue", "Late.bin", "Tallow.bin"]


def test_one_file_es_cant_see_plans_in_the_background_too(rb, ui, monkeypatch):
    cue = _cue("Tallow")
    f = _finding(cue)
    scr, later = _screen(rb, ui, monkeypatch, items=[f])
    monkeypatch.setattr(scr, "load", lambda: None)
    scr.ask_delete(f)
    assert ui.modal is None and scr.planning
    later.finish(before_done=lambda: _w("n64/Tallow.bin", b"\1" * 4704))
    assert ui.modal.body.split("\n")[1:] == ["Tallow.bin"]
    ui.modal.action("left")
    ui.modal.action("ok")
    later.finish()
    assert not os.path.exists(cue) and os.path.exists(cue[:-4] + ".bin")       # the swapped track isn't the one named


# ---------------------------------------------------------------- Free up space

def _game(path, system, ours=False):
    return {"system": system, "path": path, "name": os.path.splitext(os.path.basename(path))[0], "size": 10,
            "ours": ours, "lastplayed": "", "playcount": 0}


def test_free_up_space_plans_its_delete_in_the_background(rb, ui, monkeypatch):
    cue = _cue("Foo", "psx")
    chd = _w("psx/Bar.chd", b"c" * 10)
    games = [_game(cue, "psx"), _game(chd, "psx")]
    scr, later = _screen(rb, ui, monkeypatch, cls=rb.FreeUpScreen, items=games, sort="name")
    monkeypatch.setattr(scr, "load", lambda: None)
    monkeypatch.setattr(ui, "space_freed", lambda: None)
    scr.picks.update((g["path"], g) for g in games)
    pinned = []
    real = rommlib.pin_files
    monkeypatch.setattr(rommlib, "pin_files", lambda files: pinned.append(list(files)) or real(files))
    scr.delete_marked()
    assert pinned == [] and ui.modal is None and scr.planning
    scr.delete_marked()
    scr.action("x")
    scr.action("ok")                                                   # (here A picks: not while it plans)
    assert len(later.calls) == 1 and ui.modal is None and len(scr.picks) == 2
    later.finish(before_done=lambda: _w("psx/Foo.bin", b"\1" * 4704))  # a track swapped before the question opened
    body = ui.modal.body
    assert "Not downloaded by RomM-o-Cera (2)" in body and all(n in body for n in ("Foo.cue", "Foo.bin", "Bar.chd"))
    ui.modal.action("left")
    ui.modal.action("ok")
    later.finish()
    assert sorted(os.listdir(os.path.join(rommlib.ROMS_ROOT, "psx"))) == ["Foo.bin"]


def test_free_up_space_drops_a_plan_when_the_picks_change(rb, ui, monkeypatch):
    chd, other = _w("psx/Bar.chd", b"c" * 10), _w("psx/Baz.chd", b"c" * 10)
    games = [_game(chd, "psx"), _game(other, "psx")]
    scr, later = _screen(rb, ui, monkeypatch, cls=rb.FreeUpScreen, items=games, sort="name")
    scr.picks[chd] = games[0]
    scr.delete_marked()
    scr.sel = 1
    scr.toggle_pick(move=False)                                        # a tap on another row picks it meanwhile
    later.finish()
    assert ui.modal is None and scr.planning is None                   # not a question about what's no longer picked


# ---------------------------------------------------------------- Check games

def _audit(rb, ui, monkeypatch, findings):
    jobs = []
    scr, later = _screen(rb, ui, monkeypatch, cls=rb.AuditScreen, findings=findings, queued=rb.QueuedAgain(),
                         stats={}, deep=False)
    monkeypatch.setattr(ui.downloader, "enqueue",
                        lambda rom, system, replace=None, pins=None, **k: jobs.append((rom["id"], replace, pins)) or "job")
    return scr, later, jobs


def _damaged(stem, rid):
    cue = _cue(stem, "psx")
    return {"path": cue[:-4] + ".bin", "system": "psx", "severity": "damaged", "problem": "Incomplete disc image",
            "rom": {"id": rid, "name": stem, "fs_name": stem + ".cue", "fs_name_no_ext": stem}}


def test_downloading_a_finding_again_plans_in_the_background(rb, ui, monkeypatch):
    f = _damaged("Lamp", 1)
    scr, later, jobs = _audit(rb, ui, monkeypatch, [f])
    cue, track = os.path.normpath(f["path"][:-4] + ".cue"), os.path.normpath(f["path"])
    scr.open_finding(f)
    assert ui.modal is None and scr.planning
    scr.open_finding(f)
    scr.action("ok")
    scr.action("y")
    assert len(later.calls) == 1 and ui.modal is None
    later.finish()
    assert "isn't as RomM-o-Cera downloaded it" in ui.modal.body and "Lamp.cue" in ui.modal.body and "Lamp.bin" in ui.modal.body
    _w("psx/Lamp.m3u", "Lamp.cue\n")                                   # joins the game while the question is up: never named
    ui.modal.action("left")
    ui.modal.action("ok")
    assert jobs == [(1, [track, cue], rommlib.pin_files([cue, track]))]


def test_downloading_many_again_plans_in_the_background_and_takes_what_it_named(rb, ui, monkeypatch):
    fs = [_damaged("Lamp", 1), _damaged("Moth", 2)]
    scr, later, jobs = _audit(rb, ui, monkeypatch, fs)
    scr.redownload_all()
    assert ui.modal is None and scr.planning and len(later.calls) == 1
    scr.redownload_all()
    assert len(later.calls) == 1
    want = {f["rom"]["id"]: sorted([os.path.normpath(f["path"]), os.path.normpath(f["path"][:-4] + ".cue")]) for f in fs}
    pins = {rid: rommlib.pin_files(files) for rid, files in want.items()}
    later.finish(before_done=lambda: _w("psx/Moth.bin", b"\1" * 4704))         # swapped before the question opened
    body = ui.modal.body
    assert ui.modal.title == "Download 2 damaged games again?" and "Not as RomM-o-Cera downloaded them (2 games" in body
    assert all(n in body for n in ("Lamp.cue", "Lamp.bin", "Moth.cue", "Moth.bin"))
    ui.modal.action("left")
    ui.modal.action("ok")
    assert jobs == [(1, want[1], pins[1]), (2, want[2], pins[2])]              # the files named, as they were when planned
    assert jobs[1][2] != rommlib.pin_files(want[2])                            # (the swapped track isn't that file: it stays)


def test_back_from_a_check_drops_its_plan(rb, ui, monkeypatch):
    under = rb.Screen(ui)
    ui.push(under)
    f = _damaged("Lamp", 1)
    scr, later, jobs = _audit(rb, ui, monkeypatch, [f])
    scr.cancel = types.SimpleNamespace(set=lambda: None)
    scr.open_finding(f)
    scr.action("back")
    assert ui.stack[-1] is under
    later.finish()
    assert ui.modal is None and jobs == []


# ---------------------------------------------------------------- Installed

def test_deleting_an_installed_game_looks_for_playlists_in_the_background(rb, ui, monkeypatch):
    game = _w("psx/Lamp.chd", b"c" * 10)
    _w("psx/My mix.m3u", "Lamp.chd\n")
    ui.library.mark({"id": 1, "name": "Lamp", "fs_name": "Lamp.chd"}, "psx", [game])
    it = {"id": 1, "name": "Lamp", "system": "psx", "size": 10}
    scr, later = _screen(rb, ui, monkeypatch, cls=rb.InstalledScreen, items=[it], sort="name")
    scr.ask_delete(it)
    assert ui.modal is None and scr.planning
    scr.ask_delete(it)
    scr.action("ok")
    assert len(later.calls) == 1
    later.finish()
    assert ui.modal.title == "Delete Lamp?" and "My mix.m3u still points at it" in ui.modal.body


# ---------------------------------------------------------------- what the screens show meanwhile

def test_the_lists_say_they_are_working_while_a_long_plan_runs(rb, ui, monkeypatch):
    drawn = []
    real = rb.marquee

    def spy(c, font, s, *a, **k):
        drawn.append(s)
        return real(c, font, s, *a, **k)
    rb.patch(monkeypatch, "marquee", spy)
    monkeypatch.setattr(ui, "bg", lambda fn, done=None, err=None: None)
    cue = _cue("Tallow")
    game = _game(_w("psx/Bar.chd", b"c" * 10), "psx")
    for cls, attrs in ((rb.UnseenScreen, {"items": [dict(_finding(cue), why="an archive n64 doesn't take")]}),
                       (rb.FreeUpScreen, {"items": [game]}),
                       (rb.InstalledScreen, {"items": [{"id": 1, "name": "Lamp", "system": "psx", "size": 10,
                                                        "when": "2026-01-01"}]})):
        scr = cls(ui)
        for k, v in attrs.items():
            setattr(scr, k, v)
        ui.push(scr)
        ui.draw()
        assert "Looking through roms/…" not in drawn
        scr.plan(lambda: 1, lambda res: None)
        scr.planning = (scr.planning[0], scr.planning[1] - 5)
        ui.draw()
        assert "Looking through roms/…" in drawn, cls.__name__
        drawn.clear()
        ui.pop()


def test_check_games_says_it_is_working_while_a_long_plan_runs(rb, ui, monkeypatch):
    monkeypatch.setattr(rb.AuditScreen, "ours", lambda self, f: True)
    found = [_damaged("Lamp", 1), _damaged("Moth", 2)]
    drawn = []
    for name in ("marquee", "text"):
        def spy(c, font, s, *a, _real=getattr(rb, name), **k):
            drawn.append(s)
            return _real(c, font, s, *a, **k)
        rb.patch(monkeypatch, name, spy)
    feed = [(found, {"checked": 2})]
    monkeypatch.setattr(ui, "bg", lambda fn, done=None, err=None: done(feed.pop()) if feed and done else None)
    monkeypatch.setattr(rommlib, "load_audit", lambda: {"findings": found, "stats": {"checked": 2}, "time": 0})
    monkeypatch.setattr(rommlib, "save_audit", lambda *a, **k: None)
    for scr in (rb.AuditScreen(ui), rb.CheckScreen(ui)):
        ui.push(scr)
        ui.draw()
        assert "Looking through roms/…" not in drawn
        scr.plan(lambda: 1, lambda res: None)
        scr.planning = (scr.planning[0], scr.planning[1] - 5)
        ui.draw()
        assert "Looking through roms/…" in drawn, type(scr).__name__
        drawn.clear()
        scr.planning = None
