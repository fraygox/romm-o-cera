"""PS4 system modules from a zip in RomM's PS4 firmware to shadPS4's folder (romm/ps4.py).
Every module here is made up."""
import hashlib
import io
import json
import os
import zipfile

import pytest

import rommlib

MAIN = "libSceLibcInternal.sprx"


def _zip(files, folder=""):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, body in files.items():
            z.writestr(folder + n, body)
    return b.getvalue()


def _elf(s):
    return b"\x7fELF" + s.encode() * 50


ONE = {MAIN: _elf("one"), "libSceA.sprx": _elf("a1"), "libSceB.prx": _elf("b1"), "UIProcess.self": _elf("ui")}
TWO = {MAIN: _elf("two!"), "libSceA.sprx": _elf("a2"), "libSceC.sprx": _elf("c2")}


class _Api(rommlib.Api):                     # the real download_firmware over a fake session
    base = "http://romm"

    def __init__(self, *files):
        self.files, self.s, self.status_code, self.headers = files, self, 200, {}

    def firmware(self, pid):
        return [{"id": i, "file_name": n, "file_size_bytes": len(b), "md5_hash": hashlib.md5(b).hexdigest()}
                for i, (n, b) in enumerate(self.files)]

    def get(self, url, **kw):
        self.body = self.files[int(url.split("/api/firmware/")[1].split("/")[0])][1]
        return self

    def iter_content(self, n):
        yield self.body[:100]
        yield self.body[100:]

    def close(self):
        pass


@pytest.fixture
def shad(isolated, tmp_path, monkeypatch):
    """Batocera 44's shadPS4 (one program); shad("43"): 43.1's folder."""
    def make(v="44"):
        p = tmp_path / ("shadps4-" + v)
        p.mkdir() if v == "43" else p.write_bytes(b"")
        monkeypatch.setattr(rommlib, "SHADPS4_BIN", str(p))
    make()
    return make


def _install(*files, **kw):
    api = _Api(*files)
    return rommlib.install_ps4_modules(api, rommlib.ps4_module_zips(api, [1])[0], **kw)


def _there():
    d = rommlib.ps4_modules_dir()
    return {n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}


def _state(*files):
    return rommlib.ps4_modules_state(rommlib.ps4_module_zips(_Api(*files), [1]))


def test_where_each_batoceras_shadps4_looks(shad, monkeypatch):
    configs = os.path.join(rommlib.USERDATA, "system", "configs")
    assert rommlib.ps4_modules_dir() == os.path.join(configs, "shadPS4", "sys_modules")
    os.makedirs(os.path.join(configs, "shadPS4"))
    cfg = os.path.join(configs, "shadPS4", "config.json")
    for own, want in (("", os.path.join(configs, "shadPS4", "sys_modules")), ("/mine", "/mine")):
        with open(cfg, "w") as f:
            json.dump({"General": {"sys_modules_dir": own}}, f)
        assert rommlib.ps4_modules_dir() == want
    shad("43")
    user = os.path.join(configs, "shadps4", "user")
    assert rommlib.ps4_modules_dir() == os.path.join(user, "sys_modules")
    os.makedirs(user)
    for own, want in (("", os.path.join(user, "sys_modules")), ("/mine", "/mine")):
        with open(os.path.join(user, "config.toml"), "w") as f:
            f.write('[General]\nshowSplash = false\nsysModulesPath = "%s"\n' % own)
        assert rommlib.ps4_modules_dir() == want
    monkeypatch.setattr(rommlib, "SHADPS4_BIN", "/nowhere/shadps4")
    assert rommlib.ps4_modules_dir() is None and _state(("m.zip", b""))["offer"] == []
    with pytest.raises(rommlib.RommError, match="isn't on this box"):
        _install(("m.zip", _zip(ONE)))


@pytest.mark.parametrize("v,folder", [("43", ""), ("44", ""), ("44", "11.00/sys_modules/")])
def test_only_the_modules_are_unpacked_flat(shad, v, folder):
    if v == "43":
        shad("43")
    seen = []
    z = ("11.00.zip", _zip(ONE, folder))
    assert _state(z)["state"] == "none" and len(_state(z)["offer"]) == 1
    assert _install(z, progress=lambda *a: seen.append(a)) == 3
    assert _there() == {n: b for n, b in ONE.items() if not n.endswith(".self")}
    assert {s for s, _, _ in seen} == {"Downloading", "Unpacking"} and seen[-1][1] == seen[-1][2]
    assert os.listdir(rommlib.tmp_dir()) == []                       # the zip and the copy are gone
    st = _state(z)
    assert (st["state"], st["count"], st["zip"], st["offer"]) == ("ok", 3, "11.00.zip", [])
    assert rommlib.ps4_modules_state()["state"] == "ok"              # RomM not asked


def test_another_firmware_replaces_the_apps_files_only(shad):
    _install(("9.00.zip", _zip(ONE)))
    d = rommlib.ps4_modules_dir()
    os.mkdir(os.path.join(d, "CUSA00000"))                           # a game's own modules
    with open(os.path.join(d, "libSceA.sprx"), "wb") as f:           # swapped by the user since
        f.write(b"mine")
    two = ("11.00.zip", _zip(TWO))
    assert _state(two)["state"] == "other" and len(_state(two)["offer"]) == 1
    _install(two)
    os.rmdir(os.path.join(d, "CUSA00000"))
    assert _there() == {MAIN: TWO[MAIN], "libSceA.sprx": b"mine", "libSceC.sprx": TWO["libSceC.sprx"]}


def test_modules_put_there_another_way_are_left_whole(shad):
    d = rommlib.ps4_modules_dir()
    os.makedirs(d)
    with open(os.path.join(d, "libSceA.sprx"), "wb") as f:
        f.write(b"mine")
    z = ("11.00.zip", _zip(ONE))
    assert _state(z)["state"] == "yours" and _state(z)["offer"] == []
    with pytest.raises(rommlib.RommError, match="left as they are"):
        _install(z)
    assert _there() == {"libSceA.sprx": b"mine"}


def test_one_cut_off_while_moving_in_is_finished_next_time(shad, monkeypatch):
    real, n = os.replace, []

    def replace(a, b):
        if b.endswith("prx"):
            n.append(b)
            if len(n) == 2:
                raise OSError(5, "Input/output error")
        real(a, b)
    monkeypatch.setattr(os, "replace", replace)
    z = ("11.00.zip", _zip(ONE))
    with pytest.raises(rommlib.RommError, match="not installed"):
        _install(z)
    assert len(_there()) == 1 and _state(z)["state"] == "none" and _state(z)["offer"]
    assert _install(z) == 3 and len(_there()) == 3 and _state(z)["state"] == "ok"


_bad_crc = bytearray(_zip(ONE))
_bad_crc[_bad_crc.index(b"a1a1a1") + 20] ^= 1


@pytest.mark.parametrize("body,why", [
    (_zip({"libSceA.sprx": _elf("a")}), "no PS4 system modules"),
    (_zip(dict(ONE, **{"libSceA.sprx": b"\x4f\x15\x3d\x1d" + b"x" * 90})), "isn't decrypted"),
    (b"PK junk" * 40, "damaged"), (bytes(_bad_crc), "damaged")],
    ids=["no-modules", "locked", "junk", "bad-crc"])            # (not the bytes: a zip holds the time it was made)
def test_a_wrong_zip_changes_nothing(shad, body, why):
    with pytest.raises(rommlib.RommError, match=why):
        _install(("11.00.zip", body))
    assert not os.path.exists(rommlib.ps4_modules_dir()) and os.listdir(rommlib.tmp_dir()) == []


def test_no_room_says_so_before_downloading(shad):
    with pytest.raises(rommlib.RommError, match="Not enough space"):
        _install(("11.00.zip", _zip(ONE)), reserve=1 << 60)


def test_names_in_a_zip_never_leave_the_folder(shad, tmp_path):
    _install(("m.zip", _zip(dict(ONE, **{"../../evil.sprx": _elf("e")}))))
    assert sorted(_there()) == sorted(n for n in ONE if not n.endswith(".self"))


def test_the_highest_version_comes_first():
    api = _Api(("9.00_sys_modules.zip", b""), ("11.00_sys_modules.zip", b""), ("PS4UPDATE.PUP", b""))
    assert [z["file_name"][:2] for z in rommlib.ps4_module_zips(api, [1])] == ["11", "9."]


def test_the_bios_screen_offers_asks_and_installs(shad, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)

    def bg(fn, done=None, err=None):
        try:
            r = fn()
        except rommlib.RommError as e:
            return (err or (lambda e: None))(e)
        if done:
            done(r)
    app.bg = bg
    said = []
    app.toast = lambda msg, color=None, tap=None: said.append(msg)
    app.api = _Api(("11.00.zip", _zip(ONE)))
    app.platforms = [{"id": 1, "_system": "ps4", "name": "PlayStation 4"}]
    app.cfg["keep_free_gb"] = 0
    scr = rb.BiosScreen(app)
    app.push(scr)
    assert [r["system"] for r in scr.items] == ["ps4"] and scr.items[0]["offers"]
    scr.action("ok")
    assert "none come with the app" in app.modal.body and not os.path.exists(rommlib.ps4_modules_dir())
    app.modal.action("ok")
    assert said[-1] == "3 PS4 system modules installed for shadPS4" and app.ps4_job is None
    assert not scr.items[0]["offers"] and scr.items[0]["ps4"]["state"] == "ok"
    scr.draw(app.canvas)
