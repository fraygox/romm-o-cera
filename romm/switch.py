"""Nintendo Switch .nsz and .xcz: a solid one is rewritten block-compressed, the only kind Eden plays."""
import ctypes
import hashlib
import os
import struct
from concurrent.futures import ThreadPoolExecutor

from . import i18n as _i18n

# ---------------------------------------------------------- .nsz (NCZ in a PFS0)
# An .nsz is an .nsp (a PFS0 archive) whose big NCAs are stored as NCZ: the
# NCA's first 0x4000 bytes as they are (its encrypted header), a section table
# ("NCZSECTN": each section's offset, size, crypto type, AES key and counter,
# in the clear), then the rest of the NCA *decrypted* and zstd-compressed.
# "Solid" NCZ is one zstd stream over all of it; "block" NCZ ("NCZBLOCK"
# header) is independent blocks a reader can seek in. Eden plays only block NCZ
# (core/crypto/ncz_decompressor.cpp: solid is skipped, "only NCZBLOCK is
# supported for play"), so a solid .nsz never starts in it.
#
# A solid NCZ becomes a block one without any keys: the section keys it needs
# to rebuild the NCA are in the NCZ itself, and the body stays decrypted. The
# blocks are written the way nsz's BlockCompressor writes them (nsz -B: header
# version 2, type 1; a block that doesn't shrink is stored as it is). Each NCA
# is checked whole, before and after: re-encrypted with its own section keys,
# its SHA-256 must start with the NCA's id (its file name).
#
# An .xcz is the same for a cartridge image (.xci): the cartridge's header, then
# an HFS0 archive of partitions, each an HFS0 archive itself, the game's NCAs in
# "secure". The cartridge's header is signed and stays as it is, as nsz leaves it.

NCZ_HEADER = 0x4000                  # the NCA's own bytes, kept as they are
NCZ_SECTIONS = b"NCZSECTN"
NCZ_BLOCK = b"NCZBLOCK"
NSZ_BLOCK_EXP = 20                       # 1 MiB blocks (nsz's default for -B)
NSZ_BLOCK_LEVEL = 3                       # zstd default; 9-18 save only 1-3 % on Switch data at 2-20x the time
NSZ_EXTS = (".nsz", ".xcz")
NSZ_SYSTEMS = {"switch"}
NSZ_READ = 1 << 20
_NSZ_SECTION_MAX = 0x10000               # Eden's cap (an update's BKTR data has thousands)


REWRITE_TEMP = ".rb-new-"


def rewrite_temp(path):
    """Where a file's rewrite is written before it takes its place: never <name>.part, which is a
    download's of that same file (paused, or running meanwhile)."""
    folder, name = os.path.split(path)
    if len(os.fsencode(name)) > 240:             # (a file name is 255 bytes at most)
        name = hashlib.sha1(os.fsencode(name)).hexdigest() + os.path.splitext(name)[1]
    return os.path.join(folder, REWRITE_TEMP + name + ".part")


class SwitchError(Exception):
    """An .nsz or .xcz that can't be rewritten (not one, nothing solid in it) or a damaged one.
    quiet: it just isn't one to rewrite (already block-compressed): not listed as skipped."""

    def __init__(self, msg, quiet=False):
        super().__init__(msg)
        self.quiet = quiet


# ---------------------------------------------------------- libzstd (ctypes)

class _ZInBuf(ctypes.Structure):
    _fields_ = [("src", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


class _ZOutBuf(ctypes.Structure):
    _fields_ = [("dst", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


_NSZ_LIB = []


def _nsz_zstd():
    """The box's libzstd with what this needs (one-shot calls and the stream
    decoder), or None. Bound here, not through Z3DS's: no sibling import."""
    if not _NSZ_LIB:
        c = ctypes
        lib = None
        for name in ("libzstd.so.1", "libzstd.so"):
            try:
                lib = c.CDLL(name)
                break
            except OSError:
                continue
        if lib is not None:
            try:
                lib.ZSTD_compressBound.restype = c.c_size_t
                lib.ZSTD_compressBound.argtypes = [c.c_size_t]
                lib.ZSTD_compress.restype = c.c_size_t
                lib.ZSTD_compress.argtypes = [c.c_void_p, c.c_size_t, c.c_char_p, c.c_size_t, c.c_int]
                lib.ZSTD_decompress.restype = c.c_size_t
                lib.ZSTD_decompress.argtypes = [c.c_void_p, c.c_size_t, c.c_char_p, c.c_size_t]
                lib.ZSTD_isError.restype = c.c_uint
                lib.ZSTD_isError.argtypes = [c.c_size_t]
                lib.ZSTD_createDStream.restype = c.c_void_p
                lib.ZSTD_freeDStream.argtypes = [c.c_void_p]
                lib.ZSTD_DCtx_setParameter.restype = c.c_size_t
                lib.ZSTD_DCtx_setParameter.argtypes = [c.c_void_p, c.c_int, c.c_int]
                lib.ZSTD_decompressStream.restype = c.c_size_t
                lib.ZSTD_decompressStream.argtypes = [c.c_void_p, c.POINTER(_ZOutBuf), c.POINTER(_ZInBuf)]
            except AttributeError:               # (a libzstd older than 1.4: no DCtx parameters)
                lib = None
        _NSZ_LIB.append(lib)
    return _NSZ_LIB[0]


def nsz_supported():
    """libzstd (with its stream decoder) and AES are here."""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher  # noqa: F401
    except ImportError:
        return False
    return _nsz_zstd() is not None


# ---------------------------------------------------------- reading the containers

class _List:
    """One file list in the container: where its header is, how long that is (the files' offsets
    count from its end), an entry's size, and its files as (name, offset in the file, size, index)."""

    def __init__(self, f, at, end):
        f.seek(at)
        h = f.read(0x10)
        if len(h) < 0x10 or h[:4] not in (b"PFS0", b"HFS0"):
            raise SwitchError(_i18n.tr("not a Switch game file"))
        self.at, self.entry = at, 0x18 if h[:4] == b"PFS0" else 0x40
        n, strsz = struct.unpack_from("<II", h, 4)
        if n > 4096 or strsz > (1 << 20):
            raise SwitchError(_i18n.tr("damaged file list"))
        rest = f.read(n * self.entry + strsz)
        if len(rest) != n * self.entry + strsz:
            raise SwitchError(_i18n.tr("damaged file list"))
        self.head = h + rest
        self.base = at + len(self.head)
        strtab = rest[n * self.entry:]
        self.files = []
        for i in range(n):
            off, size, so = struct.unpack_from("<QQI", rest, i * self.entry)
            if so >= strsz:
                raise SwitchError(_i18n.tr("damaged file list"))
            name = strtab[so:strtab.index(b"\0", so) if b"\0" in strtab[so:] else strsz].decode("utf-8", "replace")
            if self.base + off + size > end:
                raise SwitchError(_i18n.tr("cut short (%s ends past the end of the file)") % name)
            self.files.append((name, self.base + off, size, i))


def _xci_start(f):
    """Where the cartridge header is in an .xci/.xcz (0, or after a 0x1000 key area), else None."""
    f.seek(0)
    if f.read(4) == b"PFS0":
        return None
    for at in (0, 0x1000):
        f.seek(at + 0x100)
        if f.read(4) == b"HEAD":
            return at
    return None


def nsz_lists(f):
    """_read_lists; a garbled file (an offset nothing can seek to, a header cut short) is a SwitchError."""
    try:
        return _read_lists(f)
    except (struct.error, ValueError, OverflowError):
        raise SwitchError(_i18n.tr("damaged file list")) from None


def _read_lists(f):
    """The container's file lists: [list] for an .nsz (a PFS0); for an .xcz (a cartridge image) the
    root one, whose files are its partitions, then each partition's own. A partition without one
    is left empty by nsz, and no game has its files anywhere but in "secure"."""
    end = os.fstat(f.fileno()).st_size
    card = _xci_start(f)
    if card is None:
        out = [_List(f, 0, end)]
    else:
        f.seek(card + 0x130)
        root = _List(f, card + struct.unpack("<Q", f.read(8))[0], end)
        out = [root]
        for name, off, size, _ in root.files:
            f.seek(off)
            if name == "secure" or (size >= 0x10 and f.read(4) == b"HFS0"):
                out.append(_List(f, off, off + size))
        if not any(n == "secure" for n, _, _, _ in root.files):
            raise SwitchError(_i18n.tr("damaged cartridge image (no secure partition)"))
    if not any(lst.files for lst in (out if card is None else out[1:])):
        raise SwitchError(_i18n.tr("damaged file list"))
    return out


def _leaves(lists):
    """Every file in the container, as (name, offset, size, (list number, index)), in file order."""
    inner = range(len(lists)) if len(lists) == 1 else range(1, len(lists))
    out = sorted(((n, o, s, (k, i)) for k in inner for n, o, s, i in lists[k].files), key=lambda e: e[1])
    for (_, o, s, _), (name, o2, _, _) in zip(out, out[1:]):
        if o + s > o2:
            raise SwitchError(_i18n.tr("damaged file list (%s overlaps another file)") % name)
    return out


def ncz_info(f, off, size):
    """An NCZ inside the file: {"sections": [(offset, size, crypto, key, counter)]
    (a gap before the first one as an unencrypted section, as nsz and Eden do),
    "table": its raw section table, "body": the NCA bytes after the header it
    holds, "block": the block header or None (solid), "payload": where the zstd
    data starts}."""
    if size < NCZ_HEADER + 16:
        raise SwitchError(_i18n.tr("damaged NCZ"))
    f.seek(off + NCZ_HEADER)
    h = f.read(16)
    if h[:8] != NCZ_SECTIONS:
        raise SwitchError(_i18n.tr("damaged NCZ (no section table)"))
    count = struct.unpack_from("<Q", h, 8)[0]
    if count == 0 or count > _NSZ_SECTION_MAX or NCZ_HEADER + 16 + count * 0x40 > size:
        raise SwitchError(_i18n.tr("damaged NCZ section table"))
    table = f.read(count * 0x40)
    secs = []
    for i in range(count):
        o, s, ct = struct.unpack_from("<QQQ", table, i * 0x40)
        secs.append((o, s, ct, table[i * 0x40 + 0x20:i * 0x40 + 0x30], table[i * 0x40 + 0x30:i * 0x40 + 0x40]))
    if secs[0][0] > NCZ_HEADER:
        secs.insert(0, (NCZ_HEADER, secs[0][0] - NCZ_HEADER, 1, b"", b""))
    body = 0
    for o, s, _, _, _ in secs:
        begin = max(o, NCZ_HEADER)
        body += max(o + s, begin) - begin
    start = off + NCZ_HEADER + 16 + count * 0x40
    f.seek(start)
    bh = f.read(0x18)
    block = None
    payload = start
    if bh[:8] == NCZ_BLOCK and len(bh) == 0x18:
        exp, n = bh[11], struct.unpack_from("<i", bh, 12)[0]
        dsize = struct.unpack_from("<Q", bh, 16)[0]
        if not 14 <= exp <= 32 or n <= 0 or start + 0x18 + n * 4 > off + size:
            raise SwitchError(_i18n.tr("damaged NCZ block header"))
        sizes = struct.unpack("<%dI" % n, f.read(n * 4))
        payload = start + 0x18 + n * 4
        if dsize != body or n != -(-dsize // (1 << exp)) or payload + sum(sizes) != off + size:
            raise SwitchError(_i18n.tr("damaged NCZ block table"))
        block = {"exp": exp, "sizes": sizes, "size": dsize}
    return {"sections": secs, "table": h + table, "body": body, "block": block, "payload": payload}


def nsz_parts(path):
    """(the first file list's header, [(name, offset, size, place, ncz info or None)]) of an .nsz or .xcz."""
    with open(path, "rb") as f:
        lists = nsz_lists(f)
        return lists[0].head, [(n, o, s, i, ncz_info(f, o, s) if n.lower().endswith(".ncz") else None)
                               for n, o, s, i in _leaves(lists)]


def nsz_kind(path):
    """"solid" (an NCZ in it is solid: Eden can't play it), "block", or "plain"
    (no NCZ: an .nsp under another name). SwitchError when it isn't one."""
    _, parts = nsz_parts(path)
    nczs = [p[4] for p in parts if p[4] is not None]
    if any(z["block"] is None for z in nczs):
        return "solid"
    return "block" if nczs else "plain"


def nsz_check(path):
    """For the converter: raises SwitchError unless the .nsz or .xcz holds solid NCZ."""
    kind = nsz_kind(path)
    if kind != "solid":
        raise SwitchError(_i18n.tr("already block-compressed (Eden plays it)") if kind == "block"
                          else _i18n.tr("holds no compressed NCA"), quiet=True)


# ---------------------------------------------------------- the NCA, re-encrypted and hashed

class _NcaHash:
    """Feed it the NCZ body in order; it re-encrypts each CTR section with its own
    key (the counter's high half + the offset / 16, as nsz and Eden do) and
    hashes the NCA as it was. digest() -> hex SHA-256."""

    def __init__(self, header, secs):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        self._mk = lambda key, iv: Cipher(algorithms.AES(key), modes.CTR(iv)).encryptor()
        self.h = hashlib.sha256(header)
        self.spans = []
        for o, s, ct, key, ctr in secs:
            begin = max(o, NCZ_HEADER)
            end = max(o + s, begin)
            if end > begin:
                self.spans.append((begin, end, ct in (3, 4), key, ctr))
        self.i, self.pos, self.enc = 0, self.spans[0][0] if self.spans else 0, None

    def update(self, data):
        mv = memoryview(data)
        while len(mv):
            if self.i >= len(self.spans):
                raise SwitchError(_i18n.tr("more data than its sections hold"))
            begin, end, ctr, key, counter = self.spans[self.i]
            if self.enc is None and ctr:
                if begin % 16:
                    raise SwitchError(_i18n.tr("section not 16-byte aligned"))
                self.enc = self._mk(key, counter[:8] + (begin >> 4).to_bytes(8, "big"))
            n = min(len(mv), end - self.pos)
            piece = mv[:n]
            self.h.update(self.enc.update(piece) if ctr else piece)
            self.pos += n
            mv = mv[n:]
            if self.pos >= end:
                self.i += 1
                self.enc = None
                if self.i < len(self.spans):
                    self.pos = self.spans[self.i][0]

    def digest(self):
        return self.h.hexdigest()


def nca_id(name):
    """The NCA id a file name gives ("<32 hex>.ncz" / ".nca" / ".cnmt.nca"), else None."""
    stem = name.split(".", 1)[0].lower()
    return stem if len(stem) == 32 and all(c in "0123456789abcdef" for c in stem) else None


def _nca_check_id(name, digest):
    want = nca_id(name)
    if want and digest[:32] != want:
        raise SwitchError(_i18n.tr("%(file)s doesn't match its id (SHA-256 %(digest)s…)") % {"file": name, "digest": digest[:16]})


# ---------------------------------------------------------- decoding

def _ncz_solid_body(f, z, end, pause=None):
    """The decompressed body of a solid NCZ, in chunks."""
    lib = _nsz_zstd()
    ds = lib.ZSTD_createDStream()
    if not ds:
        raise SwitchError(_i18n.tr("zstd couldn't start"))
    try:
        lib.ZSTD_DCtx_setParameter(ds, 100, 31)          # ZSTD_d_windowLogMax: nsz's long mode
        f.seek(z["payload"])
        left = end - z["payload"]
        out = ctypes.create_string_buffer(NSZ_READ * 4)
        got = 0
        inb = _ZInBuf()
        src = b""
        while True:
            if pause:
                pause()
            if inb.pos >= inb.size:
                if left <= 0:
                    break
                src = f.read(min(NSZ_READ, left))
                if not src:
                    raise SwitchError(_i18n.tr("cut short"))
                left -= len(src)
                inb.src, inb.size, inb.pos = ctypes.cast(ctypes.c_char_p(src), ctypes.c_void_p), len(src), 0
            while inb.pos < inb.size:
                ob = _ZOutBuf(ctypes.cast(out, ctypes.c_void_p), len(out), 0)
                r = lib.ZSTD_decompressStream(ds, ctypes.byref(ob), ctypes.byref(inb))
                if lib.ZSTD_isError(r):
                    raise SwitchError(_i18n.tr("compressed data damaged (zstd)"))
                if ob.pos:
                    got += ob.pos
                    if got > z["body"]:
                        raise SwitchError(_i18n.tr("decodes to more than its sections hold"))
                    yield out.raw[:ob.pos]
        # flush what zstd still holds
        while True:
            ob = _ZOutBuf(ctypes.cast(out, ctypes.c_void_p), len(out), 0)
            r = lib.ZSTD_decompressStream(ds, ctypes.byref(ob), ctypes.byref(_ZInBuf(None, 0, 0)))
            if lib.ZSTD_isError(r):
                raise SwitchError(_i18n.tr("compressed data damaged (zstd)"))
            if not ob.pos:
                break
            got += ob.pos
            yield out.raw[:ob.pos]
        if got != z["body"]:
            raise SwitchError(_i18n.tr("decodes to %(got)d bytes, its sections hold %(want)d") % {"got": got, "want": z["body"]})
    finally:
        lib.ZSTD_freeDStream(ds)


def _ncz_block_body(f, z, pause=None):
    """The decompressed body of a block NCZ, block by block (as Eden reads it)."""
    lib = _nsz_zstd()
    b = z["block"]
    bs = 1 << b["exp"]
    f.seek(z["payload"])
    n = len(b["sizes"])
    for i, c in enumerate(b["sizes"]):
        if pause:
            pause()
        want = bs if i + 1 < n or b["size"] % bs == 0 else b["size"] % bs
        data = f.read(c)
        if len(data) != c:
            raise SwitchError(_i18n.tr("cut short"))
        if c < want:
            out = ctypes.create_string_buffer(want)
            r = lib.ZSTD_decompress(out, want, data, c)
            if lib.ZSTD_isError(r) or r != want:
                raise SwitchError(_i18n.tr("block %d doesn't decode") % i)
            data = out.raw
        elif c != want:
            raise SwitchError(_i18n.tr("block %d has the wrong size") % i)
        yield data


def _nca_hash_plain(f, off, size, pause=None):
    h = hashlib.sha256()
    f.seek(off)
    left = size
    while left:
        if pause:
            pause()
        d = f.read(min(NSZ_READ * 8, left))
        if not d:
            raise SwitchError(_i18n.tr("cut short"))
        h.update(d)
        left -= len(d)
    return h.hexdigest()


def nsz_verify(path, pause=None, progress=None):
    """Read every NCA of an .nsz or .xcz the way Eden does (block NCZ) or nsz does
    (solid), re-encrypt it, and check its SHA-256 against its id. Returns the
    number of NCAs checked; SwitchError when one is damaged."""
    if _nsz_zstd() is None:
        raise SwitchError(_i18n.tr("libzstd isn't on this system"))
    total = max(1, os.path.getsize(path))
    with open(path, "rb") as f:
        files = _leaves(nsz_lists(f))
        checked = 0
        for name, off, size, _ in files:
            low = name.lower()
            if low.endswith(".ncz"):
                z = ncz_info(f, off, size)
                f.seek(off)
                h = _NcaHash(f.read(NCZ_HEADER), z["sections"])
                body = _ncz_block_body(f, z, pause) if z["block"] else _ncz_solid_body(f, z, off + size, pause)
                for chunk in body:
                    h.update(chunk)
                    if progress:
                        progress(min(1.0, f.tell() / total))
                _nca_check_id(name, h.digest())
                checked += 1
            elif low.endswith(".nca") and nca_id(name):
                _nca_check_id(name, _nca_hash_plain(f, off, size, pause))
                checked += 1
            if progress:
                progress(min(1.0, (off + size) / total))
    return checked


def nsz_quick(path):
    """The layout only (file list, every NCZ's tables, nothing past the end):
    None when it reads, else what's wrong."""
    try:
        nsz_parts(path)
    except (SwitchError, OSError) as e:
        return str(e)
    return None


# ---------------------------------------------------------- solid -> block

def _nsz_pack(lib, level, chunk):
    cap = lib.ZSTD_compressBound(len(chunk))
    buf = ctypes.create_string_buffer(cap)
    n = lib.ZSTD_compress(buf, cap, chunk, len(chunk), level)
    if lib.ZSTD_isError(n):
        raise SwitchError(_i18n.tr("zstd couldn't compress a block"))
    return buf.raw[:n] if n < len(chunk) else bytes(chunk)   # one that doesn't shrink is stored as it is


def nsz_reblock(src, dst, threads=2, pause=None, progress=None, level=NSZ_BLOCK_LEVEL, exp=NSZ_BLOCK_EXP):
    """Write src (an .nsz or .xcz holding solid NCZ) to dst with every solid NCZ
    block-compressed; everything else is copied as it is, and the file lists
    are brought up to date. Every NCA is hashed
    on the way (it must match its id: a damaged original stops here).
    Returns {"ncas": NCAs checked, "rewritten": NCZs made block}."""
    lib = _nsz_zstd()
    if lib is None:
        raise SwitchError(_i18n.tr("libzstd isn't on this system"))
    bs = 1 << exp
    threads = max(1, int(threads))
    total = max(1, os.path.getsize(src))
    done = [0]

    def moved(n):
        done[0] += n
        if progress:
            progress(min(1.0, done[0] / total))
    with open(src, "rb") as f, open(dst, "wb") as o, ThreadPoolExecutor(threads) as ex:
        lists = nsz_lists(f)
        files = _leaves(lists)
        sizes = {}                           # place -> its size now
        grown = []                           # (where a file ended, by how much what follows it has moved)
        ncas = rewritten = 0

        def copy(at, end):
            f.seek(at)
            while at < end:
                if pause:
                    pause()
                d = f.read(min(NSZ_READ * 8, end - at))
                if not d:
                    raise SwitchError(_i18n.tr("cut short"))
                o.write(d)
                at += len(d)
                moved(len(d))
        prev_end = 0
        for name, off, size, idx in files:
            copy(prev_end, off)                                 # headers and padding: kept as they are
            prev_end = off + size
            z = ncz_info(f, off, size) if name.lower().endswith(".ncz") else None
            if z is None or z["block"] is not None:
                # copied as it is (a plain NCA is hashed on the way; a block NCZ is
                # checked with the rest when the copy is verified)
                h = hashlib.sha256() if name.lower().endswith(".nca") and nca_id(name) else None
                f.seek(off)
                left = size
                while left:
                    if pause:
                        pause()
                    d = f.read(min(NSZ_READ * 8, left))
                    if not d:
                        raise SwitchError(_i18n.tr("cut short"))
                    o.write(d)
                    if h is not None:
                        h.update(d)
                    left -= len(d)
                    moved(len(d))
                if h is not None:
                    _nca_check_id(name, h.hexdigest())
                    ncas += 1
                continue
            # a solid NCZ: header and section table as they are, then the body in blocks
            start = o.tell()
            f.seek(off)
            hdr = f.read(NCZ_HEADER)
            o.write(hdr + z["table"])
            n = -(-z["body"] // bs)
            if n == 0:
                raise SwitchError(_i18n.tr("%s is empty") % name)
            o.write(NCZ_BLOCK + bytes([2, 1, 0, exp]) + struct.pack("<iQ", n, z["body"]))
            table_at = o.tell()
            o.write(b"\0" * (n * 4))
            nh = _NcaHash(hdr, z["sections"])
            csizes = []
            pend = []
            cur = bytearray()
            last = [z["payload"]]

            def drain(keep):
                while len(pend) > keep:
                    b = pend.pop(0).result()
                    o.write(b)
                    csizes.append(len(b))
            for chunk in _ncz_solid_body(f, z, off + size, pause):
                nh.update(chunk)
                cur += chunk
                while len(cur) >= bs:
                    pend.append(ex.submit(_nsz_pack, lib, level, bytes(cur[:bs])))
                    del cur[:bs]
                    drain(threads * 4)
                pos = f.tell()
                moved(pos - last[0])
                last[0] = pos
            if cur:
                pend.append(ex.submit(_nsz_pack, lib, level, bytes(cur)))
            drain(0)
            moved(off + size - last[0])
            if len(csizes) != n:
                raise SwitchError(_i18n.tr("%(file)s: %(got)d blocks, expected %(want)d") % {"file": name, "got": len(csizes), "want": n})
            _nca_check_id(name, nh.digest())
            end = o.tell()
            o.seek(table_at)
            o.write(struct.pack("<%dI" % n, *csizes))
            o.seek(end)
            sizes[idx] = end - start
            if len(lists) > 1:                                  # a cartridge's parts start on 0x200 boundaries
                o.write(b"\0" * (-(end - start - size) % 0x200))
            grown.append((prev_end, o.tell() - prev_end))
            ncas += 1
            rewritten += 1
        if not rewritten:
            raise SwitchError(_i18n.tr("holds no solid NCZ"))
        copy(prev_end, os.fstat(f.fileno()).st_size)

        def now(at):
            """Where what was at `at` is in the copy."""
            return at + next((d for end, d in reversed(grown) if end <= at), 0)
        # the file lists with the new offsets and sizes (names and order unchanged); the partitions'
        # own first, as the root one may hold their headers' hashes
        heads = {}
        for k in reversed(range(len(lists))):
            lst = lists[k]
            hb = bytearray(lst.head)
            for _, off, size, i in lst.files:
                at = 0x10 + i * lst.entry
                new = sizes.get((k, i), size)
                if k == 0 and len(lists) > 1:                   # a partition: as much bigger as its files
                    new = now(off + size) - now(off) if size else 0
                    hashed = struct.unpack_from("<I", hb, at + 0x14)[0]
                    if hashed and off in heads and hashed <= len(heads[off][0]) \
                            and hashlib.sha256(heads[off][1][:hashed]).digest() == bytes(hb[at + 0x20:at + 0x40]):
                        hb[at + 0x20:at + 0x40] = hashlib.sha256(heads[off][0][:hashed]).digest()
                struct.pack_into("<QQ", hb, at, now(off) - now(lst.at) - len(lst.head), new)
            heads[lst.at] = (bytes(hb), lst.head)
            o.seek(now(lst.at))
            o.write(hb)
    if progress:
        progress(1.0)
    return {"ncas": ncas, "rewritten": rewritten}
