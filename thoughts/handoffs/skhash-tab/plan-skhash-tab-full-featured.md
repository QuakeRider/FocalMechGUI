---
date: 2026-02-08T00:00:00Z
type: plan
status: complete
plan_file: thoughts/shared/plans/PLAN-skhash-tab-full-featured.md
---

# Plan Handoff: Fully-Featured SKHASH Tab

## Summary
Comprehensive plan to transform the basic SKHASH tab (2 buttons + log) into a full focal mechanism computation interface with velocity model management/visualization, all 20+ SKHASH parameters exposed, input data summary, beachball results viewer, and PDF export.

## Plan Created
`thoughts/shared/plans/PLAN-skhash-tab-full-featured.md`

## Key Technical Decisions
- **pyqtgraph for velocity model plot**: Consistent with existing waveform viewer; already a dependency
- **obspy.imaging.beachball for beachball**: Already installed in conda env; standard seismology tool
- **matplotlib FigureCanvasQTAgg for beachball embedding**: Standard Qt-mpl bridge; also handles PDF export natively
- **SkhashParams dataclass**: Separate from ProjectSettings to keep concerns clean; serialized as nested JSON
- **Single velocity model selection (not multi)**: Simplifies UI significantly; multi-model SKHASH support deferred
- **Collapsible parameter groups**: Prevents parameter overload; only essential params visible by default

## Task Overview
1. **Bundle Built-in Velocity Models** — Add ak135.tvel, iasp91.tvel to data/
2. **Extend ProjectSettings** — Add SkhashParams dataclass with all 20+ parameters
3. **Update SKHASH Export** — Write all params to control file instead of hardcoded values
4. **Velocity Model Visualizer** — pyqtgraph depth-velocity step-function plot
5. **Beachball Widget** — matplotlib+obspy beachball embedded in Qt
6. **Input Data Summary** — P polarity counts, S/P ratio counts, azimuthal gap
7. **SKHASH Parameters Panel** — Scrollable form with grouped spinboxes/checkboxes
8. **Results Viewer** — Combines beachball + parsed mech_preferred/acceptable CSV
9. **Rewrite SkhashTab** — Integrates all widgets into coherent layout
10. **Update MainWindow** — Wire new context, add matplotlib dependency
11. **PDF Export** — Vector PDF with editable text via matplotlib savefig

## Research Findings
- `skhash_tab.py:297` — Current tab is ~300 lines, mostly data prep for SKHASH (lines 98-271). Data prep logic should be extracted to a service function.
- `skhash.py:89-138` — Control file generation hardcodes nmc=50, matching=True/True/True/False. All parameters from `SkhashParams` need injection here.
- `tt_models.py:12-16` — Already defines `IZABAL_MODEL_LABEL`, `BUILTIN_TAUP_MODELS = ("ak135", "iasp91")`, and `CsvVelocityPoint`. These for TauP, but same model data works for SKHASH TVEL.
- `tt_models.py:57-79` — `_write_tvel()` already converts `CsvVelocityPoint` list to TVEL format. Can reuse for custom CSV import.
- `project_settings.py:8-11` — `ProjectSettings` is a flat dataclass with `vmodel_paths: list[str]`. New `skhash_params` field needs backward-compatible deserialization.
- `data/izabal_1d.tvel` — TVEL format: 2 header lines, then `depth vp vs density` columns. Same format for ak135/iasp91.
- `main_window.py:104-109` — `set_context()` called with `(project_dir, settings, event, stations)`. May need picks_df or amp_df for summary widget, or compute inside tab.

## Assumptions Made
- **ak135/iasp91 TVEL data**: Will use standard published values. VERIFY exact layer boundaries match SKHASH expectations.
- **Single velocity model per run**: User selects one model. If they need multi-model, they can set vmodel_paths manually. VERIFY this covers most use cases.
- **matplotlib available**: Listed in conda env but not in pyproject.toml dependencies. Must be added.
- **obspy.imaging.beachball.beach() API**: Returns matplotlib patch collection. VERIFY still works with obspy 1.4.2.
- **PDF text editability**: matplotlib PDF backend renders text as vector by default with `pdf.fonttype: 42`. VERIFY this produces editable text in Illustrator/Inkscape.

## For Next Steps
- User should review plan at: `thoughts/shared/plans/PLAN-skhash-tab-full-featured.md`
- After approval, implement tasks 1-3 first (foundational, no UI)
- Then tasks 4-7 in parallel (independent widgets)
- Then tasks 8-11 sequentially (integration)
- LSP import errors in the codebase are expected — project uses conda env not on default Python path
