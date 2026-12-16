# Port full stack updates to child templates — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each child template contains every full stack change (through 1.20.0, `9b2f143`) that belongs to it, renders safely under Scaf Compose, and keeps its own improvements. A new DevX child exists, and the full stack is ready to become the Compose parent.

**Architecture:** Port one upstream PR at a time, oldest first, with `docs/plans/tools/port-commit.sh` (path-rewriting `format-patch` + `git apply --reject`). Then make each child compose-safe, checked by `docs/plans/tools/check-compose-safe.sh` (Copier 8.1.0, tasks skipped, as Scaf does). One branch and one PR per repo.

**Tech Stack:** Copier 8.1.0 templates (Jinja), Django, Next.js, Kustomize/Argo CD, Talos/k3s, Terraform, GitHub Actions, Nix.

**Spec:** `docs/specs/2026-12-15-port-fullstack-to-child-templates-design.md`

## Global Constraints

- Full stack source: `getscaf/sfu-fullstack-template` at `9b2f143` (1.20.0). Call it `$F`. Tools: `$TOOLS=$F/docs/plans/tools` (on branch `docs/port-to-child-templates`).
- Branch in every child: `chore/port-fullstack-1.20.0`, from the child's `origin/main`, in the child repo's `.worktrees/` (add `.worktrees/` to its `.gitignore` if missing).
- Port commits oldest first. #212 does not apply before #202, for example.
- Port commit message: the upstream title (type kept), then a body line `Ported from getscaf/sfu-fullstack-template#NNN`. List skipped hunks and why in the body.
- Child improvements win conflicts, except superseded self-ports and D1 (spec).
- New questions reuse full stack names and help text; defaults suit a standalone child.
- The child's render tests pass after every commit. From the compose-safety task on, `check-compose-safe.sh` passes too.
- Children must render under Copier 8.1.0 (Scaf's pinned version), not only the newest Copier. Optional files use conditional file or folder names; templated `_exclude` entries do not work in 8.1.0.
- Do not delete `.rej` files without resolving them; none may be committed.
- `$TOOLS` is for local use only. A child's CI must not depend on this branch. When a child's render tests run the compose check, the child vendors `render_no_tasks.py` and `check-compose-safe.sh` into its own `scripts/` (Task 1 adds them to template-starter, so generated templates get them), and its CI workflow installs uv with `astral-sh/setup-uv`. Verify each such gate from a fresh clone of the child, not from a checkout that has `$TOOLS` nearby.

## Review Focus

1. **Question combinations:** a ported `{% if %}` block that names a question the child does not define renders as false silently. After each port, grep the child for every `copier__*` name and check it exists in the child's `copier.yml` (Django already references `copier__create_nextjs_frontend` without defining it).
2. **Path rewrites that miss:** a hunk applied to the wrong file, or a new file created at a full stack path (`template/frontend/...` in Next.js, `template/argocd/...` in Argo CD, `terraform/prod/...` in Talos). After each port, `git status` must show no new path outside the child's layout.
3. **Kubernetes-only assumptions in Docker Compose children:** settings or env vars that the full stack sets in `k8s/base/app.configmap.yaml` must have a Docker Compose or `.env` equivalent in Django and Next.js.
4. **Child improvements reverted by context drift:** a hunk that applies "cleanly" but replaces a child-only line. Review each port diff against the child's own history (`git log -p -- <file>`) before committing.
5. **Standalone use still works after compose-safety changes:** moving file pruning from tasks into Jinja paths must leave a normal `copier copy` (tasks on) with the same files as before for every render cell.
6. **Tasks-on and tasks-off renders match:** for every render cell of Django and Next.js, diff a normal `copier copy --trust` (with `init-dev.sh` run, `gh`/`glab` absent) against the tasks-off render from `render_no_tasks.py`. Allowed differences only: `.git/`, `tasks.py`/`.scaf/`, and untracked local state (`.venv/`, `node_modules/`, `.env.local`). Any other added, missing or changed file fails. The compose check's placeholder scan alone does not prove this.

## Baseline: compose-safety today (2026-12-15)

`check-compose-safe.sh <child> copier__project_name_raw="Demo App" [answers] [--present P]... [--absent P]...`. Each child's `--present`/`--absent` lists come from the files its own task deletes for that answer set (its `tasks.py` or `post-copy.py`); the checker does not guess them. The checker renders the child's current checkout, uncommitted changes included, so these results come from clean checkouts of each child's `origin/main`.

| Child | Cell | Result |
|---|---|---|
| Django | defaults (`task_runner=task`, `ci_provider=github`) | FAIL: `__PYTHON_FULL_VERSION__`, `__PYTHON_NIX_ATTR__`, `__PYTHON_VERSION__` left; `Makefile`, `justfile`, `.gitlab-ci.yml` emitted |
| Next.js | defaults | FAIL: `__NODE_LTS_VERSION__` left; `Makefile`, `justfile`, `.gitlab-ci.yml` emitted |
| Next.js | `enable_semantic_release=false` | FAIL: `.releaserc.json` emitted. `package.json` is correctly kept: it is the app's own |
| Argo CD | defaults | OK |
| Argo CD | `task_runner=make`, `enable_semantic_release=false` | FAIL: `Taskfile.yml`, `package.json`, `.releaserc.json` emitted. Also no `Makefile`: the child only ships `Taskfile.yml`, so `make` and `just` are broken in standalone use too (existing child bug; fix in Task 5) |
| Talos | defaults | OK (only `tasks.py` emitted) |
| semantic-release | defaults (`ci_provider=github_actions`) | FAIL: `.gitlab-ci.yml`, `.gitea/`, `.forgejo/` emitted; its task deletes the providers not chosen |

The Django, Next.js and Argo CD pruning comes from `template-starter` (`prune_files`), so it is fixed there first and the fix is copied into each child. semantic-release has its own pruning (Task 6).

---

## Ledger

`P` = port, `S` = skip, `X` = parent-owned (stays in the full stack), `D` = goes to the new DevX template, `✓` = already in child, no `?` cells remain: each was checked against the child on 2026-12-15.

| Upstream | Django | Next.js | Argo CD | Talos | semrel |
|---|---|---|---|---|---|
| #148 runner disk space (`f277011`) | S (full stack CI) | S | S | S | S |
| #150 black 26 / isort 7 (`caef22f`) | P the reformatted Python only; Django has no black/isort hooks, so skip the hook bump (hook bump → D) | S | S | S | S |
| #154 kind context name (`fb0c65d`) | S (no kind) | S | S | S | S |
| #155 timezone test data (`38323ad`) | S (full stack test data) | S | S | S | S |
| #160 TerraformPlanRole (`a886bb7`) | – | – | – | P assume-role policy only, attached to the role in `terraform/github/oidc.tf`; ECR push policy → X | – |
| #161 scaf release bot (`4723219`) | ✓ | ✓ | ✓ | P (repo root `.github/workflows/semantic-release.yaml`) | ✓ |
| #162 aws auth check (`a174dc4`) | S (no `EXPIRES_EPOCH` check) | S (same) | S (same) | P | – |
| #146 `.envrc.example` (`bfa20e5`) | P (also D) | S (no `.envrc`) | – | S (no `.envrc`) | – |
| #167 nix eslint/prettier (`4fd8556`) | S (flake has no `nodePackages`) | S (no `flake.nix`) | – | P (`flake.nix` still uses `nodePackages.eslint`/`.prettier`) | – |
| #169 pinning ADR (`f961064`) | S (docs) | S | S | S | S |
| #184 unblock frontend build (`4a8e7e6`) | – | ✓ | – | – | – |
| #185 celery init containers (`27364ac`) | X | – | – | – | – |
| #187 celery circular import (`30c484f`) | P (rename `celery.py`→`celery_app.py`, `config/__init__.py`, `tasks.py`, every `-A` in `docker-compose.yml`) | – | – | – | – |
| #188 VSCode debugger (`d831fef`) | P `utils/debugger.py`, `docs/debug.md`; merge `.vscode/launch.json` into Django's existing one; Tilt/k8s → X | S (no debugpy) | – | – | – |
| #190 vite devDependency (`92be587`) | – | ✓ | – | – | – |
| #193, #194 node LTS at bootstrap | S (superseded by #198) | ✓ (replaced in #198 task) | – | – | – |
| #198 CI for pinning (`d2d3e52`) | P generated-project half (D1) | P generated-project half (D1) | – | S (no app Node runtime; flake Node is lint tooling, which DevX will own) | S (keep the child's committed Node `22` in `semantic-release.yml.jinja`; it has no `.node-version` to point at) |
| #200 Wagtail (`628895e`) | P backend half + questions | P frontend half + question | S | X (CloudFront/S3) | – |
| #202 Sealed Secrets URL (`b06e479`) | – | – | P | – | – |
| #203 immutable OIDC subjects (`4725db4`) | – | – | – | P `terraform/github/oidc.tf`, `terraform/README.md` | – |
| #212 helm charts (`665b231`) | – | – | P `argocd/`, `bootstrap-cluster/argocd.yaml` | P cluster hunks only: `bootstrap-cluster/Taskfile.yml` (Kubernetes version, Talos installer), `talos.yaml`, `k3s.yaml` (after Task 4 step 3), `patches/`, `terraform/*/outputs.tf`, `variables.tf`. Not `bootstrap-cluster/argocd.yaml` or the `ARGOCD_VERSION` line in `.env`: Talos has no Argo CD bootstrap, and Argo CD owns them | – |
| #215 e2e on Tilt (`858fc48`) | – | – | – | – | – (X) |
| #216, #240 nightly PR automation | S (full stack repo) | S | S | S | S |
| #221 frontend runtime pins (`dd7606b`) | – | P (after #198; no `flake.nix` hunk, Next.js has none) | – | S (as #198) | – |
| #222 backend runtime pins (`f7f223f`) | P (after #198) | – | – | – | – |
| #223 python pins (`196ff38`) | P (after #198) | – | – | – | – |
| #225 Docker check (`cefb881`) | P (`tasks.py`; standalone only, Compose skips it) | S (Docker optional) | – | – | – |
| #226 docs: docker running (`e32a4c8`) | S (full stack `.github/README.md`) | S | S | S | S |
| #231 resumable teardown (`a124761`) | – | – | S (no Argo CD hunks in #231) | P `modules/base/cluster-secrets.tf`, the `disposable` variable in `modules/base/variables.tf`, `sandbox/cluster.tf` (`teardown_disposable` local and `disposable` argument), `sandbox/teardown-policy.json`, the `cluster_secret_arns` root outputs in `prod`→`production`, `staging`, `sandbox` (plus `teardown_disposable` in sandbox), `copier__disposable_sandbox`, and the `talos.yaml`/`k3s.yaml`/Taskfile hunks that read `cluster_secret_arns`, write cluster secrets, and remove the old secret-deletion tasks and their root teardown calls; teardown script, S3, ECR → X | – |
| #239 browser e2e (`431fa13`) | P `config/urls.py`, `cms/e2e_fixtures.py`, `scaf_e2e_seed`/`scaf_e2e_cleanup`, test (with Wagtail) | P `lib/apolloClient.ts` | – | – | – (X) |
| `6ee59ef` fix: template URL (no PR) | S (full stack `.github/README.md`) | S | S | S | S |
| `chore(release)` commits | S (release bookkeeping) | S | S | S | S |

Reconcile check: `git log --no-merges --format="%h %s" f277011^..9b2f143 | grep -v "chore(release)"` must list exactly the rows above (33 commits; checked 2026-12-15).

### Port queues

The authoritative order for each child: upstream commit date, oldest first. Task steps that add tests or questions run inside this order, at the commit they belong to.

| Child | Queue |
|---|---|
| Django | #150, #146, #187, #188, #198, #200, #225, #222, #223, #239 |
| Next.js | #198, #200, #221, #239 |
| Argo CD | #202, #212 |
| Talos | #160, #161, #162, #167, #203, k3s import (Task 4 Step 3), #212, #231 |
| semantic-release | none (compose safety only) |

Follow-ups (not in this plan): nightly pin-update workflow per child; back-port Talos's unique Terraform state bucket name to the full stack; Bitbucket support in children.

---

### Task 0: Workspace and baselines

- [ ] **Step 1:** For each child, fetch, then create branch `chore/port-fullstack-1.20.0` from `origin/main` in `<child>/.worktrees/port-fullstack-1.20.0`.
- [ ] **Step 2:** Run each child's render tests on the untouched branch and record the result.
  - Django: `make test-template-render` → PASS
  - Next.js: `make test-template-render` (all cells from `python3 scripts/render-tests.py --list`) → PASS
  - Argo CD: `bash scripts/test-template-render.sh` → PASS
  - Talos: none (Task 4 adds one)
  - semrel: `bash scripts/test-template-render.sh` → PASS
- [ ] **Step 3:** Run `$TOOLS/check-compose-safe.sh` on each child and confirm the baseline table above.

### Task 1: template-starter — compose-safe file pruning

The pattern every child copied. Fix it once here, then reuse it in Tasks 2–6.

`template-starter` generates in two layers. Only layer B matters for Compose:

- **Layer A, starter generation** (`template/.scaf/starter-post-copy.py.jinja`, run once when someone creates a new template): copies the new template repo's own runner, workflows and release assets into place (`render_root_*`), and today also prunes the new template's `template/` by the starter answers (`prune_starter_template`, every `remove(TEMPLATE_ROOT / ...)`). It never runs under Compose. Keep the `render_root_*` steps and the `PROJECT_ROOT` removals unchanged. **Remove the `TEMPLATE_ROOT` removals:** the generated template's `copier.yml` still offers every runner, CI provider, release and secret-scan choice, so layer A deleting their sources breaks those choices (this is why Argo CD ships no `Makefile`). Layer B alone owns those files.
- **Layer B, project generation** (`template/template/.scaf/post-copy.py.jinja`, which becomes the child's `template/.scaf/post-copy.py`): `prune_files` deletes project files by the child's own answers (`task_runner`, `ci_provider`, `enable_semantic_release`, `enable_secret_scanning`). Compose skips this task, so this is what moves to render time.

**Files:** `template/.scaf/starter-post-copy.py.jinja` (`TEMPLATE_ROOT` removals deleted), `scripts/check-compose-safe.sh` and `scripts/render_no_tasks.py` (vendored from `$TOOLS`, for the starter's own tests), `template/scripts/` (the same two files, so every generated template ships them), `.github/workflows/template-render-tests.yaml` (add `astral-sh/setup-uv`), `template/template/**` (renamed files), `template/template/.scaf/post-copy.py.jinja` (`prune_files` removed), `Makefile` render test targets.

- [ ] **Step 1:** Extend the render test: for each starter cell, generate a template from the starter (normal `copier copy --trust`; layer A may run), then for each child cell of the generated template run the vendored `scripts/check-compose-safe.sh <generated> ... --present <chosen runner file and CI file> --absent <the others>`, covering every value of `task_runner`, `ci_provider`, `enable_semantic_release` and `enable_secret_scanning`, independent of the starter cell. Assert the runner and CI files, the release assets (`package.json`, `.releaserc.json`, `CHANGELOG.md`, `dependencies-*.txt`, the two release workflows) and `secret-scan.yaml`. Run → FAIL (for example, a `task`/GitHub starter cannot render a `make`/GitLab child).
- [ ] **Step 2:** In `template/template/`, give each file that `prune_files` deletes a Jinja-conditional file or folder name, wrapped in `{% raw %}…{% endraw %}` so the starter render emits it unchanged (as the answers-file name already is), for example `template/template/{% raw %}{% if copier__task_runner == 'make' %}Makefile{% endif %}{% endraw %}`. An empty rendered name is skipped. Do **not** use templated `_exclude` entries: Copier 8.1.0 does not render them (checked 2026-12-15). Delete `prune_files` and layer A's `TEMPLATE_ROOT` removals. Run → PASS; the existing starter render tests (`make test-template-render`) still pass, and a template generated with each starter cell still contains its root runner and workflows from layer A. Commit `fix: prune optional files at render time, not in tasks`.

### Task 2: Django template

**Files:** `template/backend/**`, `template/tasks.py`, `template/docker-compose.yml`, `template/.envrc*`, `template/.gitignore`, `template/docs/debug.md`, `template/.vscode/launch.json`, `template/backend/Dockerfile`, `template/.python-version`, `template/flake.nix`, `template/scripts/update-python-version.sh` (removed), `copier.yml`, render tests.

**Interfaces:**
- Produces: questions `copier__use_wagtail` (bool, default false) and `copier__create_nextjs_frontend` (bool, default **false** in Django; true in the full stack). The parent maps both one-to-one.

Port the Django queue (see Port queues) in order, one commit each, with `$TOOLS/port-commit.sh $F <sha> django <worktree> <paths>`. Steps 1–3 below add their tests when the queue reaches that commit.

- [ ] **Step 1 (#187):** Add a render test case with `copier__use_celery=true` that fails if `backend/<slug>/celery.py` exists or `celery_app.py` is missing. Run → FAIL. Port. Run → PASS. Commit.
- [ ] **Step 2 (#198, D1):** Add a render test asserting the generated project has `.python-version` and `backend/requirements/base.txt`, and `check-compose-safe.sh` reports no `__PYTHON_` placeholder. Run → FAIL. Port; remove `scripts/update-python-version.sh` and its `_tasks` entry. In `scripts/init-dev.sh`, drop the four `uv pip compile` lines (install from the committed `requirements/*.txt`), and install the release tooling with `npm ci` from a committed `package.json`/`package-lock.json` instead of `xargs npm install < dependencies-*.txt`. Run → PASS. Commit.
- [ ] **Step 3 (#200):** Add render cells `use_wagtail ∈ {false,true}` × `create_nextjs_frontend ∈ {false,true}`. Each must render, pass `python -m compileall backend`, and with Wagtail on, contain `backend/<slug>/cms/models.py`. Run → FAIL. Port; add both questions; carry k8s configmap env vars into `docker-compose.yml`/`env.example`. Run → PASS. Commit.
- [ ] **Step 4:** Port the remaining Django queue entries in queue order. Run render tests after each one, then commit.
- [ ] **Step 5 (compose-safe):** Apply Task 1's conditional-name pattern in place of `tasks.py`'s `remove(...)` calls. Run `check-compose-safe.sh` for every render cell, with `--present`/`--absent` for the files the old `remove(...)` calls handled → OK (only `tasks.py` noted), and the tasks-on/tasks-off diff (Review Focus 6) passes for every cell. Commit `fix: make template safe to render without tasks`.
- [ ] **Step 6:** Render with Wagtail and Celery on, run the generated project's backend tests in Docker Compose (`docker compose run --rm web pytest`; the Django service is `web` in the child's `docker-compose.yml`). Expected: pass.

### Task 3: Next.js template

**Files:** template root (full stack `frontend/*`), `template/Dockerfile`, `template/.node-version`, `template/package-lock.json`, `template/.github/workflows/*.yaml`, `template/.gitlab-ci.yml`, `template/Makefile`, `template/scripts/update-node-version.sh` (removed), `scripts/render-tests.py`, `copier.yml`.

**Interfaces:**
- Produces: question `copier__use_wagtail` (bool, default false).

Port the Next.js queue (see Port queues) in order. Steps 1–3 run in that order.

- [ ] **Step 1 (#198, D1):** Add a render cell assertion: no `__NODE_LTS_VERSION__` anywhere in output, and `.node-version` exists and matches the Dockerfile's Node major. Run → FAIL. Port; remove `scripts/update-node-version.sh` and its `_tasks` entry. `scripts/init-dev.sh` already installs with `npm ci` and only creates `.env.local`, which is allowed local state. Run → PASS. Commit.
- [ ] **Step 2 (#200):** Add render cells with `use_wagtail=true`: `npm ci && npm run build && npm test` pass in the output. Run → FAIL. Port (paths rewritten from `frontend/`). Run → PASS. Commit.
- [ ] **Step 3:** Port #221, then #239, with render tests after each. Commit each.
- [ ] **Step 4 (compose-safe):** As Task 2 Step 5. `package.json` stays in every cell (it is the app's own); `--absent .releaserc.json` when release is off. `check-compose-safe.sh` → OK and the Review Focus 6 diff passes for every cell. Commit.

### Task 4: Talos template

**Files:** `template/bootstrap-cluster/**`, `template/terraform/**`, `template/Taskfile.yml`, `copier.yml`, `.github/workflows/semantic-release.yaml`, `Makefile` + `scripts/test-template-render.sh` (new), `.github/workflows/template-render-tests.yaml` (new).

**Interfaces:**
- Produces: questions `copier__operating_system` (`k3s` | `talos`, default `talos`) and `copier__disposable_sandbox` (bool, default false); output `cluster_secret_arns` from `terraform/modules/base`.

- [ ] **Step 1:** Add `scripts/test-template-render.sh` (Argo CD's pattern): render each cell to a temp dir, fail on leftover `{{ copier__`, run `terraform fmt -check -recursive` and `terraform -chdir=<env> init -backend=false && terraform validate` for `production`, `staging`, `sandbox`, `bootstrap`, `github`, and run `scripts/check-compose-safe.sh`, vendored from `$TOOLS` into the Talos repo. Add a CI workflow that installs uv (`astral-sh/setup-uv`) and runs it. Run → PASS from a fresh clone of the Talos branch. Commit `test: add template render checks`.
- [ ] **Step 2:** Port the Talos queue up to and including #203 (#160 Talos part, #161, #162, #167, #203), in order. Run render checks after each. Commit each.
- [ ] **Step 3 (k3s):** Add a cell `operating_system=k3s` that asserts `bootstrap-cluster/k3s.yaml` exists and `talos.yaml` does not. Run → FAIL. Bring `copier__operating_system`, `bootstrap-cluster/k3s.yaml` and the full stack's `{% if copier__operating_system %}` branches in `terraform/` and `bootstrap-cluster/` from `$F` at `665b231^` (just before #212, so #212 and #231 later bring their own `k3s.yaml` hunks: `INSTALL_K3S_VERSION` and the `cluster_secret_arns` reads), adapted to the child's `production` naming. Also make the root `template/Taskfile.yml` pick the cluster tasks by OS, as the full stack's root Taskfile does at `665b231^` (lines 132–136): the deploy step calls `bootstrap-cluster:talos:bootstrap` or `bootstrap-cluster:k3s:bootstrap`, and teardown calls the selected OS's secret-deletion task (`talos:delete_all_secrets` in `talos.yaml`, `k3s:delete-all-secrets` in `k3s.yaml`, until #231 removes both). Add a static task-reference check to the render script: for both `operating_system` values, parse the rendered root `Taskfile.yml` and its includes, and fail if any `task:` reference in `deploy-environment` or `teardown-environment` names a task that is not defined. Do not use `task --dry` for this: Go Task still runs shell preconditions and dynamic variables (Talos teardown runs `aws s3api head-bucket`). Run → PASS; `grep -c 'INSTALL_K3S_VERSION\|cluster_secret_arns' template/bootstrap-cluster/k3s.yaml` → 0. Commit `feat: support k3s clusters`.
- [ ] **Step 4:** Port #212 with an explicit pathspec that leaves out `template/bootstrap-cluster/argocd.yaml`; drop the `ARGOCD_VERSION` hunk of `.env` by hand. After the port, `grep -rni argocd template/bootstrap-cluster` → no new matches. Then the Talos part of #231 named in the ledger. #231 deletes both secret-deletion tasks (Terraform now owns the secrets), so in the same commit remove their calls from the root `teardown-environment` and keep the cluster-only `terraform:destroy-environment-dir`; the static task-reference check from Step 3 must pass for both OS cells after the commit. Each Terraform env must `validate`. For #231, the render check also asserts that `production`, `staging` and `sandbox` each declare `output "cluster_secret_arns"`, because the bootstrap tasks run `tofu output -json cluster_secret_arns` from the environment root; adjust `module.cluster` to the child's module name if it differs. In both `operating_system` cells, every `tofu ... output` name used in `bootstrap-cluster/*.yaml` and `Taskfile.yml` must be declared as an output in each environment root (a grep check in the render script; `terraform validate` does not read Taskfiles). Commit each.

### Task 5: Argo CD template

**Files:** `template/k8s/argocd/**`, `template/Taskfile.yml`, `copier.yml`, `template/.scaf/post-copy.py`.

Port the Argo CD queue (see Port queues) in order.

- [ ] **Step 1:** Port each, resolve rejects by hand (traefik and `bootstrap/argocd.yaml` reject for #212 because of the child's layout), run `bash scripts/test-template-render.sh`, commit each.
- [ ] **Step 2:** `grep -rn bitnami-labs template/` → no output.
- [ ] **Step 3 (compose-safe):** Apply Task 1's pattern. Add the missing `Makefile` and `justfile` (or drop `make` and `just` from the choices; ask the user which). `check-compose-safe.sh ... copier__task_runner=make copier__enable_semantic_release=false --present Makefile --absent Taskfile.yml --absent package.json --absent .releaserc.json` → OK. Commit.

### Task 6: semantic-release template

- [ ] **Step 1:** Nothing to port (see ledger: #161 ✓, #198 S). Record that in the PR.
- [ ] **Step 2 (compose-safe):** Replace `post-copy.py`'s provider pruning with conditional names, so only the chosen provider's CI file renders. `check-compose-safe.sh` for each cell below → OK. Each cell uses a valid `semantic_release__git_host` (the validator rejects mismatched pairs), with `semantic_release__instance_url=https://git.example.com` for Gitea and Forgejo:

  | git_host | ci_provider | `--present` | `--absent` |
  |---|---|---|---|
  | github | github_actions | `.github/workflows/semantic-release.yml` | `.gitlab-ci.yml`, `.gitea`, `.forgejo` |
  | gitlab | gitlab_ci | `.gitlab-ci.yml` | `.github`, `.gitea`, `.forgejo` |
  | gitea | gitea_actions | `.gitea/workflows/semantic-release.yml` | `.github`, `.gitlab-ci.yml`, `.forgejo` |
  | forgejo | forgejo_actions | `.forgejo/workflows/semantic-release.yml` | `.github`, `.gitlab-ci.yml`, `.gitea` |
  | codeberg | forgejo_actions | `.forgejo/workflows/semantic-release.yml` | `.github`, `.gitlab-ci.yml`, `.gitea` |
  | codeberg | docs_only | – | all four CI paths |

  Commit.

### Task 7: DevX template (new repo `getscaf/devx-template`)

**Files:** new repo from `template-starter` (after Task 1). `template/flake.nix`, `template/.envrc.example`, `template/.pre-commit-config.yaml`, `template/.yamllint`, `template/.yamlfmt`, `template/.vscode/`, `template/AGENTS.md`, `template/.agents/skills/`, `template/mk/devx.mk`, `template/docs/devx.md`, `copier.yml`, render tests. Removed from the **project** template (`template/`): the starter's project boilerplate, which the parent and other children own: `README.md`, `Makefile`/`Taskfile.yml`/`justfile`, `.github/`, `.gitlab-ci.yml`, release assets (`package.json`, `.releaserc.json`, `CHANGELOG.md`, `dependencies-*.txt`), `LICENSE`, `docs/` other than `docs/devx.md`, `scripts/init-dev.sh`. The **repo's** own root tooling from layer A (its runner, release and render-test workflows) stays.

**Interfaces:**
- Drops the starter's project questions `copier__task_runner`, `copier__ci_provider`, `copier__enable_semantic_release`, `copier__enable_secret_scanning`: DevX emits no runner, CI or release files, so they would do nothing.
- Produces: questions `copier__devx_python` (bool, default true), `copier__devx_node` (bool, default true), `copier__devx_kubernetes` (bool, default false). Make targets in `mk/devx.mk`: `setup` (prerequisite check; with Kubernetes on, create or switch to the `kind-{{ copier__project_dash }}` context), `check-prereqs`.
- The parent includes `mk/devx.mk` from its root `Makefile` and uses `prefer: devx` for the toolchain files that Django or Next.js also emit.

- [ ] **Step 1:** Add render cells for every combination of the three toggles. Each asserts: `flake.nix` evaluates (`nix flake show` in the output), the tools in `flake.nix` match the toggles (`kind`, `kubectl`, `tilt` only with Kubernetes; `uv` only with Python; `nodejs` only with Node), and `check-compose-safe.sh` → OK. Each cell also compares the full list of emitted files with an allowlist: the files in **Files** above (`.agents/` and `.vscode/` contents included), `.gitignore`, the answers file and the bootstrap-only `.scaf/post-copy.py` (which the parent excludes). Any other file fails, so starter boilerplate cannot reappear. Run → FAIL.
- [ ] **Step 2:** Extract the files above from `$F` at `9b2f143` (`template/flake.nix`, `.envrc.example`, `.pre-commit-config.yaml`, `.yamllint`, `.yamlfmt`, `.vscode/`, `AGENTS.md`, `.agents/`, the `setup` target of `template/Makefile` incl. #154), gate each tool and hook on its toggle. Delete the boilerplate and questions listed above. Run → PASS. Commit `feat: add devx template`.
- [ ] **Step 3:** Ask the user before creating the GitHub repo and pushing.

### Task 8: Full stack as Compose parent (prep only)

Prepare the parent; writing `scaf.yaml` is the next plan.

**Files:** `$F` branch `feat/compose-parent`: `template/k8s/**` (moved), `template/Makefile`, `template/Taskfile.yml`, `docs/compose-ownership.md` (new).

- [ ] **Step 1:** Move the app manifests to the Argo CD layout: `k8s/base` → `k8s/{{ copier__project_slug }}/base`, `k8s/{sandbox,prod}` → `k8s/{{ copier__project_slug }}/overlays/{sandbox,prod}`, `k8s/templates` → `k8s/{{ copier__project_slug }}/templates`. Update every consumer in the same commit: the Argo CD apps (`template/argocd/base/{{ copier__project_slug }}/app.yaml` `path: k8s/prod`, `template/argocd/sandbox/apps/kustomization.yaml` `value: k8s/sandbox`), `Tiltfile` and `k8s/local` (relative bases), `main.yaml` `update-manifests` (`cd k8s/$TARGET_ENV`, `git add k8s/$TARGET_ENV/kustomization.yaml`), `Makefile` secrets targets, `template/tasks.py` (`remove_frontend_files` and the Celery removals build `k8s/base/...` with `os.path.join`, which a literal-path grep misses), `template/bootstrap-cluster/argocd.yaml` (`seal_secrets` reads `../k8s/templates/secrets.yaml.template` and writes `../k8s/<ENV>/secrets.yaml`; `commit_sealed_secrets` stages it), `tests/test_template_generation.py` (overlay and `k8s/base/celery.yaml` assertions), and `docs/sentry.md`, `docs/monitoring.md`. Check: `grep -rnE 'k8s/(base|prod|sandbox|templates)\b|"k8s", *"(base|prod|sandbox|templates)"|k8s/\{\{ *.\{\{\.ENV\}\}'` over `template/` and `tests/` → only the new layout; render with tasks **on** for every cell of `create_nextjs_frontend` × `use_celery` (the cells where `tasks.py` deletes manifests) → succeeds; in a rendered project, `task --dry` of `seal_secrets` resolves, its input `k8s/{{ copier__project_slug }}/templates/secrets.yaml.template` exists, and the **parent directory** of each output `secrets.yaml` exists (bootstrap writes the file itself); in the rendered `argocd/`, every Application's effective `spec.source.path` (after the sandbox kustomization's JSON patch, whose `path: /spec/source/path` is a pointer, not a directory) names a directory that exists; `kubectl kustomize` succeeds on each overlay after seeding a placeholder `secrets.yaml` as `tests/test_template_generation.py` already does (lines 125–135), and on `k8s/local`; the full stack's tests (`pytest tests/`) pass. Commit `refactor: adopt argocd-template app layout`.
- [ ] **Step 2:** Write `docs/compose-ownership.md`: one row per final path or glob, with owner (child, `parent`, or rule `concat`/`prefer`/`render`) and the child excludes the parent will need (`tasks.py`, `.scaf/post-copy.py`, Argo CD's `k8s/<slug>/`, children's `docker-compose.yml` and `.envrc`). This is the input to the `scaf.yaml` plan.

### Task 9: PRs

- [ ] **Step 1:** Push each branch and open one PR per child repo (and template-starter). The PR body holds that child's ledger column, with each row marked ported / skipped / parent and the reason, and the before/after `check-compose-safe.sh` result.
- [ ] **Step 2:** Do not merge until the user has reviewed.
