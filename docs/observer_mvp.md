# Muse 2 → robot: offline observer MVP

## Goal and boundary

The eventual target is the owner's purchased **2WD aluminium robot chassis**, **ESP32-S3-N16R8-M-OV5640** camera board (16 MB Flash / 8 MB PSRAM), **TB6612FNG dual DC driver**, 4×AA switched holder and male–female jumpers. Product names were verified from the owner's order emails; this is **not** verification of electrical compatibility, motor ratings, wiring, pin allocation or delivered contents. No personal/order/payment data belongs in the repository.

This first milestone is **recorded samples → quality gate → experimental features → visible state and JSON window log**. It has no BLE/LSL connection, network sender, motor command, ESP32 firmware, driver output or deployment change. The larger `bci_robot_spec.md` remains future/background design, not this milestone's acceptance checklist.

## Fixed MVP acceptance criteria

1. Read UTF-8 CSV using channel **names**, never positional assumptions. Require exactly one `timestamp` or `timestamps` column in seconds and all four named channels `TP9,AF7,AF8,TP10`; extra columns such as AUX are ignored. Duplicate/missing headings and malformed rows fail explicitly.
2. Require the caller to identify sample units as `uV` or `V`; convert volts once. Non-finite samples remain present and block their windows; do not silently discard them. Non-finite timestamps or gross unsupported numeric scale reject the input. Maximum 250,000 samples and 32 MiB at CLI/UI input.
3. Default: 256 Hz, non-overlapping two-second windows. Check interval continuity, including the boundary between windows; reject non-monotonic timestamps, gaps/jitter beyond the declared engineering tolerance (25% of one nominal interval), and incomplete tails. This is a fixed recording-input contract, not demonstrated live transport capability.
4. Reuse `pipeline.eeg_quality.analyze_quality` without changing its thresholds. Only `good` windows can contribute features/calibration. Any blocked window clears the experimental baseline; require three new consecutive good windows after a fault.
5. Display `CALIBRATING`, `OBSERVING`, `ALPHA_RISE` or `BLOCKED` with reasons. The first three consecutive good windows establish a median baseline. `ALPHA_RISE` means the mean per-channel 8–12 Hz / 4–45 Hz tapered FFT power ratio exceeds that baseline by **0.15 absolute ratio units**. This is an explicit experimental parameter, not a physiological constant, intent decoder, eye-state detector or control recommendation. Calibration segments are not automatically known resting/open-eye segments.
6. Every window records `motion_command: NONE`; the report always declares `actuation_enabled: false` and `physiology_validated: false`. A successful CLI exit means a report was written, not that signals were healthy or a classifier was validated.
7. Deliver a standalone local UI and a deterministic CLI JSON report. Clearly label synthetic fixtures and uploaded, independently unverified recordings. No silent synthetic fallback. Refuse to overwrite an existing report. Existing live receiver/dashboard/storage and install scripts are unchanged.

## Run

Use the existing project environment or install the existing requirements in a separate venv. No new dependency is required.

```sh
python -m pipeline.observer --demo --output demo-report.json
python -m pipeline.observer recording.csv --units uV --output recording-report.json
python -m streamlit run observer_ui.py --server.address 127.0.0.1 --server.port 8502
```

The UI is a separate app, not an update to the running dashboard. Do not expose it publicly or replace the live service. It has no background server/scheduler installed by this milestone.

Example CSV:

```csv
timestamp,TP9,AF7,AF8,TP10
0.000000000,800,805,810,815
0.003906250,810,815,820,825
```

This tiny example illustrates the schema only; it is not enough for a complete analysis window. The built-in `make_demo_csv()` generates explicitly synthetic baseline/alpha-change/flatline scenarios for software tests. Synthetic success establishes software behaviour only. No actual Muse recording was available to this implementation run, and none is fabricated as real data.

## What comes next

After software acceptance, obtain one explicitly identified real Muse recording and inspect it with this observer. Live collection, physical robot wiring, electrical/power compatibility, calibration/detection evaluation and any motor tests are separate later gates. Decide whether Muse 2 is useful from measured recordings before considering different BCI hardware. This milestone does not choose the future motor authorization, session/reset protocol, pinout or physiological thresholds.
