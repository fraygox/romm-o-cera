"""RomM platforms Batocera 44 has a system for."""
import pytest

import rommlib


@pytest.mark.parametrize("slug,system", [("win", "windows"), ("nintendo-dsi", "nds"), ("amstrad-pcw", "pcw"),
                                         ("trs-80", "trs80"), ("trs-80-mc-10", "mc10"), ("c16", "cplus4"),
                                         ("dragon-32-slash-64", "dragon64"), ("pc-6001", "pc60"), ("pc-8000", "pc80"),
                                         ("apf", "apfm1000"), ("naomigd", "naomi"), ("stv", "mame"),
                                         ("advanced-pico-beena", "beena"), ("casio-pv-2000", "pv2000"),
                                         ("epoch-game-pocket-computer", "gamepock"), ("cpet", "pet"),
                                         ("hartung", "gmaster"), ("swancrystal", "wswanc"), ("tandy-vis", "vis"),
                                         ("bk-01", "bk"), ("laser200", "laser310")])
def test_romm_platforms_batocera_44_has_a_system_for(slug, system):
    assert rommlib.platform_system({"fs_slug": slug, "slug": slug}) == system
