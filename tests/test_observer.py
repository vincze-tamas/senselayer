"""Offline observer acceptance: synthetic inputs, no Muse/hardware claims."""
import io
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from pipeline.observer import ObserverConfig, make_demo_csv, read_recording, replay


def load(text, units="uV"):
    return read_recording(io.StringIO(text), units=units)


def test_channel_names_not_column_positions():
    r = load("TP10,timestamps,AF8,TP9,AF7,AUX\n4,0,3,1,2,99\n")
    assert r.samples.tolist() == [[1, 2, 3, 4]]
    assert r.timestamps.tolist() == [0]


def test_volts_are_converted_exactly_once():
    r = load("timestamp,TP9,AF7,AF8,TP10\n0,0.00001,0.00002,0.00003,0.00004\n", "V")
    assert r.samples[0] == pytest.approx([10, 20, 30, 40])


@pytest.mark.parametrize("header", ["timestamp,TP9,AF7,AF8", "timestamp,TP9,AF7,AF8,TP9", "timestamp,timestamps,TP9,AF7,AF8,TP10"])
def test_ambiguous_or_missing_columns_rejected(header):
    with pytest.raises(ValueError):
        load(header + "\n" + ",".join("0" for _ in header.split(",")))


@pytest.mark.parametrize("row", ['0,800,800,800,"800', '0,800,800,800,"8"00'])
def test_malformed_csv_quoting_rejected(row):
    with pytest.raises(ValueError, match="Malformed CSV"):
        load("timestamp,TP9,AF7,AF8,TP10\n" + row)


def test_cli_rejects_malformed_quoting_without_report(tmp_path):
    lines = make_demo_csv().splitlines()[:1 + 4 * 512]
    prefix, value = lines[-1].rsplit(",", 1)
    lines[-1] = prefix + ',"' + value  # Deliberately unterminated quoted field.
    source = tmp_path / "malformed.csv"
    source.write_text("\n".join(lines))
    target = tmp_path / "must-not-exist.json"
    cmd = [sys.executable, "-m", "pipeline.observer", str(source), "--units", "uV", "--synthetic", "--output", str(target)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 2
    assert "Malformed CSV" in result.stderr
    assert not target.exists()


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "oops"])
def test_invalid_timestamp_rejected(value):
    with pytest.raises(ValueError):
        load(f"timestamp,TP9,AF7,AF8,TP10\n{value},1,2,3,4\n")


def test_bad_sample_not_silently_discarded():
    r = load("timestamp,TP9,AF7,AF8,TP10\n0,nan,2,3,4\n")
    assert len(r.samples) == 1 and math.isnan(r.samples[0, 0])


@pytest.mark.parametrize("units", ["mV", "", None])
def test_explicit_supported_units_required(units):
    with pytest.raises(ValueError):
        load("timestamp,TP9,AF7,AF8,TP10\n0,1,2,3,4\n", units)


def test_demo_calibrates_then_detects_synthetic_alpha_change():
    result = replay(load(make_demo_csv()), ObserverConfig(), source_kind="synthetic_fixture")
    states = [w["state"] for w in result["windows"]]
    assert states[:3] == ["CALIBRATING"] * 3
    assert "OBSERVING" in states and "ALPHA_RISE" in states and "BLOCKED" in states
    assert result["source_kind"] == "synthetic_fixture"
    assert result["actuation_enabled"] is False and result["physiology_validated"] is False
    assert all(w["motion_command"] == "NONE" for w in result["windows"])
    json.dumps(result, allow_nan=False)


def test_repeat_replay_is_identical():
    r = load(make_demo_csv())
    assert replay(r, ObserverConfig()) == replay(r, ObserverConfig())


@pytest.mark.parametrize("fault", ["nan", "flatline", "gap", "duplicate", "backwards", "boundary_gap"])
def test_bad_window_blocks_and_restarts_calibration(fault):
    r = load(make_demo_csv())
    n = 512
    if fault == "nan":
        r.samples[3*n, 0] = np.nan
    elif fault == "flatline":
        r.samples[3*n:4*n, :] = 0
    elif fault == "gap":
        r.timestamps[3*n+1:] += 1
    elif fault == "duplicate":
        r.timestamps[3*n+1] = r.timestamps[3*n]
    elif fault == "backwards":
        r.timestamps[3*n+1] = r.timestamps[3*n] - 1
    else:
        r.timestamps[3*n:] += 1
    out = replay(r, ObserverConfig())
    assert out["windows"][3]["state"] == "BLOCKED"
    assert out["windows"][3]["features"] is None
    assert out["windows"][4]["state"] == "CALIBRATING"
    assert out["windows"][4]["baseline"] is None


def test_incomplete_tail_never_classified():
    r = load(make_demo_csv())
    r.timestamps = r.timestamps[:-1]
    r.samples = r.samples[:-1]
    last = replay(r, ObserverConfig())["windows"][-1]
    assert last["state"] == "BLOCKED" and "incomplete_window" in last["reasons"]


def test_healthy_recording_without_baseline_never_emits_event():
    r = load(make_demo_csv())
    r.timestamps, r.samples = r.timestamps[:1024], r.samples[:1024]
    out = replay(r, ObserverConfig())
    assert all(w["state"] == "CALIBRATING" for w in out["windows"])


@pytest.mark.parametrize("kwargs", [{"sample_rate": 0}, {"sample_rate": True}, {"window_seconds": 0}, {"calibration_windows": 0}, {"alpha_delta": -0.1}, {"alpha_delta": float("nan")}, {"timing_tolerance": 1}, {"sample_rate": 50}])
def test_invalid_config_rejected(kwargs):
    with pytest.raises(ValueError):
        ObserverConfig(**kwargs)


def test_oversized_input_and_invalid_rows_rejected():
    with pytest.raises(ValueError):
        read_recording(io.StringIO(make_demo_csv()), units="uV", max_rows=2)
    with pytest.raises(ValueError):
        load("timestamp,TP9,AF7,AF8,TP10\n0,1,2,3\n")
    with pytest.raises(ValueError):
        load("timestamp,TP9,AF7,AF8,TP10\n0,1,2,3,1e308\n")


def test_cli_writes_report_and_refuses_overwrite(tmp_path):
    p = tmp_path / "samples.csv"
    p.write_text(make_demo_csv())
    out = tmp_path / "report.json"
    cmd = [sys.executable, "-m", "pipeline.observer", str(p), "--units", "uV", "--synthetic", "--output", str(out)]
    run = subprocess.run(cmd, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    original = out.read_bytes()
    assert json.loads(original)["source_kind"] == "synthetic_fixture"
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert out.read_bytes() == original


def test_streamlit_demo_is_explicitly_synthetic():
    from streamlit.testing.v1 import AppTest
    root = Path(__file__).resolve().parents[1]
    at = AppTest.from_file(str(root / "observer_ui.py")).run()
    assert not at.exception
    at.button(key="demo").click().run()
    assert not at.exception
    assert any("SYNTHETIC" in x.value for x in at.warning)
    assert at.session_state["observer_report"]["source_kind"] == "synthetic_fixture"
    assert at.session_state["observer_report"]["actuation_enabled"] is False
