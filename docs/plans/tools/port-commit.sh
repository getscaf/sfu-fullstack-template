#!/usr/bin/env bash
# Apply one full stack commit to a child template checkout, with path rewriting.
# Usage: port-commit.sh FULLSTACK_REPO SHA CHILD_KIND CHILD_REPO [PATHSPEC...]
# CHILD_KIND: django | nextjs | argocd | talos | semrel
# Leaves *.rej files for hunks that do not apply. Does not commit.
# Exit 0: applied cleanly or nothing to port. Exit 1: incomplete; read git's
# messages and any listed .rej files. Exit 2: usage error.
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
  # Keep git's diagnostics: some failures (for example "already exists in
  # working directory") apply nothing and leave no .rej file.
  git apply --reject --whitespace=nowarn "$patch" >&2 || true
  rejects=$(find . -name '*.rej' -not -path './.git/*')
  if [ -n "$rejects" ]; then
    echo "incomplete: resolve these by hand, then delete them:" >&2
    sed 's/^/  /' <<<"$rejects" >&2
  else
    echo "incomplete: git could not apply part of the patch and left no .rej file; see the messages above" >&2
  fi
  exit 1
fi
