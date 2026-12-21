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
    if wrong == "not a patch":
        patch = dict(patch, size=0, md5="")                   # (RomM gave no size or hash to hold it to)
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
    real = os.remove

    def remove(p, *a, **k):
        if str(p).endswith(".ips"):
            raise PermissionError(13, "Permission denied", p)
        return real(p, *a, **k)
    monkeypatch.setattr(os, "remove", remove)
    return lambda: monkeypatch.setattr(os, "remove", real)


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


def _staged(lib, rid=5):
    """The name the game's record says its patch is (or was) staged under."""
    return lib.snapshot()[str(rid)]["patch"]["staged"]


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

    def broken(tmp, dest):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(rommlib._patches, "_publish", broken)
    with pytest.raises(OSError):
        _applied(box, rom)
    assert box.beside() == [] and "patch" not in box.lib.snapshot()["5"]


def test_the_app_stopping_at_any_step_leaves_no_patch_it_can_t_tell_as_its_own(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    game = box.put(rom)
    dest = os.path.splitext(game)[0] + ".ips"
    # (a stop runs no tidying: the note stays, and what was staged is put back below)
    forget = rommlib._patches._forget_note
    monkeypatch.setattr(rommlib._patches, "_forget_note", lambda *a, **k: None)

    # stopped once the record was written, before the file had the game's name
    real = rommlib._patches._publish
    kept = []

    def stop(tmp, dest):
        kept.append(open(tmp, "rb").read())
        raise Cut()
    monkeypatch.setattr(rommlib._patches, "_publish", stop)
    with pytest.raises(Cut):
        _applied(box, rom)
    lib = rommlib.Library()                            # the app started again
    left = _staged(lib)
    open(left, "wb").write(kept[0])                    # (what the stop left staged: the name its record holds)
    assert os.path.dirname(left) == os.path.dirname(dest) and rommlib._library.STAGED_PATCH.fullmatch(os.path.basename(left))
    assert not os.path.exists(dest) and lib.snapshot()["5"]["patch"]["path"] == dest
    assert rommlib.own_patch(lib.snapshot()["5"]) is None
    assert rommlib.patch_state(lib, rom, "nes") == {"on": None, "came": None, "theirs": None, "save": None}

    # stopped once the file had the game's name, before the staged name was cleared
    def stop_after(tmp, dest):
        real(tmp, dest)
        raise Cut()
    monkeypatch.setattr(rommlib._patches, "_publish", stop_after)
    with pytest.raises(Cut):
        rommlib.apply_patch(Api(rom), lib, rom, "nes", _pick(rom, "Bug Fix"))
    assert not os.path.exists(left)                    # the earlier try's, cleared by this one
    lib = rommlib.Library()
    left = _staged(lib)
    os.link(dest, left)
    assert os.path.exists(dest) and os.path.exists(left)
    assert rommlib.own_patch(lib.snapshot()["5"]) == dest                     # the app's own: shown on, and removable
    assert rommlib.patch_state(lib, rom, "nes")["on"] == "Bug Fix" and rommlib.patch_state(lib, rom, "nes")["theirs"] is None

    monkeypatch.setattr(rommlib._patches, "_publish", real)
    monkeypatch.setattr(rommlib._patches, "_forget_note", forget)
    # the next change clears what was staged, whichever it is
    assert rommlib.remove_patch(lib, rom, "nes") == (dest, rommlib.PATCH_OFF)
    assert sorted(os.listdir(os.path.dirname(game))) == [GAME + ".zip"]
    assert rommlib.apply_patch(Api(rom), lib, rom, "nes", _pick(rom, "Hard Mode"))[1] == rommlib.PATCH_ON
    assert sorted(os.listdir(os.path.dirname(game))) == [GAME + ".bps", GAME + ".zip"]


def test_a_file_named_like_a_staged_patch_that_no_record_names_is_never_removed(box, monkeypatch):
    """Only the file the game's record names as staged is the app's: another of that kind in the
    owner's folder (the name an older version staged under, one like the app's own) stays
    through a patch going on, changing, coming off, and the game's delete."""
    rom = _game(_file(51, "Bug Fix.ips"), _file(52, "Hard Mode.bps", sub="hack", data=BPS))
    game = box.put(rom)
    nes = os.path.dirname(game)
    theirs = [os.path.join(nes, ".romm-patch-5.tmp"), os.path.join(nes, ".romm-patch-5-0123456789ab.tmp")]
    for p in theirs:
        open(p, "wb").write(b"the owner's")
    assert _applied(box, rom)[1] == rommlib.PATCH_ON
    assert rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Hard Mode"))[1] == rommlib.PATCH_ON
    assert rommlib.remove_patch(box.lib, rom, "nes")[1] == rommlib.PATCH_OFF
    assert _applied(box, rom)[1] == rommlib.PATCH_ON
    # the name the app would stage under is taken: nothing is written there, no patch is put on
    with monkeypatch.context() as m:
        m.setattr(rommlib._patches, "_staged", lambda dest, rid: theirs[1])
        assert rommlib.apply_patch(Api(rom), box.lib, rom, "nes", _pick(rom, "Hard Mode")) == (None, rommlib.PATCH_NOT)
    # a record that names a file it didn't stage (not a name of the app's making, another folder) clears nothing
    other = os.path.join(nes, "notes.txt")
    open(other, "wb").write(b"mine")

    def point(inst):
        inst["5"]["patch"] = dict(inst["5"].get("patch") or {"path": game[:-4] + ".ips", "sig": None}, staged=other)
    box.lib.update(point)
    box.lib.uninstall(rom, "nes")
    assert _nes() == sorted([os.path.basename(p) for p in theirs] + ["notes.txt"])
    assert all(open(p, "rb").read() == b"the owner's" for p in theirs)


def test_a_patch_put_there_while_the_app_s_was_on_its_way_wins(box, monkeypatch):
    rom = _game(_file(51, "Bug Fix.ips"))
    game = box.put(rom)
    dest = os.path.splitext(game)[0] + ".ips"
    real = rommlib._patches._publish

    def raced(tmp, d):
        open(d, "wb").write(b"PATCHmineEOF")
        return real(tmp, d)
    monkeypatch.setattr(rommlib._patches, "_publish", raced)
    assert _applied(box, rom) == (dest, rommlib.PATCH_THEIRS)
    assert open(dest, "rb").read() == b"PATCHmineEOF" and box.beside() == [GAME + ".ips"]
    assert "patch" not in box.lib.snapshot()["5"] and rommlib.patch_state(box.lib, rom, "nes")["theirs"] == dest


def _no_links(monkeypatch):
    def no_links(a, b):
        raise OSError(1, "Operation not permitted")
    monkeypatch.setattr(os, "link", no_links)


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

    def deleted_meanwhile(tmp, dest):
        box.lib.uninstall(rom, "nes")
        return real(tmp, dest)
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


def test_a_patch_romm_lists_no_checksum_for_is_not_put_on(box):
    """Its first bytes alone don't say it's the patch RomM lists."""
    for bad in (None, "", "abc", "z" * 32):
        rom = _game(_file(51, "Bug Fix.ips", md5_hash=bad))
        box.put(rom)
        assert _applied(box, rom) == (None, rommlib.PATCH_BAD) and box.beside() == []
    rom = _game(_file(51, "Bug Fix.ips", file_size_bytes=None))             # no size listed: the checksum says it all
    assert _applied(box, rom)[1] == rommlib.PATCH_ON
