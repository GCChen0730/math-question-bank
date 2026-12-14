"""Offline teacher setup against an isolated file database and fake settings."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from threading import Barrier
from types import SimpleNamespace

from dotenv import dotenv_values
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mathbank import teacher_setup
from mathbank.ai_providers import resolve_draw_provider, resolve_ocr_provider, resolve_text_provider
from mathbank.curriculums import CURRICULUM_NAMES, build_default_metadata
from mathbank.database import Base, Question, QuestionCurriculum, configure_sqlite_wal, get_db


@pytest.fixture
def setup(tmp_path, monkeypatch):
    import main
    import requests
    monkeypatch.setattr(os, 'environ', {})
    env = tmp_path / '.env'
    metadata = tmp_path / 'custom_metadata.json'
    marker = tmp_path / 'local' / 'setup.done'
    cache = build_default_metadata('A')
    metadata.write_text(json.dumps(cache), encoding='utf-8')
    monkeypatch.setattr(main, 'METADATA_FILE', str(metadata))
    monkeypatch.setattr(main, 'METADATA_CACHE', cache)
    monkeypatch.setattr(main, 'ENV_FILE', env)
    monkeypatch.setattr(teacher_setup, 'TEACHER_SETUP_MARKER', marker)
    monkeypatch.setattr(main, 'schedule_database_export', lambda *args, **kwargs: None)
    monkeypatch.setattr(requests.sessions.Session, 'request', lambda *a, **kw: pytest.fail('no network'))
    monkeypatch.setattr(main, 'post_chat_completion', lambda *a, **kw: pytest.fail('no AI'))
    engine = create_engine(f"sqlite:///{tmp_path / 'setup.db'}", connect_args={'check_same_thread': False})
    assert configure_sqlite_wal(engine) == 'wal'
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)

    def db_override():
        with sessions() as db:
            yield db

    monkeypatch.setitem(main.app.dependency_overrides, get_db, db_override)
    try:
        with TestClient(main.app, headers={'X-Local-Token': main.LOCAL_TOKEN}) as client:
            yield SimpleNamespace(client=client, db=sessions, env=env, marker=marker, metadata=metadata,
                                  main=main, get=lambda: client.get('/api/setup').json())
    finally:
        engine.dispose()


def request_data(setup, **changes):
    data = dict(version='A', provider='keep', key='', revision=setup.get()['revision'])
    return {**data, **changes}


def test_new_library_keep_never_writes_ai_or_replaces_custom_metadata(setup):
    s = setup
    state = s.get()
    assert set(state) == {'version', 'curriculums', 'providers', 'has_ai', 'has_questions',
                          'completed', 'custom_curriculum', 'revision'}
    assert not any(state[k] for k in ('has_ai', 'has_questions', 'custom_curriculum', 'completed'))
    assert state['version'] == 'A'
    assert [(c['code'], c['name']) for c in state['curriculums']] == list(CURRICULUM_NAMES.items())
    assert all(set(p) == {'code', 'name', 'model', 'configured', 'url'} and not p['configured']
               and p['url'].startswith('https://') for p in state['providers'])
    assert [p['code'] for p in state['providers']] == ['deepseek', 'siliconflow', 'ali_bailian']
    s.main.METADATA_CACHE['curriculum']['私有'] = {'新章': ['新节']}
    assert s.get()['custom_curriculum']
    initial = s.metadata.read_bytes()
    before = dict(os.environ)
    body = request_data(s, key='not-used')
    assert s.client.post('/api/setup', json=body).json() == {'status': 'success', 'classification_switch': None}
    assert s.get()['completed'] and s.marker.is_file()
    assert s.client.post('/api/setup', json=body).status_code == 409
    assert not s.env.exists() and dict(os.environ) == before
    assert s.metadata.read_bytes() == initial and s.get()['custom_curriculum']


@pytest.mark.parametrize('provider', ['deepseek', 'siliconflow', 'ali_bailian'])
def test_preset_works_for_all_tasks_and_preserves_other_settings(setup, provider, capsys):
    s = setup
    key = 'synthetic-only-secret'
    foreign = b'# keep\r\nZHONGZHAN_API_KEY=existing-relay\nCUSTOM="a\nPREFER_SOLVE_MODEL=literal"\r\n'
    s.env.write_bytes(foreign + b'export PREFER_SOLVE_MODEL = stale\nPREFER_SOLVE_MODEL=other')
    os.environ.update(ZHONGZHAN_API_KEY='existing-relay', MATHBANK_CLASSIFY_MODE='precise')
    assert s.get()['has_ai']
    state = s.get()
    current = next(p for p in state['providers'] if p['code'] == provider)
    missing = s.client.post('/api/setup', json=request_data(s, provider=provider))
    assert missing.status_code == 400 and not s.marker.exists()
    result = s.client.post('/api/setup', json=request_data(s, provider=provider, key=key))
    assert result.status_code == 200 and s.env.read_bytes().startswith(foreign)
    assert os.environ['MATHBANK_CLASSIFY_MODE'] == 'precise'
    assert os.environ['ZHONGZHAN_API_KEY'] == 'existing-relay'
    for env in (os.environ, dotenv_values(s.env)):
        ocr = resolve_ocr_provider(env['OCR_PREFER_ENGINE'], env)
        draw = resolve_draw_provider(env['PREFER_DRAW_MODEL'], env)
        assert draw.supports_image_input and ocr.supports_image_input
        tasks = [resolve_text_provider(env[f'PREFER_{kind}_MODEL'], env) for kind in ['SOLVE', 'PARSE', 'CLASSIFY']]
        for config in [*tasks, ocr, draw]:
            assert config.provider_code == ocr.provider_code and config.model_name == current['model']
            assert config.api_key == key
    assert s.env.read_bytes().count(b'PREFER_SOLVE_MODEL=') == 2  # includes unrelated multiline text
    after = s.get()
    assert after['revision'] != state['revision']
    assert [p['code'] for p in after['providers'] if p['configured']] == [provider]
    assert s.client.post('/api/setup', json=request_data(s, provider=provider)).status_code == 200
    assert dotenv_values(s.env)[ocr.api_key_env] == key
    captured = capsys.readouterr()
    for private in (key, 'existing-relay'):
        assert private not in json.dumps(after) + result.text + captured.out + captured.err + s.marker.read_text()


def test_preserve_environment_only_key_without_persisting_it(setup):
    os.environ['DEEPSEEK_API_KEY'] = 'environment-only'
    result = setup.client.post('/api/setup', json=request_data(setup, provider='deepseek'))
    assert result.status_code == 200 and 'environment-only' not in setup.env.read_text()
    assert os.environ['DEEPSEEK_API_KEY'] == 'environment-only'


def test_switch_preserves_custom_labels_and_uses_existing_mirrors(setup):
    s = setup
    old = request_data(s, version='B')
    with s.db() as db:
        q = Question(content='test', category_compulsory='原册')
        q.curriculum_mappings = [QuestionCurriculum(version_code='B', compulsory='目标册', chapter='目标章', knowledge='目标节')]
        db.add(q)
        db.commit()
    assert s.get()['has_questions']
    assert s.client.post('/api/setup', json=old).status_code == 409
    s.main.METADATA_CACHE['question_types'].append({'value': 'mytype', 'label': '自编'})
    s.main.METADATA_CACHE['difficulties'].append({'value': 'mydiff', 'label': '选做'})
    original = deepcopy(s.main.METADATA_CACHE)
    result = s.client.post('/api/setup', json=request_data(s, version='B'))
    assert result.status_code == 200
    summary = result.json()['classification_switch']
    assert summary['restored_existing'] == 1 and summary['preserved_source_mirrors'] == 1
    assert s.get()['version'] == 'B' and not s.get()['custom_curriculum']
    for key in ('question_types', 'difficulties'):
        assert original[key] == s.main.METADATA_CACHE[key]
    with s.db() as db:
        assert db.query(Question).one().category_compulsory == '目标册'
        assert db.query(QuestionCurriculum).filter_by(version_code='A').one().compulsory == '原册'


@pytest.mark.parametrize('failure', ['env', 'marker', 'metadata', 'commit'])
def test_partial_failures_compensate_without_echoing_secrets(setup, failure, monkeypatch):
    s = setup
    s.env.write_bytes(b'UNRELATED=old\nDEEPSEEK_API_KEY=old\r\n')
    os.environ['DEEPSEEK_API_KEY'] = 'old'
    s.marker.parent.mkdir()
    s.marker.write_text('old-marker')
    with s.db() as db:
        db.add(Question(content='test', category_compulsory='原册'))
        db.commit()
    paths = [s.env, s.metadata, s.marker]
    before = [p.read_bytes() for p in paths]
    old_env = dict(os.environ)
    old_cache = deepcopy(s.main.METADATA_CACHE)
    body = request_data(s, provider='deepseek', key='private-key', version='B')
    writer = teacher_setup.write_private_text_atomic

    def fail(*args, **kwargs):
        raise OSError('private-key')

    def selective(path, text, **kwargs):
        if path == getattr(s, failure):
            fail()
        writer(path, text, **kwargs)

    if failure == 'commit':
        monkeypatch.setattr(s.db.class_, 'commit', fail)
    elif failure == 'metadata':
        monkeypatch.setattr(s.main, 'write_private_text_atomic', fail)
    else:
        monkeypatch.setattr(teacher_setup, 'write_private_text_atomic', selective)
    result = s.client.post('/api/setup', json=body)
    assert result.status_code == 500 and set(result.json()) == {'message'} and 'private-key' not in result.text
    assert [p.read_bytes() for p in paths] == before and os.environ == old_env
    assert s.main.METADATA_CACHE == old_cache
    with s.db() as db:
        assert db.query(QuestionCurriculum).count() == 0
        assert db.query(Question).one().category_compulsory == '原册'


def test_concurrent_writes_only_one_succeeds_and_settings_change_conflicts(setup):
    s = setup
    data = request_data(s, provider='siliconflow', key='first')
    gate = Barrier(2)

    def send(value):
        gate.wait(timeout=10)
        return s.client.post('/api/setup', json={**data, 'key': value}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(send, ['first', 'second']))
    assert sorted(outcomes) == [200, 409]
    assert dotenv_values(s.env)['SILICONFLOW_API_KEY'] == ['first', 'second'][outcomes.index(200)]
    stale = request_data(s, provider='deepseek', key='never-written')
    assert s.client.post('/api/settings/save', data={'deepseek_key': 'advanced'}).status_code == 200
    assert s.client.post('/api/setup', json=stale).status_code == 409
    assert dotenv_values(s.env)['DEEPSEEK_API_KEY'] == 'advanced'


def test_first_switch_error_cleans_new_files_and_invalidates_no_existing_settings(setup, monkeypatch):
    s = setup
    def fail(*args):
        raise RuntimeError('do not echo')
    monkeypatch.setattr(s.main, '_save_metadata_config', fail)
    result = s.client.post('/api/setup', json=request_data(s, provider='deepseek', key='fake', version='N'))
    assert result.status_code == 500 and 'do not echo' not in result.text
    assert not s.marker.exists() and not s.env.exists() and not s.get()['has_ai']


def test_relay_settings_and_unrelated_file_preserved(setup):
    s = setup
    os.environ.update(ZHONGZHAN_CLAUDE_API_PROTOCOL='invalid', ZHONGZHAN_CLAUDE_API_KEY='configured')
    s.env.write_bytes(b'UNCHANGED=last-line')
    assert s.get()['has_ai']
    assert s.client.post('/api/setup', json=request_data(s, provider='deepseek', key='test')).status_code == 200
    assert dotenv_values(s.env)['UNCHANGED'] == 'last-line'
    assert os.environ['ZHONGZHAN_CLAUDE_API_PROTOCOL'] == 'invalid'


def test_malformed_and_bad_values_return_only_fixed_messages(setup):
    s = setup
    valid = request_data(s, provider='deepseek', key='private-key')
    for changed in ({'version': ''}, {'version': 'bogus'}, {'provider': 'other'}, {'key': None},
                    {'key': 'private-key\r\nBAD=value'}, {'key': '••••'}, {'extra': 'private-key'}):
        result = s.client.post('/api/setup', json={**valid, **changed})
        assert result.status_code == 400 and set(result.json()) == {'message'} and 'private-key' not in result.text
    for raw in [b'{"key":"private-key",', b'["private-key"]', b'{"key":"private-key","key":""}', b'\xff']:
        result = s.client.post('/api/setup', content=raw, headers={'content-type': 'application/json'})
        assert result.status_code == 400 and set(result.json()) == {'message'} and 'private-key' not in result.text
    assert not s.marker.exists() and not s.env.exists()
