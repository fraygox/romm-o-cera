"""Downloading any number of games at once: no cap on a list's "Download every game", and
a whole platform's disc sets put together from its own listing, discs already here included."""
import pytest

import rommlib


def _disc(i, n, base="Lorem Saga (USA)"):
    return {"id": i, "name": "%s (Disc %d)" % (base, n), "fs_name_no_ext": "%s (Disc %d)" % (base, n),
            "fs_name": "%s (Disc %d).zip" % (base, n), "fs_size_bytes": 100, "platform_id": 6}


class _App:
    """What expand_sets / queue_bulk need of the app."""
    platform_by_id = {6: {"fs_slug": "ps1"}}
    api = None
    cfg = dict(rommlib.DEFAULT_CONFIG)

    def __init__(self, rb, here=(), jobs=()):
        self.make_group = lambda rom, discs: rb.App.make_group(self, rom, discs)
        self.set_title = lambda rom: rb.App.set_title(self, rom)
        self.expand_sets = lambda items, pool=None: rb.App.expand_sets(self, items, pool)
        self.adopted, self.queued = [], []
        app, mine = self, list(jobs)

        class Lib:
            @staticmethod
            def is_installed(r, s):
                return r["id"] in here

            @staticmethod
            def adopt(r, s, g):
                app.adopted.append((r["id"], g["rom_ids"]))
                return True

        class Dl:
            jobs = mine

            @staticmethod
            def enqueue_many(entries, save=True):
                app.queued += entries
                return []

            @staticmethod
            def _finish_group(g, s):
                return "/r/%s.m3u" % g["base"]

        self.library, self.downloader = Lib, Dl


def test_a_whole_platform_puts_its_sets_together_from_its_listing(rb, monkeypatch):
    """Disc 1 is on the box already: the list download asks for discs 2 and 3, the set is all
    three (disc 1 joins it), and RomM isn't asked for any set."""
    monkeypatch.setattr(rommlib, "find_disc_set", lambda *a: pytest.fail("asked RomM for a set it had listed"))
    d1, d2, d3 = _disc(1, 1), _disc(2, 2), _disc(3, 3)
    solo = {"id": 9, "name": "Ipsum", "fs_name_no_ext": "Ipsum (USA)", "fs_name": "Ipsum (USA).zip",
            "platform_id": 6}
    app = _App(rb, here={1})
    pool = [(d, "psx") for d in (d1, d2, d3)]
    n, sets, unrecorded, made = rb.App.queue_bulk(app, [(d2, "psx"), (d3, "psx"), (solo, "psx")], pool)
    assert (n, sets, unrecorded) == (3, 1, None)
    assert [(r["id"], g and g["rom_ids"]) for r, _, g in app.queued] == [(2, [1, 2, 3]), (3, [1, 2, 3]), (9, None)]
    assert app.adopted == [(1, [1, 2, 3])]


def test_every_disc_already_here_makes_the_playlist(rb, monkeypatch):
    monkeypatch.setattr(rommlib, "find_disc_set", lambda *a: pytest.fail("asked RomM"))
    d1, d2 = _disc(1, 1), _disc(2, 2)
    app = _App(rb, here={1, 2})
    pool = [(d1, "psx"), (d2, "psx")]
    assert rb.App.queue_bulk(app, [(d1, "psx")], pool) == (0, 1, None, 1)


def test_picked_discs_still_find_their_set_in_romm(rb, monkeypatch):
    """Without a whole listing (picked games, a filtered list) the set comes from RomM, once a set."""
    d1, d2, d3 = _disc(1, 1), _disc(2, 2), _disc(3, 3)
    asked = []
    monkeypatch.setattr(rommlib, "find_disc_set", lambda api, r: (asked.append(r["id"]) or
                                                                  ([(1, d1), (2, d2), (3, d3)], [])))
    app = _App(rb)
    n, sets, _, _ = rb.App.queue_bulk(app, [(d2, "psx"), (d3, "psx")])
    assert asked == [2] and (n, sets) == (3, 1)


def test_two_copies_of_a_disc_in_a_listing_never_mix(rb, monkeypatch):
    """"Disc 01" and "Disc 1" of the same game in one listing: the set is the copies written the same
    way (pick_disc_set, as find_disc_set picks), from the listing, with nothing asked of RomM."""
    a, b, c = _disc(1, 1), _disc(2, 2), dict(_disc(3, 1), fs_name_no_ext="Lorem Saga (USA) (Disc 01)")
    asked = []
    monkeypatch.setattr(rommlib, "find_disc_set", lambda api, r: asked.append(r["id"]))
    app = _App(rb)
    pool = [(x, "psx") for x in (a, b, c)]
    rb.App.queue_bulk(app, [(a, "psx"), (b, "psx"), (c, "psx")], pool)
    assert asked == []
    assert [(r["id"], g and g["rom_ids"]) for r, _, g in app.queued] == [(1, [1, 2]), (2, [1, 2]), (3, None)]


def test_a_bulk_download_puts_named_discs_in_one_set(rb):
    """Discs with names of their own after the disc tag are one set; a revised disc 1 shares the one
    disc 2, and the copy of disc 1 left over comes by itself."""
    names = ["Ipsum Almanac (Japan) (Disc 1) (Spring)", "Ipsum Almanac (Japan) (Disc 2) (Summer)",
             "Dolor Tactics (USA) (Disc 1)", "Dolor Tactics (USA) (Disc 1) (Rev 1)", "Dolor Tactics (USA) (Disc 2)",
             "Sit Amet Racing (USA)"]
    pool = [({"id": i + 1, "platform_id": 6, "fs_name_no_ext": n, "name": n.split(" (")[0]}, "psx")
            for i, n in enumerate(names)]
    groups = rb.App.expand_sets(_App(rb), pool, pool)
    assert [(g and g["base"], [r["id"] for r, _ in members]) for g, members in groups] == [
        ("Ipsum Almanac (Japan)", [1, 2]), ("Dolor Tactics (USA)", [3, 5]), (None, [4]), (None, [6])]


def test_a_bulk_download_keeps_two_editions_apart(rb):
    """A plain and a limited edition in one listing: a set each, whichever disc comes first."""
    names = ["Lorem Saga (Japan) (Disc 1)", "Lorem Saga (Japan) (Disc 1) (Genteiban)", "Lorem Saga (Japan) (Disc 2)",
             "Lorem Saga (Japan) (Disc 2) (Genteiban)", "Lorem Saga (Japan) (Disc 3) (Genteiban)"]
    pool = [({"id": i + 1, "platform_id": 6, "fs_name_no_ext": n, "name": "Lorem Saga"}, "psx") for i, n in enumerate(names)]
    groups = rb.App.expand_sets(_App(rb), pool, pool)
    assert [(g and g["base"], [r["id"] for r, _ in members]) for g, members in groups] == [
        ("Lorem Saga (Japan)", [1, 3]), ("Lorem Saga (Japan) (Genteiban)", [2, 4, 5])]


def test_a_list_of_any_size_can_be_downloaded(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: None)
    scr = rb.GameListScreen(app, "Lorem", platform={"id": 6, "_system": "psx", "display_name": "Lorem"})
    scr.server_total = 25000
    [entry] = [e for e in scr.list_actions() if e[0] == "Download every game in this list"]
    assert entry[2] is not None and "25,000 games" in entry[1]


def test_many_games_at_once_bring_a_switch_games_update_and_dlc(rb):
    """A list, a collection, Backlog, a kept collection (all queue_bulk): a Switch or PS4 game is
    asked for with its update and DLC, as "Download with its update and DLC" asks for one; another
    system's game is as it was. Off in Settings, only the games."""
    games = [({"id": 1, "platform_id": 9, "fs_name_no_ext": "Lorem Kart"}, "switch"),
             ({"id": 2, "platform_id": 6, "fs_name_no_ext": "Sit Amet Racing (USA)"}, "psx"),
             ({"id": 3, "platform_id": 8, "fs_name_no_ext": "Ipsum Runner"}, "ps4")]
    app = _App(rb)
    rb.App.queue_bulk(app, games)
    assert [(r["id"], r.get("_extras")) for r, _, _ in app.queued] == [(1, True), (2, None), (3, True)]
    assert "_extras" not in games[0][0]                     # the listing's own record is left as it is
    app = _App(rb)
    app.cfg = dict(app.cfg, bulk_extras=False)
    rb.App.queue_bulk(app, games)
    assert [r.get("_extras") for r, _, _ in app.queued] == [None, None, None]
