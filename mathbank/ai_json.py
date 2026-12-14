"""Defensive parsing for structured JSON returned by AI providers."""

import json
import math
import re
from typing import Any, List, Optional


def _strip_markdown_fence(text: str) -> str:
    stripped = text.strip()
    fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n```", stripped, re.IGNORECASE)
    return fence.group(1).strip() if fence else stripped


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            # Keys can contain source text. Never echo them in diagnostics.
            raise ValueError("AI 返回的 JSON 含重复字段，无法确认应保留的内容。")
        result[key] = value
    return result


class _NonFiniteNumber(ValueError):
    pass


def _reject_nonfinite(_value):
    raise _NonFiniteNumber("AI 返回的 JSON 含非有限数值。")


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):  # Valid JSON exponents can overflow a float.
        _reject_nonfinite(token)
    return value


def _strict_loads(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_unique_object,
                          parse_constant=_reject_nonfinite, parse_float=_finite_float)
    except _NonFiniteNumber:
        # The frozen page/region readers share this parser. Only their complete
        # transcript envelopes may quarantine bad geometry instead of losing text.
        return _vision_loads(text)


def _vision_loads(text: str) -> Any:
    """Quarantine invalid PDF figure coordinates, never the transcript itself."""
    marker = object()
    remaining = 0

    def invalid_number(_token):
        nonlocal remaining
        remaining += 1
        return marker

    def coordinate_float(token):
        value = float(token)
        return value if math.isfinite(value) else invalid_number(token)

    result = json.loads(text, object_pairs_hook=_unique_object,
                        parse_constant=invalid_number, parse_float=coordinate_float)
    if not remaining:
        return result

    regional = isinstance(result, dict) and set(result) == {'regions'}
    pages = result['regions'] if regional else [result]
    fields = {'markdown', 'figures', 'ignored_candidates', 'warnings', 'page_complete'}
    if regional:
        fields.add('id')
    for page in pages if isinstance(pages, list) else ():
        if not isinstance(page, dict) or set(page) != fields or not isinstance(page['markdown'], str):
            _reject_nonfinite(None)
        figures = page['figures']
        if not isinstance(figures, list):
            continue
        for figure in figures:
            box = figure.get("bbox") if isinstance(figure, dict) else None
            if not isinstance(box, (dict, list)):
                continue
            values = box.values() if isinstance(box, dict) else box
            invalid = sum(value is marker for value in values)
            if invalid:
                # An empty box triggers review. null could allow native attachment.
                figure["bbox"] = []
                remaining -= invalid
    if remaining:
        _reject_nonfinite(None)
    return result


def _preserve_json_fillin_command(text: str) -> str:
    r"""Preserve only an unescaped \fillin before JSON consumes its \f escape.

    This known layout command can make otherwise valid JSON silently produce
    U+000C + 'illin'. Do not run the general LaTeX repair on valid JSON: normal
    newline/tab escapes followed by Latin text must remain JSON escapes.
    Correctly doubled backslashes and all other escape sequences stay intact.
    """
    result: List[str] = []
    in_string = False
    index = 0
    command = r"\fillin"
    while index < len(text):
        char = text[index]
        if char == '"':
            in_string = not in_string
            result.append(char)
            index += 1
            continue
        if in_string and char == "\\":
            end = index + len(command)
            complete = text.startswith(command, index) and (
                end == len(text) or not (text[end].isascii() and text[end].isalpha())
            )
            if complete:
                result.append("\\" + command)
                index = end
                continue
            # Consume each existing JSON escape as one pair, so escaped quotes
            # and an already escaped LaTeX backslash cannot be reinterpreted.
            result.append(text[index:index + 2])
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _repair_json_string_content(text: str) -> str:
    """Escape raw controls and unescaped LaTeX commands inside JSON strings."""

    repaired: List[str] = []
    in_string = False
    index = 0
    length = len(text)

    while index < length:
        char = text[index]
        if not in_string:
            repaired.append(char)
            if char == '"':
                in_string = True
            index += 1
            continue

        if char == '"':
            repaired.append(char)
            in_string = False
            index += 1
            continue

        if ord(char) < 0x20:
            repaired.append(json.dumps(char)[1:-1])
            index += 1
            continue

        if char != "\\":
            repaired.append(char)
            index += 1
            continue

        if index + 1 >= length:
            repaired.append("\\\\")
            index += 1
            continue

        next_char = text[index + 1]
        if next_char in {'"', "\\", "/"}:
            repaired.extend((char, next_char))
            index += 2
            continue

        if next_char.isascii() and next_char.isalpha():
            command_end = index + 1
            while (
                command_end < length
                and text[command_end].isascii()
                and text[command_end].isalpha()
            ):
                command_end += 1
            command = text[index + 1 : command_end]

            is_json_unicode = (
                next_char == "u"
                and index + 6 <= length
                and all(
                    digit in "0123456789abcdefABCDEF"
                    for digit in text[index + 2 : index + 6]
                )
            )
            if is_json_unicode:
                repaired.append(text[index : index + 6])
                index += 6
                continue

            if len(command) == 1 and next_char in "bfnrt":
                repaired.extend((char, next_char))
            else:
                # Multi-letter sequences such as \frac, \textbf and \nabla
                # are LaTeX commands, not JSON escape sequences.
                repaired.append("\\\\")
                repaired.append(command)
            index = command_end
            continue

        # Preserve unknown LaTeX escapes such as \{ by escaping the slash for
        # JSON while keeping the original content after decoding.
        repaired.append("\\\\")
        repaired.append(next_char)
        index += 2

    return "".join(repaired)


def _subquestion_literal_ranges(text: str) -> list[tuple[int, int]]:
    """Keep math, code/URLs and quoted examples out of layout-only edits."""
    from mathbank.content_locks import _formulas
    from mathbank.question_assets import markdown_literal_ranges

    ranges = [*markdown_literal_ranges(text), *[(f.start, f.end) for f in _formulas(text)]]
    for opening, closing in (("“", "”"), ("‘", "’"), ("「", "」"), ("『", "』"), ('"', '"')):
        ranges.extend(m.span() for m in re.finditer(
            re.escape(opening) + r"[\s\S]*?" + re.escape(closing), text,
        ))
    ranges.extend(m.span() for m in re.finditer(r"(?m)^[ \t]*>[^\n]*", text))
    return ranges


def _complete_choice_circle_ranges(text: str, protected: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Protect circled option starts only in a proven complete A/B/C/D group.

    A standalone A. is not evidence. Require four nonempty ordered labels in
    one visible question region, with the first at a paragraph/line boundary;
    references in math, literals and quotations do not contribute labels.
    """
    def inside(position):
        return any(start <= position < end for start, end in protected)

    boundaries = [0, *[
        m.start() for m in re.finditer(r"(?m)^[ \t]*[1-9]\d{0,2}[.．、](?=\D|$)", text)
        if not inside(m.start())
    ], len(text)]
    boundaries = sorted(set(boundaries))
    ranges = []
    label_re = re.compile(r"(?<!\S)([A-H])[.．、][ \t]*")
    for left, right in zip(boundaries, boundaries[1:]):
        labels = [m for m in label_re.finditer(text, left, right) if not inside(m.start(1))]
        if len(labels) != 4 or [m.group(1) for m in labels] != list("ABCD"):
            continue
        first = labels[0].start(1)
        if text[text.rfind("\n", left, first) + 1:first].strip():
            continue
        options = [text[m.end():labels[i + 1].start()] if i < 3 else text[m.end():right]
                   for i, m in enumerate(labels)]
        if any(not option.strip() for option in options):
            continue
        for label, option in zip(labels, options):
            visible = re.search(r"\S", option)
            position = label.end() + visible.start()
            if text[position] in "①②③④⑤⑥⑦⑧⑨⑩" and not inside(position):
                ranges.append((label.start(1), position + 1))
    return ranges


def normalize_subquestions_double_newlines(text: str) -> str:
    """Ensure subquestions (1), (2), (i), (ii), （1）, （2） start on a clean paragraph with double newlines."""
    if not text or not isinstance(text, str):
        return text

    s = text.strip()
    protected = _subquestion_literal_ranges(s)
    protected.extend(_complete_choice_circle_ranges(s, protected))
    def separate_subquestion(match):
        if any(start < match.end() and match.start() < end for start, end in protected):
            return match.group()
        # A leading Word question number can be followed immediately by its
        # first subquestion: "15.(1)计算". Its dot belongs to the outer number,
        # so consuming it leaves an unnumbered source fragment after splitting.
        start = match.start()
        line_start = s.rfind("\n", 0, start) + 1
        heading_dot = (s[start:start + 1] == "."
                       and re.fullmatch(r"[ \t]*\d{1,3}", s[line_start:start]) is not None)
        return ("." if heading_dot else "") + "\n\n" + match.group(1) + " "
    # Replace single newline or punctuation-attached subquestion with standard double newlines
    s = re.sub(
        r'(?<!^)(?<!\n\n)(?:[。；;!！\.]|\s+|\n)\s*([(（](?:[1-9]|10|[ivxIVX]+)[)）]|\([1-9]\)|（[1-9]）|[①②③④⑤⑥⑦⑧⑨⑩])(?=\s*[\u4e00-\u9fa5a-zA-Z\$])',
        separate_subquestion,
        s
    )
    literal_ranges = _subquestion_literal_ranges(s)
    s = re.sub(r'\n{3,}', lambda m: m.group() if any(
        start < m.end() and m.start() < end for start, end in literal_ranges
    ) else '\n\n', s)
    return s.strip()


def realign_missing_images_to_questions(questions: list, raw_markdown: str) -> list:
    """Ensure all images extracted in raw_markdown are preserved in questions' content with '如图' keyword priority."""
    if not questions or not raw_markdown or not isinstance(raw_markdown, str):
        return questions

    raw_images = re.findall(r'!\[.*?\]\((/static/uploads/[^)]+)\)', raw_markdown)
    if not raw_images:
        return questions

    assigned_images = set()
    for q in questions:
        if isinstance(q, dict):
            c = q.get('content', '') or ''
            for img in re.findall(r'!\[.*?\]\((/static/uploads/[^)]+)\)', c):
                assigned_images.add(img)

    unassigned = [img for img in raw_images if img not in assigned_images]
    if not unassigned:
        return questions

    figure_keyword_pattern = re.compile(r'如[右下简]?图(?:所示)?|图形|图\s*\d+')

    # Find candidate questions that explicitly mention '如图' but lack images
    fig_candidate_qs = [
        q for q in questions
        if isinstance(q, dict) and figure_keyword_pattern.search(q.get('content', '')) and not re.search(r'!\[.*?\]\(', q.get('content', ''))
    ]

    for img_url in unassigned:
        matched_q = None

        # Strategy 1: Assign in sequence to candidate questions that explicitly mention '如图'
        if fig_candidate_qs:
            matched_q = fig_candidate_qs.pop(0)

        # Strategy 2: Text snippet fingerprint matching (pre-image 25 chars)
        pattern = r'([\s\S]{1,250})!\[.*?\]\(' + re.escape(img_url) + r'\)'
        m = re.search(pattern, raw_markdown)
        if not matched_q and m:
            snippet = m.group(1).strip()
            kw = snippet[-25:].strip()
            if kw:
                for q in questions:
                    if isinstance(q, dict) and kw in q.get('content', ''):
                        matched_q = q
                        break

        # Strategy 3: Fallback to last question
        if not matched_q and questions:
            matched_q = questions[-1]

        if matched_q and isinstance(matched_q, dict):
            content = matched_q.get('content', '').strip()
            matched_q['content'] = (content + f'\n\n![]({img_url})').strip()
            if 'referenced_images' not in matched_q or not isinstance(matched_q['referenced_images'], list):
                matched_q['referenced_images'] = []
            if img_url not in matched_q['referenced_images']:
                matched_q['referenced_images'].append(img_url)

    return questions


def _parse_response(raw_text: str, loads, diagnostics: dict | None) -> Any:
    """Parse one complete response; report accepted string repairs without model text."""

    if diagnostics is not None:
        diagnostics["json_repairs"] = []
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("AI 返回了空的 JSON 内容。")

    stripped = _strip_markdown_fence(raw_text)
    candidate = _preserve_json_fillin_command(stripped)
    repairs = ["fillin"] if candidate != stripped else []
    try:
        parsed_data = loads(candidate)
    except json.JSONDecodeError:
        # Only syntax errors are repairable. Ambiguous objects and invalid
        # numbers raise ValueError and must never fall through to a retry.
        repaired = _repair_json_string_content(candidate)
        if repaired == candidate:
            raise
        parsed_data = loads(repaired)
        repairs.append("string_escapes")
    if diagnostics is not None:
        diagnostics["json_repairs"] = repairs
    return parsed_data


def parse_ai_json(
    raw_text: str, raw_markdown: Optional[str] = None, *, diagnostics: dict | None = None,
) -> Any:
    """Parse complete JSON, then normalize question formatting and image slots."""
    parsed_data = _parse_response(raw_text, _strict_loads, diagnostics)

    # Post-process: auto-heal subquestions double newlines in questions
    if isinstance(parsed_data, dict) and "questions" in parsed_data and isinstance(parsed_data["questions"], list):
        for q in parsed_data["questions"]:
            if isinstance(q, dict) and "content" in q and isinstance(q["content"], str):
                q["content"] = normalize_subquestions_double_newlines(q["content"])
        if raw_markdown:
            parsed_data["questions"] = realign_missing_images_to_questions(parsed_data["questions"], raw_markdown)
    elif isinstance(parsed_data, list):
        for q in parsed_data:
            if isinstance(q, dict) and "content" in q and isinstance(q["content"], str):
                q["content"] = normalize_subquestions_double_newlines(q["content"])
        if raw_markdown:
            parsed_data = realign_missing_images_to_questions(parsed_data, raw_markdown)

    return parsed_data
