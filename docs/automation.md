# Automation pilot

## Runner-token visibility

The installed runner token can lack administrative GraphQL visibility. If that
query is unavailable, the controller requires the trusted administrative audit
of strict protection, and independently reads the public branch endpoint on
every attempt to verify protection applies to everyone and that all required
checks are bound to GitHub Actions. Strict-mode changes are an administrator
trust boundary, like hidden ruleset bypass changes; re-audit after protection
edits. The operator verified strict mode and administrator enforcement before
installing this correction. No administrator credential is supplied to runners.

## Scope and activation status

This pilot prepares CI and a fail-closed merge controller, **not deployment**.
The user-approved policy is **Codex CODE review + native CodeQL enforcement**.
Codex SECURITY review remains advisory; its null flags are neither a clean
security verdict nor an activation blocker under this policy.

Bootstrap PR **#2 is permanently manual-only**, as are policy/sensitive-path
changes. The controller never gives them a successful gate. Operator review and
an independently authorized manual merge are required to install the trusted
controller before classic branch protection requires its status.
After activation, protected-path maintenance uses the explicit operator-only
procedure below; it does not gain a successful automated gate.

Read-only GitHub inspection on December 5, 2026 established:

- CodeQL default setup is configured for Python, query suite `extended`.
- Native workflow `442166573`, name `CodeQL`, path
  `dynamic/github-code-scanning/codeql`, is active.
- Initial setup run `47541845220` succeeded on master
  `1fd3a5cca99491b857b5dd0633a1700a982cccd7`; analysis `2324380972`
  reported zero results. This is **master baseline evidence, not PR approval**.
- Active repository ruleset `28822084` applies to `refs/heads/master`, with no
  exclusions and `bypass_actors: []`. Its effective `code_scanning` rule requires
  CodeQL, `security_alerts_threshold: medium_or_higher`, and
  `alerts_threshold: errors`.
- PR #2 head `28c368980c5ac7e1630c871fd63440b169bc698c` had CI checks but
  **no CodeQL PR analysis/check**. Its Codex code-review flags were false;
  its completed security-review flags were null.
- Classic strict/admin branch protection and installation/live-event acceptance
  are still pending. A local fixture is not live automation evidence.

## Unprivileged CI and native scanning

`.github/workflows/ci.yml` runs on PRs, master pushes, and manual dispatches.
It has read-only permissions, pinned actions, and no persisted checkout token.
Stable jobs are `Python tests` and `Windows PowerShell parse`; the latter parses
installers on Windows PowerShell 5.1 without executing them. CI may run PR code,
but never receives the privileged controller token and never deploys.

Native CodeQL default setup is managed in repository settings, not replaced by a
new workflow. Keep its Python extended suite enabled. The native ruleset, **not a
successful Analyze job or an aggregate result count**, blocks merges for missing
required scans and qualifying newly introduced security/code-scanning alerts.
It is not a claim that the entire repository is vulnerability-free.

## Trusted controller and wakeups

`.github/workflows/codex-merge.yml` subscribes to:

- `pull_request_target`: opened, synchronize, reopened, ready_for_review into master;
- `issue_comment`: created/edited, restricted to the official bot as both sender
  and comment author;
- `workflow_run`: completed workflows `[CI, CodeQL]`;
- `workflow_dispatch` on master;
- `schedule`: `17,47 * * * *` (twice hourly, UTC), on master.

Native setup runs observed so far use `event: dynamic`; the initial run is named
`CodeQL Setup`, although the workflow is named `CodeQL`. **Delivery of a native
CodeQL completion to this workflow has not yet been observed.** The filter is a
subscription, not proof of dynamic-event support. After bootstrap, prove a real
PR CodeQL completion wakes the trusted controller; inspect the received workflow
ID/path/event and resulting gate execution. Until then, this is an assisted pilot,
not verified unattended automation. Scheduled reconciliation recovers missed
wakeups and analysis-ingestion delays; manual dispatch remains the recovery path
if schedules are delayed, disabled, or failing. No delivery-time guarantee is made.

CI triggers require the pinned CI ID/path and PR event. Native CodeQL triggers
require the pinned native ID/path and a dynamic or PR event. Both require the
same repository identities. **Every authenticated event lists and reconciles ALL
open master PRs**, not just the PR mentioned in the event. Event data is only a
wakeup; every candidate is independently fetched and authenticated. Recursive
status/check/push events are not subscribed. One job-level concurrency group
serializes the controller after the job filter; a replaced pending wakeup cannot
lose a particular PR because its replacement performs the same full sweep.
Each sweep is bounded by the ten-minute job timeout and API pagination limits.
Blocked PRs do not stop later candidates. A merge changes master, so remaining
PRs may need branch/CI updates and a new sweep using the new trusted base.

Inline trusted workflow code resolves master through the fixed repository API.
Pinned checkout fetches that immutable SHA, sparse-checking only the controller
and `.github/codeql-ruleset-attestation.json`,
with credential persistence, submodules, and LFS disabled. The job runs
`python3 -I scripts/codex_merge_gate.py`, standard library only. It never checks
out/imports/executes PR code, artifacts, dependencies, or comment instructions.
No dependencies, caches, artifacts, or deployment steps enter the privileged job.

The short-lived `GITHUB_TOKEN` has `contents: write`, `pull-requests: read`,
`statuses: write`, `actions: read`, `checks: read`, and `security-events: read`.
No additional key, paid service, or personal/admin token fallback is used.

## Exact acceptance contract

Missing, malformed, ambiguous, stale, unavailable, or unknown evidence blocks.

1. Open, non-draft, same-repository PR into master, excluding #2. Base must equal
   the trusted policy SHA; head must contain that base.
2. All changed-file pages, unique filename count equal to `changed_files`,
   nonempty and within the API limit of 3,000. Both old and new rename paths are
   checked. Manual-only paths include `.github/`, `scripts/`, `deploy/`, all
   `docs/`, root `.git*`, requirements/dependency/packaging/test configuration,
   `config.json`, `AGENTS.md`, `CLAUDE.md`, `README.md`, `CODEOWNERS`, and any path
   containing security/threat/automation/policy/codex/merge_gate. The conservative
   case-insensitive `protected_path()` denylist remains authoritative.
3. Exactly one official `codex-review-state:v1` marker. REST author must be bot
   `chatgpt-codex-connector[bot]`, ID `199175422`, type `Bot`. GraphQL separately
   authenticates author and latest editor and requires identical body snapshots.
   GraphQL's login omits `[bot]`. Duplicate markers/JSON keys and non-JSON
   constants are rejected.
4. **Only `code_review`** must attest the exact full current head SHA,
   `status: completed`, `has_any_findings: false`, and
   `has_unresolved_findings: false`, with actual boolean false values.
   Missing/null/zero/string flags, running states, and stale SHAs fail. Codex
   `security_review` and the separate security marker are advisory, not parsed
   as a clean security approval. Normal review blockers still apply independently.
5. Latest CI run: ID `442139703`, path `.github/workflows/ci.yml`, name `CI`,
   exact head/base/PR/repositories, PR event, successful latest attempt, both
   named jobs exactly once. Every check matches job ID, suite, SHA, PR binding,
   GitHub Actions app `15368`/`github-actions`, and success (not skipped/neutral).
6. Actual tested merge SHA comes from each authenticated CI job's **first pinned
   checkout Run log group**, before any PR-controlled step. Both jobs must report
   the same full SHA; the Git commit API must show parents `[current base, head]`.
   The current mutable PR merge ref is not treated as proof of what CI tested.
   Only bounded logs are read, never executed. API log redirects are followed
   only to HTTPS Azure Blob storage without credentials; subsequent redirects
   and oversized/unavailable logs fail closed.
7. CodeQL workflow identity is pinned to `442166573` and its native path. Latest
   run across the exact head and actual tested merge SHA must succeed, with
   correct repository identities and either empty native PR associations or an
   exact matching PR binding. Python Analyze job/check must match that run,
   attempt, SHA, suite, and GitHub Actions app. A newer pending/failed run cannot
   be masked by an older success.
8. The latest Python CodeQL analysis for `refs/pull/<number>/merge` must use the
   exact head or actual CI-tested merge SHA, category `/language:python`, tool
   `CodeQL`, and analysis key `dynamic/github-code-scanning/codeql:analyze`, with
   no error/warning and a nonzero rule count. Its upload timestamp must fall
   within the latest run attempt. A master scan, stale analysis, foreign tool,
   or scan of an unrelated merge is not acceptable. `results_count` is **not**
   a security verdict; native merge enforcement is mandatory even after scan success.
9. No undismissed `CHANGES_REQUESTED` review and no unresolved review thread,
   with complete thread pagination. Older superseded change requests are
   conservatively blocked until dismissed.
10. Effective classic master protection requires `isAdminEnforced`,
    `requiresStatusChecks`, and `requiresStrictStatusChecks` all true. Required
    `Python tests`, `Windows PowerShell parse`, and `Codex merge gate` contexts
    must be bound to the GitHub Actions app. Ruleset-only protection is insufficient.
11. Pinned ruleset `28822084` must be active, repository-owned, branch-targeted,
    exact-master only, and contain the exact CodeQL medium-or-higher/errors rule.
    Its complete normalized policy (`id`, `target`, `source_type`, `source`,
    `enforcement`, `conditions`, and the entire `rules` list) must equal the trusted
    attestation's `policy`. Only response metadata such as name/URLs/timestamps
    is excluded; JSON object-key ordering is immaterial. The effective branch-rules
    API must independently confirm the pinned rule applies to master.
    An explicitly empty bypass list is required in the administrative attestation;
    if the API exposes `bypass_actors`, it must also be exactly `[]`.

### Administrative no-bypass attestation

The runner token cannot inspect ruleset bypass actors: GitHub hides this field
from callers without write access to the ruleset. **Absent is not empty.**
The protected, trusted-base `.github/codeql-ruleset-attestation.json` explicitly
records `operator_audited_no_bypass: true`, `bypass_actors: []`, and the exact
normalized policy audited by the administrator. The prepared record is based on
the existing December 5 administrative CLI inspection described above, not a
new runner-token or live acceptance test. The operator must re-audit and approve
this record before installation. There is no automatic attestation refresh.

Missing, malformed, false/unconfirmed attestation or policy drift blocks merging;
API failure and missing effective rules still block. Visible nonempty/null bypass
actors also block. Hidden bypass-only changes cannot be detected by the runner:
**the operator maintaining no bypass actors is an explicit ongoing trust assumption**,
not something the policy comparison proves. Before any ruleset edit, pause the
controller, audit the full administrative response including `bypass_actors`,
review any attestation change through manual maintenance, and verify before
resuming. Do not copy a redacted response and assert that it has no bypass actors.
No additional admin credential is installed in Actions.

Each reconciliation starts with a failure commit status named `Codex merge gate`
on the fetched head. Success means the review/CI/scan evidence and enforcement
configuration passed, **not** that the Analyze job alone proved no alerts exist.
Mutable review/CI/CodeQL evidence is refreshed, and protection/head/base/default
ref are checked again before `PUT /pulls/<number>/merge` with the exact head SHA
and squash method. The native ruleset evaluates alerts at that merge boundary.
No bypass is requested. Status publication and merged state are read back;
rejected/uncertain merges revoke success where API access permits.

## Installation and live acceptance

1. Independently review and manually merge bootstrap/policy changes. The script
   never approves itself and never changes protection or grants a bypass.
2. Install classic strict/admin protection with all three exact contexts bound
   to app `15368`. The parent/operator owns this step after bootstrap.
3. Operator re-audits full ruleset/bypass and approves the pinned attestation.
   Using the actual workflow token, verify public ruleset policy/effective rules,
   GraphQL comment/protection/thread, analysis, and CI log visibility. Hidden
   bypass information uses only the explicit administrative trust assumption above.
   Admin CLI success is not runner-token permission proof; other missing access
   must block. Do not install an admin credential to work around it.
4. Exercise a safe eligible PR. Verify CODE review exact-head attestation,
   real CI tested SHA, real PR CodeQL check/analysis, required native rule, and
   final merge readback. Separately prove native alerts block a qualifying PR
   before claiming the security gate was exercised.
5. Observe actual CI and native CodeQL completion wakeups, plus an edited bot
   comment wakeup. Record received event/run IDs. A manual dispatch establishes
   assisted reconciliation only, not unattended event delivery.
6. Observe a scheduled sweep, including recovery of a previously blocked PR after
   its evidence becomes available. The local tests do not establish scheduler delivery.

## Operator-only protected-path maintenance

Protected paths and bootstrap #2 deliberately retain a **failure** status forever;
that is not a request for the controller to bypass protection. Once the Codex gate
is required, use this narrowly scoped maintenance window only after **explicit
user authorization for that PR, exact head SHA, and temporary protection change**.
Preparing this procedure does not authorize or execute it. No workflow performs it.

1. Freeze concurrent merges/settings changes and pause the reconciliation workflow.
   Wait for or cancel its in-flight and queued jobs; verify none can issue a merge.
   Record the exact PR head/base, independently review all protected changes, and
   resolve review blockers. Ensure the head contains current master and both
   required CI jobs plus native PR CodeQL scan have passed for that candidate.
2. With the operator's existing administrative session (never a workflow secret),
   save/read back master protection and ruleset `28822084`. Require strict checks,
   admin enforcement, both CI contexts bound to Actions app `15368`, the current
   native CodeQL policy, and **explicitly visible** `bypass_actors: []`. Save all
   original required checks and their app bindings. Stop if anything is unknown.
3. Temporarily remove **only `Codex merge gate`** from required contexts using
   `PATCH /repos/vincze-tamas/senselayer/branches/master/protection/required_status_checks`.
   Supply `strict: true` and `checks` containing every original check except that
   one, preserving each `context` and `app_id`. Do not delete protection, disable
   admin enforcement/strictness, drop either CI check, edit the CodeQL ruleset,
   add any bypass actor, or manufacture a successful gate status. Read back the
   exact target and verify that this is the only protection difference. The
   controller also fails closed whenever its required context is absent.
4. Re-read exact head/base and all required evidence immediately before the manual
   merge. If either SHA moved, stop and re-review/re-test; do not weaken another
   requirement. Use the normal merge endpoint with an explicit full head SHA:
   `PUT /repos/vincze-tamas/senselayer/pulls/<number>/merge`, body
   `{"sha":"<reviewed full head SHA>","merge_method":"squash"}`.
   Never use `--admin`, bypass, force push, or a stale approval. Native CodeQL and
   strict CI must remain server-enforced at this endpoint. Read back the PR's
   merged flag, original head, and returned merge commit before reporting success.
5. **Restore the saved complete required-check list immediately, on success OR
   failure**, through the same narrow PATCH endpoint, preserving strictness and
   all app bindings. Verify the exact context set, Actions bindings, admin
   enforcement, and unchanged native no-bypass CodeQL ruleset by reading them
   back. If settings changed concurrently, stop and reconcile with the operator
   rather than overwriting unknown changes. A failed restoration is an incident:
   keep automation paused and the merge freeze in place until protection is restored.
6. Only after restoration and review of the newly trusted master, resume the
   workflow and dispatch a full sweep. Record authorization, before/after settings,
   reviewed SHA, merge result, and restoration evidence in the maintenance record.

This procedure temporarily relaxes **only the custom Codex gate**, never native
security or CI. The maintenance window is repository-wide for that context, hence
the merge freeze. Bootstrap before the context is first installed follows the same
independent review/exact-SHA/native-security/CI requirements, then installs the
complete strict/admin check configuration. There is no automatic maintenance mode.

Default branch policy, the GitHub service/runner, pinned actions, official bot,
and operator-managed settings remain trust roots. Do not grant the workflow a
protection bypass or permit another publisher to forge the required context.
The contents-write token is limited by the reviewed program, not by a merge-only
permission. Administrators changing trust roots are outside the threat boundary.

The merge endpoint pins head, while strict server-side protection guards base
movement. Arbitrary comment edits cannot be atomically coupled to merge; final
refreshes minimize but cannot eliminate that race. New base pushes, protection
changes, and thread resolutions are not subscribed events: rerun CI/update the
branch as needed, then use a scheduled sweep or dispatch. A remote merge accepted before a failed
response/readback requires operator reconciliation; the script cannot undo it.
Merging is not deployment; no runtime installation/restart/CD is included.

## Local verification

```sh
python3 -m unittest discover -s tests -p test_codex_merge_gate.py -v
python -m pytest -q
python -m compileall -q pipeline scripts services sources tests sim.py ui.py
git diff --check
```

Fixtures are explicitly synthetic and offline. They are never substituted for
real Codex approval, native security enforcement, webhook delivery, or a live
automatic merge. Local test/activation status must be reported separately.
