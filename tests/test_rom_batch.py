"""Games asked for by id come in one request (Api.rom_batch: RomM 5.5's rom_ids) where it was one each: a game's
versions, the games new in a kept collection, a list page's copies on this box, Check games' records. A RomM
that doesn't know rom_ids answers a page: seen once, then it is one request a game as before."""
import os

import pytest
import requests

import rommlib

GBC = 13                      # the mock's region copies are here (tools/mock_romm.py REGION_COPIES)


@pytest.fixture
def api(isolated, fast_mock_url):
    a = rommlib.Api(fast_mock_url, "demo")
    a.asked = []
    get = a.s.get

    def counted(url, **kw):
        a.asked.append(url[len(a.base):])
        return get(url, **kw)
    a.s.get = counted
    yield a
    requests.post(fast_mock_url + "/mock/rom-ids", json={"on": True}, timeout=10)


def _old(api):
    """The mock as a RomM older than 5.5."""
    assert requests.post(api.base + "/mock/rom-ids", json={"on": False}, timeout=10).json() == {"on": False}


def _listed(rom):
    """A game's own record less what only that has (the mock keeps ScreenScraper's media out of list records)."""
    return {k: v for k, v in rom.items() if k not in ("all_user_notes", "user_saves", "ss_metadata")}


def _ids(api, n=12, **kw):
    return [r["id"] for r in api.roms(limit=n, order_by="id", order_dir="desc", **kw)["items"]]


def test_the_games_asked_for_come_in_one_request_in_the_order_asked(api):
    ids = _ids(api)
    del api.asked[:]
    got = api.rom_batch(ids[:5] + [987654321] + ids[5:] + ids[:2])
    assert api.asked == ["/api/roms"] and list(got) == ids                  # one RomM doesn't have is left out
    assert rommlib.ROM_IDS_OK == {api.base: True}
    for i in ids:
        one = api.rom(i)
        assert got[i] == _listed(one) and got[i]["files"]
    assert all(r["files"] == [] for r in api.rom_batch(ids, files=False).values())
    assert api.rom_batch(ids[:1]) is None and api.rom_batch([]) is None     # one game: its own request does
    assert api.rom_batch([-5, ids[0], -6]) is None                          # a version in a game's folder isn't RomM's id


def test_more_than_a_request_takes_are_asked_in_runs(api, monkeypatch):
    ids = _ids(api, 10)
    monkeypatch.setattr(rommlib, "ROM_IDS_MAX", 4)
    del api.asked[:]
    assert list(api.rom_batch(ids)) == ids and api.asked == ["/api/roms"] * 3
    monkeypatch.setattr(rommlib, "ROM_IDS_MAX", 500)
    assert [len(c) for c in rommlib._id_chunks(list(range(1200)))] == [500, 500, 200]
    long = list(range(10 ** 8, 10 ** 8 + 500))                              # ids this long would make an address past 6 k
    runs = list(rommlib._id_chunks(long))
    assert sum(runs, []) == long and all(len("".join("rom_ids=%d&" % i for i in c)) <= rommlib.ROM_IDS_CHARS for c in runs)


def test_a_game_gone_from_romm_is_absent_and_a_failed_request_raises(api, monkeypatch):
    ids = _ids(api, 4)
    assert list(api.roms_by_id([ids[0], 987654321, ids[1], 987654322])) == ids[:2]

    def down(*a, **k):
        raise rommlib._http_error("RomM error HTTP 502", 502)
    monkeypatch.setattr(api, "get", down)
    with pytest.raises(rommlib.RommError, match="502"):
        api.roms_by_id(ids)
    assert rommlib.ROM_IDS_OK == {api.base: True}                           # (a failure says nothing about what RomM can)


def test_an_older_romm_is_seen_once_and_asked_one_game_a_request(api):
    ids = _ids(api)
    whole = {i: api.rom(i) for i in ids}
    _old(api)
    del api.asked[:]
    assert api.rom_batch(ids) is None and rommlib.ROM_IDS_OK == {api.base: False}
    assert api.asked == ["/api/roms"]
    del api.asked[:]
    assert api.roms_by_id(ids + [987654321]) == whole                       # one each, the lost one skipped
    assert api.asked == ["/api/roms/%d" % i for i in ids + [987654321]]       # and rom_ids never tried again
    assert rommlib.Api(api.base, "demo").rom_batch(ids) is None             # (kept for the server, not the object)


def test_an_answer_that_could_be_a_page_is_not_taken_for_the_games_asked(api):
    """An older RomM gives a page's one game (limit 1): when that is one of those asked for, nothing says
    which it was. One each then, and nothing remembered."""
    first = api.roms(limit=1)["items"][0]["id"]
    others = [i for i in _ids(api) if i != first][:3]
    _old(api)
    del api.asked[:]
    assert api.rom_batch([first] + others) is None and rommlib.ROM_IDS_OK == {}
    assert list(api.roms_by_id([first] + others)) == [first] + others
    assert len(api.asked) == 1 + 1 + 4
    requests.post(api.base + "/mock/rom-ids", json={"on": True}, timeout=10)
    assert list(api.rom_batch([first, 987654321])) == [first] and rommlib.ROM_IDS_OK == {api.base: True}   # RomM 5.5 says which
    assert api.rom_batch([987654321, 987654322]) == {}


def test_a_games_versions_come_in_one_request_and_are_the_same_either_way(api):
    rom = next(r for r in api.roms(platform_ids=[GBC], limit=60)["items"] if len(r.get("sibling_roms") or []) >= 3)
    del api.asked[:]
    new = api.versions(rom)
    assert api.asked == ["/api/roms"] and len(new) >= 4
    _old(api)
    rommlib.ROM_IDS_OK.clear()
    del api.asked[:]
    old = api.versions(rom)
    assert len(api.asked) == 1 + len(new)
    assert [_listed(r) for r in old] == new


def test_prefetch_takes_several_keys_a_call_and_falls_back_key_by_key():
    calls, singles = [], []

    def one(k):
        singles.append(k)
        if k == 7:
            raise rommlib.RommError("gone")
        return k * 10

    def many(ks):
        calls.append(list(ks))
        if 20 in ks:
            raise rommlib.RommError("down")
        return {k: k * 10 for k in ks if k != 7}
    with rommlib.Prefetch(one, range(30), many=many, batch=10) as p:
        assert [p.get(k) for k in range(7)] == [k * 10 for k in range(7)] and not singles
        with pytest.raises(rommlib.RommError, match="gone"):                # left out of its call: its own says why
            p.get(7)
        assert p.get(15) == 150 and p.get(25) == 250 and p.get(99) == 990   # (99: never in the list)
        with pytest.raises(rommlib.RommError, match="gone"):
            p.get(7)
    assert calls == [list(range(0, 10)), list(range(10, 20)), list(range(20, 30))] and singles == [7, 25, 99, 7]
    del singles[:]
    with rommlib.Prefetch(one, range(12), workers=1, many=lambda ks: None, batch=5) as p:    # it can't: each key once
        assert [p.get(k) for k in range(7)] == [k * 10 for k in range(7)]
        assert [p.get(k) for k in range(8, 12)] == [80, 90, 100, 110]
    assert singles == list(range(12))


def test_check_games_reads_its_records_a_request_for_many(api):
    ids = {}
    for r in api.roms(platform_ids=[GBC], limit=8)["items"]:
        ids[r["fs_name"]] = r["id"]
        os.makedirs(os.path.join(rommlib.ROMS_ROOT, "gbc"), exist_ok=True)
        open(os.path.join(rommlib.ROMS_ROOT, "gbc", r["fs_name"]), "wb").write(b"x" * 64)
    del api.asked[:]
    new = rommlib.audit(api, {"gbc": [GBC]})
    assert not [a for a in api.asked if a.startswith("/api/roms/")] and new[1]["matched"] == 8
    _old(api)
    rommlib.ROM_IDS_OK.clear()
    del api.asked[:]
    assert rommlib.audit(api, {"gbc": [GBC]}) == new
    assert sorted(a for a in api.asked if a.startswith("/api/roms/")) == sorted("/api/roms/%d" % i for i in ids.values())


def test_a_request_for_many_that_fails_is_asked_one_game_each(api, monkeypatch):
    """RomM too slow to answer for many at once (games of thousands of files): one each still works, as before."""
    ids = _ids(api, 4)

    def slow(ids, files=True):
        raise rommlib.RommError("RomM didn't answer in time")
    monkeypatch.setattr(api, "rom_batch", slow)
    del api.asked[:]
    got = api.roms_by_id(ids + [987654])
    assert list(got) == ids and len(api.asked) == 5           # (the one RomM doesn't have: asked, absent)
    assert rommlib.ROM_IDS_OK.get(api.base) is None           # nothing learnt about the server from a failure

    def refused(ids, files=True):
        raise rommlib.AuthRejected("RomM rejected the token (HTTP 401)")
    monkeypatch.setattr(api, "rom_batch", refused)
    del api.asked[:]
    with pytest.raises(rommlib.AuthRejected):
        api.roms_by_id(ids)
    assert api.asked == []


def _batch_down(api, monkeypatch, also=()):
    """RomM fails on a request for many games (and on the single games in `also`); one game a request works."""
    get = api.get

    def flaky(path, params=None, **kw):
        if (params or {}).get("rom_ids") or path in ["/api/roms/%d" % i for i in also]:
            raise rommlib._http_error("RomM error HTTP 504", 504)
        return get(path, params, **kw)
    monkeypatch.setattr(api, "get", flaky)


def test_a_failed_request_for_many_is_no_answer_and_says_nothing_of_the_server(api, monkeypatch):
    ids = _ids(api, 4)
    _batch_down(api, monkeypatch)
    assert api.rom_batch(ids) is None and rommlib.ROM_IDS_OK.get(api.base) is None     # asked one each this time
    assert list(api.roms_by_id(ids)) == ids

    def refused(path, params=None, **kw):
        raise rommlib.AuthRejected("RomM rejected the token (HTTP 401)")
    monkeypatch.setattr(api, "get", refused)
    with pytest.raises(rommlib.AuthRejected):
        api.rom_batch(ids)


def test_what_one_request_a_game_could_fetch_still_comes_when_the_one_for_many_fails(api, monkeypatch, isolated):
    """Each caller of the one request for many, with that request failing and the single ones working."""
    rom = next(r for r in api.roms(platform_ids=[GBC], limit=60)["items"] if len(r.get("sibling_roms") or []) >= 3)
    whole = api.versions(rom)
    _batch_down(api, monkeypatch)
    assert [r["id"] for r in api.versions(rom)] == [r["id"] for r in whole] and len(whole) >= 4    # a game's versions

    class Index:                                                        # the unclaimed install records' owners
        owners, entries, lock, dirty = {}, {}, __import__("threading").Lock(), False
        knows = staticmethod(lambda pid: False)
    ids = _ids(api, 3)
    rommlib._onbox_owners(Index, api, {str(i): "nowhere" for i in ids}, [{"id": GBC, "_system": "gbc"}], False)
    assert Index.owners == {str(i): api.rom(i)["platform_id"] for i in ids}


def test_asked_one_each_a_caller_that_takes_what_there_is_keeps_the_games_had_before_one_fails(api, monkeypatch):
    ids = _ids(api, 4)
    _batch_down(api, monkeypatch, also=ids[2:3])
    assert list(api.roms_by_id(ids, some=True)) == ids[:2]
    with pytest.raises(rommlib.RommError, match="504"):
        api.roms_by_id(ids)
