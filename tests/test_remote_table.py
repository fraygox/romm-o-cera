"""A game sent from RomM with update or DLC files: the whole table of what is fetched and what RomM is
told (docs/development.md has it in words), a row each. romm/remote.py: remote_account (every file the
request named, accounted for), remote_settle (what becomes of the request), remote_first, remote_unlisted."""
import pytest

import rommlib
from test_remote_install import FakeJob, J

GAME = {"id": 2, "file_name": "G.nsp", "category": "game"}
V1 = {"id": 3, "file_name": "G [v65536].nsp", "category": "update", "file_size_bytes": 4}
V2 = {"id": 4, "file_name": "G [v131072].nsp", "category": "update", "file_size_bytes": 4}
A = {"id": 5, "file_name": "G [DLC A].nsp", "category": "dlc", "file_size_bytes": 4}
B = {"id": 6, "file_name": "G [DLC B].nsp", "category": "dlc", "file_size_bytes": 4}
BOOK = {"id": 7, "file_name": "G.pdf", "category": "manual", "file_size_bytes": 4}
ALL = [GAME, V1, V2, A, B, BOOK]
KEY = {f["id"]: "%s//%s" % (f["category"], f["file_name"]) for f in ALL}
LOST = "RomM has no file for %s any more (missing from its library)"
UNKNOWN = "RomM no longer lists a file that was asked for with it"


def new(f, by=100, **more):
    return dict(f, id=f["id"] + by, **more)


def without(*gone):
    return [f for f in ALL if f not in gone]


@pytest.fixture
def box(isolated, monkeypatch):
    """The names of the update and DLC files on the box."""
    here = set()
    monkeypatch.setattr(rommlib._extras, "extras_missing",
                        lambda rom, files, system=None: [f for f in files if f["file_name"] not in here])
    return here


# what RomM lists now, what it marks as lost from its disk, the ids named, the names noted (a kept
# request), what is on the box  ->  the files that answer it, the ones to fetch, what can't come
ACCOUNT = [
    ("listed by id",                         ALL, [], [2, 4, 5], None, [],                [4, 5], [4, 5], []),
    ("listed by id, on the box",             ALL, [], [2, 4, 5], None, [V2, A],           [4, 5], [], []),
    ("one of two on the box",                ALL, [], [4, 5], None, [A],                  [4, 5], [4], []),
    ("the game's own file and a manual",     ALL, [], [2, 7], None, [],                   [], [], []),
    ("no file named",                        ALL, [], [], None, [],                       [], [], []),
    ("an older update, the newest listed",   ALL, [], [3], None, [],                      [4], [4], []),
    ("the same, the newest on the box",      ALL, [], [3], None, [V2],                    [4], [], []),
    ("an older update and the newest",       ALL, [], [3, 4, 6], None, [],                [4, 6], [4, 6], []),
    ("under new ids, by name",               [GAME, new(V1), new(V2), new(A)], [], [4, 5], [KEY[4], KEY[5]], [],
     [104, 105], [104, 105], []),
    ("by name, another category isn't it",   [GAME, new(A, category="update")], [], [5], [KEY[5]], [],   [], [], [A["file_name"]]),
    ("named anew in RomM, the same id",      [GAME, dict(A, file_name="G [DLC One].nsp")], [], [5], [KEY[5]], [],   [5], [5], []),
    ("its update still listed, a newer one beside it", [GAME, new(V1), new(V2), new(V2, 200, file_name="G [v196608].nsp")], [],
     [4], [KEY[4]], [],                                                                   [204], [204], []),
    ("marked lost",                          without(V2), [V2], [4, 5], None, [],         [4, 5], [5], [V2["file_name"]]),
    ("marked lost, on the box",              without(V2), [V2], [4, 5], None, [V2, A],    [4, 5], [], []),
    ("marked lost under a new id",           without(V1, V2), [new(V2)], [4], [KEY[4]], [],       [104], [], [V2["file_name"]]),
    ("an older update marked lost, the newest there", without(V1), [V1], [3], None, [],   [4], [4], []),
    ("the newest marked lost, the older one named there", without(V2), [V2], [3], None, [],        [3], [3], []),
    ("a DLC marked lost",                    without(B), [B], [6], None, [],              [6], [], [B["file_name"]]),
    # listed no more at all
    ("its update listed no more, an older one left", without(V2), [], [4], [KEY[4]], [],  [], [], [V2["file_name"]]),
    ("the same, with a DLC still to come",   without(V2), [], [4, 5], [KEY[4], KEY[5]], [],        [5], [5], [V2["file_name"]]),
    ("the same, on the box under its name",  without(V2), [], [4], [KEY[4]], [V2],        [], [], []),
    ("its update listed no more, a newer one there", without(V1), [], [3], [KEY[3]], [],  [], [], [V1["file_name"]]),
    ("its update listed no more, none left", without(V1, V2), [], [4], [KEY[4]], [],      [], [], [V2["file_name"]]),
    ("a DLC listed no more",                 without(B), [], [5, 6], [KEY[5], KEY[6]], [A],        [5], [], [B["file_name"]]),
    ("a DLC listed no more, on the box",     without(B), [], [6], [KEY[6]], [B],          [], [], []),
    ("a Wii U title listed no more",         ALL, [], [50], ["update/update/Title [v32]/app.xml"], [],     [], [], ["Title [v32]"]),
    ("an id listed no more, first seen",     ALL, [], [2, 5, 99], None, [],               [5], [5], [""]),
    ("the same, the rest on the box",        ALL, [], [2, 5, 99], None, [A],              [5], [], [""]),
    ("an id listed no more, a record of ids alone", [GAME], [], [5], [], [],              [], [], [""]),
]


@pytest.mark.parametrize("row", ACCOUNT, ids=[r[0] for r in ACCOUNT])
def test_every_file_a_request_named_is_accounted_for(box, row):
    _label, listed, marked, ids, names, here, files, fetch, gone = row
    box.update(f["file_name"] for f in here)
    rom = dict({"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": listed}, **({"_lost_extras": marked} if marked else {}))
    n = rommlib.remote_account(rom, "switch", dict(rommlib.DEFAULT_CONFIG), ids, names)
    assert ([f["id"] for f in n.files], [f["id"] for f in n.absent], n.gone) == (files, fetch, gone)
    assert n.lost == {f["id"] for f in marked} & set(files)
    # what the downloader is asked for is those that answer it and can come, and no others
    ask = rommlib.remote_ask(rom, n.files, n.lost, only=True)
    assert [w["id"] for w in ask.get("_extras_want") or []] == [i for i in files if i not in n.lost]
    assert (ask.get("_extras"), ask.get("_extras_named")) == (("only", True) if ask.get("_extras_want") else (None, None))


def test_a_system_whose_update_and_dlc_the_app_does_not_fetch_is_the_game_alone(box):
    rom = {"id": 1, "files": [dict(GAME, file_name="G.nes")]}
    for system in ("nes", None):
        assert rommlib.remote_account(rom, system, dict(rommlib.DEFAULT_CONFIG), [2, 99]) == ([], set(), [], [])
    # a record that lists no files at all says nothing of an id
    assert rommlib.remote_account({"id": 1}, "switch", dict(rommlib.DEFAULT_CONFIG), [2, 99]).gone == []


def job(state, message="", warn=""):
    j = FakeJob(state, message)
    j.warn = warn
    return j


NONE, DONE, WARNED = None, job(J.DONE), job(J.DONE, warn="1 DLC didn't come")
FAILED, FAILED_MUTE, CANCELLED = job(J.FAILED, "No room"), job(J.FAILED), job(J.CANCELLED)
EVERY_JOB = [NONE, DONE, WARNED, FAILED, FAILED_MUTE, CANCELLED]
HERE, ABSENT, CANT, CANT_ID = "all here", "one to come", "one can't come", "an id listed no more"
NOT_HERE = "%s isn't on the box" % A["file_name"]

# the files it named, the game's latest download, they were asked for  ->  what, why
SETTLE = [(HERE, j, asked, "done", None) for j in EVERY_JOB for asked in (True, False)] + \
    [(CANT, j, asked, "failed", LOST % B["file_name"]) for j in EVERY_JOB for asked in (True, False)] + \
    [(CANT_ID, j, asked, "failed", UNKNOWN) for j in EVERY_JOB for asked in (True, False)] + [
    (ABSENT, NONE, False, "fetch", None),
    (ABSENT, DONE, False, "fetch", None),
    (ABSENT, NONE, True, "failed", NOT_HERE),
    (ABSENT, DONE, True, "failed", NOT_HERE),
    (ABSENT, WARNED, False, "failed", "1 DLC didn't come"),
    (ABSENT, WARNED, True, "failed", "1 DLC didn't come"),
    (ABSENT, FAILED, False, "failed", "No room"),
    (ABSENT, FAILED, True, "failed", "No room"),
    (ABSENT, FAILED_MUTE, False, "failed", NOT_HERE),
    (ABSENT, FAILED_MUTE, True, "failed", NOT_HERE),
    (ABSENT, CANCELLED, False, "failed", "Cancelled on the box"),
    (ABSENT, CANCELLED, True, "failed", "Cancelled on the box"),
]


def _job_name(j):
    return "no job" if j is None else j.state + (" warned" if j.warn else "") + (" mute" if j.state == J.FAILED and not j.message else "")


@pytest.mark.parametrize("row", SETTLE, ids=["%s, %s, %s" % (r[0], _job_name(r[1]), "asked" if r[2] else "not asked") for r in SETTLE])
def test_what_becomes_of_a_request_whose_game_is_on_the_box(box, row):
    files, j, asked, what, why = row
    listed, ids, names = ALL, [5, 6], [KEY[5], KEY[6]]
    box.update({HERE: {A["file_name"], B["file_name"]}, ABSENT: {B["file_name"]}, CANT: set(), CANT_ID: {A["file_name"]}}[files])
    if files == CANT:
        listed = without(B)
    elif files == CANT_ID:
        ids, names = [5, 99], None
    rom = {"id": 1, "fs_name": "G.nsp", "fs_name_no_ext": "G", "files": listed}
    cfg = dict(rommlib.DEFAULT_CONFIG)
    assert rommlib.remote_settle(rom, "switch", cfg, ids, names, j, asked)[1:] == (what, why)
    if asked:                                  # (the views of it)
        assert rommlib.remote_short(rom, "switch", cfg, ids, j, names) == why
    else:
        assert rommlib.remote_unasked(rom, "switch", cfg, ids, j, names) is (what == "fetch")


def test_a_download_still_on_its_way_is_waited_for_whatever_was_named():
    rec = {"rom": {"id": 1, "name": "G"}, "system": "switch", "at": 1, "files": [5], "names": [KEY[5]]}
    req = {"id": "r1", "rom_id": 1, "file_ids": [2, 5], "status": "taken"}
    for state in (J.QUEUED, J.DOWNLOADING, J.VERIFYING, J.EXTRACTING, J.PAUSED):
        for here in (True, False):
            assert rommlib.remote_plan([req], {"r1": rec}, lambda i, s=state: FakeJob(s), lambda rom, system, h=here: h) == \
                ([], [], [], [])
            # first seen: taken as it is ("adopt"), unless a file it names can't come
            assert rommlib.remote_first(req, {"id": 1}, "switch", FakeJob(state), here, more=True) == ("adopt",)
            assert rommlib.remote_first(req, {"id": 1}, "switch", FakeJob(state), here, lost="")[:2] == ("report", "failed")


# its game is gone from RomM (404): the names noted, what is on the box, its download  ->  why (None: done)
UNLISTED = [
    ([KEY[5]], [A], j, None) for j in EVERY_JOB                    # all it named is here: done, whatever its download said
] + [
    ([KEY[5]], [], NONE, NOT_HERE),
    ([KEY[5]], [], DONE, NOT_HERE),
    ([KEY[5]], [], WARNED, "1 DLC didn't come"),
    ([KEY[5]], [], FAILED, "No room"),
    ([KEY[5]], [], FAILED_MUTE, "The download failed"),
    ([KEY[5]], [], CANCELLED, "Cancelled on the box"),
    ([KEY[5], KEY[6]], [B], NONE, NOT_HERE),
    ([], [A], NONE, "RomM has no such game for this box's token"),               # nothing says which files
    (["update/update/Title [v32]/app.xml"], [], DONE, "RomM has no such game for this box's token"),
    (["update/update/Title [v32]/app.xml", KEY[5]], [A], DONE, "RomM has no such game for this box's token"),
    (["update/update/Title [v32]/app.xml"], [], CANCELLED, "Cancelled on the box"),
]


@pytest.mark.parametrize("row", UNLISTED, ids=["%s, %d here, %s" % (len(r[0]), len(r[1]), _job_name(r[2])) for r in UNLISTED])
def test_what_becomes_of_a_request_whose_game_romm_no_longer_has(box, row):
    names, here, j, why = row
    box.update(f["file_name"] for f in here)
    rec = {"rom": {"id": 1, "name": "G", "fs_name": "G.nsp", "fs_name_no_ext": "G"}, "system": "switch", "files": [5], "names": names}
    assert rommlib.remote_unlisted(rec, j) == why


W = lambda f: {"id": f["id"], "name": f["file_name"], "category": f["category"]}       # noqa: E731  (extras_want's)

# what the download set out for (its "_extras", "_extras_named", "_extras_want"), the files asked for  ->  it fetches them
CARRIED = [
    ("the game alone",                               (None, None, None), [A], False),
    ("the game alone, files noted all the same",     (None, None, [A]), [A], False),
    ("its own ask",                                  ("only", True, [A]), [A], True),
    ("named, more than asked",                       (True, True, [A, B]), [A], True),
    ("named, another DLC",                           ("only", True, [B]), [A], False),
    ("named, one of two",                            (True, True, [A]), [A, B], False),
    ("named, under another id by name",              (True, True, [new(A)]), [A], True),
    ("named, the same name in another category",     (True, True, [new(A, category="update")]), [A], False),
    ("named, an older update for the newest",        (True, True, [V1]), [V2], True),
    ("all of the game's, none noted yet",            (True, None, None), [A], True),
    ("all of the game's, noted with it",             (True, None, [V2, A, B]), [V2, A], True),
    ("all of the game's, noted before this DLC was listed", (True, None, [V2, B]), [A], False),
    ("all of the game's, noted before, under another id by name", (True, None, [new(A)]), [A], True),
    ("all of the game's, an older update noted",     (True, None, [V1, A]), [V2, A], True),
    ("all of the game's, no update noted",           (True, None, [A]), [V2, A], False),
    ("all of the game's, none listed then",          (True, None, []), [A], False),
]


@pytest.mark.parametrize("row", CARRIED, ids=[r[0] for r in CARRIED])
def test_named_files_count_as_asked_for_only_when_the_download_has_them(row):
    _label, (extras, named, pin), want, carried = row
    ask = {"id": 1, "_extras": "only", "_extras_named": True, "_extras_want": [W(f) for f in want]}
    rom = {"id": 1, "_extras": extras, "_extras_named": named}
    if pin is not None:
        rom["_extras_want"] = [W(f) for f in pin]
    assert rommlib.remote_carried(FakeRom(rom), ask) is carried
    assert rommlib.remote_carried(None, ask) is False


# the download its record notes ("job"), the game's latest download now (which, its state), the record's age
#   ->  a request RomM lists no more stops it
HOUR = 3600
CANCEL = [
    ("the one it queued, waiting",                   "u1", ("u1", J.QUEUED), HOUR, True),
    ("the one it queued, downloading",               "u1", ("u1", J.DOWNLOADING), HOUR, True),
    ("the one it queued, paused",                    "u1", ("u1", J.PAUSED), HOUR, True),
    ("the one it queued, ended",                     "u1", ("u1", J.DONE), HOUR, False),
    ("the one it queued, a day old (run out at RomM)", "u1", ("u1", J.DOWNLOADING), 25 * HOUR, False),
    ("another download of the game since",           "u1", ("u2", J.DOWNLOADING), HOUR, False),
    ("none noted (it found the game downloading)",   None, ("u1", J.DOWNLOADING), HOUR, False),
    ("none noted, the download of an earlier version", None, (None, J.DOWNLOADING), HOUR, False),
    ("no download listed",                           "u1", None, HOUR, False),
]


@pytest.mark.parametrize("row", CANCEL, ids=[r[0] for r in CANCEL])
def test_a_request_romm_lists_no_more_stops_only_the_download_it_queued(row):
    _label, noted, latest, age, stops = row
    rec = rommlib.remote_record({"id": 1, "name": "G"}, "switch", now=1000, job=noted)
    assert rec.get("job") == noted
    j = FakeJob(latest[1], uid=latest[0]) if latest else None
    new_, reports, cancels, gone = rommlib.remote_plan([], {"r1": rec}, lambda i: j, lambda rom, system: True, now=1000 + age)
    assert (new_, reports, gone) == ([], [], ["r1"])             # forgotten either way
    assert cancels == ([("r1", j)] if stops else [])


class FakeRom:
    def __init__(self, rom):
        self.rom = rom
