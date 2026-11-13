# Roadmap protocol

The roadmap is `docs/roadmap.md`: the ordered sequence of phases and what each
delivers. It is how the team sees "where are we" and it constrains planning.
The mission and tech stack live in the constitution, not here.

## CREATE mode (project start)

Write `docs/roadmap.md` from the phases and per-phase features you were given:

- One `## Wave <id>: <name>` section per wave, in order, with the wave goal.
- Under each wave, a `### Foundation` list first (the prerequisite iteration that must close
  before anything else in the wave), then `### Features`. One bullet per feature:
  `- [ ] <id> <title>: <one-line outcome>`.
- A `## Sequencing notes` section: why the waves are in this order and what each
  foundation unlocks.
- Add nothing the input does not support. Do not invent features.

## UPDATE mode (replanning, after a feature is merged)

Read the finished feature's artifacts (`spec.md`, `plan.md`, `tasks.md`, and
`analysis.md` if present) and the current roadmap, then edit `docs/roadmap.md` in place:

1. Tick the finished feature: `- [x] <id> ...`, with a one-line note of anything it
   deliberately left out or deferred.
2. Record **new work the feature revealed** as bullets under the right phase,
   marked `(proposed)`. Never delete or reorder existing items yourself.
3. If something in a later phase is now unnecessary or blocked, annotate it
   `(review: <reason>)` rather than removing it.
4. Keep the file short. Do not copy spec text into it.

Proposed items and review notes are decisions for the humans; they are surfaced at the
replan gate.
