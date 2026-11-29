import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import workspace


def test_repository_tree_is_outside_every_workspace():
    active = workspace.resolve_workspace(False)
    if active is None:
        return
    if not workspace.in_repository_copy():
        assert not active.is_relative_to(workspace.PROJECT_ROOT)
        return
    assert active.is_relative_to(workspace.PROJECT_ROOT)


def test_fresh_workspace_get_sources_but_no_user_exams():
    with workspace.temp_dir("iso-") as tmp:
        root = tmp / "ws"
        _, marker = workspace.init_workspace(root, adopt=False, branch=False)
        assert marker["adoptedSamples"] is False
        assert (root / "exams").is_dir()
        assert list((root / "exams").glob("*.json")) == []
        for rel in ("src", "tests", "scripts", "hooks"):
            assert (root / rel).is_dir()
        assert (root / "src" / "workspace.py").is_file()


def test_adopting_samples_copies_them_and_keeps_them_out_of_the_repo():
    with workspace.temp_dir("iso-") as tmp:
        root = tmp / "ws"
        _, marker = workspace.init_workspace(root, adopt=True, branch=False)
        assert marker["adoptedSamples"] is True
        source = workspace.seed_source()
        for public in source.glob("*.json"):
            copy = root / "exams" / public.name
            assert copy.is_file()
            assert copy.read_text(encoding="utf-8") == public.read_text(encoding="utf-8")


def test_workspace_marker_round_trip_and_idempotence():
    with workspace.temp_dir("iso-") as tmp:
        root = tmp / "ws"
        workspace.init_workspace(root, adopt=True, branch=False)
        assert workspace._is_marked(root)
        exam = next((root / "exams").glob("*.json"))
        before = exam.read_bytes()
        with pytest.raises(workspace.WorkspaceError):
            workspace.init_workspace(root, adopt=False, branch=False)
        assert exam.read_bytes() == before
        assert not list(root.glob(".detached-*"))


def test_environment_never_redirects_an_explicit_init_path():
    with workspace.temp_dir("iso-") as tmp:
        live = tmp / "live"
        workspace.init_workspace(live, adopt=True, branch=False)
        previous = os.environ.get(workspace.WORKSPACE_ENV)
        os.environ[workspace.WORKSPACE_ENV] = str(live)
        try:
            fresh = tmp / "fresh"
            root, _ = workspace.init_workspace(str(fresh), adopt=False, branch=False)
            assert root == fresh.resolve()
            assert (fresh / workspace.MARKER).is_file()
        finally:
            if previous is None:
                del os.environ[workspace.WORKSPACE_ENV]
            else:
                os.environ[workspace.WORKSPACE_ENV] = previous


def test_marked_but_empty_workspace_is_usable_and_init_refuses():
    with workspace.temp_dir("iso-") as tmp:
        root = tmp / "empty"
        (root / "exams").mkdir(parents=True)
        (root / workspace.MARKER).write_text(json.dumps({"kind": "gaokao-workspace"}), encoding="utf-8")
        assert workspace._is_marked(root) is True
        assert workspace.has_local_exams(root) is False
        previous = os.environ.get(workspace.WORKSPACE_ENV)
        os.environ[workspace.WORKSPACE_ENV] = str(root)
        try:
            assert workspace.resolve_workspace(True) == root
            assert workspace.exams_dir() == root / "exams"
            assert str(workspace.artifacts_dir()).startswith(str(root))
            assert workspace.list_exams() == []
            stats = workspace.refresh_workspace(root)
            assert "exams" in stats["preserved"]
            with pytest.raises(workspace.WorkspaceError):
                workspace.init_workspace(root, adopt=True, branch=False)
            note = (root / "exams" / "draft.md")
            note.write_text("my notes", encoding="utf-8")
            assert note.read_text(encoding="utf-8") == "my notes"
        finally:
            if previous is None:
                del os.environ[workspace.WORKSPACE_ENV]
            else:
                os.environ[workspace.WORKSPACE_ENV] = previous


def test_default_workspace_lives_outside_the_repository():
    assert not workspace.DEFAULT_WORKSPACE.is_relative_to(workspace.PROJECT_ROOT)
    assert workspace.DEFAULT_WORKSPACE.name.endswith("-workspace")


def test_temp_dir_works_without_any_workspace():
    saved = {k: os.environ.pop(k) for k in (workspace.WORKSPACE_ENV, workspace.TEST_SCRATCH_ENV) if k in os.environ}
    try:
        with workspace.temp_dir("bare-") as tmp:
            assert tmp.is_dir()
            (tmp / "x.txt").write_text("ok", encoding="utf-8")
    finally:
        os.environ.update(saved)


def test_resolution_prefers_gaokao_workspace_env():
    with workspace.temp_dir("iso-") as tmp:
        first = tmp / "first"
        second = tmp / "second"
        workspace.init_workspace(first, adopt=True, branch=False)
        workspace.init_workspace(second, adopt=True, branch=False)
        previous = os.environ.get(workspace.WORKSPACE_ENV)
        os.environ[workspace.WORKSPACE_ENV] = str(second)
        try:
            assert workspace.resolve_workspace(True) == second
            assert str(workspace.artifacts_dir()).startswith(str(second))
            assert str(workspace.submissions_dir()).startswith(str(second))
        finally:
            if previous is None:
                del os.environ[workspace.WORKSPACE_ENV]
            else:
                os.environ[workspace.WORKSPACE_ENV] = previous


def test_leak_guard_flags_private_material(tmp_path):
    holder = tmp_path / "holder"
    (holder / "scripts").mkdir(parents=True)
    (holder / "src").mkdir(parents=True)
    shutil.copy2(workspace.PROJECT_ROOT / "scripts" / "workspace.py", holder / "scripts" / "workspace.py")
    shutil.copy2(workspace.PROJECT_ROOT / "src" / "workspace.py", holder / "src" / "workspace.py")
    (holder / "src" / "__init__.py").write_text("", encoding="utf-8")
    script = holder / "scripts" / "workspace.py"
    repo = holder
    run = lambda *args: subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, cwd=str(repo), check=False
    )
    subprocess.run(["git", "init", "-q"], cwd=str(repo), capture_output=True, check=False)
    proc = run("leak-guard")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (repo / "exams").mkdir()
    (repo / "exams" / "private.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "add", "exams/private.json"], cwd=str(repo), capture_output=True, check=False)
    proc = run("leak-guard")
    assert proc.returncode == 1
    assert "exams/private.json" in proc.stdout
    subprocess.run(["git", "rm", "-q", "--cached", "exams/private.json"], cwd=str(repo), capture_output=True, check=False)
    proc = run("leak-guard")
    assert proc.returncode == 0


def test_status_reports_every_candidate_and_the_active_root():
    status = workspace.workspace_status()
    assert status["candidates"]
    roots = {c["root"] for c in status["candidates"]}
    assert str(workspace.DEFAULT_WORKSPACE) in roots
    if workspace.in_repository_copy():
        assert str(workspace.PROJECT_ROOT) in roots
    if status["active"]:
        match = [c for c in status["candidates"] if c["root"] == status["active"]]
        assert match and match[0]["marked"] is True


def test_refresh_resyncs_source_but_never_touches_exams():
    with workspace.temp_dir("iso-") as tmp:
        root = tmp / "ws"
        workspace.init_workspace(root, adopt=True, branch=False)
        exam = next((root / "exams").glob("*.json"))
        original = exam.read_bytes()
        stale = root / "src" / "schema.py"
        stale.write_text("stale copy\n", encoding="utf-8")
        stats = workspace.refresh_workspace(root)
        assert "src/schema.py" in stats["updated"]
        assert stale.read_bytes() == (workspace.PROJECT_ROOT / "src" / "schema.py").read_bytes()
        assert exam.read_bytes() == original
        assert set(stats["preserved"]) == set(workspace.ISOLATED_DIRS)
        assert workspace.refresh_workspace(root)["updated"] == []
