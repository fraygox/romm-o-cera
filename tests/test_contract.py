"""Contract tests: every RomM API behaviour the app relies on.

Read-only. Point them at any RomM 5.x:
  ROMM_CONTRACT_URL=https://romm.example.com ROMM_CONTRACT_TOKEN=rmm_... \\
    python -m pytest tests/test_contract.py
(ROMM_CONTRACT_VERIFY=false for a self-signed cert.) Skipped when unset.
tests/contract/disposable.py runs them against a throwaway RomM of a given
version with a generated library, which is what the nas cron does for every
new RomM release. Downloads are limited to the smallest file found.
"""
import hashlib
import os

import pytest
import requests

import rommlib

URL = os.environ.get("ROMM_CONTRACT_URL", "").rstrip("/")
TOKEN = os.environ.get("ROMM_CONTRACT_TOKEN", "")
pytestmark = pytest.mark.skipif(not (URL and TOKEN), reason="ROMM_CONTRACT_URL/TOKEN not set")

PLATFORM_FIELDS = {"id", "fs_slug", "name", "display_name", "rom_count"}
ROM_FIELDS = {"id", "name", "fs_name", "fs_name_no_ext", "fs_size_bytes", "platform_id",
              "regions", "metadatum", "path_cover_small", "path_cover_large",
              "has_multiple_files", "has_nested_single_file"}
FILE_FIELDS = {"id", "file_name", "file_size_bytes", "category", "full_path"}
PATCH_EXTS = (".ips", ".ups", ".bps", ".ppf", ".rup", ".aps", ".bdf", ".pmsr", ".vcdiff", ".xdelta")   # RomM 5.5's


@pytest.fixture(scope="module")
def api():
    return rommlib.Api(URL, TOKEN, os.environ.get("ROMM_CONTRACT_VERIFY", True))


@pytest.fixture(scope="module")
def platforms(api):
    plats = api.platforms()
    assert isinstance(plats, list) and plats, "no platforms"
    return plats


@pytest.fixture(scope="module")
def busiest(platforms):
    return max(platforms, key=lambda p: p.get("rom_count") or 0)


def test_heartbeat_reports_version(api):
    version = api.server_version()
    print("RomM version:", version)
    assert version


def test_bad_token_rejected():
    with pytest.raises(rommlib.RommError, match="rejected the token"):
        rommlib.Api(URL, "rmm_not_a_real_token", os.environ.get("ROMM_CONTRACT_VERIFY", True)).platforms()


def test_platform_fields(platforms, busiest):
    for p in platforms:
        assert PLATFORM_FIELDS <= set(p), PLATFORM_FIELDS - set(p)
    assert busiest["rom_count"] > 0


def test_rom_list_shape_and_paging(api, busiest):
    a = api.roms(platform_ids=[busiest["id"]], limit=5)
    assert {"items", "total"} <= set(a) and a["total"] == busiest["rom_count"]
    for r in a["items"]:
        assert ROM_FIELDS <= set(r), ROM_FIELDS - set(r)
        assert r["platform_id"] == busiest["id"]
        for k in ("path_cover_small", "path_cover_large"):
            assert not r[k] or r[k].startswith("/"), r[k]      # server-relative only
    if a["total"] > 5:
        b = api.roms(platform_ids=[busiest["id"]], limit=5, offset=5)
        assert not {r["id"] for r in a["items"]} & {r["id"] for r in b["items"]}


def test_name_order_and_char_index(api, busiest):
    first = api.roms(platform_ids=[busiest["id"]], limit=50, char_index=True)
    ci = first.get("char_index")
    assert isinstance(ci, dict) and ci, "char_index missing (letter jump relies on it)"
    total = first["total"]
    assert all(isinstance(v, int) and 0 <= v < total for v in ci.values())
    # (RomM sorts in the database's collation, so symbols order differently
    # from Python — what the app relies on is that each letter's offset in
    # char_index lands on a title starting with that letter, in server order)
    letters = [kv for kv in sorted(ci.items(), key=lambda kv: kv[1]) if kv[0].isalpha()]
    assert letters, "char_index has no letters"
    step = max(1, len(letters) // 8)
    for ch, off in letters[::step][:8]:
        r = api.roms(platform_ids=[busiest["id"]], limit=1, offset=off)["items"][0]
        key = (r.get("name_sort_key") or r["name"] or "").lower()
        assert key.startswith(ch), (ch, off, r["name"])


def test_one_entry_a_game(api, busiest):
    """Api.GROUPED: a listing's records name their other versions (sibling_roms), and asked for one entry a
    game RomM lists one of each game's versions among those the filters keep, counting entries (the total,
    the pages and the letter index)."""
    pid = busiest["id"]
    every = api.roms_all(platform_ids=[pid], limit=250)
    assert all(isinstance(r.get("sibling_roms"), list) for r in every), "list records without sibling_roms"
    for r in every:
        for s in r["sibling_roms"]:
            assert {"id", "name", "fs_name_no_ext"} <= set(s), set(s)
    games = {min([r["id"]] + [s["id"] for s in r["sibling_roms"]]) for r in every}
    one = api.roms_all(platform_ids=[pid], limit=250, group=True)
    assert len(one) == len(games), (len(one), len(games), len(every))
    assert {min([r["id"]] + [s["id"] for s in r["sibling_roms"]]) for r in one} == games
    page = api.roms(platform_ids=[pid], limit=5, char_index=True, group=True)
    assert page["total"] == len(games)
    assert all(0 <= v < page["total"] for v in (page.get("char_index") or {}).values())
    if len(games) == len(every):
        pytest.skip("no game with several versions on this platform: only the shape was checked")
    # the other filters come first: a region's copy is listed when the filter keeps only that one
    many = next(r for r in one if r["sibling_roms"])
    family = [r for r in every if r["id"] == many["id"] or r["id"] in {s["id"] for s in many["sibling_roms"]}]
    other = next((r for r in family if r["id"] != many["id"] and r.get("regions")
                  and not set(r["regions"]) & set(many.get("regions") or [])), None)
    if other:
        got = api.roms_all(platform_ids=[pid], limit=250, regions=other["regions"][:1], group=True)
        mine = [r for r in got if r["id"] in {f["id"] for f in family}]
        assert len(mine) == 1 and other["regions"][0] in mine[0]["regions"], [r["fs_name"] for r in mine]


def test_newest_first_order(api, busiest):
    p = api.get("/api/roms", {"platform_ids": [busiest["id"]], "limit": 10, "order_by": "id",
                              "order_dir": "desc", "with_char_index": "false",
                              "with_filter_values": "false"})
    ids = [r["id"] for r in p["items"]]
    assert ids == sorted(ids, reverse=True)


def test_best_rated_first_order_puts_unrated_last(api, busiest):
    """Best rated first pages on this: RomM's average, highest first, games without one at the end."""
    p = api.get("/api/roms", {"platform_ids": [busiest["id"]], "limit": 100, "order_by": "average_rating",
                              "order_dir": "desc", "with_char_index": "false",
                              "with_filter_values": "false"})
    scores = [(r.get("metadatum") or {}).get("average_rating") for r in p["items"]]
    rated = [s for s in scores if s is not None]
    assert scores == rated + [None] * (len(scores) - len(rated))
    assert rated == sorted(rated, reverse=True)


def test_every_sort_the_app_offers(api, busiest):
    """Every field a list can be sorted by (rbui/widgets/gamesort.py), both ways: RomM's order is the values'
    the records carry, a game without one last whichever way, and every game listed once."""
    pytest.importorskip("pygame")
    from rbui.widgets import gamesort as gs
    pid = busiest["id"]
    every = {r["id"] for r in api.roms_all(platform_ids=[pid], limit=250)}
    for key in gs.FIELDS:
        for desc in (False, True):
            got = api.roms_all(platform_ids=[pid], limit=250, **gs.asked(gs.Order(key, desc)))
            assert len(got) == len(every) and {r["id"] for r in got} == every, (key, desc)
            if key in gs.LEXICAL:                    # (the database's collation, not Python's: the letters only)
                got = [r for r in got if gs.lexical(r, key)[:1].isalpha()]
                vals = [gs.lexical(r, key)[0] for r in got]
            else:
                vals = [gs.value(r, key) for r in got]
            known = [v for v in vals if v is not None]
            assert vals == known + [None] * (len(vals) - len(known)), (key, desc)
            assert known == sorted(known, reverse=desc), (key, desc)


def test_search(api, busiest):
    sample = api.roms(platform_ids=[busiest["id"]], limit=1)["items"][0]
    word = max((w for w in sample["name"].split() if w.isalnum()), key=len, default=None)
    if not word:
        pytest.skip("no searchable word in sample title")
    res = api.roms(platform_ids=[p for p in [busiest["id"]]], search=word, limit=50)
    assert res["total"] >= 1 and sample["id"] in {r["id"] for r in res["items"]} | {sample["id"]}
    assert any(word.lower() in (r["name"] or "").lower() or word.lower() in r["fs_name"].lower()
               for r in res["items"])


def test_rom_detail_files(api, busiest):
    r = api.roms(platform_ids=[busiest["id"]], limit=1)["items"][0]
    d = api.rom(r["id"])
    assert ROM_FIELDS <= set(d) and "full_path" in d and isinstance(d.get("files"), list)
    for f in d["files"]:
        assert FILE_FIELDS <= set(f), FILE_FIELDS - set(f)
        if d["has_multiple_files"] or d["has_nested_single_file"]:
            assert f["full_path"].startswith(d["full_path"].rstrip("/") + "/")


# what a game's own record has beyond its list record: all yours alone, none read from a batch (Api.rom_batch)
ONLY_ITS_OWN_RECORD = {"all_user_notes", "all_user_saves", "all_user_screenshots", "all_user_states",
                       "channel_file_id", "download_formats", "snapshot_save_ids", "user_channels", "user_collections",
                       "user_saves", "user_screenshots", "user_states"}


def test_games_by_id_in_one_request(api):
    """Api.rom_batch (RomM 5.5's rom_ids and with_files): exactly the games asked for, in the order asked,
    one RomM doesn't have left out, each with its files and equal to its own record but for what is yours
    alone. An older RomM ignores rom_ids and answers a page: rom_batch says it can't, once, and
    roms_by_id asks one each."""
    every = api.roms_all(limit=250, order_by="name")
    assert len(every) > 6, "too few games to tell an answer by id from a page"
    ids = [r["id"] for r in every[1:60]][::-1]       # not RomM's own order, and without the game a page starts at
    nobody = max(r["id"] for r in every) + 10 ** 6
    rommlib.ROM_IDS_OK.pop(api.base, None)
    got = api.rom_batch(ids[:3] + [nobody] + ids[3:] + ids[:2])
    if got is None:
        print("RomM %s answers rom_ids with a page: one request a game" % api.server_version())
        assert rommlib.ROM_IDS_OK[api.base] is False
        assert api.rom_batch(ids) is None
        assert list(api.roms_by_id(ids[:4] + [nobody])) == ids[:4]
        return
    assert list(got) == ids and rommlib.ROM_IDS_OK[api.base] is True
    folders = [i for i in ids if got[i].get("has_multiple_files")][:3]
    for i in dict.fromkeys(ids[:5] + folders):
        one, many = api.rom(i), got[i]
        assert set(one) - set(many) <= ONLY_ITS_OWN_RECORD, set(one) - set(many) - ONLY_ITS_OWN_RECORD
        differ = {k for k in set(one) & set(many) - {"rom_user"} if one[k] != many[k]}
        assert not differ, differ
        assert many["files"] and all(FILE_FIELDS <= set(f) for f in many["files"])
    assert all(r["files"] == [] for r in api.rom_batch(ids, files=False).values())
    assert list(api.rom_batch([ids[0], nobody])) == [ids[0]]        # one of two: still told from a page
    assert list(api.roms_by_id([ids[1], nobody, ids[0]])) == [ids[1], ids[0]]
    if len(every) > rommlib.ROM_IDS_MAX:
        return
    assert len(api.rom_batch([r["id"] for r in every] + list(range(nobody, nobody + rommlib.ROM_IDS_MAX)))) == len(every)


def test_collections(api):
    cols = api.collections()
    assert isinstance(cols, list)
    for c in cols:
        assert {"id", "name", "rom_count"} <= set(c)
    with_roms = [c for c in cols if c.get("rom_count")]
    if with_roms:
        c = with_roms[0]
        page = api.roms(collection=("collection_id", c["id"]), limit=5)
        assert page["total"] == c["rom_count"]


def test_collection_records_carry_their_games_and_covers(api, tmp_path, monkeypatch):
    """Collections' shelves: a record lists its games (rom_ids, matching rom_count) and RomM's
    own cover paths (path_covers_small, fetched like any asset), regular and virtual alike."""
    monkeypatch.setattr(rommlib, "COVER_CACHE", str(tmp_path))
    recs = [c for c in api.collections() if c.get("rom_count")]
    recs += [c for c in api.virtual_collections("genre") if c.get("rom_count")][:3]
    if not recs:
        pytest.skip("no collection with games on this server")
    for c in recs[:10]:
        assert isinstance(c.get("rom_ids"), list) and len(c["rom_ids"]) == c["rom_count"], c["name"]
        assert isinstance(c.get("path_covers_small"), list), c["name"]
    covered = next((c for c in recs if rommlib.collection_cover_paths(c)), None)
    if covered:
        path = api.fetch_collection_cover(covered, 0)
        assert path and os.path.getsize(path) > 0


def test_smart_collections_endpoint(api):
    smart = api.smart_collections()
    assert isinstance(smart, list)
    for c in smart[:3]:
        assert {"id", "name", "rom_count"} <= set(c)
        if c["rom_count"]:
            assert api.roms(collection=("smart_collection_id", c["id"]), limit=1)["total"] >= 1


@pytest.mark.parametrize("vtype", ["genre", "franchise", "collection", "company", "mode"])
def test_virtual_collections(api, vtype):
    vc = api.virtual_collections(vtype)
    assert isinstance(vc, list)
    for c in vc[:3]:
        assert {"id", "name", "rom_count"} <= set(c)
    filled = [c for c in vc if c.get("rom_count")]
    if filled:
        c = min(filled, key=lambda c: c["rom_count"])
        page = api.roms(collection=("virtual_collection_id", c["id"]), limit=5)
        assert page["total"] >= 1


def _smallest_rom(api, platforms, pred):
    best = None
    for p in sorted(platforms, key=lambda p: p.get("rom_count") or 0)[:40]:
        if not p.get("rom_count"):
            continue
        for r in api.roms(platform_ids=[p["id"]], limit=100)["items"]:
            if pred(r) and r["fs_size_bytes"] and (best is None or r["fs_size_bytes"] < best["fs_size_bytes"]):
                best = r
    return best


def test_download_single_file_with_range(api, platforms):
    r = _smallest_rom(api, platforms, lambda r: not (r["has_multiple_files"] or r["has_nested_single_file"]))
    if not r:
        pytest.skip("no single-file rom")
    url = "%s/api/roms/%d/content/%s" % (URL, r["id"], requests.utils.quote(r["fs_name"]))
    full = api.s.get(url, timeout=60)
    assert full.status_code == 200 and len(full.content) == r["fs_size_bytes"]
    part = api.s.get(url, headers={"Range": "bytes=0-15"}, timeout=60)
    assert part.status_code == 206 and part.content == full.content[:16]


def test_download_folder_file(api, platforms):
    r = _smallest_rom(api, platforms, lambda r: r["has_multiple_files"] or r["has_nested_single_file"]
                      or "." not in r["fs_name"][-6:])        # folders named without an extension
    if not r:
        pytest.skip("no folder rom on this server")
    f = min(api.rom(r["id"])["files"], key=lambda f: f["file_size_bytes"])
    url = "%s/api/roms/%d/files/content/%s" % (URL, f["id"], requests.utils.quote(f["file_name"]))
    resp = api.s.get(url, timeout=120)
    assert resp.status_code == 200 and len(resp.content) == f["file_size_bytes"]
    if f["file_size_bytes"] > 16:
        part = api.s.get(url, headers={"Range": "bytes=0-15"}, timeout=60)
        assert part.status_code == 206 and len(part.content) == 16


def test_a_patch_beside_a_game_is_one_of_its_files(api, platforms):
    """A patch (.ips, .bps, .ppf...) lying beside a game comes down with it: RomM 5.5
    lists it as a "patch", older ones as a game file, and either way with a full_path
    directly in the game's folder. One in a patch/ folder stays on RomM. (Looks at the
    first 40 folder games of the smallest platforms only.)"""
    looked = 0
    for p in sorted(platforms, key=lambda p: p.get("rom_count") or 0)[:40]:
        if not p.get("rom_count"):
            continue
        for r in api.roms(platform_ids=[p["id"]], limit=100)["items"]:
            if not r["has_multiple_files"]:
                continue
            if looked == 40:
                pytest.skip("no game with a patch beside it among the first 40 folder games")
            looked += 1
            d = api.rom(r["id"])
            folder = d["full_path"].rstrip("/")
            beside = [f for f in d["files"] if f["full_path"] == "%s/%s" % (folder, f["file_name"])
                      and f["file_name"].lower().endswith(PATCH_EXTS)]
            if not beside:
                continue
            assert all(f["category"] in (None, "game", "patch") for f in beside), beside
            kept = rommlib.romm_game_files(d)
            assert {f["id"] for f in beside} <= {f["id"] for f in kept}
            assert not [f for f in kept if f["full_path"].startswith(folder + "/patch/")]
            return
    pytest.skip("no game with a patch beside it on this server")


def test_a_patch_in_a_game_s_patch_folder_is_listed_and_comes_whole(api, platforms):
    """A patch RomM keeps in a game's patch/ folder is one of its files in the "patch" category,
    not beside the game, and comes whole by the file's own id (Api.rom_file): what Patches in a
    game's Actions lists and fetches. (Looks at the first 40 folder games of the smallest
    platforms only; RomM 5.4 has no such category.)"""
    looked = 0
    for p in sorted(platforms, key=lambda p: p.get("rom_count") or 0)[:40]:
        if not p.get("rom_count"):
            continue
        for r in api.roms(platform_ids=[p["id"]], limit=100)["items"]:
            if not (r["has_multiple_files"] or r["has_nested_single_file"]):
                continue
            if looked == 40:
                pytest.skip("no game with a patch in a patch folder among the first 40 folder games")
            looked += 1
            d = api.rom(r["id"])
            patches = rommlib.romm_patches(d)
            if not patches:
                continue
            game = {f["id"] for f in rommlib.romm_game_files(d)}
            for patch in patches:
                f = next(f for f in d["files"] if f["id"] == patch["id"])
                assert f["category"] == "patch" and f["id"] not in game
                assert f["full_path"].startswith(d["full_path"].rstrip("/") + "/") and f["full_path"].endswith("/" + f["file_name"])
                data = api.rom_file(patch["id"], patch["file_name"], rommlib.PATCH_MAX)
                assert len(data) == f["file_size_bytes"] == patch["size"]
                assert hashlib.md5(data).hexdigest() == patch["md5"]
            return
    pytest.skip("no game with a patch in a patch folder on this RomM")


def test_cover_fetch(api, busiest, tmp_path, monkeypatch):
    monkeypatch.setattr(rommlib, "COVER_CACHE", str(tmp_path))
    for r in api.roms(platform_ids=[busiest["id"]], limit=50)["items"]:
        if r.get("path_cover_small"):
            assert api.fetch_cover(r) is not None
            return
    pytest.skip("no covers on this platform")


def test_client_token_scopes_are_enough(api):
    me = api.get("/api/users/me")
    assert me.get("username")


def test_pairing_exchange_rejects_a_bogus_code():
    """Settings, Pair with RomM: the exchange endpoint exists, needs no token
    and refuses a made-up code (no real code is ever used up here)."""
    r = requests.post(URL + "/api/client-tokens/exchange", json={"code": "ZZZZ2222"},
                      verify=rommlib.norm_verify(os.environ.get("ROMM_CONTRACT_VERIFY", True)),
                      allow_redirects=False, timeout=20)
    assert r.status_code == 404, r.status_code      # not 401 (unauthenticated) / 405 (missing)
    with pytest.raises(rommlib.RommError, match="isn't valid or has expired"):
        rommlib.exchange_pair_code(URL, "ZZZZ-2223", os.environ.get("ROMM_CONTRACT_VERIFY", True))


def test_similar_games(api, busiest):
    r = api.roms(platform_ids=[busiest["id"]], limit=1)["items"][0]
    sim = api.similar(r["id"], limit=5)          # may be empty for an unidentified rom
    assert isinstance(sim, list)
    for x in sim:
        assert {"id", "name", "platform_id"} <= set(x)


def test_verified_and_tag_filters_accepted(api, busiest, platforms):
    total = api.roms(platform_ids=[busiest["id"]], limit=1)["total"]
    assert api.roms(platform_ids=[busiest["id"]], limit=1, verified=True)["total"] <= total
    tags = api.all_tags()
    assert isinstance(tags, list)
    seen = {t for p in platforms[:40] if p.get("rom_count")
            for r in api.roms(platform_ids=[p["id"]], limit=50)["items"] for t in r.get("tags") or []}
    assert seen <= set(tags), "tags on games that the library's tag list lacks: %s" % sorted(seen - set(tags))[:5]
    junk = rommlib.junk_tags(tags)
    if junk:
        assert api.roms(platform_ids=[busiest["id"]], limit=1, exclude_tags=junk)["total"] <= total


def test_manual_and_achievement_fields(api, busiest):
    """Manuals come from RomM's assets via path_manual; achievements from
    ra_id + merged_ra_metadata.achievements (count/points)."""
    items = api.roms(platform_ids=[busiest["id"]], limit=200)["items"]
    assert items and all({"has_manual", "path_manual", "ra_id"} <= set(r) for r in items)
    withman = [r for r in items if rommlib.manual_path(r)]
    if withman:
        r = api.s.get(api.base + rommlib.manual_path(withman[0]), stream=True, timeout=30)
        assert r.status_code == 200 and r.raw.read(4) == b"%PDF"
        r.close()
    for r in items:
        if r.get("ra_id") and r.get("merged_ra_metadata"):
            ach = r["merged_ra_metadata"].get("achievements")
            assert ach is None or isinstance(ach, list)


def test_es_metadata_fields(api, busiest):
    """What the app hands EmulationStation beyond text: regions, languages,
    franchises, the screenshots, the video and ScreenScraper's stored media
    (ss_metadata's *_path) — every record has the fields, and any media path it
    names is one of RomM's own files the token may fetch."""
    items = api.roms(platform_ids=[busiest["id"]], limit=200)["items"]
    keys = {"regions", "languages", "merged_screenshots", "path_video", "ss_metadata", "gamelist_metadata",
            "launchbox_metadata", "metadatum"}
    assert items and all(keys <= set(r) for r in items)
    assert all(isinstance(r["metadatum"].get("franchises", []), list) for r in items)
    for r in items[:20]:
        for tag, paths in rommlib.es_media(r).items():
            assert all(p.startswith("/") and not p.startswith("//") for p in paths), (tag, paths)
    withmedia = [p for r in items for ps in rommlib.es_media(r).values() for p in ps
                 if p.startswith(rommlib.RESOURCES)]
    if withmedia:
        rr = api.s.get(api.base + withmedia[0], stream=True, timeout=30)
        assert rr.status_code == 200
        rr.close()


def test_rom_by_hash(api, busiest):
    """Check games' repair finds RomM's copy by hash (/api/roms/by-hash): a
    known file's hash gives that game; an unknown one is a clean 'none'."""
    r = api.roms(platform_ids=[busiest["id"]], limit=1)["items"][0]
    d = api.rom(r["id"])
    f = next((x for x in d.get("files") or [] if x.get("sha1_hash") or x.get("md5_hash") or x.get("crc_hash")), None)
    if not f:
        pytest.skip("no hashed files")
    got = api.by_hash(sha1_hash=f.get("sha1_hash"), md5_hash=f.get("md5_hash"), crc_hash=f.get("crc_hash"))
    assert got and got["id"] == d["id"], got
    assert api.by_hash(sha1_hash="0" * 39 + "1") is None
    assert api.by_hash(ra_hash="0" * 31 + "1") is None


def test_firmware_list(api, platforms):
    """BIOS files screen: /api/firmware?platform_id= answers with a list."""
    for p in platforms[:5]:
        fw = api.firmware(p["id"])
        assert isinstance(fw, list)
        for x in fw:
            assert {"id", "file_name"} <= set(x)


def test_player_count_filter(api, busiest):
    counts = api.rom_filters().get("player_counts")
    assert isinstance(counts, list) and all(isinstance(c, str) for c in counts)
    party = rommlib.party_values(counts, 2)
    total = api.roms(platform_ids=[busiest["id"]], limit=1)["total"]
    if party:
        got = api.roms(platform_ids=[busiest["id"]], limit=20, player_counts=party)
        assert got["total"] <= total
        for r in got["items"]:
            assert rommlib.max_players((r.get("metadatum") or {}).get("player_count")) >= 2


def test_random_rom(api, busiest):
    try:
        r = api.random_rom(platform_ids=[busiest["id"]])
    except rommlib.RommError as e:              # a RomM before 5.4: Surprise me picks from the pages
        assert "HTTP 404" in str(e) or "HTTP 422" in str(e)
        return
    assert ROM_FIELDS <= set(r) and r["platform_id"] == busiest["id"]
    assert api.random_rom(platform_ids=[10 ** 6]) is None


def test_recommendations(api):
    got = api.recommendations(5)
    if got is None:                             # a RomM before 5.4: the Home row stays hidden
        return
    assert len(got) <= 5
    for x in got:
        assert ROM_FIELDS <= set(x["rom"]) and isinstance(x["reasons"], list)
        assert all({"facet", "value"} <= set(r) for r in x["reasons"])
        assert isinstance(rommlib.recommendation_why(x), str)


def test_your_statuses_and_lists(api, busiest):
    """RomM 5.4: every rom record carries rom_user, the statuses filter and the
    last_played order work, and /api/users/me answers (RA progress optional)."""
    page = api.roms(platform_ids=[busiest["id"]], limit=5)
    for r in page["items"]:
        assert {"status", "now_playing", "backlogged", "hidden", "last_played"} <= set(r["rom_user"])
        assert isinstance(r.get("merged_screenshots"), list)
    for name in rommlib.USER_LISTS:
        got = api.user_list(name, limit=5)
        assert not got["filtered"], name
    assert isinstance(api.me().get("id"), int)
