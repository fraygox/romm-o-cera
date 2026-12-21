"""A game whose file has left RomM's library (missing_from_fs): RomM still lists it, and a
download of it fails with "has no file to download"; the app never offers it."""
import rommlib


def _api(monkeypatch, answers):
    api = rommlib.Api("http://romm.invalid", "t")
    asked = []

    def get(path, params=None, **kw):
        asked.append((path, dict(params or {})))
        return answers(path, params or {})
    monkeypatch.setattr(api, "get", get)
    return api, asked


def test_they_stay_listed_but_are_never_queued(isolated, rb, monkeypatch):
    """Still listed (a game on the box whose RomM file went missing keeps its page, Compare and
    the rest; a RomM that scanned with its library drive away lists every game so), but a
    download says why instead of failing, and the bulk and disc-set paths skip them."""
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.platform_by_id = {1: {"id": 1, "_system": "gba", "fs_slug": "gba"}}
    gone = {"id": 5, "name": "Copper", "platform_id": 1, "fs_name": "Copper.gba", "missing_from_fs": True}
    here = {"id": 6, "name": "Kettle", "platform_id": 1, "fs_name": "Kettle.gba", "missing_from_fs": False}
    app.start_download(gone)
    assert not app.downloader.jobs and "no file for Copper" in app.toasts[-1][0]
    m = rb.modals.DownloadConfirm(app, gone)
    assert m.body == rb.modals.GONE_SAYS
    entries, _ = rb.App.set_entries(app.library, app.downloader, {"id": "g"}, [(gone, "gba"), (here, "gba")])
    assert [r["id"] for r, _, _ in entries] == [6]


def test_a_random_pick_never_lands_on_one(monkeypatch):
    picks = iter([{"id": 1, "missing_from_fs": True}, {"id": 2, "missing_from_fs": False}])
    api, _ = _api(monkeypatch, lambda p, q: next(picks))
    assert api.surprise(lambda o, n: {}, scope={"platform_ids": [1]})[0]["id"] == 2


def test_recommended_and_similar_leave_them_out(monkeypatch):
    def answers(p, q):
        if p == "/api/recommendations":
            return [{"rom": {"id": 1, "missing_from_fs": True}}, {"rom": {"id": 2}}]
        return [{"rom": {"id": 3, "missing_from_fs": True}}, {"rom": {"id": 4, "missing_from_fs": False}}]
    api, _ = _api(monkeypatch, answers)
    assert [x["rom"]["id"] for x in api.recommendations()] == [2]
    assert [r["id"] for r in api.similar(9)] == [4]


def test_a_lost_update_is_left_out_of_the_games_record(monkeypatch):
    """An update or DLC gone from RomM's disk can't be fetched: the record the app works from doesn't
    hold it, and the game is still there."""
    files = [{"id": 1, "file_name": "Copper.gba", "category": None, "missing_from_fs": False},
             {"id": 2, "file_name": "Copper [v2].bin", "category": "update", "missing_from_fs": True},
             {"id": 3, "file_name": "Copper manual.pdf", "category": "manual", "missing_from_fs": True}]
    api, _ = _api(monkeypatch, lambda path, params: {"id": 5, "files": list(files), "missing_from_fs": False})
    rom = api.rom(5)
    assert [f["id"] for f in rom["files"]] == [1, 3] and not rommlib.gone(rom)


def test_a_title_short_of_a_file_is_left_out_whole(monkeypatch):
    """A Wii U update is hundreds of files in a folder: with one of them lost, none of that title is
    offered (the rest would install as if it were whole). Another title, and a loose file, stay."""
    top = "roms/wiiu/Lorem"

    def f(i, rel, cat, lost=False):
        return {"id": i, "file_name": rel.rsplit("/", 1)[-1], "full_path": top + "/" + rel, "category": cat, "missing_from_fs": lost}
    files = [f(1, "Lorem.wua", "game"),
             f(2, "update/Lorem v80/code/app.xml", "update"), f(3, "update/Lorem v80/content/ipsum.bin", "update", True),
             f(4, "update/Lorem v80/meta/meta.xml", "update"),
             f(5, "dlc/Lorem DLC/code/app.xml", "dlc"), f(6, "dlc/Lorem DLC/meta/meta.xml", "dlc"),
             f(7, "update/Lorem v64.zip", "update"), f(8, "dlc/Extra.zip", "dlc", True),
             f(9, "dlc/packs/A/title.tmd", "dlc", True), f(10, "dlc/packs/A/00000000.app", "dlc"),      # two titles in one folder:
             f(11, "dlc/packs/B/title.tmd", "dlc"), f(12, "dlc/packs/B/content/sub/x.bin", "dlc")]      # only the short one goes
    api, _ = _api(monkeypatch, lambda path, params: {"id": 5, "full_path": top, "files": list(files), "missing_from_fs": False})
    rom = api.rom(5)
    assert [x["id"] for x in rom["files"]] == [1, 5, 6, 7, 11, 12] and not rommlib.gone(rom)
    files[:] = [f(1, "Lorem.wua", "game"), f(2, "update/code/app.xml", "update"), f(3, "update/content/a.bin", "update", True),
                f(4, "update/meta/meta.xml", "update"), f(5, "dlc/Extra.zip", "dlc")]       # the title right in update/
    assert [x["id"] for x in api.rom(5)["files"]] == [1, 5]


def test_a_game_with_a_file_of_its_own_lost_counts_as_gone(monkeypatch):
    """A track or a disc of the game itself: downloading the rest would leave it incomplete."""
    api, _ = _api(monkeypatch, lambda path, params: {"id": 5, "missing_from_fs": False, "files": [
        {"id": 1, "file_name": "Copper.cue", "category": None, "missing_from_fs": False},
        {"id": 2, "file_name": "Copper (Track 2).bin", "category": None, "missing_from_fs": True}]})
    rom = api.rom(5)
    assert rommlib.gone(rom) and len(rom["files"]) == 2


def test_a_record_with_nothing_lost_comes_back_as_it_is(monkeypatch):
    rec = {"id": 5, "files": [{"id": 1, "file_name": "Copper.gba"}]}
    api, _ = _api(monkeypatch, lambda path, params: rec)
    assert api.rom(5) is rec
