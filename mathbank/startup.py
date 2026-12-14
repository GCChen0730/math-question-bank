"""Startup —— 由 main.py 迁入的领域实现。

函数签名保持不变；对 main 命名空间的全局引用经 ``host``（即 main 模块）
晚绑定，保证 ``monkeypatch main.X`` 的测试语义继续生效。
"""



# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def schedule_database_export(host, background_tasks: 'host.BackgroundTasks', *, operation: 'str') -> 'None':
    """Best-effort export scheduling after a database transaction commits."""

    def run_export_safely() -> 'None':
        try:
            if host.IS_TESTING:
                host.export_database_to_files()
            else:
                host.DATABASE_EXPORT_QUEUE.request(operation=operation)
        except Exception as exc:
            print(f'[Database Export] Post-commit export failed for {operation} (type={type(exc).__name__}); the next write/startup export can retry.')
    try:
        background_tasks.add_task(run_export_safely)
    except Exception as exc:
        print(f'[Database Export] Post-commit scheduling failed for {operation} (type={type(exc).__name__}); the next write/startup export can retry.')


def schedule_question_fingerprint_retry(host, background_tasks: 'host.BackgroundTasks', *, question_id: 'int', operation: 'str') -> 'None':

    def retry_safely() -> 'None':
        from mathbank.database import SessionLocal
        retry_db = SessionLocal()
        try:
            question = retry_db.query(host.Question).filter(host.Question.id == question_id).first()
            if question is None:
                return
            fingerprint = host.fingerprint_for_question(question, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL)
            host.upsert_question_fingerprint(retry_db, question, fingerprint)
            retry_db.commit()
        except Exception as exc:
            retry_db.rollback()
            print(f'[Duplicate Index] Post-commit retry failed for {operation} (question_id={question_id}, type={type(exc).__name__}); startup backfill will retry.')
        finally:
            retry_db.close()
    try:
        background_tasks.add_task(retry_safely)
    except Exception as exc:
        print(f'[Duplicate Index] Retry scheduling failed for {operation} (question_id={question_id}, type={type(exc).__name__}); startup backfill will retry.')


def watchdog_loop(host):
    global LAST_ACTIVE_TIME
    TIMEOUT_LIMIT = 3600
    while True:
        host.time.sleep(15)
        elapsed = host.time.time() - host.LAST_ACTIVE_TIME
        if elapsed > TIMEOUT_LIMIT:
            print(f'[Watchdog] 检测到网页已关闭且超过 1 小时无任何动作 (已静默 {int(elapsed)} 秒)，正在自动安全关闭题库程序...')
            host.signal.raise_signal(host.signal.SIGINT)
            break


def clean_orphaned_images(host):
    """Retain unregistered images recoverably; old browser drafts remain usable."""
    try:
        from mathbank.database import SessionLocal, Question
        db = SessionLocal()
        try:
            referenced_images = host._referenced_question_assets(db)
            if host.DOCUMENT_PROJECTS:
                for url in host.DOCUMENT_PROJECTS.referenced_assets():
                    referenced_images.add(host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False))
            upload_dir = host.UPLOAD_DIR
            if not host.os.path.exists(upload_dir):
                return
            cleaned_count = 0
            now = host.time.time()
            one_hour_seconds = 3600
            for filename in host.os.listdir(upload_dir):
                full_path = host.os.path.join(upload_dir, filename)
                if host.os.path.isfile(full_path) and (not filename.startswith('.')):
                    if host.Path(full_path).resolve() not in referenced_images:
                        try:
                            mtime = host.os.path.getmtime(full_path)
                            if now - mtime > one_hour_seconds:
                                cleaned_count += int(host.quarantine_asset(f'/{host.UPLOAD_DIR_REL}/{filename}', uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, reason='startup-unregistered'))
                        except Exception:
                            pass
            tmp_dir = host.os.path.join(upload_dir, 'tmp')
            if host.os.path.exists(tmp_dir):
                for filename in host.os.listdir(tmp_dir):
                    full_path = host.os.path.join(tmp_dir, filename)
                    if host.os.path.isfile(full_path) and (not filename.startswith('.')):
                        if host.Path(full_path).resolve() not in referenced_images:
                            try:
                                mtime = host.os.path.getmtime(full_path)
                                if now - mtime > 600:
                                    cleaned_count += int(host.quarantine_asset(f'/{host.UPLOAD_DIR_REL}/tmp/{filename}', uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, reason='startup-temporary'))
                            except Exception:
                                pass
            if cleaned_count > 0:
                print(f'[Storage Retention] 已将 {cleaned_count} 个暂未登记图片移入可恢复保留区；原地址访问时自动恢复，未永久删除。')
        finally:
            db.close()
    except Exception as e:
        print(f'[Storage Cleanup Error] 执行静默图片净化时发生异常: {str(e)}')


def recalibrate_usage_counts(host):
    """自动校准全库题目的引用频次 usage_count，修正由于历史删除试卷遗留的计数差异"""
    try:
        from mathbank.database import SessionLocal, Question, PaperQuestion
        from sqlalchemy import func
        db = SessionLocal()
        try:
            actual_ref = db.query(func.count(PaperQuestion.id)).filter(PaperQuestion.question_id == Question.id).correlate(Question).scalar_subquery()
            changed = db.query(Question).filter(func.coalesce(Question.usage_count, 0) != actual_ref).update({Question.usage_count: actual_ref}, synchronize_session=False)
            if changed:
                db.commit()
        finally:
            db.close()
    except Exception as e:
        print(f'[Usage Calibration Error] {e}')


def start_startup_cleanup(host):
    host.time.sleep(2.5)
    try:
        backup_path = host.create_full_backup_if_due()
        if backup_path:
            print(f'[Backup] 已创建并验证每日完整备份: {backup_path.name}')
    except Exception as exc:
        print(f'[Backup Error] 每日完整备份失败: {type(exc).__name__}: {exc}')
        host.print_optional_tool_diagnostics()
        return
    host.heal_database_curriculum_names()
    host.clean_orphaned_images()
    host.recalibrate_usage_counts()
    try:
        from mathbank.database import SessionLocal
        fingerprint_result = host.rebuild_all_missing_fingerprints(SessionLocal, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, batch_size=250)
        if fingerprint_result.get('backfilled'):
            print(f"[Duplicate Index] Backfill complete: {fingerprint_result['indexed']}/{fingerprint_result['total']}")
    except Exception as exc:
        print(f'[Duplicate Index] Background backfill failed (type={type(exc).__name__}); duplicate checks will report partial coverage.')
    host.print_optional_tool_diagnostics()


# ---- 以下由 main.py 迁入（生命周期、安全中间件与启动序列）----

from contextlib import asynccontextmanager

_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution."""
    global _host
    _host = host


def early_bootstrap() -> None:
    """运行锁 -> 数据库初始化。顺序由 test_server_holds_restore_runtime_lock_before_database_initialization 守护。"""
    _host._RUNTIME_LOCK = None if _host.IS_TESTING else _host.acquire_runtime_lock()
    if _host._RUNTIME_LOCK is not None:
        import atexit
        atexit.register(_host._RUNTIME_LOCK.close)
    _host.init_db()


@asynccontextmanager
async def app_lifespan(_app: '_host.FastAPI'):
    """在模块完整导入后再启动低优先级维护任务。"""
    if _host.IS_TESTING:
        yield
        return
    from mathbank import call_ledger
    from mathbank.paths import AI_USAGE_TOTALS_PATH
    call_ledger.enable_history(AI_USAGE_TOTALS_PATH)
    from mathbank.tiered_storage import get_storage
    tiered_storage = get_storage()
    if tiered_storage:

        def storage_busy():
            from mathbank.tiered_storage import document_workers_busy
            return document_workers_busy(_host.DOCUMENT_TASKS._records)
        tiered_storage.start(busy=storage_busy)
    if (_host.SYSTEM_GENERATED_DIR / 'library_transfer_tasks').is_dir():
        _host._library_transfer_tasks()
    _host.DOCUMENT_TASKS.start_maintenance(interval_seconds=60.0)
    project_service = _host._document_project_service()
    if project_service:
        project_service.migrate_tasks(_host.copy.deepcopy(_host.get_current_curriculum()))
        _host._DOCUMENT_PROJECT_STOP.clear()
        _host.threading.Thread(target=_host._maintain_document_projects, name='mathbank-project-cleanup', daemon=True).start()
    _host.threading.Thread(target=_host.start_startup_cleanup, name='mathbank-post-startup-maintenance', daemon=True).start()
    try:
        yield
    finally:
        if tiered_storage:
            import asyncio
            await asyncio.to_thread(tiered_storage.close)
        _host._DOCUMENT_PROJECT_STOP.set()
        if _host._LIBRARY_TRANSFER_TASKS is not None:
            import asyncio
            await asyncio.to_thread(_host._LIBRARY_TRANSFER_TASKS.close)
        if _host.DATABASE_EXPORT_QUEUE.started:
            import asyncio
            await asyncio.to_thread(_host.DATABASE_EXPORT_QUEUE.close)
        _host.DOCUMENT_TASKS.shutdown(wait=False)
        call_ledger.save_history()

async def security_and_heartbeat_middleware(request: '_host.Request', call_next):
    _host.LAST_ACTIVE_TIME = _host.time.time()
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        if request.url.path != '/api/heartbeat':
            token = request.headers.get('X-Local-Token')
            if not token or not _host.secrets.compare_digest(token, _host.LOCAL_TOKEN):
                print(f'[Security Alert] Blocked {request.method} {request.url.path} - invalid local token')
                return _host.JSONResponse(status_code=403, content={'status': 'error', 'message': 'Forbidden: Invalid or missing local token.'})
    response = await call_next(request)
    return response
