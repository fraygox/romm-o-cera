"""A 3DS game's update and DLC that RomM keeps as .cia files are fetched and installed through Azahar
(Batocera 44), the way the game's own .cia is: the game first, then its newest update, then its DLC.
Each is a title of its own in Azahar (0004000e..., 0004008c...), recorded file by file: never over one
the app didn't install, never an older update over a newer one, never while a game runs; the .cia goes
once it's in, and Remove its update and DLC (or deleting the game) takes exactly what was installed."""
import json
import os
import threading

import pytest

import rommlib
import test_3ds_install as n3ds
from test_3ds_install import box as _box  # noqa: F401 (a fixture)

LOW = n3ds.TITLE[8:]
UPDATE, DLC = "0004000e" + LOW, "0004008c" + LOW
UP_NAME, DLC_NAME = "Lorem Ipsum (World) (Update).cia", "Lorem Ipsum (World) (DLC).cia"


def ncch(title=n3ds.TITLE, fill=b"g"):
    """A decrypted NCCH as far as its header goes (what a game's .app, or a .cxi, starts with)."""
    h = bytearray(fill * 0x400)
    h[0x100:0x104] = b"NCCH"
    h[0x104:0x108] = (2).to_bytes(4, "little")
    h[0x118:0x120] = bytes.fromhex(title)[::-1]
    h[0x18E], h[0x18F] = 0, 0x04
    return bytes(h)


def cart(title=n3ds.TITLE):
    """A cartridge image (NCSD) around that game."""
    h = bytearray(0x4000)
    h[0x100:0x104] = b"NCSD"
    h[0x120:0x124] = (0x4000 // 0x200).to_bytes(4, "little")
    return bytes(h) + ncch(title)


def update(version=1040, title=UPDATE, fill=b"u", **kw):
    return n3ds.build_cia(ncch(n3ds.TITLE, fill), title=title, content="0000000b", version=version, **kw)


def dlc(version=0, title=DLC, fill=b"d", **kw):
    return n3ds.build_cia(fill * 600, title=title, content="0000000c", version=version, **kw)


class _Api:
    base = "http://romm"

    def __init__(self, detail, bodies):
        self.detail, self.bodies, self.s = detail, bodies, self

    def rom(self, rid):
        return self.detail

    def get(self, url, headers=None, **k):
        fid = int(url.split("/api/roms/")[1].split("/")[0]) if "/files/content/" in url else 70     # (else the game)
        return n3ds._Resp(self.bodies[fid])


def _rom(game, extras, name=n3ds.NAME):
    """RomM's record of the game with these update and DLC files: [(category, file name, body)]."""
    files = [{"id": 70, "file_name": name, "full_path": "3ds/" + name, "file_size_bytes": len(game), "category": None}]
    bodies = {70: game}
    for i, (cat, fname, body) in enumerate(extras):
        files.append({"id": 71 + i, "file_name": fname, "full_path": "3ds/Lorem Ipsum (World)/%s/%s" % (cat, fname),
                      "file_size_bytes": len(body), "category": cat})
        bodies[71 + i] = body
    rom = {"id": 7, "name": "Lorem Ipsum", "fs_name": name, "fs_name_no_ext": os.path.splitext(name)[0],
           "full_path": "3ds/" + name, "has_multiple_files": False, "fs_size_bytes": len(game), "files": files}
    return rom, bodies


@pytest.fixture
def box(_box, monkeypatch):
    """A Batocera 44 box: Azahar on it, ES lists .app for 3DS, no game running. order: what Azahar was given."""
    monkeypatch.setattr(rommlib, "azahar_ready", lambda: True)
    order, real = [], rommlib._az_run

    def run(exe, cia):
        order.append(os.path.basename(cia))
        return real(exe, cia)
    monkeypatch.setattr(rommlib, "_az_run", run)
    return type("Box", (), {"order": order})


def _downloader(rom, bodies, cfg=None):
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = _Api(rom, bodies), dict(rommlib.DEFAULT_CONFIG, **(cfg or {})), {"3ds": set(n3ds.N3DS)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    return d


def _get(rom, bodies, extras=True, cfg=None, d=None):
    """Download the game with its update and DLC (extras: "only" for Get its update and DLC)."""
    d = d or _downloader(rom, bodies, cfg)
    d.api = _Api(rom, bodies)
    j = rommlib.Job(dict(rom, _extras=extras), "3ds")
    d.jobs.append(j)
    d._post(j, d._process(j))
    return d, j


def _titles():
    """{title id high/low: the files Azahar holds of it}"""
    root, out = rommlib.azahar_titles(), {}
    for dp, _, names in os.walk(root):
        for n in names:
            out.setdefault(os.path.relpath(dp, root).replace(os.sep, "/"), []).append(n)
    return {k: sorted(v) for k, v in out.items()}


def _waiting():
    root = rommlib.n3ds_root()
    return sorted(n for _, _, names in os.walk(root) for n in names)


GAME = n3ds.build_cia(ncch())
BOTH = [("update", UP_NAME, update()), ("dlc", DLC_NAME, dlc())]


# ---------------------------------------------------------------- which files

def test_they_are_fetched_only_where_azahar_installs_them(box, monkeypatch):
    rom, _ = _rom(GAME, BOTH + [("dlc", "Notes.txt", b"x")])
    assert [f["file_name"] for f in rommlib.romm_extra_files(rom, "3ds", {})] == [UP_NAME, DLC_NAME]     # (.cia files only)
    assert rommlib.romm_extra_files(rom, "3ds", {"azahar_install": False}) == []
    monkeypatch.setattr(rommlib, "azahar_ready", lambda: False)
    assert rommlib.romm_extra_files(rom, "3ds", {}) == []
    assert [f["file_name"] for f in rommlib.romm_extras_shown(rom, "3ds")] == [UP_NAME, DLC_NAME, "Notes.txt"]   # shown, as before


def test_azahar_installs_where_es_lists_the_app_file(isolated, tmp_path, monkeypatch):
    cfg = tmp_path / "es_systems.cfg"
    monkeypatch.setattr(rommlib, "azahar_path", lambda: "/usr/bin/azahar")
    for exts, ready in ((".3ds .cci .cia", False), (".3ds .app .cia", True)):
        cfg.write_text("<systemList><system><name>3ds</name><path>/userdata/roms/3ds</path>"
                       "<extension>%s</extension></system></systemList>" % exts)
        monkeypatch.setenv("ROMM_BROWSER_ES_SYSTEMS", str(cfg))
        rommlib._azahar._LISTED.clear()
        assert rommlib.azahar_ready() is ready
    monkeypatch.setattr(rommlib, "azahar_path", lambda: None)
    assert rommlib.azahar_ready() is False
    rommlib._azahar._LISTED.clear()


def test_only_the_newest_update_when_every_name_gives_its_version(box):
    ups = [("update", "Lorem (Update) (v1.2.0).cia", b"a"), ("update", "Lorem (Update) (v1.10.0).cia", b"b"),
           ("update", "Lorem (Update) (v1.9).cia", b"c")]
    rom, _ = _rom(GAME, ups + [("dlc", "B DLC.cia", b"d"), ("dlc", "A DLC.cia", b"e")])
    assert [f["file_name"] for f in rommlib.romm_extra_files(rom, "3ds", {})] == [
        "Lorem (Update) (v1.10.0).cia", "A DLC.cia", "B DLC.cia"]
    rom, _ = _rom(GAME, [("update", "Lorem [v2080].cia", b"a"), ("update", "Lorem [v1040].cia", b"b")])
    assert [f["file_name"] for f in rommlib.romm_extra_files(rom, "3ds", {})] == ["Lorem [v2080].cia"]
    # a name with no version, or two of one version: the names can't say, so all come (the .cia's own version decides)
    for names in (["Lorem (Update).cia", "Lorem (Update) (v1.1).cia"], ["Lorem (v1.1) (A).cia", "Lorem (v1.1) (B).cia"]):
        rom, _ = _rom(GAME, [("update", n, b"a") for n in names])
        assert [f["file_name"] for f in rommlib.romm_extra_files(rom, "3ds", {})] == sorted(names, key=str.lower)


def test_a_cia_says_its_version_and_a_game_file_its_title(tmp_path):
    p = tmp_path / "u.cia"
    p.write_bytes(update(version=2080))
    assert rommlib.cia_info(str(p)) == {"title": UPDATE, "main": "0000000b", "version": 2080, "encrypted": False}
    assert rommlib.n3ds_title(str(p)) == UPDATE
    p.write_bytes(update(encrypted=True))
    assert rommlib.cia_info(str(p))["encrypted"] is True
    for body in (ncch(), cart()):
        p.write_bytes(body)
        assert rommlib.n3ds_title(str(p)) == n3ds.TITLE
    md = rommlib._z3ds_metadata([(b"compressor", b"x"), (b"titleinfo", bytes.fromhex(n3ds.TITLE)[::-1] + b"\0" * 16)])
    p.write_bytes(b"Z3DS" + b"NCSD" + bytes([1, 0]) + (0x20).to_bytes(2, "little") + len(md).to_bytes(4, "little")
                  + b"\0" * 16 + md)
    assert rommlib.n3ds_title(str(p)) == n3ds.TITLE
    p.write_bytes(b"nothing of the kind")
    assert rommlib.n3ds_title(str(p)) is None and rommlib.cia_info(str(p)) is None


# ---------------------------------------------------------------- installing them

def test_the_game_then_its_update_then_its_dlc_are_installed_and_their_cia_files_go(box):
    rom, bodies = _rom(GAME, BOTH)
    d, j = _get(rom, bodies)
    assert box.order == [n3ds.NAME, UP_NAME, DLC_NAME]
    assert j.state == rommlib.Job.DONE and j.message == "Ready to play" and not j.warn
    assert _titles() == {"00040000/%s/content" % LOW: ["00000000.tmd", n3ds.CONTENT + ".app"],
                         "0004000e/%s/content" % LOW: ["00000000.tmd", "0000000b.app"],
                         "0004008c/%s/content" % LOW: ["00000000.tmd", "0000000c.app"]}
    assert _waiting() == [] and not os.path.exists(os.path.join(rommlib.n3ds_root(), "Lorem Ipsum (World)"))
    assert os.listdir(os.path.join(rommlib.ROMS_ROOT, "3ds")) == ["Lorem Ipsum (World).app"]
    files = rommlib.romm_extra_files(rom, "3ds", d.cfg)
    assert rommlib.extras_on_box(rom, files, "3ds")
    here = rommlib.extras_here(rom)                         # what Remove its update and DLC would take
    assert len(here) == 6 and all("0004000e" in p.lower() or "0004008c" in p.lower() for p in here)
    assert rommlib.pending_installs() == {}


def test_get_its_update_and_dlc_installs_them_for_a_game_thats_here(box):
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies, extras=None)
    files = rommlib.romm_extra_files(rom, "3ds", d.cfg)
    assert sorted(_titles()) == ["00040000/%s/content" % LOW] and not rommlib.extras_on_box(rom, files, "3ds")
    d, j = _get(rom, bodies, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and j.message == "Update and 1 DLC ready"
    assert box.order == [n3ds.NAME, UP_NAME, DLC_NAME] and _waiting() == []
    assert rommlib.extras_on_box(rom, files, "3ds")
    d, j = _get(rom, bodies, extras="only", d=d)             # asked again: nothing is fetched or installed twice
    assert box.order == [n3ds.NAME, UP_NAME, DLC_NAME] and j.message == "Update and 1 DLC ready"


def test_a_game_kept_as_a_cartridge_image_gets_them_too(box):
    name = "Lorem Ipsum (World).cci"
    rom, bodies = _rom(cart(), BOTH, name=name)
    d, j = _get(rom, bodies, cfg={"z3ds": False})
    assert box.order == [UP_NAME, DLC_NAME] and j.message == "Ready to play"
    assert sorted(_titles()) == ["0004000e/%s/content" % LOW, "0004008c/%s/content" % LOW]
    assert os.listdir(os.path.join(rommlib.ROMS_ROOT, "3ds")) == [name]
    d.library.uninstall({"id": 7, "fs_name": name}, "3ds")
    assert _titles() == {} and os.listdir(os.path.join(rommlib.ROMS_ROOT, "3ds")) == []


@pytest.mark.parametrize("game", ["cia", "cart"])
def test_an_update_or_dlc_of_another_game_is_refused(box, game):
    other = "0bcfff00"
    extras = [("update", UP_NAME, update(title="0004000e" + other)), ("dlc", DLC_NAME, dlc())]
    rom, bodies = _rom(GAME if game == "cia" else cart(), extras, name=n3ds.NAME if game == "cia" else "Lorem Ipsum (World).cci")
    d, j = _get(rom, bodies, cfg={"z3ds": False})
    assert j.state == rommlib.Job.DONE and j.message == "Ready to play, but %s stays packed: isn't an update or an add-on" % UP_NAME
    assert UP_NAME not in box.order and "0004000e/%s/content" % other not in _titles()
    assert "0004008c/%s/content" % LOW in _titles() and _waiting() == [UP_NAME]      # its DLC went in; the stray file is kept
    assert not rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")


def test_for_a_game_whose_title_cant_be_read_nothing_is_installed_and_the_files_are_kept(box):
    name = "Lorem Ipsum (World).3ds"                     # (not a game file Azahar's title can be read from)
    extras = [("update", UP_NAME, update(title="0004000e0bcfff00")), ("dlc", DLC_NAME, dlc())]
    rom, bodies = _rom(b"junk" * 500, extras, name=name)
    d, j = _get(rom, bodies, cfg={"z3ds": False})
    assert j.state == rommlib.Job.DONE and j.message == "Ready to play, but %s stays packed: can't read it (%s)" % (DLC_NAME, name)
    assert box.order == [] and _titles() == {}           # neither another game's update nor what may be its own
    assert _waiting() == sorted([UP_NAME, DLC_NAME]) and rommlib._azahar._az_load() == {}
    d.library.uninstall({"id": 7, "fs_name": name}, "3ds")
    assert _titles() == {} and _waiting() == []


def test_a_cia_thats_a_game_is_not_installed_as_an_update(box):
    rom, bodies = _rom(GAME, [("update", UP_NAME, n3ds.build_cia(title="00040000" + LOW, content="0000000b"))])
    d, j = _get(rom, bodies)
    assert "stays packed: isn't an update or an add-on" in j.message and box.order == [n3ds.NAME]
    assert _titles()["00040000/%s/content" % LOW] == ["00000000.tmd", n3ds.CONTENT + ".app"]   # the game's own, untouched


def test_a_title_azahar_holds_that_the_app_didnt_install_is_never_installed_over(box):
    theirs = os.path.join(rommlib.azahar_content(UPDATE), "00000003.tmd")
    os.makedirs(os.path.dirname(theirs))
    open(theirs, "wb").write(b"an update installed by hand")
    rom, bodies = _rom(GAME, BOTH)
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play, but %s stays packed: is in Azahar already (title/0004000e/%s)" % (UP_NAME, LOW)
    assert box.order == [n3ds.NAME, DLC_NAME] and open(theirs, "rb").read() == b"an update installed by hand"
    assert _titles()["0004000e/%s/content" % LOW] == ["00000003.tmd"] and _waiting() == [UP_NAME]
    assert rommlib.remove_extras(rom) > 0                   # Remove takes the app's DLC and the kept .cia, not theirs
    assert open(theirs, "rb").read() == b"an update installed by hand" and _waiting() == []
    assert "0004008c/%s/content" % LOW not in _titles()


def test_an_encrypted_or_refused_cia_is_kept_with_the_reason(box):
    rom, bodies = _rom(GAME, [("update", UP_NAME, update(encrypted=True)), ("dlc", DLC_NAME, dlc(fill=b"BROKEN"))])
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play, but %s stays packed: an encrypted .cia: Azahar installs decrypted ones only" % UP_NAME
    assert box.order == [n3ds.NAME, DLC_NAME] and _waiting() == [DLC_NAME, UP_NAME]
    assert sorted(_titles()) == ["00040000/%s/content" % LOW]                 # nothing of the failed one stays
    assert "CIA is invalid" in open(rommlib.LOG_PATH).read()
    assert sorted(json.load(open(os.path.join(rommlib.DATA_DIR, "azahar.json")))) == ["7"]
    rommlib.remove_extras(rom)
    assert _waiting() == []


def test_with_no_room_for_the_install_azahar_isnt_started_for_them(box, monkeypatch):
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies, extras=None)
    monkeypatch.setattr(rommlib.Downloader, "_free_bytes", lambda self, p: 100 if "azahar-emu" in p else 1 << 40)
    d, j = _get(rom, bodies, extras="only", d=d)
    assert "stays packed" in j.message and "more room is needed to install it" in j.message
    assert box.order == [n3ds.NAME] and _waiting() == [DLC_NAME, UP_NAME]


def test_they_are_never_installed_while_a_game_runs_and_go_in_once_it_has_ended(box, monkeypatch):
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies, extras=None)
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/snes/Dolor.sfc")
    d, j = _get(rom, bodies, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and box.order == [n3ds.NAME]
    assert _waiting() == [DLC_NAME, UP_NAME] and list(rommlib.pending_installs()) == ["7"]
    assert not rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")
    assert d.install_pending() == 0 and box.order == [n3ds.NAME]
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "azahar_running", lambda: True)
    assert d.install_pending() == 0 and box.order == [n3ds.NAME]              # Azahar is open
    monkeypatch.setattr(rommlib, "azahar_running", lambda: False)
    assert d.install_pending() == 1 and rommlib.pending_installs() == {}
    assert box.order == [n3ds.NAME, UP_NAME, DLC_NAME] and _waiting() == []
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")


# ---------------------------------------------------------------- which version

def test_of_several_updates_only_the_newest_by_its_own_version_is_installed(box):
    ups = [("update", "Lorem (Update) (A).cia", update(2080, fill=b"n")), ("update", "Lorem (Update) (B).cia", update(1040)),
           ("update", "Lorem (Update) (C).cia", update(16))]
    rom, bodies = _rom(GAME, ups)
    d, j = _get(rom, bodies)
    assert box.order == [n3ds.NAME, "Lorem (Update) (A).cia"] and j.message == "Ready to play"
    assert rommlib.azahar_version(UPDATE) == 2080 and _waiting() == []        # the older ones are left out, and go
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")


def test_an_older_update_never_goes_over_a_newer_one(box):
    rom, bodies = _rom(GAME, [("update", UP_NAME, update(2080, fill=b"n"))])
    d, _ = _get(rom, bodies)
    new = open(os.path.join(rommlib.azahar_content(UPDATE), "0000000b.app"), "rb").read()
    rom, bodies = _rom(GAME, [("update", "Lorem (Update) (old).cia", update(1040))])       # RomM's is older now
    d, j = _get(rom, bodies, extras="only", d=d)
    assert box.order == [n3ds.NAME, UP_NAME] and j.message == "Update ready"
    assert open(os.path.join(rommlib.azahar_content(UPDATE), "0000000b.app"), "rb").read() == new
    assert rommlib.azahar_version(UPDATE) == 2080 and _waiting() == []
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")


def test_a_newer_update_replaces_the_apps_own_older_one(box):
    rom, bodies = _rom(GAME, [("update", UP_NAME, update(1040))])
    d, _ = _get(rom, bodies)
    rom, bodies = _rom(GAME, [("update", "Lorem (Update) (new).cia", update(2080, fill=b"n"))])
    d, j = _get(rom, bodies, extras="only", d=d)
    assert box.order[-1] == "Lorem (Update) (new).cia" and rommlib.azahar_version(UPDATE) == 2080
    assert len(rommlib.extras_here(rom)) == 3 and _waiting() == []            # one update title, the app's


def test_of_two_dlc_files_for_one_title_one_goes_in(box):
    # Azahar replaces a title by whichever .cia it's given: the newer (then the bigger) one is the one kept
    rom, bodies = _rom(GAME, [("dlc", "Lorem (DLC) (A).cia", dlc(version=16, fill=b"d")), ("dlc", "Lorem (DLC) (B).cia", dlc(version=32, fill=b"e"))])
    d, j = _get(rom, bodies)
    assert box.order == [n3ds.NAME, "Lorem (DLC) (B).cia"] and j.message == "Ready to play" and _waiting() == []
    assert rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")


# ---------------------------------------------------------------- removing them

def test_remove_takes_exactly_what_was_installed_and_never_a_save_or_anothers_title(box):
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies)
    save = os.path.join(os.path.dirname(rommlib.azahar_content(n3ds.TITLE)), "data", "00000001", "save.bin")
    extdata = os.path.join(os.path.dirname(rommlib.azahar_content(DLC)), "data", "kept.bin")
    hand = os.path.join(rommlib.azahar_content("0004000e0bcfff00"), "00000000.tmd")
    ticket = os.path.join(rommlib.azahar_tickets(), UPDATE.upper() + ".0004111122223333.tik")
    for p in (save, extdata, hand, ticket):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(b"theirs")
    assert rommlib.remove_extras(rom) > 0
    assert _titles() == {"00040000/%s/content" % LOW: ["00000000.tmd", n3ds.CONTENT + ".app"],
                         "00040000/%s/data/00000001" % LOW: ["save.bin"], "0004008c/%s/data" % LOW: ["kept.bin"],
                         "0004000e/0bcfff00/content": ["00000000.tmd"]}
    assert sorted(os.listdir(rommlib.azahar_tickets())) == sorted(
        [n3ds.TITLE.upper() + ".0004AAAABBBBCCCC.tik", os.path.basename(ticket)])
    assert rommlib.extras_here(rom) == [] and sorted(json.load(open(os.path.join(rommlib.DATA_DIR, "azahar.json")))) == ["7"]
    link = os.path.join(rommlib.ROMS_ROOT, "3ds", "Lorem Ipsum (World).app")
    assert os.path.samefile(link, os.path.join(rommlib.azahar_content(n3ds.TITLE), n3ds.CONTENT + ".app"))   # the game stays
    assert not rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")


def test_deleting_the_game_takes_its_update_and_dlc_and_leaves_its_saves(box):
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies)
    save = os.path.join(os.path.dirname(rommlib.azahar_content(n3ds.TITLE)), "data", "00000001", "save.bin")
    os.makedirs(os.path.dirname(save))
    open(save, "wb").write(b"a save")
    d.library.uninstall({"id": 7, "fs_name": n3ds.NAME}, "3ds")
    assert _titles() == {"00040000/%s/data/00000001" % LOW: ["save.bin"]}
    assert os.listdir(rommlib.azahar_tickets()) == [] and os.listdir(os.path.join(rommlib.ROMS_ROOT, "3ds")) == []
    assert json.load(open(os.path.join(rommlib.DATA_DIR, "azahar.json"))) == {}


def test_the_lists_size_a_game_with_its_update_and_dlc_as_deleting_it_frees(box, monkeypatch):
    from rbui.screens.box_data import installed_games
    from rbui.screens.space import freeable_games
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies)
    link = os.path.join(rommlib.ROMS_ROOT, "3ds", "Lorem Ipsum (World).app")
    lib = rommlib.Library()
    monkeypatch.setattr(rommlib, "es_game_list", lambda systems=None: [
        {"system": "3ds", "path": link, "name": "Lorem Ipsum", "playcount": 0, "lastplayed": ""}])
    (on_box,), (free_up,) = installed_games(lib), freeable_games(lib)
    assert on_box["size"] == free_up["size"] > os.path.getsize(link) + 2 * 0x400      # its update and DLC count
    # (the game's page gives the game alone: its update and DLC have a row of their own there)
    assert rommlib.box_copy(lib, {"id": 7, "fs_name": n3ds.NAME}, "3ds")["size"] == os.path.getsize(link)
    assert lib.uninstall({"id": 7, "fs_name": n3ds.NAME}, "3ds")[1] == on_box["size"]   # what deleting it frees


def test_a_file_changed_since_the_install_is_no_longer_the_apps(box):
    rom, bodies = _rom(GAME, BOTH)
    d, _ = _get(rom, bodies)
    app = os.path.join(rommlib.azahar_content(UPDATE), "0000000b.app")
    open(app, "wb").write(b"replaced by hand in Azahar")
    rommlib.remove_extras(rom)
    assert _titles()["0004000e/%s/content" % LOW] == ["0000000b.app"]
    assert "0004008c/%s/content" % LOW not in _titles()


def test_an_install_the_app_was_killed_during_is_taken_away_by_remove(box, monkeypatch):
    rom, bodies = _rom(GAME, [("update", UP_NAME, update())])
    d, _ = _get(rom, bodies, extras=None)
    real = rommlib._az_run

    def run(exe, cia):
        real(exe, cia)
        raise n3ds._Killed()
    monkeypatch.setattr(rommlib, "_az_run", run)
    with pytest.raises(n3ds._Killed):
        _get(rom, bodies, extras="only", d=d)
    assert "0004000e/%s/content" % LOW in _titles() and _waiting() == [UP_NAME]
    assert not rommlib.extras_on_box(rom, rommlib.romm_extra_files(rom, "3ds", d.cfg), "3ds")
    assert rommlib.remove_extras(rom) > 0
    assert sorted(_titles()) == ["00040000/%s/content" % LOW] and _waiting() == []


# ---------------------------------------------------------------- what the menus say

def test_the_menus_say_azahar_installs_them_and_where(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    try:
        assert app.extras_where("3ds") == "saves/3ds/azahar-emu/sdmc"
        assert app.extras_note("3ds") == "installed through Azahar in saves/3ds/azahar-emu/sdmc"
        went = []
        app.eden_first(lambda: went.append(1), "3ds")       # (no question about Eden for a 3DS game)
        assert went == [1] and app.modal is None
    finally:
        rb.apply_theme("default")
