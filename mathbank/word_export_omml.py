"""Pandoc OMML conversion, Word table styles and formula fallbacks."""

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
from .word_export_parse import *

def _decode_markdown_cell_pipes(value: str) -> str:
    parts: list[str] = []
    copied = 0
    for span in iter_word_math_spans(value):
        parts.extend((value[copied:span.start].replace(r"\|", "|"), value[span.start:span.end]))
        copied = span.end
    parts.append(value[copied:].replace(r"\|", "|"))
    return "".join(parts)


def _omml_matrix_column(alignment: str):
    column = OxmlElement("m:mc")
    properties = OxmlElement("m:mcPr")
    count = OxmlElement("m:count")
    count.set(qn("m:val"), "1")
    justification = OxmlElement("m:mcJc")
    justification.set(qn("m:val"), alignment)
    properties.extend((count, justification))
    column.append(properties)
    return column


def _set_omml_alignment_columns(omml) -> None:
    """Use explicit native math columns for viewers that center equation-array rows."""
    array = omml.find(qn("m:eqArr"))
    if array is None:
        return

    rows = []
    run_tag, text_tag = qn("m:r"), qn("m:t")
    for row in array.findall(qn("m:e")):
        cells = [[]]
        for child in row:
            # Texmath emits bare ampersand runs for alignment points. Literal
            # \& has run properties and must remain part of its cell.
            if child.tag == run_tag and len(child) == 1 and child[0].tag == text_tag and child[0].text == "&":
                cells.append([])
            else:
                cells[-1].append(child)
        rows.append(cells)
    column_count = max(map(len, rows), default=0)
    if column_count < 2:
        return

    matrix = OxmlElement("m:m")
    properties = OxmlElement("m:mPr")
    matrix.append(properties)
    for name, value in (("plcHide", "1"), ("cGpRule", "3"), ("cGp", "0")):
        prop = OxmlElement(f"m:{name}")
        prop.set(qn("m:val"), value)
        properties.append(prop)
    columns = OxmlElement("m:mcs")
    properties.append(columns)
    for index in range(column_count):
        columns.append(_omml_matrix_column("left" if index % 2 else "right"))
    for cells in rows:
        row = OxmlElement("m:mr")
        for nodes in cells + [[]] * (column_count - len(cells)):
            cell = OxmlElement("m:e")
            if nodes:
                cell.extend(nodes)
            else:
                blank_run = OxmlElement("m:r")
                blank_text = OxmlElement("m:t")
                blank_text.text = "\u00a0"
                blank_run.append(blank_text)
                cell.append(blank_run)
            row.append(cell)
        matrix.append(row)
    omml.replace(array, matrix)


def _append_omml_row_labels(omml, labels: tuple[str | None, ...]) -> bool:
    """Attach each label to its own native equation row after conversion."""
    matrix = omml.find(qn("m:m"))
    if matrix is None or len(omml) != 1:
        return False
    rows = matrix.findall(qn("m:mr"))
    columns = matrix.find(f"{qn('m:mPr')}/{qn('m:mcs')}")
    if columns is None or len(rows) != len(labels):
        return False
    columns.append(_omml_matrix_column("right"))
    for row, label in zip(rows, labels, strict=True):
        cell = OxmlElement("m:e")
        run = OxmlElement("m:r")
        properties = OxmlElement("m:rPr")
        properties.append(OxmlElement("m:nor"))
        style = OxmlElement("m:sty")
        style.set(qn("m:val"), "p")
        properties.append(style)
        text = OxmlElement("m:t")
        text.set(qn("xml:space"), "preserve")
        text.text = "\u2003" + label if label else "\u00a0"
        run.extend((properties, text))
        cell.append(run)
        row.append(cell)
    return True


class PandocOmmlConverter:
    """Batch-convert LaTeX to OMML with editable display or row labels."""

    def __init__(self, pandoc_path: str | None = None):
        self.pandoc_path = pandoc_path or _find_pandoc()

    def convert_many(self, formulas: Iterable[str]) -> dict[str, bytes | NumberedWordEquation]:
        unique = [
            formula for formula in dict.fromkeys(formulas)
            if formula and (not _has_formula_tag(formula) or _extract_word_equation_tags(formula) is not None)
        ]
        if not unique or not self.pandoc_path:
            return {}
        converted: dict[str, bytes | NumberedWordEquation] = {}
        self._convert_chunk(unique, converted)
        return converted

    def _convert_chunk(self, formulas: list[str], output: dict[str, bytes | NumberedWordEquation]) -> None:
        if not formulas:
            return
        result = self._run_pandoc(formulas)
        output.update(result)
        missing = [item for item in formulas if item not in result]
        if not missing or len(formulas) == 1:
            return
        midpoint = max(1, len(missing) // 2)
        self._convert_chunk(missing[:midpoint], output)
        self._convert_chunk(missing[midpoint:], output)

    def _run_pandoc(self, formulas: list[str]) -> dict[str, bytes | NumberedWordEquation]:
        markdown_parts: list[str] = []
        markers: dict[str, tuple[str, WordEquationTags | None]] = {}
        for index, formula in enumerate(formulas):
            numbering = None
            if _has_formula_tag(formula):
                numbering = _extract_word_equation_tags(formula)
                if numbering is None:
                    continue
            convertible = numbering.formula if numbering else formula
            marker = f"MBFORMULA{index:06d}"
            markers[marker] = (formula, numbering)
            markdown_parts.extend((marker, "", f"$${_prepare_word_formula(convertible)}$$", ""))
        if not markers:
            return {}
        with tempfile.TemporaryDirectory(prefix="mathbank_word_math_") as temp_dir:
            temp_path = Path(temp_dir)
            source_path = temp_path / "formulas.md"
            docx_path = temp_path / "formulas.docx"
            source_path.write_text("\n".join(markdown_parts), encoding="utf-8")
            try:
                completed = subprocess.run(
                    [
                        str(self.pandoc_path),
                        "-f",
                        "markdown+tex_math_dollars",
                        "-t",
                        "docx",
                        str(source_path),
                        "-o",
                        str(docx_path),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=WORD_CONVERSION_TIMEOUT_SECONDS,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                return {}
            if completed.returncode != 0 or not docx_path.exists():
                return {}
            with zipfile.ZipFile(docx_path, "r") as archive:
                xml_data = archive.read("word/document.xml")

        root = parse_xml(xml_data)
        paragraphs = root.xpath(".//w:body/w:p")
        result: dict[str, bytes | NumberedWordEquation] = {}
        pending: tuple[str, WordEquationTags | None] | None = None
        for paragraph in paragraphs:
            plain_text = "".join(paragraph.xpath(".//w:t/text()"))
            if plain_text in markers:
                pending = markers[plain_text]
                continue
            if pending:
                math_nodes = paragraph.xpath(".//m:oMath")
                if len(math_nodes) == 1 and not plain_text.strip():
                    formula, numbering = pending
                    pending = None
                    omml = math_nodes[0]
                    block = _WORD_ENV_BLOCK.fullmatch(formula)
                    if block and block["name"].rstrip("*") in _WORD_ALIGNED_ENVIRONMENTS:
                        _set_omml_alignment_columns(omml)
                    if numbering and len(numbering.labels) > 1:
                        if not _append_omml_row_labels(omml, numbering.labels):
                            continue
                    xml = etree.tostring(omml)
                    label = numbering.labels[0] if numbering and len(numbering.labels) == 1 else None
                    result[formula] = NumberedWordEquation(xml, label) if label else xml
                elif math_nodes or plain_text.strip():
                    pending = None
        return result


def _set_cell_margins(cell, top=70, start=70, bottom=70, end=70) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for name, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{name}"))
        if node is None:
            node = OxmlElement(f"w:{name}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def _set_table_borders(table, color: str | None = None, size: int = 4) -> None:
    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = borders.find(qn(f"w:{edge}"))
        if tag is None:
            tag = OxmlElement(f"w:{edge}")
            borders.append(tag)
        tag.set(qn("w:val"), "nil" if color is None else "single")
        if color:
            tag.set(qn("w:color"), color)
            tag.set(qn("w:sz"), str(size))


def _set_cell_width(cell, width_twips: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.first_child_found_in("w:tcW")
    if tc_w is None:
        tc_w = OxmlElement("w:tcW")
        tc_pr.append(tc_w)
    tc_w.set(qn("w:w"), str(width_twips))
    tc_w.set(qn("w:type"), "dxa")


def _set_table_geometry(table, column_widths: list[int]) -> None:
    """Apply matching fixed DXA geometry to the table, grid, and cells."""

    total_width = sum(column_widths)
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.first_child_found_in("w:tblW")
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(total_width))
    tbl_w.set(qn("w:type"), "dxa")

    layout = tbl_pr.first_child_found_in("w:tblLayout")
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tbl_pr.append(layout)
    layout.set(qn("w:type"), "fixed")

    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in column_widths:
        grid_col = OxmlElement("w:gridCol")
        grid_col.set(qn("w:w"), str(width))
        grid.append(grid_col)

    for row in table.rows:
        for index, cell in enumerate(row.cells):
            _set_cell_width(cell, column_widths[min(index, len(column_widths) - 1)])


def _prevent_row_split(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    if tr_pr.find(qn("w:cantSplit")) is None:
        tr_pr.append(OxmlElement("w:cantSplit"))


def _repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = tr_pr.find(qn("w:tblHeader"))
    if header is None:
        header = OxmlElement("w:tblHeader")
        tr_pr.append(header)
    header.set(qn("w:val"), "true")


def _set_rfonts(r_pr, cjk_font: str, latin_font: str) -> None:
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), latin_font)
    r_fonts.set(qn("w:hAnsi"), latin_font)
    r_fonts.set(qn("w:cs"), latin_font)
    r_fonts.set(qn("w:eastAsia"), cjk_font)


def _set_run_font(
    run,
    size: float = BODY_FONT_SIZE,
    bold: bool = False,
    color: RGBColor | None = None,
    cjk_font: str = CJK_BODY_FONT,
    latin_font: str = LATIN_FONT,
) -> None:
    run.font.name = latin_font
    run.font.size = Pt(size)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    r_pr = run._element.get_or_add_rPr()
    _set_rfonts(r_pr, cjk_font, latin_font)


def _clean_plain_text(text: str) -> str:
    value = text or ""
    value = IMAGE_PATTERN.sub("", value)
    value = re.sub(r"\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\}", "", value)
    value = re.sub(r"\\begin\{(?:center|table|figure)\}", "", value)
    value = re.sub(r"\\end\{(?:center|table|figure)\}", "", value)
    value = re.sub(r"\\centering\b", "", value)
    value = re.sub(r"\\(?:textbf|mathbf|mathrm|operatorname)\{([^{}]*)\}", r"\1", value)
    value = re.sub(r"\\(?:quad|qquad)\b|\\[,;!]", " ", value)
    value = value.replace(r"\%", "%").replace(r"\_", "_")
    if r"\$" in value or r"\textdollar" in value:
        pieces = []
        cursor = 0
        for match in _WORD_TEXT_DOLLAR.finditer(mask_word_math_literals(value)):
            if match.group() != r"\\":
                pieces.extend((value[cursor:match.start()], "$"))
                cursor = match.end()
        pieces.append(value[cursor:])
        value = "".join(pieces)
    value = value.replace("\\\\", "\n")
    return value


def _omml_character_style(char: str, previous: str = "p") -> str:
    """Return Word's semantic math style for one visible character."""
    category = unicodedata.category(char)
    if category.startswith("M"):
        return previous
    if category.startswith("L"):
        name = unicodedata.name(char, "")
        if "LATIN" in name or "GREEK" in name or "MATHEMATICAL" in name:
            return "i"
    return "p"


def _set_omml_variable_font(math_run, style: str) -> None:
    """Apply the exam's Times New Roman variable face to one OMML run."""
    if style not in {"i", "bi"}:
        return
    math_r_pr = math_run.find(qn("m:rPr"))
    if math_r_pr is not None and math_r_pr.find(qn("m:scr")) is not None:
        return
    if math_r_pr is None:
        math_r_pr = OxmlElement("m:rPr")
        math_run.insert(0, math_r_pr)
    if math_r_pr.find(qn("m:nor")) is None:
        normal_text = OxmlElement("m:nor")
        style_node = math_r_pr.find(qn("m:sty"))
        if style_node is None:
            math_r_pr.append(normal_text)
        else:
            math_r_pr.insert(math_r_pr.index(style_node), normal_text)
    word_r_pr = math_run.find(qn("w:rPr"))
    if word_r_pr is None:
        word_r_pr = OxmlElement("w:rPr")
        insertion_index = math_run.index(math_r_pr) + 1
        math_run.insert(insertion_index, word_r_pr)
    run_fonts = word_r_pr.find(qn("w:rFonts"))
    if run_fonts is None:
        run_fonts = OxmlElement("w:rFonts")
        word_r_pr.insert(0, run_fonts)
    for attribute in ("w:ascii", "w:hAnsi", "w:cs"):
        run_fonts.set(qn(attribute), LATIN_FONT)
    if word_r_pr.find(qn("w:i")) is None:
        word_r_pr.append(OxmlElement("w:i"))
    if word_r_pr.find(qn("w:iCs")) is None:
        word_r_pr.append(OxmlElement("w:iCs"))
    if style == "bi" and word_r_pr.find(qn("w:b")) is None:
        word_r_pr.append(OxmlElement("w:b"))


def _set_native_omml_run_styles(omml) -> None:
    """Make Word's plain/italic math semantics explicit without setting fonts.

    Pandoc leaves letters and digits without ``m:sty`` because Microsoft Word
    infers their usual math style.  WPS for Mac instead treats every unmarked
    run as italic, so even numerals appear slanted.  Split mixed runs when
    necessary and mark Latin/Greek variables italic while keeping numerals,
    punctuation, operators and CJK text plain.  Existing Pandoc styles (for
    operators, ``\\mathrm``, functions and special alphabets) are preserved.
    """
    for math_run in list(omml.iter(qn("m:r"))):
        math_r_pr = math_run.find(qn("m:rPr"))
        if math_r_pr is not None and len(math_r_pr):
            style_node = math_r_pr.find(qn("m:sty"))
            if style_node is not None:
                _set_omml_variable_font(math_run, style_node.get(qn("m:val"), ""))
            continue
        text_node = math_run.find(qn("m:t"))
        if text_node is None or not text_node.text:
            continue

        groups: list[tuple[str, str]] = []
        previous_style = "p"
        for char in text_node.text:
            style = _omml_character_style(char, previous_style)
            previous_style = style
            if groups and groups[-1][0] == style:
                groups[-1] = (style, groups[-1][1] + char)
            else:
                groups.append((style, char))

        parent = math_run.getparent()
        if parent is None:
            continue
        insertion_index = parent.index(math_run)
        for offset, (style, value) in enumerate(groups):
            styled_run = copy.deepcopy(math_run)
            styled_r_pr = styled_run.find(qn("m:rPr"))
            if styled_r_pr is None:
                styled_r_pr = OxmlElement("m:rPr")
                styled_run.insert(0, styled_r_pr)
            style_node = OxmlElement("m:sty")
            style_node.set(qn("m:val"), style)
            styled_r_pr.append(style_node)
            if style == "i":
                # Traditional Chinese exam papers conventionally use Times
                # New Roman Italic for Latin/Greek variables.  Restrict the
                # direct font to variable runs only: applying it to numerals
                # caused WPS for Mac to hide choice contents until equations
                # were manually rebuilt as "Professional" format.
                _set_omml_variable_font(styled_run, style)
            styled_run.find(qn("m:t")).text = value
            parent.insert(insertion_index + offset, styled_run)
        parent.remove(math_run)


def _append_omml(paragraph, xml_bytes: bytes) -> None:
    """Append Pandoc's native OMML without rewriting individual math runs.

    Word for Mac can hide otherwise valid digits and symbols when a converter
    adds direct ``w:rPr`` formatting to every ``m:r``.  Keeping Pandoc's
    minimal OMML lets Word apply the document math font and paragraph size in
    the same way as an equation created through Word's own equation editor.
    """
    omml = copy.deepcopy(parse_xml(xml_bytes))
    _set_native_omml_run_styles(omml)
    paragraph._p.append(omml)


def _formula_fallback_png(formula: str) -> bytes | None:
    xelatex = shutil.which("xelatex")
    if not xelatex:
        return None
    prepared_formula = _prepare_word_formula(formula)
    block = _WORD_ENV_BLOCK.fullmatch(prepared_formula)
    if block and block["name"] in STANDALONE_ENVIRONMENTS:
        display_formula = prepared_formula
    elif _has_formula_tag(formula):
        display_formula = rf"\begin{{equation*}}{prepared_formula}\end{{equation*}}"
    else:
        display_formula = None
    if display_formula:
        math_source = rf"\begin{{minipage}}{{4.8in}}{display_formula}\end{{minipage}}"
    else:
        math_source = rf"$\displaystyle {prepared_formula}$"
    tex = rf"""\documentclass[preview,border=2pt]{{standalone}}
\usepackage{{amsmath,amssymb,mathtools,cancel,extarrows,yhmath}}
\begin{{document}}
{math_source}
\end{{document}}
"""
    with tempfile.TemporaryDirectory(prefix="mathbank_word_fallback_") as temp_dir:
        temp_path = Path(temp_dir)
        tex_path = temp_path / "formula.tex"
        tex_path.write_text(tex, encoding="utf-8")
        try:
            completed = subprocess.run(
                [xelatex, "-interaction=nonstopmode", "-halt-on-error", tex_path.name],
                cwd=temp_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=TIKZ_COMPILE_TIMEOUT_SECONDS,
                check=False,
            )
            pdf_path = temp_path / "formula.pdf"
            if completed.returncode != 0 or not pdf_path.exists() or b"Missing character:" in completed.stdout:
                return None
            import pymupdf as fitz
            from PIL import Image, ImageChops

            with fitz.open(pdf_path) as pdf:
                pixmap = pdf[0].get_pixmap(matrix=fitz.Matrix(_FORMULA_PNG_SCALE, _FORMULA_PNG_SCALE), alpha=False)
                image = Image.open(BytesIO(pixmap.tobytes("png"))).convert("RGB")
            background = Image.new("RGB", image.size, "white")
            bbox = ImageChops.difference(image, background).getbbox()
            if bbox:
                left, top, right, bottom = bbox
                image = image.crop((max(0, left - 8), max(0, top - 6), min(image.width, right + 8), min(image.height, bottom + 6)))
            output = BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
        except Exception:
            return None

__all__ = [
    '_decode_markdown_cell_pipes',
    '_omml_matrix_column',
    '_set_omml_alignment_columns',
    '_append_omml_row_labels',
    'PandocOmmlConverter',
    '_set_cell_margins',
    '_set_table_borders',
    '_set_cell_width',
    '_set_table_geometry',
    '_prevent_row_split',
    '_repeat_table_header',
    '_set_rfonts',
    '_set_run_font',
    '_clean_plain_text',
    '_omml_character_style',
    '_set_omml_variable_font',
    '_set_native_omml_run_styles',
    '_append_omml',
    '_formula_fallback_png',
]
