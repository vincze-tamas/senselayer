#!/usr/bin/env python3
"""Trusted-base, stdlib-only Codex gate. Never imports or executes PR contents."""

import json
import os
import re
import sys
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

REPOSITORY = "vincze-tamas/senselayer"
REPOSITORY_ID = 1231252759
DEFAULT_BRANCH = "master"
BOOTSTRAP_PRS = {2}
BOT_LOGIN = "chatgpt-codex-connector[bot]"
BOT_ID = 199175422
CI_ID = 442139703
CI_PATH = ".github/workflows/ci.yml"
CODEQL_ID = 442166573
CODEQL_PATH = "dynamic/github-code-scanning/codeql"
CODEQL_RULESET_ID = 28822084
ATTESTATION_PATH = Path(__file__).resolve().parents[1] / ".github/codeql-ruleset-attestation.json"
RECONCILE_SCHEDULE = "17,47 * * * *"
CHECKOUT_STEP = "Run actions/checkout@11d5960a326750d5838078e36cf38b85af677262"
ACTIONS_ID = 15368
CI_JOBS = {"Python tests", "Windows PowerShell parse"}
CONTEXT = "Codex merge gate"
API_ROOT = "https://api.github.com"
PREFIX = f"/repos/{REPOSITORY}"
MARKER = "codex-review-state:v1"


class Blocked(Exception):
    """A fixed, safe-to-log reason, never an API body or credential."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def integer(value):
    return type(value) is int and value > 0


def sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def strict_json(text):
    def invalid_constant(_):
        raise Blocked("non-JSON constant")
    try:
        return json.loads(text, object_pairs_hook=unique_object,
                          parse_constant=invalid_constant)
    except (ValueError, TypeError) as exc:
        raise Blocked("malformed JSON") from exc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Blocked("API redirect rejected")


class API:
    def __init__(self, token):
        require(bool(token), "missing GitHub token")
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, path, method="GET", data=None):
        require(path.startswith((PREFIX + "/", "/graphql")) and
                not path.startswith("//"), "unexpected API path")
        request = urllib.request.Request(
            API_ROOT + path, method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization": f"Bearer {self.token}",
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "senselayer-codex-merge-gate"})
        try:
            with self.opener.open(request, timeout=30) as response:
                return strict_json(response.read().decode()), response.headers
        except (urllib.error.URLError, OSError, UnicodeError) as exc:
            # Never log HTTP bodies, request headers, or the exception text.
            raise Blocked("GitHub API unavailable or permission denied") from exc

    def get(self, path):
        return self.request(path)[0]

    def graphql(self, query, variables=None):
        result = self.request("/graphql", "POST", {
            "query": query, "variables": variables or {}})[0]
        require(isinstance(result, dict) and not result.get("errors") and
                isinstance(result.get("data"), dict), "GraphQL evidence unavailable")
        return result["data"]

    def job_log(self, job_id):
        """Read only logs; signed storage download never receives our token."""
        require(integer(job_id), "invalid log job ID")
        class StopRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        request = urllib.request.Request(
            f"{API_ROOT}{PREFIX}/actions/jobs/{job_id}/logs",
            headers={"Authorization": f"Bearer {self.token}",
                     "X-GitHub-Api-Version": "2022-11-28"})
        def read(response):
            data = response.read(5_000_001)
            require(len(data) <= 5_000_000, "CI log exceeds safety limit")
            return data.decode("utf-8-sig")
        try:
            try:
                with urllib.request.build_opener(StopRedirect()).open(request, timeout=30) as response:
                    return read(response)
            except urllib.error.HTTPError as exc:
                require(exc.code == 302, "CI log unavailable")
                location = exc.headers.get("Location", "")
                parsed = urllib.parse.urlsplit(location)
                require(parsed.scheme == "https" and parsed.hostname is not None and
                        parsed.hostname.endswith(".blob.core.windows.net") and
                        parsed.port in (None, 443) and not parsed.username and not parsed.password,
                        "unexpected CI log storage origin")
                # A second redirect is refused. No Authorization header is sent.
                with self.opener.open(urllib.request.Request(location), timeout=30) as response:
                    return read(response)
        except (urllib.error.URLError, OSError, UnicodeError) as exc:
            raise Blocked("CI log unavailable") from exc

    def pages(self, path, key=None):
        """Follow pagination without trusting server-supplied URLs with our token."""
        rows = []
        expected = None
        seen = set()
        for page in range(1, 101):
            separator = "&" if "?" in path else "?"
            data, headers = self.request(f"{path}{separator}per_page=100&page={page}")
            batch = data if key is None else data.get(key)
            require(isinstance(batch, list), "invalid paginated response")
            if key is not None:
                total = data.get("total_count")
                require(type(total) is int and total >= 0, "missing pagination total")
                require(expected is None or total == expected, "pagination changed")
                expected = total
            for row in batch:
                identity = row.get("id", row.get("filename"))
                if identity is None and "ruleset_id" in row:
                    identity = (row["ruleset_id"], row.get("type"))
                require(identity is not None and identity not in seen,
                        "duplicate or incomplete pagination")
                seen.add(identity)
            rows.extend(batch)
            more = 'rel="next"' in headers.get("Link", "")
            if not more:
                require(expected is None or len(rows) == expected, "truncated pagination")
                return rows
            require(len(batch) > 0, "empty pagination page")
        raise Blocked("pagination safety limit exceeded")


def bot(user):
    return (isinstance(user, dict) and user.get("login") == BOT_LOGIN and
            type(user.get("id")) is int and user["id"] == BOT_ID and
            user.get("type") == "Bot")


def same_repo(repo):
    return isinstance(repo, dict) and repo.get("id") == REPOSITORY_ID


def validate_pr(pr, number, trusted_sha):
    require(integer(number) and number not in BOOTSTRAP_PRS,
            "bootstrap PR requires operator-reviewed manual merge")
    require(pr.get("number") == number and pr.get("state") == "open" and
            pr.get("draft") is False, "PR is closed, draft, or invalid")
    head, base = pr["head"], pr["base"]
    require(same_repo(head.get("repo")) and same_repo(base.get("repo")),
            "forks are manual-only")
    require(base.get("ref") == DEFAULT_BRANCH and head.get("ref") != DEFAULT_BRANCH,
            "only PRs into master are eligible")
    require(sha(head.get("sha")) and sha(base.get("sha")) and
            base["sha"] == trusted_sha, "stale or invalid trusted base")
    return head["sha"]


def protected_path(path):
    require(isinstance(path, str) and path and not path.startswith("/") and
            "\\" not in path and all(p not in {"", ".", ".."} for p in path.split("/")),
            "invalid changed path")
    path = path.casefold()
    name = path.rsplit("/", 1)[-1]
    return (path.startswith((".github/", "scripts/", "deploy/", "docs/", ".git")) or
            name.startswith("requirements") or
            name in {"config.json", "agents.md", "claude.md", "readme.md", "codeowners",
                     "pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "pytest.ini",
                     "pipfile", "pipfile.lock", "uv.lock", "poetry.lock"} or
            any(word in path for word in ("security", "threat", "automation", "policy",
                                           "codex", "merge_gate")))


def validate_files(pr, files):
    count = pr.get("changed_files")
    require(type(count) is int and 0 < count <= 3000 and len(files) == count,
            "missing, empty, or truncated changed files")
    require(len({item["filename"] for item in files}) == count,
            "duplicate changed files")
    for item in files:
        for path in (item["filename"], item.get("previous_filename")):
            if path is not None:
                require(not protected_path(path), "protected paths require manual policy review")


def validate_codex(comments, head):
    official = [c for c in comments if bot(c.get("user")) and
                "codex-review-state:" in c.get("body", "")]
    require(len(official) == 1, "missing or ambiguous official Codex state")
    body = official[0]["body"]
    require(body.count("codex-review-state:") == 1, "duplicate Codex metadata")
    matches = re.findall(r"<!-- codex-review-state:v1\s+(.+?)\s*-->", body, re.DOTALL)
    require(len(matches) == 1, "malformed Codex metadata")
    state = strict_json(matches[0])
    require(isinstance(state, dict), "invalid Codex state")
    review = state.get("code_review")
    require(isinstance(review, dict) and review.get("commit_sha") == head and
            review.get("status") == "completed" and
            review.get("has_any_findings") is False and
            review.get("has_unresolved_findings") is False,
            "exact-head Codex code review must explicitly report no findings")
    # Codex SECURITY is advisory, never interpreted as an approval. Native
    # CodeQL rules enforce security separately; null security flags are normal.
    return official[0]


def validate_comment_integrity(api, comment):
    # REST user is the original author, even after another writer edits a comment.
    # Authenticate the latest editor as well and require a matching body snapshot.
    require(isinstance(comment.get("node_id"), str), "missing Codex comment node")
    node = api.graphql('''query($id:ID!) { node(id:$id) { ... on IssueComment {
      id body lastEditedAt
      author { __typename login ... on Bot { databaseId } }
      editor { __typename login ... on Bot { databaseId } }
    } } }''', {"id": comment["node_id"]})["node"]
    def trusted_actor(actor):
        # GitHub GraphQL Bot.login omits the REST '[bot]' suffix (observed live).
        return (isinstance(actor, dict) and actor.get("__typename") == "Bot" and
                actor.get("login") == "chatgpt-codex-connector" and
                actor.get("databaseId") == BOT_ID)
    require(isinstance(node, dict) and node.get("id") == comment["node_id"] and
            node.get("body") == comment["body"] and trusted_actor(node.get("author")) and
            "lastEditedAt" in node and
            ((node["lastEditedAt"] is None and node.get("editor") is None) or
             (isinstance(node["lastEditedAt"], str) and trusted_actor(node.get("editor")))),
            "Codex comment was changed or edited by an untrusted actor")


def pr_binding(bindings, number, head, base):
    return (isinstance(bindings, list) and len(bindings) == 1 and
            bindings[0].get("number") == number and
            bindings[0].get("head", {}).get("sha") == head and
            same_repo(bindings[0].get("head", {}).get("repo")) and
            bindings[0].get("base", {}).get("sha") == base and
            bindings[0].get("base", {}).get("ref") == DEFAULT_BRANCH and
            same_repo(bindings[0].get("base", {}).get("repo")))


def tested_merge_sha(api, jobs, number, head, base):
    """Use checkout's pre-PR-execution logs, not today's mutable merge ref."""
    tested = set()
    for job in jobs:
        steps = job.get("steps", [])
        require(len(steps) >= 2 and steps[1].get("name") == CHECKOUT_STEP and
                steps[1].get("conclusion") == "success", "unexpected CI checkout step")
        # The first Run group must be the pinned checkout; stop before the next
        # action/shell step. Later PR-controlled test output cannot supply a SHA.
        text = re.sub(r"(?m)^\ufeff?\d{4}-\d\d-\d\dT[0-9:.]+Z ", "",
                      api.job_log(job["id"]).replace("\r\n", "\n"))
        groups = re.split(r"(?m)^##\[group\]Run ", text)
        require(len(groups) >= 2 and groups[1].startswith(CHECKOUT_STEP[4:] + "\n"),
                "missing trusted checkout log")
        matches = re.findall(r'(?m)^\[command\](?:/usr/bin/git|"C:\\Program Files\\Git\\bin\\git.exe") '
                             r'log -1 --format=%H\n([0-9a-f]{40})\r?$', groups[1])
        require(len(matches) == 1, "missing or ambiguous tested checkout SHA")
        tested.add(matches[0])
    require(len(tested) == 1, "CI jobs tested different commits")
    commit_sha = tested.pop()
    commit = api.get(f"{PREFIX}/git/commits/{commit_sha}")
    require(commit.get("sha") == commit_sha and
            [p.get("sha") for p in commit.get("parents", [])] == [base, head],
            "CI checkout is not the exact base/head merge")
    return commit_sha


def validate_ci(api, number, head, base):
    workflow = api.get(f"{PREFIX}/actions/workflows/{CI_ID}")
    require(workflow.get("id") == CI_ID and workflow.get("path") == CI_PATH and
            workflow.get("name") == "CI" and workflow.get("state") == "active",
            "unexpected CI workflow identity")
    runs = api.pages(f"{PREFIX}/actions/workflows/{CI_ID}/runs?event=pull_request&head_sha={head}",
                     "workflow_runs")
    require(bool(runs), "missing CI run")
    # The newest run wins; an older successful run must not mask a pending rerun.
    run = max(runs, key=lambda row: row["id"])
    require(run.get("workflow_id") == CI_ID and run.get("path") == CI_PATH and
            run.get("event") == "pull_request" and run.get("head_sha") == head and
            same_repo(run.get("repository")) and same_repo(run.get("head_repository")) and
            pr_binding(run.get("pull_requests"), number, head, base) and
            run.get("status") == "completed" and run.get("conclusion") == "success",
            "CI identity, PR binding, freshness, or result mismatch")
    require(integer(run.get("id")) and integer(run.get("run_attempt")) and
            integer(run.get("check_suite_id")), "invalid CI identifiers")
    jobs = api.pages(f"{PREFIX}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", "jobs")
    require(len(jobs) == len(CI_JOBS) and {j.get("name") for j in jobs} == CI_JOBS,
            "missing or ambiguous CI jobs")
    for job in jobs:
        require(integer(job.get("id")) and job.get("run_id") == run["id"] and
                job.get("run_attempt") == run["run_attempt"] and job.get("head_sha") == head and
                job.get("status") == "completed" and job.get("conclusion") == "success",
                "CI job is not exact-head success")
        # Construct our own URL: never follow a check_run_url supplied by data.
        check = api.get(f"{PREFIX}/check-runs/{job['id']}")
        require(check.get("id") == job["id"] and check.get("name") == job["name"] and
                check.get("app", {}).get("id") == ACTIONS_ID and
                check.get("app", {}).get("slug") == "github-actions" and
                check.get("check_suite", {}).get("id") == run["check_suite_id"] and
                check.get("head_sha") == head and check.get("status") == "completed" and
                check.get("conclusion") == "success" and
                pr_binding(check.get("pull_requests"), number, head, base),
                "untrusted or mismatched CI check")
    return run["id"], run["run_attempt"], tested_merge_sha(api, jobs, number, head, base)


def codeql_rule(rule):
    return (rule.get("type") == "code_scanning" and
            rule.get("parameters", {}).get("code_scanning_tools") == [{
                "tool": "CodeQL", "security_alerts_threshold": "medium_or_higher",
                "alerts_threshold": "errors"}])


def load_ruleset_attestation():
    # This file comes from the same immutable trusted-master checkout as this
    # script. Never fetch it from the PR, an artifact, or an event-supplied path.
    try:
        return strict_json(ATTESTATION_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        raise Blocked("trusted ruleset attestation unavailable") from exc


def validate_codeql_rule(api):
    # GITHUB_TOKEN cannot inspect hidden bypass actors. An explicit operator
    # audit is the trust root for that one field, NOT an absent-to-empty default.
    attestation = load_ruleset_attestation()
    require(isinstance(attestation, dict) and
            type(attestation.get("schema_version")) is int and attestation["schema_version"] == 1 and
            attestation.get("operator_audited_no_bypass") is True and
            attestation.get("bypass_actors") == [] and isinstance(attestation.get("policy"), dict),
            "explicit trusted no-bypass administrative attestation required")
    ruleset = api.get(f"{PREFIX}/rulesets/{CODEQL_RULESET_ID}")
    fields = ("id", "target", "source_type", "source", "enforcement", "conditions", "rules")
    require(all(key in ruleset for key in fields), "incomplete CodeQL ruleset policy")
    # Normalize away only response metadata (URLs, name, timestamps). Pin ALL
    # enforcement fields and the entire rule list, not just a qualifying subset.
    policy = {key: ruleset[key] for key in fields}
    require(policy == attestation["policy"], "CodeQL ruleset differs from audited policy")
    if "bypass_actors" in ruleset:
        require(ruleset["bypass_actors"] == [], "active exact-master CodeQL ruleset without bypass is required")
    require(ruleset.get("id") == CODEQL_RULESET_ID and ruleset.get("target") == "branch" and
            ruleset.get("source_type") == "Repository" and ruleset.get("source") == REPOSITORY and
            ruleset.get("enforcement") == "active" and
            ruleset.get("conditions") == {"ref_name": {
                "include": ["refs/heads/master"], "exclude": []}} and
            any(codeql_rule(r) for r in ruleset.get("rules", [])),
            "active exact-master CodeQL ruleset without bypass is required")
    # This endpoint has no total_count; follow every page through API.pages.
    effective = api.pages(f"{PREFIX}/rules/branches/master")
    require(any(r.get("ruleset_id") == CODEQL_RULESET_ID and
                r.get("ruleset_source_type") == "Repository" and
                r.get("ruleset_source") == REPOSITORY and codeql_rule(r) for r in effective),
            "native CodeQL rule is not effective on master")


def validate_codeql(api, number, head, base, tested_sha):
    workflow = api.get(f"{PREFIX}/actions/workflows/{CODEQL_ID}")
    require(workflow.get("id") == CODEQL_ID and workflow.get("path") == CODEQL_PATH and
            workflow.get("name") == "CodeQL" and workflow.get("state") == "active",
            "unexpected native CodeQL workflow identity")
    candidates = {head, tested_sha}
    runs = {}
    for commit in sorted(candidates):
        for run in api.pages(f"{PREFIX}/actions/workflows/{CODEQL_ID}/runs?head_sha={commit}",
                             "workflow_runs"):
            runs[run["id"]] = run
    require(bool(runs), "missing candidate CodeQL run")
    run = runs[max(runs)]
    require(run.get("workflow_id") == CODEQL_ID and run.get("path") == CODEQL_PATH and
            run.get("event") in {"dynamic", "pull_request"} and
            run.get("head_sha") in candidates and same_repo(run.get("repository")) and
            same_repo(run.get("head_repository")) and
            (run.get("pull_requests") == [] or
             pr_binding(run.get("pull_requests"), number, head, base)) and
            run.get("status") == "completed" and run.get("conclusion") == "success" and
            integer(run.get("id")) and integer(run.get("run_attempt")) and
            integer(run.get("check_suite_id")), "CodeQL run provenance or result mismatch")
    jobs = api.pages(f"{PREFIX}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", "jobs")
    analyses_jobs = [j for j in jobs if j.get("name") == "Analyze (python)"]
    require(len(analyses_jobs) == 1, "missing or ambiguous Python CodeQL job")
    job = analyses_jobs[0]
    require(integer(job.get("id")) and job.get("run_id") == run["id"] and
            job.get("run_attempt") == run["run_attempt"] and job.get("head_sha") == run["head_sha"] and
            job.get("status") == "completed" and job.get("conclusion") == "success",
            "Python CodeQL job did not succeed")
    check = api.get(f"{PREFIX}/check-runs/{job['id']}")
    require(check.get("id") == job["id"] and check.get("name") == "Analyze (python)" and
            check.get("app", {}).get("id") == ACTIONS_ID and
            check.get("app", {}).get("slug") == "github-actions" and
            check.get("check_suite", {}).get("id") == run["check_suite_id"] and
            check.get("head_sha") == run["head_sha"] and check.get("status") == "completed" and
            check.get("conclusion") == "success" and
            (check.get("pull_requests") == [] or
             pr_binding(check.get("pull_requests"), number, head, base)),
            "untrusted CodeQL check")
    refs = {f"refs/pull/{number}/head", f"refs/pull/{number}/merge"}
    analyses = []
    for ref in sorted(refs):
        analyses.extend(api.pages(f"{PREFIX}/code-scanning/analyses?" + urllib.parse.urlencode({
            "ref": ref, "tool_name": "CodeQL"})))
    matching = [a for a in analyses if a.get("category") == "/language:python"]
    require(bool(matching), "missing Python CodeQL PR analysis")
    analysis = max(matching, key=lambda a: a["id"])
    require(integer(analysis.get("id")) and analysis.get("ref") in refs and
            analysis.get("commit_sha") in candidates and
            analysis.get("tool", {}).get("name") == "CodeQL" and
            analysis.get("analysis_key") in {CODEQL_PATH + ":analyze", CODEQL_PATH + ":upload"} and
            analysis.get("error") == "" and analysis.get("warning") == "" and
            integer(analysis.get("rules_count")), "stale, failed, or foreign CodeQL analysis")
    # Bind upload to the latest attempt, not an earlier scan of the same SHA.
    from datetime import datetime
    def timestamp(value):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        require(parsed.tzinfo is not None, "missing CodeQL timestamp timezone")
        return parsed
    require(timestamp(run["run_started_at"]) <= timestamp(analysis["created_at"]) <=
            timestamp(run["updated_at"]), "CodeQL analysis predates latest run attempt")
    # results_count is NOT a clean/security verdict. GitHub's native code_scanning
    # rule enforces qualifying NEW alerts at the merge endpoint, without bypass.
    return run["id"], run["run_attempt"], analysis["id"], analysis["commit_sha"]


def validate_protection(api):
    # GraphQL exposes the effective classic rule without an Administration token.
    try:
        data = api.graphql('''query { repository(owner:"vincze-tamas",name:"senselayer") {
          ref(qualifiedName:"refs/heads/master") { branchProtectionRule {
            isAdminEnforced requiresStatusChecks requiresStrictStatusChecks
            requiredStatusChecks { context app { databaseId slug } }
          } }
        } }''')
        rule = data["repository"]["ref"]["branchProtectionRule"]
    except Blocked:
        # Installation tokens may not see administrative GraphQL fields. Strict
        # mode is audited by the administrator; public REST still authenticates
        # admin enforcement and every required check on each merge attempt.
        audit = load_ruleset_attestation()
        require(audit.get("operator_audited_strict_admin_protection") is True,
                "strict/admin protection requires trusted administrative audit")
        branch = api.get(f"{PREFIX}/branches/master")
        protection = branch.get("protection", {})
        checks = protection.get("required_status_checks", {})
        require(branch.get("protected") is True and protection.get("enabled") is True and
                checks.get("enforcement_level") == "everyone",
                "public branch protection must enforce administrators")
        rule = {"isAdminEnforced": True, "requiresStatusChecks": True,
                "requiresStrictStatusChecks": True,
                "requiredStatusChecks": [
                    {"context": c.get("context"), "app": {
                        "databaseId": c.get("app_id"), "slug": "github-actions"
                        if c.get("app_id") == ACTIONS_ID else "unknown"}}
                    for c in checks.get("checks", [])]}
    require(isinstance(rule, dict) and rule.get("isAdminEnforced") is True and
            rule.get("requiresStatusChecks") is True and
            rule.get("requiresStrictStatusChecks") is True,
            "master must enforce admin protection and strict required checks")
    required = {check["context"] for check in rule["requiredStatusChecks"]}
    require(CI_JOBS | {CONTEXT} <= required, "master is missing exact required checks")
    for check in rule["requiredStatusChecks"]:
        if check["context"] in CI_JOBS | {CONTEXT}:
            require(check.get("app", {}).get("databaseId") == ACTIONS_ID and
                    check["app"].get("slug") == "github-actions",
                    "required checks must be bound to GitHub Actions")
    validate_codeql_rule(api)


def validate_reviews(api, number):
    reviews = api.pages(f"{PREFIX}/pulls/{number}/reviews")
    # Conservative: an undismissed CHANGES_REQUESTED blocks even if superseded.
    require(not any(r.get("state") == "CHANGES_REQUESTED" for r in reviews),
            "changes requested require resolution or dismissal")
    cursor = None
    seen = set()
    for _ in range(100):
        data = api.graphql('''query($number:Int!, $cursor:String) {
          repository(owner:"vincze-tamas",name:"senselayer") {
            pullRequest(number:$number) {
              reviewThreads(first:100,after:$cursor) {
                nodes { isResolved }
                pageInfo { hasNextPage endCursor }
              }
            }
          }
        }''', {"number": number, "cursor": cursor})
        threads = data["repository"]["pullRequest"]["reviewThreads"]
        require(all(t.get("isResolved") is True for t in threads["nodes"]),
                "unresolved review threads")
        info = threads["pageInfo"]
        if info.get("hasNextPage") is False:
            return
        require(info.get("hasNextPage") is True and isinstance(info.get("endCursor"), str) and
                info["endCursor"] and info["endCursor"] not in seen, "truncated review threads")
        cursor = info["endCursor"]
        seen.add(cursor)
    raise Blocked("review thread pagination limit exceeded")


def default_sha(api):
    ref = api.get(f"{PREFIX}/git/ref/heads/{DEFAULT_BRANCH}")
    require(ref.get("ref") == "refs/heads/master" and
            ref.get("object", {}).get("type") == "commit" and
            sha(ref["object"].get("sha")), "invalid default ref")
    return ref["object"]["sha"]


def status(api, head, state, reason):
    require(sha(head), "invalid status SHA")
    created = api.request(f"{PREFIX}/statuses/{head}", "POST", {
        "state": state, "context": CONTEXT, "description": reason[:140]})[0]
    require(integer(created.get("id")), "status publication not acknowledged")
    # Read back the exact status, rather than treating a POST as proof.
    statuses = api.pages(f"{PREFIX}/commits/{head}/statuses")
    relevant = [row for row in statuses if row.get("context") == CONTEXT]
    require(bool(relevant) and relevant[0].get("id") == created["id"] and
            relevant[0].get("state") == state, "status readback mismatch")


def reconcile(api, number, trusted_sha):
    head = None
    try:
        pr = api.get(f"{PREFIX}/pulls/{number}")
        candidate = pr.get("head", {}).get("sha")
        if sha(candidate):
            head = candidate
            status(api, head, "failure", "Reconciliation in progress; not yet eligible")
        head = validate_pr(pr, number, trusted_sha)
        require(default_sha(api) == trusted_sha, "trusted policy changed; rerun on latest master")
        validate_files(pr, api.pages(f"{PREFIX}/pulls/{number}/files"))
        official = validate_codex(api.pages(f"{PREFIX}/issues/{number}/comments"), head)
        validate_comment_integrity(api, official)
        evidence = validate_ci(api, number, head, trusted_sha)
        security = validate_codeql(api, number, head, trusted_sha, evidence[2])
        validate_reviews(api, number)
        validate_protection(api)
        comparison = api.get(f"{PREFIX}/compare/{trusted_sha}...{head}")
        require(comparison.get("merge_base_commit", {}).get("sha") == trusted_sha and
                comparison.get("status") == "ahead", "head must contain current master")
        # Refresh mutable review/CI evidence before granting a successful status.
        official = validate_codex(api.pages(f"{PREFIX}/issues/{number}/comments"), head)
        validate_comment_integrity(api, official)
        validate_reviews(api, number)
        require(validate_ci(api, number, head, trusted_sha) == evidence, "CI rerun changed")
        require(validate_codeql(api, number, head, trusted_sha, evidence[2]) == security,
                "CodeQL evidence changed")
        validate_protection(api)
        fresh = api.get(f"{PREFIX}/pulls/{number}")
        require(validate_pr(fresh, number, trusted_sha) == head and
                fresh.get("mergeable") is True and default_sha(api) == trusted_sha,
                "PR head/base changed or mergeability unknown")
        status(api, head, "success", "Codex CODE + CI/CodeQL authenticated; native security rule enforced")
        # Last reads immediately before PUT. SHA pins head; strict, enforced
        # branch protection guards a base update between these reads and merge.
        validate_protection(api)
        fresh = api.get(f"{PREFIX}/pulls/{number}")
        require(validate_pr(fresh, number, trusted_sha) == head and
                fresh.get("mergeable") is True and default_sha(api) == trusted_sha,
                "PR changed before merge")
        merged = api.request(f"{PREFIX}/pulls/{number}/merge", "PUT", {
            "sha": head, "merge_method": "squash"})[0]
        require(merged.get("merged") is True and sha(merged.get("sha")), "merge rejected")
        final = api.get(f"{PREFIX}/pulls/{number}")
        require(final.get("merged") is True and final.get("head", {}).get("sha") == head and
                final.get("merge_commit_sha") == merged["sha"], "merge readback mismatch")
        print(f"PR #{number}: merged verified head {head}")
        return True
    except (Blocked, KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        reason = str(exc) if isinstance(exc, Blocked) else "unexpected evidence schema"
        if head:
            try:
                status(api, head, "failure", reason)
            except (Blocked, KeyError, TypeError, ValueError, AttributeError, IndexError):
                print(f"PR #{number}: failure status unavailable; merge not authorized")
        print(f"PR #{number}: BLOCKED: {reason}")
        return False


def event_numbers(api, event, name):
    if name == "schedule":
        # Scheduled payloads need not carry a webhook repository object. These
        # are trusted runner variables, never values from PR code or comments.
        require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY and
                os.environ.get("GITHUB_REF") == "refs/heads/master" and
                event.get("schedule") == RECONCILE_SCHEDULE, "untrusted scheduled trigger")
    else:
        require(event.get("repository", {}).get("full_name") == REPOSITORY and
                same_repo(event.get("repository")), "wrong event repository")
    if name == "pull_request_target":
        require(event.get("action") in {"opened", "synchronize", "reopened", "ready_for_review"},
                "unsupported pull request action")
        require(integer(event.get("number")), "invalid PR number")
    elif name == "issue_comment":
        require(event.get("action") in {"created", "edited"} and bot(event.get("sender")) and
                bot(event.get("comment", {}).get("user")), "untrusted comment actor")
        require("pull_request" in event.get("issue", {}), "comment is not on a PR")
        require(integer(event["issue"].get("number")), "invalid PR number")
    elif name == "workflow_run":
        run = event["workflow_run"]
        ci = (run.get("workflow_id") == CI_ID and run.get("path") == CI_PATH and
              run.get("event") == "pull_request")
        codeql = (run.get("workflow_id") == CODEQL_ID and run.get("path") == CODEQL_PATH and
                  run.get("event") in {"dynamic", "pull_request"})
        require(event.get("action") == "completed" and (ci or codeql) and
                same_repo(run.get("repository")) and same_repo(run.get("head_repository")),
                "untrusted workflow trigger")
    elif name == "workflow_dispatch":
        require(event.get("ref") in {"master", "refs/heads/master"}, "dispatch must use master")
    elif name != "schedule":
        raise Blocked("unsupported event")
    # Every authenticated event is a wakeup for ALL candidates. Concurrency may
    # replace pending wakeups; no surviving run depends on the lost event's PR.
    numbers = [pr["number"] for pr in api.pages(f"{PREFIX}/pulls?state=open&base=master")]
    require(all(integer(n) for n in numbers), "invalid PR number")
    return sorted(set(numbers))


def main():
    try:
        require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY, "wrong runner repository")
        trusted = os.environ.get("TRUSTED_BASE_SHA")
        require(sha(trusted), "missing exact trusted checkout SHA")
        api = API(os.environ.get("GITHUB_TOKEN"))
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
            event = strict_json(handle.read())
        numbers = event_numbers(api, event, os.environ.get("GITHUB_EVENT_NAME"))
        results = [reconcile(api, number, trusted) for number in numbers]
        return 0 if all(results) else 1
    except (Blocked, KeyError, TypeError, ValueError, OSError):
        print("BLOCKED: event, environment, or GitHub evidence unavailable")
        return 1


if __name__ == "__main__":
    sys.exit(main())
