# Replanning: amend the constitution only when earned

A feature has just been built and merged. Decide whether the project's rules should
change because of it. Evidence: the feature's `spec.md`, `plan.md`, `tasks.md`,
`analysis.md`, any `implementation-notes.md`, and its Convergence tasks (a
`## Phase N: Convergence` section in `tasks.md` means the first implementation
missed something: ask why).

Amend `.specify/memory/constitution.md` only for one of these:

- A recurring failure the existing principles did not prevent (e.g. convergence found
  the same kind of gap again).
- A decision the feature made that every later feature must follow (a shared module,
  an error-handling convention, a data rule).
- A principle that proved wrong or unworkable in practice.

Rules:

1. **Default is no change.** If nothing qualifies, do not touch the file. An unchanged
   constitution is the normal outcome and lets the gate auto-approve.
2. Follow the constitution's own amendment procedure (version bump, dated note).
3. Never loosen a MUST to make one feature pass.
4. Mission and tech stack change only if the feature proved them wrong; say why.
5. Do not touch any feature's `specs/` directory.
