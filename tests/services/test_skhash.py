from __future__ import annotations

from pathlib import Path

import pytest

from focmech_gui.services import skhash


def test_run_skhash_requires_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(skhash.shutil, "which", lambda _: None)

    with pytest.raises(FileNotFoundError, match="SKHASH executable not found"):
        skhash.run_skhash(Path("control_file.txt"))
