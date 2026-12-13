"""Ocr service —— 由 main.py 迁入的领域实现。

函数签名保持不变；对 main 命名空间的全局引用经 ``host``（即 main 模块）
晚绑定，保证 ``monkeypatch main.X`` 的测试语义继续生效。
"""



# ---- 以下函数由 main.py 迁入（签名不变；全局引用经 host 晚绑定）----

def auto_crop_image(host, image):
    try:
        from PIL import ImageOps, ImageStat
        gray = image.convert('L')
        stat = ImageStat.Stat(gray)
        mean_val = stat.mean[0]
        if mean_val < 100:
            bbox = image.getbbox()
            if bbox:
                w, h = image.size
                left = max(0, bbox[0] - 8)
                upper = max(0, bbox[1] - 8)
                right = min(w, bbox[2] + 8)
                lower = min(h, bbox[3] + 8)
                return image.crop((left, upper, right, lower))
        elif mean_val > 220:
            inverted = ImageOps.invert(image.convert('RGB'))
            bbox = inverted.getbbox()
            if bbox:
                w, h = image.size
                left = max(0, bbox[0] - 8)
                upper = max(0, bbox[1] - 8)
                right = min(w, bbox[2] + 8)
                lower = min(h, bbox[3] + 8)
                return image.crop((left, upper, right, lower))
    except Exception as e:
        print(f'[Auto Crop] 裁剪失败，返回原图. Error: {str(e)}')
    return image


def ocr_via_provider(host, image_path: 'str', provider: 'host.MultimodalProviderConfig', include_illustration_box: 'bool'=None, *, pdf_page: 'bool'=None, single_question_layout: 'bool'=None, check_cancelled=None, report_attempt=None, page_index: 'int'=None, on_response=None) -> 'str':
    """Use one resolved multimodal provider for formula and text OCR."""
    import base64
    if not provider.supports_image_input:
        raise ValueError(f'{provider.provider_label} 模型 {provider.model_name} 不支持图像输入，请在默认公式识图模型中选择支持图片的模型。')
    print(f'[OCR Flow] 正在向 {provider.provider_label} 提交多模态识别任务: {image_path} (模型: {provider.model_name})...')
    try:
        with open(image_path, 'rb') as image_file:
            encoded_string = base64.b64encode(image_file.read()).decode('utf-8')
    except Exception as e:
        raise RuntimeError(f'读取并对图片进行 Base64 编码失败: {str(e)}')
    if pdf_page and single_question_layout:
        raise ValueError('PDF 页面识别不能使用单题配图协议。')
    prompt = host.build_single_ocr_vision_prompt() if single_question_layout else host.PDF_ORIGINAL_COMMON_OCR_PROMPT if pdf_page else host.COMMON_OCR_PROMPT
    if pdf_page:
        prompt += host.PDF_VISUAL_FIDELITY_RULE
    if include_illustration_box and (not single_question_layout):
        prompt += host.ILLUSTRATION_BOX_PROMPT
    payload = {'model': provider.model_name, 'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{encoded_string}'}}]}], 'stream': False}
    if single_question_layout:
        payload['max_tokens'] = 16384
    payload = host.apply_model_thinking_policy(payload, provider=provider, task='ocr')
    if single_question_layout:
        payload = host.apply_structured_output_policy(payload, provider=provider, system_instruction=host.SINGLE_OCR_STRUCTURED_INSTRUCTIONS)
    if pdf_page:

        def validate(body):
            return {'markdown': host.completion_content(body, 'PDF 页面识别', max_chars=200000, allow_missing_finish=True).strip()}
        result = host.request_pdf_vision(provider, payload, post=host.post_chat_completion, validate=validate, label='PDF 页面识别', stage='page_ocr', page_index=page_index, check_cancelled=check_cancelled, report_attempt=report_attempt, **{'on_response': on_response} if on_response is not None else {})
        return result['markdown']
    timeout = host.AI_REQUEST_TIMEOUT_SECONDS
    response = host.post_chat_completion(provider, payload, timeout=timeout, check_status=False)
    if response.status_code != 200:
        raise RuntimeError(f'{provider.provider_label} API 识别失败: HTTP {response.status_code}')
    res_json = response.json()
    if single_question_layout:
        return host.completion_content(res_json, '单题图文识别', max_chars=host.MAX_OCR_RESPONSE_CHARS, allow_missing_finish=True).strip()
    try:
        choices = res_json.get('choices', [])
        if choices and len(choices) > 0:
            content = choices[0].get('message', {}).get('content', '')
            return content.strip()
        else:
            raise RuntimeError(f'{provider.provider_label} 返回的数据中未包含 Choices 结果。')
    except Exception as e:
        raise RuntimeError(f'解析 {provider.provider_label} 响应数据失败: {str(e)}')
