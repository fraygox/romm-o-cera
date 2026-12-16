"""The app in other languages: romm/i18n.py (reading gettext catalogs) and tools/i18n.py (making
and checking them)."""
import gettext
import importlib.util
import io
import os
import re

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


def test_named_values_may_move_and_a_language_may_leave_some_out():
    """Named placeholders: any order, any of the msgid's names (at least one), never a name it
    doesn't have or another type; unnamed ones still exactly, in order."""
    found = {(None, "%(h12)d am · %(h24)d", None): ["a.py"], (None, "{n:,} of {total:,} done", None): ["a.py"],
             (None, "Picked %(n)s game (%(size)s), then {X}", None): ["a.py"]}
    good = {(None, "%(h12)d am · %(h24)d", None): ["%(h24)d:00"],                 # a subset: 24-hour
            (None, "{n:,} of {total:,} done", None): ["{total:,} : {n:,} faits"],
            (None, "Picked %(n)s game (%(size)s), then {X}", None): ["{X} : %(size)s, %(n)s jeux"]}
    assert tool.problems("fr", found, good) == []
    key = (None, "%(h12)d am · %(h24)d", None)
    for wrong in ("%(hour)d:00", "%(h24)s:00", "%d:00", "00:00", "%(h24)d:00 %s"):
        assert tool.problems("fr", {key: ["a.py"]}, {key: [wrong]}), wrong
    key = (None, "Picked %(n)s game (%(size)s), then {X}", None)
    assert tool.problems("fr", {key: ["a.py"]}, {key: ["%(size)s, %(n)s jeux"]})          # the button is gone
    key = (None, "%(h12)d am", None)                  # a name the English doesn't show, offered in the note
    assert tool.problems("de", {key: ["a.py"]}, {key: ["%(h24)d:00"]})
    assert tool.problems("de", {key: ["a.py"]}, {key: ["%(h24)d:00"]}, {key: ["Also given: %(h24)d, 0 to 23"]}) == []
    assert tool.problems("de", {key: ["a.py"]}, {key: ["%(h24)s:00"]}, {key: ["Also given: %(h24)d, 0 to 23"]})


def test_two_values_without_names_are_refused(tmp_path, monkeypatch):
    """extract (and so update and check) refuses a marked string with two or more unnamed values:
    a translation couldn't put them in its own order."""
    src = tmp_path / "a.py"
    src.write_text('_("Queued %s (%d left)") % (a, b)\n'
                   'trn("{} +{:,} more", "{} +{:,} more", n).format(a, n)\n'
                   '_("Queued %(game)s (%(left)d left)") % {"game": a, "left": b}\n'
                   '_("%s at 100%%, {A}") % a\n'
                   '_n("{:,} game", "{:,} games", n).format(n)\n', encoding="utf-8")
    monkeypatch.setattr(tool, "sources", lambda: [str(src)])
    found, bad = tool.extract()
    assert len(found) == 5
    assert sorted(line for _, line, why in bad if "without names" in why) == [1, 2]


def test_a_comment_for_translators_reaches_the_catalog(tmp_path, monkeypatch):
    src = tmp_path / "a.py"
    src.write_text('# i18n: a fragment: the system name\n'
                   '#   comes before it\n'
                   'x = _("in %s") % s\n'
                   'y = _c("jukebox field", "By")      # i18n: the artist or composer\n'
                   'z = _("Plain")\n'
                   'w = (_("Change"), _("Turn on/off"))    # i18n: only the first string on the line\n', encoding="utf-8")
    monkeypatch.setattr(tool, "sources", lambda: [str(src)])
    notes = {}
    found, _ = tool.extract(notes)
    assert notes == {(None, "in %s", None): ["a fragment: the system name comes before it"],
                     ("jukebox field", "By", None): ["the artist or composer"],
                     (None, "Change", None): ["only the first string on the line"]}
    pot = str(tmp_path / "x.pot")
    tool.write_po(pot, None, found, notes=notes)
    text = open(pot, encoding="utf-8").read()
    assert "#. the artist or composer\n#: " in text
    assert tool.read_po(pot)[2][("jukebox field", "By", None)] == []      # (not kept as a translator's own comment)


def _dummy(token):
    """A value a placeholder takes: a number for %d/%f and {x:,}, text otherwise."""
    if token.startswith("%"):
        return 1.5 if token[-1] in "fg" else 3 if token[-1] in "dixX" else "x"
    return 3 if ":" in token else "x"


def test_every_translation_with_named_values_formats_in_every_language():
    """Format each catalog entry whose msgid names its values with dummy values for those names, in
    every language and every plural form: a KeyError or TypeError here would be one on screen."""
    notes = {}
    found, _ = tool.extract(notes)
    tried = 0
    for lang in tool.languages():
        _, entries, _ = tool.read_po(tool.po_path(lang))
        for key in found:
            for msgid in [s for s in key[1:] if s]:
                extra = tool.offered(" ".join(notes.get(key, [])))       # names the code passes and the note offers
                pct = tool.placeholders(msgid)[1] + sorted(p for p in extra if p.startswith("%"))
                fields = [b for b in tool.placeholders(msgid)[2] if tool._field(b) and not tool.BUTTON.fullmatch(b)] + \
                    sorted(b for b in extra if b.startswith("{"))
                if not pct and not fields:
                    continue
                for text in [msgid] + [t for t in entries.get(key) or [] if t]:
                    try:
                        if pct:
                            text % {re.search(r"\((\w+)\)", p).group(1): _dummy(p) for p in pct}
                        else:
                            text.format(**{tool._field(b): _dummy(b) for b in fields})
                    except (KeyError, TypeError, ValueError, IndexError) as e:
                        raise AssertionError("%s: %r: %r" % (lang, text, e))
                    tried += 1
    assert tried > 2000


def test_a_number_with_decimals_takes_the_languages_mark(tmp_path, monkeypatch):
    monkeypatch.delenv("ROMM_BROWSER_LANG", raising=False)
    assert rommlib.num(1.25, 1) == "1.2" and rommlib.num(3, 2) == "3.00"
    d = tmp_path / "locale" / "de" / "LC_MESSAGES"
    d.mkdir(parents=True)
    (d / (tool.DOMAIN + ".mo")).write_bytes(tool.mo_bytes("de", {("decimal mark", ".", None): [","]}))
    monkeypatch.setattr(rommlib._i18n, "locale_dir", lambda: str(tmp_path / "locale"))
    rommlib.set_language("de")
    assert rommlib.num(1.5, 1) == "1,5" and rommlib.num(12, 0) == "12"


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
