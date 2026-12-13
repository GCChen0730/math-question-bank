"""Lossless math-span locking and restoration."""

from __future__ import annotations

from dataclasses import dataclass
from collections import Counter, defaultdict
import re
import unicodedata
from typing import Any

from mathbank.question_assets import _mask_literals, markdown_literal_ranges
from .content_lock_common import *


def _is_escaped(value: str, index: int) -> bool:
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and value[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _find_math_end(value: str, start: int, delimiter: str) -> int:
    cursor = start + len(delimiter)
    while cursor < len(value):
        end = value.find(delimiter, cursor)
        if end < 0:
            return -1
        if not _is_escaped(value, end):
            return end + len(delimiter)
        cursor = end + len(delimiter)
    return -1


_MATH_ENVIRONMENTS = (
    "equation", "equation*", "align", "align*", "gather", "gather*",
    "aligned", "alignedat", "gathered", "split", "multline", "multline*",
    "eqnarray", "eqnarray*", "displaymath", "math", "array", "cases",
    "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix",
    "smallmatrix",
)


def _next_math_span(source: str, cursor: int) -> tuple[int, int] | None:
    candidates: list[tuple[int, str, str]] = []
    for opening, closing in (("$$", "$$"), ("$", "$"), (r"\(", r"\)"), (r"\[", r"\]")):
        start = source.find(opening, cursor)
        while start >= 0 and _is_escaped(source, start):
            start = source.find(opening, start + len(opening))
        if start >= 0:
            candidates.append((start, opening, closing))
    for environment in _MATH_ENVIRONMENTS:
        opening = rf"\begin{{{environment}}}"
        start = source.find(opening, cursor)
        while start >= 0 and _is_escaped(source, start):
            start = source.find(opening, start + len(opening))
        if start >= 0:
            candidates.append((start, opening, rf"\end{{{environment}}}"))
    if not candidates:
        return None
    start, opening, closing = min(candidates, key=lambda item: (item[0], -len(item[1])))
    end = _find_math_end(source, start, closing)
    if end < 0:
        return None
    return start, end


def _literal_math_scan_source(value: str, literal_ranges) -> str:
    """Keep offsets, but literal delimiter examples cannot stop real math scans."""
    if not literal_ranges:
        return value
    chars = list(value)
    for left, right in literal_ranges:
        for index in range(max(0, left), min(len(value), right)):
            if chars[index] not in "\r\n":
                chars[index] = " "
    return "".join(chars)


def _is_choice_answer_blank(source: str, start: int, end: int) -> bool:
    """The empty answer bracket immediately before choices is layout, not math."""
    value = source[start:end].strip()
    for opening, closing in (('$$', '$$'), ('$', '$'), (r'\(', r'\)'), (r'\[', r'\]')):
        if value.startswith(opening) and value.endswith(closing):
            value = value[len(opening):-len(closing)]
            break
    value = re.sub(r'\\(?:left|right)\b', '', value)
    spacing = r'(?:(?:\\(?:quad|qquad|enspace|thinspace|space)\b|\\[,;:! ])\s*)+'
    if re.fullmatch(r'\s*' + spacing, value):
        return bool(re.search(r'[（(][ \t]*$', source[:start]) and re.match(
            r'\s*[）)][ \t]*[。．.]?\s*(?:\\begin\{choices\}|(?:\*\*)?A[.．、])', source[end:]
        ))
    if not re.fullmatch(r'\(\s*(?:(?:\\(?:quad|qquad|enspace|thinspace|space)\b|\\[,;:! ])\s*)*\)', value):
        return False
    return bool(re.match(r'\s*[。．.]?\s*(?:\\begin\{choices\}|(?:\*\*)?A[.．、])', source[end:]))


def _strip_choice_answer_blanks(value: str) -> str:
    spans = []
    cursor = 0
    while cursor < len(value):
        span = _next_math_span(value, cursor)
        if span is None:
            break
        if _is_choice_answer_blank(value, *span):
            spans.append(span)
        cursor = span[1]
    for start, end in reversed(spans):
        value = value[:start] + value[end:]
    return value


def lock_visible_math(value: str, scope: str, *, literal_ranges=()) -> tuple[str, list[ContentLock]]:
    """Wrap common balanced TeX math forms while keeping formulas visible."""
    from .content_lock_source import _page_footer_ranges, _preamble_instruction_ranges
    source = str(value or "")
    safe_scope = re.sub(r"[^A-Za-z0-9_-]", "", str(scope or "DOCX"))[:48] or "DOCX"
    parts: list[str] = []
    locks: list[ContentLock] = []
    cursor = 0
    formula_index = 0
    metadata_ranges = _page_footer_ranges(source) + _preamble_instruction_ranges(source)
    scan_source = _literal_math_scan_source(source, literal_ranges)

    while cursor < len(source):
        span = _next_math_span(scan_source, cursor)
        if span is None:
            parts.append(source[cursor:])
            break
        start, end = span
        literal_end = max((right for left, right in literal_ranges if left < end and start < right), default=None)
        if literal_end is not None:
            parts.append(source[cursor:literal_end])
            cursor = literal_end
            continue
        original = source[start:end]
        if (not original.strip() or _is_choice_answer_blank(source, start, end)
                or any(left <= start and end <= right for left, right in metadata_ranges)):
            parts.append(source[cursor:end])
            cursor = end
            continue

        formula_index += 1
        lock_id = f"MBM_{safe_scope}_{formula_index:04d}"
        parts.append(source[cursor:start])
        parts.append(f'<{_LOCK_TAG} id="{lock_id}">{original}</{_LOCK_TAG}>')
        locks.append(ContentLock(lock_id=lock_id, original=original))
        cursor = end

    return "".join(parts), locks


def _reference_literal_ranges(value: str, *, tex_comments: bool = True) -> list[tuple[int, int]]:
    """Literal examples cannot supply a mathematical shell around an ID."""
    ranges = []
    for pattern in (
        r"```[\s\S]*?(?:```|$)", r"~~~[\s\S]*?(?:~~~|$)", r"(`+)[^\n]*?\1(?!`)",
        r"\\begin\{(tikzpicture|verbatim\*?|Verbatim\*?|lstlisting|minted|comment)\}[\s\S]*?(?:\\end\{\1\}|$)",
        r"(?i)<(code|pre)\b[^>]*>[\s\S]*?(?:</\1\s*>|$)",
        r"\\(?:verb|Verb|lstinline)\*?(?:\[[^\]\n]*\])?([^\w\s{])[^\n]*?\1",
        r"\\mintinline(?:\[[^\]\n]*\])?\{[^{}\n]*\}([^\w\s{])[^\n]*?\1",
        r"!?\[[^\[\]\n]*\]\([^\n)]*\)", r"(?i)https?://[^\s<>]+",
    ):
        ranges.extend(match.span() for match in re.finditer(pattern, value))
    literal = re.compile(
        r"\\(?:(?:detokenize|url|path)|lstinline\*?(?:\[[^\]\n]*\])?"
        r"|mintinline(?:\[[^\]\n]*\])?\{[^{}\n]*\})\s*\{"
    )
    for match in literal.finditer(value):
        if _is_escaped(value, match.start()):
            continue
        depth, end = 1, match.end()
        while end < len(value) and depth:
            if not _is_escaped(value, end):
                depth += (value[end] == '{') - (value[end] == '}')
            end += 1
        ranges.append((match.start(), end))
    if tex_comments:
        ranges.extend(match.span() for match in re.finditer(r'%[^\n]*', value)
                      if not _is_escaped(value, match.start()))
    return ranges


def _reference_shell_spans(value: str, references: list[re.Match], *, tex_comments: bool = True) -> dict[tuple[int, int], tuple[int, int]]:
    """Locate only whole whitespace-padded math shells containing one reference.

    Mask complete reference nodes before scanning, since their read-only XML
    bodies may already contain dollar delimiters. The returned offsets still
    refer to the untouched model text; no formula/source comparison is changed.
    """
    literal_ranges = [span for span in _reference_literal_ranges(value, tex_comments=tex_comments)
                      if not any(match.start() <= span[0] < match.end() for match in references)]
    masked = list(value)
    for left, right in (match.span() for match in references):
        masked[left:right] = ['\n' if char == '\n' else ' ' for char in value[left:right]]
    probe = ''.join(masked)
    # Prefer whichever complete construct opens first. A URL inside genuine
    # math must not conceal its closing dollar, including in the strict path
    # after an earlier reference has already been restored to that math.
    literals = sorted(literal_ranges, key=lambda span: (span[0], -span[1]))
    spans, literal_ranges, cursor, index = set(), [], 0, 0
    opening_pattern = re.compile(r'\$|\\[([]|\\begin\{(?:' + '|'.join(map(re.escape, _MATH_ENVIRONMENTS)) + r')\}')
    while cursor < len(probe):
        while index < len(literals) and literals[index][0] < cursor:
            index += 1
        literal = literals[index] if index < len(literals) else None
        span = _next_math_span(probe, cursor)
        if literal is not None and (span is None or literal[0] <= span[0]):
            if span is None and any(not _is_escaped(probe, match.start())
                                    for match in opening_pattern.finditer(probe, cursor, literal[0])):
                break  # An earlier unterminated math opener stays uncertain.
            literal_ranges.append(literal)
            cursor = literal[1]
        elif span is not None:
            spans.add(span)
            cursor = span[1]
        else:
            break
    result = {}
    for reference in references:
        start, end = reference.span()
        if any(left <= start and end <= right for left, right in literal_ranges):
            continue
        left, right = start, end
        while left and value[left - 1].isspace():
            left -= 1
        while right < len(value) and value[right].isspace():
            right += 1
        for opening, closing in (('$$', '$$'), ('$', '$'), (r'\(', r'\)'), (r'\[', r'\]')):
            begin, finish = left - len(opening), right + len(closing)
            if (begin < 0 or value[begin:left] != opening or value[right:finish] != closing
                    or _is_escaped(value, begin) or _is_escaped(value, right)
                    or (begin, finish) not in spans):
                continue
            if opening.startswith('$') and ((begin and value[begin - 1] == '$')
                                            or (finish < len(value) and value[finish] == '$')):
                continue
            result[start, end] = begin, finish
            break
    return result


def _restore_lock_in_text(value: str, lock: ContentLock) -> tuple[str, int, bool]:
    text = str(value or "")
    token_pattern = re.compile(r"\[\[\s*" + re.escape(lock.lock_id) + r"\s*\]\]")
    tag_pattern = re.compile(
        rf"<{_LOCK_TAG}\b[^>]*\bid\s*=\s*(['\"])"
        + re.escape(lock.lock_id)
        + rf"\1[^>]*>(.*?)</{_LOCK_TAG}\s*>",
        flags=re.DOTALL | re.IGNORECASE,
    )
    token_matches = list(token_pattern.finditer(text))
    tag_matches = list(tag_pattern.finditer(text))
    count = len(token_matches) + len(tag_matches)
    modified = any(match.group(2) != lock.original for match in tag_matches)
    if count == 1:
        reference = (token_matches or tag_matches)[0]
        shells = _reference_shell_spans(text, list(_REFERENCE.finditer(text)))
        start, end = shells.get(reference.span(), reference.span())
        text = text[:start] + lock.original + text[end:]
    return text, count, modified


def restore_visible_math(
    questions: list[dict[str, Any]],
    locks: list[ContentLock],
) -> dict[str, int]:
    """Restore every lock exactly once across question content and original answers."""
    from .content_lock_source import _restore_knowledge_point_evidence
    report = {
        "math_locks_created": len(locks),
        "math_locks_restored": 0,
        "math_locks_overwritten": 0,
        "math_locks_missing": 0,
        "math_locks_duplicated": 0,
    }
    missing: list[str] = []
    duplicated: list[str] = []
    evidence_owners: dict[tuple[int, str], set[str]] = defaultdict(set)

    # Work on copies: a later missing ID must not leave earlier formulas restored.
    staged = [dict(question) for question in questions]
    for lock in locks:
        occurrences: list[tuple[int, dict[str, Any], str, str, int, bool]] = []
        total = 0
        for q_index, question in enumerate(staged):
            for field in ("content", "answer_markdown"):
                field_value = question.get(field, "")
                if not isinstance(field_value, str):
                    continue
                restored, count, modified = _restore_lock_in_text(field_value, lock)
                if count:
                    occurrences.append((q_index, question, field, restored, count, modified))
                    total += count
        if total == 0:
            missing.append(lock.lock_id)
            continue
        if total != 1:
            duplicated.append(lock.lock_id)
            continue
        q_index, question, field, restored, _count, modified = occurrences[0]
        question[field] = restored
        evidence_owners[q_index, field].add(lock.lock_id)
        report["math_locks_restored"] += 1
        if modified:
            report["math_locks_overwritten"] += 1

    report["math_locks_missing"] = len(missing)
    report["math_locks_duplicated"] = len(duplicated)
    if missing or duplicated:
        details = []
        if missing:
            details.append("丢失 " + ", ".join(missing[:6]))
        if duplicated:
            details.append("重复 " + ", ".join(duplicated[:6]))
        raise ContentLockIntegrityError(
            "AI 拆题时未完整保留公式定位标记（" + "；".join(details) + "），"
            "系统已停止本次结果，避免公式静默丢失或串题。"
        )
    _restore_knowledge_point_evidence(staged, locks, evidence_owners)
    for question, restored_question in zip(questions, staged):
        question.update(restored_question)
    return report

__all__ = [
    '_is_escaped',
    '_find_math_end',
    '_MATH_ENVIRONMENTS',
    '_next_math_span',
    '_literal_math_scan_source',
    '_is_choice_answer_blank',
    '_strip_choice_answer_blanks',
    'lock_visible_math',
    '_reference_literal_ranges',
    '_reference_shell_spans',
    '_restore_lock_in_text',
    'restore_visible_math',
]
