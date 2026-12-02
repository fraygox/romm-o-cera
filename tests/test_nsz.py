"""Switch .nsz and .xcz: a solid one (Eden can't start it) rewritten block-compressed in
place. Synthetic files only: a made-up NCA (random "header", CTR and plain
sections) packed as solid NCZ the way nsz does, its id the SHA-256 of the NCA."""
import ctypes
import hashlib
import json
import os
import random
import struct

import pytest

import rommlib

pytestmark = pytest.mark.skipif(not rommlib.nsz_supported(), reason="no libzstd or cryptography here")
KB = 1 << 10


def _ctr(key, counter, offset, data):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    iv = counter[:8] + (offset >> 4).to_bytes(8, "big")
    return Cipher(algorithms.AES(key), modes.CTR(iv)).encryptor().update(data)


def _zstd_one_frame(data, level=3):
    lib = rommlib._zstd()
    cap = lib.ZSTD_compressBound(len(data))
    buf = ctypes.create_string_buffer(cap)
    n = lib.ZSTD_compress(buf, cap, data, len(data), level)
    return buf.raw[:n]


def _sections(rnd, body):
    """(offset, size, crypto, key, counter): a plain section, then a CTR one, then
    another CTR one; body bytes are split among them."""
    a = 0x2000
    b = body - a - 0x9000
    return [(0x4000, a, 1, bytes(16), bytes(16)),
            (0x4000 + a, b, 3, rnd.randbytes(16), rnd.randbytes(8) + bytes(8)),
            (0x4000 + a + b, 0x9000, 3, rnd.randbytes(16), rnd.randbytes(8) + bytes(8))]


def _ncz(rnd, body=2 * (1 << 20) + 12345 * 16):
    """(ncz bytes, nca id): a solid NCZ of a made-up NCA."""
    header = rnd.randbytes(0x4000)
    plain = bytearray()
    half = body // 2
    plain += (b"lorem ipsum dolor sit amet " * (half // 27 + 1))[:half]
    plain += rnd.randbytes(body - half)
    secs = _sections(rnd, body)
    nca = bytearray(header)
    pos = 0
    for o, s, ct, key, ctr in secs:
        chunk = bytes(plain[pos:pos + s])
        nca += _ctr(key, ctr, o, chunk) if ct == 3 else chunk
        pos += s
    nid = hashlib.sha256(nca).hexdigest()[:32]
    table = b"NCZSECTN" + struct.pack("<Q", len(secs))
    for o, s, ct, key, ctr in secs:
        table += struct.pack("<QQQ", o, s, ct) + bytes(8) + key + ctr
    return header + table + _zstd_one_frame(bytes(plain)), nid


def _pfs0(files):
    names = b""
    offs = []
    for n, _ in files:
        offs.append(len(names))
        names += n.encode() + b"\0"
    names += b"\0" * ((-len(names)) % 0x20)
    head = b"PFS0" + struct.pack("<III", len(files), len(names), 0)
    data = b""
    for (n, d), so in zip(files, offs):
        head += struct.pack("<QQII", len(data), len(d), so, 0)
        data += d
    return head + names + data


def _nsz(path, seed=1, solid=True):
    """A made-up .nsz: a ticket, a small plain NCA (named by its hash) and a solid NCZ."""
    rnd = random.Random(seed)
    ncz, nid = _ncz(rnd)
    small = rnd.randbytes(5000)
    files = [("0100aaaa00000000000000000000000e.tik", rnd.randbytes(704)),
             (nid + ".ncz", ncz),
             (hashlib.sha256(small).hexdigest()[:32] + ".nca", small)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(_pfs0(files))
    if not solid:
        tmp = path + ".tmp"
        rommlib.nsz_reblock(path, tmp)
        os.replace(tmp, path)
    return path


def _hfs0(files, hashed=False, gap=0):
    """An HFS0 list and its files; hashed: each entry holds the SHA-256 of its first 0x200 bytes
    at most (a real cartridge's); gap: room left after the list, as nsz leaves it."""
    names, offs = b"", []
    for n, _ in files:
        offs.append(len(names))
        names += n.encode() + b"\0"
    if hashed:                                   # a real cartridge pads each list to 0x200, the part it hashes
        names += bytes(-(0x10 + 0x40 * len(files) + len(names)) % 0x200)
    head, data = b"HFS0" + struct.pack("<III", len(files), len(names), 0), bytes(gap)
    for (n, d), so in zip(files, offs):
        h = min(0x200, len(d)) if hashed else 0
        head += struct.pack("<QQII", len(data), len(d), so, h) + bytes(8)
        head += hashlib.sha256(d[:h]).digest() if h else bytes(32)
        data += d
    return head + names + data


def _xcz(path, seed=1, hashed=False, key_area=False, after=True):
    """A made-up solid .xcz: the cartridge header, then update and normal (empty, as nsz leaves them;
    real lists when hashed), secure (two solid NCZ round a plain NCA), and a partition after it."""
    rnd = random.Random(seed)
    (a, ida), (b, idb) = _ncz(rnd), _ncz(rnd, body=0x2000 + 0x9000 + 0x50010)
    small, logo = rnd.randbytes(5000), rnd.randbytes(3000)
    nca = lambda d: hashlib.sha256(d).hexdigest()[:32] + ".nca"
    secure = _hfs0([(ida + ".ncz", a), (nca(small), small), (idb + ".ncz", b)], hashed, gap=0 if hashed else 0x7000)
    secure += bytes(-len(secure) % 0x200)
    empty = _hfs0([], hashed) if hashed else b""
    parts = [("update", empty), ("normal", empty), ("secure", secure)]
    if after:
        parts.append(("logo", _hfs0([(nca(logo), logo)], hashed)))
    card = bytearray(rnd.randbytes(0xF000))
    card[0x100:0x104] = b"HEAD"
    card[0x130:0x138] = struct.pack("<Q", 0xF000)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write((rnd.randbytes(0x1000) if key_area else b"") + card + _hfs0(parts, hashed) + b"\xff" * 777)
    return path


@pytest.mark.parametrize("kw", [{}, {"hashed": True}, {"key_area": True}, {"after": False}])
def test_a_solid_xcz_becomes_block_with_its_lists_brought_up_to_date(tmp_path, kw):
    src, dst = _xcz(str(tmp_path / "Lorem.xcz"), **kw), str(tmp_path / "out.xcz")
    n = 3 + kw.get("after", True)
    assert rommlib.nsz_kind(src) == "solid" and rommlib.nsz_verify(src) == n
    got = rommlib.nsz_reblock(src, dst, threads=3, exp=14)
    assert got["rewritten"] == 2 and got["ncas"] == n
    assert rommlib.nsz_kind(dst) == "block" and rommlib.nsz_verify(dst) == n and rommlib.nsz_quick(dst) is None
    old, new = open(src, "rb").read(), open(dst, "rb").read()
    card = 0x1000 * kw.get("key_area", False) + 0xF000
    assert new[:card] == old[:card] and new[-777:] == old[-777:]         # the signed header, and what's after it all
    assert [p[0] for p in rommlib.nsz_parts(src)[1]] == [p[0] for p in rommlib.nsz_parts(dst)[1]]
    for (_, o, s, _, z), (_, o2, s2, _, _) in zip(rommlib.nsz_parts(src)[1], rommlib.nsz_parts(dst)[1]):
        assert z or old[o:o + s] == new[o2:o2 + s2]                      # every other file, byte for byte
        assert (o2 - o) % 0x200 == 0                                     # parts keep their place in a 0x200 block
    if kw.get("hashed"):                                                 # each list's hashes hold for the copy too
        with open(dst, "rb") as f:
            for lst in rommlib.nsz_lists(f):
                for _, off, size, i in lst.files:
                    at = 0x10 + i * 0x40
                    h = struct.unpack_from("<I", lst.head, at + 0x14)[0]
                    assert hashlib.sha256(new[off:off + h]).digest() == lst.head[at + 0x20:at + 0x40]


def test_a_damaged_or_cut_short_xcz_is_refused(tmp_path):
    src = _xcz(str(tmp_path / "A.xcz"))
    raw = open(src, "rb").read()
    bad = str(tmp_path / "bad.xcz")
    open(bad, "wb").write(raw[:-9000])
    assert rommlib.nsz_audit(bad, None, False)[0].startswith("Not a readable .xcz: cut short")
    z = next(p[4] for p in rommlib.nsz_parts(src)[1] if p[4])
    b = bytearray(raw)
    b[z["payload"] + 5000] ^= 0xFF
    open(bad, "wb").write(b)
    with pytest.raises(rommlib.SwitchError):
        rommlib.nsz_reblock(bad, str(tmp_path / "C.xcz"))


def test_the_worker_rewrites_an_xcz_in_place(isolated, monkeypatch):
    import rb_chd
    monkeypatch.setattr(rb_chd, "running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_busy", lambda app_busy=False, get=None: "")
    monkeypatch.setattr(rommlib, "load_config", lambda: dict(rommlib.DEFAULT_CONFIG, keep_free_gb=0))
    sysdir = os.path.join(rommlib.ROMS_ROOT, "switch")
    src = _xcz(os.path.join(sysdir, "Lorem.xcz"))
    assert rommlib.output_converter(src).mode == "nsz"
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [src], "roots": [src]}) is True
    assert rommlib.nsz_kind(src) == "block" and rommlib.nsz_verify(src) == 4 and os.listdir(sysdir) == ["Lorem.xcz"]


def test_solid_becomes_block_with_every_nca_checked(tmp_path):
    src = _nsz(str(tmp_path / "Lorem Quest.nsz"))
    assert rommlib.nsz_kind(src) == "solid"
    rommlib.nsz_check(src)                                   # it's one to rewrite
    assert rommlib.nsz_verify(src) == 2                      # the solid original reads too
    dst = str(tmp_path / "out.nsz")
    seen = []
    got = rommlib.nsz_reblock(src, dst, threads=3, progress=seen.append, exp=14)
    assert got == {"ncas": 2, "rewritten": 1} and seen[-1] == 1.0
    assert rommlib.nsz_kind(dst) == "block" and rommlib.nsz_verify(dst) == 2
    head, parts = rommlib.nsz_parts(dst)
    z = next(p[4] for p in parts if p[4])
    assert z["block"]["exp"] == 14 and len(z["block"]["sizes"]) == -(-z["body"] // (1 << 14))
    # the noise half didn't shrink: those blocks are stored as they are (Eden reads both kinds)
    assert any(s == 1 << 14 for s in z["block"]["sizes"]) and any(s < 1 << 14 for s in z["block"]["sizes"])
    # names, order and the other files are unchanged
    assert [p[0] for p in rommlib.nsz_parts(src)[1]] == [p[0] for p in parts]
    with pytest.raises(rommlib.SwitchError) as e:
        rommlib.nsz_check(dst)
    assert e.value.quiet                                     # just not one to rewrite


def test_damage_is_caught_before_and_after(tmp_path):
    src = _nsz(str(tmp_path / "A.nsz"))
    dst = str(tmp_path / "B.nsz")
    rommlib.nsz_reblock(src, dst, exp=14)
    raw = bytearray(open(dst, "rb").read())
    _, parts = rommlib.nsz_parts(dst)
    z = next(p[4] for p in parts if p[4])
    bad = str(tmp_path / "bad.nsz")
    for at in (z["payload"] + 100, z["payload"] + sum(z["block"]["sizes"][:5]) + 7):
        b = bytearray(raw)
        b[at] ^= 0xFF
        open(bad, "wb").write(b)
        with pytest.raises(rommlib.SwitchError):
            rommlib.nsz_verify(bad)
    open(bad, "wb").write(raw[:-1000])                       # cut short
    assert rommlib.nsz_quick(bad)
    assert rommlib.nsz_audit(bad, None, False)[1] == "damaged"
    assert rommlib.nsz_audit(dst, None, True) is None
    # a solid original with a flipped byte in a plain section stops the rewrite (its id won't match)
    s = bytearray(open(src, "rb").read())
    _, sp = rommlib.nsz_parts(src)
    plain = next(p for p in sp if p[0].endswith(".nca"))
    s[plain[1] + 10] ^= 1
    open(bad, "wb").write(s)
    with pytest.raises(rommlib.SwitchError):
        rommlib.nsz_reblock(bad, str(tmp_path / "C.nsz"))


def test_not_an_nsz_is_refused_loudly(tmp_path):
    p = tmp_path / "x.nsz"
    p.write_bytes(b"\0" * 4096)
    with pytest.raises(rommlib.SwitchError) as e:
        rommlib.nsz_check(str(p))
    assert not e.value.quiet


def test_worker_rewrites_in_place(isolated, monkeypatch):
    import rb_chd
    monkeypatch.setattr(rb_chd, "running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_busy", lambda app_busy=False, get=None: "")
    monkeypatch.setattr(rommlib, "load_config", lambda: dict(rommlib.DEFAULT_CONFIG, keep_free_gb=0))
    sysdir = os.path.join(rommlib.ROMS_ROOT, "switch")
    folder = os.path.join(sysdir, "Lorem Quest [0100AAAA00000000]")
    src = _nsz(os.path.join(folder, "Lorem Quest [0100AAAA00000000][v0].nsz"))
    os.makedirs(os.path.join(folder, "update"))
    t = {"system": "switch", "mode": "nsz", "sources": [src], "roots": [folder]}
    assert rb_chd.convert(t) is True
    # the same file, where it was, now block-compressed; nothing else made or left
    assert rommlib.nsz_kind(src) == "block" and rommlib.nsz_verify(src) == 2
    assert sorted(os.listdir(folder)) == ["Lorem Quest [0100AAAA00000000][v0].nsz", "update"]
    assert sorted(os.listdir(sysdir)) == ["Lorem Quest [0100AAAA00000000]"]
    log = open(rommlib.LOG_PATH).read()
    assert "chd: OK" in log and "m3u" not in log and "keeping" not in log
    # already block-compressed: skipped, untouched
    before = open(src, "rb").read()
    assert rb_chd.convert(t) is False and open(src, "rb").read() == before
    # turned off: nothing happens
    monkeypatch.setattr(rommlib, "load_config", lambda: dict(rommlib.DEFAULT_CONFIG, nsz_block=False))
    off = _nsz(os.path.join(sysdir, "Off.nsz"), seed=2)
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [off], "roots": [off]}) is False
    assert rommlib.nsz_kind(off) == "solid"


def test_queued_after_download_only_when_solid_and_planned(isolated, monkeypatch):
    import rb_chd_plan
    cfg = dict(rommlib.DEFAULT_CONFIG)
    assert cfg["nsz_block"] is True                          # on by default: Eden can't start a solid one
    d = rommlib.Downloader(None, rommlib.Library(), cfg, persist=False)
    d.es = {"switch": {".nsp", ".xci", ".nsz"}}
    sysdir = os.path.join(rommlib.ROMS_ROOT, "switch")
    solid = _nsz(os.path.join(sysdir, "Ipsum.nsz"))
    j = rommlib.Job({"id": 5}, "switch")
    assert d._postprocess_file(j, solid) == [solid] and j.chd_task
    t = json.load(open(os.path.join(rommlib.CHD_QUEUE_DIR, j.chd_task)))
    assert t["mode"] == "nsz" and t["sources"] == [solid]
    assert rommlib.needed_to_play("nsz") and rommlib.convert_words("nsz")[2] == "set up for Eden"
    block = _nsz(os.path.join(sysdir, "Dolor.nsz"), seed=3, solid=False)
    j2 = rommlib.Job({"id": 6}, "switch")
    d._postprocess_file(j2, block)
    assert j2.chd_task is None                               # nothing to do
    d.es = {"switch": {".nsp", ".xci"}}                      # ES wouldn't list it: never queued
    j3 = rommlib.Job({"id": 7}, "switch")
    d._postprocess_file(j3, solid)
    assert j3.chd_task is None
    # the planner offers the solid one only, with no clash against itself
    os.remove(os.path.join(rommlib.CHD_QUEUE_DIR, j.chd_task))
    monkeypatch.setattr(rommlib, "load_config", lambda: dict(rommlib.DEFAULT_CONFIG))
    skipped = []
    cands = rb_chd_plan.candidates(["switch"], skipped=skipped)
    assert [os.path.basename(c["files"][0]) for c in cands] == ["Ipsum.nsz"] and cands[0]["mode"] == "nsz"
    assert skipped == []                                     # a block one isn't "skipped": it's done
    assert rommlib.output_converter("x/Ipsum.nsz").mode == "nsz"


def test_unfinished_rewrite_is_a_leftover_only_when_idle(isolated):
    p = rommlib.rewrite_temp(os.path.join(rommlib.ROMS_ROOT, "switch", "Half.nsz"))
    os.makedirs(os.path.dirname(p))
    open(p, "wb").write(b"x" * 10)
    assert [i["kind"] for i in rommlib.find_leftovers(chd_busy=False)] == ["Unfinished conversion"]
    assert rommlib.find_leftovers(chd_busy=True) == []


def test_check_games_flags_a_solid_nsz_and_trusts_a_rewritten_one(isolated):
    """A solid .nsz RomM lists is flagged (Eden can't start it); once rewritten in place it's
    bigger than RomM's copy by design and is checked by its own NCA hashes instead."""
    from test_audit_outputs import Api
    p = _nsz(os.path.join(rommlib.ROMS_ROOT, "switch", "Ipsum.nsz"))
    rec = {"file_name": "Ipsum.nsz", "file_size_bytes": os.path.getsize(p), "category": None}

    def check(deep=False):
        f, _ = rommlib.audit(Api([("Ipsum.nsz", [rec])]), {"switch": [1]}, deep=deep)
        return [(x["severity"], x["problem"]) for x in f]
    assert check() == [("differs", "Solid .nsz: Eden can't start it (Compress games already here rewrites it)")]
    tmp = p + ".part"
    rommlib.nsz_reblock(p, tmp)
    os.replace(tmp, p)
    assert os.path.getsize(p) != rec["file_size_bytes"]
    assert check() == [] and check(deep=True) == []
    raw = open(p, "rb").read()
    open(p, "wb").write(raw[:-500])                           # cut short: its own check says so
    assert [s for s, _ in check()] == ["damaged"]


# -- several files in one task, and what the app knows of a file it rewrote

def _worker(monkeypatch):
    import rb_chd
    monkeypatch.setattr(rb_chd, "running_game", lambda: "")
    monkeypatch.setattr(rommlib, "es_busy", lambda app_busy=False, get=None: "")
    monkeypatch.setattr(rommlib, "load_config", lambda: dict(rommlib.DEFAULT_CONFIG, keep_free_gb=0))
    return rb_chd


ROM = {"id": 9, "name": "A", "fs_name": "A.nsz", "fs_name_no_ext": "A", "fs_extension": "nsz"}


@pytest.mark.parametrize("how", ["damaged", "stop", "off"])
def test_a_rewritten_file_stays_when_the_next_one_of_the_task_doesnt_finish(isolated, monkeypatch, how):
    rb_chd = _worker(monkeypatch)
    folder = os.path.join(rommlib.ROMS_ROOT, "switch", "G")
    a, b = _nsz(os.path.join(folder, "A game.nsz")), _nsz(os.path.join(folder, "B add-on.nsz"), seed=2)
    real, good = rb_chd.RUNNERS["nsz"], open(b, "rb").read()
    if how == "damaged":
        z = next(p[4] for p in rommlib.nsz_parts(b)[1] if p[4])
        raw = bytearray(good)
        raw[z["payload"] + 5000] ^= 255
        open(b, "wb").write(raw)
    else:
        def run(src, tmp, threads):
            if src == b:
                raise rb_chd.Stopped() if how == "stop" else SystemExit(0)
            return real(src, tmp, threads)
        monkeypatch.setitem(rb_chd.RUNNERS, "nsz", run)
    task = {"system": "switch", "mode": "nsz", "sources": [a, b], "roots": [folder]}
    try:
        assert rb_chd.convert(dict(task)) is True
    except (rb_chd.Stopped, SystemExit):
        assert how != "damaged"
    assert sorted(os.listdir(folder)) == ["A game.nsz", "B add-on.nsz"]
    assert rommlib.nsz_kind(a) == "block" and rommlib.nsz_verify(a)
    # run again (the box was off): the one left is rewritten, the other isn't in its way
    open(b, "wb").write(good)
    monkeypatch.setitem(rb_chd.RUNNERS, "nsz", real)
    assert rb_chd.convert(dict(task)) is True
    assert rommlib.nsz_kind(b) == "block"


@pytest.mark.parametrize("in_folder", [False, True])
def test_a_rewritten_game_is_still_the_apps_to_delete(isolated, monkeypatch, in_folder):
    rb_chd = _worker(monkeypatch)
    sysdir = os.path.join(rommlib.ROMS_ROOT, "switch")
    a = _nsz(os.path.join(sysdir, "A", "A.nsz") if in_folder else os.path.join(sysdir, "A.nsz"))
    top = os.path.dirname(a) if in_folder else a
    rommlib.Library().mark(ROM, "switch", [top], files=[a])
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [a], "roots": [top]}) is True
    lib = rommlib.Library()
    assert lib.downloaded(ROM)
    d = rommlib.Downloader(None, lib, dict(rommlib.DEFAULT_CONFIG), persist=False)
    d._never_over_theirs(rommlib.Job(ROM, "switch"), top)        # (raises for someone else's file)
    lib.uninstall(ROM, "switch")
    assert not os.path.exists(a)


def test_a_damaged_file_doesnt_keep_the_next_one_solid(isolated, monkeypatch):
    rb_chd = _worker(monkeypatch)
    folder = os.path.join(rommlib.ROMS_ROOT, "switch", "G")
    a, b = _nsz(os.path.join(folder, "A.nsz")), _nsz(os.path.join(folder, "B.nsz"), seed=2)
    z = next(p[4] for p in rommlib.nsz_parts(a)[1] if p[4])
    raw = bytearray(open(a, "rb").read())
    raw[z["payload"] + 5000] ^= 255
    open(a, "wb").write(raw)
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [a, b], "roots": [folder]}) is True
    assert open(a, "rb").read() == raw and rommlib.nsz_kind(b) == "block"


def test_a_very_long_name_is_rewritten_too(isolated, monkeypatch):
    rb_chd = _worker(monkeypatch)
    a = _nsz(os.path.join(rommlib.ROMS_ROOT, "switch", "x" * 246 + ".nsz"))
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [a], "roots": [a]}) is True
    assert os.listdir(os.path.dirname(a)) == [os.path.basename(a)]


def test_a_file_put_in_its_place_stays_the_owners_once_rewritten(isolated, monkeypatch):
    rb_chd = _worker(monkeypatch)
    a = _nsz(os.path.join(rommlib.ROMS_ROOT, "switch", "A.nsz"))
    rommlib.Library().mark(ROM, "switch", [a], files=[a])
    os.remove(a)
    _nsz(a, seed=3)
    os.utime(a, (1, 1))
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [a], "roots": [a]}) is True
    assert not rommlib.Library().downloaded(ROM)


@pytest.mark.parametrize("recorded", [True, False])
def test_compare_takes_a_rewritten_game_for_roms(isolated, monkeypatch, recorded):
    rb_chd = _worker(monkeypatch)
    a = _nsz(os.path.join(rommlib.ROMS_ROOT, "switch", "A.nsz"))
    rom = dict(ROM, fs_size_bytes=os.path.getsize(a), sha1_hash="ab" * 20)
    if recorded:
        rommlib.Library().mark(rom, "switch", [a], files=[a])

    def status():
        got = rommlib.compare_games([rom], rommlib.Library().snapshot(), rommlib.local_games("switch"), "switch")
        return [i["status"] for i in got["items"]]
    assert status() == ["matches"]
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [a], "roots": [a]}) is True
    assert os.path.getsize(a) != rom["fs_size_bytes"] and status() == ["matches"]
    with open(a, "r+b") as f:
        f.truncate(os.path.getsize(a) // 2)
    assert status() == ["differs"]


def test_a_rewrite_never_touches_a_paused_download_of_the_same_file(isolated, monkeypatch):
    rb_chd = _worker(monkeypatch)
    a = _nsz(os.path.join(rommlib.ROMS_ROOT, "switch", "A.nsz"))
    with open(a + ".part", "wb") as f:
        f.write(b"d" * 5000)
    assert rb_chd.convert({"system": "switch", "mode": "nsz", "sources": [a], "roots": [a]}) is True
    assert open(a + ".part", "rb").read() == b"d" * 5000
    assert sorted(os.listdir(os.path.dirname(a))) == ["A.nsz", "A.nsz.part"]


@pytest.mark.parametrize("raw", [b"\0" * 0x100 + b"HEAD", b"\0" * 0x100 + b"HEAD" + b"\xff" * 1000])
def test_a_garbled_xcz_is_damaged_not_a_crash(isolated, raw):
    import rb_chd_plan
    p = os.path.join(rommlib.ROMS_ROOT, "switch", "x.xcz")
    os.makedirs(os.path.dirname(p))
    open(p, "wb").write(raw)
    assert rommlib.nsz_quick(p)
    rb_chd_plan.candidates(["switch"], skipped=[])


@pytest.mark.parametrize("in_folder", [False, True])
def test_activity_says_set_up_only_once_it_is(isolated, in_folder):
    a = _nsz(os.path.join(rommlib.ROMS_ROOT, "switch", "A" if in_folder else "", "A.nsz"))
    lib = rommlib.Library()
    lib.mark(ROM, "switch", [os.path.dirname(a) if in_folder else a], files=[a])
    assert rommlib.chd_status("gone.json", lib, 9, "nsz") is None
    rommlib.make_playable(a)
    assert rommlib.chd_status("gone.json", lib, 9, "nsz") == "done"
