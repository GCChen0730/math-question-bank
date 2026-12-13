"""FastAPI routes for the knowledge api domain (migrated from main.py).

Handler signatures are unchanged (FastAPI dependency injection keeps working);
inside the bodies, every reference to the main module namespace resolves through
the live ``_host`` binding so ``monkeypatch main.X`` interception is preserved.
"""
from fastapi import APIRouter
from fastapi import BackgroundTasks
from fastapi import Depends
from typing import Optional
from sqlalchemy.orm import Session
from mathbank.database import get_db



router = APIRouter()
_host = None

def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host

@router.get('/api/knowledge-points')
def knowledge_point_catalog(q: str='', version_code: Optional[str]=None, compulsory: str='', chapter: str='', knowledge: str='', limit: int=700, offset: int=0, db: Session=Depends(get_db)):
    try:
        return _host.list_catalog(db, version_code=version_code or _host.get_active_version_code(), q=q, compulsory=compulsory, chapter=chapter, knowledge=knowledge, limit=limit, offset=offset)
    except (ValueError, TypeError) as exc:
        raise _host.HTTPException(status_code=400, detail=str(exc)) from exc

@router.post('/api/knowledge-points')
def create_knowledge_point(payload: dict, background_tasks: BackgroundTasks, db: Session=Depends(get_db)):
    _host.require_expected_curriculum_version(payload.get('expected_version_code'))
    try:
        result = _host.create_local_point(db, payload)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise _host.HTTPException(status_code=400, detail=f'创建知识点失败: {exc}') from exc
    _host.schedule_database_export(background_tasks, operation='create_knowledge_point')
    return result

@router.get('/api/config/metadata')
def get_metadata_config():
    return _host.METADATA_CACHE

@router.get('/api/config/sub-knowledge')
def get_sub_knowledge_config(compulsory: str=None, chapter: str=None, knowledge: str=None, db: Session=Depends(get_db)):
    version = _host.get_active_version_code()
    filters = {'compulsory': compulsory, 'chapter': chapter, 'knowledge': knowledge}
    paths = set()
    for comp, chapters in _host.get_current_curriculum().items():
        if not isinstance(chapters, dict):
            continue
        for chap, leaves in chapters.items():
            if not isinstance(leaves, list):
                continue
            for leaf in leaves:
                if isinstance(leaf, str) and leaf.strip():
                    paths.add((comp, chap, leaf))
    existing = set(db.query(_host.QuestionSubKnowledge.compulsory, _host.QuestionSubKnowledge.chapter, _host.QuestionSubKnowledge.knowledge).join(_host.QuestionCurriculum).filter(_host.QuestionCurriculum.version_code == version).all())
    paths.update(existing)

    def matching(path):
        return all((not value or path[index] == value for index, value in enumerate(filters.values())))

    def as_dict(path):
        return dict(zip(('compulsory', 'chapter', 'knowledge'), path))
    return {'version_code': version, 'sub_knowledge': [as_dict(path) for path in sorted(paths) if matching(path)], 'existing_sub_knowledge': [as_dict(path) for path in sorted(existing) if matching(path)]}

@router.get('/api/config/curriculum-presets/{version}')
def get_curriculum_preset_config(version: str):
    try:
        return _host.get_curriculum_preset(version)
    except ValueError as exc:
        raise _host.HTTPException(status_code=404, detail=str(exc)) from exc

@router.post('/api/config/metadata')
def save_metadata_config(payload: dict, background_tasks: BackgroundTasks, db: Session=Depends(get_db)):
    with _host._METADATA_SAVE_LOCK:
        return _host._save_metadata_config(payload, background_tasks, db)
