"""FastAPI routes for the tasks api domain (migrated from main.py).

Signatures are unchanged for FastAPI DI; body references to the main module
namespace resolve through the live ``_host`` binding so ``monkeypatch main.X``
interception stays intact.
"""

from fastapi import APIRouter

from fastapi import File
from fastapi import Form
from typing import Optional
from fastapi import UploadFile

router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.post('/api/upload/pdf-task')
def upload_pdf_task(file: UploadFile=File(...), generate_answers: str=Form('false'), page_range: Optional[str]=Form(None), pdf_strategy: str=Form('native_preferred'), pdf_verify_suspicions: bool=Form(True), client_request_id: str=Form(''), paper_title: str=Form(''), whole_page_ocr_dpi: int=Form(150), pdf_mineru_figures: str=Form('system'), pdf_ocr_engine: str=Form('existing'), pdf_parse_model: str=Form('')):
    try:
        from mathbank.mineru_api import mineru_api_token
        client_request_id = _host._document_request_id(client_request_id)
        if pdf_strategy not in _host.PDF_STRATEGIES:
            return _host.JSONResponse(content={'status': 'error', 'message': '不支持的 PDF 解析策略。'}, status_code=400)
        if whole_page_ocr_dpi not in {150, 300} or pdf_mineru_figures not in _host.PDF_MINERU_FIGURE_MODES or pdf_ocr_engine not in _host.PDF_OCR_ENGINES or (not _host._valid_pdf_split_model(pdf_parse_model)):
            raise _host.HTTPException(status_code=400, detail='PDF 识图分辨率、配图方式、转录方式或拆题模型无效。')
        if pdf_strategy != 'layout_aware':
            whole_page_ocr_dpi, pdf_mineru_figures, pdf_ocr_engine = (150, 'system', 'existing')
        if (pdf_mineru_figures == 'mineru' or pdf_ocr_engine == 'mineru') and (not mineru_api_token()):
            raise _host.HTTPException(status_code=400, detail='请在 API 设置中填写 MinerU API Token。')
        if pdf_parse_model and (not _host.resolve_text_provider(pdf_parse_model).api_key):
            raise _host.HTTPException(status_code=400, detail='所选拆题 API 尚未配置凭证，请检查 API 设置。')
        generate_answers_bool = generate_answers.lower() in ('true', '1', 'yes')
        filename = file.filename or ''
        if not filename.lower().endswith('.pdf'):
            return _host.JSONResponse(content={'status': 'error', 'message': '上传文件格式不正确，必须为 .pdf 格式！'}, status_code=400)
        try:
            content = _host.read_stream_limited(file.file, _host.MAX_PDF_BYTES)
        except _host.UploadTooLargeError:
            return _host.JSONResponse(content={'status': 'error', 'message': f'PDF 文件过大，请上传 {_host.MAX_PDF_BYTES // (1024 * 1024)}MB 以内的试卷文件！'}, status_code=413)
        if not content.lstrip().startswith(b'%PDF-'):
            return _host.JSONResponse(content={'status': 'error', 'message': '文件内容不是有效的 PDF 文档！'}, status_code=400)
        options = dict(generate_answers=generate_answers_bool, page_range=page_range, pdf_strategy=pdf_strategy, pdf_verify_suspicions=bool(pdf_verify_suspicions) if pdf_strategy == 'layout_aware' else False, paper_title=paper_title.strip())
        visual_options = {}
        if whole_page_ocr_dpi != 150:
            visual_options['whole_page_ocr_dpi'] = whole_page_ocr_dpi
        if pdf_mineru_figures != 'system':
            visual_options['pdf_mineru_figures'] = pdf_mineru_figures
        if pdf_ocr_engine != 'existing':
            visual_options['pdf_ocr_engine'] = pdf_ocr_engine
        if pdf_parse_model:
            visual_options['pdf_parse_model'] = pdf_parse_model
        options.update(visual_options)
        worker = _host.partial(_host.run_pdf_parsing_task, **visual_options) if visual_options else _host.run_pdf_parsing_task
        return _host._queue_document_upload(content, filename, 'pdf', client_request_id, options, worker, (generate_answers_bool, page_range, pdf_strategy, options['pdf_verify_suspicions']))
    except _host.HTTPException:
        raise
    except Exception as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'创建 PDF 解析任务失败: {str(e)}'}, status_code=500)


@router.post('/api/upload/docx-task')
def upload_docx_task(file: UploadFile=File(...), generate_answers: str=Form('false'), docx_verify_suspicions: str=Form('true'), client_request_id: str=Form(''), paper_title: str=Form('')):
    try:
        client_request_id = _host._document_request_id(client_request_id)
        generate_answers_bool = generate_answers.lower() in ('true', '1', 'yes')
        filename = file.filename or ''
        if not filename.lower().endswith('.docx'):
            return _host.JSONResponse(content={'status': 'error', 'message': '上传文件格式不正确，必须为 .docx 格式！'}, status_code=400)
        try:
            content = _host.read_stream_limited(file.file, _host.MAX_PDF_BYTES)
        except _host.UploadTooLargeError:
            return _host.JSONResponse(content={'status': 'error', 'message': f'Word 文件过大，请上传 {_host.MAX_PDF_BYTES // (1024 * 1024)}MB 以内的试卷文件！'}, status_code=413)
        if len(content) < 4 or content[:4] != b'PK\x03\x04':
            return _host.JSONResponse(content={'status': 'error', 'message': '文件内容不是有效的 Word DOCX 压缩包！'}, status_code=400)
        options = dict(generate_answers=generate_answers_bool, docx_verify_suspicions=docx_verify_suspicions.lower() in ('true', '1', 'yes'), paper_title=paper_title.strip())
        return _host._queue_document_upload(content, filename, 'docx', client_request_id, options, _host.run_docx_parsing_task, (generate_answers_bool, options['docx_verify_suspicions']))
    except _host.HTTPException:
        raise
    except Exception as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'创建 Word 解析任务失败: {str(e)}'}, status_code=500)


@router.get('/api/tasks/by-request/{client_request_id}/status')
def get_document_task_by_request(client_request_id: str):
    request_id = _host._document_request_id(client_request_id)
    if not request_id:
        raise _host.HTTPException(status_code=400, detail='缺少文档请求标识。')
    with _host.DOCUMENT_TASKS._lock:
        task_id = next((key for key, record in _host.DOCUMENT_TASKS._records.items() if record.state.get('client_request_id') == request_id), None)
    task = _host.DOCUMENT_TASKS.snapshot(task_id) if task_id else None
    if task is not None:
        return _host._document_status(task_id, task)
    if _host.DOCUMENT_TASKS.request_cancelled(request_id):
        return {'status': 'cancelled', 'client_request_id': request_id, 'can_resume': False}
    raise _host.HTTPException(status_code=404, detail='尚未找到本次上传任务，请稍后重新连接。')


@router.post('/api/tasks/cancel-by-request')
def cancel_document_task_by_request(payload: dict):
    request_id = _host._document_request_id(payload.get('client_request_id'))
    if not request_id:
        raise _host.HTTPException(status_code=400, detail='缺少文档请求标识。')
    records = _host.DOCUMENT_TASKS.cancel_by_request(request_id, document_type=payload.get('document_type'))
    if any((record and record.get('status') in {'completed', 'error'} for record in records)):
        return {'status': 'success', 'cancelled': False, 'task_status': records[0]['status'], 'task_id': records[0].get('task_id')}
    return {'status': 'success', 'cancelled': bool(records), 'cancellation_pending': not bool(records)}


@router.post('/api/tasks/{task_id}/resume')
def resume_document_task(task_id: str):
    task = _host.DOCUMENT_TASKS.snapshot(task_id)
    if not task or not task.get('document_input'):
        raise _host.HTTPException(status_code=404, detail='没有可继续处理的原文档。')
    pdf_partial_resume = _host._can_resume_cloud_pdf_partial(task_id, task)
    split_retry = task.get('pdf_split_resume_state') if _host._can_retry_pdf_split(task_id, task) else None
    if task.get('status') not in {'error', 'interrupted'} and (not pdf_partial_resume):
        raise _host.HTTPException(status_code=409, detail='该任务当前不能继续处理。')
    if _host.PDF_CLOUD_ONLY and task.get('document_type') == 'pdf' and (not (pdf_partial_resume or split_retry)):
        raise _host.HTTPException(status_code=409, detail='PDF 已恢复原版处理流程，请重新上传试卷。')
    source = task['document_input']
    content = _host._read_document_source(task_id, task)
    if source.get('curriculum_sha256') != _host._document_curriculum_sha256():
        raise _host.HTTPException(status_code=409, detail='教材目录已变化，请保留原结果与原文件，重新上传后按当前教材分类。')
    options = source.get('options')
    option_names = {'generate_answers', 'page_range', 'pdf_strategy', 'pdf_verify_suspicions', 'paper_title'} if source.get('document_type') == 'pdf' else {'generate_answers', 'docx_verify_suspicions', 'paper_title'}
    optional = _host.PDF_OPTIONAL_SETTINGS if source.get('document_type') == 'pdf' else frozenset()
    if source.get('document_type') not in {'pdf', 'docx'} or not isinstance(options, dict) or set(options) - optional != option_names or (not isinstance(source.get('filename'), str)):
        raise _host.HTTPException(status_code=409, detail='原文档解析设置不完整，请重新上传。')
    if type(options.get('generate_answers')) is not bool or not isinstance(options.get('paper_title'), str) or (source['document_type'] == 'pdf' and (type(options.get('pdf_verify_suspicions')) is not bool or options.get('pdf_strategy') not in _host.PDF_STRATEGIES or type(options.get('whole_page_ocr_dpi', 150)) is not int or (options.get('whole_page_ocr_dpi', 150) not in {150, 300}) or (options.get('pdf_mineru_figures', 'system') not in _host.PDF_MINERU_FIGURE_MODES) or (options.get('pdf_ocr_engine', 'existing') not in _host.PDF_OCR_ENGINES) or (not _host._valid_pdf_split_model(options.get('pdf_parse_model', ''))) or (options.get('page_range') is not None and (not isinstance(options['page_range'], str))))) or (source['document_type'] == 'docx' and type(options.get('docx_verify_suspicions')) is not bool):
        raise _host.HTTPException(status_code=409, detail='原文档解析设置无效，请重新上传。')
    options = dict(options)
    options.pop('paper_title', None)
    function = _host.run_pdf_parsing_task if source['document_type'] == 'pdf' else _host.run_docx_parsing_task
    checkpoint = task.get('pdf_resume_state') if source['document_type'] == 'pdf' else task.get('docx_resume_state') or task.get('docx_source_cache')
    if split_retry:
        options['split_retry'] = split_retry
    try:
        if pdf_partial_resume:
            _host._restart_cloud_pdf_partial(task_id)
        else:
            _host.DOCUMENT_TASKS.restart(task_id)
        _host.DOCUMENT_TASKS.submit(task_id, function, task_id, content, source['filename'], **options, resume_state=checkpoint)
    except _host.TaskQueueFull as exc:
        _host.DOCUMENT_TASKS.fail(task_id, str(exc))
        raise _host.HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise _host.HTTPException(status_code=409, detail=str(exc))
    return {'status': 'success', 'task_id': task_id}


@router.get('/api/tasks/{task_id}/source')
def download_document_source(task_id: str):
    from urllib.parse import quote
    task = _host.DOCUMENT_TASKS.snapshot(task_id)
    if not task or not task.get('document_input'):
        raise _host.HTTPException(status_code=404, detail='没有可下载的原文档。')
    content = _host._read_document_source(task_id, task)
    source = task['document_input']
    filename = str(source.get('filename') or ('原文档.pdf' if source.get('document_type') == 'pdf' else '原文档.docx'))
    filename = filename.replace('\\', '/').rsplit('/', 1)[-1]
    media_type = 'application/pdf' if source.get('document_type') == 'pdf' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return _host.Response(content=content, media_type=media_type, headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(filename, safe='')})


@router.get('/api/tasks/{task_id}/status')
def get_pdf_task_status(task_id: str, include_pdf_preview: bool=True):
    task = _host.DOCUMENT_TASKS.snapshot(task_id)
    if not task:
        return _host.JSONResponse(content={'status': 'error', 'message': '未找到对应的任务 ID！'}, status_code=404)
    if not include_pdf_preview and task.get('status') == 'source_verification' and task.get('pdf_review_preview'):
        task.pop('data', None)
    return _host._document_status(task_id, task)


@router.post('/api/tasks/{task_id}/retain')
def retain_document_task(task_id: str):
    if _host.DOCUMENT_TASKS.retain(task_id):
        return {'status': 'success'}
    raise _host.HTTPException(status_code=404, detail='任务已过期或不可续期；已生成图片仍可通过原地址恢复。')


@router.post('/api/tasks/{task_id}/cancel')
def cancel_pdf_task(task_id: str):
    current = _host.DOCUMENT_TASKS.snapshot(task_id)
    if current is None:
        return _host.JSONResponse(content={'status': 'error', 'message': '未找到对应的任务 ID！'}, status_code=404)
    current_status = current.get('status')
    if current_status in {'completed', 'error'}:
        return _host.JSONResponse(content={'status': 'error', 'message': '任务已结束，无法再中止。', 'task_status': current_status}, status_code=409)
    if current_status == 'cancelled':
        return {'status': 'success', 'message': '任务已中止。', 'task_status': 'cancelled'}
    task = _host.DOCUMENT_TASKS.cancel(task_id)
    if task is None:
        return _host.JSONResponse(content={'status': 'error', 'message': '未找到对应的任务 ID！'}, status_code=404)
    if task.get('status') != 'cancelled':
        return _host.JSONResponse(content={'status': 'error', 'message': '任务已结束，无法再中止。', 'task_status': task.get('status')}, status_code=409)
    if task.get('pdf_review_preview') and task.get('data'):
        return {'status': 'success', 'message': '已停止核验，当前题卡及原页仍可校对。', 'task_status': 'cancelled'}
    removed = _host._delete_task_temp_assets(list(task.get('temp_assets', [])))
    return {'status': 'success', 'message': f'任务已成功中止，已清理 {removed} 个临时资产', 'task_status': 'cancelled'}
