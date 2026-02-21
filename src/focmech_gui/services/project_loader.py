from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from focmech_gui.domain.event import Event
from focmech_gui.services.event_import import import_events_csv, write_events_norm_csv
from focmech_gui.services.project_settings import (
    ProjectSettings,
    load_project_settings,
    save_project_settings,
)


@dataclass(frozen=True)
class ProjectContext:
    project_dir: Path
    events: list[Event]
    settings: ProjectSettings


def create_new_project(
    project_dir: str | Path, event_catalog_csv: str | Path
) -> ProjectContext:
    project_dir = Path(project_dir)
    event_catalog_csv = Path(event_catalog_csv)
    project_dir.mkdir(parents=True, exist_ok=True)

    # Keep a copy of the input catalog inside the project for reproducibility.
    in_path = project_dir / "events_input.csv"
    if not in_path.exists():
        shutil.copy2(event_catalog_csv, in_path)

    result = import_events_csv(in_path)
    write_events_norm_csv(result.normalized_df, project_dir)

    settings = load_project_settings(project_dir)
    # Ensure manifest exists.
    save_project_settings(project_dir, settings)

    return ProjectContext(
        project_dir=project_dir, events=result.events, settings=settings
    )


def load_existing_project(project_dir: str | Path) -> ProjectContext:
    project_dir = Path(project_dir)
    if not project_dir.exists():
        raise FileNotFoundError(f"Project directory does not exist: {project_dir}")

    settings = load_project_settings(project_dir)

    norm_path = project_dir / "events_norm.csv"
    if norm_path.exists():
        # Reuse the same normalization logic by reading the project input catalog if needed.
        # We avoid a strict schema dependency on events_norm.csv contents here.
        in_path = project_dir / "events_input.csv"
        if in_path.exists():
            result = import_events_csv(in_path)
            return ProjectContext(
                project_dir=project_dir, events=result.events, settings=settings
            )

        # If only events_norm.csv exists (rare), treat that as a supported future enhancement.
        raise ValueError(
            "Found events_norm.csv but no events_input.csv. "
            "Please keep events_input.csv in the project directory."
        )

    in_path = project_dir / "events_input.csv"
    if in_path.exists():
        result = import_events_csv(in_path)
        write_events_norm_csv(result.normalized_df, project_dir)
        return ProjectContext(
            project_dir=project_dir, events=result.events, settings=settings
        )

    raise ValueError(
        "Could not find events_input.csv in the selected project directory. "
        "This project cannot be loaded yet."
    )
