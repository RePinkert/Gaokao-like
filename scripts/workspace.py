import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.workspace import (
    DEFAULT_SAMPLES,
    DEFAULT_WORKSPACE,
    MARKER,
    MIRRORED,
    WORKSPACE_ENV,
    WorkspaceError,
    init_workspace,
    refresh_workspace,
    resolve_workspace,
    workspace_status,
)

PRIVATE_PARTS = {"exams", "artifacts", "submissions", MARKER}


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def tracked_files(repo):
    proc = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=False)
    if proc.returncode != 0:
        return None
    return [n for n in proc.stdout.decode("utf-8", "replace").split("\0") if n]


def workspace_ignored(repo=ROOT):
    root = Path(repo)
    if not (root / ".workspace").exists():
        return True
    proc = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-q", ".workspace"],
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0


def leak_guard(repo=ROOT):
    files = tracked_files(repo)
    if files is None:
        print("LEAK-GUARD SKIPPED: " + str(repo) + " is not a git repository")
        return 0
    leaks = [f for f in files if PRIVATE_PARTS.intersection(Path(f).parts)]
    if leaks:
        print("LEAK-GUARD FAILED: private material would be published with this repository:")
        for f in leaks:
            print("  " + f)
        print()
        print("Run `git rm --cached <path>`, then keep that file inside .workspace/.")
        return 1
    if not workspace_ignored(repo):
        print("LEAK-GUARD FAILED: .workspace is not gitignored, so `git add -A` could publish the exams")
        print()
        print("Add `.workspace/` to .gitignore before creating the workspace.")
        return 1
    print(f"LEAK-GUARD OK: {len(files)} tracked file(s), 0 private exams")
    return 0


def check_layout():
    missing = [rel for rel in MIRRORED if not (ROOT / rel).exists()]
    if missing:
        raise WorkspaceError("this checkout is incomplete, refusing to create a broken workspace; missing: " + ", ".join(missing))


def build_parser():
    parser = argparse.ArgumentParser(prog="workspace.py", description="Manage the private, isolated exam workspace.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create the private workspace at .workspace/ (gitignored)")
    p_init.add_argument(
        "--path",
        default=None,
        help="workspace root (default: $" + WORKSPACE_ENV + " or " + str(DEFAULT_WORKSPACE) + ")",
    )
    p_init.add_argument("--adopt-samples", action="store_true", help="copy the three sample exams across the firewall")
    p_init.add_argument("--branch", action="store_true", help="also cut a clean-* branch in the project repo")

    sub.add_parser("status", help="show which workspace is active")
    sub.add_parser("path", help="print the active workspace root")
    sub.add_parser("layout", help="list the files the project mirrors into its workspace")
    p_refresh = sub.add_parser("refresh", help="sync updated source from this repo into the workspace")
    p_refresh.add_argument("--path", default=None)
    p_guard = sub.add_parser("leak-guard", help="fail if the exams are tracked or .workspace is not gitignored")
    p_guard.add_argument("--repo", default=str(ROOT))
    return parser


def main(argv):
    args = build_parser().parse_args(argv[1:])
    try:
        if args.command == "init":
            check_layout()
            if args.adopt_samples and not any(DEFAULT_SAMPLES.glob("*.json")):
                raise WorkspaceError("no sample exams in " + str(DEFAULT_SAMPLES) + "; drop --adopt-samples")
            root, marker = init_workspace(args.path, adopt=args.adopt_samples, branch=args.branch)
            emit(
                {
                    "workspace": str(root),
                    "createdAt": marker["createdAt"],
                    "adoptedSamples": marker["adoptedSamples"],
                    "branches": marker["branches"],
                    "next": [
                        "set GAOKAO_WORKSPACE=" + str(root),
                        "put exams/<id>.json inside the workspace",
                        "python scripts/build_exam.py",
                    ],
                }
            )
            return 0
        if args.command == "status":
            status = workspace_status()
            status["initialized"] = status["active"] is not None
            if status["active"] and not any(c["examCount"] for c in status["candidates"] if c["root"] == status["active"]):
                status["note"] = "workspace is initialized but has no exams yet; add exams/<id>.json"
            emit(status)
            return 0
        if args.command == "path":
            active = resolve_workspace(False)
            if active is None:
                raise WorkspaceError("no active workspace; run `python scripts/workspace.py init`")
            print(str(active))
            return 0
        if args.command == "layout":
            emit({"project": str(ROOT), "mirrored": sorted(MIRRORED)})
            return 0
        if args.command == "refresh":
            check_layout()
            target = Path(args.path).expanduser().resolve() if args.path else resolve_workspace(True)
            emit({"workspace": str(target), **refresh_workspace(target)})
            return 0
        if args.command == "leak-guard":
            return leak_guard(args.repo)
    except WorkspaceError as exc:
        print("workspace error: " + str(exc), file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
