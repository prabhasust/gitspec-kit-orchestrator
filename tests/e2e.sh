#!/usr/bin/env bash
# End-to-end test of the driver + real `specify workflow` engine, with a fake agent.
# Covers the constitution, waves with foundation iterations, entry checks, per-feature
# replanning and wave-boundary replanning. Costs nothing; needs only uv (PyYAML on first run).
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
audit_count() { grep -c "$1" .sdd/audit.jsonl || true; }

echo "== manifest"
check "each wave shows its foundation" "2" "$(sdd validate | grep -c 'foundation: F-00')"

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

echo "== wave W1: foundation first"
check "W1 foundation is ready"                  "ready" "$(st F-001)"
check "W1 feature waits for its foundation"     "blocked needs F-001" "$(st F-002)"
check "W2 foundation waits for wave W1"         "blocked needs W1" "$(st F-003)"
check "W2 feature waits for wave W1 too"        "blocked needs W1,F-003" "$(st F-004)"

echo "== foundation F-001 (high risk: every gate manual)"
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
sdd approve F-001 pr >/dev/null; sdd advance >/dev/null
check "run completed" "done ready to merge" "$(st F-001)"

echo "== per-feature replanning (F-001 teaches a lesson, constitution is amended)"
export FAKE_AMEND=1
sdd merge F-001 >/dev/null
unset FAKE_AMEND
check "merged but not closed until replanned" "replanning awaiting replan" "$(st F-001)"
check "replan pack flags the amendment" "1" "$(grep -c 'constitution was amended' .sdd/review/R-F-001/replan.md)"
check "wave feature still blocked" "blocked needs F-001" "$(st F-002)"
sdd approve R-F-001 replan >/dev/null; sdd advance >/dev/null
check "F-001 closed" "closed" "$(st F-001)"
check "amendment reached main" "1" "$(grep -c 'shared error type is mandatory' .specify/memory/constitution.md)"

echo "== wave entry check (W1)"
check "foundation closed but entry check not yet run" "blocked needs entry-check" "$(st F-002)"
sdd start F-002 >/dev/null
check "entry check ran and passed on start" "1" "$(audit_count '"wave_entry_check", "feature": "W1", "rc": 0')"
check "W1 feature started after the check" "awaiting spec" "$(st F-002)"

echo "== W1 feature F-002 (low risk): unresolved checklist blocks auto-approval; failing tests repaired"
FAKE_LEAVE_CHECKLIST=1 sdd approve F-002 spec --allow-open >/dev/null; FAKE_LEAVE_CHECKLIST=1 sdd advance >/dev/null
check "plan gate held despite low risk" "awaiting plan" "$(st F-002)"
check "pack shows the open checklist item" "1" "$(grep -c 'CHK002' .sdd/review/F-002/plan.md)"
sdd approve F-002 plan >/dev/null; FAKE_BREAK_TESTS=1 sdd advance >/dev/null
check "repair prompt ran"          "1" "$(logcount 'agent=none.*fix-failures')"
check "reverified green after fix" "0" "$(cat .sdd/worktrees/F-002/.sdd-verify/verify.exit)"
check "tasks gate auto-approved"   "awaiting pr" "$(st F-002)"
sdd approve F-002 pr >/dev/null; sdd advance >/dev/null; sdd merge F-002 >/dev/null
check "F-002 closed with no human replan gate" "closed" "$(st F-002)"
check "tasks and replan auto-approved" "2" "$(audit_count '"gate_auto_approved"')"

echo "== wave-boundary replan (W1 fully closed)"
check "wave replan started automatically" "awaiting replan" "$(st R-W1)"
check "wave replan gate is always manual (constitution unchanged)" "0" "$(grep -c 'constitution was amended' .sdd/review/R-W1/replan.md || true)"
check "next wave's foundation is held until it closes" "blocked needs W1" "$(st F-003)"
sdd approve R-W1 replan >/dev/null; sdd advance >/dev/null
check "wave W1 closed" "closed" "$(st R-W1)"
check "next wave's foundation is now ready" "ready" "$(st F-003)"

echo "== wave W2: foundation F-003 (low risk, but a foundation keeps plan and tasks manual)"
sdd start F-003 >/dev/null
sdd approve F-003 spec --allow-open >/dev/null; sdd advance >/dev/null
check "plan gate manual for a foundation" "awaiting plan" "$(st F-003)"
sdd approve F-003 plan >/dev/null; sdd advance >/dev/null
check "tasks gate manual for a foundation" "awaiting tasks" "$(st F-003)"
sdd approve F-003 tasks >/dev/null; sdd advance >/dev/null
check "pr gate" "awaiting pr" "$(st F-003)"
sdd approve F-003 pr >/dev/null; sdd advance >/dev/null; sdd merge F-003 >/dev/null
check "F-003 closed (unamended replan auto-approved)" "closed" "$(st F-003)"

echo "== wave W2 entry check fails, then a human signs it off"
check "wave feature blocked on the entry check" "blocked needs entry-check" "$(st F-004)"
check "failed check starts nothing" "1" "$(sdd start 2>&1 | grep -c 'entry check FAILED')"
check "still blocked"               "blocked needs entry-check" "$(st F-004)"
sdd wave-check W2 --accept >/dev/null
check "sign-off unblocks the feature" "ready" "$(st F-004)"
check "sign-off is audited"           "1" "$(audit_count 'wave_entry_accepted')"

echo "== audit trail"
check "both rejections logged" "2" "$(audit_count '"event": "rejected"')"

echo; echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
