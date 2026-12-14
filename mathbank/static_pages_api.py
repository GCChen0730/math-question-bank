"""FastAPI routes for the static pages api domain (migrated from main.py).

Signatures are unchanged for FastAPI DI; body references to the main module
namespace resolve through the live ``_host`` binding so ``monkeypatch main.X``
interception stays intact.
"""

from fastapi import APIRouter

router = APIRouter()
_host = None


def bind_host(host) -> None:
    """Register the main module for late-bound name resolution in route bodies."""
    global _host
    _host = host


@router.get('/')
def read_index():
    from mathbank.ui_settings import community_qa_enabled, render_qa_visibility
    index_path = str(_host.STATIC_DIR / 'index.html')
    if _host.os.path.exists(index_path):
        with open(index_path, 'r', encoding='utf-8') as f:
            html_content = f.read()
        partials_dir = _host.STATIC_DIR.parent / 'templates' / 'partials'
        for partial_name in ('settings-modal', 'stats-modal', 'teacher-setup'):
            marker = f'<!-- INCLUDE:{partial_name} -->'
            partial_path = partials_dir / f'{partial_name}.html'
            if marker in html_content and partial_path.exists():
                html_content = html_content.replace(
                    marker, partial_path.read_text(encoding='utf-8')
                )
        qa_enabled = community_qa_enabled()
        html_content = render_qa_visibility(html_content, enabled=qa_enabled)
        js_files = sorted(path.name for path in _host.STATIC_JS_DIR.glob('*.js'))
        for js in js_files:
            js_path = str(_host.STATIC_JS_DIR / js)
            mtime = int(_host.os.path.getmtime(js_path)) if _host.os.path.exists(js_path) else 0
            html_content = html_content.replace(f'/static/js/{js}?v=1.0.1', f'/static/js/{js}?v={mtime}')
            html_content = html_content.replace(f'src="/static/js/{js}"', f'src="/static/js/{js}?v={mtime}"')
        css_path = str(_host.STATIC_CSS_DIR / 'app.css')
        css_mtime = int(_host.os.path.getmtime(css_path)) if _host.os.path.exists(css_path) else 0
        html_content = html_content.replace('/static/css/app.css', f'/static/css/app.css?v={css_mtime}')
        fav_path = str(_host.STATIC_DIR / 'favicon.png')
        fav_mtime = int(_host.os.path.getmtime(fav_path)) if _host.os.path.exists(fav_path) else 0
        html_content = html_content.replace('/static/favicon.png', f'/static/favicon.png?v={fav_mtime}')
        token_script = f'<script>window.__localToken = "{_host.LOCAL_TOKEN}"; window.__serverInstanceId = "{_host.SERVER_INSTANCE_ID}"; window.__qaEnabled = {_host.json.dumps(qa_enabled)}; window.__pdfCloudOnly = {_host.json.dumps(_host.PDF_CLOUD_ONLY)}; window.__processingLimits = {_host.json.dumps(_host.public_processing_limits())};</script>'
        html_content = html_content.replace('<head>', f'<head>\n    {token_script}\n    {_host.paper_layout_head()}')
        status_script_path = str(_host.STATIC_JS_DIR / 'storage-status.js')
        status_mtime = int(_host.os.path.getmtime(status_script_path)) if _host.os.path.exists(status_script_path) else 0
        html_content = html_content.replace('</body>', f'<script src="/static/js/storage-status.js?v={status_mtime}"></script></body>')
        res = _host.HTMLResponse(content=html_content)
        res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        res.headers['Pragma'] = 'no-cache'
        res.headers['Expires'] = '0'
        res.set_cookie(key='local_token', value=_host.LOCAL_TOKEN, httponly=False, samesite='lax', secure=False)
        return res
    return _host.JSONResponse(content={'status': 'error', 'message': 'static/index.html not found. Please create it.'}, status_code=404)


@router.get('/favicon.ico', include_in_schema=False)
def read_favicon():
    favicon_path = str(_host.STATIC_DIR / 'favicon.ico')
    if _host.os.path.exists(favicon_path):
        res = _host.FileResponse(favicon_path, media_type='image/x-icon')
        res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        res.headers['Pragma'] = 'no-cache'
        res.headers['Expires'] = '0'
        return res
    favicon_png_path = str(_host.STATIC_DIR / 'favicon.png')
    if _host.os.path.exists(favicon_png_path):
        res = _host.FileResponse(favicon_png_path, media_type='image/png')
        res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        res.headers['Pragma'] = 'no-cache'
        res.headers['Expires'] = '0'
        return res
    return _host.JSONResponse(content={'status': 'error', 'message': 'favicon not found.'}, status_code=404)


@router.get('/favicon.svg', include_in_schema=False)
def read_favicon_svg():
    svg_path = str(_host.STATIC_DIR / 'favicon.svg')
    if _host.os.path.exists(svg_path):
        res = _host.FileResponse(svg_path, media_type='image/svg+xml')
        res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        res.headers['Pragma'] = 'no-cache'
        res.headers['Expires'] = '0'
        return res
    return _host.JSONResponse(content={'status': 'error', 'message': 'favicon.svg not found.'}, status_code=404)


@router.get('/apple-touch-icon.png', include_in_schema=False)
@router.get('/apple-touch-icon-precomposed.png', include_in_schema=False)
def read_apple_touch_icon():
    for name in ['apple-touch-icon.png', 'favicon.png']:
        icon_path = str(_host.STATIC_DIR / name)
        if _host.os.path.exists(icon_path):
            res = _host.FileResponse(icon_path, media_type='image/png')
            res.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            res.headers['Pragma'] = 'no-cache'
            res.headers['Expires'] = '0'
            return res
    return _host.JSONResponse(content={'status': 'error', 'message': 'apple touch icon not found.'}, status_code=404)
