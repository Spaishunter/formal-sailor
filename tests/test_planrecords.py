"""The plan records (``simulator.viewer.planrecords``): what a planning runner reports to
``eval-policy``, its summary, the weather series' cut and the side files."""

from __future__ import annotations

from dataclasses import fields

import numpy as np
import pytest

from simulator.viewer.planrecords import (COSTS, PLAN_METRICS, SERIES_N, SHAPE, SIDES, ExpectedCells,
                                          PlanRecords, ValueMaps, WindowRecord, read_side, series_hours)


def _records() -> PlanRecords:
    cells = np.array([[0, 0], [0, 1], [1, 1]], dtype=np.int32)
    w = [WindowRecord(issue="2025-03-01T00:00", step=0, pr_lost_exec=0.01, aborted=False, states=100,
                      build_s=2.0, synth_s=0.1, device="numpy", window_steps=16, step_hours=3.0),
         WindowRecord(issue="2025-03-02T00:00", step=8, pr_lost_exec=0.02, aborted=True, states=300,
                      build_s=float("nan"), synth_s=0.3, window_steps=12)]
    states = ExpectedCells.from_peaks(cells, [(0.0, np.array([0.9, 0.0005, 0.2])), (24.0, np.array([0.0, 0.5, 0.5]))])
    values = ValueMaps(hours=np.array([0.0, 3.0, 24.0]), cells=cells,
                       values=np.array([[0.5, 0.0, 0.1], [0.6, 0.0, 0.2], [0.0, 0.7, 0.8]], np.float32))
    return PlanRecords(w, monitor_steps=4, states=states, values=values)


def test_summary_means_the_costs_and_takes_the_shape_of_the_first_window():
    s = _records().summary()
    assert s["replans"] == 2 and s["monitor_steps"] == 4 and s["aborted_windows"] == 1
    assert s["pred_loss"] == pytest.approx(1 - 0.99 * 0.98)
    assert s["states"] == 200 and s["build_s"] == 2.0 and s["synth_s"] == pytest.approx(0.2)
    assert s["edges"] is None                                   # recorded by no window
    assert s["window_steps"] == 16 and s["device"] == "numpy"   # shape of the first replan
    assert set(s) == {"replans", "monitor_steps", "aborted_windows", "pred_loss", "device", *COSTS, *SHAPE}
    assert PlanRecords().summary() is None


def test_plan_metrics_read_the_summary():
    keys = set(_records().summary())
    assert all(m.key in keys for m in PLAN_METRICS)
    names = {f.name for f in fields(WindowRecord)}
    assert set(COSTS) <= names and set(SHAPE) <= names
    with pytest.raises(TypeError):
        WindowRecord(bogus=1)                                   # a producer's unknown key fails at once


def test_expected_cells_keep_the_likely_ones():
    st = _records().states
    assert st.hours.tolist() == [0.0, 0.0, 24.0, 24.0]          # 0.0005 is below the floor
    assert st.iy.dtype == np.int32 and st.p.tolist() == [0.9, 0.2, 0.5, 0.5]


def test_value_maps_are_cut_to_the_series_moments():
    cols = _records().values.series(hours=24.0)
    when = series_hours(24.0)
    assert len(when) == SERIES_N and cols["moment"].max() == SERIES_N - 1
    first = cols["moment"] == 0                                 # departure: the step at 0 h
    assert cols["hours"][first].tolist() == [0.0, 0.0] and cols["value"][first].tolist() == pytest.approx([0.5, 0.1])
    last = cols["moment"] == SERIES_N - 1                       # the end: the step at 24 h
    assert cols["hours"][last].tolist() == [24.0, 24.0]
    assert ValueMaps(np.array([5.0]), np.zeros((1, 2)), np.ones((1, 1))).series(1.0) == {}   # no step yet


def test_side_files_round_trip(tmp_path):
    rec = _records()
    rec.write(lambda kind: tmp_path / f"ep_{kind}.parquet", hours=24.0)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(f"ep_{k}.parquet" for k in SIDES)
    w = read_side(tmp_path / "ep_windows.parquet", "windows")
    assert w.height == 2 and set(w.columns) == {f.name for f in fields(WindowRecord)}
    assert read_side(tmp_path / "ep_states.parquet", "states")["p"].to_list() == rec.states.p.tolist()
    assert read_side(tmp_path / "ep_values.parquet", "values").height == rec.values.series(24.0)["moment"].size
    assert read_side(tmp_path / "missing.parquet", "states") is None
    import polars as pl
    pl.DataFrame({"hours": [0.0], "value": [1.0]}).write_parquet(tmp_path / "old_values.parquet")
    assert read_side(tmp_path / "old_values.parquet", "values") is None   # from before the series' moments
    with pytest.raises(ValueError):
        read_side(tmp_path / "ep_windows.parquet", "plans")
    PlanRecords().write(lambda kind: tmp_path / "empty" / kind, hours=1.0)  # nothing to write: no file
    assert not (tmp_path / "empty").exists()
