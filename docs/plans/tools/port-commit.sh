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

here=$(cd "$(dirname "$0")" && pwd)

# OLD_PREFIX=NEW_PREFIX path maps, applied to patch headers only.
case $kind in
  django) maps=() ;;
  nextjs) maps=(template/frontend/=template/) ;;
  argocd) maps=(template/argocd/=template/k8s/argocd/
                template/bootstrap-cluster/argocd.yaml=template/k8s/argocd/bootstrap/argocd.yaml) ;;
  talos)  maps=(template/terraform/prod/=template/terraform/production/
                template/bootstrap-cluster/prod/=template/bootstrap-cluster/production/) ;;
  semrel) maps=() ;;
  *) echo "unknown child kind: $kind" >&2; exit 2 ;;
esac

patch=$(mktemp)
trap 'rm -f "$patch"' EXIT
# Diff exactly SHA against its parent (`format-patch -1 SHA -- PATH` would pick
# the newest ancestor that touched PATH). A raw diff, not a format-patch email,
# so the commit message never reaches the header parser. The port queues
# contain no merge commits.
git -C "$full" -c diff.noprefix=false -c diff.mnemonicPrefix=false diff \
  --binary --no-color --no-ext-diff -M --src-prefix=a/ --dst-prefix=b/ \
  "${sha}^" "$sha" -- "${pathspec[@]}" |
  python3 -I "$here/rewrite_patch_paths.py" "${maps[@]}" >"$patch"

if [ ! -s "$patch" ] || ! grep -q '^diff --git' "$patch"; then
  echo "nothing to port for $sha in ${pathspec[*]}" >&2
  exit 0
fi

cd "$child"
# --whitespace=nowarn everywhere: a child's apply.whitespace=fix would
# otherwise rewrite hunk bytes and still report a clean apply.
if git apply --check --whitespace=nowarn "$patch" 2>/dev/null; then
  git apply --whitespace=nowarn "$patch"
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
