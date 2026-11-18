"""Matplotlib previews of a map dataset: one time step, or an animation."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import xarray as xr  # noqa: E402
from matplotlib.animation import FFMpegWriter, FuncAnimation, PillowWriter  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402

from ..utils.angles import to_components  # noqa: E402

LAND_CMAP = ListedColormap([(0, 0, 0, 0), (0.55, 0.5, 0.42, 1.0)])

PANELS = [
    # (title, colour variable, arrow u, arrow v, colormap)
    ("Wind at 10 m", "wind_speed", "wind_u", "wind_v", "viridis"),
    ("Significant wave height", "wave_height", None, None, "Blues"),
    ("Surface current", "current_speed", "current_u", "current_v", "magma"),
]


def _edges(c: np.ndarray) -> np.ndarray:
    d = c[1] - c[0] if len(c) > 1 else 1.0
    return np.r_[c - d / 2, c[-1] + d / 2]


def _arrows(ds: xr.Dataset, name_u, name_v, t: int, colour_var: str):
    if name_u is not None:
        return ds[name_u].values[t], ds[name_v].values[t]
    # Waves: arrows show the propagation direction (opposite of "from").
    return to_components(ds["wave_direction"].values[t] + 180.0, ds[colour_var].values[t])


def _time_index(ds: xr.Dataset, time: str | None, index: int | None) -> int:
    if time is not None:
        return int(np.argmin(np.abs(ds.time.values - np.datetime64(time))))
    i = 0 if index is None else index
    if not -ds.sizes["time"] <= i < ds.sizes["time"]:
        raise IndexError(f"time index {i} out of range 0..{ds.sizes['time'] - 1}")
    return i % ds.sizes["time"]


class _Figure:
    def __init__(self, ds: xr.Dataset, t: int):
        self.ds = ds
        x, y = ds.x.values, ds.y.values
        xe, ye = _edges(x), _edges(y)
        stride = max(1, len(x) // 15)
        self.sl = (slice(None, None, stride), slice(None, None, stride))
        land = ds.land_mask.values.astype(float)
        self.fig, axes = plt.subplots(2, 2, figsize=(11, 10), constrained_layout=True)
        axes = axes.ravel()

        ax = axes[0]
        im = ax.pcolormesh(xe, ye, ds.land_fraction.values, cmap="Greys", vmin=0, vmax=1)
        ax.contour(x, y, land, levels=[0.5], colors="crimson", linewidths=1)
        self.fig.colorbar(im, ax=ax, label="land fraction")
        ax.set_title(f"Land mask ({ds.land_mask.attrs.get('rule', '')}; red = boundary)")

        self.meshes, self.quivers = [], []
        X, Y = np.meshgrid(x, y)
        for ax, (title, var, u, v, cmap) in zip(axes[1:], PANELS):
            a = ds[var].values
            vmax = float(np.nanpercentile(a, 99.5)) if np.isfinite(a).any() else 1.0
            mesh = ax.pcolormesh(xe, ye, a[t], cmap=cmap, vmin=0, vmax=vmax or 1.0)
            ax.pcolormesh(xe, ye, np.ma.masked_equal(land, 0), cmap=LAND_CMAP, vmin=0, vmax=1)
            uu, vv = _arrows(ds, u, v, t, var)
            q = ax.quiver(X[self.sl], Y[self.sl], uu[self.sl], vv[self.sl], color="white",
                          pivot="middle", scale_units="xy", angles="xy",
                          scale=self._scale(ds, u, v, var))
            self.fig.colorbar(mesh, ax=ax, label=f"{var} [{ds[var].attrs.get('units', '')}]")
            ax.set_title(title)
            self.meshes.append((mesh, var))
            self.quivers.append((q, u, v, var))
        for ax in axes:
            ax.set_aspect("equal")
            ax.set_xlabel("x [km east of centre]")
            ax.set_ylabel("y [km north of centre]")
        self.update(t)

    def _scale(self, ds, u, v, var) -> float:
        # Longest arrow ~ 1.2 arrow spacings.
        x = ds.x.values
        spacing = (x[1] - x[0]) * max(1, len(x) // 15) if len(x) > 1 else 1.0
        if u is None:
            mag = np.nanmax(ds[var].values)
        else:
            mag = np.nanmax(np.hypot(ds[u].values, ds[v].values))
        return float(mag / (1.2 * spacing)) if np.isfinite(mag) and mag > 0 else 1.0

    def update(self, t: int):
        for mesh, var in self.meshes:
            mesh.set_array(self.ds[var].values[t].ravel())
        for q, u, v, var in self.quivers:
            uu, vv = _arrows(self.ds, u, v, t, var)
            q.set_UVC(np.nan_to_num(uu[self.sl]), np.nan_to_num(vv[self.sl]))
        stamp = np.datetime_as_string(self.ds.time.values[t], unit="m")
        params = self.ds.attrs.get("grid_centre_lat"), self.ds.attrs.get("grid_centre_lon")
        if self.ds.attrs.get("provider", "open-meteo") == "open-meteo":
            credit = "Data: Open-Meteo.com (CC BY 4.0)"
        else:
            credit = "Data: Copernicus Climate Change Service (ERA5) and E.U. Copernicus Marine Service"
        self.fig.suptitle(
            f"{stamp} UTC  |  centre {params[0]}, {params[1]}  |  "
            f"{self.ds.sizes['x']}x{self.ds.sizes['y']} cells of {self.ds.attrs.get('grid_cell_km')} km"
            f"\n{credit}", fontsize=11)
        return [m for m, _ in self.meshes] + [q for q, *_ in self.quivers]


def plot_step(ds: xr.Dataset, out: str | Path, time: str | None = None,
              index: int | None = None) -> Path:
    t = _time_index(ds, time, index)
    f = _Figure(ds, t)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    f.fig.savefig(out, dpi=110)
    plt.close(f.fig)
    return out


def animate(ds: xr.Dataset, out: str | Path, every: int = 1, fps: int = 8) -> Path:
    frames = list(range(0, ds.sizes["time"], max(1, every)))
    f = _Figure(ds, frames[0])
    anim = FuncAnimation(f.fig, f.update, frames=frames, blit=False)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".mp4":
        writer = FFMpegWriter(fps=fps)
    else:
        writer = PillowWriter(fps=fps)
    anim.save(out, writer=writer, dpi=80)
    plt.close(f.fig)
    return out
