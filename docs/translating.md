# Translating RomM-o-Cera

The app speaks English, French, Spanish, Brazilian Portuguese, German,
Italian, Polish, Russian, Japanese, Simplified Chinese and Korean. You pick
the language on the first-run Welcome, and later in **Settings → Appearance →
Language**. Game names, descriptions and platform names come from RomM as
they are; only the app's own text is translated. A string a language doesn't
have yet shows in English.

The translations were written with machine help and have not been read
through by native speakers yet, so some will sound off. Fixes and new
languages are welcome: open an issue that quotes the text as the app shows it
and what it should say, or send a pull request.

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
python3 tools/i18n.py export de DIR [N]   # a language's strings as JSON parts (N to a part), to translate in pieces
python3 tools/i18n.py import de DIR/part-01.json   # put a translated part back into the .po, compile it, say what's wrong
```

## Rules for a translation

- Keep every placeholder exactly as it is: `%s`, `%d`, `%(game)s`,
  `{:,}`, `{count:,}`. A string has at most one without a name (`%s`, `{}`),
  so it can go wherever your sentence needs it. Named ones (`%(game)s`,
  `{count:,}`) can move freely; the name says what the value is. Never rename
  one or change its type (`%(count)d` stays `%(count)d`).
- A translation may leave out some of a string's named values, but must use
  at least one, and only names the English has or its note offers ("Also
  given: `%(h24)d`"). That is how one string serves both clocks: `%(h12)d am`
  gets `h12` (1 to 12) and `h24` (0 to 23), so a language that writes 24-hour
  time translates it as `%(h24)d:00` (or `%(h24)d h`), and `midnight` and
  `noon` as `0:00` and `12:00`.
- A note from the code (`#.` in the `.po`, `note` in an export) says what a
  value is or where a fragment goes.
- `{A}`, `{B}`, `{X}`, `{Y}`, `{L}`, `{R}`, `{START}`… are the controller's
  buttons, drawn as pictures. Keep them as they are.
- Names from RomM's own web page (**Profile**, **Client API Tokens**,
  **Pair device**, the statuses **Backlogged**, **Finished**, **Never
  Playing**…) are written the way RomM shows them in your language (its
  `frontend/src/locales/<language>/*.json`), so the player finds the same
  words there. Their notes say so.
- A number with decimals arrives already written with your language's decimal
  mark: translate the string `.` (context "decimal mark") as `,` if your
  language uses a comma.
- Leave **RomM**, **RomM-o-Cera**, **Batocera**, **EmulationStation**,
  system and emulator names, file names, folders (`roms/psx`) and file
  formats (CHD, RVZ) untranslated.
- The text is read on a TV from the couch: prefer the short everyday word.
  Most screens make room for a longer translation (a row slides, a title
  takes two lines), but a few places can't grow: a keyboard key, a big
  button, a list's header line. `ROMM_BROWSER_FIT=1 tools/shots.py` and
  `tools/fit_report.py` list the translations too long for those (see
  `docs/development.md`).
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
_("%(game)s on %(system)s") % {"game": g, "system": s}   # two or more values: each named
_("{done:,} of {total:,}").format(done=d, total=t)   # (the same with braces)
_n("{:,} game", "{:,} games", n).format(n)         # a count: both forms, never "s" if n != 1
_c("verb", "Open")                                 # a short word with two meanings: say which
N_("Server address")                               # made at import (a table, a default): only marks it
_v(setting.label)                                  # ...and this translates it where it's shown
```

- Two or more values in one string must be named (`%(game)s`, `{count:,}`):
  a language that needs them in another order can only move named ones.
  `tools/i18n.py` refuses a string with two or more unnamed ones.
- A string a translator can't understand alone (a fragment, a value that
  could be a size or a count, a name RomM shows) gets a note: a comment
  `# i18n: …` on the lines right above it, or at the end of its line. The
  note is about the first marked string that starts on that line, so give
  such a string a line of its own. A value the code passes but the English
  doesn't show is offered to translators in the note (`Also given:
  %(h24)d`), and the check then accepts it.
- A number with decimals on screen goes through `rommlib.num(x, digits)`,
  which writes the language's decimal mark. Logs and what a program reads
  keep `%.1f`.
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
