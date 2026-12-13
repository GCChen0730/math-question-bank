"""Paper export facade.

Content cleaning, LaTeX assembly and compilation live in focused modules.
Existing ``mathbank.paper_helper.X`` callers keep their import path.
"""

from .paper_content import *  # noqa: F401,F403
from .paper_content import (  # Reviewed private helpers used by tests/peer modules.
    _CONTENT_SOURCE_TEX_BEGIN, _CONTENT_SOURCE_TEX_END,
    _normalize_display_array_tags, _split_export_image_anchors,
    _with_content_source_pdf_metadata, _with_content_source_tex_notice,
)
from .paper_compile import (
    _MAX_PDF_CACHE_SIZE, _PDF_CACHE, _PDF_CACHE_LOCK, _PDF_VALIDATION_POLICY,
)
from .content_sources import content_sources_notice
from .paper_latex import *  # noqa: F401,F403
from .paper_compile import *  # noqa: F401,F403


def _prepare_paper_export_questions(host, questions_input, db):
    return host.prepare_paper_export_questions(questions_input, db, host.get_active_version_code)
