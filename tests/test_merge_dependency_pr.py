import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/merge_dependency_pr.py"
sys.path.insert(0, str(SCRIPT.parent))
import merge_dependency_pr as merge

REPO = "owner/repo"
BRANCH = "automation/dependencies/frontend-packages"
PR_ARGS = (REPO, "7", "expected", BRANCH)
VIEW = [
    "gh",
    "pr",
    "view",
    "7",
    "--repo",
    REPO,
    "--json",
    "number,headRepository,headRefName,headRefOid,state,statusCheckRollup",
]
REF = ["gh", "api", f"repos/{REPO}/git/ref/heads/{BRANCH}"]
WORKFLOW_RUNS = [
    [
        "gh",
        "api",
        f"repos/{REPO}/actions/workflows/{workflow}/runs"
        "?head_sha=expected&branch=automation%2Fdependencies%2Ffrontend-packages&per_page=1",
    ]
    for workflow in ("test-template.yaml", "dependency-tests.yaml")
]
MERGE = [
    "gh",
    "pr",
    "merge",
    "7",
    "--repo",
    REPO,
    "--auto",
    "--squash",
    "--match-head-commit",
    "expected",
]
HEAD_ERROR = (
    "GraphQL: Head branch was modified. Review and try the merge again. "
    "(mergePullRequest)\n"
)


def check(name, status="COMPLETED", conclusion="SUCCESS"):
    return {"name": name, "status": status, "conclusion": conclusion}


def response(payload):
    return subprocess.CompletedProcess([], 0, json.dumps(payload))


def pr(*, sha="expected", state="OPEN", checks=None, **fields):
    return response(
        {
            "number": 7,
            "headRepository": {"nameWithOwner": REPO},
            "headRefName": BRANCH,
            "headRefOid": sha,
            "state": state,
            "statusCheckRollup": (
                [check(name) for name in merge.REQUIRED_CHECKS]
                if checks is None
                else checks
            ),
            **fields,
        }
    )


def ref(sha):
    return response({"ref": f"refs/heads/{BRANCH}", "object": {"sha": sha}})


class MergeGateTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(merge.subprocess, "run"))
        self.clock = self.enterContext(patch.object(merge, "time"))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(merge, "HEAD_GRACE_PERIOD", 4))
        self.now = 0
        self.clock.monotonic.side_effect = lambda: self.now
        self.clock.sleep.side_effect = self.advance_time

    def advance_time(self, seconds):
        self.now += seconds

    def script(self, *results):
        self.run.reset_mock()
        self.run.side_effect = results

    def assert_commands(self, *commands):
        self.assertEqual([c.args[0] for c in self.run.call_args_list], list(commands))
        for command in self.run.call_args_list:
            self.assertGreater(command.kwargs["timeout"], 0)
            self.assertLessEqual(command.kwargs["timeout"], merge.GITHUB_CALL_TIMEOUT)

    def test_wait_polls_until_checks_pass_without_merging(self):
        self.script(pr(checks=[]), pr())
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "ready")
        self.assert_commands(VIEW, VIEW)
        self.clock.sleep.assert_called_once_with(30)

    def test_wait_returns_for_already_merged_expected_head(self):
        self.script(pr(state="MERGED", checks=[]))
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "merged")
        self.assert_commands(VIEW)

    def test_stale_pr_read_catches_up_before_the_grace_period_ends(self):
        self.script(
            pr(sha="stale", checks=[check("test-template", conclusion="FAILURE")]),
            pr(checks=[]),
            pr(),
        )
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "ready")
        self.assert_commands(VIEW, VIEW, VIEW)
        self.assertEqual(self.clock.sleep.call_args_list, [call(2), call(30)])
        self.assertIn("has head stale, expected expected", self.output.getvalue())

    def test_reconciliation_can_find_the_expected_head(self):
        self.script(
            pr(sha="stale"), pr(sha="stale"), pr(sha="stale"), ref("expected"), pr()
        )
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "ready")
        self.assert_commands(VIEW, VIEW, VIEW, REF, VIEW)

    def test_wait_reports_confirmed_replacement_after_at_most_one_grace_period(self):
        # Changing OIDs during polling neither restarts the budget nor evaluates
        # any check rollup until the expected OID is back.
        self.script(
            pr(sha="stale"),
            pr(sha="other"),
            pr(sha="newer"),
            ref("replacement"),
            pr(
                sha="replacement", checks=[check("test-template", conclusion="FAILURE")]
            ),
        )
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "superseded")
        self.assert_commands(VIEW, VIEW, VIEW, REF, VIEW)
        self.assertEqual(self.clock.sleep.call_args_list, [call(2), call(2)])
        self.assertIn(
            "::warning::PR #7 update expected was superseded by replacement",
            self.output.getvalue(),
        )

    def test_first_mismatch_while_waiting_gets_the_same_grace_period(self):
        self.script(
            pr(checks=[]),
            pr(sha="other"),
            pr(sha="other"),
            pr(sha="other"),
            ref("other"),
            pr(sha="other"),
        )
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "superseded")
        self.assert_commands(VIEW, VIEW, VIEW, VIEW, REF, VIEW)
        self.assertEqual(self.clock.sleep.call_args_list, [call(30), call(2), call(2)])

    def test_wait_does_not_reset_grace_after_the_expected_head_reappears(self):
        self.script(
            pr(sha="stale"),
            pr(checks=[]),
            pr(sha="other"),
            ref("other"),
            pr(sha="other"),
        )
        self.assertEqual(merge.wait_for_checks(*PR_ARGS), "superseded")
        self.assert_commands(VIEW, VIEW, VIEW, REF, VIEW)
        self.assertEqual(self.clock.sleep.call_args_list, [call(2), call(30)])

    def test_disagreeing_ref_and_pr_reads_fail_wait_and_merge(self):
        for operation, views in (
            (merge.wait_for_checks, [pr(sha="stale")] * 3),
            (merge.request_merge, [pr(sha="stale")]),
        ):
            with self.subTest(operation=operation.__name__):
                self.script(*views, ref("newer"), pr(sha="other"))
                with self.assertRaisesRegex(
                    RuntimeError, "points to newer, PR is OPEN at other"
                ):
                    operation(*PR_ARGS)
                self.assert_commands(*([VIEW] * len(views)), REF, VIEW)

    def test_expected_branch_with_stale_pr_head_reports_sync_failure(self):
        self.script(*([pr(sha="stale")] * 3), ref("expected"), pr(sha="stale"))
        with self.assertRaisesRegex(
            RuntimeError, r"GitHub has not synchronized PR #7.*expected.*stale.*Rerun"
        ):
            merge.wait_for_checks(*PR_ARGS)
        self.assert_commands(VIEW, VIEW, VIEW, REF, VIEW)

    def test_missing_ref_fails_with_the_lookup_error(self):
        error = subprocess.CalledProcessError(1, REF, stderr="gh: Not Found (HTTP 404)")
        self.script(*([pr(sha="other")] * 3), error)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            merge.wait_for_checks(*PR_ARGS)
        self.assertIs(raised.exception, error)
        self.assert_commands(VIEW, VIEW, VIEW, REF)

    def test_unexpected_ref_response_is_rejected(self):
        self.script(
            pr(sha="other"),
            response({"ref": "refs/heads/main", "object": {"sha": "other"}}),
        )
        with self.assertRaisesRegex(RuntimeError, "Invalid Git ref"):
            merge.request_merge(*PR_ARGS)
        self.assert_commands(VIEW, REF)

    def test_wait_rejects_a_different_pr_branch_or_repository_on_readback(self):
        for identity in (
            {"number": 8},
            {"headRefName": "another-branch"},
            {"headRepository": {"nameWithOwner": "fork/repo"}},
            {"headRepository": None},
        ):
            with self.subTest(identity=identity):
                self.script(
                    *([pr(sha="other")] * 3), ref("other"), pr(sha="other", **identity)
                )
                with self.assertRaisesRegex(RuntimeError, "Unexpected identity"):
                    merge.wait_for_checks(*PR_ARGS)
                self.assert_commands(VIEW, VIEW, VIEW, REF, VIEW)

    def test_closed_pr_or_merged_replacement_fails(self):
        for operation in (merge.wait_for_checks, merge.request_merge):
            for head, state in (
                ("expected", "CLOSED"),
                ("other", "CLOSED"),
                ("other", "MERGED"),
            ):
                with self.subTest(operation=operation.__name__, head=head, state=state):
                    self.script(pr(sha=head, state=state))
                    with self.assertRaisesRegex(RuntimeError, f"is {state}"):
                        operation(*PR_ARGS)
                    self.assert_commands(VIEW)

    def test_reconciliation_requires_a_fresh_open_pr(self):
        self.script(*([pr(sha="other")] * 3), ref("expected"), pr(state="MERGED"))
        with self.assertRaisesRegex(RuntimeError, "PR is MERGED"):
            merge.wait_for_checks(*PR_ARGS)
        self.assert_commands(VIEW, VIEW, VIEW, REF, VIEW)

    def test_wait_timeout_limits_pending_and_mismatch_polls(self):
        for view in (pr(checks=[]), pr(sha="other")):
            with self.subTest(view=view.stdout):
                self.clock.sleep.reset_mock()
                self.script(view)
                with self.assertRaisesRegex(TimeoutError, "PR #7 checks"):
                    merge.wait_for_checks(*PR_ARGS, timeout=1)
                self.assert_commands(VIEW)
                self.assertEqual(self.run.call_args.kwargs["timeout"], 1)
                self.clock.sleep.assert_called_once_with(1)

    def test_wait_fails_early_if_required_validation_does_not_start(self):
        pending = pr(checks=[check("Lint PR")])
        self.script(
            pending,
            pending,
            pending,
            response({"workflow_runs": []}),
            response({"workflow_runs": [{"status": "queued"}]}),
        )
        with patch.object(merge, "CHECK_START_TIMEOUT", 45):
            with self.assertRaisesRegex(
                TimeoutError,
                r"PR #7 at expected.*within 45 seconds.*test-template\.yaml.*Rerun",
            ):
                merge.wait_for_checks(*PR_ARGS)
        self.assert_commands(VIEW, VIEW, VIEW, *WORKFLOW_RUNS)
        self.assertEqual(self.clock.sleep.call_args_list, [call(30), call(15)])

    def test_wait_continues_when_both_validation_runs_exist(self):
        queued = response({"workflow_runs": [{"status": "queued"}]})
        pending = pr(checks=[])
        self.script(pending, pending, queued, queued, pending, pr())
        with patch.object(merge, "CHECK_START_TIMEOUT", 30):
            self.assertEqual(merge.wait_for_checks(*PR_ARGS), "ready")
        self.assert_commands(VIEW, VIEW, *WORKFLOW_RUNS, VIEW, VIEW)
        self.assertEqual(
            self.clock.sleep.call_args_list, [call(30), call(30), call(30)]
        )

    def test_validation_start_lookup_failure_propagates(self):
        error = subprocess.CalledProcessError(
            1, WORKFLOW_RUNS[0], stderr="gh: HTTP 403"
        )
        self.script(pr(checks=[]), pr(checks=[]), error)
        with patch.object(merge, "CHECK_START_TIMEOUT", 30):
            with self.assertRaises(subprocess.CalledProcessError) as raised:
                merge.wait_for_checks(*PR_ARGS)
        self.assertIs(raised.exception, error)
        self.assert_commands(VIEW, VIEW, WORKFLOW_RUNS[0])

    def test_reconciliation_calls_share_the_overall_wait_deadline(self):
        self.script(
            *([pr(sha="other")] * 3),
            subprocess.TimeoutExpired(REF, timeout=1),
        )
        with self.assertRaises(subprocess.TimeoutExpired):
            merge.wait_for_checks(*PR_ARGS, timeout=5)
        self.assert_commands(VIEW, VIEW, VIEW, REF)
        self.assertEqual(self.run.call_args.kwargs["timeout"], 1)

    def test_failed_validation_stops_wait_and_merge(self):
        failed = [check("test-template", conclusion="FAILURE")]
        for operation in (merge.wait_for_checks, merge.request_merge):
            with self.subTest(operation=operation.__name__):
                self.script(pr(checks=failed))
                with self.assertRaisesRegex(RuntimeError, "FAILURE"):
                    operation(*PR_ARGS)
                self.assert_commands(VIEW)

    def test_merge_requests_auto_merge_for_only_the_validated_head(self):
        self.script(pr(), subprocess.CompletedProcess(MERGE, 0))
        self.assertEqual(merge.request_merge(*PR_ARGS), "requested")
        self.assert_commands(VIEW, MERGE)

    def test_merge_checks_once_and_never_polls_pending_checks(self):
        self.script(pr(checks=[]))
        with self.assertRaisesRegex(RuntimeError, "not ready"):
            merge.request_merge(*PR_ARGS)
        self.assert_commands(VIEW)
        self.clock.sleep.assert_not_called()

    def test_merge_is_a_no_op_for_already_merged_expected_head(self):
        self.script(pr(state="MERGED", checks=[]))
        self.assertEqual(merge.request_merge(*PR_ARGS), "merged")
        self.assert_commands(VIEW)

    def test_merge_recheck_skips_a_confirmed_replacement_without_writing(self):
        self.script(pr(sha="other"), ref("other"), pr(sha="other"))
        self.assertEqual(merge.request_merge(*PR_ARGS), "superseded")
        self.assert_commands(VIEW, REF, VIEW)
        self.clock.sleep.assert_not_called()

    def test_merge_recheck_fails_when_the_expected_head_returns(self):
        self.script(pr(sha="other"), ref("expected"), pr())
        with self.assertRaisesRegex(RuntimeError, "Rerun the wait"):
            merge.request_merge(*PR_ARGS)
        self.assert_commands(VIEW, REF, VIEW)
        self.clock.sleep.assert_not_called()

    def test_guarded_merge_rejection_requires_a_fresh_replacement_confirmation(self):
        queue_warning = "! The merge strategy for main is set by the merge queue\n"
        for stderr in (
            HEAD_ERROR,
            HEAD_ERROR.replace("mergePullRequest", "enablePullRequestAutoMerge"),
            queue_warning
            + HEAD_ERROR.replace("mergePullRequest", "enablePullRequestAutoMerge"),
            HEAD_ERROR + "A new release of gh is available.\n",
        ):
            with self.subTest(stderr=stderr):
                error = subprocess.CalledProcessError(1, MERGE, stderr=stderr)
                self.script(pr(), error, ref("replacement"), pr(sha="replacement"))
                self.assertEqual(merge.request_merge(*PR_ARGS), "superseded")
                self.assert_commands(VIEW, MERGE, REF, VIEW)
                self.clock.sleep.assert_not_called()

    def test_unconfirmed_guarded_merge_rejection_preserves_original_error(self):
        for replacement in (
            (ref("expected"), pr()),
            (ref("other"), pr()),
            (ref("other"), pr(sha="other", state="CLOSED")),
            (ref("other"), pr(sha="other", headRefName="unexpected-branch")),
            (subprocess.CalledProcessError(1, REF, stderr="gh: Not Found (HTTP 404)"),),
        ):
            with self.subTest(replacement=replacement):
                error = subprocess.CalledProcessError(1, MERGE, stderr=HEAD_ERROR)
                self.script(pr(), error, *replacement)
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    merge.request_merge(*PR_ARGS)
                self.assertIs(raised.exception, error)
                self.assert_commands(
                    VIEW, MERGE, REF, *([VIEW] if len(replacement) == 2 else [])
                )

    def test_unrelated_merge_error_fails_without_readback(self):
        for stderr in (
            None,
            "GraphQL: Base branch was modified. Review and try the merge again. (mergePullRequest)",
            "GraphQL: Resource not accessible by integration (mergePullRequest)",
            HEAD_ERROR
            + "GraphQL: Resource not accessible by integration (mergePullRequest)\n",
        ):
            with self.subTest(stderr=stderr):
                error = subprocess.CalledProcessError(1, MERGE, stderr=stderr)
                self.script(pr(), error)
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    merge.request_merge(*PR_ARGS)
                self.assertIs(raised.exception, error)
                self.assert_commands(VIEW, MERGE)

    def test_view_api_failure_propagates(self):
        for operation in (merge.wait_for_checks, merge.request_merge):
            with self.subTest(operation=operation.__name__):
                error = subprocess.CalledProcessError(1, VIEW, stderr="gh: HTTP 500")
                self.script(error)
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    operation(*PR_ARGS)
                self.assertIs(raised.exception, error)
                self.assert_commands(VIEW)

    def test_wait_cli_writes_the_workflow_outcome(self):
        for outcome, results in (
            ("ready", [pr()]),
            ("merged", [pr(state="MERGED")]),
            (
                "superseded",
                [pr(sha="other")] * 16 + [ref("other"), pr(sha="other")],
            ),
        ):
            with self.subTest(
                outcome=outcome
            ), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "output"
                self.script(*results)
                with (
                    patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                    patch.object(sys, "argv", [str(SCRIPT), "wait", *PR_ARGS]),
                    patch("time.monotonic", side_effect=self.clock.monotonic),
                    patch("time.sleep", side_effect=self.advance_time),
                ):
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                self.assertEqual(output.read_text(), f"outcome={outcome}\n")

    def test_missing_or_queued_template_check_never_allows_merge(self):
        self.assertFalse(merge.checks_passed([], {"test-template", "dependency-tests"}))
        self.assertFalse(merge.checks_passed([check("Lint PR")], {"test-template"}))
        self.assertFalse(
            merge.checks_passed(
                [check("test-template", "QUEUED", None)], {"test-template"}
            )
        )

    def test_success_requires_all_expected_checks(self):
        self.assertTrue(
            merge.checks_passed(
                [
                    check("test-template"),
                    check("dependency-tests"),
                    {"context": "external", "state": "SUCCESS"},
                ],
                {"test-template", "dependency-tests"},
            )
        )
        self.assertFalse(
            merge.checks_passed(
                [
                    check("test-template"),
                    {"context": "external", "state": "PENDING"},
                ],
                {"test-template"},
            )
        )

    def test_failure_cancellation_or_skipped_validation_fails_closed(self):
        for conclusion in [
            "FAILURE",
            "CANCELLED",
            "TIMED_OUT",
            "SKIPPED",
            "NEUTRAL",
            "ACTION_REQUIRED",
        ]:
            with self.subTest(conclusion=conclusion):
                with self.assertRaises(RuntimeError):
                    merge.checks_passed(
                        [check("test-template", conclusion=conclusion)],
                        {"test-template"},
                    )
        with self.assertRaises(RuntimeError):
            merge.checks_passed(
                [{"context": "external", "state": "ERROR"}], {"test-template"}
            )


class MergeWorkflowTests(unittest.TestCase):
    def test_only_ready_wait_outcome_unlocks_token_and_merge_steps(self):
        workflow = ROOT / ".github/workflows/update-dependencies.yaml"
        job = yaml.safe_load(workflow.read_text())["jobs"]["update"]
        self.assertEqual(job["permissions"]["actions"], "read")
        steps = {step["name"]: step for step in job["steps"] if "name" in step}
        wait = steps["Wait for PR checks"]
        self.assertEqual(wait["id"], "checks")
        self.assertEqual(wait["env"]["GH_TOKEN"], "${{ github.token }}")
        token = steps["Generate app token for merge request"]
        request = steps["Request protected auto-merge"]
        for step in (token, request):
            self.assertEqual(step["if"], "steps.checks.outputs.outcome == 'ready'")
        for step in (wait, request):
            self.assertEqual(
                step["env"]["PR_BRANCH"], "${{ steps.pr.outputs.pull-request-branch }}"
            )
            self.assertEqual(
                step["env"]["PR_SHA"], "${{ steps.pr.outputs.pull-request-head-sha }}"
            )
            self.assertIn('"$PR_SHA" "$PR_BRANCH"', step["run"])


if __name__ == "__main__":
    unittest.main()
