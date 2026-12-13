"""Central prompt facade.

Prompt families live in small modules and are re-exported here so existing
``mathbank.prompts.X`` callers and monkeypatches keep working.
"""

from .prompts_common import *  # noqa: F401,F403
from .prompts_pdf import *  # noqa: F401,F403
from .prompts_ocr import *  # noqa: F401,F403
from .prompts_classification import *  # noqa: F401,F403
from .prompts_paper import *  # noqa: F401,F403
from .prompts_tikz import *  # noqa: F401,F403
from .prompts_docx import *  # noqa: F401,F403
