import os
import atexit
import io
import sys
import uuid
import json
import copy
import hashlib
import time
import re
import signal
import datetime
import threading
from functools import partial, wraps
import tempfile
import shutil
import requests
from contextlib import asynccontextmanager
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
import secrets
from mathbank.storage_access import (
    check_startup_storage, check_directory_access, check_database_write_access,
)

# Catch protected/readonly portable installs before locks, SQLite initialization
# or other domain modules create persistent runtime files. Heartbeats stay light.
IS_TESTING = "pytest" in sys.modules or any("pytest" in arg for arg in sys.argv)
if not IS_TESTING:
    check_startup_storage()

from typing import List, Optional
from PIL import Image
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks, Request, Response, Header, Query
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import and_
from dotenv import load_dotenv
from mathbank.paths import ENV_FILE

# Freeze shared request policies only after the saved local environment is read.
load_dotenv(ENV_FILE)
from mathbank.ai_timeouts import AI_REQUEST_TIMEOUT_SECONDS
from mathbank.processing_timeouts import TIKZ_COMPILE_TIMEOUT_SECONDS
from mathbank.processing_limits import LIMITS, public_processing_limits
from mathbank.settings_api import create_settings_router, get_settings
from mathbank.classification_policy import resolve_classification_policy, public_classification_policy

from mathbank.database import (
    FIGURE_ALIGN_VALUES,
    FIGURE_SIZE_VALUES,
    Question,
    DocumentImportReceipt,
    QuestionCurriculum,
    QuestionKnowledgePoint,
    KnowledgePointCurriculum,
    QuestionSubKnowledge,
    QuestionFingerprint as StoredQuestionFingerprint,
    engine,
    get_db,
    init_db,
    normalize_figure_size,
)
from mathbank.sub_knowledge import detect_curriculum_version, normalize_sub_knowledge
from mathbank import document_pipeline, paper_selection_pipeline, question_write
from mathbank import question_assets, question_duplicate_service
from mathbank import knowledge_api
from mathbank import questions_api
from mathbank import library_transfer_api
from mathbank import latex_diagnostics
from mathbank import paper_helper
from mathbank import startup
from mathbank import document_pipeline
from mathbank import metadata_config
from mathbank import system_service
from mathbank import ocr_service
from mathbank import tikz_compile
from mathbank.fillin import normalize_fillin_macro  # noqa: F401  (兼容内部工具与 host.* 晚绑定)
def extract_title_from_latex(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    return _dp.extract_title_from_latex(*args, **kwargs)


def find_source_page_by_overlap(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    return _dp.find_source_page_by_overlap_impl(*args, **kwargs)


def ocr_pdf_page_image(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    _dp.ocr_via_provider = ocr_via_provider
    _dp.os = os
    _dp.resolve_ocr_provider = resolve_ocr_provider
    return _dp.ocr_pdf_page_image(*args, **kwargs)


from mathbank.document_pipeline import parse_page_range  # noqa: F401  (re-export: 兼容 monkeypatch main.X / host.X)
def parse_paper_text_internal(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    _dp.PAPER_SPLIT_TIMEOUT_SECONDS = PAPER_SPLIT_TIMEOUT_SECONDS
    _dp.apply_model_thinking_policy = apply_model_thinking_policy
    _dp.bind_ai_knowledge_catalog = bind_ai_knowledge_catalog
    _dp.build_pdf_parse_system_prompt = build_pdf_parse_system_prompt
    _dp.copy = copy
    _dp.get_current_curriculum = get_current_curriculum
    _dp.load_ai_knowledge_catalog = load_ai_knowledge_catalog
    _dp.normalize_question_math_markdown = normalize_question_math_markdown
    _dp.os = os
    _dp.parse_paper_completion = parse_paper_completion
    _dp.post_chat_completion = post_chat_completion
    _dp.request_pdf_paper_completion = request_pdf_paper_completion
    _dp.resolve_text_provider = resolve_text_provider
    return _dp.parse_paper_text_internal(*args, **kwargs)


def post_process_pdf_parsed_questions(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    _dp.TMP_UPLOAD_DIR = TMP_UPLOAD_DIR
    _dp.UPLOAD_DIR_REL = UPLOAD_DIR_REL
    _dp.annotate_ai_knowledge_points = annotate_ai_knowledge_points
    _dp.embedded_question_assets = embedded_question_assets
    _dp.load_ai_knowledge_catalog = load_ai_knowledge_catalog
    _dp.normalize_fillin_macro = normalize_fillin_macro
    _dp.normalize_source_fillin = normalize_source_fillin
    return _dp.post_process_pdf_parsed_questions(*args, **kwargs)


def process_ocr_illustrations(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    _dp.normalize_table_math_wrappers = normalize_table_math_wrappers
    return _dp.process_ocr_illustrations(*args, **kwargs)


def validate_import_knowledge(*args, **kwargs):
    # 兼容层：main 命名空间仍是测试 monkeypatch 的集成面；
    # 转发前把补丁面名称同步进实现模块，保证裸名引用看到当前值。
    from mathbank import document_pipeline as _dp
    _dp.normalize_import_classifications = normalize_import_classifications
    return _dp.validate_import_knowledge_impl(*args, **kwargs)


from mathbank.question_reads import find_association_candidates, question_summary_load_options
from mathbank.question_delete_api import create_question_delete_router
from mathbank.question_queries import QuestionReadSnapshot, page_questions
from mathbank.agent_api import create_agent_router
from mathbank.paper_api import PaperExportValidationError, create_paper_router, prepare_paper_export_questions
from mathbank.paper_layout import paper_layout_head
from mathbank.knowledge_points import (
    apply_knowledge_point_filters,
    create_local_point,
    list_catalog,
    normalize_question_points,
    replace_question_points,
)
from mathbank.ai_knowledge_points import (
    annotate_ai_knowledge_points, load_ai_knowledge_catalog, bind_ai_knowledge_catalog,
)
from mathbank.ai_classification import (
    CLASSIFICATION_TIMEOUT_SECONDS, build_classification_user_message, parse_classification_response,
)
from mathbank.question_references import (
    reference_payloads,
    sync_question_references,
    sync_question_source_labels,
)
from mathbank.question_duplicates import (
    QuestionDuplicateInput,
    build_question_fingerprint,
)
from mathbank.import_review import (
    make_source_review_advisory, prepare_word_extraction_reviews, finalize_word_extraction_reviews,
)
from mathbank.question_duplicate_service import (
    batch_local_matches,
    exact_duplicate_ids,
    find_indexed_candidates,
    fingerprint_for_question,
    index_status as duplicate_index_status,
    rebuild_all_missing_fingerprints,
    select_answer_images,
    select_visible_question_images,
    tikz_signatures as build_tikz_signatures,
    upsert_question_fingerprint,
    visible_image_signatures as build_visible_image_signatures,
)
from mathbank.export_preflight import ExportPreflightError, preflight_paper_export, read_export_preflight
from mathbank.paper_helper import build_latex_document, build_answer_sheet_latex, compile_tex_to_pdf, create_tex_zip_package, create_full_bundle_zip_package, collect_referenced_images, build_restricted_tex_environment
from mathbank.word_export_helper import build_word_document, create_word_bundle_zip
from mathbank.runtime_components import (
    PANDOC_INSTALL_MANAGER,
    pandoc_status,
)
from mathbank.sync_helper import export_database_to_files
from mathbank.background_export import DatabaseExportQueue
from mathbank.backup import (
    acquire_runtime_lock, backup_asset_warnings, create_full_backup, create_full_backup_if_due,
)
from mathbank.library_transfer import (
    MAX_ARCHIVE_BYTES as MAX_LIBRARY_ARCHIVE_BYTES,
    MAX_QUESTIONS as MAX_LIBRARY_QUESTIONS,
    export_library_zip,
    import_library_zip,
    prepare_library_import,
    preview_library_questions,
    select_library_question_ids,
)
from mathbank.library_transfer_tasks import (
    LibraryTransferTasks, RepeatLibraryImport, SynchronousImportInProgress, TransferTaskConflict, TransferTaskError,
    TransferTaskQueueFull, log_transfer_error, normalize_transfer_task_id,
    transfer_error,
)
from mathbank.library_transfer_upload import create_library_transfer_upload_router
from mathbank.health import readiness_report
from mathbank.task_manager import (
    TaskCancelled,
    TaskManager,
    TaskQueueFull,
)
from mathbank.docx_helper import extract_docx_markdown
from mathbank.content_locks import lock_visible_math, reconcile_visible_math
from mathbank.source_metadata import prepare_word_source_metadata, source_metadata_diagnostics, normalize_source_fillin
from mathbank.source_metadata_request import request_word_source_metadata, SourceMetadataNoFallbackError
from mathbank.document_task_store import DocumentTaskStore, DurableDocumentTasks
from mathbank.formula_notices import separate_formula_notices
from mathbank.paper_parse import (
    PAPER_SPLIT_TIMEOUT_SECONDS, PAPER_SPLIT_CACHE_MAX_CHARACTERS,
    parse_paper_completion, finalize_source_answers, request_pdf_paper_completion,
)
from mathbank.math_markdown import normalize_question_math_markdown, normalize_table_math_wrappers
from mathbank.fraction_style import normalize_fraction_style
from mathbank.tex_helper import (
    MAX_TEX_BYTES,
    decode_and_prepare_tex,
    prepare_tex_source,
    tex_asset_basename,
    tex_asset_references_match,
)
from mathbank.markdown_helper import (
    MAX_MARKDOWN_BYTES,
    decode_and_prepare_markdown,
    prepare_markdown_source,
    markdown_image_references,
    map_markdown_question_images,
    prepare_markdown_question_for_storage,
)
from mathbank.latex_diagnostics import (
    build_local_latex_diagnostic,
    merge_ai_latex_diagnostic,
)
from mathbank.ai_json import parse_ai_json
from mathbank.import_classification import (
    normalize_import_classifications,
    summarize_import_classifications,
)
from mathbank.document_projects import DocumentProjectStore, DocumentProjectError, ProjectConflict
from mathbank.document_project_service import (
    DocumentProjectService, project_question_ids, project_task_guard, project_dispatch_guard,
)
from mathbank.document_project_pipeline import parse_project_pdf
from mathbank.document_project_import import (
    project_import_guard, prepare_project_import, record_project_import,
)
from mathbank.ai_http import (
    post_chat_completion,
)
from mathbank.ai_providers import (
    MultimodalProviderConfig,
    apply_model_thinking_policy,
    apply_structured_output_policy,
    resolve_draw_provider,
    resolve_ocr_fallbacks,
    resolve_ocr_provider,
    resolve_text_provider,
)
from mathbank.curriculums import (
    build_default_metadata,
    build_curriculum_routing_index,
    get_curriculum_preset,
    load_curriculum,
    route_curriculum_location,
)
from mathbank.prompts import (
    COMMON_OCR_PROMPT,
    PDF_ORIGINAL_COMMON_OCR_PROMPT,
    PDF_VISUAL_FIDELITY_RULE,
    ILLUSTRATION_BOX_PROMPT,
    SINGLE_OCR_STRUCTURED_INSTRUCTIONS,
    build_single_ocr_vision_prompt,
    build_ai_solve_prompts,
    build_classification_system_prompt,
    build_import_parse_system_prompt,
    build_latex_error_explanation_prompts,
    build_paper_selection_prompts,
    build_pdf_parse_system_prompt,
    build_tikz_correction_prompt,
    build_tikz_draw_prompt,
)
from mathbank.ocr_illustrations import (
    MAX_OCR_RESPONSE_CHARS,
    materialize_ocr_illustrations,
    parse_single_ocr_response,
)
from mathbank.ocr_figure_review import review_single_ocr_figures, review_tikz_previews
from mathbank.question_types import (
    detect_structured_question_form,
    normalize_ai_question_form,
)
import shutil
from mathbank.pdf_inspector_helper import (
    is_pdf_inspector_available,
    get_pdf_inspector_version,
    inspect_and_extract_pdf,
    merge_pdf_page_texts,
)
from mathbank.pdf_figures import (
    PDF_STRATEGIES,
    apply_pdf_layout_reviews,
    refresh_pdf_review_items,
    enrich_pdf_with_figures,
    isolate_shared_pdf_figures,
)
from mathbank.pdf_layout import inspect_pdf_page
from mathbank.document_requests import DOCUMENT_AI_TIMEOUT_SECONDS
from mathbank.pdf_vision_request import PDFVisionResponseError, completion_content, request_pdf_vision, collected_usage
from mathbank.tikz_geometry import TikzGeometryError, render_geometry_reply
from mathbank.tikz_circle_review import (
    add_anchor_probes, circumcircles, review_compiled_circles, wants_circle_review,
)
from mathbank.tikz_label_layout import LabelReview, TikzPreview, review_compiled_labels
from mathbank.paths import (
    DATABASE_PATH,
    DATA_BACKUP_DIR,
    DOCUMENT_TASKS_DIR,
    DOCUMENT_PROJECTS_DIR,
    ENV_FILE,
    PROJECT_ROOT,
    STATIC_CSS_DIR,
    STATIC_DIR,
    STATIC_JS_DIR,
    SYSTEM_GENERATED_DIR,
    TEST_UPLOADS_DIR,
    UPLOADS_DIR,
)
from mathbank.asset_security import (
    AssetSecurityError,
    InvalidImageError,
    MAX_OCR_IMAGE_BYTES,
    MAX_PDF_BYTES,
    MAX_SINGLE_IMAGE_BYTES,
    UploadTooLargeError,
    harden_private_path,
    normalize_answer_tikz_assets,
    normalize_content_tikz_assets,
    normalize_optional_upload_asset_reference,
    normalize_raster_image,
    normalize_upload_asset_reference,
    normalize_upload_asset_references,
    read_stream_limited,
    resolve_upload_asset,
    write_private_text_atomic,
)
from mathbank.asset_lifecycle import (
    ASSET_LIFECYCLE_LOCK,
    AssetLifecycleError,
    RetainedUploadStaticFiles,
    quarantine_asset,
    register_asset_store,
    serialize_asset_lifecycle,
)
from mathbank.paths import RETAINED_UPLOADS_DIR
from mathbank.question_assets import (
    embedded_question_assets,
    markdown_literal_ranges,
    rewrite_image_layout_paths,
    rewrite_question_asset_paths,
    rewrite_structured_asset_paths,
    structured_question_assets,
)

# Local environment was loaded before importing business request policies.
harden_private_path(ENV_FILE)

# The Windows launcher injects an unguessable UUID hex value and binds its
# health/shutdown checks to the exact child it created.  Reject arbitrary
# environment text because this value is also embedded into the local HTML.
_ENV_LAUNCH_ID = os.environ.get("MATHBANK_LAUNCH_ID", "").strip().lower()
SERVER_INSTANCE_ID = (
    _ENV_LAUNCH_ID
    if re.fullmatch(r"[0-9a-f]{32}", _ENV_LAUNCH_ID)
    else uuid.uuid4().hex
)
_SHUTDOWN_SCHEDULED = threading.Event()
_SHUTDOWN_SCHEDULE_LOCK = threading.Lock()
_METADATA_SAVE_LOCK = threading.Lock()

# Hold an OS-backed project lock before the first database access.  The restore
# CLI takes the same lock, so a manually started uvicorn process is protected
# even when no launcher PID file exists.  Unit tests use isolated databases and
# exercise the lock helper directly instead of holding the production lock.
_RUNTIME_LOCK = None if IS_TESTING else acquire_runtime_lock()
if _RUNTIME_LOCK is not None:
    atexit.register(_RUNTIME_LOCK.close)

# Initialize DB
init_db()


def _report_database_export_error(exc: Exception, operation: str) -> None:
    print(
        f"[Database Export] Post-commit export failed for {operation} "
        f"(type={type(exc).__name__}); the next write can retry."
    )


DATABASE_EXPORT_QUEUE = DatabaseExportQueue(
    lambda: export_database_to_files(), on_error=_report_database_export_error
)


def schedule_database_export(background_tasks: BackgroundTasks, *, operation: str) -> None:
    return startup.schedule_database_export(sys.modules[__name__], background_tasks, operation=operation)


def schedule_question_fingerprint_retry(background_tasks: BackgroundTasks, *, question_id: int, operation: str) -> None:
    return startup.schedule_question_fingerprint_retry(sys.modules[__name__], background_tasks, question_id=question_id, operation=operation)


def print_startup_diagnostics():
    return system_service.print_startup_diagnostics(sys.modules[__name__])


print_startup_diagnostics()


def print_optional_tool_diagnostics():
    return system_service.print_optional_tool_diagnostics(sys.modules[__name__])

def heal_database_curriculum_names():
    return metadata_config.heal_database_curriculum_names(sys.modules[__name__])

UPLOAD_DIR_REL = "static/test_uploads" if IS_TESTING else "static/uploads"
UPLOAD_DIR = str(TEST_UPLOADS_DIR if IS_TESTING else UPLOADS_DIR)
register_asset_store(UPLOAD_DIR, RETAINED_UPLOADS_DIR / ("test" if IS_TESTING else "uploads"))

def load_or_create_local_token() -> str:
    return system_service.load_or_create_local_token(sys.modules[__name__])

LOCAL_TOKEN = load_or_create_local_token()


@asynccontextmanager
async def app_lifespan(_app: FastAPI):
    """在模块完整导入后再启动低优先级维护任务。"""

    if IS_TESTING:
        yield
        return

    from mathbank.tiered_storage import get_storage
    tiered_storage = get_storage()
    if tiered_storage:
        def storage_busy():
            # Snapshot references without acquiring the task/lifecycle locks in
            # reverse order. Historical interrupted records have no live future.
            from mathbank.tiered_storage import document_workers_busy
            return document_workers_busy(DOCUMENT_TASKS._records)
        tiered_storage.start(busy=storage_busy)

    if (SYSTEM_GENERATED_DIR / "library_transfer_tasks").is_dir():
        # Recover durable receipts before accepting requests, without replaying
        # any previously queued or potentially committed import.
        _library_transfer_tasks()
    DOCUMENT_TASKS.start_maintenance(interval_seconds=60.0)
    project_service = _document_project_service()
    if project_service:
        project_service.migrate_tasks(copy.deepcopy(get_current_curriculum()))
        _DOCUMENT_PROJECT_STOP.clear()
        threading.Thread(target=_maintain_document_projects, name="mathbank-project-cleanup", daemon=True).start()
    threading.Thread(
        target=start_startup_cleanup,
        name="mathbank-post-startup-maintenance",
        daemon=True,
    ).start()
    try:
        yield
    finally:
        if tiered_storage:
            import asyncio
            await asyncio.to_thread(tiered_storage.close)
        _DOCUMENT_PROJECT_STOP.set()
        if _LIBRARY_TRANSFER_TASKS is not None:
            import asyncio

            # Accepted append operations drain before the service exits. A
            # forceful external interruption is recovered without replay.
            await asyncio.to_thread(_LIBRARY_TRANSFER_TASKS.close)
        if DATABASE_EXPORT_QUEUE.started:
            import asyncio

            await asyncio.to_thread(DATABASE_EXPORT_QUEUE.close)
        DOCUMENT_TASKS.shutdown(wait=False)


app = FastAPI(title="本地化数学题库管理系统 API", lifespan=app_lifespan)

# ----------------- 域路由注册（组件化） -----------------
from mathbank import library_transfer_api
library_transfer_api.bind_host(sys.modules[__name__])
app.include_router(library_transfer_api.router)
from mathbank import paper_export_api
paper_export_api.bind_host(sys.modules[__name__])
app.include_router(paper_export_api.router)
from mathbank import static_pages_api
static_pages_api.bind_host(sys.modules[__name__])
app.include_router(static_pages_api.router)
from mathbank import system_api
system_api.bind_host(sys.modules[__name__])
app.include_router(system_api.router)

# ----------------- 域路由注册（组件化） -----------------
from mathbank import ai_tools_api
ai_tools_api.bind_host(sys.modules[__name__])
app.include_router(ai_tools_api.router)
from mathbank import tasks_api
tasks_api.bind_host(sys.modules[__name__])
app.include_router(tasks_api.router)
from mathbank import upload_api
upload_api.bind_host(sys.modules[__name__])
app.include_router(upload_api.router)
# ----------------- 域路由注册（组件化） -----------------
knowledge_api.bind_host(sys.modules[__name__])
app.include_router(knowledge_api.router)
questions_api.bind_host(sys.modules[__name__])
app.include_router(questions_api.router)

from mathbank.tiered_storage import StorageActivityMiddleware
app.add_middleware(StorageActivityMiddleware)


external_storage_status = system_api.external_storage_status  # 兼容 main.external_storage_status 直调与 monkeypatch

# Enable CORS for local development (restrict allowed origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1",
        "http://localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------- Heartbeat & Security Middleware -----------------
LAST_ACTIVE_TIME = time.time()

@app.middleware("http")
async def security_and_heartbeat_middleware(request: Request, call_next):
    global LAST_ACTIVE_TIME
    LAST_ACTIVE_TIME = time.time()
    
    # Verify local security token for modifying operations
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.url.path != "/api/heartbeat":
            token = request.headers.get("X-Local-Token")
            if not token or not secrets.compare_digest(token, LOCAL_TOKEN):
                print(f"[Security Alert] Blocked {request.method} {request.url.path} - invalid local token")
                return JSONResponse(
                    status_code=403,
                    content={"status": "error", "message": "Forbidden: Invalid or missing local token."}
                )
                
    response = await call_next(request)
    return response

api_heartbeat = system_api.api_heartbeat  # 兼容 main.api_heartbeat 直调与 monkeypatch

def watchdog_loop():
    return startup.watchdog_loop(sys.modules[__name__])

# 启动看门狗后台守护线程 (daemon=True 确保主线程消亡时其也随之释放)
# threading.Thread(target=watchdog_loop, daemon=True).start()

# ----------------- 启动自愈：后台静默清理孤儿临时图片 -----------------
@serialize_asset_lifecycle
def clean_orphaned_images():
    return startup.clean_orphaned_images(sys.modules[__name__])

def recalibrate_usage_counts():
    return startup.recalibrate_usage_counts(sys.modules[__name__])

def start_startup_cleanup():
    return startup.start_startup_cleanup(sys.modules[__name__])


# Ensure directories exist
os.makedirs(UPLOAD_DIR, exist_ok=True)
TMP_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "tmp")
os.makedirs(TMP_UPLOAD_DIR, exist_ok=True)

# Bounded document task manager shared by PDF and Word imports.
PDF_CLOUD_ONLY = True
DOCUMENT_TASK_STORE = None if IS_TESTING else DocumentTaskStore(DOCUMENT_TASKS_DIR)
DOCUMENT_PROJECTS = None if IS_TESTING else DocumentProjectStore(DOCUMENT_PROJECTS_DIR)


def _document_project_service():
    return document_pipeline._document_project_service(sys.modules[__name__])


def _sync_document_project(task_id, snapshot):
    return document_pipeline._sync_document_project(sys.modules[__name__], task_id, snapshot)


DOCUMENT_TASKS = DurableDocumentTasks(
    store=DOCUMENT_TASK_STORE,
    on_snapshot=_sync_document_project,
    transient_document_types={"pdf"} if PDF_CLOUD_ONLY else (),
    max_workers=LIMITS.document_workers,
    max_queue=LIMITS.document_queue,
    terminal_ttl_seconds=3600,
    temp_asset_cleanup=lambda paths: _delete_task_temp_assets(paths),
    record_cleanup=lambda task_id: DOCUMENT_TASK_INPUTS.pop(task_id, None),
)
DOCUMENT_TASK_INPUTS = {}
_DOCUMENT_PROJECT_STOP = threading.Event()


def _document_request_id(value):
    return document_pipeline._document_request_id(sys.modules[__name__], value)


def _document_curriculum_sha256():
    return document_pipeline._document_curriculum_sha256(sys.modules[__name__])


def _register_document_input(task_id, content, document_type, filename, **options):
    return document_pipeline._register_document_input(sys.modules[__name__], task_id, content, document_type, filename, **options)


def _document_status(task_id, task):
    return document_pipeline._document_status(sys.modules[__name__], task_id, task)
from mathbank.pdf_ocr_capacity import PdfOcrCapacity, configured_pdf_ocr_concurrency
PDF_OCR_CAPACITY = PdfOcrCapacity(configured_pdf_ocr_concurrency())
# Auxiliary OCR/verification retains its four-request lane, sharing the same
# process total with the wider first-pass PDF page lane.
PDF_OCR_SEMAPHORE = PDF_OCR_CAPACITY.auxiliary
MAX_PDF_TASK_PAGES = LIMITS.pdf_pages
PDF_SPLIT_RETRY_MAX_BYTES = 4 * 1024 * 1024

def get_seq_mapping(db: Session, question_ids=None):
    return question_write.get_seq_mapping(sys.modules[__name__], db, question_ids)

# ----------------- Static Files & Index -----------------


healthz = system_api.healthz  # 兼容 main.healthz 直调与 monkeypatch

read_index = static_pages_api.read_index  # 兼容 main.read_index 直调与 monkeypatch

read_favicon = static_pages_api.read_favicon  # 兼容 main.read_favicon 直调与 monkeypatch

read_favicon_svg = static_pages_api.read_favicon_svg  # 兼容 main.read_favicon_svg 直调与 monkeypatch

read_apple_touch_icon = static_pages_api.read_apple_touch_icon  # 兼容 main.read_apple_touch_icon 直调与 monkeypatch

format_fraction_style = upload_api.format_fraction_style  # 兼容 main.format_fraction_style 直调与 monkeypatch


# ----------------- Upload API -----------------

upload_image = upload_api.upload_image  # 兼容 main.upload_image 直调与 monkeypatch

# ----------------- OCR API -----------------

def auto_crop_image(image):
    return ocr_service.auto_crop_image(sys.modules[__name__], image)


def ocr_via_provider(image_path: str, provider: MultimodalProviderConfig, include_illustration_box: bool=False, *, pdf_page: bool=False, single_question_layout: bool=False, check_cancelled=lambda: None, report_attempt=lambda _event: None, page_index: int=None, on_response=None) -> str:
    return ocr_service.ocr_via_provider(sys.modules[__name__], image_path, provider, include_illustration_box, pdf_page=pdf_page, single_question_layout=single_question_layout, check_cancelled=check_cancelled, report_attempt=report_attempt, page_index=page_index, on_response=on_response)


def extract_tikz_source(ai_message: str) -> str:
    return tikz_compile.extract_tikz_source(sys.modules[__name__], ai_message)


def request_tikz_completion(provider, content_payload, *, timeout: int=AI_REQUEST_TIMEOUT_SECONDS, geometry_context: tuple[str, str] | None=None, geometry_reference: bool=False) -> str:
    return tikz_compile.request_tikz_completion(sys.modules[__name__], provider, content_payload, timeout=timeout, geometry_context=geometry_context, geometry_reference=geometry_reference)


def draw_tikz_via_high_model(image_path: Optional[str], prefer_draw: str, latex_content: Optional[str]=None, *, instruction: str='', existing_tikz: str='', require_image_support: bool=False) -> Optional[str]:
    return tikz_compile.draw_tikz_via_high_model(sys.modules[__name__], image_path, prefer_draw, latex_content, instruction=instruction, existing_tikz=existing_tikz, require_image_support=require_image_support)


ocr_formula = upload_api.ocr_formula  # 兼容 main.ocr_formula 直调与 monkeypatch

# ----------------- DeepSeek AI Solve API -----------------

ai_solve = ai_tools_api.ai_solve  # 兼容 main.ai_solve 直调与 monkeypatch

# ----------------- Save ENV Settings from UI -----------------

app.include_router(create_settings_router(get_env_file=lambda: ENV_FILE))

# ----------------- Version & Update Check API -----------------

def parse_version_tuple(v_str: str):
    return system_service.parse_version_tuple(sys.modules[__name__], v_str)

get_version_info = system_api.get_version_info  # 兼容 main.get_version_info 直调与 monkeypatch

check_version_update = system_api.check_version_update  # 兼容 main.check_version_update 直调与 monkeypatch

# ----------------- TikZ Render & AI Correction API -----------------

def compile_tikz_to_png(tikz_code: str, *, context='', circle_review=None, label_review=None) -> str:
    return tikz_compile.compile_tikz_to_png(sys.modules[__name__], tikz_code, context=context, circle_review=circle_review, label_review=label_review)

def compile_tikz_with_label_review(code, *, context='', adjust=False, circle_review=None):
    return tikz_compile.compile_tikz_with_label_review(sys.modules[__name__], code, context=context, adjust=adjust, circle_review=circle_review)


render_tikz_endpoint = ai_tools_api.render_tikz_endpoint  # 兼容 main.render_tikz_endpoint 直调与 monkeypatch

correct_tikz_endpoint = ai_tools_api.correct_tikz_endpoint  # 兼容 main.correct_tikz_endpoint 直调与 monkeypatch

draw_tikz_workbench_endpoint = ai_tools_api.draw_tikz_workbench_endpoint  # 兼容 main.draw_tikz_workbench_endpoint 直调与 monkeypatch


draw_tikz_from_image_endpoint = ai_tools_api.draw_tikz_from_image_endpoint  # 兼容 main.draw_tikz_from_image_endpoint 直调与 monkeypatch

# ----------------- Questions Management API -----------------

def curriculum_filter_expression(compulsory=None, chapter=None, knowledge=None, *, include_sub_knowledge=False, version_code=None):
    return metadata_config.curriculum_filter_expression(sys.modules[__name__], compulsory, chapter, knowledge, include_sub_knowledge=include_sub_knowledge, version_code=version_code)


def apply_curriculum_filters(query, compulsory=None, chapter=None, knowledge=None, *, include_sub_knowledge=False, sub_knowledge=None, sub_knowledge_mode='any', version_code=None):
    return metadata_config.apply_curriculum_filters(sys.modules[__name__], query, compulsory, chapter, knowledge, include_sub_knowledge=include_sub_knowledge, sub_knowledge=sub_knowledge, sub_knowledge_mode=sub_knowledge_mode, version_code=version_code)


def require_expected_curriculum_version(expected_version_code):
    return metadata_config.require_expected_curriculum_version(sys.modules[__name__], expected_version_code)


def serialize_curriculum_write(function):
    return metadata_config.serialize_curriculum_write(sys.modules[__name__], function)


knowledge_point_catalog = knowledge_api.knowledge_point_catalog  # 兼容 main.knowledge_point_catalog 直调与 monkeypatch


create_knowledge_point = knowledge_api.create_knowledge_point  # 兼容 main.create_knowledge_point 直调与 monkeypatch


preview_library_transfer = library_transfer_api.preview_library_transfer  # 兼容 main.preview_library_transfer 直调与 monkeypatch


select_library_transfer_ids = library_transfer_api.select_library_transfer_ids  # 兼容 main.select_library_transfer_ids 直调与 monkeypatch


export_library_transfer = library_transfer_api.export_library_transfer  # 兼容 main.export_library_transfer 直调与 monkeypatch


_LIBRARY_TRANSFER_TASKS = None
_LIBRARY_TRANSFER_TASKS_LOCK = threading.Lock()
_LIBRARY_TRANSFER_UPLOAD_ROUTER = create_library_transfer_upload_router(
    lambda: SYSTEM_GENERATED_DIR / "library_transfer_uploads",
)


def _sharing_backup():
    return library_transfer_api._sharing_backup(sys.modules[__name__])


def _sharing_post_commit_export():
    return library_transfer_api._sharing_post_commit_export(sys.modules[__name__])


def _check_library_import_storage(prepared):
    return library_transfer_api._check_library_import_storage(sys.modules[__name__], prepared)


def _run_library_import_task(directory, progress, *, confirm_repeat_sha256=None):
    return library_transfer_api._run_library_import_task(sys.modules[__name__], directory, progress, confirm_repeat_sha256=confirm_repeat_sha256)


def _run_library_export_task(directory, payload, progress):
    return library_transfer_api._run_library_export_task(sys.modules[__name__], directory, payload, progress)


def _lookup_library_import(archive_sha256):
    return library_transfer_api._lookup_library_import(sys.modules[__name__], archive_sha256)


def _library_transfer_tasks():
    return library_transfer_api._library_transfer_tasks(sys.modules[__name__])


def _receive_library_archive(file, archive):
    return library_transfer_api._receive_library_archive(sys.modules[__name__], file, archive)


def _transfer_task_http_error(exc):
    return library_transfer_api._transfer_task_http_error(sys.modules[__name__], exc)


def _library_import_conflict_response(exc):
    return library_transfer_api._library_import_conflict_response(sys.modules[__name__], exc)


@_LIBRARY_TRANSFER_UPLOAD_ROUTER.post("/api/library-transfer/tasks/import")
def start_library_import_task(file: UploadFile=File(...), client_request_id: str=Form(...), confirm_repeat_sha256: Optional[str]=Form(None)):
    return library_transfer_api.start_library_import_task(sys.modules[__name__], file, client_request_id, confirm_repeat_sha256)


confirm_library_import_task = library_transfer_api.confirm_library_import_task  # 兼容 main.confirm_library_import_task 直调与 monkeypatch


cancel_library_import_confirmation = library_transfer_api.cancel_library_import_confirmation  # 兼容 main.cancel_library_import_confirmation 直调与 monkeypatch


start_library_export_task = library_transfer_api.start_library_export_task  # 兼容 main.start_library_export_task 直调与 monkeypatch


get_library_transfer_task = library_transfer_api.get_library_transfer_task  # 兼容 main.get_library_transfer_task 直调与 monkeypatch


download_library_transfer_task = library_transfer_api.download_library_transfer_task  # 兼容 main.download_library_transfer_task 直调与 monkeypatch


@_LIBRARY_TRANSFER_UPLOAD_ROUTER.post("/api/library-transfer/import")
def import_library_transfer(background_tasks: BackgroundTasks, file: UploadFile=File(...), confirm_repeat_sha256: Optional[str]=Form(None), db: Session=Depends(get_db)):
    return library_transfer_api.import_library_transfer(sys.modules[__name__], background_tasks, file, confirm_repeat_sha256, db)


app.include_router(_LIBRARY_TRANSFER_UPLOAD_ROUTER)

app.include_router(create_agent_router(
    database_path=lambda: DATABASE_PATH,
    uploads_dir=lambda: UPLOAD_DIR,
    metadata_path=lambda: Path(METADATA_FILE),
    active_version_code=lambda: get_active_version_code(),
))


list_questions = questions_api.list_questions  # 兼容 main.list_questions 直调与 monkeypatch

def _duplicate_payload_list(value, *, field_name: str, max_items: int=50):
    return question_duplicate_service._duplicate_payload_list(sys.modules[__name__], value, field_name=field_name, max_items=max_items)


def _duplicate_input_from_payload(item: dict) -> QuestionDuplicateInput:
    return question_duplicate_service._duplicate_input_from_payload(sys.modules[__name__], item)


def _prompt_visible_image_paths(question: Question) -> list[str]:
    return question_duplicate_service._prompt_visible_image_paths(sys.modules[__name__], question)


check_question_duplicates = questions_api.check_question_duplicates  # 兼容 main.check_question_duplicates 直调与 monkeypatch


list_association_candidates = questions_api.list_association_candidates  # 兼容 main.list_association_candidates 直调与 monkeypatch


get_question = questions_api.get_question  # 兼容 main.get_question 直调与 monkeypatch



def committed_question_response(db: Session, db_question: Question, question_id: int, *, operation: str) -> dict:
    return question_write.committed_question_response(sys.modules[__name__], db, db_question, question_id, operation=operation)


def prepare_question_assets(content: str, answer_markdown: str, image_paths: str, content_tikz_assets: Optional[str], tikz_reference_image_path: str, answer_tikz_assets: str, tikz_code: str='', *, review: str='', promotion_log: list[tuple[Path, Path]], path_map: dict[str, str] | None=None) -> tuple[str, str, list[str], str, str, list[dict[str, str]], list[dict[str, str]]]:
    return question_write.prepare_question_assets(sys.modules[__name__], content, answer_markdown, image_paths, content_tikz_assets, tikz_reference_image_path, answer_tikz_assets, tikz_code, review=review, promotion_log=promotion_log, path_map=path_map)


def build_prepared_question_fingerprint(*, content: str, answer_markdown: str, question_type: str, image_paths: list[str], content_tikz_assets: list[dict[str, str]], answer_tikz_assets: list[dict[str, str]], tikz_code: str, tikz_reference_image_path: str, review: str=''):
    return question_write.build_prepared_question_fingerprint(sys.modules[__name__], content=content, answer_markdown=answer_markdown, question_type=question_type, image_paths=image_paths, content_tikz_assets=content_tikz_assets, answer_tikz_assets=answer_tikz_assets, tikz_code=tikz_code, tikz_reference_image_path=tikz_reference_image_path, review=review)


def duplicate_review_required_response(db: Session, *, fingerprint, question_ids: list[int], message: str, code: str='duplicate_review_required'):
    return question_write.duplicate_review_required_response(sys.modules[__name__], db, fingerprint=fingerprint, question_ids=question_ids, message=message, code=code)


create_question = questions_api.create_question  # 兼容 main.create_question 直调与 monkeypatch

update_question = questions_api.update_question  # 兼容 main.update_question 直调与 monkeypatch

update_question_figure_align = questions_api.update_question_figure_align  # 兼容 main.update_question_figure_align 直调与 monkeypatch


update_question_figure_layout = questions_api.update_question_figure_layout  # 兼容 main.update_question_figure_layout 直调与 monkeypatch

get_associated_questions = questions_api.get_associated_questions  # 兼容 main.get_associated_questions 直调与 monkeypatch

associate_questions_endpoint = questions_api.associate_questions_endpoint  # 兼容 main.associate_questions_endpoint 直调与 monkeypatch

remove_association = questions_api.remove_association  # 兼容 main.remove_association 直调与 monkeypatch

app.include_router(create_question_delete_router(
    get_question_types=lambda: METADATA_CACHE.get("question_types", []),
    delete_unreferenced_assets=lambda db, paths: delete_unreferenced_question_assets(db, paths),
    schedule_database_export=schedule_database_export,
))

# ----------------- Category Hierarchy Autocomplete API -----------------

# Backward-compatible names; authoritative data lives in JSON resources.
RENJIAO_A_CURRICULUM = load_curriculum("A")
RENJIAO_B_CURRICULUM = load_curriculum("B")
SUJIAO_CURRICULUM = load_curriculum("S")
HUJIAO_CURRICULUM = load_curriculum("H")

METADATA_FILE = str(DATA_BACKUP_DIR / ("custom_metadata_test.json" if IS_TESTING else "custom_metadata.json"))
METADATA_CACHE = {}

def get_current_curriculum():
    return metadata_config.get_current_curriculum(sys.modules[__name__])

def load_or_init_metadata():
    return metadata_config.load_or_init_metadata(sys.modules[__name__])

# Load metadata on startup
load_or_init_metadata()

def get_active_version_code() -> str:
    return metadata_config.get_active_version_code(sys.modules[__name__])

get_metadata_config = knowledge_api.get_metadata_config  # 兼容 main.get_metadata_config 直调与 monkeypatch


get_sub_knowledge_config = knowledge_api.get_sub_knowledge_config  # 兼容 main.get_sub_knowledge_config 直调与 monkeypatch

get_curriculum_preset_config = knowledge_api.get_curriculum_preset_config  # 兼容 main.get_curriculum_preset_config 直调与 monkeypatch

def route_chapter(comp: str, chap: str, know: str, target: str, *, target_curriculum=None, routing_index=None, point_codes=()) -> tuple[str, str, str]:
    return metadata_config.route_chapter(sys.modules[__name__], comp, chap, know, target, target_curriculum=target_curriculum, routing_index=routing_index, point_codes=point_codes)

save_metadata_config = knowledge_api.save_metadata_config  # 兼容 main.save_metadata_config 直调与 monkeypatch


def _save_metadata_config(payload: dict, background_tasks: BackgroundTasks, db: Session):
    return metadata_config._save_metadata_config(sys.modules[__name__], payload, background_tasks, db)

# ----------------- DB Statistics API -----------------

get_db_stats = system_api.get_db_stats  # 兼容 main.get_db_stats 直调与 monkeypatch

list_categories = system_api.list_categories  # 兼容 main.list_categories 直调与 monkeypatch

# ----------------- AI Auto-Classification API -----------------

ai_classify = ai_tools_api.ai_classify  # 兼容 main.ai_classify 直调与 monkeypatch

# ----------------- LaTeX Batch Paper Import APIs -----------------

upload_tex_source = upload_api.upload_tex_source  # 兼容 main.upload_tex_source 直调与 monkeypatch


upload_markdown_source = upload_api.upload_markdown_source  # 兼容 main.upload_markdown_source 直调与 monkeypatch


upload_batch_images = upload_api.upload_batch_images  # 兼容 main.upload_batch_images 直调与 monkeypatch






ai_parse_paper = ai_tools_api.ai_parse_paper  # 兼容 main.ai_parse_paper 直调与 monkeypatch

get_sources = system_api.get_sources  # 兼容 main.get_sources 直调与 monkeypatch

shutdown_server = system_api.shutdown_server  # 兼容 main.shutdown_server 直调与 monkeypatch


# ----------------- Storage Promotion Engine -----------------

@serialize_asset_lifecycle
def rollback_question_asset_promotions(promotions: list[tuple[Path, Path]]) -> None:
    return question_assets.rollback_question_asset_promotions(sys.modules[__name__], promotions)


def _referenced_question_assets(db: Session) -> set[Path]:
    return question_assets._referenced_question_assets(sys.modules[__name__], db)


@serialize_asset_lifecycle
def delete_unreferenced_question_assets(db: Session, references) -> int:
    return question_assets.delete_unreferenced_question_assets(sys.modules[__name__], db, references)


@serialize_asset_lifecycle
def promote_question_temp_assets(content: str, answer_markdown: str, image_paths_list: list, *, promotion_log: list[tuple[Path, Path]] | None=None, path_map: dict[str, str] | None=None) -> tuple:
    return question_assets.promote_question_temp_assets(sys.modules[__name__], content, answer_markdown, image_paths_list, promotion_log=promotion_log, path_map=path_map)


manual_crop_pdf = ai_tools_api.manual_crop_pdf  # 兼容 main.manual_crop_pdf 直调与 monkeypatch


def _manual_crop_pdf_impl(payload, project_id=None):
    return document_pipeline._manual_crop_pdf_impl(sys.modules[__name__], payload, project_id)




# ----------------- PDF Import & AI Parsing Backend Logic -----------------






paper_reference_exams = paper_export_api.paper_reference_exams  # 兼容 main.paper_reference_exams 直调与 monkeypatch


ai_select_paper = paper_export_api.ai_select_paper  # 兼容 main.ai_select_paper 直调与 monkeypatch




def _can_resume_cloud_pdf_partial(task_id, task):
    return document_pipeline._can_resume_cloud_pdf_partial(sys.modules[__name__], task_id, task)


def _restart_cloud_pdf_partial(task_id):
    return document_pipeline._restart_cloud_pdf_partial(sys.modules[__name__], task_id)


def _can_retry_pdf_split(task_id, task):
    return document_pipeline._can_retry_pdf_split(sys.modules[__name__], task_id, task)


def _pdf_split_asset_hashes(urls, *, check_cancelled):
    return document_pipeline._pdf_split_asset_hashes(sys.modules[__name__], urls, check_cancelled=check_cancelled)


def run_pdf_parsing_task(
    task_id: str,
    file_bytes: bytes,
    filename: str,
    generate_answers: bool = False,
    page_range: str = None,
    pdf_strategy: str = "native_preferred",
    pdf_verify_suspicions: bool = True,
    resume_state=None,
    split_retry=None,
    mineru_source=None,
    mineru_figures_only=False,
    whole_page_ocr_dpi=150,
    pdf_mineru_figures="system",
    pdf_ocr_engine="existing",
    pdf_parse_model="",
):
    return document_pipeline.run_pdf_parsing_task(
        sys.modules[__name__],
        task_id=task_id,
        file_bytes=file_bytes,
        filename=filename,
        generate_answers=generate_answers,
        page_range=page_range,
        pdf_strategy=pdf_strategy,
        pdf_verify_suspicions=pdf_verify_suspicions,
        resume_state=resume_state,
        split_retry=split_retry,
        mineru_source=mineru_source,
        mineru_figures_only=mineru_figures_only,
        whole_page_ocr_dpi=whole_page_ocr_dpi,
        pdf_mineru_figures=pdf_mineru_figures,
        pdf_ocr_engine=pdf_ocr_engine,
        pdf_parse_model=pdf_parse_model,
    )




# ----------------- PDF Upload & Task Routing Endpoints -----------------

def _queue_document_upload(content, filename, document_type, client_request_id, options, function, call_args):
    return document_pipeline._queue_document_upload(sys.modules[__name__], content, filename, document_type, client_request_id, options, function, call_args)


PDF_MINERU_FIGURE_MODES = frozenset({"system", "mineru", "existing"})
PDF_OCR_ENGINES = frozenset({"existing", "mineru"})
PDF_OPTIONAL_SETTINGS = frozenset({"whole_page_ocr_dpi", "pdf_mineru_figures", "pdf_ocr_engine", "pdf_parse_model"})


def _valid_pdf_split_model(value):
    return document_pipeline._valid_pdf_split_model(sys.modules[__name__], value)


upload_pdf_task = tasks_api.upload_pdf_task  # 兼容 main.upload_pdf_task 直调与 monkeypatch


@serialize_asset_lifecycle
def _delete_task_temp_assets(paths: list) -> int:
    return document_pipeline._delete_task_temp_assets(sys.modules[__name__], paths)


def run_docx_parsing_task(
    task_id: str,
    file_bytes: bytes,
    filename: str,
    generate_answers: bool = False,
    docx_verify_suspicions: bool = True,
    resume_state: dict | None = None,
):
    return document_pipeline.run_docx_parsing_task(
        sys.modules[__name__],
        task_id=task_id,
        file_bytes=file_bytes,
        filename=filename,
        generate_answers=generate_answers,
        docx_verify_suspicions=docx_verify_suspicions,
        resume_state=resume_state,
    )


upload_docx_task = tasks_api.upload_docx_task  # 兼容 main.upload_docx_task 直调与 monkeypatch


get_document_task_by_request = tasks_api.get_document_task_by_request  # 兼容 main.get_document_task_by_request 直调与 monkeypatch


cancel_document_task_by_request = tasks_api.cancel_document_task_by_request  # 兼容 main.cancel_document_task_by_request 直调与 monkeypatch


resume_document_task = tasks_api.resume_document_task  # 兼容 main.resume_document_task 直调与 monkeypatch



def _restore_document_project_asset(url):
    return document_pipeline._restore_document_project_asset(sys.modules[__name__], url)


@project_dispatch_guard(lambda: DOCUMENT_TASKS, lambda: DOCUMENT_PROJECTS)
def _dispatch_document_project(project_id, analyze=False):
    return document_pipeline._dispatch_document_project(sys.modules[__name__], project_id, analyze)


@serialize_asset_lifecycle
def _release_document_project_assets(urls):
    return document_pipeline._release_document_project_assets(sys.modules[__name__], urls)


def _maintain_document_projects():
    return document_pipeline._maintain_document_projects(sys.modules[__name__])


from mathbank.document_project_api import register_document_project_routes
register_document_project_routes(app,get_service=_document_project_service,
    dispatch_project=_dispatch_document_project,release_assets=_release_document_project_assets)


def _read_document_source(task_id, task):
    return document_pipeline._read_document_source(sys.modules[__name__], task_id, task)


download_document_source = tasks_api.download_document_source  # 兼容 main.download_document_source 直调与 monkeypatch


get_pdf_task_status = tasks_api.get_pdf_task_status  # 兼容 main.get_pdf_task_status 直调与 monkeypatch


retain_document_task = tasks_api.retain_document_task  # 兼容 main.retain_document_task 直调与 monkeypatch


cancel_pdf_task = tasks_api.cancel_pdf_task  # 兼容 main.cancel_pdf_task 直调与 monkeypatch


clear_temp_crops = ai_tools_api.clear_temp_crops  # 兼容 main.clear_temp_crops 直调与 monkeypatch


# ----------------- Paper Generation API Endpoints -----------------

app.include_router(create_paper_router(
    get_active_version_code=get_active_version_code,
    schedule_database_export=schedule_database_export,
))


def _prepare_paper_export_questions(questions_input, db: Session) -> list[dict]:
    return paper_helper._prepare_paper_export_questions(sys.modules[__name__], questions_input, db)


get_paper_export_preflight = paper_export_api.get_paper_export_preflight  # 兼容 main.get_paper_export_preflight 直调与 monkeypatch


export_paper_tex = paper_export_api.export_paper_tex  # 兼容 main.export_paper_tex 直调与 monkeypatch

export_paper_bundle = paper_export_api.export_paper_bundle  # 兼容 main.export_paper_bundle 直调与 monkeypatch

def explain_latex_compile_error(log_text: str, tex_content: str) -> dict:
    return latex_diagnostics.explain_latex_compile_error(sys.modules[__name__], log_text, tex_content)


export_paper_pdf = paper_export_api.export_paper_pdf  # 兼容 main.export_paper_pdf 直调与 monkeypatch


get_pandoc_runtime_status = system_api.get_pandoc_runtime_status  # 兼容 main.get_pandoc_runtime_status 直调与 monkeypatch


install_pandoc_runtime = system_api.install_pandoc_runtime  # 兼容 main.install_pandoc_runtime 直调与 monkeypatch


get_pandoc_install_status = system_api.get_pandoc_install_status  # 兼容 main.get_pandoc_install_status 直调与 monkeypatch


export_paper_word = paper_export_api.export_paper_word  # 兼容 main.export_paper_word 直调与 monkeypatch

# ----------------- Mount Static Folder last to allow API override -----------------
app.mount("/static", RetainedUploadStaticFiles(
    directory=str(STATIC_DIR), uploads_dir=UPLOAD_DIR, url_prefix=UPLOAD_DIR_REL,
), name="static")
