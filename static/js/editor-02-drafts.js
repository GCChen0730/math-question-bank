        // ==========================================
        //         LOCALSTORAGE DRAFTS SYSTEM
        // ==========================================

        function getLocalStorageDrafts() {
            try {
                return JSON.parse(localStorage.getItem('mathbank_local_drafts')) || [];
            } catch(e) {
                return [];
            }
        }

        function setLocalStorageDrafts(drafts) {
            localStorage.setItem('mathbank_local_drafts', JSON.stringify(drafts));
        }

        function updateDraftCountBadge() {
            const drafts = getLocalStorageDrafts();
            const badge = document.getElementById('draftCount');
            if (badge) {
                badge.textContent = drafts.length;
            }
        }

        function saveCurrentToDrafts() {
            if (window.blockEditorSessionChangeWhileSaving && window.blockEditorSessionChangeWhileSaving()) {
                return false;
            }
            if (typeof window.syncEditorImageReferences === 'function') window.syncEditorImageReferences();
            const content = document.getElementById('editContent').value;
            const qtype = document.getElementById('editQType').value;
            const compulsory = document.getElementById('editCompulsory').value;
            const chapter = document.getElementById('editChapter').value;
            const knowledge = document.getElementById('editKnowledge').value;
            const difficulty = document.getElementById('editDifficulty').value;
            const source = document.getElementById('editSource').value;
            const answerMarkdown = document.getElementById('editAnswerMarkdown').value;
            const review = document.getElementById('editReview').value;
            const tags = document.getElementById('editTags') ? document.getElementById('editTags').value.trim() : '';
            const previousDraft = getLocalStorageDrafts().find(item => item.id === EditorState.draftId) || {};
            
            const draft = {
                id: EditorState.draftId || ('draft-' + Date.now()),
                content: content,
                question_type: qtype,
                category_compulsory: compulsory,
                category_chapter: chapter,
                category_knowledge: knowledge,
                knowledge_points: KnowledgePointState.snapshot(),
                sub_knowledge: getEditorSubKnowledge(),
                version_code: window.activeCurriculumVersion || '',
                sub_knowledge_by_version: {
                    ...(previousDraft.sub_knowledge_by_version || {}),
                    ...editorSubKnowledgeVersionSnapshot()
                },
                classification_by_version: {...(previousDraft.classification_by_version || {}), ...editorClassificationVersionSnapshot()},
                saved_question_id: EditorState.questionId || null,
                revision: EditorState.revision,
                saved_question_created_at: EditorState.createdAt,
                related_question_id: document.getElementById('editRelatedQuestion').value,
                saved_sub_knowledge_by_version: previousDraft.saved_sub_knowledge_by_version || originalQuestionState?.sub_knowledge_by_version || {},
                difficulty: difficulty,
                source: source,
                answer_markdown: answerMarkdown,
                review: review,
                tags: tags,
                image_paths: typeof window.editorAssetReferences === 'function'
                    ? window.editorAssetReferences() : Array.from(new Set([
                    ...uploadedImages,
                    ...(typeof uploadedAnswerImages !== 'undefined' ? uploadedAnswerImages : []),
                    ...TikzState.referencePaths()
                ])),
                tikz_code: TikzState.contentAssets[0]
                    ? TikzState.contentAssets[0].tikz_code
                    : '',
                tikz_reference_image_path: TikzState.contentAssets[0]
                    ? (TikzState.contentAssets[0].reference_image_path || '')
                    : '',
                content_tikz_assets: TikzState.contentAssets,
                answer_tikz_assets: TikzState.answerAssets,
                figure_align: FigureLayoutState.align,
                figure_size: FigureLayoutState.size,
                image_layouts: JSON.parse(JSON.stringify(FigureLayoutState.imageLayouts || {})),
                figure_align_custom: FigureLayoutState.customAlign,
                isDraft: true,
                updated_at: new Date().toISOString()
            };
            
            let drafts = getLocalStorageDrafts();
            const index = drafts.findIndex(d => d.id === draft.id);
            if (index > -1) {
                drafts[index] = draft;
            } else {
                drafts.unshift(draft);
            }
            
            setLocalStorageDrafts(drafts);
            EditorState.setDraftId(draft.id);
            
            // Backup the new draft state as the "original state" so the editor is no longer modified
            backupEditorState(EditorState.questionId, draft.id);
            
            updateDraftCountBadge();
            showToast('已暂存至草稿箱！');
            
            // Reload drafts if active
            if (activeSidebarTab === 'drafts') {
                loadDrafts();
            }
        }

        function selectDraft(draft) {
            if (window.blockEditorSessionChangeWhileSaving && window.blockEditorSessionChangeWhileSaving()) {
                return;
            }
            if (typeof window.invalidatePendingQuestionDetailLoad === 'function') {
                window.invalidatePendingQuestionDetailLoad();
            }
            if (draft.saved_question_id) {
                EditorState.useQuestion({id: draft.saved_question_id, revision: draft.revision,
                    created_at: draft.saved_question_created_at || draft.created_at});
                EditorState.setDraftId(draft.id);
            } else EditorState.useDraft(draft);
            
            // Populate form fields
            document.getElementById('editContent').value = draft.content || '';
            setEditorMetadataValue(document.getElementById('editQType'), draft.question_type || 'single_choice');
            setEditorMetadataValue(document.getElementById('editDifficulty'), draft.difficulty || 'easy_error');
            document.getElementById('editSource').value = draft.source || '';
            document.getElementById('editAnswerMarkdown').value = draft.answer_markdown || '';
            document.getElementById('editReview').value = draft.review || '';
            if (document.getElementById('editTags')) {
                document.getElementById('editTags').value = draft.tags || '';
            }
            
            // Load cascading categories
            const compSelect = document.getElementById('editCompulsory');
            const chapSelect = document.getElementById('editChapter');
            const knowSelect = document.getElementById('editKnowledge');
            
            // Reset dropdowns
            compSelect.value = '';
            compSelect.onchange();
            
            const classification = draftClassification(draft);
            if (classification.category_compulsory) {
                setEditorMetadataValue(compSelect, classification.category_compulsory);
                compSelect.onchange();
                if (classification.category_chapter) {
                    setEditorMetadataValue(chapSelect, classification.category_chapter);
                    chapSelect.onchange();
                    if (classification.category_knowledge) {
                        setEditorMetadataValue(knowSelect, classification.category_knowledge);
                    }
                }
            }
            hydrateEditorSubKnowledge(draft, true);
            KnowledgePointState.hydrate(draft.knowledge_points || []);
            
            // Load images
            const allDraftImages = Array.isArray(draft.image_paths)
                ? draft.image_paths.map(path => window.MathBankSafe.safeImageUrl(path)).filter(Boolean)
                : [];
            uploadedAnswerImages = typeof window.collectAnswerImagePaths === 'function'
                ? window.collectAnswerImagePaths(draft.answer_markdown || '')
                : [];
            uploadedImages = window.MathBankImageAssets.withoutReviewOnly(
                allDraftImages, draft.content, draft.answer_markdown, draft.review
            ).filter(path => !uploadedAnswerImages.includes(path));
            window.hydrateTikzState(draft);
            FigureLayoutState.hydrate(draft);
            const hiddenTikzReferencePaths = new Set(TikzState.referencePaths());
            uploadedImages = uploadedImages.filter(path => !hiddenTikzReferencePaths.has(path));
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
            
            // Update preview and side panels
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
            renderEditorPaperMeta();
            
            document.getElementById('editorTitle').textContent = `编辑草稿 - 暂存中`;
            
            // Restore one stable association target without downloading the bank.
            if (typeof refreshRelatedDropdown === 'function') {
                refreshRelatedDropdown(draft.related_question_id || '', {expectedValue: ''});
            }

            // Backup draft state
            backupEditorState(EditorState.questionId, draft.id);
            setQuestionDetailEditAvailability(true);
            
            // Active highlighting in sidebar drafts list
            if (activeSidebarTab === 'drafts') {
                highlightActiveDraftCard(draft.id);
            }
        }

        function highlightActiveDraftCard(id) {
            const cards = document.querySelectorAll('#questionsList > div');
            cards.forEach(c => {
                if (c.getAttribute('data-draft-id') === id) {
                    c.className = "p-3.5 mx-1.5 rounded-xl border glass-card bg-white cursor-pointer transition-all duration-200 shadow-md ring-2 ring-emerald-100 border-emerald-500 flex flex-col space-y-2 select-none group relative";
                } else {
                    c.className = "p-3.5 mx-1.5 rounded-xl border glass-card hover:bg-white cursor-pointer transition-all duration-200 shadow-sm flex flex-col space-y-2 select-none group relative border-slate-200";
                }
            });
        }

        function loadDrafts() {
            cancelPendingSidebarSearch();
            invalidatePendingBankQuestions();
            if (typeof updateBankFilterSummary === 'function') updateBankFilterSummary();
            const qListContainer = document.getElementById('questionsList');
            const q = document.getElementById('searchInput').value.trim().toLowerCase();
            const qtype = document.getElementById('filterType').value;
            const difficulty = document.getElementById('filterDifficulty').value;
            const compulsory = document.getElementById('filterCompulsory').value;
            const chapter = document.getElementById('filterChapter').value;
            const knowledge = document.getElementById('filterKnowledge')?.value || '';
            const source = document.getElementById('filterSource') ? document.getElementById('filterSource').value.trim().toLowerCase() : '';
            
            let drafts = getLocalStorageDrafts();
            
            // Filter by type
            if (qtype) {
                drafts = drafts.filter(item => item.question_type === qtype);
            }
            
            // Filter by difficulty
            if (difficulty) {
                drafts = drafts.filter(item => item.difficulty === difficulty);
            }
            
            // One complete path must satisfy the cascade; never combine fields
            // from the original location and a different subdivision.
            drafts = drafts.filter(item => {
                const classification = draftClassification(item);
                return matchesQuestionCurriculumFilters({...item,
                    category_compulsory: classification.category_compulsory || '',
                    category_chapter: classification.category_chapter || '',
                    category_knowledge: classification.category_knowledge || ''},
                    {compulsory, chapter, knowledge}, subKnowledgeForDraft(item));
            });
            drafts = drafts.filter(item => KnowledgePointState.matches(item.knowledge_points || [], KnowledgePointState.filter('bank')));

            const quality = document.getElementById('filterQuality')?.value;
            if (quality) drafts = drafts.filter(item => {
                if (quality === 'missing_answer') return !String(item.answer_markdown || '').trim();
                if (quality === 'missing_source') return !String(item.source || '').trim();
                const points = Array.isArray(item.knowledge_points) ? item.knowledge_points : [];
                if (quality === 'suggested_points') return points.some(p => p?.status === 'suggested');
                return !points.some(p => p?.role === 'main' && p.status === 'confirmed');
            });

            // Filter by source
            if (source) {
                drafts = drafts.filter(item => (item.source || '').toLowerCase().includes(source));
            }
            
            // Search filter for drafts
            if (q) {
                drafts = drafts.filter(item => {
                    return (item.content || '').toLowerCase().includes(q) ||
                           (item.source || '').toLowerCase().includes(q) ||
                           (item.category_chapter || '').toLowerCase().includes(q) ||
                           (item.review || '').toLowerCase().includes(q) ||
                           (item.tags || '').toLowerCase().includes(q);
                });
            }
            
            const searchRules = getBankSearchRules();
            if (searchRules.length) {
                drafts = drafts.filter(item => searchRules.every(({field, operator, keyword}) => {
                    const fields = field === 'all' ? ['content', 'answer_markdown', 'review', 'source', 'tags'] : [field];
                    const needle = keyword.toLowerCase();
                    const match = fields.some(key => {
                        const value = String(item[key] || '');
                        if (!value.toLowerCase().includes(needle)) return false;
                        if (key === 'source' || key === 'tags') return true;
                        const visible = window.MathBankImageAssets.spans(value).reverse().reduce((text, {start, end}) =>
                            text.slice(0, start) + ' '.repeat(end - start) + text.slice(end), value);
                        return visible.toLowerCase().includes(needle);
                    });
                    return operator === 'include' ? match : !match;
                }));
            }

            // Sort Drafts by time (updated_at)
            const sortOrder = document.getElementById('filterSort') ? document.getElementById('filterSort').value : 'desc';
            drafts.sort((a, b) => {
                let dateA = a.updated_at ? new Date(a.updated_at).getTime() : 0;
                let dateB = b.updated_at ? new Date(b.updated_at).getTime() : 0;
                
                if (!dateA && a.id && String(a.id).startsWith('draft-')) {
                    const parts = String(a.id).split('-');
                    if (parts.length > 1) {
                        dateA = parseInt(parts[1], 10) || 0;
                    }
                }
                if (!dateB && b.id && String(b.id).startsWith('draft-')) {
                    const parts = String(b.id).split('-');
                    if (parts.length > 1) {
                        dateB = parseInt(parts[1], 10) || 0;
                    }
                }
                
                if (dateA !== dateB) {
                    return sortOrder === 'asc' ? dateA - dateB : dateB - dateA;
                }
                return sortOrder === 'asc' ? String(a.id).localeCompare(String(b.id)) : String(b.id).localeCompare(String(a.id));
            });

            const totalItems = drafts.length;
            const totalPages = Math.ceil(totalItems / PAGE_LIMIT) || 1;
            if (currentDraftPage > totalPages) {
                currentDraftPage = totalPages;
            }
            if (currentDraftPage < 1) {
                currentDraftPage = 1;
            }
            
            qListContainer.innerHTML = '';
            
            if (totalItems === 0) {
                qListContainer.innerHTML = `
                    <div class="ui-state ui-state-empty bank-list-state">
                        <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-box-open"></i></span>
                        <strong class="ui-state-title">草稿箱空空如也</strong>
                        <span class="ui-state-description">编辑题目时保存的草稿会显示在这里。</span>
                    </div>`;
                renderSidebarPagination(0, 1, 'drafts');
                return;
            }
            
            const pageItems = drafts.slice((currentDraftPage - 1) * PAGE_LIMIT, currentDraftPage * PAGE_LIMIT);
            
            pageItems.forEach(item => {
                const difficultyBadge = getDifficultyBadge(item.difficulty);
                const typeText = getTypeText(item.question_type);
                
                const itemCard = document.createElement('div');
                itemCard.setAttribute('data-draft-id', item.id);
                
                const isActive = EditorState.draftId === item.id;
                itemCard.className = `p-3.5 mx-1.5 rounded-xl border glass-card hover:bg-white cursor-pointer transition-all duration-200 shadow-sm flex flex-col space-y-2 select-none group relative ${isActive ? 'border-emerald-500 bg-white ring-2 ring-emerald-100 shadow-md' : 'border-slate-200'}`;
                
                const cleanContent = parseMarkdownWithMath(item.content || '', item.image_layouts || {});
                
                let tagsHtml = '';
                if (item.tags) {
                    const tagList = item.tags.split(/[,，]+/).map(t => t.trim()).filter(t => t.length > 0);
                    if (tagList.length > 0) {
                        const displayTags = tagList.slice(0, 2);
                        const hiddenCount = tagList.length - 2;
                        
                        displayTags.forEach(tag => {
                            tagsHtml += `<span class="text-[9px] font-bold text-amber-600 bg-amber-50 border border-amber-300/60 px-1.5 py-0.5 rounded-full flex items-center space-x-0.5"><i class="fa-solid fa-tag text-[7px] text-amber-500 mr-0.5"></i><span class="max-w-[80px] truncate">${window.MathBankSafe.escapeText(tag)}</span></span>`;
                        });
                        
                        if (hiddenCount > 0) {
                            const fullTagsHtml = tagList.map(tag => `<span class="inline-flex items-center whitespace-nowrap"><i class="fa-solid fa-tag text-[7px] text-amber-500/80 mr-1"></i>${window.MathBankSafe.escapeText(tag)}</span>`).join('<span class="mx-1.5 text-amber-300/50">|</span>');
                            tagsHtml += `
                            <div class="relative flex items-center" onclick="event.stopPropagation()">
                                <span class="peer text-[9px] font-bold text-amber-600 bg-amber-100 border border-amber-300/60 px-1.5 py-0.5 rounded-full cursor-default flex items-center shadow-sm hover:bg-amber-200 transition-colors">+${hiddenCount}</span>
                                <div class="absolute top-full right-0 mt-1.5 w-max max-w-[220px] bg-amber-50 border border-amber-200/80 text-amber-800 text-[10px] px-2.5 py-1.5 rounded-lg shadow-md opacity-0 pointer-events-none peer-hover:opacity-100 transition-opacity duration-150 z-50 font-medium invisible peer-hover:visible">
                                    <div class="flex flex-wrap items-center leading-relaxed">
                                        ${fullTagsHtml}
                                    </div>
                                </div>
                            </div>`;
                        }
                    }
                }

                itemCard.innerHTML = `
                    <div class="flex items-start justify-between">
                        <span class="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 shrink-0 mt-0.5">草稿 • ${window.MathBankSafe.escapeText(typeText)}</span>
                        <div class="flex items-center gap-1.5 justify-end flex-wrap flex-1 ml-2">
                            ${tagsHtml}
                            ${difficultyBadge}
                            <!-- Delete Button -->
                            <button type="button" aria-label="删除草稿" class="delete-draft-btn text-slate-400 hover:text-red-500 p-0.5 rounded hover:bg-slate-100 transition-all opacity-0 group-hover:opacity-100" title="删除草稿">
                                <i class="fa-solid fa-trash-can text-[10px]"></i>
                            </button>
                        </div>
                    </div>
                    <div class="text-xs text-slate-700 leading-relaxed font-medium ${cleanContent.includes('choices-grid') ? 'question-choice-preview' : 'line-clamp-2'} card-formula-render">${cleanContent || '[未填题干]'}</div>
                    <div class="flex justify-between items-center text-[9px] text-slate-400 border-t pt-1.5">
                        <span class="truncate max-w-[120px] font-semibold text-emerald-600"><i class="fa-solid fa-box mr-0.5"></i>${window.MathBankSafe.escapeText(item.category_knowledge || item.category_chapter || '未分类')}</span>
                        <span class="font-mono text-slate-400">${window.MathBankSafe.escapeText(item.source ? item.source.substring(0, 12) : '草稿暂存')}</span>
                    </div>
                `;

                const deleteButton = itemCard.querySelector('.delete-draft-btn');
                if (deleteButton) {
                    deleteButton.addEventListener('click', (event) => {
                        event.stopPropagation();
                        deleteDraft(item.id);
                    });
                }
                
                // Render KaTeX inline for this card
                try {
                    renderMathInElement(itemCard.querySelector('.card-formula-render'), {
                        delimiters: [
                            {left: '$$', right: '$$', display: false},
                            {left: '$', right: '$', display: false},
                            {left: '\\(', right: '\\)', display: false},
                            {left: '\\[', right: '\\]', display: false}
                        ],
                        throwOnError: false
                    });
                } catch(e) {
                    console.error('KaTeX sidebar rendering error: ', e);
                }
                
                itemCard.onclick = () => {
                    checkAndSwitch(() => selectDraft(item));
                };
                
                qListContainer.appendChild(itemCard);
                adaptChoicesGridLayout(itemCard);
            });
            
            renderSidebarPagination(totalItems, currentDraftPage, 'drafts');
        }

        function deleteDraft(id) {
            if (window.blockEditorSessionChangeWhileSaving && window.blockEditorSessionChangeWhileSaving()) {
                return;
            }
            if (confirm('确认要删除这篇草稿吗？')) {
                let drafts = getLocalStorageDrafts();
                drafts = drafts.filter(d => d.id !== id);
                setLocalStorageDrafts(drafts);
                
                showToast('草稿已删除！');
                updateDraftCountBadge();
                
                if (EditorState.draftId === id) {
                    // Reset current draft state
                    EditorState.clearDraft();
                    startNewQuestionWithoutPrompt();
                }
                
                if (activeSidebarTab === 'drafts') {
                    loadDrafts();
                }
            }
        }

        function openStatsModal() {
            const modal = document.getElementById('statsModal');
            const triggerButton = document.getElementById('statsOpenBtn');
            if (triggerButton && triggerButton.disabled) return;
            const triggerButtonContent = triggerButton ? triggerButton.innerHTML : '';
            if (triggerButton) {
                triggerButton.disabled = true;
                triggerButton.setAttribute('aria-busy', 'true');
                triggerButton.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin" aria-hidden="true"></i><span>加载统计</span>';
            }
            
            // 🟢 先拉取并渲染数据，让弹窗内部 DOM 完全静态就绪后再显示弹窗，完美消除毛玻璃背景下的二次重绘闪烁冲突
            fetch('/api/stats')
                .then(r => r.json())
                .then(data => {
                    if (data.status === 'success') {
                        globalStatsData = data;
                        
                        // Render total counters
                        document.getElementById('statsTotalCount').textContent = data.total_count;
                        document.getElementById('statsNormalCount').textContent = data.normal_count;
                        document.getElementById('statsEasyErrorCount').textContent = data.easy_error_count;
                        document.getElementById('statsChallengeCount').textContent = data.challenge_count;
                        document.getElementById('statsQiangjiCount').textContent = data.qiangji_count;
                        
                        // Populate compulsory stages for stats query
                        populateStatsQueryCompulsory();
                        
                        // Set current local Year and Month
                        const now = new Date();
                        document.getElementById('statsYearSelect').value = now.getFullYear().toString();
                        document.getElementById('statsMonthSelect').value = (now.getMonth() + 1).toString();
                        
                        // Render increments calendar
                        renderStatsCalendar();
                        
                        // Reset query selections
                        document.getElementById('statsQueryCompulsory').value = '';
                        const chapSelect = document.getElementById('statsQueryChapter');
                        chapSelect.innerHTML = '<option value="">-- 先选择学段 --</option>';
                        chapSelect.disabled = true;
                        document.getElementById('statsQueryResultEmpty').classList.remove('hidden');
                        document.getElementById('statsQueryResultData').classList.add('hidden');
                        
                        // 数据和图表完全就绪，再顺滑滑入弹窗并淡化背景
                        document.body.classList.add('modal-active');
                        modal.classList.remove('hidden');
                        window.MathBankModal.open(modal, {
                            onEscape: closeStatsModal,
                            returnFocus: () => {
                                // The stats button inside More Tools is hidden when the menu closes.
                                const moreTools = document.querySelector('#headerMoreActions > summary');
                                return moreTools?.getClientRects().length ? moreTools : document.getElementById('appNavStats');
                            }
                        });
                        setTimeout(() => {
                            modal.classList.remove('opacity-0');
                            modal.querySelector('div').classList.remove('scale-95');
                            modal.querySelector('div').classList.add('scale-100');
                        }, 50);
                    } else {
                        showToast('获取统计大屏数据失败: ' + data.message, 'error');
                    }
                })
                .catch(err => {
                    showToast('请求统计数据出错: ' + err, 'error');
                })
                .finally(() => {
                    if (!triggerButton) return;
                    triggerButton.disabled = false;
                    triggerButton.removeAttribute('aria-busy');
                    triggerButton.innerHTML = triggerButtonContent;
                });
        }

        function closeStatsModal() {
            const modal = document.getElementById('statsModal');
            window.MathBankModal.close(modal);
            document.body.classList.remove('modal-active');
            
            modal.classList.add('opacity-0');
            modal.querySelector('div').classList.remove('scale-100');
            modal.querySelector('div').classList.add('scale-95');
            setTimeout(() => {
                modal.classList.add('hidden');
            }, 300);
        }

        function populateStatsQueryCompulsory() {
            const compSelect = document.getElementById('statsQueryCompulsory');
            compSelect.innerHTML = '<option value="">-- 选择学段 --</option>';
            if (globalStatsData && globalStatsData.compulsory_chapter_counts) {
                Object.keys(globalStatsData.compulsory_chapter_counts).forEach(comp => {
                    compSelect.innerHTML += `<option value="${window.MathBankSafe.escapeAttribute(comp)}">${window.MathBankSafe.escapeText(comp)}</option>`;
                });
            }
        }

        function onStatsQueryCompulsoryChange() {
            const compVal = document.getElementById('statsQueryCompulsory').value;
            const chapSelect = document.getElementById('statsQueryChapter');
            
            chapSelect.innerHTML = '<option value="">-- 选择章节 --</option>';
            document.getElementById('statsQueryResultEmpty').classList.remove('hidden');
            document.getElementById('statsQueryResultData').classList.add('hidden');
            
            if (compVal && globalStatsData && globalStatsData.compulsory_chapter_counts[compVal]) {
                chapSelect.disabled = false;
                Object.keys(globalStatsData.compulsory_chapter_counts[compVal]).forEach(chap => {
                    chapSelect.innerHTML += `<option value="${window.MathBankSafe.escapeAttribute(chap)}">${window.MathBankSafe.escapeText(chap)}</option>`;
                });
            } else {
                chapSelect.disabled = true;
            }
        }

        async function onStatsQueryChapterChange() {
            const compVal = document.getElementById('statsQueryCompulsory').value;
            const chapVal = document.getElementById('statsQueryChapter').value;
            
            const emptyPanel = document.getElementById('statsQueryResultEmpty');
            const dataPanel = document.getElementById('statsQueryResultData');
            
            if (!compVal || !chapVal) {
                emptyPanel.classList.remove('hidden');
                dataPanel.classList.add('hidden');
                return;
            }
            
            emptyPanel.classList.add('hidden');
            dataPanel.classList.remove('hidden');
            
            // Get count for selected chapter
            const count = globalStatsData.compulsory_chapter_counts[compVal][chapVal] || 0;
            document.getElementById('statsQueryCount').textContent = count;
            
            // Query local questions list to get knowledge point distributions
            const params = new URLSearchParams();
            params.append('compulsory', compVal);
            params.append('chapter', chapVal);
            
            const listContainer = document.getElementById('statsQueryKnowledgeList');
            listContainer.innerHTML = '<div class="text-[10px] text-slate-400 py-4 text-center"><i class="fa-solid fa-spinner animate-spin mr-1"></i>正在计算知识点分布...</div>';
            
            try {
                const response = await fetch(`/api/questions?${params.toString()}`);
                const questions = await response.json();
                
                // Group by knowledge
                const knowStats = {};
                questions.forEach(q => {
                    const know = q.category_knowledge || '未细分知识点';
                    knowStats[know] = (knowStats[know] || 0) + 1;
                });
                
                listContainer.innerHTML = '';
                if (Object.keys(knowStats).length === 0) {
                    listContainer.innerHTML = '<div class="text-[10px] text-slate-500 text-center py-4">本章暂无细分知识点</div>';
                } else {
                    Object.entries(knowStats).forEach(([know, knCount]) => {
                        const pct = Math.round((knCount / count) * 100);
                        listContainer.innerHTML += `
                            <div class="space-y-1 bg-slate-50/70 dark:bg-slate-800/50 p-2 rounded-lg border border-slate-100 dark:border-slate-700/60">
                                <div class="flex justify-between items-center text-[10px] font-semibold text-slate-700 dark:text-slate-200">
                                    <span class="truncate pr-2">${window.MathBankSafe.escapeText(know)}</span>
                                    <span class="font-mono text-slate-600 dark:text-slate-400 text-[10px]">${knCount} 题 (${pct}%)</span>
                                </div>
                                <div class="w-full bg-slate-200 dark:bg-slate-700 h-1.5 rounded-full overflow-hidden">
                                    <div class="bg-brand-500 h-1.5 rounded-full" style="width: ${pct}%"></div>
                                </div>
                            </div>
                        `;
                    });
                }
            } catch (err) {
                listContainer.innerHTML = '<div class="text-[10px] text-red-500 py-4 text-center">加载失败</div>';
            }
        }

        function renderStatsCalendar() {
            const year = parseInt(document.getElementById('statsYearSelect').value);
            const month = parseInt(document.getElementById('statsMonthSelect').value);
            const grid = document.getElementById('statsCalendarGrid');
            
            grid.innerHTML = '';
            
            // Get first day of month (0 = Sunday, 6 = Saturday)
            const firstDayIndex = new Date(year, month - 1, 1).getDay();
            // Get total days in month
            const daysInMonth = new Date(year, month, 0).getDate();
            
            // Pre-fill empty days for previous month alignment
            for (let i = 0; i < firstDayIndex; i++) {
                const emptyCell = document.createElement('div');
                emptyCell.className = "bg-slate-100/30 dark:bg-slate-800/20 rounded-lg border border-transparent";
                grid.appendChild(emptyCell);
            }
            
            // Daily additions data
            const dailyAdds = (globalStatsData && globalStatsData.daily_adds) ? globalStatsData.daily_adds : {};
            
            // Generate cells
            for (let day = 1; day <= daysInMonth; day++) {
                const dayCell = document.createElement('div');
                
                // Format YYYY-MM-DD
                const mStr = String(month).padStart(2, '0');
                const dStr = String(day).padStart(2, '0');
                const dateStr = `${year}-${mStr}-${dStr}`;
                
                const count = dailyAdds[dateStr] || 0;
                
                const isToday = (new Date().getFullYear() === year && new Date().getMonth() + 1 === month && new Date().getDate() === day);
                
                if (count > 0) {
                    dayCell.className = `p-1 bg-rose-50/80 dark:bg-rose-500/15 border border-rose-200/60 dark:border-rose-500/30 hover:bg-rose-100/80 dark:hover:bg-rose-500/25 rounded-lg flex flex-col justify-between items-center transition-all shadow-sm cursor-help select-none ${isToday ? 'ring-2 ring-rose-400 dark:ring-rose-400' : ''}`;
                    dayCell.title = `当天最终录入：${count} 道题目`;
                    dayCell.innerHTML = `
                        <span class="text-[10px] font-bold text-rose-800 dark:text-rose-200 ${isToday ? 'bg-rose-200 dark:bg-rose-500/30 px-1 py-0.5 rounded-md' : ''}">${day}</span>
                        <span class="text-[10px] font-extrabold text-rose-600 dark:text-rose-400 font-mono animate-[bounce_1.5s_infinite]">+${count}</span>
                    `;
                } else {
                    dayCell.className = `p-1 bg-white dark:bg-slate-900/50 border border-slate-200/40 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/60 rounded-lg flex flex-col justify-start items-center transition-all select-none ${isToday ? 'ring-2 ring-brand-500 border-brand-200 dark:ring-brand-500' : ''}`;
                    dayCell.innerHTML = `
                        <span class="text-[10px] font-medium text-slate-600 dark:text-slate-300 ${isToday ? 'bg-brand-100 dark:bg-brand-900/60 text-brand-700 dark:text-brand-200 px-1 py-0.5 rounded-md font-bold' : ''}">${day}</span>
                    `;
                }
                
                grid.appendChild(dayCell);
            }
            
            // Fill remaining grid spaces to keep calendar layout perfect
            const totalCellsUsed = firstDayIndex + daysInMonth;
            const remainingCells = 42 - totalCellsUsed;
            if (remainingCells > 0 && remainingCells < 7) {
                const limit = totalCellsUsed <= 35 ? 35 : 42;
                const pad = limit - totalCellsUsed;
                for (let i = 0; i < pad; i++) {
                    const emptyCell = document.createElement('div');
                    emptyCell.className = "bg-slate-100/30 dark:bg-slate-800/20 rounded-lg border border-transparent";
                    grid.appendChild(emptyCell);
                }
            } else {
                for (let i = 0; i < remainingCells; i++) {
                    const emptyCell = document.createElement('div');
                    emptyCell.className = "bg-slate-100/30 dark:bg-slate-800/20 rounded-lg border border-transparent";
                    grid.appendChild(emptyCell);
                }
            }
        }

        function populateCategoryDropdowns() {
            const compSelect = document.getElementById('editCompulsory');
            const chapSelect = document.getElementById('editChapter');
            const knowSelect = document.getElementById('editKnowledge');
            
            if (!compSelect || !chapSelect || !knowSelect) return;
            if (!categoryTree || typeof categoryTree !== 'object') {
                console.warn('[Security Shield] 分类数据未准备完毕，跳过编辑区分类级联填充');
                return;
            }
            
            // Backup selection values to prevent losing them during async reloads
            const selectedComp = compSelect.value;
            const selectedChap = chapSelect.value;
            const selectedKnow = knowSelect.value;
            
            // 1. Compulsory
            compSelect.innerHTML = '<option value="">-- 选择学段 --</option>';
            Object.keys(categoryTree).forEach(c => {
                compSelect.innerHTML += `<option value="${window.MathBankSafe.escapeAttribute(c)}">${window.MathBankSafe.escapeText(c)}</option>`;
            });
            
            compSelect.onchange = () => {
                const comp = compSelect.value;
                chapSelect.innerHTML = '<option value="">-- 选择章节 --</option>';
                knowSelect.innerHTML = '<option value="">-- 先选择章节 --</option>';
                knowSelect.disabled = true;
                
                if (comp && categoryTree[comp]) {
                    chapSelect.disabled = false;
                    Object.keys(categoryTree[comp]).forEach(ch => {
                        chapSelect.innerHTML += `<option value="${window.MathBankSafe.escapeAttribute(ch)}">${window.MathBankSafe.escapeText(ch)}</option>`;
                    });
                } else {
                    chapSelect.disabled = true;
                }
                renderKnowledgePointPicker('edit');
            };
            
            chapSelect.onchange = () => {
                const comp = compSelect.value;
                const chap = chapSelect.value;
                knowSelect.innerHTML = '<option value="">-- 选择小节 (可不选，默认整章) --</option>';
                
                if (comp && chap && Array.isArray(categoryTree[comp]?.[chap])) {
                    knowSelect.disabled = false;
                    categoryTree[comp][chap].forEach(k => {
                        knowSelect.innerHTML += `<option value="${window.MathBankSafe.escapeAttribute(k)}">${window.MathBankSafe.escapeText(k)}</option>`;
                    });
                } else {
                    knowSelect.disabled = !(comp && chap);
                }
                renderKnowledgePointPicker('edit');
            };

            // Retain historical classifications exactly, including a chapter
            // name stored as knowledge, even when absent from today's directory.
            if (selectedComp) {
                setEditorMetadataValue(compSelect, selectedComp);
                compSelect.onchange();
                if (selectedChap) {
                    setEditorMetadataValue(chapSelect, selectedChap);
                    chapSelect.disabled = false;
                    chapSelect.onchange();
                    if (selectedKnow) setEditorMetadataValue(knowSelect, selectedKnow);
                }
            }
            renderSubKnowledgeOptions('edit');
            knowSelect.onchange = () => renderKnowledgePointPicker('edit');
            renderKnowledgePointPicker('edit');
        }

        // Populate Categories in Filters
        function populateFilterDropdowns() {
            const compSelect = document.getElementById('filterCompulsory');
            const chapSelect = document.getElementById('filterChapter');
            const knowSelect = document.getElementById('filterKnowledge');
            if (!compSelect || !chapSelect || !knowSelect || !categoryTree || typeof categoryTree !== 'object') return;
            const previous = [compSelect.value, chapSelect.value, knowSelect.value];
            function fill(select, values, placeholder, selected = '') {
                select.innerHTML = '<option value="">' + placeholder + '</option>' + values.map(value =>
                    `<option value="${window.MathBankSafe.escapeAttribute(value)}">${window.MathBankSafe.escapeText(value)}</option>`).join('');
                select.value = values.includes(selected) ? selected : '';
            }
            function fillKnowledge(selected = '') {
                const values = categoryTree[compSelect.value]?.[chapSelect.value];
                fill(knowSelect, Array.isArray(values) ? values : [], chapSelect.value ? '所有小节' : '先选择章节', selected);
                knowSelect.disabled = !Array.isArray(values);
                knowSelect.classList.remove('hidden');
            }
            function fillChapters(chapter = '', knowledge = '') {
                const chapters = categoryTree[compSelect.value];
                fill(chapSelect, chapters ? Object.keys(chapters) : [], chapters ? '所有章节' : '先选择学段', chapter);
                chapSelect.disabled = !chapters;
                chapSelect.classList.remove('hidden');
                fillKnowledge(knowledge);
            }
            function reload() {
                currentBankPage = 1;
                currentDraftPage = 1;
                updateBankFilterSummary();
                renderKnowledgePointPicker('bank');
                if (activeSidebarTab === 'bank') loadQuestions();
                else loadDrafts();
            }
            fill(compSelect, Object.keys(categoryTree), '所有学段', previous[0]);
            fillChapters(previous[1], previous[2]);
            compSelect.onchange = () => { fillChapters(); renderSubKnowledgeOptions('filter', []); reload(); };
            chapSelect.onchange = () => { fillKnowledge(); renderSubKnowledgeOptions('filter', []); reload(); };
            knowSelect.onchange = () => { renderSubKnowledgeOptions('filter', []); reload(); };
            const mode = document.getElementById('filterSubKnowledgeMode');
            if (mode) mode.onchange = reload;
            renderSubKnowledgeOptions('filter');
            renderKnowledgePointPicker('bank');
            updateBankFilterSummary();
        }

        // Load and List Saved Questions
        function loadQuestions(retryCount = 0) {
            // Explicit filters, paging and refreshes supersede a queued keyword.
            cancelPendingSidebarSearch();
            if (typeof updateBankFilterSummary === 'function') updateBankFilterSummary();
            const loadSequence = ++bankQuestionsLoadSequence;
            if (bankQuestionsRetryTimer) {
                clearTimeout(bankQuestionsRetryTimer);
                bankQuestionsRetryTimer = null;
            }
            if (bankQuestionsLoadController) {
                bankQuestionsLoadController.abort();
            }
            const requestController = typeof AbortController !== 'undefined'
                ? new AbortController()
                : null;
            bankQuestionsLoadController = requestController;

            const q = document.getElementById('searchInput').value;
            const qtype = document.getElementById('filterType').value;
            const difficulty = document.getElementById('filterDifficulty').value;
            const compulsory = document.getElementById('filterCompulsory').value;
            const chapter = document.getElementById('filterChapter').value;
            const knowledge = document.getElementById('filterKnowledge')?.value || '';
            const source = document.getElementById('filterSource') ? document.getElementById('filterSource').value : '';
            const sortOrder = document.getElementById('filterSort') ? document.getElementById('filterSort').value : 'desc';
            const requestedPage = Math.max(1, currentBankPage);
            
            const params = new URLSearchParams();
            if (q) params.append('q', q);
            getBankSearchRules().forEach(({field, operator, keyword}) =>
                params.append('search_rule', JSON.stringify({field, operator, keyword})));
            if (qtype) params.append('qtype', qtype);
            if (difficulty) params.append('difficulty', difficulty);
            if (compulsory) params.append('compulsory', compulsory);
            if (chapter) params.append('chapter', chapter);
            if (knowledge) params.append('knowledge', knowledge);
            KnowledgePointState.appendParams(params, KnowledgePointState.filter('bank'));
            const quality = document.getElementById('filterQuality')?.value;
            if (quality) params.append('quality', quality);
            if (source) params.append('source', source);
            params.append('page', String(requestedPage));
            params.append('page_size', String(PAGE_LIMIT));
            params.append('sort', sortOrder === 'asc' ? 'asc' : 'desc');
            
            const qListContainer = document.getElementById('questionsList');
            if (!qListContainer) return;
            qListContainer.setAttribute('aria-busy', 'true');
            const fetchOptions = requestController ? { signal: requestController.signal } : undefined;
            
            fetch(`/api/questions?${params.toString()}`, fetchOptions)
                .then(r => {
                    if (!r.ok) {
                        throw new Error(`HTTP 状态码异常: ${r.status}`);
                    }
                    return r.json();
                })
                .then(payload => {
                    if (loadSequence !== bankQuestionsLoadSequence) return;
                    if (!payload || !Array.isArray(payload.items)) {
                        throw new Error('题库分页响应格式无效');
                    }

                    const questions = payload.items;
                    const parsedTotal = Number(payload.total);
                    const totalItems = Number.isFinite(parsedTotal) && parsedTotal >= 0 ? parsedTotal : 0;
                    const parsedTotalPages = Number(payload.total_pages);
                    const totalPages = Number.isFinite(parsedTotalPages) && parsedTotalPages > 0
                        ? parsedTotalPages
                        : Math.max(1, Math.ceil(totalItems / PAGE_LIMIT));
                    const parsedResponsePage = Number(payload.page);
                    const responsePage = Number.isFinite(parsedResponsePage) && parsedResponsePage > 0
                        ? parsedResponsePage
                        : requestedPage;

                    currentBankPage = Math.min(responsePage, totalPages);
                    qListContainer.innerHTML = '';
                    const shouldAutoSelectFirstQuestion = !window.__preserveNewQuestionEditor &&
                        !EditorState.questionId &&
                        questions.length > 0 && !isEditorModified();
                    
                    if (totalItems === 0) {
                        qListContainer.innerHTML = `
                            <div class="ui-state ui-state-empty bank-list-state">
                                <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-box-open"></i></span>
                                <strong class="ui-state-title">未找到匹配题目</strong>
                                <span class="ui-state-description">请调整搜索词或筛选条件后重试。</span>
                            </div>`;
                        renderSidebarPagination(0, 1, 'bank');
                        return;
                    }
                    
                    questions.forEach(item => {
                        // Create card element
                        const difficultyBadge = getDifficultyBadge(item.difficulty);
                        const typeText = getTypeText(item.question_type);
                        
                        const itemCard = document.createElement('div');
                        itemCard.className = `question-card bank-question-card p-3.5 mx-1.5 flex flex-col space-y-2 select-none group relative ${EditorState.questionId === item.id ? 'active' : ''}`;
                        itemCard.dataset.id = item.id;
                        
                        const cleanContent = parseMarkdownWithMath(item.content || '', item.image_layouts || {});
                        
                        let tagsHtml = '';
                        if (item.tags) {
                            const tagList = item.tags.split(/[,，]+/).map(t => t.trim()).filter(t => t.length > 0);
                            if (tagList.length > 0) {
                                const displayTags = tagList.slice(0, 2);
                                const hiddenCount = tagList.length - 2;
                                
                                displayTags.forEach(tag => {
                                    tagsHtml += `<span class="text-[9px] font-bold text-amber-600 bg-amber-50 border border-amber-300/60 px-1.5 py-0.5 rounded-full flex items-center space-x-0.5"><i class="fa-solid fa-tag text-[7px] text-amber-500 mr-0.5"></i><span class="max-w-[80px] truncate">${window.MathBankSafe.escapeText(tag)}</span></span>`;
                                });
                                
                                if (hiddenCount > 0) {
                                    const fullTagsHtml = tagList.map(tag => `<span class="inline-flex items-center whitespace-nowrap"><i class="fa-solid fa-tag text-[7px] text-amber-500/80 mr-1"></i>${window.MathBankSafe.escapeText(tag)}</span>`).join('<span class="mx-1.5 text-amber-300/50">|</span>');
                                    tagsHtml += `
                                    <div class="relative flex items-center" onclick="event.stopPropagation()">
                                        <span class="peer text-[9px] font-bold text-amber-600 bg-amber-100 border border-amber-300/60 px-1.5 py-0.5 rounded-full cursor-default flex items-center shadow-sm hover:bg-amber-200 transition-colors">+${hiddenCount}</span>
                                        <div class="absolute top-full right-0 mt-1.5 w-max max-w-[220px] bg-amber-50 border border-amber-200/80 text-amber-800 text-[10px] px-2.5 py-1.5 rounded-lg shadow-md opacity-0 pointer-events-none peer-hover:opacity-100 transition-opacity duration-150 z-50 font-medium invisible peer-hover:visible">
                                            <div class="flex flex-wrap items-center leading-relaxed">
                                                ${fullTagsHtml}
                                            </div>
                                        </div>
                                    </div>`;
                                }
                            }
                        }

                        itemCard.innerHTML = `
                            <div class="bank-question-card-header flex items-start justify-between">
                                <span class="bank-question-type text-[10px] font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-500 shrink-0 mt-0.5">${window.MathBankSafe.escapeText(typeText)}</span>
                                <div class="bank-question-badges flex items-center gap-1.5 justify-end flex-wrap flex-1 ml-2">
                                    <div class="bank-question-tags">${tagsHtml}</div>
                                    ${difficultyBadge}
                                    <span class="text-[10px] font-extrabold px-1.5 py-0.5 rounded bg-brand-50 text-brand-600 shadow-sm">#${window.MathBankSafe.escapeText(item.seq_num)}</span>
                                    <!-- Delete Button -->
                                    <button type="button" aria-label="删除题目" onclick="event.stopPropagation(); deleteQuestion(${item.id})" class="text-slate-400 hover:text-red-500 p-0.5 rounded hover:bg-slate-100 transition-all opacity-0 group-hover:opacity-100" title="删除">
                                        <i class="fa-solid fa-trash-can text-[10px]"></i>
                                    </button>
                                </div>
                            </div>
                            <div class="bank-question-excerpt text-xs text-slate-700 leading-relaxed font-medium ${cleanContent.includes('choices-grid') ? 'question-choice-preview' : 'line-clamp-2'} card-formula-render">${cleanContent || '[空白题干]'}</div>
                            <div class="bank-question-meta flex justify-between items-center text-[9px] text-slate-400 border-t pt-1.5">
                                <span class="truncate max-w-[120px] font-semibold"><i class="fa-solid fa-folder-open mr-0.5"></i>${window.MathBankSafe.escapeText(item.category_knowledge || item.category_chapter || '未分类')}</span>
                                <span class="font-mono text-slate-400">${window.MathBankSafe.escapeText(item.source ? item.source.substring(0, 12) : '本地录入')}</span>
                                <time class="bank-question-time" title="录入于 ${window.MathBankSafe.escapeText(formatChineseDate(item.created_at))}">${window.MathBankSafe.escapeText(String(item.created_at || '').slice(0, 10))}</time>
                            </div>
                        `;
                        
                        renderKnowledgePointBadges(itemCard, item.knowledge_points || [], KnowledgePointState.filter('bank'), true);
                        // Render KaTeX inline for this card
                        try {
                            renderMathInElement(itemCard.querySelector('.card-formula-render'), {
                                delimiters: [
                                    {left: '$$', right: '$$', display: false},
                                    {left: '$', right: '$', display: false},
                                    {left: '\\(', right: '\\)', display: false},
                                    {left: '\\[', right: '\\]', display: false}
                                ],
                                throwOnError: false
                            });
                        } catch(e) {
                            console.error('KaTeX sidebar rendering error: ', e);
                        }
                        
                        itemCard.onclick = () => {
                            checkAndSwitch(() => selectQuestion(item));
                        };
                        
                        qListContainer.appendChild(itemCard);
                        adaptChoicesGridLayout(itemCard);
                    });

                    if (shouldAutoSelectFirstQuestion) {
                        // Initial list hydration is background work, not a
                        // user selection; avoid showing a success toast on
                        // every page refresh while keeping the first preview.
                        selectQuestion(questions[0], { silent: true });
                    }
                    
                    renderSidebarPagination(totalItems, currentBankPage, 'bank');
                })
                .catch(err => {
                    if ((err && err.name === 'AbortError') || loadSequence !== bankQuestionsLoadSequence) {
                        return;
                    }
                    console.error('加载题库列表发生异常:', err);
                    if (retryCount < 3) {
                        console.warn(`[Auto-Retry] 正在尝试第 ${retryCount + 1} 次自适应重新加载题库数据...`);
                        bankQuestionsRetryTimer = setTimeout(() => {
                            if (loadSequence === bankQuestionsLoadSequence) {
                                loadQuestions(retryCount + 1);
                            }
                        }, 1500);
                    } else {
                        qListContainer.innerHTML = `
                            <div class="ui-state ui-state-error bank-list-state" role="alert">
                                <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-triangle-exclamation"></i></span>
                                <strong class="ui-state-title">获取题库列表失败</strong>
                                <span class="ui-state-description">后台服务正在启动或连接超时</span>
                                <button onclick="loadQuestions()" class="ui-state-action inline-flex items-center space-x-1 cursor-pointer">
                                    <i class="fa-solid fa-arrows-rotate"></i><span>重新加载</span>
                                </button>
                            </div>`;
                        renderSidebarPagination(0, 1, 'bank');
                        showToast('系统正在连接或初始化后台，加载题库失败，请稍后刷新重试', 'error');
                    }
                })
                .finally(() => {
                    if (loadSequence !== bankQuestionsLoadSequence) return;
                    if (window.__preserveNewQuestionEditor) {
                        window.__preserveNewQuestionEditor = false;
                    }
                    qListContainer.removeAttribute('aria-busy');
                    if (bankQuestionsLoadController === requestController) {
                        bankQuestionsLoadController = null;
                    }
                });
        }
