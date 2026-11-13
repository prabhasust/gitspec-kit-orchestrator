# SDD factory: Spec Kit + AIDLC gates for a backlog of features

A thin layer over **Spec Kit's own workflow engine** (`specify workflow`, tested on
specify-cli 0.12.11). The pipeline is YAML plus Markdown prompt files, and the agent is
swappable: Spec Kit has integrations for Copilot, Claude, Gemini, Codex and about 40 more.

## The methodology, as implemented

```
STEP 1  Constitution (once)      sdd constitution          workflows/sdd-constitution.yml
          /speckit.constitution  (mission, tech stack, standards, architecture rules, style)
          + docs/roadmap.md      (ordered phases)          ──► [constitution gate]

STEP 2  Feature phase (each)     sdd start                 workflows/sdd-feature.yml
          /speckit.specify  → /speckit.clarify                       ──► [spec gate]
          /speckit.plan     → /speckit.checklist (+ resolve)         ──► [plan gate]
          /speckit.tasks    → /speckit.analyze                       ──► [tasks gate]
          ┌► /speckit.implement → verify (+1 auto-repair) → /speckit.converge ┐ repeat while
          └───────────────── converge appended tasks ◄──────────────────────┘ tasks remain (max 3)
                                                                     ──► [pr gate] → commit

STEP 3  Replanning (each)        automatic after `sdd merge`   workflows/sdd-replan.yml
          /speckit.constitution (amend ONLY if the feature earned it) + update docs/roadmap.md
                                                                     ──► [replan gate]

STEP 4  Loop: steps 2 and 3 repeat for every feature, phase by phase.
```

| Your methodology | Where it lives |
|---|---|
| Mission, tech stack | `project:` in `features.yml` → `/speckit.constitution` prompt → `.specify/memory/constitution.md` |
| Roadmap (sequence of phases) | `phases:` in `features.yml` → `docs/roadmap.md`; the driver enforces the order |
| Specification (scope, decisions, context) | `spec.md` (+ `checklists/requirements.md` from specify), from each feature's `description` and `out_of_scope` |
| Plan (how) | `plan.md`, `data-model.md`, `research.md`, `quickstart.md`, from each feature's `tech_approach` |
| Task groups, ordered steps | `tasks.md` |
| Done criteria / validation | acceptance criteria in `spec.md`, the checklists, `analysis.md`, your `test_cmd`, `converge`, and the PR gate |
| Revise constitution, update roadmap | step 3 workflow, after every merge |

A feature starts only when the constitution is closed, every feature in an earlier phase is
**closed**, and its `depends_on` are closed. **Closed = merged and replanned.**

## Quick start

```bash
git init -b main && git add -A && git commit -m baseline   # worktrees branch from a commit
# edit features.yml: project (mission/tech stack/standards), phases, your features
uv run tools/sdd.py validate            # manifest check, phases and dependency waves
uv run tools/sdd.py constitution        # STEP 1; review at the constitution gate
uv run tools/sdd.py status
uv run tools/sdd.py review C-0          # read the pack, approve or reject
uv run tools/sdd.py advance             # continue everything that has a decision (or --loop 30)
uv run tools/sdd.py start --max 5       # STEP 2 for up to 5 ready features
uv run tools/sdd.py review F-001
uv run tools/sdd.py advance
uv run tools/sdd.py merge F-001         # merges, then STEP 3 starts automatically
uv run tools/sdd.py advance             # after approving the replan gate, if it asked for one
```

Already have a constitution? `sdd constitution --skip`. Run `uv run tools/sdd.py -h` for all
commands. `tests/e2e.sh` runs all four steps against a fake agent in about 20 seconds, free.

## How approval works

Each gate is a **shell step** calling `sdd gate`. With no decision on file it exits 10, the run
stops as "failed at gate-plan", and `specify workflow resume` later re-runs exactly that step.
A decision is a JSON file in `.sdd/approvals/<id>/<gate>.json`, so any channel can approve
(this CLI, a GitHub Action reacting to a PR review, a chat bot). Nothing needs a terminal open,
so you can review many features at once and `advance` runs the agent stages unattended.

- **Reject with feedback** → `advance` runs `sdd-revise.yml` (edits artifacts in place, saves the
  feedback in the repo), then re-opens the same gate. Works for every gate, including the
  constitution and replan gates.
- **Always manual:** constitution, spec, pr. **Risk-tiered:** plan and tasks (`gate_policy`).
  **Replan** is manual only when the constitution was actually amended.
- **Auto-approval needs clean checks**, and a gate never auto-approves with a blocking check:
  open `[NEEDS CLARIFICATION]` markers, unticked checklist items, a CRITICAL analyze finding,
  unticked tasks, failed verification, an amended constitution.
- Everything is in `.sdd/audit.jsonl`.

## Behaviours of the real commands that shaped the workflows

- `/speckit.clarify` is interactive, which cannot work headless. `prompts/clarify-headless.md`
  turns it into a written question list plus assumed defaults, settled at the spec gate.
- `/speckit.implement` **stops to ask** if any checklist item is unticked. So
  `prompts/checklist-resolve.md` settles every item after `/speckit.checklist`, items needing a
  human are listed at the plan gate, and the implement step is told those were reviewed there.
- `/speckit.converge` appends `## Phase N: Convergence` tasks to `tasks.md`, or leaves the file
  untouched when converged. "Tasks still unticked" is therefore the exact loop condition. After 3
  rounds the loop stops and the PR gate shows what remains.
- Spec Kit 0.12 no longer creates git branches itself, so the driver makes one per run
  (`sdd/F-001`, `sdd/C-0`, `sdd/R-F-001`). It resolves the current feature from
  `.specify/feature.json` (gitignored, so branches don't conflict on it).
- Specify writes `spec.md` and `checklists/requirements.md` here, not a separate top-level
  `requirements.md`.

## What is and isn't verified

Verified (43 checks in `tests/e2e.sh`, real `specify` engine, fake agent): constitution then
roadmap then gate, features blocked until it closes, phase barrier, dependency scheduling,
worktree isolation, gate stop and resume, reject then revise then re-approve, checklist
resolve, converge loop (implement ran twice, convergence tasks ticked), auto-approval policy,
open checklist blocking auto-approval, verify then repair then re-verify, commit, merge,
replanning with and without a constitution amendment, closure unlocking dependents, audit trail.

**Not verified: a real Copilot run.** Before scaling up, pilot ONE low-risk feature and check:
1. `copilot -p ... --agent speckit.<stage>` runs headless and writes the files the gates parse
   (`analysis.md` should contain `Critical Issues Count: <n>`; tune `critical_count` if not).
2. `speckit.checklist` / `speckit.converge` produce the formats the gates read (`- [ ]` items,
   `## Phase N: Convergence`).
3. The `--deny-tool='shell(git push)'` pattern in `agent.env` actually blocks pushes.
4. Cost and runtime per stage. Converge adds up to 2 extra implement passes per feature.

## Why shell gates instead of the native `gate` step

Native gates only answer in a live terminal, and resuming one needs a TTY too. That suits one
feature, not many. Engine limits to respect when editing the YAML: keep gates at the **top
level** (nested steps re-run their parent's whole body on resume, which is why the converge loop
contains no gates); `fan-out` takes one step template, not a sub-pipeline, so the driver loops
over features instead.

## Notes

- Nothing pushes. `finish` commits locally and `merge` merges locally. For a PR flow, push
  `sdd/<id>` yourself, open the PR, and run `sdd mark-merged <id>` after it merges (replanning
  then starts).
- Parallelism: `start --jobs N` / `advance --jobs N`. Features in the same phase that touch the
  same files will conflict at merge, so keep `depends_on` honest.
- Set `defaults.replan: false` to skip step 3 (features close at merge).
