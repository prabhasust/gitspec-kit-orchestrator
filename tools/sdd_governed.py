"""Bridge between `sdd` gates and the governed SDD library's approval records.

A repository is "governed" when the library is installed in it, which we detect by
`governance/scripts/check_gate.py`. In a governed repository:

  * a human approval in `sdd` also writes the library's approval record
    (`governance/approvals/<scope>/<gate>.yaml`), bound to the SHA-256 of the approved files,
    so the gate check at the top of each `/speckit.*` command passes;
  * no gate is ever auto-approved;
  * agents never edit the constitution. They write a draft, and the human approval is what
    copies the draft into place.

Standard library only: `sdd gate` runs inside the workflows under plain python3.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

CONSTITUTION = ".specify/memory/constitution.md"
DRAFT = "governance/packs/constitution/constitution.draft.md"
APPROVALS = "governance/approvals"

# sdd gate -> library gate, and the role the library expects to approve it.
LIBRARY_GATE = {"constitution": "G1", "spec": "G2", "plan": "G3", "tasks": "G4", "convergence": "G4", "pr": "G5"}
ROLE = {"G1": "tech-lead", "G2": "product-owner", "G3": "architect", "G4": "tech-lead", "G5": "code-owner"}
# Files a plan approval (G3) covers, by name prefix; the same list as APPROVED_AT in check_gate.py.
PLAN_PREFIXES = ("plan", "research", "data-model", "quickstart", "threat-model", "architecture", "cost-model")
# Accounts that must never approve; the same pattern as BOT_PAT in check_gate.py.
BOT = re.compile(r"(\[bot\]$|^bot$|copilot|claude|agent|github-actions|^auto-policy$)", re.I)
TICK = re.compile(rb"^(\s*[-*]\s*\[)[xX](\])", re.M)


class Problem(Exception):
    """Something a person must fix before the approval can be recorded."""


def enabled(repo: Path) -> bool:
    return (Path(repo) / "governance/scripts/check_gate.py").is_file() and os.environ.get("SDD_GOVERNED", "1") != "0"


def sha256(path: Path) -> str:
    """Must match sha256() in check_gate.py: for tasks.md a ticked box hashes like an unticked one."""
    data = Path(path).read_bytes()
    if Path(path).name == "tasks.md":
        data = TICK.sub(rb"\1 \2", data)
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- constitution draft
def draft_text(wt: Path) -> str:
    p = Path(wt) / DRAFT
    return p.read_text(errors="replace") if p.is_file() else ""


def draft_differs(wt: Path) -> bool:
    """True when a constitution draft is waiting for a person (it exists and is not what is in force)."""
    draft = draft_text(wt)
    current = Path(wt) / CONSTITUTION
    return bool(draft) and (not current.is_file() or current.read_text(errors="replace") != draft)


def draft_diff(wt: Path) -> list[str]:
    current = Path(wt) / CONSTITUTION
    old = current.read_text(errors="replace").splitlines() if current.is_file() else []
    return list(difflib.unified_diff(old, draft_text(wt).splitlines(), "constitution (in force)", "draft", lineterm=""))


def apply_draft(wt: Path) -> None:
    """Copy the approved draft into place. Called only from a human's approve command."""
    target = Path(wt) / CONSTITUTION
    target.parent.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    lines = (Path(wt) / DRAFT).read_text().splitlines()
    for i, line in enumerate(lines):
        if "**Ratified:**" in line or "**Last amended:**" in line:
            # A date still written as <YYYY-MM-DD> or TODO(...) becomes today: the day a person approved it.
            lines[i] = re.sub(r"(<YYYY-MM-DD>|TODO\([A-Z_]+\))", today, line)
            break
    stamped = "\n".join(lines) + "\n"
    (Path(wt) / DRAFT).write_text(stamped)   # keep draft and copy identical, so no amendment is left pending
    target.write_text(stamped)


# --------------------------------------------------------------------------- approval records
def approver(by: str | None, name: str | None, repo: Path) -> tuple[str, str]:
    """Who is approving: a GitHub login and a full name. Never a bot or agent account."""
    login = by or os.environ.get("SDD_APPROVER_GITHUB") or ""
    full = name or os.environ.get("SDD_APPROVER_NAME") or subprocess.run(
        ["git", "config", "user.name"], cwd=repo, capture_output=True, text=True).stdout.strip()
    if not login:
        raise Problem("this repository is governed: an approval needs your GitHub login.\n"
                      "  Pass --by <login> (and --name \"Full Name\"), or export SDD_APPROVER_GITHUB.")
    if BOT.search(login):
        raise Problem(f"'{login}' looks like a bot or agent account; a person must approve.")
    if not full:
        raise Problem("an approval needs your full name: pass --name or export SDD_APPROVER_NAME.")
    return login, full


def artifacts(gate: str, wt: Path, fd: Path | None) -> list[Path]:
    """The files an approval of this library gate is bound to."""
    wt = Path(wt)
    if gate == "G1":
        return [wt / CONSTITUTION]
    if fd is None:
        raise Problem("feature directory not found; nothing to bind the approval to")
    if gate == "G2":
        files = [fd / "spec.md"]
    elif gate == "G3":
        files = [p for p in sorted(fd.iterdir()) if p.is_file() and p.name.startswith(PLAN_PREFIXES)]
        files += sorted(p for p in (fd / "contracts").rglob("*") if p.is_file()) if (fd / "contracts").is_dir() else []
    elif gate == "G4":
        files = [fd / "tasks.md"]
    else:  # G5
        files = [fd / "tasks.md", wt / "governance/packs" / fd.name / "G5-pack.md"]
    found = [p for p in files if p.is_file()]
    if not found:
        raise Problem(f"{gate}: none of the files to approve exist yet")
    return found


def spec_changed_since_approval(wt: Path, fd: Path | None) -> bool:
    """True when spec.md is no longer the file the G2 approval is bound to."""
    if fd is None or not (fd / "spec.md").is_file():
        return False
    record = record_path(wt, "G2", fd.name)
    if not record.is_file():
        return False
    found = re.search(r'spec\.md\n\s+sha256: "([0-9a-f]{64})"', record.read_text())
    return bool(found) and found.group(1) != sha256(fd / "spec.md")


def stale_artifacts(wt: Path, gate: str, fd: Path | None) -> list[str]:
    """Files an approval record is bound to that have changed (or gone) since the approval."""
    record = record_path(wt, gate, fd.name if fd else None)
    if not record.is_file():
        return []
    stale = []
    for path, digest in re.findall(r'- path: (\S+)\n\s+sha256: "([0-9a-f]{64})"', record.read_text()):
        file = Path(wt) / path
        if not file.is_file() or sha256(file) != digest:
            stale.append(path)
    return stale


def rebind(wt: Path, gate: str, fd: Path | None, by: str | None, name: str | None, why: str) -> Path:
    """A person re-approves a gate for files that changed after it was approved."""
    login, full = approver(by, name, wt)
    return write_record(wt, gate, fd, login, full, None, why)


def spec_changes(approved_copy: Path, fd: Path) -> list[str]:
    """What changed in spec.md since it was approved: the agent's own list if it wrote one, then a diff
    against the copy kept at approval."""
    lines = []
    listed = fd / "checklists" / "spec-changes.md"
    if listed.is_file():
        lines += listed.read_text(errors="replace").splitlines()[:40] + [""]
    if approved_copy.is_file():
        diff = difflib.unified_diff(approved_copy.read_text(errors="replace").splitlines(),
                                    (fd / "spec.md").read_text(errors="replace").splitlines(),
                                    "spec.md (as approved)", "spec.md (now)", lineterm="")
        lines += ["```diff", *list(diff)[:120], "```"]
    return lines or ["(no record of the approved version was kept; read spec.md again before approving)"]


def task_changes(approved_copy: Path, fd: Path) -> list[str]:
    """What changed in tasks.md since it was approved, ignoring boxes that were only ticked."""
    if not approved_copy.is_file():
        return ["(no copy of the approved task list was kept; read tasks.md again before approving)"]
    untick = lambda text: re.sub(r"(?m)^(\s*[-*]\s*\[)[xX](\])", r"\1 \2", text).splitlines()
    diff = difflib.unified_diff(untick(approved_copy.read_text(errors="replace")),
                                untick((fd / "tasks.md").read_text(errors="replace")),
                                "tasks.md (as approved)", "tasks.md (now)", lineterm="")
    return ["Changes other than ticked boxes:", "```diff", *list(diff)[:120], "```"]


def record_path(wt: Path, gate: str, feature: str | None) -> Path:
    return Path(wt) / APPROVALS / ("project" if gate in ("G0", "G1") else feature or "") / f"{gate}.yaml"


def write_record(wt: Path, gate: str, fd: Path | None, login: str, full: str,
                 role: str | None = None, notes: str = "") -> Path:
    """Write the library's approval record for one gate and return its path."""
    wt = Path(wt)
    feature = None if gate == "G1" else (fd.name if fd else None)
    q = json.dumps  # a JSON string is also a valid double-quoted YAML string
    lines = [f"gate: {gate}", f"feature: {feature or 'project'}", "decision: approved",
             f"approver: {q(full)}", f"approver_github: {q(login)}", f"role: {role or ROLE[gate]}",
             f"date: {q(dt.date.today().isoformat())}", "conditions: []", "artifacts:"]
    for p in artifacts(gate, wt, fd):
        lines += [f"  - path: {p.relative_to(wt).as_posix()}", f"    sha256: {q(sha256(p))}"]
    lines += [f"notes: {q(notes or 'Recorded by sdd approve.')}"]
    out = record_path(wt, gate, feature)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    return out


def record_approval(sdd_gate: str, wt: Path, fd: Path | None, by: str | None, name: str | None,
                    role: str | None = None, notes: str = "") -> Path | None:
    """Called when a person approves an sdd gate. Returns the record written, if any."""
    login, full = approver(by, name, wt)
    if sdd_gate in ("constitution", "replan"):
        if not draft_differs(wt):
            if sdd_gate == "constitution" and not record_path(wt, "G1", None).is_file():
                raise Problem(f"no constitution draft at {DRAFT}; nothing to approve")
            return None  # replan with no proposed amendment: G1 stands as it is
        apply_draft(wt)
        return write_record(wt, "G1", None, login, full, role, notes)
    if sdd_gate not in LIBRARY_GATE:
        return None
    if sdd_gate == "pr":
        # Tasks may tell the implementer to update a plan document (a quickstart, the threat model). The code
        # pack listed every such file, so approving the code is also re-approving those documents.
        for earlier in ("G2", "G3", "G4"):   # G4: the task list changed by more than ticked boxes
            if stale_artifacts(wt, earlier, fd):
                write_record(wt, earlier, fd, login, full, None, "Updated during implementation; re-approved at the code gate.")
    if sdd_gate == "plan" and spec_changed_since_approval(wt, fd):
        # The checklist step refined the spec after G2. The plan pack showed the change, so approving the
        # plan gate is also the person re-approving the spec as it now stands.
        write_record(wt, "G2", fd, login, full, None, "Spec refined by the checklist step; re-approved at the plan gate.")
    if sdd_gate == "tasks":
        # Feedback at the tasks gate can tell the author to correct the spec or a plan document (record a
        # decision, fix a test strategy row). The tasks pack listed every such file, so approving the task
        # list is also re-approving them. Without this the implementer finds G2 or G3 stale and stops.
        for earlier in ("G2", "G3"):
            if stale_artifacts(wt, earlier, fd):
                write_record(wt, earlier, fd, login, full, None, "Changed while the task list was revised; re-approved at the tasks gate.")
    return write_record(wt, LIBRARY_GATE[sdd_gate], fd, login, full, role, notes)


# --------------------------------------------------------------------------- independent review
REVIEWED_GATES = ("constitution", "spec", "plan", "tasks", "pr")


def review_path(gate: str, wt: Path, fd: Path | None) -> Path | None:
    """Where the independent reviewer writes its findings for this gate (see prompts/independent-review.md)."""
    if gate == "constitution":
        return Path(wt) / "governance/packs/constitution/constitution-review.md"
    return fd / "reviews" / f"{gate}-review.md" if fd else None


def review_summary(gate: str, wt: Path, fd: Path | None) -> tuple[list[str], list[str]]:
    """(lines for the review pack, blocking checks) from the independent review of this gate."""
    if gate not in REVIEWED_GATES:
        return [], []
    path = review_path(gate, wt, fd)
    text = path.read_text(errors="replace") if path and path.is_file() else ""
    if not text:
        return (["## Independent review: MISSING", ""],
                ["the independent review is missing; nobody but the author has looked at this"])
    found = re.search(r"^Blocking findings:\s*(\d+)", text, re.M | re.I)
    blocking = []
    if not found:
        blocking.append("the independent review does not state its number of blocking findings")
    elif int(found.group(1)):
        blocking.append(f"the independent review raised {found.group(1)} blocking finding(s)")
    return [f"## Independent review (`{path.relative_to(wt)}`)", "", *text.splitlines()[:80], ""], blocking


def preflight_problem(repo: Path, env: dict) -> str:
    """Run the gate check exactly as an agent will (plain `python3` from its PATH). Empty when it works."""
    try:
        p = subprocess.run(["python3", "governance/scripts/check_gate.py", "--gate", "G0", "--gate", "G1"],
                           cwd=repo, env=env, capture_output=True, text=True)
    except OSError as e:
        return f"python3 could not be run: {e}"
    return "" if p.returncode == 0 else (p.stdout + p.stderr).strip()


def baseline_problem(repo: Path, python: str) -> str:
    """Empty when the baseline is approved (G0) and unchanged; otherwise what check_gate.py said."""
    p = subprocess.run([python, "governance/scripts/check_gate.py", "--gate", "G0", "--baseline"],
                       cwd=repo, capture_output=True, text=True)
    return "" if p.returncode == 0 else (p.stdout + p.stderr).strip()
