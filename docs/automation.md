# Automation pilot

## CI

`.github/workflows/ci.yml` runs for pull requests, pushes to `master`, and manual
workflow dispatches. It uses read-only repository permissions and SHA-pinned
checkout/setup actions with checkout credential persistence disabled. Stable job
check names for branch protection are `Python tests` and `Windows PowerShell parse`.

- Ubuntu / Python 3.11: install application and development requirements, run
  `python -m pytest -q`, and compile the Python sources with `compileall`.
- Windows / Windows PowerShell 5.1: parse `scripts/install_windows.ps1` and
  `scripts/uninstall_windows.ps1` with the native parser. This does **not** execute
  either installer or prove installation/runtime behavior.

CI does not deploy, restart services, install collectors, or merge pull requests.

## Bootstrap: manual merge only

The bootstrap PR and changes to automation/security policy require human review
and manual merge. Do not enable auto-merge for bootstrap. Successful CI alone is
not a Codex approval and does not authorize deployment. Repository protection and
required-check settings must be verified separately; this workflow does not
configure them.

## Planned Codex gate — not implemented

A forthcoming fail-closed gate must be based on verified connector/API output,
not guessed comment text or the absence of findings. Before automatic merging is
considered, it must authenticate the expected review actor, bind completed review
and CI evidence to the current PR head, and explicitly reject blocking findings.
Missing, stale, pending, malformed, ambiguous, or failed review evidence must
block merging. A completion summary alone is not a clean-review verdict.

The gate and any auto-merge path remain unimplemented in this CI bootstrap.
Activation requires separate verification and an explicit policy decision;
deployment remains outside this pilot.
