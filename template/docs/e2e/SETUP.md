# E2E setup and troubleshooting

Follow the [Quickstart](QUICKSTART.md) from the generated project’s root.
`make e2e-test` and `bash e2e/scripts/e2e-run.sh` prepare the Nix shell and
`e2e/.venv` themselves. The launcher skips both when a virtual environment is
already active or `CI` is set. Set `SCAF_E2E_NO_NIX=1` or `SCAF_E2E_NO_VENV=1`
to skip only one of them. The launcher rebuilds only an `e2e/.venv` it
created. It stops if `e2e/.venv` is a symlink or another tool's directory, so
move that aside or activate it and set `SCAF_E2E_NO_VENV=1`.

## Targets and preflight

| Invocation | Target |
| --- | --- |
| `make e2e-test` or `bash e2e/scripts/e2e-run.sh` | This project’s Tilt when a Tilt UI answers on `TILT_PORT` (default 10350); otherwise a disposable kind cluster |
| `bash e2e/scripts/e2e-run.sh --existing` | This project’s running Tilt stack, active project kind context, and standard 8000 and 3000 forwards |
| `bash e2e/scripts/e2e-run.sh --disposable` | Fresh kind cluster with an isolated kubeconfig and dynamically allocated loopback forwards |
| `E2E_BASE_URL=https://sandbox.example.test bash e2e/scripts/e2e-run.sh` | HTTPS sandbox or staging deployment |

The runner prints which local mode it chose. It never stops or restarts an
existing Tilt session, and it never deletes a cluster it did not create.

If the Tilt UI uses a custom port, set `TILT_PORT`. The runner
checks Tilt’s project path, cluster connection, and active forwards against the
live kind cluster. If the check fails, select the project’s kind context and
start Tilt from that project with the default localhost binding.

A Tilt session started from another checkout, such as a sibling git worktree,
fails this check. Do not stop that session to make room. Use `--disposable`
instead, or set `TILT_PORT` to the port of this checkout's own Tilt.

The runner waits for Django readiness and checks
the configured homepage and Wagtail login before pytest. In local mode it
also checks the enabled workloads and service endpoints.

The Django home route returns `X-Scaf-Page: home` for the homepage check.
Keep this header when changing the homepage template or serving it through
a proxy.

For remote mode set `E2E_BACKEND_URL` when Django uses a separate HTTPS origin.
Set both `E2E_BASIC_AUTH_USERNAME` and `E2E_BASIC_AUTH_PASSWORD` from your secret
manager when ingress requires Basic Auth. Each browser context scopes those
credentials to its configured origin, so browser Basic Auth covers one origin:
a backend protected on a separate host is not supported yet. With split origins, the public page
must be able to reach the GraphQL endpoint using the application’s actual
browser request and CORS policy. SSR must reach its separately configured
upstream.

Remote Wagtail smoke checks the login page. Before the publish scenario types
credentials, the browser checks that the Wagtail login form posts to the
backend's `/cms/login/`. It fails if ingress answers that POST with a 307 or
308 redirect, because the browser would resend the credentials to the new
address. To exercise publishing in a
disposable HTTPS deployment, provision an editor scoped to a unique page and
seed a unique intro marker on that page. Export the following values before
running the same command:

- `E2E_REQUIRE_WAGTAIL_PUBLISH=1`
- `E2E_WAGTAIL_USERNAME` and `E2E_WAGTAIL_PASSWORD`
- `E2E_WAGTAIL_EDIT_PATH`, such as `/cms/pages/123/edit/`
- `E2E_WAGTAIL_PUBLIC_PATH`, such as `/content/browser-fixture/`
- `E2E_WAGTAIL_FIXTURE_MARKER`, set to the exact initial intro in both views

Use an empty `E2E_SCREENSHOTS` for strict publish. The caller owns fixture
provisioning, retirement, and restricted report storage. The test verifies the
marker before submitting the edit and checks publication in an independent
anonymous browser context.

## Screenshots

```bash
E2E_SCREENSHOTS=home,about make e2e-test
```

The shipped capture names are `home`, `about`, and `wagtail-published` in
Wagtail-enabled projects. Each name may be captured once per run; a second
capture fails its scenario and stops promotion. Screenshots use Desktop Chrome at 1280 × 720. The
runner promotes the complete requested set to `docs/screenshots/` after the
suite and applicable cleanup succeed. Inspect and commit the selected PNGs
when attaching visual evidence to a PR. The runner refuses to save screenshots
if `docs/` or `docs/screenshots/` is a symbolic link, so it never replaces
files outside the project.

If a hard interruption leaves `docs/screenshots/.scaf-e2e-*`, or the runner
warns that it could not delete one, make sure the runner has stopped. Delete any `.scaf-e2e-discard-*` directory and leave the PNGs
in place. The promotion or rollback finished before disposal started.

For other `.scaf-e2e-*` directories, `manifest.json` lists each destination that
may have changed. Restore entries backed up under `backup/` and remove newly
created destinations for entries without a backup. Copy the backups so they
remain available if recovery is interrupted. Once all destinations are
restored, rename the staging directory with the `.scaf-e2e-discard-` prefix and
delete it. A stage without a manifest was interrupted before replacements started.

## Reports

Each invocation prints its directory under `e2e/reports/`.

| File | Contents |
| --- | --- |
| `kind.log` and `tilt.log` | Disposable cluster and Tilt output |
| `pytest.log` and `test-report.json` | Test assertions, skip reasons, and per-test results |
| `playwright/` | Retained Chromium traces and screenshots |
| `failures/*/error-context.md` | Failure stage, assertion or action, and available visible page context |
| `diagnostics.log` and `cleanup.log` | Disposable Kubernetes diagnostics and cluster deletion |

When a run fails, the runner prints the path of each failed test's
`error-context.md`. Read it first, then the failure screenshot under
`playwright/`. A person can open a retained trace with
`e2e/.venv/bin/python -m playwright show-trace path/to/trace.zip`. That command
opens a window and runs until it is closed, so coding agents read
`error-context.md` and the screenshot instead. Keep remote traces and
screenshots in restricted storage because they can contain session data.

If Chromium is missing, follow the install command in the runner’s message.
A Nix version mismatch usually means `e2e/.venv` was built in an older Nix
shell. Delete `e2e/.venv` and run `make e2e-test` again. If cluster startup fails, check `docker info` and
`kind.log`. Check `tilt.log` and `diagnostics.log` when a workload or endpoint
fails readiness.

## Writing scenarios

Scenarios live in `e2e/tests/` and use pytest with
[Playwright for Python](https://playwright.dev/python/docs/writing-tests).
Keep each scenario to a whole flow a person goes through. Put edge cases and
error branches in the backend or frontend unit tests.

The fixtures in `e2e/tests/conftest.py` are:

| Fixture | Use |
| --- | --- |
| `open_page(origin)` | Open a page in a new browser context. Pass `public_url` or `backend_url` so remote Basic Auth is scoped to that origin. Pages opened this way supply the visible text in `error-context.md`. |
| `public_url` | The site visitors use: Next.js when enabled, otherwise Django |
| `backend_url` | Django, including `/cms/` and `/graphql/` |
| `nextjs` | `True` when the project has the Next.js frontend |

Use `open_page` rather than pytest-playwright's `page` fixture, so failures
keep page context. Assert with `expect(...)` on roles and visible text. Call
`capture_screen(page, "name")` from `e2e.evidence` only after an assertion
proves the screen is in the expected state. See the
[visual-evidence skill](../../.agents/skills/visual-evidence/SKILL.md).

A scenario that needs its own data must own it. Follow the Wagtail fixture in
`backend/<project>/cms/e2e_fixtures.py`: give each run a unique key and an
`@example.test` identity, refuse to run unless local `DEBUG` settings are
active, change only records the run created, and register cleanup before
seeding so it runs even when a test fails. Do not change existing data, and
do not share identities between scenarios.

## Test data and cleanup

Local Wagtail tests use a dedicated editor and page owned by the run. The seed
and cleanup commands require local DEBUG settings and the exact run-specific
`example.test` identity. The runner attempts cleanup after test failure or
interruption. If fixture cleanup fails or an existing-stack run is hard-killed,
verify that the context below is your project's local kind cluster. Replace
`kind-my-project` with that context and paste the run key printed by the runner.

```bash
context=kind-my-project
run_key=PASTE_PRINTED_RUN_KEY
kubectl --context "$context" --namespace default exec deployment/backend -c backend -- \
  python manage.py scaf_e2e_cleanup --run-key "$run_key" \
  --email "scaf-e2e-${run_key}@example.test"
```

Deleting the fixture editor invalidates its login. Django can retain the
unusable session row until expiry and normal session cleanup. The disposable mode
deletes its cluster and prints the recovery kind command if deletion fails.
