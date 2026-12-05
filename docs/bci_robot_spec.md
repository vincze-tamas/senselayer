# BCI Robot Control — Engineering Specification

Status: design specification, not evidence of implemented or validated safety behavior. This document defines a proposed interface and behavior for a research prototype. It is not a certified safety system and must not be used to control a human-carrying or otherwise hazardous vehicle. Begin with hardware-in-the-loop simulation, wheels-off-ground tests, a physical kill switch, low speed/current limits, and a supervised test area. Thresholds below are initial tuning parameters; validate on recorded data and controlled trials before enabling actuation.

## 1. Scope and safety goals

Define a fail-closed pipeline from Muse 2 EEG to an ESP32-S3 motor controller. The controller shall accept only fresh, valid, bounded commands. Loss of stream, invalid signal quality, uncertain intent, protocol faults, or an explicit stop shall result in zero commanded motor output. Emergency stop has priority over every motion command and cannot be cleared by a stale packet or a single classifier event.

Safety invariant: the host may request motion only while the link, source freshness, signal quality, and explicit arming conditions are all valid; the ESP32 independently enforces command validity, watchdog timeout, and zero-output fallback. Software stop is not a substitute for a physical emergency stop or motor power disconnect.

## 2. System architecture and dataflow

```text
Muse 2 (TP9, AF7, AF8, TP10; 256 Hz)
  -> BLE acquisition / muselsl
  -> LSL EEG stream (timestamps, channel labels, samples, metadata)
  -> live_source adapter (reorder, validate, freshness, units)
  -> quality gate (eeg_quality.py; impedance/railing/dropout)
  -> feature extractor (alpha, EOG, EMG, confidence)
  -> safety supervisor + FSM / command arbiter
  -> UDP sender (sequence, timestamp, command, bounded wheel speeds, integrity check)
  -> ESP32-S3 receiver (validate, deduplicate, watchdog, physical interlocks)
  -> motor driver PWM (zero on every fault)
```

Modules shall exchange timestamped, typed records. Preserve the original sample timestamp and monotonic receive time; never infer freshness solely from wall-clock time. The live_source adapter shall reject malformed channel maps, non-finite samples, impossible timestamps, and stale input. The extractor may emit features, but only the safety supervisor/arbiter may produce motion commands. The ESP32 is the final authority for output limits and link timeout.

Suggested feature frame: `t_monotonic`, `source_age_ms`, `quality_ok`, `alpha_relative[channel_pair]`, `eog_event`, `emg_left/right`, `confidence`, and fault flags. Missing or invalid features are unknown, not zero. Unknown state must not authorize motion.

## 3. Muse 2 input contract

| Field | Requirement |
|---|---|
| Channels | TP9, AF7, AF8, TP10; labels mapped by name, not assumed array order |
| Nominal sample rate | 256 samples/second/channel; verify LSL metadata and observed cadence |
| Units | Microvolts (µV) at the feature-extractor boundary; document and perform exactly one conversion if upstream provides volts |
| Timestamp | LSL sample timestamp plus local monotonic receive timestamp |
| Sample validity | Finite value, valid channel, no railed/saturated marker, acceptable source age and continuity |

Do not silently substitute missing channels or resample without recording the operation. Detect gaps and duplicate/out-of-order timestamps. Processing windows must account for filter warm-up and edge artifacts; no actuator command may be based on an incomplete window.

## 4. Signal processing and intent features

All numeric cutoffs and thresholds are calibration parameters, not universally valid physiological constants. Use per-session baselines, explicit confidence, hysteresis, and a quality gate. Filter design, order, phase behavior, window length, and artifact treatment must be documented and tested against replay fixtures. No classifier output overrides an emergency stop.

### 4.1 Safety gate: alpha gating

Compute 8–12 Hz band power from AF7/AF8 and/or TP9/TP10 using a documented window and PSD estimator. Relative alpha power is band power divided by a defined reference-band power over the same valid window; specify the denominator, minimum denominator, and zero/near-zero behavior in implementation. Compare against a calibrated baseline and threshold with hysteresis and a persistence interval to avoid single-window noise trips.

If the eye-closure-associated alpha feature exceeds the calibrated stop threshold with required confidence, issue EMERGENCY_STOP immediately (no debounce that delays the stop). The stated eye-closure relation is an intended heuristic, not a reliable eye-state measurement: alpha can vary for many reasons. Therefore an alpha excursion can only inhibit/stop motion; it must never by itself arm or start the vehicle. Require signal quality and suitable channel availability, and treat ambiguous or invalid alpha as unsafe. Stop remains latched until an explicit safe reset/re-arm sequence.

### 4.2 EOG: blink and double-blink

Use AF7/AF8 bipolar derivation (AF7 minus AF8, with polarity/orientation recorded) and a blink-band/time-domain detector. Apply baseline correction, artifact clipping/railing checks, amplitude and duration thresholds, and event refractory period. A single blink may request start/stop only under an explicitly configured mapping and only while stationary; double blink may be a separate confirmation, never a fast motion command. Prevent a blink event from clearing EMERGENCY_STOP. Require stable signal quality before recognizing events; refractory/debounce suppresses repeated detections.

Suggested initial state behavior: a deliberate, validated event toggles IDLE <-> ARMED_STOPPED; it does not directly transition to motion. A distinct sustained, valid motion intent plus explicit arming is required to move. Document user-specific event calibration and provide a non-EEG physical stop.

### 4.3 EMG-like activity: clench/chew intent

On TP9/TP10 temporal channels, compute 20–50 Hz high-frequency power over valid windows and integrate/smooth it over a calibrated interval. Compare channel-specific activity against a resting baseline; apply clipping, line-noise rejection, quality gating, hysteresis, and refractory/cooldown. Map validated left/right or bilateral patterns to a low-speed turn/heading-change request only while MOVING_FORWARD and quality/link gates remain valid. Bilateral/ambiguous activity, simultaneous conflicting detections, or loss of quality yields STOP, not a guessed direction.

Muse scalp EEG electrodes are not dedicated facial EMG sensors; clench/chew classification is susceptible to motion and electrode artifacts. Treat this feature as experimental, require independent validation, and constrain speed and duration. Never claim reliable intent detection without measured performance data.

## 5. FSM and arbitration

### 5.1 States

- DISCONNECTED: no valid live source or actuator link; output stop.
- IDLE: connected and quality monitored, not armed; output stop.
- ARMED_STOPPED: explicitly armed, stationary; output stop pending valid intent.
- MOVING_FORWARD: bounded forward command under continuous safety supervision.
- TURNING_LEFT / TURNING_RIGHT: bounded differential wheel request; return to forward only after turn intent releases or a configured short turn duration expires.
- EMERGENCY_STOP: latched zero-output state; highest priority, explicit reset and re-arm required.

### 5.2 Transition policy

- Any state -> EMERGENCY_STOP on alpha safety trip, invalid/poor signal quality, stale samples, malformed feature frame, contradictory intent, operator stop, UDP/ESP32 fault, or watchdog/link fault. Some source/link failures may first enter DISCONNECTED, but output must be zero immediately in either case.
- DISCONNECTED -> IDLE only after source and controller are present, fresh, valid, and stable for a configured qualification interval; never auto-arm.
- IDLE -> ARMED_STOPPED only on a deliberate validated arm event and all interlocks passing.
- ARMED_STOPPED -> MOVING_FORWARD only on deliberate, validated forward intent, with all gates passing; otherwise remain stopped.
- MOVING_FORWARD -> TURNING_LEFT/RIGHT on a single unambiguous validated turn event; both directions or uncertain intent -> stop/EMERGENCY_STOP according to fault severity.
- TURNING_LEFT/RIGHT -> MOVING_FORWARD on release/expiry and fresh valid forward authorization; otherwise -> ARMED_STOPPED.
- Any non-emergency state -> IDLE on normal disarm/stop event. EMERGENCY_STOP -> IDLE only through explicit reset after fault clearance and a deliberate reset action; then require a separate arm event.

Arbitration priority, highest first: physical E-stop / ESP32 fault; host emergency stop and safety gate; stale/invalid quality; disarm/stop; motion intent; no intent. At every heartbeat, absence of a current positive motion authorization means zero output. Do not retain a prior nonzero command through dropped frames.

### 5.3 Debounce and cooldown

Use separate tunable parameters for event qualification and safety response. Candidate starting values for bench validation only: feature windows 250–500 ms; start/arm event debounce 300–500 ms; turn event debounce 150–300 ms; event refractory 500–800 ms; turn command maximum 300–600 ms followed by re-evaluation; source freshness limit 150 ms (less than two nominal samples is not a robust guarantee, so define from measured jitter); quality recovery qualification at least 1 s. Safety stop is immediate at the next processing/transport opportunity and is never delayed by debounce/cooldown. Exact values require latency and false-positive testing; expose them as configuration and log the effective values.

## 6. UDP protocol and actuator behavior

Use a minimal, versioned binary frame where possible; JSON is acceptable for bench bring-up only if parsing is bounded and strict. A logical frame shall contain protocol version, sequence number, sender monotonic timestamp or age-bounded timestamp, command enum, `speed_l`, `speed_r`, and CRC/checksum. Specify byte order, field widths, signedness, scaling, CRC polynomial/coverage, maximum packet length, and version negotiation in the implementation protocol document. Reject unknown versions/enums, bad CRC, duplicate or old sequence numbers, out-of-range wheel values, non-finite JSON numbers, and stale timestamps. Bind to a configured peer and network interface; do not accept arbitrary senders.

Heartbeat: send a complete current command every 100 ms (10 Hz), including explicit zero-speed frames while stopped. Sequence increments on every transmitted frame. Do not queue old motion frames for retransmission; a late packet is discarded. UDP provides no delivery guarantee, so the receiver watchdog is mandatory.

ESP32-S3 requirements:
- Validate frame length, protocol, checksum, sequence freshness, command, timestamp/age where applicable, and wheel bounds before updating the watchdog.
- Only a fully valid frame resets the 300 ms watchdog timer. Any valid emergency/stop command sets both motor PWM outputs to zero immediately.
- If no valid packet arrives for 300 ms, or a receiver, driver, or internal safety fault occurs, set both PWM outputs to zero and latch a fault. Do not resume motion merely because packets resume; require a safe reset/re-arm sequence.
- Clamp wheel outputs to hardware-configured limits independently of host values. Define motor polarity, neutral/zero PWM behavior, startup pin state, brownout behavior, and driver-enable interlock in firmware and test them on hardware.
- Add a physical E-stop that removes motor enable/power independently of the host and firmware.

A CRC detects accidental corruption, not malicious modification. UDP is not authenticated; operate on an isolated trusted network or add authenticated transport if the threat model requires it. This prototype specification does not claim network security.

## 7. Quality, faults, and fail-closed behavior

Integrate `eeg_quality.py` as the single source of sample quality assessment where available. Confirm its actual API and semantics during implementation; this document does not assert repository behavior. Quality checks shall cover available impedance/contact indicators, railed/saturated samples, missing channels, flatline, clipping, non-finite values, sample gaps, excessive noise/artifact, source age, and channel-map mismatch. Define thresholds and quality reason codes in config and telemetry.

On any quality failure: cancel all motion intent, transmit zero-speed heartbeat if transport is available, and enter a stopped/fault state; if source/link freshness is lost, the ESP32 watchdog independently stops. Do not fill gaps with zeros and treat them as valid, hold the previous command, fall back to simulated data, or automatically resume after recovery. Recovery requires a continuous valid qualification interval, explicit fault clearance, and separate deliberate re-arm. Logs must include timestamps, state changes, quality reasons, sequence numbers, and stop causes without logging more personal EEG data than necessary; provide a configurable raw-data retention policy.

## 8. Configuration, observability, and validation

Centralize sample-rate expectations, channel map, filters, window sizes, baselines, thresholds, hysteresis, debounce/cooldown, speed limits, UDP peer, protocol version, and watchdog timing. Validate configuration at startup; invalid/missing safety settings prevent arming. Record software/config version and calibration provenance with each test session.

Required verification before live actuation:
1. Unit tests for filters, band power, relative-power denominator edge cases, event debouncing, quality failures, FSM transitions, priority arbitration, and packet serialization/CRC/bounds.
2. Replay tests covering normal signals, blink/clench artifacts, eye-closure alpha excursions, missing/railed channels, timestamp gaps, noise, and conflicting features. Assert zero output on every unsafe or ambiguous case.
3. Property/state tests: EMERGENCY_STOP never outputs nonzero; no state other than MOVING_FORWARD/TURNING_* can request nonzero; stale/invalid input cannot preserve motion; reset does not auto-arm.
4. UDP integration tests for loss, delay, duplication, reordering, corruption, old sequence, malformed/oversized packet, wrong peer, and 300 ms watchdog expiration.
5. Hardware-in-loop tests with wheels lifted, low current/speed limits, physical E-stop, reboot/brownout, motor driver fault, and recovery latching.
6. Measure end-to-end latency and false positive/negative rates across users and sessions. Set acceptance thresholds before testing; do not tune and report on the same dataset only.
7. Confirm deployments do not expose control ports publicly; document rollback and safe power-down procedure.

## 9. Open implementation decisions

Before implementation, confirm actual LSL stream metadata and unit convention; `live_source` interface; `eeg_quality.py` API and impedance availability; calibration method and per-user thresholds; exact filter/window/PSD choices; command encoding and CRC; peer/network configuration; motor driver semantics and physical E-stop wiring; whether EOG/EMG intent mappings are approved for any human-in-the-loop test. Until these are resolved and verified, the specification is design intent only and the system must remain non-actuating.