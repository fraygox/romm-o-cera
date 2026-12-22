"""Check games' detail panel is drawn every frame: what it reads from the disk for the focused
finding (is it the app's download, its size) is read once and kept until something changes."""
import time

import pytest
import rommlib

from test_plan import _damaged
from test_smooth import until

NOT_OURS = "It isn't as RomM-o-Cera downloaded it"


@pytest.fixture
def check(isolated, rb, monkeypatch):
    import pygame
    monkeypatch.setenv("ROMM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ROMM_TOKEN", "x")
    pygame.init()
    app = rb.App(None, headless=True)
    app.live = True                                                            # (as for a player: rbui/look.py)
    found = [_damaged("Lamp", 1), _damaged("Moth", 2)]
    monkeypatch.setattr(app, "bg", lambda fn, done=None, err=None: None)       # (the last check is what's shown)
    monkeypatch.setattr(rommlib, "load_audit", lambda: {"findings": found, "stats": {"checked": 2}, "time": 0})
    monkeypatch.setattr(rommlib, "save_audit", lambda *a, **k: None)
    app.audit_known = (rommlib.load_audit(),)
    scr = rb.CheckScreen(app)
    app.push(scr)
    reads, said = [], []
    real = app.library.owned
    monkeypatch.setattr(app.library, "owned", lambda near=None: reads.append(near) or real(near))
    for name in ("marquee", "text", "scroll_text"):
        def spy(c, font, s, *a, _real=getattr(rb, name), **k):
            said.append(s)
            return _real(c, font, s, *a, **k)
        rb.patch(monkeypatch, name, spy)

    def frames(n=4):
        del said[:]
        for _ in range(n):
            app.draw()
        return any(NOT_OURS in s for s in said if isinstance(s, str))
    return app, scr, found, reads, frames


def test_the_panel_reads_the_disk_once_for_a_finding_not_every_frame(check):
    app, scr, found, reads, frames = check
    assert frames(6) is True                              # put here another way: the panel says so
    assert len(reads) == 1 and reads[0] == [scr.findings[scr.sel]["path"]]     # and only the records near that file
    scr.action("down")                                    # the focus moves: the other finding is read
    assert frames() is True and len(reads) == 2 and reads[1] != reads[0]
    scr.action("up")
    assert frames() and len(reads) == 2                   # (read a moment ago)


def test_the_panel_reads_again_when_the_apps_records_change(check):
    app, scr, found, reads, frames = check
    f = scr.findings[scr.sel]
    assert frames() is True and len(reads) == 1
    app.library.mark(f["rom"], "psx", [f["path"][:-4] + ".cue", f["path"]])    # a download of it finished
    assert until(lambda: frames(1) is False)              # the app's now: said a moment later
    app.library.update(lambda inst: inst.clear())         # and deleted again
    assert until(lambda: frames(1) is True)


def test_the_panel_reads_again_after_a_moment(check, monkeypatch):
    """A file put in its place by hand changes no record: noticed within SHOWN_FOR."""
    app, scr, found, reads, frames = check
    frames()
    monkeypatch.setattr(scr, "SHOWN_FOR", 0.02)
    time.sleep(0.03)
    assert until(lambda: frames(1) and len(reads) > 1)


def test_a_download_again_never_goes_by_what_the_panel_kept(check, monkeypatch):
    app, scr, found, reads, frames = check
    f = scr.findings[scr.sel]
    assert frames() is True
    app.library.mark(f["rom"], "psx", [f["path"][:-4] + ".cue", f["path"]])
    monkeypatch.setattr(scr, "shown", lambda f: (False, ""))      # (a stale "not ours")
    assert scr.replaced(f) == []                          # asked afresh: the app's own, nothing listed to replace
