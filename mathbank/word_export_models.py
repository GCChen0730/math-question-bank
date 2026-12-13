"""Word export constants, diagnostics and value objects."""

from __future__ import annotations

import copy
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Iterable
from lxml import etree

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Emu, Inches, Pt, RGBColor

from mathbank.runtime_components import find_usable_pandoc
from mathbank.question_types import (
    EXAM_19_STARTS, PAPER_TYPE_ORDER, custom_type_labels, is_written_question_type, paper_type_order,
)
from mathbank.geometry_symbols import normalize_school_math_symbols
from mathbank.markdown_tables import find_markdown_tables, normalize_table_cell_math
from mathbank.source_comments import strip_source_attribution_comment
from mathbank.content_sources import content_source_export_files, content_sources_notice
from mathbank.word_lists import LatexList, find_latex_lists
from mathbank.word_math import (
    STANDALONE_ENVIRONMENTS, iter_word_math_spans, mask_word_math_literals, word_literal_ranges,
)
from mathbank.question_assets import _mask_literals, image_reference_spans
from mathbank.paper_layout import SOLUTION_LINE_CM, item_solution_space_cm, solution_space_line_count
from mathbank.processing_timeouts import TIKZ_COMPILE_TIMEOUT_SECONDS, WORD_CONVERSION_TIMEOUT_SECONDS
from .image_layout import (
    COMPACT_CHOICE_IMAGE_SIZE_CM, DETACHED_FIGURE_SIZE_CM, SIZE_CM,
    TABLE_IMAGE_MAX_HEIGHT_CM, image_key, normalize_image_layouts, split_image_anchors,
)

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TYPE_LABELS = {
    "single_choice": "选择题",
    "multi_choice": "多选题",
    "fill_in_blank": "填空题",
    "detailed_answer": "解答题",
}
TYPE_ORDER = PAPER_TYPE_ORDER
from .image_layout import (
    split_image_anchors, image_key, normalize_image_layouts, SIZE_CM,
    DETACHED_FIGURE_SIZE_CM, TABLE_IMAGE_MAX_HEIGHT_CM, COMPACT_CHOICE_IMAGE_SIZE_CM,
)

IMAGE_PATTERN = re.compile(
    r"!\[(?:\\.|[^\]\\])*\]\(\s*(?P<angle><)?"
    r"(?P<path>(?(angle)[^>\n]+|[^\s)]+))(?(angle)>)"
    r"(?:[ \t]+[^)\n]*)?\s*\)"
)
CHOICES_PATTERN = re.compile(
    r"\\begin\{choices\}([\s\S]*?)\\end\{choices\}", re.IGNORECASE
)
TABULAR_PATTERN = re.compile(
    r"\\begin\{tabular\}\s*\{([^}]*)\}([\s\S]*?)\\end\{tabular\}",
    re.IGNORECASE,
)
_TABULAR_TOKEN = re.compile(
    r"\\(?P<edge>begin|end)\s*\{(?P<environment>[^{}\r\n]+)\}"
    r"|(?P<row>\\\\\*?(?:[ \t]*\[[^\]\r\n]*\])?)"
    r"|(?P<rule>\\(?:toprule|midrule|bottomrule|hline)(?![A-Za-z@])"
    r"|\\(?:cline|cmidrule)(?:\([^)]*\))?\s*\{[^{}]*\})"
    r"|\\[^\r\n]|(?P<brace>[{}])|(?P<cell>&)"
)
_WORD_ENV_BLOCK = re.compile(
    r"\\begin\s*\{(?P<name>[A-Za-z]+\*?)\}(?P<body>[\s\S]*)\\end\s*\{(?P=name)\}"
)
_WORD_ALIGNED_ENVIRONMENTS = {"align": "aligned", "alignat": "alignedat", "flalign": "aligned"}
_WORD_DISPLAY_WRAPPERS = {"equation", "displaymath", "math"}
_WORD_ROW_NUMBER_ENVIRONMENTS = {*_WORD_ALIGNED_ENVIRONMENTS, "gather", "eqnarray"}
_WORD_TAG_ARGUMENT = re.compile(r"\s*(?P<star>\*)?\s*\{")
_WORD_PLAIN_TAG = re.compile(r"[^\\{}$%#^_&~\x00-\x1f\x7f]*")
_WORD_COMPARISON_ALIASES = {r"\lt": "<", r"\gt": ">"}
_WORD_TEXT_DOLLAR = re.compile(r"\\\\|\\\$|\\textdollar(?![A-Za-z@])(?:\{\})?")
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_FORMULA_PNG_SCALE = 3
CJK_BODY_FONT = "SimSun"
CJK_HEADING_FONT = "SimHei"
CJK_TITLE_FONT = "STZhongsong"
LATIN_FONT = "Times New Roman"
WORD_FILLIN_BLANK_SPACES = 18
WORD_RIGHT_FIGURE_MAX_WIDTH_INCHES = 1.55
WORD_AUTO_SINGLE_FIGURE_WIDTH_INCHES = 2.35
WORD_AUTO_MULTI_FIGURE_WIDTH_INCHES = 1.85
WORD_FIGURE_SIZE_WIDTHS_INCHES = {
    size: dimensions[0] / 2.54 for size, dimensions in DETACHED_FIGURE_SIZE_CM.items()
}
WORD_FIGURE_SIZE_HEIGHTS_INCHES = {
    size: dimensions[1] / 2.54 for size, dimensions in DETACHED_FIGURE_SIZE_CM.items()
}
WORD_AUTO_FIGURE_MAX_HEIGHT_INCHES = 2.36
STIX_TWO_MATH_PATHS = (
    Path("/System/Library/Fonts/Supplemental/STIXTwoMath.otf"),
    Path("/Library/Fonts/STIXTwoMath.otf"),
    Path.home() / "Library/Fonts/STIXTwoMath.otf",
)


def _resolve_word_math_font() -> str:
    """Choose a complete OpenType math font that exists on this platform."""
    if any(path.is_file() for path in STIX_TWO_MATH_PATHS):
        return "STIX Two Math"
    return "Cambria Math"


MATH_FONT = _resolve_word_math_font()
BODY_FONT_SIZE = 10.5
SMALL_FONT_SIZE = 10.5
SECTION_FONT_SIZE = 11.0


class WordExportError(RuntimeError):
    """Raised when a DOCX cannot be generated safely."""


@dataclass
class WordExportDiagnostics:
    native_formulas: int = 0
    fallback_formulas: int = 0
    failed_formulas: int = 0
    missing_images: int = 0
    answer_card_omitted: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "native_formulas": self.native_formulas,
            "fallback_formulas": self.fallback_formulas,
            "failed_formulas": self.failed_formulas,
            "missing_images": self.missing_images,
            "answer_card_omitted": self.answer_card_omitted,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class MathToken:
    latex: str
    display: bool = False


@dataclass(frozen=True)
class MathBoundaryIssue:
    source: str
    reason: str


@dataclass(frozen=True)
class WordEquationTags:
    formula: str
    labels: tuple[str | None, ...]


@dataclass(frozen=True)
class NumberedWordEquation:
    omml: bytes
    label: str


@dataclass(frozen=True)
class BlankToken:
    """A Word-native underlined answer blank, kept outside OMML."""


@dataclass(frozen=True)
class TableCellSpec:
    text: str
    colspan: int = 1
    rowspan: int = 1
    alignment: str | None = None


@dataclass(frozen=True)
class TableCellPlacement:
    cell: TableCellSpec
    start_col: int


@dataclass
class PreparedQuestion:
    question: dict
    score: int
    stem: str
    choices: list[str]
    answer: str
    images: list[Path]
    answer_images: list[Path]
    solution_space: float
    solution_lines: int | None = None


def _should_preserve_inline_image_positions(content: str) -> bool:
    text = str(content or "")
    matches = list(IMAGE_PATTERN.finditer(text))
    if not matches:
        return False
    trailing = IMAGE_PATTERN.sub("", text[matches[0].start():]).strip()
    return bool(trailing)

__all__ = [
    'MATH_NS',
    'WORD_NS',
    'TYPE_LABELS',
    'TYPE_ORDER',
    'IMAGE_PATTERN',
    'CHOICES_PATTERN',
    'TABULAR_PATTERN',
    '_TABULAR_TOKEN',
    '_WORD_ENV_BLOCK',
    '_WORD_ALIGNED_ENVIRONMENTS',
    '_WORD_DISPLAY_WRAPPERS',
    '_WORD_ROW_NUMBER_ENVIRONMENTS',
    '_WORD_TAG_ARGUMENT',
    '_WORD_PLAIN_TAG',
    '_WORD_COMPARISON_ALIASES',
    '_WORD_TEXT_DOLLAR',
    '_PARAGRAPH_BREAK',
    '_FORMULA_PNG_SCALE',
    'CJK_BODY_FONT',
    'CJK_HEADING_FONT',
    'CJK_TITLE_FONT',
    'LATIN_FONT',
    'WORD_FILLIN_BLANK_SPACES',
    'WORD_RIGHT_FIGURE_MAX_WIDTH_INCHES',
    'WORD_AUTO_SINGLE_FIGURE_WIDTH_INCHES',
    'WORD_AUTO_MULTI_FIGURE_WIDTH_INCHES',
    'WORD_FIGURE_SIZE_WIDTHS_INCHES',
    'WORD_FIGURE_SIZE_HEIGHTS_INCHES',
    'WORD_AUTO_FIGURE_MAX_HEIGHT_INCHES',
    'STIX_TWO_MATH_PATHS',
    '_resolve_word_math_font',
    'MATH_FONT',
    'BODY_FONT_SIZE',
    'SMALL_FONT_SIZE',
    'SECTION_FONT_SIZE',
    'WordExportError',
    'WordExportDiagnostics',
    'MathToken',
    'MathBoundaryIssue',
    'WordEquationTags',
    'NumberedWordEquation',
    'BlankToken',
    'TableCellSpec',
    'TableCellPlacement',
    'PreparedQuestion',
    '_should_preserve_inline_image_positions',
]
