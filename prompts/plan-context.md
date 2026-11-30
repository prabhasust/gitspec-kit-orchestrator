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
