#!/usr/bin/env bash
# Render a child template the way Scaf Compose does (Copier 8.1.0, tasks
# skipped) and report what would leak into a composed project.
#
# Usage: check-compose-safe.sh CHILD_REPO [--absent PATH]... [--present PATH]... [key=value ...]
#
# Generic checks: placeholders a task was meant to fill in, unrendered copier
# variables. Which optional files a render cell must or must not emit is
# child-specific, so the caller states it with --absent and --present (one
# render cell per call). Exit 0 when compose-safe, 1 otherwise.
#
# Copier renders the current checkout of CHILD_REPO, including uncommitted
# changes. Record baselines from a clean checkout.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
child=$(cd "$1" && pwd)
shift
absent=() present=() answers=()
while [ $# -gt 0 ]; do
  case $1 in
    --absent) absent+=("$2"); shift 2 ;;
    --present) present+=("$2"); shift 2 ;;
    *) answers+=("$1"); shift ;;
  esac
done
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT

# Same runtime pins as Scaf (getscaf/scaf#564 requirements-runtime.in).
uv run --quiet --no-project --python 3.12 --with 'copier==8.1.0' --with 'pyyaml-include<2' \
  --with 'pyyaml==6.0.2' --with 'jinja2==3.1.6' --with 'pathspec<2' --with 'plumbum<3' \
  --with 'questionary<3' --with 'prompt-toolkit<4' --with jinja2-ansible-filters \
  python -I "$here/render_no_tasks.py" "$child" "$out/p" "${answers[@]}" >"$out/err" 2>&1 || {
  echo "FAIL render under Copier 8.1.0:"; sed 's/^/  /' "$out/err"; exit 1; }

cd "$out/p"
status=0
report() { echo "FAIL $1:"; sed -n '1,20s/^/  /p'; status=1; }

# Placeholders a task was meant to fill in, in contents and in paths.
placeholder='__[A-Z][A-Z0-9_]{2,}__'
allowed='__(init|main|name|file|doc|all|version|future|APOLLO_STATE)__'
hits=$( { grep -rnoE "$placeholder" . --exclude-dir=.git --exclude-dir=node_modules || true
  find . \( -path ./.git -o -name node_modules \) -prune -o -print \
    | grep -E "$placeholder" | sed 's/$/: in path/' || true; } | grep -vE "$allowed" || true)
[ -z "$hits" ] || report "task placeholders left in output" <<<"$hits"

# Copier variables that did not render, in contents and in paths. A scanner,
# not grep: it skips quoted strings, so "}" or "%}" in a literal cannot end the
# expression early, and it follows expressions across lines.
# Exit 0 means the scan completed; anything else (missing scanner, unreadable
# file) fails the check instead of passing an incomplete scan.
hits=$(python3 -I "$here/find_copier_exprs.py" .) || {
  echo "FAIL could not scan for unrendered copier variables (see error above)"; exit 2; }
[ -z "$hits" ] || report "unrendered copier variables" <<<"$hits"

# Caller's expectations for this render cell.
hits=""
# -L too: -e follows symlinks, so a dangling emitted link would look absent.
for p in "${absent[@]}"; do { [ -e "$p" ] || [ -L "$p" ]; } && hits+="$p exists, expected absent"$'\n'; done
for p in "${present[@]}"; do [ -e "$p" ] || [ -L "$p" ] || hits+="$p missing, expected present"$'\n'; done
[ -z "$hits" ] || report "render cell expectations" <<<"${hits%$'\n'}"

# Task scripts that would be emitted into a composed project.
hits=$(find . -path ./.git -prune -o \( -path ./tasks.py -o -path ./.scaf/post-copy.py \
  -o -name 'update-*-version.sh' \) -print)
[ -z "$hits" ] || echo "NOTE task scripts in output (parent must exclude):"$'\n'"$(sed 's/^/  /' <<<"$hits")"

[ $status -eq 0 ] && echo "OK compose-safe: $(basename "$child") ${answers[*]}"
exit $status
