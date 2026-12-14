'use strict';
    function waitForPandocDecision() {
        resetPandocInstallModal();
        setPandocModalVisible(true);
        return new Promise(resolve => {
            const install = document.getElementById('pandocInstallBtn');
            const compatibility = document.getElementById('pandocCompatibilityBtn');
            const cancel = document.getElementById('pandocCancelBtn');
            const finish = decision => {
                if (install) install.onclick = null;
                if (compatibility) compatibility.onclick = null;
                if (cancel) cancel.onclick = null;
                if (decision !== 'install') setPandocModalVisible(false);
                resolve(decision);
            };
            if (install) install.onclick = () => finish('install');
            if (compatibility) compatibility.onclick = () => finish('compatibility');
            if (cancel) cancel.onclick = () => finish('cancel');
        });
    }

    async function pollPandocInstall(taskId) {
        const deadline = Date.now() + MathBankTimeouts.PANDOC_INSTALL_MS;
        while (Date.now() < deadline) {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), Math.min(MathBankTimeouts.QUERY_MS, deadline - Date.now()));
            try {
                const response = await fetch(`/api/runtime/pandoc/install/${encodeURIComponent(taskId)}`, {signal: controller.signal});
                if (!response.ok) {
                    const error = new Error(response.status === 404 ? 'Pandoc 安装任务已失效。' : '暂时无法查询 Pandoc 安装进度。');
                    error.pandocTaskTerminal = response.status === 404;
                    throw error;
                }
                const data = await response.json();
                const state = data.pandoc || {};
                updatePandocInstallProgress(state);
                if (state.status === 'completed' || state.status === 'ready') return true;
                if (state.status === 'error') {
                    const error = new Error(state.error || state.message || 'Pandoc 安装失败。');
                    error.pandocTaskTerminal = true;
                    throw error;
                }
            } catch (error) {
                if (error.name === 'AbortError') throw new Error('查询 Pandoc 安装进度超时，可重新连接原任务。');
                throw error;
            } finally {
                clearTimeout(timeout);
            }
            await new Promise(resolve => setTimeout(resolve, 750));
        }
        throw new Error('Pandoc 安装等待超时，可重新连接原任务查看进度。');
    }

    async function installPandocAndContinue(existingTaskId = null) {
        let retainedTaskId = existingTaskId;
        while (true) {
            try {
                let state;
                if (retainedTaskId) {
                    state = { task_id: retainedTaskId };
                } else {
                    updatePandocInstallProgress({ progress: 0, message: '正在准备安装…' });
                    const response = await fetch('/api/runtime/pandoc/install', { method: 'POST' });
                    const data = await response.json();
                    if (!response.ok || data.status !== 'success') {
                        throw new Error(data.message || 'Pandoc 安装任务创建失败。');
                    }
                    state = data.pandoc || {};
                }
                if (state.status !== 'ready') {
                    if (!state.task_id) throw new Error('Pandoc 安装任务缺少标识。');
                    retainedTaskId = state.task_id;
                    await pollPandocInstall(state.task_id);
                }
                setPandocModalVisible(false);
                if (window.showToast) window.showToast('Word 可编辑公式组件已安装，正在继续导出…', 'success');
                return true;
            } catch (error) {
                if (error?.pandocTaskTerminal) retainedTaskId = null;
                showPandocInstallError(error && error.message ? error.message : 'Pandoc 安装失败。', Boolean(retainedTaskId));
                const decision = await new Promise(resolve => {
                    const install = document.getElementById('pandocInstallBtn');
                    const compatibility = document.getElementById('pandocCompatibilityBtn');
                    const cancel = document.getElementById('pandocCancelBtn');
                    if (install) install.onclick = () => resolve('retry');
                    if (compatibility) compatibility.onclick = () => resolve('compatibility');
                    if (cancel) cancel.onclick = () => resolve('cancel');
                });
                if (decision === 'retry') continue;
                setPandocModalVisible(false);
                return decision === 'compatibility';
            }
        }
    }

    async function ensurePandocForWordExport() {
        let response;
        try {
            response = await fetch('/api/runtime/pandoc/status');
            if (!response.ok) throw new Error('无法检查 Pandoc 状态。');
            const data = await response.json();
            const state = data.pandoc || {};
            if (state.available || state.status === 'ready') return true;
            if (['queued', 'downloading', 'verifying'].includes(state.status) && state.task_id) {
                resetPandocInstallModal();
                setPandocModalVisible(true);
                updatePandocInstallProgress(state);
                return await installPandocAndContinue(state.task_id);
            }
            if (state.status === 'unsupported') {
                if (window.showToast) window.showToast('当前系统暂不支持自动安装 Pandoc，可使用兼容模式导出', 'warning');
            }
        } catch (error) {
            if (window.showToast) window.showToast(error.message || '无法检查 Word 公式组件', 'error');
            return false;
        }

        const decision = await waitForPandocDecision();
        if (decision === 'cancel') return false;
        if (decision === 'compatibility') return true;
        return installPandocAndContinue();
    }

    async function generateAndDownloadWord(payload) {
        try {
            const isExam19 = payload.paper_type === 'exam_19';
            if (window.showToast) {
                window.showToast(isExam19 ? '正在生成 Word 试卷及解析压缩包（正文+解析，不含答题卡）...' : '正在生成 Word 试卷及参考答案压缩包...', 'info');
            }
            const res = await fetch('/api/paper/export/word', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            if (!res.ok) {
                let message = 'Word 导出失败';
                try {
                    const data = await res.json();
                    message = paperExportErrorMessage(res, data, message);
                } catch (e) {}
                if (window.showToast) window.showToast(message, 'error');
                return;
            }

            rememberPaperExportPreflight(res);
            const blob = await res.blob();
            const rawTitle = (payload.title || '试卷').trim();
            const safeTitle = rawTitle.replace(/[/\\?%*:|"<>]/g, '_') || '试卷';
            const filename = `${safeTitle}_Word打包.zip`;
            const nativeCount = parseInt(res.headers.get('X-Word-Native-Formulas') || '0', 10);
            const fallbackCount = parseInt(res.headers.get('X-Word-Fallback-Formulas') || '0', 10);
            const failedCount = parseInt(res.headers.get('X-Word-Failed-Formulas') || '0', 10);

            if (typeof window.showSaveFilePicker === 'function') {
                try {
                    const handle = await window.showSaveFilePicker({
                        suggestedName: filename,
                        types: [{
                            description: 'Zip Archive',
                            accept: { 'application/zip': ['.zip'] }
                        }]
                    });
                    const writable = await handle.createWritable();
                    await writable.write(blob);
                    await writable.close();
                } catch (err) {
                    if (err && err.name === 'AbortError') return;
                    const url = URL.createObjectURL(blob);
                    const anchor = document.createElement('a');
                    anchor.href = url;
                    anchor.download = filename;
                    anchor.click();
                    URL.revokeObjectURL(url);
                }
            } else {
                const url = URL.createObjectURL(blob);
                const anchor = document.createElement('a');
                anchor.href = url;
                anchor.download = filename;
                anchor.click();
                URL.revokeObjectURL(url);
            }

            if (window.showToast) {
                const baseTip = `Word 打包《${filename}》导出成功（含试卷正文与含答案解析两份文档）！`;
                if (failedCount > 0) {
                    window.showToast(`Word 已导出。两份文档共 ${failedCount} 处公式未能转换，请查看红字「公式待核对」。`, 'warning');
                } else if (fallbackCount > 0) {
                    window.showToast(`${baseTip}，${nativeCount} 处原生公式，${fallbackCount} 处图片保真公式`, 'warning');
                } else if (nativeCount > 0) {
                    window.showToast(`${baseTip}，${nativeCount} 处公式均可直接编辑`, 'success');
                } else {
                    window.showToast(baseTip, 'success');
                }
            }
        } catch (e) {
            if (window.showToast) window.showToast('Word 生成请求异常', 'error');
        }
    }

    window.exportPaperWord = async function () {
        const cart = window.PaperStore.cart;
        if (cart.length === 0) {
            if (window.showToast) window.showToast('卷面为空，无法导出 Word 试卷', 'warning');
            return;
        }
        const actionKey = 'word';
        if (!beginPaperAction(actionKey, '导出 Word 试卷')) return;
        const expectedCartSignature = getPaperCartSignature();
        try {
            if (!await ensurePaperCartReady('导出 Word 试卷', expectedCartSignature)) return;
            if (!await ensurePandocForWordExport()) return;
            if (!isPaperCartSnapshotCurrent(expectedCartSignature, '导出 Word 试卷')) return;
            const payload = {
                title: window.PaperStore.meta.title,
                subtitle: window.PaperStore.meta.subtitle,
                paper_type: window.PaperStore.meta.paper_type,
                section_order: normalizeSectionOrder(window.PaperStore.meta.section_order),
                show_notice: window.PaperStore.meta.show_notice !== false,
                show_secret: window.PaperStore.meta.show_secret !== false,
                questions: buildCartQuestionsPayload()
            };
            await generateAndDownloadWord(payload);
        } finally {
            finishPaperAction(actionKey);
        }
    };

    window.exportPaperBundle = async function () {
        const cart = window.PaperStore.cart;
        if (cart.length === 0) {
            if (window.showToast) window.showToast('卷面为空，无法打包导出 LaTeX 资源包', 'warning');
            return;
        }
        const actionKey = 'bundle';
        if (!beginPaperAction(actionKey, '打包导出 LaTeX 资源')) return;
        const expectedCartSignature = getPaperCartSignature();

        try {
            if (!await ensurePaperCartReady('打包导出 LaTeX 资源', expectedCartSignature)) return;
            if (window.showToast) window.showToast('正在打包 LaTeX 源码并编译全套 PDF 归档...', 'info');

            const cartQuestions = buildCartQuestionsPayload();

            const payload = {
                title: window.PaperStore.meta.title,
                subtitle: window.PaperStore.meta.subtitle,
                paper_type: window.PaperStore.meta.paper_type,
                section_order: normalizeSectionOrder(window.PaperStore.meta.section_order),
                show_notice: window.PaperStore.meta.show_notice !== false,
                show_secret: window.PaperStore.meta.show_secret !== false,
                questions: cartQuestions
            };

            const res = await fetch('/api/paper/export/bundle', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            if (res.ok) {
                document.getElementById('paperCompileErrorPanel')?.remove();
                rememberPaperExportPreflight(res);
                const blob = await res.blob();
                const rawTitle = (window.PaperStore.meta.title || '试卷').trim();
                const safeTitle = rawTitle.replace(/[/\\?%*:|"<>]/g, '_') || '试卷';
                const filename = `${safeTitle}_LaTeX打包.zip`;

                if (typeof window.showSaveFilePicker === 'function') {
                    try {
                        const handle = await window.showSaveFilePicker({
                            suggestedName: filename,
                            types: [{
                                description: 'Zip Archive',
                                accept: { 'application/zip': ['.zip'] }
                            }]
                        });
                        const writable = await handle.createWritable();
                        await writable.write(blob);
                        await writable.close();
                        if (window.showToast) window.showToast(`LaTeX 打包归档已保存至指定目录`, 'success');
                        return;
                    } catch (err) {
                        if (err && err.name === 'AbortError') return;
                    }
                }

                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = filename;
                a.click();
                URL.revokeObjectURL(url);
                if (window.showToast) window.showToast(`LaTeX 打包《${filename}》导出成功！`, 'success');
            } else {
                const errData = await res.json();
                showPaperExportDiagnostic(errData.diagnostic, errData.message);
                if (window.showToast) window.showToast(paperExportErrorMessage(res, errData, '导出失败'), 'error');
            }
        } catch (e) {
            if (window.showToast) window.showToast('LaTeX 打包请求异常', 'error');
        } finally {
            finishPaperAction(actionKey);
        }
    };

    window.savePaperToDb = async function (archived = false) {
        const cart = window.PaperStore.cart;
        if (cart.length === 0) {
            if (window.showToast) window.showToast('卷面为空，无法保存试卷', 'warning');
            return;
        }
        const actionKey = 'save';
        if (!beginPaperAction(actionKey, '保存试卷')) return;
        const expectedCartSignature = getPaperCartSignature();

        try {
            if (archived) {
                await Promise.all(cart.map(item => window.waitForFigureLayoutWrite(item.id)));
                if (!isPaperCartSnapshotCurrent(expectedCartSignature, '保存试卷')) return;
            }
            if (!await ensurePaperCartReady('保存试卷', expectedCartSignature)) return;
            if (archived && cart.some(item => window.hasPendingFigureLayoutWrite(item.id))) {
                window.showToast?.('配图排版正在保存，请稍后重新归档。', 'warning');
                return;
            }
            const payload = {
                title: window.PaperStore.meta.title,
                subtitle: window.PaperStore.meta.subtitle,
                paper_type: window.PaperStore.meta.paper_type,
                section_order: normalizeSectionOrder(window.PaperStore.meta.section_order),
                show_notice: window.PaperStore.meta.show_notice !== false,
                show_secret: window.PaperStore.meta.show_secret !== false,
                solution_space_default: window.PaperStore.meta.solution_space_default,
                archived: archived === true,
                questions: archived ? cart.map(item => {
                    const checked = window.PaperStore.questionsMap[item.id];
                    if (!Number.isSafeInteger(checked?.revision)) throw new Error('缺少题目版本');
                    return {...item, expected_revision: checked.revision, expected_created_at: checked.created_at};
                }) : cart
            };

            const res = await fetch('/api/paper/save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            const data = await res.json();
            if (data.status === 'success') {
                if (window.showToast) window.showToast(archived ? '已归档，可在试卷记录中只读查看和导出。' : '试卷已保存到数据库，题目引用次数已自动更新！', 'success');
            } else {
                if (window.showToast) window.showToast(data.message || '保存失败', 'error');
            }
        } catch (e) {
            if (window.showToast) window.showToast('保存试卷请求异常', 'error');
        } finally {
            finishPaperAction(actionKey);
        }
    };

    // ----------------- Saved Papers Archive Library -----------------
    let savedPaperRecords = [];
    let savedPaperLoadSequence = 0;
    window.filterSavedPapers = function () {
        const container = document.getElementById('savedPapersListContainer');
        const countEl = document.getElementById('savedPaperTotalCount');
        if (!container) return;
            const term = (document.getElementById('savedPaperSearch')?.value || '').trim().toLocaleLowerCase();
            const type = document.getElementById('savedPaperType')?.value || '';
            const sort = document.getElementById('savedPaperSort')?.value || 'newest';
            const papers = savedPaperRecords.filter(paper => (!type || paper.paper_type === type) &&
                `${paper.title || ''} ${paper.subtitle || ''}`.toLocaleLowerCase().includes(term)).sort((a, b) =>
                sort === 'title' ? String(a.title || '').localeCompare(String(b.title || ''), 'zh-CN') :
                (sort === 'oldest' ? 1 : -1) * (String(a.created_at || '').localeCompare(String(b.created_at || '')) || Number(a.id) - Number(b.id)));
            const result = document.getElementById('savedPaperResultCount');
            if (result) result.textContent = `显示 ${papers.length} / ${savedPaperRecords.length} 份`;
            if (countEl) countEl.textContent = String(savedPaperRecords.length);
            if (papers.length === 0) {
                container.innerHTML = `
                    <div class="records-empty-state ui-state ui-state-empty">
                        <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-box-open"></i></span>
                        <strong class="ui-state-title">${savedPaperRecords.length ? '没有匹配的试卷' : '暂无保存的试卷'}</strong>
                        <span class="ui-state-description">${savedPaperRecords.length ? '请调整标题、类型或清空搜索条件。' : '在智能组卷中保存试卷后，会显示在这里。'}</span>
                    </div>
                `;
                return;
            }

            const paperTypeMap = {
                exam_19: '19题高考卷',
                exam: '常规试卷',
                quiz: '日常小练',
                handout: '讲义/教案'
            };
            container.innerHTML = `<div class="records-paper-grid">${papers.map((paper) => {
                const paperId = Number.parseInt(paper.id, 10);
                const typeLabel = paperTypeMap[paper.paper_type] || '试卷';
                const dateText = paper.created_at
                    ? new Date(paper.created_at).toLocaleString('zh-CN', {
                        year: 'numeric', month: '2-digit', day: '2-digit',
                        hour: '2-digit', minute: '2-digit'
                    })
                    : '未知时间';
                const score = escapeHtml(String(paper.total_score ?? 0));
                const questionCount = escapeHtml(String(paper.question_count ?? 0));
                const title = escapeHtml(paper.title || '未命名试卷');
                const subtitle = paper.subtitle
                    ? `备注：${escapeHtml(paper.subtitle)}`
                    : '暂无备注';

                return `
                    <article class="saved-paper-card">
                        <div class="saved-paper-card-heading">
                            <span class="saved-paper-type-badge">${paper.damaged ? '损坏' : paper.archived ? '只读归档' : '动态卷'} · ${escapeHtml(typeLabel)}</span>
                            <h4 title="${title}">${title}</h4>
                        </div>
                        <div class="saved-paper-card-meta">
                            <span><i class="fa-solid fa-calculator" aria-hidden="true"></i> ${score} 分</span>
                            <span><i class="fa-solid fa-list-check" aria-hidden="true"></i> ${questionCount} 题</span>
                            <span><i class="fa-regular fa-clock" aria-hidden="true"></i> ${escapeHtml(dateText)}</span>
                        </div>
                        <p class="saved-paper-card-note">${subtitle}</p>
                        ${paper.archived ? '' : `<button type="button" class="glass-btn" onclick="previewSavedPaper(${paperId})">查看分析</button>`}
                        <div class="saved-paper-card-actions">
                            <button type="button" class="saved-paper-load-action" onclick="loadSavedPaper(${paperId})" title="${paper.archived ? '预览归档内容及试卷分析' : '载入试卷至智能组卷工作区'}">
                                <i class="fa-solid fa-arrow-right-to-bracket" aria-hidden="true"></i><span>${paper.archived ? '预览分析' : '载入试卷'}</span>
                            </button>
                            <button type="button" class="saved-paper-pdf-action" onclick="quickExportPaperPdf(${paperId})" title="快速编译 PDF">
                                <i class="fa-solid fa-file-pdf" aria-hidden="true"></i><span>导出 PDF</span>
                            </button>
                            <button type="button" class="saved-paper-delete-action" onclick="deleteSavedPaper(${paperId})" aria-label="删除试卷 ${title}" title="删除此保存试卷">
                                <i class="fa-solid fa-trash-can" aria-hidden="true"></i>
                            </button>
                        </div>
                    </article>
                `;
            }).join('')}</div>`;
    };

    async function renderSavedPapersWorkspace() {
        const sequence = ++savedPaperLoadSequence;
        const container = document.getElementById('savedPapersListContainer');
        const countEl = document.getElementById('savedPaperTotalCount');
        if (!container) return;

        container.innerHTML = `
            <div class="records-loading-state ui-state ui-state-loading" role="status" aria-live="polite">
                <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-spinner fa-spin"></i></span>
                <strong class="ui-state-title">正在获取历史试卷</strong>
                <span class="ui-state-description">已保存的试卷记录加载完成后会显示在这里。</span>
            </div>
        `;

        try {
            const res = await fetch('/api/papers');
            const data = await res.json();
            if (data.status !== 'success' || !Array.isArray(data.data)) {
                throw new Error(data.message || '无法读取历史试卷');
            }

            if (sequence !== savedPaperLoadSequence) return;
            savedPaperRecords = data.data;
            window.filterSavedPapers();
        } catch (error) {
            if (sequence !== savedPaperLoadSequence) return;
            console.error(error);
            if (countEl) countEl.textContent = '0';
            container.innerHTML = `
                <div class="records-error-state ui-state ui-state-error" role="alert">
                    <span class="ui-state-icon" aria-hidden="true"><i class="fa-solid fa-circle-exclamation"></i></span>
                    <strong class="ui-state-title">历史试卷加载失败</strong>
                    <span class="ui-state-description">${escapeHtml(error.message || '请稍后重试')}</span>
                </div>
            `;
        }
    }

    window.closeSavedPapersModal = function () {
        const modal = document.getElementById('savedPapersModal');
        if (!modal) {
            if (window.PaperStore.activeWorkspace === 'records' && typeof window.selectWorkspace === 'function') {
                window.selectWorkspace('paper', '智能组卷');
            }
            return;
        }
        window.MathBankModal.close(modal);
        modal.remove();
    };

    window.openSavedPapersModal = async function () {
        const recordsWorkspace = document.getElementById('recordsWorkspaceSection');
        if (recordsWorkspace && typeof window.selectWorkspace === 'function') {
            window.selectWorkspace('records', '试卷记录');
            await renderSavedPapersWorkspace();
            return;
        }

        let modal = document.getElementById('savedPapersModal');
        if (modal) {
            window.MathBankModal.close(modal);
            modal.remove();
        }

        modal = document.createElement('div');
        modal.id = 'savedPapersModal';
        modal.className = 'fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-md flex items-center justify-center p-4 animate-in fade-in duration-200';
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-modal', 'true');
        modal.setAttribute('aria-labelledby', 'savedPapersModalTitle');
        modal.innerHTML = `
            <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl shadow-2xl w-full max-w-3xl max-h-[85vh] flex flex-col overflow-hidden font-sans">
                <!-- Header -->
                <div class="px-6 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between bg-slate-50/50 dark:bg-slate-800/50">
                    <div class="flex items-center space-x-2.5">
                        <div class="w-9 h-9 rounded-2xl bg-amber-500/10 text-amber-600 dark:text-amber-400 flex items-center justify-center font-bold text-lg">
                            <i class="fa-solid fa-folder-open"></i>
                        </div>
                        <div>
                            <h3 id="savedPapersModalTitle" class="font-bold text-slate-800 dark:text-slate-100 text-base">历史试卷归档库</h3>
                            <p class="text-xs text-slate-400">查看、一键载入还原或删除已保存的历史试卷记录</p>
                        </div>
                    </div>
                    <button type="button" data-modal-close onclick="closeSavedPapersModal()" aria-label="关闭历史试卷归档库" class="w-8 h-8 rounded-full hover:bg-slate-200/60 dark:hover:bg-slate-700 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 flex items-center justify-center transition-colors">
                        <i class="fa-solid fa-xmark text-sm"></i>
                    </button>
                </div>

                <!-- Body (Scrollable List) -->
                <div class="p-6 overflow-y-auto flex-1 space-y-3" id="savedPapersListContainer">
                    <div class="text-center py-12 text-slate-400 font-sans text-xs">
                        <i class="fa-solid fa-spinner fa-spin text-xl text-brand-500 mb-2 block"></i>
                        正在获取历史试卷列表...
                    </div>
                </div>

                <!-- Footer -->
                <div class="px-6 py-3.5 border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/50 flex items-center justify-between text-xs text-slate-400">
                    <span>共保存 <strong id="savedPaperTotalCount" class="text-slate-700 dark:text-slate-200">0</strong> 份历史试卷</span>
                    <button type="button" onclick="closeSavedPapersModal()" class="px-4 py-1.5 rounded-xl bg-slate-200 text-slate-700 hover:bg-slate-300 font-medium transition-colors dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700">
                        关闭窗口
                    </button>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
        window.MathBankModal.open(modal, { onEscape: window.closeSavedPapersModal });

        try {
            const res = await fetch('/api/papers');
            const data = await res.json();
            const container = document.getElementById('savedPapersListContainer');
            const countEl = document.getElementById('savedPaperTotalCount');

            if (data.status === 'success' && data.data) {
                const papers = data.data;
                if (countEl) countEl.textContent = papers.length;

                if (papers.length === 0) {
                    container.innerHTML = `
                        <div class="text-center py-16">
                            <div class="w-14 h-14 mx-auto rounded-3xl bg-slate-100 dark:bg-slate-800 text-slate-300 dark:text-slate-600 flex items-center justify-center text-2xl mb-3">
                                <i class="fa-solid fa-box-open"></i>
                            </div>
                            <p class="text-sm font-semibold text-slate-500 dark:text-slate-400">暂无保存的历史试卷</p>
                            <p class="text-xs text-slate-400 mt-1">在组卷工作台中挑选题目后点击“保存试卷”即可归档在此处</p>
                        </div>
                    `;
                    return;
                }

                const paperTypeMap = {
                    'exam_19': { label: '19题高考卷', color: 'bg-indigo-50 text-indigo-600 border-indigo-200 dark:bg-indigo-950/40 dark:border-indigo-800 dark:text-indigo-300' },
                    'exam': { label: '常规试卷', color: 'bg-emerald-50 text-emerald-600 border-emerald-200 dark:bg-emerald-950/40 dark:border-emerald-800 dark:text-emerald-300' },
                    'quiz': { label: '日常小练', color: 'bg-amber-50 text-amber-600 border-amber-200 dark:bg-amber-950/40 dark:border-amber-800 dark:text-amber-300' },
                    'handout': { label: '讲义/教案', color: 'bg-rose-50 text-rose-600 border-rose-200 dark:bg-rose-950/40 dark:border-rose-800 dark:text-rose-300' }
                };

                container.innerHTML = papers.map(p => {
                    const typeInfo = paperTypeMap[p.paper_type] || { label: '试卷', color: 'bg-slate-100 text-slate-600' };
                    const dateStr = p.created_at ? new Date(p.created_at).toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '未知时间';

                    return `
                        <div class="bg-slate-50/70 dark:bg-slate-800/40 border border-slate-200/80 dark:border-slate-700/60 rounded-2xl p-4 flex items-center justify-between hover:border-brand-200 dark:hover:border-brand-600 hover:shadow-md transition-all group">
                            <div class="flex-1 min-w-0 pr-4">
                                <div class="flex items-center space-x-2 mb-1">
                                    <span class="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full border ${typeInfo.color}">
                                        ${p.archived ? '只读归档 · ' : ''}${typeInfo.label}
                                    </span>
                                    <h4 class="font-bold text-slate-800 dark:text-slate-100 text-sm truncate group-hover:text-brand-600 transition-colors">${escapeHtml(p.title)}</h4>
                                </div>
                                <div class="flex items-center space-x-4 text-xs text-slate-400">
                                    <span><i class="fa-solid fa-calculator text-[10px] mr-1 text-slate-400"></i>总分: <strong class="text-slate-600 dark:text-slate-300">${p.total_score}分</strong></span>
                                    <span><i class="fa-solid fa-list-check text-[10px] mr-1 text-slate-400"></i>题目数: <strong class="text-slate-600 dark:text-slate-300">${p.question_count}题</strong></span>
                                    <span><i class="fa-regular fa-clock text-[10px] mr-1 text-slate-400"></i>${dateStr}</span>
                                </div>
                                ${p.subtitle ? `<p class="text-xs text-slate-400 mt-1 truncate italic">备注: ${escapeHtml(p.subtitle)}</p>` : ''}
                            </div>
                            <div class="flex items-center space-x-2 shrink-0">
                                <button onclick="loadSavedPaper(${p.id})" class="px-3 py-1.5 rounded-xl bg-brand-500 hover:bg-brand-600 active:scale-95 text-white text-xs font-semibold shadow-sm transition-all flex items-center space-x-1" title="载入试卷至工作台">
                                    <i class="fa-solid fa-arrow-right-to-bracket text-[11px]"></i>
                                    <span>${p.archived ? '预览分析' : '载入试卷'}</span>
                                </button>
                                <button onclick="quickExportPaperPdf(${p.id})" class="px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 active:scale-95 text-white text-xs font-semibold shadow-sm transition-all flex items-center space-x-1" title="快速编译 PDF">
                                    <i class="fa-solid fa-file-pdf text-[11px]"></i>
                                    <span>PDF</span>
                                </button>
                                <button onclick="deleteSavedPaper(${p.id})" class="p-1.5 rounded-xl text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 transition-colors" title="删除此保存试卷">
                                    <i class="fa-solid fa-trash-can text-xs"></i>
                                </button>
                            </div>
                        </div>
                    `;
                }).join('');
            }
        } catch (e) {
            console.error(e);
            const container = document.getElementById('savedPapersListContainer');
            if (container) {
                container.innerHTML = `<div class="text-center py-12 text-rose-500 text-xs">加载历史试卷失败: ${escapeHtml(e.message)}</div>`;
            }
        }
    };

    // Independent preview: never seed the editable cart, answer cache or local storage.
    function showSavedPaperPreview(paper) {
        const modal = document.createElement('div');
        modal.className = 'fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4';
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-modal', 'true');
        modal.setAttribute('aria-labelledby', 'paperPreviewTitle');
        modal.innerHTML = `<div class="bg-white dark:bg-slate-900 rounded-2xl w-full max-w-3xl max-h-[85vh] flex flex-col overflow-hidden">
            <div class="p-4 flex items-center gap-2 border-b"><h3 id="paperPreviewTitle" class="font-bold flex-1 truncate"></h3>
            <button type="button" class="glass-btn" data-modal-close>关闭</button></div>
            <div class="overflow-y-auto p-4 space-y-3"><div class="flex flex-wrap gap-2"></div><section class="space-y-2"></section></div></div>`;
        const title = modal.querySelector('h3');
        title.textContent = `${paper.archived ? '只读归档' : '动态卷'} · ${paper.title}`;
        const close = () => { window.MathBankModal.close(modal); modal.remove(); };
        modal.querySelector('[data-modal-close]').onclick = close;
        const section = modal.querySelector('section');
        const controls = section.previousElementSibling;
        const add = (parent, tag, text, style = '') => {
            const node = document.createElement(tag);
            node.className = style;
            node.textContent = text;
            parent.append(node);
            return node;
        };
        if (paper.archived) {
            for (const [target, label] of [['pdf', 'PDF 预览'], ['word', 'Word'], ['tex', 'LaTeX'], ['bundle', '全套 ZIP']]) {
                const button = add(controls, 'button', label, 'glass-btn');
                button.type = 'button';
                button.onclick = async () => {
                    if (button.disabled) return;
                    button.disabled = true;
                    button.setAttribute('aria-busy', 'true');
                    try {
                        if (target === 'pdf') await window.quickExportPaperPdf(paper.id, paper);
                        else await downloadSavedArchive(paper, target);
                    } finally {
                        button.disabled = false;
                        button.removeAttribute('aria-busy');
                    }
                };
            }
        }
        const labels = new Map((paper.question_types || []).map(t => [t.value, t.label]));
        const typeName = key => labels.get(key) || getQuestionTypeCn(key);
        const difficultyName = key => window.systemMetadata?.difficulties?.find(d => d.value === key)?.label || key;
        const summary = (values, unit, label) => Object.entries(values).map(([k, n]) => `${label(k)} ${n}${unit}`).join(' · ') || '暂无';
        const analysis = paper.analysis;
        if (paper.subtitle) add(section, 'p', paper.subtitle);
        add(section, 'h4', `共 ${paper.questions.length} 题 · ${paper.total_score} 分 · 缺答案 ${analysis.missing_answers} 题`, 'font-bold');
        add(section, 'p', '题型：' + summary(analysis.type_scores, '分', typeName));
        add(section, 'p', '难度：' + summary(analysis.difficulty_scores, '分', difficultyName));
        add(section, 'p', '已确认知识点：' + summary(analysis.knowledge_counts, '题', key => key));
        const sections = getNumberedPaperSections(paper.questions, paper, item => item.question);
        document.body.appendChild(modal);
        window.MathBankModal.open(modal, { onEscape: close });
        for (const {type, items} of sections) {
            add(section, 'h4', typeName(type), 'font-bold pt-4');
            for (const item of items) {
                const question = item.question;
                const card = add(section, 'article', '', 'border rounded-xl p-4 space-y-2');
                add(card, 'h5', `第 ${item.questionNumber} 题 · ${item.score} 分`, 'font-semibold');
                const version = Number.isSafeInteger(question.revision) ? ` · v${question.revision}` : '';
                add(card, 'p', `${paper.archived ? '归档时来源' : '当前来源'}：${question.source || '未填写'}${version}`, 'text-xs break-words');
                const stem = add(card, 'div', '', 'prose dark:prose-invert max-w-none');
                window.renderQuestionPreviewContent(stem, question.content, {imageLayouts: question.image_layouts});
                const details = add(card, 'details', '');
                add(details, 'summary', '答案与解析', 'cursor-pointer');
                details.ontoggle = () => {
                    if (!details.open || details.childElementCount > 1) return;
                    const answer = add(details, 'div', '', 'prose dark:prose-invert max-w-none');
                    window.renderReadOnlyQuestionAnswer(answer, question);
                    if (!answer.textContent.trim() && !answer.querySelector('img')) answer.textContent = '暂无答案与解析。';
                };
            }
        }
    }

    async function downloadSavedArchive(paper, target) {
        const payload = {archive_id: paper.id, archive_digest: paper.archive_digest};
        const key = target === 'word' ? 'word' : `archive:${target}:${paper.id}`;
        if (!beginPaperAction(key, '导出归档')) return;
        try {
            if (target === 'word') {
                if (await ensurePandocForWordExport()) await generateAndDownloadWord({...payload, title: paper.title, paper_type: paper.paper_type});
                return;
            }
            const response = await fetch(`/api/paper/export/${target}`, {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
            });
            if (!response.ok) {
                const error = await response.json();
                window.showToast?.(paperExportErrorMessage(response, error, '导出失败'), 'error');
                return;
            }
            rememberPaperExportPreflight(response);
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement('a');
            link.href = url;
            link.download = `试卷归档-${paper.id}-${target}.zip`;
            link.click();
            URL.revokeObjectURL(url);
        } catch (error) {
            window.showToast?.('归档导出失败，请重试。', 'error');
        } finally {
            finishPaperAction(key);
        }
    }

    window.previewSavedPaper = paperId => window.loadSavedPaper(paperId, true);
    window.loadSavedPaper = async function (paperId) {
        const previewOnly = arguments[1] === true;
        const sequence = (window.loadSavedPaper.sequence || 0) + 1;
        window.loadSavedPaper.sequence = sequence;
        try {
            if (window.showToast) window.showToast('正在载入试卷数据...', 'info');

            const res = await fetch(`/api/papers/${paperId}`);
            const data = await res.json();
            if (data.status === 'success' && data.data) {
                const paper = data.data;

                if (window.loadSavedPaper.sequence !== sequence) return;
                if (paper.archived || previewOnly) {
                    showSavedPaperPreview(paper);
                    return;
                }
                // Update metadata
                window.PaperStore.meta.title = paper.title || '未命名试卷';
                window.PaperStore.meta.subtitle = paper.subtitle || '';
                window.PaperStore.meta.paper_type = paper.paper_type || 'exam';
                window.PaperStore.meta.solution_space_default = paper.solution_space_default
                    ?? (paper.paper_type === 'exam_19' ? '0.0' : '7.0');
                window.PaperStore.meta.section_order = normalizeSectionOrder(paper.section_order);
                window.PaperStore.meta.show_notice = paper.show_notice !== false;
                window.PaperStore.meta.show_secret = paper.show_secret !== false;

                // Rebuild cart & questionsMap
                window.PaperStore.cart = [];
                if (paper.questions && paper.questions.length > 0) {
                    paper.questions.forEach(item => {
                        const qObj = item.question;
                        window.PaperStore.questionsMap[qObj.id] = qObj;
                        const entry = {id: qObj.id, score: item.score ?? 5};
                        if (item.solution_space_lines != null) {
                            entry.solution_space_lines = item.solution_space_lines;
                        } else if (item.solution_space != null) {
                            entry.solution_space = item.solution_space;
                        }
                        window.PaperStore.cart.push(entry);
                    });
                }
                window.PaperStore.streamPagination.selected.page = 1;
                window.PaperStore.cartQuestionLoad = {
                    loading: false,
                    error: '',
                    missingIds: [],
                    confirmedMissingIds: [],
                    failedIds: []
                };
                saveCartToStorage();
                saveMetaToStorage();

                // Close through the shared manager so background inert/aria state is restored.
                window.closeSavedPapersModal();

                // Re-render UI
                if (typeof window.renderPaperWorkspace === 'function') {
                    await window.renderPaperWorkspace();
                }
                if (window.showToast) window.showToast(`已成功载入试卷: 《${paper.title}》`, 'success');
            } else {
                if (window.showToast) window.showToast(data.message || '载入试卷失败', 'error');
            }
        } catch (e) {
            console.error('Load paper failed:', e);
            if (window.showToast) window.showToast('载入试卷请求失败', 'error');
        }
    };

    window.deleteSavedPaper = async function (paperId) {
        if (!confirm('确定要删除这份历史试卷记录吗？（不会影响题库中的题目数据）')) return;

        try {
            const res = await fetch(`/api/papers/${paperId}`, { method: 'DELETE' });
            const data = await res.json();
            if (data.status === 'success') {
                if (window.showToast) window.showToast('历史试卷已删除', 'success');
                window.openSavedPapersModal();
            } else {
                if (window.showToast) window.showToast(data.message || '删除失败', 'error');
            }
        } catch (e) {
            console.error('Delete paper failed:', e);
            if (window.showToast) window.showToast('删除试卷请求失败', 'error');
        }
    };

    window.quickExportPaperPdf = async function (paperId, preview = null) {
        const actionKey = `saved-pdf:${paperId}`;
        if (!beginPaperAction(actionKey, '导出历史试卷 PDF')) return;
        const tab = window.open('', '_blank');
        setPdfTabLoadingState(tab, '试卷 PDF 编译中', '📄', '正在读取并编译保存的试卷…');
        try {
            const data = preview ? {status: 'success', data: preview} : await (await fetch(`/api/papers/${paperId}`)).json();
            if (data.status !== 'success' || !data.data) throw new Error('无法读取试卷');
            {
                const paper = data.data;
                const cartQuestions = paper.archived ? null : (paper.questions || []).map(item => ({
                    id: item.id,
                    score: item.score,
                    solution_space_lines: item.solution_space_lines,
                    solution_space: item.solution_space ?? paper.solution_space_default,
                    figure_align: getQuestionFigAlign(item.question),
                    figure_align_custom: Boolean(item.question.figure_align_custom || item.question.custom_figure_align),
                    figure_size: getQuestionFigSize(item.question)
                }));


                const pdfRes = await fetch('/api/paper/export/pdf', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(paper.archived ? {archive_id: paper.id, archive_digest: paper.archive_digest} : {
                        title: paper.title,
                        subtitle: paper.subtitle,
                        paper_type: paper.paper_type,
                        section_order: normalizeSectionOrder(paper.section_order),
                        show_notice: paper.show_notice !== false,
                        show_secret: paper.show_secret !== false,
                        target: 'paper',
                        questions: cartQuestions
                    })
                });

                if (pdfRes.ok && pdfRes.headers.get('content-type')?.includes('application/pdf')) {
                    const blob = await pdfRes.blob();
                    const url = URL.createObjectURL(blob);
                    if (tab && !tab.closed) {
                        tab.location.href = url;
                    } else {
                        const link = document.createElement('a');
                        link.href = url;
                        link.download = `试卷-${paperId}.pdf`;
                        link.click();
                        URL.revokeObjectURL(url);
                    }
                } else {
                    let errorData = {};
                    try { errorData = await pdfRes.json(); } catch (e) {}
                    if (tab && !tab.closed) {
                        setPdfTabErrorState(tab, '试卷 PDF 编译失败', errorData.diagnostic, errorData.message || '编译 PDF 失败');
                    }
                    if (window.showToast) window.showToast(errorData.message || '编译 PDF 失败', 'error');
                }
            }
        } catch (e) {
            if (tab && !tab.closed) setPdfTabErrorState(tab, '导出失败', null, '请重新打开试卷记录。');
            window.showToast?.('读取试卷或导出 PDF 失败。', 'error');
        } finally {
            finishPaperAction(actionKey);
        }
    };

    // Dynamic Helper utilities
    const figureLayoutWrites = Object.create(null);
    const figureLayoutMutationRevision = Object.create(null);

    function persistedFigureAlign(q) {
        const value = String(q && q.figure_align || 'right');
        return ['right', 'bottom_left', 'center', 'bottom_right'].includes(value) ? value : 'right';
    }

    function snapshotFigureLayoutsForBankFetch() {
        const revisions = { ...figureLayoutMutationRevision };
        const pending = Object.create(null);
        Object.keys(figureLayoutWrites).forEach(key => {
            const state = figureLayoutWrites[key];
            const q = window.PaperStore.questionsMap[key];
            if (!state || state.pending <= 0 || !q) return;
            pending[key] = {
                figure_align: persistedFigureAlign(q),
                custom_figure_align: q.custom_figure_align,
                figure_align_custom: Boolean(q.figure_align_custom),
                figure_size: getQuestionFigSize(q)
            };
        });
        return { revisions, pending };
    }

    function preserveNewerFigureLayout(question, snapshot) {
        const qid = parseInt(question && question.id, 10);
        if (!qid || !snapshot) return;
        const revisionChanged = (figureLayoutMutationRevision[qid] || 0)
            !== (snapshot.revisions[qid] || 0);
        const pendingLayout = snapshot.pending[qid];
        if (!revisionChanged && !pendingLayout) return;
        const current = window.PaperStore.questionsMap[qid];
        const source = current || pendingLayout;
        if (!source) return;
        question.figure_align = persistedFigureAlign(source);
        question.custom_figure_align = source.custom_figure_align;
        question.figure_align_custom = Boolean(source.figure_align_custom || source.custom_figure_align);
        question.figure_size = getQuestionFigSize(source);
    }

    function getFigureLayoutWriteState(qid, q) {
        if (!figureLayoutWrites[qid]) {
            figureLayoutWrites[qid] = {
                revision: 0,
                questionRevision: q.revision,
                createdAt: q.created_at,
                pending: 0,
                tail: Promise.resolve(),
                settled: Promise.resolve(),
                confirmed: {
                    figure_align: persistedFigureAlign(q),
                    custom_figure_align: q.custom_figure_align,
                    figure_align_custom: Boolean(q.figure_align_custom),
                    figure_size: getQuestionFigSize(q)
                }
            };
        }
        return figureLayoutWrites[qid];
    }

    window.waitForFigureLayoutWrite = async function(qid) {
        const normalizedId = parseInt(qid, 10);
        if (!normalizedId) return;
        while (true) {
            const state = figureLayoutWrites[normalizedId];
            if (!state || state.pending <= 0) return;
            const observed = state.settled;
            await observed.catch(() => undefined);
            const latest = figureLayoutWrites[normalizedId];
            if (!latest || latest.pending <= 0) return;
        }
    };

    window.hasPendingFigureLayoutWrite = function(qid) {
        const normalizedId = parseInt(qid, 10);
        const state = normalizedId ? figureLayoutWrites[normalizedId] : null;
        return Boolean(state && state.pending > 0);
    };

    window.getFigureLayoutMutationRevision = function(qid) {
        const normalizedId = parseInt(qid, 10);
        return normalizedId ? (figureLayoutMutationRevision[normalizedId] || 0) : 0;
    };

    window.getCurrentQuestionFigureLayout = function(qid) {
        const normalizedId = parseInt(qid, 10);
        const question = normalizedId ? window.PaperStore.questionsMap[normalizedId] : null;
        return question ? {
            figure_align: persistedFigureAlign(question),
            figure_align_custom: Boolean(question.figure_align_custom || question.custom_figure_align),
            figure_size: getQuestionFigSize(question)
        } : null;
    };

    function applyQuestionFigureLayout(question, layout) {
        if (!question || !layout) return;
        question.figure_align = persistedFigureAlign(layout);
        question.custom_figure_align = layout.custom_figure_align;
        question.figure_align_custom = Boolean(layout.figure_align_custom || layout.custom_figure_align);
        question.figure_size = normalizeFigureSize(layout.figure_size);
    }

    function rerenderFigureLayoutPreviews() {
        if (typeof window.renderPart3QuestionStream === 'function') {
            window.renderPart3QuestionStream();
        }
        if (typeof window.renderPaperCanvas === 'function') {
            window.renderPaperCanvas();
        }
    }

    function refreshCurrentEditorFigureLayout(qid) {
        if (!window.EditorState || window.EditorState.questionId !== qid) return;
        if (typeof window.renderIllustrationBadges === 'function') {
            window.renderIllustrationBadges();
        }
        const textarea = document.getElementById('editContent');
        if (textarea) textarea.dispatchEvent(new Event('input'));
    }

    function syncCurrentEditorFigureLayout(qid, layout, commitBaseline = false, expectedCurrent = null) {
        if (!window.EditorState || window.EditorState.questionId !== qid || !window.FigureLayoutState) {
            return;
        }
        const align = persistedFigureAlign(layout);
        const size = normalizeFigureSize(layout && layout.figure_size);
        const customAlign = Boolean(
            layout && (layout.figure_align_custom || layout.custom_figure_align)
        );
        if (commitBaseline && typeof window.commitEditorFigureLayoutBaseline === 'function') {
            window.commitEditorFigureLayoutBaseline(qid, align, size, customAlign);
        }
        if (expectedCurrent && typeof window.FigureLayoutState.snapshot === 'function') {
            const editorLayout = window.FigureLayoutState.snapshot();
            if (editorLayout.figure_align !== persistedFigureAlign(expectedCurrent)
                    || editorLayout.figure_size !== normalizeFigureSize(expectedCurrent.figure_size)
                    || Boolean(editorLayout.figure_align_custom) !== Boolean(
                        expectedCurrent.figure_align_custom || expectedCurrent.custom_figure_align
                    )) {
                return;
            }
        }
        window.FigureLayoutState.setAlign(align);
        window.FigureLayoutState.setSize(size);
        window.FigureLayoutState.setCustomAlign(customAlign);
        refreshCurrentEditorFigureLayout(qid);
    }

    window.setFigureLayout = function (qid, alignVal, sizeVal) {
        qid = parseInt(qid, 10);
        if (!qid) return;
        const q = window.PaperStore.questionsMap[qid];
        if (!q) return;
        if (typeof window.isQuestionSaveInFlight === 'function' && window.isQuestionSaveInFlight()) {
            if (window.showToast) window.showToast('题目正在保存，请稍候再调整插图排版。', 'info');
            return;
        }

        const allowedAlignments = ['right', 'bottom_left', 'center', 'bottom_right'];
        const nextAlign = allowedAlignments.includes(alignVal) ? alignVal : getQuestionFigAlign(q);
        const nextSize = normalizeFigureSize(sizeVal);
        const writeState = getFigureLayoutWriteState(qid, q);
        const requestSequence = writeState.revision + 1;
        writeState.revision = requestSequence;
        writeState.pending += 1;
        figureLayoutMutationRevision[qid] = (figureLayoutMutationRevision[qid] || 0) + 1;
        const requestedLayout = {
            figure_align: nextAlign,
            custom_figure_align: nextAlign,
            figure_align_custom: true,
            figure_size: nextSize
        };

        // Optimistically update both layout dimensions so position and size never
        // drift apart between the bank card and the A4 canvas.
        applyQuestionFigureLayout(q, requestedLayout);
        syncCurrentEditorFigureLayout(qid, requestedLayout);

        const existingPopover = document.getElementById('figureAlignPopoverMenu');
        if (existingPopover) existingPopover.remove();
        rerenderFigureLayoutPreviews();

        const formData = new FormData();
        formData.append('figure_align', nextAlign);
        formData.append('figure_size', nextSize);

        const requestPromise = writeState.tail.catch(() => undefined).then(async () => {
            const base = writeState.questionRevision;
            if (base) formData.append('expected_revision', String(base));
            if (writeState.createdAt) formData.append('expected_created_at', writeState.createdAt);
            const res = await fetch(`/api/questions/${qid}/figure_layout`, { method: 'POST', body: formData });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.status !== 'success') {
                throw new Error(data.detail?.message || data.detail || data.message || `HTTP ${res.status}`);
            }
            // Advance only the exact edit base this server-confirmed layout replaced.
            if (Number.isSafeInteger(base) && data.revision === base + 1) {
                writeState.questionRevision = data.revision;
                const current = window.PaperStore.questionsMap[qid];
                if (current?.revision === base && current.created_at === writeState.createdAt) current.revision = data.revision;
                const editor = window.EditorState;
                if (editor?.questionId === qid && editor.revision === base && !editor.revisionConflict
                        && editor.createdAt === writeState.createdAt && !editor.draftId) {
                    editor.acknowledgeRevision(editor.snapshot(), {id: qid, revision: data.revision});
                }
            }
            return data;
        });
        writeState.tail = requestPromise;

        writeState.settled = requestPromise.then(data => {
            writeState.confirmed = {
                figure_align: allowedAlignments.includes(data.figure_align) ? data.figure_align : nextAlign,
                custom_figure_align: allowedAlignments.includes(data.figure_align) ? data.figure_align : nextAlign,
                figure_align_custom: data.figure_align_custom !== false,
                figure_size: normalizeFigureSize(data.figure_size || nextSize)
            };
            const editorReconciled = typeof window.reconcileEditorFigureLayout === 'function'
                && window.reconcileEditorFigureLayout(
                    qid,
                    writeState.confirmed,
                    requestedLayout,
                    true
                );
            if (!editorReconciled && typeof window.commitEditorFigureLayoutBaseline === 'function'
                    && window.EditorState && window.EditorState.questionId === qid) {
                window.commitEditorFigureLayoutBaseline(
                    qid,
                    writeState.confirmed.figure_align,
                    writeState.confirmed.figure_size,
                    writeState.confirmed.figure_align_custom
                );
            }
            if (writeState.revision !== requestSequence) return;
            const currentQuestion = window.PaperStore.questionsMap[qid];
            applyQuestionFigureLayout(currentQuestion, writeState.confirmed);
            if (editorReconciled) refreshCurrentEditorFigureLayout(qid);
            else syncCurrentEditorFigureLayout(qid, writeState.confirmed, true, requestedLayout);
            rerenderFigureLayoutPreviews();
            const alignLabels = {
                'right': '题干右侧',
                'bottom_left': '下方居左',
                'center': '下方居中',
                'bottom_right': '下方居右'
            };
            const seqNum = currentQuestion && currentQuestion.seq_num !== undefined
                ? currentQuestion.seq_num
                : qid;
            if (window.showToast) {
                window.showToast(`已调整题目 #${seqNum} 插图：${alignLabels[writeState.confirmed.figure_align]} · ${FIGURE_SIZE_LABELS[writeState.confirmed.figure_size]}`, 'success');
            }
        })
        .catch(err => {
            if (writeState.revision !== requestSequence) return;
            const currentQuestion = window.PaperStore.questionsMap[qid];
            applyQuestionFigureLayout(currentQuestion, writeState.confirmed);
            const editorReconciled = typeof window.reconcileEditorFigureLayout === 'function'
                && window.reconcileEditorFigureLayout(
                    qid,
                    writeState.confirmed,
                    requestedLayout,
                    false
                );
            if (editorReconciled) refreshCurrentEditorFigureLayout(qid);
            else syncCurrentEditorFigureLayout(qid, writeState.confirmed, false, requestedLayout);
            rerenderFigureLayoutPreviews();
            console.error('Update figure layout failed:', err);
            if (window.showToast) window.showToast(`插图排版保存失败：${err.message}`, 'error');
        })
        .finally(() => {
            writeState.pending = Math.max(0, writeState.pending - 1);
            if (writeState.pending === 0 && writeState.revision === requestSequence) {
                delete figureLayoutWrites[qid];
            }
            if (typeof window.prunePaperQuestionCache === 'function') window.prunePaperQuestionCache();
        });
    };

    window.setFigureAlign = function (qid, alignVal) {
        const q = window.PaperStore.questionsMap[parseInt(qid, 10)] || {};
        const currentSize = getQuestionFigSize(q);
        const nextSize = alignVal === 'right' && ['medium', 'large'].includes(currentSize)
            ? 'small'
            : currentSize;
        window.setFigureLayout(qid, alignVal, nextSize);
    };

    window.setFigureSize = function (qid, sizeVal) {
        const q = window.PaperStore.questionsMap[parseInt(qid, 10)] || {};
        const currentAlign = getQuestionFigAlign(q);
        const nextAlign = currentAlign === 'right' && ['medium', 'large'].includes(sizeVal)
            ? 'bottom_right'
            : currentAlign;
        window.setFigureLayout(qid, nextAlign, sizeVal);
    };

    window.showFigureAlignPopover = function (event, qid) {
        event.preventDefault();
        event.stopPropagation();

        qid = parseInt(qid, 10);
        const q = window.PaperStore.questionsMap[qid] || {};
        const currentAlign = getQuestionFigAlign(q);
        const currentSize = getQuestionFigSize(q);

        // Remove existing popover
        const existingPopover = document.getElementById('figureAlignPopoverMenu');
        if (existingPopover) existingPopover.remove();

        const popover = document.createElement('div');
        popover.id = 'figureAlignPopoverMenu';
        popover.setAttribute('role', 'dialog');
        popover.setAttribute('aria-label', '调整插图排版');
        popover.className = 'fixed z-50 w-56 bg-white/95 backdrop-blur-md rounded-2xl border border-slate-200 shadow-xl p-2 font-sans text-xs flex flex-col space-y-1 animate-in fade-in zoom-in-95 duration-150 dark:bg-slate-800 dark:border-slate-700 text-slate-800 dark:text-slate-100';

        // Position popover near mouse cursor
        let left = event.clientX + 5;
        let top = event.clientY + 5;

        // Keep inside viewport bounds
        if (left + 220 > window.innerWidth) left = window.innerWidth - 230;
        if (top + 265 > window.innerHeight) top = window.innerHeight - 275;

        popover.style.left = `${left}px`;
        popover.style.top = `${top}px`;

        popover.innerHTML = `
            <div class="px-2 py-1 text-[11px] font-bold text-slate-400 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
                <span><i class="fa-solid fa-sliders text-brand-500 mr-1"></i> 调整插图排版</span>
                <button onclick="document.getElementById('figureAlignPopoverMenu').remove()" aria-label="关闭插图排版" class="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"><i class="fa-solid fa-xmark"></i></button>
            </div>
            <button onclick="window.setFigureAlign(${qid}, 'right')" aria-label="插图位置：题干右侧" aria-pressed="${currentAlign === 'right' ? 'true' : 'false'}" class="w-full text-left px-3 py-1.5 rounded-xl hover:bg-brand-50 hover:text-brand-600 transition-colors flex items-center justify-between ${currentAlign === 'right' ? 'bg-brand-50 font-bold text-brand-600' : ''}">
                <span><i class="fa-solid fa-align-right text-xs mr-2 text-brand-500"></i> 题干右侧 (默认)</span>
                ${currentAlign === 'right' ? '<i class="fa-solid fa-check text-xs"></i>' : ''}
            </button>
            <button onclick="window.setFigureAlign(${qid}, 'bottom_left')" aria-label="插图位置：题干下方居左" aria-pressed="${currentAlign === 'bottom_left' ? 'true' : 'false'}" class="w-full text-left px-3 py-1.5 rounded-xl hover:bg-brand-50 hover:text-brand-600 transition-colors flex items-center justify-between ${currentAlign === 'bottom_left' ? 'bg-brand-50 font-bold text-brand-600' : ''}">
                <span><i class="fa-solid fa-align-left text-xs mr-2 text-brand-500"></i> 题干下方居左</span>
                ${currentAlign === 'bottom_left' ? '<i class="fa-solid fa-check text-xs"></i>' : ''}
            </button>
            <button onclick="window.setFigureAlign(${qid}, 'center')" aria-label="插图位置：题干下方居中" aria-pressed="${currentAlign === 'center' ? 'true' : 'false'}" class="w-full text-left px-3 py-1.5 rounded-xl hover:bg-brand-50 hover:text-brand-600 transition-colors flex items-center justify-between ${currentAlign === 'center' ? 'bg-brand-50 font-bold text-brand-600' : ''}">
                <span><i class="fa-solid fa-align-center text-xs mr-2 text-brand-500"></i> 题干下方居中</span>
                ${currentAlign === 'center' ? '<i class="fa-solid fa-check text-xs"></i>' : ''}
            </button>
            <button onclick="window.setFigureAlign(${qid}, 'bottom_right')" aria-label="插图位置：题干下方居右" aria-pressed="${currentAlign === 'bottom_right' ? 'true' : 'false'}" class="w-full text-left px-3 py-1.5 rounded-xl hover:bg-brand-50 hover:text-brand-600 transition-colors flex items-center justify-between ${currentAlign === 'bottom_right' ? 'bg-brand-50 font-bold text-brand-600' : ''}">
                <span><i class="fa-solid fa-align-right text-xs mr-2 text-brand-500"></i> 题干下方居右</span>
                ${currentAlign === 'bottom_right' ? '<i class="fa-solid fa-check text-xs"></i>' : ''}
            </button>
            <div class="mt-1 border-t border-slate-100 px-1 pt-2 dark:border-slate-700">
                <div class="mb-1 flex items-center justify-between px-1 text-[10px] text-slate-400">
                    <span>尺寸</span>
                    <span>${currentAlign === 'right' ? '中/大图自动改为下方居右' : '下方布局生效'}</span>
                </div>
                <div class="flex items-center gap-1">
                    ${FIGURE_SIZE_VALUES.map(size => `
                        <button type="button" onclick="window.setFigureSize(${qid}, '${size}')"
                            class="min-w-0 flex-1 rounded-md border px-1.5 py-1 text-center text-[10px] transition-colors ${currentSize === size ? 'border-brand-200 bg-brand-50 font-bold text-brand-700' : 'border-slate-200 bg-white text-slate-500 hover:border-brand-200 hover:text-brand-600 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300'}"
                            title="${currentAlign === 'right' && ['medium', 'large'].includes(size) ? '为避免挤压题干，将自动改为下方居右' : `插图尺寸：${FIGURE_SIZE_LABELS[size]}`}"
                            aria-label="插图尺寸：${FIGURE_SIZE_LABELS[size]}" aria-pressed="${currentSize === size ? 'true' : 'false'}">${FIGURE_SIZE_LABELS[size]}</button>
                    `).join('')}
                </div>
            </div>
        `;

        document.body.appendChild(popover);

        // Click outside listener
        const closeHandler = function (e) {
            if (!popover.contains(e.target)) {
                popover.remove();
                document.removeEventListener('click', closeHandler);
            }
        };
        setTimeout(() => {
            document.addEventListener('click', closeHandler);
        }, 50);
    };

    function handleFigureAlignImageEvent(event) {
        const image = event.target && event.target.closest
            ? event.target.closest('img[data-figure-align-qid]')
            : null;
        if (!image) return;
        const qid = parseInt(image.dataset.figureAlignQid, 10);
        if (!qid) return;
        event.preventDefault();
        event.stopPropagation();
        window.showFigureAlignPopover(event, qid);
    }

    document.addEventListener('click', handleFigureAlignImageEvent);
    document.addEventListener('contextmenu', handleFigureAlignImageEvent);

    // Init on DOMContentLoaded
    document.addEventListener('DOMContentLoaded', function () {
        initPaperMobileTabs();
        initPaperSplitResizer();
        loadStateFromStorage();
        updateCartBadges();
    });
