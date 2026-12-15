# Port full stack updates to child templates — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each child template contains every full stack change (through 1.20.0, `9b2f143`) that belongs to it, without losing its own improvements.

**Architecture:** Port one upstream PR at a time, oldest first, with `tools/port-commit.sh` (path-rewriting `format-patch` + `git apply --reject`). One branch and one PR per child repo.

**Tech Stack:** Copier templates (Jinja), Django, Next.js, Kustomize/Argo CD, Talos, Terraform, GitHub Actions.

**Spec:** `docs/specs/2026-12-15-port-fullstack-to-child-templates-design.md`

## Global Constraints

- Full stack source: `getscaf/sfu-fullstack-template` at `9b2f143` (1.20.0). Call it `$F`.
- Branch in every child: `chore/port-fullstack-1.20.0`, from the child's `origin/main`.
- Port commits oldest first. #212 does not apply before #202, for example.
- Commit message: the upstream title (conventional-commit type kept), then a body line `Ported from getscaf/sfu-fullstack-template#NNN`. List skipped hunks and why in the body.
- Child improvements win conflicts, except where the spec says otherwise (superseded self-ports, D1).
- New questions reuse full stack names and help text; defaults suit a standalone child.
- The child's render tests pass after every commit.
- Do not delete `.rej` files without resolving them; none may be committed.

## Review Focus

1. **Question combinations:** a ported `{% if %}` block that names a question the child does not define renders as false silently. After each port, grep the child for every `copier__*` name and check it exists in the child's `copier.yml` (Django already references `copier__create_nextjs_frontend` without defining it).
2. **Path rewrites that miss:** a hunk applied to the wrong file, or a new file created at a full stack path (`template/frontend/...` in Next.js, `template/argocd/...` in Argo CD, `terraform/prod/...` in Talos). After each port, `git status` must show no new path outside the child's layout.
3. **Kubernetes-only assumptions in Docker Compose children:** settings or env vars that the full stack sets in `k8s/base/app.configmap.yaml` must have a Docker Compose or `.env` equivalent in Django and Next.js.
4. **Child improvements reverted by context drift:** a hunk that applies "cleanly" but replaces a child-only line. Review each port diff against the child's own history (`git log -p -- <file>`) before committing.
5. **Generated project still runs:** render tests check rendering, not runtime. For Django and Next.js, run the generated project's own test command once at the end of the branch.

---

## Ledger

`P` = port, `S` = skip, `X` = parent-owned, `✓` = already in child, `?` = inspect during the task (rule given).

| Upstream | Django | Next.js | Argo CD | Talos | semrel |
|---|---|---|---|---|---|
| #148 runner disk space (`f277011`) | S (full stack CI) | S | S | S | S |
| #150 black 26 / isort 7 (`caef22f`) | ? port the reformatted Python only; Django has no black/isort hooks, so skip the hook bump | S | S | S | S |
| #154 kind context name (`fb0c65d`) | S (no kind) | S | S | X | S |
| #155 timezone test data (`38323ad`) | S (full stack test data) | S | S | S | S |
| #160 TerraformPlanRole (`a886bb7`) | – | – | – | X (`github-iam-role.tf` is app infra) | – |
| #161 scaf release bot (`4723219`) | ✓ | ✓ | ✓ | P (repo root `.github/workflows/semantic-release.yaml`) | ✓ |
| #162 aws auth check (`a174dc4`) | ? port if `EXPIRES_EPOCH" -le` exists | ? same | ? same | P | – |
| #146 `.envrc.example` (`bfa20e5`) | P | ? port if Next.js has `.envrc` | – | ? same | – |
| #167 nix eslint/prettier (`4fd8556`) | ? port if flake has `nodePackages` | P | – | ✓ | – |
| #169 pinning ADR (`f961064`) | S (docs) | S | S | S | S |
| #184 unblock frontend build (`4a8e7e6`) | – | ✓ | – | – | – |
| #185 celery init containers (`27364ac`) | X | – | – | – | – |
| #187 celery circular import (`30c484f`) | P (rename `celery.py`→`celery_app.py`, `config/__init__.py`, `tasks.py`, every `-A` in `docker-compose.yml`) | – | – | – | – |
| #188 VSCode debugger (`d831fef`) | P `utils/debugger.py`, `docs/debug.md`; merge `.vscode/launch.json` into Django's existing one; Tilt/k8s → X | S (no debugpy) | – | – | – |
| #190 vite devDependency (`92be587`) | – | ✓ | – | – | – |
| #193, #194 node LTS at bootstrap | S (superseded by #198) | ✓ (replaced in #198 task) | – | – | – |
| #198 CI for pinning (`d2d3e52`) | P generated-project half (D1) | P generated-project half (D1) | – | ? `.node-version`/flake only | ? `node-version-file` in release workflow |
| #200 Wagtail (`628895e`) | P backend half + questions | P frontend half + question | S | X (CloudFront/S3) | – |
| #202 Sealed Secrets URL (`b06e479`) | – | – | P | – | – |
| #203 immutable OIDC subjects (`4725db4`) | – | – | – | P `terraform/github/oidc.tf`, `terraform/README.md` | – |
| #212 helm charts (`665b231`) | – | – | P `argocd/`, `bootstrap-cluster/argocd.yaml` | P `bootstrap-cluster/` (not `k3s.yaml`), `terraform/*/outputs.tf`, `variables.tf` | – |
| #215 e2e on Tilt (`858fc48`) | – | – | – | – | – (X) |
| #216, #240 nightly PR automation | S (full stack repo) | S | S | S | S |
| #221 frontend runtime pins (`dd7606b`) | – | P (after #198) | – | ? flake node bump if Talos flake has node | – |
| #222 backend runtime pins (`f7f223f`) | P (after #198) | – | – | – | – |
| #223 python pins (`196ff38`) | P (after #198) | – | – | – | – |
| #225 Docker check (`cefb881`) | P (`tasks.py`; Docker Compose needs Docker) | S (Docker optional) | – | – | – |
| #226 docs: docker running (`e32a4c8`) | S (full stack `.github/README.md`) | S | S | S | S |
| #231 resumable teardown (`a124761`) | – | – | ? only `template/Taskfile.yml` hunks that touch Argo CD | ? port a hunk only if it renders and `terraform validate`s without `scripts/teardown.py`; rest X | – |
| #239 browser e2e (`431fa13`) | P `config/urls.py`, `cms/e2e_fixtures.py`, `scaf_e2e_seed`/`scaf_e2e_cleanup`, test (with Wagtail) | P `lib/apolloClient.ts` | – | – | – (X) |

Follow-ups (not in this plan): nightly pin-update workflow per child; back-port Talos's unique Terraform state bucket name to the full stack; a future AWS app-infra child for the parent-owned Terraform.

---

### Task 0: Workspace and baselines

**Files:**
- Create: `/tmp/scaf-port/<child>` clones (or worktrees of the existing clones in `~/projects/scaf/scaf-templates/`)

- [ ] **Step 1:** For each child, fetch, then create branch `chore/port-fullstack-1.20.0` from `origin/main` in a worktree.
- [ ] **Step 2:** Run each child's render tests on the untouched branch and record the result.
  - Django: `make test-template-render` → PASS
  - Next.js: `make test-template-render` (all cells from `python3 scripts/render-tests.py --list`) → PASS
  - Argo CD: `bash scripts/test-template-render.sh` → PASS
  - Talos: none (Task 4 adds one)
  - semrel: `bash scripts/test-template-render.sh` → PASS
- [ ] **Step 3:** Confirm D1 with the user before Tasks 1 and 2 reach #198.

### Task 1: Django template

**Files:** `template/backend/**`, `template/tasks.py`, `template/docker-compose.yml`, `template/.envrc*`, `template/.gitignore`, `template/docs/debug.md`, `template/.vscode/launch.json`, `template/Dockerfile`s, `template/.python-version`, `template/flake.nix`, `template/scripts/update-python-version.sh` (removed under D1), `copier.yml`, render tests.

**Interfaces:**
- Produces: questions `copier__use_wagtail` (bool, default false) and `copier__create_nextjs_frontend` (bool, default **false** in Django; the full stack default is true). The parent maps both one-to-one.

Port in this order, one commit each, with `docs/plans/tools/port-commit.sh $F <sha> django <child> <paths>`: #146, #150, #187, #188, #198, #200, #222, #223, #225, #239.

- [ ] **Step 1 (#187):** Add a render test case with `copier__use_celery=true` that fails if `celery.py` exists or `celery_app.py` is missing. Run it → FAIL. Port. Run → PASS. Commit.
- [ ] **Step 2 (#198, after D1):** Add a render test asserting the generated project has `.python-version` and `backend/requirements/base.txt`, and no `__PYTHON_` placeholder anywhere. Run → FAIL. Port; remove `scripts/update-python-version.sh` and its `_tasks` entry. Run → PASS. Commit.
- [ ] **Step 3 (#200):** Add render cells `use_wagtail ∈ {false,true}` × `create_nextjs_frontend ∈ {false,true}`. Each must render, pass `python -m compileall backend`, and with Wagtail on, contain `backend/<slug>/cms/models.py`. Run → FAIL. Port; add both questions; carry k8s configmap env vars into `docker-compose.yml`/`env.example`. Run → PASS. Commit.
- [ ] **Step 4:** Port the rest of the Django column, oldest first. Run render tests after each one, then commit.
- [ ] **Step 5:** Render with Wagtail and Celery on, run the generated project's backend tests in Docker Compose (`docker compose run --rm django pytest`). Expected: pass.

### Task 2: Next.js template

**Files:** template root (full stack `frontend/*`), `template/Dockerfile`, `template/.node-version`, `template/package-lock.json`, `template/.github/workflows/*.yaml`, `template/.gitlab-ci.yml`, `template/flake.nix`, `template/Makefile`, `scripts/render-tests.py`, `copier.yml`.

**Interfaces:**
- Produces: question `copier__use_wagtail` (bool, default false).

Order: #167, #198, #200, #221, #239.

- [ ] **Step 1 (#198, after D1):** Add a render cell assertion: no `__NODE_LTS_VERSION__` anywhere in output, and `.node-version` exists and matches the Dockerfile's Node major. Run → FAIL. Port; remove the bootstrap substitution from #193/#194. Run → PASS. Commit.
- [ ] **Step 2 (#200):** Add render cells with `use_wagtail=true`: `npm ci && npm run build && npm test` pass in the output. Run → FAIL. Port (paths rewritten from `frontend/`). Run → PASS. Commit.
- [ ] **Step 3:** Port #167, #221, #239 oldest first, with render tests after each. Commit each.

### Task 3: Argo CD template

**Files:** `template/k8s/argocd/**`, `template/Taskfile.yml`.

Order: #162 (if applicable), #202, #212, #231 (if applicable).

- [ ] **Step 1:** Port each, resolve rejects by hand (traefik and `bootstrap/argocd.yaml` reject for #212 because of the child's layout), run `bash scripts/test-template-render.sh`, commit each.
- [ ] **Step 2:** `grep -rn bitnami-labs template/` → no output.

### Task 4: Talos template

**Files:** `template/bootstrap-cluster/**`, `template/terraform/**`, `template/Taskfile.yml`, `.github/workflows/semantic-release.yaml`, `Makefile` + `scripts/test-template-render.sh` (new), `.github/workflows/template-render-tests.yaml` (new).

- [ ] **Step 1:** Add `scripts/test-template-render.sh` (copy Argo CD's pattern): render with defaults to a temp dir, fail on leftover `{{`/`}}`/`{%`, run `terraform fmt -check -recursive` and `terraform -chdir=<env> init -backend=false && terraform validate` for `production`, `staging`, `sandbox`, `bootstrap`, `github`. Add a CI workflow that runs it. Run → PASS on the untouched branch. Commit `test: add template render checks`.
- [ ] **Step 2:** Port #161, #162, #203, #212, #231 (per ledger rule), oldest first. Run render checks after each. Commit each.

### Task 5: semantic-release template

- [ ] **Step 1:** Compare `template/.github/workflows/semantic-release.yaml.jinja` against the full stack's `template/.github/workflows/semantic-release.yaml`. Port `node-version-file: '.node-version'` only if the child's workflow pins a Node version a composed project should share. Otherwise record "nothing to port" in the PR. Run render tests.

### Task 6: PRs

- [ ] **Step 1:** Push each branch and open one PR per child. The PR body holds that child's ledger column, with each row marked ported / skipped / parent and the reason.
- [ ] **Step 2:** Do not merge until the user has reviewed.
