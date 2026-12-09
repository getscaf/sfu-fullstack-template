# E2E setup and troubleshooting

Follow the [Quickstart](QUICKSTART.md) from the generated project’s root. Keep the
Python virtual environment active. The first disposable run can take longer
while kind and Tilt pull and build images.

## Targets and preflight

| Invocation | Target |
| --- | --- |
| `bash e2e/scripts/e2e-run.sh` | Fresh kind cluster with an isolated kubeconfig and dynamically allocated loopback forwards |
| `bash e2e/scripts/e2e-run.sh --existing` | This project’s running Tilt stack, active project kind context, and standard 8000 and 3000 forwards |
| `E2E_BASE_URL=https://sandbox.example.test bash e2e/scripts/e2e-run.sh` | HTTPS sandbox or staging deployment |

If the Tilt UI uses a custom port, set `TILT_PORT` for `--existing`. The runner
checks Tilt’s project path, cluster connection, and active forwards against the
live kind cluster. If the check fails, select the project’s kind context and
start Tilt from that project with the default localhost binding. The runner
waits for Django readiness and checks
the configured homepage and Wagtail login before pytest. In local mode it
also checks the enabled workloads and service endpoints.

The Django home route returns `X-Scaf-Page: home` for the homepage check.
Keep this header when changing the homepage template or serving it through
a proxy.

For remote mode set `E2E_BACKEND_URL` when Django uses a separate HTTPS origin.
Set both `E2E_BASIC_AUTH_USERNAME` and `E2E_BASIC_AUTH_PASSWORD` from your secret
manager when ingress requires Basic Auth. Each browser context scopes those
credentials to its configured origin. With split origins, the public page
must be able to reach the GraphQL endpoint using the application’s actual
browser request and CORS policy. SSR must reach its separately configured
upstream.

Remote Wagtail smoke checks the login page. To exercise publishing in a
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
E2E_SCREENSHOTS=home,about bash e2e/scripts/e2e-run.sh --existing
```

The shipped capture names are `home`, `about`, and `wagtail-published` in
Wagtail-enabled projects. Screenshots use Desktop Chrome at 1280 × 720. The
runner promotes the complete requested set to `docs/screenshots/` after the
suite and applicable cleanup succeed. Inspect and commit the selected PNGs
when attaching visual evidence to a PR.

If a hard interruption leaves `docs/screenshots/.scaf-e2e-*`, make sure the
runner has stopped. Delete any `.scaf-e2e-discard-*` directory and leave the PNGs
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

Read `error-context.md` first. Open a retained trace locally with
`python -m playwright show-trace path/to/trace.zip`. Keep remote traces and
screenshots in restricted storage because they can contain session data.

If Chromium is missing, follow the install command in the runner’s message.
A Nix version mismatch requires a fresh `nix develop` session and reinstalling
the Python E2E requirements. If cluster startup fails, check `docker info` and
`kind.log`. Check `tilt.log` and `diagnostics.log` when a workload or endpoint
fails readiness.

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
