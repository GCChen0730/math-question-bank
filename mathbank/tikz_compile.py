"""Tikz compile —— 由 main.py 迁入的领域实现。

函数签名保持不变；对 main 命名空间的全局引用经 ``host``（即 main 模块）
晚绑定，保证 ``monkeypatch main.X`` 的测试语义继续生效。
"""



# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def extract_tikz_source(host, ai_message: 'str') -> 'str':
    """Extract one complete TikZ environment from a model response."""
    message = str(ai_message or '').strip()
    match = host.re.search('\\\\begin\\s*\\{\\s*tikzpicture\\s*\\}.*?\\\\end\\s*\\{\\s*tikzpicture\\s*\\}', message, host.re.DOTALL | host.re.IGNORECASE)
    if match:
        return match.group(0).strip()
    match_block = host.re.search('```(?:(?:latex|tex|tikz)\\b)?\\s*([\\\\%].*?)```', message, host.re.DOTALL | host.re.IGNORECASE)
    if match_block:
        code = match_block.group(1).strip()
        if code and 'tikzpicture' not in code.lower():
            return f'\\begin{{tikzpicture}}\n{code}\n\\end{{tikzpicture}}'
    raise RuntimeError('绘图模型未返回完整的 tikzpicture 源码。')


def request_tikz_completion(host, provider, content_payload, *, timeout: 'int'=None, geometry_context: 'tuple[str, str] | None'=None, geometry_reference: 'bool'=None) -> 'str':
    """Send one TikZ model request with the shared reasoning and parser policy."""
    payload = {'model': provider.model_name, 'messages': [{'role': 'user', 'content': content_payload}], 'stream': False}
    payload = host.apply_model_thinking_policy(payload, provider=provider, task='draw')
    response = host.post_chat_completion(provider, payload, timeout=timeout, check_status=False)
    if response.status_code != 200:
        raise RuntimeError(f'{provider.provider_label} 绘图接口返回 HTTP {response.status_code}')
    ai_message = host.completion_content(response.json(), '绘图模型', max_chars=200000, allow_missing_finish=True)
    if geometry_context is not None:
        context, instruction = geometry_context
        computed = host.render_geometry_reply(ai_message, context=context, instruction=instruction, has_reference=geometry_reference)
        if computed is not None:
            return computed
    return host.extract_tikz_source(ai_message)


def draw_tikz_via_high_model(host, image_path: 'host.Optional[str]', prefer_draw: 'str', latex_content: 'host.Optional[str]'=None, *, instruction: 'str'=None, existing_tikz: 'str'=None, require_image_support: 'bool'=None) -> 'host.Optional[str]':
    """使用指定的高级绘图模型（多模态或纯文本自适应）生成 TikZ 代码。"""
    import base64
    provider = host.resolve_draw_provider(prefer_draw)
    if not provider.api_key:
        print(f'[High Model Draw] 未配置 {provider.credential_label}，降级跳过。')
        return None
    has_reference_image = bool(image_path)
    if has_reference_image and require_image_support and (not provider.supports_image_input):
        raise RuntimeError(f'当前绘图模型 {provider.model_name} 不支持参考图输入，请在 API 设置中选择支持图像的 TikZ 绘图模型。')
    use_image_input = has_reference_image and provider.supports_image_input
    if use_image_input:
        try:
            with open(image_path, 'rb') as f:
                encoded_image = base64.b64encode(f.read()).decode('utf-8')
        except Exception as e:
            print(f'[High Model Draw] 读取裁剪小图 Base64 失败: {str(e)}')
            return None
        suffix = host.Path(image_path).suffix.lower()
        image_media_type = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp'}.get(suffix, 'image/png')
        prompt = host.build_tikz_draw_prompt(latex_content, multimodal=True, instruction=instruction, existing_tikz=existing_tikz)
        content_payload = [{'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': f'data:{image_media_type};base64,{encoded_image}'}}]
    else:
        if not any((latex_content, instruction, existing_tikz)):
            print('[High Model Draw] 绘图模型未获得任何可用输入，跳过。')
            return None
        prompt = host.build_tikz_draw_prompt(latex_content, multimodal=False, instruction=instruction, existing_tikz=existing_tikz)
        content_payload = prompt
    try:
        geometry_context = None
        if not (existing_tikz or '').strip() and ((latex_content or '').strip() or (instruction or '').strip()):
            geometry_context = (latex_content or '', instruction or '')
        return host.request_tikz_completion(provider, content_payload, timeout=host.AI_REQUEST_TIMEOUT_SECONDS, geometry_context=geometry_context, geometry_reference=use_image_input)
    except (host.TikzGeometryError, host.PDFVisionResponseError):
        raise
    except Exception as e:
        print(f'[High Model Draw Error] 大模型请求发生异常: {str(e)}')
    return None


def compile_tikz_to_png(host, tikz_code: 'str', *, context=None, circle_review=None, label_review=None) -> 'str':
    """
    编译 TikZ 代码为 PNG 并存放在静态资源目录中。
    如果编译成功，返回相对路径（如 /static/uploads/tikz_xxx.png）。
    如果编译失败，抛出 Exception 详细说明原因。
    """
    import shutil
    import uuid
    import subprocess
    import os
    import platform
    if platform.system() == 'Darwin':
        mactex_bin = '/Library/TeX/texbin'
        if os.path.exists(mactex_bin) and mactex_bin not in os.environ.get('PATH', ''):
            os.environ['PATH'] = os.environ.get('PATH', '') + os.path.pathsep + mactex_bin
    if not shutil.which('xelatex'):
        raise RuntimeError("系统未检测到 'xelatex' 编译器。请确保您的系统已安装 MacTeX/TeX Live 并将其加入 PATH。")
    try:
        import pymupdf as fitz
    except ImportError:
        raise RuntimeError("Python 环境中未安装 'pymupdf'，无法将 PDF 转换为图像，请运行 'pip install pymupdf' 安装。")
    temp_dir = os.path.join(host.UPLOAD_DIR, '.tikz_temp')
    os.makedirs(temp_dir, exist_ok=True)
    unique_id = uuid.uuid4().hex
    tex_path = os.path.join(temp_dir, f'{unique_id}.tex')
    pdf_path = os.path.join(temp_dir, f'{unique_id}.pdf')
    png_path = os.path.join(temp_dir, f'{unique_id}.png')
    aux_path = os.path.join(temp_dir, f'{unique_id}.aux')
    log_path = os.path.join(temp_dir, f'{unique_id}.log')
    requirements = host.circumcircles(context)
    token = 'MBA' + unique_id[:12]
    instrumented = host.add_anchor_probes(tikz_code, requirements, token)
    tex_content = f'\\documentclass[tikz, border=2mm]{{standalone}}\n\\usepackage{{ctex}}\n\\usepackage{{amsmath}}\n\\usepackage{{amssymb}}\n\\usepackage{{tikz}}\n\\usepackage{{pgfplots}}\n\\pgfplotsset{{compat=1.16}}\n\\usetikzlibrary{{patterns}}\n\\usetikzlibrary{{calc,positioning,intersections,arrows}}\n\\usetikzlibrary{{shapes.geometric,through,decorations.pathmorphing,arrows.meta,quotes,mindmap,shapes.symbols,shapes.arrows,automata,angles,3d,trees,shadows,shapes.callouts,decorations.pathreplacing,decorations.markings}}\n\\begin{{document}}\n{instrumented or tikz_code}\n\\end{{document}}'
    try:
        with open(tex_path, 'w', encoding='utf-8') as f:
            f.write(tex_content)
        result = subprocess.run(['xelatex', '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error', '-file-line-error', '-output-directory=.', os.path.basename(tex_path)], cwd=temp_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=host.TIKZ_COMPILE_TIMEOUT_SECONDS, env=host.build_restricted_tex_environment(temp_dir))
        if result.returncode != 0:
            log_content = ''
            if os.path.exists(log_path):
                try:
                    with open(log_path, 'rb') as lf:
                        raw_log = lf.read()
                        try:
                            log_text = raw_log.decode('utf-8')
                        except UnicodeDecodeError:
                            log_text = raw_log.decode('gbk', errors='replace')
                        lines = log_text.splitlines()
                        error_lines = [line.strip() for line in lines if line.startswith('!')]
                        if error_lines:
                            log_content = '\n'.join(error_lines[:3])
                except Exception:
                    pass
            error_msg = log_content if log_content else 'LaTeX 语法错误，编译失败。'
            raise RuntimeError(f'编译错误: {error_msg}')
        if not os.path.exists(pdf_path):
            raise RuntimeError('编译未生成 PDF 文件。')
        with fitz.open(pdf_path) as doc:
            if len(doc) == 0:
                raise RuntimeError('生成的 PDF 文件为空。')
            page = doc.load_page(0)
            if instrumented and len(doc) == 1:
                audit = host.review_compiled_circles(page, result.stdout.decode(errors='replace'), token, requirements)
                if circle_review is not None:
                    circle_review.update(audit)
            elif circle_review is not None and (requirements or host.wants_circle_review(tikz_code)):
                circle_review.update(status='unverified', message='圆未能与题设中的已知点绑定，请核对预览。')
            if label_review is not None and len(doc) == 1:
                label_review['layout'] = host.review_compiled_labels(page, tikz_code, suggest=label_review['suggest'])
            pix = page.get_pixmap(dpi=150)
            pix.save(png_path)
        if not os.path.exists(png_path):
            raise RuntimeError('PDF 转换 PNG 失败。')
        final_filename = f'tikz_{unique_id}.png'
        final_dest = os.path.join(host.UPLOAD_DIR, final_filename)
        shutil.copy2(png_path, final_dest)
        return f'/{host.UPLOAD_DIR_REL}/{final_filename}'
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'编译等待超过 {host.TIKZ_COMPILE_TIMEOUT_SECONDS} 秒，请检查绘图复杂度、循环或本地 LaTeX 状态。')
    except Exception as e:
        raise RuntimeError(str(e))
    finally:
        for temp_file in [tex_path, pdf_path, png_path, aux_path, log_path]:
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass


def compile_tikz_with_label_review(host, code, *, context=None, adjust=None, circle_review=None):
    first = {'suggest': adjust}
    image_path = host.compile_tikz_to_png(code, context=context, circle_review=circle_review, label_review=first)
    layout = first.get('layout', host.LabelReview())
    if layout.adjustment:
        second = {'suggest': False}
        updated_circles = {} if circle_review is not None else None
        try:
            updated_path = host.compile_tikz_to_png(layout.adjustment, context=context, circle_review=updated_circles, label_review=second)
        except RuntimeError:
            return host.TikzPreview(image_path, code, layout.collisions)
        verified = second.get('layout')
        if verified is not None and (not verified.collisions):
            (host.Path(host.UPLOAD_DIR) / host.Path(image_path).name).unlink(missing_ok=True)
            if circle_review is not None:
                circle_review.clear()
                circle_review.update(updated_circles)
            return host.TikzPreview(updated_path, layout.adjustment)
        (host.Path(host.UPLOAD_DIR) / host.Path(updated_path).name).unlink(missing_ok=True)
    return host.TikzPreview(image_path, code, layout.collisions)
