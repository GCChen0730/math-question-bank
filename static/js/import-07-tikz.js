        function extractLatexBraceGroup(latex, start) {
            if (!latex || start < 0 || latex[start] !== '{') return null;
            let depth = 0;
            for (let i = start; i < latex.length; i++) {
                let slashCount = 0;
                for (let j = i - 1; j >= 0 && latex[j] === '\\'; j--) slashCount++;
                const escaped = slashCount % 2 === 1;
                if (latex[i] === '{' && !escaped) depth++;
                if (latex[i] === '}' && !escaped) {
                    depth--;
                    if (depth === 0) return {content: latex.slice(start + 1, i), end: i + 1};
                }
            }
            return null;
        }

        function findLatexCommandGroup(latex, commands) {
            for (const command of commands) {
                const pattern = new RegExp('\\\\' + command + '\\b', 'g');
                let match;
                while ((match = pattern.exec(latex)) !== null) {
                    let cursor = match.index + match[0].length;
                    while (cursor < latex.length && /\s/.test(latex[cursor])) cursor++;
                    const group = extractLatexBraceGroup(latex, cursor);
                    if (group) return {command, content: group.content};
                }
            }
            return null;
        }

        function extractTitleFromImportSource(source, format) {
            if (format !== 'markdown') return extractTitleFromLatex(source);
            const lines = String(source || '').slice(0, 1500).split(/\r?\n/);
            let fence = null;
            for (const line of lines) {
                const fenceMatch = line.match(/^ {0,3}(`{3,}|~{3,})([^\n]*)$/);
                if (fenceMatch) {
                    if (!fence) fence = {character: fenceMatch[1][0], length: fenceMatch[1].length};
                    else if (fence.character === fenceMatch[1][0]
                            && fenceMatch[1].length >= fence.length
                            && /^[ \t]*$/.test(fenceMatch[2])) fence = null;
                    continue;
                }
                if (fence) continue;
                const heading = line.match(/^\s{0,3}#\s+(.+?)\s*#*\s*$/);
                if (heading) return heading[1].replace(/\*\*([^*]+)\*\*/g, '$1').trim();
            }
            return '';
        }

        function extractTitleFromLatex(latex) {
            if (!latex) return "";
            const commandTitle = findLatexCommandGroup(latex, ['title', 'chead', 'lhead', 'rhead']);
            if (commandTitle) {
                const clean = cleanLatexFormatting(commandTitle.content);
                if (clean && !clean.includes('页') && !clean.includes('绝密')) return clean;
            }

            const topPart = latex.slice(0, 1500);
            const match = topPart.match(/\\begin\s*\{center\}([\s\S]*?)\\end\s*\{center\}/);
            if (match && match[1]) {
                let content = match[1].trim();
                content = content.replace(/\\(large|Large|LARGE|huge|Huge|small|bf|bfseries|it|itshape|sf|tt)/g, '');
                content = content.replace(/\\textbf\s*\{([^}]+)\}/g, '$1');
                content = content.replace(/\\heiti\s*\{([^}]+)\}/g, '$1');
                content = content.replace(/\\kt\s*\{([^}]+)\}/g, '$1');
                content = content.replace(/[\{\}]/g, '');
                
                const lines = content.split('\n').map(l => l.trim()).filter(l => l && !l.startsWith('%') && !l.includes('\\includegraphics') && !l.includes('\\chead') && !l.includes('\\lhead'));
                if (lines.length > 0) {
                    for (let line of lines) {
                        line = cleanLatexFormatting(line);
                        if (line.includes("中学") || line.includes("试卷") || line.includes("试题") || line.includes("考试") || line.includes("期") || line.includes("测试") || line.includes("年")) {
                            return line;
                        }
                    }
                    return cleanLatexFormatting(lines[0]);
                }
            }
            
            return "";
        }

        function cleanLatexFormatting(str) {
            if (!str) return "";
            let cleaned = str;
            for (let i = 0; i < 5; i++) {
                const next = cleaned
                    .replace(/\\text(?:bf|it|sf|tt)\s*\{([^{}]*)\}/g, '$1')
                    .replace(/\\(?:heiti|kt|kaishu|songti|fangsong)\s*\{([^{}]*)\}/g, '$1');
                if (next === cleaned) break;
                cleaned = next;
            }
            return cleaned
                .replace(/\\(large|Large|LARGE|huge|Huge|small|bf|bfseries|it|itshape|sf|tt)/g, '')
                .replace(/\\sffamily/g, '')
                .replace(/\\centering/g, '')
                .replace(/[\{\}]/g, '')
                .replace(/\\\\/g, '')
                .trim();
        }

        document.addEventListener('DOMContentLoaded', () => {
            setupRelatedQuestionPicker();
            setupImportFileHandlers();

            // ================== Shared on-demand multimodal TikZ workbench ==================
            const tikzWorkbenchState = {
                target: 'answer',
                referenceFile: null,
                referenceObjectUrl: '',
                referencePath: '',
                compiledPath: '',
                compiledCode: '',
                editingAssetId: null,
                caretStart: 0,
                caretEnd: 0,
                busy: false,
                editorSession: null
            };

            function setTikzWorkbenchStatus(text, tone = 'idle') {
                const status = document.getElementById('answerTikzWorkbenchStatus');
                if (!status) return;
                status.textContent = text;
                const tones = {
                    idle: 'bg-slate-100 text-slate-500',
                    busy: 'bg-indigo-50 text-indigo-700',
                    success: 'bg-emerald-50 text-emerald-700',
                    error: 'bg-red-50 text-red-700',
                    warning: 'bg-amber-50 text-amber-700'
                };
                status.className = `rounded-md px-2 py-1 text-[10px] font-semibold ${tones[tone] || tones.idle}`;
            }

            function setTikzWorkbenchBusy(isBusy, message = '') {
                tikzWorkbenchState.busy = isBusy;
                const loading = document.getElementById('answerTikzWorkbenchLoading');
                const loadingText = document.getElementById('answerTikzWorkbenchLoadingText');
                const generateButton = document.getElementById('generateAnswerTikzBtn');
                const compileButton = document.getElementById('compileTikzWorkbenchBtn');
                const insertButton = document.getElementById('insertAnswerTikzWorkbenchBtn');
                const source = document.getElementById('answerTikzWorkbenchCode');
                if (loading) {
                    loading.classList.toggle('hidden', !isBusy);
                    loading.classList.toggle('flex', isBusy);
                }
                if (loadingText && message) loadingText.textContent = message;
                for (const button of [generateButton, compileButton]) {
                    if (!button) continue;
                    button.disabled = isBusy;
                    button.setAttribute('aria-busy', String(isBusy));
                }
                if (insertButton) {
                    const compiledSourceIsCurrent = Boolean(
                        tikzWorkbenchState.compiledPath
                        && source
                        && source.value.trim() === tikzWorkbenchState.compiledCode
                    );
                    insertButton.disabled = isBusy || !compiledSourceIsCurrent;
                }
                if (isBusy) setTikzWorkbenchStatus(message || '处理中…', 'busy');
            }

            function resetTikzWorkbenchPreview() {
                tikzWorkbenchState.compiledPath = '';
                tikzWorkbenchState.compiledCode = '';
                const preview = document.getElementById('answerTikzWorkbenchPreviewImage');
                const placeholder = document.getElementById('answerTikzWorkbenchPlaceholder');
                const insertButton = document.getElementById('insertAnswerTikzWorkbenchBtn');
                if (preview) {
                    preview.src = '';
                    preview.classList.add('hidden');
                }
                if (placeholder) placeholder.classList.remove('hidden');
                if (insertButton) insertButton.disabled = true;
            }

            function clearTikzReference() {
                if (tikzWorkbenchState.referenceObjectUrl) {
                    URL.revokeObjectURL(tikzWorkbenchState.referenceObjectUrl);
                }
                tikzWorkbenchState.referenceFile = null;
                tikzWorkbenchState.referenceObjectUrl = '';
                tikzWorkbenchState.referencePath = '';
                const input = document.getElementById('answerTikzReferenceInput');
                const preview = document.getElementById('answerTikzReferencePreview');
                const previewWrap = document.getElementById('answerTikzReferencePreviewWrap');
                const placeholder = document.getElementById('answerTikzReferencePlaceholder');
                if (input) input.value = '';
                if (preview) preview.src = '';
                if (previewWrap) {
                    previewWrap.classList.add('hidden');
                    previewWrap.classList.remove('flex');
                }
                if (placeholder) placeholder.classList.remove('hidden');
            }

            function setTikzReferencePath(path, sourceLabel = '已载入题目参考图') {
                const safePath = window.MathBankSafe.safeImageUrl(path);
                if (!safePath) return;
                clearTikzReference();
                tikzWorkbenchState.referencePath = safePath;
                const preview = document.getElementById('answerTikzReferencePreview');
                const previewWrap = document.getElementById('answerTikzReferencePreviewWrap');
                const placeholder = document.getElementById('answerTikzReferencePlaceholder');
                if (preview) preview.src = safePath;
                if (previewWrap) {
                    previewWrap.classList.remove('hidden');
                    previewWrap.classList.add('flex');
                }
                if (placeholder) placeholder.classList.add('hidden');
                setTikzWorkbenchStatus(sourceLabel, 'success');
            }

            function setTikzReferenceFile(file) {
                if (!file) return;
                if (!String(file.type || '').startsWith('image/')) {
                    showToast('参考文件必须是图片。', 'error');
                    return;
                }
                const imageLimit = window.MathBankLimits?.image_upload_bytes || 10 * 1024 * 1024;
                if (file.size > imageLimit) {
                    showToast(`参考图不能超过 ${imageLimit / (1024 * 1024)}MB。`, 'error');
                    return;
                }
                clearTikzReference();
                resetTikzWorkbenchPreview();
                tikzWorkbenchState.referenceFile = file;
                tikzWorkbenchState.referenceObjectUrl = URL.createObjectURL(file);
                const preview = document.getElementById('answerTikzReferencePreview');
                const previewWrap = document.getElementById('answerTikzReferencePreviewWrap');
                const placeholder = document.getElementById('answerTikzReferencePlaceholder');
                if (preview) preview.src = tikzWorkbenchState.referenceObjectUrl;
                if (previewWrap) {
                    previewWrap.classList.remove('hidden');
                    previewWrap.classList.add('flex');
                }
                if (placeholder) placeholder.classList.add('hidden');
                setTikzWorkbenchStatus('已添加参考图，请生成绘图', 'success');
            }

            function tikzContextText() {
                const useContext = document.getElementById('answerTikzUseContext');
                if (useContext && !useContext.checked) return '';
                const content = document.getElementById('editContent').value.trim();
                const answer = document.getElementById('editAnswerMarkdown').value.trim();
                if (tikzWorkbenchState.target === 'content') {
                    return `【题干】\n${content || '暂无'}`;
                }
                return `【题干】\n${content || '暂无'}\n\n【当前解答】\n${answer || '暂无'}`;
            }

            function normalizedTikzAssets(target) {
                const assets = target === 'content'
                    ? TikzState.contentAssets
                    : TikzState.answerAssets;
                if (!Array.isArray(assets)) return [];
                return assets.filter(asset => {
                    return asset && typeof asset === 'object'
                        && typeof asset.id === 'string'
                        && window.MathBankSafe.safeImageUrl(asset.image_path)
                        && typeof asset.tikz_code === 'string'
                        && (!asset.reference_image_path || window.MathBankSafe.safeImageUrl(asset.reference_image_path));
                });
            }

            function normalizedContentTikzAssets() {
                return normalizedTikzAssets('content');
            }

            function normalizedAnswerTikzAssets() {
                return normalizedTikzAssets('answer');
            }

            function registerAutoTikzAsset(target, { tikzCode, imagePath, referenceImagePath }) {
                const safeImagePath = window.MathBankSafe.safeImageUrl(imagePath);
                const safeReferencePath = window.MathBankSafe.safeImageUrl(referenceImagePath);
                if (!tikzCode || !safeImagePath) return;
                const assets = target === 'content'
                    ? TikzState.contentAssets
                    : TikzState.answerAssets;
                const existingIndex = assets.findIndex(
                    asset => asset.image_path === safeImagePath
                );
                const asset = {
                    id: existingIndex >= 0
                        ? assets[existingIndex].id
                        : `tikz_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
                    image_path: safeImagePath,
                    tikz_code: tikzCode,
                    instruction: ''
                };
                if (safeReferencePath) asset.reference_image_path = safeReferencePath;
                if (existingIndex >= 0) assets.splice(existingIndex, 1, asset);
                else assets.push(asset);
                const uploadedPaths = target === 'content' ? uploadedImages : uploadedAnswerImages;
                if (!uploadedPaths.includes(safeImagePath)) {
                    uploadedPaths.push(safeImagePath);
                }
                if (typeof renderIllustrationBadges === 'function') renderIllustrationBadges();
                if (target === 'content') window.renderContentTikzAssets();
                else window.renderAnswerTikzAssets();
            }

            window.registerAutoContentTikzAsset = function(payload) {
                registerAutoTikzAsset('content', payload);
            };

            window.registerAutoAnswerTikzAsset = function(payload) {
                registerAutoTikzAsset('answer', payload);
            };

            function renderTikzAssetCollection(target) {
                const isContent = target === 'content';
                const assets = normalizedTikzAssets(target);
                if (isContent) TikzState.contentAssets = assets;
                else TikzState.answerAssets = assets;
                const panel = document.getElementById(
                    isContent ? 'contentTikzAssetsPanel' : 'answerTikzAssetsPanel'
                );
                const list = document.getElementById(
                    isContent ? 'contentTikzAssetsList' : 'answerTikzAssetsList'
                );
                const count = document.getElementById(
                    isContent ? 'contentTikzAssetsCount' : 'answerTikzAssetsCount'
                );
                if (!panel || !list || !count) return;
                list.replaceChildren();
                count.textContent = `${assets.length} 幅`;
                panel.classList.toggle('hidden', assets.length === 0);

                assets.forEach((asset, index) => {
                    const safePath = window.MathBankSafe.safeImageUrl(asset.image_path);
                    const card = document.createElement('div');
                    card.className = `answer-tikz-asset-card${isContent ? ' content-tikz-asset-card' : ''}`;

                    const image = document.createElement('img');
                    image.src = safePath;
                    image.alt = `${isContent ? '题干' : '解答'} TikZ 插图 ${index + 1} 缩略图`;
                    image.loading = 'lazy';
                    image.decoding = 'async';

                    const label = document.createElement('span');
                    label.className = 'min-w-0 max-w-[140px]';
                    const labelTitle = document.createElement('span');
                    labelTitle.className = 'block truncate text-[11px] font-semibold';
                    labelTitle.textContent = `${isContent ? '题干' : '解答'} TikZ 绘图 ${index + 1}`;
                    const labelMeta = document.createElement('span');
                    labelMeta.className = 'mt-0.5 block truncate text-[9px] text-slate-500';
                    labelMeta.textContent = asset.reference_image_path
                        ? (isContent ? '已绑定题目参考图' : '已绑定解答参考图')
                        : '可继续编辑';
                    label.append(labelTitle, labelMeta);

                    const editButton = document.createElement('button');
                    editButton.type = 'button';
                    editButton.className = 'flex min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center text-indigo-600 transition-colors hover:bg-indigo-50 focus:outline-none focus:ring-2 focus:ring-indigo-500/25';
                    editButton.setAttribute('aria-label', `修改${isContent ? '题干' : '解答'} TikZ 绘图 ${index + 1}`);
                    editButton.innerHTML = '<i class="fa-solid fa-pen" aria-hidden="true"></i>';
                    editButton.addEventListener('click', () => {
                        if (isContent) window.openContentTikzWorkbench(asset.id);
                        else window.openAnswerTikzWorkbench(asset.id);
                    });

                    const deleteButton = document.createElement('button');
                    deleteButton.type = 'button';
                    deleteButton.className = 'flex min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center text-slate-400 transition-colors hover:bg-red-50 hover:text-red-600 focus:outline-none focus:ring-2 focus:ring-red-500/25';
                    deleteButton.setAttribute('aria-label', `删除${isContent ? '题干' : '解答'} TikZ 绘图 ${index + 1}`);
                    deleteButton.innerHTML = '<i class="fa-solid fa-xmark" aria-hidden="true"></i>';
                    deleteButton.addEventListener('click', () => {
                        if (isContent) window.deleteContentTikzAsset(asset.id);
                        else window.deleteAnswerTikzAsset(asset.id);
                    });

                    card.append(image, label, editButton, deleteButton);
                    list.appendChild(card);
                });
            }

            window.renderContentTikzAssets = function() {
                renderTikzAssetCollection('content');
            };

            window.renderAnswerTikzAssets = function() {
                renderTikzAssetCollection('answer');
            };

            window.openTikzWorkbench = function(target = 'answer', assetId = null) {
                const modal = document.getElementById('answerTikzWorkbenchModal');
                const surface = modal && modal.querySelector('[data-modal-surface]');
                const normalizedTarget = target === 'content' ? 'content' : 'answer';
                const targetInput = document.getElementById(
                    normalizedTarget === 'content' ? 'editContent' : 'editAnswerMarkdown'
                );
                if (!modal || !surface || !targetInput) return;

                const asset = assetId
                    ? normalizedTikzAssets(normalizedTarget).find(item => item.id === assetId)
                    : null;
                tikzWorkbenchState.editorSession = EditorState.snapshot();
                tikzWorkbenchState.target = normalizedTarget;
                tikzWorkbenchState.editingAssetId = asset ? asset.id : null;
                tikzWorkbenchState.caretStart = targetInput.selectionStart || 0;
                tikzWorkbenchState.caretEnd = targetInput.selectionEnd || tikzWorkbenchState.caretStart;
                clearTikzReference();
                resetTikzWorkbenchPreview();

                document.getElementById('answerTikzInstruction').value = asset ? (asset.instruction || '') : '';
                document.getElementById('answerTikzWorkbenchCode').value = asset ? asset.tikz_code : '';
                const targetLabel = normalizedTarget === 'content' ? '题干' : '解答';
                document.getElementById('answerTikzWorkbenchHeading').textContent = asset
                    ? `修改${targetLabel} TikZ 绘图`
                    : `新增${targetLabel} TikZ 绘图`;
                document.getElementById('tikzWorkbenchTargetBadge').textContent = asset
                    ? `修改${targetLabel}绘图`
                    : `新增到${targetLabel}`;
                document.getElementById('insertAnswerTikzWorkbenchLabel').textContent = asset
                    ? `更新${targetLabel}中的绘图`
                    : `新增到${targetLabel}当前光标位置`;
                document.getElementById('tikzWorkbenchDescription').textContent = asset
                    ? `修改当前${targetLabel}绘图；预览通过后只更新这一幅图。`
                    : `创建一幅新的${targetLabel}绘图；不会覆盖已有绘图。`;
                document.getElementById('tikzWorkbenchContextHint').textContent = normalizedTarget === 'content'
                    ? '向 AI 提供当前题干，用于校正点名和几何关系。'
                    : '向 AI 提供题干与已输入解答，用于校正点名和几何关系。';
                document.getElementById('tikzWorkbenchInsertHint').textContent = asset
                    ? `预览通过后只更新当前${targetLabel}绘图，不会新增副本。`
                    : `预览通过后新增到${targetLabel}当前光标位置，不会覆盖已有绘图。`;
                document.getElementById('tikzWorkbenchReferenceHint').textContent = normalizedTarget === 'content'
                    ? '如果该图由 OCR 自动生成，此处会直接载入当时的原题图。'
                    : '建议只截取几何插图区域，AI 将参考其拓扑、标注与实虚线。';

                if (asset && asset.reference_image_path) {
                    setTikzReferencePath(
                        asset.reference_image_path,
                        normalizedTarget === 'content' ? '已载入 OCR 原题参考图' : '已载入参考图'
                    );
                }

                if (asset) {
                    const safePath = window.MathBankSafe.safeImageUrl(asset.image_path);
                    if (safePath) {
                        const preview = document.getElementById('answerTikzWorkbenchPreviewImage');
                        document.getElementById('answerTikzWorkbenchPlaceholder').classList.add('hidden');
                        preview.src = safePath;
                        preview.classList.remove('hidden');
                        tikzWorkbenchState.compiledPath = safePath;
                        tikzWorkbenchState.compiledCode = asset.tikz_code;
                        document.getElementById('insertAnswerTikzWorkbenchBtn').disabled = false;
                        setTikzWorkbenchStatus(
                            asset.reference_image_path ? '已载入源码与参考图' : '已载入可编辑源码',
                            'success'
                        );
                    } else {
                        setTikzWorkbenchStatus('已载入源码，请编译预览', 'warning');
                    }
                } else {
                    setTikzWorkbenchStatus('等待输入', 'idle');
                }

                modal.classList.remove('hidden');
                modal.classList.add('flex');
                window.MathBankModal.open(modal, { onEscape: window.closeTikzWorkbench });
                requestAnimationFrame(() => {
                    modal.classList.remove('opacity-0');
                    surface.classList.remove('scale-95');
                    surface.classList.add('scale-100');
                });
            };

            window.openContentTikzWorkbench = function(assetId = null) {
                window.openTikzWorkbench('content', assetId);
            };

            window.openAnswerTikzWorkbench = function(assetId = null) {
                window.openTikzWorkbench('answer', assetId);
            };

            window.closeTikzWorkbench = function() {
                if (tikzWorkbenchState.busy) {
                    showToast('TikZ 正在生成或编译，请稍候。', 'info');
                    return;
                }
                const modal = document.getElementById('answerTikzWorkbenchModal');
                const surface = modal && modal.querySelector('[data-modal-surface]');
                if (!modal || modal.classList.contains('hidden')) return;
                window.MathBankModal.close(modal);
                modal.classList.add('opacity-0');
                if (surface) {
                    surface.classList.remove('scale-100');
                    surface.classList.add('scale-95');
                }
                setTimeout(() => {
                    modal.classList.add('hidden');
                    modal.classList.remove('flex');
                    clearTikzReference();
                }, 200);
            };

            async function renderTikzWorkbenchCode(tikzCode, { adjustLabels = false } = {}) {
                const formData = new FormData();
                formData.append('tikz_code', tikzCode);
                formData.append('context', tikzContextText());
                formData.append('review_labels', 'true');
                if (adjustLabels) formData.append('adjust_labels', 'true');
                const response = await fetch('/api/render_tikz', { method: 'POST', body: formData });
                const data = await response.json().catch(() => ({}));
                if (!response.ok || data.status !== 'success') {
                    throw new Error(data.detail || data.message || 'TikZ 编译失败');
                }
                if (!EditorState.isCurrent(tikzWorkbenchState.editorSession)) {
                    throw new Error('当前编辑题目已变更，本次绘图结果已丢弃。');
                }
                const source = document.getElementById('answerTikzWorkbenchCode');
                if (source.value.trim() !== tikzCode.trim()) {
                    throw new Error('源码在编译期间已修改，请重新预览。');
                }
                const safePath = window.MathBankSafe.safeImageUrl(data.image_path);
                if (!safePath) throw new Error('服务器返回了无效的预览图路径。');
                const compiledCode = data.tikz_code || tikzCode;
                if (data.tikz_code) source.value = compiledCode;

                const preview = document.getElementById('answerTikzWorkbenchPreviewImage');
                document.getElementById('answerTikzWorkbenchPlaceholder').classList.add('hidden');
                preview.src = `${safePath}?t=${Date.now()}`;
                preview.classList.remove('hidden');
                tikzWorkbenchState.compiledPath = safePath;
                tikzWorkbenchState.compiledCode = compiledCode.trim();
                document.getElementById('insertAnswerTikzWorkbenchBtn').disabled = false;
                if (data.label_collisions?.length) {
                    setTikzWorkbenchStatus(`${data.label_collisions.join('、')} 标注与线条重叠，请调整`, 'warning');
                } else if (data.circle_review?.status === 'unverified') {
                    setTikzWorkbenchStatus('编译成功，圆的几何条件待核对', 'warning');
                } else {
                    setTikzWorkbenchStatus(
                        tikzWorkbenchState.editingAssetId ? '编译成功，可更新' : '编译成功，可新增',
                        'success'
                    );
                }
                return safePath;
            }

            window.generateTikzWithAI = async function() {
                const instruction = document.getElementById('answerTikzInstruction').value.trim();
                const existingTikz = document.getElementById('answerTikzWorkbenchCode').value.trim();
                if (
                    !instruction
                    && !existingTikz
                    && !tikzWorkbenchState.referenceFile
                    && !tikzWorkbenchState.referencePath
                ) {
                    showToast('请输入绘图要求、添加参考图或填入 TikZ 源码。', 'error');
                    return;
                }
                setTikzWorkbenchBusy(true, 'AI 正在构造几何关系…');
                try {
                    const formData = new FormData();
                    formData.append('instruction', instruction);
                    formData.append('context', tikzContextText());
                    formData.append('existing_tikz', existingTikz);
                    if (tikzWorkbenchState.referenceFile) {
                        formData.append('reference_image', tikzWorkbenchState.referenceFile);
                    } else if (tikzWorkbenchState.referencePath) {
                        formData.append('reference_image_path', tikzWorkbenchState.referencePath);
                    }
                    const response = await fetch('/api/ai/draw_tikz', { method: 'POST', body: formData });
                    const data = await response.json().catch(() => ({}));
                    if (!response.ok || data.status !== 'success' || !data.tikz_code) {
                        throw new Error(data.detail || data.message || 'AI 未返回可用的 TikZ 源码');
                    }
                    if (!EditorState.isCurrent(tikzWorkbenchState.editorSession)) return;
                    if (data.reference_image_path) {
                        setTikzReferencePath(
                            data.reference_image_path,
                            '已保留新参考图，保存题目后将清理旧图'
                        );
                    }
                    document.getElementById('answerTikzWorkbenchCode').value = data.tikz_code;
                    document.getElementById('answerTikzSourceDetails').open = false;
                    setTikzWorkbenchBusy(true, '源码已生成，正在安全编译…');
                    await renderTikzWorkbenchCode(data.tikz_code, { adjustLabels: true });
                } catch (error) {
                    setTikzWorkbenchStatus('生成或编译失败', 'error');
                    showToast(error.message || 'AI TikZ 绘图失败', 'error');
                } finally {
                    setTikzWorkbenchBusy(false);
                }
            };

            window.compileTikzWorkbench = async function() {
                const tikzCode = document.getElementById('answerTikzWorkbenchCode').value.trim();
                if (!tikzCode) {
                    showToast('请先输入或生成 TikZ 源码。', 'error');
                    return;
                }
                setTikzWorkbenchBusy(true, '正在安全编译 TikZ…');
                try {
                    await renderTikzWorkbenchCode(tikzCode);
                } catch (error) {
                    setTikzWorkbenchStatus('编译失败', 'error');
                    document.getElementById('answerTikzSourceDetails').open = true;
                    showToast(error.message || 'TikZ 编译失败', 'error');
                } finally {
                    setTikzWorkbenchBusy(false);
                }
            };

            function insertMarkdownAtSavedCursor(textarea, markdown) {
                const start = Math.min(tikzWorkbenchState.caretStart, textarea.value.length);
                const end = Math.min(tikzWorkbenchState.caretEnd, textarea.value.length);
                const before = textarea.value.slice(0, start);
                const after = textarea.value.slice(end);
                const prefix = before && !before.endsWith('\n\n') ? (before.endsWith('\n') ? '\n' : '\n\n') : '';
                const suffix = after && !after.startsWith('\n\n') ? (after.startsWith('\n') ? '\n' : '\n\n') : '';
                const insertion = `${prefix}${markdown}${suffix}`;
                textarea.value = before + insertion + after;
                const nextPosition = before.length + insertion.length;
                textarea.setSelectionRange(nextPosition, nextPosition);
            }

            window.applyTikzWorkbench = function() {
                const tikzCode = document.getElementById('answerTikzWorkbenchCode').value.trim();
                const imagePath = window.MathBankSafe.safeImageUrl(tikzWorkbenchState.compiledPath);
                if (!imagePath || !tikzCode || tikzCode !== tikzWorkbenchState.compiledCode) {
                    showToast('源码已改动或尚未编译，请先点击“编译预览”。', 'error');
                    return;
                }
                if (!EditorState.isCurrent(tikzWorkbenchState.editorSession)) {
                    showToast('当前编辑题目已变更，请重新打开绘图工作台。', 'error');
                    return;
                }

                const instruction = document.getElementById('answerTikzInstruction').value.trim();
                const referencePath = window.MathBankSafe.safeImageUrl(
                    tikzWorkbenchState.referencePath
                );
                if (tikzWorkbenchState.target === 'content') {
                    const contentInput = document.getElementById('editContent');
                    if (!contentInput) return;
                    const editingIndex = TikzState.contentAssets.findIndex(
                        asset => asset.id === tikzWorkbenchState.editingAssetId
                    );
                    const assetId = editingIndex >= 0
                        ? TikzState.contentAssets[editingIndex].id
                        : `tikz_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
                    const nextAsset = {
                        id: assetId,
                        image_path: imagePath,
                        tikz_code: tikzCode,
                        instruction: instruction
                    };
                    if (referencePath) nextAsset.reference_image_path = referencePath;

                    let oldPath = '';
                    if (editingIndex >= 0) {
                        oldPath = TikzState.contentAssets[editingIndex].image_path;
                        if (oldPath && contentInput.value.includes(oldPath)) {
                            contentInput.value = contentInput.value.split(oldPath).join(imagePath);
                        } else if (!contentInput.value.includes(imagePath)) {
                            insertMarkdownAtSavedCursor(contentInput, `![TikZ 几何图](${imagePath})`);
                        }
                        TikzState.contentAssets.splice(editingIndex, 1, nextAsset);
                    } else {
                        insertMarkdownAtSavedCursor(contentInput, `![TikZ 几何图](${imagePath})`);
                        TikzState.contentAssets.push(nextAsset);
                    }
                    if (!uploadedImages.includes(imagePath)) uploadedImages.push(imagePath);
                    contentInput.dispatchEvent(new Event('input'));
                    if (oldPath && oldPath !== imagePath) {
                        removeUploadedPathIfUnused(oldPath);
                    }
                    renderIllustrationBadges();
                    window.renderContentTikzAssets();
                    window.closeTikzWorkbench();
                    contentInput.focus({ preventScroll: true });
                    showToast(editingIndex >= 0
                        ? 'TikZ 绘图已更新，请保存题目。'
                        : '已新增一幅 TikZ 绘图到题干。');
                    return;
                }

                const answerInput = document.getElementById('editAnswerMarkdown');
                const editingIndex = TikzState.answerAssets.findIndex(
                    asset => asset.id === tikzWorkbenchState.editingAssetId
                );
                const assetId = editingIndex >= 0
                    ? TikzState.answerAssets[editingIndex].id
                    : `tikz_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
                const nextAsset = {
                    id: assetId,
                    image_path: imagePath,
                    tikz_code: tikzCode,
                    instruction: instruction
                };
                if (referencePath) nextAsset.reference_image_path = referencePath;

                if (editingIndex >= 0) {
                    const oldPath = TikzState.answerAssets[editingIndex].image_path;
                    if (answerInput.value.includes(oldPath)) {
                        answerInput.value = answerInput.value.split(oldPath).join(imagePath);
                    } else {
                        insertMarkdownAtSavedCursor(answerInput, `![TikZ 几何图](${imagePath})`);
                    }
                    TikzState.answerAssets.splice(editingIndex, 1, nextAsset);
                } else {
                    insertMarkdownAtSavedCursor(answerInput, `![TikZ 几何图](${imagePath})`);
                    TikzState.answerAssets.push(nextAsset);
                }

                answerInput.dispatchEvent(new Event('input'));
                if (typeof window.syncAnswerImagesFromMarkdown === 'function') {
                    window.syncAnswerImagesFromMarkdown();
                }
                window.renderAnswerTikzAssets();
                window.closeTikzWorkbench();
                answerInput.focus({ preventScroll: true });
                showToast(editingIndex >= 0 ? 'TikZ 绘图已更新，请保存题目。' : '已新增一幅 TikZ 绘图到解答。');
            };

            function removeUploadedPathIfUnused(path, excludedAsset = null) {
                const safePath = window.MathBankSafe.safeImageUrl(path);
                if (!safePath) return;
                const content = document.getElementById('editContent').value;
                const answer = document.getElementById('editAnswerMarkdown').value;
                if (content.includes(safePath) || answer.includes(safePath)) return;
                const usedByContentAsset = normalizedContentTikzAssets().some(asset => {
                    return !(excludedAsset && excludedAsset.target === 'content' && asset.id === excludedAsset.id)
                        && (asset.image_path === safePath || asset.reference_image_path === safePath);
                });
                if (usedByContentAsset) return;
                const usedByAnswerAsset = normalizedAnswerTikzAssets().some(asset => {
                    return !(excludedAsset && excludedAsset.target === 'answer' && asset.id === excludedAsset.id)
                        && (asset.image_path === safePath || asset.reference_image_path === safePath);
                });
                if (usedByAnswerAsset) return;
                uploadedImages = uploadedImages.filter(item => item !== safePath);
            }

            window.deleteContentTikzAsset = function(assetId) {
                const asset = normalizedContentTikzAssets().find(item => item.id === assetId);
                if (!asset || !confirm('确定从题干中删除这幅 TikZ 绘图吗？')) return;
                const contentInput = document.getElementById('editContent');
                if (asset.image_path) {
                    const escapedPath = asset.image_path.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                    contentInput.value = contentInput.value
                        .replace(new RegExp(`!\\[[^\\]]*\\]\\(${escapedPath}\\)`, 'g'), '')
                        .replace(/\n{3,}/g, '\n\n');
                }
                const referencePath = asset.reference_image_path;
                TikzState.contentAssets = TikzState.contentAssets.filter(item => item.id !== assetId);
                contentInput.dispatchEvent(new Event('input'));
                removeUploadedPathIfUnused(asset.image_path, { target: 'content', id: assetId });
                removeUploadedPathIfUnused(referencePath, { target: 'content', id: assetId });
                renderIllustrationBadges();
                window.renderContentTikzAssets();
                showToast('TikZ 绘图已从题干中移除。', 'info');
            };

            window.deleteAnswerTikzAsset = function(assetId) {
                const asset = normalizedAnswerTikzAssets().find(item => item.id === assetId);
                if (!asset || !confirm('确定从解答中删除这幅 TikZ 绘图吗？')) return;
                const answerInput = document.getElementById('editAnswerMarkdown');
                const escapedPath = asset.image_path.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                answerInput.value = answerInput.value
                    .replace(new RegExp(`!\\[[^\\]]*\\]\\(${escapedPath}\\)`, 'g'), '')
                    .replace(/\n{3,}/g, '\n\n');
                TikzState.answerAssets = TikzState.answerAssets.filter(item => item.id !== assetId);
                answerInput.dispatchEvent(new Event('input'));
                if (typeof window.syncAnswerImagesFromMarkdown === 'function') window.syncAnswerImagesFromMarkdown();
                removeUploadedPathIfUnused(asset.image_path, { target: 'answer', id: assetId });
                removeUploadedPathIfUnused(asset.reference_image_path, { target: 'answer', id: assetId });
                renderIllustrationBadges();
                window.renderAnswerTikzAssets();
                showToast('TikZ 绘图已从解答中移除。', 'info');
            };

            const referenceInput = document.getElementById('answerTikzReferenceInput');
            const referenceDropZone = document.getElementById('answerTikzReferenceDropZone');
            const removeReferenceButton = document.getElementById('removeAnswerTikzReferenceBtn');
            const workbenchModal = document.getElementById('answerTikzWorkbenchModal');
            referenceInput.addEventListener('change', () => setTikzReferenceFile(referenceInput.files[0]));
            referenceDropZone.addEventListener('click', event => {
                if (!event.target.closest('#removeAnswerTikzReferenceBtn')) referenceInput.click();
            });
            referenceDropZone.addEventListener('keydown', event => {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    referenceInput.click();
                }
            });
            referenceDropZone.addEventListener('dragover', event => {
                event.preventDefault();
                referenceDropZone.classList.add('border-indigo-500', 'bg-indigo-50');
            });
            referenceDropZone.addEventListener('dragleave', () => {
                referenceDropZone.classList.remove('border-indigo-500', 'bg-indigo-50');
            });
            referenceDropZone.addEventListener('drop', event => {
                event.preventDefault();
                referenceDropZone.classList.remove('border-indigo-500', 'bg-indigo-50');
                setTikzReferenceFile(event.dataTransfer.files[0]);
            });
            removeReferenceButton.addEventListener('click', event => {
                event.stopPropagation();
                clearTikzReference();
                setTikzWorkbenchStatus('参考图已移除', 'idle');
            });
            workbenchModal.addEventListener('paste', event => {
                const imageItem = Array.from(event.clipboardData && event.clipboardData.items || [])
                    .find(item => item.type && item.type.startsWith('image/'));
                if (!imageItem) return;
                event.preventDefault();
                setTikzReferenceFile(imageItem.getAsFile());
            });
            document.getElementById('answerTikzWorkbenchCode').addEventListener('input', event => {
                if (event.target.value.trim() !== tikzWorkbenchState.compiledCode) {
                    document.getElementById('insertAnswerTikzWorkbenchBtn').disabled = true;
                    setTikzWorkbenchStatus('源码已修改，请重新编译', 'warning');
                }
            });
            window.renderAnswerTikzAssets();

            window.extractTikzCodeFromTextarea = function(textareaId) {
                const textarea = document.getElementById(textareaId);
                if (!textarea) return;
                
                let text = textarea.value;
                const tikzRegex = /(\\begin\s*\{\s*tikzpicture\s*\}[\s\S]*?\\end\s*\{\s*tikzpicture\s*\})/i;
                const match = text.match(tikzRegex);
                
                if (match) {
                    const tikzBlock = match[1].trim();
                    const isContent = (textareaId === 'editContent');

                    // Clear from textarea
                    text = text.replace(tikzRegex, '').trim();
                    textarea.value = text;
                    textarea.dispatchEvent(new Event('input'));
                    
                    if (typeof window.openTikzWorkbench === 'function') {
                        const editorSession = EditorState.snapshot();
                        const targetName = isContent ? '题干' : '解答';
                        showToast(`🎉 检测到${targetName}中的 TikZ 代码！已自动提取并开始编译。`, 'info');
                        setTimeout(() => {
                            if (!EditorState.isCurrent(editorSession)) return;
                            window.openTikzWorkbench(isContent ? 'content' : 'answer');
                            const workbenchCode = document.getElementById('answerTikzWorkbenchCode');
                            if (workbenchCode) workbenchCode.value = tikzBlock;
                            window.compileTikzWorkbench();
                        }, 200);
                    }
                }
            };
        });

        // 单题一键补全/重生成 AI 解答
        async function generateSingleAnswer(index) {
            const answerGeneration = parsedQuestionsGeneration;
            const q = parsedQuestionsData[index];
            if (!q) return;
            const card = document.getElementById(`parsed-card-${index}`);
            if (!card) return;
            const answerSnapshot = parsedSourceReviewSnapshot(index, q);
            const [answerContent] = JSON.parse(answerSnapshot);
            if (!answerContent.trim()) {
                showToast(`第 ${index + 1} 题的题干内容不能为空。`, 'warning');
                return;
            }
            const requestIsCurrent = () => isParsedQuestionSaveContextCurrent(
                answerGeneration,
                index,
                q
            );

            const btn = card.querySelector('.card-solve-btn');
            const answerTextarea = card.querySelector('.card-answer-textarea');
            const answerPrev = card.querySelector('.card-answer-preview');
            
            if (btn) {
                btn.disabled = true;
                btn.innerHTML = '<i class="fa-solid fa-spinner animate-spin"></i><span>AI 解答中...</span>';
            }
            if (answerPrev) {
                answerPrev.innerHTML = '<div class="flex items-center space-x-2 text-indigo-600 font-bold text-xs py-2"><i class="fa-solid fa-brain animate-bounce"></i><span>AI 正在深入推导解答步骤，请稍候...</span></div>';
            }

            try {
                const formData = new FormData();
                formData.append('content', answerContent);
                formData.append('question_type', q.question_type || 'detailed_answer');
                formData.append('stream', 'false');
                if (typeof systemPreferSolveModel !== 'undefined') {
                    formData.append('model', systemPreferSolveModel);
                }
                const thinkingToggle = document.getElementById('aiThinkingToggle');
                formData.append('thinking', thinkingToggle && thinkingToggle.checked ? 'enabled' : 'disabled');

                const res = await fetch('/api/ai/solve', {
                    method: 'POST',
                    headers: {
                        'X-Local-Token': localStorage.getItem('local_token') || ''
                    },
                    body: formData
                });
                if (!requestIsCurrent()) return;
                
                if (!res.ok) {
                    const err = await res.json();
                    if (!requestIsCurrent()) return;
                    throw new Error(err.message || `HTTP ${res.status}`);
                }

                const data = await res.json();
                if (!requestIsCurrent()) return;
                if (parsedSourceReviewSnapshot(index, q) !== answerSnapshot) {
                    showToast(`第 ${index + 1} 题在生成期间已修改，本次解答未覆盖当前内容。`, 'info');
                    renderCurrentParsedCardPreview(index);
                    return;
                }
                if (data.status === 'success' && data.solution) {
                    q.answer_markdown = data.solution;
                    if (answerTextarea) answerTextarea.value = data.solution;
                    updateParsedSavedState(index);
                    window.MathBankDocumentImportSession?.saveSoon();
                    invalidateParsedSourceReview(index);
                    invalidateParsedDuplicateCheck(index);
                    renderCurrentParsedCardPreview(index);
                    showToast(`第 ${index + 1} 题 AI 解析生成成功！`, 'success');
                } else {
                    throw new Error(data.message || '生成解答失败');
                }
            } catch (err) {
                if (!requestIsCurrent()) return;
                console.error(err);
                showToast(`生成第 ${index + 1} 题解答失败: ${err.message}`, 'error');
                renderCurrentParsedCardPreview(index);
            } finally {
                if (requestIsCurrent() && btn) {
                    btn.disabled = false;
                    btn.innerHTML = q.answer_markdown ? '<i class="fa-solid fa-wand-magic-sparkles text-indigo-500"></i><span>重生成解析</span>' : '<i class="fa-solid fa-wand-magic-sparkles text-indigo-500"></i><span>AI 生成解析</span>';
                }
            }
        }

        // 智能并发队列解答生成器
        async function processAsyncAnswerGeneration(questions, generation = parsedQuestionsGeneration) {
            if (!questions || questions.length === 0) return;
            const requestIsCurrent = () => generation === parsedQuestionsGeneration &&
                questions === parsedQuestionsData;
            if (!requestIsCurrent()) return;

            const needAnswersIndices = [];
            let skippedCount = 0;
            questions.forEach((q, idx) => {
                const [, currentAnswer] = JSON.parse(parsedSourceReviewSnapshot(idx, q));
                const ans = currentAnswer.trim();
                // 保留所有已有答案，包括 A、2 等简短原版答案。
                if (!ans) {
                    needAnswersIndices.push(idx);
                }
            });

            if (needAnswersIndices.length === 0) {
                if (!skippedCount) appendImportLog('试卷成功提取到所有原版参考答案/解析，无须额外推导。', 'success');
                return;
            }

            appendImportLog(`已开启 AI 自动解析，正在为 ${needAnswersIndices.length} 道题目并发推导解答步骤 (并发上限: 3)...`, 'info');

            // 对应卡片设置加载排队 UI
            needAnswersIndices.forEach(idx => {
                const card = document.getElementById(`parsed-card-${idx}`);
                if (card) {
                    const answerPrev = card.querySelector('.card-answer-preview');
                    if (answerPrev) {
                        answerPrev.innerHTML = '<div class="flex items-center space-x-1.5 text-indigo-600 font-bold text-[10px] py-1 animate-pulse"><i class="fa-solid fa-spinner animate-spin"></i><span>AI 队列排队中，准备推导解答...</span></div>';
                    }
                }
            });

            // 控制并发池 (Concurrency Limit: 3)
            const MAX_CONCURRENCY = 3;
            let finishedCount = 0;
            let failedCount = 0;
            let currentPointer = 0;

            async function worker() {
                while (currentPointer < needAnswersIndices.length) {
                    if (!requestIsCurrent()) return;
                    const taskIdx = needAnswersIndices[currentPointer++];
                    const q = questions[taskIdx];
                    if (!q) continue;
                    const answerSnapshot = parsedSourceReviewSnapshot(taskIdx, q);
                    const [answerContent, currentAnswer] = JSON.parse(answerSnapshot);
                    if (currentAnswer.trim() || !answerContent.trim()) {
                        skippedCount++;
                        renderCurrentParsedCardPreview(taskIdx);
                        continue;
                    }

                    const card = document.getElementById(`parsed-card-${taskIdx}`);
                    if (card) {
                        const answerPrev = card.querySelector('.card-answer-preview');
                        if (answerPrev) {
                            answerPrev.innerHTML = '<div class="flex items-center space-x-1.5 text-indigo-600 font-bold text-[10px] py-1"><i class="fa-solid fa-brain animate-bounce"></i><span>AI 正在深入推导解答...</span></div>';
                        }
                    }

                    try {
                        const formData = new FormData();
                        formData.append('content', answerContent);
                        formData.append('question_type', q.question_type || 'detailed_answer');
                        formData.append('stream', 'false');
                        if (typeof systemPreferSolveModel !== 'undefined') {
                            formData.append('model', systemPreferSolveModel);
                        }
                        const thinkingToggle = document.getElementById('aiThinkingToggle');
                        formData.append('thinking', thinkingToggle && thinkingToggle.checked ? 'enabled' : 'disabled');

                        const res = await fetch('/api/ai/solve', {
                            method: 'POST',
                            headers: {
                                'X-Local-Token': localStorage.getItem('local_token') || ''
                            },
                            body: formData
                        });
                        if (!requestIsCurrent()) return;

                        if (!res.ok) throw new Error(`HTTP ${res.status}`);
                        if (res.ok) {
                            const data = await res.json();
                            if (!requestIsCurrent()) return;
                            if (parsedSourceReviewSnapshot(taskIdx, q) !== answerSnapshot) {
                                skippedCount++;
                                appendImportLog(`第 ${taskIdx + 1} 题在生成期间已修改，本次解答未覆盖当前内容。`, 'warning');
                                renderCurrentParsedCardPreview(taskIdx);
                                continue;
                            }
                            if (data.status === 'success' && data.solution) {
                                q.answer_markdown = data.solution;
                                invalidateParsedDuplicateCheck(taskIdx);
                                finishedCount++;
                                appendImportLog(`[解答进度 ${finishedCount}/${needAnswersIndices.length}] 第 ${taskIdx + 1} 题 AI 解析生成完毕。`, 'success');
                                if (card) {
                                    const answerTextarea = card.querySelector('.card-answer-textarea');
                                    if (answerTextarea) answerTextarea.value = data.solution;
                                    updateParsedSavedState(taskIdx);
                                    window.MathBankDocumentImportSession?.saveSoon();
                                    invalidateParsedSourceReview(taskIdx);
                                    renderCurrentParsedCardPreview(taskIdx);
                                    const btn = card.querySelector('.card-solve-btn');
                                    if (btn) btn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles text-indigo-500"></i><span>重生成解析</span>';
                                }
                            } else {
                                throw new Error(data.message || '生成解答失败');
                            }
                        }
                    } catch (e) {
                        if (!requestIsCurrent()) return;
                        failedCount++;
                        appendImportLog(`第 ${taskIdx + 1} 题解析生成失败：${e.message}，可在题目卡片中重试。`, 'warning');
                        console.error(`第 ${taskIdx + 1} 题推导解答失败:`, e);
                        if (card) {
                            renderCurrentParsedCardPreview(taskIdx);
                        }
                    }
                }
            }

            const workers = [];
            for (let i = 0; i < Math.min(MAX_CONCURRENCY, needAnswersIndices.length); i++) {
                workers.push(worker());
            }
            await Promise.all(workers);
            if (!requestIsCurrent()) return;
            appendImportLog(`AI 解答生成结束：成功 ${finishedCount} 题，失败 ${failedCount} 题。${skippedCount ? `另有 ${skippedCount} 题因待核对或内容变化已暂缓。` : ''}`, failedCount || skippedCount ? 'warning' : 'success');
        }

        window.generateSingleAnswer = generateSingleAnswer;
        window.processAsyncAnswerGeneration = processAsyncAnswerGeneration;
        window.openParsedDuplicateReview = openParsedDuplicateReview;
        window.closeParsedDuplicateReviewModal = closeParsedDuplicateReviewModal;
        window.associateRelatedQuestion = associateRelatedQuestion;
        window.clearRelatedQuestion = clearRelatedQuestion;

        // Queue review follows the same editor and import receipt path as a single document.
        window.MathBankDocumentQueueImport = {
            ready(allowUnsaved) {
                return !activeDocumentCreation && !activeDocumentPoll && !parsedBatchSaveInFlight
                    && !parsedQuestionSaveInFlight.size
                    && !(window.activePdfCropSession && !window.activePdfCropSession.closed)
                    && (allowUnsaved || !parsedQuestionsData.some(question => !question.saved));
            },
            options(kind) {
                if (kind === 'docx') {
                    return {docx_verify_suspicions: String(selectedDocxSourceVerification())};
                }
                const engine = document.getElementById('pdfOcrEngine')?.value || 'existing';
                const provider = document.getElementById('pdfParseProvider')?.value || '';
                const model = document.getElementById('pdfParseModel')?.value.trim() || '';
                return {
                    pdf_strategy: selectedPdfStrategy(),
                    page_range: '',
                    pdf_verify_suspicions: String(document.getElementById('pdfVerifySuspicions')?.checked !== false),
                    pdf_ocr_engine: engine,
                    pdf_mineru_figures: engine === 'mineru' ? '' : document.getElementById('pdfMineruFigures')?.value || 'system',
                    whole_page_ocr_dpi: document.getElementById('pdfWholePageOcrDpi')?.value || '150',
                    pdf_parse_model: provider && model ? `${provider}/${model}` : '',
                };
            },
            snapshot() {
                parsedQuestionsData.forEach((question, index) => updateParsedSavedState(index));
                return window.MathBankDocumentImportSession.snapshotQueueReview();
            },
            show(job) {
                const session = window.MathBankDocumentImportSession;
                const task = job.task;
                session.prepareNewImport();
                beginDocumentImportTask({skipCancellation: true, skipQueueSnapshot: true});
                invalidateImportTextRead();
                window.currentPdfFile = null;
                window.currentDocxFile = null;
                window.currentPdfTaskId = job.taskId;
                window.currentDocumentClientRequestId = job.id;
                window.pdfPageImages = task.page_images || [];
                window.pdfPageNumbers = task.page_numbers || [];
                document.getElementById('importLatexContent').value = '';
                document.getElementById('texFileName').textContent = job.name;
                document.getElementById('importPaperTitle').value = job.title;
                updateImportSourceView(job.kind);
                const questions = JSON.parse(JSON.stringify(job.questions));
                session.begin({documentType: job.kind, taskId: job.taskId, clientRequestId: job.id,
                    phase: task.status, paperTitle: job.title, partial: task.partial === true,
                    diagnostics: task.diagnostics, canResume: task.can_resume, resumeAction: task.resume_action,
                    sourceAvailable: task.source_available, projectId: task.project_id, projectRevision: task.project_revision});
                session.showQuestions(questions);
                renderSourceIntegrityReport(task.diagnostics);
                session.completed(task, parsedQuestionsData);
                startDocumentResultRetention(job.taskId);
                document.getElementById('importPlaceholder').classList.add('hidden');
                document.getElementById('importLoadingState').classList.add('hidden');
                document.getElementById('parsedQuestionsWrapper').classList.remove('hidden');
            },
        };
