import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.builder import build_exam_html
from src.workspace import WorkspaceError, list_exams, resolve_workspace


def main(argv):
    args = argv[1:]
    try:
        if args:
            out = build_exam_html(args[0], args[1] if len(args) > 1 else None)
            print(f"Built {out}")
            return 0
        exam_files = list_exams()
        if not exam_files:
            root = resolve_workspace(True)
            print(f"No exam JSON files found in {root / 'exams'}", file=sys.stderr)
            return 1
        for ef in exam_files:
            out = build_exam_html(ef)
            print(f"Built {out}")
        return 0
    except WorkspaceError as exc:
        print(f"workspace error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
