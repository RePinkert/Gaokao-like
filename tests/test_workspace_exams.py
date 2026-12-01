import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.builder import build_exam_html
from src.graders.rule_engine import run_node_grader
from src.schema import VALID_DIMENSIONS, load_exam, validate_exam_data
from src.workspace import (
    PROJECT_ROOT,
    list_exams,
    resolve_workspace,
    temp_dir,
)

ACTIVE = resolve_workspace(False)


def workspace_exams():
    if ACTIVE is None:
        return []
    return list_exams()


pytestmark = pytest.mark.skipif(
    not workspace_exams(),
    reason="no active exam workspace; run `python scripts/workspace.py init --adopt-samples`",
)


def _run_node_helper(exam_data, fn_name):
    grader_js = PROJECT_ROOT / "src" / "web" / "grader.js"
    payload = json.dumps({"graderPath": str(grader_js), "examData": exam_data}, ensure_ascii=False)
    script = (
        "const fs = require('fs');"
        "const input = JSON.parse(fs.readFileSync(0, 'utf8'));"
        "const g = require(input.graderPath);"
        f"process.stdout.write(JSON.stringify(g.{fn_name}(input.examData)));"
    )
    with temp_dir("ws-golden-") as tmp:
        proc = subprocess.run(
            ["node", "-e", script],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            cwd=str(tmp),
        )
    return json.loads(proc.stdout)


def kernel_report(part7):
    return {
        "mode": "lean4",
        "theoremName": part7["theoremName"],
        "passed": True,
        "compilerRan": True,
        "message": "Lean 4 kernel verification passed.",
        "checks": [{"name": "Lean 4 kernel typecheck", "passed": True, "detail": "Exit 0"}],
    }


def in_clean_room():
    return ACTIVE == PROJECT_ROOT


def test_active_workspace_keeps_exams_out_of_tracked_paths():
    if in_clean_room():
        assert (PROJECT_ROOT / "exams").is_dir()
        return
    assert ACTIVE == PROJECT_ROOT / ".workspace" or not ACTIVE.is_relative_to(PROJECT_ROOT)
    for exam in workspace_exams():
        assert PROJECT_ROOT / "exams" not in exam.parents
        assert exam.is_relative_to(ACTIVE)


def test_every_workspace_exam_passes_schema():
    assert workspace_exams()
    for ef in workspace_exams():
        data = load_exam(ef)
        assert data["meta"]["id"] == ef.stem, ef.name
        errors = validate_exam_data(data)
        assert errors == [], f"{ef.name} failed schema: {errors}"


def test_workspace_golden_pass_and_negative_fail():
    for ef in workspace_exams():
        data = load_exam(ef)
        p7 = data["parts"]["part7"]
        ext = kernel_report(p7) if p7["mode"] == "lean4" else None
        golden = _run_node_helper(data, "buildGoldenAnswers")
        rep_ok = run_node_grader(data, golden, {"elapsedSeconds": 120, "externalPart7": ext})
        assert rep_ok["summary"]["earned"] == rep_ok["summary"]["maxPoints"], ef.name
        assert rep_ok["weaknessMap"] == [], ef.name
        for dim in VALID_DIMENSIONS:
            assert rep_ok["dimensions"][dim]["accuracy"] == 100.0, (ef.name, dim)
            assert not math.isnan(rep_ok["dimensions"][dim]["accuracy"])

        wrong = _run_node_helper(data, "buildWrongAnswers")
        rep_bad = run_node_grader(data, wrong, {"elapsedSeconds": 60, "externalPart7": ext})
        assert rep_bad["summary"]["accuracy"] < 50.0, ef.name
        assert rep_bad["part7Detail"]["earned"] == 0, ef.name


def test_workspace_exams_build_to_html():
    with temp_dir("ws-build-") as tmp:
        for ef in workspace_exams():
            built = build_exam_html(ef, tmp / (ef.stem + ".html"))
            assert built.is_file()
            assert load_exam(ef)["meta"]["id"] in built.read_text(encoding="utf-8")


def test_workspace_part7_cli_round_trip():
    assert workspace_exams()
    for ef in workspace_exams():
        p7 = load_exam(ef)["parts"]["part7"]
        extra = ["--static-only"] if p7["mode"] == "lean4" else []
        with temp_dir("ws-cli-") as tmp:
            good = tmp / "good.txt"
            bad = tmp / "bad.txt"
            good.write_text(p7["referenceSolution"], encoding="utf-8")
            bad.write_text(p7["negativeSolution"], encoding="utf-8")
            ok = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "grade_part7.py"), str(ef), str(good)] + extra,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert ok.returncode == 0, ok.stdout + ok.stderr
            assert json.loads(ok.stdout)["passed"] is True
            ko = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "grade_part7.py"), str(ef), str(bad)] + extra,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert ko.returncode == 1
            assert json.loads(ko.stdout)["passed"] is False
