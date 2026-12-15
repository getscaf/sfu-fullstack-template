#!/usr/bin/env bash
# Render a child template the way Scaf Compose does (Copier 8.1.0, tasks
# skipped) and report what would leak into a composed project.
#
# Usage: check-compose-safe.sh CHILD_REPO [key=value ...]
# Renders the committed HEAD of CHILD_REPO. Exit 0 when compose-safe, 1 otherwise.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
child=$(cd "$1" && pwd)
shift
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT

# Same runtime pins as Scaf (getscaf/scaf#564 requirements-runtime.in).
uv run --quiet --no-project --python 3.12 --with 'copier==8.1.0' --with 'pyyaml-include<2' \
  --with 'pyyaml==6.0.2' --with 'jinja2==3.1.6' --with 'pathspec<2' --with 'plumbum<3' \
  --with 'questionary<3' --with 'prompt-toolkit<4' --with jinja2-ansible-filters \
  python -I "$here/render_no_tasks.py" "$child" "$out/p" "$@" >"$out/err" 2>&1 || {
  echo "FAIL render under Copier 8.1.0:"; sed 's/^/  /' "$out/err"; exit 1; }

cd "$out/p"
status=0
report() { echo "FAIL $1:"; sed 's/^/  /' | head -20; status=1; }

# Placeholders a task was meant to fill in.
hits=$(grep -rnoE '__[A-Z][A-Z0-9_]{2,}__' . --exclude-dir=.git --exclude-dir=node_modules \
  | grep -vE '__(init|main|name|file|doc|all|version|future|APOLLO_STATE)__' || true)
[ -z "$hits" ] || report "task placeholders left in output" <<<"$hits"

# Copier variables that did not render.
hits=$(grep -rnE '\{\{-? *copier__|\{%-? *(if|for) [^%]*copier__' . --exclude-dir=.git || true)
[ -z "$hits" ] || report "unrendered copier variables" <<<"$hits"

# Files that template-starter-style tasks delete after rendering (prune_files).
answer() { grep -hE "^copier__$1:" .copier-answers.yml 2>/dev/null | head -1 | sed -E 's/^[^:]+: *//; s/^["'\'']|["'\'']$//g' || true; }
leaked=""
runner=$(answer task_runner)
if [ -n "$runner" ]; then
  [ "$runner" = make ] || [ ! -e Makefile ] || leaked+="Makefile (task_runner=$runner)"$'\n'
  [ "$runner" = task ] || [ ! -e Taskfile.yml ] || leaked+="Taskfile.yml (task_runner=$runner)"$'\n'
  [ "$runner" = just ] || [ ! -e justfile ] || leaked+="justfile (task_runner=$runner)"$'\n'
fi
ci=$(answer ci_provider)
if [ -n "$ci" ]; then
  [ "$ci" = github ] || [ ! -e .github ] || leaked+=".github/ (ci_provider=$ci)"$'\n'
  [ "$ci" = gitlab ] || [ ! -e .gitlab-ci.yml ] || leaked+=".gitlab-ci.yml (ci_provider=$ci)"$'\n'
fi
if [ "$(answer enable_semantic_release)" = false ]; then
  for f in package.json .releaserc.json CHANGELOG.md; do
    [ ! -e "$f" ] || leaked+="$f (enable_semantic_release=false)"$'\n'
  done
fi
[ -z "$leaked" ] || report "files a task would have deleted" <<<"${leaked%$'\n'}"

# Task scripts that would be emitted into a composed project.
hits=$(find . -path ./.git -prune -o \( -path ./tasks.py -o -path ./.scaf/post-copy.py \
  -o -name 'update-*-version.sh' \) -print)
[ -z "$hits" ] || echo "NOTE task scripts in output (parent must exclude):"$'\n'"$(sed 's/^/  /' <<<"$hits")"

[ $status -eq 0 ] && echo "OK compose-safe: $(basename "$child") $*"
exit $status
