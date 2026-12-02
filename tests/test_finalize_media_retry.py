"""#15: media RomM couldn't send is fetched again on the next run once RomM is back, not
held for MEDIA_TRY_GAP (only media ES refused to store waits that long), tries are still
spent once per gap so a RomM offline for an evening doesn't use them up, entries an older
version held are fetched on the next run, and each run says why games are kept."""
import os

import pytest

import rommlib
import rb_finalize
from test_es_media import FakeEsApi, all_files, game_here, rom_54, served  # noqa: F401 (fixture)
from test_finalize_fixes import cfg


@pytest.fixture
def clock(monkeypatch):
    now = [1.7e9]
    monkeypatch.setattr(rb_finalize.time, "time", lambda: now[0])
    return now


def _romm(served, monkeypatch, up):
    """RomM answering (the served files) or offline (every fetch "may come later")."""
    files, asked = served
    real = rb_finalize.fetch_bytes

    def fetch(api, path, limit=200 << 20, info=None):
        if not up[0]:
            asked.append(path)
            if info is not None:
                info["retry"] = "ConnectionError"
            return None
        return real(api, path, limit, info)
    monkeypatch.setattr(rb_finalize, "fetch_bytes", fetch)


def _run(e, es, now):
    left = rb_finalize.process([e], object(), {"nes": {".zip"}}, es, cfg())
    return rb_finalize._spend(left, now)


def test_media_romm_couldnt_send_comes_on_the_next_run_once_romm_is_back(served, monkeypatch, clock):
    files, asked = served
    rom = rom_54()
    files.update(all_files(rom))
    up = [False]
    _romm(served, monkeypatch, up)
    path, g = game_here()
    es = FakeEsApi({path: g})
    e = rommlib.gamelist_entry(rom, "nes", [path])
    assert _run(e, es, clock[0]) == [e]               # RomM offline: kept
    assert es.meta and not es.media                   # its info is in already
    clock[0] += 600                                   # ten minutes later, well inside the gap
    up[0] = True
    assert _run(e, es, clock[0]) == []                # fetched now, not in six hours
    assert {t for t, _, _ in es.media} >= {"image", "thumbnail"}


def test_romm_offline_all_evening_spends_one_try_per_gap_and_asks_little(served, monkeypatch, clock):
    files, asked = served
    rom = rom_54()
    files.update(all_files(rom))
    _romm(served, monkeypatch, [False])
    path, g = game_here()
    es = FakeEsApi({path: g})
    e = rommlib.gamelist_entry(rom, "nes", [path])
    per_run = []
    for run in range(8):                              # 8 finalize runs in an hour, RomM offline
        clock[0] = 1.7e9 + run * 400
        n = len(asked)
        assert _run(e, es, clock[0]) == [e]
        per_run.append(len(asked) - n)
    assert e["_tries"] == 1                           # an evening offline doesn't use them up
    assert max(per_run) <= per_run[0]                 # each run asks as little as the first


def test_an_entry_an_older_version_held_for_media_is_fetched_on_the_next_run(served, clock):
    files, asked = served
    rom = rom_54()
    files.update(all_files(rom))
    path, g = game_here()
    es = FakeEsApi({path: g})
    e = rommlib.gamelist_entry(rom, "nes", [path])
    e.update(fill=True, _tries=1, _tried=clock[0] - 3600)    # as 0.15.5 left it, an hour ago
    assert _run(e, es, clock[0]) == []
    assert {t for t, _, _ in es.media} >= {"image", "thumbnail"}


def test_media_es_refused_still_waits_the_gap(served, clock):
    files, asked = served
    rom = rom_54()
    files.update(all_files(rom))
    path, g = game_here()

    class Full(FakeEsApi):
        def set_media(self, *a):
            return False
    es = Full({path: g})
    e = rommlib.gamelist_entry(rom, "nes", [path])
    assert _run(e, es, clock[0]) == [e] and e.get("_refused")
    clock[0] += 600
    n = len(asked)
    assert _run(e, es, clock[0]) == [e] and len(asked) == n  # not fetched again inside the gap


def test_each_run_says_why_games_are_kept(served, monkeypatch, clock):
    files, asked = served
    rom = rom_54()
    files.update(all_files(rom))
    _romm(served, monkeypatch, [False])
    path, g = game_here()
    e = rommlib.gamelist_entry(rom, "nes", [path])
    assert len(rb_finalize.process([e], object(), {"nes": {".zip"}}, FakeEsApi({path: g}), cfg())) == 1
    line = [ln for ln in open(rommlib.LOG_PATH).read().splitlines() if "kept for later: " in ln][-1]
    assert line.endswith("kept for later: 1 media RomM didn't send, tried again next run")
