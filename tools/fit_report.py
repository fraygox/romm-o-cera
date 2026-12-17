#!/usr/bin/env python3
"""What translators should shorten: the fit check's findings (tools/shots.py with
ROMM_BROWSER_FIT=1 writes OUT/fit.json) turned into one list.

  python3 tools/fit_report.py OUT.json DIR [DIR ...]

Each DIR is a shots.py output folder of one language. Text cut ("cut"), left off the hint bar
("dropped"), drawn past its edge ("wide") or over other text ("overlap") is listed once per
(language, string) with its English, its translation, the scene, the kind of place, the room it
had and the width it needs. A focusable row's line cut while unfocused ("slides") is left out:
it slides when focused. Needs only Python."""
import json
import os
import re
import sys

# the widget the text went through, or where it's drawn (file function) -> the kind of place it is
BY_WIDGET = [
    ("layout.list_head", "a list's header line, its note at the right of the title"),
    ("modals.dialog_choice", "a dialog's choice"),
    ("keyboard.draw", "an on-screen keyboard key"),
    ("chips.", "a pill or chip"),
    ("layout.legend", "a line of a panel's key"),
    ("layout.foot", "a panel's footer line"),
]
BY_PLACE = [
    ("bios.py draw", "the BIOS screen's line of counts above its list"),
    ("app.py draw", "the top bar's path of screen names (breadcrumbs)"),
    ("box.py head", "an On this box panel's title line, its note at the right"),
    ("box.py panel_conv", "a conversion's state at the right of its line"),
    ("modals.py _table", "a column heading of a dialog's table"),
    ("themes.py", "a theme card or badge"),
]
PLACEHOLDER = re.compile(r"%\(\w+\)[-#0 +]*\d*(?:\.\d+)?[sdif]|%[-#0 +]*\d*(?:\.\d+)?[sdif]|\{[^{}]*\}")


def place(n):
    if n["kind"] == "dropped":
        return "the hint bar (a hint left off for want of room)"
    via, where = n.get("via") or "", re.sub(r":\d+", "", n["where"])
    for k, v in BY_WIDGET:
        if k in via:
            return v
    for k, v in BY_PLACE:
        if k in where:
            return v
    return (where + " " + via).strip()


def template_of(drawn, sources):
    """The translation (and its English, context) that drawn text was made from: the string
    itself, or the one whose placeholders, filled in, give it."""
    if drawn in sources:
        return drawn, sources[drawn]
    best = None
    for tr, src in sources.items():
        if not PLACEHOLDER.search(tr):
            continue
        parts = PLACEHOLDER.split(tr)
        if sum(len(p) for p in parts) < 3:
            continue
        rx = "".join(re.escape(p) + ("(.+?)" if i + 1 < len(parts) else "") for i, p in enumerate(parts))
        if re.fullmatch(rx, drawn, re.S):
            lit = sum(len(p) for p in parts)
            if best is None or lit > best[0]:
                best = (lit, tr, src)
    return (best[1], best[2]) if best else (None, None)


def main(out, dirs):
    rows, seen = [], {}
    for d in dirs:
        with open(os.path.join(d, "fit.json"), encoding="utf-8") as f:
            data = json.load(f)
        lang, sources = data["lang"], {k: tuple(v) for k, v in data["sources"].items()}
        for n in data["found"]:
            if n["kind"] == "slides":
                continue
            tr, src = template_of(n["text"], sources)
            key = (lang, tr or n["text"])
            if key in seen:
                continue
            need, room = n.get("need"), n.get("room")
            hint = None
            if room and need and n["kind"] in ("cut", "dropped"):
                hint = max(1, int(len(n["text"]) * room / need))
            seen[key] = True
            rows.append({"lang": lang, "en": src[0] if src else None, "context": src[1] if src else None,
                         "now": tr or n["text"], "drawn": n["text"], "kind": n["kind"], "scene": n["scene"],
                         "where": place(n), "code": n["where"],
                         "room_px": None if room is None else round(room),
                         "needs_px": None if need is None else round(need),
                         "max_chars_hint": hint, "scale": data.get("scale")}
                        | ({"over": n["other"]} if n.get("other") else {}))
    rows.sort(key=lambda r: (r["lang"], r["where"], r["now"]))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print("%d strings too long for their place: %s" % (len(rows), out))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
