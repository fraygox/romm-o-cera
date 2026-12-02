"""#15: with ES's "Show filenames instead" on, its API gives a game's file name whatever title
it keeps. A game whose title isn't its file name was taken for one ES refused: held without its
media, then given up. The name isn't read back any more (the rest is), and a title ES keeps but
doesn't show is never written over by what only fills gaps."""
import json
import os
import xml.etree.ElementTree as ET

import pytest

import rommlib
import rb_finalize
from test_es_media import all_files, rom_54, served  # noqa: F401 (served: a fixture)

ES = {"nes": {".zip", ".chd"}}


@pytest.fixture
def es(isolated, fake_es, monkeypatch, tmp_path):
    monkeypatch.setattr(rb_finalize, "ES_RECOVERY", str(tmp_path / "recovery"))
    monkeypatch.setattr(rb_finalize, "batocera_major", lambda: 44)
    e = fake_es(ES)
    _file("Old.zip")
    e.reload()
    e.show_filenames = True
    return e


def _file(name):
    path = os.path.join(rommlib.ROMS_ROOT, "nes", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").close()
    return path


def _entry(served, path, **kw):
    rom = rom_54()
    served[0].update(all_files(rom))
    return dict(rommlib.gamelist_entry(rom, "nes", [path]), **kw)


def _journal(name, title):
    """ES's journal of one game, as it writes it (recovery/<system>/<stem>.xml)."""
    f = os.path.join(rb_finalize.ES_RECOVERY, "nes", os.path.splitext(name)[0] + ".xml")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    root = ET.Element("gameList", parentHash="1")
    g = ET.SubElement(root, "game")
    ET.SubElement(g, "path").text = "./" + name
    ET.SubElement(g, "name").text = title
    ET.ElementTree(root).write(f)


@pytest.mark.parametrize("fill", [False, True])
@pytest.mark.parametrize("shown", [False, True])
def test_a_game_es_lists_gets_its_info_and_media_whatever_name_es_shows(es, served, fill, shown):
    es.show_filenames = shown
    path = _file("Lorem (USA).zip")
    es.reload()
    e = _entry(served, path, **({"fill": True} if fill else {}))
    assert rb_finalize.process([e], None, ES) == []
    g = es.game("nes", "Lorem (USA).zip")
    assert g["name"] == "Lorem Mages" and g["region"] == "wr" and g["image"] and g["thumbnail"] and g["video"]


def test_new_games_still_go_in_one_call_with_file_names_shown(es, served):
    paths = [_file("Lorem %d (USA).zip" % k) for k in range(3)]
    assert rb_finalize.process([_entry(served, p) for p in paths], None, ES) == []
    assert [p for p in es.posts if p[0] in ("meta", "media")] == []      # none sent one at a time after all
    assert es.game("nes", "Lorem 1 (USA).zip")["name"] == "Lorem Mages"


@pytest.mark.parametrize("where", ["gamelist", "journal"])
def test_a_title_edited_in_es_is_kept_when_only_gaps_are_filled(es, served, where):
    path = _file("Lorem (USA).zip")
    es.reload()
    es.game("nes", "Lorem (USA).zip")["name"] = "My Title"
    if where == "gamelist":
        es.save()
    else:
        _journal("Lorem (USA).zip", "My Title")
    assert rb_finalize.process([_entry(served, path, fill=True)], None, ES) == []
    g = es.game("nes", "Lorem (USA).zip")
    assert g["name"] == "My Title" and g["region"] == "wr" and g["image"]


def test_the_journal_is_newer_than_gamelist_xml(es):
    path = _file("Lorem (USA).zip")
    es.reload()
    es.game("nes", "Lorem (USA).zip")["name"] = "Saved Title"
    es.save()
    lists = rb_finalize.GameLists(rb_finalize.EsApi())
    assert rb_finalize.kept_title("nes", path, lists) == "Saved Title"
    _journal("Lorem (USA).zip", "Newer Title")
    assert rb_finalize.kept_title("nes", path, lists) == "Newer Title"
    _journal("Lorem (USA).zip", "Lorem (USA)")                  # named after its file: no title
    assert rb_finalize.kept_title("nes", path, lists) is None


def test_a_converted_game_keeps_the_title_only_the_journal_has(es):
    old, new = _file("Lorem (USA).zip"), _file("Lorem (USA).chd")
    es.reload()
    es.game("nes", "Lorem (USA).zip").update(name="My Title", desc="Words")
    _journal("Lorem (USA).zip", "My Title")
    carry = rb_finalize.snapshot_renames([{"system": "nes", "rename": {old: new}}], rb_finalize.EsApi())
    assert carry[new]["text"]["name"] == "My Title" and carry[new]["text"]["desc"] == "Words"


def test_info_es_really_refuses_is_still_kept_for_later(es, served, monkeypatch):
    path = _file("Lorem (USA).zip")
    es.reload()
    real = rb_finalize.EsApi._req

    def drop(self, method, p, data=None, ctype=None, timeout=30):
        if method == "POST" and ctype == "application/json":
            data = json.dumps({k: v for k, v in json.loads(data).items() if k != "desc"}).encode()
        return real(self, method, p, data, ctype, timeout)
    monkeypatch.setattr(rb_finalize.EsApi, "_req", drop)
    e = _entry(served, path, desc="Words")
    assert rb_finalize.process([e], None, ES) == [e]
