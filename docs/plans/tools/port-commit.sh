#!/usr/bin/env bash
# Apply one full stack commit to a child template checkout, with path rewriting.
# Usage: port-commit.sh FULLSTACK_REPO SHA CHILD_KIND CHILD_REPO [PATHSPEC...]
# CHILD_KIND: django | nextjs | argocd | talos | semrel
# Leaves *.rej files for hunks that do not apply. Does not commit.
set -euo pipefail

full=$1 sha=$2 kind=$3 child=$4
shift 4
pathspec=("${@:-template}")

case $kind in
  django) rewrite='' ;;
  nextjs) rewrite='s#(a|b)/template/frontend/#\1/template/#g' ;;
  argocd) rewrite='s#(a|b)/template/argocd/#\1/template/k8s/argocd/#g; s#(a|b)/template/bootstrap-cluster/argocd\.yaml#\1/template/k8s/argocd/bootstrap/argocd.yaml#g' ;;
  talos)  rewrite='s#(a|b)/template/terraform/prod/#\1/template/terraform/production/#g; s#(a|b)/template/bootstrap-cluster/prod/#\1/template/bootstrap-cluster/production/#g' ;;
  semrel) rewrite='' ;;
  *) echo "unknown child kind: $kind" >&2; exit 2 ;;
esac

patch=$(mktemp)
trap 'rm -f "$patch"' EXIT
git -C "$full" format-patch -1 --stdout "$sha" -- "${pathspec[@]}" |
  if [ -n "$rewrite" ]; then sed -E "$rewrite"; else cat; fi >"$patch"

if [ ! -s "$patch" ] || ! grep -q '^diff --git' "$patch"; then
  echo "nothing to port for $sha in ${pathspec[*]}" >&2
  exit 0
fi

cd "$child"
if git apply --check "$patch" 2>/dev/null; then
  git apply "$patch"
  echo "applied cleanly"
else
  git apply --reject --whitespace=nowarn "$patch" 2>/dev/null || true
  echo "partial: resolve these by hand, then delete them:" >&2
  find . -name '*.rej' -not -path './.git/*' | sed 's/^/  /' >&2
fi
