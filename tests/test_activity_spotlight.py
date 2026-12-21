"""Activity in the Spotlight look: the focused download's game as the hero (its state line says
how far, how fast, where it went or why it failed), one list with a state column that says only
the exceptions, and the tab row's note with the counts and the time."""
import pytest

import conftest

import rommlib

MB = 1 << 20


@pytest.fixture
def app(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    a = rb.App(None, headless=True)
    conftest.no_worker(a)
    monkeypatch.setattr(a, "spawn_helper", lambda name: None)
    return a


def _job(app, name, state, done=0, total=700 * MB, speed=0.0, **kw):
    j = rommlib.Job({"id": abs(hash(name)) % 10000, "name": name, "fs_name": name + ".zip",
                     "fs_size_bytes": total}, "psx")
    j.state, j.done_bytes, j.total_bytes, j.speed, j.got = state, done, total, speed, done
    for k, v in kw.items():
        setattr(j, k, v)
    app.downloader.jobs.append(j)
    return j


def test_the_state_column_says_only_the_exceptions(rb, app):
    J = rommlib.Job
    run = _job(app, "Run", J.DOWNLOADING, 70 * MB, 100 * MB, speed=10 * MB)
    queued = _job(app, "Next", J.QUEUED)
    waits = _job(app, "Waits", J.QUEUED, short_space=3 << 30)
    paused = _job(app, "Held", J.PAUSED, 25 * MB, 100 * MB)
    unpack = _job(app, "Unpack", J.EXTRACTING)
    failed = _job(app, "Broke", J.FAILED, message="the checksum is wrong")
    scr = rb.DownloadsScreen(app)
    kind, frac, words, _col = scr.row_state(run)
    assert (kind, frac) == ("bar", pytest.approx(0.7)) and words.startswith("70%, ") and "left" in words
    assert scr.row_state(queued)[:2] == ("mark", "waiting")       # the norm: its mark, quiet words
    assert scr.row_state(waits) == ("mark", "waiting", "Waiting for 3.0 GB of space", rb.AMBER)   # needs you: amber
    assert scr.row_state(paused) == ("mark", "paused", "Paused at 25%", rb.DIM)
    assert scr.row_state(unpack)[:3] == ("mark", "busy", "Unpacking")
    unpack.unpack_wait = True
    assert scr.row_state(unpack) == ("mark", "waiting", "Waiting to unpack", rb.DIM)         # routine: neutral
    assert scr.row_state(failed) == ("mark", "needs", "Failed: the checksum is wrong", rb.RED)
    failed.message = "the server said something very long about why this one could not be fetched at all " * 2
    assert scr.row_state(failed)[2] == "Failed"                   # too long for the column: the hero says it


def test_the_hero_says_how_far_how_fast_and_why(rb, app):
    J = rommlib.Job
    run = _job(app, "Run", J.DOWNLOADING, 42 * MB, 100 * MB, speed=38 * MB)
    failed = _job(app, "Broke", J.FAILED, message="Checksum doesn't match RomM after 2 tries")
    scr = rb.DownloadsScreen(app)
    body, (mark, words, frac) = scr.job_state(run)
    assert mark == "busy" and words.startswith("Downloading 42%, ") and words.endswith(", 38.0 MB/s")
    assert frac == pytest.approx(0.42) and body is None
    body, state = scr.job_state(failed)
    assert state == ("failed", "Download failed", None) and body == "Checksum doesn't match RomM after 2 tries."
    assert scr.job_meta(run) == "PlayStation, to roms/psx"


def test_the_note_counts_what_is_left_and_gives_way_when_short_of_room(rb, app, monkeypatch):
    J = rommlib.Job
    for i in range(3):
        _job(app, "Game %d" % i, J.QUEUED, 0, 400 * MB)
    scr = rb.DownloadsScreen(app)
    o = scr.outlook()
    assert scr.counts(o)[:2] == ["3 in the queue", "1.2 GB to go"]
    seen = []
    monkeypatch.setattr(scr, "note_at", lambda c, s, *a: seen.append(s))
    scr.draw_head(app.canvas, o)
    assert seen == ["3 in the queue, 1.2 GB to go"]
    scr.picks.update({k: True for k in range(1, 40)})
    monkeypatch.setattr(scr, "counts", lambda o: ["3 in the queue", "1.2 GB to go", "a long count " * 12])
    seen.clear()
    scr.draw_head(app.canvas, o)
    assert seen == ["3 in the queue, 1.2 GB to go"]          # what doesn't fit is left out, never cut


def test_compressing_tab_rows_and_the_empty_door(rb, app):
    scr = rb.DownloadsScreen(app)
    assert scr.focus == "list" and scr.compress_line() == "Pick games already here to make smaller"
    scr.compressible = [{"enabled": True, "size": 600 * MB}, {"enabled": True, "size": 424 * MB},
                        {"enabled": False, "size": 9 * MB}]
    assert scr.compress_line() == "2 games, 1.0 GB could be smaller"
    scr.action("r1")
    assert scr.focus == "panel" and scr.chose_tab
    scr.draw(app.canvas)                                       # an empty tab chosen stays shown
    assert scr.focus == "panel"
