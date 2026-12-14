"""FastAPI routes for the paper export api domain (migrated from main.py).

Signatures are unchanged for FastAPI DI; body references to the main module
namespace resolve through the live ``_host`` binding so ``monkeypatch main.X``
interception stays intact.
"""

from fastapi import APIRouter

from fastapi import Depends
from sqlalchemy.orm import Session
from mathbank.database import Paper, get_db
from mathbank.paper_archive import InvalidArchive, read_archive
from mathbank.question_references import export_reference_text

router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.get('/api/paper/reference-exams')
def paper_reference_exams(db: Session=Depends(get_db)):
    """Read bounded metadata for the local reference selector; never call AI."""
    from mathbank.paper_selection import list_reference_exams
    return {'status': 'success', 'data': list_reference_exams(db)}


@router.post('/api/paper/ai-select')
def ai_select_paper(payload: dict, db: Session=Depends(get_db)):
    return _host.paper_selection_pipeline.ai_select_paper(_host.sys.modules[_host.__name__], payload=payload, db=db)


@router.get('/api/paper/export/preflight/{report_id}')
def get_paper_export_preflight(report_id: str):
    """Read the bounded local audit snapshot associated with one export."""
    try:
        return {'status': 'success', 'preflight': _host.read_export_preflight(report_id)}
    except (OSError, ValueError):
        return _host.JSONResponse(content={'status': 'error', 'message': '导出预检记录不存在或已过期。'}, status_code=404)


def _export_source(payload, db):
    """Only format options may accompany an archive ID; no cart fallback."""
    metadata = payload.get('metadata')
    if ('archive' in payload or 'metadata_json' in payload
            or (isinstance(metadata, dict) and 'archive' in metadata)):
        raise _host.PaperExportValidationError('不能使用客户端提供的归档快照。')
    if 'archive_id' not in payload:
        questions = _host._prepare_paper_export_questions(payload.get('questions', []), db)
        return payload, questions, _host.METADATA_CACHE.get('question_types', [])
    paper_id = payload['archive_id']
    if (type(paper_id) is not int or not 0 < paper_id < 2**63 or 'questions' in payload):
        raise _host.PaperExportValidationError('归档编号无效，或混入了动态卷题目。')
    paper = db.get(Paper, paper_id)
    try:
        archive = read_archive(paper.metadata_json) if paper else None
    except InvalidArchive as exc:
        raise _host.PaperExportValidationError('试卷快照已损坏，请从备份恢复。') from exc
    if not archive or payload.get('archive_digest', archive['digest']) != archive['digest']:
        raise _host.PaperExportValidationError('未找到相符的试卷归档，请重新打开记录。')
    options = dict(archive['options'])
    options['section_order'] = archive['section_order']
    for key in ('target', 'include_answers', 'as_single_docx'):
        if key in payload:
            options[key] = payload[key]
    questions = [{**slot, 'question': export_reference_text(slot['question'])} for slot in archive['questions']]
    return options, questions, archive['question_types']


@router.post('/api/paper/export/tex')
def export_paper_tex(payload: dict, db: Session=Depends(get_db)):
    """导出 LaTeX 源码 ZIP 压缩包"""
    try:
        payload, questions_data, question_types = _export_source(payload, db)
        title = payload.get('title', '2026年高中数学模拟考试试卷')
        subtitle = payload.get('subtitle', '')
        paper_type = payload.get('paper_type', 'exam')
        show_secret = payload.get('show_secret', True)
        show_notice = payload.get('show_notice', True)
        tex_main = _host.build_latex_document(title, subtitle, paper_type, questions_data, include_answers=False, show_secret=show_secret, show_notice=show_notice, question_types=question_types, section_order=payload.get('section_order'))
        tex_ans = _host.build_latex_document(title + ' (参考答案与解析)', subtitle, paper_type, questions_data, include_answers=True, show_secret=show_secret, show_notice=show_notice, question_types=question_types, section_order=payload.get('section_order'))
        if paper_type == 'exam_19':
            tex_answer_sheet = _host.build_answer_sheet_latex(title, subtitle, questions_data)
        else:
            tex_answer_sheet = None
        preflight, image_paths = _host.preflight_paper_export(questions_data, {'paper': tex_main, 'answers': tex_ans, 'answer_sheet': tex_answer_sheet}, target='tex', uploads_dir=_host.UPLOAD_DIR, upload_url_prefix=_host.UPLOAD_DIR_REL)
        zip_bytes = _host.create_tex_zip_package(title, tex_main, tex_ans, image_paths, answer_sheet_tex=tex_answer_sheet, preflight_report=preflight)
        from urllib.parse import quote
        safe_title = _host.re.sub('[/\\\\?%*:|"<>]', '_', title.strip()) or '试卷'
        encoded_filename = quote(f'{safe_title}.zip')
        return _host.Response(content=zip_bytes, media_type='application/zip', headers={'X-Export-Preflight-ID': preflight['id'], 'Content-Disposition': f"""attachment; filename="paper_export.zip"; filename*=utf-8''{encoded_filename}"""})
    except _host.ExportPreflightError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e), 'preflight': e.report}, status_code=400)
    except _host.PaperExportValidationError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=400)
    except Exception:
        return _host.JSONResponse(content={'status': 'error', 'message': '生成 LaTeX 源码失败，请检查导出环境后重试。'}, status_code=500)


@router.post('/api/paper/export/bundle')
def export_paper_bundle(payload: dict, db: Session=Depends(get_db)):
    """一键导出合并全套 Zip 压缩包（包含 LaTeX 源码、相关插图以及已编译好的 PDF）"""
    try:
        payload, questions_data, question_types = _export_source(payload, db)
        title = payload.get('title', '2026年高中数学模拟考试试卷')
        subtitle = payload.get('subtitle', '')
        paper_type = payload.get('paper_type', 'exam')
        show_secret = payload.get('show_secret', True)
        show_notice = payload.get('show_notice', True)
        tex_main = _host.build_latex_document(title, subtitle, paper_type, questions_data, include_answers=False, show_secret=show_secret, show_notice=show_notice, question_types=question_types, section_order=payload.get('section_order'))
        tex_ans = _host.build_latex_document(title + ' (参考答案与解析)', subtitle, paper_type, questions_data, include_answers=True, show_secret=show_secret, show_notice=show_notice, question_types=question_types, section_order=payload.get('section_order'))
        if paper_type == 'exam_19':
            tex_answer_sheet = _host.build_answer_sheet_latex(title, subtitle, questions_data)
        else:
            tex_answer_sheet = None
        preflight, image_paths = _host.preflight_paper_export(questions_data, {'paper': tex_main, 'answers': tex_ans, 'answer_sheet': tex_answer_sheet}, target='bundle', uploads_dir=_host.UPLOAD_DIR, upload_url_prefix=_host.UPLOAD_DIR_REL)
        compiled = {}
        for name, source in (('试卷正文', tex_main), ('参考答案与解析', tex_ans), ('答题卡', tex_answer_sheet)):
            if not source:
                continue
            pdf_bytes, compile_log = _host.compile_tex_to_pdf(source, image_paths)
            if not pdf_bytes:
                diagnostic = _host.explain_latex_compile_error(compile_log, source)
                diagnostic['document'] = name
                return _host.JSONResponse(content={'status': 'error', 'message': f"{name}：{diagnostic['summary']}。未生成不完整归档。", 'diagnostic': diagnostic, 'preflight': preflight}, status_code=400)
            compiled[name] = pdf_bytes
        main_pdf_bytes = compiled['试卷正文']
        ans_pdf_bytes = compiled['参考答案与解析']
        answer_sheet_pdf_bytes = compiled.get('答题卡')
        zip_bytes = _host.create_full_bundle_zip_package(title, tex_main, tex_ans, image_paths, answer_sheet_tex=tex_answer_sheet, main_pdf_bytes=main_pdf_bytes, ans_pdf_bytes=ans_pdf_bytes, answer_sheet_pdf_bytes=answer_sheet_pdf_bytes, preflight_report=preflight)
        from urllib.parse import quote
        safe_title = _host.re.sub('[/\\\\?%*:|"<>]', '_', title.strip()) or '试卷'
        filename = f'{safe_title}_全套归档.zip'
        encoded_filename = quote(filename)
        return _host.Response(content=zip_bytes, media_type='application/zip', headers={'X-Export-Preflight-ID': preflight['id'], 'Content-Disposition': f"""attachment; filename="paper_bundle.zip"; filename*=utf-8''{encoded_filename}"""})
    except _host.ExportPreflightError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e), 'preflight': e.report}, status_code=400)
    except _host.PaperExportValidationError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=400)
    except Exception:
        return _host.JSONResponse(content={'status': 'error', 'message': '生成全套合并包失败，请检查导出环境后重试。'}, status_code=500)


@router.post('/api/paper/export/pdf')
def export_paper_pdf(payload: dict, db: Session=Depends(get_db)):
    """在线静默编译生成高清 PDF"""
    try:
        payload, questions_data, question_types = _export_source(payload, db)
        title = payload.get('title', '2026年高中数学模拟考试试卷')
        subtitle = payload.get('subtitle', '')
        paper_type = payload.get('paper_type', 'exam_19')
        target = payload.get('target', 'paper')
        include_answers = payload.get('include_answers', False)
        show_secret = payload.get('show_secret', True)
        show_notice = payload.get('show_notice', True)
        if target == 'sheet':
            tex_content = _host.build_answer_sheet_latex(title, subtitle, questions_data)
        else:
            tex_content = _host.build_latex_document(title, subtitle, paper_type, questions_data, include_answers=include_answers, show_secret=show_secret, show_notice=show_notice, question_types=question_types, section_order=payload.get('section_order'))
        preflight, image_paths = _host.preflight_paper_export(questions_data, {'answer_sheet' if target == 'sheet' else 'paper': tex_content}, target='pdf', uploads_dir=_host.UPLOAD_DIR, upload_url_prefix=_host.UPLOAD_DIR_REL)
        pdf_bytes, log_or_err = _host.compile_tex_to_pdf(tex_content, image_paths)
        if pdf_bytes:
            filename = f"sheet_{_host.datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf" if target == 'sheet' else f"paper_{_host.datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            return _host.Response(content=pdf_bytes, media_type='application/pdf', headers={'X-Export-Preflight-ID': preflight['id'], 'Content-Disposition': f'inline; filename="{filename}"'})
        else:
            diagnostic = _host.explain_latex_compile_error(log_or_err, tex_content)
            diagnostic['document'] = '答题卡' if target == 'sheet' else '参考答案与解析' if include_answers else '试卷正文'
            return _host.JSONResponse(content={'status': 'error', 'message': diagnostic.get('summary', 'PDF 编译失败'), 'diagnostic': diagnostic, 'preflight': preflight}, status_code=400)
    except _host.ExportPreflightError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e), 'preflight': e.report}, status_code=400)
    except _host.PaperExportValidationError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=400)
    except Exception:
        return _host.JSONResponse(content={'status': 'error', 'message': '编译 PDF 异常，请检查导出环境后重试。'}, status_code=500)


@router.post('/api/paper/export/word')
def export_paper_word(payload: dict, db: Session=Depends(get_db)):
    """导出包含试卷正文与含答案解析两个 Word 文件的 ZIP 压缩包。"""
    try:
        payload, questions_data, question_types = _export_source(payload, db)
        title = payload.get('title', '2026年高中数学模拟考试试卷')
        subtitle = payload.get('subtitle', '')
        paper_type = payload.get('paper_type', 'exam')
        show_secret = payload.get('show_secret', True)
        show_notice = payload.get('show_notice', True)
        as_single_docx = bool(payload.get('as_single_docx', False))
        include_answers = bool(payload.get('include_answers', False))
        from urllib.parse import quote
        safe_title = _host.re.sub('[/\\\\?%*:|"<>]', '_', title.strip()) or '试卷'
        if as_single_docx:
            docx_bytes, diagnostics = _host.build_word_document(title, subtitle, paper_type, questions_data, include_answers=include_answers, show_secret=show_secret, show_notice=show_notice, uploads_dir=_host.UPLOAD_DIR, question_types=question_types, section_order=payload.get('section_order'))
            suffix = '_含答案与解析' if include_answers else ''
            filename = f'{safe_title}{suffix}.docx'
            encoded_filename = quote(filename)
            return _host.Response(content=docx_bytes, media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document', headers={'Content-Disposition': f"""attachment; filename="paper.docx"; filename*=utf-8''{encoded_filename}""", 'X-Word-Native-Formulas': str(diagnostics.get('native_formulas', 0)), 'X-Word-Fallback-Formulas': str(diagnostics.get('fallback_formulas', 0)), 'X-Word-Failed-Formulas': str(diagnostics.get('failed_formulas', 0)), 'X-Word-Missing-Images': str(diagnostics.get('missing_images', 0)), 'X-Word-Answer-Card-Omitted': '1' if diagnostics.get('answer_card_omitted') else '0'})
        main_docx, main_diag = _host.build_word_document(title, subtitle, paper_type, questions_data, include_answers=False, show_secret=show_secret, show_notice=show_notice, uploads_dir=_host.UPLOAD_DIR, question_types=question_types, section_order=payload.get('section_order'))
        ans_docx, ans_diag = _host.build_word_document(title, subtitle, paper_type, questions_data, include_answers=True, show_secret=show_secret, show_notice=show_notice, uploads_dir=_host.UPLOAD_DIR, question_types=question_types, section_order=payload.get('section_order'))
        zip_bytes = _host.create_word_bundle_zip(title, main_docx, ans_docx)
        filename = f'{safe_title}_Word打包.zip'
        encoded_filename = quote(filename)
        return _host.Response(content=zip_bytes, media_type='application/zip', headers={'Content-Disposition': f"""attachment; filename="paper_word_bundle.zip"; filename*=utf-8''{encoded_filename}""", 'X-Word-Native-Formulas': str(main_diag.get('native_formulas', 0) + ans_diag.get('native_formulas', 0)), 'X-Word-Fallback-Formulas': str(main_diag.get('fallback_formulas', 0) + ans_diag.get('fallback_formulas', 0)), 'X-Word-Failed-Formulas': str(main_diag.get('failed_formulas', 0) + ans_diag.get('failed_formulas', 0)), 'X-Word-Missing-Images': str(main_diag.get('missing_images', 0) + ans_diag.get('missing_images', 0)), 'X-Word-Answer-Card-Omitted': '1' if main_diag.get('answer_card_omitted') else '0'})
    except _host.PaperExportValidationError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=400)
    except Exception:
        return _host.JSONResponse(content={'status': 'error', 'message': '生成 Word 试卷包失败，请检查导出环境后重试。'}, status_code=500)
