#!/usr/bin/env bash
# End-to-end test of the driver + real `specify workflow` engine, with a fake agent.
# Covers all four methodology steps. Costs nothing; needs only uv (PyYAML on first run).
#   tests/e2e.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
trap 'echo; echo "(sandbox kept for inspection: $T)"' EXIT
cp -R "$SRC/." "$T/"; rm -rf "$T/.git" "$T/.sdd"
cd "$T"
git init -q -b main; git config user.email t@example.com; git config user.name tester
git add -A; git commit -qm baseline

export SDD_MANIFEST="$T/tests/features.e2e.yml"
export SPECKIT_INTEGRATION_COPILOT_EXECUTABLE="$T/tests/fake-copilot"
export FAKE_LOG="$T/fake.log"
sdd() { uv run --quiet tools/sdd.py "$@"; }

pass=0; fail=0
check() { if [ "$2" = "$3" ]; then echo "  ok    $1"; pass=$((pass+1)); else echo "  FAIL  $1: expected [$2] got [$3]"; fail=$((fail+1)); fi; }
st() { sdd status --json | python3 -c "import json,sys; r=[f for f in json.load(sys.stdin) if f['id']=='$1'][0]; print((r['status']+' '+r['detail']).strip())"; }
fdir() { echo "$T/.sdd/worktrees/$1/$(python3 -c "import json; print(json.load(open('$T/.sdd/worktrees/$1/.specify/feature.json'))['feature_directory'])")/"; }
logcount() { grep -c "$1" "$FAKE_LOG" || true; }

echo "== manifest"
check "phases and waves reported" "1" "$(sdd validate | grep -c 'P2 Experience: F-002, F-003')"

echo "== step 1: constitution (once)"
check "no feature may start before it" "blocked needs constitution" "$(st F-001)"
sdd constitution >/dev/null
check "constitution awaits its gate"   "awaiting constitution" "$(st C-0)"
check "roadmap was written in the same run" "1" "$(ls .sdd/worktrees/C-0/docs/roadmap.md | wc -l | tr -d ' ')"
sdd reject C-0 constitution -m "Add an observability principle." >/dev/null; sdd advance >/dev/null
check "feedback applied, gate re-opened" "awaiting constitution" "$(st C-0)"
check "amendment is in the constitution" "1" "$(grep -c 'Revised per reviewer' .sdd/worktrees/C-0/.specify/memory/constitution.md)"
sdd approve C-0 constitution >/dev/null; sdd advance >/dev/null
check "constitution merged and closed"  "closed" "$(st C-0)"
check "roadmap is on main"              "1" "$(ls docs/roadmap.md | wc -l | tr -d ' ')"
check "P1 feature is now ready"         "ready" "$(st F-001)"
check "P2 feature waits for phase P1"   "blocked needs P1" "$(st F-003)"

echo "== step 2: feature phase, F-001 (high risk: every gate manual)"
sdd start F-001 >/dev/null
check "stops at spec gate" "awaiting spec" "$(st F-001)"
check "spec pack lists the open question" "1" "$(grep -c 'NEEDS CLARIFICATION' .sdd/review/F-001/spec.md)"
if sdd approve F-001 spec >/dev/null 2>&1; then rc=0; else rc=1; fi
check "approve refused while a clarification marker is open" "1" "$rc"
sdd reject F-001 spec -m "Use Entra ID for sign-in." >/dev/null; sdd advance >/dev/null
check "feedback applied, spec gate re-opened" "awaiting spec" "$(st F-001)"
check "marker removed from spec.md" "0" "$(grep -c 'NEEDS CLARIFICATION' "$(fdir F-001)/spec.md" || true)"
check "feedback saved next to the spec" "1" "$(ls "$(fdir F-001)"review/spec-feedback-1.md | wc -l | tr -d ' ')"
sdd approve F-001 spec >/dev/null; sdd advance >/dev/null
check "plan gate (after checklist)" "awaiting plan" "$(st F-001)"
check "checklist was generated and resolved" "0" "$(grep -c '\[ \]' "$(fdir F-001)"checklists/ux.md || true)"
sdd approve F-001 plan >/dev/null; sdd advance >/dev/null
check "tasks gate is manual for high risk" "awaiting tasks" "$(st F-001)"
export FAKE_CONVERGE_GAP=1
sdd approve F-001 tasks >/dev/null; sdd advance >/dev/null
unset FAKE_CONVERGE_GAP
check "implement ran twice (converge found a gap)" "2" "$(logcount 'agent=speckit.implement cwd=F-001')"
check "converge ran twice"                         "2" "$(logcount 'agent=speckit.converge cwd=F-001')"
check "convergence phase present in tasks.md"      "1" "$(grep -c 'Convergence' "$(fdir F-001)/tasks.md")"
check "all tasks, incl. convergence, ticked"       "0" "$(grep -c '\[ \]' "$(fdir F-001)/tasks.md" || true)"
check "pr gate reached"    "awaiting pr" "$(st F-001)"
check "verification passed" "0" "$(cat .sdd/worktrees/F-001/.sdd-verify/verify.exit)"
sdd approve F-001 pr >/dev/null; sdd advance >/dev/null
check "run completed" "done ready to merge" "$(st F-001)"
check "committed on feature branch" "1" "$(git log --oneline sdd/F-001 | grep -c 'feat(F-001)')"

echo "== step 3: replanning (F-001 teaches a lesson, constitution is amended)"
export FAKE_AMEND=1
sdd merge F-001 >/dev/null
unset FAKE_AMEND
check "merged but not closed until replanned" "replanning awaiting replan" "$(st F-001)"
check "replan pack flags the amendment" "1" "$(grep -c 'constitution was amended' .sdd/review/R-F-001/replan.md)"
check "dependent waits for the phase barrier and F-001" "blocked needs P1,F-001" "$(st F-002)"
sdd approve R-F-001 replan >/dev/null; sdd advance >/dev/null
check "replan merged, F-001 closed" "closed" "$(st F-001)"
check "amendment reached main" "1" "$(grep -c 'shared error type is mandatory' .specify/memory/constitution.md)"
check "F-002 unblocked"        "ready" "$(st F-002)"
check "F-003 unblocked (phase P1 closed)" "ready" "$(st F-003)"

echo "== step 4: loop, F-002 (low risk: plan, tasks and an unamended replan auto-approve)"
sdd start F-002 >/dev/null
sdd approve F-002 spec --allow-open >/dev/null; sdd advance >/dev/null
check "ran straight through to the pr gate" "awaiting pr" "$(st F-002)"
sdd approve F-002 pr >/dev/null; sdd advance >/dev/null; sdd merge F-002 >/dev/null
check "F-002 closed with no human replan gate" "closed" "$(st F-002)"
check "plan, tasks and replan auto-approved" "3" "$(grep -c '"gate_auto_approved"' .sdd/audit.jsonl)"

echo "== F-003: unresolved checklist blocks auto-approval; failing tests are repaired"
FAKE_LEAVE_CHECKLIST=1 sdd start F-003 >/dev/null
FAKE_LEAVE_CHECKLIST=1 sdd approve F-003 spec --allow-open >/dev/null; FAKE_LEAVE_CHECKLIST=1 sdd advance >/dev/null
check "plan gate held despite low risk" "awaiting plan" "$(st F-003)"
check "pack shows the open checklist item" "1" "$(grep -c 'CHK002' .sdd/review/F-003/plan.md)"
sdd approve F-003 plan >/dev/null; FAKE_BREAK_TESTS=1 sdd advance >/dev/null
check "repair prompt ran"          "1" "$(logcount 'agent=none.*fix-failures')"
check "reverified green after fix" "0" "$(cat .sdd/worktrees/F-003/.sdd-verify/verify.exit)"
check "pr gate reached"            "awaiting pr" "$(st F-003)"

echo "== audit trail"
check "both rejections logged" "2" "$(grep -c '"event": "rejected"' .sdd/audit.jsonl)"

echo; echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
