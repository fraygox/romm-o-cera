"""Wii U: a game's update and DLC, put where Cemu keeps installed titles.

Cemu (Batocera's Wii U emulator) keeps installed titles in its "mlc" storage, which Batocera sets
to saves/wiiu at every start: an update in usr/title/0005000e/<id>, DLC in usr/title/0005000c/<id>,
where <id> is the low half of the game's title id. Each is a folder holding the title decrypted:
code/ (app.xml, cos.xml and the programs), content/ and meta/ (meta.xml). Cemu looks through
usr/title each time it starts, takes every folder with an 8-digit hex name that holds those three
folders and readable code/app.xml, code/cos.xml and meta/meta.xml, and uses the update and DLC
whose title id goes with the game it starts, whatever file the game itself is (.wua, .wux, .wud,
.rpx). It has no command to install one without its window, so the app writes the folder itself,
as Cemu's own "Install game title, update or DLC" does: only code, content and meta.

RomM keeps a Wii U update or DLC as a folder (or a zip of one) in one of two forms:
- decrypted: code/, content/ and meta/ as above, copied as they are;
- packages (what the eShop served): title.tmd, title.tik and one NNNNNNNN.app per content, encrypted
  with the title's key, itself encrypted in the ticket with the Wii U common key. The first content
  is the file table (FST); the others hold the files, plain (one AES-CBC stream, checked against
  the hash in the TMD) or hashed (blocks of 0x10000 bytes: 0x400 of hashes, then 0xFC00 of data
  checked against its SHA-1). They're decrypted the way Cemu reads them (its FST.cpp).
The common key is never the app's: it's looked for among the owner's own keys (Cemu's keys.txt,
bios/wiiukeys, RomM's Wii U firmware: romm/wiiu.py), each tried against the title itself; with none
that opens it, the packages stay as they came and that is said.

What's in Cemu and whose it is: romm/extras.py (install_wiiu)."""
import hashlib
import os
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile

from . import core as _core, es as _es, wiiu as _wiiu, convert as _convert, i18n as _i18n

CEMU_EXE = "/usr/bin/cemu/cemu"
CEMU_GAME = "00050000"                  # the title id's high half of a game
CEMU_UPDATE, CEMU_DLC = "0005000e", "0005000c"     # ... of its update, and of its DLC
CEMU_FOLDERS = ("code", "content", "meta")         # what an installed title is, and all Cemu's installer copies
CEMU_WORK = ".installing"               # a title being written, beside its place (Cemu takes 8-digit names only)
CEMU_UNZIPPED = ".files"                # a fetched zip's files, beside it, while it's installed
CEMU_XML_MAX = 4 << 20
_CEMU_TITLE_RE = re.compile(r"[0-9a-f]{16}")
_CEMU_BLOCK, _CEMU_HASHES, _CEMU_DATA = 0x10000, 0x400, 0xFC00


_CEMU_ASKED = {"code": ("app.xml", "cos.xml"), "meta": ("meta.xml",)}      # the files Cemu asks of a title, by these very names


class CemuError(_core.RommError):
    """A Wii U update or DLC that can't be installed (what's wrong with it, or what stopped it)."""


class CemuTheirs(CemuError):
    """The title is in Cemu already and isn't the app's install: left as it is."""


class NoCommonKey(CemuError):
    """None of the owner's keys opens the title's packages."""


_CEMU_READY = {}          # es_systems.cfg in use -> ES has a Wii U system, read once


def cemu_ready():
    """True where the app installs a Wii U game's update and DLC: Cemu is on the box and ES has a
    Wii U system."""
    src = os.environ.get("ROMM_BROWSER_ES_SYSTEMS", "")
    if src not in _CEMU_READY:
        _CEMU_READY[src] = bool(_es.load_es_systems().get("wiiu"))
    return _CEMU_READY[src] and os.path.isfile(CEMU_EXE)


def cemu_mlc():
    """Cemu's storage on Batocera (its mlc_path, set to this at every start)."""
    return os.path.join(_core.SAVES_ROOT, "wiiu")


def cemu_titles():
    return os.path.join(cemu_mlc(), "usr", "title")


def cemu_title_dir(title):
    """Where Cemu keeps an installed title (its id: 16 hex digits, lower case)."""
    return os.path.join(cemu_titles(), title[:8], title[8:])


def cemu_running():
    """True while a Cemu is open on the box (a game, or its own window)."""
    try:
        pids = [n for n in os.listdir("/proc") if n.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open("/proc/%s/comm" % pid) as f:
                if f.read().strip().lower() == "cemu":
                    return True
        except OSError:
            pass
    return False


def cemu_busy():
    """Why a title can't be installed right now: "game" one runs, "es" ES can't say whether one
    does, "cemu" Cemu is open; "" when it can."""
    playing = _es.es_running_game()
    if playing is None:
        return "es"
    if playing:
        return "game"
    return "cemu" if cemu_running() else ""


# ---------------------------------------------------------- what a title folder is

def _cemu_named(folder, *names):
    """folder/<names...> matching each name whatever its case, None when there's none."""
    p = folder
    for want in names:
        try:
            got = next((n for n in sorted(os.listdir(p)) if n.lower() == want), None)
        except OSError:
            return None
        if got is None:
            return None
        p = os.path.join(p, got)
    return p


def _cemu_app_xml(path):
    """(title id, version) from a code/app.xml, read as Cemu reads it (both as hex), or None."""
    try:
        if os.path.getsize(path) > CEMU_XML_MAX:
            return None
        root = ET.parse(path).getroot()
        if root.tag != "app":
            return None
        title = "%016x" % int((root.findtext("title_id") or "").strip(), 16)
        return title, int((root.findtext("title_version") or "0").strip() or "0", 16) & 0xFFFF
    except (OSError, ValueError, ET.ParseError):
        return None


def _cemu_xml_ok(path, tag):
    """A code/cos.xml (tag "app") or meta/meta.xml ("menu") Cemu reads: the latter with a title id in it."""
    try:
        root = ET.parse(path).getroot() if os.path.getsize(path) <= CEMU_XML_MAX else None
        return root is not None and root.tag == tag and (tag != "menu" or int((root.findtext("title_id") or "").strip(), 16) != 0)
    except (OSError, ValueError, ET.ParseError):
        return False


def _cemu_tmd(data):
    """{"title", "version", "contents": [(content id, index, type, size, hash)]} of a title.tmd's bytes
    (Cemu's TMDFileHeaderWiiU), None when they aren't one."""
    if len(data) < 0xB04 or data[:4] != b"\x00\x01\x00\x04":
        return None
    count = int.from_bytes(data[0x1DE:0x1E0], "big")
    if not count or len(data) < 0xB04 + count * 0x30:
        return None
    contents = []
    for i in range(count):
        e = data[0xB04 + i * 0x30:0xB04 + (i + 1) * 0x30]
        contents.append((int.from_bytes(e[0:4], "big"), int.from_bytes(e[4:6], "big"), int.from_bytes(e[6:8], "big"),
                         int.from_bytes(e[8:16], "big"), e[16:48]))
    return {"title": data[0x18C:0x194].hex(), "version": int.from_bytes(data[0x1DC:0x1DE], "big"), "contents": contents}


def _cemu_read_tmd(path):
    try:
        with open(path, "rb") as f:
            return _cemu_tmd(f.read(1 << 20))
    except OSError:
        return None


def title_info(folder):
    """What a folder holds of a Wii U title: {"title": its id (16 hex digits, lower case), "version",
    "form": "files" (code, content, meta: decrypted) or "packages" (title.tmd and .app files)}.
    None when it's neither. A decrypted one only with what Cemu asks of an installed title: readable
    code/app.xml, code/cos.xml and meta/meta.xml (named in any case here, as the files RomM lists
    are taken: title_build writes them under the names Cemu looks for)."""
    app = _cemu_named(folder, "code", "app.xml")
    if app and os.path.isfile(app):
        got, cos, meta = _cemu_app_xml(app), _cemu_named(os.path.dirname(app), "cos.xml"), _cemu_named(folder, "meta", "meta.xml")
        if got and cos and meta and _cemu_xml_ok(cos, "app") and _cemu_xml_ok(meta, "menu"):
            return {"title": got[0], "version": got[1], "form": "files"}
        return None
    tmd = _cemu_named(folder, "title.tmd")
    got = _cemu_read_tmd(tmd) if tmd and os.path.isfile(tmd) else None
    return {"title": got["title"], "version": got["version"], "form": "packages"} if got else None


def title_roots(folder):
    """The folders in folder (itself too) that hold a title: one with code/app.xml or a title.tmd.
    Nothing is looked for inside one."""
    out = []
    for dp, dns, names in os.walk(folder):
        dns.sort()
        app = _cemu_named(dp, "code", "app.xml")
        if (app and os.path.isfile(app)) or any(n.lower() == "title.tmd" for n in names):
            out.append(dp)
            dns[:] = []
    return out


def title_size(folder, info):
    """Roughly the bytes the title takes once installed."""
    total = 0
    tops = [_cemu_named(folder, top) for top in CEMU_FOLDERS] if info["form"] == "files" else [folder]
    for top in tops:
        for dp, _, names in os.walk(top or os.path.join(folder, "none")):
            for n in names:
                if info["form"] == "files" or n.lower().endswith(".app"):
                    try:
                        total += os.path.getsize(os.path.join(dp, n))
                    except OSError:
                        pass
    return total


def _cemu_disc_title(path):
    """The game's title id from a .wud/.wux: the name of its game partition, in the partition table
    the disc's key opens. None with no key for it."""
    try:
        with open(path, "rb") as f:
            key = _wiiu.disc_key_for(f, _wiiu.wiiu_keys())
            if not key:
                return None
            table = _wiiu._aes_cbc_decrypt(key, b"\0" * 16, _wiiu._Disc(f).read(0x18000, 0x8000))
    except (OSError, ImportError, ValueError, _wiiu.WiiuError):
        return None
    if len(table) < 0x8000 or table[:4] != b"\xCC\xA6\xE6\x7B":
        return None
    for i in range(min(int.from_bytes(table[0x1C:0x20], "big"), 64)):
        name = table[0x800 + i * 0x80:0x800 + i * 0x80 + 0x1F].split(b"\0")[0].decode("ascii", "replace").lower()
        if name.startswith("gm") and _CEMU_TITLE_RE.fullmatch(name[2:18]) and name[2:10] == CEMU_GAME:
            return name[2:18]
    return None


def wiiu_game_title(paths):
    """The title id (16 hex digits, lower case) of the Wii U game in paths (its files and folders in
    roms/wiiu): a .wua's (the name of the game's folder in it), a .wud/.wux's (with its disc key), a
    game folder's (code/app.xml) or an eShop package's (title.tmd). None when it can't be told."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for dp, dns, names in os.walk(p):
                dns.sort()
                files += [os.path.join(dp, n) for n in sorted(names)
                          if n.lower().endswith((".wua",) + _wiiu.WIIU_DISC_EXTS) or n.lower() in ("app.xml", "title.tmd")]
        elif os.path.isfile(p):
            files.append(p)
    for f in files:
        low, title = f.lower(), None
        if low.endswith(".wua"):
            for name in sorted({k.split("/")[0] for k in _convert.zar_listing(f) or {}}):
                m = re.fullmatch(r"([0-9a-f]{16})_v\d+", name.lower())
                if m and m.group(1)[:8] == CEMU_GAME:
                    title = m.group(1)
                    break
        elif low.endswith(_wiiu.WIIU_DISC_EXTS):
            title = _cemu_disc_title(f)
        elif os.path.basename(low) == "app.xml" and os.path.basename(os.path.dirname(low)) == "code":
            title = (_cemu_app_xml(f) or (None,))[0]
        elif os.path.basename(low) == "title.tmd":
            title = (_cemu_read_tmd(f) or {}).get("title")
        if title and title[:8] == CEMU_GAME:
            return title
    return None


# ---------------------------------------------------------- a fetched zip of a title

def unzip_size(path):
    """The bytes a zip's files take unpacked. CemuError when it can't be read."""
    try:
        with zipfile.ZipFile(path) as z:
            return sum(i.file_size for i in z.infolist() if not i.is_dir())
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as e:
        raise CemuError(_i18n.tr("the zip is damaged (%s)") % e.__class__.__name__) from None


def unzip_title(path, dest, stop=None):
    """Unpack a fetched zip into the new folder dest: its files only (no link, nothing outside dest).
    stop(): called between pieces, raises to stop. CemuError when the zip is damaged."""
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                parts = [p for p in info.filename.replace("\\", "/").split("/") if p not in ("", ".")]
                if info.is_dir() or not parts or ".." in parts or "\0" in info.filename or (info.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                out = os.path.join(dest, *parts)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with z.open(info) as src, open(out, "wb") as dst:
                    while True:
                        if stop:
                            stop()
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        dst.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, ValueError) as e:
        raise CemuError(_i18n.tr("the zip is damaged (%s)") % e.__class__.__name__) from None


# ---------------------------------------------------------- packages (title.tmd, title.tik, .app)

class _CemuPackages:
    """An eShop title's packages, opened with the key among keys that fits: its file table read,
    every name in it checked. CemuError says why not."""

    def __init__(self, folder, keys):
        self.folder = folder
        tmd = _cemu_read_tmd(_cemu_named(folder, "title.tmd") or "")
        tik = _cemu_named(folder, "title.tik")
        if tmd is None:
            raise CemuError(_i18n.tr("can't read it (%s)") % "title.tmd")
        try:
            with open(tik or "", "rb") as f:
                ticket = f.read(0x2A4)
        except OSError:
            ticket = b""
        # (a ticket made for one console only has its key encrypted once more: not one this reads)
        if len(ticket) < 0x1E4 or ticket[0x1DC:0x1E4].hex() != tmd["title"] or any(ticket[0x1D8:0x1DC]):
            raise CemuError(_i18n.tr("can't read it (%s)") % "title.tik")
        self.by_index = {c[1]: c for c in tmd["contents"]}
        if 0 not in self.by_index or len(self.by_index) != len(tmd["contents"]) or self.by_index[0][2] & 2 \
                or not 0x20 <= self.by_index[0][3] <= 64 << 20:
            raise CemuError(_i18n.tr("can't read it (%s)") % "title.tmd")
        size = self.by_index[0][3]
        try:
            with open(self._app(0), "rb") as f:
                enc = f.read((size + 15) & ~15)
        except OSError as e:
            raise CemuError(_i18n.tr("can't read it (%s)") % (e.strerror or e)) from None
        if len(enc) < (size + 15) & ~15:
            raise CemuError(_i18n.tr("is cut short"))
        self.key = None
        iv = bytes.fromhex(tmd["title"]) + b"\0" * 8
        try:
            for k in keys:                        # the owner's keys, each tried on the title itself
                key = _wiiu._aes_cbc_decrypt(k, iv, ticket[0x1BF:0x1CF])
                if _wiiu._aes_cbc_decrypt(key, b"\0" * 16, enc[:16])[:4] == b"FST\0":
                    self.key = key
                    break
        except ImportError:
            raise CemuError(_i18n.tr("can't read it (%s)") % "cryptography") from None
        if self.key is None:
            raise NoCommonKey(_i18n.tr("no Wii U common key for it (Cemu's keys.txt in bios/cemu, or bios/wiiukeys)"))
        fst = _wiiu._aes_cbc_decrypt(self.key, b"\0" * 16, enc)[:size]
        self._hash(0, fst)
        self._read_fst(fst)

    def _app(self, index):
        cid = self.by_index[index][0]
        return _cemu_named(self.folder, "%08x.app" % cid) or os.path.join(self.folder, "%08x.app" % cid)

    def _hash(self, index, data=None, stop=None):
        """A plain content against the hash its TMD entry holds (data: its bytes, else read from its file)."""
        _, _, typ, size, want = self.by_index[index]
        h = hashlib.sha1() if typ & 0x2000 else hashlib.sha256()
        if data is not None:
            h.update(data)
        else:
            iv, left = bytes([index >> 8 & 0xFF, index & 0xFF]) + b"\0" * 14, size
            with open(self._app(index), "rb") as f:
                while left:
                    if stop:
                        stop()
                    enc = f.read(min(1 << 20, (left + 15) & ~15))
                    if len(enc) % 16 or not enc:
                        raise CemuError(_i18n.tr("is cut short"))
                    dec, iv = _wiiu._aes_cbc_decrypt(self.key, iv, enc), enc[-16:]
                    h.update(dec[:left])
                    left -= min(left, len(dec))
        if h.digest() != want[:h.digest_size]:
            raise CemuError(_i18n.tr("is damaged (block %d doesn't match its SHA-1)") % index)

    def _read_fst(self, fst):
        bad = CemuError(_i18n.tr("can't read it (%s)") % "FST")
        if len(fst) < 0x20:
            raise bad
        self.factor, count = int.from_bytes(fst[4:8], "big"), int.from_bytes(fst[8:12], "big")
        at = 0x20 + count * 0x20
        if count != len(self.by_index) or sorted(self.by_index) != list(range(count)) or len(fst) < at + 16 or not fst[at] & 1:
            raise bad
        self.hashed = [fst[0x20 + i * 0x20 + 0x14] == 2 for i in range(count)]
        # (the TMD and the file table must agree on which contents are hashed: each is read one way only)
        if any(fst[0x20 + i * 0x20 + 0x14] > 2 or self.hashed[i] != bool(self.by_index[i][2] & 2) for i in range(count)):
            raise bad
        total = int.from_bytes(fst[at + 8:at + 12], "big")
        names = at + total * 16
        if not total or names >= len(fst):
            raise bad
        self.files, self.dirs = [], []
        ends = [(total, [], False)]                   # (where the folder ends, its path, it's a link)
        for i in range(1, total):
            while i >= ends[-1][0]:
                ends.pop()
            e = fst[at + i * 16:at + i * 16 + 16]
            typ, a, b = e[0], int.from_bytes(e[4:8], "big"), int.from_bytes(e[8:12], "big")
            flags, cluster = int.from_bytes(e[12:14], "big"), int.from_bytes(e[14:16], "big")
            start = names + int.from_bytes(e[1:4], "big")
            end = fst.find(b"\0", start)
            try:
                name = fst[start:end].decode("utf-8") if start < len(fst) and end > start else ""
            except UnicodeDecodeError:
                raise bad from None
            if not name or name in (".", "..") or "/" in name or "\\" in name:
                raise bad
            path, link = ends[-1][1] + [name], ends[-1][2] or bool(typ & 0x80)
            if typ & 1:
                if b <= i or b > ends[-1][0]:
                    raise bad
                ends.append((b, path, link))
                if not link:
                    self.dirs.append(path)
            elif not link:                            # (a link is a file of the game's own: not in this title)
                # an offset counted in bytes where Cemu counts in the table's unit: not one this reads
                if cluster >= count or cluster == 0 or (flags & 4 and a):
                    raise bad
                self.files.append((path, a * self.factor, b, cluster))
        if not any(p[0] == "code" and p[-1] == "app.xml" and len(p) == 2 for p, _, _, _ in self.files):
            raise bad

    def extract(self, dest, stop=None):
        """Write the title's files, decrypted, under dest. Every plain content is checked against
        its hash first, every hashed block as it's read. Returns the folders it made."""
        for index in sorted({c for _, _, _, c in self.files if not self.hashed[c]}):
            self._hash(index, stop=stop)
        made = []
        for parts in self.dirs:
            os.makedirs(os.path.join(dest, *parts), exist_ok=True)
        for parts, offset, size, cluster in self.files:
            out = os.path.join(dest, *parts)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            try:
                with open(self._app(cluster), "rb") as f, open(out, "wb") as o:
                    (self._copy_hashed if self.hashed[cluster] else self._copy_plain)(f, cluster, offset, size, o, stop)
            except FileNotFoundError:
                raise CemuError(_i18n.tr("is cut short")) from None
            made.append(out)
        return made

    def _copy_plain(self, f, cluster, offset, size, out, stop):
        at, skip = offset & ~15, offset & 15
        if at:
            f.seek(at - 16)
            iv = f.read(16)
        else:
            iv = bytes([cluster >> 8 & 0xFF, cluster & 0xFF]) + b"\0" * 14
        while size:
            if stop:
                stop()
            enc = f.read(min(1 << 20, (skip + size + 15) & ~15))
            if len(enc) % 16 or not enc or len(iv) != 16:
                raise CemuError(_i18n.tr("is cut short"))
            dec, iv = _wiiu._aes_cbc_decrypt(self.key, iv, enc), enc[-16:]
            piece = dec[skip:skip + size]
            out.write(piece)
            size, skip = size - len(piece), 0

    def _copy_hashed(self, f, cluster, offset, size, out, stop):
        block, skip = divmod(offset, _CEMU_DATA)
        while size:
            if stop:
                stop()
            f.seek(block * _CEMU_BLOCK)
            enc = f.read(_CEMU_BLOCK)
            if len(enc) != _CEMU_BLOCK:
                raise CemuError(_i18n.tr("is cut short"))
            h0 = _wiiu._aes_cbc_decrypt(self.key, b"\0" * 16, enc[:_CEMU_HASHES])[20 * (block % 16):20 * (block % 16) + 20]
            data = _wiiu._aes_cbc_decrypt(self.key, h0[:16], enc[_CEMU_HASHES:])
            if hashlib.sha1(data).digest() != h0:
                raise CemuError(_i18n.tr("is damaged (block %d doesn't match its SHA-1)") % block)
            piece = data[skip:skip + size]
            out.write(piece)
            size, skip, block = size - len(piece), 0, block + 1


def _cemu_copy(src, dest, stop):
    with open(src, "rb") as f, open(dest, "wb") as o:
        while True:
            if stop:
                stop()
            chunk = f.read(1 << 20)
            if not chunk:
                break
            o.write(chunk)


def title_build(folder, info, dest, stop=None):
    """Write the title in folder (title_info's answer for it: info) into the new folder dest, as Cemu
    keeps an installed one: code, content and meta, decrypted, and nothing else. Checked before it
    returns: dest holds this very title, as Cemu will read it. stop(): called between pieces, raises
    to stop. CemuError says why not (dest is then the caller's to remove)."""
    os.makedirs(dest)
    if info["form"] == "packages":
        _CemuPackages(folder, _wiiu.wiiu_keys()).extract(dest, stop)
    else:
        for top in CEMU_FOLDERS:                      # (kept in any case; written as Cemu names them)
            at = _cemu_named(folder, top)
            for dp, dns, names in os.walk(at) if at else ():
                dns.sort()
                to = os.path.normpath(os.path.join(dest, top, os.path.relpath(dp, at)))
                os.makedirs(to, exist_ok=True)
                for n in sorted(names):
                    src = os.path.join(dp, n)
                    if os.path.isfile(src) and not os.path.islink(src):
                        name = n.lower() if dp == at and n.lower() in _CEMU_ASKED.get(top, ()) else n
                        _cemu_copy(src, os.path.join(to, name), stop)
                        if os.path.getsize(os.path.join(to, name)) != os.path.getsize(src):
                            raise CemuError(_i18n.tr("is cut short"))
    for top in CEMU_FOLDERS:                          # Cemu takes a title only with all three
        os.makedirs(os.path.join(dest, top), exist_ok=True)
    got = title_info(dest)
    if not got or got["form"] != "files" or got["title"] != info["title"] \
            or not all(os.path.isfile(os.path.join(dest, top, n)) for top, ns in _CEMU_ASKED.items() for n in ns):
        raise CemuError(_i18n.tr("can't read it (%s)") % "code/app.xml")
    for dp, _, names in os.walk(dest):                # on disk before it takes its place (a power cut)
        for n in names:
            if stop:
                stop()
            _core.sync_file(os.path.join(dp, n))
    return got


def cemu_rmtree(path):
    """Remove a folder of the app's own making (a title half written, a zip's files)."""
    if os.path.islink(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
