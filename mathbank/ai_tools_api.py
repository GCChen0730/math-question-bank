"""FastAPI routes for the ai tools api domain (migrated from main.py).

Signatures are unchanged for FastAPI DI; body references to the main module
namespace resolve through the live ``_host`` binding so ``monkeypatch main.X``
interception stays intact.
"""

from fastapi import APIRouter

from fastapi import Depends
from fastapi import File
from fastapi import Form
from fastapi import Header
from typing import Optional
from sqlalchemy.orm import Session
from fastapi import UploadFile
from mathbank.database import get_db

router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.post('/api/ai/solve')
def ai_solve(content: str=Form(...), question_type: str=Form('detailed_answer'), ocr_result: str=Form(''), custom_prompt: str=Form(''), thinking: str=Form('enabled'), model: str=Form(''), stream: str=Form('false')):
    provider = _host.resolve_text_provider(model or _host.os.getenv('PREFER_SOLVE_MODEL') or 'deepseek-v4-pro')
    api_key = provider.api_key
    api_base = provider.api_base
    model_name = provider.model_name
    provider_name = provider.credential_label
    if not api_key:
        return _host.JSONResponse(content={'status': 'error', 'message': f'未配置对应的 API Key ({provider_name})，无法智能解答！请在工作台右上角设置面板进行配置。'}, status_code=400)
    try:
        system_instructions, user_prompt = _host.build_ai_solve_prompts(question_type=question_type, content=content, ocr_result=ocr_result, custom_prompt=custom_prompt)
        max_output_tokens = 8192 if provider.provider_code == 'bailian' else 16384
        data = {'model': model_name, 'messages': [{'role': 'system', 'content': system_instructions}, {'role': 'user', 'content': user_prompt}], 'max_tokens': max_output_tokens}
        data['temperature'] = 0.2
        data = _host.apply_model_thinking_policy(data, provider=provider, task='solve', thinking_enabled=thinking == 'enabled')
        if stream == 'true':

            def event_generator():
                data['stream'] = True
                try:
                    response = _host.post_chat_completion(provider, data, timeout=_host.AI_REQUEST_TIMEOUT_SECONDS, stream=True, check_status=False)
                    if response.status_code != 200:
                        error_msg = f'{provider_name} 接口错误: HTTP {response.status_code}'
                        yield f"data: {_host.json.dumps({'status': 'error', 'message': error_msg}, ensure_ascii=False)}\n\n"
                        return
                    reasoning_count = 0
                    content_count = 0
                    for line in response.iter_lines():
                        if not line:
                            continue
                        line_str = line.decode('utf-8').strip()
                        if line_str.startswith('data:'):
                            data_content = line_str[5:].strip()
                            if data_content == '[DONE]':
                                break
                            try:
                                chunk_json = _host.json.loads(data_content)
                                usage = chunk_json.get('usage')
                                if usage and isinstance(usage, dict):
                                    c_tok = usage.get('completion_tokens')
                                    r_tok = usage.get('completion_tokens_details', {}).get('reasoning_tokens') if isinstance(usage.get('completion_tokens_details'), dict) else None
                                    if c_tok is not None:
                                        content_count = max(content_count, c_tok)
                                    if r_tok is not None:
                                        reasoning_count = max(reasoning_count, r_tok)
                                delta = chunk_json.get('choices', [{}])[0].get('delta', {})
                                reasoning = delta.get('reasoning_content') or delta.get('reasoning') or ''
                                content_piece = delta.get('content') or ''
                                if reasoning:
                                    cjk_c = sum((1 for c in reasoning if '一' <= c <= '鿿' or '\u3000' <= c <= '〿' or '\uff00' <= c <= '\uffef'))
                                    oth_c = len(reasoning) - cjk_c
                                    reasoning_count += max(1, int(cjk_c * 1.2 + oth_c / 4.0 + 0.99))
                                if content_piece:
                                    cjk_c = sum((1 for c in content_piece if '一' <= c <= '鿿' or '\u3000' <= c <= '〿' or '\uff00' <= c <= '\uffef'))
                                    oth_c = len(content_piece) - cjk_c
                                    content_count += max(1, int(cjk_c * 1.2 + oth_c / 4.0 + 0.99))
                                if reasoning or content_piece:
                                    yield f"data: {_host.json.dumps({'status': 'processing', 'reasoning': reasoning, 'content': content_piece, 'reasoning_count': reasoning_count, 'content_count': content_count}, ensure_ascii=False)}\n\n"
                            except Exception:
                                continue
                    yield f"data: {_host.json.dumps({'status': 'done'}, ensure_ascii=False)}\n\n"
                except _host.requests.exceptions.Timeout:
                    friendly_msg = f'AI 解析生成超时（限制为 {_host.AI_REQUEST_TIMEOUT_SECONDS} 秒）。这通常是因为 {provider_name} 服务端当前排队拥堵或推理速度过慢。建议您稍后再试，或在设置中切换为「DeepSeek 官方」或「阿里百炼」等更稳定的接口平台。'
                    yield f"data: {_host.json.dumps({'status': 'error', 'message': friendly_msg}, ensure_ascii=False)}\n\n"
                except Exception as e:
                    yield f"data: {_host.json.dumps({'status': 'error', 'message': f'AI 解析生成出错: {str(e)}'}, ensure_ascii=False)}\n\n"
            return _host.StreamingResponse(event_generator(), media_type='text/event-stream')
        response = _host.post_chat_completion(provider, data, timeout=_host.AI_REQUEST_TIMEOUT_SECONDS, provider_name=provider_name)
        res_json = response.json()
        msg_obj = res_json.get('choices', [{}])[0].get('message', {})
        ai_message = msg_obj.get('content') or ''
        reasoning_content = msg_obj.get('reasoning_content') or ''
        if not ai_message and reasoning_content:
            ai_message = f'【深度思考推理过程】\n{reasoning_content}\n\n【参考解析】已成功生成推理步骤。如果需要标准的三板块排版，请尝试在控制面板中关闭「AI 深度思考推理」再次生成。'
        if not ai_message:
            print(f'[Solve API] Provider returned an empty message (provider={provider.provider_code}, status={response.status_code}).')
            raise Exception(f'{provider_name} 返回了空消息，请检查 API 或账户余额。')
        return {'status': 'success', 'solution': ai_message}
    except _host.requests.exceptions.Timeout:
        friendly_msg = f'AI 解析生成超时（限制为 {_host.AI_REQUEST_TIMEOUT_SECONDS} 秒）。这通常是因为 {provider_name} 服务端当前排队拥堵或推理速度过慢。建议您稍后再试，或在设置中切换为「DeepSeek 官方」或「阿里百炼」等更稳定的接口平台。'
        return _host.JSONResponse(content={'status': 'error', 'message': friendly_msg}, status_code=500)
    except Exception as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'AI 解析生成出错: {str(e)}'}, status_code=500)


@router.post('/api/render_tikz')
def render_tikz_endpoint(tikz_code: str=Form(...), context: str=Form(''), review_labels: bool=Form(False), adjust_labels: bool=Form(False)):
    """接收 TikZ 代码并编译成静态 PNG，返回其相对路径"""
    try:
        circle_review = {}
        if review_labels or adjust_labels:
            preview = _host.compile_tikz_with_label_review(tikz_code, context=context, adjust=adjust_labels, circle_review=circle_review)
            response = {'status': 'success', 'image_path': preview.image_path}
            if preview.code != tikz_code:
                response['tikz_code'] = preview.code
            if preview.collisions:
                response['label_collisions'] = preview.collisions
        else:
            image_path = _host.compile_tikz_to_png(tikz_code, context=context, circle_review=circle_review) if context or _host.wants_circle_review(tikz_code) else _host.compile_tikz_to_png(tikz_code)
            response = {'status': 'success', 'image_path': image_path}
        if circle_review:
            response['circle_review'] = circle_review
        return response
    except Exception as e:
        raise _host.HTTPException(status_code=400, detail=str(e))


@router.post('/api/correct_tikz')
def correct_tikz_endpoint(tikz_code: str=Form(...), original_image_path: str=Form(...), user_prompt: str=Form(None)):
    """利用用户指定的高级绘图模型进行 TikZ 纠错，支持人工指导意见注入"""
    import base64
    prefer_draw = _host.os.getenv('PREFER_DRAW_MODEL', 'Qwen/Qwen3-VL-32B-Instruct')
    draw_provider = _host.resolve_draw_provider(prefer_draw)
    if not draw_provider.api_key:
        raise _host.HTTPException(status_code=400, detail=f'未配置 {draw_provider.credential_label}！请在设置面板中配置后重试。')
    print(f'[TikZ Correction] 启用 {draw_provider.provider_label} 高级模型进行纠错: {draw_provider.model_name}, Base URL: {draw_provider.chat_completions_url}')
    try:
        clean_original_path = _host.resolve_upload_asset(original_image_path, uploads_dir=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL)
    except _host.AssetSecurityError as exc:
        raise _host.HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        with open(clean_original_path, 'rb') as f:
            encoded_original = base64.b64encode(f.read()).decode('utf-8')
    except Exception as e:
        raise _host.HTTPException(status_code=400, detail=f'读取原始图片失败: {str(e)}')
    rendered_image_path = None
    compile_error_log = None
    try:
        rendered_image_path = _host.compile_tikz_to_png(tikz_code)
    except Exception as e:
        compile_error_log = str(e)
    if rendered_image_path:
        try:
            clean_rendered_path = _host.resolve_upload_asset(rendered_image_path, uploads_dir=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL)
        except _host.AssetSecurityError as exc:
            raise _host.HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            with open(clean_rendered_path, 'rb') as f:
                encoded_rendered = base64.b64encode(f.read()).decode('utf-8')
        except Exception as e:
            raise _host.HTTPException(status_code=400, detail=f'读取渲染出的 TikZ 图片失败: {str(e)}')
        prompt = _host.build_tikz_correction_prompt(tikz_code, user_guidance=user_prompt, rendered_comparison=True)
        content_payload = [{'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{encoded_original}'}}, {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{encoded_rendered}'}}]
        try:
            clean_rendered_path.unlink()
        except Exception:
            pass
    else:
        prompt = _host.build_tikz_correction_prompt(tikz_code, user_guidance=user_prompt, compile_error_log=compile_error_log, rendered_comparison=False)
        content_payload = [{'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{encoded_original}'}}]
    try:
        corrected_code = _host.request_tikz_completion(draw_provider, content_payload, timeout=_host.AI_REQUEST_TIMEOUT_SECONDS)
        return {'status': 'success', 'corrected_code': corrected_code, 'mode': 'visual_diff' if rendered_image_path else 'error_recovery'}
    except Exception as e:
        raise _host.HTTPException(status_code=400, detail=f'AI 纠错请求失败: {str(e)}')


@router.post('/api/ai/draw_tikz')
def draw_tikz_workbench_endpoint(instruction: str=Form(''), context: str=Form(''), existing_tikz: str=Form(''), reference_image_path: str=Form(''), reference_image: Optional[UploadFile]=File(None)):
    """从文字、参考图或已有源码生成/修改 TikZ，供手动录题工作台使用。"""
    instruction = (instruction or '').strip()
    context = (context or '').strip()
    existing_tikz = (existing_tikz or '').strip()
    reference_image_path = (reference_image_path or '').strip()
    has_uploaded_reference = bool(reference_image and reference_image.filename)
    has_reference = has_uploaded_reference or bool(reference_image_path)
    if not instruction and (not existing_tikz) and (not has_reference):
        raise _host.HTTPException(status_code=400, detail='请输入绘图要求、上传参考图或提供已有 TikZ 源码。')
    if len(instruction) > 4000:
        raise _host.HTTPException(status_code=400, detail='绘图要求不能超过 4000 个字符。')
    if len(context) > 30000:
        raise _host.HTTPException(status_code=400, detail='绘图上下文不能超过 30000 个字符。')
    if len(existing_tikz) > 200000:
        raise _host.HTTPException(status_code=400, detail='TikZ 源码不能超过 200000 个字符。')
    reference_path: _host.Optional[_host.Path] = None
    temporary_reference_path: _host.Optional[_host.Path] = None
    persisted_reference_url = ''
    try:
        if has_uploaded_reference:
            raw = _host.read_stream_limited(reference_image.file, _host.MAX_SINGLE_IMAGE_BYTES)
            normalized = _host.normalize_raster_image(raw)
            temporary_reference_path = _host.Path(_host.TMP_UPLOAD_DIR) / f'tikz_reference_{_host.uuid.uuid4().hex}{normalized.extension}'
            temporary_reference_path.write_bytes(normalized.data)
            reference_path = temporary_reference_path
        elif reference_image_path:
            normalized_reference = _host.normalize_upload_asset_reference(reference_image_path, uploads_dir=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL)
            reference_path = _host.resolve_upload_asset(normalized_reference, uploads_dir=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL)
            persisted_reference_url = normalized_reference
        prefer_draw = _host.os.getenv('PREFER_DRAW_MODEL') or _host.os.getenv('PREFER_PARSE_MODEL') or 'Qwen/Qwen3-VL-32B-Instruct'
        tikz_code = _host.draw_tikz_via_high_model(str(reference_path) if reference_path else None, prefer_draw, latex_content=context, instruction=instruction, existing_tikz=existing_tikz, require_image_support=has_reference)
        if not tikz_code:
            raise RuntimeError('TikZ 绘图模型未返回可用源码，请检查绘图模型与 API 密钥设置。')
        if temporary_reference_path is not None:
            persisted_name = f'tikz_reference_{_host.uuid.uuid4().hex}{temporary_reference_path.suffix.lower()}'
            persisted_path = _host.Path(_host.UPLOAD_DIR) / persisted_name
            temporary_reference_path.replace(persisted_path)
            temporary_reference_path = None
            persisted_reference_url = f'/{_host.UPLOAD_DIR_REL}/{persisted_name}'
        return {'status': 'success', 'tikz_code': tikz_code, 'used_reference_image': has_reference, 'reference_image_path': persisted_reference_url}
    except _host.UploadTooLargeError as exc:
        raise _host.HTTPException(status_code=413, detail=f'参考图不能超过 {_host.MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)}MB。') from exc
    except _host.InvalidImageError as exc:
        raise _host.HTTPException(status_code=400, detail=f'参考图无效: {str(exc)}') from exc
    except _host.HTTPException:
        raise
    except Exception as exc:
        raise _host.HTTPException(status_code=400, detail=f'AI TikZ 绘图失败: {str(exc)}') from exc
    finally:
        if temporary_reference_path is not None:
            try:
                temporary_reference_path.unlink(missing_ok=True)
            except OSError:
                pass


@router.post('/api/ai/draw_tikz_from_image')
def draw_tikz_from_image_endpoint(image_path: str=Form(...), latex_content: str=Form(None), x_local_token: str=Header(None, alias='X-Local-Token')):
    """根据指定的题目图片，调用高级多模态模型生成对应的 LaTeX TikZ 代码"""
    if not x_local_token or not _host.secrets.compare_digest(x_local_token, _host.LOCAL_TOKEN):
        raise _host.HTTPException(status_code=401, detail='Unauthorized')
    try:
        physical_path = _host.resolve_upload_asset(image_path, uploads_dir=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL)
    except _host.AssetSecurityError as exc:
        raise _host.HTTPException(status_code=404, detail=str(exc)) from exc
    prefer_draw = _host.os.getenv('PREFER_DRAW_MODEL') or _host.os.getenv('PREFER_PARSE_MODEL') or 'Qwen/Qwen3-VL-32B-Instruct'
    try:
        print(f'[API Draw TikZ] 正在调用高级模型 {prefer_draw} 对插图 {image_path} 进行多模态 TikZ 绘图分析...')
        tikz_code = _host.draw_tikz_via_high_model(physical_path, prefer_draw, latex_content=latex_content)
        if not tikz_code:
            raise RuntimeError(f'多模态高级模型 {prefer_draw} 未能生成有效的 TikZ 代码')
        return {'status': 'success', 'tikz_code': tikz_code}
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise _host.HTTPException(status_code=400, detail=f'AI 识图绘图失败: {str(e)}')


@router.post('/api/ai/classify')
def ai_classify(content: str=Form(...), answer_markdown: str=Form(''), review_markdown: str=Form(''), db: Session=Depends(get_db), expected_version_code: Optional[str]=Form(None), quality: Optional[str]=Form(None)):
    try:
        classify_policy = _host.resolve_classification_policy(mode=quality if isinstance(quality, str) else None)
    except ValueError as exc:
        return _host.JSONResponse(content={'status': 'error', 'message': str(exc)}, status_code=400)
    classify_model = _host.os.getenv('PREFER_CLASSIFY_MODEL') or _host.os.getenv('DEEPSEEK_CLASSIFY_MODEL') or _host.os.getenv('PREFER_PARSE_MODEL') or 'deepseek-flash'
    provider = _host.resolve_text_provider(classify_model)
    api_key = provider.api_key
    api_base = provider.api_base
    model_name = provider.model_name
    provider_name = provider.credential_label
    if not api_key:
        return _host.JSONResponse(content={'status': 'error', 'message': f'未配置对应的 API Key ({provider_name})，无法自动智能分类！请在工作台右上角设置面板进行配置。'}, status_code=400)
    try:
        version_code = _host.get_active_version_code()
        if isinstance(expected_version_code, str) and expected_version_code != version_code:
            return _host.JSONResponse(content={'status': 'error', 'message': '当前教材版本已变化，请刷新后重新分类。'}, status_code=409)
        curriculum = _host.copy.deepcopy(_host.get_current_curriculum())
        knowledge_catalog = _host.copy.deepcopy(_host.load_ai_knowledge_catalog(db))
        system_instructions = _host.build_classification_system_prompt(curriculum, knowledge_catalog)
        question_input = {'content': content, 'answer_markdown': answer_markdown if isinstance(answer_markdown, str) else '', 'review_markdown': review_markdown if isinstance(review_markdown, str) else ''}
        user_message, input_context, input_warnings = _host.build_classification_user_message(question_input, provider, uploads_dir=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL)
        if input_context.get('image_manifest'):
            from mathbank.prompts import build_classification_image_evidence_rule
            system_instructions += build_classification_image_evidence_rule()
        started = _host.time.monotonic()
        data = {'model': model_name, 'messages': [{'role': 'system', 'content': system_instructions}, user_message], 'response_format': {'type': 'json_object'}, 'temperature': 0.2, 'max_tokens': classify_policy.output_tokens}
        data = _host.apply_model_thinking_policy(data, provider=provider, task='classify', thinking_enabled=classify_policy.thinking_enabled)
        response = _host.post_chat_completion(provider, data, timeout=_host.CLASSIFICATION_TIMEOUT_SECONDS, provider_name=provider_name)
        result, usage = _host.parse_classification_response(response.json())
        if 'knowledge_points' in result:
            question_input['knowledge_points'] = result['knowledge_points']
        _host.annotate_ai_knowledge_points(question_input, knowledge_catalog, image_sources=input_context.get('image_manifest'))
        placement = {'category_compulsory': result.get('compulsory', ''), 'category_chapter': result.get('chapter', ''), 'category_knowledge': result.get('knowledge', '')}
        _host.normalize_import_classifications([placement], curriculum)
        compulsory = placement['category_compulsory']
        chapter = placement['category_chapter']
        knowledge = placement['category_knowledge']
        structured_question_form = _host.detect_structured_question_form(content)
        question_form = structured_question_form or _host.normalize_ai_question_form(result.get('question_form'))
        question_form_source = 'structure' if structured_question_form else 'ai'
        if _host.get_active_version_code() != version_code:
            return _host.JSONResponse(content={'status': 'error', 'message': '分类期间教材版本已变化，请保留当前编辑并重新分类。'}, status_code=409)
        curr = curriculum
        placement_valid = compulsory in curr and chapter in curr[compulsory] and isinstance(knowledge, str) and (not knowledge or knowledge in curr[compulsory][chapter])
        return {'status': 'success', 'compulsory': compulsory, 'chapter': chapter, 'knowledge': knowledge, 'question_form': question_form, 'question_form_source': question_form_source, 'knowledge_points': question_input['knowledge_points'], 'knowledge_point_warnings': question_input['knowledge_point_warnings'] + input_warnings, 'knowledge_point_diagnostics': question_input['knowledge_point_diagnostics'], 'placement_valid': placement_valid, 'classification_diagnostics': {'elapsed_ms': round((_host.time.monotonic() - started) * 1000), 'usage': usage, 'input_context': input_context, 'policy': _host.public_classification_policy(classify_policy), 'effective_output_tokens': data.get('max_completion_tokens', data.get('max_tokens')), 'effective_enable_thinking': data.get('enable_thinking'), 'effective_reasoning_effort': data.get('reasoning_effort')}, 'version_code': version_code, **({'classification_review': placement['classification_review']} if 'classification_review' in placement else {})}
    except Exception as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'AI 智能分类失败: {str(e)}'}, status_code=500)


@router.post('/api/ai/parse-paper')
def ai_parse_paper(latex_content: str=Form(...), paper_title: str=Form(''), image_mapping_json: str=Form('{}'), generate_answers: str=Form('false'), source_format: str=Form('tex')):
    return _host.document_pipeline.ai_parse_paper(_host.sys.modules[_host.__name__], latex_content=latex_content, paper_title=paper_title, image_mapping_json=image_mapping_json, generate_answers=generate_answers, source_format=source_format)


@router.post('/api/ai/manual-crop-pdf')
def manual_crop_pdf(payload: dict):
    """Crop locally, including retained projects whose runtime task expired."""
    project_id = payload.get('project_id') if isinstance(payload, dict) else None
    if project_id:
        try:
            if not _host.DOCUMENT_PROJECTS:
                raise _host.DocumentProjectError('本地工程未启用。')
            with _host.DOCUMENT_PROJECTS.operation(project_id):
                _host.DOCUMENT_PROJECTS.touch(project_id)
                return _host._manual_crop_pdf_impl(payload, project_id)
        except _host.DocumentProjectError as exc:
            return _host.JSONResponse({'status': 'error', 'message': str(exc)}, status_code=409)
    return _host._manual_crop_pdf_impl(payload)


@router.post('/api/ai/clear-temp-crops')
def clear_temp_crops(payload: dict):
    """物理删除传递来的未入库临时裁剪图片路径"""
    try:
        paths = payload.get('paths', [])
        if not isinstance(paths, list):
            raise ValueError('paths 必须是数组。')
        removed_count = _host._delete_task_temp_assets(paths)
        return {'status': 'success', 'message': f'成功物理清除 {removed_count} 张废弃插图图片。'}
    except Exception as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'清理临时插图出错: {str(e)}'}, status_code=500)
