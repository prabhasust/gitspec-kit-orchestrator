#!/usr/bin/env python3
"""Set a product repository up to be built by `sdd` under the governed SDD library.

  python3 tools/setup_product_repo.py --target <product repo> --library <speckit-governed-sdd-library>
                                      [--specs <folder of specification .md files>] [--integration copilot]

What it does, in order (it never commits, pushes or approves anything):
  1. Installs the governed SDD library (governance/, hooks, CI templates, skills).
  2. Initialises Spec Kit in the repository, then adds the library's preset and gate extension.
  3. Copies the sdd driver: tools/sdd.py, tools/sdd_governed.py, workflows/, prompts/, agent.env.
     features.yml is copied only if the repository has none.
  4. With --specs: copies the latest version of each specification into governance/baseline/ and
     writes their SHA-256 values into a manifest for the product owner to review and approve (G0).

Standard library only. Safe to run again: existing files are kept unless the step says otherwise.
"""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DRIVER_FILES = ["tools/sdd.py", "tools/sdd_governed.py", "agent.env"]
DRIVER_FOLDERS = ["workflows", "prompts"]
IGNORE = ["# sdd driver: run state, worktrees and logs", ".sdd/worktrees/", ".sdd/logs/", ".sdd/state/", ".sdd/review/",
          ".sdd-verify/", ".specify/feature.json", ".specify/workflows/runs/"]
# Baseline file name in governance/baseline/ -> text that identifies the specification's file name.
BASELINE = {"functional-spec.md": "Functional_Specification", "nfr-spec.md": "Non_Functional_Specification",
            "integration-simulation-spec.md": "Integration_Simulation_Specification",
            "synthetic-data-spec.md": "Synthetic_Data_Specification"}


def run(cmd, cwd):
    print("  $ " + " ".join(str(c) for c in cmd))
    result = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"FAILED ({result.returncode}):\n{result.stdout}{result.stderr}")
    return result.stdout


def copy_driver(target):
    for rel in DRIVER_FILES:
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / rel, target / rel)          # the driver itself is always refreshed
    for folder in DRIVER_FOLDERS:
        shutil.copytree(HERE / folder, target / folder, dirs_exist_ok=True)
    if not (target / "features.yml").exists():
        shutil.copyfile(HERE / "features.yml", target / "features.yml")
        print("  features.yml copied: it is the SAMPLE backlog; replace it with your own")
    ignore = target / ".gitignore"
    text = ignore.read_text() if ignore.exists() else ""
    missing = [line for line in IGNORE if line not in text]
    if missing:
        ignore.write_text(text.rstrip("\n") + "\n\n" + "\n".join(missing) + "\n")


def latest_version(folder, marker):
    """The highest-numbered file whose name contains the marker, e.g. ..._v1_10.md beats ..._v1_9.md."""
    def version(path):
        return [int(n) for n in re.findall(r"\d+", path.stem.split("_v")[-1])]
    files = [p for p in folder.glob("*.md") if marker in p.name and "_v" in p.stem]
    return max(files, key=version) if files else None


def prepare_baseline(target, specs):
    baseline = target / "governance/baseline"
    baseline.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, marker in BASELINE.items():
        source = latest_version(specs, marker)
        if not source:
            print(f"  no specification matching '{marker}' in {specs}; row left out")
            continue
        shutil.copyfile(source, baseline / name)
        digest = hashlib.sha256((baseline / name).read_bytes()).hexdigest()
        version = "v" + source.stem.split("_v")[-1].replace("_", ".")
        rows.append(f"| {marker.replace('_', ' ')} | governance/baseline/{name} | {version} (from {source.name}) | <owner> | <date approved> | {digest} |")
    manifest = baseline / "BASELINE-MANIFEST.md"
    manifest.write_text(
        "# Baseline manifest\n\nApproved inputs every agent must use. Only the product owner edits this file.\n"
        "Prepared by `setup_product_repo.py`: the hashes are filled in, the owner and approval date are not.\n"
        "Add the business intent document as a row once it is in this folder as Markdown.\n\n"
        "| Input | Path | Version | Owner | Approved date | SHA-256 |\n|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")
    print(f"  {len(rows)} specification(s) copied; manifest written to {manifest.relative_to(target)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--target", required=True, type=Path, help="root of the product repository")
    ap.add_argument("--library", required=True, type=Path, help="folder of the governed SDD library")
    ap.add_argument("--specs", type=Path, help="folder holding the specification .md files, to prepare the baseline")
    ap.add_argument("--integration", default="copilot", help="Spec Kit agent integration (default: copilot)")
    a = ap.parse_args()
    target, library = a.target.resolve(), a.library.resolve()
    if not (target / ".git").exists():
        sys.exit(f"{target} is not a git repository")
    if not (library / "tools/install_into_repo.py").is_file():
        sys.exit(f"{library} is not the governed SDD library")
    if not shutil.which("specify"):
        sys.exit("the `specify` CLI (Spec Kit) is not installed")

    print("1. Governed SDD library")
    out = run([sys.executable, library / "tools/install_into_repo.py", "--target", target], cwd=target)
    print("  " + next((line for line in out.splitlines() if line.startswith("Copied")), "installed"))

    print("2. Spec Kit, the governed preset and the gate extension")
    if not (target / ".specify").is_dir():
        run(["specify", "init", "--here", "--integration", a.integration, "--force"], cwd=target)
    if not (target / ".specify/presets").is_dir() or not any((target / ".specify/presets").iterdir()):
        run(["specify", "preset", "add", "--dev", library / "C-speckit-preset-governed-sdd", "--priority", "5"], cwd=target)
    if not (target / ".specify/extensions").is_dir() or not any((target / ".specify/extensions").iterdir()):
        run(["specify", "extension", "add", "--dev", library / "H-enforcement-configs/speckit-extension-govgates"], cwd=target)

    print("3. The sdd driver")
    copy_driver(target)

    if a.specs:
        print("4. Baseline for gate G0")
        prepare_baseline(target, a.specs.resolve())

    print("""
Done. Nothing was committed. Still for a person to do, in this order:
  a. Review and commit what was installed.
  b. Fill every <...> placeholder (AGENTS.md, CODEOWNERS, governance/baseline/BASELINE-MANIFEST.md).
  c. Approve the baseline: write governance/approvals/project/G0.yaml (template F11) and commit it.
  d. uv run tools/sdd.py validate
  e. uv run tools/sdd.py constitution        # then approve with: sdd approve C-0 constitution --by <github login>
  f. uv run tools/sdd.py wave <first wave>   # pilot ONE feature with the real agent before scaling up
""")


if __name__ == "__main__":
    main()
