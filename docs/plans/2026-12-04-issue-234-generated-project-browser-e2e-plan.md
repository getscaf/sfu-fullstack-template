> Review mode: Independent subagent
> Review status: ALIGNED
> Review passes completed: 2
> Draft SHA256: `db885b60ee56bbb93c5e86ce0319cc5c87d5c09d5f82263558ab53bf69fedc27`
> Implementation and tracker updates require separate authorization.

# Issue #234 - Generated-project browser E2E

## Executive Summary

- Implementation readiness: READY WITH CONDITIONS
- Plan detail: DETAILED
- Complexity: HIGH
- Risk level: MEDIUM
- Source: https://github.com/getscaf/sfu-fullstack-template/issues/234

Extend the existing Python runner with real Chromium tests and reuse it across all four generated variants and all three targets. Start with a narrow browser/Nix compatibility proof and the local runner work. Gate existing-stack mutations on proof of target identity. Gate the required remote publish pilot on a disposable HTTPS target and its externally provisioned editor/page. The AWS deployment workflow can develop in parallel.

## Ticket Assessment

The current tests check raw HTML and submit admin forms directly. Agents need browser assertions that can catch behavior, styling, and publishing regressions. The current Wagtail fixture creates a superuser and changes the starter example page, which makes the scenario unsuitable for an existing development stack.

| ID | Original requirement | Source |
| --- | --- | --- |
| AC1 | Python Playwright runs in all four Next.js/Wagtail variants on running Tilt and disposable kind in CI. | Scope 1–2 and first checkbox |
| AC2 | Sign in, edit and publish in the real Wagtail admin and check the change as an anonymous visitor. | Scope 1 and second checkbox |
| AC3 | Capture only valid requested names using `capture_screen(page, name)`, at Desktop Chrome 1280 × 720 with fonts ready, animations disabled and dev overlays hidden. Write the PNGs in `docs/screenshots/` only after a passing run and commit the selected evidence. | Scope 3 and third checkbox |
| AC4 | Generate the `AGENTS.md` E2E rule and the `visual-evidence` skill. | Scope 4 and fourth checkbox |
| AC5 | Check browser, local Kubernetes context and enabled services before pytest, with actionable errors. | Scope 5 and fifth checkbox |
| AC6 | Seed and retire locally owned test data only on local DEBUG with an exact test email domain. Clean up even when tests fail. | Scope 6 and sixth checkbox |
| AC7 | Run the same suite against a remote URL with optional HTTP Basic Auth and no local cluster operations. | Scope 8 and seventh checkbox |
| AC8 | Document both local modes, evidence capture and failure output. Keep a trace, screenshot and readable context for each failed test when a browser page exists. Provide compatible Nix browsers and an actionable version-mismatch error. | Scope 7 and 9 and eighth checkbox |

Implementation choices proposed here include a distinct backend URL, optional remote smoke for Wagtail-enabled sites without fixtures, an explicit strict mode for consumers requiring publish, and fixture ownership by the sandbox caller. Named evidence is available in local runs and read-only remote smoke. Strict remote publish requires an empty allowlist because the caller owns retirement. The AWS pilot must use strict mode with Wagtail enabled. The runner reports every skip and fails strict mode if the publish test was skipped or deselected.

## Recommended Ticket Actions

| ID | Action | Target | Priority / trigger | Dependencies | Evidence / reason | Status |
| --- | --- | --- | --- | --- | --- | --- |
| T01 | COMMENT | [#206](https://github.com/getscaf/sfu-fullstack-template/issues/206) | Coordination before parallel runner work | Maintainer authorization | Competing Python and TypeScript runner proposals | PROPOSED |
| T02 | COMMENT | [PR #237](https://github.com/getscaf/sfu-fullstack-template/pull/237) | Coordination before either consumer freezes the interface | Maintainer authorization | #233 requires remote publish, while #234 limits built-in fixture commands to local DEBUG | PROPOSED |

### T01 - Exact payload

```text
#234 covers the shared Python Playwright runner, Tilt/kind integration, Wagtail publish, and failure artifacts across all four generated variants. Can we use that runner for #206 and confirm which additional scenarios and production-build deployment gate remain in scope here? The production target in #205 is relevant to that gate. Please hold off on a second runner until we agree on ownership.
```

### T02 - Exact payload

```text
For the #233 pilot, #234 proposes E2E_BASE_URL for the public origin and E2E_BACKEND_URL for Django when it uses a separate origin. Supply E2E_BASIC_AUTH_USERNAME and E2E_BASIC_AUTH_PASSWORD from the environment when needed. With Wagtail enabled, use E2E_REQUIRE_WAGTAIL_PUBLISH=1 and pass E2E_WAGTAIL_USERNAME, E2E_WAGTAIL_PASSWORD, E2E_WAGTAIL_EDIT_PATH, E2E_WAGTAIL_PUBLIC_PATH, and E2E_WAGTAIL_FIXTURE_MARKER for the run-owned editor and page. Seed the unique fixture marker as the page’s initial intro. The browser suite verifies it on the public page and in the admin edit form before publishing. The AWS orchestrator provisions and retires that disposable fixture using its verified sandbox context and stores raw failure artifacts in restricted storage. The browser runner uses HTTPS only for this handoff. Can we confirm those responsibilities and verify that the deployed browser and SSR requests can reach the required origins through the pilot's ingress and Basic Auth configuration?
```

The two comments seek agreement on existing work. A new ticket, workflow update, or native blocking edge would add no sequencing benefit at this stage.

## Dependencies & Related Work

- Worktree `main` at `e32a4c82e25caa21b07c48dc5f639af456ac5114`. Relevant application source is committed. Issue #234 was checked on 2026-12-08, remains open, was last updated 2026-12-03 and has no comments or native relationships. The existing planning draft and an unrelated local ignore change were present.
- Closed #214 and merged PR #215 (2026-11-30, commit `858fc48` in the worktree) delivered the runner and CI lifecycle. [#214](https://github.com/getscaf/sfu-fullstack-template/issues/214) · [#215](https://github.com/getscaf/sfu-fullstack-template/pull/215)
- Open #206 overlaps runner work. #205 gates its production-build coverage. Open #207 and #209 share generated agent file paths and can proceed alongside this work with coordinated ownership. [#206](https://github.com/getscaf/sfu-fullstack-template/issues/206) · [#205](https://github.com/getscaf/sfu-fullstack-template/issues/205) · [#207](https://github.com/getscaf/sfu-fullstack-template/issues/207) · [#209](https://github.com/getscaf/sfu-fullstack-template/issues/209)
- Open #233 needs the remote runner and supplies the AWS pilot target and fixture for live AWS verification. #236 and open PR #237 track the AWS plan. Local implementation and remote smoke against a disposable HTTPS fixture can proceed independently of AWS provisioning. Contract agreement gates integration and a verified AWS sandbox gates the AWS pilot. No whole-ticket edge is proposed in either direction. [#233](https://github.com/getscaf/sfu-fullstack-template/issues/233) · [#236](https://github.com/getscaf/sfu-fullstack-template/issues/236) · [PR #237](https://github.com/getscaf/sfu-fullstack-template/pull/237)
- Related issue search included closed results. A narrow PR title search found no existing Playwright PR. This is a scoped duplicate check.

## Scope

- One generated suite, one invocation path, three target modes, browser evidence, generated guidance, and template CI coverage. Preserve disposable mode as the default, the four-variant matrix, current report paths and aggregate CI check, ordinary Tilt syncback, and the normal project app configuration outside disposable mode.
- Keep production build gating, wider #206 scenarios and browser matrix, AWS infrastructure, and unrelated UI or app-framework changes in their respective work.

## Technical Approach

| Entry point | Runtime contract |
| --- | --- |
| `bash e2e/scripts/e2e-run.sh` | Outer `template/e2e/run.py` owns an isolated kubeconfig, kind cluster, diagnostics, exit status, and evidence finalization. Pytest runs inside the current Tilt local resource with forwards active. |
| Same command with `--existing` | Use the generated project’s running Tilt dev stack, expected `kind-<project-dash>` context and regular 8000/3000 forwards. Runner owns fixtures and run output only. |
| Same command with `E2E_BASE_URL=https://…` | HTTPS browser/readiness only. `E2E_BACKEND_URL` defaults to public origin. For Django-only AWS use Django ingress as the public URL because CloudFront serves static assets. |

Use one proposed Copier-rendered E2E config for feature flags and expected project context; retain importable runner logic for `tests/test_e2e_runner.py`. Use an explicit namespace, verified kubeconfig and context for local Kubernetes calls. Pin the expected active context and compare its endpoint and CA to a provider-derived kubeconfig from the live project kind cluster before contacting the API. Prove Tilt serves the project's verified cluster and expected workloads/ports through its local API and confirm live forward readiness; context labels and responding ports alone do not establish target identity. Bound probes and fail closed on ambiguous Tilt sessions with a recovery hint. [Tilt CLI reference](https://docs.tilt.dev/cli/tilt_get.html)

For remote mode reject conflicting flags, ambiguous URLs and partial credential pairs. Accept the optional pair `E2E_BASIC_AUTH_USERNAME` and `E2E_BASIC_AUTH_PASSWORD`. Scope HTTP credentials to the configured origin for each probe or browser context, keep TLS validation active, and handle public and backend protection as an explicit contract. Prove any required cross-origin browser call through ingress, including CORS and the current Apollo Authorization header. Keep that separate from SSR reaching its configured upstream and from Wagtail form credentials. Validate fixture paths as same-origin relative paths. Default remote Wagtail smoke checks the login route and reports publish skipped without fixtures. Strict mode requires `E2E_WAGTAIL_USERNAME`, `E2E_WAGTAIL_PASSWORD`, `E2E_WAGTAIL_EDIT_PATH`, `E2E_WAGTAIL_PUBLIC_PATH` and `E2E_WAGTAIL_FIXTURE_MARKER`. Require explicit strict opt-in before accepting fixture inputs and reject partial input. The sandbox caller seeds an editor scoped to a unique live page, sets a unique initial intro marker for that invocation, and retires both under its own verified environment checks. [Browser context options](https://playwright.dev/python/docs/api/class-browser#browser-new-context)

## Implementation Plan

### S01 - Prove browser and environment compatibility

Pin compatible `playwright` and `pytest-playwright` in `template/e2e/requirements.txt`, preserving pytest JSON reporting. Prove a version-matched nixpkgs browser bundle in generated `template/flake.nix`, with `PLAYWRIGHT_BROWSERS_PATH`, a reproducible nixpkgs revision, and expected driver version. Verify launch on supported Linux and macOS Nix hosts, including the actual shell and interpreter. Put Chromium installation with Linux OS dependencies in the existing CI setup and document upgrades in `docs/dependency-updates.md`. If a supported host cannot use the Nix bundle, resolve that compatibility requirement before declaring AC8 complete. Exit when equal pins launch and mismatch or missing-browser cases give the exact remedy. Covers AC1, AC5, AC8.

### S02 - Route targets and verify preflight

Refactor mode selection, run directory and subprocess orchestration in `template/e2e/run.py`; keep the shell entry point and disposable Tilt resource in `template/Tiltfile`. Verify the Python dependencies and Chromium before provisioning. Before test collection, validate the target, then probe Django readiness, the public homepage, optional CMS login, and enabled local workloads including Postgres, Redis, Mailhog and Celery when configured. Include workload or endpoint and remediation in failures. Use a redirect policy that does not treat a generic login or wrong-origin page as readiness. Use the assigned backend loopback port for `NEXT_PUBLIC_GRAPHQL_ENDPOINT` in the disposable frontend if the real browser path requires it. Look at `template/frontend/lib/apolloClient.ts` and prove the rendered dev bundle actually uses the expected URL; preserve the server-service URL and normal development settings. Reuse the existing pass/fail and diagnostics ordering. Depends on S01 for launch. Exit with all three modes resolving correctly and wrong-target preflight stopping before fixtures or pytest. Covers AC1, AC5, AC7.

### S03 - Implement browser scenarios and fixture lifecycle

Replace HTML scraping in `template/e2e/tests/test_frontend.py`, `test_wagtail.py` and `conftest.py`. Verify Home, click About and also open it directly. Use visible headings for Next.js, and URL plus shared starter content for Django where the pages share a body. Observe the real Next.js browser `GET_ME` GraphQL request and assert the unauthenticated response specified by the backend GraphQL test, including a successful HTTP exchange and the expected GraphQL error, `User is not logged in.`, from `users/tests/test_graphql_views.py`; confirm the applicable remote path during the pilot. Use Playwright Chromium's Desktop Chrome profile with overridden 1280 × 720 viewport and scale factor 1.

Generate seed and cleanup management commands in the Wagtail CMS app. Require local Django settings, DEBUG, and exact reserved `example.test` email addresses. Use a unique run key, exact owned records, a narrowly scoped editor role, and a live fixture `ContentPage` under the site's root. Avoid changes to existing data, including the starter example page. Use a database transaction for seed and cleanup changes. Make retries idempotent, roll back partial setup and fail closed on conflicting ownership or unexpected descendants. Register cleanup before seed; attempt it in the runner's finally path while the verified cluster is still reachable, including handled interrupts. Give a bounded recovery command on failure and preserve the failing exit status. Hard kills on an existing stack require run-key recovery.

Use the same browser publish flow for local and pre-provisioned remote fixtures. Read the original page, sign in, edit the intro, publish from Wagtail, and assert the new marker in an independent context without CMS cookies. In strict remote mode check the caller's exact initial intro marker on the public page and in the actual admin edit form before editing. Fail on either mismatch without submitting a change. Publish a different run-specific marker and verify the scenario passed in the report. Drop BeautifulSoup and keep HTTP-only dependencies only if needed for readiness. Depends on S02. Exit with both local CMS variants and strict HTTPS publish passing on owned fixture data. Covers AC1, AC2, AC6, AC7.

### S04 - Publish visual evidence and preserve failure artifacts

Parse the comma-separated allowlist once and validate names at both input and capture sites. A valid unrequested name is a no-op; duplicate requested captures and requested names never produced fail before promotion. Assert the visible state, wait for fonts with a timeout, disable animations, hide verified dev overlay elements for the screenshot, and stage viewport PNGs inside the run. Use a stable synthetic replacement text against a distinct starting value for the Wagtail evidence capture while still verifying a genuinely new value relative to the starting page.

Only the outer invocation promotes the complete requested set, after pytest and applicable local data and cluster cleanup succeed. Serialize promotions, stage on the output filesystem, and roll back any partial replacement on handled error. Preserve existing PNGs and leave unrequested files alone. Document recovery for interruption during promotion. Reject a nonempty allowlist during strict remote publish preflight because the browser runner cannot confirm caller-managed cleanup. Read-only remote smoke can promote allowlisted screenshots after its own checks pass. Keep the AWS pilot's allowlist empty and retain its failure artifacts in restricted storage.

Use pytest-playwright artifact retention and tracked contexts for editor and visitor. Capture setup/call/teardown failure context while the page is available, with a later text-only fallback for failures without a usable page. Include the stage, failing action, artifact availability, and a bounded, sanitized visible or accessibility snapshot. Keep playwright output under `e2e/reports/run-*/` alongside JSON and Tilt/kind diagnostics; keep reports and runner staging out of Git using the generated ignore rules. Keep raw remote traces private and separate from public CI uploads. Redact credentials from summaries and preflight errors. Add a forced browser failure proof and a no-browser failure proof. Depends on S03 scenarios. Covers AC3, AC8. [Pytest plugin](https://playwright.dev/python/docs/test-runners) · [Screenshot API](https://playwright.dev/python/docs/api/class-page#page-screenshot)

### S05 - Generate guidance and run the acceptance matrix

Add or merge the rule in `template/AGENTS.md` and generate `template/.agents/skills/visual-evidence/SKILL.md` for all variants. Require an “End-to-end tests” section for user-visible changes with scenarios, capture names, and a task completed only on a passing suite. In the skill cover adding the visible assertion, capturing, inspecting each PNG, committing it and listing it in the PR body. Update generated `template/docs/e2e/{QUICKSTART,SETUP}.md` and docs index. Extend existing runner and generation tests for the new contracts. Keep `.github/workflows/test-template.yaml` running all four disposable variants with artifacts after failure. Run the existing-stack matrix and verify the strict HTTPS handoff separately, including the #233 pilot once its target is available. Depends on S02–S04 for final instructions and proof. Covers AC1–AC8.

## Verification Matrix

| Requirement | Proof and expected result | State |
| --- | --- | --- |
| AC1 | Existing `bash e2e/scripts/e2e-run.sh` in four template CI variants and proposed `--existing` in the same four after Tilt starts. Home and About pass, CMS executes only where enabled, and ordinary Tilt and the required aggregate check still work. | Planned |
| AC2 | Both renderers show original then changed content to an unauthenticated visitor after the browser admin publish. | Planned |
| AC3 | Empty allowlist writes no evidence. Partial list writes exactly those 1280 × 720 PNGs. Inspect screenshots. Invalid, duplicate or missing names, assertion and cleanup failures, and an injected promotion failure leave previous files intact. Strict remote publish with captures requested fails before testing and leaves prior PNGs intact. | Planned |
| AC4 | Copier matrix renders guidance and skill in every project. Verify the named section, task gate and PR instructions. | Planned |
| AC5 | Missing/mismatched browser, wrong active context, misleading local context name, ambiguous forwards and unhealthy service stop before pytest. Pass using the matching local stack. Add a focused runner test for enabled and disabled Celery workload selection since the current four-variant matrix leaves Celery off. | Planned |
| AC6 | Repeat, concurrent runs, partial seed, browser failure and handled interruption. Verify no fixtures survive normal cleanup and unrelated records persist. DEBUG-off and wrong domain reject changes. Inject a cleanup failure to verify nonzero status and recovery instructions. | Planned |
| AC7 | HTTPS success with remote Kubernetes commands unavailable, same- and split-origin setups where applicable, wrong credentials and redirects, strict mode missing inputs, wrong edit or public path with a mismatched starting marker, skipped-test failure, successful Wagtail browser publish with remote fixture inputs. Record the AWS pilot separately. | Planned |
| AC8 | Force assertion, setup and teardown errors and inspect available artifacts; verify hosted CI upload and private remote retention, Linux/macOS Nix launch and mismatch output, and documented sample commands. | Planned |

Read-only verification completed for Git state, issue records and relationships, related PR status and AWS plan contract, relevant source, and upstream Playwright/Tilt API references. Copier generation, unit tests, Tilt/kind, Playwright, Nix and AWS checks are implementation work and have yet to run.

## Risks & Open Decisions

- Confirm the pinned browser, driver, supported Nix platforms and the installed Tilt API's live forward/identity signals in S01–S02. If target identity cannot be proven from the existing Tilt API, use runner-owned loopback forwards to the workloads in the verified existing Tilt cluster, and prove every browser request still reaches that cluster, including Next.js requests to the backend. If the existing Next.js endpoint is incompatible with the verified forwards, stop and resolve the existing-stack contract before enabling fixture mutations.
- Confirm with #233 how the pilot protects the public, admin and API paths and which credentials each needs. Playwright's origin-scoped HTTP credentials cannot be assumed to apply to every origin in a single context, and a browser challenge can interact with Apollo's authorization and ingress CORS. Validate the actual request graph. If a protection configuration cannot be supported by the proposed credential interface, document the supported pilot topology and obtain maintainer agreement before freezing the remote contract.
- AWS ownership and #206 consolidation need maintainer coordination. Neither decision prevents local implementation. A public diagnostic report can contain credential-bearing metadata; test with synthetic data locally and check that remote artifact handling follows the AWS plan's restricted store.

## Review Summary

| Finding | Domain | Disposition | Evidence and resolution |
| --- | --- | --- | --- |
| R1-01 | Technical | ACCEPTED | The runner cannot observe caller-owned retirement. S04 rejects strict publish with a nonempty capture allowlist before testing. AC3 verifies that previously committed PNGs survive. |
| R1-02 | Technical | ACCEPTED | Same-origin URLs can still point to different records. S03 requires explicit strict opt-in and verifies the caller-supplied unique initial intro marker in both views before submitting any edit. T02 specifies the handoff and AC7 tests mismatched paths. |
| R1-03 | Verification | ACCEPTED | The four variants vary Next.js and Wagtail. Copier defaults Celery off. AC5 adds a focused workload-selection check for both Celery settings. |

## Definition of Done

- [ ] All four variants pass in both local modes with real admin publishing on both Wagtail variants.
- [ ] Verified local preflight and fixture lifecycle leave no run-owned data after handled outcomes, preserving developer data.
- [ ] Requested evidence is reviewed and committed, failure output is readable, and both local modes and remote usage are documented.
- [ ] Verified compatible Nix browsers and strict HTTPS publish against a run-owned target, with documented AWS pilot handoff and proof when the pilot runs.
- [ ] All generated guidance and CI regression checks pass.
