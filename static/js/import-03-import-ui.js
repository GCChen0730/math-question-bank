        function replaceParsedQuestions(nextQuestions) {
            const options = arguments.length > 1 && arguments[1] ? arguments[1] : {};
            if (typeof stopDocumentResultRetention === 'function') stopDocumentResultRetention();
            parsedQuestionsGeneration += 1;
            parsedQuestionsData = Array.isArray(nextQuestions) ? nextQuestions : [];
            parsedQuestionsData.forEach(question => {
                if (parsedQuestionHasSourceReview(question) && !parsedSourceReviewSnapshots.has(question)) {
                    parsedSourceReviewSnapshots.set(question, JSON.stringify([
                        String(question.content || ''), String(question.answer_markdown || '')
                    ]));
                }
                if (parsedQuestionWasVisionVerified(question) && !parsedSourceVisionVerifications.has(question)) {
                    parsedSourceVisionVerifications.set(question, JSON.stringify([
                        String(question.content || ''), String(question.answer_markdown || '')
                    ]));
                }
            });
            renderSourceIntegrityReport(null);
            if (typeof resetParsedDuplicateCheckState === 'function') {
                resetParsedDuplicateCheckState();
            }
            if (options.saveDraft !== false) window.MathBankDocumentImportSession?.saveSoon();
            return parsedQuestionsGeneration;
        }

        function isParsedQuestionSaveContextCurrent(generation, index, question) {
            return generation === parsedQuestionsGeneration &&
                   parsedQuestionsData[index] === question;
        }

        function blockImportResetWhileSaving() {
            if (window.MathBankDocumentQueue?.active()) {
                showToast('批量队列正在处理，请在当前卷完成后暂停。', 'info');
                return true;
            }
            if (parsedQuestionSaveInFlight.size === 0 && !parsedBatchSaveInFlight) return false;
            const activeCount = Math.max(parsedQuestionSaveInFlight.size, parsedBatchSaveInFlight ? 1 : 0);
            showToast(`仍有 ${activeCount} 个导入任务正在处理，请等待完成后再重置或关闭`, 'info');
            return true;
        }


        window.currentImportSourceFormat = 'tex';

        function setImportTextSourceFormat(format) {
            const markdown = format === 'markdown';
            window.currentImportSourceFormat = markdown ? 'markdown' : 'tex';
            const selector = document.getElementById('importSourceFormat');
            if (selector) selector.value = window.currentImportSourceFormat;
            const sourceLabel = document.getElementById('importSourceLabel');
            if (sourceLabel) sourceLabel.textContent = markdown ? '粘贴或编辑 Markdown 源文' : '粘贴或编辑 LaTeX 源码';
            const textarea = document.getElementById('importLatexContent');
            if (textarea) textarea.placeholder = markdown ? '在此粘贴试卷的 Markdown 内容...' : '在此粘贴试卷的 LaTeX 源代码...';
            const imagesLabel = document.getElementById('importImagesLabel');
            if (imagesLabel) imagesLabel.textContent = markdown ? 'Markdown 配套图片（可选）' : 'TeX 配套图片（可选）';
            const imagesHint = document.getElementById('importImagesHint');
            if (imagesHint) imagesHint.textContent = markdown
                ? '支持 PNG、JPEG、GIF、WebP；请保留与 Markdown 图片引用相同的文件名'
                : '支持 PNG、JPEG、GIF、WebP；请尽量保留与 \\includegraphics 相同的文件名';
            const note = document.getElementById('importMarkdownNote');
            if (note) note.hidden = !markdown;
        }

        function invalidateImportTextRead() {
            const reading = Boolean(window.currentTexReadToken);
            window.currentTexReadToken = null;
            if (reading) {
                const runBtn = document.getElementById('runParseBtn');
                if (runBtn) {
                    runBtn.disabled = false;
                    runBtn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i><span>开始解析</span>';
                }
            }
        }

        function updateImportSourceView(kind) {
            const wordVerification = document.getElementById('docxVerificationContainer');
            if (wordVerification) {
                wordVerification.hidden = kind !== 'docx';
                wordVerification.classList.toggle('hidden', kind !== 'docx');
            }
            const details = document.getElementById('importSourceDetails');
            const summary = document.getElementById('importFileSummary');
            const images = document.getElementById('texImagesSection');
            if (!details || !summary || !images) return;
            const binary = kind === 'pdf' || kind === 'docx';
            details.hidden = binary;
            const textSource = kind === 'tex' || kind === 'markdown';
            details.open = textSource;
            images.hidden = !textSource;
            summary.classList.toggle('hidden', !binary);
            summary.textContent = binary ? (kind === 'pdf' ? 'PDF 已选择。请设置页码范围与识别策略，然后开始解析。' : 'Word 已选择。将提取正文、公式和插图，结果可逐题校对。') : '';
        }


        function openImportModal() {
            if (typeof window.selectWorkspace === 'function') {
                window.selectWorkspace('import', '导入中心');
            }
            refreshDocumentResultRetention();
        }

        function closeImportModal() {
            if (blockImportResetWhileSaving()) {
                return;
            }
            if (typeof performOrphanedTempCropsCleanup === 'function') {
                performOrphanedTempCropsCleanup();
            }
            const workspace = document.getElementById('importWorkspaceSection');
            const returnNavTarget = workspace && workspace.dataset.returnNavTarget
                ? workspace.dataset.returnNavTarget
                : 'bank';
            if (workspace) delete workspace.dataset.returnNavTarget;
            if (typeof window.selectWorkspace === 'function') {
                const workspaceName = returnNavTarget === 'paper'
                    ? '智能组卷'
                    : (returnNavTarget === 'dashboard' ? '工作台'
                        : (returnNavTarget === 'qa' ? 'QA · 常见问题' : '题库管理'));
                window.selectWorkspace(returnNavTarget, workspaceName);
            }
            refreshDocumentResultRetention();
        }

        function syncImportStep() {
            const steps = document.querySelectorAll('.import-workspace-steps li');
            const results = document.getElementById('parsedQuestionsWrapper');
            const loading = document.getElementById('importLoadingState');
            const source = document.getElementById('importLatexContent');
            const queue = document.getElementById('documentQueuePanel');
            const queueStep = queue?.dataset.importStep;
            let current = 0;
            if (queueStep === 'parsing') current = 2;
            else if (results && !results.classList.contains('hidden')) current = 3;
            else if (loading && !loading.classList.contains('hidden')) current = 2;
            else if (window.currentPdfFile || window.currentDocxFile || (!source?.disabled && source?.value.trim())) current = 1;
            else if (queue?.open && queueStep === 'configure') current = 1;
            else if (queue?.open && queueStep === 'review') current = 3;
            steps.forEach((step, index) => {
                if (index === current) step.setAttribute('aria-current', 'step');
                else step.removeAttribute('aria-current');
            });
        }

        document.addEventListener('DOMContentLoaded', () => {
            const workspace = document.getElementById('importWorkspaceSection');
            if (workspace && typeof MutationObserver !== 'undefined') {
                new MutationObserver(refreshDocumentResultRetention)
                    .observe(workspace, { attributes: true, attributeFilter: ['class', 'hidden'] });
                // Both the import and document-session scripts change these views.
                const observer = new MutationObserver(syncImportStep);
                for (const id of ['parsedQuestionsWrapper', 'importLoadingState']) {
                    const view = document.getElementById(id);
                    if (view) observer.observe(view, { attributes: true, attributeFilter: ['class'] });
                }
                const queue = document.getElementById('documentQueuePanel');
                if (queue) observer.observe(queue, { attributes: true, attributeFilter: ['open', 'data-import-step'] });
            }
            workspace?.addEventListener('input', event => {
                if (event.target.id === 'importLatexContent') syncImportStep();
            });
            syncImportStep();
            const details = document.getElementById('importSourceDetails');
            if (details) details.addEventListener('toggle', () => {
                const images = document.getElementById('texImagesSection');
                if (images && !window.currentPdfFile && !window.currentDocxFile) images.hidden = !details.open;
            });
        });

        // PDF & Crop Global States
        window.currentPdfFile = null;
        window.pdfPageImages = [];
        window.pdfPageNumbers = [];
        window.currentPdfTaskId = null;
        window.activeCropQuestionIndex = null;
        window.tempCroppedPathsThisSession = [];
        window.pdfCropSessionSerial = 0;
        window.activePdfCropSession = null;

        // Crop Selection variables
        let isDrawing = false;
        let startX = 0;
        let startY = 0;
        let rectLeft = 0;
        let rectTop = 0;
        let rectWidth = 0;
        let rectHeight = 0;
        let activePageIndex = 0;
        let baseWidth = 0;
        let baseHeight = 0;
        let zoomFactor = 1.0;

        function selectedPdfStrategy() {
            const selected = document.querySelector('input[name="pdfStrategy"]:checked');
            return selected ? selected.value : 'layout_aware';
        }

        function selectedPdfSourceVerification() {
            return selectedPdfStrategy() === 'layout_aware' && document.getElementById('pdfVerifySuspicions')?.checked !== false;
        }

        function selectedDocxSourceVerification() {
            return document.getElementById('docxVerifySuspicions')?.checked !== false;
        }

        function updatePdfVerificationOption() {
            const checkbox = document.getElementById('pdfVerifySuspicions');
            const note = document.getElementById('pdfVerifySuspicionsNote');
            const enabled = selectedPdfStrategy() === 'layout_aware';
            if (checkbox) checkbox.disabled = !enabled;
            document.getElementById('pdfVisualOptions')?.classList.toggle('hidden', !enabled);
            const figureChoice = document.getElementById('pdfMineruFigures');
            if (figureChoice) figureChoice.disabled = !enabled || document.getElementById('pdfOcrEngine')?.value === 'mineru';
            if (note) note.textContent = enabled
                ? '对照原页核对疑点，保留待核对说明；题文可在本地校对后入库。'
                : '仅智能图文提取模式可用；当前模式不额外调用模型核验疑点。';
        }

        function updatePdfParseModelOption() {
            const provider = document.getElementById('pdfParseProvider')?.value;
            document.getElementById('pdfParseModelOption')?.classList.toggle('hidden', !provider);
        }

        function originalPdfPageNumber(pageIndex) {
            const number = Number(window.pdfPageNumbers?.[pageIndex]);
            return Number.isInteger(number) && number > 0 ? number : pageIndex + 1;
        }

        window.zoomPdfCropIn = function() {
            zoomFactor = Math.min(3.0, zoomFactor + 0.2);
            applyZoom();
        };

        window.zoomPdfCropOut = function() {
            zoomFactor = Math.max(0.5, zoomFactor - 0.2);
            applyZoom();
        };

        window.resetPdfCropZoom = function() {
            zoomFactor = 1.0;
            applyZoom();
        };

        function applyZoom() {
            const img = document.getElementById('pdfCropActiveImage');
            const container = document.getElementById('pdfCropImageContainer');
            const zoomText = document.getElementById('pdfZoomFactorText');
            if (!img || !container || baseWidth === 0) return;
            
            const w = baseWidth * zoomFactor;
            const h = baseHeight * zoomFactor;
            
            img.style.width = `${w}px`;
            img.style.height = `${h}px`;
            img.style.maxWidth = 'none';
            img.style.maxHeight = 'none';
            
            container.style.width = `${w}px`;
            container.style.height = `${h}px`;
            
            if (zoomText) {
                zoomText.textContent = `${Math.round(zoomFactor * 100)}%`;
            }
            
            clearPdfCropSelection();
        }

        function openPdfCropModalForQuestion(questionIndex, options = {}) {
            const question = parsedQuestionsData[questionIndex];
            const card = document.getElementById(`parsed-card-${questionIndex}`);
            if (!question || !card || card.__sourceQuestion !== question) return;
            const requestedPage = pdfFigureReviewPageIndex(options.pageNumber);
            const initialPageIndex = requestedPage >= 0 ? requestedPage : 0;
            const contentInput = card.querySelector('.card-content-textarea');
            const answerInput = card.querySelector('.card-answer-textarea');
            const snapshots = {content: String(contentInput?.value || ''), answer_markdown: String(answerInput?.value || '')};
            const replacement = options.replacement || null;
            if (replacement && !pdfCropReplacementIsValid(question, snapshots, replacement)) {
                showToast('插图位置已变化，请在最新预览中重新点击需要替换的图片。', 'info');
                return;
            }
            const lastTarget = window.pdfCropLastTargets?.get(question);
            const explicitField = ['content', 'answer_markdown'].includes(options.targetField) ? options.targetField : '';
            const targetField = replacement?.field || explicitField
                || (lastTarget && lastTarget.value === snapshots[lastTarget.field] ? lastTarget.field : 'content');
            window.activePdfCropSession = {
                serial: window.pdfCropSessionSerial = (window.pdfCropSessionSerial || 0) + 1,
                taskId: window.currentPdfTaskId,
                projectId: window.MathBankDocumentImportSession?.getProjectId?.() || null,
                generation: parsedQuestionsGeneration,
                question,
                card,
                cardId: String(question.project_card_id || ''),
                snapshots,
                modelSnapshot: JSON.stringify([question.content, question.answer_markdown]),
                imagePathsSnapshot: JSON.stringify(question.image_paths || []),
                replacement: replacement ? {...replacement} : null,
                targetField,
                slotLabel: typeof options.slotLabel === 'string' ? options.slotLabel : '',
                selections: {},
                submitting: false,
                questionIndex,
                slotId: typeof options.slotId === 'string' ? options.slotId : '',
                closed: false
            };
            if (replacement) {
                window.activePdfCropSession.selections[targetField] = {start: replacement.start || 0, end: replacement.end || 0};
            } else if (!options.slotId && lastTarget && lastTarget.field === targetField && lastTarget.value === snapshots[targetField]) {
                window.activePdfCropSession.selections[targetField] = {start: lastTarget.start, end: lastTarget.end};
            }
            configurePdfCropTarget(window.activePdfCropSession);
            window.activeCropQuestionIndex = questionIndex;
            activePageIndex = initialPageIndex;
            zoomFactor = 1.0;
            baseWidth = 0;
            baseHeight = 0;
            window.lastCropLoadedSrc = '';
            
            // Render sidebar page thumbnails
            renderPdfPagesThumbnails();
            
            // Setup drawing listeners FIRST to avoid load race conditions
            setupPdfCropDrawListeners();
            
            // Load the first page (triggers src change and onload cleanly)
            loadPdfCropPage(initialPageIndex);
            
            // Show modal
            const modal = document.getElementById('pdfCropModal');
            modal.classList.remove('hidden');
            window.MathBankModal.open(modal, { onEscape: closePdfCropModal });
            const openingSession = window.activePdfCropSession;
            setTimeout(() => {
                if (window.activePdfCropSession !== openingSession || openingSession.closed) return;
                modal.classList.remove('opacity-0');
                modal.querySelector('div').classList.remove('scale-95');
                modal.querySelector('div').classList.add('scale-100');
            }, 50);
        }

        function closePdfCropModal() {
            if (window.activePdfCropSession) window.activePdfCropSession.closed = true;
            const closingSession = window.activePdfCropSession;
            const modal = document.getElementById('pdfCropModal');
            window.MathBankModal.close(modal);
            modal.classList.add('opacity-0');
            modal.querySelector('div').classList.remove('scale-100');
            modal.querySelector('div').classList.add('scale-95');
            setTimeout(() => {
                if (window.activePdfCropSession !== closingSession || !closingSession?.closed) return;
                modal.classList.add('hidden');
                clearPdfCropSelection();
            }, 300);
        }

        function renderPdfPagesThumbnails() {
            const container = document.getElementById('pdfPagesThumbnailsContainer');
            container.innerHTML = '';
            
            window.pdfPageImages.forEach((url, i) => {
                const safeUrl = window.MathBankSafe.safeImageUrl(url);
                if (!safeUrl) return;
                const thumb = document.createElement('div');
                thumb.className = `cursor-pointer border-2 rounded-lg overflow-hidden transition-all duration-200 aspect-[3/4] relative group hover:border-brand-500 bg-white ${i === activePageIndex ? 'border-brand-500 shadow-md ring-2 ring-brand-500/20' : 'border-slate-200'}`;
                thumb.innerHTML = `
                    <img src="${window.MathBankSafe.escapeAttribute(safeUrl)}" class="w-full h-full object-cover" loading="lazy" decoding="async">
                    <div class="absolute bottom-1 right-1 bg-black/60 text-white text-[8px] px-1 rounded font-bold">P${originalPdfPageNumber(i)}</div>
                `;
                thumb.onclick = () => {
                    loadPdfCropPage(i);
                };
                container.appendChild(thumb);
            });
        }

        function loadPdfCropPage(pageIdx) {
            if (window.activePdfCropSession?.submitting) return;
            activePageIndex = pageIdx;
            
            // Update active thumbnail border class
            const thumbnails = document.getElementById('pdfPagesThumbnailsContainer').children;
            for (let i = 0; i < thumbnails.length; i++) {
                if (i === pageIdx) {
                    thumbnails[i].className = 'cursor-pointer border-2 rounded-lg overflow-hidden transition-all duration-200 aspect-[3/4] relative group hover:border-brand-500 bg-white border-brand-500 shadow-md ring-2 ring-brand-500/20';
                } else {
                    thumbnails[i].className = 'cursor-pointer border-2 rounded-lg overflow-hidden transition-all duration-200 aspect-[3/4] relative group hover:border-brand-500 bg-white border-slate-200';
                }
            }
            
            document.getElementById('pdfCropPageIndicator').textContent = `原卷第 ${originalPdfPageNumber(pageIdx)} 页（所选 ${pageIdx + 1} / ${window.pdfPageImages.length} 页）`;
            
            const img = document.getElementById('pdfCropActiveImage');
            const safePageUrl = window.MathBankSafe.safeImageUrl(window.pdfPageImages[pageIdx]);
            img.src = safePageUrl || '';
            
            clearPdfCropSelection();
        }

        function setupPdfCropDrawListeners() {
            const wrapper = document.getElementById('pdfCropCanvasWrapper');
            if (!wrapper) return;
            
            // Recreate wrapper to drop old listeners clean
            const newWrapper = wrapper.cloneNode(true);
            wrapper.parentNode.replaceChild(newWrapper, wrapper);
            
            const activeWrapper = document.getElementById('pdfCropCanvasWrapper');
            const activeContainer = document.getElementById('pdfCropImageContainer');
            const activeOverlay = document.getElementById('pdfCropOverlayRect');
            const activeImg = document.getElementById('pdfCropActiveImage');
            
            // Bind trackpad pinch zoom
            activeWrapper.addEventListener('wheel', (e) => {
                if (e.ctrlKey || e.metaKey) {
                    e.preventDefault();
                    const zoomSpeed = 0.03;
                    if (e.deltaY < 0) {
                        zoomFactor = Math.min(3.0, zoomFactor + zoomSpeed);
                    } else {
                        zoomFactor = Math.max(0.5, zoomFactor - zoomSpeed);
                    }
                    applyZoom();
                }
            }, { passive: false });
            
            // Bind image onload
            activeImg.onload = function() {
                if (baseWidth === 0 || activeImg.src !== window.lastCropLoadedSrc) {
                    // Reset style to read original viewport-fitted size
                    activeImg.style.width = '';
                    activeImg.style.height = '';
                    activeImg.style.maxWidth = '';
                    activeImg.style.maxHeight = '';
                    
                    baseWidth = activeImg.clientWidth || 600;
                    baseHeight = activeImg.clientHeight || 800;
                    window.lastCropLoadedSrc = activeImg.src;
                }
                applyZoom();
            };
            
            // Bind drawing select listeners
            activeContainer.addEventListener('mousedown', (e) => {
                if (e.button !== 0) return; // Only left click
                isDrawing = true;
                
                const rect = activeContainer.getBoundingClientRect();
                startX = e.clientX - rect.left;
                startY = e.clientY - rect.top;
                
                rectLeft = startX;
                rectTop = startY;
                rectWidth = 0;
                rectHeight = 0;
                
                activeOverlay.style.left = `${rectLeft}px`;
                activeOverlay.style.top = `${rectTop}px`;
                activeOverlay.style.width = '0px';
                activeOverlay.style.height = '0px';
                activeOverlay.classList.remove('hidden');
                
                e.preventDefault();
            });
            
            window.addEventListener('mousemove', (e) => {
                if (!isDrawing) return;
                
                const rect = activeContainer.getBoundingClientRect();
                let currentX = e.clientX - rect.left;
                let currentY = e.clientY - rect.top;
                
                currentX = Math.max(0, Math.min(currentX, rect.width));
                currentY = Math.max(0, Math.min(currentY, rect.height));
                
                rectLeft = Math.min(startX, currentX);
                rectTop = Math.min(startY, currentY);
                rectWidth = Math.abs(startX - currentX);
                rectHeight = Math.abs(startY - currentY);
                
                activeOverlay.style.left = `${rectLeft}px`;
                activeOverlay.style.top = `${rectTop}px`;
                activeOverlay.style.width = `${rectWidth}px`;
                activeOverlay.style.height = `${rectHeight}px`;
            });
            
            window.addEventListener('mouseup', () => {
                if (!isDrawing) return;
                isDrawing = false;
                
                if (rectWidth > 15 && rectHeight > 15) {
                    document.getElementById('pdfCropConfirmBtn').disabled = false;
                    document.getElementById('pdfCropClearBtn').disabled = false;
                } else {
                    clearPdfCropSelection();
                }
            });
        }

        function clearPdfCropSelection() {
            const overlay = document.getElementById('pdfCropOverlayRect');
            if (overlay) {
                overlay.classList.add('hidden');
                overlay.style.width = '0px';
                overlay.style.height = '0px';
            }
            rectWidth = 0;
            rectHeight = 0;
            
            const confirmBtn = document.getElementById('pdfCropConfirmBtn');
            if (confirmBtn) confirmBtn.disabled = true;
            
            const clearBtn = document.getElementById('pdfCropClearBtn');
            if (clearBtn) clearBtn.disabled = true;
        }

        function submitPdfCropCoordinates() {
            const img = document.getElementById('pdfCropActiveImage');
            const container = document.getElementById('pdfCropImageContainer');
            
            // Adjust coords relative to base (un-zoomed) dimensions
            const containerRect = container.getBoundingClientRect();
            
            const xmin = (rectLeft / containerRect.width) * 100.0;
            const ymin = (rectTop / containerRect.height) * 100.0;
            const xmax = ((rectLeft + rectWidth) / containerRect.width) * 100.0;
            const ymax = ((rectTop + rectHeight) / containerRect.height) * 100.0;
            
            const confirmBtn = document.getElementById('pdfCropConfirmBtn');
            const cropSession = window.activePdfCropSession || {
                taskId: window.currentPdfTaskId,
                projectId: window.MathBankDocumentImportSession?.getProjectId?.() || null,
                generation: parsedQuestionsGeneration,
                questionIndex: window.activeCropQuestionIndex,
                question: parsedQuestionsData[window.activeCropQuestionIndex],
                targetField: 'content',
                closed: false
            };
            if (cropSession.submitting) return;
            if (cropSession.snapshots && !pdfCropTargetIsCurrent(cropSession)) {
                showToast('题卡内容已变化，请关闭截图窗口后重新选择插入位置。', 'info');
                return;
            }
            const targetField = cropSession.targetField;
            const targetSelection = pdfCropTargetSelection(cropSession);
            const cropPageIndex = originalPdfPageNumber(activePageIndex) - 1;
            const cropPageUrl = window.pdfPageImages?.[activePageIndex];
            const cropIsCurrent = () => !cropSession.closed
                && (!window.activePdfCropSession || window.activePdfCropSession === cropSession)
                && cropSession.taskId === window.currentPdfTaskId
                && (cropSession.projectId || null) === (window.MathBankDocumentImportSession?.getProjectId?.() || null)
                && cropSession.generation === parsedQuestionsGeneration
                && parsedQuestionsData[cropSession.questionIndex] === cropSession.question
                && originalPdfPageNumber(activePageIndex) - 1 === cropPageIndex
                && window.pdfPageImages?.[activePageIndex] === cropPageUrl
                && (!cropSession.snapshots || pdfCropTargetIsCurrent(cropSession));
            cropSession.submitting = true;
            const fieldControl = document.getElementById('pdfCropTargetField');
            const positionControl = document.getElementById('pdfCropTargetText');
            if (fieldControl) fieldControl.disabled = true;
            if (positionControl) positionControl.disabled = true;
            confirmBtn.disabled = true;
            confirmBtn.innerHTML = '<i class="fa-solid fa-spinner animate-spin"></i><span>正在裁剪...</span>';
            
            fetch('/api/ai/manual-crop-pdf', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Local-Token': localStorage.getItem('local_token') || ''
                },
                body: JSON.stringify({
                    task_id: cropSession.taskId,
                    ...(cropSession.projectId ? {project_id: cropSession.projectId} : {}),
                    page_index: cropPageIndex,
                    ymin: ymin,
                    xmin: xmin,
                    ymax: ymax,
                    xmax: xmax
                })
            })
            .then(r => {
                if (!r.ok) throw new Error("裁剪失败");
                return r.json();
            })
            .then(data => {
                if (data.status === 'success') {
                    const croppedUrl = window.MathBankSafe.safeImageUrl(data.image_path);
                    if (!croppedUrl) throw new Error('裁剪接口返回了无效的图片路径');
                    // A discarded response still owns a temporary asset that is
                    // cleaned by the existing project/session lifecycle.
                    if (!Array.isArray(window.tempCroppedPathsThisSession)) window.tempCroppedPathsThisSession = [];
                    if (!window.tempCroppedPathsThisSession.includes(croppedUrl)) window.tempCroppedPathsThisSession.push(croppedUrl);
                    if (!cropIsCurrent()) {
                        if (window.activePdfCropSession === cropSession && !cropSession.closed) {
                            showToast('截图期间题卡已变化，已保留当前编辑；请重新选择插入位置。', 'info');
                        }
                        return;
                    }
                    
                    const qIdx = cropSession.questionIndex;
                    if (qIdx !== null && parsedQuestionsData[qIdx]) {
                        const q = parsedQuestionsData[qIdx];
                        if (!q.image_paths) q.image_paths = [];
                        const card = document.getElementById(`parsed-card-${qIdx}`);
                        const textarea = card?.querySelector(targetField === 'answer_markdown'
                            ? '.card-answer-textarea' : '.card-content-textarea');
                        if (!textarea) throw new Error('目标编辑框已关闭，请重新打开题卡后截图');
                        const previous = textarea.value;
                        const replacement = cropSession.replacement;
                        const result = replacement
                            ? {text: replacement.attachment ? previous : previous.slice(0, replacement.start)
                                + croppedUrl + previous.slice(replacement.end), replacedPath: replacement.path}
                            : pdfCropInsertImage(previous, croppedUrl, targetSelection);
                        textarea.value = result.text;
                        q[targetField] = result.text;
                        if (replacement?.attachment) {
                            q.image_paths = q.image_paths.map(path => path === replacement.path ? croppedUrl : path);
                        }
                        if (!q.image_paths.includes(croppedUrl)) q.image_paths.push(croppedUrl);
                        const oldLayoutKey = result.replacedPath && window.ImageLayoutTools?.key(result.replacedPath);
                        const newLayoutKey = window.ImageLayoutTools?.key(croppedUrl);
                        if (oldLayoutKey && newLayoutKey && q.image_layouts?.[oldLayoutKey]) {
                            q.image_layouts = {...q.image_layouts, [newLayoutKey]: {...q.image_layouts[oldLayoutKey]}};
                        }
                        if (result.replacedPath && result.replacedPath !== croppedUrl) {
                            // A manually chosen raster supersedes this field's
                            // drawing only after its last visible use is gone.
                            // Other occurrences and the original import source
                            // retain their drawing evidence.
                            const assetField = targetField === 'content' ? 'content_tikz_assets' : 'answer_tikz_assets';
                            if (replacement && Array.isArray(q[assetField])
                                    && !window.MathBankImageAssets.collect(result.text).includes(result.replacedPath)) {
                                const retainedAssets = q[assetField].filter(asset => asset.image_path !== result.replacedPath);
                                if (retainedAssets.length !== q[assetField].length) {
                                    q[assetField] = retainedAssets;
                                    if (targetField === 'content') {
                                        q.tikz_code = retainedAssets[0]?.tikz_code || '';
                                        q.tikz_reference_image_path = retainedAssets[0]?.reference_image_path || '';
                                    }
                                }
                            }
                            const remaining = [card.querySelector('.card-content-textarea').value,
                                card.querySelector('.card-answer-textarea').value, q.review].join('\n');
                            // Private references are registered separately by
                            // prepare_question_assets; they must not become a
                            // visible, unanchored attachment after replacement.
                            const stillVisible = window.MathBankImageAssets
                                ? window.MathBankImageAssets.collect(remaining).includes(result.replacedPath)
                                : remaining.includes(result.replacedPath);
                            if (!stillVisible) {
                                q.image_paths = q.image_paths.filter(path => path !== result.replacedPath);
                                if (oldLayoutKey && q.image_layouts) delete q.image_layouts[oldLayoutKey];
                            } else if (!q.image_paths.includes(result.replacedPath)) q.image_paths.push(result.replacedPath);
                        }
                        if (cropSession.slotId || replacement) {
                            const receipts = Array.isArray(q.document_import_manual_crops) ? q.document_import_manual_crops : [];
                            q.document_import_manual_crops = receipts.filter(receipt => !(cropSession.slotId && receipt?.slot_id === cropSession.slotId
                                && receipt?.page_number === cropPageIndex + 1)).concat({slot_id: cropSession.slotId,
                                page_number: cropPageIndex + 1, target_field: targetField, image_path: croppedUrl,
                                project_card_id: String(q.project_card_id || ''), original_page_image: cropPageUrl || '',
                                project_id: cropSession.projectId, task_id: cropSession.taskId,
                                session_serial: cropSession.serial, original_selection: [targetSelection.start, targetSelection.end],
                                ...(replacement ? {replaced_image_path: replacement.path} : {}),
                                method: 'manual', ai_verified: false});
                        }
                        q.document_import_source_edited = true;
                        textarea.dispatchEvent(new Event('input', {bubbles: true}));
                        renderParsedCardPreview(card, card.querySelector('.card-content-textarea').value,
                            card.querySelector('.card-answer-textarea').value);
                        const badgesContainer = document.getElementById(`card-images-badges-${qIdx}`);
                        if (badgesContainer) {
                            badgesContainer.innerHTML = '';
                            q.image_paths.forEach(path => appendSafeImageBadge(badgesContainer, path));
                        }
                    }
                    showToast(cropSession.replacement ? '已用新截图替换此图，其他图片保持原位。'
                        : `截图已插入${targetField === 'answer_markdown' ? '答案与解析' : '题干'}的选定位置。`);
                    closePdfCropModal();
                    window.MathBankDocumentImportSession?.saveSoon();
                } else {
                    throw new Error(data.message || "裁剪错误");
                }
            })
            .catch(err => {
                if (!cropIsCurrent()) return;
                console.error(err);
                showToast(`手动截图报错: ${err.message}`, 'error');
            })
            .finally(() => {
                if (!cropIsCurrent() && window.activePdfCropSession !== cropSession) return;
                cropSession.submitting = false;
                if (fieldControl) fieldControl.disabled = !!cropSession.replacement;
                if (positionControl) positionControl.disabled = !!cropSession.replacement;
                if (!cropSession.closed) confirmBtn.disabled = !(rectWidth > 15 && rectHeight > 15);
                confirmBtn.innerHTML = '<i class="fa-solid fa-crop-simple mr-1.5"></i><span>'
                    + (cropSession.replacement ? '确认替换此图' : '确认截取配图') + '</span>';
            });
        }

        function pdfCropTargetIsCurrent(session) {
            const question = parsedQuestionsData[session.questionIndex];
            const card = document.getElementById(`parsed-card-${session.questionIndex}`);
            return question === session.question && card === session.card && card?.__sourceQuestion === question
                && String(question.project_card_id || '') === session.cardId
                && card.querySelector('.card-content-textarea')?.value === session.snapshots.content
                && card.querySelector('.card-answer-textarea')?.value === session.snapshots.answer_markdown
                && JSON.stringify([question.content, question.answer_markdown]) === session.modelSnapshot
                && JSON.stringify(question.image_paths || []) === session.imagePathsSnapshot;
        }

        function pdfCropTargetSelection(session) {
            if (session.replacement) return {start: session.replacement.start || 0, end: session.replacement.end || 0};
            const value = session.snapshots?.[session.targetField] || '';
            const control = document.getElementById('pdfCropTargetText');
            const chosen = control && control.dataset.targetField === session.targetField
                ? {start: control.selectionStart, end: control.selectionEnd} : session.selections?.[session.targetField];
            const clamp = number => Number.isSafeInteger(number) ? Math.max(0, Math.min(number, value.length)) : value.length;
            return {start: clamp(chosen?.start), end: clamp(chosen?.end)};
        }

        function pdfCropInsertImage(value, imagePath, selection) {
            const start = Math.max(0, Math.min(selection.start, value.length));
            const end = Math.max(start, Math.min(selection.end, value.length));
            const selected = value.slice(start, end);
            const oldImage = /^!\[[^\]\n]*\]\(\s*(\/static\/(?:uploads|test_uploads)\/[^\s)]+)\s*\)$/.exec(selected);
            const replacement = /^\[插图待补(?:\s*[:：]\s*[^\]\n]{0,80})?\]$/.test(selected) || oldImage;
            const stop = replacement ? end : start;
            const markdown = `![插图](${imagePath})`;
            const before = value.slice(0, start), after = value.slice(stop);
            const insert = replacement ? markdown : (before && !before.endsWith('\n') ? '\n\n' : '')
                + markdown + (after && !after.startsWith('\n') ? '\n\n' : '');
            return {text: before + insert + after, replacedPath: oldImage?.[1] || ''};
        }

        function configurePdfCropTarget(session, nextField) {
            if (session.submitting) return;
            if (session.replacement && nextField) return;
            const control = document.getElementById('pdfCropTargetText');
            const select = document.getElementById('pdfCropTargetField');
            if (nextField && ['content', 'answer_markdown'].includes(nextField)) {
                session.selections[session.targetField] = pdfCropTargetSelection(session);
                session.targetField = nextField;
            }
            const value = session.snapshots[session.targetField];
            if (!session.selections[session.targetField]) {
                let anchor = '';
                const receipts = Array.isArray(session.question.document_import_manual_crops)
                    ? session.question.document_import_manual_crops : [];
                const receipt = receipts.find(item => item?.slot_id === session.slotId && item?.target_field === session.targetField
                    && item?.project_card_id === session.cardId);
                if (receipt && window.MathBankSafe.safeImageUrl(receipt.image_path)) {
                    const images = [...value.matchAll(/!\[[^\]\n]*\]\(\s*(\/static\/(?:uploads|test_uploads)\/[^\s)]+)\s*\)/g)]
                        .filter(match => match[1] === receipt.image_path);
                    if (images.length === 1) anchor = images[0][0];
                }
                if (!anchor && session.slotLabel && /^\[插图待补(?:\s*[:：]\s*[^\]\n]{0,80})?\]$/.test(session.slotLabel)) {
                    anchor = session.slotLabel;
                }
                if (!anchor && !session.slotId) {
                    const markers = [...value.matchAll(/\[插图待补(?:\s*[:：]\s*[^\]\n]{0,80})?\]/g)];
                    if (markers.length === 1) anchor = markers[0][0];
                }
                const index = anchor ? value.indexOf(anchor) : -1;
                session.selections[session.targetField] = index >= 0 && value.indexOf(anchor, index + anchor.length) < 0
                    ? {start: index, end: index + anchor.length} : {start: value.length, end: value.length};
            }
            if (select) {
                select.disabled = !!session.replacement;
                select.value = session.targetField;
                select.onchange = () => configurePdfCropTarget(session, select.value);
            }
            if (control) {
                control.disabled = !!session.replacement;
                control.value = value;
                control.dataset.targetField = session.targetField;
                const selection = session.selections[session.targetField];
                control.setSelectionRange(selection.start, selection.end);
            }
            const hint = document.getElementById('pdfCropTargetHint');
            if (hint) hint.textContent = session.replacement
                ? '本次只替换点中的这一处插图。取消或裁剪失败会保留原图；确认后请检查图形及标注是否完整。'
                : '仅替换选中的待补图标记或已有图片；没有选中标记时，在光标处插入，后面的解答保持原位。';
            const preview = document.getElementById('pdfCropReplacementPreview');
            if (preview) {
                preview.hidden = !session.replacement;
                const image = preview.querySelector('img');
                if (session.replacement) image.src = session.replacement.path;
                else image.removeAttribute('src');
            }
            const instructions = document.getElementById('pdfCropTargetInstructions');
            if (instructions) instructions.textContent = session.replacement
                ? `正在替换${session.targetField === 'answer_markdown' ? '答案与解析' : '题干'}中的${session.replacement.attachment ? '附件图' : '插图'}。请在下方原 PDF 页面重新框选，也可从左侧切换原页。`
                : '在下方原文中点击需要插图的位置，再在原页上框选。选中的待补图标记会被原位替换。';
            const label = document.getElementById('pdfCropTargetLabel');
            if (label) label.textContent = session.replacement ? '替换位置（已锁定）' : '截图插入位置';
            const confirm = document.getElementById('pdfCropConfirmBtn');
            if (confirm) confirm.innerHTML = '<i class="fa-solid fa-crop-simple mr-1.5"></i><span>'
                + (session.replacement ? '确认替换此图' : '确认截取配图') + '</span>';
        }

        function pdfCropReplacementIsValid(question, snapshots, replacement) {
            if (!['content', 'answer_markdown'].includes(replacement.field)
                    || !window.MathBankSafe.safeImageUrl(replacement.path)) return false;
            if (replacement.attachment) {
                return replacement.field === 'content' && question.image_paths?.includes(replacement.path)
                    && !window.MathBankImageAssets.collect(snapshots.content).includes(replacement.path)
                    && !window.MathBankImageAssets.collect(snapshots.answer_markdown).includes(replacement.path);
            }
            return window.MathBankImageAssets.spans(snapshots[replacement.field]).some(span =>
                span.start === replacement.start && span.end === replacement.end && span.path === replacement.path);
        }

        function pdfCropReplacementPage(question, path) {
            const pages = new Set();
            (Array.isArray(question.document_import_manual_crops) ? question.document_import_manual_crops : []).forEach(receipt => {
                if (receipt?.image_path === path && Number.isInteger(receipt.page_number)) pages.add(receipt.page_number);
            });
            (Array.isArray(question.pdf_source_figures) ? question.pdf_source_figures : []).forEach(figure => {
                if (figure?.image_path === path && Number.isInteger(figure.page_index)) pages.add(figure.page_index + 1);
            });
            pdfFigureReviewItems(parsedFigureReviewReport).forEach(figure => {
                if (figure.image_path === path && Number.isInteger(figure.page_number)) pages.add(figure.page_number);
            });
            return pages.size === 1 ? [...pages][0] : null;
        }

        function configureParsedPdfImageReplacement(card, question, index, contentText, answerText) {
            if (!question || card.__sourceQuestion !== question || !window.pdfPageImages?.length) return;
            const snapshots = {content: contentText, answer_markdown: answerText};
            ['content', 'answer_markdown'].forEach(field => {
                const preview = card.querySelector(field === 'content' ? '.card-content-preview' : '.card-answer-preview');
                if (!preview) return;
                const spans = window.MathBankImageAssets.spans(snapshots[field]);
                const images = [...preview.querySelectorAll('img')];
                const paths = new Set(images.map(image => window.MathBankSafe.safeImageUrl(image.getAttribute('src'))).filter(Boolean));
                paths.forEach(path => {
                    const rendered = images.filter(image => window.MathBankSafe.safeImageUrl(image.getAttribute('src')) === path);
                    const matches = spans.filter(span => span.path === path);
                    const attachment = field === 'content' && matches.length === 0 && question.image_paths?.includes(path)
                        && !window.MathBankImageAssets.collect(answerText).includes(path);
                    // Mapping by occurrence is safe only when every authored
                    // reference has exactly one rendered counterpart.
                    if (!attachment && rendered.length !== matches.length) return;
                    rendered.forEach((image, occurrence) => {
                        const replacement = {field, path, ...(attachment ? {attachment: true} : matches[occurrence])};
                        image.dataset.pdfCropReplace = 'true';
                        image.setAttribute('role', 'button');
                        image.setAttribute('tabindex', '0');
                        image.setAttribute('aria-label', `重新截图替换${field === 'content' ? '题干' : '答案与解析'}中的此图`);
                        image.title = '点击重新截图替换此图；Cmd/Ctrl 点击查看大图';
                        image.style.cursor = 'crosshair';
                        const replace = event => {
                            if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
                            event.preventDefault();
                            event.stopPropagation();
                            if (parsedQuestionsData[index] !== question || card.__sourceQuestion !== question
                                    || card.querySelector('.card-content-textarea')?.value !== contentText
                                    || card.querySelector('.card-answer-textarea')?.value !== answerText) {
                                showToast('题卡内容已变化，请在最新预览中重新点击插图。', 'info');
                                return;
                            }
                            openPdfCropModalForQuestion(index, {targetField: field, replacement,
                                pageNumber: pdfCropReplacementPage(question, path)});
                        };
                        image.addEventListener('click', replace);
                        image.addEventListener('keydown', event => {
                            if (event.key === 'Enter' || event.key === ' ') replace(event);
                        });
                    });
                });
            });
        }

        function performOrphanedTempCropsCleanup() {
            const tempPaths = [];
            parsedQuestionsData.forEach(q => {
                if (!q.saved && q.image_paths) {
                    q.image_paths.forEach(p => {
                        if (p.includes('/tmp/')) {
                            tempPaths.push(p);
                        }
                    });
                }
            });
            
            if (window.tempCroppedPathsThisSession && window.tempCroppedPathsThisSession.length > 0) {
                window.tempCroppedPathsThisSession.forEach(p => {
                    if (!tempPaths.includes(p)) {
                        tempPaths.push(p);
                    }
                });
            }
            
            if (tempPaths.length === 0) return;
            
            fetch('/api/ai/clear-temp-crops', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Local-Token': localStorage.getItem('local_token') || ''
                },
                body: JSON.stringify({ paths: tempPaths })
            })
            .then(r => r.json())
            .then(res => {
                console.log("[Storage Cleanup] Server cleaned temporary crops:", res);
                window.tempCroppedPathsThisSession = [];
            })
            .catch(err => {
                console.error("[Storage Cleanup] Error:", err);
            });
        }
