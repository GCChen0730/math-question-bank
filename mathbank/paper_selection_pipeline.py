"""AI paper-selection orchestration moved out of `main.py`.

Uses the live `host` module for late-bound access to main globals so tests
that monkeypatch `main.<name>` keep behaving identically.
"""
from __future__ import annotations


def ai_select_paper(host, payload, db):
    """Plan a filtered paper with one screen and at most one full-reading call."""
    from mathbank.paper_selection import parse_selection_request, build_reference_context, collect_candidates, select_local_candidates
    from mathbank.paper_selection_ai import candidate_prompt_items, parse_selection_response, checked_selection, selection_summary, candidate_revision, review_shortlist, prepare_full_review, changed_review_image_ids, MAX_REVIEW_CANDIDATES
    from mathbank.question_search import apply_question_search, apply_question_search_rules
    from mathbank.paper_standards import build_paper_standard_context
    from mathbank.paper_standard_alignment import validate_standard_alignment, standard_analysis_text
    host.require_expected_curriculum_version(payload.get('expected_version_code'))
    try:
        request = parse_selection_request(payload)
        prompt = payload.get('prompt', '').strip()
        scope_topics = [] if host.re.search('整卷|全卷|高考卷|仿真卷|其中', prompt) else request['topics']
        for field in ('compulsory', 'chapter', 'knowledge', 'difficulty', 'keyword', 'question_type'):
            if not isinstance(payload.get(field, ''), str):
                raise ValueError('组卷筛选条件须为文字。')
        reference_mode = payload.get('reference_mode', 'recent_gaokao')
        if reference_mode not in {'recent_gaokao', 'none'}:
            raise ValueError('请选择近年高考参考或不使用参考。')
        query = db.query(host.Question).options(host.selectinload(host.Question.curriculum_mappings).selectinload(host.QuestionCurriculum.sub_knowledge_rows), host.selectinload(host.Question.knowledge_points).selectinload(host.QuestionKnowledgePoint.point))
        if request['question_type']:
            query = query.filter(host.Question.question_type == request['question_type'])
        elif request['question_types']:
            query = query.filter(host.Question.question_type.in_(request['question_types']))
        if request.get('excluded_question_types'):
            query = query.filter(~host.Question.question_type.in_(request['excluded_question_types']))
        if payload.get('difficulty'):
            query = query.filter(host.Question.difficulty == payload['difficulty'])
        raw_include_sub = payload.get('include_sub_knowledge', False)
        include_sub = raw_include_sub is True or str(raw_include_sub).lower() in {'true', '1'}
        sub_paths = host.normalize_sub_knowledge(payload.get('sub_knowledge', []))
        query = host.apply_curriculum_filters(query, payload.get('compulsory', ''), payload.get('chapter', ''), payload.get('knowledge', ''), include_sub_knowledge=include_sub, sub_knowledge=sub_paths, sub_knowledge_mode=payload.get('sub_knowledge_mode', 'any'))
        query = host.apply_knowledge_point_filters(query, payload.get('knowledge_point_codes') or [], match_mode=payload.get('knowledge_point_mode', 'any'), role_scope=payload.get('knowledge_point_role', 'main'), status_scope=payload.get('knowledge_point_status', 'all'), unlabeled=payload.get('knowledge_point_unlabeled', False))
        query = apply_question_search(query, payload.get('keyword', ''))
        query = apply_question_search_rules(query, payload.get('search_rules', []))
        reference = build_reference_context(db, 'none' if reference_mode == 'none' else payload.get('reference_key'))
        warnings = list(reference['warnings'])
        counts = request['type_counts'] or None
        if not counts and (not request['question_type']) and (not request['question_types']) and (not scope_topics) and host.re.search('整卷|全卷|高考卷|仿真卷', prompt):
            full = next((item for item in reference['references'] if item['complete'] and item['question_count'] == request['limit']), None)
            if full:
                counts = full['type_counts']
        candidates = collect_candidates(query, limit=request['limit'], excluded_ids=request['excluded_ids'], topics=scope_topics, review=request['review'], type_counts=counts)
        standard_context = build_paper_standard_context(prompt, filters=payload, candidates=candidates)
        warnings.extend(standard_context.get('warnings', []))
    except host.HTTPException:
        raise
    except (ValueError, TypeError) as exc:
        raise host.HTTPException(status_code=400, detail=str(exc)) from exc
    target_model = host.os.getenv('PREFER_SOLVE_MODEL') or host.os.getenv('PREFER_PARSE_MODEL') or 'deepseek-flash'
    provider = host.resolve_text_provider(target_model)
    selected, ai_analysis, engine_name = ([], '', 'local')
    model_label = '本地筛选'
    revisions = {q.id: candidate_revision(q) for q in candidates}
    model_attempted = False
    reading = {'model_calls': 0, 'stages': [], 'review_required': False, 'review': {}}
    reviewed_ids, image_fingerprints = (set(), [])
    ai_selected_ids = set()
    raw_standard_alignment = None
    status_scope = payload.get('knowledge_point_status', 'all')
    selection_plan = {'requested_count': request['limit'], 'type_counts': counts or {}, 'filters': {key: value for key, value in payload.items() if key not in {'prompt', 'exclude_ids', 'reference_key'}}, 'excluded_count': len(request['excluded_ids'])}

    def refresh_candidates():
        refreshed = query.filter(host.Question.id.in_(list(revisions))).populate_existing().all()
        current = {q.id: q for q in refreshed if candidate_revision(q) == revisions[q.id]}
        if len(current) != len(candidates):
            warnings.append('等待期间部分候选已修改、删除或不再符合筛选，已从本次结果移除。')
        return [current[qid] for qid in revisions if qid in current]

    def ask_model(items, *, phase, requested_count, image_parts=None):
        stage = {'phase': phase, 'candidate_count': len(items), 'status': 'started'}
        reading['stages'].append(stage)
        system_prompt, user_content = host.build_paper_selection_prompts(teacher_prompt=prompt, limit=requested_count, candidates=items, is_review_intent=request['review'], reference_context=reference, selection_plan={**selection_plan, 'phase': phase, 'shortlist_limit': requested_count}, standard_context=standard_context)
        message_content = [{'type': 'text', 'text': user_content}, *image_parts] if image_parts else user_content
        stage['payload_text_chars'] = len(system_prompt) + len(user_content) + sum((len(part.get('text', '')) for part in image_parts or [] if part.get('type') == 'text'))
        model_payload = host.apply_model_thinking_policy({'model': provider.model_name, 'messages': [{'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': message_content}], 'temperature': 0.3}, provider=provider, task='paper_selection')
        model_payload = host.apply_structured_output_policy(model_payload, provider=provider)
        try:
            reading['model_calls'] += 1
            response = host.post_chat_completion(provider, model_payload, timeout=host.AI_REQUEST_TIMEOUT_SECONDS, provider_name=provider.provider_label)
            result = parse_selection_response(response.json())
            stage['status'] = 'completed'
            return result
        except Exception:
            stage['status'] = 'failed'
            raise
    if candidates and prompt:
        if not provider.api_key or not provider.api_base:
            warnings.append('所选解题模型未配置可用凭据，本次使用本地筛选。')
        else:
            try:
                model_attempted = True
                screening = candidate_prompt_items(candidates, status_scope=status_scope)
                shortlist_limit = min(MAX_REVIEW_CANDIDATES, max(request['limit'] + 4, request['limit'] * 2))
                parsed = ask_model(screening, phase='shortlist', requested_count=shortlist_limit)
                candidates = refresh_candidates()
                local_order = select_local_candidates(candidates, len(candidates), topics=request['topics'], review=request['review'])
                shortlist = review_shortlist(candidates, parsed['selected_ids'], limit=request['limit'], local_order=local_order, type_counts=counts)
                shortlist_ids = {q.id for q in shortlist}
                reading['review_required'] = any((item['id'] in shortlist_ids and (item['stem_truncated'] or item['has_image_reference']) for item in screening))
                if reading['review_required']:
                    full_items, image_parts, image_fingerprints, reading['review'] = prepare_full_review(shortlist, provider, status_scope=status_scope)
                    eligible = {item['id'] for item in full_items if item['eligible_for_ai_final']}
                    if reading['review']['withheld']:
                        warnings.append('部分入围题的完整题干超过复读预算，未截断冒充全文；只能作为未复核的本地备选。')
                    if reading['review']['image_unavailable_ids']:
                        warnings.append('部分入围题的必要图像像素未提供（型号未确认识图、缺图或安全预算限制）；不能采用其初筛AI结论，只能作本地未复核备选。')
                    if not eligible:
                        raise ValueError('入围题没有可完整复读的候选。')
                    parsed = ask_model(full_items, phase='full_review', requested_count=request['limit'], image_parts=image_parts)
                    reviewed_ids = eligible
                    ai_candidates = [q for q in shortlist if q.id in eligible]
                else:
                    ai_candidates = candidates
                    reviewed_ids = {item['id'] for item in screening if not item['stem_truncated'] and (not item['has_image_reference'])}
                selected, rejected = checked_selection(ai_candidates, parsed['selected_ids'], limit=request['limit'], type_counts=counts)
                if not selected:
                    raise ValueError('模型未返回候选池中的可用题目。')
                ai_analysis = 'AI选题建议（供教师审阅）：\n' + parsed.get('ai_analysis', '')[:12000]
                engine_name = 'ai'
                model_label = f'{provider.provider_label} ({provider.model_name})'
                ai_selected_ids = {q.id for q in selected}
                raw_standard_alignment = parsed.get('standards_alignment')
                if rejected:
                    warnings.append('已剔除模型返回的无效、重复或不符合题型配额的编号。')
            except Exception:
                selected, ai_selected_ids, reviewed_ids, ai_analysis = ([], set(), set(), '')
                raw_standard_alignment = None
                warnings.append('AI调用失败、结果未通过校验或没有可完整复读的候选，本次使用本地筛选，未自动重发模型请求；未沿用未复读长题或缺图题的初筛结论。')
    if model_attempted:
        selected_ids_before_refresh = [q.id for q in selected]
        candidates = refresh_candidates()
        changed_images = changed_review_image_ids(image_fingerprints)
        if changed_images:
            warnings.append('等待期间部分已提供的题图字节发生变化，已排除这些候选及其旧AI判断。')
            candidates = [q for q in candidates if q.id not in changed_images]
        current = {q.id: q for q in candidates}
        selected = [current[qid] for qid in selected_ids_before_refresh if qid in current]
        if not selected:
            engine_name = 'local'
            model_label = '本地筛选'
    local = select_local_candidates(candidates, len(candidates), topics=request['topics'], review=request['review'], type_counts=counts)
    if len(selected) < request['limit']:
        initial_count = len(selected)
        selected, _ = checked_selection(candidates, [q.id for q in selected] + [q.id for q in local], limit=request['limit'], type_counts=counts)
        if engine_name == 'ai' and len(selected) > initial_count:
            engine_name = 'ai_with_local_completion'
            warnings.append(f'模型仅给出{initial_count}道有效题，已在同一候选池内用本地规则补入{len(selected) - initial_count}道，请核对组合。')
    summary = selection_summary(selected, requested=request['limit'], candidate_count=len(candidates), type_counts=counts)
    if summary['shortfall']:
        warnings.append(f"当前筛选与去重后仅选出{len(selected)}道，距目标缺{summary['shortfall']}道；未扩大筛选范围。")
    if counts:
        missing = {kind: count - summary['type_counts'].get(kind, 0) for kind, count in counts.items() if count > summary['type_counts'].get(kind, 0)}
        summary['type_shortfalls'] = missing
    if engine_name == 'local':
        ai_analysis = '本地筛选按已识别主题、主考点覆盖和使用记录排序；尚未评估全部自然语言要求、设问梯度或参考卷风格，请教师核对。'
    review_items = {item['id']: item for item in reading['review'].get('items', [])}
    withheld_text = {item['id']: item['reason'] for item in reading['review'].get('withheld', [])}
    reading['selected'] = [{'id': q.id, 'basis': ('ai_full_review' if reading['review_required'] else 'ai_screening_full_text') if q.id in ai_selected_ids and q.id in reviewed_ids else 'local_unreviewed', 'text_complete': q.id in reviewed_ids and q.id in ai_selected_ids, 'image_complete': q.id in reviewed_ids and q.id in ai_selected_ids, 'text_provided_complete': review_items[q.id]['text_provided_complete'] if q.id in review_items else model_attempted and (not reading['review_required']) and (not item['stem_truncated']), 'image_provided_complete': review_items[q.id]['image_provided_complete'] if q.id in review_items else not item['has_image_reference'], 'unavailable_images': review_items.get(q.id, {}).get('unavailable_images', []), 'text_unavailable_reason': withheld_text.get(q.id, ''), 'image_state': 'not_needed' if not item['has_image_reference'] else 'provided_complete' if q.id in reviewed_ids and q.id in ai_selected_ids else 'not_provided_or_not_reviewed', 'needs_image': item['has_image_reference']} for q, item in zip(selected, candidate_prompt_items(selected, status_scope=status_scope))]
    local_unreviewed = sum((item['basis'] == 'local_unreviewed' for item in reading['selected']))
    if local_unreviewed:
        warnings.append(f'最终{local_unreviewed}道由本地规则补选，未获得本次AI完整阅读结论，请教师核对全部小问与图形。')
    sequence = host.get_seq_mapping(db, [q.id for q in selected])
    standards_alignment, standard_warnings = validate_standard_alignment(raw_standard_alignment, selected=selected, ai_question_ids=ai_selected_ids & reviewed_ids, context=standard_context)
    warnings.extend(standard_warnings)
    sources = '、'.join((item['title'] for item in reference['references']))
    if sources:
        ai_analysis += '\n参考来源（库内标注）：' + sources
    ai_analysis += f"\n实际选出{summary['selected']}/{summary['requested']}道，候选池{summary['candidate_count']}道。"
    ai_analysis += '\n\n' + standard_analysis_text(standard_context, standards_alignment, local_unreviewed=local_unreviewed, question_numbers=sequence)
    stage_names = {'shortlist': '初筛', 'full_review': '整题复读'}
    stage_status = {'completed': '完成', 'failed': '失败（未自动重发）', 'started': '结果未确认'}
    stages_text = '；'.join((stage_names[stage['phase']] + stage_status[stage['status']] for stage in reading['stages'])) or '未调用模型'
    ai_analysis += f"\n实际模型请求{reading['model_calls']}次：{stages_text}。本地未复核补选{local_unreviewed}道。"
    for item in reading['selected']:
        basis = {'ai_full_review': 'AI整题复读后选定', 'ai_screening_full_text': '初筛已提供完整短题', 'local_unreviewed': '本地规则，未采信AI完整阅读结论'}[item['basis']]
        image_state = {'not_needed': '无必要题图', 'provided_complete': '必要题图像素已完整提供', 'not_provided_or_not_reviewed': '题图未提供或未获完整复读结论'}[item['image_state']]
        ai_analysis += f"\n题库ID {item['id']}：{basis}；{image_state}。"
        missing_reasons = {'model_images_unsupported': '当前型号未确认识图', 'image_count_budget': '图像数量预算不足', 'image_single_byte_budget': '单图文件超过复读体积预算', 'image_pixels_format_or_encoding': '图像像素、格式或转码体积未通过安全校验', 'image_byte_budget': '图像体积预算不足', 'unsafe_missing_or_invalid_image': '图片不安全、缺失或格式无效', 'tikz_pixels_unavailable': 'TikZ只有源码，未提供渲染像素', 'image_reference_missing': '题干提及图形但未找到可提供的题图', 'incomplete_figure_set': '同题部分图像不可用，整题图像未发送'}
        reasons = list(dict.fromkeys((missing_reasons[image['reason']] for image in item['unavailable_images'])))
        if item['text_unavailable_reason']:
            reasons.append(item['text_unavailable_reason'])
        if reasons:
            ai_analysis += '未完整复读原因：' + '、'.join(reasons) + '。'
    return {'status': 'success', 'data': [{**q.to_dict(host.get_active_version_code()), 'seq_num': sequence.get(q.id)} for q in selected], 'count': len(selected), 'ai_analysis': ai_analysis, 'model_used': model_label, 'fallback': engine_name == 'local', 'selection_engine': engine_name, 'warnings': list(dict.fromkeys(warnings)), 'selection_summary': summary, 'selection_reading': reading, 'standard_context': standard_context, 'standards_alignment': standards_alignment, 'reference_profile': reference}
