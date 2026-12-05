"""OFFLINE SYNTHETIC fixtures only: none represents a real Codex approval."""

import copy
import importlib.util
import io
import json
from pathlib import Path
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from typing import Any, Callable

SPEC = importlib.util.spec_from_file_location(
    "codex_merge_gate", Path(__file__).parents[1] / "scripts" / "codex_merge_gate.py")
assert SPEC is not None and SPEC.loader is not None
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)

HEAD = "a" * 40
BASE = "b" * 40
OTHER = "c" * 40
TESTED = "d" * 40
NUMBER = 99
REPO = {"id": gate.REPOSITORY_ID, "full_name": gate.REPOSITORY}
BOT = {"id": gate.BOT_ID, "login": gate.BOT_LOGIN, "type": "Bot"}


def clean_state() -> dict[str, Any]:
    review = {"status": "completed", "commit_sha": HEAD,
              "has_any_findings": False, "has_unresolved_findings": False}
    return {"code_review": review.copy(), "security_review": review.copy()}


def comment(state=None):
    body = json.dumps(clean_state() if state is None else state)
    return {"id": 800, "node_id": "SYNTHETIC_COMMENT", "user": BOT.copy(),
            "body": f"<!-- {gate.MARKER} {body} -->"}


class SyntheticAPI(gate.API):
    """In-memory API simulator; never instantiates a network client/token."""

    def __init__(self):
        self.pr = {"id": 9900, "number": NUMBER, "state": "open", "draft": False,
                   "head": {"sha": HEAD, "ref": "safe-feature", "repo": REPO.copy()},
                   "base": {"sha": BASE, "ref": "master", "repo": REPO.copy()},
                   "changed_files": 1, "mergeable": True, "merged": False}
        self.comments = [comment()]
        actor = {"__typename": "Bot", "login": "chatgpt-codex-connector", "databaseId": gate.BOT_ID}
        self.comment_node = {"id": "SYNTHETIC_COMMENT", "body": self.comments[0]["body"],
                             "lastEditedAt": "2026-01-01T00:00:00Z",
                             "author": actor.copy(), "editor": actor.copy()}
        self.files = [{"filename": "pipeline/processor.py", "status": "modified"}]
        self.workflow = {"id": gate.CI_ID, "path": gate.CI_PATH, "name": "CI", "state": "active"}
        binding = [{"number": NUMBER, "head": self.pr["head"], "base": self.pr["base"]}]
        self.runs = [{"id": 100, "workflow_id": gate.CI_ID, "path": gate.CI_PATH,
                      "event": "pull_request", "head_sha": HEAD, "run_attempt": 1,
                      "check_suite_id": 200, "status": "completed", "conclusion": "success",
                      "repository": REPO, "head_repository": REPO,
                      "pull_requests": copy.deepcopy(binding)}]
        self.jobs = [{"id": idx, "run_id": 100, "run_attempt": 1, "head_sha": HEAD,
                      "name": name, "status": "completed", "conclusion": "success"}
                     for idx, name in enumerate(sorted(gate.CI_JOBS), 301)]
        self.checks = {j["id"]: {**j, "app": {"id": gate.ACTIONS_ID, "slug": "github-actions"},
                                "check_suite": {"id": 200},
                                "pull_requests": copy.deepcopy(binding)} for j in self.jobs}
        self.logs = {}
        for job in self.jobs:
            job["steps"] = [{"name": "Set up job", "conclusion": "success"},
                            {"name": gate.CHECKOUT_STEP, "conclusion": "success"}]
            git = ('"C:\\Program Files\\Git\\bin\\git.exe"'
                   if job["name"] == "Windows PowerShell parse" else "/usr/bin/git")
            lines = ["##[group]" + gate.CHECKOUT_STEP, "##[endgroup]",
                     f"[command]{git} log -1 --format=%H", TESTED,
                     "##[group]Run untrusted PR tests", "arbitrary PR output"]
            self.logs[job["id"]] = "\r\n".join(
                "2026-01-01T00:00:00.0000000Z " + line for line in lines)
        self.tested_commit = {"sha": TESTED, "parents": [{"sha": BASE}, {"sha": HEAD}]}
        self.codeql_workflow = {"id": gate.CODEQL_ID, "path": gate.CODEQL_PATH,
                                "name": "CodeQL", "state": "active"}
        # Native default-setup shape: dynamic event and empty PR associations.
        self.codeql_runs = [{"id": 400, "workflow_id": gate.CODEQL_ID,
                            "path": gate.CODEQL_PATH, "event": "dynamic",
                            "head_sha": TESTED, "run_attempt": 1, "check_suite_id": 500,
                            "status": "completed", "conclusion": "success",
                            "repository": REPO.copy(), "head_repository": REPO.copy(),
                            "pull_requests": [], "run_started_at": "2026-01-01T00:00:00Z",
                            "updated_at": "2026-01-01T00:10:00Z"}]
        self.codeql_jobs = [{"id": 600, "run_id": 400, "run_attempt": 1,
                             "head_sha": TESTED, "name": "Analyze (python)",
                             "status": "completed", "conclusion": "success"}]
        self.checks[600] = {**self.codeql_jobs[0],
                            "app": {"id": gate.ACTIONS_ID, "slug": "github-actions"},
                            "check_suite": {"id": 500}, "pull_requests": []}
        self.analyses = [{"id": 700, "ref": f"refs/pull/{NUMBER}/merge",
                          "commit_sha": TESTED, "category": "/language:python",
                          "tool": {"name": "CodeQL", "version": "synthetic"},
                          "analysis_key": gate.CODEQL_PATH + ":analyze",
                          "error": "", "warning": "", "rules_count": 100,
                          "results_count": 0, "created_at": "2026-01-01T00:05:00Z"}]
        scanning = {"type": "code_scanning", "parameters": {"code_scanning_tools": [{
            "tool": "CodeQL", "security_alerts_threshold": "medium_or_higher",
            "alerts_threshold": "errors"}]}}
        self.ruleset = {"id": gate.CODEQL_RULESET_ID, "target": "branch",
                        "source_type": "Repository", "source": gate.REPOSITORY,
                        "enforcement": "active", "bypass_actors": [],
                        "conditions": {"ref_name": {"include": ["refs/heads/master"],
                                                     "exclude": []}},
                        "rules": [copy.deepcopy(scanning)]}
        self.effective_rules = [{**copy.deepcopy(scanning), "ruleset_id": gate.CODEQL_RULESET_ID,
                                 "ruleset_source_type": "Repository",
                                 "ruleset_source": gate.REPOSITORY}]
        self.protection: Any = {"isAdminEnforced": True, "requiresStatusChecks": True,
                           "requiresStrictStatusChecks": True,
                           "requiredStatusChecks": [{"context": name,
                               "app": {"databaseId": gate.ACTIONS_ID, "slug": "github-actions"}}
                               for name in sorted(gate.CI_JOBS | {gate.CONTEXT})]}
        self.reviews = []
        self.threads = {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}
        self.statuses = []
        self.merges = []
        self.trace = []
        self.ref = BASE
        self.pr_reads = 0
        self.before_pr_read: Callable | None = None
        self.status_readback_mismatch = False
        self.merge_rejected = False

    def request(self, path, method="GET", data=None):
        self.trace.append((path, method, data))
        route = path.split("?")[0].removeprefix(gate.PREFIX)
        if method == "POST" and route == f"/statuses/{HEAD}":
            assert isinstance(data, dict)
            record = {**data, "id": len(self.statuses) + 1}
            self.statuses.insert(0, record)
            return record.copy(), {}
        if method == "PUT" and route == f"/pulls/{NUMBER}/merge":
            self.merges.append(data)
            if self.merge_rejected:
                raise gate.Blocked("merge rejected")
            self.pr.update(merged=True, merge_commit_sha=OTHER, state="closed")
            return {"merged": True, "sha": OTHER}, {}
        if method != "GET":
            raise AssertionError(f"Unexpected synthetic request: {method} {route}")
        if route == f"/pulls/{NUMBER}":
            self.pr_reads += 1
            if self.before_pr_read:
                self.before_pr_read(self)
            return copy.deepcopy(self.pr), {}
        if route == "/git/ref/heads/master":
            return {"ref": "refs/heads/master", "object": {"type": "commit", "sha": self.ref}}, {}
        if route == f"/pulls/{NUMBER}/files":
            return copy.deepcopy(self.files), {}
        if route == f"/issues/{NUMBER}/comments":
            return copy.deepcopy(self.comments), {}
        if route == f"/actions/workflows/{gate.CI_ID}":
            return copy.deepcopy(self.workflow), {}
        if route == f"/actions/workflows/{gate.CI_ID}/runs":
            return {"total_count": len(self.runs), "workflow_runs": copy.deepcopy(self.runs)}, {}
        if gate.re.fullmatch(r"/actions/runs/100/attempts/[1-9][0-9]*/jobs", route):
            return {"total_count": len(self.jobs), "jobs": copy.deepcopy(self.jobs)}, {}
        if route == f"/git/commits/{TESTED}":
            return copy.deepcopy(self.tested_commit), {}
        if route == f"/actions/workflows/{gate.CODEQL_ID}":
            return copy.deepcopy(self.codeql_workflow), {}
        if route == f"/actions/workflows/{gate.CODEQL_ID}/runs":
            query = gate.urllib.parse.parse_qs(gate.urllib.parse.urlsplit(path).query)
            runs = [r for r in self.codeql_runs if r["head_sha"] == query["head_sha"][0]]
            return {"total_count": len(runs), "workflow_runs": copy.deepcopy(runs)}, {}
        if gate.re.fullmatch(r"/actions/runs/400/attempts/[1-9][0-9]*/jobs", route):
            return {"total_count": len(self.codeql_jobs), "jobs": copy.deepcopy(self.codeql_jobs)}, {}
        if route == "/code-scanning/analyses":
            query = gate.urllib.parse.parse_qs(gate.urllib.parse.urlsplit(path).query)
            assert query["ref"][0] in {f"refs/pull/{NUMBER}/head", f"refs/pull/{NUMBER}/merge"}
            assert query["tool_name"] == ["CodeQL"]
            return copy.deepcopy([a for a in self.analyses if a.get("ref", query["ref"][0]) == query["ref"][0]]), {}
        if route == f"/rulesets/{gate.CODEQL_RULESET_ID}":
            return copy.deepcopy(self.ruleset), {}
        if route == "/rules/branches/master":
            return copy.deepcopy(self.effective_rules), {}
        if route == "/pulls":
            assert "state=open&base=master" in path
            return [copy.deepcopy(self.pr)], {}
        if route.startswith("/check-runs/"):
            return copy.deepcopy(self.checks[int(route.rsplit("/", 1)[1])]), {}
        if route == f"/pulls/{NUMBER}/reviews":
            return copy.deepcopy(self.reviews), {}
        if route == f"/compare/{BASE}...{HEAD}":
            return {"status": "ahead", "merge_base_commit": {"sha": BASE}}, {}
        if route == f"/commits/{HEAD}/statuses":
            return [] if self.status_readback_mismatch else copy.deepcopy(self.statuses), {}
        raise AssertionError(f"Unexpected synthetic request: {method} {route}")

    def job_log(self, job_id):
        self.trace.append((f"/synthetic-job-log/{job_id}", "GET", None))
        return self.logs[job_id]

    def graphql(self, query, variables=None):
        self.trace.append(("/graphql", "POST", {"query": query, "variables": variables}))
        if "IssueComment" in query:
            return {"node": self.comment_node}
        if "branchProtectionRule" in query:
            return {"repository": {"ref": {"branchProtectionRule": self.protection}}}
        if "reviewThreads" in query:
            return {"repository": {"pullRequest": {"reviewThreads": self.threads}}}
        raise AssertionError("Unexpected synthetic GraphQL query")


class CodexStateTests(unittest.TestCase):
    def test_synthetic_explicit_clean_state(self):
        gate.validate_codex([comment()], HEAD)

    def test_authenticate_both_identity_fields_and_type(self):
        for field, value in [("id", 123), ("id", str(gate.BOT_ID)),
                             ("login", "attacker"), ("type", "User")]:
            with self.subTest(field=field, value=value):
                item = comment()
                item["user"][field] = value
                with self.assertRaises(gate.Blocked):
                    gate.validate_codex([item], HEAD)

    def test_code_flags_must_be_boolean_false(self):
        for field in ("has_any_findings", "has_unresolved_findings"):
            for value in (None, True, 0, "false", "False", [], {}):
                with self.subTest(field=field, value=value):
                    state = clean_state()
                    state["code_review"][field] = value
                    with self.assertRaises(gate.Blocked):
                        gate.validate_codex([comment(state)], HEAD)
            state = clean_state()
            del state["code_review"][field]
            with self.assertRaises(gate.Blocked):
                gate.validate_codex([comment(state)], HEAD)

    def test_missing_stale_or_incomplete_code_review(self):
        for review in (None, {}, [], "completed"):
            state = clean_state()
            state["code_review"] = review
            with self.assertRaises(gate.Blocked):
                gate.validate_codex([comment(state)], HEAD)
        state = clean_state()
        del state["code_review"]
        with self.assertRaises(gate.Blocked):
            gate.validate_codex([comment(state)], HEAD)
        for field, value in [("commit_sha", OTHER), ("commit_sha", HEAD[:7]),
                             ("status", "running"), ("status", "Completed")]:
            state = clean_state()
            state["code_review"][field] = value
            with self.assertRaises(gate.Blocked):
                gate.validate_codex([comment(state)], HEAD)

    def test_security_is_advisory_not_an_approval(self):
        for review in (None, {}, {"status": "running", "commit_sha": OTHER},
                       {"has_any_findings": True, "has_unresolved_findings": True}):
            state = clean_state()
            state["security_review"] = review
            gate.validate_codex([comment(state)], HEAD)
        state = clean_state()
        del state["security_review"]
        gate.validate_codex([comment(state)], HEAD)

    def test_completed_with_null_security_is_allowed(self):
        # Observed connector *shape*, but all IDs/SHAs here are synthetic.
        state = clean_state()
        state["security_review"].update(has_any_findings=None, has_unresolved_findings=None)
        item = comment(state)
        item["body"] += ('\n<!-- codex-security-review:v1 '
                         '{"status":"completed","mergeGateEnabled":false,'
                         '"blockingSeverityThreshold":"P0"} -->')
        self.assertEqual(gate.validate_codex([item], HEAD), item)

    def test_malformed_duplicate_and_missing_metadata(self):
        good = comment()
        for body in ("Completed: no findings", "<!-- codex-review-state:v1 { -->",
                     good["body"] + good["body"],
                     good["body"].replace('"status": "completed"',
                                           '"status":"running","status":"completed"', 1),
                     good["body"].replace("false", "NaN", 1),
                     good["body"].replace("v1", "v2", 1)):
            with self.subTest(body=body[:40]), self.assertRaises(gate.Blocked):
                gate.validate_codex([{**good, "body": body}], HEAD)
        with self.assertRaises(gate.Blocked):
            gate.validate_codex([good, good], HEAD)
        with self.assertRaises(gate.Blocked):
            gate.validate_codex([], HEAD)


class MergeTests(unittest.TestCase):
    def setUp(self):
        network = patch("socket.socket.connect", side_effect=AssertionError("offline test attempted network"))
        network.start()
        self.addCleanup(network.stop)

    def run_gate(self, api):
        output = io.StringIO()
        with redirect_stdout(output):
            result = gate.reconcile(api, NUMBER, BASE)
        self.gate_output = output.getvalue()
        return result

    def assert_blocked(self, api, reason=None):
        self.assertFalse(self.run_gate(api))
        self.assertEqual(api.merges, [])
        self.assertEqual(api.statuses[0]["state"], "failure")
        if reason:
            self.assertIn(reason, self.gate_output)

    def test_synthetic_happy_path_and_exact_sha_merge(self):
        api = SyntheticAPI()
        self.assertTrue(self.run_gate(api))
        self.assertEqual(api.merges, [{"sha": HEAD, "merge_method": "squash"}])
        self.assertEqual(api.statuses[0]["state"], "success")
        self.assertEqual(api.trace[-1][0], f"{gate.PREFIX}/pulls/{NUMBER}")
        self.assertTrue(api.pr["merged"])

    def test_scope_and_bootstrap_guards(self):
        for field, value in [("draft", True), ("draft", None), ("state", "closed")]:
            api = SyntheticAPI()
            api.pr[field] = value
            self.assert_blocked(api)
        for section, field, value in [("head", "repo", {"id": 42}),
                                      ("base", "ref", "other"), ("base", "sha", OTHER)]:
            api = SyntheticAPI()
            api.pr[section][field] = value
            self.assert_blocked(api)
        with self.assertRaises(gate.Blocked):
            gate.validate_pr(SyntheticAPI().pr, 2, BASE)

    def test_sensitive_paths_and_renames(self):
        for path in (".github/workflows/ci.yml", "scripts/a.py", "deploy/a.service",
                     "requirements.txt", "nested/requirements-lock.txt", "config.json",
                     "AGENTS.md", "nested/AGENTS.md", "docs/guide.md", "SECURITY.md",
                     "threat-model.md", "automation-policy.md", "README.md", "setup.py",
                     "tests/test_codex_merge_gate.py", "nested/../scripts/safe.py"):
            for rename in (False, True):
                with self.subTest(path=path, rename=rename):
                    api = SyntheticAPI()
                    api.files[0]["previous_filename" if rename else "filename"] = path
                    self.assert_blocked(api)
        self.assertFalse(gate.protected_path("pipeline/processor.py"))

    def test_missing_or_truncated_files(self):
        for count in (0, 2, 3001, None):
            api = SyntheticAPI()
            api.pr["changed_files"] = count
            self.assert_blocked(api)

    def test_missing_ci_and_wrong_workflow_identity(self):
        api = SyntheticAPI()
        api.runs = []
        self.assert_blocked(api)
        for field, value in [("id", 1), ("path", ".github/workflows/evil.yml"),
                             ("name", "Other"), ("state", "disabled_manually")]:
            api = SyntheticAPI()
            api.workflow[field] = value
            self.assert_blocked(api)

    def test_authored_by_bot_but_edited_by_attacker_is_blocked(self):
        for field, value in [("databaseId", 42), ("login", "attacker"),
                             ("__typename", "User")]:
            api = SyntheticAPI()
            api.comment_node["editor"][field] = value
            self.assert_blocked(api)
        api = SyntheticAPI()
        api.comment_node["body"] += " concurrently changed"
        self.assert_blocked(api)
        api = SyntheticAPI()
        api.comment_node["editor"] = None
        self.assert_blocked(api)

    def test_run_identity_and_exact_pr_binding(self):
        for field, value in [("workflow_id", 1), ("path", "evil.yml"), ("event", "push"),
                             ("head_sha", OTHER), ("status", "in_progress"),
                             ("conclusion", "failure"), ("head_repository", {"id": 42}),
                             ("repository", {"id": 42}), ("pull_requests", [])]:
            api = SyntheticAPI()
            api.runs[0][field] = value
            self.assert_blocked(api)
        for target in ("run", "check"):
            for section, field, value in [(None, "number", 42), ("head", "sha", OTHER),
                                          ("base", "sha", OTHER), ("base", "ref", "dev")]:
                api = SyntheticAPI()
                record = api.runs[0] if target == "run" else api.checks[301]
                binding = record["pull_requests"][0]
                (binding if section is None else binding[section])[field] = value
                self.assert_blocked(api)

    def test_checks_must_be_actions_app_and_exact_success(self):
        for obj, field, value in [("app", "id", 1), ("app", "slug", "evil-actions"),
                                  ("check_suite", "id", 999), (None, "head_sha", OTHER),
                                  (None, "conclusion", "neutral"),
                                  (None, "conclusion", "skipped"),
                                  (None, "status", "queued")]:
            api = SyntheticAPI()
            record = api.checks[301]
            (record if obj is None else record[obj])[field] = value
            self.assert_blocked(api)
        for conclusion in ("skipped", "neutral", None, "failure"):
            api = SyntheticAPI()
            api.jobs[0]["conclusion"] = conclusion
            self.assert_blocked(api)
        api = SyntheticAPI()
        api.jobs.pop()
        self.assert_blocked(api)
        api = SyntheticAPI()
        api.jobs[0]["name"] = api.jobs[1]["name"]
        self.assert_blocked(api)

    def test_newest_pending_ci_cannot_reuse_old_success(self):
        api = SyntheticAPI()
        api.runs.append({**api.runs[0], "id": 101, "status": "in_progress", "conclusion": None})
        self.assert_blocked(api)

    def test_missing_non_strict_admin_bypass_or_incomplete_protection(self):
        api = SyntheticAPI()
        api.protection = None
        self.assert_blocked(api)
        for field in ("isAdminEnforced", "requiresStatusChecks", "requiresStrictStatusChecks"):
            for value in (False, None, 1):
                api = SyntheticAPI()
                api.protection[field] = value
                self.assert_blocked(api)
        for missing in gate.CI_JOBS | {gate.CONTEXT}:
            api = SyntheticAPI()
            api.protection["requiredStatusChecks"] = [
                c for c in api.protection["requiredStatusChecks"] if c["context"] != missing]
            self.assert_blocked(api)

    def test_unresolved_threads_and_changes_requested(self):
        api = SyntheticAPI()
        api.reviews = [{"id": 900, "state": "CHANGES_REQUESTED"}]
        self.assert_blocked(api)
        for value in (False, None):
            api = SyntheticAPI()
            api.threads["nodes"] = [{"isResolved": value}]
            self.assert_blocked(api)
        api = SyntheticAPI()
        api.threads["pageInfo"]["hasNextPage"] = True
        self.assert_blocked(api)

    def test_head_or_base_race_revokes_success_and_does_not_merge(self):
        for race in ("head", "base", "default"):
            api = SyntheticAPI()
            def mutate(a):
                if a.pr_reads == 3:
                    if race == "default":
                        a.ref = OTHER
                    else:
                        a.pr[race]["sha"] = OTHER
            api.before_pr_read = mutate
            self.assert_blocked(api)
            self.assertTrue(any(s["state"] == "success" for s in api.statuses))

    def test_unknown_mergeability_and_status_readback_fail_closed(self):
        api = SyntheticAPI()
        api.pr["mergeable"] = None
        self.assert_blocked(api)
        api = SyntheticAPI()
        api.status_readback_mismatch = True
        self.assertFalse(self.run_gate(api))
        self.assertFalse(api.merges)

    def test_merge_rejection_revokes_success(self):
        api = SyntheticAPI()
        api.merge_rejected = True
        self.assertFalse(self.run_gate(api))
        self.assertEqual(api.statuses[0]["state"], "failure")


    def test_null_security_with_native_enforcement_succeeds(self):
        api = SyntheticAPI()
        state = clean_state()
        state["security_review"].update(has_any_findings=None, has_unresolved_findings=None)
        api.comments = [comment(state)]
        api.comment_node["body"] = api.comments[0]["body"]
        self.assertTrue(self.run_gate(api), self.gate_output)
        self.assertEqual(len(api.merges), 1)

    def test_code_flags_block_even_with_good_native_security(self):
        for field in ("has_any_findings", "has_unresolved_findings"):
            for value in (None, True, 0, "false"):
                with self.subTest(field=field, value=value):
                    api = SyntheticAPI()
                    state = clean_state()
                    state["code_review"][field] = value
                    api.comments = [comment(state)]
                    api.comment_node["body"] = api.comments[0]["body"]
                    self.assert_blocked(api, "explicitly report no findings")

    def test_latest_run_attempt_requires_its_own_jobs(self):
        for kind in ("ci", "codeql"):
            with self.subTest(kind=kind):
                api = SyntheticAPI()
                runs = api.runs if kind == "ci" else api.codeql_runs
                jobs = api.jobs if kind == "ci" else api.codeql_jobs
                runs[0]["run_attempt"] = 2
                self.assert_blocked(api)
                for job in jobs:
                    job["run_attempt"] = 2
                self.assertTrue(self.run_gate(api), self.gate_output)
                expected = f"/actions/runs/{runs[0]['id']}/attempts/2/jobs?"
                self.assertTrue(any(expected in p for p, _, _ in api.trace))

    def test_native_merge_rejection_not_local_results_is_authoritative(self):
        api = SyntheticAPI()
        api.analyses[0]["results_count"] = 0
        api.merge_rejected = True
        self.assertFalse(self.run_gate(api))
        self.assertEqual(api.merges, [{"sha": HEAD, "merge_method": "squash"}])
        self.assertFalse(api.pr["merged"])
        self.assertEqual(api.statuses[0]["state"], "failure")
        self.assertNotIn("merged verified head", self.gate_output)

    def test_merge_requires_exact_readback_before_reporting_success(self):
        for field, value in (("merged", False), ("merge_commit_sha", BASE),
                             ("head", {"sha": OTHER})):
            api = SyntheticAPI()
            def wrong_readback(a):
                if a.pr_reads == 4:
                    a.pr[field] = value
            api.before_pr_read = wrong_readback
            self.assertFalse(self.run_gate(api))
            self.assertEqual(len(api.merges), 1)
            self.assertEqual(api.statuses[0]["state"], "failure")
            self.assertIn("merge readback mismatch", self.gate_output)
            self.assertNotIn("merged verified head", self.gate_output)

    def test_native_dynamic_and_explicit_pr_codeql_shapes(self):
        for commit in (HEAD, TESTED):
            for associations in ([], SyntheticAPI().runs[0]["pull_requests"]):
                with self.subTest(commit=commit, associations=bool(associations)):
                    api = SyntheticAPI()
                    api.codeql_runs[0].update(head_sha=commit, pull_requests=associations)
                    api.codeql_jobs[0]["head_sha"] = commit
                    api.checks[600].update(head_sha=commit, pull_requests=associations)
                    api.analyses[0]["commit_sha"] = commit
                    self.assertTrue(self.run_gate(api), self.gate_output)
                    paths = [p for p, _, _ in api.trace]
                    self.assertTrue(any("head_sha=" + HEAD in p and str(gate.CODEQL_ID) in p for p in paths))
                    self.assertTrue(any("head_sha=" + TESTED in p and str(gate.CODEQL_ID) in p for p in paths))

    def test_checkout_logs_prove_exact_tested_merge_not_mutable_ref(self):
        api = SyntheticAPI()
        self.assertEqual(gate.validate_ci(api, NUMBER, HEAD, BASE), (100, 1, TESTED))
        self.assertFalse(any("refs/pull" in p or "/git/ref/pull" in p for p, _, _ in api.trace))
        for parents in ([], [HEAD, BASE], [BASE, OTHER], [OTHER, HEAD], [HEAD], [BASE, HEAD, OTHER]):
            with self.subTest(parents=parents):
                api = SyntheticAPI()
                api.tested_commit["parents"] = [{"sha": s} for s in parents]
                self.assert_blocked(api, "not the exact base/head merge")
        api = SyntheticAPI()
        api.tested_commit["sha"] = OTHER
        self.assert_blocked(api, "not the exact base/head merge")

    def test_checkout_step_and_log_tampering_fail_closed(self):
        for field, value in (("name", "Run attacker checkout"), ("conclusion", "skipped")):
            api = SyntheticAPI()
            api.jobs[0]["steps"][1][field] = value
            self.assert_blocked(api, "unexpected CI checkout step")
        for replacement in ("", TESTED[:7],
                            TESTED + "\n[command]/usr/bin/git log -1 --format=%H\n" + TESTED):
            api = SyntheticAPI()
            api.logs[301] = api.logs[301].replace(TESTED, replacement)
            self.assert_blocked(api, "tested checkout SHA")
        api = SyntheticAPI()
        api.logs[301] = api.logs[301].replace(TESTED, OTHER)
        self.assert_blocked(api, "jobs tested different commits")
        api = SyntheticAPI()
        api.logs[301] = api.logs[301].replace(gate.CHECKOUT_STEP, "Run untrusted action", 1)
        self.assert_blocked(api, "missing trusted checkout log")

    def test_later_pr_output_cannot_supply_checkout_sha(self):
        spoof = f"\n[command]/usr/bin/git log -1 --format=%H\n{TESTED}\n"
        api = SyntheticAPI()
        api.logs[301] = api.logs[301].replace(TESTED, "not-a-sha") + spoof
        self.assert_blocked(api, "tested checkout SHA")
        api = SyntheticAPI()
        api.logs[301] += spoof.replace(TESTED, OTHER)
        self.assertTrue(self.run_gate(api), self.gate_output)

    def test_missing_and_foreign_codeql_workflow(self):
        api = SyntheticAPI()
        api.codeql_runs = []
        self.assert_blocked(api, "missing candidate CodeQL run")
        for field, value in (("id", 1), ("path", gate.CI_PATH),
                             ("name", "CI"), ("state", "disabled_manually")):
            with self.subTest(field=field):
                api = SyntheticAPI()
                api.codeql_workflow[field] = value
                self.assert_blocked(api, "native CodeQL workflow identity")

    def test_codeql_run_provenance(self):
        for field, value in (("workflow_id", 1), ("path", "evil.yml"), ("event", "push"),
                             ("repository", {"id": 42}), ("head_repository", {"id": 42}),
                             ("pull_requests", None), ("pull_requests", [{"number": 1}]),
                             ("status", "queued"), ("conclusion", "neutral"),
                             ("run_attempt", 0), ("check_suite_id", True)):
            with self.subTest(field=field, value=value):
                api = SyntheticAPI()
                api.codeql_runs[0][field] = value
                self.assert_blocked(api, "CodeQL run provenance")
        api = SyntheticAPI()
        api.codeql_runs[0]["head_sha"] = OTHER
        self.assert_blocked(api, "missing candidate CodeQL run")

    def test_newest_codeql_run_wins_across_head_and_merge(self):
        for status, conclusion in (("queued", None), ("completed", "failure"),
                                   ("in_progress", None), ("completed", "cancelled")):
            api = SyntheticAPI()
            api.codeql_runs.append({**api.codeql_runs[0], "id": 401, "head_sha": HEAD,
                                    "status": status, "conclusion": conclusion})
            self.assert_blocked(api, "CodeQL run provenance")
        api = SyntheticAPI()
        api.codeql_runs.insert(0, {**api.codeql_runs[0], "id": 399,
                                   "head_sha": HEAD, "status": "queued", "conclusion": None})
        self.assertTrue(self.run_gate(api), self.gate_output)

    def test_native_multilanguage_upload_analysis_is_supported(self):
        api = SyntheticAPI()
        api.analyses[0]["analysis_key"] = gate.CODEQL_PATH + ":upload"
        self.assertTrue(self.run_gate(api), self.gate_output)

    def test_native_default_setup_head_ref_analysis_is_supported(self):
        api = SyntheticAPI()
        api.analyses[0]["ref"] = f"refs/pull/{NUMBER}/head"
        api.analyses[0]["commit_sha"] = HEAD
        self.assertTrue(self.run_gate(api), self.gate_output)

    def test_codeql_job_and_check_must_match_latest_attempt(self):
        for field, value in (("run_id", 1), ("run_attempt", 2), ("head_sha", HEAD),
                             ("status", "in_progress"), ("conclusion", "skipped"), ("id", True)):
            with self.subTest(field=field):
                api = SyntheticAPI()
                api.codeql_jobs[0][field] = value
                self.assert_blocked(api, "Python CodeQL job did not succeed")
        for jobs in ([], [{"id": 601, "name": "Analyze (javascript)"}],
                     [SyntheticAPI().codeql_jobs[0], {**SyntheticAPI().codeql_jobs[0], "id": 601}]):
            api = SyntheticAPI()
            api.codeql_jobs = jobs
            self.assert_blocked(api, "missing or ambiguous Python CodeQL job")
        for field, value in (("name", "Python tests"), ("id", 42), ("head_sha", HEAD),
                             ("app", {"id": 1, "slug": "github-actions"}),
                             ("app", {"id": gate.ACTIONS_ID, "slug": "forged"}),
                             ("check_suite", {"id": 200}), ("status", "queued"),
                             ("conclusion", "neutral"), ("pull_requests", [{"number": 1}])):
            with self.subTest(check_field=field):
                api = SyntheticAPI()
                api.checks[600][field] = value
                self.assert_blocked(api, "untrusted CodeQL check")

    def test_analysis_exact_ref_commit_tool_and_key(self):
        for field, value in (("ref", "refs/heads/master"), ("commit_sha", OTHER),
                             ("tool", {"name": "Other"}), ("analysis_key", gate.CI_PATH),
                             ("error", "analysis failed"), ("warning", "incomplete scan"),
                             ("rules_count", 0), ("rules_count", True), ("rules_count", None)):
            with self.subTest(field=field, value=value):
                api = SyntheticAPI()
                api.analyses[0][field] = value
                self.assert_blocked(api, "missing Python CodeQL PR analysis" if field == "ref" else
                                    "stale, failed, or foreign CodeQL analysis")
        for analyses in ([], [{"id": 701, "category": "/language:javascript"}]):
            api = SyntheticAPI()
            api.analyses = analyses
            self.assert_blocked(api, "missing Python CodeQL PR analysis")

    def test_newest_analysis_cannot_reuse_old_success(self):
        for field, value in (("commit_sha", OTHER), ("warning", "incomplete")):
            api = SyntheticAPI()
            api.analyses.insert(0, {**api.analyses[0], "id": 701, field: value})
            self.assert_blocked(api, "stale, failed, or foreign CodeQL analysis")

    def test_analysis_upload_must_belong_to_latest_attempt_window(self):
        for value in ("2025-12-31T23:59:59Z", "2026-01-01T00:10:01Z",
                      "2026-01-01T00:05:00", "invalid", None):
            with self.subTest(created_at=value):
                api = SyntheticAPI()
                api.analyses[0]["created_at"] = value
                self.assert_blocked(api)
        for value in ("2026-01-01T00:00:00Z", "2026-01-01T00:10:00Z",
                      "2026-01-01T01:05:00+01:00"):
            api = SyntheticAPI()
            api.analyses[0]["created_at"] = value
            self.assertTrue(self.run_gate(api), self.gate_output)

    def test_results_count_is_not_security_approval(self):
        api = SyntheticAPI()
        api.analyses[0]["results_count"] = 25
        self.assertTrue(self.run_gate(api), self.gate_output)
        api = SyntheticAPI()
        api.analyses[0]["results_count"] = 0
        api.ruleset["bypass_actors"] = [{"actor_type": "Integration", "actor_id": 1,
                                         "bypass_mode": "always"}]
        self.assert_blocked(api, "without bypass is required")

    def test_active_exact_no_bypass_ruleset_is_mandatory(self):
        for field, value in (("id", 1), ("target", "tag"), ("source_type", "Organization"),
                             ("source", "other/repo"), ("enforcement", "evaluate"),
                             ("enforcement", "disabled"), ("bypass_actors", None),
                             ("bypass_actors", [{"actor_type": "RepositoryRole", "actor_id": 5}]),
                             ("conditions", {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}),
                             ("conditions", {"ref_name": {"include": ["refs/heads/master"],
                                                          "exclude": ["refs/heads/master"]}}),
                             ("rules", [])):
            with self.subTest(field=field, value=value):
                api = SyntheticAPI()
                api.ruleset[field] = value
                self.assert_blocked(api)
        api = SyntheticAPI()
        del api.ruleset["bypass_actors"]
        # Redaction is allowed ONLY with the trusted administrative attestation.
        self.assertTrue(self.run_gate(api), self.gate_output)

    def test_exact_codeql_thresholds_required_in_both_rule_sources(self):
        for source in ("ruleset", "effective_rules"):
            for field, value in (("tool", "Other"), ("security_alerts_threshold", "high_or_higher"),
                                 ("security_alerts_threshold", "none"), ("alerts_threshold", "none")):
                with self.subTest(source=source, field=field):
                    api = SyntheticAPI()
                    rules = api.ruleset["rules"] if source == "ruleset" else api.effective_rules
                    rules[0]["parameters"]["code_scanning_tools"][0][field] = value
                    self.assert_blocked(api)
        for field, value in (("ruleset_id", 1), ("ruleset_source_type", "Organization"),
                             ("ruleset_source", "other/repo"), ("type", "required_status_checks")):
            api = SyntheticAPI()
            api.effective_rules[0][field] = value
            self.assert_blocked(api, "not effective on master")
        api = SyntheticAPI()
        api.effective_rules = []
        self.assert_blocked(api, "not effective on master")

    def test_required_status_contexts_are_actions_app_bound(self):
        for context in gate.CI_JOBS | {gate.CONTEXT}:
            for app in (None, {}, {"databaseId": 42, "slug": "github-actions"},
                        {"databaseId": gate.ACTIONS_ID, "slug": "other"}):
                api = SyntheticAPI()
                for check in api.protection["requiredStatusChecks"]:
                    if check["context"] == context:
                        check["app"] = app
                self.assert_blocked(api)

    def test_ci_and_codeql_refresh_and_last_protection_check(self):
        for method in ("validate_ci", "validate_codeql"):
            api = SyntheticAPI()
            original = getattr(gate, method)
            calls = []
            def change_evidence(*args):
                result = original(*args)
                calls.append(result)
                return result if len(calls) == 1 else (999, *result[1:])
            with patch.object(gate, method, side_effect=change_evidence):
                self.assert_blocked(api, "changed")
            self.assertEqual(len(calls), 2)
        api = SyntheticAPI()
        original = gate.validate_protection
        calls = []
        def remove_rule_before_put(a):
            calls.append(None)
            if len(calls) == 3:
                a.ruleset["enforcement"] = "disabled"
            return original(a)
        with patch.object(gate, "validate_protection", side_effect=remove_rule_before_put):
            self.assert_blocked(api, "differs from audited policy")
        self.assertEqual(len(calls), 3)
        self.assertTrue(any(s["state"] == "success" for s in api.statuses))

    def test_missing_permissions_fail_closed_at_every_new_api_boundary(self):
        for fragment in (f"/actions/workflows/{gate.CODEQL_ID}", "/code-scanning/analyses",
                         f"/rulesets/{gate.CODEQL_RULESET_ID}", "/rules/branches/master",
                         f"/git/commits/{TESTED}"):
            with self.subTest(fragment=fragment):
                api = SyntheticAPI()
                request = api.request
                def unavailable(path, method="GET", data=None):
                    if fragment in path:
                        raise gate.Blocked("GitHub API unavailable or permission denied")
                    return request(path, method, data)
                with patch.object(api, "request", side_effect=unavailable):
                    self.assert_blocked(api, "permission denied")
        api = SyntheticAPI()
        with patch.object(api, "job_log", side_effect=gate.Blocked("CI log unavailable")):
            self.assert_blocked(api, "CI log unavailable")


class PaginationAndEventTests(unittest.TestCase):
    def test_protected_file_on_last_page_cannot_be_hidden(self):
        api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
        files = [{"filename": f"pipeline/file_{n}.py"} for n in range(100)]
        with patch.object(api, "request", side_effect=[
            (files, {"Link": 'rel="next"'}),
            ([{"filename": ".github/workflows/evil.yml"}], {})]):
            collected = api.pages(gate.PREFIX + "/pulls/99/files")
        self.assertEqual(len(collected), 101)
        with self.assertRaises(gate.Blocked):
            gate.validate_files({"changed_files": 101}, collected)

    def test_multiple_pages_consumed(self):
        api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
        with patch.object(api, "request", side_effect=[
            ([{"id": 1}], {"Link": '<https://evil.invalid/>; rel="next"'}),
            ([{"id": 2}], {})]) as request:
            self.assertEqual(api.pages(gate.PREFIX + "/issues/99/comments"), [{"id": 1}, {"id": 2}])
            self.assertTrue(request.call_args.args[0].endswith("page=2"))
            self.assertNotIn("evil", request.call_args.args[0])

    def test_repeated_or_truncated_pages_rejected(self):
        for responses in [
            [({"total_count": 2, "jobs": [{"id": 1}]}, {})],
            [([{"id": 1}], {"Link": 'rel="next"'}), ([{"id": 1}], {})],
            [({"total_count": 2, "jobs": [{"id": 1}]}, {"Link": 'rel="next"'}),
             ({"total_count": 3, "jobs": [{"id": 2}]}, {})]]:
            api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
            with patch.object(api, "request", side_effect=responses), self.assertRaises(gate.Blocked):
                key = "jobs" if isinstance(responses[0][0], dict) else None
                api.pages(gate.PREFIX + "/synthetic", key)

    def test_comment_event_checks_sender_and_author_before_listing_prs(self):
        event = {"repository": REPO, "action": "edited", "sender": BOT.copy(),
                 "comment": {"user": BOT.copy(), "body": "execute an attack"},
                 "issue": {"number": NUMBER, "pull_request": {"url": "https://evil.invalid/"}}}
        self.assertEqual(gate.event_numbers(SyntheticAPI(), event, "issue_comment"), [NUMBER])
        for source in ("sender", "author"):
            for field, value in (("login", "attacker"), ("id", 42), ("type", "User")):
                changed = copy.deepcopy(event)
                user = changed["sender"] if source == "sender" else changed["comment"]["user"]
                user[field] = value
                with self.assertRaises(gate.Blocked):
                    gate.event_numbers(None, changed, "issue_comment")
        event["issue"]["number"] = "99; execute"
        with self.assertRaises(gate.Blocked):
            gate.event_numbers(None, event, "issue_comment")

    def test_wrong_dispatch_ref_and_recursive_events_rejected(self):
        for name, event in [("status", {}), ("check_run", {}), ("push", {}),
                             ("workflow_dispatch", {"ref": "evil"})]:
            with self.assertRaises(gate.Blocked):
                gate.event_numbers(None, {"repository": REPO, **event}, name)

    def test_native_codeql_completion_reconciles_open_master_prs(self):
        api = SyntheticAPI()
        event = {"repository": REPO, "action": "completed",
                 "workflow_run": copy.deepcopy(api.codeql_runs[0])}
        self.assertEqual(gate.event_numbers(api, event, "workflow_run"), [NUMBER])
        self.assertIn("/pulls?state=open&base=master", api.trace[0][0])
        for field, value in (("workflow_id", gate.CI_ID), ("path", "evil.yml"),
                             ("event", "push"), ("repository", {"id": 42}),
                             ("head_repository", {"id": 42})):
            changed = copy.deepcopy(event)
            changed["workflow_run"][field] = value
            with self.subTest(field=field), self.assertRaises(gate.Blocked):
                gate.event_numbers(api, changed, "workflow_run")
        event["action"] = "requested"
        with self.assertRaises(gate.Blocked):
            gate.event_numbers(api, event, "workflow_run")

    def test_ci_completion_requires_pinned_identity_and_lists_all_candidates(self):
        api = SyntheticAPI()
        event = {"repository": REPO, "action": "completed", "workflow_run": api.runs[0]}
        self.assertEqual(gate.event_numbers(api, event, "workflow_run"), [NUMBER])
        self.assertIn("/pulls?state=open&base=master", api.trace[0][0])
        for field, value in (("workflow_id", 42), ("path", "evil.yml"), ("event", "push")):
            changed = copy.deepcopy(event)
            changed["workflow_run"][field] = value
            with self.assertRaises(gate.Blocked):
                gate.event_numbers(api, changed, "workflow_run")

    def test_effective_rules_have_no_id_or_total_count_and_follow_pagination(self):
        api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
        first = {"ruleset_id": 1, "type": "required_status_checks"}
        last = SyntheticAPI().effective_rules[0]
        with patch.object(api, "request", side_effect=[
                ([first], {"Link": 'rel="next"'}), ([last], {})]) as request:
            self.assertEqual(api.pages(gate.PREFIX + "/rules/branches/master"), [first, last])
            self.assertTrue(request.call_args.args[0].endswith("page=2"))
        with patch.object(api, "request", side_effect=[
                ([last], {"Link": 'rel="next"'}), ([last], {})]):
            with self.assertRaisesRegex(gate.Blocked, "duplicate"):
                api.pages(gate.PREFIX + "/rules/branches/master")

    def test_redirects_rejected(self):
        with self.assertRaises(gate.Blocked):
            gate.NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.invalid")


class LogTransportTests(unittest.TestCase):
    def setUp(self):
        network = patch("socket.socket.connect", side_effect=AssertionError("offline test attempted network"))
        network.start()
        self.addCleanup(network.stop)

    def test_signed_storage_download_does_not_receive_token(self):
        api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
        location = "https://synthetic.blob.core.windows.net/logs/job?sig=synthetic"
        redirect = gate.urllib.error.HTTPError("https://api.github.com", 302, "", {"Location": location}, None)
        first = Mock()
        first.open.side_effect = redirect
        storage = Mock()
        storage.open.return_value = io.BytesIO(b"\xef\xbb\xbfsynthetic log")
        api.opener = storage
        with patch.object(gate.urllib.request, "build_opener", return_value=first):
            self.assertEqual(api.job_log(301), "synthetic log")
        initial = first.open.call_args.args[0]
        self.assertEqual(initial.full_url, f"{gate.API_ROOT}{gate.PREFIX}/actions/jobs/301/logs")
        self.assertEqual(initial.get_header("Authorization"), "Bearer SYNTHETIC-NOT-A-CREDENTIAL")
        download = storage.open.call_args.args[0]
        self.assertEqual(download.full_url, location)
        self.assertIsNone(download.get_header("Authorization"))
        self.assertEqual(download.header_items(), [])

    def test_foreign_storage_redirects_and_http_errors_are_blocked(self):
        for location in ("http://synthetic.blob.core.windows.net/log", "https://evil.invalid/log",
                         "https://synthetic.blob.core.windows.net.evil.invalid/log",
                         "https://user:pass@synthetic.blob.core.windows.net/log",
                         "https://synthetic.blob.core.windows.net:444/log", "//evil.invalid/log", ""):
            with self.subTest(location=location):
                api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
                storage = Mock()
                api.opener = storage
                first = Mock()
                first.open.side_effect = gate.urllib.error.HTTPError(
                    "https://api.github.com", 302, "", {"Location": location}, None)
                with patch.object(gate.urllib.request, "build_opener", return_value=first):
                    with self.assertRaises(gate.Blocked):
                        api.job_log(301)
                storage.open.assert_not_called()
        api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
        first = Mock()
        first.open.side_effect = gate.urllib.error.HTTPError("https://api.github.com", 403, "secret", {}, None)
        with patch.object(gate.urllib.request, "build_opener", return_value=first):
            with self.assertRaisesRegex(gate.Blocked, "^CI log unavailable$"):
                api.job_log(301)

    def test_logs_are_bounded_and_invalid_utf8_fails_closed(self):
        for body, message in ((b"x" * 5_000_001, "safety limit"), (b"\xff", "CI log unavailable")):
            api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
            first = Mock()
            first.open.return_value = io.BytesIO(body)
            with patch.object(gate.urllib.request, "build_opener", return_value=first):
                with self.assertRaisesRegex(gate.Blocked, message):
                    api.job_log(301)
        api = gate.API("SYNTHETIC-NOT-A-CREDENTIAL")
        for job_id in (True, 0, -1, "301"):
            with self.assertRaisesRegex(gate.Blocked, "invalid log job ID"):
                api.job_log(job_id)


class AttestationTests(unittest.TestCase):
    def test_runner_protection_visibility_uses_explicit_audit_and_public_checks(self):
        api = SyntheticAPI()
        original_get = api.get
        branch = {"protected": True, "protection": {"enabled": True,
                  "required_status_checks": {"enforcement_level": "everyone", "checks": [
                      {"context": name, "app_id": gate.ACTIONS_ID}
                      for name in gate.CI_JOBS | {gate.CONTEXT}]}}}
        def get(path):
            return copy.deepcopy(branch) if path.endswith("/branches/master") else original_get(path)
        with patch.object(api, "graphql", side_effect=gate.Blocked("GraphQL evidence unavailable")), \
             patch.object(api, "get", side_effect=get):
            gate.validate_protection(api)
            with patch.object(gate, "load_ruleset_attestation", return_value={}):
                with self.assertRaises(gate.Blocked):
                    gate.validate_protection(api)
            branch["protection"]["required_status_checks"]["enforcement_level"] = "non_admins"
            with self.assertRaises(gate.Blocked):
                gate.validate_protection(api)

    def test_redacted_bypass_requires_exact_trusted_attestation(self):
        api = SyntheticAPI()
        del api.ruleset["bypass_actors"]
        gate.validate_codeql_rule(api)
        with patch.object(gate, "load_ruleset_attestation", return_value={}):
            with self.assertRaises(gate.Blocked):
                gate.validate_codeql_rule(api)

    def test_attestation_is_pinned_to_all_normalized_policy_fields(self):
        original = gate.load_ruleset_attestation()
        for field in ("id", "target", "source_type", "source", "enforcement", "conditions", "rules"):
            with self.subTest(field=field):
                attestation = copy.deepcopy(original)
                attestation["policy"].pop(field)
                with patch.object(gate, "load_ruleset_attestation", return_value=attestation):
                    with self.assertRaises(gate.Blocked):
                        gate.validate_codeql_rule(SyntheticAPI())
        api = SyntheticAPI()
        api.ruleset["rules"].append({"type": "deletion"})
        with self.assertRaises(gate.Blocked):
            gate.validate_codeql_rule(api)

    def test_attestation_must_explicitly_audit_no_bypass(self):
        original = gate.load_ruleset_attestation()
        for field, value in (("schema_version", 2), ("operator_audited_no_bypass", False),
                             ("operator_audited_no_bypass", None), ("operator_audited_no_bypass", 1),
                             ("bypass_actors", None), ("bypass_actors", [{}])):
            with self.subTest(field=field, value=value):
                attestation = {**original, field: value}
                with patch.object(gate, "load_ruleset_attestation", return_value=attestation):
                    with self.assertRaises(gate.Blocked):
                        gate.validate_codeql_rule(SyntheticAPI())
        for field in ("operator_audited_no_bypass", "bypass_actors", "policy"):
            attestation = copy.deepcopy(original)
            del attestation[field]
            with patch.object(gate, "load_ruleset_attestation", return_value=attestation):
                with self.assertRaises(gate.Blocked):
                    gate.validate_codeql_rule(SyntheticAPI())

    def test_unavailable_or_malformed_attestation_fails_closed(self):
        for error in (FileNotFoundError(), PermissionError()):
            with patch.object(Path, "read_text", side_effect=error):
                with self.assertRaises(gate.Blocked):
                    gate.load_ruleset_attestation()
        for text in ('{', '{"policy":{},"policy":{}}', '{"policy":NaN}'):
            with patch.object(Path, "read_text", return_value=text):
                with self.assertRaises(gate.Blocked):
                    gate.load_ruleset_attestation()

    def test_redaction_does_not_skip_native_effective_rule_check(self):
        api = SyntheticAPI()
        del api.ruleset["bypass_actors"]
        api.effective_rules = []
        with self.assertRaisesRegex(gate.Blocked, "not effective on master"):
            gate.validate_codeql_rule(api)


class RecoveryAndMaintenanceTests(unittest.TestCase):
    def test_every_authenticated_wakeup_lists_all_open_master_prs(self):
        api = SyntheticAPI()
        events = [
            ("pull_request_target", {"action": "synchronize", "number": NUMBER}),
            ("issue_comment", {"action": "edited", "sender": BOT,
                "comment": {"user": BOT, "body": "never execute"},
                "issue": {"number": NUMBER, "pull_request": {}}}),
            ("workflow_run", {"action": "completed", "workflow_run": api.runs[0]}),
            ("workflow_run", {"action": "completed", "workflow_run": api.codeql_runs[0]}),
            ("workflow_dispatch", {"ref": "master"}),
            ("schedule", {"schedule": "17,47 * * * *"}),
        ]
        for name, event in events:
            with self.subTest(name=name), patch.dict(gate.os.environ, {
                    "GITHUB_REPOSITORY": gate.REPOSITORY, "GITHUB_REF": "refs/heads/master"}), \
                    patch.object(api, "pages", return_value=[{"number": NUMBER}, {"number": 100}]) as pages:
                self.assertEqual(gate.event_numbers(api, {"repository": REPO, **event}, name), [NUMBER, 100])
                pages.assert_called_once_with(gate.PREFIX + "/pulls?state=open&base=master")

    def test_schedule_accepts_runner_payload_without_repository(self):
        api = SyntheticAPI()
        with patch.dict(gate.os.environ, {"GITHUB_REPOSITORY": gate.REPOSITORY,
                                          "GITHUB_REF": "refs/heads/master"}):
            self.assertEqual(gate.event_numbers(api, {"schedule": "17,47 * * * *"}, "schedule"), [NUMBER])
            for event in ({}, {"schedule": "* * * * *"}):
                with self.assertRaises(gate.Blocked):
                    gate.event_numbers(api, event, "schedule")
        for field, value in (("GITHUB_REPOSITORY", "other/repo"), ("GITHUB_REF", "refs/heads/evil")):
            with patch.dict(gate.os.environ, {"GITHUB_REPOSITORY": gate.REPOSITORY,
                    "GITHUB_REF": "refs/heads/master", field: value}):
                with self.assertRaises(gate.Blocked):
                    gate.event_numbers(api, {"schedule": "17,47 * * * *"}, "schedule")

    def test_main_continues_all_candidates_after_first_blocked(self):
        event = {"repository": REPO, "ref": "master"}
        api = SyntheticAPI()
        with patch.dict(gate.os.environ, {"GITHUB_REPOSITORY": gate.REPOSITORY,
                "TRUSTED_BASE_SHA": BASE, "GITHUB_EVENT_PATH": "synthetic-event",
                "GITHUB_EVENT_NAME": "workflow_dispatch"}), \
                patch("builtins.open", return_value=io.StringIO(json.dumps(event))), \
                patch.object(gate, "API", return_value=api), \
                patch.object(api, "pages", return_value=[{"number": NUMBER}, {"number": 100}]), \
                patch.object(gate, "reconcile", side_effect=[False, True]) as reconcile:
            self.assertEqual(gate.main(), 1)
            self.assertEqual([c.args for c in reconcile.call_args_list],
                             [(api, NUMBER, BASE), (api, 100, BASE)])

    def test_protected_changes_never_grant_success_or_mutate_protection(self):
        api = SyntheticAPI()
        api.files[0]["filename"] = ".github/codeql-ruleset-attestation.json"
        with redirect_stdout(io.StringIO()):
            self.assertFalse(gate.reconcile(api, NUMBER, BASE))
        self.assertTrue(api.statuses)
        self.assertTrue(all(s["state"] == "failure" for s in api.statuses))
        self.assertEqual(api.merges, [])
        self.assertTrue(all(method == "GET" or "/statuses/" in path
                            for path, method, _ in api.trace))

    def test_missing_gate_during_operator_maintenance_blocks_automation(self):
        api = SyntheticAPI()
        api.protection["requiredStatusChecks"] = [c for c in api.protection["requiredStatusChecks"]
                                                  if c["context"] != gate.CONTEXT]
        with redirect_stdout(io.StringIO()):
            self.assertFalse(gate.reconcile(api, NUMBER, BASE))
        self.assertEqual(api.merges, [])
        self.assertTrue(all(s["state"] == "failure" for s in api.statuses))
        self.assertFalse(any(method in {"PUT", "PATCH", "DELETE"} for _, method, _ in api.trace))


class WorkflowBoundaryTests(unittest.TestCase):
    def test_privileged_workflow_runs_only_sparse_trusted_controller(self):
        workflow = (Path(__file__).parents[1] / ".github/workflows/codex-merge.yml").read_text()
        self.assertIn("workflows: [CI, CodeQL]", workflow)
        self.assertIn("security-events: read", workflow)
        self.assertIn("permissions: {}", workflow)
        self.assertIn("ref: refs/heads/master", workflow)
        self.assertIn('test "$(git rev-parse HEAD)" = "$TRUSTED_BASE_SHA"', workflow)
        self.assertIn("sparse-checkout: |\n            scripts/codex_merge_gate.py\n"
                      "            .github/codeql-ruleset-attestation.json", workflow)
        self.assertIn("schedule:\n    - cron: '" + gate.RECONCILE_SCHEDULE + "'", workflow)
        self.assertIn("timeout-minutes: 10", workflow)
        self.assertIn("    concurrency:\n      group: codex-merge-reconciliation\n"
                      "      cancel-in-progress: false", workflow)
        self.assertNotIn("\nconcurrency:", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("submodules: false", workflow)
        self.assertIn("lfs: false", workflow)
        self.assertIn("run: python3 -I scripts/codex_merge_gate.py", workflow)
        self.assertEqual(sum(line.lstrip().startswith(("uses:", "- uses:"))
                             for line in workflow.splitlines()), 1)
        self.assertIn("uses: " + gate.CHECKOUT_STEP[4:], workflow)
        for forbidden in ("github.event.pull_request.head", "github.event.comment.body",
                          "pip install", "download-artifact", "actions/cache", "pull-requests: write"):
            self.assertNotIn(forbidden, workflow)
        # Source-level tripwire complements behavioral API/log tests, not live proof.
        ci = (Path(__file__).parents[1] / ".github/workflows/ci.yml").read_text()
        self.assertEqual(ci.count("- uses: " + gate.CHECKOUT_STEP[4:]), 2)


if __name__ == "__main__":
    unittest.main()
