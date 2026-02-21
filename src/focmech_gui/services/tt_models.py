from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
from typing import NamedTuple

import csv

from obspy.taup import taup_create


IZABAL_MODEL_LABEL = "Izabal 1D"
CUSTOM_MODEL_LABEL = "Custom CSV"
DEFAULT_TT_MODEL = IZABAL_MODEL_LABEL
BUILTIN_TAUP_MODELS = ("ak135", "iasp91")

# SKHASH builtin velocity models
BUILTIN_VMODELS = {
    "Izabal": "izabal_1d.tvel",
    "ak135": "ak135.tvel",
    "iasp91": "iasp91.tvel",
}


class VelocityLayer(NamedTuple):
    """Single velocity model layer."""

    depth_km: float
    vp_km_s: float
    vs_km_s: float
    density_g_cm3: float


def data_dir() -> Path:
    """Return path to data directory."""
    return Path(__file__).resolve().parents[1] / "data"


def builtin_vmodel_path(name: str) -> Path:
    """Return path to builtin velocity model TVEL file.

    Args:
        name: Model name ("Izabal", "ak135", "iasp91")

    Returns:
        Path to TVEL file

    Raises:
        ValueError: If model name not recognized
    """
    if name not in BUILTIN_VMODELS:
        raise ValueError(
            f"Unknown builtin model: {name}. Available: {list(BUILTIN_VMODELS.keys())}"
        )
    return data_dir() / BUILTIN_VMODELS[name]


def parse_tvel(path: Path) -> list[VelocityLayer]:
    """Parse TVEL file into velocity layers.

    TVEL format:
    Header lines (ignored)
    depth_km  vp_km_s  vs_km_s  density_g_cm3

    Args:
        path: Path to TVEL file

    Returns:
        List of VelocityLayer tuples
    """
    layers: list[VelocityLayer] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 4:
                try:
                    depth = float(parts[0])
                    vp = float(parts[1])
                    vs = float(parts[2])
                    rho = float(parts[3])
                    layers.append(VelocityLayer(depth, vp, vs, rho))
                except ValueError:
                    continue  # Skip header lines
    return layers


def csv_to_tvel(csv_path: Path, tvel_path: Path) -> None:
    """Convert CSV velocity model to TVEL format.

    CSV columns: depth_km, vp_km_s, vs_km_s, density_g_cm3 (optional)
    """
    points = _read_csv_model(csv_path)
    _write_tvel(points, tvel_path)


@dataclass(frozen=True)
class CsvVelocityPoint:
    depth_km: float
    vp_km_s: float
    vs_km_s: float


def izabal_tvel_path() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "izabal_1d.tvel"


def _tt_cache_dir(project_dir: Path) -> Path:
    return project_dir / "cache" / "tt_models"


def _read_csv_model(csv_path: Path) -> list[CsvVelocityPoint]:
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = {str(k or "").strip().lower() for k in (reader.fieldnames or [])}
        required = {"depth", "vp", "vs"}
        if not required.issubset(fields):
            raise ValueError(
                f"CSV must include columns: {sorted(required)}; got {sorted(fields)}"
            )
        points: list[CsvVelocityPoint] = []
        for idx, row in enumerate(reader, start=2):
            try:
                depth = float(row.get("depth", ""))
                vp = float(row.get("vp", ""))
                vs = float(row.get("vs", ""))
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"Invalid numeric row in {csv_path}") from exc

            if not (math.isfinite(depth) and math.isfinite(vp) and math.isfinite(vs)):
                raise ValueError(f"Non-finite value in row {idx} of {csv_path}")
            if depth < 0.0 or depth > 6371.0:
                raise ValueError(
                    f"Depth out of range [0, 6371] km in row {idx} of {csv_path}"
                )
            if vp <= 0.0 or vs <= 0.0:
                raise ValueError(f"Non-positive velocity in row {idx} of {csv_path}")
            if vp <= vs:
                raise ValueError(f"Expected vp > vs in row {idx} of {csv_path}")

            points.append(CsvVelocityPoint(depth_km=depth, vp_km_s=vp, vs_km_s=vs))
    if not points:
        raise ValueError(f"CSV model is empty: {csv_path}")
    points.sort(key=lambda p: p.depth_km)
    return points


def _write_tvel(points: list[CsvVelocityPoint], out_path: Path) -> None:
    if points[0].depth_km > 0.0:
        points = [
            CsvVelocityPoint(
                depth_km=0.0, vp_km_s=points[0].vp_km_s, vs_km_s=points[0].vs_km_s
            )
        ] + points
    if points[-1].depth_km < 6371.0:
        points = points + [
            CsvVelocityPoint(
                depth_km=6371.0,
                vp_km_s=points[-1].vp_km_s,
                vs_km_s=points[-1].vs_km_s,
            )
        ]

    lines = [
        "1D velocity model (depth_km, vp_km_s, vs_km_s, density_gcc)",
        "Density set to 2.70 g/cc for TauP compatibility",
    ]
    for p in points:
        lines.append(f"{p.depth_km:7.2f}  {p.vp_km_s:5.2f}  {p.vs_km_s:5.2f}  2.70")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_npz_from_tvel(tvel_path: Path, cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    npz_path = cache_dir / f"{tvel_path.stem}.npz"
    if npz_path.exists():
        try:
            if npz_path.stat().st_mtime >= tvel_path.stat().st_mtime:
                return npz_path
        except Exception:
            pass
    taup_create.build_taup_model(
        str(tvel_path), output_folder=str(cache_dir), verbose=False
    )
    if not npz_path.exists():
        raise RuntimeError(f"Failed to build TauP model: {npz_path}")
    return npz_path


def _build_npz_from_csv(csv_path: Path, cache_dir: Path) -> Path:
    data = csv_path.read_bytes()
    digest = sha256(data).hexdigest()[:10]
    tvel_path = cache_dir / f"custom_{digest}.tvel"
    npz_path = cache_dir / f"custom_{digest}.npz"
    if npz_path.exists():
        return npz_path
    points = _read_csv_model(csv_path)
    _write_tvel(points, tvel_path)
    taup_create.build_taup_model(
        str(tvel_path), output_folder=str(cache_dir), verbose=False
    )
    if not npz_path.exists():
        raise RuntimeError(f"Failed to build TauP model: {npz_path}")
    return npz_path


def resolve_taup_model(
    model_label: str,
    project_dir: Path,
    custom_csv_path: Path | None,
) -> str:
    label = (model_label or "").strip()
    if label in BUILTIN_TAUP_MODELS:
        return label
    cache_dir = _tt_cache_dir(project_dir)
    if label == IZABAL_MODEL_LABEL:
        return str(_build_npz_from_tvel(izabal_tvel_path(), cache_dir))
    if label == CUSTOM_MODEL_LABEL:
        if custom_csv_path is None:
            raise ValueError("Custom CSV model selected but no file provided")
        return str(_build_npz_from_csv(custom_csv_path, cache_dir))
    return label
