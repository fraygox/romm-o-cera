"""Documentation (QR code) and Credits."""
import pygame
import rommlib
from rommlib import tr as _, trn as _n, trv as _v, N_
from rbui import theme
from rbui.theme import S, SR
from rbui.draw import fit_line, leading, rect_px, scroll_text
from rbui.screens.base import ListScreen, Screen
from rbui.widgets.rows import lead_help
from rbui.widgets.toolpage import CONTENT, head, row as list_row, ROW_GAP, ROWS_TOP, Side, split


# (name, what it is, license, where it's from, a note). What it is, the license and the note are marked
# here and shown through credit_text(), which fills in the {fields} of CREDIT_FIELDS.
CREDITS = [
    ("RomM-o-Cera", N_("by fraygox"), "GPL-3.0-or-later", "github.com/fraygox/romm-o-cera",
     N_("This app. Its license is LICENSE in the app folder.")),
    ("Rubik", N_("the font, © The Rubik Project Authors (design: Hubert & Fischer)"), "SIL Open Font License 1.1",
     "github.com/googlefonts/rubik", N_("Its license travels with it: fonts/OFL-Rubik.txt in the app folder.")),
    ("dolphin-tool", N_("from the Dolphin emulator, version {dolphin_version}"),
     "GPL-2.0-or-later", N_("dolphin-emu.org · source: github.com/dolphin-emu/dolphin (commit {dolphin_commit})"),
     N_("Optional download for GameCube and Wii to RVZ. Its source, COPYING and LICENSES/ are on the same release.")),
    ("extract-xiso", N_("by \u201cin\u201d and XboxDev (commit {xiso_commit})"),
     N_("BSD-style license"), "github.com/XboxDev/extract-xiso",
     N_("This product includes software developed by in <in@fishtank.com>. Optional download for Xbox 360 to .zar.")),
    ("ZArchive", N_("zarchive, by Exzap (commit {zarchive_commit})"), "MIT-0",
     "github.com/Exzap/ZArchive",
     N_("Optional download for Xbox 360 to .zar, and inside wuatool for Wii U's .wua (commit {wiiu_zarchive_commit}). "
        "Licenses and source are on the xbox360-tools and wiiu-tools releases.")),
    ("wuatool", N_("by fraygox, built on Cemu's disc code (Cemu commit {cemu_commit})"),
     "MPL-2.0", N_("cemu.info · source: github.com/cemu-project/Cemu"),
     N_("Optional download for Wii U to .wux and Decrypt Wii U discs, built with OpenSSL (Apache-2.0). Its source, "
        "licenses and the Cemu source it compiles are on the wiiu-tools release.")),
    ("zstd", N_("Zstandard, by Meta Platforms, linked into zarchive and wuatool"), "BSD-3-Clause",
     "github.com/facebook/zstd", N_("Also on Batocera, where 3DS to .zcci and Switch .nsz/.xcz for Eden use it.")),
    ("Orbis", N_("by Andrii Dmytrenko and videobitva, version {orbis_version}"),
     N_("MIT or Apache-2.0"), "github.com/Antti/orbis",
     N_("A separate project, not part of RomM-o-Cera: Unpack PS4 packages downloads it from its own GitHub page.")),
    ("chdman", N_("from MAME"), "BSD-3-Clause / GPL-2.0-or-later", "mamedev.org",
     N_("Part of Batocera; RomM-o-Cera runs it to make CHDs.")),
    ("RomM", N_("the game library server this app talks to"), "AGPL-3.0", "romm.app", ""),
    (N_("pygame and SDL"), N_("graphics, input and sound"), "LGPL-2.1 / zlib", "pygame.org · libsdl.org",
     N_("Part of Batocera.")),
    ("Requests", N_("HTTP for Python"), "Apache-2.0", "requests.readthedocs.io", N_("Part of Batocera.")),
    ("7-Zip", N_("for .7z and .rar downloads"), N_("LGPL-2.1 (+ unRAR restriction)"), "7-zip.org", N_("Part of Batocera.")),
    ("Batocera.linux", N_("the system, and EmulationStation's API"), N_("GPL and others"), "batocera.org", ""),
]
# the versions and commits the credits name (the tools' pins)
CREDIT_FIELDS = {
    "dolphin_version": rommlib.TOOL_DOLPHIN.pin["version"], "dolphin_commit": rommlib.TOOL_DOLPHIN.pin["commit"][:10],
    "xiso_commit": rommlib.TOOL_X360.pin["extract_xiso"][:7], "zarchive_commit": rommlib.TOOL_X360.pin["zarchive"][:7],
    "wiiu_zarchive_commit": rommlib.TOOL_WIIU.pin["zarchive"][:7], "cemu_commit": rommlib.TOOL_WIIU.pin["cemu"][:10],
    "orbis_version": rommlib.TOOL_ORBIS.pin["version"],
}


def credit_text(s):
    """A credit's text as shown: translated, its {fields} filled in."""
    return _v(s).format(**CREDIT_FIELDS) if s and "{" in s else _v(s)


def docs_qr(url=None):
    """The QR code of the documentation site (or another link: a release's notes), made once
    each; a link too long for a QR code gets the documentation site's."""
    url = url or rommlib.DOCS_URL
    if url not in _QR:
        try:
            _QR[url] = rommlib.qr_matrix(url)
        except ValueError:
            return docs_qr()
    return _QR[url]


_QR = {}


def draw_qr(c, matrix, rect):
    """A QR code, as large as fits in rect (logical), centred: whole physical
    pixels per module, dark on white with the 4-module quiet zone, whatever
    the theme (phones read dark on light best). Returns the physical rect."""
    n = len(matrix) + 8
    r = SR(rect)
    px = max(1, min(r.width, r.height) // n)
    box = pygame.Rect(0, 0, px * n, px * n)
    box.center = r.center
    key = (id(matrix), px)
    if key not in _QR_DRAWN:
        while len(_QR_DRAWN) >= 4:
            del _QR_DRAWN[next(iter(_QR_DRAWN))]
        _QR_DRAWN[key] = matrix, _qr_image(matrix, box.width, px)       # (the matrix: its id stays its own)
    c.blit(_QR_DRAWN[key][1], box.topleft)
    return box


_QR_DRAWN = {}      # (a matrix's id, pixels a module) -> (the matrix, its picture): hundreds of squares, drawn once


def _qr_image(matrix, side, px):
    img = pygame.Surface((side, side), pygame.SRCALPHA)
    rect_px(img, (255, 255, 255), img.get_rect(), radius=px)
    for y, row in enumerate(matrix):
        x = 0
        while x < len(row):                     # one rect per run of dark modules
            if not row[x]:
                x += 1
                continue
            x0 = x
            while x < len(row) and row[x]:
                x += 1
            img.fill((0, 0, 0), ((x0 + 4) * px, (y + 4) * px, (x - x0) * px, px))
    return img


class DocsScreen(Screen):
    """Settings, Documentation: the docs site's QR code, big enough to scan from the couch.
    With url/title/about: another link's (What's new's full release notes)."""
    ABOUT = N_("Installing, connecting to RomM, browsing and downloading, disc compression, PS3 games, "
               "every setting, the controls, and what to do when something goes wrong.")

    def __init__(self, app, url=None, title=N_("Documentation"), about=None, crumbs=(N_("Settings"), N_("Documentation"))):
        """title and crumbs: marked with N_() (translated as they're drawn); about: already translated."""
        super().__init__(app)
        self.url, self.title, self.about, self.path = url or rommlib.DOCS_URL, title, about, crumbs

    def crumbs(self):
        return [_v(s) for s in self.path]

    def hints(self):
        return [("B", _("Back"))]

    def draw(self, c):
        f = self.f
        qr = docs_qr(self.url)                      # the code: a square down the content's left, flush with M
        n = len(qr) + 8
        side = -(-(S(CONTENT.height) // n) * n // max(1, S(1)))      # whole modules, in logical units (rounded up)
        draw_qr(c, qr, pygame.Rect(CONTENT.left, CONTENT.top, side, side))
        x = CONTENT.left + side + 48
        w = CONTENT.right - x
        y = CONTENT.top + 2
        fit_line(c, _v(self.title), (x, y), theme.TEXT, w, (f.h1, f.h2), bg=theme.BG, slot="docs-title")
        y += f.h1.get_height() / theme.K + 5
        y = scroll_text(c, f.body, self.url.replace("https://", "").rstrip("/"), (x, y, w, 2 * leading(f.body, 28)),
                        theme.DIM, line_h=28, bg=theme.BG, slot="docs-url").bottom + 24
        y = scroll_text(c, f.body, _("Point your phone's camera at the code to open it."),
                        (x, y, w, 3 * leading(f.body, 28)), theme.TEXT, line_h=28, bg=theme.BG, slot="docs-point").bottom + 16
        lead_help(c, f, (x, y, w, CONTENT.bottom - y), self.about or _v(self.ABOUT), slot="docs-about")


class CreditsScreen(ListScreen):
    """Who made what RomM-o-Cera uses or downloads, and under which license: the list on the
    left, the focused one's license, where it's from and its note on the right."""
    ROWS, ROW_H = 9, 56

    def __init__(self, app):
        super().__init__(app)
        self.sel = self.scroll = 0

    def crumbs(self):
        return [_("Settings"), _("Credits and licenses")]

    def hints(self):
        return [("B", _("Back"))]      # (L/R still page; the bar keeps LB/RB for tabs)

    def listed(self):
        return CREDITS

    def tap_row(self, i):
        self.sel = i                 # nothing to open: a tap only selects

    def action(self, a):
        if not self.nav(a):
            super().action(a)

    def draw(self, c):
        shown = [tuple(credit_text(s) for s in cr) for cr in CREDITS]
        lst, pan = split()
        n = len(CREDITS)
        head(c, self.f, lst, _("Made with"), _n("{:,} project", "{:,} projects", n).format(n))
        for i, r, on in self.row_rects(ROWS_TOP, x=lst.left, w=lst.width, gap=ROW_GAP):
            name, what, lic = shown[i][:3]
            list_row(c, self.f, r, on, name, lic, slot="credit")      # (what it is: beside the list)
        name, what, lic, url, note = shown[self.sel]
        p = Side(c, self.f, pan, key=self.sel, slot="credit-panel")
        p.title(name)
        p.prose(what[:1].upper() + what[1:], lines=3)
        p.fact(_("License"), lic, theme.TEXT)
        p.prose(url, label=_("Where it's from"), lines=3)
        p.lead(note, lines=6)
