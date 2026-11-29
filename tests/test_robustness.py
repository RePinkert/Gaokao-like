import copy
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.graders.rule_engine import run_node_grader
from src.schema import load_exam, validate_exam_data
from src.workspace import PROJECT_ROOT

SAMPLES = PROJECT_ROOT / "samples"


def sample(mode):
    for ef in sorted(SAMPLES.glob("*.json")):
        if load_exam(ef)["parts"]["part7"]["mode"] == mode:
            return ef
    raise AssertionError("no sample with mode " + mode)


def js_detail(code):
    data = load_exam(sample("js-unit"))
    return run_node_grader(data, {"part7": code})["part7Detail"]


def test_js_sandbox_survives_infinite_loop():
    started = time.time()
    detail = js_detail("function createCounter(){ while (true) {} }\n")
    elapsed = time.time() - started
    assert detail["passed"] is False
    assert detail["earned"] == 0
    assert elapsed < 30, "grading must not hang on submitted loops"


def test_js_sandbox_isolates_host_process():
    code = (
        "function createCounter(){"
        " const p = (typeof process === 'object') ? ('leaked:' + process.version) : 'clean';"
        " const r = (typeof require === 'function') ? 'leaked:require' : 'clean';"
        " const rv = p + '|' + r;"
        " return {peek:()=>rv, next:()=>rv, reset:()=>rv}; }\n"
    )
    detail = js_detail(code)
    actuals = [c.get("actual", "[]") for c in detail["cases"]]
    assert actuals
    for value in actuals:
        assert "leaked" not in value, "host environment leaked into the sandbox: " + value
        assert '"clean|clean"' in value or 'clean|clean' in value.replace('\\"', '"')
    assert detail["passed"] is False


def test_js_sandbox_survives_bigint_and_circular_returns():
    for code in (
        "function createCounter(){ return {peek:()=>1n, next:()=>2n, reset:()=>3n}; }\n",
        "function createCounter(){ const o={}; o.peek=()=>o; o.next=()=>o; o.reset=()=>o; return o; }\n",
    ):
        detail = js_detail(code)
        assert detail["earned"] == 0
        json.dumps(detail)


def test_js_good_solution_scores_full_marks():
    p7 = load_exam(sample("js-unit"))["parts"]["part7"]
    detail = js_detail(p7["referenceSolution"])
    assert detail["passed"] is True
    assert detail["earned"] == p7["points"]
    assert all("expected" in c for c in detail["cases"])


def test_nl_word_count_handles_cjk():
    data = load_exam(sample("nl-rules"))
    cjk = "因此语言学习者既需要输入也需要输出并且必须保持准确性"
    detail = run_node_grader(data, {"part7": cjk})["part7Detail"]
    count = next(c for c in detail["checks"] if c["name"].startswith("Word count"))
    actual = int(count["detail"].split(":")[1])
    assert actual == len(cjk), f"CJK text should count per character, got {actual}"
    assert actual > 1


def test_schema_rejects_invalid_regex_and_non_integer_bounds():
    data = copy.deepcopy(load_exam(sample("nl-rules")))
    data["parts"]["part7"]["requiredAnchors"][0]["pattern"] = "(unclosed"
    data["parts"]["part7"]["forbiddenPatterns"][0]["flags"] = "g"
    errors = validate_exam_data(data)
    assert any("not a valid regular expression" in e for e in errors)
    assert any("flags" in e for e in errors)

    data2 = copy.deepcopy(load_exam(sample("nl-rules")))
    data2["parts"]["part7"]["minWords"] = True
    assert any("minWords" in e for e in validate_exam_data(data2))


def test_schema_rejects_malformed_lean_contract():
    data = copy.deepcopy(load_exam(sample("lean4")))
    data["parts"]["part7"]["theoremName"] = "Nested.name"
    data["parts"]["part7"]["signature"] = "theorem Nested.name : True"
    errors = validate_exam_data(data)
    assert any("root-namespace Lean identifier" in e for e in errors)
    assert any("must end with `:=`" in e for e in errors)


def test_part1_right_column_is_shuffled_deterministically():
    ui_js = (PROJECT_ROOT / "src" / "web" / "ui.js").read_text(encoding="utf-8")
    assert "shuffleFor" in ui_js and "part1OrderSeed" in ui_js
    script = (
        "const fs=require('fs');"
        "const src=fs.readFileSync(process.argv[1],'utf8');"
        "const body=src.match(/function hashSeed[\\s\\S]*?\\n  }\\n/)[0] + src.match(/function shuffleFor[\\s\\S]*?\\n  }\\n/)[0];"
        "const mod=new Function(body + ';return {shuffleFor:shuffleFor};')();"
        "const items=['A','B','C','D','E','F','G'];"
        "const a=mod.shuffleFor('exam-x|part1',items);"
        "const b=mod.shuffleFor('exam-x|part1',items);"
        "process.stdout.write(JSON.stringify({a:a,b:b}));"
    )
    proc = subprocess.run(
        ["node", "-e", script, str(PROJECT_ROOT / "src" / "web" / "ui.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["a"] == payload["b"], "shuffle must be deterministic per exam"
    assert payload["a"] != ["A", "B", "C", "D", "E", "F", "G"]
    assert sorted(payload["a"]) == sorted(["A", "B", "C", "D", "E", "F", "G"])


def test_node_timeout_returns_structured_failure():
    data = load_exam(sample("js-unit"))
    report = run_node_grader(data, {"part7": "function createCounter(){ while(true){} }"}, timeout=1)
    assert report["summary"]["earned"] == 0
    assert report["part7Detail"]["passed"] is False
