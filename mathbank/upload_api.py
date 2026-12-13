"""FastAPI routes for the upload api domain (migrated from main.py).

Signatures are unchanged for FastAPI DI; body references to the main module
namespace resolve through the live ``_host`` binding so ``monkeypatch main.X``
interception stays intact.
"""

from fastapi import APIRouter

from fastapi import File
from fastapi import Form
from typing import List
from fastapi import UploadFile

router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.post('/api/format/fractions')
def format_fraction_style(text: str=Form('', max_length=200000)):
    """Format an editor snapshot without reading or writing stored questions."""
    normalized = _host.normalize_fraction_style(text)
    return {'text': normalized, 'changed': normalized != text}


@router.post('/api/upload')
def upload_image(file: UploadFile=File(...)):
    try:
        raw = _host.read_stream_limited(file.file, _host.MAX_SINGLE_IMAGE_BYTES)
        normalized = _host.normalize_raster_image(raw)
        filename = f'{_host.uuid.uuid4().hex}{normalized.extension}'
        filepath = _host.os.path.join(_host.UPLOAD_DIR, filename)
        with open(filepath, 'wb') as f:
            f.write(normalized.data)
        relative_path = f'/{_host.UPLOAD_DIR_REL}/{filename}'
        return {'status': 'success', 'file_path': relative_path, 'filename': file.filename}
    except _host.UploadTooLargeError:
        return _host.JSONResponse(content={'status': 'error', 'message': f'图片过大，请上传 {_host.MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)}MB 以内的文件。'}, status_code=413)
    except _host.InvalidImageError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'图片上传失败: {str(e)}'}, status_code=400)
    except Exception as e:
        print(f'[Upload Error] {type(e).__name__}: {e}')
        return _host.JSONResponse(content={'status': 'error', 'message': '文件上传失败，请检查文件后重试。'}, status_code=500)


@router.post('/api/ocr')
def ocr_formula(file: UploadFile=File(...), engine: str=Form(None), skip_tikz: bool=Form(False)):
    import re
    temp_filepath = None
    try:
        file_bytes = _host.read_stream_limited(file.file, _host.MAX_OCR_IMAGE_BYTES)
        normalized = _host.normalize_raster_image(file_bytes)
        image = _host.Image.open(_host.io.BytesIO(normalized.data)).convert('RGB')
        image = _host.auto_crop_image(image)
        filename = f'ocr_original_{_host.uuid.uuid4().hex[:12]}.png'
        temp_filepath = _host.os.path.join(_host.UPLOAD_DIR, filename)
        image.save(temp_filepath, format='PNG')
        if not engine or engine == 'default':
            engine = _host.os.getenv('OCR_PREFER_ENGINE', 'siliconflow')
        print(f'[OCR Flow] 当前决策分配识图引擎: {engine}')
        latex_content = None
        confidence = 0.95
        provider = ''
        known_ocr_engines = {'deepseek', 'siliconflow', 'ali_bailian', 'bailian', 'zhongzhan', 'zhongzhan_gpt', 'zhongzhan_claude'}
        if engine in known_ocr_engines:
            ocr_provider = _host.resolve_ocr_provider(engine)
            if ocr_provider.api_key and ocr_provider.api_key.strip():
                try:
                    with _host.PDF_OCR_SEMAPHORE:
                        latex_content = _host.ocr_via_provider(temp_filepath, ocr_provider, single_question_layout=True)
                    confidence = 0.99
                    provider = f'{ocr_provider.provider_label} ({ocr_provider.model_name})'
                except Exception as e:
                    print(f'[{ocr_provider.provider_label} 识别失败] 发生异常: {str(e)}')
            else:
                print(f'[OCR Flow Warning] 未配置 {ocr_provider.credential_label}，当前识图引擎无法启动！')
        if not latex_content:
            raise RuntimeError('当前分配的识图引擎无法启动或识别失败。请检查系统设置中所选识图平台的 API Key、模型名称和接口地址。')
        recognized = _host.parse_single_ocr_response(latex_content)
        recognized = _host.review_single_ocr_figures(recognized, temp_filepath, ocr_provider, post=_host.post_chat_completion, semaphore=_host.PDF_OCR_SEMAPHORE)
        prefer_draw = _host.os.getenv('PREFER_DRAW_MODEL', 'Qwen/Qwen3-VL-32B-Instruct')

        def draw_one(crop_path, text_context, instruction):
            return _host.draw_tikz_via_high_model(crop_path, prefer_draw, latex_content=text_context, instruction=instruction, require_image_support=True)

        def compile_one(code):
            preview = _host.compile_tikz_with_label_review(code, context=recognized['markdown'], adjust=True)
            if preview.collisions:
                (_host.Path(_host.UPLOAD_DIR) / _host.Path(preview.image_path).name).unlink(missing_ok=True)
                raise _host.TikzGeometryError('图中点名与线条重叠。')
            return preview
        figures = _host.materialize_ocr_illustrations(recognized, image, skip_tikz=skip_tikz, upload_root=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL, draw=draw_one, compile_tikz=compile_one, require_review=True, verified_crops=recognized['_verified_crops'])
        figures = _host.review_tikz_previews(figures, ocr_provider, upload_root=_host.UPLOAD_DIR, url_prefix=_host.UPLOAD_DIR_REL, summary=recognized['illustration_review'], post=_host.post_chat_completion, semaphore=_host.PDF_OCR_SEMAPHORE)
        latex_content = figures['markdown'].replace('\\,', '').replace('\\!', '')
        latex_content = _host.normalize_fillin_macro(latex_content)
        latex_content = _host.normalize_table_math_wrappers(latex_content)
        latex_content = _host.normalize_question_math_markdown(latex_content)
        first_asset = figures['tikz_assets'][0] if figures['tikz_assets'] else {}
        saved_filepath = temp_filepath
        temp_filepath = None
        return {'status': 'success', 'latex': latex_content, 'confidence': confidence, 'provider': provider, 'image_path': f'/{_host.UPLOAD_DIR_REL}/{_host.os.path.basename(saved_filepath)}', 'tikz_code': first_asset.get('tikz_code'), 'tikz_image_path': first_asset.get('image_path'), 'illustrations': figures['illustrations'], 'tikz_assets': figures['tikz_assets'], 'image_layouts': figures['image_layouts'], 'warnings': figures['warnings'], 'illustration_review': figures['illustration_review']}
    except _host.UploadTooLargeError:
        return _host.JSONResponse(content={'status': 'error', 'message': f'公式识图失败: 图片不能超过 {_host.MAX_OCR_IMAGE_BYTES // (1024 * 1024)}MB。'}, status_code=413)
    except _host.InvalidImageError as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'公式识图失败: {str(e)}'}, status_code=400)
    except Exception as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'公式识图失败: {str(e)}'}, status_code=500)
    finally:
        if temp_filepath and _host.os.path.exists(temp_filepath):
            try:
                _host.os.remove(temp_filepath)
            except Exception as e_cleanup:
                print(f'[OCR Flow Cleanup Error] 无法删除临时文件 {temp_filepath}: {str(e_cleanup)}')


@router.post('/api/upload/tex-source')
def upload_tex_source(file: UploadFile=File(...)):
    """Decode and inspect a single TeX source file without executing it."""
    filename = file.filename or ''
    if not filename.lower().endswith('.tex'):
        return _host.JSONResponse(content={'status': 'error', 'message': '上传文件格式不正确，必须为 .tex 格式！'}, status_code=400)
    try:
        content = _host.read_stream_limited(file.file, _host.MAX_TEX_BYTES)
        result = _host.decode_and_prepare_tex(content)
        return {'status': 'success', 'source': result['source'], 'title': result['title'], 'diagnostics': result['diagnostics']}
    except _host.UploadTooLargeError:
        return _host.JSONResponse(content={'status': 'error', 'message': f'TeX 文件过大，请上传 {_host.MAX_TEX_BYTES // (1024 * 1024)}MB 以内的单文件试卷源码！'}, status_code=413)
    except ValueError as exc:
        return _host.JSONResponse(content={'status': 'error', 'message': str(exc)}, status_code=400)


@router.post('/api/upload/markdown-source')
def upload_markdown_source(file: UploadFile=File(...)):
    """Decode a bounded Markdown source without reading its linked assets."""
    if not (file.filename or '').lower().endswith('.md'):
        return _host.JSONResponse(content={'status': 'error', 'message': '上传文件格式不正确，必须为 .md 格式！'}, status_code=400)
    try:
        result = _host.decode_and_prepare_markdown(_host.read_stream_limited(file.file, _host.MAX_MARKDOWN_BYTES))
        return {'status': 'success', 'source': result['source'], 'title': result['title'], 'diagnostics': result['diagnostics']}
    except _host.UploadTooLargeError:
        return _host.JSONResponse(content={'status': 'error', 'message': f'Markdown 文件过大，请上传 {_host.MAX_MARKDOWN_BYTES // (1024 * 1024)}MB 以内的单文件试卷源码！'}, status_code=413)
    except ValueError as exc:
        return _host.JSONResponse(content={'status': 'error', 'message': str(exc)}, status_code=400)


@router.post('/api/upload/batch')
def upload_batch_images(files: List[UploadFile]=File(...)):
    try:
        if not files or len(files) > 20:
            return _host.JSONResponse(content={'status': 'error', 'message': '配图数量必须为 1 至 20 张。'}, status_code=400)
        validated = []
        total_bytes = 0
        seen_names: set[str] = set()
        for file in files:
            original_name = _host.tex_asset_basename(file.filename or 'image') or 'image'
            normalized_name = original_name.casefold()
            if normalized_name in seen_names:
                raise ValueError(f'存在重名配图 {original_name}，请保留一张或先重命名。')
            seen_names.add(normalized_name)
            try:
                raw = _host.read_stream_limited(file.file, _host.MAX_SINGLE_IMAGE_BYTES)
            except _host.UploadTooLargeError as exc:
                raise ValueError(f'图片 {original_name} 超过 {_host.MAX_SINGLE_IMAGE_BYTES // (1024 * 1024)}MB。') from exc
            total_bytes += len(raw)
            if total_bytes > 50 * 1024 * 1024:
                raise ValueError('配图总大小不能超过 50MB。')
            try:
                normalized = _host.normalize_raster_image(raw)
            except _host.InvalidImageError as exc:
                raise ValueError(f'图片 {original_name} 不是安全的栅格图片。') from exc
            validated.append((original_name, normalized))
        mapping = {}
        for original_name, normalized in validated:
            filename = f'{_host.uuid.uuid4().hex}{normalized.extension}'
            filepath = _host.os.path.join(_host.UPLOAD_DIR, filename)
            with open(filepath, 'wb') as f:
                f.write(normalized.data)
            relative_path = f'/{_host.UPLOAD_DIR_REL}/{filename}'
            mapping[original_name] = relative_path
        return {'status': 'success', 'mapping': mapping}
    except (ValueError, OSError, _host.Image.DecompressionBombError) as e:
        return _host.JSONResponse(content={'status': 'error', 'message': f'批量图片上传失败: {str(e)}'}, status_code=400)
