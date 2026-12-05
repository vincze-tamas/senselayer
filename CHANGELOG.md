# Changelog

## Unreleased

- Add minimal Python and Windows PowerShell syntax CI and document the manual-only automation bootstrap and planned fail-closed Codex gate.

- Move the SenseLayer runtime target from `dn-platform-01` to `dn-dev-01`.
- Bind receiver and dashboard exclusively to loopback and expose them only through SSH local forwarding.
- Add a supervised Muse 2/LSL collector with automatic tunnel, BLE and stream recovery.
- Add an idempotent Windows 11 installer, pinned SSH host-key verification, Task Scheduler autostart and safe rollback.
- Add simulated edge mode, receiver validation, SQLite WAL operation and automated tests.
- Add the staged product roadmap and implementation plan for signal quality and replayable sessions.
- Add Task 13 acceptance and rollback notes for the signal-quality and sessions milestone.
