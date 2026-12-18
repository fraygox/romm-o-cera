"""The sides of a disk or tape are its parts, as discs are."""
import pytest

import rommlib


@pytest.mark.parametrize("name,base,n", [("Lorem Tape (1987)(Pub)(Side A)", "Lorem Tape (1987)(Pub)", 1),
                                         ("Lorem Tape (Side B)", "Lorem Tape", 2)])
def test_the_sides_of_a_disk_are_its_parts(name, base, n):
    import rb_chd
    assert rommlib.disc_info(name) == (base, n)
    assert rb_chd.disc_title(name) == base
