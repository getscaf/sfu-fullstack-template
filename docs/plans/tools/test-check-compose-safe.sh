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
# Case R8-5: a wrapped or filtered Copier expression, in a path and in contents.
mkdir -p "$d/w/template"
printf '_subdirectory: template\n' > "$d/w/copier.yml"
# No .jinja suffix: Copier copies the body as is, but renders the file name.
echo '{{ (copier__project_slug) | upper }}' > "$d/w/template/body.txt"
echo clean > "$d/w/template/{% raw %}{{ (copier__project_slug) }}{% endraw %}.txt"
git -C "$d/w" init -q; git -C "$d/w" add -A
git -C "$d/w" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/w" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'body.txt' <<<"$out" && grep -q '(copier__project_slug)' <<<"$out"; then echo "PASS R8-5 wrapped expressions fail in paths and contents"
else echo "FAIL R8-5 rc=$rc (want 1, both hits)"; sed 's/^/  /' <<<"$out"; fail=1; fi
# Case R9-5: a Copier expression split across lines.
mkdir -p "$d/m/template"
printf '_subdirectory: template\n' > "$d/m/copier.yml"
printf '{{\n  (copier__project_slug) | upper\n}}\n' > "$d/m/template/body.txt"
git -C "$d/m" init -q; git -C "$d/m" add -A
git -C "$d/m" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/m" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'body.txt' <<<"$out"; then echo "PASS R9-5 multiline expression fails"
else echo "FAIL R9-5 rc=$rc (want 1)"; sed 's/^/  /' <<<"$out"; fail=1; fi
# Case R10-3: delimiter characters inside a string literal of the expression.
mkdir -p "$d/q/template"
printf '_subdirectory: template\n' > "$d/q/copier.yml"
printf '%s\n' '{{ "{}".format(copier__project_slug) }}' > "$d/q/template/body.txt"
echo clean > "$d/q/template/{% raw %}{{ \"%}\".format(copier__project_slug) }}{% endraw %}.txt"
git -C "$d/q" init -q; git -C "$d/q" add -A
git -C "$d/q" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/q" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'body.txt' <<<"$out" && grep -q '\.format(copier__project_slug) }}\.txt' <<<"$out"; then echo "PASS R10-3 delimiters inside strings fail in paths and contents"
else echo "FAIL R10-3 rc=$rc (want 1, both hits)"; sed 's/^/  /' <<<"$out"; fail=1; fi
# Case R11-2: braces of nested containers inside the expression.
mkdir -p "$d/b/template"
printf '_subdirectory: template\n' > "$d/b/copier.yml"
printf '%s\n' '{{ dict({"outer":{}}, slug=copier__project_slug) }}' > "$d/b/template/body.txt"
git -C "$d/b" init -q; git -C "$d/b" add -A
git -C "$d/b" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/b" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'body.txt' <<<"$out"; then echo "PASS R11-2 nested braces do not end the expression"
else echo "FAIL R11-2 rc=$rc (want 1)"; sed 's/^/  /' <<<"$out"; fail=1; fi

# Case R11-1: a scan that cannot run must fail the check, not pass it.
mkdir -p "$d/novendor"
cp "$(dirname "$tool")/check-compose-safe.sh" "$(dirname "$tool")/render_no_tasks.py" "$d/novendor/"
out=$(bash "$d/novendor/check-compose-safe.sh" "$d/b" 2>&1); rc=$?
if [ $rc -ne 0 ] && ! grep -q '^OK compose-safe' <<<"$out"; then echo "PASS R11-1 missing scanner fails the check"
else echo "FAIL R11-1 rc=$rc (want non-zero, no OK)"; sed 's/^/  /' <<<"$out"; fail=1; fi
# Case R12-3: a task placeholder in an output path, with clean contents.
mkdir -p "$d/p/template"
printf '_subdirectory: template\n' > "$d/p/copier.yml"
echo clean > "$d/p/template/runtime-__NODE_LTS_VERSION__.txt"
git -C "$d/p" init -q; git -C "$d/p" add -A
git -C "$d/p" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/p" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'runtime-__NODE_LTS_VERSION__.txt' <<<"$out"; then echo "PASS R12-3 placeholder in a path fails"
else echo "FAIL R12-3 rc=$rc (want 1)"; sed 's/^/  /' <<<"$out"; fail=1; fi
# Case R13-4: an allowed token next to a real placeholder in a path.
mkdir -p "$d/a/template"
printf '_subdirectory: template\n' > "$d/a/copier.yml"
echo clean > "$d/a/template/__APOLLO_STATE__-__NODE_LTS_VERSION__.txt"
git -C "$d/a" init -q; git -C "$d/a" add -A
git -C "$d/a" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/a" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q '__NODE_LTS_VERSION__' <<<"$out"; then echo "PASS R13-4 allowed token does not hide a placeholder"
else echo "FAIL R13-4 rc=$rc (want 1)"; sed 's/^/  /' <<<"$out"; fail=1; fi
# Case R15-4: a placeholder in a text file that is not valid UTF-8.
mkdir -p "$d/l/template"
printf '_subdirectory: template\n' > "$d/l/copier.yml"
printf 'caf\xe9 __NODE_LTS_VERSION__\n' > "$d/l/template/latin1.txt"
git -C "$d/l" init -q; git -C "$d/l" add -A
git -C "$d/l" -c user.email=t@t -c user.name=t commit -qm base
out=$(bash "$tool" "$d/l" 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'latin1.txt.*__NODE_LTS_VERSION__' <<<"$out"; then echo "PASS R15-4 non-UTF-8 text is scanned"
else echo "FAIL R15-4 rc=$rc (want 1)"; sed 's/^/  /' <<<"$out"; fail=1; fi
exit $fail
