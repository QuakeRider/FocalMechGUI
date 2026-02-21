from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SkhashParams:
    """SKHASH control parameters with their default values."""

    # Grid search parameters
    dang: float = 5.0  # minimum grid spacing (degrees)
    nmc: int = 50  # number of trials
    maxout: int = 500  # max number of acceptable focal mechanisms

    # Amplitude ratio parameters
    ratmin: float = 3.0  # minimum S/N ratio (using 3.0 as better default)
    badfrac: float = 0.1  # fraction of bad polarities
    qbadfrac: float = 0.3  # fraction of bad amplitude ratios

    # Distance and coverage parameters
    delmax: float = 175.0  # maximum source-receiver distance (km, 0=all)
    max_pgap: float = 65.0  # maximum takeoff angle (degrees)
    cangle: float = 45.0  # angle for computing mechanism probability
    prob_max: float = 0.2  # probability threshold for multiples
    azmax: float = 0.0  # maximum azimuth uncertainty (degrees, 0=all)
    max_agap: float = 135.0  # maximum azimuthal gap (degrees)

    # Station matching parameters
    require_network_match: bool = True
    require_station_match: bool = True
    require_channel_match: bool = True
    require_location_match: bool = False
    allow_duplicate_stations: bool = True

    # Other parameters
    min_polarity_weight: float = 0.0
    output_angle_precision: int = 4
    perturb_epicentral_location: bool = False
    use_fortran: bool = False
    num_cpus: int = 0

    # Plotting parameters
    plot_station_names: bool = True

    # Velocity model selection
    vmodel_selection: str = "Izabal"  # "Izabal", "ak135", "iasp91", "Custom"
    custom_vmodel_csv: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SkhashParams:
        """Create from dictionary, using defaults for missing keys."""
        # Start with defaults
        params = cls()
        # Update with provided values
        for key, value in data.items():
            if hasattr(params, key):
                setattr(params, key, value)
        return params


@dataclass
class ProjectSettings:
    """Project settings including SKHASH parameters."""

    # Legacy field for backward compatibility
    vmodel_paths: list[str] = field(default_factory=list)

    # New SKHASH parameters
    skhash_params: SkhashParams = field(default_factory=SkhashParams)

    # Legacy fields (deprecated, kept for migration)
    tt_model_default: str | None = None
    tt_model_custom_csv: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "vmodel_paths": self.vmodel_paths,
            "skhash_params": self.skhash_params.to_dict(),
            "tt_model_default": self.tt_model_default,
            "tt_model_custom_csv": self.tt_model_custom_csv,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectSettings:
        """Create from dictionary with backward compatibility."""
        settings = cls()

        # Handle legacy vmodel_paths
        if "vmodel_paths" in data:
            settings.vmodel_paths = [str(x) for x in data["vmodel_paths"]]

        # Handle new skhash_params
        if "skhash_params" in data:
            settings.skhash_params = SkhashParams.from_dict(data["skhash_params"])
        elif settings.vmodel_paths:
            # Migration: if old vmodel_paths exists but no skhash_params,
            # treat first path as custom model
            settings.skhash_params.vmodel_selection = "Custom"
            settings.skhash_params.custom_vmodel_csv = settings.vmodel_paths[0]

        # Handle legacy fields
        settings.tt_model_default = data.get("tt_model_default")
        settings.tt_model_custom_csv = data.get("tt_model_custom_csv")

        return settings


def load_project_settings(project_dir: str | Path) -> ProjectSettings:
    """Load project settings from project.json."""
    project_dir = Path(project_dir)
    path = project_dir / "project.json"
    if not path.exists():
        return ProjectSettings()

    try:
        data = json.loads(path.read_text())
        return ProjectSettings.from_dict(data)
    except (json.JSONDecodeError, KeyError, TypeError):
        # If parsing fails, return defaults
        return ProjectSettings()


def save_project_settings(project_dir: str | Path, settings: ProjectSettings) -> Path:
    """Save project settings to project.json."""
    project_dir = Path(project_dir)
    path = project_dir / "project.json"
    path.write_text(json.dumps(settings.to_dict(), indent=2, sort_keys=True))
    return path
