import pytest

from elk_tui.layout import FIRST_LED_COLOR, SIDE_COLOR, Layout, zone_regions


def test_counts_and_ccw_from_bottom_left():
    lay = Layout(bottom=4, right=2, top=4, left=2)
    pos = lay.positions()
    assert lay.count == 12 and len(pos) == 12
    assert [p[0] for p in pos] == ["bottom"] * 4 + ["right"] * 2 + ["top"] * 4 + ["left"] * 2
    assert pos[0][1] < pos[1][1]                      # bottom runs left to right


def test_clockwise_from_bottom_left_goes_up_the_left_side_first():
    pos = Layout(bottom=4, right=2, top=4, left=2, direction="cw").positions()
    assert [p[0] for p in pos[:2]] == ["left", "left"]
    assert pos[0][1] > pos[1][1]                      # left runs top->bottom ccw, so cw climbs it
    assert [p[0] for p in pos[2:6]] == ["top"] * 4


@pytest.mark.parametrize("start, first_side", [("bottom-right", "right"), ("top-right", "top"), ("top-left", "left")])
def test_start_corner_ccw(start, first_side):
    assert Layout(bottom=3, right=3, top=3, left=3, start=start).positions()[0][0] == first_side


def test_offset_starts_mid_bottom():
    pos = Layout(bottom=10, right=4, top=10, left=4, offset=5).positions()
    assert pos[0] == ("bottom", 0.55) and pos[-1] == ("bottom", 0.45)


def test_every_led_appears_once_in_any_order():
    base = set(Layout(bottom=5, right=3, top=5, left=3).positions())
    for start in ("bottom-left", "bottom-right", "top-right", "top-left"):
        for d in ("cw", "ccw"):
            for off in (0, 3, 15):
                assert set(Layout(5, 3, 5, 3, start, d, off).positions()) == base


def test_test_pattern():
    lay = Layout(bottom=3, right=2, top=3, left=2)
    pat = lay.test_pattern()
    assert pat[0] == FIRST_LED_COLOR and pat[1] == SIDE_COLOR["bottom"] and pat[3] == SIDE_COLOR["right"]
    assert Layout().test_pattern() == []


def test_zone_regions_sit_on_the_right_edges():
    lay = Layout(bottom=8, right=4, top=8, left=4)
    regions = zone_regions(lay.positions(), 64, 36, depth=0.2)
    for (side, t), (x0, x1, y0, y1) in zip(lay.positions(), regions):
        assert x0 < x1 and y0 < y1
        if side == "bottom":
            assert y1 == 36 and y0 >= 28
        elif side == "top":
            assert y0 == 0 and y1 <= 8
        elif side == "left":
            assert x0 == 0 and x1 <= 13
        else:
            assert x1 == 64 and x0 >= 51
    bottom = [r for (s, _), r in zip(lay.positions(), regions) if s == "bottom"]
    assert bottom[0][0] < bottom[-1][0]               # left to right


def test_zone_regions_stay_inside_letterbox():
    lay = Layout(bottom=8, right=4, top=8, left=4)
    for x0, x1, y0, y1 in zone_regions(lay.positions(), 64, 36, crop=(5, 5, 0, 0)):
        assert 5 <= y0 < y1 <= 31
