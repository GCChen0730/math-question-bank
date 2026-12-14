"""FastAPI routes for the questions api domain (migrated from main.py).

Handler signatures are unchanged (FastAPI dependency injection keeps working);
inside the bodies, every reference to the main module namespace resolves through
the live ``_host`` binding so ``monkeypatch main.X`` interception is preserved.
"""
from fastapi import APIRouter
from fastapi import BackgroundTasks
from fastapi import Depends
from fastapi import Form
from typing import List
from typing import Optional
from fastapi import Query
from sqlalchemy.orm import Session
from mathbank.database import get_db
from mathbank.document_project_import import project_import_guard

from mathbank.asset_lifecycle import serialize_asset_lifecycle

def serialize_curriculum_write(function):
    # Decorator shim: the impl lives in metadata_config with a ``host``
    # first parameter; resolve the partially-initialised main module at
    # decoration time (functools.wraps is imported before this module).
    import sys
    from mathbank import metadata_config
    return metadata_config.serialize_curriculum_write(sys.modules["main"], function)


router = APIRouter()
_host = None

def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host

@router.get('/api/questions')
def list_questions(q: str=None, search: str=None, search_rule: Optional[List[str]]=Query(None), compulsory: str=None, category_compulsory: str=None, chapter: str=None, category_chapter: str=None, knowledge: str=None, category_knowledge: str=None, include_sub_knowledge: bool=False, sub_knowledge: Optional[List[str]]=Query(None), sub_knowledge_mode: str='any', knowledge_point_codes: Optional[List[str]]=Query(None), knowledge_point_mode: str='any', knowledge_point_role: str='main', knowledge_point_status: str='all', knowledge_point_unlabeled: bool=False, qtype: str=None, question_type: str=None, difficulty: str=None, source: str=None, quality: str=None, page: Optional[int]=None, page_size: int=20, sort: str='desc', db: Session=Depends(get_db)):
    search_q = q or search
    comp_val = compulsory or category_compulsory
    chap_val = chapter or category_chapter
    know_val = knowledge or category_knowledge
    type_val = qtype or question_type
    with _host._METADATA_SAVE_LOCK:
        read_snapshot = _host.QuestionReadSnapshot(db)
        active_version = _host.get_active_version_code()
    try:
        query = db.query(_host.Question)
        if page is not None:
            query = query.options(*_host.question_summary_load_options())
        else:
            query = query.options(_host.selectinload(_host.Question.curriculum_mappings).selectinload(_host.QuestionCurriculum.sub_knowledge_rows), _host.selectinload(_host.Question.knowledge_points))
        from mathbank.question_ordering import library_list_order
        from mathbank.question_search import apply_question_search, apply_question_search_rules, decode_question_search_rule, MAX_SEARCH_RULES
        from mathbank.question_search import apply_quality_filter
        query = apply_question_search(query, search_q, order_plan=read_snapshot.order_plan)
        try:
            query = apply_quality_filter(query, quality)
            if search_rule and len(search_rule) > MAX_SEARCH_RULES:
                raise ValueError(f'最多可添加 {MAX_SEARCH_RULES} 条关键词条件')
            query = apply_question_search_rules(query, [decode_question_search_rule(rule) for rule in search_rule or []])
            paths = [_host.json.loads(path) for path in sub_knowledge or []]
            query = _host.apply_curriculum_filters(query, comp_val, chap_val, know_val, include_sub_knowledge=include_sub_knowledge, sub_knowledge=paths, sub_knowledge_mode=sub_knowledge_mode)
            query = _host.apply_knowledge_point_filters(query, knowledge_point_codes or [], match_mode=knowledge_point_mode, role_scope=knowledge_point_role, status_scope=knowledge_point_status, unlabeled=knowledge_point_unlabeled)
        except (ValueError, TypeError) as exc:
            raise _host.HTTPException(status_code=400, detail=str(exc)) from exc
        if type_val:
            query = query.filter(_host.Question.question_type == type_val)
        if difficulty:
            query = query.filter(_host.Question.difficulty == difficulty)
        if source:
            query = query.filter(_host.Question.source.contains(source, autoescape=True))
        descending = str(sort).lower() != 'asc'
        if page is not None:
            result = _host.page_questions(query, read_snapshot, page=page, page_size=page_size, descending=descending, single_scan=bool(search_rule or str(search_q or '').strip()))
            questions = result.items
        else:
            questions = query.order_by(*library_list_order(db, descending=descending, order_plan=read_snapshot.order_plan)).all()
        refs_by_id = _host.reference_payloads(db, questions, read_snapshot=read_snapshot)
        seq_map = read_snapshot.sequences([item.id for item in questions])
        items = [{**item.to_summary_dict(active_version, compact_knowledge_points=page is not None), 'question_references': refs_by_id.get(item.id, []), 'seq_num': seq_map.get(item.id), 'version_code': active_version, 'active_version_code': active_version} for item in questions]
        if page is None:
            return items
        return {'items': items, 'total': result.total, 'page': result.page, 'page_size': result.page_size, 'total_pages': result.total_pages}
    finally:
        read_snapshot.close()

@router.post('/api/questions/check-duplicates')
def check_question_duplicates(payload: dict, db: Session=Depends(get_db)):
    return _host.question_duplicate_service.check_question_duplicates(_host.sys.modules[_host.__name__], payload, db)

@router.get('/api/questions/association-candidates')
def list_association_candidates(q: str='', page: int=Query(1, ge=1), page_size: int=Query(20, ge=1), exclude_id: Optional[int]=Query(None, ge=1), seq_num: Optional[int]=Query(None, ge=1), question_id: Optional[int]=Query(None, ge=1), db: Session=Depends(get_db)):
    result = _host.find_association_candidates(db, q=q, page=page, page_size=page_size, exclude_id=exclude_id, seq_num=seq_num, question_id=question_id)
    sequences = _host.get_seq_mapping(db, [item['id'] for item in result['items']])
    for item in result['items']:
        item['seq_num'] = sequences.get(item['id'])
    return result

@router.get('/api/questions/{question_id}/history')
def question_history(question_id: int, before_revision: Optional[int] = Query(None, ge=1, le=9223372036854775807),
                     db: Session = Depends(get_db)):
    from mathbank.question_history import read_history
    return read_history(db, question_id, before_revision)


@router.get('/api/questions/{question_id}')
def get_question(question_id: int, db: Session=Depends(get_db)):
    q = db.query(_host.Question).filter(_host.Question.id == question_id).first()
    if not q:
        raise _host.HTTPException(status_code=404, detail='未找到对应的题目')
    seq_map = _host.get_seq_mapping(db, [q.id])
    q_dict = q.to_dict(_host.get_active_version_code())
    q_dict['question_references'] = _host.reference_payloads(db, [q]).get(q.id, [])
    q_dict['version_code'] = _host.get_active_version_code()
    q_dict['active_version_code'] = _host.get_active_version_code()
    q_dict['curriculum_mappings'] = [mapping.to_dict() for mapping in q.curriculum_mappings]
    q_dict['seq_num'] = seq_map.get(q.id)
    return q_dict

@router.post('/api/questions')
@serialize_asset_lifecycle
@serialize_curriculum_write
@project_import_guard(lambda: _host.DOCUMENT_PROJECTS)
def create_question(background_tasks: BackgroundTasks, content: str=Form(...), question_type: str=Form(...), category_compulsory: str=Form(''), category_chapter: str=Form(''), category_knowledge: str=Form(''), sub_knowledge: str=Form('[]'), knowledge_points: Optional[str]=Form(None), expected_version_code: Optional[str]=Form(None), difficulty: str=Form(...), source: str=Form(''), answer_markdown: str=Form(''), review: str=Form(''), tikz_code: str=Form(''), content_tikz_assets: Optional[str]=Form(None), tikz_reference_image_path: str=Form(''), answer_tikz_assets: str=Form('[]'), figure_align: str=Form('right'), figure_align_custom: bool=Form(False), figure_size: str=Form('auto'), image_layouts: str=Form('{}'), tags: str=Form(''), related_question_id: str=Form(''), image_paths: str=Form('[]'), duplicate_snapshot_hash: str=Form(''), duplicate_override: str=Form(''), import_project_id: str=Form(''), import_card_id: str=Form(''), import_draft_revision: Optional[int]=Form(None), db: Session=Depends(get_db)):
    return _host.question_write.create_question(_host.sys.modules[_host.__name__], background_tasks=background_tasks, content=content, question_type=question_type, category_compulsory=category_compulsory, category_chapter=category_chapter, category_knowledge=category_knowledge, sub_knowledge=sub_knowledge, knowledge_points=knowledge_points, expected_version_code=expected_version_code, difficulty=difficulty, source=source, answer_markdown=answer_markdown, review=review, tikz_code=tikz_code, content_tikz_assets=content_tikz_assets, tikz_reference_image_path=tikz_reference_image_path, answer_tikz_assets=answer_tikz_assets, figure_align=figure_align, figure_align_custom=figure_align_custom, figure_size=figure_size, image_layouts=image_layouts, tags=tags, related_question_id=related_question_id, image_paths=image_paths, duplicate_snapshot_hash=duplicate_snapshot_hash, duplicate_override=duplicate_override, import_project_id=import_project_id, import_card_id=import_card_id, import_draft_revision=import_draft_revision, db=db)

@router.put('/api/questions/{question_id}')
@serialize_asset_lifecycle
@serialize_curriculum_write
def update_question(question_id: int, background_tasks: BackgroundTasks, content: str=Form(...), question_type: str=Form(...), category_compulsory: str=Form(''), category_chapter: str=Form(''), category_knowledge: str=Form(''), sub_knowledge: Optional[str]=Form(None), knowledge_points: Optional[str]=Form(None), expected_version_code: Optional[str]=Form(None), difficulty: str=Form(...), source: str=Form(''), answer_markdown: str=Form(''), review: str=Form(''), tikz_code: str=Form(''), content_tikz_assets: Optional[str]=Form(None), tikz_reference_image_path: str=Form(''), answer_tikz_assets: str=Form('[]'), figure_align: str=Form('right'), figure_align_custom: Optional[bool]=Form(None), figure_size: Optional[str]=Form(None), image_layouts: Optional[str]=Form(None), tags: str=Form(''), related_question_id: str=Form(''), image_paths: str=Form('[]'), duplicate_snapshot_hash: str=Form(''), duplicate_override: str=Form(''), expected_revision: Optional[int]=Form(None, ge=1, le=9223372036854775806), expected_created_at: Optional[str]=Form(None), db: Session=Depends(get_db)):
    return _host.question_write.update_question(_host.sys.modules[_host.__name__], expected_revision=expected_revision, expected_created_at=expected_created_at, question_id=question_id, background_tasks=background_tasks, content=content, question_type=question_type, category_compulsory=category_compulsory, category_chapter=category_chapter, category_knowledge=category_knowledge, sub_knowledge=sub_knowledge, knowledge_points=knowledge_points, expected_version_code=expected_version_code, difficulty=difficulty, source=source, answer_markdown=answer_markdown, review=review, tikz_code=tikz_code, content_tikz_assets=content_tikz_assets, tikz_reference_image_path=tikz_reference_image_path, answer_tikz_assets=answer_tikz_assets, figure_align=figure_align, figure_align_custom=figure_align_custom, figure_size=figure_size, image_layouts=image_layouts, tags=tags, related_question_id=related_question_id, image_paths=image_paths, duplicate_snapshot_hash=duplicate_snapshot_hash, duplicate_override=duplicate_override, db=db)

def _save_layout(db, question, align, size, expected_revision, expected_created_at, tasks, operation):
    from mathbank.question_history import save_previous_revision
    try:
        save_previous_revision(db, question, expected_revision, _host.get_active_version_code(), expected_created_at)
        question.figure_align = align
        question.figure_align_custom = True
        if size is not None:
            question.figure_size = size
        result = {'status': 'success', 'question_id': question.id, 'revision': question.revision,
                  'figure_align': align, 'figure_align_custom': True, 'figure_size': question.figure_size}
        db.commit()
    except _host.HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise _host.HTTPException(status_code=400, detail='插图排版保存失败，请刷新后重试。') from exc
    _host.schedule_database_export(tasks, operation=operation)
    return result


@router.post('/api/questions/{question_id}/figure_align')
@serialize_asset_lifecycle
@serialize_curriculum_write
def update_question_figure_align(question_id: int, background_tasks: BackgroundTasks, figure_align: str=Form('right'),
                                 expected_revision: Optional[int]=Form(None, ge=1), expected_created_at: Optional[str]=Form(None),
                                 db: Session=Depends(get_db)):
    db_question = db.query(_host.Question).filter(_host.Question.id == question_id).first()
    if not db_question:
        raise _host.HTTPException(status_code=404, detail='未找到对应的题目')
    if figure_align not in _host.FIGURE_ALIGN_VALUES:
        figure_align = 'right'
    return _save_layout(db, db_question, figure_align, None, expected_revision, expected_created_at,
                        background_tasks, 'update_figure_align')

@router.post('/api/questions/{question_id}/figure_layout')
@serialize_asset_lifecycle
@serialize_curriculum_write
def update_question_figure_layout(question_id: int, background_tasks: BackgroundTasks, figure_align: str=Form(...),
                                  figure_size: str=Form(...), expected_revision: Optional[int]=Form(None, ge=1),
                                  expected_created_at: Optional[str]=Form(None), db: Session=Depends(get_db)):
    db_question = db.query(_host.Question).filter(_host.Question.id == question_id).first()
    if not db_question:
        raise _host.HTTPException(status_code=404, detail='未找到对应的题目')
    if figure_align not in _host.FIGURE_ALIGN_VALUES:
        raise _host.HTTPException(status_code=400, detail='无效的插图排版位置')
    figure_size = str(figure_size or '').strip()
    if figure_size not in _host.FIGURE_SIZE_VALUES:
        raise _host.HTTPException(status_code=400, detail='无效的插图尺寸')
    return _save_layout(db, db_question, figure_align, figure_size, expected_revision, expected_created_at,
                        background_tasks, 'update_figure_layout')

@router.get('/api/questions/{question_id}/associated')
def get_associated_questions(question_id: int, db: Session=Depends(get_db)):
    q = db.query(_host.Question.id, _host.Question.association_group_id).filter(_host.Question.id == question_id).first()
    if not q:
        raise _host.HTTPException(status_code=404, detail='未找到题目')
    grp = q.association_group_id
    if not grp or grp.strip() == '':
        return []
    associated = db.query(_host.Question).options(*_host.question_summary_load_options()).filter(_host.Question.association_group_id == grp, _host.Question.id != question_id).all()
    seq_map = _host.get_seq_mapping(db, [item.id for item in associated])
    refs_by_id = _host.reference_payloads(db, associated)
    return [{**item.to_summary_dict(_host.get_active_version_code(), compact_knowledge_points=True), 'question_references': refs_by_id.get(item.id, []), 'seq_num': seq_map.get(item.id)} for item in associated]

@router.post('/api/questions/{question_id}/associate')
def associate_questions_endpoint(background_tasks: BackgroundTasks, question_id: int, target_id: int=Form(...), db: Session=Depends(get_db)):
    q1 = db.query(_host.Question).filter(_host.Question.id == question_id).first()
    q2 = db.query(_host.Question).filter(_host.Question.id == target_id).first()
    if not q1 or not q2:
        raise _host.HTTPException(status_code=404, detail='未找到对应题目')
    if q1.id == q2.id:
        raise _host.HTTPException(status_code=400, detail='不能自己和自己关联')
    g1 = q1.association_group_id
    g2 = q2.association_group_id
    try:
        if not g1 and (not g2):
            new_grp = str(_host.uuid.uuid4())
            q1.association_group_id = new_grp
            q2.association_group_id = new_grp
        elif g1 and (not g2):
            q2.association_group_id = g1
        elif not g1 and g2:
            q1.association_group_id = g2
        elif g1 != g2:
            db.query(_host.Question).filter(_host.Question.association_group_id == g1).update({_host.Question.association_group_id: g2}, synchronize_session=False)
            q1.association_group_id = g2
        db.commit()
        _host.schedule_database_export(background_tasks, operation='associate_questions')
        return {'status': 'success', 'message': '关联成功'}
    except Exception as e:
        db.rollback()
        raise _host.HTTPException(status_code=400, detail='关联失败，请刷新后重试。') from e

@router.delete('/api/questions/{question_id}/associated')
def remove_association(question_id: int, background_tasks: BackgroundTasks, db: Session=Depends(get_db)):
    """Remove a question from its association group (bidirectional)."""
    q = db.query(_host.Question).filter(_host.Question.id == question_id).first()
    if not q:
        raise _host.HTTPException(status_code=404, detail='未找到题目')
    grp = q.association_group_id
    if not grp or grp.strip() == '':
        return {'status': 'success', 'message': '该题目无关联关系'}
    try:
        q.association_group_id = ''
        remaining = db.query(_host.Question).filter(_host.Question.association_group_id == grp, _host.Question.id != question_id).all()
        if len(remaining) == 1:
            remaining[0].association_group_id = ''
        db.commit()
        _host.schedule_database_export(background_tasks, operation='remove_association')
        return {'status': 'success', 'message': '已成功解除所有关联'}
    except Exception as e:
        db.rollback()
        raise _host.HTTPException(status_code=400, detail='解除关联失败，请刷新后重试。') from e
