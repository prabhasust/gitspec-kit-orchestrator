#!/usr/bin/env bash
# End-to-end test of the driver in a GOVERNED repository: one with the governed SDD library
# installed (governance/scripts/check_gate.py). Real `specify workflow` engine, fake agent,
# and the library's own gate checker as the judge.
#   SDD_LIBRARY=/path/to/speckit-governed-sdd-library tests/e2e-governed.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
LIB="${SDD_LIBRARY:-$SRC/../SRIH/stakeholder-management-rih/speckit-governed-sdd-library}"
[ -f "$LIB/tools/install_into_repo.py" ] || { echo "skipped: governed SDD library not found (set SDD_LIBRARY)"; exit 0; }

T="$(mktemp -d)"
trap 'echo; echo "(sandbox kept for inspection: $T)"' EXIT
cp -R "$SRC/." "$T/"; rm -rf "$T/.git" "$T/.sdd"
cd "$T"
git init -q -b main; git config user.email t@example.com; git config user.name "Jane Reviewer"
python3 "$LIB/tools/install_into_repo.py" --target "$T" >/dev/null
git add -A; git commit -qm baseline

export SDD_MANIFEST="$T/tests/features.e2e.yml"
export SPECKIT_INTEGRATION_COPILOT_EXECUTABLE="$T/tests/fake-copilot"
export FAKE_LOG="$T/fake.log"
unset SDD_APPROVER_GITHUB SDD_APPROVER_NAME || true
sdd() { uv run --quiet tools/sdd.py "$@"; }
# The library's own checker decides whether a gate holds. Run it in the given checkout.
gate() { local dir="$1"; shift; if (cd "$dir" && uv run --quiet --with pyyaml python governance/scripts/check_gate.py "$@" >/dev/null 2>&1); then echo pass; else echo fail; fi; }
rc() { if "$@" >/dev/null 2>&1; then echo 0; else echo 1; fi; }

pass=0; fail=0
check() { if [ "$2" = "$3" ]; then echo "  ok    $1"; pass=$((pass+1)); else echo "  FAIL  $1: expected [$2] got [$3]"; fail=$((fail+1)); fi; }
st() { sdd status --json | python3 -c "import json,sys; r=[f for f in json.load(sys.stdin) if f['id']=='$1'][0]; print((r['status']+' '+r['detail']).strip())"; }
wt() { echo "$T/.sdd/worktrees/$1"; }
logcount() { grep -c "$1" "$FAKE_LOG" || true; }

echo "== G0: the baseline must be approved before the constitution"
check "constitution refused without G0" "1" "$(rc sdd constitution)"
mkdir -p governance/baseline governance/approvals/project
printf '# Functional specification\nFS-CAP-01 A user can sign in.\n' > governance/baseline/functional-spec.md
hash=$(shasum -a 256 governance/baseline/functional-spec.md | cut -d' ' -f1)
printf '| Input | Path | Version | Owner | Approved date | SHA-256 |\n|---|---|---|---|---|---|\n| Functional | governance/baseline/functional-spec.md | 1.0 | PO | 2026-12-01 | %s |\n' "$hash" > governance/baseline/BASELINE-MANIFEST.md
mhash=$(shasum -a 256 governance/baseline/BASELINE-MANIFEST.md | cut -d' ' -f1)
printf 'gate: G0\nfeature: project\ndecision: approved\napprover: "Pat Owner"\napprover_github: "pat-owner"\nrole: product-owner\ndate: "2026-12-01"\nartifacts:\n  - path: governance/baseline/BASELINE-MANIFEST.md\n    sha256: "%s"\n' "$mhash" > governance/approvals/project/G0.yaml
git add -A; git commit -qm "baseline approved (G0)"
check "G0 holds" "pass" "$(gate "$T" --gate G0 --baseline)"

echo "== G1: the agent drafts; a person's approval puts the constitution in force"
sdd constitution >/dev/null
check "constitution awaits its gate" "awaiting constitution" "$(st C-0)"
check "agent wrote a draft" "1" "$(ls "$(wt C-0)/governance/packs/constitution/constitution.draft.md" | wc -l | tr -d ' ')"
check "agent did not touch the constitution" "0" "$(cd "$(wt C-0)" && git status --porcelain .specify/memory | wc -l | tr -d ' ')"
check "approve refused with no GitHub login" "1" "$(rc sdd approve C-0 constitution)"
check "approve refused for an agent account" "1" "$(rc sdd approve C-0 constitution --by copilot-agent)"
sdd approve C-0 constitution --by jane-reviewer --name "Jane Reviewer" >/dev/null
check "draft copied into place" "1" "$(grep -c 'Project Constitution' "$(wt C-0)/.specify/memory/constitution.md")"
check "G1 holds in the run's checkout" "pass" "$(gate "$(wt C-0)" --gate G1)"
sdd advance >/dev/null
check "constitution merged and closed" "closed" "$(st C-0)"
check "G0 and G1 hold on main" "pass" "$(gate "$T" --gate G0 --gate G1)"

export SDD_APPROVER_GITHUB=jane-reviewer SDD_APPROVER_NAME="Jane Reviewer"
echo "== foundation F-001: each approval writes the library record"
sdd start F-001 >/dev/null
sdd reject F-001 spec -m "Use Entra ID for sign-in." >/dev/null; sdd advance >/dev/null
check "G2 fails before the spec is approved" "fail" "$(gate "$(wt F-001)" --gate G2)"
sdd approve F-001 spec >/dev/null
check "G2 holds once a person approves" "pass" "$(gate "$(wt F-001)" --gate G2)"
sdd advance >/dev/null
check "plan gate" "awaiting plan" "$(st F-001)"
sdd approve F-001 plan >/dev/null
check "G3 holds" "pass" "$(gate "$(wt F-001)" --gate G3)"
sdd advance >/dev/null
check "tasks gate" "awaiting tasks" "$(st F-001)"
sdd approve F-001 tasks >/dev/null
check "G4 holds" "pass" "$(gate "$(wt F-001)" --gate G4)"

echo "== tasks appended by converge wait for a person"
export FAKE_CONVERGE_GAP=1
sdd advance >/dev/null
unset FAKE_CONVERGE_GAP
check "run stops at the convergence gate" "awaiting convergence" "$(st F-001)"
check "implement ran once so far" "1" "$(logcount 'agent=speckit.implement cwd=F-001')"
check "G4 is stale (tasks.md changed after approval)" "fail" "$(gate "$(wt F-001)" --gate G4)"
sdd approve F-001 convergence >/dev/null
check "G4 holds again for the new tasks" "pass" "$(gate "$(wt F-001)" --gate G4)"
sdd advance >/dev/null
check "second implement round ran" "2" "$(logcount 'agent=speckit.implement cwd=F-001')"
check "pr gate" "awaiting pr" "$(st F-001)"
sdd approve F-001 pr >/dev/null
check "whole chain G0 to G5 holds" "pass" "$(gate "$(wt F-001)" --gate G5)"
sdd advance >/dev/null
check "feature done" "done ready to merge" "$(st F-001)"

echo "== replanning proposes an amendment; it never edits the constitution"
export FAKE_AMEND=1
sdd merge F-001 >/dev/null
unset FAKE_AMEND
check "approval records are on main" "pass" "$(gate "$T" --feature 001 --gate G5)"
check "replan waits for a person" "awaiting replan" "$(st R-F-001)"
check "constitution not edited by the agent" "0" "$(grep -c 'Amendment' "$(wt R-F-001)/.specify/memory/constitution.md" || true)"
sdd approve R-F-001 replan >/dev/null
check "approved amendment is in force" "1" "$(grep -c 'Amendment' "$(wt R-F-001)/.specify/memory/constitution.md")"
check "G1 re-recorded for the amended constitution" "pass" "$(gate "$(wt R-F-001)" --gate G1)"
sdd advance >/dev/null
check "F-001 closed" "closed" "$(st F-001)"
check "G1 holds on main after the amendment" "pass" "$(gate "$T" --gate G1)"

echo "== nothing is auto-approved, whatever the risk tier"
sdd start F-002 >/dev/null
sdd reject F-002 spec -m "Use Entra ID for sign-in." >/dev/null; sdd advance >/dev/null
sdd approve F-002 spec >/dev/null; sdd advance >/dev/null
check "low-risk plan gate is manual" "awaiting plan" "$(st F-002)"
sdd approve F-002 plan >/dev/null; sdd advance >/dev/null
check "low-risk tasks gate is manual" "awaiting tasks" "$(st F-002)"
sdd approve F-002 tasks >/dev/null; sdd advance >/dev/null
check "no convergence gap: straight to the pr gate" "awaiting pr" "$(st F-002)"
check "no feature gate was auto-approved" "0" "$(grep 'gate_auto_approved' .sdd/audit.jsonl | grep -vc '"gate": "replan"' || true)"

echo
echo "passed=$pass failed=$fail"
[ "$fail" = "0" ]
