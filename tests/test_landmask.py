import numpy as np
import pytest

from simulator.mapbuilder.grid import GridSpec
from simulator.mapbuilder.landmask import land_fraction, land_mask, samples_per_side


def test_florida_atlantic_coastline():
    # 11 x 11 cells of 3 km (33 km square) around Stuart / St. Lucie Inlet, FL.
    # The coast runs roughly NNW between 80.30 W and 80.15 W, so the western
    # columns are mainland, the eastern columns open Atlantic, mixed in between.
    g = GridSpec(27.2, -80.2, cell_km=3.0, size=11)
    frac = land_fraction(g)
    mask = land_mask(frac)
    assert mask[:, :2].all(), "westernmost columns should be Florida mainland"
    assert not mask[:, -3:].any(), "eastern columns should be Atlantic"
    assert frac[:, -2:].max() == 0.0
    # The coast moves east going south: more land in the southern half.
    assert mask[:5].sum() > mask[-5:].sum()
    # Coastal cells are mixed and the 0.5 rule decides them.
    mixed = (frac > 0) & (frac < 1)
    assert mixed.sum() >= 11
    assert np.array_equal(mask[mixed], frac[mixed] > 0.5)


def test_open_gulf_is_all_water_and_inland_is_all_land():
    sea = land_fraction(GridSpec(26.5, -91.0, cell_km=5.0, size=6))
    inland = land_fraction(GridSpec(27.8, -81.6, cell_km=5.0, size=6))
    assert sea.max() == 0.0
    assert inland.min() > 0.9


def test_virgin_islands_have_small_islands():
    frac = land_fraction(GridSpec(18.40, -64.57, cell_km=2.0, size=30))
    mask = land_mask(frac)
    assert 0 < mask.mean() < 0.5
    assert ((frac > 0) & (frac < 1)).any(), "coastal cells should be mixed"


def test_threshold_rule():
    frac = np.array([[0.0, 0.25, 0.5, 0.51, 1.0]])
    assert land_mask(frac, 0.5).tolist() == [[False, False, False, True, True]]
    assert land_mask(frac, 0.2).tolist() == [[False, True, True, True, True]]
    with pytest.raises(ValueError):
        land_mask(frac, 1.0)


def test_sampling_density():
    assert samples_per_side(0.5) == 5
    assert samples_per_side(5.0) == 10
    assert samples_per_side(50.0) == 40
