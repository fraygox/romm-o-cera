"""A game's walkthrough from RomM (a text guide among its files), read in the app: which files
count, how the text is made ready, the reader's paging and the place it remembers."""
import rommlib
from test_achievements import app, _page, _rom, _entries, _draw  # noqa: F401  (fixture and helpers)


def _file(i, name, size=2000, cat="walkthrough", **kw):
    return dict({"id": i, "file_name": name, "file_size_bytes": size, "category": cat}, **kw)


def test_only_text_walkthroughs_count():
    rom = _rom(files=[_file(1, "Lorem.zip", cat="game"), _file(2, "Zeta guide.txt"), _file(3, "alpha notes.md"),
                      _file(4, "Scan.pdf"), _file(5, "Huge.txt", size=rommlib.WALKTHROUGH_MAX + 1),
                      _file(6, "Lost.txt", missing_from_fs=True), _file(7, "Readme.txt", cat="manual"), "junk"])
    assert [(w["id"], w["name"]) for w in rommlib.walkthroughs(rom)] == [(3, "alpha notes"), (2, "Zeta guide")]
    assert rommlib.walkthroughs(_rom()) == [] and rommlib.walkthroughs({"files": None}) == []


def test_the_text_keeps_its_columns():
    raw = ("\r\n\r\n=====\r\n\tTabbed\r\n\r\n\r\n\r\n\r\nA  |  B \x07 \r\n" + "    " + "word " * 30 + "\r\n" + "x" * 100 + "\n\n").encode()
    got = rommlib.walkthrough_lines(raw, cols=40)
    assert got[:2] == ["=====", "        Tabbed"]                      # a tab is eight columns
    assert got[2:5] == ["", "", "A  |  B"]                            # two empty lines at most; a bell is dropped
    assert all(len(ln) <= 40 for ln in got)
    wrapped = [ln for ln in got if ln.strip().startswith("word")]
    assert len(wrapped) > 1 and all(ln.startswith("    word") for ln in wrapped)     # as far in as it began
    assert got[-3:] == ["x" * 40, "x" * 40, "x" * 20]                 # no space to cut at: cut at the width
    assert rommlib.walkthrough_lines("caf\xe9 →".encode("utf-8")) == ["caf\xe9 →"]
    assert rommlib.walkthrough_lines(b"caf\xe9") == ["caf\xe9"]       # an old guide in Latin-1
    assert rommlib.walkthrough_lines(b"") == []


def test_the_place_is_remembered_for_the_newest_texts(isolated):
    assert rommlib.reader_place("a") == 0
    rommlib.reader_leave("a", 120)
    rommlib.reader_leave("b", 7)
    assert (rommlib.reader_place("a"), rommlib.reader_place("b")) == (120, 7)
    for k in range(rommlib.READER_KEEP):
        rommlib.reader_leave("k%d" % k, 1)
    assert rommlib.reader_place("a") == 0 and rommlib.reader_place("k0") == 1
    with open(rommlib.reader_path(), "w") as f:
        f.write("{broken")
    assert rommlib.reader_place("b") == 0
    rommlib.reader_leave("b", 3)
    assert rommlib.reader_place("b") == 3


def test_the_mock_s_guide_comes_whole(isolated, fast_mock_url):
    api = rommlib.Api(fast_mock_url, "demo")
    rom = api.rom(api.user_list("playing")["items"][0]["id"])
    w, = rommlib.walkthroughs(rom)
    lines = api.walkthrough(w)
    assert len(lines) > 200 and max(map(len, lines)) <= 80 and lines[1].strip().endswith("- Walkthrough")
    assert "      |  B1 S    B2   |  B3 ! |      ! = boss door" in lines


def test_the_game_page_opens_the_reader_and_it_pages_by_hand(rb, app, isolated):
    text = ["line %d" % i for i in range(500)]
    app.api.walkthrough = lambda w: list(text)
    page = _page(rb, app, _rom(files=[_file(31, "Guide.txt")]))
    assert "Read walkthrough" in _entries(app, page)
    page.action("x")
    next(e for e in app.modal.entries if e and e[0] == "Read walkthrough")[2]()
    scr = app.stack[-1]
    assert isinstance(scr, rb.ReaderScreen) and scr.title == "Guide" and scr.crumbs()[-1] == "Walkthrough"
    _draw(app, scr)
    rows = scr.rows()
    assert rows >= 10 and scr.pages() == (1, -(-500 // rows))
    assert [h[0] for h in scr.hints()] == ["LEFT RIGHT", "L R", "B"]
    scr.action("down")
    assert scr.top == 3
    scr.action("right")
    assert scr.top == 3 + rows
    scr.action("r1")
    assert scr.top == 3 + 11 * rows
    scr.action("up")
    scr.action("left")
    scr.action("l1")
    assert scr.top == 0
    for _ in range(60):
        scr.action("r1")
    assert scr.top == 500 - rows and scr.pages()[0] == scr.pages()[1]         # the end: never past it
    _draw(app, scr)
    scr.action("back")
    assert app.stack[-1] is page
    page.read_walkthrough(rommlib.walkthroughs(page.record()))
    assert app.stack[-1].top == 500 - rows                                    # where it was left


def test_several_walkthroughs_are_offered_by_name_and_a_failure_is_said(rb, app, isolated):
    def fail(w):
        raise rommlib.RommError("RomM error HTTP 404")
    app.api.walkthrough = fail
    page = _page(rb, app, _rom(files=[_file(31, "Bosses.txt"), _file(32, "Maps.md"), _file(33, "Scan.pdf")]))
    page.read_walkthrough(rommlib.walkthroughs(page.record()))
    assert [e[0] for e in app.modal.entries] == ["Bosses", "Maps"]
    app.modal.entries[1][2]()
    scr = app.stack[-1]
    assert app.modal is None and scr.title == "Maps" and scr.lines is None and "404" in scr.error
    _draw(app, scr)
    assert [h[0] for h in scr.hints()] == ["B"]
    scr.action("back")                                                        # nothing to remember
    assert rommlib.reader_place(scr.key) == 0
    page2 = _page(rb, app, _rom(2))                                           # a game with none: no row
    assert "Read walkthrough" not in _entries(app, page2)
