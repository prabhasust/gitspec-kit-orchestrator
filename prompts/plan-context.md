# Planning context (cross-feature consistency)

Seventy-two features planned independently drift apart. Before writing `plan.md`:

1. Read `.specify/memory/constitution.md` and `docs/architecture.md` (if present).
   They win over anything you would otherwise choose.
2. For every feature listed under "Depends on", read its `spec.md`, `plan.md`,
   `data-model.md` and `contracts/` under `specs/`. Reuse its entities, API
   contracts and conventions. Do not redefine or fork them.
3. In `plan.md`, add a **Cross-feature dependencies** section: what you consume
   from each dependency, and anything you need from it that it does not yet
   provide. If something is missing, say so in the plan; do not edit another
   feature's files.
4. Prefer extending shared modules over creating parallel ones. Name any new
   shared module explicitly so later features can find it.

## Keep the system view current

A plan that adds or changes a component, a trust boundary or a data flow also updates
`docs/architecture/architecture.md` in the same step: the affected context or container view, and a
text sequence diagram for each new flow, including its failure path. The plan review rejects a plan
whose system-level document still describes the previous feature. Use one spelling for every
identifier (a state, a fault mode, an operation name) across the plan, the data model and the contracts.
