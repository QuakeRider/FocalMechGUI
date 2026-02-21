# Plan: Fully-Featured SKHASH Tab

## Goal
Transform the basic SKHASH tab (currently just "Set velocity model" + "Run SKHASH" buttons) into a comprehensive focal mechanism computation interface with: velocity model management & visualization, full parameter control, input data summary, results viewer with beachball plot, and PDF export.

## Technical Choices
- **Velocity model plot**: pyqtgraph (already in codebase, consistent with waveform viewer)
- **Beachball rendering**: obspy.imaging.beachball (already installed, well-tested in seismology)
- **Beachball embedding**: matplotlib FigureCanvasQTAgg (standard for embedding mpl in Qt)
- **PDF export**: matplotlib savefig to PDF (vector output, editable, no extra dependency)
- **Parameter storage**: Extend `ProjectSettings` dataclass + `project.json` (existing pattern)
- **SKHASH control file**: Extend `export_skhash_run_dir` to accept all parameters (not just hardcoded)
- **Built-in models**: Bundle TVEL files in `src/focmech_gui/data/` (existing pattern with izabal)

## Current State Analysis

### Architecture:
- `SkhashTab(QWidget)` receives context via `set_context(project_dir, settings, event, stations)`
- `TaskRunner` handles background work with `finished`/`failed` signals
- `ProjectSettings` is a simple dataclass serialized to `project.json`
- `export_skhash_run_dir()` writes SKHASH inputs + control file, `run_skhash()` calls subprocess
- Control file currently hardcodes: nmc=50, require_network/station/channel_match=True, etc.
- `tt_models.py` already has CSV→TVEL conversion logic and references Izabal, ak135, iasp91

### Key Files:
- `src/focmech_gui/ui/tabs/skhash_tab.py` — Current 297-line basic tab (REWRITE)
- `src/focmech_gui/services/skhash.py` — Export + run logic (EXTEND)
- `src/focmech_gui/services/project_settings.py` — Settings dataclass (EXTEND)
- `src/focmech_gui/services/tt_models.py` — Velocity model handling (REUSE/EXTEND)
- `src/focmech_gui/data/izabal_1d.tvel` — Bundled model (ADD more)
- `src/focmech_gui/ui/main_window.py` — Wires tabs (MINOR update to pass new context)
- `pyproject.toml` — Package data config (ADD matplotlib dep, update data glob)

## Tasks

### Task 1: Bundle Built-in Velocity Models
Add ak135 and iasp91 TVEL files alongside the existing izabal_1d.tvel.

- [ ] Create `src/focmech_gui/data/ak135.tvel` (standard ak135 model in TVEL format)
- [ ] Create `src/focmech_gui/data/iasp91.tvel` (standard iasp91 model in TVEL format)
- [ ] Update `pyproject.toml` package-data glob (already `"data/*.tvel"` — should be fine)
- [ ] Add helper functions in `tt_models.py`:
  - `builtin_vmodel_path(name: str) -> Path` — returns path to bundled TVEL
  - `BUILTIN_VMODELS = {"Izabal": "izabal_1d.tvel", "ak135": "ak135.tvel", "iasp91": "iasp91.tvel"}`
  - `parse_tvel(path: Path) -> list[CsvVelocityPoint]` — read TVEL back into layer data for plotting

**Files to modify:**
- `src/focmech_gui/data/ak135.tvel` (NEW)
- `src/focmech_gui/data/iasp91.tvel` (NEW)
- `src/focmech_gui/services/tt_models.py`

### Task 2: Extend ProjectSettings with SKHASH Parameters
Add all SKHASH parameters to the settings dataclass so they persist per-project.

- [ ] Add `SkhashParams` dataclass to `project_settings.py`:
```python
@dataclass
class SkhashParams:
    # Grid search
    dang: float = 5.0
    nmc: int = 50
    maxout: int = 500
    # Amplitude ratios
    ratmin: float = 3.0
    badfrac: float = 0.1
    qbadfrac: float = 0.3
    # Distance/coverage
    delmax: float = 175.0
    max_pgap: float = 65.0
    cangle: float = 45.0
    prob_max: float = 0.2
    azmax: float = 0.0
    max_agap: float = 135.0
    # Matching
    require_network_match: bool = True
    require_station_match: bool = True
    require_channel_match: bool = True
    require_location_match: bool = False
    allow_duplicate_stations: bool = True
    # Other
    min_polarity_weight: float = 0.0
    output_angle_precision: int = 4
    perturb_epicentral_location: bool = False
    use_fortran: bool = False
    num_cpus: int = 0
    # Velocity model selection
    vmodel_selection: str = "Izabal"  # "Izabal", "ak135", "iasp91", "Custom"
    custom_vmodel_csv: str | None = None
```
- [ ] Add `skhash_params: SkhashParams` field to `ProjectSettings` (default=`SkhashParams()`)
- [ ] Update `load_project_settings` / `save_project_settings` to serialize `skhash_params`
- [ ] Maintain backward compatibility: if `skhash_params` key missing in JSON, use defaults

**Files to modify:**
- `src/focmech_gui/services/project_settings.py`

### Task 3: Update SKHASH Export to Use All Parameters
Make `export_skhash_run_dir` write all parameters from `SkhashParams` into the control file.

- [ ] Change signature: remove hardcoded `ratmin`/`qbadfrac` kwargs, read from `settings.skhash_params`
- [ ] Resolve velocity model path from `skhash_params.vmodel_selection`:
  - Built-in → use `builtin_vmodel_path()` 
  - Custom → use `skhash_params.custom_vmodel_csv` converted to TVEL
  - Maintain backward compat with `settings.vmodel_paths` list
- [ ] Write ALL parameters to control file (dang, nmc, maxout, ratmin, badfrac, qbadfrac, delmax, max_pgap, cangle, prob_max, azmax, max_agap, all matching flags, etc.)
- [ ] Add helper: `resolve_skhash_vmodel_paths(settings) -> list[str]`

**Files to modify:**
- `src/focmech_gui/services/skhash.py`

### Task 4: Create Velocity Model Visualizer Widget
Reusable pyqtgraph widget showing depth-velocity profile.

- [ ] Create `src/focmech_gui/ui/widgets/vmodel_plot.py` (NEW)
- [ ] Class `VelocityModelPlot(QWidget)`:
  - Uses `pyqtgraph.PlotWidget`
  - Method `set_model(layers: list[CsvVelocityPoint])` — draws step-function
  - Vp line in blue, Vs line in green (step-wise: seismological convention)
  - X-axis: velocity (km/s), Y-axis: depth (km) inverted (0 at top)
  - Layer boundaries as thin horizontal dashed lines
  - Method `set_event_depth(depth_km: float | None)` — red horizontal line
  - Legend in top-right
  - Auto-scale with 10% padding
- [ ] Create `src/focmech_gui/ui/widgets/__init__.py`

**Files to create:**
- `src/focmech_gui/ui/widgets/__init__.py` (NEW)
- `src/focmech_gui/ui/widgets/vmodel_plot.py` (NEW)

### Task 5: Create Beachball Widget
Matplotlib-based beachball display embedded in Qt.

- [ ] Create `src/focmech_gui/ui/widgets/beachball_widget.py` (NEW)
- [ ] Class `BeachballWidget(QWidget)`:
  - Embeds `matplotlib.backends.backend_qtagg.FigureCanvasQTAgg`
  - Method `set_mechanism(strike, dip, rake, quality=None, label=None)`
  - Uses `obspy.imaging.beachball.beach()` to create the beachball patch
  - Display strike/dip/rake text annotation near the beachball
  - Display acceptable solution count if provided
  - Method `clear()` — blank state
  - Method `export_pdf(path: Path)` — saves figure as PDF with editable vector objects

**Files to create:**
- `src/focmech_gui/ui/widgets/beachball_widget.py` (NEW)

### Task 6: Create Input Data Summary Widget
Shows what data is available before running SKHASH.

- [ ] Create `src/focmech_gui/ui/widgets/data_summary.py` (NEW)
- [ ] Class `DataSummaryWidget(QWidget)`:
  - Compact layout: labels + values in grid
  - Shows:
    - Number of P polarities (U/D/total)
    - Number of S/P amplitude ratios (after SNR filtering with current ratmin)
    - Azimuthal gap (degrees)
    - Max station distance (km)
    - Number of stations with data
  - Method `update_summary(picks_df, amp_df, stations_df, event, skhash_params)`
  - Color-code: green=good, yellow=marginal, red=insufficient
    - P polarities: <8 red, 8-12 yellow, >12 green
    - Azimuthal gap: >180° red, 135-180° yellow, <135° green

**Files to create:**
- `src/focmech_gui/ui/widgets/data_summary.py` (NEW)

### Task 7: Create SKHASH Parameters Panel Widget
Scrollable form exposing all SKHASH parameters.

- [ ] Create `src/focmech_gui/ui/widgets/skhash_params_panel.py` (NEW)
- [ ] Class `SkhashParamsPanel(QWidget)`:
  - Organized in collapsible group boxes:
    - **Grid Search**: dang, nmc, maxout
    - **Amplitude Ratios**: ratmin, badfrac, qbadfrac
    - **Distance & Coverage**: delmax, max_pgap, cangle, prob_max, azmax, max_agap
    - **Station Matching**: require_network/station/channel/location_match, allow_duplicate_stations
    - **Advanced**: min_polarity_weight, output_angle_precision, perturb_epicentral_location, use_fortran, num_cpus
  - Each parameter:
    - `QDoubleSpinBox` for floats, `QSpinBox` for ints, `QCheckBox` for bools
    - Tooltip with SKHASH documentation description
    - Default value clearly indicated
  - Method `get_params() -> SkhashParams`
  - Method `set_params(params: SkhashParams)`
  - "Reset to Defaults" button
  - Signal `params_changed` emitted on any value change

**Files to create:**
- `src/focmech_gui/ui/widgets/skhash_params_panel.py` (NEW)

### Task 8: Create Results Viewer Widget
Display SKHASH output after a run.

- [ ] Create `src/focmech_gui/ui/widgets/skhash_results.py` (NEW)
- [ ] Class `SkhashResultsWidget(QWidget)`:
  - Beachball widget (from Task 5) on left
  - Numeric results on right:
    - Strike, dip, rake (degrees)
    - Quality/misfit
    - Number of acceptable solutions
    - RMS of preferred solution
  - Method `load_results(run_dir: Path)`:
    - Parse `mech_preferred.csv` for best solution
    - Parse `mech_acceptable.csv` for count
    - Update beachball + labels
  - Method `clear()`
  - "Export PDF" button wired to beachball's `export_pdf()`

**Files to create:**
- `src/focmech_gui/ui/widgets/skhash_results.py` (NEW)

### Task 9: Rewrite SkhashTab — Full Layout
Replace the basic tab with the full-featured layout.

- [ ] Rewrite `src/focmech_gui/ui/tabs/skhash_tab.py`:
  - **Top section** (horizontal splitter):
    - Left: Velocity model selector (QComboBox: Izabal/ak135/iasp91/Custom) + velocity model plot
    - Right: SKHASH parameters panel (scrollable)
  - **Middle section**:
    - Input data summary widget
    - "Run SKHASH" button + log area
  - **Bottom section**:
    - Results viewer (beachball + numeric results)
    - "Export PDF" button
- [ ] Velocity model selector logic:
  - QComboBox with ["Izabal (default)", "ak135", "iasp91", "Custom CSV..."]
  - On selection change:
    - Built-in: load model → update plot, update settings
    - Custom: QFileDialog → parse CSV → validate → update plot, update settings
  - On context load: restore from `settings.skhash_params.vmodel_selection`
- [ ] Wire parameter changes → auto-save to settings
- [ ] Wire "Run SKHASH" to:
  1. Collect current SkhashParams from panel
  2. Save to settings
  3. Call existing export + run logic (updated in Task 3)
  4. On completion: load results into results viewer
- [ ] Update `set_context()` signature to match new needs (may need picks_df passed or computed)

**Files to modify:**
- `src/focmech_gui/ui/tabs/skhash_tab.py` (REWRITE)

### Task 10: Update MainWindow for New Context
Ensure MainWindow passes required data to the updated SKHASH tab.

- [ ] If SkhashTab now needs picks data for the summary widget, update `set_context()` call
- [ ] Add `matplotlib` to `pyproject.toml` dependencies
- [ ] Verify the tab works in the existing tab wiring (signals/slots)

**Files to modify:**
- `src/focmech_gui/ui/main_window.py`
- `pyproject.toml`

### Task 11: PDF Export
Wire up the PDF export functionality.

- [ ] In `BeachballWidget.export_pdf()`:
  - Use `self._fig.savefig(path, format='pdf', bbox_inches='tight')`
  - Ensure text is editable (matplotlib default for PDF backend is vector text)
- [ ] In `SkhashResultsWidget`:
  - "Export PDF" button opens `QFileDialog.getSaveFileName` (filter: "PDF Files (*.pdf)")
  - Calls `beachball_widget.export_pdf(path)`
  - Include strike/dip/rake as text annotations in the figure

**Files to modify:**
- `src/focmech_gui/ui/widgets/beachball_widget.py`
- `src/focmech_gui/ui/widgets/skhash_results.py`

## Implementation Order

1. **Task 1** (Bundle models) — foundational, no UI
2. **Task 2** (Settings) — foundational, no UI
3. **Task 3** (Export update) — foundational, no UI
4. **Task 4** (VModel plot widget) — standalone widget
5. **Task 5** (Beachball widget) — standalone widget
6. **Task 6** (Data summary widget) — standalone widget
7. **Task 7** (Parameters panel) — standalone widget
8. **Task 8** (Results viewer) — combines Task 5 + results parsing
9. **Task 9** (Tab rewrite) — integrates everything
10. **Task 10** (MainWindow update) — final wiring
11. **Task 11** (PDF export) — polish

Tasks 4-7 can be done in parallel since they're independent widgets.

## Success Criteria

### Automated Verification:
- [ ] `python -c "from focmech_gui.ui.tabs.skhash_tab import SkhashTab"` — imports clean
- [ ] `python -c "from focmech_gui.services.skhash import export_skhash_run_dir"` — imports clean
- [ ] `python -c "from focmech_gui.ui.widgets.vmodel_plot import VelocityModelPlot"` — imports clean
- [ ] `python -c "from focmech_gui.ui.widgets.beachball_widget import BeachballWidget"` — imports clean
- [ ] All bundled `.tvel` files parse without error
- [ ] `SkhashParams` round-trips through JSON serialization

### Manual Verification:
- [ ] Launch app, navigate to SKHASH tab, see velocity model plot with Izabal loaded
- [ ] Switch velocity model dropdown → plot updates
- [ ] Import custom CSV → converts to TVEL → plot shows it
- [ ] All parameters visible with correct defaults
- [ ] Run SKHASH → beachball appears with strike/dip/rake
- [ ] Export PDF → opens in vector editor with editable text
- [ ] Input summary shows polarity counts, amplitude ratio counts, gap

## Out of Scope
- Multiple simultaneous velocity models (SKHASH supports it, but UI complexity not worth it now — keep single selection)
- Batch running across multiple events (do one event at a time)
- Interactive beachball rotation/manipulation
- Stereographic projection (lower hemisphere) of station positions
- Comparison view of multiple SKHASH runs
- Undo/redo for parameter changes

## Risks (Pre-Mortem)

### Tigers:
- **obspy.imaging.beachball API changes** (MEDIUM)
  - Mitigation: Pin obspy version; use `beach()` which returns a matplotlib `Collection` patch. Fallback: use simple matplotlib circle + line drawing.
- **Custom CSV with bad data crashes converter** (MEDIUM)
  - Mitigation: Wrap CSV parsing in try/except, validate columns exist, show user-friendly error dialog.
- **SKHASH subprocess fails silently with new parameters** (HIGH)
  - Mitigation: Parse stderr output; check if mech_preferred.csv is empty/missing after run; show specific error.

### Elephants:
- **Parameter overload for casual users** (MEDIUM)
  - Note: 20+ parameters is intimidating. Mitigate by collapsing "Advanced" groups by default, showing only essential parameters (ratmin, nmc, delmax) expanded.
- **vmodel_paths backward compatibility** (MEDIUM)
  - Note: Existing projects have `vmodel_paths` as a list of external file paths. New code uses `vmodel_selection` dropdown. Need migration path: if `vmodel_paths` is set but `skhash_params` is not, treat first path as a custom model.

## File Summary

### New Files (7):
```
src/focmech_gui/data/ak135.tvel
src/focmech_gui/data/iasp91.tvel
src/focmech_gui/ui/widgets/__init__.py
src/focmech_gui/ui/widgets/vmodel_plot.py
src/focmech_gui/ui/widgets/beachball_widget.py
src/focmech_gui/ui/widgets/data_summary.py
src/focmech_gui/ui/widgets/skhash_params_panel.py
src/focmech_gui/ui/widgets/skhash_results.py
```

### Modified Files (5):
```
src/focmech_gui/services/tt_models.py
src/focmech_gui/services/project_settings.py
src/focmech_gui/services/skhash.py
src/focmech_gui/ui/tabs/skhash_tab.py (REWRITE)
src/focmech_gui/ui/main_window.py
pyproject.toml
```
