'use strict';
    function renderPart2FilterSection() {
        const meta = window.PaperStore.meta;
        const f = window.PaperStore.filters;
        const container = document.getElementById('paperFilterSection');
        if (!container) return;
        const focusId = container.contains(document.activeElement) ? document.activeElement.id : '';
        const filterScroll = document.getElementById('paperFilterScroll')?.scrollTop || 0;

        const tree = window.categoryTree || {};
        const metadata = window.systemMetadata || {};

        // 1. Build Compulsory Book options
        let bookOptions = `<option value="">-- 选择学段 --</option>`;
        Object.keys(tree).forEach(b => {
            bookOptions += `<option value="${escapeHtml(b)}" ${f.compulsory === b ? 'selected' : ''}>${escapeHtml(b)}</option>`;
        });

        // 2. Build Chapter options (Level 2)
        let chapterOptions = `<option value="">-- 先选学段 --</option>`;
        let isChapterDisabled = true;
        if (f.compulsory && tree[f.compulsory]) {
            isChapterDisabled = false;
            chapterOptions = `<option value="">-- 所有章节 --</option>`;
            Object.keys(tree[f.compulsory]).forEach(ch => {
                chapterOptions += `<option value="${escapeHtml(ch)}" ${f.chapter === ch ? 'selected' : ''}>${escapeHtml(ch)}</option>`;
            });
        }

        // 3. Build Knowledge options (Level 3)
        let knowledgeOptions = `<option value="">-- 先选章节 --</option>`;
        let isKnowledgeDisabled = true;
        if (f.compulsory && f.chapter && tree[f.compulsory] && tree[f.compulsory][f.chapter]) {
            isKnowledgeDisabled = false;
            knowledgeOptions = `<option value="">-- 所有小节/知识点 --</option>`;
            const knowList = tree[f.compulsory][f.chapter];
            if (Array.isArray(knowList)) {
                knowList.forEach(k => {
                    knowledgeOptions += `<option value="${escapeHtml(k)}" ${f.knowledge === k ? 'selected' : ''}>${escapeHtml(k)}</option>`;
                });
            }
        }

        // 4. Build Question Type options
        let qTypeOptions = `<option value="">全部题型</option>`;
        const qTypes = metadata.question_types || [
            { value: 'single_choice', label: '单选题' },
            { value: 'multi_choice', label: '多选题' },
            { value: 'fill_in_blank', label: '填空题' },
            { value: 'detailed_answer', label: '解答题' }
        ];
        qTypes.forEach(t => {
            qTypeOptions += `<option value="${escapeHtml(t.value)}" ${f.question_type === t.value ? 'selected' : ''}>${escapeHtml(t.label)}</option>`;
        });

        // 5. Build Difficulty options
        let diffOptions = `<option value="">全部难度</option>`;
        const difficulties = metadata.difficulties || [
            { value: 'easy', label: '普通题' },
            { value: 'easy_error', label: '易错题' },
            { value: 'medium', label: '挑战题' },
            { value: 'hard', label: '强基题' }
        ];
        difficulties.forEach(d => {
            diffOptions += `<option value="${escapeHtml(d.value)}" ${f.difficulty === d.value ? 'selected' : ''}>${escapeHtml(d.label)}</option>`;
        });

        container.innerHTML = `
            <div class="question-filter-anchor">
                <div class="workspace-command-bar paper-command-bar">
                    <button type="button" id="togglePaperFilterBtn" class="glass-btn" onclick="togglePaperFilterBar()" aria-controls="paperAdvancedFilters" aria-expanded="${!window.PaperStore.isFilterCollapsed}"><i id="paperFilterToggleIcon" class="fa-solid fa-filter" aria-hidden="true"></i><span id="paperFilterToggleTxt">筛选</span></button>
                    <label class="workspace-search"><i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i><input id="paperFilterKeyword" type="search" aria-label="搜索组卷题库" value="${escapeHtml(f.keyword)}" placeholder="搜索题干、解析、来源或标签（#题号）…" class="glass-input"></label>
                    <button type="button" id="togglePaperMetaBtn" class="glass-btn" onclick="togglePaperConfiguration('meta')" aria-controls="paperMetaDetails" aria-expanded="${Boolean(window.PaperStore.isMetaExpanded)}">试卷信息</button>
                    <button type="button" id="togglePaperAiBtn" class="glass-btn" onclick="togglePaperConfiguration('ai')" aria-controls="paperAiDetails" aria-expanded="${Boolean(window.PaperStore.isAiExpanded)}"><i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i> AI 选题</button>
                </div>
                <div id="paperFilterConditions" class="bank-filter-conditions paper-filter-conditions" role="group" aria-label="组卷关键词条件" hidden></div>
                <section id="paperAdvancedFilters" class="question-filter-popover" aria-labelledby="paperFilterHeading" tabindex="-1" ${window.PaperStore.isFilterCollapsed ? 'hidden' : ''}>
                    <header class="question-filter-popover-heading">
                        <h2 id="paperFilterHeading">筛选试题</h2>
                        <button type="button" id="clearPaperFiltersBtn" class="question-filter-action" onclick="clearPaperFilters()">清除筛选</button>
                        <button type="button" class="question-filter-action question-filter-dismiss" aria-label="关闭筛选" onclick="closePaperFilterPopover()"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
                    </header>
                    <div id="paperFilterScroll" class="workspace-filter-grid question-filter-scroll">
                        <div class="question-scope-filters" role="group" aria-label="题目范围">
                            <label>学段<select id="paperFilterCompulsory" class="glass-select" onchange="onPaperFilterChange('compulsory', this.value)">${bookOptions}</select></label>
                            <label>章节<select id="paperFilterChapter" class="glass-select" onchange="onPaperFilterChange('chapter', this.value)" ${isChapterDisabled ? 'disabled' : ''}>${chapterOptions}</select></label>
                            <label>小节<select id="paperFilterKnowledge" class="glass-select" onchange="onPaperFilterChange('knowledge', this.value)" ${isKnowledgeDisabled ? 'disabled' : ''}>${knowledgeOptions}</select></label>
                            <label>题型<select id="paperFilterType" class="glass-select" onchange="onPaperFilterChange('question_type', this.value)">${qTypeOptions}</select></label>
                            <label>难度<select id="paperFilterDifficulty" class="glass-select" onchange="onPaperFilterChange('difficulty', this.value)">${diffOptions}</select></label>
                            <div id="paperKnowledgePointPicker" class="mb-knowledge-point-field"></div>
                        </div>
                        <div class="bank-keyword-filters" role="group" aria-labelledby="paperKeywordHeading">
                            <div class="bank-keyword-heading">
                                <div><h3 id="paperKeywordHeading">关键词条件</h3><p id="paperKeywordHint">手动和 AI 选题共用</p></div>
                                <button type="button" id="addPaperSearchRuleBtn" class="glass-btn bank-keyword-add" aria-controls="paperSearchRules" aria-describedby="paperKeywordHint"><i class="fa-solid fa-plus" aria-hidden="true"></i> 添加条件</button>
                            </div>
                            <div id="paperSearchRules" class="bank-keyword-rules"></div>
                            <p id="paperSearchRuleLimit" class="bank-keyword-limit" role="status" hidden>已添加 8 条条件，移除一条后可继续添加。</p>
                        </div>
                    </div>
                </section>
                <section id="paperMetaDetails" class="paper-configuration-panel paper-meta-details paper-control-section" aria-labelledby="togglePaperMetaBtn" ${window.PaperStore.isMetaExpanded ? '' : 'hidden'}>
                    <div class="workspace-filter-grid">
                        <label>主标题<input type="text" id="paperMetaTitle" value="${escapeHtml(meta.title)}" oninput="updatePaperMeta('title', this.value)" onchange="updatePaperMeta('title', this.value)" class="glass-input"></label>
                        <label>副标题 / 备注<input type="text" id="paperMetaSubtitle" value="${escapeHtml(meta.subtitle)}" oninput="updatePaperMeta('subtitle', this.value)" onchange="updatePaperMeta('subtitle', this.value)" class="glass-input"></label>
                        <label>试卷模板<select id="paperMetaType" onchange="updatePaperMeta('paper_type', this.value)" class="glass-select"><option value="exam_19" ${meta.paper_type === 'exam_19' ? 'selected' : ''}>19题高考卷（含答题卡）</option><option value="exam" ${meta.paper_type === 'exam' ? 'selected' : ''}>常规试卷</option><option value="quiz" ${meta.paper_type === 'quiz' ? 'selected' : ''}>日常小练</option></select></label>
                    </div>
                </section>
                <section id="paperAiDetails" class="paper-configuration-panel paper-ai-details paper-control-section" aria-labelledby="togglePaperAiBtn" ${window.PaperStore.isAiExpanded ? '' : 'hidden'}>
                    <div class="paper-ai-entry"><input type="text" id="paperAiPromptInput" aria-label="AI选题要求" value="${escapeHtml(window.PaperStore.aiSelectionPrompt || '')}" oninput="window.PaperStore.aiSelectionPrompt = this.value" onkeydown="if(event.key==='Enter'&&!event.isComposing) triggerAiPaperSelect()" class="glass-input" placeholder="例如：函数专题，兼顾基础、迁移与综合应用"><button type="button" id="paperAiSelectBtn" onclick="triggerAiPaperSelect()" aria-busy="${Boolean(window.PaperStore.aiSelectionBusy)}" ${window.PaperStore.aiSelectionBusy ? 'disabled' : ''} class="glass-btn-primary">${window.PaperStore.aiSelectionBusy ? '正在选题…' : '开始选题'}</button></div>
                    <div class="paper-ai-options">
                        <label>新增题量<input id="paperAiLimitInput" type="number" min="1" max="30" step="1" value="${escapeHtml(String(window.PaperStore.aiSelectionLimit))}" oninput="window.PaperStore.aiSelectionLimit = this.value" class="glass-input"></label>
                        <label>风格参考<select id="paperAiReferenceMode" onchange="updatePaperAiReferenceMode(this.value)" class="glass-select"><option value="recent_gaokao" ${window.PaperStore.aiReferenceMode === 'recent_gaokao' ? 'selected' : ''}>近年高考真题</option><option value="none" ${window.PaperStore.aiReferenceMode === 'none' ? 'selected' : ''}>按选题要求</option></select></label>
                        <label class="paper-ai-reference-field">参考试卷<select id="paperAiReferenceKey" onchange="window.PaperStore.aiReferenceKey = this.value" class="glass-select" ${window.PaperStore.aiReferenceMode === 'none' ? 'disabled' : ''}><option value="">自动参考近年真题</option></select></label>
                    </div>
                    <div class="paper-ai-reference-status"><span id="paperAiReferenceStatus" role="status"></span><button type="button" id="paperAiReferenceRetryBtn" onclick="loadPaperReferenceExams(true)" class="glass-btn" hidden>重新加载参考卷</button></div>
                    <p class="paper-ai-help">在当前筛选范围内新增题目，保留已选题，自动参考相关课标要求。可在要求中说明已学进度；真题用于参考考查方式与难度梯度。明确题数优先，否则使用新增题量。</p>
                </section>
            </div>`;
        const keywordInput = document.getElementById('paperFilterKeyword');
        bindQuestionSearchInput(keywordInput, immediate => window.onPaperFilterChange('keyword', keywordInput.value, immediate),
            suspendPaperSearch);
        mountPaperSearchRules();
        mountKnowledgePointPicker('paper', document.getElementById('paperKnowledgePointPicker'));
        if (typeof window.renderSubKnowledgeOptions === 'function') window.renderSubKnowledgeOptions('paper', f.sub_knowledge || []);
        renderPaperAiReferenceOptions();
        if (window.PaperStore.isAiExpanded) window.loadPaperReferenceExams();
        refreshPaperFilterSummary();
        document.getElementById('paperFilterScroll').scrollTop = filterScroll;
        if (focusId) document.getElementById(focusId)?.focus({preventScroll: true});
    }

    function mountPaperSearchRules() {
        const host = document.getElementById('paperSearchRules');
        const add = document.getElementById('addPaperSearchRuleBtn');
        const limit = document.getElementById('paperSearchRuleLimit');
        const updateControls = () => updateQuestionSearchRuleControls(host, add, limit);
        const commit = (immediate, reload) => {
            window.PaperStore.keywordRules = readQuestionSearchRows(host)
                .map(({field, operator, keyword}) => ({field, operator, keyword}));
            if (reload) reloadPaperFilterResults(immediate);
        };
        const remove = row => {
            const adjacent = row.nextElementSibling || row.previousElementSibling;
            const reload = Boolean(row.querySelector('input').value.trim());
            row.remove();
            updateControls();
            commit(true, reload);
            const target = window.PaperStore.isFilterCollapsed ? document.getElementById('togglePaperFilterBtn')
                : adjacent?.querySelector('input') || add;
            target.focus();
        };
        const append = rule => appendQuestionSearchRuleRow(host, rule, commit, suspendPaperSearch, remove);
        window.PaperStore.keywordRules.forEach(append);
        add.addEventListener('click', () => {
            if (host.children.length >= MAX_QUESTION_SEARCH_RULES) return;
            const input = append({field:'all', operator:'include', keyword:''});
            updateControls();
            commit(true, false);
            input.focus();
        });
        updateControls();
    }

    function suspendPaperSearch() {
        clearTimeout(filterDebounceTimer);
        cancelBankQuestionsFetch();
    }

    function reloadPaperFilterResults(immediate) {
        const allPagination = window.PaperStore.streamPagination.all;
        allPagination.page = 1;
        allPagination.total = null;
        allPagination.totalPages = 1;
        allPagination.error = '';
        allPagination.retryPage = 1;
        window.PaperStore.bankQuestions = [];
        suspendPaperSearch();
        refreshPaperFilterSummary();
        const load = async () => {
            if (await fetchBankQuestions(1)) renderPart3QuestionStream();
        };
        if (immediate) load();
        else {
            allPagination.loading = true;
            renderPart3QuestionStream();
            filterDebounceTimer = setTimeout(load, 300);
        }
    }

    window.onPaperFilterChange = function (key, value, immediate = key !== 'keyword') {
        const f = window.PaperStore.filters;
        f[key] = value;
        if (key === 'compulsory') {
            Object.assign(f, {chapter:'', knowledge:'', sub_knowledge:[]});
            renderPart2FilterSection();
        } else if (key === 'chapter') {
            Object.assign(f, {knowledge:'', sub_knowledge:[]});
            renderPart2FilterSection();
        } else if (key === 'knowledge') {
            f.sub_knowledge = [];
            if (typeof window.renderSubKnowledgeOptions === 'function') window.renderSubKnowledgeOptions('paper', []);
            renderKnowledgePointPicker('paper');
        }
        reloadPaperFilterResults(immediate);
    };

    function syncCanvasHeaderMeta(key, value) {
        const cleanVal = (value || '').trim();
        if (key === 'title') {
            const nodes = document.querySelectorAll('.canvas-meta-title');
            nodes.forEach(node => {
                if (node !== document.activeElement) {
                    if (!cleanVal) {
                        node.innerHTML = '';
                    } else if (node.innerText !== value) {
                        node.innerText = value;
                    }
                } else if (!cleanVal && node.innerHTML !== '') {
                    if (node.innerText.trim() === '') node.innerHTML = '';
                }
            });
            const leftInput = document.getElementById('paperMetaTitle');
            if (leftInput && leftInput !== document.activeElement && leftInput.value !== value) {
                leftInput.value = value;
            }
        } else if (key === 'subtitle') {
            const nodes = document.querySelectorAll('.canvas-meta-subtitle');
            nodes.forEach(node => {
                if (node !== document.activeElement) {
                    if (!cleanVal) {
                        node.innerHTML = '';
                    } else if (node.innerText !== value) {
                        node.innerText = value;
                    }
                } else if (!cleanVal && node.innerHTML !== '') {
                    if (node.innerText.trim() === '') node.innerHTML = '';
                }
            });
            const leftInput = document.getElementById('paperMetaSubtitle');
            if (leftInput && leftInput !== document.activeElement && leftInput.value !== value) {
                leftInput.value = value;
            }
        }
    }

    window.updatePaperMeta = function (key, value) {
        window.PaperStore.meta[key] = value;
        if (key === 'paper_type') {
            const newDefault = value === 'exam_19' ? '0.0' : '7.0';
            window.PaperStore.meta.solution_space_default = newDefault;
            window.PaperStore.cart.forEach(item => {
                item.solution_space = newDefault;
                delete item.solution_space_lines;
            });
            saveCartToStorage();
            renderPart2FilterSection();
        }
        saveMetaToStorage();

        if (key === 'title' || key === 'subtitle') {
            syncCanvasHeaderMeta(key, value);
            if (typeof window.scheduleActiveA4Repagination === 'function') {
                window.scheduleActiveA4Repagination();
            }
        } else {
            window.renderPaperCanvas();
        }
    };

    // Reference metadata stays outside the paper body and is fetched only on demand.
    function renderPaperAiReferenceOptions() {
        const store = window.PaperStore;
        const select = document.getElementById('paperAiReferenceKey');
        if (select) {
            select.replaceChildren();
            const addOption = (value, text) => {
                const option = document.createElement('option');
                option.value = value;
                option.textContent = text;
                select.appendChild(option);
            };
            addOption('', '自动参考近年真题');
            store.aiReferenceExams.forEach(exam => {
                if (!exam || typeof exam.key !== 'string') return;
                addOption(exam.key, `${exam.title || exam.key}（${Number(exam.question_count) || 0}题${exam.completeness_note ? '，' + exam.completeness_note : ''}）`);
            });
            if (store.aiReferenceKey && !store.aiReferenceExams.some(exam => exam.key === store.aiReferenceKey)) {
                addOption(store.aiReferenceKey, '原参考卷（请重新加载核对）');
            }
            select.value = store.aiReferenceKey;
            select.disabled = store.aiReferenceMode === 'none' || store.aiReferenceLoading;
        }
        const status = document.getElementById('paperAiReferenceStatus');
        if (status) status.textContent = store.aiReferenceMode === 'none' ? '按当前选题要求与筛选选题。'
            : store.aiReferenceLoading ? '正在读取库中近年高考参考卷…'
            : store.aiReferenceError || (store.aiReferenceLoaded
                ? (store.aiReferenceExams.length ? `可参考 ${store.aiReferenceExams.length} 份库内真题，完整性以各卷说明为准。` : '库中未找到可用的近年高考参考卷，选题时会说明参考不足。')
                : '展开后读取库内真题参考。');
        const retry = document.getElementById('paperAiReferenceRetryBtn');
        if (retry) retry.hidden = store.aiReferenceMode === 'none' || !store.aiReferenceError || store.aiReferenceLoading;
    }

    window.loadPaperReferenceExams = async function (retry = false) {
        const store = window.PaperStore;
        if (store.aiReferenceMode === 'none' || store.aiReferenceLoading || (store.aiReferenceLoaded && !retry)) return;
        store.aiReferenceLoading = true;
        store.aiReferenceError = '';
        renderPaperAiReferenceOptions();
        try {
            const response = await fetch('/api/paper/reference-exams');
            const data = await response.json();
            if (!response.ok || data.status !== 'success' || !Array.isArray(data.data)) {
                throw new Error(paperAiResponseMessage(data, '参考卷读取失败，请重试。'));
            }
            store.aiReferenceExams = data.data.filter(exam => exam && typeof exam.key === 'string');
            store.aiReferenceLoaded = true;
        } catch (error) {
            store.aiReferenceError = error.message || '参考卷读取失败，请重试。';
        } finally {
            store.aiReferenceLoading = false;
            renderPaperAiReferenceOptions();
        }
    };

    window.updatePaperAiReferenceMode = function (value) {
        window.PaperStore.aiReferenceMode = value === 'none' ? 'none' : 'recent_gaokao';
        renderPaperAiReferenceOptions();
        if (window.PaperStore.aiReferenceMode === 'recent_gaokao') window.loadPaperReferenceExams();
    };

    function paperAiResponseMessage(data, fallback) {
        if (!data || typeof data !== 'object') return fallback;
        const detail = data.detail || data.message;
        if (typeof detail === 'string' && detail) return detail;
        if (detail && typeof detail.message === 'string') return detail.message;
        if (Array.isArray(detail)) return detail.map(item => item && item.msg).filter(Boolean).join('；') || fallback;
        return fallback;
    }

    function activePaperSearchRules() {
        return (window.PaperStore.keywordRules || []).map(({field, operator, keyword}) => ({
            field, operator, keyword: keyword.trim()
        })).filter(rule => rule.keyword);
    }

    function getPaperAiSelectionRequest() {
        const store = window.PaperStore;
        const f = store.filters;
        const input = document.getElementById('paperAiPromptInput');
        return {
            prompt: input ? input.value.trim() : (store.aiSelectionPrompt || '').trim(),
            expected_version_code: window.activeCurriculumVersion || null,
            limit: Number(store.aiSelectionLimit),
            reference_mode: store.aiReferenceMode,
            reference_key: store.aiReferenceMode === 'none' ? '' : store.aiReferenceKey,
            exclude_ids: store.cart.map(item => Number(item.id)),
            paper_type: store.meta.paper_type,
            compulsory: f.compulsory,
            chapter: f.chapter,
            knowledge: f.knowledge,
            question_type: f.question_type,
            difficulty: f.difficulty,
            keyword: f.keyword,
            search_rules: activePaperSearchRules(),
            ...KnowledgePointState.filter('paper')
        };
    }

    function getPaperAiSelectionSignature() {
        return JSON.stringify({
            request: getPaperAiSelectionRequest(),
            cart: getPaperCartSignature(),
            filters: window.PaperStore.filters,
            meta: window.PaperStore.meta,
            workspace: window.PaperStore.activeWorkspace
        });
    }

    let paperAiSelectionInFlight = false;
    function setPaperAiSelectionBusy(busy) {
        window.PaperStore.aiSelectionBusy = busy;
        const button = document.getElementById('paperAiSelectBtn');
        if (!button) return;
        button.disabled = busy;
        button.setAttribute('aria-busy', String(busy));
        button.textContent = busy ? '正在选题…' : '开始选题';
    }

    window.triggerAiPaperSelect = async function () {
        if (paperAiSelectionInFlight) {
            if (window.showToast) window.showToast('选题正在进行，请等待本次结果。', 'info');
            return;
        }
        const request = getPaperAiSelectionRequest();
        if (!request.prompt) {
            if (window.showToast) window.showToast('请先输入智能选题要求', 'warning');
            return;
        }
        if (!Number.isInteger(request.limit) || request.limit < 1 || request.limit > 30) {
            if (window.showToast) window.showToast('新增题量请输入 1 到 30 的整数。', 'warning');
            return;
        }
        const expectedSignature = getPaperAiSelectionSignature();
        const expectedCart = window.PaperStore.cart;
        const expectedMeta = window.PaperStore.meta;
        const selectionCurrent = () => window.PaperStore.cart === expectedCart
            && window.PaperStore.meta === expectedMeta
            && getPaperAiSelectionSignature() === expectedSignature;
        paperAiSelectionInFlight = true;
        setPaperAiSelectionBusy(true);
        try {
            if (window.showToast) window.showToast('正在结合选题要求与库内参考遴选题目…', 'info');
            const response = await fetch('/api/paper/ai-select', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(request)
            });
            const data = await response.json();
            if (!selectionCurrent()) {
                if (window.showToast) window.showToast('卷面、教材或选题条件已变化，本次结果未加入，请按当前条件重新选题。', 'warning');
                return;
            }
            if (!response.ok) throw new Error(paperAiResponseMessage(data, `选题请求失败（HTTP ${response.status}）`));
            if (data.status !== 'success' || !Array.isArray(data.data)) {
                throw new Error(paperAiResponseMessage(data, '未取得可用的选题结果。'));
            }
            // Explicit counts and mixed type quotas in the prompt may override
            // the default count. Follow the validated server plan without truncating it.
            const plannedCount = Number(data.selection_summary && data.selection_summary.requested);
            const effectiveLimit = Number.isInteger(plannedCount) && plannedCount >= 1 && plannedCount <= 30
                ? plannedCount : request.limit;
            let addedCount = 0;
            data.data.forEach(q => {
                const qid = Number(q && q.id);
                if (addedCount >= effectiveLimit || !Number.isInteger(qid) || qid <= 0 || window.isInCart(qid)) return;
                const suggestedScore = Number(q.suggested_score);
                const score = Number.isFinite(suggestedScore) && suggestedScore > 0 && suggestedScore <= 1000
                    ? suggestedScore : q.question_type === 'detailed_answer' ? 12 : 5;
                window.PaperStore.cart.push({ id: qid, score });
                window.PaperStore.questionsMap[qid] = q;
                addedCount++;
            });
            const warnings = Array.isArray(data.warnings) ? data.warnings.filter(item => typeof item === 'string' && item) : [];
            const analysis = typeof data.ai_analysis === 'string' ? data.ai_analysis.trim() : '';
            const countNote = `本次新增 ${addedCount} / ${effectiveLimit} 题；当前卷面共 ${window.PaperStore.cart.length} 题。`;
            window.PaperStore.meta.ai_analysis = [countNote, analysis, warnings.length ? `提示：\n${warnings.join('\n')}` : ''].filter(Boolean).join('\n\n');
            window.PaperStore.meta.ai_model_used = data.fallback ? '本地规则选题' : (data.model_used || 'AI');
            window.PaperStore.meta.ai_selection_summary = data.selection_summary || null;
            window.PaperStore.meta.ai_reference_profile = data.reference_profile || null;
            saveMetaToStorage();
            saveCartToStorage();
            renderPart3QuestionStream();
            window.renderPaperCanvas();
            if (window.showToast) {
                const hasShortfall = addedCount < effectiveLimit || Number(data.selection_summary && data.selection_summary.shortfall) > 0;
                const limited = Boolean(data.fallback) || warnings.length > 0 || hasShortfall;
                const suffix = data.fallback ? '，本次使用本地规则，请核对选题依据。'
                    : hasShortfall ? '，未达到目标题量，请查看选题说明。'
                    : warnings.length ? '，请查看选题提示。' : '。';
                window.showToast(`已新增 ${addedCount} / ${effectiveLimit} 道题${suffix}`, limited ? 'warning' : 'success');
            }
        } catch (error) {
            if (window.showToast) window.showToast(error.message || '智能选题请求异常，请重试。', 'error');
        } finally {
            paperAiSelectionInFlight = false;
            setPaperAiSelectionBusy(false);
        }
    };

    window.clearAiAnalysis = function () {
        delete window.PaperStore.meta.ai_analysis;
        delete window.PaperStore.meta.ai_model_used;
        delete window.PaperStore.meta.ai_selection_summary;
        delete window.PaperStore.meta.ai_reference_profile;
        saveMetaToStorage();
        window.renderPaperCanvas();
    };

    function getPaperStreamPageNumbers(currentPage, totalPages) {
        const safeTotalPages = Math.max(1, parseInt(totalPages, 10) || 1);
        const safeCurrentPage = clampPaperStreamPage(currentPage, safeTotalPages);
        if (safeTotalPages <= 7) {
            return Array.from({ length: safeTotalPages }, (_, index) => index + 1);
        }

        const pages = [1];
        const windowStart = Math.max(2, safeCurrentPage - 1);
        const windowEnd = Math.min(safeTotalPages - 1, safeCurrentPage + 1);
        if (windowStart > 2) pages.push(null);
        for (let page = windowStart; page <= windowEnd; page += 1) pages.push(page);
        if (windowEnd < safeTotalPages - 1) pages.push(null);
        pages.push(safeTotalPages);
        return pages;
    }

    function renderPaperStreamPagination(tabName, currentPage, total, totalPages) {
        const safeTotal = Math.max(0, parseInt(total, 10) || 0);
        const safeTotalPages = Math.max(1, parseInt(totalPages, 10) || 1);
        const safeCurrentPage = clampPaperStreamPage(currentPage, safeTotalPages);
        const pageNumbers = getPaperStreamPageNumbers(safeCurrentPage, safeTotalPages);
        const pageDigits = Math.max(3, String(safeTotalPages).length);
        const baseButtonClass = 'min-w-[32px] h-8 px-2 rounded-lg border text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-35';
        const inactiveButtonClass = `${baseButtonClass} border-slate-200 bg-white text-slate-600 hover:border-brand-200 hover:text-brand-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300`;

        return `
            <nav class="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200/70 pt-4 dark:border-slate-700/70"
                aria-label="${tabName === 'selected' ? '已选试题' : '全库试题'}分页">
                <span class="text-xs text-slate-500 dark:text-slate-400">共 ${safeTotal} 题 / ${safeTotalPages} 页</span>
                <div class="flex flex-wrap items-center justify-end gap-1.5">
                    <button type="button" onclick="window.changePaperStreamPage('${tabName}', ${safeCurrentPage - 1})"
                        ${safeCurrentPage <= 1 ? 'disabled' : ''}
                        class="${inactiveButtonClass}">
                        上一页
                    </button>
                    ${pageNumbers.map(page => page === null
                        ? '<span class="min-w-[24px] text-center text-xs text-slate-400" aria-hidden="true">…</span>'
                        : `<button type="button" onclick="window.changePaperStreamPage('${tabName}', ${page})"
                            ${page === safeCurrentPage ? 'aria-current="page"' : ''}
                            class="${page === safeCurrentPage
                                ? `${baseButtonClass} border-brand-500 bg-brand-600 text-white shadow-sm`
                                : inactiveButtonClass}">
                            ${page}
                        </button>`).join('')}
                    <button type="button" onclick="window.changePaperStreamPage('${tabName}', ${safeCurrentPage + 1})"
                        ${safeCurrentPage >= safeTotalPages ? 'disabled' : ''}
                        class="${inactiveButtonClass}">
                        下一页
                    </button>
                </div>
                ${safeTotalPages > 1 ? `
                    <form class="flex items-center gap-1.5" style="--pagination-digits-width: ${pageDigits}ch"
                        onsubmit="event.preventDefault(); window.changePaperStreamPage('${tabName}', this.elements.page.valueAsNumber)">
                        <label class="pagination-page-label text-slate-500 dark:text-slate-400">第
                            <input type="number" name="page" aria-label="跳转页码" inputmode="numeric"
                                min="1" max="${safeTotalPages}" step="1" required value="${safeCurrentPage}"
                                class="pagination-jump-input h-8">
                            页
                        </label>
                        <button type="submit" class="${inactiveButtonClass}">跳转</button>
                    </form>
                ` : ''}
            </nav>
        `;
    }

    function scrollPaperQuestionStreamToTop() {
        const stream = document.getElementById('paperQuestionStream');
        // Keep pagination inside the list: scrollIntoView also scrolls the page's ancestors.
        if (stream) stream.scrollTop = 0;
    }

    window.retryPaperBankQuestions = async function () {
        const pagination = window.PaperStore.streamPagination.all;
        const shouldRender = await fetchBankQuestions(pagination.retryPage || pagination.page || 1);
        if (shouldRender) renderPart3QuestionStream();
    };

    window.retryPaperCartQuestions = async function () {
        const actionKey = 'reload-cart';
        if (!beginPaperAction(actionKey, '重新加载卷面')) return;
        const expectedSignature = getPaperCartSignature();
        const expectedCart = window.PaperStore.cart;
        const expectedLoadState = window.PaperStore.cartQuestionLoad;
        let freshConfirmedMissingIds = [];
        try {
            const loadingPromise = ensureCartQuestionsLoaded({
                revalidateAll: true,
                onConfirmedMissing(ids) { freshConfirmedMissingIds = ids; }
            });
            renderPart3QuestionStream();
            window.renderPaperCanvas();
            await loadingPromise;
            if (!isPaperCartSnapshotCurrent(expectedSignature, '重新加载')) return;
            if (window.PaperStore.cart !== expectedCart
                    || window.PaperStore.cartQuestionLoad !== expectedLoadState) {
                if (window.showToast) window.showToast('卷面状态已变化，请重新操作。', 'warning');
                return;
            }
            removeConfirmedMissingPaperCartQuestions(freshConfirmedMissingIds, true);
        } finally {
            finishPaperAction(actionKey);
            renderPart3QuestionStream();
            window.renderPaperCanvas();
        }
    };

    window.removeMissingPaperCartQuestions = function () {
        return removeConfirmedMissingPaperCartQuestions();
    };

    function removeConfirmedMissingPaperCartQuestions(requestedIds = null, skipConfirmation = false) {
        const loadState = window.PaperStore.cartQuestionLoad;
        if (loadState.loading || cartQuestionsLoadPromise) return;
        const allowedIds = requestedIds === null ? null : new Set(
            Array.from(requestedIds).map(qid => parseInt(qid, 10))
        );
        const removableIds = new Set(
            (loadState.confirmedMissingIds || [])
                .map(qid => parseInt(qid, 10))
                .filter(qid => qid && (allowedIds === null || allowedIds.has(qid))
                    && window.PaperStore.cart.some(
                    item => parseInt(item.id, 10) === qid
                ))
        );
        if (removableIds.size === 0) {
            renderPart3QuestionStream();
            window.renderPaperCanvas();
            return;
        }
        if (!skipConfirmation
                && !confirm(`确定从卷面移除这 ${removableIds.size} 道已失效题目吗？其他已选题目会保留。`)) return;

        const previousLength = window.PaperStore.cart.length;
        window.PaperStore.cart = window.PaperStore.cart.filter(item => {
            return !removableIds.has(parseInt(item.id, 10));
        });
        const removedCount = previousLength - window.PaperStore.cart.length;
        removableIds.forEach(qid => {
            window.PaperStore.expandedAnswerIds.delete(qid);
            delete window.PaperStore.answerErrors[qid];
            delete window.PaperStore.answerCache[qid];
        });
        loadState.loading = false;
        loadState.confirmedMissingIds = (loadState.confirmedMissingIds || [])
            .filter(qid => !removableIds.has(parseInt(qid, 10)));
        loadState.failedIds = (loadState.failedIds || [])
            .filter(qid => !removableIds.has(parseInt(qid, 10)));
        loadState.missingIds = getMissingCartQuestionIds();
        loadState.error = buildCartQuestionLoadError(
            loadState.confirmedMissingIds,
            loadState.failedIds
        );
        saveCartToStorage();
        clampStoredPaperStreamPages();
        renderPart3QuestionStream();
        window.renderPaperCanvas();
        if (removedCount > 0 && window.showToast) {
            window.showToast(`已移除 ${removedCount} 道失效题目，其他已选题目已保留。`, 'success');
        }
    }

    window.changePaperStreamPage = async function (tabName, requestedPage) {
        if (!['all', 'selected'].includes(tabName)) return;

        if (tabName === 'selected') {
            window.PaperStore.streamPagination.selected.page = clampPaperStreamPage(
                requestedPage,
                getSelectedPaperTotalPages()
            );
            await ensureCartQuestionsLoaded();
            renderPart3QuestionStream();
            scrollPaperQuestionStreamToTop();
            return;
        }

        const allPagination = window.PaperStore.streamPagination.all;
        const targetPage = clampPaperStreamPage(requestedPage, allPagination.totalPages);
        if (targetPage === allPagination.page) return;
        const shouldRender = await fetchBankQuestions(targetPage);
        if (shouldRender) {
            renderPart3QuestionStream();
            scrollPaperQuestionStreamToTop();
        }
    };

    // Switch Part 3 Tab ('all' or 'selected') while preserving each tab's page.
    window.switchPaperStreamTab = async function (tabName) {
        if (!['all', 'selected'].includes(tabName)) return;
        window.PaperStore.filters.tab = tabName;
        clampStoredPaperStreamPages();
        if (tabName === 'selected') {
            const loadingPromise = ensureCartQuestionsLoaded();
            renderPart3QuestionStream();
            await loadingPromise;
        }
        renderPart3QuestionStream();
        scrollPaperQuestionStreamToTop();
    };

    function getPaperQuestionAnswerState(q) {
        const answerExpanded = window.PaperStore.expandedAnswerIds.has(q.id);
        const answerLoading = window.PaperStore.answerLoadingIds.has(q.id);
        const answerError = window.PaperStore.answerErrors[q.id] || '';
        const answerCached = hasCachedPaperAnswer(q.id);
        const answerText = answerCached ? window.PaperStore.answerCache[q.id] : '';
        const answerAvailabilityKnown = typeof q.has_answer === 'boolean' || answerCached;
        const hasAnswer = Boolean((answerText || '').trim()) || q.has_answer === true || !answerAvailabilityKnown;

        let answerBodyHtml = '';
        if (answerExpanded) {
            if (answerLoading) {
                answerBodyHtml = `
                    <div class="flex items-center justify-center gap-2 py-5 text-xs text-slate-500 dark:text-slate-400" aria-live="polite">
                        <i class="fa-solid fa-spinner fa-spin text-brand-500"></i>
                        <span>正在加载答案与解析...</span>
                    </div>
                `;
            } else if (answerError) {
                answerBodyHtml = `
                    <div class="flex flex-wrap items-center justify-between gap-2 py-3 text-xs text-rose-600 dark:text-rose-300" role="alert">
                        <span><i class="fa-solid fa-circle-exclamation mr-1"></i>${escapeHtml(answerError)}</span>
                        <button type="button" onclick="window.retryPaperQuestionAnswer(${q.id})"
                            class="px-3 py-1.5 rounded-lg border border-rose-200 bg-white hover:bg-rose-50 font-semibold transition-colors dark:bg-slate-800 dark:border-rose-900/60 dark:hover:bg-slate-700">
                            重试
                        </button>
                    </div>
                `;
            } else if ((answerText || '').trim()) {
                answerBodyHtml = typeof window.parseMarkdownWithMath === 'function'
                    ? window.parseMarkdownWithMath(answerText, {}, {
                        field: 'answer_markdown', source: answerText, sourceQuestionId: q.id, originalSource: answerText,
                        references: Array.isArray(q.question_references) ? q.question_references : [],
                        isCurrent: () => window.PaperStore.answerCache[q.id] === answerText
                            && window.PaperStore.expandedAnswerIds.has(q.id)
                    })
                    : window.MathBankSafe.sanitizeRichHtml(answerText);
            } else {
                answerBodyHtml = '<p class="py-3 text-xs text-slate-400 italic">本题暂无答案与解析。</p>';
            }
        }
        return { answerExpanded, answerLoading, hasAnswer, answerBodyHtml };
    }

    function renderPaperAnswerMath(qid) {
        const answerEl = document.getElementById(`paper-q-answer-content-${qid}`);
        if (!answerEl || window.PaperStore.answerLoadingIds.has(qid)
                || window.PaperStore.answerErrors[qid] || typeof renderMathInElement !== 'function') return;
        try {
            renderMathInElement(answerEl, {
                delimiters: [
                    { left: '$$', right: '$$', display: true },
                    { left: '$', right: '$', display: false },
                    { left: '\\(', right: '\\)', display: false },
                    { left: '\\[', right: '\\]', display: true }
                ],
                throwOnError: false
            });
        } catch (e) { }
        initializeAutoFigureSizing(answerEl);
    }

    function refreshPaperQuestionReferenceStem(question) {
        if (window.PaperStore.cart.some(item => Number(item.id) === Number(question.id))) {
            schedulePaperReferenceCanvasRefresh();
        }
        const stem = document.getElementById(`paper-q-render-${question.id}`);
        if (!stem) return;
        const scrollLeft = stem.scrollLeft;
        const formulaScrolls = Array.from(stem.querySelectorAll('.katex-display')).map(node => node.scrollLeft);
        stem.innerHTML = formatQuestionContentHtml(question.content, question.id,
            getQuestionFigAlign(question), false, false, getQuestionFigSize(question), question.image_layouts || {});
        try {
            renderMathInElement(stem, {
                delimiters: [
                    {left: '$$', right: '$$', display: true}, {left: '$', right: '$', display: false},
                    {left: '\\(', right: '\\)', display: false}, {left: '\\[', right: '\\]', display: true}
                ], throwOnError: false
            });
            if (typeof window.adaptChoicesGridLayout === 'function') window.adaptChoicesGridLayout(stem);
        } catch (_) { }
        initializeAutoFigureSizing(stem);
        stem.scrollLeft = scrollLeft;
        Array.from(stem.querySelectorAll('.katex-display')).forEach((node, index) => {
            node.scrollLeft = formulaScrolls[index] || 0;
        });
    }

    let referenceCanvasFrame = null;
    let referenceCanvasPending = false;
    const referenceCanvasComposing = new Set();
    function hasActiveReferenceCanvasEditor(canvas) {
        if (!canvas) return false;
        for (const element of referenceCanvasComposing) {
            if (!element.isConnected) referenceCanvasComposing.delete(element);
            else if (canvas.contains(element)) return true;
        }
        const active = document.activeElement;
        return Boolean(active && canvas.contains(active) && (
            active.matches('input,textarea,select') || active.isContentEditable
            || active.closest('[contenteditable="true"],[contenteditable=""]')
        ));
    }
    function schedulePaperReferenceCanvasRefresh() {
        referenceCanvasPending = true;
        if (referenceCanvasFrame !== null) return;
        referenceCanvasFrame = requestAnimationFrame(() => {
            referenceCanvasFrame = null;
            const canvas = document.getElementById('paperCanvasSection');
            // Reference updates arrive independently of title/field input.
            // Replacing the canvas during focus or IME composition would lose
            // the editable node, caret and unfinished composition text.
            if (hasActiveReferenceCanvasEditor(canvas)) return;
            referenceCanvasPending = false;
            const scrollTop = canvas ? canvas.scrollTop : 0;
            window.renderPaperCanvas();
            if (canvas) canvas.scrollTop = scrollTop;
        });
    }
    if (typeof document.addEventListener === 'function') {
        document.addEventListener('compositionstart', event => {
            const canvas = document.getElementById('paperCanvasSection');
            if (canvas && canvas.contains(event.target)) referenceCanvasComposing.add(event.target);
        }, true);
        document.addEventListener('compositionend', event => {
            referenceCanvasComposing.delete(event.target);
            if (referenceCanvasPending) schedulePaperReferenceCanvasRefresh();
        }, true);
        document.addEventListener('blur', event => {
            const canvas = document.getElementById('paperCanvasSection');
            if (referenceCanvasPending && canvas && canvas.contains(event.target)) schedulePaperReferenceCanvasRefresh();
        }, true);
    }

    function updatePaperQuestionAnswer(qid) {
        const stream = document.getElementById('paperQuestionStream');
        const button = document.getElementById(`paper-answer-toggle-${qid}`);
        const section = document.getElementById(`paper-q-answer-${qid}`);
        const content = document.getElementById(`paper-q-answer-content-${qid}`);
        const q = window.PaperStore.questionsMap[qid];
        // A delayed response must not replace a newly selected page or workspace.
        if (!stream || !button || !section || !content || !q) return;
        const streamTop = stream.getBoundingClientRect().top;
        const anchor = Array.from(stream.querySelectorAll('.paper-resource-card'))
            .find(card => card.getBoundingClientRect().bottom > streamTop);
        const anchorTop = anchor ? anchor.getBoundingClientRect().top : null;
        const { answerExpanded, answerLoading, hasAnswer, answerBodyHtml } = getPaperQuestionAnswerState(q);
        const hint = answerExpanded ? '收起本题答案与解析' : (hasAnswer ? '查看本题答案与解析' : '本题暂无答案');
        button.setAttribute('aria-expanded', String(answerExpanded));
        button.setAttribute('aria-busy', String(answerLoading));
        button.setAttribute('data-tooltip', hint);
        button.disabled = !hasAnswer && !answerExpanded;
        button.classList.toggle('is-expanded', answerExpanded);
        button.querySelector('i').className = `fa-solid ${answerLoading ? 'fa-spinner fa-spin' : (answerExpanded ? 'fa-eye-slash' : 'fa-eye')}`;
        button.querySelector('span').textContent = answerLoading ? '加载中' : (answerExpanded ? '收起答案' : (hasAnswer ? '查看答案' : '暂无答案'));
        section.hidden = !answerExpanded;
        content.innerHTML = answerBodyHtml;
        if (answerExpanded) renderPaperAnswerMath(qid);
        const collapseButton = document.getElementById('paperCollapseAnswersBtn');
        if (collapseButton) {
            const hasExpanded = Array.from(stream.querySelectorAll('.paper-answer-toggle'))
                .some(item => item.getAttribute('aria-expanded') === 'true');
            collapseButton.style.visibility = hasExpanded ? 'visible' : 'hidden';
            collapseButton.disabled = !hasExpanded;
        }
        // Measure at completion, so users can keep scrolling while the request runs.
        if (anchor && anchor.isConnected) {
            stream.scrollTop += anchor.getBoundingClientRect().top - anchorTop;
        }
    }

    let paperStreamLayoutRevision = 0;
    let paperStreamLayoutFrame = null;

    // Render Part 3: Full-Width Question Stream
