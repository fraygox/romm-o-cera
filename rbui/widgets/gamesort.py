"""The orders a list of games can be in: every field RomM's own library sorts by, each both ways.

A list RomM pages is ordered by RomM (Field.romm is its order_by); one held in memory is ordered here by
ordered(), by the same values and with the same rule: a game without a value goes last, whichever way.
SortMenu is the chooser X › View › Sort by opens; value_words() is what the List look's column says of a
game while the list is in an order its rows don't show otherwise."""
from collections import namedtuple

import rommlib
from rommlib import tr as _, trv as _v, N_
from rbui.draw import rom_name
from rbui.modals import ActionMenu
from rbui.widgets.hero import day, rom_year

Order = namedtuple("Order", "field desc")
# key; its name; RomM's order_by; the way it starts in (True: descending); what ascending and descending are called
Field = namedtuple("Field", "key label romm desc ways")

A_Z = (N_("A to Z"), N_("Z to A"))
BY_DATE = (N_("Oldest first"), N_("Newest first"))
FIELDS = {f.key: f for f in (
    Field("name", N_("Name"), "name", False, A_Z),
    # i18n: the order RomM keeps its platforms in (the one they were added in), and that order backwards
    Field("platform", N_("Platform"), "platform_id", False, (N_("RomM's order"), N_("Reversed"))),
    Field("released", N_("Release date"), "first_release_date", False, BY_DATE),
    Field("rating", N_("Rating"), "average_rating", True, (N_("Lowest first"), N_("Highest first"))),
    # i18n: how long a game's main story takes to finish (from HowLongToBeat)
    Field("length", N_("Time to beat"), "hltb_main_story", False, (N_("Shortest first"), N_("Longest first"))),
    Field("played", N_("Last played"), "last_played", True, (N_("Longest ago first"), N_("Most recent first"))),
    Field("size", N_("Size"), "fs_size_bytes", True, (N_("Smallest first"), N_("Biggest first"))),
    # i18n: when RomM first had the game
    Field("added", N_("Added to RomM"), "created_at", True, BY_DATE),
    # i18n: when RomM last changed what it knows about the game
    Field("updated", N_("Updated in RomM"), "updated_at", True, BY_DATE),
    Field("file", N_("File name"), "fs_name", False, A_Z))}
# orders that are the list's own, with no other way: a search's, and a fixed list's (More like this...)
# i18n: search results in the order they fit what was typed
OWN = {"best": N_("Best match"),
       # i18n: the order the list came in
       "listed": N_("As listed")}
LEXICAL = ("name", "file")                       # orders the letter rail and L2/R2 work in
SAID = ("released", "length", "played", "added", "updated")     # orders value_words() has words for
# what a kept record needs beside rommlib.BULK_FIELDS to be ordered and to say why it's there
KEEP = ("name_sort_key", "created_at", "updated_at", "hltb_metadata", "rom_user")


def start(key):
    """The order picking a field begins with."""
    return Order(key, FIELDS[key].desc if key in FIELDS else False)


def label(key):
    return _v(FIELDS[key].label if key in FIELDS else OWN[key])


def way(order):
    """The order's direction in words; "" for a list's own order."""
    return _v(FIELDS[order.field].ways[1 if order.desc else 0]) if order.field in FIELDS else ""


def words(order):
    """An order as the note beside the tabs says it: "Size · Biggest first"."""
    return " · ".join(filter(None, (label(order.field), way(order))))


def asked(order):
    """Api.roms()'s order_by and order_dir for an order RomM makes; {} for a search's own."""
    if order.field not in FIELDS:
        return {}
    return {"order_by": FIELDS[order.field].romm, "order_dir": "desc" if order.desc else "asc"}


def sort_name(rom):
    """The name RomM sorts by (without "The"...)."""
    return (rom.get("name_sort_key") or rom_name(rom) or "").lower()


def lexical(rom, key):
    """The words a lexical order goes by (the letter rail's too)."""
    return (rom.get("fs_name") or "").lower() if key == "file" else sort_name(rom)


def beat_seconds(rom):
    secs = (rom.get("hltb_metadata") or {}).get("main_story")
    return secs if isinstance(secs, (int, float)) and secs > 0 else None


def value(rom, key):
    """What a game is ordered by; None when RomM has nothing for it."""
    if key in LEXICAL:
        return lexical(rom, key) or None
    if key in ("released", "rating"):
        return (rom.get("metadatum") or {}).get("first_release_date" if key == "released" else "average_rating")
    if key == "length":
        return beat_seconds(rom)
    if key == "played":
        return rommlib.utc_seconds((rom.get("rom_user") or {}).get("last_played"))
    if key in ("added", "updated"):
        return rommlib.utc_seconds(rom.get("created_at" if key == "added" else "updated_at"))
    return rom.get("platform_id" if key == "platform" else "fs_size_bytes")


def ordered(roms, order):
    """A held list's games in an order (as they came, for the list's own): ties by name, no value last."""
    if order.field not in FIELDS:
        return list(roms)
    known, unknown = [], []
    for r in sorted(roms, key=sort_name):
        v = value(r, order.field)
        (unknown if v is None else known).append((v, r))
    known.sort(key=lambda x: x[0], reverse=order.desc)         # (stable: ties stay by name)
    return [r for _val, r in known + unknown]


def value_words(rom, key):
    """The value a row shows while its list is in this order (SAID: the rest a row shows anyway, its
    name, size and rating); "" when RomM doesn't have it."""
    if key == "released":
        return rom_year(rom)
    if key in ("added", "updated", "played"):
        return day(value(rom, key))
    secs = beat_seconds(rom) if key == "length" else None
    if secs is None:
        return ""
    mins = max(1, round(secs / 60))
    if mins < 60:
        return _("%d min") % mins
    if mins >= 600 or not mins % 60:
        return _("%d h") % round(mins / 60)
    return _("%(hours)d h %(minutes)d min") % {"hours": mins // 60, "minutes": mins % 60}


class SortMenu(ActionMenu):
    """Sort by: the fields, the one in use marked with its way and focused. pick(order) with the one chosen."""

    def __init__(self, app, keys, order, pick):
        super().__init__(app, _("Sort by"), [
            (label(k), "", lambda k=k: pick(order if k == order.field else start(k)),
             (way(order) or _("In use")) if k == order.field else "") for k in keys])
        self.sel = keys.index(order.field) if order.field in keys else 0


class Sorted:
    """The mix-in for a screen whose games can be put in another order. The screen sets order and
    own_order (the one it opens in) and does the ordering in reorder()."""
    order = own_order = Order("name", False)

    def sort_keys(self):
        """The fields offered, the list's own order first when it's no field."""
        own = [self.own_order.field] if self.own_order.field in OWN else []
        return own + [k for k in FIELDS if (k != "rating" or self.app.cfg.get("ratings", True))
                      and (k != "platform" or self.many_platforms())]

    def many_platforms(self):
        return True

    def reorder(self):
        """The order changed: put the list in it."""

    def set_order(self, order):
        if order != self.order:
            self.order = order
            self.reorder()

    def arranged(self, roms):
        """Games held here, which came in the list's own order, in the one chosen."""
        return roms if self.order == self.own_order else ordered(roms, self.order)

    def sort_controls(self):
        """The X menu's rows: Sort by opens the fields, Order turns the one in use around in place."""
        def ask():
            self.app.modal = SortMenu(self.app, self.sort_keys(), self.order, self.set_order)
        rows = [(_("Sort by"), "", ask, label(self.order.field), "pick")]
        if self.order.field in FIELDS:
            rows.append((_("Order"), "", lambda d=1: self.set_order(self.order._replace(desc=not self.order.desc)),
                         way(self.order), "choice"))
        return rows

    def sort_note(self, short=False):
        """The order in words while it isn't the list's own, else "". short: its way alone."""
        if self.order == self.own_order:
            return ""
        return way(self.order) or label(self.order.field) if short else words(self.order)

    def sorted_col(self, rom, col, beside=False):
        """The List look's column: what the list is ordered by in place of col (beside: after it)."""
        if self.order.field not in SAID:
            return col
        said = value_words(rom, self.order.field)
        return " · ".join(filter(None, (col, said))) if beside else said
