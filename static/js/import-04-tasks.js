        function setupImportFileHandlers() {
            const texDrop = document.getElementById('texDropzone');
            const texInput = document.getElementById('texFileInput');
            const texFileName = document.getElementById('texFileName');
            const texFileIcon = document.getElementById('texFileIcon');
            const latexTextarea = document.getElementById('importLatexContent');

            const imagesDrop = document.getElementById('imagesDropzone');
            const imagesInput = document.getElementById('imagesFileInput');
            const imagesCountName = document.getElementById('imagesCountName');
            const imagesFileIcon = document.getElementById('imagesFileIcon');
            const imagesListContainer = document.getElementById('importImagesList');

            // LaTeX / Markdown / PDF / Word file drag & select
            if (!texDrop || !texInput || !texFileName || !texFileIcon || !latexTextarea) {
                console.error('[Import] 试卷文件上传控件不完整，无法初始化文件选择。');
                return;
            }
            texDrop.addEventListener('click', () => texInput.click());
            texInput.addEventListener('change', (e) => handleTexFileSelect(e.target.files[0]));

            ['dragenter', 'dragover'].forEach(eventName => {
                texDrop.addEventListener(eventName, (e) => {
                    e.preventDefault();
                    texDrop.classList.add('border-brand-500', 'bg-brand-50/20');
                }, false);
            });

            ['dragleave', 'drop'].forEach(eventName => {
                texDrop.addEventListener(eventName, (e) => {
                    e.preventDefault();
                    texDrop.classList.remove('border-brand-500', 'bg-brand-50/20');
                }, false);
            });

            texDrop.addEventListener('drop', (e) => {
                const file = e.dataTransfer.files[0];
                const lowerFileName = file ? file.name.toLowerCase() : '';
                if (file && (lowerFileName.endsWith('.tex') || lowerFileName.endsWith('.md') || lowerFileName.endsWith('.pdf') || lowerFileName.endsWith('.docx'))) {
                    handleTexFileSelect(file);
                } else {
                    showToast('请拖入有效的 .tex、.md、.pdf 或 .docx (Word) 格式试卷文件！', 'warning');
                }
            });

            function readFileAsArrayBuffer(file) {
                if (file && typeof file.arrayBuffer === 'function') {
                    return file.arrayBuffer();
                }
                return new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(reader.result);
                    reader.onerror = () => reject(reader.error || new Error('无法读取本地文件'));
                    reader.readAsArrayBuffer(file);
                });
            }

            async function decodeTexFileLocally(file) {
                const buffer = await readFileAsArrayBuffer(file);
                const bytes = new Uint8Array(buffer || new ArrayBuffer(0));
                const label = file.name.toLowerCase().endsWith('.md') ? 'Markdown' : 'TeX';
                if (!bytes.length) throw new Error(`${label} 文件为空`);
                const sourceLimit = window.MathBankLimits?.text_source_bytes || 5 * 1024 * 1024;
                if (bytes.length > sourceLimit) throw new Error(`${label} 文件超过 ${sourceLimit / (1024 * 1024)}MB 上限`);

                const attempts = [];
                if ((bytes[0] === 0xFF && bytes[1] === 0xFE) || (bytes[0] === 0xFE && bytes[1] === 0xFF)) {
                    attempts.push('utf-16');
                } else if (bytes.length >= 8) {
                    let evenNuls = 0;
                    let oddNuls = 0;
                    const sampleLength = Math.min(bytes.length, 200);
                    for (let i = 0; i < sampleLength; i++) {
                        if (bytes[i] === 0) {
                            if (i % 2 === 0) evenNuls++;
                            else oddNuls++;
                        }
                    }
                    if (oddNuls > Math.max(2, evenNuls * 3)) attempts.push('utf-16le');
                    if (evenNuls > Math.max(2, oddNuls * 3)) attempts.push('utf-16be');
                }
                attempts.push('utf-8', 'gb18030');

                for (const encoding of attempts) {
                    try {
                        const decoded = new TextDecoder(encoding, {fatal: true}).decode(bytes);
                        return decoded
                            .replace(/^\uFEFF/, '')
                            .replace(/\u0000/g, '')
                            .replace(/\r\n?/g, '\n');
                    } catch (_error) {
                        // Continue through the explicit safe encoding fallbacks.
                    }
                }
                throw new Error(`无法识别文件编码，请将 ${label} 另存为 UTF-8 后重试`);
            }

            function applyLocallyReadTex(file, source, diagnostics = null, serverTitle = '') {
                latexTextarea.value = source || '';
                latexTextarea.disabled = false;
                window.currentTexDiagnostics = diagnostics;
                const titleInput = document.getElementById('importPaperTitle');
                const autoTitle = serverTitle || extractTitleFromImportSource(source || '', window.currentImportSourceFormat);
                if (autoTitle) {
                    titleInput.value = autoTitle;
                } else if (!titleInput.value.trim()) {
                    titleInput.value = file.name.replace(/\.[^/.]+$/, '');
                }
                syncImportStep();
                return autoTitle;
            }

            function handleTexFileSelect(file) {
                if (!file) return;
                const lowerFileName = file.name.toLowerCase();
                if (!lowerFileName.endsWith('.tex') && !lowerFileName.endsWith('.md') && !lowerFileName.endsWith('.pdf') && !lowerFileName.endsWith('.docx')) {
                    showToast('仅支持 .tex、.md、.pdf 或 .docx 试卷文件。', 'warning');
                    texInput.value = '';
                    return;
                }
                const sourceFormat = lowerFileName.endsWith('.md') ? 'markdown' : 'tex';
                const sourceLabel = sourceFormat === 'markdown' ? 'Markdown' : 'TeX';
                invalidateImportTextRead();
                setImportTextSourceFormat(sourceFormat);
                window.currentTexDiagnostics = null;
                updateImportSourceView(lowerFileName.endsWith('.pdf') ? 'pdf' : lowerFileName.endsWith('.docx') ? 'docx' : sourceFormat);
                const texImagesSection = document.getElementById('texImagesSection');
                
                if (lowerFileName.endsWith('.docx')) {
                    window.currentDocxFile = file;
                    window.currentPdfFile = null;
                    texFileName.textContent = file.name;
                    texFileName.className = "text-xs text-brand-600 font-bold";
                    texFileIcon.className = "fa-solid fa-file-word text-blue-600 text-xl mb-1.5 animate-bounce";
                    latexTextarea.value = `[Word (.docx) 试卷已成功载入: ${file.name}]\n系统将安全提取 OMML 公式与高清插图；MathType 公式无法可靠转换时会保留原预览图并标记人工核对。`;
                    latexTextarea.disabled = true;
                    
                    const titleInput = document.getElementById('importPaperTitle');
                    if (!titleInput.value) {
                        titleInput.value = file.name.replace(/\.[^/.]+$/, "");
                    }
                    
                    const pdfRangeContainer = document.getElementById('pdfPageRangeContainer');
                    if (pdfRangeContainer) pdfRangeContainer.classList.add('hidden');
                    if (texImagesSection) texImagesSection.classList.add('hidden');
                } else if (lowerFileName.endsWith('.pdf')) {
                    window.currentDocxFile = null;
                    window.currentPdfFile = file;
                    texFileName.textContent = file.name;
                    texFileName.className = "text-xs text-brand-600 font-bold";
                    texFileIcon.className = "fa-solid fa-file-pdf text-brand-500 text-xl mb-1.5 animate-bounce";
                    latexTextarea.value = `[PDF 试卷已成功载入: ${file.name}]\n总页数、高清转换与插图定位将会在点击“开始解析”后于后台异步执行。`;
                    latexTextarea.disabled = true;
                    
                    const titleInput = document.getElementById('importPaperTitle');
                    if (!titleInput.value) {
                        titleInput.value = file.name.replace(/\.[^/.]+$/, "");
                    }
                    
                    const pdfRangeContainer = document.getElementById('pdfPageRangeContainer');
                    if (pdfRangeContainer) pdfRangeContainer.classList.remove('hidden');
                    if (texImagesSection) texImagesSection.classList.add('hidden');
                } else {
                    window.currentDocxFile = null;
                    window.currentPdfFile = null;
                    window.currentTexDiagnostics = null;
                    texFileName.textContent = file.name;
                    texFileName.className = "text-xs text-brand-600 font-bold";
                    texFileIcon.className = "fa-solid fa-file-circle-check text-brand-500 text-xl mb-1.5 animate-bounce";
                    latexTextarea.disabled = true;
                    latexTextarea.value = `正在安全读取并检查 ${sourceLabel} 源文编码与结构...`;
                    
                    const pdfRangeContainer = document.getElementById('pdfPageRangeContainer');
                    if (pdfRangeContainer) pdfRangeContainer.classList.add('hidden');
                    if (texImagesSection) texImagesSection.classList.remove('hidden');
                    
                    const runBtn = document.getElementById('runParseBtn');
                    if (runBtn) {
                        runBtn.disabled = true;
                        runBtn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i><span>正在读取 ${sourceLabel}...</span>`;
                    }
                    const readToken = `${Date.now()}-${Math.random()}`;
                    window.currentTexReadToken = readToken;
                    let localTitle = '';
                    decodeTexFileLocally(file)
                    .then(localSource => {
                        if (window.currentTexReadToken !== readToken) return null;
                        localTitle = applyLocallyReadTex(file, localSource);

                        const formData = new FormData();
                        formData.append('file', file);
                        const controller = typeof AbortController === 'function' ? new AbortController() : null;
                        const timeoutId = controller ? setTimeout(() => controller.abort(), MathBankTimeouts.UPLOAD_MS) : null;
                        const sourceEndpoint = sourceFormat === 'markdown' ? '/api/upload/markdown-source' : '/api/upload/tex-source';
                        return fetch(sourceEndpoint, {
                            method: 'POST',
                            headers: {'X-Local-Token': localStorage.getItem('local_token') || ''},
                            body: formData,
                            signal: controller ? controller.signal : undefined
                        })
                        .then(async response => {
                            const data = await response.json().catch(() => ({}));
                            if (!response.ok || data.status !== 'success') {
                                throw new Error(data.message || data.detail || `HTTP ${response.status}`);
                            }
                            return data;
                        })
                        .then(data => {
                            if (window.currentTexReadToken !== readToken) return;
                            const autoTitle = applyLocallyReadTex(
                                file,
                                data.source || localSource,
                                data.diagnostics || null,
                                data.title || ''
                            );
                            if (autoTitle && autoTitle !== localTitle) {
                                showToast(`已自动从 ${sourceLabel} 文件中读取试卷标题：${autoTitle}`);
                            }
                            const diagnostics = data.diagnostics || {};
                            if (diagnostics.encoding_fallback) {
                                showToast(`已按 ${diagnostics.encoding} 编码安全读取该 ${sourceLabel} 文件。`, 'info');
                            }
                            if (Array.isArray(diagnostics.warnings) && diagnostics.warnings.length) {
                                showToast(`${sourceLabel} 预检发现 ${diagnostics.warnings.length} 项提示，拆分后会继续显示。`, 'warning');
                            }
                        })
                        .catch(error => {
                            if (window.currentTexReadToken !== readToken) return;
                            console.warn(`${sourceLabel} 后端预检不可用，已保留浏览器本地读取结果:`, error);
                            window.currentTexDiagnostics = {
                                local_read_fallback: true,
                                warnings: [`后端 ${sourceLabel} 预检暂不可用，已使用浏览器本地读取结果`]
                            };
                            showToast(sourceFormat === 'markdown'
                                ? 'Markdown 文件已读取；后端预检暂不可用，不影响继续编辑。'
                                : 'TeX 文件已读取；后端预检暂不可用，不影响继续编辑。', 'warning');
                        })
                        .finally(() => {
                            if (timeoutId) clearTimeout(timeoutId);
                        });
                    })
                    .catch(error => {
                        if (window.currentTexReadToken !== readToken) return;
                        latexTextarea.value = '';
                        latexTextarea.disabled = false;
                        texInput.value = '';
                        texFileName.textContent = `${sourceLabel} 文件读取失败，请重新选择`;
                        texFileName.className = 'text-xs text-red-500 font-bold';
                        showToast(`${sourceLabel} 文件读取失败：${error.message}`, 'error');
                        syncImportStep();
                    })
                    .finally(() => {
                        if (window.currentTexReadToken !== readToken) return;
                        window.currentTexReadToken = null;
                        if (runBtn) {
                            runBtn.disabled = false;
                            runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i><span>开始解析</span>';
                        }
                    });
                }
                syncImportStep();
            }

            // 旧版独立配图区在部分页面布局中不存在；仅在整套控件齐全时绑定，
            // 避免空元素让试卷文件选择和后续初始化一起中断。
            if (imagesDrop && imagesInput && imagesCountName && imagesFileIcon && imagesListContainer) {
                imagesDrop.addEventListener('click', () => imagesInput.click());
                imagesInput.addEventListener('change', (e) => handleImagesSelect(e.target.files));

                ['dragenter', 'dragover'].forEach(eventName => {
                    imagesDrop.addEventListener(eventName, (e) => {
                        e.preventDefault();
                        imagesDrop.classList.add('border-brand-500', 'bg-brand-50/20');
                    }, false);
                });

                ['dragleave', 'drop'].forEach(eventName => {
                    imagesDrop.addEventListener(eventName, (e) => {
                        e.preventDefault();
                        imagesDrop.classList.remove('border-brand-500', 'bg-brand-50/20');
                    }, false);
                });

                imagesDrop.addEventListener('drop', (e) => {
                    handleImagesSelect(e.dataTransfer.files);
                });
            }

            function handleImagesSelect(files) {
                if (!files || files.length === 0) return;
                const allowedExtensions = ['.png', '.jpg', '.jpeg', '.gif', '.webp'];
                let rejected = 0;
                for (let i = 0; i < files.length; i++) {
                    const f = files[i];
                    const lowerName = (f.name || '').toLowerCase();
                    const allowed = f.type.startsWith('image/') && allowedExtensions.some(ext => lowerName.endsWith(ext));
                    if (allowed && batchSelectedImages.length < 20) {
                        if (!batchSelectedImages.some(img => img.name === f.name)) {
                            batchSelectedImages.push(f);
                        }
                    } else {
                        rejected++;
                    }
                }
                renderImagesList();
                if (rejected) {
                    showToast(`有 ${rejected} 个文件不是受支持的图片，或已超过 20 张上限。`, 'warning');
                }
            }

            const sourceFormatSelector = document.getElementById('importSourceFormat');
            if (sourceFormatSelector) sourceFormatSelector.addEventListener('change', () => {
                if (window.currentTexReadToken && latexTextarea.disabled) latexTextarea.value = '';
                invalidateImportTextRead();
                latexTextarea.disabled = false;
                window.currentTexDiagnostics = null;
                setImportTextSourceFormat(sourceFormatSelector.value);
                updateImportSourceView(window.currentImportSourceFormat);
                syncImportStep();
            });

            // Manual edits must keep a delayed source precheck from overwriting them.
            latexTextarea.addEventListener('input', () => {
                invalidateImportTextRead();
                window.currentTexDiagnostics = null;
                const autoTitle = extractTitleFromImportSource(latexTextarea.value, window.currentImportSourceFormat);
                if (autoTitle) {
                    const titleInput = document.getElementById('importPaperTitle');
                    if (titleInput.value.trim() === '') {
                        titleInput.value = autoTitle;
                        showToast(`已从输入中自动读取试卷标题: ${autoTitle}`);
                    }
                }
            });
        }

        function demoteCurrentImportLog(consoleDiv) {
            consoleDiv.querySelectorAll('[data-import-log-state="current"]').forEach(logEl => {
                logEl.dataset.importLogState = 'completed';
                logEl.className = 'text-slate-400 py-0.5';
                logEl.removeAttribute('aria-current');
            });
        }

        function appendImportLog(message, type = 'info') {
            const consoleDiv = document.getElementById('importLogsConsole');
            if (!consoleDiv) return;
            const logEl = document.createElement('div');

            const isCurrentStep = type === 'current' || type === 'success';
            if (isCurrentStep || type === 'error') {
                demoteCurrentImportLog(consoleDiv);
            }

            let colorClass = 'text-slate-500';
            if (isCurrentStep) {
                colorClass = 'text-emerald-500 font-semibold';
                logEl.dataset.importLogState = 'current';
                logEl.setAttribute('aria-current', 'step');
            } else if (type === 'completed') {
                colorClass = 'text-slate-400';
                logEl.dataset.importLogState = 'completed';
            } else if (type === 'error') {
                colorClass = 'text-red-500 font-semibold';
                logEl.dataset.importLogState = 'error';
            } else if (type === 'warning') {
                colorClass = 'text-amber-500';
                logEl.dataset.importLogState = 'warning';
            }

            logEl.className = `${colorClass} py-0.5`;
            logEl.textContent = `[${new Date().toLocaleTimeString()}] ${message}`;
            consoleDiv.appendChild(logEl);
            consoleDiv.scrollTop = consoleDiv.scrollHeight;
        }

        function runAIPaperParse() {
            const titleInput = document.getElementById('importPaperTitle');
            const title = titleInput.value.trim();
            const latex = document.getElementById('importLatexContent').value.trim();
            const sourceFormat = window.currentImportSourceFormat === 'markdown' ? 'markdown' : 'tex';
            const sourceLabel = sourceFormat === 'markdown' ? 'Markdown' : 'TeX';

            if (!latex && !window.currentPdfFile && !window.currentDocxFile) {
                showToast('请粘贴或上传 LaTeX、Markdown 试卷内容，或拖入 PDF、Word 文件！', 'warning');
                return;
            }

            if (!title) {
                if (!confirm('试卷标题为空，导入后题目来源将显示为空。\n确定继续吗？')) {
                    titleInput.focus();
                    return;
                }
            }

            const pdfParseProvider = document.getElementById('pdfParseProvider')?.value || '';
            const pdfParseModelInput = document.getElementById('pdfParseModel');
            const pdfParseModel = (pdfParseModelInput?.value || '').trim();
            if (window.currentPdfFile && pdfParseProvider && !pdfParseModel) {
                showToast('请填写所选拆题 API 的模型名。', 'warning');
                pdfParseModelInput?.focus();
                return;
            }

            // Keep the previous project's draft before clearing its cards.
            window.MathBankDocumentImportSession?.prepareNewImport?.();
            // One generation owns task creation, polling and terminal UI. A
            // reset or a newer import makes every older callback inert.
            const importTaskGeneration = beginDocumentImportTask();
            replaceParsedQuestions([]);

            // Hide placeholder & results, show loading skeleton
            document.getElementById('importPlaceholder').classList.add('hidden');
            document.getElementById('parsedQuestionsWrapper').classList.add('hidden');
            const loadingState = document.getElementById('importLoadingState');
            loadingState.classList.remove('hidden');

            const loadingIcon = loadingState.querySelector('.fa-circle-notch, .fa-spinner, .fa-circle-exclamation');
            if (loadingIcon) {
                loadingIcon.className = 'fa-solid fa-circle-notch fa-spin text-brand-600 text-3xl inline-block';
            }
            
            // Clear logs
            const consoleDiv = document.getElementById('importLogsConsole');
            consoleDiv.innerHTML = '<div>[SYSTEM] 初始化 AI 拆解任务...</div>';
            
            const runBtn = document.getElementById('runParseBtn');
            runBtn.disabled = true;
            runBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin inline-block"></i> <span>正在全力拆解中...</span>';

            const generateAnswersCheckbox = document.getElementById('importGenerateAnswers');
            const generateAnswers = generateAnswersCheckbox ? generateAnswersCheckbox.checked : false;

            // Handle Word (.docx) branch
            if (window.currentDocxFile) {
                document.getElementById('importLoadingText').textContent = '正在上传 Word 试卷并安全提取数学公式与高清插图...';
                appendImportLog('开始上传 Word (.docx) 试卷文件...', 'current');
                document.getElementById('importProgressBarContainer').classList.remove('hidden');
                document.getElementById('importProgressBar').style.width = '0%';

                const docxFormData = new FormData();
                const creation = createDocumentImportRequest(importTaskGeneration, 'docx');
                docxFormData.append('file', window.currentDocxFile);
                docxFormData.append('client_request_id', creation.requestId);
                docxFormData.append('paper_title', title);
                docxFormData.append('generate_answers', generateAnswers ? "true" : "false");
                docxFormData.append('docx_verify_suspicions', selectedDocxSourceVerification() ? 'true' : 'false');

                fetch('/api/upload/docx-task', {
                    method: 'POST',
                    headers: {
                        'X-Local-Token': localStorage.getItem('local_token') || ''
                    },
                    body: docxFormData,
                    signal: creation.controller?.signal
                })
                .then(r => {
                    if (!r.ok) {
                        return r.json().then(errData => {
                            throw new Error(errData.detail || errData.message || `HTTP ${r.status}`);
                        });
                    }
                    return r.json();
                })
                .then(taskData => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) {
                        if (taskData.task_id) requestDocumentTaskCancellation(taskData.task_id, creation.requestId).catch(() => {});
                        return;
                    }
                    if (taskData.status === 'success') {
                        const taskId = taskData.task_id;
                        activeDocumentCreation = null;
                        window.MathBankDocumentImportSession?.update({ taskId, phase: 'running',
                            projectId: taskData.project_id, projectRevision: taskData.project_revision, expiresAt: taskData.expires_at });
                        appendImportLog(`Word 任务已成功创建！任务 ID: ${taskId}，开始轮询分析切片进度...`, 'success');
                        pollPdfTaskStatus(taskId, importTaskGeneration);
                    } else {
                        throw new Error(taskData.message || '创建 Word 解析任务失败');
                    }
                })
                .catch(err => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) return;
                    activeDocumentCreation = null;
                    window.MathBankDocumentImportSession?.update({ phase: 'creation_uncertain', error: String(err.message || err) });
                    console.error(err);
                    appendImportLog(`Word 任务创建失败: ${err.message}`, 'error');
                    
                    const loadingIcon = document.querySelector('#importLoadingState .fa-spinner');
                    if (loadingIcon) {
                        loadingIcon.classList.remove('fa-spinner', 'animate-spin');
                        loadingIcon.classList.add('fa-circle-exclamation', 'text-red-500');
                    }
                    document.getElementById('importLoadingText').textContent = 'Word 上传解析出错！';

                    const loadingState = document.getElementById('importLoadingState');
                    let resetBtn = document.getElementById('resetImportBtn');
                    if (!resetBtn) {
                        resetBtn = document.createElement('button');
                        resetBtn.id = 'resetImportBtn';
                        resetBtn.className = 'mt-4 px-6 py-2.5 rounded-xl bg-gradient-to-r from-slate-500 to-slate-600 hover:from-slate-600 hover:to-slate-700 text-white font-bold text-xs shadow-lg transition-all active:scale-95 flex items-center space-x-2';
                        resetBtn.innerHTML = '<i class="fa-solid fa-arrow-rotate-left"></i><span>重置并重新开始</span>';
                        resetBtn.onclick = resetImportState;
                        loadingState.appendChild(resetBtn);
                    }
                    resetBtn.classList.remove('hidden');
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                });
                return;
            }

            // Handle PDF branch
            if (window.currentPdfFile) {
                document.getElementById('importLoadingText').textContent = '正在上传 PDF 试卷并创建处理任务...';
                appendImportLog('开始上传 PDF 试卷文件...', 'current');
                document.getElementById('importProgressBarContainer').classList.remove('hidden');
                document.getElementById('importProgressBar').style.width = '0%';

                const pdfFormData = new FormData();
                const creation = createDocumentImportRequest(importTaskGeneration, 'pdf');
                pdfFormData.append('file', window.currentPdfFile);
                pdfFormData.append('client_request_id', creation.requestId);
                pdfFormData.append('paper_title', title);
                pdfFormData.append('generate_answers', generateAnswers ? "true" : "false");
                
                const pdfPageRangeInput = document.getElementById('pdfPageRange');
                const pageRange = pdfPageRangeInput ? pdfPageRangeInput.value.trim() : '';
                if (pageRange) {
                    pdfFormData.append('page_range', pageRange);
                }

                const strategy = selectedPdfStrategy();
                pdfFormData.append('pdf_strategy', strategy);
                pdfFormData.append('pdf_verify_suspicions', selectedPdfSourceVerification() ? 'true' : 'false');
                if (strategy === 'layout_aware') {
                    const engine = document.getElementById('pdfOcrEngine')?.value;
                    pdfFormData.append('pdf_ocr_engine', engine || 'existing');
                    if (engine !== 'mineru') {
                        pdfFormData.append('pdf_mineru_figures', document.getElementById('pdfMineruFigures')?.value || 'system');
                    }
                    pdfFormData.append('whole_page_ocr_dpi', document.getElementById('pdfWholePageOcrDpi')?.value || '150');
                }
                if (pdfParseProvider) pdfFormData.append('pdf_parse_model', `${pdfParseProvider}/${pdfParseModel}`);

                fetch('/api/upload/pdf-task', {
                    method: 'POST',
                    headers: {
                        'X-Local-Token': localStorage.getItem('local_token') || ''
                    },
                    body: pdfFormData,
                    signal: creation.controller?.signal
                })
                .then(r => {
                    if (!r.ok) {
                        return r.json().then(errData => {
                            throw new Error(errData.detail || errData.message || `HTTP ${r.status}`);
                        });
                    }
                    return r.json();
                })
                .then(async taskData => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) {
                        if (taskData.task_id && !taskData.reused_project) requestDocumentTaskCancellation(taskData.task_id, creation.requestId).catch(() => {});
                        return;
                    }
                    if (taskData.status === 'success') {
                        const taskId = taskData.task_id;
                        activeDocumentCreation = null;
                        if (taskData.reused_project && taskData.project_id) {
                            const opened = await window.MathBankDocumentImportSession?.openProject(taskData.project_id);
                            if (!opened) throw new Error('原PDF工程未能打开，已有工作稿仍保留，请从工程列表重试。');
                            appendImportLog('已打开这份 PDF 的本地工程，继续使用已保存的校对稿。', 'success');
                            return;
                        }
                        window.MathBankDocumentImportSession?.update({ taskId, phase: 'running',
                            projectId: taskData.project_id, projectRevision: taskData.project_revision, expiresAt: taskData.expires_at });
                        appendImportLog(`任务已成功创建！任务 ID: ${taskId}，开始轮询后台分析进度...`, 'success');
                        pollPdfTaskStatus(taskId, importTaskGeneration);
                    } else {
                        throw new Error(taskData.message || '创建 PDF 解析任务失败');
                    }
                })
                .catch(err => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) return;
                    activeDocumentCreation = null;
                    window.MathBankDocumentImportSession?.update({ phase: 'creation_uncertain', error: String(err.message || err) });
                    console.error(err);
                    appendImportLog(`PDF 任务创建失败: ${err.message}`, 'error');
                    
                    const loadingIcon = document.querySelector('#importLoadingState .fa-spinner');
                    if (loadingIcon) {
                        loadingIcon.classList.remove('fa-spinner', 'animate-spin');
                        loadingIcon.classList.add('fa-circle-exclamation', 'text-red-500');
                    }
                    document.getElementById('importLoadingText').textContent = 'PDF 上传解析出错！';

                    const loadingState = document.getElementById('importLoadingState');
                    let resetBtn = document.getElementById('resetImportBtn');
                    if (!resetBtn) {
                        resetBtn = document.createElement('button');
                        resetBtn.id = 'resetImportBtn';
                        resetBtn.className = 'mt-4 px-6 py-2.5 rounded-xl bg-gradient-to-r from-slate-500 to-slate-600 hover:from-slate-600 hover:to-slate-700 text-white font-bold text-xs shadow-lg transition-all active:scale-95 flex items-center space-x-2';
                        resetBtn.innerHTML = '<i class="fa-solid fa-arrow-rotate-left"></i><span>重置并重新开始</span>';
                        resetBtn.onclick = resetImportState;
                        loadingState.appendChild(resetBtn);
                    }
                    resetBtn.classList.remove('hidden');
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                });
                return;
            }

            // Text-source branch shares image upload, source review, and answer generation.
            document.getElementById('importLoadingText').textContent = '正在上传配套图片并整理文件名映射...';
            appendImportLog('开始检查配套图片...', 'current');
            document.getElementById('importProgressBarContainer').classList.add('hidden');

            let uploadPromise = Promise.resolve({});
            if (batchSelectedImages.length > 0) {
                appendImportLog(`检测到 ${batchSelectedImages.length} 张配图，开始多线程上传中...`, 'current');
                const imgFormData = new FormData();
                batchSelectedImages.forEach(file => {
                    imgFormData.append('files', file);
                });

                uploadPromise = fetch('/api/upload/batch', {
                    method: 'POST',
                    headers: {
                        'X-Local-Token': localStorage.getItem('local_token') || ''
                    },
                    body: imgFormData
                })
                .then(r => r.json())
                .then(data => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) return null;
                    if (data.status === 'success') {
                        appendImportLog('批量配图上传成功！已成功建立本地重命名路径映射。', 'success');
                        return data.mapping;
                    } else {
                        throw new Error(data.message || '图片上传失败');
                    }
                });
            } else {
                appendImportLog('无插图需关联，直接运行大文本 AI 拆解。', 'current');
            }

            uploadPromise
                .then(imageMapping => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) return null;
                    let parseModelFriendly = systemPreferParseModel.includes('/') ? systemPreferParseModel.split('/').pop() : systemPreferParseModel;
                    let parseBrand = 'AI';
                    document.getElementById('importLoadingText').textContent = `${parseBrand} 正在智能分析并拆解试卷，请稍候...`;
                    appendImportLog(`正在调用 ${parseModelFriendly} 教研大模型进行试题智能分割与属性匹配...`, 'current');
                    appendImportLog('大纲映射范围：高中人教版A 必修一至选择性必修三。请耐心等候...', 'info');

                    const parseFormData = new FormData();
                    parseFormData.append('latex_content', latex);
                    parseFormData.append('source_format', sourceFormat);
                    parseFormData.append('paper_title', title);
                    parseFormData.append('image_mapping_json', JSON.stringify(imageMapping));
                    parseFormData.append('generate_answers', generateAnswers ? "true" : "false");

                    return fetch('/api/ai/parse-paper', {
                        method: 'POST',
                        headers: {
                            'X-Local-Token': localStorage.getItem('local_token') || ''
                        },
                        body: parseFormData
                    });
                })
                .then(r => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration) || !r) return null;
                    if (!r.ok) {
                        return r.json().then(errData => {
                            throw new Error(errData.detail || errData.message || `HTTP ${r.status}`);
                        });
                    }
                    return r.json();
                })
                .then(data => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration) || !data) return;
                    if (data.status === 'success') {
                        replaceParsedQuestions(data.questions);
                        appendImportLog(`试卷成功拆解完成！共提取出 ${parsedQuestionsData.length} 道高定数学题。`, 'success');
                        const texDiagnostics = data.tex_diagnostics || {};
                        const estimatedCount = texDiagnostics.question_count_estimate || 0;
                        const actualCount = texDiagnostics.question_count_actual || parsedQuestionsData.length;
                        if (estimatedCount) {
                            appendImportLog(`${sourceLabel} 题数核对：原文约 ${estimatedCount} 题，实际拆分 ${actualCount} 题。`, estimatedCount === actualCount ? 'info' : 'warning');
                        }
                        appendSourceIntegrityLog(texDiagnostics);
                        const texWarnings = Array.isArray(texDiagnostics.warnings) ? texDiagnostics.warnings : [];
                        texWarnings.forEach(message => appendImportLog(`${sourceLabel} 预检：${message}`, 'warning'));
                        if (texWarnings.length) {
                            showToast(`${sourceLabel} 拆分完成，但有 ${texWarnings.length} 项提示需要核对。`, 'warning');
                        }
                        
                        renderParsedQuestionsList(parsedQuestionsData);
                        renderSourceIntegrityReport(texDiagnostics);
                        
                        document.getElementById('importLoadingState').classList.add('hidden');
                        document.getElementById('parsedQuestionsWrapper').classList.remove('hidden');

                        if (generateAnswers) {
                            processAsyncAnswerGeneration(parsedQuestionsData, parsedQuestionsGeneration);
                        }
                    } else {
                        throw new Error(data.message || '拆解失败');
                    }
                })
                .catch(err => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) return;
                    console.error(err);
                    appendImportLog(`拆解出错: ${err.message}`, 'error');

                    const loadingIcon = document.querySelector('#importLoadingState .fa-spinner');
                    if (loadingIcon) {
                        loadingIcon.classList.remove('fa-spinner', 'animate-spin');
                        loadingIcon.classList.add('fa-circle-exclamation', 'text-red-500');
                    }
                    document.getElementById('importLoadingText').textContent = '试卷拆解中断！';

                    const loadingState = document.getElementById('importLoadingState');
                    let resetBtn = document.getElementById('resetImportBtn');
                    if (!resetBtn) {
                        resetBtn = document.createElement('button');
                        resetBtn.id = 'resetImportBtn';
                        resetBtn.className = 'mt-4 px-6 py-2.5 rounded-xl bg-gradient-to-r from-slate-500 to-slate-600 hover:from-slate-600 hover:to-slate-700 text-white font-bold text-xs shadow-lg transition-all active:scale-95 flex items-center space-x-2';
                        resetBtn.innerHTML = '<i class="fa-solid fa-arrow-rotate-left"></i><span>重置并重新开始</span>';
                        resetBtn.onclick = resetImportState;
                        loadingState.appendChild(resetBtn);
                    }
                    resetBtn.classList.remove('hidden');

                    showToast(`试卷拆解失败: ${err.message}`, 'error');
                })
                .finally(() => {
                    if (!isCurrentDocumentImportTask(importTaskGeneration)) return;
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                });
        }

        let documentImportTaskGeneration = 0;
        let activeDocumentPoll = null;
        let activeDocumentCreation = null;

        function createDocumentImportRequest(generation, documentType) {
            const requestId = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
                ? crypto.randomUUID()
                : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, character => {
                    const value = Math.floor(Math.random() * 16);
                    return (character === 'x' ? value : (value & 3) | 8).toString(16);
                });
            const creation = { generation, requestId, documentType,
                controller: typeof AbortController === 'function' ? new AbortController() : null };
            activeDocumentCreation = creation;
            window.currentDocumentClientRequestId = requestId;
            window.MathBankDocumentImportSession?.begin({
                clientRequestId: requestId, documentType, phase: 'creating', taskId: null
            });
            return creation;
        }

        async function fetchDocumentImportJson(url, options = {}, timeoutMs = MathBankTimeouts.QUERY_MS) {
            const controller = typeof AbortController === 'function' ? new AbortController() : null;
            let timeoutId;
            const timeout = new Promise((resolve, reject) => {
                timeoutId = setTimeout(() => {
                    if (controller) controller.abort();
                    const error = new Error('连接本地服务超时，请重新连接查看任务。');
                    error.isConnectionTimeout = true;
                    reject(error);
                }, timeoutMs);
                if (timeoutId && typeof timeoutId.unref === 'function') timeoutId.unref();
            });
            try {
                return await Promise.race([
                    fetch(url, { ...options, signal: controller?.signal }).then(async response => {
                        const data = await response.json().catch(() => ({}));
                        if (!response.ok) {
                            const error = new Error(data.detail || data.message || `HTTP ${response.status}`);
                            error.httpStatus = response.status;
                            error.responseData = data;
                            throw error;
                        }
                        return data;
                    }),
                    timeout
                ]);
            } finally {
                clearTimeout(timeoutId);
            }
        }

        async function requestDocumentTaskCancellation(taskId, requestId, documentType) {
            const url = taskId ? `/api/tasks/${encodeURIComponent(taskId)}/cancel` : '/api/tasks/cancel-by-request';
            if (!taskId && !requestId) throw new Error('没有可确认取消的后台任务。');
            let data;
            try {
                data = await fetchDocumentImportJson(url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-Local-Token': localStorage.getItem('local_token') || '' },
                    body: taskId ? undefined : JSON.stringify({ client_request_id: requestId,
                        ...((documentType || (activeDocumentCreation?.requestId === requestId && activeDocumentCreation.documentType))
                            ? {document_type: documentType || activeDocumentCreation.documentType} : {}) })
                });
            } catch (error) {
                if (error.httpStatus !== 409 || !['completed', 'error', 'interrupted'].includes(error.responseData?.task_status)) throw error;
                data = { ...error.responseData, status: 'success', cancelled: false };
            }
            if (data.status !== 'success' && data.status !== 'cancelled') {
                throw new Error(data.message || data.detail || '服务器尚未确认取消。');
            }
            return data;
        }

        function stopCurrentDocumentPoll() {
            if (activeDocumentPoll?.intervalId) clearInterval(activeDocumentPoll.intervalId);
            activeDocumentPoll = null;
        }

        function beginDocumentImportTask(options = {}) {
            if (!options.skipQueueSnapshot) window.MathBankDocumentQueue?.remember();
            const previousTaskId = activeDocumentPoll?.taskId;
            const previousCreation = activeDocumentCreation;
            if (options.skipCancellation !== true && (previousTaskId || previousCreation)) {
                requestDocumentTaskCancellation(previousTaskId, previousCreation?.requestId
                    || window.currentDocumentClientRequestId, previousCreation?.documentType).catch(() => {});
            }
            if (previousCreation?.controller) previousCreation.controller.abort();
            activeDocumentCreation = null;
            if (typeof stopDocumentResultRetention === 'function') stopDocumentResultRetention();
            documentImportTaskGeneration += 1;
            stopCurrentDocumentPoll();
            window.currentPdfTaskId = null;
            window.currentDocumentClientRequestId = null;
            return documentImportTaskGeneration;
        }

        function isCurrentDocumentImportTask(generation) {
            return generation === documentImportTaskGeneration;
        }

        function isCurrentDocumentPoll(identity) {
            return activeDocumentPoll === identity &&
                isCurrentDocumentImportTask(identity.generation) &&
                window.currentPdfTaskId === identity.taskId;
        }

        function finishDocumentPoll(identity) {
            if (!isCurrentDocumentPoll(identity)) return false;
            clearInterval(identity.intervalId);
            activeDocumentPoll = null;
            return true;
        }

        function cancelCurrentImportTask() {
            return (async () => {
                const taskId = window.currentPdfTaskId;
                const requestId = activeDocumentCreation?.requestId || window.currentDocumentClientRequestId;
                const documentType = activeDocumentCreation?.documentType
                    || (window.currentPdfFile ? 'pdf' : window.currentDocxFile ? 'docx' : undefined);
                const generation = beginDocumentImportTask({ skipCancellation: true });
                appendImportLog('[USER] 已请求中止，正在等待本地服务确认。', 'info');
                window.MathBankDocumentImportSession?.update({ taskId, clientRequestId: requestId, phase: 'cancellation_pending' });
                const loadingState = document.getElementById('importLoadingState');
                if (loadingState) {
                    loadingState.classList.add('hidden');
                }
            
                const runBtn = document.getElementById('runParseBtn');
                if (runBtn) {
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                }
            
                try {
                    const confirmation = await requestDocumentTaskCancellation(taskId, requestId, documentType);
                    if (!isCurrentDocumentImportTask(generation)) return;
                    const taskStatus = confirmation.task_status || confirmation.current_status;
                    const resolvedTaskId = confirmation.task_id || taskId;
                    if (['completed', 'error', 'interrupted'].includes(taskStatus) && resolvedTaskId) {
                        window.currentPdfTaskId = resolvedTaskId;
                        window.MathBankDocumentImportSession?.update({ phase: 'running', taskId: resolvedTaskId });
                        showToast(taskStatus === 'completed' ? '任务已完成，正在读取已完成的结果。' : '任务已停止，正在读取已保留的结果与继续入口。', 'info');
                        pollPdfTaskStatus(resolvedTaskId, generation);
                        return;
                    }
                    const pending = confirmation.cancellation_pending === true;
                    window.MathBankDocumentImportSession?.update({ phase: pending ? 'cancellation_pending' : 'cancelled', taskId });
                    appendImportLog(pending ? '本地服务已登记取消请求，正在等待任务停止。' : '本地服务已确认取消当前拆分任务。', 'info');
                    showToast(pending ? '已登记取消请求，后台停止状态待确认。' : '本地服务已确认取消当前拆分任务。', 'info');
                } catch (error) {
                    if (!isCurrentDocumentImportTask(generation)) return;
                    window.MathBankDocumentImportSession?.update({ phase: 'cancellation_pending', error: error.message });
                    appendImportLog(`取消尚未确认：${error.message}。可重新连接查看后台状态。`, 'warning');
                    showToast('已停止页面等待，但后台取消尚未确认；请重新连接查看状态。', 'warning');
                }
            })();
        }
        window.cancelCurrentImportTask = cancelCurrentImportTask;

        // 全局监听 ESC 键中止拆分流程
        window.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' || e.keyCode === 27) {
                const loadingState = document.getElementById('importLoadingState');
                if (loadingState && !loadingState.classList.contains('hidden')) {
                    cancelCurrentImportTask();
                }
            }
        });

        function pollPdfTaskStatus(taskId, generation) {
            if (!isCurrentDocumentImportTask(generation)) return;
            let lastLog = '';
            const runBtn = document.getElementById('runParseBtn');

            stopCurrentDocumentPoll();
            window.currentPdfTaskId = taskId;
            const identity = { generation, taskId, intervalId: null, pending: false, failures: 0, nextPollAt: 0 };
            activeDocumentPoll = identity;
            window.MathBankDocumentImportSession?.update({ taskId, phase: 'running' });
            identity.intervalId = setInterval(() => {
                if (!isCurrentDocumentPoll(identity) || identity.pending || Date.now() < identity.nextPollAt) return;
                identity.pending = true;
                const previewOption = identity.previewedPdfReview ? '?include_pdf_preview=false' : '';
                fetchDocumentImportJson(`/api/tasks/${encodeURIComponent(taskId)}/status${previewOption}`)
                .then(async task => {
                    if (!isCurrentDocumentPoll(identity)) return;
                    if (identity.previewedPdfReview && ['completed', 'partial'].includes(task.status)
                            && window.activePdfCropSession && !window.activePdfCropSession.closed) {
                        return;  // Keep the crop's original field and generation until it closes.
                    }
                    if (identity.failures > 0) {
                        appendImportLog('已重新连接原任务，继续读取进度。', 'info');
                        document.getElementById('importLoadingText').textContent = task.log || '已重新连接，正在读取任务进度';
                    }
                    identity.failures = 0;
                    identity.nextPollAt = 0;
                    window.MathBankDocumentImportSession?.update({
                        taskId, phase: task.status, documentType: task.document_type,
                        canResume: task.can_resume === true, resumeAction: task.resume_action,
                        diagnostics: task.diagnostics || null, error: task.error || '', log: task.log || '', sourceAvailable: task.source_available === true,
                        projectId: task.project_id, projectRevision: task.project_revision,
                        projectRevisionReceipt: task.project_revision_receipt,
                        expiresAt: task.expires_at, partial: task.partial === true
                    });
                    if (['local_draft', 'ai_metadata'].includes(task.status)
                            || (task.status === 'source_verification'
                                && task.diagnostics?.pdf_local_draft?.persisted === true
                                && Array.isArray(task.data) && task.data.length > 0)) {
                        window.MathBankDocumentImportSession?.previewLocalDraft?.({...task, task_id: task.task_id || taskId});
                    }
                    if (task.progress !== undefined) {
                        document.getElementById('importProgressBar').style.width = `${task.progress}%`;
                    }
                    
                    if (task.log && task.log !== lastLog) {
                        lastLog = task.log;
                        appendImportLog(task.log, 'current');
                        document.getElementById('importLoadingText').textContent = task.log;
                        
                        const subText = document.getElementById('importSubLoadingText');
                        if (subText) {
                            if (task.document_type !== 'docx' && task.diagnostics?.pdf_figure_review?.status === 'running') {
                                subText.textContent = '首次正文稿已保留，正在对照原页核验配图；未通过的配图会保留待补。';
                            } else if (task.status === 'source_verification') {
                                subText.textContent = task.document_type === 'docx'
                                    ? '正在自动核验 Word 原文疑点，确认无误后不再提示。'
                                    : '正在对照原页核验疑点，未确认的内容保留说明，不改写已保存的本地正文。';
                            } else if (task.status === 'layout_analysis') {
                                subText.textContent = '正在对照原页提取配图并核对归属，不确定的图片将保留供人工核对...';
                            } else if (task.status === 'extracting_docx' || (task.log && task.log.includes('OMML'))) {
                                subText.textContent = '正在安全提取 OMML 公式与高清配图，不可靠的公式将保留预览图...';
                            } else if (task.status === 'ocr_extraction' || (task.log && task.log.includes('多模态'))) {
                                subText.textContent = Number(task.diagnostics?.pdf_extraction?.regional_pages) > 0
                                    ? '保留可靠原生文字，仅识别局部区域；复杂页面继续整页识别，请稍候...'
                                    : '正在通过多模态视觉引擎并行转译图文与公式，请稍候...';
                            } else if (task.status === 'local_draft') {
                                subText.textContent = '首次识图稿已保存，正在本地整理题干、原版答案和配图。';
                            } else if (task.status === 'ai_metadata') {
                                subText.textContent = '本地题稿已保留，正在匹配题型和教材分类；可继续校对题目。';
                            } else if (task.status === 'ai_splitting' || (task.log && task.log.includes('大模型') || task.log.includes('pdf-inspector') || task.log.includes('Word 原生'))) {
                                subText.textContent = '文本与公式已提取完毕，正在通过大模型进行题目切片与属性匹配...' +
                                    (Number.isSafeInteger(task.diagnostics?.pdf_splitting?.timeout_seconds)
                                        && task.diagnostics.pdf_splitting.timeout_seconds > 0 && task.diagnostics.pdf_splitting.timeout_seconds <= 7200
                                        ? `每次超时 ${task.diagnostics.pdf_splitting.timeout_seconds} 秒，可恢复失败最多重试一次，复用已提取内容。` : '');
                            } else if (task.status === 'completed') {
                                subText.textContent = task.partial === true && !task.data?.length
                                    ? '识图资料已保存，正在显示题卡尚未整理的原因...'
                                    : '拆解完成，正在呈现题目审查列表...';
                            }
                        }
                    }
                    
                    if (task.page_images && task.page_images.length > 0) {
                        window.pdfPageImages = task.page_images;
                        window.pdfPageNumbers = Array.isArray(task.page_numbers) ? task.page_numbers : [];
                    }
                    if (task.pdf_review_preview === true && window.MathBankDocumentImportSession?.previewPdfReview?.(task)) {
                        identity.previewedPdfReview = true;
                    }
                    if (task.document_type === 'pdf' || task.diagnostics?.pdf_figure_review) {
                        parsedSourceReviewReport = task.diagnostics || null;
                        renderPdfFigureReviewPanel(task.diagnostics || null);
                    }
                    
                    if (task.status === 'completed' || task.status === 'partial') {
                        if (identity.previewedPdfReview || (task.diagnostics?.pdf_partial_checkpoint?.version === 1
                                && task.diagnostics.pdf_partial_checkpoint.task_id === taskId)) {
                            // New saves may start while an earlier group is
                            // settling. Drain every current group; after the
                            // empty check merging stays synchronous so no new
                            // save can lose its receipt to a detached card.
                            while (parsedQuestionSaveInFlight.size || parsedBatchSaveInFlight) {
                                const saves = [...parsedQuestionSaveInFlight.values()];
                                if (parsedBatchSaveInFlight) saves.push(parsedBatchSaveInFlight);
                                await Promise.allSettled(saves);
                                if (!isCurrentDocumentPoll(identity)) return;
                            }
                        }
                        if (!finishDocumentPoll(identity)) return;
                        const activeField = identity.previewedPdfReview && document.activeElement;
                        const fieldSelector = activeField?.matches?.('.card-content-textarea') ? '.card-content-textarea'
                            : activeField?.matches?.('.card-answer-textarea') ? '.card-answer-textarea' : '';
                        const focusedCardId = fieldSelector && activeField.closest('[id^="parsed-card-"]')?.id;
                        const workingCopyRestore = task.diagnostics?.pdf_draft_restore?.working_copy === true;
                        const questions = window.MathBankDocumentImportSession?.mergeCompletion(task.data || [], {workingCopyRestore, taskId}) || task.data || [];
                        replaceParsedQuestions(questions, {saveDraft: !workingCopyRestore && questions.length > 0});
                        window.MathBankDocumentImportSession?.completed(task, questions);
                        if (typeof startDocumentResultRetention === 'function') startDocumentResultRetention(taskId);
                        const isWordTask = task.document_type === 'docx';
                        const documentLabel = isWordTask ? 'Word' : 'PDF';
                        const structureReview = pdfStructureReviewState(task.diagnostics, task);
                        appendImportLog(structureReview.localDraft
                            ? (parsedQuestionsData.length
                                ? `首次识图稿已保存，已在本地整理 ${parsedQuestionsData.length} 道题，可继续校对入库。` +
                                    (structureReview.incomplete ? '未归属原文可展开逐页校对。' : '')
                                : '原文件与逐页识图稿已保存；题卡尚未整理，请展开逐页工作稿核对原因。')
                            : structureReview.incomplete
                            ? `${documentLabel} 原文已保留，当前整理出 ${parsedQuestionsData.length} 道题；拆题尚未全部完成。`
                            : `${documentLabel} 试卷分析并拆解成功！共分析出 ${parsedQuestionsData.length} 道数学题。`, structureReview.incomplete ? 'warning' : 'success');
                        if (structureReview.incomplete) structureReview.lines.forEach(line => appendImportLog(line, 'warning'));
                        if (isWordTask && task.diagnostics) {
                            const report = task.diagnostics;
                            const converted = (report.omml_converted || 0) + (report.mtef_converted || 0);
                            const reviewCount = Number(report.word_extraction_review_count ?? report.review_required ?? 0);
                            appendImportLog(`Word 提取报告：${converted} 个公式已转换，${report.images_extracted || 0} 张图片已保留。` +
                                (reviewCount > 0 ? `仍有 ${reviewCount} 处提取疑点，可展开提取说明查看。` : ''), reviewCount > 0 ? 'warning' : 'info');
                            const structuralMathType = report.mtef_structural_converted || 0;
                            const annotatedMathType = report.mtef_annotation_converted || 0;
                            const compatibleMathType = report.mtef_compatibility_converted || 0;
                            if (structuralMathType || annotatedMathType || compatibleMathType) {
                                appendImportLog(`MathType 明细：${structuralMathType} 个按公式结构转换，${annotatedMathType} 个使用内嵌 LaTeX，${compatibleMathType} 个使用有限文本兼容。`, compatibleMathType > 0 ? 'warning' : 'info');
                            }
                            const restoredNumbers = report.numbering_converted || 0;
                            const restoredFormatting = (report.superscripts_converted || 0)
                                + (report.subscripts_converted || 0)
                                + (report.underlines_converted || 0)
                                + (report.text_styles_converted || 0);
                            if (restoredNumbers || restoredFormatting) {
                                appendImportLog(`Word 排版语义：已恢复 ${restoredNumbers} 个自动编号、${restoredFormatting} 处上下标/下划线/强调格式。`, 'info');
                            }
                            if (reviewCount > 0) {
                                showToast(`Word 仍有 ${reviewCount} 处提取疑点，可展开提取说明查看，不影响导入。`, 'warning');
                            }
                        }
                        appendSourceIntegrityLog(task.diagnostics);
                        const ledgerSummary = callLedgerSummary(task);
                        if (ledgerSummary) appendImportLog(ledgerSummary, 'info');

                        renderParsedQuestionsList(parsedQuestionsData, {diagnostics: task.diagnostics,
                            partial: task.partial === true, saveDraft: !workingCopyRestore});
                        renderSourceIntegrityReport(task.diagnostics);
                        window.MathBankDocumentQueue?.remember();
                        
                        document.getElementById('importLoadingState').classList.add('hidden');
                        document.getElementById('parsedQuestionsWrapper').classList.remove('hidden');
                        if (focusedCardId) {
                            const field = document.getElementById(focusedCardId)?.querySelector(fieldSelector);
                            const sourceEditor = field?.closest?.('.parsed-source-editor');
                            if (sourceEditor) sourceEditor.open = true;
                            field?.focus({preventScroll: true});
                            field?.setSelectionRange(activeField.selectionStart, activeField.selectionEnd,
                                activeField.selectionDirection);
                        }
                        
                        if (['pdf', 'docx'].includes(task.document_type) && task.generate_answers === true
                                && !window.MathBankDocumentImportSession?.isRestored()) {
                            processAsyncAnswerGeneration(parsedQuestionsData, parsedQuestionsGeneration);
                        }

                        runBtn.disabled = false;
                        runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                    } else if (task.status === 'cancelled') {
                        if (!finishDocumentPoll(identity)) return;
                        window.MathBankDocumentImportSession?.update({ phase: 'cancelled', canResume: false });
                        document.getElementById('importLoadingState').classList.add('hidden');
                        runBtn.disabled = false;
                        runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                    } else if (task.status === 'error' || task.status === 'interrupted') {
                        if (!finishDocumentPoll(identity)) return;
                        if (Array.isArray(task.data) && task.data.length
                                && task.diagnostics?.pdf_local_draft?.assembly === 'first_pass_blocks') {
                            const workingCopyRestore = task.diagnostics?.pdf_draft_restore?.working_copy === true;
                            const questions = window.MathBankDocumentImportSession?.mergeCompletion(task.data, {workingCopyRestore}) || task.data;
                            replaceParsedQuestions(questions, {saveDraft: !workingCopyRestore});
                            window.MathBankDocumentImportSession?.completed(task, questions);
                            renderParsedQuestionsList(parsedQuestionsData, {diagnostics: task.diagnostics,
                                partial: true, saveDraft: !workingCopyRestore});
                            renderSourceIntegrityReport(task.diagnostics);
                            document.getElementById('parsedQuestionsWrapper').classList.remove('hidden');
                        } else if (Array.isArray(task.data) && task.data.length && !parsedQuestionsData.length) {
                            replaceParsedQuestions(task.data);
                            renderParsedQuestionsList(parsedQuestionsData);
                            renderSourceIntegrityReport(task.diagnostics);
                            document.getElementById('parsedQuestionsWrapper').classList.remove('hidden');
                        }
                        window.MathBankDocumentImportSession?.update({ phase: task.status, canResume: task.can_resume === true });
                        const localDraft = Boolean(task.diagnostics?.pdf_local_draft);
                        appendImportLog(localDraft ? `本地题稿已保留，可继续校对入库。${task.error || ''}`
                            : `分析失败: ${task.error || '未知错误'}`, localDraft ? 'warning' : 'error');
                        const splittingSummary = pdfProjectParseReportSummary(task.diagnostics)
                            || ((task.diagnostics?.pdf_project_legacy_parse || task.diagnostics?.pdf_project_parse) ? '' : paperSplittingReportSummary(task.diagnostics?.pdf_splitting, task.diagnostics?.pdf_question_validation));
                        if (splittingSummary) {
                            appendImportLog(splittingSummary, 'info');
                            document.getElementById('importSubLoadingText').textContent =
                                (localDraft ? '首次识图稿与本地题卡已保留。' : '逐页提取已经完成，整卷拆题未完成。') + splittingSummary;
                        }
                        const errorLedgerSummary = callLedgerSummary(task);
                        if (errorLedgerSummary) appendImportLog(errorLedgerSummary, 'info');
                        
                        const loadingIcon = document.querySelector('#importLoadingState .fa-circle-notch, #importLoadingState .fa-spinner');
                        if (loadingIcon) {
                            loadingIcon.classList.remove('fa-spinner', 'animate-spin');
                            loadingIcon.classList.add('fa-circle-exclamation', 'text-red-500');
                        }
                        const documentLabel = task.document_type === 'docx' ? 'Word' : 'PDF';
                        document.getElementById('importLoadingText').textContent = localDraft
                            ? `${documentLabel} 本地题稿已保留` : `${documentLabel} 试卷分析中断！`;

                        const loadingState = document.getElementById('importLoadingState');
                        let resetBtn = document.getElementById('resetImportBtn');
                        if (!resetBtn) {
                            resetBtn = document.createElement('button');
                            resetBtn.id = 'resetImportBtn';
                            resetBtn.className = 'mt-4 px-6 py-2.5 rounded-xl bg-gradient-to-r from-slate-500 to-slate-600 hover:from-slate-600 hover:to-slate-700 text-white font-bold text-xs shadow-lg transition-all active:scale-95 flex items-center space-x-2';
                            resetBtn.innerHTML = '<i class="fa-solid fa-arrow-rotate-left"></i><span>重置并重新开始</span>';
                            resetBtn.onclick = resetImportState;
                            loadingState.appendChild(resetBtn);
                        }
                        resetBtn.classList.remove('hidden');
                        
                        runBtn.disabled = false;
                        runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                        showToast(localDraft ? '本地题稿已保留，可继续校对；未完成的分类可手工选择。'
                            : `${documentLabel} 拆解分析失败: ${task.error || '未知错误'}`, localDraft ? 'warning' : 'error');
                    }
                })
                .catch(err => {
                    if (!isCurrentDocumentPoll(identity)) return;
                    identity.failures += 1;
                    const retryDelay = Math.min(15000, 1500 * Math.pow(2, Math.min(identity.failures, 4)));
                    identity.nextPollAt = Date.now() + retryDelay;
                    const missing = err.httpStatus === 404 || err.httpStatus === 410;
                    const authorizationRequired = err.httpStatus === 401 || err.httpStatus === 403;
                    appendImportLog(missing
                        ? `后台任务已不存在：${err.message}。当前校对内容已保留。`
                        : authorizationRequired
                        ? `本地授权校验未通过，请恢复页面授权；保留原任务并继续查询，不会重新上传：${err.message}`
                        : `任务状态待确认，第 ${identity.failures} 次连接失败；${retryDelay / 1000} 秒后继续连接原任务：${err.message}`, 'warning');
                    if (missing) {
                        finishDocumentPoll(identity);
                        window.MathBankDocumentImportSession?.update({ phase: 'missing', error: err.message });
                        document.getElementById('importLoadingText').textContent = '后台任务已不存在，校对内容已保留';
                        const icon = document.querySelector('#importLoadingState .fa-circle-notch, #importLoadingState .fa-spinner');
                        if (icon) icon.className = 'fa-solid fa-circle-exclamation text-amber-500 text-3xl';
                        runBtn.disabled = false;
                        runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> <span>开始解析</span>';
                        showToast('后台确认任务不存在；已停止自动查询，当前校对内容仍保留。', 'warning');
                    } else {
                        window.MathBankDocumentImportSession?.update({ taskId, phase: 'reconnecting', error: err.message });
                        document.getElementById('importLoadingText').textContent = authorizationRequired
                            ? '本地授权待恢复；原任务与校对内容保留，继续查询原任务'
                            : `连接中断，任务状态待确认；${retryDelay / 1000} 秒后自动重连`;
                        const subText = document.getElementById('importSubLoadingText');
                        if (subText) subText.textContent = '继续查询原任务，已有题卡与人工修改保留。可取消等待；不会重新上传或新建解析任务。';
                    }
                })
                .finally(() => {
                    identity.pending = false;
                });
            }, 1500);
        }
