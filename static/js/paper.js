'use strict';
/**
 * paper.js - 本地化数学题库组卷系统 (Paper Studio)
 * 纯 Vanilla JS + 渐进式级联架构
 * 严禁使用正则后行断言 (?<!...) 和 (?<=...)
 */


    // Local Storage Keys
    const STORAGE_KEY_CART = 'mathbank_paper_cart';
    const STORAGE_KEY_META = 'mathbank_paper_meta';
    const PAPER_STREAM_PAGE_SIZE = 15;
    const PAPER_QUESTION_CACHE_LIMIT = 120;
    const A4_PAGE = Object.freeze({ width: 794, height: 1123, margin: 96 });
    const paperQuestionCacheAccess = new Map();

    // Global Store State
    window.PaperStore = {
        cart: [], // Array of { id: number, score: number }
        meta: {
            title: '2026年高中数学模拟考试试卷',
            subtitle: '',
            paper_type: 'exam_19',
            section_order: [],
            solution_space_default: '7.0',
            show_notice: true,
            show_secret: true
        },
        filters: {
            compulsory: '',
            chapter: '',
            knowledge: '',
            sub_knowledge: [],
            sub_knowledge_mode: 'any',
            question_type: '',
            difficulty: '',
            keyword: '',
            knowledge_point_codes: [],
            knowledge_point_mode: 'any',
            knowledge_point_role: 'main',
            knowledge_point_status: 'all',
            knowledge_point_unlabeled: false,
            tab: 'all' // 'all' or 'selected'
        },
        isFilterCollapsed: true,
        keywordRules: [],
        aiSelectionPrompt: '',
        aiSelectionLimit: 5,
        aiReferenceMode: 'recent_gaokao',
        aiReferenceKey: '',
        aiSelectionBusy: false,
        aiReferenceExams: [],
        aiReferenceLoaded: false,
        aiReferenceLoading: false,
        aiReferenceError: '',
        bankQuestions: [], // Current server-paginated question bank page
        streamPagination: {
            all: { page: 1, total: null, totalPages: 1, loading: false, error: '', retryPage: 1 },
            selected: { page: 1 }
        },
        cartQuestionLoad: {
            loading: false,
            error: '',
            missingIds: [],
            confirmedMissingIds: [],
            failedIds: []
        },
        questionsMap: {}, // qid -> Question Object
        answerCache: Object.create(null), // qid -> full answer_markdown, loaded on demand
        expandedAnswerIds: new Set(),
        answerLoadingIds: new Set(),
        answerErrors: Object.create(null),
        get activeWorkspace() { return document.body.dataset.workspace || 'dashboard'; }
    };

    // Bound complete off-cart questions and answer objects across long paging sessions.
    // The visible page, selected paper and in-flight edits always retain their objects.
    window.prunePaperQuestionCache = function () {
        const store = window.PaperStore;
        const cartIds = new Set(store.cart.map(item => Number(item.id)));
        const protectedIds = new Set(store.bankQuestions.map(question => Number(question.id)));
        store.answerLoadingIds.forEach(qid => protectedIds.add(Number(qid)));
        if (window.EditorState && window.EditorState.questionId) protectedIds.add(Number(window.EditorState.questionId));
        Object.keys(store.questionsMap).forEach(key => {
            const qid = Number(key);
            if (typeof window.hasPendingFigureLayoutWrite === 'function' && window.hasPendingFigureLayoutWrite(qid)) {
                protectedIds.add(qid);
            }
            if (!paperQuestionCacheAccess.has(qid)) paperQuestionCacheAccess.set(qid, true);
        });
        store.bankQuestions.forEach(question => {
            const qid = Number(question.id);
            paperQuestionCacheAccess.delete(qid);
            paperQuestionCacheAccess.set(qid, true);
        });
        let count = Object.keys(store.questionsMap).filter(key => !cartIds.has(Number(key))).length;
        for (const qid of paperQuestionCacheAccess.keys()) {
            if (!store.questionsMap[qid]) {
                paperQuestionCacheAccess.delete(qid);
                continue;
            }
            if (count <= PAPER_QUESTION_CACHE_LIMIT) continue;
            if (cartIds.has(qid) || protectedIds.has(qid)) continue;
            delete store.questionsMap[qid];
            delete store.answerCache[qid];
            delete store.answerErrors[qid];
            store.expandedAnswerIds.delete(qid);
            paperQuestionCacheAccess.delete(qid);
            count -= 1;
        }
    };

    // applyPaperPreviewZoom lives in paper-03-stream.js and is exposed there.

    // Load State from LocalStorage
    function loadStateFromStorage() {
        try {
            const rawCart = localStorage.getItem(STORAGE_KEY_CART);
            if (rawCart) {
                window.PaperStore.cart = JSON.parse(rawCart);
            }
        } catch (e) {
            window.PaperStore.cart = [];
        }

        try {
            const rawMeta = localStorage.getItem(STORAGE_KEY_META);
            if (rawMeta) {
                window.PaperStore.meta = Object.assign({}, window.PaperStore.meta, JSON.parse(rawMeta));
            }
        } catch (e) { }

    }

    function saveCartToStorage() {
        try {
            if (window.PaperStore.cart.length === 0) {
                localStorage.removeItem(STORAGE_KEY_CART);
            } else {
                localStorage.setItem(STORAGE_KEY_CART, JSON.stringify(window.PaperStore.cart));
            }
        } catch (e) { }
        const loadState = window.PaperStore.cartQuestionLoad;
        if (loadState) {
            const cartIds = new Set(window.PaperStore.cart
                .map(item => parseInt(item.id, 10))
                .filter(qid => qid > 0));
            const missingIds = getMissingCartQuestionIds();
            loadState.missingIds = missingIds;
            loadState.confirmedMissingIds = (loadState.confirmedMissingIds || [])
                .map(qid => parseInt(qid, 10))
                .filter(qid => cartIds.has(qid));
            loadState.failedIds = (loadState.failedIds || [])
                .map(qid => parseInt(qid, 10))
                .filter(qid => cartIds.has(qid));
            if (missingIds.length === 0
                    && loadState.confirmedMissingIds.length === 0
                    && loadState.failedIds.length === 0) {
                loadState.error = '';
                if (!cartQuestionsLoadPromise) loadState.loading = false;
            } else if (loadState.confirmedMissingIds.length > 0
                    || loadState.failedIds.length > 0) {
                loadState.error = buildCartQuestionLoadError(
                    loadState.confirmedMissingIds,
                    loadState.failedIds
                );
            }
        }
        updateCartBadges();
        if (typeof window.prunePaperQuestionCache === 'function') window.prunePaperQuestionCache();
    }

    function saveMetaToStorage() {
        try {
            localStorage.setItem(STORAGE_KEY_META, JSON.stringify(window.PaperStore.meta));
        } catch (e) { }
    }

    function getQuestionFigAlign(q) {
        const defaultAlign = (window.PaperStore.meta.paper_type === 'quiz') ? 'bottom_right' : 'right';
        if (!q) return defaultAlign;
        if (q.custom_figure_align) return q.custom_figure_align;
        if (q.figure_align_custom && ['right', 'bottom_left', 'center', 'bottom_right'].includes(q.figure_align)) {
            return q.figure_align;
        }
        if (q.figure_align && q.figure_align !== 'right') return q.figure_align;
        return defaultAlign;
    }

    function hasCachedPaperAnswer(qid) {
        return Object.prototype.hasOwnProperty.call(window.PaperStore.answerCache, qid);
    }

    function seedPaperAnswerCache(q) {
        if (!q || !q.id || typeof q.answer_markdown !== 'string') return;
        window.PaperStore.answerCache[q.id] = q.answer_markdown;
        q.has_answer = Boolean(q.answer_markdown.trim());
    }

    let paperAnswerRevision = 0;
    function getPaperReferenceRefreshIds() {
        const ids = new Set(window.PaperStore.expandedAnswerIds);
        if (window.PaperStore.activeWorkspace === 'paper') {
            const visible = window.PaperStore.bankQuestions.concat(window.PaperStore.cart
                .map(item => window.PaperStore.questionsMap[item.id]).filter(Boolean));
            visible.forEach(question => {
                if ((question.question_references || []).some(item => item.field === 'content')) ids.add(question.id);
            });
        }
        return ids;
    }
    function refreshExpandedPaperReferences() {
        paperAnswerRevision += 1;
        Array.from(getPaperReferenceRefreshIds()).forEach(qid => loadPaperQuestionAnswer(qid, true));
    }
    window.addEventListener('focus', refreshExpandedPaperReferences);
    window.addEventListener('mathbank-question-mutated', refreshExpandedPaperReferences);

    async function loadPaperQuestionAnswer(qid, refresh = false) {
        qid = parseInt(qid, 10);
        if (!qid) return;
        if (window.PaperStore.answerLoadingIds.has(qid)) {
            updatePaperQuestionAnswer(qid);
            return;
        }

        const q = window.PaperStore.questionsMap[qid];
        if (q) seedPaperAnswerCache(q);
        if (hasCachedPaperAnswer(qid) && !refresh) {
            updatePaperQuestionAnswer(qid);
            return;
        }

        window.PaperStore.answerLoadingIds.add(qid);
        const requestRevision = paperAnswerRevision;
        delete window.PaperStore.answerErrors[qid];
        updatePaperQuestionAnswer(qid);

        try {
            const response = await fetch(`/api/questions/${qid}`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const detail = await response.json();
            if (requestRevision !== paperAnswerRevision
                    || (detail.id != null && Number(detail.id) !== qid)) return;
            const answer = typeof detail.answer_markdown === 'string'
                ? detail.answer_markdown
                : '';
            window.PaperStore.answerCache[qid] = answer;
            const currentQuestion = window.PaperStore.questionsMap[qid];
            if (currentQuestion) {
                const oldContentReferences = JSON.stringify((currentQuestion.question_references || [])
                    .filter(item => item.field === 'content'));
                currentQuestion.answer_markdown = answer;
                currentQuestion.question_references = Array.isArray(detail.question_references)
                    ? detail.question_references : [];
                if (typeof detail.content === 'string' && detail.content !== currentQuestion.content) {
                    // A reference refresh cannot overwrite the visible stem.
                    currentQuestion.question_references = currentQuestion.question_references
                        .filter(item => item.field !== 'content');
                }
                currentQuestion.has_answer = Boolean(answer.trim());
                if (oldContentReferences !== JSON.stringify(currentQuestion.question_references.filter(item => item.field === 'content'))) {
                    refreshPaperQuestionReferenceStem(currentQuestion);
                }
            }
        } catch (error) {
            console.error('Load paper question answer error:', error);
            window.PaperStore.answerErrors[qid] = '答案加载失败，请重试。';
        } finally {
            window.PaperStore.answerLoadingIds.delete(qid);
            updatePaperQuestionAnswer(qid);
            if (typeof window.prunePaperQuestionCache === 'function') window.prunePaperQuestionCache();
            if (requestRevision !== paperAnswerRevision && getPaperReferenceRefreshIds().has(qid)) {
                loadPaperQuestionAnswer(qid, true);
            }
        }
    }

    window.togglePaperQuestionAnswer = function (qid) {
        qid = parseInt(qid, 10);
        if (!qid) return;
        if (window.PaperStore.expandedAnswerIds.has(qid)) {
            window.PaperStore.expandedAnswerIds.delete(qid);
            updatePaperQuestionAnswer(qid);
            return;
        }

        window.PaperStore.expandedAnswerIds.add(qid);
        const question = window.PaperStore.questionsMap[qid];
        const references = question && question.question_references;
        loadPaperQuestionAnswer(qid, !Array.isArray(references) || references.length > 0);
    };

    window.retryPaperQuestionAnswer = function (qid) {
        qid = parseInt(qid, 10);
        if (!qid) return;
        delete window.PaperStore.answerErrors[qid];
        delete window.PaperStore.answerCache[qid];
        loadPaperQuestionAnswer(qid);
    };

    window.collapseAllPaperAnswers = function () {
        const expandedIds = Array.from(window.PaperStore.expandedAnswerIds);
        window.PaperStore.expandedAnswerIds.clear();
        expandedIds.forEach(updatePaperQuestionAnswer);
    };

    // Public Cart Helper Functions
    window.isInCart = function (qid) {
        qid = parseInt(qid, 10);
        return window.PaperStore.cart.some(item => item.id === qid);
    };

    window.addToCart = function (qid, score = null) {
        qid = parseInt(qid, 10);
        if (!window.isInCart(qid)) {
            const q = window.PaperStore.questionsMap[qid];
            if (!score && q) {
                score = q.question_type === 'detailed_answer' ? 12 : 5;
            } else if (!score) {
                score = 5;
            }
            window.PaperStore.cart.push({ id: qid, score: parseInt(score, 10) || 5 });
            saveCartToStorage();
            const seqNum = (q && q.seq_num !== undefined) ? q.seq_num : qid;
            if (window.showToast) window.showToast(`已将题目 #${seqNum} 加入试卷`, 'success');
            
            if (window.PaperStore.activeWorkspace === 'paper') {
                renderPart3QuestionStream();
                window.renderPaperCanvas();
            }
        }
    };

    window.removeFromCart = function (qid) {
        qid = parseInt(qid, 10);
        window.PaperStore.cart = window.PaperStore.cart.filter(item => item.id !== qid);
        saveCartToStorage();
        if (window.PaperStore.activeWorkspace === 'paper') {
            renderPart3QuestionStream();
            window.renderPaperCanvas();
        }
        const q = window.PaperStore.questionsMap[qid];
        const seqNum = (q && q.seq_num !== undefined) ? q.seq_num : qid;
        if (window.showToast) window.showToast(`已将题目 #${seqNum} 移出试卷`, 'info');
    };

    window.toggleCart = function (qid, score = null) {
        qid = parseInt(qid, 10);
        if (window.isInCart(qid)) {
            window.removeFromCart(qid);
        } else {
            window.addToCart(qid, score);
        }
    };

    window.clearCart = function () {
        if (confirm('确定要清空已加入试卷的所有题目吗？')) {
            window.PaperStore.cart = [];
            saveCartToStorage();
            if (window.PaperStore.activeWorkspace === 'paper') {
                renderPart3QuestionStream();
                window.renderPaperCanvas();
            }
            if (window.showToast) window.showToast('已清空试卷题目', 'info');
        }
    };

    function updateCartBadges() {
        const count = window.PaperStore.cart.length;
        const badges = document.querySelectorAll('.paper-cart-badge');
        badges.forEach(b => {
            b.textContent = `${count}题`;
            b.setAttribute('aria-label', `当前试卷已选 ${count} 道题`);
            b.setAttribute('data-tooltip', `当前正在编排的试卷已选 ${count} 道题`);
            if (count > 0) {
                b.classList.remove('hidden');
            } else {
                b.classList.add('hidden');
            }
        });
    }

    const paperMobileViewport = window.matchMedia('(max-width: 960px)');

    window.setPaperMobilePane = function (pane) {
        const target = pane === 'preview' ? 'preview' : 'questions';
        if (target === 'preview' && paperMobileViewport.matches) {
            setPaperFiltersOpen(false);
        }
        const body = document.querySelector('.paper-studio-body');
        body.dataset.mobilePane = target;
        body.closest('.paper-studio-frame').dataset.mobilePane = target;
        document.querySelectorAll('.paper-mobile-switch [role="tab"]').forEach(tab => {
            const selected = tab.dataset.paperPane === target;
            tab.setAttribute('aria-selected', String(selected));
            tab.tabIndex = selected ? 0 : -1;
        });
        window.dispatchEvent(new Event('resize'));
    };

    function initPaperMobileTabs() {
        const tablist = document.querySelector('.paper-mobile-switch');
        if (!tablist) return;
        const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));

        function syncPanelRoles() {
            tabs.forEach(tab => {
                const panel = document.getElementById(tab.getAttribute('aria-controls'));
                if (!panel) return;
                if (paperMobileViewport.matches) {
                    panel.setAttribute('role', 'tabpanel');
                    panel.setAttribute('aria-labelledby', tab.id);
                } else {
                    panel.removeAttribute('role');
                    panel.removeAttribute('aria-labelledby');
                }
            });
        }

        tablist.addEventListener('keydown', event => {
            const index = tabs.indexOf(event.target);
            if (index < 0) return;
            const destinations = { Home: 0, End: tabs.length - 1 };
            const offset = event.key === 'ArrowLeft' ? -1 : 1;
            const nextIndex = event.key === 'ArrowLeft' || event.key === 'ArrowRight'
                ? (index + offset + tabs.length) % tabs.length : destinations[event.key];
            if (!Number.isInteger(nextIndex)) return;
            event.preventDefault();
            const tab = tabs[nextIndex];
            window.setPaperMobilePane(tab.dataset.paperPane);
            tab.focus();
        });
        syncPanelRoles();
        if (paperMobileViewport.addEventListener) paperMobileViewport.addEventListener('change', syncPanelRoles);
        else paperMobileViewport.addListener(syncPanelRoles);
    }

    function initPaperSplitResizer() {
        const workspaceBody = document.querySelector('.paper-studio-body');
        const library = document.querySelector('.paper-library-column');
        const preview = document.querySelector('.paper-preview-column');
        const resizer = document.getElementById('paperSplitResizer');
        if (!workspaceBody || !library || !preview || !resizer) return;

        const minRatio = Number(resizer.getAttribute('aria-valuemin')) || 36;
        const maxRatio = Number(resizer.getAttribute('aria-valuemax')) || 66;
        const defaultRatio = 45;
        let isDragging = false;

        function setPaperSplitRatio(value, { notify = false } = {}) {
            const ratio = Math.min(maxRatio, Math.max(minRatio, Number(value) || defaultRatio));
            workspaceBody.style.setProperty('--paper-library-track', `${ratio}fr`);
            workspaceBody.style.setProperty('--paper-preview-track', `${100 - ratio}fr`);
            resizer.setAttribute('aria-valuenow', String(Math.round(ratio)));
            if (notify) window.dispatchEvent(new Event('resize'));
            return ratio;
        }

        function ratioFromPointer(clientX) {
            const libraryRect = library.getBoundingClientRect();
            const previewRect = preview.getBoundingClientRect();
            const dividerWidth = resizer.getBoundingClientRect().width;
            const availableWidth = Math.max(1, previewRect.right - libraryRect.left - dividerWidth);
            const desiredLibraryWidth = clientX - libraryRect.left - dividerWidth / 2;
            return desiredLibraryWidth / availableWidth * 100;
        }

        function finishDragging(event) {
            if (!isDragging) return;
            isDragging = false;
            resizer.classList.remove('is-dragging');
            document.body.style.cursor = '';
            document.body.classList.remove('select-none');
            if (event && resizer.hasPointerCapture && resizer.hasPointerCapture(event.pointerId)) {
                resizer.releasePointerCapture(event.pointerId);
            }
            window.dispatchEvent(new Event('resize'));
        }

        resizer.addEventListener('pointerdown', event => {
            if (window.matchMedia('(max-width: 960px)').matches) return;
            event.preventDefault();
            isDragging = true;
            resizer.classList.add('is-dragging');
            document.body.style.cursor = 'col-resize';
            document.body.classList.add('select-none');
            if (resizer.setPointerCapture) resizer.setPointerCapture(event.pointerId);
            setPaperSplitRatio(ratioFromPointer(event.clientX));
        });

        resizer.addEventListener('pointermove', event => {
            if (!isDragging) return;
            event.preventDefault();
            setPaperSplitRatio(ratioFromPointer(event.clientX));
        });

        resizer.addEventListener('pointerup', finishDragging);
        resizer.addEventListener('pointercancel', finishDragging);

        resizer.addEventListener('keydown', event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home'].includes(event.key)) return;
            event.preventDefault();
            const currentRatio = Number(resizer.getAttribute('aria-valuenow')) || defaultRatio;
            const nextRatio = event.key === 'Home'
                ? defaultRatio
                : currentRatio + (event.key === 'ArrowLeft' ? -2 : 2);
            setPaperSplitRatio(nextRatio, { notify: true });
        });

        resizer.addEventListener('dblclick', () => {
            setPaperSplitRatio(defaultRatio, { notify: true });
        });

        setPaperSplitRatio(defaultRatio);
        window.setPaperSplitRatio = setPaperSplitRatio;
    }

    function paperFilterCount() {
        const f = window.PaperStore.filters;
        const points = KnowledgePointState.filter('paper');
        return ['compulsory', 'chapter', 'knowledge', 'question_type', 'difficulty'].filter(key => f[key]).length
            + activePaperSearchRules().length + (f.sub_knowledge?.length ? 1 : 0)
            + (points.knowledge_point_codes?.length || points.knowledge_point_unlabeled ? 1 : 0);
    }

    function refreshPaperFilterSummary() {
        const count = paperFilterCount();
        const collapsed = window.PaperStore.isFilterCollapsed;
        const label = document.getElementById('paperFilterToggleTxt');
        const button = document.getElementById('togglePaperFilterBtn');
        if (label) label.textContent = count ? `筛选 (${count})` : '筛选';
        if (button) button.setAttribute('aria-expanded', String(!collapsed));
        const summary = document.getElementById('paperFilterConditions');
        if (!summary) return;
        summary.hidden = !activePaperSearchRules().length;
        summary.replaceChildren();
        if (!summary.hidden) {
            readQuestionSearchRows(document.getElementById('paperSearchRules')).forEach(({row, label, operator, keyword}) => {
                if (!keyword.trim()) return;
                const exclude = operator === 'exclude';
                const title = `${label}${exclude ? '排除' : '包含'}「${keyword.trim()}」`;
                summary.append(createQuestionFilterChip(title, () => row.querySelector('button').click(), exclude));
            });
        }
        fitPaperFilterPopover();
    }

    function fitPaperFilterPopover() {
        fitQuestionFilterPopover('paperAdvancedFilters', 'paperWorkspaceSection', '.paper-library-column');
    }

    function setPaperFiltersOpen(open, restoreFocus = false) {
        if (window.PaperStore.isFilterCollapsed === !open) return;
        window.PaperStore.isFilterCollapsed = !open;
        const panel = document.getElementById('paperAdvancedFilters');
        if (panel) panel.hidden = !open;
        refreshPaperFilterSummary();
        if (open) panel?.focus({preventScroll: true});
        else {
            const picker = knowledgePointViews.get('paper');
            if (picker?.open) setKnowledgePointPickerOpen(picker, false);
            if (restoreFocus) document.getElementById('togglePaperFilterBtn')?.focus({preventScroll: true});
        }
    }

    window.togglePaperFilterBar = function () {
        const open = window.PaperStore.isFilterCollapsed;
        if (open) {
            window.syncPaperConfiguration('meta', false);
            window.syncPaperConfiguration('ai', false);
        }
        setPaperFiltersOpen(open, !open);
    };
    window.closePaperFilterPopover = function (restoreFocus = true) {
        setPaperFiltersOpen(false, restoreFocus);
    };
    bindQuestionFilterPopover('paperAdvancedFilters',
        '#paperAdvancedFilters, #togglePaperFilterBtn, #paperFilterConditions, #mb-kp-picker-paper',
        restoreFocus => setPaperFiltersOpen(false, restoreFocus), fitPaperFilterPopover);
    window.togglePaperConfiguration = function (kind) {
        const meta = kind === 'meta';
        const panel = document.getElementById(meta ? 'paperMetaDetails' : 'paperAiDetails');
        if (!panel) return;
        window.syncPaperConfiguration(kind, panel.hidden);
    };
    window.syncPaperConfiguration = function (kind, open) {
        const meta = kind === 'meta';
        if (open) {
            setPaperFiltersOpen(false);
            window.syncPaperConfiguration(meta ? 'ai' : 'meta', false);
        }
        window.PaperStore[meta ? 'isMetaExpanded' : 'isAiExpanded'] = open;
        const panel = document.getElementById(meta ? 'paperMetaDetails' : 'paperAiDetails');
        if (panel) panel.hidden = !open;
        document.getElementById(meta ? 'togglePaperMetaBtn' : 'togglePaperAiBtn')?.setAttribute('aria-expanded', String(open));
        if (!meta && open) window.loadPaperReferenceExams();
    };
    window.clearPaperFilters = function () {
        Object.assign(window.PaperStore.filters, {compulsory:'', chapter:'', knowledge:'', sub_knowledge:[], sub_knowledge_mode:'any', question_type:'', difficulty:''});
        window.PaperStore.keywordRules = [];
        KnowledgePointState.setFilter('paper', {knowledge_point_codes:[], knowledge_point_mode:'any', knowledge_point_role:'main',
            knowledge_point_status:'all', knowledge_point_unlabeled:false});
        renderPart2FilterSection();
        reloadPaperFilterResults(true);
    };
    window.onPaperCurriculumChanged = function () {
        clearTimeout(filterDebounceTimer);
        cancelBankQuestionsFetch();
        const f = window.PaperStore.filters;
        Object.assign(f, {compulsory:'', chapter:'', knowledge:'', sub_knowledge:[], sub_knowledge_mode:'any'});
        const pagination = window.PaperStore.streamPagination.all;
        Object.assign(pagination, {page:1, total:null, totalPages:1, loading:false, error:'', retryPage:1});
        window.PaperStore.bankQuestions = [];
        renderPart2FilterSection();
        fetchBankQuestions(1).then(shouldRender => { if (shouldRender) renderPart3QuestionStream(); });
    };

    // Move Question Order
    window.movePaperQuestion = function (index, direction) {
        const cart = window.PaperStore.cart;
        let newIndex = index;
        const previousSelectedPage = window.PaperStore.streamPagination.selected.page;
        if (direction === 'up' && index > 0) {
            const temp = cart[index];
            cart[index] = cart[index - 1];
            cart[index - 1] = temp;
            newIndex = index - 1;
            if (window.PaperStore.filters.tab === 'selected') {
                window.PaperStore.streamPagination.selected.page = Math.floor(newIndex / PAPER_STREAM_PAGE_SIZE) + 1;
            }
            saveCartToStorage();
            renderPart3QuestionStream();
            window.renderPaperCanvas();
            if (window.PaperStore.streamPagination.selected.page !== previousSelectedPage) {
                scrollPaperQuestionStreamToTop();
            }
        } else if (direction === 'down' && index < cart.length - 1) {
            const temp = cart[index];
            cart[index] = cart[index + 1];
            cart[index + 1] = temp;
            newIndex = index + 1;
            if (window.PaperStore.filters.tab === 'selected') {
                window.PaperStore.streamPagination.selected.page = Math.floor(newIndex / PAPER_STREAM_PAGE_SIZE) + 1;
            }
            saveCartToStorage();
            renderPart3QuestionStream();
            window.renderPaperCanvas();
            if (window.PaperStore.streamPagination.selected.page !== previousSelectedPage) {
                scrollPaperQuestionStreamToTop();
            }
        }
    };

    // Update Score
    window.updatePaperQuestionScore = function (qid, newScore) {
        qid = parseInt(qid, 10);
        newScore = parseInt(newScore, 10) || 5;
        const item = window.PaperStore.cart.find(it => it.id === qid);
        if (item) {
            item.score = newScore;
            saveCartToStorage();
            window.renderPaperCanvas();
        }
    };

    let bankQuestionsAbortController = null;
    let filterDebounceTimer = null;
    let bankQuestionsRequestSeq = 0;
    let cartQuestionsLoadPromise = null;
    const paperActionInFlight = new Set();

    function getPaperCartSignature() {
        return JSON.stringify({
            paper_type: (window.PaperStore.meta || {}).paper_type,
            section_order: normalizeSectionOrder((window.PaperStore.meta || {}).section_order),
            questions: window.PaperStore.cart.map(item => [
            parseInt(item.id, 10) || 0,
            normalizePaperScore(item.score),
            item.solution_space === undefined ? null : String(item.solution_space),
            item.solution_space_lines ?? null
        ])});
    }

    function beginPaperAction(actionKey, actionLabel) {
        if (paperActionInFlight.has(actionKey)) {
            if (window.showToast) window.showToast(`${actionLabel}正在进行，请稍候。`, 'info');
            return false;
        }
        paperActionInFlight.add(actionKey);
        return true;
    }

    function finishPaperAction(actionKey) {
        paperActionInFlight.delete(actionKey);
    }

    function isPaperCartSnapshotCurrent(expectedSignature, actionLabel) {
        if (getPaperCartSignature() === expectedSignature) return true;
        if (window.showToast) {
            window.showToast(`卷面题目已变化，本次${actionLabel}已停止，请重新操作。`, 'warning');
        }
        return false;
    }

    function clampPaperStreamPage(page, totalPages) {
        const safeTotalPages = Math.max(1, parseInt(totalPages, 10) || 1);
        return Math.max(1, Math.min(parseInt(page, 10) || 1, safeTotalPages));
    }

    function getSelectedPaperTotalPages() {
        return Math.max(1, Math.ceil(window.PaperStore.cart.length / PAPER_STREAM_PAGE_SIZE));
    }

    function clampStoredPaperStreamPages() {
        const pagination = window.PaperStore.streamPagination;
        pagination.all.page = clampPaperStreamPage(pagination.all.page, pagination.all.totalPages);
        pagination.selected.page = clampPaperStreamPage(
            pagination.selected.page,
            getSelectedPaperTotalPages()
        );
    }

    function cancelBankQuestionsFetch() {
        bankQuestionsRequestSeq += 1;
        if (bankQuestionsAbortController) {
            bankQuestionsAbortController.abort();
            bankQuestionsAbortController = null;
        }
        const pagination = window.PaperStore.streamPagination.all;
        pagination.loading = false;
    }

    function getMissingCartQuestionIds() {
        return Array.from(new Set(
            window.PaperStore.cart
                .map(item => parseInt(item.id, 10))
                .filter(qid => qid && !window.PaperStore.questionsMap[qid])
        ));
    }

    function uniquePaperCartQuestionIds() {
        return Array.from(new Set(
            window.PaperStore.cart
                .map(item => parseInt(item.id, 10))
                .filter(qid => qid > 0)
        ));
    }

    function buildCartQuestionLoadError(confirmedMissingIds, failedIds) {
        const messages = [];
        if (confirmedMissingIds.length > 0) {
            messages.push(`有 ${confirmedMissingIds.length} 道已选题目已删除或不存在`);
        }
        if (failedIds.length > 0) {
            messages.push(`有 ${failedIds.length} 道已选题目暂未通过服务端核验`);
        }
        return messages.length > 0 ? `${messages.join('；')}。` : '';
    }

    async function ensureCartQuestionsLoaded(options = {}) {
        const revalidateAll = Boolean(options && options.revalidateAll);
        if (cartQuestionsLoadPromise) await cartQuestionsLoadPromise;

        const loadState = window.PaperStore.cartQuestionLoad;
        const cartIds = uniquePaperCartQuestionIds();
        const cartIdSet = new Set(cartIds);
        const missingIds = getMissingCartQuestionIds();
        const idsToLoad = revalidateAll ? cartIds : missingIds;
        const previousConfirmedMissingIds = (loadState.confirmedMissingIds || [])
            .map(qid => parseInt(qid, 10))
            .filter(qid => cartIdSet.has(qid));
        const previousFailedIds = (loadState.failedIds || [])
            .map(qid => parseInt(qid, 10))
            .filter(qid => cartIdSet.has(qid));

        if (cartIds.length === 0) {
            loadState.loading = false;
            loadState.error = '';
            loadState.missingIds = [];
            loadState.confirmedMissingIds = [];
            loadState.failedIds = [];
            clampStoredPaperStreamPages();
            return true;
        }

        if (idsToLoad.length === 0) {
            loadState.loading = false;
            loadState.missingIds = [];
            loadState.confirmedMissingIds = previousConfirmedMissingIds;
            loadState.failedIds = previousFailedIds;
            loadState.error = buildCartQuestionLoadError(
                previousConfirmedMissingIds,
                previousFailedIds
            );
            clampStoredPaperStreamPages();
            return previousConfirmedMissingIds.length === 0 && previousFailedIds.length === 0;
        }

        loadState.loading = true;
        loadState.error = '';
        loadState.missingIds = missingIds;
        const confirmedMissingIds = new Set(revalidateAll ? [] : previousConfirmedMissingIds);
        const failedIds = new Set(revalidateAll ? [] : previousFailedIds);
        const freshConfirmedMissingIds = new Set();
        const previouslyConfirmedIds = new Set(previousConfirmedMissingIds);
        idsToLoad.forEach(qid => {
            confirmedMissingIds.delete(qid);
            failedIds.delete(qid);
        });

        const activeLoadPromise = (async () => {
            for (let start = 0; start < idsToLoad.length; start += 50) {
                const batchIds = idsToLoad.slice(start, start + 50);
                const protectedFigureLayouts = snapshotFigureLayoutsForBankFetch();
                try {
                    const params = new URLSearchParams({ ids: batchIds.join(',') });
                    const response = await fetch(`/api/paper/questions?${params.toString()}`);
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    const payload = await response.json();
                    if (!payload || payload.status !== 'success' || !Array.isArray(payload.data)) {
                        throw new Error('Invalid paper question response');
                    }
                    const returnedIds = new Set();
                    payload.data.forEach(question => {
                        const qid = parseInt(question && question.id, 10);
                        if (!qid || !batchIds.includes(qid)) return;
                        returnedIds.add(qid);
                        preserveNewerFigureLayout(question, protectedFigureLayouts);
                        window.PaperStore.questionsMap[qid] = question;
                        seedPaperAnswerCache(question);
                    });
                    batchIds.forEach(qid => {
                        failedIds.delete(qid);
                        if (returnedIds.has(qid)) {
                            confirmedMissingIds.delete(qid);
                        } else {
                            confirmedMissingIds.add(qid);
                            freshConfirmedMissingIds.add(qid);
                        }
                    });
                } catch (error) {
                    console.error('Load cart question batch error:', error);
                    batchIds.forEach(qid => {
                        if (previouslyConfirmedIds.has(qid)) {
                            confirmedMissingIds.add(qid);
                            failedIds.delete(qid);
                        } else {
                            confirmedMissingIds.delete(qid);
                            failedIds.add(qid);
                        }
                    });
                }
            }
        })();
        cartQuestionsLoadPromise = activeLoadPromise;

        try {
            await activeLoadPromise;
        } finally {
            if (cartQuestionsLoadPromise === activeLoadPromise) {
                cartQuestionsLoadPromise = null;
            }
        }
        const currentCartIds = new Set(uniquePaperCartQuestionIds());
        const confirmedCurrentIds = Array.from(confirmedMissingIds)
            .filter(qid => currentCartIds.has(qid));
        const failedCurrentIds = Array.from(failedIds)
            .filter(qid => currentCartIds.has(qid) && !confirmedMissingIds.has(qid));
        confirmedCurrentIds.forEach(qid => {
            delete window.PaperStore.questionsMap[qid];
            window.PaperStore.expandedAnswerIds.delete(qid);
            delete window.PaperStore.answerErrors[qid];
            delete window.PaperStore.answerCache[qid];
        });
        const unresolvedIds = getMissingCartQuestionIds();
        loadState.loading = false;
        loadState.missingIds = unresolvedIds;
        loadState.confirmedMissingIds = confirmedCurrentIds;
        loadState.failedIds = failedCurrentIds;
        loadState.error = buildCartQuestionLoadError(confirmedCurrentIds, failedCurrentIds);
        clampStoredPaperStreamPages();
        if (options && typeof options.onConfirmedMissing === 'function') {
            options.onConfirmedMissing(Array.from(freshConfirmedMissingIds)
                .filter(qid => currentCartIds.has(qid)));
        }
        return unresolvedIds.length === 0
            && confirmedCurrentIds.length === 0
            && failedCurrentIds.length === 0;
    }

    async function ensurePaperCartReady(actionLabel, expectedSignature = null) {
        const complete = await ensureCartQuestionsLoaded({ revalidateAll: true });
        renderPart3QuestionStream();
        window.renderPaperCanvas();
        if (expectedSignature !== null && !isPaperCartSnapshotCurrent(expectedSignature, actionLabel)) {
            return false;
        }
        if (!complete) {
            const message = window.PaperStore.cartQuestionLoad.error || '已选题目尚未完整加载。';
            if (window.showToast) {
                window.showToast(`${message} 暂不能${actionLabel}。`, 'error');
            }
        }
        return complete;
    }

    // Fetch one server-paginated page for the Question Bank Stream.
    async function fetchBankQuestions(requestedPage = null) {
        clearTimeout(filterDebounceTimer);
        const protectedFigureLayouts = snapshotFigureLayoutsForBankFetch();
        const f = window.PaperStore.filters;
        const pagination = window.PaperStore.streamPagination.all;
        const targetPage = Math.max(1, parseInt(requestedPage, 10) || pagination.page || 1);
        const params = new URLSearchParams();
        if (f.compulsory) {
            params.append('compulsory', f.compulsory);
            params.append('category_compulsory', f.compulsory);
        }
        if (f.chapter) {
            params.append('chapter', f.chapter);
            params.append('category_chapter', f.chapter);
        }
        if (f.knowledge) {
            params.append('knowledge', f.knowledge);
            params.append('category_knowledge', f.knowledge);
        }
        if (f.question_type) {
            params.append('qtype', f.question_type);
            params.append('question_type', f.question_type);
        }
        if (f.difficulty) {
            params.append('difficulty', f.difficulty);
        }
        if (f.keyword) {
            params.append('q', f.keyword);
            params.append('search', f.keyword);
        }
        activePaperSearchRules().forEach(rule => params.append('search_rule', JSON.stringify(rule)));
        params.set('page', String(targetPage));
        params.set('page_size', String(PAPER_STREAM_PAGE_SIZE));
        params.set('sort', 'desc');
        KnowledgePointState.appendParams(params, KnowledgePointState.filter('paper'));

        const requestSeq = ++bankQuestionsRequestSeq;
        if (bankQuestionsAbortController) bankQuestionsAbortController.abort();
        const controller = new AbortController();
        bankQuestionsAbortController = controller;
        pagination.loading = true;
        pagination.error = '';
        pagination.retryPage = targetPage;
        if ((window.PaperStore.filters.tab || 'all') === 'all') {
            renderPart3QuestionStream();
        }

        try {
            const res = await fetch(`/api/questions?${params.toString()}`, {
                signal: controller.signal
            });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const payload = await res.json();
            if (requestSeq !== bankQuestionsRequestSeq) return false;
            if (payload && Array.isArray(payload.items)) {
                payload.items.forEach(q => preserveNewerFigureLayout(q, protectedFigureLayouts));
                window.PaperStore.bankQuestions = payload.items;
                pagination.total = Math.max(0, parseInt(payload.total, 10) || 0);
                pagination.totalPages = Math.max(1, parseInt(payload.total_pages, 10) || 1);
                pagination.page = clampPaperStreamPage(payload.page, pagination.totalPages);
                pagination.loading = false;
                pagination.error = '';
                payload.items.forEach(q => {
                    window.PaperStore.questionsMap[q.id] = q;
                });
                if (typeof window.prunePaperQuestionCache === 'function') window.prunePaperQuestionCache();
                return true;
            }
            throw new Error('Invalid paginated question response');
        } catch (e) {
            if (e && e.name === 'AbortError') return false;
            console.error('Fetch bank questions error:', e);
            if (requestSeq === bankQuestionsRequestSeq) {
                pagination.loading = false;
                pagination.error = '题库加载失败，请检查服务状态后重试。';
                return true;
            }
        } finally {
            if (requestSeq === bankQuestionsRequestSeq) {
                bankQuestionsAbortController = null;
            }
        }
        return false;
    }

    // Render Full Paper Workspace (Part 2, Part 3, Part 4)
    window.renderPaperWorkspace = async function () {
        renderPart2FilterSection();
        await fetchBankQuestions();
        await ensureCartQuestionsLoaded({ revalidateAll: true });
        renderPart3QuestionStream();
        window.renderPaperCanvas();
    };

    // Render Part 2: Config & 3-Level Cascade Filter Section
