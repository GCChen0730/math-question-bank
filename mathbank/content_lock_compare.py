"""Semantic comparison and algebra-equivalence reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from collections import Counter, defaultdict
import re
import unicodedata
from typing import Any

from mathbank.question_assets import _mask_literals, markdown_literal_ranges
from .content_lock_common import *
from .content_lock_math import *
from .content_lock_source import *
from .content_lock_keys import *








_NUMERIC_LITERAL = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:\\%|%)?')








_BARE_MATH_ALIASES = {
    'le': '≤', 'leq': '≤', 'leqslant': '≤', 'ge': '≥', 'geq': '≥', 'geqslant': '≥', 'lt': '<', 'gt': '>',
    'ne': '≠', 'neq': '≠', 'in': '∈', 'notin': '∉', 'cap': '∩', 'cup': '∪',
    'subseteq': '⊆', 'supseteq': '⊇', 'subset': '⊂', 'supset': '⊃',
    'forall': '∀', 'exists': '∃', 'infty': '∞', 'emptyset': '∅', 'varnothing': '∅',
    'times': '×', 'div': '÷', 'pm': '±', 'mp': '∓', 'mid': '|',
}
_BARE_SCRIPTS = dict(zip('⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉ᵢ',
                        ['^' + str(n) for n in range(10)] + ['_' + str(n) for n in range(10)] + ['_i']))
_IMAGE_REFERENCE = re.compile(
    r'!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:[ \t]+[^)]*)?\s*\)'
    r'|\\includegraphics(?:\[[^\]]*\])?\{([^{}]+)\}',
)














def _answer_table_comparison_layout(source: str) -> str:
    """Mask only a complete one-cell table whose sole payload starts an answer.

    Some Word exports put just the explanation in a one-cell border. Keep all
    payload bytes/offsets; multiple columns/rows, merged or nested tables and
    tables containing a stem never qualify for this comparison-only mask.
    """
    table = re.compile(r'\\begin\{tabular\}\{\|?[clr]\|?\}([\s\S]*?)\\end\{tabular\}')
    protected = [(formula.start, formula.end) for formula in _formulas(source)]
    protected.extend((match.start(), match.end()) for match in re.finditer(r'```[\s\S]*?```', source))
    table_events = list(re.finditer(r'\\(begin|end)\{(tabular\*?|tabularx|longtable|tblr|longtblr|talltblr)\}', source))
    masks = []
    for match in table.finditer(source):
        if any(left <= match.start() < right for left, right in protected):
            continue
        ancestors = []
        malformed = False
        for event in table_events:
            if event.start() >= match.start():
                break
            action, name = event.groups()
            if action == 'begin':
                ancestors.append(name)
            elif not ancestors or ancestors.pop() != name:
                malformed = True
        if ancestors or malformed:
            continue
        start, end = match.start(1), match.end(1)
        while start < end and source[start].isspace():
            start += 1
        if source.startswith(r'\hline', start):
            start += len(r'\hline')
        while start < end and source[start].isspace():
            start += 1
        while end > start and source[end - 1].isspace():
            end -= 1
        if source[:end].endswith(r'\hline'):
            end -= len(r'\hline')
        while end > start and source[end - 1].isspace():
            end -= 1
        if source[:end].endswith('\\\\'):
            end -= 2
        while end > start and source[end - 1].isspace():
            end -= 1
        body = source[start:end]
        if not re.match(r'(?:' + _ANSWER_LABEL + r'|(?:参考答案|答案|解答|解)[：:])', body):
            continue
        if re.search(r'&|\\\\|\\(?:hline|multicolumn|multirow|begin|end)\b', body):
            continue
        if _NUMBER.search(body):
            continue
        masks.extend(((match.start(), start), (end, match.end())))
    for start, end in reversed(sorted(masks)):
        source = source[:start] + ' ' * (end - start) + source[end:]
    return source


def _comparable_answer(value: str, source: str) -> str:
    """Ignore a redundant plain summary only when the source explicitly says it.

    PDF splitters commonly prepend ``C`` or ``19`` to otherwise verbatim source
    explanations. This is not a license to derive an answer, ignore a conflicting
    result, or drop the explanation. Spaces preserve every formula/image offset.
    """
    token = r'(?:[A-H]{1,8}|[+-]?\d+(?:\.\d+)?)'
    header = re.match(r'^\s*(?:\[EXTRACTED_ORIGINAL\]\s*)?(' + token + r')[ \t]*\n(?:[ \t]*\n)?', value)
    if not header or not value[header.end():].strip():
        return value
    source_value = source.lstrip()
    source_number = _NUMBER.match(source_value)
    if source_number:
        source_value = source_value[source_number.end():]
    source_value = strip_source_answer_label(source_value).lstrip()
    first_line = source_value.splitlines()[0].strip() if source_value else ''
    # The source's own summary is part of the evidence, including when its
    # value differs. Never discard a candidate summary and accidentally hide
    # that difference. Only explicit, complete presentation wrappers qualify.
    source_summary = re.fullmatch(token, first_line) or re.fullmatch(
        r'\\(?:textbf|textit|textrm)\{[ \t]*' + token + r'[ \t]*\}'
        r'|\*\*' + token + r'\*\*|__' + token + r'__', first_line,
    )
    if source_summary:
        return value
    explicit = re.compile(
        r'(?:故[ \t]*选|(?:故[ \t]*)?答案[ \t]*(?:为|是))[ \t]*[:：]?[ \t]*'
        r'(?:\$[ \t]*(' + token + r')[ \t]*\$|(' + token + r')(?=[ \t]*[。．.,，\n]|[ \t]*$))'
    )
    layout = _comparison_layout(source)
    literal = markdown_literal_ranges(layout)
    literal_mask = _mask_literals(layout, tex_comments=False)
    formulas = _formulas(layout, literal_ranges=literal)
    results = {
        match.group(1) or match.group(2) for match in explicit.finditer(layout)
        if literal_mask[match.start():match.end()] == layout[match.start():match.end()]
        and not any(left < match.end() and match.start() < right for left, right in literal)
        and not any(formula.start <= match.start() < formula.end for formula in formulas)
    }
    if results == {header.group(1)}:
        return ' ' * header.end() + value[header.end():]
    return value


def _source_parts(source: str, locks: list[ContentLock], *, excluded_literal_ranges=()) -> list[_SourcePart]:
    source_formulas = _formulas(source, literal_ranges=excluded_literal_ranges)
    # The caller supplies the same source it locked. Do not guess if it differs.
    source_formulas = [
        _Formula(span.start, span.end, span.formula,
                 locks[index].lock_id if index < len(locks) and locks[index].original == span.formula else None)
        for index, span in enumerate(source_formulas)
    ]
    ignored_instructions = _preamble_instruction_starts(source)
    literal_ranges = [(match.start(), match.end()) for match in re.finditer(
        r'\\begin\{(?:verbatim\*?|Verbatim|lstlisting|minted)\}[\s\S]*?\\end\{(?:verbatim\*?|Verbatim|lstlisting|minted)\}'
        r'|<!--[\s\S]*?-->', source)]
    literal_ranges.extend(excluded_literal_ranges)
    fence_start = None
    for fence in re.finditer(r'^[ \t]{0,3}(`{3,}|~{3,})[^\n]*$', source, re.MULTILINE):
        marker = fence.group(1)
        if fence_start is None:
            fence_start = fence.start(), marker[0], len(marker)
        elif marker[0] == fence_start[1] and len(marker) >= fence_start[2]:
            literal_ranges.append((fence_start[0], fence.end()))
            fence_start = None
    if fence_start is not None:
        literal_ranges.append((fence_start[0], len(source)))
    answer_excluded_ranges = [
        *literal_ranges, *markdown_literal_ranges(source),
        *[(formula.start, formula.end) for formula in source_formulas],
    ]
    answer_table_ranges = _source_answer_table_ranges(source)
    answer_literal_mask = _mask_literals(source, tex_comments=False)
    events: list[tuple[int, int | None, str]] = [
        (match.start(), int(match.group(1) or match.group(2)), 'content')
        for match in _NUMBER.finditer(source) if match.start() not in ignored_instructions
    ]
    # TeX questions are only top-level items; choices and nested lists are not questions.
    environment_stack: list[str] = []
    list_depth = 0
    for match in re.finditer(r'\\(begin|end)\{([^{}]+)\}|\\(question|qitem|item)\b', source):
        action, environment, command = match.groups()
        if action == 'begin':
            if environment in ('question', 'problem'):
                events.append((match.start(), None, 'content'))
            environment_stack.append(environment)
        elif action == 'end':
            if environment_stack and environment_stack[-1] == environment:
                environment_stack.pop()
        elif command in ('question', 'qitem') and not any(env in ('choices', 'solution', 'answer') for env in environment_stack):
            events.append((match.start(), None, 'content'))
        elif command == 'item':
            list_depth = sum(env in ('enumerate', 'questions') for env in environment_stack)
            if list_depth == 1 and environment_stack[-1:] in (['enumerate'], ['questions']):
                events.append((match.start(), None, 'content'))
    for heading in _HEADING.finditer(source):
        heading_end = source.find('\n', heading.start())
        heading_end = len(source) if heading_end < 0 else heading_end
        heading_line = source[heading.start():heading_end]
        events.append((heading.start(), None, 'answers' if re.search('参考答案|答案与解析|试题解析|参考解析', heading_line) else 'extra'))
    events_by_start = {}
    for event in events:
        if (not any(f.start < event[0] < f.end for f in source_formulas)
                and not any(start <= event[0] < end for start, end in literal_ranges)):
            # Explicit numbered/heading events take precedence over generic TeX.
            previous = events_by_start.get(event[0])
            if previous is None or event[1] is not None or event[2] != 'content':
                events_by_start[event[0]] = event
    events = sorted(events_by_start.values(), key=lambda event: event[0])
    if not events:
        events = [(0, None, 'content')]
    elif events[0][0] != 0:
        events.insert(0, (0, None, 'extra'))
    parts: list[_SourcePart] = []
    answers_section = False

    def append(start: int, end: int, number: int | None, field: str, owner: int | None = None) -> int:
        formulas = tuple(_Formula(f.start - start, f.end - start, f.formula, f.lock_id)
                         for f in source_formulas if start <= f.start < end)
        parts.append(_SourcePart(source[start:end], number, field, formulas, owner, start, end))
        return len(parts) - 1

    for index, (start, number, kind) in enumerate(events):
        end = events[index + 1][0] if index + 1 < len(events) else len(source)
        if kind == 'answers':
            answers_section = True
            append(start, end, None, 'extra')
        elif kind == 'extra':
            append(start, end, None, 'extra')
        elif answers_section:
            append(start, end, number, 'answer_markdown')
        else:
            heading = _NUMBER.match(source[start:end])
            if heading and re.fullmatch(r'[ \t\r\n]*(?:待补充|[（(【]待补充[）)】])[。.]?[ \t\r\n]*',
                                       source[start + heading.end():end]):
                append(start, end, number, 'placeholder')
                continue
            answer_start = find_source_answer_start(
                source, start, end, excluded_ranges=answer_excluded_ranges,
                table_ranges=answer_table_ranges, literal_mask=answer_literal_mask,
            )
            if answer_start:
                owner = append(start, answer_start.start, number, 'content')
                append(answer_start.start, end, number, 'answer_markdown', owner)
            else:
                append(start, end, number, 'content')
    return parts


def reconcile_visible_math(
    questions: list[dict[str, Any]],
    locks: list[ContentLock],
    source: str,
    *,
    tex_comments: bool = True,
) -> dict[str, Any]:
    """Reconcile formulas locally and return reviewable, never silently lost results.

    IDs remain useful evidence, but ID-less output is accepted only at matching
    formula slots inside a uniquely identified source question. Uncertain source
    fragments are returned separately so dropping a whole question stays visible.
    The source is the exact original text passed to ``lock_visible_math``.
    """
    source = str(source or '')
    by_id = {lock.lock_id: lock for lock in locks}
    parts = _source_parts(source, locks, excluded_literal_ranges=(
        markdown_literal_ranges(source) if not tex_comments else ()
    ))
    table_layout = _answer_table_comparison_layout(source)
    format_sources = {index: table_layout[part.source_start:part.source_end]
                      for index, part in enumerate(parts)}
    format_contexts = {
        index: '\n'.join(other.text for other_index, other in enumerate(parts)
                          if other_index == index or other.owner == index or part.owner == other_index
                          or part.number is not None and other.number == part.number)
        for index, part in enumerate(parts)
    }
    ignored_source_notes = []
    instruction_count = len(_preamble_instruction_starts(source))
    footer_count = len(_page_footer_ranges(source))
    if instruction_count:
        ignored_source_notes.append(f'已忽略卷首 {instruction_count} 条考试说明。')
    if footer_count:
        ignored_source_notes.append(f'已按页脚格式排除 {footer_count} 处页面标记。')
    placeholders = [str(part.number) for part in parts if part.field == 'placeholder' and part.number is not None]
    if placeholders:
        ignored_source_notes.append('原题 ' + '、'.join(placeholders) + ' 仅为“待补充”占位，已单独标注，未作为遗漏题。')
    content_parts = [index for index, part in enumerate(parts) if part.field == 'content']
    staged = [dict(question) for question in questions]
    output_formulas = {
        (index, field): _formulas(str(question.get(field) or ''), by_id, literal_ranges=(
            markdown_literal_ranges(str(question.get(field) or '')) if not tex_comments else ()
        ))
        for index, question in enumerate(staged) for field in ('content', 'answer_markdown')
    }
    id_counts = Counter(formula.lock_id for formulas in output_formulas.values()
                        for formula in formulas if formula.lock_id)
    # Exactly-once counting is taken from the raw model references, before any
    # optional shell span is consumed. Unknown/duplicate IDs keep their old spans.
    shell_ids = {lock_id for lock_id, count in id_counts.items() if count == 1 and lock_id in by_id}
    if shell_ids:
        output_formulas = {
            (index, field): _formulas(str(question.get(field) or ''), by_id, shell_ids=shell_ids, tex_comments=tex_comments, literal_ranges=(
                markdown_literal_ranges(str(question.get(field) or '')) if not tex_comments else ()
            ))
            for index, question in enumerate(staged) for field in ('content', 'answer_markdown')
        }
    source_id_part = {formula.lock_id: index for index, part in enumerate(parts)
                      for formula in part.formulas if formula.lock_id}
    skeletons = {index: _skeleton(part.text, part.formulas) for index, part in enumerate(parts)}
    numeric_sources = {index: _numeric_comparison(part.text, part.formulas) for index, part in enumerate(parts)}
    assignments: dict[int, int] = {}
    answer_assignments: dict[int, int] = {}
    reasons: dict[int, list[str]] = defaultdict(list)
    source_excerpts: dict[int, str] = {}
    review_parts: dict[int, set[int]] = defaultdict(set)
    matched_parts: set[int] = set()
    verified_ids: set[str] = set()
    by_id_verified: set[str] = set()
    by_content_verified: set[str] = set()
    numeric_replacements: dict[tuple[int, str], list[tuple[int, int, str]]] = defaultdict(list)
    comparison_sources: dict[tuple[int, int], str] = {}

    def source_for_question(q_index: int, part_index: int) -> str:
        key = q_index, part_index
        if key not in comparison_sources:
            part = parts[part_index]
            comparison_sources[key] = (_question_metadata_layout(part.text, staged[q_index])
                                       if part.field == 'content' else part.text)
        return comparison_sources[key]

    def review(index: int, reason: str, part_index: int | None = None) -> None:
        if reason not in reasons[index]:
            reasons[index].append(reason)
        if part_index is not None:
            review_parts[index].add(part_index)
            source_excerpts[index] = '\n\n'.join(parts[part].text for part in sorted(review_parts[index]))

    for q_index, question in enumerate(staged):
        value = str(question.get('content') or '')
        formulas = output_formulas[q_index, 'content']
        signature = _skeleton(value, formulas)
        number_match = _NUMBER.match(value)
        number = int(number_match.group(1) or number_match.group(2)) if number_match else None
        candidates = [index for index in content_parts if number is not None and parts[index].number == number]
        if len(candidates) != 1:
            candidates = [index for index in content_parts
                          if _skeleton(source_for_question(q_index, index), parts[index].formulas) == signature]
        if len(candidates) != 1:
            numeric_output = _numeric_comparison(value, formulas)
            if numeric_output is not None:
                candidates = [index for index in content_parts
                              if (candidate := _numeric_comparison(source_for_question(q_index, index), parts[index].formulas)) is not None
                              and candidate.signature == numeric_output.signature]
        if len(candidates) != 1:
            candidates = [index for index in content_parts
                          if _delimited_equivalence(_question_metadata_layout(format_sources[index], question), parts[index].formulas, value, formulas,
                                                    locate_only=True, context=format_contexts[index],
                                                    allow_layout_only=format_sources[index] != parts[index].text) is not None]
        if len(candidates) != 1:
            # Exact, unique prose anchors identify the fragment for human review;
            # unlike fuzzy similarity they cannot certify changed formulas.
            anchored: set[int] = set()
            for index in content_parts:
                source_segments = skeletons[index].split('⟦FORMULA⟧')
                for segment in source_segments:
                    for offset in range(max(0, len(segment) - 11)):
                        anchor = segment[offset:offset + 12]
                        if anchor in signature and sum(anchor in skeletons[other] for other in content_parts) == 1:
                            anchored.add(index)
                            break
            candidates = list(anchored)
        if len(candidates) != 1:
            referenced_parts = {source_id_part.get(f.lock_id) for f in formulas if f.lock_id}
            if len(referenced_parts) == 1 and next(iter(referenced_parts)) in content_parts:
                candidates = list(referenced_parts)
        if len(candidates) == 1:
            assignments[q_index] = candidates[0]
            matched_parts.add(candidates[0])
        else:
            review(q_index, '无法唯一确定这道题在原文中的位置，请核对是否漏题或串题。')

    duplicate_parts = {part for part, count in Counter(assignments.values()).items() if count > 1}
    # An ID alone cannot distinguish swapping two formulas from swapping two
    # otherwise identical question stems. Preserve source ordering as evidence.
    latest: tuple[int, int] | None = None
    for q_index, part_index in assignments.items():
        if latest is not None and part_index < latest[1]:
            review(q_index, '拆分题目顺序与原文不一致，请核对是否串题或调换。', part_index)
            review(latest[0], '拆分题目顺序与原文不一致，请核对是否串题或调换。', latest[1])
        if latest is None or part_index > latest[1]:
            latest = q_index, part_index

    def compare(q_index: int, field: str, part_index: int) -> None:
        part = parts[part_index]
        value = str(staged[q_index].get(field) or '')
        if field == 'answer_markdown':
            value = _comparable_answer(value, part.text)
        formulas = output_formulas[q_index, field]
        label = '题干' if field == 'content' else '原版答案'
        expected_text = source_for_question(q_index, part_index)
        exact_skeleton = _skeleton(value, formulas) == _skeleton(expected_text, part.formulas)
        numeric_source = (_numeric_comparison(expected_text, part.formulas)
                          if expected_text != part.text else numeric_sources[part_index])
        numeric_output = _numeric_comparison(value, formulas) if not exact_skeleton else None
        numeric_match = bool(numeric_source is not None and numeric_output is not None
                             and numeric_source.signature == numeric_output.signature
                             and len(numeric_source.formulas) == len(numeric_output.formulas)
                             and len(numeric_source.numbers) == len(numeric_output.numbers))
        delimited_source = (_question_metadata_layout(format_sources[part_index], staged[q_index])
                            if field == 'content' else format_sources[part_index])
        delimited_pairs = (_delimited_equivalence(delimited_source, part.formulas, value, formulas,
                                                 context=format_contexts[part_index],
                                                 allow_layout_only=format_sources[part_index] != part.text)
                           if not exact_skeleton and not numeric_match else None)
        if delimited_pairs is None and _image_positions(value, formulas, numeric=numeric_match) != _image_positions(expected_text, part.formulas, numeric=numeric_match):
            review(q_index, f'{label}插图的引用或所在位置与原文不同，请核对缺图、错图及选项位置。', part_index)
        if not exact_skeleton and not numeric_match and delimited_pairs is None:
            review(q_index, f'{label}文字或公式位置与原文未能完整对应，请对照原文核对。', part_index)
            return
        pairs = [(expected, actual, actual.start, actual.end, expected.formula, False)
                 for expected, actual in zip(part.formulas, formulas)]
        if delimited_pairs is not None:
            pairs = [(expected, actual, actual.start, actual.end, expected.formula, False)
                     for expected, actual in delimited_pairs]
        if numeric_match:
            pairs = [(expected, actual, actual.start, actual.end, expected.formula, False)
                     for expected, actual in zip(numeric_source.formulas, numeric_output.formulas)]
            for expected_number, actual_number in zip(numeric_source.numbers, numeric_output.numbers):
                if expected_number.formula is None:
                    if actual_number.formula is not None and actual_number.formula.lock_id:
                        review(q_index, f'{label}数字位置引用了其他来源的公式编号，请核对是否串题。', part_index)
                    continue
                pairs.append((expected_number.formula, actual_number.formula, actual_number.start, actual_number.end,
                              part.text[expected_number.start:expected_number.end], True))
            pairs.sort(key=lambda pair: pair[0].start)
        slots = {formula.start: index for index, formula in enumerate(part.formulas, 1)}
        for expected, actual, start, end, original, number_equivalent in pairs:
            slot = slots[expected.start]
            if not expected.lock_id:
                review(q_index, '原文公式定位信息不完整，请对照原文核对。', part_index)
            elif actual is not None and actual.lock_id:
                if actual.lock_id != expected.lock_id:
                    review(q_index, f'{label}第 {slot} 处公式编号属于其他位置，可能发生串题或调换。', part_index)
                elif id_counts[actual.lock_id] > 1:
                    review(q_index, f'{label}第 {slot} 处公式编号重复出现，请核对是否重复或遗漏内容。', part_index)
                else:
                    verified_ids.add(expected.lock_id)
                    by_id_verified.add(expected.lock_id)
            elif number_equivalent or actual is not None and _math_key(actual.formula) == _math_key(expected.formula):
                verified_ids.add(expected.lock_id)
                by_content_verified.add(expected.lock_id)
                if numeric_match or delimited_pairs is not None:
                    numeric_replacements[q_index, field].append((start, end, original))
            else:
                review(q_index, f'{label}第 {slot} 处公式与原文不同，请核对符号、数值和次序。', part_index)

    for q_index, part_index in assignments.items():
        if part_index in duplicate_parts:
            review(q_index, '多道拆分结果对应同一段原文，请核对重复题与遗漏题。', part_index)
        compare(q_index, 'content', part_index)
        source_part = parts[part_index]
        answer_parts = [index for index, part in enumerate(parts) if part.field == 'answer_markdown'
                        and (part.owner == part_index or source_part.number is not None and part.number == source_part.number)]
        if len(answer_parts) == 1:
            answer_assignments[q_index] = answer_parts[0]
            matched_parts.add(answer_parts[0])
            compare(q_index, 'answer_markdown', answer_parts[0])
        elif str(staged[q_index].get('answer_markdown') or '').replace('[EXTRACTED_ORIGINAL]', '').strip():
            review(q_index, '无法在原文中唯一定位对应答案，需核对答案是否来自原卷。', part_index)

    # Apply replacements only after every match has been analyzed. Known IDs can
    # still be displayed as formulas on review cards; they never certify a slot
    # belonging to another source position. Unknown IDs are readable review text.
    overwritten = 0
    for (q_index, field), formulas in output_formulas.items():
        value = str(staged[q_index].get(field) or '')
        replacements: list[tuple[int, int, str]] = []
        part_index = assignments.get(q_index)
        if field == 'answer_markdown' and part_index is not None:
            matches = [index for index, part in enumerate(parts) if part.field == field and
                       (part.owner == part_index or parts[part_index].number is not None and part.number == parts[part_index].number)]
            part_index = matches[0] if len(matches) == 1 else None
        comparison_value = _comparable_answer(value, parts[part_index].text) if field == 'answer_markdown' and part_index is not None else value
        expected_formulas = (parts[part_index].formulas if part_index is not None
                             and _skeleton(comparison_value, formulas) == _skeleton(source_for_question(q_index, part_index), parts[part_index].formulas) else ())
        for slot, actual in enumerate(formulas):
            if actual.lock_id:
                replacements.append((actual.start, actual.end, actual.formula))
                overwritten += int(actual.overwritten)
                if actual.lock_id not in by_id:
                    review(q_index, '模型返回了无法识别的公式编号，请对照原文补全公式。', part_index)
                elif id_counts[actual.lock_id] > 1:
                    review(q_index, '公式编号重复出现，请核对公式是否放错位置。', part_index)
            elif slot < len(expected_formulas):
                expected = expected_formulas[slot]
                if expected.lock_id in by_content_verified and _math_key(actual.formula) == _math_key(expected.formula):
                    replacements.append((actual.start, actual.end, expected.formula))
        replacements.extend(numeric_replacements.get((q_index, field), []))
        for start, end, replacement in sorted(replacements, reverse=True):
            value = value[:start] + replacement + value[end:]
        if field in staged[q_index] or value:
            staged[q_index][field] = value

    unmatched = [
        {'source_excerpt': part.text, 'reason': ('这段原文未匹配到拆分题目，可能整题遗漏。'
                                               if part.field == 'content' else '这段原版答案未匹配到拆分题目，请人工核对。'
                                               if part.field == 'answer_markdown' else '这段含公式的原文未匹配到题目或原版答案，请人工核对。')}
        for index, part in enumerate(parts) if index not in matched_parts
        and (part.field in {'content', 'answer_markdown'}
             and (_plain_key(part.text) or _image_positions(part.text, part.formulas)) or part.formulas)
    ]
    for q_index, messages in reasons.items():
        existing = staged[q_index].get('source_review') or {}
        staged[q_index]['source_review'] = {
            'required': True,
            'reasons': list(dict.fromkeys([*existing.get('reasons', []), *messages])),
            'source_excerpt': source_excerpts.get(q_index, existing.get('source_excerpt', '')),
        }
    warnings = []
    if by_content_verified:
        warnings.append(f'{len(by_content_verified)} 处公式未使用编号，已按原文题目及所在位置核对并恢复。')
    if reasons:
        warnings.append(f'{len(reasons)} 道题需要对照原文核对，已保留拆分结果。')
    if unmatched:
        warnings.append(f'{len(unmatched)} 段原文未匹配到拆分结果，请核对是否遗漏。')
    duplicate_answers = {part for part, count in Counter(answer_assignments.values()).items() if count > 1}
    evidence_owners = {}
    for mapping, duplicates, field in ((assignments, duplicate_parts, 'content'),
                                       (answer_assignments, duplicate_answers, 'answer_markdown')):
        for q_index, part_index in mapping.items():
            if part_index not in duplicates:
                evidence_owners[q_index, field] = {formula.lock_id for formula in parts[part_index].formulas
                                                  if formula.lock_id in verified_ids}
    _restore_knowledge_point_evidence(staged, locks, evidence_owners, tex_comments=tex_comments)
    report = {
        'math_locks_created': len(locks),
        'math_locks_restored': len(verified_ids),
        'math_locks_overwritten': overwritten,
        'math_locks_missing': len(set(by_id) - verified_ids),
        'math_locks_duplicated': sum(count > 1 for lock_id, count in id_counts.items() if lock_id in by_id),
        'math_locks_by_id': len(by_id_verified),
        'math_locks_by_content': len(by_content_verified),
        'source_review_count': sum(bool((q.get('source_review') or {}).get('required')) for q in staged),
        'source_matches': [
            {
                'question_index': q_index,
                'field': parts[part_index].field,
                'source_number': parts[part_index].number,
                'source_excerpt': parts[part_index].text,
                'source_start': parts[part_index].source_start,
                'source_end': parts[part_index].source_end,
            }
            for mapping, duplicates in ((assignments, duplicate_parts), (answer_assignments, duplicate_answers))
            for q_index, part_index in mapping.items() if part_index not in duplicates
        ],
        'unmatched_source': unmatched,
        'warnings': warnings,
        'ignored_source_notes': ignored_source_notes,
    }
    for question, restored_question in zip(questions, staged):
        question.update(restored_question)
    return report
