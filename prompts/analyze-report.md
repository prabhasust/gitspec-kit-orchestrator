# Analysis report protocol

Perform the `/speckit.analyze` procedure. It is **read-only** for `spec.md`,
`plan.md` and `tasks.md`: do not modify them.

Because nothing captures your chat output, **write the complete report to
`analysis.md`** in this feature's directory as well as printing it. The file must
contain:

- A findings table with columns: ID, Severity (CRITICAL / HIGH / MEDIUM / LOW),
  Location, Summary, Recommendation.
- A coverage summary: requirements with and without tasks.
- A line in exactly this form, which the approval gate parses:
  `Critical Issues Count: <n>`

CRITICAL means: violates the constitution, a requirement has no task, or tasks
contradict the plan.
