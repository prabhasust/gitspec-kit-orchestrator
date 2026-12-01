# SDD factory: Spec Kit + AIDLC gates for a backlog of features

A thin layer over **Spec Kit's own workflow engine** (`specify workflow`, tested on
specify-cli 0.12.11). The pipeline is YAML plus Markdown prompt files, and the agent is
swappable: Spec Kit has integrations for Copilot, Claude, Gemini, Codex and about 40 more.

## The methodology, as implemented

```
STEP 1  Constitution (once)         sdd constitution         workflows/sdd-constitution.yml
          /speckit.constitution  (mission, tech stack, standards, architecture rules, style)
          + docs/roadmap.md      (ordered waves, each opening with a foundation)
                                                                  ──► [constitution gate]

FOR EACH WAVE, IN ORDER (W1, W2, ...)
  A  FOUNDATION iteration           the wave's `foundation:` features, run as ordinary features
       (prerequisites: shared modules, schemas, contracts, CI ...). plan + tasks gates always manual.
  B  Entry check (optional)         `entry_check:` shell command on the base branch, or a human
       sign-off (`sdd wave-check W2 --accept`). Fails => the wave's features stay blocked.
  C  Wave features                  sdd start                workflows/sdd-feature.yml
       /speckit.specify  → /speckit.clarify                             ──► [spec gate]
       /speckit.plan     → /speckit.checklist (+ resolve)               ──► [plan gate]
       /speckit.tasks    → /speckit.analyze                             ──► [tasks gate]
       ┌► /speckit.implement → verify (+1 auto-repair) → /speckit.converge ┐ repeat while
       └──────────────── converge appended tasks ◄────────────────────────┘ tasks remain (max 3)
                                                                        ──► [pr gate] → commit
  D  Per-feature replanning         automatic after `sdd merge`   workflows/sdd-replan.yml
       amend the constitution ONLY if the feature earned it + update docs/roadmap.md
                                                                        ──► [replan gate]
  E  Wave-boundary replan           automatic when every feature in the wave is closed
       workflows/sdd-wave-replan.yml: recurring lessons -> constitution, roadmap update, and a
       "Handoff to <next wave>" listing the prerequisites the next foundation must deliver.
       Gate ALWAYS manual: you then adjust the next wave's `foundation:` in features.yml.
```

| Your approach | Where it lives |
|---|---|
| Split 70+ features into waves | `waves:` in `features.yml` (ordered); each feature has a `wave:` |
| Foundation iteration before each wave | `foundation: [ids]` on the wave. Every other feature in the wave **implicitly depends on all of them** |
| Wave prerequisites verified | optional `entry_check:` per wave, or a recorded human sign-off |
| Learning between waves | wave-boundary replan (step E), which runs before the next wave's foundation can start |
| Mission, tech stack | `project:` in `features.yml` → `/speckit.constitution` → `.specify/memory/constitution.md` |
| Roadmap | `docs/roadmap.md`, kept current by every replan |
| Specification | `spec.md` (+ `checklists/requirements.md`), from each feature's `description` and `out_of_scope` |
| Plan (how) | `plan.md`, `data-model.md`, `research.md`, `quickstart.md`, from `tech_approach` |
| Ordered tasks | `tasks.md` |
| Validation | acceptance criteria, the checklists, `analysis.md`, your `test_cmd`, `converge`, the PR gate |

A feature starts only when: the constitution is closed; **every earlier wave is closed** (all its
features closed and its wave replan done); everything it depends on, including its wave's
foundation, is closed; and, for non-foundation features, the wave's entry check has passed.
**Closed = merged and replanned.**

`sdd validate` prints each wave's foundation and features. Its "dependency graph order" levels
are about ordering inside the graph; they are not your business waves.

## Quick start

```bash
git init -b main && git add -A && git commit -m baseline   # worktrees branch from a commit
# edit features.yml: project, waves (with foundation lists), your features
uv run tools/sdd.py validate            # manifest check: waves, foundations, dependency order
uv run tools/sdd.py constitution        # STEP 1 (once); you review it at the constitution gate
```

**Then, one command per wave:**

```bash
uv run tools/sdd.py wave W1             # guided: you give the wave number, it navigates you
uv run tools/sdd.py wave W2             # only after W1 is complete
```

`sdd wave <id>` runs the whole wave and talks to you only where a human decision is needed:

1. Checks the constitution is defined and every earlier wave is closed (and tells you what to do if not).
2. Starts the wave's **foundation** features; the wave's other features stay blocked behind them.
3. Runs the agent stages unattended (specify, clarify, plan, checklist, tasks, analyze, implement,
   converge), logging to `.sdd/logs/`.
4. **Stops at each gate**, shows you the review pack, and asks
   `[a]pprove / [r]eject / [s]kip / [q]uit`. Reject asks for feedback and the agent revises in place.
   Open clarification markers need an explicit "accept anyway".
5. Runs the wave's **entry check** after the foundation (and offers a sign-off if it fails).
6. Offers to merge each finished feature (`--auto-merge` to skip the question), then runs its replanning.
7. When every feature is closed, runs the **wave replan** (gate) and reports `Wave W1 is complete`.

`[q]uit` is always safe: re-run `sdd wave W1` and it picks up where it stopped.
Without a terminal (CI, a second window) use `--no-prompt`: it runs one round, lists what awaits
you with the exact approve/reject commands, and exits; add `--poll 30` to keep waiting for
approvals made elsewhere. `--jobs N` runs independent features in parallel.

The individual commands remain for finer control: `status`, `review`, `approve`, `reject`,
`advance`, `retry`, `merge`, `mark-merged`, `start`, `wave-check`.

Already have a constitution? `sdd constitution --skip`. Run `uv run tools/sdd.py -h` for all
commands. `tests/e2e.sh` and `tests/e2e-wave.sh` run everything against a fake agent, free.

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
  **Per-feature replan** is manual only when the constitution was amended; **wave replan** is always manual.
  **Foundation features** always keep plan and tasks manual.
- **Auto-approval needs clean checks**, and a gate never auto-approves with a blocking check:
  open `[NEEDS CLARIFICATION]` markers, unticked checklist items, a CRITICAL analyze finding,
  unticked tasks, failed verification, an amended constitution.
- Everything is in `.sdd/audit.jsonl`.

## Governed repositories (the governed SDD library)

When the product repository has the governed SDD library installed, the driver detects it
(`governance/scripts/check_gate.py` exists) and changes its behaviour as below.
`tools/sdd_governed.py` holds all of it.

| In a governed repository | Why |
|---|---|
| Approving a gate also writes the library's approval record, `governance/approvals/<scope>/G#.yaml`, bound to the SHA-256 of the approved files. constitution = G1, spec = G2, plan = G3, tasks = G4, pr = G5 | The library's preset makes each `/speckit.*` command check its gate first. Without the record the next stage stops |
| An approval needs a person's GitHub login: `--by <login>` or `SDD_APPROVER_GITHUB` (and `--name` or `SDD_APPROVER_NAME`). Bot and agent accounts are refused | The record names the approver; CI rejects a record signed by the pull request's author or a bot |
| No gate is auto-approved, whatever `gate_policy` says. A replan with no proposed amendment still closes by itself | The library requires a person at every gate |
| Agents never edit `.specify/memory/constitution.md`. They write `governance/packs/constitution/constitution.draft.md`; approving the constitution or replan gate copies the draft into place and re-records G1 | The constitution is a human-owned file |
| The constitution step refuses to start until the baseline is approved (G0) | G0 comes before G1 |
| An **independent review** runs before each gate (constitution, spec, plan, tasks, pr) and again after a rejection is revised. It is a separate agent run that follows `prompts/independent-review.md` and the library's review prompts, writes `reviews/<gate>-review.md`, and changes nothing else. Its findings are in the review pack; blocking findings are listed as blocking checks | A person approving their own project's work still gets a second opinion. It is a separate run, not a separate model |
| Features run `workflows/sdd-feature-governed.yml`: one implement round, then a **convergence gate** if converge appended tasks, then at most one more round | G4 is bound to the content of `tasks.md`; appended tasks need a person before they are built |

Set a product repository up with:

```bash
python3 tools/setup_product_repo.py --target <product repo> --library <library folder> --specs <specs folder>
```

It installs the library, Spec Kit, the preset and gate extension and this driver, and prepares the
baseline manifest. It commits and approves nothing. Gates G0, G6 (acceptance) and G7 (release) stay
outside the driver: people record them by hand with the library's templates.

The library's shell guard blocks an agent from running the driver's decision commands, so run the
driver from your own terminal, not from inside an agent session.

`tests/e2e-governed.sh` (36 checks) proves the bridge with the fake agent and the library's own
gate checker. **Not verified:** a real agent reading the governed preset. Pilot one feature first.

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
  (`sdd/F-001`, `sdd/C-0`, `sdd/R-F-001`, `sdd/R-W1`). It resolves the current feature from
  `.specify/feature.json` (gitignored, so branches don't conflict on it).
- Specify writes `spec.md` and `checklists/requirements.md` here, not a separate top-level
  `requirements.md`.

## What is and isn't verified

Verified (57 checks in `tests/e2e.sh` plus 24 in `tests/e2e-wave.sh`, which drives `sdd wave` under a real
pseudo-terminal; real `specify` engine, fake agent): constitution then
roadmap then gate, features blocked until it closes, waves in order, foundation-before-wave
(including the foundation's forced manual gates), wave entry check (pass, fail, human sign-off),
wave-boundary replan gating the next wave, dependency scheduling,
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
