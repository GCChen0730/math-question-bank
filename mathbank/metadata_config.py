"""Metadata config —— 由 main.py 迁入的领域实现。

函数签名保持不变；对 main 命名空间的全局引用经 ``host``（即 main 模块）
晚绑定，保证 ``monkeypatch main.X`` 的测试语义继续生效。
"""



# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def heal_database_curriculum_names(host):
    """Normalize proven book aliases without deleting stored knowledge labels.

    Historical imports may use chapter-level or custom labels, and a mirror can
    belong to another textbook version.  Absence from the current preset is not
    evidence that a stored label is invalid.  Startup must preserve those values;
    classification changes belong to an explicit user edit or reviewed migration.
    """
    from mathbank.database import SessionLocal
    db = SessionLocal()
    try:
        mappings = {'选择性必修一': '选修一', '选择性必修二': '选修二', '选择性必修三': '选修三', '必修第一册': '必修一', '必修第二册': '必修二', '必修第三册': '必修三', '必修第四册': '必修四'}
        updated_questions = 0
        for old, new in mappings.items():
            res = db.query(host.Question).filter(host.Question.category_compulsory == old).update({host.Question.category_compulsory: new}, synchronize_session=False)
            updated_questions += res
        updated_mappings = 0
        for old, new in mappings.items():
            res = db.query(host.QuestionCurriculum).filter(host.QuestionCurriculum.compulsory == old).update({host.QuestionCurriculum.compulsory: new}, synchronize_session=False)
            updated_mappings += res
        if updated_questions > 0 or updated_mappings > 0:
            db.commit()
            print(f'[Self-Healing DB] Migrated book aliases for {updated_questions} questions and {updated_mappings} mappings; preserved all knowledge labels.')
    except Exception as e:
        db.rollback()
        print(f'[Self-Healing DB Error] Failed to run database book names migration: {e}')
    finally:
        db.close()


def curriculum_filter_expression(host, compulsory=None, chapter=None, knowledge=None, *, include_sub_knowledge=None, version_code=None):
    """Filter only the stored single-value classification, preserving relations."""
    if include_sub_knowledge:
        raise host.HTTPException(status_code=400, detail='细分关系仅作为历史证据保留，请使用原单值小节筛选')
    fields = {'compulsory': compulsory, 'chapter': chapter, 'knowledge': knowledge}
    fields = {field: value for field, value in fields.items() if value}
    if not fields:
        return None
    return host.and_(*(getattr(host.Question, f'category_{field}') == value for field, value in fields.items()))


def apply_curriculum_filters(host, query, compulsory=None, chapter=None, knowledge=None, *, include_sub_knowledge=None, sub_knowledge=None, sub_knowledge_mode=None, version_code=None):
    expression = host.curriculum_filter_expression(compulsory, chapter, knowledge, include_sub_knowledge=include_sub_knowledge, version_code=version_code)
    if expression is not None:
        query = query.filter(expression)
    if sub_knowledge_mode not in {'any', 'all'}:
        raise host.HTTPException(status_code=400, detail='细分知识点筛选模式必须是 any 或 all')
    paths = host.normalize_sub_knowledge(sub_knowledge if sub_knowledge is not None else [])
    if paths:
        raise host.HTTPException(status_code=400, detail='细分关系仅作为历史证据保留，请使用原单值小节筛选')
    return query


def require_expected_curriculum_version(host, expected_version_code):
    if expected_version_code is not None:
        expected = str(expected_version_code).strip().upper()
        if expected != host.get_active_version_code():
            raise host.HTTPException(status_code=409, detail='教材版本已切换，请重新载入分类后保存')


def serialize_curriculum_write(host, function):
    """Bind a synchronous question write to one active textbook version."""

    @host.wraps(function)
    def serialized(*args, **kwargs):
        with host._METADATA_SAVE_LOCK:
            return function(*args, **kwargs)
    return serialized


def get_current_curriculum(host):
    return host.METADATA_CACHE.get('curriculum', host.RENJIAO_A_CURRICULUM)


def load_or_init_metadata(host):
    global METADATA_CACHE
    default_metadata = host.build_default_metadata('A')
    host.os.makedirs(host.os.path.dirname(host.METADATA_FILE), exist_ok=True)
    if host.os.path.exists(host.METADATA_FILE):
        try:
            with open(host.METADATA_FILE, 'r', encoding='utf-8') as f:
                loaded = host.json.load(f)
                if isinstance(loaded, dict) and 'question_types' in loaded and ('difficulties' in loaded) and ('curriculum' in loaded):
                    modified = False
                    has_normal = any((d.get('value') == 'normal' for d in loaded.get('difficulties', [])))
                    if not has_normal:
                        loaded['difficulties'].insert(1, {'value': 'normal', 'label': '常规题', 'color': 'text-blue-600 bg-blue-50 border-blue-200'})
                        modified = True
                    curriculum = loaded.get('curriculum', {})
                    mappings = {'选择性必修一': '选修一', '选择性必修二': '选修二', '选择性必修三': '选修三', '必修第一册': '必修一', '必修第二册': '必修二', '必修第三册': '必修三', '必修第四册': '必修四'}
                    new_curriculum = {}
                    for comp, chapters in curriculum.items():
                        mapped_comp = mappings.get(comp, comp)
                        if mapped_comp != comp:
                            modified = True
                        new_curriculum[mapped_comp] = chapters
                    if modified:
                        loaded['curriculum'] = new_curriculum
                        try:
                            host.write_private_text_atomic(host.METADATA_FILE, host.json.dumps(loaded, ensure_ascii=False, indent=2))
                            print(f'[Metadata Self-Heal] Upgraded {host.METADATA_FILE} with simplified book names and normal difficulty.')
                        except Exception as e:
                            print(f'[Metadata Self-Heal Error] Failed to write updated metadata: {e}')
                    host.METADATA_CACHE = loaded
                    print(f'[Metadata] Loaded custom metadata from {host.METADATA_FILE}')
                    return
        except Exception as e:
            print(f'[Metadata Warning] Error loading {host.METADATA_FILE}: {e}. Overwriting with default.')
    try:
        host.write_private_text_atomic(host.METADATA_FILE, host.json.dumps(default_metadata, ensure_ascii=False, indent=2))
        print(f'[Metadata] Initialized default metadata at {host.METADATA_FILE}')
    except Exception as e:
        print(f'[Metadata Error] Could not write default metadata: {e}')
    host.METADATA_CACHE = default_metadata


def get_active_version_code(host) -> 'str':
    return host.detect_curriculum_version(host.METADATA_CACHE)


def route_chapter(host, comp: 'str', chap: 'str', know: 'str', target: 'str', *, target_curriculum=None, routing_index=None, point_codes=None) -> 'tuple[str, str, str]':
    """Route only through exact directories and verified shared point paths."""
    if routing_index is None:
        if target_curriculum is None:
            if target == host.get_active_version_code():
                target_curriculum = host.METADATA_CACHE.get('curriculum', {})
            else:
                try:
                    target_curriculum = host.load_curriculum(target)
                except ValueError:
                    return ('', '', '')
        routing_index = host.build_curriculum_routing_index([], host.get_active_version_code(), target, target_curriculum)
    return host.route_curriculum_location(comp, chap, know, routing_index, point_codes=point_codes)


def _save_metadata_config(host, payload: 'dict', background_tasks: 'host.BackgroundTasks', db: 'host.Session'):
    global METADATA_CACHE
    if not isinstance(payload, dict):
        raise host.HTTPException(status_code=400, detail='请求 Payload 格式错误')
    for field in ['question_types', 'difficulties', 'curriculum']:
        if field not in payload:
            raise host.HTTPException(status_code=400, detail=f"元数据配置缺少核心字段: '{field}'")
    if not isinstance(payload['question_types'], list) or not isinstance(payload['difficulties'], list):
        raise host.HTTPException(status_code=400, detail='question_types 或 difficulties 必须是数组列表')
    if not isinstance(payload['curriculum'], dict):
        raise host.HTTPException(status_code=400, detail='curriculum 必须是字典对象')
    try:
        target_version = host.detect_curriculum_version(payload)
    except ValueError as exc:
        raise host.HTTPException(status_code=400, detail=str(exc)) from exc
    payload = {**payload, 'curriculum_version': target_version}
    old_metadata = host.METADATA_CACHE
    metadata_path = host.Path(host.METADATA_FILE)
    old_file_contents = metadata_path.read_text(encoding='utf-8') if metadata_path.exists() else None
    file_replaced = False
    transaction_committed = False
    switch_summary = None
    try:
        source_version = host.get_active_version_code()
        if source_version != target_version:
            locations = db.query(host.Question.id, host.Question.category_compulsory, host.Question.category_chapter, host.Question.category_knowledge).all()
            mirrors = {(row.question_id, row.version_code): row for row in db.query(host.QuestionCurriculum).filter(host.QuestionCurriculum.version_code.in_((source_version, target_version))).all()}
            missing_ids = {row.id for row in locations if (row.id, target_version) not in mirrors}
            codes_by_question = {}
            if missing_ids:
                for question_id, point_code in db.query(host.QuestionKnowledgePoint.question_id, host.QuestionKnowledgePoint.point_code).filter(host.QuestionKnowledgePoint.role == 'main').all():
                    if question_id in missing_ids:
                        codes_by_question.setdefault(question_id, []).append(point_code)
                catalog_paths = [{'point_code': row.point_code, **row.to_dict()} for row in db.query(host.KnowledgePointCurriculum).filter(host.KnowledgePointCurriculum.version_code.in_((source_version, target_version))).all()]
                from mathbank.knowledge_points import get_curriculum_ancestors
                routing_index = host.build_curriculum_routing_index(catalog_paths, source_version, target_version, payload['curriculum'], target_ancestors=get_curriculum_ancestors(target_version))
            switch_summary = {'source_version': source_version, 'target_version': target_version, 'restored_existing': len(locations) - len(missing_ids), 'created': 0, 'section': 0, 'chapter': 0, 'unclassified': 0, 'preserved_source_mirrors': 0}
            source_snapshots = []
            for question in locations:
                source_map = mirrors.get((question.id, source_version))
                if source_map is None:
                    source_location = (question.category_compulsory, question.category_chapter, question.category_knowledge)
                    source_snapshots.append({'question_id': question.id, 'version_code': source_version, **dict(zip(('compulsory', 'chapter', 'knowledge'), source_location))})
                    switch_summary['preserved_source_mirrors'] += 1
                else:
                    source_location = (source_map.compulsory, source_map.chapter, source_map.knowledge)
                if question.id not in missing_ids:
                    continue
                new_comp, new_chap, new_know = host.route_chapter(*source_location, target_version, routing_index=routing_index, point_codes=codes_by_question.get(question.id, ()))
                db.add(host.QuestionCurriculum(question_id=question.id, version_code=target_version, compulsory=new_comp, chapter=new_chap, knowledge=new_know))
                switch_summary['created'] += 1
                switch_summary['section' if new_know else 'chapter' if new_chap else 'unclassified'] += 1
            if source_snapshots:
                db.execute(host.QuestionCurriculum.__table__.insert(), source_snapshots)
        from sqlalchemy import text
        db.flush()
        db.execute(text('\n            UPDATE questions \n            SET category_compulsory = (SELECT compulsory FROM question_curriculums WHERE question_id = questions.id AND version_code = :v),\n                category_chapter = (SELECT chapter FROM question_curriculums WHERE question_id = questions.id AND version_code = :v),\n                category_knowledge = (SELECT knowledge FROM question_curriculums WHERE question_id = questions.id AND version_code = :v)\n            WHERE EXISTS (SELECT 1 FROM question_curriculums WHERE question_id = questions.id AND version_code = :v)\n        '), {'v': target_version})
        host.write_private_text_atomic(metadata_path, host.json.dumps(payload, ensure_ascii=False, indent=2))
        file_replaced = True
        db.commit()
        transaction_committed = True
    except Exception as e:
        db.rollback()
        if not transaction_committed:
            host.METADATA_CACHE = old_metadata
        if file_replaced and (not transaction_committed):
            try:
                if old_file_contents is None:
                    metadata_path.unlink(missing_ok=True)
                else:
                    host.write_private_text_atomic(metadata_path, old_file_contents)
            except OSError as restore_error:
                print(f'[Metadata] Failed to restore metadata after DB rollback (type={type(restore_error).__name__}).')
        raise host.HTTPException(status_code=500, detail=f'保存元数据失败: {str(e)}')
    host.METADATA_CACHE = payload
    print(f'[Metadata] Saved new custom metadata to {host.METADATA_FILE} (Detected version: {target_version})')
    host.schedule_database_export(background_tasks, operation='save_metadata')
    return {'status': 'success', 'message': '元数据配置保存成功！', 'curriculum_version': target_version, 'classification_switch': switch_summary}
