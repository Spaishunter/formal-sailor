import numpy as np
import pytest
from pyproj import Geod

from simulator.mapbuilder.grid import GridSpec

GEOD = Geod(ellps="WGS84")


def _dist_km(lat1, lon1, lat2, lon2):
    _, _, d = GEOD.inv(lon1, lat1, lon2, lat2)
    return np.asarray(d) / 1000.0


@pytest.mark.parametrize("lat0, lon0", [(26.5, -91.0), (27.2, -80.0), (18.40, -64.57)])
def test_odd_grid_centre_cell_is_the_requested_coordinate(lat0, lon0):
    g = GridSpec(lat0, lon0, cell_km=5.0, size=31)
    lat, lon = g.centres_latlon
    assert lat.shape == lon.shape == (31, 31)
    assert lat[15, 15] == pytest.approx(lat0, abs=1e-9)
    assert lon[15, 15] == pytest.approx(lon0, abs=1e-9)


def test_even_grid_is_centred_between_cells():
    g = GridSpec(26.5, -91.0, cell_km=4.0, size=30)
    assert g.x_km[0] == pytest.approx(-58.0)
    assert g.x_km[-1] == pytest.approx(58.0)
    assert g.x_km.mean() == pytest.approx(0.0)
    assert g.extent_km == pytest.approx(120.0)


def test_orientation_rows_go_north_columns_go_east():
    g = GridSpec(26.5, -91.0, cell_km=5.0, size=10)
    lat, lon = g.centres_latlon
    assert np.all(np.diff(lat, axis=0) > 0)
    assert np.all(np.diff(lon, axis=1) > 0)


@pytest.mark.parametrize("cell_km, size", [(1.0, 30), (5.0, 30), (20.0, 30)])
def test_cells_are_square_in_km(cell_km, size):
    g = GridSpec(18.40, -64.57, cell_km=cell_km, size=size)
    lat, lon = g.centres_latlon
    dx = _dist_km(lat[:, :-1], lon[:, :-1], lat[:, 1:], lon[:, 1:])
    dy = _dist_km(lat[:-1, :], lon[:-1, :], lat[1:, :], lon[1:, :])
    # Geodesic spacing of neighbouring centres matches the cell size within 0.5%
    # everywhere, even at 600 km extent.
    np.testing.assert_allclose(dx, cell_km, rtol=5e-3)
    np.testing.assert_allclose(dy, cell_km, rtol=5e-3)


def test_extent_and_bbox_contain_all_cells():
    g = GridSpec(27.2, -80.0, cell_km=5.0, size=30)
    lat, lon = g.centres_latlon
    lat_min, lat_max, lon_min, lon_max = g.bbox
    assert lat_min < lat.min() and lat.max() < lat_max
    assert lon_min < lon.min() and lon.max() < lon_max
    # Outer-edge distance west to east through the centre equals the extent.
    assert _dist_km(27.2, lon_min, 27.2, lon_max) == pytest.approx(150.0, rel=0.01)


def test_subcell_samples_stay_inside_their_cell():
    g = GridSpec(26.5, -91.0, cell_km=10.0, size=3)
    slat, slon = g.subcell_latlon(4)
    assert slat.shape == (3, 3, 16)
    sx, sy = g.project(slat, slon)
    xx, yy = np.meshgrid(g.x_km, g.y_km)
    assert np.all(np.abs(sx - xx[..., None]) < 5.0)
    assert np.all(np.abs(sy - yy[..., None]) < 5.0)


@pytest.mark.parametrize("kwargs", [dict(cell_km=0, size=3), dict(cell_km=1, size=0)])
def test_invalid_parameters_raise(kwargs):
    with pytest.raises(ValueError):
        GridSpec(26.5, -91.0, **kwargs)


def test_rectangular_grid_shapes_extent_and_attrs():
    g = GridSpec(36.8, -14.4, 15.0, 8, size_y=3)
    assert (g.nx, g.ny) == (8, 3)
    assert g.x_km.shape == (8,) and g.y_km.shape == (3,)
    assert g.extent_km == 120.0 and g.extent_y_km == 45.0
    lat, lon = g.centres_latlon
    assert lat.shape == (3, 8) and g.subcell_latlon(2)[0].shape == (3, 8, 4)
    lat_min, lat_max, lon_min, lon_max = g.bbox
    assert lat_min <= lat.min() and lat.max() <= lat_max and lon_min <= lon.min() and lon.max() <= lon_max
    a = g.as_attrs()
    assert a["grid_size_y"] == 3 and a["grid_extent_y_km"] == 45.0
    assert GridSpec.from_attrs(a) == g
    square = GridSpec(36.8, -14.4, 15.0, 8)
    assert square.ny == 8 and "grid_size_y" not in square.as_attrs()
    assert GridSpec.from_attrs(square.as_attrs()) == square
    with pytest.raises(ValueError):
        GridSpec(36.8, -14.4, 15.0, 8, size_y=0)
