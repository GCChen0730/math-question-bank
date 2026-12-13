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


def schedule_database_export(
    background_tasks: BackgroundTasks, *, operation: str
) -> None:
    """Best-effort export scheduling after a database transaction commits."""

    def run_export_safely() -> None:
        try:
            if IS_TESTING:
                # Isolated API tests finish their export before disposing the
                # request's in-memory database; production uses one worker.
                export_database_to_files()
            else:
                DATABASE_EXPORT_QUEUE.request(operation=operation)
        except Exception as exc:
            print(
                f"[Database Export] Post-commit export failed for {operation} "
                f"(type={type(exc).__name__}); the next write/startup export can retry."
            )

    try:
        background_tasks.add_task(run_export_safely)
    except Exception as exc:
        print(
            f"[Database Export] Post-commit scheduling failed for {operation} "
            f"(type={type(exc).__name__}); the next write/startup export can retry."
        )


def schedule_question_fingerprint_retry(
    background_tasks: BackgroundTasks,
    *,
    question_id: int,
    operation: str,
) -> None:
    def retry_safely() -> None:
        from mathbank.database import SessionLocal

        retry_db = SessionLocal()
        try:
            question = retry_db.query(Question).filter(Question.id == question_id).first()
            if question is None:
                return
            fingerprint = fingerprint_for_question(
                question,
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            )
            upsert_question_fingerprint(retry_db, question, fingerprint)
            retry_db.commit()
        except Exception as exc:
            retry_db.rollback()
            print(
                f"[Duplicate Index] Post-commit retry failed for {operation} "
                f"(question_id={question_id}, type={type(exc).__name__}); "
                "startup backfill will retry."
            )
        finally:
            retry_db.close()

    try:
        background_tasks.add_task(retry_safely)
    except Exception as exc:
        print(
            f"[Duplicate Index] Retry scheduling failed for {operation} "
            f"(question_id={question_id}, type={type(exc).__name__}); "
            "startup backfill will retry."
        )


def print_startup_diagnostics():
    """打印不扫描 PATH、不阻塞就绪的基础启动诊断。"""
    is_venv = sys.prefix != sys.base_prefix
    env_type = f"虚拟环境 ({os.path.basename(sys.prefix)})" if is_venv else "全局/系统环境"
    pdf_insp_ok = is_pdf_inspector_available()

    print("=" * 64, flush=True)
    print("      本地数学题库教研系统 (MathBank) 启动自检与诊断面板", flush=True)
    print("=" * 64, flush=True)
    print(f"  • Python 运行环境   : {sys.version.split()[0]} [{env_type}]", flush=True)
    print(f"  • Python 可执行路径 : {sys.executable}", flush=True)
    if is_venv:
        print(f"  • 虚拟环境根目录   : {sys.prefix}", flush=True)
    print(f"  • PDF Inspector 引擎: {'🚀 已就绪 (原生矢量试卷毫秒级直提)' if pdf_insp_ok else '⚠️ 未安装 (已自动平滑降级至 VLM 多模态 OCR)'}", flush=True)
    print("  • 可选排版工具   : 服务就绪后后台检测", flush=True)
    print(f"  • SQLite 本地数据库 : {DATABASE_PATH}", flush=True)
    print(f"  • 项目静态与根路径 : {PROJECT_ROOT}", flush=True)
    print("=" * 64, flush=True)


print_startup_diagnostics()


def print_optional_tool_diagnostics():
    """服务就绪后再扫描可选工具，避免慢 PATH 阻断启动。"""

    latex_engine = shutil.which("xelatex") or shutil.which("pdflatex")
    pandoc_path = os.getenv("MATHBANK_PANDOC_PATH", "").strip() or shutil.which("pandoc")
    try:
        import pymupdf  # noqa: F401

        pymupdf_status = "ready"
    except ImportError:
        pymupdf_status = "missing"
    print(
        "[Optional Tools] "
        f"latex={latex_engine or 'missing'}, "
        f"pandoc={pandoc_path or 'missing'}, "
        f"pymupdf={pymupdf_status}",
        flush=True,
    )

def heal_database_curriculum_names():
    """Normalize proven book aliases without deleting stored knowledge labels.

    Historical imports may use chapter-level or custom labels, and a mirror can
    belong to another textbook version.  Absence from the current preset is not
    evidence that a stored label is invalid.  Startup must preserve those values;
    classification changes belong to an explicit user edit or reviewed migration.
    """
    from mathbank.database import SessionLocal
    db = SessionLocal()
    try:
        mappings = {
            "选择性必修一": "选修一",
            "选择性必修二": "选修二",
            "选择性必修三": "选修三",
            "必修第一册": "必修一",
            "必修第二册": "必修二",
            "必修第三册": "必修三",
            "必修第四册": "必修四",
        }
        updated_questions = 0
        for old, new in mappings.items():
            res = db.query(Question).filter(Question.category_compulsory == old).update(
                {Question.category_compulsory: new}, synchronize_session=False
            )
            updated_questions += res
            
        updated_mappings = 0
        for old, new in mappings.items():
            res = db.query(QuestionCurriculum).filter(QuestionCurriculum.compulsory == old).update(
                {QuestionCurriculum.compulsory: new}, synchronize_session=False
            )
            updated_mappings += res

        if updated_questions > 0 or updated_mappings > 0:
            db.commit()
            print(f"[Self-Healing DB] Migrated book aliases for {updated_questions} questions and {updated_mappings} mappings; preserved all knowledge labels.")
    except Exception as e:
        db.rollback()
        print(f"[Self-Healing DB Error] Failed to run database book names migration: {e}")
    finally:
        db.close()

UPLOAD_DIR_REL = "static/test_uploads" if IS_TESTING else "static/uploads"
UPLOAD_DIR = str(TEST_UPLOADS_DIR if IS_TESTING else UPLOADS_DIR)
register_asset_store(UPLOAD_DIR, RETAINED_UPLOADS_DIR / ("test" if IS_TESTING else "uploads"))

def load_or_create_local_token() -> str:
    token_dir = str(SYSTEM_GENERATED_DIR)
    os.makedirs(token_dir, exist_ok=True)
    harden_private_path(token_dir, directory=True)
    token_file = os.path.join(token_dir, "local_token")
    if os.path.exists(token_file):
        try:
            harden_private_path(token_file)
            with open(token_file, "r", encoding="utf-8") as f:
                token = f.read().strip()
                if token and len(token) >= 16:
                    return token
        except Exception as e:
            print(f"[Security] Failed to read persistent token: {e}")
            
    # Generate new token
    token = secrets.token_hex(16)
    try:
        write_private_text_atomic(token_file, token)
    except Exception as e:
        print(f"[Security] Failed to write persistent token: {e}")
    return token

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
from mathbank.tiered_storage import StorageActivityMiddleware
app.add_middleware(StorageActivityMiddleware)


@app.get("/api/storage/status")
def external_storage_status():
    from mathbank.tiered_storage import storage_status
    return storage_status()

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

@app.post("/api/heartbeat")
def api_heartbeat():
    global LAST_ACTIVE_TIME
    LAST_ACTIVE_TIME = time.time()
    return {"status": "success", "timestamp": LAST_ACTIVE_TIME}

def watchdog_loop():
    global LAST_ACTIVE_TIME
    # 1小时闲置超时 (3600秒)
    TIMEOUT_LIMIT = 3600
    while True:
        time.sleep(15) # 每 15 秒轻量巡检一次
        elapsed = time.time() - LAST_ACTIVE_TIME
        if elapsed > TIMEOUT_LIMIT:
            print(f"[Watchdog] 检测到网页已关闭且超过 1 小时无任何动作 (已静默 {int(elapsed)} 秒)，正在自动安全关闭题库程序...")
            # 进程内触发 SIGINT，让 uvicorn 执行正常 lifespan 关闭。
            signal.raise_signal(signal.SIGINT)
            break

# 启动看门狗后台守护线程 (daemon=True 确保主线程消亡时其也随之释放)
# threading.Thread(target=watchdog_loop, daemon=True).start()

# ----------------- 启动自愈：后台静默清理孤儿临时图片 -----------------
@serialize_asset_lifecycle
def clean_orphaned_images():
    """Retain unregistered images recoverably; old browser drafts remain usable."""
    try:
        from mathbank.database import SessionLocal, Question
        db = SessionLocal()
        try:
            referenced_images = _referenced_question_assets(db)
            # A seven-day project owns its page/figure caches independently of
            # formal questions and the runtime task's shorter TTL.
            if DOCUMENT_PROJECTS:
                for url in DOCUMENT_PROJECTS.referenced_assets():
                    referenced_images.add(resolve_upload_asset(url, uploads_dir=UPLOAD_DIR,
                        url_prefix=UPLOAD_DIR_REL, require_file=False))
                        
            # 2. 遍历本地图片目录及 tmp 子目录
            upload_dir = UPLOAD_DIR
            if not os.path.exists(upload_dir):
                return
                
            cleaned_count = 0
            now = time.time()
            one_hour_seconds = 3600
            
            # 清理 static/uploads/ 根目录下未引用的孤儿图片
            for filename in os.listdir(upload_dir):
                full_path = os.path.join(upload_dir, filename)
                if os.path.isfile(full_path) and not filename.startswith("."):
                    if Path(full_path).resolve() not in referenced_images:
                        try:
                            mtime = os.path.getmtime(full_path)
                            if now - mtime > one_hour_seconds:
                                cleaned_count += int(quarantine_asset(
                                    f"/{UPLOAD_DIR_REL}/{filename}", uploads_dir=UPLOAD_DIR,
                                    url_prefix=UPLOAD_DIR_REL, reason="startup-unregistered",
                                ))
                        except Exception:
                            pass

            # 清理 static/uploads/tmp/ 子目录下残留的所有旧拆卷/OCR临时切片图
            tmp_dir = os.path.join(upload_dir, "tmp")
            if os.path.exists(tmp_dir):
                for filename in os.listdir(tmp_dir):
                    full_path = os.path.join(tmp_dir, filename)
                    if os.path.isfile(full_path) and not filename.startswith("."):
                        if Path(full_path).resolve() not in referenced_images:
                            try:
                                mtime = os.path.getmtime(full_path)
                                if now - mtime > 600:  # 超过 10 分钟未被使用的 tmp 切片立即清理
                                    cleaned_count += int(quarantine_asset(
                                        f"/{UPLOAD_DIR_REL}/tmp/{filename}", uploads_dir=UPLOAD_DIR,
                                        url_prefix=UPLOAD_DIR_REL, reason="startup-temporary",
                                    ))
                            except Exception:
                                pass
                        
            if cleaned_count > 0:
                print(f"[Storage Retention] 已将 {cleaned_count} 个暂未登记图片移入可恢复保留区；原地址访问时自动恢复，未永久删除。")
        finally:
            db.close()
    except Exception as e:
        print(f"[Storage Cleanup Error] 执行静默图片净化时发生异常: {str(e)}")

def recalibrate_usage_counts():
    """自动校准全库题目的引用频次 usage_count，修正由于历史删除试卷遗留的计数差异"""
    try:
        from mathbank.database import SessionLocal, Question, PaperQuestion
        from sqlalchemy import func
        db = SessionLocal()
        try:
            actual_ref = db.query(func.count(PaperQuestion.id)).filter(
                PaperQuestion.question_id == Question.id
            ).correlate(Question).scalar_subquery()
            # One SQL statement sees current paper references and never loads
            # question text or the implicitly eager knowledge-point evidence.
            changed = db.query(Question).filter(
                func.coalesce(Question.usage_count, 0) != actual_ref
            ).update({Question.usage_count: actual_ref}, synchronize_session=False)
            if changed:
                db.commit()
        finally:
            db.close()
    except Exception as e:
        print(f"[Usage Calibration Error] {e}")

def start_startup_cleanup():
    # Lifespan 已确保模块完整导入；再让出短暂时间给首屏请求。
    time.sleep(2.5)
    try:
        backup_path = create_full_backup_if_due()
        if backup_path:
            print(f"[Backup] 已创建并验证每日完整备份: {backup_path.name}")
    except Exception as exc:
        print(f"[Backup Error] 每日完整备份失败: {type(exc).__name__}: {exc}")
        print_optional_tool_diagnostics()
        return
    heal_database_curriculum_names()
    clean_orphaned_images()
    recalibrate_usage_counts()
    try:
        from mathbank.database import SessionLocal

        fingerprint_result = rebuild_all_missing_fingerprints(
            SessionLocal,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
            batch_size=250,
        )
        if fingerprint_result.get("backfilled"):
            print(
                "[Duplicate Index] Backfill complete: "
                f"{fingerprint_result['indexed']}/{fingerprint_result['total']}"
            )
    except Exception as exc:
        print(
            "[Duplicate Index] Background backfill failed "
            f"(type={type(exc).__name__}); duplicate checks will report partial coverage."
        )
    print_optional_tool_diagnostics()


# Ensure directories exist
os.makedirs(UPLOAD_DIR, exist_ok=True)
TMP_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "tmp")
os.makedirs(TMP_UPLOAD_DIR, exist_ok=True)

# Bounded document task manager shared by PDF and Word imports.
PDF_CLOUD_ONLY = True
DOCUMENT_TASK_STORE = None if IS_TESTING else DocumentTaskStore(DOCUMENT_TASKS_DIR)
DOCUMENT_PROJECTS = None if IS_TESTING else DocumentProjectStore(DOCUMENT_PROJECTS_DIR)


def _document_project_service():
    if PDF_CLOUD_ONLY or DOCUMENT_PROJECTS is None:
        return None
    return DocumentProjectService(DOCUMENT_PROJECTS, DOCUMENT_TASKS,
        source_reader=lambda task_id, task: _read_document_source(task_id, task),
        asset_resolver=lambda url: resolve_upload_asset(url, uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL, require_file=False))


def _sync_document_project(task_id, snapshot):
    service = _document_project_service()
    if service:
        service.sync(task_id, snapshot)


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
    value = str(value or "").strip()
    if value and not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", value):
        raise HTTPException(status_code=400, detail="文档请求标识格式无效。")
    return value


def _document_curriculum_sha256():
    # Directory order determines classification priority, so its order is part
    # of this stable serialization rather than sorting the textbook keys away.
    return hashlib.sha256(json.dumps(get_current_curriculum(), ensure_ascii=False,
        separators=(",", ":")).encode("utf-8")).hexdigest()


def _register_document_input(task_id, content, document_type, filename, **options):
    from mathbank.tiered_storage import get_storage
    storage = get_storage()
    if storage:
        storage.save_received(content, filename, document_type)
    persistent = DOCUMENT_TASK_STORE is not None and not (PDF_CLOUD_ONLY and document_type == "pdf")
    source = (DOCUMENT_TASK_STORE.source(task_id, content) if persistent else
              {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)})
    if not persistent:
        DOCUMENT_TASK_INPUTS[task_id] = content
    return {**source, "document_type": document_type, "filename": filename, "options": options,
            "curriculum_sha256": _document_curriculum_sha256()}


def _document_status(task_id, task):
    result = {key: value for key, value in task.items()
              if key not in {"pdf_resume_state", "pdf_split_resume_state", "docx_resume_state", "document_input", "retained_at"}}
    result["task_id"] = task_id
    project_id = task.get("project_id")
    if project_id and DOCUMENT_PROJECTS and not PDF_CLOUD_ONLY:
        try:
            metadata = DOCUMENT_PROJECTS.get(project_id)
            result.update(project_id=project_id, project_revision=metadata["revision"],
                expires_at=metadata["expires_at"], retention_days=7)
            revision_receipt = _document_project_service().validated_initial_revision_receipt(project_id)
            if revision_receipt is not None:
                result["project_revision_receipt"] = revision_receipt
            if result.get("data"):
                result["data"] = _document_project_service().question_ids(project_id, result["data"])
        except DocumentProjectError:
            result["project_warning"] = "本地工程暂不可用，已有任务结果仍保留。"
    source_matches = (task.get("diagnostics") or {}).get("source_matches", [])
    occurrences = {}
    for index, question in enumerate(result.get("data") or []):
        scopes = sorted((str(row.get("field", "")), row["source_start"], row["source_end"])
                        for row in source_matches if row.get("question_index") == index
                        and type(row.get("source_start")) is int and type(row.get("source_end")) is int)
        identity = json.dumps(scopes or [question.get("content", ""), question.get("answer_markdown", "")], ensure_ascii=False)
        digest = hashlib.sha256(identity.encode()).hexdigest()
        occurrence = occurrences.get(digest, 0)
        occurrences[digest] = occurrence + 1
        question["import_item_id"] = question.get("project_card_id") or f"{task_id}:{digest}:{occurrence}"
    result["source_available"] = bool(task.get("document_input")) and (
        DOCUMENT_TASK_STORE.has_source(task_id) if DOCUMENT_TASK_STORE and not (
            PDF_CLOUD_ONLY and task.get("document_type") == "pdf") else task_id in DOCUMENT_TASK_INPUTS)
    pdf_partial_resume = _can_resume_cloud_pdf_partial(task_id, task)
    pdf_split_resume = _can_retry_pdf_split(task_id, task)
    result["can_resume"] = result["source_available"] and (
        pdf_partial_resume or pdf_split_resume or (task.get("status") in {"error", "interrupted"}
        and not (PDF_CLOUD_ONLY and task.get("document_type") == "pdf")))
    if result["can_resume"] and pdf_split_resume:
        result["resume_action"] = "retry_split"
    if result["can_resume"]:
        result["recovery_message"] = "已保留文档及成功阶段，可继续处理；不会重新识别已完成页面。"
    return result
from mathbank.pdf_ocr_capacity import PdfOcrCapacity, configured_pdf_ocr_concurrency
PDF_OCR_CAPACITY = PdfOcrCapacity(configured_pdf_ocr_concurrency())
# Auxiliary OCR/verification retains its four-request lane, sharing the same
# process total with the wider first-pass PDF page lane.
PDF_OCR_SEMAPHORE = PDF_OCR_CAPACITY.auxiliary
MAX_PDF_TASK_PAGES = LIMITS.pdf_pages
PDF_SPLIT_RETRY_MAX_BYTES = 4 * 1024 * 1024

def get_seq_mapping(db: Session, question_ids=None):
    from mathbank.question_ordering import sequence_mapping
    return sequence_mapping(db, question_ids)

# ----------------- Static Files & Index -----------------


@app.get("/healthz", include_in_schema=False)
def healthz():
    from mathbank.paths import project_instance_id

    report = readiness_report(engine)
    report["server_instance_id"] = SERVER_INSTANCE_ID
    report["project_instance_id"] = project_instance_id()
    report["pdf_inspector_version"] = get_pdf_inspector_version()
    return JSONResponse(report, status_code=200 if report["ready"] else 503)

@app.get("/")
def read_index():
    from mathbank.ui_settings import community_qa_enabled, render_qa_visibility

    index_path = str(STATIC_DIR / "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        qa_enabled = community_qa_enabled()
        html_content = render_qa_visibility(html_content, enabled=qa_enabled)
        
        # Inject dynamic cache-busting version parameter based on file mtime
        js_files = [
            "api.js", "editor.js", "ocr.js", "import.js", "document-import-session.js", "document-import-queue.js",
            "paper.js", "dashboard.js", "workspace.js", "qa-data.js", "qa.js",
        ]
        for js in js_files:
            js_path = str(STATIC_JS_DIR / js)
            mtime = int(os.path.getmtime(js_path)) if os.path.exists(js_path) else 0
            # Replace template version parameter
            html_content = html_content.replace(f"/static/js/{js}?v=1.0.1", f"/static/js/{js}?v={mtime}")
            # Also handle plain scripts references if they exist
            html_content = html_content.replace(f'src="/static/js/{js}"', f'src="/static/js/{js}?v={mtime}"')
            
        # Inject dynamic cache-busting version parameter for app.css and favicon assets
        css_path = str(STATIC_CSS_DIR / "app.css")
        css_mtime = int(os.path.getmtime(css_path)) if os.path.exists(css_path) else 0
        html_content = html_content.replace('/static/css/app.css', f'/static/css/app.css?v={css_mtime}')

        fav_path = str(STATIC_DIR / "favicon.png")
        fav_mtime = int(os.path.getmtime(fav_path)) if os.path.exists(fav_path) else 0
        html_content = html_content.replace('/static/favicon.png', f'/static/favicon.png?v={fav_mtime}')
            
        # Inject the token and server_instance_id directly into index.html to bypass any cookie blocking policies
        token_script = f'<script>window.__localToken = "{LOCAL_TOKEN}"; window.__serverInstanceId = "{SERVER_INSTANCE_ID}"; window.__qaEnabled = {json.dumps(qa_enabled)}; window.__pdfCloudOnly = {json.dumps(PDF_CLOUD_ONLY)}; window.__processingLimits = {json.dumps(public_processing_limits())};</script>'
        html_content = html_content.replace('<head>', f'<head>\n    {token_script}\n    {paper_layout_head()}')
        html_content = html_content.replace('</body>', '<script src="/static/js/storage-status.js"></script></body>')
            
        res = HTMLResponse(content=html_content)
        res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        res.headers["Pragma"] = "no-cache"
        res.headers["Expires"] = "0"
        
        res.set_cookie(
            key="local_token",
            value=LOCAL_TOKEN,
            httponly=False,  # JavaScript must be able to read this cookie to send it back via headers
            samesite="lax",
            secure=False
        )
        return res
    return JSONResponse(
        content={"status": "error", "message": "static/index.html not found. Please create it."},
        status_code=404
    )

@app.get("/favicon.ico", include_in_schema=False)
def read_favicon():
    favicon_path = str(STATIC_DIR / "favicon.ico")
    if os.path.exists(favicon_path):
        res = FileResponse(favicon_path, media_type="image/x-icon")
        res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        res.headers["Pragma"] = "no-cache"
        res.headers["Expires"] = "0"
        return res
    favicon_png_path = str(STATIC_DIR / "favicon.png")
    if os.path.exists(favicon_png_path):
        res = FileResponse(favicon_png_path, media_type="image/png")
        res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        res.headers["Pragma"] = "no-cache"
        res.headers["Expires"] = "0"
        return res
    return JSONResponse(
        content={"status": "error", "message": "favicon not found."},
        status_code=404
    )

@app.get("/favicon.svg", include_in_schema=False)
def read_favicon_svg():
    svg_path = str(STATIC_DIR / "favicon.svg")
    if os.path.exists(svg_path):
        res = FileResponse(svg_path, media_type="image/svg+xml")
        res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        res.headers["Pragma"] = "no-cache"
        res.headers["Expires"] = "0"
        return res
    return JSONResponse(
        content={"status": "error", "message": "favicon.svg not found."},
        status_code=404
    )

@app.get("/apple-touch-icon.png", include_in_schema=False)
@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
def read_apple_touch_icon():
    for name in ["apple-touch-icon.png", "favicon.png"]:
        icon_path = str(STATIC_DIR / name)
        if os.path.exists(icon_path):
            res = FileResponse(icon_path, media_type="image/png")
            res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            res.headers["Pragma"] = "no-cache"
            res.headers["Expires"] = "0"
            return res
    return JSONResponse(
        content={"status": "error", "message": "apple touch icon not found."},
        status_code=404
    )

@app.post("/api/format/fractions")
def format_fraction_style(text: str = Form("", max_length=200000)):
    """Format an editor snapshot without reading or writing stored questions."""
    normalized = normalize_fraction_style(text)
    return {"text": normalized, "changed": normalized != text}


# ----------------- Upload API -----------------

@app.post("/api/upload")
def upload_image(file: UploadFile = File(...)):
    try:
        raw = read_stream_limited(file.file, MAX_SINGLE_IMAGE_BYTES)
        normalized = normalize_raster_image(raw)

        # Never trust the client suffix.  The server-generated extension and
        # re-encoded bytes prevent HTML/SVG/polyglot files being served same-origin.
        filename = f"{uuid.uuid4().hex}{normalized.extension}"
        filepath = os.path.join(UPLOAD_DIR, filename)

        with open(filepath, "wb") as f:
            f.write(normalized.data)

        relative_path = f"/{UPLOAD_DIR_REL}/{filename}"
        return {
            "status": "success",
            "file_path": relative_path,
            "filename": file.filename
        }
    except UploadTooLargeError:
        return JSONResponse(
            content={"status": "error", "message": f"图片过大，请上传 {MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)}MB 以内的文件。"},
            status_code=413,
        )
    except InvalidImageError as e:
        return JSONResponse(
            content={"status": "error", "message": f"图片上传失败: {str(e)}"},
            status_code=400,
        )
    except Exception as e:
        print(f"[Upload Error] {type(e).__name__}: {e}")
        return JSONResponse(
            content={"status": "error", "message": "文件上传失败，请检查文件后重试。"},
            status_code=500
        )

# ----------------- OCR API -----------------

def auto_crop_image(image):
    try:
        from PIL import ImageOps, ImageStat
        # 估算灰度均值，判断主色调（暗色背景还是亮色背景）
        gray = image.convert("L")
        stat = ImageStat.Stat(gray)
        mean_val = stat.mean[0]
        
        if mean_val < 100:  # 偏暗，可能含有大面积黑边背景
            bbox = image.getbbox()
            if bbox:
                # 留出 8 像素的边距以防文字贴边影响识别
                w, h = image.size
                left = max(0, bbox[0] - 8)
                upper = max(0, bbox[1] - 8)
                right = min(w, bbox[2] + 8)
                lower = min(h, bbox[3] + 8)
                return image.crop((left, upper, right, lower))
        elif mean_val > 220:  # 偏亮，可能含有大面积白边背景
            inverted = ImageOps.invert(image.convert("RGB"))
            bbox = inverted.getbbox()
            if bbox:
                w, h = image.size
                left = max(0, bbox[0] - 8)
                upper = max(0, bbox[1] - 8)
                right = min(w, bbox[2] + 8)
                lower = min(h, bbox[3] + 8)
                return image.crop((left, upper, right, lower))
    except Exception as e:
        print(f"[Auto Crop] 裁剪失败，返回原图. Error: {str(e)}")
    return image


def ocr_via_provider(
    image_path: str,
    provider: MultimodalProviderConfig,
    include_illustration_box: bool = False,
    *, pdf_page: bool = False, single_question_layout: bool = False, check_cancelled=lambda: None,
    report_attempt=lambda _event: None, page_index: int = None,
    on_response=None,
) -> str:
    """Use one resolved multimodal provider for formula and text OCR."""
    import base64

    if not provider.supports_image_input:
        raise ValueError(
            f"{provider.provider_label} 模型 {provider.model_name} 不支持图像输入，"
            "请在默认公式识图模型中选择支持图片的模型。"
        )

    print(
        f"[OCR Flow] 正在向 {provider.provider_label} 提交多模态识别任务: "
        f"{image_path} (模型: {provider.model_name})..."
    )
    try:
        with open(image_path, "rb") as image_file:
            encoded_string = base64.b64encode(image_file.read()).decode("utf-8")
    except Exception as e:
        raise RuntimeError(f"读取并对图片进行 Base64 编码失败: {str(e)}")

    if pdf_page and single_question_layout:
        raise ValueError("PDF 页面识别不能使用单题配图协议。")
    prompt = (build_single_ocr_vision_prompt() if single_question_layout else
              PDF_ORIGINAL_COMMON_OCR_PROMPT if pdf_page else COMMON_OCR_PROMPT)
    if pdf_page:
        prompt += PDF_VISUAL_FIDELITY_RULE
    if include_illustration_box and not single_question_layout:
        prompt += ILLUSTRATION_BOX_PROMPT

    payload = {
        "model": provider.model_name,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{encoded_string}"
                        }
                    }
                ]
            }
        ],
        "stream": False
    }

    if single_question_layout:
        payload["max_tokens"] = 16384
    payload = apply_model_thinking_policy(
        payload,
        provider=provider,
        task="ocr",
    )
    if single_question_layout:
        payload = apply_structured_output_policy(
            payload, provider=provider,
            system_instruction=SINGLE_OCR_STRUCTURED_INSTRUCTIONS,
        )

    if pdf_page:
        def validate(body):
            return {"markdown": completion_content(body, "PDF 页面识别", max_chars=200_000,
                                                   allow_missing_finish=True).strip()}
        result = request_pdf_vision(
            provider, payload, post=post_chat_completion, validate=validate,
            label="PDF 页面识别", stage="page_ocr", page_index=page_index,
            check_cancelled=check_cancelled, report_attempt=report_attempt,
            **({"on_response": on_response} if on_response is not None else {}),
        )
        return result["markdown"]

    timeout = AI_REQUEST_TIMEOUT_SECONDS
    # Chat-completion POSTs are not idempotent: a read timeout can happen after
    # the provider has accepted (and billed) the request.  Do not automatically
    # send the same image two or three times.  The shared transport still
    # retries a connection-establishment failure where no response was read.
    response = post_chat_completion(
        provider,
        payload,
        timeout=timeout,
        check_status=False,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"{provider.provider_label} API 识别失败: HTTP {response.status_code}"
        )

    res_json = response.json()
    if single_question_layout:
        return completion_content(res_json, "单题图文识别", max_chars=MAX_OCR_RESPONSE_CHARS,
                                  allow_missing_finish=True).strip()
    try:
        choices = res_json.get("choices", [])
        if choices and len(choices) > 0:
            content = choices[0].get("message", {}).get("content", "")
            return content.strip()
        else:
            raise RuntimeError(
                f"{provider.provider_label} 返回的数据中未包含 Choices 结果。"
            )
    except Exception as e:
        raise RuntimeError(
            f"解析 {provider.provider_label} 响应数据失败: {str(e)}"
        )


def extract_tikz_source(ai_message: str) -> str:
    """Extract one complete TikZ environment from a model response."""

    message = str(ai_message or "").strip()
    match = re.search(
        r"\\begin\s*\{\s*tikzpicture\s*\}.*?\\end\s*\{\s*tikzpicture\s*\}",
        message,
        re.DOTALL | re.IGNORECASE,
    )
    if match:
        return match.group(0).strip()

    match_block = re.search(
        r"```(?:(?:latex|tex|tikz)\b)?\s*([\\%].*?)```",
        message,
        re.DOTALL | re.IGNORECASE,
    )
    if match_block:
        code = match_block.group(1).strip()
        if code and "tikzpicture" not in code.lower():
            return f"\\begin{{tikzpicture}}\n{code}\n\\end{{tikzpicture}}"

    raise RuntimeError("绘图模型未返回完整的 tikzpicture 源码。")


def request_tikz_completion(
    provider, content_payload, *, timeout: int = AI_REQUEST_TIMEOUT_SECONDS,
    geometry_context: tuple[str, str] | None = None,
    geometry_reference: bool = False,
) -> str:
    """Send one TikZ model request with the shared reasoning and parser policy."""

    payload = {
        "model": provider.model_name,
        "messages": [{"role": "user", "content": content_payload}],
        "stream": False,
    }
    payload = apply_model_thinking_policy(
        payload,
        provider=provider,
        task="draw",
    )
    response = post_chat_completion(
        provider,
        payload,
        timeout=timeout,
        check_status=False,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"{provider.provider_label} 绘图接口返回 HTTP {response.status_code}"
        )
    ai_message = completion_content(
        response.json(), "绘图模型", max_chars=200_000, allow_missing_finish=True,
    )
    if geometry_context is not None:
        context, instruction = geometry_context
        computed = render_geometry_reply(
            ai_message, context=context, instruction=instruction, has_reference=geometry_reference,
        )
        if computed is not None:
            return computed
    return extract_tikz_source(ai_message)


def draw_tikz_via_high_model(
    image_path: Optional[str],
    prefer_draw: str,
    latex_content: Optional[str] = None,
    *,
    instruction: str = "",
    existing_tikz: str = "",
    require_image_support: bool = False,
) -> Optional[str]:
    """使用指定的高级绘图模型（多模态或纯文本自适应）生成 TikZ 代码。"""
    import base64
    provider = resolve_draw_provider(prefer_draw)
    if not provider.api_key:
        print(
            f"[High Model Draw] 未配置 {provider.credential_label}，降级跳过。"
        )
        return None

    has_reference_image = bool(image_path)
    if has_reference_image and require_image_support and not provider.supports_image_input:
        raise RuntimeError(
            f"当前绘图模型 {provider.model_name} 不支持参考图输入，"
            "请在 API 设置中选择支持图像的 TikZ 绘图模型。"
        )
    use_image_input = has_reference_image and provider.supports_image_input

    if use_image_input:
        # 多模态图文输入模式
        try:
            with open(image_path, "rb") as f:
                encoded_image = base64.b64encode(f.read()).decode("utf-8")
        except Exception as e:
            print(f"[High Model Draw] 读取裁剪小图 Base64 失败: {str(e)}")
            return None
            
        suffix = Path(image_path).suffix.lower()
        image_media_type = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }.get(suffix, "image/png")
        prompt = build_tikz_draw_prompt(
            latex_content,
            multimodal=True,
            instruction=instruction,
            existing_tikz=existing_tikz,
        )
        
        content_payload = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{image_media_type};base64,{encoded_image}"
                }
            }
        ]
    else:
        # 纯文本推理模式。带有视觉能力的模型也可以在没有参考图时走此分支。
        if not any((latex_content, instruction, existing_tikz)):
            print("[High Model Draw] 绘图模型未获得任何可用输入，跳过。")
            return None
            
        prompt = build_tikz_draw_prompt(
            latex_content,
            multimodal=False,
            instruction=instruction,
            existing_tikz=existing_tikz,
        )
        content_payload = prompt

    try:
        geometry_context = None
        if not (existing_tikz or "").strip() and ((latex_content or "").strip() or (instruction or "").strip()):
            geometry_context = (latex_content or "", instruction or "")
        return request_tikz_completion(
            provider,
            content_payload,
            timeout=AI_REQUEST_TIMEOUT_SECONDS,
            geometry_context=geometry_context,
            geometry_reference=use_image_input,
        )
    except (TikzGeometryError, PDFVisionResponseError):
        # The workbench can show the failing check or output error. OCR keeps the verified crop.
        raise
    except Exception as e:
        print(f"[High Model Draw Error] 大模型请求发生异常: {str(e)}")
    return None


@app.post("/api/ocr")
def ocr_formula(
    file: UploadFile = File(...),
    engine: str = Form(None),
    skip_tikz: bool = Form(False)
):
    import re
    temp_filepath = None
    try:
        # OCR route is synchronous and runs in FastAPI's worker pool.  Stream
        # only up to the endpoint cap, then fully decode/re-encode the image.
        file_bytes = read_stream_limited(file.file, MAX_OCR_IMAGE_BYTES)
        normalized = normalize_raster_image(file_bytes)
        image = Image.open(io.BytesIO(normalized.data)).convert("RGB")
        
        # 1. 运行自适应图像去噪/自动切边预处理
        image = auto_crop_image(image)
        
        # 将裁剪后的图片保存为持久化 OCR 文件，未来可作为题目配图
        filename = f"ocr_original_{uuid.uuid4().hex[:12]}.png"
        temp_filepath = os.path.join(UPLOAD_DIR, filename)
        image.save(temp_filepath, format="PNG")
        
        # 确定调用的具体引擎。
        # 临时传参 engine 取值: default, siliconflow, simpletex, ali_bailian
        if not engine or engine == "default":
            engine = os.getenv("OCR_PREFER_ENGINE", "siliconflow")
            
        print(f"[OCR Flow] 当前决策分配识图引擎: {engine}")
        
        latex_content = None
        confidence = 0.95
        provider = ""

        known_ocr_engines = {
            "deepseek",
            "siliconflow",
            "ali_bailian",
            "bailian",
            "zhongzhan",
            "zhongzhan_gpt",
            "zhongzhan_claude",
        }
        if engine in known_ocr_engines:
            ocr_provider = resolve_ocr_provider(engine)
            if ocr_provider.api_key and ocr_provider.api_key.strip():
                try:
                    with PDF_OCR_SEMAPHORE:
                        latex_content = ocr_via_provider(
                            temp_filepath,
                            ocr_provider,
                            single_question_layout=True,
                        )
                    confidence = 0.99
                    provider = (
                        f"{ocr_provider.provider_label} "
                        f"({ocr_provider.model_name})"
                    )
                except Exception as e:
                    print(
                        f"[{ocr_provider.provider_label} 识别失败] "
                        f"发生异常: {str(e)}"
                    )
            else:
                print(
                    f"[OCR Flow Warning] 未配置 {ocr_provider.credential_label}，"
                    "当前识图引擎无法启动！"
                )

        if not latex_content:
            raise RuntimeError("当前分配的识图引擎无法启动或识别失败。请检查系统设置中所选识图平台的 API Key、模型名称和接口地址。")

        recognized = parse_single_ocr_response(latex_content)
        recognized = review_single_ocr_figures(recognized, temp_filepath, ocr_provider,
                                               post=post_chat_completion, semaphore=PDF_OCR_SEMAPHORE)
        prefer_draw = os.getenv("PREFER_DRAW_MODEL", "Qwen/Qwen3-VL-32B-Instruct")

        def draw_one(crop_path, text_context, instruction):
            return draw_tikz_via_high_model(
                crop_path, prefer_draw, latex_content=text_context,
                instruction=instruction, require_image_support=True,
            )

        def compile_one(code):
            preview = compile_tikz_with_label_review(code, context=recognized["markdown"], adjust=True)
            if preview.collisions:
                (Path(UPLOAD_DIR) / Path(preview.image_path).name).unlink(missing_ok=True)
                raise TikzGeometryError("图中点名与线条重叠。")
            return preview

        figures = materialize_ocr_illustrations(
            recognized, image, skip_tikz=skip_tikz, upload_root=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL, draw=draw_one, compile_tikz=compile_one,
            require_review=True, verified_crops=recognized["_verified_crops"],
        )
        figures = review_tikz_previews(figures, ocr_provider, upload_root=UPLOAD_DIR,
                                       url_prefix=UPLOAD_DIR_REL, summary=recognized["illustration_review"],
                                       post=post_chat_completion, semaphore=PDF_OCR_SEMAPHORE)
        # Source slots are filled before math repair; neither protocol IDs nor
        # JSON syntax can be reinterpreted as naked mathematical expressions.
        latex_content = figures["markdown"].replace("\\,", "").replace("\\!", "")
        latex_content = normalize_fillin_macro(latex_content)
        latex_content = normalize_table_math_wrappers(latex_content)
        latex_content = normalize_question_math_markdown(latex_content)
        first_asset = figures["tikz_assets"][0] if figures["tikz_assets"] else {}

        # 将 temp_filepath 置为 None，避免在 finally 块中被删除
        saved_filepath = temp_filepath
        temp_filepath = None

        return {
            "status": "success",
            "latex": latex_content,
            "confidence": confidence,
            "provider": provider,
            "image_path": f"/{UPLOAD_DIR_REL}/{os.path.basename(saved_filepath)}",
            "tikz_code": first_asset.get("tikz_code"),
            "tikz_image_path": first_asset.get("image_path"),
            "illustrations": figures["illustrations"],
            "tikz_assets": figures["tikz_assets"],
            "image_layouts": figures["image_layouts"],
            "warnings": figures["warnings"],
            "illustration_review": figures["illustration_review"],
        }
    except UploadTooLargeError:
        return JSONResponse(
            content={"status": "error", "message": f"公式识图失败: 图片不能超过 {MAX_OCR_IMAGE_BYTES // (1024 * 1024)}MB。"},
            status_code=413,
        )
    except InvalidImageError as e:
        return JSONResponse(
            content={"status": "error", "message": f"公式识图失败: {str(e)}"},
            status_code=400,
        )
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"公式识图失败: {str(e)}"},
            status_code=500
        )
    finally:
        # 确保清理临时文件
        if temp_filepath and os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except Exception as e_cleanup:
                print(f"[OCR Flow Cleanup Error] 无法删除临时文件 {temp_filepath}: {str(e_cleanup)}")

# ----------------- DeepSeek AI Solve API -----------------

@app.post("/api/ai/solve")
def ai_solve(
    content: str = Form(...),
    question_type: str = Form("detailed_answer"),
    ocr_result: str = Form(""),
    custom_prompt: str = Form(""),
    thinking: str = Form("enabled"),
    model: str = Form(""),
    stream: str = Form("false")
):
    provider = resolve_text_provider(model or os.getenv("PREFER_SOLVE_MODEL") or "deepseek-v4-pro")
    api_key = provider.api_key
    api_base = provider.api_base
    model_name = provider.model_name
    provider_name = provider.credential_label

    if not api_key:
        return JSONResponse(
            content={
                "status": "error", 
                "message": f"未配置对应的 API Key ({provider_name})，无法智能解答！请在工作台右上角设置面板进行配置。"
            },
            status_code=400
        )
        
    try:
        system_instructions, user_prompt = build_ai_solve_prompts(
            question_type=question_type,
            content=content,
            ocr_result=ocr_result,
            custom_prompt=custom_prompt,
        )

        # Keep the legacy fallback cap for older Bailian models. Current
        # Qwen3.7/3.8 requests are converted below to max_completion_tokens.
        max_output_tokens = 8192 if provider.provider_code == "bailian" else 16384

        data = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_instructions},
                {"role": "user", "content": user_prompt}
            ],
            "max_tokens": max_output_tokens
        }
        
        data["temperature"] = 0.2
        data = apply_model_thinking_policy(
            data,
            provider=provider,
            task="solve",
            thinking_enabled=thinking == "enabled",
        )

        if stream == "true":
            def event_generator():
                data["stream"] = True
                try:
                    response = post_chat_completion(
                        provider,
                        data,
                        timeout=AI_REQUEST_TIMEOUT_SECONDS,
                        stream=True,
                        check_status=False,
                    )
                    if response.status_code != 200:
                        error_msg = f"{provider_name} 接口错误: HTTP {response.status_code}"
                        yield f"data: {json.dumps({'status': 'error', 'message': error_msg}, ensure_ascii=False)}\n\n"
                        return
                    
                    reasoning_count = 0
                    content_count = 0
                    
                    for line in response.iter_lines():
                        if not line:
                            continue
                        line_str = line.decode("utf-8").strip()
                        if line_str.startswith("data:"):
                            data_content = line_str[5:].strip()
                            if data_content == "[DONE]":
                                break
                            try:
                                chunk_json = json.loads(data_content)
                                
                                # 优先读取接口可能返回的官方 usage 统计
                                usage = chunk_json.get("usage")
                                if usage and isinstance(usage, dict):
                                    c_tok = usage.get("completion_tokens")
                                    r_tok = usage.get("completion_tokens_details", {}).get("reasoning_tokens") if isinstance(usage.get("completion_tokens_details"), dict) else None
                                    if c_tok is not None:
                                        content_count = max(content_count, c_tok)
                                    if r_tok is not None:
                                        reasoning_count = max(reasoning_count, r_tok)

                                delta = chunk_json.get("choices", [{}])[0].get("delta", {})
                                reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
                                content_piece = delta.get("content") or ""
                                
                                # 针对不同模型的流式数据块进行动态 Token 数量估算（兼容大 Chunk 输出模型如 Gemini Flash）
                                if reasoning:
                                    cjk_c = sum(1 for c in reasoning if '\u4e00' <= c <= '\u9fff' or '\u3000' <= c <= '\u303f' or '\uff00' <= c <= '\uffef')
                                    oth_c = len(reasoning) - cjk_c
                                    reasoning_count += max(1, int(cjk_c * 1.2 + oth_c / 4.0 + 0.99))
                                if content_piece:
                                    cjk_c = sum(1 for c in content_piece if '\u4e00' <= c <= '\u9fff' or '\u3000' <= c <= '\u303f' or '\uff00' <= c <= '\uffef')
                                    oth_c = len(content_piece) - cjk_c
                                    content_count += max(1, int(cjk_c * 1.2 + oth_c / 4.0 + 0.99))
                                    
                                if reasoning or content_piece:
                                    yield f"data: {json.dumps({'status': 'processing', 'reasoning': reasoning, 'content': content_piece, 'reasoning_count': reasoning_count, 'content_count': content_count}, ensure_ascii=False)}\n\n"
                            except Exception:
                                continue
                    yield f"data: {json.dumps({'status': 'done'}, ensure_ascii=False)}\n\n"
                except requests.exceptions.Timeout:
                    friendly_msg = (
                        f"AI 解析生成超时（限制为 {AI_REQUEST_TIMEOUT_SECONDS} 秒）。这通常是因为 {provider_name} "
                        f"服务端当前排队拥堵或推理速度过慢。建议您稍后再试，或在设置中切换为「DeepSeek 官方」或「阿里百炼」等更稳定的接口平台。"
                    )
                    yield f"data: {json.dumps({'status': 'error', 'message': friendly_msg}, ensure_ascii=False)}\n\n"
                except Exception as e:
                    yield f"data: {json.dumps({'status': 'error', 'message': f'AI 解析生成出错: {str(e)}'}, ensure_ascii=False)}\n\n"
            
            return StreamingResponse(event_generator(), media_type="text/event-stream")

        # The same bounded wait applies to streamed and ordinary reasoning.
        response = post_chat_completion(
            provider,
            data,
            timeout=AI_REQUEST_TIMEOUT_SECONDS,
            provider_name=provider_name,
        )
            
        res_json = response.json()
        
        msg_obj = res_json.get("choices", [{}])[0].get("message", {})
        ai_message = msg_obj.get("content") or ""
        reasoning_content = msg_obj.get("reasoning_content") or ""
        
        # Robust fallback: if content is empty but reasoning is present, use reasoning as explanation
        if not ai_message and reasoning_content:
            ai_message = f"【深度思考推理过程】\n{reasoning_content}\n\n【参考解析】已成功生成推理步骤。如果需要标准的三板块排版，请尝试在控制面板中关闭「AI 深度思考推理」再次生成。"
            
        if not ai_message:
            print(
                f"[Solve API] Provider returned an empty message "
                f"(provider={provider.provider_code}, status={response.status_code})."
            )
            raise Exception(f"{provider_name} 返回了空消息，请检查 API 或账户余额。")
            
        return {
            "status": "success",
            "solution": ai_message
        }
    except requests.exceptions.Timeout:
        friendly_msg = (
            f"AI 解析生成超时（限制为 {AI_REQUEST_TIMEOUT_SECONDS} 秒）。这通常是因为 {provider_name} "
            f"服务端当前排队拥堵或推理速度过慢。建议您稍后再试，或在设置中切换为「DeepSeek 官方」或「阿里百炼」等更稳定的接口平台。"
        )
        return JSONResponse(
            content={"status": "error", "message": friendly_msg},
            status_code=500
        )
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"AI 解析生成出错: {str(e)}"},
            status_code=500
        )

# ----------------- Save ENV Settings from UI -----------------

app.include_router(create_settings_router(get_env_file=lambda: ENV_FILE))

# ----------------- Version & Update Check API -----------------

def parse_version_tuple(v_str: str):
    """Parse version string like 'v2.0.1' or '2.0.1' into integer tuple for comparison."""
    if not v_str:
        return (0, 0, 0)
    cleaned = v_str.strip().lstrip("vV").split("-")[0].split("+")[0]
    parts = []
    for p in cleaned.split("."):
        try:
            parts.append(int(re.sub(r"\D", "", p) or "0"))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])

@app.get("/api/version")
def get_version_info():
    """Return local version info."""
    from mathbank import __version__, GITHUB_REPO
    from mathbank.paths import project_instance_id
    is_git_repo = (PROJECT_ROOT / ".git").exists()
    return {
        "current_version": __version__,
        "repo": GITHUB_REPO,
        "is_git_repo": is_git_repo,
        "server_instance_id": SERVER_INSTANCE_ID,
        "project_instance_id": project_instance_id(),
    }

@app.get("/api/version/check-update")
def check_version_update():
    """Check for latest release on GitHub."""
    from mathbank import __version__, GITHUB_REPO
    from mathbank.ai_http import robust_request_get
    
    is_git_repo = (PROJECT_ROOT / ".git").exists()
    current_ver = __version__
    
    result = {
        "status": "success",
        "current_version": current_ver,
        "latest_version": current_ver,
        "has_update": False,
        "release_title": "",
        "release_body": "",
        "release_url": f"https://github.com/{GITHUB_REPO}/releases/latest",
        "published_at": "",
        "assets": {},
        "is_git_repo": is_git_repo
    }
    
    try:
        url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "MathBank-Question-Bank-App"
        }
        resp = robust_request_get(url, headers=headers, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            latest_tag = data.get("tag_name", "").strip()
            latest_ver = latest_tag.lstrip("vV")
            
            # Compare versions
            current_tuple = parse_version_tuple(current_ver)
            latest_tuple = parse_version_tuple(latest_ver)
            
            has_update = latest_tuple > current_tuple
            
            assets_map = {}
            for asset in data.get("assets", []):
                name = asset.get("name", "")
                download_url = asset.get("browser_download_url", "")
                size_mb = round(asset.get("size", 0) / (1024 * 1024), 1)
                download_count = asset.get("download_count", 0)
                if "macOS" in name or "mac" in name.lower() or "darwin" in name.lower():
                    assets_map["macOS"] = {"name": name, "url": download_url, "size_mb": size_mb, "downloads": download_count}
                elif "Windows" in name or "win" in name.lower():
                    assets_map["Windows"] = {"name": name, "url": download_url, "size_mb": size_mb, "downloads": download_count}
            
            result.update({
                "latest_version": latest_tag,
                "has_update": has_update,
                "release_title": data.get("name", "") or latest_tag,
                "release_body": data.get("body", ""),
                "release_url": data.get("html_url", result["release_url"]),
                "published_at": data.get("published_at", ""),
                "assets": assets_map
            })
        else:
            result["status"] = "warning"
            result["message"] = f"GitHub API 返回状态码: {resp.status_code}"
    except Exception as e:
        result["status"] = "warning"
        result["message"] = f"检查更新超时或失败: {str(e)}"
        
    return result

# ----------------- TikZ Render & AI Correction API -----------------

def compile_tikz_to_png(tikz_code: str, *, context="", circle_review=None, label_review=None) -> str:
    """
    编译 TikZ 代码为 PNG 并存放在静态资源目录中。
    如果编译成功，返回相对路径（如 /static/uploads/tikz_xxx.png）。
    如果编译失败，抛出 Exception 详细说明原因。
    """
    import shutil
    import uuid
    import subprocess
    import os
    import platform

    # 1. 检查 xelatex
    # macOS 特有处理：如果系统是 macOS 且标准 MacTeX 路径存在，确保其在 PATH 中，防止 GUI/后台进程环境变量丢失
    if platform.system() == "Darwin":
        mactex_bin = "/Library/TeX/texbin"
        if os.path.exists(mactex_bin) and mactex_bin not in os.environ.get("PATH", ""):
            os.environ["PATH"] = os.environ.get("PATH", "") + os.path.pathsep + mactex_bin

    if not shutil.which("xelatex"):
        raise RuntimeError("系统未检测到 'xelatex' 编译器。请确保您的系统已安装 MacTeX/TeX Live 并将其加入 PATH。")

    # 2. 检查 PyMuPDF
    try:
        import pymupdf as fitz
    except ImportError:
        raise RuntimeError("Python 环境中未安装 'pymupdf'，无法将 PDF 转换为图像，请运行 'pip install pymupdf' 安装。")

    # 3. 创建临时文件夹
    temp_dir = os.path.join(UPLOAD_DIR, ".tikz_temp")
    os.makedirs(temp_dir, exist_ok=True)

    unique_id = uuid.uuid4().hex
    tex_path = os.path.join(temp_dir, f"{unique_id}.tex")
    pdf_path = os.path.join(temp_dir, f"{unique_id}.pdf")
    png_path = os.path.join(temp_dir, f"{unique_id}.png")
    aux_path = os.path.join(temp_dir, f"{unique_id}.aux")
    log_path = os.path.join(temp_dir, f"{unique_id}.log")
    requirements = circumcircles(context)
    token = "MBA" + unique_id[:12]
    instrumented = add_anchor_probes(tikz_code, requirements, token)

    # 拼装完整的 TeX 模板
    tex_content = f"""\\documentclass[tikz, border=2mm]{{standalone}}
\\usepackage{{ctex}}
\\usepackage{{amsmath}}
\\usepackage{{amssymb}}
\\usepackage{{tikz}}
\\usepackage{{pgfplots}}
\\pgfplotsset{{compat=1.16}}
\\usetikzlibrary{{patterns}}
\\usetikzlibrary{{calc,positioning,intersections,arrows}}
\\usetikzlibrary{{shapes.geometric,through,decorations.pathmorphing,arrows.meta,quotes,mindmap,shapes.symbols,shapes.arrows,automata,angles,3d,trees,shadows,shapes.callouts,decorations.pathreplacing,decorations.markings}}
\\begin{{document}}
{instrumented or tikz_code}
\\end{{document}}"""

    try:
        # 写入临时 tex 文件
        with open(tex_path, "w", encoding="utf-8") as f:
            f.write(tex_content)

        # 调用 xelatex 编译
        result = subprocess.run(
            [
                "xelatex",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-file-line-error",
                "-output-directory=.",
                os.path.basename(tex_path),
            ],
            cwd=temp_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=TIKZ_COMPILE_TIMEOUT_SECONDS,
            env=build_restricted_tex_environment(temp_dir),
        )

        if result.returncode != 0:
            # 尝试提取编译错误原因
            log_content = ""
            if os.path.exists(log_path):
                try:
                    with open(log_path, "rb") as lf:
                        raw_log = lf.read()
                        try:
                            log_text = raw_log.decode("utf-8")
                        except UnicodeDecodeError:
                            log_text = raw_log.decode("gbk", errors="replace")
                        lines = log_text.splitlines()
                        # 找到包含 ! 的报错行
                        error_lines = [line.strip() for line in lines if line.startswith("!")]
                        if error_lines:
                            log_content = "\n".join(error_lines[:3])
                except Exception:
                    pass
            error_msg = log_content if log_content else "LaTeX 语法错误，编译失败。"
            raise RuntimeError(f"编译错误: {error_msg}")

        if not os.path.exists(pdf_path):
            raise RuntimeError("编译未生成 PDF 文件。")

        # 使用 PyMuPDF 将 PDF 转换成 PNG，并确保异常路径也会关闭文档。
        with fitz.open(pdf_path) as doc:
            if len(doc) == 0:
                raise RuntimeError("生成的 PDF 文件为空。")
            page = doc.load_page(0)
            if instrumented and len(doc) == 1:
                audit = review_compiled_circles(page, result.stdout.decode(errors="replace"), token, requirements)
                if circle_review is not None:
                    circle_review.update(audit)
            elif circle_review is not None and (requirements or wants_circle_review(tikz_code)):
                circle_review.update(status="unverified", message="圆未能与题设中的已知点绑定，请核对预览。")
            if label_review is not None and len(doc) == 1:
                label_review["layout"] = review_compiled_labels(page, tikz_code, suggest=label_review["suggest"])
            pix = page.get_pixmap(dpi=150)
            pix.save(png_path)

        if not os.path.exists(png_path):
            raise RuntimeError("PDF 转换 PNG 失败。")

        # 将最终生成的图片拷贝到 uploads 目录下
        final_filename = f"tikz_{unique_id}.png"
        final_dest = os.path.join(UPLOAD_DIR, final_filename)
        shutil.copy2(png_path, final_dest)

        # 返回相对路径
        return f"/{UPLOAD_DIR_REL}/{final_filename}"

    except subprocess.TimeoutExpired:
        raise RuntimeError(f"编译等待超过 {TIKZ_COMPILE_TIMEOUT_SECONDS} 秒，请检查绘图复杂度、循环或本地 LaTeX 状态。")
    except Exception as e:
        raise RuntimeError(str(e))
    finally:
        # 清理临时文件
        for temp_file in [tex_path, pdf_path, png_path, aux_path, log_path]:
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass

def compile_tikz_with_label_review(code, *, context="", adjust=False, circle_review=None):
    first = {"suggest": adjust}
    image_path = compile_tikz_to_png(code, context=context, circle_review=circle_review, label_review=first)
    layout = first.get("layout", LabelReview())
    if layout.adjustment:
        second = {"suggest": False}
        updated_circles = {} if circle_review is not None else None
        try:
            updated_path = compile_tikz_to_png(layout.adjustment, context=context,
                                               circle_review=updated_circles, label_review=second)
        except RuntimeError:
            return TikzPreview(image_path, code, layout.collisions)
        verified = second.get("layout")
        if verified is not None and not verified.collisions:
            (Path(UPLOAD_DIR) / Path(image_path).name).unlink(missing_ok=True)
            if circle_review is not None:
                circle_review.clear()
                circle_review.update(updated_circles)
            return TikzPreview(updated_path, layout.adjustment)
        (Path(UPLOAD_DIR) / Path(updated_path).name).unlink(missing_ok=True)
    return TikzPreview(image_path, code, layout.collisions)


@app.post("/api/render_tikz")
def render_tikz_endpoint(tikz_code: str = Form(...), context: str = Form(""),
                         review_labels: bool = Form(False), adjust_labels: bool = Form(False)):
    """接收 TikZ 代码并编译成静态 PNG，返回其相对路径"""
    try:
        circle_review = {}
        if review_labels or adjust_labels:
            preview = compile_tikz_with_label_review(tikz_code, context=context, adjust=adjust_labels,
                                                    circle_review=circle_review)
            response = {"status": "success", "image_path": preview.image_path}
            if preview.code != tikz_code:
                response["tikz_code"] = preview.code
            if preview.collisions:
                response["label_collisions"] = preview.collisions
        else:
            image_path = (compile_tikz_to_png(tikz_code, context=context, circle_review=circle_review)
                          if context or wants_circle_review(tikz_code) else compile_tikz_to_png(tikz_code))
            response = {"status": "success", "image_path": image_path}
        if circle_review:
            response["circle_review"] = circle_review
        return response
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/correct_tikz")
def correct_tikz_endpoint(
    tikz_code: str = Form(...),
    original_image_path: str = Form(...),
    user_prompt: str = Form(None)
):
    """利用用户指定的高级绘图模型进行 TikZ 纠错，支持人工指导意见注入"""
    import base64

    # 动态读取高级绘图模型配置
    prefer_draw = os.getenv("PREFER_DRAW_MODEL", "Qwen/Qwen3-VL-32B-Instruct")
    draw_provider = resolve_draw_provider(prefer_draw)
    if not draw_provider.api_key:
        raise HTTPException(
            status_code=400,
            detail=(
                f"未配置 {draw_provider.credential_label}！"
                "请在设置面板中配置后重试。"
            ),
        )
    print(
        f"[TikZ Correction] 启用 {draw_provider.provider_label} 高级模型进行纠错: "
        f"{draw_provider.model_name}, Base URL: {draw_provider.chat_completions_url}"
    )

    # 对原始截图进行 Base64 编码
    try:
        clean_original_path = resolve_upload_asset(
            original_image_path,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
        )
    except AssetSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        with open(clean_original_path, "rb") as f:
            encoded_original = base64.b64encode(f.read()).decode("utf-8")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"读取原始图片失败: {str(e)}")

    # 尝试编译当前的 TikZ 代码
    rendered_image_path = None
    compile_error_log = None
    try:
        rendered_image_path = compile_tikz_to_png(tikz_code)
    except Exception as e:
        compile_error_log = str(e)

    # 视觉比对模式（编译成功，获取到两张图）
    if rendered_image_path:
        try:
            clean_rendered_path = resolve_upload_asset(
                rendered_image_path,
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            )
        except AssetSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            with open(clean_rendered_path, "rb") as f:
                encoded_rendered = base64.b64encode(f.read()).decode("utf-8")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"读取渲染出的 TikZ 图片失败: {str(e)}")

        prompt = build_tikz_correction_prompt(
            tikz_code,
            user_guidance=user_prompt,
            rendered_comparison=True,
        )

        content_payload = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{encoded_original}"
                }
            },
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{encoded_rendered}"
                }
            }
        ]
        
        # 临时创建的渲染图在使用后也可以删除，以节省磁盘
        try:
            clean_rendered_path.unlink()
        except Exception:
            pass

    # 报错自愈模式（编译失败，只有原始图 + 报错日志）
    else:
        prompt = build_tikz_correction_prompt(
            tikz_code,
            user_guidance=user_prompt,
            compile_error_log=compile_error_log,
            rendered_comparison=False,
        )

        content_payload = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{encoded_original}"
                }
            }
        ]

    try:
        corrected_code = request_tikz_completion(
            draw_provider,
            content_payload,
            timeout=AI_REQUEST_TIMEOUT_SECONDS,
        )
        return {
            "status": "success",
            "corrected_code": corrected_code,
            "mode": "visual_diff" if rendered_image_path else "error_recovery"
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"AI 纠错请求失败: {str(e)}")

@app.post("/api/ai/draw_tikz")
def draw_tikz_workbench_endpoint(
    instruction: str = Form(""),
    context: str = Form(""),
    existing_tikz: str = Form(""),
    reference_image_path: str = Form(""),
    reference_image: Optional[UploadFile] = File(None),
):
    """从文字、参考图或已有源码生成/修改 TikZ，供手动录题工作台使用。"""

    instruction = (instruction or "").strip()
    context = (context or "").strip()
    existing_tikz = (existing_tikz or "").strip()
    reference_image_path = (reference_image_path or "").strip()
    has_uploaded_reference = bool(reference_image and reference_image.filename)
    has_reference = has_uploaded_reference or bool(reference_image_path)
    if not instruction and not existing_tikz and not has_reference:
        raise HTTPException(status_code=400, detail="请输入绘图要求、上传参考图或提供已有 TikZ 源码。")
    if len(instruction) > 4000:
        raise HTTPException(status_code=400, detail="绘图要求不能超过 4000 个字符。")
    if len(context) > 30000:
        raise HTTPException(status_code=400, detail="绘图上下文不能超过 30000 个字符。")
    if len(existing_tikz) > 200000:
        raise HTTPException(status_code=400, detail="TikZ 源码不能超过 200000 个字符。")

    reference_path: Optional[Path] = None
    temporary_reference_path: Optional[Path] = None
    persisted_reference_url = ""
    try:
        if has_uploaded_reference:
            raw = read_stream_limited(reference_image.file, MAX_SINGLE_IMAGE_BYTES)
            normalized = normalize_raster_image(raw)
            temporary_reference_path = Path(TMP_UPLOAD_DIR) / (
                f"tikz_reference_{uuid.uuid4().hex}{normalized.extension}"
            )
            temporary_reference_path.write_bytes(normalized.data)
            reference_path = temporary_reference_path
        elif reference_image_path:
            normalized_reference = normalize_upload_asset_reference(
                reference_image_path,
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            )
            reference_path = resolve_upload_asset(
                normalized_reference,
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            )
            persisted_reference_url = normalized_reference

        prefer_draw = (
            os.getenv("PREFER_DRAW_MODEL")
            or os.getenv("PREFER_PARSE_MODEL")
            or "Qwen/Qwen3-VL-32B-Instruct"
        )
        tikz_code = draw_tikz_via_high_model(
            str(reference_path) if reference_path else None,
            prefer_draw,
            latex_content=context,
            instruction=instruction,
            existing_tikz=existing_tikz,
            require_image_support=has_reference,
        )
        if not tikz_code:
            raise RuntimeError(
                "TikZ 绘图模型未返回可用源码，请检查绘图模型与 API 密钥设置。"
            )
        if temporary_reference_path is not None:
            persisted_name = (
                f"tikz_reference_{uuid.uuid4().hex}"
                f"{temporary_reference_path.suffix.lower()}"
            )
            persisted_path = Path(UPLOAD_DIR) / persisted_name
            temporary_reference_path.replace(persisted_path)
            temporary_reference_path = None
            persisted_reference_url = f"/{UPLOAD_DIR_REL}/{persisted_name}"
        return {
            "status": "success",
            "tikz_code": tikz_code,
            "used_reference_image": has_reference,
            "reference_image_path": persisted_reference_url,
        }
    except UploadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=f"参考图不能超过 {MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)}MB。") from exc
    except InvalidImageError as exc:
        raise HTTPException(status_code=400, detail=f"参考图无效: {str(exc)}") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"AI TikZ 绘图失败: {str(exc)}") from exc
    finally:
        if temporary_reference_path is not None:
            try:
                temporary_reference_path.unlink(missing_ok=True)
            except OSError:
                pass


@app.post("/api/ai/draw_tikz_from_image")
def draw_tikz_from_image_endpoint(
    image_path: str = Form(...),
    latex_content: str = Form(None),
    x_local_token: str = Header(None, alias="X-Local-Token")
):
    """根据指定的题目图片，调用高级多模态模型生成对应的 LaTeX TikZ 代码"""
    # Middleware already enforces this header for HTTP calls.  Keep the direct
    # function guard tied to the same single token source for test/internal use.
    if not x_local_token or not secrets.compare_digest(x_local_token, LOCAL_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        physical_path = resolve_upload_asset(
            image_path,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
        )
    except AssetSecurityError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
        
    # 动态读取绘图高级模型配置
    prefer_draw = os.getenv("PREFER_DRAW_MODEL") or os.getenv("PREFER_PARSE_MODEL") or "Qwen/Qwen3-VL-32B-Instruct"
    
    try:
        print(f"[API Draw TikZ] 正在调用高级模型 {prefer_draw} 对插图 {image_path} 进行多模态 TikZ 绘图分析...")
        tikz_code = draw_tikz_via_high_model(
            physical_path,
            prefer_draw,
            latex_content=latex_content
        )
        
        if not tikz_code:
            raise RuntimeError(f"多模态高级模型 {prefer_draw} 未能生成有效的 TikZ 代码")
            
        return {
            "status": "success",
            "tikz_code": tikz_code
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=f"AI 识图绘图失败: {str(e)}")

# ----------------- Questions Management API -----------------

def curriculum_filter_expression(
    compulsory=None, chapter=None, knowledge=None, *,
    include_sub_knowledge=False, version_code=None,
):
    """Filter only the stored single-value classification, preserving relations."""

    if include_sub_knowledge:
        raise HTTPException(status_code=400, detail="细分关系仅作为历史证据保留，请使用原单值小节筛选")
    fields = {"compulsory": compulsory, "chapter": chapter, "knowledge": knowledge}
    fields = {field: value for field, value in fields.items() if value}
    if not fields:
        return None
    return and_(*(getattr(Question, f"category_{field}") == value for field, value in fields.items()))


def apply_curriculum_filters(query, compulsory=None, chapter=None, knowledge=None, *,
                             include_sub_knowledge=False, sub_knowledge=None,
                             sub_knowledge_mode="any", version_code=None):
    expression = curriculum_filter_expression(
        compulsory, chapter, knowledge, include_sub_knowledge=include_sub_knowledge,
        version_code=version_code,
    )
    if expression is not None:
        query = query.filter(expression)
    if sub_knowledge_mode not in {"any", "all"}:
        raise HTTPException(status_code=400, detail="细分知识点筛选模式必须是 any 或 all")
    paths = normalize_sub_knowledge(sub_knowledge if sub_knowledge is not None else [])
    if paths:
        raise HTTPException(status_code=400, detail="细分关系仅作为历史证据保留，请使用原单值小节筛选")
    return query


def require_expected_curriculum_version(expected_version_code):
    if expected_version_code is not None:
        expected = str(expected_version_code).strip().upper()
        if expected != get_active_version_code():
            raise HTTPException(status_code=409, detail="教材版本已切换，请重新载入分类后保存")


def serialize_curriculum_write(function):
    """Bind a synchronous question write to one active textbook version."""
    @wraps(function)
    def serialized(*args, **kwargs):
        with _METADATA_SAVE_LOCK:
            return function(*args, **kwargs)
    return serialized


@app.get("/api/knowledge-points")
def knowledge_point_catalog(
    q: str = "", version_code: Optional[str] = None,
    compulsory: str = "", chapter: str = "", knowledge: str = "",
    limit: int = 700, offset: int = 0, db: Session = Depends(get_db),
):
    try:
        return list_catalog(
            db, version_code=version_code or get_active_version_code(), q=q,
            compulsory=compulsory, chapter=chapter, knowledge=knowledge,
            limit=limit, offset=offset,
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/knowledge-points")
def create_knowledge_point(
    payload: dict, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    require_expected_curriculum_version(payload.get("expected_version_code"))
    try:
        result = create_local_point(db, payload)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"创建知识点失败: {exc}") from exc
    schedule_database_export(background_tasks, operation="create_knowledge_point")
    return result


@app.post("/api/library-transfer/preview")
def preview_library_transfer(payload: dict, db: Session = Depends(get_db)):
    """Read one compact page for the sharing selector, without full answers."""
    if set(payload) - {"filters", "question_ids", "page", "page_size"}:
        raise HTTPException(status_code=400, detail="题目预览参数无效")
    if "question_ids" in payload and not isinstance(payload["question_ids"], list):
        raise HTTPException(status_code=400, detail="勾选题目须为 ID 列表")
    try:
        return preview_library_questions(
            db, filters=payload.get("filters"), question_ids=payload.get("question_ids"),
            page=payload.get("page", 1), page_size=payload.get("page_size", 10),
            active_version=get_active_version_code(),
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/library-transfer/select-ids")
def select_library_transfer_ids(payload: dict, db: Session = Depends(get_db)):
    """Read only stable IDs when selecting all results across pages."""
    if set(payload) - {"filters"}:
        raise HTTPException(status_code=400, detail="全选筛选结果参数无效")
    try:
        ids = select_library_question_ids(
            db, filters=payload.get("filters"), active_version=get_active_version_code(),
        )
        return {"ids": ids, "total": len(ids)}
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/library-transfer/export")
@serialize_asset_lifecycle
def export_library_transfer(payload: dict, db: Session = Depends(get_db)):
    """Download a self-contained sharing archive from one database snapshot."""
    if set(payload) - {"source_keywords", "question_ids"}:
        raise HTTPException(status_code=400, detail="题库分享导出参数无效")
    if "question_ids" in payload and not isinstance(payload["question_ids"], list):
        raise HTTPException(status_code=400, detail="勾选题目须为 ID 列表")
    workspace = None
    try:
        transfer_root = SYSTEM_GENERATED_DIR / "library_transfer"
        transfer_root.mkdir(parents=True, exist_ok=True)
        workspace = Path(tempfile.mkdtemp(prefix="export-", dir=transfer_root))
        archive = workspace / "library.zip"
        summary = export_library_zip(
            db, archive, uploads_dir=Path(UPLOAD_DIR),
            source_keywords=payload.get("source_keywords", []),
            question_ids=payload.get("question_ids"),
            active_version=get_active_version_code(),
        )
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return FileResponse(
            archive, media_type="application/zip",
            filename=f"MathBank-{summary['question_count']}questions-{timestamp}.zip",
            headers={"Cache-Control": "no-store"},
            background=BackgroundTask(shutil.rmtree, workspace, ignore_errors=True),
        )
    except Exception as exc:
        if workspace is not None:
            shutil.rmtree(workspace, ignore_errors=True)
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise HTTPException(status_code=500, detail="题库分享包生成失败，请检查图片文件和本地存储空间。") from exc


_LIBRARY_TRANSFER_TASKS = None
_LIBRARY_TRANSFER_TASKS_LOCK = threading.Lock()
_LIBRARY_TRANSFER_UPLOAD_ROUTER = create_library_transfer_upload_router(
    lambda: SYSTEM_GENERATED_DIR / "library_transfer_uploads",
)


def _sharing_backup():
    try:
        return create_full_backup(
            database_path=Path(DATABASE_PATH), uploads_dir=Path(UPLOAD_DIR),
            metadata_path=DATA_BACKUP_DIR / "custom_metadata.json",
            output_dir=DATA_BACKUP_DIR / "snapshots", retention=None, allow_missing_uploads=True,
        )
    except Exception as exc:
        raise TransferTaskError("backup", "导入前自动备份失败，尚未导入题目。请检查备份目录、存储空间和现有图片。") from exc


def _sharing_post_commit_export():
    try:
        if IS_TESTING:
            export_database_to_files()
        else:
            DATABASE_EXPORT_QUEUE.request(operation="library_transfer")
    except Exception as exc:
        # A derived export failure must never invite a second append.
        log_transfer_error("post-commit", "import", "database_export", exc)


def _check_library_import_storage(prepared):
    # Do this before the full backup and any destination image/SQL writes.
    # A readonly input image directory is sufficient for export/text-only ZIPs.
    check_database_write_access(Path(DATABASE_PATH))
    if prepared.summary["image_count"]:
        check_directory_access(Path(UPLOAD_DIR), label="题目图片目录（static/uploads）")


def _run_library_import_task(directory, progress, *, confirm_repeat_sha256=None):
    from mathbank.database import SessionLocal

    archive = directory / "input.zip"
    with prepare_library_import(archive, workspace_dir=directory / "prepared", progress=progress) as prepared:
        # The upload, validation and fingerprint preparation hold neither lock.
        # Keep a consistent backup and import under the mutation locks.
        progress("waiting")
        with ASSET_LIFECYCLE_LOCK, _METADATA_SAVE_LOCK:
            _library_transfer_tasks().check_import(
                prepared.archive_sha256, confirm_repeat_sha256, current_task_id=directory.name,
            )
            _check_library_import_storage(prepared)
            import_version = get_active_version_code()
            progress("backup")
            backup_path = _sharing_backup()
            backup_warnings = backup_asset_warnings(backup_path)
            progress("backup", current=1, total=1, result={
                "backup_path": str(backup_path), "active_version_code": import_version,
                "backup_warnings": backup_warnings,
            })
            with SessionLocal() as db:
                result = import_library_zip(
                    db, archive, uploads_dir=Path(UPLOAD_DIR), active_version=import_version,
                    prepared=prepared, progress=progress,
                )
    _sharing_post_commit_export()
    return {"imported_count": result["imported_count"], "image_count": result["image_count"],
            "backup_path": str(backup_path), "active_version_code": import_version,
            "backup_warnings": backup_warnings}


def _run_library_export_task(directory, payload, progress):
    from mathbank.database import SessionLocal

    progress("waiting")
    with ASSET_LIFECYCLE_LOCK, _METADATA_SAVE_LOCK, SessionLocal() as db:
        result = export_library_zip(
            db, directory / "library.zip", uploads_dir=Path(UPLOAD_DIR),
            source_keywords=payload.get("source_keywords", []), question_ids=payload.get("question_ids"),
            active_version=get_active_version_code(), progress=progress,
        )
    return {"question_count": result["question_count"], "image_count": result["image_count"],
            "download_url": f"/api/library-transfer/tasks/{directory.name}/download"}


def _lookup_library_import(archive_sha256):
    from mathbank.database import LibraryImportReceipt, SessionLocal

    with SessionLocal() as db:
        return db.get(LibraryImportReceipt, archive_sha256) is not None


def _library_transfer_tasks():
    global _LIBRARY_TRANSFER_TASKS
    root = SYSTEM_GENERATED_DIR / "library_transfer_tasks"
    with _LIBRARY_TRANSFER_TASKS_LOCK:
        if _LIBRARY_TRANSFER_TASKS is not None and _LIBRARY_TRANSFER_TASKS.root != root:
            # Isolated API tests replace the root without sharing sessions.
            _LIBRARY_TRANSFER_TASKS.close()
            _LIBRARY_TRANSFER_TASKS = None
        if _LIBRARY_TRANSFER_TASKS is None:
            _LIBRARY_TRANSFER_TASKS = LibraryTransferTasks(
                root, run_import=_run_library_import_task, run_export=_run_library_export_task,
                lookup_import=_lookup_library_import,
            )
        return _LIBRARY_TRANSFER_TASKS


def _receive_library_archive(file, archive):
    if Path(file.filename or "").suffix.lower() != ".zip":
        raise HTTPException(status_code=400, detail="请选择本题库导出功能生成的 ZIP 分享包。")
    digest, size = hashlib.sha256(), 0
    with archive.open("xb") as output:
        harden_private_path(archive)
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_LIBRARY_ARCHIVE_BYTES:
                raise HTTPException(status_code=413, detail="题库分享包不能超过 512 MiB，请按来源分批导出。")
            digest.update(chunk)
            output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    return digest.hexdigest()


def _transfer_task_http_error(exc):
    if isinstance(exc, TransferTaskConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, TransferTaskQueueFull):
        return HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "2"})
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    log_transfer_error("request", "sharing", "submission", exc)
    error = transfer_error(exc)
    return HTTPException(status_code=500, detail=error["message"])


def _library_import_conflict_response(exc):
    if isinstance(exc, RepeatLibraryImport):
        return JSONResponse(exc.details(), status_code=409, headers={"Cache-Control": "no-store"})
    if isinstance(exc, SynchronousImportInProgress):
        return JSONResponse({"code": "import_in_progress", "detail": str(exc)}, status_code=409,
                            headers={"Cache-Control": "no-store"})
    if exc.active_task_id:
        return JSONResponse(
            {"detail": str(exc), "active_task_id": exc.active_task_id, "code": "active_import"},
            status_code=409, headers={"Cache-Control": "no-store"},
        )
    raise _transfer_task_http_error(exc) from exc


@_LIBRARY_TRANSFER_UPLOAD_ROUTER.post("/api/library-transfer/tasks/import")
def start_library_import_task(
    file: UploadFile = File(...), client_request_id: str = Form(...),
    confirm_repeat_sha256: Optional[str] = Form(None),
):
    try:
        task_id = normalize_transfer_task_id(client_request_id)
        tasks = _library_transfer_tasks()
        with tasks.upload_workspace() as workspace:
            archive = workspace / "upload.zip"
            digest = _receive_library_archive(file, archive)
            result, created = tasks.submit_import(task_id, archive, digest,
                                                  confirm_repeat_sha256=confirm_repeat_sha256, retain_repeat=True)
        return JSONResponse(result, status_code=202 if created else 200, headers={"Cache-Control": "no-store"})
    except HTTPException:
        raise
    except TransferTaskConflict as exc:
        return _library_import_conflict_response(exc)
    except Exception as exc:
        raise _transfer_task_http_error(exc) from exc
    finally:
        try:
            file.file.close()
        except OSError:
            pass


@app.post("/api/library-transfer/tasks/{task_id}/confirm-import")
def confirm_library_import_task(task_id: str):
    try:
        result, created = _library_transfer_tasks().confirm_repeat(task_id)
        return JSONResponse(result, status_code=202 if created else 200, headers={"Cache-Control": "no-store"})
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail="分享包暂存已失效，请重新选择并上传 ZIP。") from exc
    except TransferTaskConflict as exc:
        return _library_import_conflict_response(exc)
    except Exception as exc:
        raise _transfer_task_http_error(exc) from exc


@app.delete("/api/library-transfer/tasks/{task_id}/confirm-import", status_code=204)
def cancel_library_import_confirmation(task_id: str):
    try:
        _library_transfer_tasks().cancel_repeat(task_id)
    except Exception as exc:
        raise _transfer_task_http_error(exc) from exc


@app.post("/api/library-transfer/tasks/export")
def start_library_export_task(payload: dict):
    try:
        if set(payload) - {"client_request_id", "source_keywords", "question_ids"}:
            raise ValueError("题库分享导出参数无效")
        task_id = normalize_transfer_task_id(payload.get("client_request_id"))
        options = {key: value for key, value in payload.items() if key != "client_request_id"}
        if "question_ids" in options:
            ids = options["question_ids"]
            if (not isinstance(ids, list) or not 0 < len(ids) <= MAX_LIBRARY_QUESTIONS
                    or any(type(value) is not int or not 1 <= value <= 2**63 - 1 for value in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError("勾选题目须为不重复的正整数 ID 列表")
        keywords = options.get("source_keywords", [])
        if (not isinstance(keywords, list) or len(keywords) > 50
                or any(not isinstance(value, str) or not value.strip() or len(value) > 200 for value in keywords)):
            raise ValueError("来源筛选最多支持 50 个非空关键词")
        result, created = _library_transfer_tasks().submit_export(task_id, options)
        return JSONResponse(result, status_code=202 if created else 200, headers={"Cache-Control": "no-store"})
    except Exception as exc:
        raise _transfer_task_http_error(exc) from exc


@app.get("/api/library-transfer/tasks/{task_id}")
def get_library_transfer_task(task_id: str):
    try:
        result = _library_transfer_tasks().get(task_id)
    except Exception as exc:
        raise _transfer_task_http_error(exc) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="未找到题库分享任务")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.get("/api/library-transfer/tasks/{task_id}/download")
def download_library_transfer_task(task_id: str):
    try:
        archive, summary = _library_transfer_tasks().download(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="未找到题库分享任务") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail="导出文件已不存在，请重新导出") from exc
    except Exception as exc:
        raise _transfer_task_http_error(exc) from exc
    return FileResponse(
        archive, media_type="application/zip",
        filename=f"MathBank-{summary.get('question_count', 0)}questions-{task_id}.zip",
        headers={"Cache-Control": "no-store"},
    )


@_LIBRARY_TRANSFER_UPLOAD_ROUTER.post("/api/library-transfer/import")
def import_library_transfer(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    confirm_repeat_sha256: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    """Validate and append; a previously imported archive needs confirmation."""
    workspace = None
    try:
        transfer_root = SYSTEM_GENERATED_DIR / "library_transfer"
        transfer_root.mkdir(parents=True, exist_ok=True)
        workspace = Path(tempfile.mkdtemp(prefix="import-", dir=transfer_root))
        archive = workspace / "library.zip"
        digest = _receive_library_archive(file, archive)
        tasks = _library_transfer_tasks()
        # Invalid packages must fail before any backup or destination write.
        with tasks.reserve_synchronous_import(digest, confirm_repeat_sha256), \
                prepare_library_import(archive, workspace_dir=workspace) as prepared:
            with ASSET_LIFECYCLE_LOCK, _METADATA_SAVE_LOCK:
                if prepared.archive_sha256 != digest:
                    raise ValueError("分享包在接收后发生变化，请重新选择文件。")
                _check_library_import_storage(prepared)
                import_version = get_active_version_code()
                backup_path = _sharing_backup()
                backup_warnings = backup_asset_warnings(backup_path)
                result = import_library_zip(
                    db, archive, uploads_dir=Path(UPLOAD_DIR), active_version=import_version,
                    prepared=prepared,
                )
        # The module has committed. Follow-up exports cannot turn a successful
        # append into an error that invites an accidental second import.
        schedule_database_export(background_tasks, operation="library_transfer")
        return {
            "status": "success", "imported_count": result["imported_count"],
            "image_count": result["image_count"], "backup_path": str(backup_path),
            "active_version_code": import_version,
            "backup_warnings": backup_warnings,
        }
    except HTTPException:
        raise
    except TransferTaskConflict as exc:
        return _library_import_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        log_transfer_error("synchronous", "import", "importing", exc)
        error = transfer_error(exc)
        raise HTTPException(status_code=500, detail=error["message"]) from exc
    finally:
        if workspace is not None:
            shutil.rmtree(workspace, ignore_errors=True)
        try:
            file.file.close()
        except OSError:
            pass


app.include_router(_LIBRARY_TRANSFER_UPLOAD_ROUTER)

app.include_router(create_agent_router(
    database_path=lambda: DATABASE_PATH,
    uploads_dir=lambda: UPLOAD_DIR,
    metadata_path=lambda: Path(METADATA_FILE),
    active_version_code=lambda: get_active_version_code(),
))


@app.get("/api/questions")
def list_questions(
    q: str = None,
    search: str = None,
    search_rule: Optional[List[str]] = Query(None),
    compulsory: str = None,
    category_compulsory: str = None,
    chapter: str = None,
    category_chapter: str = None,
    knowledge: str = None,
    category_knowledge: str = None,
    include_sub_knowledge: bool = False,
    sub_knowledge: Optional[List[str]] = Query(None),
    sub_knowledge_mode: str = "any",
    knowledge_point_codes: Optional[List[str]] = Query(None),
    knowledge_point_mode: str = "any",
    knowledge_point_role: str = "main",
    knowledge_point_status: str = "all",
    knowledge_point_unlabeled: bool = False,
    qtype: str = None,
    question_type: str = None,
    difficulty: str = None,
    source: str = None,
    page: Optional[int] = None,
    page_size: int = 20,
    sort: str = "desc",
    db: Session = Depends(get_db)
):
    search_q = q or search
    comp_val = compulsory or category_compulsory
    chap_val = chapter or category_chapter
    know_val = knowledge or category_knowledge
    type_val = qtype or question_type

    # Pin the DB and the effective textbook version together, then release the
    # settings lock before the potentially longer text search.
    with _METADATA_SAVE_LOCK:
        read_snapshot = QuestionReadSnapshot(db)
        active_version = get_active_version_code()
    try:
        query = db.query(Question)
        if page is not None:
            query = query.options(*question_summary_load_options())
        else:
            # Legacy consumers of the unpaginated API retain full evidence.
            query = query.options(
                selectinload(Question.curriculum_mappings).selectinload(QuestionCurriculum.sub_knowledge_rows),
                selectinload(Question.knowledge_points),
            )

        from mathbank.question_ordering import library_list_order
        from mathbank.question_search import (
            apply_question_search, apply_question_search_rules, decode_question_search_rule,
            MAX_SEARCH_RULES,
        )

        query = apply_question_search(query, search_q, order_plan=read_snapshot.order_plan)
        try:
            if search_rule and len(search_rule) > MAX_SEARCH_RULES:
                raise ValueError(f"最多可添加 {MAX_SEARCH_RULES} 条关键词条件")
            query = apply_question_search_rules(query, [decode_question_search_rule(rule) for rule in search_rule or []])
            paths = [json.loads(path) for path in (sub_knowledge or [])]
            query = apply_curriculum_filters(
                query, comp_val, chap_val, know_val,
                include_sub_knowledge=include_sub_knowledge,
                sub_knowledge=paths, sub_knowledge_mode=sub_knowledge_mode,
            )
            query = apply_knowledge_point_filters(
                query, knowledge_point_codes or [], match_mode=knowledge_point_mode,
                role_scope=knowledge_point_role, status_scope=knowledge_point_status,
                unlabeled=knowledge_point_unlabeled,
            )
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if type_val:
            query = query.filter(Question.question_type == type_val)
        if difficulty:
            query = query.filter(Question.difficulty == difficulty)
        if source:
            query = query.filter(Question.source.like(f"%{source}%"))

        descending = str(sort).lower() != "asc"
        if page is not None:
            result = page_questions(
                query, read_snapshot, page=page, page_size=page_size,
                descending=descending, single_scan=bool(search_rule or str(search_q or "").strip()),
            )
            questions = result.items
        else:
            questions = query.order_by(*library_list_order(
                db, descending=descending, order_plan=read_snapshot.order_plan)).all()
        refs_by_id = reference_payloads(db, questions, read_snapshot=read_snapshot)
        seq_map = read_snapshot.sequences([item.id for item in questions])
        items = [
            {**item.to_summary_dict(active_version, compact_knowledge_points=page is not None),
             "question_references": refs_by_id.get(item.id, []),
             "seq_num": seq_map.get(item.id), "version_code": active_version,
             "active_version_code": active_version}
            for item in questions
        ]
        if page is None:
            return items
        return {
            "items": items, "total": result.total, "page": result.page,
            "page_size": result.page_size, "total_pages": result.total_pages,
        }
    finally:
        read_snapshot.close()

def _duplicate_payload_list(value, *, field_name: str, max_items: int = 50):
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} 格式无效") from exc
    if not isinstance(value, list):
        raise ValueError(f"{field_name} 必须是数组")
    if len(value) > max_items:
        raise ValueError(f"{field_name} 数量超过 {max_items} 项")
    return value


def _duplicate_input_from_payload(item: dict) -> QuestionDuplicateInput:
    content = normalize_fillin_macro(str(item.get("content") or ""))
    if not content.strip():
        raise ValueError("题干内容不能为空")
    if len(content) > 200_000:
        raise ValueError("单题题干过长")
    answer_markdown = str(item.get("answer_markdown") or "")
    if len(answer_markdown) > 500_000:
        raise ValueError("单题解析过长")
    image_paths = [
        str(path or "").strip()
        for path in _duplicate_payload_list(
            item.get("image_paths"), field_name="image_paths"
        )
        if str(path or "").strip()
    ]
    content_assets = _duplicate_payload_list(
        item.get("content_tikz_assets"),
        field_name="content_tikz_assets",
    )
    answer_assets = _duplicate_payload_list(
        item.get("answer_tikz_assets"),
        field_name="answer_tikz_assets",
    )
    legacy_reference = str(item.get("tikz_reference_image_path") or "").strip()
    hidden_references = {legacy_reference}
    for asset in [*content_assets, *answer_assets]:
        if isinstance(asset, dict):
            hidden_references.add(str(asset.get("reference_image_path") or "").strip())
    hidden_references.discard("")
    evidence_image_paths = [
        path for path in image_paths if path not in hidden_references
    ]
    visible_paths = select_visible_question_images(
        content,
        answer_markdown,
        evidence_image_paths,
        content_assets,
        review=str(item.get("review") or ""),
    )
    return QuestionDuplicateInput(
        content=content,
        answer_markdown=answer_markdown,
        question_type=str(item.get("question_type") or ""),
        visible_image_signatures=build_visible_image_signatures(
            visible_paths,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
        ),
        tikz_signatures=build_tikz_signatures(
            content_assets,
            str(item.get("tikz_code") or ""),
        ),
        answer_asset_signatures=(
            build_visible_image_signatures(
                select_answer_images(
                    answer_markdown,
                    evidence_image_paths,
                    answer_assets,
                ),
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            )
            + build_tikz_signatures(answer_assets)
        ),
    )


def _prompt_visible_image_paths(question: Question) -> list[str]:
    return select_visible_question_images(
        question.content or "",
        question.answer_markdown or "",
        question.display_image_paths,
        question.content_tikz_assets,
        review=question.review or "",
    )


@app.post("/api/questions/check-duplicates")
def check_question_duplicates(payload: dict, db: Session = Depends(get_db)):
    """Check only when a teacher initiates a save/import; never during parsing."""

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="查重请求格式无效")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=400, detail="items 必须是非空题目数组")
    if len(items) > 500:
        raise HTTPException(status_code=400, detail="单次最多查重 500 道题")
    max_candidates = max(1, min(int(payload.get("max_candidates") or 5), 10))

    try:
        prepared = []
        total_content_size = 0
        for index, raw_item in enumerate(items):
            if not isinstance(raw_item, dict):
                raise ValueError(f"第 {index + 1} 道题格式无效")
            duplicate_input = _duplicate_input_from_payload(raw_item)
            total_content_size += len(duplicate_input.content) + len(
                duplicate_input.answer_markdown
            )
            if total_content_size > 5_000_000:
                raise ValueError("本次查重内容总量过大")
            exclude_id = raw_item.get("exclude_id")
            if exclude_id not in (None, ""):
                exclude_id = int(exclude_id)
                if exclude_id <= 0:
                    raise ValueError("exclude_id 必须是正整数")
            else:
                exclude_id = None
            client_key = str(raw_item.get("client_key") or index)
            if len(client_key) > 128:
                raise ValueError("client_key 过长")
            prepared.append(
                {
                    "client_key": client_key,
                    "exclude_id": exclude_id,
                    "input": duplicate_input,
                    "fingerprint": build_question_fingerprint(duplicate_input),
                }
            )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        fingerprints = [item["fingerprint"] for item in prepared]
        batch_matches, batch_diagnostics = batch_local_matches(fingerprints)
        candidate_cache = {}
        raw_results = []
        all_candidate_ids = set()
        truncated_recall_band_count = 0
        for index, item in enumerate(prepared):
            recall_diagnostics = {}
            candidates = find_indexed_candidates(
                db,
                item["fingerprint"],
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
                exclude_id=item["exclude_id"],
                limit=max_candidates,
                fingerprint_cache=candidate_cache,
                diagnostics=recall_diagnostics,
            )
            truncated_recall_band_count += int(
                recall_diagnostics.get("truncated_band_count") or 0
            )
            all_candidate_ids.update(candidate.question.id for candidate in candidates)
            raw_results.append((index, item, candidates))
        seq_map = get_seq_mapping(db, all_candidate_ids)
        rank = {"exact": 3, "probable": 2, "possible_variant": 1, "none": 0}
        response_items = []
        for index, item, candidates in raw_results:
            candidate_payloads = []
            levels = []
            needs_visual_review = False
            for candidate in candidates:
                comparison = candidate.comparison.to_dict()
                levels.append(comparison["level"])
                needs_visual_review = (
                    needs_visual_review or comparison["needs_visual_review"]
                )
                question = candidate.question
                content_preview = str(question.content or "")[:500]
                candidate_images = _prompt_visible_image_paths(question)
                candidate_payloads.append(
                    {
                        "id": question.id,
                        "seq_num": seq_map.get(question.id),
                        "content": content_preview,
                        "content_truncated": len(str(question.content or "")) > 500,
                        "source": question.source or "",
                        "question_type": question.question_type or "",
                        "has_answer": bool((question.answer_markdown or "").strip()),
                        "image_paths": candidate_images[:4],
                        "image_count": len(candidate_images),
                        "snapshot_hash": candidate.fingerprint.content_revision_hash,
                        **comparison,
                    }
                )
            local_payloads = []
            for local_match in batch_matches.get(index, []):
                other_index = int(local_match["other_index"])
                local_payload = {
                    **local_match,
                    "other_client_key": prepared[other_index]["client_key"],
                }
                local_payloads.append(local_payload)
                levels.append(str(local_match["level"]))
                needs_visual_review = (
                    needs_visual_review
                    or bool(local_match.get("needs_visual_review"))
                )
            level = max(levels, key=lambda value: rank.get(value, 0)) if levels else "none"
            response_items.append(
                {
                    "client_key": item["client_key"],
                    "snapshot_hash": item["fingerprint"].content_revision_hash,
                    "level": level,
                    "candidates": candidate_payloads,
                    "batch_matches": local_payloads,
                    "needs_visual_review": needs_visual_review,
                }
            )
        status = duplicate_index_status(db)
        if truncated_recall_band_count:
            status = {
                **status,
                "ready": False,
                "warning": (
                    "近似候选分桶过宽，已为保持速度停止扩展；"
                    "本次结果可能不完整。"
                ),
            }
        if not batch_diagnostics.get("index_complete", True):
            status = {
                **status,
                "ready": False,
                "warning": "批内近似候选过多，结果可能不完整",
            }
        return {
            "status": "success",
            "index": status,
            "batch_diagnostics": batch_diagnostics,
            "items": response_items,
        }
    except Exception as exc:
        db.rollback()
        print(
            "[Duplicate Check] Failed "
            f"(type={type(exc).__name__}); saving remains available."
        )
        raise HTTPException(status_code=503, detail="查重暂不可用，可选择继续保存") from exc


@app.get("/api/questions/association-candidates")
def list_association_candidates(
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1),
    exclude_id: Optional[int] = Query(None, ge=1),
    seq_num: Optional[int] = Query(None, ge=1),
    question_id: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
):
    result = find_association_candidates(
        db, q=q, page=page, page_size=page_size, exclude_id=exclude_id,
        seq_num=seq_num, question_id=question_id,
    )
    sequences = get_seq_mapping(db, [item["id"] for item in result["items"]])
    for item in result["items"]:
        item["seq_num"] = sequences.get(item["id"])
    return result


@app.get("/api/questions/{question_id}")
def get_question(question_id: int, db: Session = Depends(get_db)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="未找到对应的题目")
    seq_map = get_seq_mapping(db, [q.id])
    q_dict = q.to_dict(get_active_version_code())
    q_dict["question_references"] = reference_payloads(db, [q]).get(q.id, [])
    q_dict["version_code"] = get_active_version_code()
    q_dict["active_version_code"] = get_active_version_code()
    q_dict["curriculum_mappings"] = [mapping.to_dict() for mapping in q.curriculum_mappings]
    q_dict["seq_num"] = seq_map.get(q.id)
    return q_dict

def normalize_fillin_macro(text: str) -> str:
    """Normalize proven blank lines; preserve literal TeX, subscripts and macros.

    Keep the legacy callable available to internal tools; new math-shell
    handling lives in the shared backend module and never migrates old rows.
    """
    if not text or not isinstance(text, str):
        return text or ""
    spans = []

    def escaped(position):
        previous = position - 1
        while previous >= 0 and text[previous] == "\\":
            previous -= 1
        return (position - previous - 1) % 2 == 1

    def covered(position):
        return any(start <= position < end for start, end, _ in spans)

    def group_end(position):
        stack = ["]" if text[position] == "[" else "}"]
        for index in range(position + 1, len(text)):
            if escaped(index):
                continue
            char = text[index]
            if char in "[{":
                stack.append("]" if char == "[" else "}")
            elif char in "]}":
                if char != stack[-1]:
                    return len(text)
                stack.pop()
                if not stack:
                    return index + 1
        return len(text)

    # Code/HTML literals, links, URLs and asset paths cannot supply blank lines.
    literal = re.compile(
        r"<(?P<literal_tag>code|pre|mathbank-math)\b[^>]*>[\s\S]*?</(?P=literal_tag)\s*>|<!--[\s\S]*?(?:-->|\Z)|"
        r"!?\[[^\]\n]*\]\([^\n)]*\)|(?:https?|ftp)://[^\s<>\"']+|"
        r"</?[A-Za-z][A-Za-z0-9:_-]*(?:\s+[^<>]*|/?)>", re.IGNORECASE)
    spans.extend((m.start(), m.end(), None) for m in literal.finditer(text))
    cursor = 0
    while match := re.search(r"`+|(?m:^[ \t]{0,3}~{3,})", text[cursor:]):
        start, end = cursor + match.start(), cursor + match.end()
        token = match.group().lstrip(" \t")
        if covered(start) or escaped(start):
            cursor = end
            continue
        line_start = text.rfind("\n", 0, start) + 1
        fence = len(token) >= 3 and not text[line_start:start].strip()
        if fence:
            newline = text.find("\n", end)
            body = newline + 1 if newline >= 0 else len(text)
            closing = re.search(r"(?m)^[ \t]{0,3}" + re.escape(token[0]) + "{" + str(len(token)) + r",}[ \t]*(?:\n|\Z)", text[body:])
            end = body + closing.end() if closing else len(text)
        else:
            closing = next((m for m in re.finditer(r"`+", text[end:]) if len(m.group()) == len(token)), None)
            end = end + closing.end() if closing else len(text)
        spans.append((start, end, None))
        cursor = end
    # Conservatively retain Markdown indented code. Lists' own content stays
    # active; four additional columns establish an indented literal block.
    offset, previous_blank, code_start, list_indent = 0, True, None, None
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        leading = re.match(r"[ \t]*", body).group()
        indent = len(leading.expandtabs(4))
        marker = re.match(r"(?:[-+*]|[0-9]{1,9}[.)])[ \t]+", body[len(leading):])
        threshold = list_indent + 4 if list_indent is not None else 4
        if not body.strip():
            previous_blank = True
        elif indent >= threshold and (previous_blank or code_start is not None):
            if code_start is None:
                code_start = offset
            previous_blank = False
        else:
            if code_start is not None:
                spans.append((code_start, offset, None))
                code_start = None
            if marker:
                list_indent = indent + len(marker.group().expandtabs(4))
            elif indent < 4:
                list_indent = None
            previous_blank = False
        offset += len(line)
    if code_start is not None:
        spans.append((code_start, len(text), None))

    environments = re.compile(r"\\begin\s*\{(tikzpicture|verbatim\*?|Verbatim\*?|lstlisting|minted)\}")
    for match in environments.finditer(text):
        if covered(match.start()) or escaped(match.start()):
            continue
        closing = re.search(r"\\end\s*\{" + re.escape(match.group(1)) + r"\}", text[match.end():])
        spans.append((match.start(), match.end() + closing.end() if closing else len(text), None))
    commands = re.compile(r"\\(verb|Verb|lstinline|mintinline|detokenize|texttt|url|path|includegraphics|fillin|underline)(?![A-Za-z])\*?")
    for match in commands.finditer(text):
        if covered(match.start()):
            continue
        name, cursor = match.group(1), match.end()
        while cursor < len(text) and text[cursor] in " \t":
            cursor += 1
        if name in {"verb", "Verb", "lstinline", "mintinline"}:
            if cursor < len(text) and text[cursor] == "[":
                cursor = group_end(cursor)
            if name == "mintinline" and text[cursor:cursor + 1] == "{":
                cursor = group_end(cursor)
            while cursor < len(text) and text[cursor] in " \t":
                cursor += 1
            if cursor < len(text) and not text[cursor].isspace():
                if text[cursor] == "{":
                    end = group_end(cursor)
                else:
                    closing = text.find(text[cursor], cursor + 1)
                    end = closing + 1 if closing >= 0 else len(text)
                spans.append((match.start(), end, None))
            continue
        arguments, end = [], match.end()
        while cursor < len(text) and text[cursor] in "[{":
            stop = group_end(cursor)
            arguments.append((cursor, stop))
            end = stop
            cursor = stop
            while cursor < len(text) and text[cursor].isspace():
                cursor += 1
        replacement = None
        if name == "underline" and not escaped(match.start()) and len(arguments) == 1:
            left, right = arguments[0]
            if text[left] == "{" and text[right - 1:right] == "}":
                inner = text[left + 1:right - 1]
                blank = re.fullmatch(r"(?:\s|_|\\_|~|\\(?:quad|qquad|strut)|\\hspace\{[0-9.]+(?:cm|mm|pt|em|ex|in)\})*", inner)
                if blank:
                    replacement = r"\fillin"
        # Preserve explicit fillin parameters/braces and nonblank underline.
        spans.append((match.start(), end, replacement))

    # An underscore inside a real subscript group is not an inferred blank.
    stack = []
    for index, char in enumerate(text):
        if char not in "{}" or escaped(index) or covered(index):
            continue
        if char == "{":
            stack.append((index, index > 0 and text[index - 1] == "_" and not escaped(index - 1)))
        elif stack:
            start, is_subscript = stack.pop()
            if is_subscript:
                spans.append((start + 1, index, None))
    spans.extend((start + 1, len(text), None) for start, is_subscript in stack if is_subscript)

    def normalize_segment(segment, base):
        def blank(match):
            start, end = base + match.start(), base + match.end()
            if escaped(start):
                return match.group()
            left = text[start - 1:start]
            right = text[end:end + 1]
            if re.fullmatch(r"[A-Za-z0-9_\u0370-\u03ff]", left) or re.fullmatch(r"[A-Za-z0-9_\u0370-\u03ff]", right):
                return match.group()
            if match.group().startswith("\\") and len(match.group()) < 6:
                # Single/double escaped glyphs need a declared value slot. This
                # covers the real textbook S_n = \_ without guessing literal _.
                before = text[max(0, start - 24):start].rstrip()
                after = text[end:]
                if not re.search(r"(?:=|为|是|等于|填写)\s*$", before) or not re.match(r"\s*(?:\$|\\[)\]]|[。，,；;.!?！？]|\Z)", after):
                    return match.group()
            return r"\fillin"
        return re.sub(r"(?:\\_)+|_{3,}", blank, segment)

    result, cursor = [], 0
    for start, end, replacement in sorted(spans, key=lambda row: (row[0], -row[1])):
        if start < cursor:
            continue
        result.append(normalize_segment(text[cursor:start], cursor))
        result.append(text[start:end] if replacement is None else replacement)
        cursor = end
    result.append(normalize_segment(text[cursor:], cursor))
    from mathbank.fillin import normalize_fillin_math_wrappers
    from mathbank.fillin_placeholders import normalize_fillin_placeholder_clusters
    return normalize_fillin_placeholder_clusters(normalize_fillin_math_wrappers("".join(result)))


def committed_question_response(
    db: Session,
    db_question: Question,
    question_id: int,
    *,
    operation: str,
) -> dict:
    """Serialize a committed write without ever misreporting it as failed."""

    try:
        db.refresh(db_question)
        seq_map = get_seq_mapping(db, [question_id])
        question = db_question.to_dict(get_active_version_code())
        question["question_references"] = reference_payloads(db, [db_question]).get(question_id, [])
        question["version_code"] = get_active_version_code()
        question["active_version_code"] = get_active_version_code()
        question["seq_num"] = seq_map.get(question_id)
        return {"status": "success", "question": question}
    except Exception as exc:
        # The durable transaction is already complete.  End any failed read
        # transaction and return enough identity for the client to continue;
        # a later list/detail refresh can obtain the full representation.
        try:
            db.rollback()
        except Exception:
            pass
        print(
            f"[Question Write] Post-commit {operation} response degraded "
            f"(type={type(exc).__name__})."
        )
        return {"status": "success", "question": {"id": question_id}}


def prepare_question_assets(
    content: str,
    answer_markdown: str,
    image_paths: str,
    content_tikz_assets: Optional[str],
    tikz_reference_image_path: str,
    answer_tikz_assets: str,
    tikz_code: str = "",
    *,
    review: str = "",
    promotion_log: list[tuple[Path, Path]],
    path_map: dict[str, str] | None = None,
) -> tuple[
    str,
    str,
    list[str],
    str,
    str,
    list[dict[str, str]],
    list[dict[str, str]],
]:
    """Promote and validate all visible and AI-only assets in one policy path."""

    parsed_img_paths = json.loads(image_paths) if image_paths else []
    if not isinstance(parsed_img_paths, list):
        raise AssetSecurityError("image_paths 必须是插图路径数组。")
    parsed_img_paths.extend(embedded_question_assets(review))
    parsed_img_paths.extend(structured_question_assets(
        content_tikz_assets, answer_tikz_assets,
        legacy_reference=tikz_reference_image_path,
    ))
    replacements: dict[str, str] = {}
    content, answer_markdown, parsed_img_paths = promote_question_temp_assets(
        content,
        answer_markdown,
        parsed_img_paths,
        promotion_log=promotion_log,
        path_map=replacements,
    )
    if path_map is not None:
        path_map.update(replacements)
    content_tikz_assets = rewrite_structured_asset_paths(content_tikz_assets, replacements)
    answer_tikz_assets = rewrite_structured_asset_paths(answer_tikz_assets, replacements)
    tikz_reference_image_path = replacements.get(tikz_reference_image_path, tikz_reference_image_path)
    parsed_img_paths = normalize_upload_asset_references(
        parsed_img_paths,
        uploads_dir=UPLOAD_DIR,
        url_prefix=UPLOAD_DIR_REL,
    )
    parsed_answer_tikz_assets = normalize_answer_tikz_assets(
        answer_tikz_assets,
        allowed_image_paths=parsed_img_paths,
        uploads_dir=UPLOAD_DIR,
        url_prefix=UPLOAD_DIR_REL,
    )
    if content_tikz_assets is None:
        # Compatibility for clients and existing drafts created before v5.
        parsed_content_tikz_assets: list[dict[str, str]] = []
        parsed_tikz_code = str(tikz_code or "").strip()
        parsed_tikz_reference_image_path = normalize_optional_upload_asset_reference(
            tikz_reference_image_path,
            allowed_image_paths=parsed_img_paths,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
        )
    else:
        parsed_content_tikz_assets = normalize_content_tikz_assets(
            content_tikz_assets,
            allowed_image_paths=parsed_img_paths,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
        )
        first_content_asset = (
            parsed_content_tikz_assets[0] if parsed_content_tikz_assets else {}
        )
        parsed_tikz_code = str(first_content_asset.get("tikz_code") or "")
        parsed_tikz_reference_image_path = str(
            first_content_asset.get("reference_image_path") or ""
        )
    return (
        content,
        answer_markdown,
        parsed_img_paths,
        parsed_tikz_code,
        parsed_tikz_reference_image_path,
        parsed_content_tikz_assets,
        parsed_answer_tikz_assets,
    )


def build_prepared_question_fingerprint(
    *,
    content: str,
    answer_markdown: str,
    question_type: str,
    image_paths: list[str],
    content_tikz_assets: list[dict[str, str]],
    answer_tikz_assets: list[dict[str, str]],
    tikz_code: str,
    tikz_reference_image_path: str,
    review: str = "",
):
    hidden_references = {str(tikz_reference_image_path or "").strip()}
    for asset in [*content_tikz_assets, *answer_tikz_assets]:
        if isinstance(asset, dict):
            hidden_references.add(str(asset.get("reference_image_path") or "").strip())
    hidden_references.discard("")
    registered_visible_paths = [
        path for path in image_paths if path not in hidden_references
    ]
    visible_paths = select_visible_question_images(
        content,
        answer_markdown,
        registered_visible_paths,
        content_tikz_assets,
        review=review,
    )
    return build_question_fingerprint(
        QuestionDuplicateInput(
            content=content,
            answer_markdown=answer_markdown,
            question_type=question_type,
            visible_image_signatures=build_visible_image_signatures(
                visible_paths,
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            ),
            tikz_signatures=build_tikz_signatures(
                content_tikz_assets,
                tikz_code,
            ),
            answer_asset_signatures=(
                build_visible_image_signatures(
                    select_answer_images(
                        answer_markdown,
                        image_paths,
                        answer_tikz_assets,
                    ),
                    uploads_dir=UPLOAD_DIR,
                    url_prefix=UPLOAD_DIR_REL,
                )
                + build_tikz_signatures(answer_tikz_assets)
            ),
        )
    )


def duplicate_review_required_response(
    db: Session,
    *,
    fingerprint,
    question_ids: list[int],
    message: str,
    code: str = "duplicate_review_required",
):
    questions = db.query(Question).filter(Question.id.in_(question_ids)).all()
    seq_map = get_seq_mapping(db, question_ids)
    return JSONResponse(
        status_code=409,
        content={
            "status": "error",
            "code": code,
            "message": message,
            "snapshot_hash": fingerprint.content_revision_hash,
            "candidates": [
                {
                    "id": question.id,
                    "seq_num": seq_map.get(question.id),
                    "content": str(question.content or "")[:500],
                    "content_truncated": len(str(question.content or "")) > 500,
                    "source": question.source or "",
                    "question_type": question.question_type or "",
                    "image_paths": _prompt_visible_image_paths(question)[:4],
                }
                for question in questions
            ],
        },
    )


@app.post("/api/questions")
@serialize_asset_lifecycle
@serialize_curriculum_write
@project_import_guard(lambda: DOCUMENT_PROJECTS)
def create_question(
    background_tasks: BackgroundTasks,
    content: str = Form(...),
    question_type: str = Form(...),
    category_compulsory: str = Form(""),
    category_chapter: str = Form(""),
    category_knowledge: str = Form(""),
    sub_knowledge: str = Form("[]"),
    knowledge_points: Optional[str] = Form(None),
    expected_version_code: Optional[str] = Form(None),
    difficulty: str = Form(...),
    source: str = Form(""),
    answer_markdown: str = Form(""),
    review: str = Form(""),
    tikz_code: str = Form(""),
    content_tikz_assets: Optional[str] = Form(None),
    tikz_reference_image_path: str = Form(""),
    answer_tikz_assets: str = Form("[]"),
    figure_align: str = Form("right"),
    figure_align_custom: bool = Form(False),
    figure_size: str = Form("auto"),
    image_layouts: str = Form("{}"),
    tags: str = Form(""),
    related_question_id: str = Form(""),
    image_paths: str = Form("[]"),  # JSON array string
    duplicate_snapshot_hash: str = Form(""),
    duplicate_override: str = Form(""),
    import_project_id: str = Form(""),
    import_card_id: str = Form(""),
    import_draft_revision: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    return question_write.create_question(
        sys.modules[__name__],
        background_tasks=background_tasks,
        content=content,
        question_type=question_type,
        category_compulsory=category_compulsory,
        category_chapter=category_chapter,
        category_knowledge=category_knowledge,
        sub_knowledge=sub_knowledge,
        knowledge_points=knowledge_points,
        expected_version_code=expected_version_code,
        difficulty=difficulty,
        source=source,
        answer_markdown=answer_markdown,
        review=review,
        tikz_code=tikz_code,
        content_tikz_assets=content_tikz_assets,
        tikz_reference_image_path=tikz_reference_image_path,
        answer_tikz_assets=answer_tikz_assets,
        figure_align=figure_align,
        figure_align_custom=figure_align_custom,
        figure_size=figure_size,
        image_layouts=image_layouts,
        tags=tags,
        related_question_id=related_question_id,
        image_paths=image_paths,
        duplicate_snapshot_hash=duplicate_snapshot_hash,
        duplicate_override=duplicate_override,
        import_project_id=import_project_id,
        import_card_id=import_card_id,
        import_draft_revision=import_draft_revision,
        db=db,
    )

@app.put("/api/questions/{question_id}")
@serialize_asset_lifecycle
@serialize_curriculum_write
def update_question(
    question_id: int,
    background_tasks: BackgroundTasks,
    content: str = Form(...),
    question_type: str = Form(...),
    category_compulsory: str = Form(""),
    category_chapter: str = Form(""),
    category_knowledge: str = Form(""),
    sub_knowledge: Optional[str] = Form(None),
    knowledge_points: Optional[str] = Form(None),
    expected_version_code: Optional[str] = Form(None),
    difficulty: str = Form(...),
    source: str = Form(""),
    answer_markdown: str = Form(""),
    review: str = Form(""),
    tikz_code: str = Form(""),
    content_tikz_assets: Optional[str] = Form(None),
    tikz_reference_image_path: str = Form(""),
    answer_tikz_assets: str = Form("[]"),
    figure_align: str = Form("right"),
    figure_align_custom: Optional[bool] = Form(None),
    figure_size: Optional[str] = Form(None),
    image_layouts: Optional[str] = Form(None),
    tags: str = Form(""),
    related_question_id: str = Form(""),
    image_paths: str = Form("[]"),
    duplicate_snapshot_hash: str = Form(""),
    duplicate_override: str = Form(""),
    db: Session = Depends(get_db)
):
    return question_write.update_question(
        sys.modules[__name__],
        question_id= question_id,
        background_tasks=background_tasks,
        content=content,
        question_type=question_type,
        category_compulsory=category_compulsory,
        category_chapter=category_chapter,
        category_knowledge=category_knowledge,
        sub_knowledge=sub_knowledge,
        knowledge_points=knowledge_points,
        expected_version_code=expected_version_code,
        difficulty=difficulty,
        source=source,
        answer_markdown=answer_markdown,
        review=review,
        tikz_code=tikz_code,
        content_tikz_assets=content_tikz_assets,
        tikz_reference_image_path=tikz_reference_image_path,
        answer_tikz_assets=answer_tikz_assets,
        figure_align=figure_align,
        figure_align_custom=figure_align_custom,
        figure_size=figure_size,
        image_layouts=image_layouts,
        tags=tags,
        related_question_id=related_question_id,
        image_paths=image_paths,
        duplicate_snapshot_hash=duplicate_snapshot_hash,
        duplicate_override=duplicate_override,
        db=db,
    )

@app.post("/api/questions/{question_id}/figure_align")
def update_question_figure_align(
    question_id: int,
    background_tasks: BackgroundTasks,
    figure_align: str = Form("right"),
    db: Session = Depends(get_db)
):
    db_question = db.query(Question).filter(Question.id == question_id).first()
    if not db_question:
        raise HTTPException(status_code=404, detail="未找到对应的题目")
    if figure_align not in FIGURE_ALIGN_VALUES:
        figure_align = "right"
    db_question.figure_align = figure_align
    db_question.figure_align_custom = True
    db.commit()
    db.refresh(db_question)
    schedule_database_export(background_tasks, operation="update_figure_align")
    return {
        "status": "success",
        "question_id": question_id,
        "figure_align": figure_align,
        "figure_align_custom": True,
    }


@app.post("/api/questions/{question_id}/figure_layout")
def update_question_figure_layout(
    question_id: int,
    background_tasks: BackgroundTasks,
    figure_align: str = Form(...),
    figure_size: str = Form(...),
    db: Session = Depends(get_db),
):
    db_question = db.query(Question).filter(Question.id == question_id).first()
    if not db_question:
        raise HTTPException(status_code=404, detail="未找到对应的题目")
    if figure_align not in FIGURE_ALIGN_VALUES:
        raise HTTPException(status_code=400, detail="无效的插图排版位置")
    figure_size = str(figure_size or "").strip()
    if figure_size not in FIGURE_SIZE_VALUES:
        raise HTTPException(status_code=400, detail="无效的插图尺寸")
    db_question.figure_align = figure_align
    db_question.figure_align_custom = True
    db_question.figure_size = figure_size
    db.commit()
    db.refresh(db_question)
    schedule_database_export(background_tasks, operation="update_figure_layout")
    return {
        "status": "success",
        "question_id": question_id,
        "figure_align": db_question.figure_align,
        "figure_align_custom": True,
        "figure_size": normalize_figure_size(db_question.figure_size),
    }

@app.get("/api/questions/{question_id}/associated")
def get_associated_questions(question_id: int, db: Session = Depends(get_db)):
    q = db.query(Question.id, Question.association_group_id).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="未找到题目")
        
    grp = q.association_group_id
    if not grp or grp.strip() == "":
        return []
        
    associated = db.query(Question).options(*question_summary_load_options()).filter(
        Question.association_group_id == grp,
        Question.id != question_id
    ).all()
    
    seq_map = get_seq_mapping(db, [item.id for item in associated])
    refs_by_id = reference_payloads(db, associated)
    return [{**item.to_summary_dict(get_active_version_code(), compact_knowledge_points=True), "question_references": refs_by_id.get(item.id, []), "seq_num": seq_map.get(item.id)} for item in associated]

@app.post("/api/questions/{question_id}/associate")
def associate_questions_endpoint(
    background_tasks: BackgroundTasks,
    question_id: int,
    target_id: int = Form(...),
    db: Session = Depends(get_db)
):
    q1 = db.query(Question).filter(Question.id == question_id).first()
    q2 = db.query(Question).filter(Question.id == target_id).first()
    if not q1 or not q2:
        raise HTTPException(status_code=404, detail="未找到对应题目")
        
    if q1.id == q2.id:
        raise HTTPException(status_code=400, detail="不能自己和自己关联")
        
    g1 = q1.association_group_id
    g2 = q2.association_group_id
    
    try:
        if not g1 and not g2:
            new_grp = str(uuid.uuid4())
            q1.association_group_id = new_grp
            q2.association_group_id = new_grp
        elif g1 and not g2:
            q2.association_group_id = g1
        elif not g1 and g2:
            q1.association_group_id = g2
        else:
            if g1 != g2:
                db.query(Question).filter(Question.association_group_id == g1).update(
                    {Question.association_group_id: g2}, synchronize_session=False
                )
                q1.association_group_id = g2
                
        db.commit()
        
        # Auto export database to files for Git synchronization and AI referencing (Async Background Task)
        schedule_database_export(background_tasks, operation="associate_questions")
        
        return {"status": "success", "message": "关联成功"}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"关联失败: {str(e)}")

@app.delete("/api/questions/{question_id}/associated")
def remove_association(
    question_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """Remove a question from its association group (bidirectional)."""
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="未找到题目")

    grp = q.association_group_id
    if not grp or grp.strip() == "":
        return {"status": "success", "message": "该题目无关联关系"}

    try:
        # Clear this question's group ID
        q.association_group_id = ""

        # If only one other question remains in the group, clear its group too (no point in a group of one)
        remaining = db.query(Question).filter(
            Question.association_group_id == grp,
            Question.id != question_id
        ).all()

        if len(remaining) == 1:
            remaining[0].association_group_id = ""

        db.commit()
        
        # Auto export database to files for Git synchronization and AI referencing (Async Background Task)
        schedule_database_export(background_tasks, operation="remove_association")
        
        return {"status": "success", "message": "已成功解除所有关联"}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"解除关联失败: {str(e)}")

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
    return METADATA_CACHE.get("curriculum", RENJIAO_A_CURRICULUM)

def load_or_init_metadata():
    global METADATA_CACHE
    default_metadata = build_default_metadata("A")
    
    # Ensure backup directory exists
    os.makedirs(os.path.dirname(METADATA_FILE), exist_ok=True)
    
    if os.path.exists(METADATA_FILE):
        try:
            with open(METADATA_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                # Verify schema
                if isinstance(loaded, dict) and "question_types" in loaded and "difficulties" in loaded and "curriculum" in loaded:
                    # Self-heal metadata file (e.g. add 常规题, update simplified book names)
                    modified = False
                    has_normal = any(d.get("value") == "normal" for d in loaded.get("difficulties", []))
                    if not has_normal:
                        loaded["difficulties"].insert(1, {"value": "normal", "label": "常规题", "color": "text-blue-600 bg-blue-50 border-blue-200"})
                        modified = True
                        
                    curriculum = loaded.get("curriculum", {})
                    mappings = {
                        "选择性必修一": "选修一",
                        "选择性必修二": "选修二",
                        "选择性必修三": "选修三",
                        "必修第一册": "必修一",
                        "必修第二册": "必修二",
                        "必修第三册": "必修三",
                        "必修第四册": "必修四",
                    }
                    new_curriculum = {}
                    for comp, chapters in curriculum.items():
                        mapped_comp = mappings.get(comp, comp)
                        if mapped_comp != comp:
                            modified = True
                        new_curriculum[mapped_comp] = chapters
                    if modified:
                        loaded["curriculum"] = new_curriculum
                        try:
                            write_private_text_atomic(
                                METADATA_FILE,
                                json.dumps(loaded, ensure_ascii=False, indent=2),
                            )
                            print(f"[Metadata Self-Heal] Upgraded {METADATA_FILE} with simplified book names and normal difficulty.")
                        except Exception as e:
                            print(f"[Metadata Self-Heal Error] Failed to write updated metadata: {e}")
                    
                    METADATA_CACHE = loaded
                    print(f"[Metadata] Loaded custom metadata from {METADATA_FILE}")
                    return
        except Exception as e:
            print(f"[Metadata Warning] Error loading {METADATA_FILE}: {e}. Overwriting with default.")
            
    # Self-heal / initialize
    try:
        write_private_text_atomic(
            METADATA_FILE,
            json.dumps(default_metadata, ensure_ascii=False, indent=2),
        )
        print(f"[Metadata] Initialized default metadata at {METADATA_FILE}")
    except Exception as e:
        print(f"[Metadata Error] Could not write default metadata: {e}")
        
    METADATA_CACHE = default_metadata

# Load metadata on startup
load_or_init_metadata()

def get_active_version_code() -> str:
    return detect_curriculum_version(METADATA_CACHE)

@app.get("/api/config/metadata")
def get_metadata_config():
    return METADATA_CACHE


@app.get("/api/config/sub-knowledge")
def get_sub_knowledge_config(compulsory: str = None, chapter: str = None,
                             knowledge: str = None, db: Session = Depends(get_db)):
    version = get_active_version_code()
    filters = {"compulsory": compulsory, "chapter": chapter, "knowledge": knowledge}
    paths = set()
    for comp, chapters in get_current_curriculum().items():
        if not isinstance(chapters, dict):
            continue
        for chap, leaves in chapters.items():
            if not isinstance(leaves, list):
                continue
            for leaf in leaves:
                if isinstance(leaf, str) and leaf.strip():
                    paths.add((comp, chap, leaf))
    existing = set(db.query(QuestionSubKnowledge.compulsory, QuestionSubKnowledge.chapter,
                            QuestionSubKnowledge.knowledge).join(QuestionCurriculum).filter(
                                QuestionCurriculum.version_code == version).all())
    paths.update(existing)
    def matching(path):
        return all(not value or path[index] == value for index, value in enumerate(filters.values()))
    def as_dict(path):
        return dict(zip(("compulsory", "chapter", "knowledge"), path))
    return {
        "version_code": version,
        "sub_knowledge": [as_dict(path) for path in sorted(paths) if matching(path)],
        "existing_sub_knowledge": [as_dict(path) for path in sorted(existing) if matching(path)],
    }

@app.get("/api/config/curriculum-presets/{version}")
def get_curriculum_preset_config(version: str):
    try:
        return get_curriculum_preset(version)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

def route_chapter(comp: str, chap: str, know: str, target: str, *, target_curriculum=None,
                  routing_index=None, point_codes=()) -> tuple[str, str, str]:
    """Route only through exact directories and verified shared point paths."""
    if routing_index is None:
        if target_curriculum is None:
            if target == get_active_version_code():
                target_curriculum = METADATA_CACHE.get("curriculum", {})
            else:
                try:
                    target_curriculum = load_curriculum(target)
                except ValueError:
                    return "", "", ""
        routing_index = build_curriculum_routing_index(
            [], get_active_version_code(), target, target_curriculum,
        )
    return route_curriculum_location(comp, chap, know, routing_index, point_codes=point_codes)

@app.post("/api/config/metadata")
def save_metadata_config(
    payload: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    # A switch updates database mirrors, a file and the process cache together.
    # Serialize concurrent settings requests so compensation cannot replace a
    # different request's already-committed metadata.
    with _METADATA_SAVE_LOCK:
        return _save_metadata_config(payload, background_tasks, db)


def _save_metadata_config(payload: dict, background_tasks: BackgroundTasks, db: Session):
    global METADATA_CACHE
    # Validation
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求 Payload 格式错误")
        
    for field in ["question_types", "difficulties", "curriculum"]:
        if field not in payload:
            raise HTTPException(status_code=400, detail=f"元数据配置缺少核心字段: '{field}'")
            
    # Simple validate question_types and difficulties lists
    if not isinstance(payload["question_types"], list) or not isinstance(payload["difficulties"], list):
        raise HTTPException(status_code=400, detail="question_types 或 difficulties 必须是数组列表")
        
    if not isinstance(payload["curriculum"], dict):
        raise HTTPException(status_code=400, detail="curriculum 必须是字典对象")

    try:
        target_version = detect_curriculum_version(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Newly saved customizations retain their identity even after chapter
    # titles are edited.  Existing files without it remain readable as before.
    payload = {**payload, "curriculum_version": target_version}
        
    old_metadata = METADATA_CACHE
    metadata_path = Path(METADATA_FILE)
    old_file_contents = (
        metadata_path.read_text(encoding="utf-8") if metadata_path.exists() else None
    )
    file_replaced = False
    transaction_committed = False
    switch_summary = None

    # Update the curriculum mirror and metadata as one compensated operation.
    try:
        source_version = get_active_version_code()
        # Incremental migration if curriculum version shifts
        if source_version != target_version:
            # Read only classification columns and batch all related evidence.
            # Loading every full question or querying mirrors per row makes a
            # first switch unnecessarily expensive for a large local library.
            locations = db.query(Question.id, Question.category_compulsory,
                                 Question.category_chapter, Question.category_knowledge).all()
            mirrors = {(row.question_id, row.version_code): row
                       for row in db.query(QuestionCurriculum).filter(
                           QuestionCurriculum.version_code.in_((source_version, target_version))).all()}
            missing_ids = {row.id for row in locations if (row.id, target_version) not in mirrors}
            codes_by_question = {}
            if missing_ids:
                for question_id, point_code in db.query(
                        QuestionKnowledgePoint.question_id, QuestionKnowledgePoint.point_code).filter(
                            QuestionKnowledgePoint.role == "main").all():
                    if question_id in missing_ids:
                        codes_by_question.setdefault(question_id, []).append(point_code)
                catalog_paths = [{"point_code": row.point_code, **row.to_dict()}
                                 for row in db.query(KnowledgePointCurriculum).filter(
                                     KnowledgePointCurriculum.version_code.in_((source_version, target_version))).all()]
                from mathbank.knowledge_points import get_curriculum_ancestors
                routing_index = build_curriculum_routing_index(
                    catalog_paths, source_version, target_version, payload["curriculum"],
                    target_ancestors=get_curriculum_ancestors(target_version),
                )
            switch_summary = {"source_version": source_version, "target_version": target_version,
                              "restored_existing": len(locations) - len(missing_ids),
                              "created": 0, "section": 0, "chapter": 0, "unclassified": 0,
                              "preserved_source_mirrors": 0}
            source_snapshots = []
            for question in locations:
                source_map = mirrors.get((question.id, source_version))
                if source_map is None:
                    # A legacy main-table position is genuine source evidence;
                    # freeze it before leaving so a later return is lossless.
                    source_location = (question.category_compulsory, question.category_chapter, question.category_knowledge)
                    source_snapshots.append({"question_id": question.id, "version_code": source_version,
                                             **dict(zip(("compulsory", "chapter", "knowledge"), source_location))})
                    switch_summary["preserved_source_mirrors"] += 1
                else:
                    source_location = (source_map.compulsory, source_map.chapter, source_map.knowledge)
                if question.id not in missing_ids:
                    continue  # Existing empty or historical positions are user data.
                new_comp, new_chap, new_know = route_chapter(
                    *source_location, target_version,
                    routing_index=routing_index, point_codes=codes_by_question.get(question.id, ()),
                )
                db.add(QuestionCurriculum(question_id=question.id, version_code=target_version,
                                         compulsory=new_comp, chapter=new_chap, knowledge=new_know))
                switch_summary["created"] += 1
                switch_summary["section" if new_know else "chapter" if new_chap else "unclassified"] += 1
            if source_snapshots:
                # Core INSERT keeps explicit historical NULL values; ORM
                # defaults would otherwise turn those original values into "".
                db.execute(QuestionCurriculum.__table__.insert(), source_snapshots)
        # Batch update main questions table categories with target version values
        from sqlalchemy import text
        db.flush()
        db.execute(text("""
            UPDATE questions 
            SET category_compulsory = (SELECT compulsory FROM question_curriculums WHERE question_id = questions.id AND version_code = :v),
                category_chapter = (SELECT chapter FROM question_curriculums WHERE question_id = questions.id AND version_code = :v),
                category_knowledge = (SELECT knowledge FROM question_curriculums WHERE question_id = questions.id AND version_code = :v)
            WHERE EXISTS (SELECT 1 FROM question_curriculums WHERE question_id = questions.id AND version_code = :v)
        """), {"v": target_version})

        write_private_text_atomic(
            metadata_path,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
        file_replaced = True
        db.commit()
        transaction_committed = True
    except Exception as e:
        db.rollback()
        if not transaction_committed:
            METADATA_CACHE = old_metadata
        if file_replaced and not transaction_committed:
            try:
                if old_file_contents is None:
                    metadata_path.unlink(missing_ok=True)
                else:
                    write_private_text_atomic(metadata_path, old_file_contents)
            except OSError as restore_error:
                print(
                    "[Metadata] Failed to restore metadata after DB rollback "
                    f"(type={type(restore_error).__name__})."
                )
        raise HTTPException(status_code=500, detail=f"保存元数据失败: {str(e)}")

    # Everything below is post-commit and must not change the successful save
    # into an error response or compensate already-durable database changes.
    METADATA_CACHE = payload
    print(
        f"[Metadata] Saved new custom metadata to {METADATA_FILE} "
        f"(Detected version: {target_version})"
    )
    schedule_database_export(background_tasks, operation="save_metadata")
    return {"status": "success", "message": "元数据配置保存成功！",
            "curriculum_version": target_version, "classification_switch": switch_summary}

# ----------------- DB Statistics API -----------------

@app.get("/api/stats")
def get_db_stats(db: Session = Depends(get_db)):
    try:
        total = db.query(Question).count()
        normal = db.query(Question).filter(Question.difficulty == "normal").count()
        easy_error = db.query(Question).filter(Question.difficulty == "easy_error").count()
        challenge = db.query(Question).filter(Question.difficulty == "challenge").count()
        qiangji = db.query(Question).filter(Question.difficulty == "qiangji").count()
        
        # Cascaded Stage & Chapter Counts
        rows = db.query(
            Question.category_compulsory,
            Question.category_chapter
        ).all()
        
        comp_chap_stats = {}
        for comp, chap in rows:
            comp_val = comp or "未分类"
            chap_val = chap or "未分章节"
            if comp_val not in comp_chap_stats:
                comp_chap_stats[comp_val] = {}
            if chap_val not in comp_chap_stats[comp_val]:
                comp_chap_stats[comp_val][chap_val] = 0
            comp_chap_stats[comp_val][chap_val] += 1
            
        def compulsory_sort_key(comp_name: str):
            if not comp_name or comp_name == "未分类":
                return (99, 99, comp_name or "")
            num_map = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '1': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6}
            is_comp = 0 if ("必修" in comp_name and "选" not in comp_name) else 1
            num = 99
            for k, v in num_map.items():
                if k in comp_name:
                    num = min(num, v)
            return (is_comp, num, comp_name)

        sorted_comp_chap_stats = {
            k: comp_chap_stats[k]
            for k in sorted(comp_chap_stats.keys(), key=compulsory_sort_key)
        }
            
        # Daily additions in local time (UTC+8)
        date_rows = db.query(Question.created_at).all()
        daily_adds = {}
        for (created_at,) in date_rows:
            if created_at:
                # Convert UTC to UTC+8 local time
                local_time = created_at + datetime.timedelta(hours=8)
                date_str = local_time.strftime("%Y-%m-%d")
                daily_adds[date_str] = daily_adds.get(date_str, 0) + 1

        return {
            "status": "success",
            "total_count": total,
            "normal_count": normal,
            "easy_error_count": easy_error,
            "challenge_count": challenge,
            "qiangji_count": qiangji,
            "compulsory_chapter_counts": sorted_comp_chap_stats,
            "daily_adds": daily_adds
        }
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"获取统计数据失败: {str(e)}"},
            status_code=500
        )

@app.get("/api/categories")
def list_categories(db: Session = Depends(get_db)):
    # Initialize with predefined curriculum
    hierarchy = {}
    for comp, chapters in get_current_curriculum().items():
        hierarchy[comp] = {}
        for chap, sections in chapters.items():
            hierarchy[comp][chap] = list(sections)
            
    # Also fetch any custom entries from DB
    results = db.query(
        Question.category_compulsory,
        Question.category_chapter,
        Question.category_knowledge
    ).distinct().all()
    
    for comp, chap, know in results:
        if not comp:
            continue
        if comp not in hierarchy:
            hierarchy[comp] = {}
        if not chap:
            continue
        if chap not in hierarchy[comp]:
            hierarchy[comp][chap] = []
        if know and know not in hierarchy[comp][chap]:
            hierarchy[comp][chap].append(know)
            
    return hierarchy

# ----------------- AI Auto-Classification API -----------------

@app.post("/api/ai/classify")
def ai_classify(content: str = Form(...), answer_markdown: str = Form(""),
                review_markdown: str = Form(""), db: Session = Depends(get_db),
                expected_version_code: Optional[str] = Form(None), quality: Optional[str] = Form(None)):
    try:
        classify_policy = resolve_classification_policy(mode=quality if isinstance(quality, str) else None)
    except ValueError as exc:
        return JSONResponse(content={"status": "error", "message": str(exc)}, status_code=400)
    classify_model = (
        os.getenv("PREFER_CLASSIFY_MODEL") 
        or os.getenv("DEEPSEEK_CLASSIFY_MODEL") 
        or os.getenv("PREFER_PARSE_MODEL") 
        or "deepseek-flash"
    )
    
    provider = resolve_text_provider(classify_model)
    api_key = provider.api_key
    api_base = provider.api_base
    model_name = provider.model_name
    provider_name = provider.credential_label

    if not api_key:
        return JSONResponse(
            content={
                "status": "error", 
                "message": f"未配置对应的 API Key ({provider_name})，无法自动智能分类！请在工作台右上角设置面板进行配置。"
            },
            status_code=400
        )
        
    try:
        version_code = get_active_version_code()
        if isinstance(expected_version_code, str) and expected_version_code != version_code:
            return JSONResponse(content={"status": "error", "message": "当前教材版本已变化，请刷新后重新分类。"}, status_code=409)
        curriculum = copy.deepcopy(get_current_curriculum())
        knowledge_catalog = copy.deepcopy(load_ai_knowledge_catalog(db))
        system_instructions = build_classification_system_prompt(curriculum, knowledge_catalog)
        question_input = {"content": content,
                          "answer_markdown": answer_markdown if isinstance(answer_markdown, str) else "",
                          "review_markdown": review_markdown if isinstance(review_markdown, str) else ""}
        user_message, input_context, input_warnings = build_classification_user_message(
            question_input, provider, uploads_dir=UPLOAD_DIR, url_prefix=UPLOAD_DIR_REL)
        if input_context.get("image_manifest"):
            from mathbank.prompts import build_classification_image_evidence_rule
            system_instructions += build_classification_image_evidence_rule()
        started = time.monotonic()
        data = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_instructions},
                user_message
            ],
            "response_format": {
                "type": "json_object"
            },
            "temperature": 0.2,
            "max_tokens": classify_policy.output_tokens
        }
        
        data = apply_model_thinking_policy(
            data,
            provider=provider,
            task="classify",
            thinking_enabled=classify_policy.thinking_enabled,
        )
        
        response = post_chat_completion(
            provider,
            data,
            timeout=CLASSIFICATION_TIMEOUT_SECONDS,
            provider_name=provider_name,
        )
            
        result, usage = parse_classification_response(response.json())
        if "knowledge_points" in result:
            question_input["knowledge_points"] = result["knowledge_points"]
        annotate_ai_knowledge_points(question_input, knowledge_catalog,
                                     image_sources=input_context.get("image_manifest"))
        placement = {"category_compulsory": result.get("compulsory", ""),
                     "category_chapter": result.get("chapter", ""),
                     "category_knowledge": result.get("knowledge", "")}
        normalize_import_classifications([placement], curriculum)
        compulsory = placement["category_compulsory"]
        chapter = placement["category_chapter"]
        knowledge = placement["category_knowledge"]
        structured_question_form = detect_structured_question_form(content)
        question_form = structured_question_form or normalize_ai_question_form(
            result.get("question_form")
        )
        question_form_source = "structure" if structured_question_form else "ai"
        
        # Verification: make sure returned values exist in get_current_curriculum()
        if get_active_version_code() != version_code:
            return JSONResponse(content={"status": "error", "message": "分类期间教材版本已变化，请保留当前编辑并重新分类。"}, status_code=409)
        curr = curriculum
        placement_valid = (compulsory in curr and chapter in curr[compulsory]
                and isinstance(knowledge, str)
                and (not knowledge or knowledge in curr[compulsory][chapter]))
        return {
                "status": "success",
                "compulsory": compulsory,
                "chapter": chapter,
                "knowledge": knowledge,
                "question_form": question_form,
                "question_form_source": question_form_source,
                "knowledge_points": question_input["knowledge_points"],
                "knowledge_point_warnings": question_input["knowledge_point_warnings"] + input_warnings,
                "knowledge_point_diagnostics": question_input["knowledge_point_diagnostics"],
                "placement_valid": placement_valid,
                "classification_diagnostics": {"elapsed_ms": round((time.monotonic() - started) * 1000),
                    "usage": usage, "input_context": input_context,
                    "policy": public_classification_policy(classify_policy),
                    "effective_output_tokens": data.get("max_completion_tokens", data.get("max_tokens")),
                    "effective_enable_thinking": data.get("enable_thinking"),
                    "effective_reasoning_effort": data.get("reasoning_effort")},
                "version_code": version_code,
                **({"classification_review": placement["classification_review"]}
                   if "classification_review" in placement else {}),
            }
            
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"AI 智能分类失败: {str(e)}"},
            status_code=500
        )

# ----------------- LaTeX Batch Paper Import APIs -----------------

@app.post("/api/upload/tex-source")
def upload_tex_source(file: UploadFile = File(...)):
    """Decode and inspect a single TeX source file without executing it."""
    filename = file.filename or ""
    if not filename.lower().endswith(".tex"):
        return JSONResponse(
            content={"status": "error", "message": "上传文件格式不正确，必须为 .tex 格式！"},
            status_code=400,
        )
    try:
        content = read_stream_limited(file.file, MAX_TEX_BYTES)
        result = decode_and_prepare_tex(content)
        return {
            "status": "success",
            "source": result["source"],
            "title": result["title"],
            "diagnostics": result["diagnostics"],
        }
    except UploadTooLargeError:
        return JSONResponse(
            content={"status": "error", "message": f"TeX 文件过大，请上传 {MAX_TEX_BYTES // (1024 * 1024)}MB 以内的单文件试卷源码！"},
            status_code=413,
        )
    except ValueError as exc:
        return JSONResponse(content={"status": "error", "message": str(exc)}, status_code=400)


@app.post("/api/upload/markdown-source")
def upload_markdown_source(file: UploadFile = File(...)):
    """Decode a bounded Markdown source without reading its linked assets."""
    if not (file.filename or "").lower().endswith(".md"):
        return JSONResponse(
            content={"status": "error", "message": "上传文件格式不正确，必须为 .md 格式！"},
            status_code=400,
        )
    try:
        result = decode_and_prepare_markdown(read_stream_limited(file.file, MAX_MARKDOWN_BYTES))
        return {
            "status": "success",
            "source": result["source"],
            "title": result["title"],
            "diagnostics": result["diagnostics"],
        }
    except UploadTooLargeError:
        return JSONResponse(
            content={"status": "error", "message": f"Markdown 文件过大，请上传 {MAX_MARKDOWN_BYTES // (1024 * 1024)}MB 以内的单文件试卷源码！"},
            status_code=413,
        )
    except ValueError as exc:
        return JSONResponse(content={"status": "error", "message": str(exc)}, status_code=400)


@app.post("/api/upload/batch")
def upload_batch_images(files: List[UploadFile] = File(...)):
    try:
        if not files or len(files) > 20:
            return JSONResponse(
                content={"status": "error", "message": "配图数量必须为 1 至 20 张。"},
                status_code=400,
            )
        validated = []
        total_bytes = 0
        seen_names: set[str] = set()
        for file in files:
            original_name = tex_asset_basename(file.filename or "image") or "image"
            normalized_name = original_name.casefold()
            if normalized_name in seen_names:
                raise ValueError(f"存在重名配图 {original_name}，请保留一张或先重命名。")
            seen_names.add(normalized_name)
            try:
                raw = read_stream_limited(file.file, MAX_SINGLE_IMAGE_BYTES)
            except UploadTooLargeError as exc:
                raise ValueError(f"图片 {original_name} 超过 {MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)}MB。") from exc
            total_bytes += len(raw)
            if total_bytes > 50 * 1024 * 1024:
                raise ValueError("配图总大小不能超过 50MB。")
            try:
                normalized = normalize_raster_image(raw)
            except InvalidImageError as exc:
                raise ValueError(f"图片 {original_name} 不是安全的栅格图片。") from exc
            validated.append((original_name, normalized))

        mapping = {}
        for original_name, normalized in validated:
            filename = f"{uuid.uuid4().hex}{normalized.extension}"
            filepath = os.path.join(UPLOAD_DIR, filename)
            with open(filepath, "wb") as f:
                f.write(normalized.data)
            relative_path = f"/{UPLOAD_DIR_REL}/{filename}"
            mapping[original_name] = relative_path
            
        return {
            "status": "success",
            "mapping": mapping
        }
    except (ValueError, OSError, Image.DecompressionBombError) as e:
        return JSONResponse(
            content={"status": "error", "message": f"批量图片上传失败: {str(e)}"},
            status_code=400
        )


def parse_paper_text_internal(
    latex_content: str,
    generate_answers_bool: bool,
    *,
    diagnostics: dict | None = None,
    preserve_source_answers: bool = False,
    pdf_retry: bool = False,
    pdf_max_attempts: int = 2,
    check_cancelled=lambda: None,
    report_attempt=lambda _event: None,
    connection_retry: bool = True,
    model_config: str = "",
) -> list:
    """内部通用函数：调用选定的 LLM 接口，将 LaTeX 试卷内容解析拆分为结构化 JSON 卡片"""
    check_cancelled()
    parse_model = model_config or os.getenv("PREFER_PARSE_MODEL") or os.getenv("DEEPSEEK_PARSE_MODEL", "deepseek-flash")
    provider = resolve_text_provider(parse_model)
    api_key = provider.api_key
    api_base = provider.api_base
    model_name = provider.model_name
    provider_name = provider.provider_label

    if not api_key:
        raise ValueError(f"未配置对应的 API Key ({provider.credential_label})，无法智能拆解试卷！请在工作台右上角设置面板进行配置。")

    curriculum = copy.deepcopy(get_current_curriculum())
    knowledge_catalog = copy.deepcopy(load_ai_knowledge_catalog())
    system_instructions = build_pdf_parse_system_prompt(
        curriculum, generate_answers_bool, knowledge_catalog
    )

    max_output_tokens = 65536

    data = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_instructions},
            {"role": "user", "content": latex_content}
        ],
        "response_format": {
            "type": "json_object"
        },
        "temperature": 0.2,
        "max_tokens": max_output_tokens
    }
    
    data = apply_model_thinking_policy(
        data,
        provider=provider,
        task="parse",
    )
    
    if pdf_retry:
        parsed_questions = request_pdf_paper_completion(
            provider, data, post=post_chat_completion,
            raw_markdown="" if preserve_source_answers else latex_content,
            diagnostics=diagnostics, max_attempts=pdf_max_attempts,
            check_cancelled=check_cancelled, report_attempt=report_attempt,
        )
    else:
        check_cancelled()
        transport_kwargs = ({"retry_connection": False, "allow_redirects": False}
                            if not connection_retry else {})
        response = post_chat_completion(
            provider,
            data,
            timeout=PAPER_SPLIT_TIMEOUT_SECONDS,
            provider_name=provider_name,
            **transport_kwargs,
        )
        check_cancelled()
        parsed_questions = parse_paper_completion(
            response.json(),
            raw_markdown="" if preserve_source_answers else latex_content,
            diagnostics=diagnostics,
        )
    for question in parsed_questions:
        bind_ai_knowledge_catalog(question, knowledge_catalog)
    if preserve_source_answers:
        validate_import_knowledge(parsed_questions, curriculum, diagnostics=diagnostics)
        # Compare the original response before answer filtering or formula edits.
        return parsed_questions

    validate_import_knowledge(parsed_questions, curriculum, diagnostics=diagnostics)

    # 强制进行静默净化：若未勾选自动生成答案，则对于没有带有 [EXTRACTED_ORIGINAL] 的解析和解答，将其强行抹平为空。
    for q in parsed_questions:
        ans = q.get("answer_markdown", "")
        if not ans:
            q["answer_markdown"] = ""
        elif not generate_answers_bool:
            if "[EXTRACTED_ORIGINAL]" in ans:
                q["answer_markdown"] = ans.replace("[EXTRACTED_ORIGINAL]", "").strip()
            else:
                q["answer_markdown"] = ""
        else:
            q["answer_markdown"] = ans.replace("[EXTRACTED_ORIGINAL]", "").strip()

        for field in ("content", "answer_markdown"):
            value = q.get(field, "")
            if isinstance(value, str) and value:
                q[field] = normalize_question_math_markdown(value)
        
    return parsed_questions


def validate_import_knowledge(questions: list[dict], curriculum: dict, *, diagnostics=None) -> None:
    """Preserve imported source bodies while flagging uncertain placement."""
    normalize_import_classifications(questions, curriculum, diagnostics)


@app.post("/api/ai/parse-paper")
def ai_parse_paper(
    latex_content: str = Form(...),
    paper_title: str = Form(""),
    image_mapping_json: str = Form("{}"),
    generate_answers: str = Form("false"),
    source_format: str = Form("tex"),
):
    return document_pipeline.ai_parse_paper(
        sys.modules[__name__],
        latex_content=latex_content,
        paper_title=paper_title,
        image_mapping_json=image_mapping_json,
        generate_answers=generate_answers,
        source_format=source_format,
    )

@app.get("/api/sources")
def get_sources(db: Session = Depends(get_db)):
    results = db.query(Question.source).distinct().all()
    sources = []
    for r in results:
        val = r[0]
        if val and val.strip():
            sources.append(val.strip())
            
    # Sort alphabetically (case-insensitive)
    sources.sort(key=str.lower)
    return sources

@app.post("/api/shutdown")
def shutdown_server(
    x_mathbank_launch_id: str | None = Header(
        None, alias="X-MathBank-Launch-ID"
    ),
):
    if not x_mathbank_launch_id or not secrets.compare_digest(
        x_mathbank_launch_id, SERVER_INSTANCE_ID
    ):
        raise HTTPException(status_code=409, detail="Server instance changed")

    def stop_server():
        time.sleep(0.5)
        # Raising SIGINT inside this process lets uvicorn's installed handler
        # run its normal lifespan shutdown.  On Windows, os.kill(SIGINT) would
        # call TerminateProcess instead of delivering a cooperative console
        # control event.
        try:
            signal.raise_signal(signal.SIGINT)
        except Exception as exc:
            _SHUTDOWN_SCHEDULED.clear()
            print(f"[shutdown] Failed to raise cooperative SIGINT: {exc}")

    with _SHUTDOWN_SCHEDULE_LOCK:
        if _SHUTDOWN_SCHEDULED.is_set():
            return {
                "status": "already_stopping",
                "message": "题库系统已在关闭中...",
            }
        _SHUTDOWN_SCHEDULED.set()
        worker = threading.Thread(target=stop_server, daemon=True)
        try:
            worker.start()
        except Exception:
            _SHUTDOWN_SCHEDULED.clear()
            raise
    
    return {"status": "success", "message": "题库系统正在关闭中..."}


# ----------------- Storage Promotion Engine -----------------

@serialize_asset_lifecycle
def rollback_question_asset_promotions(promotions: list[tuple[Path, Path]]) -> None:
    """Best-effort compensation when a DB transaction rejects promoted files."""

    for source, destination in reversed(promotions):
        try:
            # Only newly created copies are logged. Reused permanent files
            # can belong to another committed question and are never removed.
            if destination.is_file() and source.is_file():
                destination.unlink()
        except OSError as exc:
            print(f"[Storage Rollback] Failed to restore a promoted asset: {type(exc).__name__}")


def _referenced_question_assets(db: Session) -> set[Path]:
    """Resolve every stored question image reference with one database query."""

    resolved_references: set[Path] = set()
    rows = db.query(
        Question._image_paths,
        Question.content,
        Question.answer_markdown,
        Question.review,
        Question._content_tikz_assets,
        Question._answer_tikz_assets,
        Question.tikz_reference_image_path,
    ).yield_per(250)
    for raw_paths, content, answer_markdown, review, content_assets, answer_assets, legacy_reference in rows:
        references = []
        try:
            parsed = json.loads(raw_paths or "[]")
            if not isinstance(parsed, list):
                raise ValueError("题目图片清单不是数组，已停止清理")
            references.extend(parsed)
            references.extend(structured_question_assets(
                content_assets, answer_assets, legacy_reference=legacy_reference,
            ))
        except (TypeError, ValueError) as exc:
            raise ValueError("题目图片记录损坏，已停止清理") from exc
        references.extend(embedded_question_assets(content, answer_markdown, review))
        references.extend(
            re.findall(
                r'/static/(?:uploads|test_uploads)/[a-zA-Z0-9_./-]+',
                f"{content or ''}\n{answer_markdown or ''}",
            )
        )
        for reference in references:
            try:
                resolved = resolve_upload_asset(
                    reference,
                    uploads_dir=UPLOAD_DIR,
                    url_prefix=UPLOAD_DIR_REL,
                    require_file=False,
                )
            except AssetSecurityError:
                continue
            resolved_references.add(resolved)
    return resolved_references


@serialize_asset_lifecycle
def delete_unreferenced_question_assets(db: Session, references) -> int:
    """Retain committed-away images recoverably after checking every reference."""

    candidates: set[Path] = set()
    for reference in set(references or []):
        try:
            candidates.add(
                resolve_upload_asset(
                    reference,
                    uploads_dir=UPLOAD_DIR,
                    url_prefix=UPLOAD_DIR_REL,
                    require_file=False,
                )
            )
        except AssetSecurityError:
            print("[Storage Cleanup] Skipped an invalid legacy image path.")

    if not candidates:
        return 0
    referenced = _referenced_question_assets(db)
    removed = 0
    for candidate in candidates:
        try:
            if candidate not in referenced:
                relative = candidate.relative_to(Path(UPLOAD_DIR).resolve()).as_posix()
                removed += int(quarantine_asset(
                    f"/{UPLOAD_DIR_REL}/{relative}", uploads_dir=UPLOAD_DIR,
                    url_prefix=UPLOAD_DIR_REL, reason="question-reference-removed",
                ))
        except (OSError, AssetLifecycleError):
            print("[Storage Cleanup] Skipped an unavailable legacy image path.")
    return removed


@serialize_asset_lifecycle
def promote_question_temp_assets(
    content: str,
    answer_markdown: str,
    image_paths_list: list,
    *,
    promotion_log: list[tuple[Path, Path]] | None = None,
    path_map: dict[str, str] | None = None,
) -> tuple:
    """Copy temporary images durably, preserving drafts and shared import cards."""
    import shutil

    if not isinstance(image_paths_list, list):
        raise AssetSecurityError("image_paths 必须是插图路径数组。")

    embedded_paths = embedded_question_assets(content, answer_markdown)
    all_references = [value for value in image_paths_list if value] + embedded_paths

    # Validate the complete set before moving anything.  A bad second path must
    # not leave the first path half-promoted.
    canonical_by_input: dict[str, str] = {}
    resolved_by_canonical: dict[str, Path] = {}
    for reference in all_references:
        canonical = normalize_upload_asset_reference(
            reference,
            uploads_dir=UPLOAD_DIR,
            url_prefix=UPLOAD_DIR_REL,
        )
        canonical_by_input[reference] = canonical
        resolved_by_canonical.setdefault(
            canonical,
            resolve_upload_asset(
                canonical,
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
            ),
        )

    upload_root = Path(UPLOAD_DIR).resolve()
    temp_root = Path(TMP_UPLOAD_DIR).resolve()
    promoted_by_canonical: dict[str, str] = {}
    for canonical, source in resolved_by_canonical.items():
        if source.parent == temp_root:
            destination_url = f"/{UPLOAD_DIR_REL}/{source.name}"
            destination = resolve_upload_asset(
                destination_url,
                uploads_dir=upload_root,
                url_prefix=UPLOAD_DIR_REL,
                require_file=False,
            )
            # A previous card may already have copied this same shared image.
            # Reuse only byte-identical content and never overwrite a collision.
            from mathbank.asset_lifecycle import restore_asset
            restore_asset(destination, uploads_dir=upload_root)
            if destination.exists():
                with source.open("rb") as original, destination.open("rb") as existing:
                    while True:
                        left, right = original.read(1024 * 1024), existing.read(1024 * 1024)
                        if left != right:
                            raise AssetSecurityError("目标插图文件已存在且内容不同，已停止覆盖。")
                        if not left:
                            break
            else:
                # Exclusive creation plus the lifecycle lock makes rollback
                # ownership unambiguous even under concurrent batch imports.
                output = destination.open("xb")
                try:
                    with output, source.open("rb") as original:
                        shutil.copyfileobj(original, output)
                        output.flush()
                        os.fsync(output.fileno())
                except Exception:
                    destination.unlink(missing_ok=True)
                    raise
                if promotion_log is not None:
                    promotion_log.append((source, destination))
            promoted_by_canonical[canonical] = normalize_upload_asset_reference(
                destination_url,
                uploads_dir=upload_root,
                url_prefix=UPLOAD_DIR_REL,
            )
        elif source.is_relative_to(upload_root):
            promoted_by_canonical[canonical] = canonical
        else:  # Defensive; resolve_upload_asset should already make this impossible.
            raise AssetSecurityError("临时插图越出了上传目录。")

    replacements: dict[str, str] = {}
    for original, canonical in canonical_by_input.items():
        promoted = promoted_by_canonical[canonical]
        replacements[original] = promoted
        replacements[canonical] = promoted

    new_content = rewrite_question_asset_paths(content, replacements)
    new_answer = rewrite_question_asset_paths(answer_markdown, replacements)
    if path_map is not None:
        path_map.update({old: new for old, new in replacements.items() if old != new})

    updated_paths: list[str] = []
    for original in image_paths_list:
        if not original:
            continue
        promoted = promoted_by_canonical[canonical_by_input[original]]
        if promoted not in updated_paths:
            updated_paths.append(promoted)

    for embedded in embedded_paths:
        promoted = promoted_by_canonical[canonical_by_input[embedded]]
        if promoted not in updated_paths:
            updated_paths.append(promoted)

    return new_content, new_answer, updated_paths


@app.post("/api/ai/manual-crop-pdf")
def manual_crop_pdf(payload: dict):
    """Crop locally, including retained projects whose runtime task expired."""
    project_id = payload.get("project_id") if isinstance(payload, dict) else None
    if project_id:
        try:
            if not DOCUMENT_PROJECTS:
                raise DocumentProjectError("本地工程未启用。")
            with DOCUMENT_PROJECTS.operation(project_id):
                DOCUMENT_PROJECTS.touch(project_id)
                return _manual_crop_pdf_impl(payload, project_id)
        except DocumentProjectError as exc:
            return JSONResponse({"status":"error", "message":str(exc)}, status_code=409)
    return _manual_crop_pdf_impl(payload)


def _manual_crop_pdf_impl(payload, project_id=None):
    try:
        import math

        if not isinstance(payload, dict):
            raise ValueError("裁剪参数格式不正确。")
        try:
            task_id = str(uuid.UUID(str(payload.get("task_id", ""))))
        except (ValueError, AttributeError) as exc:
            raise ValueError("任务 ID 格式不正确。") from exc
        task = DOCUMENT_TASKS.snapshot(task_id)
        if project_id:
            metadata = DOCUMENT_PROJECTS.get(project_id)
            task = DOCUMENT_PROJECTS.load_task(project_id)
            task_id = metadata.get("task_id") or project_id
            task = {**task, "document_type":"pdf"}
        if not task or task.get("document_type") != "pdf":
            return JSONResponse(
                content={"status": "error", "message": "未找到对应的 PDF 任务！"},
                status_code=404,
            )
        if not project_id and task.get("status") in {"cancelled", "error"}:
            raise ValueError("已取消或失败的 PDF 任务不能再裁剪。")
        page_index = int(payload.get("page_index", 0))
        selected_numbers = task.get("page_numbers")
        if page_index < 0 or (
            isinstance(selected_numbers, list) and page_index + 1 not in selected_numbers
        ) or (selected_numbers is None and page_index >= MAX_PDF_TASK_PAGES):
            raise ValueError("页码越界。")
        ymin = float(payload.get("ymin", 0))
        xmin = float(payload.get("xmin", 0))
        ymax = float(payload.get("ymax", 0))
        xmax = float(payload.get("xmax", 0))
        coordinates = (ymin, xmin, ymax, xmax)
        if not all(math.isfinite(value) for value in coordinates):
            raise ValueError("裁剪坐标必须是有限数值。")
        if not (
            0 <= ymin < ymax <= 100
            and 0 <= xmin < xmax <= 100
        ):
            raise ValueError("裁剪坐标必须位于 0–100，且框选区域不能为空。")

        img_filename = f"pdf_page_{task_id}_{page_index}.png"
        img_filepath = Path(TMP_UPLOAD_DIR) / img_filename
        if project_id and isinstance(selected_numbers, list) and page_index+1 in selected_numbers:
            page_images = task.get("page_images") or []
            local_index = selected_numbers.index(page_index+1)
            if local_index < len(page_images):
                img_filepath = resolve_upload_asset(page_images[local_index], uploads_dir=UPLOAD_DIR,
                    url_prefix=UPLOAD_DIR_REL, require_file=False)
        if project_id and not img_filepath.is_file():
            # Regenerate pixels from the saved original PDF, with zero AI calls.
            import pymupdf as fitz
            with fitz.open(stream=DOCUMENT_PROJECTS.load_source(project_id), filetype="pdf") as document:
                if page_index >= len(document):
                    raise ValueError("页码越界。")
                pixmap = document[page_index].get_pixmap(matrix=fitz.Matrix(2, 2))
                img_filepath = Path(TMP_UPLOAD_DIR) / img_filename
                pixmap.save(str(img_filepath))
                DOCUMENT_PROJECTS.register_assets(project_id, [f"/{UPLOAD_DIR_REL}/tmp/{img_filename}"])
        if not img_filepath.is_file() or img_filepath.is_symlink():
            return JSONResponse(
                content={"status": "error", "message": "未找到对应的 PDF 页面图片！"},
                status_code=404
            )
            
        with Image.open(img_filepath) as img:
            img.load()
            w, h = img.size

            # Convert percentage to pixels.
            left = max(0, min((xmin / 100.0) * w, w - 1))
            top = max(0, min((ymin / 100.0) * h, h - 1))
            right = max(left + 1, min((xmax / 100.0) * w, w))
            bottom = max(top + 1, min((ymax / 100.0) * h, h))
            cropped = img.crop((left, top, right, bottom))

        crop_filename = f"pdf_crop_{task_id}_{uuid.uuid4().hex[:12]}.png"
        crop_filepath = Path(TMP_UPLOAD_DIR) / crop_filename
        cropped.save(crop_filepath, format="PNG")
        
        img_url = f"/{UPLOAD_DIR_REL}/tmp/{crop_filename}"
        if project_id:
            DOCUMENT_PROJECTS.register_assets(project_id, [img_url])
            DOCUMENT_TASKS.add_temp_asset(task_id, img_url)
        elif not DOCUMENT_TASKS.add_temp_asset(task_id, img_url):
            crop_filepath.unlink(missing_ok=True)
            raise ValueError("任务记录已过期，无法登记裁剪图片。")
        return {"status": "success", "image_path": img_url}
    except ValueError as e:
        return JSONResponse(
            content={"status": "error", "message": f"手动裁剪失败: {str(e)}"},
            status_code=400,
        )
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"手动裁剪失败: {str(e)}"},
            status_code=500
        )


def extract_title_from_latex(latex: str) -> str:
    """从 LaTeX 源码中尝试自动提取试卷标题"""
    if not latex:
        return ""
    import re
    
    def clean_latex(txt: str) -> str:
        # 移除字体大小命令等
        txt = re.sub(r'\\(large|Large|LARGE|huge|Huge|small|bf|bfseries|it|itshape|sf|tt|heiti|kaishu|fangsong|songti)', '', txt)
        # 解包 textbf 等
        txt = re.sub(r'\\text(bf|it|sf|tt)?\s*\{([^}]+)\}', r'\2', txt)
        txt = txt.replace('{', '').replace('}', '').replace('\\\\', '\n').strip()
        lines = [line.strip() for line in txt.split('\n') if line.strip()]
        if lines:
            return lines[0][:60]
        return ""

    # 1. 尝试匹配 \title{...}
    match = re.search(r'\\title\s*\{([^}]+)\}', latex)
    if match:
        cleaned = clean_latex(match.group(1))
        if cleaned:
            return cleaned
            
    # 2. 尝试匹配 \chead{...}
    match = re.search(r'\\chead\s*\{([^}]+)\}', latex)
    if match:
        cleaned = clean_latex(match.group(1))
        if cleaned and "页" not in cleaned and "绝密" not in cleaned:
            return cleaned
            
    # 3. 尝试匹配 \begin{center} ... \end{center} 头部区域
    top_part = latex[:1500]
    match = re.search(r'\\begin\s*\{center\}([\s\S]*?)\\end\s*\{center\}', top_part)
    if match:
        cleaned = clean_latex(match.group(1))
        if cleaned:
            return cleaned
            
    return ""


# ----------------- PDF Import & AI Parsing Backend Logic -----------------

def ocr_pdf_page_image(image_path: str, *, check_cancelled=lambda: None,
                       report_attempt=lambda _event: None, page_index: int = None, on_response=None) -> str:
    """PDF pages share the configured provider's bounded retry budget."""
    check_cancelled()
    prefer_engine = os.getenv("OCR_PREFER_ENGINE", "siliconflow")
    provider = resolve_ocr_provider(prefer_engine)
    if not provider.api_key or not provider.chat_completions_url:
        raise ValueError("PDF 页面识别所用的识图服务未配置，请在系统设置中配置所选平台。")
    return ocr_via_provider(image_path, provider, pdf_page=True, check_cancelled=check_cancelled,
                            report_attempt=report_attempt, page_index=page_index,
                            **({"on_response": on_response} if on_response is not None else {}))


def process_ocr_illustrations(text: str) -> str:
    """(已关闭 AI 自动插图裁剪) 仅进行安全标签清洗，擦除任何潜在的视觉定位标签或 box 坐标标记，返回纯净 OCR 结果"""
    import re
    if not text:
        return text
    
    # 1. 擦除 Qwen 视觉定位标签: <|box_start|>(ymin,xmin,ymax,xmax)<|box_end|>
    cleaned = re.sub(r"(?i)<\|box_start\|>.*?<\|box_end\|>", "", text)
    
    # 2. 擦除 ILLUSTRATION_BOX 标签: [ILLUSTRATION_BOX: ymin, xmin, ymax, xmax]
    cleaned = re.sub(r"(?i)\[ILLUSTRATION_BOX:.*?\]", "", cleaned)
    cleaned = re.sub(r"(?i)ILLUSTRATION_BOX\s*[:：\(（\[\s]*[^\]\)\n\r]+[\s\]\)]*", "", cleaned)
    
    return normalize_table_math_wrappers(cleaned).strip()


def find_source_page_by_overlap(q_text: str, ocr_results: list) -> int:
    """利用 3-shingle（三字符切片）特征重合度，计算题目最可能所属的 PDF 原始物理页码"""
    if not q_text or not ocr_results:
        return 0
    
    import re
    def clean_for_compare(t: str) -> str:
        # 仅保留中文字符、英文字母和数字，过滤掉干扰公式渲染的标点符号
        return "".join(re.findall(r'[\u4e00-\u9fa5a-zA-Z0-9]', t))
        
    cleaned_q = clean_for_compare(q_text)
    if not cleaned_q:
        return 0
        
    best_page = 0
    max_overlap = -1
    
    for idx, page_text in enumerate(ocr_results):
        if not page_text:
            continue
        cleaned_page = clean_for_compare(page_text)
        
        # 构建 3-shingle 切片集合
        if len(cleaned_q) >= 3:
            shingles_q = set(cleaned_q[i:i+3] for i in range(len(cleaned_q)-2))
        else:
            shingles_q = {cleaned_q}
            
        if len(cleaned_page) >= 3:
            shingles_page = set(cleaned_page[i:i+3] for i in range(len(cleaned_page)-2))
        else:
            shingles_page = {cleaned_page}
            
        overlap = len(shingles_q.intersection(shingles_page))
        if overlap > max_overlap:
            max_overlap = overlap
            best_page = idx
            
    return best_page

@app.get("/api/paper/reference-exams")
def paper_reference_exams(db: Session = Depends(get_db)):
    """Read bounded metadata for the local reference selector; never call AI."""
    from mathbank.paper_selection import list_reference_exams
    return {"status": "success", "data": list_reference_exams(db)}


@app.post("/api/paper/ai-select")
def ai_select_paper(payload: dict, db: Session = Depends(get_db)):
    return paper_selection_pipeline.ai_select_paper(
        sys.modules[__name__],
        payload=payload,
        db=db,
    )


def post_process_pdf_parsed_questions(parsed_questions: list, paper_title: str, task_id: str = None, ocr_results: list = None, *, source_body_preserved: bool = False, preserved_indices=None) -> list:
    """PDF/Word 解析卡片后处理：修复图片路径并登记资产，保留正文中的图片锚点。

    image_paths 负责资产生命周期，不能替代选项、表格或正文中的图片位置。
    """
    import re
    import os
    import glob
    preserved = (set(range(len(parsed_questions))) if source_body_preserved else set(preserved_indices or ()))
    if any(type(index) is not int or not 0 <= index < len(parsed_questions) for index in preserved):
        raise ValueError("保真题目位置无效。")

    # 0. 规范化所有拆解题目的填空下划线为 \fillin 宏
    for index, q in enumerate(parsed_questions):
        if q.get("content"):
            q["content"] = (normalize_source_fillin(q["content"], normalize_fillin_macro)
                            if index in preserved else normalize_fillin_macro(q["content"]))

    # 1. 搜集该 PDF 任务在 tmp 文件夹中生成的所有物理裁剪图片，按生成时间（mtime）进行排序
    task_crop_urls = []
    if task_id:
        crop_pattern = os.path.join(TMP_UPLOAD_DIR, f"pdf_crop_{task_id}_*.png")
        crop_files = glob.glob(crop_pattern)
        crop_files.sort(key=lambda x: os.path.getmtime(x))
        task_crop_urls = [f"/{UPLOAD_DIR_REL}/tmp/{os.path.basename(f)}" for f in crop_files]
        print(f"[PDF PostProcess] 发现任务 {task_id} 的实际裁剪图片 {len(task_crop_urls)} 张: {task_crop_urls}")

    # 2. 顺序提取出所有题目中未成功解析的插图占位符（例如 图1.png, 图2.png, 图1, 图2 等，特征是不以 /static/ 开头的图片引用路径）
    placeholders_in_order = []
    placeholder_seen = set()
    
    # 匹配 Markdown 图片格式: ![alt](url)
    md_pattern = r'!\[.*?\]\(([^)]+)\)'
    # 匹配 LaTeX 图片格式: \includegraphics[...]{path}
    latex_pattern = r'\\includegraphics(?:\[.*?\])?\{([^}]+)\}'
    
    for index, q in enumerate(parsed_questions):
        if index in preserved:
            continue
        for field in ["content", "answer_markdown"]:
            text_val = q.get(field, "")
            if isinstance(text_val, str):
                # 提取 Markdown 图片占位符
                for m in re.finditer(md_pattern, text_val):
                    url = m.group(1).strip()
                    if url and not url.startswith("/static/") and url not in placeholder_seen:
                        placeholder_seen.add(url)
                        placeholders_in_order.append(url)
                # 提取 LaTeX 图片占位符
                for m in re.finditer(latex_pattern, text_val):
                    url = m.group(1).strip()
                    if url and not url.startswith("/static/") and url not in placeholder_seen:
                        placeholder_seen.add(url)
                        placeholders_in_order.append(url)

    # 3. 建立占位符与物理裁剪图片路径的 1-to-1 映射关系
    mapping = {}
    for idx, ph in enumerate(placeholders_in_order):
        if idx < len(task_crop_urls):
            mapping[ph] = task_crop_urls[idx]
    if mapping:
        print(f"[PDF PostProcess] 成功建立占位符修复映射: {mapping}")

    # 4. 对每个题目卡片进行字段修补、占位符替换与资源晋升准备
    for index, q in enumerate(parsed_questions):
        q["source"] = (q.get("source") or paper_title).strip()
        
        # 清理多余的双重转义 \n
        if index not in preserved:
            for field in ["content", "answer_markdown"]:
                if field in q and isinstance(q[field], str):
                    text = q[field]
                    text = re.sub(r'\\n(?![a-zA-Z])', '\n', text)
                    q[field] = text

        # 智能替换 Markdown 和 LaTeX 字段中的图片占位符
        for field in ["content", "answer_markdown"]:
            if field in q and isinstance(q[field], str):
                # 替换已建立映射的非标准路径
                for ph, real_url in (() if index in preserved else mapping.items()):
                    if ph in q[field]:
                        q[field] = q[field].replace(ph, real_url)
                        # 如果是 LaTeX 的 \includegraphics 语法，顺带转换为 Markdown 图片语法以供前端预览渲染
                        latex_img_pattern = r'\\includegraphics(?:\[.*?\])?\{' + re.escape(real_url) + r'\}'
                        q[field] = re.sub(latex_img_pattern, f'![插图]({real_url})', q[field])

        # 寻找本题正文中夹带的所有临时图片 URL (注意：UUID 中含有 -，所以 regex 必须支持 [a-zA-Z0-9_-]+)
        found_crops = {}
        if index in preserved:
            # Literal source examples are not live image references. The
            # optimizer already conserves real anchors in both source fields.
            for path in embedded_question_assets(q.get("content", ""), q.get("answer_markdown", "")):
                if "/tmp/" in path:
                    found_crops[path] = None
        else:
            for field in ["content", "answer_markdown"]:
                if field in q and isinstance(q[field], str):
                    for match in re.finditer(r'/static/(?:uploads|test_uploads)/tmp/[a-zA-Z0-9_.-]+', q[field]):
                        found_crops[match.group(0)] = None
                    
        # 顺带检查 referenced_images 属性并应用修复映射
        ref_imgs = [] if index in preserved else q.get("referenced_images", [])
        for ref in ref_imgs:
            mapped_ref = mapping.get(ref, ref)
            if "/tmp/" in mapped_ref:
                filename = os.path.basename(mapped_ref)
                found_crops[f"/{UPLOAD_DIR_REL}/tmp/{filename}"] = None
                
        # 按正文、解答、补充引用的首次出现顺序登记，不能用无序集合打乱图片。
        q["image_paths"] = list(found_crops)

    # 5. 极致兜底机制：如果大模型在拆题时完全删除了图片占位标记或路径，导致最终题目关联的图片为空，
    # 我们利用 3-shingle 文本重合度，将原始 PDF 物理页面产生的物理插图自动关联绑定回拆分出的题目！
    if ocr_results and task_id and len(preserved) < len(parsed_questions):
        page_crops = {}
        for p_idx, page_text in enumerate(ocr_results):
            # 获取当前页生成的所有 pdf_crop_ 临时文件 URL
            urls_on_page = re.findall(r'/static/uploads(?:_test|/test_uploads|/uploads)?/tmp/pdf_crop_[a-zA-Z0-9_-]+\.png', page_text or "")
            page_crops[p_idx] = list(dict.fromkeys(urls_on_page))
            
        print(f"[PDF PostProcess Failsafe] 每页识别到的插图关系: {page_crops}")
        
        for index, q in enumerate(parsed_questions):
            if index in preserved:
                continue
            if not q.get("image_paths"):
                p_source = find_source_page_by_overlap(q.get("content", ""), ocr_results)
                crops = page_crops.get(p_source, [])
                if crops:
                    q["image_paths"] = crops
                    print(f"[PDF PostProcess Failsafe] 成功通过重合度，将第 {p_source + 1} 页的插图 {crops} 兜底分配给题目: {q.get('content')[:40]}...")

    # Keep image markup in place. The preview already skips thumbnails for images
    # rendered in Markdown; stripping markup here empties image-only choices and
    # destroys the relationship between an option label and its graph.
    knowledge_catalog = (load_ai_knowledge_catalog() if any(
        not hasattr(question.get("knowledge_points"), "catalog") for question in parsed_questions) else [])
    for question in parsed_questions:
        if "knowledge_points" in question:
            annotate_ai_knowledge_points(question, knowledge_catalog)
    return parsed_questions


def _can_resume_cloud_pdf_partial(task_id, task):
    from mathbank.pdf_partial import resumable_checkpoint
    return (PDF_CLOUD_ONLY and task.get("status") in {"completed", "error", "interrupted"}
            and resumable_checkpoint({**task, "task_id": task_id}))


def _restart_cloud_pdf_partial(task_id):
    # The original manager only restarts error/interrupted jobs.  This narrow
    # branch admits a completed partial page receipt, under the same task lock.
    # A running/queued duplicate can never transition back to pending.
    with DOCUMENT_TASKS._lock:
        record = DOCUMENT_TASKS._records.get(task_id)
        if (record is None or record.future is not None
                or not _can_resume_cloud_pdf_partial(task_id, record.state)):
            raise ValueError("该 PDF 补做任务已在处理或当前不能继续。")
        if record.state.get("status") == "completed":
            record.state["status"] = "interrupted"
        DOCUMENT_TASKS.restart(task_id)


def _can_retry_pdf_split(task_id, task):
    from mathbank.pdf_partial import source_binding

    state = task.get("pdf_split_resume_state")
    return bool(PDF_CLOUD_ONLY and task.get("document_type") == "pdf"
                and task.get("status") == "error" and isinstance(state, dict)
                and state.get("task_id") == task_id
                and state.get("binding") == source_binding(task.get("document_input") or {}))


def _pdf_split_asset_hashes(urls, *, check_cancelled):
    hashes = {}
    for url in dict.fromkeys(urls):
        check_cancelled()
        path = resolve_upload_asset(url, uploads_dir=UPLOAD_DIR, url_prefix=UPLOAD_DIR_REL)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for data in iter(lambda: stream.read(1024 * 1024), b""):
                check_cancelled()
                digest.update(data)
        hashes[url] = digest.hexdigest()
    return hashes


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


def parse_page_range(range_str: str, total_pages: int) -> list:
    """
    解析用户输入的页码范围字符串（1-indexed），转换为包含 0-indexed 页面索引的列表。
    支持格式如 "1-5", "1,3,5", "1-3,5,7-9"。
    """
    if total_pages <= 0:
        raise ValueError("PDF 没有有效页面。")
    if not range_str or not range_str.strip():
        return list(range(total_pages))

    pages = set()
    parts = str(range_str).replace(" ", "").split(",")
    for part in parts:
        if not part:
            raise ValueError("页码范围格式无效。")
        if "-" in part:
            sub_parts = part.split("-")
            if len(sub_parts) != 2:
                raise ValueError("页码范围格式无效。")
            try:
                start = int(sub_parts[0])
                end = int(sub_parts[1])
            except ValueError as exc:
                raise ValueError("页码范围必须使用数字。") from exc
            if start < 1 or end < start or end > total_pages:
                raise ValueError(f"页码范围必须位于 1 到 {total_pages}。")
            pages.update(range(start - 1, end))
        else:
            try:
                page_number = int(part)
            except ValueError as exc:
                raise ValueError("页码范围必须使用数字。") from exc
            if page_number < 1 or page_number > total_pages:
                raise ValueError(f"页码范围必须位于 1 到 {total_pages}。")
            pages.add(page_number - 1)

    if not pages:
        raise ValueError("页码范围不能为空。")
    return sorted(pages)


# ----------------- PDF Upload & Task Routing Endpoints -----------------

def _queue_document_upload(content, filename, document_type, client_request_id, options, function, call_args):
    """One request identity owns one immutable upload and one dispatch."""
    with DOCUMENT_TASKS._request_lock:
        if client_request_id:
            with DOCUMENT_TASKS._lock:
                previous_id = next((identifier for identifier, record in DOCUMENT_TASKS._records.items()
                                    if record.state.get("client_request_id") == client_request_id), None)
            previous = DOCUMENT_TASKS.snapshot(previous_id) if previous_id else None
            if previous is not None:
                source = previous.get("document_input") or {}
                if (source.get("sha256") != hashlib.sha256(content).hexdigest()
                        or source.get("bytes") != len(content) or source.get("filename") != filename
                        or source.get("document_type") != document_type or source.get("options") != options):
                    raise HTTPException(status_code=409, detail="本次上传标识已绑定其他文件或设置，请重新选择文件。")
                return {"status": "success", "task_id": previous_id, "client_request_id": client_request_id,
                        **({"project_id":previous["project_id"]} if previous.get("project_id") else {})}
        project_id = None
        if document_type == "pdf" and DOCUMENT_PROJECTS and not PDF_CLOUD_ONLY:
            digest = hashlib.sha256(content).hexdigest()
            existing = next((row for row in DOCUMENT_PROJECTS.find_existing(digest)
                             if row.get("options") == options), None)
            if existing:
                project_id = existing["project_id"]
                DOCUMENT_PROJECTS.touch(project_id)
                live = DOCUMENT_TASKS.snapshot(existing.get("task_id")) if existing.get("task_id") else None
                if live:
                    return {"status":"success","task_id":existing["task_id"],"project_id":project_id,
                            "reused_project":True,"client_request_id":client_request_id}
                return {**_dispatch_document_project(project_id),"reused_project":True,
                        "client_request_id":client_request_id}
        task_id = str(uuid.uuid4())
        if document_type == "pdf" and DOCUMENT_PROJECTS and not PDF_CLOUD_ONLY:
            try:
                project = DOCUMENT_PROJECTS.create(content, filename, options,
                    copy.deepcopy(get_current_curriculum()), task_id)
                project_id = project["project_id"]
            except DocumentProjectError as exc:
                raise HTTPException(400, str(exc)) from exc
        source_input = _register_document_input(task_id, content, document_type, filename, **options)
        try:
            DOCUMENT_TASKS.create(task_id, status="pending", document_type=document_type, temp_assets=[],
                log="任务已排队，正在准备提取题目与配图...", client_request_id=client_request_id,
                document_input=source_input, **({"project_id":project_id} if project_id else {}))
            if DOCUMENT_TASKS.request_cancelled(client_request_id):
                DOCUMENT_TASKS.cancel(task_id)
            else:
                try:
                    DOCUMENT_TASKS.submit(task_id, function, task_id, content, filename, *call_args)
                except ValueError:
                    if not DOCUMENT_TASKS.is_cancelled(task_id):
                        raise
        except TaskQueueFull as exc:
            DOCUMENT_TASKS.remove(task_id)
            DOCUMENT_TASK_INPUTS.pop(task_id, None)
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        return {"status": "success", "task_id": task_id, "client_request_id": client_request_id,
                **({"project_id":project_id,"project_revision":0,"expires_at":project["expires_at"]} if project_id else {})}


PDF_MINERU_FIGURE_MODES = frozenset({"system", "mineru", "existing"})
PDF_OCR_ENGINES = frozenset({"existing", "mineru"})
PDF_OPTIONAL_SETTINGS = frozenset({"whole_page_ocr_dpi", "pdf_mineru_figures", "pdf_ocr_engine", "pdf_parse_model"})


def _valid_pdf_split_model(value):
    return isinstance(value, str) and (not value or bool(re.fullmatch(
        r"(?:DEEPSEEK|SILICONFLOW|BAILIAN|ZHONGZHAN_GPT|ZHONGZHAN_CLAUDE)/[A-Za-z0-9_.:/()\-]{1,160}", value
    )))


@app.post("/api/upload/pdf-task")
def upload_pdf_task(
    file: UploadFile = File(...),
    generate_answers: str = Form("false"),
    page_range: Optional[str] = Form(None),
    pdf_strategy: str = Form("native_preferred"),
    pdf_verify_suspicions: bool = Form(True),
    client_request_id: str = Form(""),
    paper_title: str = Form(""),
    whole_page_ocr_dpi: int = Form(150),
    pdf_mineru_figures: str = Form("system"),
    pdf_ocr_engine: str = Form("existing"),
    pdf_parse_model: str = Form(""),
):
    try:
        from mathbank.mineru_api import mineru_api_token

        client_request_id = _document_request_id(client_request_id)
        if pdf_strategy not in PDF_STRATEGIES:
            return JSONResponse(content={"status": "error", "message": "不支持的 PDF 解析策略。"}, status_code=400)
        if (whole_page_ocr_dpi not in {150, 300} or pdf_mineru_figures not in PDF_MINERU_FIGURE_MODES
                or pdf_ocr_engine not in PDF_OCR_ENGINES or not _valid_pdf_split_model(pdf_parse_model)):
            raise HTTPException(status_code=400, detail="PDF 识图分辨率、配图方式、转录方式或拆题模型无效。")
        if pdf_strategy != "layout_aware":
            whole_page_ocr_dpi, pdf_mineru_figures, pdf_ocr_engine = 150, "system", "existing"
        if (pdf_mineru_figures == "mineru" or pdf_ocr_engine == "mineru") and not mineru_api_token():
            raise HTTPException(status_code=400, detail="请在 API 设置中填写 MinerU API Token。")
        if pdf_parse_model and not resolve_text_provider(pdf_parse_model).api_key:
            raise HTTPException(status_code=400, detail="所选拆题 API 尚未配置凭证，请检查 API 设置。")
        generate_answers_bool = generate_answers.lower() in ("true", "1", "yes")
        
        # 验证文件扩展名
        filename = file.filename or ""
        if not filename.lower().endswith(".pdf"):
            return JSONResponse(
                content={"status": "error", "message": "上传文件格式不正确，必须为 .pdf 格式！"},
                status_code=400
            )
            
        # Incremental cap avoids loading an arbitrarily large multipart file.
        try:
            content = read_stream_limited(file.file, MAX_PDF_BYTES)
        except UploadTooLargeError:
            return JSONResponse(
                content={"status": "error", "message": f"PDF 文件过大，请上传 {MAX_PDF_BYTES // (1024 * 1024)}MB 以内的试卷文件！"},
                status_code=413
            )
        if not content.lstrip().startswith(b"%PDF-"):
            return JSONResponse(
                content={"status": "error", "message": "文件内容不是有效的 PDF 文档！"},
                status_code=400,
            )
            
        options = dict(
            generate_answers=generate_answers_bool, page_range=page_range, pdf_strategy=pdf_strategy,
            pdf_verify_suspicions=bool(pdf_verify_suspicions) if pdf_strategy == "layout_aware" else False,
            paper_title=paper_title.strip())
        visual_options = {}
        if whole_page_ocr_dpi != 150:
            visual_options["whole_page_ocr_dpi"] = whole_page_ocr_dpi
        if pdf_mineru_figures != "system":
            visual_options["pdf_mineru_figures"] = pdf_mineru_figures
        if pdf_ocr_engine != "existing":
            visual_options["pdf_ocr_engine"] = pdf_ocr_engine
        if pdf_parse_model:
            visual_options["pdf_parse_model"] = pdf_parse_model
        options.update(visual_options)
        worker = partial(run_pdf_parsing_task, **visual_options) if visual_options else run_pdf_parsing_task
        return _queue_document_upload(content, filename, "pdf", client_request_id, options,
            worker, (generate_answers_bool, page_range, pdf_strategy, options["pdf_verify_suspicions"]))
    except HTTPException:
        raise
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"创建 PDF 解析任务失败: {str(e)}"},
            status_code=500
        )


@serialize_asset_lifecycle
def _delete_task_temp_assets(paths: list) -> int:
    """Retain task files recoverably so old drafts and result URLs still work."""
    removed = 0
    tmp_root = Path(TMP_UPLOAD_DIR).resolve()
    # Old clients/databases may still contain durable references into tmp.
    # Keep them in place for exports and full backups as well as HTTP reads.
    from mathbank.database import SessionLocal
    try:
        with SessionLocal() as db:
            referenced = _referenced_question_assets(db)
        if DOCUMENT_PROJECTS:
            for url in DOCUMENT_PROJECTS.referenced_assets():
                try:
                    referenced.add(resolve_upload_asset(url, uploads_dir=UPLOAD_DIR,
                        url_prefix=UPLOAD_DIR_REL, require_file=False))
                except AssetSecurityError:
                    pass
    except Exception as exc:
        print(f"[Storage Retention] Could not verify task image references; kept files ({type(exc).__name__}).")
        return 0
    for url in paths or []:
        try:
            full_path = resolve_upload_asset(
                str(url),
                uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL,
                require_file=False,
            )
        except AssetSecurityError:
            continue
        if full_path.parent != tmp_root or full_path in referenced:
            continue
        if full_path.is_file():
            try:
                removed += int(quarantine_asset(
                    str(url), uploads_dir=UPLOAD_DIR,
                    url_prefix=UPLOAD_DIR_REL, reason="document-task-expired-or-cancelled",
                ))
            except (OSError, AssetLifecycleError):
                pass
    return removed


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


@app.post("/api/upload/docx-task")
def upload_docx_task(
    file: UploadFile = File(...),
    generate_answers: str = Form("false"),
    docx_verify_suspicions: str = Form("true"),
    client_request_id: str = Form(""),
    paper_title: str = Form(""),
):
    try:
        client_request_id = _document_request_id(client_request_id)
        generate_answers_bool = generate_answers.lower() in ("true", "1", "yes")
        
        # 验证文件扩展名
        filename = file.filename or ""
        if not filename.lower().endswith(".docx"):
            return JSONResponse(
                content={"status": "error", "message": "上传文件格式不正确，必须为 .docx 格式！"},
                status_code=400
            )
            
        try:
            content = read_stream_limited(file.file, MAX_PDF_BYTES)
        except UploadTooLargeError:
            return JSONResponse(
                content={"status": "error", "message": f"Word 文件过大，请上传 {MAX_PDF_BYTES // (1024 * 1024)}MB 以内的试卷文件！"},
                status_code=413
            )
        if len(content) < 4 or content[:4] != b"PK\x03\x04":
            return JSONResponse(
                content={"status": "error", "message": "文件内容不是有效的 Word DOCX 压缩包！"},
                status_code=400,
            )
            
        options = dict(
            generate_answers=generate_answers_bool,
            docx_verify_suspicions=docx_verify_suspicions.lower() in ("true", "1", "yes"),
            paper_title=paper_title.strip())
        return _queue_document_upload(content, filename, "docx", client_request_id, options,
            run_docx_parsing_task, (generate_answers_bool, options["docx_verify_suspicions"]))
    except HTTPException:
        raise
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"创建 Word 解析任务失败: {str(e)}"},
            status_code=500
        )


@app.get("/api/tasks/by-request/{client_request_id}/status")
def get_document_task_by_request(client_request_id: str):
    request_id = _document_request_id(client_request_id)
    if not request_id:
        raise HTTPException(status_code=400, detail="缺少文档请求标识。")
    with DOCUMENT_TASKS._lock:
        task_id = next((key for key, record in DOCUMENT_TASKS._records.items()
                        if record.state.get("client_request_id") == request_id), None)
    task = DOCUMENT_TASKS.snapshot(task_id) if task_id else None
    if task is not None:
        return _document_status(task_id, task)
    if DOCUMENT_TASKS.request_cancelled(request_id):
        return {"status": "cancelled", "client_request_id": request_id, "can_resume": False}
    raise HTTPException(status_code=404, detail="尚未找到本次上传任务，请稍后重新连接。")


@app.post("/api/tasks/cancel-by-request")
def cancel_document_task_by_request(payload: dict):
    request_id = _document_request_id(payload.get("client_request_id"))
    if not request_id:
        raise HTTPException(status_code=400, detail="缺少文档请求标识。")
    records = DOCUMENT_TASKS.cancel_by_request(request_id, document_type=payload.get("document_type"))
    if any(record and record.get("status") in {"completed", "error"} for record in records):
        return {"status": "success", "cancelled": False, "task_status": records[0]["status"],
                "task_id": records[0].get("task_id")}
    return {"status": "success", "cancelled": bool(records), "cancellation_pending": not bool(records)}


@app.post("/api/tasks/{task_id}/resume")
def resume_document_task(task_id: str):
    task = DOCUMENT_TASKS.snapshot(task_id)
    if not task or not task.get("document_input"):
        raise HTTPException(status_code=404, detail="没有可继续处理的原文档。")
    pdf_partial_resume = _can_resume_cloud_pdf_partial(task_id, task)
    split_retry = task.get("pdf_split_resume_state") if _can_retry_pdf_split(task_id, task) else None
    if task.get("status") not in {"error", "interrupted"} and not pdf_partial_resume:
        raise HTTPException(status_code=409, detail="该任务当前不能继续处理。")
    if PDF_CLOUD_ONLY and task.get("document_type") == "pdf" and not (pdf_partial_resume or split_retry):
        raise HTTPException(status_code=409, detail="PDF 已恢复原版处理流程，请重新上传试卷。")
    source = task["document_input"]
    content = _read_document_source(task_id, task)
    if source.get("curriculum_sha256") != _document_curriculum_sha256():
        raise HTTPException(status_code=409, detail="教材目录已变化，请保留原结果与原文件，重新上传后按当前教材分类。")
    options = source.get("options")
    option_names = ({"generate_answers", "page_range", "pdf_strategy", "pdf_verify_suspicions", "paper_title"}
                    if source.get("document_type") == "pdf" else
                    {"generate_answers", "docx_verify_suspicions", "paper_title"})
    optional = PDF_OPTIONAL_SETTINGS if source.get("document_type") == "pdf" else frozenset()
    if (source.get("document_type") not in {"pdf", "docx"} or not isinstance(options, dict)
            or set(options) - optional != option_names or not isinstance(source.get("filename"), str)):
        raise HTTPException(status_code=409, detail="原文档解析设置不完整，请重新上传。")
    if (type(options.get("generate_answers")) is not bool or not isinstance(options.get("paper_title"), str)
            or (source["document_type"] == "pdf" and (
                type(options.get("pdf_verify_suspicions")) is not bool
                or options.get("pdf_strategy") not in PDF_STRATEGIES
                or type(options.get("whole_page_ocr_dpi", 150)) is not int
                or options.get("whole_page_ocr_dpi", 150) not in {150, 300}
                or options.get("pdf_mineru_figures", "system") not in PDF_MINERU_FIGURE_MODES
                or options.get("pdf_ocr_engine", "existing") not in PDF_OCR_ENGINES
                or not _valid_pdf_split_model(options.get("pdf_parse_model", ""))
                or (options.get("page_range") is not None and not isinstance(options["page_range"], str))))
            or (source["document_type"] == "docx" and type(options.get("docx_verify_suspicions")) is not bool)):
        raise HTTPException(status_code=409, detail="原文档解析设置无效，请重新上传。")
    options = dict(options)
    options.pop("paper_title", None)
    function = run_pdf_parsing_task if source["document_type"] == "pdf" else run_docx_parsing_task
    checkpoint = (task.get("pdf_resume_state") if source["document_type"] == "pdf"
                  else task.get("docx_resume_state") or task.get("docx_source_cache"))
    if split_retry:
        options["split_retry"] = split_retry
    try:
        if pdf_partial_resume:
            _restart_cloud_pdf_partial(task_id)
        else:
            DOCUMENT_TASKS.restart(task_id)
        DOCUMENT_TASKS.submit(task_id, function, task_id, content, source["filename"],
                              **options, resume_state=checkpoint)
    except TaskQueueFull as exc:
        DOCUMENT_TASKS.fail(task_id, str(exc))
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"status": "success", "task_id": task_id}



def _restore_document_project_asset(url):
    """Old task TTL may have retired pixels before the project was adopted."""
    path = resolve_upload_asset(url, uploads_dir=UPLOAD_DIR,
                               url_prefix=UPLOAD_DIR_REL, require_file=False)
    if not path.exists():
        from mathbank.asset_lifecycle import restore_asset
        restore_asset(path, uploads_dir=UPLOAD_DIR)
    return path


@project_dispatch_guard(lambda: DOCUMENT_TASKS, lambda: DOCUMENT_PROJECTS)
def _dispatch_document_project(project_id, analyze=False):
    service = _document_project_service()
    if not service:
        raise HTTPException(404,"本地工程服务未启用。")
    metadata = DOCUMENT_PROJECTS.touch(project_id)
    previous = DOCUMENT_PROJECTS.load_task(project_id)
    old_task_id = metadata.get("task_id")
    live = DOCUMENT_TASKS.snapshot(old_task_id) if old_task_id else None
    if live and old_task_id in service.active_task_ids():
        raise HTTPException(409,"该工程仍在处理中，请等待当前任务结束。")
    draft = DOCUMENT_PROJECTS.get_draft(project_id).get("payload") or {}
    state = service.checkpoint(project_id,analyze=analyze)
    content = DOCUMENT_PROJECTS.load_source(project_id)
    options = dict(metadata["options"])
    task_id = str(uuid.uuid4())
    if state:
        from mathbank.pdf_task_resume import prepare_pdf_checkpoint, seal_pdf_checkpoint
        state = prepare_pdf_checkpoint(state,task_id=state["task_id"],
            document_sha256=metadata["source_sha256"],page_indices=state["page_indices"],
            strategy=state["strategy"],verify_suspicions=state["verify_suspicions"],
            resolve_asset=_restore_document_project_asset)
        old_namespace = state.get("source_namespace") or state["task_id"].replace("-", "")[:16]
        state["run"] -= 1  # The worker, rather than this validation, owns the next run number.
        state.update(task_id=task_id,source_namespace=old_namespace)
        if analyze:
            state.pop("accepted_split",None)
            state.pop("split_input",None)
            state["page_edits"] = copy.deepcopy(draft.get("page_edits") or [])
            state["analyze_local_only"] = True
            state["force_structure"] = True
        state = seal_pdf_checkpoint(state,assets=[],resolve_asset=_restore_document_project_asset)
    source_input = _register_document_input(task_id,content,"pdf",metadata["filename"],**options)
    DOCUMENT_PROJECTS.bind_task(project_id,task_id)
    carried_assets = []
    for url in previous.get("temp_assets") or []:
        if state and url not in state.get("assets", {}):
            path = resolve_upload_asset(url, uploads_dir=UPLOAD_DIR,
                url_prefix=UPLOAD_DIR_REL, require_file=False)
            if path.name.startswith(("pdf_page_", "pdf_detail_", "pdf_ocr300_")) and not path.is_file():
                # Failed registration of an obsolete navigation/detail cache
                # is not part of the sealed source and can be rendered anew.
                continue
        carried_assets.append(url)
    base = dict(project_id=project_id,document_type="pdf",document_input=source_input,
                temp_assets=carried_assets,
                diagnostics=copy.deepcopy(previous.get("diagnostics") or {}),
                pdf_source_pages=copy.deepcopy(previous.get("pdf_source_pages") or []))
    if state:
        base["pdf_resume_state"] = state
    pending_fragment_source = bool(state
        and state.get("transcription_protocol") == "mathbank.pdf-page-fragments.v2"
        and any(str(index) not in state.get("pages", {})
            for index in state["page_indices"]
            if index not in state.get("blank_page_indices", [])))
    if draft.get("questions") and not analyze and not pending_fragment_source:
        restored_diagnostics = copy.deepcopy(draft.get("diagnostics") or previous.get("diagnostics") or {})
        restored_diagnostics["pdf_draft_restore"] = {"working_copy": True}
        restored_partial = draft.get("partial")
        if type(restored_partial) is not bool:
            restored_partial = previous.get("partial")
        if type(restored_partial) is not bool:
            local_draft = restored_diagnostics.get("pdf_local_draft") or {}
            restored_partial = bool(restored_diagnostics.get("pdf_project_partial")
                or local_draft.get("status") in {"manual", "partial"}
                or local_draft.get("unresolved_ranges") or local_draft.get("manual_reasons"))
        DOCUMENT_TASKS.create(task_id,**base)
        DOCUMENT_TASKS.complete(task_id,data=draft["questions"],log="已恢复本地校对稿，可继续编辑或入库。",
            partial=restored_partial,
            page_images=draft.get("pageImages") or previous.get("page_images") or [],
            page_numbers=draft.get("pageNumbers") or previous.get("page_numbers") or [],
            diagnostics=restored_diagnostics)
    else:
        DOCUMENT_TASKS.create(task_id,status="pending",log="正在复用本地工程中的已完成阶段...",**base)
        try:
            DOCUMENT_TASKS.submit(task_id,run_pdf_parsing_task,task_id,content,metadata["filename"],
                generate_answers=options.get("generate_answers",False),page_range=options.get("page_range"),
                pdf_strategy=options.get("pdf_strategy","layout_aware"),
                pdf_verify_suspicions=options.get("pdf_verify_suspicions",True),resume_state=state,
                **{key: value for key, value in options.items() if key in PDF_OPTIONAL_SETTINGS})
        except TaskQueueFull as exc:
            DOCUMENT_TASKS.fail(task_id,"当前任务较多，工程已保留，请稍后继续。")
            raise HTTPException(429,str(exc)) from exc
    return {"status":"success","task_id":task_id,"project_id":project_id,
            "project_revision":metadata["revision"],"expires_at":metadata["expires_at"]}


@serialize_asset_lifecycle
def _release_document_project_assets(urls):
    """Purge only owned page/detail caches; question figures remain recoverable."""
    if not urls:
        return {"deleted":0,"retained_figures":0}
    from mathbank.database import SessionLocal
    try:
        protected = DOCUMENT_PROJECTS.referenced_assets() if DOCUMENT_PROJECTS else set()
        with SessionLocal() as db:
            referenced = _referenced_question_assets(db)
        with DOCUMENT_TASKS._lock:
            for record in DOCUMENT_TASKS._records.values():
                if record.future is not None:
                    protected.update(record.state.get("temp_assets") or [])
    except Exception:
        return {"deleted":0,"retained":len(urls or []),"cleanup_pending":True}
    deleted = 0
    figures = []
    for url in set(urls or []):
        if url in protected:
            continue
        try:
            path = resolve_upload_asset(url,uploads_dir=UPLOAD_DIR,url_prefix=UPLOAD_DIR_REL,require_file=False)
            if path.parent != Path(TMP_UPLOAD_DIR).resolve() or path in referenced:
                continue
            if path.name.startswith(("pdf_page_","pdf_detail_","pdf_ocr300_")) and path.is_file() and not path.is_symlink():
                path.unlink()
                deleted += 1
            else:
                figures.append(url)
        except (AssetSecurityError,OSError):
            continue
    if figures:
        _delete_task_temp_assets(figures)
    return {"deleted":deleted,"retained_figures":len(figures)}


def _maintain_document_projects():
    while not _DOCUMENT_PROJECT_STOP.is_set():
        try:
            service = _document_project_service()
            if service:
                result = DOCUMENT_PROJECTS.cleanup(active_task_ids=service.active_task_ids())
                _release_document_project_assets(result.get("temp_assets") or [])
        except Exception as exc:
            print(f"[Document Projects] Cache cleanup deferred ({type(exc).__name__}).")
        _DOCUMENT_PROJECT_STOP.wait(60)


from mathbank.document_project_api import register_document_project_routes
register_document_project_routes(app,get_service=_document_project_service,
    dispatch_project=_dispatch_document_project,release_assets=_release_document_project_assets)


def _read_document_source(task_id, task):
    source = task.get("document_input")
    if (not isinstance(source, dict) or type(source.get("bytes")) is not int
            or not 0 <= source["bytes"] <= MAX_PDF_BYTES
            or not isinstance(source.get("sha256"), str)):
        raise HTTPException(status_code=409, detail="原文档恢复记录不完整，请重新上传。")
    try:
        content = (DOCUMENT_TASK_STORE.source(task_id) if DOCUMENT_TASK_STORE and not (
            PDF_CLOUD_ONLY and source.get("document_type") == "pdf") else DOCUMENT_TASK_INPUTS[task_id])
    except (OSError, KeyError, ValueError):
        raise HTTPException(status_code=409, detail="恢复所需的原文档已不可用，请重新上传。")
    if len(content) != source["bytes"] or hashlib.sha256(content).hexdigest() != source["sha256"]:
        raise HTTPException(status_code=409, detail="原文档已变化，未发送任何识别请求。")
    return content


@app.get("/api/tasks/{task_id}/source")
def download_document_source(task_id: str):
    from urllib.parse import quote
    task = DOCUMENT_TASKS.snapshot(task_id)
    if not task or not task.get("document_input"):
        raise HTTPException(status_code=404, detail="没有可下载的原文档。")
    content = _read_document_source(task_id, task)
    source = task["document_input"]
    filename = str(source.get("filename") or ("原文档.pdf" if source.get("document_type") == "pdf" else "原文档.docx"))
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    media_type = ("application/pdf" if source.get("document_type") == "pdf"
                  else "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return Response(content=content, media_type=media_type,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")})


@app.get("/api/tasks/{task_id}/status")
def get_pdf_task_status(task_id: str, include_pdf_preview: bool = True):
    task = DOCUMENT_TASKS.snapshot(task_id)
    if not task:
        return JSONResponse(
            content={"status": "error", "message": "未找到对应的任务 ID！"},
            status_code=404
        )
    if not include_pdf_preview and task.get("status") == "source_verification" and task.get("pdf_review_preview"):
        task.pop("data", None)
    return _document_status(task_id, task)


@app.post("/api/tasks/{task_id}/retain")
def retain_document_task(task_id: str):
    if DOCUMENT_TASKS.retain(task_id):
        return {"status": "success"}
    raise HTTPException(status_code=404, detail="任务已过期或不可续期；已生成图片仍可通过原地址恢复。")


@app.post("/api/tasks/{task_id}/cancel")
def cancel_pdf_task(task_id: str):
    current = DOCUMENT_TASKS.snapshot(task_id)
    if current is None:
        return JSONResponse(
            content={"status": "error", "message": "未找到对应的任务 ID！"},
            status_code=404
        )

    current_status = current.get("status")
    if current_status in {"completed", "error"}:
        # Never delete assets belonging to a task that already produced a
        # result.  The previous behavior reported success and could remove
        # completed PDF crop files after a late ESC/click.
        return JSONResponse(
            content={
                "status": "error",
                "message": "任务已结束，无法再中止。",
                "task_status": current_status,
            },
            status_code=409,
        )
    if current_status == "cancelled":
        return {
            "status": "success",
            "message": "任务已中止。",
            "task_status": "cancelled",
        }

    task = DOCUMENT_TASKS.cancel(task_id)
    if task is None:  # Defensive race guard; records are not normally removed here.
        return JSONResponse(
            content={"status": "error", "message": "未找到对应的任务 ID！"},
            status_code=404,
        )
    if task.get("status") != "cancelled":
        # The worker may have completed between the snapshot above and the
        # atomic cancel call.  Never delete assets from that completed result.
        return JSONResponse(
            content={
                "status": "error",
                "message": "任务已结束，无法再中止。",
                "task_status": task.get("status"),
            },
            status_code=409,
        )
    if task.get("pdf_review_preview") and task.get("data"):
        return {"status": "success", "message": "已停止核验，当前题卡及原页仍可校对。",
                "task_status": "cancelled"}
    removed = _delete_task_temp_assets(list(task.get("temp_assets", [])))
    return {
        "status": "success",
        "message": f"任务已成功中止，已清理 {removed} 个临时资产",
        "task_status": "cancelled",
    }


@app.post("/api/ai/clear-temp-crops")
def clear_temp_crops(payload: dict):
    """物理删除传递来的未入库临时裁剪图片路径"""
    try:
        paths = payload.get("paths", [])
        if not isinstance(paths, list):
            raise ValueError("paths 必须是数组。")
        removed_count = _delete_task_temp_assets(paths)
        return {"status": "success", "message": f"成功物理清除 {removed_count} 张废弃插图图片。"}
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"清理临时插图出错: {str(e)}"},
            status_code=500
        )


# ----------------- Paper Generation API Endpoints -----------------

app.include_router(create_paper_router(
    get_active_version_code=get_active_version_code,
    schedule_database_export=schedule_database_export,
))


def _prepare_paper_export_questions(questions_input, db: Session) -> list[dict]:
    return prepare_paper_export_questions(questions_input, db, get_active_version_code)


@app.get("/api/paper/export/preflight/{report_id}")
def get_paper_export_preflight(report_id: str):
    """Read the bounded local audit snapshot associated with one export."""
    try:
        return {"status": "success", "preflight": read_export_preflight(report_id)}
    except (OSError, ValueError):
        return JSONResponse(content={"status": "error", "message": "导出预检记录不存在或已过期。"}, status_code=404)


@app.post("/api/paper/export/tex")
def export_paper_tex(payload: dict, db: Session = Depends(get_db)):
    """导出 LaTeX 源码 ZIP 压缩包"""
    try:
        title = payload.get("title", "2026年高中数学模拟考试试卷")
        subtitle = payload.get("subtitle", "")
        paper_type = payload.get("paper_type", "exam")
        show_secret = payload.get("show_secret", True)
        show_notice = payload.get("show_notice", True)
        questions_input = payload.get("questions", [])
        questions_data = _prepare_paper_export_questions(questions_input, db)
                
        tex_main = build_latex_document(title, subtitle, paper_type, questions_data, include_answers=False, show_secret=show_secret, show_notice=show_notice, question_types=METADATA_CACHE.get("question_types", []), section_order=payload.get("section_order"))
        tex_ans = build_latex_document(title + " (参考答案与解析)", subtitle, paper_type, questions_data, include_answers=True, show_secret=show_secret, show_notice=show_notice, question_types=METADATA_CACHE.get("question_types", []), section_order=payload.get("section_order"))
        
        if paper_type == "exam_19":
            tex_answer_sheet = build_answer_sheet_latex(title, subtitle, questions_data)
        else:
            tex_answer_sheet = None

        preflight, image_paths = preflight_paper_export(questions_data,
            {"paper": tex_main, "answers": tex_ans, "answer_sheet": tex_answer_sheet},
            target="tex", uploads_dir=UPLOAD_DIR, upload_url_prefix=UPLOAD_DIR_REL)
        zip_bytes = create_tex_zip_package(title, tex_main, tex_ans, image_paths, answer_sheet_tex=tex_answer_sheet, preflight_report=preflight)
        
        from urllib.parse import quote
        safe_title = re.sub(r'[/\\?%*:|"<>]', '_', title.strip()) or "试卷"
        encoded_filename = quote(f"{safe_title}.zip")
        return Response(content=zip_bytes, media_type="application/zip", headers={
            "X-Export-Preflight-ID": preflight["id"],
            "Content-Disposition": f"attachment; filename=\"paper_export.zip\"; filename*=utf-8''{encoded_filename}"
        })
    except ExportPreflightError as e:
        return JSONResponse(content={"status": "error", "message": str(e), "preflight": e.report}, status_code=400)
    except PaperExportValidationError as e:
        return JSONResponse(content={"status": "error", "message": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse(content={"status": "error", "message": f"生成 LaTeX 源码失败: {str(e)}"}, status_code=500)

@app.post("/api/paper/export/bundle")
def export_paper_bundle(payload: dict, db: Session = Depends(get_db)):
    """一键导出合并全套 Zip 压缩包（包含 LaTeX 源码、相关插图以及已编译好的 PDF）"""
    try:
        title = payload.get("title", "2026年高中数学模拟考试试卷")
        subtitle = payload.get("subtitle", "")
        paper_type = payload.get("paper_type", "exam")
        show_secret = payload.get("show_secret", True)
        show_notice = payload.get("show_notice", True)
        questions_input = payload.get("questions", [])
        questions_data = _prepare_paper_export_questions(questions_input, db)
                
        tex_main = build_latex_document(title, subtitle, paper_type, questions_data, include_answers=False, show_secret=show_secret, show_notice=show_notice, question_types=METADATA_CACHE.get("question_types", []), section_order=payload.get("section_order"))
        tex_ans = build_latex_document(title + " (参考答案与解析)", subtitle, paper_type, questions_data, include_answers=True, show_secret=show_secret, show_notice=show_notice, question_types=METADATA_CACHE.get("question_types", []), section_order=payload.get("section_order"))
        
        if paper_type == "exam_19":
            tex_answer_sheet = build_answer_sheet_latex(title, subtitle, questions_data)
        else:
            tex_answer_sheet = None

        preflight, image_paths = preflight_paper_export(questions_data,
            {"paper": tex_main, "answers": tex_ans, "answer_sheet": tex_answer_sheet},
            target="bundle", uploads_dir=UPLOAD_DIR, upload_url_prefix=UPLOAD_DIR_REL)

        compiled = {}
        for name, source in (("试卷正文", tex_main), ("参考答案与解析", tex_ans), ("答题卡", tex_answer_sheet)):
            if not source:
                continue
            pdf_bytes, compile_log = compile_tex_to_pdf(source, image_paths)
            if not pdf_bytes:
                diagnostic = explain_latex_compile_error(compile_log, source)
                diagnostic["document"] = name
                return JSONResponse(content={
                    "status": "error", "message": f"{name}：{diagnostic['summary']}。未生成不完整归档。",
                    "diagnostic": diagnostic, "preflight": preflight,
                }, status_code=400)
            compiled[name] = pdf_bytes
        main_pdf_bytes = compiled["试卷正文"]
        ans_pdf_bytes = compiled["参考答案与解析"]
        answer_sheet_pdf_bytes = compiled.get("答题卡")

        zip_bytes = create_full_bundle_zip_package(
            title, tex_main, tex_ans, image_paths,
            answer_sheet_tex=tex_answer_sheet,
            main_pdf_bytes=main_pdf_bytes,
            ans_pdf_bytes=ans_pdf_bytes,
            answer_sheet_pdf_bytes=answer_sheet_pdf_bytes,
            preflight_report=preflight,
        )
        
        from urllib.parse import quote
        safe_title = re.sub(r'[/\\?%*:|"<>]', '_', title.strip()) or "试卷"
        filename = f"{safe_title}_全套归档.zip"
        encoded_filename = quote(filename)
        return Response(content=zip_bytes, media_type="application/zip", headers={
            "X-Export-Preflight-ID": preflight["id"],
            "Content-Disposition": f"attachment; filename=\"paper_bundle.zip\"; filename*=utf-8''{encoded_filename}"
        })
    except ExportPreflightError as e:
        return JSONResponse(content={"status": "error", "message": str(e), "preflight": e.report}, status_code=400)
    except PaperExportValidationError as e:
        return JSONResponse(content={"status": "error", "message": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse(content={"status": "error", "message": f"生成全套合并包失败: {str(e)}"}, status_code=500)

def explain_latex_compile_error(log_text: str, tex_content: str) -> dict:
    """Explain one compile failure locally, then enrich it with the parse model."""
    diagnostic = build_local_latex_diagnostic(log_text, tex_content)
    parse_model = os.getenv("PREFER_PARSE_MODEL") or os.getenv(
        "DEEPSEEK_PARSE_MODEL", "deepseek-flash"
    )
    # A missing or stale AI setting must never hide the local compiler evidence.
    if diagnostic.get("kind") == "missing_glyph":
        diagnostic["ai_note"] = "缺字及公式写法已由本地编译日志诊断。"
        return diagnostic
    try:
        provider = resolve_text_provider(parse_model)
    except (ValueError, TypeError, KeyError):
        diagnostic["ai_note"] = "试卷拆解模型配置不可用，当前显示本地诊断结果。"
        return diagnostic
    if not provider.api_key:
        diagnostic["ai_note"] = "试卷拆解模型未配置，当前显示本地诊断结果。"
        return diagnostic

    system_prompt, user_prompt = build_latex_error_explanation_prompts(diagnostic)
    payload = {
        "model": provider.model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
        "max_tokens": 1200,
    }
    payload = apply_model_thinking_policy(
        payload,
        provider=provider,
        task="latex_diagnostic",
    )

    try:
        response = post_chat_completion(
            provider,
            payload,
            timeout=AI_REQUEST_TIMEOUT_SECONDS,
            provider_name=provider.provider_label,
        )
        raw_text = response.json()["choices"][0]["message"]["content"].strip()
        ai_value = parse_ai_json(raw_text)
        return merge_ai_latex_diagnostic(diagnostic, ai_value)
    except Exception:
        diagnostic["ai_note"] = "AI 暂时无法解释该错误，当前显示本地诊断结果。"
        return diagnostic


@app.post("/api/paper/export/pdf")
def export_paper_pdf(payload: dict, db: Session = Depends(get_db)):
    """在线静默编译生成高清 PDF"""
    try:
        title = payload.get("title", "2026年高中数学模拟考试试卷")
        subtitle = payload.get("subtitle", "")
        paper_type = payload.get("paper_type", "exam_19")
        target = payload.get("target", "paper")  # "paper" or "sheet"
        include_answers = payload.get("include_answers", False)
        show_secret = payload.get("show_secret", True)
        show_notice = payload.get("show_notice", True)
        questions_input = payload.get("questions", [])
        questions_data = _prepare_paper_export_questions(questions_input, db)
                
        if target == "sheet":
            tex_content = build_answer_sheet_latex(title, subtitle, questions_data)
        else:
            tex_content = build_latex_document(title, subtitle, paper_type, questions_data, include_answers=include_answers, show_secret=show_secret, show_notice=show_notice, question_types=METADATA_CACHE.get("question_types", []), section_order=payload.get("section_order"))

        preflight, image_paths = preflight_paper_export(questions_data,
            {"answer_sheet" if target == "sheet" else "paper": tex_content},
            target="pdf", uploads_dir=UPLOAD_DIR, upload_url_prefix=UPLOAD_DIR_REL)
        pdf_bytes, log_or_err = compile_tex_to_pdf(tex_content, image_paths)
        
        if pdf_bytes:
            filename = f"sheet_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf" if target == "sheet" else f"paper_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            return Response(content=pdf_bytes, media_type="application/pdf", headers={
                "X-Export-Preflight-ID": preflight["id"],
                "Content-Disposition": f'inline; filename="{filename}"'
            })
        else:
            diagnostic = explain_latex_compile_error(log_or_err, tex_content)
            diagnostic["document"] = "答题卡" if target == "sheet" else ("参考答案与解析" if include_answers else "试卷正文")
            return JSONResponse(
                content={
                    "status": "error",
                    "message": diagnostic.get("summary", "PDF 编译失败"),
                    "diagnostic": diagnostic,
                    "preflight": preflight,
                },
                status_code=400,
            )
    except ExportPreflightError as e:
        return JSONResponse(content={"status": "error", "message": str(e), "preflight": e.report}, status_code=400)
    except PaperExportValidationError as e:
        return JSONResponse(content={"status": "error", "message": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse(content={"status": "error", "message": f"编译 PDF 异常: {str(e)}"}, status_code=500)


@app.get("/api/runtime/pandoc/status")
def get_pandoc_runtime_status():
    """Report whether Word-native formula conversion is currently available."""
    install_state = PANDOC_INSTALL_MANAGER.snapshot()
    if install_state.get("status") in {"queued", "downloading", "verifying"}:
        return {"status": "success", "pandoc": install_state}
    return {"status": "success", "pandoc": pandoc_status()}


@app.post("/api/runtime/pandoc/install")
def install_pandoc_runtime():
    """Start or join the single verified app-local Pandoc installation task."""
    state = PANDOC_INSTALL_MANAGER.ensure()
    status_code = 200 if state.get("status") == "ready" else 202
    return JSONResponse(
        status_code=status_code,
        content={"status": "success", "pandoc": state},
    )


@app.get("/api/runtime/pandoc/install/{task_id}")
def get_pandoc_install_status(task_id: str):
    state = PANDOC_INSTALL_MANAGER.snapshot()
    if not state.get("task_id") or state.get("task_id") != task_id:
        return JSONResponse(
            status_code=404,
            content={"status": "error", "message": "Pandoc 安装任务不存在或已过期。"},
        )
    return {"status": "success", "pandoc": state}


@app.post("/api/paper/export/word")
def export_paper_word(payload: dict, db: Session = Depends(get_db)):
    """导出包含试卷正文与含答案解析两个 Word 文件的 ZIP 压缩包。"""
    try:
        title = payload.get("title", "2026年高中数学模拟考试试卷")
        subtitle = payload.get("subtitle", "")
        paper_type = payload.get("paper_type", "exam")
        show_secret = payload.get("show_secret", True)
        show_notice = payload.get("show_notice", True)
        questions_input = payload.get("questions", [])
        as_single_docx = bool(payload.get("as_single_docx", False))
        include_answers = bool(payload.get("include_answers", False))
        questions_data = _prepare_paper_export_questions(questions_input, db)

        from urllib.parse import quote
        safe_title = re.sub(r'[/\\?%*:|"<>]', "_", title.strip()) or "试卷"

        if as_single_docx:
            docx_bytes, diagnostics = build_word_document(
                title,
                subtitle,
                paper_type,
                questions_data,
                include_answers=include_answers,
                show_secret=show_secret,
                show_notice=show_notice,
                uploads_dir=UPLOAD_DIR,
                question_types=METADATA_CACHE.get("question_types", []),
                section_order=payload.get("section_order"),
            )
            suffix = "_含答案与解析" if include_answers else ""
            filename = f"{safe_title}{suffix}.docx"
            encoded_filename = quote(filename)
            return Response(
                content=docx_bytes,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={
                    "Content-Disposition": f"attachment; filename=\"paper.docx\"; filename*=utf-8''{encoded_filename}",
                    "X-Word-Native-Formulas": str(diagnostics.get("native_formulas", 0)),
                    "X-Word-Fallback-Formulas": str(diagnostics.get("fallback_formulas", 0)),
                    "X-Word-Failed-Formulas": str(diagnostics.get("failed_formulas", 0)),
                    "X-Word-Missing-Images": str(diagnostics.get("missing_images", 0)),
                    "X-Word-Answer-Card-Omitted": "1" if diagnostics.get("answer_card_omitted") else "0",
                },
            )

        # Default: build clean student docx and full teacher docx with answers into a ZIP bundle
        main_docx, main_diag = build_word_document(
            title,
            subtitle,
            paper_type,
            questions_data,
            include_answers=False,
            show_secret=show_secret,
            show_notice=show_notice,
            uploads_dir=UPLOAD_DIR,
            question_types=METADATA_CACHE.get("question_types", []),
            section_order=payload.get("section_order"),
        )
        ans_docx, ans_diag = build_word_document(
            title,
            subtitle,
            paper_type,
            questions_data,
            include_answers=True,
            show_secret=show_secret,
            show_notice=show_notice,
            uploads_dir=UPLOAD_DIR,
            question_types=METADATA_CACHE.get("question_types", []),
            section_order=payload.get("section_order"),
        )

        zip_bytes = create_word_bundle_zip(title, main_docx, ans_docx)
        filename = f"{safe_title}_Word打包.zip"
        encoded_filename = quote(filename)
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename=\"paper_word_bundle.zip\"; filename*=utf-8''{encoded_filename}",
                "X-Word-Native-Formulas": str(main_diag.get("native_formulas", 0) + ans_diag.get("native_formulas", 0)),
                "X-Word-Fallback-Formulas": str(main_diag.get("fallback_formulas", 0) + ans_diag.get("fallback_formulas", 0)),
                "X-Word-Failed-Formulas": str(main_diag.get("failed_formulas", 0) + ans_diag.get("failed_formulas", 0)),
                "X-Word-Missing-Images": str(main_diag.get("missing_images", 0) + ans_diag.get("missing_images", 0)),
                "X-Word-Answer-Card-Omitted": "1" if main_diag.get("answer_card_omitted") else "0",
            },
        )
    except PaperExportValidationError as e:
        return JSONResponse(
            content={"status": "error", "message": str(e)}, status_code=400
        )
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "message": f"生成 Word 试卷包失败: {str(e)}"},
            status_code=500,
        )

# ----------------- Mount Static Folder last to allow API override -----------------
app.mount("/static", RetainedUploadStaticFiles(
    directory=str(STATIC_DIR), uploads_dir=UPLOAD_DIR, url_prefix=UPLOAD_DIR_REL,
), name="static")
