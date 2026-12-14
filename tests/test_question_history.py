"""File-backed revision, migration and asset regression tests."""
from contextlib import closing
import sqlite3
from pathlib import Path

from fastapi import HTTPException
from PIL import Image
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from mathbank import db_migrations as migrations
from mathbank.backup import create_full_backup, verify_full_backup, restore_full_backup
from mathbank.database import Base, Question, QuestionRevision, configure_sqlite_wal
from mathbank.question_history import save_previous_revision, read_history


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(migrations, 'SCHEMA_SNAPSHOT_DIR', tmp_path / 'snapshots')
    engine = create_engine(f"sqlite:///{tmp_path / 'library.db'}")
    try:
        assert configure_sqlite_wal(engine) == 'wal'
        Base.metadata.create_all(engine)
        migrations.migrate_database(engine)
        with Session(engine) as db:
            db.add(Question(content='Original', answer_markdown='A'))
            db.commit()
        yield engine
    finally:
        engine.dispose()


def test_stale_transaction_cannot_replace_newer_edit(library):
    with Session(library) as first, Session(library) as second:
        a, b = first.get(Question, 1), second.get(Question, 1)
        assert first.connection().connection.driver_connection is not second.connection().connection.driver_connection
        assert first.connection().exec_driver_sql('PRAGMA foreign_keys').scalar_one() == 1
        save_previous_revision(first, a, 1, 'A')
        a.content = 'winner'
        first.commit()
        with pytest.raises(HTTPException) as conflict:
            save_previous_revision(second, b, 1, 'A')
        assert conflict.value.status_code == 409
        second.rollback()
        assert b.revision == 2 and b.content == 'winner'
        save_previous_revision(second, b, 2, 'A')
        b.content = 'not committed'
        second.flush()
        second.rollback()
        assert b.revision == 2 and b.content == 'winner'
        assert [r['question']['content'] for r in read_history(second, 1)['data']] == ['Original']
        second.delete(b)
        second.commit()
        assert second.scalar(select(QuestionRevision)) is None


def test_upgrade_16_rollback_and_retry(library, monkeypatch):
    with library.begin() as conn:
        conn.exec_driver_sql('DROP TABLE question_revisions')
        conn.exec_driver_sql('ALTER TABLE questions DROP COLUMN revision')
        conn.exec_driver_sql('PRAGMA user_version=16')
    with monkeypatch.context() as patch:
        def fail(_conn):
            raise RuntimeError('interrupted')
        patch.setattr(migrations, '_validate_question_revisions', fail)
        with pytest.raises(RuntimeError, match='interrupted'):
            migrations.migrate_database(library)
    assert migrations.schema_version(library) == 16
    with library.connect() as conn:
        assert 'revision' not in {row[1] for row in conn.exec_driver_sql('PRAGMA table_info(questions)')}
    result = migrations.migrate_database(library)
    assert Path(result['backup']).is_file()
    with Session(library) as db:
        assert db.get(Question, 1).revision == 1
        assert not read_history(db, 1)['data']
    assert migrations.migrate_database(library)['backup'] is None


def test_corrupt_snapshot_rejected_by_history_and_backup(library, tmp_path):
    with Session(library) as db:
        question = db.get(Question, 1)
        save_previous_revision(db, question, 1, 'A')
        question.content = 'new'
        db.commit()
        prior = db.get(QuestionRevision, (1, 1))
        prior.snapshot_json = prior.snapshot_json.replace('Original', 'Modified')
        db.commit()
        with pytest.raises(HTTPException) as damaged:
            read_history(db, 1)
        assert damaged.value.status_code == 500
    library.dispose()
    with pytest.raises(RuntimeError, match='历史快照'):
        create_full_backup(output_dir=tmp_path / 'full', database_path=tmp_path / 'library.db',
                           uploads_dir=tmp_path / 'uploads', metadata_path=tmp_path / 'custom_metadata.json')


def test_restore_snapshot_only_assets(library, tmp_path):
    uploads = tmp_path / 'uploads'
    uploads.mkdir()
    names = ['visible.png', 'hidden.png', 'review.png']
    for name in names:
        Image.new('RGB', (2, 2), 'red').save(uploads / name)
    with Session(library) as db:
        q = db.get(Question, 1)
        q.image_paths = ['/static/uploads/visible.png']
        q.tikz_reference_image_path = '/static/uploads/hidden.png'
        q.review = '![](/static/uploads/review.png)'
        db.commit()
        save_previous_revision(db, q, 1, 'A')
        q.image_paths, q.tikz_reference_image_path, q.review = [], '', ''
        db.commit()
    library.dispose()
    target = dict(database_path=tmp_path / 'library.db', uploads_dir=uploads,
                  metadata_path=tmp_path / 'custom_metadata.json')
    archive = create_full_backup(output_dir=tmp_path / 'full', **target)
    manifest = verify_full_backup(archive)
    assert manifest['database']['row_counts']['question_revisions'] == 1
    assert set(manifest['database']['referenced_uploads']) == {'uploads/' + name for name in names}
    with closing(sqlite3.connect(target['database_path'])) as conn:
        conn.execute('DELETE FROM question_revisions')
        conn.commit()
    restore_full_backup(archive, safety_backup_dir=tmp_path / 'safe', runtime_lock_path=tmp_path / 'lock', **target)
    with Session(library) as db:
        assert read_history(db, 1)['data'][0]['question']['review'].endswith('review.png)')
    assert all((uploads / name).is_file() for name in names)


def test_archive_is_only_remaining_image_owner_after_delete(library, tmp_path, monkeypatch):
    import json
    import main
    from mathbank.database import Paper
    from mathbank.paper_archive import build_archive
    from mathbank.asset_lifecycle import register_asset_store
    uploads = tmp_path / 'uploads'
    uploads.mkdir()
    register_asset_store(uploads, tmp_path / 'retained')
    monkeypatch.setattr(main, 'UPLOAD_DIR', str(uploads))
    monkeypatch.setattr(main, 'UPLOAD_DIR_REL', 'static/uploads')
    image = uploads / 'frozen.png'
    Image.new('RGB', (2, 2), 'red').save(image)
    url = '/static/uploads/frozen.png'
    with Session(library) as db:
        q = db.get(Question, 1)
        q.image_paths = [url]
        q.content = f'![]({url})'
        db.commit()
        meta = {'show_secret': True, 'show_notice': True, 'section_order': []}
        meta['archive'] = build_archive(db, [(1, 5)], {1: q}, meta, 'exam', 'A', [], title='Test', subtitle='')
        db.add(Paper(title='Test', metadata_json=json.dumps(meta)))
        db.delete(q)
        db.commit()
        assert main.delete_unreferenced_question_assets(db, [url]) == 0
        assert image.is_file()
    library.dispose()
    path = create_full_backup(output_dir=tmp_path / 'backups', database_path=tmp_path / 'library.db',
                              uploads_dir=uploads, metadata_path=tmp_path / 'custom_metadata.json')
    assert verify_full_backup(path)['database']['referenced_uploads'] == ['uploads/frozen.png']
    with Session(library) as db:
        db.get(Paper, 1).metadata_json = '{"archive":{}}'
        db.commit()
        with pytest.raises(ValueError):
            main.delete_unreferenced_question_assets(db, [url])
        assert image.is_file()


def test_layout_and_reused_id_are_guarded(client, db_session):
    from main import LOCAL_TOKEN
    headers = {'X-Local-Token': LOCAL_TOKEN}
    data = dict(content='Original', question_type='single_choice', difficulty='medium')
    saved = client.post('/api/questions', headers=headers, data=data).json()['question']
    url = f"/api/questions/{saved['id']}"
    layout = dict(figure_align='center', figure_size='small', expected_revision=1)
    assert client.post(url + '/figure_layout', headers=headers, data=layout).json()['revision'] == 2
    assert client.post(url + '/figure_layout', headers=headers, data=layout).status_code == 409
    data.update(expected_revision=1, expected_created_at=saved['created_at'])
    assert client.put(url, headers=headers, data=data).status_code == 409
    assert client.get(url + '/history').json()['data'][0]['question']['figure_align'] == 'right'
    assert client.delete(url, headers=headers).status_code == 200
    fresh = Question(id=saved['id'], content='unrelated')
    db_session.add(fresh)
    db_session.commit()
    assert client.put(url, headers=headers, data=data).status_code == 409
    assert client.get(url).json()['content'] == 'unrelated'


def test_update_history_contract(client, db_session):
    from main import LOCAL_TOKEN
    headers = {'X-Local-Token': LOCAL_TOKEN}
    data = dict(content='Original', question_type='single_choice', difficulty='medium')
    saved = client.post('/api/questions', headers=headers, data=data).json()['question']
    url = f"/api/questions/{saved['id']}"
    assert saved['revision'] == client.get(url).json()['revision'] == 1
    data.update(content='Updated', expected_revision=1)
    assert client.put(url, headers=headers, data=data).json()['question']['revision'] == 2
    stale = client.put(url, headers=headers, data={**data, 'content': 'stale'})
    assert stale.status_code == 409 and stale.json()['detail']['code'] == 'question_revision_conflict'
    assert client.get(url).json()['content'] == 'Updated'
    history = client.get(url + '/history').json()
    assert not history['has_more'] and len(history['data']) == 1
    old = history['data'][0]['question']
    assert old['content'] == 'Original'
    assert not client.get(url + '/history?before_revision=1').json()['data']
    data.update(content=old['content'], expected_revision=2)
    assert client.put(url, headers=headers, data=data).json()['question']['revision'] == 3
    assert [r['question']['content'] for r in client.get(url + '/history').json()['data']] == ['Updated', 'Original']
