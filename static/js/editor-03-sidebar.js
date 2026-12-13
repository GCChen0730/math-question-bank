        // ==========================================
        //       SIDEBAR PAGINATION SYSTEM HELPERS
        // ==========================================
        function renderSidebarPagination(totalItems, currentPage, tabType) {
            const container = document.getElementById('sidebarPagination');
            if (!container) return;
            const summary = document.getElementById('questionResultSummary');
            if (summary) {
                summary.textContent = `共 ${totalItems} 道题`;
            }
            
            if (totalItems === 0) {
                container.innerHTML = '';
                container.style.display = 'none';
                return;
            }
            container.style.display = 'flex';
            
            const totalPages = Math.ceil(totalItems / PAGE_LIMIT) || 1;
            
            if (totalPages <= 1) {
                container.innerHTML = '';
                container.style.display = 'none';
                return;
            }
            const pageDigits = Math.max(3, String(totalPages).length);
            container.innerHTML = `
                <div class="sidebar-pagination-controls flex items-center justify-between" style="--pagination-digits-width: ${pageDigits}ch">
                    <button class="pagination-btn pagination-btn-nav" ${currentPage === 1 ? 'disabled' : ''} onclick="goToSidebarPage(${currentPage - 1}, '${tabType}')">上一页</button>
                    <label class="pagination-page-label">第 <input type="number" aria-label="跳转页码" min="1" max="${totalPages}" value="${currentPage}" class="pagination-jump-input" onkeydown="if(event.key==='Enter') jumpToSidebarPage(this.value, ${totalPages}, '${tabType}')"> / ${totalPages} 页</label>
                    <button class="pagination-btn pagination-btn-nav" ${currentPage === totalPages ? 'disabled' : ''} onclick="goToSidebarPage(${currentPage + 1}, '${tabType}')">下一页</button>
                </div>`;
        }

        function goToSidebarPage(page, tabType) {
            if (tabType === 'bank') {
                currentBankPage = page;
                loadQuestions();
            } else {
                currentDraftPage = page;
                loadDrafts();
            }
            // Scroll questionsList back to top gently
            const qListContainer = document.getElementById('questionsList');
            if (qListContainer) {
                qListContainer.scrollTo({ top: 0, behavior: 'smooth' });
            }
        }
        
        function jumpToSidebarPage(value, maxPage, tabType) {
            let page = parseInt(value, 10);
            if (isNaN(page)) return;
            if (page < 1) page = 1;
            if (page > maxPage) page = maxPage;
            goToSidebarPage(page, tabType);
        }

        // Expose to global scope for inline onclick handlers
        window.renderSidebarPagination = renderSidebarPagination;
        window.goToSidebarPage = goToSidebarPage;
        window.jumpToSidebarPage = jumpToSidebarPage;

        // Format ISO Date string to Chinese local datetime: xxxx年xx月xx日xx时xx分
        function escapeEditorMetaText(value) {
            return window.MathBankSafe.escapeText(value);
        }

        function renderEditorPaperMeta() {
            const badges = document.getElementById('paperBadges');
            const sourceEl = document.getElementById('paperFooterSource');
            const editQType = document.getElementById('editQType');
            const editDifficulty = document.getElementById('editDifficulty');
            const editSource = document.getElementById('editSource');
            const editTags = document.getElementById('editTags');

            if (!badges || !sourceEl || !editQType || !editDifficulty || !editSource) {
                return;
            }

            const seqBadge = EditorState.seqNum != null
                ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-slate-100 text-slate-700">编号：#${escapeEditorMetaText(EditorState.seqNum)}</span>`
                : '<span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-slate-200 text-slate-500">编号：新题目</span>';

            const createdAtBadge = EditorState.createdAt
                ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 inline-flex items-center"><i class="fa-regular fa-clock mr-1"></i>${escapeEditorMetaText(String(EditorState.createdAt).slice(0, 10))}</span>`
                : '';

            let paperTagsHtml = '';
            const tagsVal = editTags ? editTags.value.trim() : '';
            if (tagsVal) {
                const tagList = tagsVal.split(/[,，]+/).map(tag => tag.trim()).filter(tag => tag.length > 0);
                tagList.forEach(tag => {
                    paperTagsHtml += `<span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-amber-50 text-amber-600 border border-amber-300/60 flex items-center space-x-0.5"><i class="fa-solid fa-tag text-[8px] text-amber-500 mr-1"></i>${escapeEditorMetaText(tag)}</span>`;
                });
            }

            const diffColor = (typeof getDifficultyColor === 'function')
                ? getDifficultyColor(editDifficulty.value)
                : 'bg-indigo-50 text-indigo-700';

            badges.innerHTML = `
                ${seqBadge}
                <span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-brand-50 text-brand-700">题型：${escapeEditorMetaText(getTypeText(editQType.value))}</span>
                <span class="text-[10px] font-bold px-2 py-0.5 rounded-md ${diffColor}">难度：${escapeEditorMetaText(getDifficultyText(editDifficulty.value))}</span>
                ${createdAtBadge}
                ${paperTagsHtml}
            `;
            renderKnowledgePointBadges(badges, KnowledgePointState.snapshot(), KnowledgePointState.filter('bank'));
            sourceEl.textContent = `来源: ${editSource.value || '本地教研录入'}`;
        }
        window.renderEditorPaperMeta = renderEditorPaperMeta;

        const choicesGridSizes = new WeakMap();
        const choicesGridObserved = new Set();
        const choicesGridPending = new Set();
        const choicesGridImages = new WeakSet();
        let choicesGridResizeObserver = null;
        let choicesGridFrame = null;

        function getPreferredChoicesColumns(grid) {
            const stored = parseInt(grid.dataset.preferredColumns || '', 10);
            return [1, 2, 4].includes(stored) ? stored : 4;
        }

        function choicesGridOverflows(grid) {
            return Array.from(grid.children).some(item => {
                const content = item.querySelector('.choices-content') || item;
                const imageMinWidth = grid.closest('.paper-choice-options-row') ? 100 : 140;
                const imageTooSmall = Array.from(content.querySelectorAll('img')).some(img =>
                    Math.min(img.naturalWidth, imageMinWidth) > content.clientWidth + 1
                );
                return imageTooSmall || content.scrollWidth > content.clientWidth + 1;
            });
        }

        function pruneDetachedChoicesGridTargets() {
            for (const grid of choicesGridObserved) {
                if (grid.isConnected) continue;
                if (choicesGridResizeObserver) choicesGridResizeObserver.unobserve(grid);
                choicesGridObserved.delete(grid);
                choicesGridPending.delete(grid);
                choicesGridSizes.delete(grid);
            }
        }

        function adaptChoicesGridsBatch(grids) {
            // Keep this entry synchronous: pagination and scroll anchoring read
            // the final option heights immediately after preview rendering.
            const live = Array.from(new Set(grids)).filter(grid =>
                grid && grid.isConnected && grid.clientWidth > 0
            );
            if (!live.length) return;
            const preferred = live.map(getPreferredChoicesColumns);
            const selected = new Array(live.length).fill(0);
            for (const grid of live) {
                choicesGridPending.delete(grid);
                grid.querySelectorAll('.choices-math-scroll').forEach(math => math.classList.remove('choices-math-scroll'));
                grid.dataset.choicesMeasuring = 'true';
            }
            // Write every pending grid before reading any candidate. The
            // browser resolves at most one layout per candidate for this batch.
            for (const columns of [4, 2, 1]) {
                const pending = [];
                for (let index = 0; index < live.length; index++) {
                    if (selected[index] || columns > preferred[index]) continue;
                    live[index].style.setProperty('--choices-columns', String(columns));
                    pending.push(index);
                }
                if (!pending.length) continue;
                void live[pending[0]].offsetWidth;
                for (const index of pending) {
                    if (!choicesGridOverflows(live[index]) || columns === 1) selected[index] = columns;
                }
            }
            for (let index = 0; index < live.length; index++) {
                const grid = live[index];
                grid.style.setProperty('--choices-columns', String(selected[index]));
                grid.dataset.choiceColumns = String(selected[index]);
                delete grid.dataset.choicesMeasuring;
            }
            // Only indivisible inline formulas need horizontal scrolling. Use
            // layout pixels throughout, including inside the scaled A4 preview.
            const scrollingMath = [];
            for (const grid of live) {
                grid.querySelectorAll('.choices-content .katex').forEach(math => {
                    const content = math.closest('.choices-content');
                    if (!math.closest('.katex-display') && math.offsetWidth > content.clientWidth + 1) scrollingMath.push(math);
                });
            }
            for (const math of scrollingMath) math.classList.add('choices-math-scroll');
            // Capture the final border-box after all writes, so our own height
            // changes do not trigger a ResizeObserver measurement loop.
            for (const grid of live) {
                choicesGridSizes.set(grid, { width: grid.offsetWidth, height: grid.offsetHeight });
            }
        }

        function flushChoicesGridPending() {
            choicesGridFrame = null;
            const grids = Array.from(choicesGridPending);
            choicesGridPending.clear();
            pruneDetachedChoicesGridTargets();
            adaptChoicesGridsBatch(grids);
        }

        function scheduleChoicesGridLayout(grid) {
            if (!grid.isConnected) return;
            choicesGridPending.add(grid);
            if (choicesGridFrame !== null) return;
            if (typeof window.requestAnimationFrame === 'function') {
                choicesGridFrame = window.requestAnimationFrame(flushChoicesGridPending);
            } else {
                flushChoicesGridPending();
            }
        }

        function ensureChoicesGridResizeObserver() {
            if (choicesGridResizeObserver || typeof ResizeObserver === 'undefined') return;
            choicesGridResizeObserver = new ResizeObserver(entries => {
                pruneDetachedChoicesGridTargets();
                for (const entry of entries) {
                    const grid = entry.target;
                    if (!grid.isConnected) continue;
                    const previous = choicesGridSizes.get(grid);
                    const boxes = entry.borderBoxSize;
                    const box = Array.isArray(boxes) ? boxes[0] : boxes;
                    const width = box ? Math.round(box.inlineSize) : grid.offsetWidth;
                    const height = box ? Math.round(box.blockSize) : grid.offsetHeight;
                    if (previous && previous.width === width && previous.height === height) continue;
                    scheduleChoicesGridLayout(grid);
                }
            });
        }

        function adaptChoicesGridLayout(root) {
            if (!root) return;
            const grids = [];
            if (root.matches && root.matches('.choices-grid')) grids.push(root);
            if (root.querySelectorAll) grids.push(...root.querySelectorAll('.choices-grid'));
            ensureChoicesGridResizeObserver();
            pruneDetachedChoicesGridTargets();
            adaptChoicesGridsBatch(grids);
            for (const grid of grids) {
                if (!grid.isConnected) continue;
                grid.querySelectorAll('img').forEach(img => {
                    if (!img.complete && !choicesGridImages.has(img)) {
                        choicesGridImages.add(img);
                        const update = () => scheduleChoicesGridLayout(grid);
                        img.addEventListener('load', update);
                        img.addEventListener('error', update);
                    }
                });
                if (choicesGridResizeObserver && !choicesGridObserved.has(grid)) {
                    choicesGridObserved.add(grid);
                    choicesGridResizeObserver.observe(grid);
                }
            }
        }
        window.adaptChoicesGridLayout = adaptChoicesGridLayout;

        function setupRealtimePreviews() {
            const editContent = document.getElementById('editContent');
            const editAnswer = document.getElementById('editAnswerMarkdown');

            const updateContentPreview = () => {
                const text = editContent.value;
                const previewContainer = document.getElementById('contentPreview');
                const paperContainer = document.getElementById('paperContent');
                
                // Rebuild after every edit, including undo and pasted Markdown.
                if (typeof window.syncEditorImageReferences === 'function') {
                    window.syncEditorImageReferences();
                    renderIllustrationBadges();
                } else if (uploadedImages.length > 0) {
                    uploadedImages = uploadedImages.filter(path => text.includes(path));
                    renderIllustrationBadges();
                }
                
                if (!text.trim()) {
                    previewContainer.innerHTML = '<p class="text-slate-400 italic">在左侧框中输入，此处将实时展示最终排版效果...</p>';
                    paperContainer.innerHTML = '<p class="text-slate-400 italic text-center py-10">输入题干内容后，此处将展示实时试卷排版效果。</p>';
                    return;
                }
                
                const referenceContext = window.QuestionReferenceState.context('content', text);
                const preparedHtml = renderQuestionPreviewContent(previewContainer, text, {
                    imageLayouts: FigureLayoutState.imageLayouts, referenceContext
                });
                renderQuestionPreviewContent(paperContainer, text, {
                    preparedHtml, imageLayouts: FigureLayoutState.imageLayouts, referenceContext
                });
                if (typeof window.applyEditorFigureLayoutPreview === 'function') {
                    window.applyEditorFigureLayoutPreview(previewContainer, text);
                    window.applyEditorFigureLayoutPreview(paperContainer, text);
                }
            };

            const updateAnswerPreview = () => {
                // Automatically synchronize answer image badges on manual or programmatic text changes
                if (typeof syncAnswerImagesFromMarkdown === 'function') {
                    syncAnswerImagesFromMarkdown();
                }
                const text = editAnswer.value;
                const previewContainer = document.getElementById('answerPreview');
                const paperContainer = document.getElementById('paperAnalysisContent');
                
                if (!text.trim()) {
                    previewContainer.innerHTML = '<p class="text-slate-400 italic">在左侧输入解析内容，此处将实时展示极其精美的 LaTeX 排版...</p>';
                    paperContainer.innerHTML = '<p class="text-slate-400 italic">暂无解析内容。</p>';
                    return;
                }
                
                let html = parseMarkdownWithMath(text, {}, window.QuestionReferenceState.context('answer_markdown', text));
                previewContainer.innerHTML = html;
                paperContainer.innerHTML = html;
                
                try {
                    renderMathInElement(previewContainer, {
                        delimiters: [
                            {left: '$$', right: '$$', display: true},
                            {left: '$', right: '$', display: false},
                            {left: '\\(', right: '\\)', display: false},
                            {left: '\\[', right: '\\]', display: true}
                        ],
                        throwOnError: false
                    });
                    renderMathInElement(paperContainer, {
                        delimiters: [
                            {left: '$$', right: '$$', display: true},
                            {left: '$', right: '$', display: false},
                            {left: '\\(', right: '\\)', display: false},
                            {left: '\\[', right: '\\]', display: true}
                        ],
                        throwOnError: false
                    });
                } catch(e) {
                    console.error(e);
                }
                adaptChoicesGridLayout(previewContainer);
                adaptChoicesGridLayout(paperContainer);
            };
            
            // Attach inputs
            editContent.addEventListener('input', debounce(updateContentPreview, 250));
            editAnswer.addEventListener('input', debounce(updateAnswerPreview, 250));
            
            const editReview = document.getElementById('editReview');
            const updateReviewPreview = () => {
                const text = editReview.value;
                const wrapper = document.getElementById('paperReviewWrapper');
                const content = document.getElementById('paperReviewContent');
                
                if (!text.trim()) {
                    if (wrapper) wrapper.classList.add('hidden');
                    if (content) content.innerHTML = '';
                    return;
                }
                
                if (wrapper) wrapper.classList.remove('hidden');
                let html = parseMarkdownWithMath(text, {}, window.QuestionReferenceState.context('review', text));
                if (content) content.innerHTML = html;
                
                try {
                    if (content) {
                        renderMathInElement(content, {
                            delimiters: [
                                {left: '$$', right: '$$', display: true},
                                {left: '$', right: '$', display: false},
                                {left: '\\(', right: '\\)', display: false},
                                {left: '\\[', right: '\\]', display: true}
                            ],
                            throwOnError: false
                        });
                    }
                } catch(e) {
                    console.error('KaTeX review rendering error: ', e);
                }
                if (content) adaptChoicesGridLayout(content);
            };
            editReview.addEventListener('input', debounce(updateReviewPreview, 250));
            
            // Expose update preview functions to global scope to allow synchronous direct updates when loading questions/drafts
            window.updateContentPreview = updateContentPreview;
            window.updateAnswerPreview = updateAnswerPreview;
            window.updateReviewPreview = updateReviewPreview;
            
            // Keep all editor metadata preview updates on one rendering path.
            const editQType = document.getElementById('editQType');
            const editDifficulty = document.getElementById('editDifficulty');
            const editSource = document.getElementById('editSource');
            const editTags = document.getElementById('editTags');

            editQType.addEventListener('change', renderEditorPaperMeta);
            editDifficulty.addEventListener('change', renderEditorPaperMeta);
            editSource.addEventListener('input', renderEditorPaperMeta);
            if (editTags) editTags.addEventListener('input', renderEditorPaperMeta);
            
            // Initial render of meta badges
            renderEditorPaperMeta();
        }

        function cleanChoiceStemParentheses(text) {
            if (!text) return "";
            text = text.trim();
            text = text.replace(/(?:<br\s*\/?>\s*)+$/i, '').trim();
            const pattern = /(?:[\s\xa0\u3000]*[\(（]\s*\$?\s*(?:\\quad|\\qquad|\\hspace\{.*?\}|[\s\xa0\u3000_])*?\s*\$?\s*[\)）]\s*\$?[\s\xa0\u3000]*)+$/;
            let cleaned = text.replace(pattern, '').replace(/\\paren\b/g, '').trim();
            cleaned = cleaned.replace(/(?:<br\s*\/?>\s*)+$/i, '').trim();

            cleaned = normalizePreviewDollarSigns(cleaned);
            const outsideMath = replaceDelimitedMathForPreview(cleaned, () => '');
            const sanitizedDollars = outsideMath.replace(previewLiteralPattern(), '').replace(/\\\$/g, '');
            const dollarCount = (sanitizedDollars.match(/\$/g) || []).length;
            if (dollarCount % 2 !== 0) {
                cleaned += '$';
            }

            return cleaned;
        }
        window.cleanChoiceStemParentheses = cleanChoiceStemParentheses;

        function transformFillinMacro(clean) {
            if (!clean) return "";
            const saved = [];
            const prefix = previewGuardPrefix(clean, 'F');
            const save = (original, kind = 'literal') => {
                const marker = prefix + saved.length + '\uE003';
                saved.push({marker, original, kind});
                return marker;
            };
            function optionMath(value) {
                if (value === undefined) return {value, safe: true};
                let option = value;
                if (option.includes(prefix)) {
                    const item = saved.find(entry => entry.marker === option.trim());
                    if (!item || item.kind !== 'math') return {value, safe: false};
                    option = item.original;
                }
                let complete = false;
                const normalized = replaceDelimitedMathForPreview(option, (whole, inner) => {
                    if (whole !== option.trim()) return whole;
                    complete = true;
                    return inner;
                });
                if (!complete) {
                    for (let index = 0; index < option.length; index++) {
                        if ((option[index] === '$' || option.startsWith('\\(', index) || option.startsWith('\\[', index))
                                && !isLatexTokenEscaped(option, index)) return {value, safe: false};
                    }
                }
                return {value: normalized, safe: true};
            }
            function replaceMacros(source, insideMath) {
                return source.replace(/\\fillin(?:\[([^\]]*?)\])?(?:\[([^\]]*?)\])?/g, function(match, p1, p2, offset) {
                    if (isLatexTokenEscaped(source, offset)) return match;
                    const first = optionMath(p1), second = optionMath(p2);
                    if (!first.safe || !second.safe) return match;
                    function isLengthStr(str) {
                        return /^\s*\d+(?:\.\d+)?\s*(?:cm|mm|in|pt|pc|em|ex)\s*$/i.test(str || '');
                    }

                    let innerTex = '\\underline{\\hspace{1.5cm}}';
                    if (p1 !== undefined && p2 !== undefined) {
                        const len = isLengthStr(p1) ? p1 : '1.5cm';
                        innerTex = '\\underline{\\hspace{' + len + '}' + second.value + '\\hspace{' + len + '}}';
                    } else if (p1 !== undefined) {
                        if (isLengthStr(p1)) {
                            innerTex = '\\underline{\\hspace{' + p1 + '}}';
                        } else {
                            innerTex = '\\underline{\\quad ' + first.value + ' \\quad}';
                        }
                    }

                    // Complete math keeps its original delimiters. A prose
                    // blank owns separate delimiters, even next to $x$.
                    return insideMath ? innerTex : '\\(' + innerTex + '\\)';
                });
            }
            let source = replacePreviewLiteralSpans(clean, original => save(original));
            source = replaceDelimitedMathForPreview(source, (whole, inner, opening, closing) =>
                save(opening + replaceMacros(inner, true) + closing, 'math'));
            source = replaceMacros(source, false);
            saved.slice().reverse().forEach(({marker, original}) => {
                source = source.split(marker).join(original);
            });
            return source;
        }

        function createMathMLSymbol(symbol, attributes = {}) {
            // A fresh MathML leaf for each occurrence: parent builders may
            // add attributes. Keep semantic text alongside the local SVG.
            return {
                type: 'mo', children: [], classes: [],
                attributes: { lspace: '0em', rspace: '0em', stretchy: 'false', ...attributes },
                setAttribute(key, value) { this.attributes[key] = String(value); },
                getAttribute(key) { return this.attributes[key]; },
                toText() { return symbol; },
                toNode() {
                    const node = document.createElementNS('http://www.w3.org/1998/Math/MathML', 'mo');
                    Object.keys(this.attributes).forEach(key => node.setAttribute(key, this.attributes[key]));
                    node.textContent = symbol;
                    return node;
                },
                toMarkup() {
                    const escape = value => String(value).replace(/[&<>"']/g, char => ({
                        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
                    }[char]));
                    const attributes = Object.keys(this.attributes)
                        .map(key => ' ' + key + '="' + escape(this.attributes[key]) + '"').join('');
                    return '<mo' + attributes + '>' + escape(symbol) + '</mo>';
                }
            };
        }

        function registerParallelogramSymbol(renderer) {
            // The bundled KaTeX extension API keeps this symbol in every
            // rendering path, including text, scripts and fractions. Draw a
            // fixed local outline instead of depending on a system font, and
            // leave KaTeX's untrusted-command policy unchanged.
            const { Span, SvgNode, PathNode } = renderer.__domTree;
            renderer.__defineFunction({
                type: 'mathbankParallelogram',
                names: ['\\parallelogram'],
                props: { numArgs: 0, allowedInText: true, allowedInArgument: true },
                handler: ({ parser }) => ({ type: 'mathbankParallelogram', mode: parser.mode }),
                htmlBuilder: (group, options) => {
                    const path = new PathNode('mathbankParallelogram',
                        'M230 0H930L700 600H0Z M266 50L70 550H665L860 50Z');
                    const svg = new SvgNode([path], {
                        width: '0.93em', height: '0.6em', viewBox: '0 0 930 600',
                        preserveAspectRatio: 'xMidYMid meet', 'aria-hidden': 'true'
                    });
                    const span = new Span(['mord', 'mb-parallelogram'], [svg], options, {
                        display: 'inline-block', position: 'relative', width: '0.93em', height: '0.6em'
                    });
                    span.height = 0.6;
                    span.depth = 0;
                    span.width = 0.93;
                    span.maxFontSize = options.sizeMultiplier;
                    return span;
                },
                mathmlBuilder: () => createMathMLSymbol('▱')
            });
            renderer.__defineMacro('▱', '\\parallelogram');
        }
        function registerSchoolMathSymbols(renderer) {
            const { Span, SvgNode, PathNode } = renderer.__domTree;
            // exam-zh-symbols defines these zero-argument upright constants.
            // Register macros in the shared renderer so every preview keeps
            // the original TeX and ordinary variable i/e remain italic.
            ['iu', 'upi'].forEach(name => renderer.__defineMacro('\\' + name, '\\mathrm{i}'));
            ['eu', 'upe'].forEach(name => renderer.__defineMacro('\\' + name, '\\mathrm{e}'));
            renderer.__defineMacro('\\ensuremath', context =>
                context.mode === 'text' ? '\\({#1}\\)' : '{#1}');
            renderer.__defineFunction({
                type: 'mathbankArcAccent', names: ['\\mathbankArcAccent'],
                props: { numArgs: 0, allowedInArgument: true },
                handler: ({ parser }) => ({ type: 'mathbankArcAccent', mode: parser.mode }),
                htmlBuilder: (group, options) => {
                    const path = new PathNode('mathbankArcAccent',
                        'M0 280 Q500 -200 1000 280 L1000 330 Q500 -150 0 330 Z');
                    const svg = new SvgNode([path], {
                        width: '100%', height: '0.33em', viewBox: '0 0 1000 330',
                        preserveAspectRatio: 'none', 'aria-hidden': 'true'
                    });
                    // The relative vlist row produced by overset has the base's
                    // actual width. Keep top/bottom auto for its static baseline;
                    // KaTeX still lays out the base, nested macros and scripts.
                    const span = new Span(['mord', 'mb-arc-accent'], [svg], options, {
                        position: 'absolute', left: '0', width: '100%', height: '0.33em'
                    });
                    span.height = 0.33;
                    span.depth = span.width = 0;
                    span.maxFontSize = options.sizeMultiplier;
                    return span;
                },
                mathmlBuilder: () => createMathMLSymbol('⏜', { stretchy: 'true', accent: 'true' })
            });
            ['wideparen', 'overparen', 'widearc'].forEach(name => {
                renderer.__defineMacro('\\' + name, '\\overset{\\mathbankArcAccent}{#1}');
            });
            renderer.__defineMacro('\\overarc', context => {
                context.consumeSpaces();
                if (context.future().text === '[') {
                    context.popToken();
                    let value = '';
                    while (!['EOF', ']'].includes(context.future().text)) value += context.popToken().text;
                    if (context.future().text !== ']' || value.trim() !== '1') {
                        throw new renderer.ParseError('\\overarc supports the default width only; use \\wideparen{...}');
                    }
                    context.popToken();
                }
                return '\\wideparen';
            });
            renderer.__defineFunction({
                type: 'mathbankPerThousand', names: ['\\perthousand', '\\textperthousand', '\\permil'],
                props: { numArgs: 0, allowedInText: true, allowedInArgument: true },
                handler: ({ parser }) => ({ type: 'mathbankPerThousand', mode: parser.mode }),
                htmlBuilder: (group, options) => {
                    const ring = (x, y) => `M${x} ${y - 110}a110 110 0 1 1 0 220a110 110 0 1 1 0 -220Z`
                        + `M${x} ${y - 70}a70 70 0 1 0 0 140a70 70 0 1 0 0 -140Z`;
                    const path = new PathNode('mathbankPerThousand',
                        ring(140, 140) + ring(530, 555) + ring(810, 555) + 'M570 30H625L245 665H190Z');
                    const svg = new SvgNode([path], {
                        width: '0.95em', height: '0.7em', viewBox: '0 0 950 700',
                        preserveAspectRatio: 'xMidYMid meet', 'aria-hidden': 'true'
                    });
                    const span = new Span(['mord', 'mb-perthousand'], [svg], options, {
                        display: 'inline-block', position: 'relative', width: '0.95em', height: '0.7em'
                    });
                    span.height = 0.7;
                    span.depth = 0;
                    span.width = 0.95;
                    span.maxFontSize = options.sizeMultiplier;
                    return span;
                },
                mathmlBuilder: () => createMathMLSymbol('‰')
            });
            renderer.__defineMacro('‰', '\\perthousand');
            renderer.__defineMacro('\\celsius', '\\ensuremath{{}^\\circ\\mathrm{C}}');
            renderer.__defineMacro('℃', '\\celsius');
            renderer.__defineMacro('\\sfrac', '\\ensuremath{{}^{#1}\\!/\\!{}_{#2}}');
            renderer.__defineMacro('\\ang', context => {
                context.consumeSpaces();
                if (context.future().text === '[') {
                    throw new renderer.ParseError('\\ang optional formatting is not supported; use its default numeric form');
                }
                const input = context.consumeArgs(1)[0].slice().reverse().map(token => token.text).join('');
                const parts = input.split(';').map(part => part.trim());
                if (parts.length > 3 || !parts.some(Boolean)
                    || parts.some(part => part && !/^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)$/.test(part))) {
                    throw new renderer.ParseError('\\ang expects a number or numeric degrees;minutes;seconds');
                }
                const units = ['\\circ', '\\prime', '\\prime\\prime'];
                return '\\ensuremath{' + parts.map((part, index) => part
                    ? part.replace(',', '.') + '^{' + units[index] + '}' : '').join('') + '}';
            });
        }
        if (typeof katex !== 'undefined') {
            katex.__defineMacro('\\textdollar', '\\text{\\$}');
            katex.__defineMacro('\\strut', '\\rule[-0.36em]{0em}{1.2em}');
            registerParallelogramSymbol(katex);
            registerSchoolMathSymbols(katex);
        }

        function transformExamZhParenForPreview(text) {
            if (!text) return "";
            return text.replace(/\\paren\b/g, '<span class="exam-zh-paren-preview" role="img" aria-label="选择题作答括号">（&nbsp;&nbsp;）</span>');
        }

        function normalizeNakedMathForPreview(text) {
            if (!text) return "";
            let source = String(text);

            const placeholders = [];
            function save(original) {
                const marker = `\uE000${placeholders.length}\uE001`;
                placeholders.push({ marker, original });
                return marker;
            }
            function protect(pattern, transform) {
                source = source.replace(pattern, function(match) {
                    return save(typeof transform === 'function' ? transform(match) : match);
                });
            }

            source = replacePreviewLiteralSpans(source, save);

            [
                /```[\s\S]*?```/g,
                /`[^`\n]*`/g,
                /\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\}/g,
                /!\[[^\]\n]*\]\([^\n)]*\)/g,
                /\]\([^\n)]*\)/g,
                /<mathbank-math\b[^>]*>[\s\S]*?<\/mathbank-math\s*>/g,
                /\[\[MBM_[A-Za-z0-9_:-]+\]\]/g,
                /\[ILLUSTRATION_BOX:\s*[^\]\n]*\]/gi,
                // Cells already contain these tokens when table rendering
                // reaches this helper. They must survive until final restore.
                /@@MATH_PLACEHOLDER_\d+@@/g
            ].forEach(function(pattern) { protect(pattern); });

            source = normalizePreviewDollarSigns(source);
            source = replaceDelimitedMathForPreview(source, save);
            source = replaceLatexEnvironmentsForPreview(source, function(environment, name, body) {
                if (/^(tabular\*?|tabularx|longtable|tblr|longtblr|talltblr)$/.test(name)) {
                    return save(environment);
                }
                if (/^(equation\*?|align\*?|alignat\*?|gather\*?|multline\*?|displaymath)$/.test(name)) {
                    // KaTeX has no multline environment. Preserve every row
                    // in a centered gathered preview; stored/exported TeX is unchanged.
                    const innerEnvironment = /^alignat/.test(name) ? 'alignedat'
                        : /^align/.test(name) ? 'aligned'
                        : /^(gather|multline)/.test(name) ? 'gathered' : '';
                    const preview = innerEnvironment
                        ? '\\begin{' + innerEnvironment + '}' + body + '\\end{' + innerEnvironment + '}'
                        : body;
                    return save('$$' + preview + '$$');
                }
                return save('$' + (name === 'math' ? body : environment) + '$');
            });
            // Save dollar math and native math environments before URLs, so a
            // URL inside either cannot conceal its closing delimiter/environment.
            protect(/[hH][tT][tT][pP][sS]?:\/\/[^\s<>"']+/g);

            // Bold prose is unpacked after normalization. Normalize geometry
            // within that text now, while keeping the outer textbf protected.
            protect(/\\textbf\{[^{}\n]*\}/g, function(match) {
                if (!/[▱‰℃]|\\(?:parallelogram|perthousand|textperthousand|permil|celsius)(?![A-Za-z])/.test(match)) return match;
                return '\\textbf{' + normalizeNakedMathForPreview(match.slice(8, -1)) + '}';
            });
            // Semicolons in siunitx degree/minute/second input belong to one
            // formula, rather than separating prose-level math candidates.
            protect(/\\ang\s*\{[+\-\d.,;\s]*\}/g, match => '\\(' + match + '\\)');

            [
                // Choice layout keys are TeX parameters, not naked equations.
                /\\begin\{choices\}(?:\[[^\]\n]*\])?/g,
                /\\(?:begin|end)\{[^}\n]+\}/g,
                /\\item\b/g,
                /\\fillin\b/g,
                /\\paren\b/g,
                /\\includegraphics(?:\s*\[[^\]\n]*\])?\s*\{[^}\n]+\}/g,
                /<\/?[A-Za-z][^>\n]*>/g
            ].forEach(function(pattern) { protect(pattern); });

            source = source.replace(/[A-Za-z0-9▱‰℃\\{}_^+\-*/=<>|(),.:\[\]\t ]+/g, function(raw) {
                const core = raw.trim();
                if (!core) return raw;
                const nonMathCommands = new Set([
                    'begin', 'bottomrule', 'centering', 'cline', 'end', 'fillin',
                    'hline', 'includegraphics', 'item', 'midrule', 'multicolumn',
                    'multirow', 'paren', 'renewcommand', 'textbf', 'toprule'
                ]);
                const commands = core.match(/\\[A-Za-z]+/g) || [];
                const hasMathCommand = commands.some(command => !nonMathCommands.has(command.slice(1).toLowerCase()));
                const hasScript = /[A-Za-z0-9})\]]\s*[_^](?:\s*\{|\s*[A-Za-z0-9\\])/.test(core);
                const hasRelation = /[A-Za-z0-9})\]]\s*(?:=|<|>)\s*(?:[A-Za-z0-9({\[\\+\-])/.test(core);
                const hasFunction = /\b[A-Za-z]\s*\([^)]*[A-Za-z0-9_+\-,\\][^)]*\)/.test(core);
                const hasCoordinate = /\(\s*[+\-]?(?:\d+(?:\.\d+)?|[A-Za-z])\s*,[^)]*\)/.test(core);
                if (!hasMathCommand && !hasScript && !hasRelation && !hasFunction && !hasCoordinate) {
                    // A pasted symbol alone must not turn surrounding English
                    // prose into math or consume adjacent dollar delimiters.
                    return raw.replace(/[▱‰℃]/g, symbol => '\\(' + symbol + '\\)');
                }
                const leading = raw.slice(0, raw.length - raw.trimStart().length);
                const trailing = raw.slice(raw.trimEnd().length);
                return leading + '$' + core + '$' + trailing;
            });

            placeholders.slice().reverse().forEach(function(entry) {
                source = source.replace(entry.marker, function() { return entry.original; });
            });
            return source;
        }

        function previewLiteralPattern() {
            return /```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|(`+)[\s\S]*?\1(?!`)|\\begin\{(tikzpicture|verbatim\*?|Verbatim\*?|lstlisting|minted|comment)\}[\s\S]*?(?:\\end\{\2\}|$)|\\(?:verb|Verb|lstinline)\*?(?:\[[^\]\n]*\])?([^\w\s{])[^\n]*?(?:\3|(?=\r?\n)|$)|\\mintinline(?:\[[^\]\n]*\])?\{[^{}\n]*\}([^\w\s{])[^\n]*?(?:\4|(?=\r?\n)|$)|\\(?:detokenize|url|path|lstinline\*?(?:\[[^\]\n]*\])?|mintinline(?:\[[^\]\n]*\])?\{[^{}\n]*\})\s*\{|<(?:[cC][oO][dD][eE]|[pP][rR][eE])\b[^>]*>[\s\S]*?(?:<\/(?:[cC][oO][dD][eE]|[pP][rR][eE])\s*>|$)|!\[[^\]\n]*\]\([^\n)]*\)|\]\([^\n)]*\)|[hH][tT][tT][pP][sS]?:\/\/[^\s<>"']+|<mathbank-math\b[^>]*>[\s\S]*?<\/mathbank-math\s*>|<\/?[A-Za-z][^>\n]*>|\[\[MBM_[A-Za-z0-9_:-]+\]\]/g;
        }

        function previewLiteralEnd(text, match) {
            let end = match.index + match[0].length;
            const tail = text.slice(match.index);
            const opening = /^(`{3,}|~{3,})([^\r\n]*)/.exec(tail);
            const lineStart = text.lastIndexOf('\n', match.index - 1) + 1;
            if (opening && /^[ \t]{0,3}$/.test(text.slice(lineStart, match.index))
                    && !(opening[1][0] === '`' && opening[2].includes('`'))) {
                const newline = tail.indexOf('\n');
                if (newline < 0) return text.length;
                const bodyStart = match.index + newline + 1;
                const closing = new RegExp('^[ \\t]{0,3}' + opening[1][0]
                    + '{' + opening[1].length + ',}[ \\t]*\\r?$', 'm').exec(text.slice(bodyStart));
                return closing ? bodyStart + closing.index + closing[0].length : text.length;
            }
            // Inline code may span lines and use three or more ticks; the
            // broad fence token must not stop at a shorter run in its payload.
            const ticks = /^`+/.exec(tail);
            if (ticks) {
                const closing = new RegExp('`+', 'g');
                closing.lastIndex = match.index + ticks[0].length;
                let next;
                while ((next = closing.exec(text))) {
                    if (next[0].length === ticks[0].length) return closing.lastIndex;
                }
            }
            if (!match[0].endsWith('{') || !/^\\(?:detokenize|url|path|lstinline|mintinline)\b/.test(match[0])) return end;
            let depth = 1;
            while (end < text.length && depth > 0) {
                if (!isLatexTokenEscaped(text, end)) depth += (text[end] === '{') - (text[end] === '}');
                end++;
            }
            return end;
        }

        function previewGuardPrefix(text, kind) {
            let prefix = '\uE002' + kind;
            while (text.includes(prefix)) prefix += kind;
            return prefix;
        }

        function replacePreviewLiteralSpans(text, replace) {
            // The existing scanner gives an earlier math opener precedence.
            // Mask complete math first, then visit only actual literal spans.
            const guards = [];
            const prefix = previewGuardPrefix(text, 'G');
            const saveMath = whole => {
                const marker = prefix + guards.length + '\uE003';
                guards.push({marker, whole});
                return marker;
            };
            let source = replaceDelimitedMathForPreview(text, saveMath);
            source = replaceLatexEnvironmentsForPreview(source, (environment, name) =>
                /^(tabular\*?|tabularx|longtable|tblr|longtblr|talltblr)$/.test(name) ? environment : saveMath(environment));
            const pattern = previewLiteralPattern();
            const parts = [];
            let copied = 0, match;
            while ((match = pattern.exec(source))) {
                const end = previewLiteralEnd(source, match);
                parts.push(source.slice(copied, match.index), replace(source.slice(match.index, end)));
                copied = pattern.lastIndex = end;
            }
            parts.push(source.slice(copied));
            source = parts.join('');
            guards.slice().reverse().forEach(({marker, whole}) => {
                source = source.split(marker).join(whole);
            });
            return source;
        }

        function normalizePreviewDollarSigns(text) {
            const literal = '\\(\\text{\\$}\\)';
            const tokens = new RegExp(previewLiteralPattern().source + '|'
                + /\$\$[\s\S]*?\$\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\textdollar\b(?:\{\})?|\$/.source, 'g');
            let result = '', copied = 0, match;
            while ((match = tokens.exec(text))) {
                const token = match[0], start = match.index;
                if (isLatexTokenEscaped(text, start)) continue;
                const literalEnd = previewLiteralEnd(text, match);
                if (literalEnd > tokens.lastIndex) tokens.lastIndex = literalEnd;
                if (token.startsWith('\\textdollar')) {
                    result += text.slice(copied, start) + literal;
                    copied = tokens.lastIndex;
                } else if (token === '$') {
                    let end = text.indexOf('$', start + 1);
                    while (end >= 0 && isLatexTokenEscaped(text, end)) end = text.indexOf('$', end + 1);
                    const tail = text.slice(start + 1);
                    // A complete numerical product such as $2 xy+3$ is math,
                    // even though its first variable looks like a prose word.
                    // Money-list connectors still identify $5 and $10 as prose.
                    const paired = end >= 0
                        ? /^\d[\d,]*(?:\.\d+)?[ \t]+([A-Za-z][A-Za-z0-9]*)([\s\S]*)$/.exec(text.slice(start + 1, end))
                        : null;
                    const remainder = paired ? paired[2].trim() : '';
                    const mathContinuation = remainder
                        && /^[+\-*/^_=<>\\([{]|^[A-Za-z0-9](?:\b|[_^])/.test(remainder)
                        && !/[.!?;:][ \t\r\n]+[A-Za-z]{2,}\b/.test(remainder);
                    const productMath = paired
                        && (mathContinuation || (!remainder
                            && !/^(?:and|or|to|for|at|each|per|costs?|price|total|dollars?|tax)$/i.test(paired[1])));
                    // Prose amounts are currency; $5$, $2+3$ and multiline
                    // formulas retain their original mathematical meaning.
                    const currency = /^\d[\d,]*(?:\.\d+)?(?:[.,!?;:]?\s+[A-Za-z]{2,}\b|[.,!?;:][ \t]*\r?\n|[.,!?;:]?(?:\s*$))/.test(tail);
                    const isolated = (start === 0 || text[start - 1] === '\n')
                        && /^[ \t]*(?:\n[ \t]*\n|\n[ \t]*\\begin\{choices\}|$)/.test(tail);
                    const amountList = /^\d[\d,]*(?:\.\d+)?[.,;:]?[ \t]+\$\d/.test(tail);
                    if ((!productMath && (currency || amountList)) || isolated || end < 0) {
                        result += text.slice(copied, start) + literal;
                        copied = start + 1;
                    } else {
                        tokens.lastIndex = end + 1;
                    }
                }
            }
            return result + text.slice(copied);
        }

        function isLatexTokenEscaped(text, index) {
            let cursor = index - 1;
            while (cursor >= 0 && text[cursor] === '\\') cursor--;
            return (index - cursor - 1) % 2 === 1;
        }

        function replaceDelimitedMathForPreview(text, replace) {
            const parts = [];
            // Paths and literal examples cannot open a math span that ends in
            // a later real formula. A math opener encountered first still owns
            // its complete contents, including URL-looking text inside math.
            const literalPattern = previewLiteralPattern();
            let literal = literalPattern.exec(text);
            let cursor = 0;
            let copied = 0;
            while (cursor < text.length) {
                if (literal && literal.index < cursor) {
                    literalPattern.lastIndex = cursor;
                    literal = literalPattern.exec(text);
                }
                if (literal && literal.index === cursor) {
                    cursor = previewLiteralEnd(text, literal);
                    literalPattern.lastIndex = cursor;
                    literal = literalPattern.exec(text);
                    continue;
                }
                const opening = ['$$', '$', '\\(', '\\['].find(token => text.startsWith(token, cursor));
                if (!opening || isLatexTokenEscaped(text, cursor)) {
                    cursor++;
                    continue;
                }
                const closing = opening === '\\(' ? '\\)' : opening === '\\[' ? '\\]' : opening;
                let end = text.indexOf(closing, cursor + opening.length);
                while (end >= 0 && isLatexTokenEscaped(text, end)) {
                    end = text.indexOf(closing, end + closing.length);
                }
                if (end < 0) {
                    cursor += opening.length;
                    continue;
                }
                const finish = end + closing.length;
                parts.push(text.slice(copied, cursor), replace(
                    text.slice(cursor, finish), text.slice(cursor + opening.length, end), opening, closing
                ));
                cursor = copied = finish;
            }
            parts.push(text.slice(copied));
            return parts.join('');
        }

        function replaceLatexEnvironmentsForPreview(text, replace, allEnvironments = false) {
            const recognized = /^(tabular\*?|tabularx|longtable|tblr|longtblr|talltblr|equation\*?|align\*?|alignat\*?|gather\*?|multline\*?|displaymath|math|cases|aligned|alignedat|gathered|matrix|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix|smallmatrix|array|split)$/;
            const tokenPattern = /\\(begin|end)\{([^{}\n]+)\}/g;
            const literalPattern = previewLiteralPattern();
            let literal = literalPattern.exec(text);
            const parts = [];
            let copied = 0;
            let match;
            while ((match = tokenPattern.exec(text))) {
                while (literal && literal.index <= match.index) {
                    const end = previewLiteralEnd(text, literal);
                    if (end > match.index) {
                        tokenPattern.lastIndex = end;
                        break;
                    }
                    literalPattern.lastIndex = end;
                    literal = literalPattern.exec(text);
                }
                if (literal && literal.index <= match.index && previewLiteralEnd(text, literal) > match.index) continue;
                const name = match[2];
                if (match[1] !== 'begin' || (!allEnvironments && !recognized.test(name))
                        || isLatexTokenEscaped(text, match.index)) continue;
                const bodyStart = tokenPattern.lastIndex;
                const nestedPattern = /\\(begin|end)\{([^{}\n]+)\}/g;
                nestedPattern.lastIndex = bodyStart;
                const stack = [name];
                let nested;
                let complete = false;
                while ((nested = nestedPattern.exec(text))) {
                    if (isLatexTokenEscaped(text, nested.index)) continue;
                    if (nested[1] === 'begin') stack.push(nested[2]);
                    else if (nested[2] !== stack[stack.length - 1]) break;
                    else stack.pop();
                    if (stack.length === 0) {
                        const end = nestedPattern.lastIndex;
                        parts.push(text.slice(copied, match.index), replace(
                            text.slice(match.index, end), name, text.slice(bodyStart, nested.index)
                        ));
                        copied = tokenPattern.lastIndex = end;
                        complete = true;
                        break;
                    }
                }
                if (allEnvironments && !complete) {
                    // A malformed/unclosed TeX block cannot provide reliable
                    // Markdown row boundaries. Leave its entire tail intact.
                    parts.push(text.slice(copied, match.index), replace(text.slice(match.index), name, ''));
                    copied = text.length;
                    break;
                }
            }
            parts.push(text.slice(copied));
            return parts.join('');
        }
        window.normalizeNakedMathForPreview = normalizeNakedMathForPreview;

        function padTallMathRowsForPreview(text) {
            // A transparent native KaTeX box contributes real height/depth to
            // array layout. CSS line-height and arraystretch cannot add space
            // once a tall fraction already exceeds the default row strut.
            function groupEnd(source, start, opening = '{', closing = '}') {
                if (source[start] !== opening) return -1;
                let depth = 0;
                for (let index = start; index < source.length; index++) {
                    if (isLatexTokenEscaped(source, index)) continue;
                    if (source[index] === opening) depth++;
                    else if (source[index] === closing && --depth === 0) return index + 1;
                }
                return -1;
            }

            function padEnvironment(environment, name, originalBody, commentMarkers) {
                if (!originalBody) return environment;
                const bodyStart = environment.indexOf('}') + 1;
                const rebuild = body => environment.slice(0, bodyStart) + body
                    + environment.slice(bodyStart + originalBody.length);
                const displayStyle = /^(aligned|alignedat|gathered|split|align\*?|alignat\*?|gather\*?)$/.test(name);
                const textStyle = /^(array|matrix|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix|cases)$/.test(name);
                if (!displayStyle && !textStyle) {
                    return rebuild(padEnvironments(originalBody, commentMarkers));
                }
                // Do not reinterpret literal separators or malformed groups.
                if (/\\(?:verb|Verb|lstinline|mintinline)\b/.test(originalBody)) return environment;
                let prefixEnd = 0;
                const spaces = () => { while (/\s/.test(originalBody[prefixEnd] || '')) prefixEnd++; };
                spaces();
                if (/^(array|aligned|alignedat|gathered)$/.test(name) && originalBody[prefixEnd] === '[') {
                    prefixEnd = groupEnd(originalBody, prefixEnd, '[', ']');
                    if (prefixEnd < 0) return environment;
                    spaces();
                }
                if (/^(array|alignedat|alignat\*?)$/.test(name)) {
                    prefixEnd = groupEnd(originalBody, prefixEnd);
                    if (prefixEnd < 0) return environment;
                }

                const body = originalBody.slice(prefixEnd);
                const pieces = [];
                const environments = [];
                let depth = 0, copied = 0;
                for (let index = 0; index < body.length; index++) {
                    if (isLatexTokenEscaped(body, index)) continue;
                    if (body[index] === '%') {
                        const end = body.indexOf('\n', index);
                        index = end < 0 ? body.length : end;
                        continue;
                    }
                    if (body[index] === '\\') {
                        const nested = /^\\(begin|end)\{([^{}\n]+)\}/.exec(body.slice(index));
                        if (nested) {
                            if (nested[1] === 'begin') environments.push(nested[2]);
                            else if (environments.pop() !== nested[2]) return environment;
                            index += nested[0].length - 1;
                            continue;
                        }
                    }
                    if (body[index] === '{') depth++;
                    else if (body[index] === '}' && --depth < 0) return environment;
                    if (depth || environments.length) continue;
                    let end = index;
                    if (body[index] === '&') end++;
                    else if (body.startsWith('\\\\', index) || /^\\cr\b/.test(body.slice(index))) {
                        end += body.startsWith('\\\\', index) ? 2 : 3;
                        if (body[end] === '*') end++;
                        const gapStart = end + (/^\s*/.exec(body.slice(end))[0].length);
                        if (body[gapStart] === '[') {
                            end = groupEnd(body, gapStart, '[', ']');
                            if (end < 0) return environment;
                        }
                    }
                    if (end > index) {
                        pieces.push({cell: body.slice(copied, index), separator: body.slice(index, end)});
                        copied = end;
                        index = end - 1;
                    }
                }
                if (depth || environments.length) return environment;
                pieces.push({cell: body.slice(copied), separator: ''});
                let rowCount = 0, rowHasContent = false;
                pieces.forEach(({cell, separator}) => {
                    let visible = cell.replace(/\\(?:hline|hdashline)\b/g, '');
                    commentMarkers.forEach(marker => { visible = visible.split(marker).join(''); });
                    if (visible.trim()) rowHasContent = true;
                    if (separator !== '&') {
                        if (rowHasContent) rowCount++;
                        rowHasContent = false;
                    }
                });
                const multiline = rowCount > 1;
                const style = displayStyle ? '\\displaystyle ' : '\\textstyle ';
                const padded = pieces.map(({cell, separator}) => {
                    // Keep rules and numbering at their original array level.
                    // Numbering in a cell must never be duplicated or hidden
                    // inside a text box; other cells can still gain padding.
                    const leading = /^(\s*(?:(?:\\hline|\\hdashline)\b\s*)*)/.exec(cell)[0];
                    let content = padEnvironments(cell.slice(leading.length), commentMarkers);
                    const tall = multiline && /\\(?:dfrac|cfrac|frac|dbinom|binom)(?![A-Za-z])/.test(content);
                    // A top-level tag is invisible in the cell, but must be
                    // parsed once at the array level, outside the color box.
                    let tags = '', taggedBody = '', tagCopied = 0, tagDepth = 0;
                    const tagEnvironments = [];
                    let validTags = true;
                    for (let index = 0; index < content.length; index++) {
                        if (isLatexTokenEscaped(content, index)) continue;
                        if (content[index] === '{') tagDepth++;
                        else if (content[index] === '}') tagDepth--;
                        if (content[index] !== '\\') continue;
                        const nested = /^\\(begin|end)\{([^{}\n]+)\}/.exec(content.slice(index));
                        if (nested) {
                            if (nested[1] === 'begin') tagEnvironments.push(nested[2]);
                            else tagEnvironments.pop();
                            index += nested[0].length - 1;
                            continue;
                        }
                        if (tagDepth || tagEnvironments.length) continue;
                        const tag = /^\\(?:tag(?![A-Za-z])|notag\b|nonumber\b)/.exec(content.slice(index));
                        if (!tag) continue;
                        let end = index + tag[0].length;
                        if (tag[0] === '\\tag') {
                            if (content[end] === '*') end++;
                            end += /^\s*/.exec(content.slice(end))[0].length;
                            end = groupEnd(content, end);
                            if (end < 0) { validTags = false; break; }
                        }
                        taggedBody += content.slice(tagCopied, index);
                        tags += content.slice(index, end);
                        tagCopied = end;
                        index = end - 1;
                    }
                    taggedBody += content.slice(tagCopied);
                    if (tall && validTags && !/\\(?:tag|notag|nonumber|hline|hdashline)\b/.test(taggedBody)) {
                        // Explicit style restores the cell's original math
                        // style after colorbox enters text mode. A newline
                        // prevents a trailing TeX comment consuming our braces.
                        content = '\\colorbox{transparent}{\\ensuremath{' + style + taggedBody + '\n}}' + tags;
                    }
                    return leading + content + separator;
                }).join('');
                return rebuild(originalBody.slice(0, prefixEnd) + padded);
            }
            function padEnvironments(source, inheritedComments = []) {
                // The shared environment scanner sees source tokens, so hide
                // comment payloads before it can mistake a commented end for
                // the real end. Escaped percentages still belong to the math.
                const comments = [];
                const prefix = previewGuardPrefix(source, 'C');
                let protectedSource = '', copied = 0;
                for (let index = source.indexOf('%'); index >= 0; index = source.indexOf('%', index + 1)) {
                    if (isLatexTokenEscaped(source, index)) continue;
                    const newline = source.indexOf('\n', index);
                    const end = newline < 0 ? source.length : newline;
                    const marker = prefix + comments.length + '\uE003';
                    comments.push({marker, original: source.slice(index, end)});
                    protectedSource += source.slice(copied, index) + marker;
                    copied = end;
                    index = end - 1;
                }
                protectedSource += source.slice(copied);
                let padded = replaceLatexEnvironmentsForPreview(protectedSource, (environment, name, body) =>
                    padEnvironment(environment, name, body, inheritedComments.concat(comments.map(comment => comment.marker))));
                comments.forEach(({marker, original}) => { padded = padded.split(marker).join(original); });
                return padded;
            }
            return replaceDelimitedMathForPreview(text, (whole, inner, opening, closing) =>
                opening + padEnvironments(inner) + closing);
        }

        function extractMarkdownTablesForPreview(text) {
            // Only complete, rectangular pipe tables are layout evidence.
            // Hide math and literal payloads before looking for column pipes;
            // neither P(A|B), code, image paths nor existing TeX tables provide
            // Markdown separators. Keep every original cell for the shared
            // renderer, instead of parsing mixed TeX as a Markdown document.
            const saved = [];
            const guardPrefix = previewGuardPrefix(text, 'D');
            const tablePrefix = previewGuardPrefix(text, 'T');
            const save = original => {
                const marker = guardPrefix + saved.length + '\uE003';
                saved.push({marker, original});
                return marker;
            };
            const restore = value => {
                saved.slice().reverse().forEach(({marker, original}) => {
                    value = value.split(marker).join(original);
                });
                return value;
            };
            let source = text.replace(/<(table|script|style|textarea)\b[^>]*>[\s\S]*?(?:<\/\1\s*>|$)/gi, save);
            source = replacePreviewLiteralSpans(source, original => {
                // The shared scanner owns the ](URL) suffix of a Markdown
                // link. Keep its closing label bracket visible to the group
                // scanner, while the complete URL remains a literal guard.
                return original.startsWith('](') ? ']' + save(original.slice(1)) : save(original);
            });
            source = replaceDelimitedMathForPreview(source, save);
            source = replaceLatexEnvironmentsForPreview(source, save, true);

            function splitRow(line) {
                // Four-space indentation belongs to a code block. Require
                // both outer pipes and at least two columns; a vertical-bar
                // expression or an incomplete table remains ordinary text.
                if (!/^[ ]{0,3}\|/.test(line)) return null;
                const value = line.trim();
                if (!value.endsWith('|') || isLatexTokenEscaped(value, value.length - 1)) return null;
                const cells = [];
                const groups = [];
                let cell = '';
                for (let index = 1; index < value.length - 1; index++) {
                    const char = value[index];
                    const escaped = isLatexTokenEscaped(value, index);
                    // Complete math/code is already guarded. An opener still
                    // visible here is unfinished, so do not guess its columns.
                    if ((char === '$' || char === '`') && !escaped) return null;
                    if ('{[('.includes(char) && !escaped) {
                        groups.push({'{':'}', '[':']', '(':')'}[char]);
                    } else if ('}])'.includes(char) && !escaped) {
                        const expected = groups.pop();
                        if (!expected || (expected !== char
                                && !([expected, char].includes(']') && [expected, char].includes(')')))) return null;
                    }
                    if (value[index] === '\\' && value[index + 1] === '|'
                            && !escaped && !groups.length) {
                        cell += '|';
                        index++;
                    } else if (value[index] === '|' && !escaped && !groups.length) {
                        cells.push(cell.trim());
                        cell = '';
                    } else {
                        cell += value[index];
                    }
                }
                cells.push(cell.trim());
                return !groups.length && cells.length >= 2 && cells.length <= 32 ? cells : null;
            }

            const lines = source.replace(/\r\n/g, '\n').split('\n');
            const output = [];
            const tables = [];
            for (let index = 0; index < lines.length; index++) {
                const header = splitRow(lines[index]);
                const separator = index + 1 < lines.length ? splitRow(lines[index + 1]) : null;
                if (!header || !separator || header.length !== separator.length
                        || !separator.every(cell => /^:?-{3,}:?$/.test(cell))) {
                    output.push(lines[index]);
                    continue;
                }
                const rows = [];
                let next = index + 2;
                let rectangular = true;
                while (next < lines.length && /^[ ]*\|/.test(lines[next])) {
                    const row = splitRow(lines[next]);
                    if (!row || row.length !== header.length) rectangular = false;
                    if (row && row.every(cell => /^:?-{3,}:?$/.test(cell))) rectangular = false;
                    if (row) rows.push(row);
                    next++;
                }
                if (!rectangular || !rows.length) {
                    output.push(...lines.slice(index, next));
                    index = next - 1;
                    continue;
                }
                const marker = tablePrefix + tables.length + '\uE003';
                tables.push({
                    marker,
                    header: header.map(restore),
                    rows: rows.map(row => row.map(restore)),
                    align: separator.map(cell => cell.startsWith(':') && cell.endsWith(':')
                        ? 'text-center' : cell.endsWith(':') ? 'text-right'
                        : 'text-left')
                });
                output.push(marker);
                index = next - 1;
            }
            return {source: restore(output.join('\n')), tables};
        }

        function stripSourceAttributionComment(text) {
            const prefix = '<!-- MathBank source attribution:\n';
            if (!text.startsWith(prefix)) return text;
            const closing = text.indexOf('-->', prefix.length);
            if (closing < 0) return text;
            const body = text.slice(prefix.length, closing);
            if (!body.endsWith('\n') || body.includes('<!--')) return text;
            if (!text.startsWith('\n-->\n\n', closing - 1)) return text;
            return text.slice(closing + '-->\n\n'.length);
        }

        function preprocessFormulaForKaTeX(text, imageLayouts = {}, { paperParagraphs = false } = {}) {
            if (!text) return "";

            text = stripSourceAttributionComment(text);

            const markdownTables = extractMarkdownTablesForPreview(text);
            text = markdownTables.source;
            const literalEntries = [];
            const literalPrefix = previewGuardPrefix(text, 'L');
            const protectedText = replacePreviewLiteralSpans(text, original => {
                // Images retain the existing safe conversion and asset path.
                // Other raw HTML continues through the existing sanitizer.
                if (original.startsWith('![') || (original.startsWith('<')
                    && !/^<(?:code|pre)\b/i.test(original))) return original;
                const marker = literalPrefix + literalEntries.length + '\uE003';
                const htmlCode = /^<(?:code|pre)\b/i.test(original);
                const visible = htmlCode ? original.replace(/^<(?:code|pre)\b[^>]*>/i, '')
                    .replace(/<\/(?:code|pre)\s*>$/i, '') : original;
                literalEntries.push({marker, visible});
                return marker;
            });
            
            // Only remove legacy struts from prose. Inside complete math and
            // tables they are intentional row-height information.
            const strutGuards = [];
            const strutPrefix = previewGuardPrefix(protectedText, 'S');
            const saveStrutMath = original => {
                const marker = strutPrefix + strutGuards.length + '\uE003';
                strutGuards.push({marker, original});
                return marker;
            };
            let clean = replaceDelimitedMathForPreview(protectedText, saveStrutMath);
            clean = replaceLatexEnvironmentsForPreview(clean, saveStrutMath);
            clean = clean.replace(/\\vphantom\s*\{\s*[^}]*?\}/g, '').replace(/\\strut\b/g, '');
            // Keep numbered-list options out of bare-math detection.
            const enumerateOptions = [];
            const enumeratePrefix = previewGuardPrefix(protectedText, 'E');
            clean = clean.replace(/\\begin\{enumerate\}[ \t]*\[([^\]\r\n]+)\]/g, (whole, options, offset, source) => {
                if (isLatexTokenEscaped(source, offset)) return whole;
                const labelOption = /(?:^|,)\s*label\s*=\s*(\{[^{}]+\}|[^,]+)\s*(?=,|$)/.exec(options);
                const label = labelOption?.[1].trim().replace(/^\{([^{}]+)\}$/, '$1');
                const validLabel = label && /^[^{}\\]*\\(?:arabic|alph|Alph|roman|Roman)\*[^{}\\]*$/.test(label);
                if (labelOption && !validLabel) return whole;
                const start = /(?:^|,)\s*start\s*=\s*(\d+)\s*(?=,|$)/.exec(options)?.[1];
                if (!validLabel && start === undefined) return whole;
                const marker = enumeratePrefix + enumerateOptions.length + '\uE003';
                const labelAttr = validLabel ? ` data-enumerate-label="${window.MathBankSafe.escapeAttribute(label)}"` : '';
                const startAttr = start === undefined ? '' : ` data-enumerate-start="${start}"`;
                enumerateOptions.push({marker, html: `<ol class="list-decimal pl-4 my-1"${labelAttr}${startAttr}>`});
                return marker;
            });
            const paperIndentMarkers = [];
            if (paperParagraphs && /\\(?:par|noindent|indent)(?![A-Za-z])/.test(clean)) {
                const prefix = previewGuardPrefix(protectedText, 'P');
                clean = replacePreviewLiteralSpans(clean, saveStrutMath);
                clean = clean.replace(/\\(par|noindent|indent)(?![A-Za-z])(?:\{\})?[ \t]*/g,
                    (whole, command, offset, source) => {
                        if (isLatexTokenEscaped(source, offset)) return whole;
                        if (command === 'par') return '\n\n';
                        const marker = prefix + paperIndentMarkers.length + '\uE003';
                        paperIndentMarkers.push({marker, command});
                        return marker;
                    });
            }
            strutGuards.slice().reverse().forEach(({marker, original}) => {
                clean = clean.split(marker).join(original);
            });

            clean = normalizeNakedMathForPreview(clean);
            clean = padTallMathRowsForPreview(clean);

            // Move terminal blank punctuation only within a complete math
            // span. The closing $ of $x$ cannot open a prose \fillin span.
            clean = replaceDelimitedMathForPreview(clean, (whole, inner, opening, closing) => {
                const punctuation = /^([\s\S]*?\\fillin(?:\[[^\]]*?\])?(?:\[[^\]]*?\])?)\s*([。，,；;！？!?\.]+)\s*$/.exec(inner);
                if (!punctuation || isLatexTokenEscaped(inner, punctuation[1].lastIndexOf('\\fillin'))) return whole;
                return opening + punctuation[1] + closing + punctuation[2];
            });

            // Transform exam-zh \fillin macro into KaTeX compatible \underline with math environment awareness
            clean = transformFillinMacro(clean);

            // Safely escape raw < and > inside math environments to \lt and \gt without lookbehind regex for maximum browser compatibility
            clean = replaceDelimitedMathForPreview(clean, function(match, inner, opening, closing) {
                let safeInner = inner.replace(/\\</g, '@@ESCAPED_LESS@@')
                                     .replace(/</g, '\\lt ')
                                     .replace(/@@ESCAPED_LESS@@/g, '\\<')
                                     .replace(/\\>/g, '@@ESCAPED_GREAT@@')
                                     .replace(/>/g, '\\gt ')
                                     .replace(/@@ESCAPED_GREAT@@/g, '\\>');
                return opening + safeInner + closing;
            });

            // Clean up illegal nesting like \underline{\quad $\mathbf{14}$ \quad} in KaTeX
            clean = clean.replace(/(\\underline\s*\{[^}]*?)\$([^$]+?)\$([^}]*?\})/g, function(match, p1, p2, p3) {
                return '$' + p1 + p2 + p3 + '$';
            });
            
            // Protect every complete math shell before wrapping a bare blank;
            // dollar counting cannot identify \( ... \) or an adjacent $x$.
            const underlineMath = [];
            const underlinePrefix = previewGuardPrefix(clean, 'U');
            clean = replaceDelimitedMathForPreview(clean, whole => {
                const marker = underlinePrefix + underlineMath.length + '\uE003';
                underlineMath.push({marker, whole});
                return marker;
            });
            clean = clean.replace(/\\underline\s*\{\s*\\hspace\s*\{([^}]+?)\}\s*\}/g, match => '\\(' + match + '\\)');
            underlineMath.slice().reverse().forEach(({marker, whole}) => {
                clean = clean.split(marker).join(whole);
            });
            
            // Protect math blocks to avoid replacing spacing commands inside math environments
            const placeholders = [];
            let placeholderCounter = 0;
            
            function savePlaceholder(match) {
                const placeholder = `@@MATH_PLACEHOLDER_${placeholderCounter++}@@`;
                placeholders.push({ placeholder, original: match });
                return placeholder;
            }
            
            let tempText = clean;
            tempText = replaceDelimitedMathForPreview(tempText, savePlaceholder);
            
            // Strip author-supplied HTML before generating safe preview markup.
            tempText = tempText.replace(/<[^>]*>/g, '');

            // exam-zh defines \paren outside math mode, while KaTeX does not.
            // Convert only the protected-and-sanitized text portion into the
            // same empty answer parentheses used by the A4 paper preview.
            tempText = transformExamZhParenForPreview(tempText);
            
            // Process LaTeX lists & environments outside math blocks
            tempText = tempText.replace(/\\\\\s*\\begin\{/g, '\\begin{')
                               .replace(/\\begin\{([^}]+?)\}\s*\\\\/g, '\\begin{$1}')
                               .replace(/\\\\\s*\\end\{/g, '\\end{')
                               .replace(/\\end\{([^}]+?)\}\s*\\\\/g, '\\end{$1}')
                               .replace(/\\\\\s*\\item/g, '\\item')
                               .replace(/\\item\s*\\\\/g, '\\item');

            // Process choices environment (exam-zh-choices). Automatic grids
            // always test 4/2/1 rendered widths; TeX length is not a width bound.
            tempText = tempText.replace(/\\begin\{choices\}(?:\[([^\]]*)\])?([\s\S]*?)\\end\{choices\}/g, function(match, parameters, inner) {
                const items = inner.split(/\\item/).map(item => item.trim()).filter(item => item.length > 0);
                const labels = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];
                const hasImages = items.some(item => /!\[[^\]]*\]\([^)]+\)/.test(item));
                const explicitColumns = /(?:^|,)\s*columns\s*=\s*(1|2|4)\s*(?:,|$)/.exec(parameters || '');
                const preferredColumns = explicitColumns ? Number(explicitColumns[1]) : 4;
                let html = `<div class="grid grid-cols-${preferredColumns} gap-2 my-2 select-none choices-grid ${hasImages ? 'choices-has-images' : ''} items-baseline" data-preferred-columns="${preferredColumns}">`;
                items.forEach((item, idx) => {
                    const label = labels[idx] || (idx + 1);
                    let cleanItem = item;
                    // Auto-wrap LaTeX math macros (e.g. \dfrac{5}{2}) in choices option if missing $
                    if (/\\(dfrac|frac|sqrt|cdot|times|pm|le|ge|ne|in|vec|mathbf|boldsymbol|mathrm|text|alpha|beta|gamma|delta|theta|pi|varphi|omega)\b/.test(cleanItem) && !/\$/.test(cleanItem)) {
                        cleanItem = '$' + cleanItem + '$';
                    }
                    const imageOnly = /^!\[[^\]]*\]\([^)]+\)$/.test(item.trim());
                    html += `<div class="choices-item ${imageOnly ? 'choices-image-item' : ''} flex items-baseline"><span class="choices-label font-bold mr-1.5 text-slate-800 shrink-0">${label}.</span><div class="choices-content flex-1 [&>p]:m-0 [&>p]:inline">${cleanItem}</div></div>`;
                });
                html += '</div>';
                return html;
            });

            function splitLatexTableParts(source, mode) {
                const parts = [];
                let current = "";
                let braceDepth = 0;
                for (let i = 0; i < source.length; i++) {
                    const ch = source[i];
                    const next = source[i + 1];
                    if (ch === "\\") {
                        if (mode === "rows" && braceDepth === 0 && next === "\\") {
                            parts.push(current);
                            current = "";
                            i++;
                            continue;
                        }
                        if (mode === "rows" && braceDepth === 0 && source.slice(i, i + 3) === "\\cr") {
                            parts.push(current);
                            current = "";
                            i += 2;
                            continue;
                        }
                        current += ch;
                        if (i + 1 < source.length) {
                            current += source[i + 1];
                            i++;
                        }
                        continue;
                    }
                    if (ch === "{") braceDepth++;
                    else if (ch === "}" && braceDepth > 0) braceDepth--;
                    if (mode === "cells" && ch === "&" && braceDepth === 0) {
                        parts.push(current);
                        current = "";
                    } else {
                        current += ch;
                    }
                }
                parts.push(current);
                return parts;
            }

            function readLatexGroup(source, startIndex) {
                if (source[startIndex] !== "{") return null;
                let depth = 0;
                for (let i = startIndex; i < source.length; i++) {
                    if (source[i] === "\\" && i + 1 < source.length) {
                        i++;
                        continue;
                    }
                    if (source[i] === "{") depth++;
                    else if (source[i] === "}") {
                        depth--;
                        if (depth === 0) {
                            return { value: source.slice(startIndex + 1, i), end: i + 1 };
                        }
                    }
                }
                return null;
            }

            function parseLeadingLatexCommand(source, command, groupCount) {
                const trimmed = source.trim();
                const prefix = "\\" + command;
                if (!trimmed.startsWith(prefix)) return null;
                let cursor = prefix.length;
                const groups = [];
                for (let i = 0; i < groupCount; i++) {
                    while (/\s/.test(trimmed[cursor] || "")) cursor++;
                    const group = readLatexGroup(trimmed, cursor);
                    if (!group) return null;
                    groups.push(group.value);
                    cursor = group.end;
                }
                return { groups: groups, remainder: trimmed.slice(cursor).trim() };
            }

            function unescapeTableCellForHtml(value) {
                return value.replace(/\\textbackslash\{\}/g, "&#92;")
                            .replace(/\\textdollar\{\}/g, "$")
                            .replace(/\\textasciicircum\{\}/g, "^")
                            .replace(/\\textasciitilde\{\}/g, "~")
                            .replace(/\\&/g, "&amp;")
                            .replace(/\\%/g, "%")
                            .replace(/\\#/g, "#")
                            .replace(/\\_/g, "_")
                            .replace(/\\\{/g, "{")
                            .replace(/\\\}/g, "}");
            }

            // Process tabular environments with brace-aware cell splitting and
            // native colspan/rowspan support for Word merged cells.
            tempText = tempText.replace(/\\begin\{tabular\*?\}\s*\{([^}]*?)\}([\s\S]*?)\\end\{tabular\*?\}/g, function(match, colSpec, inner) {
                const alignList = [];
                let colIdx = 0;
                for (let i = 0; i < colSpec.length; i++) {
                    const ch = colSpec[i].toLowerCase();
                    if (ch === "l" || ch === "c" || ch === "r" || ch === "p" || ch === "m") {
                        alignList[colIdx] = ch === "l" ? "text-left" : (ch === "r" ? "text-right" : "text-center");
                        colIdx++;
                    }
                }

                const normalizedInner = inner.replace(/\\\\\[[^\]]*?\]/g, "\\\\");
                const rawRows = splitLatexTableParts(normalizedInner, "rows");
                let activeRowspans = [];
                let html = '<div class="overflow-x-auto my-3 max-w-full text-center select-none"><table class="inline-table mx-auto text-xs text-slate-700 dark:text-slate-200 border-collapse border border-slate-300 dark:border-slate-600 bg-slate-50/60 dark:bg-slate-800/40 rounded-lg shadow-sm"><tbody>';

                rawRows.forEach((rowStr) => {
                    const trimmed = rowStr.trim();
                    if (!trimmed) return;

                    const isTopRule = /\\toprule/.test(trimmed);
                    const isMidRule = /\\midrule/.test(trimmed);
                    const isBottomRule = /\\bottomrule/.test(trimmed);
                    const cleanRow = trimmed.replace(/\\(?:hline|toprule|midrule|bottomrule)\b/g, "")
                                            .replace(/\\cline\s*\{[^}]*?\}/g, "")
                                            .trim();
                    if (!cleanRow) return;

                    let rowClass = "border-b border-slate-300 dark:border-slate-700 hover:bg-slate-100/40 dark:hover:bg-slate-700/30 transition-colors";
                    if (isTopRule) rowClass += " border-t-2 border-t-slate-800 dark:border-t-slate-200";
                    if (isMidRule) rowClass += " border-b-2 border-b-slate-600 dark:border-b-slate-400";
                    if (isBottomRule) rowClass += " border-b-2 border-b-slate-800 dark:border-b-slate-200";

                    html += '<tr class="' + rowClass + '">';
                    const rawCells = splitLatexTableParts(cleanRow, "cells");
                    const nextActiveRowspans = activeRowspans.map((count) => Math.max(0, count - 1));
                    let currentCol = 0;

                    rawCells.forEach((cellStr) => {
                        let cell = cellStr.trim();
                        let colspan = 1;
                        let rowspan = 1;
                        let alignClass = alignList[currentCol] || "text-center";

                        const multicolumn = parseLeadingLatexCommand(cell, "multicolumn", 3);
                        if (multicolumn) {
                            colspan = parseInt(multicolumn.groups[0], 10) || 1;
                            const spec = multicolumn.groups[1].toLowerCase();
                            if (spec.includes("l")) alignClass = "text-left";
                            else if (spec.includes("r")) alignClass = "text-right";
                            else alignClass = "text-center";
                            cell = (multicolumn.groups[2] + multicolumn.remainder).trim();
                        }

                        const multirow = parseLeadingLatexCommand(cell, "multirow", 3);
                        if (multirow) {
                            rowspan = parseInt(multirow.groups[0], 10) || 1;
                            cell = (multirow.groups[2] + multirow.remainder).trim();
                        }

                        let coveredByPriorRow = true;
                        for (let offset = 0; offset < colspan; offset++) {
                            if (!(activeRowspans[currentCol + offset] > 0)) {
                                coveredByPriorRow = false;
                                break;
                            }
                        }
                        if (!cell && coveredByPriorRow) {
                            currentCol += colspan;
                            return;
                        }

                        if (rowspan > 1) {
                            for (let offset = 0; offset < colspan; offset++) {
                                nextActiveRowspans[currentCol + offset] = rowspan - 1;
                            }
                        }

                        cell = normalizeNakedMathForPreview(unescapeTableCellForHtml(cell));
                        const borderClass = "border border-slate-300 dark:border-slate-700";
                        const rowspanAttr = rowspan > 1 ? ' rowspan="' + rowspan + '"' : "";
                        html += '<td colspan="' + colspan + '"' + rowspanAttr + ' class="px-3 py-1.5 ' + borderClass + ' ' + alignClass + ' font-normal align-middle">' + cell + '</td>';
                        currentCol += colspan;
                    });

                    activeRowspans = nextActiveRowspans;
                    html += '</tr>';
                });

                html += '</tbody></table></div>';
                return html;
            });

            tempText = tempText.replace(/\\begin\{center\}/g, '<div class="text-center my-1">')
                               .replace(/\\end\{center\}/g, '</div>')
                               .replace(/\\item\s*\[([^\]]+?)\]/g, '</li><li class="my-0.5 list-none -ml-4">$1 ')
                               .replace(/\\item/g, '</li><li class="my-0.5">')
                               .replace(/\\begin\{itemize\}/g, '<ul class="list-disc pl-4 my-1">')
                               .replace(/\\begin\{enumerate\}/g, '<ol class="list-decimal pl-4 my-1">')
                               .replace(/\\end\{itemize\}/g, '</li></ul>')
                               .replace(/\\end\{enumerate\}/g, '</li></ol>')
                               .replace(/<ul class="list-disc pl-4 my-1">\s*<\/li>/g, '<ul class="list-disc pl-4 my-1">')
                               .replace(/<ol class="list-decimal pl-4 my-1">\s*<\/li>/g, '<ol class="list-decimal pl-4 my-1">');
            enumerateOptions.forEach(({marker, html}) => {
                tempText = tempText.replace(new RegExp(marker + '(?:\\s*</li>)?'), () => html);
            });

            // Process LaTeX bold formatting outside math environments
            tempText = tempText.replace(/\\textbf\s*\{([^{}]*?)\}/g, '<strong>$1</strong>');

            // Replace spacing commands outside math blocks with non-breaking spaces for a clean sidebar preview
            tempText = tempText.replace(/\\\\qquad/g, '&nbsp;&nbsp;&nbsp;&nbsp;')
                               .replace(/\\\\quad/g, '&nbsp;&nbsp;')
                               .replace(/\\qquad/g, '&nbsp;&nbsp;&nbsp;&nbsp;')
                               .replace(/\\quad/g, '&nbsp;&nbsp;')
                               .replace(/(\\+) /g, function(match, slashes) {
                                   // Only an unpaired final slash is a TeX space;
                                   // paired slashes remain available as hard breaks.
                                   return slashes.length % 2 === 0 ? match : slashes.slice(0, -1) + '&nbsp;';
                               });
                               
            // Replace LaTeX line breaks with HTML br tags outside math environments
            tempText = tempText.replace(/\\\\/g, '<br>');
            
            // A paragraph starts a new line with a short visual gap; two BRs
            // would additionally create a whole empty text line in Word answers.
            const paragraphBreak = '<span class="mb-preview-paragraph-break" aria-hidden="true"></span>';
            if (paperParagraphs) {
                // Like the TeX exporter, use line-start labels as paragraph
                // boundaries and leave references within a sentence intact.
                tempText = tempText.replace(/\r\n?/g, '\n')
                    .replace(/\n[ \t]*(?=[（(]?[0-9a-zA-Z一二三四五六七八九十]+(?:[）)]|\.(?![0-9]))|[①-⑩【]|(?:注|提示)[:：])/g, '\n\n');
            } else {
                // Keep subquestions distinct without doubling a blank line or hard break.
                tempText = tempText.replace(/(?:\r?\n|\s+|([。；;!！\.])\s*)([(（]?(?:[1-9]|10|[ivxIVX]+|[①②③④⑤⑥⑦⑧⑨⑩])[)）\.]|\([1-9]\)|（[1-9]）|\([ivxIVX]+\)|（[ivxIVX]+）)(?=\s*[\u4e00-\u9fa5a-zA-Z\$])/g, function(match, punctuation, marker, offset, source) {
                    const beforeMarker = source.slice(0, offset + match.length - marker.length);
                    // A suffix in (6.9.5) or 2, 4, 6, 8. is still prose.
                    if (!/^[(（]/.test(marker)
                            && /(?:\d[.．]\s*|\d\s*[,，]\s*)$/.test(beforeMarker)) return match;
                    return (punctuation || '') + paragraphBreak + marker + ' ';
                });
            }

            // 双回车起新段落；单回车仅视为空格；显式 \\\\ 保留为硬换行。
            tempText = tempText.replace(/\r\n/g, '\n')
                               .replace(/\n(?:[ \t]*\n)+/g, paragraphBreak)
                               .replace(/\n/g, ' ');
                               
            // 转换 Markdown 题目插图与配图语法 ![](/static/uploads/xxx.png) 为精美自适应预览图
            tempText = tempText.replace(/!\[(.*?)\]\(([^)]+)\)/g, function(match, alt, src) {
                const safeSrc = window.MathBankSafe.safeImageUrl(src);
                if (!safeSrc) return '';
                const safeAlt = window.MathBankSafe.escapeAttribute(alt || '题目配图');
                const key = window.ImageLayoutTools ? window.ImageLayoutTools.key(src) : src;
                const layout = Object.prototype.hasOwnProperty.call(imageLayouts || {}, key) ? imageLayouts[key] : null;
                const align = layout && ['left', 'center', 'right'].includes(layout.align) ? layout.align : 'center';
                const size = layout && ['auto', 'small', 'medium', 'large'].includes(layout.size) ? layout.size : 'auto';
                return `<div class="my-2.5 text-center mb-inline-image-align-${align}"><img src="${window.MathBankSafe.escapeAttribute(safeSrc)}" alt="${safeAlt}" class="mb-inline-image-size-${size} max-w-[220px] max-h-[180px] object-contain rounded-lg border border-slate-200 shadow-sm inline-block cursor-zoom-in hover:shadow-sm hover:scale-[1.02] transition-all" data-safe-image-open="true" title="点击在新标签页查看高清原图"></div>`;
            });

            // Generated block content already owns its vertical spacing. Keep
            // image/choice/table anchors and display math in place, but do not
            // stack a paragraph spacer on their existing block margins.
            tempText = tempText
                .replace(new RegExp('(?:' + paragraphBreak + '\\s*){2,}', 'g'), paragraphBreak)
                .replace(new RegExp('(?:<br>\\s*)+' + paragraphBreak, 'g'), paragraphBreak)
                .replace(new RegExp(paragraphBreak + '(?:\\s*<br>)+', 'g'), paragraphBreak)
                .replace(new RegExp('^(?:\\s*' + paragraphBreak + ')+|(?:' + paragraphBreak + '\\s*)+$', 'g'), '');
            if (!paperParagraphs) {
                tempText = tempText
                    .replace(new RegExp(paragraphBreak + '\\s*(?=<(?:div|table|ul|ol)\\b)', 'g'), '')
                    .replace(new RegExp('(</(?:div|table|ul|ol)>)\\s*' + paragraphBreak, 'g'), '$1');
                const blockMarkers = placeholders.filter(({original}) => /^(?:\$\$|\\\[)/.test(original))
                    .map(({placeholder}) => placeholder).concat(markdownTables.tables.map(({marker}) => marker));
                blockMarkers.forEach(marker => {
                    tempText = tempText
                        .replace(new RegExp(paragraphBreak + '\\s*' + marker, 'g'), marker)
                        .replace(new RegExp(marker + '\\s*' + paragraphBreak, 'g'), marker);
                });
            }
                               
            // Restore math blocks with HTML escaping
            function escapeHtml(str) {
                return str.replace(/&/g, '&amp;')
                          .replace(/</g, '&lt;')
                          .replace(/>/g, '&gt;');
            }

            // Adjacent inline math such as $a$$b$$c$ can make a later
            // placeholder contain an earlier one. Restore in LIFO order so
            // the outer placeholder is expanded before its nested token.
            placeholders.slice().reverse().forEach(({ placeholder, original }) => {
                tempText = tempText.replace(placeholder, () => escapeHtml(original));
            });
            paperIndentMarkers.forEach(({marker, command}) => {
                tempText = tempText.replace(marker, '<span class="paper-' + command + '-marker" aria-hidden="true"></span>');
            });
            literalEntries.forEach(({marker, visible}) => {
                // DOMPurify allows code, and every KaTeX auto-render entrance
                // ignores code by default. Keep the contents inert and exact.
                const html = '<code class="mb-preview-literal">' + escapeHtml(visible) + '</code>';
                tempText = tempText.split(marker).join(html);
            });

            // A table owns its rows, so prose line folding and subquestion
            // inference above cannot alter its cells. Each cell still uses
            // the same formula, image and literal protections. The final
            // parseMarkdownWithMath call sanitizes the complete result.
            markdownTables.tables.forEach(table => {
                const renderRow = (cells, tag) => '<tr>' + cells.map((cell, index) => {
                    const weight = tag === 'th' ? 'font-semibold' : 'font-normal';
                    return '<' + tag + ' class="px-3 py-1.5 border border-slate-300 dark:border-slate-700 '
                        + table.align[index] + ' ' + weight + ' align-middle whitespace-nowrap">'
                        + preprocessFormulaForKaTeX(cell, imageLayouts) + '</' + tag + '>';
                }).join('') + '</tr>';
                const html = '<div class="mb-markdown-table-preview overflow-x-auto my-3 max-w-full text-center">'
                    + '<table class="inline-table mx-auto border-collapse border border-slate-300 dark:border-slate-600 '
                    + 'bg-slate-50/60 dark:bg-slate-800/40 rounded-lg shadow-sm">'
                    + '<thead>' + renderRow(table.header, 'th') + '</thead><tbody>'
                    + table.rows.map(row => renderRow(row, 'td')).join('') + '</tbody></table></div>';
                tempText = tempText.split(table.marker).join(html);
            });
            
            return tempText;
        }
        window.preprocessFormulaForKaTeX = preprocessFormulaForKaTeX;
            
        const QuestionReferenceTools = (() => {
            let counter = 0;
            let jumpSequence = 0;
            const controls = new Map();
            function prepare(text, context) {
                const source = String(text || '');
                if (!context || context.source !== source || !Array.isArray(context.references)) {
                    return {source, entries: []};
                }
                const chars = Array.from(source);
                // Even a corrupt/imported relation must never turn code, a URL,
                // an image path or a mathematical expression into a jump control.
                let prose = replacePreviewLiteralSpans(source, value => ' '.repeat(value.length));
                prose = replaceDelimitedMathForPreview(prose, value => ' '.repeat(value.length));
                prose = replaceLatexEnvironmentsForPreview(prose, (value, name) =>
                    /^(?:tikzpicture|math|displaymath|equation\*?|align\*?|alignat\*?|gather\*?|multline\*?|array|cases|aligned|gathered)$/.test(name)
                        ? ' '.repeat(value.length) : value);
                const groups = [], groupsBySpan = new Map();
                let lastEnd = -1;
                context.references.slice().sort((a, b) => Number(a.start) - Number(b.start)).forEach(reference => {
                    const start = reference.start, end = reference.end;
                    const spanKey = start + ':' + end;
                    const existing = groupsBySpan.get(spanKey);
                    if (reference.field !== context.field || !Number.isSafeInteger(start)
                            || !Number.isSafeInteger(end) || start < 0 || end <= start || end > chars.length
                            || (start < lastEnd && !existing) || typeof reference.text !== 'string'
                            || chars.slice(start, end).join('') !== reference.text
                            || prose.slice(chars.slice(0, start).join('').length,
                                chars.slice(0, end).join('').length) !== reference.text) return;
                    const prefix = String(reference.prefix || ''), suffix = String(reference.suffix || '');
                    if (prefix && chars.slice(Math.max(0, start - Array.from(prefix).length), start).join('') !== prefix) return;
                    if (suffix && chars.slice(end, end + Array.from(suffix).length).join('') !== suffix) return;
                    const target = Number(reference.target_question_id), seq = Number(reference.seq_num);
                    const resolved = reference.status === 'resolved' && Number.isSafeInteger(target) && target > 0
                        && Number.isSafeInteger(seq) && seq > 0;
                    if (!resolved && !['target_deleted', 'unresolved'].includes(reference.status)) return;
                    const member = {reference, target, seq, resolved};
                    if (existing) {
                        if (!existing.members.some(item => item.reference.label_key === reference.label_key)) existing.members.push(member);
                    } else {
                        const group = {
                            reference, members: [member], isCurrent: context.isCurrent,
                            sourceQuestionId: context.sourceQuestionId,
                            originalSource: typeof context.originalSource === 'string' ? context.originalSource : source
                        };
                        groups.push(group); groupsBySpan.set(spanKey, group); lastEnd = end;
                    }
                });
                const entries = [];
                groups.forEach(group => {
                    group.isRange = group.members.length > 1 || group.reference.is_range === true
                        || (Array.isArray(group.reference.candidate_label_keys) && group.reference.candidate_label_keys.length > 1);
                    if (!group.isRange && !group.members[0].resolved
                            && group.members[0].reference.status !== 'target_deleted') return;
                    let marker;
                    do { marker = '\uE010' + (++counter) + '\uE011'; } while (source.includes(marker));
                    entries.push({...group, marker, ...group.members[0], members: group.members});
                });
                entries.slice().reverse().forEach(entry => { chars.splice(entry.reference.end, 0, entry.marker); });
                return {source: chars.join(''), entries};
            }
            function appendControls(html, entries) {
                if (!entries.length) return html;
                const template = document.createElement('template');
                template.innerHTML = html;
                const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT);
                const nodes = []; while (walker.nextNode()) nodes.push(walker.currentNode);
                nodes.forEach(node => {
                    const matches = entries.filter(entry => node.nodeValue.includes(entry.marker));
                    if (!matches.length) return;
                    const fragment = document.createDocumentFragment();
                    let remaining = node.nodeValue;
                    while (matches.length) {
                        matches.sort((a, b) => remaining.indexOf(a.marker) - remaining.indexOf(b.marker));
                        const entry = matches.shift(), index = remaining.indexOf(entry.marker);
                        fragment.appendChild(document.createTextNode(remaining.slice(0, index)));
                        // Controls are created only after the normal rich-HTML
                        // sanitizer. Its allowed tags/attributes remain unchanged.
                        if (!node.parentElement || !node.parentElement.closest('code,pre,a,.katex')) {
                            entry.members.forEach((member, memberIndex) => {
                                const label = String(member.reference.label_key || member.reference.text);
                                const unavailable = member.reference.status === 'target_deleted' ? '目标已删除' : '待关联';
                                const control = document.createElement(member.resolved ? 'button' : 'span');
                                control.className = 'mb-question-reference' + (member.resolved ? '' : ' is-unavailable');
                                control.textContent = (entry.isRange ? label + '：' : '')
                                    + (member.resolved ? '题库 #' + member.seq : unavailable);
                                if (member.resolved) {
                                    control.type = 'button';
                                    control.setAttribute('aria-label', '打开' + label + '对应的题库题目 #' + member.seq);
                                    const key = entry.marker.slice(1, -1) + '-' + memberIndex;
                                    control.setAttribute('data-question-reference-key', key);
                                    controls.set(key, {...member, isCurrent: entry.isCurrent,
                                        sourceQuestionId: entry.sourceQuestionId, originalSource: entry.originalSource});
                                } else control.setAttribute('aria-label', label + '对应的题目' + unavailable);
                                fragment.appendChild(control);
                            });
                        }
                        remaining = remaining.slice(index + entry.marker.length);
                    }
                    fragment.appendChild(document.createTextNode(remaining));
                    node.replaceWith(fragment);
                });
                // Detached previews should not keep an unbounded registry alive.
                // Keep controls that are still on screen even in a very large
                // paper; dropping an arbitrary oldest key would disable it.
                if (controls.size > 4096) {
                    const retained = new Set(Array.from(document.querySelectorAll('button[data-question-reference-key]'))
                        .map(button => button.getAttribute('data-question-reference-key')));
                    entries.forEach(entry => entry.members.forEach((_, index) => retained.add(entry.marker.slice(1, -1) + '-' + index)));
                    for (const key of controls.keys()) if (!retained.has(key)) controls.delete(key);
                }
                return template.innerHTML;
            }
            if (typeof document !== 'undefined') document.addEventListener('click', async event => {
                const button = event.target && event.target.closest
                    ? event.target.closest('button[data-question-reference-key]') : null;
                if (!button) return;
                const entry = controls.get(button.getAttribute('data-question-reference-key'));
                if (!entry) return;
                event.preventDefault(); event.stopPropagation();
                if (typeof entry.isCurrent === 'function' && !entry.isCurrent()) {
                    showToast('引用信息已变化，请稍候或保存后再查看', 'info');
                    return;
                }
                const sourceId = Number(entry.sourceQuestionId), sequence = ++jumpSequence;
                if (!Number.isSafeInteger(sourceId) || sourceId <= 0) return;
                const session = EditorState.snapshot();
                try {
                    // Read the owner's current binding before following a stable
                    // ID. External deletion/import can reuse an SQLite ID without
                    // this page having received a mutation/focus event yet.
                    const response = await fetch(`/api/questions/${sourceId}`);
                    if (!response.ok) throw new Error('引用来源题目已失效');
                    const owner = await response.json();
                    if (sequence !== jumpSequence || !EditorState.isCurrent(session)
                            || (typeof entry.isCurrent === 'function' && !entry.isCurrent())) return;
                    const reference = entry.reference;
                    const current = (owner.question_references || []).find(item => item.field === reference.field
                        && item.start === (reference.original_start == null ? reference.start : reference.original_start)
                        && item.end === (reference.original_end == null ? reference.end : reference.original_end)
                        && item.book_key === reference.book_key && item.label_key === reference.label_key);
                    if (Number(owner.id) !== sourceId || String(owner[reference.field] || '') !== entry.originalSource
                            || !current || current.status !== 'resolved'
                            || Number(current.target_question_id) !== entry.target) {
                        window.dispatchEvent(new Event('mathbank-question-mutated'));
                        showToast('此处引用已变化，已刷新引用信息，请重新查看', 'info');
                        return;
                    }
                } catch (_) {
                    showToast('无法核对引用题目，请稍候再试', 'error');
                    return;
                }
                selectQuestionById(entry.target);
            }, true);
            return Object.freeze({prepare, appendControls});
        })();
        window.QuestionReferenceTools = QuestionReferenceTools;

        function parseMarkdownWithMath(text, imageLayouts = {}, referenceContext = null, options) {
            if (!text) return "";
            if (!referenceContext) {
                return window.MathBankSafe.sanitizeRichHtml(preprocessFormulaForKaTeX(text, imageLayouts, options));
            }
            const prepared = QuestionReferenceTools.prepare(text, referenceContext);
            const html = window.MathBankSafe.sanitizeRichHtml(preprocessFormulaForKaTeX(prepared.source, imageLayouts, options));
            return QuestionReferenceTools.appendControls(html, prepared.entries);
        }
        window.parseMarkdownWithMath = parseMarkdownWithMath;

        function renderQuestionPreviewContent(container, text, options = {}) {
            if (!container) return;
            const settings = options && typeof options === 'object' ? options : {};
            const includeImages = settings.includeImages !== false;
            let preparedHtml;
            if (typeof settings.preparedHtml === 'string' && !settings.referenceContext) {
                preparedHtml = window.MathBankSafe.sanitizeRichHtml(settings.preparedHtml);
                if (!includeImages) {
                    preparedHtml = preparedHtml.replace(/<img\b[^>]*>/gi, '');
                }
            } else {
                let source = String(text || '');
                if (!includeImages) {
                    source = source
                        .replace(/!\[[^\]\n]*\]\(\s*(?:<[^>\n]*>|[^\s)]+)(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)/gi, '')
                        .replace(/<img\b[^>]*>/gi, '');
                }
                if (settings.referenceContext) {
                    preparedHtml = parseMarkdownWithMath(source, settings.imageLayouts || {}, settings.referenceContext);
                } else {
                    preparedHtml = parseMarkdownWithMath(source, settings.imageLayouts || {});
                }
            }
            container.innerHTML = preparedHtml;
            try {
                renderMathInElement(container, {
                    delimiters: [
                        {left: '$$', right: '$$', display: true},
                        {left: '$', right: '$', display: false},
                        {left: '\\(', right: '\\)', display: false},
                        {left: '\\[', right: '\\]', display: true}
                    ],
                    throwOnError: false
                });
            } catch (error) {
                console.error('KaTeX question preview rendering error: ', error);
            }
            adaptChoicesGridLayout(container);
            return preparedHtml;
        }
        window.renderQuestionPreviewContent = renderQuestionPreviewContent;

        window.renderReadOnlyQuestionAnswer = function (container, item) {
            renderQuestionPreviewContent(container, item.answer_markdown, {imageLayouts: item.image_layouts});
            const safe = window.MathBankSafe.safeImageUrl;
            const seen = new Set(Array.from(container.querySelectorAll('img'), image => safe(image.getAttribute('src'))));
            for (const asset of item.answer_tikz_assets || []) {
                const src = safe(asset?.image_path);
                if (!src || seen.has(src)) continue;
                seen.add(src);
                const image = document.createElement('img');
                image.alt = '解析配图';
                image.src = src;
                container.append(image);
            }
        };


        // Format raw OCR questions by detecting choice options and introducing nice line breaks
        function formatQuestionContent(text) {
            if (!text) return "";
            
            // Strip the LaTeX negative space command "\!" and thin space "\," which are cluttering
            let formatted = text.replace(/\\!/g, '').replace(/\\,/g, '');
            
            // 1. Check if it is actually a choice question with options A, B, C, D
            const hasA = /[\s,，、]*\bA(?:[\.\s、，．]+|\b|\))/i.test(formatted);
            const hasB = /[\s,，、]*\bB(?:[\.\s、，．]+|\b|\))/i.test(formatted);
            const hasC = /[\s,，、]*\bC(?:[\.\s、，．]+|\b|\))/i.test(formatted);
            const hasD = /[\s,，、]*\bD(?:[\.\s、，．]+|\b|\))/i.test(formatted);
            const isChoiceQuestion = hasA && hasB && hasC && hasD;
            
            // Protect math blocks from being replaced, and clean up formula-level exclamation noise
            const parts = formatted.split(/(\$\$[\s\S]*?\$\$|\$[^\$]+?\$)/g);
            for (let i = 0; i < parts.length; i++) {
                // If it is a math block (odd indices in split result)
                if (i % 2 === 1) {
                    // 1. Remove all Chinese full-width exclamation marks "！" inside math
                    parts[i] = parts[i].replace(/！/g, '');
                    // 2. Remove all standalone half-width exclamation marks "!" not preceded by numbers or letters
                    parts[i] = parts[i].replace(/(^|[^0-9a-zA-Z\)\}\]])!/g, '$1');
                    // 3. Remove any remaining negative spacing "\!" just in case
                    parts[i] = parts[i].replace(/\\!/g, '');
                    // 4. Remove all LaTeX thin spaces "\,"
                    parts[i] = parts[i].replace(/\\,/g, '');
                } else {
                    // Only modify non-math blocks (even indices in split result)
                    if (isChoiceQuestion) {
                        // Replace option labels with clean newlines and normalized format
                        parts[i] = parts[i]
                            .replace(/[\s,，、]*\b([A-D])(?:[\.\s、，．]+)(?!\$)/g, '\n\n$1. ')
                            .replace(/[\s,，、]*\(([A-D])\)(?!\$)/g, '\n\n($1) ')
                            .replace(/[\s,，、]*（([A-D])）(?!\$)/g, '\n\n($1) ');
                    }
                }
            }
            formatted = parts.join('');
            
            // Clean up any leading/trailing duplicate newlines
            formatted = formatted.replace(/\n{3,}/g, '\n\n').trim();
            
            return formatted;
        }

        // 🟢 智能心跳循环：每 15 秒向后台发送一次轻量级心跳
        // 只要题库页面（有任意标签页）处于打开状态，后台的 1 小时闲置自杀机制就不会被触发
        setInterval(() => {
            fetch('/api/heartbeat', { method: 'POST' }).catch(() => {});
        }, 15000);
