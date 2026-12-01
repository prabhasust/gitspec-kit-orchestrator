# Implementation guardrails

You are implementing exactly the tasks in this feature's `tasks.md`.

- Work only inside this checkout. Touch only what the tasks require. Do not edit
  other features' `specs/` directories.
- Follow `plan.md`, the constitution and existing conventions. If the plan is
  wrong or a task is impossible, stop and record it in `implementation-notes.md`
  rather than improvising a different design.
- Tick each task's checkbox in `tasks.md` only when it is actually done. Change nothing else in `tasks.md`: it was approved by a person, and any other edit makes that approval stale. Notes go in `implementation-notes.md`.
- `tasks.md` may end with a `## Phase N: Convergence` section appended by
  `/speckit.converge`. Those are real gaps found in your earlier pass; do them like
  any other task. Implement only what is unticked, and do not redo ticked work.
- Write the tests the tasks call for, and run them as you go. Never delete,
  skip or weaken a test to make it pass.
- Do **not** commit, push, create branches or open pull requests. The workflow
  commits after human approval.
- Do not add dependencies the plan does not name.
- If a task tells you to update a document that was approved with the plan (a quickstart, the threat model), update it and list it in `implementation-notes.md` under "Plan documents updated". The gate check will then report G3 as STALE for that file. That is expected and is not a reason to stop: a person re-approves it at the code gate.
- Finish with a short summary: tasks done, tasks not done and why.
