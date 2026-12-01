import json
import os
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ENV = "GAOKAO_WORKSPACE"
TEST_SCRATCH_ENV = "GAOKAO_TEST_SCRATCH"
DEFAULT_WORKSPACE = PROJECT_ROOT / ".workspace"
LEGACY_WORKSPACE = PROJECT_ROOT.parent / (PROJECT_ROOT.name + "-workspace")
DEFAULT_SAMPLES = PROJECT_ROOT / "samples"
MARKER = ".gaokao-workspace.json"
ISOLATED_DIRS = ("exams", "artifacts", "submissions")
REPO_MARKER = PROJECT_ROOT / MARKER

MIRRORED = {
    "README.md": "file",
    "AGENTS.md": "file",
    "samples": "dir",
    "scripts": "dir",
    "src": "dir",
    "tests": "dir",
    "hooks": "dir",
    ".gitattributes": "file",
}


class WorkspaceError(Exception):
    pass


def _is_marked(root):
    marker = root / MARKER
    if not marker.is_file():
        return False
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("kind") == "gaokao-workspace"


def has_local_exams(root):
    exams = root / "exams"
    return _is_marked(root) and exams.is_dir() and any(exams.glob("*.json"))


def in_repository_copy():
    return REPO_MARKER.is_file()


def workspace_roots():
    roots = []
    candidates = [os.environ.get(WORKSPACE_ENV), DEFAULT_WORKSPACE, LEGACY_WORKSPACE]
    if in_repository_copy():
        candidates.append(PROJECT_ROOT)
    for cand in candidates:
        if not cand:
            continue
        resolved = Path(cand).expanduser().resolve()
        if resolved not in roots:
            roots.append(resolved)
    return roots


def resolve_workspace(required=True):
    for root in workspace_roots():
        if _is_marked(root):
            return root
    if required:
        raise WorkspaceError(
            "no private exam workspace found; run `python scripts/workspace.py init` "
            "(default: " + str(DEFAULT_WORKSPACE) + ") or point " + WORKSPACE_ENV + " at one"
        )
    return None


def exams_dir():
    return resolve_workspace(True) / "exams"

def _ensure(name):
    out = resolve_workspace(True) / name
    out.mkdir(parents=True, exist_ok=True)
    return out


def artifacts_dir():
    return _ensure("artifacts")


def submissions_dir():
    return _ensure("submissions")


def list_exams():
    root = resolve_workspace(False)
    if root is None:
        return []
    return sorted((root / "exams").glob("*.json"))


def resolve_exam_path(value):
    raw = Path(value).expanduser()
    if raw.is_file():
        return raw.resolve()
    root = resolve_workspace(True)
    for cand in (root / raw, root / "exams" / raw, root / "exams" / raw.with_suffix(".json")):
        if cand.is_file():
            return cand.resolve()
    raise WorkspaceError("exam not found: " + str(value))


def workspace_status():
    report = {"env": WORKSPACE_ENV, "envSet": os.environ.get(WORKSPACE_ENV), "candidates": []}
    for root in workspace_roots():
        folder = root / "exams"
        exams = sorted(folder.glob("*.json")) if folder.is_dir() else []
        report["candidates"].append(
            {
                "root": str(root),
                "marked": _is_marked(root),
                "examCount": len(exams),
                "exams": [p.name for p in exams],
            }
        )
    active = resolve_workspace(False)
    report["active"] = None if active is None else str(active)
    return report


@contextmanager
def temp_dir(prefix="run-"):
    if TEST_SCRATCH_ENV in os.environ:
        base = Path(os.environ[TEST_SCRATCH_ENV])
    elif _is_marked(DEFAULT_WORKSPACE):
        base = artifacts_dir() / ".tmp"
    else:
        base = Path(tempfile.gettempdir()) / "gaokao-like-tmp"
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=prefix, dir=str(base)))
    try:
        yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def seed_source():
    if DEFAULT_SAMPLES.is_dir() and any(DEFAULT_SAMPLES.glob("*.json")):
        return DEFAULT_SAMPLES
    return None


def _copy_entry(src, dst):
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for item in sorted(src.iterdir()):
            if item.name in {"__pycache__", ".pytest_cache"} or item.suffix == ".pyc":
                continue
            _copy_entry(item, dst / item.name)
        return
    if dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _detach(path):
    if not path.exists():
        return None
    moved = path.with_name(".detached-" + path.name + "-" + uuid.uuid4().hex[:8])
    try:
        path.rename(moved)
    except OSError:
        return None
    return moved


def _clean_project_branch():
    branch = "clean-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    git = ["git", "-C", str(PROJECT_ROOT)]
    if subprocess.run(git + ["rev-parse", "--is-inside-work-tree"], capture_output=True, check=False).returncode != 0:
        return None
    if subprocess.run(git + ["show-ref", "--verify", "--quiet", "refs/heads/" + branch], capture_output=True, check=False).returncode == 0:
        return None
    if subprocess.run(git + ["checkout", "-b", branch], capture_output=True, check=False).returncode != 0:
        return None
    return branch


def _guard_target(root):
    if root == DEFAULT_WORKSPACE:
        return
    if root == PROJECT_ROOT or root.is_relative_to(PROJECT_ROOT):
        raise WorkspaceError(
            "workspace must be " + str(DEFAULT_WORKSPACE) + " or a directory outside the repository tree: " + str(root)
        )


def root_marker():
    return json.loads((PROJECT_ROOT / MARKER).read_text(encoding="utf-8"))


def refresh_workspace(root):
    root = Path(root).resolve()
    _guard_target(root)
    if not _is_marked(root):
        raise WorkspaceError("not a gaokao workspace: " + str(root))
    stats = {"updated": [], "unchanged": [], "preserved": [], "skipped": []}
    for rel in MIRRORED:
        src = PROJECT_ROOT / rel
        dst = root / rel
        if not src.exists():
            stats["skipped"].append(rel)
            continue
        if src.is_dir():
            for item in sorted(src.rglob("*")):
                if item.is_dir() or item.name in {"__pycache__"} or item.suffix == ".pyc":
                    continue
                target = dst / item.relative_to(src)
                fresh = item.read_bytes()
                if target.is_file() and target.read_bytes() == fresh:
                    stats["unchanged"].append(target.relative_to(root).as_posix())
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(fresh)
                stats["updated"].append(target.relative_to(root).as_posix())
            continue
        fresh = src.read_bytes()
        if dst.is_file() and dst.read_bytes() == fresh:
            stats["unchanged"].append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(fresh)
        stats["updated"].append(rel)
    for name in ISOLATED_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
        stats["preserved"].append(name)
    marker = json.loads((root / MARKER).read_text(encoding="utf-8"))
    marker["updatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    marker["mirrored"] = sorted(MIRRORED)
    (root / MARKER).write_text(json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return stats


def init_workspace(target=None, adopt=False, branch=False):
    root = Path(target or os.environ.get(WORKSPACE_ENV) or DEFAULT_WORKSPACE).expanduser().resolve()
    _guard_target(root)
    if _is_marked(root):
        raise WorkspaceError(
            "workspace already initialized at " + str(root) + "; use `refresh` to resync source"
        )
    detached = {"exams": _detach(root / "exams"), "git": _detach(root / ".git")}
    root.mkdir(parents=True, exist_ok=True)
    for rel in MIRRORED:
        src = PROJECT_ROOT / rel
        if src.exists():
            _copy_entry(src, root / rel)
    if adopt:
        source = seed_source()
        if source is None:
            raise WorkspaceError("no sample exams in " + str(DEFAULT_SAMPLES) + "; drop --adopt-samples")
        _copy_entry(source, root / "exams")
    for rel in ISOLATED_DIRS:
        (root / rel).mkdir(parents=True, exist_ok=True)
    (root / ".gitignore").write_text(
        "artifacts/\nsubmissions/\n__pycache__/\n*.pyc\n.pytest_cache/\n.tools/\n",
        encoding="utf-8",
        newline="\n",
    )
    branches = {"project": _clean_project_branch() if branch else None}
    marker = {
        "kind": "gaokao-workspace",
        "version": 1,
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "adoptedSamples": bool(adopt),
        "branches": branches,
        "detached": {k: (None if v is None else str(v)) for k, v in detached.items()},
        "mirrored": sorted(MIRRORED),
    }
    (root / MARKER).write_text(json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return root, marker
