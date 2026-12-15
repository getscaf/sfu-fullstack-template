# Port full stack updates to the child templates — design

## Goal

Bring the child templates up to date with `sfu-fullstack-template` 1.20.0 so
Scaf Compose (getscaf/scaf#564) can rebuild the full stack project from them.
Each child keeps its own improvements.

## Children and split points

| Child | Repo | Split from full stack | Notes |
|---|---|---|---|
| Django | getscaf/django-template | ~2026-03-10 | Docker Compose instead of Kubernetes. Squashed history. |
| Next.js | getscaf/nextjs-template (private) | ~2026-07-10 | `frontend/*` moved to template root. Already ported #184, #190, #193, #194. |
| Argo CD | getscaf/argocd-template | 2026-03-08 | `argocd/` moved to `k8s/argocd/`. |
| Talos | getscaf/talos-template | 2026-01-26 | Talos only (no k3s). Cluster only: no ECR, S3, CloudFront, ACM, app IAM. `prod` is `production`. No render tests. |
| semantic-release | getscaf/semantic-release-template | 2026-05-07 | Written fresh, not extracted. |

## Approach

1. A ledger (in the plan) maps every full stack commit since each split
   point to a child, the parent, or "skip", with a path map and a reason.
2. Each upstream PR is ported as one commit in each child it touches. The
   commit keeps the upstream title and adds
   `Ported from getscaf/sfu-fullstack-template#NNN`.
3. Ports use `git format-patch` from the full stack, path-rewritten, then
   `git apply -3`. Conflicts are resolved by hand.
4. One branch and one PR per child: `chore/port-fullstack-1.20.0`.
5. Each child's render tests must pass after every commit.

## Conflict rule

When an upstream change conflicts with a child's own change, the child's
version wins, and the ledger records why. Exceptions:

- An upstream change that supersedes something the child itself ported
  from upstream (for example Next.js's `__NODE_LTS_VERSION__` bootstrap from
  #193, which #198 replaced) is not a child improvement. Upstream wins.
- Decision D1 below.

## Question names

Children reuse the full stack question name when they add a question
(`copier__use_wagtail`, `copier__create_nextjs_frontend`,
`copier__disposable_sandbox`). This keeps the parent's `scaf.yaml` mappings
one-to-one. Existing child names that differ (`copier__repo_provider` and
`copier__source_control_provider`) stay as they are; the parent maps them.

## Parent-owned changes

The parent is a slimmed branch of `sfu-fullstack-template` with a
`scaf.yaml`. No child owns these, so they stay in the parent and are not
ported:

- Kubernetes app manifests (`k8s/base`, `k8s/local`, `k8s/sandbox`,
  `k8s/prod`), including #185 celery init containers and the k8s halves of
  #187, #188, #200.
- `Tiltfile`, `e2e/`, `.agents/`, `AGENTS.md`, `bitbucket-pipelines.yml`.
- AWS app infrastructure in Terraform (ECR, S3, CloudFront, ACM,
  `github-iam-role.tf`, `cluster-secrets.tf`): #160, the Terraform half of
  #200, and most of #231 (the teardown script works on S3 and ECR).
- k3s (`bootstrap-cluster/k3s.yaml`, `copier__operating_system`).
- Full stack repo tooling: nightly dependency update workflows and scripts
  (#198, #216, #240), `tests/`.

## Decision D1: version pinning (needs approval)

Full stack #198 commits exact pins in the generated project
(`.python-version`, `.node-version`, compiled `requirements/*.txt`,
`package-lock.json`, Dockerfile versions) and updates them with a nightly
workflow. This follows the version pinning ADR (#169).

The children work differently:

- Django resolves the newest Python at generation time
  (`scripts/update-python-version.sh`, a child improvement from 2026-03-18).
- Next.js substitutes `__NODE_LTS_VERSION__` at generation time (its own
  port of #193 and #194, which #198 superseded upstream).

**Recommendation:** adopt #198's committed pins in both children and retire
both generation-time mechanisms. The ADR is the later, deliberate decision,
and compose output can only match the full stack if the pins match. The
nightly pin-update workflow per child is a follow-up; until it exists,
children's pins are bumped by hand when the full stack bumps them.

## Out of scope

- Back-porting child improvements to the full stack (for example Talos's
  unique Terraform state bucket name). Listed in the plan as follow-ups.
- Writing `scaf.yaml` and the parent template.
- Repo-level nightly dependency automation in children.
