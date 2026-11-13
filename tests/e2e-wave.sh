#!/usr/bin/env bash
# End-to-end test of the guided `sdd wave <id>` command, with a fake agent.
#  - Interactive path: run under a real pseudo-terminal that answers every prompt.
#  - Non-interactive path: --no-prompt rounds, approvals made from "another terminal".
#   tests/e2e-wave.sh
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
awaiting() { sdd status --json | python3 -c "import json,sys; [print(r['id'],r['detail']) for r in json.load(sys.stdin) if r['status']=='awaiting']"; }
line_of() { grep -n "$1" .sdd/audit.jsonl | head -1 | cut -d: -f1; }

echo "== guardrails"
if out=$(sdd wave W2 --no-prompt 2>&1); then rc=0; else rc=$?; fi
check "a later wave refuses to start before the earlier one closes" "1" "$(echo "$out" | grep -c 'earlier wave(s) not closed: W1')"
if out=$(sdd wave W1 --no-prompt 2>&1); then rc=0; else rc=$?; fi
check "no constitution: tells you what to do, does not guess" "1" "$(echo "$out" | grep -c 'constitution is not defined')"
if sdd wave NOPE --no-prompt >/dev/null 2>&1; then rc=0; else rc=1; fi
check "unknown wave is rejected" "1" "$rc"

echo "== interactive: one command, wave W1 end to end (constitution, foundation, feature, replans)"
python3 tests/pty_drive.py "$T/w1.txt" -- uv run --quiet tools/sdd.py wave W1 || true
check "wave reported complete"                "1" "$(grep -c 'Wave W1 is complete' w1.txt)"
check "constitution closed"                   "closed" "$(st C-0)"
check "foundation F-001 closed"               "closed" "$(st F-001)"
check "wave feature F-002 closed"             "closed" "$(st F-002)"
check "wave replan closed"                    "closed" "$(st R-W1)"
check "foundation started before the feature" "1" "$([ "$(line_of '"event": "start", "feature": "F-001"')" -lt "$(line_of '"event": "start", "feature": "F-002"')" ] && echo 1 || echo 0)"
check "entry check ran before the feature"    "1" "$([ "$(line_of 'wave_entry_check')" -lt "$(line_of '"event": "start", "feature": "F-002"')" ] && echo 1 || echo 0)"
check "open clarification markers needed an explicit accept" "1" "$([ "$(grep -c 'Accept them anyway' w1.txt)" -ge 1 ] && echo 1 || echo 0)"
check "merge was asked for, not assumed"      "1" "$([ "$(grep -c 'Merge into the base branch' w1.txt)" -ge 2 ] && echo 1 || echo 0)"
check "F-001's gates were all shown (spec, plan, tasks, pr)" "4" "$(grep -c 'F-001 is waiting for you at the' w1.txt)"
check "constitution gate was shown"           "1" "$(grep -c 'C-0 is waiting for you at the constitution gate' w1.txt)"
check "W2 foundation unlocked but not started by `wave W1`" "ready" "$(st F-003)"

echo "== non-interactive: wave W2 in rounds, approvals made elsewhere, auto-merge"
out=$(sdd wave W2 --no-prompt --auto-merge 2>&1)
check "foundation F-003 started and is waiting" "awaiting spec" "$(st F-003)"
check "output lists what awaits the human"      "1" "$(echo "$out" | grep -c 'Waiting on you')"
check "wave feature F-004 not started yet"      "blocked needs F-003" "$(st F-004)"

signed=0
for i in $(seq 1 40); do
  out=$(sdd wave W2 --no-prompt --auto-merge 2>&1 || true)
  if echo "$out" | grep -q 'Wave W2 is complete'; then break; fi
  if echo "$out" | grep -q 'entry check FAILED' && [ "$signed" = 0 ]; then
    sdd wave-check W2 --accept >/dev/null; signed=1; continue
  fi
  awaiting | while read -r id gate; do sdd approve "$id" "$gate" --allow-open >/dev/null; done
done
check "entry check failure surfaced, then a human signed it off" "1" "$signed"
check "wave W2 complete"          "1" "$(echo "$out" | grep -c 'Wave W2 is complete')"
check "foundation F-003 closed"   "closed" "$(st F-003)"
check "wave feature F-004 closed" "closed" "$(st F-004)"
check "wave replan R-W2 closed"   "closed" "$(st R-W2)"
check "foundation gates were manual (plan and tasks approved by a human)" "2" "$(grep -c '"event": "approved", "feature": "F-003", "gate": "\(plan\|tasks\)"' .sdd/audit.jsonl)"

echo; echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ]
