# Apply reviewer feedback

A human rejected the gate and wrote feedback (path given in the request).
Edit the **existing** artifacts in place. Do not regenerate them from scratch.

Artifacts per gate (feature gates: in this feature's directory):

| Gate         | Edit                                                                     |
|--------------|--------------------------------------------------------------------------|
| constitution | `.specify/memory/constitution.md`, `docs/roadmap.md`                     |
| spec         | `spec.md`, `clarifications-pending.md`                                   |
| plan         | `plan.md`, `research.md`, `data-model.md`, `contracts/`, `quickstart.md`, `checklists/` |
| tasks        | `tasks.md` (and re-check `analysis.md` still holds)                      |
| convergence  | only the tasks that converge appended to `tasks.md` (the Convergence phase), and any earlier task the feedback names |
| pr           | the source code and tests under review                                   |
| replan       | `.specify/memory/constitution.md`, `docs/roadmap.md`                     |

Rules:

1. Address **every** point in the feedback. If you disagree with one, do not
   silently skip it: add a short `Reviewer note` explaining why, so the reviewer
   can decide.
2. Where feedback answers an open question, remove the matching
   `[NEEDS CLARIFICATION]` marker (or checklist open item) and record the answer.
3. Keep downstream artifacts consistent: a spec change may invalidate the plan,
   checklists or tasks that already exist. List those in `review/impact.md`
   (feature gates only).
4. Do not commit or push. Finish with a bullet list of what changed.

## Governed repositories

If `governance/scripts/check_gate.py` exists in this repository, it is governed and you must
**not** edit `.specify/memory/constitution.md`. Write the complete proposed constitution to
`governance/packs/constitution/constitution.draft.md` instead, and the reasons for each change
to `governance/packs/constitution/amendment-notes.md`. A person's approval copies the draft
into place. If nothing should change, leave the draft exactly as it is.

## Applying feedback is not a gated stage

A person rejected the gate and told you what to change. That instruction is your authority to edit
the files listed for the gate. Do not run the gate check first and do not stop because an approval
is stale: at the plan, convergence and pr gates some earlier approvals are expected to be stale, and
the person re-approves them when they approve this gate. Make the edits, then say what you changed.
