# Author self-check, by stage

Run the list for your stage before you finish, and fix what it finds. Every item below is something
an independent reviewer has rejected a stage for. Fixing it now saves a whole review round.

If `governance/scripts/check_gate.py` does not exist in this repository, it is not governed: skip
the items that name `governance/` files and apply the rest.

Do not report that you ran the check. Just make the work pass it.

## Specify and clarify

- **Coverage is complete and honest.** A coverage table lists every requirement id of every
  baseline document the feature claims. Each id is either covered, naming the requirement and
  acceptance scenario that covers it, or out of scope, with the reason and the feature that
  carries it. No id is claimed without a requirement that covers it.
- **Numbers from the baseline are restated,** not summarised: thresholds, delays, status codes,
  counts and limits appear in the requirement that depends on them.
- **Every requirement has an acceptance scenario** whose outcome a person or a test can observe.
- **Integration touchpoints are named** by their catalogue ids (`SYS-…`, `CON-…`), not described.
- **Governance flags are true.** If anything in the feature is written, decided or suggested by an
  AI, the AI flag is Yes and names the assessment it triggers.
- **Facts and assumptions are separate.** A baseline rule is a requirement with its source. An
  assumption is only something no approved source decides.
- **Open questions carry a default.** Each one is in `clarifications-pending.md` with options and
  a recommended default. Apply the default and mark it `(assumed - pending review)`, as step 3 of
  `prompts/clarify-headless.md` describes. Leave a `[NEEDS CLARIFICATION]` marker only in the
  cases that step lists. An assumed default is never presented as a person's decision.
- **The pack matches the files.** The gate pack's hashes, marker counts and question list are
  those of the files as you leave them.
- **Decisions already made are applied.** Check the baseline manifest's "Decisions for this build".

## Plan and checklist

- **Constitution check is complete.** Every principle is listed, each mapped to its gate control id
  from `governance/gates/gate-catalogue.yaml` with where the evidence is. Not applicable is stated
  with the reason. Nothing is passed by narrative.
- **The system view is current.** `docs/architecture/architecture.md` shows this feature's
  components, trust boundaries and flows, with a text sequence diagram for each new flow including
  its failure path.
- **Plan, data model and contracts agree.** The same states, fields and identifiers, spelled the
  same way, appear in all three. A field a requirement depends on exists in the contract.
- **Every contract operation is complete:** input limits, authentication and refusal responses
  (401, 403), rate-limit behaviour, error bodies, and no undeclared properties.
- **The threat model is complete:** security threats per element and a privacy-threat table for any
  new data flow; each threat has a control and a test with a pass and fail criterion.
- **Cost and rollback are stated:** build and run cost classes, the cost owner, and what rolling
  the feature back involves. "Unknown" is not an answer; a zero is stated as a zero with the reason.
- **Versions and commands are exact:** runtime and package versions, and the commands to build,
  test and generate.
- **Nothing is deferred silently.** Anything undecided is a named decision with an owner and the
  gate by which it is decided, and it is not marked as satisfied.
- **Sources cite a path, a version and a hash.**
- **Checklist items are all ticked,** or listed in `checklists/open-items.md` with options and a
  recommendation. Every change made to `spec.md` is listed in `checklists/spec-changes.md`.

## Tasks and analyze

- **Tests come first.** Every requirement has a task that writes a failing test, placed before the
  task that implements it.
- **Tests assert behaviour.** Each test task says what a caller observes: a response, a refusal, a
  value. "The function exists" or "the field is present" is not a test.
- **No task writes a human-owned file:** nothing under `.github/`, `governance/` or `prompts/`, and
  not `AGENTS.md`. A CI workflow is written under `pipeline/proposed/` with a hand-off note.
- **Each task names** its requirement ids, its files and its test.
- **Commands are right:** the feature's Spec Kit number where a script needs one, and task numbers
  in the parallel sections that match the task list.
- **The analysis report is consistent:** one current critical count, in one place.

## Implement

- **The output is the size the specification says.** Where a requirement gives a count, a volume or a
  distribution (records, people, questions, files, cases), open what you produced and count it. A
  generator that yields three records where the specification asks for forty is not done, whatever
  its tests say. A test compares the produced counts with the specified ones.
- **The behaviour is implemented, not named.** A function that records a setting without acting on
  it is not done. Follow each requirement to the response a caller receives.
- **Each test failed before the code made it pass,** and asserts what a caller observes.
- **Responses match the contract exactly,** checked by a structural validator, including refusing
  undeclared properties.
- **Nothing unsafe is reachable.** A mode, credential or call the feature must refuse is refused
  with an explicit error, on every path.
- **`tasks.md` is changed only by ticking boxes.** Notes go in `implementation-notes.md`, which has
  a "How to read this change" section and lists any plan document you updated.
- **The checks pass in this run:** build, lint, type check and tests.
- **The code is readable by the human developer on the pair:** small functions, plain names,
  comments that say why.
