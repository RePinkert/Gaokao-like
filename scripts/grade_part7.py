import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.graders.rule_engine import grade_part7_cli
from src.schema import load_exam
from src.workspace import WorkspaceError, resolve_exam_path


def fail(message, code=2):
    print(json.dumps({"mode": None, "passed": False, "message": message}, ensure_ascii=False, indent=2))
    print(f"grade_part7: {message}", file=sys.stderr)
    return code


def main(argv):
    args = argv[1:]
    static_only = "--static-only" in args
    filtered = [a for a in args if a != "--static-only"]
    if len(filtered) < 2:
        print("Usage: python scripts/grade_part7.py <exam.json> <submission_file> [--static-only]", file=sys.stderr)
        return 2

    try:
        exam_data = load_exam(resolve_exam_path(filtered[0]))
    except (WorkspaceError, OSError) as exc:
        return fail(f"workspace error: {exc}")
    submission_path = Path(filtered[1])
    if not submission_path.is_file():
        return fail(f"submission not found: {submission_path}")
    submission = submission_path.read_text(encoding="utf-8")
    try:
        result = grade_part7_cli(exam_data, submission, run_compiler=not static_only)
    except (WorkspaceError, RuntimeError, ValueError) as exc:
        return fail(f"grading failed: {exc}")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
