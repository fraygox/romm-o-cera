"""A PS Vita game Vita3K hasn't installed isn't "Ready to play": ES lists .zip and .psvita
(never .vpk), and Vita3K starts only what it has installed, found by the [title id] in the file name."""
import os

import rommlib


def _file(name):
    p = os.path.join(rommlib.ROMS_ROOT, "psvita", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write(b"x")
    return p


def _installed(tid, where=("saves", "psvita")):
    os.makedirs(os.path.join(rommlib.USERDATA, *where, "ux0", "app", tid))


def test_a_vpk_is_not_listed_by_es(isolated):
    why = rommlib.not_unpacked("psvita", [_file("Lorem Quest [PCSE00001].vpk")], {})
    assert why and ".vpk" in why and "install it in Vita3K" in why


def test_a_zip_not_installed_needs_vita3k_to_install_it(isolated):
    why = rommlib.not_unpacked("psvita", [_file("Lorem Quest [PCSE00001].zip")], {})
    assert why and why.startswith("Vita3K has to install it first")


def test_a_zip_without_its_title_id_in_the_name(isolated):
    why = rommlib.not_unpacked("psvita", [_file("Lorem Quest (USA).zip")], {})
    assert why and "title id" in why


def test_an_installed_zip_is_ready(isolated):
    p = _file("Lorem Quest [PCSE00001].zip")
    _installed("PCSE00001")
    assert rommlib.not_unpacked("psvita", [p], {}) is None


def test_an_installed_title_on_43_is_found_too(isolated):
    p = _file("Lorem Quest [PCSE00002].zip")
    _installed("PCSE00002", ("system", "configs", "vita3k"))
    assert rommlib.not_unpacked("psvita", [p], {}) is None


def test_a_psvita_file_is_what_es_launches(isolated):
    assert rommlib.not_unpacked("psvita", [_file("Lorem Quest [PCSE00003].psvita")], {}) is None


def test_other_systems_are_not_asked(isolated):
    assert rommlib.not_unpacked("gba", [_file("Lorem.zip")], {}) is None
