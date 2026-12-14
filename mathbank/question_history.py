"""Editor revisions. No separate restore writer: old content goes through ordinary PUT."""

import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm.attributes import set_committed_value

from mathbank.database import Question, QuestionRevision


PAGE_SIZE = 20


def validate_snapshot_fields(question):
    """Never freeze the empty fallbacks used to display damaged legacy fields."""
    from mathbank.question_assets import structured_question_assets
    from mathbank.image_layout import normalize_image_layouts
    try:
        paths = json.loads(question._image_paths or '[]')
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise ValueError
        structured_question_assets(question._content_tikz_assets, question._answer_tikz_assets)
        normalize_image_layouts(question._image_layouts or '{}', question.content)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError('原题配图记录损坏，无法保存快照。请检查备份。') from exc


def _digest(payload):
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def save_previous_revision(db, question, expected_revision, version_code, expected_created_at=None):
    """Reserve a version and retain the prior state in the caller's transaction."""
    old = question.revision
    if expected_revision is None:
        # Legacy API clients lack a baseline; still guard the transaction's own read.
        expected_revision = old
    created_at = question.created_at.isoformat() + 'Z' if question.created_at else None
    replaced = expected_created_at is not None and expected_created_at != created_at
    if replaced or expected_revision != old or db.execute(
        update(Question).where(Question.id == question.id, Question.revision == old)
        .values(revision=old + 1).execution_options(synchronize_session=False)
    ).rowcount != 1:
        raise HTTPException(409, detail={
            'code': 'question_revision_conflict',
            'message': '题目已被修改。请保留当前草稿，重新载入并对比后再保存。',
        })
    validate_snapshot_fields(question)
    snapshot = question.editor_snapshot(version_code)
    snapshot['version_code'] = version_code
    # Preserve hidden references separately from the visible images sent to the editor.
    payload = {'question': snapshot, 'stored_images': question.image_paths}
    payload['digest'] = _digest(payload)
    db.add(QuestionRevision(question_id=question.id, revision=old,
                            snapshot_json=json.dumps(payload, ensure_ascii=False, allow_nan=False)))
    set_committed_value(question, 'revision', old + 1)


def decode_revision(raw, question_id, revision):
    snapshot = json.loads(raw)
    if (not isinstance(snapshot, dict) or not isinstance(snapshot.get('question'), dict)
            or not isinstance(snapshot.get('stored_images'), list)
            or not isinstance(snapshot['question'].get('content'), str)
            or snapshot['question'].get('id') != question_id
            or snapshot['question'].get('revision') != revision
            or snapshot.pop('digest', None) != _digest(snapshot)):
        raise ValueError('题目历史记录损坏')
    return snapshot


def read_history(db, question_id, before_revision=None):
    if not db.scalar(select(Question.id).where(Question.id == question_id)):
        raise HTTPException(404, detail='未找到对应的题目')
    stmt = select(QuestionRevision).where(QuestionRevision.question_id == question_id)
    if before_revision is not None:
        stmt = stmt.where(QuestionRevision.revision < before_revision)
    rows = db.scalars(stmt.order_by(QuestionRevision.revision.desc()).limit(PAGE_SIZE + 1)).all()
    try:
        records = [{'revision': row.revision, 'created_at': row.created_at.isoformat() + 'Z',
                    'question': decode_revision(row.snapshot_json, question_id, row.revision)['question']}
                   for row in rows[:PAGE_SIZE]]
    except (ValueError, TypeError) as exc:
        raise HTTPException(500, detail='无法读取题目历史，请检查备份。') from exc
    return {'status': 'success', 'data': records, 'has_more': len(rows) > PAGE_SIZE}
