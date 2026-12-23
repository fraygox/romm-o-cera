"""On this box: the drive as the hero, the sections as tabs over their rows (rbui/screens/box.py)."""
import pygame
import pytest


@pytest.fixture
def hub(isolated, rb, monkeypatch):
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    h = rb.OnThisBoxScreen(app)
    app.push(h)
    h.games = [{"id": i, "name": "Game %d" % i, "system": "psx", "when": "", "size": (20 - i) << 20}
               for i in range(1, 13)]
    h.compress, h.cant, h.bios, h.counts, h.convs = [], [], [], {}, []
    h.storage, h.leftovers, h.audit = [], [], None
    return h


def test_the_state_line_says_what_needs_you_first(hub, rb):
    assert hub.summary() == ("here", "Everything here looks fine")
    hub.convs = [{"kind": "running"}]
    assert hub.summary() == ("busy", "Compressing in the background")
    hub.convs = [{"kind": "failed"}]
    assert hub.summary()[0] == "needs" and "failed" in hub.summary()[1]
    hub.audit = {"time": 0, "findings": [{"severity": "damaged"}, {"severity": "differs"}]}
    assert hub.summary() == ("needs", "2 games need you: 1 damaged, 1 differs from RomM. Checks says what to do.")


def test_tabs_count_only_what_helps(hub):
    assert hub.counts_for("games") == "12" and hub.counts_for("space") == "" and hub.counts_for("conv") == ""
    hub.convs = [{"kind": "running"}, {"kind": "queued"}, {"kind": "ok"}]
    assert hub.counts_for("conv") == "2"
    hub.games = []
    assert hub.counts_for("games") == ""


def test_rows_move_and_a_list_keeps_the_focus_in_view(hub, rb):
    c = pygame.Surface((rb.W, rb.H))
    for _ in range(11):
        hub.action("down")
    assert hub.focused() == ("game", hub.games[11])
    hub.draw(c)
    assert hub.scroll["games"] > 0
    hub.action("down")                           # the last row: stays
    assert hub.focus_index() == 11
    hub.elsewhere = []
    hub.action("r1")
    assert hub.tab == "elsewhere"
    hub.action("r1")
    assert hub.tab == "space" and hub.focused()[0] == "leftovers"     # Space opens on the ways to clean up
    hub.action("left")                           # no systems: the column is empty, so the previous tab
    hub.action("left")
    assert hub.tab == "games" and hub.focus_index() == 11


def test_a_tap_focuses_a_row_and_a_second_opens_it(hub, rb):
    hub.tap_row("games", 3)
    assert hub.focus_index() == 3 and len(hub.app.stack) == 1
    hub.tap_row("games", 3)
    scr = hub.app.stack[-1]
    assert isinstance(scr, rb.InstalledScreen) and scr.want({"id": 4}) and not scr.want({"id": 5})


def test_a_section_opens_on_the_row_it_was_opened_from(hub, rb):
    scr = rb.BiosScreen.__new__(rb.BiosScreen)
    scr.app, scr.sel, scr.scroll = hub.app, 0, 0
    scr.items = [{"system": s} for s in ("3do", "psx", "saturn")]
    scr.want = lambda r: r["system"] == "saturn"
    rb.focus_wanted(scr)
    assert scr.sel == 2 and scr.want is None
    rb.focus_wanted(scr)                         # once: a reload later leaves the focus where it is
    assert scr.sel == 2


def test_every_tab_draws_loading_empty_and_full(hub, rb):
    c = pygame.Surface((rb.W, rb.H))
    full = (hub.games, [{"system": "psx", "ours": 1, "other": 2, "media": 0, "total": 3}])
    for state in ("loading", "empty", "full"):
        if state == "loading":
            hub.games = hub.storage = hub.compress = hub.bios = hub.counts = hub.leftovers = None
        elif state == "empty":
            hub.games, hub.storage, hub.compress, hub.bios, hub.counts, hub.leftovers = [], [], [], [], {}, []
        else:
            hub.games, hub.storage = full
            hub.counts = {"psx": 3}
        for i in range(len(hub.TABS)):
            hub.sel = i
            hub.draw(c)
            hub.hints()
