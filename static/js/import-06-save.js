        function renderParsedKnowledgePoints(card, question, index) {
            const host = card.querySelector('.card-knowledge-points');
            if (!host) return;
            host.replaceChildren();
            const labels = KnowledgePointState.normalize(question.knowledge_points);
            const warnings = (Array.isArray(question.knowledge_point_warnings) ? question.knowledge_point_warnings : [])
                .filter(item => typeof item === 'string');
            if (!labels.length && !warnings.length) { host.hidden = true; return; }
            host.hidden = false;
            host.append(knowledgePointNode('strong', '知识点分类', 'text-xs text-slate-700'));
            const change = callback => {
                if (parsedQuestionsData[index] !== question || card.__sourceQuestion !== question) return;
                question.knowledge_points = callback(KnowledgePointState.normalize(question.knowledge_points));
                renderParsedKnowledgePoints(card, question, index);
                updateParsedSavedState(index);
                window.MathBankDocumentImportSession?.saveSoon();
            };
            labels.forEach(item => {
                const row = knowledgePointNode('div', '', 'flex flex-wrap items-center gap-2 text-[11px]');
                row.append(knowledgePointNode('span', item.name || item.code));
                const role = document.createElement('select'); role.className = 'glass-select text-[11px]';
                role.setAttribute('aria-label', (item.name || item.code) + '考查作用');
                [['main', '主要考查'], ['auxiliary', '辅助涉及']].forEach(([value, text]) => {
                    const option = knowledgePointNode('option', text); option.value = value; role.append(option);
                });
                role.value = item.role; role.addEventListener('change', () => change(items =>
                    items.map(point => point.code === item.code ? {...point, role: role.value} : point)));
                row.append(role);
                row.append(knowledgePointButton('移除', () => change(items => items.filter(point => point.code !== item.code))));
                if (item.evidence || item.reason) {
                    const details = document.createElement('details'); details.className = 'w-full text-slate-500';
                    details.append(knowledgePointNode('summary', '查看依据'));
                    if (typeof item.evidence === 'string') details.append(knowledgePointNode('p', item.evidence));
                    if (typeof item.reason === 'string') details.append(knowledgePointNode('p', item.reason));
                    row.append(details);
                }
                host.append(row);
            });
            warnings.forEach(message => host.append(knowledgePointNode('p', message, 'text-[11px] text-amber-700')));
        }

        function renderParsedQuestionsList(questions) {
            const options = arguments.length > 1 && arguments[1] ? arguments[1] : {};
            const container = document.getElementById('parsedCardsContainer');
            container.innerHTML = '';
            document.getElementById('parsedCountBadge').textContent = `共 ${questions.length} 题`;

            if (questions.length === 0) {
                const review = pdfStructureReviewState(options.diagnostics || parsedSourceReviewReport, options);
                if (review.incomplete) {
                    const notice = document.createElement('div');
                    notice.className = 'document-project-manual-notice rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-800 whitespace-pre-wrap';
                    notice.textContent = (review.localDraft ? '首次识图稿已保存，部分原文尚需在本地整理。\n' : '拆题尚未完成，识别工作稿已保留。\n') +
                        review.lines.join('\n') + (review.localDraft ? '\n可展开逐页工作稿，校对后重新整理题卡。' : '\n可展开逐页识别工作稿，校对后再选择重新分析。');
                    container.appendChild(notice);
                    if (typeof updateSelectedCount === 'function') updateSelectedCount();
                    return;
                }
                container.innerHTML = '<div class="p-12 text-center text-slate-400 text-xs">AI 未能拆解出任何有效的题目，请检查原文是否包含清晰的题号与题目内容。</div>';
                if (typeof updateSelectedCount === 'function') updateSelectedCount();
                return;
            }

            questions.forEach((q, index) => {
                let qTypeOptionsHtml = '';
                if (window.systemMetadata && window.systemMetadata.question_types) {
                    window.systemMetadata.question_types.forEach(item => {
                        qTypeOptionsHtml += `<option value="${window.MathBankSafe.escapeAttribute(item.value)}" ${q.question_type === item.value ? 'selected' : ''}>${window.MathBankSafe.escapeText(item.label)}</option>`;
                    });
                } else {
                    qTypeOptionsHtml = `
                        <option value="single_choice" ${q.question_type === 'single_choice' ? 'selected' : ''}>单选题</option>
                        <option value="multi_choice" ${q.question_type === 'multi_choice' ? 'selected' : ''}>多选题</option>
                        <option value="fill_in_blank" ${q.question_type === 'fill_in_blank' ? 'selected' : ''}>填空题</option>
                        <option value="detailed_answer" ${q.question_type === 'detailed_answer' ? 'selected' : ''}>解答题</option>
                    `;
                }
                if (q.question_type === '') {
                    qTypeOptionsHtml = '<option value="" selected>-- 请确认题型 --</option>' + qTypeOptionsHtml;
                }

                let difficultyOptionsHtml = '';
                if (window.systemMetadata && window.systemMetadata.difficulties) {
                    window.systemMetadata.difficulties.forEach(item => {
                        difficultyOptionsHtml += `<option value="${window.MathBankSafe.escapeAttribute(item.value)}" ${q.difficulty === item.value ? 'selected' : ''}>${window.MathBankSafe.escapeText(item.label)}</option>`;
                    });
                } else {
                    difficultyOptionsHtml = `
                        <option value="easy_error" ${q.difficulty === 'easy_error' ? 'selected' : ''}>易错题</option>
                        <option value="normal" ${q.difficulty === 'normal' ? 'selected' : ''}>常规题</option>
                        <option value="challenge" ${q.difficulty === 'challenge' ? 'selected' : ''}>挑战题</option>
                        <option value="qiangji" ${q.difficulty === 'qiangji' ? 'selected' : ''}>强基题</option>
                    `;
                }
                if (q.difficulty === null) {
                    difficultyOptionsHtml = '<option value="" selected>-- 请确认难度 --</option>' + difficultyOptionsHtml;
                }

                const card = document.createElement('div');
                card.className = "glass-card rounded-xl p-4 space-y-3 flex flex-col relative";
                card.id = `parsed-card-${index}`;
                card.__sourceQuestion = q;
                
                card.innerHTML = `
                    <!-- Card Top Configs Bar -->
                    <div class="grid grid-cols-2 sm:grid-cols-5 gap-2 border-b pb-3 shrink-0">
                        <div class="flex items-center space-x-2 select-none text-slate-700 text-xs font-bold">
                            <input type="checkbox" data-index="${index}" class="card-select-checkbox h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500 cursor-pointer transition-colors" ${q.saved ? 'disabled' : ((typeof q.document_import_selected === 'boolean' ? q.document_import_selected : q.classification_review?.required !== true) ? 'checked' : '')} onclick="event.stopPropagation()">
                            <span class="h-5 w-5 bg-brand-50 text-brand-600 rounded-full flex items-center justify-center text-[10px] font-bold border border-brand-100">${index + 1}</span>
                            <span>题型与难度</span>
                        </div>
                        <select class="card-qtype glass-select px-2 py-1.5 rounded-lg text-[10px] font-semibold">
                            ${qTypeOptionsHtml}
                        </select>
                        <select class="card-difficulty glass-select px-2 py-1.5 rounded-lg text-[10px] font-semibold">
                            ${difficultyOptionsHtml}
                        </select>
                        <input type="text" class="card-source glass-input px-2.5 py-1.5 rounded-lg text-[10px] font-semibold" placeholder="题目来源">
                        <!-- Success / Saved indicator -->
                        <div class="flex flex-wrap items-center justify-end gap-1.5">
                            <button type="button" onclick="openParsedDuplicateReview(${index})" class="card-duplicate-badge hidden min-h-11 px-3 text-[9px] font-semibold rounded border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"></button>
                            <span class="card-status-badge text-[10px] font-bold px-2 py-0.5 rounded ${q.saved ? 'bg-green-50 text-green-700 border border-green-200' : 'bg-slate-100 text-slate-500'}">${q.saved ? '已导入' : '待导入'}</span>
                        </div>
                    </div>

                    <!-- Curriculum linkage section -->
                    <div class="grid grid-cols-3 gap-2 border-b pb-3 shrink-0">
                        <select class="card-compulsory glass-select px-2 py-1.5 rounded-lg text-[10px] font-semibold">
                            <option value="">所有学段</option>
                        </select>
                        <select class="card-chapter glass-select px-2 py-1.5 rounded-lg text-[10px] font-semibold">
                            <option value="">所有章节</option>
                        </select>
                        <select class="card-knowledge glass-select px-2 py-1.5 rounded-lg text-[10px] font-semibold">
                            <option value="">所有小节</option>
                        </select>
                    </div>

                    <div class="card-knowledge-points rounded-lg border border-slate-200 p-3 space-y-2" aria-label="本题知识点分类"></div>

                    <div class="min-w-0 rounded-xl border border-slate-200 bg-slate-50/60 p-3 space-y-2 text-sm leading-relaxed select-text">
                        <div class="text-xs font-bold text-slate-500">题干</div>
                        <div class="card-content-preview overflow-x-auto border-b border-slate-200/60 pb-2 text-slate-800"></div>
                        <div class="text-xs font-bold text-slate-500">答案与解析</div>
                        <div class="card-answer-preview overflow-x-auto text-slate-700"></div>
                    </div>
                    <details class="parsed-source-editor" ${String(q.content || '').trim() ? '' : 'open'}>
                        <summary class="cursor-pointer text-xs font-bold text-brand-700 py-3 min-h-[44px]">编辑原文（LaTeX / Markdown）</summary>
                        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                            <div class="space-y-1">
                                <div class="flex items-center justify-between gap-2"><label for="parsed-content-${index}" class="text-xs font-bold text-slate-500">题干编辑</label>${window.pdfPageImages?.length ? `<button type="button" onclick="openPdfCropModalForQuestion(${index}, {targetField:'content'})" class="text-[10px] font-semibold text-amber-700">题干截图</button>` : ''}</div>
                                <textarea id="parsed-content-${index}" class="card-content-textarea glass-input w-full h-24 p-2.5 rounded-lg font-mono text-sm resize-y custom-scrollbar"></textarea>
                            </div>
                            <div class="space-y-1">
                                <div class="flex items-center justify-between gap-2"><label for="parsed-answer-${index}" class="text-xs font-bold text-slate-500">答案与解析编辑</label>${window.pdfPageImages?.length ? `<button type="button" onclick="openPdfCropModalForQuestion(${index}, {targetField:'answer_markdown'})" class="text-[10px] font-semibold text-amber-700">答案截图</button>` : ''}</div>
                                <textarea id="parsed-answer-${index}" class="card-answer-textarea glass-input w-full h-24 p-2.5 rounded-lg font-mono text-sm resize-y custom-scrollbar"></textarea>
                            </div>
                        </div>
                    </details>

                    <!-- Card Actions Footer -->
                    <div class="parsed-card-footer border-t border-slate-100 pt-3 shrink-0">
                        <div class="parsed-card-image-badges custom-scrollbar" id="card-images-badges-${index}" aria-label="本题配图文件"></div>
                        <div class="parsed-card-action-buttons">
                            ${window.pdfPageImages && window.pdfPageImages.length > 0 ? `
                                <button onclick="openPdfCropModalForQuestion(${index})" class="glass-btn text-amber-700 font-bold px-3 py-1.5 rounded-lg text-[10px] flex items-center space-x-1 shrink-0 whitespace-nowrap" title="查看 PDF 页面并拖拽框选截图">
                                    <i class="fa-solid fa-scissors"></i>
                                    <span>手动截图</span>
                                </button>
                            ` : ''}
                            <button onclick="generateSingleAnswer(${index})" class="card-solve-btn glass-btn text-indigo-700 font-bold px-3 py-1.5 rounded-lg text-[10px] flex items-center space-x-1 shrink-0" title="对本题单独调用 AI 生成详细解答与解析">
                                <i class="fa-solid fa-wand-magic-sparkles text-indigo-500"></i>
                                <span>${q.answer_markdown ? '重生成解析' : 'AI 生成解析'}</span>
                            </button>
                            <button onclick="saveParsedQuestion(${index})" class="card-save-btn px-4 py-1.5 rounded-lg text-[10px] flex items-center space-x-1 shrink-0 ${q.saved ? 'bg-emerald-50 text-emerald-700 font-bold border border-emerald-300 hover:bg-emerald-100' : 'glass-btn text-brand-700 font-bold'}">
                                <i class="fa-solid ${q.saved ? 'fa-rotate-right' : 'fa-file-arrow-up'}"></i>
                                <span>${q.saved ? '再次导入' : '导入此题'}</span>
                            </button>
                        </div>
                    </div>
                `;

                // Never interpolate AI/import values into attributes or textarea
                // HTML. Property assignment preserves LaTeX verbatim and prevents
                // attribute/textarea breakout payloads.
                card.querySelector('.card-source').value = window.MathBankSafe.sanitizePlainText(q.source || '');
                card.querySelector('.card-content-textarea').value = String(q.content || '');
                card.querySelector('.card-answer-textarea').value = String(q.answer_markdown || '');

                container.appendChild(card);
                renderParsedSourceReview(card, q, index);
                window.MathBankDocumentImportSession?.renderCandidate?.(card, q, index);
                setupCardCategoryLinkage(card, q);
                renderParsedKnowledgePoints(card, q, index);
                updateParsedClassificationReview(index);
                card.addEventListener('focusin', () => updateParsedClassificationReview(index));

                // Populate image badges
                const badgesContainer = document.getElementById(`card-images-badges-${index}`);
                const mappedImgs = Array.isArray(q.image_paths)
                    ? q.image_paths.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)
                    : [];
                q.image_paths = Array.from(new Set(mappedImgs));
                q.image_paths.forEach(path => appendSafeImageBadge(badgesContainer, path));

                // Set up checkbox listener
                const selectCb = card.querySelector('.card-select-checkbox');
                selectCb.addEventListener('change', () => {
                    if (typeof updateSelectedCount === 'function') updateSelectedCount();
                });

                // Set up preview
                const textInput = card.querySelector('.card-content-textarea');
                const ansInput = card.querySelector('.card-answer-textarea');
                if (!window.pdfCropLastTargets) window.pdfCropLastTargets = new WeakMap();
                [[textInput, 'content'], [ansInput, 'answer_markdown']].forEach(([input, field]) => {
                    const rememberPosition = () => window.pdfCropLastTargets.set(q, {field, value: input.value,
                        start: input.selectionStart, end: input.selectionEnd});
                    for (const eventName of ['focus', 'click', 'select', 'keyup', 'input']) input.addEventListener(eventName, rememberPosition);
                });
                
                const triggerPreview = () => {
                    renderParsedCardPreview(card, textInput.value, ansInput.value);
                };
                const debouncedPreview = debounce(triggerPreview, 200);

                textInput.addEventListener('input', () => {
                    updateParsedSavedState(index);
                    invalidateParsedSourceReview(index);
                    invalidateParsedDuplicateCheck(index);
                    debouncedPreview();
                });
                ansInput.addEventListener('input', () => {
                    updateParsedSavedState(index);
                    invalidateParsedSourceReview(index);
                    invalidateParsedDuplicateCheck(index);
                    debouncedPreview();
                });
                const typeInput = card.querySelector('.card-qtype');
                if (typeInput) {
                    typeInput.addEventListener('change', () => invalidateParsedDuplicateCheck(index));
                }

                triggerPreview();
                card.addEventListener('change', () => updateParsedSavedState(index));
            });

            if (typeof updateSelectedCount === 'function') updateSelectedCount();
            if (options.saveDraft !== false) window.MathBankDocumentImportSession?.saveSoon();
        }

        function setupCardCategoryLinkage(card, q) {
            const compSelect = card.querySelector('.card-compulsory');
            const chapSelect = card.querySelector('.card-chapter');
            const knowSelect = card.querySelector('.card-knowledge');
            const preserveOutsideOption = (select, value) => {
                const opt = document.createElement('option');
                opt.value = value;
                opt.textContent = `${value}（不在当前目录）`;
                select.appendChild(opt);
            };
            const updateCompulsories = (selected = '', preserve = false) => {
                const tree = parsedClassificationCatalog();
                compSelect.innerHTML = '<option value="">-- 选择学段 --</option>';
                Object.keys(tree).forEach(c => {
                    const opt = document.createElement('option');
                    opt.value = c;
                    opt.textContent = c;
                    compSelect.appendChild(opt);
                });
                const valid = Object.prototype.hasOwnProperty.call(tree, selected);
                if (preserve && selected && !valid) preserveOutsideOption(compSelect, selected);
                compSelect.value = valid || preserve ? selected : '';
            };

            const updateChapters = (selected = '', preserve = false) => {
                const comp = compSelect.value;
                chapSelect.innerHTML = '<option value="">-- 选择章节 --</option>';
                knowSelect.innerHTML = '<option value="">-- 先选择章节 --</option>';
                knowSelect.disabled = true;
                const chapters = parsedClassificationCatalog()[comp];
                chapSelect.disabled = !chapters;
                if (chapters) {
                    Object.keys(chapters).forEach(ch => {
                        const opt = document.createElement('option');
                        opt.value = ch;
                        opt.textContent = ch;
                        chapSelect.appendChild(opt);
                    });
                }
                const valid = chapters && Object.prototype.hasOwnProperty.call(chapters, selected);
                if (preserve && selected && !valid) preserveOutsideOption(chapSelect, selected);
                chapSelect.value = valid || preserve ? selected : '';
            };

            const updateKnowledge = (selected = '', preserve = false) => {
                const comp = compSelect.value;
                const chap = chapSelect.value;
                knowSelect.innerHTML = '<option value="">-- 选择小节 (默认整章) --</option>';
                const knowledges = parsedClassificationCatalog()[comp]?.[chap];
                knowSelect.disabled = !Array.isArray(knowledges);
                if (Array.isArray(knowledges)) {
                    knowledges.forEach(k => {
                        const opt = document.createElement('option');
                        opt.value = k;
                        opt.textContent = k;
                        knowSelect.appendChild(opt);
                    });
                }
                const valid = Array.isArray(knowledges) && knowledges.includes(selected);
                if (preserve && selected && !valid) preserveOutsideOption(knowSelect, selected);
                knowSelect.value = valid || preserve ? selected : '';
            };

            const selectionChanged = () => {
                Object.assign(q, parsedClassificationValues(card, q));
                const index = parsedQuestionsData.indexOf(q);
                if (q.classification_review && index >= 0) {
                    q.classification_review.required = true;
                    if (!confirmParsedClassificationReview(index)) updateParsedClassificationReview(index);
                }
            };
            compSelect.addEventListener('change', () => {
                updateChapters();
                updateKnowledge();
                selectionChanged();
            });
            chapSelect.addEventListener('change', () => {
                updateKnowledge();
                selectionChanged();
            });
            knowSelect.addEventListener('change', selectionChanged);
            updateCompulsories(q.category_compulsory || '');
            updateChapters(q.category_chapter || '');
            updateKnowledge(q.category_knowledge || '');
            if (q.classification_review) {
                card.__classificationOptionsSignature = parsedClassificationCatalogSignature();
                // Refresh options without binding another set of listeners or
                // turning retained, now out-of-directory values into defaults.
                card.__refreshClassificationOptions = () => {
                    const values = card.__classificationOptionsSignature
                        ? parsedClassificationValues(card, q) : parsedClassificationValues(null, q);
                    updateCompulsories(values.category_compulsory, true);
                    updateChapters(values.category_chapter, true);
                    updateKnowledge(values.category_knowledge, true);
                    card.__classificationOptionsSignature = parsedClassificationCatalogSignature();
                };
            }
        }

        function renderParsedCardPreview(card, contentText, answerText) {
            const contentPrev = card.querySelector('.card-content-preview');
            const answerPrev = card.querySelector('.card-answer-preview');
            
            // Extract card index to find its image_paths dynamically
            const indexStr = card.id ? card.id.replace('parsed-card-', '') : '';
            const index = indexStr ? parseInt(indexStr) : null;
            const q = (index !== null && !isNaN(index)) ? parsedQuestionsData[index] : null;
            
            // For content
            if (!contentText.trim()) {
                contentPrev.innerHTML = '<span class="text-slate-400 italic text-[10px]">暂无题干，请展开下方原文补充。</span>';
            } else {
                try {
                    let processedContent = contentText;
                    if (typeof window.cleanChoiceStemParentheses === 'function') {
                        processedContent = window.cleanChoiceStemParentheses(processedContent);
                    }
                    let html = parseMarkdownWithMath(processedContent, q?.image_layouts || {});
                    
                    // Lifecycle registration also contains answer/commentary images.
                    if (q && q.image_paths && q.image_paths.length > 0) {
                        const answerImagePaths = new Set(window.collectAnswerImagePaths(answerText));
                        let hasUnrenderedImage = false;
                        let imgHtml = '<div class="flex flex-wrap gap-2 mt-3 pt-2.5 border-t border-dashed border-slate-200/60">';
                        const promptImages = window.MathBankImageAssets.withoutReviewOnly(
                            q.image_paths, contentText, answerText, q.review
                        );
                        const privateReferences = new Set([q.tikz_reference_image_path,
                            ...(Array.isArray(q.content_tikz_assets) ? q.content_tikz_assets : []).map(asset => asset.reference_image_path),
                            ...(Array.isArray(q.answer_tikz_assets) ? q.answer_tikz_assets : []).map(asset => asset.reference_image_path)
                        ].map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean));
                        promptImages.forEach(p => {
                            const safePath = window.MathBankSafe.safeImageUrl(p);
                            if (safePath && !privateReferences.has(safePath) && !answerImagePaths.has(safePath) && !html.includes(safePath)) {
                                hasUnrenderedImage = true;
                                imgHtml += `
                                    <div class="relative group border border-slate-200 rounded-lg overflow-hidden bg-white max-w-[120px] aspect-[4/3] flex items-center justify-center shadow-sm hover:shadow-sm transition-all duration-300">
                                        <img src="${window.MathBankSafe.escapeAttribute(safePath)}" class="max-h-full max-w-full object-contain cursor-zoom-in hover:scale-105 transition-transform duration-300" data-safe-image-open="true" title="点击在新标签页中查看大图">
                                    </div>`;
                            }
                        });
                        imgHtml += '</div>';
                        if (hasUnrenderedImage) {
                            html += imgHtml;
                        }
                    }
                    
                    contentPrev.innerHTML = window.MathBankSafe.sanitizeRichHtml(html);
                    contentPrev.parentElement.classList.toggle(
                        'card-image-options-preview', !!contentPrev.querySelector('.choices-has-images')
                    );
                    renderMathInElement(contentPrev, {
                        delimiters: [
                            {left: '$$', right: '$$', display: true},
                            {left: '$', right: '$', display: false},
                            {left: '\\(', right: '\\)', display: false},
                            {left: '\\[', right: '\\]', display: true}
                        ],
                        throwOnError: false
                    });
                    if (typeof window.adaptChoicesGridLayout === 'function') {
                        window.adaptChoicesGridLayout(contentPrev);
                    }
                } catch(e) {
                    contentPrev.textContent = contentText;
                }
            }

            // For answer
            if (!answerText.trim()) {
                answerPrev.innerHTML = '<span class="text-slate-400 italic text-[10px]">暂无答案与解析</span>';
            } else {
                try {
                    answerPrev.innerHTML = parseMarkdownWithMath(answerText, q?.image_layouts || {});
                    renderMathInElement(answerPrev, {
                        delimiters: [
                            {left: '$$', right: '$$', display: true},
                            {left: '$', right: '$', display: false},
                            {left: '\\(', right: '\\)', display: false},
                            {left: '\\[', right: '\\]', display: true}
                        ],
                        throwOnError: false
                    });
                } catch(e) {
                    answerPrev.textContent = answerText;
                }
            }
            configureParsedPdfImageReplacement(card, q, index, contentText, answerText);
        }

        function validateParsedQuestionBeforeImport(index, options = {}) {
            const card = document.getElementById(`parsed-card-${index}`);
            const q = parsedQuestionsData[index];
            if (!card || !q) {
                options.onInvalid?.('题卡已不存在或尚未加载，请刷新题卡后重试。');
                return false;
            }
            const content = card.querySelector('.card-content-textarea')?.value.trim() || '';
            const questionType = card.querySelector('.card-qtype')?.value || '';
            const compulsory = card.querySelector('.card-compulsory')?.value || '';
            const chapter = card.querySelector('.card-chapter')?.value || '';
            // Refresh stale evidence labels without turning them into a save
            // gate. Content/category and duplicate checks remain in force.
            parsedQuestionNeedsSourceReview(index, q);
            updateParsedSourceReviewState(index);
            let message = '';
            let target = null;
            if (!content) {
                message = `第 ${index + 1} 题的题干内容不能为空！`;
                target = card.querySelector('.card-content-textarea');
            } else if (!questionType) {
                message = `请确认第 ${index + 1} 题的题型！`;
                target = card.querySelector('.card-qtype');
            } else if (q.difficulty === null && !card.querySelector('.card-difficulty')?.value) {
                message = `请选择第 ${index + 1} 题的难度，当前识图稿尚未分类！`;
                target = card.querySelector('.card-difficulty');
            } else if (parsedQuestionNeedsClassificationReview(index, q)) {
                updateParsedClassificationReview(index);
                const problem = parsedClassificationProblem(parsedClassificationValues(card, q));
                message = problem === 'catalog_pending' ? '教材目录尚未加载，请稍后再导入。'
                    : problem === 'compulsory' ? `请选择第 ${index + 1} 题在当前教材中的学段！`
                    : problem === 'chapter' ? `请选择第 ${index + 1} 题在当前教材中的所属章节！`
                    : problem === 'knowledge' ? `请重新选择第 ${index + 1} 题的小节，或按整章保留！`
                    : `请确认第 ${index + 1} 题的分类，可选择小节或按整章保留。`;
                target = problem === 'compulsory' ? card.querySelector('.card-compulsory')
                    : problem === 'chapter' ? card.querySelector('.card-chapter')
                    : problem === 'knowledge' ? card.querySelector('.card-knowledge')
                    : card.querySelector('.card-classification-confirm');
            } else if (!compulsory || !chapter) {
                message = `请选择第 ${index + 1} 题的学段与所属章节！`;
                target = !compulsory
                    ? card.querySelector('.card-compulsory')
                    : card.querySelector('.card-chapter');
            }
            if (!message) return true;
            options.onInvalid?.(message);
            if (options.notify !== false) showToast(message, 'warning');
            if (options.focus !== false && target) {
                const sourceEditor = target.closest?.('.parsed-source-editor');
                if (sourceEditor) sourceEditor.open = true;
                target.scrollIntoView({ behavior: 'smooth', block: 'center' });
                target.focus();
            }
            return false;
        }

        function applyParsedAssetPathMap(rawMapping, generation, index, question) {
            if (!isParsedQuestionSaveContextCurrent(generation, index, question)
                    || !window.MathBankImageAssets) return;
            const mapping = window.MathBankImageAssets.normalizeMap(rawMapping);
            if (!Object.keys(mapping).length) return;
            const card = document.getElementById(`parsed-card-${index}`);
            if (!card) return;
            const content = card.querySelector('.card-content-textarea');
            const answer = card.querySelector('.card-answer-textarea');
            const mapped = window.MathBankImageAssets.mapRecord({
                ...question,
                content: content ? content.value : question.content,
                answer_markdown: answer ? answer.value : question.answer_markdown
            }, mapping);
            Object.assign(question, mapped);
            window.MathBankImageAssets.mapInput(content, mapping);
            window.MathBankImageAssets.mapInput(answer, mapping);
            const badges = document.getElementById(`card-images-badges-${index}`);
            if (badges) {
                badges.innerHTML = '';
                (question.image_paths || []).forEach(path => appendSafeImageBadge(badges, path));
            }
            if (typeof renderParsedCardPreview === 'function') {
                renderParsedCardPreview(card, mapped.content, mapped.answer_markdown);
            }
        }

        function captureParsedQuestionSaveSnapshot(index, q, card) {
            const field = name => String(card.querySelector(`.card-${name}`)?.value || '');
            const contentAssets = safePersistedTikzAssets(q.content_tikz_assets);
            const answerAssets = safePersistedTikzAssets(q.answer_tikz_assets);
            const duplicateItem = buildParsedQuestionDuplicateItem(index, parsedQuestionsGeneration);
            return {
                content: field('content-textarea').trim(), answer_markdown: field('answer-textarea').trim(),
                review: String(q.review || ''),
                question_type: field('qtype'), difficulty: field('difficulty'), source: field('source').trim(),
                category_compulsory: field('compulsory'), category_chapter: field('chapter'),
                category_knowledge: field('knowledge'),
                knowledge_points: KnowledgePointState.normalize(q.knowledge_points),
                sub_knowledge: typeof window.normalizeSubKnowledge === 'function' ? window.normalizeSubKnowledge(q.sub_knowledge) : [],
                image_paths: duplicateItem ? duplicateItem.image_paths : safeDuplicateImagePaths(q.image_paths),
                image_layouts: window.ImageLayoutTools?.normalize(q.image_layouts || {}) || {},
                figure_align: q.figure_align || 'right', figure_size: q.figure_size || 'auto',
                figure_align_custom: q.figure_align_custom === true,
                content_tikz_assets: contentAssets, answer_tikz_assets: answerAssets,
                tikz_code: String(contentAssets[0] ? (contentAssets[0].tikz_code || '') : (q.tikz_code || '')),
                tikz_reference_image_path: String(contentAssets[0]
                    ? (contentAssets[0].reference_image_path || '') : (q.tikz_reference_image_path || ''))
            };
        }


        function updateParsedSavedState(index) {
            const q = parsedQuestionsData[index];
            const card = document.getElementById(`parsed-card-${index}`);
            if (!q || !card || !q.savedSnapshot) return;
            const current = captureParsedQuestionSaveSnapshot(index, q, card);
            q.saved = JSON.stringify(current) === JSON.stringify(q.savedSnapshot);
            q.modifiedAfterSave = !q.saved;
            Object.assign(q, current);
            const badge = card.querySelector('.card-status-badge');
            if (badge) {
                badge.textContent = q.saved ? '已导入' : '仍有修改待导入';
                badge.className = 'card-status-badge text-[10px] font-bold px-2 py-0.5 rounded border ' +
                    (q.saved ? 'text-emerald-700 border-emerald-200' : 'text-amber-700 border-amber-200');
            }
            const checkbox = card.querySelector('.card-select-checkbox');
            if (checkbox) {
                const wasDisabled = checkbox.disabled;
                checkbox.disabled = q.saved;
                if (q.saved) checkbox.checked = false;
                else if (wasDisabled) checkbox.checked = true;
                checkbox.classList.toggle('opacity-50', q.saved);
            }
            const save = card.querySelector('.card-save-btn');
            if (save && !parsedQuestionSaveInFlight.has(q)) {
                save.innerHTML = q.saved ? '<i class="fa-solid fa-rotate-right"></i> <span>再次导入</span>' : '<i class="fa-solid fa-file-arrow-up"></i> <span>导入此题</span>';
            }
            refreshDocumentResultRetention();
            window.MathBankDocumentImportSession?.saveSoon();
            updateSelectedCount();
        }

        function saveParsedQuestion(index) {
            if (window.MathBankDocumentImportSession?.pdfReviewInProgress?.()) {
                showToast('题卡正在核验，可先校对，核验结束后入库。', 'info');
                return Promise.resolve(false);
            }
            const q = parsedQuestionsData[index];
            if (!q) return Promise.resolve(true);
            const options = arguments.length > 1 && arguments[1] ? arguments[1] : {};
            if (parsedBatchSaveInFlight && options.fromBatch !== true) {
                showToast('批量入库正在进行，请等待完成后再单独导入。', 'info');
                return Promise.resolve(false);
            }
            const existingSave = parsedQuestionSaveInFlight.get(q);
            if (existingSave) return existingSave;

            const saveGeneration = parsedQuestionsGeneration;
            const curriculumVersion = window.activeCurriculumVersion || '';
            const card = document.getElementById(`parsed-card-${index}`);
            if (!card) return Promise.reject(new Error('Card element not found'));
            const saveBtn = card.querySelector('.card-save-btn');
            const captureSaveSnapshot = () => captureParsedQuestionSaveSnapshot(index, q, card);

            const restoreButton = () => {
                if (!isParsedQuestionSaveContextCurrent(saveGeneration, index, q) || !saveBtn) return;
                saveBtn.disabled = Boolean(parsedBatchSaveInFlight);
                saveBtn.innerHTML = q.saved
                    ? '<i class="fa-solid fa-rotate-right"></i> <span>再次导入</span>'
                    : '<i class="fa-solid fa-file-arrow-up"></i> <span>导入此题</span>';
            };

            const saveOperation = (async () => {
                if (!validateParsedQuestionBeforeImport(index)) return false;
                let duplicateOverride = options.duplicateOverride || '';
                let duplicateSnapshotHash = options.duplicateSnapshotHash || '';
                let expectedLocalSnapshot = options.localSnapshot || '';

                if (!options.duplicateDecisionResolved && typeof precheckParsedQuestionDuplicates === 'function') {
                    if (saveBtn) {
                        saveBtn.disabled = true;
                        saveBtn.innerHTML = '<i class="fa-solid fa-spinner animate-spin"></i> <span>查重中...</span>';
                    }
                    const outcome = await precheckParsedQuestionDuplicates({
                        indices: [index],
                        showSummary: false,
                        notifyFailure: true
                    });
                    if (!isParsedQuestionSaveContextCurrent(saveGeneration, index, q)) return false;
                    if (outcome.stale) {
                        showToast(`第 ${index + 1} 题在查重期间已修改，请再次点击导入。`, 'info');
                        return false;
                    }
                    if (outcome.invalid) return false;
                    if (outcome.ok) {
                        const result = outcome.results.get(index);
                        expectedLocalSnapshot = parsedDuplicateSnapshots.get(index) || '';
                        duplicateSnapshotHash = String(result && result.snapshot_hash || '');
                        if (duplicateResultHasSignal(result)) {
                            const action = await openParsedDuplicateReviewModal(
                                parsedDuplicateReviewEntries([index], outcome.results),
                                'single'
                            );
                            if (action !== 'independent') {
                                focusFirstParsedDuplicate([index]);
                                return false;
                            }
                            duplicateOverride = 'independent';
                        }
                    }
                    // A failed check is explicitly allowed to continue without a
                    // fabricated snapshot or an implicit duplicate override.
                }

                if (!isParsedQuestionSaveContextCurrent(saveGeneration, index, q)) return false;
                if (!validateParsedQuestionBeforeImport(index)) return false;
                if (expectedLocalSnapshot) {
                    const currentItem = buildParsedQuestionDuplicateItem(index, saveGeneration);
                    if (!currentItem || serializeQuestionDuplicateItem(currentItem) !== expectedLocalSnapshot) {
                        showToast(`第 ${index + 1} 题的内容已变化，本次未保存，请重新导入。`, 'info');
                        return false;
                    }
                }

                const content = card.querySelector('.card-content-textarea').value.trim();
                const answer_markdown = card.querySelector('.card-answer-textarea').value.trim();
                const question_type = card.querySelector('.card-qtype').value;
                const difficulty = card.querySelector('.card-difficulty').value;
                const source = card.querySelector('.card-source').value.trim();
                const category_compulsory = card.querySelector('.card-compulsory').value;
                const category_chapter = card.querySelector('.card-chapter').value;
                const category_knowledge = card.querySelector('.card-knowledge').value;

                if (!content) {
                    showToast(`第 ${index + 1} 题的题干内容不能为空！`, 'warning');
                    throw new Error('Content empty');
                }
                if (!category_compulsory || !category_chapter) {
                    showToast(`请选择第 ${index + 1} 题的学段与所属章节！`, 'warning');
                    const compSelect = card.querySelector('.card-compulsory');
                    const chapSelect = card.querySelector('.card-chapter');
                    const targetSelect = !category_compulsory ? compSelect : chapSelect;
                    if (targetSelect) {
                        targetSelect.scrollIntoView({ behavior: 'smooth', block: 'center' });
                        targetSelect.classList.remove('border-slate-200');
                        targetSelect.classList.add('ring-2', 'ring-red-400', 'border-red-400');
                        setTimeout(() => {
                            targetSelect.classList.remove('ring-2', 'ring-red-400', 'border-red-400');
                            targetSelect.classList.add('border-slate-200');
                        }, 2500);
                        targetSelect.focus();
                    }
                    throw new Error('Curriculum empty');
                }

                if (saveBtn) {
                    saveBtn.disabled = true;
                    saveBtn.innerHTML = '<i class="fa-solid fa-spinner animate-spin"></i> <span>保存中...</span>';
                }
                const formData = new FormData();
                formData.append('content', content);
                formData.append('question_type', question_type);
                formData.append('category_compulsory', category_compulsory);
                formData.append('category_chapter', category_chapter);
                formData.append('category_knowledge', category_knowledge);
                if (curriculumVersion) formData.append('expected_version_code', curriculumVersion);
                formData.append('difficulty', difficulty);
                formData.append('source', source);
                formData.append('answer_markdown', answer_markdown);
                formData.append('image_layouts', JSON.stringify(window.ImageLayoutTools?.normalize(q.image_layouts || {}) || {}));
                formData.append('figure_align', q.figure_align || 'right');
                formData.append('figure_size', q.figure_size || 'auto');
                formData.append('figure_align_custom', String(q.figure_align_custom === true));
                formData.append('review', String(q.review || ''));
                formData.append('knowledge_points', JSON.stringify(KnowledgePointState.normalize(q.knowledge_points)));
                const parsedContentTikzAssets = safePersistedTikzAssets(q.content_tikz_assets);
                const parsedAnswerTikzAssets = safePersistedTikzAssets(q.answer_tikz_assets);
                const firstContentTikzAsset = parsedContentTikzAssets[0] || null;
                if (parsedContentTikzAssets.length > 0) {
                    formData.append('content_tikz_assets', JSON.stringify(parsedContentTikzAssets));
                }
                formData.append('answer_tikz_assets', JSON.stringify(parsedAnswerTikzAssets));
                formData.append('tikz_code', firstContentTikzAsset
                    ? String(firstContentTikzAsset.tikz_code || '')
                    : String(q.tikz_code || ''));
                formData.append('tikz_reference_image_path', firstContentTikzAsset
                    ? String(firstContentTikzAsset.reference_image_path || '')
                    : String(q.tikz_reference_image_path || ''));
                const currentDuplicatePayload = buildParsedQuestionDuplicateItem(index, saveGeneration);
                const safeImagePaths = currentDuplicatePayload
                    ? currentDuplicatePayload.image_paths
                    : safeDuplicateImagePaths(q.image_paths);
                formData.append('image_paths', JSON.stringify(safeImagePaths));
                if (duplicateSnapshotHash) {
                    formData.append('duplicate_snapshot_hash', duplicateSnapshotHash);
                }
                if (duplicateOverride === 'independent') {
                    formData.append('duplicate_override', 'independent');
                }
                const submittedSnapshot = captureSaveSnapshot();
                // The durable project draft and the create payload must hash
                // the same normalized relation array.
                q.knowledge_points = JSON.parse(JSON.stringify(submittedSnapshot.knowledge_points));
                const projectImport = window.MathBankDocumentImportSession?.isProject?.()
                    ? await window.MathBankDocumentImportSession.prepareQuestionImport(q, index) : null;
                if (!isParsedQuestionSaveContextCurrent(saveGeneration, index, q)) return false;
                if (JSON.stringify(captureSaveSnapshot()) !== JSON.stringify(submittedSnapshot)) {
                    showToast(`第 ${index + 1} 题在工程保存期间已修改，请重新点击导入。`, 'info');
                    return false;
                }
                if (projectImport) {
                    formData.append('import_project_id', projectImport.project_id);
                    formData.append('import_card_id', projectImport.card_id);
                    formData.append('import_draft_revision', String(projectImport.draft_revision));
                }

                const response = await fetch('/api/questions', {
                    method: 'POST',
                    body: formData
                });
                let data;
                try {
                    data = await response.json();
                } catch (error) {
                    throw new Error(`服务器返回错误 HTTP ${response.status || ''}`.trim());
                }
                if (response.ok === false) {
                    if (response.status === 409 && data && data.code === 'duplicate_review_required' &&
                        Array.isArray(data.candidates) && data.candidates.length > 0) {
                        applySaveTimeDuplicateConflict(index, data);
                        focusFirstParsedDuplicate([index]);
                    }
                    throw new Error(data.detail || data.message || `HTTP ${response.status}`);
                }
                if (data.status !== 'success') {
                    throw new Error(data.message || data.detail || '保存失败');
                }

                // The request may finish after a new paper has replaced this
                // index. The backend save remains valid, but stale callbacks
                // must never mutate the new import session or its card.
                if (!isParsedQuestionSaveContextCurrent(saveGeneration, index, q)) return true;
                if (typeof applyParsedAssetPathMap === 'function') {
                    applyParsedAssetPathMap(data.asset_path_map, saveGeneration, index, q);
                }
                const confirmedSnapshot = window.MathBankImageAssets
                    ? window.MathBankImageAssets.mapRecord(submittedSnapshot,
                        window.MathBankImageAssets.normalizeMap(data.asset_path_map))
                    : submittedSnapshot;
                const currentSnapshot = captureSaveSnapshot();
                if (projectImport && data.question?.id) q.saved_id = data.question.id;
                q.savedSnapshot = JSON.parse(JSON.stringify(confirmedSnapshot));
                q.saved = JSON.stringify(currentSnapshot) === JSON.stringify(confirmedSnapshot);
                q.modifiedAfterSave = !q.saved;
                Object.assign(q, currentSnapshot);
                // The request owns private reference assets, while this array
                // also feeds the import card's visible thumbnail fallback.
                const privateReferences = new Set([
                    ...currentSnapshot.content_tikz_assets.map(asset => asset.reference_image_path),
                    ...currentSnapshot.answer_tikz_assets.map(asset => asset.reference_image_path),
                    currentSnapshot.tikz_reference_image_path
                ].map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean));
                q.image_paths = q.image_paths.filter(path => !privateReferences.has(path));
                if (typeof refreshDocumentResultRetention === 'function') refreshDocumentResultRetention();
                q.duplicateIndexWarning = String(data.warning || '');
                const statusBadge = card.querySelector('.card-status-badge');
                statusBadge.textContent = q.saved ? '已导入' : '仍有修改待导入';
                statusBadge.className = 'card-status-badge text-[10px] font-bold px-2 py-0.5 rounded border ' +
                    (q.saved ? 'bg-green-50 text-green-700 border-green-200 animate-pulse' : 'bg-amber-50 text-amber-700 border-amber-200');
                saveBtn.className = q.saved
                    ? 'card-save-btn px-4 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 font-bold text-[10px] border border-emerald-300 hover:bg-emerald-100 transition-colors'
                    : 'card-save-btn glass-btn text-brand-700 font-bold px-4 py-1.5 rounded-lg text-[10px]';
                saveBtn.innerHTML = q.saved ? '<i class="fa-solid fa-rotate-right"></i> <span>再次导入</span>'
                    : '<i class="fa-solid fa-file-arrow-up"></i> <span>导入此题</span>';
                saveBtn.disabled = false;
                const cb = card.querySelector('.card-select-checkbox');
                if (cb) {
                    cb.disabled = q.saved;
                    cb.checked = !q.saved;
                    if (q.saved) cb.classList.add('opacity-50');
                    else cb.classList.remove('opacity-50');
                }
                if (typeof updateSelectedCount === 'function') updateSelectedCount();
                if (options.suppressToast !== true) {
                    if (data.warning) {
                        showToast(String(data.warning), 'warning');
                    } else {
                        showToast(q.saved ? `第 ${index + 1} 题导入成功！`
                            : `第 ${index + 1} 题已导入；保存期间的新修改仍待导入。`, q.saved ? 'success' : 'info');
                    }
                }
                if (options.suppressRefresh !== true) {
                    loadCategories();
                    loadQuestions();
                }
                window.MathBankDocumentImportSession?.saveSoon();
                return true;
            })().catch(err => {
                if (isParsedQuestionSaveContextCurrent(saveGeneration, index, q)) {
                    if (!options.suppressToast && err.message !== 'Content empty' && err.message !== 'Curriculum empty') {
                        showToast(`第 ${index + 1} 题保存出错: ${err.message}`, 'error');
                    }
                }
                throw err;
            }).finally(restoreButton);

            const trackedSave = saveOperation.finally(() => {
                if (parsedQuestionSaveInFlight.get(q) === trackedSave) {
                    parsedQuestionSaveInFlight.delete(q);
                }
            });
            parsedQuestionSaveInFlight.set(q, trackedSave);
            return trackedSave;
        }

        function confirmClearAllParsed() {
            if (blockImportResetWhileSaving()) {
                return;
            }
            if (confirm('确定要清空输入的试卷源码及拆解出的所有草稿题目吗？\n清空后，当前列表中的草稿题目及文件映射将恢复初始状态。')) {
                if (typeof performOrphanedTempCropsCleanup === 'function') {
                    performOrphanedTempCropsCleanup();
                }
                clearAllImportInputs();
                resetImportState(true);
                showToast('已成功清空所有录入数据与拆解草稿！', 'info');
            }
        }

        function clearAllParsedSources() {
            const inputs = document.querySelectorAll('#parsedCardsContainer .card-source');
            if (inputs.length === 0) {
                showToast('当前拆解列表为空！', 'warning');
                return;
            }
            inputs.forEach(input => {
                input.value = '';
                input.dispatchEvent(new Event('change', { bubbles: true }));
            });
            window.MathBankDocumentImportSession?.saveSoon();
            showToast('已成功一键清空所有拆解题目的试卷标题来源！', 'success');
        }

        function getCheckedUnsavedIndices() {
            const indices = [];
            const checkboxes = document.querySelectorAll('.card-select-checkbox');
            checkboxes.forEach(cb => {
                const idx = parseInt(cb.getAttribute('data-index'), 10);
                const q = parsedQuestionsData[idx];
                if (q && !q.saved && cb.checked) {
                    indices.push(idx);
                }
            });
            return indices;
        }

        function updateSelectedCount() {
            const checkboxes = document.querySelectorAll('.card-select-checkbox');
            let unsavedCount = 0;
            let checkedCount = 0;
            
            checkboxes.forEach(cb => {
                const idx = parseInt(cb.getAttribute('data-index'), 10);
                const q = parsedQuestionsData[idx];
                if (q && !q.saved) {
                    unsavedCount++;
                    if (cb.checked) {
                        checkedCount++;
                    }
                }
            });
            
            const badge = document.getElementById('selectedCountBadge');
            if (badge) {
                badge.textContent = `已选 ${checkedCount} / ${unsavedCount} 题`;
            }
            
            const selectAllCb = document.getElementById('selectAllCheckbox');
            if (selectAllCb) {
                if (unsavedCount === 0) {
                    selectAllCb.checked = false;
                    selectAllCb.indeterminate = false;
                    selectAllCb.disabled = true;
                } else {
                    selectAllCb.disabled = false;
                    if (checkedCount === unsavedCount) {
                        selectAllCb.checked = true;
                        selectAllCb.indeterminate = false;
                    } else if (checkedCount === 0) {
                        selectAllCb.checked = false;
                        selectAllCb.indeterminate = false;
                    } else {
                        selectAllCb.checked = false;
                        selectAllCb.indeterminate = true;
                    }
                }
            }
            
            const btnText = document.getElementById('saveAllParsedBtnText');
            if (btnText) {
                btnText.textContent = checkedCount > 0 ? `导入选中 (${checkedCount})` : `导入选中题目`;
            }

            const saveAllBtn = document.getElementById('saveAllParsedBtn');
            if (saveAllBtn) {
                if (checkedCount === 0 || parsedBatchSaveInFlight) {
                    saveAllBtn.disabled = true;
                    saveAllBtn.className = "flex items-center space-x-1.5 px-4 py-2 rounded-xl bg-slate-100 text-slate-400 font-bold text-xs border border-slate-200 shadow-sm cursor-not-allowed transition-all";
                } else {
                    saveAllBtn.disabled = false;
                    saveAllBtn.className = "flex items-center space-x-1.5 px-4 py-2 rounded-xl bg-brand-600/80 hover:bg-brand-600 text-white font-bold text-xs backdrop-blur-sm border border-brand-500/20 shadow-sm transition-all active:scale-95 cursor-pointer";
                }
            }
            renderParsedImportOutcomes();
        }

        function renderParsedImportOutcomes() {
            const container = document.getElementById('parsedCardsContainer');
            if (!container) return;
            const entries = parsedQuestionsData.map((question, index) => ({index, outcome: question.import_outcome}))
                .filter(entry => ['success', 'failed', 'skipped'].includes(entry.outcome?.status));
            let report = document.getElementById('parsedBatchImportReport');
            if (!entries.length) { if (report) report.remove(); return; }
            if (!report) {
                report = document.createElement('details');
                report.id = 'parsedBatchImportReport';
                report.className = 'rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs mb-3';
                report.open = true;
                container.insertBefore(report, container.firstChild);
            }
            report.replaceChildren();
            const summary = document.createElement('summary');
            const counts = status => entries.filter(entry => entry.outcome.status === status).length;
            summary.textContent = `入库处理记录：成功 ${counts('success')}，失败 ${counts('failed')}，跳过 ${counts('skipped')}`;
            summary.className = 'font-bold cursor-pointer';
            report.appendChild(summary);
            const labels = {success: '成功', failed: '失败', skipped: '跳过'};
            entries.forEach(({index, outcome}) => {
                const line = document.createElement('p');
                line.className = 'mt-2 whitespace-pre-wrap break-words';
                line.textContent = `第 ${index + 1} 题 · ${labels[outcome.status]}：${String(outcome.reason || '')}`;
                report.appendChild(line);
            });
        }

        function toggleSelectAllParsed(checked) {
            const checkboxes = document.querySelectorAll('.card-select-checkbox');
            checkboxes.forEach(cb => {
                const index = parseInt(cb.getAttribute('data-index'), 10);
                if (!cb.disabled) {
                    cb.checked = checked && !parsedQuestionNeedsClassificationReview(index);
                    updateParsedClassificationReview(index);
                }
            });
            updateSelectedCount();
        }

        function invertSelectParsed() {
            const checkboxes = document.querySelectorAll('.card-select-checkbox');
            checkboxes.forEach(cb => {
                const index = parseInt(cb.getAttribute('data-index'), 10);
                if (!cb.disabled) {
                    cb.checked = !cb.checked;
                }
            });
            updateSelectedCount();
        }

        async function runParsedSavePool(indices, worker, concurrency = 3) {
            const results = new Array(indices.length).fill(null);
            let pointer = 0;
            const workerCount = Math.min(Math.max(1, concurrency), indices.length);
            const workers = Array.from({ length: workerCount }, async () => {
                while (pointer < indices.length) {
                    const position = pointer++;
                    try {
                        results[position] = await worker(indices[position]);
                    } catch (error) {
                        results[position] = null;
                    }
                }
            });
            await Promise.all(workers);
            return results;
        }

        function saveAllParsedQuestions() {
            if (window.MathBankDocumentImportSession?.pdfReviewInProgress?.()) {
                showToast('题卡正在核验，可先校对，核验结束后入库。', 'info');
                return Promise.resolve(false);
            }
            if (parsedBatchSaveInFlight) return parsedBatchSaveInFlight;
            if (parsedQuestionSaveInFlight.size > 0) {
                showToast('仍有单题正在入库，请等待完成后再启动批量导入。', 'info');
                return Promise.resolve(false);
            }
            parsedQuestionsData.forEach((q, index) => updateParsedSavedState(index));
            const selectedIndices = getCheckedUnsavedIndices();
            const batchGeneration = parsedQuestionsGeneration;

            if (selectedIndices.length === 0) {
                const unsavedCount = parsedQuestionsData.filter(q => !q.saved).length;
                if (unsavedCount === 0) {
                    showToast('所有题目已成功导入！', 'info');
                } else {
                    showToast('请先勾选需要导入的题目！', 'warning');
                }
                return Promise.resolve(false);
            }
            if (selectedIndices.length > 500) {
                showToast('单次最多查重并导入 500 道题，请分批勾选。', 'warning');
                return Promise.resolve(false);
            }
            const setOutcome = (index, status, reason) => {
                if (batchGeneration !== parsedQuestionsGeneration || !parsedQuestionsData[index]) return;
                parsedQuestionsData[index].import_outcome = {status, reason: String(reason)};
            };
            const eligibleIndices = selectedIndices.filter(index => {
                delete parsedQuestionsData[index].import_outcome;
                let reason = '';
                const valid = validateParsedQuestionBeforeImport(index, {
                    notify: false, focus: false, onInvalid: message => { reason = message; }
                });
                if (!valid) setOutcome(index, 'skipped', reason || '题干、题型或分类待确认，未发起入库。');
                return valid;
            });
            updateSelectedCount();
            window.MathBankDocumentImportSession?.saveSoon();
            if (!eligibleIndices.length) {
                showToast(`本次跳过 ${selectedIndices.length} 道待确认题；题卡与修改已保留，请查看入库处理记录。`, 'warning');
                return Promise.resolve(false);
            }

            const mainBtn = document.getElementById('saveAllParsedBtn');
            if (!mainBtn) return Promise.resolve(false);
            const btnText = document.getElementById('saveAllParsedBtnText');
            const originalText = btnText ? btnText.textContent : '导入选中题目';
            const icon = mainBtn.querySelector('i');
            const originalIconClass = icon ? icon.className : 'fa-solid fa-cloud-arrow-up';

            const operation = (async () => {
                mainBtn.disabled = true;
                document.querySelectorAll('.card-save-btn').forEach(button => {
                    button.disabled = true;
                });
                if (btnText) btnText.textContent = '整批查重中...';
                if (icon) icon.className = 'fa-solid fa-spinner animate-spin';

                // Every batch click performs one fresh, current-DOM check before
                // any question-save POST is allowed to start.
                const outcome = await precheckParsedQuestionDuplicates({
                    indices: eligibleIndices,
                    notifyFailure: true
                });
                if (batchGeneration !== parsedQuestionsGeneration) return false;
                if (outcome.stale) {
                    eligibleIndices.forEach(index => setOutcome(index, 'skipped', '整批查重期间题卡已修改，本次未入库；请重新查重。'));
                    showToast('题目在整批查重期间已修改，请重新点击导入。', 'info');
                    return false;
                }
                if (outcome.invalid) {
                    eligibleIndices.forEach(index => setOutcome(index, 'skipped', outcome.error?.message || '查重准备未通过校验，本次未入库。'));
                    return false;
                }

                let indicesToSave = eligibleIndices.slice();
                const independentOverrideIndices = new Set();
                if (outcome.ok) {
                    const suspectIndices = eligibleIndices.filter(index =>
                        duplicateResultHasSignal(outcome.results.get(index))
                    );
                    if (suspectIndices.length > 0) {
                        const action = await openParsedDuplicateReviewModal(
                            parsedDuplicateReviewEntries(suspectIndices, outcome.results),
                            'batch'
                        );
                        if (batchGeneration !== parsedQuestionsGeneration) return false;
                        if (action === 'review') {
                            eligibleIndices.forEach(index => setOutcome(index, 'skipped', '本次选择先审查疑似重复题，尚未入库。'));
                            updateSelectedCount();
                            window.MathBankDocumentImportSession?.saveSoon();
                            focusFirstParsedDuplicate(suspectIndices);
                            return false;
                        }
                        if (action === 'skip') {
                            const suspectSet = new Set(suspectIndices);
                            indicesToSave = eligibleIndices.filter(index => !suspectSet.has(index));
                            suspectIndices.forEach(index => setOutcome(index, 'skipped', '疑似重复，按本次选择保留待审，未入库。'));
                            if (indicesToSave.length === 0) {
                                showToast('所选题目均需要审查，本次没有执行导入。', 'info');
                                focusFirstParsedDuplicate(suspectIndices);
                                return false;
                            }
                        } else if (action && action.action === 'selected') {
                            const keep = new Set(action.indices.filter(index => suspectIndices.includes(index)));
                            const suspects = new Set(suspectIndices);
                            indicesToSave = eligibleIndices.filter(index => !suspects.has(index) || keep.has(index));
                            suspectIndices.filter(index => !keep.has(index)).forEach(index =>
                                setOutcome(index, 'skipped', '疑似重复，本次未选择独立保留，未入库。'));
                            keep.forEach(index => independentOverrideIndices.add(index));
                            if (!indicesToSave.length) {
                                showToast('本次未选择需要保留的题目，未执行导入。', 'info');
                                return false;
                            }
                        } else if (action === 'independent') {
                            suspectIndices.forEach(index => independentOverrideIndices.add(index));
                        }
                    }
                }
                // When the check endpoint fails, outcome.ok is false and the
                // operation deliberately continues without claiming uniqueness.

                if (btnText) btnText.textContent = `批量入库中 (0/${indicesToSave.length})...`;
                showToast(`正在以最多 3 个并发任务导入 ${indicesToSave.length} 道题目，请稍候...`);
                let completedCount = 0;
                const results = await runParsedSavePool(indicesToSave, async index => {
                    if (batchGeneration !== parsedQuestionsGeneration) return false;
                    const result = outcome.ok ? outcome.results.get(index) : null;
                    let saved;
                    try {
                        saved = await saveParsedQuestion(index, {
                            fromBatch: true,
                            suppressRefresh: true,
                            suppressToast: true,
                            duplicateDecisionResolved: true,
                            duplicateOverride: independentOverrideIndices.has(index) ? 'independent' : '',
                            duplicateSnapshotHash: String(result && result.snapshot_hash || ''),
                            localSnapshot: outcome.ok ? (parsedDuplicateSnapshots.get(index) || '') : ''
                        });
                        if (batchGeneration !== parsedQuestionsGeneration) return false;
                        if (saved === true) {
                            setOutcome(index, 'success', parsedQuestionsData[index]?.modifiedAfterSave
                                ? '本次快照已入库；保存期间的新修改仍留在题卡，尚未入库。' : '本次快照已入库。');
                        } else {
                            let reason = '';
                            validateParsedQuestionBeforeImport(index, {notify: false, focus: false, onInvalid: message => {reason = message;}});
                            setOutcome(index, 'skipped', reason || '查重结果或题卡在保存前发生变化，未入库；请核对题卡及重复提示后重试。');
                        }
                    } catch (error) {
                        setOutcome(index, 'failed', `${error.message || '保存请求失败'}；题卡已保留，请核对后台结果后再决定重试。`);
                        saved = false;
                    }
                    completedCount += 1;
                    if (btnText && batchGeneration === parsedQuestionsGeneration) {
                        btnText.textContent = `批量入库中 (${completedCount}/${indicesToSave.length})...`;
                    }
                    return saved;
                }, 3);

                if (batchGeneration !== parsedQuestionsGeneration) return false;
                const successCount = results.filter(result => result === true).length;
                const failedCount = selectedIndices.filter(index => parsedQuestionsData[index]?.import_outcome?.status === 'failed').length;
                const skippedCount = selectedIndices.filter(index => parsedQuestionsData[index]?.import_outcome?.status === 'skipped').length;
                const fingerprintWarningCount = indicesToSave.filter(index =>
                    parsedQuestionsData[index] && parsedQuestionsData[index].duplicateIndexWarning
                ).length;
                const fingerprintWarningNote = fingerprintWarningCount > 0
                    ? `；其中 ${fingerprintWarningCount} 道题的查重指纹待后台补建`
                    : '';
                if (successCount > 0) {
                    loadCategories();
                    loadQuestions();
                }
                updateSelectedCount();
                parsedQuestionsData.forEach((q, index) => updateParsedSavedState(index));
                window.MathBankDocumentImportSession?.saveSoon();
                const remainingUnsavedCount = parsedQuestionsData.filter(q => !q.saved).length;
                if (remainingUnsavedCount === 0 && !failedCount && !skippedCount) {
                    showToast(`本次批量导入完成：成功 ${successCount}，失败 0，跳过 0${fingerprintWarningNote}。`, fingerprintWarningCount ? 'warning' : 'success');
                    // Keep the workspace until an explicit reset: an answer
                    // request or new source input can still arrive after save.
                    window.MathBankDocumentImportSession?.flush();
                } else {
                    showToast(`批量导入完成：成功 ${successCount}，失败 ${failedCount}，跳过 ${skippedCount}${fingerprintWarningNote}。逐题原因见入库处理记录；未入库题与新修改均已保留。`, 'warning');
                }
                return true;
            })().catch(error => {
                if (batchGeneration === parsedQuestionsGeneration) {
                    eligibleIndices.filter(index => !parsedQuestionsData[index]?.import_outcome).forEach(index =>
                        setOutcome(index, 'skipped', `批量准备未完成：${error.message || '未知错误'}；未发起本题入库，题卡已保留。`));
                    showToast(`批量导入时发生错误: ${error.message}`, 'error');
                }
                return false;
            }).finally(() => {
                if (parsedBatchSaveInFlight === operation) parsedBatchSaveInFlight = null;
                if (batchGeneration !== parsedQuestionsGeneration) return;
                mainBtn.disabled = false;
                document.querySelectorAll('.card-save-btn').forEach(button => {
                    button.disabled = false;
                });
                if (icon) icon.className = originalIconClass;
                if (btnText) btnText.textContent = originalText;
                updateSelectedCount();
                window.MathBankDocumentImportSession?.saveSoon();
            });
            parsedBatchSaveInFlight = operation;
            updateSelectedCount();
            return operation;
        }


        // ==========================================
        // LaTeX TITLE AUTO-EXTRACTION HELPERS
        // ==========================================
