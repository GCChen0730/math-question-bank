"""Content-lock facade.

Math locking, source parsing and semantic reconciliation live in focused
modules. Existing ``mathbank.content_locks.X`` imports keep working.
"""

from .content_lock_common import *  # noqa: F401,F403
from .content_lock_math import *  # noqa: F401,F403
from .content_lock_source import *  # noqa: F401,F403
from .content_lock_keys import *  # noqa: F401,F403
from .content_lock_compare import *  # noqa: F401,F403
from .content_lock_compare import (
    _answer_table_comparison_layout, _comparable_answer, _source_parts,
    reconcile_visible_math,
)
from mathbank.question_assets import markdown_literal_ranges  # noqa: F401
