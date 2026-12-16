"""The app's text in other languages: GNU gettext catalogs (locale/<language>/LC_MESSAGES/
romm-o-cera.mo, made from the .po beside it by tools/i18n.py), read with Python's own gettext.

English is the text in the code (the msgid), so with no language set, or one whose catalog is
missing or lacks a string, the English shows. Mark every string a person reads:

    tr("Queued")                                         a string
    tr("Queued %s") % name                               one with a value: the whole sentence, formatted after
    tr("%(game)s on %(system)s") % {"game": g, ...}      two or more values: named, so a language can reorder them
    trn("{:,} game", "{:,} games", n).format(n)          one that counts: both forms, never  "s" if n != 1
    trc("verb", "Open")                                  a short word that means two things: say which
    N_("Server address")                                 text made at import (a table, a default): only marks it;
    trv(setting.label)                                   ...and trv() translates it where it's shown

Logs (core.log) and config.json's keys and values stay English. load_config() sets the language
from config.json's "language", so every process (the app, the download and conversion workers)
speaks the same one."""
import gettext
import os

DOMAIN = "romm-o-cera"
# (code, its own name): the order Settings and Welcome list them in
LANGUAGES = (("en", "English"), ("fr", "Français"), ("es", "Español"), ("pt_BR", "Português (Brasil)"),
             ("de", "Deutsch"), ("it", "Italiano"), ("pl", "Polski"), ("ru", "Русский"),
             ("ja", "日本語"), ("zh_CN", "简体中文"), ("ko", "한국어"))
LANGUAGE_CODES = tuple(code for code, _ in LANGUAGES)
LANGUAGE_NAMES = dict(LANGUAGES)
AUDIT = chr(0x2063)        # the audit language "xx" starts every translated string with this (tools/i18n.py audit)

_lang = {"code": "en", "catalog": None, "gen": 0}
TRV_SEEN = set()
# The fit check (ROMM_BROWSER_FIT=1, tools/shots.py): every translated string starts with AUDIT
# too, so drawing can tell the app's own text from RomM's, and FIT_SRC maps it back to its English
# (translation -> (msgid, context)). Off in normal use.
FIT_CHECK = {"on": os.environ.get("ROMM_BROWSER_FIT") == "1"}
FIT_SRC = {}           # in the audit language: every value trv() was given (tools/shots.py lists those no N_() marks)


def locale_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "locale")


def set_language(code):
    """Speak this language from now on ("en", an unknown code or a missing catalog: English).
    Returns the code in use."""
    forced = os.environ.get("ROMM_BROWSER_LANG")
    code = forced or code
    if code == _lang["code"]:
        return code
    catalog = None
    if code in LANGUAGE_CODES and code != "en":
        try:
            with open(os.path.join(locale_dir(), code, "LC_MESSAGES", DOMAIN + ".mo"), "rb") as f:
                catalog = gettext.GNUTranslations(f)
        except (OSError, ValueError, UnicodeError, EOFError):
            catalog = None
    if catalog is None and code != "xx":
        code = "en"
    _lang.update(code=code, catalog=catalog, gen=_lang["gen"] + 1)
    return code


def language():
    return _lang["code"]


def language_gen():
    """Goes up each time the language changes: what's cached by its text can tell."""
    return _lang["gen"]


def _fit_mark(out, msgid, context=None):
    """The fit check's mark on a translated string (see FIT_CHECK)."""
    FIT_SRC.setdefault(out, (msgid, context))
    return AUDIT + out


def tr(s):
    c = _lang["catalog"]
    if c is not None:
        out = c.gettext(s)
        return _fit_mark(out, s) if FIT_CHECK["on"] else out
    return AUDIT + s if _lang["code"] == "xx" else _fit_mark(s, s) if FIT_CHECK["on"] else s


def trn(one, many, n):
    c = _lang["catalog"]
    if c is not None:
        out = c.ngettext(one, many, n)
        return _fit_mark(out, one) if FIT_CHECK["on"] else out
    s = one if n == 1 else many
    return AUDIT + s if _lang["code"] == "xx" else _fit_mark(s, one) if FIT_CHECK["on"] else s


def trc(context, s):
    c = _lang["catalog"]
    if c is not None:
        out = c.pgettext(context, s)
        return _fit_mark(out, s, context) if FIT_CHECK["on"] else out
    return AUDIT + s if _lang["code"] == "xx" else _fit_mark(s, s, context) if FIT_CHECK["on"] else s


def N_(s):
    return s


def trv(s):
    """tr() of text that isn't a literal here: something marked with N_() where it was made (a
    setting's label, a table's entry). tools/i18n.py reads tr()'s literals and skips this."""
    if s and _lang["code"] == "xx":
        TRV_SEEN.add(s)
    return tr(s) if s else s
