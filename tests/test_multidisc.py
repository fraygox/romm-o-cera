"""Multi-disc sets, checksums/retries, queue control and the box audit —
against tools/mock_romm.py's fixtures (Lorem Odyssey, Ipsum Saga, Corrupt /
Flaky Cart) and on a temp roms tree."""
import json
import os
import stat
import sys
import time
import zipfile

import pytest

import rommlib
import rb_finalize
from conftest import whole_chd

PSX_ES = {"psx": {".cue", ".chd", ".m3u", ".pbp"}, "gba": {".gba", ".zip"}}


def _unsettled(j):
    """Done, but the worker hasn't run its after-job step yet (_settled: a disc
    set's .m3u is written there, just after the last disc turns Done)."""
    return j.state == rommlib.Job.DONE and getattr(j, "_test_dl", False) \
        and getattr(j, "_test_settled_as", None) != rommlib.Job.DONE


def _wait(jobs, timeout=120):
    t0 = time.time()
    while any(j.active or _unsettled(j) for j in jobs):
        if time.time() - t0 > timeout:
            pytest.fail("downloads did not finish: %s" % [(j.label, j.state, j.message) for j in jobs])
        time.sleep(0.05)


def _setup(mock_url, es=PSX_ES):
    cfg = dict(rommlib.DEFAULT_CONFIG, url=mock_url, token="demo")
    api = rommlib.Api.from_config(cfg)
    d = rommlib.Downloader(api, rommlib.Library(), cfg)
    d.es = es
    # let _wait see when a Done job's _settled step has finished too (a paused
    # job settles as Paused; resumed and Done, it must settle again)
    real_settled, real_enqueue, real_many = d._settled, d.enqueue, d.enqueue_many

    def settled(j):
        try:
            real_settled(j)
        finally:
            j._test_settled_as = j.state

    def enqueue(*a, **k):
        j = real_enqueue(*a, **k)
        j._test_dl = True
        return j

    def enqueue_many(*a, **k):                 # a set's discs (App.queue_set) come in this way
        jobs = real_many(*a, **k)
        for j in jobs:
            j._test_dl = True
        return jobs
    d._settled, d.enqueue, d.enqueue_many = settled, enqueue, enqueue_many
    return api, d


def _rom(api, stem):
    title = rommlib.strip_tags(stem)
    for r in api.roms(search=title, limit=250)["items"]:
        if r["fs_name_no_ext"] == stem:
            return r
    raise KeyError(stem)


# ------------------------------------------------------------ naming

@pytest.mark.parametrize("name,expected", [
    ("Fugiat Fantasy VII (USA) (Disc 1)", ("Fugiat Fantasy VII (USA)", 1)),
    ("Game (Europe) (Disc 2 of 3) (Rev 1)", ("Game (Europe) (Rev 1)", 2)),
    ("Riven (USA) (Disc 05)", ("Riven (USA)", 5)),
    ("Enemy Zero (Japan) (Disc 0)", ("Enemy Zero (Japan)", 0)),
    ("Policenauts (Japan) (Disk B)", ("Policenauts (Japan)", 2)),
    ("Ipsum Gear Solid (USA) (CD 1)", ("Ipsum Gear Solid (USA)", 1)),
    ("Discworld (Europe)", None),
    ("Disc Jockey (USA)", None),
])
def test_disc_info(name, expected):
    assert rommlib.disc_info(name) == expected


def test_strip_tags():
    assert rommlib.strip_tags("Lorem Odyssey (USA) (Disc 1) [!]") == "lorem odyssey"


# ------------------------------------------------------------ finding a set

def test_find_disc_set_full_and_style(isolated, mock_url):
    api = rommlib.Api(mock_url, "demo")
    d1 = _rom(api, "Lorem Odyssey (USA) (Disc 1)")
    discs, missing = rommlib.find_disc_set(api, d1)
    assert [r["fs_name_no_ext"] for _, r in discs] == [
        "Lorem Odyssey (USA) (Disc 1)", "Lorem Odyssey (USA) (Disc 2)", "Lorem Odyssey (USA) (Disc 3)"]
    assert missing == []
    # RomM failing on one disc doesn't take the discs it gave before along (its search and its list both missing them)
    one, by_id, some = api.rom, api.roms_by_id, []
    d3 = _rom(api, "Lorem Odyssey (USA) (Disc 3)")["id"]
    api.rom_batch = lambda ids, files=True: None
    api.roms = lambda **kw: {"items": []}
    api.roms_by_id = lambda ids, **kw: some.append(kw) or by_id(ids, **kw)

    def flaky(i):
        if i == d3:
            raise rommlib.RommError("RomM error HTTP 500")
        return one(i)
    api.rom = flaky
    old, rommlib._named_alike = rommlib._named_alike, lambda api, rom: []
    try:
        discs, missing = rommlib.find_disc_set(api, d1)
    finally:
        rommlib._named_alike = old
    assert [n for n, _ in discs] == [1, 2] and missing == [] and some == [{"some": True}]
    api = rommlib.Api(mock_url, "demo")
    # the "Disc 01" copy prefers its own style, borrows disc 3 from the other
    d01 = _rom(api, "Lorem Odyssey (USA) (Disc 01)")
    discs, missing = rommlib.find_disc_set(api, d01)
    assert [r["fs_name_no_ext"] for _, r in discs] == [
        "Lorem Odyssey (USA) (Disc 01)", "Lorem Odyssey (USA) (Disc 02)", "Lorem Odyssey (USA) (Disc 3)"]
    # another region is never mixed in, though RomM calls it a sibling
    eu = _rom(api, "Lorem Odyssey (Europe) (Disc 2)")
    discs, _ = rommlib.find_disc_set(api, eu)
    assert [n for n, _ in discs] == [1, 2] and all("(Europe)" in r["fs_name_no_ext"] for _, r in discs)


def test_find_disc_set_incomplete_and_not_a_disc(isolated, mock_url):
    api = rommlib.Api(mock_url, "demo")
    discs, missing = rommlib.find_disc_set(api, _rom(api, "Ipsum Saga (Japan) (Disc 3)"))
    assert [n for n, _ in discs] == [1, 3] and missing == [2]
    assert rommlib.find_disc_set(api, _rom(api, "Flaky Cart (USA)")) == (None, None)


def test_disc_group():
    discs = [(1, {"id": 5, "fs_name_no_ext": "Lorem Odyssey (USA) (Disc 1)"}),
             (2, {"id": 6, "fs_name_no_ext": "Lorem Odyssey (USA) (Disc 2)"})]
    g = rommlib.disc_group("ps1", discs)
    assert g == {"id": "ps1:lorem odyssey (usa)", "base": "Lorem Odyssey (USA)",
                 "title": "Lorem Odyssey", "rom_ids": [5, 6]}


# ------------------------------------------------------------ end to end

def _fake_chdman(tmp_path, monkeypatch):
    """A chdman stand-in on PATH: 'converts' by writing a small marker file."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "chdman"
    exe.write_text("#!%s\nimport sys\na = sys.argv[1:]\n"
                   "if a[0] != 'verify':\n"
                   "    open(a[a.index('-o') + 1], 'w').write('CHD of ' + a[a.index('-i') + 1])\n" % sys.executable)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", "%s:%s" % (bindir, os.environ["PATH"]))


def test_multi_disc_download_m3u_gamelist_and_chd(isolated, mock_url, tmp_path, monkeypatch, fake_es):
    """Download a 3-disc set as one: every disc verified, one .m3u, discs
    hidden in ES and the playlist carrying the metadata; then the CHD worker
    converts the discs and everything (m3u, installed.json, gamelist) follows."""
    api, d = _setup(mock_url)
    d1 = _rom(api, "Lorem Odyssey (USA) (Disc 1)")
    discs, missing = rommlib.find_disc_set(api, d1)
    group = rommlib.disc_group("ps1", discs, "Lorem Odyssey")
    jobs = [d.enqueue(r, "psx", group) for _, r in discs]
    _wait(jobs)
    assert [j.state for j in jobs] == ["Done"] * 3, [j.message for j in jobs]
    assert all(j.verified for j in jobs) and "checksum OK" in jobs[0].message
    assert [j.label for j in jobs] == ["Lorem Odyssey (Disc %d)" % n for n in (1, 2, 3)]
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    m3u = os.path.join(sysdir, "Lorem Odyssey (USA).m3u")
    lines = open(m3u).read().split()
    assert open(m3u).read().splitlines() == [
        "Lorem Odyssey (USA) (Disc %d)/Lorem Odyssey (USA) (Disc %d).cue" % (n, n) for n in (1, 2, 3)]
    assert lines
    inst = rommlib.read_installed()
    recs = [inst[str(r["id"])] for _, r in discs]
    assert all(rec["group"]["id"] == group["id"] and m3u in rec["paths"] for rec in recs)
    # gamelist hand-off: 3 disc entries, then hide + the playlist's own entry
    q = [json.loads(l) for l in open(rommlib.GAMELIST_QUEUE)]
    hide = [e for e in q if "hide" in e and "rename" not in e]
    assert len(hide) == 1 and len(hide[0]["hide"]) == 3
    meta = [e for e in q if e.get("paths") == [m3u]]
    assert len(meta) == 1 and meta[0]["name"] == "Lorem Odyssey" and meta[0]["desc"]
    # idempotent: finishing again changes nothing
    assert d._finish_group(group, "psx") == m3u
    assert len([json.loads(l) for l in open(rommlib.GAMELIST_QUEUE)]) == len(q)

    # --- the CHD worker converts each disc (fake chdman) ---
    _fake_chdman(tmp_path, monkeypatch)
    import rb_chd
    monkeypatch.setattr(rb_chd, "running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_busy", lambda app_busy=False, get=None: "")   # nothing busy in ES
    tasks = sorted(os.listdir(rommlib.CHD_QUEUE_DIR))
    assert len(tasks) == 3
    for t in tasks:
        assert rb_chd.convert(json.load(open(os.path.join(rommlib.CHD_QUEUE_DIR, t))))
    assert open(m3u).read().splitlines() == ["Lorem Odyssey (USA) (Disc %d).chd" % n for n in (1, 2, 3)]
    assert sorted(os.listdir(sysdir)) == ["Lorem Odyssey (USA) (Disc %d).chd" % n for n in (1, 2, 3)] + \
        ["Lorem Odyssey (USA).m3u"]
    inst = rommlib.read_installed()
    for n, (_, r) in enumerate(discs, 1):
        assert inst[str(r["id"])]["paths"] == [
            os.path.join(sysdir, "Lorem Odyssey (USA) (Disc %d).chd" % n), m3u]
    assert d._finish_group(group, "psx") == m3u            # still consistent

    # --- the whole batch handed to ES: one visible entry, discs hidden ---
    entries = [json.loads(l) for l in open(rommlib.GAMELIST_QUEUE)]
    es = fake_es(PSX_ES)
    assert rb_finalize.process(entries, None, PSX_ES) == []
    es.save()                                    # ES's own save keeps it all
    es.reload()
    shown = sorted(os.path.basename(p) for p, md in es.mem["psx"].items() if md.get("hidden") != "true")
    hidden = sorted(os.path.basename(p) for p, md in es.mem["psx"].items() if md.get("hidden") == "true")
    assert shown == ["Lorem Odyssey (USA).m3u"]
    assert hidden == ["Lorem Odyssey (USA) (Disc %d).chd" % n for n in (1, 2, 3)]
    pl = es.game("psx", "Lorem Odyssey (USA).m3u")
    assert pl["name"] == "Lorem Odyssey" and pl["desc"]

    # --- deleting the set removes discs + playlist, keeps nothing behind ---
    lib = rommlib.Library()
    assert lib.group_for(discs[0][1]["id"])["id"] == group["id"]
    paths, freed = lib.uninstall_group(group, "psx")
    assert freed > 0 and sorted(n for n in os.listdir(sysdir) if n != "images") == ["gamelist.xml"]
    assert not any(str(r["id"]) in rommlib.read_installed() for _, r in discs)


def test_chd_before_set_finishes(isolated, mock_url, tmp_path, monkeypatch):
    """Disc 1 is converted to CHD while disc 2 is still downloading: the
    playlist must point at the CHD, not the deleted cue."""
    api, d = _setup(mock_url)
    discs, _ = rommlib.find_disc_set(api, _rom(api, "Lorem Odyssey (Europe) (Disc 1)"))
    group = rommlib.disc_group("ps1", discs, "Lorem Odyssey")
    d.hold_all()
    j1, j2 = d.enqueue(discs[0][1], "psx", group), d.enqueue(discs[1][1], "psx", group)
    d.pause_job(j2)
    d.release_all()                    # (resumes paused jobs too) ...
    d.pause_job(j2)                    # ... so pause disc 2 again
    _wait([j1])
    assert j1.state == "Done" and j2.state == "Paused"
    _fake_chdman(tmp_path, monkeypatch)
    import rb_chd
    monkeypatch.setattr(rb_chd, "running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_busy", lambda app_busy=False, get=None: "")   # nothing busy in ES
    t = os.listdir(rommlib.CHD_QUEUE_DIR)[0]
    assert rb_chd.convert(json.load(open(os.path.join(rommlib.CHD_QUEUE_DIR, t))))
    os.remove(os.path.join(rommlib.CHD_QUEUE_DIR, t))
    d.resume_job(j2)
    _wait([j2])
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    assert open(os.path.join(sysdir, "Lorem Odyssey (Europe).m3u")).read().splitlines() == [
        "Lorem Odyssey (Europe) (Disc 1).chd", "Lorem Odyssey (Europe) (Disc 2)/Lorem Odyssey (Europe) (Disc 2).cue"]


def test_set_adopts_discs_already_on_the_box(isolated, mock_url, rb):
    """Disc 1 was copied over earlier (not by the app): "download all" only
    fetches the rest, and the playlist includes the copy already there."""
    api, d = _setup(mock_url)
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(sysdir)
    pre = os.path.join(sysdir, "Lorem Odyssey (USA) (Disc 1).chd")
    open(pre, "wb").write(b"old copy")
    discs, _ = rommlib.find_disc_set(api, _rom(api, "Lorem Odyssey (USA) (Disc 1)"))
    group = rommlib.disc_group("ps1", discs, "Lorem Odyssey")

    class FakeApp:                       # just what App.queue_set needs
        library, downloader = d.library, d
        bg = staticmethod(lambda fn, done=None, err=None: done(fn()) if done else fn())
        toast = staticmethod(lambda *a, **k: None)
    n = rb.App.queue_set(FakeApp, group, [(r, "psx") for _, r in discs], "psx")
    assert n == 2
    _wait(list(d.jobs))
    lines = open(os.path.join(sysdir, "Lorem Odyssey (USA).m3u")).read().splitlines()
    assert lines[0] == "Lorem Odyssey (USA) (Disc 1).chd" and len(lines) == 3
    assert open(pre, "rb").read() == b"old copy"           # not downloaded again


def test_system_without_m3u_keeps_discs_separate(isolated, mock_url):
    api, d = _setup(mock_url, es={"psx": {".cue", ".chd"}})
    discs, _ = rommlib.find_disc_set(api, _rom(api, "Ipsum Saga (Japan) (Disc 1)"))
    group = rommlib.disc_group("ps1", discs)
    _wait([d.enqueue(r, "psx", group) for _, r in discs])
    assert not [n for n in os.listdir(os.path.join(rommlib.ROMS_ROOT, "psx")) if n.endswith(".m3u")]


def test_foreign_m3u_is_never_overwritten(isolated, mock_url):
    api, d = _setup(mock_url)
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(sysdir)
    mine = os.path.join(sysdir, "Ipsum Saga (Japan).m3u")
    open(mine, "w").write("somewhere/else.cue\n")
    discs, _ = rommlib.find_disc_set(api, _rom(api, "Ipsum Saga (Japan) (Disc 1)"))
    _wait([d.enqueue(r, "psx", rommlib.disc_group("ps1", discs)) for _, r in discs])
    assert open(mine).read() == "somewhere/else.cue\n"


# ------------------------------------------------------------ variants

def test_variants(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(sysdir)
    for n in ("Lorem Odyssey (Europe) (Disc 1).chd", "Lorem Odyssey (USA) (Disc 2).chd",
              "Lorem Odyssey (USA).m3u", "Lorem Odyssey II (USA).chd", "gamelist.xml"):
        open(os.path.join(sysdir, n), "w").close()
    lib = rommlib.Library()
    rom = {"id": 1, "fs_name": "Lorem Odyssey (USA) (Disc 1).zip", "fs_name_no_ext": "Lorem Odyssey (USA) (Disc 1)"}
    assert lib.variants(rom, "psx") == ["Lorem Odyssey (Europe) (Disc 1).chd"]
    cart = {"id": 2, "fs_name": "Game (USA).zip", "fs_name_no_ext": "Game (USA)"}
    os.makedirs(os.path.join(rommlib.ROMS_ROOT, "snes"))
    for n in ("Game (Europe).zip", "Game (USA).zip", "Game (Japan) (Rev 1).sfc"):
        open(os.path.join(rommlib.ROMS_ROOT, "snes", n), "w").close()
    assert lib.variants(cart, "snes") == ["Game (Europe).zip", "Game (Japan) (Rev 1).sfc"]


# ------------------------------------------------------------ checksums + retries

def test_corrupt_download_fails_after_one_retry(isolated, mock_url, monkeypatch):
    monkeypatch.setattr(rommlib, "RETRY_DELAYS", (0.1, 0.1, 0.1))
    api, d = _setup(mock_url)
    j = d.enqueue(_rom(api, "Corrupt Cart (USA)"), "gba")
    _wait([j])
    assert j.state == "Failed" and "match RomM" in j.message and j.attempts == 2
    assert os.listdir(os.path.join(rommlib.ROMS_ROOT, "gba")) == []     # nothing damaged left behind


def test_flaky_server_is_retried(isolated, mock_url, monkeypatch):
    monkeypatch.setattr(rommlib, "RETRY_DELAYS", (0.1, 0.1, 0.1))
    api, d = _setup(mock_url)
    j = d.enqueue(_rom(api, "Flaky Cart (USA)"), "gba")
    _wait([j])
    # the session itself tries the 503s again (net.py), so the job may not need to
    assert j.state == "Done" and j.verified and j.attempts <= 2, (j.state, j.message, j.attempts)


def test_file_hash_ok(tmp_path):
    import hashlib
    import zlib
    p = tmp_path / "f"
    p.write_bytes(b"hello")
    assert rommlib.file_hash_ok(str(p), {"sha1_hash": hashlib.sha1(b"hello").hexdigest()}) == (True, "sha1")
    assert rommlib.file_hash_ok(str(p), {"md5_hash": "0" * 32}) == (False, "md5")
    assert rommlib.file_hash_ok(str(p), {"crc_hash": "%x" % zlib.crc32(b"hello")}) == (True, "crc")
    assert rommlib.file_hash_ok(str(p), {}) == (None, None)


def test_zip_checked_by_contents_like_romm(tmp_path):
    """RomM's file-level hashes of a zip describe its contents, so a zip is
    judged by its members (CRC + size) and testzip, never the zip's own hash."""
    import hashlib
    import zlib
    a, b = b"A" * 5000, bytes(range(256)) * 40
    zp = tmp_path / "Game (USA).zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Game (USA).gba", a)
        z.writestr("sub/Extra.bin", b)

    def mem(name, data, **kw):
        return dict({"name": name, "size": len(data), "crc_hash": "%08x" % zlib.crc32(data)}, **kw)
    rec = {"file_name": "Game (USA).zip", "sha1_hash": hashlib.sha1(a).hexdigest(),
           "archive_members": [mem("Game (USA).gba", a), mem("sub/Extra.bin", b)]}
    assert rommlib.file_hash_ok(str(zp), rec) == (True, "zip")
    # names matched case-insensitively, or by base name
    rec2 = dict(rec, archive_members=[mem("GAME (USA).GBA", a), mem("Extra.bin", b)])
    assert rommlib.file_hash_ok(str(zp), rec2) == (True, "zip")
    for bad in ([mem("Game (USA).gba", a, crc_hash="deadbeef")],
                [mem("Game (USA).gba", a, size=1)],
                [mem("Missing.gba", a)]):
        assert rommlib.file_hash_ok(str(zp), dict(rec, archive_members=bad)) == (False, "zip")
    # no member list: RomM can't vouch for it (its sha1 is not the zip's)
    assert rommlib.file_hash_ok(str(zp), {"file_name": "x.zip", "sha1_hash": "0" * 40}) == (None, None)
    # damaged data inside an intact-looking zip fails testzip
    zs = tmp_path / "stored.zip"
    with zipfile.ZipFile(zs, "w", zipfile.ZIP_STORED) as z:
        z.writestr("Game (USA).gba", a)
    raw = bytearray(zs.read_bytes())
    raw[raw.find(b"AAAA") + 10] ^= 0xFF
    zs.write_bytes(bytes(raw))
    assert rommlib.file_hash_ok(str(zs), dict(rec, archive_members=[mem("Game (USA).gba", a)])) == (False, "zip")
    # truncated
    zt = tmp_path / "cut.zip"
    zt.write_bytes(zp.read_bytes()[:len(zp.read_bytes()) // 2])
    assert rommlib.file_hash_ok(str(zt), rec) == (False, "zip")
    # other archives RomM hashes by content: size only
    sz = tmp_path / "Game.7z"
    sz.write_bytes(b"7z..")
    assert rommlib.file_hash_ok(str(sz), {"sha1_hash": "0" * 40}) == (None, None)


# ------------------------------------------------------------ queue control

def _carts(n):
    return [{"id": 9000 + i, "name": "Cart %d" % i, "fs_name": "Cart %d.zip" % i,
             "fs_name_no_ext": "Cart %d" % i, "fs_size_bytes": 10} for i in range(n)]


def test_queue_reorder_pause_and_persist(isolated):
    cfg = dict(rommlib.DEFAULT_CONFIG, url="http://127.0.0.1:9", token="x")
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    d.hold_all()                                   # the worker starts nothing
    a, b, c = (d.enqueue(r, "gba") for r in _carts(3))
    d.move(c, "top")
    assert [j.name for j in d.jobs] == ["Cart 2", "Cart 0", "Cart 1"]
    d.move(a, "up")
    d.move(c, "down")
    assert [j.name for j in d.jobs] == ["Cart 0", "Cart 1", "Cart 2"]
    d.pause_job(b)
    assert b.state == "Paused"
    d.cancel_job(c)
    assert c.state == "Cancelled"
    assert d.clear_finished() == 1 and c not in d.jobs
    saved = rommlib.read_queue()
    assert saved["held"] is True and [it["rom"]["name"] for it in saved["jobs"]] == ["Cart 0", "Cart 1"]
    # a new session keeps the queue paused (and so does the background worker)
    d2 = rommlib.Downloader(d.api, rommlib.Library(), cfg)
    assert d2.resume() == 2 and d2.hold
    # Cart 1 was paused by hand: it stays paused across a restart (sweep A3)
    assert {j.name: j.state for j in d2.jobs} == {"Cart 0": "Queued", "Cart 1": "Paused"}
    d2.release_all()
    assert not d2.hold and not rommlib.read_queue()["held"]


@pytest.mark.parametrize("empty", ["cancel", "remove"])
def test_pause_all_ends_once_nothing_is_left_to_download(isolated, empty):
    """Pause all, then the queue emptied (cancelled and cleared, or removed): the next downloads
    start instead of waiting on a pause nothing shows (#8). While one is still paused it holds."""
    cfg = dict(rommlib.DEFAULT_CONFIG, url="http://127.0.0.1:9", token="x")
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    try:
        d.hold_all()
        a, b, c = (d.enqueue(r, "gba") for r in _carts(3))
        d.pause_job(c)                                 # paused by hand
        for j in (a, b):
            d.cancel_job(j) if empty == "cancel" else d.remove(j)
        assert d.hold                                  # c is still paused: Pause all still holds it
        d.cancel_job(c)
        if empty == "cancel":
            assert d.clear_finished() == 3
        else:
            d.remove(c)
        assert d.jobs == [] and not d.hold and rommlib.read_queue()["held"] is False
        n = d.enqueue(_carts(4)[3], "gba")
        deadline = time.time() + 5
        while n.state == rommlib.Job.QUEUED and not n.message and time.time() < deadline:
            time.sleep(0.05)                           # the worker takes it (it fails: no server here)
        assert n.state != rommlib.Job.QUEUED or n.message
    finally:
        d.close()


def test_pause_all_ends_when_the_last_download_finishes_and_a_refused_token_still_holds(isolated):
    cfg = dict(rommlib.DEFAULT_CONFIG, url="http://127.0.0.1:9", token="x")
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    try:
        d.hold_all()
        j = d.enqueue(_carts(1)[0], "gba")
        j.state = rommlib.Job.DONE                     # "Download now" while paused, and it's in
        d._settled(j)
        assert not d.hold
        d.hold, d.hold_why = True, rommlib.AUTH_HOLD   # RomM turned the token away: that hold stays
        d.clear_finished()
        assert d.hold
    finally:
        d.close()


def test_a_pause_all_saved_with_nothing_left_ends_on_the_next_start(isolated):
    """The sweep: a box that hit #8 before the fix kept {"held": true, "jobs": []}; started again,
    nothing is waiting, so the next game you queue downloads instead of waiting on that pause."""
    os.makedirs(os.path.dirname(rommlib.QUEUE_PATH), exist_ok=True)
    with open(rommlib.QUEUE_PATH, "w") as f:
        json.dump({"held": True, "jobs": [], "history": []}, f)
    cfg = dict(rommlib.DEFAULT_CONFIG, url="http://127.0.0.1:9", token="x")
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    try:
        d.resume()
        assert not d.hold and rommlib.read_queue()["held"] is False
    finally:
        d.close()


@pytest.mark.parametrize("stop,go", [("hold_all", "release_all"), ("pause_job", "resume_job")])
def test_resumed_before_the_transfer_stopped_still_finishes(isolated, stop, go):
    """Pause then Resume before the worker has noticed the pause: the job
    used to land in Paused after the resume and stay there (no .m3u for a
    disc set paused and resumed quickly on a slow box)."""
    import threading
    cfg = dict(rommlib.DEFAULT_CONFIG, url="http://127.0.0.1:9", token="x")
    d = rommlib.Downloader(rommlib.Api.from_config(cfg), rommlib.Library(), cfg)
    started, stopping, runs = threading.Event(), threading.Event(), []

    def process(j):                     # a transfer that notices a pause only when told to
        runs.append(j.state)
        if len(runs) == 1:
            started.set()
            stopping.wait(10)
            if j.cancel.is_set():
                raise rommlib.Cancelled()
        j.state = rommlib.Job.DONE
    d._process = process
    j = d.enqueue(_carts(1)[0], "gba")
    assert started.wait(10)
    getattr(d, stop)(*([] if stop == "hold_all" else [j]))
    getattr(d, go)(*([] if go == "release_all" else [j]))
    stopping.set()
    t0 = time.time()
    while j.state != "Done" and time.time() - t0 < 10:
        time.sleep(0.02)
    assert j.state == "Done" and len(runs) == 2, (j.state, runs)


def test_old_queue_format_still_loads(isolated):
    os.makedirs(rommlib.DATA_DIR)
    json.dump([{"rom": _carts(1)[0], "system": "gba"}], open(rommlib.QUEUE_PATH, "w"))
    assert rommlib.Downloader.saved_queue()[0]["system"] == "gba"
    assert rommlib.Downloader.saved_held() is False


# ------------------------------------------------------------ installed.json sharing

def test_installed_json_survives_concurrent_writers(isolated):
    """The app and rb_chd.py each hold a Library; neither may drop the
    other's change (regression: last writer won)."""
    app_lib, chd_lib = rommlib.Library(), rommlib.Library()
    app_lib.mark({"id": 1, "name": "A", "fs_name": "A.zip"}, "psx", ["/x/A"])
    chd_lib.rename_paths({"/x/A": "/x/A.chd"})
    app_lib.mark({"id": 2, "name": "B", "fs_name": "B.zip"}, "psx", ["/x/B"])
    inst = rommlib.read_installed()
    assert inst["1"]["paths"] == ["/x/A.chd"] and inst["2"]["paths"] == ["/x/B"]


# ------------------------------------------------------------ audit

def test_audit_finds_damage(isolated, mock_url):
    api, d = _setup(mock_url)
    disc = _rom(api, "Ipsum Saga (Japan) (Disc 1)")
    cart = _rom(api, "Flaky Cart (USA)")
    import rommlib as rl
    rl.RETRY_DELAYS = (0.1, 0.1, 0.1)
    try:
        _wait([d.enqueue(disc, "psx"), d.enqueue(cart, "gba")])
    finally:
        rl.RETRY_DELAYS = (15, 60, 180)
    plats = {p["fs_slug"]: p["id"] for p in api.platforms()}
    by_sys = {"psx": [plats["ps1"]], "gba": [plats["gba"]]}
    findings, stats = rommlib.audit(api, by_sys)
    assert findings == [] and stats["matched"] == 2
    # break them: truncate the zip, cut the bin short, then remove it
    z = os.path.join(rommlib.ROMS_ROOT, "gba", cart["fs_name"])
    data = open(z, "rb").read()
    open(z, "wb").write(data[:len(data) // 3])
    folder = os.path.join(rommlib.ROMS_ROOT, "psx", disc["fs_name_no_ext"])
    binf = os.path.join(folder, disc["fs_name_no_ext"] + ".bin")
    open(binf, "r+b").truncate(1000)
    findings, _ = rommlib.audit(api, by_sys)
    probs = {(os.path.basename(f["path"]), f["severity"]): f["problem"] for f in findings}
    assert probs[(cart["fs_name"], "damaged")].startswith("Damaged zip")
    assert "incomplete" in probs[(os.path.basename(binf), "damaged")]
    assert all(f["rom"] and f["rom"]["id"] in (disc["id"], cart["id"]) for f in findings)
    os.remove(binf)
    findings, _ = rommlib.audit(api, by_sys)
    assert any(f["problem"].startswith("Missing track file") for f in findings)
    # deep: a same-size corrupted copy is caught by checksum
    _wait([d.enqueue(disc, "psx")])                     # re-download repairs it
    assert not [f for f in rommlib.audit(api, by_sys)[0] if f["system"] == "psx"]
    with open(binf, "r+b") as f:
        f.seek(100)
        f.write(b"\xff" * 16)
    assert not [f for f in rommlib.audit(api, {"psx": by_sys["psx"]})[0]]
    deep = rommlib.audit(api, {"psx": by_sys["psx"]}, deep=True)[0]
    assert [f["problem"] for f in deep] == ["Checksum doesn't match RomM"]


def test_audit_skips_converted_and_trimmed(isolated, mock_url):
    api, d = _setup(mock_url)
    disc = _rom(api, "Ipsum Saga (Japan) (Disc 3)")
    _wait([d.enqueue(disc, "psx")])
    folder = os.path.join(rommlib.ROMS_ROOT, "psx", disc["fs_name_no_ext"])
    # converted to CHD inside its folder: tracks gone on purpose
    for n in os.listdir(folder):
        os.remove(os.path.join(folder, n))
    open(os.path.join(folder, disc["fs_name_no_ext"] + ".chd"), "wb").write(whole_chd())
    plats = {p["fs_slug"]: p["id"] for p in api.platforms()}
    assert rommlib.audit(api, {"psx": [plats["ps1"]]})[0] == []


# ------------------------------------------------------------ notifications

def test_background_notes(monkeypatch):
    import rb_dl
    sent = []
    monkeypatch.setattr(rommlib, "es_notify", lambda m: sent.append(m) or True)
    monkeypatch.setattr(rommlib, "es_running_game", lambda: "/userdata/roms/psx/Game.chd")

    class D:
        jobs = []
    n = rb_dl.Notes({"notify": True})
    for i, st in enumerate(["Done", "Done", "Failed", "Queued"]):
        j = rommlib.Job({"id": i, "name": "G%d" % i}, "gba")
        j.state = st
        D.jobs.append(j)
    n.collect(D)
    n.flush()
    assert sent == []                                   # a game is running: wait
    monkeypatch.setattr(rommlib, "es_running_game", lambda: "")
    n.collect(D)
    n.flush()
    assert sent == ["RomM-o-Cera: 2 games ready: G0, G1; 1 failed: G2"]
    n.flush()
    assert len(sent) == 1
    off = rb_dl.Notes({"notify": False})
    off.collect(D)
    off.flush()
    assert len(sent) == 1


# ------------------------------------------------------------ manuals, achievements, sounds

def test_manual_lands_in_gamelist_and_leaves_with_the_game(isolated, mock_url, fake_es):
    api, d = _setup(mock_url)
    cart = _rom(api, "Flaky Cart (USA)")
    monkey = rommlib.RETRY_DELAYS
    rommlib.RETRY_DELAYS = (0.1, 0.1, 0.1)
    try:
        _wait([d.enqueue(cart, "gba")])
    finally:
        rommlib.RETRY_DELAYS = monkey
    assert rommlib.ra_summary(cart) == (3, 40)
    q = [json.loads(l) for l in open(rommlib.GAMELIST_QUEUE)]
    assert q[0]["manual"].startswith("/assets/romm/resources/roms/")
    es = fake_es(PSX_ES)
    assert rb_finalize.process(q, api, PSX_ES) == []
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    g = es.game("gba", "Flaky Cart (USA).zip")
    man = os.path.join(sysdir, g["manual"])
    assert g["manual"] == "./manuals/Flaky Cart (USA)-manual.pdf" and g.get("image")
    assert open(man, "rb").read().startswith(b"%PDF")
    es.save()
    # deleting the game leaves its manual and cover (art is never deleted with a game: it may
    # be the owner's, or one they put in the app's one's place)
    paths, _ = d.library.uninstall(cart, "gba")
    rb_finalize.process([json.loads(l) for l in open(rommlib.GAMELIST_QUEUE)][-1:], api, PSX_ES)
    assert os.path.exists(man) and os.listdir(os.path.join(sysdir, "images"))
    assert es.game("gba", "Flaky Cart (USA).zip") is None


def test_manual_path_is_never_the_scraper_url():
    assert rommlib.manual_path({"has_manual": True, "path_manual": "roms/7/1/manual/1.pdf",
                                "url_manual": "https://scraper.example/x?devpassword=y"}) == \
        "/assets/romm/resources/roms/7/1/manual/1.pdf"
    assert rommlib.manual_path({"has_manual": True, "path_manual": "roms/../../etc/x.pdf"}) is None
    assert rommlib.manual_path({"has_manual": False, "path_manual": "roms/7/1/manual/1.pdf"}) is None
    assert rommlib.manual_path({"has_manual": True, "url_manual": "https://x/y.pdf"}) is None
    assert rommlib.ra_summary({"ra_id": None}) is None


def test_sounds_synthesise(rb):
    import wave
    w = wave.open(rb.Sfx._wav((784, 1175), 42, 0.14, "sine"))
    assert w.getframerate() == 44100 and w.getnframes() > 3000
    sfx = rb.Sfx("normal")                 # dummy audio driver: loads or stays silent, never raises
    sfx.play("ok")
    sfx.set_level("off")
    sfx.play("move")


# ------------------------------------------------------------ download hours

def test_download_hours_window():
    T = lambda h: time.mktime((2026, 10, 10, h, 30, 0, 0, 0, -1))
    night = {"download_hours": "1-7"}
    assert [rommlib.in_download_hours(night, T(h)) for h in (0, 1, 6, 7, 12)] == [False, True, True, False, False]
    wrap = {"download_hours": "22-6"}
    assert [rommlib.in_download_hours(wrap, T(h)) for h in (21, 22, 23, 0, 5, 6)] == [False, True, True, True, True, False]
    assert rommlib.in_download_hours({"download_hours": "any"}) and rommlib.in_download_hours({})
    assert rommlib.hours_label("22-6") == "10 pm – 6 am" and rommlib.hours_label("any") == "Any time"
    assert rommlib.parse_hours("junk") is None and rommlib.parse_hours("5-5") is None


def test_downloads_wait_for_hours_pause_and_resume(isolated, mock_url, monkeypatch):
    api, d = _setup(mock_url)
    window = {"open": False}
    monkeypatch.setattr(rommlib, "in_download_hours", lambda cfg, now=None: window["open"])
    small = _rom(api, "Lorem Odyssey (Europe) (Disc 2)")
    j = d.enqueue(small, "psx")
    time.sleep(1.5)
    assert j.state == "Queued" and j.done_bytes == 0           # outside the hours: waits
    d.force_job(j)                                             # "Download now"
    _wait([j])
    assert j.state == "Done"
    # the window closes mid-transfer: back to the queue, partial kept, resumes later
    big = _rom(api, "Lorem Odyssey (USA) (Disc 3)")
    window["open"] = True
    orig = d._fetch

    def slow_fetch(job, *a, **k):
        window["open"] = False                                  # closes as soon as it starts
        return orig(job, *a, **k)
    d._fetch = slow_fetch
    j2 = d.enqueue(big, "psx")
    t0 = time.time()
    while j2.message != "Waiting for download hours":
        assert time.time() - t0 < 30, (j2.state, j2.message)
        time.sleep(0.05)
    assert j2.state == "Queued"
    d._fetch = orig
    window["open"] = True
    with d.cv:
        d.cv.notify_all()
    _wait([j2])
    assert j2.state == "Done" and j2.verified


# ------------------------------------------------------------ fill in game info

def test_fill_in_info_for_games_already_here(isolated, mock_url, fake_es):
    api = rommlib.Api(mock_url, "demo")
    pid = {p["fs_slug"]: p["id"] for p in api.platforms()}["ps1"]
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(sysdir)
    for n in ("Lorem Odyssey (USA) (Disc 1).chd", "Lorem Odyssey (USA) (Disc 2).chd",
              "Ipsum Saga (Japan) (Disc 1).chd", "Not In RomM (USA).chd"):
        open(os.path.join(sysdir, n), "w").close()
    open(os.path.join(sysdir, "Lorem Odyssey (USA).m3u"), "w").write(
        "Lorem Odyssey (USA) (Disc 1).chd\nLorem Odyssey (USA) (Disc 2).chd\n")
    # the user's own scrape of Ipsum Saga: has a desc, no cover — desc must survive
    with open(os.path.join(sysdir, "gamelist.xml"), "w") as f:
        f.write('<gameList><game><path>./Ipsum Saga (Japan) (Disc 1).chd</path><name>My Name</name>'
                '<desc>my own words</desc><playcount>4</playcount></game></gameList>')
    es = {"psx": {".chd", ".m3u", ".cue"}}
    entries, st = rommlib.plan_info(api, "psx", [pid], es)
    paths = sorted(os.path.basename(e["paths"][0]) for e in entries)
    assert paths == ["Ipsum Saga (Japan) (Disc 1).chd", "Lorem Odyssey (USA).m3u"]   # m3u discs skipped
    assert st == {"on_box": 3, "matched": 2, "complete": 0, "queued": 2, "waiting": 0}
    m3u = next(e for e in entries if e["paths"][0].endswith(".m3u"))
    assert m3u["name"] == "Lorem Odyssey" and m3u["fill"] and m3u["manual"]
    fes = fake_es(es)
    left = rb_finalize.process(entries, api, es)
    assert left == []
    fes.save()
    ips = fes.game("psx", "Ipsum Saga (Japan) (Disc 1).chd")
    assert ips["name"] == "My Name" and ips["desc"] == "my own words"
    assert ips["playcount"] == "4" and ips.get("image")                            # cover added
    lo = fes.game("psx", "Lorem Odyssey (USA).m3u")
    assert lo["name"] == "Lorem Odyssey" and lo["desc"] and lo.get("manual")
    # run again: Lorem Odyssey is now complete; Ipsum Saga only lacks what RomM can't give
    _, st2 = rommlib.plan_info(api, "psx", [pid], es)
    assert st2["complete"] >= 1


def test_popup_sounds_are_set_apart_from_the_clicks(isolated, rb, monkeypatch):
    """#14: Sounds sets the clicks, Popup sounds a popup's chime, each on its own."""
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.bg = lambda fn, done=None, err=None: None       # no network
    app.push(rb.HomeScreen(app))
    played = []
    app.sfx.sounds = {k: type("S", (), {"set_volume": lambda self, v, k=k: played.append((k, v))})()
                      for k in rb.Sfx.SPEC}
    app.sfx.channels = {k: type("C", (), {"play": lambda self, s: None})() for k in rb.Sfx.SPEC}
    for clicks, popups in (("normal", "normal"), ("quiet", "normal"), ("normal", "off"), ("off", "quiet")):
        app.sfx.set_level(clicks)
        app.sfx.set_popup_level(popups)
        played.clear()
        app.toast("Ready: Some game", rb.theme.GREEN)
        app.toast("Queued: Other game", rb.theme.GREEN)
        app.toast("Failed: A game — gone", rb.theme.RED)
        chime = rb.Sfx.LEVEL[popups]
        assert played == ([("done", chime), ("queued", chime), ("deny", chime)] if chime else [])
        played.clear()
        app.dispatch("back")
        click = rb.Sfx.LEVEL[clicks]
        assert played == ([("back", click)] if click else [])


def test_popup_sounds_from_the_start(rb):
    sfx = rb.Sfx("quiet", "off")
    assert sfx.level == 0.4 and sfx.popup_level == 0.0
    assert rb.Sfx("off").popup_level == 1.0


def test_v0_15_4_clicks_only_becomes_sounds_on_and_popup_sounds_off(isolated, rb):
    import json
    import os
    os.makedirs(os.path.dirname(rb.rommlib.CONFIG_PATH), exist_ok=True)
    with open(rb.rommlib.CONFIG_PATH, "w") as f:
        json.dump({"sounds": "clicks"}, f)
    cfg = rb.rommlib.load_config()
    assert (cfg["sounds"], cfg["popup_sounds"]) == ("normal", "off")
    with open(rb.rommlib.CONFIG_PATH, "w") as f:
        json.dump({"sounds": "clicks", "popup_sounds": "quiet"}, f)    # a rollback and back: keeps the new key
    cfg = rb.rommlib.load_config()
    assert (cfg["sounds"], cfg["popup_sounds"]) == ("normal", "quiet")


def test_the_es_popup_counts_a_big_run_with_separators():
    import rb_dl
    n = rb_dl.Notes({"notify": True})
    n.ready = ["G%d" % i for i in range(1243)]
    n.failed = ["F%d" % i for i in range(1004)]
    assert n.text() == ("RomM-o-Cera: 1,243 games ready: G0, G1, G2 +1,240 more; "
                        "1,004 failed: F0, F1, F2 +1,001 more")


# ---- sets whose discs carry tags of their own after the disc tag

def _discs(*names, pid=6):
    return [{"id": i + 1, "platform_id": pid, "fs_name_no_ext": n} for i, n in enumerate(names)]


def _set(roms, picked):
    discs, missing = rommlib.pick_disc_set(roms[picked], roms)
    return [(n, r["fs_name_no_ext"]) for n, r in discs], missing


@pytest.mark.parametrize("name, base", [
    ("Ipsum Almanac (Japan) (Disc 2) (Summer)", "Ipsum Almanac (Japan)"),          # the disc's own name
    ("Ipsum Almanac (Japan) (Disc 1) (Game Disc) (Limited Edition)", "Ipsum Almanac (Japan)"),
    ("Dolor Tactics (USA) (Disc 1) (Rev 1)", "Dolor Tactics (USA) (Rev 1)"),       # a release: kept
    ("Dolor Tactics (USA) (Disc 1) (v1.1)", "Dolor Tactics (USA) (v1.1)"),
    ("Dolor Tactics (Japan) (Disc 2) (2M, 3M)", "Dolor Tactics (Japan) (2M, 3M)"),
    ("Dolor Tactics (USA) (Disc 1) (Demo)", "Dolor Tactics (USA) (Demo)"),
    ("Dolor Tactics (Disc 1) (USA)", "Dolor Tactics (USA)"),                       # a region after it
    ("Dolor Tactics (Disc 2) (En,Fr,De)", "Dolor Tactics (En,Fr,De)"),
    ("Dolor Tactics (USA) (Disc 1) (Unl)", "Dolor Tactics (USA) (Unl)"),
    ("Dolor Tactics (USA) (Disc 1) [SLUS-00000]", "Dolor Tactics (USA) [SLUS-00000]"),
    ("Dolor Tactics (Japan) (Disc 1) (Ni)", "Dolor Tactics (Japan)"),              # no language code
])
def test_a_discs_own_name_is_no_part_of_its_sets(name, base):
    import rb_chd
    assert rommlib.disc_info(name)[0] == base
    assert rb_chd.disc_title(name) == base          # the converter's own copy of the rule


def test_discs_named_one_by_one_are_one_set():
    roms = _discs("Ipsum Almanac (Japan) (Disc 1) (Spring)", "Ipsum Almanac (Japan) (Disc 2) (Summer)",
                  "Ipsum Almanac (Japan) (Disc 3) (Autumn)", "Ipsum Almanac (Japan) (Disc 4) (Winter)",
                  "Ipsum Almanac (Europe) (Disc 1) (Spring)", "Ipsum Almanac 2 (Japan) (Disc 1)")
    discs, missing = _set(roms, 1)
    assert [n for n, _ in discs] == [1, 2, 3, 4] and missing == []
    assert all("(Japan)" in name and "Almanac 2" not in name for _, name in discs)
    group = rommlib.disc_group("psx", rommlib.pick_disc_set(roms[1], roms)[0])
    assert group["base"] == "Ipsum Almanac (Japan)" and group["title"] == "Ipsum Almanac"
    summer = dict(roms[1], name="Ipsum Almanac", sibling_roms=[dict(r, name="Ipsum Almanac") for r in roms[:1] + roms[2:5]])
    assert rommlib.set_title(summer) == "Ipsum Almanac"        # never "Ipsum Almanac (Summer)"


def test_two_editions_of_a_set_stay_apart_and_keep_their_playlists_name():
    roms = _discs("Dolor Tactics (USA) (Disc 1)", "Dolor Tactics (USA) (Disc 2)",
                  "Dolor Tactics (USA) (Disc 1) (Limited Edition)",
                  "Dolor Tactics (USA) (Disc 2) (Bonus Disc) (Limited Edition)")
    assert _set(roms, 0)[0] == [(1, "Dolor Tactics (USA) (Disc 1)"), (2, "Dolor Tactics (USA) (Disc 2)")]
    assert _set(roms, 3)[0] == [(1, "Dolor Tactics (USA) (Disc 1) (Limited Edition)"),
                                (2, "Dolor Tactics (USA) (Disc 2) (Bonus Disc) (Limited Edition)")]
    limited = rommlib.pick_disc_set(roms[2], roms)[0]
    assert rommlib.disc_group("psx", limited)["base"] == "Dolor Tactics (USA) (Limited Edition)"
    assert rommlib.disc_group("psx", rommlib.pick_disc_set(roms[0], roms)[0])["base"] == "Dolor Tactics (USA)"


def test_a_revised_disc_plays_with_the_one_other_disc_romm_has():
    roms = _discs("Dolor Tactics (USA) (Disc 1)", "Dolor Tactics (USA) (Disc 1) (Rev 1)",
                  "Dolor Tactics (USA) (Disc 2)", "Dolor Tactics (USA) (Disc 2) (Demo)",
                  "Dolor Tactics (USA) (Disc 3) (Proto)")
    assert _set(roms, 1) == ([(1, "Dolor Tactics (USA) (Disc 1) (Rev 1)"), (2, "Dolor Tactics (USA) (Disc 2)")], [])
    assert _set(roms, 0) == ([(1, "Dolor Tactics (USA) (Disc 1)"), (2, "Dolor Tactics (USA) (Disc 2)")], [])
    assert _set(roms, 2)[0][0] == (1, "Dolor Tactics (USA) (Disc 1)")           # its own release first
    assert _set(roms, 3) == ([(2, "Dolor Tactics (USA) (Disc 2) (Demo)")], [1])   # a demo: never mixed in


def test_a_whole_revised_set_never_borrows_a_disc():
    roms = _discs("Dolor Tactics (USA) (Disc 1)", "Dolor Tactics (USA) (Disc 2)",
                  "Dolor Tactics (USA) (Disc 1) (Rev 1)", "Dolor Tactics (USA) (Disc 2) (Rev 1)")
    assert [n for _, n in _set(roms, 2)[0]] == [roms[2]["fs_name_no_ext"], roms[3]["fs_name_no_ext"]]
    assert [n for _, n in _set(roms, 1)[0]] == [roms[0]["fs_name_no_ext"], roms[1]["fs_name_no_ext"]]


def test_a_set_is_found_when_romms_search_misses_its_discs():
    """RomM's search can list none of a game's discs (its index lags, or is stuck): the set comes
    from RomM's own name-ordered list then, read from the game's first letter."""
    others = [{"id": 100 + i, "platform_id": 6, "name": n, "name_sort_key": n.lower(), "fs_name_no_ext": n + " (USA)"}
              for i, n in enumerate(["Amet Run", "Ipsum Alley", "Ipsum Alps", "Lorem Zero"])]
    discs = [dict(r, name="Ipsum Almanac", name_sort_key="ipsum almanac") for r in _discs(
        "Ipsum Almanac (Japan) (Disc 1) (Spring)", "Ipsum Almanac (Japan) (Disc 2) (Summer)",
        "Ipsum Almanac (Japan) (Disc 3) (Autumn)")]
    listing = sorted(others + discs, key=lambda r: r["name_sort_key"])
    asked = []

    class Api:
        def roms(self, platform_ids=None, search=None, offset=0, limit=60, char_index=False, **kw):
            asked.append((search, offset, limit))
            if search:
                return {"items": []}
            out = {"items": listing[offset:offset + limit]}
            if char_index:
                out["char_index"] = {"a": 0, "i": 1, "l": 6}
            return out

        rom_batch, roms_by_id = (lambda self, ids, files=True: None), rommlib.Api.roms_by_id     # (a RomM that can't: one each)

        def rom(self, i):
            return dict(next(r for r in listing if r["id"] == i), sibling_roms=[])
    found, missing = rommlib.find_disc_set(Api(), discs[1])
    assert [(n, r["id"]) for n, r in found] == [(1, 1), (2, 2), (3, 3)] and missing == []
    assert asked[1:] == [(None, 0, 1), (None, 1, 250)]        # the letter index, then one page from "i"


def _named(i, name):
    return {"id": i, "platform_id": 1, "fs_name_no_ext": name}


def test_two_editions_under_one_name_are_a_set_each():
    """A plain and a limited edition of a game, each with its discs: neither takes a disc of the
    other, the limited one's third disc stays with it, and each has a playlist of its own."""
    roms = [_named(1, "Lorem Saga (Japan) (Disc 1)"), _named(2, "Lorem Saga (Japan) (Disc 2)"),
            _named(3, "Lorem Saga (Japan) (Disc 1) (Genteiban)"), _named(4, "Lorem Saga (Japan) (Disc 2) (Genteiban)"),
            _named(5, "Lorem Saga (Japan) (Disc 3) (Genteiban)")]
    plain, limited = (rommlib.pick_disc_set(roms[k], roms) for k in (0, 4))
    assert ([r["id"] for _, r in plain[0]], plain[1]) == ([1, 2], [])
    assert ([r["id"] for _, r in limited[0]], limited[1]) == ([3, 4, 5], [])
    assert rommlib.disc_group("psx", plain[0])["id"] != rommlib.disc_group("psx", limited[0])["id"]
    assert rb_chd_editions([r["fs_name_no_ext"] for r in roms]) == {
        "": [r["fs_name_no_ext"] for r in roms[:2]], "(Genteiban)": [r["fs_name_no_ext"] for r in roms[2:]]}


def rb_chd_editions(names):
    import rb_chd
    return rb_chd.disc_editions(names)


@pytest.mark.parametrize("tag", ["Prototype", "Proto 2", "Alpha", "Kiosk Demo", "Debug", "Promo", "Pre-Production",
                                 "Not for Resale", "Taikenban"])
def test_a_prototype_or_promo_disc_is_no_disc_of_the_released_game(tag):
    import rb_chd
    roms = [_named(1, "Dolor Tactics (USA) (Disc 1)"), _named(2, "Dolor Tactics (USA) (Disc 2)"),
            _named(3, "Dolor Tactics (USA) (Disc 3) (%s)" % tag), _named(4, "Dolor Tactics (USA) (Disc 1) (%s)" % tag)]
    assert [r["id"] for _, r in rommlib.pick_disc_set(roms[0], roms)[0]] == [1, 2]
    assert [r["id"] for _, r in rommlib.pick_disc_set(roms[3], roms)[0]] == [4, 3]
    for r in roms:
        assert rb_chd.disc_title(r["fs_name_no_ext"]) == rommlib.disc_info(r["fs_name_no_ext"])[0]
