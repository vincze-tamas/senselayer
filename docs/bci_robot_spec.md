# BCI Robot Control — Engineering Specification

Status: design specification for a non-actuating research prototype; proposed behavior is not evidence of implemented or validated safety behavior. No neurophysiological detection, threshold, latency, or hardware safety claim is validated without measurement. This document is not a certified safety system and must not be used to control a human-carrying or otherwise hazardous vehicle. Planned validation is limited to appropriately controlled research; any future physical testing requires separate authorization and independent review. Existing components must be distinguished from planned components: repository modules and interfaces are not assumed implemented merely because they appear in this design. All thresholds and timings below are hypothetical starting points requiring calibration and measurement.

## 1. Scope and safety goals

Define a planned fail-closed pipeline from Muse 2 EEG to an ESP32-S3 motor controller. The controller shall accept only fresh, valid, bounded commands. Loss of stream, invalid signal quality, uncertain intent, protocol faults, or an explicit stop shall result in zero commanded motor output. Emergency stop has priority over every motion command and cannot be cleared by a stale packet or a single classifier event.

Safety invariant: the host may request motion only while the link, source freshness, signal quality, and explicit arming conditions are all valid; the planned ESP32 independently enforces command validity, watchdog timeout, and zero-output fallback. Software stop is not a substitute for a physical emergency stop or motor power disconnect. Fail-closed behavior, a physical E-stop, and separate reset and re-arm are requirements, not validated hardware properties. This specification does not authorize merge or physical operation.

## 2. System architecture and dataflow

```text
Muse 2 (TP9, AF7, AF8, TP10; nominal 256 Hz)
  -> BLE acquisition / muselsl (existing status to be verified)
  -> LSL EEG stream
  -> live_source adapter (planned; validate/freshness)
  -> quality gate (eeg_quality.py; existing API/status to be verified)
  -> feature extractor (planned; alpha, EOG, EMG, confidence)
  -> safety supervisor + FSM / command arbiter (planned)
  -> control UDP sender (planned; separate from video port)
  -> ESP32-S3 receiver (planned; validate, deduplicate, watchdog, interlocks)
  -> motor driver PWM (planned; zero on every fault)
```

This is a proposed architecture, not a statement that the end-to-end pipeline exists. Modules shall exchange timestamped, typed records. Preserve original sample timestamp and monotonic receive time; never infer freshness solely from wall-clock time. The live_source adapter shall reject malformed channel maps, non-finite samples, impossible timestamps, and stale input. Only the safety supervisor/arbiter may produce motion commands. The ESP32 is the planned final authority for output limits and link timeout.

Suggested feature frame: `t_monotonic`, `source_age_ms`, `quality_ok`, `alpha_relative[channel_pair]`, `eog_event`, `emg_left/right`, `confidence`, and fault flags. Missing or invalid features are unknown, not zero. Unknown state must not authorize motion.

## 3. Muse 2 input contract

| Field | Requirement |
|---|---|
| Channels | TP9, AF7, AF8, TP10; labels mapped by name, not assumed array order |
| Nominal sample rate | 256 samples/second/channel; verify metadata and observed cadence |
| Units | Microvolts (µV) at feature-extractor boundary; verify upstream units and convert exactly once |
| Timestamp | LSL sample timestamp plus local monotonic receive timestamp |
| Sample validity | Finite value, valid channel, no railed/saturated marker, acceptable source age and continuity |

Do not silently substitute missing channels or resample without recording the operation. Detect gaps and duplicate/out-of-order timestamps. Processing windows must account for filter warm-up and edge artifacts; no actuator command may be based on an incomplete window.

## 4. Signal processing and intent features

All numeric cutoffs and thresholds are hypothetical calibration parameters, not universally valid physiological constants or validated detectors. Use per-session baselines, explicit confidence, hysteresis, and a quality gate. Filter design, order, phase behavior, window length, and artifact treatment must be documented and measured against replay fixtures. No classifier output overrides an emergency stop.

### 4.1 Safety gate: alpha gating

Compute 8–12 Hz band power from AF7/AF8 and/or TP9/TP10 using a documented window and PSD estimator. Relative alpha power is band power divided by a defined reference-band power over the same valid window; specify denominator, minimum denominator, and zero/near-zero behavior in implementation. Prefer dynamic per-session baseline calibration over a static fixed threshold: for example, record a hypothetical 5-second open-eyes and 5-second closed-eyes baseline and derive an individualized ratio and hysteresis. These durations and the resulting threshold are proposed only; both the protocol and thresholds require calibration and empirical validation for each setup/user. Recalibration conditions must be defined. Use persistence to avoid single-window noise trips, without delaying a safety stop once a configured trip is detected.

The eye-closure-associated alpha feature is only a planned heuristic, not a reliable eye-state measurement. Alpha can vary for many reasons. It may only inhibit/stop motion; it must never by itself arm or start. Require signal quality and suitable channel availability, and treat ambiguous or invalid alpha as unsafe. Stop remains latched until explicit safe reset, then a separate deliberate re-arm.

### 4.2 EOG: double-blink trigger

Use AF7/AF8 bipolar derivation (AF7 minus AF8, with polarity/orientation recorded) and a planned blink-band/time-domain detector. Start/stop intent requires a deliberate double-blink event, not a single blink. A candidate inter-blink interval is 250–500 ms; this is hypothetical and must be measured/calibrated, as must amplitude, duration, detection threshold, and the event time window. Explicitly calibrate thresholds for the user and electrode/signal conditions; no threshold or detector performance is validated here. Apply baseline correction, artifact/railing checks, refractory/debounce, stable-quality gating, and clear handling of prolonged/repeated blinks. A double blink may request an IDLE/ARMED_STOPPED transition only while stationary and never directly command motion. It cannot clear EMERGENCY_STOP; reset and re-arm remain separate actions, with the physical E-stop retained.

### 4.3 EMG-like activity: clench/chew intent

On TP9/TP10 temporal channels, a planned extractor may compute 20–50 Hz high-frequency power over valid windows and compare it with calibrated resting baseline. These scalp EEG electrodes are not dedicated facial EMG sensors. Bilateral temporal asymmetry (TP9 versus TP10) as a left/right jaw-muscle discriminator is particularly vulnerable to cross-talk, placement/contact variation, motion artifacts, and non-independent muscle pickup; do not assume it reliably indicates turn direction. Prefer a sequential state-change scheme (one validated signal advances direction/state) or allow direction reversal only through user-specific calibration with ambiguity rejection and measured validation. Simultaneous/conflicting or uncertain activity must stop, not guess. Any thresholds, intervals, mapping, and performance remain hypothetical and calibration-dependent. Constrain any future authorized testing; no reliable intent detection is claimed.

## 5. FSM and arbitration

### 5.1 States

- DISCONNECTED: no valid live source or actuator link; output stop.
- IDLE: connected and quality monitored, not armed; output stop.
- ARMED_STOPPED: explicitly armed, stationary; output stop pending valid intent.
- MOVING_FORWARD: bounded forward command under continuous safety supervision (planned only).
- TURNING_LEFT / TURNING_RIGHT: bounded differential wheel request (planned only); return to forward only after turn intent releases or configured short duration expires.
- EMERGENCY_STOP: latched zero-output state; highest priority, explicit reset and separate re-arm required.

### 5.2 Transition policy

- Any state -> EMERGENCY_STOP on alpha safety trip, invalid/poor signal quality, stale samples, malformed feature frame, contradictory intent, operator stop, UDP/ESP32 fault, or watchdog/link fault. Source/link failures may also enter DISCONNECTED, but output must be zero immediately.
- DISCONNECTED -> IDLE only after source and controller are present, fresh, valid, and stable for a configured qualification interval; never auto-arm.
- IDLE -> ARMED_STOPPED only on deliberate validated arm event and all interlocks passing.
- ARMED_STOPPED -> MOVING_FORWARD only on deliberate, validated forward intent, with all gates passing; otherwise remain stopped.
- MOVING_FORWARD -> TURNING_LEFT/RIGHT only on one unambiguous validated turn event or calibrated sequential direction-change action; bilateral asymmetry alone is not a validated mapping. Ambiguous intent -> stop/EMERGENCY_STOP according to fault severity.
- TURNING_LEFT/RIGHT -> MOVING_FORWARD on release/expiry and fresh valid forward authorization; otherwise -> ARMED_STOPPED.
- Any non-emergency state -> IDLE on normal disarm/stop event. EMERGENCY_STOP -> IDLE only through explicit reset after fault clearance and deliberate reset action; then require a separate arm event.

Arbitration priority, highest first: physical E-stop / ESP32 fault; host emergency stop and safety gate; stale/invalid quality; disarm/stop; motion intent; no intent. At every heartbeat, absence of current positive motion authorization means zero output. Do not retain a prior nonzero command through dropped frames.

### 5.3 Debounce and cooldown

All candidate values are hypothetical bench/replay tuning parameters, not measured or validated. Separate event qualification from safety response. Candidate feature windows 250–500 ms, event debounce 300–500 ms, refractory 500–800 ms, turn maximum 300–600 ms, source freshness limit 150 ms, and quality recovery at least 1 s require measurement and calibration. Safety stop must not be delayed by debounce/cooldown. Expose configured values and log them; do not represent these examples as demonstrated latency or safety.

## 6. UDP protocol and actuator behavior

Primary planned control protocol: a fixed 16-byte binary struct, preferred over minimal JSON to reduce parsing work and parsing latency/jitter. Proposed byte layout (network/big-endian; confirm and freeze during implementation): `magic` 2 bytes, `seq` 2 bytes, `cmd` 1 byte, `speed_l` 2 bytes signed, `speed_r` 2 bytes signed, `flags` 1 byte, `crc16` 2 bytes. These fields total 12 bytes, so reserve 4 bytes explicitly as zero-filled reserved/version-extension bytes to reach exactly 16 bytes; receiver must reject nonzero reserved bytes until defined. CRC-16 covers the preceding 14 bytes, with polynomial/initialization/reflection/final-XOR to be specified and tested before implementation. `magic`, enum values, signed scaling/ranges, sequence wrap policy, flags, and protocol version semantics must likewise be specified before implementation; this is a design proposal, not an implemented wire contract. Do not silently transmit the 12-byte fields as a 16-byte packet without the reserved bytes. JSON is optional for diagnostics/bench bring-up, not the primary control protocol; strict bounded parsing required if used.

Reject wrong length/magic, unsupported command/version semantics, nonzero reserved bytes, bad CRC, duplicate/old sequence, out-of-range speeds, and stale input. Bind to configured peer/interface. Control UDP and OV5640 MJPEG video shall use separate ports. Where feasible, isolate control and video work on separate ESP32 processor cores/tasks; core affinity and network scheduling are planned choices requiring measurement, not a latency guarantee. Video load must not starve control processing; no predictable latency claim is made without measurement.

Heartbeat candidate: complete current command every 100 ms (10 Hz), including explicit zero-speed frames while stopped; this rate is planned and not validated. Increment sequence each transmitted frame; discard late packets rather than queue old motion for retransmission. UDP delivery is not guaranteed; receiver watchdog is mandatory.

Planned ESP32-S3 requirements:
- Validate packet length, protocol, CRC, sequence freshness, command, and wheel bounds before updating watchdog.
- Only a fully valid frame resets the candidate 300 ms watchdog; timeout value requires measurement. Valid stop sets both outputs to zero immediately.
- Missing valid packets, receiver/driver/internal fault -> both PWM outputs zero and fault latched; packet return does not resume motion. Require safe explicit reset followed by separate re-arm.
- Clamp outputs independently of host values. Firmware must define polarity, zero PWM, startup pin state, brownout, and driver-enable interlock and verify before any separately authorized physical test.
- Physical E-stop must independently remove motor enable/power; this is a required design constraint, not a claim that hardware exists or has been validated.

CRC detects accidental corruption, not malicious modification. UDP is not authenticated; use an isolated trusted network or authenticated transport if threat model requires it. No network security claim is made.

## 7. Quality, faults, and fail-closed behavior

Integrate `eeg_quality.py` as the single source of sample quality assessment where available. Confirm actual API and semantics; this document does not assert repository behavior. Quality checks should cover available contact indicators, railed/saturated samples, missing channels, flatline, clipping, non-finite values, gaps, excessive noise/artifact, source age, and channel-map mismatch. Thresholds and reason codes are planned configuration requiring calibration.

On any quality failure: cancel motion intent, transmit zero-speed heartbeat if transport is available, and enter stopped/fault state; if source/link freshness is lost, the planned ESP32 watchdog independently stops. Never fill gaps with valid zeros, hold previous command, fall back to simulated data, or automatically resume. Recovery requires continuous valid qualification, explicit fault clearance, and separate deliberate re-arm. Logs should include timestamps, state changes, quality reasons, sequence numbers, and stop causes with minimal EEG retention and configurable raw-data policy.

## 8. Configuration, observability, and validation

Centralize sample-rate expectations, channel map, filters, windows, baselines, thresholds, hysteresis, debounce/cooldown, speed limits, UDP peer/protocol, and watchdog. Validate configuration at startup; invalid/missing safety settings prevent arming. Record software/config version and calibration provenance. These are planned requirements, not assertions of existing implementation.

Before any future separately authorized live-actuation research, independent review and appropriately approved validation would be required. Suggested verification includes unit/replay/property tests, UDP loss/delay/duplication/reordering/corruption/watchdog tests, and measured end-to-end latency and false-positive/negative rates across users/sessions with predeclared acceptance criteria. No such testing or validation is claimed by this document. This PR remains design documentation only; no merge, deployment, or physical operation is authorized.

## 9. Existing versus planned; open implementation decisions

The repository may contain named modules such as `live_source` or `eeg_quality.py`, but their presence, API, and behavior must be checked separately; naming a component here does not establish implementation or validation. Feature extraction, calibration, safety supervisor/FSM, binary UDP framing, ESP32 watchdog/interlocks, core separation, and physical E-stop are planned requirements unless independently verified. No code or hardware change is specified here.

Before implementation, confirm actual LSL metadata/units; adapter and quality APIs; calibration method and per-user thresholds; filters/windows/PSD; exact 16-byte encoding, CRC parameters and versioning; peer/network settings; port/core/task separation; motor-driver semantics and physical E-stop wiring; and approval of any human-in-the-loop intent mapping. Until independently reviewed and verified, this remains a non-actuating research prototype design. Separate reset and re-arm, fail-closed behavior, and physical E-stop requirements remain intact.