"""Versions of one game in RomM (rom hacks, translations, revisions): told apart by their title wherever it shows."""
import rommlib

TITLE = "Lorem Quest: Émeraude"
STEMS = ["Lorem Quest - Emeraude (USA, Europe)",
         "Lorem Quest - Emeraude (USA, Europe) [Subset - Bonus]",
         "Lorem Quest - Emeraude (U) [T+Por1.0_Dolor]",
         "Lorem Quest - Emeraude (USA, Europe) (patched-Lorem_Quest_HardMode)",
         "Lorem Quest - Emeraude (USA, Europe) (Rev 1) (En,Fr)"]


def versions(stems, names=None):
    names = names or [TITLE] * len(stems)
    roms = [{"id": i + 1, "name": n, "fs_name_no_ext": s, "fs_name": s + ".zip"} for i, (s, n) in enumerate(zip(stems, names))]
    for r in roms:
        r["sibling_roms"] = [{k: o[k] for k in ("id", "name", "fs_name_no_ext")} for o in roms if o is not r]
    return roms


def test_versions_with_one_title_and_region_say_which_they_are():
    roms = versions(STEMS)
    assert [rommlib.version_label(r) for r in roms] == ["", "Subset - Bonus", "T+Por1.0 Dolor", "HardMode", "Rev 1, En,Fr"]
    roms[2]["fs_name_no_ext"] = "Lorem Quest - Emeraude [T+Por1.0_Dolor]"     # no region: it could be any
    assert rommlib.game_title({k: v for k, v in roms[2].items() if k != "_version"}) == TITLE + " (T+Por1.0 Dolor)"
    assert rommlib.other_versions(roms[0]) == [2, 3, 4, 5]


def test_short_region_codes_are_the_region():
    roms = versions(["Lorem (J) [T+Eng1.0]", "Lorem (Japan)", "Lorem (Germany)"], ["Lorem"] * 3)
    assert [rommlib.game_title(r) for r in roms] == ["Lorem (T+Eng1.0)", "Lorem", "Lorem"]


def test_a_game_that_needs_no_label_has_none():
    assert rommlib.game_title({"id": 1, "name": "Lorem", "fs_name_no_ext": "Lorem (USA) (Rev 2)"}) == "Lorem"     # the only one
    a, b = versions(["Lorem (USA) (En,Fr)", "Lorem (Europe) (En,De)"], ["Lorem"] * 2)
    assert [rommlib.game_title(r) for r in (a, b)] == ["Lorem", "Lorem"]                      # the region tells them apart
    a, b = versions(["Lorem (USA) (Rev 1)", "Lorem (Europe) (Beta)"], ["Lorem"] * 2)
    assert [rommlib.game_title(r) for r in (a, b)] == ["Lorem", "Lorem (Beta)"]
    a, b = versions(["Lorem (USA) (Hack)", "Lorem Two (USA)"], ["Lorem Plus", "Lorem"])
    assert rommlib.game_title(a) == "Lorem Plus"                                              # its title does
    d1, d2 = versions(["Lorem (USA) (Rev 1) (Disc 1)", "Lorem (USA) (Rev 1) (Disc 2)"], ["Lorem"] * 2)
    assert rommlib.game_title(d1) == "Lorem" and rommlib.other_versions(d1) == []             # the discs of one game


def test_a_game_romm_does_not_know_is_told_by_its_tags():
    rom = {"id": 1, "name": "Lorem", "fs_name_no_ext": "Lorem (USA) (Unl) (patched-Other_Title)", "sibling_roms": []}
    assert rommlib.game_title(dict(rom, is_identified=True)) == "Lorem"
    assert rommlib.game_title(dict(rom, is_identified=False)) == "Lorem (Other Title)"


def test_what_every_version_says_is_left_out():
    a, b = versions(["Lorem (USA) (SGB Enhanced)", "Lorem (USA) (SGB Enhanced) (Hack)"], ["Lorem"] * 2)
    assert [rommlib.game_title(r) for r in (a, b)] == ["Lorem", "Lorem (Hack)"]


def test_a_file_named_after_the_hack_is_called_that():
    a, b = versions(["Dolor Edition", "Lorem (USA)"], ["Lorem"] * 2)
    assert [rommlib.game_title(r) for r in (a, b)] == ["Lorem (Dolor Edition)", "Lorem"]


def test_the_label_goes_to_the_queue_the_record_and_emulationstation(isolated, rb):
    rom = versions(STEMS)[1]
    want = TITLE + " (Subset - Bonus)"
    d = rommlib.Downloader(None, rommlib.Library(), rommlib.load_config(), persist=False)
    j = rommlib.Job(rom, "gba")
    slim = d._saved_rom(j)
    assert "sibling_roms" not in slim and rommlib.game_title(slim) == want == j.name
    assert rommlib.gamelist_entry(rom, "gba", [])["name"] == want
    assert rb.draw.rom_title(rom) == want


def test_other_versions_are_listed_by_title():
    roms = {r["id"]: r for r in versions(STEMS)}
    api = rommlib.Api.__new__(rommlib.Api)
    api.rom = lambda i: roms[i]
    assert [r["id"] for r in api.versions(roms[4])] == [1, 4, 5, 2, 3]
