"""Real Digital Elevation Model (DEM) loader and resampler (Phase 7).

Supports:
- Esri ASCII Grid (`.asc`) natively using NumPy (no extra dependencies).
- NumPy arrays (`.npy`, `.npz`) natively.
- GeoTIFF (`.tif`, `.tiff`) via optional ``rasterio`` if installed.
- Bundled realistic sample valley/ridge DEM (``"sample"`` -> ``data/sample_valley.asc``).

Heights are returned as a ``float64`` 2-D array ``heights[j, i]`` ordered
south-to-north (``j = 0`` at the south edge) and west-to-east (``i = 0`` at
the west edge), matching ``mine.terrain.Terrain``.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DEM_PATH = ROOT / "data" / "sample_valley.asc"


def _bilinear_resample(grid: np.ndarray, target_ny: int, target_nx: int) -> np.ndarray:
    """Bilinearly resample a 2-D float64 array ``grid[j, i]`` to ``(target_ny, target_nx)``."""
    src_ny, src_nx = grid.shape
    if src_ny == target_ny and src_nx == target_nx:
        return grid.astype(np.float64, copy=True)

    ys = np.linspace(0.0, max(src_ny - 1, 0), target_ny, dtype=np.float64)
    xs = np.linspace(0.0, max(src_nx - 1, 0), target_nx, dtype=np.float64)

    y0 = np.floor(ys).astype(np.int64)
    x0 = np.floor(xs).astype(np.int64)
    y1 = np.minimum(y0 + 1, src_ny - 1)
    x1 = np.minimum(x0 + 1, src_nx - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]

    g00 = grid[np.ix_(y0, x0)]
    g01 = grid[np.ix_(y0, x1)]
    g10 = grid[np.ix_(y1, x0)]
    g11 = grid[np.ix_(y1, x1)]
    return (
        g00 * (1.0 - wy) * (1.0 - wx)
        + g01 * (1.0 - wy) * wx
        + g10 * wy * (1.0 - wx)
        + g11 * wy * wx
    ).astype(np.float64)


def _fill_nodata(arr: np.ndarray, nodata: float | None = None) -> np.ndarray:
    out = np.asarray(arr, dtype=np.float64).copy()
    mask = ~np.isfinite(out)
    if nodata is not None and np.isfinite(nodata):
        mask |= np.isclose(out, float(nodata), rtol=0.0, atol=1e-6)
    if np.all(mask):
        raise ValueError("DEM contains no valid elevation values")
    if np.any(mask):
        out[mask] = float(np.median(out[~mask]))
    return out


def _read_asc(path: Path) -> np.ndarray:
    """Read an Esri ASCII Grid (.asc) into south-to-north float64 array."""
    header: dict[str, float] = {}
    data_lines: list[str] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            parts = s.split()
            key = parts[0].lower()
            if key in ("ncols", "nrows", "xllcorner", "yllcorner", "xllcenter", "yllcenter", "cellsize", "nodata_value") and len(parts) == 2:
                header[key] = float(parts[1])
            else:
                data_lines.append(s)

    if "ncols" not in header or "nrows" not in header:
        raise ValueError(f"Invalid ASCII Grid header in {path}")
    ncols = int(round(header["ncols"]))
    nrows = int(round(header["nrows"]))
    if ncols <= 0 or nrows <= 0:
        raise ValueError(f"ASCII Grid dimensions must be positive in {path}, got {ncols}x{nrows}")
    nodata = header.get("nodata_value", -9999.0)

    values = np.fromstring(" ".join(data_lines), sep=" ", dtype=np.float64)
    if values.size != nrows * ncols:
        raise ValueError(f"Expected {nrows * ncols} elevation values in {path}, got {values.size}")
    # ASCII Grid is ordered north-to-south (row 0 = top/north); flip to south-to-north.
    grid_ns = values.reshape((nrows, ncols))
    grid_sn = grid_ns[::-1, :]
    return _fill_nodata(grid_sn, nodata=nodata)


def _read_geotiff(path: Path) -> np.ndarray:
    """Read a GeoTIFF (.tif/.tiff) using optional rasterio."""
    try:
        import rasterio  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ValueError(
            "Loading GeoTIFF (.tif/.tiff) files requires 'rasterio' "
            "(install with: .venv/bin/pip install rasterio), or convert to Esri ASCII Grid (.asc)."
        ) from exc

    with rasterio.open(path) as ds:
        band = ds.read(1).astype(np.float64)
        nodata = ds.nodata
        # Standard north-up GeoTIFF has negative y pixel size (transform.e < 0)
        if ds.transform.e < 0:
            band = band[::-1, :]
    return _fill_nodata(band, nodata=nodata)


def resolve_dem_path(spec: str) -> Path:
    """Resolve ``'sample'`` or a filesystem path to a DEM file."""
    cleaned = spec.strip()
    if cleaned.lower() == "sample":
        return SAMPLE_DEM_PATH
    p = Path(cleaned)
    if not p.is_absolute():
        cand = ROOT / p
        if cand.exists():
            return cand
    return p


def load_dem(spec: str, target_nx: int, target_ny: int) -> np.ndarray:
    """Load a DEM (``'sample'``, ``.asc``, ``.npy``, ``.npz``, or ``.tif``) onto ``(target_ny, target_nx)``."""
    path = resolve_dem_path(spec)
    if not path.exists():
        raise ValueError(f"DEM file not found: {spec}")
    ext = path.suffix.lower()
    if ext == ".asc":
        grid = _read_asc(path)
    elif ext == ".npy":
        arr = np.load(path)
        if arr.ndim != 2:
            raise ValueError(f"Expected 2-D array in {path}, got shape {arr.shape}")
        grid = _fill_nodata(arr)
    elif ext == ".npz":
        data = np.load(path)
        key = "heights" if "heights" in data else data.files[0]
        arr = data[key]
        if arr.ndim != 2:
            raise ValueError(f"Expected 2-D array in {path}[{key!r}], got shape {arr.shape}")
        grid = _fill_nodata(arr)
    elif ext in (".tif", ".tiff"):
        grid = _read_geotiff(path)
    else:
        raise ValueError(f"Unsupported DEM format {ext!r}. Use .asc, .npy, .npz, or .tif/.tiff.")

    return _bilinear_resample(grid, int(target_ny), int(target_nx))


def write_sample_valley_asc(path: Path = SAMPLE_DEM_PATH, nx: int = 100, ny: int = 80, cell: float = 5.0) -> Path:
    """Generate a deterministic realistic gold-country valley & ridge Esri ASCII Grid DEM."""
    path.parent.mkdir(parents=True, exist_ok=True)
    xs = (np.arange(nx, dtype=np.float64) + 0.5) * cell
    ys = (np.arange(ny, dtype=np.float64) + 0.5) * cell
    yy, xx = np.meshgrid(ys, xs, indexing="ij")

    # Gentle north-south ridge on the west, creek valley running diagonally NE-SW, eastern hill
    valley_axis = 0.55 * xx + 95.0
    valley = -12.0 * np.exp(-((yy - valley_axis) / 75.0) ** 2)
    west_ridge = 26.0 * np.exp(-(((xx - 135.0) / 115.0) ** 2 + ((yy - 255.0) / 130.0) ** 2))
    east_hill = 18.0 * np.exp(-(((xx - 410.0) / 110.0) ** 2 + ((yy - 135.0) / 115.0) ** 2))
    undulation = 2.5 * np.sin(xx / 45.0) * np.cos(yy / 50.0) + 1.2 * np.sin((xx + yy) / 28.0)
    z = 104.0 + valley + west_ridge + east_hill + undulation

    # Write Esri ASCII Grid (north-to-south rows)
    z_ns = z[::-1, :]
    lines = [
        f"NCOLS {nx}",
        f"NROWS {ny}",
        "XLLCORNER 0.0",
        "YLLCORNER 0.0",
        f"CELLSIZE {cell:g}",
        "NODATA_VALUE -9999",
    ]
    for row in z_ns:
        lines.append(" ".join(f"{v:.2f}" for v in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
