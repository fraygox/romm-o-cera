"""Folder games downloaded, replaced, stopped, gone on with and cancelled, with the owner's own files among them: what a
review before v0.24.0 found (each reproduced first). RomM is a stand-in; the Downloader is the real one, without its thread."""
import hashlib
import io
import os
import types
import zipfile
import zlib

import pytest

import rommlib
from test_kept_folder import _downloader

J = rommlib.Job


def R(*p):
    return os.path.join(rommlib.ROMS_ROOT, *p)


def _w(p, data=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def tree(d):
    return {os.path.relpath(os.path.join(dp, n), d): open(os.path.join(dp, n), "rb").read() for dp, _, ns in os.walk(d) for n in ns}


class Reply:
    """RomM's answer; cut: the connection drops after its first bytes."""
    status_code, headers = 200, {"Content-Type": "application/octet-stream"}

    def __init__(self, data, cut):
        self.data, self.cut = data, cut

    def iter_content(self, n):
        if self.cut:
            yield self.data[:100]
            raise RuntimeError("gone")
        yield self.data

    def close(self):
        pass


def job(files, name="Orbit (USA)", system="psx", replace=(), cut=None, library=None, hashed=True):
    """(downloader, job) of RomM's folder game name of files {name: data}; cut: the file the connection drops in."""
    d = _downloader()
    full = "roms/%s/%s" % (system, name)
    by = dict(enumerate(files.items(), 1))
    rom = {"id": 7, "name": "Orbit", "fs_name": name, "fs_name_no_ext": name, "full_path": full, "platform_id": 3,
           "fs_size_bytes": sum(map(len, files.values())), "has_multiple_files": True,
           "files": [{"id": i, "file_name": n.rsplit("/")[-1], "full_path": full + "/" + n, "file_size_bytes": len(b), "category": "game",
                      "sha1_hash": hashlib.sha1(b).hexdigest() if hashed else None} for i, (n, b) in by.items()]}
    d.cut, d.asked = cut, []

    def get(url, **k):
        n, b = by[int(url.split("/roms/")[1].split("/")[0])]
        d.asked.append(n)
        return Reply(b, n == d.cut)
    d.api = types.SimpleNamespace(base="http://romm", rom=lambda i: rom, s=types.SimpleNamespace(get=get))
    d.es, d._closed = {}, False
    d.library = library or d.library
    j = J(rom, system)
    j.replace = sorted(replace) or None
    d._pin(j, replace)
    return d, j


def saved(d, j):
    """What the queue on disk says of the job, as it stands."""
    d.persist = True
    if j not in d.jobs:
        d.jobs.append(j)
    d.save_queue()


def restarted(files, **kw):
    """The app started again (or after a power cut): the queue as the disk has it."""
    d, _ = job(files, **kw)
    d.persist, d.hold, d.hold_why = True, True, ""
    d.resume()
    return d, d.jobs[0]


NEW = {"Orbit (USA).cue": b'FILE "Orbit (USA).bin" BINARY\n' * 9, "Orbit (USA).bin": b"new" * 99}


@pytest.mark.parametrize("system, name", [("ps3", "Orbit.ps3"), ("dos", "Orbit.pc"), ("wiiu", "Orbit"), ("windows", "Orbit.pc")])
def test_a_game_that_is_a_folder_is_replaced(isolated, system, name):
    """The confirm names the folder, and each file in it was "already on the box"."""
    f, new = R(system, name), {"PS3_GAME/PARAM.SFO": b"new-sfo", "PS3_GAME/USRDIR/EBOOT.BIN": b"new-eboot"}
    for n in new:
        _w(os.path.join(f, n), b"old")
    d, j = job(new, name, system, cut="PS3_GAME/USRDIR/EBOOT.BIN")
    j.replace = d.library.their_files(j.rom, system)
    assert j.replace == [f]
    d._pin(j, j.replace, rommlib.pin_files(j.replace))
    with pytest.raises(rommlib.NetError):
        d._process(j)
    assert {n: b for n, b in tree(f).items() if n in new} == dict.fromkeys(new, b"old")          # whole till all is here
    d.cut = None
    d._process(j)
    assert tree(f) == new


def test_a_replacement_goes_on_after_a_dropped_connection(isolated):
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, "Orbit (USA).cue"), b'FILE "o.bin" BINARY\n'), _w(os.path.join(f, "o.bin"), b"old")]
    new = {"Orbit (USA) (Track 1).bin": b"1" * 200, "Orbit (USA) (Track 2).bin": b"2" * 200, "Orbit (USA).cue": b"newcue"}
    d, j = job(new, replace=old, cut="Orbit (USA) (Track 2).bin")
    with pytest.raises(rommlib.NetError):
        d._process(j)
    d.cut, d.asked[:] = None, []
    d._post(j, d._process(j))
    assert j.state == J.DONE and not j.warn and tree(f) == new and "Orbit (USA) (Track 1).bin" not in d.asked


def _zip(name):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name + ".cue", ('FILE "%s.bin" BINARY\n' % name).encode())
        z.writestr(name + ".bin", b"y" * 500)
    return b.getvalue()


def test_a_replaced_folder_of_archives_goes_on_after_a_pause_while_it_unpacks(isolated):
    new = {"Orbit (USA) (Disc %d).zip" % i: _zip("Orbit (USA) (Disc %d)" % i) for i in (1, 2)}
    f = R("psx", "Orbit (USA)")
    d, j = job(new, replace=[_w(os.path.join(f, n), b"old") for n in new], hashed=False)
    d.es = {"psx": {".cue", ".chd", ".m3u"}}
    post = d._process(j)
    j.pause = True
    j.cancel.set()
    with pytest.raises(rommlib.Cancelled):
        d._post(j, post)
    j.requeue()
    d.asked[:] = []
    d._post(j, d._process(j))
    assert j.state == J.DONE and not d.asked and {n for n in tree(f) if n.endswith(".cue")} == {n[:-4] + ".cue" for n in new}


def test_a_zip_replaced_under_its_own_name_goes_on_after_a_pause_while_it_unpacks(isolated):
    data, name = _zip("Orbit (USA)"), "Orbit (USA).zip"
    d, j = job({name: data}, replace=[_w(R("psx", name), b"broken")])
    j.rom.update(fs_name=name, full_path="roms/psx/" + name, has_multiple_files=False)
    j.rom["files"][0].update(full_path="roms/psx/" + name, sha1_hash=None, archive_members=[
        {"name": n, "size": len(b), "crc_hash": "%08x" % zlib.crc32(b)} for n, b in
        ((i.filename, zipfile.ZipFile(io.BytesIO(data)).read(i)) for i in zipfile.ZipFile(io.BytesIO(data)).infolist())])
    d.api.s.get = lambda url, **k: Reply(data, False)
    d.es = {"psx": {".cue", ".chd", ".m3u"}}
    post = d._process(j)
    j.pause = True
    j.cancel.set()
    with pytest.raises(rommlib.Cancelled):
        d._post(j, post)
    j.requeue()
    d._post(j, d._process(j))
    assert j.state == J.DONE and "Orbit (USA)/Orbit (USA).cue" in tree(R("psx"))


def test_thousands_of_files_take_no_minutes_before_anything_moves(isolated, monkeypatch):
    """Each file looked at every file of the record: 3,000 took over five minutes."""
    import romm.library
    new = {"d%d/f%d.dat" % (i % 9, i): b"%d" % i for i in range(400)}
    d, j = job(new, "Orbit.pc", "windows")
    d._post(j, d._process(j))
    looks, real = [0], romm.library.file_sig

    def sig(p):
        looks[0] += 1
        return real(p)
    monkeypatch.setattr(romm.library, "file_sig", sig)
    d2, j2 = job(new, "Orbit.pc", "windows", library=d.library)
    d2._process(j2)
    assert not d2.asked and looks[0] < 20 * len(new)


def test_a_file_the_game_wrote_since_stays_when_its_downloaded_again(isolated):
    f, new = R("dos", "Orbit.pc"), {"GAME.EXE": b"exe", "LEVELS.DAT": b"levels", "SETUP.DAT": b"factory"}
    d, j = job(new, "Orbit.pc", "dos")
    d._post(j, d._process(j))
    _w(os.path.join(f, "SETUP.DAT"), b"played")
    os.remove(os.path.join(f, "GAME.EXE"))
    d2, j2 = job(new, "Orbit.pc", "dos", library=d.library)
    d2._post(j2, d2._process(j2))
    assert tree(f) == dict(new, **{"SETUP.DAT": b"played"}) and j2.state == J.DONE and "SETUP.DAT isn't RomM's copy" in j2.message
    assert "checksum OK" not in j2.message


@pytest.mark.parametrize("same", [False, True])
def test_the_space_check_doesnt_count_the_copy_that_stays_till_the_end(isolated, monkeypatch, same):
    """A 20 MB game over the old one with 8 MB free: "enough", then a full disk halfway. (same: it's RomM's but for one file.)"""
    f = R("psx", "Orbit (USA)")
    new = {"Orbit (USA) (Track %d).bin" % i: b"%d" % i * (4 << 20) for i in range(1, 6)}
    old = [_w(os.path.join(f, n), b if same and "1" not in n else b"o" * (4 << 20)) for n, b in new.items()]
    d, j = job(new, replace=old)
    d.cfg = dict(d.cfg, keep_free_gb=0)
    monkeypatch.setattr("romm.downloader.space_margin", lambda n: 0)
    total = (28 << 20)
    d._free_bytes = lambda p: total - sum(map(len, tree(rommlib.ROMS_ROOT).values()))
    if same:
        d._process(j)
        assert tree(f) == new and len(d.asked) == 1
    else:
        with pytest.raises(rommlib.NoSpace):
            d._process(j)
        assert not d.asked and set(tree(f).values()) == {b"o" * (4 << 20)}


def test_on_a_drive_that_renumbers_its_files_a_long_replacement_still_lands(isolated, monkeypatch):
    import romm.core
    import romm.library
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old") for n in NEW]
    d, j = job(NEW, replace=old)
    real, by, get = romm.library.file_sig, [0], d.api.s.get
    monkeypatch.setattr(romm.library, "file_sig", lambda p: [real(p)[0], real(p)[1] + by[0], real(p)[2]])

    def later(url, **k):
        by[0] = 1000
        return get(url, **k)
    d.api.s.get = later
    monkeypatch.setattr(romm.core, "renumbers_files", lambda p: True)
    d._process(j)
    assert tree(f) == NEW
    _w(old[0], b"theirs, since")                          # another file there is still another file
    assert not rommlib.still_pinned(old[0], {os.path.normpath(old[0]): [3, 1, 2]})


def test_after_a_power_cut_the_download_goes_on_and_a_cancel_leaves_nothing(isolated):
    f = R("psx", "Orbit (USA)")
    for then in ("goes on", "cancel"):
        d, j = job(NEW, cut="Orbit (USA).bin")
        saved(d, j)
        with pytest.raises(rommlib.NetError):
            d._process(j)                                 # (nothing is saved after this: the power went)
        assert sorted(tree(f)) == ["Orbit (USA).bin.part", "Orbit (USA).cue"]
        d2, j2 = restarted(NEW)
        if then == "goes on":
            d2._process(j2)
            assert tree(f) == NEW and d2.asked == ["Orbit (USA).bin"]
            for n in NEW:
                os.remove(os.path.join(f, n))
        else:
            d2.cancel_job(j2)
            assert not os.path.exists(f)


@pytest.mark.parametrize("replaces", [False, True])
def test_a_failed_download_removed_after_a_restart_leaves_nothing_of_its_own(isolated, replaces):
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old") for n in NEW] if replaces else []
    for again in (True, False):
        d, j = job(NEW, replace=old, cut="Orbit (USA).bin")
        with pytest.raises(rommlib.NetError):
            d._process(j)
        j.state = J.FAILED
        saved(d, j)
        d2, j2 = restarted(NEW)
        assert j2.state == J.FAILED and (j2.replace or []) == sorted(old)
        if again:                                         # Retry knows what it was to replace, and what it has
            j2.requeue()
            d2._process(j2)
            assert tree(f) == NEW and d2.asked == ["Orbit (USA).bin"]
            old = [_w(p, b"old") for p in old]
            for n in NEW if not old else ():
                os.remove(os.path.join(f, n))
            d2.jobs.clear()
            d2.save_queue()
        else:
            d2.remove(j2)
            assert (tree(f) if os.path.isdir(f) else {}) == {os.path.basename(p): b"old" for p in old}


def test_a_failed_download_of_an_earlier_version_is_cleaned_up_as_it_did(isolated):
    f = R("psx", "Orbit (USA)")
    _w(os.path.join(f, "Orbit (USA).bin.part"))
    d, j = job(NEW)
    j.state, j.parts = J.FAILED, []
    saved(d, j)
    e = d._entry(j, True)
    del e["parts"]
    d.saved_history = lambda: [e]
    d.jobs, d._history_loaded = [], False
    d._restore_history()
    d.remove(d.jobs[0])
    assert not os.path.exists(f) or not tree(f)


def test_another_programs_partial_file_is_neither_gone_on_with_nor_lost(isolated):
    f = R("psx", "Orbit (USA)")
    cue, theirs = _w(os.path.join(f, "Orbit (USA).cue"), b"old"), _w(os.path.join(f, "Orbit (USA).bin.part"), b"someone else's")
    d, j = job(NEW, replace=[cue], cut="Orbit (USA).bin")
    with pytest.raises(rommlib.NetError):
        d._process(j)
    d.cut = None
    d._process(j)
    assert tree(f) == dict(NEW, **{"Orbit (USA).bin.part": b"someone else's"}) and open(theirs, "rb").read() and not j.parts


def test_a_waiting_file_left_behind_is_offered_in_free_up_space(isolated):
    f = R("psx", "Orbit (USA)")
    left = [_w(os.path.join(f, n)) for n in ("romm-new-12.tmp", "romm-new-3-1.tmp.part")]
    for p in left + [_w(os.path.join(f, "romm-new-notes.tmp")), _w(os.path.join(f, "Orbit.cue"))]:
        os.utime(p, (1e9, 1e9))
    assert sorted(x["path"] for x in rommlib.find_leftovers()) == sorted(left)


def test_a_track_no_confirm_named_stays_and_check_games_names_them(isolated, rb):
    """Check games matched the game by title: its confirm named the sheet alone, and the track went with it."""
    from rbui.screens.check import AuditScreen
    cue = _w(R("psx", "Old.cue"), b'FILE "old.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
    b = _w(R("psx", "old.bin"), b"old")
    d, j = job(NEW)
    scr = AuditScreen.__new__(AuditScreen)
    scr.app, scr.findings = types.SimpleNamespace(library=d.library), None
    assert scr.replaced({"rom": j.rom, "system": "psx", "path": cue, "via": "name", "problem": "x"}) == sorted([cue, b])
    d, j = job(NEW, replace=[cue])
    d._post(j, d._process(j))
    assert j.state == J.DONE and not os.path.exists(cue) and open(b, "rb").read() == b"old"


def test_the_apps_own_game_stopped_and_cancelled_at_any_file_keeps_what_was_there(isolated):
    f, new = R("psx", "Orbit (USA)"), dict(NEW, **{"x.bin": b"x" * 300})
    for cut in new:
        d, j = job(new)
        d._post(j, d._process(j))
        _w(os.path.join(f, "note.txt"), b"mine")
        os.remove(os.path.join(f, cut))
        d2, j2 = job(new, cut=cut, library=d.library)
        with pytest.raises(rommlib.NetError):
            d2._process(j2)
        d2._drop_parts(j2)
        assert sorted(tree(f)) == sorted([n for n in new if n != cut] + ["note.txt"])
        d3, j3 = job(new, library=d.library)
        d3._post(j3, d3._process(j3))
        assert j3.state == J.DONE and set(new) <= set(tree(f))


# ---- the second look: what was mixed up between what the user confirmed, what the app recorded and what the job made

def zipped(replace=(), library=None, name="Orbit (USA)", rid=7, group=None):
    """(downloader, job) of RomM's zipped psx game."""
    data = _zip(name)
    d, j = job({name + ".zip": data}, replace=replace, library=library)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = [{"name": i.filename, "size": i.file_size, "crc_hash": "%08x" % i.CRC} for i in z.infolist()]
    j.rom.update(fs_name=name + ".zip", full_path="roms/psx/%s.zip" % name, has_multiple_files=False)
    j.rom["files"][0].update(full_path="roms/psx/%s.zip" % name, sha1_hash=None, archive_members=members)
    j.rom["id"], j.group = rid, group
    d.api.s.get = lambda url, **k: (d.asked.append(url), Reply(data, False))[1]
    d.es = {"psx": {".cue", ".chd", ".m3u"}}
    return d, j


@pytest.mark.parametrize("state", [J.PAUSED, J.FAILED])
@pytest.mark.parametrize("chd", [False, True])
def test_the_apps_own_game_downloaded_again_and_closed_while_it_unpacks_goes_on(isolated, chd, state):
    """The app's own copy was saved as what the user confirmed, with no pin: refused after a restart, each time."""
    d, j = zipped()
    if chd:
        d.library.mark(j.rom, "psx", [_w(R("psx", "Orbit (USA).chd"))])
    else:
        d._post(j, d._process(j))
    d, j = zipped()
    post = d._process(j)
    j.pause = True
    j.cancel.set()
    with pytest.raises(rommlib.Cancelled):
        d._post(j, post)
    assert not j.replace
    j.state, j.user_paused = state, state == J.PAUSED
    saved(d, j)
    d2, _ = zipped()
    d2.persist, d2.hold, d2.hold_why = True, True, ""
    d2.resume()
    j2 = d2.jobs[0]
    j2.requeue()
    d2._post(j2, d2._process(j2))
    assert j2.state == J.DONE and not j2.warn and not d2.asked
    assert sorted(tree(R("psx"))) == ["Orbit (USA)/Orbit (USA).bin", "Orbit (USA)/Orbit (USA).cue"]


def test_a_file_put_where_the_apps_own_copy_was_stays_through_a_restart_and_retry(isolated):
    d, j = zipped()
    chd = _w(R("psx", "Orbit (USA).chd"), b"the app's")
    d.library.mark(j.rom, "psx", [chd])
    post = d._process(j)
    d._extract = lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device"))
    with pytest.raises(OSError):
        d._post(j, post)
    j.state = J.FAILED
    saved(d, j)
    os.remove(chd)
    _w(chd, b"theirs")
    d2, _ = zipped()
    d2.persist, d2.hold, d2.hold_why = True, True, ""
    d2.resume()
    j2 = d2.jobs[0]
    j2.requeue()
    try:
        d2._post(j2, d2._process(j2))
    except rommlib.RommError:
        pass
    assert open(chd, "rb").read() == b"theirs"


@pytest.mark.parametrize("restart", [False, True])
def test_a_copy_put_there_by_hand_after_a_failed_download_stays(isolated, restart):
    f = R("psx", "Orbit (USA)")
    for then in ("remove", "retry"):
        d, j = job(NEW, cut="Orbit (USA).bin")
        with pytest.raises(rommlib.NetError):
            d._process(j)
        j.state = J.FAILED
        saved(d, j)
        os.remove(os.path.join(f, "Orbit (USA).cue"))
        by_hand = {n: b"by hand " + n.encode() for n in NEW}
        for n, b in by_hand.items():
            _w(os.path.join(f, n), b)
        if restart:
            d, j = restarted(NEW)
        d.hold, d.hold_why, d.cut = True, "", None
        if then == "remove":
            d.remove(j)
        else:
            j.requeue()
            with pytest.raises(rommlib.RommError, match="already on the box"):
                d._process(j)
        assert {n: b for n, b in tree(f).items() if n in NEW} == by_hand
        d.jobs.clear()
        d.save_queue()
        for n in tree(f):
            os.remove(os.path.join(f, n))


def test_get_the_newer_one_of_the_apps_own_folder_game_keeps_a_changed_save(isolated):
    """Compare names the record's folder: that never meant the player's save in it."""
    f = R("dos", "Orbit.pc")
    d, j = job({"GAME.EXE": b"exe1", "SAVE.DAT": b"empty"}, "Orbit.pc", "dos")
    d._post(j, d._process(j))
    _w(os.path.join(f, "SAVE.DAT"), b"my 40 hours")
    d2, j2 = job({"GAME.EXE": b"exe2!", "SAVE.DAT": b"empty"}, "Orbit.pc", "dos", replace=d.library.snapshot()["7"]["paths"], library=d.library)
    d2._post(j2, d2._process(j2))
    assert tree(f) == {"GAME.EXE": b"exe2!", "SAVE.DAT": b"my 40 hours"} and "SAVE.DAT isn't RomM's copy" in j2.message
    _w(os.path.join(f, "SAVE.DAT"), b"played on")
    d3, j3 = job({"GAME.EXE": b"exe2!", "SAVE.DAT": b"empty"}, "Orbit.pc", "dos", replace=[f, os.path.join(f, "SAVE.DAT")], library=d.library)
    d3._process(j3)                                       # (named itself: that one it was told to replace)
    assert tree(f)["SAVE.DAT"] == b"empty"


def test_a_paused_downloads_waiting_files_arent_offered_in_free_up_space(isolated):
    new = {"GAME.EXE": b"exe", "A.DAT": b"a" * 200, "B.DAT": b"b" * 200}
    d, j = job(new, "Orbit", "dos")
    d.es = {"dos": {".pc"}}
    d._post(j, d._process(j))
    f = R("dos", "Orbit.pc")
    d2, j2 = job(new, "Orbit", "dos", replace=[_w(os.path.join(f, n)) for n in ("A.DAT", "B.DAT")], cut="B.DAT", library=d.library)
    d2.es = d.es
    with pytest.raises(rommlib.NetError):
        d2._process(j2)
    waiting = [n for n in os.listdir(f) if n.startswith("romm-new-")]
    for n in os.listdir(f):
        os.utime(os.path.join(f, n), (1e9, 1e9))
    assert len(waiting) == 2 and not rommlib.find_leftovers([(j2.rom, "dos")])
    assert len(rommlib.find_leftovers()) == 2


def test_many_files_are_few_saves_of_the_queue(isolated):
    new = {"d%d/f%d.dat" % (i % 9, i): b"%d" % i for i in range(300)}
    d, j = job(new, "Orbit.pc", "windows")
    d._post(j, d._process(j))
    d2, j2 = job({n: b + b"!" for n, b in new.items()}, "Orbit.pc", "windows", library=d.library)
    saves = []
    d2.save_queue = lambda *a, **k: saves.append(1)
    d2._process(j2)
    assert len(d2.asked) == 300 and len(saves) < 40


def test_a_disc_of_a_compressed_set_downloaded_again_takes_the_place_of_its_chd(isolated):
    g, lib = {"id": "g", "base": "Orbit (USA)", "rom_ids": [1, 2], "title": "Orbit"}, None
    for i in (1, 2):
        d, j = zipped(library=lib, name="Orbit (USA) (Disc %d)" % i, rid=i, group=g)
        lib = d.library
        lib.mark(j.rom, "psx", [_w(R("psx", "Orbit (USA) (Disc %d).chd" % i))], group=g)
    d._finish_group(g, "psx")
    d, j = zipped(library=lib, name="Orbit (USA) (Disc 1)", rid=1, group=g)
    d._post(j, d._process(j))
    d._finish_group(g, "psx")
    assert j.state == J.DONE and [n for n in sorted(os.listdir(R("psx"))) if n.endswith(".chd")] == ["Orbit (USA) (Disc 2).chd"]


@pytest.mark.parametrize("restart", [False, True])
def test_a_changed_save_stays_when_the_update_is_cut_short_and_goes_on(isolated, restart):
    f = R("dos", "Orbit.pc")
    d, j = job({"GAME.EXE": b"exe1", "SAVE.DAT": b"empty"}, "Orbit.pc", "dos")
    d._post(j, d._process(j))
    _w(os.path.join(f, "SAVE.DAT"), b"my 40 hours")
    new = {"GAME.EXE": b"exe2!", "NEW.DAT": b"n" * 200, "SAVE.DAT": b"empty"}
    d2, j2 = job(new, "Orbit.pc", "dos", replace=[f], cut="NEW.DAT", library=d.library)
    saved(d2, j2)
    with pytest.raises(rommlib.NetError):
        d2._process(j2)
    if restart:
        d2, j2 = restarted(new, name="Orbit.pc", system="dos", library=d.library)
    d2.cut, d2.asked[:] = None, []
    d2._post(j2, d2._process(j2))
    assert tree(f) == dict(new, **{"SAVE.DAT": b"my 40 hours"}) and "SAVE.DAT isn't RomM's copy" in j2.message and d2.asked == ["NEW.DAT"]


def test_check_games_mends_every_damaged_file_of_a_game_at_once(isolated, rb):
    from rbui.screens.check import AuditScreen
    f, new = R("dos", "Orbit.pc"), {"GAME.EXE": b"exe", "A.DAT": b"aaaa", "B.DAT": b"bbbb", "SAVE.DAT": b"none"}
    d, j = job(new, "Orbit.pc", "dos")
    d._post(j, d._process(j))
    for n in ("A.DAT", "B.DAT", "SAVE.DAT"):
        _w(os.path.join(f, n), b"changed")
    found = [{"rom": j.rom, "system": "dos", "path": os.path.join(f, n), "severity": s, "problem": "x"}
             for n, s in (("A.DAT", "damaged"), ("B.DAT", "damaged"), ("SAVE.DAT", "differs"))]
    scr = AuditScreen.__new__(AuditScreen)
    scr.app, scr.findings = types.SimpleNamespace(library=d.library), found
    named = scr.replaced(found[0])
    assert os.path.join(f, "B.DAT") in named and os.path.join(f, "SAVE.DAT") not in named
    d2, j2 = job(new, "Orbit.pc", "dos", replace=named, library=d.library)
    d2._post(j2, d2._process(j2))
    assert tree(f) == dict(new, **{"SAVE.DAT": b"changed"}) and j2.state == J.DONE


@pytest.mark.parametrize("hashed", [True, False])
@pytest.mark.parametrize("how", ["retry", "power cut"])
def test_a_replacement_cut_off_between_its_swaps_goes_on(isolated, monkeypatch, how, hashed):
    """PR #24: the first file is in the old one's place, the second isn't: neither copy, till it goes on."""
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old " + n.encode()) for n in NEW]
    d, j = job(NEW, replace=old, hashed=hashed)
    saved(d, j)
    real, n = os.replace, []

    def replace(a, b):
        if str(a).endswith(".tmp") and "romm-new-" in str(a):
            n.append(b)
            if len(n) == 2:
                if how == "power cut":
                    d.persist = False                     # (nothing is saved from here on)
                raise OSError(5, "Input/output error")
        return real(a, b)
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError):
        d._process(j)
    assert len(n) == 2
    if how == "power cut":
        d, j = restarted(NEW, hashed=hashed)
    d.asked[:] = []
    d._post(j, d._process(j))
    assert j.state == J.DONE and not j.warn and tree(f) == NEW and not d.asked


@pytest.mark.parametrize("when", ["before its file", "while its file downloads"])
def test_a_link_put_in_the_folder_while_it_downloads_is_never_written_through(isolated, tmp_path, when):
    """PR #24 (CWE-367): links were looked for once, before the first file."""
    f, out = R("psx", "Orbit (USA)"), tmp_path / "elsewhere"
    out.mkdir()
    (out / "more.bin").write_bytes(b"theirs")
    new = dict(NEW, **{"DATA/more.bin": b"RomM's" * 99})
    d, j = job(new)
    get, trigger = d.api.s.get, "Orbit (USA).bin" if when == "before its file" else "more.bin"

    def swapped(url, **k):
        r, real = get(url, **k), None
        if d.asked[-1].endswith(trigger):
            real = r.iter_content

            def content(n):
                for i, b in enumerate(real(n)):
                    yield b[:200]
                    at = os.path.join(f, "DATA")
                    if os.path.isdir(at):
                        os.rename(at, at + " moved")
                    os.symlink(str(out), at)
                    yield b[200:]
            r.iter_content = content
        return r
    d.api.s.get = swapped
    with pytest.raises((rommlib.RommError, OSError)):
        d._process(j)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == {"more.bin": b"theirs"}


def test_a_cancel_after_the_last_file_came_leaves_the_old_game(isolated):
    f = R("psx", "Orbit (USA)")
    old = [_w(os.path.join(f, n), b"old") for n in NEW]
    d, j = job(NEW, replace=old)
    real = d._fetch_new

    def fetch(j, url, dest, *a, **k):
        real(j, url, dest, *a, **k)
        if len(d.asked) == len(NEW):
            j.cancel.set()                                # pressed once the last one is in
        return True
    d._fetch_new = fetch
    with pytest.raises(rommlib.Cancelled):
        d._process(j)
    d._drop_parts(j)
    assert tree(f) == dict.fromkeys(NEW, b"old")


def test_romms_file_changed_between_two_tries_is_fetched(isolated):
    f, new = R("psx", "Orbit (USA)"), dict(NEW, **{"z.bin": b"z" * 200})
    d, j = job(new)
    d._post(j, d._process(j))
    os.remove(os.path.join(f, "z.bin"))
    d2, j2 = job(new, library=d.library, cut="z.bin")
    with pytest.raises(rommlib.NetError):
        d2._process(j2)                                   # (the others were found to be RomM's)
    newer = dict(new, **{"Orbit (USA).bin": b"NEW" * 99})
    d3, j3 = job(newer, library=d.library)
    j3.__dict__["_same"] = j2.__dict__["_same"]
    d3._process(j3)
    assert tree(f) == newer


def test_another_folder_at_a_confirmed_ones_path_is_never_deleted_for_it(isolated, monkeypatch):
    """On exFAT a folder's number tells nothing later: then it isn't deleted, while a download into it goes on."""
    import romm.core
    monkeypatch.setattr(romm.core, "renumbers_files", lambda p: True)
    f = R("dos", "Orbit.pc")
    _w(os.path.join(f, "GAME.EXE"), b"old")
    pins = {os.path.normpath(f): [None, 1, None]}                  # as it was numbered when it was confirmed
    d, j = job({"GAME.EXE": b"new!"}, "Orbit.pc", "dos", replace=[f])
    assert not rommlib.still_pinned(f, pins)
    with pytest.raises(rommlib.RommError):
        d.library.delete_theirs(j.rom, "dos", [f], pins=pins)
    assert os.path.exists(os.path.join(f, "GAME.EXE"))
    j.replace_pins = pins
    d._process(j)
    assert tree(f) == {"GAME.EXE": b"new!"}


def test_a_big_file_is_noted_before_it_begins_however_many_came_before(isolated, monkeypatch):
    new = {"f%d.dat" % i: b"%d" % i for i in range(40)}
    new["zbig.dat"] = b"b" * 300
    d, j = job(new, "Orbit.pc", "windows", cut="zbig.dat")
    monkeypatch.setattr(type(d), "NOTED_SIZE", 200)
    saved(d, j)
    with pytest.raises(rommlib.NetError):
        d._process(j)
    d2, j2 = restarted(new, name="Orbit.pc", system="windows")
    assert [os.path.basename(p) for p in j2.parts] == ["zbig.dat.part"] and len(j2.made) == 40
    d2.cancel_job(j2)
    assert not os.path.exists(R("windows", "Orbit.pc"))
