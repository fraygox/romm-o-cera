"""An update or DLC RomM loses from its disk after it was asked for: RomM's record no longer lists it
(api.present), so whoever kept only "with its update and DLC" would take what's left. The download
keeps which files it set out for and says when one is gone, and no older update comes in its place."""
import os

import rommlib
from test_pipeline import _setup, _wait


def lose(api, monkeypatch, pick):
    """From now on RomM marks the update/DLC files pick(file) is true of as missing from its disk."""
    real = api.get

    def get(path, *a, **k):
        got = real(path, *a, **k)
        roms = [got] if isinstance(got, dict) and "files" in got else \
            got.get("items") or [] if isinstance(got, dict) else []
        for rom in roms:
            for f in (rom.get("files") or []) if isinstance(rom, dict) else []:
                if str(f.get("category")).lower() in ("update", "dlc") and pick(f):
                    f["missing_from_fs"] = True
        return got
    monkeypatch.setattr(api, "get", get)


def _game(isolated, url):
    api, d, plats = _setup(isolated, url)
    d.es = {"switch": {".nsp", ".nsz", ".xci"}}
    d.hold = True                                   # queued, not started
    rom = api.roms(platform_ids=[plats["switch"]], limit=50)["items"][0]
    return api, d, api.rom(rom["id"])


def _f(fid, cat, name, **more):
    return dict({"id": fid, "file_name": name, "category": cat}, **more)


def test_what_a_download_set_out_for_and_what_is_left_of_it():
    v1, v2, a, b = _f(2, "update", "G [v1].nsp"), _f(3, "update", "G [v2].nsp"), _f(4, "dlc", "A.nsp"), _f(5, "dlc", "B.nsp")
    want = rommlib.extras_want([v2, a, b])
    assert want == [{"id": 3, "name": "G [v2].nsp", "category": "update"}, {"id": 4, "name": "A.nsp", "category": "dlc"},
                    {"id": 5, "name": "B.nsp", "category": "dlc"}]
    still = rommlib.extras_still
    assert still(want, {"files": [v1, v2, a, b]}, [v2, a, b]) == ([v2, a, b], None)
    assert still(None, {"files": [v1, a]}, [v1, a]) == ([v1, a], None)              # it set out for nothing in particular
    # the update it set out for is gone: the older one isn't taken for it, the DLC still come
    assert still(want, {"files": [v1, a, b]}, [v1, a, b]) == ([a, b], "G [v2].nsp")
    # a DLC gone: said, the rest comes
    assert still(want, {"files": [v1, v2, a]}, [v2, a]) == ([v2, a], "B.nsp")
    # a newer update came meanwhile and the one it set out for is still there: the newer one, as ever
    v3 = _f(6, "update", "G [v3].nsp")
    assert still(want, {"files": [v1, v2, v3, a, b]}, [v3, a, b]) == ([v3, a, b], None)
    # a Wii U title is many files: one entry, under its folder's name
    t = [_f(10 + i, "update", n, group="update/Title [v32]") for i, n in enumerate(("app.xml", "cos.xml"))]
    assert rommlib.extras_want(t) == [{"id": 10, "name": "Title [v32]", "category": "update"}]
    old = [_f(20, "update", "app.xml", group="update/Title [v16]")]
    assert still(rommlib.extras_want(t), {"files": old}, old) == ([], "Title [v32]")


def test_files_romm_gave_new_ids_since_are_still_the_ones_it_set_out_for():
    """RomM scanned its library again before the queued download ran and its file rows came back
    under other ids: the same names in the same categories are the same files, not lost ones."""
    v1, v2, a, b = _f(2, "update", "G [v1].nsp"), _f(3, "update", "G [v2].nsp"), _f(4, "dlc", "A.nsp"), _f(5, "dlc", "B.nsp")
    want, still = rommlib.extras_want([v2, a, b]), rommlib.extras_still
    n1, n2, na, nb = (dict(f, id=f["id"] + 100) for f in (v1, v2, a, b))
    assert still(want, {"files": [n1, n2, na, nb]}, [n2, na, nb]) == ([n2, na, nb], None)
    # one of them really gone as well: only that one is said, and the update it set out for still comes
    assert still(want, {"files": [n1, n2, na]}, [n2, na]) == ([n2, na], "B.nsp")
    # the update gone and the rest renumbered: no older update in its place, the DLC come
    assert still(want, {"files": [n1, na, nb]}, [n1, na, nb]) == ([na, nb], "G [v2].nsp")
    # the same name in another category isn't the file
    assert still(want, {"files": [n1, n2, na, dict(nb, category="update")]}, [n2, na])[1] == "B.nsp"
    # a Wii U title, known by its folder's name
    t = [_f(10 + i, "update", n, group="update/Title [v32]") for i, n in enumerate(("app.xml", "cos.xml"))]
    nt = [dict(f, id=f["id"] + 100) for f in t]
    assert still(rommlib.extras_want(t), {"files": nt}, nt + [na]) == (nt + [na], None)
    older = [_f(120, "update", "app.xml", group="update/Title [v16]")]
    assert still(rommlib.extras_want(t), {"files": older}, older) == ([], "Title [v32]")


def test_an_older_wiiu_update_listed_again_beside_a_newer_one_is_not_a_lost_one():
    """A download set out for a Wii U game's update v32. RomM scanned again: v32's files have new ids,
    and a v48 is there too, which is the one the box takes. v32 was read as lost (only v48's title was
    looked at) and v48 was dropped with it."""
    top = "roms/wiiu/Game"

    def title(first, name):
        return [dict(_f(first + i, "update", os.path.basename(n)), full_path="%s/update/%s/%s" % (top, name, n))
                for i, n in enumerate(("meta/meta.xml", "code/app.xml", "content/data.bin"))]
    old, new = title(110, "Title [v32]"), title(120, "Title [v48]")
    want = [{"id": 10, "name": "Title [v32]", "category": "update"}]
    rom = {"id": 1, "full_path": top, "files": old + new}
    files = rommlib._wiiu_files(rom, old + new)
    assert {f["group"] for f in files} == {"update/Title [v48]"}                    # the newest alone, as ever
    assert rommlib.extras_still(want, rom, files) == (files, None)
    # really gone: said, and no other update in its place
    gone = {"id": 1, "full_path": top, "files": new}
    assert rommlib.extras_still(want, gone, rommlib._wiiu_files(gone, new)) == ([], "Title [v32]")


def test_a_queued_download_never_takes_an_older_update_for_the_one_romm_lost(isolated, fast_mock_url, monkeypatch):
    api, d, rom = _game(isolated, fast_mock_url)
    newest = rommlib.romm_extra_files(rom, "switch")[0]
    assert newest["category"] == "update" and len([f for f in rom["files"] if f.get("category") == "update"]) > 1
    j = d.enqueue(dict(rom, _extras=True), "switch")
    assert j.rom["_extras_want"][0] == {"id": newest["id"], "name": newest["file_name"], "category": "update"}
    assert rommlib.Downloader.saved_queue()[0]["rom"]["_extras_want"] == j.rom["_extras_want"]     # kept over a restart
    lose(api, monkeypatch, lambda f: f["id"] == newest["id"])
    assert rommlib.romm_extra_files(api.rom(rom["id"]), "switch")[0]["id"] != newest["id"]         # RomM now offers the older
    d.release_all()
    _wait([j], 60)
    assert j.state == "Done", j.message
    assert "RomM has no file for %s any more" % newest["file_name"] in j.message and j.warn
    ex = os.path.dirname(rommlib.extras_folder(rom, "update"))
    assert not os.path.isdir(os.path.join(ex, "update")) or os.listdir(os.path.join(ex, "update")) == []
    assert len(os.listdir(os.path.join(ex, "dlc"))) == 2                                           # the DLC came all the same


def test_only_its_update_and_dlc_fails_plainly_when_all_it_set_out_for_is_lost(isolated, fast_mock_url, monkeypatch):
    api, d, rom = _game(isolated, fast_mock_url)
    files = rommlib.romm_extra_files(rom, "switch")
    j = d.enqueue(dict(rom, _extras="only"), "switch")
    lose(api, monkeypatch, lambda f: f["id"] in {x["id"] for x in files})
    d.release_all()
    _wait([j], 60)
    assert j.state == "Failed" and "RomM has no file for %s any more" % files[0]["file_name"] in j.message
    assert rommlib.extras_here(rom) == []
    # Retry in Activity is the same ask again: still no older update in the lost one's place, a restart later too
    assert j.rom["_extras_want"] and rommlib.Downloader.saved_history()[-1]["rom"]["_extras_want"] == j.rom["_extras_want"]
    d.resume_job(j)
    _wait([j], 60)
    assert j.state == "Failed" and "RomM has no file for %s any more" % files[0]["file_name"] in j.message
    assert rommlib.extras_here(rom) == []
    # asked for again, it's a new ask: what RomM has now
    j = d.enqueue(dict(api.rom(rom["id"]), _extras="only"), "switch")
    _wait([j], 60)
    assert j.state == "Done" and len(rommlib.extras_here(rom)) == 1, j.message


def test_one_lost_before_it_was_asked_for_is_no_warning(isolated, fast_mock_url, monkeypatch):
    api, d, rom = _game(isolated, fast_mock_url)
    newest = rommlib.romm_extra_files(rom, "switch")[0]
    lose(api, monkeypatch, lambda f: f["id"] == newest["id"])
    j = d.enqueue(dict(api.rom(rom["id"]), _extras=True), "switch")
    d.release_all()
    _wait([j], 60)
    assert j.state == "Done" and not j.warn, j.message
    assert len(rommlib.extras_here(rom)) == 3                                                      # the update RomM still has


def test_one_queued_from_a_list_keeps_to_what_its_first_run_found(isolated, fast_mock_url, monkeypatch):
    """A record without its files (a list's) names none when it's queued: the job notes them when it
    first runs, and a resume after RomM lost one keeps to them."""
    api, d, rom = _game(isolated, fast_mock_url)
    newest = rommlib.romm_extra_files(rom, "switch")[0]
    j = d.enqueue(dict({k: v for k, v in rom.items() if k != "files"}, _extras="only"), "switch")
    assert "_extras_want" not in j.rom
    real = d._fetch

    def fetch(job, url, dest, size, record=None):                   # paused as its first file starts
        job.pause = True
        job.cancel.set()
        raise rommlib.Cancelled()
    monkeypatch.setattr(d, "_fetch", fetch)
    d.release_all()
    _wait([j], 60)
    assert j.state == "Paused" and j.rom["_extras_want"][0]["id"] == newest["id"]
    monkeypatch.setattr(d, "_fetch", real)
    lose(api, monkeypatch, lambda f: f["id"] == newest["id"])
    d.release_all()
    _wait([j], 60)
    assert j.state == "Done" and "RomM has no file for %s any more" % newest["file_name"] in j.message
    assert [os.path.basename(os.path.dirname(p)) for p in rommlib.extras_here(rom)] == ["dlc", "dlc"]
