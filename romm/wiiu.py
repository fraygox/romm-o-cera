"""Wii U discs: disc keys, and the checks before a .wud/.wux becomes a .wua."""
import io
import os
import struct
import threading
import time
import zipfile

from . import core as _core, bios as _bios, i18n as _i18n


# ---------------------------------------------------------- Wii U discs
# A Wii U disc image (.wud, or the same image in the deduplicated .wux container)
# becomes a .wua, the ZArchive of its game partition Cemu opens directly (wuatool,
# romm/tools.py). Its partitions are encrypted with the disc's key, so wuatool
# needs that key: the user's own, for discs they own, never shipped or downloaded
# from anywhere but the user's RomM. Read from Cemu's keys.txt (bios/cemu, where
# Batocera's Cemu reads it) and bios/wiiukeys/ (.key files, key lists, zips of
# them; also copied from RomM's Wii U firmware when a disc here lacks its key).
# A disc kept as .wud/.wux plays only with its key in keys.txt, so the keys of
# the discs on the box go in there too (sync_cemu_keys). The Wii U common key is
# Cemu's own, built into wuatool from Cemu's source.

WUD_MAGIC = 0xCC549EB9                 # at 0x10000 of every Wii U disc
WUX_MAGIC = (b"WUX0", 0x1099D02E)
WIIU_KEY_EXTS = (".key", ".txt")
WIIU_KEY_MAX = 1 << 20                 # one key file or key list
WIIU_KEYZIP_MAX = 256 << 20


class WiiuError(Exception):
    """A Wii U disc image that can't be converted (not a disc, no key for it), or a damaged .wux."""


def cemu_keys_path():
    return os.path.join(_core.USERDATA, "bios", "cemu", "keys.txt")


def wiiu_keys_dir():
    return os.path.join(_core.USERDATA, "bios", "wiiukeys")


def low_example(line):
    """Cemu writes a sample line into a new keys.txt ("... # example key (can be
    deleted)"): it's no disc's key, and counting it said "1 key ready" for none."""
    return "example" in line.lower()


def parse_keys(data):
    """The keys in a key file: 16 raw bytes (Redump's .key), else Cemu's keys.txt
    rules: '#' or ';' starts a comment, spaces, tabs, '-' and '_' are dropped, and a
    line of exactly 32 hex digits is a key."""
    out = []
    # (a comment in another script, a game's name in Japanese, doesn't hide the file's keys)
    text = bytes(data).decode("ascii", "replace")
    if text:
        for line in text.splitlines():
            raw = line
            for c in "#;":
                line = line.split(c, 1)[0]
            line = "".join(ch for ch in line if ch not in " \t-_\r")
            if len(line) == 32 and not low_example(raw):
                try:
                    out.append(bytes.fromhex(line))
                except ValueError:
                    pass
    if not out and len(data) == 16:
        out.append(bytes(data))
    return out


def _keys_from_zip(z, keys, depth=0):
    for info in z.infolist():
        low = info.filename.lower()
        if info.is_dir():
            continue
        if low.endswith(WIIU_KEY_EXTS) and info.file_size <= WIIU_KEY_MAX:
            keys += parse_keys(z.read(info))
        elif low.endswith(".zip") and depth == 0 and info.file_size <= WIIU_KEYZIP_MAX:
            try:                                    # Redump's set: one small zip per disc
                with zipfile.ZipFile(io.BytesIO(z.read(info))) as inner:
                    _keys_from_zip(inner, keys, 1)
            except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
                continue


def _file_keys(path, name=None):
    """The keys in a key file, a key list or a zip of them (name: the file's real
    name, when path is a temporary one)."""
    low = (name or path).lower()
    if low.endswith(".zip"):
        if os.path.getsize(path) > WIIU_KEYZIP_MAX:
            return []
        keys = []
        with zipfile.ZipFile(path) as z:
            _keys_from_zip(z, keys)
        return keys
    if low.endswith(WIIU_KEY_EXTS) and os.path.getsize(path) <= WIIU_KEY_MAX:
        with open(path, "rb") as f:
            return parse_keys(f.read())
    return []


_KEYS = {"sig": None, "keys": []}


def wiiu_keys():
    """Every disc key here, Cemu's keys.txt first, each once. Cached until a
    file changes; unreadable files are skipped."""
    folder = wiiu_keys_dir()
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        names = []
    paths = [cemu_keys_path()] + [os.path.join(folder, n) for n in names]
    sig = []
    for p in paths:
        try:
            st = os.stat(p)
            sig.append((p, st.st_size, st.st_mtime_ns))
        except OSError:
            pass
    if _KEYS["sig"] == sig:
        return _KEYS["keys"]
    keys, seen = [], set()
    for p in paths:
        if not os.path.isfile(p):
            continue
        try:
            found = _file_keys(p)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as e:
            _core.log("wiiu: skipped key file %s (%s)" % (os.path.basename(p), e.__class__.__name__))
            continue
        for k in found:
            if k not in seen:
                seen.add(k)
                keys.append(k)
    _KEYS.update(sig=sig, keys=keys)
    return keys


def wiiu_key_file(path):
    """Write every disc key into one key list for wuatool (readable by this user
    only); returns how many."""
    keys = wiiu_keys()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("".join(k.hex() + "\n" for k in keys))
    return len(keys)


class _Disc:
    """Reads a .wud, or a .wux through its sector index, by disc offset."""

    def __init__(self, f):
        self.f = f
        f.seek(0)
        head = f.read(0x20)
        self.wux = len(head) == 0x20 and head[:4] == WUX_MAGIC[0] and \
            struct.unpack_from("<I", head, 4)[0] == WUX_MAGIC[1]
        if self.wux:
            # 0x08 sector size, 0x0C padding, 0x10 the disc's size, 0x18 flags (Cemu's wuxHeader_t)
            self.sector, _pad, self.size = struct.unpack_from("<IIQ", head, 8)
            if self.sector < 0x100 or self.sector > (1 << 24) or self.sector & (self.sector - 1):
                raise WiiuError(_i18n.tr("damaged (a .wux header with a sector size Cemu can't read)"))
            self.count = (self.size + self.sector - 1) // self.sector
            self.data = (0x20 + self.count * 4 + self.sector - 1) // self.sector * self.sector

    def read(self, offset, n):
        if not self.wux:
            self.f.seek(offset)
            return self.f.read(n)
        out = b""
        while n:
            i, at = divmod(offset, self.sector)
            if i >= self.count:
                break
            self.f.seek(0x20 + i * 4)
            idx = self.f.read(4)
            if len(idx) < 4:
                break
            self.f.seek(self.data + struct.unpack("<I", idx)[0] * self.sector + at)
            got = self.f.read(min(n, self.sector - at))
            if not got:
                break
            out += got
            offset += len(got)
            n -= len(got)
        return out


def wiiu_disc(src):
    """WiiuError unless src is a plain Wii U disc image (.wud): what .wux compresses."""
    try:
        with open(src, "rb") as f:
            d = _Disc(f)
            magic = d.read(0x10000, 4)
    except OSError as e:
        raise WiiuError(_i18n.tr("can't read it (%s)") % (e.strerror or e)) from None
    if d.wux:
        raise WiiuError(_i18n.tr("a .wux already"))
    if len(magic) < 4 or struct.unpack(">I", magic)[0] != WUD_MAGIC:
        raise WiiuError(_i18n.tr("not a Wii U disc image"))


def wux_layout(path):
    """The disc's size, from a .wux whose layout is whole (wuatool checks the
    same before Cemu's reader, which checks none of it, is trusted with it): a
    sector size Cemu reads, its whole sector index, and every sector it points
    at in the file. WiiuError (what's wrong) otherwise. OSError: unreadable."""
    import array
    with open(path, "rb") as f:
        end = os.fstat(f.fileno()).st_size
        d = _Disc(f)                               # raises on a bad sector size
        if not d.wux:
            raise WiiuError(_i18n.tr("isn't a .wux (no WUX0 header)"))
        if not 0 < d.size <= 1 << 40:
            raise WiiuError(_i18n.tr("damaged (its disc size is impossible)"))
        if end < d.data:
            raise WiiuError(_i18n.tr("cut short (its sector index isn't whole)"))
        f.seek(0x20)
        index = array.array("I")
        index.frombytes(f.read(d.count * 4))
    if index.itemsize != 4 or len(index) != d.count:
        raise WiiuError(_i18n.tr("cut short (its sector index isn't whole)"))
    if struct.pack("=I", 1) != struct.pack("<I", 1):
        index.byteswap()
    held, tail = divmod(end - d.data, d.sector)
    last = d.size - (d.count - 1) * d.sector       # bytes the final (maybe partial) sector holds
    top = max(index[:-1]) if d.count > 1 else -1
    if top >= held or index[-1] > held or (index[-1] == held and tail < last):
        raise WiiuError(_i18n.tr("cut short or damaged (a sector index points past the end)"))
    return d.size


def _aes_cbc_decrypt(key, iv, data):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return d.update(data) + d.finalize()


def disc_key_for(f, keys):
    """The key among keys that decrypts this disc's partition table (Cemu's
    test: the bytes after its header decrypt to zeros), or None."""
    head = _Disc(f).read(0x18100, 48)
    if len(head) < 48:
        return None
    for k in keys:
        if not any(_aes_cbc_decrypt(k, head[:16], head[16:])):
            return k
    return None


_CHECKED = {}


def wiiu_check(src):
    """WiiuError when a .wud/.wux can't become a .wua: not a Wii U disc, or no
    disc key for it. The key is only looked for when Python's cryptography module
    is here (else wuatool says). Remembered until the file or the keys change."""
    try:
        st = os.stat(src)
    except OSError as e:
        raise WiiuError(_i18n.tr("can't read it (%s)") % (e.strerror or e)) from None
    keys = wiiu_keys()
    memo = (st.st_size, st.st_mtime_ns, _KEYS["sig"], len(keys), _i18n.language_gen())     # (the reason is in words)
    hit = _CHECKED.get(src)
    if hit and hit[0] == memo:
        if hit[1]:
            raise WiiuError(hit[1])
        return
    why = ""
    try:
        with open(src, "rb") as f:
            d = _Disc(f)
            magic = d.read(0x10000, 4)
            if len(magic) < 4 or struct.unpack(">I", magic)[0] != WUD_MAGIC:
                why = _i18n.tr("not a Wii U disc image")
            else:
                try:
                    found = disc_key_for(f, keys)
                except ImportError:
                    found = True
                if not found:
                    why = _i18n.tr("no disc key for it (Cemu's keys.txt in bios/cemu, or bios/wiiukeys)")
    except WiiuError as e:
        why = str(e)
    except OSError as e:
        raise WiiuError(_i18n.tr("can't read it (%s)") % (e.strerror or e)) from None
    _CHECKED[src] = (memo, why)
    if why:
        raise WiiuError(why)


def wiiu_key_files(api, platform_id):
    """RomM's Wii U firmware files that carry disc keys: keys.txt, .key files and
    zips whose name says keys. The user's own; RomM-o-Cera ships none."""
    out = []
    for fw in api.firmware(platform_id) if platform_id else []:
        n = (fw.get("file_name") or "").lower()
        if n.endswith(".key") or (n.endswith((".txt", ".zip")) and "key" in n):
            out.append(fw)
    return out


def fetch_wiiu_keys(api, platform_id):
    """Copy the disc keys in RomM's Wii U firmware into bios/wiiukeys/ (a file
    already there with the same size and MD5 is kept). Returns how many keys
    there are now, Cemu's keys.txt included. A file with no keys isn't kept."""
    folder = wiiu_keys_dir()
    os.makedirs(folder, exist_ok=True)
    real = os.path.realpath(folder)
    for fw in wiiu_key_files(api, platform_id):
        name = os.path.basename(fw["file_name"])
        dest = os.path.join(folder, name)
        if not os.path.realpath(dest).startswith(real + os.sep) or name.startswith("."):
            continue
        if os.path.isfile(dest) and os.path.getsize(dest) == fw.get("file_size_bytes") \
                and fw.get("md5_hash") and _bios.file_md5(dest) == fw["md5_hash"].lower():
            continue
        cap = WIIU_KEYZIP_MAX if name.lower().endswith(".zip") else WIIU_KEY_MAX
        if (fw.get("file_size_bytes") or 0) > cap:
            continue                            # bigger than any key file: not worth fetching
        part = dest + ".part"
        api.download_firmware(fw["id"], name, part, cap, "Key",
                              _i18n.tr("%s is too big for a key file; not kept.") % name)
        try:
            found = _file_keys(part, name)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
            found = []
        if not found:
            os.remove(part)
            _core.log("wiiu: %s from RomM holds no disc keys; not kept" % name)
            continue
        os.replace(part, dest)
        _core.log("wiiu: disc keys from RomM: %s (%d)" % (name, len(found)))
    return len(wiiu_keys())


# ---------------------------------------------------------- Cemu's keys.txt
# Cemu plays a .wud/.wux only with the disc's key in its keys.txt (Batocera's Cemu: bios/cemu;
# it writes a sample file there when there's none, and never rewrites one that's there). The
# key for each disc on the box that's found elsewhere (bios/wiiukeys, RomM's firmware) goes in
# as a line of its own, marked; a marked line whose disc is gone comes out. Every other line,
# the user's or Cemu's, stays byte for byte. Only keys a disc here decrypts with, so the file
# stays the user's to read.

CEMU_KEY_MARK = b"# added by RomM-o-Cera"
WIIU_DISC_EXTS = (".wud", ".wux")
WIIU_PLAYS = (".rpx", ".wua", ".wuhb", ".wud", ".wux")      # what ES lists that Cemu starts
WIIU_FETCH_EVERY = 600                  # seconds between asking RomM for keys a disc lacks
_DISC_KEY = {}                          # path -> ((size, mtime, keys' sig), key or None)
_FETCHED = {"at": 0.0}
_cemu_lock = threading.Lock()


def wiiu_discs(paths=None):
    """The .wud/.wux files among paths (folders searched), or on the box (roms/wiiu)."""
    out = []
    for p in [os.path.join(_core.ROMS_ROOT, "wiiu")] if paths is None else paths:
        if os.path.isdir(p):
            for dp, dns, fs in os.walk(p):
                dns[:] = [d for d in dns if not d.startswith(".")]
                out += [os.path.join(dp, n) for n in sorted(fs)
                        if n.lower().endswith(WIIU_DISC_EXTS) and not n.startswith(".")]
        elif p.lower().endswith(WIIU_DISC_EXTS) and os.path.isfile(p):
            out.append(p)
    return out


def _disc_key(path, keys):
    """The key among keys this disc decrypts with, None for none (or not a Wii U disc).
    Remembered until the file or the keys change. ImportError: no cryptography module."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    memo = (st.st_size, st.st_mtime_ns, hash(tuple(keys)))
    hit = _DISC_KEY.get(path)
    if hit and hit[0] == memo:
        return hit[1]
    try:
        with open(path, "rb") as f:
            d = _Disc(f)
            magic = d.read(0x10000, 4)
            key = disc_key_for(f, keys) if len(magic) == 4 and struct.unpack(">I", magic)[0] == WUD_MAGIC else None
    except (OSError, WiiuError):
        key = None
    _DISC_KEY[path] = (memo, key)
    return key


def _cemu_lines():
    """(Cemu's keys.txt as lines, with their endings, its real path); [] when there's none."""
    path = os.path.realpath(cemu_keys_path())          # a link the user made stays a link
    try:
        with open(path, "rb") as f:
            data = f.read(WIIU_KEY_MAX + 1)
    except FileNotFoundError:
        return [], path
    if len(data) > WIIU_KEY_MAX:
        raise OSError("keys.txt is too big to be a key list")
    return data.splitlines(keepends=True), path


def _discs_and_names(paths):
    """(wiiu_discs(paths), every file name among paths in lower case), the folders walked once."""
    discs, names = [], set()
    for p in paths:
        if os.path.isdir(p):
            hidden = set()                    # (a disc in a hidden folder isn't one, as wiiu_discs says)
            for dp, dns, fs in os.walk(p):
                h = dp in hidden
                hidden.update(os.path.join(dp, d) for d in dns if h or d.startswith("."))
                names.update(n.lower() for n in fs)
                if not h:
                    discs += [os.path.join(dp, n) for n in sorted(fs)
                              if n.lower().endswith(WIIU_DISC_EXTS) and not n.startswith(".")]
        else:
            names.add(os.path.basename(p).lower())
            if p.lower().endswith(WIIU_DISC_EXTS) and os.path.isfile(p):
                discs.append(p)
    return discs, names


def wiiu_not_playable(paths):
    """Why a Wii U game's paths don't start: an eShop title still in its packages (title.tmd,
    encrypted .app files: ES lists none of them), or a .wud/.wux with no key in Cemu's
    keys.txt. None when they start, or when it can't be told (no cryptography module here)."""
    discs, names = _discs_and_names(paths)
    if not discs:
        if "title.tmd" in names and not any(n.endswith(WIIU_PLAYS) for n in names):
            return _i18n.tr("an eShop package (title.tmd), which ES doesn't list: install it through Cemu")
        return None
    try:
        keys = parse_keys(b"".join(_cemu_lines()[0]))
        if all(_disc_key(p, keys) for p in discs):
            return None
    except (ImportError, OSError):
        return None
    return _i18n.tr("no disc key for it in Cemu's keys.txt (bios/cemu)")


def sync_cemu_keys():
    """Put the key of each Wii U disc on the box that Cemu's keys.txt lacks into it, and take
    out the lines this did for discs no longer here. Returns how many lines went in and out."""
    with _cemu_lock:
        lines, path = _cemu_lines()
        ours = [ln for ln in lines if CEMU_KEY_MARK in ln]
        theirs = parse_keys(b"".join(ln for ln in lines if CEMU_KEY_MARK not in ln))
        everyone = list(dict.fromkeys(theirs + wiiu_keys()))
        try:
            want = [k for k in dict.fromkeys(_disc_key(p, everyone) for p in wiiu_discs()) if k and k not in theirs]
        except ImportError:
            return 0, 0                                   # no key can be told from another here
        keep, had = [], set()
        for ln in lines:
            if CEMU_KEY_MARK in ln:
                k = (parse_keys(ln) or [None])[0]
                if k not in want or k in had:
                    continue
                had.add(k)
            keep.append(ln)
        nl = b"\r\n" if any(ln.endswith(b"\r\n") for ln in lines) else b"\n"
        if keep and not keep[-1].endswith(b"\n"):
            keep[-1] += nl
        added = [k for k in want if k not in had]
        keep += [k.hex().encode() + b" " + CEMU_KEY_MARK + nl for k in added]
        dropped = len(ours) - len(had)
        if not added and not dropped:
            return 0, 0
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            mode = os.stat(path).st_mode & 0o777
        except OSError:
            mode = 0o600
        tmp = "%s.tmp-%d" % (path, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(b"".join(keep))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        _core.log("wiiu: Cemu's keys.txt: %d disc key(s) added, %d taken out" % (len(added), dropped))
        return len(added), dropped


def wiiu_keys_for_box(api, platform_ids, paths=None, force=False):
    """Before a Wii U disc is played or converted: when one (among paths, else any on the box)
    has no key here, copy the keys in RomM's Wii U firmware (at most every WIIU_FETCH_EVERY
    seconds unless force); then bring Cemu's keys.txt up to date. Returns how many keys."""
    discs = wiiu_discs(paths)
    keys = wiiu_keys()
    try:
        lacking = any(not _disc_key(p, keys) for p in discs)
    except ImportError:
        lacking = False
    if api and platform_ids and (force or (lacking and time.time() - _FETCHED["at"] >= WIIU_FETCH_EVERY)):
        _FETCHED["at"] = time.time()
        for pid in platform_ids:
            fetch_wiiu_keys(api, pid)
    sync_cemu_keys()
    return len(wiiu_keys())
