"""Semantic keys, numeric comparison and delimited-equivalence helpers."""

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



def _math_key(value: str) -> tuple[str, ...]:
    """Compare literal math spellings, preserving expressions and script extent."""
    value = value.strip()
    for opening, closing in (('$$', '$$'), ('$', '$'), (r'\(', r'\)'), (r'\[', r'\]')):
        if value.startswith(opening) and value.endswith(closing):
            value = value[len(opening):-len(closing)]
            break
    # Tokenize control words before removing spaces: ``\sin x`` must never
    # compare equal to the different command ``\sinx``. Text macro arguments
    # retain their spaces and nested braces verbatim.
    tokens: list[str] = []
    cursor = 0
    token_pattern = re.compile(r'\\[A-Za-z]+|\\.|[^\s]', re.DOTALL)
    # These commands expose token spellings as literal text/paths, and their
    # argument/delimiter syntax varies. Keep the entire formula opaque rather
    # than treating braces, aliases or spaces inside them as math formatting.
    # Do not attempt to parse or infer arbitrary custom TeX macro expansion.
    if any(match.group() in _MATH_LITERAL_COMMANDS for match in token_pattern.finditer(value)):
        return ('literal-math-source', value)
    while cursor < len(value):
        match = token_pattern.search(value, cursor)
        if not match:
            break
        token = match.group()
        cursor = match.end()
        if re.fullmatch(r'\\(?:text[A-Za-z]*|mbox|hbox|operatorname)', token):
            opening = cursor
            while opening < len(value) and value[opening].isspace():
                opening += 1
            if opening < len(value) and value[opening] == '{':
                end, depth = opening + 1, 1
                while end < len(value) and depth:
                    if not _is_escaped(value, end):
                        depth += (value[end] == '{') - (value[end] == '}')
                    end += 1
                if depth == 0:
                    token += value[opening:end]
                    cursor = end
        tokens.append(r'\frac' if token == r'\dfrac' else _MATH_RELATION_SPELLINGS.get(token, token))
    # TeX permits one ASCII letter/digit script without braces. Only remove
    # this optional wrapper, never general groups or multi-token script scopes:
    # x^{2} == x^2, whereas x^{12} != x^12 and x_{a+b} != x_a+b.
    # Text/operator macro arguments above stay opaque. Visible \{...\}, font
    # and vector macros, slanted relations and unknown commands stay distinct.
    key: list[str] = []
    cursor = 0
    while cursor < len(tokens):
        if (tokens[cursor] in ('^', '_') and cursor + 3 < len(tokens)
                and tokens[cursor + 1] == '{' and tokens[cursor + 3] == '}'
                and re.fullmatch(r'[A-Za-z0-9]', tokens[cursor + 2])):
            key.extend((tokens[cursor], tokens[cursor + 2]))
            cursor += 4
        else:
            key.append(tokens[cursor])
            cursor += 1
    return tuple(key)
def _plain_key(value: str) -> str:
    """Discard layout while retaining words, numbers, and option positions."""
    # Compare canonical answer-slot decoration in this copy only. Source
    # evidence and genuine geometric triangle markers remain unchanged.
    from mathbank.fillin_placeholders import normalize_fillin_placeholder_clusters
    value = normalize_fillin_placeholder_clusters(value)
    # Older valid JSON responses sometimes encoded the layout macro \fillin
    # with a single backslash, decoding \f into U+000C. Compare that exact
    # broken blank marker as the same macro; never alter the source evidence
    # or repair unrelated controls, words, or mathematical commands here.
    value = re.sub(r'\x0cillin(?![A-Za-z])', lambda _: r'\fillin', value)
    value = _comparison_layout(value)
    value = _strip_choice_answer_blanks(value.replace('[EXTRACTED_ORIGINAL]', '')).strip()
    number_match = _NUMBER.match(value)
    if number_match:
        value = value[number_match.end():]
    value = strip_source_answer_label(value)
    value = re.sub(r'^\s*\\(?:item|question|qitem)\b(?:\[[^\]]*\])?', '', value)
    value = re.sub(r'!\[[^\]]*\]\([^\n)]*\)', '', value)
    value = re.sub(r'\\includegraphics(?:\[[^\]]*\])?\{[^{}]*\}', '', value)
    value = re.sub(r'\\(?:begin|end)\{(?:choices|enumerate|questions|question|solution|answer)\}(?:\[[^\]]*\])?', '', value)
    value = re.sub(r'(?<![A-Za-z])([A-H])[.．、:：]', lambda m: 'OPTION' + m.group(1), value)
    item_index = 0
    def option(_match: re.Match[str]) -> str:
        nonlocal item_index
        item_index += 1
        return 'OPTION' + chr(64 + item_index)
    value = re.sub(r'\\item(?:\[[^\]]*\])?', option, value)
    value = re.sub(r'\\(?:textbf|textit|textrm|emph|noindent|question|qitem|paren|fillin)\b', '', value)
    value = re.sub(_ANSWER_LABEL + r'|^(?:参考答案|答案|解答|解)[：:]', '', value)
    # Bare numeric data is common in Word paragraphs, not just in math spans.
    # Preserve decimal points and visible operators; changing 20% to 20, or
    # 1.5 to 15, must never be certified as a harmless layout change.
    value = value.translate(str.maketrans({'（': '(', '）': ')', '％': '%', '＋': '+', '－': '-', '＝': '='}))
    value = re.sub(r'\(\s*\)', '', value)
    value = re.sub(r'(?<=\d)[.．](?=\d)', 'MATHBANKDECIMALPOINT', value)
    return re.sub(r'[^\w+\-=<>%‰‱°×÷±∓√∞∈∉∪∩⊂⊆⊃⊇≤≥≠≈∥⊥∠△^/():\[\]]+|_', '', value, flags=re.UNICODE)
def _skeleton(value: str, formulas: list[_Formula] | tuple[_Formula, ...]) -> str:
    parts: list[str] = []
    cursor = 0
    for formula in formulas:
        parts.append(value[cursor:formula.start])
        # A word placeholder survives normalization and preserves each slot.
        parts.append('MATHBANKFORMULASLOT')
        cursor = formula.end
    parts.append(value[cursor:])
    return _plain_key(''.join(parts)).replace('MATHBANKFORMULASLOT', '⟦FORMULA⟧')
def _numeric_literal(formula: str) -> str | None:
    value = formula.strip()
    for opening, closing in (('$$', '$$'), ('$', '$'), (r'\(', r'\)'), (r'\[', r'\]')):
        if value.startswith(opening) and value.endswith(closing):
            value = value[len(opening):-len(closing)].strip()
            return value.replace(r'\%', '%') if _NUMERIC_LITERAL.fullmatch(value) else None
    return None
def _numeric_comparison(value: str, formulas: list[_Formula] | tuple[_Formula, ...]) -> _NumericComparison | None:
    """Compare number atoms in prose/math without discarding locks or positions.

    Decimal points, signs, percentages, numeric boundaries and prose positions
    survive. Non-numeric expressions remain ordinary protected formula slots.
    This comparison copy is never returned as user content.
    """
    value = _comparison_layout(value)
    if 'mathbanknumericstart' in value:
        return None
    prefix = _NUMBER.match(value.lstrip())
    if prefix and not value.lstrip()[prefix.end():].strip():
        prefix = None  # A standalone answer "28." is not a question heading.
    cursor = len(value) - len(value.lstrip()) + prefix.end() if prefix else 0
    # This fallback only changes numeric delimiters. The ordinary prose key
    # intentionally discards presentation punctuation; it must not discard an
    # unparsed operator, combining mark or subscript next to a numeric atom.
    # Keep such expressions on the strict comparison path instead.
    prose = []
    prose_cursor = cursor
    for formula in formulas:
        if formula.start < cursor:
            return None
        prose.append(value[prose_cursor:formula.start])
        prose_cursor = formula.end
    prose.append(value[prose_cursor:])
    prose_text = re.sub(
        r'!\[[^\]]*\]\([^\n)]*\)|\\includegraphics(?:\[[^\]]*\])?\{[^{}]*\}',
        '', ''.join(prose),
    )
    if any(char in "_$^*'`·•′″‴⁗" or (ord(char) > 127 and (unicodedata.category(char)[0] in 'SM'
                                                        or unicodedata.category(char) == 'Pd'))
           for char in prose_text):
        return None
    chunks: list[str] = []
    segments: list[tuple[int, int, int, int, _Formula | None]] = []
    other_formulas: list[_Formula] = []
    length = 0

    def append(text: str, start: int, end: int, formula: _Formula | None = None) -> None:
        nonlocal length
        chunks.append(text)
        segments.append((length, length + len(text), start, end, formula))
        length += len(text)

    for formula in formulas:
        if formula.start < cursor:
            return None
        append(value[cursor:formula.start], cursor, formula.start)
        number = _numeric_literal(formula.formula)
        if number is None:
            append('MATHBANKFORMULASLOT', formula.start, formula.end, formula)
            other_formulas.append(formula)
        else:
            append(number, formula.start, formula.end, formula)
        cursor = formula.end
    append(value[cursor:], cursor, len(value))
    flat = ''.join(chunks)
    replacements = []
    atoms: dict[str, _NumericAtom] = {}
    for index, match in enumerate(_NUMERIC_LITERAL.finditer(flat)):
        intersecting = [segment for segment in segments
                        if segment[4] is not None and segment[0] < match.end() and match.start() < segment[1]]
        if len(intersecting) > 1:
            return None  # $2$$8$ must not certify the single original atom 28.
        formula = None
        if intersecting:
            left, right, original_start, original_end, formula = intersecting[0]
            if not (match.start() <= left <= right <= match.end()):
                return None
            if flat[match.start():left] not in ('', '+', '-') or flat[right:match.end()] not in ('', '%', r'\%'):
                return None  # Do not certify partial wrapping such as $2$8.
            start = original_start - (left - match.start())
            end = original_end + (match.end() - right)
        else:
            segment = next((segment for segment in segments if segment[4] is None
                            and segment[0] <= match.start() and match.end() <= segment[1]), None)
            if segment is None:
                return None
            start = segment[2] + match.start() - segment[0]
            end = start + len(match.group())
        # Letter-only IDs keep the number tokenizer from reading its own tokens.
        suffix, ordinal = '', index
        while True:
            suffix = chr(65 + ordinal % 26) + suffix
            ordinal = ordinal // 26 - 1
            if ordinal < 0:
                break
        marker = 'mathbanknumericstart' + suffix + 'mathbanknumericend'
        atoms[marker] = _NumericAtom(start, end, match.group().replace(r'\%', '%'), formula)
        replacements.append((match.start(), match.end(), marker))
    for start, end, marker in reversed(replacements):
        flat = flat[:start] + marker + flat[end:]
    signature = _plain_key(flat).replace('MATHBANKFORMULASLOT', '⟦FORMULA⟧')
    visible_atoms = []

    def restore_atom(match):
        atom = atoms[match.group()]
        visible_atoms.append(atom)
        return '⟦NUMBER:' + atom.literal + '⟧'

    signature = re.sub(r'mathbanknumericstart[A-Z]+mathbanknumericend', restore_atom, signature)
    if sum(atom.formula is not None for atom in visible_atoms) != len(formulas) - len(other_formulas):
        return None  # A layout-removal rule must not hide a numeric source lock.
    return _NumericComparison(signature, tuple(visible_atoms), tuple(other_formulas))
def _image_positions(value: str, formulas: list[_Formula] | tuple[_Formula, ...], *, numeric: bool = False) -> list[tuple[str, str]]:
    """Compare each image's path and its local prose/formula/option position."""
    image_pattern = re.compile(
        r'!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:[ \t]+[^)]*)?\s*\)'
        r'|\\includegraphics(?:\[[^\]]*\])?\{([^{}]+)\}',
    )
    result = []
    for match in image_pattern.finditer(value):
        prefix = value[:match.start()]
        prefix_formulas = [formula for formula in formulas if formula.end <= match.start()]
        comparison = _numeric_comparison(prefix, prefix_formulas) if numeric else None
        position = comparison.signature if comparison else _skeleton(prefix, prefix_formulas)
        result.append((next(group for group in match.groups() if group is not None), position))
    return result
def _bare_math_spelling(value: str) -> str:
    """Only literal Unicode/TeX spellings, never algebra or inferred typography."""
    value = value.translate(str.maketrans({'，': ',', '；': ';', '：': ':', '．': '.',
                                         '（': '(', '）': ')', '∣': '|',
                                         '＋': '+', '－': '-', '＝': '=', '％': '%'}))
    value = ''.join(_BARE_SCRIPTS.get(char, char) for char in value)
    value = re.sub(r'\\([A-Za-z]+)', lambda m: _BARE_MATH_ALIASES.get(m.group(1), m.group()), value)
    value = value.replace(r'\{', '{').replace(r'\}', '}').replace(r'\%', '%')
    # Braces around one script atom do not change that script's extent.
    return re.sub(r'([_^])\{([A-Za-z0-9])\}', r'\1\2', value)
def _real_domain_context(value: str) -> bool:
    """Every R in this question must already denote a written number domain."""
    if re.search(r'向量|矩阵', value):
        return False
    occurrences = list(re.finditer(r'(?<![A-Za-z])R(?![A-Za-z])', value))
    def has_suffix(end: int) -> bool:
        following = value[end:].lstrip()[:1]
        return bool(following) and (
            following in '_^0123456789([（{\'′″‴⁗'
            or unicodedata.category(following).startswith('M')
            or unicodedata.decomposition(following).startswith(('<sub>', '<super>'))
        )
    return bool(occurrences) and all(
        re.search(r'(?:[∈∉]|\\(?:in|notin)\b|(?:定义域|值域)(?:为|是))\s*$', value[:match.start()])
        and not has_suffix(match.end())
        for match in occurrences
    )
def _unwrapped_simple_math(value: str, *, real_domain: bool = False, prefix: str = '') -> str | None:
    for opening, closing in (('$$', '$$'), ('$', '$'), (r'\(', r'\)'), (r'\[', r'\]')):
        if value.startswith(opening) and value.endswith(closing):
            inner = value[len(opening):-len(closing)]
            if real_domain:
                inner = re.sub(r'(\\(?:in|notin)\b\s*|[∈∉]\s*)\\mathbf\s*\{R\}', r'\1 R', inner)
                if re.fullmatch(r'\s*\\mathbf\s*\{R\}\s*', inner) and re.search(r'(?:定义域|值域)(?:为|是)\s*$', prefix):
                    inner = 'R'
            inner = re.sub(r'([_^])\{([A-Za-z0-9])\}', r'\1\2', inner)
            # Raw TeX groups are invisible. Only escaped braces can prove the
            # visible set braces of Word prose (apart from one-atom scripts).
            if re.search(r'(?<!\\)[{}]', inner):
                return None
            inner = _bare_math_spelling(inner)
            inner = re.sub(r'\\(?:fillin|paren)\b', '', inner)
            if re.search(r'[_^](?![A-Za-z0-9])', inner):
                return None
            # Unknown macros, text, font changes, and environments need review.
            if inner.strip() and re.fullmatch(r'[A-Za-z0-9\s,.;:+\-*/=<>!|{}()\[\]_^%≤≥≠∈∉∩∪⊆⊇⊂⊃∀∃∞∅×÷±∓°]+', inner):
                return inner
            return None
    return None
def _delimited_plain_key(value: str) -> str | None:
    """Protect numeric boundaries and every extra math symbol from prose cleanup."""
    value = _strip_choice_answer_blanks(value)
    if 'mathbankdelimited' in value or '$' in value:
        return None
    value = _comparison_layout(value)
    prefix = _NUMBER.match(value)
    if prefix:
        value = value[prefix.end():]
    value = _IMAGE_REFERENCE.sub('', value)
    value = _bare_math_spelling(value)
    value = re.sub(r'(?<![A-Za-z])([A-H])[.．、:：]', lambda m: 'OPTION' + m.group(1), value)
    # Leave known document layout to the established prose normalizer. Unknown
    # naked commands must not turn into ordinary words after slash removal.
    commands = re.findall(r'\\([A-Za-z]+)', value)
    if any(command not in {'begin', 'end', 'item', 'fillin', 'paren', 'noindent'} for command in commands):
        return None
    atoms: dict[str, str] = {}
    def protect(match: re.Match[str]) -> str:
        # Alphabetic IDs cannot be confused with the document's number atoms.
        index, suffix = len(atoms), ''
        while True:
            suffix = chr(65 + index % 26) + suffix
            index = index // 26 - 1
            if index < 0:
                break
        marker = 'mathbankdelimited' + suffix + 'end'
        atoms[marker] = match.group().strip()
        return marker
    def protect_math_atom(match: re.Match[str]) -> str:
        token = match.group().strip()
        # Unicode spaces are matched by the non-ASCII branch. Keep them as
        # separators; indexing an empty stripped token used to abort the task.
        if not token:
            return match.group()
        char = token[0]
        if (char.isdigit() or char in '{},;!、_|^*\'"`.．·•′″‴⁗'
                or unicodedata.category(char)[0] in 'SMN'
                or unicodedata.category(char) == 'Pd'):
            return protect(match)
        return match.group()
    # Structural environment braces are layout; mathematical braces are not.
    value = re.sub(r'\\(?:begin|end)\{(?:choices|enumerate|questions|question|solution|answer)\}', '', value)
    value = re.sub(r'[0-9]+(?:[.．][0-9]+)?|[.．][0-9]+|(?<=[A-Za-z0-9])[ \t]*[.．][ \t]*(?=[A-Za-z0-9])|[{},;!、_|^*\'"`·•′″‴⁗]|[^\x00-\x7f\u3400-\u9fff]',
                   protect_math_atom, value)
    key = _plain_key(value)
    markers = re.compile(r'mathbankdelimited[A-Z]+end')
    return markers.sub(lambda m: '⟦' + atoms[m.group()] + '⟧', key)
def _delimited_prose_layout(value: str, formulas, chosen: dict[int, int]) -> str:
    """Mask only prose commas at two explicit paragraph/formula boundaries."""
    def outside_groups(position: int) -> bool:
        depth = 0
        cursor = 0
        for formula in [*formulas, None]:
            limit = min(position, formula.start) if formula is not None else position
            for char in value[cursor:limit]:
                if char in '([{（［':
                    depth += 1
                elif char in ')]}）］':
                    depth -= 1
                    if depth < 0:
                        return False
            if formula is None or formula.end >= position:
                break
            cursor = formula.end
        return depth == 0
    masks = []
    start = 0
    previous = None
    for formula_index, following in enumerate([*formulas, None]):
        end = following.start if following is not None else len(value)
        prose = value[start:end]
        if following is not None and formula_index in chosen:
            # “满足，$...$” and “满足 $...$”; not a,b, a Chinese math
            # argument, or a separator inside any existing/new formula.
            comma = re.search(r'满足[ \t]*([,，])[ \t]*$', prose)
            if comma and outside_groups(start + comma.start(1)):
                masks.append(start + comma.start(1))
        for comma in re.finditer(r'[,，](?=[ \t]*\n[ \t]*\n\s*(?:则|所以|因此|当|若|由|故|综上))', prose):
            prefix = value[:start + comma.start()].rstrip()
            closing = prefix.endswith((')', ']', '）', '］'))
            if previous is not None and len(prefix) == previous.end:
                inner = _unwrapped_simple_math(previous.formula)
                closing = inner is not None and inner.rstrip().endswith((')', ']'))
            if closing and outside_groups(start + comma.start()):
                masks.append(start + comma.start())
        if following is not None:
            start = following.end
            previous = following
    for index in reversed(masks):
        value = value[:index] + ' ' + value[index + 1:]
    return value
def _delimited_equivalence(source: str, expected: tuple[_Formula, ...], value: str,
                           actual: list[_Formula], *, locate_only: bool = False,
                           context: str | None = None, allow_layout_only: bool = False) -> list[tuple[_Formula, _Formula]] | None:
    """Allow extra delimiters around bare math only with a unique local alignment.

    Existing source formulas stay atomic and keep strict math keys/IDs. The
    additional model formulas may only re-encode the exact visible bare text.
    This comparison never edits source text, source offsets, or extra formulas.
    """
    if len(source) > 50000 or len(value) > 50000 or len(actual) > 500 or len(expected) > 500:
        return None
    # This path only addresses additional delimiters. It must not use formula
    # values to disambiguate existing identical-prose source questions.
    if (len(actual) < len(expected) or len(actual) == len(expected) and not allow_layout_only
            or 'MATHBANKLOCKSLOT' in source or 'MATHBANKLOCKSLOT' in value):
        return None
    keys = [_math_key(formula.formula) for formula in actual]
    real_domain = _real_domain_context(source if context is None else context)
    def projection(text: str, formulas, chosen: dict[int, int]) -> str | None:
        text = _delimited_prose_layout(text, formulas, chosen)
        chunks, cursor = [], 0
        for index, formula in enumerate(formulas):
            chunks.append(text[cursor:formula.start])
            if index in chosen:
                chunks.append('MATHBANKLOCKSLOT' + chr(65 + chosen[index] // 26) + chr(65 + chosen[index] % 26))
            else:
                plain = _unwrapped_simple_math(formula.formula, real_domain=real_domain,
                                               prefix=text[:formula.start])
                if plain is None or formula.lock_id:
                    return None
                if text[:formula.start].rstrip().endswith(('^', '_')) or text[formula.end:].lstrip().startswith(('^', '_')):
                    return None
                # Keep number atoms on either side of a delimiter separate:
                # neither $2$8 nor $2$$8$ proves the original literal 28.
                chunks.append(' ' + plain + ' ')
            cursor = formula.end
        chunks.append(text[cursor:])
        return _delimited_plain_key(''.join(chunks))
    expected_key = projection(source, expected, {index: index for index in range(len(expected))})
    if expected_key is None:
        return None
    paths: list[list[int]] = [[]]
    projection_budget = 10_000_000
    for slot, formula in enumerate(expected):
        # Repeated Word formulas are common. Bound *locally compatible* paths,
        # not all combinations of equal formulas: even seven occurrences of x
        # otherwise exhaust the path limit after one bare x gains delimiters.
        # The prefix ends after a protected slot so it retains its full prose,
        # option and numeric context. Locating still does not use formula values.
        expected_prefix = projection(source[:formula.end], expected[:slot + 1],
                                     {index: index for index in range(slot + 1)})
        if expected_prefix is None:
            return None
        next_paths = []
        key = _math_key(formula.formula)
        for path in paths:
            stop = len(actual) - (len(expected) - slot) + 1
            for index in range(path[-1] + 1 if path else 0, stop):
                if not locate_only and keys[index] != key:
                    continue
                selection = [*path, index]
                projection_budget -= actual[index].end
                if projection_budget < 0:
                    return None
                actual_prefix = projection(value[:actual[index].end], actual[:index + 1],
                                           {chosen: position for position, chosen in enumerate(selection)})
                if actual_prefix == expected_prefix:
                    next_paths.append(selection)
                    if len(next_paths) > 32:
                        return None
        paths = next_paths
        if not paths:
            return None
    matches = []
    for path in paths:
        chosen = {index: slot for slot, index in enumerate(path)}
        if projection(value, actual, chosen) != expected_key:
            continue
        source_images, actual_images = [], []
        for text, formulas, selection, target in ((source, expected, {i: i for i in range(len(expected))}, source_images),
                                                 (value, actual, chosen, actual_images)):
            for image in _IMAGE_REFERENCE.finditer(text):
                before = [f for f in formulas if f.end <= image.start()]
                target.append((next(group for group in image.groups() if group is not None),
                               projection(text[:image.start()], before, {i: slot for i, slot in selection.items() if i < len(before)})))
        if source_images == actual_images:
            matches.append([(formula, actual[index]) for formula, index in zip(expected, path)])
        if len(matches) > 1:
            return None
    return matches[0] if len(matches) == 1 else None

__all__ = [
    '_math_key',
    '_plain_key',
    '_skeleton',
    '_numeric_literal',
    '_numeric_comparison',
    '_image_positions',
    '_bare_math_spelling',
    '_real_domain_context',
    '_unwrapped_simple_math',
    '_delimited_plain_key',
    '_delimited_prose_layout',
    '_delimited_equivalence',
]
