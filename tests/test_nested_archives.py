"""Archives inside the downloaded archive (a zip of each disc's zip, a zip holding the disc's 7z), and
.rar on a box whose only 7z can't open one."""
import io
import os
import zipfile

import pytest

import rommlib

DISC = b"disc data " * 4000


def zipped(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return b.getvalue()


def files_in(folder):
    return sorted(os.path.relpath(os.path.join(dp, n), folder) for dp, _, fns in os.walk(folder) for n in fns)


def downloader(es):
    d = rommlib.Downloader(None, rommlib.Library(), dict(rommlib.DEFAULT_CONFIG, chd=False), persist=False)
    d.es = es
    d._free_bytes = lambda path: 1 << 50
    return d


def test_a_rar_on_a_box_with_only_7zr_says_why(isolated, tmp_path, monkeypatch):
    """7zr (the 7z-only build) lists nothing in a .rar: the download says the box can't open it instead of
    calling it empty or damaged (which sends it to be downloaded again)."""
    sysdir = os.path.join(rommlib.ROMS_ROOT, "psx")
    os.makedirs(sysdir)
    arc = os.path.join(sysdir, "Lorem.rar")
    with open(arc, "wb") as f:
        f.write(b"Rar!\x1a\x07\x01\x00")
    d = downloader({"psx": {".cue", ".chd"}})
    monkeypatch.setattr(d, "_7z", lambda: "/usr/bin/7zr")
    j = rommlib.Job({"id": 8, "name": "Lorem", "fs_name": "Lorem.rar"}, "psx")
    with pytest.raises(rommlib.RommError) as e:
        d._postprocess_file(j, arc)
    assert not isinstance(e.value, rommlib.DamagedArchive) and ".rar" in str(e.value)
    assert not d._will_extract(j, arc)
