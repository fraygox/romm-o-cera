"""Games from elsewhere (romm/elsewhere.py, rbui/screens/elsewhere.py, rbui/replace.py): the ones EmulationStation
lists that the app didn't download, which of RomM's they are, and Replace with RomM's copy: the same bytes count as
downloaded with nothing fetched, anything else is an ordinary download that replaces exactly the files named."""
import hashlib
import os
import stat
import zipfile
import zlib

import pytest

import rommlib

R = lambda *p: os.path.join(rommlib.ROMS_ROOT, *p)      # noqa: E731


def _w(p, data=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _zip(p, **members):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        for n, data in members.items():
            z.writestr(n.replace("__", "."), data)
    return p


def _rec(name, data):
    return {"name": name, "size": len(data), "crc_hash": "%08x" % zlib.crc32(data), "sha1_hash": hashlib.sha1(data).hexdigest()}


def _romm(name, *members, zipped=True, **more):
    """RomM's whole record of a game: a zip of members [(name, bytes)], or those files themselves."""
    recs = [_rec(n, d) for n, d in members]
    files = [{"id": 1, "file_name": name + ".zip", "file_size_bytes": 999, "archive_members": recs,
              "sha1_hash": recs[0]["sha1_hash"]}] if zipped else \
        [dict({k: v for k, v in r.items() if k not in ("name", "size")}, id=i, file_name=r["name"], file_size_bytes=r["size"])
         for i, r in enumerate(recs, 1)]
    ext = "zip" if zipped else members[0][0].rsplit(".", 1)[-1]
    return dict({"id": 41, "name": name, "fs_name": "%s.%s" % (name, ext), "fs_name_no_ext": name, "fs_extension": ext,
                 "platform_id": 3, "fs_size_bytes": files[0]["file_size_bytes"], "files": files}, **more)


ROM = b"the game's own bytes" * 50


def _same(files, detail, system=None, **kw):
    """(said, why) of same_copy(); the system: the folder the files are in."""
    got = rommlib.same_copy(files, detail, system or os.path.relpath(files[0], rommlib.ROMS_ROOT).split(os.sep)[0], **kw)
    return got.said, got.why


@pytest.mark.parametrize("here", ["loose", "zip", "renamed"])
def test_the_same_rom_is_the_same_game_however_its_packed(isolated, here):
    p = _w(R("gb", "Lamp Run (USA).gb"), ROM) if here == "loose" else \
        _zip(R("gb", "Lamp Run (U) [!].zip" if here == "renamed" else "Lamp Run (USA).zip"), Lamp__gb=ROM, readme__txt=b"hi")
    assert _same([p], _romm("Lamp Run (USA)", ("Lamp Run (USA).gb", ROM))) == ("same", "")


def test_another_rom_or_a_damaged_one_differs(isolated):
    d = _romm("Lamp Run (USA)", ("Lamp Run (USA).gb", ROM))
    other = _w(R("gb", "Lamp Run (USA).gb"), ROM[:-1] + b"!")
    assert _same([other], d) == ("other", "Checksum doesn't match RomM's copy")
    assert _same([_w(other, ROM + b"!")], d)[0] == rommlib.OTHER
    z = _zip(R("gb", "Lamp Run (USA).zip"), a__gb=ROM)
    raw = open(z, "rb").read()
    _w(z, raw.replace(ROM[:20], b"damaged damaged dama", 1))
    assert _same([z], d) == ("other", "this one is damaged")


def test_what_romm_doesnt_vouch_for_is_never_called_the_same(isolated):
    p = _w(R("gb", "Lamp Run (USA).gb"), ROM)
    d = _romm("Lamp Run (USA)", ("Lamp Run (USA).gb", ROM))
    for k in ("sha1_hash", "crc_hash"):
        del d["files"][0]["archive_members"][0][k]
    assert _same([p], d)[0] == rommlib.UNTOLD
    assert _same([p], dict(d, files=[]))[0] == rommlib.UNTOLD
    assert _same([_w(R("gb", "Lamp Run (USA).7z"))], _romm("Lamp Run (USA)", ("a.gb", ROM)))[0] == rommlib.UNTOLD


def test_a_discs_every_track_has_to_be_romms_and_its_sheet_may_say_it_another_way(isolated):
    t1, t2 = b"1" * 2352 * 4, b"2" * 2352 * 3
    d = _romm("Orbit (USA)", ("Orbit (USA).cue", b"sheet"), ("Orbit (USA) (Track 1).bin", t1), ("Orbit (USA) (Track 2).bin", t2))
    files = [_w(R("psx", "orbit.cue"), b"another sheet"), _w(R("psx", "orbit1.bin"), t1), _w(R("psx", "orbit2.bin"), t2)]
    assert _same(files, d)[0] == rommlib.SAME
    assert _same(files[:2], d)[0] == rommlib.OTHER
    _w(files[2], b"3" * len(t2))
    assert _same(files, d)[0] == rommlib.OTHER


def _chdman(tmp_path, tag, tracks=b"", sha1=""):
    """A stand-in for chdman: info says tag (and a Data SHA1), extract* writes tracks."""
    out = tmp_path / "tracks"
    out.write_bytes(tracks)
    ran = tmp_path / "ran"
    p = tmp_path / "chdman"
    p.write_text("""#!/bin/sh
echo "$1" >> %s
if [ "$1" = info ]; then echo "Tag='%s'  FRAMES:7"; echo "Data SHA1:    %s"; exit 0; fi
if [ "$1" = verify ]; then grep -q rotten "$3" && exit 1; exit 0; fi
while [ $# -gt 0 ]; do
  [ "$1" = -ob ] && O="$2"; [ "$1" = -o ] && [ -z "$O" ] && O="$2"; shift
done
cat %s > "$O"
""" % (ran, tag, sha1, out))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p), lambda: ran.read_text().split() if ran.exists() else []


def test_a_cd_compressed_here_is_unpacked_and_its_tracks_compared(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(rommlib, "chd_header_problem", lambda p: None)
    t1, t2 = b"1" * 2352 * 4, b"2" * 2352 * 3
    # listed out of order: Track 10 comes after Track 2, not between 1 and 2
    d = _romm("Orbit (USA)", ("Orbit (USA) (Track 10).bin", t2), ("Orbit (USA) (Track 2).bin", t1), ("Orbit (USA).cue", b"s"))
    chd = _w(R("psx", "Orbit (USA).chd"))
    tool, ran = _chdman(tmp_path, "CHT2", t1 + t2)
    assert _same([chd], d, chdman=tool) == ("same", "") and ran() == ["info", "extractcd"]
    assert os.listdir(rommlib.tmp_dir()) == []                          # nothing left behind
    tool, _ran = _chdman(tmp_path, "CHT2", t1 + b"9" * len(t2))
    assert _same([chd], d, chdman=tool)[0] == rommlib.OTHER
    tool, _ran = _chdman(tmp_path, "CHT2", t1)
    assert _same([chd], d, chdman=tool)[0] == rommlib.OTHER
    monkeypatch.setattr(rommlib, "free_bytes", lambda p=None, default=0: 1 << 20)
    assert _same([chd], d, chdman=tool)[0] == rommlib.UNTOLD    # no room to unpack it


def test_a_dreamcast_disc_is_unpacked_as_its_own_kind(isolated, tmp_path, monkeypatch):
    """chdman writes a GD-ROM as a .gdi and a file for each track; RomM may keep it as .cue/.bin or as .gdi."""
    monkeypatch.setattr(rommlib, "chd_header_problem", lambda p: None)
    ts = [b"1" * 2352 * 3, b"2" * 2352 * 2, b"3" * 2352 * 5]
    for i, t in enumerate(ts, 1):
        (tmp_path / ("t%d" % i)).write_bytes(t)
    tool = tmp_path / "chdman"
    tool.write_text("""#!/bin/sh
if [ "$1" = info ]; then echo "Tag='CHGD' TRACK:1 FRAMES:3"; exit 0; fi
for a; do case "$a" in *.gdi) D=$(dirname "$a");; -ob) exit 1;; esac; done
cp %(t)s/t1 "$D/x01.bin"; cp %(t)s/t2 "$D/x02.raw"; cp %(t)s/t3 "$D/x03.bin"
printf '3\n1 0 4 2352 x01.bin 0\n2 3 0 2352 x02.raw 0\n3 45000 4 2352 x03.bin 0\n' > "$D/x.gdi"
""" % {"t": tmp_path})
    tool.chmod(0o755)
    chd = _w(R("dreamcast", "Kite (USA).chd"))
    cue = _romm("Kite (USA)", ("Kite (USA).cue", b"s"), *[("Kite (USA) (Track %d).bin" % i, t) for i, t in enumerate(ts, 1)])
    gdi = _romm("Kite (USA)", ("Kite (USA).gdi", b"s"), ("track01.bin", ts[0]), ("track02.raw", ts[1]), ("track03.bin", ts[2]))
    assert _same([chd], cue, chdman=str(tool)) == ("same", "")
    assert _same([chd], gdi, chdman=str(tool)) == ("same", "")
    gdi["files"][0]["archive_members"][3]["sha1_hash"] = "0" * 40
    assert _same([chd], gdi, chdman=str(tool))[0] == rommlib.OTHER


def test_what_else_lies_in_a_discs_folder_in_romm_doesnt_count(isolated):
    d = _romm("Tide (USA)", ("Tide (USA).cue", b"s"), ("Tide (USA).bin", ROM), ("Tide (USA).lic", b"l"), ("pcsx.cfg", b"c"), zipped=False)
    p = _w(R("psx", "Tide (USA).bin"), ROM)
    assert _same([p], d)[0] == rommlib.SAME


def test_a_zip_romm_lists_nothing_of_is_read_from_the_server(isolated, monkeypatch):
    d = _romm("Moth (USA)", ("Moth (USA).iso", ROM))
    f = d["files"][0]
    del f["archive_members"]
    f["sha1_hash"] = "1" * 40
    p = _w(R("gamecube", "Moth (USA).iso"), ROM)
    assert _same([p], d)[0] == rommlib.UNTOLD
    crc = "%08x" % zlib.crc32(ROM)
    monkeypatch.setattr(rommlib, "zip_listing", lambda api, rom, system, any_system=False: {f["file_name"]: [
        {"name": "Moth (USA).iso", "size": len(ROM), "crc_hash": crc}]})
    full = rommlib.with_listing(None, d, "gamecube")
    assert _same([p], full)[0] == rommlib.SAME and "archive_members" not in f       # (RomM's record itself stays)

    def away(*a, **k):
        raise rommlib.RommError("away")
    monkeypatch.setattr(rommlib, "zip_listing", away)
    assert rommlib.with_listing(None, d, "gamecube") is d


def test_a_dvd_compressed_here_is_told_by_the_checksum_it_holds(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(rommlib, "chd_header_problem", lambda p: None)
    d = _romm("Tide (USA)", ("Tide (USA).iso", ROM))
    chd = _w(R("ps2", "Tide (USA).chd"))
    tool, ran = _chdman(tmp_path, "DVD ", sha1=hashlib.sha1(ROM).hexdigest())
    assert _same([chd], d, chdman=tool)[0] == rommlib.SAME and ran() == ["info", "verify"]     # nothing unpacked
    _w(chd, b"rotten")                                                    # its header still says RomM's checksum
    assert _same([chd], d, chdman=tool) == ("other", "this one is damaged")
    _w(chd)
    tool, ran = _chdman(tmp_path, "DVD ", sha1="0" * 40)
    assert _same([chd], d, chdman=tool)[0] == rommlib.OTHER


def test_a_set_misses_a_disc_and_so_isnt_romms(isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(rommlib, "chd_header_problem", lambda p: None)
    d = _romm("Tide (USA)", ("Tide (USA) (Disc 1).iso", ROM), ("Tide (USA) (Disc 2).iso", ROM + b"2"))
    one = _w(R("ps2", "Tide (USA) (Disc 1).chd"))
    tool, _ran = _chdman(tmp_path, "DVD ", sha1=hashlib.sha1(ROM).hexdigest())
    assert _same([one], d, chdman=tool) == ("other", "RomM's copy has files this one hasn't, or of another size")


def test_a_converters_own_check_vouches_only_when_it_compares(isolated, monkeypatch):
    d = _romm("Moth (USA)", ("Moth (USA).iso", ROM))
    p = _w(R("gamecube", "Moth (USA).rvz"))
    conv = rommlib.output_converter(p)
    said = []
    monkeypatch.setattr(type(conv), "audit", property(lambda self: lambda path, orig, deep, cancel=None: said.append((orig["name"], deep))))
    assert _same([p], d)[0] == rommlib.SAME and said == [("Moth (USA).iso", True)]
    assert _same([p], _romm("Moth (USA)", ("Moth (USA).gcz", ROM)))[0] == rommlib.UNTOLD    # no checksum of the disc's own


def test_every_file_of_an_arcade_set_or_a_folder_game_has_to_be_romms(isolated):
    """Review: only the "disc" files (.bin, .ogg…) were compared, so another game's gfx, a cut-short data file or a
    missing picture still made it the same."""
    d = _romm("puckrun", ("prg.bin", b"P" * 100), ("gfx1.rom", b"G" * 200), ("snd.ic5", b"S" * 50))
    good = {"prg__bin": b"P" * 100, "gfx1__rom": b"G" * 200, "snd__ic5": b"S" * 50}
    for change, said in (({}, "same"), ({"gfx1__rom": b"X" * 200}, "other"), ({"snd__ic5": None}, "other"), ({"extra__ic9": b"e"}, "other")):
        got = {k: v for k, v in dict(good, **change).items() if v is not None}
        assert _same([_zip(R("mame", "puckrun.zip"), **got)], d)[0] == said, change
    d = _romm("Mast", ("Mast.ps3/PS3_GAME/USRDIR/EBOOT.BIN", b"E" * 100), ("Mast.ps3/PS3_GAME/USRDIR/data.psarc", b"D" * 500),
              ("Mast.ps3/PS3_GAME/ICON0.PNG", b"P" * 50))
    f = R("ps3", "Mast.ps3")
    _w(os.path.join(f, "PS3_GAME/USRDIR/EBOOT.BIN"), b"E" * 100)
    data = _w(os.path.join(f, "PS3_GAME/USRDIR/data.psarc"), b"D" * 500)
    assert _same([f], d)[0] == "other"                                   # its picture is missing
    icon = _w(os.path.join(f, "PS3_GAME/ICON0.PNG"), b"P" * 50)
    assert _same([f], d)[0] == "same"
    os.rename(icon, os.path.join(f, "ICON0.PNG"))
    assert _same([f], d)[0] == "other"                                   # here, but in another place
    os.rename(os.path.join(f, "ICON0.PNG"), icon)
    _w(data, b"D" * 20)
    assert _same([f], d)[0] == "other"


def test_more_than_romms_copy_isnt_romms_copy(isolated):
    d = _romm("Lamp", ("Lamp.gb", ROM))
    assert _same([_zip(R("gb", "Lamp.zip"), Hack__gb=b"H" * 100, Lamp__gb=ROM)], d) == ("other", "this one holds more than RomM's copy")
    d = _romm("Isle", ("Isle (Disc 1).bin", ROM), ("Isle (Disc 1).cue", b"s"))
    files = [_w(R("psx", "Isle.m3u")), _w(R("psx", "1.bin"), ROM), _w(R("psx", "2.bin"), b"another disc")]
    assert _same(files, d)[0] == "other" and _same(files[:2], d)[0] == "same"


def test_an_archive_nobody_lists_is_never_taken_for_its_one_checksum(isolated):
    d = _romm("Orbit", ("t1.bin", ROM))
    d["files"][0].update(file_name="Orbit.7z")
    del d["files"][0]["archive_members"]
    assert _same([_w(R("psx", "Orbit.bin"), ROM)], d) == ("untold", "RomM doesn't say what's in its archive")


def test_stopping_a_comparison_leaves_nothing_behind(isolated):
    import threading
    stop = threading.Event()
    stop.set()
    with pytest.raises(rommlib.CheckStopped):
        _same([_w(R("gb", "a.gb"), ROM)], _romm("a", ("a.gb", ROM)), cancel=stop)


# ---------------------------------------------------------------- which games

def test_elsewhere_is_what_es_lists_less_the_apps_own(isolated, fake_es):
    ours, theirs = _w(R("gb", "Ours.gb"), b"1" * 10), _w(R("gb", "Theirs.gb"), b"2" * 20)
    cue = _w(R("psx", "Orbit.cue"), b'FILE "Orbit.bin" BINARY\n')
    b = _w(R("psx", "Orbit.bin"), b"3" * 500)
    folder = _w(R("psx", "Set", "Inside.cue"), b"")
    lib = rommlib.Library()
    lib.mark({"id": 1, "name": "Ours", "fs_name": "Ours.gb"}, "gb", [ours])
    lib.mark({"id": 2, "name": "Set", "fs_name": "Set.zip"}, "psx", [R("psx", "Set")], files=[folder])
    fake_es({"gb": {".gb"}, "psx": {".cue"}})
    got = rommlib.elsewhere_games(lib)
    assert [(g["name"], g["system"], g["size"]) for g in got] == [("Orbit", "psx", 500 + os.path.getsize(cue)), ("Theirs", "gb", 20)]
    assert got[0]["files"] == [cue, b] and got[1]["path"] == theirs and got[1]["when"][:2] == "20"


def test_a_playlist_is_one_game_with_the_discs_only_it_lists(isolated, fake_es):
    d1, d2, d3 = (_w(R("psx", "Isle (Disc %d).chd" % i), b"d" * i * 10) for i in (1, 2, 3))
    m3u = _w(R("psx", "Isle.m3u"), b"Isle (Disc 1).chd\nIsle (Disc 2).chd\nIsle (Disc 3).chd\n")
    mix = _w(R("psx", "My Mix.m3u"), b"Isle (Disc 3).chd\n")
    fake_es({"psx": {".m3u", ".chd"}})
    got = {g["name"]: g for g in rommlib.elsewhere_games(rommlib.Library())}
    assert got["Isle"]["files"] == [m3u, d1, d2] and got["My Mix"]["files"] == [mix]
    assert set(got) == {"Isle", "My Mix"}                                 # (a disc two playlists share is neither's to take)
    assert rommlib.their_files([m3u], "psx") == [m3u]                     # (Free up space: the playlist alone, as ever)


class _Api:
    base = "http://romm"

    def __init__(self, listed=(), by_hash=None):
        self.listed, self.hashes, self.asked = list(listed), by_hash or {}, []

    def roms(self, platform_ids=None, search=None, limit=60, **kw):
        self.asked.append(search)
        return {"items": [r for r in self.listed if r["platform_id"] in platform_ids]}

    def by_hash(self, sha1_hash=None):
        self.asked.append("hash")
        return self.hashes.get(sha1_hash)


def _game(p, system="gb"):
    return {"id": p, "path": p, "name": "x", "system": system, "files": [p], "size": os.path.getsize(p), "when": ""}


def test_romms_game_is_found_by_name_then_by_what_is_in_it_then_by_title(isolated):
    rom = {"id": 9, "name": "Lamp Run", "fs_name": "Lamp Run (USA).zip", "fs_name_no_ext": "Lamp Run (USA)", "platform_id": 3}
    p = _w(R("gb", "Lamp Run (USA).gb"), ROM)
    api = _Api([rom])
    assert rommlib.find_copy(api, "gb", [3], _game(p)) == (rom, "name") and api.asked == ["lamp run"]
    q = _w(R("gb", "19. Lamp.gb"), ROM)
    sha = hashlib.sha1(ROM).hexdigest()
    assert rommlib.find_copy(_Api([], {sha: rom}), "gb", [3], _game(q)) == (rom, "same")
    assert rommlib.find_copy(_Api([], {sha: dict(rom, platform_id=4)}), "gb", [3], _game(q)) == (None, None)   # another system's
    big = _Api([], {sha: rom})
    assert rommlib.find_copy(big, "gb", [3], _game(q), most=10) == (None, None) and "hash" not in big.asked
    r = _w(R("gb", "Lamp Run (USA) (Rev 1).gb"), b"other")
    assert rommlib.find_copy(_Api([rom]), "gb", [3], _game(r)) == (rom, "title")
    assert rommlib.find_copy(_Api([rom]), "gb", [], _game(p)) == (None, None)


# ---------------------------------------------------------------- taking one in

def _dl():
    d = rommlib.Downloader.__new__(rommlib.Downloader)
    d.cfg, d.es, d.library = dict(rommlib.DEFAULT_CONFIG), {}, rommlib.Library()
    return d


def test_a_game_taken_in_is_one_the_app_downloaded(isolated, fake_es):
    p = _w(R("gb", "19. Lamp.gb"), ROM)
    art = _w(R("gb", "images", "19. Lamp-image.png"))
    d, rom = _dl(), _romm("Lamp Run (USA)", ("Lamp Run (USA).gb", ROM))
    d.take_in(rom, "gb", [p], rommlib.pin_files([p]))
    lib = rommlib.Library()
    assert lib.downloaded(rom) and lib.paths_for(rom, "gb") == [p] and lib.owned() == {p}
    fake_es({"gb": {".gb"}})
    assert rommlib.elsewhere_games(lib) == []
    assert not os.path.exists(os.path.join(rommlib.DATA_DIR, "gamelist-pending.jsonl"))      # EmulationStation isn't told
    assert lib.made_media(rom, "gb") == []                                # the art stays the owner's
    lib.uninstall(rom, "gb")
    assert not os.path.exists(p) and os.path.exists(art)


def test_the_owners_files_in_a_game_folder_stay_the_owners(isolated):
    """Review: every file in the folder went on the record, so a later Delete took the owner's saves and notes."""
    f = R("dos", "Kite.pc")
    exe = _w(os.path.join(f, "KITE.EXE"), ROM)
    theirs = [_w(os.path.join(f, n)) for n in ("SAVE1.DAT", "notes.txt", "game.sav")]
    d, rom = _dl(), _romm("Kite", ("Kite/KITE.EXE", ROM))
    got = rommlib.same_copy([f], rom, "dos")
    assert got.said == "same" and list(got.files) == [exe]
    d.take_in(rom, "dos", [f], got.files)
    lib = rommlib.Library()
    assert lib.owned() == {exe} and lib.paths_for(rom, "dos") == [f]
    lib.uninstall(rom, "dos")
    assert not os.path.exists(exe) and all(os.path.exists(p) for p in theirs)


def test_a_file_in_a_folder_changed_while_it_was_compared_is_never_taken_in(isolated):
    f = R("dos", "Kite.pc")
    exe = _w(os.path.join(f, "KITE.EXE"), ROM)
    d, rom = _dl(), _romm("Kite", ("Kite/KITE.EXE", ROM))
    got = rommlib.same_copy([f], rom, "dos")
    _w(exe, b"patched meanwhile")
    with pytest.raises(rommlib.RommError):
        d.take_in(rom, "dos", [f], got.files)


def test_a_file_changed_while_it_was_compared_is_never_taken_in(isolated):
    p = _w(R("gb", "Lamp.gb"), ROM)
    pins = rommlib.pin_files([p])
    os.remove(p)
    _w(p, b"another file")
    d = _dl()
    with pytest.raises(rommlib.RommError):
        d.take_in({"id": 4, "name": "Lamp"}, "gb", [p], pins)
    assert rommlib.Library().snapshot() == {}


def test_a_game_romm_hasnt_got_can_still_be_deleted(isolated):
    cue = _w(R("psx", "Orbit", "Orbit.cue"), b'FILE "o.bin" BINARY\n')
    b, notes = _w(R("psx", "Orbit", "o.bin")), _w(R("psx", "Orbit", "notes.txt"))
    g = dict(_game(cue, "psx"), files=[cue, b])
    lib = rommlib.Library()
    gone, freed = lib.delete_theirs(rommlib.local_rom(g), "psx", g["files"], rommlib.pin_files(g["files"]))
    assert sorted(gone) == sorted([cue, b]) and os.path.exists(notes)
    with open(os.path.join(rommlib.DATA_DIR, "gamelist-pending.jsonl")) as f:
        assert cue in f.read()                                           # EmulationStation drops it, in a folder too


# ---------------------------------------------------------------- the screen, and Replace with RomM's copy

from test_downloader_round2 import app  # noqa: E402,F401  (the headless app fixture)

NAME = "Lamp Run (USA)"


@pytest.fixture
def lamp(app, fake_es, monkeypatch):  # noqa: F811
    """The app with one game from elsewhere, RomM's record of it (d), and background work done at once."""
    app.p = _w(R("gb", NAME + ".gb"), ROM)
    fake_es({"gb": {".gb"}})
    app.platforms = [{"id": 3, "_system": "gb", "name": "Game Boy"}]
    app.platform_by_id = {3: app.platforms[0]}
    app.d = _romm(NAME, (NAME + ".gb", ROM))
    monkeypatch.setattr(app.api, "roms", lambda **k: {"items": [app.d]})
    monkeypatch.setattr(app.api, "rom", lambda i: app.d)
    monkeypatch.setattr(app.api, "by_hash", lambda **k: None)

    def bg(fn, done=None, err=None):
        try:
            v = fn()
        except Exception as e:
            return err(e) if err else app.toast(str(e), None)
        return done and done(v)
    monkeypatch.setattr(app, "bg", bg)
    return app


def _open(app, rb):  # noqa: F811
    scr = rb.ElsewhereScreen(app)
    app.push(scr)
    return scr


def _choose(app, label):  # noqa: F811
    e = next(x for x in app.modal.entries if x and x[0] == label)
    app.modal = None
    e[2]()


def _yes(app):  # noqa: F811
    m, app.modal = app.modal, None
    m.on_ok()


def test_a_same_copy_moves_to_games_from_romm_and_nothing_is_downloaded(lamp, rb):
    scr = _open(lamp, rb)
    assert [i["name"] for i in scr.items] == [NAME]
    scr.action("ok")
    assert [e and e[0] for e in lamp.modal.entries] == ["Play now", "Open the game page", "More like this", None,
                                                        "Replace with RomM's copy", None, "Delete from this box"]
    _choose(lamp, "Replace with RomM's copy")
    assert scr.items == [] and lamp.library.downloaded(lamp.d) and not lamp.downloader.jobs and lamp.modal is None
    assert "nothing to download" in lamp.toasts[-1][0] and lamp.work is None
    from rbui.screens.box_data import installed_games
    assert [g["id"] for g in installed_games(lamp.library)] == [41]
    assert open(lamp.p, "rb").read() == ROM


def test_a_copy_that_differs_is_an_ordinary_download_naming_what_goes(lamp, rb):
    _w(lamp.p, ROM[:-1] + b"!")
    scr = _open(lamp, rb)
    scr.action("ok")
    _choose(lamp, "Replace with RomM's copy")
    m = lamp.modal
    assert isinstance(m, rb.DownloadConfirm) and m.danger
    assert m.body.startswith("Compared with RomM's copy, this one differs (Checksum doesn't match RomM's copy).")
    assert "these go: %s.gb" % NAME in m.body and "another release" not in m.body
    assert not lamp.downloader.jobs and not lamp.library.snapshot()             # nothing before it's confirmed
    lamp.downloader.hold = True
    m._start()
    j = lamp.downloader.jobs[0]
    assert j.replace == [lamp.p] and lamp.downloader._ours(j, lamp.p)
    os.remove(lamp.p)
    _w(lamp.p, b"put there while it was queued")
    assert not lamp.downloader._ours(j, lamp.p)                                  # never what wasn't confirmed


def test_a_game_known_by_its_title_says_romms_is_another_release(lamp, rb):
    os.rename(lamp.p, R("gb", "Lamp Run (USA) (Rev 1).gb"))
    _w(R("gb", "Lamp Run (USA) (Rev 1).gb"), b"revised")
    from fake_es import FakeES
    es = FakeES(rommlib.ROMS_ROOT, {"gb": {".gb"}})
    rommlib.ES_API = es.url
    try:
        scr = _open(lamp, rb)
        scr.action("ok")
        assert lamp.modal.title == "Lamp Run (USA)"
        _choose(lamp, "Replace with RomM's copy")
        assert "matched by title only, so RomM's copy is another release: Lamp Run (USA).zip" in lamp.modal.body
        assert "these go: Lamp Run (USA) (Rev 1).gb" in lamp.modal.body
    finally:
        es.close()


def test_a_second_copy_of_a_download_is_said_and_never_takes_its_place(lamp, rb):
    ours = _w(R("gb", "Ours.gb"), ROM)
    lamp.library.mark(lamp.d, "gb", [ours])
    scr = _open(lamp, rb)
    scr.action("ok")
    _choose(lamp, "Replace with RomM's copy")
    assert "Deleting this one frees" in lamp.toasts[-1][0] and lamp.modal is None
    assert lamp.library.snapshot()["41"]["paths"] == [ours]


def test_a_game_romm_doesnt_have_plays_and_deletes_only_its_own_files(lamp, rb, monkeypatch):
    monkeypatch.setattr(lamp.api, "roms", lambda **k: {"items": []})
    scr = _open(lamp, rb)
    scr.action("ok")
    rows = {e[0]: e for e in lamp.modal.entries if e}
    assert set(rows) == {"Play now", "Replace with RomM's copy", "Delete from this box"}
    assert rows["Play now"][2] and rows["Replace with RomM's copy"][1:3] == ("RomM doesn't have this game", None)
    _choose(lamp, "Delete from this box")
    assert NAME + ".gb" in lamp.modal.body
    _yes(lamp)
    assert not os.path.exists(lamp.p) and scr.items == []


def test_romm_away_the_game_can_still_be_played_and_deleted(lamp, rb, monkeypatch):
    def away(**k):
        raise rommlib.RommError("RomM can't be reached")
    monkeypatch.setattr(lamp.api, "roms", away)
    scr = _open(lamp, rb)
    assert scr.record(scr.items[0]) is None and "can't be reached now" in scr.no_record(None)
    scr.action("ok")
    assert [e[0] for e in lamp.modal.entries if e and e[2]] == ["Play now", "Delete from this box"]


def test_several_at_once_the_same_ones_move_and_the_rest_are_asked_about(lamp, rb, monkeypatch, fake_es):
    other, none = _w(R("gb", "Moth (USA).gb"), b"changed"), _w(R("gb", "Homebrew.gb"), b"h")
    moth = _romm("Moth (USA)", ("Moth (USA).gb", b"romm's!"), id=42)
    fake_es({"gb": {".gb"}})
    monkeypatch.setattr(lamp.api, "roms", lambda **k: {"items": [lamp.d, moth]})
    monkeypatch.setattr(lamp.api, "rom", lambda i: {41: lamp.d, 42: moth}[i])
    scr = _open(lamp, rb)
    scr.pick_all()
    scr.action("x")
    assert lamp.modal.entries[0][0] == "Replace 3 with RomM's copies"
    _choose(lamp, "Replace 3 with RomM's copies")
    m = lamp.modal
    assert m.title == "Replace 1 game with RomM's copy?"
    assert m.body.startswith("1 was RomM's copy already") and "1 stays as it is" in m.body and "Moth (USA)" in m.body
    assert not scr.picks and {i["name"] for i in scr.items} == {"Moth (USA)", "Homebrew"}
    lamp.downloader.hold = True
    _yes(lamp)
    assert [(j.rom["id"], j.replace) for j in lamp.downloader.jobs] == [(42, [other])] and os.path.exists(none)


def test_deleting_several_names_their_files_and_takes_only_them(lamp, rb, fake_es):
    cue = _w(R("psx", "Orbit", "Orbit.cue"), b'FILE "o.bin" BINARY\n')
    b, notes = _w(R("psx", "Orbit", "o.bin"), b"d" * 9), _w(R("psx", "Orbit", "notes.txt"))
    fake_es({"gb": {".gb"}, "psx": {".cue"}})
    scr = _open(lamp, rb)
    scr.pick_all()
    scr.ask_delete_many(scr.picked())
    assert "Orbit/o.bin" in lamp.modal.body and NAME + ".gb" in lamp.modal.body
    os.remove(lamp.p)
    _w(lamp.p, b"put there while it asked")
    _yes(lamp)
    assert not os.path.exists(cue) and not os.path.exists(b) and os.path.exists(notes) and os.path.exists(lamp.p)


def test_nothing_is_read_or_asked_on_the_ui_thread(app, rb, monkeypatch, fake_es):  # noqa: F811
    """What a press starts goes to app.bg whole: not one look at the disk or question to RomM before it."""
    p = _w(R("gb", NAME + ".gb"), ROM)
    fake_es({"gb": {".gb"}})
    app.platforms = [{"id": 3, "_system": "gb", "name": "Game Boy"}]
    held = []
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: held.append((fn, done, err)))
    for name in ("elsewhere_games", "find_copy", "same_copy", "pin_files", "path_size"):
        monkeypatch.setattr(rommlib, name, lambda *a, name=name, **k: pytest.fail("%s on the UI thread" % name))
    g = {"id": p, "path": p, "name": NAME, "system": "gb", "files": [p], "size": 9, "when": "2026-01-01 00:00:00"}
    scr = rb.ElsewhereScreen(app, [g])
    app.push(scr)
    import pygame
    scr.draw(pygame.Surface((rb.W, rb.H)))
    scr.action("ok")
    scr.planning = None
    scr.ask_delete_many([g])
    from rbui.replace import replace_with_romm
    replace_with_romm(app, [g])
    assert len(held) >= 5 and app.modal is None


def test_the_focus_stays_on_its_game_when_the_list_is_read_again(lamp, rb):
    scr = _open(lamp, rb)
    rows = [dict(scr.items[0], id=str(i), path=str(i), name=n, size=s) for i, (n, s) in enumerate([("A", 9), ("B", 8), ("C", 7)])]
    scr._loaded(list(rows))
    scr.sel = 1
    scr._loaded(rows[1:])
    assert scr.items[scr.sel]["name"] == "B"


def test_the_tab_says_when_emulationstation_didnt_answer(lamp, rb, monkeypatch):
    import pygame

    def away(*a, **k):
        raise rommlib.RommError("EmulationStation didn't answer (URLError)")
    monkeypatch.setattr(rommlib, "es_game_list", away)
    hub = rb.OnThisBoxScreen(lamp)
    lamp.push(hub)
    hub.tap_tab("elsewhere")
    said = []
    monkeypatch.setattr(hub, "draw_list", lambda c, top, rows, row, empty=None: said.append(empty))
    hub.draw(pygame.Surface((rb.W, rb.H)))
    assert said[0][1].startswith("EmulationStation didn't answer (URLError). Go back")


def test_stop_comparing_stops_it(lamp, rb):
    from rbui import replace
    lamp.work = {"verb": "Comparing", "what": "game", "n": 1, "total": 2}
    scr = _open(lamp, rb)
    scr.action("x")
    _choose(lamp, "Stop comparing")
    assert lamp.work["stop"] and replace._Stop(lamp).is_set()
    lamp.work = None


def test_another_server_meanwhile_drops_the_comparison(lamp, rb, monkeypatch):
    """Review: the confirm opened with the old server's record, and its download would have fetched the new server's
    game of that number over the owner's file."""
    from rbui.replace import replace_with_romm
    scr = _open(lamp, rb)
    g = dict(scr.items[0], rom=lamp.d, how="name")
    for same in (True, False):
        if not same:
            _w(lamp.p, ROM[:-1] + b"!")
        real = rommlib.same_copy

        def switch(*a, **k):
            got = real(*a, **k)
            lamp.conn_gen += 1
            return got
        monkeypatch.setattr(rommlib, "same_copy", switch)
        replace_with_romm(lamp, [g])
        monkeypatch.setattr(rommlib, "same_copy", real)
        assert lamp.modal is None and lamp.work is None and not lamp.library.snapshot()


def test_another_version_of_a_game_taken_in_with_it_isnt_downloaded_over_it(lamp, rb, fake_es):
    """Review: in one batch, the (Rev 1) of a game compared before RomM's own copy of it offered to download that again."""
    big = _w(R("gb", "Lamp Run (USA) (Rev 1).gb"), ROM + b"revised")
    fake_es({"gb": {".gb"}})
    scr = _open(lamp, rb)
    assert [i["path"] for i in scr.items] == [big, lamp.p]
    scr.pick_all()
    scr.action("x")
    _choose(lamp, "Replace 2 with RomM's copies")
    assert lamp.modal is None and lamp.library.snapshot()["41"]["paths"] == [lamp.p] and os.path.exists(big)


def test_a_game_lists_menu_compares_a_playlist_with_its_discs(lamp, rb, monkeypatch):
    d = _romm("Isle", ("Isle (Disc 1).iso", ROM), ("Isle (Disc 2).iso", ROM + b"2"), zipped=False,
              fs_name="Isle", fs_extension="")
    discs = [_w(R("gb", "Isle (Disc %d).iso" % i), ROM + x) for i, x in ((1, b""), (2, b"2"))]
    m3u = _w(R("gb", "Isle.m3u"), b"Isle (Disc 1).iso\nIsle (Disc 2).iso\n")
    monkeypatch.setattr(lamp.api, "rom", lambda i: d)
    lamp.modal = rb.ManageMenu(lamp, d)
    _choose(lamp, "Replace with RomM's copy")
    assert lamp.library.snapshot()["41"]["paths"] == [m3u] + discs
    assert rb.manage_plan(lamp, d)["kind"] == "ours"


def test_a_changed_file_kept_by_a_delete_is_said(lamp, rb):
    scr = _open(lamp, rb)
    scr.pick_all()
    scr.ask_delete_many(scr.picked())
    os.remove(lamp.p)
    _w(lamp.p, b"new")
    _yes(lamp)
    assert os.path.exists(lamp.p) and "It changed since you confirmed, so it was kept" in lamp.toasts[-1][0]


# ---------------------------------------------------------------- the download that replaces it

def _job(d, rom, system, files):
    d.api, d.persist, d.unopenable = None, False, {}
    j = rommlib.Job(rom, system)
    j.replace = sorted(files)
    d._pin(j, files)
    return j


def test_a_folder_of_its_name_holding_only_the_game_being_replaced_is_no_obstacle(isolated):
    """Review: psx/Orbit (USA)/Orbit (USA).cue here and RomM's folder "Orbit (USA)": the download was refused."""
    f = R("psx", "Orbit (USA)")
    cue, b = _w(os.path.join(f, "Orbit (USA).cue"), b'FILE "o.bin" BINARY\n'), _w(os.path.join(f, "o.bin"), b"o" * 9)
    d = _dl()
    j = _job(d, {"id": 7, "name": "Orbit"}, "psx", [cue, b])
    lands = [os.path.join(f, "Orbit (USA).cue"), os.path.join(f, "Orbit (USA).bin")]
    d._never_over_theirs(j, f, lands)                                     # (raises when it's refused)
    pic = _w(os.path.join(f, "Orbit (USA).png"))
    with pytest.raises(rommlib.RommError):
        d._never_over_theirs(j, f, lands + [pic])                         # the owner's picture is where RomM's would go
    other = _w(os.path.join(f, "Another.chd"))
    with pytest.raises(rommlib.RommError):
        d._never_over_theirs(j, f, lands)                                 # another game is in it, too
    os.remove(other)
    # the new copy in: the old files it has nothing of the name of go, the rest stay
    _w(lands[0], b'FILE "Orbit (USA).bin" BINARY\n')
    _w(lands[1], b"new")
    j.wrote = list(lands)
    assert d._replace_old(j, [f]) is None
    assert sorted(os.listdir(f)) == ["Orbit (USA).bin", "Orbit (USA).cue", "Orbit (USA).png"]
    assert open(lands[1], "rb").read() == b"new"


def test_a_track_swapped_after_the_confirm_stays_when_its_sheet_goes(isolated):
    cue, b = _w(R("psx", "Orbit.cue"), b'FILE "o.bin" BINARY\n'), _w(R("psx", "o.bin"), b"o" * 9)
    new = _w(R("psx", "Orbit (USA).chd"))
    d = _dl()
    j = _job(d, {"id": 7, "name": "Orbit"}, "psx", [cue, b])
    os.remove(b)
    _w(b, b"the owner's own, put there while it was queued")
    j.replace = [p for p in j.replace if d._ours(j, p)]                   # (as _post does)
    d._replace_old(j, [new])
    assert not os.path.exists(cue) and os.path.exists(b) and os.path.exists(new)


# ---------------------------------------------------------------- PR #24's review

def test_a_folder_missing_from_a_games_layout_isnt_romms(isolated):
    """MAIN.DAT belongs in DATA/, not beside the game; only a folder everything in the archive is in may be left out."""
    d = _romm("Kite", ("KITE.EXE", ROM), ("DATA/MAIN.DAT", b"m" * 9))
    f = R("dos", "Kite.pc")
    _w(os.path.join(f, "KITE.EXE"), ROM)
    p = _w(os.path.join(f, "MAIN.DAT"), b"m" * 9)
    assert _same([f], d)[0] == "other"
    os.makedirs(os.path.join(f, "DATA"))
    os.rename(p, os.path.join(f, "DATA", "MAIN.DAT"))
    assert _same([f], d)[0] == "same"
    assert _same([f], _romm("Kite", ("Kite/KITE.EXE", ROM), ("Kite/DATA/MAIN.DAT", b"m" * 9)))[0] == "same"


def test_two_discs_of_one_name_are_never_both_vouched_for_by_one(isolated, monkeypatch):
    d = _romm("Moth (USA)", ("Disc1/Moth.iso", ROM), ("Disc2/Moth.iso", ROM + b"2"))
    p = _w(R("gamecube", "Moth.rvz"))
    conv = rommlib.output_converter(p)
    monkeypatch.setattr(type(conv), "audit", property(lambda self: lambda *a, **k: None))
    assert _same([p], d)[0] == "untold"


def test_a_file_swapped_as_its_recorded_never_becomes_the_apps(isolated, monkeypatch):
    p = _w(R("gb", "Lamp.gb"), ROM)
    d, rom = _dl(), _romm("Lamp", ("Lamp.gb", ROM))
    got, real = rommlib.same_copy([p], rom, "gb"), d._queue_gamelist

    def swap(*a, **k):
        os.remove(p)
        _w(p, b"put there this very moment")
        return real(*a, **k)
    monkeypatch.setattr(d, "_queue_gamelist", swap)
    d.take_in(rom, "gb", [p], got.files)
    lib = rommlib.Library()
    assert lib.owned() == set() and not lib.downloaded(rom)
    with pytest.raises(rommlib.NotDownloadedHere):
        lib.uninstall(rom, "gb")
    assert os.path.exists(p)


def _folder_job(files, replace=(), fail=None):
    """A Downloader about to fetch RomM's folder game "Orbit (USA)" of files {name: data}; fail: the name that never comes."""
    from test_kept_folder import _downloader
    d = _downloader()
    full = "roms/psx/Orbit (USA)"
    rom = {"id": 7, "name": "Orbit", "fs_name": "Orbit (USA)", "fs_name_no_ext": "Orbit (USA)", "full_path": full,
           "has_multiple_files": True, "platform_id": 3, "files": [
               {"id": i, "file_name": n, "full_path": full + "/" + n, "file_size_bytes": len(b), "sha1_hash": hashlib.sha1(b).hexdigest(),
                "category": "game"} for i, (n, b) in enumerate(files.items(), 1)]}

    class Api:
        base = "http://romm"

        def rom(self, i):
            return rom
    d.api, d.save_queue = Api(), lambda *a, **k: None
    by_id = {i: (n, b) for i, (n, b) in enumerate(files.items(), 1)}

    def fetch(j, url, dest, size, record=None, name=None):
        n, b = by_id[record["id"]]
        if n == fail:
            raise rommlib.NetError("Download interrupted")
        _w(dest, b)
    d._fetch = fetch
    j = rommlib.Job(rom, "psx")
    j.replace = sorted(replace) or None
    d._pin(j, replace)
    return d, j


NEW = {"Orbit (USA).cue": b'FILE "Orbit (USA).bin" BINARY\n', "Orbit (USA).bin": b"new" * 9}


def test_a_replacement_cut_short_leaves_the_old_game_whole(isolated):
    """The new files went over the old ones one by one: one that failed left a game that was neither."""
    f = R("psx", "Orbit (USA)")
    old = {n: _w(os.path.join(f, n), b"old " + n.encode()) for n in NEW}
    d, j = _folder_job(NEW, old.values(), fail="Orbit (USA).bin")
    with pytest.raises(rommlib.NetError):
        d._process(j)
    assert all(open(p, "rb").read() == b"old " + n.encode() for n, p in old.items())
    d2, j2 = _folder_job(NEW, old.values())
    j2.made = j.made
    assert d2._process(j2)["kind"] == "folder"                            # tried again: what came is kept, and then it's all swapped
    assert {n: open(os.path.join(f, n), "rb").read() for n in os.listdir(f)} == NEW and j2.made == []


def test_the_owners_file_where_a_new_one_goes_is_never_written_over(isolated):
    """A game taken in (or downloaded) in a folder with the owner's SAVE1.DAT: RomM's copy has a file of that name later."""
    f = R("psx", "Orbit (USA)")
    cue, save = _w(os.path.join(f, "Orbit (USA).cue"), NEW["Orbit (USA).cue"]), _w(os.path.join(f, "SAVE1.DAT"), b"my save")
    d, j = _folder_job(dict(NEW, **{"SAVE1.DAT": b"RomM's"}))
    d.library.mark(j.rom, "psx", [f], files=[cue])
    with pytest.raises(rommlib.RommError, match="SAVE1.DAT is already on the box"):
        d._process(j)
    assert open(save, "rb").read() == b"my save" and sorted(os.listdir(f)) == ["Orbit (USA).cue", "SAVE1.DAT"]
    os.remove(save)
    b = _w(os.path.join(f, "Orbit (USA).bin"), b"new" * 9)
    d.library.mark(j.rom, "psx", [f], files=[cue, b])
    d, j = _folder_job(NEW)
    d._process(j)                                                         # as the app wrote them: downloaded again as ever
    os.remove(b)
    _w(b, b"another dump, put there by hand")                             # one of them isn't the app's any more
    d, j = _folder_job(NEW)
    with pytest.raises(rommlib.RommError, match="Orbit .USA..bin is already on the box"):
        d._process(j)
    assert open(b, "rb").read() == b"another dump, put there by hand"
    d, j = _folder_job(NEW, [b])                                          # Check games' "download again" named it
    d._process(j)
    assert open(b, "rb").read() == NEW["Orbit (USA).bin"]


def test_a_tmp_file_of_the_owners_beside_a_replaced_one_is_left_alone(isolated):
    """PR #24: the new Orbit.bin waited as Orbit.bin.tmp, over a file of that name the owner had there."""
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old") for n in NEW]
    theirs = {_w(p + ".tmp", b"mine " + os.path.basename(p).encode()): b"mine " + os.path.basename(p).encode() for p in old}
    theirs[_w(os.path.join(f, "romm-new-1.tmp"), b"mine too")] = b"mine too"
    d, j = _folder_job(NEW, old)
    d._process(j)
    assert {p: open(p, "rb").read() for p in theirs} == theirs
    assert sorted(os.listdir(f)) == sorted(list(NEW) + [os.path.basename(p) for p in theirs])
    assert all(open(p, "rb").read() == NEW[os.path.basename(p)] for p in old)


def test_a_zip_or_a_web_page_that_waits_is_checked_as_what_it_will_be(isolated):
    """PR #24: under its .tmp name a zip was hashed as a plain file (RomM's checksum is of what's in it), and refused."""
    import io
    import types
    import zipfile
    import zlib
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.bin", ROM)
    page = b"<!DOCTYPE html><html><body>how to play</body></html>"
    files = {"Orbit.zip": b.getvalue(), "manual.html": page}
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old") for n in files]
    d, j = _folder_job(files, old)
    del d._fetch                                                          # the real one
    detail = d.api.rom(7)
    detail["files"][0].update(sha1_hash=hashlib.sha1(ROM).hexdigest(), crc_hash="%08x" % zlib.crc32(ROM),
                              archive_members=[{"name": "a.bin", "size": len(ROM), "crc32": "%08x" % zlib.crc32(ROM)}])

    class Reply:
        status_code = 200

        def __init__(self, data, kind):
            self.data, self.headers = data, {"Content-Type": kind, "Content-Length": str(len(data))}

        def iter_content(self, n):
            return iter([self.data])

        def close(self):
            pass
    d.api.s = types.SimpleNamespace(get=lambda url, **k: Reply(files["Orbit.zip"], "application/zip") if url.endswith(".zip")
                                    else Reply(page, "text/html"))
    d._process(j)
    assert {n: open(os.path.join(f, n), "rb").read() for n in os.listdir(f)} == files


def test_an_old_copy_whose_saves_couldnt_be_copied_stays(isolated, monkeypatch):
    old, new = _w(R("gb", "Old.gb")), _w(R("gb", "New.gb"))
    d = _dl()
    j = _job(d, {"id": 7, "name": "New"}, "gb", [old])

    def full(*a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rommlib, "migrate_saves", full)
    assert d._replace_old(j, [new]) == "the old copy is still there" and os.path.exists(old)


def test_a_bigger_file_known_by_its_title_is_read_before_its_replaced(lamp, rb):
    from rbui.found import Found
    g = {"path": lamp.p, "size": 1, "when": "", "system": "gb", "files": [lamp.p]}
    f = Found(lamp)
    f.known[f.key(g)] = ({"id": 1}, "title")
    assert f.ask(g, most=1) == ({"id": 1}, "title") and f.ask(g)[0]["id"] == 41


def test_a_confirm_names_every_file_of_a_game(lamp, rb):
    from rbui.modals import files_list
    names = ["t%02d.bin" % i for i in range(40)]
    assert files_list([R("gb", n) for n in names], "gb") == ", ".join(names)


def test_the_count_of_picks_follows_them(lamp, rb):
    scr = _open(lamp, rb)
    a, b, c = ({"id": n, "path": n, "name": n, "system": "gb", "size": 1, "when": "", "files": []} for n in "ABC")
    scr.items = [a, b]
    scr.pick_all()
    scr.items = rows = [c, b]
    assert scr.pick_count() == 1
    scr.picks.clear()
    scr.pick_all()
    assert scr.items is rows and scr.pick_count() == 2


def test_a_link_to_nothing_isnt_a_game_thats_here(isolated):
    link = R("psx", "Alias.chd")
    real = _w(R("psx", "Real.chd"))
    os.symlink(real, link)
    rom = {"id": 4, "name": "Moth", "fs_name": "Moth.zip", "fs_name_no_ext": "Moth"}
    lib = rommlib.Library()
    lib.mark(rom, "psx", [link])
    assert lib.here_test("psx")(rom) and lib.is_installed(rom, "psx")
    os.remove(real)
    lib.rescan("psx")
    assert not lib.is_installed(rom, "psx") and not lib.here_test("psx")(rom)


def test_a_picture_with_one_see_through_colour_keeps_it(rb):
    import pygame
    img = pygame.Surface((4, 4), 0, 24)
    img.set_colorkey((0, 0, 0))
    assert rb.solid(img) is img


def _sheet(name, *tracks):
    return _w(R("psx", name), "".join('FILE "%s" BINARY\n  TRACK %02d MODE1/2352\n    INDEX 01 00:00:00\n' % (t, i)
                                      for i, t in enumerate(tracks, 1)).encode())


def test_a_track_another_game_uses_stays_when_one_of_them_is_replaced(isolated):
    """PR #24: the confirm leaves such a track out, and what goes once RomM's copy is in was read from the sheet again."""
    one, two = _sheet("Orbit.cue", "Orbit.bin", "Common.bin"), _sheet("Orbit (Alt).cue", "Orbit (Alt).bin", "Common.bin")
    for n in ("Orbit.bin", "Orbit (Alt).bin", "Common.bin"):
        _w(R("psx", n))
    d = _dl()
    named = d.library.their_files_at([one], "psx", discs=True)
    assert sorted(map(os.path.basename, named)) == ["Orbit.bin", "Orbit.cue"]
    new = _w(R("psx", "Orbit (USA).chd"))
    j = _job(d, {"id": 7, "name": "Orbit"}, "psx", named)
    assert d._replace_old(j, [new]) is None
    assert sorted(os.listdir(R("psx"))) == ["Common.bin", "Orbit (Alt).bin", "Orbit (Alt).cue", "Orbit (USA).chd"] and os.path.exists(two)


def test_what_a_confirm_didnt_name_stays_even_when_a_named_track_changed_since(isolated):
    """PR #24: then what the sheet names was deleted file by file, the track another game uses with it."""
    one = _sheet("Orbit.cue", "Orbit.bin", "Common.bin")
    _sheet("Orbit (Alt).cue", "Orbit (Alt).bin", "Common.bin")
    for n in ("Orbit.bin", "Orbit (Alt).bin", "Common.bin"):
        _w(R("psx", n))
    d = _dl()
    j = _job(d, {"id": 7, "name": "Orbit"}, "psx", d.library.their_files_at([one], "psx", discs=True))
    os.remove(R("psx", "Orbit.bin"))
    _w(R("psx", "Orbit.bin"), b"put there since, by hand")
    d._replace_old(j, [_w(R("psx", "Orbit (USA).chd"))])
    left = os.listdir(R("psx"))
    assert "Common.bin" in left and "Orbit.bin" in left and "Orbit.cue" not in left


def test_a_folder_game_never_goes_through_a_link_in_its_folder(isolated, tmp_path):
    """PR #24: the owner's DATA folder on another drive, linked into the game's: a new file for it landed out there."""
    f, out = R("psx", "Orbit (USA)"), tmp_path / "other drive"
    out.mkdir()
    cue = _w(os.path.join(f, "Orbit (USA).cue"), b"old")
    os.symlink(str(out), os.path.join(f, "DATA"))
    d, j = _folder_job(dict(NEW, **{"DATA/more.bin": b"more"}), [cue])
    with pytest.raises(rommlib.RommError, match="DATA on the box is a link the app didn't make"):
        d._process(j)
    assert not list(out.iterdir()) and open(cue, "rb").read() == b"old"


def test_a_file_put_where_a_new_one_goes_while_it_downloads_stays(isolated):
    import types
    f = R("psx", "Orbit (USA)")
    d, j = _folder_job(NEW)
    del d._fetch
    at = os.path.join(f, "Orbit (USA).bin")

    class Reply:
        status_code, headers = 200, {"Content-Type": "application/octet-stream"}

        def __init__(self, name):
            self.name = name

        def iter_content(self, n):
            if self.name == "Orbit (USA).bin":
                _w(at, b"theirs")
            yield NEW[self.name]

        def close(self):
            pass
    d.api.s = types.SimpleNamespace(get=lambda url, **k: Reply("Orbit (USA).cue" if url.endswith("cue") else "Orbit (USA).bin"))
    with pytest.raises(rommlib.RommError, match="is already on the box"):
        d._process(j)
    assert open(at, "rb").read() == b"theirs"


def test_a_waiting_files_name_is_never_one_of_the_games_own(isolated):
    f = R("psx", "Orbit (USA)")
    files = {"Orbit (USA).bin": b"new" * 9, "romm-new-1.tmp": b"RomM's own file of that name"}
    old = _w(os.path.join(f, "Orbit (USA).bin"), b"old")
    d, j = _folder_job(files, [old])
    d._process(j)
    assert {n: open(os.path.join(f, n), "rb").read() for n in os.listdir(f)} == files


def test_a_file_put_where_a_later_one_goes_while_an_earlier_one_downloads_stays(isolated):
    """PR #24: what was in the way was looked for once, before the first of them."""
    f, get = R("psx", "Orbit (USA)"), None
    d, j = _folder_job(NEW)
    get, late = d._fetch, os.path.join(f, "Orbit (USA).bin")

    def fetch(j, url, dest, *a, **k):
        get(j, url, dest, *a, **k)
        if dest.endswith(".cue"):
            _w(late, b"theirs")
    d._fetch = fetch
    with pytest.raises(rommlib.RommError, match="Orbit .USA..bin is already on the box"):
        d._process(j)
    assert open(late, "rb").read() == b"theirs"


def test_a_cancel_takes_only_the_partial_files_it_began(isolated):
    """PR #24: every .part in the game's folder went, and the folder can be the owner's now."""
    import types
    f = R("psx", "Orbit (USA)")
    theirs = _w(os.path.join(f, "manual.pdf.part"), b"a browser's")
    d, j = _folder_job({"Orbit (USA).cue": b"half" * 9999})
    del d._fetch

    class Reply:
        status_code, headers = 200, {"Content-Type": "application/octet-stream"}

        def iter_content(self, n):
            yield b"half" * 4096
            yield b"half"
            raise RuntimeError("gone")

        def close(self):
            pass
    d.api.s = types.SimpleNamespace(get=lambda url, **k: Reply())
    with pytest.raises(rommlib.NetError):
        d._process(j)
    mine = os.path.join(f, "Orbit (USA).cue.part")
    assert sorted(os.listdir(f)) == sorted([os.path.basename(mine), "manual.pdf.part"]) and j.parts == [mine]
    assert d._entry(j)["parts"] == [mine]                       # (and after a restart)
    d._drop_parts(j)
    assert os.listdir(f) == ["manual.pdf.part"] and open(theirs, "rb").read() == b"a browser's" and j.parts == []


def test_a_file_replaced_in_place_isnt_said_to_have_changed(isolated, fake_es, mock_url):
    """Seen on a Batocera VM: "Extras.zip changed since you confirmed, so it was kept beside RomM's copy", of the file
    RomM's own had just taken the place of."""
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old") for n in NEW]
    d, j = _folder_job(NEW, old)
    d.es, d._closed = {}, False
    post = d._process(j)
    d._post(j, post)
    assert j.state == rommlib.Job.DONE and not j.warn and "changed since" not in j.message and "kept" not in j.message
    assert {n: open(os.path.join(f, n), "rb").read() for n in os.listdir(f)} == NEW
