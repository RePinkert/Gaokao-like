import html
import json
import re
from pathlib import Path

from src.schema import load_exam, validate_exam_data
from src.workspace import artifacts_dir, resolve_exam_path

WEB_DIR = Path(__file__).resolve().parent / "web"
TOKEN = re.compile(r"__EXAM_TITLE__|__STYLES_CSS__|__EXAM_JSON__|__GRADER_JS__|__UI_JS__")


def _safe_json_for_script(data):
    raw = json.dumps(data, ensure_ascii=False, indent=2)
    return raw.translate({0x3C: "\\u003c", 0x3E: "\\u003e", 0x26: "\\u0026"})


def _render(template, exam_data):
    values = {
        "__EXAM_TITLE__": html.escape(exam_data["meta"]["title"]),
        "__STYLES_CSS__": (WEB_DIR / "styles.css").read_text(encoding="utf-8"),
        "__EXAM_JSON__": _safe_json_for_script(exam_data),
        "__GRADER_JS__": (WEB_DIR / "grader.js").read_text(encoding="utf-8"),
        "__UI_JS__": (WEB_DIR / "ui.js").read_text(encoding="utf-8"),
    }
    missing = sorted({m.group(0) for m in TOKEN.finditer(template)} - set(values))
    if missing:
        raise ValueError("template references unknown placeholders: " + ", ".join(missing))
    return TOKEN.sub(lambda m: values[m.group(0)], template)


def build_exam_html(exam_path, output_path=None):
    exam_data = load_exam(resolve_exam_path(exam_path))
    errors = validate_exam_data(exam_data)
    if errors:
        raise ValueError("Invalid exam data: " + "; ".join(errors))

    template = (WEB_DIR / "template.html").read_text(encoding="utf-8")
    rendered = _render(template, exam_data)

    out = Path(output_path) if output_path else artifacts_dir() / (exam_data["meta"]["id"] + ".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rendered, encoding="utf-8", newline="\n")
    return out
