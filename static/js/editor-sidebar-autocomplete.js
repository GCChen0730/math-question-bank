// Sidebar question-source autocomplete filter.
// Loaded after editor.js; shares its global lexical scope.

        // ==========================================
        // SIDEBAR QUESTION SOURCE AUTOCOMPLETE FILTER
        // ==========================================
        function setupSourceFilterAutocomplete() {
            const sourceInput = document.getElementById('filterSource');
            const suggestionsDiv = document.getElementById('filterSourceSuggestions');
            const toggleBtn = document.getElementById('toggleFilterSourceBtn');
            const clearBtn = document.getElementById('clearFilterSourceBtn');
            const chevronIcon = document.getElementById('chevronFilterSourceIcon');

            if (!sourceInput || !suggestionsDiv) return;

            let allSourcesList = [];

            function fetchSources(callback) {
                fetch('/api/sources')
                    .then(r => r.json())
                    .then(sources => {
                        allSourcesList = sources;
                        if (callback) callback(sources);
                    })
                    .catch(err => {
                        console.error('Failed to fetch sources:', err);
                    });
            }

            function renderSuggestions(list) {
                suggestionsDiv.innerHTML = '';
                if (list.length === 0) {
                    suggestionsDiv.innerHTML = '<div class="px-3 py-2 text-[10px] text-slate-400 italic text-center select-none">无匹配来源</div>';
                    suggestionsDiv.classList.remove('hidden');
                    chevronIcon.classList.add('rotate-180');
                    return;
                }

                list.forEach(src => {
                    const item = document.createElement('div');
                    item.className = "px-3 py-2 hover:bg-slate-50 text-xs text-slate-700 cursor-pointer select-none truncate font-medium transition-colors border-b border-slate-100/50 last:border-b-0";
                    item.textContent = src;
                    item.addEventListener('click', () => {
                        sourceInput.value = src;
                        suggestionsDiv.classList.add('hidden');
                        chevronIcon.classList.remove('rotate-180');
                        updateClearButtonVisibility();
                        runSidebarSearchImmediately();
                    });
                    suggestionsDiv.appendChild(item);
                });
                suggestionsDiv.classList.remove('hidden');
                chevronIcon.classList.add('rotate-180');
            }

            function updateClearButtonVisibility() {
                if (sourceInput.value.trim() !== '') {
                    clearBtn.classList.remove('hidden');
                } else {
                    clearBtn.classList.add('hidden');
                }
            }

            sourceInput.addEventListener('focus', () => {
                fetchSources(sources => {
                    const val = sourceInput.value.trim().toLowerCase();
                    if (val === '') {
                        renderSuggestions(sources);
                    } else {
                        const filtered = sources.filter(s => s.toLowerCase().includes(val));
                        renderSuggestions(filtered);
                    }
                });
            });

            sourceInput.addEventListener('input', () => {
                updateClearButtonVisibility();
                const val = sourceInput.value.trim().toLowerCase();
                if (val === '') {
                    renderSuggestions(allSourcesList);
                } else {
                    const filtered = allSourcesList.filter(s => s.toLowerCase().includes(val));
                    renderSuggestions(filtered);
                }
            });

            sourceInput.addEventListener('change', runSidebarSearchImmediately);

            sourceInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    suggestionsDiv.classList.add('hidden');
                    chevronIcon.classList.remove('rotate-180');
                    runSidebarSearchImmediately();
                }
            });

            toggleBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                if (!suggestionsDiv.classList.contains('hidden')) {
                    suggestionsDiv.classList.add('hidden');
                    chevronIcon.classList.remove('rotate-180');
                } else {
                    sourceInput.focus();
                }
            });

            clearBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                sourceInput.value = '';
                updateClearButtonVisibility();
                suggestionsDiv.classList.add('hidden');
                chevronIcon.classList.remove('rotate-180');
                runSidebarSearchImmediately();
            });

            document.addEventListener('click', (e) => {
                if (!e.target.closest('#filterSourceContainer')) {
                    suggestionsDiv.classList.add('hidden');
                    chevronIcon.classList.remove('rotate-180');
                }
            });
        }

        function renderBankFilterConditions(selected, subdivisions, searchRules) {
            const host = document.getElementById('bankFilterConditions');
            if (!host) return;
            host.replaceChildren();
            function appendCondition(title, remove, exclude = false) {
                host.append(createQuestionFilterChip(title, remove, exclude));
            }
            selected.forEach(input => {
                const title = input.tagName === 'SELECT' ? input.selectedOptions[0]?.textContent || input.value : input.value;
                appendCondition(title, () => {
                    input.value = '';
                    if (input.id === 'filterSource') {
                        document.getElementById('clearFilterSourceBtn')?.classList.add('hidden');
                        reloadBankKnowledgePointFilters();
                    } else input.dispatchEvent(new Event('change', {bubbles: true}));
                });
            });
            subdivisions.forEach(path => appendCondition(subKnowledgePathLabel(path), () => {
                const signature = JSON.stringify(path);
                renderSubKnowledgeOptions('filter', getFilterSubKnowledge().filter(item => JSON.stringify(item) !== signature));
                reloadBankKnowledgePointFilters();
            }));
            searchRules.forEach(({row, label, operator, keyword}) => {
                const exclude = operator === 'exclude';
                appendCondition(`${label}${exclude ? '排除' : '包含'}「${keyword}」`, () => removeBankSearchRule(row), exclude);
            });
            host.hidden = !host.childNodes.length;
        }
        function updateBankFilterSummary() {
            const label = document.getElementById('bankFilterToggleText');
            const clear = document.getElementById('clearBankFiltersBtn');
            if (!label || !clear) return;
            const selected = ['filterCompulsory', 'filterChapter', 'filterKnowledge', 'filterType', 'filterDifficulty', 'filterQuality', 'filterSource']
                .map(id => document.getElementById(id)).filter(element => element && element.value);
            const subdivisions = getFilterSubKnowledge();
            const searchRules = getBankSearchRules();
            const pointFilter = KnowledgePointState.filter('bank');
            const count = selected.length + searchRules.length + (subdivisions.length ? 1 : 0)
                + (pointFilter.knowledge_point_codes.length || pointFilter.knowledge_point_unlabeled ? 1 : 0);
            label.textContent = count ? `筛选 (${count})` : '筛选';
            if (count === 0 && document.activeElement === clear) {
                document.getElementById('bankFilterFields').focus({preventScroll: true});
            }
            clear.hidden = count === 0;
            renderBankFilterConditions(selected, subdivisions, searchRules);
            renderBankKnowledgePointConditions();
            document.getElementById('bankWorkspaceSection')?.classList.toggle('bank-has-filter-summary', count > 0);
            fitBankFilterPopover();
        }
        function clearBankFilters() {
            KnowledgePointState.setFilter('bank', {knowledge_point_codes: [], knowledge_point_mode:'any',
                knowledge_point_role:'main', knowledge_point_status:'all', knowledge_point_unlabeled:false});
            renderKnowledgePointPicker('bank');
            ['filterCompulsory', 'filterChapter', 'filterKnowledge', 'filterType', 'filterDifficulty', 'filterQuality', 'filterSource'].forEach(id => {
                const element = document.getElementById(id);
                if (element) element.value = '';
            });
            document.getElementById('clearFilterSourceBtn')?.classList.add('hidden');
            document.getElementById('bankSearchRules').replaceChildren();
            updateBankSearchRuleControls();
            renderSubKnowledgeOptions('filter', []);
            const mode = document.getElementById('filterSubKnowledgeMode');
            if (mode) mode.value = 'any';
            const reload = document.getElementById('filterCompulsory')?.onchange;
            if (typeof reload === 'function') reload();
            else {
                currentBankPage = currentDraftPage = 1;
                if (activeSidebarTab === 'bank') loadQuestions(); else loadDrafts();
            }
        }
        window.clearBankFilters = clearBankFilters;
        function fitBankFilterPopover() {
            fitQuestionFilterPopover('bankFilterFields', 'bankWorkspaceSection', '#sidebarSection');
        }
        function setBankFiltersOpen(open, restoreFocus = false) {
            const panel = document.getElementById('bankFilterFields');
            const button = document.querySelector('.bank-filter-toggle');
            if (!panel || panel.hidden === !open) return;
            panel.hidden = !open;
            button.setAttribute('aria-expanded', String(open));
            if (open) {
                fitBankFilterPopover();
                panel.focus({preventScroll: true});
            } else {
                const picker = knowledgePointViews.get('bank');
                if (picker?.open) setKnowledgePointPickerOpen(picker, false);
                if (restoreFocus) button.focus({preventScroll: true});
            }
        }
        function toggleBankFilters() {
            const open = document.getElementById('bankFilterFields').hidden;
            setBankFiltersOpen(open, !open);
        }
        window.closeBankFilterPopover = (restoreFocus = true) => setBankFiltersOpen(false, restoreFocus);
        bindQuestionFilterPopover('bankFilterFields',
            '#bankFilterFields, .bank-filter-toggle, .bank-filter-toolbar, #sidebarTopPanel, #mb-kp-picker-bank',
            restoreFocus => setBankFiltersOpen(false, restoreFocus), fitBankFilterPopover);
        function showBankDetail() {
            if (!window.matchMedia('(max-width: 960px)').matches || document.body.dataset.workspace !== 'bank') return;
            setBankFiltersOpen(false);
            document.getElementById('bankWorkspaceSection').classList.add('bank-detail-open');
            const back = document.querySelector('.bank-detail-back');
            if (back) back.focus({preventScroll: true});
        }
        function closeBankDetail() {
            document.getElementById('bankWorkspaceSection').classList.remove('bank-detail-open');
        }
        window.toggleBankFilters = toggleBankFilters;
        window.showBankDetail = showBankDetail;
        window.closeBankDetail = closeBankDetail;

        document.addEventListener('DOMContentLoaded', () => {
            setupBankSearchControls();
            setupSourceFilterAutocomplete();
            initResizers();
            setupRealtimePreviews();
            backupEditorState(null, null);
            updateDraftCountBadge();
            loadQuestions();
        }, { once: true });
        document.addEventListener('input', event => {
            if (event.target.closest && event.target.closest('#editorSection')) refreshEditorFeedback();
        });
        document.addEventListener('change', event => {
            if (event.target.closest && event.target.closest('#editorSection')) refreshEditorFeedback();
        });

        let questionEditorRestoreFocus = null;

        function switchQuestionEditorPanel(panelId) {
            const validPanels = ['classification', 'content', 'answer'];
            const targetPanel = validPanels.includes(panelId) ? panelId : 'classification';
            document.getElementById('editorSection').dataset.panel = targetPanel;

            document.querySelectorAll('[data-editor-panel]').forEach(panel => {
                const isActive = panel.dataset.editorPanel === targetPanel;
                panel.classList.toggle('active', isActive);
                panel.classList.toggle('hidden', !isActive);
                panel.setAttribute('aria-hidden', isActive ? 'false' : 'true');
            });

            document.querySelectorAll('[data-editor-panel-target]').forEach(button => {
                const isActive = button.dataset.editorPanelTarget === targetPanel;
                button.classList.toggle('active', isActive);
                if (isActive) {
                    button.setAttribute('aria-current', 'step');
                } else {
                    button.removeAttribute('aria-current');
                }
            });

            const body = document.querySelector('.question-editor-modal-body');
            if (body) body.scrollTop = 0;
        }

        function setQuestionEditorBackgroundInert(isInert) {
            document.querySelectorAll(
                '#appNavigation, #appContentShell > header, #bankWorkspaceSection > :not(#editorSection)'
            ).forEach(element => {
                element.inert = isInert;
                if (isInert) {
                    element.setAttribute('aria-hidden', 'true');
                } else {
                    element.removeAttribute('aria-hidden');
                }
            });
        }

        function setQuestionDetailEditAvailability(isAvailable) {
            const button = document.getElementById('editQuestionFromPreviewBtn');
            if (!button) return;
            button.disabled = !isAvailable;
            button.setAttribute('aria-disabled', isAvailable ? 'false' : 'true');
        }

        function openQuestionEditorModal(panelId = 'content') {
            const modal = document.getElementById('editorSection');
            const editButton = document.getElementById('editQuestionFromPreviewBtn');
            if (!modal) return;
            if (editButton && editButton.disabled && !modal.dataset.allowNewQuestion) {
                showToast('请先从题库中选择一道题目', 'info');
                return;
            }

            questionEditorRestoreFocus = document.activeElement;
            switchQuestionEditorPanel(panelId);
            if (panelId === 'content' && typeof switchContentTab === 'function') {
                switchContentTab('ocr');
            }
            modal.classList.remove('hidden');
            modal.setAttribute('aria-hidden', 'false');
            document.body.classList.add('question-editor-open');
            setQuestionEditorBackgroundInert(true);

            requestAnimationFrame(() => {
                const activeStep = modal.querySelector('[data-editor-panel-target].active');
                const title = document.getElementById('editorTitle');
                if (title) { title.tabIndex = -1; title.focus({ preventScroll: true }); }
            });
            delete modal.dataset.allowNewQuestion;
            delete modal.dataset.validationAttempted;
            refreshEditorFeedback();
        }

        function finishCloseQuestionEditorModal() {
            const modal = document.getElementById('editorSection');
            if (!modal || modal.classList.contains('hidden')) return;
            closeEditorHistory();
            modal.classList.add('hidden');
            modal.setAttribute('aria-hidden', 'true');
            document.body.classList.remove('question-editor-open');
            setQuestionEditorBackgroundInert(false);
            if (questionEditorRestoreFocus && questionEditorRestoreFocus.isConnected) {
                questionEditorRestoreFocus.focus({ preventScroll: true });
            }
            questionEditorRestoreFocus = null;
        }

        function restoreEditorAfterDiscard() {
            if (!originalQuestionState) return;
            if (originalQuestionState.id && typeof selectQuestion === 'function') {
                selectQuestion({ id: originalQuestionState.id }, { silent: true });
                return;
            }
            if (originalQuestionState.draftId) {
                const draft = getLocalStorageDrafts().find(item => item.id === originalQuestionState.draftId);
                if (draft) selectDraft(draft);
                return;
            }
            if (typeof startNewQuestionWithoutPrompt === 'function') {
                startNewQuestionWithoutPrompt();
            }
        }

        function closeQuestionEditorModal() {
            const modal = document.getElementById('editorSection');
            if (!modal || modal.classList.contains('hidden')) return;
            const shouldRestore = isEditorModified();
            const isNewQuestionMode = modal.dataset.newQuestionMode === 'true';
            const returnQuestionId = Number(modal.dataset.returnQuestionId || 0);
            checkAndSwitch(() => {
                finishCloseQuestionEditorModal();
                if (isNewQuestionMode && Number.isSafeInteger(returnQuestionId) && returnQuestionId > 0) {
                    selectQuestion({ id: returnQuestionId }, { silent: true });
                } else if (shouldRestore) {
                    restoreEditorAfterDiscard();
                }
                delete modal.dataset.newQuestionMode;
                delete modal.dataset.returnQuestionId;
            });
        }

        function openNewQuestionEditor() {
            checkAndSwitch(() => {
                const returnQuestionId = Number(EditorState.questionId || 0);
                // The list refresh performed by startNewQuestion must not
                // auto-select the first question again and overwrite the new
                // question draft while its modal is opening.
                window.__preserveNewQuestionEditor = true;
                startNewQuestion();
                const title = document.getElementById('editorTitle');
                if (title) title.textContent = '录入新数学题';
                setQuestionDetailEditAvailability(false);
                const modal = document.getElementById('editorSection');
                if (modal) {
                    modal.dataset.allowNewQuestion = 'true';
                    modal.dataset.newQuestionMode = 'true';
                    if (Number.isSafeInteger(returnQuestionId) && returnQuestionId > 0) {
                        modal.dataset.returnQuestionId = String(returnQuestionId);
                    }
                }
                openQuestionEditorModal();
                setQuestionDetailEditAvailability(false);
            });
        }

        document.addEventListener('keydown', event => {
            const modal = document.getElementById('editorSection');
            if (!modal || modal.classList.contains('hidden')) return;
            if (event.key === 'Escape') {
                event.preventDefault();
                closeQuestionEditorModal();
                return;
            }
            if (event.key !== 'Tab') return;
            const focusable = Array.from(modal.querySelectorAll(
                'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
            )).filter(element => element.getClientRects().length > 0);
            if (focusable.length === 0) return;
            const first = focusable[0];
            const last = focusable[focusable.length - 1];
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        });

        window.switchQuestionEditorPanel = switchQuestionEditorPanel;
        window.openQuestionEditorModal = openQuestionEditorModal;
        window.closeQuestionEditorModal = closeQuestionEditorModal;
        window.openNewQuestionEditor = openNewQuestionEditor;
        window.setQuestionDetailEditAvailability = setQuestionDetailEditAvailability;

