#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6"]
# ///
"""sdd: batch driver for Spec Kit workflows with file-based human approval gates.

Methodology implemented
  1. Constitution (once)    `sdd constitution`  -> workflows/sdd-constitution.yml  (id C-0)
  2. Feature phase (each)   `sdd start`         -> workflows/sdd-feature.yml       (id F-001 ...)
  3. Replanning (each)      automatic on merge  -> workflows/sdd-replan.yml        (id R-F-001 ...)
  4. Repeat 2 and 3 for every feature, wave by wave. Each wave opens with a FOUNDATION iteration
     (its prerequisites, run as ordinary features), then an optional entry check, then the wave's
     features; when the wave is fully closed a wave-boundary replan runs before the next wave.

Division of labour
  * Spec Kit's workflow engine (`specify workflow run/resume`) runs the stages of ONE run.
  * This script schedules features, isolates each in a git worktree, holds the approval
    queue, routes rejections through a revise run, merges, and triggers replanning.

Approval model
  Gates in the workflows are shell steps calling `sdd gate`. With no decision on file the step
  exits 10, the run stops as "failed at gate-<name>", and `specify workflow resume` later
  re-executes exactly that step. A decision is a JSON file in .sdd/approvals/<id>/<gate>.json,
  so any channel (this CLI, a CI job on a PR review, a chat bot) can approve by writing one.

`gate`, `finish` and `open-tasks` use only the standard library (they run inside the
workflows under plain python3). Every other command needs PyYAML: run via `uv run`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import sdd_governed as governed   # bridge to the governed SDD library's approval records

ROOT = Path(os.environ.get("SDD_HOME") or Path(__file__).resolve().parent.parent).resolve()
SDD = ROOT / ".sdd"
MANIFEST = Path(os.environ.get("SDD_MANIFEST") or ROOT / "features.yml")
GATES = ("constitution", "spec", "plan", "tasks", "convergence", "pr", "replan")
ALWAYS_MANUAL = {"constitution", "spec", "pr"}  # never auto-approved, whatever the risk tier
EXIT_PENDING, EXIT_REJECTED = 10, 11
CONST_ID = "C-0"
CONSTITUTION = ".specify/memory/constitution.md"
ROADMAP = "docs/roadmap.md"

_lock = threading.Lock()
_CTX: dict = {"feats": {}, "waves": [], "wmap": {}, "defaults": {}, "project": {}}


# --------------------------------------------------------------------------- utils
def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def die(msg: str, code: int = 1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def jread(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def jwrite(path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def audit(event: str, fid: str, **kw) -> None:
    SDD.mkdir(exist_ok=True)
    with _lock, open(SDD / "audit.jsonl", "a") as f:
        f.write(json.dumps({"at": now(), "event": event, "feature": fid, **kw}) + "\n")


def git(*args, cwd=ROOT, check=True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout.strip()


def run_logged(cmd, cwd, env, log: Path) -> int:
    """Run with stdin closed (no TTY prompts anywhere) and append output to a log."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as lf:
        lf.write(f"\n$ {' '.join(map(str, cmd))}   [{now()}]\n".encode())
        lf.flush()
        return subprocess.run(
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT
        ).returncode


def is_pseudo(fid: str) -> bool:
    """C-0 (constitution) and R-<feature> (replanning) are runs, not backlog features."""
    return fid == CONST_ID or fid.startswith("R-")


# --------------------------------------------------------------------------- manifest
def slugify(title: str, words: int = 4) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", title.lower())[:words]) or "feature"


def load_manifest():
    try:
        import yaml
    except ImportError:
        die("PyYAML is required for this command. Run it with: uv run tools/sdd.py ...")
    data = yaml.safe_load(MANIFEST.read_text()) or {}
    defaults = data.get("defaults") or {}
    # A wave is a business grouping of features, delivered in order. `phases:` is accepted as an alias.
    waves_ = data.get("waves") or data.get("phases") or [{"id": "W1", "name": "All features", "goal": ""}]
    wave_ids = [w["id"] for w in waves_]
    feats: dict[str, dict] = {}
    for n, raw in enumerate(data.get("features") or [], 1):
        f = dict(raw)
        f.setdefault("depends_on", [])
        f.setdefault("risk", "medium")
        f["wave"] = f.get("wave") or f.get("phase") or wave_ids[0]
        f["number"], f["slug"] = n, slugify(f["title"])
        if f["id"] in feats:
            die(f"duplicate feature id {f['id']}")
        if is_pseudo(f["id"]):
            die(f"feature id {f['id']} is reserved (C-0 and R-* are used for constitution/replanning)")
        feats[f["id"]] = f
    errs = []
    if len(set(wave_ids)) != len(wave_ids):
        errs.append("duplicate wave ids")
    for w in waves_:
        if is_pseudo(w["id"]) or w["id"] in feats:
            errs.append(f"wave id {w['id']} clashes with a feature id or a reserved id")
        w.setdefault("foundation", [])
        for fid in w["foundation"]:
            if fid not in feats:
                errs.append(f"wave {w['id']} lists unknown foundation feature {fid}")
            elif feats[fid]["wave"] != w["id"]:
                errs.append(f"foundation feature {fid} must belong to wave {w['id']} (it is in {feats[fid]['wave']})")
    wmap = {w["id"]: w for w in waves_}
    for f in feats.values():
        if f["wave"] not in wmap:
            errs.append(f"{f['id']} is in unknown wave {f['wave']}")
            continue
        # A foundation feature is the wave's prerequisite iteration; everything else in the wave waits for it.
        f["foundation"] = f["id"] in wmap[f["wave"]]["foundation"]
        f["deps_all"] = list(f["depends_on"]) + ([] if f["foundation"] else list(wmap[f["wave"]]["foundation"]))
        if f["risk"] not in (defaults.get("gate_policy") or {}):
            errs.append(f"{f['id']} has risk '{f['risk']}' with no gate_policy entry")
        for d in f["depends_on"]:
            if d not in feats:
                errs.append(f"{f['id']} depends on unknown {d}")
            elif feats[d]["wave"] in wave_ids and wave_ids.index(feats[d]["wave"]) > wave_ids.index(f["wave"]):
                errs.append(f"{f['id']} (wave {f['wave']}) depends on {d} from the LATER wave {feats[d]['wave']}")
    if not errs and sum(len(w) for w in dep_levels(feats)) != len(feats):
        errs.append("dependency cycle detected (a foundation feature cannot depend on a non-foundation feature of its wave)")
    if errs:
        die("manifest errors:\n  " + "\n  ".join(errs))
    _CTX.update(feats=feats, waves=waves_, wmap=wmap, defaults=defaults, project=data.get("project") or {})
    return defaults, feats


def dep_levels(feats: dict) -> list[list[str]]:
    """Kahn's algorithm over effective dependencies: level N only depends on earlier levels."""
    left = {k: set(v.get("deps_all", v["depends_on"])) for k, v in feats.items()}
    out = []
    while left:
        ready = sorted(k for k, d in left.items() if not d)
        if not ready:
            break
        out.append(ready)
        for k in ready:
            del left[k]
        for d in left.values():
            d.difference_update(ready)
    return out


def manual_gates(f: dict, defaults: dict) -> set[str]:
    gates = set((defaults.get("gate_policy") or {}).get(f["risk"], [])) | ALWAYS_MANUAL
    if f.get("foundation"):
        gates |= {"plan", "tasks"}  # prerequisites for a whole wave: a human always reviews the design
    return gates


def fdef(fid: str) -> dict:
    return _CTX["feats"].get(fid) or {"depends_on": [], "title": load_state(fid).get("title", fid)}


def base_branch() -> str:
    return _CTX["defaults"].get("base_branch") or git("rev-parse", "--abbrev-ref", "HEAD")


# --------------------------------------------------------------------------- state
def state_path(fid):
    return SDD / "state" / f"{fid}.json"


def load_state(fid) -> dict:
    return jread(state_path(fid), {}) or {}


def save_state(fid, s) -> None:
    with _lock:
        jwrite(state_path(fid), s)


def newest_run_id(wt: Path) -> str | None:
    runs = wt / ".specify" / "workflows" / "runs"
    dirs = [d for d in runs.glob("*") if (d / "state.json").exists()] if runs.exists() else []
    return max(dirs, key=lambda d: d.stat().st_mtime).name if dirs else None


def run_state(fid) -> dict | None:
    s = load_state(fid)
    if not s.get("run_id"):
        return None
    return jread(Path(s["worktree"]) / ".specify/workflows/runs" / s["run_id"] / "state.json")


def decision(fid, gate) -> dict | None:
    return jread(SDD / "approvals" / fid / f"{gate}.json")


def wave_closed(wid: str) -> bool:
    """A wave is closed when all its features are closed AND its wave-boundary replan finished."""
    return bool(load_state(wid).get("closed"))


def entry_passed(wid: str) -> bool:
    w = _CTX["wmap"].get(wid) or {}
    return not w.get("entry_check") or bool(load_state(wid).get("entry_passed"))


def unmet_before_start(f: dict) -> list[str]:
    """What still blocks a not-yet-started feature: constitution, earlier waves, foundation and
    dependencies, and (for non-foundation features) the wave's entry check."""
    unmet = []
    if not load_state(CONST_ID).get("closed"):
        unmet.append("constitution")
    ids = [w["id"] for w in _CTX["waves"]]
    mine = ids.index(f["wave"]) if f.get("wave") in ids else 0
    unmet += [wid for wid in ids[:mine] if not wave_closed(wid)]
    deps = [d for d in f.get("deps_all", f["depends_on"]) if not load_state(d).get("closed")]
    unmet += deps
    if not f.get("foundation") and not deps and f.get("wave") and not entry_passed(f["wave"]):
        unmet.append("entry-check")
    return unmet


def status_of(fid, f) -> tuple[str, str]:
    """(status, detail). blocked ready awaiting approved rejected failed running done replanning closed."""
    s = load_state(fid)
    if s.get("closed"):
        return "closed", ""
    if s.get("merged") and not is_pseudo(fid):
        r = f"R-{fid}"
        return ("replanning", " ".join(status_of(r, fdef(r))).strip()) if load_state(r) else ("replanning", "starting")
    if not s.get("run_id") and s.get("worktree") and Path(s["worktree"]).exists():
        s["run_id"] = newest_run_id(Path(s["worktree"]))  # recover if the driver died mid-start
        if s["run_id"]:
            save_state(fid, s)
    if not s.get("run_id"):
        unmet = unmet_before_start(f)
        return ("blocked", "needs " + ",".join(unmet)) if unmet else ("ready", "")
    rs = run_state(fid)
    if rs is None:
        return "failed", "run state missing"
    st, step = rs.get("status"), rs.get("current_step_id") or ""
    if st == "completed":
        return "done", "ready to merge" if not is_pseudo(fid) else "closing"
    if st in ("failed", "paused", "aborted"):
        if step.startswith("gate-"):
            g = step[5:]
            d = decision(fid, g)
            if d and d.get("decision") == "approved":
                return "approved", g
            if d and d.get("decision") == "rejected":
                return "rejected", g
            return "awaiting", g
        return "failed", step
    return "running", step


def agent_env() -> dict:
    env = {}
    p = ROOT / "agent.env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def child_env(fid, s) -> dict:
    env = {**os.environ, **agent_env()}
    env.update(SDD_HOME=str(ROOT), SDD_BASE_REF=s.get("base_ref", ""), SDD_FEATURE_ID=fid)
    try:
        env["SDD_BASE_BRANCH"] = base_branch()   # the branch this run will be merged into; not always `main`
    except RuntimeError:
        pass
    env.pop("VIRTUAL_ENV", None)
    # A trial: the features named in SDD_TRIAL_FEATURES use the extra entries in SDD_TRIAL_STAGE_MODELS
    # on top of the normal table (a later entry for the same stage wins). Other features are unchanged.
    if env.get("SDD_TRIAL_STAGE_MODELS") and fid in csv_list(env.get("SDD_TRIAL_FEATURES", "")):
        env["SDD_STAGE_MODELS"] = ",".join(filter(None, [env.get("SDD_STAGE_MODELS", ""), env["SDD_TRIAL_STAGE_MODELS"]]))
    if env.get("SDD_STAGE_MODELS"):
        # A model and effort per stage is set (agent.env). Spec Kit then runs our wrapper, which adds
        # them and hands over to the real agent. Only the Claude Code integration is wired this way.
        env.setdefault("SDD_AGENT_EXECUTABLE", env.get("SPECKIT_INTEGRATION_CLAUDE_EXECUTABLE", "") or "")
        if not env["SDD_AGENT_EXECUTABLE"]:
            env.pop("SDD_AGENT_EXECUTABLE")
        env["SPECKIT_INTEGRATION_CLAUDE_EXECUTABLE"] = str(ROOT / "tools" / "agent_stage.py")
    # agent.env may name stages that lower-risk features do not run (SDD_SKIP_STAGES) and the risk
    # levels that counts for (SDD_SKIP_FOR_RISK). The wrapper skips a stage only when the variable
    # reaches it, so it is removed here for every feature whose risk is not on the list.
    if env.get("SDD_SKIP_STAGES") and feature_risk(fid) not in csv_list(env.get("SDD_SKIP_FOR_RISK", "")):
        env.pop("SDD_SKIP_STAGES")
    return env


def csv_list(text: str) -> list:
    return [item.strip() for item in text.split(",") if item.strip()]


def feature_risk(fid) -> str:
    """The risk level of a feature in the backlog; empty for the constitution and replanning runs."""
    if is_pseudo(fid):
        return ""
    try:
        return load_manifest()[1].get(fid, {}).get("risk", "")
    except (Exception, SystemExit):
        return ""      # if the backlog cannot be read, skip nothing


# --------------------------------------------------------------------------- review packs
MARK = re.compile(r"\[NEEDS CLARIFICATION", re.I)
PLACEHOLDER = re.compile(r"\[[A-Z][A-Z0-9_]{5,}\]")  # unfilled constitution template tokens
ARTIFACTS = {
    "spec": ["spec.md", "clarifications-pending.md", "checklists/requirements.md"],
    "plan": ["plan.md", "research.md", "data-model.md", "quickstart.md", "contracts", "checklists"],
    "tasks": ["tasks.md", "analysis.md"],
    "convergence": ["tasks.md"],   # governed repositories only: tasks that converge appended
    "pr": ["tasks.md", "implementation-notes.md"],
}


def read(p: Path | None) -> str:
    return p.read_text(errors="replace") if p and p.is_file() else ""


def feature_dir(wt: Path, number=None) -> Path | None:
    """Resolve the feature directory the way Spec Kit does: .specify/feature.json first
    (written by create-new-feature.sh), then the --number prefix we assigned."""
    fj = jread(wt / ".specify" / "feature.json", {}) or {}
    if fj.get("feature_directory"):
        p = wt / fj["feature_directory"]
        if p.is_dir():
            return p
    if number is not None:
        m = sorted((wt / "specs").glob(f"{int(number):03d}-*"))
        if m:
            return m[0]
    return None


def task_counts(text: str) -> tuple[int, int]:
    items = re.findall(r"^\s*[-*]\s*\[([ xX])\]\s*T\d+", text, re.M)
    return sum(1 for i in items if i.strip()), len(items)


def critical_count(text: str) -> int:
    m = re.search(r"critical issues? count\W+(\d+)", text, re.I)
    if m:
        return int(m.group(1))
    return len(re.findall(r"^\|[^\n]*\bCRITICAL\b", text, re.M | re.I))


def checklist_open(fd: Path) -> int:
    n = 0
    for p in (fd / "checklists").glob("*.md") if (fd / "checklists").is_dir() else []:
        n += len(re.findall(r"^\s*[-*]\s*\[ \]", read(p), re.M))
    return n


def open_markers(fid) -> int:
    s = load_state(fid)
    if not s.get("worktree"):
        return 0
    fd = feature_dir(Path(s["worktree"]), s.get("number"))
    return len(MARK.findall(read(fd / "spec.md"))) if fd else 0


def changed(wt: Path, base: str, path: str) -> bool:
    return subprocess.run(["git", "diff", "--quiet", base, "--", path], cwd=wt).returncode != 0


def build_pack(fid: str, gate: str, wt: Path, s: dict) -> tuple[str, list[str]]:
    blocking: list[str] = []
    branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt, check=False)
    out = [f"# Review pack: {fid} / {gate} gate", "", f"- worktree: `{wt}`", f"- branch: `{branch}`",
           f"- generated: {now()}", ""]
    base = s.get("base_ref") or "HEAD"

    if gate in ("constitution", "replan"):
        const_text = read(wt / CONSTITUTION)
        const_changed = changed(wt, base, CONSTITUTION)
        is_governed = governed.enabled(wt)
        if is_governed:
            if const_changed:
                blocking.append(f"the constitution was edited directly; in a governed repository the agent must write {governed.DRAFT} instead")
            const_text = governed.draft_text(wt) or const_text
            const_changed = governed.draft_differs(wt)
            if gate == "replan" and const_changed and not changed(wt, base, governed.DRAFT):
                # The draft differs from the constitution in force, but this run did not touch it.
                # That is not a proposal; applying it would overwrite the approved constitution.
                const_changed = False
                out += ["> The constitution draft file differs from the constitution in force, but this run did not",
                        "> change it, so it is NOT treated as a proposed amendment and will not be applied.", ""]
        if gate == "constitution":
            if not const_text or PLACEHOLDER.search(const_text):
                blocking.append("constitution is missing or still has unfilled template placeholders")
            if not (wt / ROADMAP).is_file():
                blocking.append(f"{ROADMAP} was not created")
        else:
            if const_changed:
                blocking.append("the constitution was amended: a human must review the amendment")
            if not (wt / ROADMAP).is_file():
                blocking.append(f"{ROADMAP} is missing")
        const_diff = governed.draft_diff(wt) if is_governed else git("diff", base, "--", CONSTITUTION, cwd=wt, check=False).splitlines()
        if is_governed and const_changed:
            out += [f"Approving copies `{governed.DRAFT}` into `{CONSTITUTION}` and records gate G1.", ""]
        out += [f"## Constitution: {'CHANGED' if const_changed else 'unchanged'}", "```diff",
                *(const_diff[:120] if gate == "replan" else const_text.splitlines()[:120]), "```", "",
                f"## Roadmap (`{ROADMAP}`)", "```diff" if gate == "replan" else "```",
                *(git("diff", base, "--", ROADMAP, cwd=wt, check=False).splitlines()[:80]
                  if gate == "replan" else read(wt / ROADMAP).splitlines()[:80]), "```", ""]
    else:
        fd = feature_dir(wt, s.get("number"))
        if fd is None:
            blocking.append("feature directory not found (did /speckit.specify run?)")
        else:
            out.append("## Artifacts")
            for name in ARTIFACTS[gate]:
                p = fd / name
                if p.is_dir():
                    out.append(f"- `{p.relative_to(wt)}/` ({len(list(p.rglob('*.*')))} files)")
                elif p.is_file():
                    out.append(f"- `{p.relative_to(wt)}` ({len(read(p).splitlines())} lines)")
            out.append("")
            spec, plan, tasks = read(fd / "spec.md"), read(fd / "plan.md"), read(fd / "tasks.md")
            if gate == "spec":
                n = len(MARK.findall(spec))
                if not spec:
                    blocking.append("spec.md is missing")
                if n:
                    blocking.append(f"{n} open [NEEDS CLARIFICATION] marker(s) in spec.md")
                pending = read(fd / "clarifications-pending.md")
                if pending:
                    out += ["## Clarifications the agent could not settle", "", *pending.splitlines()[:80], ""]
            elif gate == "plan":
                if not plan:
                    blocking.append("plan.md is missing")
                if governed.enabled(wt) and governed.spec_changed_since_approval(wt, fd):
                    blocking.append("spec.md changed after you approved it; approving this gate re-approves the spec as it now stands")
                    out += ["## spec.md changed since the spec gate", "",
                            *governed.spec_changes(SDD / "approvals" / fid / "spec.approved.md", fd), ""]
                if MARK.search(plan):
                    blocking.append("open [NEEDS CLARIFICATION] marker(s) in plan.md")
                n = checklist_open(fd)
                if n:
                    blocking.append(f"{n} unticked requirements-checklist item(s) (implement would stop to ask)")
                    items = read(fd / "checklists" / "open-items.md")
                    if items:
                        out += ["## Checklist items needing a human decision", "", *items.splitlines()[:60], ""]
            elif gate == "tasks":
                done, total = task_counts(tasks)
                analysis = read(fd / "analysis.md")
                if not total:
                    blocking.append("tasks.md missing or has no tasks")
                if not analysis:
                    blocking.append("analysis.md missing (analyze step produced no report)")
                elif critical_count(analysis):
                    blocking.append(f"{critical_count(analysis)} CRITICAL finding(s) in analysis.md")
                if governed.enabled(wt):
                    # Tell the approver which earlier documents the tasks stage changed: approving re-approves them.
                    for earlier, label in (("G2", "spec"), ("G3", "plan")):
                        changed_files = governed.stale_artifacts(wt, earlier, fd)
                        if changed_files:
                            blocking.append(f"{len(changed_files)} approved {label} document(s) changed since you approved them; "
                                            "approving this gate re-approves them as they now stand")
                            out += [f"## Approved {label} documents changed since their gate", "",
                                    *[f"- `{path}`" for path in changed_files], ""]
                out += [f"## Tasks: {total} defined", ""]
            elif gate == "convergence":
                done, total = task_counts(tasks)
                added = tasks[tasks.lower().find("convergence"):] if "convergence" in tasks.lower() else ""
                blocking.append(f"converge appended tasks ({total - done} open): a person must approve them before they are built")
                out += ["Approving re-records gate G4 for the changed tasks.md; one more implement round then runs.", "",
                        "## Tasks appended by converge", "```", *added.splitlines()[:60], "```", ""]
            elif gate == "pr":
                if governed.enabled(wt):
                    for earlier, label in (("G2", "spec"), ("G3", "plan"), ("G4", "tasks")):
                        changed_files = governed.stale_artifacts(wt, earlier, fd)
                        if changed_files:
                            blocking.append(f"{len(changed_files)} approved {label} document(s) changed during implementation; "
                                            "approving this gate re-approves them")
                            out += [f"## Approved {label} documents changed since {earlier}", *[f"- `{p}`" for p in changed_files], ""]
                            if earlier == "G4":
                                out += governed.task_changes(SDD / "approvals" / fid / "tasks.approved.md", fd) + [""]
                done, total = task_counts(tasks)
                rounds = len(re.findall(r"^##\s+Phase\s+\d+:\s+Convergence", tasks, re.M | re.I))
                if total == 0 or done < total:
                    blocking.append(f"{total - done} of {total} tasks not ticked (converge/implement did not settle)")
                out += [f"## Tasks: {done}/{total} done; convergence rounds appended: {rounds}", ""]
        if gate == "pr":
            rc = read(wt / ".sdd-verify" / "verify.exit").strip()
            if rc != "0":
                blocking.append("verification failed" if rc else "verification did not run")
            out += [f"## Verification exit code: `{rc or 'n/a'}`", "```",
                    *read(wt / ".sdd-verify" / "verify.log").splitlines()[-25:], "```", "",
                    "## Changes since base", "```", git("diff", "--stat", base, cwd=wt, check=False) or "(none tracked)",
                    git("status", "--short", cwd=wt, check=False), "```", ""]

    if governed.enabled(wt):   # what the independent reviewer found goes in front of the approver
        lines, found = governed.review_summary(gate, wt, feature_dir(wt, s.get("number")))
        out += lines
        blocking += found

    out.append("## Blocking checks" if blocking else "## Blocking checks: none")
    out += [f"- {b}" for b in blocking]
    out += ["", f"Decide: `sdd approve {fid} {gate}`  or  `sdd reject {fid} {gate} -m \"feedback\"`"]
    return "\n".join(out) + "\n", blocking


# --------------------------------------------------------------------------- commands run INSIDE the workflows
def cmd_gate(a) -> int:
    fid, gate, wt = a.id, a.gate, Path.cwd()
    s = load_state(fid)
    if gate == "convergence":
        fd = feature_dir(wt, s.get("number"))
        done, total = task_counts(read(fd / "tasks.md")) if fd else (0, 0)
        if total and done == total:
            print("convergence gate: converge appended no tasks; nothing to approve")
            return 0
    d = decision(fid, gate)
    if d and d.get("decision") == "approved":
        print(f"{gate} gate approved by {d.get('by')}")
        return 0
    if d and d.get("decision") == "rejected":
        print(f"{gate} gate REJECTED: {d.get('comment')}")
        return EXIT_REJECTED
    pack, blocking = build_pack(fid, gate, wt, s)
    pdir = SDD / "review" / fid
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / f"{gate}.md").write_text(pack)
    manual = {g.strip() for g in a.manual.split(",") if g.strip()} | ALWAYS_MANUAL
    if governed.enabled(wt):
        manual |= set(GATES) - {"replan"}   # replan stays automatic only when no amendment is proposed
    if gate not in manual and not blocking:
        jwrite(SDD / "approvals" / fid / f"{gate}.json",
               {"decision": "approved", "by": "auto-policy", "at": now(), "comment": "no blocking checks"})
        audit("gate_auto_approved", fid, gate=gate)
        print(f"{gate} gate auto-approved (policy: not a manual gate for this risk tier; checks clean)")
        return 0
    marker = pdir / f".pending-{gate}"
    if not marker.exists():
        marker.write_text(now())
        audit("gate_pending", fid, gate=gate, blocking=blocking)
    print(f"AWAITING APPROVAL: {fid} / {gate}\nreview pack: {pdir / (gate + '.md')}")
    for b in blocking:
        print(f"  blocking: {b}")
    return EXIT_PENDING


def cmd_finish(a) -> int:
    fid, wt = a.id, Path.cwd()
    s = load_state(fid)
    git("add", "-A", cwd=wt)
    if git("status", "--porcelain", cwd=wt):
        subject = {"C-0": "chore: constitution and roadmap"}.get(fid) or (
            f"chore({fid[2:]}): replanning" if fid.startswith("R-") else f"feat({fid}): {s.get('title') or fid}")
        git("commit", "-q", "-m", subject, "-m", f"Spec Kit SDD run {s.get('run_id', '?')}; gates approved.", cwd=wt)
    s["branch"] = git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt)
    s["finished_at"] = now()
    save_state(fid, s)
    audit("finished", fid, branch=s["branch"])
    print(f"committed on {s['branch']}")
    return 0


EXPECTED = {"specify": "spec.md", "plan": "plan.md", "tasks": "tasks.md"}


def cmd_expect(a) -> int:
    """Fail the run when an agent stage finished without writing its file. An agent that stops
    itself (a failed gate check, a missing input) still exits cleanly, so the engine cannot tell."""
    wt = Path.cwd()
    fd = feature_dir(wt, load_state(a.id).get("number"))
    name = EXPECTED[a.stage]
    if fd and read(fd / name).strip():
        print(f"{a.stage}: {name} written")
        return 0
    lines = [f"STAGE PRODUCED NOTHING: /speckit.{a.stage} finished without writing {name}."]
    notes = sorted((wt / "governance" / "stops").glob("*.md"), key=lambda p: p.stat().st_mtime)
    if notes:
        lines.append(f"The agent left a stop note, {notes[-1].relative_to(wt)}:")
        lines += ["  " + line for line in read(notes[-1]).splitlines()[:25]]
    lines.append(f"Fix the cause, then: sdd retry {a.id}")
    print("\n".join(lines))
    # The engine keeps a shell step's output in its own run state, so also put it where people look.
    log = SDD / "logs" / f"{a.id}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as handle:
        handle.write("\n" + "\n".join(lines) + "\n")
    audit("stage_produced_nothing", a.id, stage=a.stage)
    return 1


def cmd_open_tasks(a) -> int:
    """Exit 0 when every task is ticked (converged), 1 when work remains. Loop condition for build."""
    s = load_state(a.id)
    fd = feature_dir(Path.cwd(), s.get("number"))
    done, total = task_counts(read(fd / "tasks.md")) if fd else (0, 0)
    print(f"tasks {done}/{total} done")
    return 0 if total and done == total else 1


# --------------------------------------------------------------------------- run launching
def launch(fid: str, workflow: str, inputs: dict, extra: dict) -> None:
    """Create the worktree + branch for a run and start its workflow (stops at the first open gate)."""
    base = base_branch()
    wt = SDD / "worktrees" / fid
    if not wt.exists():
        # Spec Kit >=0.12 no longer creates git branches itself (that moved to an
        # optional extension), so the driver owns one branch per run.
        branch = f"sdd/{fid}"
        if git("branch", "--list", branch):
            git("worktree", "add", str(wt), branch)
        else:
            git("worktree", "add", "-b", branch, str(wt), base)
    s = {"id": fid, **extra, "worktree": str(wt), "base_ref": git("rev-parse", "HEAD", cwd=wt), "started_at": now()}
    save_state(fid, s)
    cmd = ["specify", "workflow", "run", str(ROOT / "workflows" / workflow)]
    for k, v in inputs.items():
        cmd += ["-i", f"{k}={v}"]
    audit("start", fid, base=base, workflow=workflow)
    run_logged(cmd, wt, child_env(fid, s), SDD / "logs" / f"{fid}.log")
    s["run_id"] = newest_run_id(wt)
    s["branch"] = git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt, check=False)
    save_state(fid, s)


def integration_for(f: dict, defaults: dict) -> str:
    return f.get("integration", defaults.get("integration", "auto"))


def start_one(fid: str, defaults: dict, feats: dict) -> str:
    f = feats[fid]
    status, detail = status_of(fid, f)
    if status != "ready":
        return f"{fid}: skipped ({status} {detail})".strip()
    if governed.enabled(ROOT):
        problem = governed.preflight_problem(ROOT, child_env(fid, {}))
        if problem:
            return (f"{fid}: NOT started. The gate check that every governed command runs first fails "
                    f"in the agent's environment:\n{problem}")
    flat = lambda t: " ".join(str(t or "").split())
    # A governed repository uses the variant with a human gate on tasks that converge appends.
    launch(fid, "sdd-feature-governed.yml" if governed.enabled(ROOT) else "sdd-feature.yml", {
        "feature_id": fid, "title": f["title"], "number": str(f["number"]), "slug": f["slug"],
        "description": flat(f["description"]), "out_of_scope": flat(f.get("out_of_scope")),
        "tech_approach": flat(f.get("tech_approach")), "clarify_focus": flat(f.get("clarify_focus")),
        "depends_on": ",".join(f["depends_on"]),
        "manual_gates": ",".join(sorted(manual_gates(f, defaults))),
        "test_cmd": f.get("test_cmd", defaults.get("test_cmd", "")),
        "integration": integration_for(f, defaults),
    }, {"title": f["title"], "number": f["number"]})
    return f"{fid}: {' '.join(status_of(fid, f)).strip()}"


def start_replan(fid: str) -> None:
    s = load_state(fid)
    f = fdef(fid)
    launch(f"R-{fid}", "sdd-replan.yml", {
        "feature_id": fid, "title": f.get("title", fid), "spec_dir": s.get("spec_dir", ""),
        "integration": integration_for(f, _CTX["defaults"]),
    }, {"title": f"Replanning after {fid}", "origin": fid})
    audit("replan_started", fid)


def merge_branch(fid: str, message: str) -> None:
    s = load_state(fid)
    base = base_branch()
    if git("rev-parse", "--abbrev-ref", "HEAD") != base:
        raise RuntimeError(f"check out {base} in {ROOT} first")
    try:
        git("merge", "--no-ff", s["branch"], "-m", message)
    except RuntimeError as e:
        git("merge", "--abort", check=False)
        raise RuntimeError(f"merge conflict, aborted: {e}") from e


def close_pseudo(fid: str) -> str:
    """Constitution or replan run finished: merge it into base and release whatever waits on it."""
    s = load_state(fid)
    try:
        merge_branch(fid, f"Merge {fid}: {s.get('title', fid)}")
    except RuntimeError as e:
        return f"{fid}: finished but NOT merged: {e}"
    s.update(merged=True, closed=True, closed_at=now())
    save_state(fid, s)
    git("worktree", "remove", "--force", s["worktree"], check=False)
    if fid.startswith("R-"):
        o = load_state(fid[2:])
        o["closed"], o["closed_at"] = True, now()
        save_state(fid[2:], o)
    audit("closed", fid)
    return f"{fid}: merged into {base_branch()}; closed" + (f" ({fid[2:]} is now closed)" if fid.startswith("R-") else "")


def start_wave_replan(w: dict) -> None:
    """Wave-boundary replanning: runs once every feature in the wave is closed, BEFORE the next wave's
    foundation can start, so what this wave taught shapes the next foundation."""
    members = [f"{k} {f['title']}" for k, f in _CTX["feats"].items() if f["wave"] == w["id"]]
    nxt = [x for x in _CTX["waves"]][[x["id"] for x in _CTX["waves"]].index(w["id"]) + 1:][:1]
    launch(f"R-{w['id']}", "sdd-wave-replan.yml", {
        "wave_id": w["id"], "wave_name": w.get("name", w["id"]), "features": "; ".join(members),
        "next_wave": (nxt[0]["id"] + " " + nxt[0].get("name", "")) if nxt else "none (last wave)",
        "integration": _CTX["defaults"].get("integration", "auto"),
    }, {"title": f"Wave {w['id']} replanning", "origin": w["id"]})
    audit("wave_replan_started", w["id"])


def settle_waves() -> list[str]:
    """Close a wave when all its features are closed: start the wave replan, or close at once if
    replanning is off or the wave is empty."""
    msgs = []
    for w in _CTX["waves"]:
        wid = w["id"]
        if wave_closed(wid):
            continue
        members = [k for k, f in _CTX["feats"].items() if f["wave"] == wid]
        if not all(load_state(k).get("closed") for k in members):
            continue
        if not members or not _CTX["defaults"].get("replan", True):
            save_state(wid, {**load_state(wid), "closed": True, "closed_at": now()})
            audit("wave_closed", wid)
            msgs.append(f"{wid}: wave closed")
        elif not load_state(f"R-{wid}"):
            start_wave_replan(w)
            msgs.append(f"{wid}: all features closed; wave replanning started")
    return msgs


def run_entry_check(wid: str, accept: bool = False) -> str:
    """Wave entry check: confirms the foundation delivered what the wave needs, before its features start."""
    w = _CTX["wmap"][wid]
    s = load_state(wid)
    if accept:
        s.update(entry_passed=True, entry_by=os.environ.get("USER", "reviewer"), entry_at=now())
        save_state(wid, s)
        audit("wave_entry_accepted", wid, by=s["entry_by"])
        return f"{wid}: entry check accepted by a human"
    rc = run_logged(["sh", "-c", w["entry_check"]], ROOT, dict(os.environ), SDD / "logs" / f"wave-{wid}.log")
    audit("wave_entry_check", wid, rc=rc, command=w["entry_check"])
    if rc == 0:
        s.update(entry_passed=True, entry_at=now())
        save_state(wid, s)
        return f"{wid}: entry check passed"
    return f"{wid}: entry check FAILED (rc={rc}); see .sdd/logs/wave-{wid}.log. Fix it, or `sdd wave-check {wid} --accept`"


def entry_checks_due() -> list[str]:
    msgs = []
    ids = [w["id"] for w in _CTX["waves"]]
    for i, w in enumerate(_CTX["waves"]):
        if not w.get("entry_check") or entry_passed(w["id"]) or not load_state(CONST_ID).get("closed"):
            continue
        if all(wave_closed(x) for x in ids[:i]) and all(load_state(f).get("closed") for f in w["foundation"]):
            msgs.append(run_entry_check(w["id"]))
    return msgs


def reconcile() -> list[str]:
    """Close finished constitution/replan runs, then settle waves; repeat until nothing changes."""
    msgs = []
    for _ in range(20):
        closed = []
        for p in sorted((SDD / "state").glob("*.json")) if (SDD / "state").exists() else []:
            fid = p.stem
            if is_pseudo(fid) and not load_state(fid).get("closed") and status_of(fid, fdef(fid))[0] == "done":
                closed.append(close_pseudo(fid))
        settled = settle_waves()
        msgs += closed + settled
        if not closed and not settled:
            break
    return msgs


# --------------------------------------------------------------------------- driver commands
def cmd_validate(a) -> int:
    defaults, feats = load_manifest()
    print(f"{len(feats)} features in {len(_CTX['waves'])} wave(s), valid.")
    for w in _CTX["waves"]:
        ids = [k for k, f in feats.items() if f["wave"] == w["id"]]
        fnd = [k for k in ids if feats[k]["foundation"]]
        rest = [k for k in ids if not feats[k]["foundation"]]
        print(f"  {w['id']} {w.get('name', '')}")
        print(f"      foundation: {', '.join(fnd) or '(none)'}"
              + (f"   entry check: {w['entry_check']}" if w.get("entry_check") else ""))
        print(f"      features:   {', '.join(rest) or '(none)'}")
    print("Order inside the dependency graph (a wave also waits for every earlier wave to close,")
    print("and its non-foundation features wait for the wave's foundation):")
    for i, lvl in enumerate(dep_levels(feats), 1):
        print(f"  level {i}: {', '.join(lvl)}")
    if not (_CTX["project"].get("mission") or "").strip():
        print("note: features.yml has no project.mission; `sdd constitution` needs it")
    return 0


def cmd_status(a) -> int:
    defaults, feats = load_manifest()
    rows = []
    for fid, f in feats.items():
        st, detail = status_of(fid, f)
        rows.append({"id": fid, "wave": f["wave"], "risk": f["risk"], "status": st, "detail": detail,
                     "title": ("[foundation] " if f["foundation"] else "") + f["title"]})
    for p in sorted((SDD / "state").glob("*.json")) if (SDD / "state").exists() else []:
        if is_pseudo(p.stem):
            st, detail = status_of(p.stem, fdef(p.stem))
            rows.append({"id": p.stem, "wave": "-", "risk": "-", "status": st, "detail": detail,
                         "title": load_state(p.stem).get("title", "")})
    if a.json:
        print(json.dumps(rows, indent=2))
        return 0
    for w in _CTX["waves"]:
        members = [k for k, f in feats.items() if f["wave"] == w["id"]]
        n = sum(1 for k in members if load_state(k).get("closed"))
        entry = "" if not w.get("entry_check") else ("  entry check: " + ("passed" if entry_passed(w["id"]) else "pending"))
        print(f"WAVE {w['id']} {w.get('name', '')}: {n}/{len(members)} closed"
              f"{'  [wave closed]' if wave_closed(w['id']) else ''}{entry}")
    print()
    for r in rows:
        print(f"{r['id']:10} {r['wave']:4} {r['risk']:7} {r['status']:11} {r['detail']:22} {r['title']}")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("\n" + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


def cmd_constitution(a) -> int:
    """Step 1 (once): /speckit.constitution from the project block, then docs/roadmap.md."""
    defaults, feats = load_manifest()
    if load_state(CONST_ID).get("closed"):
        die("constitution already defined. Amendments happen through replanning (step 3).")
    if a.skip:
        save_state(CONST_ID, {"id": CONST_ID, "title": "Constitution (pre-existing)", "closed": True, "merged": True})
        audit("constitution_skipped", CONST_ID)
        print("marked the constitution as already defined; features may start")
        return 0
    if load_state(CONST_ID).get("run_id"):
        die(f"constitution already started: `sdd status`, then approve/reject at its gate")
    proj = _CTX["project"]
    if not (proj.get("mission") or "").strip():
        die("features.yml needs project.mission (and ideally tech_stack, standards) first")
    if governed.enabled(ROOT):
        problem = governed.baseline_problem(ROOT, sys.executable)
        if problem:
            die("this repository is governed: the baseline (gate G0) must be approved and committed before the "
                "constitution.\n" + problem)
    prompt = (
        "Work only inside the current folder, using relative paths: it is a complete checkout, and the "
        "main checkout above it is out of bounds.\n"
        "Create the project constitution.\n"
        f"MISSION (why this project exists):\n{proj.get('mission', '').strip()}\n\n"
        f"TECH STACK (for the engineering team):\n{proj.get('tech_stack', '').strip()}\n\n"
        f"CODING STANDARDS, BEST PRACTICES, ARCHITECTURE RULES AND STYLE:\n{proj.get('standards', '').strip()}\n\n"
        "Roadmap: the ordered waves (each opens with a foundation iteration) are written to "
        "docs/roadmap.md in the next step; reference it."
    )
    seed = " | ".join(
        f"{w['id']} {w.get('name', '')} ({w.get('goal', '')}): foundation first: " +
        (", ".join(f"{k} {feats[k]['title']}" for k in w["foundation"]) or "none") + "; then: " +
        (", ".join(f"{k} {f['title']}" for k, f in feats.items() if f["wave"] == w["id"] and not f["foundation"]) or "none")
        for w in _CTX["waves"])
    launch(CONST_ID, "sdd-constitution.yml",
           {"constitution_prompt": prompt, "roadmap_seed": " ".join(seed.split()),
            "integration": defaults.get("integration", "auto")},
           {"title": "Constitution and roadmap"})
    for m in reconcile():
        print(m)
    print(f"{CONST_ID}: {' '.join(status_of(CONST_ID, fdef(CONST_ID))).strip()}")
    return 0


def cmd_start(a) -> int:
    defaults, feats = load_manifest()
    for m in [*reconcile(), *entry_checks_due()]:
        print(m)
    if a.ids:
        ids = a.ids
    else:
        ids = [fid for fid, f in feats.items() if status_of(fid, f)[0] == "ready"][: a.max]
    unknown = [i for i in ids if i not in feats]
    if unknown:
        die(f"unknown feature(s): {', '.join(unknown)}")
    if not ids:
        print("nothing ready to start")
        return 0
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        for line in ex.map(lambda i: start_one(i, defaults, feats), ids):
            print(line)
    return 0


def cmd_wave_check(a) -> int:
    """Run (or, with --accept, sign off) a wave's entry check."""
    load_manifest()
    if a.wave not in _CTX["wmap"]:
        die(f"unknown wave {a.wave}")
    if not _CTX["wmap"][a.wave].get("entry_check") and not a.accept:
        print(f"{a.wave} has no entry_check; nothing to run")
        return 0
    print(run_entry_check(a.wave, accept=a.accept))
    return 0


def reviewer() -> str | None:
    """Who is deciding at an interactive prompt. In a governed repository the approval record needs a
    GitHub login, which comes from --by or SDD_APPROVER_GITHUB, never from the machine's user name."""
    return None if governed.enabled(ROOT) else os.environ.get("USER", "reviewer")


def awaiting_gate(fid) -> str:
    st, gate = status_of(fid, fdef(fid))
    if st != "awaiting":
        die(f"{fid} is not awaiting a gate (status: {st} {gate})")
    return gate


def cmd_review(a) -> int:
    load_manifest()
    gate = a.gate or awaiting_gate(a.id)
    p = SDD / "review" / a.id / f"{gate}.md"
    if not p.exists():
        die(f"no review pack at {p}")
    print(p.read_text())
    if not sys.stdin.isatty():
        return 0
    ans = input("[a]pprove / [r]eject / [s]kip > ").strip().lower()
    if ans.startswith("a"):
        n = open_markers(a.id) if gate == "spec" else 0
        allow = False
        if n:
            if not input(f"{n} open [NEEDS CLARIFICATION] marker(s) remain. Accept them anyway? [y/N] ").strip().lower().startswith("y"):
                print("Not approved. Re-run and choose [r]eject to send feedback.")
                return 0
            allow = True
        a.gate, a.by, a.comment, a.allow_open = gate, reviewer(), None, allow
        return cmd_approve(a)
    if ans.startswith("r"):
        a.gate, a.by = gate, reviewer()
        a.message = input("feedback for the agent > ").strip()
        return cmd_reject(a)
    return 0


def cmd_approve(a) -> int:
    load_manifest()
    gate = a.gate or awaiting_gate(a.id)
    if gate not in GATES:
        die(f"unknown gate {gate}; choose from {', '.join(GATES)}")
    st, cur = status_of(a.id, fdef(a.id))
    if not (st == "awaiting" and cur == gate):
        die(f"{a.id} is not awaiting the {gate} gate (status: {st} {cur})")
    n = open_markers(a.id) if gate == "spec" else 0
    if n and not a.allow_open:
        die(f"spec still has {n} open [NEEDS CLARIFICATION] marker(s). Resolve them via "
            f"`sdd reject {a.id} spec -m ...`, or accept them explicitly with --allow-open.")
    s = load_state(a.id)
    wt = Path(s.get("worktree", ""))
    if governed.enabled(wt) and gate in governed.REVIEWED_GATES and not getattr(a, "accept_blocking", False):
        blocking = build_pack(a.id, gate, wt, s)[1]
        if blocking and not (sys.stdin.isatty() and input(
                "Blocking checks:\n  " + "\n  ".join(blocking) + "\nApprove anyway? [y/N] ").strip().lower().startswith("y")):
            die(f"not approved: {len(blocking)} blocking check(s) remain:\n  " + "\n  ".join(blocking) +
                f"\nReject with feedback (sdd reject {a.id} {gate} -m ...), or approve deliberately with --accept-blocking.")
    if governed.enabled(wt):
        proposed_here = gate != "replan" or changed(wt, s.get("base_ref") or "HEAD", governed.DRAFT)
        try:
            record = governed.record_approval(gate, wt, feature_dir(wt, s.get("number")), a.by, getattr(a, "name", None),
                                              getattr(a, "role", None), a.comment or "") if proposed_here else None
        except governed.Problem as e:
            die(str(e))
        if record:
            print(f"recorded {record.relative_to(wt)} (bound to the approved files by SHA-256)")
            audit("library_record", a.id, gate=gate, record=str(record.relative_to(wt)))
        fd = feature_dir(wt, s.get("number"))
        if gate in ("spec", "tasks") and fd:   # keep what was approved, so a later change can be shown as a diff
            kept = SDD / "approvals" / a.id / f"{gate}.approved.md"
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(read(fd / f"{gate}.md"))
        a.by = a.by or os.environ.get("SDD_APPROVER_GITHUB")
    jwrite(SDD / "approvals" / a.id / f"{gate}.json",
           {"decision": "approved", "by": a.by or os.environ.get("USER", "reviewer"), "at": now(),
            "comment": a.comment or ""})
    audit("approved", a.id, gate=gate, by=a.by or os.environ.get("USER"), open_markers_accepted=n)
    print(f"approved {a.id} / {gate}. `sdd advance` will continue the run.")
    return 0


def cmd_reject(a) -> int:
    load_manifest()
    gate = a.gate or awaiting_gate(a.id)
    if not a.message:
        die("a rejection needs feedback: -m \"what to change\"")
    jwrite(SDD / "approvals" / a.id / f"{gate}.json",
           {"decision": "rejected", "by": a.by or os.environ.get("USER", "reviewer"), "at": now(),
            "comment": a.message})
    audit("rejected", a.id, gate=gate, comment=a.message)
    print(f"rejected {a.id} / {gate}. `sdd advance` will apply your feedback and re-open the gate.")
    return 0


def revise(fid: str, gate: str, comment: str) -> int:
    s = load_state(fid)
    wt = Path(s["worktree"])
    if is_pseudo(fid):
        rdir = wt / "docs" / "review"
    else:
        fd = feature_dir(wt, s.get("number"))
        if fd is None:
            return 1
        rdir = fd / "review"
    rdir.mkdir(parents=True, exist_ok=True)
    stem = f"{fid}-{gate}" if is_pseudo(fid) else gate
    n = len(list(rdir.glob(f"{stem}-feedback-*.md"))) + 1
    fb = rdir / f"{stem}-feedback-{n}.md"
    fb.write_text(f"# {gate} gate feedback #{n}\n\n{comment}\n")
    hist = SDD / "approvals" / fid / "_history"
    hist.mkdir(parents=True, exist_ok=True)
    (SDD / "approvals" / fid / f"{gate}.json").replace(hist / f"{gate}-{int(time.time())}.json")
    (SDD / "review" / fid / f".pending-{gate}").unlink(missing_ok=True)
    audit("revise_start", fid, gate=gate, feedback=str(fb.relative_to(wt)))
    cmd = ["specify", "workflow", "run", str(ROOT / "workflows/sdd-revise.yml"),
           "-i", f"feature_id={fid}", "-i", f"gate={gate}", "-i", f"feedback_file={fb.relative_to(wt)}",
           "-i", f"integration={integration_for(fdef(fid), _CTX['defaults'])}"]
    rc = run_logged(cmd, wt, child_env(fid, s), SDD / "logs" / f"{fid}.log")
    audit("revise_done", fid, gate=gate, rc=rc)
    return rc


def advance_one(fid: str) -> str | None:
    st, detail = status_of(fid, fdef(fid))
    s = load_state(fid)
    wt = Path(s.get("worktree", ""))
    if st == "rejected":
        rc = revise(fid, detail, decision(fid, detail).get("comment", ""))
        note = "feedback applied" if rc == 0 else f"revise FAILED (rc={rc}, see .sdd/logs/{fid}.log)"
    elif st == "approved":
        note = "resumed"
    else:
        return None
    audit("resume", fid, after=st, gate=detail)
    run_logged(["specify", "workflow", "resume", s.get("run_id", "")], wt, child_env(fid, s), SDD / "logs" / f"{fid}.log")
    s["branch"] = git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt, check=False)
    save_state(fid, s)
    return f"{fid}: {st} {detail} -> {note} -> {' '.join(status_of(fid, fdef(fid))).strip()}"


def advance_all(ids, jobs) -> int:
    defaults, feats = load_manifest()
    pseudo = [p.stem for p in sorted((SDD / "state").glob("*.json"))] if (SDD / "state").exists() else []
    pool = [i for i in (ids or [*feats, *[p for p in pseudo if is_pseudo(p)]])]
    todo = [i for i in pool if status_of(i, fdef(i))[0] in ("approved", "rejected")]
    n = len(todo)
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        for line in ex.map(advance_one, todo):
            if line:
                print(line)
    for m in reconcile():
        print(m)
        n += 1
    return n


def cmd_advance(a) -> int:
    if not a.loop:
        n = advance_all(a.ids, a.jobs)
        print("nothing to advance" if n == 0 else "")
        return 0
    print(f"advancing every {a.loop}s; Ctrl-C to stop")
    try:
        while True:
            advance_all(a.ids, a.jobs)
            time.sleep(a.loop)
    except KeyboardInterrupt:
        return 0


def cmd_retry(a) -> int:
    """Resume a run that failed at a normal step (agent error, timeout), not at a gate."""
    load_manifest()
    st, detail = status_of(a.id, fdef(a.id))
    if st != "failed":
        die(f"{a.id} is not failed (status: {st} {detail})")
    s = load_state(a.id)
    audit("retry", a.id, step=detail)
    run_logged(["specify", "workflow", "resume", s["run_id"]], Path(s["worktree"]), child_env(a.id, s), SDD / "logs" / f"{a.id}.log")
    for m in reconcile():
        print(m)
    print(f"{a.id}: {' '.join(status_of(a.id, fdef(a.id))).strip()}")
    return 0


def cmd_reset(a) -> int:
    """Throw away a run that has not been merged (its worktree, branch, decisions and review packs)
    so that it can be started again from nothing."""
    import shutil
    load_manifest()
    s = load_state(a.id)
    if not s:
        die(f"{a.id} has no run to reset")
    built = [k for k in _CTX["feats"] if load_state(k).get("merged")]
    redo_constitution = a.id == CONST_ID and not built
    if (s.get("merged") or s.get("closed")) and not redo_constitution:
        die(f"{a.id} is already merged; it cannot be reset")
    if redo_constitution and s.get("closed"):
        print("The constitution will be drafted again. Files already merged stay as they are until you approve the new draft.")
    if s.get("worktree"):
        git("worktree", "remove", "--force", s["worktree"], check=False)
    git("branch", "-D", f"sdd/{a.id}", check=False)
    state_path(a.id).unlink(missing_ok=True)
    for folder in (SDD / "approvals" / a.id, SDD / "review" / a.id):
        shutil.rmtree(folder, ignore_errors=True)
    audit("reset", a.id)
    print(f"{a.id}: run discarded. Start it again with `sdd start {a.id}`.")
    return 0


REBIND = {"spec": "G2", "plan": "G3", "tasks": "G4"}


def cmd_rebind(a) -> int:
    """Governed repository: re-approve an earlier gate for files that changed after you approved it,
    without re-running the stage. Shows what changed and asks first."""
    load_manifest()
    s = load_state(a.id)
    wt = Path(s.get("worktree", ""))
    if not governed.enabled(wt):
        die("rebind is only for a governed repository")
    fd = feature_dir(wt, s.get("number"))
    gate = REBIND[a.gate]
    stale = governed.stale_artifacts(wt, gate, fd)
    if not stale:
        print(f"{a.id}: {gate} is not stale; nothing to do")
        return 0
    print(f"{a.id}: these files changed after you approved the {a.gate} gate ({gate}):")
    for path in stale:
        print(f"  {path}")
    if not a.yes and not (sys.stdin.isatty() and input("Re-approve them as they now stand? [y/N] ").strip().lower().startswith("y")):
        die("not re-approved")
    try:
        record = governed.rebind(wt, gate, fd, a.by, getattr(a, "name", None), a.comment or "Re-approved after a later stage changed these files.")
    except governed.Problem as e:
        die(str(e))
    audit("rebind", a.id, gate=a.gate, files=stale)
    print(f"recorded {record.relative_to(wt)}")
    return 0


def cmd_merge(a) -> int:
    load_manifest()
    if is_pseudo(a.id):
        die("constitution and replanning runs are merged automatically by `sdd advance`")
    st, detail = status_of(a.id, fdef(a.id))
    if st != "done":
        die(f"{a.id} is not done (status: {st} {detail})")
    s = load_state(a.id)
    try:
        merge_branch(a.id, f"Merge {a.id}: {s['title']}")
    except RuntimeError as e:
        die(f"{e}\nResolve by hand, then `sdd mark-merged {a.id}`.")
    return mark_merged(a.id)


def mark_merged(fid: str) -> int:
    load_manifest()
    s = load_state(fid)
    wt = Path(s.get("worktree", ""))
    fd = feature_dir(wt, s.get("number")) if wt.exists() else None
    if fd is None:
        hits = sorted((ROOT / "specs").glob(f"{int(s.get('number', 0)):03d}-*"))
        fd = hits[0] if hits else None
    s["spec_dir"] = str(fd.relative_to(wt if wt.exists() and str(fd).startswith(str(wt)) else ROOT)) if fd else ""
    s["merged"], s["merged_at"] = True, now()
    save_state(fid, s)
    git("worktree", "remove", "--force", s["worktree"], check=False)
    audit("merged", fid, branch=s.get("branch"))
    if _CTX["defaults"].get("replan", True):
        print(f"{fid}: merged. Replanning (revise constitution, update roadmap) ...")
        start_replan(fid)
        for m in reconcile():
            print(m)
        print(f"{fid}: {' '.join(status_of(fid, fdef(fid))).strip()}")
    else:
        s["closed"] = True
        save_state(fid, s)
        print(f"{fid}: merged and closed (replan disabled).")
        for m in reconcile():
            print(m)
    return 0


# --------------------------------------------------------------------------- guided wave loop
Q_GATE = "[a]pprove / [r]eject / [s]kip / [q]uit > "
Q_MARKERS = "open [NEEDS CLARIFICATION] marker(s) remain. Accept them anyway? [y/N] "
Q_FEEDBACK = "feedback for the agent (what should change) > "
Q_MERGE = "Merge into the base branch and start replanning? [y/N] "
Q_ENTRY = "Sign the entry check off by hand? [y/N] "
Q_CONST = "Start the constitution now? [y/N] "
Q_RETRY = "Retry the failed step? [y/N] "


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip().lower()
    except EOFError:
        return "q"


def guided_gate(fid: str, gate: str) -> str:
    """Show the review pack and take a decision. Returns approved, rejected, skipped or quit."""
    p = SDD / "review" / fid / f"{gate}.md"
    bar = "-" * 72
    print(f"\n{bar}\n{fid} is waiting for you at the {gate} gate\n{bar}")
    print(p.read_text() if p.exists() else "(no review pack found)")
    while True:
        ans = ask(Q_GATE)
        if ans.startswith("a"):
            n = open_markers(fid) if gate == "spec" else 0
            if n and not ask(f"{n} {Q_MARKERS}").startswith("y"):
                print("Not approved. Choose [r]eject to send feedback instead.")
                continue
            try:
                cmd_approve(argparse.Namespace(id=fid, gate=gate, by=None, comment=None, allow_open=bool(n)))
            except SystemExit:
                return "skipped"
            return "approved"
        if ans.startswith("r"):
            msg = ask(Q_FEEDBACK)
            if not msg or msg == "q":
                print("Feedback is required to reject; not rejected.")
                continue
            cmd_reject(argparse.Namespace(id=fid, gate=gate, by=None, message=msg))
            return "rejected"
        if ans.startswith("s"):
            return "skipped"
        if ans.startswith("q"):
            return "quit"


def cmd_wave(a) -> int:
    """Guided loop for one wave: foundation first, then its features, stopping at each human gate."""
    defaults, feats = load_manifest()
    wid = a.wave
    if wid not in _CTX["wmap"]:
        die(f"unknown wave {wid}. Waves: {', '.join(w['id'] for w in _CTX['waves'])}")
    tty = sys.stdin.isatty() and not a.no_prompt
    ids = [w["id"] for w in _CTX["waves"]]
    open_before = [x for x in ids[: ids.index(wid)] if not wave_closed(x)]
    if open_before:
        die(f"wave {wid} cannot start: earlier wave(s) not closed: {', '.join(open_before)}.\n"
            f"Finish them first: `sdd wave {open_before[0]}`")
    members = sorted((k for k, f in feats.items() if f["wave"] == wid), key=lambda k: (not feats[k]["foundation"], feats[k]["number"]))
    scope = [CONST_ID, *members, *[f"R-{k}" for k in members], f"R-{wid}"]
    skipped: set[tuple[str, str]] = set()
    declined_entry = declined_merge = declined_retry = False
    print(f"Wave {wid} ({_CTX['wmap'][wid].get('name', '')}): "
          f"foundation {', '.join(_CTX['wmap'][wid]['foundation']) or 'none'}; "
          f"features {', '.join(k for k in members if not feats[k]['foundation']) or 'none'}")

    def table() -> None:
        for k in members:
            st, d = status_of(k, feats[k])
            print(f"  {k:8} {st:11} {d:22} {'[foundation] ' if feats[k]['foundation'] else ''}{feats[k]['title']}")

    for rnd in range(1, a.max_rounds + 1):
        acted = False
        # --- constitution comes first, once
        if not load_state(CONST_ID).get("closed"):
            if not load_state(CONST_ID).get("run_id"):
                if tty and ask(Q_CONST).startswith("y"):
                    cmd_constitution(argparse.Namespace(skip=False))
                    acted = True
                else:
                    die("the constitution is not defined yet: run `sdd constitution` (or `sdd constitution --skip`).")
        msgs = reconcile()
        if not declined_entry:
            for m in entry_checks_due():
                msgs.append(m)
                if "FAILED" in m:
                    print(m)
                    if tty and ask(Q_ENTRY).startswith("y"):
                        msgs.append(run_entry_check(wid, accept=True))
                    else:
                        declined_entry = True
                    msgs = [x for x in msgs if x is not m]
        for m in msgs:
            print(m)
        acted |= bool(msgs)
        if wave_closed(wid):
            print(f"\nWave {wid} is complete: every feature is merged and replanned, and the wave replan is approved.")
            table()
            return 0

        # --- start whatever is ready (the foundation first, because the rest are blocked on it)
        ready = [k for k in members if status_of(k, feats[k])[0] == "ready"]
        if ready:
            print(f"\nStarting: {', '.join(ready)} (agent stages run now; logs in .sdd/logs/)")
            with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
                for line in ex.map(lambda i: start_one(i, defaults, feats), ready):
                    print(line)
            acted = True

        # --- continue everything that already has a decision
        live = [i for i in scope if load_state(i).get("run_id")]
        if live and advance_all(live, a.jobs):
            acted = True

        # --- merge finished features
        for k in members:
            if status_of(k, feats[k])[0] != "done":
                continue
            if a.auto_merge or (tty and not declined_merge and ask(f"\n{k} passed every gate. {Q_MERGE}").startswith("y")):
                try:
                    merge_branch(k, f"Merge {k}: {load_state(k)['title']}")
                    mark_merged(k)
                    acted = True
                except RuntimeError as e:
                    print(f"{k}: {e}\nResolve by hand, then `sdd mark-merged {k}`.")
            elif tty:
                declined_merge = True
            else:
                print(f"{k} is ready to merge: `sdd merge {k}` (or re-run with --auto-merge)")

        # --- failed runs need a human, too
        failed = [(k, status_of(k, fdef(k))[1]) for k in scope if load_state(k).get("run_id") and status_of(k, fdef(k))[0] == "failed"]
        for k, step in failed:
            print(f"{k} failed at step '{step}'. See .sdd/logs/{k}.log")
            if tty and not declined_retry and ask(Q_RETRY).startswith("y"):
                cmd_retry(argparse.Namespace(id=k))
                acted = True
            else:
                declined_retry = True

        # --- human gates
        pending = [(i, g) for i in scope if load_state(i).get("run_id")
                   for st, g in [status_of(i, fdef(i))] if st == "awaiting" and (i, g) not in skipped]
        if pending:
            if not tty:
                print(f"\nWaiting on you ({len(pending)}):")
                for i, g in pending:
                    print(f"  {i:10} {g:13} review: sdd review {i}   approve: sdd approve {i} {g}   reject: sdd reject {i} {g} -m \"...\"")
                table()
                if a.poll:
                    time.sleep(a.poll)
                    continue
                print("\nDecide, then re-run `sdd wave " + wid + "` to continue.")
                return 0
            for i, g in pending:
                outcome = guided_gate(i, g)
                if outcome == "quit":
                    print("Stopped. Re-run `sdd wave " + wid + "` any time; nothing is lost.")
                    return 0
                if outcome == "skipped":
                    skipped.add((i, g))
                else:
                    acted = True
            continue

        if not acted:
            print(f"\nWave {wid} is not complete and nothing can move right now:")
            table()
            blockers = {status_of(k, feats[k])[1] for k in members if status_of(k, feats[k])[0] == "blocked"}
            if blockers:
                print("Blocked on: " + ", ".join(sorted(b for x in blockers for b in x.replace("needs ", "").split(","))))
            return 1 if failed else 0
    print(f"Stopped after {a.max_rounds} rounds. Re-run `sdd wave {wid}` to continue.")
    table()
    return 0



def main() -> int:
    ap = argparse.ArgumentParser(prog="sdd", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    add("validate", cmd_validate, "check the manifest; print waves, foundations and dependency order")
    p = add("status", cmd_status, "show every feature's (and constitution/replan run's) state")
    p.add_argument("--json", action="store_true")
    p = add("constitution", cmd_constitution, "step 1 (once): define the constitution and roadmap")
    p.add_argument("--skip", action="store_true", help="a constitution already exists; unblock features")
    p = add("start", cmd_start, "step 2: start ready features in isolated worktrees")
    p.add_argument("ids", nargs="*")
    p.add_argument("--max", type=int, default=5, help="max features to start when no ids given")
    p.add_argument("--jobs", type=int, default=1, help="features to run in parallel")
    p = add("wave", cmd_wave, "GUIDED: run one whole wave (foundation, then features) with approvals along the way")
    p.add_argument("wave")
    p.add_argument("--auto-merge", action="store_true", help="merge each feature after its pr gate (default: ask)")
    p.add_argument("--jobs", type=int, default=1, help="features to run in parallel")
    p.add_argument("--no-prompt", action="store_true", help="never prompt; run one round, list what awaits you")
    p.add_argument("--poll", type=int, metavar="SECONDS", help="without a terminal: keep waiting for approvals made elsewhere")
    p.add_argument("--max-rounds", type=int, default=200)
    p = add("wave-check", cmd_wave_check, "run a wave's entry check (or --accept to sign it off by hand)")
    p.add_argument("wave"); p.add_argument("--accept", action="store_true")
    p = add("review", cmd_review, "show the review pack for a pending gate (prompts if on a TTY)")
    p.add_argument("id"); p.add_argument("gate", nargs="?")
    p = add("approve", cmd_approve, "approve a pending gate")
    p.add_argument("id"); p.add_argument("gate", nargs="?")
    p.add_argument("--by", help="your GitHub login (required in a governed repository)")
    p.add_argument("--name", help="your full name, for the approval record (default: git user.name)")
    p.add_argument("--role", help="your role, for the approval record (default: the role the gate expects)")
    p.add_argument("-m", "--comment")
    p.add_argument("--allow-open", action="store_true", help="accept open clarification markers")
    p.add_argument("--accept-blocking", action="store_true",
                   help="governed repository: approve although the review pack lists blocking checks")
    p = add("reject", cmd_reject, "reject a pending gate with feedback for the agent")
    p.add_argument("id"); p.add_argument("gate", nargs="?")
    p.add_argument("--by"); p.add_argument("-m", "--message", required=True)
    p = add("advance", cmd_advance, "continue runs that have a decision on file; close constitution/replan runs")
    p.add_argument("ids", nargs="*")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--loop", type=int, metavar="SECONDS", help="keep polling")
    p = add("retry", cmd_retry, "resume a run that failed at a normal step")
    p.add_argument("id")
    p = add("rebind", cmd_rebind, "governed: re-approve an earlier gate for files that changed after approval")
    p.add_argument("id"); p.add_argument("gate", choices=sorted(REBIND))
    p.add_argument("--by"); p.add_argument("--name"); p.add_argument("-m", "--comment")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p = add("reset", cmd_reset, "discard a run that has not been merged, so it can start again")
    p.add_argument("id")
    p = add("expect", cmd_expect, "[workflow] fail the run if an agent stage wrote nothing")
    p.add_argument("id"); p.add_argument("stage", choices=sorted(EXPECTED))
    p = add("merge", cmd_merge, "merge a finished feature into base, then start replanning (step 3)")
    p.add_argument("id")
    p = add("mark-merged", lambda a: mark_merged(a.id), "record a feature as merged (PR flow), then replan")
    p.add_argument("id")
    p = add("gate", cmd_gate, "[workflow] evaluate an approval gate")
    p.add_argument("id"); p.add_argument("gate", choices=GATES); p.add_argument("--manual", default="")
    p = add("finish", cmd_finish, "[workflow] commit the run's branch")
    p.add_argument("id")
    p = add("open-tasks", cmd_open_tasks, "[workflow] exit 1 while tasks.md still has unticked tasks")
    p.add_argument("id")

    a = ap.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
