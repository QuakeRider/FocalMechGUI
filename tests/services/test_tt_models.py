from __future__ import annotations

from pathlib import Path

import pytest

from focmech_gui.services.tt_models import _read_csv_model


def _write_csv(path: Path, rows: list[str]) -> Path:
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_read_csv_model_sorts_by_depth(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "model.csv",
        [
            "depth,vp,vs",
            "10,6.4,3.7",
            "0,5.8,3.4",
            "25,7.1,4.0",
        ],
    )

    points = _read_csv_model(csv_path)

    assert [p.depth_km for p in points] == [0.0, 10.0, 25.0]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("-1,6.0,3.5", "Depth out of range"),
        ("7000,6.0,3.5", "Depth out of range"),
        ("5,0,3.5", "Non-positive velocity"),
        ("5,6.0,0", "Non-positive velocity"),
        ("5,3.0,3.0", "Expected vp > vs"),
        ("5,2.5,3.0", "Expected vp > vs"),
        ("nan,6.0,3.5", "Non-finite value"),
    ],
)
def test_read_csv_model_rejects_invalid_physics(
    tmp_path: Path, row: str, message: str
) -> None:
    csv_path = _write_csv(tmp_path / "invalid.csv", ["depth,vp,vs", row])

    with pytest.raises(ValueError, match=message):
        _read_csv_model(csv_path)
