# Wave-boundary replanning

Every feature in this wave is merged and individually replanned. Now look at the wave as a
whole and prepare the ground for the next one. Read the roadmap, the constitution, and for each
feature in the wave its `spec.md`, `plan.md`, `tasks.md`, `analysis.md`,
`implementation-notes.md` and any `## Phase N: Convergence` section in `tasks.md`.

## 1. Constitution (default: no change)

Amend `.specify/memory/constitution.md` only for a lesson that **recurred across more than
one feature** (the same convergence gap, the same convention reinvented, the same review
rejection). A one-off is already handled by the per-feature replan. Follow `prompts/replan.md`
for the amendment rules. An unchanged constitution is normal.

## 2. Roadmap

Update `docs/roadmap.md` following `prompts/roadmap.md` (UPDATE mode), and add a section
`## Handoff to <next wave>` (skip it if there is no next wave) containing:

- **Foundation prerequisites the next wave needs**, each as a bullet a human can turn into a
  foundation feature: shared modules, data schemas, contracts, environments, CI, tooling,
  decisions that must be settled first. Say *why* the next wave needs it, citing which merged
  feature exposed the need.
- **Debt carried over** from this wave that the next foundation should clear first.
- **Roadmap changes proposed**: scope that moved, merged or became unnecessary.

Mark everything `(proposed)`. Do not edit `features.yml`: a human decides what becomes the next
foundation. Do not touch any feature's `specs/` directory.

## Governed repositories

If `governance/scripts/check_gate.py` exists in this repository, it is governed and you must
**not** edit `.specify/memory/constitution.md`. Write the complete proposed constitution to
`governance/packs/constitution/constitution.draft.md` instead, and the reasons for each change
to `governance/packs/constitution/amendment-notes.md`. A person's approval copies the draft
into place. If nothing should change, leave the draft exactly as it is.
