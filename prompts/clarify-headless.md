# Headless clarification protocol

You are running the clarify step with **no human available to answer**. Do not ask
questions, do not wait for input, do not call an ask-user tool.

1. Scan `spec.md` as `/speckit.clarify` normally would and pick up to **5**
   highest-impact ambiguities (scope, data model, security/privacy, failure
   behaviour, integrations, non-functional targets).
2. For each, add an entry to `clarifications-pending.md` in this feature's
   directory:
   - **Question** and **why it matters**
   - 2-4 **options**
   - **Recommended default** and the rationale
3. Decide per ambiguity:
   - Low-risk and easy to reverse: apply the recommended default in `spec.md`
     under `## Clarifications`, marked `(assumed - pending review)`.
   - Material (security, money, personal data, compliance, contracts other
     features depend on): do **not** assume. Leave a
     `[NEEDS CLARIFICATION: <question>]` marker in `spec.md`.
4. Do not invent requirements beyond the brief. Do not edit any file outside this
   feature's directory.
5. Finish with one line: `assumed=<n> open=<n>`.

The reviewer sees both lists at the spec gate and answers them there.
