        // ocr.js is loaded immediately before this module. Keep its public badge
        // renderers, but normalize every image path at the cascade boundary so
        // stored answer Markdown and API payloads cannot break out through a
        // filename/title interpolation in the legacy badge markup.
        (() => {
            const renderContentBadges = window.renderIllustrationBadges;
            if (typeof renderContentBadges === 'function') {
                window.renderIllustrationBadges = function() {
                    uploadedImages = Array.isArray(uploadedImages)
                        ? Array.from(new Set(uploadedImages.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)))
                        : [];
                    return renderContentBadges();
                };
            }

            const renderAnswerBadges = window.renderAnswerImageBadges;
            if (typeof renderAnswerBadges === 'function') {
                window.renderAnswerImageBadges = function() {
                    uploadedAnswerImages = Array.isArray(uploadedAnswerImages)
                        ? Array.from(new Set(uploadedAnswerImages.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)))
                        : [];
                    return renderAnswerBadges();
                };
            }

            window.collectAnswerImagePaths = function(markdown) {
                if (window.MathBankImageAssets) return window.MathBankImageAssets.collect(markdown);
                markdown = String(markdown || '');
                const foundImages = [];
                const imagePattern = /!\[.*?\]\(([^)]+)\)/g;
                let match;
                while ((match = imagePattern.exec(markdown)) !== null) {
                    const safePath = window.MathBankSafe.safeImageUrl(match[1]);
                    if (safePath && !foundImages.includes(safePath)) {
                        foundImages.push(safePath);
                    }
                }
                return foundImages;
            };

            window.syncAnswerImagesFromMarkdown = function() {
                const textarea = document.getElementById('editAnswerMarkdown');
                const markdown = textarea ? textarea.value : '';
                const hidden = new Set(TikzState.referencePaths());
                uploadedAnswerImages = window.collectAnswerImagePaths(markdown).filter(path => !hidden.has(path));
                if (typeof window.renderAnswerImageBadges === 'function') {
                    window.renderAnswerImageBadges();
                }
            };
        })();

        function syncEditorImageReferences() {
            const hidden = new Set(TikzState.referencePaths());
            const content = document.getElementById('editContent');
            const answer = document.getElementById('editAnswerMarkdown');
            uploadedImages = window.collectAnswerImagePaths(content ? content.value : '')
                .filter(path => !hidden.has(path));
            uploadedAnswerImages = window.collectAnswerImagePaths(answer ? answer.value : '')
                .filter(path => !hidden.has(path));
        }
        window.syncEditorImageReferences = syncEditorImageReferences;

        function editorAssetReferences() {
            syncEditorImageReferences();
            return Array.from(new Set([...window.MathBankImageAssets.all(
                document.getElementById('editContent').value,
                document.getElementById('editAnswerMarkdown').value,
                TikzState.contentAssets, TikzState.answerAssets
            ), ...window.MathBankImageAssets.collect(document.getElementById('editReview').value)]));
        }
        window.editorAssetReferences = editorAssetReferences;

        function applyEditorAssetPathMap(rawMapping, session) {
            if (!EditorState.isCurrent(session) || !window.MathBankImageAssets) return;
            const mapping = window.MathBankImageAssets.normalizeMap(rawMapping);
            if (!Object.keys(mapping).length) return;
            const content = document.getElementById('editContent');
            const answer = document.getElementById('editAnswerMarkdown');
            const review = document.getElementById('editReview');
            const mapped = window.MathBankImageAssets.mapRecord({
                content: content.value, answer_markdown: answer.value,
                review: review.value,
                content_tikz_assets: TikzState.contentAssets, answer_tikz_assets: TikzState.answerAssets,
                image_layouts: FigureLayoutState.imageLayouts
            }, mapping);
            // Only migrate URLs in the current values: text typed while saving
            // and later additions/removals remain untouched and remain dirty.
            window.MathBankImageAssets.mapInput(content, mapping);
            window.MathBankImageAssets.mapInput(answer, mapping);
            window.MathBankImageAssets.mapInput(review, mapping);
            TikzState.contentAssets = mapped.content_tikz_assets;
            TikzState.answerAssets = mapped.answer_tikz_assets;
            FigureLayoutState.imageLayouts = mapped.image_layouts;
            syncEditorImageReferences();
            if (typeof window.updateContentPreview === 'function') window.updateContentPreview();
            if (typeof window.updateAnswerPreview === 'function') window.updateAnswerPreview();
            if (typeof window.updateReviewPreview === 'function') window.updateReviewPreview();
            if (typeof renderIllustrationBadges === 'function') renderIllustrationBadges();
            if (typeof window.renderAnswerImageBadges === 'function') window.renderAnswerImageBadges();
            if (typeof window.renderAnswerTikzAssets === 'function') window.renderAnswerTikzAssets();
        }

        function findContentTikzImagePath(markdown) {
            return window.collectAnswerImagePaths(markdown).find(path => {
                const filename = String(path).split('/').pop() || '';
                return filename.startsWith('tikz_');
            }) || '';
        }

        window.hydrateTikzState = function(record) {
            const tikzCode = String(record && record.tikz_code || '').trim();
            const storedContentAssets = Array.isArray(record && record.content_tikz_assets)
                ? record.content_tikz_assets
                : [];
            TikzState.contentAssets = storedContentAssets.length > 0
                ? storedContentAssets
                : (tikzCode ? [{
                    id: 'content_tikz_legacy',
                    image_path: findContentTikzImagePath(record.content || ''),
                    tikz_code: tikzCode,
                    instruction: '',
                    reference_image_path: window.MathBankSafe.safeImageUrl(
                        record.tikz_reference_image_path || ''
                    )
                }] : []);
            TikzState.answerAssets = Array.isArray(record && record.answer_tikz_assets)
                ? record.answer_tikz_assets
                : [];
        };

        function resetTikzEditorState() {
            TikzState.reset();
            FigureLayoutState.reset();
            if (typeof window.renderContentTikzAssets === 'function') window.renderContentTikzAssets();
            if (typeof window.renderAnswerTikzAssets === 'function') window.renderAnswerTikzAssets();
        }

        function startNewQuestionWithoutPrompt() {
            if (window.blockEditorSessionChangeWhileSaving && window.blockEditorSessionChangeWhileSaving()) {
                return;
            }
            if (typeof window.invalidatePendingQuestionDetailLoad === 'function') {
                window.invalidatePendingQuestionDetailLoad();
            }
            EditorState.reset();
            if (typeof window.setQuestionDetailEditAvailability === 'function') {
                window.setQuestionDetailEditAvailability(false);
            }
            document.getElementById('editorTitle').textContent = '录入新数学题';
            
            document.getElementById('editContent').value = '';
            document.getElementById('editSource').value = '';
            document.getElementById('editAnswerMarkdown').value = '';
            document.getElementById('aiCustomPrompt').value = '';
            document.getElementById('editReview').value = '';
            loadAssociatedQuestionsInList(null);
            if (document.getElementById('editTags')) document.getElementById('editTags').value = '';
            if (typeof window.resetEditorSubKnowledge === 'function') window.resetEditorSubKnowledge();
            
            document.getElementById('aiOutputBox').classList.add('hidden');
            document.getElementById('ocrOutputBox').classList.add('hidden');
            
            uploadedImages = [];
            uploadedAnswerImages = [];
            resetTikzEditorState();
            renderIllustrationBadges();
            
            document.getElementById('editQType').value = 'single_choice';
            document.getElementById('editDifficulty').value = 'easy_error';
            document.getElementById('editCompulsory').value = '';
            document.getElementById('editCompulsory').onchange();
            
            document.getElementById('editQType').dispatchEvent(new Event('change'));
            document.getElementById('editDifficulty').dispatchEvent(new Event('change'));
            clearContentOcrPreview();
            clearOcrPreview();
            
            document.getElementById('editContent').dispatchEvent(new Event('input'));
            document.getElementById('editAnswerMarkdown').dispatchEvent(new Event('input'));
            document.getElementById('editorSection').scrollTop = 0;
            
            backupEditorState(null, null);
        }

        // Toast Helper
        function switchWorkflowTab(tabId) {
            const tabs = ['ai', 'ocr', 'image'];
            tabs.forEach(t => {
                const btn = document.getElementById(`tabBtn-${t}`);
                const content = document.getElementById(`tabContent-${t}`);
                
                if (t === tabId) {
                    btn.className = "flex-1 py-2 px-3 rounded-lg font-medium text-xs flex items-center justify-center space-x-1.5 transition-all text-brand-600 bg-white shadow-sm border border-slate-200";
                    content.classList.remove('hidden');
                } else {
                    btn.className = "flex-1 py-2 px-3 rounded-lg font-medium text-xs flex items-center justify-center space-x-1.5 transition-all text-slate-600 hover:text-slate-800 hover:bg-white/50";
                    content.classList.add('hidden');
                }
            });
        }

        // Upload and drag and drop system for Illustration / OCR images
        function clearEditor() {
            // This function is called directly from index.html, so the guard
            // must live here rather than relying on the button or caller.
            if (window.blockEditorSessionChangeWhileSaving && window.blockEditorSessionChangeWhileSaving()) {
                return;
            }
            if (confirm('确认清空当前所有的编辑草稿吗？此操作无法撤销。')) {
                if (typeof window.invalidatePendingQuestionDetailLoad === 'function') {
                    window.invalidatePendingQuestionDetailLoad();
                }
                cancelAllOcr(); // Cancel any active OCR requests!
                EditorState.reset();
                document.getElementById('editorTitle').textContent = '录入新数学题';
                
                document.getElementById('editContent').value = '';
                document.getElementById('editSource').value = '';
                document.getElementById('editAnswerMarkdown').value = '';
                document.getElementById('aiCustomPrompt').value = '';
                document.getElementById('editReview').value = '';
                if (document.getElementById('editTags')) document.getElementById('editTags').value = '';
                if (typeof window.resetEditorSubKnowledge === 'function') window.resetEditorSubKnowledge();
                document.getElementById('editRelatedQuestion').value = '';
                document.getElementById('editRelatedQuestionNum').value = '';
                document.getElementById('editReview').dispatchEvent(new Event('input')); // Hide review preview
                loadAssociatedQuestionsInList(null); // Reset associated questions panel
                
                document.getElementById('aiOutputBox').classList.add('hidden');
                document.getElementById('ocrOutputBox').classList.add('hidden');
                
                uploadedImages = [];
                uploadedAnswerImages = [];
                resetTikzEditorState();
                renderIllustrationBadges();
                
                // Reset select lists
                document.getElementById('editQType').value = 'single_choice';
                document.getElementById('editDifficulty').value = 'easy_error';
                document.getElementById('editCompulsory').value = '';
                document.getElementById('editCompulsory').onchange();
                
                document.getElementById('editQType').dispatchEvent(new Event('change'));
                document.getElementById('editDifficulty').dispatchEvent(new Event('change'));
                
                // Clear OCR preview
                clearContentOcrPreview();
                clearOcrPreview();
                
                // Refresh previews
                document.getElementById('editContent').dispatchEvent(new Event('input'));
                document.getElementById('editAnswerMarkdown').dispatchEvent(new Event('input'));
                
                showToast('草稿已重置');

                // Reset the original state directly from the DOM!
                backupEditorState(null, null);
            }
        }

        function startNewQuestion() {
            if (window.blockEditorSessionChangeWhileSaving && window.blockEditorSessionChangeWhileSaving()) {
                return;
            }
            if (typeof window.invalidatePendingQuestionDetailLoad === 'function') {
                window.invalidatePendingQuestionDetailLoad();
            }
            EditorState.reset();
            if (typeof window.setQuestionDetailEditAvailability === 'function') {
                window.setQuestionDetailEditAvailability(false);
            }
            document.getElementById('editorTitle').textContent = '录入新数学题';

            document.getElementById('editContent').value = '';
            document.getElementById('editSource').value = '';
            document.getElementById('editAnswerMarkdown').value = '';
            document.getElementById('aiCustomPrompt').value = '';
            document.getElementById('editReview').value = '';
            if (document.getElementById('editTags')) document.getElementById('editTags').value = '';
            if (typeof window.resetEditorSubKnowledge === 'function') window.resetEditorSubKnowledge();
            
            document.getElementById('editRelatedQuestion').value = '';
            document.getElementById('editRelatedQuestionNum').value = '';
            document.getElementById('editReview').dispatchEvent(new Event('input')); // Hide review preview
            loadAssociatedQuestionsInList(null); // Reset associated questions panel
            
            // Clear hidden caches to avoid invisible leftovers when switching tabs
            document.getElementById('contentOcrResultText').textContent = '';
            document.getElementById('ocrResultText').textContent = '';
            document.getElementById('aiResultText').textContent = '';
            
            document.getElementById('aiOutputBox').classList.add('hidden');
            document.getElementById('ocrOutputBox').classList.add('hidden');
            
            uploadedImages = [];
            uploadedAnswerImages = [];
            resetTikzEditorState();
            renderIllustrationBadges();
            
            // Reset selects
            document.getElementById('editQType').value = 'single_choice';
            document.getElementById('editDifficulty').value = 'easy_error';
            document.getElementById('editCompulsory').value = '';
            document.getElementById('editCompulsory').onchange();
            
            document.getElementById('editQType').dispatchEvent(new Event('change'));
            document.getElementById('editDifficulty').dispatchEvent(new Event('change'));
            
            // Clear OCR preview
            clearContentOcrPreview();
            clearOcrPreview();
            
            // Sync-clear all previews to avoid 250ms debounce flash
            document.getElementById('contentPreview').innerHTML = '<p class="text-slate-400 italic">在左侧框中输入，此处将实时展示最终排版效果...</p>';
            document.getElementById('paperContent').innerHTML = '<p class="text-slate-400 italic text-center py-10">输入题干内容后，此处将展示实时试卷排版效果。</p>';
            document.getElementById('answerPreview').innerHTML = '<p class="text-slate-400 italic">在左侧输入解析内容，此处将实时展示 LaTeX 渲染排版...</p>';
            document.getElementById('paperAnalysisContent').innerHTML = '<p class="text-slate-400 italic">暂无解析内容。</p>';
            
            // Refresh previews
            document.getElementById('editContent').dispatchEvent(new Event('input'));
            document.getElementById('editAnswerMarkdown').dispatchEvent(new Event('input'));
            
            // Scroll editor into view
            document.getElementById('editorSection').scrollTop = 0;
            
            // Reload list styling selection
            loadQuestions();
            
            showToast('开始录入新数学题！');

            // Reset the original state directly from the DOM!
            backupEditorState(null, null);
        }

        let relatedListLoadSequence = 0;
        let relatedDropdownLoadSequence = 0;
        let relatedListController = null;
        let relatedCandidateController = null;
        let relatedCandidateTimer = null;
        let relatedSelectionRevision = 0;
        let relatedCandidatePage = 1;
        let relatedCandidatePages = 0;
        let relatedCandidateItems = [];
        let relatedCandidateSession = null;
        let relatedCandidateQuery = null;

        function cancelRelatedCandidateLoad() {
            ++relatedDropdownLoadSequence;
            clearTimeout(relatedCandidateTimer);
            relatedCandidateTimer = null;
            if (relatedCandidateController) relatedCandidateController.abort();
            relatedCandidateController = null;
        }

        function resetRelatedQuestionPicker() {
            cancelRelatedCandidateLoad();
            ++relatedListLoadSequence;
            if (relatedListController) relatedListController.abort();
            relatedListController = null;
            relatedSelectionRevision += 1;
            relatedCandidateItems = [];
            relatedCandidateSession = null;
            relatedCandidateQuery = null;
            relatedCandidatePage = 1;
            relatedCandidatePages = 0;
            const dropdown = document.getElementById('editRelatedQuestion');
            if (dropdown) dropdown.innerHTML = '<option value="">-- 选择要关联的题目 (可选) --</option>';
            ['editRelatedQuestionNum', 'editRelatedQuestionSearch'].forEach(id => {
                const input = document.getElementById(id);
                if (input) input.value = '';
            });
            const panel = document.getElementById('relatedQuestionSearchPanel');
            if (panel) panel.open = false;
            updateRelatedCandidatePagination('展开搜索或输入编号查找题目');
        }

        function updateRelatedCandidatePagination(message) {
            const label = document.getElementById('relatedQuestionPageStatus');
            if (label) label.textContent = message || (relatedCandidatePages
                ? `${relatedCandidatePage} / ${relatedCandidatePages} 页` : '未找到匹配题目');
            const previous = document.getElementById('relatedQuestionPrevPage');
            const next = document.getElementById('relatedQuestionNextPage');
            if (previous) previous.disabled = relatedCandidatePage <= 1;
            if (next) next.disabled = !relatedCandidatePages || relatedCandidatePage >= relatedCandidatePages;
        }

        function relatedQuestionOption(question) {
            const option = document.createElement('option');
            option.value = String(question.id);
            option.setAttribute('data-seq-num', question.seq_num || '');
            let snippet = String(question.content || '').replace(/[\$\#\*\_]/g, '').slice(0, 40);
            if (String(question.content || '').length > 40) snippet += '...';
            option.textContent = question.seq_num
                ? `#${question.seq_num} [${getTypeText(question.question_type)}] - ${snippet}`
                : `已选题目 ID ${question.id}`;
            return option;
        }

        // Render one bounded candidate page, preserving the current selected
        // option even when it lies outside that page. Never read the full bank.
        function renderRelatedQuestionOptions(items, selection, options = {}) {
            const dropdown = document.getElementById('editRelatedQuestion');
            if (!dropdown) return false;
            selection = String(selection || '');
            const previous = Array.from(dropdown.options).find(option => String(option.value) === selection);
            dropdown.innerHTML = '<option value="">-- 选择要关联的题目 (可选) --</option>';
            const seen = new Set();
            items.forEach(question => {
                const id = String(question.id);
                if (id === String(EditorState.questionId || '') || seen.has(id)) return;
                seen.add(id);
                const option = relatedQuestionOption(question);
                option.selected = id === selection;
                dropdown.appendChild(option);
            });
            if (selection && !seen.has(selection)) {
                const option = previous || relatedQuestionOption({id: selection});
                option.selected = true;
                dropdown.appendChild(option);
            }
            dropdown.value = selection;
            const numberInput = document.getElementById('editRelatedQuestionNum');
            const selected = Array.from(dropdown.options).find(option => String(option.value) === selection);
            if (numberInput && !options.keepNumberInput) {
                numberInput.value = selected ? (selected.getAttribute('data-seq-num') || '') : '';
            }
            return true;
        }

        function loadRelatedQuestionCandidates(options = {}) {
            const session = options.session || EditorState.snapshot();
            cancelRelatedCandidateLoad();
            const sequence = relatedDropdownLoadSequence;
            const revision = relatedSelectionRevision;
            const controller = new AbortController();
            relatedCandidateController = controller;
            const page = options.page || 1;
            const params = new URLSearchParams({page: String(page), page_size: '20'});
            if (session.questionId) params.set('exclude_id', session.questionId);
            if (options.seqNum) params.set('seq_num', options.seqNum);
            else if (options.questionId) params.set('question_id', options.questionId);
            else params.set('q', options.query || '');
            const isCurrent = () => EditorState.isCurrent(session)
                && sequence === relatedDropdownLoadSequence;
            updateRelatedCandidatePagination('查找中...');
            const timeout = setTimeout(() => controller.abort(), MathBankTimeouts.QUERY_MS);
            return fetch(`/api/questions/association-candidates?${params}`, {signal: controller.signal})
                .then(response => {
                    if (!response.ok) throw new Error('关联题目查找失败');
                    return response.json();
                })
                .then(result => {
                    if (!isCurrent()) return false;
                    if (!result || !Array.isArray(result.items) || result.items.length > 20) {
                        throw new Error('关联题目选项格式错误');
                    }
                    const dropdown = document.getElementById('editRelatedQuestion');
                    let selection = dropdown.value;
                    if (options.seqNum && revision === relatedSelectionRevision) {
                        selection = result.items.length ? String(result.items[0].id) : '';
                    }
                    if (options.clearMissingSelection && result.items.length === 0
                            && revision === relatedSelectionRevision
                            && selection === String(options.questionId)) {
                        // Only a successful exact lookup proves this stable ID
                        // disappeared; transport/JSON errors never clear edits.
                        const missingId = selection;
                        selection = '';
                        if (originalQuestionState
                                && String(originalQuestionState.related_question_id || '') === missingId) {
                            commitEditorRelatedBaseline(session, '');
                        }
                    }
                    relatedCandidateItems = result.items;
                    relatedCandidateSession = session;
                    relatedCandidatePage = Number(result.page) || page;
                    relatedCandidatePages = Number(result.total_pages) || 0;
                    relatedCandidateQuery = options.seqNum || options.questionId ? null : String(options.query || '');
                    renderRelatedQuestionOptions(result.items, selection, {keepNumberInput: Boolean(options.seqNum)});
                    updateRelatedCandidatePagination();
                    return true;
                })
                .catch(error => {
                    if (!isCurrent()) return false;
                    updateRelatedCandidatePagination(error.name === 'AbortError' ? '查找超时，请重试' : '查找失败，请重试');
                    if (error.name !== 'AbortError') console.error('Failed to find related questions:', error);
                    return false;
                })
                .finally(() => {
                    clearTimeout(timeout);
                    if (relatedCandidateController === controller) relatedCandidateController = null;
                });
        }

        // Hydration uses only already returned associated rows. A saved draft
        // may resolve its single selected stable ID through the bounded API.
        function refreshRelatedDropdown(selectedId, options = {}) {
            const session = options.session || EditorState.snapshot();
            if (!EditorState.isCurrent(session) || (options.isCurrent && !options.isCurrent())) return Promise.resolve(false);
            const dropdown = document.getElementById('editRelatedQuestion');
            if (!dropdown) return Promise.resolve(false);
            if (options.refreshAfterDelete) {
                cancelRelatedCandidateLoad();
                relatedCandidateItems = [];
                relatedCandidateSession = null;
                relatedCandidateQuery = null;
                relatedCandidatePage = 1;
                relatedCandidatePages = 0;
                updateRelatedCandidatePagination('展开搜索或输入编号查找题目');
            }
            const initialValue = options.expectedValue !== undefined ? options.expectedValue : dropdown.value;
            const changed = dropdown.value !== String(initialValue || '')
                || (options.selectionRevision !== undefined && options.selectionRevision !== relatedSelectionRevision);
            const selection = changed || selectedId === undefined ? dropdown.value : String(selectedId || '');
            const cachedItems = relatedCandidateSession && EditorState.isCurrent(relatedCandidateSession)
                ? relatedCandidateItems : [];
            const selectedRow = options.items && options.items.find(question => String(question.id) === selection);
            const items = selectedRow ? [selectedRow, ...cachedItems] : cachedItems;
            renderRelatedQuestionOptions(items, selection, {keepNumberInput: changed});
            if (options.commitBaseline) commitEditorRelatedBaseline(session, selectedId);
            if (options.refreshAfterDelete && selection) {
                return loadRelatedQuestionCandidates({session, questionId: selection, clearMissingSelection: true});
            }
            if (!options.items && selection && !items.some(question => String(question.id) === selection)
                    && !Array.from(dropdown.options).some(option => String(option.value) === selection
                        && option.getAttribute('data-seq-num'))) {
                return loadRelatedQuestionCandidates({session, questionId: selection});
            }
            return Promise.resolve(true);
        }

        function activateRelatedQuestionSearch(page = 1) {
            const search = document.getElementById('editRelatedQuestionSearch');
            const query = search ? search.value.trim() : '';
            if (relatedCandidateSession && EditorState.isCurrent(relatedCandidateSession)
                    && relatedCandidateQuery === query && relatedCandidatePage === page) return Promise.resolve(true);
            return loadRelatedQuestionCandidates({query, page});
        }

        function setupRelatedQuestionPicker() {
            const dropdown = document.getElementById('editRelatedQuestion');
            const numberInput = document.getElementById('editRelatedQuestionNum');
            const search = document.getElementById('editRelatedQuestionSearch');
            const panel = document.getElementById('relatedQuestionSearchPanel');
            if (!dropdown || !numberInput) return;
            dropdown.addEventListener('focus', () => {
                if (!relatedCandidateController && !relatedCandidateTimer) activateRelatedQuestionSearch();
            });
            dropdown.addEventListener('change', () => {
                relatedSelectionRevision += 1;
                const option = dropdown.options[dropdown.selectedIndex];
                numberInput.value = option && option.value ? option.getAttribute('data-seq-num') || '' : '';
            });
            numberInput.addEventListener('input', () => {
                relatedSelectionRevision += 1;
                cancelRelatedCandidateLoad();
                dropdown.value = '';
                const value = numberInput.value.trim();
                if (!/^[1-9]\d*$/.test(value) || !Number.isSafeInteger(Number(value))) return;
                const session = EditorState.snapshot();
                relatedCandidateTimer = setTimeout(() => {
                    if (EditorState.isCurrent(session)) loadRelatedQuestionCandidates({session, seqNum: value});
                }, 250);
            });
            if (panel) panel.addEventListener('toggle', () => {
                if (panel.open) activateRelatedQuestionSearch();
            });
            if (search) search.addEventListener('input', () => {
                cancelRelatedCandidateLoad();
                const session = EditorState.snapshot();
                relatedCandidateTimer = setTimeout(() => {
                    if (EditorState.isCurrent(session)) activateRelatedQuestionSearch();
                }, 250);
            });
            const previous = document.getElementById('relatedQuestionPrevPage');
            const next = document.getElementById('relatedQuestionNextPage');
            if (previous) previous.addEventListener('click', () => activateRelatedQuestionSearch(Math.max(1, relatedCandidatePage - 1)));
            if (next) next.addEventListener('click', () => activateRelatedQuestionSearch(relatedCandidatePage + 1));
        }

        // Associate selected target question with current loaded question (bidirectional, backend + UI)
        async function associateRelatedQuestion() {
            const targetSelect = document.getElementById('editRelatedQuestion');
            const targetId = targetSelect ? targetSelect.value : '';
            if (!targetId) {
                showToast('请先在编号框或下拉框中选择要关联的目标题目', 'warning');
                return;
            }

            if (!EditorState.questionId) {
                showToast('当前正在录入新题目，请先保存本题后再建立实时关联。', 'info');
                return;
            }

            if (parseInt(targetId, 10) === parseInt(EditorState.questionId, 10)) {
                showToast('题目不能与自身建立关联', 'warning');
                return;
            }

            const session = EditorState.snapshot();
            const sequence = ++relatedListLoadSequence;
            cancelRelatedCandidateLoad();
            if (relatedListController) relatedListController.abort();
            try {
                const formData = new FormData();
                formData.append('target_id', targetId);

                const res = await fetch(`/api/questions/${session.questionId}/associate`, {
                    method: 'POST',
                    headers: {
                        'X-Local-Token': localStorage.getItem('local_token') || ''
                    },
                    body: formData
                });

                const data = await res.json();
                if (!EditorState.isCurrent(session) || sequence !== relatedListLoadSequence) return false;
                if (res.ok && data.status === 'success') {
                    commitEditorRelatedBaseline(session, targetId);
                    const selectedOpt = Array.from(targetSelect.options).find(option => option.value === targetId);
                    const seqNum = selectedOpt ? selectedOpt.getAttribute('data-seq-num') : '';
                    showToast(`成功与题目 #${seqNum || targetId} 建立关联绑定！`, 'success');

                    // 刷新右侧预览区的关联变式题目卡片及下拉框
                    if (typeof loadAssociatedQuestionsInList === 'function') {
                        await loadAssociatedQuestionsInList(session.questionId, targetId);
                    }
                } else {
                    showToast(data.detail || data.message || '关联建立失败', 'error');
                }
            } catch (e) {
                console.error(e);
                showToast('关联请求异常: ' + e.message, 'error');
            }
        }

        // Clear the related question association (bidirectional, backend + UI)
        function clearRelatedQuestion() {
            relatedSelectionRevision += 1;
            cancelRelatedCandidateLoad();
            if (!EditorState.questionId) {
                // No question loaded, just clear the UI
                const dropdown = document.getElementById('editRelatedQuestion');
                const numInput = document.getElementById('editRelatedQuestionNum');
                if (dropdown) dropdown.value = '';
                if (numInput) numInput.value = '';
                showToast('已清除关联选择', 'success');
                return;
            }

            const session = EditorState.snapshot();
            const expectedValue = document.getElementById('editRelatedQuestion').value;
            const sequence = ++relatedListLoadSequence;
            cancelRelatedCandidateLoad();
            if (relatedListController) relatedListController.abort();
            return fetch(`/api/questions/${session.questionId}/associated`, { method: 'DELETE' })
                .then(r => {
                    if (!r.ok) throw new Error('解除关联请求失败');
                    return r.json();
                })
                .then(data => {
                    if (!EditorState.isCurrent(session) || sequence !== relatedListLoadSequence) return false;
                    if (data.status === 'success') {
                        commitEditorRelatedBaseline(session, '');
                        // Clear UI
                        const dropdown = document.getElementById('editRelatedQuestion');
                        const numInput = document.getElementById('editRelatedQuestionNum');
                        if (dropdown && dropdown.value === expectedValue) {
                            dropdown.value = '';
                            if (numInput) numInput.value = '';
                        }

                        // Hide associated list in preview
                        const wrapper = document.getElementById('paperAssociatedWrapper');
                        const container = document.getElementById('paperAssociatedList');
                        if (wrapper) wrapper.classList.add('hidden');
                        if (container) container.innerHTML = '';

                        showToast('已解除所有关联（双向生效）', 'success');
                    } else {
                        showToast(data.detail || '解除关联失败', 'error');
                    }
                })
                .catch(err => {
                    console.error('Failed to remove association:', err);
                    showToast('解除关联失败: ' + err.message, 'error');
                });
        }

        // Fetch associated questions under transitive group and populate live preview
        function loadAssociatedQuestionsInList(questionId, expectedValue) {
            const session = EditorState.snapshot();
            const sequence = ++relatedListLoadSequence;
            if (relatedListController) relatedListController.abort();
            const controller = new AbortController();
            relatedListController = controller;
            const selectionRevision = relatedSelectionRevision;
            const isCurrent = () => EditorState.isCurrent(session)
                && sequence === relatedListLoadSequence;
            const selectionAtRequest = expectedValue !== undefined
                ? expectedValue : document.getElementById('editRelatedQuestion').value;
            const wrapper = document.getElementById('paperAssociatedWrapper');
            const container = document.getElementById('paperAssociatedList');
            if (wrapper) wrapper.classList.add('hidden');
            if (container) container.innerHTML = '';
            
            if (!questionId) {
                return refreshRelatedDropdown('', { session, isCurrent, expectedValue: selectionAtRequest, items: [] });
            }
            
            return fetch(`/api/questions/${questionId}/associated`, {signal: controller.signal})
                .then(r => {
                    if (!r.ok) throw new Error('无法加载已关联题目');
                    return r.json();
                })
                .then(list => {
                    if (!isCurrent()) return false;
                    if (!Array.isArray(list)) throw new Error('已关联题目格式错误');
                    let associatedId = "";
                    if (list.length > 0) {
                        associatedId = list.some(q => String(q.id) === String(selectionAtRequest))
                            ? selectionAtRequest : list[0].id;
                        if (wrapper) wrapper.classList.remove('hidden');
                        
                        list.forEach(q => {
                            let cleanContent = (q.content || '').replace(/[\$\#\*\_]/g, '');
                            if (cleanContent.length > 50) cleanContent = cleanContent.substring(0, 50) + '...';

                            const item = document.createElement('div');
                            item.className = "glass-list-item p-2.5 rounded-xl text-xs text-slate-700 flex items-center justify-between";
                            item.onclick = () => selectQuestionById(q.id);
                            item.innerHTML = `
                                <div class="truncate pr-2">
                                    <span class="font-bold text-brand-600 bg-brand-50 px-1.5 py-0.5 rounded text-[10px] mr-1.5 shadow-sm">#${window.MathBankSafe.escapeText(q.seq_num)}</span>
                                    <span class="text-[10px] bg-slate-100 px-1.5 py-0.5 rounded text-slate-500 mr-1.5">${window.MathBankSafe.escapeText(getTypeText(q.question_type))}</span>
                                    <span>${window.MathBankSafe.escapeText(cleanContent)}</span>
                                </div>
                                <i class="fa-solid fa-chevron-right text-[9px] text-slate-400 shrink-0"></i>
                            `;
                            if (container) container.appendChild(item);
                        });
                    }
                    return refreshRelatedDropdown(associatedId, {
                        session, isCurrent, expectedValue: selectionAtRequest, commitBaseline: true,
                        items: list, selectionRevision
                    });
                })
                .catch(err => {
                    if (err.name !== 'AbortError' && isCurrent()) console.error('Failed to load associated questions list:', err);
                    return false;
                });
        }

        // Jump to select another question by ID
        // The normal selector owns the single detail GET and the unsaved-edit guard.
        function selectQuestionById(id) {
            checkAndSwitch(() => selectQuestion({id}));
        }

        let questionDetailController = null;
        let referenceRefreshController = null;
        let questionDetailLoadSequence = 0;
        let questionDetailLoading = false;
        let saveQuestionInFlight = null;
        let referenceRefreshSequence = 0;

        function updateEditorReferencePreviews() {
            ['updateContentPreview', 'updateAnswerPreview', 'updateReviewPreview'].forEach(name => {
                if (typeof window[name] === 'function') window[name]();
            });
        }
        // Refresh the reference baseline alone. Never reload form values while
        // the user is typing or replace an editor that has since switched.
        window.refreshCurrentQuestionReferences = async function() {
            if (!EditorState.questionId || questionDetailLoading || saveQuestionInFlight) return false;
            const session = EditorState.snapshot(), sequence = ++referenceRefreshSequence;
            window.QuestionReferenceState.invalidate();
            if (referenceRefreshController) referenceRefreshController.abort();
            const controller = new AbortController();
            referenceRefreshController = controller;
            try {
                const response = await fetch(`/api/questions/${session.questionId}`, {signal: controller.signal});
                if (!response.ok) return false;
                const question = await response.json();
                if (sequence !== referenceRefreshSequence || !EditorState.isCurrent(session)
                        || Number(question.id) !== Number(session.questionId)) return false;
                window.QuestionReferenceState.hydrate(question);
                updateEditorReferencePreviews();
                return true;
            } catch (_) { return false; }
        };
        window.addEventListener('focus', () => window.refreshCurrentQuestionReferences());
        window.addEventListener('mathbank-question-mutated', () => window.refreshCurrentQuestionReferences());

        function blockEditorSessionChangeWhileSaving() {
            if (!saveQuestionInFlight) return false;
            showToast('题目正在保存，请等待完成后再重置或切换', 'info');
            return true;
        }
        window.blockEditorSessionChangeWhileSaving = blockEditorSessionChangeWhileSaving;

        window.isQuestionSaveInFlight = function() {
            return Boolean(saveQuestionInFlight);
        };

        function updateQuestionSaveButtonState() {
            if (window.KnowledgePointState) window.KnowledgePointState.setBusy(questionDetailLoading);
            const button = document.getElementById('saveQuestionBtn');
            if (!button) return;

            const isSaving = Boolean(saveQuestionInFlight);
            const isBusy = questionDetailLoading || isSaving;
            button.disabled = isBusy;
            button.setAttribute('aria-busy', isBusy ? 'true' : 'false');
            button.classList.toggle('opacity-60', isBusy);
            button.classList.toggle('pointer-events-none', isBusy);

            if (questionDetailLoading) {
                button.innerHTML = '<i class="fa-solid fa-spinner animate-spin"></i><span>加载题目...</span>';
            } else if (isSaving) {
                button.innerHTML = '<i class="fa-solid fa-spinner animate-spin"></i><span>保存中...</span>';
            } else {
                button.innerHTML = '<i class="fa-solid fa-floppy-disk"></i><span>保存</span>';
            }
            if (typeof refreshEditorFeedback === 'function') refreshEditorFeedback();
        }

        function invalidatePendingQuestionDetailLoad(options = {}) {
            questionDetailLoadSequence += 1;
            referenceRefreshSequence += 1;
            if (questionDetailController) questionDetailController.abort();
            if (referenceRefreshController) referenceRefreshController.abort();
            questionDetailController = null;
            referenceRefreshController = null;
            if (options.preserveRelated) {
                cancelRelatedCandidateLoad();
                ++relatedListLoadSequence;
                if (relatedListController) relatedListController.abort();
            } else resetRelatedQuestionPicker();
            questionDetailLoading = false;
            updateQuestionSaveButtonState();
        }
        window.invalidatePendingQuestionDetailLoad = invalidatePendingQuestionDetailLoad;

        // Shared by full detail loads and history; never apply classification or identity here.
        function hydrateEditorQuestionContent(fullItem) {
            document.getElementById('editContent').value = fullItem.content;
            document.getElementById('editAnswerMarkdown').value = fullItem.answer_markdown || '';
            document.getElementById('editReview').value = fullItem.review || '';

            window.hydrateTikzState(fullItem);
            FigureLayoutState.hydrate(fullItem);
            const allStoredImages = Array.isArray(fullItem.image_paths)
                ? fullItem.image_paths.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)
                : [];
            uploadedAnswerImages = window.collectAnswerImagePaths(fullItem.answer_markdown || '');
            const hiddenTikzReferencePaths = new Set(TikzState.referencePaths());
            uploadedImages = window.MathBankImageAssets.withoutReviewOnly(
                allStoredImages, fullItem.content, fullItem.answer_markdown, fullItem.review
            ).filter(path => {
                return !uploadedAnswerImages.includes(path)
                    && !hiddenTikzReferencePaths.has(path);
            });
            renderIllustrationBadges();
            if (typeof window.renderAnswerImageBadges === 'function') {
                window.renderAnswerImageBadges();
            }
            if (typeof window.renderAnswerTikzAssets === 'function') {
                window.renderAnswerTikzAssets();
            }
            if (typeof window.renderContentTikzAssets === 'function') {
                window.renderContentTikzAssets();
            }
        }

        function selectQuestion(item, options = {}) {
            const silent = options && options.silent === true;
            if (blockEditorSessionChangeWhileSaving()) {
                return;
            }
            const requestedQuestionId = Number(item && item.id);
            if (!Number.isSafeInteger(requestedQuestionId) || requestedQuestionId <= 0) {
                showToast('无法加载题目：题目 ID 无效', 'error');
                return;
            }
            invalidatePendingQuestionDetailLoad({preserveRelated: true});
            EditorState.beginTransition();
            const controller = new AbortController();
            questionDetailController = controller;
            const loadSequence = ++questionDetailLoadSequence;
            const figureLayoutRevisionAtRequest = typeof window.getFigureLayoutMutationRevision === 'function'
                ? window.getFigureLayoutMutationRevision(requestedQuestionId)
                : 0;
            const figureLayoutPendingAtRequest = typeof window.hasPendingFigureLayoutWrite === 'function'
                && window.hasPendingFigureLayoutWrite(requestedQuestionId);
            questionDetailLoading = true;
            if (typeof window.setQuestionDetailEditAvailability === 'function') {
                window.setQuestionDetailEditAvailability(false);
            }
            updateQuestionSaveButtonState();

            // Lazy-load details asynchronously
            fetch(`/api/questions/${requestedQuestionId}`, {signal: controller.signal})
                .then(r => {
                    if (!r.ok) throw new Error('无法加载题目详情');
                    return r.json();
                })
                .then(async fullItem => {
                    if (loadSequence !== questionDetailLoadSequence) {
                        return;
                    }
                    if (!fullItem || Number(fullItem.id) !== requestedQuestionId) {
                        throw new Error('题目详情与请求 ID 不匹配');
                    }
                    if (fullItem.active_version_code && window.activeCurriculumVersion
                            && fullItem.active_version_code !== window.activeCurriculumVersion) {
                        throw new Error('教材版本已切换，请重新打开题目');
                    }
                    const currentFigureLayoutRevision = typeof window.getFigureLayoutMutationRevision === 'function'
                        ? window.getFigureLayoutMutationRevision(requestedQuestionId)
                        : figureLayoutRevisionAtRequest;
                    const figureLayoutStillPending = typeof window.hasPendingFigureLayoutWrite === 'function'
                        && window.hasPendingFigureLayoutWrite(requestedQuestionId);
                    if (figureLayoutPendingAtRequest || figureLayoutStillPending
                            || currentFigureLayoutRevision !== figureLayoutRevisionAtRequest) {
                        if (typeof window.waitForFigureLayoutWrite === 'function') {
                            await window.waitForFigureLayoutWrite(requestedQuestionId);
                        }
                        if (loadSequence !== questionDetailLoadSequence) return;
                        const latestLayout = typeof window.getCurrentQuestionFigureLayout === 'function'
                            ? window.getCurrentQuestionFigureLayout(requestedQuestionId)
                            : null;
                        if (latestLayout) {
                            fullItem.figure_align = latestLayout.figure_align;
                            fullItem.figure_size = latestLayout.figure_size;
                            fullItem.figure_align_custom = Boolean(
                                latestLayout.figure_align_custom
                            );
                        }
                    }
                    resetRelatedQuestionPicker();
                    EditorState.useQuestion(fullItem);
                    document.getElementById('editorTitle').textContent = '编辑数学题';

                    // Clear previous OCR state only after the question switch commits.
                    clearContentOcrPreview();
                    clearOcrPreview();

                    // Sync the active card highlight after the matching details load.
                    const questionsList = document.getElementById('questionsList');
                    const listCards = questionsList ? questionsList.children : [];
                    for (let i = 0; i < listCards.length; i++) {
                        const card = listCards[i];
                        if (parseInt(card.dataset.id, 10) === requestedQuestionId) {
                            card.classList.add('active');
                        } else {
                            card.classList.remove('active');
                        }
                    }
                    // Load values to editor
                    document.getElementById('editSource').value = fullItem.source || '';
                    hydrateEditorQuestionContent(fullItem);

                    // Cascade bindings
                    setEditorMetadataValue(document.getElementById('editQType'), fullItem.question_type);
                    setEditorMetadataValue(document.getElementById('editDifficulty'), fullItem.difficulty);
                    if (document.getElementById('editTags')) {
                        document.getElementById('editTags').value = fullItem.tags || '';
                    }
                    
                    const compSelect = document.getElementById('editCompulsory');
                    const chapSelect = document.getElementById('editChapter');
                    const knowSelect = document.getElementById('editKnowledge');
                    
                    // In case the categories in item are not in tree yet, add them temporarily
                    // Repopulate with clean categoryTree
                    populateCategoryDropdowns();
                    
                    setEditorMetadataValue(compSelect, fullItem.category_compulsory || '');
                    compSelect.onchange();
                    setEditorMetadataValue(chapSelect, fullItem.category_chapter || '');
                    if (fullItem.category_chapter) chapSelect.disabled = false;
                    chapSelect.onchange();
                    setEditorMetadataValue(knowSelect, fullItem.category_knowledge || '');
                    if (typeof window.hydrateEditorSubKnowledge === 'function') window.hydrateEditorSubKnowledge(fullItem);
                    if (typeof window.hydrateEditorKnowledgePoints === 'function') window.hydrateEditorKnowledgePoints(fullItem);
                    
                    // Dispatch input previews or update synchronously
                    if (typeof window.updateContentPreview === 'function') {
                        window.updateContentPreview();
                    } else {
                        document.getElementById('editContent').dispatchEvent(new Event('input'));
                    }
                    if (typeof window.updateAnswerPreview === 'function') {
                        window.updateAnswerPreview();
                    } else {
                        document.getElementById('editAnswerMarkdown').dispatchEvent(new Event('input'));
                    }
                    if (typeof window.updateReviewPreview === 'function') {
                        window.updateReviewPreview();
                    } else {
                        document.getElementById('editReview').dispatchEvent(new Event('input'));
                    }
                    
                    // Render editor metadata through the single shared preview path.
                    renderEditorPaperMeta();
                    
                    // Load associated questions list and handle group selection
                    document.getElementById('editRelatedQuestion').value = '';
                    document.getElementById('editRelatedQuestionNum').value = '';
                    loadAssociatedQuestionsInList(fullItem.id);
                    
                    // Scroll editor
                    document.getElementById('editorSection').scrollTop = 0;
                    
                    // Scroll to card active or highlight in current view
                    if (!silent) {
                        if (typeof window.showBankDetail === 'function') window.showBankDetail();
                        showToast(`题目 #${fullItem.seq_num} 载入成功`);
                    }
         
                    // Backup the original loaded question state directly from the DOM!
                    backupEditorState(fullItem.id, null);
                    if (typeof window.setQuestionDetailEditAvailability === 'function') {
                        window.setQuestionDetailEditAvailability(true);
                    }
                })
                .catch(err => {
                    if (loadSequence !== questionDetailLoadSequence || err.name === 'AbortError') return;
                    console.error('Failed to load full question details:', err);
                    showToast('获取题目详情失败: ' + err.message, 'error');
                    if (typeof window.setQuestionDetailEditAvailability === 'function') {
                        window.setQuestionDetailEditAvailability(false);
                    }
                })
                .finally(() => {
                    if (loadSequence !== questionDetailLoadSequence) return;
                    questionDetailLoading = false;
                    updateQuestionSaveButtonState();
                });
        }

        window.reloadCurrentQuestionSilently = function() {
            if (!EditorState.questionId) return false;
            if (typeof window.isEditorModified === 'function' && window.isEditorModified()) {
                showToast('配置已更新；当前未保存的编辑内容已保留，保存或重新打开题目后即可同步', 'info');
                return false;
            }
            selectQuestion({
                id: EditorState.questionId,
                seq_num: EditorState.seqNum,
                created_at: EditorState.createdAt
            });
            return true;
        };

        // Save/Update Question in SQLite (returns Promise)
        function saveQuestion(skipCheck = false) {
            if (window.editorCurriculumVersion && window.activeCurriculumVersion
                    && window.editorCurriculumVersion !== window.activeCurriculumVersion) {
                showToast('教材版本已切换，请切回原版本保存，或暂存草稿后重新打开题目。', 'info');
                return Promise.resolve(false);
            }
            if (questionDetailLoading) {
                showToast('题目详情仍在加载，请稍候再保存', 'info');
                return Promise.resolve(false);
            }
            if (saveQuestionInFlight) {
                return saveQuestionInFlight;
            }
            if (EditorState.questionId && (!EditorState.revision || EditorState.revisionConflict)) {
                showToast('此编辑版本已过期或缺少版本号。请暂存草稿，再重新打开题库中的原题核对修改。', 'warning');
                return Promise.resolve(false);
            }
            referenceRefreshSequence += 1;
            window.QuestionReferenceState.invalidate();

            let pendingAIClassify = null;
            const saveOperation = (async () => {
                const pendingLayoutQuestionId = EditorState.questionId;
                if (pendingLayoutQuestionId && typeof window.waitForFigureLayoutWrite === 'function') {
                    await window.waitForFigureLayoutWrite(pendingLayoutQuestionId);
                    if (EditorState.questionId !== pendingLayoutQuestionId) {
                        showToast('题目编辑会话已变化，本次保存已取消。', 'info');
                        return false;
                    }
                }
                if (typeof window.syncEditorImageReferences === 'function') window.syncEditorImageReferences();
                const editorSession = EditorState.snapshot();
                const knowledgePointCapture = KnowledgePointState.capture();
                const knowledgePoints = knowledgePointCapture.labels;
                const curriculumVersion = window.activeCurriculumVersion || '';
                const content = document.getElementById('editContent').value;
                const qtype = document.getElementById('editQType').value;
                const compulsory = document.getElementById('editCompulsory').value;
                const chapter = document.getElementById('editChapter').value;
                const knowledge = document.getElementById('editKnowledge').value;
                const subKnowledge = typeof window.getEditorSubKnowledge === 'function' ? window.getEditorSubKnowledge() : [];
                const difficulty = document.getElementById('editDifficulty').value;
                const source = document.getElementById('editSource').value;
                const answerMarkdown = document.getElementById('editAnswerMarkdown').value;
                const review = document.getElementById('editReview').value;
                let relatedQuestionId = document.getElementById('editRelatedQuestion').value;
                const contentTikzAssets = Array.isArray(TikzState.contentAssets)
                    ? TikzState.contentAssets
                    : [];
                const firstContentTikzAsset = contentTikzAssets[0] || null;
                const tikzCode = firstContentTikzAsset ? firstContentTikzAsset.tikz_code : '';
                const tikzReferencePath = firstContentTikzAsset
                    ? (window.MathBankSafe.safeImageUrl(firstContentTikzAsset.reference_image_path) || '')
                    : '';
                const rawTags = document.getElementById('editTags') ? document.getElementById('editTags').value : '';
                const tags = rawTags.trim();
                const figureLayout = FigureLayoutState.snapshot();
                
                const editorModal = document.getElementById('editorSection');
                if (editorModal) editorModal.dataset.validationAttempted = 'true';
                if (typeof refreshEditorFeedback === 'function') refreshEditorFeedback();
                if (!content.trim()) {
                    if (typeof switchQuestionEditorPanel === 'function') switchQuestionEditorPanel('content');
                    document.getElementById('editContent').focus();
                    showToast('保存失败：题干内容不能为空！', 'error');
                    return false;
                }
                
                // Check if Compulsory or Chapter classifications are missing
                if (!skipCheck && (!compulsory || !chapter)) {
                    const classifyContext = captureAIClassifyContext();
                    const classifySequence = classifyRequestSequence;
                    const choice = await showMissingCompulsoryModal();
                    if (choice === 'manual') {
                        if (typeof switchQuestionEditorPanel === 'function') switchQuestionEditorPanel('classification');
                        if (!compulsory) {
                            const compSelect = document.getElementById('editCompulsory');
                            if (compSelect) {
                                compSelect.scrollIntoView({ behavior: 'smooth', block: 'center' });
                                // Add premium temporary focus highlight (using brand color ring)
                                compSelect.classList.remove('border-slate-200');
                                compSelect.classList.add('ring-2', 'ring-brand-500', 'border-brand-500');
                                setTimeout(() => {
                                    compSelect.classList.remove('ring-2', 'ring-brand-500', 'border-brand-500');
                                    compSelect.classList.add('border-slate-200');
                                }, 2500);
                                compSelect.focus();
                            }
                        } else if (!chapter) {
                            const chapSelect = document.getElementById('editChapter');
                            if (chapSelect) {
                                chapSelect.scrollIntoView({ behavior: 'smooth', block: 'center' });
                                // Add premium temporary focus highlight (using brand color ring)
                                chapSelect.classList.remove('border-slate-200');
                                chapSelect.classList.add('ring-2', 'ring-brand-500', 'border-brand-500');
                                setTimeout(() => {
                                    chapSelect.classList.remove('ring-2', 'ring-brand-500', 'border-brand-500');
                                    chapSelect.classList.add('border-slate-200');
                                }, 2500);
                                chapSelect.focus();
                            }
                        }
                    } else if (choice === 'ai') {
                        // Finish this save attempt before entering classification.
                        // Both classifier entry points correctly reject active saves.
                        pendingAIClassify = {context: classifyContext, sequence: classifySequence};
                    }
                    return false;
                }

                let duplicateDecision = {
                    allowed: true,
                    duplicateOverride: '',
                    duplicateSnapshotHash: ''
                };
                if (typeof checkEditorDuplicateBeforeSave === 'function') {
                    duplicateDecision = await checkEditorDuplicateBeforeSave(editorSession);
                    if (!duplicateDecision.allowed) return false;
                    if (!EditorState.isCurrent(editorSession)) {
                        showToast('题目编辑会话已变化，本次保存已取消。', 'info');
                        return false;
                    }
                }
                relatedQuestionId = document.getElementById('editRelatedQuestion').value;
                if (curriculumVersion && window.activeCurriculumVersion !== curriculumVersion) {
                    showToast('教材版本在保存检查期间已变化，请重新打开题目后保存。', 'info');
                    return false;
                }

                const requestBackupSnapshot = Object.freeze({
                    content: content,
                    answer_markdown: answerMarkdown,
                    review: review,
                    question_type: qtype,
                    difficulty: difficulty,
                    source: source,
                    category_compulsory: compulsory,
                    category_chapter: chapter,
                    category_knowledge: knowledge,
                    knowledge_points: knowledgePoints,
                    sub_knowledge: subKnowledge,
                    version_code: curriculumVersion,
                    sub_knowledge_by_version: typeof window.editorSubKnowledgeVersionSnapshot === 'function' ? window.editorSubKnowledgeVersionSnapshot() : {},
                    classification_by_version: typeof window.editorClassificationVersionSnapshot === 'function' ? window.editorClassificationVersionSnapshot() : {},
                    related_question_id: relatedQuestionId,
                    image_paths: JSON.stringify(Array.from(uploadedImages)),
                    tikz_code: tikzCode,
                    tikz_reference_image_path: tikzReferencePath,
                    content_tikz_assets: JSON.stringify(contentTikzAssets),
                    answer_tikz_assets: JSON.stringify(TikzState.answerAssets),
                    figure_align: figureLayout.figure_align,
                    figure_size: figureLayout.figure_size,
                    image_layouts: figureLayout.image_layouts || {},
                    figure_align_custom: figureLayout.figure_align_custom,
                    tags: rawTags
                });
                if (typeof window.editorMatchesBackupSnapshot === 'function' &&
                    !window.editorMatchesBackupSnapshot(requestBackupSnapshot)) {
                    showToast('题目在查重期间已发生变化，请重新保存。', 'info');
                    return false;
                }
                
                const formData = new FormData();
                formData.append('content', content);
                formData.append('question_type', qtype);
                formData.append('category_compulsory', compulsory);
                formData.append('category_chapter', chapter);
                formData.append('category_knowledge', knowledge);
                formData.append('knowledge_points', JSON.stringify(knowledgePoints));
                if (curriculumVersion) formData.append('expected_version_code', curriculumVersion);
                formData.append('difficulty', difficulty);
                formData.append('source', source);
                formData.append('answer_markdown', answerMarkdown);
                formData.append('review', review);
                formData.append('related_question_id', relatedQuestionId);
                formData.append('tikz_code', tikzCode);
                formData.append('tikz_reference_image_path', tikzReferencePath);
                formData.append('content_tikz_assets', JSON.stringify(contentTikzAssets));
                formData.append('answer_tikz_assets', JSON.stringify(TikzState.answerAssets));
                formData.append('figure_align', figureLayout.figure_align);
                formData.append('figure_size', figureLayout.figure_size);
                formData.append('image_layouts', JSON.stringify(figureLayout.image_layouts || {}));
                formData.append(
                    'figure_align_custom',
                    figureLayout.figure_align_custom ? 'true' : 'false'
                );
                formData.append('tags', tags);
                const combinedImages = typeof window.editorAssetReferences === 'function'
                    ? window.editorAssetReferences() : Array.from(new Set([
                    ...uploadedImages,
                    ...(typeof uploadedAnswerImages !== 'undefined' ? uploadedAnswerImages : []),
                    ...TikzState.referencePaths()
                ].map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)));
                formData.append('image_paths', JSON.stringify(combinedImages));
                if (duplicateDecision.duplicateSnapshotHash) {
                    formData.append('duplicate_snapshot_hash', duplicateDecision.duplicateSnapshotHash);
                }
                if (duplicateDecision.duplicateOverride === 'independent') {
                    formData.append('duplicate_override', 'independent');
                }
                
                let url = '/api/questions';
                let method = 'POST';
                
                if (editorSession.questionId) {
                    url = `/api/questions/${editorSession.questionId}`;
                    method = 'PUT';
                    formData.append('expected_revision', String(editorSession.revision));
                    if (editorSession.createdAt) formData.append('expected_created_at', editorSession.createdAt);
                }

                try {
                    let response = await fetch(url, {
                        method: method,
                        body: formData
                    });
                    let responseData = null;
                    try {
                        responseData = await response.json();
                    } catch (parseError) {
                        responseData = null;
                    }
                    if (response.status === 409 && responseData &&
                        responseData.code === 'duplicate_review_required' &&
                        Array.isArray(responseData.candidates) && responseData.candidates.length > 0) {
                        const conflictResult = {
                            level: 'exact',
                            snapshot_hash: String(responseData.snapshot_hash || ''),
                            candidates: Array.isArray(responseData.candidates)
                                ? responseData.candidates.map(candidate => ({
                                    ...candidate,
                                    level: 'exact',
                                    score: 1,
                                    reasons: ['EXACT_TEXT'],
                                    needs_visual_review: true
                                }))
                                : [],
                            batch_matches: [],
                            needs_visual_review: true
                        };
                        const action = await openParsedDuplicateReviewModal([{
                            label: editorSession.questionId ? '当前编辑题目' : '当前待录入题目',
                            result: conflictResult
                        }], 'single');
                        if (action !== 'independent') return false;
                        if (!window.editorMatchesBackupSnapshot(requestBackupSnapshot)) {
                            showToast('题目在复核期间已发生变化，请重新保存。', 'info');
                            return false;
                        }
                        formData.set('duplicate_snapshot_hash', String(responseData.snapshot_hash || ''));
                        formData.set('duplicate_override', 'independent');
                        response = await fetch(url, { method: method, body: formData });
                        try {
                            responseData = await response.json();
                        } catch (parseError) {
                            responseData = null;
                        }
                    }
                    if (response.status === 409 && responseData?.detail?.code === 'question_revision_conflict') {
                        if (EditorState.isCurrent(editorSession)) {
                            EditorState.markConflict(editorSession);
                            showToast('版本冲突：原题已被修改，本次未保存。请先暂存草稿，再重新打开原题核对。', 'warning');
                        }
                        return false;
                    }
                    if (!response.ok) {
                        let message = `服务器返回错误 HTTP ${response.status}`;
                        message = responseData && (responseData.detail || responseData.message) || message;
                        throw new Error(message);
                    }

                    const data = responseData;
                    if (data.status === 'success') {
                        referenceRefreshSequence += 1;
                        if (data.warning) {
                            showToast(String(data.warning), 'warning');
                        } else {
                            showToast(editorSession.questionId ? '题目已成功更新！' : '题目已成功保存！');
                        }
                        const editorSessionStillCurrent = EditorState.isCurrent(editorSession);
                        const requestStillVisible = editorSessionStillCurrent &&
                            window.editorMatchesBackupSnapshot(requestBackupSnapshot);
                        const mappedBackupSnapshot = window.MathBankImageAssets
                            ? window.MathBankImageAssets.mapRecord(requestBackupSnapshot,
                                window.MathBankImageAssets.normalizeMap(data.asset_path_map))
                            : requestBackupSnapshot;
                        const savedKnowledgePoints = Array.isArray(data.question.knowledge_points)
                            ? data.question.knowledge_points : knowledgePoints;
                        const savedBackupSnapshot = {...mappedBackupSnapshot, knowledge_points: savedKnowledgePoints};
                        if (editorSessionStillCurrent) KnowledgePointState.acknowledge(knowledgePointCapture, savedKnowledgePoints);
                        if (editorSessionStillCurrent && typeof applyEditorAssetPathMap === 'function') {
                            applyEditorAssetPathMap(data.asset_path_map, editorSession);
                        }

                        if (editorSessionStillCurrent && editorSession.questionId) {
                            EditorState.acknowledgeRevision(editorSession, data.question);
                        }

                        // Never clear OCR or overwrite fields belonging to a newer
                        // edit/switch that happened after this request started.
                        if (requestStillVisible) {
                            clearContentOcrPreview();
                            clearOcrPreview();
                        }

                        // A save confirms only this curriculum's mirror. Keep a
                        // linked draft while another version still has changes.
                        {
                            let drafts = getLocalStorageDrafts();
                            const draft = drafts.find(d => d.id === editorSession.draftId);
                            const version = requestBackupSnapshot.version_code;
                            const versionPaths = {...(draft?.sub_knowledge_by_version || {}), ...(requestBackupSnapshot.sub_knowledge_by_version || {})};
                            const savedPaths = {...(draft?.saved_sub_knowledge_by_version || originalQuestionState?.sub_knowledge_by_version || {}),
                                ...(version ? {[version]: subKnowledge} : {})};
                            const remaining = typeof window.subKnowledgeSignature === 'function'
                                ? Object.keys(versionPaths).filter(code => window.subKnowledgeSignature(versionPaths[code]) !== window.subKnowledgeSignature(savedPaths[code])) : [];
                            if (remaining.length) {
                                const retainedId = draft?.id || ('draft-' + Date.now());
                                const retained = {...(draft || {}), ...data.question, id: retainedId, isDraft: true,
                                    saved_question_id: data.question.id, revision: data.question.revision ?? null, version_code: version,
                                    saved_question_created_at: data.question.created_at || editorSession.createdAt,
                                    sub_knowledge_by_version: versionPaths, saved_sub_knowledge_by_version: savedPaths,
                                    classification_by_version: {...(draft?.classification_by_version || {}), ...(requestBackupSnapshot.classification_by_version || {})},
                                    pending_sub_knowledge_versions: remaining, updated_at: new Date().toISOString()};
                                if (draft) drafts = drafts.map(item => item.id === draft.id ? retained : item);
                                else drafts.unshift(retained);
                                showToast(`当前版本已入库；草稿保留了 ${remaining.join('、')} 版本的未入库细分，请切换对应教材版本后继续保存。`, 'info');
                            } else drafts = drafts.filter(d => d.id !== editorSession.draftId);
                            setLocalStorageDrafts(drafts);
                            updateDraftCountBadge();
                            if (EditorState.draftId === editorSession.draftId) {
                                EditorState.clearDraft();
                            }
                        }

                        // Reload list, dropdown, and autocomplete selectors
                        loadQuestions();
                        loadCategories();

                        if (!editorSession.questionId && editorSessionStillCurrent) {
                            // The POST response already contains the complete saved
                            // question. Commit only its identity and saved baseline;
                            // never start a second detail request that could overwrite
                            // input typed after the POST response arrived.
                            EditorState.useQuestion(data.question);
                            backupEditorState(data.question.id, null, savedBackupSnapshot);
                            document.getElementById('editorTitle').textContent = '编辑数学题';
                            if (!requestStillVisible) {
                                showToast('题目已保存；保存后继续输入的内容仍待再次保存', 'info');
                            }
                        } else if (editorSessionStillCurrent) {
                            backupEditorState(data.question.id, null, savedBackupSnapshot);
                            window.QuestionReferenceState.hydrate(data.question);
                        }
                        if (editorSessionStillCurrent) {
                            updateEditorReferencePreviews();
                            refreshRelatedDropdown(relatedQuestionId, { expectedValue: relatedQuestionId });
                            if (typeof window.setQuestionDetailEditAvailability === 'function') {
                                window.setQuestionDetailEditAvailability(true);
                            }
                            const editorDialog = document.getElementById('editorSection');
                            if (editorDialog) {
                                delete editorDialog.dataset.newQuestionMode;
                                delete editorDialog.dataset.returnQuestionId;
                            }
                        }
                        return true;
                    } else {
                        showToast('保存题目失败: ' + (data.detail || data.message || '未知错误'), 'error');
                        return false;
                    }
                } catch (err) {
                    showToast('保存数据出错: ' + err.message, 'error');
                    return false;
                }
            })();

            saveQuestionInFlight = saveOperation.finally(() => {
                saveQuestionInFlight = null;
                updateQuestionSaveButtonState();
                window.refreshCurrentQuestionReferences();
            });
            updateQuestionSaveButtonState();
            return saveQuestionInFlight.then(result => {
                if (pendingAIClassify && !saveQuestionInFlight
                        && pendingAIClassify.sequence === classifyRequestSequence
                        && isAIClassifyContextCurrent(pendingAIClassify.context)) {
                    openClassifyModal();
                    runAIClassify();
                }
                return result;
            });
        }

        // AI classification modal handlers
        let temporaryClassifyData = null;
        let temporaryClassifyQuestionType = null;
        let temporaryClassifyContext = null;
        let temporaryClassifyKnowledgePoints = [];
        let classifyRequestSequence = 0;
        let classifyRequestController = null;
        let classifyRefineInFlight = false;
        let classifyRefineLockedControls = [];

        function captureAIClassifyContext() {
            const fields = ['editContent', 'editAnswerMarkdown', 'editReview', 'editQType',
                'editCompulsory', 'editChapter', 'editKnowledge'];
            return {points: KnowledgePointState.capture(), version: window.activeCurriculumVersion || '',
                fields: fields.map(id => [id, String(document.getElementById(id)?.value || '')])};
        }

        function isAIClassifyContextCurrent(context) {
            return Boolean(context) && !context.serverVersionConflict && KnowledgePointState.isCurrent(context.points)
                && context.version === (window.activeCurriculumVersion || '')
                && context.fields.every(([id, value]) => String(document.getElementById(id)?.value || '') === value);
        }

        function renderClassifyKnowledgePoints(data) {
            const host = document.getElementById('classifyKnowledgePoints');
            if (!host) return;
            host.replaceChildren();
            const existing = new Map(temporaryClassifyContext.points.labels.map(item => [item.code, item]));
            const suggestions = KnowledgePointState.normalize(data.knowledge_points);
            temporaryClassifyKnowledgePoints = suggestions
                .filter(item => !existing.has(item.code)).map(item => ({...item, status: 'confirmed'}));
            const differences = suggestions.filter(item => existing.has(item.code)
                && ['role', 'evidence', 'evidence_source', 'reason'].some(key =>
                    String(item[key] || '') !== String(existing.get(item.code)[key] || '')));
            const differenceNotice = document.getElementById('classifyExistingPointDifferences');
            if (differenceNotice) {
                differenceNotice.textContent = differences.length
                    ? `AI 对 ${differences.map(item => existing.get(item.code).name || item.name || item.code).join('、')} 的主辅作用或依据有不同建议。已有标注全部保留，可在知识点标签中人工复核。`
                    : '';
                differenceNotice.classList.toggle('hidden', !differences.length);
            }
            if (!temporaryClassifyKnowledgePoints.length) {
                host.append(knowledgePointNode('p', existing.size ? '没有新增知识点，已有知识点保持原样。' : '未识别到可靠的知识点，可稍后手动选择。', 'text-slate-500'));
            }
            temporaryClassifyKnowledgePoints.forEach(item => {
                const row = knowledgePointNode('div', '', 'rounded-lg border border-slate-200 p-2 space-y-1');
                const label = knowledgePointNode('label', '', 'flex items-center gap-2');
                const include = document.createElement('input'); include.type = 'checkbox'; include.checked = true;
                include.addEventListener('change', () => {
                    if (classifyRefineInFlight) {
                        include.checked = item.classification_selected !== false;
                        return;
                    }
                    item.classification_selected = include.checked;
                    updateClassifyPointsApplyEnabled();
                });
                label.append(include, knowledgePointNode('span', item.name || item.code));
                const role = document.createElement('select'); role.className = 'glass-select text-[11px]';
                role.setAttribute('aria-label', (item.name || item.code) + '考查作用');
                [['main', '主要考查'], ['auxiliary', '辅助涉及']].forEach(([value, text]) => {
                    const option = knowledgePointNode('option', text); option.value = value; role.append(option);
                });
                role.value = item.role; role.addEventListener('change', () => {
                    if (classifyRefineInFlight) { role.value = item.role; return; }
                    item.role = role.value;
                });
                label.append(role); row.append(label);
                if (item.evidence || item.reason) {
                    const details = document.createElement('details'); details.className = 'text-[11px] text-slate-500';
                    details.append(knowledgePointNode('summary', '查看依据'));
                    if (typeof item.evidence === 'string') details.append(knowledgePointNode('p', item.evidence));
                    if (typeof item.reason === 'string') details.append(knowledgePointNode('p', item.reason));
                    row.append(details);
                }
                host.append(row);
            });
            const warnings = document.getElementById('classifyKnowledgePointWarnings');
            if (warnings) warnings.textContent = (Array.isArray(data.knowledge_point_warnings) ? data.knowledge_point_warnings : [])
                .filter(item => typeof item === 'string').join('\n');
            updateClassifyPointsApplyEnabled();
        }

        function updateClassifyPointsApplyEnabled() {
            const button = document.getElementById('classifyPointsApplyButton');
            if (!button) return;
            const enabled = Boolean(temporaryClassifyData)
                && !classifyRefineInFlight
                && isAIClassifyContextCurrent(temporaryClassifyContext)
                && temporaryClassifyKnowledgePoints.some(item => item.classification_selected !== false);
            button.disabled = !enabled;
            button.setAttribute('aria-disabled', enabled ? 'false' : 'true');
        }

        function setClassifyApplyEnabled(enabled) {
            const applyBtn = document.getElementById('classifyApplyButton');
            if (!applyBtn) return;
            enabled = enabled && !classifyRefineInFlight && Boolean(temporaryClassifyData)
                && isAIClassifyContextCurrent(temporaryClassifyContext) && temporaryClassifyData.placement_valid !== false;
            applyBtn.disabled = !enabled;
            applyBtn.setAttribute('aria-disabled', enabled ? 'false' : 'true');
        }

        function refreshClassifyRefineControls() {
            const mode = temporaryClassifyData?.classification_diagnostics?.policy?.mode;
            const current = isAIClassifyContextCurrent(temporaryClassifyContext);
            const button = document.getElementById('classifyRefineButton');
            if (button) {
                const visible = Boolean(temporaryClassifyData) && mode === 'quick';
                button.classList.toggle('hidden', !visible);
                button.disabled = !visible || !current || classifyRefineInFlight;
                button.setAttribute('aria-disabled', button.disabled ? 'true' : 'false');
                button.setAttribute('aria-busy', classifyRefineInFlight ? 'true' : 'false');
                button.textContent = classifyRefineInFlight ? '精细复核中…' : '本题精细复核';
            }
            const cancel = document.getElementById('classifyRefineCancelButton');
            if (cancel) cancel.classList.toggle('hidden', !classifyRefineInFlight);
            const label = document.getElementById('classifyResultMode');
            if (label) label.textContent = !temporaryClassifyData ? ''
                : temporaryClassifyContext?.serverVersionConflict ? '教材版本已变化，快速建议仅供参照；请重载目录'
                : !current ? '当前建议已失效，请重新分析'
                : classifyRefineInFlight ? '精细复核中，当前保留快速建议'
                : mode === 'quick' ? '本次结果：快速'
                : mode === 'precise' ? '本次结果：精细' : '本次分类建议';
            const aiButton = document.getElementById('classifyAIButton');
            if (aiButton) {
                aiButton.disabled = classifyRefineInFlight || Boolean(temporaryClassifyContext?.serverVersionConflict
                    && temporaryClassifyContext.version === (window.activeCurriculumVersion || ''));
                if (temporaryClassifyData && !current) aiButton.classList.remove('hidden');
            }
            if (!current) {
                setClassifyApplyEnabled(false);
                updateClassifyPointsApplyEnabled();
            } else if (temporaryClassifyData) {
                setClassifyApplyEnabled(temporaryClassifyData.question_form !== 'choice'
                    || Boolean(temporaryClassifyQuestionType));
                updateClassifyPointsApplyEnabled();
            }
        }

        function restoreClassifyResultActions() {
            const current = Boolean(temporaryClassifyData) && isAIClassifyContextCurrent(temporaryClassifyContext);
            setClassifyApplyEnabled(current && (temporaryClassifyData.question_form !== 'choice'
                || Boolean(temporaryClassifyQuestionType)));
            updateClassifyPointsApplyEnabled();
            refreshClassifyRefineControls();
        }

        function lockClassifyRefinePreview() {
            const host = document.getElementById('classifyKnowledgePoints');
            const controls = Array.from(host?.querySelectorAll?.('input, select') || [])
                .map(node => ({node, disabled: Boolean(node.disabled), id: ''}));
            ['classifySingleChoiceBtn', 'classifyMultiChoiceBtn'].forEach(id => {
                const node = document.getElementById(id);
                if (node) controls.push({node, disabled: Boolean(node.disabled), id});
            });
            classifyRefineLockedControls = controls;
            controls.forEach(({node}) => { node.disabled = true; });
        }

        function unlockClassifyRefinePreview({freshResult = false} = {}) {
            classifyRefineLockedControls.forEach(({node, disabled, id}) => {
                node.disabled = disabled;
                // A failed/cancelled preview regains its original flags;
                // a valid new preview gets normal choice controls.
                if (id) {
                    const current = document.getElementById(id);
                    if (current) current.disabled = freshResult ? false : disabled;
                }
            });
            classifyRefineLockedControls = [];
        }

        function resetClassifiedChoiceType() {
            temporaryClassifyQuestionType = null;
            ['classifySingleChoiceBtn', 'classifyMultiChoiceBtn'].forEach(id => {
                const button = document.getElementById(id);
                if (!button) return;
                button.setAttribute('aria-checked', 'false');
            });
        }

        function selectClassifiedChoiceType(questionType) {
            if (classifyRefineInFlight) return;
            if (questionType !== 'single_choice' && questionType !== 'multi_choice') return;
            temporaryClassifyQuestionType = questionType;
            const selectedId = questionType === 'single_choice'
                ? 'classifySingleChoiceBtn'
                : 'classifyMultiChoiceBtn';
            ['classifySingleChoiceBtn', 'classifyMultiChoiceBtn'].forEach(id => {
                const button = document.getElementById(id);
                if (!button) return;
                const selected = id === selectedId;
                button.setAttribute('aria-checked', selected ? 'true' : 'false');
            });
            setClassifyApplyEnabled(true);
        }

        function openClassifyModal() {
            if (questionDetailLoading || saveQuestionInFlight) return;
            classifyRequestSequence += 1;
            if (classifyRequestController) classifyRequestController.abort();
            classifyRequestController = null;
            unlockClassifyRefinePreview();
            classifyRefineInFlight = false;
            const modal = document.getElementById('aiClassifyModal');
            modal.dataset.classifyOpen = 'true';
            modal.classList.remove('hidden');
            window.MathBankModal.open(modal, { onEscape: closeClassifyModal });
            
            // Reset modal states
            document.getElementById('classifyLoading').classList.add('hidden');
            document.getElementById('classifyResult').classList.add('hidden');
            document.getElementById('classifyAIButton').classList.remove('hidden');
            document.getElementById('classifyApplyButton').classList.add('hidden');
            document.getElementById('classifyPointsApplyButton')?.classList.add('hidden');
            document.getElementById('choiceTypeConfirm').classList.add('hidden');
            document.getElementById('unknownQuestionFormNotice').classList.add('hidden');
            temporaryClassifyData = null;
            temporaryClassifyContext = null;
            temporaryClassifyKnowledgePoints = [];
            ['classifyPlacementNotice', 'classifyExistingPointDifferences'].forEach(id => {
                const notice = document.getElementById(id);
                if (notice) { notice.textContent = ''; notice.classList.add('hidden'); }
            });
            updateClassifyPointsApplyEnabled();
            resetClassifiedChoiceType();
            setClassifyApplyEnabled(true);
            refreshClassifyRefineControls();
            ['editContent', 'editAnswerMarkdown', 'editReview', 'editQType', 'editCompulsory', 'editChapter', 'editKnowledge']
                .forEach(id => ['input', 'change'].forEach(event =>
                    document.getElementById(id)?.addEventListener(event, refreshClassifyRefineControls)));
            
            setTimeout(() => {
                modal.classList.remove('opacity-0');
                modal.querySelector('div').classList.remove('scale-95');
                modal.querySelector('div').classList.add('scale-100');
            }, 50);
        }

        function closeClassifyModal() {
            classifyRequestSequence += 1;
            if (classifyRequestController) classifyRequestController.abort();
            classifyRequestController = null;
            unlockClassifyRefinePreview();
            classifyRefineInFlight = false;
            temporaryClassifyData = null;
            temporaryClassifyContext = null;
            temporaryClassifyKnowledgePoints = [];
            updateClassifyPointsApplyEnabled();
            refreshClassifyRefineControls();
            const modal = document.getElementById('aiClassifyModal');
            delete modal.dataset.classifyOpen;
            window.MathBankModal.close(modal);
            modal.classList.add('opacity-0');
            modal.querySelector('div').classList.remove('scale-100');
            modal.querySelector('div').classList.add('scale-95');
            setTimeout(() => {
                if (!modal.dataset.classifyOpen) modal.classList.add('hidden');
            }, 300);
        }

        function runAIClassify() {
            return requestAIClassify();
        }

        function refineAIClassify() {
            if (classifyRefineInFlight || temporaryClassifyData?.classification_diagnostics?.policy?.mode !== 'quick'
                    || !isAIClassifyContextCurrent(temporaryClassifyContext)) {
                refreshClassifyRefineControls();
                return Promise.resolve(false);
            }
            return requestAIClassify({quality: 'precise', preserveResult: true});
        }

        function cancelAIClassifyRefinement() {
            if (!classifyRefineInFlight) return;
            classifyRequestSequence += 1;
            if (classifyRequestController) classifyRequestController.abort();
            classifyRequestController = null;
            unlockClassifyRefinePreview();
            classifyRefineInFlight = false;
            document.getElementById('classifyLoading').classList.add('hidden');
            restoreClassifyResultActions();
            document.getElementById('classifyResultMode')?.focus?.({preventScroll: true});
            showToast('已停止等待精细复核，快速建议已保留；不会自动重发请求。', 'info');
        }

        function requestAIClassify({quality = null, preserveResult = false} = {}) {
            const content = document.getElementById('editContent').value;
            const modal = document.getElementById('aiClassifyModal');
            if (classifyRefineInFlight || questionDetailLoading || saveQuestionInFlight || !modal?.dataset.classifyOpen) return Promise.resolve(false);
            if (temporaryClassifyContext?.serverVersionConflict
                    && temporaryClassifyContext.version === (window.activeCurriculumVersion || '')) {
                showToast('教材版本已变化，请重新载入目录后再分析；旧建议仅供参照。', 'info');
                return Promise.resolve(false);
            }
            if (!content.trim()) { showToast('请先输入题干再进行 AI 分类。', 'info'); return Promise.resolve(false); }
            if (classifyRequestController) classifyRequestController.abort();
            const sequence = ++classifyRequestSequence;
            const context = preserveResult ? temporaryClassifyContext : captureAIClassifyContext();
            if (preserveResult && (!isAIClassifyContextCurrent(context)
                    || temporaryClassifyData?.classification_diagnostics?.policy?.mode !== 'quick')) return Promise.resolve(false);
            classifyRequestController = new AbortController();
            classifyRefineInFlight = preserveResult;
            if (!preserveResult) {
                temporaryClassifyData = null;
                temporaryClassifyContext = context;
                temporaryClassifyKnowledgePoints = [];
            } else lockClassifyRefinePreview();
            updateClassifyPointsApplyEnabled();
            const loading = document.getElementById('classifyLoading');
            const resultBox = document.getElementById('classifyResult');
            const aiBtn = document.getElementById('classifyAIButton');
            const applyBtn = document.getElementById('classifyApplyButton');
            
            loading.classList.remove('hidden');
            const loadingText = document.getElementById('classifyLoadingText');
            if (loadingText) loadingText.textContent = preserveResult
                ? '正在精细复核当前题，快速建议仍保留；可能增加耗时与用量。'
                : '正在分析题型、教材定位与知识点...';
            aiBtn.classList.add('hidden');
            if (!preserveResult) {
                resultBox.classList.add('hidden');
                applyBtn.classList.add('hidden');
                document.getElementById('classifyPointsApplyButton')?.classList.add('hidden');
            }
            setClassifyApplyEnabled(false);
            refreshClassifyRefineControls();
            
            const formData = new FormData();
            formData.append('content', content);
            formData.append('answer_markdown', document.getElementById('editAnswerMarkdown').value);
            formData.append('review_markdown', document.getElementById('editReview').value);
            if (context.version) formData.append('expected_version_code', context.version);
            if (quality) formData.append('quality', quality);
            
            return fetch('/api/ai/classify', {
                method: 'POST',
                body: formData,
                signal: classifyRequestController.signal
            })
            .then(r => {
                if (sequence !== classifyRequestSequence || !modal.dataset.classifyOpen) return null;
                if (preserveResult && r.status === 409) {
                    context.serverVersionConflict = true;
                    throw new Error('教材版本已变化，请重新载入目录后再分析；旧建议仅供参照。');
                }
                if (preserveResult && r.ok === false) throw new Error('精细复核请求未成功，请保留快速建议。');
                return r.json();
            })
            .then(data => {
                if (sequence !== classifyRequestSequence || !modal.dataset.classifyOpen) return false;
                loading.classList.add('hidden');
                if (!isAIClassifyContextCurrent(context) || (data.version_code && data.version_code !== context.version)) {
                    aiBtn.classList.remove('hidden');
                    if (!preserveResult) temporaryClassifyData = null;
                    showToast('题目或知识点已修改，本次分析结果未应用，请重新分析。', 'info');
                    return false;
                }
                if (preserveResult && (data.status !== 'success'
                        || data.classification_diagnostics?.policy?.mode !== 'precise'
                        || (context.version && data.version_code !== context.version)
                        || !['compulsory', 'chapter', 'knowledge'].every(key => typeof data[key] === 'string')
                        || !['choice', 'fill_in_blank', 'detailed_answer', 'unknown'].includes(data.question_form)
                        || typeof data.placement_valid !== 'boolean'
                        || !Array.isArray(data.knowledge_points))) {
                    showToast('精细复核未返回有效的精细结果，快速建议已保留。' + (data.message || ''), 'warning');
                    return false;
                }
                
                if (data.status === 'success') {
                    const previous = preserveResult ? {data: temporaryClassifyData, context: temporaryClassifyContext,
                        points: temporaryClassifyKnowledgePoints, questionType: temporaryClassifyQuestionType,
                        nodes: Array.from(resultBox.childNodes || [])} : null;
                    try {
                        // Keep actual quick nodes (and their selection listeners)
                        // detached until the entire precise preview renders. Any
                        // render failure restores the original usable preview.
                        if (previous) resultBox.replaceChildren(...previous.nodes.map(node => node.cloneNode(true)));
                        temporaryClassifyData = data;
                        renderClassifyKnowledgePoints(data);
                        document.getElementById('recCompulsory').textContent = data.compulsory || '未可靠定位';
                        document.getElementById('recChapter').textContent = data.chapter || '未可靠定位';
                        const recKnowledge = document.getElementById('recKnowledge');
                        if (recKnowledge) recKnowledge.textContent = data.knowledge
                            || (data.placement_valid === false ? '未可靠定位' : '整章定位（待细分）');
                        const placementNotice = document.getElementById('classifyPlacementNotice');
                        if (placementNotice) {
                            placementNotice.textContent = data.placement_valid === false
                                ? '教材位置未能可靠确定，原教材和题型保持不变。可以只应用所选知识点。'
                                : data.classification_review?.required === true
                                    ? '教材定位仍有待核对项，请检查推荐位置；也可以只应用所选知识点。' : '';
                            placementNotice.classList.toggle('hidden', !placementNotice.textContent);
                        }
                        const formLabels = {
                            'choice': '选择题',
                            'fill_in_blank': '填空题',
                            'detailed_answer': '解答题',
                            'unknown': '待手动确认'
                        };
                        const questionForm = formLabels[data.question_form] ? data.question_form : 'unknown';
                        document.getElementById('recQuestionForm').textContent = formLabels[questionForm];
                        document.getElementById('recQuestionFormSource').textContent = data.question_form_source === 'structure'
                            ? '结构规则识别'
                            : 'AI 建议';

                        const choiceConfirm = document.getElementById('choiceTypeConfirm');
                        const unknownNotice = document.getElementById('unknownQuestionFormNotice');
                        choiceConfirm.classList.toggle('hidden', questionForm !== 'choice' || data.placement_valid === false);
                        unknownNotice.classList.toggle('hidden', questionForm !== 'unknown');
                        resetClassifiedChoiceType();

                        if (questionForm === 'fill_in_blank') {
                            temporaryClassifyQuestionType = 'fill_in_blank';
                            setClassifyApplyEnabled(true);
                        } else if (questionForm === 'detailed_answer') {
                            temporaryClassifyQuestionType = 'detailed_answer';
                            setClassifyApplyEnabled(true);
                        } else if (questionForm === 'choice') {
                            setClassifyApplyEnabled(false);
                        } else {
                            setClassifyApplyEnabled(true);
                        }

                        resultBox.classList.remove('hidden');
                        applyBtn.classList.remove('hidden');
                        document.getElementById('classifyPointsApplyButton')?.classList.remove('hidden');
                        classifyRefineInFlight = false;
                        unlockClassifyRefinePreview({freshResult: true});
                        refreshClassifyRefineControls();
                    } catch (error) {
                        if (previous) {
                            temporaryClassifyData = previous.data;
                            temporaryClassifyContext = previous.context;
                            temporaryClassifyKnowledgePoints = previous.points;
                            temporaryClassifyQuestionType = previous.questionType;
                            classifyRefineInFlight = true;
                            resultBox.replaceChildren(...previous.nodes);
                        }
                        throw error;
                    }
                } else {
                    showToast(data.message || 'AI 智能分类分析失败！', 'error');
                    aiBtn.classList.remove('hidden');
                }
            })
            .catch(err => {
                if (err.name === 'AbortError' || sequence !== classifyRequestSequence || !modal.dataset.classifyOpen) return false;
                loading.classList.add('hidden');
                if (!preserveResult) aiBtn.classList.remove('hidden');
                showToast(preserveResult ? '精细复核未完成，快速建议已保留：' + err : 'AI 分类出错: ' + err, 'error');
            })
            .finally(() => {
                if (sequence !== classifyRequestSequence || !modal.dataset.classifyOpen) return;
                classifyRequestController = null;
                classifyRefineInFlight = false;
                unlockClassifyRefinePreview();
                loading.classList.add('hidden');
                restoreClassifyResultActions();
                if (preserveResult) document.getElementById('classifyResultMode')?.focus?.({preventScroll: true});
            });
        }

        function canApplyClassifyRecommendation() {
            if (classifyRefineInFlight || !temporaryClassifyData || questionDetailLoading || saveQuestionInFlight) return false;
            if (!isAIClassifyContextCurrent(temporaryClassifyContext)) {
                if (!temporaryClassifyContext?.serverVersionConflict) temporaryClassifyData = null;
                setClassifyApplyEnabled(false);
                updateClassifyPointsApplyEnabled();
                refreshClassifyRefineControls();
                document.getElementById('classifyAIButton').classList.remove('hidden');
                showToast('题目或知识点已修改，请重新分析后再采用。', 'info');
                return false;
            }
            return true;
        }

        function selectedClassifyKnowledgePoints() {
            return temporaryClassifyKnowledgePoints.filter(item => item.classification_selected !== false)
                .map(({classification_selected, ...item}) => item);
        }

        function applyClassifyKnowledgePointsOnly() {
            if (!canApplyClassifyRecommendation()) return;
            const additions = selectedClassifyKnowledgePoints();
            if (!additions.length) return;
            if (!KnowledgePointState.mergeSuggestions(temporaryClassifyContext.points, additions)) return;
            closeClassifyModal();
            showToast('所选知识点已应用，题目仍待保存。');
        }

        function applyClassifyRecommendation() {
            if (!canApplyClassifyRecommendation()) return;
            if (temporaryClassifyData.placement_valid === false) {
                showToast('教材位置未能可靠确定，请只应用知识点或人工核对教材位置。', 'info');
                return;
            }
            if (temporaryClassifyData.question_form === 'choice' && !temporaryClassifyQuestionType) {
                showToast('请先确认此题是单选题还是多选题！', 'error');
                return;
            }
            
            const compSelect = document.getElementById('editCompulsory');
            const chapSelect = document.getElementById('editChapter');
            const knowSelect = document.getElementById('editKnowledge');
            const qtypeSelect = document.getElementById('editQType');
            
            const comp = temporaryClassifyData.compulsory;
            const chap = temporaryClassifyData.chapter;
            
            // Ensure nodes exist in local dictionary structure
            if (!categoryTree[comp]) {
                categoryTree[comp] = {};
            }
            if (!categoryTree[comp][chap]) {
                categoryTree[comp][chap] = [];
            }
            
            populateCategoryDropdowns();
            
            compSelect.value = comp;
            compSelect.onchange();
            chapSelect.value = chap;
            chapSelect.onchange();
            knowSelect.value = temporaryClassifyData.knowledge || '';

            const additions = selectedClassifyKnowledgePoints();
            KnowledgePointState.mergeSuggestions(temporaryClassifyContext.points, additions);

            if (temporaryClassifyQuestionType && qtypeSelect) {
                qtypeSelect.value = temporaryClassifyQuestionType;
                qtypeSelect.dispatchEvent(new Event('change', { bubbles: true }));
            }
            
            closeClassifyModal();
            showToast('教材、题型及所选知识点已应用。');
            
            const classifiedSession = EditorState.snapshot();
            const classifiedContext = captureAIClassifyContext();
            const classifiedSequence = classifyRequestSequence;
            // Save only the editor session in which the teacher applied the result.
            setTimeout(() => {
                if (EditorState.isCurrent(classifiedSession)
                        && classifiedSequence === classifyRequestSequence
                        && isAIClassifyContextCurrent(classifiedContext)) saveQuestion(true);
            }, 250);
        }

        window.selectClassifiedChoiceType = selectClassifiedChoiceType;
        window.applyClassifyKnowledgePointsOnly = applyClassifyKnowledgePointsOnly;

        // Delete Question
        function confirmQuestionDeletion(impact, trigger, changed) {
            return new Promise(resolve => {
                const modal = document.createElement('div');
                modal.id = 'questionDeleteModal';
                modal.className = 'fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4';
                modal.setAttribute('aria-labelledby', 'questionDeleteTitle');
                modal.setAttribute('aria-describedby', 'questionDeleteDescription');
                modal.innerHTML = `
                    <div class="glass-modal flex max-h-full w-full max-w-lg flex-col rounded-2xl text-slate-800 dark:text-slate-100">
                        <h2 id="questionDeleteTitle" class="px-5 pt-4 text-base font-semibold">删除题目</h2>
                        <div role="region" aria-label="删题影响" tabindex="0" class="min-h-0 space-y-3 overflow-y-auto px-5 py-3 text-sm">
                            <p id="questionDeleteDescription">确认后，这道题将从题库移除，同时删除本题修订历史，已独立归档的试卷不受影响。</p>
                            <p data-impact-changed class="hidden font-medium text-amber-800 dark:text-amber-300">删题影响已变化，请核对更新后的内容。</p>
                            <p data-impact-summary></p>
                            <ul data-impact-papers class="space-y-2"></ul>
                        </div>
                        <div class="flex shrink-0 justify-end gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-700">
                            <button type="button" data-modal-close class="glass-btn min-h-[44px] px-4 py-2 text-sm">取消</button>
                            <button type="button" data-confirm-delete class="glass-btn-danger min-h-[44px] px-4 py-2 text-sm">确认删除</button>
                        </div>
                    </div>`;
                if (impact.seq_num != null) {
                    modal.querySelector('h2').textContent = `删除题库第 ${impact.seq_num} 题`;
                }
                modal.querySelector('[data-impact-changed]').classList.toggle('hidden', !changed);
                modal.querySelector('[data-impact-summary]').textContent =
                    `影响 ${impact.papers.length} 份已保存试卷，${impact.referencing_question_count} 道题引用此题（共 ${impact.reference_count} 处）。`;
                const list = modal.querySelector('[data-impact-papers]');
                impact.papers.forEach(paper => {
                    const item = document.createElement('li');
                    item.className = 'break-words rounded-lg bg-slate-100 px-3 py-2 dark:bg-slate-800';
                    const title = document.createElement('strong');
                    title.textContent = paper.title || '未命名试卷';
                    const details = document.createElement('div');
                    const questions = paper.questions.map(({number, position, score}) =>
                        `${number == null ? `卷内条目 ${position}` : `第 ${number} 题`}（${score} 分）`
                    );
                    const total = paper.total_before == null ? `${paper.total_after}` : `${paper.total_before} → ${paper.total_after}`;
                    details.textContent = `移除${questions.join('、')}，总分 ${total} 分。`;
                    item.append(title, details);
                    list.append(item);
                });
                const finish = confirmed => {
                    window.MathBankModal.close(modal);
                    modal.remove();
                    resolve(confirmed);
                };
                modal.querySelector('[data-modal-close]').onclick = () => finish(false);
                modal.querySelector('[data-confirm-delete]').onclick = () => finish(true);
                document.body.append(modal);
                window.MathBankModal.open(modal, {onEscape: () => finish(false), returnFocus: () => trigger});
            });
        }

        async function loadQuestionDeleteImpact(endpoint) {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), MathBankTimeouts.QUERY_MS);
            try {
                const response = await fetch(`${endpoint}/delete-impact`, {signal: controller.signal});
                const impact = await response.json();
                if (!response.ok) throw new Error(impact.detail || '删题影响查询失败');
                return impact;
            } finally {
                clearTimeout(timeout);
            }
        }

        let questionDeletionPending = false;
        async function deleteQuestion(id) {
            if (questionDeletionPending || blockEditorSessionChangeWhileSaving()) return;
            questionDeletionPending = true;
            const endpoint = `/api/questions/${id}`;
            const trigger = document.activeElement;
            let changed = false;
            try {
                while (true) {
                    const impact = await loadQuestionDeleteImpact(endpoint);
                    if (!await confirmQuestionDeletion(impact, trigger, changed)) return;
                    if (blockEditorSessionChangeWhileSaving()) return;

                    const response = await fetch(endpoint, {
                        method: 'DELETE',
                        headers: {'X-Question-Delete-Revision': impact.revision},
                    });
                    if (response.status === 409) {
                        changed = true;
                        continue;
                    }
                    const data = await response.json();
                    if (!response.ok || data.status !== 'success') {
                        throw new Error(data.detail || data.message || '删除请求失败');
                    }
                    showToast('题目已成功删除！');
                    if (EditorState.questionId === id) {
                        startNewQuestion();
                    } else {
                        loadQuestions();
                        loadCategories();
                    }
                    refreshRelatedDropdown(undefined, {refreshAfterDelete: true});
                    return;
                }
            } catch (error) {
                showToast(`删题操作失败：${error.message}`, 'error');
            } finally {
                questionDeletionPending = false;
            }
        }

        // Toggle Paper Analysis reveal
        function togglePaperAnalysis() {
            const content = document.getElementById('paperAnalysisContent');
            const icon = document.getElementById('analysisIcon');
            const text = document.getElementById('analysisText');
            const copyBtn = document.getElementById('copyAnalysisBtn');
            
            if (content.classList.contains('hidden')) {
                content.classList.remove('hidden');
                icon.className = 'fa-solid fa-eye-slash';
                text.textContent = '隐藏解析';
                if (copyBtn) copyBtn.classList.remove('hidden');
            } else {
                content.classList.add('hidden');
                icon.className = 'fa-solid fa-eye';
                text.textContent = '查看解析';
                if (copyBtn) copyBtn.classList.add('hidden');
            }
        }
