# Translating RomM-o-Cera

The app speaks English, French, Spanish, Brazilian Portuguese, German,
Italian, Polish, Russian, Japanese, Simplified Chinese and Korean. You pick
the language on the first-run Welcome, and later in **Settings → Appearance →
Language**. Game names, descriptions and platform names come from RomM as
they are; only the app's own text is translated. A string a language doesn't
have yet shows in English.

Fixes and new languages are welcome: open an issue or a pull request.

## Where the text is

The translations are standard GNU gettext catalogs:

| File | What it is |
|---|---|
| `locale/romm-o-cera.pot` | every string of the app, made from the code |
| `locale/<language>/LC_MESSAGES/romm-o-cera.po` | one language: edit this, by hand or with Poedit, Weblate, Lokalise… |
| `locale/<language>/LC_MESSAGES/romm-o-cera.mo` | the compiled catalog the app reads |

`tools/i18n.py` keeps them in step. It needs only Python:

```sh
python3 tools/i18n.py update     # after the code's text changed: refresh the .pot, every .po and .mo
python3 tools/i18n.py compile    # after editing a .po
python3 tools/i18n.py check      # what the tests run: nothing missing, placeholders kept, .mo fresh
python3 tools/i18n.py stats      # how much of each language is done
```

## Rules for a translation

- Keep every placeholder exactly as it is: `%s`, `%d`, `{:,}`, `{0}`,
  `{name}`. `%s` and `%d` must stay in the same order; the ones in braces can
  move.
- `{A}`, `{B}`, `{X}`, `{Y}`, `{L}`, `{R}`, `{START}`… are the controller's
  buttons, drawn as pictures. Keep them as they are.
- Leave **RomM**, **RomM-o-Cera**, **Batocera**, **EmulationStation**,
  system and emulator names, file names, folders (`roms/psx`) and file
  formats (CHD, RVZ) untranslated.
- The text is read on a TV from the couch: prefer the short everyday word.
  Many strings sit on one line of a list or a button; a translation much
  longer than the English is cut with "…" or scrolls.
- Use the words players of your language actually use for emulation
  (what Batocera, EmulationStation and RetroArch call things in it).
- Address the player the way console menus do in your language, and keep it
  the same everywhere.
- Same English, same translation: the names of screens, settings and actions
  are repeated in sentences that point to them.

## Adding a language

1. Add its code and its own name to `LANGUAGES` in `romm/i18n.py`, and its
   plural rule to `PLURALS` in `tools/i18n.py`.
2. `python3 tools/i18n.py update <code>` makes its `.po`.
3. Translate, then `python3 tools/i18n.py check`.

Latin and Cyrillic text is drawn with the app's own font. Chinese, Japanese
and Korean use the fonts Batocera ships for EmulationStation. A script that
reads right to left isn't supported yet.

## Marking text in the code

Every string a person reads goes through `romm/i18n.py`. English is the text
in the code.

```python
from rommlib import tr as _, trn as _n, trc as _c, trv as _v, N_      # rbui/; romm/ modules use _i18n.tr(…)

_("Queued")                                        # a string
_("Queued %s") % name                              # a value: the whole sentence, formatted after
_n("{:,} game", "{:,} games", n).format(n)         # a count: both forms, never "s" if n != 1
_c("verb", "Open")                                 # a short word with two meanings: say which
N_("Server address")                               # made at import (a table, a default): only marks it
_v(setting.label)                                  # ...and this translates it where it's shown
```

- Translate whole sentences. Don't build one from pieces (`_("Queued") + " "
  + name`): word order differs between languages.
- Text made when a module is imported (a table of settings, a class
  attribute) is marked with `N_()` and passed through `_v()` where it's
  shown, because the language is only known later. `_()` takes only literal
  text (`tools/i18n.py` reads it from the code); `_v()` takes a value.
- Code never decides anything by comparing translated text. Keep the English
  (or better, a key) for the logic and translate at the moment of drawing.
- Log lines (`rommlib.log`), `config.json` and anything a program reads stay
  English.
- The download and conversion workers (`rb_dl.py`, `rb_finalize.py`,
  `rb_chd.py`, `rb_chd_plan.py`) get the functions with
  `getattr(rommlib, "tr", …)`: an older app still running after an update
  loads them, and has no `rommlib.tr`.
- `ROMM_BROWSER_LANG=<code>` forces a language (screenshots, tests).
  `ROMM_BROWSER_LANG=xx` is the audit language: `tools/shots.py` then lists
  every string that reached the screen without going through `tr()`.
