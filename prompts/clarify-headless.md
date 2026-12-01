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
3. Decide per ambiguity. This covers every question, including any marker the
   specify stage left in `spec.md`:
   - **Apply the recommended default** in `spec.md` under `## Clarifications`,
     marked `(assumed - pending review)`, and write the requirement it settles
     as if decided. Choose the default that is most restrictive, cheapest to
     reverse and closest to the approved baseline. The person confirms or
     changes each one at the spec gate, so nothing is used before they see it.
   - **Leave it open** only when no default is safe to assume. That is when:
     two approved sources conflict (A4 rule 4); no option fits the baseline;
     the default would change a human-owned file, need a waiver, or weaken a
     control or guardrail; or it would add scope the brief does not have.
     Then leave a `[NEEDS CLARIFICATION: <question>]` marker in `spec.md`.
4. Do not invent requirements beyond the brief. Do not edit any file outside this
   feature's directory and its gate pack folder.
5. Refresh the G2 pack and `checklists/requirements.md` so their hashes, marker
   counts and question lists match the files as you leave them. Put every
   assumed default in one table in the pack: question, default applied, why,
   and what changes if the person picks another option.
6. Finish with one line: `assumed=<n> open=<n>`.

The reviewer sees both lists at the spec gate and decides them there.
