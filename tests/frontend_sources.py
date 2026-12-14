"""Shared readers for frontend sources split across ordered classic scripts."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC_JS_DIR = ROOT / "static" / "js"


def import_files():
    return [STATIC_JS_DIR / "import.js", *sorted(STATIC_JS_DIR.glob("import-[0-9][0-9]-*.js"))]


def editor_files():
    return [
        STATIC_JS_DIR / "editor.js",
        STATIC_JS_DIR / "editor-sidebar-autocomplete.js",
        STATIC_JS_DIR / "editor-02-drafts.js",
        STATIC_JS_DIR / "editor-03-sidebar.js",
    ]


def _read(path):
    return Path(path).read_text(encoding="utf-8")


def read_index_source():
    html = _read(ROOT / "static" / "index.html")
    for name in ("settings-modal", "stats-modal", "teacher-setup"):
        marker = f"<!-- INCLUDE:{name} -->"
        partial = ROOT / "templates" / "partials" / f"{name}.html"
        if marker in html and partial.exists():
            html = html.replace(marker, _read(partial))
    return html


def read_import_source():
    return "\n".join(_read(path) for path in import_files())


def read_editor_source():
    return "\n".join(_read(path) for path in editor_files())


def paper_files():
    return [
        STATIC_JS_DIR / "paper-utils.js",
        STATIC_JS_DIR / "paper.js",
        STATIC_JS_DIR / "paper-02-filter.js",
        STATIC_JS_DIR / "paper-03-stream.js",
        STATIC_JS_DIR / "paper-04-a4.js",
        STATIC_JS_DIR / "paper-05-export.js",
    ]


def read_paper_utils_source():
    return _read(STATIC_JS_DIR / "paper-utils.js")


def read_paper_source():
    return (read_paper_utils_source() + "\n// PAPER_UTILS_END\n"
            + "\n".join(_read(path) for path in paper_files()[1:]))
