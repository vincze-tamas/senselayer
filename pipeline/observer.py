"""Deterministic, recording-only EEG observer. No device or command transport.

Features and thresholds are experimental engineering indicators, not intent
recognition, medical diagnostics, or permission to move the target robot.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
import io
import json
from pathlib import Path
import sys

import numpy as np

from pipeline.eeg_quality import DEFAULT_CHANNEL_NAMES, analyze_quality


@dataclass(frozen=True)
class ObserverConfig:
    sample_rate: int = 256
    window_seconds: float = 2.0
    calibration_windows: int = 3
    alpha_delta: float = 0.15
    timing_tolerance: float = 0.25

    def __post_init__(self):
        if type(self.sample_rate) is not int or not 100 <= self.sample_rate <= 1024:
            raise ValueError("sample_rate must be an integer between 100 and 1024")
        if type(self.calibration_windows) is not int or not 1 <= self.calibration_windows <= 100:
            raise ValueError("calibration_windows must be between 1 and 100")
        for name, low, high in [("window_seconds", 0.5, 10), ("alpha_delta", 0, 1), ("timing_tolerance", 0, 0.5)]:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or not low <= value <= high:
                raise ValueError(f"Invalid {name}")
        if not float(self.sample_rate * self.window_seconds).is_integer():
            raise ValueError("window_seconds must specify a whole number of samples")


@dataclass
class Recording:
    timestamps: np.ndarray
    samples: np.ndarray


def _csv_rows(stream):
    try:
        yield from csv.reader(stream, strict=True)
    except csv.Error:
        raise ValueError("Malformed CSV quoting or field structure") from None


def read_recording(stream, *, units: str, max_rows: int = 250_000) -> Recording:
    """CSV samples in named channels; preserve invalid numeric samples for gating.

    Timestamps must be finite seconds. An invalid sample value is NOT silently
    dropped. Only explicitly specified volts are converted to microvolts.
    """
    if units not in ("uV", "V"):
        raise ValueError("Specify units explicitly: uV or V")
    if type(max_rows) is not int or max_rows < 1:
        raise ValueError("max_rows must be positive")
    rows = _csv_rows(stream)
    try:
        names = next(rows)
    except StopIteration:
        raise ValueError("Empty recording") from None
    if len(set(names)) != len(names):
        raise ValueError("Duplicate column names")
    time_names = [n for n in ("timestamp", "timestamps") if n in names]
    if len(time_names) != 1 or any(n not in names for n in DEFAULT_CHANNEL_NAMES):
        raise ValueError("Require one timestamp/timestamps column and TP9, AF7, AF8, TP10")
    ti = names.index(time_names[0])
    ci = [names.index(n) for n in DEFAULT_CHANNEL_NAMES]
    times, samples = [], []
    for row_number, row in enumerate(rows, 2):
        if len(times) >= max_rows:
            raise ValueError("Recording exceeds the row limit")
        if len(row) != len(names):
            raise ValueError(f"Invalid column count at row {row_number}")
        try:
            t = float(row[ti])
            raw = [float(row[i]) for i in ci]
        except (ValueError, OverflowError):
            raise ValueError(f"Invalid number at row {row_number}") from None
        if not np.isfinite(t):
            raise ValueError(f"Non-finite timestamp at row {row_number}")
        values = [v * (1_000_000 if units == "V" else 1) for v in raw]
        # Reject numerical overflow/impossible engineering scale, not a medical cutoff.
        if any(np.isfinite(v) and abs(v) > 1_000_000 for v in values) or any(np.isfinite(a) and not np.isfinite(b) for a, b in zip(raw, values)):
            raise ValueError(f"Sample magnitude outside supported range at row {row_number}")
        times.append(t)
        samples.append(values)
    if not times:
        raise ValueError("Recording has no samples")
    return Recording(np.asarray(times, dtype=float), np.asarray(samples, dtype=float))


def _features(values, sample_rate):
    centered = values - np.median(values, axis=0)
    tapered = centered * np.hanning(len(values))[:, None]
    powers = np.abs(np.fft.rfft(tapered, axis=0)) ** 2
    hz = np.fft.rfftfreq(len(values), d=1 / sample_rate)
    total = powers[(hz >= 4) & (hz <= 45)].sum(axis=0)
    alpha = powers[(hz >= 8) & (hz <= 12)].sum(axis=0)
    if np.any(total <= 0) or not np.all(np.isfinite(total)):
        return None
    ratios = alpha / total
    return {"alpha_ratio": float(np.mean(ratios)),
            "alpha_ratio_by_channel": dict(zip(DEFAULT_CHANNEL_NAMES, map(float, ratios))),
            "peak_to_peak_uv": dict(zip(DEFAULT_CHANNEL_NAMES, map(float, np.ptp(values, axis=0))))}


def replay(recording: Recording, config: ObserverConfig, *, source_kind="unverified_recording") -> dict:
    """Replay non-overlapping windows; any fault discards baseline/calibration.

    Replay time is recorded sample time, never current wall clock. No source
    freshness or end-to-end live latency guarantee is inferred from this run.
    """
    if source_kind not in ("unverified_recording", "synthetic_fixture"):
        raise ValueError("Unsupported source provenance")
    times, data = recording.timestamps, recording.samples
    if times.ndim != 1 or data.shape != (len(times), 4) or not len(times) or not np.all(np.isfinite(times)):
        raise ValueError("Invalid recording arrays")
    if np.any(np.abs(data[np.isfinite(data)]) > 1_000_000):
        raise ValueError("Sample magnitude outside supported range")
    size = int(config.sample_rate * config.window_seconds)
    baseline = None
    calibration = []
    windows = []
    for start in range(0, len(times), size):
        end = min(start + size, len(times))
        values = data[start:end]
        reasons = []
        if end - start != size:
            reasons.append("incomplete_window")
        # Include the previous-window boundary: gaps cannot disappear at a cut.
        intervals = np.diff(times[max(0, start - 1):end])
        expected = 1 / config.sample_rate
        if np.any(intervals <= 0):
            reasons.append("non_monotonic_time")
        if np.any(np.abs(intervals - expected) > expected * config.timing_tolerance):
            reasons.append("sample_timing_gap_or_jitter")
        quality = {"label": "unknown", "score": None, "channel_quality": {}, "artifact_flags": []}
        features = None
        if not reasons:
            q = analyze_quality(values, config.sample_rate)
            quality = asdict(q)
            quality["artifact_flags"] = list(q.artifact_flags)
            if q.label != "good":
                reasons.append("quality_not_good")
                reasons.extend(q.artifact_flags)
            else:
                features = _features(values, config.sample_rate)
                if features is None:
                    reasons.append("invalid_feature_denominator")
        if reasons:
            state = "BLOCKED"
            baseline = None
            calibration = []
            features = None
        elif baseline is None:
            state = "CALIBRATING"
            calibration.append(features["alpha_ratio"])
            if len(calibration) == config.calibration_windows:
                baseline = float(np.median(calibration))
        else:
            state = "ALPHA_RISE" if features["alpha_ratio"] > baseline + config.alpha_delta else "OBSERVING"
        windows.append({"window": len(windows), "start_seconds": float(times[start]),
                        "end_seconds": float(times[end - 1]), "samples": end - start,
                        "state": state, "reasons": list(dict.fromkeys(reasons)),
                        "quality": quality, "features": features, "baseline": baseline,
                        "threshold": baseline + config.alpha_delta if baseline is not None else None,
                        "motion_command": "NONE"})
    return {"schema_version": 1, "kind": "offline_replay_observer", "source_kind": source_kind,
            "units": "uV", "channel_names": list(DEFAULT_CHANNEL_NAMES), "config": asdict(config),
            "actuation_enabled": False, "physiology_validated": False,
            "notice": "Experimental signal indicator only; not intent decoding or a robot command.",
            "windows": windows}


def make_demo_csv() -> str:
    """Explicit SYNTHETIC test fixture, never a substitute for Muse recordings."""
    fs = 256
    t = np.arange(8 * 512) / fs
    alpha_amp = np.where(t < 10, 10.0, 30.0)
    theta_amp = np.where(t < 10, 20.0, 10.0)
    columns = [alpha_amp * np.sin(2 * np.pi * 10 * t + k / 5) + theta_amp * np.sin(2 * np.pi * 6 * t + k / 5) + 800 for k in range(4)]
    data = np.column_stack(columns)
    data[7 * 512:] = 0  # Known synthetic dropout/flatline, not a real observation.
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["timestamp", *DEFAULT_CHANNEL_NAMES])
    writer.writerows([[f"{stamp:.9f}", *map(lambda v: f"{v:.9f}", row)] for stamp, row in zip(t, data)])
    return out.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", nargs="?", type=Path)
    parser.add_argument("--units", choices=["uV", "V"])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--synthetic", action="store_true", help="Label input as a synthetic fixture")
    parser.add_argument("--demo", action="store_true", help="Run the built-in synthetic fixture")
    args = parser.parse_args(argv)
    try:
        if args.demo:
            if args.recording or args.units:
                raise ValueError("--demo cannot be combined with a recording or --units")
            recording = read_recording(io.StringIO(make_demo_csv()), units="uV")
        else:
            if not args.recording or not args.units:
                raise ValueError("Specify a recording and explicit --units, or --demo")
            if args.recording.stat().st_size > 32 * 1024 * 1024:
                raise ValueError("Recording exceeds 32 MiB")
            with args.recording.open(encoding="utf-8-sig", newline="") as stream:
                recording = read_recording(stream, units=args.units)
        report = replay(recording, ObserverConfig(), source_kind="synthetic_fixture" if args.demo or args.synthetic else "unverified_recording")
        serialized = json.dumps(report, indent=2, allow_nan=False) + "\n"
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(serialized)
        print(f"Offline report: {args.output}; windows={len(report['windows'])}; actuation=disabled")
        return 0
    except (OSError, ValueError, UnicodeError) as error:
        print(f"Observer failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
