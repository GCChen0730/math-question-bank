"""Shared lock tags, regexes and small value objects."""

from __future__ import annotations

from dataclasses import dataclass
import re


_LOCK_TAG = "mathbank-math"


class ContentLockIntegrityError(ValueError):
    """Raised when a splitting response loses or duplicates protected content."""


@dataclass(frozen=True)
class ContentLock:
    lock_id: str
    original: str

_MATH_ENVIRONMENTS = (
    "equation", "equation*", "align", "align*", "gather", "gather*",
    "aligned", "alignedat", "gathered", "split", "multline", "multline*",
    "eqnarray", "eqnarray*", "displaymath", "math", "array", "cases",
    "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix",
    "smallmatrix",
)

@dataclass(frozen=True)
class _Formula:
    start: int
    end: int
    formula: str
    lock_id: str | None = None
    overwritten: bool = False


@dataclass(frozen=True)
class _SourcePart:
    text: str
    number: int | None
    field: str
    formulas: tuple[_Formula, ...]
    owner: int | None = None
    source_start: int = 0
    source_end: int = 0


@dataclass(frozen=True)
class _NumericAtom:
    start: int
    end: int
    literal: str
    formula: _Formula | None = None


@dataclass(frozen=True)
class _NumericComparison:
    signature: str
    numbers: tuple[_NumericAtom, ...]
    formulas: tuple[_Formula, ...]


_REFERENCE = re.compile(
    r'<mathbank-math\b[^>]*>.*?</mathbank-math\s*>'
    r'|\[\[\s*MBM_[A-Za-z0-9_-]+\s*\]\]'
    r'|\bMBM_[A-Za-z0-9_-]+\b', re.DOTALL | re.IGNORECASE,
)
_KNOWLEDGE_REFERENCE = re.compile(
    r'<mathbank-math\b[^>]*>.*?</mathbank-math\s*>'
    r'|\[\[\s*MBM_[A-Za-z0-9_-]+\s*\]\]', re.DOTALL | re.IGNORECASE,
)
_KNOWLEDGE_TAG_OPEN = re.compile(
    r'''<mathbank-math\s+id\s*=\s*(["'])(MBM_[A-Za-z0-9_-]+)\1\s*>''',
    re.IGNORECASE,
)

_NUMBER = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]*)?(?:\\noindent[ \t]*)?'
    r'(?:(?:\\(?:textbf|textit|textrm)[ \t]*\{)|\*\*|__)?[ \t]*(?:【[ \t]*)?'
    r'(?:(?!(?:(?:\\(?:textbf|textit|textrm)[ \t]*\{)|\*\*|__)?[ \t]*\d{1,3}[ \t]*(?:\}|\*\*|__)?[ \t]*[：:])'
    r'(?:题(?:目)?[ \t]*)?(?:(?:\\(?:textbf|textit|textrm)[ \t]*\{)|\*\*|__)?[ \t]*(\d{1,3})'
    r'[ \t]*(?:(?:\}|\*\*|__)[ \t]*)?(?:\\\.(?!\d)|[.．、](?!\d)|[：:])'
    r'|第[ \t]*(\d{1,3})[ \t]*题[：:]?)'
    r'[ \t]*(?:】[ \t]*)?(?:\}|\*\*|__)?[ \t]*',
    re.MULTILINE,
)
_HEADING = re.compile(
    r'^[ \t]*(?:#{1,6}[ \t]*)?'
    r'(?:\\(?:section|subsection)\*?[ \t]*\{|\\textbf[ \t]*\{|\*\*|__)?'
    r'(?:[一二三四五六七八九十]+(?:\*\*|__)?[、．.]|参考答案|答案与解析|试题解析|参考解析)',
    re.MULTILINE,
)
_ANSWER_LABEL = r'【(?:[^【】\n]{0,12})?(?:答案|解析|解答|详解|分析)】'
_ANSWER_START = re.compile(
    r'(?:\n\s*|(?=【))(?:' + _ANSWER_LABEL + r'|(?:参考答案|答案|解答|解)[：:])'
    r'|\\begin\{(?:solution|answer)\}',
)
_SOURCE_ANSWER_TOKEN = re.compile(
    _ANSWER_LABEL + r'|(?:参考答案|答案|解析|详解|分析|解答|解)[：:]'
    r'|\\begin\{(?:solution|answer)\}',
)
_SOURCE_ANSWER_STYLE = re.compile(r'\\(?:textbf|textit|textrm)[ \t]*\{[ \t\r\n]*$')


@dataclass(frozen=True)
class SourceAnswerBoundary:
    """An exact source event, including owned label wrappers and line whitespace."""

    start: int
    end: int
    label_start: int
    label_end: int
    wrappers: tuple[tuple[int, int, int, int], ...] = ()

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

_MATH_RELATION_SPELLINGS = {
    r'\le': r'\leq', '≤': r'\leq',
    r'\ge': r'\geq', '≥': r'\geq',
    r'\ne': r'\neq', '≠': r'\neq',
    r'\lt': '<', r'\gt': '>',
}
_MATH_LITERAL_COMMANDS = {
    r'\verb', r'\Verb', r'\lstinline', r'\mintinline', r'\detokenize',
    r'\url', r'\nolinkurl', r'\path', r'\href',
}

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

__all__ = [
    '_LOCK_TAG',
    'ContentLockIntegrityError',
    'ContentLock',
    '_MATH_ENVIRONMENTS',
    '_Formula',
    '_SourcePart',
    '_NumericAtom',
    '_NumericComparison',
    '_REFERENCE',
    '_KNOWLEDGE_REFERENCE',
    '_KNOWLEDGE_TAG_OPEN',
    '_NUMBER',
    '_HEADING',
    '_ANSWER_LABEL',
    '_ANSWER_START',
    '_SOURCE_ANSWER_TOKEN',
    '_SOURCE_ANSWER_STYLE',
    'SourceAnswerBoundary',
    '_FOOTER_DOT_CONTENT',
    '_FOOTER_DOT',
    '_FOOTER_SUBJECT',
    '_PAGE_FOOTER',
    '_LEADING_SCORE',
    '_NOTICE_HEADING',
    '_QUESTION_SECTION',
    '_MATH_RELATION_SPELLINGS',
    '_MATH_LITERAL_COMMANDS',
    '_NUMERIC_LITERAL',
    '_BARE_MATH_ALIASES',
    '_BARE_SCRIPTS',
    '_IMAGE_REFERENCE',
]
