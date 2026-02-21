# FocMech GUI

Cross-platform desktop GUI (Windows/macOS/Linux) for focal mechanism workflows:
- Event catalog import and project management
- Station discovery and waveform download (EarthScope FDSN)
- Base waveform preprocessing (response removal)
- Interactive P/S picking with polarity and amplitude metrics
- SKHASH export, execution, and result review

## What This Project Does

FocMech GUI provides an end-to-end workflow from event catalog to focal mechanism products. It is designed for local/regional earthquake workflows where analysts need to:
- Organize many events in one project
- Download and preprocess station data consistently
- Perform manual quality-controlled picking
- Run SKHASH with reproducible inputs and saved parameter settings

The UI is organized into four tabs:
1. `Download`
2. `Preprocess`
3. `Picking`
4. `SKHASH`

## Implemented Functionality

### Project startup
- Create a new project from an event catalog CSV
- Open an existing project
- Persist project-level settings in `project.json`
- Keep a local copy of the original event catalog as `events_input.csv`
- Generate normalized event list as `events_norm.csv`

### Download tab
- Event table with raw/base cache status indicators
- EarthScope authentication dialog (for restricted data)
- Credential handling:
  - Username stored in Qt settings
  - Password stored in system keyring (if user chooses remember)
- Station discovery near event origin:
  - Radius-based search
  - Channel family filtering (for example `HH`, `BH`, `EH`, `SH`)
  - Includes restricted and matched time-series availability
- Waveform + StationXML download per event:
  - Configurable pre-pad/post-pad window
  - Optional station count limit
  - Chunked bulk requests with retries/fallbacks
  - Reuse of discovered station set during batch download
- Batch download across all events
- Caching under project `cache/` by event ID and request signature

### Preprocess tab
- Event table showing downloaded/raw/base-processed status
- Base processing pipeline:
  - Detrend + taper
  - Instrument response removal to `VEL`, `DISP`, or `ACC`
  - Configurable pre-filter and water level
- Parallel response removal with configurable worker count
- Per-trace failure tracking written to sidecar JSON
- Batch preprocess across downloaded events

### Picking tab
- Event and station progress tables
- 3-component waveform viewer with:
  - Adjustable bandpass
  - `NE` or rotated `RT` horizontal view
  - Back-azimuth-aware rotation for transverse (`T`) component
- Manual arrival picking by clicking traces
- P/S pick storage to `picks.csv`
- P-phase polarity and confidence (`good`, `fair`, `poor`)
- Station skip tracking in `station_status.csv`
- Automatic next-unpicked station navigation
- Amplitude workflow:
  - Window-based noise/signal amplitude metrics
  - RMS amplitude method (for robust S/P ratio usage)
  - S-component selection (`Auto`, `SH/Transverse`, `Horizontal Mag`)
  - Uses response-status sidecar to exclude failed traces
- Polarity-only mode:
  - Hides S-phase/amplitude controls
  - Stores P-polarity picks without amplitude fields

### SKHASH tab
- Event table with focal-mechanism availability indicator
- Built-in velocity model selection:
  - `Izabal`
  - `ak135`
  - `iasp91`
- Custom velocity model CSV support (`depth`, `vp`, `vs`)
- Full SKHASH parameter editing and reset-to-defaults
- Single-event run and batch run across qualifying events
- Optional skip for events with existing focal mechanisms
- Optional polarity-only inversion (no amplitude ratios)
- Automatic SKHASH run-directory export with control/input files
- Result loading and display:
  - Preferred mechanism (strike/dip/rake/quality)
  - Number of acceptable solutions
  - Misfit RMS (if available)
  - Beachball plot
- Export mechanism figure to PDF
- Open results folder from UI
- Project-level summary map output: `skhash_mechanisms_map.csv`

## Requirements

- Python `3.11+`
- Conda environment recommended
- `SKHASH` executable available in `PATH`
- For restricted EarthScope data: valid EarthScope FDSNWS credentials

## Installation

### Conda (recommended)

```bash
conda env create -f environment.yml
conda activate focmech
python -m focmech_gui
```

`environment.yml` installs this package in editable mode and includes `SKHASH` via pip.

### Development entry point

```bash
pip install -e .
focmech-gui
```

## EarthScope Authentication Notes

- Restricted data requests require EarthScope FDSNWS credentials.
- In the app, use `EarthScope Auth` to set credentials.
- Passwords are not stored in project files.
- If "remember" is enabled, password is stored in your OS keyring.

Reference:
- EarthScope user portal: https://www.earthscope.org/user
- FDSN data services endpoint used by this app: `https://service.earthscope.org`

## Event Catalog Input CSV Format

Columns are required and case-sensitive:
- `date-time` (UTC timestamp)
- `latitude` (decimal degrees)
- `longitude` (decimal degrees)
- `depth` (km)
- `errH` (km)
- `errZ` (km)
- `publicId` (string identifier)

### Example

```csv
date-time,latitude,longitude,depth,errH,errZ,publicId
2024-02-21T04:37:28.735Z,15.60376,-88.65024,14.14,0.65,0.95,event-20240221-0001
```

### Normalization behavior

On project creation:
- Input CSV is copied to `events_input.csv`
- A normalized table `events_norm.csv` is generated
- A stable UUIDv5 `event_id` is derived from `publicId`
- Normalized columns include:
  - `publicId`
  - `event_id`
  - `origin_time`
  - `latitude`
  - `longitude`
  - `depth_km`
  - `horz_uncert_km`
  - `vert_uncert_km`

## Custom Velocity Model CSV Format

For SKHASH custom models, CSV must contain:
- `depth`
- `vp`
- `vs`

All values must be numeric with `vp > vs`. Depth must be in km.

### Example

```csv
depth,vp,vs
0.0,5.80,3.36
5.0,6.10,3.52
10.0,6.40,3.70
```

## Typical Workflow

1. Create/open project.
2. Select an event and discover/download station data.
3. Preprocess downloaded MiniSEED (response removal).
4. Pick arrivals and P polarities (and optional amplitudes).
5. Run SKHASH for one event or batch over qualifying events.
6. Review beachball/results and export artifacts.

## Project File Layout

Typical project directory contents:

```text
<project>/
  events_input.csv
  events_norm.csv
  project.json
  picks.csv
  station_status.csv
  skhash_mechanisms_map.csv
  cache/
    waveforms/
      raw/<event_id>/waveforms_<signature>.mseed
      base_processed/<event_id>/*.mseed
      base_processed/<event_id>/*.response_status.json
    inventories/<event_id>/stations_<signature>.xml
    tt_models/
  skhash_runs/
    <event_id>/<YYYYMMDD_HHMMSS>/
      control_file.txt
      catfile.csv
      stfile.csv
      fpfile.csv
      ampfile.csv (if amplitudes used)
      mech_preferred.csv
      mech_acceptable.csv
      plots/
```

## Picking and Output Data Notes

### `picks.csv`
- Stores one row per `(event_id, phase, network, station)`
- Includes pick time, polarity, confidence, channel, and optional amplitude metrics
- P polarity values used by SKHASH are converted to signed weights:
  - `U` -> positive weight
  - `D` -> negative weight
  - `?` -> excluded from polarity inversion

### `station_status.csv`
- Stores per-event station flags such as skip status
- Skipped stations are excluded from SKHASH input assembly

### SKHASH gating in app
- SKHASH run requires available `picks.csv` rows for the selected event.
- For robust inversion, the app enforces a minimum of 6 usable P-polarity picks.
- If polarity-only mode is enabled, amplitude ratio input is omitted.

## Troubleshooting

- `SKHASH executable not found in PATH`
  - Ensure SKHASH is installed in the active environment.
  - Verify with `which SKHASH` (Linux/macOS) or `where SKHASH` (Windows).

- Download works for public data but not restricted data
  - Re-enter EarthScope credentials in the app auth dialog.
  - Confirm credentials are FDSNWS credentials from EarthScope user portal.

- No amplitude ratios generated
  - Ensure preprocessing completed and response-status JSON exists.
  - Ensure both P and S amplitudes are available per station.
  - Ensure consistent amplitude method/bandpass/S-component across picks.

## Testing

Tests live under `tests/`.

```bash
pytest -q
```

## Citations and Acknowledgements

If you use this workflow in publications, cite SKHASH and supporting software/methods as appropriate.

### SKHASH
- Skoumal, R. J., Hardebeck, J. L., and Ellsworth, W. L. (2024). *SKHASH: A Python package for computing earthquake focal mechanisms*. Bulletin of the Seismological Society of America, 114(3), 1532-1544. https://doi.org/10.1785/0220230329
- USGS software release: https://doi.org/10.5066/P13Y1Z2Q

### HASH method background
- Hardebeck, J. L., and Shearer, P. M. (2002). *A new method for determining first-motion focal mechanisms*. Bulletin of the Seismological Society of America, 92(6), 2264-2276. https://doi.org/10.1785/0120010266
- Hardebeck, J. L., and Shearer, P. M. (2003). *Using S/P amplitude ratios to constrain the focal mechanisms of small earthquakes*. Bulletin of the Seismological Society of America, 93(6), 2434-2444. https://doi.org/10.1785/0120020236

### ObsPy
- Beyreuther, M., Barsch, R., Krischer, L., Megies, T., Behr, Y., and Wassermann, J. (2010). *ObsPy: A Python Toolbox for Seismology*. Seismological Research Letters, 81(3), 530-533. https://doi.org/10.1785/gssrl.81.3.530

### TauP Toolkit
- Crotwell, H. P., Owens, T. J., and Ritsema, J. (1999). *The TauP Toolkit: Flexible Seismic Travel-Time and Raypath Utilities*. Seismological Research Letters, 70(2), 154-160. https://doi.org/10.1785/gssrl.70.2.154
