"""Shared fixtures. Run from the repo root:  python -m pytest tests

  tests/test_logic.py     pure logic (no network)
  tests/test_pipeline.py  downloads + headless UI smoke against tools/mock_romm.py
  tests/test_contract.py  the RomM API surface the app relies on — needs
                          ROMM_CONTRACT_URL + ROMM_CONTRACT_TOKEN (skipped otherwise);
                          tests/contract/disposable.py runs it against a throwaway
                          RomM of any version.
"""
import os
import socket
import subprocess
import sys
import time

import pytest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)


def whole_chd(pad=b""):
    """The smallest file a quick check takes for a whole CHD: a v5 header (one hunk, an
    uncompressed map right after it, no metadata), then `pad` (to tell copies apart)."""
    h = b"MComprHD" + (124).to_bytes(4, "big") + (5).to_bytes(4, "big") + bytes(16)
    h += (2448).to_bytes(8, "big") + (124).to_bytes(8, "big") + bytes(8)
    h += (2448).to_bytes(4, "big") + (2448).to_bytes(4, "big")
    return h + bytes(124 - len(h)) + bytes(4) + pad
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import rommlib  # noqa: E402

PATH_ATTRS = ("DATA_DIR", "ROMS_ROOT", "CONFIG_PATH", "STATE_PATH", "GAMELIST_QUEUE",
              "CHD_QUEUE_DIR", "COVER_CACHE", "LOG_PATH")


@pytest.fixture(autouse=True)
def _checks_can_run():
    """stop_running_checks() (App.on_exit, atexit) stops every later check in the
    process for good: a test that quits the app mustn't stop the next tests' checks."""
    yield
    rommlib._CHECKS_STOPPED.clear()


@pytest.fixture(autouse=True)
def _rom_ids_unknown():
    """Whether a server answers games by id in one request (rommlib.ROM_IDS_OK) is kept for the
    session: each test finds out for itself."""
    rommlib.ROM_IDS_OK.clear()
    yield
    rommlib.ROM_IDS_OK.clear()


@pytest.fixture(autouse=True)
def _fast_polls(monkeypatch):
    """Poll intervals that only set how soon a wait notices it is over: the
    download/unpack workers re-check their queue (a retry or space re-check
    falling due) every WORKER_POLL s, and rb_chd checks a running converter
    every TOOL_POLL s. Production keeps 1 s / 3 s; tests run the same loops,
    just without idling up to a second or three per wait."""
    import rb_chd
    import rb_chd_plan
    monkeypatch.setattr(rommlib, "WORKER_POLL", 0.05)
    monkeypatch.setattr(rb_chd, "TOOL_POLL", 0.05)
    monkeypatch.setattr(rb_chd_plan, "STILL_WRITTEN", 0)     # test files are always fresh
    monkeypatch.setattr(rommlib, "PART_FRESH", 0)              # ... and so are their .part leftovers


@pytest.fixture(autouse=True)
def _no_compositor_log(monkeypatch):
    """The net under a hand-back to ES reads the compositor's log (/var/log/labwc.log): a machine
    running the tests may have one. Tests stand on a box without it unless they make one (test_es_net.py)."""
    monkeypatch.setattr(rommlib, "COMPOSITOR_LOG", "/nonexistent/labwc.log")


@pytest.fixture(autouse=True)
def _a_box_with_chdman(monkeypatch):
    """Batocera ships chdman; the test image doesn't. Tests stand on a box that has it unless
    they say otherwise (test_chdman_missing.py)."""
    monkeypatch.setattr(rommlib, "chdman_supported", lambda: True)


@pytest.fixture(autouse=True)
def _layout_text(request, monkeypatch):
    """The layout's numbers are written for text at 1.0; Default draws text a tenth larger
    (theme.TEXT_SCALES). Tests measure the layout at 1.0 so their numbers stay the layout's;
    the shots harness's fit check and the real_text tests cover the real Default. Large and
    Extra large stay what they are."""
    from rbui import theme
    if request.node.get_closest_marker("real_text"):
        yield
        return
    monkeypatch.setattr(theme, "TEXT_SCALES", dict(theme.TEXT_SCALES, default=1.0))
    monkeypatch.setattr(theme, "TEXT_DEFAULT", 1.0)
    monkeypatch.setattr(theme, "TEXT_SCALE", 1.0)
    yield


@pytest.fixture(autouse=True)
def _english():
    """The language is module state: a test that picks one (Settings, Welcome) leaves the
    next test on the same worker reading that language."""
    yield
    if rommlib.language() != "en":
        rommlib.set_language("en")


@pytest.fixture(autouse=True)
def _pad_state():
    """The controller style and keyboard mode are module state: a test that switches them
    (Settings, a key press) leaves the next test on the same worker drawing other glyphs."""
    from rbui import pads
    style, mode = dict(pads.PAD_STYLE), dict(pads.INPUT_MODE)
    yield
    pads.PAD_STYLE.clear()
    pads.PAD_STYLE.update(style)
    pads.INPUT_MODE.clear()
    pads.INPUT_MODE.update(mode)


@pytest.fixture(autouse=True)
def _stop_workers():
    """Each test's download workers stop before the next test starts (they'd
    otherwise keep writing into whatever paths the next test patches in), and
    the archive listings they read are forgotten (test rom ids repeat)."""
    yield
    while rommlib.Downloader.instances:
        rommlib.Downloader.instances.pop().close()
    from rbui.app import CoverLoader
    while CoverLoader.instances:                # cover fetches left running log into the next test
        CoverLoader.instances.pop().settle()
    rommlib._LISTINGS.clear()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Point every rommlib path at a fresh temp tree (data dir NOT created,
    like a first run on a new box)."""
    data, roms = tmp_path / "data", tmp_path / "roms"
    roms.mkdir()
    vals = {
        "DATA_DIR": str(data), "ROMS_ROOT": str(roms),
        "CONFIG_PATH": str(data / "config.json"), "STATE_PATH": str(data / "installed.json"),
        "GAMELIST_QUEUE": str(data / "gamelist-pending.jsonl"),
        "CHD_QUEUE_DIR": str(data / "chd-queue"), "COVER_CACHE": str(data / "cache" / "covers"),
        "LOG_PATH": str(data / "romm-browser.log"),
        "QUEUE_PATH": str(data / "download-queue.json"), "DL_LOCK": str(data / "downloads.lock"),
        "DL_STOP": str(data / "downloads.stop"), "DL_STATUS": str(data / "downloads-status.json"),
        "USERDATA": str(tmp_path), "BIOS_DB": str(tmp_path / "batocera-systems"),
        "SAVES_ROOT": str(tmp_path / "saves"),
        # joined from DATA_DIR once, at import
        "UPDATE_CACHE": str(data / "update-check.json"), "APP_STAGING": str(data / "app-staging"),
        "APP_BACKUP": str(data / "app-backup"), "TOOLS_DIR": str(data / "tools"),
    }
    monkeypatch.setattr(rommlib, "_BIOS_DB", None)
    for k, v in vals.items():
        monkeypatch.setattr(rommlib, k, v)
    for env in ("ROMM_URL", "ROMM_TOKEN", "ROMM_VERIFY_TLS"):
        monkeypatch.delenv(env, raising=False)
    return tmp_path


@pytest.fixture(scope="session")
def rb():
    """The UI: rommbrowser.pygame loaded as Batocera runs it, and every name in
    it and the rbui package readable as rb.X (tests/uifacade.py: patch the
    module that defines a name, rb.theme.K, or use rb.patch()); skipped where
    pygame isn't installed."""
    pytest.importorskip("pygame")
    import uifacade
    return uifacade.load(APP)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run_mock(rate_mb):
    """tools/mock_romm.py on a free port; yields its URL, stops it after."""
    pytest.importorskip("PIL")
    port = _free_port()
    p = subprocess.Popen([sys.executable, os.path.join(APP, "tools", "mock_romm.py"),
                          "--port", str(port), "--rate-mb", str(rate_mb)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = "http://127.0.0.1:%d" % port
    import requests
    for _ in range(100):
        try:
            if requests.get(url + "/api/platforms", timeout=1).ok:
                break
        except requests.RequestException:
            time.sleep(0.1)
    else:
        p.kill()
        pytest.fail("mock RomM did not start")
    yield url
    p.terminate()
    p.wait(5)


@pytest.fixture(scope="session")
def mock_url():
    """tools/mock_romm.py on a free port for the whole session, throttled to
    400 MB/s: pause/cancel/handover tests rely on a big transfer still being
    under way when they act."""
    yield from _run_mock(400)


@pytest.fixture(scope="session")
def fast_mock_url():
    """The same mock library, unthrottled: for tests that only check what a
    finished multi-GB download left behind."""
    yield from _run_mock(100000)


@pytest.fixture
def fake_es(monkeypatch):
    """Start tests/fake_es.FakeES for a {system: {exts}} map and point
    rb_finalize at it (short waits)."""
    from fake_es import FakeES
    import rb_finalize
    made = []

    def make(systems):
        es = FakeES(rommlib.ROMS_ROOT, systems)
        monkeypatch.setattr(rommlib, "ES_API", es.url)
        monkeypatch.setattr(rb_finalize.time, "sleep", lambda s: None)
        made.append(es)
        return es
    yield make
    for es in made:
        es.close()


SLOW_FIRST = ("test_screenshot_harness_every_screen_every_style", "test_settings_screen_matches_the_golden_record",
              "test_the_main_screens_hold_their_text_at_larger_text_sizes")


def pytest_collection_modifyitems(config, items):
    """The few long tests start first, one at the head of each parallel worker's share
    (pytest -n hands each worker a contiguous run of tests), so no worker is left
    running two of them back to back while the others wait."""
    slow = [it for it in items if it.originalname in SLOW_FIRST]
    rest = [it for it in items if it.originalname not in SLOW_FIRST]
    n = max(1, int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1")))
    if n == 1:
        items[:] = slow + rest
        return
    share = -(-len(items) // n)                 # each worker's run of tests, rounded up
    out = []
    for w in range(n):
        out += slow[w::n] + rest[:max(0, share - len(slow[w::n]))]
        rest = rest[max(0, share - len(slow[w::n])):]
    items[:] = out + rest


def pytest_configure(config):
    config.addinivalue_line("markers", "theirs: a leftovers test about files the app didn't make")
    config.addinivalue_line("markers", "real_text: runs at the app's real Default text size, not the layout's 1.0")


def no_worker(app):
    """Stop the app's download worker: a job a test queues stays as the test left it (the worker took
    one within its poll, and for the half second it tried RomM the screens said "Downloading")."""
    d = app.downloader
    with d.cv:
        d._closed = True
        d.cv.notify_all()
    d.t.join(10)
    assert not d.t.is_alive()
    return app
