"""A Wii U game's update and DLC that RomM keeps (folders of files, or zips of them, in its update/ and
dlc/ folders) are fetched and written into Cemu's storage (saves/wiiu/usr/title/0005000e/<id> and
0005000c/<id>) by the app, as Cemu's own installer leaves them: code, content and meta, decrypted. A
title kept decrypted is copied; one kept as eShop packages (title.tmd, title.tik, .app) is decrypted
with the owner's own common key, every block checked. Only this game's, the newest only, never over a
title the app didn't put there, never while a game runs; the fetched files go once the title is in,
and Remove its update and DLC (or deleting the game) takes exactly what was written.

Every title and key here is made up (tools/wiiu-tools/mkdisc.py builds the encrypted ones)."""
import hashlib
import io
import json
import os
import struct
import sys
import threading
import zipfile

import pytest

import rommlib

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(APP, "tools", "wiiu-tools"))
pytest.importorskip("cryptography")
import mkdisc  # noqa: E402

from test_3ds_install import _Resp  # noqa: E402

KEYS = {"disc": bytes(range(1, 17)), "title": bytes(range(17, 33)), "common": bytes(range(33, 49))}     # made up
GAME = "%016x" % mkdisc.TITLE_ID
LOW = GAME[8:]
UPDATE, DLC = "0005000e" + LOW, "0005000c" + LOW
FOLDER, DISC = "Lorem Ipsum (World)", "Lorem Ipsum (World).wux"
EXTS = {".rpx", ".wua", ".wud", ".wuhb", ".wux"}


def app_xml(title, version):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<app type="complex" access="777">\n'
            '  <title_id type="hexBinary" length="8">%s</title_id>\n'
            '  <title_version type="hexBinary" length="2">%04X</title_version>\n</app>\n' % (title.upper(), version)).encode()


META = b'<?xml version="1.0" encoding="utf-8"?>\n<menu type="complex" access="777">\n' \
       b'  <title_id type="hexBinary" length="8">%s</title_id>\n  <longname_en type="string" length="512">Lorem Ipsum</longname_en>\n</menu>\n'


def title(tid=UPDATE, version=0x50, fill=b"u", big=False):
    """A decrypted title's files: {path: bytes}."""
    return {"code/app.xml": app_xml(tid, version), "code/cos.xml": b'<?xml version="1.0"?><app/>\n',
            "code/lorem.rpx": fill * 3000, "meta/meta.xml": META % tid.upper().encode(),
            "content/data/ipsum.bin": (fill + b"!") * (mkdisc.DATA * 9 if big else 700),
            "content/dolor.txt": b"dolor sit amet " * 40, "content/empty.bin": b""}


def packages(files, tid=UPDATE, version=0x50, keys=KEYS):
    """The same title as the eShop serves it: {name: bytes} of title.tmd, title.tik and three contents (the
    file table; code and meta in one plain stream; content in hashed blocks), with one file that is only
    a link to the game's own (never part of an update)."""
    streams, layout = {1: bytearray(), 2: bytearray()}, []
    for path, data in sorted(files.items()):
        c = 2 if path.startswith("content/") else 1
        streams[c] += b"\0" * ((-len(streams[c])) % mkdisc.OFFSET_FACTOR)
        layout.append((path, len(streams[c]), len(data), c, False))
        streams[c] += data
    layout.append(("content/of the game.bin", 0, 64, 2, True))
    fst = mkdisc._Fst().build(sorted(layout), [(0, 0, 0), (0, len(streams[1]), 0), (0, len(streams[2]), 2)])
    key = keys["title"]
    apps = [mkdisc._enc(key, b"\0" * 16, mkdisc._pad(fst, 16)), mkdisc._raw_cluster(key, 1, bytes(streams[1])),
            mkdisc._hashed_cluster(key, bytes(streams[2]))]
    plain = [fst, bytes(streams[1]), b"h3"]
    tmd = bytearray(0xB04 + 3 * 0x30)
    tmd[0:4], tmd[0x18C:0x194] = b"\x00\x01\x00\x04", bytes.fromhex(tid)
    struct.pack_into(">HH", tmd, 0x1DC, version, 3)
    for i in range(3):
        struct.pack_into(">IHHQ", tmd, 0xB04 + i * 0x30, 0x10 + i, i, 0x2003 if i == 2 else 0x2001, len(plain[i]))
        tmd[0xB04 + i * 0x30 + 16:0xB04 + i * 0x30 + 36] = hashlib.sha1(plain[i]).digest()
    out = {"title.tmd": bytes(tmd), "title.tik": mkdisc.ticket(keys, int(tid, 16)), "title.cert": b"c" * 64}
    out.update({"%08x.app" % (0x10 + i): a for i, a in enumerate(apps)})
    out["00000012.h3"] = b"h" * 20
    return out


def zipped(files, top="Lorem v80/"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            z.writestr(top + name, body)
    return buf.getvalue()


def under(folder, files):
    """[(relative path, bytes)] of a title's files kept in that folder of update/ or dlc/."""
    return [((folder + "/" if folder else "") + p, b) for p, b in sorted(files.items())]


def wua(*titles):
    """A .wua as far as its file list goes (a ZArchive's names and tree before its footer): one folder
    per title, "<title id>_v<version>", each holding one file."""
    names, tree = bytearray(), [(0, 1, len(titles))]
    for i, t in enumerate(titles):
        tree.append((len(names), 1 + len(titles) + i, 1))
        names += bytes([len(t)]) + t.encode()
    for _ in titles:
        tree.append((len(names) | 0x80000000, 0, 5))
    names += b"\x01x"
    body = b"data!" + bytes(names) + b"".join(struct.pack(">IIII", a, b, c, 0) for a, b, c in tree)
    foot = bytearray(144)
    struct.pack_into(">QQQQ", foot, 32, 5, len(names), 5 + len(names), len(tree) * 16)
    foot[-4:] = rommlib.ZAR_MAGIC.to_bytes(4, "big")
    return body + bytes(foot)


class _Api:
    base = "http://romm"

    def __init__(self, detail, bodies):
        self.detail, self.bodies, self.s = detail, bodies, self

    def rom(self, rid):
        return self.detail

    def firmware(self, pid):
        return []

    gone = ()                                                                 # file ids RomM can't give right now

    def get(self, url, headers=None, **k):
        fid = int(url.split("/api/roms/")[1].split("/")[0])
        r = _Resp(self.bodies[fid])
        r.status_code = 404 if fid in self.gone else 200
        return r


def _rom(game, update=(), dlc=()):
    """RomM's record of the game as a folder holding its disc, update/ and dlc/: [(path there, bytes)]."""
    top = "wiiu/" + FOLDER
    files = [{"id": 70, "file_name": DISC, "full_path": "%s/%s" % (top, DISC), "file_size_bytes": len(game), "category": "game"}]
    bodies = {70: game}
    for cat, got in (("update", update), ("dlc", dlc)):
        for rel, body in got:
            fid = 71 + len(bodies)
            files.append({"id": fid, "file_name": rel.split("/")[-1], "full_path": "%s/%s/%s" % (top, cat, rel),
                          "file_size_bytes": len(body), "category": cat})
            bodies[fid] = body
    rom = {"id": 7, "name": "Lorem Ipsum", "fs_name": FOLDER, "fs_name_no_ext": FOLDER, "fs_extension": "", "full_path": top,
           "has_multiple_files": True, "fs_size_bytes": sum(len(b) for b in bodies.values()), "files": files}
    return rom, bodies


@pytest.fixture(scope="module")
def disc(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("disc") / "d.wux")
    mkdisc.make_disc(p, KEYS, wux=True)
    with open(p, "rb") as f:
        return f.read()


def _key(name, key):
    os.makedirs(rommlib.wiiu_keys_dir(), exist_ok=True)
    with open(os.path.join(rommlib.wiiu_keys_dir(), name), "wb") as f:
        f.write(key)


@pytest.fixture
def box(isolated, monkeypatch):
    """A box with Cemu on it, the game's disc key here, no game running."""
    monkeypatch.setattr(rommlib, "cemu_ready", lambda: True)
    monkeypatch.setattr(rommlib, "cemu_running", lambda: False)
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    _key("lorem.key", KEYS["disc"])
    return isolated


def _downloader(rom, bodies, cfg=None):
    d = rommlib.Downloader.__new__(rommlib.Downloader)     # no worker thread
    d.api, d.cfg, d.es, d.unopenable = _Api(rom, bodies), dict(rommlib.DEFAULT_CONFIG, **(cfg or {})), {"wiiu": set(EXTS)}, {}
    d.library, d.persist, d.qlock, d.cv = rommlib.Library(), False, threading.Lock(), threading.Condition()
    d.hold, d.rate_limit, d.unpacking_bytes, d.jobs, d._closed = False, 0, 0, [], False
    return d


def _get(rom, bodies, extras=True, d=None):
    """Download the game with its update and DLC (extras: "only" for Get its update and DLC)."""
    d = d or _downloader(rom, bodies)
    d.api = _Api(rom, bodies)
    j = rommlib.Job(dict(rom, _extras=extras), "wiiu")
    d.jobs.append(j)
    d._post(j, d._process(j))
    return d, j


def _tree(root):
    out = {}
    for dp, _, names in os.walk(root):
        for n in names:
            with open(os.path.join(dp, n), "rb") as f:
                out[os.path.relpath(os.path.join(dp, n), root).replace(os.sep, "/")] = f.read()
    return out


def _cemu():
    """{title id high/low/path: bytes} of every file in Cemu's title storage."""
    return _tree(rommlib.cemu_titles())


def _in_cemu(tid, files):
    """Cemu holds exactly these files of the title."""
    pre = "%s/%s/" % (tid[:8], tid[8:])
    return {k[len(pre):]: v for k, v in _cemu().items() if k.startswith(pre)} == files


def _waiting():
    return sorted(_tree(rommlib.wiiu_root()))


def _files(rom, d=None):
    return rommlib.romm_extra_files(rom, "wiiu", d.cfg if d else {})


UP, ADDON = title(), title(DLC, 0x20, b"d")
BOTH = dict(update=under("Lorem v80", UP), dlc=under("Lorem DLC", ADDON))


# ---------------------------------------------------------------- which files

def test_they_are_fetched_only_where_cemu_is_and_only_the_files_of_a_title(box, disc, monkeypatch):
    rom, _ = _rom(disc, under("Lorem v80", UP) + [("Notes.txt", b"x"), ("Lorem v81.wua", b"w")],
                  under("packs/Lorem DLC", packages(ADDON, DLC)) + [("Lorem.zip", b"z"), ("deep/Other.zip", b"z")])
    got = _files(rom)
    assert {f["group"] for f in got} == {"update/Lorem v80", "dlc/packs/Lorem DLC", "dlc/Lorem.zip"}
    assert len(got) == len(UP) + len(packages(ADDON, DLC)) + 1
    f = next(f for f in got if f["file_name"] == "ipsum.bin")
    assert rommlib.extras_dest(rom, f, rommlib.extras_home("wiiu")) == os.path.join(
        rommlib.wiiu_root(), FOLDER, "update", "Lorem v80", "content", "data", "ipsum.bin")
    assert rommlib.extras_about(got) == "Update and 2 DLC"                     # titles, not their hundreds of files
    assert len(rommlib.romm_extras_shown(rom, "wiiu")) == len(got) + 3            # shown, as before
    monkeypatch.setattr(rommlib, "cemu_ready", lambda: False)
    assert _files(rom) == []


def test_only_the_newest_update_when_every_name_gives_its_version(box, disc):
    rom, _ = _rom(disc, under("Lorem (v64)", title(version=0x40)) + under("Lorem (v80)", UP) + [("Lorem v32.zip", b"z")])
    assert {f["group"] for f in _files(rom)} == {"update/Lorem (v80)"}
    rom, _ = _rom(disc, under("Lorem (v64)", title(version=0x40)) + under("Lorem (newest)", UP))
    assert {f["group"] for f in _files(rom)} == {"update/Lorem (v64)", "update/Lorem (newest)"}     # (the version inside decides)


def test_a_folder_says_what_title_it_holds_and_a_game_its_own(box, disc, tmp_path):
    for name, body in list(UP.items()) + [("p/" + n, b) for n, b in packages(ADDON, DLC, 0x21).items()]:
        os.makedirs(os.path.dirname(str(tmp_path / "t" / name)), exist_ok=True)
        (tmp_path / "t" / name).write_bytes(body)
    assert rommlib.title_info(str(tmp_path / "t")) == {"title": UPDATE, "version": 0x50, "form": "files"}
    assert rommlib.title_info(str(tmp_path / "t" / "p")) == {"title": DLC, "version": 0x21, "form": "packages"}
    assert rommlib.title_roots(str(tmp_path)) == [str(tmp_path / "t")]       # (nothing is looked for inside a title)
    os.remove(str(tmp_path / "t" / "code" / "cos.xml"))                      # Cemu takes no title without it
    assert rommlib.title_info(str(tmp_path / "t")) is None
    game = tmp_path / "roms" / "wiiu" / DISC
    os.makedirs(str(game.parent), exist_ok=True)
    game.write_bytes(disc)
    assert rommlib.wiiu_game_title([str(game)]) == GAME                      # from its partition table, with its key
    os.remove(os.path.join(rommlib.wiiu_keys_dir(), "lorem.key"))
    assert rommlib.wiiu_game_title([str(game.parent)]) is None
    packed = tmp_path / "roms" / "wiiu" / "Amet.wua"                         # (a disc's update came into it: the game's own folder counts)
    packed.write_bytes(wua("0005000e1f00d200_v80", "000500001f00d200_v0"))
    assert rommlib.wiiu_game_title([str(packed)]) == "000500001f00d200"
    loose = tmp_path / "roms" / "wiiu" / "Dolor" / "code"
    os.makedirs(str(loose))
    (loose / "app.xml").write_bytes(app_xml("00050000" + "1f00d100", 0))
    assert rommlib.wiiu_game_title([str(loose.parent)]) == "000500001f00d100"


# ---------------------------------------------------------------- installing

def test_the_game_then_its_update_and_dlc_go_into_cemu_and_the_fetched_files_go(box, disc):
    rom, bodies = _rom(disc, **BOTH)
    d, j = _get(rom, bodies)
    assert j.state == rommlib.Job.DONE and j.message == "Ready to play", j.message
    assert _in_cemu(UPDATE, UP) and _in_cemu(DLC, ADDON) and _waiting() == []
    assert os.listdir(rommlib.wiiu_root()) == []                              # (its emptied folders too)
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    assert os.path.isfile(os.path.join(str(box), "roms", "wiiu", FOLDER, DISC))
    assert not os.path.exists(os.path.join(str(box), "roms", "wiiu", FOLDER, "update"))    # never in roms/


def test_get_its_update_and_dlc_installs_them_for_a_game_thats_here(box, disc):
    rom, bodies = _rom(disc, **BOTH)
    d, _ = _get(rom, bodies, extras=None)
    assert _cemu() == {} and not rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    d, j = _get(rom, bodies, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and j.message == "Update and 1 DLC ready", j.message
    assert _in_cemu(UPDATE, UP) and _in_cemu(DLC, ADDON) and _waiting() == []
    d, j = _get(rom, bodies, extras="only", d=d)                              # again: nothing to fetch, nothing changes
    assert j.state == rommlib.Job.DONE and _in_cemu(UPDATE, UP) and _waiting() == []


def test_a_title_whose_folders_are_named_in_another_case_goes_in_under_cemus_names(box, disc):
    odd = {"Code/APP.XML": "code/app.xml", "Code/Cos.xml": "code/cos.xml", "META/Meta.XML": "meta/meta.xml"}
    kept = {next((k for k, v in odd.items() if v == p), p.replace("content/", "Content/").replace("code/", "Code/")): b
            for p, b in UP.items()}
    rom, bodies = _rom(disc, under("Lorem v80", kept))
    assert len(_files(rom)) == len(UP)
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play", j.message
    assert _in_cemu(UPDATE, UP) and _waiting() == []          # (lower case, as Cemu looks for them; a file's own name inside is kept)
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")


def test_a_title_one_of_whose_files_didnt_download_is_never_installed_in_part(box, disc, monkeypatch):
    """It went into Cemu without that file (only its three .xml files were asked for), and the next Get
    fetched the one file alone and could do nothing with it: a broken title, for good."""
    rom, bodies = _rom(disc, **BOTH)
    lost = next(f["id"] for f in rom["files"] if f["full_path"].endswith("update/Lorem v80/content/data/ipsum.bin"))
    monkeypatch.setattr(_Api, "gone", (lost,))
    d, j = _get(rom, bodies)
    assert j.state == rommlib.Job.DONE and "ipsum.bin didn't download" in j.message, j.message
    assert _in_cemu(DLC, ADDON) and not any(k.startswith("0005000e") for k in _cemu())      # (the DLC is whole: it's in)
    assert len(_waiting()) == len(UP) - 1 and not rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    rommlib._pending_note(rom, "wiiu")                                         # the retry of a waiting install: no more than Get
    assert d.install_pending() == 1 and not any(k.startswith("0005000e") for k in _cemu())
    assert len(_waiting()) == len(UP) - 1
    monkeypatch.setattr(_Api, "gone", ())
    d, j = _get(rom, bodies, extras="only", d=d)                              # RomM gives it now: the title is whole, and goes in
    assert j.message == "Update and 1 DLC ready", j.message
    assert _in_cemu(UPDATE, UP) and _in_cemu(DLC, ADDON) and _waiting() == []
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")


def test_eshop_packages_are_decrypted_with_the_owners_common_key(box, disc):
    _key("common.key", KEYS["common"])
    big = title(big=True)                                                     # (more than 16 hashed blocks)
    rom, bodies = _rom(disc, under("Lorem v80", packages(big)), under("", packages(ADDON, DLC, 0x20)))
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play", j.message
    assert _in_cemu(UPDATE, big) and _in_cemu(DLC, ADDON) and _waiting() == []    # (never the link to the game's file)
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")


def test_packages_stay_as_they_came_with_no_common_key_and_go_in_once_its_here(box, disc):
    rom, bodies = _rom(disc, under("Lorem v80", packages(UP)))
    d, j = _get(rom, bodies)
    assert "Lorem v80 stays packed: no Wii U common key for it" in j.message, j.message
    assert _cemu() == {} and len(_waiting()) == len(packages(UP))
    assert not rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    assert not os.path.exists(rommlib.cemu_title_dir(UPDATE) + ".installing")
    _key("common.key", KEYS["common"])
    d, j = _get(rom, bodies, extras="only", d=d)
    assert j.message == "Update ready" and _in_cemu(UPDATE, UP) and _waiting() == []


def test_the_owners_keys_are_asked_of_romm_once_when_none_opens_the_packages(box, disc):
    rom, bodies = _rom(disc, under("Lorem v80", packages(UP)))
    d, _ = _get(rom, bodies, extras=None)
    asked = []

    def fetch():
        asked.append(1)
        _key("common.key", KEYS["common"])
        return True
    j = rommlib.Job(dict(rom, _extras="only"), "wiiu")
    d._fetch_extras(j, rom, _files(rom, d))
    titles, failed = rommlib.install_wiiu(rom, j.extras_wrote, game=GAME, fetch=fetch)
    assert (titles, failed, asked) == ([UPDATE], [], [1]) and _in_cemu(UPDATE, UP)


@pytest.mark.parametrize("which,why", [("00000012.app", "is damaged"), ("00000011.app", "is damaged"),
                                        ("00000010.app", "is damaged"), ("title.tik", "can't read it")])
def test_damaged_packages_are_kept_and_nothing_of_them_reaches_cemu(box, disc, which, why):
    _key("common.key", KEYS["common"])
    pk = packages(title(big=True))
    bad = bytearray(pk[which])
    bad[{"00000012.app": mkdisc.BLOCK * 3 + 0x500, "00000011.app": 0x100, "00000010.app": 0x30, "title.tik": 0x1DD}[which]] ^= 0xFF
    rom, bodies = _rom(disc, under("Lorem v80", dict(pk, **{which: bytes(bad)})))
    d, j = _get(rom, bodies)
    assert "Lorem v80 stays packed" in j.message and why in j.message, j.message
    assert _cemu() == {} and len(_waiting()) == len(pk)
    assert not os.path.exists(os.path.join(rommlib.cemu_mlc(), "usr"))      # (not even the folders made for it)


def test_a_zip_of_a_title_is_unpacked_installed_and_deleted(box, disc):
    _key("common.key", KEYS["common"])
    evil = zipped(dict(ADDON, **{"../../../outside.bin": b"x"}), top="")
    rom, bodies = _rom(disc, [("Lorem v80.zip", zipped(packages(UP)))], [("Lorem DLC.zip", evil)])
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play", j.message
    assert _in_cemu(UPDATE, UP) and _in_cemu(DLC, ADDON) and _waiting() == []
    assert not os.path.exists(os.path.join(str(box), "outside.bin")) and os.listdir(rommlib.wiiu_root()) == []
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")


def test_a_zip_that_holds_no_title_or_is_damaged_is_kept(box, disc):
    rom, bodies = _rom(disc, [("Lorem v80.zip", zipped({"readme.txt": b"x"}))], [("Lorem DLC.zip", b"PK not a zip")])
    d, j = _get(rom, bodies)
    assert "stays packed" in j.message and _cemu() == {} and _waiting() == ["Lorem Ipsum (World)/dlc/Lorem DLC.zip",
                                                                             "Lorem Ipsum (World)/update/Lorem v80.zip"]


# ---------------------------------------------------------------- only this game's, never over another's

@pytest.mark.parametrize("tid", ["0005000e1f00d100", GAME, "0005000210abcd00"])
def test_a_title_of_another_game_or_one_thats_no_update_or_dlc_is_refused(box, disc, tid):
    rom, bodies = _rom(disc, under("Lorem v80", title(tid)))
    d, j = _get(rom, bodies)
    assert "Lorem v80 stays packed: isn't an update or an add-on" in j.message, j.message
    assert _cemu() == {} and len(_waiting()) == len(UP)


def test_for_a_game_whose_title_cant_be_read_nothing_is_installed_and_the_files_are_kept(box, disc):
    os.remove(os.path.join(rommlib.wiiu_keys_dir(), "lorem.key"))            # (a disc with no key here)
    rom, bodies = _rom(disc, **BOTH)
    d, j = _get(rom, bodies)
    assert "stays packed: can't read it (%s)" % FOLDER in j.message, j.message
    assert _cemu() == {} and len(_waiting()) == len(UP) + len(ADDON)


def test_a_title_cemu_holds_that_the_app_didnt_put_there_is_never_written_over(box, disc):
    theirs = os.path.join(rommlib.cemu_title_dir(UPDATE), "code")
    os.makedirs(theirs)
    with open(os.path.join(theirs, "app.xml"), "wb") as f:
        f.write(app_xml(UPDATE, 0x10))
    rom, bodies = _rom(disc, **BOTH)
    d, j = _get(rom, bodies)
    assert "Lorem v80 stays packed: is in Cemu already (usr/title/0005000e/%s)" % LOW in j.message, j.message
    assert _in_cemu(UPDATE, {"code/app.xml": app_xml(UPDATE, 0x10)}) and _in_cemu(DLC, ADDON)
    assert len(_waiting()) == len(UP) and not rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    assert rommlib.remove_extras(rom) > 0                                     # the DLC and the fetched files, never theirs
    assert _cemu() == {"0005000e/%s/code/app.xml" % LOW: app_xml(UPDATE, 0x10)} and _waiting() == []


def test_with_no_room_nothing_is_written(box, disc, monkeypatch):
    rom, bodies = _rom(disc, **BOTH)
    d, _ = _get(rom, bodies, extras=None)
    monkeypatch.setattr(rommlib.Downloader, "_free_bytes", lambda self, p: 100 if "dlc-packages" not in p else 1 << 40)
    d, j = _get(rom, bodies, extras="only", d=d)
    assert "stays packed" in j.message and "more room is needed to install it" in j.message
    assert _cemu() == {} and len(_waiting()) == len(UP) + len(ADDON)


# ---------------------------------------------------------------- never while a game runs

def test_they_are_never_installed_while_a_game_runs_and_go_in_once_it_has_ended(box, disc, monkeypatch):
    rom, bodies = _rom(disc, **BOTH)
    d, _ = _get(rom, bodies, extras=None)
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "/userdata/roms/snes/Dolor.sfc")
    d, j = _get(rom, bodies, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and _cemu() == {}
    assert len(_waiting()) == len(UP) + len(ADDON) and list(rommlib.pending_installs()) == ["7"]
    assert not rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    assert d.install_pending() == 0 and _cemu() == {}
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: "")
    monkeypatch.setattr(rommlib, "cemu_running", lambda: True)
    assert d.install_pending() == 0 and _cemu() == {}                         # Cemu is open
    monkeypatch.setattr(rommlib, "cemu_running", lambda: False)
    assert d.install_pending() == 1 and rommlib.pending_installs() == {}
    assert _in_cemu(UPDATE, UP) and _in_cemu(DLC, ADDON) and _waiting() == []
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    assert os.path.isfile(os.path.join(str(box), "roms", "wiiu", FOLDER, DISC))    # (the game is as it was)


def test_a_game_started_while_one_is_written_stops_it_and_nothing_of_it_stays(box, disc, monkeypatch):
    rom, bodies = _rom(disc, **BOTH)
    d, _ = _get(rom, bodies, extras=None)
    asked = []

    def running(*a, **k):
        asked.append(1)
        return "" if len(asked) < 3 else "/userdata/roms/snes/Dolor.sfc"      # starts once the first title is being written
    monkeypatch.setattr(rommlib, "es_running_game", running)
    monkeypatch.setattr(rommlib.time, "time", lambda t=iter(range(0, 10 ** 6, 5)): next(t))
    d, j = _get(rom, bodies, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and _cemu() == {} and list(rommlib.pending_installs()) == ["7"]
    assert len(_waiting()) == len(UP) + len(ADDON)
    assert not os.path.exists(os.path.join(rommlib.cemu_mlc(), "usr"))


# ---------------------------------------------------------------- which version

def test_of_several_updates_only_the_newest_by_its_own_version_is_installed(box, disc):
    new = title(version=0x60, fill=b"n")
    rom, bodies = _rom(disc, under("Lorem (A)", new) + under("Lorem (B)", UP) + under("Lorem (C)", title(version=0x30)))
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play" and _in_cemu(UPDATE, new) and _waiting() == []      # (the others are deleted too)
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")


def test_an_older_update_never_goes_over_a_newer_one_and_a_newer_one_replaces_the_apps_own(box, disc):
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies)
    old, b2 = _rom(disc, under("Lorem v48", title(version=0x30, fill=b"o")))
    d, j = _get(old, b2, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and _in_cemu(UPDATE, UP) and _waiting() == []
    assert rommlib.extras_on_box(old, _files(old, d), "wiiu")                 # (the newer one stands for it)
    new = title(version=0x51, fill=b"n")
    del new["content/dolor.txt"]                                              # (a file the older one had goes with it)
    newer, b3 = _rom(disc, under("Lorem v81", new))
    d, j = _get(newer, b3, extras="only", d=d)
    assert j.message == "Update ready" and _in_cemu(UPDATE, new) and _waiting() == []
    assert rommlib.remove_extras(rom) > 0 and _cemu() == {}


def test_of_two_dlc_titles_for_the_game_the_newest_goes_in(box, disc):
    more = title(DLC, 0x30, b"m")
    rom, bodies = _rom(disc, dlc=under("Pack 1", ADDON) + under("Pack 2", more))
    d, j = _get(rom, bodies)
    assert j.message == "Ready to play" and _in_cemu(DLC, more) and _waiting() == []


# ---------------------------------------------------------------- removing

def test_remove_takes_exactly_what_was_written_and_never_a_save_or_anothers_title(box, disc):
    mlc = rommlib.cemu_mlc()
    save = os.path.join(mlc, "usr", "save", "00050000", LOW, "user", "80000001", "save.dat")
    other = os.path.join(mlc, "usr", "title", "0005000e", "1f00d100", "code", "app.xml")
    for p in (save, other):
        os.makedirs(os.path.dirname(p))
        with open(p, "wb") as f:
            f.write(b"theirs")
    rom, bodies = _rom(disc, **BOTH)
    d, _ = _get(rom, bodies)
    mine = os.path.join(rommlib.cemu_title_dir(UPDATE), "content", "my notes.txt")
    with open(mine, "wb") as f:
        f.write(b"put here since")
    assert rommlib.remove_extras(rom) == sum(len(b) for b in list(UP.values()) + list(ADDON.values()))
    assert _cemu() == {"0005000e/1f00d100/code/app.xml": b"theirs", "0005000e/%s/content/my notes.txt" % LOW: b"put here since"}
    assert not os.path.exists(rommlib.cemu_title_dir(DLC)) and not os.path.exists(os.path.dirname(rommlib.cemu_title_dir(DLC)))
    assert not os.path.exists(os.path.join(rommlib.cemu_title_dir(UPDATE), "code"))       # (its emptied folders)
    with open(save, "rb") as f:
        assert f.read() == b"theirs"
    assert not rommlib.extras_on_box(rom, _files(rom, d), "wiiu") and rommlib.extras_here(rom) == []


def test_deleting_the_game_takes_its_update_and_dlc_and_leaves_its_saves(box, disc):
    save = os.path.join(rommlib.cemu_mlc(), "usr", "save", "00050000", LOW, "user", "common", "save.dat")
    os.makedirs(os.path.dirname(save))
    open(save, "wb").close()
    rom, bodies = _rom(disc, **BOTH)
    d, _ = _get(rom, bodies)
    d.library.uninstall(rom, "wiiu")
    assert _cemu() == {} and os.path.isfile(save) and os.path.isdir(os.path.join(rommlib.cemu_mlc(), "usr", "save"))
    assert not os.path.exists(os.path.join(str(box), "roms", "wiiu", FOLDER))


def test_a_title_changed_since_the_install_is_no_longer_the_apps(box, disc):
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies)
    changed = os.path.join(rommlib.cemu_title_dir(UPDATE), "code", "lorem.rpx")
    with open(changed, "wb") as f:
        f.write(b"patched by its owner")
    newer, b2 = _rom(disc, under("Lorem v81", title(version=0x51)))
    d, j = _get(newer, b2, extras="only", d=d)
    assert "is in Cemu already" in j.message and len(_waiting()) == len(UP)
    with open(changed, "rb") as f:
        assert f.read() == b"patched by its owner"
    rommlib.remove_extras(rom)
    assert sorted(_cemu()) == ["0005000e/%s/code/lorem.rpx" % LOW]


def test_an_install_that_was_cut_off_is_never_shown_as_installed_and_is_done_again_or_cleared(box, disc, monkeypatch):
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies, extras=None)
    real = rommlib.title_build

    def cut(folder, info, dest, stop=None):
        real(folder, info, dest, stop)
        raise SystemExit("the box went off")                                  # (written beside its place, not moved in yet)
    with monkeypatch.context() as m:
        m.setattr(rommlib, "title_build", cut)
        m.setattr(rommlib, "cemu_rmtree", lambda p: None)                     # (nothing gets to tidy up)
        with pytest.raises(SystemExit):
            _get(rom, bodies, extras="only", d=d)
    work = rommlib.cemu_title_dir(UPDATE) + ".installing"
    assert os.path.isdir(work) and not os.path.exists(rommlib.cemu_title_dir(UPDATE))
    assert not rommlib.extras_on_box(rom, _files(rom, d), "wiiu") and len(_waiting()) == len(UP)
    d2, j = _get(rom, bodies, extras="only", d=d)                             # done again, from the files still here
    assert j.message == "Update ready" and _in_cemu(UPDATE, UP) and not os.path.exists(work) and _waiting() == []


def _killed(fn):
    """Run fn in a copy of this process that ends without a word (the box loses power) where fn makes it."""
    pid = os.fork()
    if pid == 0:
        try:
            fn()
        finally:
            os._exit(1)
    assert os.waitpid(pid, 0)[1] == 0                                         # (it got to where the power went)


@pytest.mark.parametrize("when", ["built", "replacing", "half gone"])
def test_power_lost_while_a_newer_update_replaces_the_apps_older_one_never_shows_the_new_one(box, disc, when):
    """The newer update's files were noted as being in Cemu before it was written, and the older title's
    app.xml was all that was asked for: the new one showed as installed with the old one still there."""
    from romm import extras
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies)
    new = title(version=0x51, fill=b"n")
    newer, b3 = _rom(disc, under("Lorem v81", new))
    to = rommlib.cemu_title_dir(UPDATE)

    def cut():
        real = rommlib.title_build
        if when == "built":                                                   # written beside its place, then dark
            rommlib.title_build = lambda *a, **k: [real(*a, **k), os._exit(0)]
        elif when == "replacing":                                             # noted down, the old one not touched yet
            extras.shutil.rmtree = lambda *a, **k: os._exit(0)
        else:                                                                 # the old one partly deleted
            extras.shutil.rmtree = lambda *a, **k: [os.remove(os.path.join(to, "code", "lorem.rpx")), os._exit(0)]
        _get(newer, b3, extras="only", d=d)
    _killed(cut)
    assert os.path.isdir(to + ".installing") and len(_waiting()) == len(new)
    assert not rommlib.extras_on_box(newer, _files(newer, d), "wiiu")         # never shown as installed
    if when != "half gone":
        assert _in_cemu(UPDATE, UP) and rommlib.extras_on_box(rom, _files(rom, d), "wiiu")   # the old one is, as it is
    if when == "replacing":                                                   # Remove still takes the old one, and what was left
        assert rommlib.remove_extras(rom) > 0
        assert _cemu() == {} and _waiting() == [] and not os.path.exists(os.path.join(rommlib.cemu_titles(), "0005000e"))
        return
    d2, j = _get(newer, b3, extras="only", d=d)                               # Get picks the fetched files up again
    assert j.message == "Update ready", j.message
    assert _in_cemu(UPDATE, new) and _waiting() == [] and not os.path.exists(to + ".installing")
    assert rommlib.extras_on_box(newer, _files(newer, d), "wiiu")
    assert rommlib.remove_extras(rom) > 0 and _cemu() == {}


def test_power_lost_just_after_a_title_took_its_place_is_finished_by_get(box, disc):
    from romm import extras
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies, extras=None)

    def cut():
        real = os.rename
        extras.os.rename = lambda a, b: [real(a, b), os._exit(0) if a.endswith(".installing") else None]
        _get(rom, bodies, extras="only", d=d)
    _killed(cut)
    assert _in_cemu(UPDATE, UP) and len(_waiting()) == len(UP)                # in, the fetched files not gone yet
    assert not rommlib.extras_on_box(rom, _files(rom, d), "wiiu")
    d2, j = _get(rom, bodies, extras="only", d=d)
    assert j.message == "Update ready" and _in_cemu(UPDATE, UP) and _waiting() == []
    assert rommlib.extras_on_box(rom, _files(rom, d), "wiiu")


def test_a_game_started_while_a_newer_update_was_written_keeps_the_older_one_it_runs_with(box, disc, monkeypatch):
    """Nothing asked whether a game ran between the end of the writing and the swap: the older update
    was deleted under a Cemu that had just started with it."""
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies)
    new = title(version=0x51, fill=b"n")
    newer, b3 = _rom(disc, under("Lorem v81", new))
    real, state = rommlib.title_build, {"playing": ""}

    def build(*a, **k):
        out = real(*a, **k)
        state["playing"] = "/userdata/roms/wiiu/Lorem.wua"                    # started as the last piece was written
        return out
    monkeypatch.setattr(rommlib, "title_build", build)
    monkeypatch.setattr(rommlib, "es_running_game", lambda *a, **k: state["playing"])
    d, j = _get(newer, b3, extras="only", d=d)
    assert j.state == rommlib.Job.DONE and _in_cemu(UPDATE, UP)                # the older one, untouched
    assert not os.path.exists(rommlib.cemu_title_dir(UPDATE) + ".installing")
    assert len(_waiting()) == len(new) and list(rommlib.pending_installs()) == ["7"]
    assert not rommlib.extras_on_box(newer, _files(newer, d), "wiiu")
    state["playing"] = ""
    monkeypatch.setattr(rommlib, "cemu_running", lambda: True)                # the same for a Cemu opened by hand meanwhile
    assert d.install_pending() == 0 and _in_cemu(UPDATE, UP)
    monkeypatch.setattr(rommlib, "cemu_running", lambda: False)
    monkeypatch.setattr(rommlib, "title_build", real)
    assert d.install_pending() == 1 and _in_cemu(UPDATE, new) and _waiting() == []


def test_remove_clears_what_a_cut_off_install_left(box, disc, monkeypatch):
    rom, bodies = _rom(disc, [("Lorem v80.zip", zipped(UP))])
    d, _ = _get(rom, bodies, extras=None)
    real = rommlib.title_build

    def cut(folder, info, dest, stop=None):
        real(folder, info, dest, stop)
        raise SystemExit("the box went off")
    with monkeypatch.context() as m:
        m.setattr(rommlib, "title_build", cut)
        m.setattr(rommlib, "cemu_rmtree", lambda p: None)
        with pytest.raises(SystemExit):
            _get(rom, bodies, extras="only", d=d)
    to = rommlib.cemu_title_dir(UPDATE)
    assert os.path.isdir(to + ".installing") and len(_waiting()) > 1
    # the record as a box that went off leaves it (here the failed install got to take its claim back)
    store = os.path.join(rommlib.DATA_DIR, "extras.json")
    with open(store) as f:
        got = json.load(f)
    got["7"].update(installing=[to], dirs=[os.path.dirname(to)])
    with open(store, "w") as f:
        json.dump(got, f)
    assert rommlib.remove_extras(rom) > 0
    assert _waiting() == [] and not os.path.exists(os.path.join(rommlib.cemu_titles(), "0005000e"))


# ---------------------------------------------------------------- a title of thousands of files

def _many(games=3, folders=4, each=60):
    """extras.json holding that many games' titles in Cemu, as the app records them; the folders of each."""
    from romm import extras
    got, dirs = {}, {}
    for g in range(games):
        to, files = os.path.join(rommlib.cemu_titles(), "0005000e", "1f00d2%02x" % g), {}
        for n in range(folders):
            d = os.path.join(to, "content", "d%d" % n)
            os.makedirs(d)
            for i in range(each):
                with open(os.path.join(d, "f%d" % i), "wb") as f:
                    f.write(b"x" * 10)
                files[os.path.join(d, "f%d" % i)] = extras._sig(os.path.join(d, "f%d" % i))
        got[str(100 + g)] = {"name": "x", "files": files, "dirs": [to, os.path.join(to, "content")] + [
            os.path.join(to, "content", "d%d" % n) for n in range(folders)]}
        dirs[str(100 + g)] = to
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    with open(os.path.join(rommlib.DATA_DIR, "extras.json"), "w") as f:
        json.dump(got, f)
    return got, dirs


def test_what_is_here_of_a_title_is_looked_up_once_a_folder_not_once_a_file(box, monkeypatch):
    """Whether a file is in one of the app's folders resolves links against every such folder: asked for
    each of a title's thousands of files it froze a game's menu and took the lists most of a minute."""
    from romm import extras
    got, dirs = _many(games=3, folders=4, each=60)
    asked, stats, real_path, real_sig = [], [], os.path.realpath, extras._sig
    monkeypatch.setattr(os.path, "realpath", lambda p, *a, **k: asked.append(p) or real_path(p, *a, **k))
    monkeypatch.setattr(extras, "_sig", lambda p: stats.append(p) or real_sig(p))
    few = 4 + 30                                                              # a game's folders, and the app's own

    def cost(fn):
        del asked[:], stats[:]
        out = fn()
        return out, len(asked), len(stats)
    held, roots, _ = cost(rommlib.extras_held)
    assert held == {"100": 2400, "101": 2400, "102": 2400} and roots <= 3 * 4 + 30
    one, roots, looked = cost(lambda: rommlib.extras_held("101"))
    assert one == {"101": 2400} and roots <= few and looked == 240            # (only that game's files)
    size, roots, looked = cost(lambda: rommlib.Library.install_bytes({"id": 101}, "wiiu"))
    assert size == 2400 and roots <= few and looked == 240                    # a game's menu: its own files only
    here, roots, _ = cost(lambda: rommlib.extras_here({"id": 100}))
    assert len(here) == 240 and roots <= few
    mine, roots, _ = cost(lambda: extras._wiiu_mine(got["100"], dirs["100"]))
    assert mine is True and roots <= few
    with open(os.path.join(dirs["100"], "content", "d0", "f0"), "wb") as f:   # (one changed since: no longer all the app's)
        f.write(b"changed")
    assert extras._wiiu_mine(got["100"], dirs["100"]) is False and rommlib.extras_held("100") == {"100": 2390}
    freed, roots, _ = cost(lambda: rommlib.remove_extras({"id": 101}))
    assert freed == 2400 and roots < 240 and not os.path.exists(dirs["101"]) and os.path.isdir(dirs["102"])


def test_a_title_of_many_files_is_noted_down_a_title_at_a_time_not_a_file_at_a_time(box, disc, monkeypatch):
    """extras.json was written whole once for every file fetched: a title of thousands took ever longer."""
    real, writes = rommlib.atomic_write_json, []

    def write(path, data, *a, **k):
        writes.append(os.path.basename(path))
        return real(path, data, *a, **k)
    counts = []
    for extra in (3, 40):
        monkeypatch.setattr(rommlib, "atomic_write_json", real)
        rommlib.remove_extras({"id": 7})
        more = dict(UP, **{"content/more/f%d.bin" % i: b"m" * 5 for i in range(extra)})
        rom, bodies = _rom(disc, under("Lorem v80", more), under("Lorem DLC", ADDON))
        d, _ = _get(rom, bodies, extras=None)
        monkeypatch.setattr(rommlib, "atomic_write_json", write)
        del writes[:]
        d, j = _get(rom, bodies, extras="only", d=d)
        assert j.message == "Update and 1 DLC ready" and _in_cemu(UPDATE, more) and _waiting() == []
        counts.append(writes.count("extras.json"))
    assert counts[0] == counts[1] and counts[0] <= 16, counts


def test_files_a_fetch_the_box_went_off_during_left_are_the_apps_and_are_fetched_again(box, disc):
    """A title's files are noted down together once they're all here; the ones a power cut left before
    that are known by the list made before they were fetched, never taken for files of the owner's."""
    rom, bodies = _rom(disc, under("Lorem v80", UP))
    d, _ = _get(rom, bodies, extras=None)
    dests = [rommlib.extras_dest(rom, f, rommlib.wiiu_root()) for f in _files(rom, d)]
    theirs = dests[0]                                                         # (one the owner put there: never the app's)
    os.makedirs(os.path.dirname(theirs))
    with open(theirs, "wb") as f:
        f.write(b"theirs")
    assert rommlib.extras_fetching(rom, dests) == set()
    for p in dests[1:3]:                                                      # two landed, then the box went off
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"half a title")
    assert rommlib.extras_fetching(rom, dests) == set(dests[1:3])
    d, j = _get(rom, bodies, extras="only", d=d)
    assert "was there already" in j.message and _cemu() == {}                 # (the owner's file: the title isn't whole)
    with open(dests[1], "rb") as f:
        assert f.read() == bodies[next(x["id"] for x in _files(rom, d) if rommlib.extras_dest(rom, x, rommlib.wiiu_root()) == dests[1])]
    for p in dests[1:3]:                                                      # cut off again: Remove takes them, never the owner's
        os.remove(p)
        with open(p, "wb") as f:
            f.write(b"half a title")
    store = os.path.join(rommlib.DATA_DIR, "extras.json")
    with open(store) as f:
        got = json.load(f)
    got["7"]["files"] = {k: v for k, v in got["7"]["files"].items() if k not in dests[1:3]}
    got["7"]["fetching"] = dests[1:3]
    with open(store, "w") as f:
        json.dump(got, f)
    rommlib.remove_extras(rom)
    assert _waiting() == [os.path.relpath(theirs, rommlib.wiiu_root()).replace(os.sep, "/")]


# ---------------------------------------------------------------- what the menus say

def test_the_menus_say_they_are_installed_for_cemu_and_where(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    try:
        assert app.extras_where("wiiu") == "saves/wiiu/usr/title"
        assert app.extras_note("wiiu") == "installed for Cemu in saves/wiiu/usr/title"
        went = []
        app.eden_first(lambda: went.append(1), "wiiu")      # (no question about Eden for a Wii U game)
        assert went == [1] and app.modal is None
    finally:
        rb.apply_theme("default")


def test_what_is_still_to_get_is_only_what_isnt_in_cemu(box, disc):
    """With the update in and the DLC still packed (no common key), Get its update and DLC has only the
    DLC left to do: the update isn't counted or fetched again."""
    rom, bodies = _rom(disc, update=under("Lorem v80", UP), dlc=under("Lorem DLC", packages(ADDON, DLC, 0x20)))
    d, j = _get(rom, bodies)
    files = _files(rom, d)
    left = rommlib.extras_missing(rom, files, "wiiu")
    assert left and {f["category"] for f in left} == {"dlc"}
    assert not rommlib.extras_on_box(rom, files, "wiiu")
    assert rommlib.extras_about(left) == "1 DLC"
