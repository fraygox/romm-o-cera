"""A bulk delete under Check games > Games ES can't see works out what every picked file takes
with the app's records read once (rommlib.OwnedIndex) instead of once a file. This code decides
which files a delete takes, some of them not the app's: the two ways must say the same."""
import itertools
import os
import random

import rommlib

from test_unseen import _w, _cue

TRACK = 'FILE "%s" BINARY\n  TRACK %02d AUDIO\n    INDEX 01 00:00:00\n'


def _tree():
    """A roms/ tree with every case the delete rules tell apart; returns (library, findings)."""
    sheets = []
    # the owner's own: a sheet and its track, one in a folder, one whose track another sheet names
    sheets.append(_cue("", "Tallow", "n64"))
    sheets.append(_cue("Sets/", "Fennel", "n64"))
    shared = _w("n64/Shared.bin", b"\0" * 2352)
    for stem in ("Marrow", "Marrow (Alt)"):
        sheets.append(_w("n64/%s.cue" % stem, TRACK % ("Shared.bin", 1)))
    # a .gdi with two tracks, one of them missing
    sheets.append(_w("n64/Quill.gdi", "2\n1 0 4 2352 Quill01.bin 0\n2 600 0 2352 Quill02.raw 0\n"))
    _w("n64/Quill01.bin")
    # playlists: the owner's (its discs are games) and one that names a sheet's track
    d1, d2 = _w("n64/Vellum (Disc 1).z64"), _w("n64/Vellum (Disc 2).z64")
    lists = [_w("n64/Vellum.m3u", "Vellum (Disc 1).z64\nVellum (Disc 2).z64\n"),
             _w("n64/Mix.m3u", "Tallow.bin\nSets/Fennel.bin\n")]
    # the app's games: a sheet with its own track, a track two of its games share, a track that
    # is another game's own file, a track nobody recorded, a playlist it wrote
    own = _cue("", "Sorrel", "n64")
    both, others, loose = _w("n64/Both.bin"), _w("n64/Others.bin"), _w("n64/Loose.bin")
    with open(own, "a") as f:
        f.write(TRACK % ("Both.bin", 2) + TRACK % ("Others.bin", 3) + TRACK % ("Loose.bin", 4))
    own2 = _w("n64/Yarrow.cue", TRACK % ("Both.bin", 1))
    applist = _w("n64/Sorrel.m3u", "Sorrel.cue\n")
    # an owner's sheet that names a track of one of the app's games, and one of its own
    mixed = _w("n64/Borrowed.cue", TRACK % ("Others.bin", 1) + TRACK % ("Borrowed.bin", 2))
    _w("n64/Borrowed.bin")
    # a file the app wrote and something else replaced; a record from before files were recorded;
    # a folder the app took whole, with a sheet inside; loose files; a Mac's "._" file
    swapped, old = _cue("", "Swapped", "n64"), _cue("", "Old", "n64")
    inside = _cue("Whole.game/", "Disc", "n64")
    plain = [_w("n64/Odd.xyz"), _w("n64/Sets/Deep/Odd.xyz"), _w("psx/Elsewhere.xyz")]
    _w("n64/._Tallow.bin", b"\x00\x05\x16\x07rest")
    lib = rommlib.Library()
    lib.mark({"id": 1, "name": "Sorrel", "fs_name": "Sorrel.cue"}, "n64", [own, applist],
             files=[own, own[:-4] + ".bin", both, applist])
    lib.mark({"id": 2, "name": "Yarrow", "fs_name": "Yarrow.cue"}, "n64", [own2, both])
    lib.mark({"id": 3, "name": "Others", "fs_name": "Others.bin"}, "n64", [others])
    lib.mark({"id": 4, "name": "Swapped", "fs_name": "Swapped.cue"}, "n64", [swapped, swapped[:-4] + ".bin"])
    lib.mark({"id": 5, "name": "Old", "fs_name": "Old.cue"}, "n64", [old])
    lib.mark({"id": 6, "name": "Whole", "fs_name": "Whole.game"}, "n64", [os.path.dirname(inside)])
    lib.mark({"id": 7, "name": "Discs", "fs_name": "Vellum (Disc 1).z64"}, "n64", [d1])
    lib.update(lambda inst: inst["5"].pop("files"))
    _w("n64/Swapped.cue", TRACK % ("Swapped.bin", 1) + "REM rewritten\n")        # no longer the app's
    every = sheets + lists + [own, own2, applist, mixed, swapped, old, inside, d1, d2, shared, both, others,
                              loose] + plain + [own[:-4] + ".bin", os.path.join(rommlib.ROMS_ROOT, "n64", "Gone.cue")]
    return lib, [{"system": p.split(os.sep)[-2] if "psx" in p else "n64", "path": p, "size": 1, "kind": "unknown"}
                 for p in every]


def test_a_batch_names_exactly_the_files_each_file_alone_would(isolated):
    lib, found = _tree()
    alone = {f["path"]: rommlib.unseen_files(f, lib) for f in found}
    refs = {}
    shared_refs = {f["path"]: rommlib.unseen_files(f, lib, refs) for f in found}
    refs, index = {}, lib.owned_index()
    batch = {f["path"]: rommlib.unseen_files(f, lib, refs, index) for f in found}
    assert batch == shared_refs == alone
    # the tree does hold the cases: something goes with a track, something leaves one, something is refused
    sizes = {os.path.basename(p): len(v) for p, v in alone.items()}
    assert sizes["Tallow.cue"] == 1 and sizes["Fennel.cue"] == 1          # (Mix.m3u names their tracks)
    assert sizes["Quill.gdi"] == 2 and sizes["Vellum.m3u"] == 1 and sizes["Gone.cue"] == 0
    assert sorted(os.path.basename(p) for p in alone[os.path.join(rommlib.ROMS_ROOT, "n64", "Sorrel.cue")]) == \
        ["Loose.bin", "Sorrel.bin", "Sorrel.cue"]
    assert sizes["Borrowed.cue"] == 2 and sizes["Swapped.cue"] == 1    # (its track is still the app's: it stays)
    assert len({tuple(v) for v in alone.values()}) > 15


def test_the_index_gives_the_librarys_own_answers(isolated):
    """OwnedIndex.near / owned_with against Library.owned(near=…) / owned_with, for single paths,
    folders above and below the app's files, odd paths, and random sets of them."""
    lib, found = _tree()
    index = lib.owned_index()
    n64 = os.path.join(rommlib.ROMS_ROOT, "n64")
    paths = [f["path"] for f in found] + [
        n64, rommlib.ROMS_ROOT, os.path.dirname(rommlib.ROMS_ROOT), os.path.join(n64, "Sets"),
        os.path.join(n64, "Whole.game"), os.path.join(n64, "Whole.game", "Disc.bin"),
        os.path.join(n64, "Whole.game", "deeper", "x.bin"), os.path.join(n64, "Sorrel.cue", "under"),
        n64 + os.sep, os.path.join(n64, ".", "Sorrel.cue"), os.path.join(n64, "Sets", "..", "Both.bin"),
        "/", "//", "", ".", "relative/Sorrel.cue", "Sorrel.cue", "/" + n64, n64 + "x", n64[:-1]]
    seen = set()
    for p in paths:
        got = index.near([p])
        assert got == lib.owned(near=[p]), p
        assert index.owned_with(p) == lib.owned_with(p), p
        seen.add(frozenset(got))
    assert len(seen) > 5                                     # (not all the same answer)
    assert index.near([]) == lib.owned(near=[]) == set()
    rnd = random.Random(7)
    for size in (2, 3, 5, 9):
        for _ in range(40):
            some = rnd.sample(paths, size)
            assert index.near(some) == lib.owned(near=some), some
    for a, b in itertools.combinations(paths[:12], 2):
        assert index.near([a, b]) == lib.owned(near=[a, b])


def test_the_index_reads_odd_records_as_the_library_does(isolated):
    """Records as a damaged or hand-edited installed.json leaves them."""
    a, b = _w("n64/A.z64"), _w("n64/B.z64")
    recs = {"1": {"paths": [a], "files": {a: rommlib.file_sig(a), b: [1, 2, 3], "": [0, 0, 0]}},
            "2": {"paths": [], "files": "nonsense"}, "3": {"paths": [b, ""], "files": None},
            "4": {"files": {os.path.join(rommlib.ROMS_ROOT, "n64", ".", "A.z64"): rommlib.file_sig(a)}},
            "5": "not a record", "6": {"paths": None}, "7": {"paths": [a, b], "files": {}}}
    lib = rommlib.Library()
    lib.snapshot = lambda: dict(recs)
    index = lib.owned_index()
    for p in (a, b, os.path.dirname(a), rommlib.ROMS_ROOT, ".", "", "/", os.path.join(a, "x")):
        assert index.near([p]) == lib.owned(near=[p]), p
        assert index.owned_with(p) == lib.owned_with(p), p
    assert index.near([a, b]) == lib.owned(near=[a, b]) >= {a, b}


def test_the_bulk_confirmation_reads_the_records_once(isolated, monkeypatch):
    """The cost this is for: every picked file once read every record."""
    lib, found = _tree()
    reads = []
    real = lib.snapshot
    monkeypatch.setattr(lib, "snapshot", lambda: reads.append(1) or real())
    refs, index = {}, lib.owned_index()
    for f in found:
        rommlib.unseen_files(f, lib, refs, index)
    assert len(reads) == 1


def test_owning_a_path_is_told_from_the_records_near_it_alone(isolated):
    """Check games asks whether a finding is the app's from the records that bear on its path
    (owned(near=…)), not from every file the app wrote: the same answer."""
    lib, found = _tree()
    n64 = os.path.join(rommlib.ROMS_ROOT, "n64")
    paths = [f["path"] for f in found] + [n64, os.path.join(n64, "Whole.game"), os.path.join(n64, "Whole.game", "Disc.bin"),
                                          os.path.join(n64, "Whole.game", "new.bin"), os.path.join(n64, "Sets"), rommlib.ROMS_ROOT]
    said = [lib.owns(p) for p in paths]
    assert said == [lib.owns(p, lib.owned(near=[p])) for p in paths]
    assert 5 < sum(said) < len(said) - 5
