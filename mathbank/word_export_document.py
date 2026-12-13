"""Word ZIP packaging, content-source metadata and top-level document build."""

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
from .word_export_omml import *
from .word_export_builder import *

def create_word_bundle_zip(title: str, main_docx_bytes: bytes, ans_docx_bytes: bytes) -> bytes:
    """Create an in-memory ZIP package containing the clean exam DOCX and the answers DOCX."""
    safe_title = re.sub(r'[/\\?%*:|"<>]', "_", title.strip()) or "试卷"
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{safe_title}.docx", main_docx_bytes)
        zf.writestr(f"{safe_title}_含答案与解析.docx", ans_docx_bytes)
        for filename, data in content_source_export_files().items():
            zf.writestr(filename, data)
    return zip_buffer.getvalue()

def _with_content_sources_docx_property(data: bytes, notice: str) -> bytes:
    """Set one scoped custom property without resaving Word content or styles."""
    custom_ns = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
    values_ns = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
    rels_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    types_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    relationship_type = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
    content_type = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
    fmtid = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"
    property_name = "MathBankContentSources"
    with zipfile.ZipFile(BytesIO(data)) as source:
        relationships = etree.fromstring(source.read("_rels/.rels"))
        candidates = [node for node in relationships if node.get("Type") == relationship_type]
        if len(candidates) > 1:
            raise WordExportError("Word 自定义属性关系不唯一，不能安全附加来源说明。")
        updates = {}
        if candidates:
            relation = candidates[0]
            target = relation.get("Target", "")
            part = posixpath.normpath(target.lstrip("/"))
            if relation.get("TargetMode") == "External" or "\\" in target or ":" in target or part in {".", ".."} or part.startswith("../"):
                raise WordExportError("Word 自定义属性路径无效。")
        else:
            part = "docProps/custom.xml"
            ids = {node.get("Id") for node in relationships}
            number = 1
            while f"rId{number}" in ids:
                number += 1
            etree.SubElement(relationships, f"{{{rels_ns}}}Relationship", Id=f"rId{number}", Type=relationship_type, Target=part)
            updates["_rels/.rels"] = etree.tostring(relationships, encoding="UTF-8", xml_declaration=True, standalone=True)

        if part in source.namelist():
            properties = etree.fromstring(source.read(part))
            if properties.tag != f"{{{custom_ns}}}Properties":
                raise WordExportError("Word 自定义属性结构无效。")
        else:
            properties = etree.Element(f"{{{custom_ns}}}Properties", nsmap={None: custom_ns, "vt": values_ns})
        owned = [node for node in properties if node.get("name") == property_name]
        current = owned[0] if owned else None
        exact = (len(owned) == 1 and len(current) == 1 and current[0].tag == f"{{{values_ns}}}lpwstr"
                 and current[0].text == notice and current.get("fmtid") == fmtid)
        if not exact:
            ids = {node.get("pid") for node in properties if node not in owned}
            pid = current.get("pid") if current is not None else None
            if not pid or not pid.isdigit() or int(pid) < 2 or pid in ids:
                pid = str(max([1, *(int(value) for value in ids if value and value.isdigit())]) + 1)
            if current is None:
                current = etree.SubElement(properties, f"{{{custom_ns}}}property")
            for duplicate in owned[1:]:
                properties.remove(duplicate)
            for child in list(current):
                current.remove(child)
            current.set("fmtid", fmtid)
            current.set("pid", pid)
            current.set("name", property_name)
            etree.SubElement(current, f"{{{values_ns}}}lpwstr").text = notice
            updates[part] = etree.tostring(properties, encoding="UTF-8", xml_declaration=True, standalone=True)

        types = etree.fromstring(source.read("[Content_Types].xml"))
        overrides = [node for node in types if node.get("PartName") == "/" + part]
        if not overrides:
            etree.SubElement(types, f"{{{types_ns}}}Override", PartName="/" + part, ContentType=content_type)
            updates["[Content_Types].xml"] = etree.tostring(types, encoding="UTF-8", xml_declaration=True, standalone=True)
        elif overrides[0].get("ContentType") != content_type:
            overrides[0].set("ContentType", content_type)
            updates["[Content_Types].xml"] = etree.tostring(types, encoding="UTF-8", xml_declaration=True, standalone=True)
        if not updates:
            return data
        result = BytesIO()
        with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as output:
            output.comment = source.comment
            for info in source.infolist():
                output.writestr(info, updates.pop(info.filename, source.read(info.filename)))
            for name, payload in updates.items():
                output.writestr(name, payload)
        return result.getvalue()

def _resolve_image_paths(values: Iterable[str], uploads_dir: str | Path | None) -> list[Path]:
    root = Path(uploads_dir) if uploads_dir else None
    paths: list[Path] = []
    seen: set[str] = set()
    for value in values:
        basename = Path(value).name
        if not basename or basename in seen:
            continue
        seen.add(basename)
        candidate = root / basename if root else Path(value)
        if root:
            from mathbank.tiered_storage import hydrate
            hydrate(candidate)
        if candidate.exists():
            paths.append(candidate)
    return paths


def _prepare_question(item: dict, uploads_dir: str | Path | None) -> PreparedQuestion:
    question = dict(item.get("question", {}) or {})
    question["content"] = strip_source_attribution_comment(question.get("content", "") or "")
    content, _ = split_image_anchors(question.get("content", "") or "")
    choices: list[str] = []
    match = CHOICES_PATTERN.search(content)
    if match:
        stem = (content[: match.start()] + content[match.end() :]).strip()
        choices = [part.strip() for part in re.split(r"\\item\b", match.group(1)) if part.strip()]
    else:
        stem_lines: list[str] = []
        for line in content.splitlines():
            option = re.match(r"^\s*[-*]?\s*[A-D][\.、]\s*(.*)$", line)
            if option:
                choices.append(option.group(1).strip())
            else:
                stem_lines.append(line)
        stem = "\n".join(stem_lines).strip()
    stem = re.sub(r"\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\}", "", stem).strip()
    answer = question.get("answer_markdown", "") or ""
    answer_clean = re.sub(r"\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\}", "", answer).strip()
    content_images = [match.group("path") for match in IMAGE_PATTERN.finditer(question["content"])]
    answer_images = [match.group("path") for match in IMAGE_PATTERN.finditer(answer_clean)]
    # image_paths also contains answer assets. Only unreferenced legacy assets
    # may fall back to detached question figures; answer-only assets must not.
    content_image_names = {Path(path).name for _, _, path in image_reference_spans(
        question["content"], local_only=False)}
    answer_image_names = {Path(path).name for _, _, path in image_reference_spans(
        answer, local_only=False)}
    answer_assets = question.get("answer_tikz_assets", [])
    if isinstance(answer_assets, list):
        answer_image_names.update(
            Path(str(asset["image_path"])).name for asset in answer_assets
            if isinstance(asset, dict) and asset.get("image_path")
        )
    answer_only_names = answer_image_names - content_image_names
    stored = question.get("image_paths", [])
    question_images = []
    if isinstance(stored, list):
        question_images.extend(str(value) for value in stored
                               if Path(str(value)).name not in answer_only_names)
    question_images.extend(content_images)
    solution_space = item_solution_space_cm(item, question)
    return PreparedQuestion(
        question=question,
        score=int(item.get("score", 5)),
        stem=stem,
        choices=choices,
        answer=answer_clean,
        images=_resolve_image_paths(question_images, uploads_dir),
        answer_images=_resolve_image_paths(answer_images, uploads_dir),
        solution_space=solution_space,
        solution_lines=solution_space_line_count(item),
    )


def build_word_document(
    title: str,
    subtitle: str,
    paper_type: str,
    questions_data: list,
    *,
    include_answers: bool = False,
    show_secret: bool = True,
    show_notice: bool = True,
    uploads_dir: str | Path | None = None,
    question_types: list | None = None,
    section_order: list | None = None,
) -> tuple[bytes, dict]:
    """Build an A4 editable DOCX and return bytes plus conversion diagnostics."""
    prepared = [_prepare_question(item, uploads_dir) for item in questions_data]
    diagnostics = WordExportDiagnostics(answer_card_omitted=(paper_type == "exam_19"))
    if diagnostics.answer_card_omitted:
        diagnostics.warnings.append("Word 版本仅导出试卷正文，不包含答题卡。")

    formula_sources: list[str] = []
    for item in prepared:
        formula_sources.extend((item.stem, item.answer, *item.choices))
    table_formula_sources: list[str] = []
    for source in formula_sources:
        table_formula_sources.extend(_word_formula_sources(source))
    formulas = _extract_formulas(table_formula_sources)
    converter = PandocOmmlConverter()
    omml_map = converter.convert_many(formulas)
    if formulas and not converter.pandoc_path:
        diagnostics.warnings.append("未检测到 Pandoc，公式将尝试转为清晰图片。")
    elif len(omml_map) < len(formulas):
        diagnostics.warnings.append("少数公式无法转为 Word 原生公式，已尝试清晰图片兜底。")

    builder = WordExamBuilder(omml_map, diagnostics)
    total_score = sum(item.score for item in prepared)
    builder.add_title_block(
        title,
        subtitle,
        len(prepared),
        total_score,
        paper_type,
        show_secret,
        show_notice,
    )

    grouped: dict[str, list[PreparedQuestion]] = {}
    for item in prepared:
        q_type = item.question.get("question_type", "single_choice")
        grouped.setdefault(q_type, []).append(item)

    number_by_object: dict[int, int] = {}
    ordered_items: list[PreparedQuestion] = []
    next_number = 1
    section_index = 0
    labels = custom_type_labels(question_types)
    for q_type in paper_type_order(grouped, paper_type, question_types, section_order):
        items = grouped.get(q_type, [])
        if not items:
            continue
        ordered_items.extend(items)
        section_index += 1
        builder.add_section_heading(q_type, items, paper_type, section_index, labels)
        current = EXAM_19_STARTS[q_type] if paper_type == "exam_19" else next_number
        for item in items:
            number_by_object[id(item)] = current
            builder.add_question(item, current)
            current += 1
        if paper_type != "exam_19":
            next_number = current

    if include_answers:
        answer_items = prepared if paper_type == "exam_19" else ordered_items
        ordered_numbers = [number_by_object.get(id(item), index + 1) for index, item in enumerate(answer_items)]
        builder.add_answers(answer_items, ordered_numbers, title)

    output = _with_content_sources_docx_property(builder.save_bytes(), content_sources_notice())
    if diagnostics.fallback_formulas:
        diagnostics.warnings.append(f"{diagnostics.fallback_formulas} 处公式以图片保真，不能在 Word 中直接编辑。")
    if diagnostics.failed_formulas:
        diagnostics.warnings.append(f"{diagnostics.failed_formulas} 处公式未能转换，文档中已用红字标出。")
    return output, diagnostics.to_dict()

__all__ = [
    'create_word_bundle_zip',
    '_with_content_sources_docx_property',
    '_resolve_image_paths',
    '_prepare_question',
    'build_word_document',
]
