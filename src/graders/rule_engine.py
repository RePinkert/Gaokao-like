import json
import subprocess
from pathlib import Path

from src.graders.lean4 import grade_lean4_submission
from src.workspace import PROJECT_ROOT, temp_dir

GRADER_JS = PROJECT_ROOT / "src" / "web" / "grader.js"

CHILD_SCRIPT = (
    "const fs = require('fs');"
    "const vm = require('vm');"
    "const input = JSON.parse(fs.readFileSync(0, 'utf8'));"
    "const g = require(input.graderPath);"
    "function runJsUnit(src) {"
    "  const part7 = input.examData.parts.part7;"
    "  const sandbox = vm.createContext(Object.create(null), {codeGeneration: {strings: false, wasm: false}});"
    "  try {"
    "    const probe = vm.runInContext('[typeof process, typeof require, typeof module].join(\",\")', sandbox, {timeout: 200});"
    "    if (probe !== 'undefined,undefined,undefined') {"
    "      return {observed: [], timedOut: false, details: ['Sandbox self-check failed: ' + probe]};"
    "    }"
    "    const boot = '\"use strict\";' + src + '\\n;this.__fn = (typeof ' + part7.functionName + ' === \"function\") ? ' + part7.functionName + ' : null;';"
    "    new vm.Script(boot, {filename: 'submission.js'}).runInContext(sandbox, {timeout: input.timeoutMs});"
    "    if (vm.runInContext('typeof this.__fn', sandbox) !== 'function') {"
    "      return {observed: [], timedOut: false, details: ['Expected function named ' + part7.functionName + '.']};"
    "    }"
    "    const leak = vm.runInContext('[typeof process, typeof require, typeof module].join(\",\")', sandbox, {timeout: 200});"
    "    if (leak !== 'undefined,undefined,undefined') {"
    "      return {observed: [], timedOut: false, details: ['Sandbox leaked the host environment: ' + leak]};"
    "    }"
    "    const observed = [];"
    "    for (const tc of part7.cases) {"
    "      try {"
    "        const expr = typeof tc.expression === 'string'"
    "          ? tc.expression"
    "          : '__fn.apply(null, ' + JSON.stringify(tc.args || []) + ')';"
    "        const value = new vm.Script('(' + expr + ')', {filename: 'case.js'}).runInContext(sandbox, {timeout: input.timeoutMs});"
    "        observed.push({name: tc.name, expected: tc.expected, actual: value});"
    "      } catch (err) {"
    "        observed.push({name: tc.name, expected: tc.expected, error: String((err && err.message) || err)});"
    "      }"
    "    }"
    "    return {observed: observed, timedOut: false, details: []};"
    "  } catch (err) {"
    "    const message = String((err && err.message) || err);"
    "    const timedOut = message.indexOf('Script execution timed out') === 0;"
    "    return {observed: [], timedOut: timedOut, details: [timedOut ? 'Submission exceeded the sandbox time limit.' : 'Sandbox evaluation failed: ' + message]};"
    "  }"
    "}"
    "const out = g.gradeExam(input.examData, input.answers, Object.assign({}, input.options, {runJsUnit: runJsUnit, jsTimeoutMs: input.timeoutMs}));"
    "process.stdout.write(JSON.stringify(out));"
)


def run_node_grader(exam_data, answers, options=None, timeout=10, case_timeout_ms=1000):
    payload = json.dumps(
        {
            "graderPath": str(GRADER_JS),
            "examData": exam_data,
            "answers": answers,
            "options": options or {},
            "timeoutMs": case_timeout_ms,
        },
        ensure_ascii=False,
    )
    with temp_dir("node-") as tmp:
        try:
            proc = subprocess.run(
                ["node", "-e", CHILD_SCRIPT],
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=str(tmp),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return timed_out_report(exam_data, timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"Node grader failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def timed_out_report(exam_data, seconds):
    part7 = exam_data["parts"]["part7"]
    return {
        "meta": {
            "examId": exam_data["meta"]["id"],
            "title": exam_data["meta"]["title"],
            "domain": exam_data["meta"]["domain"],
        },
        "summary": {"earned": 0, "maxPoints": 0, "accuracy": 0.0},
        "sections": [],
        "dimensions": {},
        "weaknessMap": [],
        "patterns": [],
        "part7Detail": {
            "mode": part7["mode"],
            "passed": False,
            "earned": 0,
            "maxPoints": part7["points"],
            "timeout": True,
            "details": [f"Grading exceeded {seconds}s and was aborted; resubmit without an unbounded loop."],
            "cases": [],
        },
        "items": [],
        "timeout": True,
    }


def grade_part7_cli(exam_data, submission_text, lean_bin=None, run_compiler=True):
    part7 = exam_data["parts"]["part7"]
    mode = part7["mode"]
    if mode == "lean4":
        with temp_dir("lean4-") as tmp:
            return grade_lean4_submission(
                part7,
                submission_text,
                lean_bin=lean_bin,
                run_compiler=run_compiler,
                work_dir=Path(tmp),
            )
    report = run_node_grader(exam_data, {"part7": submission_text})
    detail = report["part7Detail"]
    detail["mode"] = mode
    return detail
