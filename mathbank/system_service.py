"""System service —— 由 main.py 迁入的领域实现。

函数签名保持不变；对 main 命名空间的全局引用经 ``host``（即 main 模块）
晚绑定，保证 ``monkeypatch main.X`` 的测试语义继续生效。
"""



# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def print_startup_diagnostics(host):
    """打印不扫描 PATH、不阻塞就绪的基础启动诊断。"""
    is_venv = host.sys.prefix != host.sys.base_prefix
    env_type = f'虚拟环境 ({host.os.path.basename(host.sys.prefix)})' if is_venv else '全局/系统环境'
    pdf_insp_ok = host.is_pdf_inspector_available()
    print('=' * 64, flush=True)
    print('      本地数学题库教研系统 (MathBank) 启动自检与诊断面板', flush=True)
    print('=' * 64, flush=True)
    print(f'  • Python 运行环境   : {host.sys.version.split()[0]} [{env_type}]', flush=True)
    print(f'  • Python 可执行路径 : {host.sys.executable}', flush=True)
    if is_venv:
        print(f'  • 虚拟环境根目录   : {host.sys.prefix}', flush=True)
    print(f"  • PDF Inspector 引擎: {('🚀 已就绪 (原生矢量试卷毫秒级直提)' if pdf_insp_ok else '⚠️ 未安装 (已自动平滑降级至 VLM 多模态 OCR)')}", flush=True)
    print('  • 可选排版工具   : 服务就绪后后台检测', flush=True)
    print(f'  • SQLite 本地数据库 : {host.DATABASE_PATH}', flush=True)
    print(f'  • 项目静态与根路径 : {host.PROJECT_ROOT}', flush=True)
    print('=' * 64, flush=True)


def print_optional_tool_diagnostics(host):
    """服务就绪后再扫描可选工具，避免慢 PATH 阻断启动。"""
    latex_engine = host.shutil.which('xelatex') or host.shutil.which('pdflatex')
    pandoc_path = host.os.getenv('MATHBANK_PANDOC_PATH', '').strip() or host.shutil.which('pandoc')
    try:
        import pymupdf
        pymupdf_status = 'ready'
    except ImportError:
        pymupdf_status = 'missing'
    print(f"[Optional Tools] latex={latex_engine or 'missing'}, pandoc={pandoc_path or 'missing'}, pymupdf={pymupdf_status}", flush=True)


def load_or_create_local_token(host) -> 'str':
    token_dir = str(host.SYSTEM_GENERATED_DIR)
    host.os.makedirs(token_dir, exist_ok=True)
    host.harden_private_path(token_dir, directory=True)
    token_file = host.os.path.join(token_dir, 'local_token')
    if host.os.path.exists(token_file):
        try:
            host.harden_private_path(token_file)
            with open(token_file, 'r', encoding='utf-8') as f:
                token = f.read().strip()
                if token and len(token) >= 16:
                    return token
        except Exception as e:
            print(f'[Security] Failed to read persistent token: {e}')
    token = host.secrets.token_hex(16)
    try:
        host.write_private_text_atomic(token_file, token)
    except Exception as e:
        print(f'[Security] Failed to write persistent token: {e}')
    return token


def parse_version_tuple(host, v_str: 'str'):
    """Parse version string like 'v2.0.1' or '2.0.1' into integer tuple for comparison."""
    if not v_str:
        return (0, 0, 0)
    cleaned = v_str.strip().lstrip('vV').split('-')[0].split('+')[0]
    parts = []
    for p in cleaned.split('.'):
        try:
            parts.append(int(host.re.sub('\\D', '', p) or '0'))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def get_version_info(host):
    """Return local version info."""
    from mathbank import __version__, GITHUB_REPO
    from mathbank.paths import project_instance_id
    is_git_repo = (host.PROJECT_ROOT / '.git').exists()
    return {'current_version': __version__, 'repo': GITHUB_REPO, 'is_git_repo': is_git_repo, 'server_instance_id': host.SERVER_INSTANCE_ID, 'project_instance_id': project_instance_id()}


def check_version_update(host):
    """Check for latest release on GitHub."""
    from mathbank import __version__, GITHUB_REPO
    from mathbank.ai_http import robust_request_get
    is_git_repo = (host.PROJECT_ROOT / '.git').exists()
    current_ver = __version__
    result = {'status': 'success', 'current_version': current_ver, 'latest_version': current_ver, 'has_update': False, 'release_title': '', 'release_body': '', 'release_url': f'https://github.com/{GITHUB_REPO}/releases/latest', 'published_at': '', 'assets': {}, 'is_git_repo': is_git_repo}
    try:
        url = f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest'
        headers = {'Accept': 'application/vnd.github.v3+json', 'User-Agent': 'MathBank-Question-Bank-App'}
        resp = robust_request_get(url, headers=headers, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            latest_tag = data.get('tag_name', '').strip()
            latest_ver = latest_tag.lstrip('vV')
            current_tuple = host.parse_version_tuple(current_ver)
            latest_tuple = host.parse_version_tuple(latest_ver)
            has_update = latest_tuple > current_tuple
            assets_map = {}
            for asset in data.get('assets', []):
                name = asset.get('name', '')
                download_url = asset.get('browser_download_url', '')
                size_mb = round(asset.get('size', 0) / (1024 * 1024), 1)
                download_count = asset.get('download_count', 0)
                if 'macOS' in name or 'mac' in name.lower() or 'darwin' in name.lower():
                    assets_map['macOS'] = {'name': name, 'url': download_url, 'size_mb': size_mb, 'downloads': download_count}
                elif 'Windows' in name or 'win' in name.lower():
                    assets_map['Windows'] = {'name': name, 'url': download_url, 'size_mb': size_mb, 'downloads': download_count}
            result.update({'latest_version': latest_tag, 'has_update': has_update, 'release_title': data.get('name', '') or latest_tag, 'release_body': data.get('body', ''), 'release_url': data.get('html_url', result['release_url']), 'published_at': data.get('published_at', ''), 'assets': assets_map})
        else:
            result['status'] = 'warning'
            result['message'] = f'GitHub API 返回状态码: {resp.status_code}'
    except Exception as e:
        result['status'] = 'warning'
        result['message'] = f'检查更新超时或失败: {str(e)}'
    return result


def get_db_stats(host, db: 'host.Session'=None):
    try:
        total = db.query(host.Question).count()
        normal = db.query(host.Question).filter(host.Question.difficulty == 'normal').count()
        easy_error = db.query(host.Question).filter(host.Question.difficulty == 'easy_error').count()
        challenge = db.query(host.Question).filter(host.Question.difficulty == 'challenge').count()
        qiangji = db.query(host.Question).filter(host.Question.difficulty == 'qiangji').count()
        rows = db.query(host.Question.category_compulsory, host.Question.category_chapter).all()
        comp_chap_stats = {}
        for comp, chap in rows:
            comp_val = comp or '未分类'
            chap_val = chap or '未分章节'
            if comp_val not in comp_chap_stats:
                comp_chap_stats[comp_val] = {}
            if chap_val not in comp_chap_stats[comp_val]:
                comp_chap_stats[comp_val][chap_val] = 0
            comp_chap_stats[comp_val][chap_val] += 1

        def compulsory_sort_key(comp_name: 'str'):
            if not comp_name or comp_name == '未分类':
                return (99, 99, comp_name or '')
            num_map = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '1': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6}
            is_comp = 0 if '必修' in comp_name and '选' not in comp_name else 1
            num = 99
            for k, v in num_map.items():
                if k in comp_name:
                    num = min(num, v)
            return (is_comp, num, comp_name)
        sorted_comp_chap_stats = {k: comp_chap_stats[k] for k in sorted(comp_chap_stats.keys(), key=compulsory_sort_key)}
        date_rows = db.query(host.Question.created_at).all()
        daily_adds = {}
        for created_at, in date_rows:
            if created_at:
                local_time = created_at + host.datetime.timedelta(hours=8)
                date_str = local_time.strftime('%Y-%m-%d')
                daily_adds[date_str] = daily_adds.get(date_str, 0) + 1
        return {'status': 'success', 'total_count': total, 'normal_count': normal, 'easy_error_count': easy_error, 'challenge_count': challenge, 'qiangji_count': qiangji, 'compulsory_chapter_counts': sorted_comp_chap_stats, 'daily_adds': daily_adds}
    except Exception as e:
        return host.JSONResponse(content={'status': 'error', 'message': f'获取统计数据失败: {str(e)}'}, status_code=500)


def list_categories(host, db: 'host.Session'=None):
    hierarchy = {}
    for comp, chapters in host.get_current_curriculum().items():
        hierarchy[comp] = {}
        for chap, sections in chapters.items():
            hierarchy[comp][chap] = list(sections)
    results = db.query(host.Question.category_compulsory, host.Question.category_chapter, host.Question.category_knowledge).distinct().all()
    for comp, chap, know in results:
        if not comp:
            continue
        if comp not in hierarchy:
            hierarchy[comp] = {}
        if not chap:
            continue
        if chap not in hierarchy[comp]:
            hierarchy[comp][chap] = []
        if know and know not in hierarchy[comp][chap]:
            hierarchy[comp][chap].append(know)
    return hierarchy


def get_sources(host, db: 'host.Session'=None):
    results = db.query(host.Question.source).distinct().all()
    sources = []
    for r in results:
        val = r[0]
        if val and val.strip():
            sources.append(val.strip())
    sources.sort(key=str.lower)
    return sources


def shutdown_server(host, x_mathbank_launch_id: 'str | None'=None):
    if not x_mathbank_launch_id or not host.secrets.compare_digest(x_mathbank_launch_id, host.SERVER_INSTANCE_ID):
        raise host.HTTPException(status_code=409, detail='Server instance changed')

    def stop_server():
        host.time.sleep(0.5)
        try:
            host.signal.raise_signal(host.signal.SIGINT)
        except Exception as exc:
            host._SHUTDOWN_SCHEDULED.clear()
            print(f'[shutdown] Failed to raise cooperative SIGINT: {exc}')
    with host._SHUTDOWN_SCHEDULE_LOCK:
        if host._SHUTDOWN_SCHEDULED.is_set():
            return {'status': 'already_stopping', 'message': '题库系统已在关闭中...'}
        host._SHUTDOWN_SCHEDULED.set()
        worker = host.threading.Thread(target=stop_server, daemon=True)
        try:
            worker.start()
        except Exception:
            host._SHUTDOWN_SCHEDULED.clear()
            raise
    return {'status': 'success', 'message': '题库系统正在关闭中...'}
