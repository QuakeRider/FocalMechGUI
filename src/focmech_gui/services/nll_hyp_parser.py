"""Parser for NLLoc .hyp files to extract predicted travel times.

NLLoc .hyp files contain the predicted travel times (TTpred) that NLL used
to calculate residuals. Using these ensures the GUI shows the same residuals
as NLL.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obspy import UTCDateTime


@dataclass(frozen=True)
class NLLPhaseArrival:
    """A single phase arrival from an NLL .hyp file."""

    station_id: str
    component: str
    network: str
    phase: str  # P or S
    fm: str | None  # First motion
    arrival_time: UTCDateTime
    error_type: str
    error_mag: float
    tt_pred: float  # Predicted travel time (seconds)
    residual: float  # Residual (seconds)
    weight: float
    sta_x: float  # Station X coordinate (grid units)
    sta_y: float  # Station Y coordinate (grid units)
    sta_z: float  # Station Z coordinate (km, negative up)
    sdist: float  # Source-receiver distance (km)


@dataclass(frozen=True)
class NLLHypocenter:
    """Hypocenter information from NLL .hyp file."""

    # Grid coordinates
    x: float
    y: float
    z: float
    # Geographic coordinates
    lat: float
    lon: float
    depth_km: float
    # Origin time
    origin_time: UTCDateTime
    # Quality metrics
    rms: float
    n_phases: int
    gap: float


@dataclass(frozen=True)
class NLLHypFile:
    """Complete parsed NLL .hyp file."""

    hypocenter: NLLHypocenter
    arrivals: dict[tuple[str, str], NLLPhaseArrival]  # (station, phase) -> arrival
    public_id: str | None = None
    signature: str | None = None


def _parse_phase_line(line: str) -> NLLPhaseArrival | None:
    """Parse a single PHASE line from NLL .hyp file.

    Format example:
    DUB40        SP   EHZ  ? P      ? 20240221 0437   33.0008 GAU  1.00e-01 ... > 3.6151 0.6506 0.9526 42.7708 -8.6984 -0.0320 6.5327 ...
    Columns: Station, ?, Network, Comp, On, Pha, FM, Date, HrMn, Sec, Err, ErrMag, Coda, Amp, Per, PriorWt > TTpred Res Weight StaX StaY StaZ SDist ...
    """
    # PHASE lines have '>' as a delimiter before the travel time info
    if ">" not in line:
        return None

    parts = line.split(">")
    if len(parts) < 2:
        return None

    left_part = parts[0].strip()
    right_part = parts[1].strip()

    # Parse left side (station info and pick time)
    left_tokens = left_part.split()
    if len(left_tokens) < 10:
        return None

    # Column mapping from NLL format (based on actual file structure):
    # Station, Network, Comp, On, Pha, FM, Date, HrMn, Sec, Err, ErrMag, ...
    station_id = left_tokens[0]
    network = left_tokens[1] if len(left_tokens) > 1 and left_tokens[1] != "?" else ""
    component = left_tokens[2] if len(left_tokens) > 2 else ""
    phase = left_tokens[4] if len(left_tokens) > 4 else ""
    fm = left_tokens[5] if len(left_tokens) > 5 and left_tokens[5] != "?" else None
    date_str = left_tokens[6] if len(left_tokens) > 6 else ""
    hr_mn = left_tokens[7] if len(left_tokens) > 7 else ""
    sec_str = left_tokens[8] if len(left_tokens) > 8 else ""

    # Error info
    error_type = left_tokens[9] if len(left_tokens) > 9 else ""
    error_mag = 0.0
    if len(left_tokens) > 10:
        try:
            error_mag = float(left_tokens[10])
        except ValueError:
            error_mag = 0.0

    # Parse arrival time
    try:
        # Date format: YYYYMMDD
        year = int(date_str[:4])
        month = int(date_str[4:6])
        day = int(date_str[6:8])
        # Time format: HHMM
        hour = int(hr_mn[:2])
        minute = int(hr_mn[2:4])
        second = float(sec_str)
        arrival_time = UTCDateTime(year, month, day, hour, minute, second)
    except (ValueError, IndexError):
        return None

    # Parse right side (travel time info)
    # Format: TTpred Res Weight StaLoc(X Y Z) SDist SAzim RAz RDip RQual Tcorr TTerr
    right_tokens = right_part.split()
    if len(right_tokens) < 7:
        return None

    try:
        tt_pred = float(right_tokens[0])
        residual = float(right_tokens[1])
        weight = float(right_tokens[2])
        sta_x = float(right_tokens[3])
        sta_y = float(right_tokens[4])
        sta_z = float(right_tokens[5])
        sdist = float(right_tokens[6])
    except (ValueError, IndexError):
        return None

    return NLLPhaseArrival(
        station_id=station_id,
        component=component,
        network=network,
        phase=phase,
        fm=fm,
        arrival_time=arrival_time,
        error_type=error_type,
        error_mag=error_mag,
        tt_pred=tt_pred,
        residual=residual,
        weight=weight,
        sta_x=sta_x,
        sta_y=sta_y,
        sta_z=sta_z,
        sdist=sdist,
    )


def _parse_hypocenter_line(line: str) -> NLLHypocenter | None:
    """Parse the GEOGRAPHIC line from NLL .hyp file."""
    # GEOGRAPHIC  OT 2024 02 21  04 37 28.735102  Lat 15.603760 Long -88.650240 Depth 14.141113
    tokens = line.split()
    if len(tokens) < 12:
        return None

    try:
        year = int(tokens[2])
        month = int(tokens[3])
        day = int(tokens[4])
        hour = int(tokens[5])
        minute = int(tokens[6])
        second = float(tokens[7])
        origin_time = UTCDateTime(year, month, day, hour, minute, second)

        # Find Lat, Long, Depth in the line
        lat_idx = tokens.index("Lat")
        lon_idx = tokens.index("Long")
        depth_idx = tokens.index("Depth")

        lat = float(tokens[lat_idx + 1])
        lon = float(tokens[lon_idx + 1])
        depth_km = float(tokens[depth_idx + 1])
    except (ValueError, IndexError):
        return None

    # Also parse HYPOCENTER line for grid coordinates
    # We'll store geographic for now; grid coords would need another line
    return NLLHypocenter(
        x=0.0,  # Will be populated if HYPOCENTER line exists
        y=0.0,
        z=depth_km,
        lat=lat,
        lon=lon,
        depth_km=depth_km,
        origin_time=origin_time,
        rms=0.0,
        n_phases=0,
        gap=0.0,
    )


def _parse_hypocenter_grid_line(line: str) -> tuple[float, float, float, float] | None:
    """Parse the HYPOCENTER line to get grid coordinates and OT."""
    # HYPOCENTER  x 36.7383 y -6.19141 z 14.1411  OT 28.7351  ix -1 iy -1 iz -1 MAXIMUM_LIKELIHOOD
    tokens = line.split()
    try:
        x_idx = tokens.index("x")
        y_idx = tokens.index("y")
        z_idx = tokens.index("z")
        ot_idx = tokens.index("OT")

        x = float(tokens[x_idx + 1])
        y = float(tokens[y_idx + 1])
        z = float(tokens[z_idx + 1])
        # OT here is seconds relative to some reference (usually day start)
        # But we use the absolute time from GEOGRAPHIC line
        return (x, y, z, float(tokens[ot_idx + 1]))
    except (ValueError, IndexError):
        return None


def _parse_quality_line(line: str) -> tuple[float, int, float] | None:
    """Parse the QUALITY line for RMS, Nphs, and Gap."""
    # QUALITY  Pmax 4.60099e+146 MFmin 39.9659 MFmax 41.4703 RMS 0.410793 Nphs 48 Gap 62.4836 ...
    tokens = line.split()
    try:
        rms_idx = tokens.index("RMS")
        nphs_idx = tokens.index("Nphs")
        gap_idx = tokens.index("Gap")

        rms = float(tokens[rms_idx + 1])
        n_phases = int(tokens[nphs_idx + 1])
        gap = float(tokens[gap_idx + 1])
        return (rms, n_phases, gap)
    except (ValueError, IndexError):
        return None


def parse_nll_hyp_file(path: str | Path) -> NLLHypFile | None:
    """Parse an NLLoc .hyp file and return structured data.

    Args:
        path: Path to the .hyp file

    Returns:
        NLLHypFile object containing hypocenter and all phase arrivals,
        or None if parsing fails.
    """
    path = Path(path)
    if not path.exists():
        return None

    content = path.read_text(encoding="utf-8")
    lines = content.strip().split("\n")

    hypocenter: NLLHypocenter | None = None
    arrivals: dict[tuple[str, str], NLLPhaseArrival] = {}
    public_id: str | None = None
    signature: str | None = None

    for line in lines:
        line = line.strip()
        if not line:
            continue

        # Parse PUBLIC_ID
        if line.startswith("PUBLIC_ID"):
            tokens = line.split()
            if len(tokens) >= 2:
                public_id = tokens[1]

        # Parse SIGNATURE
        elif line.startswith("SIGNATURE"):
            # SIGNATURE "..."
            first_quote = line.find('"')
            if first_quote >= 0:
                second_quote = line.find('"', first_quote + 1)
                if second_quote > first_quote:
                    signature = line[first_quote + 1 : second_quote]

        # Parse HYPOCENTER (grid coordinates)
        elif line.startswith("HYPOCENTER"):
            grid_coords = _parse_hypocenter_grid_line(line)
            if grid_coords and hypocenter:
                x, y, z, _ = grid_coords
                # Update hypocenter with grid coordinates
                hypocenter = NLLHypocenter(
                    x=x,
                    y=y,
                    z=z,
                    lat=hypocenter.lat,
                    lon=hypocenter.lon,
                    depth_km=hypocenter.depth_km,
                    origin_time=hypocenter.origin_time,
                    rms=hypocenter.rms,
                    n_phases=hypocenter.n_phases,
                    gap=hypocenter.gap,
                )

        # Parse GEOGRAPHIC (main hypocenter info)
        elif line.startswith("GEOGRAPHIC"):
            hypocenter = _parse_hypocenter_line(line)

        # Parse QUALITY
        elif line.startswith("QUALITY"):
            quality = _parse_quality_line(line)
            if quality and hypocenter:
                rms, n_phases, gap = quality
                hypocenter = NLLHypocenter(
                    x=hypocenter.x,
                    y=hypocenter.y,
                    z=hypocenter.z,
                    lat=hypocenter.lat,
                    lon=hypocenter.lon,
                    depth_km=hypocenter.depth_km,
                    origin_time=hypocenter.origin_time,
                    rms=rms,
                    n_phases=n_phases,
                    gap=gap,
                )

        # Parse PHASE data lines (lines with '>' that contain actual arrival data)
        # The header line starts with "PHASE ID Ins Cmp...", data lines start with station ID
        elif (
            ">" in line and not line.startswith("PHASE") and not line.startswith("END_")
        ):
            arrival = _parse_phase_line(line)
            if arrival:
                key = (arrival.station_id, arrival.phase)
                arrivals[key] = arrival

    if hypocenter is None:
        return None

    return NLLHypFile(
        hypocenter=hypocenter,
        arrivals=arrivals,
        public_id=public_id,
        signature=signature,
    )


def get_predicted_arrival_time(
    hyp_file: NLLHypFile,
    station_id: str,
    phase: str,
) -> UTCDateTime | None:
    """Get the predicted arrival time for a specific station and phase.

    The predicted arrival time is calculated as:
        origin_time + TTpred

    This matches how NLL calculated the residual:
        Residual = Observed - (Origin + TTpred)

    Args:
        hyp_file: Parsed NLL .hyp file
        station_id: Station identifier (e.g., "DUB40")
        phase: Phase name ("P" or "S")

    Returns:
        Predicted arrival time as UTCDateTime, or None if not found.
    """
    key = (station_id, phase)
    arrival = hyp_file.arrivals.get(key)
    if arrival is None:
        return None

    # Predicted arrival = origin time + predicted travel time
    return hyp_file.hypocenter.origin_time + arrival.tt_pred
