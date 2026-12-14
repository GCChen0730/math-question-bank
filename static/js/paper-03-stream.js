'use strict';
    function renderPart3QuestionStream() {
        const container = document.getElementById('paperQuestionStream');
        if (!container) return;
        const layoutRevision = ++paperStreamLayoutRevision;
        if (paperStreamLayoutFrame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(paperStreamLayoutFrame);
        paperStreamLayoutFrame = null;
        const savedScrollTop = container.scrollTop;
        const activeWorkspace = window.PaperStore.activeWorkspace;

        const cart = window.PaperStore.cart;
        const bankQuestions = window.PaperStore.bankQuestions;
        const currentTab = window.PaperStore.filters.tab || 'all';
        const candidateLabel = window.PaperStore.filters.keyword?.trim() || paperFilterCount() ? '筛选结果' : '全库试题';
        const pagination = window.PaperStore.streamPagination;
        const cartLoadState = window.PaperStore.cartQuestionLoad;
        clampStoredPaperStreamPages();
        container.setAttribute(
            'aria-busy',
            (currentTab === 'all' ? pagination.all.loading : cartLoadState.loading) ? 'true' : 'false'
        );

        // Prepare one page while retaining the full-cart index for reorder actions.
        let displayEntries = [];
        let currentPage = pagination.all.page;
        let total = pagination.all.total;
        let totalPages = pagination.all.totalPages;
        if (currentTab === 'selected') {
            total = cart.length;
            totalPages = getSelectedPaperTotalPages();
            currentPage = clampPaperStreamPage(pagination.selected.page, totalPages);
            pagination.selected.page = currentPage;
            const startIndex = (currentPage - 1) * PAPER_STREAM_PAGE_SIZE;
            displayEntries = cart
                .slice(startIndex, startIndex + PAPER_STREAM_PAGE_SIZE)
                .map((item, pageIndex) => ({
                    question: window.PaperStore.questionsMap[item.id],
                    cartIndex: startIndex + pageIndex
                }))
                .filter(entry => Boolean(entry.question));
        } else {
            currentPage = clampPaperStreamPage(pagination.all.page, pagination.all.totalPages);
            pagination.all.page = currentPage;
            displayEntries = bankQuestions.map(question => ({ question, cartIndex: -1 }));
        }
        const displayList = displayEntries.map(entry => entry.question);
        const hasVisibleExpandedAnswers = displayList.some(
            q => q && window.PaperStore.expandedAnswerIds.has(q.id)
        );

        let html = `
            <!-- Part 3 Stream Header Bar -->
            <div id="paperQuestionStreamTop" class="flex flex-wrap items-center justify-between gap-2 pb-3 mb-4 border-b border-slate-200/60 dark:border-slate-700/60">
                <div class="flex items-center space-x-1.5 bg-slate-200/60 p-1 rounded-xl dark:bg-slate-800">
                    <button type="button" onclick="switchPaperStreamTab('all')" aria-pressed="${currentTab === 'all'}"
                        class="px-3 py-1 rounded-lg text-xs font-bold transition-all ${currentTab === 'all' ? 'bg-white text-brand-600 shadow-sm dark:bg-slate-700 dark:text-brand-200' : 'text-slate-500 hover:text-slate-800 dark:text-slate-400'}">
                        ${candidateLabel} (${Number.isInteger(pagination.all.total) ? pagination.all.total : '—'})
                    </button>
                    <button type="button" onclick="switchPaperStreamTab('selected')" aria-pressed="${currentTab === 'selected'}"
                        class="px-3 py-1 rounded-lg text-xs font-bold transition-all ${currentTab === 'selected' ? 'bg-white text-brand-600 shadow-sm dark:bg-slate-700 dark:text-brand-200' : 'text-slate-500 hover:text-slate-800 dark:text-slate-400'}">
                        已选试题 (${cart.length})
                    </button>
                </div>

                <div class="flex flex-wrap items-center justify-end gap-3">
                    <button type="button" id="paperCollapseAnswersBtn" onclick="window.collapseAllPaperAnswers()"
                        aria-label="收起全部答案" title="收起全部答案" ${hasVisibleExpandedAnswers ? '' : 'disabled'}
                        style="visibility: ${hasVisibleExpandedAnswers ? 'visible' : 'hidden'}"
                        class="paper-collapse-answers text-xs font-medium text-slate-500 hover:text-brand-600">
                        <i class="fa-solid fa-eye-slash" aria-hidden="true"></i>
                    </button>
                </div>
            </div>
        `;

        if (currentTab === 'all' && pagination.all.loading) {
            html += `
                <div class="ui-state ui-state-loading min-h-[220px] rounded-2xl border border-slate-200/80 bg-white/60 dark:border-slate-700 dark:bg-slate-800/50" role="status" aria-live="polite">
                    <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-spinner fa-spin"></i></span>
                    <strong class="ui-state-title">正在加载题库第 ${pagination.all.retryPage || 1} 页</strong>
                    <span class="ui-state-description">正在读取当前筛选条件下的题目资源。</span>
                </div>
            `;
            container.innerHTML = html;
            return;
        }

        if (currentTab === 'all' && pagination.all.error) {
            html += `
                <div class="ui-state ui-state-error min-h-[220px] rounded-2xl border border-rose-200 bg-rose-50/60 px-5 dark:border-rose-900/60 dark:bg-rose-950/30" role="alert">
                    <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-circle-exclamation"></i></span>
                    <strong class="ui-state-title">${escapeHtml(pagination.all.error)}</strong>
                    <span class="ui-state-description">${Number.isInteger(pagination.all.total)
                        ? `上次成功加载时共 ${pagination.all.total} 题，本次请求尚未完成。`
                        : '当前筛选结果总数尚未确认。'}</span>
                    <button type="button" onclick="window.retryPaperBankQuestions()" class="ui-state-action">重新加载</button>
                </div>
            `;
            container.innerHTML = html;
            return;
        }

        if (currentTab === 'selected' && cartLoadState.error) {
            html += `
                <div class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200" role="alert">
                    <span><i class="fa-solid fa-triangle-exclamation mr-1.5"></i>${escapeHtml(cartLoadState.error)}</span>
                    <span class="flex flex-wrap items-center gap-2">
                        <button type="button" onclick="window.retryPaperCartQuestions()" ${cartLoadState.loading ? 'disabled' : ''} aria-busy="${cartLoadState.loading ? 'true' : 'false'}" class="rounded-lg border border-amber-300 bg-white px-3 py-1.5 font-semibold hover:bg-amber-100 disabled:cursor-wait disabled:opacity-60 dark:border-amber-800 dark:bg-slate-800 dark:hover:bg-slate-700">重新加载</button>
                        ${(cartLoadState.confirmedMissingIds || []).length > 0 ? `
                            <button type="button" onclick="window.removeMissingPaperCartQuestions()" class="rounded-lg border border-rose-300 bg-white px-3 py-1.5 font-semibold text-rose-600 hover:bg-rose-50 dark:border-rose-800 dark:bg-slate-800 dark:text-rose-300 dark:hover:bg-slate-700">只移除确认失效题</button>
                        ` : ''}
                    </span>
                </div>
            `;
        } else if (currentTab === 'selected' && cartLoadState.loading) {
            html += `
                <div class="mb-4 flex items-center gap-2 rounded-xl border border-brand-200 bg-brand-50/60 px-4 py-3 text-xs text-brand-700 dark:border-brand-900/60 dark:bg-brand-900/30 dark:text-brand-200" role="status" aria-live="polite">
                    <i class="fa-solid fa-spinner fa-spin"></i><span>正在加载已选题目...</span>
                </div>
            `;
        }

        if (displayList.length === 0) {
            const emptyTitle = currentTab === 'selected'
                ? (cart.length > 0 ? '已选题目暂未载入' : '尚未选择试题')
                : '未找到符合条件的题目';
            const emptyDescription = currentTab === 'selected'
                ? (cart.length > 0 ? '请重新加载已选题目后再预览或导出试卷。' : `从「${candidateLabel}」中加入的题目会按卷面顺序显示。`)
                : '请在上方调节学段、章节、题型、难度或搜索条件。';
            html += `
                <div class="ui-state ui-state-empty py-20 bg-white/50 backdrop-blur-md rounded-2xl border border-dashed border-slate-300 dark:bg-slate-800/40 dark:border-slate-700">
                    <div class="ui-state-icon w-12 h-12 rounded-2xl bg-brand-50 text-brand-500 flex items-center justify-center text-xl dark:bg-slate-800">
                        <i class="fa-solid fa-folder-open"></i>
                    </div>
                    <h4 class="ui-state-title font-semibold text-slate-700 dark:text-slate-200">${emptyTitle}</h4>
                    <p class="ui-state-description text-xs text-slate-500 max-w-xs text-center">${emptyDescription}</p>
                </div>
            `;
            html += renderPaperStreamPagination(currentTab, currentPage, total, totalPages);
            container.innerHTML = html;
            return;
        }

        html += `<div class="space-y-4">`;

        displayEntries.forEach((entry) => {
            const q = entry.question;
            const cartIndex = entry.cartIndex;
            const inCart = window.isInCart(q.id);
            const cartItem = cart.find(it => it.id === q.id);
            const currentScore = cartItem ? cartItem.score : (q.question_type === 'detailed_answer' ? 12 : 5);
            const qTypeLabel = getQuestionTypeCn(q.question_type);
            const diffTag = getDifficultyBadge(q.difficulty);
            const usageCount = q.usage_count || 0;
            const questionSource = typeof q.source === 'string' ? q.source.trim() : '';
            seedPaperAnswerCache(q);
            const { answerExpanded, answerLoading, hasAnswer, answerBodyHtml } = getPaperQuestionAnswerState(q);

            const cardBorderClass = inCart 
                ? 'border-brand-500 ring-2 ring-brand-500/20 bg-brand-50/10 dark:border-brand-500/60 dark:bg-brand-900/20'
                : 'border-slate-200/80 hover:border-brand-200/80 bg-white/80 dark:bg-slate-800/80 dark:border-slate-700/70';

            html += `
                <div data-paper-question-id="${q.id}" class="paper-resource-card p-5 rounded-2xl border ${cardBorderClass} shadow-sm hover:shadow-md transition-all">
                    <!-- Card Top Controls Bar -->
                    <div class="paper-resource-header">
                        <div class="paper-resource-heading">
                            <span class="font-bold text-slate-800 dark:text-slate-100 text-sm">#${escapeHtml(q.seq_num !== undefined ? q.seq_num : q.id)}</span>
                            <span class="px-2 py-0.5 rounded-lg text-xs font-semibold bg-brand-50 text-brand-600 border border-brand-200/50 dark:bg-brand-900/30 dark:text-brand-200 dark:border-brand-900/50">${escapeHtml(qTypeLabel)}</span>
                                ${inCart && currentTab === 'selected' ? `
                                    <button onclick="window.movePaperQuestion(${cartIndex}, 'up')" ${cartIndex === 0 ? 'disabled' : ''}
                                        class="paper-resource-reorder" title="上移" aria-label="上移本题">
                                        <i class="fa-solid fa-arrow-up text-xs"></i>
                                    </button>
                                    <button onclick="window.movePaperQuestion(${cartIndex}, 'down')" ${cartIndex === cart.length - 1 ? 'disabled' : ''}
                                        class="paper-resource-reorder" title="下移" aria-label="下移本题">
                                        <i class="fa-solid fa-arrow-down text-xs"></i>
                                    </button>
                                ` : ''}

                        </div>

                        <div class="paper-resource-actions">
                            <button type="button" id="paper-answer-toggle-${q.id}"
                                onclick="window.togglePaperQuestionAnswer(${q.id})"
                                aria-expanded="${answerExpanded ? 'true' : 'false'}"
                                aria-controls="paper-q-answer-${q.id}" aria-busy="${answerLoading ? 'true' : 'false'}"
                                ${!hasAnswer && !answerExpanded ? 'disabled' : ''}
                                title="${answerExpanded ? '收起本题答案与解析' : (hasAnswer ? '查看本题答案与解析' : '本题暂无答案')}"
                                class="paper-answer-toggle ${answerExpanded ? 'is-expanded' : ''}">
                                <i class="fa-solid ${answerLoading ? 'fa-spinner fa-spin' : (answerExpanded ? 'fa-eye-slash' : 'fa-eye')}" aria-hidden="true"></i>
                                <span>${answerLoading ? '加载中' : (answerExpanded ? '收起答案' : (hasAnswer ? '查看答案' : '暂无答案'))}</span>
                            </button>

                            ${inCart ? `
                                <!-- Score Selector -->
                                <label class="paper-score-pill">
                                    <input type="number" min="1" max="100" value="${currentScore}" 
                                        onchange="window.updatePaperQuestionScore(${q.id}, this.value)"
                                        aria-label="题目 #${escapeHtml(q.seq_num !== undefined ? q.seq_num : q.id)} 的分值"
                                        class="text-center text-xs font-semibold rounded-md">
                                    <span aria-hidden="true">分</span>
                                </label>

                                <!-- Remove Button -->
                                <button onclick="window.removeFromCart(${q.id})" 
                                    class="paper-cart-action is-selected" title="点击移出试卷" aria-label="已入卷，点击移出本题">
                                    <i class="fa-solid fa-check text-xs"></i>
                                    <span>已入卷</span>
                                </button>
                            ` : `
                                <!-- Add Button -->
                                <button onclick="window.addToCart(${q.id})" 
                                    class="paper-cart-action">
                                    <i class="fa-solid fa-plus text-xs"></i>
                                    <span>加入试卷</span>
                                </button>
                            `}
                        </div>
                    </div>

                    <div class="paper-resource-meta">
                        ${diffTag}
                        <span class="paper-resource-category" title="${escapeHtml([q.category_compulsory, q.category_chapter].filter(Boolean).join(' · '))}">${escapeHtml([q.category_compulsory, q.category_chapter].filter(Boolean).join(' · '))}</span>
                        ${usageCount ? `<span class="paper-resource-usage">引用 ${escapeHtml(usageCount)} 次</span>` : ''}
                    </div>
                    ${questionSource ? `<p class="paper-resource-source" data-tooltip="${escapeHtml(questionSource)}" data-tooltip-variant="paper-source"><span class="paper-resource-source-text">来源：${escapeHtml(questionSource)}</span></p>` : ''}

                    <!-- Full Question Render Content -->
                    <div class="question-full-render-box text-sm leading-relaxed text-slate-800 dark:text-slate-100 overflow-x-auto select-text" id="paper-q-render-${q.id}">
                        ${formatQuestionContentHtml(q.content, q.id, getQuestionFigAlign(q), false, false, getQuestionFigSize(q), q.image_layouts || {})}
                    </div>

                        <section id="paper-q-answer-${q.id}" ${answerExpanded ? '' : 'hidden'}
                            role="region"
                            aria-label="题目 #${escapeHtml(q.seq_num !== undefined ? q.seq_num : q.id)} 的参考答案与解析"
                            class="mt-4 pt-4 border-t border-dashed border-brand-200/80 dark:border-brand-900/70">
                            <div class="mb-2 flex items-center gap-2 text-xs font-bold text-brand-700 dark:text-brand-200">
                                <i class="fa-solid fa-signature"></i>
                                <span>参考答案与解析</span>
                            </div>
                            <div class="paper-answer-render-box rounded-xl border border-brand-100 bg-brand-50/40 px-4 py-3 text-sm leading-relaxed text-slate-800 overflow-x-auto select-text dark:border-brand-900/60 dark:bg-brand-900/20 dark:text-slate-100">
                                <div id="paper-q-answer-content-${q.id}">${answerBodyHtml}</div>
                            </div>
                        </section>
                </div>
            `;
        });

        html += `</div>`;
        html += renderPaperStreamPagination(currentTab, currentPage, total, totalPages);
        container.innerHTML = html;

        // Render a few full cards per frame when entering a page at its top.
        // Rebuilds that preserve a scrolled viewport stay synchronous so a later
        // callback cannot overwrite scrolling performed after an add/remove.
        const layoutQuestion = q => {
            const el = document.getElementById(`paper-q-render-${q.id}`);
            if (el) {
                const pointMeta = document.createElement('div');
                renderKnowledgePointBadges(pointMeta, q.knowledge_points || [], currentTab === 'all' ? KnowledgePointState.filter('paper') : null, true);
                if (pointMeta.childNodes.length) el.before(pointMeta);
            }
            if (el && typeof renderMathInElement === 'function') {
                try {
                    renderMathInElement(el, {
                        delimiters: [
                            { left: '$$', right: '$$', display: true },
                            { left: '$', right: '$', display: false },
                            { left: '\\(', right: '\\)', display: false },
                            { left: '\\[', right: '\\]', display: true }
                        ],
                        throwOnError: false
                    });
                    if (typeof window.adaptChoicesGridLayout === 'function') {
                        window.adaptChoicesGridLayout(el);
                    }
                } catch (e) { }
            }

            if (window.PaperStore.expandedAnswerIds.has(q.id)) renderPaperAnswerMath(q.id);
        };
        if (savedScrollTop > 0 || displayList.length <= 6 || typeof requestAnimationFrame !== 'function') {
            displayList.forEach(layoutQuestion);
            initializeAutoFigureSizing(container);
            container.scrollTop = savedScrollTop;
        } else {
            container.setAttribute('aria-busy', 'true');
            let nextIndex = 0;
            const renderNextCards = () => {
                paperStreamLayoutFrame = null;
                if (layoutRevision !== paperStreamLayoutRevision || container.isConnected === false
                        || document.getElementById('paperQuestionStream') !== container) return;
                if (window.PaperStore.activeWorkspace !== activeWorkspace) {
                    container.setAttribute('aria-busy', 'false');
                    return;
                }
                const end = Math.min(nextIndex + 6, displayList.length);
                while (nextIndex < end) {
                    const question = displayList[nextIndex++];
                    layoutQuestion(question);
                    const card = document.getElementById(`paper-q-render-${question.id}`);
                    if (card) initializeAutoFigureSizing(card);
                }
                if (nextIndex < displayList.length) paperStreamLayoutFrame = requestAnimationFrame(renderNextCards);
                else {
                    const state = window.PaperStore;
                    const stillLoading = state.filters?.tab === 'selected'
                        ? state.cartQuestionLoad?.loading : state.streamPagination?.all?.loading;
                    container.setAttribute('aria-busy', stillLoading ? 'true' : 'false');
                }
            };
            renderNextCards();
        }
    }

    // Render Part 4: Right A4 Canvas & Action Bar
    window.renderPaperCanvas = function () {
        const container = document.getElementById('paperCanvasSection');
        if (!container) return;

        if (window.activeA4PaginationResizeObserver) {
            window.activeA4PaginationResizeObserver.disconnect();
            window.activeA4PaginationResizeObserver = null;
        }
        if (window.activeA4PaginationFrame && typeof cancelAnimationFrame === 'function') {
            cancelAnimationFrame(window.activeA4PaginationFrame);
        }
        window.activeA4PaginationFrame = null;
        window.scheduleActiveA4Repagination = null;

        // 保存更新前的 A4 画布与外层 Section 滚动位置，解决重绘导致的视口跳回第一页问题
        const oldSheet = document.getElementById('a4PaperPreviewSheet');
        const savedSheetScrollTop = oldSheet ? oldSheet.scrollTop : 0;
        const savedContainerScrollTop = container ? container.scrollTop : 0;

        const cart = window.PaperStore.cart;
        const meta = window.PaperStore.meta;
        const missingCartQuestionIds = getMissingCartQuestionIds();
        const cartLoadState = window.PaperStore.cartQuestionLoad;
        const unavailableCartQuestionIds = Array.from(new Set([
            ...missingCartQuestionIds,
            ...(cartLoadState.confirmedMissingIds || []),
            ...(cartLoadState.failedIds || [])
        ].map(qid => parseInt(qid, 10)).filter(qid => qid > 0)));
        const cartIncomplete = Boolean(cartLoadState.loading)
            || unavailableCartQuestionIds.length > 0;

        const validCartStats = cart.filter(item => {
            const q = window.PaperStore.questionsMap[item.id];
            return q && q.content && q.content.trim().length > 0;
        });

        const totalScore = validCartStats.reduce((sum, item) => sum + (parseInt(item.score, 10) || 5), 0);
        const totalCount = validCartStats.length;

        // Calculate difficulty ratio
        let easyCount = 0, medCount = 0, hardCount = 0;
        validCartStats.forEach(item => {
            const q = window.PaperStore.questionsMap[item.id];
            if (q) {
                if (q.difficulty === 'easy' || q.difficulty === 'normal') easyCount++;
                else if (q.difficulty === 'hard' || q.difficulty === 'qiangji') hardCount++;
                else medCount++;
            }
        });
        const easyPct = totalCount > 0 ? Math.round((easyCount / totalCount) * 100) : 0;
        const medPct = totalCount > 0 ? Math.round((medCount / totalCount) * 100) : 0;
        const hardPct = totalCount > 0 ? Math.max(0, 100 - easyPct - medPct) : 0;

        let aiAnalysisBanner = '';
        if (meta.ai_analysis) {
            aiAnalysisBanner = `
                <div class="mb-4 p-3.5 rounded-2xl border border-brand-200/80 bg-brand-50/50 backdrop-blur-md shadow-sm dark:bg-brand-900/40 dark:border-brand-900 transition-all">
                    <div class="flex items-center justify-between mb-1.5 pb-1 border-b border-brand-200/50 dark:border-brand-900/60">
                        <div class="flex items-center space-x-1.5 text-xs font-bold text-brand-700 dark:text-brand-200">
                            <i class="fa-solid fa-brain text-brand-500"></i>
                            <span>选题依据与覆盖情况 (${escapeHtml(meta.ai_model_used || 'AI')})</span>
                        </div>
                        <button onclick="window.clearAiAnalysis()" class="text-[10px] text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 px-1.5 py-0.5 rounded-md hover:bg-slate-200/60 font-medium transition-all" title="关闭分析框">
                            <i class="fa-solid fa-xmark mr-1"></i>关闭分析
                        </button>
                    </div>
                    <div class="text-xs text-slate-700 dark:text-slate-300 whitespace-pre-wrap leading-relaxed">${escapeHtml(meta.ai_analysis)}</div>
                </div>
            `;
        }

        const cartLoadBanner = cartIncomplete ? `
            <div class="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50/80 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200" role="alert">
                <span><i class="fa-solid fa-triangle-exclamation mr-1.5"></i>${cartLoadState.loading
                    ? '正在向服务端核验完整卷面，预览、保存与导出已暂停。'
                    : `${escapeHtml(cartLoadState.error || `有 ${unavailableCartQuestionIds.length} 道已选题目尚未完成核验。`)} 卷面预览、保存与导出已暂停。`}</span>
                <button type="button" onclick="window.retryPaperCartQuestions()" ${cartLoadState.loading ? 'disabled' : ''} aria-busy="${cartLoadState.loading ? 'true' : 'false'}" class="rounded-lg border border-amber-300 bg-white px-3 py-1.5 font-semibold hover:bg-amber-100 disabled:cursor-wait disabled:opacity-60 dark:border-amber-800 dark:bg-slate-800 dark:hover:bg-slate-700">重新加载</button>
            </div>
        ` : '';

        container.innerHTML = `
            <!-- Controls and A4 pages share one scroll area. -->
            <div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar pt-1 pb-10 flex flex-col items-center" id="a4PaperPreviewSheet">
            <div class="paper-preview-actions w-full shrink-0 mb-3">
                ${aiAnalysisBanner}
                ${cartLoadBanner}
                <div class="bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-3 rounded-2xl flex flex-col space-y-2.5 shadow-sm">
                    <!-- Row 1: Header Stats & Solution Space Config -->
                    <div class="flex items-center justify-between flex-wrap gap-2 pb-2 border-b border-slate-100 dark:border-slate-800/60">
                        <div class="flex items-center space-x-3">
                            <div class="flex items-center space-x-1.5 px-3 py-1 rounded-xl bg-brand-50 text-brand-700 font-bold text-xs border border-brand-200/60 dark:bg-brand-900/40 dark:text-brand-200 dark:border-brand-900">
                                <span>${cartIncomplete ? '已加载总分' : '总分'}: ${totalScore} 分</span>
                                <span class="text-slate-400 font-normal">|</span>
                                <span>${cartIncomplete ? `已加载 ${totalCount} / 已选 ${cart.length} 题` : `${totalCount} 题`}</span>
                            </div>
                            <!-- Difficulty ratio bar -->
                            <div class="hidden xl:flex items-center space-x-1.5 text-xs">
                                <span class="text-slate-400 font-medium">难度比:</span>
                                <div class="w-20 h-2 rounded-full bg-slate-200 overflow-hidden flex dark:bg-slate-700" title="普通题: ${easyPct}% | 挑战题: ${medPct}% | 强基题: ${hardPct}%">
                                    <div class="bg-emerald-500 h-full" style="width: ${easyPct}%"></div>
                                    <div class="bg-amber-500 h-full" style="width: ${medPct}%"></div>
                                    <div class="bg-rose-500 h-full" style="width: ${hardPct}%"></div>
                                </div>
                            </div>
                            <!-- Solution Space Selector -->
                            <div class="flex items-center space-x-1 text-xs">
                                <span class="text-slate-500 font-semibold dark:text-slate-300 flex items-center space-x-1">
                                    <i class="fa-solid fa-arrows-up-down text-brand-500"></i>
                                    <span>留白:</span>
                                </span>
                                <select aria-label="全卷解答题留白预设" onchange="window.updateGlobalSolutionSpace(this.value)"
                                    class="px-2 py-1 text-xs rounded-xl border border-brand-200/80 bg-brand-50/60 text-brand-900 font-bold focus:ring-2 focus:ring-brand-500 focus:outline-none dark:bg-brand-900/50 dark:border-brand-900 dark:text-brand-200">
                                    ${meta.paper_type === 'exam_19' ? `
                                        <option value="0.0" ${(parseFloat(meta.solution_space_default !== undefined ? meta.solution_space_default : '0.0') === 0.0) ? 'selected' : ''}>0 cm (不留白)</option>
                                        <option value="3.0" ${(parseFloat(meta.solution_space_default !== undefined ? meta.solution_space_default : '0.0') === 3.0) ? 'selected' : ''}>3 cm (紧凑留白)</option>
                                    ` : `
                                        <option value="0.0" ${(parseFloat(meta.solution_space_default !== undefined ? meta.solution_space_default : '7.0') === 0.0) ? 'selected' : ''}>0 cm (不留白)</option>
                                        <option value="7.0" ${(parseFloat(meta.solution_space_default !== undefined ? meta.solution_space_default : '7.0') === 7.0) ? 'selected' : ''}>7 cm (标准留白)</option>
                                    `}
                                    ${![0, meta.paper_type === 'exam_19' ? 3 : 7].includes(normalizePaperSolutionSpace(meta.solution_space_default, meta.paper_type === 'exam_19' ? 0 : 7)) ? `<option selected value="${normalizePaperSolutionSpace(meta.solution_space_default).toFixed(1)}">${normalizePaperSolutionSpace(meta.solution_space_default).toFixed(1)} cm (自定义)</option>` : ''}
                                </select>
                                <input type="number" min="0" max="30" step="0.5" aria-label="全卷解答题留白厘米，0到30" title="可手动输入0到30厘米" value="${normalizePaperSolutionSpace(meta.solution_space_default, meta.paper_type === 'exam_19' ? 0 : 7).toFixed(1)}" onchange="window.updateGlobalSolutionSpace(this.value)" class="paper-global-solution-input w-16 px-1 py-1 rounded border border-brand-200 text-center"><span>cm</span>
                            </div>
                        </div>
                    </div>

                    <div class="paper-primary-actions">
                        <button type="button" onclick="window.clearCart()" ${cart.length ? '' : 'disabled'} class="glass-btn paper-clear-action" title="清空当前已选题目"><i class="fa-solid fa-trash-can" aria-hidden="true"></i><span>清空卷面</span></button>
                        <button type="button" onclick="savePaperToDb()" ${cart.length ? '' : 'disabled'} class="glass-btn-primary" title="保存动态卷，内容跟随题库更新"><i class="fa-solid fa-floppy-disk" aria-hidden="true"></i><span>保存试卷</span></button>
                        <button type="button" onclick="savePaperToDb(true)" ${cart.length ? '' : 'disabled'} class="glass-btn" style="grid-column: 1 / -1" title="独立保存当前题库内容及排版，不随改题或删题变化"><i class="fa-solid fa-box-archive" aria-hidden="true"></i><span>只读归档</span></button>
                    </div>
                    <div class="paper-export-actions">
                        <button type="button" onclick="printPaperLayout()" ${totalCount > 0 && !cartIncomplete ? '' : 'disabled'} class="glass-btn paper-edit-print" title="打印当前 A4 排版，也可在打印对话框中另存为 PDF"><i class="fa-solid fa-print" aria-hidden="true"></i><span>按卷面打印</span></button>
                        <button type="button" onclick="printPaperLayout('answers')" ${totalCount > 0 && !cartIncomplete ? '' : 'disabled'} class="glass-btn paper-edit-print" title="按卷面题号打印答案与解析，也可在打印对话框中另存为 PDF"><i class="fa-solid fa-file-lines" aria-hidden="true"></i><span>打印答案</span></button>
                        <button type="button" onclick="exportPaperPdf('paper')" ${totalCount > 0 && !cartIncomplete ? '' : 'disabled'} class="glass-btn" title="编译并打开试卷 PDF 预览"><i class="fa-solid fa-file-pdf" aria-hidden="true"></i><span>PDF 预览</span></button>
                        <button type="button" onclick="exportPaperWord()" ${totalCount > 0 && !cartIncomplete ? '' : 'disabled'} class="glass-btn" title="导出可编辑 Word 试卷正文"><i class="fa-solid fa-file-word" aria-hidden="true"></i><span>Word 导出</span></button>
                        <button type="button" onclick="exportPaperBundle()" ${totalCount > 0 && !cartIncomplete ? '' : 'disabled'} class="glass-btn" title="打包导出 LaTeX 源码、插图及编译好的 PDF"><i class="fa-solid fa-box-archive" aria-hidden="true"></i><span>LaTeX 打包</span></button>
                    </div>
                    ${meta.paper_type === 'exam_19' ? `
                        <button type="button" onclick="exportPaperPdf('sheet')" ${totalCount > 0 && !cartIncomplete ? '' : 'disabled'} class="glass-btn paper-answer-sheet-action" title="编译并打开 A3 双面答题卡 PDF 预览"><i class="fa-solid fa-file-lines" aria-hidden="true"></i><span>答题卡 PDF 预览</span></button>
                    ` : ''}
                    ${cart.length ? '' : '<p class="paper-empty-hint">从左侧加入题目后，即可保存和导出。</p>'}

                </div>
            </div>

            <!-- A4 pages remain direct children for measured pagination. -->
                ${cartIncomplete ? `
                    <div class="m-auto max-w-sm rounded-2xl border border-dashed border-amber-300 bg-white/80 px-6 py-8 text-center text-amber-800 shadow-sm dark:border-amber-800 dark:bg-slate-900/70 dark:text-amber-200">
                        <i class="fa-solid fa-file-circle-exclamation mb-3 text-2xl"></i>
                        <p class="text-sm font-semibold">卷面题目尚未完整加载</p>
                        <p class="mt-1 text-xs opacity-80">重新加载成功后才会显示完整 A4 预览。</p>
                    </div>
                ` : cart.length === 0 ? '<div class="paper-start-hint"><i class="fa-solid fa-file-circle-plus" aria-hidden="true"></i><strong>先选几道题，开始组卷</strong><p>在左侧点击“加入试卷”，这里会显示实时卷面。</p></div>' : generateA4PaperPagesHtml(cart, meta, totalCount, totalScore)}
            </div>
        `;

        // Render math in the editable A4 sheet.
        const sheet = document.getElementById('a4PaperPreviewSheet');
        renderPaperExportPreflightHistory();
        renderPaperSubquestionNumbers(sheet);
        applyPaperPreviewZoom(sheet);
        if (sheet && typeof renderMathInElement === 'function') {
            try {
                renderMathInElement(sheet, {
                    delimiters: [
                        { left: '$$', right: '$$', display: true },
                        { left: '$', right: '$', display: false },
                        { left: '\\(', right: '\\)', display: false },
                        { left: '\\[', right: '\\]', display: true }
                    ],
                    preProcess: formula => '\\displaystyle ' + formula,
                    throwOnError: false
                });
                if (typeof window.adaptChoicesGridLayout === 'function') {
                    window.adaptChoicesGridLayout(sheet);
                }
            } catch (e) { }
        }
        layoutPaperStemParagraphs(sheet);
        initializeAutoFigureSizing(sheet);
        if (sheet && !cartIncomplete) {
            rebalanceA4PaperPages(sheet, meta, totalCount, totalScore);

            let resizeObserver = null;
            const repaginateAfterLayoutChange = () => {
                if (!sheet.isConnected || window.scheduleActiveA4Repagination !== repaginateAfterLayoutChange) {
                    if (resizeObserver) resizeObserver.disconnect();
                    if (window.activeA4PaginationResizeObserver === resizeObserver) {
                        window.activeA4PaginationResizeObserver = null;
                    }
                    return;
                }
                if (typeof window.applyPaperPreviewZoom === 'function') window.applyPaperPreviewZoom(sheet);
                // The drag placeholder changes block heights. Keep pages still
                // until drop/cancel removes it and renders the final cart.
                if (draggedItemData) return;
                if (window.activeA4PaginationFrame) return;
                if (typeof requestAnimationFrame === 'function') {
                    const frame = requestAnimationFrame(() => {
                        if (window.activeA4PaginationFrame === frame) window.activeA4PaginationFrame = null;
                        if (sheet.isConnected && !draggedItemData
                                && window.scheduleActiveA4Repagination === repaginateAfterLayoutChange) {
                            rebalanceA4PaperPages(sheet, meta, totalCount, totalScore);
                        }
                    });
                    window.activeA4PaginationFrame = frame;
                } else {
                    rebalanceA4PaperPages(sheet, meta, totalCount, totalScore);
                }
            };
            window.scheduleActiveA4Repagination = repaginateAfterLayoutChange;

            if (typeof ResizeObserver !== 'undefined') {
                resizeObserver = new ResizeObserver(repaginateAfterLayoutChange);
                resizeObserver.observe(sheet);
                sheet.querySelectorAll('.paper-page-block:not(.paper-question-continuation)')
                    .forEach(block => resizeObserver.observe(block));
                const header = sheet.querySelector('.paper-page-header');
                if (header) resizeObserver.observe(header);
                window.activeA4PaginationResizeObserver = resizeObserver;
            }
            sheet.querySelectorAll('img').forEach(image => {
                if (!image.complete) {
                    image.addEventListener('load', repaginateAfterLayoutChange, { once: true });
                    image.addEventListener('error', repaginateAfterLayoutChange, { once: true });
                }
            });
            if (document.fonts && document.fonts.ready) {
                document.fonts.ready.then(() => {
                    if (!sheet.isConnected) return;
                    repaginateAfterLayoutChange();
                }).catch(() => {});
            }
        }

        // 恢复更新前的滚动位置，保证调排版/留白/格式时在原视口位置零跳跃渲染
        const restoreScroll = () => {
            const newSheet = document.getElementById('a4PaperPreviewSheet');
            if (!sheet || newSheet !== sheet || sheet.isConnected === false) return;
            if (savedSheetScrollTop > 0) {
                newSheet.scrollTop = savedSheetScrollTop;
            }
            const curContainer = document.getElementById('paperCanvasSection');
            if (curContainer && savedContainerScrollTop > 0) {
                curContainer.scrollTop = savedContainerScrollTop;
            }
        };

        restoreScroll();
        if (typeof requestAnimationFrame === 'function') {
            requestAnimationFrame(restoreScroll);
        }
    };

    function paperSubquestionCounter(number, format) {
        if (format === 'arabic' || number < 1) return String(number);
        if (format === 'alph' || format === 'Alph') {
            if (number > 26) return String(number);
            return String.fromCharCode((format === 'Alph' ? 64 : 96) + number);
        }
        if (number > 3999) return String(number);
        let numeral = '';
        for (const [value, letter] of [
            [1000, 'm'], [900, 'cm'], [500, 'd'], [400, 'cd'], [100, 'c'],
            [90, 'xc'], [50, 'l'], [40, 'xl'], [10, 'x'], [9, 'ix'],
            [5, 'v'], [4, 'iv'], [1, 'i']
        ]) {
            const count = Math.floor(number / value);
            numeral += letter.repeat(count);
            number %= value;
        }
        return format === 'Roman' ? numeral.toUpperCase() : numeral;
    }

    const paperClosingMark = /^[，、；：）]$/;

    function layoutPaperStemParagraphs(sheet) {
        const containers = '.paper-question-content, .paper-stem-fragment, .paper-choice-stem-text, .paper-subquestion';
        const block = 'address, blockquote, div, figure, h1, h2, h3, h4, h5, h6, hr, ol, p, pre, table, ul, .katex-display';
        for (const stem of sheet.querySelectorAll(containers)) {
            let paragraph = null;
            let indent = !stem.classList.contains('paper-side-figure-stem');
            let explicitIndent = false;
            for (const node of Array.from(stem.childNodes)) {
                if (node.matches?.('.mb-preview-paragraph-break')) {
                    paragraph = null;
                    indent = true;
                    explicitIndent = false;
                    node.remove();
                    continue;
                }
                if (node.matches?.(block) || node.firstElementChild?.matches('.katex-display')) {
                    // Text immediately following a display continues the same
                    // paragraph. A real paragraph marker re-enables indentation.
                    paragraph = null;
                    indent = false;
                    explicitIndent = false;
                    continue;
                }
                if (!paragraph && node.matches?.('.paper-noindent-marker, .paper-indent-marker')) {
                    indent = false;
                    explicitIndent = node.matches('.paper-indent-marker');
                    node.remove();
                    continue;
                }
                if (node.nodeType === Node.COMMENT_NODE) continue;
                if (!paragraph) {
                    if (node.nodeType === Node.TEXT_NODE && !node.data.trim()) continue;
                    paragraph = document.createElement('div');
                    paragraph.className = 'paper-stem-paragraph';
                    if (indent && !stem.classList.contains('paper-subquestion')) paragraph.classList.add('paper-paragraph-start');
                    if (explicitIndent) paragraph.classList.add('paper-explicit-indent');
                    stem.insertBefore(paragraph, node);
                }
                paragraph.append(node);
            }
        }
        sheet.querySelectorAll('.paper-stem-paragraph').forEach(layoutPaperProsePunctuation);
    }

    function layoutPaperProsePunctuation(prose) {
        for (const formula of prose.querySelectorAll('.katex')) {
            if (formula.closest('.katex-display')) continue;
            const parent = formula.parentElement;
            const inline = parent.localName === 'span' && parent.childNodes.length === 1 ? parent : formula;
            const next = inline.nextSibling;
            if (next?.nodeType !== Node.TEXT_NODE) continue;
            const punctuation = /^[ \t\r\n]*([，、。；：！？．）】》〉」』]+|[,.!?;:]+(?=\s|$))/.exec(next.data);
            if (!punctuation) continue;
            // Keep the trailing mark with the last KaTeX base. The internal
            // math spans still wrap at their own allowed breakpoints.
            const ending = document.createElement('span');
            ending.className = 'paper-math-ending';
            inline.before(ending);
            ending.append(inline, punctuation[1]);
            next.deleteData(0, punctuation[0].length);
        }

        const textNodes = [];
        const walker = document.createTreeWalker(prose, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
            const node = walker.currentNode;
            if (/[（，、。；：！？．）]/.test(node.data)
                && !node.parentElement.closest('.katex, .katex-error, .paper-subquestion-number, code, pre, a')) {
                textNodes.push(node);
            }
        }
        for (const node of textNodes) {
            const fragment = document.createDocumentFragment();
            const inMathEnding = node.parentElement.classList.contains('paper-math-ending');
            let atParagraphStart = node === prose.firstChild;
            for (const text of node.data.split(/([（，、。；：！？．）])/)) {
                const opening = atParagraphStart && text === '（';
                const closing = paperClosingMark.test(text) || (inMathEnding && /^[。！？．]$/.test(text));
                if (text.trim()) atParagraphStart = false;
                if (!opening && !closing) {
                    fragment.append(text);
                    continue;
                }
                const mark = document.createElement('span');
                mark.className = opening ? 'paper-opening-mark' : 'paper-closing-mark';
                mark.textContent = text;
                fragment.append(mark);
            }
            node.replaceWith(fragment);
        }
    }

    function renderPaperSubquestionNumbers(sheet) {
        const selector = ':is(.paper-question-content, .paper-print-answer-content) ol.list-decimal.pl-4';
        // The generated exam-zh PDF uses these actual labels for enumerate.
        const defaults = ['（\\arabic*）', '（\\alph*）', '（\\roman*）', '\\Alph*.'];
        const labelPattern = /^([^{}\\]*)\\(arabic|alph|Alph|roman|Roman)\*([^{}\\]*)$/;
        const lists = sheet.querySelectorAll(selector);
        lists.forEach(list => {
            let depth = 0;
            for (let parent = list.parentElement.closest(selector); parent; parent = parent.parentElement.closest(selector)) {
                depth++;
            }
            const defaultLabel = defaults[Math.min(depth, defaults.length - 1)];
            const [, prefix, format, suffix] = labelPattern.exec(list.dataset.enumerateLabel || '')
                || labelPattern.exec(defaultLabel);
            list.classList.add('paper-subquestion-list');
            list.setAttribute('role', 'list');
            const start = Number(list.dataset.enumerateStart ?? 1);
            let number = (Number.isSafeInteger(start) && start >= 0 ? start : 1) - 1;
            for (const item of list.children) {
                if (item.localName !== 'li' || item.classList.contains('list-none')) continue;
                const label = document.createElement('span');
                label.className = 'paper-subquestion-number';
                label.textContent = prefix + paperSubquestionCounter(++number, format) + suffix;
                item.classList.add('paper-subquestion');
                if (item.firstChild?.nodeType === Node.TEXT_NODE) {
                    item.firstChild.data = item.firstChild.data.trimStart();
                }
                item.prepend(label);
            }
        });
    }

    function renderA4Header(meta, totalCount, totalScore, totalPages) {
        const isExamType = (meta.paper_type === 'exam' || meta.paper_type === 'exam_19');
        return `
            <!-- Top Secret Mark Bar -->
            ${isExamType ? `
                ${meta.show_secret !== false ? `
                    <div class="group relative flex justify-between items-center mb-3 text-xs font-serif font-bold text-slate-800 pb-1 border border-transparent hover:border-amber-300 hover:bg-amber-50/40 px-2 py-0.5 rounded-lg transition-all duration-200 cursor-default">
                        <span>绝密★启用前</span>
                        <button type="button" onclick="updatePaperMeta('show_secret', false)" 
                                title="点击移除绝密标记"
                                class="opacity-0 group-hover:opacity-100 absolute top-0.5 right-1 bg-amber-500 hover:bg-amber-600 text-white text-[10px] font-sans px-2 py-0.5 rounded-full shadow-md transition-all duration-200 flex items-center space-x-1 cursor-pointer z-20">
                            <i class="fa-solid fa-eye-slash text-[9px]"></i>
                            <span>移除标记</span>
                        </button>
                    </div>
                ` : `
                    <div onclick="updatePaperMeta('show_secret', true)" 
                         title="点击恢复绝密标记"
                         class="paper-header-restore-control paper-secret-restore mb-3 border border-dashed border-slate-300 hover:border-brand-500 bg-slate-50/50 hover:bg-brand-50/50 rounded-lg py-0.5 px-2 text-xs text-slate-400 hover:text-brand-600 cursor-pointer transition-all duration-200 group select-none flex items-center space-x-1.5 w-fit">
                        <i class="fa-solid fa-circle-plus text-slate-400 group-hover:text-brand-500 text-xs group-hover:scale-110 transition-transform"></i>
                        <span class="font-sans font-medium text-[10px]">已移除绝密标记 (点击在此恢复)</span>
                    </div>
                `}
            ` : ''}

            <!-- Exam Header Title & Subject -->
            <div class="title-header-group text-center mb-3">
                <h1 contenteditable="true"
                    oninput="updatePaperMeta('title', this.innerText)"
                    onblur="saveMetaToStorage()"
                    title="点击直接在试卷上修改主标题"
                    placeholder="+ 点击在此直接添加主标题"
                    class="canvas-meta-title font-bold tracking-normal text-slate-900 font-serif outline-none hover:bg-amber-50/60 focus:bg-white focus:ring-2 focus:ring-brand-200/80 rounded-lg px-3 transition-all cursor-text inline-block min-w-[200px]"
                    spellcheck="false">${(meta.title && meta.title.trim()) ? escapeHtml(meta.title) : ''}</h1>
                <div class="paper-subject text-slate-900 font-serif select-none">数 学</div>
                <div contenteditable="true"
                     oninput="updatePaperMeta('subtitle', this.innerText)"
                     onblur="saveMetaToStorage()"
                     title="点击直接在试卷上修改副标题/备注"
                     placeholder="+ 点击在此直接添加副标题 / 备注"
                     class="canvas-meta-subtitle font-serif text-slate-900 outline-none hover:bg-amber-50/60 focus:bg-white focus:ring-2 focus:ring-brand-200/80 rounded-lg px-3 transition-all cursor-text min-w-[140px] inline-block"
                     spellcheck="false">${(meta.subtitle && meta.subtitle.trim()) ? escapeHtml(meta.subtitle) : ''}</div>
            </div>

            ${isExamType ? `
                <div class="text-[12px] text-center font-serif text-slate-800 mb-4">
                    本试卷共 <span data-paper-total-pages>${totalPages}</span> 页，${totalCount} 题。全卷满分 ${totalScore} 分。考试用时 120 分钟。
                </div>

                <!-- Standard LaTeX Notice Block with Interactive Toggle -->
                ${meta.show_notice !== false ? `
                    <div class="group relative mb-5 text-[11.5px] leading-relaxed font-serif text-slate-800 border border-transparent hover:border-amber-300 hover:bg-amber-50/40 p-2.5 rounded-xl transition-all duration-200 cursor-default">
                        <button type="button" onclick="updatePaperMeta('show_notice', false)" 
                                title="点击移除注意事项"
                                class="opacity-0 group-hover:opacity-100 absolute -top-2.5 right-2 bg-amber-500 hover:bg-amber-600 text-white text-[10px] font-sans px-2.5 py-0.5 rounded-full shadow-md transition-all duration-200 flex items-center space-x-1 cursor-pointer z-20">
                            <i class="fa-solid fa-eye-slash text-[9px]"></i>
                            <span>移除注意事项</span>
                        </button>
                        <div class="font-bold mb-1 text-slate-900 text-[12px]">注意事项：</div>
                        <ol class="list-decimal list-inside space-y-0.5 text-slate-800 pl-4">
                            <li>答卷前，考生务必将自己的姓名、考生号、考场号、座位号填写在答题卡上。</li>
                            <li>回答选择题时，选出每小题答案后，用铅笔把答题卡上对应题目的答案标号涂黑，如需改动，用橡皮擦干净后，再选涂其他答案标号。回答非选择题时，将答案写在答题卡上。写在本试卷上无效。</li>
                            <li>考试结束后，将本试卷和答题卡一并交回。</li>
                        </ol>
                    </div>
                ` : `
                    <div onclick="updatePaperMeta('show_notice', true)" 
                         title="点击恢复注意事项"
                         class="paper-header-restore-control paper-notice-restore mb-4 my-2 border border-dashed border-slate-300 hover:border-brand-500 bg-slate-50/50 hover:bg-brand-50/50 rounded-xl p-2 text-center text-xs text-slate-400 hover:text-brand-600 cursor-pointer transition-all duration-200 group select-none flex items-center justify-center space-x-1.5">
                        <i class="fa-solid fa-circle-plus text-slate-400 group-hover:text-brand-500 text-sm group-hover:scale-110 transition-transform"></i>
                        <span class="font-sans font-medium text-[10px]">已移除注意事项 (点击在此恢复)</span>
                    </div>
                `}
            ` : ''}
        `;
    }

    function paginatePaperBlocksByHeight(blocks, firstPageLimit, laterPageLimit) {
        const pages = [];
        let currentPage = [];
        let currentHeight = 0;
        const minimumHeight = block => block.spaceHeight > 0
            ? block.height - block.spaceHeight + (block.minimumFirstSpaceHeight || 0) : block.height;
        const leadingBefore = (block, previous) => !previous || previous.afterTextSolutionSpace
            ? block.topLeading || 0 : 0;
        const finishPage = () => {
            pages.push(currentPage);
            currentPage = [];
            currentHeight = 0;
        };

        blocks.forEach((block, index) => {
            let pageLimit = pages.length === 0 ? firstPageLimit : laterPageLimit;
            const nextBlock = blocks[index + 1];
            const previous = currentPage[currentPage.length - 1];
            const minimumAdvance = minimumHeight(block) - leadingBefore(block, previous);
            const minimumAtPageEnd = minimumAdvance - (block.bottomLeading || 0);
            const keepWithNextHeight = (
                block.type === 'section_title'
                && nextBlock
                && nextBlock.type === 'question'
                && nextBlock.qType === block.qType
            ) ? minimumAdvance + minimumHeight(nextBlock) - (nextBlock.bottomLeading || 0) : minimumAtPageEnd;
            const wouldOverflow = currentHeight + minimumAtPageEnd > pageLimit;
            const wouldOrphanHeading = currentHeight + keepWithNextHeight > pageLimit;
            const headingPairFitsLaterPage = (
                block.type === 'section_title'
                && currentPage.length === 0
                && pages.length === 0
                && keepWithNextHeight > firstPageLimit
                && keepWithNextHeight <= laterPageLimit
            );
            if (headingPairFitsLaterPage) {
                pages.push([]);
                pageLimit = laterPageLimit;
            }
            const keepOversizeWithHeading = (
                block.type === 'question'
                && block.height > laterPageLimit
                && currentPage.length === 1
                && currentPage[0].type === 'section_title'
                && currentPage[0].qType === block.qType
            );

            if (currentPage.length > 0 && !keepOversizeWithHeading && (wouldOverflow || wouldOrphanHeading)) {
                finishPage();
                pageLimit = laterPageLimit;
            }

            const trimTop = leadingBefore(block, currentPage[currentPage.length - 1]);
            if (block.spaceHeight > 0) {
                const bodyHeight = block.height - block.spaceHeight - trimTop;
                const fittingSpace = available => block.lineHeight
                    ? Math.floor((available + 0.001) / block.lineHeight) * block.lineHeight
                    : available;
                const firstSpace = Math.min(block.spaceHeight, fittingSpace(Math.max(
                    block.minimumFirstSpaceHeight || 0, pageLimit - currentHeight - bodyHeight)));
                const first = {...block, trimTop, allocatedSpaceHeight: firstSpace, height: bodyHeight + firstSpace};
                currentPage.push(first);
                currentHeight += first.height;
                let remaining = block.spaceHeight - firstSpace;
                while (remaining > 0.1) {
                    finishPage();
                    const height = Math.min(remaining, fittingSpace(laterPageLimit));
                    if (height <= 0) break;
                    currentPage.push({type: 'solution_space_continuation', qType: block.qType,
                        questionId: block.questionId, afterTextSolutionSpace: block.afterTextSolutionSpace, height});
                    currentHeight = height;
                    remaining -= height;
                }
                return;
            }
            currentPage.push(trimTop ? {...block, trimTop, height: block.height - trimTop} : block);
            currentHeight += block.height - trimTop;
        });

        if (currentPage.length > 0) pages.push(currentPage);
        return pages;
    }
    window.paginatePaperBlocksByHeight = paginatePaperBlocksByHeight;

    function getPaperBlockOuterHeight(element, roundUp = true) {
        const style = window.getComputedStyle(element);
        const marginTop = parseFloat(style.marginTop) || 0;
        const marginBottom = parseFloat(style.marginBottom) || 0;
        const height = element.getBoundingClientRect().height / getPaperLayoutScale(element) + marginTop + marginBottom;
        return roundUp ? Math.ceil(height - 0.000001) : height;
    }

    function getPaperLayoutScale(element) {
        const page = element && typeof element.closest === 'function' ? element.closest('.a4-paper-sheet') : null;
        if (!page || !page.offsetWidth) return 1;
        const scale = page.getBoundingClientRect().width / page.offsetWidth;
        return Number.isFinite(scale) && scale > 0 ? scale : 1;
    }

    function applyPaperPreviewZoom(sheet) {
        if (!sheet || !sheet.clientWidth || !sheet.style) return;
        const style = window.getComputedStyle(sheet);
        const available = sheet.clientWidth - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0);
        if (available <= 0) return;
        // Scale the page after layout, so rounding at mobile zoom cannot change
        // line wrapping, image dimensions, or pagination.
        const zoom = Math.min(1, available / A4_PAGE.width);
        if (Math.abs(Number(sheet.dataset.paperPreviewZoom || 0) - zoom) < 0.0001) return;
        sheet.dataset.paperPreviewZoom = String(zoom);
        sheet.style.setProperty('--paper-preview-zoom', String(zoom));
    }

    function createMeasuredA4Page(meta, totalCount, totalScore, pageIndex, totalPages, pageLimit, blocks) {
        const page = document.createElement('div');
        page.className = 'a4-paper-sheet w-full max-w-[794px] h-[1123px] bg-white text-slate-900 px-10 py-12 shadow-2xl rounded-sm border border-slate-300 font-serif leading-relaxed relative overflow-hidden select-none mb-8';
        page.innerHTML = `
            ${pageIndex === 0 ? `<div class="paper-page-header">${renderA4Header(meta, totalCount, totalScore, totalPages)}</div>` : ''}
            <div class="paper-page-content space-y-1.5 text-[13px]"></div>
            <div class="paper-page-footer absolute bottom-5 left-0 right-0 text-center text-xs font-serif text-slate-700 tracking-wider">
                数学试题第 ${pageIndex + 1} 页（共 ${totalPages} 页）
            </div>
        `;
        updateMeasuredA4Page(page, pageIndex, totalPages, pageLimit, blocks);
        return page;
    }

    function wrapPaperPreviewPage(page) {
        const frame = document.createElement('div');
        frame.className = 'paper-preview-page';
        frame.appendChild(page);
        return frame;
    }

    function updateMeasuredA4Page(page, pageIndex, totalPages, pageLimit, blocks) {
        const closingLeading = blocks[blocks.length - 1]?.bottomLeading || 0;
        const isExpanded = blocks.reduce((height, block) => height + block.height, 0) - closingLeading > pageLimit;
        page.classList.toggle('a4-paper-sheet--expanded', isExpanded);
        page.dataset.paperPageIndex = String(pageIndex);
        page.dataset.paperPageExpanded = isExpanded ? 'true' : 'false';
        let notice = page.querySelector('.paper-oversize-notice');
        if (isExpanded && !notice) {
            notice = document.createElement('div');
            notice.className = 'paper-oversize-notice';
            notice.setAttribute('role', 'status');
            notice.textContent = '本页题目超过单页高度，预览已自动扩展以完整显示；导出时由排版引擎继续分页。';
            page.insertBefore(notice, page.querySelector('.paper-page-content'));
        } else if (!isExpanded && notice) {
            notice.remove();
        }
        page.querySelector('.paper-page-footer').textContent = `数学试题第 ${pageIndex + 1} 页（共 ${totalPages} 页）`;
    }

    function getA4PageHeightLimits(firstPage, firstContent, firstFooter) {
        const pageStyle = window.getComputedStyle(firstPage);
        const footerStyle = window.getComputedStyle(firstFooter);
        const pageRect = firstPage.getBoundingClientRect();
        const scale = getPaperLayoutScale(firstPage);
        // min-height stays at the standard A4 height even when an oversize page
        // expands. Never derive capacity from that expanded page's bottom.
        const standardHeight = parseFloat(pageStyle.minHeight) || 1123;
        const borderTop = parseFloat(pageStyle.borderTopWidth) || 0;
        const borderBottom = parseFloat(pageStyle.borderBottomWidth) || 0;
        const paddingTop = parseFloat(pageStyle.paddingTop) || 0;
        const footerTop = standardHeight - borderBottom - (parseFloat(footerStyle.bottom) || 0)
            - firstFooter.getBoundingClientRect().height / scale;
        const notice = firstPage.querySelector('.paper-oversize-notice');
        const contentTop = (firstContent.getBoundingClientRect().top - pageRect.top) / scale
            - (notice ? getPaperBlockOuterHeight(notice) : 0);
        const footerGap = 12;
        const paddingBottom = parseFloat(pageStyle.paddingBottom) || 0;
        const contentBottom = Math.min(footerTop - footerGap, standardHeight - borderBottom - paddingBottom);
        return {
            firstPageLimit: Math.max(0, Math.floor(contentBottom - contentTop)),
            laterPageLimit: Math.max(0, Math.floor(contentBottom - borderTop - paddingTop))
        };
    }

    function getPaperTextLeading(element) {
        if (!element?.matches('.paper-stem-paragraph, .paper-written-heading')) return null;
        const range = document.createRange();
        let top = Infinity;
        let bottom = -Infinity;
        const include = rect => {
            if (rect.width > 0 && rect.height > 0) {
                top = Math.min(top, rect.top);
                bottom = Math.max(bottom, rect.bottom);
            }
        };
        const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
            const text = walker.currentNode;
            if (!text.data.trim() || text.parentElement.closest('.katex')) continue;
            range.selectNodeContents(text);
            include(range.getBoundingClientRect());
        }
        element.querySelectorAll('.katex-html > .base, img').forEach(node => include(node.getBoundingClientRect()));
        if (top === Infinity) return null;
        const box = element.getBoundingClientRect();
        const scale = getPaperLayoutScale(element);
        const style = getComputedStyle(element);
        // Retain deliberate empty lines and trim only unused interline leading.
        const limit = Math.max(0, (parseFloat(style.lineHeight) - parseFloat(style.fontSize)) / 2) || 0;
        return {
            top: Math.min(limit, Math.max(0, (top - box.top) / scale)),
            bottom: Math.min(limit, Math.max(0, (box.bottom - bottom) / scale))
        };
    }

    function measurePaperBlock(node, roundHeight = true) {
        const body = node.querySelector('.paper-question-content');
        const zone = node.querySelector('[data-solution-space-total-px]');
        const spaceHeight = zone ? Number(zone.dataset.solutionSpaceTotalPx) || 0 : 0;
        const figure = zone && zone.querySelector('[data-solution-space-figure]');
        let first = node.querySelector('.paper-written-heading') || body?.firstElementChild;
        let last = zone ? zone.previousElementSibling : body?.lastElementChild;
        if (first?.matches('.paper-stem-fragment')) first = first.firstElementChild;
        if (last?.matches('.paper-stem-fragment')) last = last.lastElementChild;
        const topLeading = getPaperTextLeading(first);
        const bottomLeading = first === last ? topLeading : getPaperTextLeading(last);
        const firstFigure = body?.querySelector(':scope > .paper-stacked-figure');
        if (firstFigure) {
            let preceding = firstFigure.previousElementSibling;
            if (preceding?.matches('.paper-stem-fragment')) preceding = preceding.lastElementChild;
            const leading = preceding === first ? topLeading : getPaperTextLeading(preceding);
            firstFigure.style.marginTop = leading ? `-${leading.bottom}px` : '';
        }
        const afterTextSolutionSpace = spaceHeight > 0 && !figure && Boolean(bottomLeading);
        if (zone && spaceHeight > 0) {
            zone.style.height = `${spaceHeight}px`;
            zone.style.minHeight = '0px';
            // The blank represents a physical height. Remove editor margins
            // and unused leading where plain text meets that height.
            zone.style.marginTop = afterTextSolutionSpace ? `-${bottomLeading.bottom}px` : '';
            zone.style.marginBottom = afterTextSolutionSpace ? '0px' : '';
        }
        const minimumFirstSpaceHeight = figure
            ? Math.ceil((figure.getBoundingClientRect().bottom - zone.getBoundingClientRect().top) / getPaperLayoutScale(zone) + 2) : 0;
        const figureTop = first?.matches('.paper-stacked-figure') ? parseFloat(getComputedStyle(first).paddingTop) || 0 : 0;
        return {node, zone, type: node.dataset.paperBlockType || 'question',
            qType: node.dataset.paperBlockQtype || '', height: getPaperBlockOuterHeight(node, roundHeight),
            questionId: zone ? zone.dataset.solutionSpaceZoneQid : '',
                spaceHeight, minimumFirstSpaceHeight, lineHeight: zone ? Number(zone.dataset.solutionLinePx) || 0 : 0,
                topLeading: topLeading?.top || figureTop, bottomLeading: spaceHeight ? 0 : bottomLeading?.bottom || 0,
                afterTextSolutionSpace};
    }

    const paperQuestionSplits = new WeakMap();

    function splitLongPaperQuestion(block, pageLimit, restoreSplits) {
        if (block.type !== 'question'
                || block.height - block.spaceHeight + block.minimumFirstSpaceHeight <= pageLimit) return [block];

        const { node, zone } = block;
        const body = node.querySelector('.paper-question-content');
        const stem = body?.querySelector(':scope > .paper-stem-fragment');
        const figures = stem ? [...body.querySelectorAll(':scope > .paper-stacked-figure')] : [];
        if (figures.length < 2 || body.children.length !== 1 + figures.length + Number(Boolean(zone))) return [block];

        const stemParts = [...stem.children];
        const lastPart = stemParts[stemParts.length - 1];
        const groups = stemParts.map(part => [part]);
        const lastDisplay = lastPart?.querySelector(':scope > .katex-display');
        // If the last stem block and the first figure fit a complete page,
        // treat them as a single part. Each later figure remains independent.
        if (lastPart && getPaperBlockOuterHeight(lastDisplay || lastPart) + getPaperBlockOuterHeight(figures[0]) <= pageLimit) {
            groups[groups.length - 1].push(figures.shift());
        }
        figures.forEach(figure => groups.push([figure]));

        const stemChildren = [...stem.childNodes];
        const bodyChildren = [...body.childNodes];
        const card = node.querySelector('.paper-q-item');
        const written = body.parentElement.classList.contains('paper-written-question');
        const [first, ...later] = groups;
        card.classList.add('paper-q-item--continued');
        stem.replaceChildren(...(stemParts.length ? [first[0]] : []));
        body.replaceChildren(stem, ...first.slice(stemParts.length ? 1 : 0));
        const fragment = document.createDocumentFragment();
        const continuations = later.map((parts, index) => {
            const isLast = index === later.length - 1;
            const continuation = document.createElement('div');
            continuation.className = 'paper-page-block flow-root paper-question-continuation';
            continuation.classList.toggle('paper-written-question', written);
            continuation.classList.toggle('paper-question-continuation--end', isLast);
            continuation.dataset.paperBlockType = 'question_continuation';
            continuation.dataset.paperBlockQtype = block.qType;
            continuation.dataset.paperContinuationQid = card.dataset.qid;
            const content = document.createElement('div');
            content.className = 'paper-question-content flow-root';
            content.append(...parts);
            if (isLast && zone) content.append(zone);
            continuation.append(content);
            fragment.append(continuation);
            return continuation;
        });
        node.after(fragment);

        const restore = () => {
            stem.replaceChildren();
            stemChildren.forEach(child => stem.append(child));
            body.replaceChildren(...bodyChildren);
            card.classList.remove('paper-q-item--continued');
            continuations.forEach(continuation => continuation.remove());
        };
        const split = [node, ...continuations].map(part => measurePaperBlock(part, false));
        if (split.some(part => part.height - part.spaceHeight > pageLimit)) {
            restore();
            return [block];
        }
        restoreSplits.push(restore);
        return split;
    }

    function rebalanceA4PaperPages(sheet, meta, totalCount, totalScore) {
        if (!sheet || !sheet.querySelectorAll) return;
        paperQuestionSplits.get(sheet)?.forEach(restore => restore());
        sheet.querySelectorAll('.paper-solution-continuation').forEach(node => node.remove());
        const blockNodes = Array.from(sheet.querySelectorAll('.paper-page-block'));
        const firstPage = sheet.querySelector('.a4-paper-sheet');
        const firstContent = firstPage ? firstPage.querySelector('.paper-page-content') : null;
        const firstFooter = firstPage ? firstPage.querySelector('.paper-page-footer') : null;
        if (!blockNodes.length || !firstPage || !firstContent || !firstFooter) return;

        const { firstPageLimit, laterPageLimit } = getA4PageHeightLimits(firstPage, firstContent, firstFooter);
        const restoreSplits = [];
        blockNodes.forEach(node => { node.style.marginTop = ''; });
        const measuredBlocks = blockNodes.flatMap(node =>
            splitLongPaperQuestion(measurePaperBlock(node), laterPageLimit, restoreSplits));
        paperQuestionSplits.set(sheet, restoreSplits);
        const pages = paginatePaperBlocksByHeight(measuredBlocks, firstPageLimit, laterPageLimit);
        if (!pages.length) return;

        const savedScrollTop = sheet.scrollTop;
        const oldPages = Array.from(sheet.querySelectorAll('.paper-preview-page > .a4-paper-sheet'));
        const existingHeader = firstPage.querySelector('.paper-page-header');
        const newPages = [];
        pages.forEach((blocks, pageIndex) => {
            const pageLimit = pageIndex === 0 ? firstPageLimit : laterPageLimit;
            // Retain existing pages, especially the first page and its editable
            // header: even reparenting the same header node loses focus/IME.
            let page = oldPages[pageIndex];
            if (page) {
                updateMeasuredA4Page(page, pageIndex, pages.length, pageLimit, blocks);
            } else {
                page = createMeasuredA4Page(meta, totalCount, totalScore, pageIndex, pages.length, pageLimit, blocks);
                sheet.appendChild(wrapPaperPreviewPage(page));
            }
            newPages.push(page);
        });

        if (existingHeader) {
            const totalPagesNode = existingHeader.querySelector('[data-paper-total-pages]');
            if (totalPagesNode && totalPagesNode.textContent !== String(pages.length)) {
                totalPagesNode.textContent = String(pages.length);
            }
        }

        pages.forEach((blocks, pageIndex) => {
            const content = newPages[pageIndex].querySelector('.paper-page-content');
            const pageLimit = pageIndex === 0 ? firstPageLimit : laterPageLimit;
            let nextNode = content.firstElementChild;
            blocks.forEach(block => {
                if (block.type === 'solution_space_continuation') {
                    block.node = document.createElement('div');
                    block.node.className = 'paper-page-block paper-solution-continuation';
                    block.node.style.height = `${block.height}px`;
                    block.node.dataset.solutionSpaceContinuationQid = String(block.questionId);
                    block.node.innerHTML = '<span class="paper-solution-continuation-label">作答留白（续）</span>';
                } else if (block.zone && block.allocatedSpaceHeight !== undefined) {
                    block.zone.style.height = `${block.allocatedSpaceHeight}px`;
                }
                block.node.style.marginTop = block.trimTop ? `-${block.trimTop}px` : '';
                block.node.classList.toggle('paper-page-block--oversize', block.height - (block.bottomLeading || 0) > pageLimit);
                if (block.node !== nextNode) content.insertBefore(block.node, nextNode);
                nextNode = block.node.nextElementSibling;
            });
        });
        newPages.forEach(page => {
            const frame = page.parentElement;
            if (page.dataset.paperPageExpanded === 'true') {
                frame.style.setProperty('--paper-page-height', `${page.offsetHeight}px`);
            } else {
                frame.style.removeProperty('--paper-page-height');
            }
        });
        oldPages.slice(pages.length).forEach(page => page.parentElement.remove());
        sheet.scrollTop = savedScrollTop;
    }
    window.rebalanceA4PaperPages = rebalanceA4PaperPages;

    function getNumberedPaperSections(cart, meta, getQuestion) {
        const grouped = new Map();
        for (const item of cart) {
            const question = getQuestion(item);
            if (!question?.content?.trim()) continue;
            const type = question.question_type || 'single_choice';
            if (!grouped.has(type)) grouped.set(type, []);
            grouped.get(type).push(item);
        }
        const typeOrder = getPaperTypeOrder([...grouped.keys()], meta.paper_type, meta.section_order);
        const examStarts = new Map([['single_choice', 1], ['multi_choice', 9], ['fill_in_blank', 12], ['detailed_answer', 15]]);
        let number = 1;
        return typeOrder.filter(type => grouped.has(type)).map(type => {
            if (meta.paper_type === 'exam_19') number = examStarts.get(type);
            return {type, items: grouped.get(type).map(item => ({...item, questionNumber: number++}))};
        });
    }

    function generateA4PaperPagesHtml(cart, meta, totalCount, totalScore) {
        if (cart.length === 0) {
            return `
                <div class="a4-paper-sheet w-full max-w-[794px] h-[1123px] bg-white text-slate-900 px-10 py-12 shadow-2xl rounded-sm border border-slate-300 font-serif leading-relaxed relative overflow-hidden select-none">
                    ${renderA4Header(meta, totalCount, totalScore, 1)}
                    <div class="text-center py-24 text-slate-400 font-sans text-xs">暂无试题数据，请在左侧点击“加入试卷”添加题目</div>
                    <div class="paper-page-footer absolute left-0 right-0 text-center text-xs font-serif text-slate-700">数学试题第 1 页（共 1 页）</div>
                </div>
            `;
        }

        const sections = getNumberedPaperSections(cart, meta, item => window.PaperStore.questionsMap[item.id]);
        const blocks = [];
        const secNums = ['一', '二', '三', '四', '五'];
        let secIdx = 0;
        const isExam19 = (meta.paper_type === 'exam_19');

        sections.forEach(({type: qType, items}, sectionIndex) => {
            const secNum = secNums[secIdx] || (secIdx + 1);
            secIdx++;

            const writtenType = isWrittenQuestionType(qType);
            const typeLabel = escapeHtml(getQuestionTypeCn(qType));
            const safeType = escapeHtml(qType);
            const count = items.length;
            const secScore = items.reduce((sum, item) => sum + normalizePaperScore(item.score), 0);
            const unitScore = normalizePaperScore(items[0]?.score);

            let secHeaderText = '';
            if (meta.paper_type === 'quiz') {
                if (qType === 'single_choice') {
                    secHeaderText = `${secNum}、单选题`;
                } else if (qType === 'multi_choice') {
                    secHeaderText = `${secNum}、多选题`;
                } else if (qType === 'fill_in_blank') {
                    secHeaderText = `${secNum}、填空题`;
                } else {
                    secHeaderText = `${secNum}、${qType === 'detailed_answer' ? '解答题' : typeLabel}`;
                }
            } else {
                if (qType === 'single_choice') {
                    secHeaderText = `${secNum}、选择题：本题共 ${count} 小题，每小题 ${unitScore} 分，共 ${secScore} 分。在每小题给出的四个选项中，只有一项是符合题目要求的。`;
                } else if (qType === 'multi_choice') {
                    secHeaderText = `${secNum}、多选题：本题共 ${count} 小题，每小题 ${unitScore} 分，共 ${secScore} 分。在每小题给出的四个选项中，有多项符合题目要求。全部选对的得 ${unitScore} 分，部分选对的得部分分，有选错的得 0 分。`;
                } else if (qType === 'fill_in_blank') {
                    secHeaderText = `${secNum}、填空题：本题共 ${count} 小题，每小题 ${unitScore} 分，共 ${secScore} 分。`;
                } else {
                    secHeaderText = `${secNum}、${qType === 'detailed_answer' ? '解答题' : typeLabel}：本题共 ${count} 小题，共 ${secScore} 分。解答应写出文字说明、证明过程或演算步骤。`;
                }
            }

            blocks.push({
                type: 'section_title',
                qType: qType,
                html: `
                    <div class="paper-sec-block mb-3 flex items-start gap-3" data-qtype="${safeType}">
                        <h3 class="flex-1 min-w-0 font-bold font-serif mt-2 mb-2 text-slate-900">${secHeaderText}</h3>
                        ${isExam19 ? '' : `
                        <div class="paper-section-controls flex shrink-0 gap-1 print:hidden" aria-label="${typeLabel}大题排序">
                            <button type="button" data-section-move="up" onclick="window.movePaperSection(this.closest('[data-qtype]').dataset.qtype, 'up')" ${sectionIndex === 0 ? 'disabled' : ''}
                                class="min-h-[44px] min-w-[44px] px-2 rounded-lg text-xs font-sans text-slate-600 hover:bg-slate-100 disabled:opacity-30 disabled:cursor-default" aria-label="上移${typeLabel}大题" title="上移整个大题">↑ 上移</button>
                            <button type="button" data-section-move="down" onclick="window.movePaperSection(this.closest('[data-qtype]').dataset.qtype, 'down')" ${sectionIndex === sections.length - 1 ? 'disabled' : ''}
                                class="min-h-[44px] min-w-[44px] px-2 rounded-lg text-xs font-sans text-slate-600 hover:bg-slate-100 disabled:opacity-30 disabled:cursor-default" aria-label="下移${typeLabel}大题" title="下移整个大题">↓ 下移</button>
                        </div>`}
                    </div>
                `
            });

            items.forEach((item, subIdx) => {
                const globalQIndex = item.questionNumber;
                const q = window.PaperStore.questionsMap[item.id];
                const rawContent = q?.content ?? '';
                const figAlign = getQuestionFigAlign(q);
                const figSize = getQuestionFigSize(q);
                const figureMetrics = getDetachedFigureMetrics(rawContent, figAlign, figSize);
                const renderedFigAlign = figureMetrics.effectiveAlign;

                let solSpaceCm = 0;
                const solutionLines = getPaperSolutionLines(item);
                let isSolSpaceEmbedded = false;

                if (writtenType) {
                    const defaultFallback = meta.paper_type === 'exam_19' ? '0.0' : '7.0';
                    const defaultSpace = parseFloat(meta.solution_space_default !== undefined ? meta.solution_space_default : defaultFallback);
                    solSpaceCm = solutionLines === null
                        ? normalizePaperSolutionSpace(item.solution_space ?? defaultSpace)
                        : solutionLines * PAPER_SOLUTION_LINES.px * 2.54 / 96;

                    if (solutionLines === null && solSpaceCm > 0 && figureMetrics.count === 1
                            && ['bottom_left', 'center', 'bottom_right'].includes(renderedFigAlign)) {
                        isSolSpaceEmbedded = true;
                    }
                }

                const isChoiceQuestion = qType === 'single_choice' || qType === 'multi_choice';
                const choiceContentParts = isChoiceQuestion
                    ? splitChoiceContentForPaperPreview(rawContent)
                    : { stemRaw: rawContent, choicesRaw: '' };
                const contentRes = q ? formatQuestionContentHtml(choiceContentParts.stemRaw, q.id, figAlign, isSolSpaceEmbedded, true, figSize, q.image_layouts || {}, true) : '';
                const separatedChoicesHtml = q && choiceContentParts.choicesRaw
                    ? formatQuestionContentHtml(choiceContentParts.choicesRaw, q.id, figAlign, false, false, figSize, q.image_layouts || {})
                    : '';
                let contentHtml = '';
                let embeddedImgHtml = '';

                if (isSolSpaceEmbedded && typeof contentRes === 'object') {
                    contentHtml = contentRes.stemHtml;
                    embeddedImgHtml = contentRes.imgHtml || '';
                } else {
                    contentHtml = typeof contentRes === 'string' ? contentRes : (contentRes.stemHtml || '');
                }

                let stemLine = '';
                if (isChoiceQuestion) {
                    let stemContent = contentHtml;
                    let choicesGrid = separatedChoicesHtml;
                    if (!choicesGrid && (contentHtml.includes('choices-grid') || contentHtml.includes('katex-choices-grid') || contentHtml.includes('grid-cols-'))) {
                        const match = contentHtml.match(/([\s\S]*?)(<(?:div|p)[^>]*class="[^"]*(?:choices-grid|katex-choices-grid|grid-cols-[124])"[\s\S]*)/i);
                        if (match) {
                            stemContent = match[1];
                            choicesGrid = match[2];
                        }
                    }
                    if (typeof window.cleanChoiceStemParentheses === 'function') {
                        stemContent = window.cleanChoiceStemParentheses(stemContent);
                    } else {
                        stemContent = stemContent.replace(/(?:[\s\xa0\u3000]*[\(（]\s*\$?\s*(?:\\quad|\\qquad|\\hspace\{.*?\}|[\s\xa0\u3000_])*?\s*\$?\s*[\)）]\s*)+$/, '').replace(/\\paren\b/g, '').trim();
                    }

                    stemLine = `
                        <div class="paper-choice-stem-row flex justify-between items-baseline mb-1">
                            <div class="paper-choice-stem-text flex-1 min-w-0">${stemContent}</div>
                            <div class="shrink-0 ml-4 font-serif text-slate-900 font-normal select-none">（ &nbsp; ）</div>
                        </div>
                        <div class="paper-choice-options-row">${choicesGrid}</div>
                    `;
                } else {
                    stemLine = contentHtml;
                }

                let solutionBlankHtml = '';
                if (writtenType) {
                    const lineHeight = solutionLines === null ? 0 : PAPER_SOLUTION_LINES.px;
                    const spacePx = lineHeight ? solutionLines * lineHeight : Math.round(solSpaceCm * 96 / 2.54);
                    const isZero = solSpaceCm <= 0;

                    let embeddedImgContainer = '';
                    if (isSolSpaceEmbedded && embeddedImgHtml) {
                        const posClass = renderedFigAlign === 'center'
                            ? 'left-1/2 -translate-x-1/2'
                            : (renderedFigAlign === 'bottom_left' ? 'left-3' : 'right-3');
                        embeddedImgContainer = `
                            <div class="absolute ${posClass} top-2 z-10" data-solution-space-figure>
                                ${embeddedImgHtml}
                            </div>
                        `;
                    }

                    const embeddedFigureHeight = figureMetrics.count > 0
                        ? Math.max(180, figureMetrics.blockHeight)
                        : 180;
                    const minHeightStyle = (isSolSpaceEmbedded && embeddedImgHtml)
                        ? `min-height: ${Math.max(spacePx, embeddedFigureHeight)}px; height: ${Math.max(spacePx, embeddedFigureHeight)}px;`
                        : (isZero ? 'min-height: 20px;' : `height: ${spacePx}px;`);

                    solutionBlankHtml = `
                        <div class="solution-space-zone group/blank relative mt-2 mb-1 ${isZero ? 'py-1 border-b border-dashed border-slate-200 hover:border-sky-300' : 'rounded-lg border border-dashed border-sky-300/80 bg-sky-50/20'} transition-all" data-solution-space-zone-qid="${q.id}" data-solution-space-total-px="${Math.max(spacePx, isSolSpaceEmbedded && embeddedImgHtml ? embeddedFigureHeight : 0)}" data-solution-space-cm="${solSpaceCm}" data-solution-line-px="${lineHeight}" style="${minHeightStyle}"
                            onclick="if (!event.target.closest('button,input,a,[data-solution-space-figure]')) window.focusPaperSolutionLines(${q.id})">
                            ${embeddedImgContainer}
                            <!-- Anchor controls to the zone's top edge. They stay out
                                 of document flow, so preview pagination remains stable. -->
                            <div class="solution-space-controls absolute right-2 top-2 opacity-0 group-hover/blank:opacity-100 focus-within:opacity-100 transition-opacity flex items-center space-x-1 whitespace-nowrap bg-white/95 backdrop-blur-sm px-2 py-0.5 rounded-lg border border-slate-200 shadow-sm text-[10px] font-sans select-none z-20" data-solution-space-controls-qid="${q ? q.id : 0}">
                                <span class="text-slate-400 mr-1 font-medium">留白微调:</span>
                                <button type="button" data-solution-space-delta="-1" onclick="event.stopPropagation(); window.updateQuestionSolutionSpace(${q ? q.id : 0}, -1.0)" class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 hover:bg-brand-100 hover:text-brand-700 font-bold transition-all" title="减少 1cm 留白">
                                    - 1cm
                                </button>
                                <button type="button" data-solution-space-delta="-0.5" onclick="event.stopPropagation(); window.updateQuestionSolutionSpace(${q ? q.id : 0}, -0.5)" class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 hover:bg-brand-100 hover:text-brand-700 font-bold transition-all" title="减少 0.5cm 留白">
                                    - 0.5
                                </button>
                                <span class="inline-flex w-14 justify-center px-1 font-bold text-brand-600" data-solution-space-value="${q ? q.id : 0}"><input type="number" min="0" max="30" step="0.5" value="${solSpaceCm.toFixed(1)}" data-solution-space-input="${q ? q.id : 0}" aria-label="本题留白厘米，0到30" class="paper-solution-space-input" onclick="event.stopPropagation()" onkeydown="event.stopPropagation(); if(event.key==='Enter') this.blur()" onchange="window.setQuestionSolutionSpace(${q ? q.id : 0}, this.value)"></span><span>cm</span>
                                <button type="button" data-solution-space-delta="0.5" onclick="event.stopPropagation(); window.updateQuestionSolutionSpace(${q ? q.id : 0}, 0.5)" class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 hover:bg-brand-100 hover:text-brand-700 font-bold transition-all" title="增加 0.5cm 留白">
                                    + 0.5
                                </button>
                                <button type="button" data-solution-space-delta="1" onclick="event.stopPropagation(); window.updateQuestionSolutionSpace(${q ? q.id : 0}, 1.0)" class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 hover:bg-brand-100 hover:text-brand-700 font-bold transition-all" title="增加 1cm 留白">
                                    + 1cm
                                </button>
                            </div>
                            <div class="absolute inset-0 flex items-center justify-center pointer-events-none ${isZero ? 'opacity-0 group-hover/blank:opacity-70' : 'opacity-40 group-hover/blank:opacity-80'} transition-opacity">
                                <span class="text-[10px] font-sans text-sky-700 font-medium tracking-wider select-none">
                                    <i class="fa-solid fa-pen-ruler mr-1"></i> ${solutionLines === null
                                        ? `${typeLabel}留白区域 (${solSpaceCm.toFixed(1)} cm)`
                                        : `留白 ${solutionLines} 行`}
                                </span>
                            </div>
                        </div>
                    `;
                }

                const numberHtml = `<span class="paper-question-number text-slate-900">${globalQIndex}.</span>`;
                const pointsHtml = Number(item.score) > 0
                    ? `<span class="paper-written-points">（${Number(item.score)}&nbsp;分）</span>` : '';
                const itemHtml = `
                    <div class="paper-q-item group relative text-[13px] leading-normal font-serif p-2 rounded-xl border border-transparent hover:border-brand-200 hover:bg-brand-50/30 transition-colors duration-200 cursor-grab active:cursor-grabbing mb-2"
                        draggable="true"
                        data-qid="${q ? q.id : ''}"
                        data-qtype="${safeType}"
                        data-sub-index="${subIdx}"
                        ondragstart="onPaperCanvasDragStart(event, ${q ? q.id : 0}, ${subIdx}, this.dataset.qtype)"
                        ondragover="onPaperCanvasDragOver(event)"
                        ondragenter="onPaperCanvasDragEnter(event)"
                        ondragleave="onPaperCanvasDragLeave(event)"
                        ondragend="onPaperCanvasDragEnd(event)"
                        ondrop="onPaperCanvasDrop(event)">

                        <!-- Hover Action Bar: Drag Handle & Quick Move/Remove Buttons -->
                        <div class="paper-canvas-toolbar absolute right-2 top-2 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex items-center space-x-1.5 px-2.5 py-1 rounded-lg text-[10px] font-sans select-none z-10">
                            ${writtenType ? `<button type="button" data-paper-solution-lines="${q.id}"
                                class="toolbar-btn px-1 py-0.5" title="回车增加一行，退格减少一行"
                                aria-keyshortcuts="Enter Backspace" onkeydown="window.editPaperSolutionLines(event, ${q.id})"
                                onclick="this.focus({preventScroll: true})">${solutionLines === null ? '留白行数' : `留白 ${solutionLines} 行`}</button>` : ''}
                            <span class="toolbar-label font-medium mr-0.5"><i class="fa-solid fa-grip-vertical"></i> 按住拖拽排序</span>
                            <button type="button" data-paper-move="up" onclick="event.stopPropagation(); window.movePaperQuestionWithinType(this.closest('[data-qtype]').dataset.qtype, ${subIdx}, 'up', this)" ${subIdx === 0 ? 'disabled' : ''} class="toolbar-btn p-0.5 disabled:opacity-30" aria-label="上移第 ${globalQIndex} 题" title="上移">
                                <i class="fa-solid fa-chevron-up"></i>
                            </button>
                            <button type="button" data-paper-move="down" onclick="event.stopPropagation(); window.movePaperQuestionWithinType(this.closest('[data-qtype]').dataset.qtype, ${subIdx}, 'down', this)" ${subIdx === items.length - 1 ? 'disabled' : ''} class="toolbar-btn p-0.5 disabled:opacity-30" aria-label="下移第 ${globalQIndex} 题" title="下移">
                                <i class="fa-solid fa-chevron-down"></i>
                            </button>
                            <button onclick="event.stopPropagation(); window.removeFromCart(${q ? q.id : 0})" class="toolbar-btn p-0.5 hover:text-rose-500" title="移出试卷">
                                <i class="fa-solid fa-xmark"></i>
                            </button>
                        </div>

                        <div class="${writtenType ? 'paper-written-question' : 'flex items-baseline'}">
                            ${writtenType ? `<div class="paper-written-heading flex items-baseline">${numberHtml}${pointsHtml}</div>` : numberHtml}
                            <div class="paper-question-content min-w-0 flex-1">
                                ${stemLine}
                                ${solutionBlankHtml}
                            </div>
                        </div>
                    </div>
                `;

                blocks.push({
                    type: 'question',
                    qType: qType,
                    html: itemHtml
                });

            });
        });

        const initialContent = blocks.map((block, index) => `
            <div class="paper-page-block flow-root" data-paper-block-index="${index}" data-paper-block-type="${block.type}" data-paper-block-qtype="${escapeHtml(block.qType || '')}">
                ${block.html}
            </div>
        `).join('');

        // Render all blocks once at the exact A4 width. After KaTeX and choice
        // layout finish, rebalanceA4PaperPages measures these DOM nodes and
        // replaces this provisional page with the real page set.
        return `
            <div class="paper-preview-page"><div class="a4-paper-sheet w-full max-w-[794px] h-[1123px] bg-white text-slate-900 px-10 py-12 shadow-2xl rounded-sm border border-slate-300 font-serif leading-relaxed relative overflow-hidden select-none mb-8" data-paper-page-index="0">
                <div class="paper-page-header">${renderA4Header(meta, totalCount, totalScore, 1)}</div>
                <div class="paper-page-content space-y-1.5 text-[13px]">
                    ${initialContent}
                </div>
                <div class="paper-page-footer absolute bottom-5 left-0 right-0 text-center text-xs font-serif text-slate-700 tracking-wider">
                    数学试题第 1 页（共 1 页）
                </div>
            </div></div>
        `;
    }

    window.movePaperSection = function (qType, direction) {
        const store = window.PaperStore;
        if (store.meta.paper_type === 'exam_19' || !['up', 'down'].includes(direction)) return;
        const present = store.cart.map(item => store.questionsMap[item.id])
            .filter(q => q && q.content && q.content.trim())
            .map(q => q.question_type || 'single_choice');
        const order = getPaperTypeOrder(present, store.meta.paper_type, store.meta.section_order);
        const visible = order.filter(type => present.includes(type));
        const index = visible.indexOf(qType);
        const targetIndex = index + (direction === 'up' ? -1 : 1);
        if (index < 0 || targetIndex < 0 || targetIndex >= visible.length) return;
        const from = order.indexOf(qType);
        order.splice(from, 1);
        const to = order.indexOf(visible[targetIndex]);
        order.splice(direction === 'up' ? to : to + 1, 0, qType);
        store.meta.section_order = order;
        saveMetaToStorage();
        window.renderPaperCanvas();
        const focusSection = () => {
            const section = Array.from(document.querySelectorAll('.paper-sec-block'))
                .find(element => element.dataset.qtype === qType);
            if (!section) return;
            section.scrollIntoView({ block: 'nearest' });
            const buttons = Array.from(section.querySelectorAll('[data-section-move]'));
            const button = buttons.find(item => item.dataset.sectionMove === direction && !item.disabled)
                || buttons.find(item => !item.disabled);
            if (button) button.focus({ preventScroll: true });
        };
        // Follow the moved heading after the canvas has restored its scroll position.
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(focusSection);
        else focusSection();
    };

    // Reorder Items strictly within the same Question Type section
    window.applyPaperPreviewZoom = applyPaperPreviewZoom;
