import pytest

from hot_potato.vision import crop_bounds, split_into_slots


def test_slots_cover_the_image_and_contain_their_player():
    centres = [0.8, 0.2, 0.5]
    slots = split_into_slots(centres)
    assert slots[0][0] == 0 and slots[-1][1] == 1
    assert all(a <= c <= b for (a, b), c in zip(slots, sorted(centres)))
    assert slots[0][1] == pytest.approx(0.35)


def test_crop_stays_inside_the_image():
    assert crop_bounds((0.0, 0.5)) == (0.0, pytest.approx(0.675))
    assert crop_bounds((0.0, 1.0)) == (0.0, 1.0)
