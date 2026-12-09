from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Iterable
from pathlib import Path

from obspy.core.utcdatetime import UTCDateTime
from obspy.core.stream import Stream
from obspy.core.inventory import Inventory

from focmech_gui.domain.event import Event
from focmech_gui.domain.station import StationChannel
from focmech_gui.services.fdsn_client import make_fdsn_client, station_query_options


@dataclass(frozen=True)
class WaveformDownloadConfig:
    base_url: str = "https://service.earthscope.org"
    pad_before_s: float = 60.0
    pad_after_s: float = 300.0
    # None means "no limit".
    max_stations: int | None = None
    bulk_chunk_size: int = 800
    stations_chunk_size: int = 50


@dataclass(frozen=True)
class DownloadedEventData:
    waveforms_mseed: Path
    stationxml: Path


def _sig(parts: list[str]) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()[:16]


def download_event_data(
    project_dir: str | Path,
    event: Event,
    station_channels: list[StationChannel],
    cfg: WaveformDownloadConfig,
    user: str | None = None,
    password: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> DownloadedEventData:
    """Download raw waveforms + StationXML for an event.

    Behavior:
    - downloads exact (net, sta, loc, chan) combinations present in station_channels
    - by default downloads all unique stations; cfg.max_stations can limit for safety
    - chunks FDSN requests to avoid server-side limits
    - stores one MiniSEED and one StationXML per event+signature
    """
    project_dir = Path(project_dir)
    cache_root = project_dir / "cache"
    wf_dir = cache_root / "waveforms" / "raw" / event.event_id
    inv_dir = cache_root / "inventories" / event.event_id
    wf_dir.mkdir(parents=True, exist_ok=True)
    inv_dir.mkdir(parents=True, exist_ok=True)

    # Select stations (optionally limited).
    all_station_keys = sorted({(sc.network, sc.station) for sc in station_channels})
    if cfg.max_stations is not None:
        station_keys = all_station_keys[: int(cfg.max_stations)]
    else:
        station_keys = all_station_keys

    station_key_set = set(station_keys)
    selected = [
        sc for sc in station_channels if (sc.network, sc.station) in station_key_set
    ]
    selected = sorted(
        selected, key=lambda s: (s.network, s.station, s.location, s.channel)
    )

    t0 = UTCDateTime(event.origin_time_utc) - cfg.pad_before_s
    t1 = UTCDateTime(event.origin_time_utc) + cfg.pad_after_s

    signature = _sig(
        [
            event.event_id,
            cfg.base_url,
            t0.isoformat(),
            t1.isoformat(),
            f"auth_user={(user or '').strip().lower() if password else ''}",
        ]
        + [sc.seed_id for sc in selected]
    )

    mseed_path = wf_dir / f"waveforms_{signature}.mseed"
    stationxml_path = inv_dir / f"stations_{signature}.xml"

    if mseed_path.exists() and stationxml_path.exists():
        return DownloadedEventData(
            waveforms_mseed=mseed_path, stationxml=stationxml_path
        )

    client = make_fdsn_client(cfg.base_url, user=user, password=password)

    def chunks(seq: list, size: int) -> Iterable[list]:
        for i in range(0, len(seq), size):
            yield seq[i : i + size]

    def report(msg: str) -> None:
        if progress is not None:
            try:
                progress(msg)
            except Exception:
                pass

    auth_enabled = bool(user and password)
    report(f"Auth enabled: {'yes' if auth_enabled else 'no'}")
    report(f"Auth user: {((user or '').strip() or '(none)')}")
    report(f"Auth password length: {len(password or '')}")
    try:
        probe = client._build_url("dataselect", "query", {"net": "IU"})
        report(
            f"Dataselect endpoint: {'queryauth' if 'queryauth' in probe else 'query'}"
        )
    except Exception:
        pass

    def fetch_bulk(reqs: list[tuple]) -> Stream:
        """Fetch waveforms with recursive split on failure."""
        if not reqs:
            return Stream()
        try:
            return client.get_waveforms_bulk(reqs)
        except Exception as e:  # noqa: BLE001
            if len(reqs) == 1:
                n, s, loc, cha, *_ = reqs[0]
                report(
                    f"WARN: waveforms failed for {n}.{s}.{loc}.{cha}: {type(e).__name__}: {e}"
                )
                return Stream()
            mid = len(reqs) // 2
            return fetch_bulk(reqs[:mid]) + fetch_bulk(reqs[mid:])

    def fetch_single_channel(
        net: str,
        sta: str,
        loc: str,
        cha: str,
        client_override=None,
    ) -> tuple[Stream, str]:
        """Fetch one channel with location fallbacks.

        Returns (stream, reason) where reason is "ok", "empty", or exception class.
        """
        c = client_override or client
        loc_tries = [loc or "", "--", "*"]
        tried: set[str] = set()
        last_reason = "empty"
        for loc_try in loc_tries:
            if loc_try in tried:
                continue
            tried.add(loc_try)
            try:
                st = c.get_waveforms(net, sta, loc_try, cha, t0, t1)
                if len(st) > 0:
                    return st, "ok"
                last_reason = "empty"
            except Exception as e:  # noqa: BLE001
                last_reason = type(e).__name__
        return Stream(), last_reason

    bulk = [
        (sc.network, sc.station, sc.location or "", sc.channel, t0, t1)
        for sc in selected
    ]

    report(f"Waveform window: {t0.isoformat()} .. {t1.isoformat()}")
    report(f"Requested stations: {len(station_keys)}")
    report(f"Requested channels: {len(selected)}")

    st_all = Stream()
    for i, b in enumerate(chunks(bulk, int(cfg.bulk_chunk_size)), start=1):
        report(f"Waveforms chunk {i}: requests={len(b)}")
        st_all += fetch_bulk(b)

    by_station: dict[tuple[str, str], list[StationChannel]] = {}
    for sc in selected:
        by_station.setdefault((sc.network, sc.station), []).append(sc)

    returned_station_keys = {(tr.stats.network, tr.stats.station) for tr in st_all}
    missing_station_keys = sorted(set(station_keys) - returned_station_keys)
    report(f"Returned stations in stream: {len(returned_station_keys)}")
    if missing_station_keys:
        report(f"Missing stations after download: {len(missing_station_keys)}")

    if (
        auth_enabled
        and missing_station_keys
        and len(station_keys) >= 10
        and len(returned_station_keys) <= 5
    ):
        # Fallback path for sparse auth bulk returns: retry missing stations
        # with per-channel single requests.
        report(
            f"Retrying missing stations individually: {len(missing_station_keys)}"
        )
        recovered_station_keys: set[tuple[str, str]] = set()
        recovered_traces = 0
        for net, sta in missing_station_keys:
            chans = by_station.get((net, sta), [])
            st_station = Stream()
            for sc in chans:
                st_sc, _ = fetch_single_channel(
                    sc.network,
                    sc.station,
                    sc.location,
                    sc.channel,
                )
                st_station += st_sc
            if len(st_station) > 0:
                st_all += st_station
                recovered_station_keys.add((net, sta))
                recovered_traces += len(st_station)
        if recovered_station_keys:
            report(
                "Recovered by single-channel retries: "
                f"stations={len(recovered_station_keys)} traces={recovered_traces}"
            )
        returned_station_keys = {(tr.stats.network, tr.stats.station) for tr in st_all}
        missing_station_keys = sorted(set(station_keys) - returned_station_keys)
        report(f"Returned stations after retries: {len(returned_station_keys)}")
        if missing_station_keys:
            report(f"Missing stations after retries: {len(missing_station_keys)}")

    if (
        auth_enabled
        and len(station_keys) >= 10
        and len(returned_station_keys) <= 5
        and missing_station_keys
    ):
        sample = missing_station_keys[:12]
        reason_counts: Counter[str] = Counter()
        auth_ok = 0
        anon_ok = 0
        anon_client = make_fdsn_client(cfg.base_url, user=None, password=None)
        for net, sta in sample:
            chans = by_station.get((net, sta), [])
            if not chans:
                continue
            got_data_auth = False
            last_reason = "unknown"
            # Probe several channels per station to avoid false negatives
            # from an arbitrary first-channel test.
            for probe_sc in chans[:6]:
                st_probe, reason = fetch_single_channel(
                    net,
                    sta,
                    probe_sc.location,
                    probe_sc.channel,
                )
                if len(st_probe) > 0:
                    got_data_auth = True
                    break
                last_reason = reason
            if got_data_auth:
                auth_ok += 1

            got_data_anon = False
            for probe_sc in chans[:3]:
                st_probe_anon, _ = fetch_single_channel(
                    net,
                    sta,
                    probe_sc.location,
                    probe_sc.channel,
                    client_override=anon_client,
                )
                if len(st_probe_anon) > 0:
                    got_data_anon = True
                    break
            if got_data_anon:
                anon_ok += 1

            reason_counts["ok" if got_data_auth else last_reason] += 1

        report(
            "Missing-station probe summary: "
            + ", ".join(f"{k}={v}" for k, v in sorted(reason_counts.items()))
        )
        report(f"Missing-station auth-vs-anon probe: auth_ok={auth_ok} anon_ok={anon_ok}")
        if auth_ok == 0 and anon_ok == 0:
            report(
                "INFO: Authenticated and anonymous probes both returned no data for sampled missing stations. "
                "If these stations are known to have data, re-enter EarthScope credentials in the Auth dialog "
                "to bypass any stale saved password and retry."
            )
        if reason_counts and sum(v for k, v in reason_counts.items() if k != "ok") > 0:
            report(
                "INFO: queryauth is active, but sampled missing stations return no data/errors. "
                "This can indicate station-level authorization mismatch, "
                "requested channels/window mismatch, or no waveform in the requested window."
            )

    # Normalize record length on write (raw data encoding remains ObsPy-chosen).
    # Avoid mixed record lengths when combining streams.
    for tr in st_all:
        try:
            if hasattr(tr.stats, "mseed") and hasattr(tr.stats.mseed, "record_length"):
                del tr.stats.mseed.record_length
        except Exception:
            pass

    st_all.write(str(mseed_path), format="MSEED", reclen=512)

    # StationXML: request response for selected stations.
    def fetch_stations(nets: list[str], stas: list[str]) -> Inventory:
        return client.get_stations(
            network=",".join(nets),
            station=",".join(stas),
            starttime=t0,
            endtime=t1,
            level="response",
            includerestricted=True,
            **station_query_options(cfg.base_url, True),
        )

    inv_all: Inventory | None = None
    for i, ss in enumerate(chunks(station_keys, int(cfg.stations_chunk_size)), start=1):
        nets = sorted({n for n, _ in ss})
        stas = sorted({s for _, s in ss})
        report(f"StationXML chunk {i}: nets={len(nets)} stations={len(stas)}")
        try:
            inv = fetch_stations(nets, stas)
        except Exception as e:  # noqa: BLE001
            # Split further by station to salvage partial.
            report(f"WARN: StationXML chunk failed: {type(e).__name__}: {e}")
            inv = Inventory(networks=[], source="")
            for n, s in ss:
                try:
                    inv += fetch_stations([n], [s])
                except Exception:
                    report(f"WARN: StationXML failed for {n}.{s}")
        inv_all = inv if inv_all is None else (inv_all + inv)

    if inv_all is None:
        raise RuntimeError("No StationXML inventory returned")
    inv_all.write(str(stationxml_path), format="STATIONXML")

    return DownloadedEventData(waveforms_mseed=mseed_path, stationxml=stationxml_path)
