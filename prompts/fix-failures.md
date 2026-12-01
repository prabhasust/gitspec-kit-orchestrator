# Fix verification failures (one attempt)

Verification ran and failed. Its output is in `.sdd-verify/verify.log`.

1. Read the log and find the root cause.
2. Make the **minimal** change that fixes it, in production code or in a test that
   is itself wrong. Never delete, skip or weaken a test to get green.
3. Re-run the project's test command once to confirm.
4. If the failure needs a design decision, or you cannot fix it safely, change
   nothing and write the reason in `implementation-notes.md`. The reviewer sees
   the failing log at the PR gate.
5. Do not commit or push.
