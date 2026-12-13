"""Library transfer api —— 由 main.py 迁入的领域实现。

函数签名保持不变；对 main 命名空间的全局引用经 ``host``（即 main 模块）
晚绑定，保证 ``monkeypatch main.X`` 的测试语义继续生效。
"""



# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def _sharing_backup(host):
    try:
        return host.create_full_backup(database_path=host.Path(host.DATABASE_PATH), uploads_dir=host.Path(host.UPLOAD_DIR), metadata_path=host.DATA_BACKUP_DIR / 'custom_metadata.json', output_dir=host.DATA_BACKUP_DIR / 'snapshots', retention=None, allow_missing_uploads=True)
    except Exception as exc:
        raise host.TransferTaskError('backup', '导入前自动备份失败，尚未导入题目。请检查备份目录、存储空间和现有图片。') from exc


def _sharing_post_commit_export(host):
    try:
        if host.IS_TESTING:
            host.export_database_to_files()
        else:
            host.DATABASE_EXPORT_QUEUE.request(operation='library_transfer')
    except Exception as exc:
        host.log_transfer_error('post-commit', 'import', 'database_export', exc)


def _check_library_import_storage(host, prepared):
    host.check_database_write_access(host.Path(host.DATABASE_PATH))
    if prepared.summary['image_count']:
        host.check_directory_access(host.Path(host.UPLOAD_DIR), label='题目图片目录（static/uploads）')


def _run_library_import_task(host, directory, progress, *, confirm_repeat_sha256=None):
    from mathbank.database import SessionLocal
    archive = directory / 'input.zip'
    with host.prepare_library_import(archive, workspace_dir=directory / 'prepared', progress=progress) as prepared:
        progress('waiting')
        with host.ASSET_LIFECYCLE_LOCK, host._METADATA_SAVE_LOCK:
            host._library_transfer_tasks().check_import(prepared.archive_sha256, confirm_repeat_sha256, current_task_id=directory.name)
            host._check_library_import_storage(prepared)
            import_version = host.get_active_version_code()
            progress('backup')
            backup_path = host._sharing_backup()
            backup_warnings = host.backup_asset_warnings(backup_path)
            progress('backup', current=1, total=1, result={'backup_path': str(backup_path), 'active_version_code': import_version, 'backup_warnings': backup_warnings})
            with SessionLocal() as db:
                result = host.import_library_zip(db, archive, uploads_dir=host.Path(host.UPLOAD_DIR), active_version=import_version, prepared=prepared, progress=progress)
    host._sharing_post_commit_export()
    return {'imported_count': result['imported_count'], 'image_count': result['image_count'], 'backup_path': str(backup_path), 'active_version_code': import_version, 'backup_warnings': backup_warnings}


def _run_library_export_task(host, directory, payload, progress):
    from mathbank.database import SessionLocal
    progress('waiting')
    with host.ASSET_LIFECYCLE_LOCK, host._METADATA_SAVE_LOCK, SessionLocal() as db:
        result = host.export_library_zip(db, directory / 'library.zip', uploads_dir=host.Path(host.UPLOAD_DIR), source_keywords=payload.get('source_keywords', []), question_ids=payload.get('question_ids'), active_version=host.get_active_version_code(), progress=progress)
    return {'question_count': result['question_count'], 'image_count': result['image_count'], 'download_url': f'/api/library-transfer/tasks/{directory.name}/download'}


def _lookup_library_import(host, archive_sha256):
    from mathbank.database import LibraryImportReceipt, SessionLocal
    with SessionLocal() as db:
        return db.get(LibraryImportReceipt, archive_sha256) is not None


def _library_transfer_tasks(host):
    global _LIBRARY_TRANSFER_TASKS
    root = host.SYSTEM_GENERATED_DIR / 'library_transfer_tasks'
    with host._LIBRARY_TRANSFER_TASKS_LOCK:
        if host._LIBRARY_TRANSFER_TASKS is not None and host._LIBRARY_TRANSFER_TASKS.root != root:
            host._LIBRARY_TRANSFER_TASKS.close()
            host._LIBRARY_TRANSFER_TASKS = None
        if host._LIBRARY_TRANSFER_TASKS is None:
            host._LIBRARY_TRANSFER_TASKS = host.LibraryTransferTasks(root, run_import=host._run_library_import_task, run_export=host._run_library_export_task, lookup_import=host._lookup_library_import)
        return host._LIBRARY_TRANSFER_TASKS


def _receive_library_archive(host, file, archive):
    if host.Path(file.filename or '').suffix.lower() != '.zip':
        raise host.HTTPException(status_code=400, detail='请选择本题库导出功能生成的 ZIP 分享包。')
    digest, size = (host.hashlib.sha256(), 0)
    with archive.open('xb') as output:
        host.harden_private_path(archive)
        while (chunk := file.file.read(1024 * 1024)):
            size += len(chunk)
            if size > host.MAX_LIBRARY_ARCHIVE_BYTES:
                raise host.HTTPException(status_code=413, detail='题库分享包不能超过 512 MiB，请按来源分批导出。')
            digest.update(chunk)
            output.write(chunk)
        output.flush()
        host.os.fsync(output.fileno())
    return digest.hexdigest()


def _transfer_task_http_error(host, exc):
    if isinstance(exc, host.TransferTaskConflict):
        return host.HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, host.TransferTaskQueueFull):
        return host.HTTPException(status_code=503, detail=str(exc), headers={'Retry-After': '2'})
    if isinstance(exc, ValueError):
        return host.HTTPException(status_code=400, detail=str(exc))
    host.log_transfer_error('request', 'sharing', 'submission', exc)
    error = host.transfer_error(exc)
    return host.HTTPException(status_code=500, detail=error['message'])


def _library_import_conflict_response(host, exc):
    if isinstance(exc, host.RepeatLibraryImport):
        return host.JSONResponse(exc.details(), status_code=409, headers={'Cache-Control': 'no-store'})
    if isinstance(exc, host.SynchronousImportInProgress):
        return host.JSONResponse({'code': 'import_in_progress', 'detail': str(exc)}, status_code=409, headers={'Cache-Control': 'no-store'})
    if exc.active_task_id:
        return host.JSONResponse({'detail': str(exc), 'active_task_id': exc.active_task_id, 'code': 'active_import'}, status_code=409, headers={'Cache-Control': 'no-store'})
    raise host._transfer_task_http_error(exc) from exc


def start_library_import_task(host, file: 'host.UploadFile'=None, client_request_id: 'str'=None, confirm_repeat_sha256: 'host.Optional[str]'=None):
    try:
        task_id = host.normalize_transfer_task_id(client_request_id)
        tasks = host._library_transfer_tasks()
        with tasks.upload_workspace() as workspace:
            archive = workspace / 'upload.zip'
            digest = host._receive_library_archive(file, archive)
            result, created = tasks.submit_import(task_id, archive, digest, confirm_repeat_sha256=confirm_repeat_sha256, retain_repeat=True)
        return host.JSONResponse(result, status_code=202 if created else 200, headers={'Cache-Control': 'no-store'})
    except host.HTTPException:
        raise
    except host.TransferTaskConflict as exc:
        return host._library_import_conflict_response(exc)
    except Exception as exc:
        raise host._transfer_task_http_error(exc) from exc
    finally:
        try:
            file.file.close()
        except OSError:
            pass


def import_library_transfer(host, background_tasks: 'host.BackgroundTasks', file: 'host.UploadFile'=None, confirm_repeat_sha256: 'host.Optional[str]'=None, db: 'host.Session'=None):
    """Validate and append; a previously imported archive needs confirmation."""
    workspace = None
    try:
        transfer_root = host.SYSTEM_GENERATED_DIR / 'library_transfer'
        transfer_root.mkdir(parents=True, exist_ok=True)
        workspace = host.Path(host.tempfile.mkdtemp(prefix='import-', dir=transfer_root))
        archive = workspace / 'library.zip'
        digest = host._receive_library_archive(file, archive)
        tasks = host._library_transfer_tasks()
        with tasks.reserve_synchronous_import(digest, confirm_repeat_sha256), host.prepare_library_import(archive, workspace_dir=workspace) as prepared:
            with host.ASSET_LIFECYCLE_LOCK, host._METADATA_SAVE_LOCK:
                if prepared.archive_sha256 != digest:
                    raise ValueError('分享包在接收后发生变化，请重新选择文件。')
                host._check_library_import_storage(prepared)
                import_version = host.get_active_version_code()
                backup_path = host._sharing_backup()
                backup_warnings = host.backup_asset_warnings(backup_path)
                result = host.import_library_zip(db, archive, uploads_dir=host.Path(host.UPLOAD_DIR), active_version=import_version, prepared=prepared)
        host.schedule_database_export(background_tasks, operation='library_transfer')
        return {'status': 'success', 'imported_count': result['imported_count'], 'image_count': result['image_count'], 'backup_path': str(backup_path), 'active_version_code': import_version, 'backup_warnings': backup_warnings}
    except host.HTTPException:
        raise
    except host.TransferTaskConflict as exc:
        return host._library_import_conflict_response(exc)
    except ValueError as exc:
        raise host.HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        host.log_transfer_error('synchronous', 'import', 'importing', exc)
        error = host.transfer_error(exc)
        raise host.HTTPException(status_code=500, detail=error['message']) from exc
    finally:
        if workspace is not None:
            host.shutil.rmtree(workspace, ignore_errors=True)
        try:
            file.file.close()
        except OSError:
            pass


# ---- 组件化路由（由 main.py 迁入）----

from fastapi import APIRouter
from fastapi import Depends
from sqlalchemy.orm import Session
from mathbank.database import get_db
from mathbank.asset_lifecycle import serialize_asset_lifecycle


router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.post('/api/library-transfer/preview')
def preview_library_transfer(payload: dict, db: Session=Depends(get_db)):
    """Read one compact page for the sharing selector, without full answers."""
    if set(payload) - {'filters', 'question_ids', 'page', 'page_size'}:
        raise _host.HTTPException(status_code=400, detail='题目预览参数无效')
    if 'question_ids' in payload and (not isinstance(payload['question_ids'], list)):
        raise _host.HTTPException(status_code=400, detail='勾选题目须为 ID 列表')
    try:
        return _host.preview_library_questions(db, filters=payload.get('filters'), question_ids=payload.get('question_ids'), page=payload.get('page', 1), page_size=payload.get('page_size', 10), active_version=_host.get_active_version_code())
    except (ValueError, TypeError) as exc:
        raise _host.HTTPException(status_code=400, detail=str(exc)) from exc


@router.post('/api/library-transfer/select-ids')
def select_library_transfer_ids(payload: dict, db: Session=Depends(get_db)):
    """Read only stable IDs when selecting all results across pages."""
    if set(payload) - {'filters'}:
        raise _host.HTTPException(status_code=400, detail='全选筛选结果参数无效')
    try:
        ids = _host.select_library_question_ids(db, filters=payload.get('filters'), active_version=_host.get_active_version_code())
        return {'ids': ids, 'total': len(ids)}
    except (ValueError, TypeError) as exc:
        raise _host.HTTPException(status_code=400, detail=str(exc)) from exc


@router.post('/api/library-transfer/export')
@serialize_asset_lifecycle
def export_library_transfer(payload: dict, db: Session=Depends(get_db)):
    """Download a self-contained sharing archive from one database snapshot."""
    if set(payload) - {'source_keywords', 'question_ids'}:
        raise _host.HTTPException(status_code=400, detail='题库分享导出参数无效')
    if 'question_ids' in payload and (not isinstance(payload['question_ids'], list)):
        raise _host.HTTPException(status_code=400, detail='勾选题目须为 ID 列表')
    workspace = None
    try:
        transfer_root = _host.SYSTEM_GENERATED_DIR / 'library_transfer'
        transfer_root.mkdir(parents=True, exist_ok=True)
        workspace = _host.Path(_host.tempfile.mkdtemp(prefix='export-', dir=transfer_root))
        archive = workspace / 'library.zip'
        summary = _host.export_library_zip(db, archive, uploads_dir=_host.Path(_host.UPLOAD_DIR), source_keywords=payload.get('source_keywords', []), question_ids=payload.get('question_ids'), active_version=_host.get_active_version_code())
        timestamp = _host.datetime.datetime.now(_host.datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        return _host.FileResponse(archive, media_type='application/zip', filename=f"MathBank-{summary['question_count']}questions-{timestamp}.zip", headers={'Cache-Control': 'no-store'}, background=_host.BackgroundTask(_host.shutil.rmtree, workspace, ignore_errors=True))
    except Exception as exc:
        if workspace is not None:
            _host.shutil.rmtree(workspace, ignore_errors=True)
        if isinstance(exc, ValueError):
            raise _host.HTTPException(status_code=400, detail=str(exc)) from exc
        raise _host.HTTPException(status_code=500, detail='题库分享包生成失败，请检查图片文件和本地存储空间。') from exc


@router.post('/api/library-transfer/tasks/{task_id}/confirm-import')
def confirm_library_import_task(task_id: str):
    try:
        result, created = _host._library_transfer_tasks().confirm_repeat(task_id)
        return _host.JSONResponse(result, status_code=202 if created else 200, headers={'Cache-Control': 'no-store'})
    except FileNotFoundError as exc:
        raise _host.HTTPException(status_code=410, detail='分享包暂存已失效，请重新选择并上传 ZIP。') from exc
    except _host.TransferTaskConflict as exc:
        return _host._library_import_conflict_response(exc)
    except Exception as exc:
        raise _host._transfer_task_http_error(exc) from exc


@router.delete('/api/library-transfer/tasks/{task_id}/confirm-import', status_code=204)
def cancel_library_import_confirmation(task_id: str):
    try:
        _host._library_transfer_tasks().cancel_repeat(task_id)
    except Exception as exc:
        raise _host._transfer_task_http_error(exc) from exc


@router.post('/api/library-transfer/tasks/export')
def start_library_export_task(payload: dict):
    try:
        if set(payload) - {'client_request_id', 'source_keywords', 'question_ids'}:
            raise ValueError('题库分享导出参数无效')
        task_id = _host.normalize_transfer_task_id(payload.get('client_request_id'))
        options = {key: value for key, value in payload.items() if key != 'client_request_id'}
        if 'question_ids' in options:
            ids = options['question_ids']
            if not isinstance(ids, list) or not 0 < len(ids) <= _host.MAX_LIBRARY_QUESTIONS or any((type(value) is not int or not 1 <= value <= 2 ** 63 - 1 for value in ids)) or (len(set(ids)) != len(ids)):
                raise ValueError('勾选题目须为不重复的正整数 ID 列表')
        keywords = options.get('source_keywords', [])
        if not isinstance(keywords, list) or len(keywords) > 50 or any((not isinstance(value, str) or not value.strip() or len(value) > 200 for value in keywords)):
            raise ValueError('来源筛选最多支持 50 个非空关键词')
        result, created = _host._library_transfer_tasks().submit_export(task_id, options)
        return _host.JSONResponse(result, status_code=202 if created else 200, headers={'Cache-Control': 'no-store'})
    except Exception as exc:
        raise _host._transfer_task_http_error(exc) from exc


@router.get('/api/library-transfer/tasks/{task_id}')
def get_library_transfer_task(task_id: str):
    try:
        result = _host._library_transfer_tasks().get(task_id)
    except Exception as exc:
        raise _host._transfer_task_http_error(exc) from exc
    if result is None:
        raise _host.HTTPException(status_code=404, detail='未找到题库分享任务')
    return _host.JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/api/library-transfer/tasks/{task_id}/download')
def download_library_transfer_task(task_id: str):
    try:
        archive, summary = _host._library_transfer_tasks().download(task_id)
    except KeyError as exc:
        raise _host.HTTPException(status_code=404, detail='未找到题库分享任务') from exc
    except FileNotFoundError as exc:
        raise _host.HTTPException(status_code=410, detail='导出文件已不存在，请重新导出') from exc
    except Exception as exc:
        raise _host._transfer_task_http_error(exc) from exc
    return _host.FileResponse(archive, media_type='application/zip', filename=f"MathBank-{summary.get('question_count', 0)}questions-{task_id}.zip", headers={'Cache-Control': 'no-store'})
