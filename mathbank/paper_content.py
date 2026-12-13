"""Content cleaning, figure bounds and LaTeX-safe text preparation."""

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


_CONTENT_SOURCE_TEX_BEGIN = f"% MathBank content sources: {CONTENT_SOURCES_JSON_NAME}\n"
_CONTENT_SOURCE_TEX_END = "% End MathBank content sources\n\n"

_FIGURE_SIZE_LIMITS = {
    size: tuple(f"{value:.1f}cm" for value in dimensions)
    for size, dimensions in DETACHED_FIGURE_SIZE_CM.items()
}
_DEFAULT_FIGURE_MAX_HEIGHT = "6.0cm"
_TABLE_IMAGE_MAX_HEIGHT = f"{TABLE_IMAGE_MAX_HEIGHT_CM:.1f}cm"
_COMPACT_CHOICE_IMAGE_LIMITS = tuple(f"{value:.1f}cm" for value in COMPACT_CHOICE_IMAGE_SIZE_CM)

_MARKDOWN_IMAGE_RE = re.compile(
    r'!\[(?:\\.|[^\]\\])*\]\([ \t]*(?P<angle><)?'
    r'(?P<path>(?(angle)[^>\n]+|[^\s)]+))(?(angle)>)'
    r'''(?:[ \t]+(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\((?:\\.|[^)\\\n])*\)))?[ \t]*\)'''
)

def _with_content_source_tex_notice(source: str, notice: str | None = None) -> str:
    """Keep one artifact-level source notice in comments, outside the page body."""
    if source.startswith(_CONTENT_SOURCE_TEX_BEGIN):
        end = source.find(_CONTENT_SOURCE_TEX_END, len(_CONTENT_SOURCE_TEX_BEGIN))
        if end >= 0:
            source = source[end + len(_CONTENT_SOURCE_TEX_END):]
    if notice is None:
        from . import paper_helper as _facade
        notice = getattr(_facade, "content_sources_notice", content_sources_notice)()
    comments = "".join("% " + line + "\n" for line in notice.splitlines())
    return _CONTENT_SOURCE_TEX_BEGIN + comments + _CONTENT_SOURCE_TEX_END + source


def _with_content_source_pdf_metadata(pdf_bytes: bytes, notice: str) -> bytes:
    """Attach scoped credits to document metadata without touching page content."""
    import pymupdf

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        keys = {"title", "author", "subject", "keywords", "creator", "producer",
                "creationDate", "modDate", "trapped"}
        metadata = {key: value for key, value in (document.metadata or {}).items() if key in keys}
        subject = metadata.get("subject", "") or ""
        notice = notice.rstrip()
        if notice in subject:
            return pdf_bytes
        metadata["subject"] = subject.rstrip() + ("\n\n" if subject else "") + notice
        document.set_metadata(metadata)
        return document.tobytes()

# Only these known, offline TeX Live packages may be inserted automatically.
# A model response can never add a package to this allowlist at runtime.
_AUTO_LATEX_PACKAGES = frozenset({
    "amsmath",
    "cancel",
    "extarrows",
    "graphicx",
    "mathtools",
    "mhchem",
    "siunitx",
    "yhmath",
})
_MAX_AUTO_PACKAGE_REPAIRS = 3

_FIGURE_SIZE_LIMITS = {
    size: tuple(f"{value:.1f}cm" for value in dimensions)
    for size, dimensions in DETACHED_FIGURE_SIZE_CM.items()
}
_DEFAULT_FIGURE_MAX_HEIGHT = "6.0cm"
_TABLE_IMAGE_MAX_HEIGHT = f"{TABLE_IMAGE_MAX_HEIGHT_CM:.1f}cm"
_COMPACT_CHOICE_IMAGE_LIMITS = tuple(f"{value:.1f}cm" for value in COMPACT_CHOICE_IMAGE_SIZE_CM)


def _normalize_figure_size(value: object) -> str:
    figure_size = str(value or "auto").strip().lower()
    return figure_size if figure_size in {"auto", *_FIGURE_SIZE_LIMITS} else "auto"


def _figure_height_limit_cm(figure_size: str) -> float:
    height = (
        _DEFAULT_FIGURE_MAX_HEIGHT
        if figure_size == "auto"
        else _FIGURE_SIZE_LIMITS[figure_size][1]
    )
    return float(height.removesuffix("cm"))


def _bounded_includegraphics(filename: str, width: str, height: str) -> str:
    """Render an image within both its requested cap and the current line box."""

    image = (
        rf"\includegraphics[max width={width},max height={height},keepaspectratio]"
        rf"{{{filename}}}"
    )
    return rf"\adjustbox{{max width=\linewidth}}{{{image}}}"


def _bounded_tikz(
    tikz_code: str,
    *,
    figure_size: str,
    figure_align: str,
) -> str:
    """Keep right-side TikZ safe while allowing explicit larger lower figures."""

    if figure_size == "auto":
        # Preserve the historical automatic TikZ width while still respecting
        # the active line/minipage box and a finite vertical budget.
        resized = rf"\resizebox{{4.5cm}}{{!}}{{{tikz_code}}}"
        return (
            rf"\adjustbox{{max width=\linewidth,max height={_DEFAULT_FIGURE_MAX_HEIGHT},"
            rf"keepaspectratio}}{{{resized}}}"
        )

    width, height = _FIGURE_SIZE_LIMITS[figure_size]
    if figure_align == "right":
        width = "5.0cm"
    bounded = (
        rf"\adjustbox{{max width={width},max height={height},keepaspectratio}}"
        rf"{{{tikz_code}}}"
    )
    return rf"\adjustbox{{max width=\linewidth}}{{{bounded}}}"


def build_restricted_tex_environment(output_dir: str) -> dict[str, str]:
    """Build a minimal kpathsea policy for compiling untrusted question TeX."""

    env = os.environ.copy()
    # ``p`` forbids absolute and parent-directory input/output while keeping
    # normal TeX tree package lookup available.  TEXMFOUTPUT pins generated
    # artifacts to the per-request temporary directory.
    env["openin_any"] = "p"
    env["openout_any"] = "p"
    env["TEXMFOUTPUT"] = os.path.abspath(output_dir)
    return env

def clean_choice_stem_parentheses(text: str) -> str:
    """清洗选择题末尾的空括号，并保持数学定界符平衡。

    OCR 可能会把空括号识别为 ``$(\\quad)$`` 或 ``（$\\quad$）``。
    这些定界符必须和括号一起移除，否则会遗留孤立的 ``$$``
    并让 XeLaTeX 后续一直处于数学模式。
    """
    if not text:
        return ""
    text = text.strip()

    blank = r'(?:\\quad|\\qquad|\\hspace\{[^{}]*\}|[\s\xa0\u3000_])*'
    plain_parens = rf'[\(（]\s*{blank}\s*[\)）]'
    math_wrapped_parens = rf'\$\s*{plain_parens}\s*\$'
    math_inside_parens = rf'[\(（]\s*\$\s*{blank}\s*\$\s*[\)）]'
    pattern = (
        rf'(?:[\s\xa0\u3000]*(?:{math_wrapped_parens}|'
        rf'{math_inside_parens}|{plain_parens}))+[\s\xa0\u3000]*$'
    )
    cleaned = re.sub(pattern, '', text).strip()
    cleaned = re.sub(r'\\paren\b', '', cleaned).strip()

    # 仅在未闭合的数学内容后补 "$"。若末尾本身就是孤立 "$"，
    # 直接移除；追加另一个 "$" 会把它变成未闭合的行间数学定界符 "$$"。
    dollars = list(re.finditer(r'(?<!\\)\$', cleaned))
    if len(dollars) % 2 != 0:
        last_dollar = dollars[-1]
        if cleaned[last_dollar.end():].strip():
            cleaned += "$"
        else:
            cleaned = cleaned[:last_dollar.start()].rstrip()

    return cleaned


def _export_literal_ranges(text: str, *, include_table_cells: bool = False) -> list[tuple[int, int]]:
    ranges = markdown_literal_ranges(text, include_links=False)
    images = [match.span() for match in _MARKDOWN_IMAGE_RE.finditer(text)]
    tables = [] if include_table_cells else [(table.start, table.end) for table in find_markdown_tables(text)]
    ranges = [(start, end) for start, end in ranges
              if not any(left <= start and end <= right for left, right in tables)]
    ranges.extend(
        (start, end) for start, end in _reference_literal_ranges(text, tex_comments=False)
        if not text[start:end].startswith("![")
        and not any(left <= start and end <= right for left, right in images)
        and not any(left <= start and end <= right for left, right in tables)
    )
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _protect_export_literals(text: str, token_prefix: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """Keep source examples intact; actual standalone TikZ remains a visual slot."""
    output, literals, visuals = [], {}, {}
    cursor = 0
    for start, end in _export_literal_ranges(text):
        original = text[start:end]
        is_drawing = original.startswith(r"\begin{tikzpicture}") and original.endswith(r"\end{tikzpicture}")
        blocks = visuals if is_drawing else literals
        token = f"{token_prefix}{'N' if is_drawing else 'L'}{len(blocks)}END"
        blocks[token] = original
        output.extend((text[cursor:start], token))
        cursor = end
    output.append(text[cursor:])
    return "".join(output), literals, visuals


def _split_export_image_anchors(text: str) -> tuple[str, str]:
    """Use normal anchor rules, without reading environments inside source examples."""
    text = strip_source_attribution_comment(text)
    chars = list(text)
    for start, end in _export_literal_ranges(text, include_table_cells=True):
        for index in range(start, end):
            if not chars[index].isspace():
                chars[index] = "X"
    # The shared anchor splitter only needs image boundaries. Mask each full
    # link at the same source offsets so ')' in a title cannot truncate it or
    # expose literal environment commands from its alt/title to the splitter.
    for match in _MARKDOWN_IMAGE_RE.finditer(text):
        if chars[match.start()] == "!":
            start, end = match.span()
            chars[start:end] = "![](" + "X" * (end - start - 5) + ")"
    scan = "".join(chars)
    _, tail = split_image_anchors(scan)
    if not tail:
        return text, ""
    start = len(scan.rstrip()) - len(tail)
    return text[:start].rstrip(), text[start:].strip()


def _export_image_layouts(value, content: str) -> dict:
    """Normalize against real paths without title/angle syntax in the copy."""
    canonical = _MARKDOWN_IMAGE_RE.sub(
        lambda match: "![](" + match.group("path") + ")", content,
    )
    return normalize_image_layouts(value, canonical)


def _place_export_choice_paren(text: str, visual_tokens: set[str], *, append: bool) -> str:
    """Put one answer blank at the prose tail, before trailing standalone figures.

    Images have protected slots at this stage. Tables, complete math and
    source examples cannot provide an option boundary or an answer blank.
    Only an empty terminal placeholder is removed; meaningful parentheses
    and placeholders in earlier prose/structures are retained.
    """
    def mask(value: str) -> str:
        return "".join(char if char in "\r\n" else " " for char in value)

    scan = _replace_delimited_math(text, mask)
    scan = _replace_latex_environments(scan, lambda value, name: mask(value))
    choices = re.search(r"\\begin\{choices\}|^[ \t]*[-*]?[ \t]*[A-D][.、][ \t]+", scan, re.MULTILINE)
    boundary = choices.start() if choices else len(text)
    stem, rest = text[:boundary].rstrip(), text[boundary:]
    visual_start = len(stem)
    # Strip no source bytes from the visual tail; just locate its first slot.
    while True:
        before = stem[:visual_start].rstrip()
        token = next((item for item in visual_tokens if before.endswith(item)), None)
        if token is None:
            break
        visual_start = len(before) - len(token)
    prose_end = len(stem[:visual_start].rstrip())
    prose, figures = stem[:prose_end], stem[prose_end:]
    blank = r"(?:\\quad|\\qquad|\\hspace\{[^{}]*\}|[\s\xa0\u3000_])*"
    plain = rf"[(（]{blank}[)）]"
    dollar_blank = rf"\${blank}\$"
    tex_blank = rf"\\\({blank}\\\)"
    empty = (
        rf"(?:\${plain}\$|\\\({plain}\\\)|"
        rf"[(（](?:{dollar_blank}|{tex_blank})[)）]|{tex_blank}|{plain}|\\paren\b)\s*$"
    )
    while match := re.search(empty, prose):
        # An escaped delimiter belongs to the source, not to the blank syntax.
        if (len(prose[:match.start()]) - len(prose[:match.start()].rstrip("\\"))) % 2:
            break
        prose = prose[:match.start()].rstrip()
    # Preserve the legacy lone OCR dollar repair, without changing paired math.
    if prose.endswith("$") and len(re.findall(r"(?<!\\)\$", prose)) % 2:
        prose = prose[:-1].rstrip()
    if append:
        prose += r" \paren"
    return prose + figures + ("\n" if rest else "") + rest


def _export_choices_start(text: str) -> int | None:
    """Find the real choices boundary after protected source has been restored."""
    chars = list(text)
    for start, end in [*markdown_literal_ranges(text, include_links=False),
                       *_reference_literal_ranges(text, tex_comments=False)]:
        for index in range(start, end):
            if chars[index] not in "\r\n":
                chars[index] = " "
    def mask(value: str) -> str:
        return "".join(char if char in "\r\n" else " " for char in value)
    scan = _replace_delimited_math("".join(chars), mask)
    scan = _replace_latex_environments(scan, lambda value, name: mask(value))
    match = re.search(r"\\begin\{choices\}", scan)
    return match.start() if match else None

def format_stem_paragraphs(stem_text: str) -> str:
    r"""
    Safely assemble question stem lines into coherent LaTeX paragraphs.
    1. Preserves explicit double line breaks (empty lines) intended by the user.
    2. Identifies sub-question & note starts ONLY at line start (e.g. (1), (2), (a), (b), ①, ②, 注：, 提示：),
       placing each into a separate LaTeX paragraph with standard 2em indentation.
    3. Keeps block LaTeX environments (e.g. \begin{...}, \end{...}, $$) intact without inline space merging.
    4. Recombines single line breaks inside the same paragraph into a space for continuous TeX wrapping.
    """
    if not stem_text:
        return ""
        
    lines_list = stem_text.split('\n')
    paragraphs = []
    current_para = []

    for line in lines_list:
        line_str = line.strip()
        
        # 遇到显式空行，代表原作者故意留下的独立段落，直接收尾当前段落
        if not line_str:
            if current_para:
                paragraphs.append(" ".join(current_para))
                current_para = []
            continue
            
        # 判定是否为小问或独立提示/注记开头
        is_sub_start = bool(re.match(r'^([（(]?[0-9a-zA-Z一二三四五六七八九十]+[）\.\)]|①|②|③|④|⑤|【|注[:：]|提示[:：])', line_str))
        # 判定是否为独立块级 TeX 环境
        is_block_env = bool(re.match(r'^(\$\||\\begin\{|\\end\{)', line_str))
        
        if (is_sub_start or is_block_env) and current_para:
            paragraphs.append(" ".join(current_para))
            current_para = [line_str]
        else:
            current_para.append(line_str)

    if current_para:
        paragraphs.append(" ".join(current_para))

    return "\n\n".join(paragraphs)

_MARKDOWN_IMAGE_RE = re.compile(
    r'!\[(?:\\.|[^\]\\])*\]\([ \t]*(?P<angle><)?'
    r'(?P<path>(?(angle)[^>\n]+|[^\s)]+))(?(angle)>)'
    r'''(?:[ \t]+(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\((?:\\.|[^)\\\n])*\)))?[ \t]*\)'''
)


def _should_preserve_inline_image_positions(content: str) -> bool:
    """Keep images anchored when authored content continues after the first one.

    A trailing image or trailing cluster remains eligible for the historical
    ``figure_align`` layout.  Images inside tables, between sub-questions, or
    before later explanatory text must stay where the author inserted them.
    """

    text = str(content or "")
    matches = list(_MARKDOWN_IMAGE_RE.finditer(text))
    if not matches:
        return False
    trailing = _MARKDOWN_IMAGE_RE.sub("", text[matches[0].start():]).strip()
    return bool(trailing)


def _tikz_image_key(path: str) -> str:
    """Match upload URL aliases without conflating files in different folders."""
    return re.sub(r"^/?(?:static/)?uploads/", "", str(path or "").strip())


def _inline_tikz_sources(content: str, assets: list, legacy_code: str) -> dict[str, str]:
    sources = {}
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        key = _tikz_image_key(asset.get("image_path"))
        code = str(asset.get("tikz_code") or "").strip()
        if key and code:
            sources[key] = code

    # Old records have one source but no explicit image/source association.
    # Only infer it when there is exactly one distinct rendered TikZ image.
    if not assets and legacy_code:
        candidates = {
            _tikz_image_key(match.group("path"))
            for match in _MARKDOWN_IMAGE_RE.finditer(content)
            if os.path.basename(match.group("path")).startswith("tikz_")
        }
        if len(candidates) == 1:
            sources[candidates.pop()] = legacy_code
    return sources


def _image_is_inside_table_environment(content: str, position: int) -> bool:
    # Alt/title text is metadata, including any literal TeX commands in it.
    prefix = _MARKDOWN_IMAGE_RE.sub("", content[:position])
    table_environments = (
        "tabular",
        "tabular*",
        "tabularx",
        "longtable",
        "tblr",
        "longtblr",
        "talltblr",
    )
    return any(
        prefix.rfind(rf"\begin{{{environment}}}")
        > prefix.rfind(rf"\end{{{environment}}}")
        for environment in table_environments
    )


def _image_is_inside_choices_environment(content: str, position: int) -> bool:
    prefix = _MARKDOWN_IMAGE_RE.sub("", content[:position])
    return prefix.rfind(r"\begin{choices}") > prefix.rfind(r"\end{choices}")


def _read_balanced_latex_group(source: str, start: int) -> tuple[str, int] | None:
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


def _bound_full_width_multicolumns(body: str) -> str:
    source = str(body or "")
    command = r"\multicolumn"
    output: list[str] = []
    cursor = 0
    while True:
        start = source.find(command, cursor)
        if start < 0:
            output.append(source[cursor:])
            break
        output.append(source[cursor:start])
        group_cursor = start + len(command)
        groups: list[tuple[str, int]] = []
        valid = True
        for _ in range(3):
            while group_cursor < len(source) and source[group_cursor].isspace():
                group_cursor += 1
            group = _read_balanced_latex_group(source, group_cursor)
            if group is None:
                valid = False
                break
            groups.append(group)
            group_cursor = group[1]
        if not valid or groups[0][0].strip() != "3":
            output.append(command)
            cursor = start + len(command)
            continue

        original_spec = groups[1][0].strip()
        alignment = (
            r"\raggedright\arraybackslash"
            if "l" in original_spec.lower()
            else r"\raggedleft\arraybackslash"
            if "r" in original_spec.lower()
            else r"\centering\arraybackslash"
        )
        left_rule = "|" if original_spec.startswith("|") else ""
        right_rule = "|" if original_spec.endswith("|") else ""
        bounded_spec = (
            left_rule
            + rf">{{{alignment}}}p{{\dimexpr\linewidth-2\tabcolsep-2\arrayrulewidth\relax}}"
            + right_rule
        )
        output.append(
            rf"\multicolumn{{3}}{{{bounded_spec}}}{{{groups[2][0]}}}"
        )
        cursor = groups[2][1]
    return "".join(output)


def _normalize_simple_three_column_tables(content: str) -> str:
    """Give OCR-style three-column comparison tables bounded wrapping columns."""

    pattern = re.compile(
        r"\\begin\{tabular\}\s*\{(?P<spec>[^{}]*)\}"
        r"(?P<body>[\s\S]*?)\\end\{tabular\}",
        re.IGNORECASE,
    )

    def replace(match: re.Match) -> str:
        normalized_spec = re.sub(r"\s+", "", match.group("spec"))
        if normalized_spec != "|c|c|c|":
            return match.group(0)
        column_spec = (
            r"|>{\centering\arraybackslash}m{4em}"
            r"|>{\centering\arraybackslash}X"
            r"|>{\centering\arraybackslash}X|"
        )
        body = _bound_full_width_multicolumns(match.group("body"))
        return (
            rf"\noindent\begin{{tabularx}}{{\linewidth}}{{{column_spec}}}"
            f"{body}"
            r"\end{tabularx}"
        )

    return pattern.sub(replace, content)


def _normalize_display_array_tags(content: str) -> str:
    """Adapt a sole display tag to amsmath's exportable display context.

    amsmath forbids tags inside array cells and raw $$ displays. A complete,
    sole simple array may move its tag out; tagged $$ uses the equivalent
    amsmath-aware \\[ shell. Rows and tag text stay unchanged.
    Ambiguous structures and literal content are left exactly as authored.
    """
    source = str(content or "")
    ranges: list[tuple[int, int]] = []
    literal = re.compile(
        r"```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|`[^`]*`|"
        r"\\begin\{(?P<env>tikzpicture|verbatim\*?|Verbatim\*?|lstlisting|minted|comment)\}"
        r"[\s\S]*?(?:\\end\{(?P=env)\}|$)|"
        r"(?i:<(?:pre|code)\b[^>]*>[\s\S]*?(?:</(?:pre|code)\s*>|$))|"
        r"\\(?:verb|Verb|lstinline)\*?(?:\[[^]\n]*\])?(?P<sep>[^\w\s{])"
        r"[^\n]*?(?P=sep)"
    )
    ranges.extend((match.start(), match.end()) for match in literal.finditer(source))
    for match in re.finditer(r"\\(?:detokenize|url|path|texttt)\s*\{", source):
        group = _read_balanced_latex_group(source, match.end() - 1)
        ranges.append((match.start(), group[1] if group else len(source)))
    display = re.compile(r"\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]")

    def replace(match: re.Match) -> str:
        start, end = match.span()
        if any(first < end and last > start for first, last in ranges):
            return match[0]
        if ((start > 0 and source[start - 1] in "\\$")
                or (end < len(source) and source[end] == "$")):
            return match[0]
        original = match[0]
        inner = original[2:-2]
        array = re.fullmatch(
            r"(?P<before>\s*\\begin\{array\}\s*\{[lcr|\s]+\})"
            r"(?P<body>[\s\S]*?)(?P<after>\\end\{array\}\s*)", inner)
        if array is None and original[:2] != "$$":
            return original
        body = array["body"] if array is not None else inner
        if re.search(r"\\(?:begin|end)\{|(?<!\\)%", body):
            return original
        tags = list(re.finditer(r"(?<!\\)\\tag\*?\s*\{", body))
        if len(tags) != 1:
            return original
        tag = tags[0]
        depth = 0
        index = 0
        while index < tag.start():
            if body[index] == "\\":
                index += 2
                continue
            depth += (body[index] == "{") - (body[index] == "}")
            if depth < 0:
                return original
            index += 1
        if depth:
            return original
        group = _read_balanced_latex_group(body, tag.end() - 1)
        if group is None:
            return original
        depth = index = 0
        while index < len(body):
            if body[index] == "\\":
                index += 2
                continue
            depth += (body[index] == "{") - (body[index] == "}")
            if depth < 0:
                return original
            index += 1
        if depth:
            return original
        tag_source = body[tag.start():group[1]]
        new_body = body[:tag.start()] + body[group[1]:]
        rendered = (array["before"] + new_body + array["after"] + tag_source
                    if array is not None else inner)
        opening, closing = (r"\[", r"\]") if original[:2] == "$$" else (original[:2], original[-2:])
        return opening + rendered + closing

    return display.sub(replace, source)

def clean_content_for_latex(
    content: str,
    q_type: str = "",
    is_answer: bool = False,
    preserve_image_positions: bool = False,
    tikz_sources: dict[str, str] | None = None,
    image_layouts: dict | None = None,
) -> str:
    r"""
    Clean markdown/LaTeX question content for exam-zh LaTeX document export based on 试卷类模板.tex.
    Preserves math delimiters $...$ and $$...$$, tikz code, and handles choices & \paren environments.
    """
    if not content:
        return r"\paren" if q_type in {"single_choice", "multi_choice"} else ""
    
    text = strip_source_attribution_comment(content)
    token_prefix = "MATHBANKTIKZ" + hashlib.sha256(text.encode()).hexdigest()
    while token_prefix in text or any(token_prefix in code for code in (tikz_sources or {}).values()):
        token_prefix += "X"
    text, literal_blocks, tikz_blocks = _protect_export_literals(text, token_prefix)
    text = text.strip()
    # Repair legacy/model-only math wrappers in the export copy. Do not run
    # general underscore normalization over historical question source here.
    from .fillin_placeholders import normalize_fillin_placeholder_clusters
    text = normalize_fillin_cjk_boundaries(
        normalize_fillin_placeholder_clusters(normalize_fillin_math_wrappers(text))
    )
    visual_tokens = set(tikz_blocks)
    text = normalize_school_math_symbols(text, target="latex")
    text = _normalize_display_array_tags(text)
    # Interpret only complete Markdown table blocks before image conversion:
    # their images must be sized against a cell, rather than the whole page.
    text = replace_markdown_tables_for_latex(text)
    # Restore source/TikZ only after prose/table/choice transformations. A '%'
    # inside a drawing or literal example must never swallow following code.
    
    # A standalone drawing does not own unrelated raster images. Only an
    # explicit path/source association below may replace a preview with TikZ.

    # Four image-only options form one compact row. Mark only complete groups;
    # prose, multi-image options and authored choices/image settings keep their layout.
    compact_choice_ranges = []
    choice_offset = 0

    def compact_image_choices(match):
        nonlocal choice_offset
        parts = re.split(r"\\item\b", match.group(1))
        image_matches = [_MARKDOWN_IMAGE_RE.fullmatch(part.strip()) for part in parts[1:]]
        if len(parts) == 5 and not parts[0].strip() and all(image_matches) and not any(
            (image_layouts or {}).get(image_key(image.group("path"))) for image in image_matches
        ):
            replacement = r"\begin{choices}[columns=4,label-pos=left]" + match.group(1) + r"\end{choices}"
            start = match.start() + choice_offset
            compact_choice_ranges.append((start, start + len(replacement)))
            choice_offset += len(replacement) - len(match.group(0))
            return replacement
        return match.group(0)

    text = re.sub(r"\\begin\{choices\}([\s\S]*?)\\end\{choices\}", compact_image_choices, text)

    # Convert Markdown images ![](/static/uploads/xxx.png) or ![](uploads/xxx.png) to \includegraphics{...}
    def replace_img(match):
        img_path = match.group("path")
        base_name = os.path.basename(img_path)
        inside_table = _image_is_inside_table_environment(text, match.start())
        inside_choices = _image_is_inside_choices_environment(text, match.start())
        code = (tikz_sources or {}).get(_tikz_image_key(img_path))
        layout = (image_layouts or {}).get(image_key(img_path))
        if any(start <= match.start() < end for start, end in compact_choice_ranges):
            if code:
                if r"\begin{tikzpicture}" not in code:
                    code = "\\begin{tikzpicture}\n" + code + "\n\\end{tikzpicture}"
                rendered = (r"\adjustbox{max width=\linewidth}{"
                            rf"\adjustbox{{max width={_COMPACT_CHOICE_IMAGE_LIMITS[0]},max height={_COMPACT_CHOICE_IMAGE_LIMITS[1]},keepaspectratio}}{{" + code + "\n}}")
            else:
                rendered = _bounded_includegraphics(base_name, *_COMPACT_CHOICE_IMAGE_LIMITS)
            token = f"{token_prefix}N{len(tikz_blocks)}END"
            tikz_blocks[token] = rendered
            return token
        if layout:
            # All values are normalized enums. Wrap the result in a protected
            # token so subsequent prose formatting cannot alter generated TeX.
            width, height = SIZE_CM.get(layout['size'], (9.0, 6.0))
            if inside_table:
                height = min(height, TABLE_IMAGE_MAX_HEIGHT_CM)
            if code:
                if r"\begin{tikzpicture}" not in code:
                    code = "\\begin{tikzpicture}\n" + code + "\n\\end{tikzpicture}"
                visual = rf"\adjustbox{{max width={width}cm,max height={height}cm,keepaspectratio}}{{" + code + "\n}"
            else:
                visual = rf"\includegraphics[max width={width}cm,max height={height}cm,keepaspectratio]{{{base_name}}}"
            visual = r"\adjustbox{max width=\linewidth}{" + visual + "}"
            if inside_table:
                alignment = {'left': 'l', 'center': 'c', 'right': 'r'}[layout['align']]
                rendered = r"\makebox[\linewidth][" + alignment + "]{" + r"\adjustbox{valign=m,margin=0pt 3pt}{" + visual + "}}"
            elif inside_choices:
                # exam-zh measures choices in a horizontal box before choosing
                # columns. Keep alignment in that box, not a paragraph environment.
                alignment = {'left': 'l', 'center': 'c', 'right': 'r'}[layout['align']]
                rendered = r"\makebox[\linewidth][" + alignment + "]{" + visual + "}"
            else:
                environment = {'left': 'flushleft', 'center': 'center', 'right': 'flushright'}[layout['align']]
                rendered = "\\begin{" + environment + "}\n" + visual + "\n\\end{" + environment + "}"
            token = f"{token_prefix}N{len(tikz_blocks)}END"
            tikz_blocks[token] = rendered
            return token if inside_table or inside_choices else "\n" + token + "\n"
        if code:
            if r"\begin{tikzpicture}" not in code:
                code = "\\begin{tikzpicture}\n" + code + "\n\\end{tikzpicture}"
            if inside_table:
                rendered = (
                    r"\adjustbox{valign=m,margin=0pt 3pt}{"
                    rf"\adjustbox{{max width=\linewidth,max height={_TABLE_IMAGE_MAX_HEIGHT},keepaspectratio}}{{"
                    + code + "\n}}"
                )
            elif inside_choices:
                rendered = (
                    r"\adjustbox{max width=\linewidth}{"
                    r"\adjustbox{max width=9.0cm,max height=6.0cm,keepaspectratio}{"
                    + code + "\n}}"
                )
            else:
                rendered = (
                    "\\begin{center}\n"
                    r"\adjustbox{max width=\linewidth}{"
                    r"\adjustbox{max width=9.0cm,max height=6.0cm,keepaspectratio}{"
                    + code + "\n}}\n\\end{center}"
                )
            token = f"{token_prefix}N{len(tikz_blocks)}END"
            tikz_blocks[token] = rendered
            return token if inside_table or inside_choices else "\n" + token + "\n"
        if inside_table:
            return (
                r"\adjustbox{valign=m,margin=0pt 3pt}{"
                rf"\includegraphics[max width=\linewidth,max height={_TABLE_IMAGE_MAX_HEIGHT},keepaspectratio]{{{base_name}}}"
                r"}"
            )
        if inside_choices:
            return _bounded_includegraphics(base_name, "9.0cm", "6.0cm")
        if preserve_image_positions:
            return (
                "\n\\begin{center}\n"
                rf"\includegraphics[max width=9.0cm,max height=6.0cm,keepaspectratio]{{{base_name}}}"
                "\n\\end{center}\n"
            )
        return f"\n\\begin{{center}}\n\\includegraphics[max width=0.85\\linewidth]{{{base_name}}}\n\\end{{center}}\n"
    
    def protected_image(match):
        rendered = replace_img(match)
        if rendered.strip() in tikz_blocks:
            token = rendered.strip()
        else:
            token = f"{token_prefix}N{len(tikz_blocks)}END"
            tikz_blocks[token] = rendered
        if not _image_is_inside_table_environment(text, match.start()) and not _image_is_inside_choices_environment(text, match.start()):
            visual_tokens.add(token)
        return rendered if rendered.strip() == token else token

    text = _MARKDOWN_IMAGE_RE.sub(protected_image, text)
    text = _normalize_simple_three_column_tables(text)

    # A pure authored figure wrapper is one visual slot too. Keep the wrapper
    # and its exact drawing/image body, rather than putting a blank inside it.
    def protected_visual_wrapper(match):
        body = match.group(2)
        used = [token for token in visual_tokens if token in body]
        for token in used:
            body = body.replace(token, "")
        body = re.sub(r"\\centering\b", "", body)
        if not used or body.strip():
            return match.group(0)
        rendered = match.group(0)
        for token in used:
            rendered = rendered.replace(token, tikz_blocks[token])
        token = f"{token_prefix}N{len(tikz_blocks)}END"
        tikz_blocks[token] = rendered
        visual_tokens.add(token)
        return token

    text = re.sub(r"\\begin\{(center|figure|flushleft|flushright)\}([\s\S]*?)\\end\{\1\}", protected_visual_wrapper, text)
    if q_type in {"single_choice", "multi_choice"} or r"\begin{choices}" in text:
        text = _place_export_choice_paren(text, visual_tokens, append=q_type in {"single_choice", "multi_choice"})
    
    # Choice inference and paragraph assembly must never reinterpret complete
    # math shells or the wrapping tables generated above. Restore these before
    # rendered image/TikZ tokens, because a protected table can contain them.
    format_blocks: dict[str, str] = {}

    def save_format_block(value: str) -> str:
        token = f"{token_prefix}F{len(format_blocks)}END"
        format_blocks[token] = value
        return token

    text = re.sub(
        r"\\begingroup\s*\\setlength\{\\tabcolsep\}\{(?:2|4)pt\}"
        r"\s*\\renewcommand\{\\arraystretch\}\{1\.2\}"
        r"\s*\\noindent\\begin\{tabularx\}[\s\S]*?\\end\{tabularx\}\s*\\endgroup",
        lambda match: save_format_block(match[0]), text)
    math_output: list[str] = []
    cursor = copied = 0

    def is_escaped(position: int) -> bool:
        preceding = position - 1
        while preceding >= 0 and text[preceding] == "\\":
            preceding -= 1
        return (position - preceding - 1) % 2 == 1

    while cursor < len(text):
        opening = next((token for token in ("$$", "$", r"\(", r"\[")
                        if text.startswith(token, cursor)), None)
        if opening is None or is_escaped(cursor):
            cursor += 1
            continue
        closing = {r"\(": r"\)", r"\[": r"\]"}.get(opening, opening)
        end = text.find(closing, cursor + len(opening))
        while end >= 0 and is_escaped(end):
            end = text.find(closing, end + len(closing))
        if end < 0:
            cursor += len(opening)
            continue
        end += len(closing)
        math_output.extend((text[copied:cursor], save_format_block(text[cursor:end])))
        cursor = copied = end
    math_output.append(text[copied:])
    text = "".join(math_output)


    # Check choices formatting: if markdown list like - A. xx - B. xx, convert to \begin{choices}
    if r"\begin{choices}" not in text and re.search(r'^\s*[-*]?\s*[A-D][\.、\s]', text, re.MULTILINE):
        lines = text.split('\n')
        stem_lines = []
        choices_items = []
        for line in lines:
            m = re.match(r'^\s*[-*]?\s*([A-D])[\.、\s]+(.*)', line)
            if m:
                choices_items.append(f"    \\item {m.group(2).strip()}")
            else:
                if not choices_items:
                    stem_lines.append(line)
                else:
                    stem_lines.append(line)
        if choices_items:
            choices_block = "  \\begin{choices}\n" + "\n".join(choices_items) + "\n  \\end{choices}"
            text = "\n".join(stem_lines).strip() + "\n" + choices_block

    if is_answer:
        # 解答/解析步骤（is_answer=True）：在带小问/解答步骤前自动补全空行
        text = re.sub(r'([^\n])\n(?=[（(]?[0-9一二三四五六七八九十]+[）\.\)]|解[:：]|证明[:：]|因为|所以|故|又因为|由|综上|因此|得|【)', r'\1\n\n', text)
    else:
        # 题干文本处理：安全地按行首拆分与段落重组
        text = format_stem_paragraphs(text)

    for token, original in reversed(list(format_blocks.items())):
        text = text.replace(token, original)
    for token, rendered in tikz_blocks.items():
        text = text.replace(token, rendered)
    for token, original in literal_blocks.items():
        text = text.replace(token, original)
    return text

def _escape_paper_type_label(value: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}",
        "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
        "$": r"\textdollar{}", "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
    }
    return "".join(replacements.get(char, char) for char in value)


def _paper_font_size(role: str) -> str:
    size, leading = PAPER_TYPOGRAPHY_BP[role]
    return rf"\fontsize{{{size:g}bp}}{{{leading:g}bp}}\selectfont"
