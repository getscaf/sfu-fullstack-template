#!/usr/bin/env bash
# Regression checks for port-commit.sh: a failed apply exits nonzero, and path
# rewriting leaves hunk content unchanged. Usage: test-port-commit.sh
set -uo pipefail
tool=$(cd "$(dirname "$0")" && pwd)/port-commit.sh
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
g() { git -C "$1" -c user.email=t@t -c user.name=t "${@:2}"; }
fail=0

# Full stack repo: one commit adds a frontend file whose content looks like a patch path,
# and a file that will collide in the child.
mkdir -p $d/full/template/frontend; g $d/full init -q
echo base > $d/full/template/frontend/keep.txt; g $d/full add -A; g $d/full commit -qm base
printf 'a/template/frontend/input\n--- a/template/frontend/x\n' > $d/full/template/frontend/lit.txt
echo upstream > $d/full/template/frontend/collide.txt
g $d/full add -A; g $d/full commit -qm add
sha=$(git -C $d/full rev-parse HEAD)

# Case R1-8: payload must stay byte-identical, path must be rewritten.
mkdir -p $d/c1/template; g $d/c1 init -q; echo base > $d/c1/template/keep.txt; g $d/c1 add -A; g $d/c1 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c1 template/frontend/lit.txt >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && cmp -s $d/full/template/frontend/lit.txt $d/c1/template/lit.txt; then echo "PASS R1-8 payload preserved"; else echo "FAIL R1-8 rc=$rc content:"; cat $d/c1/template/lit.txt 2>&1 | sed 's/^/  /'; fail=1; fi

# Case R1-1: an added file that already exists in the child must not exit 0.
mkdir -p $d/c2/template; g $d/c2 init -q; echo child > $d/c2/template/collide.txt; g $d/c2 add -A; g $d/c2 commit -qm base
out=$(bash "$tool" $d/full $sha nextjs $d/c2 template/frontend/collide.txt 2>&1); rc=$?
if [ $rc -ne 0 ] && grep -q 'already exists' <<<"$out"; then echo "PASS R1-1 collision exits $rc with git's message"; else echo "FAIL R1-1 rc=$rc output:"; sed 's/^/  /' <<<"$out"; fail=1; fi

# Case R2-5: a mode-only change to a path with a space has only a `diff --git`
# header. The mapped path must change mode; the unmapped twin must not.
printf '#!/bin/sh\n' > "$d/full/template/frontend/launch script"; g $d/full add -A; g $d/full commit -qm script
chmod +x "$d/full/template/frontend/launch script"; g $d/full add -A; g $d/full commit -qm mode
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c3/template/frontend; g $d/c3 init -q
printf '#!/bin/sh\n' > "$d/c3/template/launch script"; printf '#!/bin/sh\n' > "$d/c3/template/frontend/launch script"
g $d/c3 add -A; g $d/c3 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c3 "template/frontend/launch script" >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && [ -x "$d/c3/template/launch script" ] && [ ! -x "$d/c3/template/frontend/launch script" ]; then echo "PASS R2-5 mode-only change hits the mapped path"; else echo "FAIL R2-5 rc=$rc mapped=$([ -x "$d/c3/template/launch script" ] && echo x || echo -) twin=$([ -x "$d/c3/template/frontend/launch script" ] && echo x || echo -)"; fail=1; fi

# Case R3-1: a pathspec the requested commit does not touch must port nothing,
# even when an ancestor commit touched that path.
echo other > $d/full/other.txt; g $d/full add -A; g $d/full commit -qm unrelated
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c4/template; g $d/c4 init -q; echo base > $d/c4/template/keep.txt; g $d/c4 add -A; g $d/c4 commit -qm base
out=$(bash "$tool" $d/full $sha nextjs $d/c4 template/frontend/lit.txt 2>&1); rc=$?
if [ $rc -eq 0 ] && grep -q 'nothing to port' <<<"$out" && [ -z "$(git -C $d/c4 status --porcelain)" ]; then echo "PASS R3-1 untouched path ports nothing"; else echo "FAIL R3-1 rc=$rc status: $(git -C $d/c4 status --porcelain | tr '\n' ' ')"; fail=1; fi

# Case R3-2: a quoted (non-ASCII) path must be rewritten in every header, so
# the content change lands on the mapped file, not its unmapped twin.
printf 'one\n' > "$d/full/template/frontend/café.txt"; g $d/full add -A; g $d/full commit -qm cafe
printf 'two\n' > "$d/full/template/frontend/café.txt"; g $d/full commit -qam cafe2
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c5/template/frontend; g $d/c5 init -q
printf 'one\n' > "$d/c5/template/café.txt"; printf 'one\n' > "$d/c5/template/frontend/café.txt"
g $d/c5 add -A; g $d/c5 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c5 "template/frontend/café.txt" >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && [ "$(cat "$d/c5/template/café.txt")" = two ] && [ "$(cat "$d/c5/template/frontend/café.txt")" = one ]; then echo "PASS R3-2 quoted path rewritten in all headers"; else echo "FAIL R3-2 rc=$rc mapped=$(cat "$d/c5/template/café.txt") twin=$(cat "$d/c5/template/frontend/café.txt")"; fail=1; fi

# Case R4-5: a pure rename between paths with spaces lands on the mapped paths.
printf 'same\n' > "$d/full/template/frontend/old name.txt"; g $d/full add -A; g $d/full commit -qm old
g $d/full mv "template/frontend/old name.txt" "template/frontend/new name.txt"; g $d/full commit -qm rename
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c6/template; g $d/c6 init -q; printf 'same\n' > "$d/c6/template/old name.txt"; g $d/c6 add -A; g $d/c6 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c6 template/frontend >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && [ -f "$d/c6/template/new name.txt" ] && [ ! -e "$d/c6/template/old name.txt" ]; then echo "PASS R4-5 rename with spaces lands on mapped paths"; else echo "FAIL R4-5 rc=$rc files: $(ls "$d/c6/template" | tr '\n' ' ')"; fail=1; fi

# Case R5-3: a commit message that quotes a diff header is not part of the patch.
echo note > $d/full/template/frontend/note.txt; g $d/full add -A
git -C $d/full -c user.email=t@t -c user.name=t commit -qm "add note" -m "diff --git a/x y b/z w"
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c7/template; g $d/c7 init -q; echo base > $d/c7/template/keep.txt; g $d/c7 add -A; g $d/c7 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c7 template/frontend/note.txt >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && [ "$(cat $d/c7/template/note.txt 2>/dev/null)" = note ]; then echo "PASS R5-3 commit message is not parsed as a header"; else echo "FAIL R5-3 rc=$rc"; fail=1; fi
# Case R13-6: a text hunk with non-UTF-8 bytes ports byte for byte.
printf 'caf\xe9\r\n' > $d/full/template/frontend/latin1.txt; g $d/full add -A; g $d/full commit -qm latin1
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c8/template; g $d/c8 init -q; echo base > $d/c8/template/keep.txt; g $d/c8 add -A; g $d/c8 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c8 template/frontend >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && cmp -s $d/full/template/frontend/latin1.txt $d/c8/template/latin1.txt; then echo "PASS R13-6 non-UTF-8 text ports byte for byte"
else echo "FAIL R13-6 rc=$rc"; fail=1; fi
# Case R14-1: a bare CR inside a hunk line must not start a new patch line.
printf 'first\rdiff --git a/template/frontend/in-body b/template/frontend/in-body\nend\n' > $d/full/template/frontend/cr.txt
g $d/full add -A; g $d/full commit -qm cr
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c9/template; g $d/c9 init -q; echo base > $d/c9/template/keep.txt; g $d/c9 add -A; g $d/c9 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c9 template/frontend >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && cmp -s $d/full/template/frontend/cr.txt $d/c9/template/cr.txt; then echo "PASS R14-1 bare CR in a hunk ports byte for byte"
else echo "FAIL R14-1 rc=$rc"; fail=1; fi
# Case R15-3: a child's apply.whitespace=fix must not change ported bytes.
printf 'x = 1  \n' > $d/full/template/frontend/ws.txt
g $d/full add -A; g $d/full commit -qm ws
sha=$(git -C $d/full rev-parse HEAD)
mkdir -p $d/c10/template; g $d/c10 init -q; g $d/c10 config apply.whitespace fix
echo base > $d/c10/template/keep.txt; g $d/c10 add -A; g $d/c10 commit -qm base
bash "$tool" $d/full $sha nextjs $d/c10 template/frontend >/dev/null 2>&1; rc=$?
if [ $rc -eq 0 ] && cmp -s $d/full/template/frontend/ws.txt $d/c10/template/ws.txt; then echo "PASS R15-3 apply.whitespace=fix does not change bytes"
else echo "FAIL R15-3 rc=$rc"; fail=1; fi
exit $fail
