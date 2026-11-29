import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

DEFAULT_FORBIDDEN = ("sorry", "admit", "axiom", "unsafe", "implemented_by", "extern")
DEFAULT_ALLOWED_AXIOMS = ("propext", "Classical.choice", "Quot.sound")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUFFIX_SENTINEL = "#check __gaokao_submission_end__"


def strip_lean_comments(code):
    out = []
    i = 0
    n = len(code)
    in_string = False
    while i < n:
        ch = code[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(code[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if code[i : i + 2] == "/-":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if code[i : i + 2] == "/-":
                    depth += 1
                    i += 2
                elif code[i : i + 2] == "-/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            out.append(" ")
            continue
        if code[i : i + 2] == "--":
            while i < n and code[i] != "\n":
                i += 1
            continue
        out.append(code[i])
        i += 1
    return "".join(out)


def mask_lean_strings(code):
    out = []
    i = 0
    n = len(code)
    while i < n:
        if code[i] == '"':
            i += 1
            while i < n:
                if code[i] == "\\":
                    i += 2
                    continue
                if code[i] == '"':
                    i += 1
                    break
                i += 1
            out.append('""')
            continue
        out.append(code[i])
        i += 1
    return "".join(out)


def check_lean_static(part7, code):
    raw = str(code or "")
    if SUFFIX_SENTINEL in raw:
        raw = raw[: raw.index(SUFFIX_SENTINEL)]
    masked = mask_lean_strings(strip_lean_comments(raw))
    checks = []
    forbidden = part7.get("forbiddenTokens") or list(DEFAULT_FORBIDDEN)
    for tok in forbidden:
        hit = re.search(r"\b" + re.escape(tok) + r"\b", masked) is not None
        checks.append(
            {
                "name": f"Forbid token: {tok}",
                "passed": not hit,
                "detail": "Clean" if not hit else f"Detected forbidden token {tok}",
            }
        )
    theorem_count = len(re.findall(r"\btheorem\b", masked))
    checks.append(
        {
            "name": "Single theorem declaration",
            "passed": theorem_count == 1,
            "detail": "Exactly one theorem" if theorem_count == 1 else f"Found {theorem_count} theorem declarations",
        }
    )
    fresh_names = [part7.get("theoremName")] + [d.get("name") for d in part7.get("dependencies") or []]
    bound = [
        name
        for name in fresh_names
        if name and re.search(r"\bvariable\b[^\n]*\b" + re.escape(name) + r"\b", masked)
    ]
    false_binders = len(re.findall(r"[({]\s*[^(){}]*?:\s*False\b", masked))
    binding_ok = not bound and false_binders == 0
    checks.append(
        {
            "name": "No smuggled hypotheses on declared names",
            "passed": binding_ok,
            "detail": "No section variables or False binders"
            if binding_ok
            else "Declared names bound by section variables or False hypotheses",
        }
    )
    ns_count = len(re.findall(r"\bnamespace\b", masked))
    checks.append(
        {
            "name": "Root namespace only",
            "passed": ns_count == 0,
            "detail": "No namespace blocks"
            if ns_count == 0
            else "namespace blocks found; the theorem must live at the root",
        }
    )
    norm_code = re.sub(r"\s+", " ", masked).strip()
    norm_sig = re.sub(r"\s+", " ", mask_lean_strings(strip_lean_comments(str(part7.get("signature", ""))))).strip()
    sig_ok = bool(norm_sig) and norm_sig in norm_code
    checks.append(
        {
            "name": "Exact theorem signature",
            "passed": sig_ok,
            "detail": "Signature matched" if sig_ok else f"Missing exact signature: {norm_sig}",
        }
    )
    has_body = False
    if sig_ok:
        idx = norm_code.index(norm_sig)
        tail = norm_code[idx + len(norm_sig) :].strip()
        has_body = len(tail) >= 2
    checks.append(
        {
            "name": "Non-empty proof body",
            "passed": has_body,
            "detail": "Proof body present" if has_body else "Proof body is empty",
        }
    )
    return checks


def _clean_name(name):
    return re.fullmatch(r"[A-Za-z_][A-Za-z0-9_'.]*", name or "") is not None and "." not in name


def build_check_suffix(part7):
    theorem = part7["theoremName"]
    signature = str(part7["signature"]).strip()
    statement = re.sub(r"^theorem\s+" + re.escape(theorem) + r"\s+", "", signature)
    if statement.endswith(":="):
        statement = statement[: -len(":=")].strip()
    if not _clean_name(theorem) or not statement:
        raise ValueError("malformed theorem name or signature in exam data")
    theorem_check = "example " + statement + " := @" + theorem
    lines = [SUFFIX_SENTINEL, theorem_check]
    seen = set()
    for dep in part7.get("dependencies") or []:
        name = dep.get("name")
        stmt = str(dep.get("statement", "")).strip()
        if not _clean_name(name) or not stmt or name in seen:
            raise ValueError("malformed dependency in exam data")
        seen.add(name)
        lines.append("example " + stmt + " := @" + name)
    lines.append("#print axioms " + theorem)
    for dep in part7.get("dependencies") or []:
        lines.append("#print axioms " + dep["name"])
    return "\n".join(lines) + "\n"


def parse_axioms(combined, names, allowed):
    found = {}
    flat = re.sub(r"\s+", " ", combined)
    for match in re.finditer(r"'([A-Za-z_][A-Za-z0-9_'.]*)' depends on axioms: \[([^\]]*)\]", flat):
        found[match.group(1)] = [a.strip() for a in match.group(2).split(",") if a.strip()]
    for match in re.finditer(r"'([A-Za-z_][A-Za-z0-9_'.]*)' does not depend on any axioms", flat):
        found.setdefault(match.group(1), [])
    missing = [n for n in names if n not in found]
    offences = {}
    for name in names:
        bad = [a for a in found.get(name, []) if a not in allowed]
        if bad:
            offences[name] = bad
    return found, missing, offences


def submission_hash(code):
    return hashlib.sha256(str(code).encode("utf-8")).hexdigest()


def grade_lean4_submission(part7, code, lean_bin=None, run_compiler=True, work_dir=None, timeout=60):
    static_checks = check_lean_static(part7, code)
    static_ok = all(c["passed"] for c in static_checks)
    report = {
        "mode": "lean4",
        "theoremName": part7["theoremName"],
        "passed": False,
        "compilerRan": False,
        "codeHash": submission_hash(code),
        "message": "",
        "checks": list(static_checks),
    }
    if not static_ok:
        report["message"] = "Static anti-cheat or theorem signature check failed."
        return report

    if not run_compiler:
        report["passed"] = True
        report["message"] = "Static anti-cheat and signature checks passed (compiler skipped)."
        return report

    exe = lean_bin or os.environ.get("GAOKAO_LEAN_BIN") or shutil.which("lean")
    if not exe:
        report["passed"] = False
        report["message"] = "Lean 4 executable not found on PATH; run with --static-only or install Lean 4."
        return report

    base = Path(work_dir) if work_dir else PROJECT_ROOT / "artifacts"
    base.mkdir(parents=True, exist_ok=True)
    tmp_file = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            suffix=".lean",
            prefix="part7_submission_",
            dir=str(base),
            delete=False,
        ) as handle:
            tmp_file = Path(handle.name)
            handle.write(str(code).rstrip("\n") + "\n")
            handle.write(build_check_suffix(part7))
    except OSError as exc:
        if tmp_file is not None:
            tmp_file.unlink(missing_ok=True)
        report["message"] = f"Could not stage submission: {exc}"
        return report
    try:
        proc = subprocess.run(
            [exe, str(tmp_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(base if work_dir else PROJECT_ROOT),
            check=False,
        )
    except subprocess.TimeoutExpired:
        report["compilerRan"] = True
        report["message"] = f"Lean 4 kernel verification timed out after {timeout}s."
        report["checks"].append(
            {"name": "Lean 4 kernel typecheck", "passed": False, "detail": report["message"]}
        )
        return report
    except (OSError, subprocess.SubprocessError) as exc:
        report["passed"] = False
        report["message"] = f"Lean 4 invocation failed: {exc}"
        return report
    finally:
        try:
            tmp_file.unlink()
        except OSError:
            pass

    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    has_sorry_warn = "declaration uses 'sorry'" in combined or "uses 'sorry'" in combined
    exit_ok = proc.returncode == 0 and not has_sorry_warn
    report["compilerRan"] = True
    report["checks"].append(
        {
            "name": "Lean 4 kernel typecheck",
            "passed": exit_ok,
            "detail": "Exit 0 with zero sorry warnings" if exit_ok else combined.strip()[:300],
        }
    )

    names = [part7["theoremName"]] + [d["name"] for d in part7.get("dependencies") or []]
    allowed = tuple(part7.get("allowedAxioms") or DEFAULT_ALLOWED_AXIOMS)
    found, missing, offences = parse_axioms(combined, names, allowed)
    axiom_ok = not missing and not offences
    detail_bits = []
    for name in names:
        if name in found:
            detail_bits.append(f"{name}: {'none' if not found[name] else ', '.join(found[name])}")
        else:
            detail_bits.append(f"{name}: no axiom report")
    if offences:
        detail_bits.append("non-whitelisted: " + "; ".join(f"{k} -> {', '.join(v)}" for k, v in offences.items()))
    report["checks"].append(
        {
            "name": "Axiom whitelist",
            "passed": axiom_ok,
            "detail": "; ".join(detail_bits),
            "axioms": found,
            "allowed": list(allowed),
        }
    )
    report["axioms"] = found
    ok = exit_ok and axiom_ok
    report["passed"] = ok
    report["message"] = "Lean 4 kernel verification passed." if ok else "Lean 4 kernel verification failed."
    return report


