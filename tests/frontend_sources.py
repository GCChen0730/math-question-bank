"""Shared readers for frontend sources split across ordered classic scripts."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC_JS_DIR = ROOT / "static" / "js"


def import_files():
    return [STATIC_JS_DIR / "import.js", *sorted(STATIC_JS_DIR.glob("import-[0-9][0-9]-*.js"))]


def editor_files():
    return [STATIC_JS_DIR / "editor.js", STATIC_JS_DIR / "editor-sidebar-autocomplete.js"]


def _read(path):
    return Path(path).read_text(encoding="utf-8")


def read_import_source():
    return "\n".join(_read(path) for path in import_files())


def read_editor_source():
    return "\n".join(_read(path) for path in editor_files())
