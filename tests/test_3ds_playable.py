"""3DS games ES can't start as they are: an encrypted dump (Azahar plays decrypted ones only)
and a .cia (an installer: Azahar installs it, then the game opens from its own list). Their
update and DLC in RomM are shown on the game's page, not fetched, where Azahar can't install them
(tests/test_3ds_extras.py has where it can)."""
import os

import rommlib


def _cart(path, crypto=False):
    """A fake CCI: NCSD header, the game's NCCH at 0x4000 (NoCrypto set unless crypto)."""
    data = bytearray(0x5000)
    data[0x100:0x104] = b"NCSD"
    data[0x120:0x124] = (0x4000 // 0x200).to_bytes(4, "little")
    data[0x4100:0x4104] = b"NCCH"
    data[0x4104:0x4108] = (0x1000 // 0x200).to_bytes(4, "little")
    data[0x418F] = 0x00 if crypto else 0x04
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(bytes(data))
    return path


def _cia(path, encrypted=False):
    """A fake CIA: header, cert chain, ticket, then a TMD (RSA-2048 signed) with two contents."""
    up = lambda n: (n + 63) // 64 * 64                      # noqa: E731
    hdr, cert, tik = 0x2020, 0xA00, 0x350
    tmd = bytearray(0x140 + 0xC4 + 64 * 0x24 + 2 * 0x30)
    tmd[0:4] = (0x10004).to_bytes(4, "big")
    tmd[0x140 + 0x9E:0x140 + 0xA0] = (2).to_bytes(2, "big")
    chunks = 0x140 + 0xC4 + 64 * 0x24
    tmd[chunks + 0x30 + 6:chunks + 0x30 + 8] = (0x4001 if encrypted else 0x4000).to_bytes(2, "big")  # 2nd content
    head = bytearray(up(hdr) + up(cert) + up(tik))
    for off, v in ((0, hdr), (8, cert), (12, tik), (16, len(tmd))):
        head[off:off + 4] = v.to_bytes(4, "little")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(bytes(head + tmd) + b"\0" * 0x400)
    return path


def test_decrypted_cart_plays_encrypted_one_does_not(isolated):
    d = os.path.join(rommlib.ROMS_ROOT, "3ds")
    good = _cart(os.path.join(d, "Lorem (USA).3ds"))
    enc = _cart(os.path.join(d, "Ipsum (USA).cci"), crypto=True)
    assert rommlib.not_unpacked("3ds", [good], {}) is None
    why = rommlib.not_unpacked("3ds", [enc], {})
    assert "encrypted" in why and "decrypted" in why
    assert rommlib.not_unpacked("3ds", [enc, good], {}) is None        # one of them plays
    junk = os.path.join(d, "Junk.3ds")
    open(junk, "wb").write(b"\0" * 0x300)
    assert rommlib.not_unpacked("3ds", [junk], {}) is None             # can't be told: no claim
    zc = os.path.join(d, "Dolor (USA).zcci")
    open(zc, "wb").write(b"Z3DS")
    assert rommlib.not_unpacked("3ds", [zc], {}) is None


def test_a_cia_must_be_installed_and_an_encrypted_one_cannot(isolated):
    d = os.path.join(rommlib.ROMS_ROOT, "3ds")
    cia = _cia(os.path.join(d, "Lorem (USA).cia"))
    assert rommlib.cia_encrypted(cia) is False
    why = rommlib.not_unpacked("3ds", [cia], {})
    assert ".cia" in why and "install" in why and "Azahar" in why
    enc = _cia(os.path.join(d, "Ipsum (USA).cia"), encrypted=True)
    assert rommlib.cia_encrypted(enc) is True
    assert "encrypted .cia" in rommlib.not_unpacked("3ds", [enc], {})
    # in a game's folder, beside a decrypted cart: the cart plays
    folder = os.path.join(d, "Dolor (USA)")
    _cia(os.path.join(folder, "Dolor (USA).cia"))
    assert "install" in rommlib.not_unpacked("3ds", [folder], {})
    _cart(os.path.join(folder, "Dolor (USA).3ds"))
    assert rommlib.not_unpacked("3ds", [folder], {}) is None
    # not a CIA at all: nothing claimed about its encryption
    bad = os.path.join(d, "Bad.cia")
    open(bad, "wb").write(b"\0" * 10)
    assert rommlib.cia_encrypted(bad) is False


def test_3ds_update_and_dlc_are_shown_not_fetched_where_azahar_cant_install_them():
    rom = {"files": [{"id": 1, "file_name": "Lorem.3ds", "category": "game"},
                     {"id": 2, "file_name": "Lorem v1.2.cia", "category": "update", "file_size_bytes": 10},
                     {"id": 3, "file_name": "Lorem Pack.cia", "category": "DLC", "file_size_bytes": 5}]}
    assert rommlib.romm_extra_files(rom, "3ds") == []
    shown = rommlib.romm_extras_shown(rom, "3ds")
    assert [f["id"] for f in shown] == [2, 3]
    assert rommlib.extras_about(shown) == "Update and 1 DLC" and rommlib.extras_bytes(shown) == 15
