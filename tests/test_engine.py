"""Simulator engine: environment sampling, vessels, simulation loop. No network."""

from __future__ import annotations

from typing import ClassVar

import numpy as np
import pytest

from simulator.engine import (VESSELS, Environment, HeadingControl, Saildrone,
                              SaildroneRudder, Simulation, Status, Vessel)
from simulator.engine.vessel import wrap180
from simulator.mapgen.synthetic import synthetic_map


@pytest.fixture
def env():
    return Environment(synthetic_map(size=12, cell_km=5.0, hours=24))


def calm(ds, wind=0.0, current=(0.0, 0.0), waves=0.0, wind_from=0.0):
    """Overwrite a synthetic map with uniform conditions."""
    ds = ds.copy(deep=True)
    rad = np.radians(wind_from)
    ds["wind_speed"][:] = wind
    ds["wind_gusts"][:] = wind
    ds["wind_u"][:] = -wind * np.sin(rad)
    ds["wind_v"][:] = -wind * np.cos(rad)
    sea = ~ds.land_mask.values
    for name, val in [("current_u", current[0]), ("current_v", current[1]),
                      ("wave_height", waves), ("swell_height", 0.0)]:
        a = ds[name].values
        a[:, sea] = val
        ds[name] = (ds[name].dims, a)
    return ds


# --- environment ---------------------------------------------------------------
def test_sample_matches_cell_values_and_land(env):
    ds = env.ds
    s = env.sample(0.0, float(ds.x[3]), float(ds.y[7]))
    assert (s.iy, s.ix, s.in_bounds) == (7, 3, True)
    assert s.wind_speed == pytest.approx(float(ds.wind_speed[0, 7, 3]))
    assert s.wind_from_deg == pytest.approx(float(ds.wind_direction[0, 7, 3]))
    iy, ix = np.argwhere(env.land)[0]
    assert env.sample(0.0, float(ds.x[ix]), float(ds.y[iy])).is_land


def test_time_interpolation_is_linear(env):
    a, b = env.wind_speed[3, 5, 5], env.wind_speed[4, 5, 5]
    x, y = env.x_km[5], env.y_km[5]
    assert env.sample(3.5 * 3600, x, y).wind_speed == pytest.approx((a + b) / 2)


def test_directions_interpolate_across_north(env):
    ds = env.ds.copy(deep=True)
    for i, d in enumerate([350.0, 10.0]):
        r = np.radians(d)
        ds["wind_u"][i] = -5 * np.sin(r)
        ds["wind_v"][i] = -5 * np.cos(r)
        ds["wave_direction"][i] = d
    ds["wave_height"][:2] = ds["wave_height"][0]   # equal weights -> exact midpoint
    s =Environment(ds).sample(1800.0, 0.0, 0.0)
    assert abs(wrap180(s.wind_from_deg)) < 1e-6
    assert abs(wrap180(s.wave_from_deg)) < 1e-6


def test_cell_of_out_of_bounds(env):
    h = env.half_extent_km
    assert env.cell_of(h + 0.1, 0.0)[2] is False
    assert env.cell_of(h - 0.1, -h + 0.1)[:2] == (0, 11)


# --- vessel ---------------------------------------------------------------------
def test_polar_no_go_symmetry_and_cap():
    v = Saildrone()
    assert v.polar_speed(30, 10) == 0.0
    assert v.polar_speed(-30, 10) == 0.0
    assert v.polar_speed(100, 8) == pytest.approx(v.polar_speed(-100, 8))
    assert v.polar_speed(90, 8) > 0
    assert v.polar_speed(90, 100) == v.max_speed_mps


def test_wave_factor_worst_in_head_seas(env):
    s = env.sample(0.0, 30.0, 0.0)
    v = Saildrone()
    head = v.wave_factor(s, s.wave_from_deg)
    following = v.wave_factor(s, s.wave_from_deg + 180)
    assert head < following <= 1.0


def test_damage_probability_grows_with_gusts_and_waves(env):
    ds = calm(env.ds, wind=10)
    s_calm = Environment(ds).sample(0, 30, 0)
    ds["wind_gusts"][:] = 35.0
    s_storm = Environment(ds).sample(0, 30, 0)
    v = Saildrone()
    p0, p1 = v.damage_probability(s_calm, 3600), v.damage_probability(s_storm, 3600)
    assert 0 < p0 < 0.01 < p1 <= 1


def test_heading_control_turn_rate_and_shortest_way(env):
    v = Saildrone(heading_deg=350)
    v.set_control("heading", 20)
    s = env.sample(0, 30, 0)
    v.step(s, 5.0)
    assert wrap180(v.heading_deg - (350 + 5 * v.max_turn_rate_dps)) == pytest.approx(0)
    for _ in range(100):
        v.step(s, 5.0)
    assert v.heading_deg == pytest.approx(20)


def test_controls_wrap_clip_and_reset():
    v = Saildrone(heading_deg=0)
    v.nudge_control("heading", -1)
    assert v.get_control("heading") == pytest.approx(355)
    r = SaildroneRudder()
    r.set_control("rudder", 99)
    assert r.get_control("rudder") == r.max_rudder_deg
    spec = r.control_spec("rudder")
    assert spec.reset_key is not None
    with pytest.raises(KeyError):
        r.control_spec("heading")


def test_default_buttons_follow_control_specs(env):
    s = env.sample(0, 30, 0)
    r = SaildroneRudder()
    labels = [b.label for b in r.buttons]
    assert labels[:3] == ["rudder -5", "rudder +5", "rudder 0"]
    assert {b.key for b in r.buttons if b.key} == {"left", "right", "down"}
    r.press("rudder +5", s)
    r.press("hard port", s)
    assert r.rudder_deg == -r.max_rudder_deg
    r.press("rudder 0", s)
    assert r.rudder_deg == 0
    with pytest.raises(KeyError):
        r.press("tack", s)


def test_saildrone_buttons_presets_and_tack(env):
    ds = calm(env.ds, wind=8, wind_from=0.0)
    s = Environment(ds).sample(0, 30, 0)
    v = Saildrone(heading_deg=50)              # close-hauled, wind on starboard
    v.press("W", s)
    assert v.get_control("heading") == 270
    v.press("tack", s)                         # mirror 50 across the wind (0) -> 310
    assert v.get_control("heading") == pytest.approx(310)
    assert next(b for b in v.buttons if b.label == "tack").key == "t"


def test_rudder_turns_vessel(env):
    v = SaildroneRudder(heading_deg=0)
    v.set_control("rudder", 15)
    v.step(env.sample(0, 30, 0), 10.0)
    assert 0 < v.heading_deg < 30


def test_base_class_is_abstract():
    with pytest.raises(TypeError):
        Vessel()  # type: ignore[abstract]


def test_custom_vessel_swaps_in(env):
    class Upwinder(HeadingControl):
        name: ClassVar[str] = "upwinder"
        pointing_angle_deg: ClassVar[float] = 20.0

    ds = calm(env.ds, wind=8, wind_from=0.0)
    e = Environment(ds)
    drone = Simulation(e, Saildrone(heading_deg=30), start_xy=(10, 0))
    up = Simulation(e, Upwinder(heading_deg=30), start_xy=(10, 0))
    drone.run(60)
    up.run(60)
    assert drone.y_km == pytest.approx(0.0, abs=1e-9)
    assert up.y_km > 0.5
    assert set(VESSELS) >= {"saildrone", "saildrone-rudder"}


# --- simulation -------------------------------------------------------------------
def test_start_on_land_or_outside_raises(env):
    iy, ix = np.argwhere(env.land)[0]
    with pytest.raises(ValueError, match="land"):
        Simulation(env, Saildrone(), start_xy=(env.x_km[ix], env.y_km[iy]))
    with pytest.raises(ValueError, match="outside"):
        Simulation(env, Saildrone(), start_xy=(1e3, 0))


def test_current_drift_without_wind(env):
    e = Environment(calm(env.ds, current=(0.5, -0.2)))
    sim = Simulation(e, Saildrone(heading_deg=90), start_xy=(10, 0), dt_s=60)
    sim.run(60)
    assert sim.x_km == pytest.approx(10 + 0.5 * 3.6)
    assert sim.y_km == pytest.approx(-0.2 * 3.6)
    assert sim.vessel.speed_mps == 0.0


def test_beam_reach_reaches_polar_speed(env):
    e = Environment(calm(env.ds, wind=6, wind_from=0.0))
    v = Saildrone(heading_deg=90)
    sim = Simulation(e, v, start_xy=(5, 0), dt_s=30)
    sim.run(60)
    assert v.speed_mps == pytest.approx(v.polar_speed(90, 6), rel=1e-3)
    assert sim.cog_deg == pytest.approx(90)
    assert sim.y_km == pytest.approx(0.0, abs=1e-9)


def test_track_records_the_true_wind_angle(env):
    e = Environment(calm(env.ds, wind=6, wind_from=0.0))
    sim = Simulation(e, Saildrone(heading_deg=20), start_xy=(5, 0), dt_s=60)   # 20 deg: in the no-go cone
    sim.run(5)
    assert np.isnan(sim.track[0].twa_deg)                       # no step before the start
    assert [p.twa_deg for p in sim.track[1:]] == pytest.approx([-20.0] * 5)    # wind on the port bow
    assert sim.vessel.speed_mps == 0.0


def test_grounding_and_out_of_bounds(env):
    e = Environment(calm(env.ds, current=(-1.0, 0.0)))
    iy, ix = np.argwhere(e.land)[-1]             # east edge of the island
    start = (e.x_km[ix] + 2 * e.cell_km, e.y_km[iy])
    sim = Simulation(e, Saildrone(), start_xy=start)
    sim.run(10_000)
    assert sim.status is Status.GROUNDED

    e = Environment(calm(env.ds, current=(0.0, 1.0)))
    sim = Simulation(e, Saildrone(), start_xy=(20, 0))
    sim.run(10_000)
    assert sim.status is Status.OUT_OF_BOUNDS
    assert sim.step() is None


def test_end_of_data(env):
    e = Environment(calm(env.ds))
    sim = Simulation(e, Saildrone(), start_xy=(20, 0), dt_s=600)
    n = sim.run(10_000)
    assert sim.status is Status.END_OF_DATA
    assert n == int(e.duration_s / 600)


def test_storm_destroys_vessel_and_seed_is_reproducible(env):
    ds = calm(env.ds, wind=10)
    ds["wind_gusts"][:] = 60.0
    e = Environment(ds)
    runs = []
    for _ in range(2):
        sim = Simulation(e, Saildrone(heading_deg=90), start_xy=(20, 0), seed=7)
        sim.run(10_000)
        runs.append((sim.status, sim.t_s, sim.events))
    assert runs[0][0] is Status.LOST
    assert runs[0] == runs[1]
