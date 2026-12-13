"""LaTeX compilation, PDF cache and answer-sheet/ZIP packaging."""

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
    _MARKDOWN_IMAGE_RE, _with_content_source_pdf_metadata,
    _with_content_source_tex_notice, build_restricted_tex_environment,
)

_PDF_CACHE_LOCK = threading.Lock()
_PDF_CACHE = OrderedDict()  # key -> (pdf_bytes, log_or_err)
_MAX_PDF_CACHE_SIZE = 20
_PDF_VALIDATION_POLICY = "glyph-check-v1"


def _facade():
    from . import paper_helper
    return paper_helper


def _cache():
    return getattr(_facade(), "_PDF_CACHE", _PDF_CACHE)


def _cache_lock():
    return getattr(_facade(), "_PDF_CACHE_LOCK", _PDF_CACHE_LOCK)


def _cache_limit():
    return getattr(_facade(), "_MAX_PDF_CACHE_SIZE", _MAX_PDF_CACHE_SIZE)


def _source_notice():
    return getattr(_facade(), "content_sources_notice", content_sources_notice)()


def _pdf_metadata():
    return getattr(_facade(), "_with_content_source_pdf_metadata",
                   _with_content_source_pdf_metadata)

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

def _latex_compile_log(processes: list, temp_dir: str) -> str:
    """Read evidence before truncating it or allowing another pass to overwrite it."""
    log_parts = []
    for proc in processes:
        if proc is None:
            continue
        log_parts.extend((getattr(proc, "stdout", "") or "", getattr(proc, "stderr", "") or ""))
    log_path = os.path.join(temp_dir, "paper.log")
    if os.path.exists(log_path):
        with open(log_path, "r", encoding="utf-8", errors="ignore") as log_file:
            log_parts.append(log_file.read())
    return "\n".join(part for part in log_parts if part)


def _latex_failure_message(processes: list, temp_dir: str) -> str:
    """Collect actionable errors, including missing glyphs in a successful run."""
    log_txt = _latex_compile_log(processes, temp_dir)
    # Missing-character diagnostics can occur anywhere in a long log. Keep
    # their complete lines and adjacent source evidence ahead of the summary.
    glyph_blocks = []
    log_lines = log_txt.splitlines()
    for index, line in enumerate(log_lines):
        if "Missing character:" in line:
            glyph_blocks.append("\n".join(log_lines[max(0, index - 1):index + 7]))
    first_error = log_txt.find("\n!")
    if len(log_txt) <= 8000:
        diagnostic = log_txt
    elif first_error >= 0:
        diagnostic = f"{log_txt[max(0, first_error - 1000):first_error + 3000]}\n...\n{log_txt[-4000:]}"
    else:
        diagnostic = f"{log_txt[:2000]}\n...\n{log_txt[-6000:]}"
    glyph_evidence = "\n".join(dict.fromkeys(glyph_blocks))[:12000]
    if glyph_evidence:
        diagnostic = glyph_evidence + "\n" + diagnostic
    # Scanning an unclosed question body may reach EOF without a source line.
    # Preserve the bounded runtime scopes after the (possibly truncated) log;
    # only the dedicated runaway-environment diagnostic consumes these events.
    runtime_events = [line for line in log_lines if re.fullmatch(
        r"MathBank-Question-(?:Start: \d+ \d+ (?:content|answer_markdown)|Finish: \d+)", line.strip())]
    if runtime_events:
        diagnostic += "\nMathBank compilation scope events:\n" + "\n".join(runtime_events[-128:])
    return f"编译失败，无法生成完整 PDF:\n{diagnostic}"


def _has_latex_package(tex_content: str, package: str) -> bool:
    for match in re.finditer(r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\{([^}]*)\}", tex_content):
        packages = {item.strip() for item in match.group(1).split(",")}
        if package in packages:
            return True
    return False


def _inject_latex_package(tex_content: str, package: str) -> str | None:
    """Insert an allowlisted package without changing generated source line numbers."""
    if package not in _AUTO_LATEX_PACKAGES or _has_latex_package(tex_content, package):
        return None
    document_class = re.search(r"\\documentclass(?:\[[^\]]*\])?\{[^}]+\}", tex_content)
    if not document_class:
        return None
    insertion = document_class.group(0) + rf"\usepackage{{{package}}}"
    return tex_content[:document_class.start()] + insertion + tex_content[document_class.end():]


def _clear_latex_intermediates(temp_dir: str) -> None:
    for suffix in ("aux", "log", "out", "toc", "xdv", "pdf"):
        path = os.path.join(temp_dir, f"paper.{suffix}")
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass


def compile_tex_to_pdf(tex_content: str, image_paths: list = None) -> tuple:
    """
    Compiles LaTeX string into PDF using system xelatex.
    Features an in-memory LRU cache based on TeX content and image mtime hashes.
    Returns (pdf_bytes, log_output_or_error).
    """
    if image_paths is None:
        image_paths = []

    try:
        image_paths = assert_tex_image_files([tex_content], image_paths)
    except (OSError, ValueError) as exc:
        return None, str(exc)

    # 1. Compute MD5 Cache Key from TeX content & image modification times
    img_signatures = []
    for img_p in image_paths:
        if os.path.exists(img_p):
            img_signatures.append(f"{img_p}:{os.path.getmtime(img_p)}")
    
    source_notice = _source_notice()
    cache_raw_str = f"{_PDF_VALIDATION_POLICY}||{tex_content}||{'|'.join(img_signatures)}||{source_notice}"
    cache_key = hashlib.md5(cache_raw_str.encode("utf-8")).hexdigest()

    # 2. Check LRU Cache
    with _cache_lock():
        if cache_key in _cache():
            result = _cache().pop(cache_key)
            _cache()[cache_key] = result
            if result[0] is not None:
                print(f"[PDF_CACHE_HIT] Reusing cached PDF. Key: {cache_key[:10]}... (Total Cached: {len(_cache())})", flush=True)
                return result

    # 3. Cache Miss: Perform xelatex compilation
    print(f"[PDF_CACHE_MISS] Compiling TeX via xelatex. Key: {cache_key[:10]}...", flush=True)
    with tempfile.TemporaryDirectory() as temp_dir:
        tex_path = os.path.join(temp_dir, "paper.tex")
        # Copy images into temp_dir
        for img_p in image_paths:
            try:
                shutil.copy(img_p, temp_dir)
            except OSError:
                return None, "导出图片复制失败：" + os.path.basename(img_p)

        # Try compiling with xelatex (requires 2 passes to resolve \pageref{LastPage} and .aux references)
        try:
            cmd = [
                "xelatex",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-file-line-error",
                "paper.tex",
            ]
            # Same-line injection preserves generated source line numbers.
            # Strict reporting supplies an actionable line on current XeTeX;
            # full-log scanning also handles older warning-only output.
            current_tex = r"\tracinglostchars=3\relax " + tex_content
            auto_loaded_packages = []
            failure_message = ""

            for repair_round in range(_MAX_AUTO_PACKAGE_REPAIRS + 1):
                _clear_latex_intermediates(temp_dir)
                with open(tex_path, "w", encoding="utf-8") as tex_file:
                    tex_file.write(current_tex)

                # Pass 1: Generate .aux file and initial layout.
                first_proc = subprocess.run(
                    cmd,
                    cwd=temp_dir,
                    capture_output=True,
                    text=True,
                    timeout=LATEX_EXPORT_TIMEOUT_SECONDS,
                    env=build_restricted_tex_environment(temp_dir),
                )
                if extract_missing_glyphs(_latex_compile_log([first_proc], temp_dir)):
                    return None, _latex_failure_message([first_proc], temp_dir)
                if first_proc.returncode != 0:
                    failure_message = _latex_failure_message([first_proc], temp_dir)
                    local = build_local_latex_diagnostic(failure_message, current_tex)
                    package = str(local.get("package") or "")
                    repaired_tex = _inject_latex_package(current_tex, package)
                    if repair_round < _MAX_AUTO_PACKAGE_REPAIRS and repaired_tex is not None:
                        current_tex = repaired_tex
                        auto_loaded_packages.append(package)
                        continue
                    if auto_loaded_packages:
                        failure_message = (
                            f"[MathBank 自动修复] 已尝试加载宏包：{', '.join(auto_loaded_packages)}。\n"
                            + failure_message
                        )
                    return (None, failure_message)

                # Pass 2: Resolve \pageref{LastPage} and cross references from .aux.
                proc = subprocess.run(
                    cmd,
                    cwd=temp_dir,
                    capture_output=True,
                    text=True,
                    timeout=LATEX_EXPORT_TIMEOUT_SECONDS,
                    env=build_restricted_tex_environment(temp_dir),
                )
                if extract_missing_glyphs(_latex_compile_log([proc], temp_dir)):
                    return None, _latex_failure_message([proc], temp_dir)
                pdf_path = os.path.join(temp_dir, "paper.pdf")
                if proc.returncode == 0 and os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0:
                    with open(pdf_path, "rb") as pf:
                        pdf_bytes = pf.read()
                    pdf_bytes = _pdf_metadata()(pdf_bytes, source_notice)

                    # Save to LRU Cache on success, using the user's original source key.
                    with _cache_lock():
                        if cache_key in _cache():
                            _cache().pop(cache_key)
                        _cache()[cache_key] = (pdf_bytes, proc.stdout)
                        while len(_cache()) > _cache_limit():
                            _cache().popitem(last=False)

                    return (pdf_bytes, proc.stdout)

                failure_message = _latex_failure_message([first_proc, proc], temp_dir)
                local = build_local_latex_diagnostic(failure_message, current_tex)
                package = str(local.get("package") or "")
                repaired_tex = _inject_latex_package(current_tex, package)
                if repair_round < _MAX_AUTO_PACKAGE_REPAIRS and repaired_tex is not None:
                    current_tex = repaired_tex
                    auto_loaded_packages.append(package)
                    continue
                if auto_loaded_packages:
                    failure_message = (
                        f"[MathBank 自动修复] 已尝试加载宏包：{', '.join(auto_loaded_packages)}。\n"
                        + failure_message
                    )
                return (None, failure_message)

            return (None, failure_message or "LaTeX 自动修复后仍未能生成 PDF。")
        except FileNotFoundError:
            return (None, "系统未检测到 xelatex 编译器，请确保已安装 TeX Live / MiKTeX / MacTeX 并加入 PATH。")
        except subprocess.TimeoutExpired:
            return (None, f"LaTeX 编译超时（单次编译超过 {LATEX_EXPORT_TIMEOUT_SECONDS} 秒）。")
        except Exception as e:
            return (None, f"编译过程异常: {str(e)}")

def extract_figures_for_answer_sheet(content: str) -> str:
    """Extract TikZ code or images from question content for answer sheet embedding."""
    if not content:
        return ""
    figs = []
    # 1. TikZ blocks
    tikz_blocks = re.findall(r'(\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\})', content)
    for t in tikz_blocks:
        figs.append(t)
    # 2. Markdown image ![...](path)
    img_matches = [match.group("path") for match in _MARKDOWN_IMAGE_RE.finditer(content)]
    for img_name in img_matches:
        base_n = os.path.basename(img_name)
        if tikz_blocks and base_n.startswith("tikz_"):
            continue
        img_tag = f"\\includegraphics[max width=3.4cm]{{{base_n}}}"
        if img_tag not in figs:
            figs.append(img_tag)
    # 3. Direct \includegraphics
    direct_imgs = re.findall(r'(\\includegraphics(?:\[.*?\])?\{.*?\})', content)
    for d in direct_imgs:
        if d not in figs:
            figs.append(d)
    return "\n".join(figs)

def clear_pdf_cache():
    """Clear all entries in PDF compilation LRU cache."""
    with _cache_lock():
        _cache().clear()
        print("[PDF_CACHE] PDF LRU memory cache cleared.", flush=True)

def build_answer_sheet_latex(title: str, subtitle: str, questions_data: list) -> str:
    """
    Generate Answer Sheet (答题卡.tex) LaTeX code based on templates/答题卡.tex or built-in default.
    Dynamic updates: title, question scores, and embedded TikZ/image nodes for Q15-Q19.
    """
    template_path = str(TEMPLATES_DIR / "答题卡.tex")
    content = ""
    if os.path.exists(template_path):
        try:
            with open(template_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
        except Exception:
            pass

    if not content:
        content = r"""
\documentclass[UTF8, fontset=fandol, 11pt, oneside]{ctexart}
\usepackage{amsmath, amsthm, amssymb, graphicx}
\usepackage[export]{adjustbox}
\usepackage[bookmarks=true, colorlinks, citecolor=blue, linkcolor=black]{hyperref}
\usepackage[a3paper, landscape,left=0.7cm, right=0.7cm, top=0.6cm, bottom=0.6cm]{geometry}
\usepackage{diagbox, tikz, fancyhdr, makecell, caption, float, eso-pic}
\linespread{1.625}
\setcounter{page}{1}
\pagestyle{fancy}
\fancyhf{}
\definecolor{mycolor}{RGB}{255,50,165}
\AddToShipoutPictureFG{%
    \begin{tikzpicture}[remember picture, overlay]
        \fill[black] ([xshift=0.7cm, yshift=0.6cm] current page.south west) rectangle ++(10mm, 6mm);
        \fill[black] ([xshift=13.9cm, yshift=0.6cm] current page.south west) rectangle ++(10mm, 6mm);
        \fill[black] ([xshift=27.1cm, yshift=0.6cm] current page.south west) rectangle ++(10mm, 6mm);
        \fill[black] ([xshift=-0.7cm, yshift=0.6cm] current page.south east) rectangle ++(-10mm, 6mm);
        \fill[black] ([xshift=-0.7cm, yshift=-0.6cm] current page.north east) rectangle ++(-10mm, -6mm);
        \fill[black] ([xshift=0.7cm, yshift=-0.6cm] current page.north west) rectangle ++(10mm, -6mm);
        \fill[black] ([xshift=13.9cm, yshift=-0.6cm] current page.north west) rectangle ++(10mm, -6mm);
        \fill[black] ([xshift=27.1cm, yshift=-0.6cm] current page.north west) rectangle ++(10mm, -6mm);
        \node at (current page.south) [anchor=south, yshift=0.6cm] {\color{mycolor}\textbf{数学答题卡第\thepage 面（共2面）}};
    \end{tikzpicture}%
}
\begin{document}
\centering
\begin{tikzpicture}
    \useasboundingbox (0,0) rectangle (39.2,28.25);
    \node[font=\fontsize{16pt}{16pt}\selectfont] at (6.45,27.3) {\color{mycolor}\textbf{2026年普通高等学校招生全国统一考试}};
    \node[font=\fontsize{22pt}{22pt}\selectfont] at (6.45,26.3){\textbf{数学答题卡}};
    \node at (6.45,25) {考场号：\textcolor{mycolor}{\underline{\hspace{1.3cm}}} \hspace{0.6em}座位号：\textcolor{mycolor}{\underline{\hspace{1.3cm}}}\hspace{0.6em}姓名：\textcolor{mycolor}{\underline{\hspace{2.2cm}}} \hspace{0.6em}班级：\textcolor{mycolor}{\underline{\hspace{1.8cm}}}};
    
    \def\rows{10}\def\cols{10}\def\cellw{0.8}\def\cellh{0.5}\def\beginx{4.9}\def\beginy0{24.2}\def\fontHeight{0.6}\def\smallHeight{0.2}\def\selectw{0.5}\def\selecth{0.25}
    \foreach \col [evaluate=\col as \x using \beginx+\col*\cellw] in {0,...,\cols} { \draw[mycolor] (\x, \beginy0-\fontHeight) -- (\x,\beginy0-\fontHeight-\cellw-\cellh*\rows-2*\smallHeight); }
    \draw[mycolor] (\beginx,\beginy0-\fontHeight) -- (\beginx+\cellw*\cols,\beginy0-\fontHeight);
    \draw[mycolor] (\beginx,\beginy0) -- (\beginx+\cellw*\cols,\beginy0);
    \draw[mycolor] (\beginx,\beginy0) -- (\beginx,\beginy0-\fontHeight);
    \draw[mycolor] (\beginx+\cellw*\cols,\beginy0) -- (\beginx+\cellw*\cols,\beginy0-\fontHeight);
    \draw[mycolor] (\beginx,\beginy0-\fontHeight-\cellw) -- (\beginx+\cellw*\cols,\beginy0-\fontHeight-\cellw);
    \draw[mycolor] (\beginx,\beginy0-\fontHeight-\cellw-\smallHeight*2-\cellh*\rows) -- (\beginx+\cellw*\cols,\beginy0-\fontHeight-\cellw-\smallHeight*2-\cellh*\rows);
    \node at (\beginx+0.5*\cols*\cellw,\beginy0-0.5*\fontHeight) {\small\textbf{考\hspace{1em}生\hspace{1em}号}};
    \foreach \row in {1,...,\rows} {
        \foreach \col in {1,...,\cols} {
            \node at (\beginx+\col*\cellw-0.5*\cellw,\beginy0-\fontHeight-\cellw-\smallHeight-\row*\cellh+0.5*\cellh) {\footnotesize\textcolor{mycolor}{\the\numexpr \row - 1 \relax}};
            \draw[mycolor] (\beginx+\col*\cellw-0.5*\cellw-0.5*\selectw+0.25*\selectw,\beginy0-\fontHeight-\cellw-\smallHeight-\row*\cellh+0.5*\cellh+0.5*\selecth) -- ++(-0.25*\selectw,0) -- ++(0,-\selecth) -- ++(0.25*\selectw,0);
            \draw[mycolor] (\beginx+\col*\cellw-0.5*\cellw-0.5*\selectw+0.75*\selectw,\beginy0-\fontHeight-\cellw-\smallHeight-\row*\cellh+0.5*\cellh+0.5*\selecth) -- ++(0.25*\selectw,0) -- ++(0,-\selecth) -- ++(-0.25*\selectw,0);
        }
    }
    \foreach \row in {1,...,\rows} { \fill[black] (-0.7,\beginy0-\fontHeight-\cellw-\smallHeight-\row*\cellh+0.5*\cellh+0.5*\selecth) rectangle ++(\selectw,-\selecth); }
    \foreach \col in{1,2,...,15} { \fill[black] (\beginx+\col*\cellw-0.5*\cellw-0.5*\selectw-4.5,28.1) rectangle ++(\selectw,-\selecth); }

    \def\startx{0}\def\starty{24.2}\def\squarew{4.7}\def\squareh{6.8}\def\fontmarginx{0.1}\def\fontmarginy{0.1}
    \draw[mycolor] (\startx,\starty) rectangle ++(\squarew,-\squareh);
    \node[text width=4.3cm,align=left,anchor=north west] at (\startx+\fontmarginx,\starty-\fontmarginy)
        {\fontsize{8pt}{8pt}\selectfont\textbf{注意事项}：\\1．答题前，考生务必用黑色字迹的钢笔或签字笔将考场号、座位号、姓名和考生号填写在答题卡上，并用2B铅笔将考生号对应的数字涂黑。\\2．选择题的选出每小题答案后，用2B铅笔把答题卡上对应题目的答案标号涂黑。如需改动，用橡皮擦擦干净后，再选其它答案标号涂黑。非选择题的答案不能超出指定答题区域。\\3．答题卡保持卡面整洁，不要折叠和弄破。\\};

    \def\bigx{0}\def\bigy{16.9}\def\bigw{12.9}\def\bigh{16.3}
    \draw[rounded corners=10pt,mycolor] (\bigx,\bigy) rectangle ++(\bigw,-\bigh);

    \def\chosex{0.2}\def\chosey{16.2}\def\chosew{12.5}\def\choseh{2.7}
    \draw[black] (\chosex,\chosey) rectangle ++(\chosew,-\choseh);
    \node[anchor=north west, align=left, font=\fontsize{10pt}{9pt}\selectfont] at (\chosex+0.1, \chosey+0.6) {\textbf{一、选择题}\\};
    \def\chosenumx{0.7}\def\chosenumy{15.67}\def\chosedistancey{0.55}\def\numenglishd{0.7}\def\chosedistancex{0.75}\def\distance{1.1}\def\quantity{11}
    \pgfmathsetmacro{\d}{\numenglishd+3*\chosedistancex+\distance}
    \foreach \row in {0,...,\numexpr\quantity-1\relax} {
        \pgfmathtruncatemacro{\nx}{floor(\row/4)}
        \node at (\chosenumx+\nx*\d,\chosenumy-\row*\chosedistancey+\nx*4*\chosedistancey) {\the\numexpr \row + 1 \relax};
        \foreach \col in {0,1,2,3} {
            \pgfmathsetmacro{\x}{{"A","B","C","D"}[\col]}
            \node at (\chosenumx+\numenglishd+\chosedistancex*\col+\nx*\d,\chosenumy-\row*\chosedistancey+\nx*4*\chosedistancey) {\footnotesize\textcolor{mycolor}{\x}};
            \draw[mycolor] (\chosenumx+\numenglishd-0.25*\selectw+\chosedistancex*\col+\nx*\d,\chosenumy-\row*\chosedistancey+0.5*\selecth+\nx*4*\chosedistancey) -- ++(-0.25*\selectw,0) -- ++(0,-\selecth) -- ++(0.25*\selectw,0);
            \draw[mycolor] (\chosenumx+\numenglishd+0.25*\selectw+\chosedistancex*\col+\nx*\d,\chosenumy-\row*\chosedistancey+0.5*\selecth+\nx*4*\chosedistancey) -- ++(0.25*\selectw,0) -- ++(0,-\selecth) -- ++(-0.25*\selectw,0);
        }
    }
    \foreach \row in{0,1,2,3} { \fill[black] (-0.7,\chosenumy-\row*\chosedistancey+0.5*\selecth) rectangle ++(\selectw,-\selecth); }

    \def\blankx{0.2}\def\blanky{12.8}\def\blankw{12.5}\def\blankh{1.4}
    \def\blanknumx{0.7}\def\blanknumy{12}
    \pgfmathsetmacro{\distancew}{\numenglishd + 3*\chosedistancex + \distance}
    \draw[black] (\blankx,\blanky) rectangle ++(\blankw,-\blankh);
    \node[anchor=north west, align=left, font=\fontsize{10pt}{9pt}\selectfont] at (\blankx+0.1, \blanky+0.6) {\textbf{二、填空题}\\};
    \foreach \row in {0,1,2} {
        \node at (\blanknumx+\row*\distancew+0.1,\blanknumy) {\the\numexpr \row + 12 \relax.};
        \draw[mycolor] (\blanknumx+\row*\distancew+0.4,\blanknumy-0.2) -- ++(\distancew-1,0);
    }
    
    \def\ebx{0.2}\def\eby{10.7}\def\ebw{12.5}\def\ebh{9.5}
    \draw[black] (\ebx,\eby) rectangle ++(\ebw,-\ebh);
    \node[anchor=north west, align=left, font=\fontsize{10pt}{9pt}\selectfont] at (\ebx+0.1, \eby+0.6) {\textbf{三、解答题}\\};
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-\bigh+0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    
    \def\exx{1.5}\def\exy{10.2}
    \node at (\exx,\exy) {15.（13分）};

    \def\bigx{13.2}\def\bigy{27.4}\def\bigw{12.9}\def\bigh{26.8}
    \draw[rounded corners=10pt,mycolor] (\bigx,\bigy) rectangle ++(\bigw,-\bigh);

    \def\ebx{13.4}\def\eby{26.8}\def\ebw{12.5}\def\ebh{25.6}
    \draw[black] (\ebx,\eby) rectangle ++(\ebw,-\ebh);
    \draw (\ebx,\eby-0.25*\ebh) -- (\ebx+\ebw,\eby-0.25*\ebh);
    
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-\bigh+0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    
    \def\exx{14.7}\def\exy{26.3}
    \node at (\exx,\exy-0.25*\ebh) {16.（15分）};
    \node at (\exx,\exy) {\textcolor{mycolor}{\textbf{（续15题）}}};

    \def\bigx{26.4}\def\bigy{27.4}\def\bigw{12.9}\def\bigh{26.8}
    \draw[rounded corners=10pt,mycolor] (\bigx,\bigy) rectangle ++(\bigw,-\bigh);

    \def\ebx{26.6}\def\eby{26.8}\def\ebw{12.5}\def\ebh{25.6}
    \draw[black] (\ebx,\eby) rectangle ++(\ebw,-\ebh);
    
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-\bigh+0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    
    \def\exx{27.9}\def\exy{26.3}
    \node at (\exx,\exy) {17.（15分）};
\end{tikzpicture}
\newpage
\begin{tikzpicture}
    \useasboundingbox (0,0) rectangle (39.2,28.25);
    \def\bigx{0}\def\bigy{27.4}\def\bigw{12.9}\def\bigh{26.8}
    \draw[rounded corners=10pt,mycolor] (\bigx,\bigy) rectangle ++(\bigw,-\bigh);

    \def\ebx{0.2}\def\eby{26.8}\def\ebw{12.5}\def\ebh{25.6}
    \draw[black] (\ebx,\eby) rectangle ++(\ebw,-\ebh);
    
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-\bigh+0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};

    \def\exx{1.5}\def\exy{26.3}
    \node at (\exx,\exy) {18.（17分）};

    \def\bigx{13.2}\def\bigy{27.4}\def\bigw{12.9}\def\bigh{26.8}
    \draw[rounded corners=10pt,mycolor] (\bigx,\bigy) rectangle ++(\bigw,-\bigh);

    \def\ebx{13.4}\def\eby{26.8}\def\ebw{12.5}\def\ebh{25.6}
    \draw[black] (\ebx,\eby) rectangle ++(\ebw,-\ebh);
    \draw (\ebx,\eby-0.5*\ebh) -- (\ebx+\ebw,\eby-0.5*\ebh);
    
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-\bigh+0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    
    \def\exx{14.7}\def\exy{26.3}
    \node at (\exx,\exy-0.5*\ebh) {19.（17分）};
    \node at (\exx,\exy) {\textcolor{mycolor}{\textbf{（续18题）}}};

    \def\bigx{26.4}\def\bigy{27.4}\def\bigw{12.9}\def\bigh{26.8}
    \draw[rounded corners=10pt,mycolor] (\bigx,\bigy) rectangle ++(\bigw,-\bigh);

    \def\ebx{26.6}\def\eby{26.8}\def\ebw{12.5}\def\ebh{25.6}
    \draw[black] (\ebx,\eby) rectangle ++(\ebw,-\ebh);
    
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-\bigh+0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    \node[text=mycolor] at (\bigx+\bigw*0.5,\bigy-0.3) {\small 请在各题目的答题区域内作答，超出黑色矩形边框限定区域的答案无效};
    
    \def\exx{27.9}\def\exy{26.3}
    \node at (\exx,\exy) {\textcolor{mycolor}{\textbf{（续19题）}}};
\end{tikzpicture}
\end{document}
"""

    # Answer-sheet figures use the same ZIP layout as the main paper.  Inject
    # the search path for both the built-in fallback and any future file-backed
    # answer-sheet template without rewriting every \includegraphics command.
    if r"\graphicspath" not in content:
        content = content.replace(
            r"\begin{document}",
            "\\graphicspath{{images/}{./}}\n\\begin{document}",
            1,
        )

    # `max width` is an adjustbox key, not a native graphicx key.  Normalize a
    # file-backed template that loads adjustbox without options, or inject the
    # correct package declaration when the template does not load it at all.
    adjustbox_package = re.compile(
        r"\\usepackage(?:\[([^\]]*)\])?\{adjustbox\}"
    )
    adjustbox_match = adjustbox_package.search(content)
    if adjustbox_match:
        package_options = [
            option.strip()
            for option in (adjustbox_match.group(1) or "").split(",")
            if option.strip()
        ]
        if "export" not in package_options:
            package_options.append("export")
            content = adjustbox_package.sub(
                lambda _match: (
                    f"\\usepackage[{','.join(package_options)}]{{adjustbox}}"
                ),
                content,
                count=1,
            )
    else:
        content = content.replace(
            r"\begin{document}",
            "\\usepackage[export]{adjustbox}\n\\begin{document}",
            1,
        )

    lines = content.splitlines()
    cleaned_lines = []
    for line in lines:
        sline = line.strip()
        if sline.startswith("作者：") or sline.startswith("链接：") or sline.startswith("来源：") or sline.startswith("著作权归作者所有"):
            cleaned_lines.append("% " + line)
        else:
            cleaned_lines.append(line)
    tex_str = "\n".join(cleaned_lines)

    paper_title = title.strip() or "2026年普通高等学校招生全国统一考试"
    tex_str = re.sub(r'202\d年普通高等学校招生全国统一考试', paper_title, tex_str)

    detailed_questions = []
    for item in questions_data:
        q = item.get("question", {})
        if q.get("question_type") == "detailed_answer":
            detailed_questions.append(item)

    # Map for Q15..Q19 (full node line, template line, figure top-right anchor coordinates locked 0.7cm inside right border)
    coords_map = [
        ("15", r"\node at (\exx,\exy) {15.（13分）};", r"\node at (\exx,\exy) {{15.（{score}分）}};", "12.0, 10.2"),
        ("16", r"\node at (\exx,\exy-0.25*\ebh) {16.（15分）};", r"\node at (\exx,\exy-0.25*\ebh) {{16.（{score}分）}};", "25.2, 20.0"),
        ("17", r"\node at (\exx,\exy) {17.（15分）};", r"\node at (\exx,\exy) {{17.（{score}分）}};", "38.4, 26.3"),
        ("18", r"\node at (\exx,\exy) {18.（17分）};", r"\node at (\exx,\exy) {{18.（{score}分）}};", "12.0, 26.3"),
        ("19", r"\node at (\exx,\exy-0.5*\ebh) {19.（17分）};", r"\node at (\exx,\exy-0.5*\ebh) {{19.（{score}分）}};", "25.2, 13.5"),
    ]

    for idx in range(min(5, len(detailed_questions))):
        item = detailed_questions[idx]
        q = item.get("question", {})
        score = item.get("score", 15)
        q_num, default_line, new_line_tmpl, fig_coords = coords_map[idx]

        new_line = new_line_tmpl.format(score=score)

        # Check for figures
        q_content = q.get("content", "")
        content_tikz_assets = q.get("content_tikz_assets", [])
        tikz_codes = [
            str(asset.get("tikz_code") or "").strip()
            for asset in content_tikz_assets
            if isinstance(asset, dict) and str(asset.get("tikz_code") or "").strip()
        ] if isinstance(content_tikz_assets, list) else []
        if not tikz_codes:
            legacy_tikz = q.get("tikz_code", "").strip()
            if legacy_tikz:
                tikz_codes = [legacy_tikz]
        full_content = q_content + ("\n" + "\n".join(tikz_codes) if tikz_codes else "")
        fig_code = extract_figures_for_answer_sheet(full_content)
        if fig_code:
            fig_node = f"\\node[anchor=north east, inner sep=0pt, outer sep=0pt] at ({fig_coords}) {{\\resizebox{{4.2cm}}{{!}}{{{fig_code}}}}};"
            replacement = f"{new_line}\n    {fig_node}"
        else:
            replacement = new_line

        if q.get("id") is not None:
            replacement = (
                f"% MathBank-Question-ID: {q['id']}\n"
                f"% MathBank-Question-Number: {q_num}\n"
                "% MathBank-Field: figure\n"
                + replacement + "\n% MathBank-Question-End\n"
            )
        tex_str = tex_str.replace(default_line, replacement)

    return r"\tracinglostchars=3\relax " + tex_str

def create_tex_zip_package(title: str, tex_content: str, ans_tex_content: str, image_paths: list, answer_sheet_tex: str = None, preflight_report: dict = None) -> bytes:
    """
    Creates an in-memory ZIP package containing paper.tex, answer.tex, answer_sheet.tex (if present), and referenced images.
    """
    image_paths = assert_tex_image_files([tex_content, ans_tex_content, answer_sheet_tex], image_paths)
    source_files = content_source_export_files()
    notice = source_files[CONTENT_SOURCES_NOTICE_NAME].decode("utf-8")
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("试卷正文.tex", _with_content_source_tex_notice(tex_content, notice).encode("utf-8"))
        if ans_tex_content:
            zf.writestr("参考答案与解析.tex", _with_content_source_tex_notice(ans_tex_content, notice).encode("utf-8"))
        if answer_sheet_tex:
            zf.writestr("答题卡.tex", _with_content_source_tex_notice(answer_sheet_tex, notice).encode("utf-8"))
        for filename, data in source_files.items():
            zf.writestr(filename, data)
            
        if preflight_report is not None:
            import json
            zf.writestr("export-preflight.json", json.dumps(preflight_report, ensure_ascii=False, indent=2))
        for img_p in image_paths:
            fname = os.path.basename(img_p)
            zf.write(img_p, arcname=f"images/{fname}")

    return zip_buffer.getvalue()

def create_full_bundle_zip_package(
    title: str,
    tex_content: str,
    ans_tex_content: str,
    image_paths: list,
    answer_sheet_tex: str = None,
    main_pdf_bytes: bytes = None,
    ans_pdf_bytes: bytes = None,
    answer_sheet_pdf_bytes: bytes = None,
    preflight_report: dict = None,
) -> bytes:
    """
    Creates an in-memory ZIP package containing LaTeX TeX files, compiled PDF files, and referenced images.
    """
    zip_buffer = BytesIO(create_tex_zip_package(title, tex_content, ans_tex_content, image_paths, answer_sheet_tex, preflight_report))
    with zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED) as zf:
        # Reuse the source package so a combined archive has one catalog/notice.
        if main_pdf_bytes:
            zf.writestr("试卷正文.pdf", main_pdf_bytes)
        if ans_pdf_bytes:
            zf.writestr("参考答案与解析.pdf", ans_pdf_bytes)
        if answer_sheet_pdf_bytes:
            zf.writestr("答题卡.pdf", answer_sheet_pdf_bytes)
            
    return zip_buffer.getvalue()
