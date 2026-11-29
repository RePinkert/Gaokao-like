import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.graders.lean4 import (
    check_lean_static,
    grade_lean4_submission,
    strip_lean_comments,
)
from src.graders.rule_engine import run_node_grader
from src.schema import load_exam
from src.workspace import PROJECT_ROOT, temp_dir

SAMPLES = PROJECT_ROOT / "samples"


def sample(mode=None, name=None):
    for ef in sorted(SAMPLES.glob("*.json")):
        data = load_exam(ef)
        if name is not None and ef.stem != name:
            continue
        if mode is not None and data["parts"]["part7"]["mode"] != mode:
            continue
        return ef
    raise AssertionError(f"no sample with mode={mode} name={name}")


def lean_sample():
    return sample(mode="lean4")


def cli_cases():
    cases = []
    for ef in sorted(SAMPLES.glob("*.json")):
        mode = load_exam(ef)["parts"]["part7"]["mode"]
        cases.append((ef, ["--static-only"] if mode == "lean4" else []))
    return cases


def test_lean4_strip_comments_handles_line_and_nested_block():
    code = "theorem t : True := by -- sorry\n /- outer /- inner sorry -/ admit -/ trivial"
    cleaned = strip_lean_comments(code)
    assert "sorry" not in cleaned
    assert "admit" not in cleaned
    assert "trivial" in cleaned


def test_lean4_anti_cheat_rejects_sorry_admit_axiom_and_wrong_signature():
    p7 = load_exam(lean_sample())["parts"]["part7"]

    ok_res = grade_lean4_submission(p7, p7["referenceSolution"], run_compiler=False)
    assert ok_res["passed"] is True
    assert ok_res["compilerRan"] is False

    for bad_code in (
        p7["signature"] + "\n  by sorry",
        p7["signature"] + "\n  by admit",
        "axiom cheat : False\n" + p7["referenceSolution"],
        p7["signature"] + "\n",
    ):
        res = grade_lean4_submission(p7, bad_code, run_compiler=False)
        assert res["passed"] is False, f"Should reject: {bad_code}"

    commented = "-- sorry is only in a comment\n" + p7["referenceSolution"]
    checks = check_lean_static(p7, commented)
    assert all(c["passed"] for c in checks)


def test_lean4_external_report_integration():
    exam = load_exam(lean_sample())
    p7 = exam["parts"]["part7"]
    answers = {"part7": {"code": p7["referenceSolution"], "quickChecks": {}}}
    verified = {
        "mode": "lean4",
        "theoremName": p7["theoremName"],
        "passed": True,
        "compilerRan": True,
        "message": "Lean 4 kernel verification passed.",
        "checks": [{"name": "Lean 4 kernel typecheck", "passed": True, "detail": "Exit 0"}],
    }

    rep_ok = run_node_grader(exam, answers, {"externalPart7": verified})
    assert rep_ok["part7Detail"]["passed"] is True
    assert rep_ok["part7Detail"]["earned"] == p7["points"]

    rep_static = run_node_grader(exam, answers, {"externalPart7": dict(verified, compilerRan=False)})
    assert rep_static["part7Detail"]["earned"] == 0
    assert rep_static["part7Detail"]["passed"] is False

    rep_pending = run_node_grader(exam, answers, {})
    assert rep_pending["part7Detail"]["pending"] is True
    assert rep_pending["part7Detail"]["earned"] == 0

    negative = {"part7": {"code": p7["negativeSolution"], "quickChecks": {}}}
    rep_neg = run_node_grader(exam, negative, {})
    assert rep_neg["part7Detail"]["earned"] == 0
    assert rep_neg["part7Detail"]["pending"] is False

    rep_fail = run_node_grader(exam, answers, {"externalPart7": dict(verified, passed=False)})
    assert rep_fail["part7Detail"]["earned"] == 0


def test_part7_cli_script_pass_and_fail():
    for exam_path, extra in cli_cases():
        p7 = load_exam(exam_path)["parts"]["part7"]
        with temp_dir("part7-cli-") as tmp:
            good_file = tmp / "good.txt"
            bad_file = tmp / "bad.txt"
            good_file.write_text(p7["referenceSolution"], encoding="utf-8")
            bad_file.write_text(p7["negativeSolution"], encoding="utf-8")
            proc_good = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "grade_part7.py"), str(exam_path), str(good_file)] + extra,
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(tmp),
                check=False,
            )
            assert proc_good.returncode == 0, proc_good.stdout + proc_good.stderr
            assert json.loads(proc_good.stdout)["passed"] is True

            proc_bad = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "grade_part7.py"), str(exam_path), str(bad_file)] + extra,
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(tmp),
                check=False,
            )
            assert proc_bad.returncode == 1
            assert json.loads(proc_bad.stdout)["passed"] is False


def test_grade_part7_leaves_no_submission_behind():
    p7 = load_exam(lean_sample())["parts"]["part7"]
    public_artifacts = PROJECT_ROOT / "artifacts"
    before = sorted(x.name for x in public_artifacts.glob("*")) if public_artifacts.is_dir() else []
    res = grade_lean4_submission(p7, p7["referenceSolution"], run_compiler=False)
    after = sorted(x.name for x in public_artifacts.glob("*")) if public_artifacts.is_dir() else []
    assert res["passed"] is True
    assert before == after


def test_submitting_the_untouched_starter_never_banks_static_bonus():
    p7 = load_exam(lean_sample())["parts"]["part7"]
    detail = grade_lean4_submission(p7, p7["starterCode"], run_compiler=False)
    assert detail["passed"] is False
    assert any(not c["passed"] for c in detail["checks"])
    for ef in sorted(SAMPLES.glob("*.json")):
        data = load_exam(ef)
        tmp7 = data["parts"]["part7"]
        if tmp7["mode"] != "lean4":
            continue
        starter = tmp7["starterCode"]
        assert "sorry" in starter, "this regression needs a starter that is an unmodified sorry"
        report = run_node_grader(data, {"part7": {"code": starter, "quickChecks": {}}})
        item = next(it for it in report["items"] if it["part"] == "part7")
        assert item["earned"] == 0, ef.name
        assert item["pending"] is False, ef.name


def test_lean_compiler_warning_and_cleanup_with_a_stub(tmp_path):
    p7 = load_exam(lean_sample())["parts"]["part7"]
    stub = tmp_path / "lean_stub.py"
    stub.write_text("import sys\nprint(\"error: declaration uses 'sorry'\")\nsys.exit(0)\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    if sys.platform == "win32":
        launcher = tmp_path / "lean.cmd"
        launcher.write_text(f'@"{sys.executable}" "{stub}" %*\r\n', encoding="utf-8")
    else:
        launcher = tmp_path / "lean"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n', encoding="utf-8", newline="\n")
        launcher.chmod(0o755)
    res = grade_lean4_submission(p7, p7["referenceSolution"], lean_bin=str(launcher), work_dir=work, timeout=30)
    if res["compilerRan"]:
        assert res["passed"] is False
        kernel = [c for c in res["checks"] if c["name"].startswith("Lean 4 kernel")]
        assert kernel and "sorry" in kernel[0]["detail"]
    assert list(work.glob("*.lean")) == []
