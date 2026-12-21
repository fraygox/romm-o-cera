"""A patch RomM keeps with a game, put beside the game on the box so RetroArch applies it as
the game starts (romm/patches.py): which of RomM's files count, where the file goes and under
what name, that it's the app's own (recorded, deleted with the game, never over another's),
one patch a game, and the game page's Patches menu."""
import hashlib
import os

import pytest

import rommlib
from test_achievements import app, _page, _rom, _entries, _draw  # noqa: F401  (fixture and helpers)

DEFAULTS = "nes:\n  emulator: libretro\n  core:     fceumm\nsnes:\n  emulator: libretro\n  core:     snes9x\n" \
           "n64:\n  emulator: mupen64plus\n  core:     glide64mk2\n"
IPS = b"PATCH" + b"\x00\x00\x10\x00\x02\x80\xfe" + b"EOF"
BPS = b"BPS1" + bytes(range(40))
GAME = "Lorem Kart (World)"
FOLDER = "roms/nes/" + GAME


def _file(i, name, cat="patch", sub="patch", data=IPS, **kw):
    path = "/".join(p for p in (FOLDER, sub) if p)
    return dict({"id": i, "file_name": name, "file_size_bytes": len(data), "category": cat, "missing_from_fs": False,
                 "full_path": path + "/" + name, "md5_hash": hashlib.md5(data).hexdigest(), "_data": data}, **kw)


def _game(*files, rid=5):
    """A cart kept in a folder in RomM, as a game with a patch/ folder always is."""
    return {"id": rid, "name": "Lorem Kart", "platform_id": 7, "fs_name": GAME, "fs_name_no_ext": GAME, "fs_extension": "",
            "full_path": FOLDER, "has_multiple_files": False, "has_nested_single_file": True,
            "files": [_file(50, GAME + ".zip", "game", "", b"zip")] + list(files)}


class Api:
    """RomM's file route, from the records' own bytes."""
    base = "http://romm.invalid"

    def __init__(self, rom):
        self.files, self.asked = {f["id"]: f for f in rom["files"]}, []

    def rom_file(self, file_id, name, cap):
        self.asked.append((file_id, name))
        return self.files[file_id]["_data"]


@pytest.fixture
def box(isolated, monkeypatch):
    """A box that starts NES games with Batocera's default core, no game running, and a cart
    the app downloaded as roms/nes/<GAME>.zip."""
    main = isolated / "defaults.yml"
    main.write_text(DEFAULTS)
    monkeypatch.setattr(rommlib, "EMULATOR_DEFAULTS", ((str(main), str(isolated / "defaults-arch.yml")),))
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "load_es_systems", lambda *a, **k: {"nes": {".nes", ".zip", ".7z"}, "n64": {".z64", ".zip"}})
    lib = rommlib.Library()

    class Box:
        def put(self, rom, system="nes", name=GAME + ".zip"):
            p = os.path.join(rommlib.ROMS_ROOT, system, name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(b"cart")
            lib.mark(rom, system, [p])
            return p

        def beside(self, system="nes"):
            return sorted(n for n in os.listdir(os.path.join(rommlib.ROMS_ROOT, system)) if not n.endswith(".zip"))
    b = Box()
    b.lib = lib
    return b


def _pick(rom, name):
    return next(p for p in rommlib.romm_patches(rom) if p["name"] == name)


def test_only_patches_retroarch_applies_that_are_not_already_the_game_s_files_count():
    rom = _game(_file(51, "Zeta Fix.ips"), _file(52, "alpha hack.BPS", sub="hack", data=BPS), _file(53, "Readme.txt"),
                _file(54, "Old.xdelta"), _file(55, "Lost.ips", missing_from_fs=True), _file(56, "Guide.ips", cat="manual"),
                _file(57, GAME + ".ips", sub=""), _file(58, "Empty.ips", file_size_bytes=0),
                _file(59, "Huge.ups", file_size_bytes=rommlib.PATCH_MAX + 1), _file(60, ".ips"), "junk")
    got = rommlib.romm_patches(rom)
    assert [(p["id"], p["name"], p["format"]) for p in got] == [(52, "alpha hack", "BPS"), (51, "Zeta Fix", "IPS")]
    assert got[1]["size"] == len(IPS) and got[1]["md5"] == hashlib.md5(IPS).hexdigest()
    # the one beside the game came down with the game (it's one of its files): not offered again
    assert GAME + ".ips" in [f["file_name"] for f in rommlib.romm_game_files(dict(rom, files=rom["files"][:-1]))]
    assert rommlib.romm_patches(dict(rom, id=-50)) == []            # a version kept in the game's folder: no record of its own
    assert rommlib.romm_patches({"id": 1}) == [] and rommlib.romm_patches({"id": 1, "files": None}) == []


def test_the_patch_goes_beside_the_game_under_the_game_s_name_and_is_the_app_s(box):
    rom = _game(_file(51, "Bug Fix (v1.1).ips"))
    game = box.put(rom)
    api = Api(rom)
    assert rommlib.patch_state(box.lib, rom, "nes") == {"on": None, "came": None, "theirs": None, "save": None}
    path, how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix (v1.1)"))
    assert how == rommlib.PATCH_ON and path == os.path.splitext(game)[0] + ".ips"      # the archive's name, not the cart's
    assert open(path, "rb").read() == IPS and api.asked == [(51, "Bug Fix (v1.1).ips")]
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix (v1.1)"
    rec = box.lib.snapshot()["5"]
    assert rec["paths"] == [game] and list(rec["files"]) == [game]      # the game's own files are as they were
    assert rommlib.own_patch(rec) == path
    # EmulationStation lists no patch, and the app doesn't take it for a game or for the game
    assert not rommlib.is_game_name(os.path.basename(path), "nes")
    assert rommlib.play_target(box.lib, rom, "nes")[0] == game
    assert rommlib.Library().is_installed(rom, "nes")


def test_one_patch_a_game_and_off_again(box):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    api = Api(rom)
    rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    path, how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode"))
    assert how == rommlib.PATCH_ON and box.beside() == [GAME + ".bps"]                  # the earlier one went
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Hard Mode"
    assert rommlib.remove_patch(box.lib, rom, "nes") == (path, rommlib.PATCH_OFF)
    assert box.beside() == [] and "patch" not in box.lib.snapshot()["5"]
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] is None
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)       # nothing on: nothing happens


@pytest.mark.parametrize("theirs", [GAME + ".ips", GAME + ".bps", GAME + ".ups"])
def test_a_patch_the_app_did_not_put_there_is_never_replaced(box, theirs):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    own = os.path.join(os.path.dirname(game), theirs)
    open(own, "wb").write(b"the owner's")
    api = Api(rom)
    assert rommlib.patch_state(box.lib, rom, "nes")["theirs"] == own
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix")) == (own, rommlib.PATCH_THEIRS)
    assert box.beside() == [theirs] and open(own, "rb").read() == b"the owner's" and api.asked == []
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)
    box.lib.uninstall(rom, "nes")
    assert box.beside() == [theirs]                          # the game went, their patch stays


def test_the_app_s_patch_changed_by_the_owner_is_theirs_from_then_on(box):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    api = Api(rom)
    path, _how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    os.remove(path)
    open(path, "wb").write(b"PATCH" + b"their own patch" + b"EOF")
    st = rommlib.patch_state(box.lib, rom, "nes")
    assert st["on"] is None and st["theirs"] == path
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode")) == (path, rommlib.PATCH_THEIRS)
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)
    box.lib.uninstall(rom, "nes")
    assert box.beside() == [GAME + ".ips"]


@pytest.mark.parametrize("wrong", ["md5", "size", "not a patch"])
def test_bytes_that_are_not_the_patch_romm_lists_are_not_written(box, wrong):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    api = Api(rom)
    kept, _how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode"))
    patch = _pick(rom, "Bug Fix")
    api.files[51]["_data"] = {"md5": IPS[:-4] + b"!EOF", "size": IPS + b"more", "not a patch": b"<html>no</html>"}[wrong]
    if wrong == "not a patch":                                # (RomM gave no size to hold it to, and its hash is of these bytes)
        patch = dict(patch, size=0, md5=hashlib.md5(b"<html>no</html>").hexdigest())
    assert rommlib.apply_patch(api, box.lib, rom, "nes", patch) == (None, rommlib.PATCH_BAD)
    assert box.beside() == [GAME + ".bps"] and rommlib.patch_state(box.lib, rom, "nes")["on"] == "Hard Mode"   # as it was
    assert open(kept, "rb").read() == BPS


def test_the_patch_is_deleted_with_the_game(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    notes = os.path.join(os.path.dirname(game), GAME + ".txt")
    open(notes, "w").write("the owner's notes")
    rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    gone, freed = box.lib.uninstall(rom, "nes")
    assert gone == [game] and freed == len(b"cart") + len(IPS)
    assert box.beside() == [GAME + ".txt"] and "5" not in box.lib.snapshot()


@pytest.mark.parametrize("theirs", [None, "notes.txt"])
def test_a_game_kept_in_a_folder_gets_its_patch_in_the_folder_and_both_go_together(box, theirs):
    """What a game with a patch/ folder is on the box: RomM keeps it in a folder, and the app
    puts its one cart in a folder of the game's name (the record: the folder, and the file)."""
    rom = _game(_file(51, "Bug Fix.ips"))
    folder = os.path.join(rommlib.ROMS_ROOT, "nes", GAME)
    cart = os.path.join(folder, GAME + ".nes")
    os.makedirs(folder)
    open(cart, "wb").write(b"cart")
    if theirs:
        open(os.path.join(folder, theirs), "w").write("the owner's")
    box.lib.mark(rom, "nes", [folder], files=[cart])
    path, how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    assert how == rommlib.PATCH_ON and path == os.path.join(folder, GAME + ".ips")
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix"
    box.lib.uninstall(rom, "nes")
    assert (os.listdir(folder) == [theirs]) if theirs else not os.path.exists(folder)


def test_a_game_downloaded_again_keeps_its_patch_noted(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    path, _how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    box.lib.mark(rom, "nes", [game])                          # the record written anew, the same file name
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix"
    box.lib.uninstall(rom, "nes")
    assert not os.path.exists(path)


def test_a_save_on_the_box_is_told(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    box.put(rom)
    save = os.path.join(rommlib.SAVES_ROOT, "nes", GAME + ".srm")
    os.makedirs(os.path.dirname(save))
    open(save, "wb").write(b"save")
    assert rommlib.patch_state(box.lib, rom, "nes")["save"] == save
    path, how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    assert how == rommlib.PATCH_ON and open(save, "rb").read() == b"save"     # never touched


def test_only_games_a_patch_would_be_applied_to(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    api = Api(rom)
    patch = _pick(rom, "Bug Fix")
    assert rommlib.patch_state(box.lib, rom, "nes") is None               # not on the box
    assert rommlib.apply_patch(api, box.lib, rom, "nes", patch) == (None, rommlib.PATCH_NOT)
    p = os.path.join(rommlib.ROMS_ROOT, "nes", GAME + ".zip")             # there, but not the app's download
    os.makedirs(os.path.dirname(p))
    open(p, "wb").write(b"theirs")
    assert rommlib.patch_state(box.lib, rom, "nes") is None
    os.remove(p)
    box.put(rom, "n64")                                                   # a system it wasn't checked with
    assert rommlib.patch_state(box.lib, rom, "n64") is None
    box.lib.uninstall(rom, "n64")
    box.put(rom, name=GAME + ".unf")                                      # a file of the system it wasn't seen applied to
    assert rommlib.patch_state(box.lib, rom, "nes") is None
    box.lib.uninstall(rom, "nes")
    box.put(rom)
    assert rommlib.patch_state(box.lib, rom, "nes") is not None
    for conf in ({"nes.core": "mesen"}, {"nes.emulator": "mesen"}, {'nes["%s.zip"].core' % GAME: "nestopia"}):
        monkeypatch.setattr(rommlib, "batocera_conf", lambda conf=conf: conf)     # the box starts it another way
        assert rommlib.patch_state(box.lib, rom, "nes") is None
    monkeypatch.setattr(rommlib, "batocera_conf", lambda: {"nes.core": "fceumm", 'nes["Other.zip"].core': "mesen", "snes.core": "bsnes"})
    assert rommlib.patch_state(box.lib, rom, "nes") is not None
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/nes/x.zip")
    with pytest.raises(rommlib.GameBusy):
        rommlib.apply_patch(api, box.lib, rom, "nes", patch)
    assert api.asked == [] and box.beside() == []


def test_the_mock_lists_patches_as_romm_does_and_gives_them_whole(isolated, fast_mock_url):
    api = rommlib.Api(fast_mock_url, "demo")
    rom = api.rom(api.user_list("playing")["items"][0]["id"])
    assert [f["file_name"] for f in rom["files"] if f["category"] == "patch"] == \
        ["Bug Fix (v1.1).ips", "Hard Mode by lorem_ipsum.bps", "Readme.txt"]
    got = rommlib.romm_patches(rom)
    assert [(p["name"], p["format"]) for p in got] == [("Bug Fix (v1.1)", "IPS"), ("Hard Mode by lorem_ipsum", "BPS")]
    for p in got:
        data = api.rom_file(p["id"], p["file_name"], rommlib.PATCH_MAX)
        assert len(data) == p["size"] and hashlib.md5(data).hexdigest() == p["md5"]
    with pytest.raises(rommlib.RommError):
        api.rom_file(got[0]["id"], got[0]["file_name"], 8)                # more than asked for: refused


def _patch_page(rb, app, box, rom):
    app.platforms = [{"id": 7, "name": "Nintendo Entertainment System", "_system": "nes"}]
    app.platform_by_id = {7: app.platforms[0]}
    app.library = box.lib
    app.api.rom_file = Api(rom).rom_file
    return _page(rb, app, rom)


def test_the_game_page_has_one_patches_row_and_says_which_is_on(rb, app, box):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    page = _patch_page(rb, app, box, rom)
    _draw(app, page)
    assert _entries(app, page).count("Patches") == 1
    page.action("x")
    row = next(e for e in app.modal.entries if e and e[0] == "Patches")
    assert row[1] == "2 in RomM · none on"
    row[2]()
    assert [(e[0], e[1]) for e in app.modal.entries] == [("Bug Fix", "IPS · %s" % rommlib.human_size(len(IPS))),
                                                         ("Hard Mode", "BPS · %s" % rommlib.human_size(len(BPS)))]
    app.modal.entries[1][2]()                                 # Hard Mode: asked first, with what it means for saves
    assert isinstance(app.modal, rb.Confirm) and "Hard Mode" in app.modal.body and "Saves made with the patch" in app.modal.body
    app.modal.action("ok")
    assert box.beside() == [GAME + ".bps"] and page.patch_on() == "Hard Mode"
    assert ("Patch", "Hard Mode") in page.facts(page.record())
    page.action("x")
    row = next(e for e in app.modal.entries if e and e[0] == "Patches")
    assert row[1] == "On: Hard Mode"
    row[2]()
    assert [e and e[0] for e in app.modal.entries] == ["Bug Fix", "Hard Mode", None, "Play without a patch"]
    assert app.modal.entries[1][1] == "On now"
    app.modal.entries[3][2]()                                 # no save here: off at once
    assert app.modal is None or not isinstance(app.modal, rb.Confirm)
    assert box.beside() == [] and page.patch_on() is None


def test_a_save_on_the_box_is_named_before_a_patch_goes_on_or_off(rb, app, box):
    rom = _game(_file(51, "Bug Fix.ips"))
    box.put(rom)
    save = os.path.join(rommlib.SAVES_ROOT, "nes", GAME + ".srm")
    os.makedirs(os.path.dirname(save))
    open(save, "wb").write(b"save")
    page = _patch_page(rb, app, box, rom)
    page.ask_patch(_pick(rom, "Bug Fix"))
    assert "This game has a save on this box" in app.modal.body
    app.modal.action("back")
    assert box.beside() == []                                 # backed out: nothing done
    page.ask_patch(_pick(rom, "Bug Fix"))
    app.modal.action("ok")
    assert box.beside() == [GAME + ".ips"]
    page.ask_no_patch()
    assert isinstance(app.modal, rb.Confirm) and "This game has a save on this box" in app.modal.body
    app.modal.action("ok")
    assert box.beside() == [] and open(save, "rb").read() == b"save"


def test_no_patches_row_without_patches_or_off_the_box(rb, app, box):
    rom = _game(_file(51, "Bug Fix.ips"))
    page = _patch_page(rb, app, box, rom)                     # not on the box
    assert "Patches" not in _entries(app, page)
    bare = _game(_file(53, "Readme.txt"), rid=6)              # on the box, RomM has no patch for it
    box.put(bare, name="Other (World).zip")
    assert "Patches" not in _entries(app, _patch_page(rb, app, box, bare))


# -- the app's patch goes with its game, whichever way the game goes ---------------------------

def _folder_game(box, rom):
    folder = os.path.join(rommlib.ROMS_ROOT, "nes", GAME)
    cart = os.path.join(folder, GAME + ".nes")
    os.makedirs(folder)
    open(cart, "wb").write(b"cart")
    box.lib.mark(rom, "nes", [folder], files=[cart])
    return folder, cart


def test_free_up_space_takes_the_app_s_patch_with_the_game(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    gone, freed = rommlib.delete_game("nes", game, box.lib, pins=rommlib.pin_files([game]), extras=True)
    assert gone == [game] and freed == len(b"cart") + len(IPS)        # counted in what it freed
    assert box.beside() == [] and box.lib.snapshot() == {}
    box.put(rom)                                                      # downloaded again: as a game that never had one
    assert rommlib.patch_state(box.lib, rom, "nes") == {"on": None, "came": None, "theirs": None, "save": None}


def test_free_up_space_takes_a_folder_game_and_its_patch_whole(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    folder, cart = _folder_game(box, rom)
    rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    gone, freed = rommlib.delete_game("nes", cart, box.lib, pins=rommlib.pin_files([cart]), extras=True)
    assert gone == [cart] and freed == len(b"cart") + len(IPS)
    assert not os.path.exists(folder) and box.lib.snapshot() == {} and not box.lib.is_installed(rom, "nes")


@pytest.mark.parametrize("how", ["theirs", "changed"])
def test_free_up_space_leaves_a_patch_that_is_not_the_app_s(box, how):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    path = os.path.splitext(game)[0] + ".ips"
    if how == "changed":
        rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
        os.remove(path)
    open(path, "wb").write(b"PATCH" + b"the owner's own" + b"EOF")
    rommlib.delete_game("nes", game, box.lib, pins=rommlib.pin_files([game]), extras=True)
    assert box.beside() == [GAME + ".ips"] and box.lib.snapshot() == {}


def test_a_game_downloaded_again_under_another_name_loses_the_old_name_s_patch(box):
    """The old copy goes as the new one lands (Downloader._replace_old): its patch, named after
    the old file, would be applied to whatever is next put there under that name."""
    import types
    rom = _game(_file(51, "Bug Fix.ips"))
    old = box.put(rom)
    rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    new = os.path.join(os.path.dirname(old), "Lorem Kart (World) (Rev 1).zip")
    open(new, "wb").write(b"cart 2")
    d = rommlib.Downloader.__new__(rommlib.Downloader)
    d.library, d.es = box.lib, {"nes": {".nes", ".zip"}}
    d._replace_old(types.SimpleNamespace(system="nes", replace=[old], rom=rom, group=None), [new])
    box.lib.mark(rom, "nes", [new])
    assert box.beside() == [] and "patch" not in box.lib.snapshot()["5"]
    assert rommlib.patch_state(box.lib, rom, "nes") == {"on": None, "came": None, "theirs": None, "save": None}


def test_a_record_written_anew_for_another_file_does_not_keep_the_old_file_s_patch(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    old = box.put(rom)
    path, _how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    box.put(rom, name="Lorem Kart (World) (Rev 1).zip")               # (the old file still there: nothing replaced it)
    assert not os.path.exists(path) and "patch" not in box.lib.snapshot()["5"] and os.path.exists(old)


def test_a_record_that_goes_takes_its_patch_whoever_dropped_it(box):
    """The last line of defence: no way of forgetting a game leaves the app's patch behind with
    nothing recording it."""
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    path, _how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    os.remove(game)
    box.lib.update(lambda inst: inst.pop("5"))
    assert not os.path.exists(path)


def test_a_patch_left_by_a_delete_that_was_cut_short_is_not_put_on_the_next_game_of_that_name(box):
    """The game's file went and the box lost power before its record did: another game that
    lands under the same name isn't played with the first one's patch."""
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    path, _how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    os.remove(game)
    other = _game(_file(61, "Other Fix.ips"), rid=9)
    box.put(other)
    assert not os.path.exists(path) and "patch" not in box.lib.snapshot().get("5", {})
    assert rommlib.patch_state(box.lib, other, "nes") == {"on": None, "came": None, "theirs": None, "save": None}


def test_deleting_a_copy_the_owner_changed_takes_the_app_s_patch_too(box):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    path, _how = rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    os.remove(game)
    open(game, "wb").write(b"the owner's own copy")                   # no longer the file the app wrote
    files = box.lib.their_files(rom, "nes")
    assert files == [game]
    gone, freed = box.lib.delete_theirs(rom, "nes", files, rommlib.pin_files(files))
    assert gone == [game] and not os.path.exists(path) and box.beside() == []
    assert "patch" not in box.lib.snapshot().get("5", {})


# -- a patch that lies beside the game in RomM came down with it: one of the game's own files ---

def _came_with(box, more=()):
    """A game RomM keeps in a folder with a patch right beside it (not in patch/): the app
    downloaded both, and recorded both as the game's files."""
    rom = _game(_file(57, GAME + ".ips", sub=""), *more)
    folder = os.path.join(rommlib.ROMS_ROOT, "nes", GAME)
    cart, came = os.path.join(folder, GAME + ".nes"), os.path.join(folder, GAME + ".ips")
    os.makedirs(folder)
    open(cart, "wb").write(b"cart")
    open(came, "wb").write(IPS)
    box.lib.mark(rom, "nes", [folder], files=[cart, came])
    return rom, folder, came


def test_a_patch_that_came_down_with_the_game_is_the_game_s_own_not_someone_else_s(box):
    rom, folder, came = _came_with(box, [_file(51, "Bug Fix.ips")])
    api = Api(rom)
    assert rommlib.patch_state(box.lib, rom, "nes") == {"on": None, "came": came, "theirs": None, "save": None}
    # no other is put beside it (RetroArch would apply only one of them), and nothing is asked of RomM
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix")) == (came, rommlib.PATCH_CAME)
    assert api.asked == [] and sorted(os.listdir(folder)) == [GAME + ".ips", GAME + ".nes"]
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF) and os.path.exists(came)
    box.lib.uninstall(rom, "nes")                             # it goes with the game, as any of its files
    assert not os.path.exists(folder)


def test_a_patch_that_came_with_the_game_and_was_changed_since_is_the_owner_s(box):
    rom, _folder, came = _came_with(box)
    os.remove(came)
    open(came, "wb").write(b"PATCH" + b"their own" + b"EOF")
    st = rommlib.patch_state(box.lib, rom, "nes")
    assert st["came"] is None and st["theirs"] == came


def test_the_game_page_names_the_patch_a_game_came_with_and_offers_no_other(rb, app, box):
    rom, _folder, came = _came_with(box, [_file(51, "Bug Fix.ips")])
    page = _patch_page(rb, app, box, rom)
    _draw(app, page)
    assert ("Patch", GAME + ".ips") in page.facts(page.record())
    page.action("x")
    row = next(e for e in app.modal.entries if e and e[0] == "Patches")
    assert row[1] == "On: " + GAME + ".ips"
    said = []
    app.toast = lambda text, *a, **k: said.append(text)
    row[2]()
    assert said == ["This game's copy in RomM comes with its own patch (%s): no other is put beside it" % (GAME + ".ips")]
    assert not isinstance(app.modal, rb.Confirm) and Api(rom).asked == []
    said.clear()
    page.patch_done((came, rommlib.PATCH_CAME))               # (it landed while the question was up)
    assert said == ["This game's copy in RomM comes with its own patch (%s): no other is put beside it" % (GAME + ".ips")]


def _applied(box, rom, name="Bug Fix"):
    return rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, name))


# --- a patch that won't go keeps its note, and the delete says it was incomplete ---

def _stuck(monkeypatch):
    """A folder nothing can be taken out of: a patch in it can't be removed (the app moves a
    file out before it deletes it, core.take_file)."""
    real = rommlib._core.take_file

    def take(p, aside):
        if str(p).endswith(".ips"):
            raise PermissionError(13, "Permission denied", p)
        return real(p, aside)
    monkeypatch.setattr(rommlib._core, "take_file", take)
    return lambda: monkeypatch.setattr(rommlib._core, "take_file", real)


def test_a_game_downloaded_again_under_another_name_keeps_the_old_patch_noted_until_it_goes(box, monkeypatch):
    """The patch named after the file the game no longer has goes before its note does: one that
    won't go is still the app's (said by mark, taken with the game or at the next patch change)."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    dest = _applied(box, rom)[0]
    free = _stuck(monkeypatch)
    new = os.path.join(os.path.dirname(dest), "Lorem Kart (World) (Rev 1).zip")
    open(new, "wb").write(b"cart 2")
    failed = box.lib.mark(rom, "nes", [new])
    assert [p for p, _e in failed] == [dest] and os.path.exists(dest)
    rec = rommlib.Library().snapshot()["5"]
    assert rommlib.own_patch(rec) == dest and rec["paths"] == [new]
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] is None            # not beside the game as it's named now
    free()
    assert box.lib.mark(rom, "nes", [new]) == []                             # the next time it's written, it goes
    assert not os.path.exists(dest) and "patch" not in box.lib.snapshot()["5"]


def test_a_patch_left_where_another_game_s_file_now_is_keeps_its_note_until_it_goes(box, monkeypatch):
    """A game whose file went without its record left the app's patch; another game lands under
    that name. The patch goes first and its note only then: one that won't go stays that
    record's, never the owner's."""
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = _applied(box, rom)[0]
    os.unlink(game)
    box.lib.update(lambda inst: inst["5"].update(paths=[], files={}))        # (a delete cut short: the record of no file)
    free = _stuck(monkeypatch)
    other = {"id": 6, "name": "Ipsum Kart", "fs_name": os.path.basename(game)}
    open(game, "wb").write(b"another cart")
    failed = box.lib.mark(other, "nes", [game])
    assert [p for p, _e in failed] == [dest] and rommlib.own_patch(rommlib.Library().snapshot()["5"]) == dest
    free()
    assert box.lib.mark(other, "nes", [game]) == []
    assert not os.path.exists(dest) and "patch" not in box.lib.snapshot().get("5", {})


def test_a_delete_whose_patch_won_t_go_says_so_and_the_patch_stays_the_app_s(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = _applied(box, rom)[0]
    free = _stuck(monkeypatch)
    with pytest.raises(rommlib.UninstallIncomplete) as e:
        box.lib.uninstall(rom, "nes")
    assert GAME + ".ips" in str(e.value) and e.value.paths == [game] and not os.path.exists(game)
    rec = rommlib.Library().snapshot()["5"]
    assert rommlib.own_patch(rec) == dest and rec["paths"] == []           # still noted: never the owner's
    assert not rommlib.Library().is_installed(rom, "nes") and not rommlib.Library().downloaded(rom)
    # still stuck: asked again, it's tried again and still noted
    with pytest.raises(rommlib.UninstallIncomplete) as e:
        box.lib.uninstall(rom, "nes")
    assert GAME + ".ips" in str(e.value) and (e.value.paths, e.value.freed) == ([], 0)
    assert rommlib.own_patch(box.lib.snapshot()["5"]) == dest
    # the game downloaded again: the patch is its own, on, and can be taken off
    box.put(rom)
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix"
    assert rommlib.patch_state(box.lib, rom, "nes")["theirs"] is None
    free()
    assert box.lib.uninstall(rom, "nes")[0] == [game]
    assert "5" not in box.lib.snapshot() and not os.path.exists(dest)


def test_a_delete_asked_again_finishes_with_the_patch_that_was_left(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    box.put(rom)
    dest = _applied(box, rom)[0]
    free = _stuck(monkeypatch)
    with pytest.raises(rommlib.UninstallIncomplete):
        box.lib.uninstall(rom, "nes")
    free()
    assert box.lib.uninstall(rom, "nes") == ([], len(IPS))            # what the patch took is counted as freed
    assert not os.path.exists(dest) and "5" not in box.lib.snapshot()
    assert box.lib.uninstall(rom, "nes") == ([], 0)


def test_a_record_dropped_any_way_stays_while_its_patch_won_t_go(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = _applied(box, rom)[0]
    free = _stuck(monkeypatch)
    os.unlink(game)
    box.lib.update(lambda inst: inst.pop("5", None))
    assert rommlib.own_patch(rommlib.Library().snapshot()["5"]) == dest
    free()
    box.lib.update(lambda inst: inst.pop("5", None))
    assert "5" not in rommlib.Library().snapshot() and not os.path.exists(dest)


def test_a_game_deleted_from_the_box_s_list_says_when_its_patch_stayed(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = _applied(box, rom)[0]
    _stuck(monkeypatch)
    with pytest.raises(rommlib.DeleteIncomplete) as e:
        rommlib.delete_game("nes", game, library=box.lib)
    assert GAME + ".ips" in str(e.value) and not os.path.exists(game)
    assert rommlib.own_patch(rommlib.Library().snapshot()["5"]) == dest


# --- the record says the patch is the app's before RetroArch can see it; one change at a time ---

class Cut(BaseException):
    """The app stopped here (nothing after it runs)."""


def _nes():
    return sorted(os.listdir(os.path.join(rommlib.ROMS_ROOT, "nes")))


def test_a_patch_whose_record_can_t_be_written_is_never_left_beside_the_game(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    box.put(rom)
    real = rommlib.Library.update

    def full(self, fn):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib.Library, "update", full)
    with pytest.raises(OSError):
        _applied(box, rom)
    assert box.beside() == []                          # no patch RetroArch would apply, nothing staged
    monkeypatch.setattr(rommlib.Library, "update", real)
    assert rommlib.patch_state(box.lib, rom, "nes")["theirs"] is None
    assert _applied(box, rom)[1] == rommlib.PATCH_ON and box.beside() == [GAME + ".ips"]


def test_a_patch_that_can_t_be_given_its_name_leaves_nothing_and_no_note(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    box.put(rom)

    def broken(tmp, dest, over=False):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(rommlib._patches, "_publish", broken)
    with pytest.raises(OSError):
        _applied(box, rom)
    assert box.beside() == [] and "patch" not in box.lib.snapshot()["5"]


IPS2 = b"PATCH" + b"\x00\x00\x20\x00\x01\x7f" + b"EOF"
OWNERS = b"PATCHthe owner'sEOF"
_START = {"none": None, "other": "Hard Mode", "same": "Old Fix"}      # the app's patch that's on before the change
# what goes wrong while "Bug Fix" (.ips) is put on -> (what apply_patch does: an answer, or the
# error it raises; which patch is on right after, "old" or "new"; per start where it differs)
_STEPS = {
    "the staged file can't be written (disk full)": (OSError, "old"),
    "stopped once staged, before the record": ("cut", "old"),
    "the record can't be written": (OSError, "old"),
    "stopped once recorded, before the name": ("cut", "old"),
    "stopped once recorded, and the owner replaced the staged file": ("cut", "old"),
    "the owner put a patch under the name meanwhile": (rommlib.PATCH_THEIRS, {"none": None, "other": "old", "same": None}),
    "the drive names no whole file in one step": (rommlib.PATCH_NOT, "old"),
    "giving the name fails": (OSError, "old"),
    "the app's folder turns out to be another drive": (rommlib.PATCH_ON, "new"),
    "stopped once named, before tidying": ("cut", "new"),
    "stopped once named, and the owner replaced the patch": ("cut", {"none": None, "other": "old", "same": None}),
    "the earlier patch won't go": ({"none": rommlib.PATCH_ON, "other": OSError, "same": rommlib.PATCH_ON},
                                   {"none": "new", "other": "old", "same": "new"}),
    "the staged file won't go": (rommlib.PATCH_ON, "new"),
    "another program replaces the earlier patch between the look at it and its removal": (rommlib.PATCH_ON, "new"),
    "another program replaces the patch between the look at it and the new one taking its name":
        (rommlib.PATCH_THEIRS, {"none": None, "other": "old", "same": None}),
    "the record can't be read once the patch is on": (rommlib.PATCH_ON, "new"),
    "the drive says it swapped two names and wrote one over the other": (rommlib.PATCH_ON, "new"),
}


@pytest.mark.parametrize("place", ["app", "beside"])
@pytest.mark.parametrize("start", sorted(_START))
@pytest.mark.parametrize("step", sorted(_STEPS))
def test_a_patch_change_stopped_or_failing_at_any_step_keeps_every_promise(box, monkeypatch, place, start, step):
    """romm/patches.py's five promises, after each thing that can go wrong at each step of a
    change, wherever the bytes are staged (the app's own folder, the game's), with no patch on
    before, one under another name, one under the same name; then after the app starts again,
    and after the next change."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS), _file(53, "Old Fix.ips", data=IPS2))
    game = box.put(rom)
    nes, own = os.path.dirname(game), rommlib._library.patch_stage_dir()
    os.makedirs(own, exist_ok=True)
    dest = os.path.splitext(game)[0] + ".ips"
    P = rommlib._patches
    if place == "beside":
        monkeypatch.setattr(P, "_stage_folders", lambda d: [os.path.dirname(d)])
    old = _applied(box, rom, _START[start])[0] if _START[start] else None
    names = {"old": _START[start], "new": "Bug Fix", None: None}
    owner, staged = {}, []                 # the owner's files (path: bytes); every file the app staged

    def owners(p):
        """The owner puts a file of their own at p (in place of what's there)."""
        if os.path.lexists(p):
            os.unlink(p)
        open(p, "wb").write(OWNERS)
        os.utime(p, ns=(1, 1))             # (never the file the app wrote, even should it get its inode)
        owner[p] = OWNERS

    def holds():
        rec = rommlib.Library().snapshot()["5"]
        mine = rommlib._library.patch_files(rec)
        for n in os.listdir(nes):
            p = os.path.join(nes, n)
            if p in owner or p == game:
                continue
            if n.endswith(rommlib.SOFT_PATCH_EXTS):
                assert p in mine, "2: a patch RetroArch sees that the record doesn't tell as the app's: " + n
                assert open(p, "rb").read() in (IPS, IPS2, BPS), "3: part of a patch under the game's name"
            else:
                assert n.startswith(".romm-patch-") and n.endswith(".tmp") and p in staged, "4: " + n
        for p, data in owner.items():
            assert open(p, "rb").read() == data, "1: the owner's file touched: " + p

    def on():
        return rommlib.patch_state(rommlib.Library(), rom, "nes")["on"]

    real_stage, real_publish, real_remove, real_take = P._stage, P._publish, os.remove, rommlib._core.take_file

    def stage(folder, rid, data):
        if step.startswith("the staged file can't be written"):
            raise OSError(28, "No space left on device")
        got = real_stage(folder, rid, data)
        staged.append(got[0])
        if step.startswith("stopped once staged"):
            raise Cut()
        if step.startswith("the owner put a patch"):
            owners(dest)
        if step == "the record can't be written":
            def full(self, fn):
                raise OSError(28, "No space left on device")
            ctx[0].setattr(rommlib.Library, "update", full)
        return got

    def publish(tmp, d, over=None):
        if step.startswith("stopped once recorded"):
            raise Cut()
        if step.startswith("another program replaces the patch"):
            owners(dest)                   # (after every look the app had at what has the name)
        if step == "giving the name fails":
            raise OSError(5, "Input/output error")
        if step.startswith("the app's folder turns out") and os.path.dirname(tmp) == own:
            raise OSError(18, "Invalid cross-device link")
        got = real_publish(tmp, d, over)
        if step.startswith("stopped once named"):
            raise Cut()
        if step.startswith("the record can't be read"):
            def unreadable(self, fn):
                raise rommlib.LibraryUnreadable("installed.json can't be read right now")
            ctx[0].setattr(rommlib.Library, "update", unreadable)
        return got

    def replaced(p):
        # the instant the app, having looked at its earlier patch, goes to remove it
        if step.startswith("another program replaces the earlier patch") and p == old and old != dest and p not in owner:
            owners(p)

    def take(p, aside):
        p = os.fspath(p)
        if (step == "the earlier patch won't go" and p == old and old != dest) \
                or (step == "the staged file won't go" and p in staged):
            raise PermissionError(13, "Permission denied", p)
        replaced(p)
        return real_take(p, aside)

    def remove(p, *a, **k):
        replaced(os.fspath(p))             # (a removal by the name itself would take the other program's file)
        return real_remove(p, *a, **k)

    want, then = [w[start] if isinstance(w, dict) else w for w in _STEPS[step]]
    with monkeypatch.context() as m:
        ctx = [m]
        m.setattr(P, "_stage", stage)
        m.setattr(P, "_publish", publish)
        m.setattr(os, "remove", remove)
        m.setattr(rommlib._core, "take_file", take)
        if step.startswith("the drive names no whole file"):
            _no_links(m)
            m.setattr(rommlib._core, "_renameat2", None)
        if step.startswith("the drive says it swapped"):
            _lying_drive(m)
        if want == "cut" or want is OSError:
            with pytest.raises(Cut if want == "cut" else OSError):
                _applied(box, rom)
        else:
            assert _applied(box, rom)[1] == want
        holds()
    unnoted = [p for p in staged if step.startswith("stopped once staged")]
    if step.endswith("the owner replaced the staged file"):
        owners(staged[-1])
    if step.endswith("the owner replaced the patch"):
        owners(dest)
    # 4 and 5: the patch that was on, or the new one, and it is the app's
    holds()
    assert on() == names[then]
    seen = sorted(n for n in os.listdir(nes) if n.endswith(rommlib.SOFT_PATCH_EXTS) and os.path.join(nes, n) not in owner)
    if step.startswith("stopped once named") and start == "other":
        assert GAME + ".ips" in seen or dest in owner                  # (both of the app's, both noted, until the next change)
    elif names[then]:
        assert seen == [os.path.basename(dest if then == "new" else old)]
        assert open(os.path.join(nes, seen[0]), "rb").read() == {"Bug Fix": IPS, "Old Fix": IPS2, "Hard Mode": BPS}[names[then]]
    # the next change, the app started again: what the record notes as left is cleared, nothing else
    lib = rommlib.Library()
    for p in [p for p in owner if p.endswith(rommlib.SOFT_PATCH_EXTS)]:
        assert rommlib.apply_patch(Api(rom), lib, rom, "nes", _pick(rom, "Bug Fix")) == (p, rommlib.PATCH_THEIRS)
        holds()
        os.unlink(p)                       # (the owner takes theirs away again)
        del owner[p]
    assert rommlib.apply_patch(Api(rom), lib, rom, "nes", _pick(rom, "Bug Fix")) == (dest, rommlib.PATCH_ON)
    holds()
    assert on() == "Bug Fix" and open(dest, "rb").read() == IPS
    left = sorted(unnoted + list(owner))
    assert sorted(os.path.join(nes, n) for n in os.listdir(nes)) == sorted([game, dest] + [p for p in left if os.path.dirname(p) == nes])
    assert sorted(os.path.join(own, n) for n in os.listdir(own)) == [p for p in left if os.path.dirname(p) == own]
    assert set(rommlib.Library().snapshot()["5"]["patch"]) == {"path", "sig", "name", "id"}
    assert rommlib.remove_patch(lib, rom, "nes") == (dest, rommlib.PATCH_OFF)
    assert "patch" not in rommlib.Library().snapshot()["5"]
    assert sorted(os.path.join(nes, n) for n in os.listdir(nes)) == sorted([game] + [p for p in left if os.path.dirname(p) == nes])
    holds()


def test_what_a_stopped_change_left_and_won_t_go_stays_noted_and_nothing_is_noted_over_it(box, monkeypatch):
    """A staged file the app can't remove now keeps its note: the next change asked for fails
    instead of noting another over it, taking the patch off says so, and it goes once it can."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    game = box.put(rom)
    old = _applied(box, rom, "Hard Mode")[0]

    def stop(tmp, dest, over=False):
        raise Cut()
    with monkeypatch.context() as m:
        m.setattr(rommlib._patches, "_publish", stop)
        with pytest.raises(Cut):
            _applied(box, rom)
    lib = rommlib.Library()
    left = lib.snapshot()["5"]["patch"]["next"]["staged"]
    real = rommlib._core.take_file

    def take(p, aside):
        if os.fspath(p) == left:
            raise PermissionError(13, "Permission denied", p)
        return real(p, aside)
    with monkeypatch.context() as m:
        m.setattr(rommlib._core, "take_file", take)
        for change in (lambda: rommlib.apply_patch(Api(rom), lib, rom, "nes", _pick(rom, "Bug Fix")),
                       lambda: rommlib.remove_patch(lib, rom, "nes")):
            with pytest.raises(PermissionError):
                change()
            assert rommlib.Library().snapshot()["5"]["patch"]["next"]["staged"] == left and os.path.exists(left)
            assert rommlib.own_patch(lib.snapshot()["5"]) == old and rommlib.patch_state(lib, rom, "nes")["on"] == "Hard Mode"
        # and the game's delete says what stayed, the record still noting it
        with pytest.raises(rommlib.UninstallIncomplete):
            lib.uninstall(rom, "nes")
        assert rommlib._library.patch_files(rommlib.Library().snapshot()["5"]) == [left]
    assert lib.uninstall(rom, "nes")[1] >= len(IPS)
    assert not os.path.exists(left) and "5" not in rommlib.Library().snapshot() and not os.path.exists(game)


def test_a_file_named_like_a_staged_patch_that_no_record_names_is_never_removed(box, monkeypatch):
    """Only the file the game's record tells as the one the app staged is the app's: another
    named like one, in the owner's folder or the app's own (the name an older version staged
    under, one like the app's own, one a record names without what tells it apart) stays through
    a patch going on, changing, coming off, and the game's delete."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    game = box.put(rom)
    nes, stage = os.path.dirname(game), rommlib._library.patch_stage_dir()
    os.makedirs(stage)
    theirs = [os.path.join(nes, ".romm-patch-5.tmp"), os.path.join(nes, ".romm-patch-5-0123456789ab.tmp"),
              os.path.join(stage, ".romm-patch-5-000000000000.tmp")]
    for p in theirs:
        open(p, "wb").write(b"the owner's")
    assert _applied(box, rom)[1] == rommlib.PATCH_ON
    assert rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Hard Mode"))[1] == rommlib.PATCH_ON
    assert rommlib.remove_patch(box.lib, rom, "nes")[1] == rommlib.PATCH_OFF
    assert _applied(box, rom)[1] == rommlib.PATCH_ON
    # the name the app would stage under is taken: nothing is written there, and the patch that's on stays
    with monkeypatch.context() as m:
        m.setattr(rommlib.os, "urandom", lambda n: bytes(n))
        with pytest.raises(FileExistsError):
            rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Hard Mode"))
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix"
    # a record that names a file as staged which isn't the file it noted clears nothing
    for i, other in enumerate((os.path.join(nes, "notes.txt"), theirs[1], theirs[2])):
        open(other, "wb").write(b"mine %d" % i)

        def point(inst, other=other):
            inst["5"]["patch"] = dict(inst["5"]["patch"], staged=other, next={"path": other, "sig": None, "staged": other})
        box.lib.update(point)
        assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix"
        assert _applied(box, rom, "Hard Mode")[1] == rommlib.PATCH_ON and _applied(box, rom)[1] == rommlib.PATCH_ON
        assert open(other, "rb").read() == b"mine %d" % i
    box.lib.update(point)
    box.lib.uninstall(rom, "nes")
    assert _nes() == sorted([os.path.basename(p) for p in theirs[:2]] + ["notes.txt"]) and os.listdir(stage) == [os.path.basename(theirs[2])]


def test_a_patch_put_there_while_the_app_s_was_on_its_way_wins(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = os.path.splitext(game)[0] + ".ips"
    real = rommlib._patches._publish

    def raced(tmp, d, over=False):
        open(d, "wb").write(b"PATCHmineEOF")
        return real(tmp, d, over)
    monkeypatch.setattr(rommlib._patches, "_publish", raced)
    assert _applied(box, rom) == (dest, rommlib.PATCH_THEIRS)
    assert open(dest, "rb").read() == b"PATCHmineEOF" and box.beside() == [GAME + ".ips"]
    assert "patch" not in box.lib.snapshot()["5"] and rommlib.patch_state(box.lib, rom, "nes")["theirs"] == dest


def _no_links(monkeypatch):
    def no_links(a, b):
        raise OSError(1, "Operation not permitted")
    monkeypatch.setattr(os, "link", no_links)


def _lying_drive(monkeypatch, moves=True):
    """exFAT as Batocera mounts it (exfat-fuse on libfuse3, seen on Batocera 44): no hard links;
    a rename that refuses to replace is honest; a swap of two names answers "done" and has put
    the first file over the second. moves=False: a drive whose rename answers "done" and did
    nothing."""
    import ctypes
    import errno

    def renameat2(_fd, a, _fd2, b, flags):
        if not os.path.lexists(a) or (flags == 2 and not os.path.lexists(b)):
            ctypes.set_errno(errno.ENOENT)
            return -1
        if flags == 1 and os.path.lexists(b):
            ctypes.set_errno(errno.EEXIST)
            return -1
        if moves:
            (os.replace if flags == 2 else os.rename)(a, b)
        return 0
    _no_links(monkeypatch)
    monkeypatch.setattr(rommlib._core, "_renameat2", renameat2)
    monkeypatch.setattr(rommlib._core, "_NO_EXCHANGE", set(), raising=False)


def test_a_drive_s_answer_is_never_taken_for_what_it_did(tmp_path, monkeypatch):
    a, b, c = (str(tmp_path / n) for n in ("a", "b", "c"))
    open(a, "wb").write(IPS)
    open(b, "wb").write(OWNERS)
    sig = rommlib.file_sig(a)
    _lying_drive(monkeypatch)
    assert rommlib.exchange_files(a, b) == "replaced"                  # not True: b's file is gone
    assert os.listdir(tmp_path) == ["b"] and rommlib.file_sig(b) == sig
    open(a, "wb").write(IPS2)
    was = rommlib.file_sig(a), rommlib.file_sig(b)
    assert rommlib.exchange_files(a, b) is None                        # and that drive isn't asked again
    assert (rommlib.file_sig(a), rommlib.file_sig(b)) == was
    with pytest.raises(FileNotFoundError):
        rommlib.exchange_files(c, b)
    assert rommlib.publish_new(a, b) is False and rommlib.publish_new(a, c) == "rename"
    _lying_drive(monkeypatch, moves=False)                             # "done", and nothing moved
    assert rommlib.exchange_files(c, b) is None
    assert rommlib.publish_new(c, a) is None and sorted(os.listdir(tmp_path)) == ["b", "c"]
    with pytest.raises(OSError):
        rommlib.take_file(c, a)
    assert sorted(os.listdir(tmp_path)) == ["b", "c"]


@pytest.mark.parametrize("place", ["app", "beside"])
def test_a_drive_that_writes_over_when_asked_to_swap_still_changes_a_patch_of_the_same_name(box, monkeypatch, place):
    """exFAT on Batocera: one .ips for another said "Error (FileNotFoundError)" and left the new
    patch beside the game with the record noting the old one."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS), _file(53, "Old Fix.ips", data=IPS2))
    game = box.put(rom)
    stage = rommlib._library.patch_stage_dir()
    os.makedirs(stage, exist_ok=True)
    if place == "beside":
        monkeypatch.setattr(rommlib._patches, "_stage_folders", lambda d: [os.path.dirname(d)])
    _lying_drive(monkeypatch)
    dest = _applied(box, rom, "Old Fix")[0]

    def on(name, data, at=dest):
        rec = rommlib.Library().snapshot()["5"]
        assert rommlib.patch_state(box.lib, rom, "nes") == {"on": name, "came": None, "theirs": None, "save": None}
        assert rommlib.own_patch(rec) == at and open(at, "rb").read() == data
        assert set(rec["patch"]) == {"path", "sig", "name", "id"} and rec["patch"]["sig"] == rommlib.file_sig(at)
        assert _nes() == sorted([GAME + ".zip", os.path.basename(at)]) and os.listdir(stage) == []
    on("Old Fix", IPS2)
    assert _applied(box, rom) == (dest, rommlib.PATCH_ON)              # the drive writes over: done all the same
    on("Bug Fix", IPS)
    assert _applied(box, rom, "Old Fix") == (dest, rommlib.PATCH_ON)   # and again (no swap asked of it now)
    on("Old Fix", IPS2)
    bps = os.path.splitext(dest)[0] + ".bps"
    assert _applied(box, rom, "Hard Mode") == (bps, rommlib.PATCH_ON)
    on("Hard Mode", BPS, bps)
    assert rommlib.remove_patch(box.lib, rom, "nes") == (bps, rommlib.PATCH_OFF)
    assert _nes() == [GAME + ".zip"] and "patch" not in box.lib.snapshot()["5"]
    for name in ("Old Fix", "Bug Fix"):
        assert _applied(box, rom, name) == (dest, rommlib.PATCH_ON)
    assert box.lib.uninstall(rom, "nes")[0] == [game]                  # the game's delete takes it: nothing orphaned
    nes = os.path.join(rommlib.ROMS_ROOT, "nes")
    assert (not os.path.isdir(nes) or os.listdir(nes) == []) and os.listdir(stage) == []


def test_a_stop_right_after_a_drive_wrote_the_new_patch_over_the_earlier_one_heals(box, monkeypatch):
    """The record still notes the earlier patch, and the change as under way: the file that has
    the game's name is the one the change staged, so it's the app's and it's on."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(53, "Old Fix.ips", data=IPS2))
    box.put(rom)
    _lying_drive(monkeypatch)
    dest = _applied(box, rom, "Old Fix")[0]
    real = rommlib._core.exchange_files

    def stop(a, b):
        real(a, b)
        raise Cut()
    with monkeypatch.context() as m:
        m.setattr(rommlib._core, "exchange_files", stop)
        with pytest.raises(Cut):
            _applied(box, rom)
    lib = rommlib.Library()
    assert rommlib.patch_state(lib, rom, "nes") == {"on": "Bug Fix", "came": None, "theirs": None, "save": None}
    assert rommlib.own_patch(lib.snapshot()["5"]) == dest and open(dest, "rb").read() == IPS
    assert _applied(box, rom, "Old Fix") == (dest, rommlib.PATCH_ON) and open(dest, "rb").read() == IPS2
    assert rommlib.remove_patch(lib, rom, "nes") == (dest, rommlib.PATCH_OFF)
    assert _nes() == [GAME + ".zip"] and os.listdir(rommlib._library.patch_stage_dir()) == []


def test_a_drive_without_hard_links_still_gets_the_patch_as_the_app_s_and_never_over_a_file(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = os.path.splitext(game)[0] + ".ips"
    _no_links(monkeypatch)
    if rommlib._core._renameat2 is None:
        pytest.skip("no renameat2 here")
    assert _applied(box, rom) == (dest, rommlib.PATCH_ON)
    assert box.beside() == [GAME + ".ips"] and rommlib.own_patch(box.lib.snapshot()["5"]) == dest
    assert rommlib.remove_patch(box.lib, rom, "nes")[0] == dest
    open(dest, "wb").write(b"PATCHmineEOF")
    tmp = os.path.join(os.path.dirname(dest), "staged")
    open(tmp, "wb").write(IPS)
    assert rommlib._patches._publish(tmp, dest) is False and open(dest, "rb").read() == b"PATCHmineEOF"


def test_a_drive_that_can_t_name_a_whole_file_in_one_step_gets_no_patch_and_never_part_of_one(box, monkeypatch):
    """Neither a hard link nor a rename that refuses to replace: the patch is never written
    straight under the game's name (stopped midway, RetroArch would be given part of it)."""
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = os.path.splitext(game)[0] + ".ips"
    _no_links(monkeypatch)
    monkeypatch.setattr(rommlib._core, "_renameat2", None)
    opened = []
    real = os.open
    monkeypatch.setattr(os, "open", lambda p, *a, **k: (opened.append(os.fspath(p)), real(p, *a, **k))[1])
    assert _applied(box, rom) == (None, rommlib.PATCH_NOT)
    assert dest not in opened and _nes() == [GAME + ".zip"] and "patch" not in box.lib.snapshot()["5"]
    # the app's earlier patch is taken off all the same by "Play without a patch"
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)


# --- a file is told as the app's only once it's out from under its name ---

def _theirs_now(p, data=OWNERS):
    """Another program puts its own file at p, in place of what's there."""
    if os.path.lexists(p):
        os.unlink(p)
    open(p, "wb").write(data)
    os.utime(p, ns=(1, 1))


@pytest.mark.parametrize("plain", [False, True])
def test_a_file_is_moved_out_as_the_file_it_is_and_never_over_another(tmp_path, monkeypatch, plain):
    if plain:
        monkeypatch.setattr(rommlib._core, "_renameat2", None)       # (a box without a rename that refuses to replace)
    a, aside = str(tmp_path / "Game.ips"), str(tmp_path / ".aside")
    open(a, "wb").write(IPS)
    sig = rommlib.file_sig(a)
    rommlib.take_file(a, aside)
    assert os.listdir(tmp_path) == [".aside"] and rommlib.file_sig(aside) == sig
    open(a, "wb").write(OWNERS)
    with pytest.raises(FileExistsError):
        rommlib.take_file(a, aside)
    assert open(a, "rb").read() == OWNERS and open(aside, "rb").read() == IPS
    with pytest.raises(FileNotFoundError):
        rommlib.take_file(str(tmp_path / "none"), str(tmp_path / ".other"))
    assert sorted(os.listdir(tmp_path)) == [".aside", "Game.ips"]


def test_two_files_swap_names_in_one_step_or_not_at_all(tmp_path, monkeypatch):
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    open(a, "wb").write(IPS)
    open(b, "wb").write(OWNERS)
    sigs = rommlib.file_sig(a), rommlib.file_sig(b)
    with pytest.raises(FileNotFoundError):
        if rommlib.exchange_files(a, str(tmp_path / "none")) is None:
            pytest.skip("no renameat2(RENAME_EXCHANGE) here")
    assert rommlib.exchange_files(a, b) is True
    assert (rommlib.file_sig(b), rommlib.file_sig(a)) == sigs and open(a, "rb").read() == OWNERS
    monkeypatch.setattr(rommlib._core, "_renameat2", None)
    assert rommlib.exchange_files(a, b) is None and (rommlib.file_sig(b), rommlib.file_sig(a)) == sigs


def test_a_file_moved_out_that_turns_out_not_to_be_the_app_s_is_put_back_and_never_over_another(box, monkeypatch):
    """Another program replaces the app's patch just as the app goes to remove it: its file is
    moved out and straight back. Should a third file take the name in that moment too, neither
    is lost or written over: the one moved out keeps the hidden name, and the app says the
    removal failed."""
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest, stage = _applied(box, rom)[0], rommlib._library.patch_stage_dir()
    real = rommlib._core.take_file
    third = []

    def take(p, aside):
        if p != dest:
            return real(p, aside)
        _theirs_now(p)
        real(p, aside)
        if third:
            open(p, "wb").write(b"a third")
    monkeypatch.setattr(rommlib._core, "take_file", take)
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)
    assert open(dest, "rb").read() == OWNERS and _nes() == [GAME + ".ips", GAME + ".zip"] and os.listdir(stage) == []
    os.unlink(dest)
    assert _applied(box, rom)[1] == rommlib.PATCH_ON
    third.append(1)
    with pytest.raises(FileExistsError):
        rommlib.remove_patch(box.lib, rom, "nes")
    assert open(dest, "rb").read() == b"a third" and _nes() == [GAME + ".ips", GAME + ".zip"]
    assert [open(os.path.join(stage, n), "rb").read() for n in os.listdir(stage)] == [OWNERS]
    monkeypatch.setattr(rommlib._core, "take_file", real)
    assert box.lib.uninstall(rom, "nes")[0] == [game]                  # (and the game's delete touches neither)
    assert open(dest, "rb").read() == b"a third" and len(os.listdir(stage)) == 1


def test_deleting_a_game_never_takes_a_file_put_where_its_patch_was_a_moment_before(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = _applied(box, rom)[0]
    real_take, real_remove = rommlib._core.take_file, os.remove

    def take(p, aside):
        if p == dest:
            _theirs_now(p)
        return real_take(p, aside)

    def remove(p, *a, **k):
        if os.fspath(p) == dest:
            _theirs_now(dest)
        return real_remove(p, *a, **k)
    monkeypatch.setattr(rommlib._core, "take_file", take)
    monkeypatch.setattr(os, "remove", remove)
    assert box.lib.uninstall(rom, "nes")[0] == [game]
    assert open(dest, "rb").read() == OWNERS and _nes() == [GAME + ".ips"]
    assert "5" not in rommlib.Library().snapshot() and os.listdir(rommlib._library.patch_stage_dir()) == []


@pytest.mark.parametrize("raced", [False, True])
def test_a_drive_that_can_t_swap_two_names_changes_a_patch_of_the_same_name_without_writing_over_a_file(box, monkeypatch, raced):
    rom = _game(_file(51, "Bug Fix.ips"), _file(53, "Old Fix.ips", data=IPS2))
    box.put(rom)
    dest, stage = _applied(box, rom, "Old Fix")[0], rommlib._library.patch_stage_dir()
    real = rommlib._core.take_file

    def take(p, aside):
        if raced and p == dest:
            _theirs_now(p)
        return real(p, aside)
    monkeypatch.setattr(rommlib._core, "exchange_files", lambda a, b: None)
    monkeypatch.setattr(rommlib._core, "take_file", take)
    assert _applied(box, rom) == (dest, rommlib.PATCH_THEIRS if raced else rommlib.PATCH_ON)
    assert open(dest, "rb").read() == (OWNERS if raced else IPS)
    assert _nes() == [GAME + ".ips", GAME + ".zip"] and os.listdir(stage) == []
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == (None if raced else "Bug Fix")


def test_a_stop_between_the_swap_and_the_earlier_patch_s_removal_leaves_the_new_one_on_and_nothing_for_good(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"), _file(53, "Old Fix.ips", data=IPS2))
    box.put(rom)
    dest, stage = _applied(box, rom, "Old Fix")[0], rommlib._library.patch_stage_dir()
    if rommlib.exchange_files(dest, dest) is None:
        pytest.skip("no renameat2(RENAME_EXCHANGE) here")
    real = os.remove

    def remove(p, *a, **k):
        if os.path.dirname(os.fspath(p)) == stage:
            raise Cut()
        return real(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "remove", remove)
        with pytest.raises(Cut):
            _applied(box, rom)
    lib = rommlib.Library()
    assert rommlib.patch_state(lib, rom, "nes")["on"] == "Bug Fix" and open(dest, "rb").read() == IPS
    assert [open(os.path.join(stage, n), "rb").read() for n in os.listdir(stage)] == [IPS2]      # the earlier one, out of RetroArch's sight
    assert rommlib.remove_patch(lib, rom, "nes") == (dest, rommlib.PATCH_OFF)
    assert _nes() == [GAME + ".zip"] and os.listdir(stage) == []


def test_two_patches_asked_for_at_once_leave_one_file_and_the_record_names_it(box):
    import threading
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    both, busy = threading.Barrier(2, timeout=1), []

    class Slow(Api):
        def rom_file(self, *a):
            busy.append(rommlib.patch_busy(rom))
            try:
                both.wait()                # (both past their first look at the box, where they can be)
            except threading.BrokenBarrierError:
                pass
            return Api.rom_file(self, *a)
    api, out = Slow(rom), []
    ts = [threading.Thread(target=lambda n=n: out.append(rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, n))))
          for n in ("Bug Fix", "Hard Mode")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [how for _, how in out] == [rommlib.PATCH_ON] * 2 and busy == [True, True]
    assert not rommlib.patch_busy(rom)
    assert len(box.beside()) == 1                                          # the second took the first's place
    assert rommlib.own_patch(box.lib.snapshot()["5"]) == os.path.join(rommlib.ROMS_ROOT, "nes", box.beside()[0])


def test_a_game_deleted_while_its_patch_got_its_name_keeps_no_patch(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    box.put(rom)
    real = rommlib._patches._publish

    def deleted_meanwhile(tmp, dest, over=False):
        box.lib.uninstall(rom, "nes")
        return real(tmp, dest, over)
    monkeypatch.setattr(rommlib._patches, "_publish", deleted_meanwhile)
    assert _applied(box, rom) == (None, rommlib.PATCH_NOT)
    nes = os.path.join(rommlib.ROMS_ROOT, "nes")
    assert not os.path.isdir(nes) or os.listdir(nes) == []


def test_the_game_page_starts_no_second_patch_change_while_one_runs(rb, app, box):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    page = _patch_page(rb, app, box, rom)
    _draw(app, page)
    started = []
    app.bg = lambda fn, done=None, err=None: started.append(fn)
    with rommlib._patches._game_lock(rom):                    # (one is under way)
        page.ask_patch(_pick(rom, "Hard Mode"))
        app.modal.action("ok")
        page.ask_no_patch()
        assert started == []
    page.ask_no_patch()
    assert len(started) == 1


def test_a_patch_romm_lists_no_checksum_for_is_not_put_on_nor_fetched(box):
    """Its first bytes alone don't say it's the patch RomM lists: said as that (RomM's hash
    calculation off), not as "what RomM sent isn't the patch it lists", and before anything is fetched."""
    for bad in (None, "", "abc", "z" * 32):
        rom = _game(_file(51, "Bug Fix.ips", md5_hash=bad))
        box.put(rom)
        api = Api(rom)
        assert not rommlib.patch_checked(_pick(rom, "Bug Fix"))
        assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix")) == (None, rommlib.PATCH_UNCHECKED)
        assert box.beside() == [] and api.asked == []
    rom = _game(_file(51, "Bug Fix.ips", file_size_bytes=None))             # no size listed: the checksum says it all
    assert rommlib.patch_checked(_pick(rom, "Bug Fix")) and _applied(box, rom)[1] == rommlib.PATCH_ON


def test_the_game_page_says_a_patch_has_no_checksum_before_it_asks_anything(rb, app, box):
    rom = _game(_file(51, "Bug Fix.ips", md5_hash=""))
    box.put(rom)
    page = _patch_page(rb, app, box, rom)
    asked, said = [], []
    app.api.rom_file = lambda *a: asked.append(a)
    app.toast = lambda text, *a, **k: said.append(text)
    _draw(app, page)
    page.action("x")
    next(e for e in app.modal.entries if e and e[0] == "Patches")[2]()
    assert app.modal.entries[0][:2] == ("Bug Fix", "IPS · %s" % rommlib.human_size(len(IPS)))     # listed all the same
    app.modal.entries[0][2]()
    assert not isinstance(app.modal, rb.Confirm) and asked == [] and box.beside() == []
    assert said == ["RomM lists no checksum for this patch, so it can't be checked and isn't put on. "
                    "RomM's hash calculation may be turned off."]
    page.patch_done((None, rommlib.PATCH_UNCHECKED))                        # (and should the answer come that way)
    assert said[-1] == said[0] and len(said) == 2


def test_the_game_page_asks_the_box_again_once_the_game_was_deleted_and_downloaded_again(rb, app, box):
    """Deleted and downloaded again with the page open, it still said "Patch: <name>", "On: <name>"
    and "On now": what the page knows of the box's copy was only asked again when it was looked
    up while the game wasn't there, which the page never does."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    page = _patch_page(rb, app, box, rom)
    _draw(app, page)
    page.ask_patch(_pick(rom, "Bug Fix"))
    app.modal.action("ok")
    _draw(app, page)
    assert page.patch_on() == "Bug Fix" and ("Patch", "Bug Fix") in page.facts(page.record())
    box.lib.uninstall(rom, "nes")
    _draw(app, page)                                          # (the page as it's drawn with the game gone)
    assert box.beside() == []
    box.put(rom)
    _draw(app, page)
    assert page.patch_on() is None and ("Patch", "") in page.facts(page.record())
    page.action("x")
    assert next(e for e in app.modal.entries if e and e[0] == "Patches")[1] == "2 in RomM · none on"
    app.modal = None
    # and when it changed behind the page (another screen in front, a worker): nothing drawn meanwhile
    rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Hard Mode"))
    assert page.patch_on() == "Hard Mode"
    box.lib.uninstall(rom, "nes")
    box.put(rom)
    assert page.patch_on() is None


@pytest.mark.parametrize("folder", [False, True])
def test_the_delete_row_and_its_question_count_the_app_s_patch(rb, app, box, folder):
    """It said "Frees 16 KB (1 file)" with a patch on, and two files went."""
    rom = _game(_file(51, "Bug Fix.ips"))
    game = _folder_game(box, rom)[0] if folder else box.put(rom)
    page = _patch_page(rb, app, box, rom)
    plan = rb.manage_plan(app, rom)
    assert plan["size"] == len(b"cart") and plan["patch"] == []
    assert "(1 file)" in next(e for e in rb.ManageMenu(app, rom, plan=plan).entries if e and e[0] == "Delete from this box")[1]
    patch = _applied(box, rom)[0]
    plan = rb.manage_plan(app, rom)
    assert plan["size"] == len(b"cart") + len(IPS) and plan["patch"] == [patch]       # (in a game's folder: counted once)
    _draw(app, page)
    page.action("x")
    row = next(e for e in app.modal.entries if e and e[0] == "Delete from this box")
    assert row[1].startswith("Frees %s (2 files)" % rommlib.human_size(len(b"cart") + len(IPS)))
    row[2]()
    assert isinstance(app.modal, rb.Confirm) and os.path.basename(patch) in app.modal.body and os.path.basename(game) in app.modal.body
    app.modal.on_ok()
    nes = os.path.join(rommlib.ROMS_ROOT, "nes")
    assert not os.path.isdir(nes) or os.listdir(nes) == []


# ---- a drive that numbers its files anew (exFAT and FAT: seen on Batocera 44 after a restart)

@pytest.fixture
def drive(box, monkeypatch):
    """The box's drive as exfat-fuse was seen to answer: a file's modification time in whole
    seconds from the moment it's written, and another inode number for it after each restart
    (drive.restart()). drive.renumbers: what the mount table says of it (False: a drive taken to
    keep its numbers, whatever it then does)."""
    real = os.lstat

    class Drive:
        boots, renumbers, kept = 0, True, ()

        def restart(self, kept=()):
            """(kept: files that have their numbers still)"""
            self.boots, self.kept = self.boots + 1, kept

    d = Drive()

    class Told:
        def __init__(self, p, st):
            self._st = st
            self.st_ino = st.st_ino + (0 if p in d.kept else 1000 * d.boots)
            self.st_mtime_ns = st.st_mtime_ns // 10**9 * 10**9

        def __getattr__(self, name):
            return getattr(self._st, name)

    monkeypatch.setattr(os, "lstat", lambda p, *a, **k: Told(p, real(p, *a, **k)))
    monkeypatch.setattr(rommlib, "renumbers_files", lambda path: d.renumbers)
    return d


def _stage_left():
    stage = rommlib.patch_stage_dir()
    return os.listdir(stage) if os.path.isdir(stage) else []


def test_on_a_drive_that_renumbers_its_files_the_app_s_patch_is_still_its_own_after_a_restart(box, drive):
    """On exFAT the patch read as someone else's after a restart: it couldn't be changed or
    taken off, and stayed behind when the game was deleted."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    game = box.put(rom)
    api = Api(rom)
    path, how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    assert how == rommlib.PATCH_ON
    noted = list(box.lib.snapshot()["5"]["patch"]["sig"])
    drive.restart()
    assert rommlib.file_sig(path) != noted and rommlib.file_sig(path)[::2] == noted[::2]   # (another number, the rest as noted)
    st = rommlib.patch_state(box.lib, rom, "nes")
    assert st["on"] == "Bug Fix" and st["theirs"] is None
    rec = box.lib.snapshot()["5"]
    assert rommlib.own_patch(rec) == path and rommlib.patch_files(rec) == [path]
    # changed for another
    new, how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode"))
    assert how == rommlib.PATCH_ON and box.beside() == [GAME + ".bps"] and open(new, "rb").read() == BPS
    drive.restart()
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Hard Mode"
    # for one of the very name (the earlier one is told as the app's once it's out from under the name)
    rom2 = _game(_file(53, "Harder Mode.bps", sub="hack", data=BPS + b"!"))
    assert rommlib.apply_patch(Api(rom2), box.lib, rom2, "nes", _pick(rom2, "Harder Mode")) == (new, rommlib.PATCH_ON)
    assert box.beside() == [GAME + ".bps"] and open(new, "rb").read() == BPS + b"!" and _stage_left() == []
    drive.restart()
    # taken off
    assert rommlib.remove_patch(box.lib, rom, "nes") == (new, rommlib.PATCH_OFF)
    assert box.beside() == [] and "patch" not in box.lib.snapshot()["5"] and _stage_left() == []
    # and it goes with the game
    path, _how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    drive.restart()
    # (the game itself, by the rule for games, is deleted as one the app can't tell as its download:
    # after its own question, which lists the files)
    assert not box.lib.downloaded(rom) and rommlib.patch_files(box.lib.snapshot()["5"]) == [path]
    theirs = box.lib.their_files(rom, "nes")
    assert theirs == [game]
    gone, freed = box.lib.delete_theirs(rom, "nes", theirs, rommlib.pin_files(theirs))
    assert gone == [game] and freed == len(b"cart") + len(IPS)
    nes = os.path.join(rommlib.ROMS_ROOT, "nes")
    assert (not os.path.isdir(nes) or os.listdir(nes) == []) and _stage_left() == []
    assert "patch" not in (rommlib.Library().snapshot().get("5") or {})


def test_a_change_cut_short_before_a_restart_is_cleared_after_it_on_such_a_drive(box, drive, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    api = Api(rom)
    old, _how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))

    def cut(*a, **k):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(rommlib._patches, "_publish", cut)
        with pytest.raises(KeyboardInterrupt):
            rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode"))
    assert len(_stage_left()) == 1 and "next" in box.lib.snapshot()["5"]["patch"]
    drive.restart()
    assert len(rommlib.patch_files(box.lib.snapshot()["5"])) == 2          # the patch and what was staged: both still the app's
    assert rommlib.remove_patch(box.lib, rom, "nes") == (old, rommlib.PATCH_OFF)
    assert box.beside() == [] and _stage_left() == [] and "patch" not in box.lib.snapshot()["5"]


def test_on_a_drive_that_keeps_its_numbers_a_file_with_another_number_is_not_the_app_s(box, drive):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    game = box.put(rom)
    api = Api(rom)
    drive.renumbers = False
    path, _how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    assert rommlib.patch_state(box.lib, rom, "nes")["on"] == "Bug Fix"
    drive.restart(kept=[game])          # (the same size and time, another number: a copy put in its place)
    st = rommlib.patch_state(box.lib, rom, "nes")
    assert st["on"] is None and st["theirs"] == path
    assert rommlib.own_patch(box.lib.snapshot()["5"]) is None
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode")) == (path, rommlib.PATCH_THEIRS)
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)
    assert box.lib.take_patches(rid="5") == 0 and box.beside() == [GAME + ".ips"]
    # nor is the game, with another number, one the app puts a patch beside (as before)
    os.remove(path)
    drive.restart()
    assert not box.lib.downloaded(rom) and rommlib.patch_state(box.lib, rom, "nes") is None
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode")) == (None, rommlib.PATCH_NOT)


@pytest.mark.parametrize("what", ["size", "time"])
def test_on_a_drive_that_renumbers_its_files_another_size_or_time_is_not_the_app_s(box, drive, what):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    box.put(rom)
    api = Api(rom)
    path, _how = rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Bug Fix"))
    st = os.stat(path)
    drive.restart()
    if what == "size":
        open(path, "ab").write(b"!")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    else:
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    state = rommlib.patch_state(box.lib, rom, "nes")
    assert state["on"] is None and state["theirs"] == path
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode")) == (path, rommlib.PATCH_THEIRS)
    assert rommlib.remove_patch(box.lib, rom, "nes") == (None, rommlib.PATCH_OFF)
    assert box.lib.take_patches(rid="5") == 0 and box.beside() == [GAME + ".ips"]
    assert not rommlib.same_patch_file(path, None) and not rommlib.same_patch_file(path, [None, 1, None])
    # and a game that's another size by now is not one the app puts a patch beside
    os.remove(path)
    game = os.path.join(rommlib.ROMS_ROOT, "nes", GAME + ".zip")
    st = os.stat(game)
    open(game, "ab").write(b"!")
    os.utime(game, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert rommlib.patch_state(box.lib, rom, "nes") is None
    assert rommlib.apply_patch(api, box.lib, rom, "nes", _pick(rom, "Hard Mode")) == (None, rommlib.PATCH_NOT)


def test_which_drives_renumber_their_files_is_read_from_the_mount_table(tmp_path, monkeypatch):
    """As Batocera 44 lists them: exFAT by exfat-fuse and NTFS by ntfs-3g are both "fuseblk",
    told apart by the name the drive carries at its start."""
    exfat, ntfs = tmp_path / "exfat.dev", tmp_path / "ntfs.dev"
    exfat.write_bytes(b"\xeb\x76\x90EXFAT   " + bytes(64))
    ntfs.write_bytes(b"\xeb\x52\x90NTFS    " + bytes(64))
    table = tmp_path / "mountinfo"
    table.write_text(
        "1 0 8:1 / / rw,relatime - ext4 /dev/sda1 rw\n"
        "49 36 7:2 / /drives/vf rw,noatime - vfat /dev/loop2 rw,fmask=0077,iocharset=utf8,flush,errors=remount-ro\n"
        "52 36 7:5 / /drives/ex rw,noatime - exfat /dev/loop5 rw,fmask=0077,iocharset=utf8,errors=remount-ro\n"
        "51 36 7:3 / /drives/kx rw,nosuid,nodev,relatime - fuseblk %s rw,user_id=0,group_id=0,default_permissions,allow_other,blksize=4096\n"
        "50 36 7:4 / /drives/nt rw,nosuid,nodev,noatime - fuseblk %s rw,user_id=0,group_id=0,allow_other,blksize=4096\n"
        "53 36 7:6 / /drives/gone rw,nosuid,nodev - fuseblk %s rw,user_id=0,group_id=0,allow_other,blksize=4096\n"
        "54 36 0:50 / /drives/net rw,relatime - nfs4 nas:/games rw\n" % (exfat, ntfs, tmp_path / "none.dev"))
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: real_open(table if p == "/proc/self/mountinfo" else p, *a, **k))
    got = {m: rommlib.renumbers_files("/drives/%s/roms/nes" % m) for m in ("vf", "ex", "kx", "nt", "gone", "net")}
    assert got == {"vf": True, "ex": True, "kx": True, "nt": False, "gone": False, "net": False}
    assert rommlib.renumbers_files("/usr/share") is False
    assert rommlib.windows_names("/drives/vf/roms") is True and rommlib.windows_names("/drives/nt") is False
