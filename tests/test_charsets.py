"""Any name RomM can hold reaches the app: every script, emoji, combining marks (a Mac's NFD),
bidi and zero-width characters, control characters, lone surrogates from a broken JSON escape,
very long names, names that are only dots, path tricks, XML and shell characters, characters
exFAT refuses. Each sink takes the whole table: drawing, file names on disk, the gamelist,
the saved queue, sorting and the A-Z jump. All titles are invented."""
import json
import os
import time
import unicodedata
import xml.etree.ElementTree as ET

import pytest

import rommlib

NASTY = {
    "latin": "Ünïcødé Façade Ŀégende",
    "nfd": unicodedata.normalize("NFD", "Pokémon-like Café Été"),
    "cyrillic": "Пример игры", "greek": "Παιχνίδι Ωμέγα", "greek_nfd": unicodedata.normalize("NFD", "Άλφα Ώρα"),
    "cjk": "日本語のゲーム", "cjk_long": "長い名前のゲーム" * 20, "hangul": "한국어 게임", "kana_nfd": "がーム",
    "arabic": "لعبة عربية", "hebrew": "משחק עברי", "thai": "เกมไทย", "devanagari": "खेल नाम",
    "emoji": "Smile \U0001F600 Quest", "zwj": "Family \U0001F468‍\U0001F469‍\U0001F467",
    "vs_after_cjk": "日️本", "astral": "\U0001D518\U0001D52B\U0001D526 Fraktur", "fullwidth": "ＦＵＬＬ Ｗｉｄｔｈ",
    "rtl_override": "‮evil‬ name", "zw_only": "​‍﻿", "vs_only": "️",
    "tag_chars": "Flag \U000E0067\U000E0062", "combining_run": "e" + "́" * 30, "lead_mark": "́abc",
    "controls": "A\tB\nC\rD\x1b\x7f\x85E", "nul": "Game\x00Name", "surrogate": "Bad \ud800 name",
    "low_surrogate": "x\udcff y", "long": "Long " * 1000, "dots": "...", "spaces": "   ", "empty": "",
    "xml": "<&\"'> Tom & Jerry's", "shell": "$(rm -rf) `x` ; | > *", "fat": 'Title: Sub? "A" <b>|c*',
    "traversal": "../../etc/passwd", "absolute": "/abs/name", "backslash": "a\\b\\..\\c", "reserved": "CON",
    "trailing": "name. ", "braces": "{A} {START} {", "hash": "#1 Disc",
}
IDS = list(NASTY)


# ------------------------------------------------------------------ drawing

@pytest.fixture(params=["alone", "fallback"])
def fonts(rb, monkeypatch, request):
    """The app's fonts; "fallback": pygame's FreeSans stands in for Batocera's DejaVu."""
    import pygame
    pygame.init()
    monkeypatch.setattr(rb.theme, "K", 1.0)
    f = rb.Fonts()
    monkeypatch.setitem(rb.draw.FONTS, "f", f)
    if request.param == "fallback":
        free = os.path.join(os.path.dirname(pygame.__file__), pygame.font.get_default_font())
        for font in (f.row, f.body, f.h1):
            fb = pygame.font.Font(free, font.get_height())
            rb.draw.FONT_PATH[fb] = free
            monkeypatch.setitem(rb.draw.FALLBACK, font, [fb])
    return f


def test_every_name_draws_in_every_text_function(rb, fonts):
    import pygame
    draw = rb.draw
    c = pygame.Surface((1280, 720))
    for k, s in NASTY.items():
        t = time.time()
        draw.text(c, fonts.row, s, (10, 10))
        draw.text(c, fonts.row, s, (10, 10), maxw=300)
        draw.text(c, fonts.h1, s, (10, 10), anchor="center", maxw=200)
        draw.marquee(c, fonts.row, s, (10, 40), maxw=300, t=5.0)
        draw.scroll_text(c, fonts.body, s, (10, 80, 300, 100), t=7.0)
        for lines in (draw.wrap(fonts.body, s, 300, max_lines=3), draw.wrap(fonts.body, s, 120, whole_words=True),
                      draw.wrap(fonts.body, s, 40)):
            for n, ln in enumerate(lines):
                assert not ln or (n == 0 and k in ("vs_only", "lead_mark")) or not unicodedata.category(ln[0]).startswith("M"), (k, ln)   # a mark kept on its letter
                ln.encode("utf-8")                                                          # no surrogate left
        assert draw.measure(fonts.row, s) >= 0
        assert time.time() - t < 1.5, (k, "too slow")


def test_what_cannot_be_drawn_is_replaced_or_dropped(rb):
    d = rb.draw.drawable
    assert d("Bad \ud800 name") == "Bad � name"
    assert d("A\tB\nC\x00D\x1b") == "A B CD"
    assert d("​X‮﻿") == "X"
    assert d(unicodedata.normalize("NFD", "Café")) == "Café"
    assert d("日本語") == "日本語"


def test_cutting_keeps_a_letter_with_its_accents(rb, fonts):
    s = "é" * 40
    for ln in rb.draw.wrap(fonts.body, unicodedata.normalize("NFD", "Ŀ̈") * 60, 50):
        assert ln and not unicodedata.category(ln[0]).startswith("M")
    cut = rb.draw._fit(fonts.body, s, 30, "…")
    assert not cut or not unicodedata.category(s[len(cut)]).startswith("M")


def test_a_name_no_font_has_still_shows_a_stand_in(rb, fonts):
    """An emoji: no font on the box has it, so the font's own box shows, not nothing."""
    img = rb.draw.render(fonts.row, "\U0001F600", (255, 255, 255))
    assert img.get_width() > 0


# ------------------------------------------------------------------ files on disk

def test_file_names_stay_inside_the_folder_and_fit_the_drive(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    seen = {}
    for k, s in NASTY.items():
        p = rommlib.rom_dest({"fs_name": s + ".gba"}, "gba")
        assert p and os.path.dirname(p) == sysdir, k
        name = os.path.basename(p)
        assert len(name.encode("utf-8")) + len(".part") <= 255, k
        assert "\x00" not in name and "/" not in name and not name.startswith(".")
        seen.setdefault(name, k)


def test_a_name_that_fit_before_is_unchanged(isolated):
    for k, s in NASTY.items():
        plain = (s + ".gba").replace("/", "_").replace("\\", "_").replace("\0", "").strip().lstrip(".")
        try:
            fits = len(plain.encode("utf-8")) <= 250
        except UnicodeEncodeError:
            continue
        if plain and fits:
            assert rommlib.safe_name(s + ".gba") == plain, k


def test_a_long_name_is_cut_between_characters_keeping_its_extension_and_unique():
    a, b = "長い名前" * 30 + " (Disc 1).chd", "長い名前" * 30 + " (Disc 2).chd"
    sa, sb = rommlib.safe_name(a), rommlib.safe_name(b)
    assert sa != sb and sa.endswith(".chd") and sb.endswith(".chd")
    assert len(sa.encode("utf-8")) <= rommlib.NAME_SHORT
    assert sa.startswith("長い名前")
    nfd = unicodedata.normalize("NFD", "é") * 200 + ".gba"
    cut = rommlib.safe_name(nfd)
    assert not unicodedata.category(cut[0]).startswith("M") and cut.endswith(".gba")
    stem = cut.rsplit("~", 1)[0]
    assert unicodedata.category(stem[-1]).startswith("M")     # ends on a whole é (e + its accent)


def test_a_long_name_already_on_an_exfat_drive_keeps_its_name(isolated):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    os.makedirs(sysdir)
    long = "名" * 100 + ".gba"                               # 300 bytes: exFAT holds it (100 UTF-16 units)
    try:
        open(os.path.join(sysdir, long), "w").close()
    except OSError:
        pytest.skip("this filesystem can't hold the name")
    assert rommlib.rom_dest({"fs_name": long}, "gba") == os.path.join(sysdir, long)


def test_on_an_exfat_drive_a_refused_character_gets_a_stand_in(isolated, monkeypatch):
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    os.makedirs(sysdir)
    from romm import core
    monkeypatch.setattr(core, "windows_names", lambda path: True)
    assert os.path.basename(rommlib.rom_dest({"fs_name": 'A: B? "C".gba'}, "gba")) == "A_ B_ _C_.gba"
    assert os.path.basename(rommlib.rom_dest({"fs_name": "Tab\there.gba"}, "gba")) == "Tab_here.gba"
    open(os.path.join(sysdir, "Kept: as is.gba"), "w").close()          # put there by an older version
    assert os.path.basename(rommlib.rom_dest({"fs_name": "Kept: as is.gba"}, "gba")) == "Kept: as is.gba"
    monkeypatch.setattr(core, "windows_names", lambda path: False)
    assert os.path.basename(rommlib.rom_dest({"fs_name": "A: B.gba"}, "gba")) == "A: B.gba"    # ext4: as RomM has it


def test_the_mount_table_tells_an_exfat_drive(tmp_path, monkeypatch):
    table = tmp_path / "mountinfo"
    table.write_text("22 1 8:1 / / rw,relatime - ext4 /dev/sda1 rw\n"
                     "40 22 8:17 / /userdata rw,relatime - exfat /dev/sdb1 rw,iocharset=utf8\n")
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: real_open(table if p == "/proc/self/mountinfo" else p, *a, **k))
    assert rommlib.windows_names("/userdata/roms/gba") is True
    assert rommlib.windows_names("/usr/share") is False


def test_every_name_downloads_into_its_folder(isolated):
    """The whole download of a one-file game for each name: written, recorded, its game info queued."""
    from test_downloader_fixes import _Api, _Resp, _downloader
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    for i, (k, s) in enumerate(NASTY.items()):
        if k in ("dots", "spaces", "empty"):
            continue                                       # (no usable name: "unnamed", once)
        fs = s + ".gba"
        rom = {"id": 500 + i, "name": s, "fs_name": fs, "fs_name_no_ext": s, "fs_extension": "gba",
               "fs_size_bytes": 4, "files": [{"id": 900 + i, "file_name": fs, "full_path": "gba/" + fs,
                                               "file_size_bytes": 4}]}
        d = _downloader(_Api(rom, lambda url, h: _Resp(b"GAME")))
        j = rommlib.Job(rom, "gba")
        d.jobs.append(j)
        try:
            post = d._process(j)
        except rommlib.RommError as e:                    # only ever: the same name as an earlier one, refused
            assert "already on the box" in str(e), (k, e)
            continue
        d._post(j, post)
        assert j.state == rommlib.Job.DONE, (k, j.message)
        assert os.path.dirname(post["path"]) == sysdir and open(post["path"], "rb").read() == b"GAME"
    assert rommlib.Library().snapshot()
    with open(rommlib.GAMELIST_QUEUE) as f:
        assert [json.loads(line) for line in f]


def test_a_file_copied_from_a_mac_is_the_game_romm_has(isolated):
    """NFD on the box, NFC in RomM (or the other way round): one game, already here."""
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    os.makedirs(sysdir)
    nfc = "Café Été (Europe).gba"
    open(os.path.join(sysdir, unicodedata.normalize("NFD", nfc)), "w").close()
    rom = {"id": 1, "fs_name": nfc, "fs_name_no_ext": nfc[:-4]}
    lib = rommlib.Library()
    assert lib.is_installed(rom, "gba")
    assert [os.path.basename(p) for p in lib.paths_for(rom, "gba")] == [unicodedata.normalize("NFD", nfc)]
    assert rommlib.name_key(nfc) == rommlib.name_key(unicodedata.normalize("NFD", nfc).upper())


def test_urls_name_any_file():
    assert rommlib.url_part("Ünï ?#.gba") == "%C3%9Cn%C3%AF%20%3F%23.gba"
    assert rommlib.url_part("x\udcff.gba") == "x%FF.gba"            # a server's non-UTF-8 byte, as it was
    assert rommlib.url_part("x\ud800.gba") == "x%3F.gba"
    for s in NASTY.values():
        rommlib.content_path({"id": 1, "fs_name": s or "x"}, [])


def test_a_playlist_line_is_never_a_comment(tmp_path):
    m3u = tmp_path / "Set.m3u"
    m3u.write_text("\n".join(rommlib.m3u_line(n) for n in ("#1 Disc 1.chd", "Ünï Disc 2.chd")) + "\n", encoding="utf-8")
    assert [os.path.basename(p) for p in rommlib.m3u_paths(str(m3u))] == ["#1 Disc 1.chd", "Ünï Disc 2.chd"]


# ------------------------------------------------------------------ EmulationStation

def test_the_gamelist_carries_every_name_and_reads_back(isolated):
    import rb_finalize
    sysdir = os.path.join(rommlib.ROMS_ROOT, "gba")
    games = {}
    for k, s in NASTY.items():
        path = rommlib.rom_dest({"fs_name": (s or "x") + ".gba"}, "gba")
        games[path] = {"name": s, "desc": s * 2, "developer": s}
    body = rommlib.gamelist_xml("gba", games)
    root = ET.fromstring(body)                             # ES would refuse the whole body if it didn't parse
    got = {os.path.normpath(os.path.join(sysdir, g.find("path").text)) for g in root}
    # a file name with a control character XML can't carry (ESC, DEL is fine) is left out of the body, never
    # breaks it: ES still lists the file from the disk, without RomM's game info
    left = {os.path.normpath(p) for p in games if any(c < " " and c not in "\t\n\r" for c in os.path.basename(p))}
    assert left == {os.path.normpath(rommlib.rom_dest({"fs_name": NASTY["controls"] + ".gba"}, "gba"))}
    assert got == {os.path.normpath(p) for p in games} - left
    for s in NASTY.values():
        out = rb_finalize.es_text(s)
        out.encode("utf-8")
        ET.fromstring(rommlib.gamelist_xml("gba", {os.path.join(sysdir, "a.gba"): {"name": out}}))


def test_a_message_to_es_with_any_text_never_raises(monkeypatch):
    monkeypatch.setattr(rommlib, "ES_API", "http://127.0.0.1:9")
    for s in NASTY.values():
        assert rommlib.es_notify("Ready: %s" % s) is False      # ES isn't there: False, not a UnicodeEncodeError


def test_the_launcher_takes_any_name(monkeypatch):
    import subprocess
    got = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: got.append(args) or [a.encode("utf-8") for a in args])
    for s in NASTY.values():
        assert rommlib.launch_when_closed("/userdata/roms/gba/a.gba", "gba", s)
    assert len(got) == len(NASTY)


# ------------------------------------------------------------------ saved state

def test_the_saved_queue_and_history_keep_every_name(isolated):
    from test_downloader_fixes import _downloader
    os.makedirs(rommlib.DATA_DIR)
    d = _downloader()
    d.persist = True
    for i, s in enumerate(NASTY.values()):
        j = rommlib.Job({"id": i + 1, "name": s, "fs_name": s + ".gba"}, "gba")
        d.jobs.append(j)
    d.save_queue()
    saved = rommlib.Downloader.saved_queue()
    names = sorted((e["rom"]["name"] for e in saved), key=repr)
    assert names == sorted(NASTY.values(), key=repr)
    name = NASTY["surrogate"] + NASTY["zwj"] + NASTY["controls"]
    rec = rommlib.tracked_record("collection_id", 1, name, [1], "http://romm")
    rommlib.tracked_save({rommlib.tracked_key("collection_id", 1): rec})
    assert rommlib.tracked_load()[rommlib.tracked_key("collection_id", 1)]["name"] == name
    rommlib.log("name %s" % "".join(NASTY.values()))
    assert os.path.getsize(rommlib.LOG_PATH) > 0


# ------------------------------------------------------------------ sorting, search, the A-Z jump

def test_sorting_and_jump_letters_take_any_name(rb):
    from rbui.screens.base import letter_of, letter_jump
    from rbui.screens.games import rank_search
    names = sorted(NASTY.values(), key=lambda n: n.lower())
    labels = [letter_of(n) for n in names]
    assert all(isinstance(x, str) and x for x in labels)
    assert letter_of("​Zebra") == "Z" and letter_of("﻿apple") == "A"
    assert letter_of("\U0001F600 Smile") == "#" and letter_of("日本") == "日" and letter_of("") == "#"
    starts = []
    for i, lab in enumerate(labels):
        if not starts or starts[-1][1] != lab:
            starts.append((i, lab))
    assert letter_jump(starts, 0, True) is not None
    roms = [{"name": s, "fs_name": s} for s in NASTY.values()]
    for q in ("日本", "Café", "\U0001F600", "a\ud800"):
        assert len(rank_search(q, roms)) == len(roms)
