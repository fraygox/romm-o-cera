"""The user's own prod.keys and title.keys, copied from RomM's Switch firmware to where Eden reads
them (romm/switchkeys.py). Every key here is made up."""
import hashlib
import os
import stat

import pygame
import pytest

import rommlib

PROD = ("; made up\r\nheader_key = %s\r\nmaster_key_00 = %s\r\n" % ("ab" * 32, "cd" * 16)).encode()
PROD2 = PROD + ("master_key_01 = %s\r\n" % ("ef" * 16)).encode()
TITLE = ("%s = %s\n" % ("01" * 16, "23" * 16)).encode()


class _Resp:
    status_code, headers = 200, {}

    def __init__(self, body):
        self.body = body

    def iter_content(self, n):
        yield self.body

    def close(self):
        pass


class _Api(rommlib.Api):                     # the real download_firmware over a fake session
    base = "http://romm"

    def __init__(self, **files):
        self.files = {k.replace("_", "."): v for k, v in files.items()}
        self.s, self.fetched = self, []

    def firmware(self, pid):
        return [{"id": i, "file_name": n, "file_size_bytes": len(b), "md5_hash": hashlib.md5(b).hexdigest()}
                for i, (n, b) in enumerate(self.files.items())] if pid == 7 else []

    def get(self, url, **kw):
        n = list(self.files)[int(url.split("/api/firmware/")[1].split("/")[0])]
        self.fetched.append(n)
        return _Resp(self.files[n])


def _es(tmp_path, monkeypatch, emulator="eden"):
    es = tmp_path / "es_systems.cfg"
    es.write_text('<systemList><system><name>switch</name><path>/userdata/roms/switch</path><extension>.nsp'
                  '</extension><emulators><emulator name="%s"/></emulators></system></systemList>' % emulator)
    monkeypatch.setenv("ROMM_BROWSER_ES_SYSTEMS", str(es))


def _data(*parts):
    d = os.path.join(rommlib.USERDATA, *parts)
    os.makedirs(os.path.join(d, "keys"))
    return os.path.join(d, "keys")


@pytest.fixture
def eden(isolated, tmp_path, monkeypatch):
    _es(tmp_path, monkeypatch)
    return _data("saves", "switch", "eden")


def _read(*p):
    with open(os.path.join(*p), "rb") as f:
        return f.read()


def test_both_files_are_copied_once_and_nothing_else(eden):
    api = _Api(Prod_keys=PROD, title_keys=TITLE, firmware_zip=b"x", dev_keys=PROD)
    r = rommlib.fetch_switch_keys(api, [3, 7])
    assert r["copied"] == ["prod.keys", "title.keys"] and r["folder"] == eden
    assert sorted(os.listdir(eden)) == ["prod.keys", "title.keys"]           # Eden's own spelling, no leftovers
    assert _read(eden, "prod.keys") == PROD and _read(eden, "title.keys") == TITLE
    assert stat.S_IMODE(os.stat(os.path.join(eden, "prod.keys")).st_mode) == 0o600
    api.fetched.clear()
    r = rommlib.fetch_switch_keys(api, [7])
    assert not r["copied"] and not r["yours"] and not api.fetched            # the same already: not fetched again


def test_the_apps_copy_follows_romm_but_the_users_never_changes(eden):
    rommlib.fetch_switch_keys(_Api(prod_keys=PROD), [7])
    assert rommlib.fetch_switch_keys(_Api(prod_keys=PROD2), [7])["copied"] == ["prod.keys"]
    assert _read(eden, "prod.keys") == PROD2
    with open(os.path.join(eden, "prod.keys"), "ab") as f:                   # edited since: the user's now
        f.write(b"; mine\n")
    api = _Api(prod_keys=PROD)
    r = rommlib.fetch_switch_keys(api, [7])
    assert r["yours"] == ["prod.keys"] and not r["copied"] and not api.fetched
    assert _read(eden, "prod.keys") == PROD2 + b"; mine\n"


def test_a_link_of_the_users_is_left_alone(eden, tmp_path):
    os.symlink(str(tmp_path / "gone"), os.path.join(eden, "prod.keys"))
    assert rommlib.fetch_switch_keys(_Api(prod_keys=PROD), [7])["yours"] == ["prod.keys"]
    assert os.path.islink(os.path.join(eden, "prod.keys"))


@pytest.mark.parametrize("name,body", [
    ("prod.keys", b"<html>not keys</html>"), ("prod.keys", b"header_key = 1234\n"), ("prod.keys", TITLE),
    ("title.keys", PROD), ("title.keys", b""), ("prod.keys", b"\xff\x00" * 50),
    ("prod.keys", PROD + b" " * (1 << 20))])
def test_what_isnt_a_key_file_is_not_kept_nor_replaces_one(eden, name, body):
    good = {"prod.keys": PROD, "title.keys": TITLE}[name]
    rommlib.fetch_switch_keys(_Api(**{name.replace(".", "_"): good}), [7])
    assert rommlib.fetch_switch_keys(_Api(**{name.replace(".", "_"): body}), [7])["bad"] == [name]
    assert os.listdir(eden) == [name] and _read(eden, name) == good


def test_the_addon_gets_them_in_its_own_folder(isolated, tmp_path, monkeypatch):
    _es(tmp_path, monkeypatch, "eden-emu")
    for c in ("update", "dlc"):
        os.makedirs(os.path.join(rommlib.ROMS_ROOT, "switch_update", c))
    _data("saves", "switch", "eden")                                         # an older Eden's: not the one in use
    r = rommlib.fetch_switch_keys(_Api(prod_keys=PROD), [7])
    assert r["folder"] == os.path.join(rommlib.USERDATA, "bios", "switch", "keys")
    assert _read(r["folder"], "prod.keys") == PROD


def test_which_folder_an_eden_added_by_hand_reads(isolated, tmp_path, monkeypatch):
    _es(tmp_path, monkeypatch, "ryujinx")
    a = _data("saves", "switch", "eden")
    assert rommlib.switch_keys_dir() is None                                 # no Eden in EmulationStation
    _es(tmp_path, monkeypatch)
    assert rommlib.switch_keys_dir() == a
    b = _data("system", "configs", "eden")
    assert rommlib.switch_keys_dir() is None                                 # two, and no telling: neither
    for d, t in ((a, 100), (b, 200)):
        log = os.path.join(os.path.dirname(d), "log", "eden_log.txt")
        os.makedirs(os.path.dirname(log))
        open(log, "w").close()
        os.utime(log, (t, t))
    assert rommlib.switch_keys_dir() == b                                    # the one started last


def test_an_eden_never_started_gets_nothing_yet(isolated, tmp_path, monkeypatch):
    _es(tmp_path, monkeypatch)
    api = _Api(prod_keys=PROD)
    r = rommlib.fetch_switch_keys(api, [7])
    assert r["folder"] is None and r["romm"] == ["prod.keys"] and not r["copied"] and not api.fetched


def test_the_app_copies_at_connect_and_says_none_ship(eden, rb, monkeypatch):
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    said = []
    app.toast = lambda msg, color=None, tap=None: said.append(msg)

    def bg(fn, done=None, err=None):
        done(fn())
    app.bg = bg
    app.api = _Api(prod_keys=PROD)
    app.platforms = [{"id": 7, "_system": "switch"}]
    app.cfg["switch_keys"] = False
    app.sync_switch_keys()
    assert not said and not os.listdir(eden)                                 # off: nothing is copied
    app.cfg["switch_keys"] = True
    app.sync_switch_keys()
    assert said == ["prod.keys copied from your RomM to Eden"]
    app.sync_switch_keys()
    assert len(said) == 1                                                    # nothing new: nothing said
    app.api = _Api()
    app.sync_switch_keys()
    assert len(said) == 1
    app.sync_switch_keys(asked=True)
    assert "none come with the app" in said[-1]
