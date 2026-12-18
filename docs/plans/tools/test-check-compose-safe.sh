#!/usr/bin/env bash
# Regression tests for check-compose-safe.sh against a scratch template.
# Each render takes 30–120 s (uv + Copier 8.1.0).
set -uo pipefail
tool="$(cd "$(dirname "$0")" && pwd)/check-compose-safe.sh"
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
fail=0

# Case R6-5: an emitted dangling symlink is an existing entry.
mkdir -p "$d/t/template"
printf '_subdirectory: template\n_preserve_symlinks: true\n' > "$d/t/copier.yml"
ln -s does-not-exist "$d/t/template/optional-link"
git -C "$d/t" init -q; git -C "$d/t" add -A
git -C "$d/t" -c user.email=t@t -c user.name=t commit -qm base
bash "$tool" "$d/t" --absent optional-link >/dev/null 2>&1; absent_rc=$?
bash "$tool" "$d/t" --present optional-link >/dev/null 2>&1; present_rc=$?
if [ $absent_rc -eq 1 ] && [ $present_rc -eq 0 ]; then echo "PASS R6-5 dangling symlink counts as present"
else echo "FAIL R6-5 --absent rc=$absent_rc (want 1) --present rc=$present_rc (want 0)"; fail=1; fi
# Case R7-4: an unrendered Copier expression in an output path must fail even
# when file contents are clean.
mkdir -p "$d/n/template"
printf '_subdirectory: template\n' > "$d/n/copier.yml"
echo clean > "$d/n/template/{% raw %}{{ copier__project_slug }}{% endraw %}.txt"
git -C "$d/n" init -q; git -C "$d/n" add -A
git -C "$d/n" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/n" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'copier__project_slug' <<<"$out"; then echo "PASS R7-4 Copier expression in a path fails"
else echo "FAIL R7-4 rc=$rc (want 1)"; sed 's/^/  /' <<<"$out"; fail=1; fi
exit $fail
