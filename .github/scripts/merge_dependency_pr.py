"""Wait for checks on the expected PR commit, then request protected auto-merge.

Wait polls with a read-only token and reports whether the expected head is
ready, merged, or superseded. Merge rechecks readiness without polling and
uses a short-lived app token to request a protected merge for that same head.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from urllib.parse import quote, urlencode

REQUIRED_CHECKS = {"test-template", "dependency-tests"}
VALIDATION_WORKFLOWS = ("test-template.yaml", "dependency-tests.yaml")
CHECK_START_TIMEOUT = 300
CHECK_POLL_INTERVAL = 30
HEAD_GRACE_PERIOD = 30
HEAD_POLL_INTERVAL = 2
GITHUB_CALL_TIMEOUT = 15
# Keep unrelated merge failures visible even if the branch changed afterward.
MERGE_HEAD_MISMATCH_ERRORS = {
    "GraphQL: Head branch was modified. Review and try the merge again. "
    f"({mutation})"
    for mutation in ("mergePullRequest", "enablePullRequestAutoMerge")
}


def checks_passed(checks, required):
    names = set()
    pending = False
    for check in checks:
        name = check.get("name", check.get("context"))
        names.add(name)
        if "conclusion" in check:
            if check["status"] != "COMPLETED":
                pending = True
                continue
            state = check["conclusion"]
        else:
            state = check["state"]
            if state in ("PENDING", "EXPECTED"):
                pending = True
                continue
        if state != "SUCCESS":
            raise RuntimeError(f"PR check {name!r} ended with {state!r}")
    return not pending and required <= names


def remaining_time(deadline, number):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError(f"Timed out waiting for PR #{number} checks")
    return remaining


def read_github(args, number, deadline):
    timeout = GITHUB_CALL_TIMEOUT
    if deadline is not None:
        timeout = min(timeout, remaining_time(deadline, number))
    try:
        result = subprocess.run(
            ["gh", *args], check=True, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.CalledProcessError as error:
        if error.stderr:
            error.add_note(error.stderr.strip())
        raise
    if deadline is not None:
        remaining_time(deadline, number)
    return json.loads(result.stdout)


def read_pr(repository, number, sha, branch, deadline=None):
    pr = read_github(
        [
            "pr",
            "view",
            number,
            "--repo",
            repository,
            "--json",
            "number,headRepository,headRefName,headRefOid,state,statusCheckRollup",
        ],
        number,
        deadline,
    )
    head_repository = (pr.get("headRepository") or {}).get("nameWithOwner", "")
    head_branch = pr.get("headRefName")
    observed = pr.get("headRefOid")
    if (
        str(pr.get("number")) != number
        or head_repository.casefold() != repository.casefold()
        or head_branch != branch
        or not observed
    ):
        raise RuntimeError(
            f"Unexpected identity for PR #{number} at {sha} on {repository}:{branch}. "
            f"GitHub returned PR #{pr.get('number')} at {observed} "
            f"on {head_repository}:{head_branch}"
        )
    if pr.get("state") != "OPEN" and not (
        pr.get("state") == "MERGED" and observed == sha
    ):
        raise RuntimeError(
            f"PR #{number} is {pr.get('state')} "
            f"(expected head {sha}, observed {observed})"
        )
    return pr


def pr_status(pr, sha):
    """Check the head before considering its rollup."""
    if pr["state"] == "MERGED":
        return "merged"
    if pr["headRefOid"] != sha:
        return "head_mismatch"
    if checks_passed(pr["statusCheckRollup"], REQUIRED_CHECKS):
        return "ready"
    return "pending"


def confirm_open_head(repository, number, sha, branch, deadline=None):
    ref_name = f"refs/heads/{branch}"
    ref = read_github(
        ["api", f"repos/{repository}/git/ref/heads/{quote(branch)}"], number, deadline
    )
    ref_sha = (ref.get("object") or {}).get("sha")
    if ref.get("ref") != ref_name or not ref_sha:
        raise RuntimeError(f"Invalid Git ref for PR #{number} at {sha} on {ref_name}")
    pr = read_pr(repository, number, sha, branch, deadline)
    observed = pr["headRefOid"]
    if pr["state"] == "OPEN" and ref_sha == sha and observed != sha:
        raise RuntimeError(
            f"GitHub has not synchronized PR #{number}. {ref_name} points to "
            f"the expected commit {sha}, but the PR still reports {observed}. "
            "Rerun the nightly dependency update."
        )
    if pr["state"] != "OPEN" or observed != ref_sha:
        raise RuntimeError(
            f"Could not reconcile PR #{number} (expected {sha}). "
            f"{ref_name} points to {ref_sha}, PR is {pr['state']} at {observed}"
        )
    return pr


def verify_validation_started(repository, number, sha, branch, deadline):
    query = urlencode({"head_sha": sha, "branch": branch, "per_page": 1})
    missing = []
    for workflow in VALIDATION_WORKFLOWS:
        result = read_github(
            ["api", f"repos/{repository}/actions/workflows/{workflow}/runs?{query}"],
            number,
            deadline,
        )
        if not result["workflow_runs"]:
            missing.append(workflow)
    if missing:
        raise TimeoutError(
            f"GitHub did not start validation for PR #{number} at {sha} on {branch} "
            f"within {CHECK_START_TIMEOUT} seconds. Missing workflow runs for "
            f"{', '.join(missing)}. Rerun the nightly dependency update."
        )


def superseded(number, sha, observed):
    print(
        f"::warning::PR #{number} update {sha} was superseded by {observed}. "
        "Skipping the merge request for this update.",
        flush=True,
    )
    return "superseded"


def wait_for_checks(repository, number, sha, branch, timeout=5400):
    started_at = time.monotonic()
    deadline = started_at + timeout
    startup_deadline = started_at + CHECK_START_TIMEOUT
    grace_deadline = None
    while True:
        pr = read_pr(repository, number, sha, branch, deadline)
        status = pr_status(pr, sha)
        if status == "head_mismatch":
            now = time.monotonic()
            if grace_deadline is None:
                grace_deadline = now + HEAD_GRACE_PERIOD
                print(
                    f"PR #{number} has head {pr['headRefOid']}, expected {sha}. "
                    f"Allowing up to {HEAD_GRACE_PERIOD} seconds for it to catch up.",
                    flush=True,
                )
            if grace_deadline > now:
                time.sleep(
                    min(
                        HEAD_POLL_INTERVAL,
                        grace_deadline - now,
                        remaining_time(deadline, number),
                    )
                )
                continue
            pr = confirm_open_head(repository, number, sha, branch, deadline)
            if pr["headRefOid"] != sha:
                return superseded(number, sha, pr["headRefOid"])
            status = pr_status(pr, sha)
        if status != "pending":
            print(f"PR #{number} expected head {sha} is {status}", flush=True)
            return status
        if startup_deadline is not None and time.monotonic() >= startup_deadline:
            verify_validation_started(repository, number, sha, branch, deadline)
            startup_deadline = None
        print(f"Waiting for checks on PR #{number} ({sha})", flush=True)
        delay = min(CHECK_POLL_INTERVAL, remaining_time(deadline, number))
        if startup_deadline is not None:
            delay = min(delay, max(0, startup_deadline - time.monotonic()))
        time.sleep(delay)


def request_merge(repository, number, sha, branch):
    pr = read_pr(repository, number, sha, branch)
    status = pr_status(pr, sha)
    if status == "merged":
        print(f"PR #{number} expected head {sha} is already merged", flush=True)
        return status
    if status == "head_mismatch":
        observed = pr["headRefOid"]
        print(
            f"PR #{number} has head {observed} before merge, expected {sha}", flush=True
        )
        confirmed_sha = confirm_open_head(repository, number, sha, branch)["headRefOid"]
        if confirmed_sha != sha:
            return superseded(number, sha, confirmed_sha)
        raise RuntimeError(
            f"PR #{number} head changed from {observed} back to {sha} "
            "during the merge recheck. Rerun the wait."
        )
    if status != "ready":
        raise RuntimeError(f"PR #{number} checks are not ready. Rerun the wait.")
    try:
        result = subprocess.run(
            [
                "gh",
                "pr",
                "merge",
                number,
                "--repo",
                repository,
                "--auto",
                "--squash",
                "--match-head-commit",
                sha,
            ],
            check=True,
            stderr=subprocess.PIPE,
            text=True,
            timeout=GITHUB_CALL_TIMEOUT,
        )
    except subprocess.CalledProcessError as error:
        stderr = (error.stderr or "").strip()
        if stderr:
            error.add_note(stderr)
        graphql_errors = [
            line for line in stderr.splitlines() if line.startswith("GraphQL: ")
        ]
        if (
            len(graphql_errors) != 1
            or graphql_errors[0] not in MERGE_HEAD_MISMATCH_ERRORS
        ):
            raise
        try:
            confirmed_sha = confirm_open_head(repository, number, sha, branch)[
                "headRefOid"
            ]
        except (
            OSError,
            RuntimeError,
            ValueError,
            subprocess.SubprocessError,
        ) as read_error:
            raise error from read_error
        if confirmed_sha == sha:
            raise
        return superseded(number, sha, confirmed_sha)
    if result.stderr:
        sys.stderr.write(result.stderr)
    print(f"Protected merge command completed for PR #{number} at {sha}", flush=True)
    return "requested"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["wait", "merge"])
    parser.add_argument("repository")
    parser.add_argument("number")
    parser.add_argument("sha")
    parser.add_argument("branch")
    args = parser.parse_args()
    if not args.sha or not args.branch:
        parser.error("expected SHA and PR branch must be nonempty")
    if args.operation == "wait":
        outcome = wait_for_checks(args.repository, args.number, args.sha, args.branch)
        if output_path := os.environ.get("GITHUB_OUTPUT"):
            with open(output_path, "a", encoding="utf-8") as output:
                output.write(f"outcome={outcome}\n")
    else:
        request_merge(args.repository, args.number, args.sha, args.branch)
