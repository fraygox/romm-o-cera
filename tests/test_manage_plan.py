"""A game's menu (ManageMenu) reads what the game takes on the box before it opens, in the
background (manage_plan through Screen.plan): a folder game of thousands of files, on a slow
card, never freezes the app. Its confirmations still name, pin and take the same files."""
import os

import pytest
import rommlib

from test_plan import Later, _w

ROM = {"id": 1, "name": "Lamp", "fs_name": "Lamp.cue", "fs_name_no_ext": "Lamp", "platform_id": 7}
READS = ("paths_for", "their_files", "downloaded", "install_bytes")


@pytest.fixture
def ui(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.platform_by_id = {7: {"_system": "psx"}}
    monkeypatch.setattr(app, "system_for", lambda r: "psx")
    rb.patch(monkeypatch, "versions_entry", lambda *a, **k: [])
    return app


def _sheet(stem="Lamp"):
    _w("psx/%s.bin" % stem, b"\0" * 2352)
    return _w("psx/%s.cue" % stem, 'FILE "%s.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n' % stem)


def _game(ui, kind):
    """A game on the box: the app's download ("ours"), one put there another way ("theirs"), or
    the first disc of a set the app downloaded ("set")."""
    cue = _sheet()
    if kind == "ours":
        ui.library.mark(ROM, "psx", [cue, cue[:-4] + ".bin"])
    elif kind == "set":
        group = {"id": "g", "base": "Lamp", "title": "Lamp Saga", "rom_ids": [1, 2]}
        ui.library.mark(ROM, "psx", [cue, cue[:-4] + ".bin"], group=group)
        other = _sheet("Lamp 2")
        ui.library.mark(dict(ROM, id=2, fs_name="Lamp 2.cue"), "psx", [other, other[:-4] + ".bin"], group=group)
    return ROM


def _no_reading(ui, monkeypatch, but=()):
    """From here on, anything that reads roms/ or the app's records for a menu fails the test."""
    def never(*a, **k):
        raise AssertionError("read the box on the UI thread")
    for name in READS:
        monkeypatch.setattr(ui.library, name, never)
    for name in set(("path_size", "playlists_naming", "extras_here", "pin_files", "play_target")) - set(but):
        monkeypatch.setattr(rommlib, name, never)


def _rows(menu):
    return [e and (e[0], e[1], bool(e[2])) for e in menu.entries]


def _held(rb, ui, monkeypatch, scr=None):
    """A screen on top, and app.bg held back (Later)."""
    scr = scr or rb.Screen(ui)
    if not ui.stack or ui.stack[-1] is not scr:
        ui.stack.append(scr)                              # (not push: a screen made bare has nothing to enter)
    later = Later()
    monkeypatch.setattr(ui, "bg", later)
    return scr, later


# ---------------------------------------------------------------- the menu itself

@pytest.mark.parametrize("kind", ["ours", "theirs", "set"])
def test_a_menu_given_its_plan_reads_nothing_and_says_the_same(rb, ui, monkeypatch, kind):
    rom = _game(ui, kind)
    before = rb.ManageMenu(ui, rom)                       # read here, as it always was
    plan = rb.manage_plan(ui, rom)
    assert plan["kind"] == kind
    _no_reading(ui, monkeypatch)
    menu = rb.ManageMenu(ui, rom, plan=plan)
    assert _rows(menu) == _rows(before) and menu.title == before.title
    assert [r[0] for r in _rows(menu) if r][-1] in ("Delete from this box", "Delete all 2 discs")
    assert all(r[2] for r in _rows(menu) if r)            # (every row can run: the game is here)


@pytest.mark.parametrize("kind", ["ours", "theirs", "set"])
def test_a_delete_confirmation_is_read_in_the_background_too(rb, ui, monkeypatch, kind):
    rom = _game(ui, kind)
    _w("psx/My mix.m3u", "Lamp.cue\n")
    menu = rb.ManageMenu(ui, rom, plan=rb.manage_plan(ui, rom))
    scr, later = _held(rb, ui, monkeypatch)
    ui.modal = menu
    menu.sel = len(menu.entries) - 1
    menu.action("ok")                                     # Delete…
    assert ui.modal is None and scr.planning and len(later.calls) == 1
    later.finish()
    assert isinstance(ui.modal, rb.Confirm) and "My mix.m3u still points at it" in ui.modal.body
    assert ui.modal.title == ("Delete all 2 discs of Lamp Saga?" if kind == "set" else "Delete Lamp?")


def test_a_confirmation_nobody_waits_for_never_opens(rb, ui, monkeypatch):
    rom = _game(ui, "theirs")
    menu = rb.ManageMenu(ui, rom, plan=rb.manage_plan(ui, rom))
    ui.push(rb.Screen(ui))
    scr, later = _held(rb, ui, monkeypatch)
    ui.modal = menu
    menu.sel = len(menu.entries) - 1
    menu.action("ok")
    later.finish(before_done=ui.pop)                      # Back, while it was looking
    assert ui.modal is None and scr.planning is None


def test_deleting_a_game_put_here_another_way_takes_what_was_named_as_it_was(rb, ui, monkeypatch):
    """The files are the plan's (the menu's row counted them, the confirmation lists them), pinned
    as the confirmation opens; the delete takes those and no other, and none changed since."""
    rom = _game(ui, "theirs")
    cue = os.path.join(rommlib.ROMS_ROOT, "psx", "Lamp.cue")
    track = cue[:-4] + ".bin"
    plan = rb.manage_plan(ui, rom)
    assert sorted(plan["files"]) == sorted([cue, track])
    late = _w("psx/Lamp (Track 2).bin")                   # appears after the plan: never named
    menu = rb.ManageMenu(ui, rom, plan=plan)
    assert "2 files" in menu.entries[-1][1]
    scr, later = _held(rb, ui, monkeypatch)
    took = []
    monkeypatch.setattr(ui, "delete_theirs", lambda rom, system, files, then, pins: took.append((files, pins)))
    ui.modal = menu
    menu.sel = len(menu.entries) - 1
    menu.action("ok")
    later.finish()
    body = ui.modal.body
    assert "Lamp.bin, Lamp.cue" in body and "Track 2" not in body
    ui.modal.action("left")
    ui.modal.action("ok")
    (files, pins), = took
    assert files == plan["files"] and pins == rommlib.pin_files([cue, track])
    _w("psx/Lamp.bin", b"\1" * 4704)                      # swapped while the question was up
    gone, _freed = ui.library.delete_theirs(rom, "psx", files, pins)
    assert gone == [cue] and os.path.exists(track) and os.path.exists(late)


# ---------------------------------------------------------------- the four screens that open it

def _installed(rb, ui, monkeypatch):
    scr = rb.InstalledScreen.__new__(rb.InstalledScreen)
    rb.Screen.__init__(scr, ui)
    it = {"id": 1, "name": "Lamp", "system": "psx", "size": 10}
    scr.items, scr.sort, scr.sel = [it, dict(it, id=2)], "name", 0
    monkeypatch.setattr(scr, "record", lambda it: ROM)
    return scr, lambda: scr.menu(it), lambda: setattr(scr, "sel", 1)


def _home(rb, ui, monkeypatch):
    scr = rb.HomeScreen.__new__(rb.HomeScreen)
    rb.Screen.__init__(scr, ui)
    focus = [ROM]
    monkeypatch.setattr(scr, "focused", lambda: ("playing", "game", focus[0]))
    return scr, lambda: scr.game_actions(ROM, "playing"), lambda: focus.__setitem__(0, dict(ROM, id=2))


def _list(rb, ui, monkeypatch):
    scr = rb.GameListScreen.__new__(rb.GameListScreen)
    rb.Screen.__init__(scr, ui)
    focus = [ROM]
    monkeypatch.setattr(scr, "focused_rom", lambda: focus[0])
    monkeypatch.setattr(scr, "rom_status", lambda rom: ("installed", None))
    monkeypatch.setattr(scr, "menu_entries", lambda: scr.game_entries(scr.menu_rom))
    monkeypatch.setattr(scr, "menu_title", lambda: "Games")
    return scr, scr.open_menu, lambda: focus.__setitem__(0, dict(ROM, id=2))


def _page(rb, ui, monkeypatch):
    monkeypatch.setattr(ui, "bg", lambda fn, done=None, err=None: None)
    scr = rb.GameScreen(ui, dict(ROM))
    monkeypatch.setattr(scr, "status", lambda: ("installed", None))
    return scr, scr.open_menu, lambda: scr.show(dict(ROM, id=2))


SCREENS = {"installed": _installed, "home": _home, "list": _list, "page": _page}


@pytest.mark.parametrize("where", sorted(SCREENS))
def test_a_games_menu_opens_once_its_files_are_read_in_the_background(rb, ui, monkeypatch, where):
    _game(ui, "ours")
    monkeypatch.setattr(ui, "rom_status", lambda rom: ("installed", None))
    scr, press, _move = SCREENS[where](rb, ui, monkeypatch)
    scr, later = _held(rb, ui, monkeypatch, scr)
    plans = []
    real = rb.manage_plan
    rb.patch(monkeypatch, "manage_plan", lambda app, rom: plans.append(rom["id"]) or real(app, rom))
    press()
    assert ui.modal is None and scr.planning and len(later.calls) == 1     # the handler is back at once
    press()                                                                # a second press starts nothing
    assert len(later.calls) == 1 and plans == []
    # only the background work reads (the page's own row for its update and DLC looks at that game's records)
    later.finish(before_done=lambda: _no_reading(ui, monkeypatch, but=["extras_here"] if where == "page" else ()))
    assert plans == [1] and scr.planning is None
    rows = {e[0]: e for e in ui.modal.entries if e}
    assert rows["Delete from this box"][2] and "2 files" in rows["Delete from this box"][1]
    assert "Download again" in rows
    if where == "list":                                   # the open menu re-reads its rows (a control changed): no new reading
        ui.modal.refresh = scr.menu_entries
        ui.modal.reload()
        assert plans == [1] and "Delete from this box" in [e[0] for e in ui.modal.entries if e]


@pytest.mark.parametrize("where", sorted(SCREENS))
def test_a_games_menu_never_opens_over_another_game(rb, ui, monkeypatch, where):
    """The focus moved (or the page shows another game) while its files were read: dropped."""
    _game(ui, "ours")
    monkeypatch.setattr(ui, "rom_status", lambda rom: ("installed", None))
    scr, press, move = SCREENS[where](rb, ui, monkeypatch)
    scr, later = _held(rb, ui, monkeypatch, scr)
    press()
    later.finish(before_done=move)
    assert ui.modal is None and scr.planning is None
    press()                                               # and the next press works
    assert scr.planning and len(later.calls) == 1


# ---------------------------------------------------------------- meanwhile

def test_a_screen_with_no_line_for_it_says_so_in_a_pill_and_takes_only_back(rb, ui, monkeypatch):
    drawn, got = [], []
    real = rb.marquee

    def spy(c, font, s, *a, **k):
        drawn.append(s)
        return real(c, font, s, *a, **k)
    rb.patch(monkeypatch, "marquee", spy)

    class Page(rb.Screen):
        PLAN_PILL = True

        def action(self, a):
            got.append(a)
            super().action(a)
    ui.push(rb.Screen(ui))
    scr, _later = _held(rb, ui, monkeypatch, Page(ui))
    assert rb.GameScreen.PLAN_PILL and rb.GameListScreen.PLAN_PILL and rb.HomeScreen.PLAN_PILL
    assert not rb.InstalledScreen.PLAN_PILL               # (it says so in its own header)
    ui.dispatch("down")
    assert got == ["down"]
    scr.plan(lambda: 1, lambda res: None)
    ui.draw()
    assert "Looking through roms/…" not in drawn          # a quick one never flickers
    scr.planning = (scr.planning[0], scr.planning[1] - 5)
    ui.draw()
    assert drawn.count("Looking through roms/…") == 1
    for a in ("down", "ok", "x", "y"):
        ui.dispatch(a)
    assert got == ["down"]                                # nothing gets through while it reads
    ui.dispatch("back")
    assert got == ["down", "back"] and ui.stack[-1] is not scr
