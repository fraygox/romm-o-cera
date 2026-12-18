"""Conversions: the Z3DS codec, the converter table, the conversion queue."""
import atexit
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zlib
from dataclasses import dataclass
from typing import Callable, Optional

import rommlib
from . import core as _core, config as _config, discs as _discs, tools as _tools, ps3 as _ps3, wiiu as _wiiu, switch as _switch, pkg as _pkg, stfs as _stfs, azahar as _azahar, i18n as _i18n


_CHDMAN = {}       # (path, mtime, size) -> whether it ran: asked once per chdman, not per frame


def chdman_supported():
    """Batocera's chdman is here and starts (it comes with MAME; the app never fetches it). Only
    a chdman that can't be found or can't be run says no: one that is slow to answer, or
    answers oddly, is taken as working, so a real box never loses CHD to this check."""
    exe = shutil.which("chdman")
    if not exe:
        return False
    try:
        st = os.stat(exe)
        key = (exe, st.st_mtime, st.st_size)
    except OSError:
        return False
    if key not in _CHDMAN:
        _CHDMAN.clear()
        try:
            r = subprocess.run([exe, "help"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
            _CHDMAN[key] = r.returncode not in (126, 127)      # the shell's "can't run it" / "not found"
        except subprocess.TimeoutExpired:
            _CHDMAN[key] = True
        except OSError:                                        # not a program for this CPU, a missing library's loader
            _CHDMAN[key] = False
    return _CHDMAN[key]


def chd_enabled(cfg):
    return bool(_config.config_value(cfg, "chd")) and chdman_supported()


def squashfs_supported():
    return shutil.which("mksquashfs") is not None


def squashfs_enabled(cfg, system):
    return system in _core.SQUASH_SYSTEMS and bool(_config.config_value(cfg, "squashfs")) and squashfs_supported()


def rvz_enabled(cfg):
    return bool(_config.config_value(cfg, "rvz")) and _tools.dolphin_tool_path() is not None


# ---------------------------------------------------------- 3DS -> Z3DS (.zcci / .zcxi)

# Azahar (Batocera 43.1 ships 2125.0.1) opens Z3DS files directly: a 0x20-byte
# header, optional metadata, then a standard zstd *seekable* stream (independent
# frames + a seek table), as Azahar's own "Compress ROM File" writes them
# (src/common/zstd_compression.cpp). Written here with the box's libzstd through
# ctypes: no tool to download. Decrypted dumps only (Azahar can't run encrypted
# ones either). CIA stays as it is for now (32 MiB frames, title info from the CIA).
Z3DS_SYSTEMS = {"3ds"}
Z3DS_SOURCES = {".3ds": ".zcci", ".cci": ".zcci", ".cxi": ".zcxi"}
Z3DS_EXTS = (".zcci", ".zcxi", ".zcia")
Z3DS_FRAME = 256 << 10           # Azahar's frame size for CCI/CXI
Z3DS_LEVEL = 3                   # zstd's default, what Azahar uses
_ZSTD = []


class Z3dsError(Exception):
    pass


class Z3dsEncrypted(Z3dsError):
    """An encrypted dump: Azahar (Batocera 43.1 and 44) says "Encrypted applications are not supported"."""


def _zstd():
    """The box's libzstd (ctypes), or None."""
    if not _ZSTD:
        import ctypes
        lib = None
        for name in ("libzstd.so.1", "libzstd.so"):
            try:
                lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        if lib is not None:
            c = ctypes
            lib.ZSTD_compressBound.restype = c.c_size_t
            lib.ZSTD_compressBound.argtypes = [c.c_size_t]
            lib.ZSTD_compress.restype = c.c_size_t
            lib.ZSTD_compress.argtypes = [c.c_void_p, c.c_size_t, c.c_char_p, c.c_size_t, c.c_int]
            lib.ZSTD_decompress.restype = c.c_size_t
            lib.ZSTD_decompress.argtypes = [c.c_void_p, c.c_size_t, c.c_char_p, c.c_size_t]
            lib.ZSTD_isError.restype = c.c_uint
            lib.ZSTD_isError.argtypes = [c.c_size_t]
            try:                                       # per-frame content checksums (zstd 1.4+)
                lib.ZSTD_createCCtx.restype = c.c_void_p
                lib.ZSTD_freeCCtx.argtypes = [c.c_void_p]
                lib.ZSTD_CCtx_setParameter.restype = c.c_size_t
                lib.ZSTD_CCtx_setParameter.argtypes = [c.c_void_p, c.c_int, c.c_int]
                lib.ZSTD_compress2.restype = c.c_size_t
                lib.ZSTD_compress2.argtypes = [c.c_void_p, c.c_void_p, c.c_size_t, c.c_char_p, c.c_size_t]
                lib.has_cctx = True
            except AttributeError:
                lib.has_cctx = False
        _ZSTD.append(lib)
    return _ZSTD[0]


def z3ds_supported():
    return _zstd() is not None


def z3ds_enabled(cfg, system):
    # not config_value: a cfg without "z3ds" (a partial one) never converts 3DS, though it defaults to on
    return system in Z3DS_SYSTEMS and bool((cfg or {}).get("z3ds", False)) and z3ds_supported()


def z3ds_target(path):
    """'X.3ds' -> 'X.zcci' (None if it isn't a file Z3DS packs)."""
    base, ext = os.path.splitext(path)
    out = Z3DS_SOURCES.get(ext.lower())
    return base + out if out else None


def z3ds_info(path):
    """(magic, title-info bytes) of a decrypted CCI/CXI; Z3dsError otherwise."""
    with open(path, "rb") as f:
        h = f.read(0x200)
        if h[0x100:0x104] == b"NCSD":
            f.seek(int.from_bytes(h[0x120:0x124], "little") * 0x200)    # partition 0: the game
            f_ncch, magic = f.read(0x200), b"NCSD"
        elif h[0x100:0x104] == b"NCCH":
            f_ncch, magic = h, b"NCCH"
        else:
            raise Z3dsError(_i18n.tr("not a 3DS cartridge image"))
    if len(f_ncch) < 0x200 or f_ncch[0x100:0x104] != b"NCCH":
        raise Z3dsError(_i18n.tr("not a 3DS cartridge image"))
    if not f_ncch[0x18F] & 0x04:
        raise Z3dsEncrypted("an encrypted dump (Azahar runs decrypted ones only)")     # (English: audit.py keys on "encrypted")
    unit = 0x200 << f_ncch[0x18E]
    pid, ver = f_ncch[0x118:0x120], f_ncch[0x112:0x114]
    size = int.from_bytes(f_ncch[0x104:0x108], "little") * unit
    return magic, pid + size.to_bytes(8, "little") + ver + b"\0" * 6


# What ES starts for 3DS without anything more (Batocera 44's es_systems.cfg): .3ds/.cci/.cxi
# (checked: decrypted or not) and these. A .cia/.zcia it lists too, but Azahar only offers to install
# one and goes back to its own list: the game then opens from there (Batocera 43.1 and 44 alike).
# An installed one starts from ES by the .app link the app puts beside it (romm/azahar.py).
N3DS_PLAYS = (".zcci", ".zcxi", ".app", ".axf", ".elf", ".3dsx", ".squashfs")
CIA_EXTS = (".cia", ".zcia")


def cia_encrypted(path):
    """True when a .cia's contents are encrypted (its TMD's content records say so): Azahar refuses
    to install those. False when they aren't, or the file can't be read as a CIA."""
    def up(n):
        return (n + 63) // 64 * 64
    try:
        with open(path, "rb") as f:
            h = f.read(0x20)
            hsize, cert, tik, tmd = (int.from_bytes(h[o:o + 4], "little") for o in (0, 8, 12, 16))
            f.seek(up(hsize) + up(cert) + up(tik))
            t = f.read(min(tmd, 1 << 20))
    except OSError:
        return False
    sig = {0x10003: 0x200, 0x10004: 0x100, 0x10005: 0x3C}.get(int.from_bytes(t[:4], "big"))
    if len(h) < 0x20 or sig is None:
        return False
    hdr = 4 + sig + (-(4 + sig)) % 0x40                       # the TMD's header, after its signature
    count, chunks = int.from_bytes(t[hdr + 0x9E:hdr + 0xA0], "big"), hdr + 0xC4 + 64 * 0x24
    flags = [t[chunks + i * 0x30 + 6:chunks + i * 0x30 + 8] for i in range(count)]
    return any(len(b) == 2 and b[1] & 0x01 for b in flags)      # content type bit 0: encrypted


def n3ds_not_playable(paths):
    """Why a 3DS game's paths don't start from ES: only encrypted dumps (Azahar runs decrypted
    ones only, and takes no keys for them), or only a .cia (an installer: Azahar installs it, then
    the game opens from Azahar's own list; one the app had Azahar install has an .app link beside
    it, which plays while the title is there). None when something here plays, or it can't be told."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += [os.path.join(p, n) for n in sorted(os.listdir(p)) if os.path.isfile(os.path.join(p, n))]
        elif os.path.isfile(p):
            files.append(p)
    if any(_ext(p) in N3DS_PLAYS for p in files):
        return None
    carts = [p for p in files if _ext(p) in Z3DS_SOURCES]
    for p in carts:
        try:
            z3ds_info(p)
            return None
        except Z3dsEncrypted:
            continue
        except (Z3dsError, OSError):
            return None                                        # not one it can tell about
    if carts:
        return _i18n.tr("an encrypted dump: Azahar plays decrypted ones only")
    cias = [p for p in files if _ext(p) in CIA_EXTS]
    if not cias:
        return None
    if any(cia_encrypted(p) for p in cias):
        return _i18n.tr("an encrypted .cia: Azahar installs decrypted ones only")
    if any(t and _azahar.azahar_has(t[0]) for t in map(_azahar.cia_title, cias)):
        return _i18n.tr("it's in Azahar already: open it from Azahar's list")
    return _i18n.tr("a .cia must be installed: start it, let Azahar install it, then open it from Azahar's list")


def _z3ds_metadata(items):
    out = bytearray([1])                       # metadata version
    for k, v in items:
        out += bytes([1, len(k)]) + len(v).to_bytes(2, "little") + k + v
    out += b"\0" * 4                           # end marker
    out += b"\0" * ((-len(out)) % 16)
    return bytes(out)


def z3ds_compress(src, dst, threads=2, pause=None, progress=None):
    """Write src (decrypted .3ds/.cci/.cxi) as Z3DS to dst. pause(): called
    between frames, may block (a game is running). progress(fraction).
    Returns the source's CRC32 (hex)."""
    import ctypes
    import zlib
    from concurrent.futures import ThreadPoolExecutor
    lib = _zstd()
    if lib is None:
        raise Z3dsError(_i18n.tr("libzstd isn't on this system"))
    magic, title = z3ds_info(src)
    total = os.path.getsize(src)
    md = _z3ds_metadata([(b"compressor", b"RomM-o-Cera " + rommlib.VERSION.encode()),
                         (b"date", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()).encode()),
                         (b"maxframesize", str(Z3DS_FRAME).encode()), (b"titleinfo", title)])

    def pack(chunk):                       # ctypes drops the GIL: frames compress in parallel
        cap = lib.ZSTD_compressBound(len(chunk))
        buf = ctypes.create_string_buffer(cap)
        if lib.has_cctx:
            # each frame carries zstd's content checksum: a damaged .zcci then fails to
            # decode on its own (Check games, replacing a broken copy), not only against
            # the original's CRC. Azahar reads such frames as usual.
            cc = lib.ZSTD_createCCtx()
            try:
                lib.ZSTD_CCtx_setParameter(cc, 100, Z3DS_LEVEL)      # ZSTD_c_compressionLevel
                lib.ZSTD_CCtx_setParameter(cc, 201, 1)               # ZSTD_c_checksumFlag
                n = lib.ZSTD_compress2(cc, buf, cap, chunk, len(chunk))
            finally:
                lib.ZSTD_freeCCtx(cc)
        else:
            n = lib.ZSTD_compress(buf, cap, chunk, len(chunk), Z3DS_LEVEL)
        if lib.ZSTD_isError(n):
            raise Z3dsError(_i18n.tr("zstd couldn't compress a frame"))
        return buf.raw[:n]
    crc, done, packed, table = 0, 0, 0, []
    with open(src, "rb") as fi, open(dst, "wb") as fo, ThreadPoolExecutor(max(1, int(threads))) as ex:
        fo.write(b"\0" * 0x20 + md)
        pend = []

        def drain(n):
            nonlocal packed
            while len(pend) > n:
                size, fut = pend.pop(0)
                b = fut.result()
                fo.write(b)
                table.append((len(b), size))
                packed += len(b)
        while True:
            if pause:
                pause()
            chunk = fi.read(Z3DS_FRAME)
            if not chunk:
                break
            crc = zlib.crc32(chunk, crc)
            done += len(chunk)
            pend.append((len(chunk), ex.submit(pack, chunk)))
            drain(max(1, int(threads)) * 4)
            if progress and total:
                progress(done / total)
        drain(0)
        seek = b"".join(c.to_bytes(4, "little") + d.to_bytes(4, "little") for c, d in table)
        seek += len(table).to_bytes(4, "little") + b"\0" + (0x8F92EAB1).to_bytes(4, "little")
        seek = (0x184D2A5E).to_bytes(4, "little") + len(seek).to_bytes(4, "little") + seek
        fo.write(seek)
        packed += len(seek)
        fo.seek(0)
        fo.write(b"Z3DS" + magic + bytes([1, 0]) + (0x20).to_bytes(2, "little") + len(md).to_bytes(4, "little")
                 + packed.to_bytes(8, "little") + total.to_bytes(8, "little"))
    if done != total:
        raise Z3dsError(_i18n.tr("the file changed while it was read"))
    return "%08x" % (crc & 0xffffffff)


def z3ds_header(path):
    """{"size": original size, "complete": the file is as long as its header
    says} from a Z3DS file, or None if it isn't one."""
    try:
        with open(path, "rb") as f:
            h = f.read(0x20)
            end = os.fstat(f.fileno()).st_size
    except OSError:
        return None
    if len(h) < 0x20 or h[:4] != b"Z3DS" or h[8] != 1:
        return None
    base = int.from_bytes(h[0x0A:0x0C], "little") + int.from_bytes(h[0x0C:0x10], "little")
    return {"size": int.from_bytes(h[0x18:0x20], "little"),
            "complete": end == base + int.from_bytes(h[0x10:0x18], "little")}


def z3ds_verify(path, pause=None, progress=None):
    """Read a Z3DS file the way Azahar does (header, seek table) and decode
    every frame: (CRC32 hex, size) of the original; Z3dsError if it's broken."""
    import ctypes
    import zlib
    lib = _zstd()
    if lib is None:
        raise Z3dsError(_i18n.tr("libzstd isn't on this system"))
    with open(path, "rb") as f:
        h = f.read(0x20)
        if len(h) < 0x20 or h[:4] != b"Z3DS" or h[8] != 1:
            raise Z3dsError(_i18n.tr("not a Z3DS file"))
        hsize = int.from_bytes(h[0x0A:0x0C], "little")
        base = hsize + int.from_bytes(h[0x0C:0x10], "little")
        packed, total = int.from_bytes(h[0x10:0x18], "little"), int.from_bytes(h[0x18:0x20], "little")
        f.seek(0, 2)
        end = f.tell()
        if end != base + packed:
            raise Z3dsError(_i18n.tr("size doesn't match its header (cut short?)"))
        f.seek(end - 9)
        n, desc, mg = int.from_bytes(f.read(4), "little"), f.read(1)[0], int.from_bytes(f.read(4), "little")
        if mg != 0x8F92EAB1:
            raise Z3dsError(_i18n.tr("no seek table"))
        esz = 12 if desc & 0x80 else 8
        if n * esz + 17 > packed:
            raise Z3dsError(_i18n.tr("damaged seek table"))
        f.seek(end - 9 - n * esz - 8)
        if int.from_bytes(f.read(4), "little") != 0x184D2A5E:
            raise Z3dsError(_i18n.tr("damaged seek table"))
        f.read(4)
        tab = f.read(n * esz)
        sizes = [(int.from_bytes(tab[i * esz:i * esz + 4], "little"),
                  int.from_bytes(tab[i * esz + 4:i * esz + 8], "little")) for i in range(n)]
        # the table must add up before anything is decoded (and before a buffer is sized from it)
        if sum(c for c, _ in sizes) + n * esz + 17 != packed or sum(d for _, d in sizes) != total \
                or any(d > (1 << 30) for _, d in sizes):
            raise Z3dsError(_i18n.tr("damaged seek table"))
        f.seek(base)
        crc, done = 0, 0
        for i, (c, d) in enumerate(sizes):
            if pause:
                pause()
            out = ctypes.create_string_buffer(d)
            r = lib.ZSTD_decompress(out, d, f.read(c), c)
            if lib.ZSTD_isError(r) or r != d:
                raise Z3dsError(_i18n.tr("frame %d doesn't decode") % i)
            crc = zlib.crc32(out.raw, crc)
            done += d
            if progress and total:
                progress(done / total)
    if done != total:
        raise Z3dsError(_i18n.tr("decodes to %(got)d bytes, header says %(want)d") % {"got": done, "want": total})
    return "%08x" % (crc & 0xffffffff), done


def zar_enabled(cfg, system):
    return system in _tools.ZAR_SYSTEMS and bool(_config.config_value(cfg, "zar")) and _tools.x360_tools() is not None


def zar_check(path, full=False, cancel=None):
    """None if a .zar looks whole; else what's wrong. Always: the size and
    magic in its footer. full: also the SHA-256 it carries over the whole file
    (zarchive itself never checks it). cancel: stops between blocks (raises
    CheckStopped)."""
    import hashlib
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size < 144:
                return _i18n.tr("too short to be a .zar")
            f.seek(size - 144)
            foot = f.read(144)
            if int.from_bytes(foot[-4:], "big") != _tools.ZAR_MAGIC or int.from_bytes(foot[-8:-4], "big") != _tools.ZAR_VERSION:
                return _i18n.tr("not a .zar (no ZArchive footer)")
            if int.from_bytes(foot[-16:-8], "big") != size:
                return _i18n.tr("cut short (%(have)s of %(size)s)") % {"have": _core.human_size(size), "size": _core.human_size(int.from_bytes(foot[-16:-8], "big"))}
            if not full:
                return None
            h = hashlib.sha256()
            f.seek(0)
            left = size - 144
            while left:
                check_stop_point(cancel)
                chunk = f.read(min(8 << 20, left))
                if not chunk:
                    return _i18n.tr("cut short")
                h.update(chunk)
                left -= len(chunk)
            h.update(foot[:96] + b"\0" * 32 + foot[128:])
            if h.digest() != foot[96:128]:
                return _i18n.tr("damaged (its SHA-256 doesn't match)")
    except OSError as e:
        return _i18n.tr("can't read it (%s)") % e.strerror
    return None


def wua_enabled(cfg, system):
    return system in _tools.WUA_SYSTEMS and bool(_config.config_value(cfg, "wua")) and _tools.wuatool_path() is not None


def wux_enabled(cfg, system):
    return system in _tools.WUA_SYSTEMS and bool(_config.config_value(cfg, "wux")) and _tools.wuatool_path() is not None


def xiso_listing(exe, iso):
    """{relative path: size} of the files on an Xbox / Xbox 360 disc image
    (extract-xiso -l), or None if it isn't one."""
    try:
        # surrogateescape: names decode the way os.walk sees them on disk, even when not UTF-8
        p = subprocess.run([exe, "-l", iso], capture_output=True, text=True, errors="surrogateescape", timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    out = {}
    for line in p.stdout.splitlines():
        m = re.match(r"^(/.*[^/]) \((\d+) bytes\)\s*$", line)
        if m:
            out[m.group(1).lstrip("/")] = int(m.group(2))
    return out or None


def zar_listing(path):
    """{relative path: size} of the files in a .zar (a ZArchive: its file tree
    and names sit unpacked before the footer), or None if it can't be read as one."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - 144))
            foot = f.read(144)
            if len(foot) != 144 or int.from_bytes(foot[-4:], "big") != _tools.ZAR_MAGIC:
                return None
            names_at, names_len, tree_at, tree_len = (int.from_bytes(foot[i:i + 8], "big") for i in (32, 40, 48, 56))
            if names_at + names_len > size or tree_at + tree_len > size or tree_len % 16 \
                    or tree_len > 16 << 20 or names_len > 64 << 20:
                return None
            f.seek(names_at)
            names = f.read(names_len)
            f.seek(tree_at)
            tree = f.read(tree_len)
    except OSError:
        return None
    count = len(tree) // 16

    def name(off):
        n = names[off]
        if n & 0x80:
            n, off = (n & 0x7F) | (names[off + 1] << 7), off + 1
        return names[off + 1:off + 1 + n].decode("utf-8", "surrogateescape")
    out = {}
    try:
        todo = [(0, "")]                       # the root is the first entry, a folder with no name
        seen = set()
        while todo:
            i, base = todo.pop()
            if i >= count or i in seen:        # every entry once: a tree that loops isn't one
                return None
            seen.add(i)
            a, b, c = (int.from_bytes(tree[i * 16 + k:i * 16 + k + 4], "big") for k in (0, 4, 8))
            here = base if i == 0 else (base + "/" if base else "") + name(a & 0x7FFFFFFF)
            if a & 0x80000000:                 # a file: its size's low 32 bits, then the high 16
                out[here] = c | int.from_bytes(tree[i * 16 + 12:i * 16 + 14], "big") << 32
            else:                              # a folder: its entries' first index and how many
                if b + c > count:              # (checked before anything is built from it)
                    return None
                todo += [(j, here) for j in range(b, b + c)]
    except IndexError:
        return None
    return out


# A few retail Xbox 360 discs hold no game of their own: default.xex is a small stub that
# starts a package on the disc. Batocera can't start one (xenia-canary asks to be restarted,
# every time), as an .iso or a .zar; the worker turns it into a launcher and its packages
# (rb_chd.py, which keeps its own copy of package_disc: see its notes there).
PACKAGE_STUB_MAX = 1 << 20      # a launcher stub is tens of KB; a game's own default.xex is megabytes
_PACKAGE_TITLE_RE = re.compile(r"^content/0000000000000000/[0-9a-f]{8}/000d0000/[^/]+$")


def package_disc(listing):
    """The one title package a disc's stub starts (its path on the disc), or None for a
    disc that is a game itself. listing: {path: size}, the disc's files. Only when the
    answer is plain: a small default.xex, no other program on the disc, and exactly one
    title package."""
    low = {p.lower(): p for p in listing}
    stub = low.get("default.xex")
    if stub is None or listing[stub] > PACKAGE_STUB_MAX \
            or any(p.endswith(".xex") and p != "default.xex" for p in low):
        return None
    titles = [p for l, p in low.items() if _PACKAGE_TITLE_RE.match(l)]
    return titles[0] if len(titles) == 1 else None


class NotThisKind(OSError):
    """A converter's check() for a file that is fine, just not its kind (an ordinary game
    disc isn't a package disc): nothing to tell the user, the next converter may take it."""
    quiet = True


_PACKAGE_DISCS = {}             # (path, size, mtime) -> is a package disc (a listing takes a second)


def package_disc_check(src):
    """Converter.check for package discs: raises NotThisKind for an Xbox 360 image (.iso,
    or a .zar made of one before) that isn't a disc that only starts a package. An .iso
    can't be read until the Xbox 360 tools are here: nothing is raised then, and the
    worker settles it when they are."""
    try:
        st = os.stat(src)
    except OSError:
        return
    key = (os.path.normpath(src), st.st_size, st.st_mtime_ns)
    if key not in _PACKAGE_DISCS:
        if src.lower().endswith(".zar"):
            listing = zar_listing(src)
        else:
            tools = _tools.x360_tools()
            if not tools:
                return
            listing = xiso_listing(tools[0], src)
        if len(_PACKAGE_DISCS) > 4096:
            _PACKAGE_DISCS.clear()
        _PACKAGE_DISCS[key] = bool(listing and package_disc(listing))
    if not _PACKAGE_DISCS[key]:
        raise NotThisKind(_i18n.tr("not a disc that only starts a package"))


def packages_on(cfg, system):
    return system in _tools.ZAR_SYSTEMS and bool(_config.config_value(cfg, "x360_packages"))


def packages_enabled(cfg, system):
    return packages_on(cfg, system) and _tools.x360_tools() is not None


# ---------------------------------------------------------- Check games on a converter's output
# Converter.audit(path, orig, deep) checks a file this box made: None if it
# looks whole, else (problem, severity) as Check games reports it ("damaged":
# won't play; "differs": not RomM's copy). orig: RomM's copy of what it was
# made from, {"name", "size", "crc", "sha1"} (None if RomM has no such file).
# deep: a full check, which reads it all. A check that needs a tool the box
# doesn't have raises NotVerified(tool): counted as not verified, never flagged.

class NotVerified(Exception):
    """Check games can't verify this file here: args[0] names the missing tool."""


class CheckStopped(Exception):
    """A check of a file was stopped (B in Check games, or the app quitting): unwinds out of it."""


_CHECK_PROCS = set()             # the tools Check games is running now: stop_running_checks() ends them
_CHECK_LOCK = threading.Lock()


_CHECKS_STOPPED = threading.Event()   # set by stop_running_checks(): the app is quitting, so no check tool may start


def check_stop_point(cancel):
    if _CHECKS_STOPPED.is_set() or (cancel is not None and cancel.is_set()):
        raise CheckStopped()


def _check_started(p):
    with _CHECK_LOCK:
        _CHECK_PROCS.add(p)
        if _CHECKS_STOPPED.is_set():                # started just as the app quit: stop_running_checks missed it
            p.stopped_by_quit = True
            p.kill()


def _check_ended(p):
    with _CHECK_LOCK:
        _CHECK_PROCS.discard(p)
    if getattr(p, "stopped_by_quit", False):        # killed by stop_running_checks: not the file's fault
        raise CheckStopped()


def run_check_tool(argv, cancel=None, timeout=None, stall=None):
    """Run one of Check games' tools (chdman verify, dolphin-tool verify,
    wuatool hash…) to its end: (return code, what it printed). It is killed as
    soon as cancel is set or stop_running_checks() runs, and CheckStopped is
    raised; OSError when it can't start. The return code is None when it was
    given up on: timeout (s) is a cap on the whole run; stall (s) kills it
    once it has printed progress (stderr) and then goes that long without
    more (chdman verify can hang on a damaged raw hunk, yet a slow disc on a
    busy box may take hours while it keeps reporting). A tool that never
    prints is only held to timeout."""
    check_stop_point(cancel)
    t0 = last = time.monotonic()
    seen = 0
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        p = subprocess.Popen(argv, stdout=out, stderr=err if stall else subprocess.DEVNULL)
        _check_started(p)
        try:
            while True:
                try:
                    rc = p.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    now = time.monotonic()
                    if cancel is not None and cancel.is_set():
                        p.kill()
                        p.wait()
                        raise CheckStopped() from None
                    if stall:
                        try:
                            size = os.fstat(err.fileno()).st_size
                        except OSError:
                            size = seen
                        if size != seen:
                            seen, last = size, now
                    if (timeout is not None and now - t0 > timeout) or (stall and seen and now - last > stall):
                        p.kill()
                        p.wait()
                        rc = None
                        break
        finally:
            _check_ended(p)
        out.seek(0)
        return rc, out.read().decode(errors="replace")


def stop_running_checks():
    """Kill every tool a check is running (chdman, dolphin-tool, wuatool,
    unsquashfs): the app is quitting, and a check's children would otherwise
    go on reading the drive for hours. Also stops the check starting another
    (check_stop_point and run_check_tool raise CheckStopped from now on).
    Runs at exit too."""
    with _CHECK_LOCK:
        _CHECKS_STOPPED.set()
        procs = list(_CHECK_PROCS)
    for p in procs:
        p.stopped_by_quit = True
        try:
            p.kill()
        except OSError:
            pass


atexit.register(stop_running_checks)


def _differs(size, want):
    return _i18n.tr("Packed from a different file than RomM's (%(size)s vs %(romm)s)") % {"size": _core.human_size(size), "romm": _core.human_size(want)}


def z3ds_audit(path, orig, deep, cancel=None):
    hdr = z3ds_header(path)
    if hdr is None:
        return _i18n.tr("Not a readable .zcci (damaged header)"), "damaged"
    if not hdr["complete"]:
        return _i18n.tr("Compressed file cut short"), "damaged"
    if orig and orig["size"] and hdr["size"] != orig["size"]:
        return _differs(hdr["size"], orig["size"]), "differs"
    if deep:
        try:
            got, _ = z3ds_verify(path, pause=lambda: check_stop_point(cancel))
        except (Z3dsError, OSError) as e:
            return _i18n.tr("Compressed file damaged: %s") % e, "damaged"
        if orig and orig["crc"] and got != orig["crc"]:
            return _i18n.tr("Checksum doesn't match RomM's copy"), "differs"
    return None


PACKAGE_MAGICS = (b"CON ", b"LIVE", b"PIRS")       # a signed Xbox 360 package's first bytes


def launcher_target(path):
    """The file a Batocera ".xbox360" launcher starts: its first line, a path
    from the launcher's own folder (a leading "/" is dropped, as Batocera
    does); None when it can't be read or names nothing."""
    try:
        with open(path, errors="surrogateescape") as f:
            line = f.readline().strip("\r\n").lstrip("/")
    except OSError:
        return None
    return os.path.join(os.path.dirname(path), line) if line else None


def launcher_audit(path):
    """A launcher made here for a disc that only starts a package: the package
    must be there and be one."""
    target = launcher_target(path)
    try:
        with open(target or "", "rb") as f:
            head = f.read(4)
    except OSError:
        return _i18n.tr("The package its launcher starts is missing"), "damaged"
    return None if head in PACKAGE_MAGICS else (_i18n.tr("The file its launcher starts isn't an Xbox 360 package"), "damaged")


def zar_audit(path, orig, deep, cancel=None):
    # packed here from the disc's files: RomM's image hashes can't match by design
    bad = zar_check(path, full=deep, cancel=cancel)
    return (_i18n.tr("Compressed file %s") % bad, "damaged") if bad else None


def wua_audit(path, orig, deep, cancel=None):
    # the disc's game partition, packed here: RomM's image hashes can't match by design
    bad = zar_check(path, full=deep, cancel=cancel)     # a .wua is a ZArchive: the same footer and SHA-256
    return (_i18n.tr("Compressed file %s") % bad.replace(".zar", ".wua"), "damaged") if bad else None


def wux_audit(path, orig, deep, cancel=None):
    """Quick: the .wux's layout (header, index, every sector it points at held)
    and its disc's size against RomM's .wud. Full: wuatool expands it through
    Cemu's own reader; its CRC32/SHA-1 must be RomM's .wud's. A .wux carries no
    checksum of its own: without RomM's .wud, full finds only a broken layout."""
    try:
        size = _wiiu.wux_layout(path)
    except _wiiu.WiiuError as e:
        return _i18n.tr("Compressed file %s") % e, "damaged"
    except OSError as e:
        return _i18n.tr("Compressed file can't be read (%s)") % (e.strerror or e), "damaged"
    raw = orig if orig and orig["name"].lower().endswith(".wud") else None
    if raw and raw["size"] and size != raw["size"]:
        return _differs(size, raw["size"]), "differs"
    if not deep:
        return None
    exe = _tools.wuatool_path()
    if not exe:
        raise NotVerified("wuatool")
    try:
        rc, said = run_check_tool(["nice", "-n", "19", exe, "hash", path], cancel)
    except OSError:
        raise NotVerified("wuatool") from None
    if rc in (126, 127):
        raise NotVerified("wuatool")
    got = dict(l.split(" ", 1) for l in said.splitlines() if " " in l)
    if rc != 0 or "crc32" not in got:
        return _i18n.tr("Compressed file damaged (wuatool couldn't read all of it)"), "damaged"
    if raw and ((raw["crc"] and raw["crc"] != got["crc32"]) or (raw["sha1"] and raw["sha1"] != got.get("sha1"))):
        return _i18n.tr("Checksum doesn't match RomM's copy"), "differs"
    return None


RVZ_MAGICS = (b"RVZ\x01", b"WIA\x01")


def rvz_header(path):
    """{"size": the disc's size, "complete": the file is as long as its header
    says} from an RVZ (or WIA) file whose two headers match their SHA-1s, as
    Dolphin checks them when it opens one; None otherwise."""
    import hashlib
    try:
        with open(path, "rb") as f:
            h = f.read(0x48)
            if len(h) < 0x48 or h[:4] not in RVZ_MAGICS or hashlib.sha1(h[:0x34]).digest() != h[0x34:]:
                return None
            if hashlib.sha1(f.read(int.from_bytes(h[0x0C:0x10], "big"))).digest() != h[0x10:0x24]:
                return None
            end = os.fstat(f.fileno()).st_size
    except OSError:
        return None
    return {"size": int.from_bytes(h[0x24:0x2C], "big"), "complete": end == int.from_bytes(h[0x2C:0x34], "big")}


def rvz_audit(path, orig, deep, cancel=None):
    """Quick: the headers, the file's length, and the disc's size against RomM's
    image. Full: dolphin-tool reads the whole disc (Wii: checking its block
    hashes too), and its CRC32/SHA-1 must be RomM's image's."""
    hdr = rvz_header(path)
    if hdr is None:
        return _i18n.tr("Not a readable RVZ (damaged header)"), "damaged"
    if not hdr["complete"]:
        return _i18n.tr("Compressed file cut short"), "damaged"
    # only a plain image's size and hashes are the disc's own (not a .wbfs, .ciso or .gcz)
    raw = orig if orig and os.path.splitext(orig["name"].lower())[1] in (".iso", ".gcm") else None
    if raw and raw["size"] and hdr["size"] != raw["size"]:
        return _differs(hdr["size"], raw["size"]), "differs"
    if not deep:
        return None
    exe = _tools.dolphin_tool_path()
    if not exe:
        raise NotVerified("dolphin-tool")
    # its own throwaway Dolphin user folder (the worker may be using one), gone after
    user = os.path.join(_core.tmp_dir(), "dolphin-check-%d" % os.getpid())
    try:
        os.makedirs(user, exist_ok=True)
        rc, said = run_check_tool(["nice", "-n", "19", exe, "verify", "-u", user, "-i", path], cancel)
    except OSError:
        raise NotVerified("dolphin-tool") from None
    finally:
        shutil.rmtree(user, ignore_errors=True)
    if rc in (126, 127):                                       # nice: couldn't run it
        raise NotVerified("dolphin-tool")
    crc = re.search(r"CRC32: ([0-9a-f]{8})", said)
    sha1 = re.search(r"SHA1: ([0-9a-f]{40})", said)
    # a read error leaves the hashes "not computed" (and Dolphin says so; not "the filesystem … could not be read")
    if rc != 0 or not crc or "Some of the data could not be read" in said:
        return _i18n.tr("Compressed file damaged (dolphin-tool couldn't read all of it)"), "damaged"
    if raw and (raw["crc"] or raw["sha1"]):
        if (raw["crc"] and raw["crc"] != crc.group(1)) or (raw["sha1"] and sha1 and raw["sha1"] != sha1.group(1)):
            return _i18n.tr("Checksum doesn't match RomM's copy"), "differs"
        return None                 # RomM's own image: any problem dolphin-tool lists came with the dump
    bad = re.search(r"Errors were found in (\d+) blocks", said)
    if bad:
        return _i18n.tr("dolphin-tool found errors in %s blocks (damaged, or a bad dump)") % bad.group(1), "differs"
    return None


def squashfs_header(path):
    """{"used": the bytes its superblock says it fills, "complete": the file
    holds them all} from a squashfs 4 file, or None if it isn't one."""
    try:
        with open(path, "rb") as f:
            sb = f.read(96)
            end = os.fstat(f.fileno()).st_size
    except OSError:
        return None
    if len(sb) < 96 or sb[:4] != b"hsqs" or int.from_bytes(sb[28:30], "little") != 4:
        return None
    used = int.from_bytes(sb[40:48], "little")
    return {"used": used, "complete": end >= used}


def _unsquashfs():
    exe = shutil.which("unsquashfs")
    if not exe:
        raise NotVerified("unsquashfs")
    return exe


def squashfs_listing(path):
    """{name: (size, link target or None)} of the files in a squashfs
    (unsquashfs -lls), or None if unsquashfs can't read it."""
    exe = _unsquashfs()
    try:
        p = subprocess.run([exe, "-lls", path], capture_output=True, text=True, errors="surrogateescape", timeout=300)
    except OSError:
        raise NotVerified("unsquashfs") from None
    except subprocess.TimeoutExpired:
        return None
    if p.returncode != 0:
        return None
    out = {}
    for line in p.stdout.splitlines():
        m = re.match(r"^([-dlcbps])\S{9}\s+\S+\s+(\d+)\s+\S+\s+\S+\s+squashfs-root/(.+)$", line)
        if m:
            name, link = m.group(3), None
            if m.group(1) == "l" and " -> " in name:
                name, link = name.split(" -> ", 1)
            out[name] = (int(m.group(2)), link)
    return out


def squashfs_crc(path, name, cancel=None):
    """(CRC32, size) of one file in a squashfs, read through unsquashfs -cat
    (squashfs-tools 4.5+); None if it can't be read to the end. cancel:
    unsquashfs is killed between blocks (raises CheckStopped)."""
    exe = _unsquashfs()
    crc, n = 0, 0
    with tempfile.TemporaryFile() as err:
        try:
            p = subprocess.Popen(["nice", "-n", "19", exe, "-no-wildcards", "-cat", path, name],
                                 stdout=subprocess.PIPE, stderr=err)
        except OSError:
            raise NotVerified("unsquashfs") from None
        _check_started(p)
        try:
            with p.stdout:
                for chunk in iter(lambda: p.stdout.read(1 << 20), b""):
                    if cancel is not None and cancel.is_set():
                        p.kill()
                        p.wait()
                        raise CheckStopped()
                    crc = zlib.crc32(chunk, crc)
                    n += len(chunk)
            rc = p.wait()
        finally:
            _check_ended(p)
        err.seek(0)
        said = err.read(64 << 10)
    if rc in (126, 127):                                       # nice: couldn't run it
        raise NotVerified("unsquashfs")
    if rc and not n and b"SYNTAX" in said:                     # its usage text: no -cat before 4.5
        raise NotVerified("unsquashfs 4.5+")
    return None if rc else ("%08x" % (crc & 0xffffffff), n)


def squashfs_audit(path, orig, deep, cancel=None):
    """Quick: the superblock, the file's length, and for "X.iso.squashfs" the
    image inside, its size against RomM's (or RomM's less the Xbox partition
    cut here). Full: the image read out whole; uncut, its CRC32 is RomM's."""
    hdr = squashfs_header(path)
    if hdr is None:
        return _i18n.tr("Not a readable squashfs (damaged header)"), "damaged"
    if not hdr["complete"]:
        return _i18n.tr("Compressed file cut short (%(have)s of %(size)s)") % {"have": _core.human_size(os.path.getsize(path)),
                                                         "size": _core.human_size(hdr["used"])}, "damaged"
    inner = os.path.basename(path)[:-len(".squashfs")]
    if os.path.splitext(inner)[1].lower() not in _core.DISC_EXTS:
        return None                 # not a disc image packed here ("X.iso.squashfs"): nothing to compare
    listing = squashfs_listing(path)
    if listing is None:
        return _i18n.tr("Not a readable squashfs (unsquashfs can't list it)"), "damaged"
    if inner not in listing or listing[inner][1] is not None:
        return _i18n.tr("The disc image inside is missing (%s)") % inner, "damaged"
    size, want = listing[inner][0], orig and orig["size"]
    if want and size != want and want - size not in _core.XBOX_PARTITIONS:
        return _differs(size, want), "differs"
    if not deep:
        return None
    got = squashfs_crc(path, inner, cancel)
    if got is None or got[1] != size:
        return _i18n.tr("Compressed file damaged (unsquashfs couldn't read all of it)"), "damaged"
    if want == size and orig["crc"] and got[0] != orig["crc"]:
        return _i18n.tr("Checksum doesn't match RomM's copy"), "differs"
    return None


def nsz_enabled(cfg, system):
    return system in _switch.NSZ_SYSTEMS and bool(_config.config_value(cfg, "nsz_block")) and _switch.nsz_supported()


def nsz_audit(path, orig, deep, cancel=None):
    """An .nsz or .xcz: a solid one Eden can't start; quick, its file list and NCZ tables;
    full, every NCA rebuilt and checked against its id. Never compared with RomM's
    copy: a solid one rewritten here differs from it by design."""
    bad = _switch.nsz_quick(path)
    if bad:
        return _i18n.tr("Not a readable %(format)s: %(why)s") % {"format": _ext(path), "why": bad}, "damaged"
    if deep:
        try:
            _switch.nsz_verify(path, pause=lambda: check_stop_point(cancel))
        except (_switch.SwitchError, OSError) as e:
            return _i18n.tr("Compressed file damaged: %s") % e, "damaged"
    return None


# what a converter's check() raises for a file it can't convert (planner and worker skip it)
CHECK_ERRORS = (Z3dsError, _discs.CsoError, OSError, _ps3.Ps3Error, _wiiu.WiiuError, _switch.SwitchError, _pkg.PkgError)


# ---------------------------------------------------------- which conversion applies
# One table answers "this file on this system becomes that, if turned on" for
# every place that asks: the download post-processing (Downloader._maybe_chd),
# the download prompt (disc_layout), the library planner (rb_chd_plan) and the
# worker (rb_chd.convert). The converters themselves live in rb_chd.py.

@dataclass(frozen=True, eq=False)
class Converter:
    mode: str                  # the chd-queue task's "mode" (stored on disk: never rename)
    label: str                 # its name on screen
    tag: str                   # prefix of its log lines ("chd: ...")
    systems: frozenset         # the systems it applies to
    targets: dict              # source extension (lower case) -> output extension
    setting: str               # config key that turns it on
    setting_name: str          # that switch's name in Settings, for messages (its Setting's label)
    off_reason: str            # why the worker skips a task while it's off
    enabled: Callable          # (cfg, system) -> turned on and usable on this box
    chd: bool = False          # made by chdman (createcd / createdvd)
    keep_image_ext: bool = False   # the image's own extension stays in the name: "X.iso.squashfs"
    space_factor: int = 1      # room needed per source byte while the output is verified
    space: Optional[Callable] = None   # space(src) -> bytes needed beside it, when the size alone can't tell
    check: Optional[Callable] = None   # check(src) raises one of CHECK_ERRORS when it can't be converted
    renamed_sources: tuple = ()    # found by the planner too: renamed to a source first ("X.xiso" -> "X.iso")
    planner_skips_done: bool = False   # the planner leaves a source alone when its output is already there
    priority: tuple = ()       # its systems in the planner's queue order (see planner_order); a shared one: ranked once
    audit: Optional[Callable] = None   # audit(path, orig, deep): how Check games checks an output (see NotVerified)
    audit_exts: tuple = ()     # other files audit checks as if they were its output (Azahar's own .zcia)
    tool: Optional[object] = None  # the ToolSpec it needs downloaded (romm/tools.py), if any
    fallback: str = ""         # the mode that takes a source this one is off for or refuses (its check), when
                               # it takes that extension: listed after it in the table (see settle)
    on: Optional[Callable] = None  # (cfg, system) -> its switch is on, its tool here or not (None: enabled)
    only_checked: bool = False     # takes a file only once it's here and its check passed: never one still to
                               # come (a download's prompt can't tell a package disc from its name)
    in_place: bool = False     # the output keeps the source's own name and place (Switch .nsz, .xcz): written
                               # beside it, then renamed over it once verified
    words: tuple = ()          # not a compression (a game set up to start at all): what to say instead of
                               # "<label> queued", "compressing to <label>…", "compressed to <label>",
                               # "Being compressed to <label>", "Waiting to be compressed to <label>";
                               # and the game doesn't play until it's done (see needed_to_play)
    listed: str = ""           # what EmulationStation lists of the output, when not the output itself (a file in it)
    never_plays: bool = False  # no emulator here opens its sources at all (a PS4 package): not ready to play
                               # without it, its tool here or not; and only a file its check takes is queued

    def switched_on(self, cfg, system):
        """Its switch is on. A file it takes is queued even while its tool is still
        being fetched; the worker keeps the task until the tool is here (enabled)."""
        if self.tool is not None and not self.tool.supported():
            return False                   # never built for this CPU: nothing would ever run it
        return (self.on or self.enabled)(cfg, system)

    @property
    def sources(self):
        return tuple(self.targets)

    @property
    def outputs(self):
        return tuple(dict.fromkeys(self.targets.values()))

    def output_ext(self, src):
        """The extension a source (path or ".ext") becomes."""
        return self.targets.get(_ext(src), self.outputs[0])

    def output_name(self, stem, src):
        keep = os.path.splitext(src)[1].lower() if self.keep_image_ext else ""
        return stem + keep + self.output_ext(src)

    def output_path(self, src):
        """Where the output of a loose source lands: next to it."""
        stem = os.path.splitext(os.path.basename(src))[0]
        return os.path.join(os.path.dirname(src), self.output_name(stem, src))


def _ext(path):
    """Lower-case extension of a path or of a bare ".ext"."""
    return os.path.splitext("_" + os.path.basename(path))[1].lower()


CONVERTERS = (
    # CD images become createcd on every CHD system (PS2's CD-based games come as cue/bin too);
    # its priority ranks PS2 and PSP for createdvd and cso as well
    Converter("createcd", "CHD", "chd", frozenset(_core.CHD_CD_SYSTEMS | _core.CHD_DVD_SYSTEMS),
              dict.fromkeys((".cue", ".gdi"), ".chd"), "chd", _config.SETTING["chd"].label, _i18n.N_("turned off, or chdman is missing"),
              lambda cfg, system: chd_enabled(cfg), chd=True,
              priority=("psx", "dreamcast", "ps2", "neogeocd", "saturn", "megacd", "pcenginecd",
                        "3do", "amigacd32", "amigacdtv", "cdi", "pcfx", "psp", "sega32x", "supergrafx")),
    # DVD images (.iso) on PS2/PSP only
    Converter("createdvd", "CHD", "chd", frozenset(_core.CHD_DVD_SYSTEMS), {".iso": ".chd"},
              "chd", _config.SETTING["chd"].label, _i18n.N_("turned off, or chdman is missing"),
              lambda cfg, system: chd_enabled(cfg), chd=True),
    # PSP .cso: decoded to a temporary ISO beside the CHD, then createdvd like an .iso
    # (mode "cso" is stored in queue tasks: never rename it)
    Converter("cso", "CHD", "chd", frozenset({"psp"}), {".cso": ".chd"},
              "chd", _config.SETTING["chd"].label, _i18n.N_("turned off, or chdman is missing"),
              lambda cfg, system: chd_enabled(cfg), chd=True, space_factor=2,
              check=lambda src: _discs.cso_info(src), space=lambda src: _discs.cso_info(src)["total"] + os.path.getsize(src)),
    Converter("rvz", "RVZ", "rvz", frozenset(_core.RVZ_SYSTEMS), dict.fromkeys(_core.RVZ_SOURCES, ".rvz"),
              "rvz", _config.SETTING["rvz"].label, _i18n.N_("turned off, or dolphin-tool isn't installed"),
              lambda cfg, system: rvz_enabled(cfg), audit=rvz_audit, tool=_tools.TOOL_DOLPHIN,
              on=lambda cfg, system: bool(_config.config_value(cfg, "rvz")),
              priority=("gamecube", "wii", "triforce")),
    # Xbox: images are made bootable (make_xiso, .xiso -> .iso) first, when xbox_bootable is on
    Converter("squashfs", "squashfs", "squashfs", frozenset(_core.SQUASH_SYSTEMS), {".iso": ".squashfs"},
              "squashfs", _config.SETTING["squashfs"].label, _i18n.N_("turned off, or mksquashfs is missing"),
              lambda cfg, system: squashfs_enabled(cfg, system), keep_image_ext=True,
              renamed_sources=(".xiso",), audit=squashfs_audit, priority=("xbox",)),
    # encrypted dumps are skipped (Azahar can't run them either)
    Converter("z3ds", "ZCCI", "z3ds", frozenset(Z3DS_SYSTEMS), dict(Z3DS_SOURCES),
              "z3ds", _config.SETTING["z3ds"].label, _i18n.N_("turned off, or libzstd is missing"),
              lambda cfg, system: z3ds_enabled(cfg, system), check=lambda src: z3ds_info(src),
              planner_skips_done=True, audit=z3ds_audit, audit_exts=(".zcia",), priority=("3ds",)),
    # a disc that only starts a package (and a .zar made of one before): a launcher and its packages.
    # Before "zar": an image it refuses (an ordinary game disc) falls back to it, when that's on
    Converter("xpkg", _i18n.N_("xenia launcher"), "zar", frozenset(_tools.ZAR_SYSTEMS), {".iso": ".xbox360", ".zar": ".xbox360"},
              "x360_packages", _config.SETTING["x360_packages"].label,
              _i18n.N_("turned off, or the Xbox 360 tools aren't installed"),
              lambda cfg, system: packages_enabled(cfg, system), space_factor=2, planner_skips_done=True,
              check=package_disc_check, fallback="zar", on=lambda cfg, system: packages_on(cfg, system),
              audit=lambda path, orig, deep, cancel=None: launcher_audit(path), tool=_tools.TOOL_X360,
              priority=("xbox360",), only_checked=True,
              words=(_i18n.N_("waiting to be set up for xenia"), _i18n.N_("being set up for xenia…"), _i18n.N_("set up for xenia"),
                     _i18n.N_("Being set up for xenia"), _i18n.N_("Waiting to be set up for xenia"))),
    # the extracted files and the .zar sit next to the image until it's verified
    Converter("zar", "ZAR", "zar", frozenset(_tools.ZAR_SYSTEMS), {".iso": ".zar"},
              "zar", _config.SETTING["zar"].label, _i18n.N_("turned off, or the Xbox 360 tools aren't installed"),
              lambda cfg, system: zar_enabled(cfg, system), space_factor=2, planner_skips_done=True,
              on=lambda cfg, system: system in _tools.ZAR_SYSTEMS and bool(_config.config_value(cfg, "zar")),
              audit=zar_audit, tool=_tools.TOOL_X360),
    # Wii U: the disc's game partition, decrypted with the disc's key, becomes a .wua Cemu opens;
    # a .wud it can't take (Decrypt Wii U discs off, or no key for it) falls back to .wux
    Converter("wua", "WUA", "wua", frozenset(_tools.WUA_SYSTEMS), {".wud": ".wua", ".wux": ".wua"},
              "wua", _config.SETTING["wua"].label, _i18n.N_("turned off, or wuatool isn't installed"),
              lambda cfg, system: wua_enabled(cfg, system), planner_skips_done=True,
              on=lambda cfg, system: system in _tools.WUA_SYSTEMS and bool(_config.config_value(cfg, "wua")),
              check=lambda src: _wiiu.wiiu_check(src), audit=wua_audit, tool=_tools.TOOL_WIIU,
              priority=("wiiu",), fallback="wux"),
    # Wii U .wud -> .wux: lossless, no keys; wuatool expands it through Cemu's reader and compares
    Converter("wux", "WUX", "wux", frozenset(_tools.WUA_SYSTEMS), {".wud": ".wux"},
              "wux", _config.SETTING["wux"].label, _i18n.N_("turned off, or wuatool isn't installed"),
              lambda cfg, system: wux_enabled(cfg, system), planner_skips_done=True,
              on=lambda cfg, system: system in _tools.WUA_SYSTEMS and bool(_config.config_value(cfg, "wux")),
              check=lambda src: _wiiu.wiiu_disc(src), audit=wux_audit, tool=_tools.TOOL_WIIU),
    # PS3: a disc image (loose, or the one .iso in a zip, read without unzipping it) becomes
    # a "Name.ps3" game folder; encrypted discs need Decrypt PS3 discs and the disc's key
    Converter("ps3", _i18n.N_("PS3 folder"), "ps3", frozenset({"ps3"}), {".iso": ".ps3", ".zip": ".ps3"},
              "ps3_folders", _config.SETTING["ps3_folders"].label, _i18n.N_("turned off"),
              lambda cfg, system: bool(_config.config_value(cfg, "ps3_folders")),
              check=lambda src: _ps3.ps3_check(src), space=lambda src: _ps3.ps3_image_size(src),
              audit=lambda path, orig, deep, cancel=None: _ps3.ps3_folder_check(
                  path, deep, stop=lambda: check_stop_point(cancel)), priority=("ps3",)),
    # Switch: a solid .nsz or .xcz (Eden plays only block NCZ) rewritten block-compressed, under its own name;
    # no keys (each NCZ holds its sections' keys). Every NCA is hashed against its id, before and after
    Converter("nsz", _i18n.N_("block .nsz/.xcz"), "nsz", frozenset(_switch.NSZ_SYSTEMS), {e: e for e in _switch.NSZ_EXTS},
              "nsz_block", _config.SETTING["nsz_block"].label, _i18n.N_("turned off, or libzstd is missing"),
              lambda cfg, system: nsz_enabled(cfg, system), check=lambda src: _switch.nsz_check(src),
              audit=nsz_audit, in_place=True, priority=("switch",),
              words=(_i18n.N_("waiting to be set up for Eden"), _i18n.N_("being set up for Eden…"), _i18n.N_("set up for Eden"),
                     _i18n.N_("Being set up for Eden"), _i18n.N_("Waiting to be set up for Eden"))),
    # PS4: a package becomes the folder "Name.ps4game", with the "Name.ps4" EmulationStation lists in it, and its
    # update and add-ons go in too (orbis, rb_chd.convert_ps4pkg; romm/pkg.py says why this layout).
    # How much it unpacks to only orbis can tell: the worker asks it
    Converter("ps4pkg", _i18n.N_("PS4 folder"), "ps4", frozenset(_pkg.PKG_SYSTEMS), {".pkg": _pkg.PKG_FOLDER},
              "ps4_pkg", _config.SETTING["ps4_pkg"].label, _i18n.N_("turned off, or Orbis isn't installed"),
              lambda cfg, system: bool(_config.config_value(cfg, "ps4_pkg")) and _tools.orbis_path() is not None,
              on=lambda cfg, system: bool(_config.config_value(cfg, "ps4_pkg")),
              check=lambda src: _pkg.pkg_check(src), tool=_tools.TOOL_ORBIS, priority=("ps4",), never_plays=True, listed=_pkg.PKG_LAUNCHER,
              audit=lambda path, orig, deep, cancel=None: _pkg.pkg_folder_check(
                  path, deep, stop=lambda: check_stop_point(cancel)),
              words=(_i18n.N_("waiting to be unpacked"), _i18n.N_("being unpacked…"), _i18n.N_("unpacked"), _i18n.N_("Being unpacked"),
                     _i18n.N_("Waiting to be unpacked"))),
)
CONVERTER = {c.mode: c for c in CONVERTERS}


def planner_order():
    """Every system a converter works on, in the order the library planner
    (rb_chd_plan) queues them: each converter's priority, in table order."""
    return [s for c in CONVERTERS for s in c.priority]


def output_converter(path):
    """The Converter a file or folder here is the output of, by its extension,
    when Check games has a check for it (CHDs are checked their own way); else None."""
    ext = _ext(path)
    for c in CONVERTERS:
        if c.audit and (ext in c.outputs or ext in c.audit_exts):
            return c
    return None


def converters_for(system):
    return [c for c in CONVERTERS if system in c.systems]


def _has_images(system, exts):
    """True when roms/<system> holds a file with one of these extensions (stops at the first)."""
    for dp, dns, fns in os.walk(os.path.join(_core.ROMS_ROOT, system)):
        dns[:] = [d for d in dns if d not in _core.MEDIA_DIRS and not d.startswith(".")]
        if any(f.lower().endswith(exts) for f in fns):
            return True
    return False


def tools_to_fetch(cfg, systems=None):
    """[(ToolSpec, reason)]: tools the app fetches by itself, quietly: a setting that
    needs the tool is on (on by default, like Wii U to .wux, or turned on before),
    this version of it isn't installed, and there's a reason: "upgrade" (an older
    version is installed) or "games" (roms/ holds images it would convert; only
    these systems' when given: a download that just finished). Nothing for a box
    without such games."""
    out = []
    for spec in dict.fromkeys(c.tool for c in CONVERTERS if c.tool):
        convs = [c for c in CONVERTERS if c.tool is spec and _config.config_value(cfg, c.setting)]
        if not convs or not spec.supported() or spec.installed():
            continue
        if _tools.old_tool_dirs(spec):
            out.append((spec, "upgrade"))
        elif any(_has_images(s, c.sources) for c in convs for s in sorted(c.systems)
                 if systems is None or s in systems):
            out.append((spec, "games"))
    return out


def settle(conv, system, src, cfg, alt_enabled=True):
    """Which converter takes this file, for a converter with a fallback (Wii U:
    decrypt to .wua, else .wux): (taker, why, off). why: why conv itself doesn't
    take it ("": it does), off: because it's turned off (else its check refused
    the file; checked only when src is a file here). taker: conv when it takes
    it, its fallback when conv doesn't and the fallback takes the extension (and
    is turned on, unless alt_enabled is False: the planner offers it anyway),
    else conv (refusing it). Without a fallback: (conv, "", False)."""
    if not conv.fallback:
        return conv, "", False
    why, off = "", False
    if not conv.switched_on(cfg, system):
        why, off = _i18n.trv(conv.off_reason), True
    elif conv.check and os.path.isfile(src):
        try:
            conv.check(src)
        except CHECK_ERRORS as e:
            why = str(e)
    elif conv.only_checked:
        why = _i18n.tr("it can't be told until the file is here")
    if not why:
        return conv, "", False
    alt = CONVERTER[conv.fallback]
    if _ext(src) in alt.targets and (not alt_enabled or alt.switched_on(cfg, system)):
        return alt, why, off
    return conv, why, off


def conversion_for(system, path, cfg=None, accepts=None, enabled=True, renamed=False):
    """The Converter that turns this file (a path or a bare ".ext") on this
    system into something smaller, or None: nothing applies, it's turned off
    (not checked with enabled=False), or ES wouldn't list the result
    (accepts(system, ext), when given). renamed: also a file the planner
    renames to a source first (Xbox .xiso). A converter with a fallback hands
    a file it's off for or refuses (a real file's check) to it (settle);
    enabled=False: the table's first converter for the file."""
    ext = _ext(path)
    for c in CONVERTERS:
        if system in c.systems and (ext in c.targets or (renamed and ext in c.renamed_sources)):
            if enabled and c.fallback:
                taker, why, _ = settle(c, system, path, cfg)
                if why and taker is c:
                    return None
                c = taker
            elif enabled and not c.switched_on(cfg, system):
                return None
            if enabled and (c.in_place or c.never_plays) and c.check and os.path.isfile(path):
                try:                             # (a Switch .nsz or .xcz already block-compressed: nothing to do)
                    c.check(path)
                except CHECK_ERRORS:
                    return None
            if accepts is not None and not accepts(system, c.listed or c.output_ext(ext)):
                return None
            return c
    return None


def conversion_tasks(system, paths, cfg, accepts=None):
    """[(Converter, [paths])]: the files among paths that would be converted,
    grouped by conversion, in table order (CD images before DVD images)."""
    groups = {}
    for p in paths:
        c = conversion_for(system, p, cfg, accepts)
        if c is not None:
            groups.setdefault(c.mode, (c, []))[1].append(p)
    return [groups[c.mode] for c in CONVERTERS if c.mode in groups]


def waits_for_tool(task):
    """The tool (its slug) a queued task waits for: its converter's isn't installed
    yet (being fetched); None when it can run."""
    c = CONVERTER.get((task or {}).get("mode"))
    return c.tool.slug if c and c.tool and not c.tool.installed() else None


_WAITING = {}


def conversions_waiting_for_tools(cfg=None):
    """{tool slug: queued tasks waiting for it}. The Downloads screen asks every
    second: the tasks are read only while a switched-on converter's tool is
    missing, and again only when the queue folder or the tools change."""
    missing = tuple(c.tool.slug for c in CONVERTERS if c.tool and not c.tool.installed()
                    and any(c.switched_on(cfg, s) for s in c.systems))
    if not missing:
        return {}
    try:
        key = (os.stat(_core.CHD_QUEUE_DIR).st_mtime_ns, missing)
    except OSError:
        return {}
    if _WAITING.get("key") == key:
        return dict(_WAITING["out"])
    out = {}
    try:
        names = [n for n in os.listdir(_core.CHD_QUEUE_DIR) if n.endswith(".json")]
    except OSError:
        names = []
    for n in names:
        try:
            with open(os.path.join(_core.CHD_QUEUE_DIR, n)) as f:
                task = json.load(f)
        except (OSError, ValueError):
            continue
        slug = waits_for_tool(task if isinstance(task, dict) else None)
        if slug:
            out[slug] = out.get(slug, 0) + 1
    _WAITING.update(key=key, out=out)
    return dict(out)


def conversion_output(mode, stem, src):
    """File name a task of this mode makes from src (an unknown mode: chdman's .chd)."""
    c = CONVERTER.get(mode)
    return c.output_name(stem, src) if c else stem + ".chd"


# conversion modes (the queue task's "mode"): their label on screen and what they make
CONVERT_LABELS = {c.mode: c.label for c in CONVERTERS}


def convert_words(mode):
    """What to say of a conversion of this mode: (queued, running, done, being, waiting),
    e.g. ("CHD queued", "compressing to CHD…", "compressed to CHD", "Being compressed to
    CHD", "Waiting to be compressed to CHD"); a converter's own words when it has some."""
    c = CONVERTER.get(mode)
    if c is not None and c.words:
        return tuple(_i18n.trv(w) for w in c.words)
    label = _i18n.trv(c.label) if c is not None else "CHD"
    return (_i18n.tr("%s queued") % label, _i18n.tr("compressing to %s…") % label, _i18n.tr("compressed to %s") % label,
            _i18n.tr("Being compressed to %s") % label, _i18n.tr("Waiting to be compressed to %s") % label)


def needed_to_play(mode):
    """A conversion of this mode makes the game startable at all (a package disc's
    launcher): until it's done the game isn't ready to play. Only once its tool is
    here: before that the file couldn't be read, and it may be an ordinary game."""
    c = CONVERTER.get(mode)
    # (without its tool nothing was told of the file yet: an ordinary disc is queued too, and plays)
    return c is not None and bool(c.words) and (c.never_plays or c.tool is None or c.tool.installed() is not None)


_NOTE_TAG = re.compile(r"^(?:SKIP|FAIL|STOPPED|WAIT)\s+(?:(?:%s)\s+)?" % "|".join(
    re.escape(c.mode) for c in sorted(CONVERTERS, key=lambda c: -len(c.mode))))
_NOTE_RC = re.compile(r"^/.*? rc=-?\d+\s*", re.S)


def conversion_reason(msg):
    """A worker's note (a result's "message") as its reason alone: without the worker's own tag
    ("SKIP z3ds ", "FAIL ") and the file or path in front."""
    msg = _NOTE_TAG.sub("", (msg or "").strip())
    if _NOTE_RC.match(msg):                             # "/userdata/roms/.../Lorem.pkg rc=2 ..."
        return _NOTE_RC.sub("", msg, 1) or _i18n.tr("the converter stopped without saying why")
    if msg.startswith("in use /"):
        return _i18n.tr("a game was running from it")
    head, sep, rest = msg.partition(": ")
    return rest if sep and re.search(r"\.\w{1,5}$", head) else msg       # "Lorem (USA).cue: ..."


def vita_installed(title_id):
    """True when Vita3K has this title id installed: its folder under ux0/app, in the data folder
    Batocera 44 gives it (saves/psvita) or where 43 kept it (system/configs/vita3k)."""
    return any(os.path.isdir(os.path.join(root, "ux0", "app", title_id)) for root in (
        os.path.join(_core.SAVES_ROOT, "psvita"), os.path.join(_core.USERDATA, "system", "configs", "vita3k")))


def vita_not_installed(paths):
    """Why a PS Vita game among paths can't be played yet, or None. ES lists .zip and .psvita
    files, never a .vpk. Vita3K plays only what it has installed, found by the title id in
    [brackets] in the file's name; a file that isn't installed (or has no id) only opens Vita3K's
    installer. The app never installs: that's File > Install in Vita3K, a step it can't do for you."""
    files = [p for p in paths if os.path.isfile(p)]
    if not files:
        return None
    if all(_ext(p) == ".vpk" for p in files):
        return _i18n.tr("ES doesn't list a .vpk: install it in Vita3K first (see the docs)")
    for p in files:
        if _ext(p) in (".zip", ".psvita"):
            stem = os.path.splitext(os.path.basename(p))[0]
            tid = stem[stem.find("[") + 1:stem.rfind("]")] if "[" in stem and "]" in stem else ""
            if _ext(p) == ".psvita" or (tid and vita_installed(tid)):
                return None
            if not tid:
                return _i18n.tr("its name needs the title id in [brackets] once Vita3K has installed it (see the docs)")
            return _i18n.tr("Vita3K has to install it first (see the docs)")
    return None


def ps3_not_installed(paths):
    """Why a PS3 game among paths can't be played yet, or None. ES lists .ps3 folders and .iso, .psn and
    .squashfs files (Batocera 44). A PSN game comes as a .pkg (with its licence, a .rap), or as the folder
    a package installs (PARAM.SFO and USRDIR, no PS3_GAME): RPCS3 boots it only from its own dev_hdd0, once
    installed there, through a .psn file naming its title id. The app doesn't install: see docs/ps3.md."""
    names, psn = [], False
    for p in paths:
        if not os.path.isdir(p):
            names.append(p)
            continue
        try:
            inside = os.listdir(p)
        except OSError:
            continue
        if "PS3_GAME" in inside:
            return None
        if "USRDIR" in inside and "PARAM.SFO" in inside:
            psn = True
        elif _ext(p) == ".ps3":
            return None
        names += [os.path.join(p, n) for n in inside]
    if any(_ext(n) in (".iso", ".psn", ".squashfs") for n in names):
        return None
    if psn or any(_ext(n) == ".pkg" for n in names):
        return _i18n.tr("RPCS3 has to install it first (see the docs)")
    return None


def not_unpacked(system, paths, cfg, state=None):
    """Why a PS4 game among paths can't start: it's still a package, and what's in the way of
    unpacking it. None when it isn't one, or it's unpacked. state: conversions_state() read already.
    Wii U: an eShop title still in its packages, or a .wud/.wux Cemu's keys.txt has no key for.
    3DS: only encrypted dumps, or only a .cia (n3ds_not_playable).
    A PS Vita game Vita3K hasn't installed is told the same way (vita_not_installed), a PSN game
    RPCS3 hasn't (ps3_not_installed), and an Xbox 360 game with nothing ES lists (stfs.x360_not_playable)."""
    paths = [p for p in paths if os.path.exists(p)]
    if system in _tools.WUA_SYSTEMS:
        return _wiiu.wiiu_not_playable(paths)
    if system in Z3DS_SYSTEMS:
        return n3ds_not_playable(paths)
    if system == "psvita":
        return vita_not_installed(paths)
    if system == "ps3":
        return ps3_not_installed(paths)
    if system in _tools.ZAR_SYSTEMS:
        return _stfs.x360_not_playable(paths)
    if system not in _pkg.PKG_SYSTEMS:
        return None
    inside = [n for p in paths if os.path.isdir(p) and _ext(p) not in (".ps4", _pkg.PKG_FOLDER) for n in os.listdir(p)]
    if any(_ext(p) in (".ps4", ".zar", _pkg.PKG_FOLDER) for p in paths + inside):
        return None
    conv = CONVERTER["ps4pkg"]
    several = None
    try:
        src = _pkg.game_package(paths)
    except _pkg.PkgSeveral as e:
        src, several = "", str(e)
    except _pkg.PkgError as e:
        return str(e)
    if src is None:
        return None
    if not conv.tool.supported():
        return conv.tool.unfit() or _i18n.trv(conv.tool.help["cpu"])
    if not _config.config_value(cfg, conv.setting):
        return _i18n.tr("turn on %s in Settings, then use Compress games") % _i18n.trv(conv.setting_name)
    if several:
        return several
    state = state or conversions_state()
    if any(isinstance(t, dict) and src in (t.get("sources") or ()) for _, t in state["queue"]):
        return _i18n.tr("it's queued: it plays once it's unpacked")
    for e in reversed(state["results"]):
        if isinstance(e, dict) and src in (e.get("sources") or ()):
            if e.get("result") in ("failed", "skipped") and e.get("message"):
                return conversion_reason(e["message"])
            break
    return _i18n.tr("not unpacked yet: use Compress games (On this box)")


CONVERT_OUTPUTS = {c.mode: c.outputs for c in CONVERTERS}


def _published_current():
    try:
        with open(_core.chd_current_path()) as f:
            cur = json.load(f)
    except (OSError, ValueError):
        return {}
    return cur if isinstance(cur, dict) else {}


def _worker_alive(pid):
    """True while pid is a running rb_chd.py: a killed one's is gone, or a zombie
    (an empty cmdline) until the app that started it reaps it, or another program's."""
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            return b"rb_chd" in f.read()
    except (OSError, ValueError, TypeError, OverflowError):
        if not os.path.isdir("/proc/self"):
            return True                      # no /proc to tell by: trust the file
        return False


def conversion_current():
    """chd-current.json, the task the conversion worker is on ({} when idle), or {}
    when the worker that wrote it is gone (killed or crashed mid-task: the task is
    still queued, and conversion_worker_gone() says to start one again). A file
    without "pid" (an older worker) is trusted."""
    cur = _published_current()
    if cur.get("pid") is not None and not _worker_alive(cur["pid"]):
        return {}
    return cur


def conversion_worker_gone():
    """True when chd-current.json names a worker that's no longer running (it
    died mid-task): the caller starts one again; the new one clears the file."""
    cur = _published_current()
    return bool(cur.get("task")) and cur.get("pid") is not None and not _worker_alive(cur["pid"])


def chd_status(task_name, library=None, rom_id=None, mode=None):
    """Where a download's conversion stands: "queued", "compressing", "done",
    or None (no task / gave up — the original files stay). mode: the task's
    conversion (any when unknown), for recognising its output."""
    if not task_name:
        return None
    if conversion_current().get("task") == task_name:
        return "compressing"
    if os.path.exists(os.path.join(_core.CHD_QUEUE_DIR, task_name)):
        return "queued"
    if library is not None and rom_id is not None:
        rec = library.snapshot().get(str(rom_id)) or {}
        outs = CONVERT_OUTPUTS.get(mode) or tuple(e for v in CONVERT_OUTPUTS.values() for e in v)
        paths, conv = list(rec.get("paths", [])), CONVERTER.get(mode)
        if conv is not None and conv.in_place:
            paths += list(rec.get("files") or {})          # (a folder game's files keep their place in it)
        made = [p for p in paths if p.lower().endswith(outs) and os.path.exists(p)]
        if made and not any(_still_to_do(p) for p in made):
            return "done"
    return None


def _still_to_do(path):
    """A file whose conversion keeps its name (Switch .nsz) that wasn't converted: given up or skipped."""
    c = output_converter(path)
    if c is None or not c.in_place:
        return False
    try:
        c.check(path)
    except CHECK_ERRORS as e:
        return not getattr(e, "quiet", False)
    return True


def conversions_pending():
    """True when the conversion queue holds a task (any mode: the worker
    re-checks per task whether that conversion is still turned on)."""
    try:
        return any(t.endswith(".json") for t in os.listdir(_core.CHD_QUEUE_DIR))
    except OSError:
        return False


def conversions_waiting():
    """How many tasks the conversion queue holds (names only: the Downloads
    screen asks every second, and the queue can hold thousands)."""
    try:
        return sum(1 for t in os.listdir(_core.CHD_QUEUE_DIR) if t.endswith(".json"))
    except OSError:
        return 0


def conversions_state(recent=60):
    """What the conversion worker (rb_chd.py) has published, as plain data:
    "current": chd-current.json, the task it's converting now (task, since,
    file, step, pct; {} when idle); "queue": [(name, task)] for each waiting
    *.json task in queue order, task None when its file can't be read
    (half-written, or taken meanwhile); "results": the last `recent` lines of
    chd-results.jsonl, oldest first. A missing or unreadable file reads as
    empty; so does the task of a worker that died on it (conversion_current)."""
    cur = conversion_current()
    try:
        names = sorted(n for n in os.listdir(_core.CHD_QUEUE_DIR) if n.endswith(".json"))
    except OSError:
        names = []
    queue = []
    for n in names:
        try:
            with open(os.path.join(_core.CHD_QUEUE_DIR, n)) as f:
                queue.append((n, json.load(f)))
        except (OSError, ValueError):
            queue.append((n, None))
    try:
        with open(_core.chd_results_path()) as f:
            results = [json.loads(l) for l in f.readlines()[-recent:] if l.strip()]
    except (OSError, ValueError):
        results = []
    return {"current": cur, "queue": queue, "results": results}


def _hold_path():
    return os.path.join(_core.DATA_DIR, "chd-hold")      # there: the worker pauses (Activity's Pause)


def _stop_path():
    return os.path.join(_core.DATA_DIR, "chd-stop")      # the task the worker drops, keeping its original


def conversions_held():
    """True while the owner has paused conversions (Activity): the worker freezes its converter
    as it does while a game runs, and starts nothing new."""
    return os.path.exists(_hold_path())


def hold_conversions(on=True):
    """Pause (on) or resume the conversion worker. Kept across restarts until resumed."""
    if on:
        os.makedirs(_core.DATA_DIR, exist_ok=True)
        _core.atomic_write_text(_hold_path(), "%d\n" % time.time())
    else:
        try:
            os.remove(_hold_path())
        except FileNotFoundError:
            pass


def stop_conversion(name):
    """Ask the worker to stop the conversion of queue task `name`: what it made so far goes, the
    original stays, and the task leaves the queue (the results list can queue it again)."""
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    _core.atomic_write_text(_stop_path(), name)


def stop_requested(name):
    """True when stop_conversion(name) asked for it (the worker polls this)."""
    if not name or not os.path.exists(_stop_path()):
        return False
    try:
        with open(_stop_path()) as f:
            return f.read().strip() == name
    except OSError:
        return False


def clear_stop():
    try:
        os.remove(_stop_path())
    except FileNotFoundError:
        pass


# Compress's "after" estimate, for a converter this box hasn't run yet: what its outputs
# usually weigh against their sources (CD images ~60%, GameCube/Wii junk dropped, a .cso
# already compressed, a PS3 folder the same game unpacked).
TYPICAL_RATIO = {"createcd": 0.6, "createdvd": 0.7, "cso": 0.95, "rvz": 0.45, "squashfs": 0.7, "z3ds": 0.6,
                 "zar": 0.7, "wua": 0.4, "wux": 0.4, "ps3": 1.0, "nsz": 1.15, "ps4pkg": 1.0}
_UNITS = {"B": 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}
_OK_SIZES = re.compile(r"\(([\d.]+) (B|KB|MB|GB|TB) -> ([\d.]+) (B|KB|MB|GB|TB)\)\s*$")


def result_sizes(d):
    """(source bytes, output bytes) of a finished conversion (a chd-results.jsonl line): its
    in_size/out_size, or read back from an older line's "OK a -> b  (700.0 MB -> 350.0 MB)";
    None when it didn't finish or doesn't say."""
    if d.get("result") != "ok":
        return None
    if d.get("in_size") and d.get("out_size"):
        return int(d["in_size"]), int(d["out_size"])
    m = _OK_SIZES.search(d.get("message") or "")
    if not m:
        return None
    a, b = float(m.group(1)) * _UNITS[m.group(2)], float(m.group(3)) * _UNITS[m.group(4)]
    return (int(a), int(b)) if a > 0 and b > 0 else None


def conversion_ratios(results):
    """{mode: output bytes / source bytes} over the conversions this box finished."""
    tot = {}
    for d in results:
        sz = result_sizes(d)
        if sz and d.get("mode"):
            t = tot.setdefault(d["mode"], [0, 0])
            t[0] += sz[0]
            t[1] += sz[1]
    return {m: b / a for m, (a, b) in tot.items() if a}


def estimate_after(cands, ratios):
    """(bytes after converting cands, measured): each candidate at its converter's ratio on
    this box (ratios: conversion_ratios), else TYPICAL_RATIO; measured is True when every
    candidate's ratio came from this box."""
    after, measured = 0.0, bool(cands)
    for c in cands:
        r = ratios.get(c.get("mode"))
        if r is None:
            measured = False
            r = TYPICAL_RATIO.get(c.get("mode"), 0.7)
        after += c.get("size", 0) * r
    return int(after), measured


def start_conversions(python=None):
    """Start the conversion worker when the queue holds a task."""
    return conversions_pending() and _core.spawn_detached("rb_chd.py", python)


def _converting_now(name):
    return conversion_current().get("task") == name


def queue_task_first(name):
    """Move a waiting conversion to the front of the queue. False when the
    worker started it meanwhile (renaming it then would run it twice) or it's
    gone (finished, or removed)."""
    if _converting_now(name):
        return False
    try:
        os.replace(os.path.join(_core.CHD_QUEUE_DIR, name),
                   os.path.join(_core.CHD_QUEUE_DIR, "0000000000000-" + name))
        return True
    except FileNotFoundError:
        return False


def drop_queue_task(name):
    """Take a waiting conversion out of the queue (the original stays). False
    when the worker started it meanwhile or it's gone already."""
    if _converting_now(name):
        return False
    try:
        os.remove(os.path.join(_core.CHD_QUEUE_DIR, name))
        return True
    except FileNotFoundError:
        return False


def publish_queue_task(task, name, exclusive=False):
    """Put a conversion task in the queue whole: the worker lists *.json while
    tasks are written, so it's written under a temp name (not .json) and then
    renamed in. exclusive: never replace an existing task of that name (returns
    None then). Returns the task's path."""
    os.makedirs(_core.CHD_QUEUE_DIR, exist_ok=True)
    path = os.path.join(_core.CHD_QUEUE_DIR, name)
    tmp = os.path.join(_core.CHD_QUEUE_DIR, ".%s.%d-%d.tmp" % (name, os.getpid(), threading.get_ident()))
    try:
        with open(tmp, "w") as f:
            json.dump(task, f)
            f.flush()
            os.fsync(f.fileno())
        if exclusive:
            # The planner (rb_chd_plan.queue) names tasks from a millisecond
            # stamp and a counter, so a name can already hold a task from an
            # earlier or concurrent run (the Compress screen and the command
            # line). os.replace would silently overwrite that task and lose its
            # conversion; link refuses a taken name (still publishing the task
            # whole), and the planner tries the next number.
            try:
                os.link(tmp, path)
            except FileExistsError:
                return None
            except OSError:
                # no hard links (exFAT, FAT32 userdata): check, then rename in;
                # two planners would have to pick the same millisecond to clash
                if os.path.exists(path):
                    return None
                os.rename(tmp, path)
        else:
            os.replace(tmp, path)
        return path
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
