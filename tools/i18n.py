#!/usr/bin/env python3
"""The app's translations (GNU gettext): romm/i18n.py reads them, this makes and checks them.

  tools/i18n.py extract     the strings marked in the code -> locale/romm-o-cera.pot
  tools/i18n.py update      extract, then every locale/<lang>/LC_MESSAGES/romm-o-cera.po follows the
                            .pot (new strings added empty, ones no longer in the code dropped) and
                            its .mo is compiled
  tools/i18n.py compile     the .mo of every .po
  tools/i18n.py check       exits 1 when the .pot or a .mo is out of date, or a translation is
                            missing, or one doesn't keep its msgid's placeholders
  tools/i18n.py stats       how much of each language is translated
  tools/i18n.py export LANG DIR [N]     the strings as DIR/part-NN.json (N to a part) and DIR/keys.json
  tools/i18n.py import LANG FILE.json   put a list of {"n": number, "t": text, or a list with one text per
                                        plural form} from that DIR into the language's .po, compile it,
                                        and say what's wrong

Marked strings are calls with a literal: _("…") / tr("…"), _n("one", "many", n) / trn(…),
_c("context", "…") / trc(…), N_("…"). A comment "# i18n: …" on the lines right above a line, or at
its end, is about the first marked string that starts on that line, and goes to the translators (a "#." line in the .po, "note" in an
export). A string with two or more values must name them (%(game)s, {count:,}): a translation may
need them in another order, and unnamed ones can't move. No gettext tools are needed: this reads the code with
Python's ast and reads and writes .po and .mo itself (stdlib only, so it runs on the host)."""
import ast
import io
import json
import os
import re
import struct
import sys
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAIN = "romm-o-cera"
LOCALE = os.path.join(ROOT, "locale")
POT = os.path.join(LOCALE, DOMAIN + ".pot")
SINGLE, PLURAL, CONTEXT = {"_", "tr", "N_"}, {"_n", "trn"}, {"_c", "trc"}
# gettext's plural rules, per language (https://www.gnu.org/software/gettext/manual/html_node/Plural-forms.html)
PLURALS = {
    "fr": "nplurals=2; plural=(n > 1);", "pt_BR": "nplurals=2; plural=(n > 1);",
    "es": "nplurals=2; plural=(n != 1);", "de": "nplurals=2; plural=(n != 1);", "it": "nplurals=2; plural=(n != 1);",
    "ja": "nplurals=1; plural=0;", "zh_CN": "nplurals=1; plural=0;", "ko": "nplurals=1; plural=0;",
    "ru": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "pl": "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
}


def sources():
    out = [os.path.join(ROOT, f) for f in sorted(os.listdir(ROOT))
           if f == "rommlib.py" or f == "rommbrowser.pygame" or (f.startswith("rb_") and f.endswith(".py"))]
    for d in ("romm", "rbui", "rbui/screens", "rbui/widgets"):
        out += [os.path.join(ROOT, d, f) for f in sorted(os.listdir(os.path.join(ROOT, d))) if f.endswith(".py")]
    return [p for p in out if not p.endswith(os.path.join("romm", "i18n.py"))]      # (the functions themselves)


def _str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _notes_by_line(src):
    """{line: text} of the "# i18n: …" comments: a trailing one on its own line, and a block of
    comment lines above code on the line the code starts (continuation lines joined)."""
    trailing, own = {}, {}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            (own if not tok.line[:tok.start[1]].strip() else trailing)[tok.start[0]] = tok.string.lstrip("#").strip()
    above = {}
    lines = src.split("\n")
    for ln in sorted(own):
        if not own[ln].startswith("i18n:"):
            continue
        text, nxt = [own[ln][5:].strip()], ln + 1
        while nxt in own and not own[nxt].startswith("i18n:"):
            text.append(own[nxt])
            nxt += 1
        while nxt <= len(lines) and (nxt in own or not lines[nxt - 1].strip()):
            nxt += 1
        above[nxt] = (above[nxt] + " " if nxt in above else "") + " ".join(text)
    return {ln: t[5:].strip() for ln, t in trailing.items() if t.startswith("i18n:")}, above


def unnamed(s):
    """The values of a string that can't move in a translation: its %s/%d without a name, and its
    {} / {:,} fields."""
    return placeholders(s)[0] + [b for b in placeholders(s)[2] if _field(b) == ""]


def extract(notes=None):
    """{(context or None, msgid, plural or None): [files]} and what's wrong with a marked call
    ([(file, line, why)]): text that isn't a literal, or two or more values without names. The
    "# i18n:" comments go into notes ({key: [text]}) when it's given."""
    found, bad = {}, []
    for path in sources():
        rel = os.path.relpath(path, ROOT)
        with open(path, encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src, rel)
        trailing, above = _notes_by_line(src) if notes is not None else ({}, {})
        first = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
            if name not in SINGLE | PLURAL | CONTEXT:
                continue
            a = [_str(x) for x in node.args]
            if name in SINGLE:
                key = (None, a[0], None) if len(a) == 1 and a[0] is not None else None
            elif name in PLURAL:
                key = (None, a[0], a[1]) if len(a) == 3 and a[0] is not None and a[1] is not None else None
            else:
                key = (a[0], a[1], None) if len(a) == 2 and a[0] is not None and a[1] is not None else None
            if key is None:
                if name == "_" and not node.args:
                    continue                    # (a throwaway variable called as a function: not ours)
                bad.append((rel, node.lineno, "%s() needs literal text" % name))
            elif not key[1]:
                bad.append((rel, node.lineno, "%s() of an empty string" % name))
            else:
                if any(len(unnamed(s)) > 1 for s in key[1:] if s):
                    bad.append((rel, node.lineno, "%s() has two or more values without names: name them "
                                "(%%(game)s, {count:,}) so a translation can put them in its own order" % name))
                refs = found.setdefault(key, [])
                if rel not in refs:
                    refs.append(rel)
                if notes is not None:
                    first.setdefault(node.lineno, []).append((node.col_offset, key))
        for ln, calls in first.items():             # a note is about the first marked string on its line
            key = min(calls)[1]
            for t in (above.get(ln), trailing.get(ln)):
                if t and t not in notes.setdefault(key, []):
                    notes[key].append(t)
    return found, bad


# ---------------------------------------------------------------- .po / .pot

def _q(s):
    out = s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
    lines = out.split("\n")
    if len(lines) == 1:
        return '"%s"' % out
    return '""\n' + "\n".join('"%s"' % (ln + ("\\n" if i < len(lines) - 1 else "")) for i, ln in enumerate(lines)
                              if ln or i < len(lines) - 1)


def _unq(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def read_po(path):
    """(header text, {(context, msgid, plural): [msgstr, ...]}, {key: [comment lines]})."""
    entries, comments, header = {}, {}, ""
    cur, field, notes = {}, None, []

    def flush():
        nonlocal cur, notes, header
        if "msgid" in cur:
            strs = [cur.get("msgstr[%d]" % i, "") for i in range(8) if "msgstr[%d]" % i in cur] or [cur.get("msgstr", "")]
            if cur["msgid"] == "" and "msgctxt" not in cur:
                header = strs[0]
            else:
                key = (cur.get("msgctxt"), cur["msgid"], cur.get("msgid_plural"))
                entries[key] = strs
                comments[key] = [n for n in notes if n.startswith("# ") or n == "#"]
        cur, notes = {}, []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line.strip():
                flush()
                field = None
            elif line.startswith("#"):
                notes.append(line)
            elif line.startswith('"'):
                cur[field] += _unq(line[1:-1])
            else:
                m = re.match(r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[\d\])?) "(.*)"$', line)
                if not m:
                    raise ValueError("%s: can't read %r" % (path, line))
                field = m.group(1)
                cur[field] = _unq(m.group(2))
    flush()
    return header, entries, comments


def po_header(lang=None):
    h = ["Project-Id-Version: RomM-o-Cera", "Report-Msgid-Bugs-To: https://github.com/fraygox/romm-o-cera/issues",
         "MIME-Version: 1.0", "Content-Type: text/plain; charset=UTF-8", "Content-Transfer-Encoding: 8bit"]
    if lang:
        h += ["Language: " + lang, "Plural-Forms: " + PLURALS[lang]]
    return "\n".join(h) + "\n"


def nplurals(lang):
    return int(re.search(r"nplurals=(\d)", PLURALS[lang]).group(1))


def write_po(path, lang, found, old=None, old_comments=None, notes=None):
    """A .pot (lang None) or a .po with what `old` had of the strings in found, in a fixed order;
    notes ({key: [text]}) are the code's notes to translators."""
    old, old_comments, notes = old or {}, old_comments or {}, notes or {}
    out = ["# RomM-o-Cera's text%s. Made by tools/i18n.py: see docs/translating.md." % (" in " + lang if lang else ""),
           'msgid ""', "msgstr " + _q(po_header(lang)), ""]
    for key in sorted(found, key=lambda k: (found[k][0], k[1], k[0] or "", k[2] or "")):
        ctx, msgid, plural = key
        out += old_comments.get(key, [])
        out += ["#. " + t for t in notes.get(key, [])]
        out.append("#: " + " ".join(found[key]))
        if ctx:
            out.append("msgctxt " + _q(ctx))
        out.append("msgid " + _q(msgid))
        have = old.get(key) or []
        if plural:
            out.append("msgid_plural " + _q(plural))
            n = nplurals(lang) if lang else 2
            out += ["msgstr[%d] %s" % (i, _q(have[i] if i < len(have) else "")) for i in range(n)]
        else:
            out.append("msgstr " + _q(have[0] if have else ""))
        out.append("")
    text = "\n".join(out)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path) or open(path, encoding="utf-8").read() != text:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return True
    return False


def po_path(lang):
    return os.path.join(LOCALE, lang, "LC_MESSAGES", DOMAIN + ".po")


def languages():
    return sorted(d for d in os.listdir(LOCALE) if os.path.exists(po_path(d))) if os.path.isdir(LOCALE) else []


# ---------------------------------------------------------------- .mo

def mo_bytes(lang, entries):
    """The GNU .mo of a language's translated strings (untranslated ones are left out: English shows)."""
    cat = {"": po_header(lang)}
    for (ctx, msgid, plural), strs in entries.items():
        if not all(strs):
            continue
        k = (ctx + "\x04" if ctx else "") + msgid + ("\x00" + plural if plural else "")
        cat[k] = "\x00".join(strs)
    keys = sorted(cat, key=lambda k: k.encode("utf-8"))
    ids = [k.encode("utf-8") for k in keys]
    vals = [cat[k].encode("utf-8") for k in keys]
    n = len(keys)
    o_ids, o_vals = 28, 28 + 8 * n
    at = 28 + 16 * n
    id_tab, val_tab, blob = [], [], b""
    for b in ids:
        id_tab.append((len(b), at + len(blob)))
        blob += b + b"\x00"
    for b in vals:
        val_tab.append((len(b), at + len(blob)))
        blob += b + b"\x00"
    out = struct.pack("<7I", 0x950412de, 0, n, o_ids, o_vals, 0, 0)
    for ln, off in id_tab + val_tab:
        out += struct.pack("<2I", ln, off)
    return out + blob


def compile_all(write=True):
    """Compile every .po; returns the languages whose .mo was (or, write=False, would be) changed."""
    changed = []
    for lang in languages():
        _, entries, _ = read_po(po_path(lang))
        data = mo_bytes(lang, entries)
        mo = po_path(lang)[:-3] + ".mo"
        if not os.path.exists(mo) or open(mo, "rb").read() != data:
            changed.append(lang)
            if write:
                with open(mo, "wb") as f:
                    f.write(data)
    return changed


# ---------------------------------------------------------------- checks

PERCENT = re.compile(r"%(?:\([A-Za-z_]\w*\))?[-+#0]*\d*(?:\.\d+)?[sdfgixXr%]")     # (no space flag: "100% done")
BRACE = re.compile(r"\{[^{}]*\}")
BUTTON = re.compile(r"\{[A-Z][A-Z0-9]*(?: [A-Z][A-Z0-9]*)*\}")          # {A}, {START}, {L2 R2}: a button's picture


def _field(b):
    """The name of a {…} field ("" for {} and {:,})."""
    return re.split(r"[:!]", b[1:-1], maxsplit=1)[0]


def placeholders(s):
    """What a string's formatting takes: its unnamed %-specs in order, its named %-specs sorted
    (they can move), and its {…} fields (format fields and {A}-style button glyphs alike), sorted."""
    pct = [p for p in PERCENT.findall(s) if p != "%%"]
    named = sorted(p for p in pct if "(" in p)
    return [p for p in pct if "(" not in p], named, sorted(BRACE.findall(s))


def offered(note):
    """The named placeholders a "# i18n:" note offers besides the msgid's own ("Also given:
    %(h24)d, the hour from 0 to 23"): the code passes them, the English doesn't show them."""
    return set(p for p in PERCENT.findall(note or "") if "(" in p) | \
        {b for b in BRACE.findall(note or "") if _field(b) and not BUTTON.fullmatch(b)}


def _fits(t, want, extra=()):
    """Does a translation's placeholders (from placeholders()) do for the msgid's? Unnamed ones the
    same, in the same order; buttons the same; named ones (%(x)s, {x}) any of the msgid's or of
    extra (what its note offers), at least one when it has any: a language may leave one out, so
    "%(h12)d am", whose note offers %(h24)d, can be "%(h24)d:00"."""
    tp, tn, tb = t
    wp, wn, wb = want
    if tp != wp or [b for b in tb if BUTTON.fullmatch(b)] != [b for b in wb if BUTTON.fullmatch(b)]:
        return False
    if [b for b in tb if _field(b) == ""] != [b for b in wb if _field(b) == ""]:
        return False
    tnamed = set(tn) | {b for b in tb if _field(b) and not BUTTON.fullmatch(b)}
    wnamed = set(wn) | {b for b in wb if _field(b) and not BUTTON.fullmatch(b)}
    return tnamed <= wnamed | set(extra) and (bool(tnamed) or not wnamed)


def problems(lang, found, entries, notes=None):
    """[(msgid, what's wrong)] of a language's .po against the code's strings (notes: the code's
    notes to translators, {key: [text]}, for the names they offer)."""
    out, notes = [], notes or {}
    for key in found:
        strs = entries.get(key)
        if strs is None or not all(strs):
            out.append((key[1], "not translated"))
            continue
        want = [placeholders(key[1])] + ([placeholders(key[2])] if key[2] else [])
        if len(strs) != (nplurals(lang) if key[2] else 1):
            out.append((key[1], "needs %d plural forms, has %d" % (nplurals(lang) if key[2] else 1, len(strs))))
        for i, s in enumerate(strs):
            extra = offered(" ".join(notes.get(key, [])))
            if not any(_fits(placeholders(s), w, extra) for w in want):
                out.append((key[1], "placeholders differ: %r" % s))
            for edge in ("\n",):
                if key[1].endswith(edge) != s.endswith(edge) or key[1].startswith(edge) != s.startswith(edge):
                    out.append((key[1], "line break at an end differs: %r" % s))
            if key[1].startswith(" ") != s.startswith(" ") or key[1].endswith(" ") != s.endswith(" "):
                out.append((key[1], "space at an end differs: %r" % s))
    return out


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "check"
    notes = {}
    found, bad = extract(notes)
    for rel, line, why in bad:
        print("%s:%d: %s" % (rel, line, why))
    if cmd == "extract":
        print("%d strings%s" % (len(found), ", .pot written" if write_po(POT, None, found, notes=notes) else ""))
        return 1 if bad else 0
    if cmd == "update":
        write_po(POT, None, found, notes=notes)
        for lang in argv[2:] or languages() or sorted(PLURALS):
            old, comments = {}, {}
            if os.path.exists(po_path(lang)):
                _, old, comments = read_po(po_path(lang))
            write_po(po_path(lang), lang, found, old, comments, notes)
        print("%d strings; compiled: %s" % (len(found), ", ".join(compile_all()) or "nothing new"))
        return 1 if bad else 0
    if cmd == "compile":
        print("compiled: %s" % (", ".join(compile_all()) or "nothing new"))
        return 0
    if cmd == "stats":
        for lang in languages():
            _, entries, _ = read_po(po_path(lang))
            done = sum(1 for k in found if entries.get(k) and all(entries[k]))
            print("%-6s %5d / %d" % (lang, done, len(found)))
        return 0
    if cmd in ("export", "import"):                  # a language's strings as JSON, for translating in parts
        lang, path = argv[2], argv[3]
        _, entries, comments = read_po(po_path(lang))
        if cmd == "export":                          # FILE is a folder: keys.json and part-NN.json of `size` strings
            size = int(argv[4]) if len(argv) > 4 else 250
            order = sorted(found, key=lambda k: (found[k][0], k[1], k[0] or "", k[2] or ""))
            os.makedirs(path, exist_ok=True)
            with open(os.path.join(path, "keys.json"), "w", encoding="utf-8") as f:
                json.dump([list(k) for k in order], f, ensure_ascii=False)
            rows = [dict([("n", i), ("where", found[k][0])] + ([("context", k[0])] if k[0] else [])
                         + [("en", k[1])] + ([("en_plural", k[2])] if k[2] else [])
                         + ([("note", " ".join(notes[k]))] if notes.get(k) else []))
                    for i, k in enumerate(order)]
            for part in range(0, len(rows), size):
                with open(os.path.join(path, "part-%02d.json" % (part // size + 1)), "w", encoding="utf-8") as f:
                    json.dump(rows[part:part + size], f, ensure_ascii=False, indent=0)
            print("%d strings -> %s, %d parts" % (len(rows), path, (len(rows) + size - 1) // size))
            return 0
        with open(os.path.join(os.path.dirname(os.path.abspath(path)), "keys.json"), encoding="utf-8") as f:
            order = [tuple(k) for k in json.load(f)]
        with open(path, encoding="utf-8") as f:      # [{"n": 12, "t": "…"} or {"n": 13, "t": ["one", "many"]}, …]
            rows = json.load(f)
        done = 0
        for row in rows:
            k = order[row["n"]]
            strs = row.get("t")
            strs = [strs] if isinstance(strs, str) else strs
            if k in found and strs and all(isinstance(x, str) and x for x in strs):
                entries[k] = strs
                done += 1
        write_po(po_path(lang), lang, found, entries, comments, notes)
        with open(po_path(lang)[:-3] + ".mo", "wb") as f:
            f.write(mo_bytes(lang, read_po(po_path(lang))[1]))
        bad_rows = problems(lang, found, read_po(po_path(lang))[1], notes)
        left = sum(1 for _, why in bad_rows if why == "not translated")
        for msgid, why in bad_rows:
            if why != "not translated":
                print("%r: %s" % (msgid[:70], why))
        print("%d of %d rows taken; %d strings still untranslated, %d with problems"
              % (done, len(rows), left, len(bad_rows) - left))
        return 0
    if cmd == "check":
        bad_n = len(bad)
        _, pot, _ = read_po(POT) if os.path.exists(POT) else ("", {}, {})
        if set(pot) != set(found):
            print("locale/%s.pot is out of date: run tools/i18n.py update" % DOMAIN)
            bad_n += 1
        for lang in languages():
            _, entries, _ = read_po(po_path(lang))
            if set(entries) != set(found):
                print("%s: the .po doesn't follow the .pot: run tools/i18n.py update" % lang)
                bad_n += 1
            for msgid, why in problems(lang, found, entries, notes):
                print("%s: %r: %s" % (lang, msgid[:70], why))
                bad_n += 1
        for lang in compile_all(write=False):
            print("%s: the .mo is out of date: run tools/i18n.py compile" % lang)
            bad_n += 1
        print("%d strings, %d languages, %d problems" % (len(found), len(languages()), bad_n))
        return 1 if bad_n else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
