"""The app in other languages: romm/i18n.py (reading gettext catalogs) and tools/i18n.py (making
and checking them)."""
import gettext
import importlib.util
import io
import os

import pytest

import rommlib

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("i18n_tool", os.path.join(HERE, "..", "tools", "i18n.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture(autouse=True)
def english_again():
    yield
    rommlib.set_language("en")


def test_the_catalogs_follow_the_code_and_are_complete(capsys):
    """Every marked string is in the .pot, every language has every one of them with its
    placeholders kept, and every .mo is what its .po compiles to."""
    assert tool.main(["i18n", "check"]) == 0, capsys.readouterr().out[-4000:]


def test_every_language_offered_has_a_catalog_and_the_other_way_round():
    assert set(tool.languages()) == set(rommlib.LANGUAGE_CODES) - {"en"}
    assert set(tool.PLURALS) == set(rommlib.LANGUAGE_CODES) - {"en"}


def test_a_po_survives_the_trip_to_mo_and_back_through_gettext(tmp_path):
    found = {(None, "Open", None): ["a.py"], ("verb", "Open", None): ["a.py"],
             (None, "{:,} game", "{:,} games"): ["a.py"], (None, 'A "quoted" line\nand a second\\one\t!', None): ["b.py"],
             (None, "Not done", None): ["b.py"]}
    old = {(None, "Open", None): ["Otwarte"], ("verb", "Open", None): ["Otwórz"],
           (None, "{:,} game", "{:,} games"): ["{:,} gra", "{:,} gry", "{:,} gier"],
           (None, 'A "quoted" line\nand a second\\one\t!', None): ['Wiersz "w cudzysłowie"\ni drugi\\raz\t!'],
           (None, "Gone from the code", None): ["x"]}
    po = str(tmp_path / "pl.po")
    assert tool.write_po(po, "pl", found, old, {(None, "Open", None): ["# a translator's note"]})
    assert not tool.write_po(po, "pl", found, old, {(None, "Open", None): ["# a translator's note"]})   # same again: untouched
    header, entries, notes = tool.read_po(po)
    assert "Plural-Forms: nplurals=3" in header and "Language: pl" in header
    want = {k: old[k] for k in found if k in old}
    want[(None, "Not done", None)] = [""]
    assert entries == want
    assert notes[(None, "Open", None)] == ["# a translator's note"]
    t = gettext.GNUTranslations(io.BytesIO(tool.mo_bytes("pl", entries)))
    assert t.gettext("Open") == "Otwarte" and t.pgettext("verb", "Open") == "Otwórz"
    assert [t.ngettext("{:,} game", "{:,} games", n).format(n) for n in (1, 2, 5, 22, 25)] == \
        ["1 gra", "2 gry", "5 gier", "22 gry", "25 gier"]
    assert t.gettext('A "quoted" line\nand a second\\one\t!') == 'Wiersz "w cudzysłowie"\ni drugi\\raz\t!'
    assert t.gettext("Not done") == "Not done"                       # not translated yet: English


def test_what_the_check_calls_a_problem():
    found = {(None, "Queued %s (%d left)", None): ["a.py"], (None, "Press {A} for {:,}", None): ["a.py"],
             (None, "%(name)s by %(who)s", None): ["a.py"], (None, "{:,} game", "{:,} games"): ["a.py"],
             (None, "Kept: ", None): ["a.py"], (None, "100% done", None): ["a.py"]}
    good = {(None, "Queued %s (%d left)", None): ["%s en file (%d restants)"],
            (None, "Press {A} for {:,}", None): ["{:,} avec {A}"],          # brace fields may move
            (None, "%(name)s by %(who)s", None): ["%(who)s : %(name)s"],      # so may named ones
            (None, "{:,} game", "{:,} games"): ["{:,} jeu", "{:,} jeux"],
            (None, "Kept: ", None): ["Gardé : "], (None, "100% done", None): ["Terminé à 100%"]}
    assert tool.problems("fr", found, good) == []
    bad = dict(good)
    bad[(None, "Queued %s (%d left)", None)] = ["%d restants : %s"]           # positional ones may not swap
    bad[(None, "Press {A} for {:,}", None)] = ["Appuyez sur {B}"]
    bad[(None, "{:,} game", "{:,} games")] = ["{:,} jeu", ""]
    bad[(None, "Kept: ", None)] = ["Gardé :"]
    del bad[(None, "100% done", None)]
    why = dict(tool.problems("fr", found, bad))
    assert set(why) == {"Queued %s (%d left)", "Press {A} for {:,}", "{:,} game", "Kept: ", "100% done"}
    assert why["{:,} game"] == "not translated" and why["100% done"] == "not translated"


def test_english_until_a_language_is_set_and_english_for_one_it_doesnt_have(monkeypatch):
    assert rommlib.language() == "en" and rommlib.tr("Open") == "Open"
    assert rommlib.trn("{:,} game", "{:,} games", 1) == "{:,} game" and rommlib.trn("a", "b", 0) == "b"
    assert rommlib.trc("verb", "Open") == "Open" and rommlib.N_("x") == "x"
    assert rommlib.set_language("tlh") == "en" and rommlib.set_language(None) == "en"
    gen = rommlib.language_gen()
    assert rommlib.set_language("xx") == "xx" and rommlib.tr("Open") == rommlib.AUDIT + "Open"   # the audit language
    assert rommlib.language_gen() == gen + 1


def test_the_language_comes_from_config_json(isolated):
    code = next(c for c in rommlib.LANGUAGE_CODES if c != "en")
    rommlib.save_config(dict(rommlib.DEFAULT_CONFIG, language=code), force=True)
    assert rommlib.load_config()["language"] == code and rommlib.language() == code
    rommlib.save_config(dict(rommlib.DEFAULT_CONFIG, language="tlh"), force=True)
    assert rommlib.load_config()["language"] == "en" and rommlib.language() == "en"     # junk: English
