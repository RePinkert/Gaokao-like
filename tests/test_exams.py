import copy
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.builder import _safe_json_for_script, build_exam_html
from src.graders.rule_engine import run_node_grader
from src.schema import VALID_DIMENSIONS, load_exam, validate_exam_data
from src.workspace import PROJECT_ROOT, temp_dir

SAMPLES = sorted((PROJECT_ROOT / "samples").glob("*.json"))


def sample(domain=None, mode=None):
    for ef in SAMPLES:
        data = load_exam(ef)
        if domain is not None and data["meta"]["domain"] != domain:
            continue
        if mode is not None and data["parts"]["part7"]["mode"] != mode:
            continue
        return ef
    raise AssertionError(f"no sample with domain={domain} mode={mode} in {PROJECT_ROOT / 'samples'}")


def _run_node_helper(exam_data, fn_name):
    grader_js = PROJECT_ROOT / "src" / "web" / "grader.js"
    payload = json.dumps({"graderPath": str(grader_js), "examData": exam_data}, ensure_ascii=False)
    script = (
        "const fs = require('fs');"
        "const input = JSON.parse(fs.readFileSync(0, 'utf8'));"
        "const g = require(input.graderPath);"
        f"process.stdout.write(JSON.stringify(g.{fn_name}(input.examData)));"
    )
    with temp_dir("golden-") as tmp:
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


def kernel_report(part7, passed=True):
    return {
        "mode": "lean4",
        "theoremName": part7["theoremName"],
        "passed": passed,
        "compilerRan": True,
        "message": "Lean 4 kernel verification passed." if passed else "type mismatch",
        "checks": [{"name": "Lean 4 kernel typecheck", "passed": passed, "detail": "Exit 0"}],
    }


def external_for(part7):
    return kernel_report(part7) if part7["mode"] == "lean4" else None


def test_sample_pack_is_complete():
    assert {load_exam(ef)["meta"]["domain"] for ef in SAMPLES} >= {
        "natural-language",
        "programming",
        "mathematics",
    }
    assert {load_exam(ef)["parts"]["part7"]["mode"] for ef in SAMPLES} == {"js-unit", "lean4", "nl-rules"}


def test_all_samples_pass_schema_validation():
    assert len(SAMPLES) >= 3
    for ef in SAMPLES:
        data = load_exam(ef)
        assert data["meta"]["id"] == ef.stem, ef.name
        errors = validate_exam_data(data)
        assert errors == [], f"{ef.name} failed schema: {errors}"


def test_invalid_exam_is_rejected():
    data = copy.deepcopy(load_exam(sample(mode="lean4")))
    data["parts"]["part3"]["options"] = data["parts"]["part3"]["options"][:6]
    data["parts"]["part1"]["pairs"][0]["dimension"] = "invalid-dim"
    errors = validate_exam_data(data)
    assert any("part3.options" in e for e in errors)
    assert any("invalid dimension" in e for e in errors)


def test_js_syntax_check():
    for js_file in (ROOT / "src" / "web" / "grader.js", ROOT / "src" / "web" / "ui.js"):
        proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr


def test_golden_pass_and_negative_fail_for_all_samples():
    for ef in SAMPLES:
        data = load_exam(ef)
        golden = _run_node_helper(data, "buildGoldenAnswers")
        ext = external_for(data["parts"]["part7"])
        rep_ok = run_node_grader(data, golden, {"elapsedSeconds": 120, "externalPart7": ext})
        assert rep_ok["summary"]["earned"] == rep_ok["summary"]["maxPoints"], ef.name
        assert rep_ok["summary"]["accuracy"] == 100.0, ef.name
        assert rep_ok["weaknessMap"] == [], ef.name
        assert all(it["correct"] for it in rep_ok["items"]), ef.name
        for dim in VALID_DIMENSIONS:
            d = rep_ok["dimensions"][dim]
            assert not math.isnan(d["accuracy"])
            assert d["accuracy"] == 100.0
            assert d["itemCount"] > 0

        if ext is not None:
            staged = run_node_grader(data, golden, {"elapsedSeconds": 120})
            p7_item = next(it for it in staged["items"] if it["part"] == "part7")
            assert p7_item["pending"] is True, ef.name
            assert p7_item["earned"] == 0, ef.name

        wrong = _run_node_helper(data, "buildWrongAnswers")
        rep_bad = run_node_grader(data, wrong, {"elapsedSeconds": 60, "externalPart7": ext})
        assert rep_bad["summary"]["accuracy"] < 50.0, ef.name
        assert rep_bad["part7Detail"]["earned"] == 0, ef.name
        assert rep_bad["part7Detail"]["passed"] is False, ef.name
        assert len(rep_bad["weaknessMap"]) > 0, ef.name
        for it in rep_bad["items"]:
            if it["part"] != "part7":
                assert it["correct"] is False, f"{ef.name} {it['id']} unexpectedly passed"


def test_receptive_productive_gap_pattern():
    data = load_exam(sample(domain="natural-language"))
    golden = _run_node_helper(data, "buildGoldenAnswers")
    wrong = _run_node_helper(data, "buildWrongAnswers")
    mixed = copy.deepcopy(golden)
    mixed["part5"] = wrong["part5"]
    mixed["part7"] = wrong["part7"]
    rep = run_node_grader(data, mixed, {"elapsedSeconds": 300})
    assert any("Receptive-productive gap" in p for p in rep["patterns"])


def test_build_exam_html_self_contained():
    with temp_dir("build-") as tmp:
        for ef in SAMPLES:
            built = build_exam_html(ef, tmp / (ef.stem + ".html"))
            assert built.is_file()
            content = built.read_text(encoding="utf-8")
            assert "window.__EXAM_DATA__" in content
            assert "GaokaoGrader" in content
            assert load_exam(ef)["meta"]["id"] in content


def script_blocks(html):
    blocks = []
    cursor = 0
    lower = html.lower()
    while True:
        start = lower.find("<script", cursor)
        if start < 0:
            break
        open_end = lower.find(">", start)
        close = lower.find("</script>", open_end)
        if close < 0:
            break
        blocks.append((html[start:open_end + 1], html[open_end + 1 : close]))
        cursor = close + len("</script>")
    return blocks


def assert_scripts_parse(html, where):
    blocks = script_blocks(html)
    assert blocks
    with temp_dir("parse-") as tmp:
        for idx, (tag, body) in enumerate(blocks):
            if 'type="text/plain"' in tag or ("type='text/plain'" in tag):
                continue
            target = tmp / f"block{idx}.js"
            prefix = ""
            if "gaokao-grader-source" in tag:
                target = tmp / f"block{idx}.cjs"
            target.write_text(prefix + body, encoding="utf-8")
            proc = subprocess.run(
                ["node", "--check", str(target)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert proc.returncode == 0, f"{where} script block {idx} does not parse: {proc.stderr[:400]}"


def test_build_exam_html_survives_hostile_exam_text():
    data = copy.deepcopy(load_exam(sample(mode="lean4")))
    data["parts"]["part7"]["prompt"] = "</SCRIPT><!-- __GRADER_JS__ -->"
    data["meta"]["title"] = "Exam __EXAM_JSON__ __UI_JS__ </script><script>alert(1)</script>"
    data["parts"]["part1"]["pairs"][0]["left"] = "__STYLES_CSS__ and __EXAM_TITLE__"
    with temp_dir("hostile-") as tmp:
        exam = tmp / "hostile.json"
        exam.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        html = build_exam_html(exam, tmp / "hostile.html").read_text(encoding="utf-8")
    assert "</SCRIPT" not in html
    assert html.count('<script>window.__EXAM_DATA__') == 1
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "window.__EXAM_DATA__ = " in html
    assert_scripts_parse(html, "hostile exam")
    with temp_dir("parse-") as tmp:
        source = script_blocks(html)[0][1]
        payload = source.split("window.__EXAM_DATA__ = ", 1)[1].rstrip().rstrip(";")
        parsed = json.loads(payload)
        assert parsed["parts"]["part1"]["pairs"][0]["left"] == "__STYLES_CSS__ and __EXAM_TITLE__"


def test_every_real_exam_build_parses_as_javascript():
    with temp_dir("real-") as tmp:
        for ef in SAMPLES:
            built = build_exam_html(ef, tmp / (ef.stem + ".html"))
            assert_scripts_parse(built.read_text(encoding="utf-8"), ef.name)


def test_safe_json_escapes_every_angle_bracket_and_ampersand():
    payload = {"a": "</script><SCRIPT><!-- && -->", "b": ["<style>"]}
    raw = _safe_json_for_script(payload)
    assert "<" not in raw and ">" not in raw and "&" not in raw
    assert json.loads(raw.replace("\\u003c", "<").replace("\\u003e", ">").replace("\\u0026", "&")) == payload


def test_nl_forbidden_patterns_are_a_gate_not_a_bonus():
    data = load_exam(sample(mode="nl-rules"))
    p7 = data["parts"]["part7"]
    assert p7.get("forbiddenPatterns"), "sample should exercise forbiddenPatterns"
    clean = run_node_grader(data, {"part7": p7["referenceSolution"]})["part7Detail"]
    assert clean["passed"] is True and clean["earned"] == p7["points"]
    weak = run_node_grader(data, {"part7": "hello"})["part7Detail"]
    assert weak["earned"] == 0, "a one-word answer must not bank gate bonuses"
    dirty = run_node_grader(data, {"part7": "Short is fine but it isn't formal enough."})["part7Detail"]
    assert dirty["earned"] == 0


def test_part6_wrong_line_loses_points_and_wrong_answers_set_wrong_lines():
    data = load_exam(sample(mode="nl-rules"))
    golden = _run_node_helper(data, "buildGoldenAnswers")
    wrong = _run_node_helper(data, "buildWrongAnswers")
    lines = [ln["line"] for ln in data["parts"]["part6"]["lines"]]
    items = data["parts"]["part6"]["items"]
    assert items and len(lines) >= 2

    mislocated = copy.deepcopy(golden)
    first = items[0]["id"]
    mislocated["part6"][first]["line"] = next(ln for ln in lines if ln != items[0]["line"])
    rep = run_node_grader(data, mislocated, {})
    bad = next(it for it in rep["items"] if it["id"] == first)
    other = next(it for it in rep["items"] if it["id"] == items[1]["id"])
    assert not (bad["correct"] is True and other["correct"] is True), "a mislocated answer must cost a point somewhere"
    if not bad["correct"]:
        assert bad["earned"] == 0
        assert "faulty line" in bad["detail"]

    rep_wrong = run_node_grader(data, wrong, {})
    wrong_item = next(it for it in rep_wrong["items"] if it["id"] == first)
    assert wrong_item["userAnswer"]["line"] != items[0]["line"]


def test_part6_strict_mode_requires_lines_and_rejects_blank_matches():
    data = copy.deepcopy(load_exam(sample(mode="nl-rules")))
    data["parts"]["part6"]["strictLine"] = True
    items = data["parts"]["part6"]["items"]
    blank = {"part6": {q["id"]: {"line": "", "op": q["op"], "fix": "" if q["op"] == "delete" else q["fix"]} for q in items}}
    rep = run_node_grader(data, blank, {})
    part6 = next(s for s in rep["sections"] if s["part"] == "part6")
    assert part6["earned"] == 0, "leaving line blank in strict mode must score nothing"
    details = [it["detail"] for it in rep["items"] if it["part"] == "part6"]
    assert all("Line not selected" in d for d in details)

    golden = _run_node_helper(data, "buildGoldenAnswers")
    good = run_node_grader(data, golden, {})
    part6_good = next(s for s in good["sections"] if s["part"] == "part6")
    assert part6_good["earned"] == part6_good["maxPoints"]

    shuffled = {"part6": {items[i]["id"]: golden["part6"][items[(i + 1) % len(items)]["id"]] for i in range(len(items))}}
    rep_shift = run_node_grader(data, shuffled, {})
    part6_shift = next(s for s in rep_shift["sections"] if s["part"] == "part6")
    assert part6_shift["earned"] == part6_shift["maxPoints"], "correct answers must score regardless of slot order"


def test_lean4_sorry_and_static_only_never_score():
    data = load_exam(sample(mode="lean4"))
    p7 = data["parts"]["part7"]
    sorry = run_node_grader(data, {"part7": {"code": p7["starterCode"], "quickChecks": {}}})["part7Detail"]
    assert sorry["earned"] == 0 and sorry["passed"] is False and sorry["pending"] is False
    static_only = dict(kernel_report(p7), compilerRan=False)
    golden = _run_node_helper(data, "buildGoldenAnswers")
    imported = run_node_grader(data, golden, {"externalPart7": static_only})["part7Detail"]
    assert imported["earned"] == 0 and imported["passed"] is False
    verified = run_node_grader(data, golden, {"externalPart7": kernel_report(p7)})["part7Detail"]
    assert verified["earned"] == p7["points"] and verified["passed"] is True
