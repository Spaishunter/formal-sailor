import numpy as np
import pytest

from simulator.mapbuilder.interp import Interpolator, fill_nearest
from simulator.utils.angles import direction_to_uv

SQUARE = np.array([[0.0, 0.0], [10.0, 0.0], [0.0, 10.0], [10.0, 10.0]])


def test_scalar_interpolation_is_linear():
    ip = Interpolator(SQUARE, np.array([[5.0, 5.0], [2.5, 0.0]]))
    vals = np.array([[0.0, 10.0, 0.0, 10.0]])  # f = x
    np.testing.assert_allclose(ip.scalar(vals), [[5.0, 2.5]])


@pytest.mark.parametrize("a, b, expected", [(350, 10, 0), (10, 350, 0), (359, 1, 0), (90, 270, None),
                                            (300, 60, 0), (170, 190, 180)])
def test_direction_interpolation_across_wrap(a, b, expected):
    # Two columns of nodes: west = a deg, east = b deg; target in the middle.
    ip = Interpolator(SQUARE, np.array([[5.0, 5.0]]))
    deg = np.array([[a, b, a, b]], float)
    got = ip.direction(deg)[0, 0]
    if expected is None:
        return  # opposite directions cancel; any angle is acceptable
    assert min(abs(got - expected), 360 - abs(got - expected)) < 1e-6
    # Naive angle averaging would give 180 for (350, 10): make sure we don't.
    if (a, b) == (350, 10):
        assert abs(got - 180) > 90


def test_direction_weighted_by_magnitude():
    ip = Interpolator(SQUARE, np.array([[5.0, 5.0]]))
    deg = np.array([[0, 90, 0, 90]], float)
    strong_north = np.array([[10.0, 1.0, 10.0, 1.0]])
    got = ip.direction(deg, strong_north)[0, 0]
    assert 0 < got < 10  # pulled towards the strong node's direction (0 deg)


def test_nan_vertex_propagates_and_outside_is_nan():
    # 3 x 2 nodes; node 0 at (0, 0) is NaN (e.g. land in the wave model).
    nodes = np.array([[0, 0], [10, 0], [20, 0], [0, 10], [10, 10], [20, 10]], float)
    ip = Interpolator(nodes, np.array([[1.0, 1.0], [19.0, 9.0], [30.0, 30.0]]))
    vals = np.array([[np.nan, 1.0, 1.0, 1.0, 1.0, 1.0]])
    out = ip.scalar(vals)
    assert np.isnan(out[0, 0])  # triangle touching the NaN node
    assert out[0, 1] == pytest.approx(1.0)  # far triangle unaffected
    assert np.isnan(out[0, 2]) and ip.outside.tolist() == [False, False, True]


def test_categorical_uses_nearest_node():
    ip = Interpolator(SQUARE, np.array([[1.0, 1.0], [9.0, 9.5]]))
    np.testing.assert_array_equal(ip.categorical(np.array([[1, 2, 3, 61]])), [[1, 61]])


def test_uv_conventions():
    # Wind FROM the north (0 deg) blows southward: v < 0.
    u, v = direction_to_uv(np.array(10.0), np.array(0.0), "from")
    assert u == pytest.approx(0, abs=1e-9) and v == pytest.approx(-10)
    # Current TO the east (90 deg): u > 0.
    u, v = direction_to_uv(np.array(2.0), np.array(90.0), "to")
    assert u == pytest.approx(2) and v == pytest.approx(0, abs=1e-9)


def test_fill_nearest_reports_and_respects_mask():
    field = np.array([[[1.0, np.nan, np.nan],
                       [np.nan, np.nan, 5.0],
                       [7.0, np.nan, np.nan]]])
    allowed = np.array([[True, True, False],
                        [True, True, True],
                        [True, True, True]])
    xx, yy = np.meshgrid(np.arange(3.0), np.arange(3.0))
    out, filled, rep = fill_nearest(field, allowed, np.c_[xx.ravel(), yy.ravel()])
    assert np.isnan(out[0, 0, 2]), "disallowed (land) cell must stay NaN"
    assert not np.isnan(out[0][allowed]).any()
    assert out[0, 0, 1] == 1.0 and out[0, 1, 2] == 5.0 and out[0, 2, 1] == 7.0
    assert rep.cells == 5 and rep.cell_steps == 5 and rep.unfillable_cell_steps == 0
    assert filled.sum() == 5


def test_fill_nearest_never_invents_data_from_nothing():
    field = np.full((2, 2, 2), np.nan)
    allowed = np.ones((2, 2), bool)
    out, _, rep = fill_nearest(field, allowed, np.array([[0, 0], [1, 0], [0, 1], [1, 1]], float))
    assert np.isnan(out).all()
    assert rep.cells == 0 and rep.unfillable_cell_steps == 8
