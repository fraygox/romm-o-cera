"""Versions of one game in RomM (rom hacks, translations, revisions): told apart by their title wherever it shows."""
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import threading
import time
import zipfile

import pygame
import pytest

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
    api.rom, api.rom_batch = (lambda i: roms[i]), (lambda ids: None)                 # a RomM that gives one a request
    assert [r["id"] for r in api.versions(roms[4])] == [1, 4, 5, 2, 3]
    api.rom, api.rom_batch = None, (lambda ids: {i: roms[i] for i in ids if i != 2})  # all in one; one it has lost since
    assert [r["id"] for r in api.versions(roms[4])] == [1, 4, 5, 3]


# ------------------------------------------------ versions in a game's own folder

TOP = "roms/snes/Lorem Quest (Japan)"
GAME = {"id": 900, "platform_id": 3, "platform_slug": "snes", "platform_fs_slug": "snes", "name": "Lorem Quest", "fs_name": "Lorem Quest (Japan)",
        "fs_name_no_ext": "Lorem Quest (Japan)", "fs_extension": "", "full_path": TOP, "has_multiple_files": True, "ra_id": 5,
        "languages": ["Japanese"], "sibling_roms": []}


def zipped(name, data):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name, data)
    return b.getvalue()


def folder_game(*inner, own="Lorem Quest (Japan).sfc", data_of=None, **more):
    """RomM's record of a game in a folder, with inner "translation/X.sfc" files beside its own."""
    files = []
    for i, rel in enumerate((own,) + inner):
        data = (data_of or {}).get(rel) or ("%s|" % rel).encode() * 200
        files.append({"id": 50 + i, "rom_id": 900, "file_name": rel.rsplit("/", 1)[-1], "full_path": TOP + "/" + rel,
                      "file_size_bytes": len(data), "md5_hash": hashlib.md5(data).hexdigest(), "_data": data,
                      "category": rel.split("/")[0] if "/" in rel else "game"})
        if data[:2] == b"PK":                           # RomM hashes what's in a zip
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files[-1]["archive_members"] = [{"name": m.filename, "size": m.file_size, "crc_hash": "%08x" % m.CRC}
                                                for m in z.infolist()]
                files[-1]["md5_hash"] = hashlib.md5(z.read(z.namelist()[0])).hexdigest()
    return dict(GAME, files=files, fs_size_bytes=sum(f["file_size_bytes"] for f in files), **more)


def test_hacks_and_translations_in_a_games_folder_are_games_of_their_own():
    rom = folder_game("translation/English v1.0.sfc", "translation/Lorem Quest (Japan) (patched-Lorem-Quest-English-v0.3-beta).zip",
                      "hack/Lorem Quest (Japan).sfc", "hack/Lorem Quest - Dolor [T+Por].sfc", "hack/loose.ips", "hack/readme.txt",
                      "dlc/More.sfc")
    got = {v["fs_name"]: v for v in rommlib.inner_versions(rom)}
    assert {n: rommlib.game_title(v) for n, v in got.items()} == {
        "Lorem Quest (Japan) (English v1.0).sfc": "Lorem Quest (English v1.0)",
        "Lorem Quest (Japan) (patched-Lorem-Quest-English-v0.3-beta).zip": "Lorem Quest (English v0.3 beta)",
        "Lorem Quest (Japan) (Hack).sfc": "Lorem Quest (Hack)",
        "Lorem Quest (Japan) (Dolor) [T+Por].sfc": "Lorem Quest (Dolor, T+Por)"}
    assert [v["languages"] for v in got.values() if "nglish" in v["fs_name"]] == [["English"]] * 2
    v = got["Lorem Quest (Japan) (English v1.0).sfc"]
    assert v["id"] == -51 and v["_of"] == 900 and "ra_id" not in v and not rommlib.rom_is_folder(v)
    assert set(rommlib.other_versions(rom)) == {x["id"] for x in got.values()}
    assert 900 in rommlib.other_versions(v) and -51 not in rommlib.other_versions(v)
    assert rommlib.inner_versions(v) == []
    assert [f["id"] for f in rommlib.romm_game_files(rom)] == [50]                # the game itself stays what it was


def test_a_version_never_takes_another_versions_file_name():
    rom = folder_game("hack/Lorem Quest (USA).sfc", "hack/Lorem Quest Kaizo.sfc", sibling_roms=[
        {"id": 901, "name": "Lorem Quest", "fs_name_no_ext": "Lorem Quest (Japan) (Hack)"}])
    assert [v["fs_name"] for v in rommlib.inner_versions(rom)] == ["Lorem Quest (Japan) (Hack) (Hack 51).sfc",
                                                                   "Lorem Quest (Japan) (Kaizo).sfc"]


def test_a_cue_and_its_tracks_are_one_version_and_a_folder_is_one():
    rom = folder_game("translation/L (En).cue", "translation/L (En) (Track 1).bin", "translation/L (En) (Track 2).bin",
                      "hack/Dolor/a.cue", "hack/Dolor/a.bin", "hack/Notes/readme.txt")
    def names(rom):
        return [(v["fs_name"], len(v["files"]), rommlib.rom_is_folder(v)) for v in rommlib.inner_versions(rom)]
    assert names(rom) == [("Lorem Quest (Japan) (Dolor)", 2, True), ("Lorem Quest (Japan) (L) (En)", 3, True)]
    assert names(folder_game("translation/disc.gdi", "translation/track01.bin", "translation/track02.raw")) == [
        ("Lorem Quest (Japan) (disc)", 3, True)]
    assert names(folder_game("translation/L (En).cue", "translation/L.bin")) == [("Lorem Quest (Japan) (L) (En)", 2, True)]
    assert names(folder_game("hack/Lorem Quest (Japan) (Disc 1).chd", "hack/Lorem Quest (Japan) (Disc 2).chd")) == [
        ("Lorem Quest (Japan) (Hack) (Disc 1).chd", 1, False), ("Lorem Quest (Japan) (Hack) (Disc 2).chd", 1, False)]
    assert len(names(folder_game("hack/Kaizo.sfc", "hack/Kaizo.zip"))) == 2


@pytest.fixture
def folder_romm():
    """A RomM with one game whose folder holds a translation and a hack."""
    with serving(folder_game("translation/English v1.0.sfc", "hack/Dolor.sfc")) as got:
        yield got


@contextlib.contextmanager
def serving(rom):
    files = {f["id"]: f for f in rom["files"]}
    plain = dict(rom, files=[{k: v for k, v in f.items() if k != "_data"} for f in rom["files"]])
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            m = re.match(r"/api/roms/(\d+)(/files/content/|/files$|$)", self.path)
            if m and m.group(2) == "/files/content/":
                data = files[int(m.group(1))]["_data"]
            elif m and (m.group(2) == "/files" and int(m.group(1)) in files or m.group(1) == "900"):
                data = json.dumps({"rom_id": 900} if m.group(2) else plain).encode()
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % srv.server_port, asked
    srv.shutdown()
    srv.server_close()


def test_a_translation_in_a_games_folder_downloads_beside_the_game(isolated, folder_romm, fake_es):
    url, asked = folder_romm
    cfg = dict(rommlib.DEFAULT_CONFIG, url=url, token="demo")
    api, lib = rommlib.Api.from_config(cfg), rommlib.Library()
    d = rommlib.Downloader(api, lib, cfg)
    base = api.rom(900)
    tr = next(v for v in api.versions(base) if v["id"] == -51)
    assert api.rom(-51)["fs_name"] == tr["fs_name"] and [r["id"] for r in api.versions(tr)].count(900) == 1

    def get(rom):
        j = d.enqueue(rom, "snes")
        t = time.time()
        while j.active and time.time() - t < 30:
            time.sleep(.02)
        assert j.state == rommlib.Job.DONE, j.message
        return j
    assert get(tr).verified is True
    assert lib.is_installed(tr, "snes") and not lib.is_installed(base, "snes")
    get(base)
    mine, theirs = lib.paths_for(tr, "snes"), lib.paths_for(base, "snes")
    assert mine and theirs and not set(mine) & set(theirs)
    assert os.path.basename(mine[0]) == "Lorem Quest (Japan) (English v1.0).sfc"
    assert open(mine[0], "rb").read().startswith(b"translation/English v1.0.sfc|")
    assert lib.snapshot()["-51"]["name"] == "Lorem Quest (English v1.0)"
    listed = {k: v for k, v in base.items() if k not in ("files", "sibling_roms")}        # RomM's list: no versions
    got = rommlib.compare_games([listed], lib.snapshot(), rommlib.local_games("snes"), "snes")
    assert got["counts"].get("not_in_romm", 0) == 0 and {i["status"] for i in got["items"]} == {"matches"}
    lib.uninstall(base, "snes")
    assert os.path.exists(mine[0]) and not any(os.path.exists(p) for p in theirs)
    assert not any("/-" in p for p in asked)                                               # never an id RomM has none of


def fetch(d, rom, system):
    j = d.enqueue(rom, system)
    t = time.time()
    while j.active and time.time() - t < 30:
        time.sleep(.02)
    assert j.state == rommlib.Job.DONE, j.message
    return j


@pytest.mark.parametrize("first", ["game", "translation"])
def test_a_zipped_translation_called_what_the_original_is_keeps_to_itself(isolated, fake_es, first):
    """Its archive holds the original's own folder and file name: it still lands in a folder of its own,
    and deleting either leaves the other."""
    inside = "Lorem Quest (Japan)/Lorem Quest (Japan).iso"
    rom = folder_game("translation/English v1.0.zip", own="Lorem Quest (Japan).iso", data_of={
        "translation/English v1.0.zip": zipped(inside, b"translated" * 5000)})
    with serving(rom) as (url, _):
        cfg = dict(rommlib.DEFAULT_CONFIG, url=url, token="demo", chd=False)
        api, lib = rommlib.Api.from_config(cfg), rommlib.Library()
        d = rommlib.Downloader(api, lib, cfg)
        base, tr = api.rom(900), api.rom(-51)
        for r in ((base, tr) if first == "game" else (tr, base)):
            fetch(d, r, "ps2")
        assert lib.paths_for(tr, "ps2") == [os.path.join(rommlib.ROMS_ROOT, "ps2", "Lorem Quest (Japan) (English v1.0)")]
        game = os.path.join(rommlib.ROMS_ROOT, "ps2", "Lorem Quest (Japan)", "Lorem Quest (Japan).iso")
        hack = os.path.join(lib.paths_for(tr, "ps2")[0], *inside.split("/"))
        assert os.path.isfile(game) and open(hack, "rb").read(10) == b"translated"
        # damaged: the check names the translation itself, never the original whose name its file has
        if first == "translation":
            with open(hack, "r+b") as f:
                f.truncate(1000)
            found, stats = rommlib.audit(api, {"ps2": []}, deep=False)
            assert [f["rom"]["id"] for f in found if f["path"] == hack] == [-51]
            assert stats["checked"] == 2
        lib.uninstall(tr if first == "game" else base, "ps2")
        assert os.path.exists(game) is (first == "game") and os.path.exists(hack) is (first != "game")


def test_deleting_a_game_leaves_another_ones_files_in_a_folder_they_share(isolated):
    lib, folder = rommlib.Library(), os.path.join(rommlib.ROMS_ROOT, "ps2", "Lorem")
    os.makedirs(folder)
    roms = [{"id": i, "name": "Lorem", "fs_name": "L%d.zip" % i, "fs_name_no_ext": "L%d" % i} for i in (1, 2)]
    files = [os.path.join(folder, "%d.iso" % r["id"]) for r in roms]
    for r, f in zip(roms, files):
        with open(f, "wb") as h:
            h.write(b"x" * 1000)
        lib.mark(r, "ps2", [folder], files=[f])
    lib.uninstall(roms[0], "ps2")
    assert not os.path.exists(files[0]) and os.path.exists(files[1]) and list(lib.snapshot()) == ["2"]
    lib.uninstall(roms[1], "ps2")
    assert not os.path.exists(folder) and not lib.snapshot()


def test_a_disc_sets_title_says_which_version_it_is():
    stems = ["Lorem (USA) (Disc 1)", "Lorem (USA) (Disc 2)", "Lorem (USA) [T+Por] (Disc 1)", "Lorem (USA) [T+Por] (Disc 2)"]
    assert [rommlib.set_title(r) for r in versions(stems, ["Lorem"] * 4)] == ["Lorem", "Lorem", "Lorem (T+Por)", "Lorem (T+Por)"]


def test_a_label_is_left_out_only_where_the_title_ends_with_it():
    rom = {"id": 1, "name": "Demolition Lorem", "fs_name_no_ext": "Demolition Lorem (USA) (Demo)", "is_identified": False}
    assert rommlib.game_title(rom) == "Demolition Lorem (Demo)"
    assert rommlib.game_title(dict(rom, name="Lorem Demo", _version="Demo")) == "Lorem Demo"


def test_a_queue_saved_without_the_label_gets_it_back(isolated, fake_es):
    rom = folder_game(sibling_roms=[{"id": 901, "name": "Lorem Quest", "fs_name_no_ext": "Lorem Quest (Japan) (Rev 1)"}],
                      fs_name_no_ext="Lorem Quest (Japan) [T+Por]")
    with serving(rom) as (url, _):
        cfg = dict(rommlib.DEFAULT_CONFIG, url=url, token="demo")
        lib = rommlib.Library()
        fetch(rommlib.Downloader(rommlib.Api.from_config(cfg), lib, cfg),
              dict({k: rom[k] for k in ("id", "name", "fs_name", "fs_name_no_ext", "platform_id")}, _version=""), "snes")
        assert lib.snapshot()["900"]["name"] == "Lorem Quest (T+Por)"


# ------------------------------------------------ a disc game zipped inside its folder in RomM

ISO = b"original" * 5000


def zip_game(own="Lorem Quest (Japan).zip", inside="Lorem Quest (Japan).iso", **more):
    return folder_game("hack/Kaizo.iso", own=own, data_of={own: zipped(inside, ISO)}, **more)


@contextlib.contextmanager
def box(rom):
    with serving(rom) as (url, asked):
        cfg = dict(rommlib.DEFAULT_CONFIG, url=url, token="demo", chd=False)
        api, lib = rommlib.Api.from_config(cfg), rommlib.Library()
        yield api, lib, rommlib.Downloader(api, lib, cfg), os.path.join(rommlib.ROMS_ROOT, "ps2", "Lorem Quest (Japan)")


def files_in(folder):
    return sorted(os.path.relpath(os.path.join(dp, n), folder) for dp, _, fns in os.walk(folder) for n in fns)


def no_zip(d):
    d.es = {"ps2": {".iso", ".chd", ".cue", ".m3u"}, "snes": {".sfc", ".zip"}}


def test_a_disc_game_zipped_in_its_folder_is_unpacked_there(isolated, fake_es):
    with box(zip_game()) as (api, lib, d, folder):
        no_zip(d)
        base = api.rom(900)
        fetch(d, base, "ps2")
        assert files_in(folder) == ["Lorem Quest (Japan).iso"] and lib.paths_for(base, "ps2") == [folder]
        assert not [n for n in os.listdir(os.path.dirname(folder)) if n.startswith(".rb")]
        found, stats = rommlib.audit(api, {"ps2": []}, deep=True)
        assert not found
        fetch(d, base, "ps2")                                            # again, over itself
        assert files_in(folder) == ["Lorem Quest (Japan).iso"]
        assert lib.uninstall(base, "ps2")[1] == len(ISO) and not os.path.exists(folder)


def test_a_zip_the_system_opens_or_that_holds_no_game_stays_as_it_is(isolated, fake_es):
    with box(zip_game()) as (api, lib, d, folder):                       # a cart system reads the zip
        no_zip(d)
        d.es["ps2"].add(".zip")
        fetch(d, api.rom(900), "ps2")
        assert files_in(folder) == ["Lorem Quest (Japan).zip"]
    with box(zip_game(inside="scans/page1.txt")) as (api, lib, d, folder):
        no_zip(d)
        lib.uninstall(api.rom(900), "ps2")
        fetch(d, api.rom(900), "ps2")
        assert files_in(folder) == ["Lorem Quest (Japan).zip"]


def test_the_owners_files_in_the_folder_are_never_unpacked_over_or_deleted(isolated, fake_es):
    with box(zip_game()) as (api, lib, d, folder):
        no_zip(d)
        os.makedirs(folder)
        with open(os.path.join(folder, "notes.txt"), "w") as f:
            f.write("mine")
        fetch(d, api.rom(900), "ps2")
        assert files_in(folder) == ["Lorem Quest (Japan).iso", "notes.txt"]
        lib.uninstall(api.rom(900), "ps2")
        assert files_in(folder) == ["notes.txt"]


def test_an_unpack_in_a_folder_cut_off_half_way_is_finished_or_cleared(isolated, fake_es, monkeypatch):
    real = os.replace

    def cut(a, b):                                       # the box dies once the first file is in
        real(a, b)
        if b.endswith(".iso"):
            monkeypatch.setattr(os, "replace", real)
            raise OSError("power cut")
    for after in ("retry", "remove"):
        with box(zip_game()) as (api, lib, d, folder):
            no_zip(d)
            monkeypatch.setattr(os, "replace", cut)
            j = d.enqueue(api.rom(900), "ps2")
            t = time.time()
            while j.active and time.time() - t < 30:
                time.sleep(.02)
            assert j.state == rommlib.Job.FAILED and files_in(folder) == ["Lorem Quest (Japan).iso", "Lorem Quest (Japan).zip"]
            if after == "retry":
                d.resume_job(j)
                while j.active and time.time() - t < 30:
                    time.sleep(.02)
                assert j.state == rommlib.Job.DONE and files_in(folder) == ["Lorem Quest (Japan).iso"]
                lib.uninstall(api.rom(900), "ps2")
            else:
                with open(os.path.join(folder, "notes.txt"), "w") as f:
                    f.write("mine")
                d.remove(j)
                assert files_in(folder) == ["notes.txt"]
            assert not [n for n in os.listdir(os.path.dirname(folder)) if n.startswith(".rb")]


def test_what_cant_be_unpacked_in_a_folder_stays_as_it_came(isolated, fake_es):
    with box(zip_game()) as (api, lib, d, folder):
        no_zip(d)
        os.makedirs(folder)
        base = api.rom(900)
        lib.mark(base, "ps2", [folder], files=[])
        d._never_over_theirs = lambda j, target, lands=(): None
        with open(os.path.join(folder, "Lorem Quest (Japan).iso"), "wb") as f:
            f.write(b"unpacked by hand")
        j = fetch(d, base, "ps2")                                        # never over the owner's, and no failure
        assert "couldn't be unpacked" in j.message
        assert files_in(folder) == ["Lorem Quest (Japan).iso", "Lorem Quest (Japan).zip"]
        with open(os.path.join(folder, "Lorem Quest (Japan).iso"), "rb") as f:
            assert f.read() == b"unpacked by hand"


def disc_zips(*inside):
    """A game RomM keeps as a folder of one zip per disc (each holding what inside names for it)."""
    own = "Lorem Quest (Japan) (Disc 1).zip"
    data = {"Lorem Quest (Japan) (Disc %d).zip" % (i + 1): zipped(n, ISO + bytes([i])) for i, n in enumerate(inside)}
    return folder_game(*list(data)[1:], own=own, data_of=data)


def test_a_disc_game_kept_as_one_zip_per_disc_is_unpacked_disc_by_disc(isolated, fake_es):
    """Each disc's zip is unpacked in the folder, so the discs are listed (and joined by the multi-disc
    handling); Check games finds what was in them, and deleting the game takes them."""
    with box(disc_zips("Lorem Quest (Japan) (Disc 1).iso", "Lorem Quest (Japan) (Disc 2).iso")) as (api, lib, d, folder):
        no_zip(d)
        base = api.rom(900)
        assert len(rommlib.folder_archives(base, "ps2")) == 2 and rommlib.lone_archive(base, "ps2") is None
        fetch(d, base, "ps2")
        assert files_in(folder) == ["Lorem Quest (Japan) (Disc 1).iso", "Lorem Quest (Japan) (Disc 2).iso"]
        found, stats = rommlib.audit(api, {"ps2": []}, deep=True)
        assert not found
        fetch(d, base, "ps2")                                            # again, over itself
        assert files_in(folder) == ["Lorem Quest (Japan) (Disc 1).iso", "Lorem Quest (Japan) (Disc 2).iso"]
        assert lib.uninstall(base, "ps2")[1] == 2 * len(ISO) + 2 and not os.path.exists(folder)


def test_disc_zips_the_system_opens_or_that_would_clash_stay_zipped(isolated, fake_es):
    """A system that plays zips keeps them; two zips holding a file of the same name are never unpacked
    one over the other (none is)."""
    names = ["Lorem Quest (Japan) (Disc 1).zip", "Lorem Quest (Japan) (Disc 2).zip"]
    with box(disc_zips("a.iso", "b.iso")) as (api, lib, d, folder):
        no_zip(d)
        d.es["ps2"].add(".zip")
        fetch(d, api.rom(900), "ps2")
        assert files_in(folder) == names
    with box(disc_zips("game.iso", "game.iso")) as (api, lib, d, folder):
        no_zip(d)
        assert "same name" in fetch(d, api.rom(900), "ps2").message
        assert files_in(folder) == names


def test_only_a_folder_that_is_one_archive_is_unpacked():
    """A game's own data archives, several discs, and folders that are the game (.pc, .daphne...) stay as RomM has them."""
    def lone(system, *inner, **more):
        rom = folder_game(own="Lorem Quest (Japan).zip", **more)
        rom["files"] += [dict(rom["files"][0], id=80 + i, file_name=n.split("/")[-1], full_path=TOP + "/" + n)
                         for i, n in enumerate(inner)]
        return rommlib.lone_archive(rom, system) is not None
    assert lone("ps2") and lone("psx", "readme.txt")
    assert not lone("psx", "Lorem (Disc 2).zip") and not lone("psx", "Lorem.cue") and not lone("psx", "data/pack.zip")
    assert not any(lone(s) for s in ("windows", "daphne", "scummvm", "dos", "wiiu", "ps3", "xbox360", "switch", "mame", "snes"))
    assert not lone("ps2", full_path="roms/ps2/Lorem.pc")


def test_hacks_in_the_folder_change_nothing_about_the_game_itself():
    """What the page says of it, and the space it asks for, are the game's own."""
    rom, alone = zip_game(), folder_game(own="Lorem Quest (Japan).zip", data_of={
        "Lorem Quest (Japan).zip": zipped("Lorem Quest (Japan).iso", ISO)})
    assert rommlib.disc_layout(rom, "ps2", rommlib.DEFAULT_CONFIG) == rommlib.disc_layout(alone, "ps2", rommlib.DEFAULT_CONFIG)


# ---- the line that names them, and the menu

def sib(i, stem, name="Lorem Quest"):
    return {"id": i, "name": name, "fs_name_no_ext": stem}


def family(*stems, **names):
    """RomM's records of versions that are games of their own: each has the others as siblings."""
    all_ = [sib(i + 1, s, names.get("n%d" % (i + 1), "Lorem Quest")) for i, s in enumerate(stems)]
    return [dict(r, sibling_roms=[o for o in all_ if o is not r]) for r in all_]


def test_versions_are_named_by_what_differs_from_the_game_on_the_page():
    def names(roms, i):
        return rommlib.version_names(roms[i], 9)
    three = family("Lorem Quest (USA)", "Lorem Quest (Japan)", "Lorem Quest (USA) [T+Fre1.0]")
    assert names(three, 0) == (["Japan", "T+Fre1.0"], 2)
    assert names(three, 1) == (["USA", "USA, T+Fre1.0"], 2)
    two = family("Lorem Quest (USA)", "Lorem Quest (USA) (patched-Lorem Quest HardMode)")
    assert names(two, 0) == (["HardMode"], 1) and names(two, 1) == (["Original"], 1)
    other = family("Lorem Quest (USA)", "Lorem Quest Legacy (USA)", n2="Lorem Quest Legacy")
    assert names(other, 0) == (["Lorem Quest Legacy"], 1)
    discs = family("Lorem Quest (USA) (Disc 1)", "Lorem Quest (USA) (Disc 2)",
                   "Lorem Quest (Europe) (Disc 2)", "Lorem Quest (Europe) (Disc 1)")
    assert names(discs, 0) == (["Europe"], 1)                       # its own discs aren't versions, a set is one
    assert [(r["id"], n) for r, n in rommlib.version_rows(discs[0], [discs[0], discs[2], discs[3]])] == [
        (1, "USA"), (4, "Europe")]
    copies = family("Lorem Quest (Japan)", "Lorem Quest (USA)", "Lorem Quest (U)")
    assert names(copies, 0) == (["USA"], 2)                         # named once, and told apart in the menu
    assert [n for _, n in rommlib.version_rows(copies[0], copies)] == ["Japan", "Lorem Quest (USA)", "Lorem Quest (U)"]
    many = family(*["Lorem Quest (USA) (Hack %d)" % i for i in range(40)])
    got, n = rommlib.version_names(many[0], 6)
    assert len(got) == 6 and n == 39
    assert rommlib.version_names(sib(1, "Alone (USA)"), 6) == ([], 0)


def test_versions_in_the_folder_are_named_and_the_games_size_is_its_own():
    rom = folder_game("translation/English v1.0.sfc", "hack/Hard Mode.sfc")
    inner = rommlib.inner_versions(rom)
    names, n = rommlib.version_names(rom, 9)
    assert n == len(inner) and names == ["English v1.0", "Hard Mode"]
    back, n = rommlib.version_names(inner[0], 9)                    # from one of them: the original, and the others
    assert back[0] == "Original" and n == len(inner) and back[1:] == [v["_version"] for v in inner if v is not inner[0]]
    assert {rommlib.version_kind(v) for v in inner} <= {"Rom hack", "Translation"} and rommlib.version_kind(rom) == ""
    own = sum(f["file_size_bytes"] for f in rommlib.romm_game_files(rom))
    assert rommlib.game_bytes(rom) == own < sum(f["file_size_bytes"] for f in rom["files"])
    assert rommlib.game_bytes({"fs_size_bytes": 7}) == 7            # a list's record: all it can say


def test_the_versions_line_names_what_fits(rb):
    pygame.init()
    f = rb.Fonts().small
    line = lambda room, names=("French v1.2", "Hard Mode", "Winter"), n=9: rb.also_line(f, list(names), n, room)      # noqa: E731
    assert line(2000) == "Also: French v1.2, Hard Mode, Winter and 6 more"
    assert line(rb.measure(f, "Also: French v1.2 and 8 more")) == "Also: French v1.2 and 8 more"
    assert line(40) == "9 other versions" and line(40, ["A long name of one"], 1) == "1 other version"
    assert rb.also_line(f, [], 0, 2000) == ""


def test_y_on_the_page_goes_to_a_version_and_back(rb, isolated, fake_es):
    pygame.init()
    with box(folder_game("translation/English v1.0.sfc", "hack/Hard Mode.sfc")) as (api, lib, d, folder):
        asked = []
        app = rb.App(None, headless=True)
        app.api, app.library = api, lib
        app.bg = lambda fn, done=None, err=None: asked.append((fn, done))
        base = api.rom(900)
        app.details[900] = base
        page = rb.GameScreen(app, base)
        app.stack = [page]
        tr = rommlib.inner_versions(base)[0]

        def land():
            fn, done = asked.pop()
            done(fn())
        assert ("Y", "Versions") in page.hints()
        asked.clear()
        page.action("y")
        assert app.modal is None
        land()
        rows = app.modal.entries
        assert rows[0][0] == "Original" and rows[0][1].endswith("on this page") and rows[0][2] is None
        assert app.modal.sel == 1                                   # the first one to go to
        next(r for r in rows if r[0] == tr["_version"])[2]()
        assert page.rom["id"] == tr["id"] and app.stack == [page]   # in its place: B is still the list
        app.modal = None
        app.details[tr["id"]] = api.rom(tr["id"])
        asked.clear()
        page.action("y")
        land()
        next(r for r in app.modal.entries if r[0] == "Original")[2]()
        assert page.rom["id"] == 900
        app.modal = None
        asked.clear()
        page.action("y")                                            # gone to another game before RomM answered
        page.rom = dict(base, id=901)
        land()
        assert app.modal is None
        lone = rb.GameScreen(app, sib(5, "Alone (USA)"))
        asked.clear()
        assert ("Y", "Versions") not in lone.hints()
        lone.action("y")
        assert not asked


def test_a_translation_is_still_offered_when_romm_lost_the_game_s_own_file():
    """The base file is gone from RomM's disk, the translation in its folder isn't: the game counts as
    gone, the translation doesn't. One whose own file is lost does."""
    rom = folder_game("translation/English v1.0.sfc", "hack/Hard Mode.sfc")
    rom["files"][0]["missing_from_fs"] = True
    got = rommlib.present(rom)
    assert rommlib.gone(got)
    inner = rommlib.inner_versions(got)
    assert len(inner) == 2 and not any(rommlib.gone(v) for v in inner) and "_lost_file" not in inner[0]
    rom = folder_game("translation/English v1.0.sfc", "hack/Hard Mode.sfc")
    rom["files"][1]["missing_from_fs"] = True
    got = rommlib.present(rom)
    assert not rommlib.gone(got)
    assert sorted(rommlib.gone(v) for v in rommlib.inner_versions(got)) == [False, True]
    whole = dict(folder_game("translation/English v1.0.sfc"), missing_from_fs=True)      # RomM lost the whole game
    whole["files"][0]["missing_from_fs"] = True                                       # (and says so of its file too)
    assert all(rommlib.gone(v) for v in rommlib.inner_versions(rommlib.present(whole)))
