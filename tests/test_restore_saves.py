"""Your RomM save comes with a downloaded game that has none on the box (romm/saves.py)."""
import errno
import os
import time

import pytest
import requests

import rommlib

DEFAULTS = "default:\n  emulator:\n  core:\ngba:\n  emulator: libretro\n  core:     mgba\n  options:\n    core: nested\n" \
           "n64:\n  emulator: mupen64plus\n  core:     glide64mk2\nsnes:\n  emulator: libretro\n  core:     snes9x\n"
SAVE = bytes(range(256)) * 128           # a 32 KB battery save


def _wait(jobs, timeout=120):
    t0 = time.time()
    while any(j.active for j in jobs):
        if time.time() - t0 > timeout:
            pytest.fail("downloads did not finish")
        time.sleep(0.1)


def mock(url, **body):
    return requests.post(url + "/mock/saves", json=body, timeout=10).json()


@pytest.fixture
def box(isolated, fast_mock_url, monkeypatch):
    """A box that starts GBA games with Batocera's default core, the mock RomM with no saves,
    a downloader, and the mock's "apotris" cart."""
    main = isolated / "defaults.yml"
    main.write_text(DEFAULTS)
    monkeypatch.setattr(rommlib, "EMULATOR_DEFAULTS", ((str(main), str(isolated / "defaults-arch.yml")),))
    mock(fast_mock_url, reset=True)
    cfg = dict(rommlib.DEFAULT_CONFIG, url=fast_mock_url, token="demo")
    api = rommlib.Api.from_config(cfg)
    lib = rommlib.Library()
    d = rommlib.Downloader(api, lib, cfg)
    d.es = {"gba": {".gba", ".zip"}}
    gba = next(p["id"] for p in api.platforms() if p["fs_slug"] == "gba")
    cart = api.roms(platform_ids=[gba], search="apotris")["items"][0]

    class Box:
        url = fast_mock_url
        srm = os.path.join(rommlib.SAVES_ROOT, "gba", cart["fs_name_no_ext"] + ".srm")

        def add(self, **kw):
            kw.setdefault("rom_id", cart["id"])
            kw.setdefault("emulator", "mgba")
            kw.setdefault("file_name", "Apotris [2026-01-01].srm")
            kw["hex"] = kw.pop("data", SAVE).hex()
            return mock(fast_mock_url, add=kw)

        def asked(self):
            return mock(fast_mock_url)["asked"]

        def game(self):
            """The cart as a file in roms/gba, without a download (for the rules alone)."""
            p = os.path.join(rommlib.ROMS_ROOT, "gba", cart["fs_name"])
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(b"cart")
            return p

        def restore(self, system="gba", **settings):
            return rommlib.restore_save(api, lib, dict(cfg, **settings), cart, system, [self.game()])
    b = Box()
    b.api, b.lib, b.d, b.cart, b.cfg = api, lib, d, cart, cfg
    yield b
    d.close()
    mock(fast_mock_url, reset=True)


def test_a_downloaded_game_with_no_save_here_gets_the_newest_one_from_romm(box):
    box.add(data=b"old" * 100, updated_at="2026-03-01T10:00:00+00:00")
    box.add(updated_at="2026-11-05T08:30:00.250000+00:00")
    j = box.d.enqueue(box.cart, "gba")
    _wait([j])
    assert j.state == "Done" and j.save_restored and not j.warn, j.message
    assert open(box.srm, "rb").read() == SAVE
    assert os.listdir(os.path.dirname(box.srm)) == [os.path.basename(box.srm)]      # no temp file left
    rec = rommlib.read_installed()[str(box.cart["id"])]
    assert rec["save"]["path"] == box.srm and rec["save"]["romm_save"] == 2
    assert box.srm not in rec["files"] and box.srm not in rec["paths"]
    # Activity lists it after a restart too
    box.d.save_queue()
    assert [h.get("save_restored") for h in rommlib.Downloader.saved_history()] == [True]
    # deleting the game leaves the save, as it leaves every save
    box.lib.uninstall(box.cart, "gba")
    assert not os.path.exists(os.path.join(rommlib.ROMS_ROOT, "gba", box.cart["fs_name"]))
    assert open(box.srm, "rb").read() == SAVE


@pytest.mark.parametrize("there", ["{stem}.srm", "{stem}.state", "{stem}.state1", "{stem}.state.auto", "{stem}.rtc",
                                   "mgba/{stem}.srm", "roms:{stem}.sav", "roms:{stem}.state2"])
def test_a_save_or_state_already_here_is_never_touched_and_romm_isnt_asked(box, there):
    game = box.game()
    stem = box.cart["fs_name_no_ext"]
    folder = os.path.dirname(game) if there.startswith("roms:") else os.path.join(rommlib.SAVES_ROOT, "gba")
    mine = os.path.join(folder, there.replace("roms:", "").format(stem=stem))
    os.makedirs(os.path.dirname(mine), exist_ok=True)
    open(mine, "wb").write(b"my own progress")
    box.add()
    assert box.restore() is None
    assert open(mine, "rb").read() == b"my own progress" and box.asked() == 0
    assert there.endswith(".srm") and "/" not in there or not os.path.exists(box.srm)


def test_another_games_save_isnt_in_the_way(box):
    other = os.path.join(rommlib.SAVES_ROOT, "gba", box.cart["fs_name_no_ext"] + " 2.srm")
    os.makedirs(os.path.dirname(other))
    open(other, "wb").write(b"another game")
    box.add()
    assert box.restore() == box.srm and open(other, "rb").read() == b"another game"


@pytest.mark.parametrize("save", [
    {"emulator": "vba_next"}, {"emulator": None}, {"emulator": "retroarch"}, {"emulator": "mgba_standalone"},
    {"file_name": "Apotris.sav"}, {"file_name": "Apotris.zip"}, {"file_name": "Apotris.state"},
    {"missing_from_fs": True}, {"data": b""}, {"data": b"x" * (rommlib.SAVE_MAX + 1)}])
def test_a_save_in_another_format_stays_in_romm(box, save):
    box.add(**save)
    assert box.restore() is None and not os.path.exists(os.path.dirname(box.srm))


def test_the_newest_save_this_box_reads_is_the_one_taken(box):
    box.add(data=b"\x01" * 512, updated_at="2026-05-01T00:00:00+00:00")
    box.add(data=b"\x02" * 512, updated_at="2026-06-01T00:00:00+00:00")
    box.add(data=b"\x03" * 512, updated_at="2026-07-01T00:00:00+00:00", emulator="vba_next")    # newer, another emulator's
    box.add(data=b"\x04" * 512, updated_at="2026-08-01T00:00:00+00:00", rom_id=box.cart["id"] + 1)   # another game's
    assert box.restore() == box.srm and open(box.srm, "rb").read() == b"\x02" * 512


def test_turned_off_nothing_is_asked_or_written(box):
    box.add()
    assert box.restore(restore_saves=False) is None
    assert box.asked() == 0 and not os.path.exists(box.srm)
    assert rommlib.DEFAULT_CONFIG["restore_saves"] is True


def test_a_system_off_the_list_is_left_alone(box):
    box.add(emulator="mupen64plus_next")
    for system in ("n64", "ps2", "gamecube", "dreamcast"):
        assert system not in rommlib.SAVE_SYSTEMS and box.restore(system=system) is None
    assert box.asked() == 0 and not os.path.exists(os.path.join(rommlib.SAVES_ROOT, "n64"))


@pytest.mark.parametrize("mode", ["down", "noscope"])
def test_a_save_that_cant_be_fetched_never_fails_the_download(box, mode):
    box.add()
    mock(box.url, mode=mode)
    j = box.d.enqueue(box.cart, "gba")
    _wait([j])
    assert j.state == "Done" and not j.save_restored and not j.warn, j.message
    assert j.message.startswith("Ready to play") and not os.path.exists(box.srm)
    assert box.asked() >= 1 and box.api.down is None          # (a token without the scope isn't "rejected")
    assert os.path.isfile(os.path.join(rommlib.ROMS_ROOT, "gba", box.cart["fs_name"]))


@pytest.mark.parametrize("lie", [{"content_hash": "0" * 32}, {"file_size_bytes": 5}, {"content_hash": ""},
                                 {"content_hash": None}, {"content_hash": "not a checksum"}])    # (none to check by: not written)
def test_bytes_that_arent_the_save_romm_lists_arent_written(box, lie):
    box.add(**lie)
    assert box.restore() is None and not os.path.exists(box.srm)


@pytest.mark.parametrize("conf", ["gba.core=vba-m", "gba.emulator=mgba", 'gba["%s"].core=gpsp', "gba.folder[\"/x\"].core=gpsp",
                                  "global.retroarch.savefile_directory=/userdata/elsewhere",
                                  "gba.retroarch.sort_savefiles_enable=true",
                                  "gba.retroarch.savefiles_in_content_dir=true",
                                  "global.retroarch.sort_savefiles_by_content_enable=true",
                                  'gba["%s"].retroarch.savefile_directory=/userdata/elsewhere',
                                  'gba.folder["/x.y"].retroarch.savefile_directory=/userdata/elsewhere',
                                  "global.retroarchcore.some_core_memcard1=shared"])
def test_a_box_set_to_another_emulator_or_save_folder_gets_nothing(box, conf):
    os.makedirs(os.path.join(rommlib.USERDATA, "system"))
    with open(os.path.join(rommlib.USERDATA, "system", "batocera.conf"), "w") as f:
        f.write("# comment\nsnes.core=bsnes\n" + (conf % box.cart["fs_name"] if "%s" in conf else conf) + "\n")
    box.add()
    assert box.restore() is None and box.asked() == 0 and not os.path.exists(box.srm)


def test_the_boxs_own_choices_that_match_are_fine(box):
    os.makedirs(os.path.join(rommlib.USERDATA, "system"))
    with open(os.path.join(rommlib.USERDATA, "system", "batocera.conf"), "w") as f:
        f.write('snes.core=bsnes\ngba.emulator=libretro\ngba.core=mgba\ngba["Another Game.zip"].core=gpsp\ngba.videomode=auto\n')
    box.add()
    assert box.restore() == box.srm


@pytest.mark.parametrize("conf", ["global.retroarch.savestate_auto_save=1", "global.retroarch.savestate_auto_load=1",
                                  "gba.retroarch.savestate_directory=/userdata/elsewhere", "gba.retroarch.savestate_thumbnail_enable=true",
                                  "snes.retroarch.savefile_directory=/userdata/elsewhere", "gbadvance.retroarch.savefile_directory=/x",
                                  "global.retroarch.savefile_directory_backup=/x", "global.retroarch.video_driver=memcard",
                                  'gba["A hack of %s"].core=gpsp', 'gba["%s.bak"].emulator=mame'])
def test_a_setting_that_doesn_t_move_this_game_s_save_or_change_its_emulator_keeps_nothing_back(box, conf):
    """Settings of the save states, another system's, another game's whose name has this one's in
    it, and ones that only look like the settings that move the battery save."""
    os.makedirs(os.path.join(rommlib.USERDATA, "system"))
    with open(os.path.join(rommlib.USERDATA, "system", "batocera.conf"), "w") as f:
        f.write((conf % box.cart["fs_name"] if "%s" in conf else conf) + "\n")
    box.add()
    assert box.restore() == box.srm


def test_a_save_s_staged_name_taken_by_another_file_once_the_save_has_its_name_is_left_alone(isolated, monkeypatch):
    """Given its name by a rename, nothing of the app's is under the staged name: a file that
    takes it right after is someone else's."""
    dest = str(isolated / "saves" / "gba" / "Game.srm")
    real = rommlib._core.publish_new
    made = []

    def publish(tmp, d):
        how = real(tmp, d)
        if how == "rename":
            open(tmp, "wb").write(b"another's")
            made.append(tmp)
        return how
    _no_links(monkeypatch)
    if rommlib._core._renameat2 is None:
        pytest.skip("no renameat2 here")
    monkeypatch.setattr(rommlib._core, "publish_new", publish)
    assert rommlib._write_new(dest, b"save") is True
    assert open(dest, "rb").read() == b"save" and open(made[0], "rb").read() == b"another's"


def test_only_where_batocera_says_it_starts_the_system_with_that_core(box, monkeypatch):
    box.add()
    assert rommlib.box_emulator("gba") == ("libretro", "mgba") and rommlib.box_emulator("n64") == ("mupen64plus", "glide64mk2")
    assert rommlib.box_emulator("atari2600") is None
    arch = rommlib.EMULATOR_DEFAULTS[0][1]
    open(arch, "w").write("gba:\n  core: gpsp\n")                  # this kind of machine starts another core
    assert rommlib.box_emulator("gba") == ("libretro", "gpsp")
    assert box.restore() is None
    monkeypatch.setattr(rommlib, "EMULATOR_DEFAULTS", ((arch + ".none", arch + ".none"),))    # not a Batocera
    assert box.restore() is None and box.asked() == 0 and not os.path.exists(box.srm)


def test_several_game_files_or_a_playlist_get_nothing(box):
    box.add()
    game = box.game()
    other = game + ".2.gba"
    open(other, "wb").write(b"x")
    assert rommlib.restore_save(box.api, box.lib, box.cfg, box.cart, "gba", [game, other]) is None
    assert rommlib.restore_save(box.api, box.lib, box.cfg, box.cart, "gba", [os.path.dirname(game)]) is None
    assert box.asked() == 0


def _no_links(monkeypatch):
    def no_links(a, b):
        raise OSError(errno.EPERM, "no hard links here")
    monkeypatch.setattr(rommlib.os, "link", no_links)


def test_writing_never_replaces_a_file_even_without_hard_links(isolated, monkeypatch):
    dest = str(isolated / "saves" / "gba" / "Game.srm")
    assert rommlib._write_new(dest, b"first") is True
    assert rommlib._write_new(dest, b"second") is False and open(dest, "rb").read() == b"first"
    _no_links(monkeypatch)
    if rommlib._core._renameat2 is None:
        pytest.skip("no renameat2 here")
    assert rommlib._write_new(dest, b"third") is False and open(dest, "rb").read() == b"first"
    other = str(isolated / "saves" / "gba" / "Other.srm")
    assert rommlib._write_new(other, b"fourth") is True and open(other, "rb").read() == b"fourth"
    assert sorted(os.listdir(os.path.dirname(dest))) == ["Game.srm", "Other.srm"]


def test_a_save_is_never_written_under_its_real_name_bit_by_bit(isolated, monkeypatch):
    """However the drive names a finished file (a hard link, a rename that refuses to replace),
    the emulator's own file name is never opened for writing: stopped midway, part of a save
    there would pass for the player's progress. A drive that can do neither gets no save."""
    dest = str(isolated / "saves" / "gba" / "Game.srm")
    opened = []
    real = os.open
    monkeypatch.setattr(os, "open", lambda p, *a, **k: (opened.append(os.fspath(p)), real(p, *a, **k))[1])
    assert rommlib._write_new(dest, b"first") is True and dest not in opened
    os.remove(dest)
    _no_links(monkeypatch)
    if rommlib._core._renameat2 is not None:
        assert rommlib._write_new(dest, b"second") is True and dest not in opened
        assert open(dest, "rb").read() == b"second"
        os.remove(dest)
    monkeypatch.setattr(rommlib._core, "_renameat2", None)
    assert rommlib._write_new(dest, b"third") is None and dest not in opened
    assert os.listdir(os.path.dirname(dest)) == []


def test_a_rename_the_drive_refuses_declines_too(isolated, monkeypatch):
    dest = str(isolated / "saves" / "gba" / "Game.srm")
    _no_links(monkeypatch)

    class Refuses:
        def __call__(self, *a):
            rommlib._core.ctypes.set_errno(errno.EINVAL)
            return -1
    monkeypatch.setattr(rommlib._core, "_renameat2", Refuses())
    assert rommlib._write_new(dest, b"x") is None and os.listdir(os.path.dirname(dest)) == []


def test_a_drive_that_can_t_name_a_whole_file_in_one_step_gets_no_save(box, monkeypatch):
    box.add()
    _no_links(monkeypatch)
    monkeypatch.setattr(rommlib._core, "_renameat2", None)
    game = box.game()
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba", [game]) == (None, rommlib.NOT_BROUGHT)
    assert not os.path.exists(box.srm) and os.listdir(os.path.dirname(box.srm)) == []
    assert box.restore() is None


def test_a_file_under_the_name_a_save_is_staged_as_is_never_written_over(isolated, monkeypatch):
    dest = str(isolated / "saves" / "gba" / "Game.srm")
    os.makedirs(os.path.dirname(dest))
    theirs = os.path.join(os.path.dirname(dest), ".romm-save-1-000000000000.tmp")
    open(theirs, "wb").write(b"the owner's")
    monkeypatch.setattr(rommlib.os, "getpid", lambda: 1)
    monkeypatch.setattr(rommlib.os, "urandom", lambda n: bytes(n))
    with pytest.raises(FileExistsError):
        rommlib._write_new(dest, b"save")
    assert open(theirs, "rb").read() == b"the owner's" and not os.path.exists(dest)


def test_every_listed_system_names_its_core(isolated):
    assert set(rommlib.SAVE_SYSTEMS) == {"nes", "snes", "gb", "gbc", "gba", "megadrive", "psx", "nds"}
    assert rommlib.SAVE_EXTS == {"nds": ".sav"}
    for emulator, core, names in rommlib.SAVE_SYSTEMS.values():
        assert emulator == "libretro" and core and names and all(n == n.lower() for n in names)


# ---- asked for from a game's page: the same engine, with why

def test_asked_for_a_game_on_the_box_brings_its_save_and_says_why_not(box):
    box.d.enqueue(box.cart, "gba")
    _wait(box.d.jobs)
    assert not os.path.exists(box.srm) and rommlib.save_wanted(box.lib, box.cart, "gba")
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.NO_SAVE)
    box.add(emulator="vba_next")
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.OTHER_SAVE)
    box.add(content_hash="0" * 32, updated_at="2026-12-01T00:00:00+00:00")
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.BAD_SAVE)
    # the newest has no checksum in RomM: said as that, nothing fetched (and never an older one in its place)
    box.add(content_hash="", updated_at="2026-12-01T12:00:00+00:00")
    fetched, real = [], box.api.save_content
    box.api.save_content = lambda *a, **k: (fetched.append(a), real(*a, **k))[1]
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.SAVE_UNCHECKED)
    assert fetched == [] and not os.path.exists(box.srm)
    box.add(updated_at="2026-12-02T00:00:00+00:00")
    assert rommlib.bring_save(box.api, box.lib, dict(box.cart), "gba") == (box.srm, rommlib.BROUGHT)
    assert open(box.srm, "rb").read() == SAVE
    assert rommlib.read_installed()[str(box.cart["id"])]["save"]["path"] == box.srm
    # again: the save that's here now is never touched, and RomM isn't asked
    asked = box.asked()
    assert not rommlib.save_wanted(box.lib, box.cart, "gba")
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.SAVE_HERE)
    assert box.asked() == asked and open(box.srm, "rb").read() == SAVE
    assert rommlib.bring_save(box.api, box.lib, box.cart, "n64") == (None, rommlib.NOT_BROUGHT)


def test_asked_for_it_comes_whatever_the_setting_says_and_a_box_set_otherwise_gets_nothing(box):
    box.add()
    game = box.game()
    assert box.restore(restore_saves=False) is None
    os.makedirs(os.path.join(rommlib.USERDATA, "system"))
    conf = os.path.join(rommlib.USERDATA, "system", "batocera.conf")
    open(conf, "w").write("gba.core=gpsp\n")
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba", [game]) == (None, rommlib.OTHER_BOX)
    os.remove(conf)
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba", [game]) == (box.srm, rommlib.BROUGHT)


def test_the_detail_record_lists_your_saves(box):
    assert rommlib.romm_saves(box.api.rom(box.cart["id"])) == [] and rommlib.romm_saves({"user_saves": None}) == []
    box.add()
    assert [s["emulator"] for s in rommlib.romm_saves(box.api.rom(box.cart["id"]))] == ["mgba"]


# ---- PlayStation: the game's own memory card 1 (pcsx_rearmed's .srm), named after what starts

CARD = b"MC" + bytes(125) + b"\x0e" + bytes(rommlib.PSX_CARD - 128)


@pytest.fixture
def disc(box, isolated):
    """A PlayStation box (pcsx_rearmed) and a disc game's files in roms/psx, as a download leaves them."""
    open(rommlib.EMULATOR_DEFAULTS[0][0], "a").write("psx:\n  emulator: libretro\n  core:     pcsx_rearmed\n"
                                                    "nds:\n  emulator: libretro\n  core:     melonds\n")
    folder = os.path.join(rommlib.ROMS_ROOT, "psx", "Lorem Disc (World)")
    os.makedirs(folder)
    for name in ("Lorem Disc (World).cue", "Lorem Disc (World) (Track 1).bin", "Lorem Disc (World) (Track 2).bin"):
        open(os.path.join(folder, name), "wb").write(b"disc")
    box.folder, box.rom = folder, dict(box.cart, fs_name="Lorem Disc (World).zip", fs_name_no_ext="Lorem Disc (World)")
    box.card = os.path.join(rommlib.SAVES_ROOT, "psx", "Lorem Disc (World).srm")
    box.psx = lambda **kw: box.add(**dict({"emulator": "pcsx_rearmed", "file_name": "Lorem Disc (World).srm", "data": CARD}, **kw))
    return box


def test_a_playstation_games_own_card_lands_named_after_its_cue(disc):
    disc.psx()
    assert rommlib.restore_save(disc.api, disc.lib, disc.cfg, disc.rom, "psx", [disc.folder]) == disc.card
    assert open(disc.card, "rb").read() == CARD
    assert os.listdir(os.path.dirname(disc.card)) == ["Lorem Disc (World).srm"]


def test_a_playlist_names_the_card_when_it_is_what_starts(disc):
    disc.psx()
    m3u = os.path.join(rommlib.ROMS_ROOT, "psx", "Lorem Set (World).m3u")
    open(m3u, "w").write("Lorem Disc (World)/Lorem Disc (World).cue\n")
    want = os.path.join(rommlib.SAVES_ROOT, "psx", "Lorem Set (World).srm")
    assert rommlib.restore_save(disc.api, disc.lib, disc.cfg, disc.rom, "psx", [disc.folder, m3u]) == want
    # two playlists, or two disc images and no playlist: nothing says which one starts
    os.remove(want)
    open(m3u + ".2.m3u", "w").write("x\n")
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder, m3u, m3u + ".2.m3u"]) == (None, rommlib.NOT_BROUGHT)
    open(os.path.join(disc.folder, "Lorem Disc 2 (World).cue"), "w").write("x")
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder]) == (None, rommlib.NOT_BROUGHT)
    assert not os.path.exists(want) and not os.path.exists(disc.card)


@pytest.mark.parametrize("there", ["Lorem Disc (World).srm", "Lorem Disc (World).state", "Lorem Disc (World) (Track 1).srm"])
def test_a_card_or_state_of_any_of_its_files_is_in_the_way(disc, there):
    disc.psx()
    mine = os.path.join(rommlib.SAVES_ROOT, "psx", there)
    os.makedirs(os.path.dirname(mine))
    open(mine, "wb").write(b"mine")
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder]) == (None, rommlib.SAVE_HERE)
    assert open(mine, "rb").read() == b"mine" and disc.asked() == 0


def test_the_card_every_game_shares_isnt_in_the_way_and_is_never_touched(disc):
    disc.psx()
    shared = os.path.join(rommlib.SAVES_ROOT, "psx", "pcsx-card2.mcd")
    os.makedirs(os.path.dirname(shared))
    open(shared, "wb").write(b"card two")
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder])[1] == rommlib.BROUGHT
    assert open(shared, "rb").read() == b"card two"


@pytest.mark.parametrize("save", [{"data": CARD[:8192]}, {"data": CARD + b"x"}, {"data": b"XX" + CARD[2:]},
                                  {"emulator": "mednafen_psx_hw"}, {"emulator": "duckstation"},
                                  {"file_name": "Lorem Disc (World).mcd"}, {"file_name": "Lorem Disc (World).mcr"}])
def test_only_a_whole_card_from_the_same_core_is_taken(disc, save):
    disc.psx(**save)
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder])[0] is None
    assert not os.path.exists(os.path.dirname(disc.card))


def test_a_disc_of_a_set_under_one_playlist_gets_nothing(disc, monkeypatch):
    disc.psx()
    monkeypatch.setattr(disc.lib, "group_for", lambda rid: {"title": "Lorem Set", "rom_ids": [rid, rid + 1]})
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder]) == (None, rommlib.NOT_BROUGHT)
    assert not rommlib.save_wanted(disc.lib, disc.rom, "psx") and disc.asked() == 0


def test_a_core_option_that_moves_the_card_stops_it(disc):
    disc.psx()
    os.makedirs(os.path.join(rommlib.USERDATA, "system"))
    open(os.path.join(rommlib.USERDATA, "system", "batocera.conf"), "w").write("psx.retroarchcore.pcsx_rearmed_memcard1=shared\n")
    assert rommlib.bring_save(disc.api, disc.lib, disc.rom, "psx", [disc.folder]) == (None, rommlib.OTHER_BOX)


# ---- Nintendo DS: melonDS reads the cartridge's save as <game>.sav, and no .srm

def test_a_ds_save_lands_as_the_sav_melonds_reads_and_a_srm_stays_in_romm(disc):
    game = os.path.join(rommlib.ROMS_ROOT, "nds", "Lorem Cart (World).nds")
    os.makedirs(os.path.dirname(game))
    open(game, "wb").write(b"cart")
    rom = dict(disc.cart, fs_name="Lorem Cart (World).nds", fs_name_no_ext="Lorem Cart (World)")
    sav = os.path.join(rommlib.SAVES_ROOT, "nds", "Lorem Cart (World).sav")
    disc.add(emulator="melonds", file_name="Lorem Cart (World).srm", data=b"\x01" * 8192)       # (RomM's web player names it so)
    disc.add(emulator="desmume2015", file_name="Lorem Cart (World).sav", data=b"\x02" * 8192)
    assert rommlib.bring_save(disc.api, disc.lib, rom, "nds", [game]) == (None, rommlib.OTHER_SAVE)
    big = b"\x03" * (rommlib.SAVE_MAX + 4096)                  # a flash save past the battery saves' cap
    disc.add(emulator="melonds", file_name="Lorem Cart (World).sav", data=big)
    assert rommlib.bring_save(disc.api, disc.lib, rom, "nds", [game]) == (sav, rommlib.BROUGHT)
    assert open(sav, "rb").read() == big and os.listdir(os.path.dirname(sav)) == ["Lorem Cart (World).sav"]


# ---- the game's page: RomM's saves among the facts, Bring my save from RomM in its Actions

@pytest.fixture
def app(isolated, rb, monkeypatch, fast_mock_url):
    """An App on the mock RomM (no saves in it) whose background work runs at once."""
    import pygame
    monkeypatch.setenv("ROMM_URL", fast_mock_url)
    monkeypatch.setenv("ROMM_TOKEN", "demo")
    mock(fast_mock_url, reset=True)
    pygame.init()
    a = rb.App(None, headless=True)

    def bg(fn, done=None, err=None):
        try:
            r = fn()
        except Exception as e:                      # noqa: BLE001
            (err or (lambda e: a.toast(str(e))))(e)
            return
        if done:
            done(r)
    monkeypatch.setattr(a, "bg", bg)
    a.load_platforms()
    yield a
    mock(fast_mock_url, reset=True)


def test_a_game_on_the_box_with_no_save_offers_the_one_romm_holds(app, rb, isolated, monkeypatch):
    main = isolated / "defaults.yml"
    main.write_text(DEFAULTS)
    monkeypatch.setattr(rommlib, "EMULATOR_DEFAULTS", ((str(main), str(isolated / "none.yml")),))
    gba = next(p for p in app.api.platforms() if p["fs_slug"] == "gba")
    rom = app.api.roms(platform_ids=[gba["id"]], search="apotris")["items"][0]
    game = os.path.join(rommlib.ROMS_ROOT, "gba", rom["fs_name"])
    os.makedirs(os.path.dirname(game))
    open(game, "wb").write(b"cart")
    app.library.mark(rom, "gba", [game])
    srm = os.path.join(rommlib.SAVES_ROOT, "gba", rom["fs_name_no_ext"] + ".srm")

    def entry(page):
        page.open_menu()
        got = [e for e in app.modal.entries if e and e[0] == "Bring my save from RomM"]
        app.modal = None
        return got[0] if got else None
    page = rb.GameScreen(app, rom)
    app.push(page)
    page.facts(page.record())                   # (the record and the box's facts come at once here)
    assert dict(page.facts(page.record()))["Saves"] == "" and entry(page) is None       # RomM holds none: nothing offered
    mock(app.api.base, add={"rom_id": rom["id"], "emulator": "mgba", "file_name": "a.srm", "hex": SAVE.hex()})
    app.details.pop(rom["id"], None)
    page = rb.GameScreen(app, rom)
    app.push(page)
    page.facts(page.record())                   # (the record and the box's facts come at once here)
    assert dict(page.facts(page.record()))["Saves"] == "1 in RomM · none here"
    entry(page)[2]()
    assert open(srm, "rb").read() == SAVE and app.toasts[-1][0] == "Your save from RomM is on this box"
    assert dict(page.facts(page.record()))["Saves"] == "1 in RomM" and entry(page) is None      # here now: not offered again
    # a game that isn't on the box: the fact alone
    os.remove(game)
    os.remove(srm)
    app.library.update(lambda inst: inst.pop(str(rom["id"]), None))
    page = rb.GameScreen(app, rom)
    app.push(page)
    page.facts(page.record())                   # (the record and the box's facts come at once here)
    assert dict(page.facts(page.record()))["Saves"] == "1 in RomM" and entry(page) is None


def test_asked_from_the_page_it_says_why_nothing_came(app, rb, isolated, monkeypatch):
    main = isolated / "defaults.yml"
    main.write_text(DEFAULTS)
    monkeypatch.setattr(rommlib, "EMULATOR_DEFAULTS", ((str(main), str(isolated / "none.yml")),))
    gba = next(p for p in app.api.platforms() if p["fs_slug"] == "gba")
    rom = app.api.roms(platform_ids=[gba["id"]], search="apotris")["items"][0]
    game = os.path.join(rommlib.ROMS_ROOT, "gba", rom["fs_name"])
    os.makedirs(os.path.dirname(game))
    open(game, "wb").write(b"cart")
    app.library.mark(rom, "gba", [game])
    mock(app.api.base, add={"rom_id": rom["id"], "emulator": "vba_next", "file_name": "a.srm", "hex": SAVE.hex()})
    page = rb.GameScreen(app, rom)
    app.push(page)
    page.facts(page.record())                   # (the record and the box's facts come at once here)
    page.bring_save()
    assert "another emulator" in app.toasts[-1][0] and not os.path.exists(os.path.join(rommlib.SAVES_ROOT, "gba"))
    mock(app.api.base, mode="down")
    page.bring_save()
    assert not os.path.exists(os.path.join(rommlib.SAVES_ROOT, "gba")) and "another emulator" not in app.toasts[-1][0]


# -- a cart RomM keeps as a folder (every game with a patch/ folder is one) --

def _folder_cart(box, monkeypatch, *more, es=("{ext}", ".7z")):
    """The cart downloaded as roms/gba/<name>/<its file>, with more files beside it in there
    ({stem}, {ext}: the cart's own name and extension); es: what EmulationStation lists for gba."""
    stem, ext = box.cart["fs_name_no_ext"], os.path.splitext(box.cart["fs_name"])[1]
    more = [n.format(stem=stem, ext=ext) for n in more]
    monkeypatch.setattr(rommlib, "load_es_systems", lambda *a, **k: {"gba": {e.format(ext=ext) for e in es}} if es else {})
    folder = os.path.join(rommlib.ROMS_ROOT, "gba", stem)
    os.makedirs(os.path.join(folder, "patch"), exist_ok=True)
    cart = os.path.join(folder, box.cart["fs_name"])
    for p in [cart] + [os.path.join(folder, n) for n in more]:
        open(p, "wb").write(b"cart")
    box.lib.mark(box.cart, "gba", [folder], files=[cart])
    return folder


def test_a_cart_kept_in_a_folder_gets_its_save_named_after_the_one_file_that_starts(box, monkeypatch):
    """It got none ("0 files, not one that starts"): only files were looked at, never a folder."""
    box.add()
    folder = _folder_cart(box, monkeypatch, "{stem}.ips", "Readme.txt", "patch/Other.bps")
    assert rommlib.save_wanted(box.lib, box.cart, "gba")
    assert rommlib.restore_save(box.api, box.lib, box.cfg, box.cart, "gba", [folder]) == box.srm
    assert open(box.srm, "rb").read() == SAVE and rommlib.read_installed()[str(box.cart["id"])]["save"]["path"] == box.srm
    # asked again: the save that's here now is in the way
    assert not rommlib.save_wanted(box.lib, box.cart, "gba")
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.SAVE_HERE)
    os.remove(box.srm)
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (box.srm, rommlib.BROUGHT)   # from its page


@pytest.mark.parametrize("more, es", [(("Hack ({stem}){ext}",), ("{ext}", ".7z")),     # two that start
                                      (("{stem}.7z",), ("{ext}", ".7z")),
                                      (("{stem}.m3u",), ("{ext}", ".m3u")),            # a playlist starts too
                                      (("{stem}.m3u",), (".m3u",)),                    # only a playlist starts
                                      (("sub/{stem} (v2){ext}",), ("{ext}",)),         # one deeper in
                                      ((), ()),                                        # the box doesn't say what starts
                                      ((), (".7z",))])                                 # nothing in it starts
def test_a_folder_with_no_one_file_that_starts_gets_no_save(box, monkeypatch, more, es):
    box.add()
    stem = box.cart["fs_name_no_ext"]
    os.makedirs(os.path.join(rommlib.ROMS_ROOT, "gba", stem, "sub"))
    folder = _folder_cart(box, monkeypatch, *more, es=es)
    assert not rommlib.save_wanted(box.lib, box.cart, "gba")
    assert rommlib.restore_save(box.api, box.lib, box.cfg, box.cart, "gba", [folder]) is None
    assert rommlib.bring_save(box.api, box.lib, box.cart, "gba") == (None, rommlib.NOT_BROUGHT)
    assert box.asked() == 0 and not os.path.exists(box.srm)


@pytest.mark.parametrize("there", ["saves:{stem}.srm", "saves:{stem}.state1", "{stem}.sav", "{stem}.state", "saves:Readme.srm"])
def test_a_save_or_state_a_folder_game_has_is_never_touched(box, monkeypatch, there):
    """In saves/<system>, or in the game's folder beside the cart; one named after another file of
    the folder counts too (it may be what the owner starts)."""
    box.add()
    folder = _folder_cart(box, monkeypatch, "Readme.txt")
    name = there.replace("saves:", "").format(stem=box.cart["fs_name_no_ext"])
    mine = os.path.join(os.path.join(rommlib.SAVES_ROOT, "gba") if there.startswith("saves:") else folder, name)
    os.makedirs(os.path.dirname(mine), exist_ok=True)
    open(mine, "wb").write(b"my own progress")
    assert not rommlib.save_wanted(box.lib, box.cart, "gba")
    assert rommlib.restore_save(box.api, box.lib, box.cfg, box.cart, "gba", [folder]) is None
    assert open(mine, "rb").read() == b"my own progress" and box.asked() == 0
    assert mine == box.srm or not os.path.exists(box.srm)
