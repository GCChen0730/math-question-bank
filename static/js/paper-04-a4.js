'use strict';
    function reorderItemsWithinType(cart, qType, fromSubIdx, toSubIdx) {
        const itemsOfType = [];
        cart.forEach((item) => {
            const q = window.PaperStore.questionsMap[item.id];
            const t = q ? q.question_type : 'single_choice';
            if (t === qType) {
                itemsOfType.push(item);
            }
        });

        if (fromSubIdx < 0 || fromSubIdx >= itemsOfType.length || toSubIdx < 0 || toSubIdx >= itemsOfType.length) {
            return cart;
        }

        const moved = itemsOfType.splice(fromSubIdx, 1)[0];
        itemsOfType.splice(toSubIdx, 0, moved);

        const newCart = [...cart];
        let subIdx = 0;
        cart.forEach((item, idx) => {
            const q = window.PaperStore.questionsMap[item.id];
            const t = q ? q.question_type : 'single_choice';
            if (t === qType) {
                newCart[idx] = itemsOfType[subIdx];
                subIdx++;
            }
        });

        return newCart;
    }

    // Move Question Order within same question type
    window.movePaperQuestionWithinType = function (qType, subIndex, direction, trigger) {
        const focusedQuestion = trigger === document.activeElement
            ? trigger.closest('.paper-q-item')?.dataset.qid : null;
        const cart = window.PaperStore.cart;
        const targetSubIdx = direction === 'up' ? subIndex - 1 : subIndex + 1;
        const reordered = reorderItemsWithinType(cart, qType, subIndex, targetSubIdx);
        if (reordered === cart) return;
        window.PaperStore.cart = reordered;
        saveCartToStorage();
        renderPart3QuestionStream();
        window.renderPaperCanvas();
        if (!focusedQuestion) return;

        const restoreFocus = () => {
            if (document.activeElement !== document.body) return;
            const question = Array.from(document.querySelectorAll('#paperCanvasSection .paper-q-item'))
                .find(item => item.dataset.qid === focusedQuestion);
            const buttons = Array.from(question?.querySelectorAll('[data-paper-move]:enabled') || []);
            const button = buttons.find(item => item.dataset.paperMove === direction) || buttons[0];
            if (!button?.getClientRects().length) return;
            button.focus({ preventScroll: true });
            button.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        };
        requestAnimationFrame(restoreFocus);
    };

    // Real-Time Dynamic Drag and Drop for A4 Paper Canvas Items (Restricted to same question type)
    let draggedItemData = null;
    let dragPlaceholder = null;

    function resetPaperDragTarget() {
        if (!draggedItemData) return;
        draggedItemData.target = null;
        const source = draggedItemData.element;
        if (dragPlaceholder && source.isConnected && source.parentNode) {
            source.parentNode.insertBefore(dragPlaceholder, source);
        }
    }

    function getPaperDragTargetPosition(cart, questionsMap, qType, sourceId, targetId, placeAfter) {
        const items = cart.filter(item => {
            const question = questionsMap[item.id];
            return question && question.question_type === qType;
        });
        const fromIndex = items.findIndex(item => item.id === sourceId);
        const targetIndex = items.findIndex(item => item.id === targetId);
        if (fromIndex < 0 || targetIndex < 0 || sourceId === targetId) return null;
        const insertionIndex = targetIndex + (placeAfter ? 1 : 0);
        return { fromIndex, toIndex: insertionIndex - (fromIndex < insertionIndex ? 1 : 0) };
    }

    window.onPaperCanvasDragStart = function (e, qid, subIndex, qType) {
        const card = e.currentTarget.closest('.paper-q-item');
        if (!card) return;

        draggedItemData = { 
            qid: parseInt(qid, 10),
            qType: qType,
            element: card,
            target: null
        };

        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', String(qid));

        // Create or reuse dynamic drop placeholder
        if (!dragPlaceholder) {
            dragPlaceholder = document.createElement('div');
            dragPlaceholder.className = 'paper-drag-placeholder border-2 border-dashed border-brand-500 bg-brand-50/70 rounded-xl my-2 flex items-center justify-center text-xs font-semibold text-brand-600 shadow-inner transition-all duration-200 select-none';
            dragPlaceholder.style.height = `${Math.max(48, card.offsetHeight - 8)}px`;
            dragPlaceholder.innerHTML = '<span class="flex items-center space-x-1.5"><i class="fa-solid fa-arrow-down-long text-brand-500 animate-bounce"></i> <span>释放在同题型内插入试题</span></span>';
            // The placeholder is a sibling of the card, so its drop does not
            // bubble through the card's inline handlers.
            dragPlaceholder.addEventListener('dragover', event => {
                if (draggedItemData && draggedItemData.target) {
                    event.preventDefault();
                    event.dataTransfer.dropEffect = 'move';
                }
            });
            dragPlaceholder.addEventListener('drop', event => window.onPaperCanvasDrop(event));
        }

        // Apply drag style to current card after browser creates drag ghost image
        setTimeout(() => {
            if (card.isConnected && draggedItemData && draggedItemData.element === card) {
                card.classList.add('opacity-30', 'scale-[0.98]', 'bg-slate-100');
                if (card.parentNode) {
                    card.parentNode.insertBefore(dragPlaceholder, card);
                }
            }
        }, 0);
    };

    window.onPaperCanvasDragOver = function (e) {
        e.preventDefault();
        if (!draggedItemData || !dragPlaceholder) return;

        const targetCard = e.target.closest('.paper-q-item');
        if (!targetCard || targetCard === draggedItemData.element) {
            if (!dragPlaceholder.contains(e.target)) resetPaperDragTarget();
            return;
        }

        // Strict boundary: check if targetCard belongs to the SAME question type section!
        const targetQType = targetCard.dataset.qtype;
        if (targetQType !== draggedItemData.qType) {
            // Different question type section! Disallow drag placeholder insertion
            e.dataTransfer.dropEffect = 'none';
            resetPaperDragTarget();
            return;
        }

        e.dataTransfer.dropEffect = 'move';
        const rect = targetCard.getBoundingClientRect();
        const midY = rect.top + rect.height / 2;
        draggedItemData.target = {
            qid: parseInt(targetCard.dataset.qid, 10),
            placeAfter: e.clientY >= midY
        };

        if (e.clientY < midY) {
            if (targetCard.previousElementSibling !== dragPlaceholder) {
                targetCard.parentNode.insertBefore(dragPlaceholder, targetCard);
            }
        } else {
            if (targetCard.nextElementSibling !== dragPlaceholder) {
                targetCard.parentNode.insertBefore(dragPlaceholder, targetCard.nextElementSibling);
            }
        }
    };

    window.onPaperCanvasDragEnter = function (e) {
        e.preventDefault();
    };

    window.onPaperCanvasDragLeave = function (e) {
        e.preventDefault();
    };

    window.onPaperCanvasDragEnd = function (e, didDrop = false) {
        const drag = draggedItemData;
        if (!drag) return;
        const card = e.currentTarget.closest('.paper-q-item');
        if (card) {
            card.classList.remove('opacity-30', 'scale-[0.98]', 'bg-slate-100');
        }

        if (dragPlaceholder && dragPlaceholder.parentNode) {
            dragPlaceholder.parentNode.removeChild(dragPlaceholder);
        }
        draggedItemData = null;
        dragPlaceholder = null;
        // Each question has its own page-block wrapper. Resolve the insertion
        // against the cart's same-type IDs, independently of wrappers or pages.
        const position = didDrop && drag.target ? getPaperDragTargetPosition(
            window.PaperStore.cart, window.PaperStore.questionsMap,
            drag.qType, drag.qid, drag.target.qid, drag.target.placeAfter
        ) : null;
        const reordered = position && position.fromIndex !== position.toIndex;
        if (reordered) {
            window.PaperStore.cart = reorderItemsWithinType(
                window.PaperStore.cart, drag.qType, position.fromIndex, position.toIndex
            );
            saveCartToStorage();
        }
        renderPart3QuestionStream();
        window.renderPaperCanvas();
        if (reordered && window.showToast) window.showToast('试题顺序已更新', 'info');
    };

    window.onPaperCanvasDrop = function (e) {
        e.preventDefault();
        const drag = draggedItemData;
        const targetCard = e.target.closest('.paper-q-item');
        const onPlaceholder = dragPlaceholder && dragPlaceholder.contains(e.target);
        // A final drop can follow the last dragover at a different position.
        // Never commit a stale target when released on the source or elsewhere.
        const validDrop = Boolean(drag && drag.target && (onPlaceholder || (
            targetCard && targetCard !== drag.element
            && targetCard.dataset.qtype === drag.qType
            && parseInt(targetCard.dataset.qid, 10) === drag.target.qid
        )));
        window.onPaperCanvasDragEnd(e, validDrop);
    };

    // Solution Space Handlers
    const PAPER_SOLUTION_LINES = window.__paperSolutionLines || {px: 21.84, max: 51};

    function getPaperSolutionLines(item) {
        const lines = item.solution_space_lines;
        return Number.isInteger(lines) && lines >= 0 && lines <= PAPER_SOLUTION_LINES.max ? lines : null;
    }

    window.focusPaperSolutionLines = function (qid) {
        document.querySelector(`[data-paper-solution-lines="${qid}"]`)?.focus({preventScroll: true});
    };

    window.editPaperSolutionLines = function (event, qid) {
        if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey
            || !['Enter', 'Backspace'].includes(event.key)) return;
        event.preventDefault();
        event.stopPropagation();
        const item = window.PaperStore.cart.find(entry => entry.id === qid);
        if (!item) return;
        const meta = window.PaperStore.meta;
        const previous = getPaperSolutionLines(item);
        const previousCm = normalizePaperSolutionSpace(item.solution_space ?? meta.solution_space_default);
        const lines = previous ?? Math.round(previousCm * 96 / 2.54 / PAPER_SOLUTION_LINES.px);
        const delta = event.key === 'Enter' ? 1 : -1;
        const updated = Math.max(0, Math.min(PAPER_SOLUTION_LINES.max, lines + delta));
        if (updated === previous) return;
        const selector = `[data-solution-space-controls-qid="${qid}"]`;
        const anchorTop = document.querySelector(selector)?.getBoundingClientRect().top;
        item.solution_space_lines = updated;
        delete item.solution_space;
        saveCartToStorage();
        window.renderPaperCanvas();
        window.focusPaperSolutionLines(qid);
        restoreSolutionSpaceControlViewport(qid, anchorTop, null);
    };

    function normalizePaperSolutionSpace(value, fallback = 0) {
        const numeric = Number(value);
        const safeFallback = Number.isFinite(Number(fallback)) ? Number(fallback) : 0;
        return Math.round(Math.max(0, Math.min(30, Number.isFinite(numeric) ? numeric : safeFallback)) * 10) / 10;
    }

    function restoreSolutionSpaceControlViewport(qid, anchorTop, activeDelta) {
        if (!Number.isFinite(anchorTop)) return;

        const restoreAnchor = () => {
            const nextControl = document.querySelector(`[data-solution-space-controls-qid="${qid}"]`);
            if (!nextControl) return;
            const shift = nextControl.getBoundingClientRect().top - anchorTop;
            if (Math.abs(shift) > 0.5) {
                let scrollParent = nextControl.parentElement;
                while (scrollParent) {
                    const style = window.getComputedStyle(scrollParent);
                    const canScroll = /(auto|scroll)/.test(style.overflowY || '') &&
                        scrollParent.scrollHeight > scrollParent.clientHeight + 1;
                    if (canScroll) {
                        scrollParent.scrollTop += shift;
                        break;
                    }
                    scrollParent = scrollParent.parentElement;
                }
            }
            if (activeDelta !== null && activeDelta !== undefined) {
                if (activeDelta === 'input') {
                    const input = nextControl.querySelector('[data-solution-space-input]');
                    if (input) input.focus({preventScroll: true});
                }
                const nextButton = Array.from(
                    nextControl.querySelectorAll('[data-solution-space-delta]')
                ).find(button => button.getAttribute('data-solution-space-delta') === String(activeDelta));
                if (nextButton) nextButton.focus({ preventScroll: true });
            }
        };

        // renderPaperCanvas schedules its own scroll restoration. Queue this
        // anchor correction afterwards, then repeat once for late layout.
        if (typeof requestAnimationFrame === 'function') {
            requestAnimationFrame(() => {
                restoreAnchor();
                requestAnimationFrame(restoreAnchor);
            });
        } else {
            restoreAnchor();
        }
    }

    window.updateQuestionSolutionSpace = function (qid, delta) {
        qid = parseInt(qid, 10);
        const item = window.PaperStore.cart.find(it => it.id === qid);
        if (!item) return;
        const currentControl = document.querySelector(
            `[data-solution-space-controls-qid="${qid}"]`
        );
        const anchorTop = currentControl
            ? currentControl.getBoundingClientRect().top
            : Number.NaN;
        const activeDelta = currentControl && currentControl.contains(document.activeElement)
            ? document.activeElement.getAttribute('data-solution-space-delta')
            : null;
        const defaultSpace = normalizePaperSolutionSpace(window.PaperStore.meta.solution_space_default,
            window.PaperStore.meta.paper_type === 'exam_19' ? 0 : 7);
        const lines = getPaperSolutionLines(item);
        let currentSpace = lines === null ? parseFloat(item.solution_space ?? defaultSpace) : lines * PAPER_SOLUTION_LINES.px * 2.54 / 96;
        if (isNaN(currentSpace)) currentSpace = 7.0;
        
        let newSpace = normalizePaperSolutionSpace(currentSpace + delta);
        item.solution_space = newSpace.toFixed(1);
        delete item.solution_space_lines;
        saveCartToStorage();
        window.renderPaperCanvas();
        restoreSolutionSpaceControlViewport(qid, anchorTop, activeDelta);
        const q = window.PaperStore.questionsMap[qid];
        const seqNum = (q && q.seq_num !== undefined) ? q.seq_num : qid;
        if (window.showToast) window.showToast(`题目 #${seqNum} 留白高度设为 ${newSpace.toFixed(1)} cm`, 'info');
    };

    window.setQuestionSolutionSpace = function (qid, value) {
        const item = window.PaperStore.cart.find(it => it.id === Number(qid));
        if (!item) return;
        const control = document.querySelector(`[data-solution-space-controls-qid="${Number(qid)}"]`);
        const anchorTop = control ? control.getBoundingClientRect().top : Number.NaN;
        const fallback = window.PaperStore.meta.paper_type === 'exam_19' ? 0 : 7;
        const previous = item.solution_space !== undefined ? item.solution_space
            : normalizePaperSolutionSpace(window.PaperStore.meta.solution_space_default, fallback);
        item.solution_space = normalizePaperSolutionSpace(value, Number(previous)).toFixed(1);
        delete item.solution_space_lines;
        saveCartToStorage();
        window.renderPaperCanvas();
        restoreSolutionSpaceControlViewport(Number(qid), anchorTop, 'input');
    };

    window.updateGlobalSolutionSpace = function (val) {
        const spaceVal = normalizePaperSolutionSpace(val).toFixed(1);
        window.PaperStore.meta.solution_space_default = spaceVal;
        window.PaperStore.cart.forEach(item => {
            item.solution_space = spaceVal;
            delete item.solution_space_lines;
        });
        saveMetaToStorage();
        saveCartToStorage();
        window.renderPaperCanvas();
        if (window.showToast) {
            window.showToast(`解答题全局留白设为 ${spaceVal} cm`, 'success');
        }
    };

    // Helper: build cart questions payload with solution_space
    function buildCartQuestionsPayload() {
        const cart = window.PaperStore.cart;
        const missingIds = getMissingCartQuestionIds();
        if (missingIds.length > 0) {
            throw new Error(`Cannot build paper payload with ${missingIds.length} unloaded question(s)`);
        }
        const defaultSpace = normalizePaperSolutionSpace(window.PaperStore.meta.solution_space_default,
            window.PaperStore.meta.paper_type === 'exam_19' ? 0 : 7).toFixed(1);
        return cart.map((item, idx) => {
            const q = window.PaperStore.questionsMap[item.id];
            return {
                id: item.id,
                score: normalizePaperScore(item.score),
                order: idx + 1,
                figure_align: getQuestionFigAlign(q),
                figure_align_custom: Boolean(q.figure_align_custom || q.custom_figure_align),
                figure_size: getQuestionFigSize(q),
                solution_space_lines: item.solution_space_lines,
                solution_space: item.solution_space !== undefined ? item.solution_space.toString() : defaultSpace
            };
        });
    }

    const PAPER_PREFLIGHT_HISTORY_KEY = 'mathbank_paper_export_preflights';

    function readPaperPreflightHistory() {
        try {
            const items = JSON.parse(localStorage.getItem(PAPER_PREFLIGHT_HISTORY_KEY) || '[]');
            return Array.isArray(items) ? items.filter(item => item && /^[a-f0-9]{32}$/.test(item.id)).slice(0, 5) : [];
        } catch (error) { return []; }
    }

    function rememberPaperExportPreflight(response, payload = null) {
        const report = payload && payload.preflight;
        const headerId = response && response.headers && response.headers.get('X-Export-Preflight-ID');
        const id = report && report.id || headerId;
        if (typeof id !== 'string' || !/^[a-f0-9]{32}$/.test(id)) return '';
        const record = { id, status: report && report.status || 'passed', recorded_at: new Date().toISOString() };
        const history = [record, ...readPaperPreflightHistory().filter(item => item.id !== id)].slice(0, 5);
        try { localStorage.setItem(PAPER_PREFLIGHT_HISTORY_KEY, JSON.stringify(history)); } catch (error) {}
        renderPaperExportPreflightHistory();
        return id;
    }

    function renderPaperExportPreflightHistory() {
        const actions = document.querySelector('#a4PaperPreviewSheet .paper-preview-actions');
        if (!actions) return;
        const old = document.getElementById('paperExportPreflightStatus');
        if (old) old.remove();
        const history = readPaperPreflightHistory();
        if (!history.length) return;
        const panel = document.createElement('div');
        panel.id = 'paperExportPreflightStatus';
        panel.className = 'mt-2 rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300';
        const title = document.createElement('div');
        title.textContent = '最近导出预检（保留最近 5 次）';
        title.className = 'mb-1 font-semibold';
        panel.appendChild(title);
        history.forEach(item => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'block py-1 text-left underline';
            button.textContent = `查看预检 ${item.id} · ${item.status}`;
            button.addEventListener('click', async () => {
                button.disabled = true;
                let detail = panel.querySelector('pre');
                if (!detail) {
                    detail = document.createElement('pre');
                    detail.className = 'mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all';
                    detail.setAttribute('aria-live', 'polite');
                    panel.appendChild(detail);
                }
                detail.textContent = '正在读取预检报告…';
                try {
                    const response = await fetch(`/api/paper/export/preflight/${item.id}`);
                    const data = await response.json();
                    if (!response.ok) throw new Error(data.message || '预检报告读取失败');
                    detail.textContent = JSON.stringify(data.preflight, null, 2);
                } catch (error) {
                    detail.textContent = error.message || '预检报告读取失败';
                } finally { button.disabled = false; }
            });
            panel.appendChild(button);
        });
        actions.appendChild(panel);
    }

    function paperExportErrorMessage(response, payload, fallback) {
        const id = rememberPaperExportPreflight(response, payload);
        const message = payload && payload.message || fallback;
        return id ? `${message}（预检：${id}，可在卷面上方回读）` : message;
    }

    function renderPaperAnswerPrint(output, title) {
        const { cart, meta, questionsMap } = window.PaperStore;
        const sections = getNumberedPaperSections(cart, meta, item => questionsMap[item.id]);
        if (!sections.length) return false;
        output.innerHTML = `<header><h1>${escapeHtml(title)}</h1><p>答案与解析</p></header>`;
        for (const { type, items } of sections) {
            const section = document.createElement('section');
            section.innerHTML = `<h2>${escapeHtml(getQuestionTypeCn(type))}</h2>`;
            output.append(section);
            for (const { id, questionNumber } of items) {
                const entry = document.createElement('div');
                entry.dataset.paperAnswerNumber = String(questionNumber);
                entry.innerHTML = `<h3>第 ${questionNumber} 题</h3><div class="paper-print-answer-content"></div>`;
                section.append(entry);
                const content = entry.lastElementChild;
                window.renderReadOnlyQuestionAnswer(content, questionsMap[id]);
                renderPaperSubquestionNumbers(content);
                if (!content.textContent.trim() && !content.querySelector('img')) {
                    content.textContent = '暂无答案与解析。';
                }
            }
        }
        return true;
    }

    function collectPaperPrintPages(sheet, output, notify) {
        const pages = Array.from(sheet.querySelectorAll('.paper-preview-page > .a4-paper-sheet'));
        if (!pages.length) return false;
        const expanded = pages.findIndex(page => page.dataset.paperPageExpanded === 'true');
        if (expanded !== -1) {
            notify(`第 ${expanded + 1} 页有超出 A4 高度的题目。可用「PDF 预览」重新分页。`);
            return false;
        }
        const widePage = pages.findIndex(page => Array.from(
            page.querySelectorAll('.paper-stem-paragraph, .katex-display, .choices-math-scroll, .overflow-x-auto')
        ).some(block => block.clientWidth > 0 && block.scrollWidth > block.clientWidth + 1));
        if (widePage !== -1) {
            notify(`第 ${widePage + 1} 页有内容超出正文宽度，请先调整公式或表格宽度。`);
            return false;
        }
        pages.forEach(page => {
            const wrapper = document.createElement('div');
            wrapper.className = 'paper-print-page';
            wrapper.appendChild(page.cloneNode(true));
            output.appendChild(wrapper);
        });
        return true;
    }

    window.printPaperLayout = async function (mode = 'paper') {
        const store = window.PaperStore;
        if (!store.cart.length || store.activeWorkspace !== 'paper') return;
        const printingAnswers = mode === 'answers';
        const action = 'print';
        const label = printingAnswers ? '打印答案' : '准备卷面 PDF';
        if (!beginPaperAction(action, label)) return;
        const cartSignature = getPaperCartSignature();
        const notify = (message, level = 'warning') => window.showToast?.(message, level);
        const output = document.createElement('main');
        output.id = 'paperPrintOutput';
        output.hidden = true;
        const pageStyle = document.createElement('style');
        let originalTitle;
        let printRequested = false;
        const cleanup = () => {
            window.removeEventListener('afterprint', cleanup);
            if (originalTitle !== undefined) {
                document.documentElement.classList.remove('printing-paper');
                document.title = originalTitle;
            }
            output.remove();
            pageStyle.remove();
            finishPaperAction(action);
        };
        const waitForLayout = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        try {
            if (!await ensurePaperCartReady(label, cartSignature) || store.activeWorkspace !== 'paper') return;
            const sheet = document.getElementById('a4PaperPreviewSheet');
            if (!sheet) return;
            const title = store.meta.title?.trim() || '试卷';
            if (printingAnswers) {
                output.className = 'paper-answer-print';
                document.body.append(output);
                if (!renderPaperAnswerPrint(output, title)) return;
                await waitForLayout();
            }
            const images = Array.from((printingAnswers ? output : sheet).querySelectorAll('img'));
            images.forEach(image => { image.loading = 'eager'; });
            await Promise.all(images.map(image => image.decode().catch(() => {})));
            await document.fonts?.ready;
            if (!printingAnswers && sheet.isConnected && store.activeWorkspace === 'paper') {
                window.scheduleActiveA4Repagination?.();
                await waitForLayout();
            }
            if (store.activeWorkspace !== 'paper' || !isPaperCartSnapshotCurrent(cartSignature, label) || !sheet.isConnected) return;
            const brokenImage = images.find(image => !image.naturalWidth);
            if (brokenImage) {
                const number = brokenImage.closest('[data-paper-answer-number]')?.dataset.paperAnswerNumber;
                notify(number ? `第 ${number} 题的解析配图无法加载，请核对后再打印。`
                    : '卷面有配图无法加载，请核对配图后再打印。', 'error');
                return;
            }
            const currentTitle = store.meta.title?.trim() || '试卷';
            if (printingAnswers) {
                if (currentTitle !== title) {
                    notify('试卷标题已变化，请重新打印答案。');
                    return;
                }
                const pageHeight = A4_PAGE.height - 2 * A4_PAGE.margin - 1;
                const oversized = Array.from(output.querySelectorAll('.paper-print-answer-content')).find(content =>
                    content.scrollWidth > content.clientWidth + 1
                    || Array.from(content.querySelectorAll('.katex-display, tr')).some(block => block.offsetHeight > pageHeight));
                if (oversized) {
                    const number = oversized.parentElement.dataset.paperAnswerNumber;
                    notify(`第 ${number} 题的解析有公式或表格超出 A4 正文范围，请调整后再打印。`);
                    return;
                }
            } else if (!collectPaperPrintPages(sheet, output, notify)) return;

            pageStyle.media = 'print';
            // WebKit and print drivers can ignore the margins of a named page.
            pageStyle.textContent = `@page { size: A4; margin: ${printingAnswers ? '1in' : '0'}; }`;
            originalTitle = document.title;
            window.addEventListener('afterprint', cleanup, { once: true });
            if (!output.isConnected) document.body.appendChild(output);
            document.head.appendChild(pageStyle);
            document.documentElement.classList.add('printing-paper');
            document.title = printingAnswers ? `${title} - 答案与解析` : currentTitle;
            window.print();
            printRequested = true;
        } catch (error) {
            notify(`${printingAnswers ? '答案' : '卷面 PDF'}准备失败，请重试。`, 'error');
        } finally {
            if (!printRequested) cleanup();
        }
    };

    // Export PDF, Word, TeX, and Save Handlers
    window.exportPaperPdf = async function (target = 'paper') {
        const cart = window.PaperStore.cart;
        if (cart.length === 0) {
            if (window.showToast) window.showToast('卷面为空，无法导出 PDF', 'warning');
            return;
        }

        const targetName = (target === 'sheet') ? '答题卡' : '试卷';
        const iconEmoji = (target === 'sheet') ? '📝' : '📄';
        const actionKey = `pdf:${target}`;
        if (!beginPaperAction(actionKey, `导出${targetName} PDF`)) return;
        const expectedCartSignature = getPaperCartSignature();

        // Pre-open single tab synchronously during click event -> 100% bypasses popup blockers!
        const tab = window.open('', '_blank');
        setPdfTabLoadingState(tab, `${iconEmoji} ${targetName} PDF 编译中`, iconEmoji, `正在为您在线静默编译 ${targetName} 高清 PDF...`);

        try {
            if (!await ensurePaperCartReady(`导出${targetName} PDF`, expectedCartSignature)) {
                if (tab && !tab.closed) {
                    setPdfTabErrorState(tab, `${targetName} PDF 暂不可导出`, null, '已选题目尚未完整加载，请返回工作台重新加载。');
                }
                return;
            }
            if (window.showToast) {
                window.showToast(`正在静默编译 ${targetName} PDF...`, 'info');
            }

            const cartQuestions = buildCartQuestionsPayload();

            const payload = {
                title: window.PaperStore.meta.title,
                subtitle: window.PaperStore.meta.subtitle,
                paper_type: window.PaperStore.meta.paper_type,
                section_order: normalizeSectionOrder(window.PaperStore.meta.section_order),
                show_notice: window.PaperStore.meta.show_notice !== false,
                show_secret: window.PaperStore.meta.show_secret !== false,
                target: target,
                questions: cartQuestions
            };

            const res = await fetch('/api/paper/export/pdf', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            if (res.ok && res.headers.get('content-type')?.includes('application/pdf')) {
                document.getElementById('paperCompileErrorPanel')?.remove();
                rememberPaperExportPreflight(res);
                const blob = await res.blob();
                const url = URL.createObjectURL(blob);
                if (tab && !tab.closed) {
                    tab.location.href = url;
                }
                if (window.showToast) window.showToast(`${targetName} PDF 编译成功！已在新窗口打开`, 'success');
            } else {
                let errLog = `${targetName} PDF 编译失败`;
                let errData = {};
                try {
                    errData = await res.json();
                    errLog = paperExportErrorMessage(res, errData, errLog);
                } catch (e) {}
                if (tab && !tab.closed) {
                    setPdfTabErrorState(tab, `${targetName} PDF 编译失败`, errData.diagnostic, errLog);
                } else {
                    showPaperExportDiagnostic(errData.diagnostic, errLog);
                }
                if (window.showToast) window.showToast(errLog, 'error');
            }
        } catch (e) {
            if (tab && !tab.closed) tab.close();
            if (window.showToast) window.showToast('PDF 请求编译异常', 'error');
        } finally {
            finishPaperAction(actionKey);
        }
    };

    function setPdfTabLoadingState(tab, title, iconEmoji, text) {
        if (!tab) return;
        try {
            const safeTitle = escapeHtml(title);
            const safeIcon = escapeHtml(iconEmoji);
            const safeText = escapeHtml(text);
            tab.document.write(`
                <!DOCTYPE html>
                <html>
                <head>
                    <meta charset="utf-8">
                    <title>${safeTitle}</title>
                    <style>
                        body {
                            margin: 0;
                            padding: 0;
                            background-color: #0f172a;
                            color: #f8fafc;
                            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
                            display: flex;
                            min-height: 100vh;
                            align-items: center;
                            justify-content: center;
                        }
                        .card {
                            background: #1e293b;
                            border: 1px solid #334155;
                            border-radius: 16px;
                            padding: 32px 40px;
                            text-align: center;
                            box-shadow: 0 20px 25px -5px rgba(0,0,0,0.5);
                            max-width: 360px;
                        }
                        .icon-box {
                            width: 56px;
                            height: 56px;
                            border-radius: 14px;
                            background: rgba(99, 102, 241, 0.15);
                            display: flex;
                            align-items: center;
                            justify-content: center;
                            font-size: 28px;
                            margin: 0 auto 16px auto;
                        }
                        h2 { margin: 0 0 8px 0; font-size: 18px; font-weight: 700; color: #ffffff; }
                        p { margin: 0 0 20px 0; font-size: 13px; color: #94a3b8; line-height: 1.5; }
                        .status {
                            display: inline-flex;
                            align-items: center;
                            justify-content: center;
                            gap: 8px;
                            color: #818cf8;
                            font-size: 13px;
                            font-weight: 600;
                        }
                        @keyframes spin { 100% { transform: rotate(360deg); } }
                        .spinner {
                            width: 14px;
                            height: 14px;
                            border: 2px solid rgba(99, 102, 241, 0.3);
                            border-top-color: #818cf8;
                            border-radius: 50%;
                            animation: spin 0.8s linear infinite;
                        }
                    </style>
                </head>
                <body>
                    <div class="card">
                        <div class="icon-box">${safeIcon}</div>
                        <h2>${safeTitle}</h2>
                        <p>${safeText}</p>
                        <div class="status">
                            <div class="spinner"></div>
                            <span>LaTeX 引擎静默编译中...</span>
                        </div>
                    </div>
                </body>
                </html>
            `);
            tab.document.close();
        } catch(e) {}
    }

    function paperDiagnosticEvidenceHtml(report) {
        const excerptLabel = report.excerpt_location_confidence === 'compiler_context'
            ? '编译器读到的未闭合片段（题范围定位）'
            : report.source_candidate_count > 1 ? '题内候选片段（请逐处核对）'
            : report.source_match_line ? '题内候选片段' : '请核对这一处';
        const excerpt = report.error_excerpt
            ? `<section class="section"><h2>${excerptLabel}</h2><pre class="overflow-auto whitespace-pre-wrap break-all">${escapeHtml(report.error_excerpt)}</pre><p>请在对应题目的编辑框中核对；此片段来自导出副本，题库原文尚未修改。</p></section>` : '';
        const local = report.ai_used && (report.local_summary || report.local_cause || report.local_fixes)
            ? `<section class="section"><h2>编译日志确认的信息</h2><p>${escapeHtml(report.local_summary || '')}</p><p>${escapeHtml(report.local_cause || '')}</p><ol>${(report.local_fixes || []).map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ol></section>` : '';
        const note = report.ai_note ? `<p>${escapeHtml(report.ai_note)}</p>` : '';
        return excerpt + local + note;
    }

    function showPaperExportDiagnostic(report, message) {
        const actions = document.querySelector('#a4PaperPreviewSheet .paper-preview-actions');
        if (!actions || !report) return;
        let panel = document.getElementById('paperCompileErrorPanel');
        if (!panel) {
            panel = document.createElement('section');
            panel.id = 'paperCompileErrorPanel';
            panel.style.gridColumn = '1 / -1';
            panel.style.width = '100%';
            panel.className = 'mt-3 rounded-xl border border-rose-200 bg-white p-4 text-sm text-slate-700 dark:bg-slate-900 dark:text-slate-200';
            panel.setAttribute('role', 'alert');
            actions.appendChild(panel);
        }
        panel.innerHTML = `<h3 class="font-semibold">${escapeHtml(message || report.summary)}</h3><p>${escapeHtml(report.location || '位置待核对')}</p>${paperDiagnosticEvidenceHtml(report)}<ol>${(report.fixes || []).map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ol><details><summary>查看局部源码和编译信息</summary><pre class="overflow-auto whitespace-pre-wrap break-all">${escapeHtml(report.source_context || '')}\n${escapeHtml(report.technical_error || '')}</pre></details>`;
    }

    function setPdfTabErrorState(tab, title, diagnostic, fallbackMessage) {
        if (!tab) return;
        const report = diagnostic || {};
        const fixes = Array.isArray(report.fixes) && report.fixes.length
            ? report.fixes
            : ['返回题目编辑页，核对报错位置附近的公式或排版命令。'];
        const fixesHtml = fixes.map(item => `<li>${escapeHtml(item)}</li>`).join('');
        const sourceHtml = report.source_context
            ? `<details><summary>查看出错位置附近的 LaTeX 源码</summary><pre>${escapeHtml(report.source_context)}</pre></details>`
            : '';
        const technicalHtml = report.technical_error
            ? `<details><summary>查看编译器技术信息</summary><pre>${escapeHtml(report.technical_error)}</pre></details>`
            : '';
        try {
            tab.document.open();
            tab.document.write(`
                <!DOCTYPE html>
                <html lang="zh-CN">
                <head>
                    <meta charset="utf-8">
                    <title>${escapeHtml(title)}</title>
                    <style>
                        * { box-sizing: border-box; }
                        body { margin: 0; padding: 36px 20px; background: #f8fafc; color: #1e293b; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif; }
                        .card { max-width: 760px; margin: 0 auto; background: white; border: 1px solid #e2e8f0; border-radius: 18px; padding: 28px; box-shadow: 0 18px 45px rgba(15,23,42,.08); }
                        .head { display: flex; gap: 14px; align-items: flex-start; }
                        .icon { width: 46px; height: 46px; flex: 0 0 46px; border-radius: 13px; background: #fff1f2; color: #e11d48; display: grid; place-items: center; font-size: 23px; }
                        h1 { margin: 0 0 6px; font-size: 20px; }
                        .badge { display: inline-block; margin-top: 4px; padding: 3px 8px; border-radius: 999px; background: ${report.ai_used ? '#eef2ff' : '#f1f5f9'}; color: ${report.ai_used ? '#4f46e5' : '#64748b'}; font-size: 12px; }
                        .section { margin-top: 22px; padding-top: 18px; border-top: 1px solid #e2e8f0; }
                        h2 { margin: 0 0 8px; font-size: 14px; color: #475569; }
                        p, li { font-size: 14px; line-height: 1.75; }
                        p { margin: 0; }
                        ol { margin: 6px 0 0; padding-left: 22px; }
                        code { background: #f1f5f9; border-radius: 5px; padding: 2px 5px; }
                        details { margin-top: 14px; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 12px; }
                        summary { cursor: pointer; color: #475569; font-size: 13px; font-weight: 600; }
                        pre { margin: 10px 0 0; padding: 12px; border-radius: 8px; overflow: auto; background: #0f172a; color: #e2e8f0; font-size: 12px; line-height: 1.55; white-space: pre-wrap; }
                        button { margin-top: 22px; border: 0; border-radius: 9px; padding: 10px 16px; background: #334155; color: white; cursor: pointer; }
                    </style>
                </head>
                <body>
                    <main class="card">
                        <div class="head">
                            <div class="icon">!</div>
                            <div>
                                <h1>${escapeHtml(report.summary || fallbackMessage || title)}</h1>
                                <p>${escapeHtml(report.location || '试卷公式或模板附近')}</p>
                                <span class="badge">${report.ai_used ? 'AI 补充建议，请核对' : '本地诊断结果'}</span>
                            </div>
                        </div>
                        <section class="section"><h2>为什么会这样</h2><p>${escapeHtml(report.cause || fallbackMessage || 'LaTeX 编译没有完成。')}</p></section>
                        <section class="section"><h2>建议如何修复</h2><ol>${fixesHtml}</ol></section>
                        ${paperDiagnosticEvidenceHtml(report)}
                        ${sourceHtml}
                        ${technicalHtml}
                        <button onclick="window.close()">关闭此页并返回修改</button>
                    </main>
                </body>
                </html>
            `);
            tab.document.close();
        } catch (e) {}
    }

    function setPandocModalVisible(visible) {
        const modal = document.getElementById('pandocInstallModal');
        if (!modal) return;
        const surface = modal.querySelector('[data-modal-surface]');
        if (visible) {
            modal.classList.remove('hidden');
            modal.classList.add('flex');
            requestAnimationFrame(() => {
                modal.classList.remove('opacity-0');
                if (surface) surface.classList.remove('scale-95');
            });
            modal.setAttribute('aria-hidden', 'false');
        } else {
            modal.classList.add('opacity-0');
            if (surface) surface.classList.add('scale-95');
            modal.setAttribute('aria-hidden', 'true');
            setTimeout(() => {
                modal.classList.add('hidden');
                modal.classList.remove('flex');
            }, 200);
        }
    }

    function resetPandocInstallModal() {
        const progress = document.getElementById('pandocInstallProgress');
        const error = document.getElementById('pandocInstallError');
        const install = document.getElementById('pandocInstallBtn');
        const compatibility = document.getElementById('pandocCompatibilityBtn');
        const cancel = document.getElementById('pandocCancelBtn');
        if (progress) progress.classList.add('hidden');
        if (error) {
            error.classList.add('hidden');
            error.textContent = '';
        }
        if (install) {
            install.disabled = false;
            install.innerHTML = '<i class="fa-solid fa-download mr-1.5" aria-hidden="true"></i>安装并继续导出';
        }
        if (compatibility) compatibility.disabled = false;
        if (cancel) cancel.disabled = false;
    }

    function updatePandocInstallProgress(state) {
        const progress = document.getElementById('pandocInstallProgress');
        const text = document.getElementById('pandocInstallProgressText');
        const value = document.getElementById('pandocInstallProgressValue');
        const bar = document.getElementById('pandocInstallProgressBar');
        const install = document.getElementById('pandocInstallBtn');
        const compatibility = document.getElementById('pandocCompatibilityBtn');
        const cancel = document.getElementById('pandocCancelBtn');
        const percent = Math.max(0, Math.min(100, parseInt(state.progress || '0', 10)));
        if (progress) progress.classList.remove('hidden');
        if (text) text.textContent = state.message || '正在准备 Word 可编辑公式组件…';
        if (value) value.textContent = `${percent}%`;
        if (bar) bar.style.width = `${percent}%`;
        if (install) {
            install.disabled = true;
            install.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1.5" aria-hidden="true"></i>正在安装…';
        }
        if (compatibility) compatibility.disabled = true;
        if (cancel) cancel.disabled = true;
    }

    function showPandocInstallError(message, reconnect = false) {
        const error = document.getElementById('pandocInstallError');
        const install = document.getElementById('pandocInstallBtn');
        const compatibility = document.getElementById('pandocCompatibilityBtn');
        const cancel = document.getElementById('pandocCancelBtn');
        if (error) {
            error.textContent = message || 'Word 可编辑公式组件安装失败，可重试或选择本次兼容导出。';
            error.classList.remove('hidden');
        }
        if (install) {
            install.disabled = false;
            install.innerHTML = '<i class="fa-solid fa-rotate-right mr-1.5" aria-hidden="true"></i>'
                + (reconnect ? '重新连接原任务' : '重新安装');
        }
        if (compatibility) compatibility.disabled = false;
        if (cancel) cancel.disabled = false;
    }
