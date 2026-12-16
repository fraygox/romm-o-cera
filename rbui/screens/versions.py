"""RomM's other versions of a game (rom hacks, translations, revisions, regions): the line that names them
on its page and in a list's panel, and the menu that goes to one."""
import rommlib
from rommlib import human_size, tr as _, trn as _n
from rbui import theme
from rbui.draw import measure
from rbui.modals import ActionMenu

NAMED = 6                   # the line has room for a few names at most; the rest is a number


def also(app, rom):
    """(the first few other versions' names, how many there are). Those in the game's own folder are known once
    its detail record is here. Kept per record: both are asked for every frame."""
    d = app.details.get(rom["id"])
    kept = app.also.get(rom["id"])
    if kept is None or kept[0] is not d:
        if len(app.also) > 400:
            app.also.clear()
        kept = app.also[rom["id"]] = (d, rommlib.version_names(dict(rom, **(d or {})), NAMED))
    return kept[1]


def also_line(font, names, n, room):
    """"Also: French v1.2, Hard Mode", with as many names as fit room and the rest counted; "" without versions."""
    for k in range(len(names), 0, -1):
        shown = ", ".join(names[:k])
        s = _n("Also: {names} and {n:,} more", "Also: {names} and {n:,} more", n - k).format(names=shown, n=n - k) \
            if n > k else _("Also: {names}").format(names=shown)
        if measure(font, s) <= room:
            return s
    return _n("{:,} other version", "{:,} other versions", n).format(n) if n else ""


def versions_entry(app, rom, pick):
    """The Actions entry that opens the versions menu, as [entry]; [] when there's only this one."""
    n = also(app, rom)[1]
    return [(_("Other versions"), _n("{:,} more in RomM: regions, hacks, translations",
                                     "{:,} more in RomM: regions, hacks, translations", n).format(n),
             lambda: open_versions(app, rom, pick))] if n else []


def open_versions(app, rom, pick, on_page=False):
    """Ask RomM for the versions, then list them over the screen: A runs pick(its record). on_page: rom is the one
    the screen shows, which its row says. Nothing opens over another screen or game than it was asked on."""
    rom = dict(rom, **(app.details.get(rom["id"]) or {}))
    screen = app.stack[-1]
    was = screen.nav_key() if on_page else None

    def got(roms):
        if app.stack[-1] is not screen or app.modal or (on_page and screen.nav_key() != was):
            return
        rows = []
        for r, name in rommlib.version_rows(rom, roms):
            me = on_page and r["id"] == rom["id"]
            about = [rommlib.version_kind(r) or "/".join(r.get("regions") or []), human_size(rommlib.game_bytes(r)),
                     _("on this page") if me else ""]
            rows.append((name, ", ".join(x for x in about if x), None if me else lambda r=r: pick(r),
                         _("On this box") if app.rom_status(r)[0] == "installed" else None))
        if any(r[2] for r in rows):
            app.modal = ActionMenu(app, _("Versions of %s") % (rom.get("name") or rom.get("fs_name_no_ext")), rows)
        else:
            app.toast(_("RomM has no other version of it now"), theme.AMBER)
    app.bg(lambda: app.api.versions(rom), got)
