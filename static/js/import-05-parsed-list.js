        function renderImagesList() {
            const imagesListContainer = document.getElementById('importImagesList');
            const imagesCountName = document.getElementById('imagesCountName');
            const imagesFileIcon = document.getElementById('imagesFileIcon');
            
            if (!imagesListContainer || !imagesCountName || !imagesFileIcon) return;

            imagesListContainer.innerHTML = '';
            if (batchSelectedImages.length === 0) {
                imagesListContainer.classList.add('hidden');
                imagesCountName.textContent = "点击或多选拖入试卷引用的所有图片";
                imagesCountName.className = "text-xs text-slate-600 font-medium";
                imagesFileIcon.className = "fa-solid fa-images text-slate-400 text-xl mb-1.5";
                return;
            }

            imagesListContainer.classList.remove('hidden');
            imagesCountName.textContent = `已选择 ${batchSelectedImages.length} 张图片`;
            imagesCountName.className = "text-xs text-brand-600 font-bold";
            imagesFileIcon.className = "fa-solid fa-images text-brand-500 text-xl mb-1.5 animate-pulse";

            batchSelectedImages.forEach((file, index) => {
                const item = document.createElement('div');
                item.className = "relative group flex items-center justify-between bg-white border border-slate-200 rounded-lg px-2 py-0.5 text-[10px] text-slate-600 space-x-1.5 shrink-0 max-w-[140px]";
                const name = document.createElement('span');
                name.className = 'truncate font-semibold max-w-[90px]';
                name.textContent = file.name;
                name.dataset.tooltip = file.name;
                const removeButton = document.createElement('button');
                removeButton.type = 'button';
                removeButton.className = 'text-slate-400 hover:text-red-500 transition-colors';
                removeButton.dataset.tooltip = '移除';
                removeButton.setAttribute('aria-label', `移除图片 ${file.name}`);
                const icon = document.createElement('i');
                icon.className = 'fa-solid fa-circle-xmark';
                removeButton.appendChild(icon);
                item.append(name, removeButton);
                removeButton.addEventListener('click', (e) => {
                    e.stopPropagation();
                    batchSelectedImages.splice(index, 1);
                    renderImagesList();
                });
                imagesListContainer.appendChild(item);
            });
        }

        function clearAllImportInputs() {
            if (blockImportResetWhileSaving()) {
                return false;
            }
            window.MathBankDocumentImportSession?.clear();
            invalidateImportTextRead();
            setImportTextSourceFormat('tex');
            updateImportSourceView('empty');
            // 清空左侧输入栏
            const titleInput = document.getElementById('importPaperTitle');
            if (titleInput) titleInput.value = '';

            const latexTextarea = document.getElementById('importLatexContent');
            if (latexTextarea) {
                latexTextarea.value = '';
                latexTextarea.disabled = false;
            }

            const texFileInput = document.getElementById('texFileInput');
            if (texFileInput) texFileInput.value = '';

            const imagesFileInput = document.getElementById('imagesFileInput');
            if (imagesFileInput) imagesFileInput.value = '';

            // 重置 .tex 拖拽显示样式
            const texFileName = document.getElementById('texFileName');
            const texFileIcon = document.getElementById('texFileIcon');
            if (texFileName) {
                texFileName.textContent = "点击或拖放 .tex / .md / .pdf / .docx 试卷文件";
                texFileName.className = "text-xs text-slate-600 font-medium";
            }
            if (texFileIcon) {
                texFileIcon.className = "fa-solid fa-file-pdf text-slate-400 text-xl mb-1.5";
            }

            // 清空批量配图
            batchSelectedImages = [];
            // 重置图片展示列表与状态
            renderImagesList();
            
            // 重置 PDF 状态
            window.currentPdfFile = null;
            window.currentDocxFile = null;
            window.currentTexDiagnostics = null;
            window.currentTexReadToken = null;
            window.pdfPageImages = [];
            window.pdfPageNumbers = [];
            window.currentPdfTaskId = null;
            window.activeCropQuestionIndex = null;
            window.tempCroppedPathsThisSession = [];
            
            const pdfRange = document.getElementById('pdfPageRange');
            if (pdfRange) pdfRange.value = '';
            const pdfRangeContainer = document.getElementById('pdfPageRangeContainer');
            if (pdfRangeContainer) pdfRangeContainer.classList.add('hidden');
            const texImagesSection = document.getElementById('texImagesSection');
            if (texImagesSection) texImagesSection.classList.remove('hidden');
            syncImportStep();
        }

        function resetImportState(showToastMessage = true) {
            if (blockImportResetWhileSaving()) {
                return false;
            }
            beginDocumentImportTask();
            // 隐藏加载状态和结果视图
            document.getElementById('importLoadingState').classList.add('hidden');
            document.getElementById('parsedQuestionsWrapper').classList.add('hidden');

            // 显示占位视图
            document.getElementById('importPlaceholder').classList.remove('hidden');

            // 恢复加载状态的原始图标
            const loadingIcon = document.querySelector('#importLoadingState .fa-circle-notch, #importLoadingState .fa-spinner, #importLoadingState .fa-circle-exclamation');
            if (loadingIcon) {
                loadingIcon.className = 'fa-solid fa-circle-notch fa-spin text-brand-600 text-3xl inline-block';
            }

            // 重置加载文本
            document.getElementById('importLoadingText').textContent = '正在整理插图映射并预备上传...';

            // 隐藏重置按钮
            const resetBtn = document.getElementById('resetImportBtn');
            if (resetBtn) {
                resetBtn.classList.add('hidden');
            }

            // 清空日志控制台
            const consoleDiv = document.getElementById('importLogsConsole');
            consoleDiv.innerHTML = '<div>[SYSTEM] 准备就绪，等待上传图片...</div>';

            // 重置按钮状态
            const runBtn = document.getElementById('runParseBtn');
            runBtn.disabled = false;
            runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';

            // 清空解析结果数据
            replaceParsedQuestions([]);
            if (typeof updateSelectedCount === 'function') {
                updateSelectedCount();
            }

            // 清空右侧解析题目卡片 DOM
            const container = document.getElementById('parsedCardsContainer');
            if (container) {
                container.innerHTML = '';
            }
            const countBadge = document.getElementById('parsedCountBadge');
            if (countBadge) {
                countBadge.textContent = '共 0 题';
            }

            const shouldShow = (showToastMessage === true || typeof showToastMessage !== 'boolean');
            if (shouldShow) {
                showToast('已重置，可以重新开始拆解', 'success');
            }
        }

        function appendSafeImageBadge(container, imagePath) {
            if (!container) return;
            const safePath = window.MathBankSafe.safeImageUrl(imagePath);
            if (!safePath) return;

            let filename = safePath.split('/').pop() || '题目配图';
            try {
                filename = decodeURIComponent(filename.split('?')[0]);
            } catch (error) { }
            filename = window.MathBankSafe.sanitizePlainText(filename);

            const badge = document.createElement('div');
            badge.className = 'parsed-card-image-badge flex items-center space-x-1 px-2 py-0.5 bg-slate-100 border rounded-full text-[9px] font-semibold text-slate-500 hover:bg-white transition-colors cursor-pointer select-none';
            const icon = document.createElement('i');
            icon.className = 'fa-solid fa-image text-slate-400';
            const label = document.createElement('span');
            label.className = 'parsed-card-image-name';
            label.title = filename;
            label.textContent = filename;
            badge.append(icon, label);
            container.appendChild(badge);
        }

        function safeDuplicateImagePaths(paths) {
            if (!Array.isArray(paths)) return [];
            return Array.from(new Set(
                paths.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)
            ));
        }

        function safeDuplicateTikzAssets(assets) {
            if (!Array.isArray(assets)) return [];
            return assets.map(asset => {
                if (!asset || typeof asset !== 'object') return null;
                return {
                    id: String(asset.id || ''),
                    tikz_code: String(asset.tikz_code || ''),
                    image_path: window.MathBankSafe.safeImageUrl(asset.image_path) || '',
                    reference_image_path: window.MathBankSafe.safeImageUrl(asset.reference_image_path) || ''
                };
            }).filter(Boolean);
        }

        function safePersistedTikzAssets(assets) {
            if (!Array.isArray(assets)) return [];
            return assets.map(asset => {
                if (!asset || typeof asset !== 'object') return null;
                return {
                    id: String(asset.id || ''),
                    tikz_code: String(asset.tikz_code || ''),
                    instruction: String(asset.instruction || ''),
                    image_path: window.MathBankSafe.safeImageUrl(asset.image_path) || '',
                    reference_image_path: window.MathBankSafe.safeImageUrl(asset.reference_image_path) || ''
                };
            }).filter(Boolean);
        }

        function collectTikzAssetImagePaths(...assetGroups) {
            const paths = [];
            assetGroups.forEach(assets => {
                if (!Array.isArray(assets)) return;
                assets.forEach(asset => {
                    if (!asset || typeof asset !== 'object') return;
                    paths.push(asset.image_path, asset.reference_image_path);
                });
            });
            return safeDuplicateImagePaths(paths);
        }

        function serializeQuestionDuplicateItem(item) {
            return JSON.stringify({
                content: String(item && item.content || ''),
                answer_markdown: String(item && item.answer_markdown || ''),
                review: String(item && item.review || ''),
                question_type: String(item && item.question_type || ''),
                image_paths: Array.isArray(item && item.image_paths) ? item.image_paths : [],
                content_tikz_assets: Array.isArray(item && item.content_tikz_assets)
                    ? item.content_tikz_assets
                    : [],
                answer_tikz_assets: Array.isArray(item && item.answer_tikz_assets)
                    ? item.answer_tikz_assets
                    : [],
                tikz_code: String(item && item.tikz_code || ''),
                tikz_reference_image_path: String(item && item.tikz_reference_image_path || ''),
                exclude_id: item && item.exclude_id ? Number(item.exclude_id) : null
            });
        }

        function buildParsedQuestionDuplicateItem(index, generation = parsedQuestionsGeneration) {
            const q = parsedQuestionsData[index];
            const card = document.getElementById(`parsed-card-${index}`);
            if (!q || !card) return null;
            const contentInput = card.querySelector('.card-content-textarea');
            const answerInput = card.querySelector('.card-answer-textarea');
            const typeInput = card.querySelector('.card-qtype');
            const contentAssets = safeDuplicateTikzAssets(q.content_tikz_assets);
            const answerAssets = safeDuplicateTikzAssets(q.answer_tikz_assets);
            const legacyReference = window.MathBankSafe.safeImageUrl(q.tikz_reference_image_path) || '';
            return {
                client_key: `parsed-${generation}-${index}`,
                content: contentInput ? contentInput.value : String(q.content || ''),
                answer_markdown: answerInput ? answerInput.value : String(q.answer_markdown || ''),
                review: String(q.review || ''),
                question_type: typeInput ? typeInput.value : String(q.question_type || ''),
                image_paths: safeDuplicateImagePaths([
                    ...(Array.isArray(q.image_paths) ? q.image_paths : []),
                    ...(window.MathBankImageAssets ? window.MathBankImageAssets.collect(contentInput ? contentInput.value : q.content) : []),
                    ...(window.MathBankImageAssets ? window.MathBankImageAssets.collect(answerInput ? answerInput.value : q.answer_markdown) : []),
                    ...(window.MathBankImageAssets ? window.MathBankImageAssets.collect(q.review) : []),
                    ...collectTikzAssetImagePaths(contentAssets, answerAssets),
                    legacyReference
                ]),
                content_tikz_assets: contentAssets,
                answer_tikz_assets: answerAssets,
                tikz_code: String(q.tikz_code || ''),
                tikz_reference_image_path: legacyReference,
                // Parsed paper items are always new drafts.  An AI-provided
                // numeric `id` may be a paper question number, never a local DB id.
                exclude_id: null
            };
        }

        function buildEditorQuestionDuplicateItem(editorSession) {
            const contentInput = document.getElementById('editContent');
            const answerInput = document.getElementById('editAnswerMarkdown');
            const reviewInput = document.getElementById('editReview');
            const typeInput = document.getElementById('editQType');
            const contentAssets = typeof TikzState !== 'undefined' && Array.isArray(TikzState.contentAssets)
                ? TikzState.contentAssets
                : [];
            const answerAssets = typeof TikzState !== 'undefined' && Array.isArray(TikzState.answerAssets)
                ? TikzState.answerAssets
                : [];
            return {
                client_key: 'editor-question',
                content: contentInput ? contentInput.value : '',
                answer_markdown: answerInput ? answerInput.value : '',
                review: reviewInput ? reviewInput.value : '',
                question_type: typeInput ? typeInput.value : '',
                image_paths: safeDuplicateImagePaths([
                    ...(window.MathBankImageAssets ? window.MathBankImageAssets.collect(contentInput ? contentInput.value : '') : []),
                    ...(window.MathBankImageAssets ? window.MathBankImageAssets.collect(answerInput ? answerInput.value : '') : []),
                    ...(window.MathBankImageAssets ? window.MathBankImageAssets.collect(reviewInput ? reviewInput.value : '') : []),
                    ...(typeof uploadedImages !== 'undefined' ? uploadedImages : []),
                    ...(typeof uploadedAnswerImages !== 'undefined' ? uploadedAnswerImages : []),
                    ...(typeof TikzState !== 'undefined' ? TikzState.referencePaths() : []),
                    ...collectTikzAssetImagePaths(contentAssets, answerAssets)
                ]),
                content_tikz_assets: safeDuplicateTikzAssets(contentAssets),
                answer_tikz_assets: safeDuplicateTikzAssets(
                    answerAssets
                ),
                tikz_code: contentAssets[0] ? String(contentAssets[0].tikz_code || '') : '',
                tikz_reference_image_path: contentAssets[0]
                    ? (window.MathBankSafe.safeImageUrl(contentAssets[0].reference_image_path) || '')
                    : '',
                exclude_id: editorSession && editorSession.questionId ? editorSession.questionId : null
            };
        }

        async function requestQuestionDuplicateCheck(items) {
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), MathBankTimeouts.QUERY_MS);
            let response;
            try {
                response = await fetch('/api/questions/check-duplicates', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Local-Token': localStorage.getItem('local_token') || ''
                    },
                    body: JSON.stringify({ items: items, max_candidates: 5 }),
                    signal: controller.signal
                });
            } catch (error) {
                if (error && error.name === 'AbortError') {
                    throw new Error(`查重超时（${MathBankTimeouts.QUERY_MS / 1000} 秒）`);
                }
                throw error;
            } finally {
                clearTimeout(timeoutId);
            }
            if (response.ok === false) {
                let message = `HTTP ${response.status}`;
                try {
                    const errorData = await response.json();
                    message = errorData.detail || errorData.message || message;
                } catch (error) { }
                const requestError = new Error(message);
                requestError.httpStatus = response.status;
                requestError.isValidationError = response.status >= 400 && response.status < 500;
                throw requestError;
            }
            const data = await response.json();
            if (!data || (data.status && data.status !== 'success')) {
                throw new Error((data && (data.detail || data.message)) || '查重服务返回了无效结果');
            }
            if (!Array.isArray(data.items)) {
                throw new Error('查重服务未返回题目结果');
            }
            return data;
        }

        function duplicateBatchMatchCount(result) {
            if (!result) return 0;
            if (Array.isArray(result.batch_matches)) return result.batch_matches.length;
            const count = Number(result.batch_matches || 0);
            return Number.isFinite(count) ? Math.max(0, count) : 0;
        }

        function duplicateResultHasSignal(result) {
            if (!result) return false;
            const level = String(result.level || '').toLowerCase();
            const clearLevels = new Set(['', 'none', 'clear', 'unique', 'no_match']);
            return !clearLevels.has(level) ||
                (Array.isArray(result.candidates) && result.candidates.length > 0) ||
                duplicateBatchMatchCount(result) > 0 ||
                result.needs_visual_review === true;
        }

        function duplicateResultIsExact(result) {
            const level = String(result && result.level || '').toLowerCase();
            return level.includes('exact') || level === 'duplicate' || level === 'same';
        }

        function duplicateResultBadge(result) {
            if (!duplicateResultHasSignal(result)) {
                return {
                    text: '未发现重复',
                    className: 'card-duplicate-badge hidden min-h-11 px-3 text-[9px] font-semibold rounded border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400'
                };
            }
            if (duplicateResultIsExact(result)) {
                return {
                    text: '疑似已收录',
                    className: 'card-duplicate-badge min-h-11 px-3 text-[9px] font-semibold rounded border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200 dark:hover:bg-rose-500/25'
                };
            }
            if (result && result.needs_visual_review) {
                return {
                    text: '配图待核对',
                    className: 'card-duplicate-badge min-h-11 px-3 text-[9px] font-semibold rounded border border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200 dark:hover:bg-amber-500/25'
                };
            }
            return {
                text: '可能重复',
                className: 'card-duplicate-badge min-h-11 px-3 text-[9px] font-semibold rounded border border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200 dark:hover:bg-amber-500/25'
            };
        }

        function updateParsedDuplicateBadge(index) {
            const card = document.getElementById(`parsed-card-${index}`);
            if (!card) return;
            const badge = card.querySelector('.card-duplicate-badge');
            if (!badge) return;
            const result = parsedDuplicateResults.get(index);
            if (!result) {
                const isChecking = parsedDuplicateCheckStatus === 'checking';
                badge.textContent = isChecking ? '查重中' : '';
                badge.className = isChecking
                    ? 'card-duplicate-badge min-h-11 px-3 text-[9px] font-semibold rounded border border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300'
                    : 'card-duplicate-badge hidden min-h-11 px-3 text-[9px] font-semibold rounded border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400';
                badge.disabled = isChecking;
                badge.setAttribute('aria-busy', isChecking ? 'true' : 'false');
                badge.setAttribute('aria-label', isChecking ? '正在查重' : '');
                return;
            }
            const presentation = duplicateResultBadge(result);
            badge.textContent = presentation.text;
            badge.className = presentation.className;
            badge.disabled = false;
            badge.setAttribute('aria-busy', 'false');
            badge.setAttribute('aria-label', `${presentation.text}，点击查看查重依据`);
        }

        function updateParsedDuplicateSummary() {
            const summary = document.getElementById('parsedDuplicateSummary');
            const textNode = document.getElementById('parsedDuplicateSummaryText');
            const icon = document.getElementById('parsedDuplicateSummaryIcon');
            if (!summary || !textNode || !icon) return;

            if (!parsedDuplicateSummaryVisible) {
                summary.classList.add('hidden');
                summary.classList.remove('flex');
                return;
            }

            summary.classList.remove('hidden');
            summary.classList.add('flex');
            if (parsedQuestionsData.length === 0) {
                summary.classList.add('hidden');
                summary.classList.remove('flex');
                return;
            }
            if (parsedDuplicateCheckStatus === 'checking') {
                textNode.textContent = '正在为本批题目查重…';
                icon.className = 'fa-solid fa-spinner animate-spin text-slate-500';
                return;
            }
            if (parsedDuplicateCheckStatus === 'error') {
                textNode.textContent = '本次查重未完成；如继续保存，请稍后人工核对。';
                icon.className = 'fa-solid fa-triangle-exclamation text-amber-600';
                return;
            }
            if (parsedDuplicateCheckStatus === 'idle' || parsedDuplicateCheckStatus === 'stale') {
                textNode.textContent = parsedDuplicateCheckStatus === 'stale'
                    ? '题目已编辑，查重结果已失效；导入前将重新检查。'
                    : '等待查重。';
                icon.className = 'fa-solid fa-magnifying-glass text-slate-500';
                return;
            }

            let exactCount = 0;
            let possibleCount = 0;
            let clearCount = 0;
            parsedDuplicateResults.forEach(result => {
                if (!duplicateResultHasSignal(result)) clearCount += 1;
                else if (duplicateResultIsExact(result)) exactCount += 1;
                else possibleCount += 1;
            });
            let coverageNote = '';
            let completionLabel = '查重完成';
            let clearLabel = '未发现重复';
            if (parsedDuplicateIndexStatus && parsedDuplicateIndexStatus.ready === false) {
                const coverage = Number(parsedDuplicateIndexStatus.coverage || 0);
                const warning = String(parsedDuplicateIndexStatus.warning || '');
                const coveragePercent = Math.min(99, Math.floor(coverage * (coverage <= 1 ? 100 : 1)));
                coverageNote = warning
                    ? ` · ${warning}`
                    : ` · 索引覆盖 ${coveragePercent}%`;
                completionLabel = '查重完成（结果可能不完整）';
                clearLabel = '当前覆盖内未发现重复';
            }
            textNode.textContent = `${completionLabel}：疑似已收录 ${exactCount} 题，可能重复 ${possibleCount} 题，${clearLabel} ${clearCount} 题${coverageNote}`;
            icon.className = exactCount || possibleCount
                ? 'fa-solid fa-code-compare text-amber-600'
                : 'fa-solid fa-circle-check text-emerald-600';
        }

        function resetParsedDuplicateCheckState() {
            parsedDuplicateCheckSerial += 1;
            parsedDuplicateResults.clear();
            parsedDuplicateSnapshots.clear();
            parsedDuplicateCheckStatus = 'idle';
            parsedDuplicateIndexStatus = null;
            parsedDuplicateSummaryVisible = false;
            parsedDuplicateActiveIndices = [];
            const summary = document.getElementById('parsedDuplicateSummary');
            if (summary) {
                summary.classList.add('hidden');
                summary.classList.remove('flex');
            }
        }

        function invalidateParsedDuplicateCheck(index) {
            const hadVisibleCheck = parsedDuplicateCheckStatus !== 'idle' ||
                parsedDuplicateResults.size > 0 || parsedDuplicateSnapshots.size > 0;
            if (!hadVisibleCheck) return;
            parsedDuplicateCheckSerial += 1;
            parsedDuplicateResults.delete(index);
            parsedDuplicateSnapshots.delete(index);
            parsedDuplicateCheckStatus = 'stale';
            const affectedIndices = parsedDuplicateActiveIndices.length
                ? parsedDuplicateActiveIndices.slice()
                : [index];
            parsedDuplicateActiveIndices = [];
            affectedIndices.forEach(updateParsedDuplicateBadge);
            updateParsedDuplicateSummary();
        }

        async function precheckParsedQuestionDuplicates(options = {}) {
            const generation = parsedQuestionsGeneration;
            const showSummary = options.showSummary !== false;
            const indices = Array.isArray(options.indices)
                ? options.indices.slice()
                : parsedQuestionsData.map((q, index) => q && !q.saved ? index : -1).filter(index => index >= 0);
            const items = [];
            const localSnapshots = new Map();
            indices.forEach(index => {
                const item = buildParsedQuestionDuplicateItem(index, generation);
                if (!item) return;
                items.push(item);
                localSnapshots.set(index, serializeQuestionDuplicateItem(item));
            });
            if (items.length === 0) {
                return { ok: true, generation: generation, results: new Map() };
            }
            if (items.length > 500) {
                const error = new Error('单次最多查重 500 道题，请分批勾选');
                error.isValidationError = true;
                if (options.notifyFailure !== false) showToast(error.message, 'warning');
                return { ok: false, invalid: true, error: error, generation: generation };
            }

            const checkedIndexSet = new Set(indices);
            Array.from(parsedDuplicateResults.keys()).forEach(previousIndex => {
                if (checkedIndexSet.has(previousIndex)) return;
                const previousCard = document.getElementById(`parsed-card-${previousIndex}`);
                const previousBadge = previousCard && previousCard.querySelector('.card-duplicate-badge');
                if (previousBadge) {
                    previousBadge.textContent = '';
                    previousBadge.className = 'card-duplicate-badge hidden min-h-11 px-3 text-[9px] font-semibold rounded border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400';
                    previousBadge.disabled = false;
                    previousBadge.setAttribute('aria-busy', 'false');
                    previousBadge.setAttribute('aria-label', '');
                }
            });
            parsedDuplicateResults.clear();
            parsedDuplicateSnapshots.clear();
            const requestSerial = ++parsedDuplicateCheckSerial;
            parsedDuplicateCheckStatus = 'checking';
            parsedDuplicateSummaryVisible = showSummary;
            parsedDuplicateActiveIndices = indices.slice();
            indices.forEach(updateParsedDuplicateBadge);
            updateParsedDuplicateSummary();

            try {
                const data = await requestQuestionDuplicateCheck(items);
                if (generation !== parsedQuestionsGeneration || requestSerial !== parsedDuplicateCheckSerial) {
                    return { ok: false, stale: true, generation: generation };
                }
                const currentItems = new Map();
                indices.forEach(index => {
                    const current = buildParsedQuestionDuplicateItem(index, generation);
                    if (current) currentItems.set(index, serializeQuestionDuplicateItem(current));
                });
                const snapshotsAreCurrent = indices.every(index =>
                    currentItems.get(index) === localSnapshots.get(index)
                );
                if (!snapshotsAreCurrent) {
                    parsedDuplicateCheckStatus = 'stale';
                    parsedDuplicateActiveIndices = [];
                    indices.forEach(updateParsedDuplicateBadge);
                    if (showSummary) updateParsedDuplicateSummary();
                    return { ok: false, stale: true, generation: generation };
                }

                const responseByKey = new Map(data.items.map(item => [String(item.client_key), item]));
                if (items.some(item => !responseByKey.has(String(item.client_key)))) {
                    throw new Error('查重结果与本批题目无法一一对应');
                }
                const currentResults = new Map();
                items.forEach(item => {
                    const index = Number(String(item.client_key).split('-').pop());
                    const result = responseByKey.get(String(item.client_key));
                    parsedDuplicateResults.set(index, result);
                    parsedDuplicateSnapshots.set(index, localSnapshots.get(index));
                    currentResults.set(index, result);
                    updateParsedDuplicateBadge(index);
                });
                parsedDuplicateCheckStatus = 'ready';
                parsedDuplicateIndexStatus = data.index || null;
                parsedDuplicateActiveIndices = [];
                if (showSummary) updateParsedDuplicateSummary();
                if (!showSummary && data.index && data.index.ready === false) {
                    const coverage = Math.min(99, Math.floor(Number(data.index.coverage || 0) * 100));
                    const warning = String(data.index.warning || '');
                    showToast(warning || `查重索引仍在构建，当前覆盖约 ${coverage}% 题库。`, 'warning');
                }
                return { ok: true, generation: generation, results: currentResults, index: data.index || null };
            } catch (error) {
                if (generation !== parsedQuestionsGeneration || requestSerial !== parsedDuplicateCheckSerial) {
                    return { ok: false, stale: true, generation: generation };
                }
                parsedDuplicateCheckStatus = 'error';
                parsedDuplicateActiveIndices = [];
                indices.forEach(updateParsedDuplicateBadge);
                if (showSummary) updateParsedDuplicateSummary();
                if (options.notifyFailure !== false) {
                    const message = error && error.isValidationError
                        ? `查重请求内容无效：${error.message}。请修正后重试。`
                        : `查重暂不可用：${error.message}。本次仍可继续导入。`;
                    showToast(message, 'warning');
                }
                return {
                    ok: false,
                    invalid: Boolean(error && error.isValidationError),
                    error: error,
                    generation: generation
                };
            }
        }

        function duplicateReasonLabel(reason) {
            const labels = {
                EXACT_CONTENT: '题干规范化后完全一致',
                EXACT_TEXT: '题干规范化后完全一致',
                SAFE_NORMALIZATION_ONLY: '差异仅来自空格或排版写法',
                HIGH_TEXT_SIMILARITY: '题干文本高度相似',
                SAME_MATH_STRUCTURE: '数学结构高度相似',
                SAME_IMAGES: '可见配图一致',
                IMAGE_REVIEW_REQUIRED: '配图仍需人工核对',
                VISUAL_SIGNATURE_PENDING: '配图指纹尚未完整，需人工核对',
                FIGURE_EXACT: '可见配图一致',
                FIGURE_DIFF: '题干相似，但可见配图不同',
                TIKZ_DIFF: '题干相似，但 TikZ 图形不同',
                TYPE_DIFF: '题型不同',
                OPTION_ORDER_CHANGED: '选项顺序已变化',
                CRITICAL_MATH_DIFF: '数字、符号或数学条件不同',
                CRITICAL_MATH_MATCH: '关键数学条件一致',
                NUMBER_CHANGED: '数字或区间端点不同，可能是变式题',
                RELATION_CHANGED: '等号或不等号等关系符不同',
                QUANTIFIER_CHANGED: '任意、存在等量词条件不同',
                VARIABLE_CHANGED: '变量或几何对象名称不同',
                OPERATOR_CHANGED: '运算符或幂、下标结构不同',
                MATH_STRUCTURE_CHANGED: '关键数学结构不同',
                OPTION_COUNT_DIFF: '选项数量不同',
                FIGURE_MISSING: '其中一题缺少可见配图',
                FIGURE_COUNT_DIFF: '可见配图数量不同',
                ANSWER_DIFF: '题干疑似相同，但答案或解析不同',
                BATCH_EXACT: '与本批其他题目完全一致',
                BATCH_SIMILAR: '与本批其他题目高度相似'
            };
            return labels[String(reason || '')] || window.MathBankSafe.sanitizePlainText(String(reason || ''));
        }

        function resetParsedDuplicateCandidateRendering() {
            parsedDuplicateCandidateRenderGeneration += 1;
            if (parsedDuplicateCandidateObserver) {
                parsedDuplicateCandidateObserver.disconnect();
                parsedDuplicateCandidateObserver = null;
            }
            parsedDuplicateCandidateRenderJobs = new WeakMap();
            parsedDuplicateCandidateFallbackQueue = [];
            parsedDuplicateCandidateFallbackFrame = null;
        }

        function drainParsedDuplicateCandidateFallbackQueue(generation) {
            if (generation !== parsedDuplicateCandidateRenderGeneration) return;
            parsedDuplicateCandidateFallbackFrame = null;
            const job = parsedDuplicateCandidateFallbackQueue.shift();
            if (job) job();
            if (parsedDuplicateCandidateFallbackQueue.length > 0) {
                parsedDuplicateCandidateFallbackFrame = window.requestAnimationFrame(() => {
                    drainParsedDuplicateCandidateFallbackQueue(generation);
                });
            }
        }

        function prepareParsedDuplicateCandidateRendering(root) {
            resetParsedDuplicateCandidateRendering();
            if (typeof window.IntersectionObserver !== 'function') return;
            const observer = new window.IntersectionObserver(entries => {
                entries.forEach(entry => {
                    if (!entry.isIntersecting && entry.intersectionRatio <= 0) return;
                    observer.unobserve(entry.target);
                    const job = parsedDuplicateCandidateRenderJobs.get(entry.target);
                    parsedDuplicateCandidateRenderJobs.delete(entry.target);
                    if (job) job();
                });
            }, {
                root: root,
                rootMargin: '120px 0px'
            });
            parsedDuplicateCandidateObserver = observer;
        }

        function scheduleParsedDuplicateCandidateRender(container, text) {
            if (!container) return;
            const generation = parsedDuplicateCandidateRenderGeneration;
            const render = () => {
                if (generation !== parsedDuplicateCandidateRenderGeneration) return;
                try {
                    window.renderQuestionPreviewContent(container, text, { includeImages: false });
                } catch (error) {
                    container.textContent = '题干渲染失败，请稍后重试。';
                } finally {
                    container.setAttribute('aria-busy', 'false');
                }
            };
            if (parsedDuplicateCandidateObserver) {
                parsedDuplicateCandidateRenderJobs.set(container, render);
                parsedDuplicateCandidateObserver.observe(container);
                return;
            }
            parsedDuplicateCandidateFallbackQueue.push(render);
            if (parsedDuplicateCandidateFallbackFrame === null) {
                parsedDuplicateCandidateFallbackFrame = window.requestAnimationFrame(() => {
                    drainParsedDuplicateCandidateFallbackQueue(generation);
                });
            }
        }

        function appendDuplicateCandidate(container, candidate) {
            if (!candidate || typeof candidate !== 'object') return;
            const row = document.createElement('div');
            row.className = 'rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900/80';
            const title = document.createElement('div');
            title.className = 'flex flex-wrap items-center gap-2 text-[10px] font-bold text-slate-600 dark:text-slate-200';
            const seq = candidate.seq_num || candidate.id || '?';
            const source = window.MathBankSafe.sanitizePlainText(String(candidate.source || '来源未标注'));
            title.textContent = `已收录 #${seq} · ${source} · 相似度 ${Math.round(Number(candidate.score || 0) * 100)}%`;
            row.appendChild(title);
            if (candidate.content_truncated) {
                const details = document.createElement('details');
                details.className = 'mt-2 rounded-lg border border-slate-200 p-2 dark:border-slate-700';
                const summary = document.createElement('summary');
                summary.className = 'min-h-11 cursor-pointer py-3 text-[10px] font-bold text-brand-600 dark:text-brand-200';
                summary.textContent = '点击加载并渲染完整题干';
                const fullContent = document.createElement('div');
                fullContent.className = 'mt-2 break-words text-[11px] leading-5 text-slate-700 dark:text-slate-200';
                fullContent.textContent = '展开后加载完整题干…';
                let mathRendered = false;
                details.addEventListener('toggle', async () => {
                    if (!details.open || mathRendered) return;
                    mathRendered = true;
                    try {
                        if (!candidate.id) throw new Error('候选题标识缺失');
                        const response = await fetch(`/api/questions/${Number(candidate.id)}`);
                        if (!response.ok) throw new Error(`HTTP ${response.status}`);
                        const fullQuestion = await response.json();
                        window.renderQuestionPreviewContent(
                            fullContent,
                            String(fullQuestion.content || ''),
                            { includeImages: false }
                        );
                    } catch (error) {
                        mathRendered = false;
                        fullContent.textContent = '完整题干加载失败，请稍后重试。';
                    }
                });
                details.append(summary, fullContent);
                row.appendChild(details);
            } else {
                const renderedContent = document.createElement('div');
                renderedContent.className = 'mt-2 break-words text-[11px] leading-5 text-slate-700 dark:text-slate-200';
                renderedContent.setAttribute('aria-busy', 'true');
                renderedContent.textContent = '进入可见区域后自动渲染题干…';
                scheduleParsedDuplicateCandidateRender(
                    renderedContent,
                    String(candidate.content || '')
                );
                row.appendChild(renderedContent);
            }
            const imagePaths = Array.isArray(candidate.image_paths)
                ? candidate.image_paths.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)
                : [];
            if (imagePaths.length) {
                const imageStrip = document.createElement('div');
                imageStrip.className = 'mt-3 flex flex-wrap gap-2';
                imagePaths.slice(0, 4).forEach((path, imageIndex) => {
                    const imageButton = document.createElement('button');
                    imageButton.type = 'button';
                    imageButton.className = 'flex min-h-11 min-w-11 items-center justify-center rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500';
                    imageButton.setAttribute('aria-label', `放大查看已收录候选题配图 ${imageIndex + 1}`);
                    const image = document.createElement('img');
                    image.src = path;
                    image.alt = '已收录候选题配图';
                    image.loading = 'lazy';
                    image.decoding = 'async';
                    image.setAttribute('data-safe-image-open', 'true');
                    image.className = 'h-20 w-24 rounded-lg border border-slate-200 bg-white object-contain dark:border-slate-700 dark:bg-slate-950';
                    imageButton.appendChild(image);
                    imageButton.addEventListener('click', event => {
                        if (event.target === imageButton) image.click();
                    });
                    imageStrip.appendChild(imageButton);
                });
                row.appendChild(imageStrip);
            }
            const reasons = Array.isArray(candidate.reasons) ? candidate.reasons.filter(Boolean) : [];
            if (reasons.length) {
                const reasonText = document.createElement('p');
                reasonText.className = 'mt-2 text-[9px] font-semibold text-amber-700 dark:text-amber-200';
                reasonText.textContent = reasons.map(duplicateReasonLabel).join(' · ');
                row.appendChild(reasonText);
            }
            container.appendChild(row);
        }

        function renderParsedDuplicateReview(entries, mode = 'inspect') {
            const list = document.getElementById('parsedDuplicateReviewList');
            if (!list) return;
            prepareParsedDuplicateCandidateRendering(list);
            list.textContent = '';
            entries.forEach(entry => {
                const section = document.createElement('section');
                section.className = 'rounded-2xl border border-amber-200/80 bg-amber-50/50 p-4 dark:border-amber-500/35 dark:bg-amber-500/10';
                const heading = document.createElement('h4');
                heading.className = 'text-xs font-bold text-slate-800 dark:text-slate-100';
                heading.textContent = entry.label;
                section.appendChild(heading);
                if (mode === 'batch' && Number.isInteger(entry.index)) {
                    const choice = document.createElement('label');
                    choice.className = 'flex min-h-11 cursor-pointer items-center gap-2 text-xs font-semibold text-amber-800 dark:text-amber-200';
                    const checkbox = document.createElement('input');
                    checkbox.type = 'checkbox';
                    checkbox.className = 'duplicate-keep-checkbox h-4 w-4';
                    checkbox.dataset.questionIndex = String(entry.index);
                    const caption = document.createElement('span');
                    caption.textContent = '保留并导入这道题';
                    choice.append(checkbox, caption);
                    section.appendChild(choice);
                    const draft = document.createElement('div');
                    draft.className = 'duplicate-current-question mb-2 break-words text-xs leading-6';
                    section.appendChild(draft);
                    const card = document.getElementById(`parsed-card-${entry.index}`);
                    const text = card?.querySelector('.card-content-textarea')?.value || parsedQuestionsData[entry.index]?.content || '';
                    window.renderQuestionPreviewContent(draft, text, { includeImages: true });
                }

                const result = entry.result || {};
                const candidates = Array.isArray(result.candidates) ? result.candidates : [];
                const batchMatches = Array.isArray(result.batch_matches) ? result.batch_matches : [];
                const meta = document.createElement('p');
                meta.className = 'mt-1 text-[10px] leading-5 text-slate-600 dark:text-slate-300';
                const visualNote = result.needs_visual_review ? '；配图需人工核对' : '';
                meta.textContent = `题库候选 ${candidates.length} 道，本批重复 ${batchMatches.length || duplicateBatchMatchCount(result)} 道${visualNote}`;
                section.appendChild(meta);

                candidates.forEach(candidate => appendDuplicateCandidate(section, candidate));
                batchMatches.forEach(match => {
                    const note = document.createElement('p');
                    note.className = 'mt-2 rounded-lg border border-indigo-100 bg-indigo-50 px-3 py-2 text-[10px] font-semibold text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-500/10 dark:text-indigo-200';
                    let targetLabel = '本批另一道题';
                    const targetKey = typeof match === 'string'
                        ? match
                        : String(match.client_key || match.other_client_key || '');
                    const targetIndex = Number(targetKey.split('-').pop());
                    if (Number.isInteger(targetIndex) && targetIndex >= 0) {
                        targetLabel = `本批第 ${targetIndex + 1} 题`;
                    }
                    note.textContent = `与${targetLabel}疑似重复，请一并核对。`;
                    section.appendChild(note);
                });
                list.appendChild(section);
            });
        }

        function openParsedDuplicateReviewModal(entries, mode = 'batch') {
            const modal = document.getElementById('parsedDuplicateReviewModal');
            if (!modal) return Promise.resolve('review');
            if (parsedDuplicateReviewResolver) {
                parsedDuplicateReviewResolver('review');
                parsedDuplicateReviewResolver = null;
            }
            renderParsedDuplicateReview(entries, mode);
            if (modal) modal.dataset.reviewMode = mode;
            const title = document.getElementById('parsedDuplicateReviewTitle');
            const returnBtn = document.getElementById('duplicateReviewReturnBtn');
            const skipBtn = document.getElementById('duplicateReviewSkipBtn');
            const independentBtn = document.getElementById('duplicateReviewIndependentBtn');
            if (title) title.textContent = mode === 'inspect' ? '查重依据' : '发现疑似已收录题目';
            if (returnBtn) returnBtn.textContent = mode === 'inspect' ? '关闭' : '返回审查';
            if (skipBtn) skipBtn.classList.toggle('hidden', mode !== 'batch');
            if (independentBtn) {
                independentBtn.classList.toggle('hidden', mode === 'inspect');
                independentBtn.textContent = mode === 'single' ? '仍作为独立题保存' : '导入勾选题目及其余非重复题';
            }

            modal.classList.remove('hidden');
            modal.classList.add('flex');
            modal.setAttribute('aria-hidden', 'false');
            window.MathBankModal.open(modal, {
                onEscape: () => closeParsedDuplicateReviewModal('review')
            });
            setTimeout(() => {
                modal.classList.remove('opacity-0');
                const surface = modal.querySelector('[data-modal-surface]');
                if (surface) {
                    surface.classList.remove('scale-95');
                    surface.classList.add('scale-100');
                }
            }, 20);
            return new Promise(resolve => {
                parsedDuplicateReviewResolver = resolve;
            });
        }

        function closeParsedDuplicateReviewModal(action = 'review') {
            const modal = document.getElementById('parsedDuplicateReviewModal');
            if (action === 'independent' && modal?.dataset.reviewMode === 'batch') {
                action = { action: 'selected', indices: Array.from(modal.querySelectorAll('.duplicate-keep-checkbox:checked'))
                    .map(input => Number(input.dataset.questionIndex)).filter(Number.isInteger) };
            }
            resetParsedDuplicateCandidateRendering();
            if (modal && !modal.classList.contains('hidden')) {
                window.MathBankModal.close(modal);
                modal.classList.add('opacity-0');
                modal.setAttribute('aria-hidden', 'true');
                const surface = modal.querySelector('[data-modal-surface]');
                if (surface) {
                    surface.classList.remove('scale-100');
                    surface.classList.add('scale-95');
                }
                setTimeout(() => {
                    modal.classList.add('hidden');
                    modal.classList.remove('flex');
                }, 200);
            }
            const resolve = parsedDuplicateReviewResolver;
            parsedDuplicateReviewResolver = null;
            if (resolve) resolve(action);
        }

        function parsedDuplicateReviewEntries(indices, results = parsedDuplicateResults) {
            return indices.map(index => ({
                index,
                label: `拆解结果第 ${index + 1} 题`,
                result: results.get(index) || parsedDuplicateResults.get(index) || {}
            }));
        }

        function openParsedDuplicateReview(index) {
            const result = parsedDuplicateResults.get(index);
            if (!result) return;
            openParsedDuplicateReviewModal(parsedDuplicateReviewEntries([index]), 'inspect');
        }

        function applySaveTimeDuplicateConflict(index, data) {
            const candidates = Array.isArray(data && data.candidates)
                ? data.candidates.map(candidate => ({
                    ...candidate,
                    level: 'exact',
                    score: 1,
                    reasons: ['EXACT_TEXT'],
                    needs_visual_review: true
                }))
                : [];
            const result = {
                client_key: `save-conflict-${index}`,
                snapshot_hash: String(data && data.snapshot_hash || ''),
                level: 'exact',
                candidates: candidates,
                batch_matches: [],
                needs_visual_review: true
            };
            parsedDuplicateResults.set(index, result);
            const currentItem = buildParsedQuestionDuplicateItem(index, parsedQuestionsGeneration);
            if (currentItem) {
                parsedDuplicateSnapshots.set(index, serializeQuestionDuplicateItem(currentItem));
            }
            parsedDuplicateCheckStatus = 'ready';
            parsedDuplicateSummaryVisible = true;
            updateParsedDuplicateBadge(index);
            updateParsedDuplicateSummary();
            return result;
        }

        function focusFirstParsedDuplicate(indices) {
            const firstIndex = indices[0];
            const card = document.getElementById(`parsed-card-${firstIndex}`);
            if (!card) return;
            card.scrollIntoView({ behavior: 'smooth', block: 'center' });
            card.classList.add('ring-2', 'ring-amber-400');
            setTimeout(() => card.classList.remove('ring-2', 'ring-amber-400'), 2200);
            const badge = card.querySelector('.card-duplicate-badge');
            if (badge) badge.focus({ preventScroll: true });
        }

        async function checkEditorDuplicateBeforeSave(editorSession) {
            const item = buildEditorQuestionDuplicateItem(editorSession);
            const localSnapshot = serializeQuestionDuplicateItem(item);
            try {
                const data = await requestQuestionDuplicateCheck([item]);
                const result = data.items.find(entry => String(entry.client_key) === item.client_key);
                if (!result) throw new Error('查重结果与当前题目无法对应');
                if (data.index && data.index.ready === false) {
                    const coverage = Math.min(99, Math.floor(Number(data.index.coverage || 0) * 100));
                    const warning = String(data.index.warning || '');
                    showToast(warning || `查重索引仍在构建，当前覆盖约 ${coverage}% 题库。`, 'warning');
                }
                let duplicateOverride = '';
                if (duplicateResultHasSignal(result)) {
                    const action = await openParsedDuplicateReviewModal([{
                        label: editorSession && editorSession.questionId ? '当前编辑题目' : '当前待录入题目',
                        result: result
                    }], 'single');
                    if (action !== 'independent') {
                        return { allowed: false, localSnapshot: localSnapshot };
                    }
                    duplicateOverride = 'independent';
                }
                const currentSnapshot = serializeQuestionDuplicateItem(
                    buildEditorQuestionDuplicateItem(editorSession)
                );
                if (currentSnapshot !== localSnapshot) {
                    showToast('题目在查重期间已发生变化，请重新保存以再次查重。', 'info');
                    return { allowed: false, localSnapshot: localSnapshot };
                }
                return {
                    allowed: true,
                    localSnapshot: localSnapshot,
                    duplicateOverride: duplicateOverride,
                    duplicateSnapshotHash: String(result.snapshot_hash || '')
                };
            } catch (error) {
                if (error && error.isValidationError) {
                    showToast(`查重请求内容无效：${error.message}。请修正后重试。`, 'warning');
                    return { allowed: false, checkFailed: true, localSnapshot: localSnapshot };
                }
                showToast(`查重暂不可用：${error.message}。本次将继续保存，请稍后人工核对。`, 'warning');
                return { allowed: true, checkFailed: true, localSnapshot: localSnapshot };
            }
        }
