"""Package layout: the simulator never depends on the planners, and the
planners' output folders reach the viewer only through the policy registry."""

import ast
import json
from pathlib import Path

import numpy as np
import pytest

from simulator.utils.angles import angle_diff, bearing_deg
from simulator.utils.stats import wilson
from simulator.utils.timeutil import period_mask
from simulator.viewer.policies import find_source, sources

SRC = Path(__file__).resolve().parents[1] / "src"


def _imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
    return out


def test_simulator_never_imports_planners():
    bad = [f"{p.relative_to(SRC)}: {m}" for p in (SRC / "simulator").rglob("*.py")
           for m in _imports(p) if m.split(".")[0] == "planners"]
    assert not bad, bad


def test_utils_import_nothing_but_engine_types():
    for p in (SRC / "simulator" / "utils").glob("*.py"):
        text = p.read_text()
        assert "from ..mapbuilder" not in text and "from ..viewer" not in text, p


def test_both_planners_are_registered():
    assert {s.name for s in sources()} == {"sailor-plan", "sailor-rhplan"}


def test_find_source_by_folder(tmp_path):
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "plan.npz").write_bytes(b"")
    (plan / "summary.json").write_text(json.dumps({"scenario": {}}))
    rh = tmp_path / "rh"
    rh.mkdir()
    (rh / "summary.json").write_text(json.dumps({"scenario": {"window_days": 2}}))
    assert find_source(plan).name == "sailor-plan"
    assert find_source(rh).name == "sailor-rhplan"
    assert find_source(rh).comparisons
    with pytest.raises(ValueError, match="not a policy folder"):
        find_source(tmp_path)


def test_the_sources_answer_for_their_folders(tmp_path):
    """Only a planner reads its own folders: the evaluation asks its source for the scenario
    and a fingerprint (the sha256 of ``summary.json``, the baseline cache's key before the
    source answered it, so cached episodes stay valid)."""
    from simulator.utils.maps import sha256_file
    from simulator.viewer.policies import PolicySource
    rh = tmp_path / "rh"
    rh.mkdir()
    (rh / "summary.json").write_text(json.dumps({"scenario": {"window_days": 2}, "starts": []}))
    src = find_source(rh)
    assert src.scenario(rh) == {"window_days": 2}
    assert src.fingerprint(rh) == sha256_file(rh / "summary.json")
    assert src.scenario(tmp_path) is None and src.fingerprint(tmp_path) is None
    base = PolicySource()                               # the defaults of a source that says nothing
    assert base.comparisons == () and not base.comparisons_scenario_only and base.setting_notes == {}
    assert base.scenario(rh) is None and base.fingerprint(rh) is None
    assert base.describe_settings({"delta": 0.02, "coarsen": True}) == "delta = 0.02, coarsen = true"
    with pytest.raises(NotImplementedError):
        base.matches(rh)
    evaluation = Path(__file__).parents[1] / "src" / "simulator" / "evaluation"
    assert not [p for p in evaluation.rglob("*.py") if "summary.json" in p.read_text(encoding="utf-8")]


def test_angles():
    assert bearing_deg(1.0, 0.0) == pytest.approx(90.0)
    assert bearing_deg(0.0, -1.0) == pytest.approx(180.0)
    np.testing.assert_allclose(bearing_deg(np.array([-1.0, 0.0]), np.array([0.0, 1.0])), [270.0, 0.0])
    assert angle_diff(350.0, 10.0) == pytest.approx(20.0)
    assert angle_diff(0.0, 180.0) == pytest.approx(180.0)


def test_wilson_and_period_mask():
    lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi
    assert np.isnan(wilson(0, 0)[0])
    times = np.arange("2025-03-01", "2025-03-04", dtype="datetime64[h]").astype("datetime64[ns]")
    m = period_mask(times, ("2025-03-02", "2025-03-02"))
    assert m.sum() == 24 and m[24] and not m[23]
