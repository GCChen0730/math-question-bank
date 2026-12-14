"""Local teacher setup: project a small public view and patch only the chosen provider."""

from __future__ import annotations

from collections import ChainMap
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import uuid

from dotenv.parser import parse_stream

from mathbank.ai_providers import resolve_ocr_provider
from mathbank.asset_security import write_private_text_atomic
from mathbank.curriculums import CURRICULUM_NAMES, load_curriculum
from mathbank.paths import TEACHER_SETUP_MARKER
from mathbank.settings_api import SETTINGS_LOCK

# These are existing model choices, not a second provider-routing policy. Resolve
# credentials and model prefixes through the same helper as the actual OCR flow.
_PRESETS = {
    'deepseek': ('DeepSeek', 'deepseek-flash', 'https://platform.deepseek.com/'),
    'siliconflow': ('硅基流动', 'Qwen/Qwen3.8-27B', 'https://cloud.siliconflow.cn/'),
    'ali_bailian': ('阿里百炼', 'qwen3.7-flash', 'https://bailian.console.aliyun.com/'),
}
_PREFERENCES = ('PREFER_SOLVE_MODEL', 'PREFER_PARSE_MODEL', 'PREFER_CLASSIFY_MODEL', 'PREFER_DRAW_MODEL')
_INVALID = '初始化配置格式不正确，请重新填写。'
_CONFLICT = '配置或题库状态已变化，请刷新后重新确认。'


class SetupError(Exception):
    """Only fixed, user-facing messages; never forward file, ORM or parsing errors."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _unique_fields(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError
    return values


async def read_payload(request):
    if request.headers.get('content-type', '').partition(';')[0].strip().lower() != 'application/json':
        raise SetupError(_INVALID)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            raise SetupError(_INVALID)
        body.extend(chunk)
    try:
        payload = json.loads(body.decode('utf-8'), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise SetupError(_INVALID) from None
    if (not isinstance(payload, dict) or set(payload) != {'version', 'provider', 'key', 'revision'}
            or not all(isinstance(value, str) for value in payload.values())
            or payload['version'] not in CURRICULUM_NAMES
            or payload['provider'] not in ('keep', *_PRESETS)):
        raise SetupError(_INVALID)
    return payload


def _stamp(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def _configured(code):
    # An invalid advanced relay protocol must not prevent offline setup.
    engine = resolve_ocr_provider(code, environ=ChainMap({code.upper() + '_API_PROTOCOL': 'auto'}, os.environ))
    return bool((engine.api_key or '').strip())


def _state(host, db):
    version = host.get_active_version_code()
    providers = [dict(code=code, name=name, model=model, configured=_configured(code), url=url)
                 for code, (name, model, url) in _PRESETS.items()]
    marker = _stamp(TEACHER_SETUP_MARKER)
    state = {
        'version': version,
        'curriculums': [{'code': code, 'name': name} for code, name in CURRICULUM_NAMES.items()],
        'providers': providers,
        'has_ai': any(p['configured'] for p in providers) or _configured('zhongzhan_gpt') or _configured('zhongzhan_claude'),
        'has_questions': db.query(host.Question.id).limit(1).first() is not None,
        'custom_curriculum': host.get_current_curriculum() != load_curriculum(version),
        'completed': marker is not None,
    }
    # No keys, key fragments or hashes of the dotenv contents in the revision.
    # A fresh marker nonce makes even two identical submissions mutually exclusive.
    basis = (state, host.METADATA_CACHE, _stamp(Path(host.METADATA_FILE)), _stamp(Path(host.ENV_FILE)),
             TEACHER_SETUP_MARKER.read_text(encoding='ascii') if marker is not None else None,
             [os.getenv(name) for name in (*_PREFERENCES, 'OCR_PREFER_ENGINE')])
    state['revision'] = sha256(json.dumps(basis, ensure_ascii=True).encode('ascii')).hexdigest()
    return state


def read_setup(host, db):
    with host._METADATA_SAVE_LOCK, SETTINGS_LOCK:
        return _state(host, db)


def _updates(provider, key):
    if provider == 'keep':
        return {}
    if key and not re.fullmatch(r'[a-zA-Z0-9._~+/=-]{1,2048}', key):
        raise SetupError('密钥格式不正确，请粘贴原始密钥，不要包含空格、换行或掩码。')
    engine = resolve_ocr_provider(provider)
    if not key and not (engine.api_key or '').strip():
        raise SetupError('请填写所选平台的密钥，或选择保留现有设置。')
    model = _PRESETS[provider][1]
    qualified = f'{engine.provider_code.upper()}/{model}'
    updates = {name: qualified for name in _PREFERENCES}
    updates['OCR_PREFER_ENGINE'] = provider
    updates[f'{provider.upper()}_OCR_MODEL'] = model
    if key:
        updates[engine.api_key_env] = key
    return updates


def _patch_env(original, updates):
    """Preserve unrelated assignments including multiline values, comments and line endings."""
    newline = '\r\n' if '\r\n' in original else '\n'
    remaining = dict(updates)
    lines = []
    for binding in parse_stream(io.StringIO(original)):
        line = binding.original.string
        if binding.error:
            raise SetupError('本机模型配置格式异常，请先在设置中核对。', 409)
        if binding.key not in updates:
            lines.append(line)
            continue
        lines.append(line[:len(line) - len(line.lstrip())])
        if binding.key in remaining:
            lines.append(f'{binding.key}={remaining.pop(binding.key)}{newline}')
    if remaining and lines and not lines[-1].endswith(('\r', '\n')):
        lines.append(newline)
    lines.extend(f'{key}={value}{newline}' for key, value in remaining.items())
    return ''.join(lines)


def _read_file(path):
    try:
        return path.read_bytes().decode('utf-8')
    except FileNotFoundError:
        return None


def _restore_files(written):
    failed = False
    for path, previous in reversed(written):
        try:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                write_private_text_atomic(path, previous, newline='')
        except Exception:
            failed = True
    if failed:
        raise SetupError('部分配置未能回滚，请检查本机设置后再继续。', 500)


def save_setup(host, db, tasks, payload):
    """Serialize stale checks, settings writes, and the existing curriculum transaction."""
    with host._METADATA_SAVE_LOCK, SETTINGS_LOCK:
        state = _state(host, db)
        if state['revision'] != payload['revision']:
            raise SetupError(_CONFLICT, 409)
        updates = _updates(payload['provider'], payload['key'])
        version = payload['version']
        target = None
        if version != state['version']:
            target = {**host.METADATA_CACHE, 'curriculum_version': version,
                      'curriculum': load_curriculum(version)}
        written = []
        summary = None
        try:
            if updates:
                env = Path(host.ENV_FILE)
                original = _read_file(env)
                patched = _patch_env(original or '', updates)
                write_private_text_atomic(env, patched, newline='')
                written.append((env, original))
            previous = _read_file(TEACHER_SETUP_MARKER)
            write_private_text_atomic(TEACHER_SETUP_MARKER, uuid.uuid4().hex)
            written.append((TEACHER_SETUP_MARKER, previous))
            if target is not None:
                # Must be last: this commits the mirrors, updates the cache and
                # schedules the existing export. An unchanged version does none of these.
                result = host._save_metadata_config(target, tasks, db)
                summary = result['classification_switch']
        except Exception:
            _restore_files(written)
            raise
        # Publish only after the save succeeded. Do not roll back a committed
        # textbook switch if the OS refuses to change the running environment.
        try:
            os.environ.update(updates)
        except Exception:
            raise SetupError('配置已保存，但即时生效失败，请重启题库后核对。', 500) from None
        return {'status': 'success', 'classification_switch': summary}
