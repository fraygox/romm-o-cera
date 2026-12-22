#!/usr/bin/env python3
"""A tiny fake RomM API for developing and screenshotting RomM Browser
without a real server — or a real library.

  python tools/mock_romm.py [--port 8765] [--rate-mb 12] [--no-ra]

Then point the app at it: ROMM_URL=http://127.0.0.1:8765 ROMM_TOKEN=demo.
Implements only what the app uses (platforms, collections, roms list/detail,
filters, random picks and recommendations, content downloads with Range,
covers, screenshots, your statuses/notes/RA progress (users/me), pairing),
plus GitHub's release-notes route for What's new
(ROMM_BROWSER_GITHUB_API=<this url>).
Any bearer token is accepted; the pairing code ABCD2345 works once.

The library starts with real open-license homebrew games (tools/mock_assets: names,
covers made from their title screens, screenshots, short descriptions written for this
mock; every asset's author, license and source in tools/mock_assets/CREDITS.md), then
thousands of invented filler titles with generated covers so platforms look full.
"""
import argparse
import hashlib
import io
import json
import os
import queue
import random
import re
import struct
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PUSH_PATH = "/ws/socket.io/"
MS_PER_YEAR = 365.25 * 24 * 3600 * 1000

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock_assets")

PLATFORMS = [  # id, fs_slug, display name
    (1, "nes", "Nintendo Entertainment System"),
    (2, "gb", "Game Boy"),
    (3, "gba", "Game Boy Advance"),
    (4, "snes", "Super Nintendo Entertainment System"),
    (5, "genesis", "Sega Mega Drive/Genesis"),
    (6, "ps1", "PlayStation"),
    (7, "dreamcast", "Dreamcast"),
    (8, "ps2", "PlayStation 2"),
    (9, "n64", "Nintendo 64"),
    (10, "saturn", "Sega Saturn"),
    (11, "pc-fx", "PC-FX"),
    (12, "zxs", "ZX Spectrum"),
    (13, "gbc", "Game Boy Color"),
    (14, "mastersystem", "Sega Master System"),
    (15, "turbografx16", "TurboGrafx-16/PC Engine"),
    (16, "switch", "Nintendo Switch"),
]
PID = {slug: pid for pid, slug, _ in PLATFORMS}


def load_real():
    """The open-license homebrew games (tools/mock_assets/games.json; credits in CREDITS.md):
    real names, years, developers, our own short descriptions, covers and screenshots."""
    with open(os.path.join(ASSETS, "games.json")) as f:
        return json.load(f)


# Filler: invented titles from two plain word lists (none is a real game's name), so a
# platform can hold thousands of games after its real ones.
FILL_A = ["Amber", "Brass", "Cobalt", "Copper", "Velvet", "Paper", "Clockwork", "Marble", "Mossy", "Rusty",
          "Tidal", "Willow", "Saffron", "Pebble", "Thistle", "Juniper", "Quartz", "Maple", "Cinder", "Drizzle",
          "Fennel", "Gossamer", "Indigo", "Kettle", "Lilac", "Murmur", "Nimbus", "Oyster", "Pumice", "Quill",
          "Russet", "Sorrel", "Tamarind", "Umber", "Vesper", "Wicker", "Yarrow", "Zephyr", "Tangerine", "Bramble"]
FILL_B = ["Orchard", "Lighthouse", "Caravan", "Foundry", "Harbor", "Meadow", "Observatory", "Workshop", "Lagoon",
          "Monastery", "Railway", "Glacier", "Bazaar", "Aviary", "Archive", "Ferry", "Quarry", "Terrace", "Kite",
          "Comet", "Beacon", "Tortoise", "Heron", "Otter", "Badger", "Lantern", "Compass", "Pagoda", "Windmill",
          "Teapot"]
SUFFIX = ["", "", "", " II", " 3", " Racing", " Quest", " Rally", " Tactics", " Party", " Deluxe", " Derby",
          " Odyssey", " Chronicles", " Turbo", " Puzzle", " Golf", " Pinball", " Adventure", " Saga"]
FILL_DEVS = ["Placeholder Soft", "Filler Works", "Sample Studio"]
FILL_TEXT = ["A {g} game about a {a} {b}.", "Explore the {a} {b} in this {g} game.",
             "A {g} game: reach the {b} before the {a} season ends.",
             "Build, fight and race your way around the {a} {b}.", "Puzzles and secrets in a {a} {b}."]
GENRES = ["Action", "Adventure", "Platform", "Puzzle", "Racing", "Role-Playing", "Shooter",
          "Sports", "Fighting", "Strategy", "Simulation", "Arcade"]
REGIONS = [["USA"], ["USA"], ["Europe"], ["Japan"], ["World"], ["USA", "Europe"]]
COUNTS = {1: 1240, 2: 610, 3: 820, 4: 980, 5: 760, 6: 1460, 7: 420, 8: 1310, 9: 330,
          10: 290, 11: 40, 12: 900, 13: 540, 14: 380, 15: 260}
DISC = {6: (300, 700), 7: (900, 1200), 8: (1200, 4200), 10: (300, 650), 11: (300, 600)}  # MB
CART = {1: (0.03, 0.5), 2: (0.03, 1), 3: (2, 16), 4: (0.5, 4), 5: (0.5, 4), 9: (4, 64),
        12: (0.02, 0.1), 13: (0.1, 2), 14: (0.03, 0.5), 15: (0.1, 1)}


def is_real(r):
    return bool(r.get("_slug"))


def build_library(seed=7):
    rng = random.Random(seed)
    roms = []
    rid = 1
    plat = {p[0]: p for p in PLATFORMS}

    def add(pid, name, year, dev, genre, players, summary, regions, size, rating, slug=None):
        nonlocal rid
        slug_ = plat[pid][1]
        disc = pid in DISC and not slug
        tag = "(%s)" % ", ".join(regions)
        fs_no_ext = "%s %s" % (name.replace(":", " -"), tag)
        multi = disc and pid in (6, 7) and rng.random() < 0.5    # some folder roms
        nested = disc and pid == 8 and rng.random() < 0.1        # folder holding one .iso
        fs_name = fs_no_ext if (multi or nested) else fs_no_ext + ".zip"
        r = {
            "id": rid, "platform_id": pid, "platform_slug": slug_, "platform_fs_slug": slug_,
            "platform_display_name": plat[pid][2],
            "name": name, "fs_name": fs_name, "fs_name_no_ext": fs_no_ext,
            "fs_extension": "" if multi else "zip", "fs_size_bytes": int(size),
            "regions": regions, "summary": summary,
            "metadatum": {"genres": list(genre), "first_release_date": int((year - 1970 + 0.5) * MS_PER_YEAR),
                          "player_count": players, "developers": [dev], "publishers": [dev],
                          "average_rating": rating},
            "path_cover_small": "/covers/%d.png?s=1" % rid,
            "path_cover_large": "/covers/%d.png?s=2" % rid,
            "has_multiple_files": multi, "has_nested_single_file": nested,
            "tags": [] if slug else rng.choice([[], [], [], [], ["Proto"], ["Beta 1"], ["Demo"], ["Hack"]]),
            "verified": True if slug else rng.random() < 0.85,
            "updated_at": "2026-%02d-%02dT10:00:00Z" % (8 + rid % 3, 1 + rid % 28),
            "full_path": "roms/%s/%s" % (slug_, fs_name),
        }
        if slug:
            r["_slug"] = slug
        if multi:
            ext = ".gdi" if pid == 7 else ".cue"
            sheet = "%s%s" % (fs_no_ext, ext)
            tracks = ["track01.bin", "track02.raw", "track03.bin"] if pid == 7 else [fs_no_ext + ".bin"]
            files = [(sheet, 120)] + [(t, size // len(tracks)) for t in tracks]
            r["files"] = [{"id": rid * 10 + i, "rom_id": rid, "file_name": fn, "file_size_bytes": int(sz),
                           "category": "game", "full_path": "%s/%s" % (r["full_path"], fn)}
                          for i, (fn, sz) in enumerate(files)]
            r["fs_size_bytes"] = sum(f["file_size_bytes"] for f in r["files"])
        elif nested:
            fn = fs_no_ext + ".iso"
            r["files"] = [{"id": rid * 10, "rom_id": rid, "file_name": fn, "file_size_bytes": int(size),
                           "category": "game", "full_path": "%s/%s" % (r["full_path"], fn)}]
            r["fs_extension"] = ""
        else:
            r["files"] = [{"id": rid * 10, "rom_id": rid, "file_name": fs_name,
                           "file_size_bytes": int(size), "category": "game", "full_path": r["full_path"]}]
        roms.append(r)
        rid += 1

    for g in load_real():
        rating = 70 + int(hashlib.md5(g["slug"].encode()).hexdigest()[:4], 16) % 26
        add(PID[g["platform"]], g["name"], g["year"], g["developer"], g["genres"], g["players"], g["summary"],
            ["World"], max(g["rom_size"], 16 * 1024), rating, slug=g["slug"])
    seen = {(r["platform_id"], r["name"].lower()) for r in roms}
    for pid, n in COUNTS.items():
        made = sum(1 for r in roms if r["platform_id"] == pid)
        while made < n:
            a, b = rng.choice(FILL_A), rng.choice(FILL_B)
            name = (rng.choice(["%s %s", "%s %s", "The %s %s"]) % (a, b)) + rng.choice(SUFFIX)
            if (pid, name.lower()) in seen:
                continue
            seen.add((pid, name.lower()))
            lo, hi = DISC.get(pid) or CART.get(pid, (0.1, 1))
            genre = rng.sample(GENRES, rng.choice([1, 2]))
            add(pid, name, rng.randint(1985, 2008), rng.choice(FILL_DEVS), genre,
                rng.choice(["1", "1-2", "1-4"]),
                rng.choice(FILL_TEXT).format(g=genre[0].lower(), a=a.lower(), b=b.lower()),
                rng.choice(REGIONS), rng.uniform(lo, hi) * 1024 * 1024, rng.randint(55, 95))
            made += 1
    return roms


def _disc_zip(stem, seed, size=600 * 1024):
    """A real zip holding <stem>.cue + <stem>.bin (deterministic bytes)."""
    import zipfile
    import zlib
    rng = random.Random(seed)
    binary = bytes(rng.getrandbits(8) for _ in range(256)) * (size // 256)
    cue = ('FILE "%s.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n' % stem).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in ((stem + ".cue", cue), (stem + ".bin", binary)):
            z.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), data)
    members = [{"name": n, "size": len(d), "crc_hash": "%08x" % zlib.crc32(d),
                "md5_hash": hashlib.md5(d).hexdigest(), "sha1_hash": hashlib.sha1(d).hexdigest()}
               for n, d in ((stem + ".cue", cue), (stem + ".bin", binary))]
    return buf.getvalue(), members


# Fixed test fixtures appended after the generated library (ids continue).
# (platform id, rom name, fs stem, tags) — the multi-disc cases the app must
# handle: a full set, the same set again tagged "Disc 01" (only discs 1-2),
# another region of it, an incomplete set (no disc 2), plus carts whose
# download is corrupt (wrong checksum) or flaky (503 twice, then fine).
SPECIAL = [
    (6, "Lorem Odyssey", "Lorem Odyssey (USA) (Disc 1)"),
    (6, "Lorem Odyssey", "Lorem Odyssey (USA) (Disc 2)"),
    (6, "Lorem Odyssey", "Lorem Odyssey (USA) (Disc 3)"),
    (6, "Lorem Odyssey", "Lorem Odyssey (USA) (Disc 01)"),
    (6, "Lorem Odyssey", "Lorem Odyssey (USA) (Disc 02)"),
    (6, "Lorem Odyssey", "Lorem Odyssey (Europe) (Disc 1)"),
    (6, "Lorem Odyssey", "Lorem Odyssey (Europe) (Disc 2)"),
    (6, "Ipsum Saga", "Ipsum Saga (Japan) (Disc 1)"),
    (6, "Ipsum Saga", "Ipsum Saga (Japan) (Disc 3)"),
    (3, "Corrupt Cart", "Corrupt Cart (USA)"),
    (3, "Flaky Cart", "Flaky Cart (USA)"),
]


def add_special(roms):
    plat = {p[0]: p for p in PLATFORMS}
    rid = max(r["id"] for r in roms) + 1
    made = []
    for pid, name, stem in SPECIAL:
        slug = plat[pid][1]
        if pid == 6:
            data, members = _disc_zip(stem, rid)
        else:
            import zipfile
            import zlib
            rom_bytes = bytes(range(256)) * 512
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                z.writestr(zipfile.ZipInfo(stem + ".gba", date_time=(2020, 1, 1, 0, 0, 0)), rom_bytes)
            data = buf.getvalue()
            members = [{"name": stem + ".gba", "size": len(rom_bytes),
                        "crc_hash": "%08x" % zlib.crc32(rom_bytes),
                        "md5_hash": hashlib.md5(rom_bytes).hexdigest(),
                        "sha1_hash": hashlib.sha1(rom_bytes).hexdigest()}]
            if name == "Corrupt Cart":        # RomM's record disagrees with what's served
                members[0] = dict(members[0], crc_hash="deadbeef", sha1_hash="0" * 40)
        fs_name = stem + ".zip"
        # like RomM: an archive's file-level hashes describe its contents, not the zip
        sha1 = members[0]["sha1_hash"] if len(members) == 1 else hashlib.sha1(
            "".join(m["sha1_hash"] for m in members).encode()).hexdigest()
        regions = [re.search(r"\((USA|Europe|Japan)\)", stem).group(1)]
        r = {
            "id": rid, "platform_id": pid, "platform_slug": slug, "platform_fs_slug": slug,
            "platform_display_name": plat[pid][2], "name": name, "fs_name": fs_name,
            "fs_name_no_ext": stem, "fs_extension": "zip", "fs_size_bytes": len(data),
            "regions": regions, "summary": "A test fixture for the mock RomM.",
            "metadatum": {"genres": ["Role-Playing"], "first_release_date": int(29 * MS_PER_YEAR),
                          "player_count": "1", "developers": ["Lorem Ipsum Soft"],
                          "publishers": ["Lorem Ipsum Soft"], "average_rating": 80},
            "path_cover_small": "/covers/%d.png?s=1" % rid, "path_cover_large": "/covers/%d.png?s=2" % rid,
            "has_multiple_files": False, "has_nested_single_file": False, "tags": [], "verified": True,
            "updated_at": "2026-%02d-%02dT10:00:00Z" % (9 + rid % 2, 1 + rid % 28),
            "full_path": "roms/%s/%s" % (slug, fs_name),
            "files": [{"id": rid * 10, "rom_id": rid, "file_name": fs_name, "file_size_bytes": len(data),
                       "category": "game", "full_path": "roms/%s/%s" % (slug, fs_name),
                       "sha1_hash": sha1, "md5_hash": None, "crc_hash": None,
                       "archive_members": members}],
            "_data": data,
        }
        if name in ("Lorem Odyssey", "Flaky Cart"):      # a manual + RetroAchievements data
            r.update(has_manual=True, path_manual="roms/%d/%d/manual/%d.pdf" % (pid, rid, rid),
                     ra_id=1000 + rid, merged_ra_metadata={"achievements": [
                         {"title": "Lorem %d" % i, "points": p} for i, p in enumerate((5, 10, 25))]})
        made.append(r)
        roms.append(r)
        rid += 1
    # IGDB-style siblings: every Lorem Odyssey copy is a "sibling" of the others
    lo = [r for r in made if r["name"] == "Lorem Odyssey"]
    for r in lo:
        r["sibling_roms"] = [sibling(o) for o in lo if o is not r]
    return made


# A Switch game the way RomM keeps one with its update and DLC: a folder holding the game, with
# update/ (two versions: only the newest is fetched) and dlc/ beside it (RomM's file categories
# "update" and "dlc"). Invented title; the files are small stand-ins, not real packages.
SWITCH_GAME = ("Ipsum Islands", "0100A1B2C3D40000")


def mock_guide(game):
    """An invented text guide for an invented game, written as the old 79-column ones are: a
    boxed title, a contents list, chapters of prose, a table and a map drawn with characters."""
    rule = "=" * 79
    out = [rule, ("%s - Walkthrough" % game).center(79), "Version 1.2, by lorem_ipsum".center(79), rule, "",
           "  CONTENTS", "  --------", ""]
    chapters = ["Getting started", "The Quiet Marsh", "Dolor Caverns", "The Clockwork Keep", "Amet Summit",
                "Side quests", "Items and shops", "Bosses", "Secrets", "Credits"]
    out += ["    %2d. %s %s [%02d]" % (i, c, "." * (52 - len(c)), i) for i, c in enumerate(chapters, 1)] + [""]
    prose = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. Head east from the gate and talk to the "
             "ferryman twice; the second time he hands over the Brass Key. Sed do eiusmod tempor incididunt ut "
             "labore et dolore magna aliqua, so stock up on Tonics before the bridge.")
    for i, c in enumerate(chapters, 1):
        out += [rule, " [%02d] %s" % (i, c.upper()), rule, ""]
        words, line = prose.split(), "  "
        for _ in range(3):
            for w in words:
                if len(line) + len(w) + 1 > 78:
                    out.append(line.rstrip())
                    line = "  "
                line += w + " "
            out += [line.rstrip(), ""]
            line = "  "
        if i in (2, 3, 4):
            out += ["      +-------+-------+-------+", "      |  A1   |  A2 * |  A3   |      * = chest",
                    "      +---  --+--  ---+-------+      S = save point", "      |  B1 S    B2   |  B3 ! |      ! = boss door",
                    "      +-------+-------+--  ---+", ""]
        if i == 7:
            out += ["  Item            Price   Sold at          Effect", "  --------------  ------  ---------------  ---------------------------"]
            out += ["  %-14s  %5d G  %-15s  %s" % (n, p, s, e) for n, p, s, e in (
                ("Tonic", 30, "Every shop", "Restores 40 HP"), ("Ether", 120, "Marsh, Keep", "Restores 20 MP"),
                ("Brass Key", 0, "(ferryman)", "Opens the east gate"), ("Lantern", 250, "Caverns", "Lights dark rooms"),
                ("Feather", 500, "Summit", "Returns to the last save point"))] + [""]
        out += ["  %2d.%d  %s" % (i, k, "Step %d: lorem ipsum dolor sit amet, then go %s." % (k, d))
                for k, d in enumerate(("north", "east", "down the stairs", "back to town", "through the gate"), 1)] + [""]
    return ("\r\n".join(out) + "\r\n").encode()


def add_walkthrough(roms):
    """A text walkthrough on the featured game (without the real assets: the first Lorem Odyssey),
    as RomM lists one it fetched: a file of the game's in the "walkthrough" category (the game's
    own record is otherwise left as it is). The guide's words are invented."""
    r = next((r for r in roms if r["name"] == FEATURED), None) or next(r for r in roms if r["name"] == "Lorem Odyssey")
    data = mock_guide(r["name"])
    r["files"].append({"id": r["id"] * 10 + 7, "rom_id": r["id"], "file_name": "Walkthrough by lorem_ipsum.txt",
                       "file_size_bytes": len(data), "category": "walkthrough",
                       "full_path": "%s/walkthrough/Walkthrough by lorem_ipsum.txt" % r["full_path"].rsplit(".", 1)[0],
                       "md5_hash": hashlib.md5(data).hexdigest(), "_data": data})
    return r


def mock_patch(ext, seed):
    """A file with the header and trailer of a patch in that format and invented bytes between
    (it patches nothing: no game is changed by it)."""
    body = hashlib.sha1(("mock-patch-%s" % seed).encode()).digest() * 3
    return {".ips": b"PATCH" + body + b"EOF", ".bps": b"BPS1" + body, ".ups": b"UPS1" + body}[ext]


MOCK_PATCHES = (("patch", "Bug Fix (v1.1).ips"), ("hack", "Hard Mode by lorem_ipsum.bps"), ("patch", "Readme.txt"))


def add_patches(roms):
    """Patches on the same game as the walkthrough, as RomM 5.5 lists them: files of the game's
    in the "patch" category, which is every file of its patch/ folder (a readme too) and a
    patch file wherever else it lies (here among its hacks). Their names are invented."""
    r = next((r for r in roms if r["name"] == FEATURED), None) or next(r for r in roms if r["name"] == "Lorem Odyssey")
    for k, (folder, name) in enumerate(MOCK_PATCHES):
        ext = os.path.splitext(name)[1]
        data = mock_patch(ext, name) if ext != ".txt" else b"Apply to the World release.\r\n"
        r["files"].append({"id": r["id"] * 10 + 3 + k, "rom_id": r["id"], "file_name": name,
                           "file_size_bytes": len(data), "category": "patch", "missing_from_fs": False,
                           "full_path": "%s/%s/%s" % (r["full_path"].rsplit(".", 1)[0], folder, name),
                           "md5_hash": hashlib.md5(data).hexdigest(), "_data": data})
    return r


def add_switch(roms):
    rid = max(r["id"] for r in roms) + 1
    name, tid = SWITCH_GAME
    folder = "%s [%s]" % (name, tid)
    full = "roms/switch/%s" % folder
    parts = [("game", "%s [%s][v0].nsp" % (name, tid), 48 << 10),
             ("update", "update/%s [%s][v65536].nsp" % (name, tid[:-3] + "800"), 8 << 10),
             ("update", "update/%s [%s][v131072].nsp" % (name, tid[:-3] + "800"), 12 << 10),
             ("dlc", "dlc/%s - Lorem Pack [%s][v0].nsp" % (name, tid[:-4] + "1001"), 6 << 10),
             ("dlc", "dlc/%s - Dolor Pack [%s][v0].nsp" % (name, tid[:-4] + "1002"), 4 << 10)]
    files = []
    for i, (cat, rel, size) in enumerate(parts):
        data = (("MOCK-%s-%d|" % (cat, i)).encode() * (size // 8 + 1))[:size]
        files.append({"id": rid * 10 + i, "rom_id": rid, "file_name": os.path.basename(rel),
                      "file_size_bytes": size, "category": cat, "full_path": "%s/%s" % (full, rel),
                      "md5_hash": hashlib.md5(data).hexdigest(), "_data": data})
    r = {"id": rid, "platform_id": 16, "platform_slug": "switch", "platform_fs_slug": "switch",
         "platform_display_name": "Nintendo Switch", "name": name, "fs_name": folder, "fs_name_no_ext": folder,
         "fs_extension": "", "fs_size_bytes": sum(f["file_size_bytes"] for f in files),
         "regions": ["World"], "summary": "An invented Switch game with an update and two DLC packs.",
         "metadatum": {"genres": ["Adventure"], "first_release_date": int(48 * MS_PER_YEAR),
                       "player_count": "1-4", "developers": ["Lorem Ipsum Soft"],
                       "publishers": ["Lorem Ipsum Soft"], "average_rating": 82},
         "path_cover_small": "/covers/%d.png?s=1" % rid, "path_cover_large": "/covers/%d.png?s=2" % rid,
         "has_multiple_files": True, "has_nested_single_file": False, "tags": [], "verified": True,
         "updated_at": "2026-11-20T10:00:00Z", "full_path": full, "files": files}
    roms.append(r)
    return r


# One game in several regions and versions, the way RomM files them: each a rom of its own, the others its
# sibling_roms (the roms of a platform sharing a metadata id). Invented titles, small real zips. What a listing
# with group_by_meta_id shows of each (GROUP_ORDER) is the first stem here.
REGION_COPIES = [
    (13, "Adipiscing Alley", ["Adipiscing Alley (USA)", "Adipiscing Alley (Europe)", "Adipiscing Alley (Japan)",
                              "Adipiscing Alley (USA) (Rev 1)", "Adipiscing Alley (USA) (Beta)"]),
    (13, "Adipiscing Arena", ["Adipiscing Arena (Europe)", "Adipiscing Arena (Japan)"]),
    (13, "Adipiscing Athletics", ["Adipiscing Athletics (Japan)", "Adipiscing Athletics (World) (Proto)"]),
]


def add_regions(roms):
    import zipfile
    import zlib
    plat = {p[0]: p for p in PLATFORMS}
    rid = max(r["id"] for r in roms) + 1
    made = []
    for pid, name, stems in REGION_COPIES:
        slug, group = plat[pid][1], []
        for stem in stems:
            rom_bytes = bytes((rid + i) % 256 for i in range(256)) * 128
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                z.writestr(zipfile.ZipInfo(stem + ".gbc", date_time=(2020, 1, 1, 0, 0, 0)), rom_bytes)
            data, fs_name = buf.getvalue(), stem + ".zip"
            sha1 = hashlib.sha1(rom_bytes).hexdigest()
            tags = re.findall(r"\(([^)]*)\)", stem)
            r = {
                "id": rid, "platform_id": pid, "platform_slug": slug, "platform_fs_slug": slug,
                "platform_display_name": plat[pid][2], "name": name, "fs_name": fs_name,
                "fs_name_no_ext": stem, "fs_extension": "zip", "fs_size_bytes": len(data),
                "regions": [tags[0]], "summary": "An invented game RomM holds in several regions and versions.",
                "metadatum": {"genres": ["Sport"], "first_release_date": int(30 * MS_PER_YEAR),
                              "player_count": "1-2", "developers": ["Lorem Ipsum Soft"],
                              "publishers": ["Lorem Ipsum Soft"], "average_rating": 78},
                "path_cover_small": "/covers/%d.png?s=1" % rid, "path_cover_large": "/covers/%d.png?s=2" % rid,
                "has_multiple_files": False, "has_nested_single_file": False, "tags": tags[1:], "verified": True,
                "updated_at": "2026-10-%02dT10:00:00Z" % (1 + rid % 28),
                "full_path": "roms/%s/%s" % (slug, fs_name),
                "files": [{"id": rid * 10, "rom_id": rid, "file_name": fs_name, "file_size_bytes": len(data),
                           "category": "game", "full_path": "roms/%s/%s" % (slug, fs_name),
                           "sha1_hash": sha1, "md5_hash": None, "crc_hash": None,
                           "archive_members": [{"name": stem + ".gbc", "size": len(rom_bytes),
                                                "crc_hash": "%08x" % zlib.crc32(rom_bytes),
                                                "md5_hash": hashlib.md5(rom_bytes).hexdigest(),
                                                "sha1_hash": sha1}]}],
                "_data": data,
            }
            group.append(r)
            rid += 1
        for r in group:
            r["sibling_roms"] = [sibling(o) for o in group if o is not r]
        made += group
    roms.extend(made)
    return made


def sibling(r):
    """A rom as another's sibling_roms names it."""
    return {"id": r["id"], "name": r["name"], "fs_name_no_ext": r["fs_name_no_ext"],
            "fs_name_no_tags": re.sub(r"\s*[(\[][^)\]]*[)\]]", "", r["fs_name_no_ext"]).strip(),
            "is_main_sibling": bool((r.get("rom_user") or {}).get("is_main_sibling"))}


# What RomM lists of a game's versions with group_by_meta_id (5.5): the one you made the main version, a full
# release before a prototype, beta or demo, its region order (config.yml scan.priority.region; here its
# default), the file name, the id. The rest of the listing's filters are applied first.
REGION_ORDER = ("USA", "World", "Europe", "Japan")
PRERELEASE = re.compile(r"\((proto|beta|demo|sample|alpha)", re.I)


def group_order(r):
    region = (r.get("regions") or [None])[0]
    return (not (r.get("rom_user") or {}).get("is_main_sibling"), bool(PRERELEASE.search(r["fs_name_no_ext"])),
            REGION_ORDER.index(region) if region in REGION_ORDER else len(REGION_ORDER), r["fs_name_no_ext"], r["id"])


def one_per_game(items):
    """items with each game's versions as the one RomM lists (group_order), in items' order."""
    best = {}
    for r in items:
        key = min([r["id"]] + [s["id"] for s in r.get("sibling_roms") or []])
        if key not in best or group_order(r) < group_order(best[key]):
            best[key] = r
    keep = {r["id"] for r in best.values()}
    return [r for r in items if r["id"] in keep]


# Your RomM side, like 5.4's rom_user: homebrew you're playing, finished, backlogged...;
# everything else RomM's stand-in (id -1).
USER_ID = 1
# RomM's other sort fields, and the value each goes by
ORDERS = {"platform_id": lambda r: r["platform_id"], "fs_size_bytes": lambda r: r["fs_size_bytes"],
          "fs_name": lambda r: r["fs_name"].lower(), "updated_at": lambda r: r["updated_at"],
          "first_release_date": lambda r: r["metadatum"].get("first_release_date"),
          "hltb_main_story": lambda r: (r.get("hltb_metadata") or {}).get("main_story")}
BLANK_USER = {"id": -1, "user_id": -1, "rom_id": -1, "created_at": "2026-01-01T00:00:00Z",
              "updated_at": "2026-01-01T00:00:00Z", "last_played": None, "is_main_sibling": False,
              "backlogged": False, "now_playing": False, "hidden": False, "rating": 0, "difficulty": 0,
              "completion": 0, "status": None, "pinned_media": None}
FEATURED = "Super Tilt Bro."        # playing, with a manual, RetroAchievements and your notes
USER_REAL = {   # homebrew name -> rom_user fields
    FEATURED: dict(now_playing=True, status="incomplete", rating=8, completion=55,
                   last_played="2026-10-12T19:02:00Z"),
    "Apotris": dict(now_playing=True, status="incomplete", completion=40, last_played="2026-10-11T22:10:00Z"),
    "Tobu Tobu Girl Deluxe": dict(now_playing=True, completion=15, last_played="2026-10-10T18:30:00Z"),
    "Thwaite": dict(status="finished", rating=9, completion=100, last_played="2026-09-28T20:15:00Z"),
    "Skyland": dict(status="completed_100", rating=9, completion=100, last_played="2026-08-03T21:40:00Z"),
    "uCity": dict(status="retired", rating=6, last_played="2026-07-14T10:00:00Z"),
    "Adjustris": dict(status="never_playing"),
}
# RetroAchievements sets (invented titles and descriptions) for two homebrew games, and how many of
# each you earned: the featured one part-way, the other not started (no progress entry at all)
RA_SETS = {
    FEATURED: [("First knockout", "Knock out an opponent in any mode.", 5),
               ("Untouchable", "Win a round without taking a hit.", 10),
               ("Arcade champion", "Finish arcade mode on normal or harder.", 25),
               ("Ledge artist", "Recover from below the stage ten times in one match.", 10),
               ("Hard mode", "Finish arcade mode on hard.", 50),
               ("Every fighter", "Win a match with each character.", 25),
               ("Training graduate", "Clear every training drill.", 5),
               ("Perfect run", "Finish arcade mode on hard without losing a round, and without using a "
                               "continue, from the first stage to the last.", 100)],
    "Apotris": [("Clear", "Clear your first line.", 1), ("Tetra", "Clear four lines at once.", 5),
                ("Marathon", "Reach level 15 in marathon mode.", 25)],
}
RA_EARNED = {FEATURED: 3}
SEEDS = ("Thwaite", FEATURED)       # "Because you played ..."
BACKLOG = 20


def add_user_data(roms):
    """rom_user, notes, screenshots, a manual and RetroAchievements for the featured game."""
    real = sorted((r for r in roms if is_real(r)), key=lambda r: (r["name"].lower(), r["id"]))
    picks = {r["id"]: USER_REAL[r["name"]] for r in real if r["name"] in USER_REAL}
    rest = [r for r in real if r["id"] not in picks]
    for r in (rest[::2] + rest[1::2])[:BACKLOG]:
        picks[r["id"]] = dict(backlogged=True)
    shots = {g["slug"]: len(g["shots"]) for g in load_real()}
    for r in roms:
        # when RomM first had it (by id, a day for every 40), and how long it takes to finish (a third unknown)
        r["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1767225600 + r["id"] // 40 * 86400 + r["id"] % 40))
        r["hltb_metadata"] = {"main_story": 1800 + r["id"] * 7919 % 180000} if r["id"] % 3 else None
        fields = picks.get(r["id"])
        r["rom_user"] = dict(BLANK_USER, id=r["id"], user_id=USER_ID, rom_id=r["id"], **fields) \
            if fields else dict(BLANK_USER)
        r["merged_screenshots"] = ["/assets/romm/resources/roms/%d/%d/screenshots/%d.png" % (
            r["platform_id"], r["id"], i) for i in range(shots.get(r.get("_slug"), 0))]
        notes = []
        if r["name"] in (FEATURED, "Thwaite"):
            notes = [{"id": r["id"], "title": "Where I am", "is_public": False, "tags": None,
                      "content": "Beat **arcade mode** on normal; next up, the hard stages.",
                      "created_at": "2026-10-01T10:00:00Z", "updated_at": "2026-10-11T22:12:00Z",
                      "user_id": USER_ID, "username": "demo"},
                     {"id": 10000 + r["id"], "title": "Tip", "is_public": True, "tags": None,
                      "content": "Practice the recovery jump in training first.", "created_at": "2026-09-01T10:00:00Z",
                      "updated_at": "2026-09-01T10:00:00Z", "user_id": 2, "username": "friend"}]
        r["has_notes"] = bool(notes)
        r["_notes"] = notes
        if r["name"] == FEATURED and is_real(r):
            r.update(has_manual=True, path_manual="roms/%d/%d/manual/%d.pdf" % (r["platform_id"], r["id"], r["id"]))
            # the scores behind its average, as RomM keeps them: strings, each source on its own scale
            avg = r["metadatum"]["average_rating"]
            r["igdb_metadata"] = {"total_rating": "%.1f" % (avg - 4)}
            r["ss_metadata"] = {"ss_score": "%.1f" % ((avg + 4) / 10)}
        if r["name"] in RA_SETS and is_real(r):
            r.update(ra_id=1000 + r["id"], merged_ra_metadata={"achievements": [
                {"ra_id": 50000 + 100 * r["id"] + i, "title": t, "description": d, "points": p,
                 "badge_id": str(80000 + 100 * r["id"] + i), "display_order": i, "type": None,
                 "num_awarded": 900 - 90 * i, "num_awarded_hardcore": 400 - 40 * i, "badge_url": None,
                 "badge_url_lock": None, "badge_path": None, "badge_path_lock": None}
                for i, (t, d, p) in enumerate(RA_SETS[r["name"]])]})


def users_me(roms, ra=True):
    """GET /api/users/me: you, with RetroAchievements progress for the RA games you earned some
    of (RA_EARNED of their set; RomM 5.5 names each earned one by its RA id, with the badge beside it). ra False: no RA
    account linked, as RomM sends it then (no ra_username, ra_progression {})."""
    results = []
    for r in roms:
        n = RA_EARNED.get(r["name"], 0)
        if ra and r.get("ra_id") and n and (r.get("rom_user") or BLANK_USER)["id"] != -1:
            ach = r["merged_ra_metadata"]["achievements"]
            got = [dict({"id": a["badge_id"], "ra_id": a["ra_id"], "date": "2026-10-%02d 20:00:00" % (11 - i)},
                        **({"date_hardcore": "2026-10-%02d 20:00:00" % (11 - i)} if i == 0 else {}))
                   for i, a in enumerate(ach[:n])]
            results.append({"rom_ra_id": r["ra_id"], "max_possible": len(ach), "num_awarded": n,
                            "num_awarded_hardcore": 1, "most_recent_awarded_date": "2026-10-11T20:00:00Z",
                            "highest_award_kind": None, "earned_achievements": got})
    return {"id": USER_ID, "username": "demo", "email": None, "enabled": True, "role": "viewer",
            "oauth_scopes": ["roms.read", "platforms.read"], "avatar_path": "", "last_login": None,
            "last_active": None, "ra_username": "demo" if ra else None,
            "ra_progression": {"total": len(results), "results": results} if ra else {},
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}


def on_status(r, statuses):
    """RomM's statuses filter (any): now_playing / backlogged / hidden flags, else
    the status itself; hidden games only when asked for."""
    ru = r.get("rom_user") or BLANK_USER
    if ru["hidden"] and "hidden" not in statuses:
        return False
    return any(ru.get(s) is True if s in ("now_playing", "backlogged", "hidden") else ru["status"] == s
               for s in statuses)


RELEASE_NOTES = ("## Features\n\n- Lorem ipsum: **your RomM lists** on the box.\n"
                 "- Dolor sit amet: compare a platform with RomM.\n"
                 "- Sed do eiusmod: a game's page shows its cover, facts and notes side by side, with the "
                 "one thing to do about it in the big button.\n"
                 "- Tempor incididunt: one keyboard for search, the server address and every text setting.\n\n"
                 "## Smoother on 4K\n\nUt labore et dolore magna aliqua: covers and text are kept within a "
                 "memory budget, so a long scroll through a big library stays smooth.\n\n"
                 "## Fixes\n\n"
                 "- Consectetur adipiscing: long names [scroll](https://example.com) instead of being cut off.\n"
                 "- Ut enim ad minim veniam: a download paused overnight carries on where it stopped.\n"
                 "- Quis nostrud: the hint bar says Actions on every controller.\n")


def build_collections(roms, seed=11):
    rng = random.Random(seed)
    real = [r for r in roms if is_real(r)]

    def ids(rs):
        return [r["id"] for r in rs]

    def genre(*gs):
        return [r for r in real if set(gs) & set(r["metadatum"]["genres"])]

    def by(dev):
        return [r for r in real if r["metadatum"]["developers"][0] == dev]
    ps1 = [r for r in roms if r["platform_id"] == 6]
    cols = [("Top 25: Homebrew Heroes", ids(sorted(real, key=lambda r: -r["metadatum"]["average_rating"])[:25])),
            ("Theme: Open Source Gems", ids(real)),
            ("Theme: Puzzle Box", ids(genre("Puzzle"))),
            ("Theme: Couch Co-op & Party", ids(r for r in real if r["metadatum"]["player_count"] != "1")),
            ("Theme: Jump & Run", ids(genre("Platform", "Arcade"))),
            ("Series: Damian Yerrick", ids(by("Damian Yerrick"))),
            ("Series: AntonioND", ids(by("AntonioND"))),
            ("Series: Sik", ids(by("Sik"))),
            ("Top 100: PlayStation", ids([r for r in ps1 if is_real(r)] + [r for r in ps1 if not is_real(r)])[:100]),
            ("Tonight: Weekend Picks", ids(rng.sample(real, 7))),     # one-off colon: not a tag
            ("Weekend Favourites", ids(rng.sample(real, 11)))]
    about = {"Top 25: Homebrew Heroes": "The best-rated homebrew here, by the average of its ratings. "
                                        "Every one of them is free to share.",
             "Theme: Open Source Gems": "Games whose source is open: read it, build it, change it. Most "
                                        "of them are small enough to try in a minute.",
             "Theme: Couch Co-op & Party": "Two or more on one screen. Hand a pad to whoever is on the sofa."}
    favs = {"Theme: Couch Co-op & Party", "Weekend Favourites"}        # marked favourite in RomM
    return [{"id": i + 1, "name": n, "rom_count": len(ids_), "rom_ids": ids_, "is_favorite": n in favs,
             "description": about.get(n, "")}
            for i, (n, ids_) in enumerate(cols)]


MORE_MOODS = ["Nights", "Picks", "Favourites", "Gems", "Classics", "Rainy Days", "Long Weekends", "Party",
              "Cosy", "Speedruns", "Deep Cuts", "First Hours", "Comfort Games", "Late Shift"]


def build_more(roms, n, first_id=100, seed=17):
    """n more collections, the mix of a curated server (mostly Series, then Themes, Top-N lists
    and a few of a kind of its own), homebrew first: screenshots and tests at scale."""
    rng = random.Random(seed)
    real = [r["id"] for r in roms if is_real(r)]
    filler = [r["id"] for r in roms if not is_real(r)]
    out, seen = [], set()
    while len(out) < n:
        k = len(out) % 7
        ids = None
        if k < 3:
            name = "Series: %s %s" % (rng.choice(FILL_A), rng.choice(FILL_B))
        elif k < 5:
            name = "Theme: %s %s" % (rng.choice(FILL_A), rng.choice(MORE_MOODS))
        elif k == 5:
            top, (pid, _, pname) = rng.choice([10, 25, 50, 100]), rng.choice(PLATFORMS)
            name = "Top %d: %s" % (top, pname)
            mine = [r for r in roms if r["platform_id"] == pid]
            ids = [r["id"] for r in mine if is_real(r)] + [r["id"] for r in mine if not is_real(r)]
            ids = ids[:top]
        else:
            name = "Picks: %s %s" % (rng.choice(FILL_A), rng.choice(MORE_MOODS))
        if name in seen:
            continue
        seen.add(name)
        if ids is None:
            ids = rng.sample(real, rng.randint(4, 12)) + rng.sample(filler, rng.randint(0, 80))
        out.append({"id": first_id + len(out), "name": name, "rom_count": len(ids), "rom_ids": ids})
    return out


def collection_record(c, by_id):
    """A collection as RomM 5 lists it: its game ids and, like RomM's own cards, up to four of its
    games' covers (path_covers_small)."""
    out = dict(c)
    out["path_covers_small"] = [by_id[i]["path_cover_small"] for i in c["rom_ids"][:4] if i in by_id]
    return out


def build_smart(roms):
    short = [r["id"] for r in roms if r["fs_size_bytes"] < 64 * 1024]
    multi = [r["id"] for r in roms if r["metadatum"]["player_count"] == "1-4"]
    return [{"id": 1, "name": "Tiny games (< 64 KB)", "rom_count": len(short), "rom_ids": short},
            {"id": 2, "name": "Four-player games", "rom_count": len(multi), "rom_ids": multi}]


def build_virtual(roms, vtype):
    import base64
    key = {"genre": "genres", "company": "developers"}.get(vtype)
    groups = {}
    if key:
        for r in roms:
            for v in r["metadatum"][key]:
                groups.setdefault(v, []).append(r["id"])
    out = []
    for name, ids in sorted(groups.items()):
        vid = base64.b64encode(json.dumps({"name": name, "type": vtype}).encode()).decode()
        out.append({"id": vid, "name": name, "type": vtype, "rom_count": len(ids), "rom_ids": ids})
    return out


def build_series_library(roms, seed=23):
    """A curated server of the shape of a real one seen (--series-library): 172 collections,
    nearly all "Series: ...", the longest name 46 characters, a few favourites and a few Themes;
    invented names only."""
    rng = random.Random(seed)
    real = [r["id"] for r in roms if is_real(r)]
    filler = [r["id"] for r in roms if not is_real(r)]
    out, seen = [], set()
    long_names = ["Series: The Tamarind Lighthouse Keeper Chronicles",        # 46 characters after "Series: "
                  "Series: Quill & Saffron: Adventures Beyond the Glacier"]
    while len(out) < 172:
        k = len(out)
        if k < len(long_names):
            name = long_names[k]
        elif k % 40 == 7:
            name = "Theme: %s %s" % (rng.choice(FILL_A), rng.choice(MORE_MOODS))
        else:
            name = "Series: %s %s" % (rng.choice(FILL_A), rng.choice(FILL_B))
        if name in seen:
            continue
        seen.add(name)
        ids = rng.sample(real, rng.randint(1, 9)) + rng.sample(filler, rng.randint(0, 20))
        out.append({"id": 300 + k, "name": name, "rom_count": len(ids), "rom_ids": ids,
                    "is_favorite": k in (5, 40, 90)})
    return out


SERIES_VIRTUAL = {"franchise": 980, "collection": 1397, "mode": 9}     # with genre and company: 2,452 in all (--series-library)


def build_many_virtual(roms, vtype, n, seed=29):
    """n invented virtual collections of vtype, each a few games (--series-library)."""
    import base64
    rng = random.Random(seed + len(vtype))
    ids = [r["id"] for r in roms]
    out, seen = [], set()
    while len(out) < n:
        name = "%s %s" % (rng.choice(FILL_A), rng.choice(FILL_B)) + ("" if len(seen) < 1200 else " %d" % len(out))
        if name in seen:
            name += " %d" % len(out)
        seen.add(name)
        got = rng.sample(ids, rng.randint(1, 6))
        vid = base64.b64encode(json.dumps({"name": name, "type": vtype}).encode()).decode()
        out.append({"id": vid, "name": name, "type": vtype, "rom_count": len(got), "rom_ids": got})
    return sorted(out, key=lambda c: c["name"])


# ---------------------------------------------------------------- music (RomM's jukebox)
# Soundtracks for a few invented games: short generated tones as .wav (nothing recorded, no
# real music), tagged the way RomM reads a file's tags, one track in a format EmulationStation
# can't play (.spc). The same endpoints and fields as RomM 5.4's /api/music.
MUSIC_COMPOSERS = ["Ada Quill", "Bram Oduya", "Chiyo Marlow", "Dov Castellan"]
MUSIC_GENRES = ["Chiptune", "Ambient", "Synthwave", "Orchestral"]
MUSIC_TITLES = ["Opening", "Title Screen", "Overworld", "Shop", "Cave", "Boss", "Victory", "Ending", "Credits"]
MUSIC_PLATFORMS = (1, 3, 4, 6, 8)           # two albums on each
MUSIC_FIRST_ID = 900001


def _tone(freq, ms=200, rate=8000):
    """A WAV file holding a square-ish tone: enough to be a real audio file."""
    n = rate * ms // 1000
    half = max(1, rate // (2 * freq))
    pcm = b"".join(struct.pack("<h", 9000 if (i // half) % 2 else -9000) for i in range(n))
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(pcm)) + pcm)


def build_music(roms, seed=23):
    """(tracks, favourite track ids, playlists). A track is RomM's MusicTrackSchema plus
    `_data` (the file) and `_playlists`; the games get has_soundtrack."""
    rng = random.Random(seed)
    plat = {p[0]: p for p in PLATFORMS}
    tracks, fid = [], MUSIC_FIRST_ID
    for pid in MUSIC_PLATFORMS:
        games = [r for r in roms if r["platform_id"] == pid and not is_real(r) and r["fs_name"].endswith(".zip")][:2]
        for r in games:
            r["has_soundtrack"] = True
            composer, genre = rng.choice(MUSIC_COMPOSERS), rng.choice(MUSIC_GENRES)
            year = time.gmtime(r["metadatum"]["first_release_date"] / 1000).tm_year
            titles = MUSIC_TITLES[:rng.randint(4, len(MUSIC_TITLES))]
            for n, title in enumerate(titles, 1):
                odd = n == len(titles) and r is games[0] and pid == MUSIC_PLATFORMS[0]      # one unplayable file
                name = "%02d - %s%s" % (n, title, ".spc" if odd else ".wav")
                data = b"SNES-SPC700 Sound File Data (mock)" if odd else _tone(220 + 40 * n + 7 * (fid % 9))
                tracks.append({
                    "rom_file_id": fid, "rom_id": r["id"], "file_name": name,
                    "title": None if odd else title, "artist": None if odd else composer,
                    "album": None if odd else r["name"], "genre": None if odd else genre, "year": None if odd else year,
                    "track": None if odd else n, "disc": None if odd else 1,
                    "duration_seconds": None if odd else float(rng.randint(45, 330)),
                    "has_embedded_cover": not odd, "is_favorite": False, "game_name": r["name"],
                    "game_genres": list(r["metadatum"]["genres"]), "added_at": "2026-11-%02dT10:00:00Z" % (1 + fid % 12),
                    "platform_id": pid, "platform_slug": plat[pid][1], "platform_name": plat[pid][2],
                    "stream_url": "/api/roms/%d/files/content/%s" % (fid, urllib.parse.quote(name)),
                    "cover_url": r["path_cover_large"], "game_cover_url": r["path_cover_large"], "_data": data})
                fid += 1
    playable = [t for t in tracks if t["title"]]
    favourites = {t["rom_file_id"] for t in playable[::5]}
    for t in tracks:
        t["is_favorite"] = t["rom_file_id"] in favourites
    longest = sorted(playable, key=lambda t: -t["duration_seconds"])[:12]
    first = [t for t in playable if t["track"] == 1]
    playlists = [
        {"id": 1, "name": "Late night", "description": "Longer tracks for the menus", "is_public": True, "user_id": 2,
         "owner_username": "sam", "_tracks": [t["rom_file_id"] for t in longest]},
        {"id": 2, "name": "First tracks", "description": None, "is_public": False, "user_id": USER_ID,
         "owner_username": "demo", "_tracks": [t["rom_file_id"] for t in first]},
    ]
    for pl in playlists:
        pl.update(track_count=len(pl["_tracks"]), created_at="2026-11-01T10:00:00Z", updated_at="2026-11-02T10:00:00Z")
    return tracks, favourites, playlists


def music_filter(tracks, q):
    """RomM's MusicTrackFilters: exact artist, album, genre, game_genre; platform_ids; year and
    year range; duration range; a substring search; one rom."""
    def one(k):
        return q[k][0] if q.get(k) else None
    out = tracks
    for k in ("artist", "album", "genre"):
        if one(k) is not None:
            out = [t for t in out if t[k] == one(k)]
    if one("game_genre") is not None:
        out = [t for t in out if one("game_genre") in t["game_genres"]]
    if q.get("platform_ids"):
        pids = {int(x) for x in q["platform_ids"]}
        out = [t for t in out if t["platform_id"] in pids]
    if one("rom_id") is not None:
        out = [t for t in out if t["rom_id"] == int(one("rom_id"))]
    for k, test in (("year", lambda t, v: t["year"] == v), ("min_year", lambda t, v: t["year"] is not None and t["year"] >= v),
                    ("max_year", lambda t, v: t["year"] is not None and t["year"] <= v),
                    ("min_duration", lambda t, v: t["duration_seconds"] is not None and t["duration_seconds"] >= v),
                    ("max_duration", lambda t, v: t["duration_seconds"] is not None and t["duration_seconds"] <= v)):
        if one(k) is not None:
            v = float(one(k))
            out = [t for t in out if test(t, v)]
    if one("search"):
        s = one("search").lower()
        out = [t for t in out if any(s in (t[k] or "").lower() for k in ("title", "artist", "album"))]
    key = {"title": "title", "artist": "artist", "album": "album", "duration": "duration_seconds", "year": "year",
           "platform": "platform_name", "added": "added_at"}.get(one("order_by") or "title", "title")
    out = sorted(out, key=lambda t: (t[key] is None, t[key] if t[key] is not None else 0, t["rom_file_id"]),
                 reverse=(one("order_dir") or "asc") == "desc")
    return out


def music_page(items, q, public=lambda x: x):
    limit = max(1, min(1000, int(q.get("limit", ["50"])[0])))
    offset = max(0, int(q.get("offset", ["0"])[0]))
    return {"items": [public(x) for x in items[offset:offset + limit]], "total": len(items), "limit": limit, "offset": offset}


def music_track(t):
    return {k: v for k, v in t.items() if not k.startswith("_")}


def music_facet(tracks, key):
    """[{value, count}] of a track field (a list field counts each of its values)."""
    counts = {}
    for t in tracks:
        for v in (t[key] if isinstance(t[key], list) else [t[key]]):
            if v is not None:
                counts[v] = counts.get(v, 0) + 1
    return [{"value": v, "count": n} for v, n in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))]


_FONT = None


def _font(size):
    global _FONT
    from PIL import ImageFont
    if _FONT is None:
        for p in ("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
                  "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
            if os.path.exists(p):
                _FONT = p
                break
    return ImageFont.truetype(_FONT, size) if _FONT else ImageFont.load_default()


_REAL = {}


def asset(rom, shot=None):
    """A homebrew game's cover (or its shot-th screenshot) from tools/mock_assets, as bytes."""
    if not is_real(rom):
        return None
    if not _REAL:                         # built whole, then shared (threads serve covers)
        _REAL.update({g["slug"]: g for g in load_real()})
    g = _REAL[rom["_slug"]]
    rel = g["cover"] if shot is None else g["shots"][shot]
    with open(os.path.join(ASSETS, rel), "rb") as f:
        return f.read()


def image_type(data):
    return "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"


def make_cover(rom, scale):
    """Generated box art: gradient, shapes, title. PNG bytes."""
    from PIL import Image, ImageDraw
    w, h = 300 * scale, 420 * scale
    seed = int(hashlib.md5(rom["name"].encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    hue = [rng.randint(40, 230) for _ in range(3)]
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(c * (1 - t) + c * 0.25 * t) for c in hue))
    for _ in range(7):
        x, y, rr = rng.randint(0, w), rng.randint(0, h), rng.randint(20, 140) * scale // 2
        col = tuple(min(255, c + rng.randint(30, 90)) for c in hue)
        if rng.random() < 0.5:
            d.ellipse([x - rr, y - rr, x + rr, y + rr], outline=col, width=4 * scale)
        else:
            d.rectangle([x - rr, y - rr // 2, x + rr, y + rr // 2], outline=col, width=4 * scale)
    d.rectangle([0, h - 46 * scale, w, h], fill=(14, 13, 22))
    d.text((14 * scale, h - 38 * scale), rom["platform_slug"].upper(), fill=(220, 220, 230),
           font=_font(20 * scale))
    words, lines, cur = rom["name"].split(), [], ""
    f = _font(34 * scale)
    for wd in words:
        t = (cur + " " + wd).strip()
        if d.textlength(t, font=f) <= w - 36 * scale:
            cur = t
        else:
            lines.append(cur)
            cur = wd
    lines.append(cur)
    y = 40 * scale
    for ln in lines[:4]:
        d.text((18 * scale + 3, y + 3), ln, fill=(0, 0, 0), font=f)
        d.text((18 * scale, y), ln, fill=(250, 248, 255), font=f)
        y += 42 * scale
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def make_shot(rom, n):
    """A generated 16:9 "screenshot": stripes, blocks and the game's name. PNG bytes."""
    from PIL import Image, ImageDraw
    w, h = 640, 360
    rng = random.Random("%s#%d" % (rom["name"], n))
    base = [rng.randint(30, 200) for _ in range(3)]
    img = Image.new("RGB", (w, h), tuple(base))
    d = ImageDraw.Draw(img)
    for y in range(0, h, 24):
        d.rectangle([0, y, w, y + 11], fill=tuple(min(255, c + 25) for c in base))
    for _ in range(12):
        x, y = rng.randint(0, w - 40), rng.randint(0, h - 40)
        d.rectangle([x, y, x + rng.randint(16, 80), y + rng.randint(16, 60)],
                    fill=tuple(rng.randint(0, 255) for _ in range(3)))
    d.rectangle([0, h - 40, w, h], fill=(10, 10, 16))
    d.text((12, h - 32), "%s  %d" % (rom["name"], n + 1), fill=(240, 240, 250), font=_font(20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# Stand-in BIOS files (not real firmware): PlayStation gets one, matched by MD5.
FIRMWARE = []
for _i, (_pid, _name) in enumerate([(6, "scph5501.bin"), (6, "scph1001.bin")]):
    _data = ("MOCK-BIOS-%s" % _name).encode() * 64
    FIRMWARE.append({"id": _i + 1, "platform_id": _pid, "file_name": _name,
                     "file_size_bytes": len(_data), "md5_hash": hashlib.md5(_data).hexdigest(),
                     "data": _data})


HIDDEN = ("files", "_data", "_notes", "_slug", "ss_metadata")   # never in list records (sibling_roms is: RomM 5.5)


def fatten(roms, seed=29):
    """--fat: records as big as a real RomM's (a listed game ~5.5 KB of JSON, its detail ~9 KB:
    a scraped library's metadata), so memory measured against the mock means something."""
    rng = random.Random(seed)
    words = "lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor".split()
    def text(n):
        return " ".join(rng.choice(words) for _ in range(n // 6))
    for r in roms:
        r["igdb_metadata"] = {"total_rating": "%.1f" % rng.uniform(50, 95), "aggregated_rating": None,
                              "first_release_date": r["metadatum"]["first_release_date"],
                              "youtube_video_id": text(12), "genres": r["metadatum"]["genres"],
                              "franchises": [text(14)], "alternative_names": [text(30) for _ in range(4)],
                              "collections": [text(18)], "companies": [text(20) for _ in range(3)],
                              "game_modes": ["Single player"], "age_ratings": [{"rating": "E", "category": "ESRB"}],
                              "platforms": [{"igdb_id": rng.randint(1, 500), "name": text(24)}],
                              "expansions": [], "dlcs": [], "remasters": [], "remakes": [],
                              "similar_games": [{"id": rng.randint(1, 99999), "name": text(24),
                                                 "slug": text(18), "type": "game", "cover_url": text(60)}
                                                for _ in range(10)]}
        r["merged_screenshots"] = ["/assets/romm/resources/roms/%d/%d/screenshots/%d.jpg"
                                   % (r["platform_id"], r["id"], i) for i in range(4)]
        r["summary"] = (r.get("summary") or "") + " " + text(700)
        r["ss_metadata"] = {"bezel_path": text(60), "box3d_path": text(60), "manual_path": text(60),
                            "synopsis": text(2400), "genres": r["metadatum"]["genres"],
                            "franchises": [text(14)], "game_modes": ["Single player"]}


class Handler(BaseHTTPRequestHandler):
    roms, by_id, files, collections, smart, rate = [], {}, {}, [], [], 12 * 1024 * 1024
    covers = {}
    deleted = []                   # collections /mock/collection took away, for its "restore"
    changed = {}                   # (smart, id) -> (collection, its game ids before /mock/collection changed them)
    music, music_favourites, music_playlists = [], set(), []
    rom_ids = True                 # /api/roms takes rom_ids as RomM 5.5 does (POST /mock/rom-ids: switch it)
    ra = True                      # a RetroAchievements account linked (--no-ra, POST /mock/ra: switch it)
    metadata_priority = ("igdb", "moby", "ss", "ra", "launchbox", "gamelist")    # RomM's scan.priority.metadata
    series = False                 # --series-library: the collections and virtual ones of a curated real server
    _many = {}

    @classmethod
    def many_virtual(cls, vt):
        if vt not in cls._many:
            cls._many[vt] = build_many_virtual(cls.roms, vt, SERIES_VIRTUAL[vt])
        return cls._many[vt]

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # pairing: like RomM 5.x, a code works once (then 404). ABCD2345 is
    # there from the start; POST /mock/pair-code mints more (tests).
    saves, saves_mode, saves_asked, saves_sent = [], "ok", 0, 0      # the user's saves (POST /mock/saves), how the routes answer, calls made
    shots, shots_mode = [], "ok"   # the user's screenshots (POST /api/screenshots), how the route answers (POST /mock/shots)
    pair_codes = {"ABCD2345"}
    pair_seen = []                 # Authorization header (or None) per exchange call

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if path == "/mock/shots":                # tests: {"reset"}, {"mode": "ok" | an HTTP status}; what was sent
            b = json.loads(raw or b"{}")
            if b.get("reset"):
                del Handler.shots[:]
                Handler.shots_mode = "ok"
            Handler.shots_mode = b.get("mode", Handler.shots_mode)
            return self._json(Handler.shots)
        if path == "/api/screenshots":           # a screenshot from the box: one per game and name
            if Handler.shots_mode != "ok":
                return self._json({"detail": "no"}, Handler.shots_mode)
            rid = int(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)["rom_id"][0])
            part = re.match(rb'--[^\r]+\r\n.*?name="screenshotFile"; filename="([^"]*)".*?\r\n\r\n(.*)\r\n--[^\r]+--\r\n$', raw, re.S)
            shot = {"id": len(Handler.shots) + 1, "rom_id": rid, "file_name": part.group(1).decode("utf-8"),
                    "file_size_bytes": len(part.group(2)), "is_gallery": True, "is_public": False}
            if not any((s["rom_id"], s["file_name"]) == (rid, shot["file_name"]) for s in Handler.shots):
                Handler.shots.append(shot)
            return self._json(shot)
        if path == "/api/saves":                 # a save made on the box (RomM 5.1+: a version in a slot)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            Handler.saves_sent += 1
            if Handler.saves_mode in ("down", "noscope"):
                return self._json({"detail": "no"}, 503 if Handler.saves_mode == "down" else 403)
            part = re.match(rb'--[^\r]+\r\n.*?filename="([^"]*)".*?\r\n\r\n(.*)\r\n--[^\r]+--\r\n$', raw, re.S)
            name, data = part.group(1).decode("utf-8"), part.group(2)
            md5 = hashlib.md5(data).hexdigest()
            sid = max([x["id"] for x in Handler.saves] + [0]) + 1
            stem, ext = os.path.splitext(name)
            save = next((x for x in Handler.saves if (str(x["rom_id"]), x["slot"], x["content_hash"]) == (q["rom_id"], q.get("slot"), md5)), None)
            if save is None:
                save = {"id": sid, "rom_id": int(q["rom_id"]), "user_id": 1, "file_name": "%s [%d]%s" % (stem, sid, ext),
                        "file_extension": ext[1:], "file_size_bytes": len(data), "content_hash": md5,
                        "emulator": q.get("emulator"), "core": q.get("core"), "slot": q.get("slot"), "missing_from_fs": False,
                        "download_path": "/api/saves/%d/content" % sid, "data": data}
                Handler.saves.append(save)
            save["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
            return self._json({k: v for k, v in save.items() if k != "data"})
        if path == PUSH_PATH:
            return self.push_call("POST", urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query), raw)
        if path == "/mock/collection":            # tests: what RomM's web page does to a collection
            b = json.loads(raw or b"{}")           # {"id", "smart", "add": [game ids], "remove": [...], "delete", "restore"}
            cols = Handler.smart if b.get("smart") else Handler.collections
            if b.get("restore"):                   # everything /mock/collection did, undone
                for was_smart, c in Handler.deleted:
                    (Handler.smart if was_smart else Handler.collections).append(c)
                del Handler.deleted[:]
                for c, ids in Handler.changed.values():
                    c["rom_ids"], c["rom_count"] = list(ids), len(ids)
                Handler.changed.clear()
                return self._json({"restored": True})
            c = next((c for c in cols if c["id"] == b.get("id")), None)
            if c is None:
                return self._json({"detail": "Collection not found"}, 404)
            if b.get("delete"):
                cols.remove(c)
                Handler.deleted.append((bool(b.get("smart")), c))
                return self._json({"deleted": True})
            Handler.changed.setdefault((bool(b.get("smart")), c["id"]), (c, list(c["rom_ids"])))
            c["rom_ids"] = [i for i in c["rom_ids"] if i not in (b.get("remove") or [])] + \
                [i for i in b.get("add") or [] if i not in c["rom_ids"]]
            c["rom_count"] = len(c["rom_ids"])
            return self._json(c)
        if path == "/mock/saves":                  # tests: the user's saves, as RomM 5.5 lists them
            b = json.loads(raw or b"{}")           # {"reset"}, {"mode": "ok" | "down" | "noscope"}, {"add": {rom_id, emulator, file_name, hex, ...}}
            if b.get("reset"):
                del Handler.saves[:]
                Handler.saves_mode, Handler.saves_asked, Handler.saves_sent = "ok", 0, 0
            if b.get("mode"):
                Handler.saves_mode = b["mode"]
            if b.get("add"):
                a = dict(b["add"])
                data = bytes.fromhex(a.pop("hex", ""))
                sid = max([x["id"] for x in Handler.saves] + [0]) + 1
                name = a.get("file_name") or "save.srm"
                save = {"id": sid, "rom_id": a["rom_id"], "user_id": 1, "file_name": name,
                        "file_extension": name.rpartition(".")[2], "file_size_bytes": len(data),
                        "content_hash": hashlib.md5(data).hexdigest(), "emulator": a.get("emulator"),
                        "slot": a.get("slot"), "missing_from_fs": False,
                        "updated_at": a.get("updated_at") or "2026-01-01T00:00:%02d+00:00" % (sid % 60),
                        "download_path": "/api/saves/%d/content" % sid, "data": data}
                save.update({k: v for k, v in a.items() if k in ("content_hash", "file_size_bytes", "missing_from_fs")})
                Handler.saves.append(save)
                return self._json({k: v for k, v in save.items() if k != "data"})
            return self._json({"saves": len(Handler.saves), "mode": Handler.saves_mode, "asked": Handler.saves_asked, "sent": Handler.saves_sent})
        if path == "/mock/rom-ids":                # tests: {"on": false} is a RomM older than 5.5, which ignores rom_ids
            Handler.rom_ids = bool(json.loads(raw or b"{}").get("on", True))
            return self._json({"on": Handler.rom_ids})
        if path == "/mock/ra":                     # tests: {"linked": false} unlinks RetroAchievements
            Handler.ra = bool(json.loads(raw or b"{}").get("linked", True))
            return self._json({"linked": Handler.ra})
        if path == "/mock/pair-code":
            code = "".join(random.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
            Handler.pair_codes.add(code)
            return self._json({"code": code, "expires_in": 60})
        if path == "/mock/recs":                  # tests: {"mode": "ok" | "cold" | "empty" | "404"}
            Handler.recs_mode = json.loads(raw or b"{}").get("mode", "ok")
            return self._json({"mode": Handler.recs_mode})
        if path == "/mock/pair-seen":
            return self._json(Handler.pair_seen)
        if path in ("/api/play-sessions", "/mock/plays"):
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = None
            return self._json(*self.plays_call("POST", path, body if isinstance(body, dict) else {}))
        if path.startswith(("/api/auth/device/", "/api/devices/", "/mock/device/")):
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = None
            return self._json(*self.device_call("POST", path, body if isinstance(body, dict) else {}))
        if path == "/api/client-tokens/exchange":
            Handler.pair_seen.append(self.headers.get("Authorization"))
            try:
                code = str(json.loads(raw or b"{}")["code"])
            except (ValueError, KeyError, TypeError):
                return self._json({"detail": [{"msg": "Field required"}]}, 422)
            code = code.replace("-", "").upper()
            if code not in Handler.pair_codes:
                return self._json({"detail": "Invalid or expired pairing code"}, 404)
            Handler.pair_codes.discard(code)
            return self._json({"id": 1, "name": "batocera", "scopes": ["roms.read", "platforms.read"],
                               "expires_at": None, "last_used_at": None,
                               "created_at": "2026-01-01T00:00:00Z", "user_id": 1, "device_id": None,
                               "raw_token": "rmm_" + hashlib.sha256(code.encode()).hexdigest()})
        return self._json({"detail": "Not Found"}, 404)

    def do_PUT(self):
        path = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) if n else b"{}")
        except ValueError:
            body = {}
        if path.startswith("/api/roms/") and path.endswith("/props"):
            return self._json(*self.plays_call("PUT", path, body if isinstance(body, dict) else {}))
        return self._json(*self.device_call("PUT", path, body if isinstance(body, dict) else {}))

    # RomM 5.5's play sessions (POST/GET /api/play-sessions; a session sets its game's last
    # played to its end), needing roms.user.write: a device's
    # token has it only when its pairing asked for it. POST /mock/plays {"mode": "ok" | "down"
    # (503) | "old" (404, a RomM before 5.5) | "noscope" (403 for every token), "reset": true}
    # sets how it answers; GET /mock/plays gives {"sessions", "played": [{rom_id, at}], "mode"}.
    plays = {"sessions": [], "played": [], "mode": "ok"}

    def plays_call(self, method, path, body):
        p = Handler.plays
        if path == "/mock/plays":
            if body.get("reset"):
                p.update(sessions=[], played=[], mode="ok")
            if body.get("mode"):
                p["mode"] = body["mode"]
            return (p,)
        auth = (self.headers.get("Authorization") or "").partition(" ")[2]
        dv = next((v for v in Handler.dev["devices"].values() if v["token"] == auth), None)
        if p["mode"] == "down":
            return {"detail": "Service Unavailable"}, 503
        if p["mode"] == "old" and path == "/api/play-sessions":
            return {"detail": "Not Found"}, 404
        if p["mode"] == "noscope" or (dv is not None and "roms.user.write" not in dv["scopes"]):
            return {"detail": "Forbidden"}, 403
        items = body.get("sessions")
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            return {"detail": "1 to 100 sessions"}, 400
        did = body.get("device_id") or (dv["id"] if dv else None)
        if dv is not None and body.get("device_id") not in (None, dv["id"]):
            return {"detail": "Device not found"}, 404
        results = []
        for i, it in enumerate(items):
            if not isinstance(it, dict) or it.get("rom_id") not in Handler.by_id \
                    or not all(isinstance(it.get(k), str) for k in ("start_time", "end_time")) \
                    or not isinstance(it.get("duration_ms"), int):
                results.append({"index": i, "status": "error", "id": None, "detail": "Invalid session"})
                continue
            dup = next((x for x in p["sessions"] if (x["device_id"], x["rom_id"], x["start_time"])
                        == (did, it["rom_id"], it["start_time"])), None)
            if dup is not None:
                results.append({"index": i, "status": "duplicate", "id": dup["id"], "detail": None})
                continue
            rec = {"id": len(p["sessions"]) + 1, "user_id": 1, "device_id": did, "rom_id": it["rom_id"],
                   "save_slot": it.get("save_slot"), "start_time": it["start_time"], "end_time": it["end_time"],
                   "duration_ms": it["duration_ms"]}
            p["sessions"].append(rec)
            p["played"].append({"rom_id": it["rom_id"], "at": it["end_time"]})   # RomM: last played = its end
            results.append({"index": i, "status": "created", "id": rec["id"], "detail": None})
        made = sum(r["status"] == "created" for r in results)
        return {"results": results, "created_count": made, "skipped_count": len(results) - made}, 201

    # RomM's Socket.IO for devices (/devices at /ws/socket.io), over Engine.IO 4's polling alone: a
    # device's own token is let in and hears "install:queued" and "install:cancelled".
    # POST /mock/device/push {"ping_ms": n, "drop": true} sets how often a waiting request is
    # answered with a ping, and drops every connection (as a RomM restart does).
    push = {"sids": {}, "n": 0, "ping_ms": 25000, "seen": []}

    def _text(self, text, code=200):
        data = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=UTF-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def push_call(self, method, q, raw):
        p = Handler.push
        if q.get("EIO") != ["4"] or q.get("transport") != ["polling"]:
            return self._json({"code": 0, "message": "Transport unknown"}, 400)
        sid = (q.get("sid") or [None])[0]
        if sid is None and method == "GET":
            p["n"] += 1
            sid = "sid-%d" % p["n"]
            p["sids"][sid] = {"q": queue.Queue(), "device": None}
            return self._text("0" + json.dumps({"sid": sid, "upgrades": ["websocket"], "pingInterval": p["ping_ms"],
                                                "pingTimeout": 20000, "maxPayload": 1000000}))
        conn = p["sids"].get(sid)
        if conn is None:
            return self._json({"code": 1, "message": "Session ID unknown"}, 400)
        if method == "GET":
            try:
                out = [conn["q"].get(timeout=p["ping_ms"] / 1000.0)]
            except queue.Empty:
                out = ["2"]
            while not conn["q"].empty():
                out.append(conn["q"].get())
            if "1" in out:
                p["sids"].pop(sid, None)
            return self._text("\x1e".join(out))
        for packet in raw.decode().split("\x1e"):
            if packet.startswith("40/devices,"):
                try:
                    token = json.loads(packet[11:]).get("token")
                except (ValueError, AttributeError):
                    token = None
                p["seen"].append(token)
                dv = next((v for v in Handler.dev["devices"].values() if v["token"] == token), None)
                if dv is None or Handler.dev.get("installs_off"):
                    why = "disabled" if Handler.dev.get("installs_off") else "unauthorized"
                    conn["q"].put('44/devices,{"message":"%s"}' % why)
                else:
                    conn["device"] = dv["id"]
                    conn["q"].put('40/devices,{"sid":"%s-d"}' % sid)
        return self._text("ok")

    @staticmethod
    def push_emit(device_id, event, req):
        for conn in list(Handler.push["sids"].values()):
            if conn["device"] == device_id:
                conn["q"].put("42/devices," + json.dumps([event, {"id": req["id"], "rom_id": req["rom_id"]}]))

    # RomM 5.4+'s devices: pairing with a code to scan (/api/auth/device), and the installs its web
    # page sends to a device (/api/devices/{id}/installs). /mock/device/* stands in for the web
    # page: approve | deny a pairing, install | cancel a game, state.
    dev = {"flows": {}, "devices": {}, "installs": {}, "ended": [], "n": 0}

    def device_call(self, method, path, body):
        d, parts = Handler.dev, path.strip("/").split("/")
        auth = (self.headers.get("Authorization") or "").partition(" ")[2]
        now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())

        def bound(device_id):               # the device, for its own token alone
            dv = d["devices"].get(device_id)
            return dv if dv and dv["token"] == auth else None
        if path == "/mock/device/state":
            return ({"devices": d["devices"], "installs": d["installs"], "ended": d["ended"],
                     "flows": [{"user_code": f["user_code"], "status": f["status"]} for f in d["flows"].values()]},)
        if path == "/mock/device/push":
            p = Handler.push
            if "ping_ms" in body:
                p["ping_ms"] = body["ping_ms"]
            if body.get("drop"):
                for conn in list(p["sids"].values()):
                    conn["q"].put("1")
            return ({"sockets": sorted(c["device"] for c in p["sids"].values() if c["device"]), "seen": p["seen"]},)
        if path == "/mock/device/off":             # RomM's DEVICE_INSTALL_ENABLED=false
            d["installs_off"] = True
            return ({},)
        if path == "/mock/device/reset":
            d.update(flows={}, devices={}, installs={}, ended=[], installs_off=bool(body.get("installs_off")))
            for conn in list(Handler.push["sids"].values()):
                conn["q"].put("1")
            Handler.push.update(sids={}, ping_ms=25000, seen=[])
            return ({},)
        if path == "/api/auth/device/init":
            if not (body.get("client_device_identifier") and body.get("name") and body.get("requested_scopes")):
                return {"detail": [{"msg": "Field required"}]}, 422
            d["n"] += 1
            code = hashlib.sha256(b"flow%d" % d["n"]).hexdigest()
            user = "".join(random.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
            d["flows"][code] = dict(body, user_code=user, status="pending")
            return {"device_code": code, "user_code": user, "verification_path": "/pair/device",
                    "verification_path_complete": "/pair/device?user_code=" + user,
                    "expires_in": int(body.get("_expires_in") or 600), "interval": int(body.get("_interval") or 5)}, 201
        if path in ("/mock/device/approve", "/mock/device/deny"):
            f = next((f for f in d["flows"].values() if f["user_code"] == body.get("user_code")
                      or (not body.get("user_code") and f["status"] == "pending")), None)
            if f is None:
                return {"detail": "Unknown or expired code"}, 404
            if path.endswith("deny"):
                f["status"] = "denied"
                return ({},)
            did = next((k for k, v in d["devices"].items()
                        if v["client_device_identifier"] == f["client_device_identifier"]), None) \
                or "dev-%d" % (len(d["devices"]) + 1)
            scopes = sorted(set(f["requested_scopes"]) - set(body.get("without") or []))
            d["n"] += 1
            d["devices"][did] = {"id": did, "name": f["name"], "client": f.get("client"), "platform": f.get("platform"),
                                 "client_version": f.get("client_version"), "capabilities": None,
                                 "client_device_identifier": f["client_device_identifier"],
                                 "token": "rmm_" + hashlib.sha256(b"device%d" % d["n"]).hexdigest(), "scopes": scopes}
            f.update(status="approved", device_id=did)
            return ({"device_id": did, "device_name": f["name"]},)
        if path == "/api/auth/device/token":
            f = d["flows"].get(body.get("device_code"))
            if f is None or f["status"] == "used":
                return {"detail": "expired_token"}, 400
            if f["status"] == "pending":
                return {"detail": "authorization_pending"}, 400
            if f["status"] == "denied":
                return {"detail": "access_denied"}, 400
            f["status"] = "used"
            dv = d["devices"][f["device_id"]]
            return ({"id": 7, "access_token": dv["token"], "device_id": dv["id"], "scopes": dv["scopes"], "expires_at": None},)
        if path == "/mock/device/install":
            dv = d["devices"].get(body.get("device_id")) or next(iter(d["devices"].values()), None)
            if dv is None:
                return {"detail": "Device not found"}, 404
            if (dv["capabilities"] or {}).get("remote_install") is not True:
                return {"detail": "Device %s does not accept remote installs" % dv["id"]}, 400
            rom = next((r for r in self.roms if r["id"] == body.get("rom_id")), None)
            if rom is None:
                return {"detail": "Rom not found"}, 404
            d["n"] += 1
            rid = "req-%d" % d["n"]
            d["installs"][rid] = {"id": rid, "user_id": 1, "device_id": dv["id"], "rom_id": body.get("as_rom_id") or rom["id"],
                                  "file_ids": body.get("file_ids") or [rom["id"]], "status": "pending", "reason": None,
                                  "created_at": now, "updated_at": now}
            self.push_emit(dv["id"], "install:queued", d["installs"][rid])
            return d["installs"][rid], 201
        if path == "/mock/device/cancel":
            req = d["installs"].pop(body.get("id"), None)
            if req is None:
                return {"detail": "Install request not found"}, 404
            d["ended"].append(dict(req, status="cancelled"))
            self.push_emit(req["device_id"], "install:cancelled", req)
            return (d["ended"][-1],)
        if parts[:2] == ["api", "devices"] and len(parts) >= 3:
            if Handler.dev.get("installs_off"):
                return {"detail": "Installing on a device is disabled on this server"}, 404
            dv = d["devices"].get(parts[2])
            if dv is None:
                return {"detail": "Device with ID %s not found" % parts[2]}, 404
            if len(parts) == 3 and method == "PUT":
                if bound(parts[2]) is None:
                    return {"detail": "Device with ID %s not found" % parts[2]}, 404
                dv.update({k: v for k, v in body.items() if k in ("capabilities", "client_version", "hostname", "name")})
                return ({k: v for k, v in dv.items() if k != "token"},)
            if parts[3:] == ["installs", "claim"] and method == "POST":
                if bound(parts[2]) is None:
                    return {"detail": "Only the device itself can do this"}, 403
                mine = [r for r in d["installs"].values() if r["device_id"] == dv["id"]]
                for r in mine:
                    r["status"] = "taken"
                return (mine,)
            if len(parts) == 5 and parts[3] == "installs" and method == "PUT":
                if bound(parts[2]) is None:
                    return {"detail": "Only the device itself can do this"}, 403
                req = d["installs"].get(parts[4])
                if req is None:
                    return {"detail": "Install request %s not found" % parts[4]}, 404
                if req["status"] != "taken" or body.get("status") not in ("done", "already_installed", "failed"):
                    return {"detail": "Cannot move a %s request to %s" % (req["status"], body.get("status"))}, 409
                del d["installs"][parts[4]]
                d["ended"].append(dict(req, status=body["status"], reason=body.get("reason")))
                return (d["ended"][-1],)
        return {"detail": "Not Found"}, 404

    @classmethod
    def filter_values(cls):
        """Like RomM's RomFiltersDict: sorted distinct values (player counts are strings)."""
        md = [r["metadatum"] for r in cls.roms]
        return {"genres": sorted({g for m in md for g in m["genres"]}), "franchises": [], "collections": [],
                "companies": sorted({d for m in md for d in m["developers"]}), "publishers": [],
                "developers": sorted({d for m in md for d in m["developers"]}), "game_modes": [],
                "age_ratings": [], "player_counts": sorted({m["player_count"] for m in md if m["player_count"]}),
                "regions": sorted({x for r in cls.roms for x in r["regions"]}),
                "languages": [], "tags": sorted({t for r in cls.roms for t in r["tags"]} | {"Homebrew"}),
                "platforms": sorted({r["platform_id"] for r in cls.roms})}

    @classmethod
    def recommendations(cls, cold=False):
        """Like RomM 5.4's feed: SimpleRomSchema roms with a score and why. Seeded
        by games "played" (two of the homebrew ones); cold: its best-rated games."""
        rng = random.Random(23)
        pool = [r for r in cls.roms if is_real(r) and r["name"] not in SEEDS]
        out = []
        for k, r in enumerate(rng.sample(pool, 18)):
            md = r["metadatum"]
            if cold:
                why, seed = [{"facet": "top_rated", "value": ""}], None
            else:
                seed = (SEEDS + (None,))[k % 3]
                year = time.gmtime(md["first_release_date"] / 1000).tm_year // 10 * 10
                why = [{"facet": "genre", "value": md["genres"][0]}, {"facet": "decade", "value": str(year)}]
                if seed is None:
                    why = [{"facet": "igdb", "value": ""}] + why[:1]
                elif k % 4 == 1:
                    why.insert(0, {"facet": "franchise", "value": md["developers"][0]})
            rom = {x: v for x, v in r.items() if x not in HIDDEN}
            out.append({"rom": rom, "score": round(0.95 - k * 0.03, 3), "reasons": why,
                        "seed_rom_id": None if seed is None else next(
                            x["id"] for x in cls.roms if x["name"] == seed), "seed_rom_name": seed})
        return out

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        if path == PUSH_PATH:
            return self.push_call("GET", q, b"")
        if path == "/mock/plays":
            return self._json(*self.plays_call("GET", path, {}))
        if path == "/api/play-sessions":
            p = Handler.plays
            if p["mode"] == "down":
                return self._json({"detail": "Service Unavailable"}, 503)
            rid = q.get("rom_id")
            return self._json([x for x in p["sessions"] if not rid or str(x["rom_id"]) == rid[0]])
        if path == "/api/heartbeat":                  # RomM's public status: its version
            return self._json({"SYSTEM": {"VERSION": "5.4.0", "SHOW_SETUP_WIZARD": False}})
        if path == "/api/config":                     # RomM's settings: the order of its metadata sources
            return self._json({"SCAN_METADATA_PRIORITY": list(self.metadata_priority)})
        if path == "/api/platforms":
            out = []
            for pid, slug, name in PLATFORMS:
                mine = [r for r in self.roms if r["platform_id"] == pid]
                out.append({"id": pid, "slug": slug, "fs_slug": slug, "name": name, "display_name": name,
                            "rom_count": len(mine), "fs_size_bytes": sum(r["fs_size_bytes"] for r in mine)})
            return self._json(out)
        if path == "/api/collections":
            return self._json([collection_record(c, self.by_id) for c in self.collections])
        if path == "/api/saves" or re.match(r"^/api/saves/\d+/content$", path):
            Handler.saves_asked += 1
            if Handler.saves_mode == "down":
                return self._json({"detail": "Service Unavailable"}, 503)
            if Handler.saves_mode == "noscope":
                return self._json({"detail": "Forbidden"}, 403)
            if path == "/api/saves":
                rid = q.get("rom_id")
                return self._json([{k: v for k, v in x.items() if k != "data"} for x in Handler.saves
                                   if not rid or str(x["rom_id"]) == rid[0]])
            f = next((x for x in Handler.saves if x["id"] == int(path.split("/")[3])), None)
            if f is None:
                return self._json({"detail": "Save not found"}, 404)
            return self._stream(len(f["data"]), f["data"])
        if path == "/api/firmware":
            pid = int((q.get("platform_id") or ["0"])[0])
            return self._json([{k: v for k, v in f.items() if k != "data"}
                               for f in FIRMWARE if f["platform_id"] == pid])
        m = re.match(r"^/api/firmware/(\d+)/content/", path)
        if m:
            f = next((f for f in FIRMWARE if f["id"] == int(m.group(1))), None)
            if f:
                return self._stream(len(f["data"]), f["data"])
        if path == "/api/collections/smart":
            return self._json([collection_record(c, self.by_id) for c in self.smart])
        if path == "/api/collections/virtual":
            vt = (q.get("type") or [""])[0]
            if Handler.series and vt in SERIES_VIRTUAL:
                return self._json([collection_record(c, self.by_id) for c in Handler.many_virtual(vt)])
            return self._json([collection_record(c, self.by_id) for c in build_virtual(self.roms, vt)])
        if path == "/api/users/me":
            return self._json(users_me(self.roms, ra=Handler.ra))
        m = re.match(r"^/repos/[^/]+/[^/]+/releases/(?:tags/([^/]+)|latest)$", path)
        if m:                                      # GitHub, for What's new (ROMM_BROWSER_GITHUB_API)
            tag = m.group(1) or "v0.9.0"
            return self._json({"tag_name": tag, "name": tag, "body": RELEASE_NOTES,
                               "html_url": "https://example.com/releases/" + tag, "assets": []})
        if path.startswith("/api/music/"):
            return self._music(path[len("/api/music/"):], q)
        if path == "/api/roms/filters":            # every filter's values across the library
            return self._json(self.filter_values())
        if path == "/api/recommendations":
            mode = getattr(Handler, "recs_mode", "ok")
            if mode == "404":                     # a RomM before 5.4
                return self._json({"detail": "Not Found"}, 404)
            lim = int((q.get("limit") or [20])[0])
            return self._json([] if mode == "empty" else self.recommendations(mode == "cold")[:lim])
        if path == "/api/roms/random":             # RomM 5.4: one game from the scope, or null
            items = self.roms
            if "platform_ids" in q:
                pids = {int(x) for x in q["platform_ids"]}
                items = [r for r in items if r["platform_id"] in pids]
            for key, cols in (("collection_id", self.collections), ("smart_collection_id", self.smart)):
                if q.get(key):
                    ids = set(next((c["rom_ids"] for c in cols if c["id"] == int(q[key][0])), []))
                    items = [r for r in items if r["id"] in ids]
            # the same picks in the same order every run (tests, screenshots); homebrew first
            Handler.random_n = getattr(Handler, "random_n", 0) + 1
            if not items:
                return self._json(None)
            items = [r for r in items if is_real(r)] or items
            r = random.Random("%s#%d" % (u.query, Handler.random_n)).choice(items)
            return self._json({k: v for k, v in r.items() if k not in HIDDEN})
        if path == "/api/roms" and "rom_ids" in q and Handler.rom_ids:
            # RomM 5.5: exactly these games, in this order, whatever else is asked (filters, limit, offset);
            # one it doesn't have is left out, one asked twice comes once; its files only with with_files
            if len(q["rom_ids"]) > 500 or not all(x.isdigit() for x in q["rom_ids"]):
                return self._json({"detail": [{"loc": ["query", "rom_ids"], "msg": "at most 500 integers"}]}, 422)
            ids = list(dict.fromkeys(int(x) for x in q["rom_ids"]))
            files = (q.get("with_files") or ["false"])[0] == "true"
            page = []
            for r in (self.by_id[i] for i in ids if i in self.by_id):
                out = dict({k: v for k, v in r.items() if k not in HIDDEN}, sibling_roms=r.get("sibling_roms", []))
                out["files"] = [{k: v for k, v in f.items() if k != "_data"} for f in r.get("files") or []] if files else []
                page.append(out)
            return self._json({"items": page, "total": None, "offset": 0, "limit": len(ids)})
        if path == "/api/roms":
            items = self.roms
            if q.get("smart_collection_id"):
                c = next(c for c in self.smart if c["id"] == int(q["smart_collection_id"][0]))
                ids = set(c["rom_ids"])
                items = [r for r in items if r["id"] in ids]
            if q.get("virtual_collection_id"):
                vid = q["virtual_collection_id"][0]
                vt = json.loads(__import__("base64").b64decode(vid))["type"]
                c = next(c for c in (Handler.many_virtual(vt) if Handler.series and vt in SERIES_VIRTUAL else
                                     build_virtual(self.roms, vt)) if c["id"] == vid)
                ids = set(c["rom_ids"])
                items = [r for r in items if r["id"] in ids]
            if "platform_ids" in q:
                pids = {int(x) for x in q["platform_ids"]}
                items = [r for r in items if r["platform_id"] in pids]
            if q.get("collection_id"):
                col = next(c for c in self.collections if c["id"] == int(q["collection_id"][0]))
                ids = set(col["rom_ids"])
                items = [r for r in items if r["id"] in ids]
            if q.get("regions"):
                want = set(q["regions"])
                items = [r for r in items if want & set(r["regions"])]
            if (q.get("verified") or [""])[0] == "true":
                items = [r for r in items if r["verified"]]
            if q.get("tags") and (q.get("tags_logic") or ["any"])[0] == "none":
                bad = set(q["tags"])
                items = [r for r in items if not bad & set(r["tags"])]
            if q.get("player_counts"):              # RomM: the rom's player count is one of these
                want = set(q["player_counts"])
                keep = (q.get("player_counts_logic") or ["any"])[0] != "none"
                items = [r for r in items if (r["metadatum"]["player_count"] in want) == keep]
            if q.get("statuses"):
                want = set(q["statuses"])
                keep = (q.get("statuses_logic") or ["any"])[0] != "none"
                items = [r for r in items if on_status(r, want) == keep]
            else:
                items = [r for r in items if not (r.get("rom_user") or BLANK_USER)["hidden"]]
            term = (q.get("search_term") or [""])[0].lower()
            if term:
                items = [r for r in items if all(t in r["name"].lower() for t in term.split())]
            if (q.get("group_by_meta_id") or ["false"])[0] == "true":      # after the filters, as RomM does
                items = one_per_game(items)
            order = (q.get("order_by") or ["name"])[0]
            rev = (q.get("order_dir") or ["asc"])[0] == "desc"
            if order in ("id", "created_at"):         # the homebrew first, then the filler
                items = sorted([r for r in items if is_real(r)], key=lambda r: r["id"], reverse=rev) + \
                    sorted([r for r in items if not is_real(r)], key=lambda r: r["id"], reverse=rev)
            elif order == "name":                      # one A to Z, as RomM sorts (the letter rail follows it)
                items = sorted(items, key=lambda r: (r["name"].lower(), r["id"]), reverse=rev)
            elif order == "average_rating":          # no rating last either way; ties by id, the same way
                score = {r["id"]: (r.get("metadatum") or {}).get("average_rating") for r in items}
                items = sorted([r for r in items if score[r["id"]] is not None],
                               key=lambda r: (score[r["id"]], r["id"]), reverse=rev) + \
                    sorted([r for r in items if score[r["id"]] is None], key=lambda r: r["id"], reverse=rev)
            elif order == "last_played":             # RomUser column: never played last either way
                items = sorted(items, key=lambda r: r["name"].lower())
                lp = {r["id"]: (r.get("rom_user") or BLANK_USER)["last_played"] for r in items}
                items = sorted([r for r in items if lp[r["id"]]], key=lambda r: lp[r["id"]], reverse=rev) + \
                    [r for r in items if not lp[r["id"]]]
            elif order in ORDERS:                    # no value last either way; ties by id, the same way
                val = {r["id"]: ORDERS[order](r) for r in items}
                items = sorted([r for r in items if val[r["id"]] is not None],
                               key=lambda r: (val[r["id"]], r["id"]), reverse=rev) + \
                    sorted([r for r in items if val[r["id"]] is None], key=lambda r: r["id"], reverse=rev)
            else:
                items = sorted(items, key=lambda r: r["name"].lower(), reverse=rev)
            off = int((q.get("offset") or [0])[0])
            lim = int((q.get("limit") or [50])[0])
            page = [{k: v for k, v in r.items() if k not in HIDDEN}
                    for r in items[off:off + lim]]
            out = {"items": page, "total": len(items), "offset": off, "limit": lim}
            if (q.get("with_filter_values") or ["false"])[0] == "true":
                out["filter_values"] = self.filter_values()   # RomM 5.4 and older; 5.5 dropped it from the listing
            if (q.get("with_char_index") or ["false"])[0] == "true" and order in ("name", "fs_name"):
                ci = {}
                for i, r in enumerate(items):          # like RomM: first char -> first offset
                    ci.setdefault(r[order][:1].lower(), i)
                out["char_index"] = ci
            return self._json(out)
        m = re.match(r"^/api/roms/(\d+)/similar$", path)
        if m and int(m.group(1)) in self.by_id:
            me = self.by_id[int(m.group(1))]
            same = [r for r in self.roms if r["platform_id"] == me["platform_id"] and r["id"] != me["id"]]
            n = min(int((q.get("limit") or [12])[0]), len(same), 12)
            hb = [r for r in same if is_real(r)]
            pick = random.Random(me["id"]).sample(hb, min(n, len(hb)))
            pick += random.Random(me["id"]).sample([r for r in same if not is_real(r)], n - len(pick))
            return self._json([{"rom": {k: v for k, v in r.items() if k not in HIDDEN},
                                "score": 0.9,
                                "reasons": ["genre"]} for r in pick])
        m = re.match(r"^/api/roms/(\d+)$", path)
        if m and int(m.group(1)) in self.by_id:
            r = self.by_id[int(m.group(1))]
            out = dict({k: v for k, v in r.items() if k not in ("_data", "_notes", "_slug")},
                       sibling_roms=r.get("sibling_roms", []), all_user_notes=r.get("_notes", []),
                       # yours alone, on the detail record only (RomM 5.5.2)
                       user_saves=[{k: v for k, v in x.items() if k != "data"} for x in Handler.saves
                                   if x["rom_id"] == r["id"]])
            if "files" in r:
                out["files"] = [{k: v for k, v in f.items() if k != "_data"} for f in r["files"]]
            return self._json(out)
        m = re.match(r"^/api/roms/(\d+)/content/", path)
        if m and int(m.group(1)) in self.by_id:
            r = self.by_id[int(m.group(1))]
            if r["name"] == "Flaky Cart":
                Handler.flaky = getattr(Handler, "flaky", 0) + 1
                if Handler.flaky % 3:             # 503 twice, then serve
                    return self._json({"detail": "busy"}, 503)
            if "_data" in r:
                return self._stream(len(r["_data"]), r["_data"])
            if r["fs_name"].endswith(".zip") and r["fs_size_bytes"] <= 64 << 20:
                return self._stream(r["fs_size_bytes"], self._zip_for(r))
            return self._stream(r["fs_size_bytes"])
        m = re.match(r"^/api/roms/(\d+)/files/content/", path)
        if m and int(m.group(1)) in self.files:
            f = self.files[int(m.group(1))]
            return self._stream(f["file_size_bytes"], f.get("_data"))
        m = re.match(r"^/assets/romm/resources/roms/\d+/(\d+)/manual/\d+\.pdf$", path)
        if m and self.by_id.get(int(m.group(1)), {}).get("has_manual"):
            data = b"%PDF-1.4\n% mock manual for rom " + m.group(1).encode() + b"\n%%EOF\n"
            return self._stream(len(data), data)
        m = re.match(r"^/assets/romm/resources/roms/\d+/(\d+)/screenshots/(\d+)\.png$", path)
        if m and int(m.group(1)) in self.by_id:
            r = self.by_id[int(m.group(1))]
            if path in r.get("merged_screenshots", []):
                key = (r["id"], "shot", int(m.group(2)))
                if key not in self.covers:
                    self.covers[key] = asset(r, int(m.group(2))) or make_shot(r, int(m.group(2)))
                data = self.covers[key]
                self.send_response(200)
                self.send_header("Content-Type", image_type(data))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        m = re.match(r"^/covers/(\d+)\.png$", path)
        if m and int(m.group(1)) in self.by_id:
            s = int((q.get("s") or ["1"])[0])
            key = (int(m.group(1)), s)
            if key not in self.covers:
                self.covers[key] = asset(self.by_id[key[0]]) or make_cover(self.by_id[key[0]], s)
            data = self.covers[key]
            self.send_response(200)
            self.send_header("Content-Type", image_type(data))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._json({"detail": "Not Found"}, 404)

    zips = {}
    EXT = {"nes": ".nes", "gb": ".gb", "gba": ".gba", "snes": ".sfc", "genesis": ".md",
           "n64": ".z64", "zxs": ".tzx", "gbc": ".gbc", "mastersystem": ".sms", "turbografx16": ".pce"}

    def _music(self, what, q):
        """RomM 5.4's jukebox: tracks, facets, stats, favourites, playlists."""
        if what == "stats":
            return self._json({"total_tracks": len(self.music),
                               "total_duration_seconds": sum(t["duration_seconds"] or 0 for t in self.music)})
        if what == "tracks":
            return self._json(music_page(music_filter(self.music, q), q, music_track))
        if what.startswith(("favorites", "playlists")) and "no-lists" in (self.headers.get("Authorization") or ""):
            return self._json({"detail": "Forbidden"}, 403)          # a token without playlists.read
        if what == "favorites":
            return self._json(music_page(music_filter([t for t in self.music if t["is_favorite"]], q), q, music_track))
        if what == "playlists":
            return self._json([{k: v for k, v in p.items() if not k.startswith("_")} for p in self.music_playlists])
        m = re.match(r"^playlists/(\d+)(/tracks)?$", what)
        if m:
            pl = next((p for p in self.music_playlists if p["id"] == int(m.group(1))), None)
            if pl is None:
                return self._json({"detail": "Playlist not found"}, 404)
            if not m.group(2):
                return self._json({k: v for k, v in pl.items() if not k.startswith("_")})
            by = {t["rom_file_id"]: t for t in self.music}
            return self._json(music_page([by[i] for i in pl["_tracks"]], q, music_track))
        found = music_filter(self.music, q)
        field = {"albums": "album", "artists": "artist", "genres": "genre", "years": "year", "game-genres": "game_genres"}.get(what)
        if field:
            return self._json(music_page(music_facet(found, field), q))
        if what == "platforms":
            rows = {}
            for t in found:
                row = rows.setdefault(t["platform_id"], {"id": t["platform_id"], "slug": t["platform_slug"],
                                                         "name": t["platform_name"], "count": 0})
                row["count"] += 1
            return self._json(music_page(sorted(rows.values(), key=lambda r: r["name"]), q))
        if what == "games":
            rows = {}
            for t in found:
                row = rows.setdefault(t["rom_id"], {"rom_id": t["rom_id"], "name": t["game_name"], "platform_id": t["platform_id"],
                                                    "platform_slug": t["platform_slug"], "platform_name": t["platform_name"],
                                                    "cover_url": t["game_cover_url"], "count": 0})
                row["count"] += 1
            return self._json(music_page(sorted(rows.values(), key=lambda r: r["name"]), q))
        return self._json({"detail": "Not Found"}, 404)

    def _zip_for(self, r):
        """A real stored zip of exactly fs_size_bytes, so the app's zip/size
        checks pass (contents are zeros — it's a stand-in, not a game)."""
        if r["id"] not in self.zips:
            name = r["fs_name_no_ext"] + self.EXT.get(r["platform_slug"], ".bin")
            n = len(name.encode())
            body = max(0, r["fs_size_bytes"] - (98 + 2 * n))
            buf = io.BytesIO()
            import zipfile
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                zi = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                z.writestr(zi, b"\0" * body)
            data = buf.getvalue()
            assert len(data) == r["fs_size_bytes"], (len(data), r["fs_size_bytes"])
            self.zips[r["id"]] = data
        return self.zips[r["id"]]

    def _stream(self, size, data=None):
        """Range-aware (bytes=a-, a-b and -n, like RomM's nginx), throttled so
        progress is visible. Zeros unless data (bytes, or anything sliceable)."""
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            if a:
                start, end = int(a), min(int(b), size - 1) if b else size - 1
            else:
                start = max(0, size - int(b or 0))
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(end + 1 - start))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        chunk = b"\0" * (256 * 1024)
        left = end + 1 - start
        pos = start
        t0, sent = time.time(), 0
        try:
            while left > 0:
                n = min(left, len(chunk))
                self.wfile.write(data[pos:pos + n] if data is not None else chunk[:n])
                pos += n
                left -= n
                sent += n
                ahead = sent / self.rate - (time.time() - t0)
                if ahead > 0:
                    time.sleep(ahead)
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--rate-mb", type=float, default=12, help="download speed, MB/s")
    ap.add_argument("--collections", type=int, default=0, help="this many more lorem-named collections (a curated server)")
    ap.add_argument("--fat", action="store_true", help="records as big as a real RomM's (memory measurements)")
    ap.add_argument("--no-ra", action="store_true", help="no RetroAchievements account linked (users/me)")
    ap.add_argument("--series-library", action="store_true",
                    help="172 collections, nearly all Series, and 2,452 virtual ones (a curated real server's shape)")
    a = ap.parse_args()
    Handler.ra = not a.no_ra
    _REAL.update({g["slug"]: g for g in load_real()})
    Handler.roms = build_library()
    add_special(Handler.roms)
    add_switch(Handler.roms)
    add_walkthrough(Handler.roms)
    add_patches(Handler.roms)
    add_regions(Handler.roms)
    add_user_data(Handler.roms)
    if a.fat:
        fatten(Handler.roms)
    Handler.by_id = {r["id"]: r for r in Handler.roms}
    Handler.files = {f["id"]: f for r in Handler.roms for f in r["files"]}
    Handler.music, Handler.music_favourites, Handler.music_playlists = build_music(Handler.roms)
    Handler.files.update({t["rom_file_id"]: {"file_size_bytes": len(t["_data"]), "_data": t["_data"]} for t in Handler.music})
    Handler.collections = build_collections(Handler.roms) + build_more(Handler.roms, a.collections)
    if a.series_library:
        Handler.series = True
        Handler.collections = build_series_library(Handler.roms)
    Handler.smart = build_smart(Handler.roms)
    Handler.rate = a.rate_mb * 1024 * 1024
    print("mock RomM: %d games on http://127.0.0.1:%d" % (len(Handler.roms), a.port), flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
