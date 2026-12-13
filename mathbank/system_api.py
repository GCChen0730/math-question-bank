"""FastAPI routes for the system api domain (migrated from main.py).

Signatures are unchanged for FastAPI DI; body references to the main module
namespace resolve through the live ``_host`` binding so ``monkeypatch main.X``
interception stays intact.
"""

from fastapi import APIRouter

from fastapi import Depends
from fastapi import Header
from sqlalchemy.orm import Session
from mathbank.database import get_db

router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.get('/api/storage/status')
def external_storage_status():
    from mathbank.tiered_storage import storage_status
    return storage_status()


@router.post('/api/heartbeat')
def api_heartbeat():
    global LAST_ACTIVE_TIME
    LAST_ACTIVE_TIME = _host.time.time()
    return {'status': 'success', 'timestamp': LAST_ACTIVE_TIME}


@router.get('/healthz', include_in_schema=False)
def healthz():
    from mathbank.paths import project_instance_id
    report = _host.readiness_report(_host.engine)
    report['server_instance_id'] = _host.SERVER_INSTANCE_ID
    report['project_instance_id'] = project_instance_id()
    report['pdf_inspector_version'] = _host.get_pdf_inspector_version()
    return _host.JSONResponse(report, status_code=200 if report['ready'] else 503)


@router.get('/api/version')
def get_version_info():
    return _host.system_service.get_version_info(_host.sys.modules[_host.__name__])


@router.get('/api/version/check-update')
def check_version_update():
    return _host.system_service.check_version_update(_host.sys.modules[_host.__name__])


@router.get('/api/stats')
def get_db_stats(db: Session=Depends(get_db)):
    return _host.system_service.get_db_stats(_host.sys.modules[_host.__name__], db)


@router.get('/api/categories')
def list_categories(db: Session=Depends(get_db)):
    return _host.system_service.list_categories(_host.sys.modules[_host.__name__], db)


@router.get('/api/sources')
def get_sources(db: Session=Depends(get_db)):
    return _host.system_service.get_sources(_host.sys.modules[_host.__name__], db)


@router.post('/api/shutdown')
def shutdown_server(x_mathbank_launch_id: str | None=Header(None, alias='X-MathBank-Launch-ID')):
    return _host.system_service.shutdown_server(_host.sys.modules[_host.__name__], x_mathbank_launch_id)


@router.get('/api/runtime/pandoc/status')
def get_pandoc_runtime_status():
    """Report whether Word-native formula conversion is currently available."""
    install_state = _host.PANDOC_INSTALL_MANAGER.snapshot()
    if install_state.get('status') in {'queued', 'downloading', 'verifying'}:
        return {'status': 'success', 'pandoc': install_state}
    return {'status': 'success', 'pandoc': _host.pandoc_status()}


@router.post('/api/runtime/pandoc/install')
def install_pandoc_runtime():
    """Start or join the single verified app-local Pandoc installation task."""
    state = _host.PANDOC_INSTALL_MANAGER.ensure()
    status_code = 200 if state.get('status') == 'ready' else 202
    return _host.JSONResponse(status_code=status_code, content={'status': 'success', 'pandoc': state})


@router.get('/api/runtime/pandoc/install/{task_id}')
def get_pandoc_install_status(task_id: str):
    state = _host.PANDOC_INSTALL_MANAGER.snapshot()
    if not state.get('task_id') or state.get('task_id') != task_id:
        return _host.JSONResponse(status_code=404, content={'status': 'error', 'message': 'Pandoc 安装任务不存在或已过期。'})
    return {'status': 'success', 'pandoc': state}
