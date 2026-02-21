from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from obspy import read, read_inventory
from obspy.core.trace import Stats, Trace


@dataclass(frozen=True)
class BaseProcessConfig:
    output: str = "VEL"  # VEL, DISP, ACC
    water_level: float = 60.0
    # Conservative pre-filter for response removal.
    # This should be wider than the interactive display bandpass.
    pre_filt: tuple[float, float, float, float] = (0.05, 0.1, 20.0, 25.0)

    detrend: bool = True
    taper: bool = True
    taper_fraction: float = 0.01
    # Parallel processing configuration
    parallel: bool = True
    max_workers: int | None = None  # None uses CPU count


@dataclass(frozen=True)
class _ProcessResult:
    """Result from processing a single trace in a worker process."""

    trace_idx: int
    trace_id: str
    success: bool
    trace_data: np.ndarray | None = None
    trace_stats: dict | None = None
    error: str | None = None


def _process_single_trace(
    trace_idx: int,
    trace_data: np.ndarray,
    trace_stats: dict,
    inv_path: str,
    cfg: BaseProcessConfig,
) -> _ProcessResult:
    """Process a single trace in a worker process.

    This function runs in a separate process and handles response removal
    for one trace. It recreates the Trace object from serialized data
    since Trace objects cannot be pickled directly.
    """
    from obspy.core.trace import Trace
    from obspy import read_inventory

    try:
        # Recreate trace from serialized data
        tr = Trace(data=trace_data, header=trace_stats)

        # Read inventory (cached per worker)
        inv = read_inventory(inv_path)

        # Remove response
        tr.remove_response(
            inventory=inv,
            output=cfg.output,
            pre_filt=cfg.pre_filt,
            water_level=cfg.water_level,
            zero_mean=False,
            taper=False,
        )

        return _ProcessResult(
            trace_idx=trace_idx,
            trace_id=tr.id,
            success=True,
            trace_data=tr.data,
            trace_stats=dict(tr.stats),
        )
    except Exception as e:
        return _ProcessResult(
            trace_idx=trace_idx,
            trace_id=f"{trace_stats.get('network', '')}.{trace_stats.get('station', '')}.{trace_stats.get('location', '')}.{trace_stats.get('channel', '')}",
            success=False,
            error=str(e),
        )


def _process_traces_sequential(
    st,
    inv,
    cfg: BaseProcessConfig,
    progress: Callable[[str], None] | None,
    is_cancelled: Callable[[], bool] | None,
) -> tuple[list[dict[str, str]], int]:
    """Process traces sequentially. Returns (failed_traces, processed_count)."""
    ntr = len(st)
    failed_response_traces: list[dict[str, str]] = []

    for i, tr in enumerate(st, start=1):
        if is_cancelled and is_cancelled():
            return failed_response_traces, i - 1
        if progress:
            progress(f"Response removal: {tr.id} ({i}/{ntr})")
        try:
            tr.remove_response(
                inventory=inv,
                output=cfg.output,
                pre_filt=cfg.pre_filt,
                water_level=cfg.water_level,
                zero_mean=False,
                taper=False,
            )
        except Exception:
            failed_response_traces.append(
                {
                    "network": str(getattr(tr.stats, "network", "")),
                    "station": str(getattr(tr.stats, "station", "")),
                    "channel": str(getattr(tr.stats, "channel", "")),
                    "location": str(getattr(tr.stats, "location", "")),
                }
            )
            continue

    return failed_response_traces, ntr


def _process_traces_parallel(
    st,
    inv_path: str,
    cfg: BaseProcessConfig,
    progress: Callable[[str], None] | None,
    is_cancelled: Callable[[], bool] | None,
) -> tuple[list[dict[str, str]], int]:
    """Process traces in parallel using ProcessPoolExecutor.

    Returns (failed_traces, processed_count).
    """
    from concurrent.futures import ProcessPoolExecutor, as_completed
    import os

    ntr = len(st)
    failed_response_traces: list[dict[str, str]] = []

    # Serialize traces for pickling to worker processes
    trace_data_list = [(i, tr.data.copy(), dict(tr.stats)) for i, tr in enumerate(st)]

    # Determine number of workers
    max_workers = cfg.max_workers
    if max_workers is None:
        max_workers = min(os.cpu_count() or 1, ntr)
    max_workers = max(1, min(max_workers, ntr))

    if progress:
        progress(f"Processing {ntr} traces using {max_workers} workers...")

    completed_count = 0
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        # Submit all tasks
        future_to_idx = {
            executor.submit(_process_single_trace, idx, data, stats, inv_path, cfg): idx
            for idx, data, stats in trace_data_list
        }

        # Collect results as they complete
        for future in as_completed(future_to_idx):
            if is_cancelled and is_cancelled():
                executor.shutdown(wait=False, cancel_futures=True)
                return failed_response_traces, completed_count

            result: _ProcessResult = future.result()
            completed_count += 1

            if progress:
                progress(
                    f"Response removal: {result.trace_id} ({completed_count}/{ntr})"
                )

            if result.success:
                # Update the trace in the stream with processed data
                st[result.trace_idx].data = result.trace_data
                st[result.trace_idx].stats = Stats(result.trace_stats)
            else:
                # Track failure
                stats = trace_data_list[result.trace_idx][2]
                failed_response_traces.append(
                    {
                        "network": str(stats.get("network", "")),
                        "station": str(stats.get("station", "")),
                        "channel": str(stats.get("channel", "")),
                        "location": str(stats.get("location", "")),
                    }
                )

    return failed_response_traces, completed_count


def base_process_mseed(
    raw_mseed: str | Path,
    stationxml: str | Path,
    out_mseed: str | Path,
    cfg: BaseProcessConfig = BaseProcessConfig(),
    progress: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> Path | None:
    """Create a base-processed MiniSEED.

    Steps (MVP):
    - read raw stream and StationXML inventory
    - detrend + taper
    - remove instrument response to cfg.output (parallel or sequential)

    Notes:
    - If response removal fails for a trace, we keep that trace in its original units
      and mark it as failed for exclusion from amplitude calculations.
    - Parallel processing is used by default with max_workers=None (uses CPU count).
    """
    raw_mseed = Path(raw_mseed)
    stationxml = Path(stationxml)
    out_mseed = Path(out_mseed)
    out_mseed.parent.mkdir(parents=True, exist_ok=True)

    if is_cancelled and is_cancelled():
        return None

    if progress:
        progress(f"Reading {raw_mseed.name}...")
    st = read(str(raw_mseed))
    if progress:
        progress(f"Reading inventory {stationxml.name}...")
    inv = read_inventory(str(stationxml))

    if is_cancelled and is_cancelled():
        return None

    if cfg.detrend:
        st.detrend("demean")
        st.detrend("linear")
    if cfg.taper:
        st.taper(float(cfg.taper_fraction))

    ntr = len(st)

    # Choose parallel or sequential processing
    if cfg.parallel and ntr > 1:
        failed_response_traces, processed = _process_traces_parallel(
            st, str(stationxml), cfg, progress, is_cancelled
        )
    else:
        failed_response_traces, processed = _process_traces_sequential(
            st, inv, cfg, progress, is_cancelled
        )

    if is_cancelled and is_cancelled():
        return None

    # Normalize dtype/encoding for writing.
    for tr in st:
        try:
            tr.data = tr.data.astype(np.float32)
        except Exception:
            continue

        try:
            if hasattr(tr.stats, "mseed") and hasattr(tr.stats.mseed, "record_length"):
                del tr.stats.mseed.record_length
        except Exception:
            pass

    st.write(str(out_mseed), format="MSEED", encoding="FLOAT32", reclen=512)

    # Write response status file for amplitude calculation exclusion
    response_status_path = out_mseed.with_suffix(".response_status.json")
    try:
        import json

        response_status = {
            "output_units": cfg.output,
            "failed_traces": failed_response_traces,
            "failed_count": len(failed_response_traces),
            "total_traces": ntr,
            "parallel": cfg.parallel,
            "processed": processed,
        }
        response_status_path.write_text(json.dumps(response_status, indent=2))
    except Exception:
        # Non-critical: if we can't write status file, continue anyway
        pass

    return out_mseed
