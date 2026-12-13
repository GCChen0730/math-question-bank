"""Mixed content tokenization and table-cell parsing."""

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

from .word_export_models import *

def _split_content_segments(content: str) -> list[tuple[str, str | LatexList, str]]:
    """Locate whole lists/tables before splitting their surrounding prose."""

    source = str(content or "")
    segments: list[tuple[str, str | LatexList, str]] = []

    def add_text(value: str) -> None:
        math_spans = list(iter_word_math_spans(value))
        protected = word_literal_ranges(value) + [(span.start, span.end) for span in math_spans]
        boundaries = [
            match.span() for match in _PARAGRAPH_BREAK.finditer(value)
            if not any(left < match.end() and match.start() < right for left, right in protected)
        ]
        boundaries.extend(
            (position, position) for span in math_spans
            if span.block or (span.display and _has_formula_tag(span.latex))
            for position in (span.start, span.end)
        )
        cursor = 0
        for start, end in sorted(boundaries):
            if start < cursor:
                continue
            if paragraph := value[cursor:start].strip():
                segments.append(("text", paragraph, ""))
            cursor = end
        if paragraph := value[cursor:].strip():
            segments.append(("text", paragraph, ""))

    lists = find_latex_lists(source)
    blocks = [(item.start, item.end, "list", item, "")
              for item in lists]
    tables = [(match.start(), match.end(), "table", match.group(1), match.group(2))
              for match in TABULAR_PATTERN.finditer(source)]
    tables.extend((table.start, table.end, "markdown_table",
                   source[table.start:table.end], "")
                  for table in find_markdown_tables(source))
    # Tables inside an item belong to that item, not the surrounding question.
    blocks.extend(block for block in tables if not any(
        item.start < block[1] and block[0] < item.end for item in lists
    ))
    cursor = 0
    for start, end, kind, first, second in sorted(blocks):
        add_text(source[cursor:start])
        segments.append((kind, first, second))
        cursor = end
    add_text(source[cursor:])
    return segments


def _read_latex_group(source: str, start: int) -> tuple[str, int] | None:
    if start >= len(source) or source[start] != "{":
        return None
    depth = 0
    index = start
    while index < len(source):
        if source[index] == "\\" and index + 1 < len(source):
            index += 2
            continue
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start + 1:index], index + 1
        index += 1
    return None


def _parse_leading_table_command(
    source: str,
    command: str,
    group_count: int,
) -> tuple[list[str], str] | None:
    value = source.strip()
    prefix = "\\" + command
    if not value.startswith(prefix):
        return None
    cursor = len(prefix)
    groups: list[str] = []
    for _ in range(group_count):
        while cursor < len(value) and value[cursor].isspace():
            cursor += 1
        group = _read_latex_group(value, cursor)
        if group is None:
            return None
        groups.append(group[0])
        cursor = group[1]
    return groups, value[cursor:].strip()


def _parse_table_cell(value: str) -> TableCellSpec:
    text = value.strip()
    colspan = 1
    rowspan = 1
    alignment = None
    for _ in range(2):
        multicolumn = _parse_leading_table_command(text, "multicolumn", 3)
        if multicolumn is not None:
            groups, remainder = multicolumn
            try:
                colspan = max(1, int(groups[0]))
            except ValueError:
                colspan = 1
            spec = groups[1].lower()
            alignment = "l" if "l" in spec else "r" if "r" in spec else "c"
            text = (groups[2] + remainder).strip()
            continue
        multirow = _parse_leading_table_command(text, "multirow", 3)
        if multirow is not None:
            groups, remainder = multirow
            try:
                parsed_rowspan = int(groups[0])
                rowspan = parsed_rowspan if parsed_rowspan > 0 else 1
            except ValueError:
                rowspan = 1
            text = (groups[2] + remainder).strip()
            continue
        break
    return TableCellSpec(
        text=text,
        colspan=colspan,
        rowspan=rowspan,
        alignment=alignment,
    )


def _find_pandoc() -> str | None:
    resolved = find_usable_pandoc()
    return os.fspath(resolved[0]) if resolved else None


def _normalize_formula(formula: str) -> str:
    value = (formula or "").strip()
    value = re.sub(r"^\$\$?|\$\$?$", "", value).strip()
    if r"\lt" in value or r"\gt" in value:
        value = _WORD_FORMULA_COMMAND.sub(
            lambda match: _WORD_COMPARISON_ALIASES.get(match.group(), match.group()), value,
        )
    value = re.sub(r"\\(?:displaystyle|textstyle|scriptstyle|scriptscriptstyle)\b", "", value)
    return value.strip()


_WORD_EXAMZH_CONSTANTS = {"iu": "i", "upi": "i", "eu": "e", "upe": "e"}
_WORD_FORMULA_COMMAND = re.compile(r"\\(?:[A-Za-z@]+|[^\n])|%")
_WORD_FORMULA_LITERAL_COMMANDS = {
    "string", "detokenize", "unexpanded", "noexpand", "meaning", "verb", "Verb", "lstinline", "texttt",
    "url", "path", "href", "includegraphics", "label", "tikz",
    "def", "gdef", "edef", "xdef", "let", "futurelet", "newcommand",
    "renewcommand", "providecommand", "DeclareRobustCommand", "DeclareMathOperator",
    "NewDocumentCommand", "RenewDocumentCommand", "ProvideDocumentCommand", "DeclareDocumentCommand",
    "newenvironment", "renewenvironment", "catcode", "makeatletter", "makeatother",
    "csname", "endcsname",
}


def _prepare_word_formula(formula: str) -> str:
    r"""Adapt display environments and known zero-argument atoms for conversion.

    Keep the authored formula as the OMML/fallback cache key and diagnostic.
    Full control tokens consume escaped backslash pairs before aliases; braces
    keep each expansion one atom even in ``\frac\iu\eu`` or ``x^\iu``.
    Literal/definition-bearing input stays intact rather than guessing TeX.
    """
    if (block := _WORD_ENV_BLOCK.fullmatch(formula)) and block["name"] in STANDALONE_ENVIRONMENTS:
        if not _has_formula_tag(formula):
            name = block["name"].rstrip("*")
            # Keep row separators and one newline after a TeX comment.
            body = _PARAGRAPH_BREAK.sub("\n", block["body"])
            inner = _WORD_ALIGNED_ENVIRONMENTS.get(name, "gathered" if name == "gather" else block["name"])
            formula = body.strip() if name in _WORD_DISPLAY_WRAPPERS else rf"\begin{{{inner}}}{body}\end{{{inner}}}"
    if not formula or not any("\\" + name in formula for name in _WORD_EXAMZH_CONSTANTS):
        return formula
    if ("`" in formula or re.search(r"https?://|/static/|<\s*(?:code|pre|mathbank-math)\b|\[\[MBM_", formula)
            or re.search(r"\\begin\s*\{(?:verbatim\*?|Verbatim|lstlisting|minted|tikzpicture|pgfpicture|axis)\}", formula)):
        return formula
    commands = list(_WORD_FORMULA_COMMAND.finditer(formula))
    if any(match.group() == "%" or match.group()[1:] in _WORD_FORMULA_LITERAL_COMMANDS
           for match in commands):
        return formula
    return _WORD_FORMULA_COMMAND.sub(
        lambda match: "{\\mathrm{" + _WORD_EXAMZH_CONSTANTS[match.group()[1:]] + "}}"
        if match.group()[1:] in _WORD_EXAMZH_CONSTANTS else match.group(), formula,
    )


def _has_formula_tag(formula: str) -> bool:
    if r"\tag" not in formula:
        return False
    scan = _mask_literals(formula)
    return any(match.group() == r"\tag" for match in _WORD_FORMULA_COMMAND.finditer(scan))


def _extract_word_equation_tags(formula: str) -> WordEquationTags | None:
    """Bind plain explicit tags to a whole display or to its authored rows."""
    scan = _mask_literals(formula)
    commands = list(_WORD_FORMULA_COMMAND.finditer(scan))
    tags = {match.start(): match.end() for match in commands if match.group() == r"\tag"}
    if not tags or any(
        match.group() != r"\label" and match.group()[1:] in _WORD_FORMULA_LITERAL_COMMANDS for match in commands
    ):
        return None

    block = _WORD_ENV_BLOCK.fullmatch(formula)
    environment = block["name"].rstrip("*") if block else ""
    per_row = environment in _WORD_ROW_NUMBER_ENVIRONMENTS
    suppressions = {
        match.start(): match.end() for match in commands if match.group() in (r"\notag", r"\nonumber")
    } if per_row else {}
    # The sole array form also occurs in older imported material.
    at_root = per_row or environment in _WORD_DISPLAY_WRAPPERS | {"array", "multline"}
    start, end = block.span("body") if at_root else (0, len(scan))
    edits: list[tuple[int, int]] = []
    labels: list[str | None] = []
    environments: list[str] = []
    depth = 0
    row_start = start
    cursor = start
    current_label = None
    found_tags = 0
    for token in _TABULAR_TOKEN.finditer(scan, start, end):
        position = token.start()
        if position < cursor:
            continue
        if token["edge"] == "begin":
            environments.append(token["environment"])
        elif token["edge"] == "end":
            if not environments or environments.pop() != token["environment"]:
                return None
        elif token["brace"]:
            depth += 1 if token["brace"] == "{" else -1
            if depth < 0:
                return None
        elif depth or environments:
            continue
        elif token["row"] and per_row:
            labels.append(current_label)
            current_label = None
            row_start = token.end()
        elif position in tags:
            argument = _WORD_TAG_ARGUMENT.match(scan, tags[position], end)
            group = _read_latex_group(formula, argument.end() - 1) if argument else None
            if current_label is not None or group is None or group[1] > end:
                return None
            value = " ".join(group[0].split())
            if not value or not _WORD_PLAIN_TAG.fullmatch(value):
                return None
            current_label = value if argument["star"] else f"({value})"
            cursor = group[1]
            edits.append((position, cursor))
            found_tags += 1
        elif position in suppressions:
            cursor = suppressions[position]
            edits.append((position, cursor))
    if depth or environments or found_tags != len(tags):
        return None
    if not per_row or current_label is not None or scan[row_start:end].strip():
        labels.append(current_label)
    chunks = []
    cursor = 0
    for start, end in edits:
        # Leave a TeX control-word boundary if the tag was between two atoms.
        chunks.extend((formula[cursor:start], " "))
        cursor = end
    chunks.append(formula[cursor:])
    return WordEquationTags("".join(chunks).strip(), tuple(labels))


def tokenize_mixed_content(text: str) -> list[str | MathToken | BlankToken | MathBoundaryIssue]:
    """Split mixed Word content, including formulas that need review."""
    from mathbank.fillin_placeholders import normalize_fillin_placeholder_clusters
    source = normalize_school_math_symbols(normalize_fillin_placeholder_clusters(text or ""), target="word")
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    tokens: list[str | MathToken | BlankToken | MathBoundaryIssue] = []

    def append_parts(value: str, *, display: bool | None = None) -> None:
        parts = value.split(r"\fillin")
        for index, part in enumerate(parts):
            if display is None:
                if part:
                    tokens.append(part)
            elif part.strip():
                tokens.append(MathToken(part.strip(), display))
            if index + 1 < len(parts):
                tokens.append(BlankToken())

    cursor = 0
    for span in iter_word_math_spans(source):
        append_parts(source[cursor:span.start])
        if span.issue:
            tokens.append(MathBoundaryIssue(span.latex, span.issue))
        else:
            append_parts(_normalize_formula(span.latex), display=span.display)
        cursor = span.end
    append_parts(source[cursor:])
    return tokens


def _extract_formulas(texts: Iterable[str]) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for token in tokenize_mixed_content(text):
            if isinstance(token, MathToken) and token.latex and token.latex not in seen:
                values.append(token.latex)
                seen.add(token.latex)
    return values


def _word_formula_sources(source: str) -> list[str]:
    """Collect the same nested item/cell math that the document will render."""
    values: list[str] = []
    for kind, first, second in _split_content_segments(source):
        if kind == "list":
            for item in first.items:
                if item.label is not None:
                    values.append(item.label)
                values.extend(_word_formula_sources(item.content))
        elif kind == "markdown_table":
            for table in find_markdown_tables(first):
                values.extend(
                    part for row in (table.header, *table.rows) for cell in row
                    for literal, part in _markdown_cell_parts(normalize_table_cell_math(cell))
                    if not literal
                )
        elif kind == "table":
            values.extend(_parse_table_cell(cell).text for row in _split_tabular_rows(second) for cell in row)
        else:
            values.extend((first, second))
    return values


def _markdown_cell_parts(value: str) -> list[tuple[bool, str]]:
    """Separate literal code from math-bearing text in a Markdown cell."""
    parts: list[tuple[bool, str]] = []
    math_ends = {span.start: span.end for span in iter_word_math_spans(value)}
    cursor = copied = 0
    while cursor < len(value):
        if cursor in math_ends:
            cursor = math_ends[cursor]
            continue
        code = re.match(r"(`+)(.*?)\1", value[cursor:])
        verb = re.match(
            r"\\(?:verb|Verb|lstinline)\*?(?:\[[^]\n]*\])?"
            r"(?P<sep>[^\w\s{])(?P<body>.*?)\1", value[cursor:])
        match = code or verb
        if match:
            if copied < cursor:
                parts.append((False, value[copied:cursor]))
            parts.append((True, code[2] if code else verb["body"]))
            cursor = copied = cursor + match.end()
        else:
            cursor += 1
    if copied < len(value):
        parts.append((False, value[copied:]))
    return parts

def _split_tabular_rows(body: str) -> list[list[str]]:
    """Split outer table separators while preserving nested TeX and literal source."""
    scan = _mask_literals(body, tex_comments=False)
    rows: list[list[str]] = []
    row: list[str] = []
    cell_parts: list[str] = []
    environments: list[str] = []
    depth = 0
    start = 0
    for token in _TABULAR_TOKEN.finditer(scan):
        edge, environment, brace = token["edge"], token["environment"], token["brace"]
        if edge == "begin":
            environments.append(environment)
        elif edge == "end" and environments and environments[-1] == environment:
            environments.pop()
        elif brace == "{":
            depth += 1
        elif brace == "}":
            depth = max(0, depth - 1)
        elif not (depth or environments) and token.lastgroup in {"row", "cell", "rule"}:
            cell_parts.append(body[start:token.start()])
            start = token.end()
            if token["rule"]:
                continue
            row.append("".join(cell_parts).strip())
            cell_parts.clear()
            if token["row"]:
                if len(row) > 1 or row[0]:
                    rows.append(row)
                row = []
    cell_parts.append(body[start:])
    row.append("".join(cell_parts).strip())
    if len(row) > 1 or row[0]:
        rows.append(row)
    return rows

__all__ = [
    '_split_content_segments',
    '_read_latex_group',
    '_parse_leading_table_command',
    '_parse_table_cell',
    '_find_pandoc',
    '_normalize_formula',
    '_WORD_EXAMZH_CONSTANTS',
    '_WORD_FORMULA_COMMAND',
    '_WORD_FORMULA_LITERAL_COMMANDS',
    '_prepare_word_formula',
    '_has_formula_tag',
    '_extract_word_equation_tags',
    'tokenize_mixed_content',
    '_extract_formulas',
    '_word_formula_sources',
    '_markdown_cell_parts',
    '_split_tabular_rows',
]
