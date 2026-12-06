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
  -> raw LSL adapter (new, planned; strict validation/freshness)
  -> feature-specific quality gate (existing eeg_quality.py API/status to be verified)
  -> feature extractor (planned; alpha, EOG, EMG, confidence)
  -> safety supervisor + FSM / command arbiter (planned)
  -> control UDP sender (planned; separate from video port)
  -> ESP32-S3 receiver (planned; validate, deduplicate, watchdog, interlocks)
  -> motor driver PWM (planned; zero on every fault)
```

This is a proposed architecture, not a statement that the end-to-end pipeline exists. The planned robot adapter is a new component that receives raw LSL samples directly and applies strict channel, timestamp, continuity, finite-value, and error handling. It is not the existing file/HTTP-based `LiveFileSource` path. Modules shall exchange typed records; preserve source timestamps for provenance, but do not compare sender wall-clock or monotonic timestamps against the ESP32 clock without a defined synchronization scheme. The ESP32 is the planned final authority for output limits and link timeout.

Suggested feature frame: `t_monotonic`, `source_age_ms`, `quality_ok`, `alpha_relative[channel_pair]`, `eog_event`, `emg_left/right`, `confidence`, and fault flags. Host source-age mapping and rejection remain open; the proposed wire protocol has no receiver-side age field. A new packet, sequence advancement, watchdog refresh, or measured budget alone does not prove source-sample freshness. Until a valid clock mapping and rejection rule are defined and enforced, undefined mapping/rules prohibit non-zero commands (fail-closed). The RFC 1982 wrap-around half-range/ambiguous boundary fails closed; this is not an accepted protocol. Missing or invalid features are unknown, not zero. Unknown state must not authorize motion.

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

All numeric cutoffs and thresholds are hypothetical calibration parameters, not universally valid physiological constants or validated detectors. Use per-session baselines, explicit confidence, hysteresis, and a feature-specific quality gate. Filter design, order, phase behavior, window length, and artifact treatment must be documented and measured against replay fixtures. No classifier output overrides an emergency stop.

### 4.1 Safety gate: alpha gating

Compute 8–12 Hz band power from AF7/AF8 and/or TP9/TP10 using a documented window and PSD estimator. Relative alpha power is band power divided by a defined reference-band power over the same valid window; specify denominator, minimum denominator, and zero/near-zero behavior in implementation. Prefer dynamic per-session baseline calibration over a static fixed threshold: for example, record a hypothetical 5-second open-eyes and 5-second closed-eyes baseline and derive an individualized ratio and hysteresis. These durations and the resulting threshold are proposed only; both the protocol and thresholds require calibration and empirical validation for each setup/user. Recalibration conditions must be defined. Persistence and hysteresis govern eligibility to arm and recovery after a trip; they do not debounce or postpone a detected safety stop. On detection, stop in the next processing cycle, with a maximum end-to-end stop-latency bound to be measured and recorded before any separately authorized actuation.

The eye-closure-associated alpha feature is only a planned heuristic, not a reliable eye-state measurement. Alpha can vary for many reasons. It may only inhibit/stop motion; it must never by itself arm or start. Require signal quality and suitable channel availability, and treat ambiguous, missing, or invalid alpha as unsafe and fail-closed. Stop remains latched until explicit safe reset, then a separate deliberate re-arm.

### 4.2 EOG: double-blink arm/disarm request

Use AF7/AF8 bipolar derivation (AF7 minus AF8, with polarity/orientation recorded) and a planned blink-band/time-domain detector. A deliberate double blink may request only the IDLE <-> ARMED_STOPPED arm/disarm transition while stationary; it is never a start-motion command and never directly commands physical motion. It is not a reset signal. A candidate inter-blink interval is 250–500 ms; this is hypothetical and must be measured/calibrated, as must amplitude, duration, detection threshold, and event time window. Explicitly calibrate thresholds for the user and electrode/signal conditions; no threshold or detector performance is validated here. Apply baseline correction, artifact/railing checks, refractory/debounce, stable-quality gating, and clear handling of prolonged/repeated blinks. It cannot clear EMERGENCY_STOP or DISCONNECTED; reset and re-arm remain separate actions, with the physical E-stop retained.

### 4.3 EMG-like activity: clench/chew intent

On TP9/TP10 temporal channels, a planned extractor may compute 20–50 Hz high-frequency power over valid windows and compare it with calibrated resting baseline. These scalp EEG electrodes are not dedicated facial EMG sensors. Bilateral temporal asymmetry (TP9 versus TP10) as a left/right jaw-muscle discriminator is particularly vulnerable to cross-talk, placement/contact variation, motion artifacts, and non-independent muscle pickup; do not assume it reliably indicates turn direction. Prefer a sequential state-change scheme (one validated signal advances direction/state) or allow direction reversal only through user-specific calibration with ambiguity rejection and measured validation. Simultaneous/conflicting or uncertain activity must stop, not guess. The implementation in `pipeline/eeg_quality.py:25-27, 31-39, 84-89, 277-281, 284-296` defines `BLOCKING_ARTIFACTS` as `non_finite_samples`, `flatline`, `extreme_amplitude`, `abrupt_steps`, `high_frequency_noise`, and `channel_outlier`; `railing` is not a defined flag. `extreme_amplitude` is the median-centered ratio of values exceeding 250 µV, flagged at >= 0.05; `high_frequency_noise` is blocking at a 30-45 Hz ratio >= 0.20. No empirical equivalence between railing and blinking, nor physiological interpretation, is established. Each of these six flags and any unknown flag is integrity-blocking and requires fail-closed latched EMERGENCY_STOP; no EMG exception is permitted. The implementation in `pipeline/eeg_quality.py:25-27, 31-39, 84-89, 277-281, 284-296` treats a 30–45 Hz ratio >= 0.20 `high_frequency_noise` flag as blocking; the overlap with this proposed feature does not establish that every clench is rejected. Until feature-specific quality gating or calibration is implemented and independently reviewed, EMG-based turning is fail-closed for actuation: disabled or simulation-only. Owner decision remains open: exclude EMG turning from v1, or define a reviewed feature-specific quality contract and calibration path. No integrity check may be weakened to permit intent recognition. Any thresholds, intervals, mapping, and performance remain hypothetical and calibration-dependent.

## 5. FSM and arbitration

### 5.1 States

- DISCONNECTED: no valid live source or actuator link; output stop, latched until reconnection and external operator reset.
- IDLE: connected and quality monitored, not armed; output stop.
- ARMED_STOPPED: explicitly armed, stationary; output stop pending valid intent.
- MOVING_FORWARD: bounded forward command under continuous safety supervision (planned only; authorization decision below remains open).
- TURNING_LEFT / TURNING_RIGHT: bounded differential wheel request (planned only); return to forward only after turn intent releases or configured short duration expires.
- EMERGENCY_STOP: latched zero-output state; highest priority, external operator reset and separate re-arm required.

### 5.2 Fault-class and transition policy

| Fault/event class | Required state/output | Clearing condition |
|---|---|---|
| Critical/integrity fault: non-finite (NaN/Inf), flatline, railing/saturation, data gap, channel-map mismatch, invalid/uncertain alpha, CRC failure, watchdog expiry, malformed frame, controller/driver fault | EMERGENCY_STOP; latched, zero output immediately (fail-closed) | External non-EEG operator RESET after fault clearance; then separate RE-ARM |
| BLE/network/source or actuator-link loss | DISCONNECTED; latched, zero output immediately | Link/source restored and valid, then external non-EEG operator RESET; then separate RE-ARM |
| Valid deliberate disarm/stop | IDLE when not fault-latched; zero output | Separate deliberate RE-ARM |
| Normal valid operation | State transition only under all interlocks and positive authorization | No fault/reset bypass permitted |

Any state -> EMERGENCY_STOP on alpha safety trip, invalid/poor signal quality, stale samples, malformed feature frame, contradictory intent, operator stop, UDP/ESP32 fault, or watchdog/link fault. Source/link loss is classified as DISCONNECTED, also latched; either path commands zero immediately. DISCONNECTED -> IDLE is never automatic: reconnection alone cannot clear the latch; successful reconnection plus external operator RESET is required. RESET clears a fault latch to IDLE only; it does not arm. Only a non-EEG external operator input (for example, an explicitly authorized CLI/UI action) may issue RESET for EMERGENCY_STOP or DISCONNECTED. EEG/EOG/EMG signals must never issue RESET. RE-ARM is a separate deliberate action after reset and all interlocks pass; a blink may request arm/disarm only as specified in §4.2 and cannot reset a fault.

ESP32 startup and every reboot shall begin latched and DISARMED, with motor outputs disabled/zero. Reconnection, packet return, sequence advancement, or a new session alone must not clear the latch or resume motion; require the defined external reset and separate re-arm handshake.

- IDLE -> ARMED_STOPPED only on deliberate validated arm event and all interlocks passing.
- ARMED_STOPPED -> MOVING_FORWARD only if a separately defined positive forward authorization is present for the current heartbeat and all gates pass; otherwise remain stopped. Until the §9(b) owner decision is approved and independently reviewed, MOVING_FORWARD is unreachable and its output is zero; this transition guard remains required and does not authorize enabling the state. TURNING_LEFT/RIGHT likewise remain unreachable with zero output pending that §9(b) decision and independent review; existing turning transition guards remain required and unchanged.
- MOVING_FORWARD -> TURNING_LEFT/RIGHT only on one unambiguous validated turn event or calibrated sequential direction-change action; bilateral asymmetry alone is not a validated mapping. Ambiguous intent -> stop/EMERGENCY_STOP according to the fault table.
- TURNING_LEFT/RIGHT -> MOVING_FORWARD only with fresh valid forward authorization; otherwise -> ARMED_STOPPED.

Arbitration priority, highest first: physical E-stop / ESP32 fault; host emergency stop and safety gate; stale/invalid quality; disarm/stop; motion intent; no intent. If watchdog/data-gap fault overlaps with source or actuator-link loss, EMERGENCY_STOP priority wins; either condition requires immediate zero output and a latched stopped state. RESET clears a latch to IDLE only; separate RE-ARM remains required. This clarification does not select or change the owner-gated reset/re-arm protocol. At every heartbeat, absence of current positive authorization means zero output immediately. Do not retain a prior nonzero command through dropped frames.

### 5.3 Debounce and cooldown

All candidate values are hypothetical bench/replay tuning parameters, not measured or validated. Separate event qualification from safety response. Candidate feature windows 250–500 ms, event debounce 300–500 ms, refractory 500–800 ms, turn maximum 300–600 ms, source freshness limit 150 ms, and quality recovery at least 1 s require measurement and calibration. Safety stop must not be delayed by debounce/cooldown; alpha trip response follows §4.1. Expose configured values and log them; do not represent these examples as demonstrated latency or safety.

## 6. UDP protocol and actuator behavior

Primary planned control protocol: a fixed 16-byte binary struct, preferred over minimal JSON to reduce parsing work and parsing latency/jitter. Proposed byte layout (network/big-endian; field semantics and CRC parameters require independent review and implementation validation):

| Byte offset | Field | Width/type | Proposed encoding |
|---|---|---|---|
| 0..1 | magic | 2 bytes | Proposed marker `0xBC 0x01`; version semantics are undefined and unapproved |
| 2..3 | session_id / epoch | 2 bytes | unsigned session/epoch identifier; lifecycle and uniqueness rules must be defined |
| 4..5 | sequence_number | uint16 | monotonically increasing within session; wrap per RFC 1982 serial-number arithmetic |
| 6 | cmd / state | 1 byte | enum mapping must be defined before implementation |
| 7..8 | speed_l | int16 | network byte order; scaling/range must be defined before implementation |
| 9..10 | speed_r | int16 | network byte order; scaling/range must be defined before implementation |
| 11 | flags | 1 byte | defined bits only (e.g. fail_safe, heartbeat_ack); unknown bits rejected |
| 12..13 | reserved | 2 bytes | `0x0000`; nonzero rejected until a reviewed extension defines them |
| 14..15 | crc16 | uint16 | CRC-16-CCITT over exactly bytes 0..13, in network byte order; algorithm parameters/output convention must be fixed before implementation |

The proposed CRC covers exactly the preceding 14 bytes (offsets 0 through 13); it does not cover bytes 14–15. The reserved field remains `0x0000`; nonzero values are rejected unless a separately reviewed extension defines them. Receiver checks below describe only this proposed candidate, not an approved protocol or safety claim. The table totals exactly 16 bytes. `session_id` lifecycle/uniqueness, command enum, speed scaling/ranges, flag bits, CRC polynomial/init/reflection/final-XOR conventions, and protocol evolution must be finalized and reviewed before implementation; this is a proposed wire specification, not an implemented or validated contract. Do not interpret reserved bytes as a version until that extension is explicitly defined.

Receiver checks, in order before watchdog refresh or command acceptance: exact 16-byte length and magic; CRC over bytes 0..13; known command/flags and zero reserved bytes; session/epoch matches the active session established through the reset/re-arm handshake; sequence is new and serially forward under the RFC 1982 wrap rule (duplicates, old values, and prior-session frames rejected); wheel bounds; then record local ESP32 monotonic arrival time and update watchdog only for a fully valid frame. The ESP32 measures inter-arrival time on its own local clock; it does not compare sender wall-clock/monotonic timestamps absent a defined synchronization scheme. Watchdog expiry at 300 ms commands zero and latches fault; packet return alone never resumes motion. Sequence checks do not independently prove source-sample freshness; the source-to-actuator latency budget and session handshake are also required.

Bind to configured peer/interface. Control UDP and OV5640 MJPEG video shall use separate ports. Where feasible, isolate control and video work on separate ESP32 processor cores/tasks; core affinity and network scheduling are planned choices requiring measurement, not a latency guarantee. Video load must not starve control processing; no predictable latency claim is made without measurement.

Heartbeat candidate: complete current command every 100 ms (10 Hz), including explicit zero-speed frames while stopped; this rate is planned and not validated. Increment sequence each transmitted frame; discard late packets rather than queue old motion for retransmission. UDP delivery is not guaranteed; receiver watchdog is mandatory.

Planned ESP32-S3 requirements:
- Validate packet length, protocol, CRC, active session, sequence freshness, command, flags, reserved bytes, and wheel bounds before updating watchdog.
- Only a fully valid frame resets the 300 ms watchdog; expiry commands zero and latches DISCONNECTED or EMERGENCY_STOP according to the fault table. The 300 ms value is a required test target here, not a measured latency/safety claim.
- Valid stop sets both outputs to zero immediately. Missing valid packets or receiver/driver/internal fault -> both PWM outputs zero and fault latched; packet return does not resume motion. Require external safe RESET followed by separate RE-ARM.
- At power-on and reboot, latch and DISARM; motor outputs disabled/zero until external reset and separate re-arm handshake.
- Clamp outputs independently of host values. Firmware must define polarity, zero PWM, startup pin state, brownout, and driver-enable interlock; verify before any separately authorized physical test.
- Physical E-stop must independently remove motor enable/power; this is a required design constraint, not a claim that hardware exists or has been validated.

CRC detects accidental corruption, not malicious modification. UDP is not authenticated; use an isolated trusted network or authenticated transport if threat model requires it. No network security claim is made.

## 7. Quality, faults, and fail-closed behavior

Quality policy is feature-specific and must not weaken integrity protection. Electrode contact/impedance availability is unverified and must be checked during implementation; it is neither assumed unavailable nor a safety guarantee. General excessive noise/artifact conditions fail closed. EOG/EMG mappings require explicit owner authorization and independent review before any HIL, including non-motion HIL. Define quality reason codes in configuration and telemetry.

| Input/condition | Required treatment |
|---|---|
| Non-finite values, flatline, railing/clipping, data gaps, invalid channel map, malformed timestamps/records | Integrity failure: block all intent features, immediate fail-closed stop and latched fault; never reinterpret as physiological intent |
| Blinking/EOG-like artifact | May be considered only by the calibrated EOG feature path under stable integrity/quality conditions; it cannot clear faults or authorize motion directly |
| Clench/EMG-like activity | Candidate feature only; the reported `high_frequency_noise` blocking flag (30–45 Hz ratio >= 0.20) overlaps the proposed 20–50 Hz feature. Until feature-specific gating/calibration is implemented and reviewed, turning is disabled/simulation-only; do not relax integrity checks |
| Alpha safety feature | Valid, quality-qualified feature may inhibit; missing, invalid, ambiguous, or uncertain value is unsafe and stops |

The cited repository `eeg_quality.py` is an existing API whose exact semantics must be verified; the review evidence reports the `high_frequency_noise` condition as blocking. Feature-specific policy does not permit bypassing non-finite, flatline, railing, gap, or channel-map integrity checks. Existing file/HTTP-based modules are not suitable and must not be used for real-time intervention decisions: `sources/live_source.py` / `LiveFileSource` consumes a file-oriented path, `scripts/muse2_edge_collector.py` is not the specified direct raw-LSL adapter, and `pipeline/processor.py` uses 0.0 for missing bands as observed in `pipeline/processor.py:24-32`. The new robot adapter specified in §2 must receive raw LSL samples directly and reject invalid/unknown data rather than substituting values.

On any quality failure: cancel motion intent, command zero if transport is available, and enter the latched state in §5.2; if source/link freshness is lost, the planned ESP32 watchdog independently stops. Never fill gaps with valid zeros, hold previous command, fall back to simulated data, or automatically resume. Recovery requires continuous valid qualification, external operator reset where fault-latched, and separate deliberate re-arm. Logs should include timestamps, state changes, quality reasons, session/sequence numbers, and stop causes with minimal EEG retention and configurable raw-data policy.

## 8. Configuration, observability, and validation

Centralize sample-rate expectations, channel map, filters, windows, baselines, thresholds, hysteresis, debounce/cooldown, speed limits, UDP peer/protocol, session lifecycle, sequence arithmetic, and watchdog. Validate configuration at startup; invalid/missing safety settings prevent arming. Record software/config version and calibration provenance. These are planned requirements, not assertions of existing implementation.

Before any future separately authorized live-actuation research, independent review and appropriately approved validation are required. The following checks are mandatory acceptance criteria for any future implementation/actuation review; none is claimed executed here:

1. Unit tests for filters, band power, relative-power denominator edge cases, event debouncing, quality failures, FSM transitions, priority arbitration, and packet serialization/CRC/bounds.
2. Replay tests covering normal signals, blink/clench artifacts, eye-closure alpha excursions, missing/railed channels, timestamp gaps, noise, and conflicting features. Assert zero output on every unsafe or ambiguous case.
3. Property/state tests: EMERGENCY_STOP never outputs nonzero; no state other than MOVING_FORWARD/TURNING_* can request nonzero; stale/invalid input cannot preserve motion; reset does not auto-arm.
4. UDP integration tests for loss, delay, duplication, reordering, corruption, old sequence, malformed/oversized packet, wrong peer, and 300 ms watchdog expiration.
5. Hardware-in-loop tests with wheels lifted, low current/speed limits, physical E-stop, reboot/brownout, motor driver fault, and recovery latching.
6. Measure end-to-end latency and false positive/negative rates across users and sessions. Set acceptance thresholds before testing; do not tune and report on the same dataset only.
7. Confirm deployments do not expose control ports publicly; document rollback and safe power-down procedure.

- Property test: reset does not auto-arm; RESET reaches IDLE only and RE-ARM is separately required.
- Property test: EMERGENCY_STOP never outputs nonzero motor command.
- Watchdog test: 300 ms without a fully valid frame causes fail-safe zero output and a latched fault.
- Wheels-lifted HIL safety test under separately approved controlled conditions, before any floor/loaded operation.
- Public-port/network-boundary inspection and test; verify only explicitly intended interfaces are exposed.
- Rollback procedure and safety procedures documented and exercised in an appropriately controlled validation plan.
- Methodological rule: don't tune and report on the same dataset; predeclare separation and acceptance criteria.
- Deterministic replay requirement: assert zero output on every unsafe case.
- Additional mandatory regression test: reset cannot bypass a latched DISCONNECTED/fault state; reconnection or packet return alone does not clear it.
- Additional mandatory reboot/replay test: after ESP32/host restart, prior-session frames are rejected; a new session/epoch and separate re-arm handshake are required, including sequence-wrap boundary cases.
- Additional mandatory EMG-versus-quality test: exercise the documented high-frequency blocking flag and feature-specific policy; demonstrate that integrity checks remain blocking and EMG turning stays disabled/simulation-only until reviewed gating/calibration criteria are satisfied.

The additional three tests supplement and do not replace or make optional any preceding mandatory validation. Predeclare separate tuning and reporting datasets; do not tune and report on the same dataset. The Section 8 numbered item 2 requirement to assert zero output on every unsafe or ambiguous case takes precedence over any shorter replay-bullet wording. This clarification does not alter the text of any of the seven baseline tests or three additional mandatory tests. No item may be downgraded to “suggested” or optional without an explicit owner decision; no such authorization is present. No tests, HIL, network inspection, measurements, or validation are claimed by this document or this PR. This PR remains design documentation only; no merge, deployment, or physical operation is authorized.

## 9. Existing versus planned; open implementation decisions

The repository may contain named modules such as `live_source` or `eeg_quality.py`, but their presence, API, and behavior must be checked separately; naming a component here does not establish implementation or validation. During implementation, verify whether electrode contact/impedance measurements are available; no availability assumption or safety guarantee is made. EOG/EMG mappings require explicit owner authorization and independent review before any HIL, including non-motion HIL. Define quality reason codes in configuration and telemetry; general excessive noise/artifact handling remains fail-closed. The existing file/HTTP path (`sources/live_source.py` / `LiveFileSource`, `scripts/muse2_edge_collector.py`, and `pipeline/processor.py` missing-band 0.0 behavior as observed at `pipeline/processor.py:24-32`; `LiveFileSource` defaults to 15 seconds (line 13), returns `None` for missing/stale/error cases (lines 19-20, 25, 29-30), and uses `time.time()` for age (line 24); `scripts/muse2_edge_collector.py` discards the LSL timestamp (line 141), takes the first four positions (line 149), skips short/non-finite samples without a gap signal (lines 150-151), uses a wall-clock payload timestamp (line 95), and defaults to 1-second post interval and 10-second stale timeout (lines 173, 175); `pipeline/processor.py:24-28` defaults missing bands to 0.0 and lines 31-32 normalize to 0.2 when total <= 1e-9; `pipeline/eeg_quality.py:257-261` accepts window/sample_rate/channel_names without timestamp, age, gap, or impedance inputs, and its module note at lines 3-4 says the checks are not impedance measurements. The collector already reads LSL directly; the new adapter owns strict age, timing, gap, channel-mapping, finite-value, and quality validation. Preserve the prohibition on using the existing path for intervention decisions.) is not suitable and must not be used for real-time intervention decisions. The BCI robot adapter is a new planned component receiving raw LSL samples directly with strict validation and fail-closed error handling. Feature extraction, calibration, safety supervisor/FSM, binary UDP framing, ESP32 watchdog/interlocks, core separation, and physical E-stop are planned requirements unless independently verified. No code or hardware change is specified here.

Before implementation, owner decisions and independent review are required for: (a) whether EMG turning is excluded from v1 or remains simulation-only pending a reviewed feature-specific quality/calibration contract; (b) whether forward motion is absent/simulation-only in v1 or requires an explicit non-EEG operator dead-man authorization renewed on every heartbeat; (c) the session/epoch uniqueness and reset/re-arm handshake; (d) measured end-to-end latency bounds and acceptance criteria; (e) calibration method and per-user thresholds; (f) filters/windows/PSD; (g) final CRC parameters and command/speed encoding; and (h) peer/network settings, port/core/task separation, motor-driver semantics, and physical E-stop wiring. Until independently reviewed and verified, this remains a non-actuating research prototype design. Separate reset and re-arm, fail-closed behavior, and physical E-stop requirements remain intact.

### End-to-end freshness and stop-latency budget (values to be measured)

| Segment | Required measurement | Bound/acceptance value |
|---|---|---|
| Muse acquisition/chunking | sample-to-chunk delay and jitter | To be measured; set before actuation review |
| LSL transport | source-to-receive delay and loss/gap behavior | To be measured; set before actuation review |
| Adapter/pipeline/feature and quality gate | processing and queueing delay, including worst case | To be measured; set before actuation review |
| UDP sender/network | enqueue-to-ESP32-arrival delay, loss/reorder behavior | To be measured; set before actuation review |
| ESP32 receive/arbitration | valid-frame-to-zero-output decision delay | To be measured; set before actuation review |
| Motor driver/output stop | zero command to verified output de-energization | To be measured under separately approved conditions |
| End-to-end stop path | source event to motor output zero, including all above segments | Maximum bound and acceptance criterion remain open; measure and review before any actuation |

No numerical end-to-end latency, physiological reliability, hardware safety, or test result is asserted.