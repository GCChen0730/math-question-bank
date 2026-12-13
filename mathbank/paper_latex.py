"""Paper LaTeX document assembly."""

from .image_layout import split_image_anchors, image_key, normalize_image_layouts, SIZE_CM, DETACHED_FIGURE_SIZE_CM, TABLE_IMAGE_MAX_HEIGHT_CM, COMPACT_CHOICE_IMAGE_SIZE_CM
from .geometry_symbols import normalize_school_math_symbols
from .markdown_tables import find_markdown_tables, replace_markdown_tables_for_latex
from .source_comments import strip_source_attribution_comment
from .content_sources import (
    CONTENT_SOURCES_JSON_NAME,
    CONTENT_SOURCES_NOTICE_NAME,
    content_source_export_files,
    content_sources_notice,
)
from .export_preflight import assert_tex_image_files
from .fillin import normalize_fillin_cjk_boundaries, normalize_fillin_math_wrappers
from .paper_layout import PAPER_TYPOGRAPHY_BP, SOLUTION_LINE_BP, item_solution_space_cm, solution_space_line_count
from .content_locks import _reference_literal_ranges
from .question_assets import image_reference_spans, markdown_literal_ranges
from .math_markdown import _replace_delimited_math, _replace_latex_environments

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from collections import OrderedDict
from io import BytesIO
from sqlalchemy.orm import Session
from mathbank.database import Question, Paper, PaperQuestion, QuestionCurriculum
from mathbank.paths import TEMPLATES_DIR
from mathbank.question_types import (
    EXAM_19_STARTS, PAPER_TYPE_ORDER, custom_type_labels, is_written_question_type, paper_type_order,
)
from mathbank.latex_diagnostics import build_local_latex_diagnostic, extract_missing_glyphs
from mathbank.asset_security import AssetSecurityError, resolve_upload_asset
from mathbank.processing_timeouts import LATEX_EXPORT_TIMEOUT_SECONDS

from .paper_content import *
from .paper_content import (
    _DEFAULT_FIGURE_MAX_HEIGHT, _FIGURE_SIZE_LIMITS, _MARKDOWN_IMAGE_RE,
    _bounded_includegraphics, _bounded_tikz, _escape_paper_type_label,
    _export_choices_start, _export_image_layouts, _figure_height_limit_cm,
    _inline_tikz_sources, _normalize_figure_size, _paper_font_size,
    _split_export_image_anchors, _tikz_image_key, _with_content_source_tex_notice,
)

TYPE_LABELS = {
    "single_choice": "单项选择题",
    "multi_choice": "多项选择题",
    "fill_in_blank": "填空题",
    "detailed_answer": "解答题"
}

TYPE_ORDER = PAPER_TYPE_ORDER

def build_latex_document(
    title: str,
    subtitle: str,
    paper_type: str,
    questions_data: list,
    include_answers: bool = False,
    show_secret: bool = True,
    show_notice: bool = True,
    question_types: list | None = None,
    section_order: list | None = None,
) -> str:
    """
    Generate LaTeX source code based on exam-zh document class matching 试卷类模板.tex.
    questions_data: list of dicts with keys 'question' (Question dict) and 'score' (int).
    """
    paper_title = title.strip() or "2025 年普通高等学校招生全国统一考试(模拟卷)"
    sub_title = subtitle.strip()
    
    total_q_count = len(questions_data)
    total_score_sum = sum(q.get("score", 5) for q in questions_data)
    
    lines = []
    lines.append(r"\let\stop\empty")
    lines.append(r"\tracinglostchars=3")
    # Fandol ships with TeX Live and avoids platform-specific ctex font names
    # such as STHeiti, which XeLaTeX may fail to resolve on macOS.
    # xeCJK puts Chinese characters and punctuation in a CJK math family.
    lines.append(r"\PassOptionsToPackage{CJKmath=true}{xeCJK}")
    lines.append(r"\documentclass[fontset=fandol]{exam-zh}")
    # Stable high-school mathematics baseline. Keep packages that alter core
    # math semantics (for example physics/unicode-math) out of this default.
    lines.append(r"\usepackage{amsmath,mathtools,cancel,cases,mhchem,siunitx,extarrows}")
    # Alias fullwidth delimiters after the math font has been initialized.
    lines.append(r'\AtBeginDocument{\Umathcode"FF08=4 0 "0028\relax\Umathcode"FF09=5 0 "0029\relax'
                 r'\Udelcode"FF08=0 "0028\relax\Udelcode"FF09=0 "0029\relax}')
    fraction_sources = []
    for item in questions_data:
        question = item.get("question", {})
        fraction_sources.extend(str(question.get(key) or "") for key in ("content", "answer_markdown", "tikz_code"))
        for key in ("content_tikz_assets", "answer_tikz_assets"):
            fraction_sources.extend(str(asset.get("tikz_code") or "") for asset in (question.get(key) or []) if isinstance(asset, dict))
    if any(re.search(r"\\sfrac(?![A-Za-z])", source) for source in fraction_sources):
        lines.append(r"\usepackage{xfrac}")
    # exam-zh uses unicode-math, which rejects the legacy bm package. Preserve
    # imported \bm{...} formulas through the native unicode-math equivalent.
    lines.append(r"\providecommand{\bm}[1]{\symbf{#1}}")
    # unicode-math already supplies a real, stretchable top-parenthesis accent.
    # Avoid loading yhmath, which also replaces unrelated hats and tildes.
    for arc_command in ("wideparen", "widearc"):
        lines.append(rf"\providecommand{{\{arc_command}}}[1]{{\overparen{{#1}}}}")
    lines.append(
        r"\ProvideDocumentCommand{\overarc}{O{1}m}{"
        r"\ifdim #1pt=1pt\overparen{#2}\else"
        r"\PackageError{mathbank}{Unsupported optional overarc width}"
        r"{Use overarc without an option or with [1].}\fi}"
    )
    lines.append(r"\providecommand{\degree}{\ensuremath{{}^\circ}}")
    lines.append(r"\providecommand{\celsius}{\ensuremath{{}^\circ\mathrm{C}}}")
    lines.append(r"\providecommand{\perthousand}{\ensuremath{\mathord{\text{\textperthousand}}}}")
    lines.append(r"\providecommand{\permil}{\perthousand}")
    # Tables: standard/aligned columns, three-line tables, adaptive width,
    # long tables, merged cells, diagonal headers, colored cells and tblr.
    lines.append(r"\usepackage{array,booktabs,tabularx,longtable,multirow,makecell,diagbox,colortbl,tabularray,threeparttable}")
    lines.append(r"\UseTblrLibrary{booktabs}")
    lines.append(r"\usepackage{tkz-euclide}")
    # Editable question and answer drawings use the workbench's libraries.
    # Keep them available when exporting their source instead of the preview PNG.
    if any(
        q.get("content_tikz_assets") or q.get("tikz_code")
        or r"\begin{tikzpicture}" in str(q.get("content") or "")
        or (include_answers and (
            q.get("answer_tikz_assets")
            or r"\begin{tikzpicture}" in str(q.get("answer_markdown") or "")
        ))
        for q in (item.get("question", {}) for item in questions_data)
    ):
        lines.append(r"\usepackage{pgfplots}")
        lines.append(r"\pgfplotsset{compat=1.16}")
        lines.append(
            r"\usetikzlibrary{patterns,calc,positioning,intersections,arrows,"
            r"shapes.geometric,through,decorations.pathmorphing,arrows.meta,quotes,"
            r"mindmap,shapes.symbols,shapes.arrows,automata,angles,3d,trees,shadows,"
            r"shapes.callouts,decorations.pathreplacing,decorations.markings}"
        )
    lines.append(r"\usepackage{lastpage}")
    # Place measured short bodies and exact-height answer rows on the live page.
    lines.append(
        r"\newcommand{\mathbankneedspace}[1]{\par\begingroup\dimen0=#1\relax"
        r"\ifinner\else\ifdim\pagegoal<\maxdimen\ifdim\dimexpr\pagegoal-\pagetotal\relax<\dimen0"
        r"\newpage\fi\fi\fi\endgroup}"
    )
    # Typeset a graphic question once, preserving its counters, labels and TikZ
    # side effects. A body that fits a complete page is emitted as its original
    # box; an oversize body is unboxed so TeX retains its normal break points.
    # These streaming commands deliberately do not collect a macro argument:
    # native errors must retain the line of the offending question/figure.
    lines.append(r"\newbox\mathbankquestionbox")
    lines.append(
        r"\newcommand{\mathbankbeginquestionbody}{\par\begingroup"
        r"\setbox\mathbankquestionbox=\vbox\bgroup\hsize=\linewidth}"
    )
    lines.append(
        r"\newcommand{\mathbankendquestionbody}{\par\egroup"
        r"\dimen0=\dimexpr\ht\mathbankquestionbox+\dp\mathbankquestionbox\relax"
        r"\ifdim\dimen0>\textheight\unvbox\mathbankquestionbox"
        r"\else\mathbankneedspace{\dimen0}\nointerlineskip\box\mathbankquestionbox\fi\endgroup}"
    )
    # Inside the measured body, join an ordinary stem line to the first
    # detached figure only when the pair can fit even on an empty page.
    lines.append(r"\newbox\mathbankstemline")
    lines.append(
        r"\newcommand{\mathbankkeepfirstfigure}[1]{\par\begingroup"
        r"\setbox\mathbankstemline=\lastbox"
        r"\ifvoid\mathbankstemline\penalty0\else"
        r"\dimen0=\dimexpr\ht\mathbankstemline+\dp\mathbankstemline+#1+2pt+\topskip\relax"
        r"\nointerlineskip\box\mathbankstemline"
        r"\ifdim\dimen0>\textheight\penalty0\else\nobreak\fi\fi\endgroup}"
    )
    # Small, non-discardable empty boxes preserve the requested physical space
    # across page breaks. A single vspace or tall minipage cannot do that.
    lines.append(
        r"\newcommand{\mathbanksolutionspace}[1]{\par\begingroup\dimen0=#1\relax"
        r"\loop\ifdim\dimen0>0pt\dimen2=.25cm\relax"
        r"\ifdim\dimen0<\dimen2\dimen2=\dimen0\fi"
        r"\nointerlineskip\vbox to\dimen2{\vfil}\penalty0"
        r"\advance\dimen0 by-\dimen2\repeat\endgroup}"
    )
    lines.append(
        r"\newcount\mathbanklinesremaining"
        r"\newcommand{\mathbanksolutionlines}[1]{\par\begingroup\mathbanklinesremaining=#1\relax"
        r"\loop\ifnum\mathbanklinesremaining>0"
        rf"\mathbankneedspace{{{SOLUTION_LINE_BP:.4f}bp}}"
        rf"\nointerlineskip\vbox to{SOLUTION_LINE_BP:.4f}bp{{\vfil}}\penalty0"
        r"\advance\mathbanklinesremaining by-1\repeat\endgroup}"
    )
    lines.append(r"\usepackage{caption}")
    lines.append(r"\usepackage{wrapfig}")
    lines.append(r"\usepackage{graphicx}")
    # Exported source packages keep figures in images/.  The ./ fallback keeps
    # the same source compatible with the in-app compiler's temporary layout.
    lines.append(r"\graphicspath{{images/}{./}}")
    # clean_content_for_latex emits the adjustbox-provided `max width` key for
    # Markdown images.  `export` makes that key available to \includegraphics.
    lines.append(r"\usepackage[export]{adjustbox}")
    lines.append(r"\examsetup{")
    lines.append(r"  page/size=a4paper,")
    lines.append(rf"  title/title-format={{\rmfamily\bfseries{_paper_font_size('title')}}},")
    lines.append(rf"  title/subject-format={{\rmfamily\mdseries{_paper_font_size('subject')}}},")
    lines.append(r"  title/top-sep=0pt,")
    lines.append(r"  title/bottom-sep=-6bp,")
    lines.append(r"  paren/show-paren=true,")
    if include_answers:
        lines.append(r"  paren/show-answer=true,")
        lines.append(r"  fillin/show-answer=true,")
        lines.append(r"  solution/show-solution=show-stay,")
    else:
        lines.append(r"  paren/show-answer=false,")
        lines.append(r"  fillin/show-answer=false,")
    lines.append(r"  font      = times,")
    lines.append(r"  math-font = xits,")
    lines.append(r"  fillin/width=1.5cm,")
    lines.append(r"  fillin/no-answer-type=none")
    lines.append(r"}")
    lines.append(rf"\ctexset{{section/format={{\rmfamily\bfseries{_paper_font_size('section')}}}}}")
    # Keep the native Unicode math accent and also allow the editor's bare
    # shortcut (or an accent inside \text) to enter math mode safely.
    lines.append(r"\let\mathbankoverparen\overparen")
    lines.append(r"\RenewDocumentCommand{\overparen}{m}{\ensuremath{\mathbankoverparen{#1}}}")
    lines.append(r"\newcommand{\customcurve}[1][1]{%")
    lines.append(r"  \tikz[baseline,yshift=3,scale=0.05,thick,line width=0.8pt,")
    lines.append(r"        line cap=round, domain=-1:2.832, samples=300]{")
    lines.append(r"    \draw plot (\x,{sqrt(16/(\x+2)^2 - (\x-2)^2)});")
    lines.append(r"    \draw plot (\x,{-sqrt(16/(\x+2)^2 - (\x-2)^2)});")
    lines.append(r"    }")
    lines.append(r"}")
    lines.append(r"\everymath{\displaystyle}")
    lines.append("")
    lines.append(f"\\title{{{paper_title}}}")
    lines.append(r"\subject[2.3em]{数学}")
    lines.append("")
    lines.append(r"\begin{document}")
    lines.append(r"\raggedbottom")
    lines.append(_paper_font_size("body"))
    lines.append("")
    
    is_exam_style = (paper_type == "exam" or paper_type == "exam_19")
    if is_exam_style:
        if show_secret:
            lines.append(r"\secret")
        else:
            lines.append(r"% \secret")
        lines.append("")
    
    lines.append(r"\maketitle")
    
    if sub_title:
        tex_sub_title = re.sub(r' {2,}', lambda m: r'\ ' * len(m.group(0)), sub_title)
        lines.append(rf"{{\centering\rmfamily\mdseries{_paper_font_size('subtitle')} {tex_sub_title}\par}}")
        
    if is_exam_style:
        lines.append(r"\begin{center}")
        lines.append(f"    本试卷共 \\pageref{{LastPage}} 页，{total_q_count} 题。全卷满分 {total_score_sum} 分。考试用时 120 分钟。")
        lines.append(r"\end{center}")
        lines.append("")
        if show_notice:
            lines.append(r"\begin{notice}")
            lines.append(r"  \item 答卷前，考生务必将自己的姓名、考生号、考场号、座位号填写在答题卡上。")
            lines.append(r"  \item 回答选择题时，选出每小题答案后，用铅笔把答题卡上对应题目的答案标号涂黑，如需改动，用橡皮擦干净后，再选涂其他答案标号。回答非选择题时，将答案写在答题卡上。写在本试卷上无效。")
            lines.append(r"  \item 考试结束后，将本试卷和答题卡一并交回。")
            lines.append(r"\end{notice}")
        else:
            lines.append(r"% \begin{notice}")
            lines.append(r"%   \item 答卷前，考生务必将自己的姓名、考生号、考场号、座位号填写在答题卡上。")
            lines.append(r"%   \item 回答选择题时，选出每小题答案后，用铅笔把答题卡上对应题目的答案标号涂黑，如需改动，用橡皮擦干净后，再选涂其他答案标号。回答非选择题时，将答案写在答题卡上。写在本试卷上无效。")
            lines.append(r"%   \item 考试结束后，将本试卷和答题卡一并交回。")
            lines.append(r"% \end{notice}")
        lines.append("")

    # Group questions by question_type
    grouped = {}
    for item in questions_data:
        q = item.get("question", {})
        q_type = q.get("question_type", "single_choice")
        if q_type not in grouped:
            grouped[q_type] = []
        grouped[q_type].append(item)
        
    labels = custom_type_labels(question_types)
    question_number = 1
    for q_type in paper_type_order(grouped, paper_type, question_types, section_order):
        if q_type not in grouped or not grouped[q_type]:
            continue
        items = grouped[q_type]
        written_type = is_written_question_type(q_type)
        type_label = _escape_paper_type_label(labels.get(q_type, q_type))
        count = len(items)
        sec_score = sum(it.get("score", 5) for it in items)
        unit_score = items[0].get("score", 5) if count > 0 else 5
        
        if paper_type == "exam_19" and q_type in EXAM_19_STARTS:
            question_number = EXAM_19_STARTS[q_type]
            lines.append(
                rf"\ExplSyntaxOn \int_gset:Nn \g__examzh_question_index_int {{{question_number}}} \ExplSyntaxOff"
            )

        if paper_type == "quiz":
            if q_type == "single_choice":
                section_header = "单选题"
            elif q_type == "multi_choice":
                section_header = "多选题"
            elif q_type == "fill_in_blank":
                section_header = "填空题"
            else:
                section_header = "解答题" if q_type == "detailed_answer" else type_label
        else:
            if q_type == "single_choice":
                section_header = f"选择题：本题共 {count} 小题，每小题 {unit_score} 分，共 {sec_score} 分。\n  在每小题给出的四个选项中，只有一项是符合题目要求的。"
            elif q_type == "multi_choice":
                section_header = f"多选题：本题共 {count} 小题，每小题 {unit_score} 分，共 {sec_score} 分。\n  在每小题给出的四个选项中，有多项符合题目要求。\n  全部选对的得 {unit_score} 分，部分选对的得部分分，有选错的得 0 分。"
            elif q_type == "fill_in_blank":
                section_header = f"填空题：本题共 {count} 小题，每小题 {unit_score} 分，共 {sec_score} 分。"
            else:
                section_header = f"{'解答题' if q_type == 'detailed_answer' else type_label}：本题共 {count} 小题，共 {sec_score} 分。解答应写出文字说明、证明过程或演算步骤。"
            
        lines.append(f"\\section{{\n  {section_header}\n}}")
        lines.append("")
        
        for item in items:
            q = item.get("question", {})
            raw_content = q.get("content", "")
            q_score = item.get("score", 5)
            content_tikz_assets = q.get("content_tikz_assets", [])
            if not isinstance(content_tikz_assets, list):
                content_tikz_assets = []
            tikz_codes = [
                str(asset.get("tikz_code") or "").strip()
                for asset in content_tikz_assets
                if isinstance(asset, dict) and str(asset.get("tikz_code") or "").strip()
            ]
            if not tikz_codes:
                legacy_tikz = q.get("tikz_code", "").strip()
                if legacy_tikz:
                    tikz_codes = [legacy_tikz]


            fig_body = ""
            anchored_raw, detached_raw = _split_export_image_anchors(raw_content)
            cleaned_raw = anchored_raw
            figure_specs = []
            img_matches = [match.group("path") for match in _MARKDOWN_IMAGE_RE.finditer(detached_raw)]
            sources = _inline_tikz_sources(raw_content, content_tikz_assets, str(q.get("tikz_code") or "").strip())
            seen_figures = set()
            for img_path in img_matches:
                key = _tikz_image_key(img_path)
                if key in seen_figures:
                    continue
                seen_figures.add(key)
                code = sources.get(key)
                if code:
                    if r"\begin{tikzpicture}" not in code:
                        code = "\\begin{tikzpicture}\n" + code + "\n\\end{tikzpicture}"
                    figure_specs.append(("tikz", code))
                else:
                    figure_specs.append(("image", os.path.basename(img_path)))
            # Legacy source-only drawings have no Markdown anchor.
            if not _MARKDOWN_IMAGE_RE.search(raw_content):
                if not tikz_codes and r"\begin{tikzpicture}" in raw_content:
                    match = re.search(r'(\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\})', raw_content)
                    if match:
                        tikz_codes = [match.group(1)]
                        cleaned_raw = cleaned_raw.replace(match.group(1), '').strip()
                for code in tikz_codes:
                    if r"\begin{tikzpicture}" not in code:
                        code = "\\begin{tikzpicture}\n" + code + "\n\\end{tikzpicture}"
                    figure_specs.append(("tikz", code))
            preserve_inline_images = bool(_MARKDOWN_IMAGE_RE.search(cleaned_raw))
            cleaned_content = clean_content_for_latex(
                cleaned_raw,
                q_type=q_type,
                preserve_image_positions=preserve_inline_images,
                image_layouts=_export_image_layouts(q.get("image_layouts", {}), cleaned_raw),
                tikz_sources=(
                    _inline_tikz_sources(
                        raw_content, content_tikz_assets, str(q.get("tikz_code") or "").strip()
                    ) if preserve_inline_images else None
                ),
            )
            env_name = "problem" if written_type else "question"
            points_arg = f"[points = {q_score}]" if written_type else ""

            default_fig_align = "bottom_right" if paper_type == "quiz" else "right"
            fig_align = q.get("figure_align")
            if not fig_align or (
                paper_type == "quiz"
                and fig_align == "right"
                and not q.get("figure_align_custom")
                and not q.get("custom_figure_align")
            ):
                fig_align = default_fig_align
            # 多张插图且原设定为右侧时，默认自动优化为下方居中 (center)
            if len(figure_specs) > 1 and fig_align == "right":
                fig_align = "center"

            figure_size = _normalize_figure_size(q.get("figure_size"))
            figure_height_reserve_cm = _figure_height_limit_cm(figure_size)
            fig_elements = []
            compact_auto_images = len(img_matches) > 1 or bool(tikz_codes)
            for figure_kind, figure_value in figure_specs:
                if figure_kind == "tikz":
                    fig_elements.append(
                        _bounded_tikz(
                            figure_value,
                            figure_size=figure_size,
                            figure_align=fig_align,
                        )
                    )
                    continue

                if figure_size == "auto":
                    image_width = "3.8cm" if compact_auto_images else "5.0cm"
                    image_height = _DEFAULT_FIGURE_MAX_HEIGHT
                else:
                    image_width, image_height = _FIGURE_SIZE_LIMITS[figure_size]
                    if fig_align == "right":
                        image_width = "5.0cm"
                fig_elements.append(
                    _bounded_includegraphics(
                        figure_value,
                        image_width,
                        image_height,
                    )
                )

            if fig_elements:
                fig_body = "\n\\vspace{2pt}\n".join(fig_elements)

            question_id = q.get("id")
            if question_id is not None:
                lines.append(f"% MathBank-Question-ID: {question_id}")
            lines.append(f"% MathBank-Question-Number: {question_number}")
            lines.append("% MathBank-Field: content")
            if question_id is not None:
                lines.append(rf"\typeout{{MathBank-Question-Start: {question_id} {question_number} content}}")
            # Page-aware content needs the outer page builder while it is read.
            # Keep its existing flow rather than hiding floats, long tables,
            # footnotes or explicit page changes inside the measuring box.
            page_aware_body = re.search(
                r"\\begin\s*\{(?:longtable|longtblr|figure\*?|table\*?|wrapfigure\*?|"
                r"wraptable\*?|multicols\*?|landscape|sidewaysfigure|sidewaystable)\}"
                r"|\\(?:footnote(?:text|mark)?|marginpar|newpage|clearpage|cleardoublepage|"
                r"pagebreak|enlargethispage|afterpage|include)(?![A-Za-z])"
                r"|remember\s+picture",
                cleaned_content + "\n" + fig_body,
            )
            measure_question_body = bool(fig_body or preserve_inline_images) and not page_aware_body
            if measure_question_body:
                lines.append(r"\mathbankbeginquestionbody")
            lines.append(f"\\begin{{{env_name}}}{points_arg}")
            if fig_body:
                choices_part = ""
                choices_start = _export_choices_start(cleaned_content)
                if choices_start is not None:
                    stem_text = cleaned_content[:choices_start].strip()
                    choices_part = cleaned_content[choices_start:]
                else:
                    stem_text = cleaned_content

                space_val = item_solution_space_cm(item, q)
                is_sol_spaced = (written_type and not include_answers and space_val > 0
                                 and solution_space_line_count(item) is None)
                figure_solution_box_height = figure_height_reserve_cm
                figure_in_solution_box = bool(
                    is_sol_spaced
                    and fig_align in {"bottom_left", "center", "bottom_right"}
                    and len(fig_elements) == 1
                )

                if fig_align in {"bottom_left", "center", "bottom_right"}:
                    lines.append(stem_text)
                    if figure_in_solution_box:
                        lines.append(
                            rf"\par\noindent\begin{{minipage}}[t][{figure_solution_box_height:.1f}cm][t]{{\linewidth}}"
                        )
                    lower_environment = {
                        "bottom_left": "flushleft",
                        "center": "center",
                        "bottom_right": "flushright",
                    }[fig_align]
                    split_large_figures = (
                        len(fig_elements) > 1 and figure_size in {"medium", "large"}
                    )
                    if split_large_figures:
                        lines.append("% MathBank-Field: figure")
                        alignment = {"bottom_left": "l", "center": "c", "bottom_right": "r"}[fig_align]
                        for index, figure_element in enumerate(fig_elements):
                            # Keep the last stem line with the first image.
                            # Subsequent image rows break at their actual height
                            # after the measured body returns to the page builder.
                            page_break = (
                                rf"\mathbankkeepfirstfigure{{{figure_height_reserve_cm:.1f}cm}}"
                                if index == 0 and measure_question_body else r"\par\penalty0"
                            )
                            lines.append(rf"{page_break}\vskip2pt\nointerlineskip")
                            lines.append(rf"\noindent\makebox[\linewidth][{alignment}]{{{figure_element}}}\par")
                    else:
                        lines.append("% MathBank-Field: figure")
                        lines.append(rf"\begin{{{lower_environment}}}")
                        lines.append(r"  \vspace*{-0.4em}")
                        lines.append(f"  {fig_body}")
                        lines.append(rf"\end{{{lower_environment}}}")
                    if figure_in_solution_box:
                        lines.append(r"\end{minipage}")
                    lines.append("% MathBank-Field: content")
                else:  # default "right"
                    figure_in_solution_box = False
                    lines.append(r"\noindent\begin{minipage}[t]{\dimexpr\linewidth-5.8cm\relax}")
                    lines.append(r"  \setlength{\parindent}{2em}")
                    lines.append(r"  \hangindent=0pt")
                    lines.append(r"  \hangafter=0")
                    # The question environment already owns the item label.  A minipage
                    # starts a fresh paragraph, so suppress its first-line indent while
                    # preserving the configured indent for any later paragraphs.
                    lines.append(f"  \\noindent {stem_text}")
                    lines.append(r"\end{minipage}%")
                    lines.append(r"\hfill")
                    lines.append("% MathBank-Field: figure")
                    lines.append(r"\begin{minipage}[t]{5.2cm}")
                    lines.append(r"  \vspace{-2.0em}")
                    lines.append(r"  \raggedleft")
                    lines.append(f"  \\adjustbox{{valign=t}}{{{fig_body}}}")
                    lines.append(r"\end{minipage}")
                    lines.append("% MathBank-Field: content")

                if choices_part:
                    lines.append(choices_part)
            else:
                lines.append(cleaned_content)
            
            # The measured box ends before the splittable answer space. Keeping
            # a thirty-centimetre answer area in it would defeat normal paging.
            if measure_question_body:
                lines.append(f"\\end{{{env_name}}}")
                lines.append(r"\mathbankendquestionbody")

            # Inject solution space for detailed_answer questions on papers
            if written_type and not include_answers:
                space_val = item_solution_space_cm(item, q)
                space_lines = solution_space_line_count(item)
                if space_lines:
                    lines.append(f"\\mathbanksolutionlines{{{space_lines}}}")
                elif space_val > 0:
                    remaining_space = max(0.0, space_val - figure_solution_box_height) if (
                        fig_body and figure_in_solution_box) else space_val
                    if remaining_space > 0:
                        lines.append(f"\\mathbanksolutionspace{{{remaining_space:.1f}cm}}")

            if not measure_question_body:
                lines.append(f"\\end{{{env_name}}}")

            if include_answers:
                ans_text = q.get("answer_markdown", "").strip()
                if ans_text:
                    lines.append("% MathBank-Field: answer_markdown")
                    if question_id is not None:
                        lines.append(rf"\typeout{{MathBank-Question-Start: {question_id} {question_number} answer_markdown}}")
                    lines.append(r"\begin{solution}")
                    answer_assets = q.get("answer_tikz_assets", [])
                    if not isinstance(answer_assets, list):
                        answer_assets = []
                    lines.append(clean_content_for_latex(
                        ans_text,
                        tikz_sources=_inline_tikz_sources(ans_text, answer_assets, ""),
                    ))
                    lines.append(r"\end{solution}")
            if question_id is not None:
                lines.append(rf"\typeout{{MathBank-Question-Finish: {question_id}}}")
            lines.append("% MathBank-Question-End")
            question_number += 1
            lines.append("")

    lines.append(r"\end{document}")
    return _with_content_source_tex_notice("\n".join(lines))

def collect_referenced_images(
    questions_data: list,
    uploads_dir: str,
    upload_url_prefix: str = "static/uploads",
) -> list:
    """
    Find all referenced image file paths in static/uploads directory.
    Returns list of absolute image file paths.
    """
    image_paths = []

    def add_reference(reference: str) -> None:
        try:
            path = resolve_upload_asset(
                reference,
                uploads_dir=uploads_dir,
                url_prefix=upload_url_prefix,
            )
        except (AssetSecurityError, TypeError):
            return
        absolute = str(path)
        if absolute not in image_paths:
            image_paths.append(absolute)

    for item in questions_data:
        q = item.get("question", {})
        imgs = q.get("image_paths", [])
        if isinstance(imgs, list):
            for img_rel in imgs:
                add_reference(img_rel)
        
        # Also parse content for Markdown image paths
        content = q.get("content", "") + " " + q.get("answer_markdown", "")
        for _, _, fname in image_reference_spans(content, local_only=False):
            add_reference(fname)

    return image_paths
