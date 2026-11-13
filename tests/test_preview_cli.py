from simulator.mapbuilder import cli
from simulator.mapbuilder.build import build_map
from simulator.mapbuilder.preview import animate, plot_step

from .conftest import kw


def test_preview_and_animation_render(fake_api, build_kwargs, tmp_path):
    ds = build_map("2025-03-01", "2025-03-01", 18.40, -64.57, 3.0, 10, step_hours=6,
                   **kw(build_kwargs))
    png = plot_step(ds, tmp_path / "p.png", time="2025-03-01T12:00")
    gif = animate(ds, tmp_path / "a.gif", fps=2)
    assert png.stat().st_size > 10_000
    assert gif.stat().st_size > 10_000


def test_cli_dry_run_and_errors(fake_api, tmp_path, capsys):
    base = ["build", "--lat", "26.5", "--lon", "-91.0", "--cell-km", "5", "--size", "30",
            "--data-dir", str(tmp_path)]
    assert cli.main(base + ["--start", "2025-03-01", "--end", "2025-03-14", "--dry-run"]) == 0
    assert "weighted calls" in capsys.readouterr().out
    assert cli.main(base + ["--start", "2021-03-01", "--end", "2021-03-02"]) == 2
    assert "2021-10-01" in capsys.readouterr().err
    assert fake_api.calls == 0
