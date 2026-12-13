"""Word document builder for titles, questions, choices and answers."""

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

class WordExamBuilder:
    def __init__(self, omml_map: dict[str, bytes | NumberedWordEquation], diagnostics: WordExportDiagnostics):
        self.omml_map = omml_map
        self.diagnostics = diagnostics
        self.math_font = MATH_FONT
        self.fallback_cache: dict[str, bytes | None] = {}
        self.doc = Document()
        self._list_abstract_ids: dict[tuple[str, int], int] = {}
        self._configure_document()

    def _configure_document(self) -> None:
        section = self.doc.sections[0]
        section.page_width = Cm(21)
        section.page_height = Cm(29.7)
        # Match the 1-inch geometry used by the LaTeX exam template.
        section.top_margin = Cm(2.54)
        section.bottom_margin = Cm(2.54)
        section.left_margin = Cm(2.54)
        section.right_margin = Cm(2.54)
        section.header_distance = Cm(1.0)
        section.footer_distance = Cm(1.0)

        normal = self.doc.styles["Normal"]
        normal.font.name = LATIN_FONT
        normal.font.size = Pt(BODY_FONT_SIZE)
        _set_rfonts(normal._element.get_or_add_rPr(), CJK_BODY_FONT, LATIN_FONT)
        # Fractions and radicals may exceed a fixed line box. "At least" keeps
        # the normal rhythm while allowing Word to expand formula-heavy lines.
        normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
        normal.paragraph_format.line_spacing = Pt(18)
        normal.paragraph_format.space_after = Pt(0)

        for style_name in ("Title", "Subtitle", "Heading 1", "Heading 2"):
            style = self.doc.styles[style_name]
            style.font.name = LATIN_FONT
            _set_rfonts(style._element.get_or_add_rPr(), CJK_HEADING_FONT, LATIN_FONT)

        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = footer.add_run("第 ")
        _set_run_font(run, 9)
        self._append_field(footer, "PAGE")
        run = footer.add_run(" 页")
        _set_run_font(run, 9)

        settings = self.doc.settings.element
        theme_font_lang = settings.find(qn("w:themeFontLang"))
        if theme_font_lang is None:
            theme_font_lang = OxmlElement("w:themeFontLang")
            settings.append(theme_font_lang)
        theme_font_lang.set(qn("w:val"), "zh-CN")
        theme_font_lang.set(qn("w:eastAsia"), "zh-CN")

        math_pr = settings.find(qn("m:mathPr"))
        if math_pr is None:
            math_pr = OxmlElement("m:mathPr")
            settings.insert(0, math_pr)
        math_font = math_pr.find(qn("m:mathFont"))
        if math_font is None:
            math_font = OxmlElement("m:mathFont")
            math_pr.insert(0, math_font)
        math_font.set(qn("m:val"), self.math_font)

        update_fields = OxmlElement("w:updateFields")
        update_fields.set(qn("w:val"), "true")
        settings.append(update_fields)

    @staticmethod
    def _append_field(paragraph, field_name: str) -> None:
        begin = OxmlElement("w:fldChar")
        begin.set(qn("w:fldCharType"), "begin")
        instruction = OxmlElement("w:instrText")
        instruction.set(qn("xml:space"), "preserve")
        instruction.text = f" {field_name} "
        separate = OxmlElement("w:fldChar")
        separate.set(qn("w:fldCharType"), "separate")
        text_node = OxmlElement("w:t")
        text_node.text = "1"
        end = OxmlElement("w:fldChar")
        end.set(qn("w:fldCharType"), "end")
        for node in (begin, instruction, separate, text_node, end):
            run = OxmlElement("w:r")
            run.append(node)
            paragraph._p.append(run)

    def _mark_formula_failure(self, paragraph, size: float, detail: str) -> None:
        run = paragraph.add_run(f"[公式待核对：{detail}]")
        _set_run_font(run, size, color=RGBColor(192, 0, 0))
        self.diagnostics.failed_formulas += 1

    def _append_numbered_equation(self, paragraph, equation: NumberedWordEquation, size: float, display: bool) -> None:
        separator = "\u2003"
        if (
            display and paragraph._p.getparent().tag == qn("w:body")
            and re.fullmatch(r"(?:\d+\.)?", paragraph.text.strip())
            and not paragraph._p.xpath("./m:oMath | ./w:r/w:drawing")
        ):
            section = self.doc.sections[-1]
            formatting = paragraph.paragraph_format
            width = (
                section.page_width - section.left_margin - section.right_margin
                - (formatting.left_indent or 0) - (formatting.right_indent or 0)
            )
            if width > 0:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                formatting.tab_stops.add_tab_stop(Emu(width // 2), WD_TAB_ALIGNMENT.CENTER)
                formatting.tab_stops.add_tab_stop(Emu(width), WD_TAB_ALIGNMENT.RIGHT)
                paragraph.add_run().add_tab()
                separator = "\t"
        _append_omml(paragraph, equation.omml)
        _set_run_font(paragraph.add_run(separator + equation.label), size)

    def add_mixed(
        self,
        paragraph,
        text: str,
        size: float = BODY_FONT_SIZE,
        *,
        images: list[Path] | None = None,
        max_image_width: float = 4.8,
        max_image_height: float | None = None,
        image_layouts: dict | None = None,
    ) -> None:
        image_by_name = {path.name: path for path in (images or []) if path.exists()}

        def add_text(value: str) -> None:
            for token in tokenize_mixed_content(value):
                if isinstance(token, MathBoundaryIssue):
                    self._mark_formula_failure(paragraph, size, f"{token.reason}，原文 {token.source}")
                    continue
                if isinstance(token, BlankToken):
                    run = paragraph.add_run("\u00a0" * WORD_FILLIN_BLANK_SPACES)
                    _set_run_font(run, size)
                    run.underline = True
                    continue
                if isinstance(token, str):
                    plain = _clean_plain_text(token)
                    # 只有当包含小问换行时才保留 \n 软换行，普通单 \n 替换为空格，保持文本紧贴插图流动 (禁用后行断言)
                    plain_clean = re.sub(r"\n(?!\s*(?:[\(\（][0-9a-zA-Z一二三四五六七八九十]+\s*[\)\）]|[①-⑩]))", " ", plain)
                    chunks = plain_clean.split("\n")
                    for index, chunk in enumerate(chunks):
                        if chunk:
                            run = paragraph.add_run(chunk)
                            _set_run_font(run, size)
                        if index < len(chunks) - 1:
                            paragraph.add_run().add_break()
                    continue
                formula = token.latex
                native = self.omml_map.get(formula)
                if native:
                    if isinstance(native, NumberedWordEquation):
                        self._append_numbered_equation(paragraph, native, size, token.display)
                    else:
                        _append_omml(paragraph, native)
                    self.diagnostics.native_formulas += 1
                    continue
                if formula not in self.fallback_cache:
                    from . import word_export_helper as _facade
                    fallback = getattr(_facade, "_formula_fallback_png", _formula_fallback_png)
                    self.fallback_cache[formula] = fallback(formula)
                image_bytes = self.fallback_cache[formula]
                if image_bytes:
                    run = paragraph.add_run()
                    try:
                        from PIL import Image

                        image = Image.open(BytesIO(image_bytes))
                        if token.display or _has_formula_tag(formula):
                            width = min(max_image_width, image.width / (72 * _FORMULA_PNG_SCALE))
                            if max_image_height is not None:
                                width = min(width, max_image_height * image.width / max(image.height, 1))
                            run.add_picture(BytesIO(image_bytes), width=Inches(width))
                        else:
                            ratio = image.width / max(image.height, 1)
                            height = 0.24 if not token.display else 0.34
                            width = min(6.1, max(0.3, ratio * height))
                            run.add_picture(BytesIO(image_bytes), width=Inches(width), height=Inches(height))
                        self.diagnostics.fallback_formulas += 1
                        continue
                    except Exception:
                        pass
                self._mark_formula_failure(paragraph, size, formula)

        cursor = 0
        original_alignment = paragraph.alignment
        for match in IMAGE_PATTERN.finditer(text or ""):
            add_text((text or "")[cursor:match.start()])
            image_path = image_by_name.get(Path(match.group("path")).name)
            layout = (image_layouts or {}).get(image_key(match.group("path")))
            width, height = max_image_width, 2.8 if max_image_height is None else max_image_height
            if layout:
                if paragraph.runs:
                    next_paragraph = paragraph._parent.add_paragraph()
                    paragraph._p.addnext(next_paragraph._p)
                    paragraph = next_paragraph
                paragraph.alignment = {'left': WD_ALIGN_PARAGRAPH.LEFT, 'center': WD_ALIGN_PARAGRAPH.CENTER, 'right': WD_ALIGN_PARAGRAPH.RIGHT}[layout['align']]
                if layout['size'] in SIZE_CM:
                    cm_width, cm_height = SIZE_CM[layout['size']]
                    width = min(width, cm_width / 2.54)
                    # The compatibility auto height must not truncate an authored
                    # large body image. Explicit cell limits remain authoritative.
                    height = cm_height / 2.54 if max_image_height is None else min(height, cm_height / 2.54)
            if image_path is not None:
                self._add_image(
                    paragraph,
                    image_path,
                    max_width=width,
                    max_height=height,
                )
            else:
                self.diagnostics.missing_images += 1
                self.diagnostics.warnings.append(
                    f"插图无法写入：{Path(match.group('path')).name}"
                )
            cursor = match.end()
            if layout and (text or "")[cursor:].strip():
                next_paragraph = paragraph._parent.add_paragraph()
                paragraph._p.addnext(next_paragraph._p)
                paragraph = next_paragraph
                paragraph.alignment = original_alignment
        add_text((text or "")[cursor:])

    def add_title_block(
        self,
        title: str,
        subtitle: str,
        total_count: int,
        total_score: int,
        paper_type: str,
        show_secret: bool,
        show_notice: bool,
    ) -> None:
        is_exam_style = paper_type in {"exam", "exam_19"}
        if show_secret and is_exam_style:
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(4)
            run = p.add_run("绝密★启用前")
            _set_run_font(run, 10.5, bold=True, cjk_font=CJK_HEADING_FONT)

        title_p = self.doc.add_paragraph()
        title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title_p.paragraph_format.space_before = Pt(2)
        title_p.paragraph_format.space_after = Pt(3)
        run = title_p.add_run(title or "未命名试卷")
        _set_run_font(run, 18, bold=True, cjk_font=CJK_TITLE_FONT)

        if is_exam_style:
            subject_p = self.doc.add_paragraph()
            subject_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            subject_p.paragraph_format.space_before = Pt(2)
            subject_p.paragraph_format.space_after = Pt(4)
            run = subject_p.add_run("数  学")
            _set_run_font(run, 15, bold=True, cjk_font=CJK_TITLE_FONT)

        if subtitle:
            subtitle_p = self.doc.add_paragraph()
            subtitle_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            subtitle_p.paragraph_format.space_before = Pt(2)
            subtitle_p.paragraph_format.space_after = Pt(4)
            run = subtitle_p.add_run(subtitle)
            _set_run_font(run, 12, bold=True, cjk_font=CJK_TITLE_FONT)

        if is_exam_style:
            meta = self.doc.add_paragraph()
            meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
            meta.paragraph_format.space_before = Pt(4)
            meta.paragraph_format.space_after = Pt(6)
            run = meta.add_run(f"本试卷共 {total_count} 题。全卷满分 {total_score} 分。考试用时 120 分钟。")
            _set_run_font(run, 10.5, cjk_font=CJK_BODY_FONT)

            if show_notice:
                notice_head = self.doc.add_paragraph()
                notice_head.alignment = WD_ALIGN_PARAGRAPH.LEFT
                notice_head.paragraph_format.space_before = Pt(6)
                notice_head.paragraph_format.space_after = Pt(2)
                notice_head.paragraph_format.keep_with_next = True
                run = notice_head.add_run("注意事项：")
                _set_run_font(run, 10.5, bold=True, cjk_font=CJK_HEADING_FONT)

                notices = [
                    "1. 答卷前，考生务必将自己的姓名、考生号、考场号、座位号填写在答题卡上。",
                    "2. 回答选择题时，选出每小题答案后，用铅笔把答题卡上对应题目的答案标号涂黑，如需改动，用橡皮擦干净后，再选涂其他答案标号。回答非选择题时，将答案写在答题卡上。写在本试卷上无效。",
                    "3. 考试结束后，将本试卷和答题卡一并交回。",
                ]
                for idx, line in enumerate(notices):
                    p = self.doc.add_paragraph()
                    p.paragraph_format.left_indent = Pt(18)
                    p.paragraph_format.first_line_indent = Pt(-18)
                    p.paragraph_format.space_before = Pt(0)
                    p.paragraph_format.space_after = Pt(2) if idx < len(notices) - 1 else Pt(6)
                    self.add_mixed(p, line, 10.0)

    def add_section_heading(self, q_type: str, items: list[PreparedQuestion], paper_type: str, chinese_index: int, custom_labels: dict[str, str] | None = None) -> None:
        count = len(items)
        section_score = sum(item.score for item in items)
        scores = {item.score for item in items}
        unit_text = f"每小题 {next(iter(scores))} 分，" if len(scores) == 1 else ""
        label = TYPE_LABELS.get(q_type, (custom_labels or {}).get(q_type, q_type))
        if paper_type == "quiz":
            heading = label
        else:
            numerals = "一二三四五六七八九十"
            prefix = numerals[chinese_index - 1] if 0 < chinese_index <= len(numerals) else str(chinese_index)
            heading = f"{prefix}、{label}：本题共 {count} 小题，{unit_text}共 {section_score} 分。"
        p = self.doc.add_paragraph()
        p.paragraph_format.keep_with_next = True
        details = {
            "single_choice": "在每小题给出的四个选项中，只有一项符合题目要求。",
            "multi_choice": "在每小题给出的四个选项中，有多项符合题目要求；有选错项不得分。",
            "detailed_answer": "解答应写出文字说明、证明过程或演算步骤。",
        }
        if paper_type != "quiz" and q_type in details:
            heading = f"{heading} {details[q_type]}"

        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(4)
        run = p.add_run(heading)
        _set_run_font(run, SECTION_FONT_SIZE, bold=True, cjk_font=CJK_BODY_FONT)

    def _usable_page_width_inches(self) -> float:
        section = self.doc.sections[0]
        usable_width = (
            section.page_width - section.left_margin - section.right_margin
        )
        return max(0.1, float(usable_width) / float(Inches(1)))

    def _usable_page_height_inches(self) -> float:
        section = self.doc.sections[0]
        usable_height = (
            section.page_height - section.top_margin - section.bottom_margin
        )
        return max(0.1, float(usable_height) / float(Inches(1)))

    def _detached_figure_width(
        self,
        question: dict,
        *,
        align: str,
        image_count: int,
    ) -> float:
        available_width = self._usable_page_width_inches()
        if align == "right":
            return min(WORD_RIGHT_FIGURE_MAX_WIDTH_INCHES, available_width)

        figure_size = str(question.get("figure_size") or "auto").strip()
        if figure_size == "auto":
            requested_width = (
                WORD_AUTO_SINGLE_FIGURE_WIDTH_INCHES
                if image_count == 1
                else WORD_AUTO_MULTI_FIGURE_WIDTH_INCHES
            )
        else:
            requested_width = WORD_FIGURE_SIZE_WIDTHS_INCHES.get(
                figure_size,
                WORD_AUTO_SINGLE_FIGURE_WIDTH_INCHES
                if image_count == 1
                else WORD_AUTO_MULTI_FIGURE_WIDTH_INCHES,
            )
        return min(requested_width, available_width)

    def _detached_figure_height(self, question: dict) -> float:
        figure_size = str(question.get("figure_size") or "auto").strip()
        requested_height = WORD_FIGURE_SIZE_HEIGHTS_INCHES.get(
            figure_size,
            WORD_AUTO_FIGURE_MAX_HEIGHT_INCHES,
        )
        return min(requested_height, self._usable_page_height_inches())

    @staticmethod
    def _fit_image_dimensions(
        path: Path,
        *,
        max_width: float,
        max_height: float,
    ) -> tuple[float, float]:
        from PIL import Image

        with Image.open(path) as image:
            ratio = image.width / max(image.height, 1)
        width = min(max_width, max_height * ratio)
        return width, width / max(ratio, 0.01)

    def _detached_figure_block_height(
        self,
        paths: list[Path],
        *,
        max_width: float,
        max_height: float,
    ) -> float:
        """Estimate the inline image rows added below a question, in inches."""

        available_width = self._usable_page_width_inches()
        total_height = 0.0
        row_width = 0.0
        row_height = 0.0
        for path in paths:
            width, height = self._fit_image_dimensions(
                path,
                max_width=max_width,
                max_height=max_height,
            )
            if row_width > 0 and row_width + width > available_width:
                total_height += row_height
                row_width = 0.0
                row_height = 0.0
            row_width += width
            row_height = max(row_height, height)
        return total_height + row_height

    def _add_floating_right_image(
        self,
        paragraph,
        path: Path,
        max_width: float = WORD_RIGHT_FIGURE_MAX_WIDTH_INCHES,
        max_height: float = WORD_AUTO_FIGURE_MAX_HEIGHT_INCHES,
    ) -> bool:
        """
        在 Word 题干段落首行插入原生【四周型右侧文字环绕】插图 (Square Text Wrap)。
        文字可享受 75%+ 的完整宽度空间并于插图左侧自然环绕下流，完全避免无边框表格容器截断。
        """
        try:
            width, height = self._fit_image_dimensions(
                path,
                max_width=max_width,
                max_height=max_height,
            )
            run = paragraph.add_run()
            shape = run.add_picture(
                str(path),
                width=Inches(width),
                height=Inches(height),
            )
            inline = shape._inline
            cx = inline.extent.cx
            cy = inline.extent.cy
            doc_pr = inline.docPr
            doc_id = doc_pr.id
            name = doc_pr.name
            graphic_xml = inline.graphic.xml

            anchor_xml = f'''<wp:anchor {nsdecls('wp', 'r', 'a', 'pic', 'c')}
                distT="36000" distB="36000" distL="144000" distR="36000" simplePos="0" relativeHeight="251658240"
                behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
                <wp:simplePos x="0" y="0"/>
                <wp:positionH relativeFrom="margin">
                    <wp:align>right</wp:align>
                </wp:positionH>
                <wp:positionV relativeFrom="paragraph">
                    <wp:align>top</wp:align>
                </wp:positionV>
                <wp:extent cx="{cx}" cy="{cy}"/>
                <wp:effectExtent l="0" t="0" r="0" b="0"/>
                <wp:wrapSquare wrapText="both"/>
                <wp:docPr id="{doc_id}" name="{name}"/>
                <wp:cNvGraphicFramePr>
                    <a:graphicFrameLocks {nsdecls('a')} noChangeAspect="1"/>
                </wp:cNvGraphicFramePr>
                {graphic_xml}
            </wp:anchor>'''

            anchor_node = parse_xml(anchor_xml)
            inline.getparent().replace(inline, anchor_node)
            return True
        except Exception:
            return False

    def add_question(self, item: PreparedQuestion, number: int) -> None:
        align = item.question.get("figure_align") or "right"
        usable_images = [path for path in item.images if path.exists()]
        image_layouts = normalize_image_layouts(item.question.get("image_layouts", {}), item.question.get("content", ""))
        preserve_inline_images = bool(IMAGE_PATTERN.search(item.stem))
        stem_image_names = {
            Path(match.group("path")).name
            for match in IMAGE_PATTERN.finditer(item.stem)
        }
        choice_image_names = {
            Path(match.group("path")).name
            for choice in item.choices for match in IMAGE_PATTERN.finditer(choice)
        }
        anchored_names = stem_image_names | choice_image_names
        inline_images = [path for path in usable_images if path.name in stem_image_names]
        _, tail = split_image_anchors(item.question.get('content', ''))
        tail_names = {Path(m.group("path")).name for m in IMAGE_PATTERN.finditer(tail)}
        detached_images = [path for path in usable_images if path.name not in anchored_names or path.name in tail_names]
        if len(detached_images) > 1 and align == "right":
            align = "center"
        detached_width = self._detached_figure_width(
            item.question,
            align=align,
            image_count=len(detached_images),
        )
        detached_height = self._detached_figure_height(item.question)
        detached_block_height = 0.0
        if detached_images and align in {"bottom_left", "center", "bottom_right"}:
            try:
                detached_block_height = self._detached_figure_block_height(
                    detached_images,
                    max_width=detached_width,
                    max_height=detached_height,
                )
            except Exception:
                detached_block_height = detached_height
        if detached_images and align == "right" and len(detached_images) == 1:
            p = self.doc.add_paragraph()
            self._format_question_paragraph(p, number)
            # 在题干段落首行嵌入四周型右侧文字环绕插图，彻底取消表格容器
            self._add_floating_right_image(
                p,
                detached_images[0],
                max_width=detached_width,
                max_height=detached_height,
            )
            # single_paragraph=True 确保全文在同一个 Word 段落中，使文字平滑紧贴图片四周型环绕！
            self._add_content_blocks(p, item.stem, single_paragraph=not preserve_inline_images, images=inline_images, image_layouts=image_layouts)
        else:
            p = self.doc.add_paragraph()
            self._format_question_paragraph(p, number)
            self._add_content_blocks(p, item.stem, images=inline_images, image_layouts=image_layouts)
            if detached_images:
                fig_p = self.doc.add_paragraph()
                fig_p.alignment = {
                    "bottom_left": WD_ALIGN_PARAGRAPH.LEFT,
                    "bottom_right": WD_ALIGN_PARAGRAPH.RIGHT,
                }.get(align, WD_ALIGN_PARAGRAPH.CENTER)
                for path in detached_images:
                    self._add_image(
                        fig_p,
                        path,
                        max_width=detached_width,
                        max_height=detached_height,
                    )

        if item.choices:
            self.add_choices(item.choices, images=usable_images, image_layouts=image_layouts)

        if is_written_question_type(item.question.get("question_type", "single_choice")) and item.solution_space > 0:
            figure_height_cm = detached_block_height * 2.54 if item.solution_lines is None else 0.0
            remaining = max(0.0, item.solution_space - figure_height_cm)
            step = SOLUTION_LINE_CM if item.solution_lines is not None else 2.0
            # Exact-height blank paragraphs can flow across pages. Paragraph
            # spacing after one empty paragraph may be discarded or overflow.
            while remaining > 0.001:
                chunk = min(step, remaining)
                spacer = self.doc.add_paragraph()
                spacer.paragraph_format.space_before = Pt(0)
                spacer.paragraph_format.space_after = Pt(0)
                spacer.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
                spacer.paragraph_format.line_spacing = Cm(chunk)
                spacer.paragraph_format.keep_together = False
                spacer.paragraph_format.keep_with_next = False
                spacer.paragraph_format.widow_control = False
                remaining -= chunk

    def _format_question_paragraph(self, paragraph, number: int) -> None:
        paragraph.paragraph_format.left_indent = Cm(0)
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.space_before = Pt(3)
        paragraph.paragraph_format.space_after = Pt(4)
        paragraph.paragraph_format.keep_together = True
        run = paragraph.add_run(f"{number}. ")
        _set_run_font(run, BODY_FONT_SIZE, bold=True)

    def _add_content_blocks(
        self,
        first_paragraph,
        content: str,
        parent=None,
        single_paragraph: bool = False,
        images: list[Path] | None = None,
        image_layouts: dict | None = None,
        list_depth: int = 0,
        list_kind_depths: tuple[int, int] = (0, 0),
    ) -> None:
        segments = _split_content_segments(content)
        paragraph = first_paragraph
        has_output = False
        for kind, first_value, second_value in segments:
            if kind == "list":
                self._add_latex_list(
                    first_value, parent=parent, depth=list_depth,
                    images=images, image_layouts=image_layouts,
                    kind_depths=list_kind_depths,
                )
                # A block has introduced sibling paragraphs. Subsequent prose
                # must follow them, including with a floating question image.
                single_paragraph = False
                has_output = True
                continue
            if kind == "markdown_table":
                self.add_markdown_table(
                    first_value, parent=parent, images=images,
                    image_layouts=image_layouts,
                )
                single_paragraph = False
                has_output = True
                continue
            if kind == "table":
                self.add_tabular(
                    first_value,
                    second_value,
                    parent=parent,
                    images=images,
                    image_layouts=image_layouts,
                )
                single_paragraph = False
                has_output = True
                continue

            part = first_value
            if has_output:
                if single_paragraph:
                    paragraph.add_run().add_break()
                else:
                    paragraph = parent.add_paragraph() if parent is not None else self.doc.add_paragraph()
                    if list_depth:
                        paragraph.paragraph_format.left_indent = Cm(0.635 * list_depth)
                        paragraph.paragraph_format.first_line_indent = Cm(0)
                    else:
                        paragraph.paragraph_format.first_line_indent = Cm(0.74)
                    paragraph.paragraph_format.space_after = Pt(2)
            if IMAGE_PATTERN.fullmatch(part.strip()):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            self.add_mixed(paragraph, part, images=images, image_layouts=image_layouts)
            has_output = True

    def _new_list_numbering(self, environment: str, depth: int, kind_depth: int) -> int:
        """Create a fresh native sequence; Word templates otherwise continue it."""
        numbering = self.doc.part.numbering_part.element
        # LaTeX's enumerate and itemize counters nest independently. An
        # enumerate inside itemize still starts with decimal markers.
        shift = (kind_depth - depth) % 4
        key = (environment, shift)
        abstract_id = self._list_abstract_ids.get(key)
        if abstract_id is None:
            abstract_id = max((int(node.get(qn("w:abstractNumId")))
                               for node in numbering.findall(qn("w:abstractNum"))), default=-1) + 1
            abstract = OxmlElement("w:abstractNum")
            abstract.set(qn("w:abstractNumId"), str(abstract_id))
            multilevel = OxmlElement("w:multiLevelType")
            multilevel.set(qn("w:val"), "multilevel")
            abstract.append(multilevel)
            formats = ("decimal", "lowerLetter", "lowerRoman", "upperLetter")
            bullets = ("•", "–", "∗", "·")
            for level in range(9):
                node = OxmlElement("w:lvl")
                node.set(qn("w:ilvl"), str(level))
                placeholder = f"%{level + 1}"
                format_index = (level + shift) % 4
                label = f"({placeholder})" if format_index == 1 else placeholder + "."
                for tag, value in (
                    ("start", "1"),
                    ("numFmt", "bullet" if environment == "itemize" else formats[format_index]),
                    ("lvlText", bullets[format_index] if environment == "itemize" else label),
                    ("suff", "tab"), ("lvlJc", "left"),
                ):
                    child = OxmlElement("w:" + tag)
                    child.set(qn("w:val"), value)
                    node.append(child)
                p_pr = OxmlElement("w:pPr")
                tabs = OxmlElement("w:tabs")
                tab = OxmlElement("w:tab")
                tab.set(qn("w:val"), "num")
                tab.set(qn("w:pos"), str((level + 1) * 360))
                tabs.append(tab)
                p_pr.append(tabs)
                indent = OxmlElement("w:ind")
                indent.set(qn("w:left"), str((level + 1) * 360))
                indent.set(qn("w:hanging"), "360")
                p_pr.append(indent)
                node.append(p_pr)
                abstract.append(node)
            first_num = numbering.find(qn("w:num"))
            if first_num is None:
                numbering.append(abstract)
            else:
                first_num.addprevious(abstract)
            self._list_abstract_ids[key] = abstract_id
        num = numbering.add_num(abstract_id)
        num.add_lvlOverride(ilvl=depth).add_startOverride(1)
        return num.numId

    def _add_latex_list(
        self, block: LatexList, *, parent=None, depth: int = 0,
        images: list[Path] | None = None, image_layouts: dict | None = None,
        kind_depths: tuple[int, int] = (0, 0),
    ) -> None:
        if depth > 8:
            raise WordExportError("Word 列表嵌套超过 9 层，无法保留原生编号。")
        kind_index = 0 if block.environment == "enumerate" else 1
        num_id = self._new_list_numbering(block.environment, depth, kind_depths[kind_index])
        nested_depths = tuple(value + (index == kind_index)
                              for index, value in enumerate(kind_depths))
        target = parent if parent is not None else self.doc
        for item in block.items:
            paragraph = target.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(2)
            if item.label is None:
                num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
                num_pr.get_or_add_ilvl().val = depth
                num_pr.get_or_add_numId().val = num_id
            else:
                # Explicit TeX labels replace the marker without advancing
                # enumerate's counter, so these items have no automatic numPr.
                paragraph.paragraph_format.left_indent = Cm(0.635 * (depth + 1))
                paragraph.paragraph_format.first_line_indent = Cm(-0.635)
                self.add_mixed(paragraph, item.label)
                paragraph.add_run("\t")
            self._add_content_blocks(
                paragraph, item.content, parent=parent, images=images,
                image_layouts=image_layouts, list_depth=depth + 1,
                list_kind_depths=nested_depths,
            )

    def _add_image(
        self,
        paragraph,
        path: Path,
        max_width: float,
        max_height: float | None = None,
    ) -> None:
        try:
            run = paragraph.add_run()
            width = max_width
            height = None
            if max_height is not None:
                width, height = self._fit_image_dimensions(
                    path,
                    max_width=max_width,
                    max_height=max_height,
                )
            if height is None:
                run.add_picture(str(path), width=Inches(width))
            else:
                run.add_picture(str(path), width=Inches(width), height=Inches(height))
        except Exception:
            self.diagnostics.missing_images += 1
            self.diagnostics.warnings.append(f"插图无法写入：{path.name}")

    def add_choices(self, choices: list[str], *, images: list[Path] | None = None,
                    image_layouts: dict | None = None) -> None:
        plain_lengths = [len(re.sub(r"\\[A-Za-z]+|[{}$\\]", "", IMAGE_PATTERN.sub("", value))) for value in choices]
        max_length = max(plain_lengths, default=0)
        columns = 4 if len(choices) <= 4 and max_length <= 10 else 2 if max_length <= 24 else 1
        compact_images = len(choices) == 4 and all(
            IMAGE_PATTERN.fullmatch(value.strip()) for value in choices
        ) and not any(
            (image_layouts or {}).get(image_key(match.group("path")))
            for value in choices for match in IMAGE_PATTERN.finditer(value)
        )
        rows = (len(choices) + columns - 1) // columns
        table = self.doc.add_table(rows=rows, cols=columns)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        _set_table_borders(table)
        total_twips = 9000
        width = total_twips // columns
        _set_table_geometry(table, [width] * columns)
        for row_index, row in enumerate(table.rows):
            _prevent_row_split(row)
            for col_index, cell in enumerate(row.cells):
                _set_cell_width(cell, width)
                _set_cell_margins(cell, 80, 70, 80, 70)
                choice_index = row_index * columns + col_index
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                if choice_index >= len(choices):
                    continue
                label = chr(ord("A") + choice_index)
                label_paragraph = p
                if IMAGE_PATTERN.fullmatch(choices[choice_index].strip()):
                    # Inline pictures sit on the text baseline, leaving A/B/C/D
                    # at their bottom. Separate cells give Word/WPS real vertical
                    # centering without a font- or image-height-dependent offset.
                    pair = cell.add_table(rows=1, cols=2)
                    pair.autofit = False
                    _set_table_borders(pair)
                    _set_table_geometry(pair, [300, max(1, width - 440)])
                    _prevent_row_split(pair.rows[0])
                    for part in pair.rows[0].cells:
                        _set_cell_margins(part, 0, 0, 0, 0)
                        part.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                        part.paragraphs[0].paragraph_format.space_before = Pt(0)
                        part.paragraphs[0].paragraph_format.space_after = Pt(0)
                    cell._tc.remove(p._p)
                    # Word requires a paragraph after a nested table; keep that
                    # structural paragraph from adding a blank line below images.
                    tail = cell.paragraphs[-1]
                    tail.paragraph_format.space_before = Pt(0)
                    tail.paragraph_format.space_after = Pt(0)
                    tail.paragraph_format.line_spacing = Pt(1)
                    label_paragraph = pair.cell(0, 0).paragraphs[0]
                    p = pair.cell(0, 1).paragraphs[0]
                run = label_paragraph.add_run(f"{label}. ")
                _set_run_font(run, BODY_FONT_SIZE, bold=True)
                self.add_mixed(
                    p, choices[choice_index], BODY_FONT_SIZE,
                    images=images, image_layouts=image_layouts,
                    max_image_width=min(max(0.4, (width - 440) / 1440), COMPACT_CHOICE_IMAGE_SIZE_CM[0] / 2.54) if compact_images else max(0.4, (width - 440) / 1440),
                    max_image_height=COMPACT_CHOICE_IMAGE_SIZE_CM[1] / 2.54 if compact_images else WORD_AUTO_FIGURE_MAX_HEIGHT_INCHES,
                )
        after = self.doc.add_paragraph()
        after.paragraph_format.space_after = Pt(1)

    def add_markdown_table(
        self,
        source: str,
        parent=None,
        images: list[Path] | None = None,
        image_layouts: dict | None = None,
    ) -> None:
        """Write explicit cells directly, preserving editable formulas and images."""
        parsed = find_markdown_tables(source)
        if len(parsed) != 1:
            return
        spec = parsed[0]
        rows = (spec.header, *spec.rows)
        count = len(spec.header)
        total_width = (max(1, int(parent.width) // 635 - 120)
                       if parent is not None and parent.width is not None else 9000)
        widths = [total_width // count] * count
        widths[-1] += total_width - sum(widths)
        table = (parent.add_table(rows=len(rows), cols=count, width=Inches(total_width / 1440))
                 if parent is not None else self.doc.add_table(rows=len(rows), cols=count))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        _set_table_borders(table, "7F7F7F", 5)
        _set_table_geometry(table, widths)
        _repeat_table_header(table.rows[0])
        for row_index, values in enumerate(rows):
            row = table.rows[row_index]
            _prevent_row_split(row)
            for column_index, value in enumerate(values):
                cell = row.cells[column_index]
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                _set_cell_margins(cell, 65, 40, 65, 40)
                paragraph = cell.paragraphs[0]
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.alignment = {"l": WD_ALIGN_PARAGRAPH.LEFT,
                                       "c": WD_ALIGN_PARAGRAPH.CENTER,
                                       "r": WD_ALIGN_PARAGRAPH.RIGHT}[spec.alignments[column_index]]
                for literal, part in _markdown_cell_parts(normalize_table_cell_math(value)):
                    if literal:
                        _set_run_font(paragraph.add_run(part), SMALL_FONT_SIZE)
                    else:
                        self.add_mixed(
                            paragraph, _decode_markdown_cell_pipes(part), SMALL_FONT_SIZE,
                            images=images, image_layouts=image_layouts,
                            max_image_width=max(0.05, (widths[column_index] - 80) / 1440),
                            max_image_height=TABLE_IMAGE_MAX_HEIGHT_CM / 2.54,
                        )
        spacer = parent.add_paragraph() if parent is not None else self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(1)

    def add_tabular(
        self,
        column_spec: str,
        body: str,
        parent=None,
        images: list[Path] | None = None,
        image_layouts: dict | None = None,
    ) -> None:
        alignments = [char for char in column_spec if char in "lcr"] or ["c"]
        source_rows = [
            [_parse_table_cell(value) for value in row]
            for row in _split_tabular_rows(body)
        ]
        if not source_rows:
            return
        column_count = min(max(1, len(alignments)), 32)
        parsed_rows: list[list[TableCellPlacement]] = []
        for row_index, source_row in enumerate(source_rows):
            placements: list[TableCellPlacement] = []
            start_col = 0
            for source_cell in source_row:
                if start_col >= column_count:
                    if source_cell.text:
                        self.diagnostics.warnings.append(
                            f"表格第 {row_index + 1} 行超出声明列数，末尾内容未写入。"
                        )
                    continue
                colspan = min(source_cell.colspan, column_count - start_col)
                rowspan = min(source_cell.rowspan, len(source_rows) - row_index)
                if colspan != source_cell.colspan or rowspan != source_cell.rowspan:
                    self.diagnostics.warnings.append(
                        f"表格第 {row_index + 1} 行合并范围超界，已限制在表格内。"
                    )
                safe_cell = TableCellSpec(
                    text=source_cell.text,
                    colspan=max(1, colspan),
                    rowspan=max(1, rowspan),
                    alignment=source_cell.alignment,
                )
                placements.append(TableCellPlacement(safe_cell, start_col))
                start_col += safe_cell.colspan
            parsed_rows.append(placements)
        table = (
            parent.add_table(rows=len(parsed_rows), cols=column_count, width=Inches(4.5))
            if parent is not None
            else self.doc.add_table(rows=len(parsed_rows), cols=column_count)
        )
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        _set_table_borders(table, "7F7F7F", 5)
        if column_count == 3:
            first_column_lengths = [
                len(_clean_plain_text(placement.cell.text))
                for row in parsed_rows
                for placement in row
                if placement.start_col == 0 and placement.cell.colspan == 1
            ]
            later_column_lengths = [
                len(_clean_plain_text(placement.cell.text))
                for row in parsed_rows
                for placement in row
                if placement.start_col > 0
            ]
            use_narrow_first = (
                max(first_column_lengths, default=0) <= 8
                and max(later_column_lengths, default=0) > 8
            )
        else:
            use_narrow_first = False
        column_widths = (
            [1080, 3960, 3960]
            if use_narrow_first
            else [9000 // column_count] * column_count
        )
        _set_table_geometry(table, column_widths)
        if all(placement.cell.rowspan == 1 for placement in parsed_rows[0]):
            _repeat_table_header(table.rows[0])
        covered: dict[tuple[int, int], tuple[int, int]] = {}
        for row_index, values in enumerate(parsed_rows):
            row = table.rows[row_index]
            _prevent_row_split(row)
            for cell in row.cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                _set_cell_margins(cell, 65, 85, 65, 85)

            for placement in values:
                value = placement.cell
                start_col = placement.start_col
                end_col = start_col + value.colspan - 1
                end_row = row_index + value.rowspan - 1
                rectangle = {
                    (target_row, target_col)
                    for target_row in range(row_index, end_row + 1)
                    for target_col in range(start_col, end_col + 1)
                }
                conflicts = rectangle.intersection(covered)
                if conflicts:
                    if not value.text and rectangle.issubset(covered):
                        continue
                    anchor = covered[next(iter(conflicts))]
                    conflict_cell = table.cell(*anchor)
                    conflict_paragraph = conflict_cell.paragraphs[0]
                    if value.text:
                        conflict_paragraph.add_run().add_break()
                        self.add_mixed(
                            conflict_paragraph,
                            value.text,
                            SMALL_FONT_SIZE,
                            images=images,
                            image_layouts=image_layouts,
                            max_image_width=max(
                                0.5,
                                sum(column_widths[start_col:end_col + 1]) / 1440 - 0.2,
                            ),
                            max_image_height=TABLE_IMAGE_MAX_HEIGHT_CM / 2.54,
                        )
                        self.diagnostics.warnings.append(
                            f"表格第 {row_index + 1} 行合并区域冲突，内容已保留在相邻合并格。"
                        )
                    continue
                cell = table.cell(row_index, start_col)
                if end_col > start_col or end_row > row_index:
                    cell = cell.merge(table.cell(end_row, end_col))
                    for coordinate in rectangle:
                        if coordinate != (row_index, start_col):
                            covered[coordinate] = (row_index, start_col)

                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                _set_cell_margins(cell, 65, 85, 65, 85)
                p = cell.paragraphs[0]
                alignment = value.alignment or alignments[min(start_col, len(alignments) - 1)]
                p.alignment = {"l": WD_ALIGN_PARAGRAPH.LEFT, "c": WD_ALIGN_PARAGRAPH.CENTER, "r": WD_ALIGN_PARAGRAPH.RIGHT}[alignment]
                self.add_mixed(
                    p,
                    value.text,
                    SMALL_FONT_SIZE,
                    images=images,
                    image_layouts=image_layouts,
                    max_image_width=max(
                        0.5,
                        sum(column_widths[start_col:end_col + 1]) / 1440 - 0.2,
                    ),
                    max_image_height=TABLE_IMAGE_MAX_HEIGHT_CM / 2.54,
                )
        spacer = parent.add_paragraph() if parent is not None else self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(1)

    def add_answers(self, questions: list[PreparedQuestion], numbers: list[int], title: str) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.page_break_before = True
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(14)
        p.paragraph_format.keep_with_next = True
        run = p.add_run(f"{title} 参考答案与解析")
        _set_run_font(run, 16, bold=True, cjk_font=CJK_HEADING_FONT)
        for item, number in zip(questions, numbers):
            p = self.doc.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            run = p.add_run(f"{number}. ")
            _set_run_font(run, BODY_FONT_SIZE, bold=True)
            if item.answer.strip():
                self._add_content_blocks(
                    p, item.answer, images=item.answer_images,
                    image_layouts=item.question.get("image_layouts"),
                )
            else:
                run = p.add_run("暂无答案与解析。")
                _set_run_font(run, SMALL_FONT_SIZE, color=RGBColor(127, 127, 127))

    def save_bytes(self) -> bytes:
        properties = self.doc.core_properties
        properties.title = "MathBank 可编辑 Word 试卷"
        properties.subject = "高中数学试卷"
        properties.author = "MathBank"
        properties.keywords = "数学, 试卷, OMML, 可编辑公式"
        output = BytesIO()
        self.doc.save(output)
        return output.getvalue()

__all__ = [
    'WordExamBuilder',
]
