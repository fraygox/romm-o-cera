"""Archives inside the downloaded archive (a zip of each disc's zip, a zip holding the disc's 7z), and
.rar on a box whose only 7z can't open one."""
import io
import os
import zipfile

import pytest

import rommlib

DISC = b"disc data " * 4000


def zipped(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return b.getvalue()


def files_in(folder):
    return sorted(os.path.relpath(os.path.join(dp, n), folder) for dp, _, fns in os.walk(folder) for n in fns)


def downloader(es):
    d = rommlib.Downloader(None, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG, chd=False), persist=False)
    d.es = es
    d._free_bytes = lambda path: 1 << 50
    return d


def landed(name, data, system="ps2", es=None, free=None):
    """The download name (bytes data) post-processed in roms/<system>: (job, what it became, the system folder)."""
    sysdir = os.path.join(rommlib.ROMS_ROOT, system)
    os.makedirs(sysdir, exist_ok=True)
    path = os.path.join(sysdir, name)
    with open(path, "wb") as f:
        f.write(data)
    d = downloader(es or {system: {".iso", ".cue", ".chd", ".m3u"}})
    if free is not None:
        d._free_bytes = lambda p: free
    j = rommlib.Job({"id": 7, "name": "Lorem", "fs_name": name}, system)
    j.made = [path]
    return j, d._postprocess_file(j, path), sysdir


def test_a_zip_of_each_discs_zip_is_unpacked_to_the_discs(isolated):
    outer = zipped({"Lorem (Disc 1).zip": zipped({"Lorem (Disc 1).iso": DISC}),
                    "Lorem (Disc 2).zip": zipped({"Lorem (Disc 2).iso": DISC + b"2"})})
    j, out, sysdir = landed("Lorem.zip", outer)
    assert out == [os.path.join(sysdir, "Lorem")]
    assert files_in(sysdir) == ["Lorem/Lorem (Disc 1).iso", "Lorem/Lorem (Disc 2).iso"]
    assert {os.path.basename(p) for p in j.wrote if os.path.exists(p)} == {"Lorem (Disc 1).iso", "Lorem (Disc 2).iso"}


def test_a_zip_holding_one_archive_becomes_what_that_one_holds(isolated):
    outer = zipped({"Lorem.zip": zipped({"Lorem.cue": b"FILE \"Lorem.bin\" BINARY\n", "Lorem.bin": DISC})})
    j, out, sysdir = landed("Lorem (USA).zip", outer)
    assert out == [os.path.join(sysdir, "Lorem")]
    assert files_in(sysdir) == ["Lorem/Lorem.bin", "Lorem/Lorem.cue"]
    assert not [n for n in os.listdir(sysdir) if n.startswith(".rb")]


def test_only_one_level_and_only_where_the_system_needs_it(isolated):
    deeper = zipped({"Lorem.zip": zipped({"Inner.zip": zipped({"Lorem.iso": DISC})})})
    j, out, sysdir = landed("Lorem.zip", deeper)
    assert files_in(sysdir) == ["Lorem/Inner.zip"]                            # two levels, never three
    # (one holding an archive of its own name went in a folder: it never lands on itself)
    j, out, sysdir = landed("Twice.zip", zipped({"Twice.zip": zipped({"Twice.iso": DISC})}), system="psx",
                            es={"psx": {".iso", ".cue"}})
    assert files_in(sysdir) == ["Twice/Twice.iso"]
    # a system that opens the inner archive as it is keeps it (a cart zip in a 7z)
    carts = zipped({"Lorem.zip": zipped({"Lorem.sfc": b"rom"})})
    j, out, sysdir = landed("Lorem.7z.zip", carts, system="snes", es={"snes": {".sfc", ".7z"}, })
    assert files_in(sysdir) == ["Lorem.sfc"]
    j, out, sysdir = landed("Kept.zip", zipped({"Lorem.zip": zipped({"Lorem.sfc": b"rom"})}), system="n64",
                            es={"n64": {".n64", ".zip"}})
    assert files_in(sysdir) == ["Kept.zip"]                                   # the system opens the outer one: as it is
    # arcade sets: never
    j, out, sysdir = landed("set.zip", zipped({"a.zip": zipped({"a.rom": b"x"})}), system="mame", es={"mame": {".zip"}})
    assert files_in(sysdir) == ["set.zip"]
    # an archive beside other files is the game's own data: left alone
    j, out, sysdir = landed("Data.zip", zipped({"Lorem.iso": DISC, "extra.zip": zipped({"a": b"x"})}), system="psp",
                            es={"psp": {".iso"}})
    assert files_in(sysdir) == ["Data/Lorem.iso", "Data/extra.zip"]


def test_an_inner_archive_that_doesnt_fit_stays_packed_and_says_so(isolated):
    outer = zipped({"Lorem.zip": zipped({"Lorem.iso": DISC})})
    j, out, sysdir = landed("Lorem (USA).zip", outer, free=len(DISC))
    assert files_in(sysdir) == ["Lorem.zip"] and "stays packed" in j.packed_why


def test_an_unsafe_inner_archive_is_refused_like_a_download(isolated):
    outer = zipped({"Lorem.zip": zipped({"../escape.iso": DISC})})
    j, out, sysdir = landed("Lorem (USA).zip", outer)
    assert files_in(sysdir) == ["Lorem.zip"] and "outside its folder" in j.packed_why
    assert not os.path.exists(os.path.join(rommlib.ROMS_ROOT, "escape.iso"))


def test_a_rar_on_a_box_with_only_7zr_says_why(isolated, tmp_path, monkeypatch):
    """7zr (the 7z-only build) lists nothing in a .rar: the download says the box can't open it instead of
    calling it empty or damaged (which sends it to be downloaded again)."""
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(sysdir)
    arc = os.path.join(sysdir, "Lorem.rar")
    with open(arc, "wb") as f:
        f.write(b"Rar!\x1a\x07\x01\x00")
    d = downloader({"psx": {".cue", ".chd"}})
    monkeypatch.setattr(d, "_7z", lambda: "/usr/bin/7zr")
    j = rommlib.Job({"id": 8, "name": "Lorem", "fs_name": "Lorem.rar"}, "psx")
    with pytest.raises(rommlib.RommError) as e:
        d._postprocess_file(j, arc)
    assert not isinstance(e.value, rommlib.DamagedArchive) and ".rar" in str(e.value)
    assert not d._will_extract(j, arc)


def test_discs_archives_holding_the_same_name_stay_packed(isolated):
    """Each disc's archive holds game.iso (or a GAME/ folder): unpacked in turn, disc 2 would land on disc 1.
    All stay packed and the download says why, as a folder of such archives does."""
    for inner in ({"game.iso": DISC}, {"GAME/data.iso": DISC}):
        outer = zipped({"Lorem (Disc 1).zip": zipped(inner),
                        "Lorem (Disc 2).zip": zipped({k: v + b"2" for k, v in inner.items()})})
        j, out, sysdir = landed("Lorem.zip", outer)
        assert files_in(sysdir) == ["Lorem/Lorem (Disc 1).zip", "Lorem/Lorem (Disc 2).zip"]
        assert j.packed_why == "its archives hold files of the same name, so they stay packed"
        for n in os.listdir(sysdir):
            rommlib.remove_game_path(os.path.join(sysdir, n), "ps2")
