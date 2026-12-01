# Resolve the requirements checklist

`/speckit.checklist` just produced checklist(s) under this feature's `checklists/`
(plus `requirements.md` from specify). They are unit tests for the *requirements*:
is each one clear, complete, consistent, measurable?

`/speckit.implement` refuses to continue while any item is unticked, so settle them now.

For every unticked item in every checklist file:

1. Check it against `spec.md` and `plan.md`.
2. **Satisfied**: tick it.
3. **Gap you can close from the brief, constitution or plan**: fix `spec.md` or
   `plan.md` (smallest edit that closes it), then tick it.
4. **Gap that needs a human decision** (new scope, a trade-off, anything not derivable):
   leave it **unticked** and add a line to `checklists/open-items.md`:
   the item id, what is unclear, 2-3 options, your recommendation.

Do not tick an item you did not actually verify. Do not weaken an item's wording to make
it pass. Do not edit anything outside this feature's directory.

Finish with one line: `ticked=<n> open=<n>`. The plan gate lists open items for the
reviewer and will not auto-approve while any remain.

## Governed repositories

If `governance/scripts/check_gate.py` exists in this repository, the spec was approved by a person
before this step. Change `spec.md` only where a checklist item cannot be settled any other way, and
list every change you make to it, with the checklist item that caused it, in
`checklists/spec-changes.md`. The person sees that list at the plan gate and re-approves the spec there.
A question only a person can decide goes in `checklists/open-items.md`, not into the spec as an assumption.
