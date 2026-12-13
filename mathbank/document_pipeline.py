"""Document import pipeline (PDF/Word) and paper text import orchestration.

Bodies were moved out of `main.py`.  Every reference to a `main` module
global goes through the live `host` module passed by the thin wrappers in
`main.py` so monkeypatching `main.<name>` keeps working.
"""
from __future__ import annotations


def run_pdf_parsing_task(host, task_id: str, file_bytes: bytes, filename: str, generate_answers: bool=False, page_range: str=None, pdf_strategy: str='native_preferred', pdf_verify_suspicions: bool=True, resume_state=None, split_retry=None, mineru_source=None, mineru_figures_only=False, whole_page_ocr_dpi=150, pdf_mineru_figures='system', pdf_ocr_engine='existing', pdf_parse_model=''):
    """PDF parsing with bounded OCR concurrency and cooperative cancellation."""
    from contextlib import closing
    from mathbank.pdf_fidelity import clean_empty_fraction_wrappers, enforce_source_fields, protect_choice_grids
    from mathbank.mineru_api import mineru_api_token, mineru_pdf_figures_enabled
    from mathbank.pdf_request_pipeline import iter_pdf_page_requests
    from mathbank.pdf_vision_request import PDFVisionRequestError
    from mathbank.pdf_partial import SCHEMA as PDF_PARTIAL_SCHEMA, source_binding, checkpoint_summary, complete_boundary_drafts, merge_partial_drafts, merge_recovered_questions
    recovery = host.copy.deepcopy(resume_state) if isinstance(resume_state, dict) else None
    temp_assets: list[str] = []
    tmp_pdf_path = host.Path(host.TMP_UPLOAD_DIR) / f'{task_id}.pdf'
    diagnostics: dict = {}
    layout_result = None
    page_urls = []
    target_page_indices = []
    ocr_results = []
    source_pages = None
    retry_material = None
    review_preview_published = False
    vision_lock = host.threading.Lock()
    use_mineru_ocr = pdf_strategy == 'layout_aware' and pdf_ocr_engine == 'mineru'
    mineru_api_enabled = pdf_strategy == 'layout_aware' and mineru_source is None and (use_mineru_ocr or pdf_mineru_figures == 'mineru' or (pdf_mineru_figures == 'system' and mineru_pdf_figures_enabled()))
    mineru_token = mineru_api_token() if mineru_api_enabled else ''
    if recovery is not None:
        whole_page_ocr_dpi = recovery.get('whole_page_ocr_dpi', whole_page_ocr_dpi)
    if type(whole_page_ocr_dpi) is not int or whole_page_ocr_dpi not in {150, 300}:
        host.DOCUMENT_TASKS.fail(task_id, '整页识图分辨率无效。', document_type='pdf')
        return
    if mineru_source is not None or mineru_figures_only:
        from mathbank.pdf_mineru_source import MineruPDFSource
        if not isinstance(mineru_source, MineruPDFSource) or mineru_source.source_sha256 != host.hashlib.sha256(file_bytes).hexdigest() or pdf_strategy != 'layout_aware':
            host.DOCUMENT_TASKS.fail(task_id, 'MinerU 结果未绑定到当前原件及智能图文任务。', document_type='pdf')
            return

    def check_pdf_cancelled():
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        if not host.DOCUMENT_TASKS.exists(task_id):
            raise host.TaskCancelled('PDF 任务已移除。')

    def fetch_mineru_source(message):
        from mathbank.mineru_api import request_mineru_pdf_figures
        if not mineru_token:
            diagnostics['pdf_mineru_api'] = {'status': 'fallback', 'message': 'MinerU API Token 未配置，已沿用现行 PDF 流程。'}
            return None
        host.DOCUMENT_TASKS.update(task_id, log=message)
        try:
            result = request_mineru_pdf_figures(file_bytes, mineru_token, check_cancelled=check_pdf_cancelled)
        except host.TaskCancelled:
            raise
        except ValueError as exc:
            diagnostics['pdf_mineru_api'] = {'status': 'fallback', 'message': f'{exc} 已沿用现行 PDF 流程。'}
            return None
        diagnostics['pdf_mineru_api'] = {'status': 'ready'}
        return result

    def report_pdf_attempt(event):
        check_pdf_cancelled()
        with vision_lock:
            report = diagnostics.setdefault('pdf_vision', {'timeout_seconds': host.DOCUMENT_AI_TIMEOUT_SECONDS, 'max_attempts': 2, 'attempts': []})
            event = {**event, 'page_number': event['page_index'] + 1}
            identity = (event['page_index'], event['stage'], event['attempt'])
            previous = next((item for item in report['attempts'] if (item['page_index'], item['stage'], item['attempt']) == identity), None)
            if previous is None:
                report['attempts'].append(event)
            else:
                previous.update(event)
            report['calls'] = len(report['attempts'])
            report['retries'] = sum((item['attempt'] > 1 for item in report['attempts']))
            report['usage'] = host.collected_usage(report['attempts'])
            report['usage_complete'] = all((all((key in item['usage'] for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'))) for item in report['attempts']))
            if event['status'] == 'running':
                log = f"第 {event['page_number']} 页识别：第 {event['attempt']} / 2 次尝试，每次等待上限 {host.DOCUMENT_AI_TIMEOUT_SECONDS} 秒..."
            elif event.get('retrying'):
                log = f"第 {event['page_number']} 页识别失败，准备重试一次：{event['error']}"
            else:
                log = None
            changes = {'diagnostics': host.copy.deepcopy(diagnostics)}
            if log:
                changes['log'] = log
            host.DOCUMENT_TASKS.update(task_id, **changes)

    def report_pdf_split_attempt(event):
        check_pdf_cancelled()
        if event.get('stream_progress'):
            received = event.get('stream_content_characters', 0)
            log = f'模型已返回 {received} 个正文字符，正在接收完整拆题结果...' if received else None
        elif event['status'] == 'running':
            log = f"正在拆解已识别的试卷文本：第 {event['attempt']} / {event.get('max_attempts', 2)} 次尝试，每次等待上限 {host.PAPER_SPLIT_TIMEOUT_SECONDS} 秒..."
        elif event.get('retrying'):
            log = f"试卷文本拆题失败，准备重试一次：{event['error']}"
        else:
            log = None
        changes = {'diagnostics': host.copy.deepcopy(diagnostics)}
        if log:
            changes['log'] = log
        host.DOCUMENT_TASKS.update(task_id, **changes)

    def retain_split_input(source_content, model_source):
        cache = {'source_sha256': host.hashlib.sha256(file_bytes).hexdigest(), 'model_source_sha256': host.hashlib.sha256(model_source.encode('utf-8')).hexdigest(), 'input_characters': len(model_source), 'status': 'complete', 'source_markdown': source_content, 'model_source': model_source}
        if len(host.json.dumps(cache, ensure_ascii=False)) > host.PAPER_SPLIT_CACHE_MAX_CHARACTERS:
            cache = {key: value for key, value in cache.items() if key not in ('source_markdown', 'model_source')}
            cache['status'] = 'metadata_only'
        host.DOCUMENT_TASKS.update(task_id, pdf_source_cache=cache)
    try:
        import pymupdf as fitz
    except ImportError:
        host.DOCUMENT_TASKS.fail(task_id, '本地 Python 环境未安装 PyMuPDF，请通过 pip install pymupdf 安装依赖！', document_type='pdf')
        return

    def prepare_for_splitting():
        nonlocal temp_assets, diagnostics, target_page_indices, ocr_results, layout_result, source_pages
        nonlocal mineru_source, mineru_figures_only
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        if resume_state is not None:
            original_input = (host.DOCUMENT_TASKS.snapshot(task_id) or {}).get('document_input') or {}
            if not recovery or recovery.get('schema') != PDF_PARTIAL_SCHEMA or recovery.get('task_id') != task_id or (recovery.get('binding') != source_binding(original_input)) or (recovery.get('source_sha256') != host.hashlib.sha256(file_bytes).hexdigest()) or (recovery.get('phase') != 'page_retry'):
                raise ValueError('PDF 局部补做检查点与原文档不一致，请保留原文和已有题稿。')
            diagnostics = host.copy.deepcopy(recovery.get('diagnostics') or {})
            diagnostics['pdf_partial_checkpoint'] = checkpoint_summary(recovery)
            temp_assets = list(recovery.get('temp_assets') or [])
        if pdf_strategy not in host.PDF_STRATEGIES:
            raise ValueError('不支持的 PDF 解析策略。')
        tmp_pdf_path.write_bytes(file_bytes)
        host.DOCUMENT_TASKS.update(task_id, status='processing_images', progress=10, log='已接收文件，正在渲染 PDF 高清页面...', document_type='pdf', temp_assets=[])
        page_images: list[str] = []
        page_layout_infos: dict[int, dict] = {}
        joint_page_results: dict[int, dict] = {}
        with fitz.open(tmp_pdf_path) as document:
            total_pages = len(document)
            if total_pages == 0:
                raise ValueError('此 PDF 没有有效页面，或者格式已损坏！')
            target_page_indices = host.parse_page_range(page_range, total_pages)
            if len(target_page_indices) > host.MAX_PDF_TASK_PAGES:
                raise ValueError(f'单次最多解析 {host.MAX_PDF_TASK_PAGES} 页，请填写较小的页码范围。')
            for page_num in target_page_indices:
                check_pdf_cancelled()
                page = document[page_num]
                estimated_pixels = int(page.rect.width / 72 * 150 * (page.rect.height / 72 * 150))
                if estimated_pixels > host.LIMITS.image_pixels:
                    raise ValueError(f'第 {page_num + 1} 页尺寸异常，已停止高清渲染。')
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        total_target_pages = len(target_page_indices)
        if pdf_strategy == 'force_ocr':
            inspector_result = {'pages': [], 'pdf_type': 'scanned'}
            inspector_pages = {}
        else:
            inspector_result = host.inspect_and_extract_pdf(file_bytes, task_id, page_indices=target_page_indices, include_source_review_evidence=True)
            inspector_pages = {int(page.get('page_index')): page for page in inspector_result.get('pages', []) if page.get('page_index') is not None}
            diagnostics['pdf_native_quality'] = [{'page_number': index + 1, 'reasons': page['quality_reasons']} for index, page in inspector_pages.items() if page.get('quality_reasons')]
            diagnostics['pdf_native_repair'] = [{'page_number': index + 1, **page['native_repair']} for index, page in inspector_pages.items() if page.get('native_repair')]
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        ocr_results = [None] * total_target_pages
        pages_requiring_ocr = []
        native_page_count = 0
        for local_idx, page_num in enumerate(target_page_indices):
            page_info = inspector_pages.get(page_num)
            native_text = str((page_info or {}).get('markdown') or '').strip()
            if page_info and (not page_info.get('needs_ocr')) and native_text:
                ocr_results[local_idx] = f'<!-- MATHBANK_PDF_PAGE:{page_num + 1} -->\n{native_text}'
                native_page_count += 1
            else:
                pages_requiring_ocr.append(local_idx)
        furniture_pages = set()
        if pdf_strategy == 'layout_aware':
            from mathbank.pdf_blank_pages import is_confirmed_number_only_page
            possible = [index for index in pages_requiring_ocr if str(inspector_pages.get(target_page_indices[index], {}).get('markdown') or '').strip() in {'', str(target_page_indices[index] + 1)}]
            if possible:
                with fitz.open(tmp_pdf_path) as document:
                    for index in possible:
                        check_pdf_cancelled()
                        number = target_page_indices[index]
                        if is_confirmed_number_only_page(document[number]):
                            furniture_pages.add(index)
                            ocr_results[index] = f'<!-- MATHBANK_PDF_PAGE:{number + 1} -->\n'
            pages_requiring_ocr = [index for index in pages_requiring_ocr if index not in furniture_pages]
        all_ocr_indices = set(pages_requiring_ocr)
        if recovery is not None:
            if recovery.get('page_indices') != target_page_indices:
                raise ValueError('PDF 补做页码范围与原任务不一致。')
            cached_texts = recovery['page_texts']
            if len(cached_texts) != total_target_pages:
                raise ValueError('PDF 补做转录范围不完整。')
            for index, cached in enumerate(cached_texts):
                if cached is not None:
                    if not isinstance(cached, str) or host.hashlib.sha256(cached.encode('utf-8')).hexdigest() != recovery['page_text_hashes'][index]:
                        raise ValueError('PDF 已成功页面的转录校验失败，未重新识别。')
                    ocr_results[index] = cached
            pages_requiring_ocr = [index for index in pages_requiring_ocr if cached_texts[index] is None]
            joint_page_results.update(host.copy.deepcopy(recovery.get('joint_page_results') or {}))
            all_ocr_indices.update(recovery.get('ocr_indices') or [])
            diagnostics['pdf_partial_recovery'] = {'reused_pages': sum((text is not None for text in cached_texts)), 'requested_pages': [target_page_indices[index] + 1 for index in pages_requiring_ocr]}
        if use_mineru_ocr and mineru_api_enabled and pages_requiring_ocr and (recovery is None):
            mineru_source = fetch_mineru_source('正在使用 MinerU 转录需要识图的 PDF 页面…')
        mineru_pending = {index: item for index in pages_requiring_ocr if mineru_source is not None and (not mineru_figures_only) and (item := mineru_source.page(target_page_indices[index]))}
        regional_plans: dict[int, dict] = host.copy.deepcopy((recovery or {}).get('regional_plans') or {})
        if pdf_strategy != 'force_ocr' and pages_requiring_ocr:
            from mathbank.pdf_native_regions import plan_pdf_regions
            with fitz.open(stream=file_bytes, filetype='pdf') as document:
                for local_idx in pages_requiring_ocr:
                    host.DOCUMENT_TASKS.check_cancelled(task_id)
                    if local_idx in mineru_pending:
                        continue
                    page_num = target_page_indices[local_idx]
                    info = page_layout_infos.get(page_num)
                    if info is None:
                        info = host.inspect_pdf_page(document[page_num], page_num)
                        page_layout_infos[page_num] = info
                    plan = plan_pdf_regions(document[page_num], info)
                    if plan is not None:
                        regional_plans[local_idx] = plan
        detail_results: dict[int, dict] = {}
        full_ocr_300 = set()
        full_ocr_300_fallback = []
        ocr_indices = set(pages_requiring_ocr)

        def register_vision_asset(path):
            if path not in temp_assets:
                temp_assets.append(path)
            if not host.DOCUMENT_TASKS.add_temp_asset(task_id, path):
                raise host.TaskCancelled('PDF 任务已移除。')
            check_pdf_cancelled()

        def prepare_full_ocr_300(page, page_num):
            pixel_rect = (page.rect * fitz.Matrix(300 / 72, 300 / 72)).irect
            if pixel_rect.width * pixel_rect.height > host.LIMITS.image_pixels:
                return None
            path = None
            created = False
            try:
                data = page.get_pixmap(dpi=300, alpha=False).tobytes('png')
                if len(data) > 20 * 1024 * 1024:
                    return None
                path = host.Path(host.TMP_UPLOAD_DIR) / f'pdf_ocr300_{task_id}_{page_num}_{host.uuid.uuid4().hex}.png'
                with path.open('xb') as handle:
                    created = True
                    handle.write(data)
                url = f'/{host.UPLOAD_DIR_REL}/tmp/{path.name}'
                register_vision_asset(url)
                return (str(path), {'url': url, 'dpi': 300, 'sha256': host.hashlib.sha256(data).hexdigest()})
            except host.TaskCancelled:
                raise
            except (OSError, ValueError, RuntimeError):
                if created:
                    path.unlink(missing_ok=True)
                return None

        def prepared_pages():
            from mathbank.pdf_vision_details import render_pdf_detail_views
            detail_bytes_remaining = 80 * 1024 * 1024
            with fitz.open(tmp_pdf_path) as document:
                for local_idx, page_num in enumerate(target_page_indices):
                    check_pdf_cancelled()
                    page = document[page_num]
                    if pdf_strategy == 'layout_aware' and page_num not in page_layout_infos:
                        page_layout_infos[page_num] = host.inspect_pdf_page(page, page_num)
                        if local_idx in furniture_pages:
                            page_layout_infos[page_num].update(needs_visual=False, candidates=[], warnings=[])
                    image_filename = f'pdf_page_{task_id}_{page_num}.png'
                    image_path = str(host.Path(host.TMP_UPLOAD_DIR) / image_filename)
                    page.get_pixmap(dpi=150).save(image_path)
                    image_url = f'/{host.UPLOAD_DIR_REL}/tmp/{image_filename}'
                    page_images.append(image_path)
                    page_urls.append(image_url)
                    temp_assets.append(image_url)
                    host.DOCUMENT_TASKS.update(task_id, page_images=list(page_urls), page_numbers=[number + 1 for number in target_page_indices[:len(page_urls)]], temp_assets=list(temp_assets))
                    if local_idx not in ocr_indices:
                        continue
                    details = {}
                    whole_page_input = None
                    if pdf_strategy == 'layout_aware' and local_idx not in regional_plans and (local_idx not in mineru_pending):
                        if whole_page_ocr_dpi == 300:
                            whole_page_input = prepare_full_ocr_300(page, page_num)
                            if whole_page_input:
                                full_ocr_300.add(page_num + 1)
                            else:
                                full_ocr_300_fallback.append(page_num + 1)
                        if whole_page_input:
                            yield (local_idx, image_path, page_layout_infos.get(page_num), details, whole_page_input)
                            continue
                        try:
                            details = render_pdf_detail_views(page, page_index=page_num, output_dir=host.Path(host.TMP_UPLOAD_DIR), asset_prefix=f'pdf_detail_{task_id}_{page_num}', url_prefix=f'/{host.UPLOAD_DIR_REL}/tmp', register_asset=register_vision_asset, check_cancelled=check_pdf_cancelled, byte_budget=detail_bytes_remaining)
                        except host.TaskCancelled:
                            raise
                        except Exception:
                            details = {'status': 'skipped', 'views': [], 'total_png_bytes': 0, 'notes': ['本页高清辅助视图无法准备，继续使用整页识图。']}
                        detail_results[local_idx] = details
                        detail_bytes_remaining -= details['total_png_bytes']
                    yield (local_idx, image_path, page_layout_infos.get(page_num), details, whole_page_input)

        def report_detail_preparation():
            if whole_page_ocr_dpi == 300:
                diagnostics['pdf_whole_page_ocr'] = {'requested_dpi': 300, 'navigation_dpi': 150, 'prepared_pages': sorted(full_ocr_300), 'used_pages': sorted((page + 1 for page, joint in joint_page_results.items() if joint.get('whole_page_ocr_input'))), 'fallback_pages': list(full_ocr_300_fallback)}
            if not detail_results:
                return
            diagnostics['pdf_detail_views'] = {'prepared_pages': sum((bool(item['views']) for item in detail_results.values())), 'prepared_images': sum((len(item['views']) for item in detail_results.values())), 'separate_detail_requests': 0, 'independent_verification': False, 'pages': [{'page_number': target_page_indices[index] + 1, 'status': item['status'], 'notes': list(item['notes']), 'views': [{key: view[key] for key in ('id', 'page_index', 'bbox', 'actualdpi', 'width', 'height', 'sha256')} for view in item['views']]} for index, item in detail_results.items()]}
        extraction_pages = []
        for local_idx, page_num in enumerate(target_page_indices):
            plan = regional_plans.get(local_idx)
            extraction_pages.append({'page_number': page_num + 1, 'mode': 'furniture_only' if local_idx in furniture_pages else 'mineru_candidate' if local_idx in mineru_pending else 'reused_transcription' if recovery is not None and local_idx in all_ocr_indices and (local_idx not in pages_requiring_ocr) else ('regional' if plan else 'full_vision') if local_idx in pages_requiring_ocr else 'native', 'structure_repaired': inspector_pages.get(page_num, {}).get('native_repair', {}).get('status') == 'repaired', 'native_characters': plan['native_characters'] if plan else 0, 'region_count': len(plan['regions']) if plan else 0, 'image_area_ratio': plan['area_ratio'] if plan else 1 if local_idx in pages_requiring_ocr else 0})
        diagnostics['pdf_extraction'] = {'native_pages': native_page_count, 'repaired_pages': sum((inspector_pages.get(page_num, {}).get('native_repair', {}).get('status') == 'repaired' and (not inspector_pages.get(page_num, {}).get('needs_ocr')) for page_num in target_page_indices)), 'regional_pages': len(regional_plans), 'full_vision_pages': len(pages_requiring_ocr) - len(regional_plans), 'native_characters_reused': sum((plan['native_characters'] for plan in regional_plans.values())), 'pages': extraction_pages}
        host.DOCUMENT_TASKS.update(task_id, diagnostics=diagnostics)
        if native_page_count:
            print(f"[PDF Inspector Flow] 原生直提 {native_page_count} 页，视觉 OCR {len(pages_requiring_ocr)} 页 (Type: {inspector_result.get('pdf_type')})", flush=True)
        if not pages_requiring_ocr:
            for _job in prepared_pages():
                raise AssertionError('原生 PDF 页面不应产生视觉任务。')
            host.DOCUMENT_TASKS.update(task_id, status='ai_splitting', progress=60, log=f'pdf-inspector 已按所选范围可靠提取 {native_page_count} 页原生文本，正在连续拆题...', page_images=list(page_urls), temp_assets=list(temp_assets))
        else:
            if pdf_strategy == 'force_ocr':
                extraction_log = f'按所选全页识图模式，正在识别 {total_target_pages} 页文字与公式...'
            elif regional_plans:
                extraction_log = f'所选 {total_target_pages} 页：原生直提 {native_page_count} 页，局部识别 {len(regional_plans)} 页，整页识别 {len(pages_requiring_ocr) - len(regional_plans)} 页；局部页保留可靠原文，仅发送需要补全的区域...'
            elif native_page_count == 0:
                extraction_log = f'已尝试原生提取，所选 {total_target_pages} 页的文字或公式未通过质量检查，改用逐页视觉识别...'
            else:
                extraction_log = f'所选 {total_target_pages} 页中，{native_page_count} 页采用原生文字，其余 {len(pages_requiring_ocr)} 页因提取质量问题改用视觉识别...'
            host.DOCUMENT_TASKS.update(task_id, status='ocr_extraction', progress=30, log=extraction_log, page_images=list(page_urls), temp_assets=list(temp_assets))

            def ocr_worker(job, check_request_cancelled):
                local_idx, image_path, page_info, details, whole_page_input = job
                ocr_path = whole_page_input[0] if whole_page_input else image_path
                acquired = False
                permit = None
                try:
                    if local_idx in mineru_pending:
                        from mathbank.pdf_page_vision import _prompt_page_info, _validated_page
                        try:
                            check_request_cancelled()
                            alternate = _validated_page(mineru_pending[local_idx], _prompt_page_info(page_info))
                            if alternate['layout']['page_complete']:
                                alternate['layout']['page_complete'] = False
                                alternate.update(visual_calls=0, used_mineru=True)
                                return (local_idx, alternate['markdown'], None, alternate)
                        except ValueError:
                            pass
                    input_bytes = host.Path(ocr_path).stat().st_size + details.get('total_png_bytes', 0)
                    if local_idx in regional_plans:
                        input_bytes = max(input_bytes, 24 * 1024 * 1024)
                    permit = host.PDF_OCR_CAPACITY.page_slot(input_bytes, check_cancelled=check_request_cancelled)
                    permit.__enter__()
                    acquired = True
                    check_request_cancelled()
                    real_page_num = target_page_indices[local_idx] + 1
                    joint = None
                    if local_idx in regional_plans:
                        from mathbank.pdf_region_vision import request_pdf_regions
                        joint = request_pdf_regions(image_path, page_info, regional_plans[local_idx], include_figures=pdf_strategy == 'layout_aware', check_cancelled=check_request_cancelled, report_attempt=report_pdf_attempt, include_transcription_evidence=True)
                        raw_text = joint['markdown']
                    elif pdf_strategy == 'layout_aware':
                        from mathbank.pdf_page_vision import request_pdf_page
                        detail_kwargs = {'detail_views': details['views']} if details.get('views') else {}
                        joint = request_pdf_page(ocr_path, page_info, check_cancelled=check_request_cancelled, report_attempt=report_pdf_attempt, **detail_kwargs, include_transcription_evidence=True)
                        if whole_page_input:
                            joint['whole_page_ocr_input'] = whole_page_input[1]
                        raw_text = joint['markdown']
                    else:
                        raw_text = host.ocr_pdf_page_image(image_path, check_cancelled=check_request_cancelled, report_attempt=report_pdf_attempt, page_index=real_page_num - 1)
                    print(f'[PDF OCR] 第 {real_page_num} 页识别完成 (characters={len(raw_text)}).')
                    return (local_idx, raw_text, None, joint)
                except host.TaskCancelled:
                    raise
                except Exception as ocr_error:
                    return (local_idx, '', str(ocr_error), None)
                finally:
                    if acquired:
                        permit.__exit__(None, None, None)
            pipeline_report = {}
            completed = 0
            page_errors = []
            with closing(iter_pdf_page_requests(prepared_pages(), ocr_worker, check_cancelled=check_pdf_cancelled, max_workers=min(len(pages_requiring_ocr), host.PDF_OCR_CAPACITY.total), diagnostics=pipeline_report)) as completed_requests:
                for future in completed_requests:
                    check_pdf_cancelled()
                    local_idx, text, error, joint = future.result()
                    if error:
                        real_page_num = target_page_indices[local_idx] + 1
                        page_errors.append({'page_number': real_page_num, 'error': error})
                    else:
                        processed_text = host.process_ocr_illustrations(text)
                        processed_text, wrappers, empty = clean_empty_fraction_wrappers(processed_text)
                        if wrappers or empty:
                            diagnostics.setdefault('pdf_fraction_evidence', []).append({'page_number': target_page_indices[local_idx] + 1, 'redundant_wrappers_removed': wrappers, 'unresolved_denominators': empty})
                        real_page_num = target_page_indices[local_idx] + 1
                        if joint is not None:
                            joint_page_results[real_page_num - 1] = joint
                        ocr_results[local_idx] = f'<!-- MATHBANK_PDF_PAGE:{real_page_num} -->\n{processed_text.strip()}'
                    completed += 1
                    progress = 30 + int(completed / len(pages_requiring_ocr) * 40)
                    host.DOCUMENT_TASKS.update(task_id, progress=progress, log=f'视觉转译进度: {completed} / {len(pages_requiring_ocr)} 页已处理...' + (f'（局部识别 {len(regional_plans)} 页）' if regional_plans else '') + (f'；{len(page_errors)} 页未完成，已保留其他页面结果。' if page_errors else ''))
            diagnostics['pdf_page_pipeline'] = pipeline_report
            report_detail_preparation()
            if page_errors:
                diagnostics['pdf_failed_pages'] = sorted(page_errors, key=lambda item: item['page_number'])
                check_pdf_cancelled()
                if not any((text is not None for text in ocr_results)):
                    raise ValueError('全部选中页面识别未完成，未执行拆题: ' + diagnostics['pdf_failed_pages'][0]['error'])
                pages = [{'page_number': page_num + 1, 'markdown': str(ocr_results[index] or ''), 'status': 'completed' if ocr_results[index] is not None else 'failed'} for index, page_num in enumerate(target_page_indices)]
                original_input = (host.DOCUMENT_TASKS.snapshot(task_id) or {}).get('document_input') or {}
                title = str((original_input.get('options') or {}).get('paper_title') or host.os.path.splitext(filename)[0])
                drafts, isolated = complete_boundary_drafts(pages, source_sha256=host.hashlib.sha256(file_bytes).hexdigest(), paper_title=title)
                cards = merge_partial_drafts((recovery or {}).get('cards') or [], drafts)
                state = {'schema': PDF_PARTIAL_SCHEMA, 'task_id': task_id, 'binding': source_binding(original_input), 'source_sha256': host.hashlib.sha256(file_bytes).hexdigest(), 'phase': 'page_retry', 'failed_pages': [item['page_number'] for item in diagnostics['pdf_failed_pages']], 'page_indices': list(target_page_indices), 'page_texts': list(ocr_results), 'whole_page_ocr_dpi': whole_page_ocr_dpi, 'page_text_hashes': [host.hashlib.sha256(text.encode('utf-8')).hexdigest() if text is not None else None for text in ocr_results], 'joint_page_results': host.copy.deepcopy(joint_page_results), 'regional_plans': {index: plan for index, plan in regional_plans.items() if ocr_results[index] is not None}, 'ocr_indices': sorted(all_ocr_indices), 'cards': cards, 'temp_assets': list(dict.fromkeys(temp_assets)), 'quarantined_ranges': isolated}
                diagnostics['pdf_partial_checkpoint'] = checkpoint_summary(state)
                state['diagnostics'] = host.copy.deepcopy(diagnostics)
                host.DOCUMENT_TASKS.update(task_id, pdf_resume_state=state, pdf_source_pages=pages)
                completed_partial = host.DOCUMENT_TASKS.complete(task_id, log=f'已保留 {len(cards)} 道同页完整边界题稿，{len(page_errors)} 页识别未完成；可校对题稿并显式补做失败页。未确认片段已隔离。', partial=True, data=cards, generate_answers=generate_answers, document_type='pdf', page_images=list(page_urls), page_numbers=[number + 1 for number in target_page_indices], temp_assets=list(dict.fromkeys(temp_assets)), diagnostics=diagnostics)
                if not completed_partial:
                    host._delete_task_temp_assets(temp_assets)
                return
        tmp_pdf_path.unlink(missing_ok=True)
        if mineru_source is not None and (not mineru_figures_only):
            used = sorted((index + 1 for index, item in joint_page_results.items() if item.get('used_mineru')))
            diagnostics['pdf_mineru_trial'] = {'bundle_sha256': mineru_source.bundle_sha256, 'candidate_pages': sorted((target_page_indices[index] + 1 for index in mineru_pending)), 'used_pages': used}
        if recovery is not None:
            recovery.update(phase='split_started', failed_pages=[])
            diagnostics.pop('pdf_failed_pages', None)
            diagnostics['pdf_partial_checkpoint'] = checkpoint_summary(recovery)
            host.DOCUMENT_TASKS.update(task_id, pdf_resume_state=recovery, diagnostics=diagnostics)
        regional_results = [joint_page_results[target_page_indices[index]] for index in regional_plans]
        if 'pdf_detail_views' in diagnostics:
            successful_details = [item.get('detail_input', {}) for item in joint_page_results.values() if item.get('detail_input', {}).get('status') == 'included']
            diagnostics['pdf_detail_views']['successful_input_pages'] = len(successful_details)
            diagnostics['pdf_detail_views']['successful_input_images'] = sum((item['detail_count'] for item in successful_details))
            for index, details in detail_results.items():
                joint = joint_page_results.get(target_page_indices[index], {})
                for note in [*details['notes'], *joint.get('detail_input', {}).get('notes', [])]:
                    if joint.get('layout') is not None:
                        joint['layout'].setdefault('notes', []).append(note)
        if regional_results:
            diagnostics['pdf_regional_usage'] = {key: sum((item['usage'][key] for item in regional_results)) for key in ('prompt_tokens', 'completion_tokens', 'total_tokens') if all((key in item.get('usage', {}) for item in regional_results))}
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        if pdf_strategy == 'layout_aware':
            if mineru_api_enabled and (not use_mineru_ocr):
                from mathbank.pdf_figures import describe_figure_slots
                can_locate = any((len(describe_figure_slots(ocr_results[index] or '', page_num)) == 1 for index, page_num in enumerate(target_page_indices)))
                diagnostics['pdf_mineru_api'] = {'status': 'no_eligible_slot'}
                if can_locate:
                    mineru_source = fetch_mineru_source('正在向 MinerU 请求 PDF 配图位置，题文与原答案沿用已完成的转录…')
                    mineru_figures_only = mineru_source is not None

            def report_layout_progress(local_index, message):
                check_pdf_cancelled()
                host.DOCUMENT_TASKS.update(task_id, status='layout_analysis', progress=72 + int(7 * local_index / max(1, total_target_pages)), log=message)
            layout_result = host.enrich_pdf_with_figures(file_bytes, target_page_indices, page_images, page_urls, ocr_results, {target_page_indices[index] for index in all_ocr_indices}, output_dir=host.Path(host.TMP_UPLOAD_DIR), url_prefix=f'/{host.UPLOAD_DIR_REL}/tmp', task_id=task_id, check_cancelled=check_pdf_cancelled, register_asset=register_figure_asset, report_progress=report_layout_progress, report_attempt=report_pdf_attempt, precomputed_layouts={index: item['layout'] for index, item in joint_page_results.items()}, precomputed_page_infos=page_layout_infos, vision_semaphore=host.PDF_OCR_SEMAPHORE, mineru_figure_source=mineru_source if mineru_figures_only or use_mineru_ocr else None)
            if 'pdf_mineru_api' in diagnostics:
                diagnostics['pdf_mineru_api']['used_figures'] = sum((1 for page in layout_result['pages'] for figure in page['figures'] if figure.get('mineru_crop') and figure.get('attached')))
                message = diagnostics['pdf_mineru_api'].get('message')
                if message:
                    layout_result['diagnostics']['notes'].append(message)
            from mathbank.pdf_layout import crop_pdf_figure

            def crop_choice_grid(page, box, figure_id):
                path = crop_pdf_figure(page, box, host.Path(host.TMP_UPLOAD_DIR), f'/{host.UPLOAD_DIR_REL}/tmp', f'pdf_figure_{task_id}_{page.number}_{figure_id}')
                register_figure_asset(path)
                return path
            with fitz.open(stream=file_bytes, filetype='pdf') as source_pdf:
                protect_choice_grids(layout_result, source_pdf, crop=crop_choice_grid, check_cancelled=check_pdf_cancelled)
            ocr_results = layout_result['page_texts']
            diagnostics['pdf_layout'] = layout_result['diagnostics']
            diagnostics['pdf_layout']['joint_visual_calls'] = sum((item.get('visual_calls', 1) for item in joint_page_results.values()))
            diagnostics['pdf_layout']['regional_visual_calls'] = sum((item.get('visual_calls', 1) for item in regional_results))
            diagnostics['pdf_joint_usage'] = {key: sum((item['usage'][key] for item in joint_page_results.values())) for key in ('prompt_tokens', 'completion_tokens', 'total_tokens') if joint_page_results and all((key in item.get('usage', {}) for item in joint_page_results.values()))}
            host.DOCUMENT_TASKS.update(task_id, pdf_layout={'schema': layout_result['schema'], 'pages': layout_result['pages']}, diagnostics=diagnostics)
        source_pages = []
        if sum((len(str(text or '')) for text in ocr_results)) <= 500000:
            for local_idx, page_num in enumerate(target_page_indices):
                page = next((item for item in (layout_result or {}).get('pages', []) if item['page_index'] == page_num), {})
                origin = 'furniture_only' if local_idx in furniture_pages else 'mineru_vision' if joint_page_results.get(page_num, {}).get('used_mineru') else 'regional_vision' if local_idx in regional_plans else 'joint_vision' if page_num in joint_page_results else 'ocr' if local_idx in all_ocr_indices else 'native_repaired' if inspector_pages.get(page_num, {}).get('native_repair', {}).get('status') == 'repaired' else 'native'
                source_pages.append({'page_number': page_num + 1, 'origin': origin, 'markdown': str(ocr_results[local_idx] or ''), 'figures': page.get('figures', [])})
            host.DOCUMENT_TASKS.update(task_id, pdf_source_pages=source_pages)
        full_latex_content = host.merge_pdf_page_texts(ocr_results)
        if not full_latex_content.strip():
            raise ValueError('所选 PDF 页面未能提取出可解析的文字内容。')
        return (full_latex_content, inspector_result.get('_native_source_review_evidence'), {index: item.get('_transcription_witness') for index, item in joint_page_results.items()})

    def register_figure_asset(path):
        temp_assets.append(path)
        if not host.DOCUMENT_TASKS.add_temp_asset(task_id, path):
            raise host.TaskCancelled('PDF 任务已移除。')
        check_pdf_cancelled()
    try:
        check_pdf_cancelled()
        if split_retry is None:
            prepared = prepare_for_splitting()
            if prepared is None:
                return
            full_latex_content, native_evidence, witnesses = prepared
        else:
            temp_assets = list(split_retry['temp_assets'])
            document_input = (host.DOCUMENT_TASKS.snapshot(task_id) or {}).get('document_input') or {}
            if split_retry.get('task_id') != task_id or split_retry.get('binding') != source_binding(document_input) or split_retry.get('source_sha256') != host.hashlib.sha256(file_bytes).hexdigest() or (split_retry.get('asset_hashes') != host._pdf_split_asset_hashes(split_retry['asset_hashes'], check_cancelled=check_pdf_cancelled)):
                raise ValueError('原识图结果或图像已变化，请重新上传 PDF。')
            full_latex_content = split_retry['full_source']
            layout_result = split_retry['layout']
            ocr_results = split_retry['page_texts']
            source_pages = split_retry['source_pages']
            target_page_indices = split_retry['page_indices']
            page_urls = split_retry['page_urls']
            diagnostics = split_retry['diagnostics']
            diagnostics['pdf_split_resumed'] = {'reused_pages': len(target_page_indices), 'previous_calls': (diagnostics.get('pdf_split_resumed') or {}).get('previous_calls', 0) + (diagnostics.get('pdf_splitting') or {}).get('calls', 0)}
            host.DOCUMENT_TASKS.update(task_id, pdf_split_resume_state=None)
        host.DOCUMENT_TASKS.update(task_id, status='ai_splitting', progress=80, log='文本与公式准备就绪！正在调用大模型拆解题目与标注属性...')
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        task = host.DOCUMENT_TASKS.snapshot(task_id) or {}
        options = (task.get('document_input') or {}).get('options') or {}
        paper_title = str(options.get('paper_title') or '').strip()
        if not paper_title:
            paper_title = host.extract_title_from_latex(full_latex_content) or host.os.path.splitext(filename)[0]
        source_content = host.re.sub('<!-- MATHBANK_PDF_PAGE:\\d+ -->', '', full_latex_content) if layout_result is not None else full_latex_content
        locked_source, math_locks = host.lock_visible_math(source_content, task_id.replace('-', '')[:16]) if layout_result is not None else (source_content, {})
        if layout_result is not None:
            diagnostics['math_locks_created'] = len(math_locks)
        retain_split_input(source_content, locked_source)
        if split_retry is not None and split_retry['model_source_sha256'] != host.hashlib.sha256(locked_source.encode('utf-8')).hexdigest():
            raise ValueError('原拆题输入已变化，请重新上传 PDF。')
        source_assets = {}
        for page in (layout_result or {}).get('pages', []):
            for figure in page.get('figures', []):
                url = figure.get('image_path')
                if isinstance(url, str):
                    source_assets[url] = str(host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL))

        def full_split(*, max_attempts, preserve_source_answers):
            nonlocal retry_material
            if host.PDF_CLOUD_ONLY and task.get('document_input'):
                material = {'full_source': full_latex_content, 'layout': layout_result, 'page_texts': ocr_results, 'source_pages': source_pages, 'page_indices': target_page_indices, 'page_urls': page_urls, 'temp_assets': temp_assets}
                if len(host.json.dumps(material, ensure_ascii=False).encode('utf-8')) <= host.PDF_SPLIT_RETRY_MAX_BYTES:
                    try:
                        asset_hashes = host._pdf_split_asset_hashes([*page_urls, *source_assets], check_cancelled=check_pdf_cancelled)
                    except (OSError, ValueError):
                        pass
                    else:
                        retry_material = {**material, 'task_id': task_id, 'binding': source_binding(task['document_input']), 'source_sha256': host.hashlib.sha256(file_bytes).hexdigest(), 'model_source_sha256': host.hashlib.sha256(locked_source.encode('utf-8')).hexdigest(), 'asset_hashes': asset_hashes}
            return host.parse_paper_text_internal(locked_source, False, diagnostics=diagnostics, pdf_retry=True, preserve_source_answers=preserve_source_answers, pdf_max_attempts=max_attempts, check_cancelled=check_pdf_cancelled, report_attempt=report_pdf_split_attempt, **{'model_config': pdf_parse_model} if pdf_parse_model else {})
        pdf_preserved_indices = frozenset()
        if layout_result is not None:
            if split_retry is None:
                from mathbank.pdf_hybrid_request import prepare_pdf_task_plan, request_pdf_hybrid
                from mathbank.pdf_hybrid_plan import pdf_hybrid_plan_diagnostics
                pdf_plan = prepare_pdf_task_plan(source_content, diagnostics, source_pages=source_pages, layout_result=layout_result, task_id=task_id, generation=0, source_document_sha256=host.hashlib.sha256(file_bytes).hexdigest(), native_evidence=native_evidence, witnesses=witnesses, transcript_normalizer=host.process_ocr_illustrations, figure_assets=source_assets)
                diagnostics['pdf_hybrid'] = pdf_hybrid_plan_diagnostics(pdf_plan)
                if pdf_plan['mode'] in {'hybrid', 'whole_metadata'}:
                    parse_model = pdf_parse_model or host.os.getenv('PREFER_PARSE_MODEL') or host.os.getenv('DEEPSEEK_PARSE_MODEL', 'deepseek-flash')
                    hybrid_result = request_pdf_hybrid(pdf_plan, host.get_current_curriculum(), provider=host.resolve_text_provider(parse_model), post=host.post_chat_completion, diagnostics=diagnostics, normalize_fillin=host.normalize_fillin_macro, task_id=task_id, generation=0, check_cancelled=check_pdf_cancelled, full_source_fallback=lambda: full_split(max_attempts=1, preserve_source_answers=True))
                    parsed_questions = hybrid_result.questions
                    pdf_preserved_indices = hybrid_result.preserved_indices
                    diagnostics['pdf_hybrid']['partial'] = hybrid_result.partial
                else:
                    parsed_questions = full_split(max_attempts=2, preserve_source_answers=True)
            else:
                parsed_questions = full_split(max_attempts=1, preserve_source_answers=True)
            host.DOCUMENT_TASKS.check_cancelled(task_id)
            staged = host.copy.deepcopy(parsed_questions) if pdf_preserved_indices else parsed_questions
            diagnostics.update(host.reconcile_visible_math(staged, math_locks, source_content))
            if pdf_preserved_indices:
                for index, candidate in enumerate(staged):
                    if index not in pdf_preserved_indices:
                        parsed_questions[index] = candidate
                    elif candidate.get('source_review'):
                        parsed_questions[index]['source_review'] = candidate['source_review']
            host.finalize_source_answers(parsed_questions, source_content)
            diagnostics['pdf_source_field_protection'] = enforce_source_fields(parsed_questions, source_content, layout_result)
            host.apply_pdf_layout_reviews(parsed_questions, layout_result, diagnostics)
            host.isolate_shared_pdf_figures(parsed_questions, layout_result, output_dir=host.Path(host.TMP_UPLOAD_DIR), url_prefix=f'/{host.UPLOAD_DIR_REL}/tmp', register_asset=register_figure_asset, check_cancelled=check_pdf_cancelled)
        else:
            parsed_questions = full_split(max_attempts=1 if split_retry else 2, preserve_source_answers=False)
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        final_questions = host.post_process_pdf_parsed_questions(parsed_questions, paper_title, task_id, None if layout_result is not None else ocr_results, preserved_indices=pdf_preserved_indices)
        for question in final_questions:
            for field in ('content', 'answer_markdown'):
                text = question.get(field)
                if not text:
                    continue
                question[field], _, unresolved = clean_empty_fraction_wrappers(text)
                if unresolved:
                    review = question.setdefault('source_review', {})
                    review['required'] = True
                    hint = '公式存在无法从已有内容恢复的空分母，请对照原页核对。'
                    if hint not in review.setdefault('reasons', []):
                        review['reasons'].append(hint)
        if layout_result is not None:
            from mathbank.pdf_symbol_risks import annotate_pdf_symbol_risks
            annotate_pdf_symbol_risks(final_questions, diagnostics)
            host.refresh_pdf_review_items(final_questions, layout_result, diagnostics)
            if pdf_verify_suspicions and diagnostics.get('source_review_count'):
                preview = {}
                if host.PDF_CLOUD_ONLY and recovery is None and final_questions:
                    for index, question in enumerate(final_questions):
                        question['pdf_review_card_id'] = f'{task_id}-{index}'
                    preview = {'pdf_review_preview': True, 'data': host.copy.deepcopy(final_questions)}
                review_updated = host.DOCUMENT_TASKS.update(task_id, status='source_verification', progress=90, **preview, log='正在对照原页核验疑点，发现明确差异后将尝试修正并复核...', diagnostics=host.copy.deepcopy(diagnostics))
                review_preview_published = bool(preview and review_updated)
                acquired = False
                try:
                    from mathbank.pdf_source_verify import verify_pdf_source_suspicions
                    while not acquired:
                        host.DOCUMENT_TASKS.check_cancelled(task_id)
                        acquired = host.PDF_OCR_SEMAPHORE.acquire(timeout=0.25)
                    diagnostics['pdf_source_verification'] = verify_pdf_source_suspicions(final_questions, diagnostics, page_urls, [number + 1 for number in target_page_indices], source_pages=source_pages, candidate_image_paths=list(temp_assets), progress=lambda message: host.DOCUMENT_TASKS.update(task_id, log=message), check_cancelled=lambda: host.DOCUMENT_TASKS.check_cancelled(task_id))
                except host.TaskCancelled:
                    raise
                except Exception as exc:
                    diagnostics['pdf_source_verification'] = {'status': 'failed', 'pending': diagnostics.get('source_review_count', 0), 'notes': [f'原页核验未完成（{type(exc).__name__}），已保留拆题结果和原核对提示。']}
                finally:
                    if acquired:
                        host.PDF_OCR_SEMAPHORE.release()
            else:
                diagnostics['pdf_source_verification'] = {'status': 'no_candidates' if pdf_verify_suspicions else 'disabled', 'calls': 0, 'checked': 0, 'confirmed': 0, 'pending': diagnostics.get('source_review_count', 0), 'skipped': 0, 'usage': {}}
        if layout_result is not None and diagnostics.get('pdf_source_verification', {}).get('checked'):
            enforced = enforce_source_fields(final_questions, source_content, layout_result)
            if any(enforced.values()):
                diagnostics['pdf_source_fields_reapplied'] = enforced
        host.make_source_review_advisory(final_questions, diagnostics)
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        if recovery is not None:
            final_questions, uncertain = merge_recovered_questions(recovery.get('cards') or [], final_questions, full_latex_content, source_sha256=host.hashlib.sha256(file_bytes).hexdigest())
            recovery.update(cards=host.copy.deepcopy(final_questions), phase='complete', failed_pages=[], quarantined_ranges=uncertain)
            diagnostics['pdf_partial_checkpoint'] = checkpoint_summary(recovery)
            host.DOCUMENT_TASKS.update(task_id, pdf_resume_state=recovery)
        rejected_count = diagnostics.get('pdf_question_validation', {}).get('rejected_count', 0)
        partial = bool(diagnostics.get('pdf_hybrid', {}).get('partial') or rejected_count)
        if recovery is not None and recovery.get('quarantined_ranges'):
            partial = True
        completion_log = f'PDF 已保留 {len(final_questions)} 道完整题目；部分疑点题组仍需校对，未处理范围已保留，可展开原文与未匹配题段核对。' if partial else '拆分完成，可选择题目导入；原文和配图说明可按需展开查看。'
        if rejected_count:
            completion_log = f'PDF 已保留 {len(final_questions)} 道可用题目；模型返回的 {rejected_count} 项因题干或答案格式无效未接收，请对照原 PDF 页面核对是否漏题。'
        final_assets = {} if review_preview_published else {'temp_assets': list(temp_assets)}
        completed = host.DOCUMENT_TASKS.complete(task_id, log=completion_log, partial=partial, data=final_questions, pdf_review_preview=False, generate_answers=generate_answers, page_images=list(page_urls), page_numbers=[number + 1 for number in target_page_indices], document_type='pdf', diagnostics=diagnostics, **final_assets)
        if not completed and (not review_preview_published):
            host._delete_task_temp_assets(temp_assets)
    except host.TaskCancelled:
        if not review_preview_published:
            host._delete_task_temp_assets(temp_assets)
    except Exception as ex:
        retry_state = None
        if retry_material is not None and isinstance(ex, PDFVisionRequestError) and isinstance(ex.__cause__, ValueError) and getattr(ex.__cause__, 'retryable', False) and ex.attempts and (ex.attempts[-1].get('stage') == 'paper_split'):
            retry_state = {**retry_material, 'diagnostics': host.copy.deepcopy(diagnostics)}
        evidence = source_pages
        if evidence is None:
            evidence = [{'page_number': page_num + 1, 'markdown': str(ocr_results[index] or ''), 'status': 'completed' if ocr_results[index] else 'failed'} for index, page_num in enumerate(target_page_indices) if index < len(ocr_results)]
            evidence = evidence if sum((len(item['markdown']) for item in evidence)) <= 500000 else None
        host.DOCUMENT_TASKS.fail(task_id, f'PDF 智能拆解解析失败: {str(ex)}', document_type='pdf', pdf_split_resume_state=retry_state, diagnostics=host.copy.deepcopy(diagnostics), pdf_source_pages=evidence, page_images=list(page_urls), page_numbers=[number + 1 for number in target_page_indices[:len(page_urls)]], **{} if review_preview_published else {'temp_assets': list(temp_assets)})
    finally:
        tmp_pdf_path.unlink(missing_ok=True)


def run_docx_parsing_task(host, task_id: str, file_bytes: bytes, filename: str, generate_answers: bool=False, docx_verify_suspicions: bool=True, resume_state: dict | None=None):
    temp_assets = []
    diagnostics = {}
    try:
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        host.DOCUMENT_TASKS.update(task_id, status='extracting_docx', progress=25, log='已接收 Word 试卷，正在安全提取 OMML 公式、文字与配图...', document_type='docx', temp_assets=[])
        docx_res = host.extract_docx_markdown(file_bytes, output_dir=host.TMP_UPLOAD_DIR, url_prefix=f'/{host.UPLOAD_DIR_REL}/tmp', asset_prefix=f'word_{task_id}', include_source_asset_evidence=True, include_source_review_evidence=True)
        temp_assets = docx_res.get('image_paths', [])
        if not docx_res.get('success') or not docx_res.get('markdown'):
            raise ValueError(docx_res.get('error') or '未能从 Word 文档中提取出有效试题内容！')
        full_markdown_content = docx_res['markdown']
        img_count = docx_res.get('image_count', 0)
        diagnostics = docx_res.get('diagnostics', {})
        extraction_diagnostics = host.copy.deepcopy(diagnostics)
        extraction_review_evidence = docx_res.get('_source_review_evidence')
        source_document_sha256 = host.hashlib.sha256(file_bytes).hexdigest()
        diagnostics['word_extraction_warnings'] = list(diagnostics.get('warnings', []))
        converted_count = diagnostics.get('omml_converted', 0) + diagnostics.get('mtef_converted', 0)
        review_count = diagnostics.get('review_required', 0)
        extraction_log = f'Word 提取完成：{converted_count} 个公式已转换，{img_count} 张图片已保留' + ((f'，{review_count} 处提取疑点将在拆题后自动核验。' if docx_verify_suspicions else f'，{review_count} 处提取疑点，自动核验已关闭。') if review_count else '。')
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        host.DOCUMENT_TASKS.update(task_id, status='ai_splitting', progress=70, log=extraction_log + ' 正在调用教研模型拆题...', document_type='docx', diagnostics=diagnostics, temp_assets=list(temp_assets))
        task_options = (host.DOCUMENT_TASKS.snapshot(task_id) or {}).get('document_input', {}).get('options', {})
        paper_title = task_options.get('paper_title') or host.os.path.splitext(filename)[0]
        auto_title = host.extract_title_from_latex(full_markdown_content)
        if auto_title and (not task_options.get('paper_title')):
            paper_title = auto_title
        locked_markdown_content, math_locks = host.lock_visible_math(full_markdown_content, task_id.replace('-', '')[:16])
        diagnostics['math_locks_created'] = len(math_locks)
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        from mathbank.word_hybrid_plan import build_word_hybrid_plan, word_hybrid_plan_diagnostics
        from mathbank.word_hybrid_request import request_word_hybrid
        hybrid_plan = None
        preserved_indices = frozenset()
        if docx_res.get('_source_review_evidence') is not None:
            hybrid_plan = build_word_hybrid_plan(full_markdown_content, diagnostics, task_id=task_id, generation=0, source_document_sha256=host.hashlib.sha256(file_bytes).hexdigest(), min_metadata_source_fraction=0.5, asset_evidence=docx_res.get('_source_asset_evidence'), source_review_evidence=docx_res.get('_source_review_evidence'))
            diagnostics['word_hybrid'] = word_hybrid_plan_diagnostics(hybrid_plan)
        source_plan = None
        try:
            source_plan = host.prepare_word_source_metadata(full_markdown_content, diagnostics, asset_evidence=docx_res.get('_source_asset_evidence'))
            if hybrid_plan is not None:
                if hybrid_plan['mode'] == 'whole_metadata':
                    source_plan = hybrid_plan['_whole_source_metadata_plan']
                elif source_plan['eligible']:
                    source_plan['eligible'] = False
                    source_plan['fallback_reasons'] = hybrid_plan['global_reasons'] or ['native_scope_not_whole_reliable']
            diagnostics['word_source_metadata'] = host.source_metadata_diagnostics(source_plan)
        except Exception as exc:
            diagnostics['word_source_metadata'] = {'status': 'fallback', 'eligible': False, 'calls': 0, 'error_type': type(exc).__name__}
        parsed_questions = None
        if resume_state:
            if resume_state.get('source_sha256') != source_document_sha256:
                raise ValueError('Word 原文件已变化，不能复用旧拆题结果。')
            if resume_state.get('source_markdown') != full_markdown_content:
                raise ValueError('Word 提取内容已变化，不能复用旧拆题结果。')
            parsed_questions = host.copy.deepcopy(resume_state.get('split_questions'))
            preserved_indices = frozenset(resume_state.get('preserved_indices', []))
        if parsed_questions is None and hybrid_plan is not None and (hybrid_plan['mode'] == 'hybrid'):
            parse_model = host.os.getenv('PREFER_PARSE_MODEL') or host.os.getenv('DEEPSEEK_PARSE_MODEL', 'deepseek-flash')
            result = request_word_hybrid(hybrid_plan, host.get_current_curriculum(), provider=host.resolve_text_provider(parse_model), post=host.post_chat_completion, diagnostics=diagnostics, normalize_fillin=host.normalize_fillin_macro, task_id=task_id, generation=0, check_cancelled=lambda: host.DOCUMENT_TASKS.check_cancelled(task_id), full_source_fallback=lambda: host.parse_paper_text_internal(locked_markdown_content, False, diagnostics=diagnostics, preserve_source_answers=True, connection_retry=False, check_cancelled=lambda: host.DOCUMENT_TASKS.check_cancelled(task_id)))
            parsed_questions = result.questions
            preserved_indices = result.preserved_indices
            diagnostics['word_hybrid']['partial'] = result.partial
        if parsed_questions is None and source_plan is not None and source_plan['eligible']:
            parse_model = host.os.getenv('PREFER_PARSE_MODEL') or host.os.getenv('DEEPSEEK_PARSE_MODEL', 'deepseek-flash')
            try:
                parsed_questions = host.request_word_source_metadata(source_plan, host.get_current_curriculum(), provider=host.resolve_text_provider(parse_model), post=host.post_chat_completion, diagnostics=diagnostics, normalize_fillin=host.normalize_fillin_macro, check_cancelled=lambda: host.DOCUMENT_TASKS.check_cancelled(task_id))
            except host.TaskCancelled:
                raise
            except host.SourceMetadataNoFallbackError:
                raise
            except Exception as exc:
                diagnostics['word_source_metadata'].update(status='fallback', error_type=type(exc).__name__)
        if parsed_questions is None:
            host.DOCUMENT_TASKS.check_cancelled(task_id)
            fallback_kwargs = {'connection_retry': False, 'check_cancelled': lambda: host.DOCUMENT_TASKS.check_cancelled(task_id)}
            parsed_questions = host.parse_paper_text_internal(locked_markdown_content, False, diagnostics=diagnostics, preserve_source_answers=True, **fallback_kwargs)
        word_source_cache = {'source_markdown': full_markdown_content, 'split_questions': parsed_questions, 'source_sha256': host.hashlib.sha256(file_bytes).hexdigest(), 'preserved_indices': sorted(preserved_indices)}
        host.DOCUMENT_TASKS.update(task_id, docx_resume_state=host.copy.deepcopy(word_source_cache))
        if len(host.json.dumps(word_source_cache, ensure_ascii=False)) <= 500000:
            host.DOCUMENT_TASKS.update(task_id, docx_source_cache=host.copy.deepcopy(word_source_cache))
        staged = host.copy.deepcopy(parsed_questions) if preserved_indices else parsed_questions
        lock_report = host.reconcile_visible_math(staged, math_locks, full_markdown_content)
        if preserved_indices:
            for index, candidate in enumerate(staged):
                if index not in preserved_indices:
                    parsed_questions[index] = candidate
                    continue
                original = parsed_questions[index]
                changed = any((original.get(field) != candidate.get(field) for field in ('content', 'answer_markdown')))
                if candidate.get('source_review'):
                    original['source_review'] = candidate['source_review']
                if changed:
                    review = original.setdefault('source_review', {})
                    review['required'] = True
                    review.setdefault('reasons', []).append('全卷来源比对未唯一对应，已保留局部认证原文，请对照原卷核对。')
        previous_warnings = list(diagnostics.get('warnings', []))
        diagnostics.update(lock_report)
        diagnostics['warnings'] = previous_warnings + lock_report.get('warnings', [])
        host.finalize_source_answers(parsed_questions, full_markdown_content)
        diagnostics['source_review_count'] = sum((bool(q.get('source_review', {}).get('required')) for q in parsed_questions))
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        if preserved_indices:
            final_questions = host.post_process_pdf_parsed_questions(parsed_questions, paper_title, task_id, [full_markdown_content], preserved_indices=preserved_indices)
        elif diagnostics['word_source_metadata'].get('status') == 'used':
            final_questions = host.post_process_pdf_parsed_questions(parsed_questions, paper_title, task_id, [full_markdown_content], source_body_preserved=True)
        else:
            final_questions = host.post_process_pdf_parsed_questions(parsed_questions, paper_title, task_id, [full_markdown_content])
        host.prepare_word_extraction_reviews(final_questions, diagnostics, full_markdown_content, extraction_diagnostics=extraction_diagnostics, source_review_evidence=extraction_review_evidence, source_document_sha256=source_document_sha256)
        if docx_verify_suspicions and diagnostics.get('source_review_count'):

            def check_word_cancelled():
                host.DOCUMENT_TASKS.check_cancelled(task_id)

            def register_word_page(path):
                temp_assets.append(path)
                host.DOCUMENT_TASKS.update(task_id, temp_assets=list(temp_assets))
            host.DOCUMENT_TASKS.update(task_id, status='source_verification', progress=90, log='正在将原 Word 渲染成页面，仅对剩余疑点进行原文核验...', diagnostics=diagnostics)
            acquired = False
            try:
                from mathbank.docx_source_evidence import prepare_docx_source_evidence
                from mathbank.docx_source_verify import verify_docx_source_suspicions
                evidence = prepare_docx_source_evidence(file_bytes, output_dir=host.Path(host.TMP_UPLOAD_DIR), url_prefix=f'/{host.UPLOAD_DIR_REL}/tmp', task_id=task_id, register_asset=register_word_page, check_cancelled=check_word_cancelled)
                host.DOCUMENT_TASKS.update(task_id, docx_source_evidence=evidence)
                while not acquired:
                    check_word_cancelled()
                    acquired = host.PDF_OCR_SEMAPHORE.acquire(timeout=0.25)
                diagnostics['docx_source_verification'] = verify_docx_source_suspicions(final_questions, diagnostics, full_markdown_content, evidence, candidate_image_paths=list(temp_assets), progress=lambda message: host.DOCUMENT_TASKS.update(task_id, log=message), check_cancelled=check_word_cancelled)
            except host.TaskCancelled:
                raise
            except Exception as exc:
                pending = sum((bool(q.get('source_review', {}).get('required')) for q in final_questions))
                diagnostics['source_review_count'] = pending
                diagnostics['docx_source_verification'] = {'status': 'failed', 'pending': pending, 'notes': [f'原文核验未完成（{type(exc).__name__}），已保留拆题结果和原核对提示。']}
            finally:
                if acquired:
                    host.PDF_OCR_SEMAPHORE.release()
        else:
            diagnostics['docx_source_verification'] = {'status': 'no_candidates' if docx_verify_suspicions else 'disabled', 'calls': 0, 'checked': 0, 'confirmed': 0, 'pending': diagnostics.get('source_review_count', 0), 'usage': {}}
        host.finalize_word_extraction_reviews(final_questions, diagnostics, full_markdown_content, extraction_diagnostics=extraction_diagnostics, source_review_evidence=extraction_review_evidence, source_document_sha256=source_document_sha256)
        host.separate_formula_notices(final_questions)
        host.make_source_review_advisory(final_questions, diagnostics)
        diagnostics['import_classification'] = host.summarize_import_classifications(final_questions)
        host.DOCUMENT_TASKS.check_cancelled(task_id)
        partial = bool(diagnostics.get('word_hybrid', {}).get('partial'))
        completion_log = f'Word 已保留 {len(final_questions)} 道完整题目；部分疑点题组仍需校对，未处理范围已保留，可展开原文与未匹配题段核对。' if partial else 'Word 拆分完成，可选择题目导入；原文说明可按需展开查看。'
        completed = host.DOCUMENT_TASKS.complete(task_id, log=completion_log, partial=partial, data=final_questions, generate_answers=generate_answers, document_type='docx', diagnostics=diagnostics, temp_assets=list(temp_assets))
        if not completed:
            host._delete_task_temp_assets(temp_assets)
    except host.TaskCancelled:
        host._delete_task_temp_assets(temp_assets)
    except Exception as ex:
        host._delete_task_temp_assets(temp_assets)
        host.DOCUMENT_TASKS.fail(task_id, f'Word 试卷拆解失败: {str(ex)}', document_type='docx', diagnostics=diagnostics)


def ai_parse_paper(host, latex_content, paper_title, image_mapping_json, generate_answers, source_format):
    if source_format not in ('tex', 'markdown'):
        return host.JSONResponse(content={'status': 'error', 'message': '源码格式仅支持 tex 或 markdown。'}, status_code=400)
    generate_answers_bool = generate_answers.lower() in ('true', '1', 'yes')
    parse_model = host.os.getenv('PREFER_PARSE_MODEL') or host.os.getenv('DEEPSEEK_PARSE_MODEL', 'deepseek-flash')
    provider = host.resolve_text_provider(parse_model)
    api_key = provider.api_key
    api_base = provider.api_base
    model_name = provider.model_name
    provider_name = provider.provider_label
    if not api_key:
        return host.JSONResponse(content={'status': 'error', 'message': f'未配置对应的 API Key ({provider.credential_label})，无法智能拆解试卷！请在工作台右上角设置面板进行配置。'}, status_code=400)
    try:
        image_mapping = host.json.loads(image_mapping_json)
        if not isinstance(image_mapping, dict):
            image_mapping = {}
    except Exception:
        image_mapping = {}
    try:
        tex_result = host.prepare_markdown_source(latex_content) if source_format == 'markdown' else host.prepare_tex_source(latex_content)
        tex_diagnostics = tex_result['diagnostics']
        model_source, math_locks = host.lock_visible_math(tex_result['model_source'], ('MD_' if source_format == 'markdown' else 'TEX_') + host.uuid.uuid4().hex[:16], literal_ranges=host.markdown_literal_ranges(tex_result['model_source']) if source_format == 'markdown' else ())
        tex_diagnostics['math_locks_created'] = len(math_locks)
        if not paper_title.strip() and tex_result['title']:
            paper_title = tex_result['title']
        curriculum = host.copy.deepcopy(host.get_current_curriculum())
        knowledge_catalog = host.load_ai_knowledge_catalog()
        system_instructions = host.build_import_parse_system_prompt(curriculum, source_format, knowledge_catalog)
        max_output_tokens = 65536
        data = {'model': model_name, 'messages': [{'role': 'system', 'content': system_instructions}, {'role': 'user', 'content': model_source}], 'response_format': {'type': 'json_object'}, 'temperature': 0.2, 'max_tokens': max_output_tokens}
        data = host.apply_model_thinking_policy(data, provider=provider, task='parse')
        from mathbank import call_ledger
        request_kwargs = {
            "timeout": host.PAPER_SPLIT_TIMEOUT_SECONDS,
            "provider_name": provider_name,
        }
        task_idempotency_key = call_ledger.task_key(
            "source_import_parse", source_format, model_source
        )
        if task_idempotency_key:
            request_kwargs["idempotency_key"] = task_idempotency_key
        response = host.post_chat_completion(provider, data, **request_kwargs)
        parsed_questions = host.parse_paper_completion(response.json(), diagnostics=tex_diagnostics)
        host.validate_import_knowledge(parsed_questions, curriculum, diagnostics=tex_diagnostics)
        lock_report = host.reconcile_visible_math(parsed_questions, math_locks, tex_result['model_source'], tex_comments=source_format != 'markdown')
        previous_warnings = list(tex_diagnostics.get('warnings', []))
        tex_diagnostics.update(lock_report)
        tex_diagnostics['warnings'] = previous_warnings + lock_report.get('warnings', [])
        host.finalize_source_answers(parsed_questions, tex_result['model_source'])
        tex_diagnostics['source_review_count'] = sum((bool(q.get('source_review', {}).get('required')) for q in parsed_questions))
        tex_diagnostics['question_count_actual'] = len(parsed_questions)
        estimated_count = tex_diagnostics.get('question_count_estimate', 0)
        if estimated_count and estimated_count != len(parsed_questions):
            tex_diagnostics.setdefault('warnings', []).append(f'源码约识别到 {estimated_count} 道题，但模型返回 {len(parsed_questions)} 道，请重点核对是否漏题或误拆。')
        for graphic_ref in tex_diagnostics.get('referenced_graphics', []):
            graphic_ref = str(graphic_ref)
            candidates = []
            for question in parsed_questions:
                content_graphics = host.markdown_image_references(question.get('content', '') + '\n' + question.get('answer_markdown', '')) if source_format == 'markdown' else host.re.findall('\\\\includegraphics(?:\\s*\\[[^\\]]*\\])?\\s*\\{([^}]+)\\}', question.get('content', ''))
                question_refs = content_graphics + [str(value) for value in question.get('referenced_images', [])]
                if any((host.tex_asset_references_match(graphic_ref, value) for value in question_refs)):
                    candidates.append(question)
            if len(candidates) == 1 and (not any((host.tex_asset_references_match(graphic_ref, existing) for existing in candidates[0]['referenced_images']))):
                candidates[0]['referenced_images'].append(graphic_ref)
            elif not candidates:
                tex_diagnostics.setdefault('unassigned_source_images', []).append(graphic_ref)
        for q in parsed_questions:
            extracted_source = q.get('source')
            content_str = q.get('content', '')
            prefix_match = host.re.match('^(\\s*(?:\\d+[\\.、\\s]*)?)([\\(（])([^\\(（\\)）\\s]{4,})([\\)）])', content_str)
            if prefix_match:
                if not extracted_source:
                    extracted_source = prefix_match.group(3).strip()
                to_remove = prefix_match.group(1) + prefix_match.group(2) + prefix_match.group(3) + prefix_match.group(4)
                content_str = content_str.replace(to_remove, '', 1).strip()
                content_str = host.re.sub('^[\\s、\\.．]+', '', content_str)
                q['content'] = content_str
            q['source'] = (extracted_source or paper_title).strip()
            for field in ['content', 'answer_markdown']:
                if field in q and isinstance(q[field], str):
                    text = q[field]
                    if source_format == 'tex':
                        text = host.re.sub('\\\\n(?![a-zA-Z])', '\n', text)
                    q[field] = text
            if source_format == 'markdown':
                host.map_markdown_question_images(q, image_mapping, tex_diagnostics)
                host.prepare_markdown_question_for_storage(q, tex_diagnostics)
                continue
            mapped_images = []
            ref_imgs = q.get('referenced_images', [])
            for ref_name in ref_imgs:
                ref_name = str(ref_name)
                found_path = None
                for orig_name, serv_path in image_mapping.items():
                    if host.tex_asset_references_match(ref_name, orig_name):
                        found_path = serv_path
                        break
                if found_path:
                    if found_path not in mapped_images:
                        mapped_images.append(found_path)
                    include_pattern = host.re.compile('\\\\includegraphics(?:\\s*\\[[^\\]]*\\])?\\s*\\{\\s*([^}]+?)\\s*\\}')
                    q['content'] = include_pattern.sub(lambda match: f'![插图]({found_path})' if host.tex_asset_references_match(ref_name, match.group(1)) else match.group(0), q['content'])
                else:
                    tex_diagnostics.setdefault('unmapped_images', []).append(str(ref_name))
            q['image_paths'] = mapped_images
            for img_path in mapped_images:
                if img_path not in q['content']:
                    q['content'] += f'\n\n![插图]({img_path})\n\n'
        unmapped_images = sorted(set(tex_diagnostics.get('unmapped_images', [])))
        unassigned_images = sorted(set(tex_diagnostics.get('unassigned_source_images', [])))
        tex_diagnostics['unmapped_images'] = unmapped_images
        tex_diagnostics['unassigned_source_images'] = unassigned_images
        if unmapped_images:
            tex_diagnostics.setdefault('warnings', []).append(f"以下 {('Markdown' if source_format == 'markdown' else 'TeX')} 配图未找到同名上传文件：" + '、'.join(unmapped_images[:8]))
        if unassigned_images:
            tex_diagnostics.setdefault('warnings', []).append('以下配图未能确定所属题目：' + '、'.join(unassigned_images[:8]))
        for question in parsed_questions:
            host.annotate_ai_knowledge_points(question, knowledge_catalog)
        host.separate_formula_notices(parsed_questions)
        host.make_source_review_advisory(parsed_questions, tex_diagnostics)
        return {'status': 'success', 'questions': parsed_questions, 'tex_diagnostics': tex_diagnostics, 'source_format': source_format}
    except Exception as e:
        return host.JSONResponse(content={'status': 'error', 'message': f'试卷解析失败: {str(e)}', 'tex_diagnostics': locals().get('tex_diagnostics', {})}, status_code=500)


# （裸名解析由 main 包装器同步补丁面到本模块字典，见 main.py 兼容层。）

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


# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def _document_project_service(host):
    if host.PDF_CLOUD_ONLY or host.DOCUMENT_PROJECTS is None:
        return None
    return host.DocumentProjectService(host.DOCUMENT_PROJECTS, host.DOCUMENT_TASKS, source_reader=lambda task_id, task: host._read_document_source(task_id, task), asset_resolver=lambda url: host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False))


def _sync_document_project(host, task_id, snapshot):
    service = host._document_project_service()
    if service:
        service.sync(task_id, snapshot)


def _document_request_id(host, value):
    value = str(value or '').strip()
    if value and (not host.re.fullmatch('[A-Za-z0-9_-]{8,100}', value)):
        raise host.HTTPException(status_code=400, detail='文档请求标识格式无效。')
    return value


def _document_curriculum_sha256(host):
    return host.hashlib.sha256(host.json.dumps(host.get_current_curriculum(), ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def _register_document_input(host, task_id, content, document_type, filename, **options):
    from mathbank.tiered_storage import get_storage
    storage = get_storage()
    if storage:
        storage.save_received(content, filename, document_type)
    persistent = host.DOCUMENT_TASK_STORE is not None and (not (host.PDF_CLOUD_ONLY and document_type == 'pdf'))
    source = host.DOCUMENT_TASK_STORE.source(task_id, content) if persistent else {'sha256': host.hashlib.sha256(content).hexdigest(), 'bytes': len(content)}
    if not persistent:
        host.DOCUMENT_TASK_INPUTS[task_id] = content
    return {**source, 'document_type': document_type, 'filename': filename, 'options': options, 'curriculum_sha256': host._document_curriculum_sha256()}


def _document_status(host, task_id, task):
    result = {key: value for key, value in task.items() if key not in {'pdf_resume_state', 'pdf_split_resume_state', 'docx_resume_state', 'document_input', 'retained_at'}}
    result['task_id'] = task_id
    project_id = task.get('project_id')
    if project_id and host.DOCUMENT_PROJECTS and (not host.PDF_CLOUD_ONLY):
        try:
            metadata = host.DOCUMENT_PROJECTS.get(project_id)
            result.update(project_id=project_id, project_revision=metadata['revision'], expires_at=metadata['expires_at'], retention_days=7)
            revision_receipt = host._document_project_service().validated_initial_revision_receipt(project_id)
            if revision_receipt is not None:
                result['project_revision_receipt'] = revision_receipt
            if result.get('data'):
                result['data'] = host._document_project_service().question_ids(project_id, result['data'])
        except host.DocumentProjectError:
            result['project_warning'] = '本地工程暂不可用，已有任务结果仍保留。'
    source_matches = (task.get('diagnostics') or {}).get('source_matches', [])
    occurrences = {}
    for index, question in enumerate(result.get('data') or []):
        scopes = sorted(((str(row.get('field', '')), row['source_start'], row['source_end']) for row in source_matches if row.get('question_index') == index and type(row.get('source_start')) is int and (type(row.get('source_end')) is int)))
        identity = host.json.dumps(scopes or [question.get('content', ''), question.get('answer_markdown', '')], ensure_ascii=False)
        digest = host.hashlib.sha256(identity.encode()).hexdigest()
        occurrence = occurrences.get(digest, 0)
        occurrences[digest] = occurrence + 1
        question['import_item_id'] = question.get('project_card_id') or f'{task_id}:{digest}:{occurrence}'
    result['source_available'] = bool(task.get('document_input')) and (host.DOCUMENT_TASK_STORE.has_source(task_id) if host.DOCUMENT_TASK_STORE and (not (host.PDF_CLOUD_ONLY and task.get('document_type') == 'pdf')) else task_id in host.DOCUMENT_TASK_INPUTS)
    pdf_partial_resume = host._can_resume_cloud_pdf_partial(task_id, task)
    pdf_split_resume = host._can_retry_pdf_split(task_id, task)
    result['can_resume'] = result['source_available'] and (pdf_partial_resume or pdf_split_resume or (task.get('status') in {'error', 'interrupted'} and (not (host.PDF_CLOUD_ONLY and task.get('document_type') == 'pdf'))))
    if result['can_resume'] and pdf_split_resume:
        result['resume_action'] = 'retry_split'
    if result['can_resume']:
        result['recovery_message'] = '已保留文档及成功阶段，可继续处理；不会重新识别已完成页面。'
    from mathbank import call_ledger
    if call_ledger.has_task(task_id):
        ledger_summary = call_ledger.summary(task_id, recent=0)
        result['ledger_summary'] = ledger_summary
        diagnostics = result.get('diagnostics')
        if isinstance(diagnostics, dict):
            diagnostics = host.copy.deepcopy(diagnostics)
            diagnostics['ledger_summary'] = ledger_summary
            result['diagnostics'] = diagnostics
    return result


def _manual_crop_pdf_impl(host, payload, project_id=None):
    try:
        import math
        if not isinstance(payload, dict):
            raise ValueError('裁剪参数格式不正确。')
        try:
            task_id = str(host.uuid.UUID(str(payload.get('task_id', ''))))
        except (ValueError, AttributeError) as exc:
            raise ValueError('任务 ID 格式不正确。') from exc
        task = host.DOCUMENT_TASKS.snapshot(task_id)
        if project_id:
            metadata = host.DOCUMENT_PROJECTS.get(project_id)
            task = host.DOCUMENT_PROJECTS.load_task(project_id)
            task_id = metadata.get('task_id') or project_id
            task = {**task, 'document_type': 'pdf'}
        if not task or task.get('document_type') != 'pdf':
            return host.JSONResponse(content={'status': 'error', 'message': '未找到对应的 PDF 任务！'}, status_code=404)
        if not project_id and task.get('status') in {'cancelled', 'error'}:
            raise ValueError('已取消或失败的 PDF 任务不能再裁剪。')
        page_index = int(payload.get('page_index', 0))
        selected_numbers = task.get('page_numbers')
        if page_index < 0 or (isinstance(selected_numbers, list) and page_index + 1 not in selected_numbers) or (selected_numbers is None and page_index >= host.MAX_PDF_TASK_PAGES):
            raise ValueError('页码越界。')
        ymin = float(payload.get('ymin', 0))
        xmin = float(payload.get('xmin', 0))
        ymax = float(payload.get('ymax', 0))
        xmax = float(payload.get('xmax', 0))
        coordinates = (ymin, xmin, ymax, xmax)
        if not all((math.isfinite(value) for value in coordinates)):
            raise ValueError('裁剪坐标必须是有限数值。')
        if not (0 <= ymin < ymax <= 100 and 0 <= xmin < xmax <= 100):
            raise ValueError('裁剪坐标必须位于 0–100，且框选区域不能为空。')
        img_filename = f'pdf_page_{task_id}_{page_index}.png'
        img_filepath = host.Path(host.TMP_UPLOAD_DIR) / img_filename
        if project_id and isinstance(selected_numbers, list) and (page_index + 1 in selected_numbers):
            page_images = task.get('page_images') or []
            local_index = selected_numbers.index(page_index + 1)
            if local_index < len(page_images):
                img_filepath = host.resolve_upload_asset(page_images[local_index], uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False)
        if project_id and (not img_filepath.is_file()):
            import pymupdf as fitz
            with fitz.open(stream=host.DOCUMENT_PROJECTS.load_source(project_id), filetype='pdf') as document:
                if page_index >= len(document):
                    raise ValueError('页码越界。')
                pixmap = document[page_index].get_pixmap(matrix=fitz.Matrix(2, 2))
                img_filepath = host.Path(host.TMP_UPLOAD_DIR) / img_filename
                pixmap.save(str(img_filepath))
                host.DOCUMENT_PROJECTS.register_assets(project_id, [f'/{host.UPLOAD_DIR_REL}/tmp/{img_filename}'])
        if not img_filepath.is_file() or img_filepath.is_symlink():
            return host.JSONResponse(content={'status': 'error', 'message': '未找到对应的 PDF 页面图片！'}, status_code=404)
        with host.Image.open(img_filepath) as img:
            img.load()
            w, h = img.size
            left = max(0, min(xmin / 100.0 * w, w - 1))
            top = max(0, min(ymin / 100.0 * h, h - 1))
            right = max(left + 1, min(xmax / 100.0 * w, w))
            bottom = max(top + 1, min(ymax / 100.0 * h, h))
            cropped = img.crop((left, top, right, bottom))
        crop_filename = f'pdf_crop_{task_id}_{host.uuid.uuid4().hex[:12]}.png'
        crop_filepath = host.Path(host.TMP_UPLOAD_DIR) / crop_filename
        cropped.save(crop_filepath, format='PNG')
        img_url = f'/{host.UPLOAD_DIR_REL}/tmp/{crop_filename}'
        if project_id:
            host.DOCUMENT_PROJECTS.register_assets(project_id, [img_url])
            host.DOCUMENT_TASKS.add_temp_asset(task_id, img_url)
        elif not host.DOCUMENT_TASKS.add_temp_asset(task_id, img_url):
            crop_filepath.unlink(missing_ok=True)
            raise ValueError('任务记录已过期，无法登记裁剪图片。')
        return {'status': 'success', 'image_path': img_url}
    except ValueError as e:
        return host.JSONResponse(content={'status': 'error', 'message': f'手动裁剪失败: {str(e)}'}, status_code=400)
    except Exception as e:
        return host.JSONResponse(content={'status': 'error', 'message': f'手动裁剪失败: {str(e)}'}, status_code=500)


def _can_resume_cloud_pdf_partial(host, task_id, task):
    from mathbank.pdf_partial import resumable_checkpoint
    return host.PDF_CLOUD_ONLY and task.get('status') in {'completed', 'error', 'interrupted'} and resumable_checkpoint({**task, 'task_id': task_id})


def _restart_cloud_pdf_partial(host, task_id):
    with host.DOCUMENT_TASKS._lock:
        record = host.DOCUMENT_TASKS._records.get(task_id)
        if record is None or record.future is not None or (not host._can_resume_cloud_pdf_partial(task_id, record.state)):
            raise ValueError('该 PDF 补做任务已在处理或当前不能继续。')
        if record.state.get('status') == 'completed':
            record.state['status'] = 'interrupted'
        host.DOCUMENT_TASKS.restart(task_id)


def _can_retry_pdf_split(host, task_id, task):
    from mathbank.pdf_partial import source_binding
    state = task.get('pdf_split_resume_state')
    return bool(host.PDF_CLOUD_ONLY and task.get('document_type') == 'pdf' and (task.get('status') == 'error') and isinstance(state, dict) and (state.get('task_id') == task_id) and (state.get('binding') == source_binding(task.get('document_input') or {})))


def _pdf_split_asset_hashes(host, urls, *, check_cancelled):
    hashes = {}
    for url in dict.fromkeys(urls):
        check_cancelled()
        path = host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL)
        digest = host.hashlib.sha256()
        with path.open('rb') as stream:
            for data in iter(lambda: stream.read(1024 * 1024), b''):
                check_cancelled()
                digest.update(data)
        hashes[url] = digest.hexdigest()
    return hashes


def _queue_document_upload(host, content, filename, document_type, client_request_id, options, function, call_args):
    """One request identity owns one immutable upload and one dispatch."""
    with host.DOCUMENT_TASKS._request_lock:
        if client_request_id:
            with host.DOCUMENT_TASKS._lock:
                previous_id = next((identifier for identifier, record in host.DOCUMENT_TASKS._records.items() if record.state.get('client_request_id') == client_request_id), None)
            previous = host.DOCUMENT_TASKS.snapshot(previous_id) if previous_id else None
            if previous is not None:
                source = previous.get('document_input') or {}
                if source.get('sha256') != host.hashlib.sha256(content).hexdigest() or source.get('bytes') != len(content) or source.get('filename') != filename or (source.get('document_type') != document_type) or (source.get('options') != options):
                    raise host.HTTPException(status_code=409, detail='本次上传标识已绑定其他文件或设置，请重新选择文件。')
                return {'status': 'success', 'task_id': previous_id, 'client_request_id': client_request_id, **({'project_id': previous['project_id']} if previous.get('project_id') else {})}
        project_id = None
        if document_type == 'pdf' and host.DOCUMENT_PROJECTS and (not host.PDF_CLOUD_ONLY):
            digest = host.hashlib.sha256(content).hexdigest()
            existing = next((row for row in host.DOCUMENT_PROJECTS.find_existing(digest) if row.get('options') == options), None)
            if existing:
                project_id = existing['project_id']
                host.DOCUMENT_PROJECTS.touch(project_id)
                live = host.DOCUMENT_TASKS.snapshot(existing.get('task_id')) if existing.get('task_id') else None
                if live:
                    return {'status': 'success', 'task_id': existing['task_id'], 'project_id': project_id, 'reused_project': True, 'client_request_id': client_request_id}
                return {**host._dispatch_document_project(project_id), 'reused_project': True, 'client_request_id': client_request_id}
        task_id = str(host.uuid.uuid4())
        if document_type == 'pdf' and host.DOCUMENT_PROJECTS and (not host.PDF_CLOUD_ONLY):
            try:
                project = host.DOCUMENT_PROJECTS.create(content, filename, options, host.copy.deepcopy(host.get_current_curriculum()), task_id)
                project_id = project['project_id']
            except host.DocumentProjectError as exc:
                raise host.HTTPException(400, str(exc)) from exc
        source_input = host._register_document_input(task_id, content, document_type, filename, **options)
        try:
            host.DOCUMENT_TASKS.create(task_id, status='pending', document_type=document_type, temp_assets=[], log='任务已排队，正在准备提取题目与配图...', client_request_id=client_request_id, document_input=source_input, **{'project_id': project_id} if project_id else {})
            if host.DOCUMENT_TASKS.request_cancelled(client_request_id):
                host.DOCUMENT_TASKS.cancel(task_id)
            else:
                try:
                    host.DOCUMENT_TASKS.submit(task_id, function, task_id, content, filename, *call_args)
                except ValueError:
                    if not host.DOCUMENT_TASKS.is_cancelled(task_id):
                        raise
        except host.TaskQueueFull as exc:
            host.DOCUMENT_TASKS.remove(task_id)
            host.DOCUMENT_TASK_INPUTS.pop(task_id, None)
            raise host.HTTPException(status_code=429, detail=str(exc)) from exc
        return {'status': 'success', 'task_id': task_id, 'client_request_id': client_request_id, **({'project_id': project_id, 'project_revision': 0, 'expires_at': project['expires_at']} if project_id else {})}


def _valid_pdf_split_model(host, value):
    return isinstance(value, str) and (not value or bool(host.re.fullmatch('(?:DEEPSEEK|SILICONFLOW|BAILIAN|ZHONGZHAN_GPT|ZHONGZHAN_CLAUDE)/[A-Za-z0-9_.:/()\\-]{1,160}', value)))


def _delete_task_temp_assets(host, paths: 'list') -> 'int':
    """Retain task files recoverably so old drafts and result URLs still work."""
    removed = 0
    tmp_root = host.Path(host.TMP_UPLOAD_DIR).resolve()
    from mathbank.database import SessionLocal
    try:
        with SessionLocal() as db:
            referenced = host._referenced_question_assets(db)
        if host.DOCUMENT_PROJECTS:
            for url in host.DOCUMENT_PROJECTS.referenced_assets():
                try:
                    referenced.add(host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False))
                except host.AssetSecurityError:
                    pass
    except Exception as exc:
        print(f'[Storage Retention] Could not verify task image references; kept files ({type(exc).__name__}).')
        return 0
    for url in paths or []:
        try:
            full_path = host.resolve_upload_asset(str(url), uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False)
        except host.AssetSecurityError:
            continue
        if full_path.parent != tmp_root or full_path in referenced:
            continue
        if full_path.is_file():
            try:
                removed += int(host.quarantine_asset(str(url), uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, reason='document-task-expired-or-cancelled'))
            except (OSError, host.AssetLifecycleError):
                pass
    return removed


def _restore_document_project_asset(host, url):
    """Old task TTL may have retired pixels before the project was adopted."""
    path = host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False)
    if not path.exists():
        from mathbank.asset_lifecycle import restore_asset
        restore_asset(path, uploads_dir=host.UPLOAD_DIR)
    return path


def _dispatch_document_project(host, project_id, analyze=None):
    service = host._document_project_service()
    if not service:
        raise host.HTTPException(404, '本地工程服务未启用。')
    metadata = host.DOCUMENT_PROJECTS.touch(project_id)
    previous = host.DOCUMENT_PROJECTS.load_task(project_id)
    old_task_id = metadata.get('task_id')
    live = host.DOCUMENT_TASKS.snapshot(old_task_id) if old_task_id else None
    if live and old_task_id in service.active_task_ids():
        raise host.HTTPException(409, '该工程仍在处理中，请等待当前任务结束。')
    draft = host.DOCUMENT_PROJECTS.get_draft(project_id).get('payload') or {}
    state = service.checkpoint(project_id, analyze=analyze)
    content = host.DOCUMENT_PROJECTS.load_source(project_id)
    options = dict(metadata['options'])
    task_id = str(host.uuid.uuid4())
    if state:
        from mathbank.pdf_task_resume import prepare_pdf_checkpoint, seal_pdf_checkpoint
        state = prepare_pdf_checkpoint(state, task_id=state['task_id'], document_sha256=metadata['source_sha256'], page_indices=state['page_indices'], strategy=state['strategy'], verify_suspicions=state['verify_suspicions'], resolve_asset=host._restore_document_project_asset)
        old_namespace = state.get('source_namespace') or state['task_id'].replace('-', '')[:16]
        state['run'] -= 1
        state.update(task_id=task_id, source_namespace=old_namespace)
        if analyze:
            state.pop('accepted_split', None)
            state.pop('split_input', None)
            state['page_edits'] = host.copy.deepcopy(draft.get('page_edits') or [])
            state['analyze_local_only'] = True
            state['force_structure'] = True
        state = seal_pdf_checkpoint(state, assets=[], resolve_asset=host._restore_document_project_asset)
    source_input = host._register_document_input(task_id, content, 'pdf', metadata['filename'], **options)
    host.DOCUMENT_PROJECTS.bind_task(project_id, task_id)
    carried_assets = []
    for url in previous.get('temp_assets') or []:
        if state and url not in state.get('assets', {}):
            path = host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False)
            if path.name.startswith(('pdf_page_', 'pdf_detail_', 'pdf_ocr300_')) and (not path.is_file()):
                continue
        carried_assets.append(url)
    base = dict(project_id=project_id, document_type='pdf', document_input=source_input, temp_assets=carried_assets, diagnostics=host.copy.deepcopy(previous.get('diagnostics') or {}), pdf_source_pages=host.copy.deepcopy(previous.get('pdf_source_pages') or []))
    if state:
        base['pdf_resume_state'] = state
    pending_fragment_source = bool(state and state.get('transcription_protocol') == 'mathbank.pdf-page-fragments.v2' and any((str(index) not in state.get('pages', {}) for index in state['page_indices'] if index not in state.get('blank_page_indices', []))))
    if draft.get('questions') and (not analyze) and (not pending_fragment_source):
        restored_diagnostics = host.copy.deepcopy(draft.get('diagnostics') or previous.get('diagnostics') or {})
        restored_diagnostics['pdf_draft_restore'] = {'working_copy': True}
        restored_partial = draft.get('partial')
        if type(restored_partial) is not bool:
            restored_partial = previous.get('partial')
        if type(restored_partial) is not bool:
            local_draft = restored_diagnostics.get('pdf_local_draft') or {}
            restored_partial = bool(restored_diagnostics.get('pdf_project_partial') or local_draft.get('status') in {'manual', 'partial'} or local_draft.get('unresolved_ranges') or local_draft.get('manual_reasons'))
        host.DOCUMENT_TASKS.create(task_id, **base)
        host.DOCUMENT_TASKS.complete(task_id, data=draft['questions'], log='已恢复本地校对稿，可继续编辑或入库。', partial=restored_partial, page_images=draft.get('pageImages') or previous.get('page_images') or [], page_numbers=draft.get('pageNumbers') or previous.get('page_numbers') or [], diagnostics=restored_diagnostics)
    else:
        host.DOCUMENT_TASKS.create(task_id, status='pending', log='正在复用本地工程中的已完成阶段...', **base)
        try:
            host.DOCUMENT_TASKS.submit(task_id, host.run_pdf_parsing_task, task_id, content, metadata['filename'], generate_answers=options.get('generate_answers', False), page_range=options.get('page_range'), pdf_strategy=options.get('pdf_strategy', 'layout_aware'), pdf_verify_suspicions=options.get('pdf_verify_suspicions', True), resume_state=state, **{key: value for key, value in options.items() if key in host.PDF_OPTIONAL_SETTINGS})
        except host.TaskQueueFull as exc:
            host.DOCUMENT_TASKS.fail(task_id, '当前任务较多，工程已保留，请稍后继续。')
            raise host.HTTPException(429, str(exc)) from exc
    return {'status': 'success', 'task_id': task_id, 'project_id': project_id, 'project_revision': metadata['revision'], 'expires_at': metadata['expires_at']}


def _release_document_project_assets(host, urls):
    """Purge only owned page/detail caches; question figures remain recoverable."""
    if not urls:
        return {'deleted': 0, 'retained_figures': 0}
    from mathbank.database import SessionLocal
    try:
        protected = host.DOCUMENT_PROJECTS.referenced_assets() if host.DOCUMENT_PROJECTS else set()
        with SessionLocal() as db:
            referenced = host._referenced_question_assets(db)
        with host.DOCUMENT_TASKS._lock:
            for record in host.DOCUMENT_TASKS._records.values():
                if record.future is not None:
                    protected.update(record.state.get('temp_assets') or [])
    except Exception:
        return {'deleted': 0, 'retained': len(urls or []), 'cleanup_pending': True}
    deleted = 0
    figures = []
    for url in set(urls or []):
        if url in protected:
            continue
        try:
            path = host.resolve_upload_asset(url, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL, require_file=False)
            if path.parent != host.Path(host.TMP_UPLOAD_DIR).resolve() or path in referenced:
                continue
            if path.name.startswith(('pdf_page_', 'pdf_detail_', 'pdf_ocr300_')) and path.is_file() and (not path.is_symlink()):
                path.unlink()
                deleted += 1
            else:
                figures.append(url)
        except (host.AssetSecurityError, OSError):
            continue
    if figures:
        host._delete_task_temp_assets(figures)
    return {'deleted': deleted, 'retained_figures': len(figures)}


def _maintain_document_projects(host):
    while not host._DOCUMENT_PROJECT_STOP.is_set():
        try:
            service = host._document_project_service()
            if service:
                result = host.DOCUMENT_PROJECTS.cleanup(active_task_ids=service.active_task_ids())
                host._release_document_project_assets(result.get('temp_assets') or [])
        except Exception as exc:
            print(f'[Document Projects] Cache cleanup deferred ({type(exc).__name__}).')
        host._DOCUMENT_PROJECT_STOP.wait(60)


def _read_document_source(host, task_id, task):
    source = task.get('document_input')
    if not isinstance(source, dict) or type(source.get('bytes')) is not int or (not 0 <= source['bytes'] <= host.MAX_PDF_BYTES) or (not isinstance(source.get('sha256'), str)):
        raise host.HTTPException(status_code=409, detail='原文档恢复记录不完整，请重新上传。')
    try:
        content = host.DOCUMENT_TASK_STORE.source(task_id) if host.DOCUMENT_TASK_STORE and (not (host.PDF_CLOUD_ONLY and source.get('document_type') == 'pdf')) else host.DOCUMENT_TASK_INPUTS[task_id]
    except (OSError, KeyError, ValueError):
        raise host.HTTPException(status_code=409, detail='恢复所需的原文档已不可用，请重新上传。')
    if len(content) != source['bytes'] or host.hashlib.sha256(content).hexdigest() != source['sha256']:
        raise host.HTTPException(status_code=409, detail='原文档已变化，未发送任何识别请求。')
    return content


# 裸名跨实现调用统一经 main 包装器转发（补丁感知并同步依赖）；
# 实现本体另存 *_impl 名，避免包装器经同名属性自递归。
validate_import_knowledge_impl = validate_import_knowledge
find_source_page_by_overlap_impl = find_source_page_by_overlap


def validate_import_knowledge(*args, **kwargs):
    import main as _main
    return _main.validate_import_knowledge(*args, **kwargs)


def find_source_page_by_overlap(*args, **kwargs):
    import main as _main
    return _main.find_source_page_by_overlap(*args, **kwargs)

