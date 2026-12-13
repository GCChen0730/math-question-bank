"""Source-answer, page-footer and examination-administration parsing."""

from __future__ import annotations

from dataclasses import dataclass
from collections import Counter, defaultdict
import re
import unicodedata
from typing import Any

from mathbank.question_assets import _mask_literals, markdown_literal_ranges
from .content_lock_common import *
from .content_lock_math import *


def _knowledge_evidence_references(value: str, *, tex_comments=True):
    """Only complete protocol references outside literal examples are active."""
    references = list(_KNOWLEDGE_REFERENCE.finditer(value))
    literals = [span for span in _reference_literal_ranges(value, tex_comments=tex_comments)
                if not any(ref.start() <= span[0] < ref.end() for ref in references)]
    return [ref for ref in references
            if not any(left <= ref.start() and ref.end() <= right for left, right in literals)]


def _restore_knowledge_point_evidence(questions, locks, owners, *, tex_comments=True):
    """Restore point quotes from trusted locks owned by this question/field."""
    from .ai_knowledge_points import restore_ai_knowledge_evidence
    by_id = {lock.lock_id: lock for lock in locks}
    for q_index, question in enumerate(questions):
        def restore_text(value, source_field):
            if not isinstance(source_field, str):
                return value
            references = _knowledge_evidence_references(value, tex_comments=tex_comments)
            shells = _reference_shell_spans(value, references, tex_comments=tex_comments)
            allowed = owners.get((q_index, source_field), set())
            replacements = []
            for reference in references:
                raw = reference.group()
                if raw.startswith('[['):
                    lock_id = raw[2:-2].strip()
                else:
                    opening = raw[:raw.find('>') + 1]
                    tag = _KNOWLEDGE_TAG_OPEN.fullmatch(opening)
                    lock_id = tag[2] if tag else None
                if lock_id not in allowed or lock_id not in by_id:
                    continue
                start, end = shells.get(reference.span(), reference.span())
                replacements.append((start, end, by_id[lock_id].original))
            for start, end, original in sorted(replacements, reverse=True):
                value = value[:start] + original + value[end:]
            return value
        restore_ai_knowledge_evidence(question, restore_text)

def _source_style_group_end(source: str, opening: int, end: int) -> int | None:
    depth = 0
    escaped = False
    for position in range(opening, end):
        character = source[position]
        if character == '\\':
            escaped = not escaped
            continue
        if escaped:
            escaped = False
            continue
        if character == '{':
            depth += 1
        elif character == '}':
            depth -= 1
            if depth == 0:
                return position + 1
    return None


def _source_answer_table_ranges(source: str) -> list[tuple[int, int]]:
    stack = []
    ranges = []
    for match in re.finditer(r'\\(begin|end)\{(tabular\*?|tabularx|longtable|tblr|longtblr|talltblr)\}', source):
        action, name = match.groups()
        if action == 'begin':
            stack.append((name, match.start()))
        elif stack and stack[-1][0] == name:
            _, start = stack.pop()
            if not stack:
                ranges.append((start, match.end()))
        elif stack:
            # An unbalanced table does not license a plain label inside it.
            ranges.append((stack[0][1], len(source)))
            stack.clear()
    if stack:
        ranges.append((stack[0][1], len(source)))
    return ranges


def find_source_answer_start(
    source: str, start: int = 0, end: int | None = None, *,
    excluded_ranges=None, table_ranges=None, literal_mask: str | None = None,
) -> SourceAnswerBoundary | None:
    """Locate one source answer role without changing text or offsets.

    Bare labels are roles only at a physical line start, including complete
    textbf/textit/textrm or **/__ wrappers. Explicit bracket/environment labels
    retain their historical inline behavior; callers can then reject an inline
    boundary. New plain labels never split a table cell. Known legacy bracket
    labels remain available for the existing one-cell answer-table comparison.
    """
    end = len(source) if end is None else end
    if excluded_ranges is None:
        literal = markdown_literal_ranges(source)
        excluded_ranges = [*literal, *[(item.start, item.end) for item in _formulas(source, literal_ranges=literal)]]
    if table_ranges is None:
        table_ranges = _source_answer_table_ranges(source)
    if literal_mask is None:
        literal_mask = _mask_literals(source, tex_comments=False)
    for label in _SOURCE_ANSWER_TOKEN.finditer(source, start, end):
        if (literal_mask[label.start():label.end()] != source[label.start():label.end()]
                or any(left < label.end() and label.start() < right for left, right in excluded_ranges)):
            continue
        left = label.start()
        wrappers = []
        for _ in range(4):
            prefix_start = max(start, left - 96)
            style = _SOURCE_ANSWER_STYLE.search(source[prefix_start:left])
            if style:
                wrapper_start = prefix_start + style.start()
                if _is_escaped(source, wrapper_start):
                    break
                opening = source.find('{', wrapper_start, left)
                closing = _source_style_group_end(source, opening, end)
                if closing is None or closing < label.end():
                    break
                wrappers.append((wrapper_start, closing, opening + 1, closing - 1))
                left = wrapper_start
                continue
            marker = source[left - 2:left] if left - 2 >= start else ''
            if marker in ('**', '__') and not _is_escaped(source, left - 2):
                if left - 3 >= start and source[left - 3] == marker[0]:
                    break
                closing = source.find(marker, label.end(), end)
                if closing >= 0:
                    wrappers.append((left - 2, closing + 2, left, closing))
                    left -= 2
                    continue
            break
        line_start = source.rfind('\n', start, left) + 1
        line_start = max(start, line_start)
        at_line_start = not source[line_start:left].strip()
        explicit = label.group().startswith(('【', r'\begin'))
        if not explicit and (not at_line_start or any(a <= label.start() < b for a, b in table_ranges)):
            continue
        boundary_start = left
        if at_line_start:
            while boundary_start > start and source[boundary_start - 1].isspace():
                boundary_start -= 1
        removed_start, boundary_end = label.start(), label.end()
        for wrapper_start, wrapper_end, body_start, body_end in wrappers:
            if not (source[body_start:removed_start] + source[boundary_end:body_end]).strip():
                removed_start, boundary_end = wrapper_start, wrapper_end
        return SourceAnswerBoundary(boundary_start, boundary_end, label.start(), label.end(), tuple(wrappers))
    return None


def strip_source_answer_label(value: str) -> str:
    """Consume only a leading owned role label, preserving real body emphasis."""
    boundary = find_source_answer_start(value)
    if boundary is None or value[:boundary.start].strip():
        return value
    left, right = boundary.label_start, boundary.label_end
    for start, end, body_start, body_end in boundary.wrappers:
        if not (value[body_start:left] + value[right:body_end]).strip():
            left, right = start, end
    return (value[:left] + value[right:]).strip()
_FOOTER_DOT_CONTENT = r'(?:\\(?:cdot|bullet)(?![A-Za-z])|[·•⋅∙])'
_FOOTER_DOT = (
    r'(?:' + _FOOTER_DOT_CONTENT + r'|\$\$[ \t]*' + _FOOTER_DOT_CONTENT + r'[ \t]*\$\$'
    r'|\$[ \t]*' + _FOOTER_DOT_CONTENT + r'[ \t]*\$'
    r'|\\\([ \t]*' + _FOOTER_DOT_CONTENT + r'[ \t]*\\\)'
    r'|\\\[[ \t]*' + _FOOTER_DOT_CONTENT + r'[ \t]*\\\])'
)
_FOOTER_SUBJECT = r'数[ \t]*(?:[学學](?:[ \t]*[试試][ \t]*[题題卷])?|试)'
_PAGE_FOOTER = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*|__|\\textbf[ \t]*\{)?'
    r'(?:(?:(?:高|初)[ \t]*[一二三][ \t]*)?' + _FOOTER_SUBJECT
    + r'[ \t]*(?:' + _FOOTER_DOT + r'[ \t]*)?)?'
    r'第[ \t]*\d+[ \t]*页[ \t]*(?:[/／][ \t]*共[ \t]*\d+[ \t]*页'
    r'|[（(][ \t]*共[ \t]*\d+[ \t]*页[ \t]*[）)])'
    r'(?:\*\*|__|\})?[ \t]*$', re.MULTILINE,
)
_LEADING_SCORE = re.compile(r'[ \t\r\n]*[（(][ \t]*\d{1,3}[ \t]*分[ \t]*[）)](?=[ \t\r\n]|$)')
_NOTICE_HEADING = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*|__|\\textbf[ \t]*\{)?'
    r'(?:注意事项|考生须知|答题须知)[ \t]*[:：]?(?:\*\*|__|\})?[ \t]*$', re.MULTILINE,
)
_QUESTION_SECTION = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*|__|\\textbf[ \t]*\{)?'
    r'[一二三四五六七八九十]+[、．.][ \t]*'
    r'(?:单项选择题|多项选择题|单选题|多选题|选择题|填空题|解答题)', re.MULTILINE,
)


def _page_footer_ranges(value: str) -> list[tuple[int, int]]:
    """Recognize whole footer lines, never an outer mathematical expression.

    A subject label, an optional *single separator*, and standard page counts
    form the contract. Only that separator may be in math delimiters. A real
    multiplication, an unknown subject or surrounding prose cannot match.
    """
    matches = list(_PAGE_FOOTER.finditer(value))
    if not matches:
        return []
    spans, cursor = [], 0
    while cursor < len(value):
        span = _next_math_span(value, cursor)
        if span is None:
            break
        spans.append(span)
        cursor = span[1]
    # A quoted code/example block can legitimately contain a footer-looking
    # line as its subject matter. Its line is not physical page metadata.
    literal_ranges = []
    opened = None
    for token in re.finditer(r'^[ \t]{0,3}(`{3,}|~{3,})[^\n]*$', value, re.MULTILINE):
        fence = token.group(1)
        if opened is None:
            opened = (token.start(), fence[0], len(fence))
        elif fence[0] == opened[1] and len(fence) >= opened[2]:
            literal_ranges.append((opened[0], token.end()))
            opened = None
    if opened:
        literal_ranges.append((opened[0], len(value)))
    for token in re.finditer(r'\\begin\{(verbatim\*?|Verbatim|lstlisting|minted)\}', value):
        closing = re.search(r'\\end\{' + re.escape(token.group(1)) + r'\}', value[token.end():])
        literal_ranges.append((token.start(), token.end() + closing.end() if closing else len(value)))
    return [(match.start(), match.end()) for match in matches
            if not any(start < match.start() < end or start < match.end() < end for start, end in spans)
            and not any(start <= match.start() and match.end() <= end for start, end in literal_ranges)]


def _comparison_layout(value: str) -> str:
    """Mask proven paper metadata in a same-length comparison copy only."""
    for start, end in reversed(_page_footer_ranges(value)):
        value = value[:start] + ' ' * (end - start) + value[end:]
    stripped = value.lstrip()
    number = _NUMBER.match(stripped)
    if number:
        score = _LEADING_SCORE.match(value, len(value) - len(stripped) + number.end())
        if score:
            value = value[:score.start()] + ' ' * len(score.group()) + value[score.end():]
    return value


def _question_metadata_layout(value: str, question: dict[str, Any]) -> str:
    """Mask verified metadata only when it was actually moved out of the stem."""
    number = _NUMBER.match(value.lstrip())
    if number is None:
        return value
    cursor = len(value) - len(value.lstrip()) + number.end()
    output = str(question.get('content') or '').lstrip()
    output_number = _NUMBER.match(output)
    output_cursor = output_number.end() if output_number else 0
    type_labels = {'单选题': 'single_choice', '单项选择题': 'single_choice',
                   '多选题': 'multi_choice', '多项选择题': 'multi_choice',
                   '填空题': 'fill_in_blank', '解答题': 'detailed_answer'}
    for _ in range(2):
        label = re.match(r'[ \t]*[（(]([^\n（）()]{1,100})[）)][ \t]*', value[cursor:])
        if label is None:
            break
        title = label.group(1).strip()
        expected_type = type_labels.get(title)
        type_matches = expected_type is not None and question.get('question_type') == expected_type
        source_matches = (
            re.fullmatch(r'(?:19|20)\d{2}[ \t]*[·•・.．—\-][ \t]*[\u3400-\u9fffA-Za-z0-9 ·•・.．—\-]{2,90}', title)
            and re.search(r'(?:月考|期中|期末|联考|高考|中考|竞赛|模拟|测试)(?:数学)?(?:试题|试卷|卷)?$', title)
            and re.search(r'中学|附中|附校|[一二三四五六七八九十百\d]+中|高中|初中|小学|学校|高[一二三]|初[一二三]|高考|中考|全国(?:卷|联考)', title)
            and not re.search(r'已知|满足|至少|至多|共有|元素|人数|每[人班组]|求|若|则|且', title)
            and not re.search(r'[零一二三四五六七八九十百千万\d]+[ \t]*(?:维|元|次|个|人|分)', title)
            and re.sub(r'\s+', '', str(question.get('source') or '')) == re.sub(r'\s+', '', title)
        )
        if not type_matches and not source_matches:
            break
        end = cursor + label.end()
        retained = re.match(r'[ \t]*[（(]([^\n（）()]{1,100})[）)][ \t]*', output[output_cursor:])
        if retained is not None and re.sub(r'\s+', '', retained.group(1)) == re.sub(r'\s+', '', title):
            # Keep identical visible prefixes on both sides of strict text,
            # formula and image-position comparison. The metadata field being
            # populated does not imply that the model removed the prefix.
            cursor = end
            output_cursor += retained.end()
            continue
        value = value[:cursor] + ' ' * (end - cursor) + value[end:]
        cursor = end
    return value


def _administrative_numeric_view(body: str) -> str | None:
    """Project only delimited positive integer atoms for template validation.

    This primitive deliberately does not call _formulas or preamble helpers:
    those helpers use the resulting administrative ranges when reading locks.
    Expressions, variables, signs and partial math stay ordinary source data.
    """
    spans, cursor = [], 0
    while cursor < len(body):
        span = _next_math_span(body, cursor)
        if span is None:
            break
        start, end = span
        raw, number = body[start:end], None
        for opening, closing in (('$$', '$$'), ('$', '$'), (r'\(', r'\)'), (r'\[', r'\]')):
            if raw.startswith(opening) and raw.endswith(closing):
                inner = raw[len(opening):-len(closing)].strip()
                if re.fullmatch(r'[1-9][0-9]*', inner):
                    number = inner
                break
        if number is None:
            return None
        spans.append((start, end, number))
        cursor = end
    for start, end, number in reversed(spans):
        body = body[:start] + number + body[end:]
    return body


def _is_exam_administration(body: str) -> bool:
    """Match complete administrative statements, not arbitrary preamble prose."""
    comparison = _administrative_numeric_view(body)
    if comparison is None:
        return False
    plain = re.sub(r'\s+', '', comparison)
    patterns = (
        # Paper composition, full score and time limit. Extra questions after
        # these clauses do not match the complete statement.
        r'(?:本试卷(?:(?:分试题卷(?:和|与)答题卷两部分|共\d+页)[。.,，]?)?)?'
        r'(?:满分|总分)\d+分[，,。.]?(?:考试时间|考试用时|用时)\d+分钟[。.!！]?',
        r'(?:请)?(?:用|使用)黑色(?:字迹的)?(?:钢笔(?:或签字笔)?|签字笔)'
        r'在(?:答题卡|答题纸)(?:上)?(?:指定的?|相应的?)(?:答题)?区域'
        r'(?:[（(]黑色边框[）)])?内(?:作答|答题)'
        r'(?:[，,]超出(?:答题)?区域的?(?:作答|答案)无效)?[。.!！]?',
        r'考试结束(?:后)?[，,]?(?:只需|只须|只|请|须|必须)?(?:上交|交回|交)答题卡[。.!！]?',
    )
    return any(re.fullmatch(pattern, plain) for pattern in patterns)


def _preamble_instruction_ranges(source: str) -> list[tuple[int, int]]:
    """Ignore explicit response instructions inside a bounded exam preamble.

    Both the standalone notice heading and the first real question-section
    heading are required. Strict templates may contain delimited positive
    integer metadata. All other formulas and unknown paragraphs remain source
    evidence. Returned coordinates always refer to the untouched source.
    """
    section = _QUESTION_SECTION.search(source)
    if section is None:
        return []
    notice = next((match for match in _NOTICE_HEADING.finditer(source, 0, section.start())), None)
    if notice is None or _NUMBER.search(source, 0, notice.start()):
        return []
    numbers = list(_NUMBER.finditer(source, notice.end(), section.start()))
    ignored = []
    for index, number in enumerate(numbers):
        end = numbers[index + 1].start() if index + 1 < len(numbers) else section.start()
        body = source[number.end():end].strip()
        if ((re.match(r'(?:非)?选择题的作答[ \t]*[:：]', body)
                and '答题卡' in body and _next_math_span(body, 0) is None) or _is_exam_administration(body)):
            ignored.append((number.start(), end))
    return ignored


def _preamble_instruction_starts(source: str) -> set[int]:
    return {start for start, _ in _preamble_instruction_ranges(source)}


def _formulas(value: str, by_id: dict[str, ContentLock] | None = None,
              *, shell_ids: set[str] | None = None, tex_comments: bool = True,
              literal_ranges=()) -> list[_Formula]:
    """Read model references before math so a tagged formula is one occurrence."""
    references = list(_REFERENCE.finditer(value)) if by_id is not None else []
    references = [ref for ref in references if not any(left <= ref.start() < right for left, right in literal_ranges)]
    by_id = by_id or {}
    shells = _reference_shell_spans(value, references, tex_comments=tex_comments) if shell_ids else {}
    result: list[_Formula] = []
    cursor = 0
    metadata_ranges = _page_footer_ranges(value) + _preamble_instruction_ranges(value)
    scan_value = _literal_math_scan_source(value, literal_ranges)
    for reference in [*references, None]:
        raw = reference.group() if reference else ''
        id_match = re.search(r'MBM_[A-Za-z0-9_-]+', raw)
        lock_id = id_match.group() if id_match else '__unknown_reference__'
        reference_span = (shells.get(reference.span(), reference.span())
                          if reference is not None and shell_ids and lock_id in shell_ids else
                          reference.span() if reference is not None else (len(value), len(value)))
        limit = reference_span[0]
        while cursor < limit:
            span = _next_math_span(scan_value[:limit], cursor)
            if span is None:
                break
            start, end = span
            literal_end = max((right for left, right in literal_ranges if left < end and start < right), default=None)
            if literal_end is not None:
                cursor = literal_end
                continue
            if (not _is_choice_answer_blank(value, start, end)
                    and not any(left <= start and end <= right for left, right in metadata_ranges)):
                result.append(_Formula(start, end, value[start:end]))
            cursor = end
        if reference is None:
            break
        lock = by_id.get(lock_id)
        inner = re.search(r'>(.*?)</', raw, re.DOTALL)
        result.append(_Formula(
            reference_span[0], reference_span[1],
            lock.original if lock else '〔无法识别的公式来源，请对照原文〕',
            lock_id, bool(lock and inner and inner.group(1) != lock.original),
        ))
        cursor = reference_span[1]
    return result

__all__ = [
    '_knowledge_evidence_references',
    '_restore_knowledge_point_evidence',
    '_source_style_group_end',
    '_source_answer_table_ranges',
    'find_source_answer_start',
    'strip_source_answer_label',
    '_FOOTER_DOT_CONTENT',
    '_FOOTER_DOT',
    '_FOOTER_SUBJECT',
    '_PAGE_FOOTER',
    '_LEADING_SCORE',
    '_NOTICE_HEADING',
    '_QUESTION_SECTION',
    '_page_footer_ranges',
    '_comparison_layout',
    '_question_metadata_layout',
    '_administrative_numeric_view',
    '_is_exam_administration',
    '_preamble_instruction_ranges',
    '_preamble_instruction_starts',
    '_formulas',
]
