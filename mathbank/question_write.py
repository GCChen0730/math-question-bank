"""Shared create/update write path for the question editor.

The FastAPI route wrappers live in ``main.py`` and forward their parsed form
values here.  Anything that resolves to a ``main`` module global (helpers,
stateful objects or names that tests monkeypatch on ``main``) is accessed
through the live ``host`` module, so late-bound patches keep working exactly
as they did when the bodies lived in ``main.py``.
"""

from __future__ import annotations

import json
import re
import uuid


def _normalize_duplicate_inputs(duplicate_snapshot_hash, duplicate_override):
    duplicate_snapshot_hash = str(duplicate_snapshot_hash or "").strip()
    duplicate_override = str(duplicate_override or "").strip()
    if duplicate_override not in {"", "independent"}:
        raise ValueError("无效的查重处理方式")
    if duplicate_override and not duplicate_snapshot_hash:
        raise ValueError("独立保存确认缺少题目快照")
    if duplicate_snapshot_hash and not re.fullmatch(r"[0-9a-f]{64}", duplicate_snapshot_hash):
        raise ValueError("查重题目快照格式无效")
    return duplicate_snapshot_hash, duplicate_override


def _prepare_assets(
    host,
    content,
    answer_markdown,
    image_paths,
    content_tikz_assets,
    tikz_reference_image_path,
    answer_tikz_assets,
    tikz_code,
    review,
    asset_promotions,
    asset_path_map,
):
    content = host.normalize_fillin_macro(content)
    (
        content,
        answer_markdown,
        parsed_img_paths,
        parsed_tikz_code,
        parsed_tikz_reference_image_path,
        parsed_content_tikz_assets,
        parsed_answer_tikz_assets,
    ) = host.prepare_question_assets(
        content,
        answer_markdown,
        image_paths,
        content_tikz_assets,
        tikz_reference_image_path,
        answer_tikz_assets,
        tikz_code,
        review=review,
        promotion_log=asset_promotions,
        path_map=asset_path_map,
    )
    review = host.rewrite_question_asset_paths(review, asset_path_map)
    return (
        content,
        answer_markdown,
        parsed_img_paths,
        parsed_tikz_code,
        parsed_tikz_reference_image_path,
        parsed_content_tikz_assets,
        parsed_answer_tikz_assets,
        review,
    )


def _build_fingerprint(
    host,
    content,
    answer_markdown,
    question_type,
    parsed_img_paths,
    parsed_content_tikz_assets,
    parsed_answer_tikz_assets,
    parsed_tikz_code,
    parsed_tikz_reference_image_path,
    review,
):
    return host.build_prepared_question_fingerprint(
        content=content,
        answer_markdown=answer_markdown,
        question_type=question_type,
        image_paths=parsed_img_paths,
        content_tikz_assets=parsed_content_tikz_assets,
        answer_tikz_assets=parsed_answer_tikz_assets,
        tikz_code=parsed_tikz_code,
        tikz_reference_image_path=parsed_tikz_reference_image_path,
        review=review,
    )


def _fingerprint_with_warning(
    host,
    db,
    db_question,
    label,
    warning_text,
    delete_on_failure,
    **fingerprint_kwargs,
):
    try:
        return _build_fingerprint(host, **fingerprint_kwargs), ""
    except Exception as fingerprint_exc:
        if delete_on_failure:
            db.query(host.StoredQuestionFingerprint).filter(
                host.StoredQuestionFingerprint.question_id == db_question.id
            ).delete(synchronize_session=False)
        print(
            f"[Duplicate Index] {label} fingerprint failed open "
            f"(type={type(fingerprint_exc).__name__}); background backfill will retry."
        )
        return None, warning_text


def _duplicate_gate(
    host,
    db,
    db_question,
    fingerprint,
    duplicate_snapshot_hash,
    duplicate_override,
    asset_promotions,
    duplicate_message,
):
    if not (duplicate_snapshot_hash and fingerprint is not None):
        return None
    if duplicate_snapshot_hash != fingerprint.content_revision_hash:
        response = host.duplicate_review_required_response(
            db,
            fingerprint=fingerprint,
            question_ids=[],
            message="题目在查重后已发生变化，请重新查重后保存。",
            code="duplicate_snapshot_stale",
        )
        db.rollback()
        host.rollback_question_asset_promotions(asset_promotions)
        return response
    exact_ids = host.exact_duplicate_ids(
        db,
        fingerprint,
        exclude_id=db_question.id,
    )
    if exact_ids and duplicate_override != "independent":
        response = host.duplicate_review_required_response(
            db,
            fingerprint=fingerprint,
            question_ids=exact_ids,
            message=duplicate_message,
        )
        db.rollback()
        host.rollback_question_asset_promotions(asset_promotions)
        return response
    return None


def _finalize_response(host, db, db_question, question_id, operation, duplicate_warning, asset_path_map):
    response = host.committed_question_response(
        db,
        db_question,
        question_id,
        operation=operation,
    )
    if duplicate_warning:
        response["warning"] = duplicate_warning
    if asset_path_map:
        response["asset_path_map"] = asset_path_map
    return response


def create_question(
    host,
    background_tasks,
    db,
    content,
    question_type,
    category_compulsory,
    category_chapter,
    category_knowledge,
    sub_knowledge,
    knowledge_points,
    expected_version_code,
    difficulty,
    source,
    answer_markdown,
    review,
    tikz_code,
    content_tikz_assets,
    tikz_reference_image_path,
    answer_tikz_assets,
    figure_align,
    figure_align_custom,
    figure_size,
    image_layouts,
    tags,
    related_question_id,
    image_paths,
    duplicate_snapshot_hash,
    duplicate_override,
    import_project_id,
    import_card_id,
    import_draft_revision,
):
    host.require_expected_curriculum_version(expected_version_code)
    asset_promotions = []
    asset_path_map = {}
    duplicate_warning = ""
    project_digest = None
    try:
        project_digest, existing_question_id = host.prepare_project_import(db, host.DOCUMENT_PROJECTS,
            import_project_id, import_card_id, import_draft_revision, {
                "content": content, "answer_markdown": answer_markdown, "question_type": question_type,
                "difficulty": difficulty, "source": source, "review": review, "image_paths": image_paths,
                "category_compulsory": category_compulsory, "category_chapter": category_chapter,
                "category_knowledge": category_knowledge, "tikz_code": tikz_code,
                "tikz_reference_image_path": tikz_reference_image_path, "content_tikz_assets": content_tikz_assets,
                "answer_tikz_assets": answer_tikz_assets, "figure_align": figure_align, "figure_size": figure_size,
                "figure_align_custom": figure_align_custom, "image_layouts": image_layouts, "tags": tags,
                "related_question_id": related_question_id, "sub_knowledge": sub_knowledge, "knowledge_points": knowledge_points})
        if existing_question_id is not None:
            return host.committed_question_response(db, db.get(host.Question, existing_question_id), existing_question_id, operation="project_import_replay")
        parsed_sub_knowledge = host.normalize_sub_knowledge(sub_knowledge)
        parsed_knowledge_points = host.normalize_question_points(
            json.loads(knowledge_points) if knowledge_points is not None else [], db,
        )
        duplicate_snapshot_hash, duplicate_override = _normalize_duplicate_inputs(
            duplicate_snapshot_hash, duplicate_override
        )
        figure_size = str(figure_size or "").strip()
        if figure_size not in host.FIGURE_SIZE_VALUES:
            raise ValueError("无效的插图尺寸")

        (
            content,
            answer_markdown,
            parsed_img_paths,
            parsed_tikz_code,
            parsed_tikz_reference_image_path,
            parsed_content_tikz_assets,
            parsed_answer_tikz_assets,
            review,
        ) = _prepare_assets(
            host,
            content,
            answer_markdown,
            image_paths,
            content_tikz_assets,
            tikz_reference_image_path,
            answer_tikz_assets,
            tikz_code,
            review,
            asset_promotions,
            asset_path_map,
        )

        # 1. Fallback if third level is empty, default to chapter

        db_question = host.Question(
            content=content,
            question_type=question_type,
            category_compulsory=category_compulsory,
            category_chapter=category_chapter,
            category_knowledge=category_knowledge,
            difficulty=difficulty,
            source=source,
            answer_markdown=answer_markdown,
            review=review,
            tikz_code=parsed_tikz_code,
            tikz_reference_image_path=parsed_tikz_reference_image_path,
            figure_align=figure_align if figure_align in host.FIGURE_ALIGN_VALUES else "right",
            figure_align_custom=bool(figure_align_custom),
            figure_size=figure_size,
            tags=tags
        )
        db_question.image_layouts = host.rewrite_image_layout_paths(image_layouts, asset_path_map)
        db_question.image_paths = parsed_img_paths
        db_question.content_tikz_assets = parsed_content_tikz_assets
        db_question.answer_tikz_assets = parsed_answer_tikz_assets

        # Handle related question association (transitive relation)
        related_id_int = int(related_question_id) if related_question_id and related_question_id.strip() else None
        if related_id_int:
            q_related = db.query(host.Question).filter(host.Question.id == related_id_int).first()
            if q_related:
                g2 = q_related.association_group_id
                if not g2:
                    new_grp = str(uuid.uuid4())
                    q_related.association_group_id = new_grp
                    db_question.association_group_id = new_grp
                else:
                    db_question.association_group_id = g2

        db.add(db_question)
        db.flush()

        question_fingerprint, duplicate_warning = _fingerprint_with_warning(
            host,
            db,
            db_question,
            "Create",
            "题目已保存，但本次查重指纹未生成；后台将尝试补建，失败时下次启动继续。",
            False,
            content=content,
            answer_markdown=answer_markdown,
            question_type=question_type,
            parsed_img_paths=parsed_img_paths,
            parsed_content_tikz_assets=parsed_content_tikz_assets,
            parsed_answer_tikz_assets=parsed_answer_tikz_assets,
            parsed_tikz_code=parsed_tikz_code,
            parsed_tikz_reference_image_path=parsed_tikz_reference_image_path,
            review=review,
        )
        response = _duplicate_gate(
            host, db, db_question, question_fingerprint,
            duplicate_snapshot_hash, duplicate_override, asset_promotions,
            "入库前发现新的疑似已收录题，请核对后再决定。",
        )
        if response is not None:
            return response
        if question_fingerprint is not None:
            host.upsert_question_fingerprint(db, db_question, question_fingerprint)

        # Save the question and its active curriculum mirror atomically.
        active_version = host.get_active_version_code()
        curriculum_map = host.QuestionCurriculum(
            question_id=db_question.id,
            version_code=active_version,
            compulsory=category_compulsory,
            chapter=category_chapter,
            knowledge=category_knowledge
        )
        curriculum_map.sub_knowledge = parsed_sub_knowledge
        db.add(curriculum_map)
        host.replace_question_points(db_question, parsed_knowledge_points, db)
        host.sync_question_source_labels(db, db_question)
        host.sync_question_references(db, db_question)
        committed_question_id = db_question.id
        host.record_project_import(db, project_id=import_project_id, card_id=import_card_id,
            revision=import_draft_revision, digest=project_digest, question_id=committed_question_id)
        db.commit()
    except host.HTTPException:
        db.rollback()
        host.rollback_question_asset_promotions(asset_promotions)
        raise
    except Exception as e:
        db.rollback()
        host.rollback_question_asset_promotions(asset_promotions)
        if isinstance(e, (ValueError, host.AssetSecurityError)):
            raise host.HTTPException(status_code=400, detail=f"保存题目失败: {str(e)}") from e
        raise host.HTTPException(status_code=400, detail="保存题目失败，请检查数据后重试。") from e

    # Everything below is compensating or response work after the durable
    # success boundary; none of it may turn the write into a misleading 400.
    host.schedule_database_export(background_tasks, operation="create_question")
    if duplicate_warning:
        host.schedule_question_fingerprint_retry(
            background_tasks,
            question_id=committed_question_id,
            operation="create_question",
        )
    return _finalize_response(
        host, db, db_question, committed_question_id, "create_question",
        duplicate_warning, asset_path_map,
    )


def update_question(
    host,
    question_id,
    background_tasks,
    db,
    content,
    question_type,
    category_compulsory,
    category_chapter,
    category_knowledge,
    sub_knowledge,
    knowledge_points,
    expected_version_code,
    difficulty,
    source,
    answer_markdown,
    review,
    tikz_code,
    content_tikz_assets,
    tikz_reference_image_path,
    answer_tikz_assets,
    figure_align,
    figure_align_custom,
    figure_size,
    image_layouts,
    tags,
    related_question_id,
    image_paths,
    duplicate_snapshot_hash,
    duplicate_override,
    expected_revision=None,
    expected_created_at=None,
):
    host.require_expected_curriculum_version(expected_version_code)
    db_question = db.query(host.Question).filter(host.Question.id == question_id).first()
    if not db_question:
        raise host.HTTPException(status_code=404, detail="未找到对应的题目")

    asset_promotions = []
    asset_path_map = {}
    duplicate_warning = ""
    old_images = list(db_question.image_paths)
    try:
        from mathbank.question_history import save_previous_revision
        save_previous_revision(db, db_question, expected_revision, host.get_active_version_code(), expected_created_at)
        parsed_sub_knowledge = host.normalize_sub_knowledge(sub_knowledge) if sub_knowledge is not None else None
        parsed_knowledge_points = (
            host.normalize_question_points(json.loads(knowledge_points), db)
            if knowledge_points is not None else None
        )
        duplicate_snapshot_hash, duplicate_override = _normalize_duplicate_inputs(
            duplicate_snapshot_hash, duplicate_override
        )
        if figure_size is not None:
            figure_size = str(figure_size).strip()
            if figure_size not in host.FIGURE_SIZE_VALUES:
                raise ValueError("无效的插图尺寸")

        (
            content,
            answer_markdown,
            parsed_img_paths,
            parsed_tikz_code,
            parsed_tikz_reference_image_path,
            parsed_content_tikz_assets,
            parsed_answer_tikz_assets,
            review,
        ) = _prepare_assets(
            host,
            content,
            answer_markdown,
            image_paths,
            content_tikz_assets,
            tikz_reference_image_path,
            answer_tikz_assets,
            tikz_code,
            review,
            asset_promotions,
            asset_path_map,
        )

        # 1. Fallback if third level is empty, default to chapter

        db_question.content = content
        db_question.question_type = question_type
        db_question.category_compulsory = category_compulsory
        db_question.category_chapter = category_chapter
        db_question.category_knowledge = category_knowledge
        db_question.difficulty = difficulty
        db_question.source = source
        db_question.answer_markdown = answer_markdown
        db_question.review = review
        db_question.tikz_code = parsed_tikz_code
        db_question.tikz_reference_image_path = parsed_tikz_reference_image_path
        if figure_align in host.FIGURE_ALIGN_VALUES:
            db_question.figure_align = figure_align
        if figure_align_custom is not None:
            db_question.figure_align_custom = bool(figure_align_custom)
        if figure_size is not None:
            db_question.figure_size = figure_size
        db_question.tags = tags
        # Physical cleanup happens only after the database commit succeeds.
        removed_images = set(old_images) - set(parsed_img_paths)

        db_question.image_layouts = host.rewrite_image_layout_paths(
            image_layouts if image_layouts is not None else db_question.image_layouts,
            asset_path_map,
        )
        db_question.image_paths = parsed_img_paths
        db_question.content_tikz_assets = parsed_content_tikz_assets
        db_question.answer_tikz_assets = parsed_answer_tikz_assets

        # Handle related question association updates (transitive relation)
        related_id_int = int(related_question_id) if related_question_id and related_question_id.strip() else None
        if related_id_int:
            q_related = db.query(host.Question).filter(host.Question.id == related_id_int).first()
            if q_related and q_related.id != db_question.id:
                g1 = db_question.association_group_id
                g2 = q_related.association_group_id

                if not g1 and not g2:
                    new_grp = str(uuid.uuid4())
                    db_question.association_group_id = new_grp
                    q_related.association_group_id = new_grp
                elif g1 and not g2:
                    q_related.association_group_id = g1
                elif not g1 and g2:
                    db_question.association_group_id = g2
                else:
                    if g1 != g2:
                        db.query(host.Question).filter(host.Question.association_group_id == g1).update(
                            {host.Question.association_group_id: g2}, synchronize_session=False
                        )
                        db_question.association_group_id = g2

        # Update or create active QuestionCurriculum mapping
        active_version = host.get_active_version_code()
        curriculum_map = db.query(host.QuestionCurriculum).filter(
            host.QuestionCurriculum.question_id == db_question.id,
            host.QuestionCurriculum.version_code == active_version
        ).first()
        if not curriculum_map:
            curriculum_map = host.QuestionCurriculum(
                question_id=db_question.id,
                version_code=active_version
            )
            db.add(curriculum_map)
        curriculum_map.compulsory = category_compulsory
        curriculum_map.chapter = category_chapter
        curriculum_map.knowledge = category_knowledge
        if parsed_sub_knowledge is not None:
            curriculum_map.sub_knowledge = parsed_sub_knowledge
        if parsed_knowledge_points is not None:
            host.replace_question_points(db_question, parsed_knowledge_points, db)

        db.flush()
        question_fingerprint, duplicate_warning = _fingerprint_with_warning(
            host,
            db,
            db_question,
            "Update",
            "题目已更新，但本次查重指纹未生成；后台将尝试补建，失败时下次启动继续。",
            True,
            content=content,
            answer_markdown=answer_markdown,
            question_type=question_type,
            parsed_img_paths=parsed_img_paths,
            parsed_content_tikz_assets=parsed_content_tikz_assets,
            parsed_answer_tikz_assets=parsed_answer_tikz_assets,
            parsed_tikz_code=parsed_tikz_code,
            parsed_tikz_reference_image_path=parsed_tikz_reference_image_path,
            review=review,
        )
        response = _duplicate_gate(
            host, db, db_question, question_fingerprint,
            duplicate_snapshot_hash, duplicate_override, asset_promotions,
            "更新后的题目与题库已有题相同，请核对后再决定。",
        )
        if response is not None:
            return response
        if question_fingerprint is not None:
            host.upsert_question_fingerprint(db, db_question, question_fingerprint)

        host.sync_question_source_labels(db, db_question)
        host.sync_question_references(db, db_question)
        db.commit()
    except Exception as e:
        db.rollback()
        host.rollback_question_asset_promotions(asset_promotions)
        if isinstance(e, host.HTTPException) and e.status_code == 409:
            raise
        if isinstance(e, (ValueError, host.AssetSecurityError)):
            raise host.HTTPException(status_code=400, detail=f"更新题目失败: {str(e)}") from e
        raise host.HTTPException(status_code=400, detail="更新题目失败，请检查数据后重试。") from e

    # The question is already durably updated at this point.  Best-effort
    # cleanup and response assembly must not turn success into a false failure.
    try:
        host.delete_unreferenced_question_assets(db, removed_images)
    except Exception as cleanup_exc:
        print(
            "[Storage Cleanup] Post-commit update cleanup failed "
            f"(type={type(cleanup_exc).__name__}); it will be retried by "
            "the startup orphan cleanup."
        )
    host.schedule_database_export(background_tasks, operation="update_question")
    if duplicate_warning:
        host.schedule_question_fingerprint_retry(
            background_tasks,
            question_id=question_id,
            operation="update_question",
        )
    return _finalize_response(
        host, db, db_question, question_id, "update_question",
        duplicate_warning, asset_path_map,
    )


# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def get_seq_mapping(host, db: 'host.Session', question_ids=None):
    from mathbank.question_ordering import sequence_mapping
    return sequence_mapping(db, question_ids)


def committed_question_response(host, db: 'host.Session', db_question: 'host.Question', question_id: 'int', *, operation: 'str') -> 'dict':
    """Serialize a committed write without ever misreporting it as failed."""
    try:
        db.refresh(db_question)
        seq_map = host.get_seq_mapping(db, [question_id])
        question = db_question.to_dict(host.get_active_version_code())
        question['question_references'] = host.reference_payloads(db, [db_question]).get(question_id, [])
        question['version_code'] = host.get_active_version_code()
        question['active_version_code'] = host.get_active_version_code()
        question['seq_num'] = seq_map.get(question_id)
        return {'status': 'success', 'question': question}
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        print(f'[Question Write] Post-commit {operation} response degraded (type={type(exc).__name__}).')
        return {'status': 'success', 'question': {'id': question_id}}


def prepare_question_assets(host, content: 'str', answer_markdown: 'str', image_paths: 'str', content_tikz_assets: 'host.Optional[str]', tikz_reference_image_path: 'str', answer_tikz_assets: 'str', tikz_code: 'str'=None, *, review: 'str'=None, promotion_log: 'list[tuple[host.Path, host.Path]]', path_map: 'dict[str, str] | None'=None) -> 'tuple[str, str, list[str], str, str, list[dict[str, str]], list[dict[str, str]]]':
    """Promote and validate all visible and AI-only assets in one policy path."""
    parsed_img_paths = host.json.loads(image_paths) if image_paths else []
    if not isinstance(parsed_img_paths, list):
        raise host.AssetSecurityError('image_paths 必须是插图路径数组。')
    parsed_img_paths.extend(host.embedded_question_assets(review))
    parsed_img_paths.extend(host.structured_question_assets(content_tikz_assets, answer_tikz_assets, legacy_reference=tikz_reference_image_path))
    replacements: dict[str, str] = {}
    content, answer_markdown, parsed_img_paths = host.promote_question_temp_assets(content, answer_markdown, parsed_img_paths, promotion_log=promotion_log, path_map=replacements)
    if path_map is not None:
        path_map.update(replacements)
    content_tikz_assets = host.rewrite_structured_asset_paths(content_tikz_assets, replacements)
    answer_tikz_assets = host.rewrite_structured_asset_paths(answer_tikz_assets, replacements)
    tikz_reference_image_path = replacements.get(tikz_reference_image_path, tikz_reference_image_path)
    parsed_img_paths = host.normalize_upload_asset_references(parsed_img_paths, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL)
    parsed_answer_tikz_assets = host.normalize_answer_tikz_assets(answer_tikz_assets, allowed_image_paths=parsed_img_paths, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL)
    if content_tikz_assets is None:
        parsed_content_tikz_assets: list[dict[str, str]] = []
        parsed_tikz_code = str(tikz_code or '').strip()
        parsed_tikz_reference_image_path = host.normalize_optional_upload_asset_reference(tikz_reference_image_path, allowed_image_paths=parsed_img_paths, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL)
    else:
        parsed_content_tikz_assets = host.normalize_content_tikz_assets(content_tikz_assets, allowed_image_paths=parsed_img_paths, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL)
        first_content_asset = parsed_content_tikz_assets[0] if parsed_content_tikz_assets else {}
        parsed_tikz_code = str(first_content_asset.get('tikz_code') or '')
        parsed_tikz_reference_image_path = str(first_content_asset.get('reference_image_path') or '')
    return (content, answer_markdown, parsed_img_paths, parsed_tikz_code, parsed_tikz_reference_image_path, parsed_content_tikz_assets, parsed_answer_tikz_assets)


def build_prepared_question_fingerprint(host, *, content: 'str', answer_markdown: 'str', question_type: 'str', image_paths: 'list[str]', content_tikz_assets: 'list[dict[str, str]]', answer_tikz_assets: 'list[dict[str, str]]', tikz_code: 'str', tikz_reference_image_path: 'str', review: 'str'=None):
    hidden_references = {str(tikz_reference_image_path or '').strip()}
    for asset in [*content_tikz_assets, *answer_tikz_assets]:
        if isinstance(asset, dict):
            hidden_references.add(str(asset.get('reference_image_path') or '').strip())
    hidden_references.discard('')
    registered_visible_paths = [path for path in image_paths if path not in hidden_references]
    visible_paths = host.select_visible_question_images(content, answer_markdown, registered_visible_paths, content_tikz_assets, review=review)
    return host.build_question_fingerprint(host.QuestionDuplicateInput(content=content, answer_markdown=answer_markdown, question_type=question_type, visible_image_signatures=host.build_visible_image_signatures(visible_paths, uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL), tikz_signatures=host.build_tikz_signatures(content_tikz_assets, tikz_code), answer_asset_signatures=host.build_visible_image_signatures(host.select_answer_images(answer_markdown, image_paths, answer_tikz_assets), uploads_dir=host.UPLOAD_DIR, url_prefix=host.UPLOAD_DIR_REL) + host.build_tikz_signatures(answer_tikz_assets)))


def duplicate_review_required_response(host, db: 'host.Session', *, fingerprint, question_ids: 'list[int]', message: 'str', code: 'str'=None):
    questions = db.query(host.Question).filter(host.Question.id.in_(question_ids)).all()
    seq_map = host.get_seq_mapping(db, question_ids)
    return host.JSONResponse(status_code=409, content={'status': 'error', 'code': code, 'message': message, 'snapshot_hash': fingerprint.content_revision_hash, 'candidates': [{'id': question.id, 'seq_num': seq_map.get(question.id), 'content': str(question.content or '')[:500], 'content_truncated': len(str(question.content or '')) > 500, 'source': question.source or '', 'question_type': question.question_type or '', 'image_paths': host._prompt_visible_image_paths(question)[:4]} for question in questions]})
