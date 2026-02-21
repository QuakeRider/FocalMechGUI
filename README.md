# FocMech GUI

Cross-platform (Windows/macOS/Linux) GUI for end-to-end focal mechanism prep:
- Create/open projects from an event catalog CSV
- Discover stations via EarthScope FDSN
- Download waveforms + StationXML
- Base-process waveforms (response removal to velocity/displacement/acceleration)
- Pick P/S arrivals, polarity, and amplitudes
- Export/run SKHASH and review beachball results

## Current functionality

- Event CSV import with normalized `event_id` and cached project manifests
- Station discovery by radius + channel families, with EarthScope auth support
- Waveform download with padding, station limits, and batch download
- Base preprocessing with response removal (parallel by default)
- 3-component viewer with adjustable bandpass and NE/RT rotation
- Manual P/S picking with polarity + confidence and windowed amplitudes
- Station skip tracking and pick progress summaries
- SKHASH parameter editing, run single/batch, export PDF, and open results folder

## Setup (conda)

```bash
conda env create -f environment.yml
conda activate focmech
python -m focmech_gui
```

## Dev install (optional)

```bash
pip install -e .
focmech-gui
```

## Notes

- EarthScope restricted data uses FDSN `queryauth` (digest auth). ObsPy switches to `queryauth` when credentials are set.
- EarthScope dataselect moved to `https://service.earthscope.org` and requires new FDSNWS credentials for restricted data.
- Create them at `https://www.earthscope.org/user` -> Credentials -> "CREATE FDSNWS CREDENTIALS".
- Credentials are never written to project files; session-only by default.

## Event catalog CSV

Required columns (case-sensitive):
- `date-time` (UTC timestamp)
- `latitude`, `longitude`, `depth`
- `errH`, `errZ` (km)
- `publicId`

On project creation the app copies the input CSV into `events_input.csv` and writes a normalized `events_norm.csv` with a stable `event_id` derived from `publicId`.

## Workflow overview

On startup:
1) Create New Project (pick a folder + event catalog CSV) OR Open Existing Project

Main UI tabs:
1) Download: select an event, set auth/radius/families, discover stations, download waveforms
2) Preprocess: run base processing (response removal -> VEL/DISP/ACC)
3) Picking: view 3C waveforms, set P/S picks and polarity, save picks
4) SKHASH: select velocity model, adjust parameters, run SKHASH, review results

## Parameter selection guide

### Download tab

- EarthScope Auth: required for restricted data; credentials are session-only.
- Radius (km): search radius for station discovery (default 100 km).
- Families: channel families to include (default All; initial suggestions HH/BH/EH/SH).
- Pre/Post pad (s): waveform window around origin time (defaults 60 s before, 300 s after).
- Station limit: cap unique stations downloaded per event (0 = no limit).
- Reuse station set: for batch download, reuse last discovered stations instead of re-discovering per event.

Notes:
- Station discovery uses a fixed +/-1 hour availability window around the event time.
- Waveforms + StationXML are cached under `cache/` per event.

### Preprocess tab

- Output: response removal target (`VEL`, `DISP`, `ACC`). Velocity is the default.
- Water level: response deconvolution stabilization (default 60).
- Pre-filt: 4-corner pre-filter for response removal (default 0.05, 0.1, 20, 25 Hz).
- Detrend/Taper: enabled by default; taper fraction is 1%.
- Workers: parallel response removal; 0 = auto (all cores), 1 = sequential.

### Picking tab

- Bandpass: viewer filter applied before picks and amplitude windows (default 0.5-8 Hz).
- Horiz mode: `NE` or rotated `RT` (RT helps S picks and SH amplitudes).
- S-Comp: amplitude component for S (`Auto` = SH when RT + back-azimuth; otherwise horizontal magnitude).
- Phase: P or S; polarity and confidence apply to P only.
- Confidence weights: good=1.0, fair=0.6, poor=0.3.
- Amplitude windows (relative to pick) P: signal 0..1 s, noise -3..-1 s.
- Amplitude windows (relative to pick) S: signal 0..2 s, noise -3..-1 s.

Notes:
- S picks require an existing P pick and a minimum S-P time of ~1 s.
- Amplitudes are computed from the bandpassed traces using RMS by default.

### SKHASH tab

- Velocity model: choose `Izabal`, `ak135`, `iasp91`, or a custom CSV. Custom CSV requires columns `depth`, `vp`, `vs` (km, km/s).

Grid search parameters:
- `dang` (grid spacing, degrees; default 5): smaller values give finer solutions but take longer.
- `nmc` (number of trials; default 50): more trials improve stability when picks are noisy, at higher runtime.
- `maxout` (max outputs; default 500): caps number of acceptable mechanisms written.

Amplitude ratio parameters:
- `ratmin` (min S/N; default 3.0): raise to exclude noisy amplitude ratios; lower only if data are weak.
- `badfrac` (bad polarity fraction; default 0.1): tolerance for inconsistent polarities.
- `qbadfrac` (bad amplitude fraction; default 0.3): tolerance for inconsistent S/P ratios.

Distance & coverage parameters:
- `delmax` (max distance, km; default 175; 0 = no limit): tighten for local events to avoid far-field paths.
- `max_pgap` (max takeoff angle, deg; default 65): limits steep takeoff angles when polarities are unreliable.
- `cangle` (probability angle, deg; default 45): controls probability scoring of solutions.
- `prob_max` (probability threshold; default 0.2): lower to keep more alternatives, raise to be stricter.
- `azmax` (max azimuth uncertainty, deg; default 0 = no limit): use if station azimuths are uncertain.
- `max_agap` (max azimuthal gap, deg; default 135): tighten if you need better azimuthal coverage.

Station matching:
- `require_network_match` (default on): network code must match between picks and stations.
- `require_station_match` (default on): station code must match.
- `require_channel_match` (default on): channel code must match.
- `require_location_match` (default off): location code must match; enable only if location codes are consistent.
- `allow_duplicate_stations` (default on): allow multiple channels from the same station.

Advanced:
- `min_polarity_weight` (default 0): filter low-confidence picks (good=1.0, fair=0.6, poor=0.3).
- `output_angle_precision` (default 4): decimal places in output angles.
- `perturb_epicentral_location` (default off): include location uncertainty in the grid search.
- `use_fortran` (default off): Fortran backend for speed (requires a working compiler).
- `num_cpus` (default 0 = auto): CPU limit for SKHASH runs.

Selection tips:
- Start with defaults and adjust only after reviewing pick quality and station coverage.
- Tighten `delmax`, `max_agap`, and `max_pgap` to improve solution quality when coverage is sparse or inconsistent.
- If amplitudes are noisy or response removal failed, raise `ratmin` and consider leaving amplitude ratios off.

Suggested starting profiles (tweak in small steps):
- Baseline local event (default): keep defaults; set `delmax` to your array radius (often 100-200 km).
- Dense local network (many stations, good azimuthal coverage): `dang` 2-3, `nmc` 200-500, `max_agap` 120-150, `delmax` 80-150.
- Sparse or uneven coverage: `dang` 7-10, `nmc` 200-400, `max_agap` 180-220, `badfrac` 0.15-0.2.
- Noisy amplitudes: `ratmin` 4-6, keep `qbadfrac` at default; if still unstable, omit S amplitudes so no amp ratios are used.
- Low-confidence polarities: set `min_polarity_weight` to 0.6 to keep good+fair, or 1.0 for good only.
- Uncertain event location: enable `perturb_epicentral_location`; consider a slightly larger `cangle`.

Notes:
- SKHASH uses only P picks with non-unknown polarity; S picks are used for amplitude ratios when available.
- Events are skippable when a focal mechanism already exists on disk.

## Outputs and files

- `events_input.csv`, `events_norm.csv`: imported catalog and normalized event list
- `cache/waveforms/raw/<event_id>`: raw MiniSEED per event
- `cache/waveforms/base_processed/<event_id>`: base-processed MiniSEED + response status JSON
- `cache/inventories/<event_id>`: StationXML per event
- `picks.csv`: one pick per station/phase/event (P polarity + optional amplitudes)
- `skhash_runs/<event_id>/<timestamp>/`: SKHASH inputs, control file, and results
- `skhash_mechanisms_map.csv`: per-event summary map of preferred mechanisms
